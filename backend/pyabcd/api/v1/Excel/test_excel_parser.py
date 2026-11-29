#!/usr/bin/env python3
"""
Test manuel du pipeline de PARSING pur des formules Excel : ExcelParser.py
(classe ExcelParseur), ExcelSimplifier.py et les parties pures de
ExcelReader.py.

Suit la convention du dépôt pour ce type de vérification ponctuelle : script
autonome avec assertions accumulées (cf. Excel/test_formula_tree_builder.py,
Excel/sql_compiler/test_sql_compiler.py, endpoints/values/test_value_resume.py)
plutôt qu'un framework de test qui n'est pas mis en place dans ce projet. Le
helper `check(desc, expected, actual)` est repris tel quel de
sql_compiler/test_sql_compiler.py.

Pas de bootstrap Django ici (contrairement à sql_compiler/test_sql_compiler.py) :
ExcelParser.py, ExcelSimplifier.py et ExcelReader.py n'importent ni Django, ni
`..Database.BDD` (vérifié en tête de chacun des trois fichiers avant d'écrire ce
test) — seul leur consommateur `formula_tree_builder.py` importe `database(...)`,
et ce n'est pas ce qui est testé ici.

Trois classes ont besoin d'un classeur (`wb`) pour être construites
(`ExcelParseur`, `ExcelReader`), mais la plupart des méthodes couvertes ici ne
déréférencent jamais `self.wb` (seules `parse()`/`parse_ligne2()` et les
lectures de cellules d'`ExcelReader` le font). Pour les tester en isolation,
on passe un objet factice (`wb=object()`) plutôt qu'un vrai classeur chargé
depuis un fichier. Quand un test a réellement besoin de cellules et de
formules (pipeline complet FR/EN, cas d'erreur réels, intégration
ExcelReader), on construit un classeur `openpyxl.Workbook()` EN MÉMOIRE, sans
jamais toucher le disque.

Exécution : `python test_excel_parser.py` depuis ce dossier (non lancé ici :
uniquement écrit et relu).
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))

from openpyxl import Workbook

from pyabcd.api.v1.Excel import ExcelParser as ExcelParserModule
from pyabcd.api.v1.Excel.ExcelParser import ExcelParseur
from pyabcd.api.v1.Excel.ExcelSimplifier import ExcelSimplifier
from pyabcd.api.v1.Excel.ExcelReader import ExcelReader
from pyabcd.api.v1.Excel.excel_import_errors import ExcelImportError

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def _new_parser():
    """ExcelParseur dont les méthodes de parsing pur (extract_references,
    parse_functions, handle_parentheses, build_tree) ne déréférencent jamais
    `self.wb` : un objet factice suffit, aucun classeur réel n'est requis."""
    return ExcelParseur(wb=object())


# ═══════════════════════════════════════════════════════════════════════
# 1. ExcelParser.ExcelParseur — méthodes de parsing prises isolément
# ═══════════════════════════════════════════════════════════════════════

def test_extract_references():
    print("--- ExcelParseur.extract_references ---")

    p = _new_parser()
    out = p.extract_references("A1+B2")
    check("cellules locales simples -> deux jetons indexés", "{0}+{1}", out)
    check("références brutes capturées telles quelles", ["A1", "B2"], p.references)

    p = _new_parser()
    out = p.extract_references("Sheet2!B3*2")
    check("référence qualifiée par une feuille distante", "{0}*{1}", out)
    check("le nom de feuille est conservé dans la référence brute", ["Sheet2!B3", "2"], p.references)

    p = _new_parser()
    out = p.extract_references("SUM(A1:A10)")
    check("une plage A1:A10 est capturée en un seul jeton (pas éclatée)", "SUM({0})", out)
    check("la plage brute est conservée telle quelle", ["A1:A10"], p.references)

    p = _new_parser()
    out = p.extract_references('A1&"abc"')
    check("littéral texte entre guillemets capturé avec ses guillemets", "{0}&{1}", out)
    check("le littéral texte garde ses guillemets dans la référence brute",
          ["A1", '"abc"'], p.references)

    p = _new_parser()
    out = p.extract_references("TRUE()&FALSE()")
    check("TRUE()/FALSE() sont d'abord réduits en TRUE/FALSE (avant tokenisation)",
          "{0}&{1}", out)
    check("littéraux booléens capturés sans parenthèses", ["TRUE", "FALSE"], p.references)

    p = _new_parser()
    out = p.extract_references("-5+A1")
    # Le nombre négatif en tête de formule est capturé en un seul jeton signé
    # par le motif dédié (neg_number_pattern) : le lookbehind exclut '-' juste
    # après un chiffre, `}`, `,`, `=`, `/`, `*`, `+`, `<`, `>`, `;` ou un
    # caractère de mot -- en tête de chaîne, il n'y a rien à exclure.
    check("nombre négatif en tête de formule capturé en un seul jeton signé",
          "{0}+{1}", out)
    check("le signe fait partie du littéral, ce n'est pas un opérateur binaire",
          ["-5", "A1"], p.references)


