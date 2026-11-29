"""
Phase 4 — compare deux dumps produits par phase4_dump_group_calc.py
(un en mode "none" [Python forcé], un en mode "all" [défaut SQL]),
cellule par cellule, avec la même tolérance que phase3_parity_check.py.

Sert aussi au critère d'arrêt du §3 de to_do_recalcul.md : deux dumps du MÊME
mode mais de portées différentes (--portee parc / filtre / batiment) doivent
être identiques cellule par cellule. Seules les tables sont comparées ; mode et
portée ne sont que rappelés à l'écran.
"""
import sys
import json

TOLERANCE = 1e-9


def values_match(a, b):
    if a == b:
        return True
    try:
        fa, fb = float(a), float(b)
        return abs(fa - fb) <= TOLERANCE
    except (TypeError, ValueError):
        return False


def compare_table(name, ref_rows, new_rows, divergences):
    n = 0
    ref_ids = set(ref_rows.keys())
    new_ids = set(new_rows.keys())
    if ref_ids != new_ids:
        divergences.append({
            "table": name,
            "type": "row_set_mismatch",
            "only_in_ref": sorted(ref_ids - new_ids)[:20],
            "only_in_new": sorted(new_ids - ref_ids)[:20],
        })
    for bat_id in sorted(ref_ids & new_ids):
        ref_row = ref_rows[bat_id]
        new_row = new_rows[bat_id]
        cols = set(ref_row.keys()) | set(new_row.keys())
        for col in cols:
            n += 1
            rv = ref_row.get(col)
            nv = new_row.get(col)
            if not values_match(rv, nv):
                divergences.append({
                    "table": name, "bat_id": bat_id, "cell": col,
                    "reference_python": rv, "new_default": nv,
                })
    return n


def main():
    ref_path, new_path = sys.argv[1], sys.argv[2]
    with open(ref_path) as f:
        ref = json.load(f)
    with open(new_path) as f:
        new = json.load(f)

    print(f"Référence : mode={ref['mode']} portee={ref.get('portee', 'parc')} "
          f"success={ref['success']} "
          f"successful_kinds={ref['result_summary'].get('successful_kinds')}/"
          f"{ref['result_summary'].get('total_kinds')} "
          f"not_calculated={len(ref['result_summary'].get('not_calculated', []))}")
    print(f"Nouveau   : mode={new['mode']} portee={new.get('portee', 'parc')} "
          f"success={new['success']} "
          f"successful_kinds={new['result_summary'].get('successful_kinds')}/"
          f"{new['result_summary'].get('total_kinds')} "
          f"not_calculated={len(new['result_summary'].get('not_calculated', []))}")

    divergences = []
    n_ind = compare_table("indicators", ref["indicators"], new["indicators"], divergences)
    n_def = compare_table("defaults", ref["defaults"], new["defaults"], divergences)

    print(f"Comparaisons : {n_ind} (indicators) + {n_def} (defaults) = {n_ind + n_def}")
    print(f"Divergences : {len(divergences)}")
    for d in divergences[:50]:
        print(json.dumps(d, ensure_ascii=False))

    sys.exit(1 if divergences else 0)


if __name__ == "__main__":
    main()
