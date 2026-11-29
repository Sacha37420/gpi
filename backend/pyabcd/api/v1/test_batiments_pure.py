#!/usr/bin/env python3
"""
Tests des deux méthodes statiques pures de `batiments.py::Bats` :
`_resolve_add_line_conditions` et `_row_matches_conditions`. Leur docstring
et un commentaire du code source les désignent explicitement comme le
sous-ensemble testable en isolation : `_resolve_add_line_conditions` porte le
commentaire "Reproduit exactement la logique de matching de add_line(), sans
accès DB." (batiments.py:948, cité tel quel), et les deux méthodes sont
appelées depuis `add_lines_batch()` (batiments.py:988, 1021) précisément pour
que le chemin batché ne diverge jamais du chemin séquentiel `add_line()`
d'origine.

Suit la convention du dépôt (script autonome, `check` empilant dans
`failures`, `sys.exit(1)` final) — cf. `Utils/test_utils.py`,
`Excel/test_excel_calculator.py`.

Aucun bootstrap Django : les imports de tête de `batiments.py` sont
`Database.BDD.database`, `django.db.transaction`, `Excel.ExcelCalculator`,
`Utils.Text.simplify`, `Utils.identifiants.L_identifiants`. Aucun n'importe de
décorateur DRF, et l'import seul de `django.db` ne déclenche aucun accès aux
settings (même raisonnement que `test_utils.py` pour `secure_database.py`).
`ExcelCalculator.py` n'importe que `re`/`json` (vérifié), et
`Utils/Text.py`/`Utils/identifiants.py` n'ont aucun import (vérifié) : la
chaîne d'import de `batiments.py` est donc entièrement pure.

Les deux méthodes ciblées sont des `@staticmethod` : elles s'appellent
directement sur la classe (`Bats._resolve_add_line_conditions(...)`) sans
jamais instancier `Bats`, ce qui est essentiel — `Bats.__init__` appelle
`__get_names()` et `__scan_old_col()`, qui exécutent de vraies requêtes DB.

Hors périmètre, volontairement non testé ici (nécessitent une vraie
connexion Postgres, cf. `recette/prompts_a_relancer/03_..._batiments_et_groupes.md`
et la ligne "Lot B" de `recette/PLAN_TESTS.md`) : `add_line`, `add_lines_batch`
(au-delà de son usage des deux méthodes pures ci-dessus), `getIdsWhere`,
`getValueForId`, `getValuesForIds`, `getRowWhere`, `recalculate_building`,
`bulk_recalculate`, `set_value`, et la classe `calculation` en entier.

Exécution : `python test_batiments_pure.py` depuis ce dossier.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..')))

from pyabcd.api.v1.batiments.batiments import Bats  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


# ===========================================================================
# _resolve_add_line_conditions — reproduit le calcul de `conditions`/
# `conditionned` de add_line() (batiments.py:862-876), en pur mémoire.
#
# Logique (batiments.py:947-958) :
#   - si "id" est une clé de values_dict -> (True, [["id","=",valeur]])
#     immédiatement, quoi que contiennent les autres clés ;
#   - sinon, pour chaque identifiant de L_identifiants = ["Id Section",
#     "Id Batiment", "Id Site"] (dans cet ordre), on cherche une clé de
#     values_dict qui simplifie à la même chaîne ET dont la valeur n'est ni
#     "" ni None ; la dernière clé trouvée pour un identifiant donné écrase
#     les précédentes (pas de "break" dans la boucle interne).
# ===========================================================================

def test_resolve_id_present_court_circuite_tout_le_reste():
    print("--- _resolve_add_line_conditions: 'id' présent -> court-circuit ---")
    values_dict = {"id": 42, "Id Site": "S1", "Id Batiment": "B1", "Id Section": "SEC1"}
    conditionned, conditions = Bats._resolve_add_line_conditions(values_dict)
    check("'id' présent -> conditionned=True", True, conditionned)
    check("'id' présent -> conditions=[['id','=',42]] (identifiants ignorés)",
          [["id", "=", 42]], conditions)


def test_resolve_triplet_complet():
    """Cas réel d'un import de bâtiment identifié par le triplet complet
    (id_site, id_batiment, id_section) plutôt que par un id SQL connu."""
    print("--- _resolve_add_line_conditions: triplet complet (Section, Batiment, Site) ---")
    values_dict = {"Id Section": "SEC1", "Id Batiment": "B1", "Id Site": "S1", "surface": 120}
    conditionned, conditions = Bats._resolve_add_line_conditions(values_dict)
    check("triplet complet -> conditionned=True", True, conditionned)
    # Ordre = ordre d'itération de L_identifiants (Section, Batiment, Site),
    # chaque identifiant trouvant exactement une correspondance.
    check("triplet complet -> conditions dans l'ordre Section,Batiment,Site",
          [["idsection", "=", "SEC1"], ["idbatiment", "=", "B1"], ["idsite", "=", "S1"]],
          conditions)


def test_resolve_correspondance_partielle_section_absente():
    """id_section absent des colonnes importées (cas réel : classeur qui ne
    renseigne que bâtiment + site)."""
    print("--- _resolve_add_line_conditions: correspondance partielle (Id Section absent) ---")
    values_dict = {"Id Batiment": "B1", "Id Site": "S1"}
    conditionned, conditions = Bats._resolve_add_line_conditions(values_dict)
    check("Id Section absent -> conditionned quand même True (Batiment+Site suffisent)",
          True, conditionned)
    check("Id Section absent -> conditions ne porte que Batiment et Site",
          [["idbatiment", "=", "B1"], ["idsite", "=", "S1"]], conditions)


def test_resolve_aucune_correspondance():
    print("--- _resolve_add_line_conditions: aucun identifiant reconnu ---")
    values_dict = {"foo": "bar", "nom": "Bâtiment X"}
    conditionned, conditions = Bats._resolve_add_line_conditions(values_dict)
    check("aucun identifiant -> conditionned=False", False, conditionned)
    check("aucun identifiant -> conditions=[]", [], conditions)


def test_resolve_valeurs_vides_ou_none_exclues():
    """Une valeur "" ou None pour un identifiant NE compte PAS comme une
    correspondance (condition explicite `not (values_dict[idsec] in ["", None])`,
    batiments.py:955) — un identifiant présent mais vide est ignoré, pas
    traité comme une valeur de filtre valide."""
    print("--- _resolve_add_line_conditions: valeurs '' et None exclues du matching ---")
    values_dict = {"Id Site": "", "Id Batiment": "B1", "Id Section": None}
    conditionned, conditions = Bats._resolve_add_line_conditions(values_dict)
    check("seule 'Id Batiment' (non vide) compte -> conditionned=True", True, conditionned)
    check("seule 'Id Batiment' figure dans conditions ('' et None exclus)",
          [["idbatiment", "=", "B1"]], conditions)


def test_resolve_cles_collisionnant_apres_simplify_dernier_ecrase():
    """Découverte en lisant le code : la boucle interne (`for idsec in
    values_dict`) n'a pas de `break` après un match — si DEUX clés de
    values_dict simplifient au même identifiant (variante de casse/espaces
    d'un même en-tête dupliqué dans un classeur mal formé), la DERNIÈRE clé
    rencontrée dans l'ordre d'itération du dict écrase la précédente dans
    `condition[...]`, silencieusement. Documenté ici comme comportement réel,
    pas comme un bug corrigé (fichier de production non modifié)."""
    print("--- _resolve_add_line_conditions: collision de clés après simplify() -> la dernière gagne ---")
    values_dict = {"id_site": "S_lower", "ID SITE": "S_upper", "Id Batiment": "B1"}
    conditionned, conditions = Bats._resolve_add_line_conditions(values_dict)
    check("collision -> conditionned=True", True, conditionned)
    check("collision -> 'idsite' vaut la DERNIÈRE valeur rencontrée ('ID SITE' après 'id_site')",
          [["idbatiment", "=", "B1"], ["idsite", "=", "S_upper"]], conditions)


# ===========================================================================
# _row_matches_conditions — `all(row.get(key) == val for key, _op, val in
# conditions)` (batiments.py:961-962) : l'opérateur du triplet est ignoré
# (toujours traité comme une égalité), et une liste de conditions vide rend
# systématiquement True (vacuité de `all([])`).
# ===========================================================================

def test_row_matches_toutes_conditions():
    print("--- _row_matches_conditions: ligne qui correspond à toutes les conditions ---")
    row = {"id": 1, "idsection": "SEC1", "idbatiment": "B1", "idsite": "S1", "surface": 120}
    conditions = [["idsection", "=", "SEC1"], ["idbatiment", "=", "B1"], ["idsite", "=", "S1"]]
    check("triplet identique -> True", True, Bats._row_matches_conditions(row, conditions))


def test_row_matches_champ_absent_de_la_ligne():
    """Un champ absent de `row` -> `row.get(key)` vaut None, différent de la
    valeur attendue (sauf si la condition cherche justement None)."""
    print("--- _row_matches_conditions: champ absent de la ligne -> pas de correspondance ---")
    row = {"idbatiment": "B1", "idsite": "S1"}  # pas de clé "idsection"
    conditions = [["idsection", "=", "SEC1"], ["idbatiment", "=", "B1"], ["idsite", "=", "S1"]]
    check("idsection absent de row -> False", False, Bats._row_matches_conditions(row, conditions))


def test_row_matches_valeur_differente():
    print("--- _row_matches_conditions: une valeur diffère -> pas de correspondance ---")
    row = {"idsection": "SEC1", "idbatiment": "AUTRE", "idsite": "S1"}
    conditions = [["idsection", "=", "SEC1"], ["idbatiment", "=", "B1"], ["idsite", "=", "S1"]]
    check("idbatiment différent -> False", False, Bats._row_matches_conditions(row, conditions))


def test_row_matches_conditions_vides_toujours_vrai():
    """Cas limite : `conditions=[]` (ex. `_resolve_add_line_conditions` sur un
    values_dict sans aucun identifiant reconnu, cf. test ci-dessus) rend
    `all([])==True` — TOUTE ligne "correspond" à une absence de condition.
    add_line() ne peut pas atteindre ce chemin (il renvoie une erreur avant),
    mais un futur appelant direct de `_row_matches_conditions` doit le savoir."""
    print("--- _row_matches_conditions: liste de conditions vide -> vacuité (True) ---")
    check("conditions=[] -> True quel que soit le contenu de row",
          True, Bats._row_matches_conditions({"quoi que ce soit": 1}, []))


def test_row_matches_champs_supplementaires_ignores():
    print("--- _row_matches_conditions: champs de row non présents dans conditions ignorés ---")
    row = {"idsection": "SEC1", "idbatiment": "B1", "idsite": "S1", "surface": 999, "nom": "Immeuble A"}
    conditions = [["idsection", "=", "SEC1"], ["idbatiment", "=", "B1"], ["idsite", "=", "S1"]]
    check("champs 'surface'/'nom' non contraints -> toujours True",
          True, Bats._row_matches_conditions(row, conditions))


# ===========================================================================
# Scénario combiné, représentatif d'un vrai import : plusieurs lignes déjà en
# base, une seule ligne importée à faire correspondre — même enchaînement
# que `add_lines_batch()` (batiments.py:988-1021) : résoudre les conditions
# puis filtrer les lignes existantes.
# ===========================================================================

def _existing_rows():
    return [
        {"id": 1, "idsection": "SEC1", "idbatiment": "B1", "idsite": "S1"},
        {"id": 2, "idsection": "SEC2", "idbatiment": "B1", "idsite": "S1"},
        {"id": 3, "idsection": "SEC1", "idbatiment": "B2", "idsite": "S1"},
    ]


def test_scenario_triplet_complet_une_seule_ligne_candidate():
    print("--- scénario: triplet complet -> exactement une ligne candidate parmi plusieurs ---")
    values_dict = {"Id Section": "SEC1", "Id Batiment": "B1", "Id Site": "S1", "surface": 150}
    conditionned, conditions = Bats._resolve_add_line_conditions(values_dict)
    check("conditionned=True", True, conditionned)
    rows = _existing_rows()
    matches = [r for r in rows if Bats._row_matches_conditions(r, conditions)]
    check("une seule ligne correspond au triplet complet", 1, len(matches))
    check("c'est la ligne id=1", 1, matches[0]["id"] if matches else None)


def test_scenario_correspondance_partielle_plusieurs_lignes_candidates():
    """Découverte notable : sans `id_section` (correspondance partielle sur
    batiment+site uniquement), DEUX lignes existantes correspondent (id=1 et
    id=2, qui ne diffèrent que par id_section). Dans `add_line()` réel, les
    DEUX seraient mises à jour (`for row in rows: DBinp.set().update_row(...)`,
    batiments.py:889-890) : une correspondance partielle peut donc modifier
    plusieurs bâtiments d'un coup si le fichier importé n'a pas de colonne
    Section — comportement réel du chemin de production, pas un artefact du
    test."""
    print("--- scénario: correspondance partielle (sans Id Section) -> plusieurs lignes candidates ---")
    values_dict = {"Id Batiment": "B1", "Id Site": "S1", "surface": 150}
    conditionned, conditions = Bats._resolve_add_line_conditions(values_dict)
    check("conditionned=True (Batiment+Site suffisent)", True, conditionned)
    rows = _existing_rows()
    matches = [r for r in rows if Bats._row_matches_conditions(r, conditions)]
    check("deux lignes correspondent (id=1 et id=2, section ignorée)", 2, len(matches))
    check("ce sont bien id=1 et id=2", [1, 2], sorted(r["id"] for r in matches))


def test_scenario_non_correspondance():
    print("--- scénario: triplet qui ne correspond à aucune ligne existante ---")
    values_dict = {"Id Section": "SECX", "Id Batiment": "BX", "Id Site": "SX"}
    conditionned, conditions = Bats._resolve_add_line_conditions(values_dict)
    check("conditionned=True", True, conditionned)
    rows = _existing_rows()
    matches = [r for r in rows if Bats._row_matches_conditions(r, conditions)]
    check("aucune ligne ne correspond -> liste vide", [], matches)


if __name__ == "__main__":
    test_resolve_id_present_court_circuite_tout_le_reste()
    test_resolve_triplet_complet()
    test_resolve_correspondance_partielle_section_absente()
    test_resolve_aucune_correspondance()
    test_resolve_valeurs_vides_ou_none_exclues()
    test_resolve_cles_collisionnant_apres_simplify_dernier_ecrase()

    test_row_matches_toutes_conditions()
    test_row_matches_champ_absent_de_la_ligne()
    test_row_matches_valeur_differente()
    test_row_matches_conditions_vides_toujours_vrai()
    test_row_matches_champs_supplementaires_ignores()

    test_scenario_triplet_complet_une_seule_ligne_candidate()
    test_scenario_correspondance_partielle_plusieurs_lignes_candidates()
    test_scenario_non_correspondance()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