def test_parse_functions():
    print("--- ExcelParseur.parse_functions ---")

    # Fonction simple à deux arguments déjà réduits en jetons {n} (comme le
    # ferait extract_references) : simulé ici en pré-remplissant `references`.
    p = _new_parser()
    p.references = ["A1", "B2"]
    out = p.parse_functions("SUM({0},{1})")
    check("SUM({0},{1}) se réduit en un unique jeton", "{2}", out)
    check("le noeud fonction créé porte le bon nom et les bons index",
          {"function": "SUM", "arguments": [0, 1]}, p.references[2])

    # Fonctions imbriquées : func_pattern n'accepte que des arguments déjà
    # réduits en {n} bruts (séparés par des virgules) -- SUM(...) ne peut donc
    # matcher tant que son contenu n'est pas lui-même sous cette forme, ce qui
    # force MAX(...) (l'appel le plus interne) à se réduire en premier.
    p = _new_parser()
    p.references = ["A1", "B2", "0"]
    out = p.parse_functions("SUM(MAX({0},{1}),{2})")
    check("fonctions imbriquées entièrement réduites", "{4}", out)
    check("MAX (interne) résolu en premier, avec les indices [0,1]",
          {"function": "MAX", "arguments": [0, 1]}, p.references[3])
    check("SUM (externe) référence le résultat de MAX (idx 3) et {2}",
          {"function": "SUM", "arguments": [3, 2]}, p.references[4])

    # Priorité des opérateurs : la boucle de parse_functions essaie op_pattern1
    # (* / &) avant op_pattern2 (+ -) à chaque tour -- la multiplication doit
    # donc se réduire avant l'addition même si '+' apparaît en premier dans le
    # texte de la formule.
    p = _new_parser()
    p.references = ["A1", "B2", "C3"]
    out = p.parse_functions("{0}+{1}*{2}")
    check("l'expression complète se réduit en un seul jeton", "{4}", out)
    check("la multiplication (idx 1,2) est résolue avant l'addition",
          {"function": "*", "arguments": [1, 2]}, p.references[3])
    check("l'addition combine A1 (idx 0) et le résultat de la multiplication (idx 3)",
          {"function": "+", "arguments": [0, 3]}, p.references[4])

    # Moins unaire : priorité intermédiaire entre (* /) et (+ -), tel que
    # documenté dans le commentaire du code source lui-même.
    p = _new_parser()
    p.references = ["A1", "2", "B1"]
    out = p.parse_functions("{0}*-{1}+{2}")
    check("expression avec moins unaire entièrement réduite", "{5}", out)
    check("le moins unaire produit un noeud NEG sur l'opérande (idx 1)",
          {"function": "NEG", "arguments": [1]}, p.references[3])
    check("la multiplication utilise A1 (idx 0) et NEG(2) (idx 3)",
          {"function": "*", "arguments": [0, 3]}, p.references[4])
    check("l'addition combine la multiplication (idx 4) et B1 (idx 2)",
          {"function": "+", "arguments": [4, 2]}, p.references[5])

    # Normalisation FR -> EN au moment même de la reconnaissance de fonction
    # (_normalize_func est appelé dès que func_pattern matche).
    p = _new_parser()
    p.references = ["A1", "B2"]
    out = p.parse_functions("SOMME({0},{1})")
    check("SOMME (FR) est stocké sous son nom anglais SUM", "{2}", out)
    check("le noeud stocké porte déjà le nom normalisé",
          {"function": "SUM", "arguments": [0, 1]}, p.references[2])


