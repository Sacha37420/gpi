import json
import re
import logging
from typing import Dict, Tuple, Any, Union, List

logger = logging.getLogger(__name__)


class FormulaGenerator:
    """
    Générateur de formules Excel à partir d'AST JSON.
    Convertit récursivement un AST en formule Excel avec remplacements
    des références de cellules via des mappings.
    """

    def __init__(self, cell_mappings: Dict[str, str] = None):
        self.cell_mappings = cell_mappings or {}

    def add_single_mapping(self, key: str, cell_reference: str):
        self.cell_mappings[key] = cell_reference

    def add_element_mapping(self, element, cell_reference: str, category_prefix: str = ""):
        # La clé préfixée n'est ajoutée QUE si un préfixe est fourni, et toujours
        # vers l'adresse de cellule. La version d'origine posait, quand le préfixe
        # était vide, la clé "_<nom>" avec pour valeur le nom lui-même (et non une
        # adresse) — un mapping qui, s'il était consulté, aurait résolu une
        # référence vers un nom au lieu d'une cellule.
        mappings = {
            element.excel_simple_name: cell_reference,
            f"kind_{element.kind_id}_{element.excel_simple_name}": cell_reference,
            str((element.kind_id, element.excel_simple_name)): cell_reference,
        }
        if category_prefix:
            mappings[f"{category_prefix}_{element.excel_simple_name}"] = cell_reference
        self.cell_mappings.update(mappings)

    def update_mappings(self, additional_mappings: Dict[str, str]):
        self.cell_mappings.update(additional_mappings)

    def add_mapping_category(self, mappings: Dict[Any, str], prefix: str = ""):
        tuple_keys = [(k, v) for k, v in mappings.items() if isinstance(k, tuple)]
        kind_ids = set(k[0] for k, v in tuple_keys)
        single_kind = len(kind_ids) <= 1

        for key, value in mappings.items():
            if isinstance(key, tuple):
                kind_id, simple_name = key
                if single_kind:
                    self.cell_mappings[simple_name] = value
                if prefix:
                    self.cell_mappings[f"{prefix}_{simple_name}"] = value
                self.cell_mappings[f"kind_{kind_id}_{simple_name}"] = value
                self.cell_mappings[str(key)] = value
            else:
                self.cell_mappings[key] = value
                if prefix:
                    self.cell_mappings[f"{prefix}_{key}"] = value

    def convert_calculation_to_formula(self, calculation: Union[str, dict], kind_id: int = None) -> str:
        if isinstance(calculation, str):
            try:
                calc_dict = json.loads(calculation)
            except Exception:
                return calculation
        else:
            calc_dict = calculation
        return self._build_formula_from_ast(calc_dict, kind_id)

    def _build_formula_from_ast(self, ast: Union[dict, Any], kind_id: int = None,
                                 strict_range: bool = False, list_ok: bool = False) -> str:
        """
        Construit récursivement la formule Excel depuis l'AST.

        `kind_id` est le kind pour lequel cette formule est générée : transmis à chaque
        appel récursif et jusqu'à la résolution de cellule (`_replace_cell_references`),
        pour désambiguïser les références partagées entre kinds en mode multi-kind (cf.
        EXCEL_EXPORT_AUDIT_PHASE1_REPORT.md §2.2/2.3 — deux kinds différents peuvent
        référencer la même adresse brute `sheet_Inputs!J2` pour des champs différents).

        `strict_range` (VLOOKUP/HLOOKUP, argument tableau) exige une vraie plage
        rectangulaire ; `list_ok` autorise, à l'inverse, une plage non reconstructible à
        être remplacée par la liste de ses cellules séparées par des virgules — valable
        uniquement quand la plage est l'argument d'une fonction variadique acceptant une
        telle liste (SUM et assimilées, cf. `_LIST_SAFE_FUNCS`). Hors de ces deux cas,
        une plage non reconstructible lève désormais plutôt que de produire en silence
        une liste de cellules là où elle serait syntaxiquement invalide (opérande d'un
        opérateur infixe, argument à position fixe) — cf. `_replace_cell_references`.

        Parenthésage minimal : chaque valeur retournée par cette fonction est une unité
        syntaxiquement atomique (juxtaposable à n'importe quel opérateur sans ambiguïté) —
        une feuille (référence/littéral) est déjà atomique telle quelle, un appel de
        fonction (IF/AND/OR/NOT/...) est atomique de par ses propres parenthèses/virgules
        (jamais besoin d'un pack de parenthèses supplémentaire autour), seul un opérateur
        infixe (+ - * / & = <> < > <= >= NEG) ajoute EXACTEMENT une paire de parenthèses
        autour de son propre résultat pour rester atomique à son tour. Cet invariant
        élimine les doubles/triples parenthésages observés avant correctif (jusqu'à 8198
        caractères pour une formule de recherche imbriquée, cf. rapport §2.5) sans jamais
        sous-parenthéser (donc sans risque de changer le résultat calculé).
        """
        if isinstance(ast, dict) and "function" in ast:
            func_name = ast["function"]
            args = ast.get("arguments", [])

            if func_name.upper() in ("VLOOKUP", "HLOOKUP"):
                # 2e argument (table_array) : doit rester une vraie plage rectangulaire,
                # une liste de cellules n'est pas substituable pour VLOOKUP/HLOOKUP —
                # cf. _replace_cell_references(strict_range=True) et
                # EXCEL_EXPORT_AUDIT_PHASE3_REPORT.md Bug B.
                resolved_args = [
                    self._build_formula_from_ast(arg, kind_id, strict_range=(i == 1))
                    for i, arg in enumerate(args)
                ]
                excel_func = self._map_function_name(func_name)
                return f"{excel_func}({','.join(resolved_args)})"

            # Les enfants d'une fonction variadique acceptant une liste de cellules
            # (SUM, AVERAGE, ...) peuvent tolérer une plage cassée éclatée en cellules.
            child_list_ok = (
                func_name in ("SUM", "+")
                or self._map_function_name(func_name) in self._LIST_SAFE_FUNCS
            )
            arg_formulas = [
                self._build_formula_from_ast(arg, kind_id, list_ok=child_list_ok)
                for arg in args
            ]

            if func_name in ["SUM", "+"]:
                if len(arg_formulas) == 0:
                    return "0"
                # Plage détectée sur l'AST D'ORIGINE (avant résolution) : utiliser SUM()
                # plutôt que "+" (qui ne peut pas sommer une plage). Vérifié sur l'AST
                # plutôt que sur le texte résolu : une plage devenue invalide après export
                # (cf. _replace_cell_references, Bug B) est remplacée par une liste de
                # cellules jointes par virgule SANS ":" — un test textuel sur le résultat
                # manquerait ce cas (et casserait la formule, régression constatée).
                if any(isinstance(a, str) and self._RANGE_LITERAL_RE.match(a) for a in args):
                    return f"SUM({','.join(arg_formulas)})"
                elif len(arg_formulas) == 1:
                    return arg_formulas[0]
                return f"({'+'.join(arg_formulas)})"

            elif func_name in ["DIFF", "-"]:
                if len(arg_formulas) == 0:
                    return "0"
                elif len(arg_formulas) == 1:
                    return arg_formulas[0]
                result = arg_formulas[0]
                for arg in arg_formulas[1:]:
                    result += f"-{arg}"
                return f"({result})"

            elif func_name in ["MULT", "*"]:
                if len(arg_formulas) == 0:
                    return "1"
                elif len(arg_formulas) == 1:
                    return arg_formulas[0]
                return f"({'*'.join(arg_formulas)})"

            elif func_name in ["DIV", "/"]:
                if len(arg_formulas) == 0:
                    return "1"
                elif len(arg_formulas) == 1:
                    return arg_formulas[0]
                result = arg_formulas[0]
                for arg in arg_formulas[1:]:
                    result += f"/{arg}"
                return f"({result})"

            elif func_name == "NEG":
                if len(arg_formulas) == 1:
                    return f"(-{arg_formulas[0]})"
                raise Exception("NEG nécessite exactement un argument")

            elif func_name in ["CONCAT", "&"]:
                return f"({'&'.join(arg_formulas)})"

            elif func_name in ["=", "=="]:
                if len(arg_formulas) == 2:
                    return f"({arg_formulas[0]}={arg_formulas[1]})"
                raise Exception("L'opérateur = nécessite exactement deux arguments")

            elif func_name == "<>":
                if len(arg_formulas) == 2:
                    return f"({arg_formulas[0]}<>{arg_formulas[1]})"
                raise Exception("L'opérateur <> nécessite exactement deux arguments")

            elif func_name == "<":
                if len(arg_formulas) == 2:
                    return f"({arg_formulas[0]}<{arg_formulas[1]})"
                raise Exception("L'opérateur < nécessite exactement deux arguments")

            elif func_name == ">":
                if len(arg_formulas) == 2:
                    return f"({arg_formulas[0]}>{arg_formulas[1]})"
                raise Exception("L'opérateur > nécessite exactement deux arguments")

            elif func_name == "<=":
                if len(arg_formulas) == 2:
                    return f"({arg_formulas[0]}<={arg_formulas[1]})"
                raise Exception("L'opérateur <= nécessite exactement deux arguments")

            elif func_name == ">=":
                if len(arg_formulas) == 2:
                    return f"({arg_formulas[0]}>={arg_formulas[1]})"
                raise Exception("L'opérateur >= nécessite exactement deux arguments")

            elif func_name == "AND":
                return f"AND({','.join(arg_formulas)})"

            elif func_name == "OR":
                return f"OR({','.join(arg_formulas)})"

            elif func_name == "NOT":
                if len(arg_formulas) == 1:
                    return f"NOT({arg_formulas[0]})"
                raise Exception("NOT nécessite exactement un argument")

            elif func_name == "IF":
                if len(args) >= 2:
                    condition = arg_formulas[0]
                    then_value = arg_formulas[1]
                    else_value = arg_formulas[2] if len(arg_formulas) > 2 else '""'
                    return f"IF({condition},{then_value},{else_value})"
                raise Exception("IF nécessite au moins deux arguments")

            else:
                excel_func = self._map_function_name(func_name)
                return f"{excel_func}({','.join(arg_formulas)})"
        else:
            cell_ref = self._replace_cell_references(str(ast), kind_id, strict_range, list_ok)
            # Un littéral négatif nu (ex. "-5") juxtaposé à un opérateur infixe
            # produirait un texte ambigu à l'oeil (ex. "A--5") : on le protège seul.
            if cell_ref.startswith('-'):
                return f"({cell_ref})"
            return cell_ref

    def _map_function_name(self, func_name: str) -> str:
        mapping = {
            # ── Noms internes → Excel anglais ──────────────────────────────
            "MEAN": "AVERAGE",
            # ── Anglais (identité) ─────────────────────────────────────────
            # Maths
            "SUM": "SUM", "MAX": "MAX", "MIN": "MIN",
            "INT": "INT", "MOD": "MOD", "ABS": "ABS",
            "ROUND": "ROUND", "ROUNDUP": "ROUNDUP", "ROUNDDOWN": "ROUNDDOWN",
            "CEILING": "CEILING", "FLOOR": "FLOOR", "TRUNC": "TRUNC",
            "SQRT": "SQRT", "LOG": "LOG", "LN": "LN", "EXP": "EXP", "POWER": "POWER",
            "SIN": "SIN", "COS": "COS", "TAN": "TAN",
            "ASIN": "ASIN", "ACOS": "ACOS", "ATAN": "ATAN", "ATAN2": "ATAN2",
            "SIGN": "SIGN", "PRODUCT": "PRODUCT", "SUMPRODUCT": "SUMPRODUCT",
            "GCD": "GCD", "LCM": "LCM", "FACT": "FACT",
            "COMBIN": "COMBIN", "PERMUT": "PERMUT",
            "DEGREES": "DEGREES", "RADIANS": "RADIANS", "PI": "PI",
            "RAND": "RAND", "RANDBETWEEN": "RANDBETWEEN",
            # Statistiques
            "AVERAGE": "AVERAGE", "MEDIAN": "MEDIAN",
            "STDEV": "STDEV", "STDEVP": "STDEVP",
            "LARGE": "LARGE", "SMALL": "SMALL", "RANK": "RANK", "PERCENTRANK": "PERCENTRANK",
            # Dénombrements et sommes conditionnelles
            "COUNT": "COUNT", "COUNTA": "COUNTA", "COUNTBLANK": "COUNTBLANK",
            "COUNTIF": "COUNTIF", "COUNTIFS": "COUNTIFS",
            "SUMIF": "SUMIF", "SUMIFS": "SUMIFS",
            "AVERAGEIF": "AVERAGEIF", "AVERAGEIFS": "AVERAGEIFS",
            # Logique
            "IF": "IF", "AND": "AND", "OR": "OR", "NOT": "NOT",
            "IFERROR": "IFERROR", "IFS": "IFS",
            # Recherche
            "VLOOKUP": "VLOOKUP", "HLOOKUP": "HLOOKUP",
            "XLOOKUP": "XLOOKUP", "INDEX": "INDEX", "MATCH": "MATCH",
            "OFFSET": "OFFSET", "INDIRECT": "INDIRECT", "ADDRESS": "ADDRESS",
            "CHOOSE": "CHOOSE",
            # Texte
            "LEFT": "LEFT", "RIGHT": "RIGHT", "MID": "MID",
            "LEN": "LEN", "UPPER": "UPPER", "LOWER": "LOWER",
            "PROPER": "PROPER", "TRIM": "TRIM", "REPT": "REPT",
            "CONCATENATE": "CONCATENATE", "CONCAT": "CONCAT", "TEXTJOIN": "TEXTJOIN",
            "SEARCH": "SEARCH", "FIND": "FIND",
            "REPLACE": "REPLACE", "SUBSTITUTE": "SUBSTITUTE",
            "TEXT": "TEXT", "VALUE": "VALUE",
            # Date & heure
            "TODAY": "TODAY", "NOW": "NOW",
            "YEAR": "YEAR", "MONTH": "MONTH", "DAY": "DAY",
            "HOUR": "HOUR", "MINUTE": "MINUTE", "SECOND": "SECOND",
            "DATE": "DATE", "TIME": "TIME", "DATEVALUE": "DATEVALUE",
            "WEEKDAY": "WEEKDAY", "WEEKNUM": "WEEKNUM",
            "EOMONTH": "EOMONTH", "EDATE": "EDATE",
            "NETWORKDAYS": "NETWORKDAYS", "WORKDAY": "WORKDAY",
            # Finances
            "PMT": "PMT", "PV": "PV", "FV": "FV",
            "NPER": "NPER", "RATE": "RATE", "NPV": "NPV", "IRR": "IRR",
        }
        return mapping.get(func_name.upper(), func_name)

    def _make_range_absolute(self, range_ref: str) -> str:
        """Rend une plage absolue pour éviter les ajustements de lignes : Sheet!A1:C100 → Sheet!$A$1:$C$100"""
        m = re.match(r'^(.*!)([A-Z]+)(\d+):([A-Z]+)(\d+)$', range_ref)
        if m:
            sheet_part = m.group(1)
            c1, r1, c2, r2 = m.group(2), m.group(3), m.group(4), m.group(5)
            return f"{sheet_part}${c1}${r1}:${c2}${r2}"
        return range_ref

    @staticmethod
    def _col_letters_to_num(letters: str) -> int:
        num = 0
        for c in letters:
            num = num * 26 + (ord(c) - ord('A') + 1)
        return num

    @staticmethod
    def _col_num_to_letters(num: int) -> str:
        letters = ""
        while num > 0:
            num, rem = divmod(num - 1, 26)
            letters = chr(rem + ord('A')) + letters
        return letters

    def _expand_range_cells(self, sheet: str, start_cell: str, end_cell: str) -> List[str]:
        """Énumère les cellules individuelles d'une plage rectangulaire (ligne par ligne,
        colonne par colonne), pour comparaison/repli — cf. _replace_cell_references."""
        m1 = re.match(r'^\$?([A-Z]+)\$?(\d+)$', start_cell)
        m2 = re.match(r'^\$?([A-Z]+)\$?(\d+)$', end_cell)
        if not m1 or not m2:
            return []
        c1, r1 = self._col_letters_to_num(m1.group(1)), int(m1.group(2))
        c2, r2 = self._col_letters_to_num(m2.group(1)), int(m2.group(2))
        cmin, cmax = min(c1, c2), max(c1, c2)
        rmin, rmax = min(r1, r2), max(r1, r2)
        return [
            f"{sheet}!{self._col_num_to_letters(c)}{r}"
            for r in range(rmin, rmax + 1)
            for c in range(cmin, cmax + 1)
        ]

    _GEOMETRY_PRESERVING_SHEET_RE = re.compile(r'^sheet_data(_\d+)?$')
    _RANGE_LITERAL_RE = re.compile(r'^.+![A-Z]+[0-9]+:[A-Z]+[0-9]+$')

    # Fonctions Excel variadiques qui acceptent une liste plate de cellules séparées par
    # des virgules à la place d'une plage : une plage qui ne se reconstruit pas comme
    # rectangle contigu après export peut y être remplacée par ses cellules énumérées sans
    # changer le résultat. Comparé au nom Excel (post _map_function_name).
    #
    # SUMPRODUCT n'en fait PAS partie et ne doit jamais y être ajouté : ses arguments sont
    # des tableaux à positions appariées, pas une liste de termes. SUMPRODUCT(A1:A3,B1:B3)
    # éclaté en SUMPRODUCT(A1,A2,A3,B1,B2,B3) deviendrait le PRODUIT de six scalaires —
    # une formule syntaxiquement valide au résultat silencieusement faux. Hors
    # _LIST_SAFE_FUNCS, _replace_cell_references lève sur une plage non reconstructible,
    # ce qui est le comportement voulu ici.
    _LIST_SAFE_FUNCS = frozenset({
        "SUM", "AVERAGE", "MAX", "MIN", "PRODUCT",
        "COUNT", "COUNTA", "MEDIAN", "STDEV", "STDEVP",
    })

    # Au-delà de ce nombre, une liste énumérée dépasse les limites d'Excel (255 arguments
    # par fonction, 8192 caractères par formule) : on lève bruyamment plutôt que d'écrire
    # une formule qu'Excel réparerait en silence à l'ouverture.
    _MAX_EXPANDED_RANGE_CELLS = 200

    def _is_geometry_preserving_sheet(self, sheet: str) -> bool:
        """sheet_data/sheet_data_{kind_id} (DatasFixedWritter) préserve les positions
        ligne/colonne d'origine (simple décalage par feuille source) — c'est la SEULE
        feuille de sortie dont on peut garantir qu'une plage contiguë d'origine reste
        contiguë et dans le même ordre après export. Les autres (sheet_hidden,
        sheet_Defaults, sheet_indicators, ...) attribuent leurs colonnes séquentiellement
        selon l'ordre de la base, sans rapport avec les regroupements en plage des
        formules qui les référencent — cf. EXCEL_EXPORT_AUDIT_PHASE3_REPORT.md Bug B."""
        return bool(self._GEOMETRY_PRESERVING_SHEET_RE.match(sheet))

    def _replace_cell_references(self, arg_str: str, kind_id: int = None,
                                  strict_range: bool = False, list_ok: bool = False) -> str:
        range_match = re.match(r"^(.*)!([A-Z]+[0-9]+):([A-Z]+[0-9]+)$", arg_str)
        if range_match:
            sheet_name = range_match.group(1)
            start_cell = range_match.group(2)
            end_cell = range_match.group(3)

            if arg_str in self.cell_mappings:
                return self.cell_mappings[arg_str]

            start_ref = f"{sheet_name}!{start_cell}"
            end_ref = f"{sheet_name}!{end_cell}"
            new_start = self._replace_single_cell_reference(start_ref, kind_id)
            new_end = self._replace_single_cell_reference(end_ref, kind_id)

            naive_range = None
            if ('!' in new_start and '!' in new_end and
                    new_start.split('!')[0] == new_end.split('!')[0]):
                new_sheet = new_start.split('!')[0]
                new_start_cell = new_start.split('!')[1]
                new_end_cell = new_end.split('!')[1]
                naive_range = f"{new_sheet}!{new_start_cell}:{new_end_cell}"

            # Validation systématique : la reconstruction naïve ci-dessus (résoudre
            # seulement début/fin) suppose que les cellules d'origine de la plage restent
            # contiguës et dans le même ordre relatif dans le classeur exporté — vrai
            # uniquement pour les feuilles qui préservent la géométrie d'origine
            # (_is_geometry_preserving_sheet), pas garanti pour les autres (numérotation
            # séquentielle par writer). On compare donc systématiquement à la résolution
            # cellule par cellule plutôt que de supposer la contiguïté.
            original_members = self._expand_range_cells(sheet_name, start_cell, end_cell)
            resolved_members = [self._replace_single_cell_reference(c, kind_id) for c in original_members]

            naive_matches = False
            if naive_range is not None:
                naive_sheet, naive_bounds = naive_range.split('!', 1)
                naive_start_cell, naive_end_cell = naive_bounds.split(':')
                expected_members = self._expand_range_cells(naive_sheet, naive_start_cell, naive_end_cell)
                # Comparaison indifférente aux "$" (référence absolue vs relative) : seule
                # l'adresse de cellule compte ici, pas son formatage absolu/relatif.
                naive_matches = (
                    [m.replace('$', '') for m in expected_members] ==
                    [m.replace('$', '') for m in resolved_members]
                )

            if naive_matches:
                return naive_range

            if strict_range:
                # Utilisé comme tableau (VLOOKUP/HLOOKUP) : une liste de cellules n'est
                # pas substituable, et la plage reconstruite est fausse — échouer
                # bruyamment plutôt que produire une formule silencieusement incorrecte
                # (cf. EXCEL_EXPORT_AUDIT_PHASE3_REPORT.md Bug B, kind 4/kind 8).
                raise ValueError(
                    f"Plage {arg_str!r} utilisée comme tableau (VLOOKUP/HLOOKUP) mais ses "
                    f"cellules d'origine ne restent pas contiguës/dans le même ordre après "
                    f"export : reconstruction naïve={naive_range!r}, "
                    f"cellules réellement résolues={resolved_members!r}. Seule une plage "
                    f"issue de sheet_data (feuille dont l'écriture préserve les positions "
                    f"d'origine) peut être utilisée comme tableau ; ce n'est pas le cas ici."
                )

            if resolved_members:
                if not list_ok:
                    # La plage ne se reconstruit pas comme rectangle contigu ET on n'est
                    # pas dans une fonction variadique où une liste de cellules séparées
                    # par des virgules est une substitution valide (SUM et assimilées).
                    # L'y laisser produirait une formule syntaxiquement fausse — opérande
                    # d'un opérateur infixe, ou argument à position fixe (SUMIF, INDEX,
                    # MATCH, OFFSET...). On lève plutôt que de corrompre en silence :
                    # extension du Bug B (jusqu'ici couvert seulement pour VLOOKUP/HLOOKUP).
                    raise ValueError(
                        f"Plage {arg_str!r} non reconstructible comme plage contiguë après "
                        f"export et utilisée hors d'une fonction acceptant une liste de "
                        f"cellules : cellules résolues={resolved_members!r}. Une liste "
                        f"séparée par des virgules n'y serait pas syntaxiquement valide."
                    )
                if len(resolved_members) > self._MAX_EXPANDED_RANGE_CELLS:
                    # Trop de cellules pour une liste énumérée : au-delà, Excel réparerait
                    # le fichier en silence (255 arguments / 8192 caractères).
                    raise ValueError(
                        f"Plage {arg_str!r} éclatée en {len(resolved_members)} cellules "
                        f"(> {self._MAX_EXPANDED_RANGE_CELLS}) : dépasse les limites "
                        f"d'Excel. Agréger en amont ou préserver la contiguïté de la plage."
                    )
                # Repli sûr pour un usage en liste d'arguments (SUM, AVERAGE, ...) :
                # substituer par les cellules individuelles résolues, jointes par virgule.
                return ','.join(resolved_members)

            return self._make_range_absolute(arg_str)

        return self._replace_single_cell_reference(arg_str, kind_id)

    def _replace_single_cell_reference(self, arg_str: str, kind_id: int = None) -> str:
        stripped = arg_str.strip()
        try:
            float(stripped.replace(',', '.'))
            return arg_str
        except ValueError:
            if stripped in ['""', "''", '']:
                return arg_str

        result = arg_str
        max_depth = 5
        seen = set()

        for _ in range(max_depth):
            if result in seen:
                break
            seen.add(result)

            # Clé qualifiée par kind_id d'abord : en mode multi-kind, un même
            # excel_simple_name/simplified_name brut peut désigner des champs
            # différents selon le kind (classeurs Excel d'origine distincts qui
            # réutilisent les mêmes adresses) — cf. EXCEL_EXPORT_AUDIT_PHASE1_REPORT.md
            # §2.2/2.3. La clé nue reste tentée en repli (mode kind unique, ou nom
            # réellement partagé/non ambigu, ex. un input mutualisé entre kinds).
            if kind_id is not None:
                qualified = f"kind_{kind_id}_{result}"
                if qualified in self.cell_mappings:
                    next_value = self.cell_mappings[qualified]
                    if '!' in next_value and next_value != result:
                        return next_value
                    result = next_value
                    continue

            if result in self.cell_mappings:
                next_value = self.cell_mappings[result]
                if '!' in next_value and next_value != result:
                    return next_value
                result = next_value
                continue

            search_variants = [
                result,
                result.strip(),
                result.replace('$', ''),
            ]
            if '!' not in result:
                # Référence sans feuille (ex: nom simplifié d'un input) :
                # tenter les variantes de casse uniquement pour ce cas
                search_variants += [
                    result.lower(),
                    result.upper(),
                    result.replace(' ', '_'),
                    result.replace('.', '_'),
                ]
            # Ne pas décomposer sheet!cell en variantes partielles :
            # cela pourrait matcher un mapping appartenant à une autre
            # référence ayant la même adresse de cellule dans une autre feuille.

            found = False
            if kind_id is not None:
                for variant in search_variants:
                    qualified = f"kind_{kind_id}_{variant}"
                    if qualified in self.cell_mappings:
                        next_value = self.cell_mappings[qualified]
                        if next_value != result:
                            result = next_value
                            found = True
                            break
            if not found:
                for variant in search_variants:
                    if variant in self.cell_mappings:
                        next_value = self.cell_mappings[variant]
                        if next_value != result:
                            result = next_value
                            found = True
                            break

            if found:
                continue
            break

        if result != arg_str and '!' in result:
            return result

        if result != arg_str:
            logger.debug(f"Résolution partielle : '{arg_str}' -> '{result}'")
            return result

        logger.warning(f"Référence non convertie : '{arg_str}' ({len(self.cell_mappings)} mappings disponibles)")
        return arg_str
