"""Bâtiments et végétation voisins à partir de sources géographiques ouvertes —
IGN BD TOPO en priorité, repli OpenStreetMap (lot 2a, chemin de repli).

Repris de `geodata.py` du dépôt bilan-thermique. Module de logique pure comme
geometry.py / shadow.py : pas de dépendance aux modèles Django, prend
lat/lon/rayon, retourne des dicts/listes Python — seule différence, il fait des
appels réseau (c'est son rôle).

Convention géométrique : même repère que geometry.py — Z-up, mètres. Le point
(lat, lon) demandé devient l'origine (0,0) du plan XY local, via une projection
tangente équirectangulaire (approximation suffisante aux rayons visés, au plus
quelques centaines de mètres).

Écarts avec l'original, tous volontaires :

- `USER_AGENT` ne porte plus d'adresse personnelle : il vient du réglage
  d'environnement `THERMAL_BALANCE_USER_AGENT` (to_do § 8) ;
- une réponse WFS qui atteint le plafond `COUNT` est **signalée** au lieu
  d'être prise pour complète (to_do § 8, « lectures WFS tronquées ») ;
- les fonctions de l'ancien générateur d'un seul tenant
  (`generate_environment_mesh`, `search_nearby_buildings`,
  `extrude_footprint_grouped`) ne sont pas reprises : pyabcd ne passe que par
  les objets (`services.legacy_objects`).
"""

import math
import os
import re
import time

import requests
import shapely.geometry
import trimesh.creation

from . import geometry

IGN_WFS_URL = 'https://data.geopf.fr/wfs/ows'
IGN_TYPENAME = 'BDTOPO_V3:batiment'
IGN_VEGETATION_TYPENAME = 'BDTOPO_V3:zone_de_vegetation'
OVERPASS_URL = 'https://overpass-api.de/api/interpreter'
# Les services publics (Géoplateforme, Overpass) demandent un User-Agent qui
# identifie l'application. Réglable sans toucher au code.
USER_AGENT = os.environ.get('THERMAL_BALANCE_USER_AGENT') or 'pyabcd-bilan-thermique/1.0'

HTTP_TIMEOUT_S = 25
MAX_BUILDINGS_PER_REQUEST = 1000

DEFAULT_HEIGHT_M = 6.0
METERS_PER_LEVEL = 3.0
EARTH_RADIUS_M = 6_378_137.0

# Bbox approximatives (lat_min, lat_max, lon_min, lon_max) — France métropolitaine
# (+ Corse) et les 5 DOM. Sert uniquement à choisir IGN vs OSM en amont de l'appel ;
# une imprécision de quelques dixièmes de degré ici ne fait au pire que déclencher un
# appel IGN inutile (qui échouera/retournera vide, avec repli OSM automatique).
FRANCE_BBOXES = [
    (41.0, 51.5, -5.5, 9.8),     # métropole
    (15.8, 16.6, -61.9, -60.9),  # Guadeloupe
    (14.3, 15.0, -61.3, -60.7),  # Martinique
    (2.0, 6.0, -54.7, -51.5),    # Guyane
    (-21.5, -20.7, 55.0, 55.9),  # Réunion
    (-13.1, -12.5, 44.9, 45.4),  # Mayotte
]

_NUMBER_RE = re.compile(r'[-+]?\d*\.?\d+')


class GeodataError(Exception):
    pass


def is_in_france(lat, lon):
    return any(lat_min <= lat <= lat_max and lon_min <= lon <= lon_max
               for lat_min, lat_max, lon_min, lon_max in FRANCE_BBOXES)


def is_in_metropole(lat, lon):
    """Métropole et Corse — l'emprise où le repère Lambert 93 est valable
    (to_do § 9, point 5). Même boîte approximative que `FRANCE_BBOXES[0]`."""
    lat_min, lat_max, lon_min, lon_max = FRANCE_BBOXES[0]
    return lat_min <= lat <= lat_max and lon_min <= lon <= lon_max


def bbox_from_radius(lat, lon, radius_m):
    """Retourne (lat_min, lon_min, lat_max, lon_max) — même approximation
    équirectangulaire que local_xy."""
    dlat = math.degrees(radius_m / EARTH_RADIUS_M)
    dlon = math.degrees(radius_m / (EARTH_RADIUS_M * math.cos(math.radians(lat))))
    return lat - dlat, lon - dlon, lat + dlat, lon + dlon


