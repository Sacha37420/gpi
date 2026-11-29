#!/usr/bin/env python3
"""Mesure d'un calcul complet (lot 5, to_do § 9, points 2 et 3).

Le plafond de triangles du module (`simulation.MAX_TRIANGLES`) doit venir
d'une mesure, pas d'une intuition. Ce script lit une étude réelle — enveloppe
configurée, environnement, série météo, consignes — et joue ce que lancera le
lot 6 : ombrage, passe A, passe B, **sans rien écrire en base** (des lectures
seulement). Il rend, étape par étape, la durée écoulée et le pic de mémoire
du processus (`ru_maxrss`, le maximum atteint depuis le démarrage : il ne
redescend jamais), puis le coût par nœud et par heure simulée et ce qu'il
permet d'extrapoler pour fixer le plafond.

Le pod API a 1 CPU et ce calcul n'emploie qu'un cœur : la durée mesurée ici
vaut pour le pod à l'écart de processeur près. L'extrapolation suppose un coût
proportionnel au nombre de nœuds ; la vérifier sur la plus grosse étude
disponible.

Lot 13 (D26) — mesurer avant de promettre 200 000 triangles. Trois options
reconfigurent l'étude **en mémoire** (rien n'est écrit) à partir de son
enveloppe de base et de ses paramètres :
    --maille M            maille générale (m) ;
    --maille-vitrages M   maille des vitrages et appendices (m) ;
    --grille PAS          pas de la grille d'ombrage (15, 10, 5 ou 2,5°),
                          course du soleil limitée à la latitude de l'étude.
Viser 20 000, 50 000 et 100 000 triangles en jouant sur les mailles ; le
script dit le compte obtenu, la taille de l'ombrage binaire, les nœuds au
regard de `MAX_TOTAL_DOF`, la durée et le pic de mémoire de chaque étape.

Exécution, depuis `backend/` (Linux) :
    venv/bin/python pyabcd/thermal_balance/measure_run.py               # études prêtes
    venv/bin/python pyabcd/thermal_balance/measure_run.py ETUDE [HEURES] [--maille M]
                    [--maille-vitrages M] [--grille PAS]
Exemples :
    venv/bin/python pyabcd/thermal_balance/measure_run.py 12
    venv/bin/python pyabcd/thermal_balance/measure_run.py 152 --maille 1 --maille-vitrages 0.2 --grille 5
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

from pyabcd.models import (  # noqa: E402
    ThermalBuilding, ThermalEnvironment, ThermalStudy, ThermalWallModel, ThermalWeather,
)
from pyabcd.thermal_balance import building_config as bc  # noqa: E402
from pyabcd.thermal_balance import shading_store  # noqa: E402
from pyabcd.thermal_balance import simulation as sim  # noqa: E402

YEAR_HOURS = 8760
BUDGETS_MIN = (5, 10, 20)


def peak_mb():
    # Linux : kilo-octets.
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def list_ready():
    """Études qui ont une enveloppe configurée et une série : celles qu'on peut mesurer."""
    print(f"{'étude':>6} {'groupe':>6}  {'site':<18} {'bâtiment':<18} {'triangles':>9} {'heures':>7}  consignes")
    for study in ThermalStudy.objects.order_by('id'):
        building = ThermalBuilding.objects.filter(study=study).first()
        weather = ThermalWeather.objects.defer('series').filter(study=study).first()
        n_tri = len(((building.envelope or {}).get('triangles') or [])) if building else 0
        hours = weather.hours_count if weather else 0
        if not n_tri or not hours:
            continue
        setpoints = (f"{weather.heating_setpoint_c:g} / {weather.cooling_setpoint_c:g} °C"
                     if weather.heating_setpoint_c is not None and weather.cooling_setpoint_c is not None
                     else "à saisir")
        print(f"{study.id:>6} {study.group_id:>6}  {study.id_site[:18]:<18} {study.id_batiment[:18]:<18} "
              f"{n_tri:>9} {hours:>7}  {setpoints}")


