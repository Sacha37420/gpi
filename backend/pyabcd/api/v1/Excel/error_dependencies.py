"""
Résolution des causes probables d'un échec de calcul : à partir des colonnes
`indicators`/`default` en échec pour un kind (produites par
`sql_compiler/engine_switch.py::compute_kind_via_sql`, cf. Phase A du chantier
« table errors »), remonte les formules jusqu'aux `inputs` feuilles dont ces
sorties dépendent.

Sert au seul endpoint de lecture (`calculation_errors_get.py`) : rien n'est
persisté ici. C'est le choix de stockage retenu (2026-08-26) — la table
`{tablename}errors` ne mémorise que les NOMS des éléments en échec, et la
remontée vers les inputs est recalculée à la lecture, donc toujours cohérente
avec les formules ACTUELLES du kind (un réimport Excel ne périme pas les
données stockées).

## Règle de coupure sur erreur déjà signalée

Si un élément en échec dépend — directement ou transitivement — d'un AUTRE
élément lui aussi en échec, on ne remonte PAS jusqu'à ses inputs : la cause
racine est l'autre erreur, et lister les inputs ici ne ferait que dupliquer et
polluer la liste des suspects. L'élément est alors renvoyé avec `caused_by`
rempli et `inputs` vide.

Conséquence voulue : seuls les échecs « racine » (ceux qui ne dépendent
d'aucun autre échec) portent une liste d'inputs suspects.

## Périmètre de la remontée

Le graphe de `dependency_graph.py` ne relie que les cellules calculées
(`datas`/`indicators`) ; les `inputs`/`default` en sont exclus comme feuilles.
On traverse donc le graphe pour atteindre toutes les cellules calculées dont
dépend l'élément, y compris les `datas` intermédiaires jamais exposées en
sortie, et on collecte à chaque étape les références vers `inputs`. Ces
`datas` intermédiaires ne sont jamais signalées comme « en erreur » (elles
n'ont pas de nom métier et ne sont pas des sorties) : on les traverse en
silence.
"""
from .formula_tree_builder import _load_tables, _parse_calc
from .sql_compiler.dependency_graph import build_dependency_graph, extract_dependencies
from .sql_compiler.kind_compiler import Input_sheet_name, Default_sheet_name
from ..Utils.Text import simplify


def resolve_output_details(tables: dict) -> dict:
    """
    {excel_simple_name: {"target": "indicator"|"default", "column": str,
                         "name": str|None}} pour toute cellule exposée en
    sortie d'un kind.

    Même règle de mapping que `kind_compiler.resolve_output_mapping` (qui
    réplique lui-même `basic_extraction.Calculation.__calculate`), enrichie du
    nom lisible : un indicateur porte le sien, une cellule `datas` mappée vers
    `default` emprunte celui de l'input homonyme — c'est le même libellé que
    celui affiché par le formulaire, ce qui permet au frontend de rapprocher
    directement une erreur de `default` du champ de saisie correspondant.
    """
    details = {}
    for name, row in tables["indicators"].items():
        if row.get("name"):
            details[name] = {
                "target": "indicator",
                "column": simplify(row["name"]),
                "name": row["name"],
            }

    inputs_by_ref = {
        row["excel_simple_name"]: row
        for row in tables["inputs"].values()
        if row.get("excel_simple_name") and row.get("name")
    }
    for name in tables["datas"]:
        if name in details:
            continue
        found = None
        for inp_sheet_name in Input_sheet_name:
            for def_sheet_name in Default_sheet_name:
                candidate = name.replace(def_sheet_name, inp_sheet_name)
                if candidate in inputs_by_ref:
                    found = inputs_by_ref[candidate]
                    break
            if found:
                break
        if found:
            details[name] = {
                "target": "default",
                "column": simplify(found["name"]),
                "name": found["name"],
            }
    return details


def describe_output_columns(kind_id: int) -> dict:
    """
    {(target, column): {"name": ..., "excel_simple_name": ...}} pour les sorties
    d'un kind.

    Nommage seul : contrairement à `KindErrorResolver`, ne construit pas le
    graphe de dépendances. Destiné au moment de l'ÉCRITURE (calculateForce), où
    seuls les libellés sont nécessaires — la remontée vers les inputs suspects,
    elle, n'a lieu qu'à la lecture.
    """
    details = resolve_output_details(_load_tables(kind_id))
    out = {}
    for cell, d in details.items():
        out.setdefault(
            (d["target"], d["column"]),
            {"name": d["name"], "excel_simple_name": cell},
        )
    return out


