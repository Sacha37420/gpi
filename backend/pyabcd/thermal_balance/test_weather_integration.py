#!/usr/bin/env python3
"""
Écrit le 2026-10-06, pas encore exécuté.

Tests d'intégration du lot 4 du module « Bilan thermique » : consignes
saisies avant ou après la série, tâche de récupération (année type, échec
réseau, étude supprimée en cours de route), péremption des résultats — et
pas de l'ombrage —, contrôle du repère après régénération, droits des
endpoints. Nécessite une vraie base Postgres migrée jusqu'à 0008, avec
`pyabcd.usergroup` et les rôles seedés par 0005.

Aucun appel réseau : `weather_source.fetch_pvgis_tmy` et
`fetch_open_meteo_archive` sont remplacés par des doublures. L'accès réel à
PVGIS et à Open-Meteo depuis le devbox se constate à l'écran (to_do § 5,
lot 4, « Reste à faire »).

Même convention que `test_environment_integration.py` : script autonome,
`check` / `failures` / `sys.exit(1)`, chaque scénario dans une transaction
annulée à la fin. Les threads ne démarrent jamais (`transaction.on_commit` dans
une transaction annulée) : la tâche est jouée par `jobs.execute`, synchrone.

Exécution, depuis `backend/` :
    venv/bin/python pyabcd/thermal_balance/test_weather_integration.py
"""
import json
import os
import sys
import traceback
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from django.db import connection, transaction  # noqa: E402
from rest_framework.test import APIRequestFactory, force_authenticate  # noqa: E402

from pyabcd.api.v1.Database import BDD_schema_cache as schema_cache  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_job_get import tb_job_get  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_setpoints_set import tb_setpoints_set  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_weather_fetch import tb_weather_fetch  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_weather_get import tb_weather_get  # noqa: E402
from pyabcd.models import (  # noqa: E402
    Profil, Role, ThermalBuilding, ThermalJob, ThermalResult, ThermalStudy, ThermalWeather, User,
)
from pyabcd.thermal_balance import jobs, studies, weather  # noqa: E402
from pyabcd.thermal_balance import weather_source as ws  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def check_raises(desc, exc_type, fn):
    try:
        fn()
    except exc_type as exc:
        return exc
    except Exception as exc:  # noqa: BLE001 — on veut le nom de l'exception reçue
        failures.append(f"{desc}: attendu {exc_type.__name__}, obtenu {type(exc).__name__}: {exc}")
        return None
    failures.append(f"{desc}: attendu {exc_type.__name__}, rien n'a été levé")
    return None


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
# membre avec un rôle de saisie (CONTRIBUTEUR) et se voit tout refuser, OUTSIDER
# est ADMIN mais hors du groupe.
ADMIN = "admin.tbmeteo@test.invalid"
READER = "lecteur.tbmeteo@test.invalid"
OUTSIDER = "dehors.tbmeteo@test.invalid"

LAT, LON = 47.39, 0.69   # Tours


def _make_study(georef=True):
    """Groupe de test, table d'inputs à une ligne, étude ouverte ; repère posé
    comme l'aurait fait une génération (`georef_*` = point moyen)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO pyabcd.usergroup (name, emails, calculation, tablename) "
            "VALUES (%s, %s, '', '') RETURNING id",
            ["IntegrationTestThermalWeather", f"{ADMIN};{READER}"],
        )
        group_id = cursor.fetchone()[0]
        tablename = f"tbtestmeteo{group_id}"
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
    if georef:
        ThermalStudy.objects.filter(pk=study.pk).update(georef_lat=LAT, georef_lon=LON, georef_north_offset_deg=0.0)
        study.refresh_from_db()
    return study


def _tmy(hours=48):
    start = datetime(2012, 1, 1, tzinfo=timezone.utc)
    rows = []
    for h in range(hours):
        dt = start + timedelta(hours=h)
        rows.append({'time(UTC)': f"{dt:%Y%m%d:%H}00", 'T2m': 4.0 + (h % 24) / 3,
                     'Gb(n)': 400.0 if 9 <= dt.hour <= 15 else 0.0,
                     'Gd(h)': 80.0 if 8 <= dt.hour <= 16 else 0.0, 'WS10m': 3.0})
    return {'inputs': {'meteo_data': {'radiation_db': 'PVGIS-SARAH2'}},
            'outputs': {'tmy_hourly': rows, 'months_selected': [{'month': 1, 'year': 2012}]}}


def _run_fetch(study, side_effect=None, params=None):
    """Lance et joue une récupération d'année type, PVGIS remplacé. Rend la tâche relue."""
    params = params or weather.fetch_params(study)
    job = jobs.launch(study, weather.JOB_KIND_WEATHER, weather.run_fetch, params, created_by=ADMIN)
    fake = mock.Mock(side_effect=side_effect) if side_effect else mock.Mock(return_value=_tmy())
    with mock.patch.object(ws, 'fetch_pvgis_tmy', fake), \
            mock.patch.object(ws, 'fetch_open_meteo_archive', side_effect=AssertionError("archive inattendue")):
        jobs.execute(job.pk, weather.run_fetch, (params,))
    return ThermalJob.objects.filter(pk=job.pk).first()


