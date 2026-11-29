#!/usr/bin/env python3
"""
*** CE FICHIER N'A JAMAIS ÉTÉ EXÉCUTÉ. ***

Test d'intégration du pipeline complet d'import de bâtiments
(`bat_prepare_import` -> `bat_process_all` -> `bat_cleanup_import`) et de
`batiments.py::Bats.add_line`/`getIdsWhere` en conditions réelles. Nécessite
une vraie base Postgres avec le schéma `pyabcd` déjà migré (tables catalogue
`inputs`/`indicators`/`usergroup` peuplées) — voir
`recette/prompts_a_relancer/02_tests_integration_moteur_calcul.md` pour la
procédure de démarrage de l'environnement (MCP `cadriciel`, projet `pyabcd`
id 3562, ou lancement local via `.cadriciel/bin/run/backend.js`). Écrit sans
connexion réelle : à relire attentivement avant la première exécution.

Suit la même convention que `Excel/sql_compiler/test_sql_compiler.py` (script
autonome, `check`/`failures`/`sys.exit(1)`, bootstrap Django) et reprend la
technique d'extraction de vue `.cls()` documentée en détail dans
`endpoints/groups/test_group_add_integration.py` (même dépôt, section
"Comment ce fichier appelle une vue DRF sans passer par le dispatch complet")
et déjà validée dans ce dépôt par
`endpoints/async_dispatch/test_async_dispatch_pure.py` (Lot A10). Ce fichier
crée et nettoie SES PROPRES groupes de test (distincts de
`IntegrationTestGroupAdd` utilisé par `test_group_add_integration.py`), pour
rester exécutable indépendamment.

Portée : `recette/prompts_a_relancer/03_tests_integration_batiments_et_groupes.md`,
points 4 et 5. Volontairement PAS testé ici : `bat_process_entity` (chemin
ligne-à-ligne, structurellement identique à un `add_line()` unique — déjà
couvert par le scénario `_POT`/landmine ci-dessous — et non mentionné comme
prioritaire par le prompt, qui cite `process_all`) ; `calculateForce`/le
recalcul déclenché par `buildings_to_recalculate` (hors périmètre de ce
fichier, cf. `02_tests_integration_moteur_calcul.md`).

-------------------------------------------------------------------------
Découverte notable n°1 : `add_line()`/`add_lines_batch()` n'acceptent QUE des
clés déjà simplifiées
-------------------------------------------------------------------------
`Bats.add_line` (batiments.py:851-944) ne simplifie JAMAIS les clés de
`values_dict` avant de les écrire : `DBinp.set().add_row(values_dict)`
(ligne 886) transmet le dict tel quel, et `BDD_set.py::add_row` REFUSE toute
clé contenant un espace ("Les noms de colonnes ne peuvent contenir
d'espaces"). Passer directement `{"Id Section": "SEC1", ...}` à `add_line()`
lèverait donc une exception au moment de l'écriture — capturée par le `try/
except` englobant de `add_line` (ligne 878-901), qui la transforme en
`{'status': 'error', 'message': "Aucun identifiant valide fourni..."}`,
message TROMPEUR puisque l'identifiant EST valide, c'est son ÉCRITURE qui
échoue. En production, cette situation n'arrive jamais : les clés arrivent
déjà simplifiées depuis `bat_prepare_import.py:199`
(`simplify(str(cell_value).strip())` appliqué aux en-têtes Excel avant tout
stockage). Les appels directs à `Bats.add_line()` de ce fichier utilisent
donc des clés déjà simplifiées (`"idsection"`, jamais `"Id Section"`), pour
appeler la méthode dans les conditions où elle est réellement invoquée par le
reste de l'application. Contraste à noter avec `_resolve_add_line_conditions`
(testée en isolation dans `../../test_batiments_pure.py`), qui SIMPLIFIE ses
propres comparaisons en interne et tolère donc les deux formes — d'où
l'absence de ce piège dans les tests purs du Lot A6.

-------------------------------------------------------------------------
Découverte notable n°2 (CORRIGÉE) : `getIdsWhere([])` plantait (pas
d'exception masquée) dès qu'une ligne existante avait un identifiant NULL
-------------------------------------------------------------------------
Correction : le bloc "Correction stricte" ne teste plus `.endswith('_POT')`
que sur des chaînes (`_is_pot`) ; un identifiant NULL n'est jamais un
potentiel et la ligne est conservée. C'était la cause de l'erreur
« 'NoneType' object has no attribute 'endswith' » de l'export des clés
d'accès en recette (le groupe y contient des lignes sans "Id Section",
contrairement aux données de dev). Le test ci-dessous vérifie désormais
l'absence de plantage ; le texte historique est conservé pour mémoire.

Demande explicite du prompt : vérifier qu'aucune exception silencieuse n'est
masquée dans `getIdsWhere` (batiments.py:1335-1491), qui a des blocs `try/
except` désactivés (`if True:`/`else:` avec code mort commenté). Lu en
détail : le bloc "Correction stricte" (lignes 1432-1447, jamais désactivé,
celui-là) calcule `is_pot_triplet = all(supp_ids_input[i][j].endswith
('_POT') for i in range(len(L_identifiants)))` pour CHAQUE ligne de la table
(`for _j_ in range(inpn)`), PAS seulement pour les lignes dont le suffixe
`_POT` est déjà connu — `.endswith()` est donc appelé inconditionnellement
sur les 3 colonnes identifiantes de CHAQUE ligne. Un groupe réel où un import
ne renseigne pas toujours les 3 identifiants (ex. pas de "Id Section", cas
même testé plus haut au § pipeline) laisse `idsection = NULL` sur ces
lignes : la première ligne rencontrée par la boucle avec un identifiant NULL
fait lever `AttributeError: 'NoneType' object has no attribute 'endswith'`
(ou, selon l'ordre d'itération après une suppression `_POT` déjà effectuée
dans le même appel, un `IndexError` — la boucle raisonne sur des index figés
dès le début, `inpn = len(supp_ids_input[0])`, non recalculés après un
`del`) — AUCUNE exception n'est avalée dans ce bloc précis : l'appel plante
réellement, et se propage jusqu'à l'appelant HTTP (pas de `try/except` à ce
niveau non plus dans `getIdsWhere`, malgré les apparences des `if True:`
voisins). Reproduit et vérifié explicitement ci-dessous
(`test_getidswhere_pot_et_landmine_identifiant_null`), dans un groupe dédié
pour ne pas contaminer le scénario "pipeline" ci-dessus.

Exécution (plus tard, contre un environnement réel) :
`python test_bat_import_integration.py` depuis ce dossier.
"""
import os
import sys
import io
import json

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from openpyxl import Workbook  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