def local_xy(lat, lon, lat0, lon0):
    """Projection tangente locale vers un plan XY métrique — x = est, y = nord,
    origine au point (lat0, lon0). Cohérent avec le repère Z-up de geometry.py."""
    x = math.radians(lon - lon0) * EARTH_RADIUS_M * math.cos(math.radians(lat0))
    y = math.radians(lat - lat0) * EARTH_RADIUS_M
    return x, y


def latlon_from_local_xy(x, y, lat0, lon0, north_offset_deg=0.0):
    """Inverse exact de `_rotate_xy(*local_xy(lat, lon, lat0, lon0), north_offset_deg)` :
    d'un point du repère LOCAL vers (lat, lon). Sert au terrain, qui doit
    demander l'altitude d'une grille définie en coordonnées locales.
    La rotation s'inverse en la rejouant avec l'angle opposé."""
    east, north = _rotate_xy(x, y, -north_offset_deg)
    lat = lat0 + math.degrees(north / EARTH_RADIUS_M)
    lon = lon0 + math.degrees(east / (EARTH_RADIUS_M * math.cos(math.radians(lat0))))
    return lat, lon


def _rotate_xy(x, y, angle_deg):
    """Rotation standard d'angle angle_deg (°, sens horaire — même convention que
    georef_north_offset_deg / geometry.py azimuth) autour de l'origine.
    angle_deg=0 → identité. Sert à convertir un point (est, nord) du repère réel vers
    le repère local d'un bâtiment dont l'axe +Y ne pointe pas le nord vrai."""
    if angle_deg == 0.0:
        return x, y
    theta = math.radians(angle_deg)
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    return x * cos_t - y * sin_t, x * sin_t + y * cos_t


def _parse_meters(value):
    if value is None:
        return None
    match = _NUMBER_RE.search(str(value))
    if not match:
        return None
    try:
        return float(match.group())
    except ValueError:
        return None


def _request_with_retry(method, url, retries=1, backoff_s=2.0, **kwargs):
    """Une seule retentative après un court délai — les instances publiques IGN/Overpass
    répondent occasionnellement en 5xx/timeout sous charge (observé empiriquement lors du
    développement), sans que ce soit une vraie indisponibilité."""
    last_exc = None
    for attempt in range(retries + 1):
        try:
            resp = method(url, **kwargs)
            resp.raise_for_status()
            return resp
        except requests.RequestException as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(backoff_s)
    raise last_exc


def _warn_if_truncated(n_features, label, warnings):
    """Une réponse WFS de `MAX_BUILDINGS_PER_REQUEST` entités est très
    probablement tronquée par le paramètre COUNT : le service ne dit pas qu'il
    en reste. Sans ce signal, la zone paraissait complète."""
    if warnings is not None and n_features >= MAX_BUILDINGS_PER_REQUEST:
        warnings.append(
            f"IGN a renvoyé {n_features} {label}, le plafond d'une requête : la zone en contient "
            "probablement davantage, et les plus éloignés peuvent manquer — réduire le rayon."
        )


def resolve_base_z(items, ground_z_ref, elevation_lookup, warnings=None,
                    label="obstacles"):
    """Altitude de base (Z local) de chaque élément, dans le repère de l'étude.

    Trois sources, dans cet ordre : l'altitude portée par la donnée elle-même
    (`base_z` — seule BD TOPO en fournit une, via `altitude_minimale_sol`), sinon
    une interrogation d'altimétrie sur le point de l'élément, sinon 0.

    Sans cette résolution, un élément sans altitude propre se retrouve posé au
    niveau 0 pendant que les bâtiments IGN, eux, suivent le relief réel : sur un
    site en pente, les uns flottent ou s'enterrent par rapport aux autres.

    elevation_lookup : callable([(lat, lon), ...]) -> [altitude_m, ...], injecté
    par l'appelant — `elevation` importe déjà ce module, l'importer en retour
    créerait un cycle. Absent ou en échec : repli sur 0, avec un avertissement,
    plutôt que de perdre les obstacles.
    """
    base = [0.0] * len(items)
    missing = []
    for i, item in enumerate(items):
        if item.get('base_z') is not None:
            base[i] = item['base_z'] - (ground_z_ref or 0.0)
        else:
            missing.append(i)

    if not missing or elevation_lookup is None:
        if missing and warnings is not None:
            warnings.append(
                f"{len(missing)} {label} sans altitude propre, posé(s) au niveau du sol de référence "
                "— sur un terrain en pente, leur hauteur relative est approximative."
            )
        return base

    try:
        altitudes = elevation_lookup([items[i]['point_latlon'] for i in missing])
    except Exception as exc:  # noqa: BLE001 — best-effort par conception
        if warnings is not None:
            warnings.append(
                f"Altitude des {label} indisponible ({exc}) — posé(s) au niveau du sol de référence."
            )
        return base

    for i, alt in zip(missing, altitudes):
        base[i] = alt - (ground_z_ref or 0.0)
    return base


