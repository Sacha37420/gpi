#!/usr/bin/env python3
"""
Écrit le 2026-10-06, pas encore exécuté.

Tests d'intégration du lot 6 du module « Bilan thermique » : prérequis
manquants et refus lisible, tâche de calcul jouée de bout en bout sur une
petite enveloppe (ombrage enregistré puis repris, flux dans l'ordre des
triangles, mitoyens à zéro), résultat périmé par une modification de
consignes ou d'environnement — y compris pendant le calcul —, étude supprimée
en cours de route, erreur du calcul rapportée telle quelle, droits et 409 si
la plateforme est occupée. Nécessite une vraie base Postgres migrée jusqu'à
0008, avec `pyabcd.usergroup`, les rôles seedés par 0005 et le catalogue de
0007.

Aucun appel réseau : l'environnement est posé à la main (prismes à toit plat),
la série météo est fabriquée (48 heures de janvier).

Même convention que `test_weather_integration.py` : script autonome,
`check` / `failures` / `sys.exit(1)`, chaque scénario dans une transaction
annulée à la fin. Les threads ne démarrent jamais (`transaction.on_commit` dans
une transaction annulée) : la tâche est jouée par `jobs.execute`, synchrone.

Exécution, depuis `backend/` :
    venv/bin/python pyabcd/thermal_balance/test_run_integration.py
"""
import json
import os
import sys
import traceback
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

import shapely.geometry as sg  # noqa: E402
from django.db import connection, transaction  # noqa: E402
from rest_framework.test import APIRequestFactory, force_authenticate  # noqa: E402

from pyabcd.api.v1.Database import BDD_schema_cache as schema_cache  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_results_get import tb_results_get  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_run import tb_run  # noqa: E402
from pyabcd.models import (  # noqa: E402
    Profil, Role, ThermalBuilding, ThermalJob, ThermalResult, ThermalStudy, ThermalWallModel, User,
)
from pyabcd.thermal_balance import calculation as calc  # noqa: E402
from pyabcd.thermal_balance import jobs, services, studies, weather  # noqa: E402
from pyabcd.thermal_balance import scene_objects as so  # noqa: E402
from pyabcd.thermal_balance import simulation as sim  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


class _Rollback(Exception):
    """Fait annuler la transaction d'un scénario, une fois ses vérifications faites."""


def _scenario(fn):
    print(f"--- {fn.__name__} ---")
    try:
        with transaction.atomic():
            # Une vraie tâche en cours sur la base tiendrait le verrou : neutralisée,
            # le temps du scénario seulement.
            ThermalJob.objects.filter(status__in=jobs.ACTIVE_STATUSES).update(status=ThermalJob.DONE)
            fn()
            raise _Rollback()
    except _Rollback:
        pass
    except Exception:
        failures.append(f"{fn.__name__} : exception inattendue\n{traceback.format_exc()}")
    finally:
        schema_cache.clear_all()


# ===========================================================================
# Jeux de données
# ===========================================================================

# Le module est réservé à l'ADMIN (lecture comprise) : ADMIN agit, READER est
# membre du groupe avec un rôle de saisie (CONTRIBUTEUR) et se voit tout refuser,
# OUTSIDER est ADMIN mais hors du groupe.
ADMIN = "admin.tbrun@test.invalid"
READER = "lecteur.tbrun@test.invalid"
OUTSIDER = "dehors.tbrun@test.invalid"

LAT, LON = 47.39, 0.69   # Tours


_groups_made = [0]


def _make_study():
    """Groupe de test, table d'inputs à une ligne, étude ouverte. Rend l'étude."""
    _groups_made[0] += 1
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO pyabcd.usergroup (name, emails, calculation, tablename) "
            "VALUES (%s, %s, '', '') RETURNING id",
            [f"IntegrationTestThermalRun{_groups_made[0]}", f"{ADMIN};{READER}"],
        )
        group_id = cursor.fetchone()[0]
        tablename = f"tbtestrun{group_id}"
        cursor.execute("UPDATE pyabcd.usergroup SET tablename = %s WHERE id = %s", [tablename, group_id])
        cursor.execute(
            f"CREATE TABLE pyabcd.{tablename}inputs (id serial PRIMARY KEY, idsite text, idbatiment text, "
            "idsection text, latitude double precision, longitude double precision)"
        )
        cursor.execute(
            f"INSERT INTO pyabcd.{tablename}inputs (idsite, idbatiment, idsection, latitude, longitude) "
            "VALUES ('S1', 'B1', 'sec1', %s, %s)", [LAT, LON],
        )
    study, _building, _sync = studies.open_study(group_id, 'S1', 'B1', created_by=ADMIN)
    return study


