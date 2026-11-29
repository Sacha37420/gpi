from ..types import ExcelElement
from ..formula_generator import FormulaGenerator
from ..formula_row_shift import adjust_row_number
from typing import List, Dict, Tuple
import openpyxl
import re
import logging

logger = logging.getLogger(__name__)


class IndicatorsWritter:
    def __init__(self, indicators: List[ExcelElement],
                 input_mapping: Dict[int, Dict[str, str]], data_mapping: Dict[Tuple[int, str], str],
                 default_mapping: Dict[Tuple[int, str], str], calculated_mapping: Dict[Tuple[int, str], str],
                 excel_simple_to_simplified: Dict[str, str],
                 workbook: openpyxl.Workbook):
        self.indicators = indicators
        self.input_mapping = input_mapping
        self.data_mapping = data_mapping
        self.default_mapping = default_mapping
        self.calculated_mapping = calculated_mapping
        self.excel_simple_to_simplified = excel_simple_to_simplified
        self.workbook = workbook

        self.formula_generator = FormulaGenerator()
        self._setup_formula_mappings()

        self.indicators_mapping: Dict[Tuple[int, str], str] = {}
        self._process_by_kind_id()

    def _setup_formula_mappings(self):
        self.formula_generator.add_mapping_category(self.excel_simple_to_simplified)
        for kind_id, kind_mapping in self.input_mapping.items():
            self.formula_generator.add_mapping_category(kind_mapping, f"input_{kind_id}")
        absolute_data_mapping = {k: self._make_absolute(v) for k, v in self.data_mapping.items()}
        self.formula_generator.add_mapping_category(absolute_data_mapping, "data")
        self.formula_generator.add_mapping_category(self.default_mapping, "default")
        self.formula_generator.add_mapping_category(self.calculated_mapping, "calculated")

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

    def _process_by_kind_id(self):
        indicators_by_kind: Dict[int, List[ExcelElement]] = {}
        for indicator in self.indicators:
            indicators_by_kind.setdefault(indicator.kind_id, []).append(indicator)

        kind_ids = list(indicators_by_kind.keys())

        for kind_id in kind_ids:
            sheet_name = "sheet_indicators" if len(kind_ids) == 1 else f"sheet_indicators_{kind_id}"
            if sheet_name not in self.workbook.sheetnames:
                self.workbook.create_sheet(sheet_name)
            sheet = self.workbook[sheet_name]

            # Garde-fou : sheet_Inputs n'existe que si des inputs ont été écrits
            # (InputWritter). Des indicateurs sans inputs (rare) provoquaient
            # sinon un KeyError qui faisait échouer tout l'export.
            if "sheet_Inputs" in self.workbook.sheetnames:
                num_data_rows = self.workbook["sheet_Inputs"].max_row - 1
            else:
                logger.warning(
                    "sheet_Inputs absente pour le kind %s : aucun input, "
                    "num_data_rows par défaut = 1", kind_id
                )
                num_data_rows = 1

            # Phase 1 : créer les mappings préventifs
            col = 1
            for indicator in indicators_by_kind[kind_id]:
                cell_ref = f"{sheet_name}!{self._col_num_to_letter(col)}2"
                self.formula_generator.add_element_mapping(indicator, cell_ref, "indicator")
                col += 1

            # Phase 2 : écrire les formules
            col = 1
            for indicator in indicators_by_kind[kind_id]:
                sheet.cell(row=1, column=col).value = indicator.name or indicator.excel_simple_name

                formula = self.formula_generator.convert_calculation_to_formula(indicator.calculation, kind_id)
                base_formula_str = f"={formula}" if formula else ""

                for row_idx in range(2, 2 + num_data_rows):
                    if base_formula_str:
                        sheet.cell(row=row_idx, column=col).value = self._adjust_row_number(base_formula_str, row_idx)
                    else:
                        sheet.cell(row=row_idx, column=col).value = ""

                self.indicators_mapping[(kind_id, indicator.excel_simple_name)] = f"{sheet_name}!{self._col_num_to_letter(col)}2"
                col += 1

    def _col_num_to_letter(self, col_num: int) -> str:
        col_str = ""
        while col_num > 0:
            col_num, remainder = divmod(col_num - 1, 26)
            col_str = chr(remainder + ord('A')) + col_str
        return col_str

    def get_indicators_mapping(self) -> Dict[Tuple[int, str], str]:
        return self.indicators_mapping