def parse_args(argv):
    """(étude, heures, maille, maille des vitrages, pas de grille)."""
    positional, options = [], {}
    names = {'--maille': 'max_edge_m', '--maille-vitrages': 'max_edge_glazing_m', '--grille': 'grid_step'}
    k = 0
    while k < len(argv):
        if argv[k] in names:
            options[names[argv[k]]] = float(argv[k + 1].replace(',', '.'))
            k += 2
        else:
            positional.append(argv[k])
            k += 1
    study_id = int(positional[0])
    hours = int(positional[1]) if len(positional) > 1 else None
    return study_id, hours, options


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        list_ready()
        sys.exit(2)
    study_id, hours, options = parse_args(sys.argv[1:])

    study = ThermalStudy.objects.get(pk=study_id)
    building = ThermalBuilding.objects.defer('sun_visibility').get(study=study)
    weather = ThermalWeather.objects.get(study=study)
    environment = ThermalEnvironment.objects.filter(study=study).first()
    catalogue = {
        m.id: {'name': m.name, 'layers': m.layers, 'frame_u': m.frame_u,
               'frame_fraction': m.frame_fraction, 'is_glazing': m.is_glazing}
        for m in ThermalWallModel.objects.all()
    }
    series = weather.series[:hours] if hours else weather.series
    heating = weather.heating_setpoint_c if weather.heating_setpoint_c is not None else 19.0
    cooling = weather.cooling_setpoint_c if weather.cooling_setpoint_c is not None else 26.0

    start = time.monotonic()
    last = [start]
    print(f"Étude {study.id} (groupe {study.group_id}, site {study.id_site}, bâtiment {study.id_batiment}) — "
          f"{len(series)} heures, consignes {heating:g} / {cooling:g} °C — "
          f"mémoire au départ {peak_mb():.0f} Mo")
    print(f"{'étape':<44} {'durée':>8} {'cumul':>8} {'pic mémoire':>12}")

    def stage(label):
        now = time.monotonic()
        print(f"{label[:44]:<44} {now - last[0]:7.1f}s {now - start:7.1f}s {peak_mb():10.0f} Mo", flush=True)
        duration = now - last[0]
        last[0] = now
        return duration

    envelope = building.envelope
    if 'max_edge_m' in options or 'max_edge_glazing_m' in options:
        # Lot 13 : reconfiguration en mémoire, sous le plafond d'ARCHITECTURE
        # (pas le réglage d'administration) — c'est lui qu'on mesure.
        raw = {**(building.params or {}), **{k: v for k, v in options.items() if k != 'grid_step'}}
        params = bc.validate_params(raw, {mid: {'name': m['name'], 'is_glazing': m['is_glazing']}
                                          for mid, m in catalogue.items()})
        envelope = bc.configure(building.base_envelope, params, max_triangles=sim.MAX_TRIANGLES,
                                latitude_deg=study.georef_lat)
        refine = envelope['openings'].get('refine') or {}
        stage(f"Reconfiguration : {len(envelope['triangles'])} triangles "
              f"({refine.get('fine_triangles', 0)} fins)")

    inputs = sim.solver_inputs(envelope, catalogue, max_triangles=sim.MAX_TRIANGLES)
    stage(f"Entrées du solveur ({inputs['n_triangles']} triangles, {inputs['n_nodes']} nœuds)")

    env_envelope = environment.envelope if environment else None
    generation = (environment.generation if environment else None) or {}
    terrain = sim.terrain_object_ids(environment.scene_objects if environment else ())
    grid_step = options.get('grid_step')
    shading = sim.compute_shading(inputs['envelope'], env_envelope, generation.get('ground_albedo'), terrain,
                                  grid_step_deg=grid_step,
                                  latitude_deg=study.georef_lat if grid_step is not None else None)
    shading_s = stage(f"Ombrage ({len((env_envelope or {}).get('triangles') or [])} triangles d'environnement"
                      + (f", grille {grid_step:g}°, {shading['cells_computed']}/{shading['cells_total']} cases"
                         if grid_step is not None else ", grille 15° d'avant") + ")")
    _data, shading_meta = shading_store.pack(shading)

    durations = {}
    current = [None]

    def progress(name, fraction):
        if name != current[0]:
            if current[0] is not None:
                durations[current[0]] = stage(sim.STAGES[current[0]])
            current[0] = name

    result = sim.run_study(envelope, catalogue, series, weather.series_start, heating, cooling,
                           sun_visibility=shading, progress_cb=progress, max_triangles=sim.MAX_TRIANGLES)
    durations[current[0]] = stage(sim.STAGES[current[0]])
    total_s = time.monotonic() - start

    params, ind = result['params'], result['indicators']
    n_tri, n_nodes, n_hours = params['n_triangles'], params['n_nodes'], params['series']['hours']
    pass_s = (durations.get('pass_a', 0.0) + durations.get('pass_b', 0.0)) / 2.0
    cost_us = pass_s / (n_nodes * n_hours) * 1e6
    print()
    print(f"Terminé en {total_s:.1f} s — pic mémoire {peak_mb():.0f} Mo")
    print(f"Bâtiment : {n_tri} triangles, {n_nodes} nœuds ({n_nodes / n_tri:.1f} par triangle), "
          f"{params['adiabatic_triangles']} triangles mitoyens ({params['adiabatic_area_m2']} m²)")
    print(f"Série : {n_hours} heures du {params['series']['first']} au {params['series']['last']}, "
          f"{params['series']['filled_hours']} comblée(s)")
    print(f"Besoins : chaud {ind['heating_kwh']} kWh, froid {ind['cooling_kwh']} kWh ; "
          f"> 26 °C : {ind['degree_hours']['26']['total_ch']} °C·h, > 28 °C : {ind['degree_hours']['28']['total_ch']} °C·h")
    area = ind['reference_area_m2']
    print(f"Surface de référence : {area} m²{' (estimée)' if ind['reference_area_estimated'] else ''} — "
          f"chaud {ind['heating_kwh_m2']} kWh/m², froid {ind['cooling_kwh_m2']} kWh/m² ; "
          f"volume {(envelope.get('interior') or {}).get('volume_m3')} m³")
    print(f"Bouclage du bilan (passe A) : {ind['balance_a'].get('closure_error_kwh')} kWh")
    print(f"Taille : résultat {len(json.dumps(result).encode()) / 1e6:.2f} Mo (JSON), "
          f"ombrage {shading_meta['bytes'] / 1e6:.2f} Mo binaire compressé "
          f"({shading_meta['raw_bytes'] / 1e6:.2f} Mo bruts)")
    print(f"Nœuds : {n_nodes} sur {sim.bs.MAX_TOTAL_DOF} admis par le solveur "
          f"({100.0 * n_nodes / sim.bs.MAX_TOTAL_DOF:.1f} %)")
    print(f"Solaire transmis (passe A) : {ind['balance_a'].get('solar_transmitted_kwh')} kWh")
    for w in result['warnings']:
        print(f"  - {w}")

    print()
    print(f"Coût d'une passe : {cost_us:.2f} µs par nœud et par heure simulée.")
    print(f"Sur une année ({YEAR_HOURS} h), deux passes, ombrage compris ({shading_s:.0f} s ici, "
          "supposé inchangé) — nœuds et triangles (à la densité de cette étude) qui tiennent en :")
    for minutes in BUDGETS_MIN:
        budget_s = minutes * 60.0 - shading_s
        nodes = int(budget_s / (2.0 * YEAR_HOURS * cost_us * 1e-6)) if budget_s > 0 else 0
        print(f"  {minutes:>3} min : {nodes:>8} nœuds ≈ {int(nodes / (n_nodes / n_tri)):>7} triangles")
    print(f"Plafonds actuels : {sim.MAX_TRIANGLES} triangles (module), "
          f"{sim.bs.MAX_TOTAL_DOF} nœuds (solveur).")


if __name__ == "__main__":
    main()
