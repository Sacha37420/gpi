#!/usr/bin/env python3
"""Accès sortant vers les services du module (lot 7, to_do § 9, point 6).

Une requête par service que le module interroge réellement, avec son
User-Agent, sans rien écrire en base : statut HTTP, durée, taille. À lancer
dans le pod de l'API (recette, production) pour savoir si le cluster joint
chacun d'eux — l'image `python:3.12-slim` n'a pas forcément `curl`.

Point interrogé : celui de l'étude 152 du devbox (47.420771, 0.0700464), en
métropole et couvert par le LiDAR HD ; un autre peut être passé en argument.

Exécution, depuis le dossier du backend (`/app` dans le pod, `backend/` sur
le devbox avec `venv/bin/python`) :
    python pyabcd/thermal_balance/check_outbound.py
    python pyabcd/thermal_balance/check_outbound.py 48.8566 2.3522
"""
import os
import sys
import time
from urllib.parse import urlparse

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

import requests  # noqa: E402

from pyabcd.thermal_balance import (  # noqa: E402
    elevation, geodata, lidar_source, orthophoto, scene_objects, weather_source,
)

TIMEOUT_S = 30
DEFAULT_POINT = (47.420771, 0.0700464)


def _bbox(lat, lon, half_deg=0.001):
    return lat - half_deg, lon - half_deg, lat + half_deg, lon + half_deg


def checks(lat, lon):
    s, w, n, e = _bbox(lat, lon)
    l93 = scene_objects.LocalFrame(lat, lon).l93_bbox(50.0)
    # Ordre lon,lat, comme le module (geodata.fetch_ign_buildings,
    # lidar_source.fetch_lidar_tiles) : en lat,lon, la Géoplateforme répond 200
    # avec une liste vide, et la dalle LiDAR ne serait jamais testée.
    wfs = {'SERVICE': 'WFS', 'VERSION': '2.0.0', 'REQUEST': 'GetFeature', 'OUTPUTFORMAT': 'application/json',
           'SRSNAME': 'EPSG:4326', 'BBOX': f'{w},{s},{e},{n},EPSG:4326', 'COUNT': 5}
    return [
        ("BD TOPO (WFS Géoplateforme)", 'GET', geodata.IGN_WFS_URL,
         {**wfs, 'TYPENAMES': geodata.IGN_TYPENAME}, None),
        ("Index LiDAR HD (WFS Géoplateforme)", 'GET', geodata.IGN_WFS_URL,
         {**wfs, 'TYPENAMES': lidar_source.LIDAR_INDEX_TYPENAME}, None),
        # Mêmes paramètres que orthophoto.fetch_orthophoto : Lambert 93, et non
        # EPSG:4326 (lat,lon en WMS 1.3.0), que le WMS-R a refusé en 400.
        ("Orthophoto (WMS-R Géoplateforme)", 'GET', orthophoto.WMS_R_URL,
         {'SERVICE': 'WMS', 'VERSION': '1.3.0', 'REQUEST': 'GetMap', 'LAYERS': orthophoto.ORTHO_RGB_LAYER,
          'STYLES': '', 'CRS': 'EPSG:2154', 'BBOX': ','.join(f'{c:.2f}' for c in l93),
          'WIDTH': 64, 'HEIGHT': 64, 'FORMAT': 'image/jpeg'}, None),
        ("Altimétrie IGN (RGE ALTI)", 'GET', elevation.IGN_ELEVATION_URL,
         {'lon': f'{lon:.6f}', 'lat': f'{lat:.6f}', 'resource': elevation.IGN_RESOURCE, 'zonly': 'true'}, None),
        ("Open-Meteo Elevation", 'GET', elevation.OPEN_METEO_ELEVATION_URL,
         {'latitude': lat, 'longitude': lon}, None),
        ("OpenStreetMap (Overpass)", 'POST', geodata.OVERPASS_URL, None,
         {'data': f'[out:json][timeout:25];way["building"]({s},{w},{n},{e});out ids;'}),
        ("PVGIS TMY (JRC)", 'GET', weather_source.PVGIS_TMY_URL,
         {'lat': lat, 'lon': lon, 'outputformat': 'json'}, None),
        ("Open-Meteo Archive", 'GET', weather_source.OPEN_METEO_ARCHIVE_URL,
         {'latitude': lat, 'longitude': lon, 'start_date': '2025-01-01', 'end_date': '2025-01-02',
          'hourly': 'temperature_2m'}, None),
    ]


def probe(label, method, url, params, data, headers=None):
    start = time.monotonic()
    try:
        resp = requests.request(method, url, params=params, data=data, timeout=TIMEOUT_S,
                                headers={'User-Agent': geodata.USER_AGENT, **(headers or {})})
        elapsed = time.monotonic() - start
        print(f"{'OK ' if resp.ok else 'ERR'} {resp.status_code:>3}  {elapsed:5.1f} s  "
              f"{len(resp.content) / 1000:8.1f} ko  {label}  ({urlparse(url).netloc})")
        return resp
    except requests.RequestException as exc:
        elapsed = time.monotonic() - start
        print(f"ERR  —   {elapsed:5.1f} s  {'':>11}  {label}  ({urlparse(url).netloc}) : {exc}")
        return None


def main():
    lat, lon = (float(sys.argv[1]), float(sys.argv[2])) if len(sys.argv) >= 3 else DEFAULT_POINT
    print(f"Point {lat}, {lon} — User-Agent « {geodata.USER_AGENT} »")
    index = None
    for label, method, url, params, data in checks(lat, lon):
        resp = probe(label, method, url, params, data)
        if resp is not None and resp.ok and 'LiDAR' in label:
            index = resp
        time.sleep(1.0)  # une requête par seconde : la limite de la Géoplateforme

    # Nuage LiDAR : hôte réel des dalles (lu dans l'index), et une lecture
    # partielle d'un kilo-octet, comme le fait la lecture du nuage.
    try:
        features = index.json().get('features', []) if index is not None else []
    except ValueError:
        features = []
    urls = [f['properties'].get('url_npl') for f in features if f.get('properties', {}).get('url_npl')]
    if urls:
        probe("Dalle LiDAR HD (COPC, lecture partielle)", 'GET', urls[0], None, None,
              headers={'Range': 'bytes=0-1023'})
    else:
        print("—    Dalle LiDAR HD : aucune dalle à ce point (ou index injoignable), non testée.")


if __name__ == '__main__':
    main()
