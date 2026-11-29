#!/usr/bin/env python3
"""
*** CE FICHIER N'A JAMAIS ÉTÉ EXÉCUTÉ. ***

Test d'intégration de `group_add.py::add_or_replace_group` (création des
tables dynamiques `{tablename}inputs`/`{tablename}indicators` d'un groupe) et,
en corollaire, de `group_remove.py::remove_group`. Nécessite une vraie base
Postgres avec le schéma `pyabcd` déjà migré (tables catalogue `inputs`,
`indicators`, `usergroup` peuplées) — voir
`recette/prompts_a_relancer/02_tests_integration_moteur_calcul.md` pour la
procédure de démarrage de l'environnement (MCP `cadriciel`, projet `pyabcd`
id 3562, ou lancement local via `.cadriciel/bin/run/backend.js`). Écrit sans
connexion réelle : à relire attentivement avant la première exécution.

Rejoint la convention du dépôt pour les tests qui ont BESOIN d'une connexion
DB réelle — cf. `Excel/sql_compiler/test_sql_compiler.py` (référence la plus
proche : script autonome, `check`/`failures`/`sys.exit(1)`, bootstrap Django,
tables catalogue réelles lues en direct plutôt que supposées).

Portée : `recette/prompts_a_relancer/03_tests_integration_batiments_et_groupes.md`,
point 3 (`group_add.py:122-142` — création des tables vides avec les bonnes
colonnes). Le pipeline d'import bâtiments et `Bats.getIdsWhere` sont testés à
part dans `endpoints/buildings/test_bat_import_integration.py`.

-------------------------------------------------------------------------
Comment ce fichier appelle une vue DRF sans passer par le dispatch complet
-------------------------------------------------------------------------
`add_or_replace_group` et `remove_group` sont décorées par `@api_view(...)`,
qui les remplace dans le module par `WrappedAPIView.as_view()` — les appeler
normalement exigerait un `HttpRequest` réel ET une authentification JWT
(`CurrentUserMiddleware`, cf. `cadriciel/api/middleware.py`, pose
`request.user` comme un objet dynamique `{'get': lambda...}` construit par
`CustomJWTAuthentication.authenticate`, AVANT le dispatch DRF ; le dispatch
DRF lui-même ré-authentifie ensuite via ses propres `authentication_classes`
pour peupler le `request.user` que la vue lit réellement — chaîne trop
incertaine à reproduire fidèlement sans pouvoir exécuter et observer).

On reprend donc EXACTEMENT la technique déjà validée dans ce dépôt par
`endpoints/async_dispatch/test_async_dispatch_pure.py` (Lot A10,
`async_dispatch_status.cls()`) : `APIView.as_view()` pose `view.cls =
WrappedAPIView` sur l'objet renvoyé (comportement documenté et stable de
DRF), et la méthode HTTP posée sur `WrappedAPIView` par `api_view` ignore
`self` — elle exécute le corps ORIGINAL de la vue avec le `request` fourni,
sans jamais entrer dans `APIView.dispatch()` (donc sans authentification DRF
par défaut, sans négociation de contenu, sans CSRF). Un objet requête minimal
factice (`_FakeRequest`) suffit alors, à condition d'exposer exactement ce
que le corps de la vue lit — vérifié ligne à ligne dans `group_add.py` et
`group_remove.py` avant d'écrire ce fichier : `request.user.get("email")` et
`request.data.get(...)`, rien d'autre.

-------------------------------------------------------------------------
Découverte notable (à signaler) : `remove_group` ne supprime PAS les tables
-------------------------------------------------------------------------
`group_remove.py::remove_group` (lues intégralement) ne fait que
`DB.delete_row(group[0]["id"])` sur la table `usergroup` — les tables
`{tablename}inputs`/`{tablename}indicators` créées par `add_or_replace_group`
ne sont JAMAIS supprimées par le chemin de suppression officiel. Un groupe
supprimé laisse donc deux tables orphelines en base, invisibles depuis
l'écran (plus aucune ligne `usergroup` n'y pointe) mais toujours présentes.
Vérifié explicitement ci-dessous, dans la partie "nettoyage" de
`test_creation_groupe_tables_vides_bonnes_colonnes` (assertions "existe
TOUJOURS après remove_group"), plutôt qu'affirmé sans preuve. Le nettoyage de
CE fichier va donc plus loin que `remove_group` (DROP TABLE explicite) pour
rester rejouable sans résidu.

Exécution (plus tard, contre un environnement réel) :
`python test_group_add_integration.py` depuis ce dossier.
"""
import os
import sys
import json

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from pyabcd.api.v1.endpoints.groups.group_add import add_or_replace_group  # noqa: E402
from pyabcd.api.v1.endpoints.groups.group_remove import remove_group  # noqa: E402
from django.db import connection  # noqa: E402
from pyabcd.api.v1.Database.BDD import database  # noqa: E402
from pyabcd.api.v1.Database import BDD_schema_cache as schema_cache  # noqa: E402
from pyabcd.api.v1.Utils.Text import simplify  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


