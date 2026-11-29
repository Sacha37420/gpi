"""
Phase 2 (to_do_calculate.md) — Génération de la requête SQL complète pour un
kind donné : CTEs empilées dans l'ordre topologique (une CTE par cellule datas/
indicators), puis SELECT final projetant vers les colonnes {tablename}indicators
et {tablename}default.

Reproduit exactement la logique de mapping de sortie de
backend/pyabcd/api/v1/Utils/basic_extraction.py::Calculation.__calculate
(lignes ~110-131) : un indicateur écrit sous simplify(indicator.name) dans
indicators ; une donnée `datas` dont le nom (après substitution du préfixe de
feuille Default/Validation -> Input) correspond à un input connu écrit sous
simplify(input.name) dans default ; toute autre cellule `datas` est un
intermédiaire de calcul, jamais écrit en sortie.

Branché dans `calculateForce` depuis la Phase 4 (2026-08-04) comme chemin de
calcul par défaut — cf. `sql_compiler/__init__.py` pour la vue d'ensemble du
module et `engine_switch.py` pour le mécanisme de bascule/repli.

## Deux portées, deux textes (to_do_recalcul.md §3)

Jusqu'au 2026-11-19, la CTE `base` lisait **toute** la table
`{tablename}inputs` : enregistrer une valeur dans un formulaire recalculait le
parc entier pour n'écrire qu'une ligne. `filtre_batiments` donne le second
texte, celui qui ne retient que les bâtiments demandés. Le choix est à la
charge de l'appelant et **jamais déduit du nombre d'identifiants** : un calcul
de parc entier doit garder son plan sans clause `WHERE`, qu'il porte sur dix
bâtiments ou sur cinquante mille.

Les identifiants n'entrent pas dans le texte compilé : ils remplacent
`MARQUEUR_BATIMENTS` à l'exécution (`injecter_batiments`), ce qui laisse le
texte identique d'un bâtiment à l'autre — condition du cache de
`compiled_cache.py`.
"""
import re

from ...Utils.Text import simplify
from ..formula_tree_builder import _load_tables, _RANGE_RE, _CELL_RE
from .dependency_graph import build_dependency_graph, topological_sort, CycleError
from .expression_compiler import ExpressionCompiler, CompileError, _sql_string_literal

Input_sheet_name = ["sheet_Inputs!", "sheet_Input!", "sheet_inputs!", "sheet_input!"]
Default_sheet_name = [
    "sheet_Defaults!", "sheet_Default!", "sheet_defaults!", "sheet_default!",
    "sheet_Validations!", "sheet_Validation!", "sheet_validations!", "sheet_validation!",
]

_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]*$")

#: Emplacement, dans le SQL compilé, de la liste d'identifiants de bâtiments.
#: C'est un commentaire SQL : un texte qui porte ce marqueur sans être passé
#: par `injecter_batiments` reste du SQL valide — et calcule alors un parc
#: vide, ce qui se voit, plutôt qu'une erreur de syntaxe obscure.
MARQUEUR_BATIMENTS = "/*__ids_batiments__*/"


def _cte_alias(excel_simple_name: str, index: int) -> str:
    """Nom de CTE stable et lisible : c{index}_{nom simplifié tronqué} (le nom
    Excel brut contient des caractères invalides en identifiant SQL)."""
    safe = re.sub(r"[^a-z0-9_]", "_", excel_simple_name.lower())[:40]
    return f"c{index}_{safe}"


