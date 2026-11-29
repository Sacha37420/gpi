from ..types import ExcelElement
from ..formula_generator import FormulaGenerator
from ..formula_row_shift import adjust_row_number
from typing import List, Dict, Tuple
import re
import openpyxl
import logging

logger = logging.getLogger(__name__)


class DatasCalculatedWritter:
    def __init__(self, calculated_datas: List[ExcelElement], inputs: List[ExcelElement],
                 input_mapping: Dict[int, Dict[str, str]], data_mapping: Dict[Tuple[int, str], str],
                 default_mapping: Dict[Tuple[int, str], str], excel_simple_to_simplified: Dict[str, str],
                 workbook: openpyxl.Workbook,
                 indicators_mapping: Dict[Tuple[int, str], str] = None):
        self.calculated_datas = calculated_datas
        self.inputs = inputs
        self.input_mapping = input_mapping
        self.data_mapping = data_mapping
        self.default_mapping = default_mapping
        self.excel_simple_to_simplified = excel_simple_to_simplified
        self.workbook = workbook
        # Positions (pas encore les formules) des indicateurs, pré-calculées par
        # Excel_writter._precompute_indicators_mapping — permet à une donnée calculée de
        # référencer exceptionnellement un indicateur du même kind (cf. DataSplitter).
        self.indicators_mapping = indicators_mapping or {}

        self.formula_generator = FormulaGenerator()
        self._setup_formula_mappings()

        self.calculated_mapping: Dict[Tuple[int, str], str] = {}
        self._process_by_kind_id()

    def _setup_formula_mappings(self):
        self.formula_generator.add_mapping_category(self.excel_simple_to_simplified)

        for kind_id, kind_mapping in self.input_mapping.items():
            self.formula_generator.add_mapping_category(kind_mapping, f"input_{kind_id}")

        absolute_data_mapping = {k: self._make_absolute(v) for k, v in self.data_mapping.items()}
        self.formula_generator.add_mapping_category(absolute_data_mapping, "data")

        self.formula_generator.add_mapping_category(self.default_mapping, "default")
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

    def _process_by_kind_id(self):
        datas_by_kind: Dict[int, List[ExcelElement]] = {}
        for data in self.calculated_datas:
            datas_by_kind.setdefault(data.kind_id, []).append(data)

        kind_ids = list(datas_by_kind.keys())

        for kind_id in kind_ids:
            sheet_name = "sheet_hidden" if len(kind_ids) == 1 else f"sheet_hidden_{kind_id}"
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

            # Phase 1 : créer les mappings préventifs pour que les datas se référencent entre elles
            col = 1
            for data in datas_by_kind[kind_id]:
                cell_ref = f"{sheet_name}!{self._col_num_to_letter(col)}2"
                self.formula_generator.add_element_mapping(data, cell_ref, "calculated")
                col += 1

            # Phase 2 : écrire les en-têtes et formules
            col = 1
            for data in datas_by_kind[kind_id]:
                # Fallback : si name absent, afficher la feuille d'origine plutôt que la
                # référence complète "sheet_hidden!A2" issue d'un re-import.
                if data.name:
                    header = data.name
                elif data.excel_simple_name and '!' in data.excel_simple_name:
                    orig_sheet, cell_part = data.excel_simple_name.split('!', 1)
                    # Si l'excel_simple_name pointe déjà vers notre feuille de sortie
                    # (cycle import/export), afficher juste l'adresse de cellule.
                    header = cell_part if orig_sheet == sheet_name else orig_sheet
                else:
                    header = data.excel_simple_name
                sheet.cell(row=1, column=col).value = header

                formula = self.formula_generator.convert_calculation_to_formula(data.calculation, kind_id)
                base_formula_str = f"={formula}" if formula else (data.name or data.excel_simple_name)

                for row_idx in range(2, 2 + num_data_rows):
                    if base_formula_str.startswith('='):
                        sheet.cell(row=row_idx, column=col).value = self._adjust_row_number(base_formula_str, row_idx)
                    else:
                        sheet.cell(row=row_idx, column=col).value = base_formula_str

                cell_ref = f"{sheet_name}!{self._col_num_to_letter(col)}2"
                self.calculated_mapping[(kind_id, data.excel_simple_name)] = cell_ref
                col += 1

    def _col_num_to_letter(self, col_num: int) -> str:
        col_str = ""
        while col_num > 0:
            col_num, remainder = divmod(col_num - 1, 26)
            col_str = chr(remainder + ord('A')) + col_str
        return col_str

    def get_calculated_mapping(self) -> Dict[Tuple[int, str], str]:
        return self.calculated_mapping