def test_handle_parentheses():
    print("--- ExcelParseur.handle_parentheses ---")

    p = _new_parser()
    check("parenthèses entourant un jeton unique supprimées",
          "{0}", p.handle_parentheses("({0})"))

    p = _new_parser()
    # `formula.replace(",)", ")")` nettoie la virgule trainante avant même la
    # recherche de paren_pattern (cas d'un dernier argument omis, ex. IF(...,)).
    check("virgule trainante avant fermeture nettoyée avant la réduction",
          "{0}", p.handle_parentheses("({0},)"))

    p = _new_parser()
    # Un seul appel ne fait qu'un seul re.search (un seul niveau) : c'est la
    # boucle `while prev__formula != formula` de parse() qui épuise tous les
    # niveaux d'imbrication en rappelant handle_parentheses plusieurs fois.
    check("un seul appel ne réduit qu'un niveau de profondeur",
          "({0})", p.handle_parentheses("(({0}))"))

    p = _new_parser()
    twice = p.handle_parentheses(p.handle_parentheses("(({0}))"))
    check("un second appel réduit le niveau restant", "{0}", twice)

    p = _new_parser()
    check("aucune parenthèse à réduire -> formule inchangée",
          "{0}+{1}", p.handle_parentheses("{0}+{1}"))


def test_build_tree():
    print("--- ExcelParseur.build_tree ---")

    p = _new_parser()
    p.references = ["A1", "B2", {"function": "+", "arguments": [0, 1]}]
    check("fonction simple reconstruite avec ses arguments résolus",
          {"function": "+", "arguments": ["A1", "B2"]}, p.build_tree(2))

    p = _new_parser()
    p.references = [
        "A1", "B2",
        {"function": "+", "arguments": [0, 1]},
        "0",
        {"function": ">", "arguments": [2, 3]},
    ]
    check("arbre à deux niveaux (comparaison d'une somme) entièrement résolu",
          {"function": ">", "arguments": [{"function": "+", "arguments": ["A1", "B2"]}, "0"]},
          p.build_tree(4))

    # Littéral et référence de cellule bruts : renvoyés tels quels (branche else).
    p = _new_parser()
    p.references = ["A1", "3.14"]
    check("une référence de cellule brute est un noeud feuille", "A1", p.build_tree(0))
    check("un littéral numérique brut est un noeud feuille", "3.14", p.build_tree(1))

    # Indirection par entier : chemin défensif du code
    # (`elif isinstance(val, int): return self.build_tree(val)`), qui ne
    # devrait jamais être emprunté par le parsing normal (parse_functions et
    # extract_references ne placent jamais un int nu dans `references`, un
    # int n'apparaît que DANS la liste `arguments` d'un noeud dict). Testé
    # ici directement pour documenter ce que fait le code s'il l'était.
    p = _new_parser()
    p.references = ["A1", 0]
    check("une entrée entière dans `references` redirige vers l'index visé (chemin défensif)",
          "A1", p.build_tree(1))


def test_fr_to_en_dict():
    print("--- _FR_TO_EN et _normalize_func ---")
    # Entrées vérifiées par lecture directe du dictionnaire dans
    # ExcelParser.py, pas par supposition.
    check("SI -> IF", "IF", ExcelParserModule._FR_TO_EN["SI"])
    check("SOMME -> SUM", "SUM", ExcelParserModule._FR_TO_EN["SOMME"])
    check("RECHERCHEV -> VLOOKUP", "VLOOKUP", ExcelParserModule._FR_TO_EN["RECHERCHEV"])
    check("SIERREUR -> IFERROR", "IFERROR", ExcelParserModule._FR_TO_EN["SIERREUR"])
    check("MOYENNE -> AVERAGE", "AVERAGE", ExcelParserModule._FR_TO_EN["MOYENNE"])

    check("_normalize_func est insensible à la casse (entrée en minuscules)",
          "IF", ExcelParserModule._normalize_func("si"))
    check("_normalize_func laisse un nom déjà anglais inchangé",
          "SUM", ExcelParserModule._normalize_func("SUM"))
    check("_normalize_func laisse un nom inconnu de la table inchangé",
          "XYZFOO", ExcelParserModule._normalize_func("XYZFOO"))


# ═══════════════════════════════════════════════════════════════════════
# 2. ExcelParseur.parse() bout en bout — classeur openpyxl en mémoire
#    (nécessaire ici : parse() lit une vraie cellule via self.wb)
# ═══════════════════════════════════════════════════════════════════════