def _steps(study):
    return studies.describe_study(study)['steps']


# ===========================================================================
# Consignes
# ===========================================================================

def test_consignes_avant_la_serie():
    study = _make_study(georef=False)
    ThermalResult.objects.create(study=study)

    row, changed = weather.set_setpoints(study, 19, 26)
    check("consignes : écrites", (True, 19.0, 26.0), (changed, row.heating_setpoint_c, row.cooling_setpoint_c))
    check("consignes : aucune série", (0, []), (row.hours_count, row.series))
    check("étapes : consignes sans série", (False, True), (_steps(study)['weather'], _steps(study)['setpoints']))
    check("consignes : résultats périmés", True, ThermalResult.objects.get(study=study).stale)

    ThermalResult.objects.filter(study=study).update(stale=False)
    stamp = ThermalWeather.objects.get(study=study).updated_at
    _row, changed = weather.set_setpoints(study, '19', '26,0')
    check("consignes identiques : rien d'écrit", (False, stamp, False),
          (changed, ThermalWeather.objects.get(study=study).updated_at, ThermalResult.objects.get(study=study).stale))

    check_raises("chaud ≥ froid refusé", weather.ServiceError, lambda: weather.set_setpoints(study, 26, 24))
    check("refus : consignes précédentes intactes", (19.0, 26.0),
          tuple(ThermalWeather.objects.filter(study=study).values_list('heating_setpoint_c', 'cooling_setpoint_c')[0]))
    payload = weather.describe_weather(study, ThermalWeather.objects.get(study=study))
    check("lecture : consignes sans série", (False, True, None),
          (payload['has_series'], payload['setpoints_set'], payload['frame']))


# ===========================================================================
# Tâche de récupération
# ===========================================================================

def test_tache_annee_type():
    study = _make_study()
    weather.set_setpoints(study, 20, 27)
    ThermalResult.objects.create(study=study)
    ThermalBuilding.objects.create(study=study, object_ids=[1], sun_visibility={'x': 1}, sun_visibility_stale=False)

    job = _run_fetch(study)
    check("tâche : terminée", (ThermalJob.DONE, 100), (job.status, job.progress))
    row = ThermalWeather.objects.get(study=study)
    check("série : source et taille", (weather.SOURCE_TMY, 48, 0),
          (row.source, row.hours_count, row.missing_hours_count))
    check("série : enregistrée dans l'étude", 48, len(row.series))
    check("série : date de début nominale", datetime(weather.NOMINAL_YEAR, 1, 1, tzinfo=weather.LOCAL_TZ),
          row.series_start)
    check("série : hour_index en heure normale", (1, 48), (row.series[0]['hour_index'], row.series[-1]['hour_index']))
    check("série : consignes gardées", (20.0, 27.0), (row.heating_setpoint_c, row.cooling_setpoint_c))
    check("série : base et décalage solaire", ('PVGIS-SARAH2', 10.0),
          (row.fetch_info.get('radiation_db'), row.fetch_info.get('sun_offset_min')))
    check("série : point = centre du repère", {'latitude': LAT, 'longitude': LON}, row.fetch_info.get('point'))
    check("résultats périmés", True, ThermalResult.objects.get(study=study).stale)
    check("ombrage non périmé (ne dépend pas de la météo)", False,
          ThermalBuilding.objects.get(study=study).sun_visibility_stale)
    check("étapes : météo et consignes", (True, True), (_steps(study)['weather'], _steps(study)['setpoints']))
    payload = weather.describe_weather(study, ThermalWeather.objects.defer('series').get(study=study))
    check("lecture : repère concordant", True, (payload['frame'] or {}).get('matches'))
    check("lecture : températures journalières", 3, len(((payload['info'] or {}).get('daily') or {}).get('dates', [])))


def test_echec_reseau_rapporte_serie_precedente_intacte():
    study = _make_study()
    _run_fetch(study)
    first = ThermalWeather.objects.get(study=study).fetch_info['fetched_at']

    job = _run_fetch(study, side_effect=ws.WeatherSourceError("PVGIS TMY injoignable (Read timed out.)."))
    check("échec : état et message lisible", (ThermalJob.ERROR, "PVGIS TMY injoignable (Read timed out.)."),
          (job.status, job.message))
    check("échec : série précédente intacte", first, ThermalWeather.objects.get(study=study).fetch_info['fetched_at'])


def test_etude_supprimee_pendant_la_recuperation():
    study = _make_study()

    def delete_then_return(*_args, **_kwargs):
        ThermalStudy.objects.filter(pk=study.pk).delete()
        return _tmy()

    job = _run_fetch(study, side_effect=delete_then_return)
    check("supprimée : plus de tâche", None, job)
    check("supprimée : aucune météo", False, ThermalWeather.objects.filter(study_id=study.pk).exists())


