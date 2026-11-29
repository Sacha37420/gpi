"""
Petits calculs géographiques partagés par les sources d'enrichissement.

`get_bbox` existait en double, dans `api_dpe_tertiaire.py` et nulle part
ailleurs alors que le RNB en a besoin aussi : interrogé sans filtre, il répond
lui-même ne connaître que `bbox`, `insee_code` et `cle_interop_ban`. La
fonction remonte donc ici.

`distance_m` sert à départager deux candidats : un DPE dont le point est à
8 mètres du bâtiment est une meilleure preuve qu'un DPE à 90 mètres, et c'est
une information que l'ancien code jetait.
"""

import math

#: Rayon moyen de la Terre, en mètres. Suffisant pour des distances de
#: quelques dizaines de mètres entre un bâtiment et un point de diagnostic.
RAYON_TERRE_M = 6_371_000.0


def get_bbox(lat, lon, delta_m):
    """Boîte englobante carrée de `delta_m` autour d'un point.

    Rend `[lon_min, lat_min, lon_max, lat_max]`, l'ordre attendu par les API
    ADEME et RNB. Un degré de latitude vaut environ 111 km ; un degré de
    longitude, la même chose multipliée par le cosinus de la latitude.
    """
    delta_deg_lat = delta_m / 111000.0
    delta_deg_lon = delta_m / (111000.0 * math.cos(math.radians(lat)))
    return [lon - delta_deg_lon, lat - delta_deg_lat, lon + delta_deg_lon, lat + delta_deg_lat]


def bbox_str(lat, lon, delta_m):
    """`get_bbox` sérialisée pour une URL, coordonnées arrondies à 8 décimales."""
    return ",".join(str(round(x, 8)) for x in get_bbox(lat, lon, delta_m))


def distance_m(lat1, lon1, lat2, lon2):
    """Distance orthodromique entre deux points, en mètres. `None` si incalculable.

    Formule de haversine. On rend `None` plutôt que 0 quand une coordonnée
    manque : une distance inconnue n'est pas une distance nulle, et la
    confondre ferait passer un candidat sans position pour le plus proche.
    """
    try:
        phi1, phi2 = math.radians(float(lat1)), math.radians(float(lat2))
        dphi = phi2 - phi1
        dlambda = math.radians(float(lon2) - float(lon1))
    except (TypeError, ValueError):
        return None

    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * RAYON_TERRE_M * math.asin(math.sqrt(min(1.0, a)))


def as_float(valeur):
    """Lit une coordonnée, qu'elle vienne de la base en texte ou en nombre.

    Les colonnes `_latitude_` / `_longitude_` du parc sont parfois peuplées
    depuis un import Excel et contiennent alors des chaînes, virgule décimale
    comprise.
    """
    if valeur is None:
        return None
    if isinstance(valeur, (int, float)) and not isinstance(valeur, bool):
        return float(valeur)
    texte = str(valeur).strip().replace(",", ".")
    if not texte:
        return None
    try:
        return float(texte)
    except ValueError:
        return None
