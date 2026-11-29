#!/usr/bin/env python
"""
Phase 0 - Mesure de baseline du moteur de calcul ABCD actuel (Python, ExcelCalculator)
et génération du jeu de résultats de référence ("golden dataset").

Pour chaque groupe listé dans bench_groups.json (produit par bench_seed_synthetic.py) :
  - appelle calculateForce() (le point d'entrée réellement utilisé en production, cf.
    calculation_calculate.py) sur tous les bâtiments du groupe,
  - mesure : temps mur (wall clock), nombre de requêtes SQL émises
    (django.db.connection.queries, nécessite settings.DEBUG=True), pic mémoire Python
    (tracemalloc),
  - dump complet des tables {tablename}indicators / {tablename}default après calcul
    dans backend/pyabcd/scripts/golden_dataset/<groupe>_<timestamp>/ (hors git).

Scénario "une saisie" (--saisie, actif par défaut — lot 0 de to_do_recalcul.md) :
  - mesure le chemin réel d'un POST /v1/valueset, c'est-à-dire
    `_recalculate_all_indicators(bat_id, group_id, colonnes_modifiees={colonne})`,
    sur UN bâtiment, pour deux colonnes choisies dans la base : une que des formules
    lisent, et une qu'aucune ne lit (le cas « commentaire libre »),
  - mesure aussi `calculateForce(-1, [bat_id], group_id)` sans restriction de colonnes,
    pour isoler ce que la restriction apporte de ce que le filtrage SQL apporte,
  - mesure enfin la forme "parc entier" (`tout_le_parc=True`), qui garde le plan sans
    clause WHERE, pour la comparer à la forme filtrée sur le même parc,
  - rapporte les kinds réellement déclarés par le groupe (`usergroup.calculation`) :
    tout le gain du §4 en dépend, et ce chiffre n'est pas connaissable hors production.

Inventaire des dépendances (--inventaire, actif par défaut) : la distribution
« une colonne d'input -> combien de sorties », demandée par le §7.3 avant d'écrire
un recalcul plus fin que le kind entier, et l'inventaire des colonnes de sortie
écrites par PLUSIEURS kinds (§10.5), qui est l'invariant le plus facile à casser.
Lecture seule, aucun calcul.

Méthode de mesure "temps par kind" :
  - Pour --per-kind-detail (par défaut activé uniquement sur les petits groupes via
    --per-kind-max-buildings), on appelle calculateForce(kind_id=k, ...) séparément pour
    chacun des 9 kinds : chaque appel recharge les inputs depuis zéro (comportement réel
    de calculateForce), donc le total de ces 9 appels est structurellement PLUS LENT que
    l'appel combiné kind_id=-1 (qui charge les inputs une seule fois puis boucle en
    interne sur les 9 kinds). Les deux chiffres sont rapportés séparément et étiquetés.
  - Sur les groupes moyens/grands, seul l'appel combiné kind_id=-1 est mesuré (pattern de
    production réel), pour ne pas multiplier ~9x le temps de mesure à grande échelle.

Usage:
    venv/bin/python backend/pyabcd/scripts/bench_calculate.py [--groups bench_small,bench_medium]

    # Lot 0 seul, sans repayer la baseline Phase 0 (81,9 min sur bench_medium) :
    venv/bin/python backend/pyabcd/scripts/bench_calculate.py --groups bench_medium --no-baseline

    # Inventaire seul (lecture stricte : aucune mesure, aucune écriture, DEBUG non requis) :
    venv/bin/python backend/pyabcd/scripts/bench_calculate.py --no-baseline --no-saisie

PRÉ-REQUIS, et ils ne sont pas tous dans le dépôt :
  - `settings.DEBUG=True` dès qu'une MESURE est demandée, sinon le script
    s'arrête (comptage SQL impossible) — donc une devbox, pas la production.
    L'inventaire seul n'en a pas besoin : il ne chronomètre rien ;
  - les groupes de `bench_groups.json` doivent EXISTER dans la base visée. Les
    group_id 5/6/7 qui y figurent ont été seedés le 2026-08-04 sur la devbox du
    projet (cf. PHASE0_BASELINE_REPORT.md § 1) ; sur une autre base, il faut
    d'abord rejouer `bench_seed_synthetic.py` ;
  - `calculateForce` ÉCRIT (upsert sur `{tablename}indicators`/`default`) : ne
    jamais viser un groupe d'utilisateur réel, décision validée le 2026-08-04.
"""
import os
import sys
import json
import time
import argparse
import subprocess
import tracemalloc
from datetime import datetime, timezone

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BACKEND_DIR)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from django.db import connection, reset_queries  # noqa: E402
from django.conf import settings  # noqa: E402
from pyabcd.api.v1.endpoints.calculations.calculation_calculate import calculateForce  # noqa: E402
from pyabcd.api.v1.endpoints.values.value_set import _recalculate_all_indicators  # noqa: E402
from pyabcd.api.v1.Excel import dependances_inverses as di  # noqa: E402

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
MANIFEST_PATH = os.path.join(SCRIPT_DIR, "bench_groups.json")
GOLDEN_DIR = os.path.join(SCRIPT_DIR, "golden_dataset")
REPORTS_DIR = os.path.join(SCRIPT_DIR, "bench_reports")
ALL_KIND_IDS = list(range(1, 10))


