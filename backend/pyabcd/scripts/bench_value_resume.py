#!/usr/bin/env python
"""
Phase 1 - Correctif 1 : mesure du gain sur calculate_statistics_for_dataset
(backend/pyabcd/api/v1/endpoints/values/value_resume.py).

Appelle directement la fonction (bypass HTTP) sur un groupe bench_* existant
(cf. bench_groups.json), mesure temps + requêtes SQL, et dump le résultat en JSON
pour comparaison bit-à-bit avant/après le correctif (git stash).

Usage:
    venv/bin/python backend/pyabcd/scripts/bench_value_resume.py --group bench_medium --label after
"""
import os
import sys
import json
import time
import argparse

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BACKEND_DIR)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from django.db import connection, reset_queries  # noqa: E402
from pyabcd.api.v1.endpoints.values.value_resume import (  # noqa: E402
    calculate_statistics_for_dataset, build_filter_conditions,
)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
MANIFEST_PATH = os.path.join(SCRIPT_DIR, "bench_groups.json")

PARAM_NAMES = [
    "cotationrduire", "cotationdcaler",             # colonnes indicators
    "cotationzonerefuge", "cotationinstallationlectrique",  # colonnes inputs
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--group", default="bench_medium")
    parser.add_argument("--label", default="run")
    args = parser.parse_args()

    with open(MANIFEST_PATH) as f:
        manifest = json.load(f)
    group = next(g for g in manifest if g["name"] == args.group)
    tablename = group["tablename"]

    conditions = build_filter_conditions()

    reset_queries()
    t0 = time.perf_counter()
    result = calculate_statistics_for_dataset(PARAM_NAMES, tablename, conditions)
    dt = time.perf_counter() - t0
    n_queries = len(connection.queries)

    print(f"group={args.group} ({group['n_buildings']} bâtiments) label={args.label}")
    print(f"  temps={dt:.4f}s  requêtes SQL={n_queries}")

    out_path = os.path.join(SCRIPT_DIR, f"value_resume_{args.label}.json")
    with open(out_path, "w") as f:
        json.dump({
            "group": args.group,
            "n_buildings": group["n_buildings"],
            "wall_time_s": round(dt, 4),
            "sql_queries": n_queries,
            "result": result,
        }, f, indent=2, ensure_ascii=False, default=str)
    print(f"  -> {out_path}")


if __name__ == "__main__":
    main()
