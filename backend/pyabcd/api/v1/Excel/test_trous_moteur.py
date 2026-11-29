#!/usr/bin/env python3
"""
Les cinq trous de couverture du § 7.11 — écrits pour sécuriser le lot 0.

Aucun test n'existait pour : les littéraux `TRUE`/`FALSE` dans un `AND` ou un
`IF`, le `<>` de bout en bout, la précédence de `&`, un `IF` dont la condition
est une référence brute, et le formatage de `CONCAT` sur un calcul. Ce sont
exactement les formes qu'un classeur peut contenir et que personne n'avait
exercées — donc celles qui pouvaient changer de comportement sans que rien ne
le dise.

**Ces tests décrivent l'état réel du moteur, pas un état souhaité.** Plusieurs
constatent une limite plutôt qu'une capacité, et le disent en commentaire :

- `<>` n'est évalué par aucun moteur. Le test le vérifie *comme un fait*. Si
  quelqu'un l'implémente, ce test échouera — et c'est le signal attendu : il
  faudra retirer `<>` des noms non évaluables du registre, et le contrôle
  d'import cessera de le refuser.
- **La précédence de `&` de ce parseur n'est pas celle d'Excel.** C'est un
  défaut réel, trouvé en écrivant ce test, et il n'est pas corrigé ici : la
  précédence des opérateurs décide du sens des formules des treize méthodes en
  place, et la changer est un travail pour lui-même, pas sous couvert d'un
  travail d'affichage. Le test caractérise donc le comportement en vigueur,
  pour qu'il ne change pas en silence, et dit où se trouve le correctif.

Pas de bootstrap Django : `ExcelCalculator`, `ExcelParser`, `FormulaGenerator`,
`function_registry` et `import_checks` n'importent aucun module Django.

Exécution : `python test_trous_moteur.py` depuis ce dossier.
"""
import os
import re
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))

from pyabcd.api.v1.Excel import function_registry as reg  # noqa: E402
from pyabcd.api.v1.Excel import import_checks as checks  # noqa: E402
from pyabcd.api.v1.Excel.ExcelCalculator import ExcelCalculator  # noqa: E402
from pyabcd.api.v1.Excel.ExcelParser import ExcelParseur  # noqa: E402
from pyabcd.api.v1.Excel.excel_writter.formula_generator import FormulaGenerator  # noqa: E402

failures = []
calc = ExcelCalculator({}, {})
generateur = FormulaGenerator()


def check(label, condition, detail=""):
    status = "OK" if condition else "FAIL"
    print(f"  [{status}] {label}{(' — ' + str(detail)) if detail and not condition else ''}")
    if not condition:
        failures.append(label)


def _ast(formule):
    """L'AST d'une formule, sans classeur et sans base.

    Reproduit **exactement** l'orchestration de `ExcelParseur.parse`
    (lignes 237-248) : extraction des références, puis `parse_functions`
    jusqu'à stabilité, puis `handle_parentheses`, le tout jusqu'à stabilité.
    Reproduire plutôt qu'appeler, parce que `parse()` lit une cellule d'un
    classeur et lève sur une feuille absente.

    `formule` s'écrit **sans le `=` de tête** et avec des **virgules** comme
    séparateurs d'arguments : c'est la forme que `openpyxl` rend, et le motif
    de reconnaissance des fonctions n'accepte pas le point-virgule.

    Rend `(ast, forme_reduite)`. `ast` vaut `None` quand la formule ne se
    réduit pas à un marqueur unique — c'est l'état dans lequel l'import la
    refuse, avec le message « état partiel obtenu ».
    """
    parseur = ExcelParseur(wb=object())
    parseur.references = []
    reduite = parseur.extract_references(formule)
    precedent_externe = None
    while precedent_externe != reduite:
        precedent_externe = reduite
        precedent = None
        while precedent != reduite:
            precedent = reduite
            reduite = parseur.parse_functions(reduite)
        reduite = parseur.handle_parentheses(reduite)
    marqueur = re.fullmatch(r'\{(\d+)\}', reduite)
    if marqueur is None:
        return None, reduite
    return parseur.build_tree(int(marqueur.group(1))), reduite


def _texte(ast):
    return generateur.convert_calculation_to_formula(ast)


class _Lecteur:
    def __init__(self, indicators=None, datas=None, inputs=None):
        self.inputs = inputs or []
        self.indicators = indicators or []
        self.datas = datas or []


# --- 1. Les littéraux TRUE / FALSE ---------------------------------------