def git_commit():
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=BACKEND_DIR, text=True
        ).strip()
    except Exception:
        return "unknown"


def get_bat_ids(tablename: str) -> list:
    with connection.cursor() as c:
        c.execute(f"SELECT id FROM pyabcd.{tablename}inputs ORDER BY id")
        return [r[0] for r in c.fetchall()]


def _mesurer(appel):
    """Exécute `appel()` en mesurant temps mur, requêtes SQL, pic mémoire Python."""
    reset_queries()
    tracemalloc.start()
    t0 = time.perf_counter()
    try:
        valeur = appel()
    finally:
        dt = time.perf_counter() - t0
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    return valeur, {
        "wall_time_s": round(dt, 4),
        "sql_queries": len(connection.queries),
        "peak_python_mem_mb": round(peak / (1024 * 1024), 3),
    }


def timed_call(kind_id, bat_ids, group_id, tout_le_parc=False):
    """Exécute calculateForce en mesurant temps mur, requêtes SQL, pic mémoire Python."""
    (success, result, status_code), mesure = _mesurer(
        lambda: calculateForce(kind_id, bat_ids, group_id, tout_le_parc=tout_le_parc))
    return {
        "kind_id": kind_id,
        "tout_le_parc": tout_le_parc,
        "success": success,
        "status_code": status_code,
        **mesure,
        "kind_ids": result.get("kind_ids") if isinstance(result, dict) else None,
        "successful_bats": result.get("successful_bats") if isinstance(result, dict) else None,
        "total_bats": result.get("total_bats") if isinstance(result, dict) else None,
        "not_calculated_count": len(result.get("not_calculated", [])) if isinstance(result, dict) else None,
        "error": None if success else result,
    }


def tous_les_kinds():
    """Les kinds réellement en base — et non `ALL_KIND_IDS`, figé à 9 en Phase 0
    alors que la base en porte treize. Le §10.1 de to_do_recalcul.md fait de
    cet écart une des raisons pour lesquelles les chiffres de 2026-08 sont des
    minorants."""
    with connection.cursor() as c:
        c.execute("SELECT id FROM pyabcd.kind ORDER BY id")
        return [r[0] for r in c.fetchall()]


def kinds_declares(group_id):
    """Les kinds que le groupe déclare employer (`usergroup.calculation`).

    Une liste vide veut dire « champ vide ou illisible », donc « tous les kinds
    de la base » par convention (décision D2) : c'est le cas qu'il faut compter
    en production, parce qu'il annule tout le gain du §4.
    """
    with connection.cursor() as c:
        c.execute("SELECT calculation FROM pyabcd.usergroup WHERE id = %s", [group_id])
        row = c.fetchone()
    brut = (row[0] if row else "") or ""
    try:
        return [int(x) for x in json.loads(brut)] if brut else []
    except (TypeError, ValueError):
        return []


def colonnes_dinputs(tablename):
    with connection.cursor() as c:
        c.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema='pyabcd' AND table_name=%s ORDER BY column_name",
            [f"{tablename}inputs"],
        )
        return [r[0] for r in c.fetchall() if r[0] != "id"]


def deux_colonnes(tablename, kind_ids):
    """(une colonne lue par au moins un kind, une colonne lue par aucun).

    L'une mesure le coût d'une saisie qui compte, l'autre celui d'une saisie
    anodine — le cas que le §7 veut ramener à zéro calcul. `None` si la base
    n'offre pas l'un des deux cas.
    """
    lues = set()
    for kind_id in kind_ids:
        try:
            lues |= set(di.carte(kind_id)["sorties_par_input"])
        except Exception as e:
            print(f"     (carte inverse du kind {kind_id} illisible : {e})")
    # Le triplet d'identification est écarté : `set_value` en refuse la
    # modification, il ne représente donc aucune saisie réelle.
    triplet = {"idsite", "idbatiment", "idsection", "id_site", "id_batiment", "id_section"}
    colonnes = [c for c in colonnes_dinputs(tablename) if c not in triplet]
    lue = next((c for c in colonnes if c in lues), None)
    muette = next((c for c in colonnes if c not in lues), None)
    return lue, muette


