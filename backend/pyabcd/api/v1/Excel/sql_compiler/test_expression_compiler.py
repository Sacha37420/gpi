#!/usr/bin/env python3
"""
Tests PURS du compilateur d'expressions AST JSON -> SQL (expression_compiler.py) :
on vérifie la CHAÎNE SQL produite par `ExpressionCompiler.compile(...)`, jamais
un résultat de requête -- toutes les méthodes `_compile_*` sont des fonctions
pures (dict en entrée, texte en sortie), aucune exécution SQL n'est nécessaire
pour les exercer.

`test_sql_compiler.py` (même dossier) compile ET EXÉCUTE déjà +/-/*//,  NEG,
MAX, MIN, INT, POWER, AND, IF (y compris l'imbrication x20), CONCAT/&, ainsi
que "=" et ">=" (indirectement, à l'intérieur de l'AST AND) -- ces cas ne sont
PAS refaits ici. Ce fichier couvre :

  1. `_compile_vlookup`/`_resolve_static_table` et `_compile_rsq` : ces deux
     méthodes ont un chemin de résolution de littéraux SÉPARÉ (VLOOKUP) ou
     PARTAGÉ avec les autres fonctions arithmétiques via `_resolve_leaf`
     (RSQ), et un bug de double-encodage JSON y a été corrigé le 2026-08-04
     (cf. `recursive_json_decode`, testé pour lui-même dans
     test_sql_compiler.py mais jamais à travers VLOOKUP/RSQ). Les tests
     ci-dessous construisent des `literal_cells` délibérément
     doublement-encodés (valeur JSON déjà passée une fois par `_parse_calc`,
     donc encore entourée de guillemets) pour vérifier que le SQL généré
     contient la valeur DÉCODÉE, pas la chaîne encore quotée -- ce qui aurait
     détecté le bug s'il réapparaissait.
  1b. `_compile_sumproduct` : l'appariement terme à terme des deux plages
     (A1 avec A2, non A1 avec B1) n'est vérifiable que sur le texte généré —
     une erreur de dimension dans le `zip` produirait un SQL d'apparence
     saine. On vérifie aussi qu'aucun opérande n'y est dupliqué (règle de
     taille du SQL, cf. _compile_sum) et que ses gardes de longueur sont bien
     celles du moteur Python, pour que le repli automatique ne calcule jamais
     ce que la source de vérité refuse.
  2. Les méthodes `_compile_*` jamais exercées par test_sql_compiler.py :
     `_compile_cmp` (<, <=, >), `_compile_equal` en isolation, `_compile_abs`,
     `_compile_average` (MEAN/AVERAGE, absent des arith_cases exécutés), et
     `_compile_minmax` en vérification de texte exact (déjà exécuté mais
     jamais lu littéralement).
  3. Les gardes structurels : plage utilisée comme scalaire direct, référence
     non résolue, VLOOKUP avec une table qui n'est pas une plage littérale ou
     avec une cellule non-littérale dans la plage, RSQ avec des séries de
     longueurs différentes ou trop courtes. Et l'échappement SQL des
     apostrophes par `_sql_string_literal` (fréquentes en français : "L'école").

Suit la convention du dépôt (`check`/`check_raises`, `failures`, `sys.exit(1)`).
Même bootstrap Django que test_sql_compiler.py (même dossier, mêmes imports
transitifs) bien qu'aucune requête SQL ne soit exécutée ici -- par prudence et
cohérence avec le fichier voisin, pas par nécessité démontrée.

Exécution : `python test_expression_compiler.py` depuis ce dossier.
"""
import os
import sys
import json

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from pyabcd.api.v1.Excel.sql_compiler.expression_compiler import (  # noqa: E402
    ExpressionCompiler, CompileError, recursive_json_decode, _sql_string_literal,
)

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def check_raises(desc, exc_type, fn, *args, **kwargs):
    try:
        result = fn(*args, **kwargs)
    except exc_type:
        return
    except Exception as e:
        failures.append(f"{desc}: attendu {exc_type.__name__}, obtenu {type(e).__name__}: {e}")
        return
    failures.append(f"{desc}: attendu {exc_type.__name__}, obtenu un résultat sans erreur : {result!r}")


def compiler(computed=None, inputs=None, literals=None):
    return ExpressionCompiler(computed or {}, inputs or {}, literals or {})