from pyabcd.api.v1.endpoints.groups.group_add import add_or_replace_group  # noqa: E402
from pyabcd.api.v1.endpoints.groups.group_remove import remove_group  # noqa: E402
from pyabcd.api.v1.endpoints.buildings.bat_prepare_import import bat_prepare_import  # noqa: E402
from pyabcd.api.v1.endpoints.buildings.bat_process_all import bat_process_all  # noqa: E402
from pyabcd.api.v1.endpoints.buildings.bat_cleanup_import import bat_cleanup_import  # noqa: E402
from pyabcd.api.v1.batiments.batiments import Bats  # noqa: E402
from pyabcd.api.v1.Database.BDD import database  # noqa: E402
from pyabcd.api.v1.Database import BDD_schema_cache as schema_cache  # noqa: E402
from pyabcd.api.v1.Utils.identifiants import user_import_base_name  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


# cf. endpoints/groups/test_group_add_integration.py pour la justification
# complète de cette technique (extraction du corps de vue via `.cls()`,
# court-circuitant le dispatch DRF/l'authentification JWT réelle).
TEST_EMAIL = "integration.test@cerema.fr"

GROUP_NAME_PIPELINE = "IntegrationTestBatImport"
GROUP_NAME_POT = "IntegrationTestPotBuildings"


class _FakeUser:
    def __init__(self, email):
        self._email = email

    def get(self, key, default=None):
        if key == "email":
            return self._email
        return default


