#!/usr/bin/env python3
"""Mesure d'une génération LiDAR HD (lot 2b, to_do § 9, point 2).

Le chemin LiDAR ne s'active (réglage THERMAL_LIDAR_ENABLED) qu'une fois sa
mémoire mesurée dans la limite réelle du pod. Ce script joue la génération
LiDAR complète — réseau compris — autour d'un point, **sans rien écrire en
base**, et rend, étape par étape, la durée écoulée et le pic de mémoire du
processus (`ru_maxrss`, le maximum atteint depuis le démarrage : il ne
redescend jamais), puis le volume du résultat.

Il ne se replie pas : une erreur du chemin LiDAR est affichée telle quelle,
c'est ce qu'on veut voir ici.

Exécution, depuis `backend/` (Linux) :
    venv/bin/python pyabcd/thermal_balance/measure_lidar.py LAT LON [RAYON_M]
Exemple :
    venv/bin/python pyabcd/thermal_balance/measure_lidar.py 47.3940 0.6890 250
"""
import json
import os
import resource
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from pyabcd.thermal_balance import services  # noqa: E402


def peak_mb():
    # Linux : kilo-octets.
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    lat, lon = float(sys.argv[1]), float(sys.argv[2])
    radius = float(sys.argv[3]) if len(sys.argv) > 3 else 250.0
    start = time.monotonic()
    print(f"Point {lat}, {lon} — rayon {radius:.0f} m — mémoire au départ {peak_mb():.0f} Mo")
    print(f"{'étape':<34} {'temps':>8} {'pic mémoire':>12}")

    last = [None]

    def report(stage, pct):
        if stage != last[0]:
            last[0] = stage
            label = services.STAGE_LABELS.get(stage, stage)[:34]
            print(f"{label:<34} {time.monotonic() - start:7.1f}s {peak_mb():10.0f} Mo", flush=True)

    objects, ground_z, stats, warnings, meta, ground_albedo = services.lidar_objects(
        lat, lon, radius, True, True, report,
    )
    elapsed = time.monotonic() - start
    payload = len(json.dumps(objects, ensure_ascii=False).encode())
    print()
    print(f"Terminé en {elapsed:.1f} s — pic mémoire {peak_mb():.0f} Mo")
    print(f"Dalles : {', '.join(meta.get('tiles', []))} (relevé {', '.join(meta.get('acquisition', []))})")
    print(f"Points lus : {stats.get('points_used')} ; téléchargé : {stats.get('lidar_mb')} Mo "
          f"en {stats.get('lidar_requests')} requêtes")
    print(f"Objets : {len(objects)} — bâtiments {sum(o['kind'] == 'building' for o in objects)}, "
          f"arbres {sum(o['kind'] == 'vegetation' for o in objects)} ; "
          f"triangles {sum(len(o['triangles']) for o in objects)}")
    print(f"Recalage global des emprises : {stats.get('global_shift_m')} m ; "
          f"couverture du toit avant / après : {stats.get('cover_before')} / {stats.get('cover_after')}")
    print(f"Objets en JSON (réponse de la page) : {payload / 1e6:.1f} Mo ; "
          f"grille d'albédo : {'oui' if ground_albedo else 'non'}")
    for w in warnings:
        print(f"  - {w}")


if __name__ == "__main__":
    main()