# ─────────────────────────────────────────────────────────────────────────
# 1a. VLOOKUP / _resolve_static_table -- régression bug double-encodage JSON
# ─────────────────────────────────────────────────────────────────────────
def test_vlookup_double_encoding_regression():
    print("=== _compile_vlookup / _resolve_static_table : régression double-encodage JSON (2026-08-04) ===")
    # literal_cells simule EXACTEMENT ce que kind_compiler.py y dépose : la
    # valeur après UN _parse_calc (un seul json.loads) de la colonne
    # `calculation` en base. Un cellule "doublement encodée" en base (bug réel
    # documenté, kind Fortes pluies) ressort ici encore entourée de guillemets
    # après ce premier décodage -- c'est `_resolve_static_table` qui doit
    # terminer le travail via recursive_json_decode.
    #   sheet!A1 : '"Ecole"'  (3+5+... chars, encore quotée après 1 décodage)
    #   sheet!B1 : '"1"'      (idem, numérique encore quoté -> doit redevenir 1)
    literal_cells = {"sheet!A1": '"Ecole"', "sheet!B1": '"1"'}
    c = compiler(literals=literal_cells)

    rows = c._resolve_static_table("sheet!A1:B1")
    check("table résolue : valeurs pleinement décodées (pas de guillemets résiduels)",
          [["Ecole", "1"]], rows)

    ast = {"function": "VLOOKUP", "arguments": ['"Ecole"', "sheet!A1:B1", "2"]}
    compiled = c.compile(ast)
    table_json_str = json.dumps([["Ecole", "1"]])
    expected = (
        f"pyabcd.excel_vlookup('Ecole', '{table_json_str}'::jsonb, "
        f"NULLIF('2', '')::numeric::int)"
    )
    check("VLOOKUP compilé : lookup_value ET table entièrement décodés (pas de '\\\"Ecole\\\"' résiduel)",
          expected, compiled.sql)

    # Preuve négative : si le bug réapparaissait (recursive_json_decode non
    # appliqué / appliqué une seule fois), le SQL contiendrait encore des
    # guillemets échappés autour de "Ecole" ou de "1" -- ce test échouerait
    # sur la comparaison ci-dessus. Vérification explicite en plus :
    check("aucune trace de double-encodage résiduel dans le SQL (pas de \\\\\" )",
          False, '\\"' in compiled.sql)


def test_vlookup_multirow_multicol_ordering():
    print("=== _resolve_static_table : ordre des cellules sur une plage 2x2 ===")
    literal_cells = {
        "sheet!A1": "X1", "sheet!B1": "Y1",
        "sheet!A2": "X2", "sheet!B2": "Y2",
    }
    c = compiler(literals=literal_cells)
    rows = c._resolve_static_table("sheet!A1:B2")
    check("ordre ligne-major (A1,B1 puis A2,B2)", [["X1", "Y1"], ["X2", "Y2"]], rows)


def test_vlookup_structural_guards():
    print("=== _compile_vlookup : gardes structurels ===")
    c = compiler(literals={"sheet!A1": "1"})
    check_raises("VLOOKUP avec moins de 3 arguments -> CompileError", CompileError,
                 c.compile, {"function": "VLOOKUP", "arguments": ['"X"', "sheet!A1:A1"]})
    check_raises("VLOOKUP dont table_array n'est PAS une plage littérale -> CompileError", CompileError,
                 c.compile, {"function": "VLOOKUP", "arguments": ['"X"', "sheet!A1", "2"]})
    # Plage dont une cellule n'est pas dans literal_cells (donc pas résolue
    # statiquement à la compilation) -> refus explicite plutôt qu'un SQL
    # silencieusement incomplet.
    check_raises("VLOOKUP avec une cellule de plage non-littérale -> CompileError", CompileError,
                 c.compile, {"function": "VLOOKUP", "arguments": ['"X"', "sheet!A1:A2", "2"]})


