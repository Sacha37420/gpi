"""
Phase 2 (to_do_calculate.md) — Tri topologique des cellules d'un kind
(datas + indicators), pour remplacer la boucle point-fixe de
ExcelCalculator.calculate() (backend/pyabcd/api/v1/Excel/ExcelCalculator.py).

Réutilise le parsing de références de formula_tree_builder.py (_RANGE_RE,
_CELL_RE, _col_to_num, _num_to_col, _load_tables) pour rester cohérent avec le
reste du code plutôt que de le redupliquer.
"""
from collections import deque

from ..formula_tree_builder import (
    _RANGE_RE, _CELL_RE, _col_to_num, _num_to_col, _load_tables, _parse_calc,
)


class CycleError(Exception):
    def __init__(self, cycle):
        self.cycle = cycle
        super().__init__("Dépendance circulaire détectée : " + " -> ".join(cycle))


def _range_to_cells(sheet, col1, row1, col2, row2):
    c1, c2 = _col_to_num(col1), _col_to_num(col2)
    r1, r2 = min(int(row1), int(row2)), max(int(row1), int(row2))
    cmin, cmax = min(c1, c2), max(c1, c2)
    cells = []
    for r in range(r1, r2 + 1):
        for c in range(cmin, cmax + 1):
            cells.append(f"{sheet}!{_num_to_col(c)}{r}")
    return cells


def extract_dependencies(node, computed_names: set) -> set:
    """
    Parcourt un AST et retourne les excel_simple_name référencés qui
    appartiennent à `computed_names` (cellules datas/indicators du même kind —
    seules celles-là nécessitent un ordre de calcul). Les références vers
    `inputs`/`default` sont des feuilles résolues directement depuis les
    colonnes de {tablename}inputs/{tablename}default, hors graphe.
    """
    deps = set()

    def walk(value):
        if isinstance(value, dict) and "function" in value:
            for arg in value.get("arguments", []):
                walk(arg)
        elif isinstance(value, str):
            range_match = _RANGE_RE.match(value)
            if range_match:
                sheet, col1, row1, col2, row2 = range_match.groups()
                for cell in _range_to_cells(sheet, col1, row1, col2, row2):
                    if cell in computed_names:
                        deps.add(cell)
            elif _CELL_RE.match(value) and value in computed_names:
                deps.add(value)

    walk(node)
    return deps


def build_dependency_graph(kind_id: int) -> dict:
    """
    Retourne {excel_simple_name: {"calculation": ast, "deps": set(...),
    "source": "data"|"indicator", "row": dict}} pour toutes les cellules
    datas+indicators d'un kind.
    """
    tables = _load_tables(kind_id)
    computed_names = set(tables["datas"].keys()) | set(tables["indicators"].keys())

    graph = {}
    for name, row in tables["datas"].items():
        calc = _parse_calc(row.get("calculation"))
        graph[name] = {
            "calculation": calc,
            "deps": extract_dependencies(calc, computed_names),
            "source": "data",
            "row": row,
        }
    for name, row in tables["indicators"].items():
        calc = _parse_calc(row.get("calculation"))
        graph[name] = {
            "calculation": calc,
            "deps": extract_dependencies(calc, computed_names),
            "source": "indicator",
            "row": row,
        }
    return graph


def topological_sort(graph: dict) -> list:
    """
    Tri topologique de Kahn (déterministe : à degré d'entrée égal, ordre
    alphabétique du nom de cellule, pour un SQL généré stable/diffable).
    Retourne l'ordre de calcul valide (dépendances avant dépendants). Lève
    CycleError si un cycle est détecté — le moteur actuel (ExcelCalculator.calculate)
    tolère silencieusement les cycles jusqu'à max_iter=1000 ; on ne reproduit
    volontairement pas ce comportement (cf. to_do_calculate.md Phase 2 §1).
    """
    in_degree = {name: 0 for name in graph}
    dependents = {name: [] for name in graph}
    for name, info in graph.items():
        for dep in info["deps"]:
            if dep not in graph:
                continue
            in_degree[name] += 1
            dependents[dep].append(name)

    queue = deque(sorted(n for n, d in in_degree.items() if d == 0))
    order = []
    while queue:
        n = queue.popleft()
        order.append(n)
        for dependent in sorted(dependents[n]):
            in_degree[dependent] -= 1
            if in_degree[dependent] == 0:
                queue.append(dependent)

    if len(order) != len(graph):
        remaining = set(graph) - set(order)
        raise CycleError(_find_cycle(graph, remaining))

    return order


def _find_cycle(graph, remaining):
    """Isole un cycle explicite parmi les nœuds restants, pour un message d'erreur exploitable."""
    start = next(iter(sorted(remaining)))
    path = [start]
    visited_in_path = {start}
    current = start
    while True:
        deps_in_remaining = sorted(d for d in graph[current]["deps"] if d in remaining)
        if not deps_in_remaining:
            return path  # ne devrait pas arriver si `remaining` vient d'un tri bloqué
        nxt = deps_in_remaining[0]
        if nxt in visited_in_path:
            idx = path.index(nxt)
            return path[idx:] + [nxt]
        path.append(nxt)
        visited_in_path.add(nxt)
        current = nxt
