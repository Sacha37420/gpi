#!/usr/bin/env python3
"""
Tests de `backend/pyabcd/api/v1/Utils/` — module transverse utilisé par la
quasi-totalité du backend (colonnes/identifiants normalisés, validation des
consommations, composition des noms de table par groupe), et jusqu'ici sans
aucun test.

Suit la convention du dépôt pour ce type de vérification (script autonome,
assertions accumulées dans `failures`, `sys.exit(1)` si non vide) — cf.
`Excel/test_formula_tree_builder.py`,
`endpoints/real_performances/test_rp_analysis_run.py`,
`endpoints/real_performances/test_rp_degree_hours.py`.

Aucun bootstrap Django : aucun des modules testés n'importe de décorateur DRF
au niveau module. `references.py` importe bien `Database.BDD.database`, qui
importe elle-même `django.db.transaction`/`connection` au niveau module — mais
`Excel/formula_tree_builder.py` fait exactement le même import et son test
(`test_formula_tree_builder.py`) n'a pas besoin de bootstrap : l'import seul de
`django.db` ne déclenche aucun accès aux settings, seule une vraie requête le
ferait. `validation.py::create_error_response` est le seul point du dossier
qui importe réellement Django (`JsonResponse`, `rest_framework.status`) — mais
en import *local*, à l'intérieur de la fonction, et seulement quand elle est
appelée. C'est un pur passe-plat (construit un dict puis un JsonResponse) sans
logique propre à vérifier : non testé ici plutôt que d'ajouter un bootstrap
Django pour un cas à faible valeur.

Isolation sans DB réelle : `get_table_name` (references.py) et
`SecureDatabaseFactory.create_secure_database` (secure_database.py) ne lisent
que la table de métadonnées `usergroup` via `database(...).get_rows_where`.
`database("usergroup")` lui-même ne touche pas la DB (son `__init__` ne fait
que poser des attributs, cf. `Database/BDD.py:23-28`) : seule
`get_rows_where` interroge réellement Postgres. On la simule donc avec un
objet en mémoire, comme `test_formula_tree_builder.py:52-62` le fait pour
`_load_tables`/`resolve_data_name`.

Modules du dossier délibérément NON couverts, faute de logique pure à isoler
sans une vraie connexion Postgres (skip explicite plutôt que mock à moitié) :
- `access_key_decorator.py::get_bat_id_from_key` : interroge `usergroup` puis
  `{groupe}inputs` réellement (deux `database(...).get_rows_*` en cascade) ;
  `accept_access_key` est un décorateur DRF qui a besoin d'une vraie requête.
- `basic_extraction.py` (`Groups`, `SubGroup`) : toutes les méthodes publiques
  enchaînent plusieurs requêtes réelles (`get_id_where`, `get_rows_from_attr`,
  colonnes de table via `get().get_columns()`) ; aucune fonction pure isolable
  sans reconstruire la moitié de `BDDGet`.
- `calculation_errors_store.py::write_kind_errors`/`read_kind_errors` :
  écriture/lecture réelles (`upsert_multiple_rows`, `transaction.atomic()`
  imbriqué) — voir plus bas pour les 4 fonctions pures du même fichier qui,
  elles, sont couvertes.
- `secure_database.py::SecureDatabase.get_rows_where_secure` /
  `insert_row_secure` / `update_row_secure` / `delete_row_secure` : appellent
  `super().<methode>` qui exécute une vraie requête SQL. Seules les méthodes
  de validation (`_validate_identifier`, `_validate_where_conditions`,
  `_validate_row_data`) et la construction de l'objet (qui ne fait que
  valider une chaîne, cf. plus haut) sont pures et testées ci-dessous.
- `temp_file_store.py` : les trois fonctions (`save`/`read`/`delete`) ne sont
  que des `INSERT`/`SELECT`/`DELETE` réels sur la table `temp_files` ; rien de
  pur à en extraire.
- `identifiants.py` ne contient AUCUNE fonction (uniquement des listes/dicts
  de données) : testé comme des invariants structurels (ordre, cohérence des
  clés) plutôt que comme des "fonctions de génération/validation", qui n'y
  existent pas.

Découverte en cours de lecture (documentée, pas corrigée — consigne : ne
modifier aucun fichier de production) : `secure_database.py:189-190` importe
`from ...Utils.references import get_table_name` (trois points). Le fichier
est directement dans le paquet `Utils` (comme `basic_extraction.py`, qui
importe correctement son voisin `Text.py` avec DEUX points :
`from ..Utils.Text import simplify`, cf. `basic_extraction.py:4`). Trois
points depuis `Utils` remontent à `pyabcd.api` (pas `pyabcd.api.v1`), et
`pyabcd.api.Utils` n'existe pas (seul `pyabcd.api.v1.Utils` existe — vérifié :
aucun dossier `backend/pyabcd/api/Utils/`). Résultat : CHAQUE appel à
`SecureDatabaseFactory.create_secure_database` (et donc `get_secure_database`)
lève `ModuleNotFoundError` avant même de valider `group_id`/`table_type` — la
classe est inutilisée en pratique (confirmé : aucun appelant dans le
backend). Testé ci-dessous comme comportement réel, pas contourné.

Exécution : `python test_utils.py` depuis ce dossier.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))

from pyabcd.api.v1.Utils.Text import simplify  # noqa: E402
from pyabcd.api.v1.Utils.validation import ConsumptionValidator, OSFIValidator  # noqa: E402
from pyabcd.api.v1.Utils import identifiants as ids  # noqa: E402
from pyabcd.api.v1.Utils import references as refs  # noqa: E402
from pyabcd.api.v1.Utils import secure_database as secdb  # noqa: E402
from pyabcd.api.v1.Utils.calculation_errors_store import (  # noqa: E402
    errors_table_name, kind_column, element_entry, building_entry,
)

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def _expect_exception(desc, fn, exc_type, message_substring=None):
    """Vérifie que `fn()` lève une exception de type `exc_type` (ou sous-classe).

    Si `message_substring` est fourni, vérifie aussi qu'il apparaît dans le
    message de l'exception — ce qui garantit qu'on a testé la BONNE branche
    d'erreur, pas juste "une" exception.
    """
    try:
        fn()
    except exc_type as e:
        if message_substring is not None and message_substring not in str(e):
            check(desc, f"message contenant {message_substring!r}", str(e))
        else:
            check(desc, True, True)
    except Exception as e:
        check(desc, exc_type.__name__, f"{type(e).__name__}: {e}")
    else:
        check(desc, exc_type.__name__, "aucune exception levée")


def _expect_no_exception(desc, fn):
    try:
        fn()
        check(desc, True, True)
    except Exception as e:
        check(desc, "aucune exception", f"{type(e).__name__}: {e}")


# ===========================================================================
# Text.simplify — normalisation de colonnes/identifiants utilisée PARTOUT
# (bâtiments, values, real_performances, maps, mistral, sql_compiler...).
# Logique de la fonction (Text.py:1-32) : parcourt chaque caractère, minuscules
# gardées telles quelles, majuscules abaissées (sauf maj=True), chiffres
# traduits en toutes lettres françaises (sauf num=True), tout le reste
# (accents, ponctuation, espaces) silencieusement ABANDONNÉ sauf s'il figure
# dans `other`. Résultat tronqué à 50 caractères.
# ===========================================================================

def test_simplify_chaine_vide():
    print("--- simplify: chaîne vide ---")
    check("chaîne vide -> chaîne vide", "", simplify(""))


def test_simplify_deja_normalisee_inchangee():
    print("--- simplify: chaîne déjà normalisée (idempotence) ---")
    check("'idsite' déjà normalisé reste inchangé", "idsite", simplify("idsite"))


def test_simplify_espaces_et_casse_colonne_reelle():
    """Cas réel : en-têtes de colonnes Excel/OSFI type 'ID Batiment' (cf.
    Utils/identifiants.py, access_key_decorator.py, bat_access_create_api_key.py)."""
    print("--- simplify: espaces + casse (en-tête de colonne réel 'ID Batiment') ---")
    # I->i, d->d, ' '->abandonné, B->b, a,t,i,m,e,n,t inchangés -> "id"+"batiment"
    check("'ID Batiment' -> 'idbatiment'", "idbatiment", simplify("ID Batiment"))


def test_simplify_collision_underscore_vs_espace():
    """Cas réel central : `access_key_decorator.py` compare simplify("id_site")
    à des clés venant de colonnes nommées 'Id Site' ailleurs — la fonction
    doit rendre les deux formes identiques (l'underscore, comme l'espace,
    n'appartient à aucun des groupes gérés et est abandonné)."""
    print("--- simplify: 'id_site' et 'Id Site' convergent vers la même clé ---")
    check("'id_site' -> 'idsite'", "idsite", simplify("id_site"))
    check("'Id Site' -> 'idsite' (même résultat que 'id_site')", "idsite", simplify("Id Site"))


def test_simplify_accent_abandonne():
    """'â' n'appartient ni aux minuscules ni aux majuscules ASCII (Min/Maj ne
    couvrent que a-z/A-Z) ni à Num ni à `other` (vide par défaut) : il est
    donc abandonné, PAS translittéré en 'a'. Comportement à connaître : un nom
    de bâtiment accentué perd ses accents sans substitution."""
    print("--- simplify: caractère accentué abandonné (pas translittéré) ---")
    # B->b, â->abandonné, t,i,m,e,n,t inchangés -> "b"+"timent"
    check("'Bâtiment' -> 'btiment' (â disparaît, pas 'a')", "btiment", simplify("Bâtiment"))


def test_simplify_libelle_osfi_reel():
    """Chaîne réellement présente dans consumption_name_correspondance_osfi
    (Utils/identifiants.py) — le format de libellé qui arrive tel quel depuis
    un classeur OSFI importé. Calcul détaillé caractère par caractère :
    C->c, o,n,s,o,m,m,a,t,i,o,n (inchangés) = "consommation"
    ' '->abandonné, d,e = "de"
    ' '->abandonné, f,i,o,u,l = "fioul"
    ' '->abandonné, '('->abandonné, k inchangé, W->w (Maj.index('W')=22,
      Min[22]='w'), h inchangé = "kwh"
    ' '->abandonné, P->p (index 15), C->c (index 2), I->i (index 8) = "pci"
    ')'->abandonné
    Concaténation : consommation+de+fioul+kwh+pci = "consommationdefioulkwhpci"
    """
    print("--- simplify: libellé OSFI réel 'Consommation de fioul (kWh PCI)' ---")
    real_label = ids.consumption_name_correspondance_osfi["fioul"][0]
    check("le libellé source n'a pas changé dans identifiants.py",
          "Consommation de fioul (kWh PCI)", real_label)
    check("simplify(libellé OSFI fioul)", "consommationdefioulkwhpci", simplify(real_label))


def test_simplify_chiffre_defaut_traduit_en_lettres():
    """Par défaut (num=False) un chiffre est écrit en toutes lettres
    françaises (Text.py: dict Num) plutôt que conservé — comportement par
    défaut, bien que `num=True` ne soit utilisé nulle part dans le backend
    (grep : aucun appel `simplify(..., num=True)`)."""
    print("--- simplify: chiffre par défaut -> mot français ---")
    # S->s,i,t,e inchangés, ' '->abandonné, '1'->Num['1']="un"
    check("'Site 1' (num par défaut) -> 'siteun'", "siteun", simplify("Site 1"))


def test_simplify_num_true_conserve_le_chiffre():
    print("--- simplify: num=True conserve le chiffre tel quel ---")
    check("'Site 1' avec num=True -> 'site1'", "site1", simplify("Site 1", num=True))


def test_simplify_maj_true_conserve_la_casse():
    print("--- simplify: maj=True conserve les majuscules ---")
    # S conservé (maj=True), i,t,e inchangés, ' '->abandonné, '1'->"un" (num=False)
    check("'Site 1' avec maj=True -> 'Siteun'", "Siteun", simplify("Site 1", maj=True))


def test_simplify_other_mapping_personnalise():
    """Le paramètre `other` n'est utilisé nulle part dans le backend (grep :
    aucun appel avec `other=`), mais fait partie du contrat public de la
    fonction — testé directement."""
    print("--- simplify: dictionnaire 'other' pour des caractères choisis ---")
    check("'a-b' avec other={'-': '_'} -> 'a_b'", "a_b", simplify("a-b", other={"-": "_"}))


def test_simplify_troncature_50_caracteres():
    print("--- simplify: troncature à 50 caractères (stext[:50]) ---")
    soixante_a = "a" * 60
    check("60 'a' tronqués à 50", "a" * 50, simplify(soixante_a))
    check("longueur du résultat exactement 50", 50, len(simplify(soixante_a)))


def test_simplify_ponctuation_abandonnee():
    print("--- simplify: ponctuation/symboles abandonnés ---")
    check("'Test!@#$%^&*()' -> 'test' (symboles abandonnés)", "test", simplify("Test!@#$%^&*()"))


def test_simplify_tabulation_et_saut_de_ligne_abandonnes():
    print("--- simplify: tabulation/saut de ligne abandonnés comme les espaces ---")
    check("'A\\tB\\nC' -> 'abc'", "abc", simplify("A\tB\nC"))


# ===========================================================================
# validation.ConsumptionValidator
# ===========================================================================

def test_validate_param_name_valide():
    print("--- ConsumptionValidator.validate_param_name: cas valides ---")
    result = ConsumptionValidator.validate_param_name("electricite")
    check("'electricite' valide", True, result["valid"])
    check("'electricite' normalisé identique", "electricite", result["normalized"])

    result2 = ConsumptionValidator.validate_param_name("  ELECTRICITE  ")
    check("'  ELECTRICITE  ' (espaces+majuscules) valide", True, result2["valid"])
    check("'  ELECTRICITE  ' normalisé -> 'electricite'", "electricite", result2["normalized"])


def test_validate_param_name_invalide():
    print("--- ConsumptionValidator.validate_param_name: cas invalides ---")
    r_empty = ConsumptionValidator.validate_param_name("")
    check("chaîne vide invalide", False, r_empty["valid"])
    check("chaîne vide -> PARAM_NAME_REQUIRED", "PARAM_NAME_REQUIRED", r_empty["error"])

    r_none = ConsumptionValidator.validate_param_name(None)
    check("None invalide", False, r_none["valid"])
    check("None -> PARAM_NAME_REQUIRED", "PARAM_NAME_REQUIRED", r_none["error"])

    r_int = ConsumptionValidator.validate_param_name(123)
    check("int invalide (pas une chaîne)", False, r_int["valid"])
    check("int -> PARAM_NAME_REQUIRED (isinstance échoue)", "PARAM_NAME_REQUIRED", r_int["error"])

    r_blank = ConsumptionValidator.validate_param_name("   ")
    check("espaces seuls invalide", False, r_blank["valid"])
    check("espaces seuls -> PARAM_NAME_EMPTY (simplify -> '')", "PARAM_NAME_EMPTY", r_blank["error"])

    r_unauth = ConsumptionValidator.validate_param_name("xyz123abc")
    check("param non autorisé invalide", False, r_unauth["valid"])
    check("param non autorisé -> PARAM_NAME_NOT_AUTHORIZED",
          "PARAM_NAME_NOT_AUTHORIZED", r_unauth["error"])
    check("param non autorisé renvoie la liste des autorisés",
          ConsumptionValidator.AUTHORIZED_PARAMS, r_unauth["available"])


def test_validate_value_valide():
    print("--- ConsumptionValidator.validate_value: cas valides ---")
    r1 = ConsumptionValidator.validate_value(100, "fioul")
    check("100 (int) valide pour fioul", True, r1["valid"])
    check("100 (int) -> 100.0", 100.0, r1["value"])

    r2 = ConsumptionValidator.validate_value("1500,5", "electricite")
    check("'1500,5' (virgule française) valide pour electricite", True, r2["valid"])
    check("'1500,5' -> 1500.5", 1500.5, r2["value"])

    r3 = ConsumptionValidator.validate_value(0, "fioul")
    check("0 valide (borne basse incluse)", True, r3["valid"])
    check("0 -> 0.0", 0.0, r3["value"])

    r4 = ConsumptionValidator.validate_value("42", "un_param_hors_liste_de_limites")
    check("param hors VALUE_LIMITS: pas de borne, valide", True, r4["valid"])
    check("param hors VALUE_LIMITS: converti quand même", 42.0, r4["value"])


def test_validate_value_invalide():
    print("--- ConsumptionValidator.validate_value: cas invalides ---")
    r_none = ConsumptionValidator.validate_value(None, "fioul")
    check("None invalide", False, r_none["valid"])
    check("None -> VALUE_REQUIRED", "VALUE_REQUIRED", r_none["error"])

    r_empty = ConsumptionValidator.validate_value("", "fioul")
    check("chaîne vide invalide", False, r_empty["valid"])
    check("chaîne vide -> VALUE_REQUIRED", "VALUE_REQUIRED", r_empty["error"])

    r_range = ConsumptionValidator.validate_value(1500, "dju")
    check("1500 hors borne dju (0,1000) invalide", False, r_range["valid"])
    check("1500 dju -> VALUE_OUT_OF_RANGE", "VALUE_OUT_OF_RANGE", r_range["error"])
    check("1500 dju: limites renvoyées", (0, 1000), r_range["limits"])

    r_neg = ConsumptionValidator.validate_value(-1, "fioul")
    check("-1 sous la borne basse invalide", False, r_neg["valid"])
    check("-1 fioul -> VALUE_OUT_OF_RANGE", "VALUE_OUT_OF_RANGE", r_neg["error"])

    r_bad = ConsumptionValidator.validate_value("abc", "fioul")
    check("'abc' non convertible invalide", False, r_bad["valid"])
    check("'abc' -> VALUE_INVALID_FORMAT", "VALUE_INVALID_FORMAT", r_bad["error"])


def test_validate_date_valide():
    print("--- ConsumptionValidator.validate_date: cas valides ---")
    r = ConsumptionValidator.validate_date("2024-05-15", "date_test")
    check("'2024-05-15' valide", True, r["valid"])
    check("'2024-05-15' -> datetime(2024,5,15)", datetime.datetime(2024, 5, 15), r["date"])

    r_1900 = ConsumptionValidator.validate_date("1900-01-01", "date_test")
    check("borne basse 1900 exactement valide (pas < 1900)", True, r_1900["valid"])

    current_year = datetime.datetime.now().year
    r_borne_haute = ConsumptionValidator.validate_date(f"{current_year + 10}-01-01", "date_test")
    check("borne haute année+10 exactement valide (pas > année+10)", True, r_borne_haute["valid"])


def test_validate_date_invalide():
    print("--- ConsumptionValidator.validate_date: cas invalides ---")
    r_empty = ConsumptionValidator.validate_date("", "date_debut")
    check("date vide invalide", False, r_empty["valid"])
    check("date vide -> DATE_DEBUT_REQUIRED", "DATE_DEBUT_REQUIRED", r_empty["error"])

    r_format = ConsumptionValidator.validate_date("15/05/2024", "date_debut")
    check("format JJ/MM/AAAA rejeté par le regex", False, r_format["valid"])
    check("mauvais format -> DATE_DEBUT_INVALID_FORMAT", "DATE_DEBUT_INVALID_FORMAT", r_format["error"])

    r_baddate = ConsumptionValidator.validate_date("2024-13-40", "date_debut")
    check("'2024-13-40' matche le regex mais n'est pas une date", False, r_baddate["valid"])
    check("date syntaxiquement correcte mais invalide -> DATE_DEBUT_INVALID_DATE",
          "DATE_DEBUT_INVALID_DATE", r_baddate["error"])

    r_old = ConsumptionValidator.validate_date("1899-12-31", "date_debut")
    check("1899 (< 1900) invalide", False, r_old["valid"])
    check("trop ancien -> DATE_DEBUT_TOO_OLD", "DATE_DEBUT_TOO_OLD", r_old["error"])

    current_year = datetime.datetime.now().year
    r_future = ConsumptionValidator.validate_date(f"{current_year + 11}-01-01", "date_debut")
    check("année+11 (> année+10) invalide", False, r_future["valid"])
    check("trop loin dans le futur -> DATE_DEBUT_TOO_FAR_FUTURE",
          "DATE_DEBUT_TOO_FAR_FUTURE", r_future["error"])


def test_validate_date_range():
    print("--- ConsumptionValidator.validate_date_range ---")
    debut = datetime.datetime(2020, 1, 1)

    r_valide = ConsumptionValidator.validate_date_range(debut, debut + datetime.timedelta(days=150))
    check("plage de 150 jours valide", True, r_valide["valid"])

    r_egales = ConsumptionValidator.validate_date_range(debut, debut)
    check("dates égales invalides (>= refusé)", False, r_egales["valid"])
    check("dates égales -> DATE_RANGE_INVALID", "DATE_RANGE_INVALID", r_egales["error"])

    r_inversees = ConsumptionValidator.validate_date_range(debut + datetime.timedelta(days=1), debut)
    check("date_debut > date_fin invalide", False, r_inversees["valid"])
    check("dates inversées -> DATE_RANGE_INVALID", "DATE_RANGE_INVALID", r_inversees["error"])

    # Borne exacte : delta.days == 365*5 est ACCEPTÉ (condition stricte > 365*5)
    r_borne = ConsumptionValidator.validate_date_range(debut, debut + datetime.timedelta(days=365 * 5))
    check("delta exactement 365*5 jours valide (borne incluse)", True, r_borne["valid"])

    # 365*5 + 1 jours dépasse strictement la borne -> refusé
    r_trop_grand = ConsumptionValidator.validate_date_range(debut, debut + datetime.timedelta(days=365 * 5 + 1))
    check("delta de 365*5+1 jours invalide (dépasse la borne)", False, r_trop_grand["valid"])
    check("plage trop grande -> DATE_RANGE_TOO_LARGE", "DATE_RANGE_TOO_LARGE", r_trop_grand["error"])


def test_validate_id():
    print("--- ConsumptionValidator.validate_id ---")
    r_valide = ConsumptionValidator.validate_id(5, "group_id")
    check("5 (int) valide", True, r_valide["valid"])
    check("5 (int) -> id=5", 5, r_valide["id"])

    r_str = ConsumptionValidator.validate_id("5", "group_id")
    check("'5' (str) valide", True, r_str["valid"])
    check("'5' (str) -> id=5", 5, r_str["id"])

    # Piège réel : `if not id_value` traite 0 comme "absent", PAS comme
    # "positif requis" — 0 tombe donc dans REQUIRED, jamais dans
    # MUST_BE_POSITIVE malgré son nom.
    r_zero = ConsumptionValidator.validate_id(0, "bat_id")
    check("0 invalide (falsy -> REQUIRED, pas MUST_BE_POSITIVE)", False, r_zero["valid"])
    check("0 -> BAT_ID_REQUIRED (pas BAT_ID_MUST_BE_POSITIVE)", "BAT_ID_REQUIRED", r_zero["error"])

    r_neg = ConsumptionValidator.validate_id(-5, "group_id")
    check("-5 invalide", False, r_neg["valid"])
    check("-5 -> GROUP_ID_MUST_BE_POSITIVE", "GROUP_ID_MUST_BE_POSITIVE", r_neg["error"])

    r_empty = ConsumptionValidator.validate_id("", "group_id")
    check("chaîne vide invalide", False, r_empty["valid"])
    check("chaîne vide -> GROUP_ID_REQUIRED", "GROUP_ID_REQUIRED", r_empty["error"])

    r_none = ConsumptionValidator.validate_id(None, "group_id")
    check("None invalide", False, r_none["valid"])
    check("None -> GROUP_ID_REQUIRED", "GROUP_ID_REQUIRED", r_none["error"])

    r_bad = ConsumptionValidator.validate_id("abc", "group_id")
    check("'abc' invalide", False, r_bad["valid"])
    check("'abc' -> GROUP_ID_INVALID_FORMAT", "GROUP_ID_INVALID_FORMAT", r_bad["error"])


# ===========================================================================
# validation.OSFIValidator
# ===========================================================================

class _FakeUploadedFile:
    """Simule juste ce que `validate_file` lit (`.name`, `.size`) — pas besoin
    d'un vrai UploadedFile Django pour cette logique pure."""
    def __init__(self, name, size):
        self.name = name
        self.size = size


def test_osfi_validate_file():
    print("--- OSFIValidator.validate_file ---")
    r_valide = OSFIValidator.validate_file(_FakeUploadedFile("import_donnees.xlsx", 1000))
    check("fichier .xlsx valide", True, r_valide["valid"])

    r_none = OSFIValidator.validate_file(None)
    check("fichier absent invalide", False, r_none["valid"])
    check("fichier absent -> FILE_REQUIRED", "FILE_REQUIRED", r_none["error"])

    r_ext = OSFIValidator.validate_file(_FakeUploadedFile("donnees.csv", 1000))
    check("extension .csv invalide", False, r_ext["valid"])
    check("extension .csv -> FILE_INVALID_EXTENSION", "FILE_INVALID_EXTENSION", r_ext["error"])
    check("extensions autorisées renvoyées", ['.xlsx', '.xls'], r_ext["allowed"])

    trop_gros = OSFIValidator.MAX_FILE_SIZE + 1
    r_taille = OSFIValidator.validate_file(_FakeUploadedFile("import.xlsx", trop_gros))
    check("fichier > 50 Mo invalide", False, r_taille["valid"])
    check("fichier trop gros -> FILE_TOO_LARGE", "FILE_TOO_LARGE", r_taille["error"])
    check("max_size renvoyé", OSFIValidator.MAX_FILE_SIZE, r_taille["max_size"])

    r_borne = OSFIValidator.validate_file(_FakeUploadedFile("import.xlsx", OSFIValidator.MAX_FILE_SIZE))
    check("fichier exactement à la borne (50 Mo pile) valide", True, r_borne["valid"])

    r_maj = OSFIValidator.validate_file(_FakeUploadedFile("IMPORT.XLSX", 500))
    check("extension en majuscules acceptée (comparaison .lower())", True, r_maj["valid"])


def test_osfi_validate_excel_data():
    print("--- OSFIValidator.validate_excel_data ---")
    r_empty = OSFIValidator.validate_excel_data({})
    check("dict vide invalide", False, r_empty["valid"])
    check("dict vide -> NO_DATA_FOUND", "NO_DATA_FOUND", r_empty["error"])

    r_none = OSFIValidator.validate_excel_data(None)
    check("None invalide", False, r_none["valid"])
    check("None -> NO_DATA_FOUND", "NO_DATA_FOUND", r_none["error"])

    r_notdict = OSFIValidator.validate_excel_data(["a", "b"])
    check("liste non vide (pas un dict) invalide", False, r_notdict["valid"])
    check("pas un dict -> NO_BUILDINGS_FOUND", "NO_BUILDINGS_FOUND", r_notdict["error"])

    donnees_valides = {"BAT001": {"2024-01": {"fioul": 100}}}
    r_valide = OSFIValidator.validate_excel_data(donnees_valides)
    check("structure correcte valide", True, r_valide["valid"])
    check("buildings_count == 1", 1, r_valide["buildings_count"])

    r_bat_invalide = OSFIValidator.validate_excel_data({"BAT001": "pas un dict"})
    check("données de bâtiment non-dict invalides", False, r_bat_invalide["valid"])
    check("bâtiment invalide -> INVALID_BUILDING_DATA_STRUCTURE",
          "INVALID_BUILDING_DATA_STRUCTURE", r_bat_invalide["error"])
    check("nom du bâtiment fautif renvoyé", "BAT001", r_bat_invalide["building"])

    r_mois_invalide = OSFIValidator.validate_excel_data({"BAT001": {"2024-01": "pas un dict"}})
    check("données de mois non-dict invalides", False, r_mois_invalide["valid"])
    check("mois invalide -> INVALID_MONTH_DATA_STRUCTURE",
          "INVALID_MONTH_DATA_STRUCTURE", r_mois_invalide["error"])
    check("bâtiment fautif renvoyé (mois)", "BAT001", r_mois_invalide["building"])
    check("mois fautif renvoyé", "2024-01", r_mois_invalide["month"])


# ===========================================================================
# identifiants.py — AUCUNE fonction dans ce fichier (uniquement des listes et
# dicts de données). Les "vérifications" portent donc sur des invariants
# structurels dont le reste du backend dépend silencieusement : l'ORDRE de
# L_identifiants (indexé positionnellement ailleurs, ex. basic_extraction.py,
# api_rnb_unit.py : L_identifiants[0]=Section, [1]=Batiment, [2]=Site — ordre
# confirmé par .doc/documentation_technique/historique/EXCEL_EXPORT_AUDIT_PHASE9_REPORT.md),
# et la cohérence
# des dicts de correspondance OSFI avec leurs listes de référence.
# ===========================================================================

def test_identifiants_ordre_et_contenu():
    print("--- identifiants.L_identifiants: ordre positionnel (Section, Batiment, Site) ---")
    check("3 identifiants exactement", 3, len(ids.L_identifiants))
    check("index 0 = 'Id Section'", "Id Section", ids.L_identifiants[0])
    check("index 1 = 'Id Batiment'", "Id Batiment", ids.L_identifiants[1])
    check("index 2 = 'Id Site'", "Id Site", ids.L_identifiants[2])


def test_identifiants_simplify_sans_collision():
    """Les 3 identifiants, une fois simplifiés (ce sont les noms de colonnes
    SQL réellement utilisés, cf. basic_extraction.py `simplified_lids`),
    doivent rester distincts : une collision fusionnerait deux colonnes."""
    print("--- identifiants.L_identifiants: simplify() sans collision ---")
    simplifies = [simplify(x) for x in ids.L_identifiants]
    check("simplify(L_identifiants) == ['idsection','idbatiment','idsite']",
          ["idsection", "idbatiment", "idsite"], simplifies)
    check("aucune collision après simplification", 3, len(set(simplifies)))


def test_identifiants_correspondance_osfi_coherente():
    print("--- identifiants.identifiants_correspondance_osfi: clés cohérentes avec L_identifiants ---")
    for cle in ids.identifiants_correspondance_osfi:
        check(f"clé OSFI '{cle}' est un identifiant connu", True, cle in ids.L_identifiants)
    check("'Id Section' n'a pas de correspondance OSFI (absent du dict)",
          False, "Id Section" in ids.identifiants_correspondance_osfi)


def test_consumption_name_correspondance_osfi_coherente():
    print("--- identifiants.consumption_name_correspondance_osfi: cohérence avec L_consumption_name ---")
    check("aucun doublon dans L_consumption_name",
          len(ids.L_consumption_name), len(set(ids.L_consumption_name)))
    for cle, libelles in ids.consumption_name_correspondance_osfi.items():
        check(f"clé OSFI '{cle}' figure dans L_consumption_name", True, cle in ids.L_consumption_name)
        check(f"libellés OSFI de '{cle}' non vides", True, len(libelles) > 0)


def test_identifiants_constantes_diverses():
    print("--- identifiants: constantes simples (osfi_date, user_import_base_name) ---")
    check("osfi_date == ['Date']", ["Date"], ids.osfi_date)
    check("user_import_base_name == 'currentimports'", "currentimports", ids.user_import_base_name)


# ===========================================================================
# references.get_table_name — composition du nom de table par groupe.
# `database("usergroup")` ne touche pas la DB à la construction (cf.
# Database/BDD.py:23-28) ; seule `get_rows_where` interroge réellement
# Postgres. On remplace `refs.database` par une fabrique qui renvoie un faux
# objet table en mémoire, comme `_load_tables` est monkeypatché dans
# test_formula_tree_builder.py.
# ===========================================================================

def _fake_database_factory(rows_by_key):
    class _FakeTable:
        def get_rows_where(self, conditions):
            key = tuple(tuple(c) for c in conditions)
            return rows_by_key.get(key, [])

    def _fake_database(table_name, historized=True):
        return _FakeTable()

    return _fake_database


def _with_fake_database(rows_by_key, fn):
    orig = refs.database
    refs.database = _fake_database_factory(rows_by_key)
    try:
        return fn()
    finally:
        refs.database = orig


def test_get_table_name_par_group_id():
    print("--- get_table_name: résolution par group_id (trouvé) ---")
    rows = {(("id", "=", 5),): [{"tablename": "grp5"}]}
    result = _with_fake_database(rows, lambda: refs.get_table_name(group_id=5, table_type="inputs"))
    check("group_id=5, table_type='inputs' -> 'grp5inputs'", "grp5inputs", result)


def test_get_table_name_plusieurs_table_types():
    print("--- get_table_name: plusieurs table_type (table_suffixes est une table d'identité) ---")
    rows = {(("id", "=", 7),): [{"tablename": "siteA"}]}
    for table_type in ["readings", "quality_results", "degree_hours_results", "meters", "analysis_models"]:
        result = _with_fake_database(rows, lambda tt=table_type: refs.get_table_name(group_id=7, table_type=tt))
        check(f"table_type='{table_type}' -> 'siteA{table_type}'", f"siteA{table_type}", result)


def test_get_table_name_group_id_introuvable_sans_group_name():
    print("--- get_table_name: group_id introuvable et pas de group_name -> chaîne vide ---")
    result = _with_fake_database({}, lambda: refs.get_table_name(group_id=99, table_type="inputs"))
    check("group_id introuvable, pas de group_name -> ''", "", result)


def test_get_table_name_par_group_name_quand_group_id_absent():
    print("--- get_table_name: résolution par group_name (group_id par défaut = -1) ---")
    rows = {(("name", "=", "Site A"),): [{"tablename": "grpname"}]}
    result = _with_fake_database(rows, lambda: refs.get_table_name(group_name="Site A", table_type="indicators"))
    check("group_name='Site A' -> 'grpnameindicators'", "grpnameindicators", result)


def test_get_table_name_group_name_introuvable():
    print("--- get_table_name: group_name introuvable -> chaîne vide ---")
    result = _with_fake_database({}, lambda: refs.get_table_name(group_name="Inconnu", table_type="inputs"))
    check("group_name introuvable -> ''", "", result)


def test_get_table_name_sans_aucun_argument():
    print("--- get_table_name: aucun argument (defaults group_id=-1, group_name='') -> chaîne vide ---")
    result = _with_fake_database({}, lambda: refs.get_table_name())
    check("aucun argument -> ''", "", result)


def test_get_table_name_repli_sur_group_name_si_id_introuvable():
    """Comportement réel non évident (references.py:32-41) : si group_id ET
    group_name sont fournis mais que la recherche par id échoue, la fonction
    NE renvoie PAS '' immédiatement — elle retente par group_name."""
    print("--- get_table_name: repli sur group_name si la recherche par group_id échoue ---")
    rows = {(("name", "=", "Site A"),): [{"tablename": "grpname2"}]}
    result = _with_fake_database(
        rows, lambda: refs.get_table_name(group_id=42, group_name="Site A", table_type="meters")
    )
    check("group_id=42 introuvable, repli sur group_name='Site A' -> 'grpname2meters'",
          "grpname2meters", result)


def test_get_table_name_table_type_inconnu_leve_keyerror():
    """`table_suffixes[table_type]` (references.py:36) n'est protégé par aucun
    `.get(...)` : un table_type absent du dict lève KeyError, seulement si un
    groupe a été trouvé (sinon on ne l'atteint jamais)."""
    print("--- get_table_name: table_type absent de table_suffixes -> KeyError ---")
    rows = {(("id", "=", 3),): [{"tablename": "grp3"}]}
    _expect_exception(
        "table_type inconnu avec groupe trouvé lève KeyError",
        lambda: _with_fake_database(rows, lambda: refs.get_table_name(group_id=3, table_type="type_inconnu")),
        KeyError,
    )


# ===========================================================================
# secure_database.SecureDatabase — méthodes de validation pures (aucune
# requête SQL). La construction de l'objet elle-même est pure : son __init__
# appelle _validate_identifier puis database.__init__, qui ne fait que poser
# des attributs (Database/BDD.py:23-28).
# ===========================================================================

def test_secure_database_validate_identifier():
    print("--- SecureDatabase._validate_identifier ---")
    inst = secdb.SecureDatabase("valid_table123")
    _expect_no_exception(
        "identifiant alphanumérique valide accepté",
        lambda: inst._validate_identifier("col_name1", "nom de colonne"),
    )
    _expect_exception(
        "identifiant vide refusé", lambda: inst._validate_identifier("", "nom de colonne"),
        secdb.SQLSecurityError, "vide",
    )
    _expect_exception(
        "caractère interdit ';' refusé",
        lambda: inst._validate_identifier("col;name", "nom de colonne"),
        secdb.SQLSecurityError, "interdit",
    )
    _expect_exception(
        "mot-clé dangereux 'DROP' (en sous-chaîne) refusé",
        lambda: inst._validate_identifier("dropcolumn", "nom de colonne"),
        secdb.SQLSecurityError, "dangereux",
    )
    _expect_exception(
        "format invalide (espace) refusé",
        lambda: inst._validate_identifier("col name", "nom de colonne"),
        secdb.SQLSecurityError, "Format invalide",
    )
    _expect_exception(
        "type non-chaîne refusé",
        lambda: inst._validate_identifier(123, "nom de colonne"),
        secdb.SQLSecurityError, "chaîne de caractères",
    )


def test_secure_database_validate_where_conditions():
    print("--- SecureDatabase._validate_where_conditions ---")
    inst = secdb.SecureDatabase("valid_table123")
    _expect_no_exception(
        "conditions valides acceptées",
        lambda: inst._validate_where_conditions([["colonne", "=", "val"]]),
    )
    _expect_exception(
        "argument non-liste refusé",
        lambda: inst._validate_where_conditions("pas une liste"),
        secdb.SQLSecurityError, "liste",
    )
    _expect_exception(
        "condition de mauvaise longueur refusée",
        lambda: inst._validate_where_conditions([["col", "="]]),
        secdb.SQLSecurityError, "colonne, operateur, valeur",
    )
    _expect_exception(
        "opérateur non autorisé refusé",
        lambda: inst._validate_where_conditions([["col", "DROP TABLE", "val"]]),
        secdb.SQLSecurityError, "Opérateur non autorisé",
    )
    _expect_exception(
        "valeur au contenu suspect refusée",
        lambda: inst._validate_where_conditions([["col", "=", "1; DROP TABLE users"]]),
        secdb.SQLSecurityError, "suspect",
    )


def test_secure_database_validate_row_data():
    print("--- SecureDatabase._validate_row_data ---")
    inst = secdb.SecureDatabase("valid_table123")
    _expect_no_exception(
        "données valides acceptées",
        lambda: inst._validate_row_data({"col1": "value", "col2": 42}),
    )
    _expect_exception(
        "argument non-dict refusé",
        lambda: inst._validate_row_data(["a", "b"]),
        secdb.SQLSecurityError, "dictionnaire",
    )
    _expect_exception(
        "nom de colonne invalide (espace) refusé",
        lambda: inst._validate_row_data({"bad col": "x"}),
        secdb.SQLSecurityError, "Format invalide",
    )
    _expect_exception(
        "valeur de 10001 caractères refusée (> 10000)",
        lambda: inst._validate_row_data({"col1": "x" * 10001}),
        secdb.SQLSecurityError, "trop longue",
    )
    _expect_no_exception(
        "valeur de 10000 caractères acceptée (borne exacte)",
        lambda: inst._validate_row_data({"col1": "x" * 10000}),
    )


def test_secure_database_constructeur():
    print("--- SecureDatabase.__init__: validation du nom de table à la construction ---")
    inst = secdb.SecureDatabase("valid_table123")
    check("table_name mémorisé tel quel", "valid_table123", inst.table_name)
    _expect_exception(
        "construction avec nom de table interdit refusée",
        lambda: secdb.SecureDatabase("bad;table"),
        secdb.SQLSecurityError, "interdit",
    )
    _expect_exception(
        "construction avec nom de table vide refusée",
        lambda: secdb.SecureDatabase(""),
        secdb.SQLSecurityError, "vide",
    )


def test_secure_database_factory_import_casse():
    """Bug réel découvert en lisant le fichier (cf. docstring d'en-tête) :
    `secure_database.py:189-190` importe `from ...Utils.references import
    get_table_name` avec TROIS points depuis le paquet `Utils` lui-même — la
    cible réelle est `pyabcd.api.Utils.references`, qui n'existe pas (seul
    `pyabcd.api.v1.Utils.references` existe). Conséquence vérifiée ici :
    l'appel lève ModuleNotFoundError avant même de valider group_id/table_type,
    quels que soient les arguments — la classe est inutilisable en l'état
    (confirmé : aucun appelant de `SecureDatabaseFactory`/`get_secure_database`
    ailleurs dans le backend). Documenté tel quel, non corrigé (fichier de
    production)."""
    print("--- SecureDatabaseFactory.create_secure_database: import relatif cassé (bug réel, non corrigé) ---")
    _expect_exception(
        "l'appel lève ModuleNotFoundError/ImportError avant toute validation",
        lambda: secdb.SecureDatabaseFactory.create_secure_database(group_id=5, table_type="inputs"),
        ImportError,  # ModuleNotFoundError est une sous-classe d'ImportError
    )


# ===========================================================================
# calculation_errors_store — 4 fonctions pures (pas d'accès DB) sur les 6 du
# fichier ; write_kind_errors/read_kind_errors sont exclues (cf. docstring).
# ===========================================================================

def test_errors_table_name():
    print("--- calculation_errors_store.errors_table_name ---")
    check("'grp5' -> 'grp5errors'", "grp5errors", errors_table_name("grp5"))
    check("'' -> 'errors' (suffixe seul)", "errors", errors_table_name(""))


def test_kind_column():
    print("--- calculation_errors_store.kind_column ---")
    check("kind_column(7) -> 'kind_7'", "kind_7", kind_column(7))
    check("kind_column('7') (str numérique) -> 'kind_7' (cast int)", "kind_7", kind_column("7"))


def test_element_entry():
    print("--- calculation_errors_store.element_entry ---")
    entry = element_entry("indicator", "kind_3", "Nom Test", "sheet!A1")
    check("element_entry: target", "indicator", entry["target"])
    check("element_entry: column", "kind_3", entry["column"])
    check("element_entry: name", "Nom Test", entry["name"])
    check("element_entry: excel_simple_name", "sheet!A1", entry["excel_simple_name"])

    entry_defaults = element_entry("default", "kind_1")
    check("element_entry sans name/excel_simple_name: name=None", None, entry_defaults["name"])
    check("element_entry sans name/excel_simple_name: excel_simple_name=None",
          None, entry_defaults["excel_simple_name"])


def test_building_entry():
    print("--- calculation_errors_store.building_entry ---")
    entry = building_entry("Erreur SQL: timeout")
    check("building_entry: target='building'", "building", entry["target"])
    check("building_entry: column=None", None, entry["column"])
    check("building_entry: name=None", None, entry["name"])
    check("building_entry: excel_simple_name=None", None, entry["excel_simple_name"])
    check("building_entry: message conservé tel quel", "Erreur SQL: timeout", entry["message"])


if __name__ == "__main__":
    test_simplify_chaine_vide()
    test_simplify_deja_normalisee_inchangee()
    test_simplify_espaces_et_casse_colonne_reelle()
    test_simplify_collision_underscore_vs_espace()
    test_simplify_accent_abandonne()
    test_simplify_libelle_osfi_reel()
    test_simplify_chiffre_defaut_traduit_en_lettres()
    test_simplify_num_true_conserve_le_chiffre()
    test_simplify_maj_true_conserve_la_casse()
    test_simplify_other_mapping_personnalise()
    test_simplify_troncature_50_caracteres()
    test_simplify_ponctuation_abandonnee()
    test_simplify_tabulation_et_saut_de_ligne_abandonnes()

    test_validate_param_name_valide()
    test_validate_param_name_invalide()
    test_validate_value_valide()
    test_validate_value_invalide()
    test_validate_date_valide()
    test_validate_date_invalide()
    test_validate_date_range()
    test_validate_id()

    test_osfi_validate_file()
    test_osfi_validate_excel_data()

    test_identifiants_ordre_et_contenu()
    test_identifiants_simplify_sans_collision()
    test_identifiants_correspondance_osfi_coherente()
    test_consumption_name_correspondance_osfi_coherente()
    test_identifiants_constantes_diverses()

    test_get_table_name_par_group_id()
    test_get_table_name_plusieurs_table_types()
    test_get_table_name_group_id_introuvable_sans_group_name()
    test_get_table_name_par_group_name_quand_group_id_absent()
    test_get_table_name_group_name_introuvable()
    test_get_table_name_sans_aucun_argument()
    test_get_table_name_repli_sur_group_name_si_id_introuvable()
    test_get_table_name_table_type_inconnu_leve_keyerror()

    test_secure_database_validate_identifier()
    test_secure_database_validate_where_conditions()
    test_secure_database_validate_row_data()
    test_secure_database_constructeur()
    test_secure_database_factory_import_casse()

    test_errors_table_name()
    test_kind_column()
    test_element_entry()
    test_building_entry()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