# ─────────────────────────────────────────────────────────────────────────
# 1b. RSQ -- même famille de bug, chemin PARTAGÉ (_resolve_leaf) avec le reste
#     de l'arithmétique : un régression de recursive_json_decode y casserait
#     aussi silencieusement RSQ, pas seulement VLOOKUP.
# ─────────────────────────────────────────────────────────────────────────
def test_rsq_double_encoding_regression():
    print("=== _compile_rsq : régression double-encodage JSON (chemin partagé _resolve_leaf) ===")
    # sheet!Y1 doublement encodé ('"5"' après 1 décodage, doit redevenir
    # l'entier 5) ; les 3 autres cellules déjà propres (mais recursive_json_decode
    # les décode aussi trivialement en nombres, cf. test_sql_compiler.py).
    literal_cells = {
        "sheet!Y1": '"5"', "sheet!Y2": "8",
        "sheet!X1": "1", "sheet!X2": "2",
    }
    c = compiler(literals=literal_cells)
    ast = {"function": "RSQ", "arguments": ["sheet!Y1:Y2", "sheet!X1:X2"]}
    compiled = c.compile(ast)

    y_array = "ARRAY[pyabcd.excel_to_float('5'), pyabcd.excel_to_float('8')]::double precision[]"
    x_array = "ARRAY[pyabcd.excel_to_float('1'), pyabcd.excel_to_float('2')]::double precision[]"
    expected = (
        "((SELECT CASE WHEN bool_or(y IS NULL OR x IS NULL) THEN NULL "
        "ELSE regr_r2(y, x) END "
        f"FROM unnest({y_array}, {x_array}) AS t(y, x)))::text"
    )
    check("RSQ compilé : Y1 doublement encodé ('\"5\"') décodé en '5', pas laissé quoté",
          expected, compiled.sql)


def test_sumproduct_compiled_text():
    print("=== _compile_sumproduct : texte SQL exact (appariement terme à terme) ===")
    # Forme réelle du kind « IDF Inondation par débordement » (migration 0020) :
    # deux plages d'une seule ligne, appariées colonne par colonne.
    literal_cells = {
        "sheet!A1": "1", "sheet!B1": "2", "sheet!C1": "3",
        "sheet!A2": "10", "sheet!B2": "20", "sheet!C2": "30",
    }
    c = compiler(literals=literal_cells)
    compiled = c.compile({"function": "SUMPRODUCT", "arguments": ["sheet!A1:C1", "sheet!A2:C2"]})

    def f(v):
        return f"pyabcd.excel_to_float('{v}')"

    expected = (
        f"(({f('1')} * {f('10')}) + ({f('2')} * {f('20')}) + ({f('3')} * {f('30')}))::text"
    )
    # L'APPARIEMENT est ce qui compte : A1 avec A2, pas A1 avec B1. Une
    # inversion série/terme (zip sur la mauvaise dimension) produirait un SQL
    # d'apparence saine mais au résultat faux — d'où la comparaison littérale.
    check("SUMPRODUCT compilé : produits appariés colonne par colonne, puis sommés",
          expected, compiled.sql)

    # Chaque opérande n'apparaît QU'UNE fois : c'est la règle de taille du SQL
    # généré (duplication combinatoire -> OOM Postgres du 2026-08-04). Un
    # null_check explicite en plus de l'expression doublerait ces comptes.
    for cell_value in ("1", "10", "30"):
        check(f"opérande '{cell_value}' référencé une seule fois dans le SQL",
              1, compiled.sql.count(f"'{cell_value}'"))

    # Un seul tableau : SUMPRODUCT dégénère en somme, chaque terme à un facteur.
    one = compiler(literals={"sheet!A1": "1", "sheet!A2": "2"}).compile(
        {"function": "SUMPRODUCT", "arguments": ["sheet!A1:A2"]}
    )
    check("un seul tableau -> somme des termes (produit à un facteur)",
          f"(({f('1')}) + ({f('2')}))::text", one.sql)

    # Scalaires seuls (chaque série de longueur 1) : produit des scalaires.
    scal = compiler().compile({"function": "SUMPRODUCT", "arguments": ["2", "3", "4"]})
    check("trois scalaires -> un seul terme, produit des trois",
          f"(({f('2')} * {f('3')} * {f('4')}))::text", scal.sql)


def test_sumproduct_structural_guards():
    print("=== _compile_sumproduct : gardes structurels (symétriques du moteur Python) ===")
    c = compiler(literals={"sheet!A1": "1", "sheet!A2": "2", "sheet!A3": "3", "sheet!B1": "9"})
    # Ces deux gardes doivent lever ici ET côté Python
    # (ExcelCalculator.excel_sumproduct, cf. test_excel_calculator.py) : si un
    # seul des deux moteurs acceptait, le repli automatique de engine_switch
    # produirait un résultat là où la source de vérité échoue.
    check_raises("longueurs différentes -> CompileError", CompileError,
                 c.compile, {"function": "SUMPRODUCT", "arguments": ["sheet!A1:A3", "sheet!B1"]})
    check_raises("scalaire contre plage (pas de diffusion) -> CompileError", CompileError,
                 c.compile, {"function": "SUMPRODUCT", "arguments": ["sheet!A1:A3", "2"]})
    check_raises("aucun argument -> CompileError", CompileError,
                 c.compile, {"function": "SUMPRODUCT", "arguments": []})
    check_raises("cellule inconnue dans une plage -> CompileError (référence non résolue)",
                 CompileError, c.compile,
                 {"function": "SUMPRODUCT", "arguments": ["sheet!A1:A2", "sheet!Z1:Z2"]})