def test_fr_en_normalization_end_to_end():
    print("--- Formule FR vs EN : même arbre en sortie du pipeline complet ---")

    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws["A2"] = "=SI(A1>0,SOMME(B1:B3),0)"
    ws["A3"] = "=IF(A1>0,SUM(B1:B3),0)"
    parser = ExcelParseur(wb=wb)
    parser.parse("Sheet1", 1, 2)
    parser.parse("Sheet1", 1, 3)
    trees = parser.build_all_trees()

    expected = {
        "function": "IF",
        "arguments": [
            {"function": ">", "arguments": ["A1", "0"]},
            {"function": "SUM", "arguments": ["B1:B3"]},
            "0",
        ],
    }
    check("formule FR (SI/SOMME) produit l'arbre attendu", expected, trees["Sheet1!A2"])
    check("formule EN (IF/SUM) produit exactement le même arbre",
          trees["Sheet1!A2"], trees["Sheet1!A3"])

    wb2 = Workbook()
    ws2 = wb2.active
    ws2.title = "Sheet1"
    ws2["A2"] = "=SIERREUR(MOYENNE(A1:A5),0)"
    ws2["A3"] = "=IFERROR(AVERAGE(A1:A5),0)"
    parser2 = ExcelParseur(wb=wb2)
    parser2.parse("Sheet1", 1, 2)
    parser2.parse("Sheet1", 1, 3)
    trees2 = parser2.build_all_trees()

    expected2 = {
        "function": "IFERROR",
        "arguments": [
            {"function": "AVERAGE", "arguments": ["A1:A5"]},
            "0",
        ],
    }
    check("SIERREUR/MOYENNE (FR) produit l'arbre attendu", expected2, trees2["Sheet1!A2"])
    check("IFERROR/AVERAGE (EN) produit exactement le même arbre",
          trees2["Sheet1!A2"], trees2["Sheet1!A3"])


def test_parse_error_cases():
    print("--- Comportements d'erreur réels de parse() (observés, pas supposés) ---")

    # 1) Feuille référencée absente du classeur.
    wb = Workbook()
    wb.active.title = "Sheet1"
    parser = ExcelParseur(wb=wb)
    error = None
    try:
        parser.parse("Ghost", 1, 2)
    except ExcelImportError as e:
        error = e
    check("feuille absente lève ExcelImportError", True, error is not None)
    if error is not None:
        check("l'erreur porte le nom de la feuille manquante", "Ghost", error.sheet)
        check("le hint cite les feuilles réellement présentes dans le fichier",
              True, "Sheet1" in error.hint)

    # 2) Parenthèse non fermée : la formule ne se réduit jamais à un {n}
    #    unique -> parse() lève l'erreur de syntaxe non reconnue, avec l'état
    #    partiellement réduit dans le hint.
    wb2 = Workbook()
    wb2.active.title = "Sheet1"
    wb2.active["A2"] = "=SUM(A1"
    parser2 = ExcelParseur(wb=wb2)
    error2 = None
    try:
        parser2.parse("Sheet1", 1, 2)
    except ExcelImportError as e:
        error2 = e
    check("parenthèse non fermée lève ExcelImportError", True, error2 is not None)
    if error2 is not None:
        check("la formule d'origine (avec le '=') est conservée dans .formula",
              "=SUM(A1", error2.formula)
        check("le hint montre l'état partiellement réduit \"SUM({0}\"",
              True, "SUM({0}" in error2.hint)

    # 3) Référence malformée : une lettre de colonne seule, sans numéro de
    #    ligne, ne correspond à aucune alternative de token_pattern et reste
    #    donc telle quelle dans la formule -> jamais réduite à un {n} unique.
    wb3 = Workbook()
    wb3.active.title = "Sheet1"
    wb3.active["A2"] = "=A1+B"
    parser3 = ExcelParseur(wb=wb3)
    error3 = None
    try:
        parser3.parse("Sheet1", 1, 2)
    except ExcelImportError as e:
        error3 = e
    check("référence de colonne sans numéro de ligne lève ExcelImportError",
          True, error3 is not None)
    if error3 is not None:
        check("le hint montre l'état partiellement réduit \"{0}+B\"",
              True, "{0}+B" in error3.hint)


# ═══════════════════════════════════════════════════════════════════════
# 3. ExcelSimplifier
# ═══════════════════════════════════════════════════════════════════════

