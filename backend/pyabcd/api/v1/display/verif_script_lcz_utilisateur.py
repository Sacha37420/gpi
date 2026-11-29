# -*- coding: utf-8 -*-
"""
Le script fourni par l'utilisateur, reproduit **sans modification**, pour
trancher une question de fait.

**Pourquoi ce fichier existe.** La page carte lit les LCZ du Cerema dans le
navigateur, et la couche nationale refuse de rendre ses géométries : neuf
requêtes en GET le montrent (cf. les messages de commit sur la page carte).
Mais ce script-ci interroge le même service en **POST**, et c'est la seule
différence que je n'avais pas pu éprouver — `web_fetch` de la passerelle ne
fait que des GET. Tant que la question reste ouverte, mon diagnostic reste une
hypothèse.

Ce n'est donc ni un test ni un outil : c'est une **expérience**, à lancer une
fois, dont le résultat tranche. Le préfixe l'exclut de toute découverte
automatique, et il demande le réseau.

    python pyabcd/api/v1/display/verif_script_lcz_utilisateur.py 48.8139 2.3844 600

Le code qui suit est celui de l'utilisateur, à l'identique.
"""

from __future__ import annotations

import time

import numpy as np
import requests
import shapely
from pyproj import CRS, Transformer
from shapely.geometry import Point, shape
from shapely.ops import unary_union
from shapely.validation import make_valid


def surfaces_lcz_tampon(
    lat: float,
    lng: float,
    r: float,
    service_url: str,
    champ_lcz: str,
    libelles_lcz: dict[str, str],
    taille_lot: int = 500,
    marge_bbox: float = 1.05,
    segments_quart_cercle: int = 64,
    timeout: float = 60.0,
    nb_essais: int = 3,
    session: requests.Session | None = None,
) -> dict:
    """
    Calcule la surface (m²) de chaque LCZ présente dans le cercle de rayon r
    (mètres) centré sur (lat, lng).
    """
    if r <= 0:
        raise ValueError("Le rayon r doit être strictement positif.")

    sess = session or requests.Session()
    url_query = service_url.rstrip("/") + "/query"

    def _post(params: dict) -> dict:
        derniere_erreur = None
        for essai in range(nb_essais):
            try:
                rep = sess.post(url_query, data=params, timeout=timeout)
                rep.raise_for_status()
                js = rep.json()
                if "error" in js:
                    raise RuntimeError(f"Erreur du service ArcGIS : {js['error']}")
                return js
            except (requests.RequestException, ValueError, RuntimeError) as e:
                derniere_erreur = e
                time.sleep(1.5 * (essai + 1))
        raise RuntimeError(f"Échec de la requête {url_query} : {derniere_erreur}")

    # 1) Projection locale azimutale équidistante centrée sur le point
    crs_local = CRS.from_proj4(
        f"+proj=aeqd +lat_0={lat} +lon_0={lng} +datum=WGS84 +units=m +no_defs"
    )
    tr_local = Transformer.from_crs("EPSG:4326", crs_local, always_xy=True)
    tr_wgs84 = Transformer.from_crs(crs_local, "EPSG:4326", always_xy=True)

    def _reprojeter(geom, transformer):
        return shapely.transform(
            geom, lambda c: np.column_stack(transformer.transform(c[:, 0], c[:, 1]))
        )

    tampon = Point(0.0, 0.0).buffer(r, quad_segs=segments_quart_cercle)

    # 2) Emprise de sélection (WGS84) légèrement plus large que le cercle
    bbox_local = Point(0.0, 0.0).buffer(r * marge_bbox, quad_segs=16)
    xmin, ymin, xmax, ymax = _reprojeter(bbox_local, tr_wgs84).bounds
    filtre_spatial = {
        "geometry": f"{xmin},{ymin},{xmax},{ymax}",
        "geometryType": "esriGeometryEnvelope",
        "inSR": "4326",
        "spatialRel": "esriSpatialRelIntersects",
    }

    # 3) Identifiants des entités intersectant l'emprise
    js_ids = _post({"where": "1=1", "returnIdsOnly": "true", "f": "json", **filtre_spatial})
    ids = sorted(js_ids.get("objectIds") or [])
    print(f"[INFO] Étape 3 : {len(ids)} identifiant(s) obtenu(s).")

    # 4) Récupération des géométries par lots d'identifiants
    geoms_par_lcz: dict[str, list] = {}
    for i in range(0, len(ids), taille_lot):
        lot = ids[i : i + taille_lot]
        js = _post(
            {
                "objectIds": ",".join(map(str, lot)),
                "outFields": champ_lcz,
                "returnGeometry": "true",
                "outSR": "4326",
                "f": "geojson",
            }
        )
        print(f"[INFO] Étape 4 : lot de {len(lot)} identifiants, "
              f"{len(js.get('features', []))} entité(s) rendue(s).")
        for feat in js.get("features", []):
            props = feat.get("properties") or {}
            code = props.get(champ_lcz)
            geom_json = feat.get("geometry")
            if code is None or not geom_json:
                continue
            g = _reprojeter(shape(geom_json), tr_local)
            if not g.is_valid:
                g = make_valid(g)
            g = g.intersection(tampon)
            if not g.is_empty:
                geoms_par_lcz.setdefault(str(code).strip(), []).append(g)

    # 5) Surfaces par LCZ
    surface_tampon = tampon.area
    resultats = []
    toutes = []
    for code, geoms in geoms_par_lcz.items():
        g = unary_union(geoms)
        toutes.append(g)
        resultats.append(
            {
                "code": code,
                "libelle": libelles_lcz.get(code, f"LCZ {code}"),
                "surface_m2": g.area,
                "part_pct": 100.0 * g.area / surface_tampon,
            }
        )
    resultats.sort(key=lambda d: d["surface_m2"], reverse=True)

    surface_couverte = unary_union(toutes).area if toutes else 0.0
    return {
        "lat": lat,
        "lng": lng,
        "rayon_m": r,
        "surface_tampon_m2": surface_tampon,
        "surface_couverte_m2": surface_couverte,
        "non_couvert_m2": max(surface_tampon - surface_couverte, 0.0),
        "lcz": resultats,
    }