def resolve_output_mapping(kind_id: int, tables: dict) -> dict:
    """
    Détermine, pour chaque cellule datas/indicators d'un kind, si (et sous
    quel nom de colonne) elle doit être écrite en sortie — réplique
    basic_extraction.Calculation.__calculate lignes ~116-130.

    Retourne {excel_simple_name: (target_table, output_column)} où
    target_table est "indicators" ou "default".
    """
    indicator_mapping = {
        name: row.get("name") for name, row in tables["indicators"].items()
    }
    input_mapping = {
        row["excel_simple_name"]: simplify(row["name"])
        for row in tables["inputs"].values()
        if row.get("excel_simple_name") and row.get("name")
    }

    mapping = {}
    for name in indicator_mapping:
        mapping[name] = ("indicators", simplify(indicator_mapping[name]))
    for name in tables["datas"]:
        if name in mapping:
            continue
        flag = False
        for inp_sheet_name in Input_sheet_name:
            for def_sheet_name in Default_sheet_name:
                candidate = name.replace(def_sheet_name, inp_sheet_name)
                if candidate in input_mapping:
                    mapping[name] = ("default", input_mapping[candidate])
                    flag = True
                    break
            if flag:
                break
    return mapping


def injecter_batiments(sql: str, bat_ids) -> str:
    """Remplace `MARQUEUR_BATIMENTS` par les identifiants demandés.

    Chaque identifiant passe par `int()` : aucune chaîne venue de l'extérieur
    n'atteint le texte SQL, et la requête reste exécutable **sans paramètre de
    liaison**. Ce dernier point n'est pas un détail de style : le SQL généré
    contient des littéraux de texte venus des classeurs, et un seul « % » dans
    un libellé de conseil suffirait à faire échouer le formatage de psycopg2 si
    la requête était exécutée avec des paramètres. Le texte compilé, lui, reste
    identique d'un appel à l'autre — c'est ce qui le rend cachable.

    Une liste vide donne `ARRAY[]::bigint[]`, donc zéro bâtiment : du SQL
    valide qui ne calcule rien.
    """
    if MARQUEUR_BATIMENTS not in sql:
        raise CompileError(
            "SQL compilé sans filtre par bâtiment : impossible d'y injecter des "
            "identifiants (compiler avec filtre_batiments=True)")
    return sql.replace(MARQUEUR_BATIMENTS, ",".join(str(int(b)) for b in bat_ids))


