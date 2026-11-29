#!/usr/bin/env python3
"""
Tests du compilateur AST JSON -> SQL (Phase 2, to_do_calculate.md).

Suit la convention du dépôt pour ce type de vérification (script autonome avec
assertions accumulées, cf. Excel/test_formula_tree_builder.py,
endpoints/values/test_value_resume.py) plutôt qu'un framework de test non
mis en place dans ce projet.

Contrairement à test_formula_tree_builder.py, ce fichier a BESOIN d'une
connexion DB réelle : les fonctions pyabcd.excel_* (excel_sql_functions.sql)
doivent être installées, et les tests de bout en bout par kind lisent les
tables catalogue réelles (datas/indicators/inputs). Nécessite Django configuré
(DJANGO_SETTINGS_MODULE) et une base accessible.

Exécution : `python test_sql_compiler.py` depuis ce dossier (ou n'importe où,
le sys.path est ajusté ci-dessous).
"""
import os
import sys
import json

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from django.db import connection  # noqa: E402
from pyabcd.api.v1.Excel.ExcelCalculator import ExcelCalculator  # noqa: E402
from pyabcd.api.v1.Excel.sql_compiler.dependency_graph import (  # noqa: E402
    topological_sort, CycleError, build_dependency_graph,
)
from pyabcd.api.v1.Excel.sql_compiler.kind_compiler import KindCompiler  # noqa: E402
from pyabcd.api.v1.Excel.sql_compiler.expression_compiler import (  # noqa: E402
    ExpressionCompiler, recursive_json_decode,
)

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def sql_scalar(expr_sql, params=None):
    with connection.cursor() as c:
        c.execute(f"SELECT {expr_sql}", params or [])
        return c.fetchone()[0]


def compile_and_run(ast_node, computed=None, inputs=None, literals=None):
    """Compile un AST via ExpressionCompiler et exécute le SQL résultant."""
    compiler = ExpressionCompiler(computed or {}, inputs or {}, literals or {})
    compiled = compiler.compile(ast_node)
    return sql_scalar(compiled.sql)


# ─────────────────────────────────────────────────────────────────────────
# 1. Fonctions SQL runtime (excel_sql_functions.sql) — comparées à la
#    méthode Python réelle correspondante (ExcelCalculator), pas à une valeur
#    supposée : la source de vérité est le moteur Python existant.
# ─────────────────────────────────────────────────────────────────────────
calc = ExcelCalculator({}, {})

print("=== excel_equal (=) ===")
for a, b in [
    (None, None), ("", ""), (None, ""), ("5", "5"), ("5", "5.0"), ("5,5", "5.5"),
    ("5", "6"), ("abc", "abc"), ("ABC", "abc"), ("abc", "def"), ("5", "abc"),
    (None, "5"), ("", "5"), ("0", "0.0"), ("-1", "-1.0"),
]:
    py = calc.excel_egual([a, b])
    sql = sql_scalar("pyabcd.excel_equal(%s, %s)", [a, b])
    check(f"excel_equal({a!r},{b!r})", py, sql)

print("=== excel_less/excel_less_eq/excel_more/excel_more_eq (<,<=,>,>=) ===")
# Les cas à chaîne vide vérifient la règle du 2026-11-17 (valeur absente = 0)
# des DEUX côtés à la fois : la comparaison se fait Python contre SQL, donc un
# seul des deux moteurs corrigé ferait échouer ce test.
for a, b in [("3", "5"), ("5", "3"), ("5", "5"), ("5,5", "5.5"), ("abc", "5"), ("5", "abc"),
             ("", "5"), ("5", ""), ("", ""), ("", "-1"), ("-1", ""), ("0", "")]:
    for py_fn, sql_fn in [
        (calc.excel_sless, "excel_less"), (calc.excel_less, "excel_less_eq"),
        (calc.excel_smore, "excel_more"), (calc.excel_more, "excel_more_eq"),
    ]:
        try:
            py = py_fn([a, b])
        except Exception:
            py = None  # Python lève -> équivalent SQL : NULL (cf. excel_sql_functions.sql)
        sql = sql_scalar(f"pyabcd.{sql_fn}(%s, %s)", [a, b])
        check(f"{sql_fn}({a!r},{b!r})", py, sql)

