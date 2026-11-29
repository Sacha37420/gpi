#!/usr/bin/env python3
"""Test autonome de ``formula_row_shift.adjust_row_number``.

Suit la convention du dépôt (cf. Excel/test_formula_tree_builder.py) : script
autonome à assertions, sans framework ni accès base.

Le module est chargé par chemin de fichier (importlib) plutôt que via
``sys.path`` : ce dossier contient un ``types.py`` local qui, mis sur le path,
masquerait le module ``types`` de la bibliothèque standard.

Exécution : `python test_formula_row_shift.py` depuis ce dossier.
"""
import importlib.util
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))


def _load(module_name):
    spec = importlib.util.spec_from_file_location(
        module_name, os.path.join(_HERE, module_name + ".py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


adjust_row_number = _load("formula_row_shift").adjust_row_number

failures = []


def check(label, got, expected):
    ok = got == expected
    status = "OK" if ok else "FAIL"
    print(f"  [{status}] {label}")
    if not ok:
        print(f"        attendu : {expected!r}")
        print(f"        obtenu  : {got!r}")
        failures.append(label)


def test_offset_zero_identity():
    print("--- Ligne 2 (offset 0) : identité ---")
    check("aucun décalage en ligne 2",
          adjust_row_number("=A2+B2", 2), "=A2+B2")


def test_basic_relative_shift():
    print("--- Références relatives décalées ---")
    check("=A2+B2 -> ligne 5", adjust_row_number("=A2+B2", 5), "=A5+B5")
    check("référence à deux chiffres", adjust_row_number("=A2+A12", 3), "=A3+A13")


def test_absolute_row_not_shifted():
    print("--- Ligne absolue ($) non décalée ---")
    check("$A$2 conservé, B2 décalé",
          adjust_row_number("=$A$2+B2", 5), "=$A$2+B5")
    check("colonne absolue seule ($A2) décalée en ligne",
          adjust_row_number("=$A2", 5), "=$A5")
    check("A$2 (ligne absolue) conservé",
          adjust_row_number("=A$2", 5), "=A$2")


def test_sheet_qualified():
    print("--- Référence qualifiée par une feuille ---")
    check("sheet_hidden!A2 décalé",
          adjust_row_number("=sheet_hidden!A2*2", 4), "=sheet_hidden!A4*2")
    check("feuille avec chiffre dans le nom",
          adjust_row_number("=sheet_data_2!C2", 3), "=sheet_data_2!C3")


def test_function_names_with_digits_preserved():
    print("--- Noms de fonction à chiffre NON décalés (bug historique) ---")
    check("ATAN2 préservé, arguments décalés",
          adjust_row_number("=ATAN2(A2,B2)", 3), "=ATAN2(A3,B3)")
    check("LOG10 préservé (absent de la table de fonctions)",
          adjust_row_number("=LOG10(A2)", 3), "=LOG10(A3)")


def test_string_literals_preserved():
    print("--- Littéraux entre guillemets NON décalés ---")
    check('"CO2" préservé, cellules décalées',
          adjust_row_number('=IF(A2="CO2",A2,0)', 3), '=IF(A3="CO2",A3,0)')
    check("guillemet échappé dans la chaîne",
          adjust_row_number('=IF(A2="a""b2",A2,0)', 3), '=IF(A3="a""b2",A3,0)')


def test_ranges():
    print("--- Plages ---")
    check("plage relative : les deux bornes décalées",
          adjust_row_number("=SUM(A1:A10)", 3), "=SUM(A2:A11)")
    check("plage absolue inchangée",
          adjust_row_number("=SUM($A$1:$A$10)", 3), "=SUM($A$1:$A$10)")


if __name__ == "__main__":
    test_offset_zero_identity()
    test_basic_relative_shift()
    test_absolute_row_not_shifted()
    test_sheet_qualified()
    test_function_names_with_digits_preserved()
    test_string_literals_preserved()
    test_ranges()

    print()
    if failures:
        print(f"❌ {len(failures)} vérification(s) en échec : {failures}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