def _footprint_center(footprint_latlon):
    lat = sum(p[0] for p in footprint_latlon) / len(footprint_latlon)
    lon = sum(p[1] for p in footprint_latlon) / len(footprint_latlon)
    return lat, lon


# ── IGN — BD TOPO v3, couche bâtiments ────────────────────────────────────────────

def _first_exterior_ring(geometry_geojson):
    gtype = (geometry_geojson or {}).get('type')
    coords = (geometry_geojson or {}).get('coordinates')
    if gtype == 'Polygon' and coords:
        return coords[0]
    if gtype == 'MultiPolygon' and coords and coords[0]:
        return coords[0][0]
    return None


def _resolve_ign_height(props):
    hauteur = props.get('hauteur')
    if hauteur:
        return float(hauteur), False
    etages = props.get('nombre_d_etages')
    if etages:
        return float(etages) * METERS_PER_LEVEL, True
    return DEFAULT_HEIGHT_M, True


def fetch_ign_buildings(bbox, warnings=None):
    """bbox = (lat_min, lon_min, lat_max, lon_max). Lève GeodataError si la requête
    échoue — laisse l'appelant décider du repli OSM. Une réponse au plafond est
    signalée dans `warnings`."""
    lat_min, lon_min, lat_max, lon_max = bbox
    params = {
        'SERVICE': 'WFS',
        'VERSION': '2.0.0',
        'REQUEST': 'GetFeature',
        'TYPENAMES': IGN_TYPENAME,
        'OUTPUTFORMAT': 'application/json',
        'SRSNAME': 'EPSG:4326',
        # BBOX en ordre lon,lat malgré SRSNAME=EPSG:4326 — comportement vérifié
        # empiriquement du service data.geopf.fr (GeoServer), pas de la norme WFS.
        'BBOX': f'{lon_min},{lat_min},{lon_max},{lat_max},EPSG:4326',
        'COUNT': str(MAX_BUILDINGS_PER_REQUEST),
    }
    try:
        resp = _request_with_retry(requests.get, IGN_WFS_URL, params=params,
                                    headers={'User-Agent': USER_AGENT}, timeout=HTTP_TIMEOUT_S)
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise GeodataError(f"IGN Géoplateforme WFS injoignable ou en erreur ({exc}).") from exc

    features = data.get('features', [])
    _warn_if_truncated(len(features), "bâtiments", warnings)
    buildings = []
    for feature in features:
        props = feature.get('properties') or {}
        ring = _first_exterior_ring(feature.get('geometry'))
        if ring is None or len(ring) < 3:
            continue
        footprint_latlon = [[lat, lon] for lon, lat, *_rest in ring]
        height_m, approx = _resolve_ign_height(props)
        base_z = props.get('altitude_minimale_sol')
        buildings.append({
            'footprint_latlon': footprint_latlon,
            'height_m': height_m,
            'approx_height': approx,
            'base_z': float(base_z) if base_z is not None else None,
            'source': 'ign',
        })
    return buildings


# ── OpenStreetMap — Overpass API ──────────────────────────────────────────────────

def _resolve_osm_height(tags):
    height = _parse_meters(tags.get('height'))
    if height:
        return height, False
    levels = _parse_meters(tags.get('building:levels'))
    if levels:
        return levels * METERS_PER_LEVEL, True
    return DEFAULT_HEIGHT_M, True


