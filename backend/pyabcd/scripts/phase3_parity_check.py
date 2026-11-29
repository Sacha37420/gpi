#!/usr/bin/env python
"""
Phase 3 (to_do_calculate.md) — Rapport de parité formel : compare, kind par
kind et cellule par cellule, la sortie de l'ancien moteur Python
(ExcelCalculator, via calculateForce) à celle du nouveau compilateur SQL
(backend/pyabcd/api/v1/Excel/sql_compiler), sur les groupes de la Phase 0.

N'écrit JAMAIS via le chemin SQL (lecture seule, SELECT généré + comparaison).
Le moteur Python (calculateForce) écrit normalement dans
{tablename}indicators/{tablename}default — c'est voulu : ce sont ces valeurs,
réellement persistées par le moteur en production, qui servent de référence,
pas une resimulation en mémoire.

Format de log en cas de divergence (demandé explicitement par l'utilisateur) :
kind, bâtiment, cellule, valeur Python, valeur SQL.

Usage:
    venv/bin/python backend/pyabcd/scripts/phase3_parity_check.py \
        --groups bench_small,bench_medium --kinds 1,2,3,4,5,6,7,8,9
"""
import os
import sys
import json
import time
import argparse
from datetime import datetime, timezone

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BACKEND_DIR)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from django.db import connection  # noqa: E402
from pyabcd.api.v1.Excel.sql_compiler.kind_compiler import KindCompiler  # noqa: E402
from pyabcd.api.v1.Excel.sql_compiler.expression_compiler import CompileError  # noqa: E402
from pyabcd.api.v1.Excel.sql_compiler.dependency_graph import CycleError  # noqa: E402
from pyabcd.api.v1.endpoints.calculations.calculation_calculate import calculateForce  # noqa: E402

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
TOLERANCE = 1e-9  # cf. to_do_calculate.md Phase 0 §3 : "tolérance flottante à définir, ex. 1e-9"


def values_match(py_val, sql_val):
    """
    True si les deux valeurs doivent être considérées identiques.
    - Les deux "vides" (None ou '') : équivalent (cf. __interprete_value(None) -> "").
    - Les deux numériques : égalité à TOLERANCE près.
    - Sinon : égalité de chaîne stricte.
    """
    if py_val in (None, "") and sql_val in (None, ""):
        return True
    try:
        return abs(float(py_val) - float(sql_val)) <= TOLERANCE
    except (TypeError, ValueError):
        return str(py_val) == str(sql_val)


