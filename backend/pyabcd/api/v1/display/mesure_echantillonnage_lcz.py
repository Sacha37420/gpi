# -*- coding: utf-8 -*-
"""
Mesure l'erreur de la méthode d'échantillonnage des surfaces de LCZ.

**Ce n'est pas un test**, et le préfixe du fichier le dit : il interroge un
service public, demande le réseau, et son résultat dépend d'une donnée qui
n'est pas dans ce dépôt. Il ne doit donc jamais entrer dans une suite
automatique. C'est un instrument de mesure, à relancer le jour où la méthode
change.

**Ce qu'il mesure.** La page carte calcule les surfaces de LCZ dans un tampon
en **échantillonnant** le disque (cf. `frontend/src/app/shared/map-page/
lcz-cerema.ts`), parce que le frontend n'a pas de bibliothèque de découpage de
polygones. Ce fichier calcule les mêmes surfaces **exactement** — projection
azimutale équidistante centrée sur le point, puis intersection shapely — et
donne l'écart entre les deux. C'est la seule façon honnête de répondre à « le
calcul sera-t-il bon ? ».

L'algorithme échantillonné est transcrit ici **à l'identique** de la version
TypeScript : même pas, même grille, même règle du point central, même
normalisation du total à π r². Si l'un des deux change, l'écart mesuré ne veut
plus rien dire.

Usage :

    python pyabcd/api/v1/display/mesure_echantillonnage_lcz.py
    python pyabcd/api/v1/display/mesure_echantillonnage_lcz.py 43.1710 5.6015 200
"""
import math
import sys

import numpy as np
import requests
import shapely
from pyproj import CRS, Transformer
from shapely.geometry import Point, shape
from shapely.ops import unary_union
from shapely.validation import make_valid

#: La seule couche LCZ du Cerema qui rende ses géométries (cf. les commits sur
#: la page carte : la couche nationale les refuse, quel que soit le format).
COUCHE = (
    "https://cartagene.cerema.fr/server/rest/services/"
    "Hosted/La_Ciotat_LCZ/FeatureServer/2"
)
CHAMP = "lcz"
TAILLE_LOT = 500

#: Transcription des constantes du frontend. Ne pas « améliorer » ici : c'est
#: l'écart avec le frontend qui est mesuré, pas l'écart avec le mieux possible.
M_PAR_DEGRE_LAT = 110574
M_PAR_DEGRE_LON = 111320
PAS_MIN_M = 1


def normaliser_code(brut):
    """Transcription de `normaliserCodeLcz` : 1–10, 11–17 et 101–107 → A–G.

    Les codes naturels de cette couche sont justement en 101–107 : sans cette
    conversion, la végétation et l'eau seraient écartées du calcul.
    """
    if brut is None:
        return None
    texte = str(brut).strip().upper()
    if not texte:
        return None
    if len(texte) == 1 and "A" <= texte <= "G":
        return texte
    try:
        nombre = int(texte)
    except ValueError:
        return None
    if 1 <= nombre <= 10:
        return str(nombre)
    if 11 <= nombre <= 17:
        return "ABCDEFG"[nombre - 11]
    if 101 <= nombre <= 107:
        return "ABCDEFG"[nombre - 101]
    return None


def pas_echantillonnage(rayon_m):
    return max(PAS_MIN_M, rayon_m / 40)


def metres_par_degre_lon(lat):
    return max(1.0, M_PAR_DEGRE_LON * math.cos(math.radians(lat)))


def boite_autour(lat, lon, rayon_m):
    d_lat = rayon_m / M_PAR_DEGRE_LAT
    d_lon = rayon_m / metres_par_degre_lon(lat)
    return lon - d_lon, lat - d_lat, lon + d_lon, lat + d_lat


# ── Lecture du service, en deux temps comme le frontend ──────────────────────


def lire_lcz(lat, lon, rayon_m):
    """Identifiants de l'emprise, puis géométries par lots : le mode `arcgis`."""
    lngmin, latmin, lngmax, latmax = boite_autour(lat, lon, rayon_m)
    ids = requests.get(
        COUCHE + "/query",
        params={
            "where": "1=1", "returnIdsOnly": "true", "f": "json",
            "geometry": f"{lngmin},{latmin},{lngmax},{latmax}",
            "geometryType": "esriGeometryEnvelope", "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects",
        },
        timeout=60,
    ).json().get("objectIds") or []

    features = []
    for debut in range(0, len(ids), TAILLE_LOT):
        lot = ids[debut:debut + TAILLE_LOT]
        # Pas d'`outSR` : le GeoJSON est en WGS84 par définition, et le nommer
        # fait échouer tout service qui ne sait pas reprojeter.
        reponse = requests.get(
            COUCHE + "/query",
            params={
                "objectIds": ",".join(map(str, lot)), "outFields": CHAMP,
                "returnGeometry": "true", "f": "geojson",
            },
            timeout=60,
        ).json()
        if "error" in reponse:
            raise SystemExit(f"Le service a refusé la requête : {reponse['error']}")
        features += reponse.get("features") or []
    return ids, features


# ── La méthode exacte, pour référence ────────────────────────────────────────


