#!/usr/bin/env python3
"""
Passé sur le devbox le 2026-10-05 (14 scénarios).

Tests d'intégration du lot 1 du module « Bilan thermique » : liste des
bâtiments d'un groupe (`sites.py`), ouverture et resynchronisation d'une étude
(`studies.py`, to_do § 4.4), droits des deux endpoints. Nécessite une vraie
base Postgres migrée jusqu'à 0007, avec `pyabcd.usergroup` et les rôles
seedés par 0005 (ADMIN, CONTRIBUTEUR).

Même convention que `test_cleanup_integration.py` : script autonome,
`check` / `failures` / `sys.exit(1)`, chaque scénario dans une transaction
annulée à la fin — groupe de test, table d'inputs (DDL transactionnel sous
Postgres), études, utilisateurs et rôles de test disparaissent avec elle.

Les endpoints sont appelés directement, avec `APIRequestFactory` et
`force_authenticate` : ni Keycloak ni middleware, mais les mêmes contrôles de
droits, lus dans `usergroup` et `profil`.

Exécution, depuis `backend/` :
    venv/bin/python pyabcd/thermal_balance/test_study_open_integration.py
"""
import json
import os
import sys
import traceback

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from django.db import connection, transaction  # noqa: E402
from rest_framework.test import APIRequestFactory, force_authenticate  # noqa: E402

from pyabcd.api.v1.Database import BDD_schema_cache as schema_cache  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_sites_get import tb_sites_get  # noqa: E402
from pyabcd.api.v1.endpoints.thermal_balance.tb_study_open import tb_study_open  # noqa: E402
from pyabcd.models import Profil, Role, ThermalResult, ThermalStudy, ThermalStudyBat, User  # noqa: E402
from pyabcd.thermal_balance import sites, studies  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def check_close(desc, expected, actual, tol=1e-9):
    if actual is None or abs(expected - actual) > tol:
        failures.append(f"{desc}: attendu {expected!r} à {tol} près, obtenu {actual!r}")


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
    """Joue `fn` dans une transaction annulée à la fin : aucun résidu en base."""
    print(f"--- {fn.__name__} ---")
    try:
        with transaction.atomic():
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

ALL_COLUMNS = ('idsite', 'idbatiment', 'idsection', 'latitude', 'longitude')