def fetch_osm_buildings(bbox):
    """bbox = (lat_min, lon_min, lat_max, lon_max). Lève GeodataError si la requête
    échoue."""
    lat_min, lon_min, lat_max, lon_max = bbox
    query = (
        f'[out:json][timeout:{HTTP_TIMEOUT_S}];'
        f'way["building"]({lat_min},{lon_min},{lat_max},{lon_max});'
        'out geom;'
    )
    try:
        resp = _request_with_retry(requests.post, OVERPASS_URL, data={'data': query},
                                    headers={'User-Agent': USER_AGENT}, timeout=HTTP_TIMEOUT_S + 5)
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise GeodataError(f"OpenStreetMap (Overpass) injoignable ou en erreur ({exc}).") from exc

    buildings = []
    for element in data.get('elements', []):
        geom = element.get('geometry')
        if not geom or len(geom) < 3:
            continue
        footprint_latlon = [[pt['lat'], pt['lon']] for pt in geom]
        height_m, approx = _resolve_osm_height(element.get('tags') or {})
        buildings.append({
            'footprint_latlon': footprint_latlon,
            'height_m': height_m,
            'approx_height': approx,
            'base_z': None,
            'source': 'osm',
        })
    return buildings


# ── Extrusion ─────────────────────────────────────────────────────────────────────

def extrude_polygon_mesh(polygon, height_m):
    """Extrude un polygone shapely DÉJÀ construit — y compris avec des trous
    (le rognage d'un obstacle peut en créer un). trimesh gère les anneaux
    intérieurs nativement ; il triangule par earcut, mapbox_earcut étant installé."""
    if polygon.is_empty or polygon.area < 1e-3:
        raise GeodataError("Empreinte dégénérée.")
    mesh = trimesh.creation.extrude_polygon(polygon, height=max(height_m, 1.0))
    return mesh.vertices.tolist(), mesh.faces.tolist()


def _as_polygon(footprint_xy):
    polygon = shapely.geometry.Polygon(footprint_xy)
    if not polygon.is_valid:
        polygon = polygon.buffer(0)
        # buffer(0) peut rendre un MultiPolygon : on garde la plus grande part,
        # les autres étant des artefacts de correction d'auto-intersection.
        if polygon.geom_type == 'MultiPolygon':
            polygon = max(polygon.geoms, key=lambda g: g.area) if not polygon.is_empty else polygon
    return polygon


# ── Écarter le bâtiment étudié de son propre environnement ───────────────────────

SELF_OVERLAP_RATIO = 0.3
# Un candidat est considéré comme étant LE BÂTIMENT ÉTUDIÉ lui-même quand
# aire(intersection) / aire(union) dépasse ce seuil — un indice de Jaccard.
# Un MITOYEN réel, qui partage un mur, donne une intersection d'aire NULLE et
# reste donc conservé — c'est voulu, un mitoyen est un obstacle légitime.

MIN_CLIPPED_AREA_M2 = 1.0
# En dessous, un reste de rognage n'est plus un obstacle mais un copeau.


def resolve_against_self(footprint_xy, self_polygon):
    """Confronte l'empreinte d'un candidat (DÉJÀ dans le repère local) à celle
    du bâtiment étudié. Retourne (polygones_à_extruder, statut) :

    - `'kept'`    — aucun recouvrement : le candidat passe tel quel ;
    - `'self'`    — recouvrement majoritaire : c'est le bâtiment étudié lui-même ;
    - `'clipped'` — recouvrement partiel : le candidat est **rogné**.

    Dans pyabcd, le bâtiment étudié n'existe pas encore à la génération
    (`self_polygon` vaut None) : tout passe en `'kept'`. La fonction est gardée
    pour la végétation, qui la reçoit telle quelle de l'original.
    """
    candidate = _as_polygon(footprint_xy)
    if candidate.is_empty or candidate.area < 1e-9:
        return [], 'degenerate'
    if self_polygon is None:
        return [candidate], 'kept'

    intersection = candidate.intersection(self_polygon).area
    if intersection <= 1e-9:
        return [candidate], 'kept'
    union = candidate.union(self_polygon).area
    if union > 0 and intersection / union > SELF_OVERLAP_RATIO:
        return [], 'self'

    remainder = candidate.difference(self_polygon)
    parts = [
        g for g in getattr(remainder, 'geoms', [remainder])
        if not g.is_empty and g.area >= MIN_CLIPPED_AREA_M2
    ]
    return (parts, 'clipped') if parts else ([], 'self')