def surfaces_exactes(features, lat, lon, rayon_m):
    """Projection azimutale équidistante au point, puis intersection shapely.

    Le disque y est exact et les surfaces quasi exactes : c'est la référence
    contre laquelle l'échantillonnage est jugé.
    """
    crs_local = CRS.from_proj4(
        f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m +no_defs"
    )
    vers_local = Transformer.from_crs("EPSG:4326", crs_local, always_xy=True)
    tampon = Point(0.0, 0.0).buffer(rayon_m, quad_segs=256)

    par_code = {}
    for feature in features:
        code = normaliser_code((feature.get("properties") or {}).get(CHAMP))
        geometrie = feature.get("geometry")
        if code is None or not geometrie:
            continue
        g = shapely.transform(
            shape(geometrie),
            lambda c: np.column_stack(vers_local.transform(c[:, 0], c[:, 1])),
        )
        if not g.is_valid:
            g = make_valid(g)
        g = g.intersection(tampon)
        if not g.is_empty:
            par_code.setdefault(str(code).strip(), []).append(g)

    return (
        {code: unary_union(gs).area for code, gs in par_code.items()},
        tampon.area,
    )


# ── La méthode du frontend, transcrite ───────────────────────────────────────


def _dans_anneau(anneau, lon, lat):
    dedans = False
    n = len(anneau)
    j = n - 1
    for i in range(n):
        xi, yi = anneau[i][0], anneau[i][1]
        xj, yj = anneau[j][0], anneau[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            dedans = not dedans
        j = i
    return dedans


def _preparer(features):
    """Un polygone par polygone, avec sa boîte englobante — comme le frontend."""
    prepares = []
    for feature in features:
        code = normaliser_code((feature.get("properties") or {}).get(CHAMP))
        geometrie = feature.get("geometry") or {}
        if code is None:
            continue
        if geometrie.get("type") == "Polygon":
            polygones = [geometrie["coordinates"]]
        elif geometrie.get("type") == "MultiPolygon":
            polygones = geometrie["coordinates"]
        else:
            continue
        for anneaux in polygones:
            exterieur = anneaux[0]
            lngs = [p[0] for p in exterieur]
            lats = [p[1] for p in exterieur]
            prepares.append((
                str(code).strip(), anneaux,
                (min(lngs), min(lats), max(lngs), max(lats)),
            ))
    return prepares


def surfaces_echantillonnees(features, lat, lon, rayon_m):
    pas = pas_echantillonnage(rayon_m)
    surface_tampon = math.pi * rayon_m * rayon_m
    lngmin, latmin, lngmax, latmax = boite_autour(lat, lon, rayon_m)
    candidats = [
        p for p in _preparer(features)
        if p[2][0] <= lngmax and p[2][2] >= lngmin
        and p[2][1] <= latmax and p[2][3] >= latmin
    ]

    degre_lon = metres_par_degre_lon(lat)
    comptes = {}
    rayon2 = rayon_m * rayon_m
    n = math.ceil(rayon_m / pas)
    retenus = 0

    for i in range(-n, n):
        x = (i + 0.5) * pas
        if x * x > rayon2:
            continue
        lon_e = lon + x / degre_lon
        for j in range(-n, n):
            y = (j + 0.5) * pas
            if x * x + y * y > rayon2:
                continue
            retenus += 1
            lat_e = lat + y / M_PAR_DEGRE_LAT
            for code, anneaux, boite in candidats:
                if lon_e < boite[0] or lon_e > boite[2]:
                    continue
                if lat_e < boite[1] or lat_e > boite[3]:
                    continue
                dedans = False
                for anneau in anneaux:
                    if _dans_anneau(anneau, lon_e, lat_e):
                        dedans = not dedans
                if dedans:
                    comptes[code] = comptes.get(code, 0) + 1
                    break

    par_echantillon = surface_tampon / retenus if retenus else 0.0
    return (
        {code: compte * par_echantillon for code, compte in comptes.items()},
        surface_tampon,
        retenus,
        pas,
    )


def main():
    lat = float(sys.argv[1]) if len(sys.argv) > 1 else 43.1710
    lon = float(sys.argv[2]) if len(sys.argv) > 2 else 5.6015
    rayon = float(sys.argv[3]) if len(sys.argv) > 3 else 200.0

    print(f"Point {lat}, {lon} — tampon de {rayon:.0f} m")
    ids, features = lire_lcz(lat, lon, rayon)
    print(f"{len(ids)} identifiant(s), {len(features)} entité(s) lue(s)")
    if not features:
        raise SystemExit("Aucune entité : point hors couverture ?")

    exactes, aire_exacte = surfaces_exactes(features, lat, lon, rayon)
    estimees, aire_tampon, retenus, pas = surfaces_echantillonnees(
        features, lat, lon, rayon
    )
    print(f"Pas d'échantillonnage {pas:.2f} m, {retenus} échantillons retenus")
    print(f"Disque : {aire_tampon:,.0f} m² (théorique) / "
          f"{aire_exacte:,.0f} m² (polygone shapely)")
    print()
    print(f"{'LCZ':<5}{'exact (m²)':>14}{'estimé (m²)':>14}"
          f"{'écart (m²)':>13}{'écart/tampon':>14}")

    pire = 0.0
    for code in sorted(set(exactes) | set(estimees)):
        exact = exactes.get(code, 0.0)
        estime = estimees.get(code, 0.0)
        ecart = estime - exact
        part = 100.0 * ecart / aire_tampon
        pire = max(pire, abs(part))
        print(f"{code:<5}{exact:>14,.0f}{estime:>14,.0f}{ecart:>13,.0f}{part:>13.2f}%")

    couvert_exact = sum(exactes.values())
    couvert_estime = sum(estimees.values())
    print()
    print(f"Couvert : {couvert_exact:,.0f} m² exact / {couvert_estime:,.0f} m² estimé "
          f"({100.0 * couvert_exact / aire_tampon:.1f} % du tampon)")
    print(f"Écart maximal par classe : {pire:.2f} % du tampon")


if __name__ == "__main__":
    main()