print("=== valeur absente dans une comparaison d'ordre : '' vaut 0 (2026-11-17) ===")
# Formulé en attendu explicite, et pas seulement en parité avec Python : si les
# deux moteurs régressaient ensemble, la boucle ci-dessus resterait verte.
check("excel_compare_operand('') = 0", 0.0, sql_scalar("pyabcd.excel_compare_operand('')"))
check("excel_compare_operand('abc') = NULL (un texte n'a pas de place sur un axe ordonné)",
      None, sql_scalar("pyabcd.excel_compare_operand('abc')"))
check("excel_less('', '5') : 0 < 5", True, sql_scalar("pyabcd.excel_less('', '5')"))
check("excel_more_eq('', '0') : 0 >= 0", True, sql_scalar("pyabcd.excel_more_eq('', '0')"))
check("excel_more('', '-1') : 0 > -1", True, sql_scalar("pyabcd.excel_more('', '-1')"))
check("excel_less_eq('5', '') : 5 <= 0 faux", False, sql_scalar("pyabcd.excel_less_eq('5', '')"))

# NULL n'est PAS une valeur absente (celles-ci arrivent en '', COALESCE au
# point de référence) mais un échec propagé : il le reste. Asymétrie assumée
# avec Python, où None vaut 0 dans un comparateur -- sans portée, None n'y
# étant pas atteignable à cette place (__calculated diffère la cellule tant
# qu'une de ses références rend None). Cf. excel_sql_functions.sql.
check("excel_compare_operand(NULL) reste NULL", None, sql_scalar("pyabcd.excel_compare_operand(NULL)"))
check("excel_less(NULL, '5') reste NULL -- un échec amont n'est pas un zéro",
      None, sql_scalar("pyabcd.excel_less(NULL, '5')"))
check("excel_more_eq('5', NULL) reste NULL", None, sql_scalar("pyabcd.excel_more_eq('5', NULL)"))

# "=" est délibérément resté en dehors du changement : il ne tombe jamais en
# échec sur du non-numérique (repli sur la comparaison texte), donc il n'était
# pas « une comparaison posant problème ». Garde-fou contre un alignement
# involontaire, qui changerait la valeur de vérité de formules existantes.
check("excel_equal('', '0') reste FAUX (inchangé)", False, sql_scalar("pyabcd.excel_equal('', '0')"))
check("excel_equal('', '') reste VRAI (inchangé)", True, sql_scalar("pyabcd.excel_equal('', '')"))

print("=== excel_to_float (contexte arithmétique) ===")
for v, expected in [("5", 5.0), ("5,5", 5.5), ("007", 7.0), ("0.5", 0.5), ("", 0.0), ("-3,14", -3.14)]:
    sql = sql_scalar("pyabcd.excel_to_float(%s)", [v])
    check(f"excel_to_float({v!r})", expected, sql)
check("excel_to_float(NULL) = NULL (échec propagé, PAS 0)", None, sql_scalar("pyabcd.excel_to_float(NULL)"))

print("=== excel_int (troncature — divergence documentée pour les strings décimales, cf. fichier SQL) ===")
for v, expected in [("5", 5), ("0", 0), ("", None), (None, None)]:
    sql = sql_scalar("pyabcd.excel_int(%s)", [v])
    check(f"excel_int({v!r})", expected, sql)

print("=== VLOOKUP (traité en isolation en premier, cf. to_do_calculate.md Phase 2 §3) ===")
vlookup_cases = [
    ("exact match", "Ecole", [["Ecole", "1"], ["Bureau", "2"]], 2, "1"),
    ("comma decimal", "1,5", [["1.5", "ok"]], 2, "ok"),
    ("case-insensitive normalized", "ECOLE", [["Ecole", "1"]], 2, "1"),
    ("typographic apostrophe", "L’ecole", [["L'ecole", "1"]], 2, "1"),
    ("non-breaking space", "Ecole Primaire", [["Ecole Primaire", "1"]], 2, "1"),
    ("double space retry", "Ecole  Primaire", [["Ecole Primaire", "1"]], 2, "1"),
    ("first row wins on duplicate keys", "X", [["X", "premier"], ["X", "second"]], 2, "premier"),
]
for desc, lookup, table, col, expected in vlookup_cases:
    sql = sql_scalar("pyabcd.excel_vlookup(%s, %s::jsonb, %s)", [lookup, json.dumps(table), col])
    check(f"VLOOKUP {desc}", expected, sql)

