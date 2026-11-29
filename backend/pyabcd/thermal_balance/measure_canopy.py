#!/usr/bin/env python3
"""Mesure de précision de l'ombrage (lot 13, D26) — quel pas de grille retenir.

Une fenêtre sud sous une casquette, sur une année, comparée entre :

- le mode `realtime` du solveur (un rayon à la position EXACTE du soleil à
  chaque heure) — la référence ;
- la grille précalculée à 15°, 10°, 5° et 2,5°, lue en bilinéaire, cases
  limitées à la course du soleil (`simulation.compute_shading`) ;
- la formule analytique d'une casquette infinie : profondeur d'ombre
  `p · tan(angle de profil)`, part ensoleillée `1 − ombre / hauteur`.

Cas synthétique, sans base : pièce de 6 × 5 × 3 m, fenêtre sud de 2 × 1,2 m
(allège à 1 m), casquette de `p` m au ras du linteau, longue de 46 m (infinie
à l'échelle de la fenêtre), vitrage maillé à `MAILLE` m. Direct seul
(e_dir = 800 W/m² soleil levé, aucun diffus, aucun sol) : le solaire
transmis ne dépend alors que de la part ensoleillée de la vitre, ce que
mesurent les trois méthodes. Critère du to_do : on retient le pas le plus
grossier dont l'écart à la référence sur `solar_transmitted_kwh` est sous 2 %.

Exécution, depuis `backend/` (Linux) :
    venv/bin/python pyabcd/thermal_balance/measure_canopy.py [LATITUDE] [PROFONDEUR] [MAILLE]
Exemple :
    venv/bin/python pyabcd/thermal_balance/measure_canopy.py 47.4 1.0 0.1
"""
import math
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

import shapely.geometry as sg  # noqa: E402

from pyabcd.thermal_balance import building_solver as bs  # noqa: E402
from pyabcd.thermal_balance import geometry  # noqa: E402
from pyabcd.thermal_balance import openings as op  # noqa: E402
from pyabcd.thermal_balance import scene_objects as so  # noqa: E402
from pyabcd.thermal_balance import simulation as sim  # noqa: E402

WALL = [{'e': 0.05, 'lam': 0.15, 'rho': 500.0, 'c': 1600.0, 'tau': 0.0, 'r': 0.3, 'alpha': 0.7}]
GLASS = [{'e': 0.004, 'lam': 1.0, 'rho': 2500.0, 'c': 750.0, 'tau': 0.87, 'r': 0.07, 'alpha': 0.06}]
LAYERS = {1: WALL, 2: GLASS}
E_DIR = 800.0
STEPS = (15.0, 10.0, 5.0, 2.5)
TOLERANCE = 0.02
SILL, WIN_H, WIN_W = 1.0, 1.2, 2.0
LENGTH, DEPTH, HEIGHT = 6.0, 5.0, 3.0


def envelope(depth, mesh):
    """Pièce, fenêtre sud, casquette au ras du linteau ; vitrage maillé fin."""
    vertices, triangles = so.prism_solid(sg.box(0, 0, LENGTH, DEPTH), 0.0, HEIGHT)
    planes = op.facade_planes(vertices, triangles)
    south = next(g for g, pl in planes.items() if pl['n'][1] < -0.99)
    plane = planes[south]
    s0 = LENGTH / 2.0 - WIN_W / 2.0
    # s croît vers la droite vu de l'extérieur (vers +x pour la façade sud).
    window = {'label': 'window', 's0': s0, 't0': SILL, 's1': s0 + WIN_W, 't1': SILL + WIN_H}
    vertices, triangles, inserted, _reason = op.insert_openings(vertices, triangles, south, plane, [window], 2)
    assert inserted, "fenêtre non insérée"
    for t in triangles:
        t.setdefault('paroi_model_id', 1)
        if t.get('paroi_model_id') is None:
            t['paroi_model_id'] = 1
    top = SILL + WIN_H
    base = len(vertices)
    vertices = vertices + [[-20.0, 0.0, top], [LENGTH + 20.0, 0.0, top],
                           [LENGTH + 20.0, -depth, top], [-20.0, -depth, top]]
    for v in ([base, base + 2, base + 1], [base, base + 3, base + 2]):
        triangles.append({'v': v, 'group': 'appendice_1', 'boundary': 'appendage', 'paroi_model_id': 1})
    vertices, triangles = geometry.refine_envelope(
        vertices, triangles, math.inf, fine_edge_length=mesh,
        is_fine=lambda t: (t.get('group') or '').startswith('vitrage_'))
    return {'vertices': vertices, 'triangles': geometry.compute_envelope_geometry(vertices, triangles)}