def _rect(x0, y0, x1, y1):
    return sg.Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])


def _building(oid, poly, z0=0.0, z1=6.0):
    verts, tris = so.prism_solid(poly, z0, z1)
    return so.make_object(oid, 'building', 'bdtopo', 'Bâtiment', verts, tris, poly,
                          {'base_z': z0, 'height_m': z1 - z0, 'roof': 'plat', 'distance_m': 0.0})


def _scene():
    """1 contient l'origine ; 2 lui est accolé (son mur commun devient mitoyen) ;
    3 est un obstacle isolé ; 4 est le terrain."""
    terrain = so.make_object(4, 'terrain', 'ign', 'Terrain',
                             [[-50, -50, 0], [50, -50, 0], [50, 50, 0], [-50, 50, 0]],
                             [{'v': [0, 1, 2]}, {'v': [0, 2, 3]}], info={'points': 4})
    return [
        _building(1, _rect(-5, -5, 5, 5), 0, 6),
        _building(2, _rect(5, -5, 12, 5), 0, 3),
        _building(3, _rect(-5, -30, 5, -20), 0, 12),
        terrain,
    ]


def _model_id(prefix, glazing=False):
    model = ThermalWallModel.objects.filter(name__startswith=prefix, is_glazing=glazing).order_by('name').first()
    if model is None:
        raise AssertionError(f"Catalogue tb_wall_model : aucun modèle « {prefix}… » (migration 0007 appliquée ?)")
    return model.pk


def _config(**overrides):
    params = {
        'glazing_pct': 20, 'protected_pct': 0,
        'glazing_model_id': _model_id('Fenêtre double', glazing=True),
        'wall_model_id': _model_id('Mur '), 'roof_model_id': _model_id('Toiture'),
        'floor_model_id': _model_id('Plancher'),
        'ventilation': {'mode': 'rate', 'rate_vol_h': 0.6, 'heat_recovery': 0},
        'c_vol_j_m3k': 1200, 'internal_gains_w_m2': 0,
    }
    params.update(overrides)
    return params


def _series(hours=48):
    """48 heures de janvier (hiver seulement), soleil bas au sud le jour."""
    points = []
    for h in range(hours):
        hour = h % 24
        day = 9 <= hour <= 15
        points.append({
            't_ext': 2.0 + 4.0 * (1 if day else 0), 'sun_azimuth': 180.0 + (hour - 12) * 15.0,
            'sun_elevation': 15.0 if day else -10.0, 'e_dir': 400.0 if day else 0.0,
            'e_dif': 60.0 if day else 0.0, 'wind_m_s': 3.0, 'hour_index': h,
        })
    return points


def _ready_study(setpoints=(19, 26)):
    """Étude prête à calculer : environnement, bâtiment 1 validé (un mitoyen) et
    configuré, série de 48 h, consignes."""
    study = _make_study()
    objects = _scene()
    services.save_environment(study.pk, {'lat': LAT, 'lon': LON, 'radius_m': 100.0, 'include_vegetation': False,
                                         'include_terrain': True, 'terrain_spacing_m': 10.0},
                              objects, 98.0, {'buildings': 3}, [], so.propose_selection(objects))
    study.refresh_from_db()
    services.select_building(study, [1])
    services.configure_building(study, _config())
    start = datetime(weather.NOMINAL_YEAR, 1, 1, tzinfo=weather.LOCAL_TZ)
    weather.save_series(study.pk, weather.SOURCE_TMY, _series(), start, 0, {
        'source': weather.SOURCE_TMY, 'point': {'latitude': LAT, 'longitude': LON}, 'north_offset_deg': 0.0,
        'nominal_year': weather.NOMINAL_YEAR, 'fetched_at': '2026-10-06T08:00:00+00:00',
    })
    if setpoints:
        weather.set_setpoints(study, *setpoints)
    return ThermalStudy.objects.get(pk=study.pk)


