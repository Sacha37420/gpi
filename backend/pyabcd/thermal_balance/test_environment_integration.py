#!/usr/bin/env python3
"""
Passé sur le devbox le 2026-10-06 (14 scénarios des lots 2a et 2b). Les trois
scénarios du lot 3 (configuration du bâtiment, configuration qui suit
l'enveloppe de base, droits des endpoints du bâtiment), ajoutés le
2026-10-06, et la reprise du premier scénario (le bâtiment est vidé, ses
paramètres gardés), n'ont pas encore été exécutés.

Tests d'intégration des lots 2a, 2b et 3 du module « Bilan thermique » :
enregistrement d'un environnement, sélection du bâtiment étudié, retrait
d'obstacles, tâche de génération (LiDAR et repli), configuration du bâtiment,
droits des endpoints. Nécessite une vraie base Postgres migrée jusqu'à 0007
(catalogue `tb_wall_model` compris), avec `pyabcd.usergroup` et les rôles
seedés par 0005. Le réglage THERMAL_LIDAR_ENABLED doit être à sa valeur par
défaut (désactivé) — sinon `test_lidar_desactive_par_defaut` échoue, et
c'est attendu.

Aucun appel réseau : les objets d'environnement sont fabriqués ici avec
`scene_objects.prism_solid`, et `services.legacy_objects` /
`services.lidar_objects` sont remplacés par des doublures dans les scénarios
de tâche. Ce qui dépend des services IGN et
OpenStreetMap se constate à l'écran (to_do § 5, lot 2a, « Reste à faire »).

Même convention que `test_study_open_integration.py` : script autonome,
`check` / `failures` / `sys.exit(1)`, chaque scénario dans une transaction
annulée à la fin. Les threads ne démarrent jamais (`transaction.on_commit` dans
une transaction annulée) : la tâche est jouée par `jobs.execute`, synchrone.

Exécution, depuis `backend/` :
    venv/bin/python pyabcd/thermal_balance/test_environment_integration.py
"""
import json
import os
import sys
import traceback
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

import shapely.geometry as sg  # noqa: E402
from django.db import connection, transaction  # noqa: E402
from rest_framework.test import APIRequestFactory, force_authenticate  # noqa: E402

from pyabcd.api.v1.Database import BDD_schema_cache as schema_cache  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_building_configure import tb_building_configure  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_building_get import tb_building_get  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_building_select import tb_building_select  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_environment_generate import tb_environment_generate  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_environment_get import tb_environment_get  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_environment_objects import tb_environment_objects  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_job_get import tb_job_get  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_wall_models_get import tb_wall_models_get  # noqa: E402
from pyabcd.models import (  # noqa: E402
    Profil, Role, ThermalBuilding, ThermalEnvironment, ThermalJob, ThermalResult, ThermalStudy,
    ThermalWallModel, User,
)
from pyabcd.thermal_balance import jobs, services, studies  # noqa: E402
from pyabcd.thermal_balance import scene_objects as so  # noqa: E402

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
ADMIN = "admin.tbenv@test.invalid"
READER = "lecteur.tbenv@test.invalid"
OUTSIDER = "dehors.tbenv@test.invalid"

LAT, LON = 47.39, 0.69   # Tours