def bench_saisie(group, bat_ids):
    """Le chemin réel d'un POST /v1/valueset, sur un bâtiment. Cf. en-tête."""
    group_id, tablename, name = group["group_id"], group["tablename"], group["name"]
    bat_id = bat_ids[0]
    declares = kinds_declares(group_id)
    # Les kinds que `calculateForce(-1, ...)` retiendrait : ceux du groupe, ou
    # tous si le champ est vide (convention D2).
    kind_ids = declares or tous_les_kinds()
    lue, muette = deux_colonnes(tablename, kind_ids)
    rapport = {"bat_id": bat_id, "colonne_lue": lue, "colonne_muette": muette,
               "kinds_declares": declares, "kinds_retenus_sans_restriction": kind_ids}
    dit = declares if declares else f"aucun — convention « vide = tous », soit {len(kind_ids)}"
    print(f"  -> scénario « une saisie » sur le bâtiment {bat_id} du groupe « {name} » "
          f"({len(bat_ids)} bâtiments)")
    print(f"     kinds déclarés par le groupe : {dit}")

    for etiquette, colonne in (("colonne_lue", lue), ("colonne_muette", muette)):
        if colonne is None:
            print(f"     ({etiquette} : aucune colonne de ce cas dans {tablename}inputs)")
            continue
        resultat, mesure = _mesurer(
            lambda col=colonne: _recalculate_all_indicators(
                bat_id, group_id, colonnes_modifiees={col}))
        rapport[etiquette] = {"colonne": colonne, **mesure,
                              "status": resultat.get("status"),
                              "calculations_attempted": resultat.get("calculations_attempted"),
                              "kind_ids": resultat.get("kind_ids")}
        print(f"     {etiquette} « {colonne} » : temps={mesure['wall_time_s']}s  "
              f"requêtes SQL={mesure['sql_queries']}  "
              f"méthodes recalculées={resultat.get('calculations_attempted')}  "
              f"statut={resultat.get('status')}")

    rapport["sans_restriction"] = timed_call(-1, [bat_id], group_id)
    print(f"     sans restriction de colonnes : temps={rapport['sans_restriction']['wall_time_s']}s "
          f"({len(rapport['sans_restriction']['kind_ids'] or [])} méthode(s))")

    rapport["parc_filtre"] = timed_call(-1, bat_ids, group_id)
    rapport["parc_entier"] = timed_call(-1, bat_ids, group_id, tout_le_parc=True)
    print(f"     même parc, forme filtrée={rapport['parc_filtre']['wall_time_s']}s  "
          f"forme parc entier={rapport['parc_entier']['wall_time_s']}s")
    return rapport