def _make_group(columns=ALL_COLUMNS, emails='', with_table=True):
    """Crée un groupe et, sauf `with_table=False`, sa table d'inputs réduite à `columns`.

    Identifiants en TEXT et coordonnées en DOUBLE PRECISION, comme les crée
    `Bats.__scan_old_col` à partir du catalogue. Rend (group_id, tablename).
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO pyabcd.usergroup (name, emails, calculation, tablename) "
            "VALUES (%s, %s, '', '') RETURNING id",
            ["IntegrationTestThermalStudyOpen", emails],
        )
        group_id = cursor.fetchone()[0]
        tablename = f"tbtestopen{group_id}"
        cursor.execute("UPDATE pyabcd.usergroup SET tablename = %s WHERE id = %s", [tablename, group_id])
        if with_table:
            definitions = ["id serial PRIMARY KEY"] + [
                f"{name} double precision" if name in ('latitude', 'longitude') else f"{name} text"
                for name in columns
            ]
            cursor.execute(f"CREATE TABLE pyabcd.{tablename}inputs ({', '.join(definitions)})")
    return group_id, tablename


def _insert(tablename, site, batiment, section=None, lat=None, lon=None):
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO pyabcd.{tablename}inputs (idsite, idbatiment, idsection, latitude, longitude) "
            f"VALUES (%s, %s, %s, %s, %s) RETURNING id",
            [site, batiment, section, lat, lon],
        )
        return cursor.fetchone()[0]


def _execute(sql, params=None):
    with connection.cursor() as cursor:
        cursor.execute(sql, params or [])


def _links(study_id):
    return sorted(ThermalStudyBat.objects.filter(study_id=study_id).values_list('bat_id', flat=True))


# ===========================================================================
# Liste des bâtiments
# ===========================================================================

def test_liste_regroupe_par_site_et_batiment():
    group_id, t = _make_group()
    b1a = _insert(t, "S1", "B1", "sec1", 48.0, 2.0)
    b1b = _insert(t, "S1", "B1", "sec2", 48.0002, 2.0)
    _insert(t, "S1", "B2", "sec1")                              # sans coordonnées
    _insert(t, " S1 ", "B10", "sec1", 48.1, 2.1)               # espaces : même site S1
    _insert(t, "S2", "B1", "sec1", 0.0, 0.0)                   # géocodage raté
    _insert(t, "S1_POT", "B1_POT", "sec1_POT", 48.0, 2.0)      # potentiel : écarté
    _insert(t, "S3", None, "sec1", 48.0, 2.0)                  # sans Id Batiment
    _insert(t, "", "B1", "sec1", 48.0, 2.0)                    # Id Site vide

    listing = sites.list_buildings(group_id)

    check("liste : sites, potentiel écarté", ["S1", "S2"], [s['id_site'] for s in listing['sites']])
    s1 = listing['sites'][0]
    check("liste : bâtiments de S1 dans l'ordre naturel", ["B1", "B2", "B10"],
          [b['id_batiment'] for b in s1['buildings']])
    check("liste : lignes sans site ou sans bâtiment comptées", 2, listing['rows_without_key'])

    b1 = s1['buildings'][0]
    check("liste : B1 couvre deux lignes", (2, [b1a, b1b]), (b1['rows'], b1['bat_ids']))
    check_close("liste : latitude moyenne de B1", 48.0001, b1['coordinates']['latitude'])
    check("liste : B1 sans avertissement", [], b1['warnings'])

    b2 = s1['buildings'][1]
    check("liste : B2 sans coordonnées", None, b2['coordinates']['latitude'])
    check("liste : B2 averti", ['no_coordinates'], [w['code'] for w in b2['warnings']])

    s2b1 = listing['sites'][1]['buildings'][0]
    check("liste : (0, 0) n'est pas une position", (0, 1),
          (s2b1['coordinates']['rows_used'], s2b1['coordinates']['rows_excluded']))


def test_liste_groupe_sans_table_et_groupe_inconnu():
    group_id, _t = _make_group(with_table=False)
    check("sans table : aucun bâtiment", {'sites': [], 'rows_without_key': 0}, sites.list_buildings(group_id))
    check_raises("groupe inconnu", sites.GroupNotFound, lambda: sites.list_buildings(-1))


def test_table_sans_colonne_id_batiment():
    group_id, _t = _make_group(columns=('idsite', 'latitude', 'longitude'))
    exc = check_raises("sans idbatiment", sites.InputsUnavailable, lambda: sites.list_buildings(group_id))
    if exc is not None:
        check("sans idbatiment : le message nomme la colonne", True, 'idbatiment' in str(exc))


def test_table_sans_colonnes_facultatives():
    """Ni section ni coordonnées : les bâtiments se listent, sans point moyen."""
    group_id, t = _make_group(columns=('idsite', 'idbatiment'))
    with connection.cursor() as cursor:
        cursor.execute(f"INSERT INTO pyabcd.{t}inputs (idsite, idbatiment) VALUES ('S1', 'B1')")
    building = sites.list_buildings(group_id)['sites'][0]['buildings'][0]
    check("colonnes facultatives absentes : une ligne", 1, building['rows'])
    check("colonnes facultatives absentes : pas de point", None, building['coordinates']['latitude'])


# ===========================================================================
# Ouverture et resynchronisation (§ 4.4)
# ===========================================================================

def test_ouverture_cree_puis_ne_reecrit_rien():
    group_id, t = _make_group()
    r1 = _insert(t, "S1", "B1", "sec1", 48.0, 2.0)
    r2 = _insert(t, "S1", "B1", "sec2", 48.0002, 2.0)
    _insert(t, "S1", "B2", "sec1", 48.5, 2.5)

    study, building, sync = studies.open_study(group_id, "S1", "B1", created_by="a@test.invalid")

    check("création : compte rendu", (True, [r1, r2], [], []),
          (sync['created'], sync['rows_added'], sync['rows_removed_missing'], sync['rows_removed_rekeyed']))
    check("création : liens", [r1, r2], _links(study.pk))
    check("création : liens portent le groupe", {group_id},
          set(ThermalStudyBat.objects.filter(study=study).values_list('group_id', flat=True)))
    study.refresh_from_db()
    check_close("création : latitude moyenne", 48.0001, study.latitude)
    check("création : auteur", "a@test.invalid", study.created_by)
    check("création : pas à revoir", False, study.needs_review)
    check("création : lignes décrites", [r1, r2], [line['bat_id'] for line in building['lines']])
    updated_at = study.updated_at

    study2, _building, sync2 = studies.open_study(group_id, "S1", "B1")
    check("réouverture : même étude", study.pk, study2.pk)
    check("réouverture : rien n'a changé", (False, False), (sync2['created'], sync2['changed']))
    study.refresh_from_db()
    check("réouverture : updated_at inchangé", updated_at, study.updated_at)
    check("une seule étude pour le couple", 1,
          ThermalStudy.objects.filter(group_id=group_id, id_site="S1", id_batiment="B1").count())


def test_espaces_normalises():
    group_id, t = _make_group()
    _insert(t, " S1", "B1 ", "sec1", 48.0, 2.0)
    study, _b, _s = studies.open_study(group_id, "S1  ", " B1")
    check("espaces : couple enregistré sans espaces", ("S1", "B1"), (study.id_site, study.id_batiment))
    check("espaces : la ligne est rattachée", 1, len(_links(study.pk)))


def test_section_ajoutee_proche_pas_a_revoir():
    group_id, t = _make_group()
    _insert(t, "S1", "B1", "sec1", 48.0, 2.0)
    _insert(t, "S1", "B1", "sec2", 48.0002, 2.0)
    study, _b, _s = studies.open_study(group_id, "S1", "B1")
    ThermalResult.objects.create(study=study)
    r3 = _insert(t, "S1", "B1", "sec3", 48.0001, 2.0)   # au point moyen : il ne bouge pas

    _study, _b, sync = studies.open_study(group_id, "S1", "B1")

    check("ajout proche : ligne rattachée", [r3], sync['rows_added'])
    check_close("ajout proche : déplacement nul", 0.0, sync['moved_m'], tol=0.01)
    study.refresh_from_db()
    check("ajout proche : pas à revoir", False, study.needs_review)
    check("ajout proche : résultat périmé (le bâtiment a changé)", True,
          ThermalResult.objects.get(study=study).stale)


def test_section_ajoutee_loin_a_revoir():
    group_id, t = _make_group()
    _insert(t, "S1", "B1", "sec1", 48.0, 2.0)
    study, _b, _s = studies.open_study(group_id, "S1", "B1")
    ThermalResult.objects.create(study=study)
    _insert(t, "S1", "B1", "sec2", 48.001, 2.0)          # point moyen déplacé de ~56 m

    _study, _b, sync = studies.open_study(group_id, "S1", "B1")

    check("ajout loin : déplacement au-delà de 5 m", True, (sync['moved_m'] or 0) > studies.MOVE_THRESHOLD_M)
    check("ajout loin : signalé", True, sync['marked_for_review'])
    study.refresh_from_db()
    check("ajout loin : à revoir", True, study.needs_review)
    check("ajout loin : motif", True, "déplacé" in study.review_reason)
    check_close("ajout loin : nouveau point moyen", 48.0005, study.latitude)
    check("ajout loin : résultat périmé", True, ThermalResult.objects.get(study=study).stale)


def test_ligne_rebaptisee_et_ligne_disparue():
    group_id, t = _make_group()
    r1 = _insert(t, "S1", "B1", "sec1", 48.0, 2.0)
    r2 = _insert(t, "S1", "B1", "sec2", 48.0, 2.0)
    r3 = _insert(t, "S1", "B1", "sec3", 48.0, 2.0)
    study, _b, _s = studies.open_study(group_id, "S1", "B1")
    _execute(f"UPDATE pyabcd.{t}inputs SET idbatiment = 'B9' WHERE id = %s", [r2])
    _execute(f"DELETE FROM pyabcd.{t}inputs WHERE id = %s", [r3])

    _study, _b, sync = studies.open_study(group_id, "S1", "B1")

    check("détachées : rebaptisée", [r2], sync['rows_removed_rekeyed'])
    check("détachées : disparue", [r3], sync['rows_removed_missing'])
    check("détachées : liens restants", [r1], _links(study.pk))
    study.refresh_from_db()
    check("détachées : à revoir (même règle que D9)", True, study.needs_review)
    check("détachées : motif", True, studies.REASON_ROWS_LEFT in study.review_reason)

    other, _b, sync_other = studies.open_study(group_id, "S1", "B9")
    check("rebaptisée : rattachée au nouveau couple", [r2], _links(other.pk))
    check("rebaptisée : nouvelle étude", True, sync_other['created'])


def test_coordonnee_corrigee_sans_changement_de_lignes():
    """Les lignes ne changent pas, une latitude si : le point moyen suit."""
    group_id, t = _make_group()
    r1 = _insert(t, "S1", "B1", "sec1", 48.0, 2.0)
    study, _b, _s = studies.open_study(group_id, "S1", "B1")
    _execute(f"UPDATE pyabcd.{t}inputs SET latitude = 48.001 WHERE id = %s", [r1])

    _study, _b, sync = studies.open_study(group_id, "S1", "B1")

    check("valeur modifiée : aucune ligne ajoutée ni retirée", ([], [], []),
          (sync['rows_added'], sync['rows_removed_missing'], sync['rows_removed_rekeyed']))
    study.refresh_from_db()
    check_close("valeur modifiée : latitude suivie", 48.001, study.latitude)
    check("valeur modifiée : à revoir (~111 m)", True, study.needs_review)


def test_coordonnees_perdues():
    group_id, t = _make_group()
    _insert(t, "S1", "B1", "sec1", 48.0, 2.0)
    study, _b, _s = studies.open_study(group_id, "S1", "B1")
    _execute(f"UPDATE pyabcd.{t}inputs SET latitude = NULL, longitude = NULL")

    _study, building, sync = studies.open_study(group_id, "S1", "B1")
    study.refresh_from_db()
    check("perdues : point moyen effacé", (None, None), (study.latitude, study.longitude))
    check("perdues : à revoir", True, study.needs_review)
    check("perdues : motif", True, studies.REASON_COORDINATES_LOST in study.review_reason)
    check("perdues : la page est avertie", ['no_coordinates'], [w['code'] for w in building['warnings']])

    _study, _b, sync2 = studies.open_study(group_id, "S1", "B1")
    check("perdues : la réouverture suivante ne réécrit rien", False, sync2['changed'])


def test_batiment_sans_coordonnees_cree_quand_meme():
    group_id, t = _make_group()
    _insert(t, "S1", "B1", "sec1")
    study, building, sync = studies.open_study(group_id, "S1", "B1")
    check("sans coordonnées : étude créée", True, sync['created'])
    check("sans coordonnées : pas de point", None, study.latitude)
    check("sans coordonnées : pas à revoir", False, study.needs_review)
    check("sans coordonnées : avertissement", ['no_coordinates'], [w['code'] for w in building['warnings']])


def test_batiment_inconnu_rien_n_est_ecrit():
    group_id, t = _make_group()
    r1 = _insert(t, "S1", "B1", "sec1", 48.0, 2.0)

    check_raises("inconnu", studies.BuildingNotFound, lambda: studies.open_study(group_id, "S1", "B404"))
    check("inconnu : aucune étude créée", 0, ThermalStudy.objects.filter(group_id=group_id).count())

    # Étude existante dont toutes les lignes ont changé de couple : ni modifiée, ni supprimée.
    study, _b, _s = studies.open_study(group_id, "S1", "B1")
    _execute(f"UPDATE pyabcd.{t}inputs SET idbatiment = 'B2' WHERE id = %s", [r1])
    exc = check_raises("plus aucune ligne", studies.BuildingNotFound,
                       lambda: studies.open_study(group_id, "S1", "B1"))
    check("plus aucune ligne : l'exception désigne l'étude", study.pk, getattr(getattr(exc, 'study', None), 'pk', None))
    check("plus aucune ligne : liens inchangés", [r1], _links(study.pk))
    study.refresh_from_db()
    check("plus aucune ligne : pas marquée", False, study.needs_review)


# ===========================================================================
# Endpoints : droits (module réservé à l'ADMIN) et lecture sans écriture
# ===========================================================================

class _JwtUser(dict):
    """Ce que `CustomJWTAuthentication` met dans `request.user` : les claims, lus par `.get`."""
    is_authenticated = True


_factory = APIRequestFactory()
# ADMIN agit, READER est membre avec un rôle de saisie (CONTRIBUTEUR) et se voit
# tout refuser, OUTSIDER est ADMIN mais hors du groupe.
ADMIN = "admin.tbopen@test.invalid"
READER = "lecteur.tbopen@test.invalid"
OUTSIDER = "dehors.tbopen@test.invalid"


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


def test_droits_des_endpoints():
    group_id, t = _make_group(emails=f"{ADMIN};{READER}")
    _insert(t, "S1", "B1", "sec1", 48.0, 2.0)
    _user_with_role(ADMIN, "ADMIN")
    _user_with_role(READER, "CONTRIBUTEUR")
    _user_with_role(OUTSIDER, "ADMIN")
    body = {'group_id': group_id, 'id_site': "S1", 'id_batiment': "B1"}

    # Hors du groupe : rien, même ADMIN.
    check("hors groupe : liste refusée", 403, _call(tb_sites_get, 'get', OUTSIDER, {'group_id': group_id})[0])
    check("hors groupe : ouverture refusée", 403, _call(tb_study_open, 'post', OUTSIDER, body)[0])

    # Membre avec un rôle de saisie, sans ADMIN : le module lui est fermé, en
    # lecture comme en écriture.
    check("membre CONTRIBUTEUR : liste refusée", 403,
          _call(tb_sites_get, 'get', READER, {'group_id': group_id})[0])
    check("membre CONTRIBUTEUR : ouverture refusée", 403, _call(tb_study_open, 'post', READER, body)[0])
    check("membre CONTRIBUTEUR : aucune étude créée", 0, ThermalStudy.objects.filter(group_id=group_id).count())

    # Admin, bâtiment sans étude : la liste le montre avec son point moyen et
    # « aucune étude », sans rien écrire.
    code, payload = _call(tb_sites_get, 'get', ADMIN, {'group_id': group_id})
    check("admin : liste lisible", 200, code)
    check("admin : peut écrire", True, payload.get('can_write'))
    building = payload['sites'][0]['buildings'][0]
    check("liste : aucune étude", None, building['study'])
    check_close("liste : point moyen calculé à la volée", 48.0, building['coordinates']['latitude'])
    check("liste : les ids de lignes ne sortent pas", False, 'bat_ids' in building)
    check("liste : aucune étude créée", 0, ThermalStudy.objects.filter(group_id=group_id).count())

    # Admin : ouvre, donc crée.
    code, payload = _call(tb_study_open, 'post', ADMIN, body)
    check("admin : ouverture", 200, code)
    check("admin : étude créée", True, payload.get('sync', {}).get('created'))
    check("admin : auteur", ADMIN, payload.get('study', {}).get('created_by'))
    check("admin : étapes vides", {'environment': False, 'building': False, 'building_configured': False,
                                   'weather': False, 'setpoints': False, 'result': False,
                                   'result_stale': False},
          payload.get('study', {}).get('steps'))

    # Liste, étude existante : rendue telle qu'enregistrée, sans resynchronisation.
    _insert(t, "S1", "B1", "sec2", 48.0, 2.0)
    code, payload = _call(tb_sites_get, 'get', ADMIN, {'group_id': group_id})
    study_state = payload['sites'][0]['buildings'][0]['study']
    check("liste : étude rendue", True, study_state is not None)
    check("liste : liens en retard signalés", False, (study_state or {}).get('links_match'))
    check("liste : rien n'a été écrit", 1,
          ThermalStudyBat.objects.filter(group_id=group_id).count())

    check("paramètre manquant", 400, _call(tb_study_open, 'post', ADMIN, {'group_id': group_id})[0])
    check("bâtiment inconnu", 404,
          _call(tb_study_open, 'post', ADMIN, {**body, 'id_batiment': "B404"})[0])


SCENARIOS = [
    test_liste_regroupe_par_site_et_batiment,
    test_liste_groupe_sans_table_et_groupe_inconnu,
    test_table_sans_colonne_id_batiment,
    test_table_sans_colonnes_facultatives,
    test_ouverture_cree_puis_ne_reecrit_rien,
    test_espaces_normalises,
    test_section_ajoutee_proche_pas_a_revoir,
    test_section_ajoutee_loin_a_revoir,
    test_ligne_rebaptisee_et_ligne_disparue,
    test_coordonnee_corrigee_sans_changement_de_lignes,
    test_coordonnees_perdues,
    test_batiment_sans_coordonnees_cree_quand_meme,
    test_batiment_inconnu_rien_n_est_ecrit,
    test_droits_des_endpoints,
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