def test_repere_change_apres_regeneration():
    study = _make_study()
    _run_fetch(study)
    # Régénération autour d'un point moyen déplacé de ~2 km, puis cap changé.
    ThermalStudy.objects.filter(pk=study.pk).update(georef_lat=LAT + 0.02)
    study.refresh_from_db()
    frame = weather.describe_weather(study, ThermalWeather.objects.get(study=study))['frame']
    check("repère déplacé : signalé", (False, True), (frame['matches'], 'km' in frame['reasons'][0]))
    ThermalStudy.objects.filter(pk=study.pk).update(georef_lat=LAT, georef_north_offset_deg=10.0)
    study.refresh_from_db()
    frame = weather.describe_weather(study, ThermalWeather.objects.get(study=study))['frame']
    check("cap changé : signalé", (False, True), (frame['matches'], 'cap' in frame['reasons'][0]))


# ===========================================================================
# Endpoints : droits et refus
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
    return response.status_code, json.loads(response.content)


def _user_with_role(email, role_name):
    user = User.objects.create(email=email)
    if role_name:
        Profil.objects.create(utilisateur=user, role=Role.objects.get(name=role_name))
    return user


def test_droits_et_refus_des_endpoints():
    study = _make_study(georef=False)
    _user_with_role(ADMIN, "ADMIN")
    _user_with_role(READER, "CONTRIBUTEUR")
    _user_with_role(OUTSIDER, "ADMIN")
    body = {'study_id': study.pk}
    setpoints = {'study_id': study.pk, 'heating_setpoint_c': 19, 'cooling_setpoint_c': 26}

    check("hors groupe, même ADMIN : lecture refusée", 403, _call(tb_weather_get, 'get', OUTSIDER, body)[0])
    check("membre CONTRIBUTEUR : lecture refusée", 403, _call(tb_weather_get, 'get', READER, body)[0])
    check("membre CONTRIBUTEUR : récupération refusée", 403, _call(tb_weather_fetch, 'post', READER, body)[0])
    check("membre CONTRIBUTEUR : consignes refusées", 403, _call(tb_setpoints_set, 'post', READER, setpoints)[0])
    code, payload = _call(tb_weather_get, 'get', ADMIN, body)
    check("admin : lecture permise, rien de récupéré", (200, False, None, False),
          (code, payload['weather']['has_series'], payload['job'], payload['has_environment']))

    code, payload = _call(tb_weather_fetch, 'post', ADMIN, body)
    check("sans environnement : refus lisible", (409, True), (code, 'environnement' in payload.get('error', '')))
    check("sans environnement : aucune tâche", 0, ThermalJob.objects.filter(study_id=study.pk).count())

    code, payload = _call(tb_setpoints_set, 'post', ADMIN, setpoints)
    check("consignes avant la série : acceptées", (200, True, True),
          (code, payload.get('changed'), (payload.get('weather') or {}).get('setpoints_set')))
    code, payload = _call(tb_setpoints_set, 'post', ADMIN, {**setpoints, 'heating_setpoint_c': 30})
    check("consignes : refus lisible", (409, True), (code, 'inférieure' in payload.get('error', '')))

    ThermalStudy.objects.filter(pk=study.pk).update(georef_lat=LAT, georef_lon=LON)
    code, payload = _call(tb_weather_fetch, 'post', ADMIN,
                          {**body, 'source': weather.SOURCE_ARCHIVE, 'start_date': '2025-02-01',
                           'end_date': '2025-01-01'})
    check("dates incohérentes : refus", (409, True), (code, 'précède' in payload.get('error', '')))
    code, payload = _call(tb_weather_fetch, 'post', ADMIN, body)
    check("lancement", (202, ThermalJob.PENDING, weather.JOB_KIND_WEATHER),
          (code, (payload.get('job') or {}).get('status'), (payload.get('job') or {}).get('kind')))
    job_id = (payload.get('job') or {}).get('id')
    code, payload = _call(tb_weather_fetch, 'post', ADMIN, body)
    check("un seul calcul à la fois", (409, job_id), (code, (payload.get('job') or {}).get('id')))
    check("tâche : lecture permise à l'admin", 200, _call(tb_job_get, 'get', ADMIN, {'job_id': job_id})[0])
    check("tâche : lecture refusée au membre CONTRIBUTEUR", 403,
          _call(tb_job_get, 'get', READER, {'job_id': job_id})[0])

    with mock.patch.object(ws, 'fetch_pvgis_tmy', return_value=_tmy()):
        jobs.execute(job_id, weather.run_fetch, (weather.fetch_params(ThermalStudy.objects.get(pk=study.pk)),))
    code, payload = _call(tb_weather_get, 'get', ADMIN, body)
    check("lecture : série résumée", (200, True, 48), (code, payload['weather']['has_series'],
                                                      payload['weather']['hours_count']))
    check("lecture : la série horaire ne part pas", (False, False),
          ('series' in payload['weather'], 'series' in (payload['weather'].get('info') or {})))
    check("lecture : dernière tâche rendue", job_id, (payload.get('job') or {}).get('id'))


SCENARIOS = [
    test_consignes_avant_la_serie,
    test_tache_annee_type,
    test_echec_reseau_rapporte_serie_precedente_intacte,
    test_etude_supprimee_pendant_la_recuperation,
    test_repere_change_apres_regeneration,
    test_droits_et_refus_des_endpoints,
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