def check_kind(group_name: str, group: dict, kind_id: int, kind_name: str):
    tablename = group["tablename"]
    group_id = group["group_id"]

    report = {
        "group": group_name, "kind_id": kind_id, "kind_name": kind_name,
        "tablename": tablename,
    }

    # ---- Compilation SQL ----
    t0 = time.perf_counter()
    try:
        compiler = KindCompiler(kind_id, tablename)
        compiled = compiler.compile()
    except (CompileError, CycleError) as e:
        report["compile_error"] = str(e)
        return report
    report["compile_time_s"] = round(time.perf_counter() - t0, 3)
    report["n_cells"] = len(compiler.order)
    report["sql_size_bytes"] = len(compiled["sql"])

    with connection.cursor() as c:
        c.execute(f'SELECT id FROM pyabcd."{tablename}inputs" ORDER BY id')
        bat_ids = [r[0] for r in c.fetchall()]
    report["n_buildings"] = len(bat_ids)

    # ---- Référence : moteur Python actuel, appelé isolément pour ce kind ----
    t0 = time.perf_counter()
    success, py_result, status_code = calculateForce(kind_id, bat_ids, group_id)
    report["python_time_s"] = round(time.perf_counter() - t0, 3)
    if not success:
        report["python_error"] = py_result
        return report
    report["python_successful_bats"] = py_result["successful_bats"]
    report["python_not_calculated"] = py_result.get("not_calculated", [])
    failed_bat_ids = {e["bat_id"] for e in report["python_not_calculated"] if "bat_id" in e}

    # ---- Exécution SQL ----
    t0 = time.perf_counter()
    with connection.cursor() as c:
        # 10 min : le plus gros kind (Canicule, 1152 cellules) a été mesuré à
        # 167.6s pour 5000 bâtiments (bench_medium) — marge large au-delà.
        c.execute("SET statement_timeout = 600000")
        c.execute(compiled["sql"])
        cols = [d[0] for d in c.description]
        rows = c.fetchall()
    report["sql_time_s"] = round(time.perf_counter() - t0, 3)
    sql_by_id = {row[cols.index("id")]: dict(zip(cols, row)) for row in rows}

    # ---- Valeurs Python de référence : relues depuis les tables réellement écrites ----
    with connection.cursor() as c:
        ind_cols = ["id"] + compiled["indicator_columns"]
        if len(ind_cols) > 1:
            c.execute(
                f'SELECT {", ".join(chr(34)+x+chr(34) for x in ind_cols)} '
                f'FROM pyabcd."{tablename}indicators" WHERE id = ANY(%s)', [bat_ids],
            )
            py_indicators = {row[0]: dict(zip(ind_cols[1:], row[1:])) for row in c.fetchall()}
        else:
            py_indicators = {}
        def_cols = ["id"] + compiled["default_columns"]
        if len(def_cols) > 1:
            c.execute(
                f'SELECT {", ".join(chr(34)+x+chr(34) for x in def_cols)} '
                f'FROM pyabcd."{tablename}default" WHERE id = ANY(%s)', [bat_ids],
            )
            py_defaults = {row[0]: dict(zip(def_cols[1:], row[1:])) for row in c.fetchall()}
        else:
            py_defaults = {}

    # ---- Comparaison cellule par cellule ----
    total_checks = 0
    divergences = []
    skipped_failed_bats = 0
    for bat_id in bat_ids:
        if bat_id in failed_bat_ids:
            skipped_failed_bats += 1
            continue  # Python a échoué pour ce bâtiment sur ce kind : rien à comparer (granularité différente, cf. rapport Phase 2)
        sql_row = sql_by_id.get(bat_id, {})
        py_ind = py_indicators.get(bat_id, {})
        py_def = py_defaults.get(bat_id, {})
        for col in compiled["indicator_columns"]:
            total_checks += 1
            py_val, sql_val = py_ind.get(col), sql_row.get(f"ind__{col}")
            if not values_match(py_val, sql_val):
                divergences.append({
                    "kind_id": kind_id, "kind_name": kind_name, "bat_id": bat_id,
                    "cell": col, "table": "indicators", "python": py_val, "sql": sql_val,
                })
        for col in compiled["default_columns"]:
            total_checks += 1
            py_val, sql_val = py_def.get(col), sql_row.get(f"def__{col}")
            if not values_match(py_val, sql_val):
                divergences.append({
                    "kind_id": kind_id, "kind_name": kind_name, "bat_id": bat_id,
                    "cell": col, "table": "default", "python": py_val, "sql": sql_val,
                })

    report["total_checks"] = total_checks
    report["skipped_failed_bats"] = skipped_failed_bats
    report["divergences"] = divergences
    report["n_divergences"] = len(divergences)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--groups", default="bench_small")
    parser.add_argument("--kinds", default="1,2,3,4,5,6,7,8,9")
    args = parser.parse_args()

    with open(os.path.join(SCRIPT_DIR, "bench_groups.json")) as f:
        manifest = json.load(f)
    with connection.cursor() as c:
        c.execute("SELECT id, name FROM kind ORDER BY id")
        kind_names = dict(c.fetchall())

    group_names = args.groups.split(",")
    kind_ids = [int(k) for k in args.kinds.split(",")]

    all_reports = []
    grand_total_checks = 0
    grand_total_divergences = 0

    for group_name in group_names:
        group = next(g for g in manifest if g["name"] == group_name)
        print(f"\n{'='*70}\nGroupe {group_name} ({group['tablename']}, {group.get('n_buildings', '?')} bâtiments)\n{'='*70}")
        for kind_id in kind_ids:
            kind_name = kind_names.get(kind_id, f"kind_{kind_id}")
            print(f"\n--- kind_id={kind_id} ({kind_name}) ---")
            try:
                report = check_kind(group_name, group, kind_id, kind_name)
            except Exception as e:
                # Une erreur sur un kind (timeout, etc.) ne doit pas faire perdre
                # les résultats déjà obtenus sur les autres kinds/groupes.
                print(f"  ERREUR INATTENDUE (kind ignoré, suite du rapport non affectée) : {e}")
                all_reports.append({
                    "group": group_name, "kind_id": kind_id, "kind_name": kind_name,
                    "unexpected_error": str(e),
                })
                continue
            all_reports.append(report)

            if "compile_error" in report:
                print(f"  ERREUR DE COMPILATION: {report['compile_error']}")
                continue
            if "python_error" in report:
                print(f"  ERREUR MOTEUR PYTHON: {report['python_error']}")
                continue

            grand_total_checks += report["total_checks"]
            grand_total_divergences += report["n_divergences"]
            print(f"  {report['n_cells']} cellules, {report['n_buildings']} bâtiments, "
                  f"python={report['python_time_s']}s, sql={report['sql_time_s']}s")
            if report["skipped_failed_bats"]:
                print(f"  ⚠️  {report['skipped_failed_bats']} bâtiment(s) exclus (échec moteur Python sur ce kind)")
            print(f"  {report['total_checks']} comparaisons, {report['n_divergences']} divergence(s)")
            for d in report["divergences"][:10]:
                print(f"    [DIVERGENCE] kind={d['kind_name']} bat_id={d['bat_id']} "
                      f"cellule={d['cell']!r} ({d['table']}) : python={d['python']!r} sql={d['sql']!r}")
            if report["n_divergences"] > 10:
                print(f"    ... et {report['n_divergences']-10} de plus (voir le rapport JSON complet)")

    print(f"\n{'='*70}\nBILAN GLOBAL : {grand_total_checks} comparaisons, {grand_total_divergences} divergence(s)\n{'='*70}")

    os.makedirs(os.path.join(SCRIPT_DIR, "bench_reports"), exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = os.path.join(SCRIPT_DIR, "bench_reports", f"phase3_parity_{ts}.json")
    with open(out_path, "w") as f:
        json.dump({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tolerance": TOLERANCE,
            "grand_total_checks": grand_total_checks,
            "grand_total_divergences": grand_total_divergences,
            "reports": all_reports,
        }, f, indent=2, ensure_ascii=False, default=str)
    print(f"Rapport complet : {out_path}")

    sys.exit(1 if grand_total_divergences > 0 else 0)


if __name__ == "__main__":
    main()