class KindCompiler:
    """Le SQL d'un kind, pour un groupe, sur tout le parc ou sur une liste.

    `filtre_batiments=False` reproduit le texte d'avant le 2026-11-19 (toute la
    table `inputs`, aucune clause `WHERE`) ; `True` ajoute le filtre et son
    marqueur. Cf. l'en-tête du module pour le pourquoi des deux formes.
    """

    def __init__(self, kind_id: int, tablename: str, filtre_batiments: bool = False):
        self.kind_id = kind_id
        self.tablename = tablename
        self.filtre_batiments = bool(filtre_batiments)
        self.tables = None
        self.graph = None
        self.order = None
        self.output_mapping = None

    def compile(self):
        self.tables = _load_tables(self.kind_id)
        self.graph = build_dependency_graph(self.kind_id)
        self.order = topological_sort(self.graph)  # lève CycleError si cycle
        self.output_mapping = resolve_output_mapping(self.kind_id, self.tables)
        # Pas de lecture des types de colonnes : le SQL généré coule toute
        # feuille et toute sortie en texte (`::text`), donc il ne dépend
        # d'aucun type. La requête `information_schema` qui vivait ici était
        # exécutée à chaque compilation et son résultat n'était jamais lu
        # (constaté le 2026-11-19) : une requête par kind et par appel, pour
        # rien. C'est aussi ce qui dispense `compiled_cache.py` d'être branché
        # sur `BDD_schema_cache.invalidate`.
        return self._generate_sql()

    def _collect_input_columns(self) -> dict:
        """Scanne toutes les cellules du kind pour trouver les références vers
        {tablename}inputs — résolues une fois ici, puis rejointes fraîchement
        à chaque étage de la chaîne de CTEs (cf. _generate_sql)."""
        cols = {}
        for info in self.graph.values():
            for ref in self._scan_leaf_refs(info["calculation"]):
                if ref in cols or ref in self.tables["datas"] or ref in self.tables["indicators"]:
                    continue
                row = self.tables["inputs"].get(ref)
                if row is None or not row.get("name"):
                    continue
                col = simplify(row["name"])
                if not _IDENT_RE.match(col):
                    raise CompileError(f"Nom de colonne invalide généré pour input {ref!r} : {col!r}")
                cols[ref] = col
        return cols

    def _compute_last_use(self) -> dict:
        """
        Pour chaque cellule CALCULÉE (pas littérale, pas input), le dernier
        index de self.order où elle est encore nécessaire — soit comme
        dépendance d'une cellule ultérieure, soit jusqu'à la projection finale
        si elle est mappée en sortie (indicators/default). Sert à ne porter
        (SELECT ...) que les colonnes encore vivantes à chaque étage plutôt
        que d'accumuler indéfiniment (cf. note de découverte ci-dessous).
        """
        position = {name: i for i, name in enumerate(self.order)}
        last_use = {}
        for i, name in enumerate(self.order):
            for dep in self.graph[name]["deps"]:
                if dep in position:
                    last_use[dep] = max(last_use.get(dep, -1), i)
        for name in self.output_mapping:
            if name in position:
                last_use[name] = len(self.order)  # vivante jusqu'à la toute fin
        return last_use

    def _generate_sql(self) -> str:
        computed_cell_sql = {}   # excel_simple_name -> référence SQL utilisable DANS la CTE en cours de définition
        literal_cells = {}       # excel_simple_name -> valeur Python (cellule datas littérale constante)
        input_cols = self._collect_input_columns()
        last_use = self._compute_last_use()

        inputs_table = f'pyabcd."{self.tablename}inputs"'
        # MATERIALIZED (PG12+) : empêche Postgres d'inliner chaque CTE dans la
        # précédente. DÉCOUVERTE EMPIRIQUE IMPORTANTE (2026-08-04) : une
        # première version qui portait TOUTES les colonnes précédentes
        # (SELECT prev.*) à chaque étage a fait planter la connexion Postgres
        # (OOM du backend) dès 77 cellules (kind_id=2), alors que 36 cellules
        # (kind_id=8) passait. Cause : accumulation sans borne des colonnes
        # calculées (jusqu'à 1152 pour le kind Canicule) à travers une chaîne
        # de centaines de CTEs. Fix : (a) MATERIALIZED pour éviter l'explosion
        # du plan par inlining récursif, (b) analyse de vivacité ci-dessus pour
        # ne porter que les cellules encore utilisées en aval (une cellule
        # intermédiaire n'est souvent utile que quelques étages plus loin),
        # (c) les colonnes inputs sont rejointes fraîchement à CHAQUE étage
        # (coût borné, ~241 colonnes max, indexé sur id) plutôt que portées
        # indéfiniment elles aussi.
        #
        # Le filtre par bâtiment (to_do_recalcul.md §3) se pose ICI et nulle
        # part ailleurs : chaque étage d'au-dessus part de `prev`, donc ne
        # matérialise plus que les lignes retenues. C'est de là que vient le
        # gain, et il est d'autant plus grand que le kind est profond.
        if self.filtre_batiments:
            base = (f"base AS MATERIALIZED (SELECT id FROM {inputs_table} "
                    f"WHERE id = ANY(ARRAY[{MARQUEUR_BATIMENTS}]::bigint[]))")
        else:
            base = f"base AS MATERIALIZED (SELECT id FROM {inputs_table})"
        ctes = [base]
        prev_alias = "base"
        live = {}  # excel_simple_name (cellule calculée) -> nom de colonne SQL, encore vivante

        for i, name in enumerate(self.order):
            info = self.graph[name]
            calc = info["calculation"]

            is_function = isinstance(calc, dict) and "function" in calc
            is_cell_alias = isinstance(calc, str) and (_CELL_RE.match(calc) or _RANGE_RE.match(calc))
            if not is_function and not is_cell_alias:
                # Véritable littéral constant (nombre/texte, pas une référence) :
                # pas de CTE, valeur injectée en dur partout où elle est
                # référencée (cf. ExpressionCompiler._resolve_leaf). Un calc qui
                # est UNE SIMPLE RÉFÉRENCE ("sheet_x!B9", alias direct vers une
                # autre cellule sans transformation) n'est PAS un littéral —
                # bug corrigé le 2026-08-04 : traité à tort comme littéral, la
                # chaîne de référence brute finissait injectée telle quelle en
                # sortie au lieu de la valeur pointée.
                literal_cells[name] = calc
                continue

            # Purge des cellules dont c'était la dernière utilisation à l'étage précédent
            live = {n: c for n, c in live.items() if last_use.get(n, -1) >= i}

            computed_cell_sql = {n: f'prev."{c}"' for n, c in live.items()}
            input_cell_sql = {
                ref: f'COALESCE(inputs."{col}"::text, \'\')' for ref, col in input_cols.items()
            }
            compiler = ExpressionCompiler(computed_cell_sql, input_cell_sql, literal_cells)
            compiled = compiler.compile(calc)

            alias = _cte_alias(name, i)
            col = f"calc_v{i}"
            carry = [f'prev."{c}" AS "{c}"' for c in live.values()]
            select_list = ["prev.id AS id"] + carry + [f'{compiled.sql} AS "{col}"']
            ctes.append(
                f'{alias} AS MATERIALIZED (SELECT {", ".join(select_list)} '
                f'FROM {prev_alias} prev LEFT JOIN {inputs_table} inputs ON inputs.id = prev.id)'
            )
            live[name] = col
            prev_alias = alias

        # ---- Projection finale : uniquement les cellules mappées vers indicators/default ----
        final_computed_sql = {n: f'"{c}"' for n, c in live.items()}
        indicator_cols = []
        default_cols = []
        for name, (target, out_col) in self.output_mapping.items():
            if name in literal_cells:
                sql = _sql_string_literal(str(literal_cells[name]) if literal_cells[name] is not None else "")
            elif name in final_computed_sql:
                sql = final_computed_sql[name]
            else:
                continue  # cellule référencée en mapping mais absente du kind (ne devrait pas arriver)
            target_list = indicator_cols if target == "indicators" else default_cols
            target_list.append((out_col, sql))

        select_cols = ["id AS id"]
        for out_col, sql in indicator_cols:
            select_cols.append(f'{sql} AS "ind__{out_col}"')
        for out_col, sql in default_cols:
            select_cols.append(f'{sql} AS "def__{out_col}"')

        sql = "WITH " + ",\n".join(ctes) + "\nSELECT " + ",\n       ".join(select_cols) + f"\nFROM {prev_alias}"
        return {
            "sql": sql,
            "indicator_columns": [c for c, _ in indicator_cols],
            "default_columns": [c for c, _ in default_cols],
            "cell_order": self.order,
            # True : le texte porte MARQUEUR_BATIMENTS et doit passer par
            # `injecter_batiments` avant d'être exécuté.
            "filtre_batiments": self.filtre_batiments,
        }

    @staticmethod
    def _scan_leaf_refs(node):
        """Liste toutes les références de cellule (hors plages, gérées à part
        par le compilateur d'expressions) présentes dans un AST, pour
        pré-résoudre les inputs nécessaires."""
        from .dependency_graph import _CELL_RE, _RANGE_RE, _range_to_cells
        refs = []

        def walk(v):
            if isinstance(v, dict) and "function" in v:
                for a in v.get("arguments", []):
                    walk(a)
            elif isinstance(v, str):
                if _RANGE_RE.match(v):
                    m = _RANGE_RE.match(v)
                    refs.extend(_range_to_cells(*m.groups()))
                elif _CELL_RE.match(v):
                    refs.append(v)

        walk(node)
        return refs
