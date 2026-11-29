#!/usr/bin/env python3
"""Poids de la réponse de `v1/thermalbalanceresultsget` (lot 6, to_do § 9, point 10).

Lecture seule : construit la réponse que renverrait l'endpoint pour une étude
déjà calculée, sans passer par HTTP (ni jeton, ni droits), et donne son poids
total puis partie par partie, à côté de ce qui n'est **pas** envoyé (série
horaire, ombrage).

Exécution, depuis `backend/` (Linux) :
    venv/bin/python pyabcd/thermal_balance/measure_results.py ETUDE
Exemple :
    venv/bin/python pyabcd/thermal_balance/measure_results.py 152
"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from pyabcd.models import ThermalBuilding, ThermalResult, ThermalShading, ThermalStudy  # noqa: E402
from pyabcd.thermal_balance import calculation as calc  # noqa: E402


def size_kb(value):
    return len(json.dumps(value).encode()) / 1000.0


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    study = ThermalStudy.objects.get(pk=int(sys.argv[1]))
    payload = calc.describe_results(study)
    if payload is None:
        print(f"Étude {study.pk} : aucun résultat — lancez d'abord un calcul depuis la page Calcul.")
        sys.exit(1)
    facts = calc.prerequisite_facts(study)
    response = {'ok': True, 'study_id': study.pk, 'can_write': True,
                'prerequisites': {'ready': True, 'missing': calc.missing_prerequisites(facts),
                                  'shading_stale': facts['shading_stale']},
                'result': payload, 'job': None}
    flux = payload['flux']
    print(f"Étude {study.pk} — {payload['params'].get('n_triangles')} triangles, calculée le "
          f"{payload['computed_at']}, {'périmée' if payload['stale'] else 'à jour'}")
    print(f"Réponse complète : {size_kb(response):8.1f} ko")
    print(f"  indicateurs       {size_kb(payload['indicators']):8.1f} ko")
    print(f"  paramètres        {size_kb(payload['params']):8.1f} ko")
    print(f"  flux d'hiver      {size_kb(flux['winter']):8.1f} ko")
    print(f"  flux d'été        {size_kb(flux['summer']):8.1f} ko")
    print(f"  aires             {size_kb(flux['area_m2']):8.1f} ko")
    print(f"  maillage          {size_kb(flux['mesh']):8.1f} ko")
    series = ThermalResult.objects.filter(study=study).values_list('series', flat=True).first()
    # Lot 13 : l'ombrage est en binaire (tb_shading) ; meta donne sa taille.
    shading_meta = ThermalShading.objects.filter(study=study).values_list('meta', flat=True).first() or {}
    legacy = ThermalBuilding.objects.filter(study=study).values_list('sun_visibility', flat=True).first()
    print("Non envoyés :")
    print(f"  série horaire     {size_kb(series or {}):8.1f} ko")
    print(f"  ombrage binaire   {shading_meta.get('bytes', 0) / 1024:8.1f} ko compressés "
          f"({shading_meta.get('raw_bytes', 0) / 1024:.1f} ko bruts, pas {shading_meta.get('grid_step_deg', '?')}°)")
    if legacy:
        print(f"  ombrage JSON      {size_kb(legacy):8.1f} ko (d'avant le lot 13, converti au prochain calcul)")


if __name__ == "__main__":
    main()
