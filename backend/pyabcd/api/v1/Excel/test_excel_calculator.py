#!/usr/bin/env python3
"""
Tests du moteur d'interprétation Python de l'AST de formule (ExcelCalculator.py).

Cette classe est ARCHIVÉE depuis la bascule vers le compilateur SQL
(sql_compiler/, cf. commentaire d'en-tête d'ExcelCalculator.py) : elle n'est
plus le chemin de calcul principal de calculateForce, mais elle reste utilisée
pour (a) le repli automatique en cas d'erreur SQL (engine_switch.py) et (b)
l'import/ré-export Excel — elle ne peut donc pas être supprimée ni laissée
sans couverture.

`sql_compiler/test_sql_compiler.py` compare déjà empiriquement `excel_egual`
et les comparateurs (`excel_less`/`excel_sless`/`excel_more`/`excel_smore`) à
leur équivalent SQL — ces cas ne sont PAS refaits ici, seulement réutilisés
comme brique interne de VLOOKUP. UNE exception depuis le 2026-11-17 :
`test_comparaisons_valeur_absente`, parce que ce fichier-ci tourne sans base
et que la règle « une valeur absente vaut zéro » doit rester vérifiable sans
Postgres installé. Ce fichier couvre les méthodes `excel_*`
laissées de côté par ce comparatif : recherche (VLOOKUP/HLOOKUP/XLOOKUP),
RSQ, SUMPRODUCT, les agrégats (MEAN/SUM/MAX/MIN/DIFF/MULT/DIV) y compris leurs branches
« profondeur > 1 » (plages 2D, jamais exercées par test_sql_compiler.py), la
logique (AND/OR/NOT/IF), CONCAT, ABS/SQRT/POWER, et la boucle point-fixe de
`calculate()`.

Suit la convention du dépôt (script autonome, `check`/`check_close`/
`check_raises` accumulant dans `failures`, `sys.exit(1)` final) — cf.
`Excel/sql_compiler/test_sql_compiler.py`,
`endpoints/real_performances/test_rp_analysis_run.py`.

N'accède JAMAIS à la base de données : ExcelCalculator.py n'importe que `re`
et `json`, aucun bootstrap Django n'est nécessaire (contrairement à
test_sql_compiler.py, qui exécute du SQL réel). Toutes les valeurs d'entrée
sont des littéraux déjà résolus, construits à la main — jamais de référence
de cellule nécessitant une connexion DB (cf. test_formula_tree_builder.py,
même principe).

Exécution : `python test_excel_calculator.py` depuis ce dossier.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))

from pyabcd.api.v1.Excel.ExcelCalculator import ExcelCalculator  # noqa: E402

failures = []
calc = ExcelCalculator({}, {})  # instance « outil » réutilisée pour toutes les méthodes sans état


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def check_close(desc, expected, actual, tol=1e-9):
    if actual is None or abs(actual - expected) > tol:
        failures.append(f"{desc}: attendu {expected!r} (±{tol}), obtenu {actual!r}")


def check_raises(desc, exc_types, fn, *args, **kwargs):
    try:
        result = fn(*args, **kwargs)
    except exc_types:
        return
    except Exception as e:
        failures.append(f"{desc}: attendu {exc_types}, obtenu {type(e).__name__}: {e}")
        return
    failures.append(f"{desc}: attendu une exception {exc_types}, obtenu un résultat sans erreur : {result!r}")


# ─────────────────────────────────────────────────────────────────────────
# VLOOKUP
# ─────────────────────────────────────────────────────────────────────────
def test_vlookup():
    print("=== excel_vlookup ===")
    check("exact, colonne 2", "1", calc.excel_vlookup("Ecole", [["Ecole", "1"], ["Bureau", "2"]], 2))
    check("exact, colonne 3 (plusieurs colonnes de résultat)", "Primaire",
          calc.excel_vlookup("Ecole", [["Ecole", "1", "Primaire"], ["Bureau", "2", "Secondaire"]], 3))
    check("clé dupliquée : la première ligne gagne", "premier",
          calc.excel_vlookup("X", [["X", "premier"], ["X", "second"]], 2))
    check("table vide -> None", None, calc.excel_vlookup("X", [], 2))
    check("table_array invalide (pas une liste) -> None", None, calc.excel_vlookup("X", "pas une table", 2))

    # Repli 3 (20 premiers caractères) — propre à ce moteur Python, REMPLACÉ
    # côté SQL par une similarité pg_trgm (cf. commentaire test_sql_compiler.py
    # "VLOOKUP tentative 3"). Les deux chaînes partagent exactement les 20
    # premiers caractères ("Un texte assez long "), divergent ensuite : exact
    # et normalisé échouent tous les deux, seul le repli préfixe réussit.
    lookup = "Un texte assez long avec une fautte a la fin"
    table_cell = "Un texte assez long avec une phrase totalement differente"
    assert lookup[:20] == table_cell[:20], "prérequis du test cassé : les préfixes de 20 caractères divergent"
    check("repli préfixe 20 caractères (moteur Python, différent du SQL)", "1",
          calc.excel_vlookup(lookup, [[table_cell, "1"]], 2))

    # Aucune des 3 tentatives ne matche -> ValueError (pas None, pas de repli flou ici)
    check_raises("aucune correspondance (sous les 3 tentatives Python) -> ValueError", ValueError,
                 calc.excel_vlookup, "xyz123", [["Ecole primaire Jean Moulin", "1"]], 2)


# ─────────────────────────────────────────────────────────────────────────
# HLOOKUP
# ─────────────────────────────────────────────────────────────────────────
def test_hlookup():
    print("=== excel_hlookup ===")
    table = [["A", "B", "C"], ["1", "2", "3"], ["x", "y", "z"]]
    check("range_lookup=False, exact", "2", calc.excel_hlookup("B", table, 2, range_lookup=False))
    check("range_lookup=False, aucune correspondance -> None", None,
          calc.excel_hlookup("Z", table, 2, range_lookup=False))
    check("table vide -> None", None, calc.excel_hlookup("A", [], 1))

    # DÉCOUVERTE : en mode range_lookup=True (approché), la fonction renvoie
    # la colonne du PREMIER en-tête satisfaisant "<= lookup_value" rencontré en
    # parcourant de gauche à droite -- PAS la plus proche par valeurs
    # inférieures (comportement réel d'Excel HLOOKUP approché, qui suppose des
    # en-têtes croissants et cherche la plus grande <= lookup). Avec des
    # en-têtes croissants [1,5,10] et lookup=5, la colonne 0 (en-tête 1) est
    # retournée en premier puisque 1<=5 est déjà vrai, sans même regarder la
    # colonne 1 (en-tête 5, la correspondance exacte) : résultat = ligne 2,
    # colonne 0, PAS colonne 1.
    numeric_table = [[1, 5, 10], ["r1c1", "r1c2", "r1c3"]]
    check("range_lookup=True : renvoie le PREMIER <=, pas le plus proche (divergence documentée)",
          "r1c1", calc.excel_hlookup(5, numeric_table, 2, range_lookup=True))


# ─────────────────────────────────────────────────────────────────────────
# XLOOKUP
# ─────────────────────────────────────────────────────────────────────────
def test_xlookup():
    print("=== excel_xlookup ===")
    lookup_array = ["A", "B", "C"]
    return_array = ["1", "2", "3"]
    check("match_mode=0 exact, trouvé", "2",
          calc.excel_xlookup("B", lookup_array, return_array))

    # DÉCOUVERTE (bug réel) : quand la recherche linéaire (search_mode=1) ne
    # trouve AUCUNE correspondance, la boucle `for` se termine sans jamais
    # exécuter de `return` -- la fonction retombe donc sur un None IMPLICITE,
    # PAS sur `if_not_found` (qui n'est utilisé que par les deux gardes
    # précédentes : listes invalides, longueurs différentes). Le paramètre
    # if_not_found documenté est donc silencieusement ignoré dans le cas
    # d'usage le plus courant (aucune correspondance en recherche exacte).
    check("match_mode=0, non trouvé : if_not_found est IGNORÉ (bug réel, renvoie None)",
          None, calc.excel_xlookup("Z", lookup_array, return_array, if_not_found="N/A"))

    check("listes invalides -> if_not_found (ce garde-là fonctionne)", "défaut",
          calc.excel_xlookup("B", "pas une liste", return_array, if_not_found="défaut"))
    check("longueurs différentes -> if_not_found (ce garde-là fonctionne)", "défaut",
          calc.excel_xlookup("B", ["A", "B"], ["1", "2", "3"], if_not_found="défaut"))

    # search_mode != 1 : aucune branche ne traite ce cas -> None implicite,
    # même si une correspondance existerait et même avec if_not_found renseigné.
    check("search_mode != 1 : non géré -> None (if_not_found ignoré aussi)", None,
          calc.excel_xlookup("B", lookup_array, return_array, if_not_found="défaut", search_mode=-1))

    # match_mode=-1 (plus grand ou égal) : première valeur >= lookup rencontrée
    # en parcourant de haut en bas.
    check("match_mode=-1 (>=), première correspondance en descendant", "r2",
          calc.excel_xlookup(3, [1, 5, 10], ["r1", "r2", "r3"], match_mode=-1))

    # DÉCOUVERTE : même limite que HLOOKUP pour match_mode=1 (<=) -- renvoie la
    # PREMIÈRE valeur satisfaisant <=, pas la plus proche. Avec [1,5,10] et
    # lookup=7, la vraie "plus proche par valeurs inférieures" serait 5
    # (colonne 1), mais la fonction s'arrête dès la colonne 0 (1<=7).
    check("match_mode=1 (<=) : renvoie le PREMIER <=, pas le plus proche (divergence documentée)",
          "r1", calc.excel_xlookup(7, [1, 5, 10], ["r1", "r2", "r3"], match_mode=1))


# ─────────────────────────────────────────────────────────────────────────
# RSQ — R² de Pearson entre deux séries
# ─────────────────────────────────────────────────────────────────────────
def test_rsq():
    print("=== excel_rsq ===")
    # Corrélation parfaite : y = 2x exactement.
    xs = [1.0, 2.0, 3.0, 4.0, 5.0]
    ys = [2.0, 4.0, 6.0, 8.0, 10.0]
    check_close("RSQ corrélation parfaite -> r²=1.0", 1.0, calc.excel_rsq([ys, xs]))

    # Même construction que test_rp_analysis_run.py::test_regression_bruit_orthogonal_r2_non_unitaire :
    # ajustement parfait 0.8*x+50 perturbé par un résidu symétrique et
    # orthogonal aux écarts de x (Σr=0, Σ(r·écart_x)=0), pour garder un calcul
    # de r² exact et indépendant de l'algorithme testé.
    #   x̄=200 ; écarts x : -100,-50,0,50,100
    #   y = [131,168,212,248,291] (0.8x+50 + résidu [1,-2,2,-2,1])
    #   cov = Σ(x-x̄)(y-ȳ) = 7900+2100+0+1900+8100 = 20000
    #   var_x = Σ(x-x̄)² = 10000+2500+0+2500+10000 = 25000
    #   var_y = Σ(y-ȳ)² = 79²+42²+2²+38²+81² = 16014
    #   r² = cov²/(var_x·var_y) = 20000²/(25000·16014) = 400000000/400350000 = 8000/8007
    # Identité algébrique connue pour une régression linéaire simple : r²
    # (Pearson²) == R² (coefficient de détermination des moindres carrés) —
    # même valeur que le test de régression cité, dérivée ici indépendamment.
    x_orth = [100.0, 150.0, 200.0, 250.0, 300.0]
    y_orth = [131.0, 168.0, 212.0, 248.0, 291.0]
    check_close("RSQ résidu orthogonal -> r² = 8000/8007 (identité avec R² de régression)",
                8000.0 / 8007.0, calc.excel_rsq([y_orth, x_orth]), tol=1e-12)

    # Plages imbriquées (une ligne, plusieurs colonnes -- forme rendue par
    # interprete_value pour une plage 1×N, cf. kind 50 "Evaluation Occupation
    # v2" cité dans expression_compiler.py) : flatten() doit aplatir avant calcul.
    check_close("RSQ avec séries imbriquées (plage 1×N) -> flatten() correct",
                1.0, calc.excel_rsq([[ys], [xs]]))

    check_raises("RSQ variance nulle (x constant) -> Exception", Exception,
                 calc.excel_rsq, [[1.0, 2.0, 3.0], [5.0, 5.0, 5.0]])
    check_raises("RSQ longueurs différentes -> Exception", Exception,
                 calc.excel_rsq, [[1.0, 2.0, 3.0], [1.0, 2.0]])
    check_raises("RSQ un seul point (n=1 < 2) -> Exception", Exception,
                 calc.excel_rsq, [[1.0], [1.0]])


# ─────────────────────────────────────────────────────────────────────────
# SUMPRODUCT — somme des produits terme à terme
# ─────────────────────────────────────────────────────────────────────────
def test_sumproduct():
    print("=== excel_sumproduct ===")
    # Forme réelle du kind « IDF Inondation par débordement » (migration 0020) :
    # une ligne de cotations × une ligne de poids, servant de numérateur à une
    # moyenne pondérée. 1·10 + 2·20 + 3·30 = 140.
    check_close("deux séries plates : 1·10+2·20+3·30",
                140.0, calc.excel_sumproduct([[1, 2, 3], [10, 20, 30]]))

    # Forme telle qu'interprete_value la rend réellement pour une plage 1×N
    # (liste de lignes, chacune liste de colonnes) : flatten() doit aplatir
    # avant appariement, sans quoi les deux séries auraient une longueur de 1.
    check_close("deux plages 1×N imbriquées (forme interprete_value)",
                140.0, calc.excel_sumproduct([[[1, 2, 3]], [[10, 20, 30]]]))

    # Chaînes et virgule décimale : __to_float s'applique terme à terme, comme
    # partout ailleurs dans le moteur (0,5·4 + 2·3 = 8).
    check_close("chaînes avec virgule décimale converties terme à terme",
                8.0, calc.excel_sumproduct([["0,5", "2"], ["4", "3"]]))

    # Cellule vide -> 0 (et non un échec) : __to_float("") == 0.0, même
    # convention que SUM. Le terme correspondant disparaît de la somme.
    check_close("cellule vide traitée comme 0 (convention __to_float)",
                20.0, calc.excel_sumproduct([["", "2"], ["99", "10"]]))

    # Un seul argument : SUMPRODUCT dégénère en SUM (produit à un facteur).
    check_close("un seul tableau -> somme simple", 6.0, calc.excel_sumproduct([[1, 2, 3]]))

    # Trois tableaux : Excel en accepte jusqu'à 255. 1·1·2 + 2·2·2 = 10.
    check_close("trois tableaux appariés", 10.0,
                calc.excel_sumproduct([[1, 2], [1, 2], [2, 2]]))

    # Gardes. La longueur inégale DOIT lever (et non diffuser le scalaire) :
    # c'est la garde symétrique de celle du compilateur SQL
    # (_compile_sumproduct), pour que les deux moteurs refusent la même chose.
    check_raises("longueurs différentes -> Exception", Exception,
                 calc.excel_sumproduct, [[1, 2, 3], [1, 2]])
    check_raises("scalaire contre tableau (pas de diffusion) -> Exception", Exception,
                 calc.excel_sumproduct, [[1, 2, 3], 2])
    check_raises("aucun argument -> Exception", Exception, calc.excel_sumproduct, [])
    check_raises("valeur non numérique -> Exception (comme SUM)", Exception,
                 calc.excel_sumproduct, [["abc"], ["1"]])

    # Atteignable par le dispatch de __calculate (et non seulement en appel
    # direct de la méthode) : c'est ce qui manquait avant le 2026-10-08, une
    # formule SUMPRODUCT tombait sur « Fonction SUMPRODUCT à implémenter ».
    check_close("dispatch __calculate sur un AST SUMPRODUCT", 140.0,
                ExcelCalculator(
                    {"sheet!A1": 1, "sheet!B1": 2, "sheet!C1": 3,
                     "sheet!A2": 10, "sheet!B2": 20, "sheet!C2": 30}, {},
                )._ExcelCalculator__calculate(
                    {"function": "SUMPRODUCT", "arguments": ["sheet!A1:C1", "sheet!A2:C2"]}
                ))


# ─────────────────────────────────────────────────────────────────────────
# Agrégats : MEAN / SUM / MAX / MIN / DIFF / MULT / DIV
# ─────────────────────────────────────────────────────────────────────────
def test_aggregates_flat():
    print("=== agrégats, profondeur 1 (plage à plat) ===")
    check_close("SUM nominal, décimale virgule", 10.5, calc.excel_summ(["2,5", "3", "5"]))
    check_close("MULT nominal, décimale virgule", 10.0, calc.excel_mult(["2,5", "4"]))
    check_close("DIFF nominal", 12.0, calc.excel_diff(["20", "5", "3"]))
    check_close("MAX nominal", 7.0, calc.excel_max(["3", "7", "2"]))
    check_close("MIN nominal", 2.0, calc.excel_min(["3", "7", "2"]))

    # MEAN : une valeur convertie à EXACTEMENT 0 est exclue du calcul (cf.
    # commentaire expression_compiler.py::_compile_average, qui documente
    # fidèlement reproduire cette particularité) -- PAS le comportement réel
    # d'Excel MOYENNE (qui n'exclut que les cellules vides/texte, jamais un
    # vrai zéro numérique). total=4+6=10, count=2 -> 5.0 (le "0" ne compte pas).
    check_close("MEAN exclut les zéros exacts (divergence assumée vs Excel réel)",
                5.0, calc.excel_mean(["0", "4", "6"]))

    # DIV par zéro AU MILIEU d'une chaîne : ignoré silencieusement (valeur
    # inchangée), la division suivante s'applique quand même. Cas différent de
    # celui déjà comparé Python/SQL dans test_sql_compiler.py (un seul terme).
    check_close("DIV : zéro au milieu de la chaîne ignoré, suite appliquée",
                20.0, calc.excel_div(["100", "0", "5"]))

    # get_prof() sur une liste VIDE lève IndexError (value[0] sur []) AVANT
    # même d'atteindre la branche "if prof == 0: return ..." de chacune de ces
    # méthodes -- cette branche est donc du CODE MORT pour un appel direct
    # avec une liste vide (elle ne serait atteignable qu'avec une valeur
    # scalaire non-liste en entrée, jamais produit par __calculate). Découverte
    # notable : SUM() sans argument planterait avec ce moteur.
    check_raises("SUM([]) : get_prof([]) lève IndexError (branche prof==0 inatteignable)",
                 IndexError, calc.excel_summ, [])
    check_raises("AND([]) : même mécanisme -- la 'vacuité logique' documentée est inatteignable",
                 IndexError, calc.excel_and, [])


def test_aggregates_nested():
    print("=== agrégats, profondeur 2 (plage 2D imbriquée) ===")
    check_close("SUM imbriqué : somme des sommes de chaque sous-liste",
                10.0, calc.excel_summ([["1", "2"], ["3", "4"]]))
    check_close("MAX imbriqué : max des max de chaque sous-liste",
                9.0, calc.excel_max([["1", "9"], ["5", "2"]]))
    check_close("MIN imbriqué : min des min de chaque sous-liste",
                1.0, calc.excel_min([["4", "9"], ["1", "6"]]))
    check_close("MEAN imbriqué : moyenne des moyennes (1.5 et 4.0 -> 2.75)",
                2.75, calc.excel_mean([["1", "2"], ["3", "5"]]))

    # DÉCOUVERTE : en profondeur > 1, DIFF et DIV sont ASYMÉTRIQUES --
    # seul le PREMIER sous-groupe subit récursivement le même opérateur, les
    # suivants sont combinés via SUM (pour DIFF) ou MULT (pour DIV), jamais
    # DIFF/DIV eux-mêmes. Comportement réel du code, pas une supposition.
    #   DIFF([[10,2],[3,1]]) = excel_diff([10,2]) - excel_summ([3,1])
    #                        = (10-2) - (3+1) = 8 - 4 = 4.0
    check_close("DIFF imbriqué : 1er groupe en DIFF, les suivants SOUSTRAITS en SUM (asymétrie réelle)",
                4.0, calc.excel_diff([["10", "2"], ["3", "1"]]))
    #   DIV([[100,2],[5]]) = excel_div([100,2]) / excel_mult([5]) = 50.0 / 5.0 = 10.0
    check_close("DIV imbriqué : 1er groupe en DIV, les suivants DIVISENT en MULT (asymétrie réelle)",
                10.0, calc.excel_div([["100", "2"], ["5"]]))


# ─────────────────────────────────────────────────────────────────────────
# CONCAT / AND / OR / NOT / IF
# ─────────────────────────────────────────────────────────────────────────
def test_concat():
    print("=== excel_concat ===")
    check("concat texte simple", "ABC", calc.excel_concat(["A", "B", "C"]))
    check("concat avec valeur non-string convertie via str()", "A5B", calc.excel_concat(["A", 5, "B"]))
    check("concat imbriqué (profondeur 2)", "ABCD", calc.excel_concat([["A", "B"], ["C", "D"]]))


def test_logic():
    print("=== excel_and / excel_or / excel_not ===")
    check("AND(True,True) -> True", True, calc.excel_and([True, True]))
    check("AND(True,False) -> False", False, calc.excel_and([True, False]))
    check("OR(False,True) -> True", True, calc.excel_or([False, True]))
    check("OR(False,False) -> False", False, calc.excel_or([False, False]))
    check("AND imbriqué (profondeur 2)", False, calc.excel_and([[True, True], [True, False]]))
    check("OR imbriqué (profondeur 2)", True, calc.excel_or([[False, False], [False, True]]))
    check("NOT(True) -> False", False, calc.excel_not([True]))
    check("NOT(False) -> True", True, calc.excel_not([False]))
    check("NOT avec mauvais nombre d'arguments -> None (pas d'exception)", None, calc.excel_not([True, False]))
    check("NOT sans argument -> None", None, calc.excel_not([]))


def test_if_nested():
    print("=== excel_if (imbriqué) ===")
    # excel_if reçoit les ARGUMENTS BRUTS (AST, pas des valeurs déjà calculées)
    # et appelle lui-même __calculate sur la branche retenue -- reproduit ici
    # en construisant l'AST à la main (jamais de référence de cellule).
    true_branch_ast = {"function": "IF", "arguments": [
        {"function": "=", "arguments": ["1", "1"]}, "\"interne vrai\"", "\"interne faux\"",
    ]}
    outer_ast = [
        {"function": "=", "arguments": ["2", "2"]},  # condition externe vraie
        true_branch_ast,                              # branche "then" : IF imbriqué
        "\"externe faux\"",
    ]
    result = calc.excel_if(outer_ast)
    check("IF imbriqué : condition externe vraie -> évalue le IF interne -> 'interne vrai'",
          "interne vrai", result)

    outer_false_ast = [
        {"function": "=", "arguments": ["2", "3"]},  # condition externe fausse
        true_branch_ast,
        "\"externe faux\"",
    ]
    check("IF imbriqué : condition externe fausse -> branche 'else' directe",
          "externe faux", calc.excel_if(outer_false_ast))

    check_raises("IF avec profondeur != 1 (argument scalaire au lieu d'une liste d'AST) -> Exception",
                 Exception, calc.excel_if, [["1"], "\"a\"", "\"b\""])


# ─────────────────────────────────────────────────────────────────────────
# ABS / SQRT / POWER
# ─────────────────────────────────────────────────────────────────────────
def test_abs_sqrt_power():
    print("=== excel_abs / excel_sqrt / excel_power ===")
    check_close("ABS avec décimale virgule", 7.5, calc.excel_abs(["-7,5"]))
    check_raises("ABS mauvais nombre d'arguments -> Exception", Exception, calc.excel_abs, ["1", "2"])

    check_close("SQRT nominal", 4.0, calc.excel_sqrt(["16"]))
    check_raises("POWER argument non numérique -> ValueError", ValueError, calc.excel_power, ["abc", "2"])
    check_close("POWER nominal", 1024.0, calc.excel_power(["2", "10"]))

    # DÉCOUVERTE (bug réel) : pour un argument NÉGATIF passé en FLOAT/INT
    # direct, le message d'erreur est correct ("...négative"). Mais pour le
    # MÊME cas passé en STRING, le `except:` nu du bloc `else` du code source
    # AVALE le ValueError intentionnellement levé à l'intérieur du `try` et le
    # remplace par le message générique "...argument numérique" -- message
    # trompeur pour une valeur qui EST numériquement valide, juste négative.
    try:
        calc.excel_sqrt([-4])
        failures.append("SQRT(-4) (float) : aucune exception levée")
    except ValueError as e:
        check("SQRT(-4) (float) : message correct, mentionne 'négative'", True, "négative" in str(e))
    except Exception as e:
        failures.append(f"SQRT(-4) (float) : attendu ValueError, obtenu {type(e).__name__}")

    try:
        calc.excel_sqrt(["-4"])
        failures.append("SQRT('-4') (string) : aucune exception levée")
    except ValueError as e:
        check("SQRT('-4') (string) : message AVALÉ par le except nu -> 'numérique' au lieu de 'négative' (bug réel)",
              True, "numérique" in str(e))
    except Exception as e:
        failures.append(f"SQRT('-4') (string) : attendu ValueError, obtenu {type(e).__name__}")


def test_int_divergences():
    print("=== excel_int : divergences avec Excel réel ===")
    check("INT(7) nominal", 7, calc.excel_int(["7"]))
    # int() de Python TRONQUE vers zéro, Excel INT() ARRONDIT VERS LE BAS
    # (floor) : pour un négatif, les deux divergent. Excel réel : INT(-7.9) =
    # -8. Ce moteur, via Python int(-7.9) : -7. Divergence non corrigée ici,
    # simplement documentée par ce test (comportement RÉEL du code, pas une
    # supposition).
    check("INT(-7.9) : tronque vers zéro (-7), PAS floor Excel (-8) -- divergence documentée",
          -7, calc.excel_int([-7.9]))
    # Une STRING décimale fait carrément planter int() (ValueError), alors
    # qu'un FLOAT décimal (ci-dessus) fonctionne : int() ne parse pas "7.9".
    check_raises("INT('7.9') (string décimale) : int() plante -> ValueError (pas de troncature)",
                 ValueError, calc.excel_int, ["7.9"])


# ─────────────────────────────────────────────────────────────────────────
# Comparaisons d'ordre : une valeur absente vaut zéro
# ─────────────────────────────────────────────────────────────────────────
def test_comparaisons_valeur_absente():
    print("=== <, <=, >, >= : '' et None valent 0 (2026-11-17) ===")
    check("'' < '5' : 0 < 5", True, calc.excel_sless(["", "5"]))
    check("'5' < '' : 5 < 0 faux", False, calc.excel_sless(["5", ""]))
    check("'' <= '' : 0 <= 0", True, calc.excel_less(["", ""]))
    check("'' > '-1' : 0 > -1", True, calc.excel_smore(["", "-1"]))
    check("'' >= '0' : 0 >= 0", True, calc.excel_more(["", "0"]))
    # None ne plante plus en TypeError (None < 5). En pratique inatteignable
    # par calculate() -- __calculated() diffère la cellule tant qu'une de ses
    # références rend None -- mais le comparateur est aussi appelé en direct.
    check("None < '5' : 0 < 5", True, calc.excel_sless([None, "5"]))
    check("None >= None : 0 >= 0", True, calc.excel_more([None, None]))
    # Les nombres déjà typés et la virgule décimale restent admis, comme avant.
    check("'5,5' < '5.6' (virgule décimale)", True, calc.excel_sless(["5,5", "5.6"]))
    check("7 > 3 (floats déjà résolus)", True, calc.excel_smore([7, 3]))
    # Seul le VIDE devient zéro : un texte non numérique reste une erreur, lui
    # donner 0 inventerait un résultat.
    check_raises("'abc' < '5' lève toujours", Exception, calc.excel_sless, ["abc", "5"])
    check_raises("'5' >= 'abc' lève toujours", Exception, calc.excel_more, ["5", "abc"])
    # "=" est hors du changement : il ne tombait jamais en échec sur du
    # non-numérique (repli sur la comparaison texte), donc il n'était pas une
    # « comparaison posant problème ». Garde-fou contre un alignement
    # involontaire, qui changerait la valeur de vérité de formules existantes.
    check("'' = '0' reste faux (inchangé)", False, calc.excel_egual(["", "0"]))
    check("'' = '' reste vrai (inchangé)", True, calc.excel_egual(["", ""]))


# ─────────────────────────────────────────────────────────────────────────
# calculate() : boucle point-fixe sur l'AST complet
# ─────────────────────────────────────────────────────────────────────────
def test_calculate_end_to_end():
    print("=== calculate() : formule composée IF(SUM(A1,A2)>10, MEAN(A1,A2), 0) + dépendance en chaîne ===")
    # sheet!C1 = IF( SUM(A1,A2) > 10, MEAN(A1,A2), 0 )   avec A1=6, A2=8
    #   SUM(6,8)=14 > 10 -> vrai -> MEAN(6,8) = 7.0
    c1_ast = {
        "function": "IF",
        "arguments": [
            {"function": ">", "arguments": [
                {"function": "SUM", "arguments": ["sheet!A1", "sheet!A2"]},
                "10",
            ]},
            {"function": "MEAN", "arguments": ["sheet!A1", "sheet!A2"]},
            "0",
        ],
    }
    # sheet!D1 = SUM(C1, 1) -- dépend d'une cellule elle-même CALCULÉE (pas un
    # input), ce qui force la boucle point-fixe à faire plusieurs passes.
    d1_ast = {"function": "SUM", "arguments": ["sheet!C1", "1"]}

    # Ordre d'insertion D1 AVANT C1, délibérément : le for-loop de calculate()
    # visite les clés dans l'ordre d'insertion. En visitant D1 avant que C1 ne
    # soit calculée (dans la MÊME passe), D1 échoue sa première tentative
    # (dépendance manquante) et n'est résolue qu'à la passe suivante -- c'est
    # exactement ce que la boucle point-fixe (`while to_calculate`) sert à
    # rattraper, contrairement à un simple parcours topologique en une passe.
    inputs = {"sheet!A1": "6", "sheet!A2": "8"}
    calculations = {"sheet!D1": d1_ast, "sheet!C1": c1_ast}
    calc2 = ExcelCalculator(inputs, calculations)
    result = calc2.calculate()

    check_close("C1 = MEAN(6,8) = 7.0 (branche IF vraie)", 7.0, result["calculated_values"].get("sheet!C1"))
    check_close("D1 = SUM(C1,1) = 8.0, résolu à la passe suivante", 8.0, result["calculated_values"].get("sheet!D1"))
    check("aucun élément non calculé", [], result["not_calculated"])


def test_calculate_missing_dependency_report():
    print("=== calculate() : rapport de dépendance manquante (jamais résolue) ===")
    # sheet!E1 = SUM(sheet!Z9) où Z9 n'existe nulle part (ni input, ni calcul).
    # max_iter=5 borne le nombre de passes pour un test rapide et déterministe.
    calculations = {"sheet!E1": {"function": "SUM", "arguments": ["sheet!Z9"]}}
    calc3 = ExcelCalculator({}, calculations)
    result = calc3.calculate(max_iter=5)

    check("aucune valeur calculée (Z9 introuvable)", {}, result["calculated_values"])
    check("E1 rapporté comme dépendance manquante, avec le nom de la cellule absente",
          [{"element": "sheet!E1", "reason": "missing_dependencies", "missing_dependencies": ["sheet!Z9"]}],
          result["not_calculated"])


if __name__ == "__main__":
    test_vlookup()
    test_hlookup()
    test_xlookup()
    test_rsq()
    test_sumproduct()
    test_aggregates_flat()
    test_aggregates_nested()
    test_concat()
    test_logic()
    test_if_nested()
    test_abs_sqrt_power()
    test_int_divergences()
    test_comparaisons_valeur_absente()
    test_calculate_end_to_end()
    test_calculate_missing_dependency_report()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