class KindErrorResolver:
    """
    Résolveur pour UN kind. Charge les tables et le graphe une seule fois, puis
    répond à autant de bâtiments que nécessaire (`resolve`) — la remontée de
    dépendances ne dépend que des formules, pas du bâtiment, donc tout le
    travail coûteux est mutualisé sur l'ensemble d'une requête.
    """

    def __init__(self, kind_id: int):
        self.kind_id = kind_id
        self.tables = _load_tables(kind_id)
        self.graph = build_dependency_graph(kind_id)
        self.output_details = resolve_output_details(self.tables)

        # colonne de sortie -> cellules qui l'alimentent. Une liste (et non une
        # cellule unique) car simplify() tronque à 50 caractères : deux noms
        # longs et proches peuvent produire la même colonne.
        self.cells_by_column = {}
        for cell, d in self.output_details.items():
            self.cells_by_column.setdefault((d["target"], d["column"]), []).append(cell)

        # Références directes vers des inputs, par cellule calculée.
        input_refs = set(self.tables["inputs"].keys())
        self.direct_inputs = {
            cell: extract_dependencies(_parse_calc(info["calculation"]), input_refs)
            for cell, info in self.graph.items()
        }

        self._closure_cache = {}

    def _closure(self, cell: str) -> set:
        """Fermeture transitive des cellules calculées dont `cell` dépend (elle
        exclue). Tolère les cycles : `dependency_graph.topological_sort` les
        rejetterait, mais un kind mal importé ne doit pas faire planter la
        simple lecture d'un rapport d'erreurs."""
        cached = self._closure_cache.get(cell)
        if cached is not None:
            return cached

        seen = set()
        stack = list(self.graph.get(cell, {}).get("deps", ()))
        while stack:
            dep = stack.pop()
            if dep in seen or dep not in self.graph:
                continue
            seen.add(dep)
            stack.extend(self.graph[dep]["deps"])
        self._closure_cache[cell] = seen
        return seen

    def inputs_dune_cellule(self, cell: str) -> set:
        """Les références d'`inputs` dont une cellule dépend, directement ou
        par la chaîne de cellules calculées qui la précède.

        Publique, et pas seulement un bout de `resolve()` : c'est exactement la
        relation qu'il faut inverser pour savoir quelles sorties dépendent
        d'une colonne de saisie (cf. `dependances_inverses.py`). Tolère les
        cycles, comme `_closure`.
        """
        refs = set(self.direct_inputs.get(cell, ()))
        for dep in self._closure(cell):
            refs |= self.direct_inputs.get(dep, set())
        return refs

    def _input_details(self, refs) -> list:
        out = []
        for ref in refs:
            row = self.tables["inputs"].get(ref)
            if not row or not row.get("name"):
                continue
            out.append({"column": simplify(row["name"]), "name": row["name"]})
        return sorted(out, key=lambda d: d["name"])

    def resolve(self, failed_indicator_columns, failed_default_columns) -> list:
        """
        Transforme les colonnes en échec d'un bâtiment en éléments décrits.

        Retourne une liste de dicts :
            target             "indicator" | "default"
            column             nom de la colonne SQL en échec
            name               libellé lisible (à afficher / à colorer en rouge)
            excel_simple_name  cellule d'origine
            caused_by          [{target, column, name}] — autres éléments en
                               échec dont celui-ci dépend ; non vide => la
                               cause racine est ailleurs
            inputs             [{column, name}] — inputs suspects (à colorer en
                               jaune) ; TOUJOURS vide si caused_by ne l'est pas
                               (règle de coupure)
        """
        wanted = [("indicator", c) for c in failed_indicator_columns or []]
        wanted += [("default", c) for c in failed_default_columns or []]

        # Cellules en échec, toutes sorties confondues : c'est l'ensemble sur
        # lequel la règle de coupure s'applique.
        errored_cells = set()
        for key in wanted:
            errored_cells.update(self.cells_by_column.get(key, ()))

        result = []
        for target, column in wanted:
            cells = self.cells_by_column.get((target, column))
            if not cells:
                # Colonne en échec sans cellule connue : le kind a changé depuis
                # le calcul (réimport Excel). On la signale sans la détailler
                # plutôt que de la taire.
                result.append({
                    "target": target,
                    "column": column,
                    "name": column,
                    "excel_simple_name": None,
                    "caused_by": [],
                    "inputs": [],
                    "unresolved": True,
                })
                continue

            for cell in cells:
                closure = self._closure(cell)
                blocking = sorted(closure & (errored_cells - {cell}))
                detail = self.output_details.get(cell, {})

                if blocking:
                    caused_by = [
                        {
                            "target": self.output_details[b]["target"],
                            "column": self.output_details[b]["column"],
                            "name": self.output_details[b]["name"],
                        }
                        for b in blocking if b in self.output_details
                    ]
                    inputs = []
                else:
                    caused_by = []
                    inputs = self._input_details(self.inputs_dune_cellule(cell))

                result.append({
                    "target": target,
                    "column": column,
                    "name": detail.get("name") or column,
                    "excel_simple_name": cell,
                    "caused_by": caused_by,
                    "inputs": inputs,
                })
        return result