# ── Végétation ────────────────────────────────────────────────────────────────

# Hauteur par défaut (m) et transmittance solaire par type. AUCUNE des deux
# sources ne donne de hauteur fiable — la couche IGN `zone_de_vegetation` n'a
# pas d'attribut de hauteur, et OSM n'en porte que sur une minorité d'arbres.
# Valeurs indicatives usuelles, même statut assumé que le catalogue de parois.
#
# `k` = fraction du rayonnement encore transmise à travers le couvert. Seule la
# valeur « en feuilles » est utilisée : un caduc est traité comme un persistant,
# ce qui SURESTIME l'ombrage hivernal (limite écrite dans l'aide, lot 7).
VEGETATION_PROFILES = {
    # nature IGN (valeurs réellement observées dans la couche)
    'Bois':                       {'height_m': 15.0, 'k_leaf': 0.15, 'k_bare': 0.45},
    'Forêt fermée de feuillus':   {'height_m': 20.0, 'k_leaf': 0.10, 'k_bare': 0.40},
    'Forêt fermée de conifères':  {'height_m': 20.0, 'k_leaf': 0.08, 'k_bare': 0.10},
    'Forêt fermée mixte':         {'height_m': 20.0, 'k_leaf': 0.10, 'k_bare': 0.25},
    'Forêt ouverte':              {'height_m': 15.0, 'k_leaf': 0.30, 'k_bare': 0.55},
    'Haie':                       {'height_m': 3.0,  'k_leaf': 0.20, 'k_bare': 0.45},
    'Lande ligneuse':             {'height_m': 2.0,  'k_leaf': 0.35, 'k_bare': 0.55},
    'Verger':                     {'height_m': 5.0,  'k_leaf': 0.25, 'k_bare': 0.55},
    'Vigne':                      {'height_m': 2.0,  'k_leaf': 0.40, 'k_bare': 0.70},
    'Peupleraie':                 {'height_m': 20.0, 'k_leaf': 0.15, 'k_bare': 0.45},
    # arbres isolés OSM, par type de feuillage
    'arbre-feuillu':              {'height_m': 12.0, 'k_leaf': 0.20, 'k_bare': 0.55},
    'arbre-conifere':             {'height_m': 14.0, 'k_leaf': 0.12, 'k_bare': 0.15},
}
DEFAULT_VEGETATION = {'height_m': 10.0, 'k_leaf': 0.20, 'k_bare': 0.50}

TREE_CROWN_RADIUS_M = 3.0
TREE_CROWN_SIDES = 8
MAX_VEGETATION_OBJECTS = 400
# Vérifié en réel dans le module : 337 arbres OSM dans une seule bbox urbaine.
# Tri par distance puis plafond, pour ne pas évincer les bâtiments voisins.


def _vegetation_profile(key):
    return VEGETATION_PROFILES.get(key, DEFAULT_VEGETATION)


def fetch_ign_vegetation(bbox, warnings=None):
    """Zones de végétation IGN (BD TOPO `zone_de_vegetation`) — mêmes conventions
    que fetch_ign_buildings."""
    lat_min, lon_min, lat_max, lon_max = bbox
    params = {
        'SERVICE': 'WFS', 'VERSION': '2.0.0', 'REQUEST': 'GetFeature',
        'TYPENAMES': IGN_VEGETATION_TYPENAME, 'OUTPUTFORMAT': 'application/json',
        'SRSNAME': 'EPSG:4326',
        'BBOX': f'{lon_min},{lat_min},{lon_max},{lat_max},EPSG:4326',
        'COUNT': str(MAX_BUILDINGS_PER_REQUEST),
    }
    try:
        resp = _request_with_retry(requests.get, IGN_WFS_URL, params=params,
                                    headers={'User-Agent': USER_AGENT}, timeout=HTTP_TIMEOUT_S)
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise GeodataError(f"IGN (végétation) injoignable ou en erreur ({exc}).") from exc

    features = data.get('features', [])
    _warn_if_truncated(len(features), "zones de végétation", warnings)
    zones = []
    for feature in features:
        ring = _first_exterior_ring(feature.get('geometry'))
        if ring is None or len(ring) < 3:
            continue
        nature = (feature.get('properties') or {}).get('nature') or ''
        profile = _vegetation_profile(nature)
        zones.append({
            'footprint_latlon': [[lat, lon] for lon, lat, *_rest in ring],
            'height_m': profile['height_m'], 'k': profile['k_leaf'],
            'kind': nature or 'végétation', 'source': 'ign',
        })
    return zones