def _run(study):
    """Lance et joue un calcul. Rend la tâche relue (None si elle a disparu)."""
    job = jobs.launch(study, calc.JOB_KIND_RUN, calc.run_calculation, created_by=ADMIN)
    jobs.execute(job.pk, calc.run_calculation)
    return ThermalJob.objects.filter(pk=job.pk).first()


def _codes(study):
    return [m['code'] for m in calc.missing_prerequisites(calc.prerequisite_facts(study))]


# ===========================================================================
# Prérequis
# ===========================================================================

def test_prerequis_manquants():
    study = _make_study()
    check("rien de fait", ['environment', 'building', 'weather', 'setpoints'], _codes(study))

    objects = _scene()
    services.save_environment(study.pk, {'lat': LAT, 'lon': LON, 'radius_m': 100.0, 'include_vegetation': False,
                                         'include_terrain': True, 'terrain_spacing_m': 10.0},
                              objects, 98.0, {}, [], so.propose_selection(objects))
    study.refresh_from_db()
    services.select_building(study, [1])
    weather.set_setpoints(study, 19, 26)
    check("bâtiment validé, non configuré ; pas de série", ['building_configured', 'weather'], _codes(study))

    study = _ready_study()
    check("tout est prêt", [], _codes(study))
    facts = calc.prerequisite_facts(study)
    check("ombrage à calculer", True, facts['shading_stale'])

    # Cap du repère changé après la récupération : la série ne vaut plus.
    ThermalStudy.objects.filter(pk=study.pk).update(georef_north_offset_deg=10.0)
    study.refresh_from_db()
    check("série hors repère refusée", ['weather_frame'], _codes(study))
    check_job = _run(study)
    check("tâche lancée quand même (état changé après la requête) : refus en tâche",
          (ThermalJob.ERROR, True), (check_job.status, 'cap du repère' in check_job.message))
    check("refus en tâche : aucun résultat", False, ThermalResult.objects.filter(study=study).exists())


# ===========================================================================
# Tâche de calcul
# ===========================================================================

def test_calcul_de_bout_en_bout():
    study = _ready_study()
    stamp = ThermalBuilding.objects.get(study=study).updated_at

    job = _run(study)
    # Une tâche réussie garde le libellé de sa dernière étape (convention de jobs.execute).
    check("tâche : terminée", (ThermalJob.DONE, 100, calc.STAGES['save']), (job.status, job.progress, job.message))
    building = ThermalBuilding.objects.get(study=study)
    result = ThermalResult.objects.get(study=study)
    n = len(building.envelope['triangles'])
    check("résultat à jour", False, result.stale)
    check("triangles calculés", n, result.params['n_triangles'])
    # Lot 13 : l'ombrage vit en binaire dans tb_shading ; le JSON est vide.
    from pyabcd.thermal_balance import shading_store
    stored = shading_store.load(study) or {}
    check("ombrage enregistré, plus périmé", (False, n),
          (building.sun_visibility_stale, len(stored.get('per_triangle', ()))))
    check("ombrage : binaire, lecture bilinéaire, JSON vide", ('bilinear', {}),
          (stored.get('lookup'), building.sun_visibility))
    check("ombrage : date du bâtiment inchangée", stamp, building.updated_at)
    check("ombrage calculé (pas repris)", False, result.params['shading_reused'])
    tf = result.triangle_flux
    check("flux : maillage dans l'ordre de l'enveloppe", [t['v'] for t in building.envelope['triangles']],
          tf['mesh']['triangles'])
    check("flux : un par triangle", (n, n), (len(tf['winter_out_kwh_m2']), len(tf['summer_in_kwh_m2'])))
    mitoyens = [i for i, t in enumerate(building.envelope['triangles']) if t['group'].endswith('_mitoyen')]
    check("flux : mitoyens marqués adiabatiques", mitoyens, tf['adiabatic'])
    check("flux : mitoyens à zéro", True, bool(mitoyens) and all(tf['winter_out_kwh_m2'][i] == 0.0 for i in mitoyens))
    check("surface mitoyenne rendue", True, result.params['adiabatic_area_m2'] > 0)
    check("besoins de chaud en hiver", True, result.indicators['heating_kwh'] > 0)
    closure = abs(result.indicators['balance_a']['closure_error_kwh'])
    check("bilan bouclé", True, closure < 0.01)
    check("série sans été : dit", True, any('été' in w for w in result.params['warnings']))
    check("entrées tracées", calc.current_stamps(ThermalStudy.objects.get(pk=study.pk)), result.params['inputs'])
    check("étape résultats", (True, False), (studies.describe_study(study)['steps']['result'],
                                             studies.describe_study(study)['steps']['result_stale']))

    payload = calc.describe_results(ThermalStudy.objects.get(pk=study.pk))
    check("lecture : à jour", (False, []), (payload['stale'], payload['stale_reasons']))
    check("lecture : pas de série horaire, pas d'ombrage", (False, False),
          ('series' in payload, 'sun_visibility' in json.dumps(payload)))
    check("lecture : échelle d'hiver", True, payload['flux']['winter']['scale']['high'] is not None)
    check("lecture : bilan bouclé", True, payload['balance']['closed'])

    # Second calcul : l'ombrage est repris.
    job = _run(ThermalStudy.objects.get(pk=study.pk))
    check("second calcul : terminé, ombrage repris", (ThermalJob.DONE, True),
          (job.status, ThermalResult.objects.get(study=study).params['shading_reused']))

    # Consignes modifiées : périmé, avec le motif.
    weather.set_setpoints(study, 20, 26)
    payload = calc.describe_results(ThermalStudy.objects.get(pk=study.pk))
    check("consignes : périmé", True, payload['stale'])
    check("consignes : motif", True, any('19 / 26 °C → 20 / 26 °C' in r for r in payload['stale_reasons']))
    check("consignes : ombrage non périmé", False, ThermalBuilding.objects.get(study=study).sun_visibility_stale)