def test_simplifier_type_reference():
    print("--- ExcelSimplifier.type_reference ---")
    simp = ExcelSimplifier({})  # trees vide : simplify_arg() interne ne fait rien

    check("cellule locale simple", "locale", simp.type_reference("A1"))
    check("cellule locale avec $ figés", "locale", simp.type_reference("$A$1"))
    check("plage locale", "locale", simp.type_reference("A1:A10"))
    check("cellule distante (autre feuille)", "distante", simp.type_reference("Sheet2!B3"))
    check("plage distante", "distante", simp.type_reference("Sheet2!B3:B10"))
    check("littéral texte n'est pas une référence", None, simp.type_reference('"abc"'))
    check("nom de fonction seul n'est pas une référence", None, simp.type_reference("SUM"))
    # Découverte en lisant le code : la regex locale est `[A-Z]+` sans
    # re.IGNORECASE -> une référence écrite en minuscules n'est jamais
    # reconnue comme une référence (ni "locale" ni "distante").
    check("référence en minuscules NON reconnue (regex sensible à la casse)",
          None, simp.type_reference("a1"))


def test_simplifier_simplify_arg():
    print("--- ExcelSimplifier.simplify_arg / _simplify_arg ---")

    # Référence locale nue au premier niveau : préfixée par la feuille de la
    # cellule qui la contient (déduite de la clé de l'arbre elle-même).
    trees = {"Sheet1!A2": "B3"}
    simp = ExcelSimplifier(trees)
    check("référence locale nue préfixée par la feuille de la cellule courante",
          "Sheet1!B3", simp.trees["Sheet1!A2"])

    # Référence distante : le nom de feuille annoncé dans la référence est
    # conservé, seuls les '$' sont retirés.
    trees2 = {"Sheet1!A2": "Sheet2!$B$3"}
    simp2 = ExcelSimplifier(trees2)
    check("référence distante conservée, '$' retirés", "Sheet2!B3", simp2.trees["Sheet1!A2"])

    # Arbre de fonction : les deux formes se mélangent dans les arguments.
    trees3 = {"Sheet1!A2": {"function": "+", "arguments": ["B3", "Sheet2!$C$4"]}}
    simp3 = ExcelSimplifier(trees3)
    check("dans un noeud fonction, chaque argument est normalisé selon son propre type",
          {"function": "+", "arguments": ["Sheet1!B3", "Sheet2!C4"]},
          simp3.trees["Sheet1!A2"])

    # Un littéral (pas une référence du tout) n'est pas modifié.
    trees4 = {"Sheet1!A2": "0"}
    simp4 = ExcelSimplifier(trees4)
    check("un littéral numérique n'est pas confondu avec une référence",
          "0", simp4.trees["Sheet1!A2"])


def test_simplifier_fuse_args():
    print("--- ExcelSimplifier.fuse_args / _fuse_tree (fusion de plages) ---")
    print("    Note : fuse_args() n'est jamais appelé en production -- commenté dans")
    print("    __init__ (`#self.fuse_args()`) et aucun autre appelant trouvé dans le")
    print("    dépôt (grep) -- testé ici en l'invoquant explicitement.")

    # Cas 1 : une cellule incluse dans une grande plage est réécrite en
    # notation "<plage>[décalage_colonne:largeur][décalage_ligne:hauteur]"
    # relative à cette plage ; la grande plage elle-même reste inchangée.
    # A5 est en (col 1, ligne 5) ; la plage A1:A10 démarre en (col 1, ligne 1)
    # -> décalage colonne 0, décalage ligne 4, largeur 1, hauteur 1.
    trees = {"Sheet1!Z1": {"function": "SUM", "arguments": ["Sheet1!A1:A10", "Sheet1!A5"]}}
    simp = ExcelSimplifier(trees)
    fused = simp._fuse_tree(simp.trees["Sheet1!Z1"])
    check("la grande plage n'est pas altérée", "Sheet1!A1:A10", fused["arguments"][0])
    check("A5 (dans A1:A10) est réécrit relativement à la plage",
          "Sheet1!A1:A10[0:1][4:1]", fused["arguments"][1])

    # Cas 2 : deux plages disjointes (colonnes différentes) ne se touchent
    # pas -- aucune des deux ne contient l'autre -> pas de fusion.
    trees2 = {"Sheet1!Z1": {"function": "SUM", "arguments": ["Sheet1!A1:A5", "Sheet1!B1:B5"]}}
    simp2 = ExcelSimplifier(trees2)
    fused2 = simp2._fuse_tree(simp2.trees["Sheet1!Z1"])
    check("plages disjointes : première plage inchangée, pas de notation de décalage",
          "Sheet1!A1:A5", fused2["arguments"][0])
    check("plages disjointes : seconde plage inchangée elle aussi",
          "Sheet1!B1:B5", fused2["arguments"][1])

    # fuse_args() (méthode publique) applique _fuse_tree à tout self.trees.
    simp.fuse_args()
    check("fuse_args() met à jour self.trees avec le résultat de _fuse_tree",
          fused, simp.trees["Sheet1!Z1"])


