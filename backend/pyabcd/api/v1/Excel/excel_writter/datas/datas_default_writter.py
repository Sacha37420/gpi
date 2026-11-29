from ..types import ExcelElement
from ..formula_generator import FormulaGenerator
from ..formula_row_shift import adjust_row_number
from typing import List, Dict, Tuple
import openpyxl
import re
import logging

logger = logging.getLogger(__name__)


class DatasDefaultWritter:
    def __init__(self, default_datas: List[ExcelElement], inputs: List[ExcelElement],
                 input_mapping: Dict[int, Dict[str, str]], data_mapping: Dict[Tuple[int, str], str],
                 excel_simple_to_simplified: Dict[str, str],
                 workbook: openpyxl.Workbook,
                 indicators_mapping: Dict[Tuple[int, str], str] = None):
        self.default_datas = default_datas
        self.inputs = inputs
        self.input_mapping = input_mapping
        self.data_mapping = data_mapping
        self.excel_simple_to_simplified = excel_simple_to_simplified
        self.workbook = workbook
        # Positions des indicateurs pré-calculées par
        # Excel_writter._precompute_indicators_mapping — cf. DatasCalculatedWritter,
        # même besoin (rare) qu'une donnée référence exceptionnellement un indicateur.
        self.indicators_mapping = indicators_mapping or {}

        self.default_to_input: Dict[ExcelElement, ExcelElement] = {}
        self._link_defaults_to_inputs()

        self.formula_generator = FormulaGenerator()
        self._setup_formula_mappings()

        self.formulas: Dict[ExcelElement, str] = {}
        self._write_sheet()

    def _extract_column_from_excel_ref(self, excel_ref: str) -> str:
        if '!' in excel_ref:
            _, cell_part = excel_ref.split('!', 1)
        else:
            cell_part = excel_ref
        match = re.match(r'^([A-Z]+)', cell_part)
        return match.group(1) if match else ''

    def _link_defaults_to_inputs(self):
        inputs_by_kind: Dict = {}
        defaults_by_kind: Dict = {}

        for inp in self.inputs:
            inputs_by_kind.setdefault(inp.kind_id, []).append(inp)
        for default in self.default_datas:
            defaults_by_kind.setdefault(default.kind_id, []).append(default)

        for kind_id in set(inputs_by_kind.keys()) & set(defaults_by_kind.keys()):
            # Index colonne -> input. L'appariement défaut->input se fait sur la
            # seule lettre de colonne (héritage du format source). Le dict en
            # compréhension d'origine gardait silencieusement le DERNIER input
            # d'une colonne partagée ; on construit désormais l'index en
            # détectant la collision et en gardant le PREMIER, de façon
            # déterministe et tracée. La clé réellement correcte (colonne seule ?
            # feuille+colonne ? nom ?) dépend du format source et reste à trancher.
            input_by_column: Dict[str, ExcelElement] = {}
            for inp in inputs_by_kind[kind_id]:
                col = self._extract_column_from_excel_ref(inp.excel_simple_name)
                if not col:
                    continue
                if col in input_by_column:
                    logger.warning(
                        "Appariement défaut->input ambigu (kind %s) : la colonne %s "
                        "est portée par plusieurs inputs (%r conservé, %r ignoré).",
                        kind_id, col, input_by_column[col].excel_simple_name,
                        inp.excel_simple_name
                    )
                    continue
                input_by_column[col] = inp

            for default in defaults_by_kind[kind_id]:
                default_column = self._extract_column_from_excel_ref(default.excel_simple_name)
                if default_column and default_column in input_by_column:
                    self.default_to_input[default] = input_by_column[default_column]

    def _setup_formula_mappings(self):
        self.formula_generator.add_mapping_category(self.excel_simple_to_simplified)
        for kind_id, kind_mapping in self.input_mapping.items():
            self.formula_generator.add_mapping_category(kind_mapping, f"input_{kind_id}")
        absolute_data_mapping = {k: self._make_absolute(v) for k, v in self.data_mapping.items()}
        self.formula_generator.add_mapping_category(absolute_data_mapping, "data")
        self.formula_generator.add_mapping_category(self.indicators_mapping, "indicator")

    def _adjust_row_number(self, formula: str, target_row: int) -> str:
        # Délègue à la fonction partagée (cf. formula_row_shift) : la version regex
        # globale d'origine décalait aussi les chiffres des noms de fonction
        # (ATAN2, LOG10) et des chaînes littérales, cassant la formule.
        return adjust_row_number(formula, target_row)

    def _make_absolute(self, cell_ref: str) -> str:
        if '!' in cell_ref:
            sheet, cell = cell_ref.split('!', 1)
            match = re.match(r'([A-Z]+)(\d+)', cell)
            if match:
                col, row = match.groups()
                return f"{sheet}!${col}${row}"
        return cell_ref

    def _build_formulas_for_defaults(self, defaults_list):
        for default in defaults_list:
            try:
                if default.calculation:
                    formula = self.formula_generator.convert_calculation_to_formula(
                        default.calculation, default.kind_id
                    )
                    self.formulas[default] = formula or ""
                else:
                    self.formulas[default] = ""
            except Exception as e:
                logger.warning(f"Erreur formule pour {default.excel_simple_name}: {e}")
                self.formulas[default] = ""

    def _write_sheet(self):
        self.default_mapping = {}

        inputs_by_kind: Dict = {}
        defaults_by_kind: Dict = {}
        for inp in self.inputs:
            inputs_by_kind.setdefault(inp.kind_id, []).append(inp)
        for default in self.default_datas:
            defaults_by_kind.setdefault(default.kind_id, []).append(default)

        kind_ids = list(set(inputs_by_kind.keys()) | set(defaults_by_kind.keys()))

        for kind_id in kind_ids:
            sheet_name = "sheet_Defaults" if len(kind_ids) == 1 else f"sheet_Defaults_{kind_id}"
            if sheet_name not in self.workbook.sheetnames:
                self.workbook.create_sheet(sheet_name)
            sheet = self.workbook[sheet_name]

            # Garde-fou : sheet_Inputs peut manquer si aucun input n'a été écrit.
            if "sheet_Inputs" in self.workbook.sheetnames:
                num_data_rows = self.workbook["sheet_Inputs"].max_row - 1
            else:
                logger.warning(
                    "sheet_Inputs absente pour le kind %s : num_data_rows par défaut = 1",
                    kind_id
                )
                num_data_rows = 1

            kind_inputs = inputs_by_kind.get(kind_id, [])
            kind_defaults = defaults_by_kind.get(kind_id, [])

            input_to_col: Dict[ExcelElement, int] = {}
            col = 1
            for inp in kind_inputs:
                input_to_col[inp] = col
                sheet.cell(row=1, column=col).value = inp.name or inp.excel_simple_name
                col += 1

            if kind_defaults:
                for default in kind_defaults:
                    if default in self.default_to_input:
                        input_elem = self.default_to_input[default]
                        if input_elem in input_to_col:
                            real_col = input_to_col[input_elem]
                            cell_ref = f"{sheet_name}!{self._col_num_to_letter(real_col)}2"
                            self.formula_generator.add_element_mapping(default, cell_ref, "default")

                self._build_formulas_for_defaults(kind_defaults)

            for default in kind_defaults:
                if default in self.default_to_input:
                    input_elem = self.default_to_input[default]
                    if input_elem in input_to_col:
                        col = input_to_col[input_elem]
                        cell_ref = f"{sheet_name}!{self._col_num_to_letter(col)}2"

                        formula = self.formulas.get(default, "")
                        if formula and formula.strip():
                            base_formula_str = f"={formula}"
                        else:
                            # **Une cellule vide, pas un libellé.** Le repli
                            # précédent écrivait le nom de la grandeur — ou le
                            # mot « DEFAULT » — dans une colonne de *valeurs* :
                            # à la relecture du classeur, ce texte se présentait
                            # comme la valeur par défaut du champ, et rien ne
                            # disait que la formule manquait. Un trou se voit et
                            # se corrige ; un libellé déguisé en valeur, non.
                            base_formula_str = ""
                            logger.error(
                                "Aucune formule de consolidation pour %s "
                                "(champ « %s ») : la colonne est laissée vide "
                                "dans le classeur exporté, pour ne pas faire "
                                "passer un libellé pour une valeur.",
                                default.excel_simple_name, default.name)

                        for row_idx in range(2, 2 + num_data_rows):
                            if base_formula_str.startswith('='):
                                sheet.cell(row=row_idx, column=col).value = self._adjust_row_number(base_formula_str, row_idx)
                            else:
                                sheet.cell(row=row_idx, column=col).value = base_formula_str

                        self.default_mapping[(kind_id, default.excel_simple_name)] = cell_ref

    def _col_num_to_letter(self, col_num: int) -> str:
        col_str = ""
        while col_num > 0:
            col_num, remainder = divmod(col_num - 1, 26)
            col_str = chr(remainder + ord('A')) + col_str
        return col_str

    def get_default_mapping(self) -> Dict[Tuple[int, str], str]:
        return self.default_mapping
