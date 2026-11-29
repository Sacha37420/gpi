#!/usr/bin/env python3
"""
Test du constructeur d'arbre de formule (formula_tree_builder).

**Pourquoi un script autonome et pas pytest.** Le backend n'a aucun harnais de
test : les quatre fichiers `test_*.py` de ce dossier sont des scripts à
assertions, exécutés à la main. Le cahier des charges posait la question de les
porter ; porter ce fichier-ci seul aurait introduit une dépendance de test
qu'aucun autre fichier n'utilise, et dont personne ne saurait qu'il faut
l'installer. La convention du dépôt est donc conservée, et c'est un choix, pas
une négligence. (Le harnais existe côté passerelle, `.ai_wrapper`, qui a son
propre `pyproject.toml` et son pytest.)

N'accède **jamais** à la base : les trois seuls points d'entrée qui appellent
`database(...)` — `formula_tree_builder.load_tables`,
`formula_tree_builder.database` et `sheet_catalog.database` — sont remplacés
par des doubles construits en mémoire.

Exécution : `python test_formula_tree_builder.py` depuis ce dossier.
"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))

from pyabcd.api.v1.Excel import formula_tree_builder as ftb  # noqa: E402
from pyabcd.api.v1.Excel import sheet_catalog  # noqa: E402

KIND_ID = 1
failures = []


def _tables(inputs=None, datas=None, indicators=None):
    def _index(rows):
        return {r["excel_simple_name"]: r for r in (rows or [])}
    return {
        "inputs": _index(inputs),
        "datas": _index(datas),
        "indicators": _index(indicators),
    }


def _row(excel_simple_name, calculation=None, name=None, **extra):
    """Une ligne de table, comme elle viendrait de la base.

    `calculation` subit toujours un unique `json.dumps`, exactement comme
    `_save_calculation_data` : une string Python (référence de cellule,
    littéral) devient une string JSON entre guillemets, un dict devient un
    objet JSON. `excel_ref.parse_ast` applique le `json.loads` symétrique.
    """
    row = {"excel_simple_name": excel_simple_name, "name": name}
    row.update(extra)
    if calculation is not None:
        row["calculation"] = json.dumps(calculation, ensure_ascii=False)
    return row


class _FauxDB:
    """Un double de `database("metadatas")`, en mémoire."""

    def __init__(self, metadatas):
        self.metadatas = metadatas

    def get_rows_where(self, conditions):
        voulu = {c[0]: c[2] for c in conditions}
        sortie = []
        for m in self.metadatas:
            if any(m.get(cle) != valeur for cle, valeur in voulu.items()):
                continue
            sortie.append(m)
        return sortie

    def get_rows_from_attr(self, attr, valeur):
        return [m for m in self.metadatas if m.get(attr) == valeur]


def _build(calculation, tables, metadatas=None, racine="sheet!Z1"):
    metadatas = [dict(m, kind_id=KIND_ID) for m in (metadatas or [])]
    faux = _FauxDB(metadatas)

    orig_load = ftb.load_tables
    orig_db_ftb = ftb.database
    orig_db_cat = sheet_catalog.database
    ftb.load_tables = lambda kind_id: tables
    ftb.database = lambda *a, **k: faux
    sheet_catalog.database = lambda *a, **k: faux
    try:
        return ftb.build_formula_tree(KIND_ID, racine, calculation)
    finally:
        ftb.load_tables = orig_load
        ftb.database = orig_db_ftb
        sheet_catalog.database = orig_db_cat


def _meta(sheet, col, row, value):
    return {"sheet": sheet, "col": col, "row": row, "value": value}


def check(label, condition):
    status = "OK" if condition else "FAIL"
    print(f"  [{status}] {label}")
    if not condition:
        failures.append(label)


# ---------------------------------------------------------------------------

def test_constante_et_input():
    print("--- Formule simple (constante + input) ---")
    tables = _tables(inputs=[_row("sheet!A1", name="Surface chauffée",
                                  help="en m²", type="float")])
    doc = _build({"function": "+", "arguments": ["sheet!A1", "2"]}, tables)
    tree = doc["root"]
    check("root est une fonction '+'",
          tree["node_type"] == "function" and tree["function_name"] == "+")
    check("'+' est reconnu comme opérateur", tree["operateur"] is True)
    check("'+' est évaluable en SQL",
          tree["evaluable"] is True and tree["moteur"] == "sql")
    entree = tree["arguments"][0]
    check("l'input est résolu avec son nom", entree["node_type"] == "input"
          and entree["name"] == "Surface chauffée")
    # `simplify()` ne garde que les lettres a-z : les accents tombent, les
    # espaces aussi. « Surface chauffée » devient « surfacechauffe ».
    check("l'input porte sa colonne SQL, calculée par le backend",
          entree["column"] == "surfacechauffe")
    check("l'input porte son aide — c'est là que vit l'unité",
          entree["help"] == "en m²")
    check("l'input porte feuille, ligne et colonne",
          entree["sheet"] == "sheet" and entree["row"] == 1 and entree["col"] == 1)
    check("le second argument est une constante",
          tree["arguments"][1] == {"node_type": "constant", "value": "2"})


def test_fonction_non_evaluable():
    print("--- Fonction non évaluable et repli Python, annoncés sur le nœud ---")
    tables = _tables()
    doc = _build({"function": "<>", "arguments": ["1", "2"]}, tables)
    check("'<>' est signalé non évaluable",
          doc["root"]["evaluable"] is False and doc["root"]["moteur"] == "aucun")

    doc = _build({"function": "OR", "arguments": ["1", "2"]}, tables)
    check("'OR' est évaluable mais seulement en Python",
          doc["root"]["evaluable"] is True and doc["root"]["moteur"] == "python")

    doc = _build({"function": "ROUND", "arguments": ["1", "2"]}, tables)
    check("'ROUND' est traduite à l'import mais évaluée par personne",
          doc["root"]["evaluable"] is False)


def test_defs_et_repeat_ref():
    print("--- Une cellule nommée n'est développée qu'une fois ---")
    tables = _tables(
        datas=[
            _row("sheet!B1", calculation={"function": "+",
                                          "arguments": ["sheet!C1", "1"]}),
            _row("sheet!C1", calculation="5"),
        ],
    )
    doc = _build({"function": "SUM", "arguments": ["sheet!B1", "sheet!B1"]}, tables,
                 metadatas=[_meta("sheet", 2, 0, None)])
    args = doc["root"]["arguments"]
    check("la première occurrence est un renvoi 'ref'",
          args[0]["node_type"] == "ref" and args[0]["excel_simple_name"] == "sheet!B1")
    check("la seconde occurrence est un 'repeat_ref'",
          args[1]["node_type"] == "repeat_ref")
    check("B1 est développée une seule fois, dans defs", "sheet!B1" in doc["defs"])
    check("C1 aussi, atteinte depuis B1", "sheet!C1" in doc["defs"])
    check("defs ne contient que les deux cellules", len(doc["defs"]) == 2)
    inner = doc["defs"]["sheet!B1"]["formula"]
    check("la formule de B1 est la fonction '+'",
          inner["node_type"] == "function" and inner["function_name"] == "+")
    check("C1 est un renvoi depuis B1, pas une copie",
          inner["arguments"][0]["node_type"] == "ref")
    check("les nœuds data portent feuille, ligne, colonne",
          doc["defs"]["sheet!B1"]["sheet"] == "sheet"
          and doc["defs"]["sheet!B1"]["row"] == 1
          and doc["defs"]["sheet!B1"]["col"] == 2)


def test_nom_de_data_depuis_metadatas():
    print("--- Le nom d'une variable intermédiaire est lu au-dessus d'elle ---")
    tables = _tables(datas=[_row("sheet!B2", calculation="5")])
    doc = _build("sheet!B2", tables,
                 metadatas=[_meta("sheet", 2, 1, "Total intermédiaire")])
    check("le nom vient de la cellule d'en-tête",
          doc["defs"]["sheet!B2"]["name"] == "Total intermédiaire")

    doc = _build("sheet!B2", _tables(datas=[_row("sheet!B2", calculation="5")]))
    check("sans en-tête, le nom reste nul — jamais inventé",
          doc["defs"]["sheet!B2"]["name"] is None)


def test_concat_list_aplatit_avant_la_profondeur():
    print("--- Lot 0 : une chaîne de 66 '&' ne se tronque plus ---")
    # Concaténation imbriquée à gauche, comme Excel l'écrit : 65 niveaux.
    ast = "c0"
    for i in range(1, 66):
        ast = {"function": "&", "arguments": [ast, f"c{i}"]}
    doc = _build(ast, _tables())
    root = doc["root"]
    check("la chaîne devient un unique concat_list",
          root["node_type"] == "concat_list")
    check("elle porte ses 66 éléments, dans l'ordre",
          len(root["items"]) == 66
          and root["items"][0] == {"node_type": "constant", "value": "c0"}
          and root["items"][65] == {"node_type": "constant", "value": "c65"})
    check("rien n'est tronqué — c'est le critère de fin du lot 0",
          doc["depth_limited"]["reached"] is False)
    check("aucun nœud 'truncated' dans l'arbre",
          "truncated" not in json.dumps(doc))


def test_profondeur_bornee():
    print("--- La profondeur d'expression reste bornée ---")
    ast = "0"
    for _ in range(ftb.MAX_DEPTH + 5):
        ast = {"function": "+", "arguments": [ast, "1"]}
    doc = _build(ast, _tables())
    check("une expression trop profonde est tronquée",
          doc["depth_limited"]["reached"] is True)
    check("et le nombre de nœuds est rendu", doc["node_count"] > 0)


def test_plage_devient_catalogue():
    print("--- Lot 0 : une plage ne porte plus son contenu ---")
    # Colonnes 21 et 22 dans `datas` (citées par la formule), colonnes 1 et 2
    # dans `metadatas` (rubriques que plus aucune formule ne cite).
    datas = [
        _row("data_adapt!U2", calculation="42"),
        _row("data_adapt!V2", calculation="<div>fiche 42</div>"),
        _row("data_adapt!U3", calculation="43"),
        _row("data_adapt!V3", calculation="<div>fiche 43</div>"),
    ]
    metadatas = [
        _meta("data_adapt", 1, 1, "Temporalité"),
        _meta("data_adapt", 2, 1, "Difficulté"),
        _meta("data_adapt", 1, 2, "Court terme"),
        _meta("data_adapt", 2, 2, "Moyenne"),
        _meta("data_adapt", 1, 3, "Long terme"),
        _meta("data_adapt", 2, 3, "Forte"),
    ]
    ast = {"function": "VLOOKUP",
           "arguments": ["42", "data_adapt!U2:V3", "2", "FALSE"]}
    doc = _build(ast, _tables(datas=datas), metadatas=metadatas)
    plage = doc["root"]["arguments"][1]
    check("la plage nomme un catalogue", plage["node_type"] == "range"
          and plage["catalog"] == "data_adapt")
    check("la plage ne porte plus 'cells'", "cells" not in plage)
    check("elle garde ses dimensions pour l'affichage",
          plage["n_rows"] == 2 and plage["n_cols"] == 2)

    catalogue = doc["catalogs"]["data_adapt"]
    check("le catalogue est servi une seule fois", len(doc["catalogs"]) == 1)
    check("le catalogue porte les 4 colonnes, pas seulement les 2 citées",
          catalogue["cols"] == [1, 2, 21, 22])
    check("les en-têtes de rubrique sont servis — ce qui les ressuscite",
          catalogue["headers"][0] == "Temporalité"
          and catalogue["headers"][1] == "Difficulté")
    check("les rubriques de metadatas et les colonnes de datas sont réunies",
          catalogue["rows"][0]["cells"] == ["Court terme", "Moyenne", "42",
                                            "<div>fiche 42</div>"])
    check("le catalogue n'est pas tronqué", catalogue["truncated"] is False)


def test_plage_repetee_ne_se_repete_pas():
    print("--- La même plage citée deux fois ne coûte qu'une occurrence ---")
    datas = [_row("data_adapt!U2", calculation="42")]
    ast = {"function": "SUM", "arguments": [
        {"function": "VLOOKUP", "arguments": ["42", "data_adapt!U2:U2", "1", "FALSE"]},
        {"function": "VLOOKUP", "arguments": ["43", "data_adapt!U2:U2", "1", "FALSE"]},
    ]}
    doc = _build(ast, _tables(datas=datas))
    check("un seul catalogue malgré deux citations", len(doc["catalogs"]) == 1)
    check("les deux références sont consignées",
          len(doc["catalogs"]["data_adapt"]["refs"]) == 1)


def test_cycle_distinct_de_repetition():
    print("--- Une boucle n'est pas une répétition ---")
    tables = _tables(datas=[
        _row("sheet!D1", calculation="sheet!D2"),
        _row("sheet!D2", calculation="sheet!D1"),
    ])
    doc = _build("sheet!D1", tables)
    check("D1 est un renvoi", doc["root"]["node_type"] == "ref")
    retour = doc["defs"]["sheet!D2"]["formula"]
    check("le retour vers D1 est coupé par un cycle_ref",
          retour["node_type"] == "cycle_ref"
          and retour["excel_simple_name"] == "sheet!D1")
    check("le cycle est signalé à la racine", "sheet!D1" in doc["cycles"])


def test_consolidation_par_adresse():
    print("--- D3/D4 : la consolidation s'établit par l'adresse ---")
    tables = _tables(
        inputs=[_row("sheet_Inputs!H2", name="Hauteur sous plafond",
                     type="float")],
        datas=[_row("sheet_Validation!H2", calculation={
            "function": "IF",
            "arguments": [
                {"function": "=", "arguments": ["sheet_Inputs!H2", ""]},
                "2,70",
                "sheet_Inputs!H2",
            ],
        })],
    )
    doc = _build("sheet_Validation!H2", tables)
    noeud = doc["defs"]["sheet_Validation!H2"]
    check("la cellule de validation est un nœud consolidation",
          noeud["node_type"] == "consolidation")
    check("elle est appariée à l'input de même lettre et même ligne",
          noeud["input_ref"] == "sheet_Inputs!H2"
          and noeud["input_name"] == "Hauteur sous plafond")
    check("elle porte la colonne SQL de l'input",
          noeud["column"] == "hauteursousplafond")
    check("deux cas sont reconnus", noeud["cas"] is not None and len(noeud["cas"]) == 2)
    check("le premier cas est un repli", noeud["cas"][0]["genre"] == "repli")
    check("le dernier cas est un passage", noeud["cas"][1]["genre"] == "passage")
    check("la valeur de repli est nommée", noeud["repli"] == "2,70")
    check("la formule brute n'est pas dupliquée quand les cas sont reconnus",
          "formula" not in noeud)


def test_consolidation_trois_mecanismes():
    print("--- Une consolidation peut empiler réécriture, repli et passage ---")
    tables = _tables(
        inputs=[_row("sheet_Inputs!S2", name="Revêtement de cour",
                     type="Mixte\\Enrobé\\Artificialisée claire")],
        datas=[
            _row("sheet_Data!S4", calculation="Enrobé"),
            _row("sheet_Validation!S2", calculation={
                "function": "IF",
                "arguments": [
                    {"function": "=", "arguments": ["sheet_Inputs!S2", "Mixte"]},
                    "Artificialisée claire",
                    {"function": "IF", "arguments": [
                        {"function": "=", "arguments": ["sheet_Inputs!S2", ""]},
                        "sheet_Data!S4",
                        "sheet_Inputs!S2",
                    ]},
                ],
            }),
        ],
    )
    doc = _build("sheet_Validation!S2", tables)
    noeud = doc["defs"]["sheet_Validation!S2"]
    genres = [c["genre"] for c in noeud["cas"]]
    check("les trois genres sont déduits dans l'ordre",
          genres == ["reecriture", "repli", "passage"])
    check("la réécriture est nommée",
          noeud["reecritures"] == [{"de": "Mixte", "vers": "Artificialisée claire"}])
    check("le repli calculé n'est pas inventé en littéral", noeud["repli"] is None)


def test_consolidation_non_reconnue():
    print("--- Une règle non reconnue se dit, elle ne s'invente pas ---")
    tables = _tables(
        inputs=[_row("sheet_Inputs!K2", name="Usage", type="A\\B")],
        datas=[
            _row("sheet_Inputs!L2", calculation="x"),
            _row("sheet_Validation!K2", calculation={
                "function": "IF",
                "arguments": [
                    # Condition sur une AUTRE cellule que le sujet.
                    {"function": "=", "arguments": ["sheet_Inputs!L2", "A"]},
                    "1",
                    "sheet_Inputs!K2",
                ],
            }),
        ],
    )
    doc = _build("sheet_Validation!K2", tables)
    noeud = doc["defs"]["sheet_Validation!K2"]
    check("le nœud reste une consolidation — l'appariement ne peut pas échouer",
          noeud["node_type"] == "consolidation")
    check("mais les cas ne sont pas inventés", noeud["cas"] is None)
    check("le nombre de règles est annoncé", noeud["n_regles"] == 1)
    check("la formule brute reste disponible pour l'affichage",
          "formula" in noeud)


def test_consolidation_sans_input_apparie():
    print("--- Une cellule de validation sans input en face reste une data ---")
    tables = _tables(datas=[_row("sheet_Validation!Z9", calculation="1")])
    doc = _build("sheet_Validation!Z9", tables)
    check("faute d'appariement, c'est une data ordinaire",
          doc["defs"]["sheet_Validation!Z9"]["node_type"] == "data")


def test_indicateur_reference_indicateur():
    print("--- Indicateur référençant un autre indicateur ---")
    tables = _tables(indicators=[
        _row("sheet!E1", calculation="1", name="Indicateur A"),
        _row("sheet!F1", calculation="2", name="Indicateur B"),
    ])
    calculation = {
        "function": "IF",
        "arguments": [
            {"function": "=", "arguments": ["sheet!E1",
                                            {"function": "NEG", "arguments": ["1"]}]},
            {"function": "NEG", "arguments": ["1"]},
            "sheet!F1",
        ],
    }
    doc = _build(calculation, tables)
    check("root est la fonction IF", doc["root"]["function_name"] == "IF")
    e1 = doc["root"]["arguments"][0]["arguments"][0]
    check("E1 est un renvoi vers un indicateur",
          e1["node_type"] == "ref" and e1["ref_type"] == "indicator"
          and e1["name"] == "Indicateur A")
    check("les deux indicateurs sont dans defs",
          set(doc["defs"]) == {"sheet!E1", "sheet!F1"})
    check("un indicateur porte sa colonne SQL",
          doc["defs"]["sheet!E1"]["column"] == "indicateura")


def test_reference_non_resolue():
    print("--- Une cellule jamais résolue à l'import est dite comme telle ---")
    doc = _build("sheet!Q9", _tables())
    check("elle n'est pas déguisée en donnée",
          doc["root"]["node_type"] == "unresolved_ref")


if __name__ == "__main__":
    test_constante_et_input()
    test_fonction_non_evaluable()
    test_defs_et_repeat_ref()
    test_nom_de_data_depuis_metadatas()
    test_concat_list_aplatit_avant_la_profondeur()
    test_profondeur_bornee()
    test_plage_devient_catalogue()
    test_plage_repetee_ne_se_repete_pas()
    test_cycle_distinct_de_repetition()
    test_consolidation_par_adresse()
    test_consolidation_trois_mecanismes()
    test_consolidation_non_reconnue()
    test_consolidation_sans_input_apparie()
    test_indicateur_reference_indicateur()
    test_reference_non_resolue()

    print()
    if failures:
        print(f"❌ {len(failures)} vérification(s) en échec : {failures}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