print("=== VLOOKUP tentative 3 : repli flou par similarité pg_trgm (demande explicite utilisateur, 2026-08-04) ===")
# Remplace l'ancien repli "préfixe 20 caractères" de Python — DIVERGENCE
# ASSUMÉE, cf. commentaire détaillé dans excel_sql_functions.sql. Vérifié :
# aucun des 138 appels VLOOKUP réels des 9 kinds n'atteint ce repli en
# pratique (0 divergence avant ET après ce changement).
fuzzy_cases = [
    # Faute proche de la fin de chaîne (le préfixe Python aurait aussi matché,
    # via troncature -> vérifie juste que la similarité matche aussi ici)
    ("faute pres de la fin de chaine", "Un texte assez long avec une fautte a la fin",
     [["Un texte assez long avec une faute a la fin", "1"]], 2, "1"),
    # Faute AVANT le 20e caractère : le préfixe tronqué de Python aurait
    # échoué ici (préfixes différents), la similarité globale matche quand même
    ("faute avant le 20e caractere (le prefixe Python aurait echoue)",
     "Un txte assez long avec une phrase par ailleurs identique",
     [["Un texte assez long avec une phrase par ailleurs identique", "1"]], 2, "1"),
    ("aucune similarite suffisante -> pas de correspondance (sous le seuil 0.3)",
     "xyz123", [["Ecole primaire Jean Moulin", "1"]], 2, None),
]
for desc, lookup, table, col, expected in fuzzy_cases:
    sql = sql_scalar("pyabcd.excel_vlookup(%s, %s::jsonb, %s)", [lookup, json.dumps(table), col])
    check(f"VLOOKUP (flou) {desc}", expected, sql)

# ─────────────────────────────────────────────────────────────────────────
# 2. Compilateur d'expressions : AST -> SQL -> exécution, comparé à
#    ExcelCalculator (moteur Python réel) sur les mêmes AST synthétiques.
# ─────────────────────────────────────────────────────────────────────────
print("=== ExpressionCompiler : arithmétique (SUM/+, DIFF/-, MULT/*, DIV//, NEG, MAX, MIN, INT, POWER, SUMPRODUCT) ===")
arith_cases = [
    {"function": "+", "arguments": ["2", "3", "4"]},
    {"function": "-", "arguments": ["10", "3", "2"]},
    {"function": "*", "arguments": ["2", "3", "4"]},
    {"function": "/", "arguments": ["100", "5", "2"]},
    {"function": "NEG", "arguments": ["5"]},
    {"function": "MAX", "arguments": ["3", "7", "2"]},
    {"function": "MIN", "arguments": ["3", "7", "2"]},
    {"function": "INT", "arguments": ["7"]},
    {"function": "POWER", "arguments": ["2", "3"]},
    # SUMPRODUCT de scalaires : chaque série vaut un terme, donc un seul produit
    # (2·3·4 = 24). La forme réelle, sur plages, est comparée juste après.
    {"function": "SUMPRODUCT", "arguments": ["2", "3", "4"]},
    # imbrication profonde (régression du bug de duplication combinatoire, cf. rapport Phase 2)
    {"function": "+", "arguments": [{"function": "+", "arguments": [{"function": "+", "arguments": ["1", "2"]}, "3"]}, "4"]},
]
for ast in arith_cases:
    py = calc._ExcelCalculator__calculate(ast)
    sql_raw = compile_and_run(ast)
    sql = float(sql_raw) if sql_raw is not None else None
    check(f"arith {json.dumps(ast)}", float(py), sql)

print("=== ExpressionCompiler : DIV par zéro (valeur inchangée, pas d'erreur) ===")
ast = {"function": "/", "arguments": ["10", "0"]}
py = calc._ExcelCalculator__calculate(ast)
sql = float(compile_and_run(ast))
check("DIV par zéro", float(py), sql)

