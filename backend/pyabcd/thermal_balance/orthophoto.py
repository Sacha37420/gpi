"""Orthophoto IGN de l'emprise d'un environnement (lot 2a).

Extrait de `lidar_source.py` du dépôt bilan-thermique : la récupération de
l'orthophoto (WMS-R de la Géoplateforme) sert dès le chemin de repli, pour
draper la scène, alors que le reste de `lidar_source.py` n'arrive qu'au lot 2b.
Le lot 2b importera d'ici `fetch_orthophoto`, `decode_jpeg` et
`throttled_get` plutôt que de les recopier.

Module pur (aucun modèle Django) ; fait des appels réseau.
"""

import io
import time

import numpy as np
import requests

from .geodata import USER_AGENT, GeodataError

HTTP_TIMEOUT_S = 60

# Espacement minimal entre deux requêtes vers la Géoplateforme : la limite
# annoncée est d'une requête par seconde, avec une tolérance en rafale. Un 429
# est de toute façon réessayé.
MIN_REQUEST_INTERVAL_S = 0.35
MAX_RETRIES = 5

WMS_R_URL = 'https://data.geopf.fr/wms-r'
ORTHO_RGB_LAYER = 'ORTHOIMAGERY.ORTHOPHOTOS'
# Infrarouge couleur : sert à l'albédo (lot 2b), pas au drapage.
ORTHO_IRC_LAYER = 'ORTHOIMAGERY.ORTHOPHOTOS.IRC'
ORTHO_MAX_PX = 2048

_last_request_at = [0.0]


def throttled_get(url, **kwargs):
    """GET avec espacement minimal et reprise sur 429/5xx. `Retry-After` est
    respecté quand le serveur le fournit."""
    headers = {'User-Agent': USER_AGENT, **kwargs.pop('headers', {})}
    last_exc = None
    for attempt in range(MAX_RETRIES):
        wait = _last_request_at[0] + MIN_REQUEST_INTERVAL_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request_at[0] = time.monotonic()
        try:
            resp = requests.get(url, headers=headers, timeout=HTTP_TIMEOUT_S, **kwargs)
        except requests.RequestException as exc:
            last_exc = exc
            time.sleep(1.0 + attempt)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            retry_after = resp.headers.get('Retry-After')
            try:
                delay = float(retry_after) if retry_after else 1.0 + attempt
            except ValueError:
                delay = 1.0 + attempt
            last_exc = requests.HTTPError(f"HTTP {resp.status_code}")
            time.sleep(min(delay, 10.0))
            continue
        resp.raise_for_status()
        return resp
    raise last_exc or requests.HTTPError("échec sans réponse")


def fetch_orthophoto(bbox_l93, layer=ORTHO_RGB_LAYER, px_per_m=4.0):
    """Orthophoto IGN (WMS-R, JPEG) couvrant bbox_l93 = (xmin, ymin, xmax, ymax),
    axes Lambert 93 (x = colonnes, y = lignes vers le HAUT de l'emprise en haut
    de l'image). Retourne (octets JPEG, largeur, hauteur). 20 cm/pixel natifs ;
    on s'en tient par défaut à 25 cm, plafonné à ORTHO_MAX_PX de côté."""
    xmin, ymin, xmax, ymax = bbox_l93
    width = max(16, min(ORTHO_MAX_PX, int(round((xmax - xmin) * px_per_m))))
    height = max(16, min(ORTHO_MAX_PX, int(round((ymax - ymin) * px_per_m))))
    params = {
        'SERVICE': 'WMS', 'VERSION': '1.3.0', 'REQUEST': 'GetMap', 'LAYERS': layer,
        'FORMAT': 'image/jpeg', 'STYLES': '', 'CRS': 'EPSG:2154',
        'BBOX': f'{xmin},{ymin},{xmax},{ymax}', 'WIDTH': str(width), 'HEIGHT': str(height),
    }
    try:
        resp = throttled_get(WMS_R_URL, params=params)
    except requests.RequestException as exc:
        raise GeodataError(f"Orthophoto IGN injoignable ({exc}).") from exc
    if not resp.headers.get('content-type', '').startswith('image/'):
        raise GeodataError(f"Orthophoto IGN : réponse inattendue ({resp.text[:200]}).")
    return resp.content, width, height


def decode_jpeg(data):
    """Octets JPEG → tableau numpy (h, w, 3) uint8, ligne 0 = HAUT de l'image."""
    from PIL import Image
    return np.asarray(Image.open(io.BytesIO(data)).convert('RGB'))