def test_rsq_structural_guards():
    print("=== _compile_rsq : gardes structurels ===")
    c = compiler(literals={"sheet!Y1": "1", "sheet!Y2": "2", "sheet!Y3": "3", "sheet!X1": "1"})
    check_raises("RSQ avec un nombre d'arguments != 2 -> CompileError", CompileError,
                 c.compile, {"function": "RSQ", "arguments": ["sheet!Y1:Y2"]})
    check_raises("RSQ avec deux séries de longueurs différentes -> CompileError", CompileError,
                 c.compile, {"function": "RSQ", "arguments": ["sheet!Y1:Y3", "sheet!X1"]})
    check_raises("RSQ avec des scalaires uniques (< 2 points) -> CompileError", CompileError,
                 c.compile, {"function": "RSQ", "arguments": ["sheet!Y1", "sheet!X1"]})


# ─────────────────────────────────────────────────────────────────────────
# 2. Méthodes _compile_* jamais vérifiées littéralement (texte exact) par
#    test_sql_compiler.py
# ─────────────────────────────────────────────────────────────────────────
def test_compile_cmp_naming_mapping():
    print("=== _compile_cmp : correspondance fonction Excel -> fonction SQL runtime ===")
    # Correspondance volontairement PIÉGEUSE (cf. test_sql_compiler.py, section
    # excel_less/excel_less_eq) : Excel "<" -> SQL "excel_less" (strict), mais
    # Excel "<=" -> SQL "excel_less_eq". Une inversion ici casserait silencieusement
    # tous les kinds utilisant des comparaisons strictes -- jamais exécuté par
    # test_sql_compiler.py (qui ne compile que ">=" via l'AST AND).
    c = compiler()
    check("'<' compile vers pyabcd.excel_less (pas excel_less_eq)",
          "(pyabcd.excel_less('3', '5'))::text", c.compile({"function": "<", "arguments": ["3", "5"]}).sql)
    check("'<=' compile vers pyabcd.excel_less_eq",
          "(pyabcd.excel_less_eq('3', '3'))::text", c.compile({"function": "<=", "arguments": ["3", "3"]}).sql)
    check("'>' compile vers pyabcd.excel_more (pas excel_more_eq)",
          "(pyabcd.excel_more('10', '2'))::text", c.compile({"function": ">", "arguments": ["10", "2"]}).sql)
    check_raises("'<' avec un nombre d'arguments != 2 -> CompileError", CompileError,
                 c.compile, {"function": "<", "arguments": ["3"]})


def test_compile_equal_isolated():
    print("=== _compile_equal (isolé, texte exact) ===")
    c = compiler()
    check("'=' compile vers pyabcd.excel_equal",
          "(pyabcd.excel_equal('5', '5'))::text", c.compile({"function": "=", "arguments": ["5", "5"]}).sql)
    check_raises("'=' avec un nombre d'arguments != 2 -> CompileError", CompileError,
                 c.compile, {"function": "=", "arguments": ["5"]})


def test_compile_abs():
    print("=== _compile_abs (jamais exercé par test_sql_compiler.py) ===")
    c = compiler()
    compiled = c.compile({"function": "ABS", "arguments": ["-7"]})
    val = "pyabcd.excel_to_float('-7')"
    expected = f"(CASE WHEN {val} IS NULL THEN NULL ELSE abs({val}) END)::text"
    check("ABS(-7) : NULL-safe, opérande référencé une seule fois", expected, compiled.sql)
    check_raises("ABS avec un nombre d'arguments != 1 -> CompileError", CompileError,
                 c.compile, {"function": "ABS", "arguments": ["1", "2"]})


def test_compile_average_zero_exclusion():
    print("=== _compile_average (MEAN/AVERAGE, absent des arith_cases de test_sql_compiler.py) ===")
    c = compiler()
    compiled = c.compile({"function": "MEAN", "arguments": ["4", "0", "6"]})
    array_expr = (
        "ARRAY[pyabcd.excel_to_float('4'), pyabcd.excel_to_float('0'), "
        "pyabcd.excel_to_float('6')]::double precision[]"
    )
    expected = (
        "(SELECT CASE WHEN bool_or(v IS NULL) THEN NULL "
        "WHEN COUNT(*) FILTER (WHERE v <> 0) = 0 THEN '0' "
        "ELSE (SUM(v) FILTER (WHERE v <> 0) / COUNT(*) FILTER (WHERE v <> 0))::text END "
        f"FROM unnest({array_expr}) AS v)"
    )
    check("MEAN(4,0,6) : filtre 'v <> 0' -- reproduit l'exclusion des zéros exacts d'ExcelCalculator.excel_mean",
          expected, compiled.sql)
    # AVERAGE est un alias strict de MEAN (même dispatch) : même SQL généré.
    compiled_alias = c.compile({"function": "AVERAGE", "arguments": ["4", "0", "6"]})
    check("AVERAGE est un alias exact de MEAN (même SQL)", compiled.sql, compiled_alias.sql)