def inventaire_dependances(kind_ids):
    """Distribution « une colonne d'input -> combien de sorties » (§7.3) et
    colonnes de sortie partagées entre kinds (§10.5). Lecture seule."""
    print("  -> inventaire des dépendances (lecture seule)")
    par_colonne = {}
    sorties_par_kind = {}
    illisibles = []
    for kind_id in kind_ids:
        try:
            carte = di.carte(kind_id)
        except Exception as e:
            illisibles.append({"kind_id": kind_id, "erreur": str(e)})
            continue
        sorties_par_kind[kind_id] = len(carte["sorties"])
        for colonne, sorties in carte["sorties_par_input"].items():
            par_colonne.setdefault(colonne, set()).update((kind_id, s) for s in sorties)

    comptes = sorted(len(v) for v in par_colonne.values())
    distribution = {}
    if comptes:
        milieu = comptes[len(comptes) // 2]
        distribution = {"colonnes_lues": len(comptes), "min": comptes[0],
                        "median": milieu, "max": comptes[-1],
                        "moyenne": round(sum(comptes) / len(comptes), 2)}
        print(f"     {len(comptes)} colonnes lues ; sorties dépendantes par colonne : "
              f"min={comptes[0]} médiane={milieu} moyenne={distribution['moyenne']} "
              f"max={comptes[-1]}")

    try:
        partagees = di.colonnes_de_sortie_partagees(
            [k for k in kind_ids if k in sorties_par_kind])
    except Exception as e:
        partagees, illisibles = {}, illisibles + [{"kind_id": None, "erreur": str(e)}]
    print(f"     colonnes de sortie écrites par plusieurs kinds : {len(partagees)}"
          + (" (attendu : 0)" if not partagees else f" -> {sorted(partagees)}"))
    if illisibles:
        print(f"     kinds illisibles : {illisibles}")
    return {"distribution_sorties_par_colonne": distribution,
            "sorties_par_kind": sorties_par_kind,
            "colonnes_de_sortie_partagees": {f"{t}:{c}": k for (t, c), k in partagees.items()},
            "kinds_illisibles": illisibles}


def dump_golden_dataset(group_name: str, tablename: str, timestamp: str):
    out_dir = os.path.join(GOLDEN_DIR, f"{group_name}_{timestamp}")
    os.makedirs(out_dir, exist_ok=True)
    sizes = {}
    for suffix in ("indicators", "default"):
        table = f"{tablename}{suffix}"
        with connection.cursor() as c:
            c.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema='pyabcd' AND table_name=%s ORDER BY ordinal_position",
                [table],
            )
            cols = [r[0] for r in c.fetchall()]
            if not cols:
                sizes[suffix] = 0
                continue
            c.execute(f"SELECT {', '.join(cols)} FROM pyabcd.{table} ORDER BY id")
            rows = c.fetchall()
        data = {str(row[cols.index("id")]): dict(zip(cols, row)) for row in rows}
        path = os.path.join(out_dir, f"{suffix}.json")
        with open(path, "w") as f:
            json.dump(data, f, default=str, ensure_ascii=False)
        sizes[suffix] = len(data)
    return out_dir, sizes