def _osm_tree_profile(tags):
    """`leaf_type` est le tag le mieux renseigné ; repli sur le profil feuillu."""
    leaf_type = (tags.get('leaf_type') or '').lower()
    if leaf_type == 'needleleaved':
        return _vegetation_profile('arbre-conifere'), 'arbre-conifere'
    return _vegetation_profile('arbre-feuillu'), 'arbre-feuillu'


def _osm_crown_radius(tags):
    diameter = _parse_meters(tags.get('diameter_crown'))
    if diameter and diameter > 0:
        return diameter / 2.0
    # Repli allométrique très grossier depuis la circonférence du TRONC — assumé.
    circumference = _parse_meters(tags.get('circumference'))
    if circumference and circumference > 0:
        return max(1.5, min(8.0, circumference * 2.5))
    return TREE_CROWN_RADIUS_M


def fetch_osm_vegetation(bbox):
    """Arbres isolés (`natural=tree`) et zones boisées (`natural=wood`,
    `landuse=forest`) d'OpenStreetMap — seule source à connaître l'arbre
    INDIVIDUEL : les deux sources sont cumulées, pas alternatives."""
    lat_min, lon_min, lat_max, lon_max = bbox
    box = f'({lat_min},{lon_min},{lat_max},{lon_max})'
    query = (
        f'[out:json][timeout:{HTTP_TIMEOUT_S}];('
        f'node["natural"="tree"]{box};'
        f'way["natural"="wood"]{box};'
        f'way["landuse"="forest"]{box};'
        ');out geom;'
    )
    try:
        resp = _request_with_retry(requests.post, OVERPASS_URL, data={'data': query},
                                    headers={'User-Agent': USER_AGENT}, timeout=HTTP_TIMEOUT_S + 5)
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise GeodataError(f"OpenStreetMap (végétation) injoignable ou en erreur ({exc}).") from exc

    trees, zones = [], []
    for element in data.get('elements', []):
        tags = element.get('tags') or {}
        if element.get('type') == 'node' and tags.get('natural') == 'tree':
            profile, kind = _osm_tree_profile(tags)
            height = _parse_meters(tags.get('height')) or profile['height_m']
            trees.append({
                'lat': element['lat'], 'lon': element['lon'], 'height_m': height,
                'radius_m': _osm_crown_radius(tags), 'k': profile['k_leaf'],
                'kind': kind, 'source': 'osm',
            })
        elif element.get('geometry') and len(element['geometry']) >= 3:
            profile = _vegetation_profile('Bois')
            zones.append({
                'footprint_latlon': [[pt['lat'], pt['lon']] for pt in element['geometry']],
                'height_m': profile['height_m'], 'k': profile['k_leaf'],
                'kind': 'bois', 'source': 'osm',
            })
    return trees, zones


def _regular_polygon_xy(cx, cy, radius_m, sides=TREE_CROWN_SIDES):
    return [
        (cx + radius_m * math.cos(2.0 * math.pi * i / sides),
         cy + radius_m * math.sin(2.0 * math.pi * i / sides))
        for i in range(sides)
    ]