def test_voisin_retire_perime_ombrage_et_resultats():
    study = _ready_study()
    _run(study)
    services.set_objects_status(study, [2], so.STATUS_REMOVED)
    check("voisin retiré : ombrage périmé", True, ThermalBuilding.objects.get(study=study).sun_visibility_stale)
    payload = calc.describe_results(ThermalStudy.objects.get(pk=study.pk))
    check("voisin retiré : résultat périmé", True, payload['stale'])
    reasons = ' '.join(payload['stale_reasons'])
    check("voisin retiré : motifs environnement et bâtiment", (True, True),
          ('environnement' in reasons, 'bâtiment a changé' in reasons))
    check("vue : maillage du calcul, pas l'enveloppe actuelle", True,
          payload['flux']['mesh']['triangles'] == ThermalResult.objects.get(study=study).triangle_flux['mesh']['triangles'])


def test_consignes_modifiees_pendant_le_calcul():
    study = _ready_study()
    real = sim.run_study

    def change_then_run(*args, **kwargs):
        weather.set_setpoints(study, 21, 26)
        return real(*args, **kwargs)

    with mock.patch.object(sim, 'run_study', change_then_run):
        job = _run(study)
    result = ThermalResult.objects.get(study=study)
    check("pendant : tâche terminée", ThermalJob.DONE, job.status)
    check("pendant : résultat enregistré périmé", True, result.stale)
    check("pendant : calcul sur les consignes lues au départ", 19.0, result.params['heating_setpoint_c'])
    payload = calc.describe_results(ThermalStudy.objects.get(pk=study.pk))
    check("pendant : motif", True, any('→ 21 / 26 °C' in r for r in payload['stale_reasons']))


def test_etude_supprimee_pendant_le_calcul():
    study = _ready_study()
    real = sim.run_study

    def delete_then_run(*args, **kwargs):
        ThermalStudy.objects.filter(pk=study.pk).delete()
        return real(*args, **kwargs)

    with mock.patch.object(sim, 'run_study', delete_then_run):
        job = _run(study)
    check("supprimée : plus de tâche", None, job)
    check("supprimée : aucun résultat", False, ThermalResult.objects.filter(study_id=study.pk).exists())


def test_erreur_du_calcul_rapportee_telle_quelle():
    study = _ready_study()
    _run(study)
    first = ThermalResult.objects.get(study=study).computed_at
    message = "Le bâtiment compte 6000 triangles : le calcul est plafonné à 5000 dans ce module."
    with mock.patch.object(sim, 'run_study', side_effect=sim.SimulationError(message)):
        job = _run(ThermalStudy.objects.get(pk=study.pk))
    check("échec : état et message tels quels", (ThermalJob.ERROR, message), (job.status, job.message))
    check("échec : résultat précédent intact", first, ThermalResult.objects.get(study=study).computed_at)