def bench_group(group: dict, per_kind_detail: bool, tolerance: float,
                saisie: bool = True, inventaire: bool = True,
                baseline: bool = True):
    name = group["name"]
    group_id = group["group_id"]
    tablename = group["tablename"]
    print(f"\n=== Benchmark groupe '{name}' (id={group_id}, table={tablename}) ===")

    bat_ids = get_bat_ids(tablename)
    n = len(bat_ids)
    print(f"  {n} bâtiments")

    report = {
        "group": name,
        "group_id": group_id,
        "tablename": tablename,
        "n_buildings": n,
        "kind_ids": ALL_KIND_IDS,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        # Dit explicitement si la baseline parc entier a été mesurée : sans ce
        # drapeau, un rapport allégé se confondrait avec un rapport complet.
        "baseline_mesuree": baseline,
    }

    # Mesure combinée (pattern de production réel : un seul appel, kind_id=-1).
    # C'est elle qui coûte : 101,84 s sur bench_small, 81,9 min sur bench_medium
    # (PHASE0_BASELINE_REPORT.md § 3). Le scénario « une saisie » du lot 0, lui,
    # porte sur UN bâtiment — `--no-baseline` le rend accessible en quelques
    # secondes au lieu d'une heure et demie, faute de quoi la mesure demandée
    # par le lot 0 coûte trop cher pour être prise.
    if baseline:
        print("  -> appel combiné calculateForce(kind_id=-1, ...)")
        combined = timed_call(-1, bat_ids, group_id)
        report["combined_call"] = combined
        print(
            f"     temps={combined['wall_time_s']}s  requêtes SQL={combined['sql_queries']}  "
            f"pic mémoire={combined['peak_python_mem_mb']}MB  "
            f"succès={combined['successful_bats']}/{combined['total_bats']}"
        )
        if not combined["success"]:
            print(f"     ERREUR: {combined['error']}")
    else:
        print("  -> baseline parc entier NON mesurée (--no-baseline)")

    # Mesure fine par kind (optionnelle, groupes de test uniquement : cf. docstring)
    if baseline and per_kind_detail:
        print("  -> appels séparés par kind (calculateForce(kind_id=k, ...) x9)")
        per_kind = []
        for kid in ALL_KIND_IDS:
            r = timed_call(kid, bat_ids, group_id)
            per_kind.append(r)
            print(
                f"     kind_id={kid}: temps={r['wall_time_s']}s  requêtes SQL={r['sql_queries']}  "
                f"pic mémoire={r['peak_python_mem_mb']}MB  succès={r['successful_bats']}/{r['total_bats']}"
            )
        report["per_kind_calls"] = per_kind
        report["per_kind_sum_time_s"] = round(sum(r["wall_time_s"] for r in per_kind), 4)
        report["per_kind_sum_queries"] = sum(r["sql_queries"] for r in per_kind)

    # Lot 0 de to_do_recalcul.md : ce que tout le reste du chantier suppose.
    if inventaire:
        report["inventaire_dependances"] = inventaire_dependances(tous_les_kinds())
    if saisie and bat_ids:
        report["saisie"] = bench_saisie(group, bat_ids)

    # Golden dataset : dump complet indicators/default après le calcul combiné.
    # Sans baseline, il n'y a pas eu de calcul combiné : le dump porterait sur un
    # état que ce run n'a pas produit, et se ferait passer pour une référence.
    # On ne le produit donc pas.
    if baseline:
        timestamp_compact = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        golden_path, golden_sizes = dump_golden_dataset(name, tablename, timestamp_compact)
        report["golden_dataset"] = {
            "path": os.path.relpath(golden_path, BACKEND_DIR),
            "sizes": golden_sizes,
            "tolerance": tolerance,
        }
        print(f"  golden dataset -> {golden_path} ({golden_sizes})")
    else:
        print("  golden dataset NON produit : aucun calcul combiné dans ce run")

    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--groups", default=None, help="Liste de noms de groupes séparés par des virgules (défaut: tous ceux du manifest)")
    parser.add_argument("--per-kind-detail-groups", default="bench_small", help="Groupes pour lesquels mesurer aussi le temps par kind (défaut: bench_small)")
    parser.add_argument("--tolerance", type=float, default=1e-9, help="Tolérance flottante pour la comparaison de parité Phase 3")
    parser.add_argument("--no-saisie", dest="saisie", action="store_false",
                        help="Ne pas mesurer le scénario « une saisie » (lot 0 de to_do_recalcul.md)")
    parser.add_argument("--no-inventaire", dest="inventaire", action="store_false",
                        help="Ne pas produire l'inventaire des dépendances (lecture seule)")
    parser.add_argument("--no-baseline", dest="baseline", action="store_false",
                        help="Ne pas mesurer la baseline parc entier (ni le détail par kind, "
                             "ni le golden dataset) : seuls le scénario « une saisie » et "
                             "l'inventaire sont produits. Épargne les 81,9 min de bench_medium "
                             "quand c'est le lot 0 de to_do_recalcul.md qu'on veut, pas la "
                             "baseline Phase 0 déjà mesurée et rapportée.")
    args = parser.parse_args()

    # `DEBUG=True` n'est nécessaire QU'AUX MESURES (sans lui, connection.queries
    # reste vide). L'inventaire des dépendances, lui, ne chronomètre rien et
    # n'écrit rien : exiger DEBUG pour lui aussi interdisait de répondre aux
    # deux questions d'inventaire du lot 0 — kinds réellement déclarés par
    # groupe, colonnes de sortie partagées — sur une base où DEBUG vaut False,
    # alors que rien ne s'y serait écrit. `--no-baseline --no-saisie` donne donc
    # l'inventaire seul, en lecture stricte.
    if (args.baseline or args.saisie) and not settings.DEBUG:
        print("ATTENTION: settings.DEBUG=False -> django.db.connection.queries ne sera pas peuplé, comptage SQL impossible.")
        print("Pour l'inventaire seul, qui ne mesure rien et n'écrit rien : --no-baseline --no-saisie.")
        sys.exit(1)

    with open(MANIFEST_PATH) as f:
        manifest = json.load(f)

    selected_names = args.groups.split(",") if args.groups else None
    per_kind_names = set(args.per_kind_detail_groups.split(",")) if args.per_kind_detail_groups else set()

    groups = [g for g in manifest if selected_names is None or g["name"] in selected_names]
    if not groups:
        print(f"Aucun groupe trouvé pour --groups={args.groups} dans {MANIFEST_PATH}")
        sys.exit(1)

    os.makedirs(REPORTS_DIR, exist_ok=True)
    all_reports = []
    for g in groups:
        r = bench_group(g, per_kind_detail=g["name"] in per_kind_names, tolerance=args.tolerance,
                        saisie=args.saisie, inventaire=args.inventaire,
                        baseline=args.baseline)
        all_reports.append(r)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report_path = os.path.join(REPORTS_DIR, f"phase0_baseline_{ts}.json")
    with open(report_path, "w") as f:
        json.dump(all_reports, f, indent=2, ensure_ascii=False, default=str)
    print(f"\nRapport complet écrit dans {report_path}")


if __name__ == "__main__":
    main()
