#!/usr/bin/env python3
"""
Test manuel des parties PURES du module d'EXPORT Excel (`excel_writter/`) :
chemin INVERSE de l'import couvert par `Excel/test_excel_parser.py`
(ExcelParser/ExcelSimplifier/ExcelReader lisent un `.xlsx` -> AST JSON ;
`FormulaGenerator` ici part d'un AST JSON stocké en base pour reconstruire une
formule Excel TEXTE).

Suit la convention du dépôt pour ce type de vérification ponctuelle : script
autonome avec assertions accumulées, `check(desc, expected, actual)` repris
tel quel de `sql_compiler/test_sql_compiler.py` (cf. aussi
`Excel/test_excel_parser.py`, `Excel/test_formula_tree_builder.py`) plutôt
qu'un framework de test qui n'est pas mis en place dans ce projet.

Bootstrap Django : NON. Vérifié en tête de chacun des fichiers ciblés avant
d'écrire ce test :
  - formula_generator.py, types.py                         : aucun import Django/DB.
  - datas/data_splitter.py                                  : aucun import Django/DB.
  - datas/datas_default_writter.py, datas_calculated_writter.py,
    Indicators/indicators_writter.py                        : aucun import Django/DB
    au niveau module (`openpyxl` seulement) ; DB accédée uniquement par
    l'orchestrateur `Excel_writter.py`, jamais par ces classes elles-mêmes.
  - datas/datas_fixes_writter.py                            : aucun import Django/DB
    au niveau module ; `_compute_all_values` fait un import DIFFÉRÉ (à
    l'intérieur de la méthode) d'`ExcelCalculator` -- non testé ici, voir
    note plus bas.
Seul `inputs/inputs_writter.py` importe `Database.BDD` (donc `django.db`) au
niveau module -- son import seul échouerait sans Django configuré. Ses
méthodes réellement pures (`_get_types_for_simplified`,
`_get_helps_for_simplified`, `_col_num_to_letter`) ne sont PAS couvertes ici :
les couvrir exigerait de bootstrapper Django (à la façon de
`sql_compiler/test_sql_compiler.py`) rien que pour cette classe, ce qui ferait
échouer TOUT ce fichier (y compris les sections 1-5, indépendantes de
Django/DB) dans un environnement où Django ne peut pas être configuré. Impasse
documentée plutôt qu'un bootstrap qui casserait le reste du fichier.

`_compute_all_values` (DatasFixedWritter) délègue à `ExcelCalculator` pour
évaluer les datas fixes qui se référencent entre elles : déjà couvert par
`Excel/test_excel_calculator.py` (créé dans cette même session) -- pas
dupliqué ici, seules les fonctions de conversion/position qui l'entourent
(`_parse_meta_value`, `_get_sheet_from_name`, `_get_col_row_from_name`,
`_letter_to_col_num`, `_col_num_to_letter`, `_decode_json_recursive`) le sont.

Les méthodes utilitaires pures des classes d'écriture (`_adjust_row_number`,
`_make_absolute`, `_col_num_to_letter`, `_extract_column_from_excel_ref`) ne
lisent JAMAIS `self` dans leur corps (vérifié en lisant chacune) : elles sont
appelées ici directement sur la CLASSE avec `self=None`, sans construire
d'instance (qui exigerait workbook/inputs/mappings réels).

Exécution : `python test_excel_writter_pure.py` depuis ce dossier (non lancé
ici : uniquement écrit et relu -- aucune commande n'a été exécutée pour
produire les valeurs attendues, toutes justifiées par lecture directe du
code).
"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..')))

from pyabcd.api.v1.Excel.excel_writter.formula_generator import FormulaGenerator
from pyabcd.api.v1.Excel.excel_writter.types import ExcelElement, SourceType, ElementStatus
from pyabcd.api.v1.Excel.excel_writter.datas.data_splitter import DataSplitter
from pyabcd.api.v1.Excel.excel_writter.datas.datas_default_writter import DatasDefaultWritter
from pyabcd.api.v1.Excel.excel_writter.datas.datas_calculated_writter import DatasCalculatedWritter
from pyabcd.api.v1.Excel.excel_writter.datas.datas_fixes_writter import DatasFixedWritter
from pyabcd.api.v1.Excel.excel_writter.Indicators.indicators_writter import IndicatorsWritter

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


# ═══════════════════════════════════════════════════════════════════════
# 1. FormulaGenerator — conversions colonne <-> numéro
# ═══════════════════════════════════════════════════════════════════════

def test_col_letters_num_roundtrip():
    print("--- FormulaGenerator._col_letters_to_num / _col_num_to_letters ---")
    check("A -> 1", 1, FormulaGenerator._col_letters_to_num("A"))
    check("Z -> 26", 26, FormulaGenerator._col_letters_to_num("Z"))
    check("AA -> 27", 27, FormulaGenerator._col_letters_to_num("AA"))
    check("AZ -> 52", 52, FormulaGenerator._col_letters_to_num("AZ"))
    check("BA -> 53", 53, FormulaGenerator._col_letters_to_num("BA"))
    check("ZZ -> 702", 702, FormulaGenerator._col_letters_to_num("ZZ"))
    check("AAA -> 703", 703, FormulaGenerator._col_letters_to_num("AAA"))

    check("1 -> A", "A", FormulaGenerator._col_num_to_letters(1))
    check("26 -> Z", "Z", FormulaGenerator._col_num_to_letters(26))
    check("27 -> AA", "AA", FormulaGenerator._col_num_to_letters(27))
    check("52 -> AZ", "AZ", FormulaGenerator._col_num_to_letters(52))
    check("53 -> BA", "BA", FormulaGenerator._col_num_to_letters(53))
    check("702 -> ZZ", "ZZ", FormulaGenerator._col_num_to_letters(702))
    check("703 -> AAA", "AAA", FormulaGenerator._col_num_to_letters(703))

    # Aller-retour bijectif sur une plage de valeurs, y compris au-delà de 26^2
    # (18278 = ZZZ, vérifié par lecture directe de l'algorithme base-26 à
    # décalage de 1, pas par exécution).
    for n in [1, 2, 25, 26, 27, 28, 51, 52, 53, 701, 702, 703, 18278]:
        letters = FormulaGenerator._col_num_to_letters(n)
        back = FormulaGenerator._col_letters_to_num(letters)
        check(f"aller-retour {n} -> {letters!r} -> {n}", n, back)

    # Cas limite documenté : 0 n'a pas de représentation Excel valide ; la
    # boucle `while num > 0` ne s'exécute jamais et renvoie une chaîne vide
    # plutôt que de lever une erreur (comportement défensif silencieux, pas
    # une garantie de validation).
    check("0 -> chaîne vide (pas d'erreur)", "", FormulaGenerator._col_num_to_letters(0))
    check("chaîne vide -> 0", 0, FormulaGenerator._col_letters_to_num(""))


# ═══════════════════════════════════════════════════════════════════════
# 2. FormulaGenerator — câblage des mappings (add_element_mapping,
#    add_mapping_category, add_single_mapping, update_mappings)
# ═══════════════════════════════════════════════════════════════════════

def test_mapping_wiring():
    print("--- FormulaGenerator : construction de cell_mappings ---")

    fg = FormulaGenerator()
    elem = ExcelElement(excel_simple_name="sheet!A1", src=SourceType.DATA, kind_id=3)
    fg.add_element_mapping(elem, "sheet_data!C4", category_prefix="data")
    check("add_element_mapping : clé nue (excel_simple_name)", "sheet_data!C4", fg.cell_mappings["sheet!A1"])
    check("add_element_mapping : clé préfixée par la catégorie", "sheet_data!C4", fg.cell_mappings["data_sheet!A1"])
    check("add_element_mapping : clé qualifiée par kind_id", "sheet_data!C4", fg.cell_mappings["kind_3_sheet!A1"])
    check("add_element_mapping : clé tuple stringifiée (kind_id, excel_simple_name)",
          "sheet_data!C4", fg.cell_mappings[str((3, "sheet!A1"))])

    fg_no_prefix = FormulaGenerator()
    elem2 = ExcelElement(excel_simple_name="sheet!B2", src=SourceType.DATA, kind_id=1)
    fg_no_prefix.add_element_mapping(elem2, "sheet_data!D5")
    check("add_element_mapping sans category_prefix : la clé 'préfixée' retombe sur excel_simple_name (pas de préfixe réel)",
          "sheet!B2", fg_no_prefix.cell_mappings["_sheet!B2"])

    # add_mapping_category, mode "mono-kind" (un seul kind_id parmi les clés
    # tuple fournies) : la clé NUE est aussi peuplée.
    fg2 = FormulaGenerator()
    fg2.add_mapping_category({(5, "input_x"): "sheet_Inputs!D2"}, prefix="input_5")
    check("mono-kind : clé nue peuplée", "sheet_Inputs!D2", fg2.cell_mappings["input_x"])
    check("mono-kind : clé préfixée peuplée", "sheet_Inputs!D2", fg2.cell_mappings["input_5_input_x"])
    check("mono-kind : clé qualifiée par kind_id peuplée", "sheet_Inputs!D2", fg2.cell_mappings["kind_5_input_x"])

    # Mode "multi-kind" (plusieurs kind_id différents parmi les clés tuple) :
    # la clé NUE n'est PLUS peuplée -- seule la clé qualifiée par kind_id lève
    # l'ambiguïté entre deux champs différents partageant la même adresse
    # brute (cf. commentaire de _replace_single_cell_reference).
    fg3 = FormulaGenerator()
    fg3.add_mapping_category({
        (1, "shared_name"): "sheet_A!A2",
        (2, "shared_name"): "sheet_B!B2",
    })
    check("multi-kind : PAS de clé nue (ambiguë entre kinds)", False, "shared_name" in fg3.cell_mappings)
    check("multi-kind : kind 1 résolu séparément", "sheet_A!A2", fg3.cell_mappings["kind_1_shared_name"])
    check("multi-kind : kind 2 résolu séparément", "sheet_B!B2", fg3.cell_mappings["kind_2_shared_name"])

    fg4 = FormulaGenerator()
    fg4.add_single_mapping("k", "Sheet1!Z9")
    check("add_single_mapping : ajoute une clé unique", "Sheet1!Z9", fg4.cell_mappings["k"])
    fg4.update_mappings({"k2": "Sheet1!Y8"})
    check("update_mappings : fusionne un dict supplémentaire", "Sheet1!Y8", fg4.cell_mappings["k2"])


# ═══════════════════════════════════════════════════════════════════════
# 3. FormulaGenerator — _map_function_name
# ═══════════════════════════════════════════════════════════════════════

def test_map_function_name():
    print("--- FormulaGenerator._map_function_name ---")
    fg = FormulaGenerator()
    check("SUM identité", "SUM", fg._map_function_name("SUM"))
    check("MEAN (nom interne, cf. ExcelCalculator) -> AVERAGE", "AVERAGE", fg._map_function_name("MEAN"))
    check("mean (minuscule) -> AVERAGE aussi (recherche sur .upper())",
          "AVERAGE", fg._map_function_name("mean"))
    check("VLOOKUP identité", "VLOOKUP", fg._map_function_name("VLOOKUP"))

    # Découverte en lisant le code : la table ne connaît AUCUN nom français,
    # contrairement à ExcelParser._FR_TO_EN (qui va FR -> EN, cf.
    # test_excel_parser.py::test_fr_to_en_dict). FormulaGenerator suppose que
    # l'AST contient déjà des noms anglais (ce que produit ExcelParser après
    # _normalize_func, appliqué AU MOMENT du parsing) ; un nom français qui
    # s'y glisserait (AST construit autrement que par ExcelParser) ressortirait
    # inchangé, PAS traduit -- ce n'est donc pas la table inverse de _FR_TO_EN,
    # seulement une table (majoritairement identité EN->EN) avec quelques
    # synonymes internes.
    check("un nom FR ('SOMME') n'est pas reconnu et ressort inchangé",
          "SOMME", fg._map_function_name("SOMME"))

    # Repli sur un nom inconnu : la clé CHERCHÉE est bien .upper(), mais la
    # valeur de repli est le nom ORIGINAL (pas sa version majuscule) --
    # visible seulement si l'entrée n'était pas déjà en majuscules.
    check("nom inconnu en minuscules : repli sur l'original tel quel (pas .upper())",
          "xyzfoo", fg._map_function_name("xyzfoo"))


# ═══════════════════════════════════════════════════════════════════════
# 4. FormulaGenerator — _make_range_absolute, _expand_range_cells,
#    _is_geometry_preserving_sheet
# ═══════════════════════════════════════════════════════════════════════

def test_make_range_absolute():
    print("--- FormulaGenerator._make_range_absolute ---")
    fg = FormulaGenerator()
    check("plage avec feuille rendue absolue", "Sheet1!$A$1:$C$100", fg._make_range_absolute("Sheet1!A1:C100"))
    check("plage sans '$' initial : colonnes et lignes figées des deux côtés",
          "Sheet1!$B$2:$D$4", fg._make_range_absolute("Sheet1!B2:D4"))
    check("sans nom de feuille (pas de '!') : regex ne matche pas, valeur inchangée",
          "A1:C100", fg._make_range_absolute("A1:C100"))
    check("cellule unique (pas une plage, pas de ':') : inchangée",
          "Sheet1!A1", fg._make_range_absolute("Sheet1!A1"))


def test_expand_range_cells():
    print("--- FormulaGenerator._expand_range_cells ---")
    fg = FormulaGenerator()
    check("plage 2 colonnes x 3 lignes, énumérée ligne par ligne puis colonne par colonne",
          ["Sheet1!A1", "Sheet1!B1", "Sheet1!A2", "Sheet1!B2", "Sheet1!A3", "Sheet1!B3"],
          fg._expand_range_cells("Sheet1", "A1", "B3"))
    check("cellule unique (début=fin)", ["Sheet1!A1"], fg._expand_range_cells("Sheet1", "A1", "A1"))
    check("bornes inversées acceptées (min/max recalculés) : même résultat que dans l'ordre",
          fg._expand_range_cells("Sheet1", "A1", "A3"),
          fg._expand_range_cells("Sheet1", "A3", "A1"))
    check("référence de cellule malformée -> liste vide (pas d'exception)",
          [], fg._expand_range_cells("Sheet1", "1A", "B3"))


def test_is_geometry_preserving_sheet():
    print("--- FormulaGenerator._is_geometry_preserving_sheet ---")
    fg = FormulaGenerator()
    check("sheet_data (sans suffixe) : préserve la géométrie", True, fg._is_geometry_preserving_sheet("sheet_data"))
    check("sheet_data_3 (kind_id en suffixe) : préserve la géométrie", True,
          fg._is_geometry_preserving_sheet("sheet_data_3"))
    check("sheet_hidden : ne préserve pas la géométrie", False, fg._is_geometry_preserving_sheet("sheet_hidden"))
    check("sheet_data2 (pas de '_' avant le suffixe) : non reconnu par la regex ancrée",
          False, fg._is_geometry_preserving_sheet("sheet_data2"))
    # Découverte (grep sur tout `backend/`) : cette méthode n'est appelée NULLE
    # PART dans le dépôt, ni ici ni ailleurs -- _replace_cell_references (testé
    # plus bas) ne s'y fie pas et fait à la place une comparaison directe
    # (résolution cellule par cellule vs reconstruction naïve "début:fin"), qui
    # fonctionne quel que soit le nom de la feuille, geometry-preserving ou
    # non. Documentée et testée ici pour ce qu'elle prétend faire, mais c'est
    # du code mort en l'état : son verdict n'influence jamais la sortie.


# ═══════════════════════════════════════════════════════════════════════
# 5. FormulaGenerator — résolution de références (_replace_single_cell_reference,
#    _replace_cell_references)
# ═══════════════════════════════════════════════════════════════════════

def test_replace_single_cell_reference():
    print("--- FormulaGenerator._replace_single_cell_reference ---")

    fg = FormulaGenerator()
    check("entier renvoyé tel quel (littéral numérique, jamais une référence)",
          "42", fg._replace_single_cell_reference("42"))
    check("décimale à virgule renvoyée SANS normalisation en point"
          " (le .replace(',', '.') ne sert qu'au test de conversion interne, pas à la sortie)",
          "3,14", fg._replace_single_cell_reference("3,14"))
    check("littéral texte vide entre guillemets renvoyé tel quel",
          '""', fg._replace_single_cell_reference('""'))

    fg2 = FormulaGenerator()
    check("référence absente des mappings : inchangée (avec un log d'avertissement)",
          "Sheet1!A1", fg2._replace_single_cell_reference("Sheet1!A1"))

    fg3 = FormulaGenerator({"Sheet1!A1": "sheet_Inputs!B2"})
    check("mapping direct résolu immédiatement (la valeur contient '!')",
          "sheet_Inputs!B2", fg3._replace_single_cell_reference("Sheet1!A1"))

    # Chaîne d'indirections (a -> b -> c -> Sheet1!D4), résolue jusqu'à
    # atteindre une valeur qualifiée par une feuille ('!'), bien avant
    # max_depth=5.
    fg4 = FormulaGenerator({"a": "b", "b": "c", "c": "Sheet1!D4"})
    check("indirection à 3 niveaux entièrement résolue", "Sheet1!D4", fg4._replace_single_cell_reference("a"))

    # Mapping cyclique (x <-> y, jamais de '!') : la boucle détecte le cycle
    # (`if result in seen: break`) et s'arrête SANS résoudre -- la référence
    # d'origine est renvoyée INCHANGÉE (avec un log d'avertissement), le code
    # ne lève aucune exception dans ce cas.
    fg5 = FormulaGenerator({"x": "y", "y": "x"})
    check("mapping cyclique sans issue : renvoyé inchangé, pas d'exception",
          "x", fg5._replace_single_cell_reference("x"))

    # Résolution par variante de casse : seulement pour une référence SANS '!'
    # (nom simplifié d'input) -- une référence qualifiée par une feuille n'est
    # jamais décomposée en variantes (cf. commentaire du code).
    fg6 = FormulaGenerator({"surface": "Sheet1!A2"})
    check("variante en minuscule trouvée quand la référence n'a pas de feuille",
          "Sheet1!A2", fg6._replace_single_cell_reference("Surface"))

    # kind_id : la clé qualifiée kind_{id}_{ref} est tentée EN PREMIER, avant
    # la clé nue -- une valeur différente doit donc gagner quand elle existe.
    fg7 = FormulaGenerator({"kind_1_a": "Sheet1!Z9", "a": "Sheet1!Y1"})
    check("clé qualifiée par kind_id prioritaire sur la clé nue",
          "Sheet1!Z9", fg7._replace_single_cell_reference("a", kind_id=1))
    check("sans kind_id, c'est la clé nue qui s'applique",
          "Sheet1!Y1", fg7._replace_single_cell_reference("a", kind_id=None))


def test_replace_cell_references_ranges():
    print("--- FormulaGenerator._replace_cell_references (plages) ---")

    # Raccourci : la plage brute est une clé directe du mapping.
    fg = FormulaGenerator({"Sheet1!A1:A3": "sheet_data!X1:X3"})
    check("plage présente telle quelle dans les mappings : raccourci direct",
          "sheet_data!X1:X3", fg._replace_cell_references("Sheet1!A1:A3"))

    # Géométrie préservée : chaque cellule d'origine résout vers une cellule
    # de sortie contiguë et dans le même ordre -> la reconstruction naïve
    # "début:fin" est acceptée telle quelle (pas de repli en liste).
    fg2 = FormulaGenerator({
        "sheet_data!A1": "sheet_data!A5",
        "sheet_data!A2": "sheet_data!A6",
        "sheet_data!A3": "sheet_data!A7",
    })
    check("plage à géométrie préservée : reconstruction naïve début:fin acceptée",
          "sheet_data!A5:A7", fg2._replace_cell_references("sheet_data!A1:A3"))

    # Géométrie NON préservée (numérotation dispersée, ex. sheet_hidden) :
    # repli en liste de cellules jointes par virgule, PAS en notation
    # "début:fin" (qui désignerait un rectangle différent, faux).
    fg3 = FormulaGenerator({
        "sheet_hidden!A1": "sheet_hidden!C5",
        "sheet_hidden!A2": "sheet_hidden!F2",
        "sheet_hidden!A3": "sheet_hidden!B9",
    })
    check("plage dispersée : repli en liste de cellules (pas de notation ':')",
          "sheet_hidden!C5,sheet_hidden!F2,sheet_hidden!B9",
          fg3._replace_cell_references("sheet_hidden!A1:A3"))

    # Même dispersion mais utilisée comme tableau (VLOOKUP/HLOOKUP,
    # strict_range=True) : une liste de cellules n'est pas substituable à un
    # tableau -> échec bruyant plutôt qu'une formule silencieusement fausse.
    fg4 = FormulaGenerator({
        "sheet_hidden!A1": "sheet_hidden!C5",
        "sheet_hidden!A2": "sheet_hidden!F2",
        "sheet_hidden!A3": "sheet_hidden!B9",
    })
    error = None
    try:
        fg4._replace_cell_references("sheet_hidden!A1:A3", strict_range=True)
    except ValueError as e:
        error = e
    check("plage dispersée en usage 'tableau' : ValueError levée", True, error is not None)
    if error is not None:
        check("le message d'erreur cite VLOOKUP/HLOOKUP", True, "VLOOKUP" in str(error))

    # Plage totalement non mappée : chaque cellule individuelle ressort
    # inchangée -> les membres coïncident avec la reconstruction naïve -> la
    # plage d'origine est renvoyée telle quelle.
    fg5 = FormulaGenerator()
    check("plage non mappée : renvoyée inchangée (aucune cellule ne bouge)",
          "Sheet2!B1:B3", fg5._replace_cell_references("Sheet2!B1:B3"))


# ═══════════════════════════════════════════════════════════════════════
# 6. FormulaGenerator — reconstruction récursive (_build_formula_from_ast) et
#    convert_calculation_to_formula
# ═══════════════════════════════════════════════════════════════════════

def test_build_formula_from_ast_operators():
    print("--- FormulaGenerator._build_formula_from_ast : opérateurs et parenthésage minimal ---")
    fg = FormulaGenerator()

    check("constante numérique, feuille atomique", "2", fg._build_formula_from_ast("2"))
    check("littéral négatif nu protégé par une parenthèse ('A--5' serait ambigu à l'oeil)",
          "(-5)", fg._build_formula_from_ast("-5"))
    check("référence non mappée renvoyée telle quelle", "Sheet1!A1", fg._build_formula_from_ast("Sheet1!A1"))

    check("'+' à deux littéraux -> une seule paire de parenthèses",
          "(2+3)", fg._build_formula_from_ast({"function": "+", "arguments": ["2", "3"]}))
    check("'+' à un seul argument (non-plage) -> pas de parenthèse ajoutée (déjà atomique)",
          "2", fg._build_formula_from_ast({"function": "+", "arguments": ["2"]}))
    check("'+' sans argument -> '0'", "0", fg._build_formula_from_ast({"function": "+", "arguments": []}))

    check("'-'/DIFF à trois termes : chaînés puis parenthésés une seule fois",
          "(2-3-4)", fg._build_formula_from_ast({"function": "DIFF", "arguments": ["2", "3", "4"]}))
    check("'*'/MULT : même structure que '+'", "(2*3)",
          fg._build_formula_from_ast({"function": "MULT", "arguments": ["2", "3"]}))
    check("'/'/DIV : même structure que '-'", "(2/3)",
          fg._build_formula_from_ast({"function": "DIV", "arguments": ["2", "3"]}))

    check("NEG à un argument", "(-2)", fg._build_formula_from_ast({"function": "NEG", "arguments": ["2"]}))
    error = None
    try:
        fg._build_formula_from_ast({"function": "NEG", "arguments": ["2", "3"]})
    except Exception as e:
        error = e
    check("NEG à deux arguments : exception explicite (pas de résultat silencieusement faux)",
          True, error is not None)

    check("comparaison '>' encadrée d'une seule paire de parenthèses",
          "(2>3)", fg._build_formula_from_ast({"function": ">", "arguments": ["2", "3"]}))
    check("égalité '=' encadrée", "(2=3)", fg._build_formula_from_ast({"function": "=", "arguments": ["2", "3"]}))
    check("CONCAT/'&' encadré", "(2&3)", fg._build_formula_from_ast({"function": "CONCAT", "arguments": ["2", "3"]}))

    check("AND : appel de fonction (déjà atomique par ses propres parenthèses) -> pas de parenthèse ajoutée",
          "AND(2,3)", fg._build_formula_from_ast({"function": "AND", "arguments": ["2", "3"]}))
    check("NOT à un argument", "NOT(2)", fg._build_formula_from_ast({"function": "NOT", "arguments": ["2"]}))

    check("IF à 3 arguments", "IF(2,3,4)", fg._build_formula_from_ast({"function": "IF", "arguments": ["2", "3", "4"]}))
    check("IF à 2 arguments : else implicite = chaîne vide Excel",
          'IF(2,3,"")', fg._build_formula_from_ast({"function": "IF", "arguments": ["2", "3"]}))

    check("fonction inconnue de la table : nom conservé (identité), appel générique",
          "XYZFOO(2,3)", fg._build_formula_from_ast({"function": "XYZFOO", "arguments": ["2", "3"]}))
    check("fonction interne MEAN -> AVERAGE dans la formule reconstruite",
          "AVERAGE(2,3)", fg._build_formula_from_ast({"function": "MEAN", "arguments": ["2", "3"]}))


def test_build_formula_from_ast_nested_and_ranges():
    print("--- FormulaGenerator._build_formula_from_ast : imbrication et plages ---")
    fg = FormulaGenerator()

    nested = {"function": "IF", "arguments": [
        {"function": ">", "arguments": ["2", "1"]},
        {"function": "+", "arguments": ["2", "3"]},
        "0",
    ]}
    check("arbre imbriqué à deux niveaux entièrement reconstruit",
          "IF((2>1),(2+3),0)", fg._build_formula_from_ast(nested))

    # Une plage utilisée comme argument UNIQUE de '+' est enveloppée dans
    # SUM(...) -- sans ce garde-fou, un seul argument renverrait la plage nue,
    # syntaxiquement valide en Excel mais qui ne somme rien (intersection
    # implicite d'une seule cellule). Détecté sur l'AST D'ORIGINE (via
    # _RANGE_LITERAL_RE), pas sur le texte résolu.
    check("'+' à un seul argument qui EST une plage -> SUM(...) explicite, pas juste la plage",
          "SUM(Sheet1!A1:A3)", fg._build_formula_from_ast({"function": "+", "arguments": ["Sheet1!A1:A3"]}))

    # VLOOKUP : seul le 2e argument (table_array, index 1) est résolu en
    # strict_range=True.
    fg2 = FormulaGenerator({
        "sheet_hidden!A1": "sheet_hidden!C5",
        "sheet_hidden!A2": "sheet_hidden!F2",
    })
    error = None
    try:
        fg2._build_formula_from_ast({
            "function": "VLOOKUP",
            "arguments": ["2", "sheet_hidden!A1:A2", "1"],
        })
    except ValueError as e:
        error = e
    check("VLOOKUP avec 2e argument = plage dispersée : ValueError propagée depuis "
          "_replace_cell_references(strict_range=True)", True, error is not None)

    # La MÊME plage dispersée mais en 1er argument (pas la table_array) : pas
    # de strict_range -> repli silencieux en liste de cellules, aucune
    # exception.
    formula = fg2._build_formula_from_ast({"function": "SUM", "arguments": ["sheet_hidden!A1:A2"]})
    check("plage dispersée en argument non 'strict' (SUM) : repli en liste, pas d'exception",
          "SUM(sheet_hidden!C5,sheet_hidden!F2)", formula)


def test_convert_calculation_to_formula():
    print("--- FormulaGenerator.convert_calculation_to_formula ---")
    fg = FormulaGenerator()

    # Forme JSON string, telle que réellement stockée en base (cf. `_row()`
    # de test_formula_tree_builder.py : un unique json.dumps).
    calc_json = json.dumps({"function": "+", "arguments": ["2", "3"]})
    check("calculation en JSON string : parsée puis reconstruite normalement",
          "(2+3)", fg.convert_calculation_to_formula(calc_json))

    # Forme dict Python directe (déjà décodée) : traitement identique.
    check("calculation déjà sous forme de dict : même résultat",
          "(2+3)", fg.convert_calculation_to_formula({"function": "+", "arguments": ["2", "3"]}))

    # Découverte : une string qui N'EST PAS un JSON valide (ex. un littéral
    # "A1" écrit sans l'encoder au préalable, contrairement à la convention
    # d'un unique json.dumps observée dans _row()/_save_calculation_data) est
    # renvoyée TELLE QUELLE par le `except Exception: return calculation`, en
    # sautant ENTIÈREMENT _build_formula_from_ast -- donc SANS passer par la
    # résolution de cellule ni par _map_function_name. Une donnée mal encodée
    # en amont ne lèverait AUCUNE erreur ici : elle ressortirait dans le
    # classeur exporté comme une formule Excel littérale non résolue, sans
    # avertissement -- silencieux, contrairement au log d'avertissement émis
    # quand une référence individuelle échoue à se résoudre.
    fg_mapped = FormulaGenerator({"A1": "sheet_Inputs!B2"})
    check("string non-JSON ('A1' sans guillemets) : renvoyée BRUTE, mapping ignoré",
          "A1", fg_mapped.convert_calculation_to_formula("A1"))
    check("la MÊME référence correctement encodée en JSON (json.dumps('A1')) EST résolue",
          "sheet_Inputs!B2", fg_mapped.convert_calculation_to_formula(json.dumps("A1")))


# ═══════════════════════════════════════════════════════════════════════
# 7. types.ExcelElement — __post_init__ (is_default), __hash__/__eq__
# ═══════════════════════════════════════════════════════════════════════

def test_excel_element_is_default():
    print("--- ExcelElement.__post_init__ : détection is_default ---")
    e1 = ExcelElement(excel_simple_name="", src=SourceType.DATA)
    check("nom vide -> is_default False (garde-fou explicite du code)", False, e1.is_default)

    e2 = ExcelElement(excel_simple_name="sheet_Defaults!A2", src=SourceType.DATA)
    check("'Defaults' contient le motif 'Default' (casse capitalisée)", True, e2.is_default)

    e3 = ExcelElement(excel_simple_name="SOME_DEFAULT_VALUE", src=SourceType.DATA)
    check("motif tout en majuscules 'DEFAULT'", True, e3.is_default)

    e4 = ExcelElement(excel_simple_name="cellule_validation_ok", src=SourceType.DATA)
    check("motif 'validation' (minuscules)", True, e4.is_default)

    e5 = ExcelElement(excel_simple_name="sheet_Data!A2", src=SourceType.DATA)
    check("aucun motif ('Data' n'est ni 'Default' ni 'Validation') -> is_default False",
          False, e5.is_default)

    # Découverte : la recherche est sensible à la casse sur TROIS variantes
    # précises seulement pour chaque mot (tout minuscule / initiale majuscule
    # / tout majuscule) -- ce n'est PAS une recherche insensible à la casse en
    # général. Une casse mixte qui ne correspond à aucune des trois variantes
    # échappe entièrement à la détection.
    e6 = ExcelElement(excel_simple_name="DeFault_mixed_case", src=SourceType.DATA)
    check("casse mixte ('DeFault') ne correspond à AUCUNE des 3 variantes -> is_default False",
          False, e6.is_default)


def test_excel_element_hash_eq():
    print("--- ExcelElement.__hash__ / __eq__ : identité = (kind_id, excel_simple_name) ---")
    a = ExcelElement(excel_simple_name="sheet!A1", src=SourceType.DATA, kind_id=1, name="Un nom")
    b = ExcelElement(excel_simple_name="sheet!A1", src=SourceType.INDICATOR, kind_id=1,
                      name="Un autre nom", calculation="5")
    c = ExcelElement(excel_simple_name="sheet!A1", src=SourceType.DATA, kind_id=2, name="Un nom")
    d = ExcelElement(excel_simple_name="sheet!B2", src=SourceType.DATA, kind_id=1)

    check("(kind_id, excel_simple_name) identiques -> égaux malgré des champs différents (src, name, calculation)",
          True, a == b)
    check("hash identique pour deux éléments égaux (invariant Python requis pour set/dict)",
          hash(a), hash(b))
    check("kind_id différent -> non égaux même si excel_simple_name identique", False, a == c)
    check("excel_simple_name différent -> non égaux", False, a == d)
    check("comparaison à un objet d'un autre type -> False (pas d'exception, isinstance vérifié)",
          False, a == "sheet!A1")

    s = {a, b, c, d}
    check("dans un set : a et b fusionnent (même identité), c et d restent distincts -> 3 éléments",
          3, len(s))

    mapping = {a: "valeur pour a"}
    check("b (égal à a) retrouve la même entrée de dict que a", "valeur pour a", mapping.get(b))


# ═══════════════════════════════════════════════════════════════════════
# 8. datas.data_splitter.DataSplitter — _get_dependencies / _collect_dependencies
# ═══════════════════════════════════════════════════════════════════════

def test_data_splitter_get_dependencies():
    print("--- DataSplitter._get_dependencies / _collect_dependencies ---")
    ds = DataSplitter(inputs=[], datas=[], indicators=[])
    # Construction avec des listes vides : resolve_statuses() ne fait rien
    # (self.datas est vide), donc aucune exception à l'__init__. On peuple
    # ensuite all_simple_names à la main pour isoler _get_dependencies.
    ds.all_simple_names = {"a", "b", "c"}

    deps = ds._get_dependencies({
        "function": "+",
        "arguments": ["a", "b", "5", {"function": "*", "arguments": ["c", "a"]}],
    })
    check("dépendances collectées récursivement dans un AST imbriqué, doublons dédupliqués (set)",
          {"a", "b", "c"}, deps)

    check("calculation=None -> ensemble vide (aucune exception)", set(), ds._get_dependencies(None))
    check("littéral qui n'est dans aucun nom connu -> ignoré", set(), ds._get_dependencies("42"))

    # Forme JSON string, comme réellement stockée en base (un unique json.dumps).
    calc_str = json.dumps({"function": "+", "arguments": ["a", "z_inconnu"]})
    check("forme JSON string : parsée puis parcourue, seul 'a' est un nom connu",
          {"a"}, ds._get_dependencies(calc_str))

    # String qui n'est PAS un JSON valide : json.loads échoue, capturé par le
    # `except Exception: return dependencies` -> ensemble vide, pas d'exception.
    check("string non-JSON valide -> ensemble vide (json.loads échoue, capturé)",
          set(), ds._get_dependencies("a+b"))


def test_data_splitter_resolve_statuses_chain():
    print("--- DataSplitter.resolve_statuses : FIXED / CALCULATED / propagation ---")

    input1 = ExcelElement(excel_simple_name="input_1", src=SourceType.INPUT, kind_id=1)
    indicator1 = ExcelElement(excel_simple_name="ind_1", src=SourceType.INDICATOR, kind_id=1)

    data_a = ExcelElement(excel_simple_name="data_A", src=SourceType.DATA, kind_id=1, calculation=None)
    data_b = ExcelElement(excel_simple_name="data_B", src=SourceType.DATA, kind_id=1,
                           calculation={"function": "+", "arguments": ["data_A", "1"]})
    data_c = ExcelElement(excel_simple_name="data_C", src=SourceType.DATA, kind_id=1,
                           calculation={"function": "+", "arguments": ["input_1", "2"]})
    data_d = ExcelElement(excel_simple_name="data_D", src=SourceType.DATA, kind_id=1,
                           calculation={"function": "+", "arguments": ["data_C", "3"]})
    data_e = ExcelElement(excel_simple_name="data_E", src=SourceType.DATA, kind_id=1,
                           calculation={"function": "+", "arguments": ["data_B", "data_D"]})
    # calculation encodée en JSON string (référence brute, comme _row() de
    # test_formula_tree_builder.py) plutôt qu'en dict, pour couvrir aussi
    # cette forme de stockage.
    data_f = ExcelElement(excel_simple_name="data_F", src=SourceType.DATA, kind_id=1,
                           calculation=json.dumps("ind_1"))

    splitter = DataSplitter(
        inputs=[input1],
        datas=[data_a, data_b, data_c, data_d, data_e, data_f],
        indicators=[indicator1],
    )

    check("aucune formule -> FIXED", ElementStatus.FIXED, splitter.status["data_A"])
    # Découverte à lire attentivement, contraire à l'intuition d'un "point
    # fixe" qui propagerait CALCULATED de proche en proche : une donnée qui ne
    # dépend QUE d'une autre donnée déjà FIXED reste elle-même FIXED (repli
    # dans le `else` du code, faute de has_input_dep/has_calculated_dep/
    # has_indicator_dep). C'est une propagation de CONSTANTES repliées, pas de
    # variabilité : seule une dépendance vers un input, un indicateur, ou une
    # donnée déjà CALCULATED fait basculer en CALCULATED.
    check("dépend uniquement d'une donnée FIXED -> reste FIXED (constante repliée, pas contagion en CALCULATED)",
          ElementStatus.FIXED, splitter.status["data_B"])
    check("dépend d'un input -> CALCULATED", ElementStatus.CALCULATED, splitter.status["data_C"])
    check("dépend d'une donnée déjà CALCULATED -> CALCULATED (propagation, cas symétrique de data_B)",
          ElementStatus.CALCULATED, splitter.status["data_D"])
    check("dépend d'un mélange FIXED + CALCULATED -> CALCULATED (une seule dépendance variable suffit)",
          ElementStatus.CALCULATED, splitter.status["data_E"])
    check("dépend d'un indicateur (jamais une constante de compilation) -> CALCULATED même seul",
          ElementStatus.CALCULATED, splitter.status["data_F"])

    check("get_fixed_datas() : A et B", {"data_A", "data_B"},
          {d.excel_simple_name for d in splitter.get_fixed_datas()})
    check("get_calculated_datas() : C, D, E, F", {"data_C", "data_D", "data_E", "data_F"},
          {d.excel_simple_name for d in splitter.get_calculated_datas()})
    check("get_unknown_datas() vide : tout a été résolu", [], splitter.get_unknown_datas())


def test_data_splitter_default_split():
    print("--- DataSplitter.get_calculated_default_datas / get_calculated_non_default_datas ---")
    input1 = ExcelElement(excel_simple_name="input_1", src=SourceType.INPUT, kind_id=1)
    default_data = ExcelElement(excel_simple_name="sheet_Defaults!A2", src=SourceType.DATA, kind_id=1,
                                 calculation={"function": "+", "arguments": ["input_1", "1"]})
    normal_data = ExcelElement(excel_simple_name="sheet_Data!B2", src=SourceType.DATA, kind_id=1,
                                calculation={"function": "+", "arguments": ["input_1", "2"]})
    splitter = DataSplitter(inputs=[input1], datas=[default_data, normal_data], indicators=[])

    check("les deux sont CALCULATED (dépendent d'un input)",
          {ElementStatus.CALCULATED},
          {splitter.status["sheet_Defaults!A2"], splitter.status["sheet_Data!B2"]})
    check("get_calculated_default_datas() : seulement celle nommée avec le motif 'Default'",
          ["sheet_Defaults!A2"], [d.excel_simple_name for d in splitter.get_calculated_default_datas()])
    check("get_calculated_non_default_datas() : seulement l'autre",
          ["sheet_Data!B2"], [d.excel_simple_name for d in splitter.get_calculated_non_default_datas()])


def test_data_splitter_cycle_raises():
    print("--- DataSplitter.resolve_statuses : cycle non couvert par l'algorithme -> ValueError ---")
    # Documentation : contrairement à formula_tree_builder.build_formula_tree
    # (qui coupe explicitement une boucle de calcul par un noeud cycle_ref,
    # cf. Excel/test_formula_tree_builder.py::test_cycle_guard),
    # DataSplitter.resolve_statuses() ne "casse" JAMAIS un cycle lui-même :
    # deux données qui ne dépendent QUE l'une de l'autre restent toutes deux
    # UNKNOWN. Découverte en relisant la boucle avec ce cas précis (pas de
    # troisième dépendance) : `changed` ne passe à True que quand une donnée
    # est réellement résolue -- ici AUCUNE ne l'est dès le premier passage
    # (chacune bloque sur `has_unknown_dep` à cause de l'autre) -- donc
    # `while changed and iteration < max_iterations` s'arrête dès la fin de CE
    # premier passage (iteration=1), pas après les 50 itérations. La
    # ValueError est levée juste après, parce que `unknown_datas` est non
    # vide -- max_iterations protège un cycle plus long qui progresserait
    # encore un peu à chaque passe, pas ce cas minimal à deux noeuds.
    data_x = ExcelElement(excel_simple_name="data_X", src=SourceType.DATA, kind_id=1,
                           calculation={"function": "+", "arguments": ["data_Y", "1"]})
    data_y = ExcelElement(excel_simple_name="data_Y", src=SourceType.DATA, kind_id=1,
                           calculation={"function": "+", "arguments": ["data_X", "1"]})

    error = None
    try:
        DataSplitter(inputs=[], datas=[data_x, data_y], indicators=[])
    except ValueError as e:
        error = e
    check("cycle à deux données sans autre dépendance -> ValueError levée depuis __init__",
          True, error is not None)
    if error is not None:
        message = str(error)
        check("le message cite les deux données non résolues", True,
              "data_X" in message and "data_Y" in message)
        check("le message mentionne explicitement 'circular'", True, "circular" in message)


# ═══════════════════════════════════════════════════════════════════════
# 9. Fonctions pures dupliquées des classes d'écriture (aucune n'accède à
#    self : appelées directement sur la classe, self=None)
# ═══════════════════════════════════════════════════════════════════════

def test_writer_adjust_row_number():
    print("--- _adjust_row_number (dupliquée à l'identique dans DatasDefaultWritter, "
          "DatasCalculatedWritter, IndicatorsWritter) ---")
    # Convention du module : une formule est TOUJOURS écrite en référence à la
    # ligne 2 (première ligne de données) ; _adjust_row_number(formule,
    # target_row) décale ensuite chaque référence non figée de
    # (target_row - 2), pour obtenir la formule telle qu'elle doit apparaître
    # à la ligne `target_row`.
    for cls in (DatasDefaultWritter, DatasCalculatedWritter, IndicatorsWritter):
        adjust = cls._adjust_row_number
        check(f"{cls.__name__} : référence locale décalée vers target_row",
              "=A5", adjust(None, "=A2", target_row=5))
        check(f"{cls.__name__} : référence figée par '$' sur la ligne -> jamais décalée",
              "=A$2", adjust(None, "=A$2", target_row=5))
        check(f"{cls.__name__} : référence qualifiée par une feuille -> feuille conservée, ligne décalée",
              "=Sheet1!B5", adjust(None, "=Sheet1!B2", target_row=5))
        check(f"{cls.__name__} : plage -> les deux bornes décalées indépendamment du même offset",
              "=A5:A7", adjust(None, "=A2:A4", target_row=5))


def test_writer_make_absolute():
    print("--- _make_absolute (dupliquée dans les 3 mêmes classes) ---")
    for cls in (DatasDefaultWritter, DatasCalculatedWritter, IndicatorsWritter):
        make_abs = cls._make_absolute
        check(f"{cls.__name__} : cellule qualifiée par une feuille -> colonne et ligne figées",
              "Sheet1!$B$2", make_abs(None, "Sheet1!B2"))
        check(f"{cls.__name__} : sans feuille ('!' absent) -> inchangé (branche non prise)",
              "B2", make_abs(None, "B2"))


def test_writer_extract_column_from_excel_ref():
    print("--- DatasDefaultWritter._extract_column_from_excel_ref ---")
    extract = DatasDefaultWritter._extract_column_from_excel_ref
    check("référence qualifiée par une feuille", "B", extract(None, "Sheet1!B2"))
    check("référence locale sans feuille", "C", extract(None, "C10"))
    check("colonne à deux lettres", "AA", extract(None, "Sheet1!AA5"))
    check("aucune lettre de colonne en tête -> chaîne vide (garde-fou re.match)",
          "", extract(None, "Sheet1!2B"))


def test_writer_col_num_to_letter_consistency():
    print("--- _col_num_to_letter (writers), cohérence croisée avec FormulaGenerator ---")
    for cls in (DatasDefaultWritter, DatasCalculatedWritter, IndicatorsWritter, DatasFixedWritter):
        method = cls._col_num_to_letter
        for n in [1, 26, 27, 52, 703]:
            check(f"{cls.__name__}._col_num_to_letter({n}) == FormulaGenerator._col_num_to_letters({n})",
                  FormulaGenerator._col_num_to_letters(n), method(None, n))

    check("DatasFixedWritter._letter_to_col_num cohérent avec FormulaGenerator._col_letters_to_num",
          FormulaGenerator._col_letters_to_num("AZ"), DatasFixedWritter._letter_to_col_num(None, "AZ"))


def test_datas_fixed_writter_pure_helpers():
    print("--- DatasFixedWritter : conversions et parsing purs (pas d'accès DB/Excel) ---")
    check("valeur méta entière -> int", 42, DatasFixedWritter._parse_meta_value(None, "42"))
    check("valeur méta décimale -> float", 3.14, DatasFixedWritter._parse_meta_value(None, "3.14"))
    check("valeur méta décimale ronde (5.0) -> repliée en int", 5, DatasFixedWritter._parse_meta_value(None, "5.0"))
    check("valeur méta non numérique -> chaîne inchangée", "abc", DatasFixedWritter._parse_meta_value(None, "abc"))
    check("valeur méta None -> chaîne vide", "", DatasFixedWritter._parse_meta_value(None, None))

    check("feuille extraite d'une référence qualifiée", "Sheet1",
          DatasFixedWritter._get_sheet_from_name(None, "Sheet1!A2"))
    check("référence sans feuille -> repli 'default_sheet'", "default_sheet",
          DatasFixedWritter._get_sheet_from_name(None, "A2"))

    check("col/ligne extraits d'une référence qualifiée", (1, 2),
          DatasFixedWritter._get_col_row_from_name(None, "Sheet1!A2"))
    check("col/ligne extraits sans feuille", (2, 10), DatasFixedWritter._get_col_row_from_name(None, "B10"))
    check("référence sans numéro de ligne -> (0, 0) (garde-fou)",
          (0, 0), DatasFixedWritter._get_col_row_from_name(None, "Sheet1!AB"))

    # _decode_json_recursive : décodage JSON répété jusqu'à obtenir une valeur
    # non-string (utile pour une calculation ayant subi plusieurs json.dumps
    # imbriqués, ou pour un littéral déjà "propre").
    check("chaîne simple non-JSON -> renvoyée telle quelle (le premier json.loads échoue)",
          "abc", DatasFixedWritter._decode_json_recursive(None, "abc"))
    check("un seul niveau de JSON (nombre) -> décodé une fois",
          5, DatasFixedWritter._decode_json_recursive(None, json.dumps(5)))
    check("JSON imbriqué deux fois (string contenant un JSON qui contient un JSON) -> décodé jusqu'au bout",
          5, DatasFixedWritter._decode_json_recursive(None, json.dumps(json.dumps(5))))
    check("valeur None -> chaîne vide", "", DatasFixedWritter._decode_json_recursive(None, None))


if __name__ == "__main__":
    test_col_letters_num_roundtrip()
    test_mapping_wiring()
    test_map_function_name()
    test_make_range_absolute()
    test_expand_range_cells()
    test_is_geometry_preserving_sheet()
    test_replace_single_cell_reference()
    test_replace_cell_references_ranges()
    test_build_formula_from_ast_operators()
    test_build_formula_from_ast_nested_and_ranges()
    test_convert_calculation_to_formula()

    test_excel_element_is_default()
    test_excel_element_hash_eq()

    test_data_splitter_get_dependencies()
    test_data_splitter_resolve_statuses_chain()
    test_data_splitter_default_split()
    test_data_splitter_cycle_raises()

    test_writer_adjust_row_number()
    test_writer_make_absolute()
    test_writer_extract_column_from_excel_ref()
    test_writer_col_num_to_letter_consistency()
    test_datas_fixed_writter_pure_helpers()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    else:
        print("✅ Tous les tests sont passés.")
