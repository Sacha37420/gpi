#!/usr/bin/env python
"""
Phase 0 - Seeding de groupes de benchmark synthétiques.

La base de dev ne contient que 2 groupes "usergroup" exploitables (battestal3: 20
bâtiments, battestmistral4: 0 bâtiment) : aucun n'approche les échelles ~100 / ~5000 /
~50000 demandées par to_do_calculate.md Phase 0. On ne touche donc JAMAIS aux groupes
réels d'utilisateurs (battestal3 / battestmistral4) ni aux tables orphelines
batgennevilliers1* (lues en lecture seule comme gabarit) : on crée des groupes "bench_*"
dédiés, isolés, dont les valeurs d'inputs sont dupliquées par cyclage déterministe à
partir des 88 bâtiments réels de batgennevilliers1inputs (mêmes formules réelles,
mêmes colonnes/types réels, valeurs d'inputs synthétiques).

Idempotent : si un groupe bench_* existe déjà avec assez de lignes, il n'est pas
retouché (relancer le script est sans effet de bord si les tailles n'ont pas changé).

Usage:
    venv/bin/python backend/pyabcd/scripts/bench_seed_synthetic.py
"""
import os
import sys
import json
import time

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BACKEND_DIR)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from django.db import connection  # noqa: E402
from pyabcd.api.v1.Database.BDD import database  # noqa: E402
from pyabcd.api.v1.Utils.Text import simplify  # noqa: E402

SOURCE_TABLE = "batgennevilliers1inputs"
ALL_KIND_IDS = list(range(1, 10))  # 9 kinds, confirmé via `SELECT * FROM kind`

# (nom de groupe, taille cible)
BENCH_GROUPS = [
    ("bench_small", 100),
    ("bench_medium", 5000),
    ("bench_large", 50000),
]


def get_or_create_group(name: str) -> dict:
    DB = database("usergroup")
    existing = DB.get_rows_from_attr("name", name)
    if existing:
        return existing[0]
    DB.add_row({
        "name": name,
        "emails": "",
        "calculation": json.dumps(ALL_KIND_IDS),
        "tablename": "placeholder",
    })
    row = DB.get_rows_from_attr("name", name)[0]
    tablename = "bat" + simplify(name) + str(row["id"])
    DB.update_row(row["id"], {"tablename": tablename})
    return DB.get_rows_from_attr("name", name)[0]


def source_columns():
    with connection.cursor() as c:
        c.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s AND column_name != 'id' "
            "ORDER BY ordinal_position",
            ["pyabcd", SOURCE_TABLE],
        )
        return [r[0] for r in c.fetchall()]


def seed_inputs_table(tablename: str, target_size: int, cols: list):
    inputs_table = f"{tablename}inputs"
    DB_inputs = database(inputs_table)
    if DB_inputs.check().exist():
        with connection.cursor() as c:
            c.execute(f"SELECT count(*) FROM pyabcd.{inputs_table}")
            current = c.fetchone()[0]
        if current >= target_size:
            print(f"  [skip] {inputs_table} a déjà {current} lignes (>= {target_size})")
            return current
        with connection.cursor() as c:
            c.execute(f"TRUNCATE TABLE pyabcd.{inputs_table}")
        print(f"  {inputs_table} existait avec {current} lignes (< {target_size}) : purgée, re-seed")
    else:
        with connection.cursor() as c:
            c.execute(
                f"CREATE TABLE pyabcd.{inputs_table} "
                f"(LIKE pyabcd.{SOURCE_TABLE} INCLUDING DEFAULTS)"
            )
            c.execute(f"ALTER TABLE pyabcd.{inputs_table} ADD PRIMARY KEY (id)")
        print(f"  {inputs_table} créée (schéma copié depuis {SOURCE_TABLE})")

    col_list = ", ".join(cols)
    src_col_list = ", ".join(f"s.{c}" for c in cols)
    t0 = time.perf_counter()
    with connection.cursor() as c:
        # Cyclage déterministe sur les 88 bâtiments réels sources (pas de tirage aléatoire :
        # reproductible, et un hash join set-based reste rapide même pour 50 000 lignes).
        c.execute(
            f"""
            INSERT INTO pyabcd.{inputs_table} (id, {col_list})
            SELECT gs.id, {src_col_list}
            FROM generate_series(1, %s) AS gs(id)
            JOIN pyabcd.{SOURCE_TABLE} AS s
              ON s.id = ((gs.id - 1) %% (SELECT count(*) FROM pyabcd.{SOURCE_TABLE})) + 1
            """,
            [target_size],
        )
    dt = time.perf_counter() - t0
    print(f"  {inputs_table} : {target_size} lignes insérées en {dt:.2f}s")
    return target_size


def main():
    cols = source_columns()
    print(f"Colonnes source ({SOURCE_TABLE}, hors id) : {len(cols)}")

    manifest = []
    for name, target_size in BENCH_GROUPS:
        print(f"\n=== Groupe '{name}' (cible {target_size} bâtiments) ===")
        group = get_or_create_group(name)
        tablename = group["tablename"]
        print(f"  usergroup.id={group['id']} tablename={tablename}")
        n = seed_inputs_table(tablename, target_size, cols)
        manifest.append({
            "name": name,
            "group_id": group["id"],
            "tablename": tablename,
            "n_buildings": n,
            "kind_ids": ALL_KIND_IDS,
        })

    manifest_path = os.path.join(os.path.dirname(__file__), "bench_groups.json")
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    print(f"\nManifest écrit dans {manifest_path}")


if __name__ == "__main__":
    main()