# ═══════════════════════════════════════════════════════════════════════
# 4. ExcelReader — fonctions pures uniquement (aucun accès DB dans ce
#    fichier : ni `database(...)` ni import Django n'y apparaissent, à la
#    différence de son consommateur formula_tree_builder.py). Un objet
#    factice tient lieu de classeur pour les méthodes qui ne le lisent
#    jamais ; un vrai Workbook en mémoire est utilisé pour le test
#    d'intégration qui a besoin de cellules réelles.
# ═══════════════════════════════════════════════════════════════════════

def test_reader_range_to_cells():
    print("--- ExcelReader.range_to_cells (fonction pure : n'utilise jamais self) ---")
    reader = ExcelReader(wb=object())

    check("plage sans feuille (exemple de la docstring)",
          ["A1", "A2", "A3", "B1", "B2", "B3", "C1", "C2", "C3"],
          reader.range_to_cells("A1:C3"))

    check("plage qualifiée par une feuille : préfixe conservé sur chaque cellule",
          ["Sheet1!B2", "Sheet1!B3", "Sheet1!C2", "Sheet1!C3"],
          reader.range_to_cells("Sheet1!B2:C3"))

    check("référence à cellule unique (pas de ':') renvoyée telle quelle",
          ["A1"], reader.range_to_cells("A1"))

    check("cellule unique qualifiée par une feuille, renvoyée telle quelle (avec préfixe)",
          ["Sheet1!A1"], reader.range_to_cells("Sheet1!A1"))


def test_reader_type_and_parse_cell():
    print("--- ExcelReader.__type_reference / __parse_cell (privées, name-mangling) ---")
    reader = ExcelReader(wb=object())

    check("cellule locale", "cell_locale", reader._ExcelReader__type_reference("A1"))
    check("plage locale", "range_locale", reader._ExcelReader__type_reference("A1:A10"))
    check("cellule distante", "cell_distante", reader._ExcelReader__type_reference("Sheet2!B3"))
    check("plage distante", "range_distante", reader._ExcelReader__type_reference("Sheet2!B3:B10"))
    check("texte sans rapport n'est pas une référence", None,
          reader._ExcelReader__type_reference("bonjour"))

    check("découpage feuille/colonne/ligne d'une référence qualifiée",
          ("Sheet1", "B", 2), reader._ExcelReader__parse_cell("Sheet1!B2"))
    check("découpage d'une référence locale (feuille=None)",
          (None, "A", 1), reader._ExcelReader__parse_cell("A1"))


def test_reader_integration_pure_pipeline():
    print("--- ExcelReader : pipeline complet en mémoire (indicateur + input + résolution) ---")
    # Classeur à 3 feuilles, entièrement en mémoire (aucun fichier lu ni
    # écrit) : Ind (indicateurs), Inputs (entrées), Ref (types/aides).
    wb = Workbook()
    ind = wb.active
    ind.title = "Ind"
    ind["A1"] = "Surface totale"
    ind["A2"] = "=Inputs!A2+1"

    inputs_ws = wb.create_sheet("Inputs")
    inputs_ws["A1"] = "Surface"
    inputs_ws["A2"] = 10

    ref_ws = wb.create_sheet("Ref")
    ref_ws["A2"] = "number"
    ref_ws["A3"] = "Surface en m2"

    reader = ExcelReader(wb=wb)
    reader.add_indicators("Ind", 1, 2)
    reader.add_inputs("Inputs", 1, 2, "Ref", 2, 3)

    check("un seul indicateur détecté (colonne A)", 1, len(reader.indicators))
    check("nom de l'indicateur lu en ligne 1", "Surface totale", reader.indicators[0]["name"])
    check("clé de l'indicateur = feuille!cellule de la ligne de calcul",
          "Ind!A2", reader.indicators[0]["excel_simple_name"])
    check("formule de l'indicateur parsée puis simplifiée (référence Inputs!A2 qualifiée)",
          {"function": "+", "arguments": ["Inputs!A2", "1"]},
          reader.indicators[0]["calculation"])

    check("un seul input détecté", 1, len(reader.inputs))
    check("input enregistré avec type et aide lus sur la feuille Ref",
          {"excel_simple_name": "Inputs!A2", "name": "Surface", "type": "number", "help": "Surface en m2"},
          reader.inputs[0])

    reader.extand_all()
    check("toutes les références sont résolues (Inputs!A2 déjà connu) : aucune inconnue restante",
          [], reader.unknown)
    check("aucune donnée intermédiaire créée (rien à résoudre en plus)",
          [], reader.datas)


