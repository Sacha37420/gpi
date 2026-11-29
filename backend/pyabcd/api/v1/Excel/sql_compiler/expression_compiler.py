"""
Phase 2 (to_do_calculate.md) — Compilateur d'expressions AST JSON -> fragment SQL.

S'inspire de la traversée d'arbre de
backend/pyabcd/api/v1/Excel/excel_writter/formula_generator.py (même structure de
dispatch récursif sur "function"/"arguments"), sortie SQL plutôt que texte Excel.

Convention NULL vs '' (cf. excel_sql_functions.sql, tête de fichier) :
  - Une référence "feuille" (colonne inputs/default, ou cellule `datas` littérale
    constante) est TOUJOURS résolue en un texte non-NULL — un NULL de colonne DB
    est converti en '' par le compilateur au moment de la génération de la
    référence (COALESCE), pour reproduire __interprete_value(None) -> "".
  - Une expression composée ({"function":...}) peut produire NULL, et NULL y
    signifie exclusivement "échec propagé" (équivalent d'une exception Python).
    Ce NULL doit se propager tel quel à travers les fonctions englobantes,
    JAMAIS être absorbé silencieusement (ex: un SUM ne doit pas transformer un
    NULL d'échec en 0 — seule une feuille vide légitime vaut 0 pour SUM).

Fonctions réellement utilisées dans les 2288+57 formules (vérifié empiriquement,
cf. rapport Phase 2, ne pas deviner) :
  =, IF, +, AND, *, INT, VLOOKUP, MAX, MIN, -, SUM, &, /, NEG, >=, >, <=, <, POWER
Ajoutées depuis, sur formules réelles également vérifiées : RSQ (kind 50
« Evaluation Occupation v2 »), SUMPRODUCT (10 appels du kind « IDF Inondation
par débordement », migration 0020, importé le 2026-10-08).
"""
import json
import re

from ..formula_tree_builder import _RANGE_RE, _CELL_RE, _col_to_num, _num_to_col

ARITHMETIC_FUNCTIONS = {"SUM", "+", "DIFF", "-", "MULT", "*", "DIV", "/", "NEG", "MAX", "MIN"}


class CompileError(Exception):
    pass


def recursive_json_decode(value):
    """
    Reproduit ExcelCalculator.__interprete_value : certaines cellules `datas`
    littérales sont doublement encodées en JSON en base (ex. calculation =
    '"\\"Nom inconnu\\""', qui après UN json.loads redonne '"Nom inconnu"' —
    avec les guillemets encore dedans). Python redécode récursivement jusqu'à
    échec (try/except json.loads en boucle) avant d'utiliser la valeur, à
    CHAQUE référence à une feuille (cellule littérale, ou argument littéral
    d'une formule) — pas seulement au chargement initial. Reproduit ici pour
    ne pas produire une valeur encore entourée de guillemets superflus.
    """
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except Exception:
            return value
        return recursive_json_decode(decoded)
    return value


class CompiledExpr:
    """Fragment SQL compilé pour un nœud d'AST.

    is_leaf=True  : référence brute (input/default/donnée littérale) — déjà
                    COALESCE-ée en '', jamais NULL, castable directement via
                    pyabcd.excel_to_float() côté arithmétique sans risque
                    d'absorber un échec.
    is_leaf=False : expression calculée — un NULL éventuel EST un échec propagé,
                    ne doit jamais être re-COALESCE-é à une valeur par défaut.
    """
    __slots__ = ("sql", "is_leaf")

    def __init__(self, sql: str, is_leaf: bool = False):
        self.sql = sql
        self.is_leaf = is_leaf


def _sql_string_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _range_to_cells(sheet, col1, row1, col2, row2):
    c1, c2 = _col_to_num(col1), _col_to_num(col2)
    r1, r2 = min(int(row1), int(row2)), max(int(row1), int(row2))
    cmin, cmax = min(c1, c2), max(c1, c2)
    cells = []
    for r in range(r1, r2 + 1):
        for c in range(cmin, cmax + 1):
            cells.append(f"{sheet}!{_num_to_col(c)}{r}")
    return cells