def generate_vegetation_mesh(lat, lon, radius_m, north_offset_deg=0.0, ground_z_ref=None,
                              self_footprint=None, elevation_lookup=None):
    """Maillage de végétation dans le repère local de l'étude.

    Retourne {'vertices', 'triangles', 'warnings', 'stats'} — chaque triangle
    porte `k` (transmittance) et `obj` (indice de l'objet auquel il appartient).
    `obj` est indispensable : un rayon traversant un arbre touche DEUX faces, et
    sans regroupement par objet la transmittance serait appliquée deux fois.

    Les deux sources sont interrogées et CUMULÉES : seule OSM connaît l'arbre
    isolé, seule l'IGN couvre proprement les masses boisées françaises."""
    bbox = bbox_from_radius(lat, lon, radius_m)
    warnings = []
    zones, trees = [], []
    n_ign = n_osm = 0

    if is_in_france(lat, lon):
        try:
            ign_zones = fetch_ign_vegetation(bbox, warnings)
            zones.extend(ign_zones)
            n_ign = len(ign_zones)
        except GeodataError as exc:
            warnings.append(f"Végétation IGN indisponible ({exc}).")

    try:
        osm_trees, osm_zones = fetch_osm_vegetation(bbox)
        trees.extend(osm_trees)
        n_osm = len(osm_trees) + len(osm_zones)
        # Les zones boisées OSM ne sont reprises que hors de France : sur le
        # territoire, la BD TOPO les couvre mieux et les deux se recouvriraient.
        if not is_in_france(lat, lon):
            zones.extend(osm_zones)
    except GeodataError as exc:
        warnings.append(f"Végétation OpenStreetMap indisponible ({exc}).")

    objects = []
    for zone in zones:
        clat, clon = _footprint_center(zone['footprint_latlon'])
        zone['point_latlon'] = (clat, clon)
        x, y = local_xy(clat, clon, lat, lon)
        objects.append((math.hypot(x, y), 'zone', zone))
    for tree in trees:
        tree['point_latlon'] = (tree['lat'], tree['lon'])
        x, y = local_xy(tree['lat'], tree['lon'], lat, lon)
        objects.append((math.hypot(x, y), 'tree', tree))
    objects.sort(key=lambda o: o[0])

    # Altitude de base : ni la couche IGN `zone_de_vegetation` ni OpenStreetMap
    # ne portent d'altitude. Le plafond est appliqué AVANT, pour n'interroger
    # l'altimétrie que sur ce qu'on garde.
    kept = [item for _d, _k, item in objects[:MAX_VEGETATION_OBJECTS]]
    base_z_by_object = resolve_base_z(
        kept, ground_z_ref, elevation_lookup, warnings, label="élément(s) de végétation",
    )

    vertices, triangles = [], []
    transmittances = []
    n_used = 0
    n_skipped = 0
    for obj_rank, (_dist, kind, item) in enumerate(objects):
        if obj_rank >= len(base_z_by_object):
            n_skipped += 1
            continue
        if kind == 'zone':
            footprint_xy = [
                _rotate_xy(*local_xy(plat, plon, lat, lon), north_offset_deg)
                for plat, plon in item['footprint_latlon']
            ]
        else:
            cx, cy = _rotate_xy(*local_xy(item['lat'], item['lon'], lat, lon), north_offset_deg)
            footprint_xy = _regular_polygon_xy(cx, cy, item['radius_m'])

        parts, status = resolve_against_self(footprint_xy, self_footprint)
        if status in ('self', 'degenerate'):
            n_skipped += 1
            continue

        pieces = []
        try:
            for part in parts:
                pieces.append(extrude_polygon_mesh(part, item['height_m']))
        except GeodataError:
            continue
        added_v = sum(len(v) for v, _f in pieces)
        added_f = sum(len(f) for _v, f in pieces)
        if (len(vertices) + added_v > geometry.MAX_VERTICES
                or len(triangles) + added_f > geometry.MAX_TRIANGLES):
            n_skipped += 1
            break

        base_z = base_z_by_object[obj_rank]
        # UN SEUL `obj` pour toutes les parts d'un même élément rogné.
        obj_index = len(transmittances)
        for v, f in pieces:
            offset = len(vertices)
            vertices.extend([vx, vy, vz + base_z] for vx, vy, vz in v)
            triangles.extend(
                {'v': [i0 + offset, i1 + offset, i2 + offset], 'k': item['k'], 'obj': obj_index}
                for i0, i1, i2 in f
            )
        transmittances.append(item['k'])
        n_used += 1

    if n_skipped:
        warnings.append(
            f"{n_skipped} élément(s) de végétation ignoré(s) (limite de maillage) — "
            "réduire le rayon pour en inclure davantage."
        )
    if n_used:
        warnings.append(
            "Végétation traitée comme un écran à transmittance CONSTANTE : les arbres à feuilles "
            "caduques sont modélisés en feuilles toute l'année, ce qui surestime l'ombrage hivernal."
        )

    return {
        'vertices': vertices, 'triangles': triangles, 'warnings': warnings,
        'stats': {'vegetation_used': n_used, 'vegetation_ign': n_ign,
                  'vegetation_osm': n_osm, 'vegetation_skipped': n_skipped},
    }