# ===========================================================================
# Endpoints : droits, refus, occupation
# ===========================================================================

class _JwtUser(dict):
    """Ce que `CustomJWTAuthentication` met dans `request.user` : les claims, lus par `.get`."""
    is_authenticated = True


_factory = APIRequestFactory()


def _call(view, method, email, data):
    if method == 'get':
        request = _factory.get('/v1/thermalbalance', data)
    else:
        request = _factory.post('/v1/thermalbalance', data, format='json')
    force_authenticate(request, user=_JwtUser(email=email))
    response = view(request)
    return response.status_code, json.loads(response.content), len(response.content)


def _user_with_role(email, role_name):
    user = User.objects.create(email=email)
    if role_name:
        Profil.objects.create(utilisateur=user, role=Role.objects.get(name=role_name))
    return user


def test_droits_refus_et_occupation():
    _user_with_role(ADMIN, "ADMIN")
    _user_with_role(READER, "CONTRIBUTEUR")
    _user_with_role(OUTSIDER, "ADMIN")

    bare = _make_study()
    code, payload, _size = _call(tb_run, 'post', ADMIN, {'study_id': bare.pk})
    check("prérequis manquants : 409 avec la liste", (409, ['environment', 'building', 'weather', 'setpoints']),
          (code, [m['code'] for m in payload.get('missing', [])]))
    check("prérequis manquants : aucune tâche", 0, ThermalJob.objects.filter(study_id=bare.pk).count())

    study = _ready_study()
    body = {'study_id': study.pk}
    check("hors groupe, même ADMIN : lecture refusée", 403, _call(tb_results_get, 'get', OUTSIDER, body)[0])
    check("hors groupe, même ADMIN : lancement refusé", 403, _call(tb_run, 'post', OUTSIDER, body)[0])
    check("membre CONTRIBUTEUR : lecture refusée", 403, _call(tb_results_get, 'get', READER, body)[0])
    check("membre CONTRIBUTEUR : lancement refusé", 403, _call(tb_run, 'post', READER, body)[0])
    check("membre CONTRIBUTEUR : aucune tâche créée", 0, ThermalJob.objects.filter(study_id=study.pk).count())
    code, payload, _size = _call(tb_results_get, 'get', ADMIN, body)
    check("admin : lecture permise", (200, True, True, None, None),
          (code, payload['can_write'], payload['prerequisites']['ready'], payload['result'], payload['job']))

    code, payload, _size = _call(tb_run, 'post', ADMIN, body)
    check("lancement", (202, ThermalJob.PENDING, calc.JOB_KIND_RUN),
          (code, (payload.get('job') or {}).get('status'), (payload.get('job') or {}).get('kind')))
    job_id = (payload.get('job') or {}).get('id')
    code, payload, _size = _call(tb_run, 'post', ADMIN, body)
    check("plateforme occupée : 409 avec la tâche", (409, job_id), (code, (payload.get('job') or {}).get('id')))

    jobs.execute(job_id, calc.run_calculation)
    code, payload, size = _call(tb_results_get, 'get', ADMIN, body)
    check("lecture après calcul", (200, True, False, job_id),
          (code, payload['result'] is not None, (payload['result'] or {}).get('stale'), (payload['job'] or {}).get('id')))
    check("lecture : l'ombrage ne part pas", False, 'per_triangle' in json.dumps(payload))
    print(f"    poids de la réponse (petite enveloppe de test) : {size / 1000:.1f} ko")


SCENARIOS = [
    test_prerequis_manquants,
    test_calcul_de_bout_en_bout,
    test_voisin_retire_perime_ombrage_et_resultats,
    test_consignes_modifiees_pendant_le_calcul,
    test_etude_supprimee_pendant_le_calcul,
    test_erreur_du_calcul_rapportee_telle_quelle,
    test_droits_refus_et_occupation,
]


if __name__ == "__main__":
    for scenario in SCENARIOS:
        _scenario(scenario)

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for failure in failures:
            print(f"  - {failure}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
