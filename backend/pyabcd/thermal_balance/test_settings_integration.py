#!/usr/bin/env python3
"""
Passé sur le devbox le 2026-10-07 (4 scénarios : les trois du lot 10, à
leur première exécution, et les seuils de minceur du lot 12).

Tests d'intégration des réglages d'administration : plafond de triangles
(lot 10) et seuils e_min / h_min (lot 12, D31) — `settings_store` et
`tb_setting`. Nécessite une base Postgres migrée jusqu'à 0010. Même convention que les autres scripts : transactions
annulées, aucun résidu.

Exécution, depuis `backend/` :
    python pyabcd/thermal_balance/test_settings_integration.py
"""
import os
import sys
import traceback

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from django.db import transaction  # noqa: E402

from pyabcd.models import ThermalSetting  # noqa: E402
from pyabcd.thermal_balance import settings_store as ss  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


class _Rollback(Exception):
    pass


def _scenario(fn):
    print(f"--- {fn.__name__} ---")
    try:
        with transaction.atomic():
            fn()
            raise _Rollback()
    except _Rollback:
        pass
    except Exception:
        failures.append(f"{fn.__name__} : exception inattendue\n{traceback.format_exc()}")


def scenario_defaut_sans_ligne():
    ThermalSetting.objects.filter(key=ss.KEY_MAX_TRIANGLES).delete()
    # Depuis le 2026-10-07, le défaut n'est plus le plafond d'architecture.
    check("défaut : 20 000, pas le plafond", (20_000, 200_000),
          (ss.max_triangles(), ss.MAX_TRIANGLES_CEILING))
    described = ss.describe()
    check("défaut : non surchargé", False, described['is_overridden'])
    check("défaut : bornes rendues",
          (ss.MAX_TRIANGLES_MIN, ss.MAX_TRIANGLES_CEILING, ss.DEFAULT_MAX_TRIANGLES),
          (described['max_triangles_min'], described['max_triangles_ceiling'],
           described['max_triangles_default']))


def scenario_reglage_et_bornes():
    ss.set_max_triangles(8000, updated_by='admin@test')
    check("réglé : valeur lue", 8000, ss.max_triangles())
    described = ss.describe()
    check("réglé : surchargé, par qui", (True, 'admin@test'),
          (described['is_overridden'], described['updated_by']))
    ss.set_max_triangles(150_000)  # au-delà de l'ancien plafond de 20 000
    check("réglé : au-delà de 20 000", 150_000, ss.max_triangles())
    ss.set_max_triangles('12000')  # un entier en texte passe
    check("réglé : texte accepté", 12000, ss.max_triangles())
    for raw in (ss.MAX_TRIANGLES_MIN - 1, ss.MAX_TRIANGLES_CEILING + 1, 'beaucoup', None):
        try:
            ss.set_max_triangles(raw)
            failures.append(f"set_max_triangles({raw!r}) : ValueError attendue")
        except ValueError:
            pass
    check("refus : la valeur n'a pas bougé", 12000, ss.max_triangles())


def scenario_valeur_illisible_en_base():
    # Une ligne modifiée à la main ne doit pas bloquer tout calcul.
    ThermalSetting.objects.update_or_create(key=ss.KEY_MAX_TRIANGLES,
                                            defaults={'value': 'cassé'})
    check("illisible : retombe sur le défaut", ss.DEFAULT_MAX_TRIANGLES, ss.max_triangles())
    # Et une valeur hors bornes écrite à la main est bornée à la lecture.
    ThermalSetting.objects.update_or_create(key=ss.KEY_MAX_TRIANGLES,
                                            defaults={'value': 9_999_999})
    check("hors bornes en base : bornée", ss.MAX_TRIANGLES_CEILING, ss.max_triangles())


def scenario_seuils_de_minceur():
    # Lot 12 (D31) : e_min et h_min, défauts arbitrés 1,0 et 1,8 m.
    ThermalSetting.objects.filter(key__in=(ss.KEY_E_MIN, ss.KEY_H_MIN)).delete()
    check("seuils : défauts", (1.0, 1.8), ss.thin_thresholds())
    check("seuils : non surchargés", False, ss.describe()['thin_is_overridden'])
    ss.set_thin_thresholds(0.8, None, updated_by='admin@test')
    check("seuils : e_min seul", (0.8, 1.8), ss.thin_thresholds())
    ss.set_thin_thresholds(None, '2.2')
    check("seuils : h_min en texte", (0.8, 2.2), ss.thin_thresholds())
    for e_min, h_min in ((0.2, None), (2.1, None), (None, 0.9), (None, 2.6), ('mince', None), (1.0, 3.0)):
        try:
            ss.set_thin_thresholds(e_min, h_min)
            failures.append(f"set_thin_thresholds({e_min!r}, {h_min!r}) : ValueError attendue")
        except ValueError:
            pass
    # (1.0, 3.0) : h_min refusé, e_min pas écrit pour autant.
    check("seuils : refus sans écriture partielle", (0.8, 2.2), ss.thin_thresholds())
    ThermalSetting.objects.update_or_create(key=ss.KEY_E_MIN, defaults={'value': 'cassé'})
    check("seuils : illisible, défaut", 1.0, ss.thin_thresholds()[0])
    check("seuils : décrits", True, ss.describe()['thin_is_overridden'])


def scenario_grille_d_ombrage():
    # Lot 13 (D26) : pas de la grille d'ombrage, 15° par défaut.
    ThermalSetting.objects.filter(key=ss.KEY_GRID_STEP).delete()
    check("grille : défaut 15°", 15.0, ss.grid_step())
    ss.set_grid_step('2.5', updated_by='admin@test')
    check("grille : 2,5° en texte", 2.5, ss.grid_step())
    for raw in (7, 0, 'fin', None):
        try:
            ss.set_grid_step(raw)
            failures.append(f"set_grid_step({raw!r}) : ValueError attendue")
        except ValueError:
            pass
    check("grille : refus sans écriture", 2.5, ss.grid_step())
    ThermalSetting.objects.update_or_create(key=ss.KEY_GRID_STEP, defaults={'value': 3})
    check("grille : hors liste en base, défaut", 15.0, ss.grid_step())
    check("grille : décrite", ([15.0, 10.0, 5.0, 2.5], 15.0),
          (ss.describe()['shadow_grid_steps'], ss.describe()['shadow_grid_step_deg']))


if __name__ == '__main__':
    for scenario in (scenario_defaut_sans_ligne, scenario_reglage_et_bornes,
                     scenario_valeur_illisible_en_base, scenario_seuils_de_minceur,
                     scenario_grille_d_ombrage):
        _scenario(scenario)
    if failures:
        print(f"\n{len(failures)} ÉCHEC(S) :")
        for failure in failures:
            print(f"  - {failure}")
        sys.exit(1)
    print("\nTous les scénarios d'intégration du réglage sont passés.")
