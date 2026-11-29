#!/usr/bin/env python3
"""Test autonome de ``formula_generator.FormulaGenerator``.

Couvre les correctifs :
* #6  add_element_mapping : ne pose plus un nom (au lieu d'une adresse) sur la
      clé préfixée quand le préfixe est vide ;
* #2/#3 repli de plage non reconstructible : liste de cellules séparées par des
      virgules autorisée uniquement dans une fonction variadique (SUM...),
      sinon on lève ; borne de taille au-delà de laquelle on lève aussi.

Convention du dépôt : script autonome à assertions, sans framework ni base.
Le module est chargé par chemin de fichier (importlib) car ce dossier contient
un ``types.py`` local qui masquerait le module standard s'il était sur le path.

Exécution : `python -P test_formula_generator.py` depuis ce dossier.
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


FormulaGenerator = _load("formula_generator").FormulaGenerator

failures = []


def check(label, condition):
    status = "OK" if condition else "FAIL"
    print(f"  [{status}] {label}")
    if not condition:
        failures.append(label)


class _Elem:
    """Substitut minimal d'ExcelElement (add_element_mapping n'en lit que deux champs)."""
    def __init__(self, excel_simple_name, kind_id):
        self.excel_simple_name = excel_simple_name
        self.kind_id = kind_id


def test_add_element_mapping_empty_prefix():
    print("--- #6 add_element_mapping sans préfixe ---")
    g = FormulaGenerator()
    g.add_element_mapping(_Elem("X1", 3), "sheet_out!B2")
    check("clé nue -> adresse", g.cell_mappings.get("X1") == "sheet_out!B2")
    check("clé qualifiée kind -> adresse", g.cell_mappings.get("kind_3_X1") == "sheet_out!B2")
    check("clé tuple -> adresse", g.cell_mappings.get("(3, 'X1')") == "sheet_out!B2")
    check("aucune clé '_X1' polluée par un nom", "_X1" not in g.cell_mappings)


def test_add_element_mapping_with_prefix():
    print("--- #6 add_element_mapping avec préfixe ---")
    g = FormulaGenerator()
    g.add_element_mapping(_Elem("X1", 3), "sheet_out!B2", "indicator")
    check("clé préfixée -> adresse", g.cell_mappings.get("indicator_X1") == "sheet_out!B2")


def _broken_range_gen():
    """Plage S!A1:A3 dont les cellules ne restent pas contiguës après résolution."""
    g = FormulaGenerator()
    g.cell_mappings.update({
        "S!A1": "out!A1",
        "S!A2": "out!C5",  # rompt la contiguïté
        "S!A3": "out!B2",
    })
    return g


def test_range_sum_broken_fallback():
    print("--- #2 plage cassée dans SUM -> liste de cellules ---")
    g = _broken_range_gen()
    out = g.convert_calculation_to_formula({"function": "SUM", "arguments": ["S!A1:A3"]})
    check("SUM(plage cassée) -> SUM(liste virgules)",
          out == "SUM(out!A1,out!C5,out!B2)")


def test_range_reconstructable_ok():
    print("--- plage contiguë -> plage reconstruite ---")
    g = FormulaGenerator()
    g.cell_mappings.update({"S!A1": "out!A1", "S!A2": "out!A2", "S!A3": "out!A3"})
    out = g.convert_calculation_to_formula({"function": "SUM", "arguments": ["S!A1:A3"]})
    check("SUM(plage contiguë) -> SUM(plage)", out == "SUM(out!A1:A3)")


def test_range_vlookup_broken_raises():
    print("--- Bug B : plage cassée en tableau VLOOKUP -> lève ---")
    g = _broken_range_gen()
    g.cell_mappings["key"] = "in!Z9"
    try:
        g.convert_calculation_to_formula(
            {"function": "VLOOKUP", "arguments": ["key", "S!A1:A3", "2"]}
        )
        check("VLOOKUP(plage cassée) lève ValueError", False)
    except ValueError:
        check("VLOOKUP(plage cassée) lève ValueError", True)


def test_range_fixed_arity_broken_raises():
    print("--- #2 plage cassée hors fonction-liste (ROUND) -> lève ---")
    g = _broken_range_gen()
    try:
        g.convert_calculation_to_formula(
            {"function": "ROUND", "arguments": ["S!A1:A3", "2"]}
        )
        check("ROUND(plage cassée) lève ValueError", False)
    except ValueError:
        check("ROUND(plage cassée) lève ValueError", True)


def test_range_infix_broken_raises():
    print("--- #2 plage cassée comme opérande infixe (*) -> lève ---")
    g = _broken_range_gen()
    try:
        g.convert_calculation_to_formula(
            {"function": "MULT", "arguments": ["S!A1:A3", "2"]}
        )
        check("MULT(plage cassée, 2) lève ValueError", False)
    except ValueError:
        check("MULT(plage cassée, 2) lève ValueError", True)


def test_range_oversized_raises():
    print("--- #3 plage éclatée au-delà de la borne -> lève ---")
    g = FormulaGenerator()
    n = 250
    for i in range(1, n + 1):
        g.cell_mappings[f"S!A{i}"] = f"out!A{n + 1 - i}"  # ordre inversé => non contigu
    try:
        g.convert_calculation_to_formula(
            {"function": "SUM", "arguments": [f"S!A1:A{n}"]}
        )
        check("SUM(plage éclatée > 200) lève ValueError", False)
    except ValueError:
        check("SUM(plage éclatée > 200) lève ValueError", True)


def test_atan2_generation_unaffected():
    print("--- garde-fou : ATAN2 généré normalement ---")
    g = FormulaGenerator()
    g.cell_mappings.update({"S!A1": "out!A1", "S!B1": "out!B1"})
    out = g.convert_calculation_to_formula(
        {"function": "ATAN2", "arguments": ["S!A1", "S!B1"]}
    )
    check("ATAN2 conservé", out == "ATAN2(out!A1,out!B1)")


if __name__ == "__main__":
    test_add_element_mapping_empty_prefix()
    test_add_element_mapping_with_prefix()
    test_range_sum_broken_fallback()
    test_range_reconstructable_ok()
    test_range_vlookup_broken_raises()
    test_range_fixed_arity_broken_raises()
    test_range_infix_broken_raises()
    test_range_oversized_raises()
    test_atan2_generation_unaffected()

    print()
    if failures:
        print(f"❌ {len(failures)} vérification(s) en échec : {failures}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