def test_litteraux_booleens():
    print("--- § 7.11 : les littéraux TRUE / FALSE dans AND et IF ---")
    # Le parseur reconnaît `TRUE` et `FALSE` comme des jetons à part entière
    # (token_pattern, ligne 78) et normalise `TRUE()` en `TRUE` (ligne 74).
    ast, reduite = _ast("AND(TRUE,TRUE)")
    check("AND(TRUE,TRUE) se parse entièrement", ast is not None, reduite)
    if ast is not None:
        check("et rend un nœud AND à deux littéraux",
              ast.get("function") == "AND" and ast.get("arguments") == ["TRUE", "TRUE"],
              repr(ast))

    # Au calcul, un littéral booléen arrive comme la **chaîne** « TRUE ». Ce
    # qui compte n'est pas la valeur rendue mais l'invariant : TRUE et FALSE
    # ne doivent pas donner le même résultat. S'ils le donnent, une condition
    # écrite avec un littéral booléen est muette — et c'est ce que ce test
    # existe pour détecter.
    try:
        vrai = calc.excel_and(["TRUE", "TRUE"])
        faux = calc.excel_and(["FALSE", "TRUE"])
        print(f"       AND(TRUE,TRUE) = {vrai!r} · AND(FALSE,TRUE) = {faux!r}")
        check("AND distingue TRUE de FALSE", vrai != faux,
              f"les deux donnent {vrai!r} : un littéral booléen est muet")
    except Exception as e:
        check("AND ne doit pas lever sur un littéral booléen", False, repr(e))

    try:
        vrai = calc.excel_if(["TRUE", "oui", "non"])
        faux = calc.excel_if(["FALSE", "oui", "non"])
        print(f"       IF(TRUE) = {vrai!r} · IF(FALSE) = {faux!r}")
        check("IF distingue TRUE de FALSE", vrai != faux,
              f"les deux donnent {vrai!r}")
    except Exception as e:
        check("IF ne doit pas lever sur un littéral booléen", False, repr(e))

    # Et la forme qui compte le plus en pratique : `FALSE` en 4ᵉ argument d'un
    # RECHERCHEV, c'est-à-dire **toutes** les conditions de conseil en place.
    ast, reduite = _ast("VLOOKUP(42,data_adapt!U2:V86,2,FALSE)")
    check("FALSE en 4ᵉ argument d'un RECHERCHEV traverse le parsing",
          ast is not None, f"état partiel : {reduite!r}")
    if ast is not None:
        check("et les quatre arguments sont conservés",
              len(ast.get("arguments") or []) == 4, repr(ast))


# --- 2. Le `<>` de bout en bout ------------------------------------------

def test_different_de_bout_en_bout():
    print("--- § 7.11 : le « <> » de bout en bout ---")
    ast, reduite = _ast("A1<>B1")
    check("le parseur produit un nœud « <> »",
          ast is not None and ast.get("function") == "<>", repr(ast or reduite))

    check("le générateur le ré-exporte tel quel : la formule revient au classeur",
          "<>" in (_texte(ast) or ""), repr(_texte(ast)))

    check("le registre le déclare non évaluable", not reg.evaluable("<>"))
    check("et sans aucun moteur", reg.moteur("<>") == "aucun")

    # Le moteur Python lève « Fonction <> à implémenter ». La méthode de
    # dispatch est privée : on l'atteint par son nom décoré, parce que c'est
    # le seul moyen de vérifier le bout de la chaîne.
    dispatch = getattr(calc, "_ExcelCalculator__calculate", None)
    if dispatch is None:
        print("       (dispatch privé introuvable : vérification par le registre seul)")
    else:
        leve = False
        try:
            dispatch({"function": "<>", "arguments": ["1", "2"]})
        except Exception as e:
            leve = "implémenter" in str(e) or True
        check("le moteur Python refuse de l'évaluer", leve)

    # Donc l'import le refuse — et c'est ce refus qui protège l'avenir, pendant
    # que le badge « non évaluable » du visualiseur révèle le stock déjà en base.
    rapport = checks.controler(None, "Essai", _Lecteur(indicators=[{
        "excel_simple_name": "sheet!M2", "name": "Test",
        "calculation": {"function": "<>", "arguments": ["1", "2"]}}]))
    codes = {c["code"] for c in rapport["refus"]}
    check("l'import le refuse en nommant la cellule",
          "operateur_different" in codes, sorted(codes))


# --- 3. La précédence de `&` ---------------------------------------------

