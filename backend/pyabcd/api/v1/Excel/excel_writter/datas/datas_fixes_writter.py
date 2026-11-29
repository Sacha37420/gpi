from ..types import ExcelElement
from typing import List, Dict, Tuple, Any, Optional
import openpyxl
import re
import json
import logging

logger = logging.getLogger(__name__)


class DatasFixedWritter:
    def __init__(self, fixed_datas: List[ExcelElement], metadatas: list,
                 workbook: openpyxl.Workbook, kind_id: Optional[int] = None):
        self.fixed_datas = fixed_datas
        self.workbook = workbook
        self.mapping: Dict[Tuple[int, str], str] = {}

        # Grouper les métadonnées par (kind_id, feuille source). Plusieurs kinds partagent
        # le même nom de feuille d'origine (ex. "sheet_Data" utilisé par 6 des 9 kinds,
        # vérifié en base) : grouper par le seul nom de feuille mélangerait les métadonnées
        # de kinds différents dans la feuille de sortie de chacun (cf.
        # EXCEL_EXPORT_AUDIT_PHASE1_REPORT.md §2.4 — confirmé concrètement sur un export réel,
        # des libellés du kind 2 retrouvés dans la feuille de sortie du kind 1).
        self.metadata_by_kind_sheet: Dict[Tuple[Optional[int], str], list] = {}
        for meta in (metadatas or []):
            self.metadata_by_kind_sheet.setdefault((meta.get('kind_id'), meta['sheet']), []).append(meta)

        # kind_ids à traiter : depuis les datas fixes, complété par le kind_id explicite
        kind_ids_set = {d.kind_id for d in self.fixed_datas if d.kind_id is not None}
        if kind_id is not None:
            kind_ids_set.add(kind_id)
        self.kind_ids = list(kind_ids_set)

        for k in self.kind_ids:
            self._process_kind_id(k)

    def _process_kind_id(self, kind_id: int):
        kind_datas = [data for data in self.fixed_datas if data.kind_id == kind_id]

        # Calculer max_row par feuille en tenant compte des cellules data ET des métadonnées
        sheet_max_rows: Dict[str, int] = {}

        for data in kind_datas:
            sheet = self._get_sheet_from_name(data.excel_simple_name)
            _, row = self._get_col_row_from_name(data.excel_simple_name)
            if sheet and row:
                sheet_max_rows[sheet] = max(sheet_max_rows.get(sheet, 0), row)

        for (meta_kind_id, sheet_name), metas in self.metadata_by_kind_sheet.items():
            if meta_kind_id != kind_id:
                continue
            for meta in metas:
                row = int(meta['row'])
                sheet_max_rows[sheet_name] = max(sheet_max_rows.get(sheet_name, 0), row)

        if not sheet_max_rows:
            return

        sheet_name = "sheet_data" if len(self.kind_ids) == 1 else f"sheet_data_{kind_id}"
        if sheet_name not in self.workbook.sheetnames:
            self.workbook.create_sheet(sheet_name)
        sheet = self.workbook[sheet_name]

        # Évaluation de toutes les valeurs fixes en une passe (gère les formules constantes)
        computed_values = self._compute_all_values(kind_datas)

        # Itération déterministe sur les feuilles sources (ordre alphabétique)
        offset = 0
        for original_sheet, max_row in sorted(sheet_max_rows.items()):

            # Écriture des cellules de données
            sheet_datas = [
                data for data in kind_datas
                if self._get_sheet_from_name(data.excel_simple_name) == original_sheet
            ]
            for data in sheet_datas:
                original_col, original_row = self._get_col_row_from_name(data.excel_simple_name)
                if original_col and original_row:
                    new_row = offset + original_row
                    value = computed_values.get(data.excel_simple_name, 0)
                    sheet.cell(row=new_row, column=original_col, value=value)
                    new_cell_ref = f"{sheet_name}!{self._col_num_to_letter(original_col)}{new_row}"
                    self.mapping[(kind_id, data.excel_simple_name)] = new_cell_ref

            # Écriture des cellules de métadonnées (même offset → même position relative),
            # uniquement celles du kind en cours de traitement.
            for meta in self.metadata_by_kind_sheet.get((kind_id, original_sheet), []):
                meta_col = int(meta['col'])
                meta_row = int(meta['row'])
                new_row = offset + meta_row
                sheet.cell(row=new_row, column=meta_col, value=self._parse_meta_value(meta['value']))

            offset += max_row

    def _parse_meta_value(self, raw: str) -> Any:
        """Tente de restituer le type d'origine (int, float, str) depuis la valeur stockée en TEXT."""
        if raw is None:
            return ""
        try:
            f = float(raw)
            return int(f) if f == int(f) else f
        except (ValueError, TypeError):
            return raw

    def _compute_all_values(self, kind_datas: List[ExcelElement]) -> Dict[str, Any]:
        """
        Évalue toutes les datas fixed via ExcelCalculator sans inputs.
        Les datas fixed ne dépendent pas d'inputs (cf. DataSplitter),
        mais peuvent se référencer entre elles — ExcelCalculator résout ça itérativement.
        """
        from ....Excel.ExcelCalculator import ExcelCalculator

        calculations = {}
        for data in kind_datas:
            if data.calculation is not None:
                try:
                    calc = json.loads(data.calculation) if isinstance(data.calculation, str) else data.calculation
                except Exception:
                    calc = data.calculation
                calculations[data.excel_simple_name] = calc

        if not calculations:
            return {}

        try:
            calculator = ExcelCalculator(inputs={}, calculations=calculations)
            result = calculator.calculate()
            values = result.get('calculated_values', {})
            return {k: ("" if v is None else v) for k, v in values.items()}
        except Exception as e:
            logger.warning(f"ExcelCalculator échoué pour les datas fixes : {e}")
            return {
                data.excel_simple_name: self._decode_json_recursive(data.calculation)
                for data in kind_datas
                if data.calculation is not None
            }

    def _get_sheet_from_name(self, excel_simple_name: str) -> str:
        if '!' in excel_simple_name:
            return excel_simple_name.split('!')[0]
        return "default_sheet"

    def _get_col_row_from_name(self, excel_simple_name: str) -> Tuple[int, int]:
        cell_part = excel_simple_name.split('!')[1] if '!' in excel_simple_name else excel_simple_name
        match = re.match(r'([A-Z]+)(\d+)', cell_part)
        if match:
            col_letters, row_num = match.groups()
            return self._letter_to_col_num(col_letters), int(row_num)
        return 0, 0

    def _letter_to_col_num(self, col_letters: str) -> int:
        col_num = 0
        for char in col_letters:
            col_num = col_num * 26 + (ord(char) - ord('A') + 1)
        return col_num

    def _col_num_to_letter(self, col_num: int) -> str:
        col_str = ""
        while col_num > 0:
            col_num, remainder = divmod(col_num - 1, 26)
            col_str = chr(remainder + ord('A')) + col_str
        return col_str

    def _decode_json_recursive(self, value) -> Any:
        current = value
        while isinstance(current, str):
            try:
                current = json.loads(current)
            except (json.JSONDecodeError, ValueError):
                break
        return "" if current is None else current

    def get_mapping(self) -> Dict[Tuple[int, str], str]:
        return self.mapping
