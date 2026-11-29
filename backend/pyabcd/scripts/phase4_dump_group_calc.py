"""
Phase 4 (to_do_calculate.md) — validation du nouveau défaut "SQL pour tous
les kinds" (SQL_ENGINE_KINDS absent de l'environnement).

Usage :
    SQL_ENGINE_KINDS=  python phase4_dump_group_calc.py <group_id> <out.json>   # force Python (référence)
    python phase4_dump_group_calc.py <group_id> <out.json>                     # défaut réel (SQL pour tout)

Appelle calculateForce(-1, bat_ids, group_id) — le vrai point d'entrée
multi-kind — sur TOUS les bâtiments du groupe, puis dumpe le contenu complet
des tables indicators/default après calcul, ainsi que le détail de la réponse
(successful_kinds, not_calculated, etc.). Un script séparé compare ensuite
deux dumps (un par mode) cellule par cellule.

`--portee` (ajouté le 2026-11-19 pour le critère d'arrêt du §3 de
to_do_recalcul.md) choisit la forme du calcul, à résultat censément identique :

    parc      un appel, SQL sans clause WHERE (le texte d'avant le filtrage)
    filtre    un appel, SQL filtré sur les identifiants du parc entier
    batiment  un appel PAR bâtiment, SQL filtré sur un seul identifiant

Le critère d'arrêt du lot 1 est : **0 divergence entre les trois dumps**. Le
troisième est l'angle mort que le filtrage ouvre — il change la granularité
d'écriture, et c'est justement ce que la Phase 4 avait montré indétectable par
un test kind par kind.
"""
import os
import sys
import json
import argparse

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django
django.setup()

from pyabcd.api.v1.Database.BDD import database
from pyabcd.api.v1.endpoints.calculations.calculation_calculate import calculateForce
from pyabcd.api.v1.Excel.sql_compiler import engine_switch


def calculer(portee, bat_ids, group_id):
    """(success, result, status_code) pour la portée demandée. Cf. en-tête."""
    if portee == "parc":
        return calculateForce(-1, bat_ids, group_id, tout_le_parc=True)
    if portee == "filtre":
        return calculateForce(-1, bat_ids, group_id)

    # Un appel par bâtiment : on agrège les réponses pour garder un résumé
    # comparable aux deux autres portées.
    succes_global, dernier_code = True, None
    agrege = {"successful_kinds": 0, "total_kinds": 0, "successful_bats": 0,
              "total_bats": 0, "not_calculated": [], "appels": len(bat_ids)}
    for bat_id in bat_ids:
        success, result, code = calculateForce(-1, [bat_id], group_id)
        succes_global = succes_global and success
        dernier_code = code if not success else (dernier_code or code)
        if not isinstance(result, dict):
            agrege["not_calculated"].append({"bat_id": bat_id, "error": result})
            continue
        for cle in ("successful_kinds", "total_kinds", "successful_bats", "total_bats"):
            agrege[cle] += result.get(cle) or 0
        agrege["not_calculated"].extend(result.get("not_calculated") or [])
    return succes_global, agrege, dernier_code


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("group_id", type=int)
    parser.add_argument("out_path")
    parser.add_argument("--portee", choices=("parc", "filtre", "batiment"), default="parc",
                        help="Forme du calcul, à résultat censément identique (cf. en-tête)")
    args = parser.parse_args()
    group_id, out_path, portee = args.group_id, args.out_path, args.portee

    DB = database("usergroup")
    group = DB.get_rows_from_attr("id", group_id)
    tablename = group[0]["tablename"]

    DB_inputs = database(f"{tablename}inputs")
    bat_ids = [row["id"] for row in DB_inputs.get_all_rows()]

    success, result, status_code = calculer(portee, bat_ids, group_id)

    DB_ind = database(f"{tablename}indicators")
    DB_def = database(f"{tablename}default")
    ind_rows = {row["id"]: row for row in DB_ind.get_all_rows()}
    def_rows = {row["id"]: row for row in DB_def.get_all_rows()}

    dump = {
        "mode": engine_switch._MODE,
        "portee": portee,
        "group_id": group_id,
        "tablename": tablename,
        "success": success,
        "status_code": status_code,
        "n_bat_ids": len(bat_ids),
        "result_summary": {
            k: v for k, v in result.items()
            if k not in ("calculated_values",)
        } if isinstance(result, dict) else result,
        "indicators": ind_rows,
        "defaults": def_rows,
    }

    with open(out_path, "w") as f:
        json.dump(dump, f)

    print(f"mode={engine_switch._MODE} portee={portee} success={success} "
          f"status={status_code} n_bat_ids={len(bat_ids)} out={out_path}")
    if isinstance(result, dict):
        print(f"successful_kinds={result.get('successful_kinds')}/{result.get('total_kinds')} "
              f"successful_bats={result.get('successful_bats')}/{result.get('total_bats')} "
              f"not_calculated={len(result.get('not_calculated', []))}")


if __name__ == "__main__":
    main()