class ExpressionCompiler:
    def __init__(self, computed_cell_sql: dict, input_cell_sql: dict, literal_cells: dict):
        """
        computed_cell_sql : {excel_simple_name: fragment SQL} pour les cellules
            datas/indicators déjà résolues plus tôt dans l'ordre topologique
            (colonne de CTE précédente). is_leaf=False (peuvent être NULL=échec).
        input_cell_sql : {excel_simple_name: fragment SQL, déjà casté ::text et
            COALESCE-é en ''} pour les références vers {tablename}inputs/default.
            is_leaf=True.
        literal_cells : {excel_simple_name: valeur Python (str/num) décodée du
            JSON} pour les cellules `datas` littérales constantes (pas de
            "function"). is_leaf=True, valeur injectée en dur (constante,
            connue à la compilation).
        """
        self.computed_cell_sql = computed_cell_sql
        self.input_cell_sql = input_cell_sql
        self.literal_cells = literal_cells

    # ------------------------------------------------------------------
    # Résolution des feuilles (références de cellule / littéraux)
    # ------------------------------------------------------------------
    def _resolve_leaf(self, ref: str) -> CompiledExpr:
        if ref in self.computed_cell_sql:
            return CompiledExpr(self.computed_cell_sql[ref], is_leaf=False)
        if ref in self.literal_cells:
            val = recursive_json_decode(self.literal_cells[ref])
            return CompiledExpr(_sql_string_literal("" if val is None else str(val)), is_leaf=True)
        if ref in self.input_cell_sql:
            return CompiledExpr(self.input_cell_sql[ref], is_leaf=True)
        raise CompileError(f"Référence non résolue : {ref!r} (ni cellule calculée, ni donnée littérale, ni input)")

    def _compile_scalar(self, node) -> CompiledExpr:
        """Compile un nœud qui n'est PAS un {"function":...} : référence de
        cellule, ou littéral scalaire (nombre/texte)."""
        if isinstance(node, str):
            if _RANGE_RE.match(node):
                raise CompileError(f"Une plage ({node!r}) ne peut être utilisée comme valeur scalaire directe")
            if _CELL_RE.match(node):
                return self._resolve_leaf(node)
            # littéral texte : __interprete_value redécode récursivement en JSON
            # (ex: '""' -> chaîne vide ; '"4"' -> nombre 4 ; un texte déjà propre
            # reste inchangé, le json.loads final échoue et le renvoie tel quel).
            val = recursive_json_decode(node)
            return CompiledExpr(_sql_string_literal("" if val is None else str(val)), is_leaf=True)
        if node is None:
            return CompiledExpr("''", is_leaf=True)
        # nombre / bool littéral
        return CompiledExpr(_sql_string_literal(str(node)), is_leaf=True)

    # ------------------------------------------------------------------
    # Compilation "valeur" générale (contexte =, &, VLOOKUP lookup_value, IF branch)
    # ------------------------------------------------------------------
    def compile(self, node) -> CompiledExpr:
        if isinstance(node, dict) and "function" in node:
            return self._compile_function(node)
        return self._compile_scalar(node)

    # ------------------------------------------------------------------
    # Compilation contexte arithmétique : toujours ramené à un texte numérique
    # (excel_to_float appliqué aux feuilles seulement — cf. convention NULL/'' en
    # tête de fichier), résultat exposé comme texte à nouveau pour rester
    # uniforme avec le reste du pipeline (les fonctions SQL runtime operent sur
    # du text et retournent du double precision -> reconverti en text ici).
    # ------------------------------------------------------------------
    def _compile_arith_operand(self, node) -> str:
        """Retourne un fragment SQL TEXT représentant `node` (feuille brute,
        ou résultat déjà calculé — toujours texte par convention, cf. tête de
        fichier), prêt à être passé à pyabcd.excel_to_float() par l'appelant.
        Un excel_to_float() supplémentaire sur une valeur déjà numérique
        formatée en texte est inoffensif (même résultat) ; sur NULL (échec
        propagé) il reste NULL (pas de repli à 0) — cf. excel_sql_functions.sql."""
        return self.compile(node).sql

    def _compile_arith_list(self, args) -> list:
        return [self._compile_arith_operand(a) for a in args]

    def _expand_range_leaves(self, ref: str) -> list:
        """Une plage en contexte arithmétique (SUM uniquement en pratique,
        vérifié empiriquement) s'aplatit en la liste de ses cellules feuilles."""
        m = _RANGE_RE.match(ref)
        sheet, col1, row1, col2, row2 = m.groups()
        cells = _range_to_cells(sheet, col1, row1, col2, row2)
        return [self._resolve_leaf(c) for c in cells]

    # ------------------------------------------------------------------
    # Dispatch par fonction
    # ------------------------------------------------------------------
    def _compile_function(self, node: dict) -> CompiledExpr:
        fn = node["function"]
        args = node.get("arguments", [])

        if fn in ("SUM", "+"):
            return self._compile_sum(args)
        if fn in ("DIFF", "-"):
            return self._compile_diff(args)
        if fn in ("MULT", "*"):
            return self._compile_mult(args)
        if fn in ("DIV", "/"):
            return self._compile_div(args)
        if fn == "NEG":
            return self._compile_neg(args)
        if fn == "MAX":
            return self._compile_minmax(args, "GREATEST")
        if fn == "MIN":
            return self._compile_minmax(args, "LEAST")
        if fn in ("MEAN", "AVERAGE"):
            return self._compile_average(args)
        if fn == "INT":
            return self._compile_int(args)
        if fn == "ABS":
            return self._compile_abs(args)
        if fn == "POWER":
            return self._compile_power(args)
        if fn in ("CONCAT", "&"):
            return self._compile_concat(args)
        if fn in ("=", "=="):
            return self._compile_equal(args)
        if fn == "<":
            return self._compile_cmp(args, "excel_less")
        if fn == "<=":
            return self._compile_cmp(args, "excel_less_eq")
        if fn == ">":
            return self._compile_cmp(args, "excel_more")
        if fn == ">=":
            return self._compile_cmp(args, "excel_more_eq")
        if fn == "AND":
            return self._compile_and(args)
        if fn == "IF":
            return self._compile_if(args)
        if fn == "VLOOKUP":
            return self._compile_vlookup(args)
        if fn == "RSQ":
            return self._compile_rsq(args)
        if fn == "SUMPRODUCT":
            return self._compile_sumproduct(args)
        raise CompileError(f"Fonction non supportée par le compilateur SQL : {fn!r}")

    # ---- Arithmétique ----
    #
    # IMPORTANT — duplication combinatoire (découverte empirique, 2026-08-04) :
    # ces fonctions référençaient chaque opérande DEUX fois (une fois dans un
    # "null_check" explicite, une fois dans l'expression elle-même). Pour un
    # opérande qui est lui-même un + imbriqué (formule réelle observée,
    # sheet_local_hidden!B9 : une chaîne de "+" binaires imbriqués sur ~14
    # niveaux, `(((a+b)+c)+d)+...`), cette duplication double la taille du SQL
    # à CHAQUE niveau d'imbrication : 2^14 ≈ 16000 copies du terme le plus
    # profond, soit ~25 Mo de SQL pour une seule cellule — a fait planter la
    # connexion Postgres (OOM du backend). Fix : s'appuyer sur la propagation
    # NULL native de SQL (NULL+x, NULL*x, NULL-x, NULL||x valent tous NULL)
    # plutôt qu'un CASE explicite — chaque opérande n'est alors référencé
    # qu'UNE fois, la taille du SQL généré reste linéaire en profondeur.
    def _compile_sum(self, args):
        operands = []
        for a in args:
            if isinstance(a, str) and _RANGE_RE.match(a):
                for leaf in self._expand_range_leaves(a):
                    operands.append(f"pyabcd.excel_to_float({leaf.sql})")
            else:
                operands.append(f"pyabcd.excel_to_float({self._compile_arith_operand(a)})")
        if not operands:
            return CompiledExpr("'0'")
        total = " + ".join(operands)
        return CompiledExpr(f"({total})::text")

    def _compile_diff(self, args):
        # Uniquement rencontré avec des arguments scalaires dans les données réelles
        # (aucune plage en argument de "-", vérifié empiriquement).
        operands = [f"pyabcd.excel_to_float({self._compile_arith_operand(a)})" for a in args]
        if not operands:
            return CompiledExpr("'0'")
        expr = operands[0] + "".join(f" - {o}" for o in operands[1:])
        return CompiledExpr(f"({expr})::text")

    def _compile_mult(self, args):
        operands = [f"pyabcd.excel_to_float({self._compile_arith_operand(a)})" for a in args]
        if not operands:
            return CompiledExpr("'1'")
        expr = " * ".join(operands)
        return CompiledExpr(f"({expr})::text")

    def _compile_div(self, args):
        operands = [f"pyabcd.excel_to_float({self._compile_arith_operand(a)})" for a in args]
        if not operands:
            return CompiledExpr("'1'")
        if len(operands) == 1:
            return CompiledExpr(f"({operands[0]})::text")
        # Python : division par 0 ignorée silencieusement (valeur inchangée) — cf. excel_div.
        # Reformulé en multiplication par l'inverse (plutôt que
        # "CASE WHEN o=0 THEN expr ELSE expr/o END", qui dupliquerait `expr`) :
        # expr référencé UNE seule fois par étage. NULL se propage nativement
        # (NULL=0 -> NULL -> ELSE -> 1.0/NULL -> NULL -> expr*NULL -> NULL),
        # pas besoin de null_check explicite. Écart théorique de dernier bit
        # flottant (a/b vs a*(1/b)) largement sous la tolérance Phase 3 (1e-9).
        expr = operands[0]
        for o in operands[1:]:
            expr = f"(({expr}) * (CASE WHEN ({o}) = 0 THEN 1.0 ELSE 1.0 / ({o}) END))"
        return CompiledExpr(f"({expr})::text")

    def _compile_neg(self, args):
        if len(args) != 1:
            raise CompileError("NEG nécessite exactement un argument")
        operand = f"pyabcd.excel_to_float({self._compile_arith_operand(args[0])})"
        return CompiledExpr(f"(-({operand}))::text")

    def _compile_minmax(self, args, sql_fn):
        # Vérifié empiriquement : MAX/MIN ne reçoivent jamais de plage en argument réel.
        # GREATEST/LEAST de Postgres IGNORENT les NULL (contrairement à +/-/*) :
        # pas de propagation native utilisable ici. On référence quand même
        # chaque opérande UNE seule fois en les matérialisant dans un
        # unnest(ARRAY[...]) commun au calcul du NULL-check et de l'agrégat.
        operands = [f"pyabcd.excel_to_float({self._compile_arith_operand(a)})" for a in args]
        if not operands:
            return CompiledExpr("'0'")
        agg = "max" if sql_fn == "GREATEST" else "min"
        array_expr = f"ARRAY[{', '.join(operands)}]::double precision[]"
        expr = (
            f"(SELECT CASE WHEN bool_or(v IS NULL) THEN NULL ELSE {agg}(v) END "
            f"FROM unnest({array_expr}) AS v)"
        )
        return CompiledExpr(f"({expr})::text")

    def _compile_average(self, args):
        # AVERAGE/MEAN (Excel = MOYENNE). Non vérifié empiriquement sur les 9 kinds
        # actuels (aucun ne l'utilise, contrairement aux autres fonctions de ce
        # fichier) -- ajouté le 2026-08-04 suite à une demande de réimport d'une
        # nouvelle méthode de calcul utilisant MOYENNE. Reproduit fidèlement une
        # particularité de l'ancien moteur (ExcelCalculator.excel_mean, cas plat
        # profondeur 1, le seul atteignable depuis __calculate) : une valeur convertie
        # à exactement 0 (y compris une cellule vide, '' -> 0.0) est EXCLUE du calcul
        # -- PAS le comportement réel d'Excel (qui n'exclut que les cellules vides/
        # texte, jamais un vrai zéro numérique), mais reproduit ici pour ne pas
        # diverger de l'ancien moteur. Le cas de plages imbriquées (profondeur > 1,
        # ex. MEAN de plusieurs plages 2D) de excel_mean n'est pas répliqué : jamais
        # rencontré dans les formules réelles à ce jour.
        operands = []
        for a in args:
            if isinstance(a, str) and _RANGE_RE.match(a):
                for leaf in self._expand_range_leaves(a):
                    operands.append(f"pyabcd.excel_to_float({leaf.sql})")
            else:
                operands.append(f"pyabcd.excel_to_float({self._compile_arith_operand(a)})")
        if not operands:
            return CompiledExpr("'0'")
        array_expr = f"ARRAY[{', '.join(operands)}]::double precision[]"
        expr = (
            f"(SELECT CASE WHEN bool_or(v IS NULL) THEN NULL "
            f"WHEN COUNT(*) FILTER (WHERE v <> 0) = 0 THEN '0' "
            f"ELSE (SUM(v) FILTER (WHERE v <> 0) / COUNT(*) FILTER (WHERE v <> 0))::text END "
            f"FROM unnest({array_expr}) AS v)"
        )
        return CompiledExpr(expr)

    def _compile_int(self, args):
        if len(args) != 1:
            raise CompileError("INT nécessite exactement un argument")
        val = self.compile(args[0])
        return CompiledExpr(f"(pyabcd.excel_int({val.sql})::text)")

    def _compile_abs(self, args):
        if len(args) != 1:
            raise CompileError("ABS nécessite exactement un argument")
        val = f"pyabcd.excel_to_float({self._compile_arith_operand(args[0])})"
        return CompiledExpr(f"(CASE WHEN {val} IS NULL THEN NULL ELSE abs({val}) END)::text")

    def _compile_power(self, args):
        if len(args) != 2:
            raise CompileError("POWER nécessite exactement deux arguments (base, exposant)")
        base = f"pyabcd.excel_to_float({self._compile_arith_operand(args[0])})"
        exp = f"pyabcd.excel_to_float({self._compile_arith_operand(args[1])})"
        return CompiledExpr(
            f"(CASE WHEN {base} IS NULL OR {exp} IS NULL THEN NULL ELSE power({base}, {exp}) END)::text"
        )

    # ---- Texte ----
    def _compile_concat(self, args):
        # || propage NULL nativement (NULL || 'x' = NULL) : pas de null_check
        # explicite nécessaire (cf. note de duplication combinatoire ci-dessus).
        operands = [self.compile(a).sql for a in args]
        if not operands:
            return CompiledExpr("''")
        expr = " || ".join(operands)
        return CompiledExpr(f"({expr})")

    # ---- Comparaisons ----
    # Retournent du text ('true'/'false'/NULL), comme toute autre expression
    # calculée (cf. convention "tout est text" en tête de fichier) — recastées
    # en ::boolean là où un contexte booléen SQL est requis (AND, IF).
    def _compile_equal(self, args):
        if len(args) != 2:
            raise CompileError("= nécessite exactement deux arguments")
        a, b = self.compile(args[0]), self.compile(args[1])
        return CompiledExpr(f"(pyabcd.excel_equal({a.sql}, {b.sql}))::text")

    def _compile_cmp(self, args, sql_fn):
        if len(args) != 2:
            raise CompileError(f"{sql_fn} nécessite exactement deux arguments")
        a, b = self.compile(args[0]), self.compile(args[1])
        return CompiledExpr(f"(pyabcd.{sql_fn}({a.sql}, {b.sql}))::text")

    def _compile_and(self, args):
        # Vérifié empiriquement : les 771 arguments réels d'AND sont tous des
        # comparaisons (=, >=, <), jamais une référence brute -> pas besoin de
        # gérer la "troncature de vérité" Python générale (bool("0") est True,
        # bool(0) est False) : on manipule uniquement des booléens SQL.
        operands = [self.compile(a).sql for a in args]
        if not operands:
            return CompiledExpr("'true'")
        null_check = " OR ".join(f"(({o}) IS NULL)" for o in operands)
        expr = " AND ".join(f"({o})::boolean" for o in operands)
        return CompiledExpr(f"(CASE WHEN {null_check} THEN NULL ELSE ({expr}) END)::text")

    def _compile_if(self, args):
        if len(args) < 2:
            raise CompileError("IF nécessite au moins deux arguments")
        cond = self.compile(args[0])
        then_val = self.compile(args[1]).sql if len(args) > 1 else "''"
        else_val = self.compile(args[2]).sql if len(args) > 2 else "''"
        # Propagation stricte : condition NULL (échec) -> toute la branche IF
        # échoue (Python : l'exception lors du calcul de la condition remonte
        # avant même d'atteindre le if/else), on NE bascule PAS sur else_val.
        #
        # CASE simple (CASE <expr> WHEN val THEN ...), pas CASE recherché
        # (CASE WHEN <expr> THEN ...) : évalue cond.sql UNE SEULE fois. Avec la
        # forme recherchée, cond.sql était dupliqué (IS NULL + ::boolean), et
        # pour des IF imbriqués (courant, IF utilisé 1068 fois dans les
        # formules réelles) cette duplication composait de façon combinatoire
        # à chaque niveau — observé empiriquement : un kind à 93 cellules
        # produisait 25 Mo de SQL et faisait planter la connexion Postgres.
        return CompiledExpr(
            f"(CASE ({cond.sql})::boolean "
            f"WHEN TRUE THEN ({then_val}) "
            f"WHEN FALSE THEN ({else_val}) "
            f"ELSE NULL END)"
        )

    # ---- VLOOKUP ----
    def _compile_vlookup(self, args):
        if len(args) < 3:
            raise CompileError(f"VLOOKUP nécessite au moins 3 arguments, reçu {len(args)}")
        lookup_value = self.compile(args[0])
        table_ref = args[1]
        if not (isinstance(table_ref, str) and _RANGE_RE.match(table_ref)):
            raise CompileError(
                f"VLOOKUP : table_array doit être une plage littérale (vérifié empiriquement sur "
                f"les 138 appels réels, 100% sont des plages) — reçu {table_ref!r}"
            )
        table_json = self._resolve_static_table(table_ref)
        col_index = self.compile(args[2])
        # col_index peut être une expression calculée (45/138 appels réels) : on
        # caste en int au moment de l'appel.
        col_index_sql = f"NULLIF({col_index.sql}, '')::numeric::int"
        table_literal = _sql_string_literal(json.dumps(table_json))
        return CompiledExpr(
            f"pyabcd.excel_vlookup({lookup_value.sql}, {table_literal}::jsonb, {col_index_sql})"
        )

    def _resolve_static_table(self, range_ref: str) -> list:
        """
        Résout une plage VLOOKUP à la COMPILATION (pas par bâtiment) : vérifié
        empiriquement que les 877 cellules des 29 plages VLOOKUP réelles sont
        toutes des littéraux constants (0 formule) — donc la table est
        identique pour tous les bâtiments et peut être évaluée une fois ici.
        """
        m = _RANGE_RE.match(range_ref)
        sheet, col1, row1, col2, row2 = m.groups()
        c1, c2 = _col_to_num(col1), _col_to_num(col2)
        r1, r2 = min(int(row1), int(row2)), max(int(row1), int(row2))
        cmin, cmax = min(c1, c2), max(c1, c2)
        rows = []
        for r in range(r1, r2 + 1):
            row_vals = []
            for c in range(cmin, cmax + 1):
                cell_ref = f"{sheet}!{_num_to_col(c)}{r}"
                if cell_ref not in self.literal_cells:
                    raise CompileError(
                        f"VLOOKUP : la cellule {cell_ref!r} de la plage {range_ref!r} n'est pas "
                        f"une donnée littérale constante — hypothèse de résolution statique invalide "
                        f"pour ce kind (à vérifier manuellement, cf. rapport Phase 2)"
                    )
                # recursive_json_decode : même correctif que _resolve_leaf (cf.
                # tête de fichier) — certaines cellules littérales des tables
                # VLOOKUP sont doublement encodées en JSON en base et
                # gardaient sinon des guillemets superflus empêchant tout
                # match avec la valeur recherchée (bug trouvé le 2026-08-04,
                # kind Fortes pluies : "Toiture terrasse;..." vs
                # "\"Toiture terrasse;...\"").
                val = recursive_json_decode(self.literal_cells[cell_ref])
                row_vals.append("" if val is None else str(val))
            rows.append(row_vals)
        return rows

    def _compile_rsq(self, args):
        # RSQ(known_y's, known_x's) : carré du coefficient de corrélation de
        # Pearson entre deux séries de même longueur (vérifié sur l'unique appel
        # réel connu à ce jour, kind 50 "Evaluation Occupation v2" : deux plages
        # d'une seule ligne, 8 cellules chacune). PostgreSQL fournit
        # regr_r2(Y, X) en natif (agrégat standard SQL, même ordre d'arguments
        # -- dépendante puis indépendante -- qu'Excel RSQ) : plus robuste et
        # numériquement plus stable qu'un calcul manuel de moyennes/variances.
        if len(args) != 2:
            raise CompileError("RSQ nécessite exactement deux arguments (known_y's, known_x's)")

        def expand(a):
            operands = []
            if isinstance(a, str) and _RANGE_RE.match(a):
                for leaf in self._expand_range_leaves(a):
                    operands.append(f"pyabcd.excel_to_float({leaf.sql})")
            else:
                operands.append(f"pyabcd.excel_to_float({self._compile_arith_operand(a)})")
            return operands

        y_operands = expand(args[0])
        x_operands = expand(args[1])
        if len(y_operands) != len(x_operands) or len(y_operands) < 2:
            raise CompileError(
                f"RSQ : les deux séries doivent avoir la même longueur (au moins 2) -- "
                f"{len(y_operands)} vs {len(x_operands)}"
            )
        y_array = f"ARRAY[{', '.join(y_operands)}]::double precision[]"
        x_array = f"ARRAY[{', '.join(x_operands)}]::double precision[]"
        expr = (
            f"(SELECT CASE WHEN bool_or(y IS NULL OR x IS NULL) THEN NULL "
            f"ELSE regr_r2(y, x) END "
            f"FROM unnest({y_array}, {x_array}) AS t(y, x))"
        )
        return CompiledExpr(f"({expr})::text")

    def _compile_sumproduct(self, args):
        # SUMPRODUCT(tableau1, tableau2, ...) : somme des produits terme à
        # terme. 10 appels réels (kind « IDF Inondation par débordement »,
        # migration 0020) : toujours deux plages d'une seule ligne et de même
        # largeur (une ligne de cotations × une ligne de poids).
        #
        # Écrit en arithmétique SQL native (a*b + c*d + ...) plutôt qu'en
        # unnest/agrégat : la propagation NULL de * et + suffit — un échec
        # propagé dans n'importe quel facteur annule toute la somme, ce qui est
        # exactement la sémantique voulue (cf. convention NULL en tête de
        # fichier) — et chaque opérande n'est référencé QU'UNE fois, règle de
        # taille rappelée au-dessus de _compile_sum (duplication combinatoire
        # -> OOM Postgres, 2026-08-04).
        #
        # Garde de longueur identique à celle du moteur Python
        # (ExcelCalculator.excel_sumproduct) : pas de diffusion d'un scalaire
        # sur un tableau, les deux moteurs refusent la même chose.
        if not args:
            raise CompileError("SUMPRODUCT nécessite au moins un argument")

        series = []
        for a in args:
            if isinstance(a, str) and _RANGE_RE.match(a):
                series.append([
                    f"pyabcd.excel_to_float({leaf.sql})"
                    for leaf in self._expand_range_leaves(a)
                ])
            else:
                series.append([f"pyabcd.excel_to_float({self._compile_arith_operand(a)})"])

        if len(set(len(s) for s in series)) != 1:
            raise CompileError(
                "SUMPRODUCT : tous les tableaux doivent avoir la même longueur -- "
                + " vs ".join(str(len(s)) for s in series)
            )

        terms = [" * ".join(factors) for factors in zip(*series)]
        expr = " + ".join(f"({t})" for t in terms)
        return CompiledExpr(f"({expr})::text")