# ===========================================================================
# Email de test. Il ne suffit plus qu'il se termine par "@cerema.fr" : depuis
# la migration 0005, `Utils/autorized.py::autorization.admin()` lit le rôle
# ADMIN dans la table `profil` au lieu de renvoyer
# `self.email.endswith("@cerema.fr")`. Le compte de test reçoit donc ce rôle
# dans `_grant_admin()` avant les scénarios, et le perd dans `_revoke_admin()`
# après — un droit d'administration laissé en base serait un résidu bien plus
# gênant qu'une table orpheline.
#
# Réutilisé aussi comme membre du groupe (`emails`) pour que
# `autorization.group(group_id)` (comparaison par SOUS-CHAÎNE sur le champ
# `emails` brut, pas une liste) passe dans les tests qui en ont besoin.
# ===========================================================================
TEST_EMAIL = "integration.test@cerema.fr"

GROUP_NAME = "IntegrationTestGroupAdd"


def _grant_admin(email):
    """Crée au besoin l'utilisateur de test et lui attribue le rôle ADMIN.

    Renvoie True si le compte a été créé par cette fonction — auquel cas
    `_revoke_admin` le supprimera entièrement, au lieu de se contenter de
    retirer le rôle d'un compte préexistant.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT id FROM users WHERE email = %s", [email])
        row = cursor.fetchone()
        cree = row is None
        if cree:
            cursor.execute(
                "INSERT INTO users (email, info) VALUES (%s, %s::jsonb) RETURNING id",
                [email, '{}'],
            )
            row = cursor.fetchone()
        cursor.execute("""
            INSERT INTO profil (utilisateur_id, role_id)
            SELECT %s, id FROM roles WHERE name = 'ADMIN'
            ON CONFLICT DO NOTHING
        """, [row[0]])
    return cree


def _revoke_admin(email, supprimer_le_compte):
    """Retire le rôle ADMIN du compte de test (et le compte s'il a été créé ici)."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT id FROM users WHERE email = %s", [email])
            row = cursor.fetchone()
            if not row:
                return
            cursor.execute("""
                DELETE FROM profil
                WHERE utilisateur_id = %s
                  AND role_id IN (SELECT id FROM roles WHERE name = 'ADMIN')
            """, [row[0]])
            if supprimer_le_compte:
                cursor.execute("DELETE FROM profil WHERE utilisateur_id = %s", [row[0]])
                cursor.execute("DELETE FROM users WHERE id = %s", [row[0]])
    except Exception as e:
        print(f"⚠️ Retrait du rôle ADMIN de {email!r} échoué : {e}")


class _FakeUser:
    """Reproduit l'interface réellement lue par les vues (`request.user.get
    ("email")`) — en production, `request.user` est posé par
    `CurrentUserMiddleware` comme un objet dynamique à `.get()`
    (`cadriciel/auth/custom_jwt_auth.py:62-67`, `type('User', (), {'get':
    lambda self,key,default=None: self._jwt_data.get(key,default), ...})()`),
    jamais un `django.contrib.auth` User classique."""
    def __init__(self, email):
        self._email = email

    def get(self, key, default=None):
        if key == "email":
            return self._email
        return default


class _FakeRequest:
    """Objet requête minimal : seuls `.user` et `.data` sont lus par
    `add_or_replace_group`/`remove_group` (vérifié ligne à ligne)."""
    def __init__(self, email, data=None):
        self.user = _FakeUser(email)
        self.data = data or {}


def _extract_view_callable(view_func, http_method):
    """cf. docstring de fichier : extrait le corps réel d'une vue @api_view
    via `.cls()`, sans dispatch DRF. Retourne (callable, None) ou
    (None, message_impasse)."""
    if not hasattr(view_func, 'cls'):
        return None, (
            f"{getattr(view_func, '__name__', view_func)!r} n'expose pas .cls "
            "(normalement posé par APIView.as_view()) — l'extraction hors "
            "dispatch DRF n'est plus possible avec les versions installées "
            "de DRF/drf-yasg."
        )
    instance = view_func.cls()
    handler = getattr(instance, http_method, None)
    if handler is None:
        return None, f".cls() n'expose pas de méthode {http_method!r}."
    return handler, None


def _call_view(view_func, http_method, fake_request):
    """Retourne (response, impasse). Si impasse n'est pas None, l'appelant
    doit l'ajouter à `failures` et abandonner le scénario en cours plutôt que
    de déréférencer une réponse absente."""
    handler, impasse = _extract_view_callable(view_func, http_method)
    if impasse:
        return None, impasse
    return handler(fake_request), None


def _json(response):
    return json.loads(response.content.decode("utf-8"))


def _drop_group_tables(tablename):
    """DROP TABLE explicite des deux tables dynamiques — nécessaire car
    `remove_group` ne le fait pas (cf. découverte documentée en tête de
    fichier). Reproduit exactement le motif de
    `bat_cleanup_import.py:96-99` (DROP IF EXISTS + invalidation du cache de
    schéma)."""
    for suffix in ("inputs", "indicators"):
        tbl = database(f"{tablename}{suffix}")
        tbl.execute(f"DROP TABLE IF EXISTS {tbl.table_scheme}.{tbl.table_name}")
        schema_cache.invalidate(tbl.table_scheme, tbl.table_name)


def _purge_group_if_exists(group_name):
    """Best-effort, exécuté avant toute assertion : supprime un résidu d'une
    exécution précédente interrompue (groupe + ses deux tables), pour que ce
    script reste rejouable sans intervention manuelle. Ne fait pas partie du
    scénario testé — une exception ici n'est pas remontée en échec de test."""
    try:
        DB = database("usergroup")
        rows = DB.get_rows_from_attr("name", group_name)
        for row in rows:
            tablename = row.get("tablename")
            if tablename:
                _drop_group_tables(tablename)
            DB.delete_row(row["id"])
    except Exception as e:
        print(f"⚠️ Purge préalable échouée pour {group_name!r} (ignorée) : {e}")


# ===========================================================================
# Scénario principal : création d'un groupe -> tables inputs/indicators
# créées VIDES, avec les colonnes attendues (group_add.py:122-142).
#
# Les colonnes attendues ne sont PAS devinées : elles sont recalculées ici à
# partir des VRAIES tables catalogue `inputs`/`indicators` lues en direct
# (mêmes appels que group_add.py lui-même : `database("inputs").get_list
# (["name","type"])`, `database("indicators").get_list(["name"])`), plus les
# trois colonnes de base toujours présentes (`id`, `batid`, `groupids`,
# group_add.py:130 : `data_inputs = {"batid":0,"groupids":"str"}`). C'est la
# seule façon de vérifier "les bonnes colonnes" sans connaître par avance le
# contenu réel du catalogue de cet environnement.
# ===========================================================================

def test_creation_groupe_tables_vides_bonnes_colonnes():
    print("--- add_or_replace_group : création -> tables inputs/indicators vides, bonnes colonnes ---")
    _purge_group_if_exists(GROUP_NAME)

    fake_request = _FakeRequest(TEST_EMAIL, data={
        "group_name": GROUP_NAME,
        "emails": TEST_EMAIL,
        "calculation": "",
    })
    response, impasse = _call_view(add_or_replace_group, 'post', fake_request)
    if impasse:
        failures.append(f"test_creation_groupe_tables_vides_bonnes_colonnes : {impasse}")
        return

    check("add_or_replace_group (création) : status 200", 200, response.status_code)
    body = _json(response)
    check("add_or_replace_group (création) : group_name renvoyé", GROUP_NAME, body.get("group_name"))
    check("add_or_replace_group (création) : emails renvoyés", TEST_EMAIL, body.get("users"))

    # Le corps de réponse ne donne ni id ni tablename (group_add.py:143-150) :
    # on les relit depuis la table usergroup, comme le ferait tout appelant réel.
    group_rows = database("usergroup").get_rows_from_attr("name", GROUP_NAME)
    check("un seul groupe usergroup nommé GROUP_NAME après création", 1, len(group_rows))
    if len(group_rows) != 1:
        return
    group_id = group_rows[0]["id"]
    tablename = group_rows[0]["tablename"]
    check(
        "tablename suit le motif 'bat'+simplify(nom)+str(id) (group_add.py:104)",
        "bat" + simplify(GROUP_NAME) + str(group_id), tablename,
    )

    # --- Colonnes attendues, recalculées depuis le catalogue réel ---
    inputs_catalog = database("inputs").get_list(["name", "type"])
    indicators_catalog = database("indicators").get_list(["name"])
    base_cols = {"id", "batid", "groupids"}
    expected_inputs_cols = base_cols | {simplify(row["name"]) for row in inputs_catalog}
    expected_indicators_cols = base_cols | {simplify(row["name"]) for row in indicators_catalog}

    actual_inputs_cols = set(database(f"{tablename}inputs").get_columns())
    actual_indicators_cols = set(database(f"{tablename}indicators").get_columns())

    check(f"{tablename}inputs : colonnes = base + catalogue inputs simplifié",
          expected_inputs_cols, actual_inputs_cols)
    check(f"{tablename}indicators : colonnes = base + catalogue indicators simplifié",
          expected_indicators_cols, actual_indicators_cols)

    # --- Tables vides à la création ---
    inputs_rows = database(f"{tablename}inputs").get_rows_where([])
    indicators_rows = database(f"{tablename}indicators").get_rows_where([])
    check(f"{tablename}inputs vide à la création", [], inputs_rows)
    check(f"{tablename}indicators vide à la création", [], indicators_rows)

    # ===========================================================================
    # Ré-appel sur un groupe existant (branche `len(group)>0`, group_add.py:88-96) :
    # met à jour les métadonnées (emails/calculation/tablename recalculé), ne
    # touche PAS aux tables (le bloc `if create_table:` — group_add.py:122 — est
    # sauté entièrement). Un changement du catalogue depuis la création
    # n'est donc jamais répercuté par un simple ré-appel — caractéristique du
    # code réel, pas un artefact du test.
    # ===========================================================================
    print("--- add_or_replace_group : ré-appel sur groupe existant -> métadonnées mises à jour, tables intactes ---")
    updated_emails = TEST_EMAIL + ";second.membre@cerema.fr"
    fake_request2 = _FakeRequest(TEST_EMAIL, data={
        "group_name": GROUP_NAME,
        "emails": updated_emails,
        "calculation": "[1,2]",
    })
    response2, impasse2 = _call_view(add_or_replace_group, 'post', fake_request2)
    if impasse2:
        failures.append(f"test_creation_groupe_tables_vides_bonnes_colonnes (ré-appel) : {impasse2}")
        return
    check("add_or_replace_group (ré-appel) : status 200", 200, response2.status_code)

    group_rows_after = database("usergroup").get_rows_from_attr("name", GROUP_NAME)
    check("toujours un seul groupe usergroup nommé GROUP_NAME après ré-appel", 1, len(group_rows_after))
    if len(group_rows_after) == 1:
        check("id inchangé après ré-appel (update, pas recréation)", group_id, group_rows_after[0]["id"])
        check("tablename inchangé après ré-appel", tablename, group_rows_after[0]["tablename"])
        check("emails mis à jour après ré-appel", updated_emails, group_rows_after[0]["emails"])

    # Tables toujours vides et de même structure : le ré-appel n'y touche pas.
    actual_inputs_cols_after = set(database(f"{tablename}inputs").get_columns())
    check(f"{tablename}inputs : colonnes inchangées après ré-appel", expected_inputs_cols, actual_inputs_cols_after)
    check(f"{tablename}inputs toujours vide après ré-appel", [], database(f"{tablename}inputs").get_rows_where([]))

    # --- Nettoyage : d'abord le chemin officiel (remove_group), qui laisse
    # les tables en place (découverte documentée en tête de fichier) ---
    print("--- remove_group : supprime la ligne usergroup, PAS les tables (découverte documentée) ---")
    fake_remove_request = _FakeRequest(TEST_EMAIL, data={"group_name": GROUP_NAME})
    remove_response, remove_impasse = _call_view(remove_group, 'delete', fake_remove_request)
    if remove_impasse:
        failures.append(f"test_creation_groupe_tables_vides_bonnes_colonnes (remove_group) : {remove_impasse}")
        # Le groupe reste dans ce cas -> purge directe pour ne pas laisser de résidu.
        _purge_group_if_exists(GROUP_NAME)
        return
    check("remove_group : status 200", 200, remove_response.status_code)
    check("usergroup : plus aucune ligne nommée GROUP_NAME après remove_group",
          [], database("usergroup").get_rows_from_attr("name", GROUP_NAME))
    check(f"{tablename}inputs : existe TOUJOURS après remove_group (table orpheline, cf. découverte)",
          True, database(f"{tablename}inputs").exist())
    check(f"{tablename}indicators : existe TOUJOURS après remove_group (table orpheline, cf. découverte)",
          True, database(f"{tablename}indicators").exist())

    # --- Nettoyage complet (au-delà de ce que fait remove_group), pour que
    # ce script reste rejouable sans résidu, comme demandé ---
    _drop_group_tables(tablename)
    check(f"{tablename}inputs supprimée après nettoyage explicite", False, database(f"{tablename}inputs").exist())
    check(f"{tablename}indicators supprimée après nettoyage explicite", False, database(f"{tablename}indicators").exist())


# ===========================================================================
# Vérifications négatives, exercées via le VRAI corps de la vue, pas
# réimplémentées. Elles atteignent désormais la DB : `autorization.admin()`
# interroge users/profil/roles au lieu de court-circuiter sur le domaine de
# l'email. C'est justement ce qu'on veut vérifier — un compte sans rôle ADMIN
# est refusé, quel que soit son domaine.
# ===========================================================================

def test_utilisateur_non_admin_refuse():
    print("--- add_or_replace_group : compte sans rôle ADMIN -> 401 ---")
    fake_request = _FakeRequest("quelquun@exemple.com", data={
        "group_name": "PeuImporteCeGroupeNeSeraJamaisCree",
    })
    response, impasse = _call_view(add_or_replace_group, 'post', fake_request)
    if impasse:
        failures.append(f"test_utilisateur_non_admin_refuse : {impasse}")
        return
    check("email non-admin -> 401", 401, response.status_code)
    body = _json(response)
    check("email non-admin -> message d'erreur explicite", "Utilisateur non autorisé", body.get("error"))


def test_group_name_manquant_refuse():
    print("--- add_or_replace_group : group_name absent -> 400 MISSING_PARAMETERS ---")
    fake_request = _FakeRequest(TEST_EMAIL, data={})
    response, impasse = _call_view(add_or_replace_group, 'post', fake_request)
    if impasse:
        failures.append(f"test_group_name_manquant_refuse : {impasse}")
        return
    check("group_name absent -> 400", 400, response.status_code)
    body = _json(response)
    check("group_name absent -> MISSING_PARAMETERS", "MISSING_PARAMETERS", body.get("error"))


if __name__ == "__main__":
    compte_cree = _grant_admin(TEST_EMAIL)
    try:
        test_creation_groupe_tables_vides_bonnes_colonnes()
        test_utilisateur_non_admin_refuse()
        test_group_name_manquant_refuse()
    finally:
        # Dans un finally : un scénario qui échoue ne doit pas laisser un
        # compte administrateur derrière lui.
        _revoke_admin(TEST_EMAIL, compte_cree)

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