def _make_study(lat=LAT, lon=LON):
    """Groupe de test, table d'inputs à une ligne, étude ouverte. Rend l'étude."""
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO pyabcd.usergroup (name, emails, calculation, tablename) "
            "VALUES (%s, %s, '', '') RETURNING id",
            ["IntegrationTestThermalEnvironment", f"{ADMIN};{READER}"],
        )
        group_id = cursor.fetchone()[0]
        tablename = f"tbtestenv{group_id}"
        cursor.execute("UPDATE pyabcd.usergroup SET tablename = %s WHERE id = %s", [tablename, group_id])
        cursor.execute(
            f"CREATE TABLE pyabcd.{tablename}inputs (id serial PRIMARY KEY, idsite text, idbatiment text, "
            "idsection text, latitude double precision, longitude double precision)"
        )
        cursor.execute(
            f"INSERT INTO pyabcd.{tablename}inputs (idsite, idbatiment, idsection, latitude, longitude) "
            "VALUES ('S1', 'B1', 'sec1', %s, %s)", [lat, lon],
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
    """1 contient l'origine ; 2 lui est accolé (plus bas) ; 3 est isolé ; 4 est le terrain."""
    terrain = so.make_object(4, 'terrain', 'ign', 'Terrain',
                             [[-50, -50, 0], [50, -50, 0], [50, 50, 0], [-50, 50, 0]],
                             [{'v': [0, 1, 2]}, {'v': [0, 2, 3]}], info={'points': 4})
    return [
        _building(1, _rect(-5, -5, 5, 5), 0, 6),
        _building(2, _rect(5, -5, 12, 5), 0, 3),
        _building(3, _rect(30, 30, 40, 40), 0, 9),
        terrain,
    ]


def _params(radius=100):
    return {'lat': LAT, 'lon': LON, 'radius_m': float(radius), 'include_vegetation': False,
            'include_terrain': True, 'terrain_spacing_m': 10.0}


def _save_scene(study):
    objects = _scene()
    services.save_environment(study.pk, _params(), objects, 98.0, {'buildings': 3}, ['remarque'],
                              so.propose_selection(objects))
    study.refresh_from_db()
    return ThermalEnvironment.objects.get(study=study)


def _status(env, oid):
    return so.find_object(env.scene_objects, oid)['status']


def _envelope_objects(env):
    return {t['obj'] for t in env.envelope['triangles']}


# ===========================================================================
# Enregistrement, sélection, objets
# ===========================================================================

def test_enregistrement_fixe_le_repere_et_leve_a_revoir():
    study = _make_study()
    study.needs_review = True
    study.review_reason = "Les coordonnées du bâtiment ont changé."
    study.save()
    ThermalBuilding.objects.create(study=study, object_ids=[99], base_envelope={'triangles': [{'v': [0, 1, 2]}]},
                                   envelope={'triangles': [{'v': [0, 1, 2]}]}, params={'glazing_pct': 30.0},
                                   sun_visibility_stale=False)
    ThermalResult.objects.create(study=study)

    env = _save_scene(study)

    check("repère : centre de la génération", (LAT, LON, 0.0, 98.0),
          (study.georef_lat, study.georef_lon, study.georef_north_offset_deg, study.georef_ground_z))
    check("à revoir levé", (False, ''), (study.needs_review, study.review_reason))
    check("motif levé gardé au compte rendu", "Les coordonnées du bâtiment ont changé.",
          env.generation.get('review_cleared'))
    # Lot 3 : la géométrie part, les paramètres saisis restent.
    building = ThermalBuilding.objects.get(study=study)
    check("ancien bâtiment vidé de sa géométrie", ([], {}, {}, True),
          (building.object_ids, building.base_envelope, building.envelope, building.sun_visibility_stale))
    check("paramètres saisis gardés", {'glazing_pct': 30.0}, building.params)
    check("plus de bâtiment validé", (False, False),
          (studies.describe_study(study)['steps']['building'], studies.describe_study(study)['steps']['building_configured']))
    check("page Environnement : aucun bâtiment", None, services.describe_building(building))
    check("résultats périmés", True, ThermalResult.objects.get(study=study).stale)
    check("enveloppe d'occlusion : tous les objets actifs", {1, 2, 3, 4}, _envelope_objects(env))
    check("proposition enregistrée", [1, 2], env.generation['proposal_at_generation']['object_ids'])
    check("étape environnement faite", True, studies.describe_study(study)['steps']['environment'])


def test_validation_d_un_objet():
    study = _make_study()
    env = _save_scene(study)
    ThermalResult.objects.create(study=study)

    building, env = services.select_building(study, [1])

    check("bâtiment : objets retenus", [1], building.object_ids)
    summary = building.base_envelope['summary']
    check("bâtiment : enveloppe close", True, summary['closed'])
    check("bâtiment : volume", 600.0, summary['volume_m3'])
    groups = {t['group'] for t in building.base_envelope['triangles']}
    check("bâtiment : un mur mitoyen (voisin 2)", 1, sum(g.endswith('_mitoyen') for g in groups))
    check("bâtiment : ombrage à calculer", True, building.sun_visibility_stale)
    check("objet 1 étudié", so.STATUS_STUDIED, _status(env, 1))
    check("objet 1 hors de l'occlusion", {2, 3, 4}, _envelope_objects(env))
    check("résultats périmés", True, ThermalResult.objects.get(study=study).stale)
    check("étape bâtiment faite", True, studies.describe_study(study)['steps']['building'])


def test_fusion_puis_nouvelle_selection():
    study = _make_study()
    _save_scene(study)

    building, env = services.select_building(study, [1, 2])
    check("fusion : enveloppe close", True, building.base_envelope['summary']['closed'])
    check("fusion : volume des deux parties", 600.0 + 210.0, building.base_envelope['summary']['volume_m3'])
    check("fusion : les deux objets étudiés", (so.STATUS_STUDIED, so.STATUS_STUDIED),
          (_status(env, 1), _status(env, 2)))

    building, env = services.select_building(study, [3])
    check("nouvelle sélection : anciens objets redevenus obstacles", (so.STATUS_ACTIVE, so.STATUS_ACTIVE),
          (_status(env, 1), _status(env, 2)))
    check("nouvelle sélection : un seul bâtiment par étude", 1, ThermalBuilding.objects.filter(study=study).count())
    check("nouvelle sélection : objets", [3], building.object_ids)


def test_selections_refusees_rien_n_est_ecrit():
    study = _make_study()
    _save_scene(study)
    check_raises("terrain refusé", services.ServiceError, lambda: services.select_building(study, [4]))
    check_raises("objet inconnu", services.ServiceError, lambda: services.select_building(study, [404]))
    check_raises("disjoints refusés", services.ServiceError, lambda: services.select_building(study, [1, 3]))
    check_raises("vide refusé", services.ServiceError, lambda: services.select_building(study, []))
    env = ThermalEnvironment.objects.get(study=study)
    check("refus : aucun objet étudié", [], [o['id'] for o in env.scene_objects if o['status'] == so.STATUS_STUDIED])
    check("refus : aucun bâtiment", False, ThermalBuilding.objects.filter(study=study).exists())


def test_retrait_d_un_voisin_recalcule_le_mitoyen():
    study = _make_study()
    _save_scene(study)
    services.select_building(study, [1])

    env = services.set_objects_status(study, [2], so.STATUS_REMOVED)
    building = ThermalBuilding.objects.get(study=study)
    groups = {t['group'] for t in building.base_envelope['triangles']}
    check("retrait : plus de mur mitoyen", 0, sum(g.endswith('_mitoyen') for g in groups))
    check("retrait : objet retiré", so.STATUS_REMOVED, _status(env, 2))
    check("retrait : hors de l'occlusion", {3, 4}, _envelope_objects(env))

    env = services.set_objects_status(study, [2], so.STATUS_ACTIVE)
    check("restauration : de retour dans l'occlusion", {2, 3, 4}, _envelope_objects(env))
    check_raises("objet étudié intouchable ici", services.ServiceError,
                 lambda: services.set_objects_status(study, [1], so.STATUS_REMOVED))
    check_raises("statut inconnu", services.ServiceError,
                 lambda: services.set_objects_status(study, [2], 'studied'))
    check_raises("retiré non sélectionnable", services.ServiceError,
                 lambda: (services.set_objects_status(study, [3], so.STATUS_REMOVED),
                          services.select_building(study, [3])))


def test_sans_environnement():
    study = _make_study()
    check_raises("sélection sans environnement", services.ServiceError,
                 lambda: services.select_building(study, [1]))
    check_raises("objets sans environnement", services.ServiceError,
                 lambda: services.set_objects_status(study, [1], so.STATUS_REMOVED))


# ===========================================================================
# Configuration du bâtiment (lot 3)
# ===========================================================================

def _model_id(prefix, glazing=False):
    model = ThermalWallModel.objects.filter(name__startswith=prefix, is_glazing=glazing).order_by('name').first()
    if model is None:
        raise AssertionError(f"Catalogue tb_wall_model : aucun modèle « {prefix}… » (migration 0007 appliquée ?)")
    return model.pk


def _config(**overrides):
    params = {
        'glazing_pct': 25, 'protected_pct': 50,
        'glazing_model_id': _model_id('Fenêtre double', glazing=True),
        'wall_model_id': _model_id('Mur '), 'roof_model_id': _model_id('Toiture'),
        'floor_model_id': _model_id('Plancher'),
        'ventilation': {'mode': 'rate', 'rate_vol_h': 0.6, 'heat_recovery': 0},
        'c_vol_j_m3k': 1200, 'internal_gains_w_m2': 3,
    }
    params.update(overrides)
    return params


def _groups(envelope):
    return {t['group'] for t in envelope['triangles']}


def test_configuration_du_batiment():
    study = _make_study()
    _save_scene(study)
    check_raises("configuration sans bâtiment validé", services.ServiceError,
                 lambda: services.configure_building(study, _config()))
    services.select_building(study, [1])
    ThermalResult.objects.create(study=study)
    ThermalBuilding.objects.filter(study=study).update(sun_visibility_stale=False)

    building, changed = services.configure_building(study, _config())
    check("configuration : écrite", True, changed)
    envelope = building.envelope
    check("configuration : enveloppe close", True, envelope['summary']['closed'])
    check("configuration : volume inchangé", building.base_envelope['summary']['volume_m3'],
          envelope['summary']['volume_m3'])
    check("configuration : baies insérées", True, envelope['openings']['windows'] > 0)
    check("configuration : pas de vitrage sur le mitoyen", True,
          all(f['group'] != envelope['openings']['mitoyen_walls'][0].removesuffix('_mitoyen')
              for f in envelope['openings']['facades']))
    glazing = [t for t in envelope['triangles'] if t['group'].startswith('vitrage_')]
    check("configuration : direct_factor = 1 − p sur chaque vitrage", {0.5}, {t['direct_factor'] for t in glazing})
    check("configuration : tous les triangles ont un modèle", True,
          all(t.get('paroi_model_id') is not None for t in envelope['triangles']))
    check("configuration : apports en W", True, envelope['interior']['apports_internes_w'] > 0)
    check("configuration : ombrage et résultats périmés", (True, True),
          (building.sun_visibility_stale, ThermalResult.objects.get(study=study).stale))
    check("étape bâtiment configuré", True, studies.describe_study(study)['steps']['building_configured'])
    check("base intacte", False, any(t['group'].startswith('vitrage_') for t in building.base_envelope['triangles']))

    stamp = ThermalBuilding.objects.get(study=study).updated_at
    _building_again, changed = services.configure_building(study, _config())
    check("configuration identique : rien d'écrit", (False, stamp),
          (changed, ThermalBuilding.objects.get(study=study).updated_at))

    building, changed = services.configure_building(study, _config(glazing_pct=40))
    check("autre pourcentage : baies reconstruites", (True, True),
          (changed, building.envelope['openings']['glazed_m2'] > envelope['openings']['glazed_m2']))

    check_raises("vitrage opaque refusé", services.ServiceError,
                 lambda: services.configure_building(study, _config(glazing_model_id=_model_id('Mur '))))
    check_raises("pourcentage hors bornes", services.ServiceError,
                 lambda: services.configure_building(study, _config(glazing_pct=75)))
    check("refus : configuration précédente intacte", 40.0, ThermalBuilding.objects.get(study=study).params['glazing_pct'])


def test_configuration_suit_l_enveloppe_de_base():
    study = _make_study()
    _save_scene(study)
    services.select_building(study, [1])
    services.configure_building(study, _config())

    # Le voisin 2 retiré : plus de mitoyen, le mur libéré est vitré à son tour.
    services.set_objects_status(study, [2], so.STATUS_REMOVED)
    building = ThermalBuilding.objects.get(study=study)
    check("retrait : configuration réappliquée", True, bool(building.envelope.get('triangles')))
    check("retrait : plus de mur mitoyen", [], building.envelope['openings']['mitoyen_walls'])
    check("retrait : quatre façades vitrées", 4, sum(f['inserted'] > 0 for f in building.envelope['openings']['facades']))

    # Régénération : géométrie vidée, paramètres gardés, réappliqués à la validation suivante.
    _save_scene(study)
    building = ThermalBuilding.objects.get(study=study)
    check("régénération : paramètres gardés", 25.0, building.params.get('glazing_pct'))
    payload = services.describe_building_config(building)
    check("régénération : rien de validé, paramètres rendus", (False, 25.0),
          (payload['validated'], (payload['params'] or {}).get('glazing_pct')))
    building, _env = services.select_building(study, [1])
    check("nouvelle validation : configuration réappliquée", True,
          any(g.startswith('vitrage_') for g in _groups(building.envelope)))

    # Un modèle disparu du catalogue : la validation aboutit, la configuration est à réappliquer.
    ThermalWallModel.objects.filter(pk=building.params['wall_model_id']).delete()
    building, _env = services.select_building(study, [1, 2])
    payload = services.describe_building_config(building)
    check("modèle disparu : bâtiment validé", True, payload['validated'])
    check("modèle disparu : configuration à réappliquer", (False, True), (payload['configured'], payload['pending']))
    check("modèle disparu : la vue montre la base", True, payload['envelope_is_base'])


def test_disposition_refusee_a_la_reapplication():
    """Lot 14 (D29) : une disposition de fenêtres qui ne tient plus sur le mur
    régénéré est refusée à la réapplication, avec la même liste — jamais
    rognée — et la page Bâtiment en reçoit le motif (`pending_reason`)."""
    study = _make_study()
    _save_scene(study)
    services.select_building(study, [1])
    building = ThermalBuilding.objects.get(study=study)
    south = next(f['group'] for f in services.bc.configure(
        building.base_envelope, services.bc.validate_params(_config(), services.wall_catalogue())
    )['openings']['facades'] if f['orientation'] == 'S')
    layout = {'rows': [{'placement': 'explicite', 'sill_m': 1.0, 'height_m': 1.3, 'width_m': 1.2,
                        's0_m': [6.5]}]}

    building, changed = services.configure_building(study, _config(overrides={south: {'layout': layout}}))
    fac = next(f for f in building.envelope['openings']['facades'] if f['group'] == south)
    check("disposition : appliquée", (True, 'disposition', 1), (changed, fac['status'], fac['inserted']))
    check("disposition : pourcentage en résultat", None, fac['requested_pct'])

    exc = check_raises("disposition fautive refusée à la saisie", services.ServiceError,
                       lambda: services.configure_building(
                           study, _config(overrides={south: {'layout': {'rows': [
                               {**layout['rows'][0], 's0_m': [6.5, 7.0]}]}}})))
    check("refus : la fenêtre est nommée", True, exc is not None and 'rangée 1, fenêtre 2' in str(exc))
    check("refus : disposition précédente intacte", [6.5],
          ThermalBuilding.objects.get(study=study).params['overrides'][south]['layout']['rows'][0]['s0_m'])

    # Régénération : le bâtiment 1 passe de 10 à 7 m de large ; la fenêtre
    # posée à 6,5 m sort du mur sud.
    objects = _scene()
    objects[0] = _building(1, _rect(-5, -5, 2, 5), 0, 6)
    services.save_environment(study.pk, _params(), objects, 98.0, {'buildings': 3}, ['remarque'],
                              so.propose_selection(objects))
    building, _env = services.select_building(study, [1])
    payload = services.describe_building_config(building)
    check("régénération : bâtiment validé, configuration à réappliquer", (True, False, True),
          (payload['validated'], payload['configured'], payload['pending']))
    reason = payload.get('pending_reason') or ''
    check("régénération : motif nommant la fenêtre", (True, True),
          ('rangée 1, fenêtre 1' in reason, 'déborde du mur' in reason))
    check("régénération : rien n'est rogné, aucune enveloppe configurée", False,
          'triangles' in (building.envelope or {}))
    check("régénération : étape « configuré » non faite", False,
          studies.describe_study(study)['steps']['building_configured'])


def test_parties_minces_classees_rendues_et_reappliquees():
    """Lot 12 (D31) : un mur de clôture pris dans l'emprise est classé d'office
    en appendice à la validation ; l'utilisateur le rend au volume chauffé ;
    le choix, gardé par position (Lambert 93), survit à une régénération ; il
    se reclasse."""
    study = _make_study()
    objects = _scene()
    # Bâtiment 1 prolongé à l'ouest d'un mur de clôture de 6 × 0,25 m.
    objects[0] = _building(1, _rect(-5, -5, 5, 5).union(_rect(-11, 0, -5, 0.25)), 0, 6)

    def regenerate():
        services.save_environment(study.pk, _params(), objects, 98.0, {'buildings': 3}, ['remarque'],
                                  so.propose_selection(objects))

    regenerate()
    building, _env = services.select_building(study, [1])
    report = building.base_envelope['info']['thin_parts']
    check("classées : une partie mince", ['mince'], [p['kind'] for p in report['parts']])
    check("classées : volume chauffé sans le mur", 600.0, building.base_envelope['summary']['volume_m3'])
    check("classées : enveloppe close", True, building.base_envelope['summary']['closed'])
    check("classées : contrôle par rayons vide", 0, report['control']['triangles'])
    check("classées : triangles d'appendice", True,
          any((t.get('group') or '').startswith('appendice_') for t in building.base_envelope['triangles']))
    point = report['parts'][0]['point']

    building = services.set_thin_part_heated(study, point, True)
    report = building.base_envelope['info']['thin_parts']
    check("rendue : plus de partie classée", [], report['parts'])
    check("rendue : dite", ['utilisateur'], [g['reason'] for g in report['given_back']])
    check("rendue : volume avec le mur", 609.0, building.base_envelope['summary']['volume_m3'])
    check("rendue : position en Lambert 93", True, 'e' in (building.heated_returns or [{}])[0])

    regenerate()
    building, _env = services.select_building(study, [1])
    report = building.base_envelope['info']['thin_parts']
    check("régénération : retour réappliqué", ([], 609.0),
          (report['parts'], building.base_envelope['summary']['volume_m3']))

    building = services.set_thin_part_heated(study, point, False)
    report = building.base_envelope['info']['thin_parts']
    check("reclassée : de nouveau appendice", (['mince'], []),
          ([p['kind'] for p in report['parts']], building.heated_returns))
    check_raises("point sans partie refusé", services.ServiceError,
                 lambda: services.set_thin_part_heated(study, [30.0, 30.0], True))


# ===========================================================================
# Tâche de génération
# ===========================================================================

def _fake_legacy(*_args, **_kwargs):
    return _scene(), 98.0, {'buildings': 3}, []


def _legacy_params(study, radius, **kwargs):
    """Paramètres d'une génération par le chemin de repli, quel que soit le
    réglage THERMAL_LIDAR_ENABLED de la machine : sans cela, un devbox où il
    est activé jouerait le vrai chemin LiDAR, réseau compris, à côté des
    doublures de `legacy_objects`."""
    return {**services.generation_params(study, radius, **kwargs), 'lidar': False}


def test_tache_de_generation():
    study = _make_study()
    params = _legacy_params(study, 120, include_vegetation=False)
    job = jobs.launch(study, services.JOB_KIND_ENVIRONMENT, services.run_generation, params, created_by=ADMIN)
    with mock.patch.object(services, 'legacy_objects', side_effect=_fake_legacy):
        jobs.execute(job.pk, services.run_generation, (params,))
    job.refresh_from_db()
    check("tâche : terminée", (ThermalJob.DONE, 100), (job.status, job.progress))
    env = ThermalEnvironment.objects.filter(study=study).first()
    check("tâche : environnement enregistré", True, env is not None)
    if env is not None:
        check("tâche : rayon", 120.0, env.generation['radius_m'])
        check("tâche : chemin de repli annoncé", True, env.generation['warnings'][0] == services.LEGACY_NOTICE)


def test_etude_supprimee_pendant_la_generation():
    study = _make_study()
    params = _legacy_params(study, 100)
    job = jobs.launch(study, services.JOB_KIND_ENVIRONMENT, services.run_generation, params)

    def delete_then_return(*args, **kwargs):
        ThermalStudy.objects.filter(pk=study.pk).delete()
        return _fake_legacy()

    with mock.patch.object(services, 'legacy_objects', side_effect=delete_then_return):
        jobs.execute(job.pk, services.run_generation, (params,))
    check("supprimée : aucun environnement", False, ThermalEnvironment.objects.filter(study_id=study.pk).exists())
    check("supprimée : plus de tâche", False, ThermalJob.objects.filter(pk=job.pk).exists())


def test_generation_en_echec_rapportee():
    study = _make_study()
    params = _legacy_params(study, 100)
    job = jobs.launch(study, services.JOB_KIND_ENVIRONMENT, services.run_generation, params)
    from pyabcd.thermal_balance import geodata
    with mock.patch.object(services, 'legacy_objects',
                           side_effect=geodata.GeodataError("Aucune source de bâtiments n'a répondu.")):
        jobs.execute(job.pk, services.run_generation, (params,))
    job.refresh_from_db()
    check("échec : état", ThermalJob.ERROR, job.status)
    check("échec : message", "Aucune source de bâtiments n'a répondu.", job.message)
    check("échec : l'environnement précédent n'est pas touché", False,
          ThermalEnvironment.objects.filter(study=study).exists())


_LIDAR_META = {'tiles': ['LHD_FXX_0525_6705.copc.laz'], 'acquisition': ['2023-03-14'], 'classification': []}
_ALBEDO = {'half': 10.0, 'cell': 2.0, 'n': 10, 'values': [0.2] * 100}


def _fake_lidar(*_args, **_kwargs):
    return _scene(), 98.0, {'buildings': 3, 'global_shift_m': [-1.5, 0.5]}, ['recalées'], _LIDAR_META, _ALBEDO


def test_generation_lidar():
    study = _make_study()
    params = {**services.generation_params(study, 120), 'lidar': True}
    job = jobs.launch(study, services.JOB_KIND_ENVIRONMENT, services.run_generation, params)
    with mock.patch.object(services, 'lidar_objects', side_effect=_fake_lidar), \
            mock.patch.object(services, 'legacy_objects', side_effect=AssertionError("repli inattendu")):
        jobs.execute(job.pk, services.run_generation, (params,))
    job.refresh_from_db()
    check("LiDAR : tâche terminée", ThermalJob.DONE, job.status)
    env = ThermalEnvironment.objects.filter(study=study).first()
    if env is None:
        failures.append("LiDAR : aucun environnement enregistré")
        return
    check("LiDAR : source", 'lidar', env.generation['source'])
    check("LiDAR : dalles au compte rendu", _LIDAR_META, env.generation['lidar'])
    check("LiDAR : grille d'albédo enregistrée", _ALBEDO, env.generation['ground_albedo'])
    payload = services.describe_environment(study, env)
    check("LiDAR : grille d'albédo non renvoyée à la page", False, 'ground_albedo' in payload['generation'])


def test_lidar_indisponible_repli():
    from pyabcd.thermal_balance import lidar_source
    study = _make_study()
    params = {**services.generation_params(study, 120), 'lidar': True}
    job = jobs.launch(study, services.JOB_KIND_ENVIRONMENT, services.run_generation, params)
    with mock.patch.object(services, 'lidar_objects',
                           side_effect=lidar_source.LidarUnavailable("zone pas encore couverte par le LiDAR HD")), \
            mock.patch.object(services, 'legacy_objects', side_effect=_fake_legacy):
        jobs.execute(job.pk, services.run_generation, (params,))
    job.refresh_from_db()
    check("repli : tâche terminée", ThermalJob.DONE, job.status)
    env = ThermalEnvironment.objects.filter(study=study).first()
    if env is None:
        failures.append("repli : aucun environnement enregistré")
        return
    check("repli : source", 'legacy', env.generation['source'])
    check("repli : motif annoncé", True,
          env.generation['warnings'][0].startswith("LiDAR HD indisponible (zone pas encore couverte"))


def test_lidar_desactive_par_defaut():
    study = _make_study()
    check("réglage : LiDAR désactivé par défaut", False, services.generation_params(study, 120)['lidar'])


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
    study = _make_study()
    _user_with_role(ADMIN, "ADMIN")
    _user_with_role(READER, "CONTRIBUTEUR")
    _user_with_role(OUTSIDER, "ADMIN")
    body = {'study_id': study.pk, 'radius_m': 100}

    check("hors groupe, même ADMIN : lecture refusée", 403,
          _call(tb_environment_get, 'get', OUTSIDER, {'study_id': study.pk})[0])
    check("membre CONTRIBUTEUR : lecture refusée", 403,
          _call(tb_environment_get, 'get', READER, {'study_id': study.pk})[0])
    check("membre CONTRIBUTEUR : génération refusée", 403, _call(tb_environment_generate, 'post', READER, body)[0])
    check("membre CONTRIBUTEUR : aucune tâche créée", 0, ThermalJob.objects.filter(study_id=study.pk).count())
    check("membre CONTRIBUTEUR : sélection refusée", 403,
          _call(tb_building_select, 'post', READER, {'study_id': study.pk, 'object_ids': [1]})[0])
    check("membre CONTRIBUTEUR : obstacles refusés", 403,
          _call(tb_environment_objects, 'post', READER, {'study_id': study.pk, 'ids': [1], 'status': 'removed'})[0])
    check("étude inconnue", 404, _call(tb_environment_get, 'get', ADMIN, {'study_id': -1})[0])

    code, payload = _call(tb_environment_get, 'get', ADMIN, {'study_id': study.pk})
    check("admin : lecture permise, rien de généré", (200, None, None),
          (code, payload.get('environment'), payload.get('job')))

    check("rayon hors bornes", 409, _call(tb_environment_generate, 'post', ADMIN, {**body, 'radius_m': 300})[0])

    code, payload = _call(tb_environment_generate, 'post', ADMIN, body)
    check("lancement", (202, ThermalJob.PENDING), (code, (payload.get('job') or {}).get('status')))
    job_id = (payload.get('job') or {}).get('id')
    code, payload = _call(tb_environment_generate, 'post', ADMIN, body)
    check("un seul calcul à la fois", 409, code)
    check("tâche occupante rendue (même étude)", job_id, (payload.get('job') or {}).get('id'))

    check("tâche : lecture hors groupe refusée", 403, _call(tb_job_get, 'get', OUTSIDER, {'job_id': job_id})[0])
    check("tâche : lecture permise à l'admin", 200, _call(tb_job_get, 'get', ADMIN, {'job_id': job_id})[0])
    check("tâche : lecture refusée au membre CONTRIBUTEUR", 403,
          _call(tb_job_get, 'get', READER, {'job_id': job_id})[0])
    code, payload = _call(tb_environment_get, 'get', ADMIN, {'study_id': study.pk})
    check("dernière tâche rendue avec la scène", job_id, (payload.get('job') or {}).get('id'))

    check("objets sans environnement", 409,
          _call(tb_environment_objects, 'post', ADMIN, {'study_id': study.pk, 'ids': [1], 'status': 'removed'})[0])
    check("objets : ids mal formés", 400,
          _call(tb_environment_objects, 'post', ADMIN, {'study_id': study.pk, 'ids': 'x', 'status': 'removed'})[0])

    _save_scene(study)
    code, payload = _call(tb_building_select, 'post', ADMIN, {'study_id': study.pk, 'object_ids': [1, 2]})
    check("sélection : acceptée", 200, code)
    check("sélection : enveloppe close", True, ((payload.get('building') or {}).get('summary') or {}).get('closed'))
    environment = payload.get('environment') or {}
    check("scène : id = étude", study.pk, environment.get('id'))
    check("scène : enveloppe d'occlusion non renvoyée", [], (environment.get('envelope') or {}).get('triangles'))
    check("scène : orthophoto décrite", True, environment.get('ortho') is not None)


def test_droits_des_endpoints_du_batiment():
    study = _make_study()
    _user_with_role(ADMIN, "ADMIN")
    _user_with_role(READER, "CONTRIBUTEUR")
    _user_with_role(OUTSIDER, "ADMIN")
    body = {'study_id': study.pk, 'params': _config()}

    check("catalogue : refusé au CONTRIBUTEUR", 403, _call(tb_wall_models_get, 'get', READER, {})[0])
    code, payload = _call(tb_wall_models_get, 'get', ADMIN, {})
    check("catalogue : lecture pour l'admin", (200, ThermalWallModel.objects.count()),
          (code, len(payload.get('models') or [])))
    check("catalogue : vitrages séparés", True,
          any(m['is_glazing'] for m in payload.get('models') or []) and
          any(not m['is_glazing'] for m in payload.get('models') or []))

    check("bâtiment : lecture hors groupe refusée", 403,
          _call(tb_building_get, 'get', OUTSIDER, {'study_id': study.pk})[0])
    check("bâtiment : lecture refusée au membre CONTRIBUTEUR", 403,
          _call(tb_building_get, 'get', READER, {'study_id': study.pk})[0])
    code, payload = _call(tb_building_get, 'get', ADMIN, {'study_id': study.pk})
    check("bâtiment : lecture permise à l'admin, rien de validé", (200, False),
          (code, (payload.get('building') or {}).get('validated')))
    check("configuration : refusée au membre CONTRIBUTEUR", 403,
          _call(tb_building_configure, 'post', READER, body)[0])
    check("configuration : sans bâtiment validé", 409, _call(tb_building_configure, 'post', ADMIN, body)[0])
    check("configuration : params mal formés", 400,
          _call(tb_building_configure, 'post', ADMIN, {'study_id': study.pk, 'params': 'x'})[0])

    _save_scene(study)
    services.select_building(study, [1])
    code, payload = _call(tb_building_configure, 'post', ADMIN, body)
    check("configuration : acceptée", (200, True), (code, payload.get('changed')))
    building = payload.get('building') or {}
    check("configuration : compte rendu rendu", True,
          building.get('configured') and (building.get('openings') or {}).get('obtained_pct', 0) > 0)
    check("configuration : la vue reçoit l'enveloppe vitrée", True,
          any((t.get('group') or '').startswith('vitrage_') for t in (building.get('envelope') or {}).get('triangles', [])))
    code, payload = _call(tb_building_configure, 'post', ADMIN,
                          {'study_id': study.pk, 'params': _config(protected_pct=150)})
    check("configuration : refus lisible", (409, True), (code, 'protégé' in payload.get('error', '')))


def test_generation_sans_coordonnees_ni_metropole():
    study = _make_study(lat=-21.1, lon=55.5)
    _user_with_role(ADMIN, "ADMIN")
    code, payload = _call(tb_environment_generate, 'post', ADMIN, {'study_id': study.pk, 'radius_m': 100})
    check("hors métropole refusé", 409, code)
    check("hors métropole : motif", True, 'Lambert 93' in payload.get('error', ''))

    ThermalStudy.objects.filter(pk=study.pk).update(latitude=None, longitude=None)
    code, payload = _call(tb_environment_generate, 'post', ADMIN, {'study_id': study.pk, 'radius_m': 100})
    check("sans point moyen refusé", 409, code)
    check("aucune tâche créée", 0, ThermalJob.objects.filter(study_id=study.pk).count())


SCENARIOS = [
    test_enregistrement_fixe_le_repere_et_leve_a_revoir,
    test_validation_d_un_objet,
    test_fusion_puis_nouvelle_selection,
    test_selections_refusees_rien_n_est_ecrit,
    test_retrait_d_un_voisin_recalcule_le_mitoyen,
    test_sans_environnement,
    test_configuration_du_batiment,
    test_configuration_suit_l_enveloppe_de_base,
    test_disposition_refusee_a_la_reapplication,
    test_parties_minces_classees_rendues_et_reappliquees,
    test_tache_de_generation,
    test_etude_supprimee_pendant_la_generation,
    test_generation_en_echec_rapportee,
    test_generation_lidar,
    test_lidar_indisponible_repli,
    test_lidar_desactive_par_defaut,
    test_droits_et_refus_des_endpoints,
    test_droits_des_endpoints_du_batiment,
    test_generation_sans_coordonnees_ni_metropole,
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