class _FakeRequest:
    """Objet requête minimal couvrant tout ce que lisent réellement
    `add_or_replace_group`, `remove_group`, `bat_prepare_import`,
    `bat_process_all`, `bat_cleanup_import` (vérifié ligne à ligne avant
    d'écrire ce fichier) : `.user`, `.data` (JSON — `bat_process_all`/
    `bat_cleanup_import`/`group_add`), `.POST`/`.FILES` (multipart —
    `bat_prepare_import` seul), `.method` (comparé à 'OPTIONS', jamais notre
    cas)."""
    def __init__(self, email, data=None, post=None, files=None, method="POST"):
        self.user = _FakeUser(email)
        self.data = data or {}
        self.POST = post or {}
        self.FILES = files or {}
        self.method = method


def _extract_view_callable(view_func, http_method):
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
    handler, impasse = _extract_view_callable(view_func, http_method)
    if impasse:
        return None, impasse
    return handler(fake_request), None


def _json(response):
    return json.loads(response.content.decode("utf-8"))


def _drop_group_tables(tablename):
    for suffix in ("inputs", "indicators"):
        tbl = database(f"{tablename}{suffix}")
        tbl.execute(f"DROP TABLE IF EXISTS {tbl.table_scheme}.{tbl.table_name}")
        schema_cache.invalidate(tbl.table_scheme, tbl.table_name)


def _purge_group_if_exists(group_name):
    """cf. justification identique dans test_group_add_integration.py."""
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


def _create_test_group(group_name, email):
    """Crée un groupe de test via le VRAI `add_or_replace_group` (pas de
    réimplémentation de group_add.py:83-142). Retourne (group_id, tablename)
    ou (None, None) si l'appel échoue — la fonction appelante ajoute alors la
    cause à `failures` avant de retourner elle-même."""
    fake_request = _FakeRequest(email, data={
        "group_name": group_name,
        "emails": email,
        "calculation": "",
    })
    response, impasse = _call_view(add_or_replace_group, 'post', fake_request)
    if impasse:
        failures.append(f"_create_test_group({group_name!r}) : {impasse}")
        return None, None
    if response.status_code != 200:
        failures.append(
            f"_create_test_group({group_name!r}) : add_or_replace_group a renvoyé "
            f"{response.status_code} au lieu de 200 ({_json(response)})"
        )
        return None, None
    rows = database("usergroup").get_rows_from_attr("name", group_name)
    if len(rows) != 1:
        failures.append(
            f"_create_test_group({group_name!r}) : {len(rows)} ligne(s) usergroup "
            "trouvée(s) après création (attendu 1)"
        )
        return None, None
    return rows[0]["id"], rows[0]["tablename"]


def _cleanup_test_group(group_name, email, tablename):
    """Nettoyage complet et rejouable : chemin officiel (remove_group) PUIS
    DROP TABLE explicite (remove_group ne le fait pas, cf. découverte
    documentée dans test_group_add_integration.py)."""
    if tablename:
        fake_remove_request = _FakeRequest(email, data={"group_name": group_name})
        _call_view(remove_group, 'delete', fake_remove_request)
        _drop_group_tables(tablename)