print("=== ExpressionCompiler : SUMPRODUCT sur plages (parité moteur Python / moteur SQL) ===")
# Forme réelle des 10 appels du kind « IDF Inondation par débordement »
# (migration 0020) : deux plages d'une seule ligne, cotations × poids. Les
# MÊMES valeurs sont données aux deux moteurs — en `inputs` côté Python (donc
# pré-résolues dans calculations_values), en `literal_cells` côté SQL (donc
# injectées en dur à la compilation, cf. kind_compiler) : c'est exactement la
# correspondance qu'exploite le repli automatique d'engine_switch.
sp_cells = {
    "sheet!A1": "1", "sheet!B1": "2", "sheet!C1": "3",
    "sheet!A2": "10", "sheet!B2": "20", "sheet!C2": "30",
}
sp_ast = {"function": "SUMPRODUCT", "arguments": ["sheet!A1:C1", "sheet!A2:C2"]}
py_sp = ExcelCalculator(sp_cells, {})._ExcelCalculator__calculate(sp_ast)
sql_sp = compile_and_run(sp_ast, literals=sp_cells)
check("SUMPRODUCT sur plages : valeur attendue (1·10+2·20+3·30)", 140.0, float(py_sp))
check("SUMPRODUCT sur plages : SQL == Python", float(py_sp), float(sql_sp))

# Cellule vide : 0 des deux côtés (excel_to_float('') == __to_float('') == 0.0),
# donc le terme disparaît de la somme au lieu d'annuler le résultat.
sp_empty_cells = {**sp_cells, "sheet!A1": ""}
py_sp_empty = ExcelCalculator(sp_empty_cells, {})._ExcelCalculator__calculate(sp_ast)
sql_sp_empty = compile_and_run(sp_ast, literals=sp_empty_cells)
check("SUMPRODUCT avec une cellule vide : SQL == Python", float(py_sp_empty), float(sql_sp_empty))

# Échec propagé : un facteur NULL (échec d'une cellule calculée en amont) doit
# annuler toute la somme — jamais être absorbé en 0, sans quoi un échec
# ressortirait comme un résultat plausible (cf. convention NULL du compilateur).
sql_sp_null = compile_and_run(
    {"function": "SUMPRODUCT", "arguments": ["sheet!A1:B1", "cell!X1:X2"]},
    computed={"cell!X1": "NULL", "cell!X2": "'5'"},
    literals={"sheet!A1": "1", "sheet!B1": "2"},
)
check("SUMPRODUCT avec un facteur NULL (échec propagé) -> NULL, pas 0", None, sql_sp_null)

print("=== ExpressionCompiler : AND / IF ===")
and_ast = {"function": "AND", "arguments": [
    {"function": "=", "arguments": ["5", "5"]},
    {"function": ">=", "arguments": ["3", "1"]},
]}
py_and = calc._ExcelCalculator__calculate(and_ast)
sql_and = compile_and_run(and_ast)
check("AND(True,True)", py_and, (sql_and == "true"))

if_ast = {"function": "IF", "arguments": [
    {"function": "=", "arguments": ["1", "1"]}, "\"oui\"", "\"non\"",
]}
py_if = calc._ExcelCalculator__calculate(if_ast)
sql_if = compile_and_run(if_ast)
check("IF(True, oui, non)", py_if, sql_if)

if_else_ast = {"function": "IF", "arguments": [
    {"function": "=", "arguments": ["1", "2"]}, "\"oui\"", "\"non\"",
]}
py_if2 = calc._ExcelCalculator__calculate(if_else_ast)
sql_if2 = compile_and_run(if_else_ast)
check("IF(False, oui, non)", py_if2, sql_if2)

# régression du bug de duplication combinatoire sur IF imbriqué (cf. rapport Phase 2)
nested_if = {"function": "IF", "arguments": [{"function": "=", "arguments": ["1", "1"]}, "\"a\"", "\"b\""]}
for _ in range(20):
    nested_if = {"function": "IF", "arguments": [{"function": "=", "arguments": ["1", "1"]}, nested_if, "\"z\""]}
compiler = ExpressionCompiler({}, {}, {})
compiled = compiler.compile(nested_if)
check("IF imbriqué x20 : taille SQL reste bornée (pas d'explosion combinatoire)", True, len(compiled.sql) < 50_000)