if __name__ == "__main__":
    SERVICE_URL = (
        "https://cartagene.cerema.fr/server/rest/services/"
        "l_lcz_spot_000_2022_mil/MapServer/0"
    )
    CHAMP_LCZ = "lcz"
    LIBELLES_LCZ = {
        "1": "Ensemble compact de tours",
        "2": "Ensemble compact d'immeubles",
        "3": "Ensemble compact de maisons",
        "4": "Ensemble de tours espacées",
        "5": "Ensemble d'immeubles espacés",
        "6": "Ensemble de maisons espacées",
        "7": "Ensemble dense de constructions légères",
        "8": "Bâtiments de grande emprise",
        "9": "Implantation diffuse de maisons",
        "A": "Espace densément arboré",
        "B": "Espace arboré clairsemé",
        "C": "Espace végétalisé hétérogène",
        "D": "Végétation basse",
        "E": "Sol imperméable naturel ou artificiel",
        "F": "Sol nu perméable",
        "G": "Surface en eau",
    }
    TAILLE_LOT = 500

    import argparse

    parser = argparse.ArgumentParser(
        description="Surface de chaque LCZ (Cerema) dans un tampon autour d'un point.",
    )
    parser.add_argument("lat", type=float, nargs="?", default=48.8139)
    parser.add_argument("lng", type=float, nargs="?", default=2.3844)
    parser.add_argument("r", type=float, nargs="?", default=600.0)
    args = parser.parse_args()
    print(f"[INFO] Point : lat={args.lat}, lng={args.lng}, rayon={args.r} m")

    res = surfaces_lcz_tampon(
        lat=args.lat,
        lng=args.lng,
        r=args.r,
        service_url=SERVICE_URL,
        champ_lcz=CHAMP_LCZ,
        libelles_lcz=LIBELLES_LCZ,
        taille_lot=TAILLE_LOT,
    )

    print(f"Tampon de {res['rayon_m']} m : {res['surface_tampon_m2']:,.0f} m²")
    print(f"{'LCZ':<4} {'Libellé':<40} {'Surface (m²)':>14} {'Part':>7}")
    for d in res["lcz"]:
        print(f"{d['code']:<4} {d['libelle']:<40} {d['surface_m2']:>14,.0f} {d['part_pct']:>6.1f}%")
    print(f"{'-':<4} {'Non couvert':<40} {res['non_couvert_m2']:>14,.0f} "
          f"{100 * res['non_couvert_m2'] / res['surface_tampon_m2']:>6.1f}%")