def _build_xlsx_bytes(headers, rows):
    """Construit un classeur xlsx synthétique EN MÉMOIRE (openpyxl, déjà une
    dépendance du pipeline testé — `bat_prepare_import.py` l'utilise lui-même
    pour LIRE). Ne dépend d'aucune fixture externe ni d'aucun nom de colonne
    du catalogue réel `inputs` : les en-têtes choisies ici (Id Batiment,
    Id Site, Surface, Consommation) sont simplifiées par `bat_prepare_import`
    lui-même (`simplify()`, bat_prepare_import.py:199) et devenues colonnes de
    `{tablename}inputs` par `add_row`/`add_column` (BDD_set.py) quelle que
    soit la structure préexistante de cette table — voir `Bats.add_line` dans
    batiments.py : aucune contrainte de colonnes préalables."""
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_upload(filename, content_bytes):
    return SimpleUploadedFile(
        filename, content_bytes,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# ===========================================================================
# Scénario 1 : pipeline complet bat_prepare_import -> bat_process_all ->
# bat_cleanup_import, puis réimport du même fichier (valeurs modifiées) pour
# vérifier la règle de matching réellement appliquée (add_lines_batch, qui
# délègue à _resolve_add_line_conditions/_row_matches_conditions, déjà
# testées en isolation dans ../../test_batiments_pure.py — ici en conditions
# réelles, écriture DB comprise).
#
# 3 bâtiments, valeurs rondes et vérifiables à la main :
#   BAT1/SITE1 : surface=100, consommation=1000
#   BAT2/SITE1 : surface=200, consommation=2000  (200 -> 250 au réimport)
#   BAT3/SITE2 : surface=300, consommation=3000
# Pas de "Id Section" dans ce fichier (cas réel courant, cf. découverte n°2
# ci-dessus) : le matching se fait donc uniquement sur (idbatiment, idsite).
# ===========================================================================

_HEADERS = ["Id Batiment", "Id Site", "Surface", "Consommation"]
_EXPECTED_SIMPLIFIED_COLUMNS = ["idbatiment", "idsite", "surface", "consommation"]

_ROWS_INITIAL = [
    ["BAT1", "SITE1", 100, 1000],
    ["BAT2", "SITE1", 200, 2000],
    ["BAT3", "SITE2", 300, 3000],
]
_ROWS_REIMPORT = [
    ["BAT1", "SITE1", 100, 1000],
    ["BAT2", "SITE1", 250, 2000],  # seule valeur changée : surface 200 -> 250
    ["BAT3", "SITE2", 300, 3000],
]
_EXPECTED_VALUES_INITIAL = {
    "BAT1": {"surface": 100, "consommation": 1000},
    "BAT2": {"surface": 200, "consommation": 2000},
    "BAT3": {"surface": 300, "consommation": 3000},
}
_EXPECTED_VALUES_REIMPORT = {
    "BAT1": {"surface": 100, "consommation": 1000},
    "BAT2": {"surface": 250, "consommation": 2000},
    "BAT3": {"surface": 300, "consommation": 3000},
}


def _run_import(group_id, tablename, session_label, rows):
    """Exécute prepare -> process_all pour un jeu de lignes donné. Retourne
    (session_id, body_process_all) en cas de succès, ou None si une impasse
    d'extraction de vue ou l'absence de session_id a déjà été enregistrée
    dans `failures` — jamais une valeur unique non-None, pour que l'appelant
    puisse toujours faire `if not result or result[0] is None: ...` sans
    risquer d'essayer de dépaqueter une simple chaîne."""
    xlsx_bytes = _build_xlsx_bytes(_HEADERS, rows)
    upload = _make_upload(f"test_import_{session_label}.xlsx", xlsx_bytes)

    fake_request_prepare = _FakeRequest(
        TEST_EMAIL, method="POST",
        post={"group_id": str(group_id), "nhead": "1"},
        files={"file": upload},
    )
    response, impasse = _call_view(bat_prepare_import, 'post', fake_request_prepare)
    if impasse:
        failures.append(f"_run_import({session_label}) bat_prepare_import : {impasse}")
        return None
    check(f"bat_prepare_import ({session_label}) : status 200", 200, response.status_code)
    body = _json(response)
    check(f"bat_prepare_import ({session_label}) : ok=True", True, body.get("ok"))
    check(f"bat_prepare_import ({session_label}) : total_rows=3", 3, body.get("total_rows"))
    check(f"bat_prepare_import ({session_label}) : columns_found (simplifiées, ordre conservé)",
          _EXPECTED_SIMPLIFIED_COLUMNS, body.get("columns_found"))
    session_id = body.get("session_id")
    check(f"bat_prepare_import ({session_label}) : session_id non vide", True, bool(session_id))
    if not session_id:
        return None

    fake_request_process = _FakeRequest(TEST_EMAIL, data={
        "session_id": session_id, "group_id": group_id, "process_all": True,
    })
    response2, impasse2 = _call_view(bat_process_all, 'post', fake_request_process)
    if impasse2:
        failures.append(f"_run_import({session_label}) bat_process_all : {impasse2}")
        # Retourne None (et non session_id seul) pour rester cohérent avec le
        # contrat de retour attendu par l'appelant : soit None, soit un
        # 2-tuple (session_id, body2) — jamais une valeur unique non-None qui
        # ferait échouer le dépaquetage `session_id_1, body_initial = result`.
        return None
    check(f"bat_process_all ({session_label}) : status 200", 200, response2.status_code)
    body2 = _json(response2)
    check(f"bat_process_all ({session_label}) : ok=True", True, body2.get("ok"))
    check(f"bat_process_all ({session_label}) : total_rows=3", 3, body2.get("total_rows"))
    check(f"bat_process_all ({session_label}) : success_count=3", 3, body2.get("success_count"))
    check(f"bat_process_all ({session_label}) : error_count=0", 0, body2.get("error_count"))
    check(f"bat_process_all ({session_label}) : buildings_to_recalculate a 3 entrées",
          3, len(body2.get("buildings_to_recalculate", [])))
    return session_id, body2


def _cleanup_import_session(group_id, session_id, session_label, expected_records_deleted):
    fake_request_cleanup = _FakeRequest(TEST_EMAIL, data={
        "session_id": session_id, "group_id": group_id,
    })
    response, impasse = _call_view(bat_cleanup_import, 'post', fake_request_cleanup)
    if impasse:
        failures.append(f"_cleanup_import_session({session_label}) : {impasse}")
        return
    check(f"bat_cleanup_import ({session_label}) : status 200", 200, response.status_code)
    body = _json(response)
    check(f"bat_cleanup_import ({session_label}) : ok=True", True, body.get("ok"))
    check(f"bat_cleanup_import ({session_label}) : records_deleted",
          expected_records_deleted, body.get("records_deleted"))

    temp_table_name = f"temp_bat_import_{session_id.replace('-', '_')}"
    check(f"bat_cleanup_import ({session_label}) : table temporaire supprimée",
          False, database(temp_table_name).exist())
    registry_rows = database(user_import_base_name).get_rows_where([
        ["basename", "=", temp_table_name],
        ["owner_email", "=", TEST_EMAIL],
        ["type", "=", "bat_import"],
    ])
    check(f"bat_cleanup_import ({session_label}) : entrée du registre d'imports supprimée",
          [], registry_rows)


def test_pipeline_import_creation_puis_reimport():
    print("--- pipeline import bâtiments : prepare -> process_all -> cleanup, puis réimport ---")
    _purge_group_if_exists(GROUP_NAME_PIPELINE)
    group_id, tablename = _create_test_group(GROUP_NAME_PIPELINE, TEST_EMAIL)
    if tablename is None:
        return

    # --- Import initial : 3 créations ---
    result = _run_import(group_id, tablename, "initial", _ROWS_INITIAL)
    if not result or result[0] is None:
        _cleanup_test_group(GROUP_NAME_PIPELINE, TEST_EMAIL, tablename)
        return
    session_id_1, body_initial = result
    check("import initial : operations.created=3", 3, body_initial.get("operations", {}).get("created"))
    check("import initial : operations.updated=0", 0, body_initial.get("operations", {}).get("updated"))

    rows_in_db = database(f"{tablename}inputs").get_rows_where([])
    check(f"import initial : 3 lignes dans {tablename}inputs (groupe fraîchement créé)", 3, len(rows_in_db))
    by_idbatiment = {r.get("idbatiment"): r for r in rows_in_db}
    for bat_id, expected in _EXPECTED_VALUES_INITIAL.items():
        row = by_idbatiment.get(bat_id)
        check(f"import initial : {bat_id} présent dans {tablename}inputs", True, row is not None)
        if row is not None:
            check(f"import initial : {bat_id}.surface", expected["surface"], row.get("surface"))
            check(f"import initial : {bat_id}.consommation", expected["consommation"], row.get("consommation"))

    _cleanup_import_session(group_id, session_id_1, "initial", 3)

    # --- Réimport du même fichier avec une valeur modifiée (BAT2 : 200 -> 250) :
    # règle de matching réellement appliquée par add_lines_batch (déléguée à
    # _resolve_add_line_conditions/_row_matches_conditions, batiments.py:947-1021) :
    # les 3 lignes matchent chacune EXACTEMENT une ligne existante par
    # (idbatiment, idsite) -> 3 UPDATE, 0 INSERT, pas de doublon. ---
    result2 = _run_import(group_id, tablename, "reimport", _ROWS_REIMPORT)
    if not result2 or result2[0] is None:
        _cleanup_test_group(GROUP_NAME_PIPELINE, TEST_EMAIL, tablename)
        return
    session_id_2, body_reimport = result2
    check("réimport : operations.created=0 (aucun doublon créé)",
          0, body_reimport.get("operations", {}).get("created"))
    check("réimport : operations.updated=3 (les 3 lignes déjà existantes sont mises à jour)",
          3, body_reimport.get("operations", {}).get("updated"))

    rows_in_db_2 = database(f"{tablename}inputs").get_rows_where([])
    check(f"réimport : toujours 3 lignes dans {tablename}inputs (pas de doublon)", 3, len(rows_in_db_2))
    by_idbatiment_2 = {r.get("idbatiment"): r for r in rows_in_db_2}
    for bat_id, expected in _EXPECTED_VALUES_REIMPORT.items():
        row = by_idbatiment_2.get(bat_id)
        check(f"réimport : {bat_id} présent dans {tablename}inputs", True, row is not None)
        if row is not None:
            check(f"réimport : {bat_id}.surface (250 pour BAT2, inchangé sinon)",
                  expected["surface"], row.get("surface"))
            check(f"réimport : {bat_id}.consommation", expected["consommation"], row.get("consommation"))
    # Les ids SQL n'ont pas dû changer entre les deux imports (UPDATE, pas
    # DELETE+INSERT) : même jeu d'ids avant/après réimport.
    check("réimport : mêmes ids SQL qu'après l'import initial (UPDATE en place, pas de ré-création)",
          sorted(r["id"] for r in rows_in_db), sorted(r["id"] for r in rows_in_db_2))

    _cleanup_import_session(group_id, session_id_2, "reimport", 3)

    _cleanup_test_group(GROUP_NAME_PIPELINE, TEST_EMAIL, tablename)
    check(f"{tablename}inputs supprimée après nettoyage final", False, database(f"{tablename}inputs").exist())


# ===========================================================================
# Scénario 2 : Bats.add_line + getIdsWhere en conditions réelles, avec un
# bâtiment "potentiel" (_POT) — point 5 du prompt. Groupe dédié (PAS le
# groupe du scénario pipeline) pour que toutes les lignes portent
# systématiquement leurs 3 identifiants tant que le "landmine" (découverte
# n°2) n'est pas délibérément introduit en toute fin de scénario.
# ===========================================================================

def test_getidswhere_pot_et_landmine_identifiant_null():
    print("--- Bats.add_line + getIdsWhere : exclusion d'un bâtiment _POT dont le jumeau réel existe ---")
    _purge_group_if_exists(GROUP_NAME_POT)
    group_id, tablename = _create_test_group(GROUP_NAME_POT, TEST_EMAIL)
    if tablename is None:
        return

    bats = Bats(tablename)

    # Clés déjà simplifiées : add_line() ne les simplifie pas lui-même avant
    # écriture (cf. découverte n°1 en tête de fichier).
    real = bats.add_line(
        {"idsection": "SEC1", "idbatiment": "BAT1", "idsite": "SITE1", "surface": 50},
        auto_calculate=False,
    )
    check("add_line (réel) : status success", "success", real.get("status"))
    check("add_line (réel) : operation commence par 'created'", True, str(real.get("operation", "")).startswith("created"))
    real_ids = real.get("building_id") or []
    check("add_line (réel) : exactement 1 id créé", 1, len(real_ids))
    if not real_ids:
        _cleanup_test_group(GROUP_NAME_POT, TEST_EMAIL, tablename)
        return
    real_id = real_ids[0]

    pot = bats.add_line(
        {"idsection": "SEC1_POT", "idbatiment": "BAT1_POT", "idsite": "SITE1_POT", "surface": 50},
        auto_calculate=False,
    )
    check("add_line (potentiel, jumeau du réel) : status success", "success", pot.get("status"))
    pot_ids = pot.get("building_id") or []
    check("add_line (potentiel) : exactement 1 id créé", 1, len(pot_ids))
    if not pot_ids:
        _cleanup_test_group(GROUP_NAME_POT, TEST_EMAIL, tablename)
        return
    pot_id = pot_ids[0]

    # --- getIdsWhere([]) : le _POT dont le jumeau réel existe est exclu
    # (batiments.py:1432-1447) ---
    ids = bats.getIdsWhere([])
    check("getIdsWhere([]) : le bâtiment réel (jumeau présent) est inclus", True, real_id in ids)
    check("getIdsWhere([]) : le bâtiment _POT (jumeau réel présent) est EXCLU", False, pot_id in ids)
    check("getIdsWhere([]) : exactement 1 id renvoyé (réel seulement, à ce stade)", 1, len(ids))

    # --- Un _POT SANS jumeau réel reste inclus (limite documentée en Phase 9 :
    # l'exclusion ne joue que si le jumeau réel figure dans le MÊME résultat) ---
    pot_only = bats.add_line(
        {"idsection": "SEC2_POT", "idbatiment": "BAT2_POT", "idsite": "SITE2_POT", "surface": 75},
        auto_calculate=False,
    )
    pot_only_ids = pot_only.get("building_id") or []
    check("add_line (potentiel sans jumeau) : exactement 1 id créé", 1, len(pot_only_ids))
    if pot_only_ids:
        pot_only_id = pot_only_ids[0]
        ids2 = bats.getIdsWhere([])
        check("getIdsWhere([]) : le _POT SANS jumeau réel reste inclus", True, pot_only_id in ids2)
        check("getIdsWhere([]) : le réel toujours inclus", True, real_id in ids2)
        check("getIdsWhere([]) : le _POT AVEC jumeau reste exclu", False, pot_id in ids2)

    # --- Ancienne landmine (découverte n°2, corrigée) : une ligne existante
    # sans "Id Section" (idsection NULL) faisait planter getIdsWhere([]).
    # Elle doit désormais être tolérée : l'appel aboutit et la ligne
    # incomplète est renvoyée comme n'importe quel bâtiment non potentiel. ---
    partial = bats.add_line(
        {"idbatiment": "BAT3", "idsite": "SITE3", "surface": 10},  # pas de "idsection"
        auto_calculate=False,
    )
    check("add_line (identifiants partiels, sans Id Section) : status success", "success", partial.get("status"))
    partial_ids = partial.get("building_id") or []

    crashed = False
    crash_repr = None
    ids3 = []
    try:
        ids3 = bats.getIdsWhere([])
    except Exception as exc:  # noqa: BLE001 — capture large et volontaire, cf. découverte n°2
        crashed = True
        crash_repr = repr(exc)
    check(
        "getIdsWhere([]) ne plante plus quand une ligne existante a un identifiant NULL "
        "(régression de l'export des clés d'accès en recette, cf. découverte n°2 en tête de fichier)",
        False, crashed,
    )
    if crashed:
        print(f"    (exception obtenue : {crash_repr})")
    else:
        check("getIdsWhere([]) : la ligne à identifiant NULL est incluse", True,
              bool(partial_ids) and partial_ids[0] in ids3)
        check("getIdsWhere([]) : le réel toujours inclus après la ligne incomplète", True, real_id in ids3)
        check("getIdsWhere([]) : le _POT AVEC jumeau reste exclu après la ligne incomplète", False, pot_id in ids3)

    _cleanup_test_group(GROUP_NAME_POT, TEST_EMAIL, tablename)
    check(f"{tablename}inputs supprimée après nettoyage final", False, database(f"{tablename}inputs").exist())


if __name__ == "__main__":
    test_pipeline_import_creation_puis_reimport()
    test_getidswhere_pot_et_landmine_identifiant_null()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