def test_reader_get_unknown_local_ref_guard():
    print("--- ExcelReader.get_unknown : garde-fou sur une référence locale non préfixée ---")
    print("    Chemin normalement inatteignable via le pipeline standard :")
    print("    ExcelSimplifier.simplify_arg préfixe systématiquement toute référence")
    print("    locale par sa feuille avant stockage (cf. test_simplifier_simplify_arg).")
    print("    Construit ici directement pour vérifier le comportement défensif du code.")

    reader = ExcelReader(wb=object())
    reader.indicators = [{
        "excel_simple_name": "Ind!A2",
        "name": "Indicateur test",
        "calculation": "B3",  # référence locale SANS préfixe de feuille
    }]
    error = None
    try:
        reader.get_unknown()
    except ExcelImportError as e:
        error = e
    check("une référence locale non qualifiée lève ExcelImportError", True, error is not None)
    if error is not None:
        check("feuille correctement déduite de excel_simple_name", "Ind", error.sheet)
        check("cellule correctement déduite de excel_simple_name", "A2", error.cell)


# ═══════════════════════════════════════════════════════════════════════
# 5. excel_import_errors.ExcelImportError — classe simple sans accès DB
# ═══════════════════════════════════════════════════════════════════════

def test_excel_import_error():
    print("--- ExcelImportError : construction et message formaté ---")

    e = ExcelImportError("Un souci est survenu.")
    check("message seul, sans contexte", "Un souci est survenu.", str(e))

    e2 = ExcelImportError("Formule invalide.", sheet="Ind", cell="A2", formula="=A1+",
                           hint="Corrigez la formule.")
    check("message complet avec feuille, cellule, formule et suggestion",
          "Formule invalide. (feuille : Ind!A2) Formule dans le fichier : '=A1+' "
          "Suggestion : Corrigez la formule.",
          str(e2))
    check("attributs exposés individuellement pour un traitement programmatique",
          ("Formule invalide.", "Ind", "A2", "=A1+", "Corrigez la formule."),
          (e2.message, e2.sheet, e2.cell, e2.formula, e2.hint))

    e3 = ExcelImportError("Cellule seule sans feuille.", cell="B3")
    check("cellule sans feuille : formatée seule entre parenthèses",
          "Cellule seule sans feuille. (cellule : B3)", str(e3))

    base = ExcelImportError("Erreur remontée.", cell="C4")
    enriched = base.with_context(sheet="Feuil1")
    check("with_context ajoute la feuille manquante sans écraser la cellule déjà connue",
          "Erreur remontée. (feuille : Feuil1!C4)", str(enriched))

    already_has_sheet = ExcelImportError("Déjà contextualisée.", sheet="Feuil2", cell="D5")
    kept = already_has_sheet.with_context(sheet="AutreFeuille")
    check("with_context ne remplace pas une feuille déjà connue", "Feuil2", kept.sheet)


if __name__ == "__main__":
    test_extract_references()
    test_parse_functions()
    test_handle_parentheses()
    test_build_tree()
    test_fr_to_en_dict()
    test_fr_en_normalization_end_to_end()
    test_parse_error_cases()

    test_simplifier_type_reference()
    test_simplifier_simplify_arg()
    test_simplifier_fuse_args()

    test_reader_range_to_cells()
    test_reader_type_and_parse_cell()
    test_reader_integration_pure_pipeline()
    test_reader_get_unknown_local_ref_guard()

    test_excel_import_error()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    else:
        print("✅ Tous les tests sont passés.")
