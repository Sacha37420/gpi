#!/usr/bin/env python3
"""
Tests de `kind_compiler.py` limités aux deux fonctions PURES du module :
`resolve_output_mapping` (ne dépend que du dict `tables` passé en argument,
`kind_id` n'est même pas utilisé dans son corps) et `_cte_alias` (regex pure).

Fichier SÉPARÉ de test_expression_compiler.py (choix documenté ici) : la cible
est un autre module (`kind_compiler.py`, pas `expression_compiler.py`), et le
style de mock est différent -- des tables en mémoire façon
`test_formula_tree_builder.py::_tables()/_row()`, pas des `literal_cells`
d'`ExpressionCompiler`. `KindCompiler.compile()` a BESOIN d'une connexion DB
réelle (trois lectures de tables de méthode) — hors de portée ici, déjà couvert
côté bout-en-bout par `test_sql_compiler.py` (§3-4, kinds réels).
`_generate_sql()`, lui, est exercé sans base par
`test_filtre_batiments.py` (état posé à la main), qui garde le filtre par
bâtiment du 2026-11-19.

Suit la convention du dépôt (`check`/`check_raises`, `failures`,
`sys.exit(1)`). Même bootstrap Django que test_expression_compiler.py (mêmes
imports transitifs depuis `sql_compiler/`), bien qu'aucune requête ne soit
exécutée.

Exécution : `python test_kind_compiler.py` depuis ce dossier.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from pyabcd.api.v1.Excel.sql_compiler.kind_compiler import (  # noqa: E402
    resolve_output_mapping, _cte_alias,
)

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def _tables(inputs=None, datas=None, indicators=None):
    """Même forme que test_formula_tree_builder.py::_tables() : indexé par
    excel_simple_name, chaque ligne porte aussi ce champ en écho (comme le
    ferait une vraie ligne de `database(...).get_rows_from_attr(...)`)."""
    def _index(rows):
        return {r["excel_simple_name"]: r for r in (rows or [])}
    return {
        "inputs": _index(inputs),
        "datas": _index(datas),
        "indicators": _index(indicators),
    }


def _input_row(excel_simple_name, name):
    return {"excel_simple_name": excel_simple_name, "name": name}


# ─────────────────────────────────────────────────────────────────────────
# resolve_output_mapping
# ─────────────────────────────────────────────────────────────────────────
def test_indicator_mapping():
    print("--- resolve_output_mapping : un indicateur se mappe toujours vers 'indicators' ---")
    tables = _tables(indicators=[{"excel_simple_name": "sheet!I1", "name": "Score Final"}])
    mapping = resolve_output_mapping(kind_id=1, tables=tables)
    # simplify("Score Final") : minuscules, espace ignoré (ni Min/Maj/Num/other) -> "scorefinal"
    check("indicateur mappé vers indicators, nom simplifié", {"sheet!I1": ("indicators", "scorefinal")}, mapping)


def test_data_maps_to_default_via_input_substitution():
    print("--- resolve_output_mapping : une data 'sheet_Default!' se mappe vers 'default' via son input ---")
    tables = _tables(
        datas=[{"excel_simple_name": "sheet_Default!B2"}],
        inputs=[_input_row("sheet_Input!B2", "Surface Chauffee")],
    )
    mapping = resolve_output_mapping(kind_id=1, tables=tables)
    # simplify("Surface Chauffee") -> "surfacechauffee"
    check("data Default!B2 -> default, nom pris sur l'input Input!B2 correspondant",
          {"sheet_Default!B2": ("default", "surfacechauffee")}, mapping)


def test_pure_intermediate_data_not_mapped():
    print("--- resolve_output_mapping : une data qui n'est ni indicateur ni alias d'input n'est PAS en sortie ---")
    tables = _tables(datas=[{"excel_simple_name": "sheet!X9"}])
    mapping = resolve_output_mapping(kind_id=1, tables=tables)
    check("cellule intermédiaire absente du mapping de sortie", False, "sheet!X9" in mapping)
    check("mapping vide sinon", {}, mapping)


def test_indicator_precedence_over_data_same_name():
    print("--- resolve_output_mapping : priorité à l'indicateur si le même nom existe aussi en data ---")
    # Cas défensif (`if name in mapping: continue`) : un même excel_simple_name
    # présent à la fois dans indicators et datas (ne devrait normalement pas
    # arriver, tables normalement disjointes) -- l'indicateur, traité en
    # premier par la fonction, doit gagner sans être écrasé par la boucle datas.
    tables = _tables(
        indicators=[{"excel_simple_name": "sheet!Z1", "name": "Conflit"}],
        datas=[{"excel_simple_name": "sheet!Z1"}],
    )
    mapping = resolve_output_mapping(kind_id=1, tables=tables)
    check("l'indicateur l'emporte, pas de tentative de ré-mapping via datas",
          {"sheet!Z1": ("indicators", "conflit")}, mapping)


def test_data_maps_via_deep_variant_combination():
    print("--- resolve_output_mapping : la boucle de substitution explore bien TOUTES les variantes ---")
    # "sheet_validations!" (Default_sheet_name, index 6 -- pluriel minuscule)
    # combiné à "sheet_inputs!" (Input_sheet_name, index 2 -- pluriel
    # minuscule) : ni le premier couple essayé (index 0,0) ni aucun autre
    # avant celui-ci ne peut matcher ici, seule cette combinaison précise
    # retrouve la clé enregistrée -- exercice réel de la double boucle
    # imbriquée, pas une réussite au premier essai.
    tables = _tables(
        datas=[{"excel_simple_name": "sheet_validations!E5"}],
        inputs=[_input_row("sheet_inputs!E5", "Conso Ref")],
    )
    mapping = resolve_output_mapping(kind_id=1, tables=tables)
    # simplify("Conso Ref") -> "consoref"
    check("combinaison profonde (variante 3 x variante 7) retrouvée par la double boucle",
          {"sheet_validations!E5": ("default", "consoref")}, mapping)


def test_input_without_name_or_excel_simple_name_ignored():
    print("--- resolve_output_mapping : un input incomplet (nom ou référence manquants) est ignoré sans planter ---")
    tables = _tables(
        datas=[{"excel_simple_name": "sheet_Default!C3"}],
        inputs=[{"excel_simple_name": "sheet_Input!C3", "name": None}],  # name manquant
    )
    mapping = resolve_output_mapping(kind_id=1, tables=tables)
    check("input sans nom -> pas de candidat -> data non mappée", {}, mapping)


# ─────────────────────────────────────────────────────────────────────────
# _cte_alias
# ─────────────────────────────────────────────────────────────────────────
def test_cte_alias_basic():
    print("--- _cte_alias : nom lisible, caractères invalides remplacés ---")
    check("cellule simple", "c3_sheet_a1", _cte_alias("sheet!A1", 3))
    check("index différent -> alias différent (seul le préfixe change)",
          "c7_sheet_a1", _cte_alias("sheet!A1", 7))


def test_cte_alias_truncation():
    print("--- _cte_alias : troncature à 40 caractères APRÈS normalisation, avant préfixage ---")
    # Nom de feuille long (45 caractères), pour vérifier que la troncature à
    # 40 s'applique à `safe` SEUL (pas à l'alias complet préfixé "cN_"), donc
    # que le préfixe "c0_" reste entier même si le total dépasse 40 caractères.
    long_name = "Feuille_Avec_Un_Nom_Vraiment_Tres_Long_Ici!A1"  # 45 caractères
    # Recalcul indépendant (pas d'appel à la regex de _cte_alias elle-même) :
    # `!` est le SEUL caractère de ce nom hors [a-z0-9_], donc un simple
    # .replace("!", "_") après .lower() produit ici le même résultat que
    # re.sub(r"[^a-z0-9_]", "_", ...) -- suffisant pour dériver la valeur
    # attendue à la main sans réimplémenter la regex.
    lowered = long_name.lower()  # "feuille_avec_un_nom_vraiment_tres_long_ici!a1"
    replaced = lowered.replace("!", "_")  # "feuille_avec_un_nom_vraiment_tres_long_ici_a1"
    safe_expected = replaced[:40]  # "feuille_avec_un_nom_vraiment_tres_long_i"
    check("préparation du test cohérente (longueur > 40 avant troncature)", True, len(replaced) > 40)
    check("safe tronqué à 40 caractères, préfixe 'c0_' intact",
          f"c0_{safe_expected}", _cte_alias(long_name, 0))
    check("longueur de la partie 'safe' bornée à 40", 40, len(safe_expected))


if __name__ == "__main__":
    test_indicator_mapping()
    test_data_maps_to_default_via_input_substitution()
    test_pure_intermediate_data_not_mapped()
    test_indicator_precedence_over_data_same_name()
    test_data_maps_via_deep_variant_combination()
    test_input_without_name_or_excel_simple_name_ignored()
    test_cte_alias_basic()
    test_cte_alias_truncation()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