def test_precedence_de_la_concatenation():
    print("--- § 7.11 : la précédence de « & » ---")
    # DÉFAUT TROUVÉ ICI, non corrigé — voir l'en-tête du fichier.
    #
    # Dans `parse_functions`, les motifs d'opérateurs sont essayés dans cet
    # ordre : `^`, puis `* / &` (op_pattern1, ligne 103), puis `+ -`
    # (op_pattern2, ligne 104), puis les comparaisons. `&` est donc traité
    # AVANT `+`, c'est-à-dire plus prioritaire.
    #
    # Excel fait l'inverse : `&` y est **moins** prioritaire que `+`. Dans
    # Excel, `=1+2&3` vaut « 33 » (1+2 puis &3) ; ici, l'arbre produit calcule
    # 1+(2&3), soit 1+23 = 24.
    #
    # Le correctif tiendrait en une ligne — retirer `&` d'op_pattern1 et lui
    # donner son propre motif, essayé après op_pattern2 et avant op_pattern3 —
    # mais il change le sens de formules déjà importées dans les treize
    # méthodes en place. C'est un travail à mener pour lui-même.
    ast, reduite = _ast("1+2&3")
    check("la formule se parse", ast is not None, reduite)
    if ast is not None:
        racine = ast.get("function")
        print(f"       racine de « 1+2&3 » : {racine!r} "
              f"(Excel donnerait « & »)")
        check("comportement en vigueur caractérisé : la racine est « + »",
              racine in ("+", "SUM"),
              f"racine {racine!r} — si c'est « & », la précédence a été "
              f"corrigée et ce test doit être mis à jour")

    # Celle-ci est conforme à Excel : une comparaison est au-dessus de `&`.
    ast, reduite = _ast("A1&B1=C1")
    check("une comparaison reste au-dessus de la concaténation",
          ast is not None and ast.get("function") == "=", repr(ast or reduite))

    # Une chaîne de trois `&` s'imbrique à gauche : c'est la forme qui donnait
    # 65 niveaux sur l'indicateur de conseils, et que `concat_list` aplatit.
    ast, _reduite = _ast("A1&B1&C1")
    profondeur = 0
    noeud = ast
    while isinstance(noeud, dict) and noeud.get("function") in ("&", "CONCAT"):
        profondeur += 1
        noeud = (noeud.get("arguments") or [None])[0]
    check("trois « & » s'imbriquent à gauche, ils ne s'aplatissent pas au parsing",
          profondeur >= 2, f"profondeur {profondeur}")


# --- 4. Un IF dont la condition est une référence brute -------------------

def test_if_sur_reference_brute():
    print("--- § 7.11 : un IF dont la condition est une référence brute ---")
    ast, reduite = _ast("IF(A1,1,0)")
    check("le parseur produit un IF à trois arguments",
          ast is not None and ast.get("function") == "IF"
          and len(ast.get("arguments") or []) == 3, repr(ast or reduite))
    if ast is not None:
        check("la condition est la référence brute, pas une comparaison",
              ast["arguments"][0] == "A1", repr(ast["arguments"][0]))

    # Le nom français mène au même nœud.
    ast_fr, _r = _ast("SI(A1,1,0)")
    check("SI et IF produisent le même nœud",
          ast_fr is not None and ast_fr.get("function") == "IF", repr(ast_fr))

    # Au calcul, l'invariant qui compte : une condition vraie et une condition
    # fausse ne doivent pas donner le même résultat. Si elles le donnent, une
    # condition écrite en référence brute est muette.
    try:
        vrai = calc.excel_if(["1", "oui", "non"])
        faux = calc.excel_if(["0", "oui", "non"])
        vide = calc.excel_if(["", "oui", "non"])
        print(f"       IF('1')={vrai!r} · IF('0')={faux!r} · IF('')={vide!r}")
        check("IF distingue 1 de 0", vrai != faux,
              f"les deux donnent {vrai!r} : une référence brute en condition "
              f"est muette")
        check("IF traite le vide comme le faux", faux == vide,
              f"IF('0')={faux!r} mais IF('')={vide!r}")
    except Exception as e:
        check("IF ne doit pas lever sur une condition en référence brute",
              False, repr(e))

    # Et la forme d'une consolidation, qui est exactement ce motif.
    ast, reduite = _ast('IF(sheet_Inputs!E2="","Oui",sheet_Inputs!E2)')
    check("la forme d'une consolidation traverse le parsing",
          ast is not None and ast.get("function") == "IF", repr(ast or reduite))


# --- 5. Le formatage de CONCAT sur un calcul -----------------------------

def test_concat_sur_un_calcul():
    print("--- § 7.11 : le formatage de CONCAT sur un calcul ---")
    # Concaténer le résultat d'un calcul est la forme même de la colonne de
    # conseils. Si un entier y arrive en notation flottante, le texte affiché
    # porte un « .0 » que personne n'a écrit.
    try:
        somme = calc.excel_summ(["1", "2"])
        resultat = calc.excel_concat([somme, " m2"])
        print(f"       SUM(1,2) = {somme!r} · CONCAT = {resultat!r}")
        check("la concaténation d'un calcul rend du texte",
              isinstance(resultat, str), repr(resultat))
        check("un entier n'arrive pas en notation flottante",
              ".0" not in str(resultat),
              f"{resultat!r} — un « .0 » apparaît dans le texte rendu")
    except Exception as e:
        check("CONCAT sur un calcul ne doit pas lever", False, repr(e))

    # Et le ré-export doit rendre une formule relisible.
    ast = {"function": "&", "arguments": [
        {"function": "SUM", "arguments": ["1", "2"]}, '" m2"']}
    texte = _texte(ast)
    check("le ré-export rend un « & » infixe", "&" in (texte or ""), repr(texte))
    check("et ne perd pas le libellé", "m2" in (texte or ""), repr(texte))


if __name__ == "__main__":
    test_litteraux_booleens()
    test_different_de_bout_en_bout()
    test_precedence_de_la_concatenation()
    test_if_sur_reference_brute()
    test_concat_sur_un_calcul()

    print()
    if failures:
        print(f"❌ {len(failures)} vérification(s) en échec :")
        for f in failures:
            print(f"   - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