def test_compile_minmax_exact_text():
    print("=== _compile_minmax (MAX) : texte exact (déjà exécuté ailleurs, jamais lu littéralement) ===")
    c = compiler()
    compiled = c.compile({"function": "MAX", "arguments": ["3", "7"]})
    array_expr = "ARRAY[pyabcd.excel_to_float('3'), pyabcd.excel_to_float('7')]::double precision[]"
    expected = (
        "((SELECT CASE WHEN bool_or(v IS NULL) THEN NULL ELSE max(v) END "
        f"FROM unnest({array_expr}) AS v))::text"
    )
    check("MAX(3,7) : agrégat max() sur unnest, NULL-safe via bool_or", expected, compiled.sql)


# ─────────────────────────────────────────────────────────────────────────
# 3. Gardes structurels transverses + échappement SQL
# ─────────────────────────────────────────────────────────────────────────
def test_scalar_range_guard():
    print("=== _compile_scalar : une plage ne peut pas être utilisée comme valeur scalaire directe ===")
    c = compiler()
    check_raises("une plage nue en position scalaire -> CompileError", CompileError,
                 c.compile, "sheet!A1:A3")


def test_unresolved_reference_guard():
    print("=== _resolve_leaf : référence non résolue (ni calculée, ni littérale, ni input) ===")
    c = compiler()
    check_raises("référence de cellule totalement inconnue -> CompileError", CompileError,
                 c.compile, "sheet!Q9")


def test_sql_string_literal_escaping():
    print("=== _sql_string_literal : échappement des apostrophes (fréquentes en français) ===")
    check("apostrophe simple doublée", "'L''ecole'", _sql_string_literal("L'ecole"))
    check("deux apostrophes doublées chacune", "'d''eau d''avril'", _sql_string_literal("d'eau d'avril"))
    check("chaîne sans apostrophe inchangée", "'Ecole'", _sql_string_literal("Ecole"))

    # Bout en bout à travers une référence de cellule littérale : une donnée
    # `datas` contenant une apostrophe (ex. "L'école primaire") ne doit jamais
    # produire de SQL invalide.
    c = compiler(literals={"sheet!A1": "L'ecole primaire"})
    compiled = c.compile("sheet!A1")
    check("cellule littérale avec apostrophe : SQL correctement échappé de bout en bout",
          "'L''ecole primaire'", compiled.sql)


def test_recursive_json_decode_triple():
    print("=== recursive_json_decode : cas triple-encodé (au-delà des 2 niveaux déjà testés) ===")
    # test_sql_compiler.py teste simple (1 décodage no-op) et double (2
    # décodages, cas réel "Nom inconnu"). Un troisième niveau, sur une valeur
    # NUMÉRIQUE cette fois, doit aboutir à un vrai nombre Python (pas juste
    # une chaîne "propre") -- cf. `_resolve_leaf`/`_compile_rsq` qui appliquent
    # tous deux `str(val)` après décodage : la distinction int vs str-numérique
    # ne change pas le texte produit, mais la boucle de décodage doit bien
    # aller jusqu'au bout (ne pas s'arrêter à un niveau intermédiaire encore
    # quoté).
    check("triple encodage numérique -> entier Python nu (pas '\"5\"' ni '5' string)",
          5, recursive_json_decode('"\\"5\\""'))


if __name__ == "__main__":
    test_vlookup_double_encoding_regression()
    test_vlookup_multirow_multicol_ordering()
    test_vlookup_structural_guards()
    test_rsq_double_encoding_regression()
    test_sumproduct_compiled_text()
    test_sumproduct_structural_guards()
    test_rsq_structural_guards()
    test_compile_cmp_naming_mapping()
    test_compile_equal_isolated()
    test_compile_abs()
    test_compile_average_zero_exclusion()
    test_compile_minmax_exact_text()
    test_scalar_range_guard()
    test_unresolved_reference_guard()
    test_sql_string_literal_escaping()
    test_recursive_json_decode_triple()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