print("=== ExpressionCompiler : CONCAT (&) ===")
concat_ast = {"function": "&", "arguments": ["\"A\"", "\";\"", "\"B\""]}
py_concat = calc._ExcelCalculator__calculate(concat_ast)
sql_concat = compile_and_run(concat_ast)
check("CONCAT", py_concat, sql_concat)

print("=== ExpressionCompiler : décodage JSON récursif (cellules littérales doublement encodées) ===")
check("recursive_json_decode simple", "Nom inconnu", recursive_json_decode('"Nom inconnu"'))
check("recursive_json_decode double (bug réel trouvé le 2026-08-04)", "Nom inconnu", recursive_json_decode('"\\"Nom inconnu\\""'))
check("recursive_json_decode nombre", 4, recursive_json_decode('"4"'))
check("recursive_json_decode texte déjà propre", "Ecole", recursive_json_decode("Ecole"))

# ─────────────────────────────────────────────────────────────────────────
# 3. Tri topologique + détection de cycle
# ─────────────────────────────────────────────────────────────────────────
print("=== Tri topologique : détection de cycle ===")
cyclic_graph = {
    "sheet!A1": {"calculation": {}, "deps": {"sheet!B1"}},
    "sheet!B1": {"calculation": {}, "deps": {"sheet!C1"}},
    "sheet!C1": {"calculation": {}, "deps": {"sheet!A1"}},
}
try:
    topological_sort(cyclic_graph)
    failures.append("Cycle synthétique A->B->C->A non détecté")
except CycleError:
    pass  # attendu

print("=== Tri topologique : ordre valide (contrôle négatif) ===")
acyclic_graph = {
    "sheet!A1": {"calculation": "1", "deps": set()},
    "sheet!B1": {"calculation": {}, "deps": {"sheet!A1"}},
}
check("ordre topologique simple", ["sheet!A1", "sheet!B1"], topological_sort(acyclic_graph))

print("=== Tri topologique : les 9 kinds réels compilent sans cycle ===")
with connection.cursor() as c:
    c.execute("SELECT id FROM kind ORDER BY id")
    kind_ids = [r[0] for r in c.fetchall()]
for kind_id in kind_ids:
    try:
        graph = build_dependency_graph(kind_id)
        order = topological_sort(graph)
        position = {n: i for i, n in enumerate(order)}
        violations = sum(
            1 for n, info in graph.items() for dep in info["deps"]
            if dep in position and position[dep] >= position[n]
        )
        check(f"kind_id={kind_id}: ordre topologique valide", 0, violations)
    except CycleError as e:
        failures.append(f"kind_id={kind_id}: cycle inattendu détecté : {e}")

# ─────────────────────────────────────────────────────────────────────────
# 4. Bout en bout : un kind réel compile ET s'exécute sans erreur SQL
#    (validation de non-régression complète bâtiment-par-bâtiment sur les 9
#    kinds réels : cf. rapport Phase 2, hors de ce fichier — trop long pour
#    un test unitaire, fait via backend/pyabcd/scripts/ ponctuellement).
# ─────────────────────────────────────────────────────────────────────────
print("=== Bout en bout : génération + exécution SQL pour chaque kind (fumée, sans comparaison Python) ===")
with connection.cursor() as c:
    c.execute("SELECT tablename FROM usergroup WHERE name = 'bench_small'")
    row = c.fetchone()
if row:
    tablename = row[0]
    for kind_id in kind_ids:
        try:
            kc = KindCompiler(kind_id, tablename)
            result = kc.compile()
            with connection.cursor() as c:
                c.execute("SET statement_timeout = 30000")
                c.execute(result["sql"] + " LIMIT 1")
                c.fetchall()
        except Exception as e:
            failures.append(f"kind_id={kind_id}: échec compilation/exécution SQL : {e}")
else:
    print("  (groupe bench_small absent — test bout-en-bout ignoré, cf. backend/pyabcd/scripts/bench_seed_synthetic.py)")

# ─────────────────────────────────────────────────────────────────────────
if failures:
    print(f"\n❌ {len(failures)} échec(s) :")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
else:
    print("\n✅ Tous les tests sont passés.")