def year_weather(latitude):
    """8 760 heures en temps solaire vrai : direct seul, soleil levé."""
    phi = math.radians(latitude)
    points = []
    for day in range(365):
        decl = math.radians(23.45 * math.sin(math.radians(360.0 * (284 + day + 1) / 365.0)))
        for hour in range(24):
            h = math.radians(15.0 * (hour + 0.5 - 12.0))
            sin_el = math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.cos(h)
            el = math.degrees(math.asin(max(-1.0, min(1.0, sin_el))))
            az = math.degrees(math.atan2(-math.sin(h), math.tan(decl) * math.cos(phi)
                                         - math.sin(phi) * math.cos(h))) % 360.0
            points.append({'t_ext': 10.0, 'sun_azimuth': az, 'sun_elevation': el,
                           'e_dir': E_DIR if el > 0 else 0.0, 'e_dif': 0.0})
    return points


def analytic_kwh(weather, depth, glazed_area):
    """Casquette infinie au ras du linteau : part ensoleillée 1 − p·tan(α)/H."""
    tau = 0.87
    total = 0.0
    for p in weather:
        el, az = p['sun_elevation'], p['sun_azimuth']
        if el <= 0:
            continue
        cos_rel = math.cos(math.radians(az - 180.0))
        d = (math.sin(math.radians(az)) * math.cos(math.radians(el)),
             math.cos(math.radians(az)) * math.cos(math.radians(el)), math.sin(math.radians(el)))
        cos_theta = -d[1]                      # normale de la façade sud : (0, −1, 0)
        if cos_theta <= 0 or cos_rel <= 0:
            continue
        tan_profile = math.tan(math.radians(el)) / cos_rel
        sunlit = min(1.0, max(0.0, 1.0 - depth * tan_profile / WIN_H))
        total += E_DIR * cos_theta * sunlit * glazed_area * tau
    return total / 1000.0   # Wh → kWh (pas d'une heure)


def solar_kwh(env, weather, sun_visibility=None, realtime=False):
    payload = {'dx_max': 0.02, 'h_e': 22.0, 't_init': 10.0, 'weather': weather,
               'interior': {'mode': 'free', 'h_i': 8.0, 'c_air_int': 500_000.0},
               'shadow_mode': 'realtime' if realtime else 'precomputed'}
    result = bs.run_building_simulation(env, LAYERS, sun_visibility, payload)
    return result['balance']['solar_transmitted_kwh']


def main():
    latitude = float(sys.argv[1]) if len(sys.argv) > 1 else 47.4
    depth = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
    mesh = float(sys.argv[3]) if len(sys.argv) > 3 else 0.1
    env = envelope(depth, mesh)
    glazing = [t for t in env['triangles'] if (t.get('group') or '').startswith('vitrage_')]
    glazed_area = sum(t['area'] for t in glazing)
    weather = year_weather(latitude)
    print(f"Latitude {latitude}°, casquette {depth} m, vitrage {glazed_area:.2f} m² en {len(glazing)} triangles "
          f"({len(env['triangles'])} au total), {sum(p['e_dir'] > 0 for p in weather)} heures de soleil")

    # La référence rejoue un rayon par triangle et par heure : le garde-fou du
    # mode temps réel est levé pour cette mesure seulement.
    bs.MAX_REALTIME_RAYCAST_OPS = 10 ** 9
    start = time.monotonic()
    reference = solar_kwh(env, weather, realtime=True)
    rows = [('temps réel (référence)', reference, time.monotonic() - start, None)]
    for step in STEPS:
        start = time.monotonic()
        shading = sim.compute_shading(env, grid_step_deg=step, latitude_deg=latitude)
        shading_s = time.monotonic() - start
        value = solar_kwh(env, weather, sun_visibility=shading)
        rows.append((f"grille {step:g}°", value, time.monotonic() - start,
                     f"{shading['cells_computed']}/{shading['cells_total']} cases, ombrage {shading_s:.1f} s"))
    analytic = analytic_kwh(weather, depth, glazed_area)

    print()
    print(f"{'méthode':<24} {'solaire transmis':>17} {'écart réf.':>11} {'écart analyt.':>14} {'durée':>8}")
    for label, value, seconds, note in rows:
        print(f"{label:<24} {value:14.2f} kWh {100 * (value - reference) / reference:+10.2f} % "
              f"{100 * (value - analytic) / analytic:+13.2f} % {seconds:7.1f}s  {note or ''}")
    print(f"{'formule analytique':<24} {analytic:14.2f} kWh {100 * (analytic - reference) / reference:+10.2f} %")

    kept = [(label, value) for label, value, _s, _n in rows[1:] if abs(value - reference) / reference < TOLERANCE]
    print()
    if kept:
        print(f"Pas retenu (le plus grossier sous {100 * TOLERANCE:g} % de la référence) : {kept[0][0]}.")
    else:
        print(f"Aucun pas sous {100 * TOLERANCE:g} % de la référence : affiner la maille du vitrage, ou revoir la "
              "lecture de la grille.")
    print("L'écart à la formule analytique mesure la maille (une part ensoleillée par triangle) et la "
          "casquette finie ; l'écart à la référence, la grille seule.")


if __name__ == "__main__":
    main()
