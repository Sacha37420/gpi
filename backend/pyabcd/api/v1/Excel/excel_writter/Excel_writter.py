from ...Database.BDD import database
from .types import ExcelElement, SourceType, ElementStatus
from ...Utils.references import global_tables
from .inputs.inputs_writter import InputWritter
from .datas.data_splitter import DataSplitter
from .datas.datas_fixes_writter import DatasFixedWritter
from .datas.datas_default_writter import DatasDefaultWritter
from .datas.datas_calculated_writter import DatasCalculatedWritter
from .Indicators.indicators_writter import IndicatorsWritter
from typing import List, Dict, Any, Tuple
import openpyxl
import io
import logging

logger = logging.getLogger(__name__)


class Excel_writter:
    def __init__(self, schema: str, excel_file_path: str = None, kind_id: int = None,
                 group_id: int = None, create_new: bool = False,
                 workbook: openpyxl.Workbook = None):
        self.schema = schema
        self.kind_id = kind_id
        self.group_id = group_id
        self.excel_file_path = excel_file_path
        self.create_new = create_new

        if workbook is not None:
            # Classeur fourni par l'appelant (ex. modèle .xlsm chargé avec
            # keep_vba=True pour l'export « valeurs (VBA) ») : on écrit dedans
            # sans en créer ni en charger un autre. Aucune sauvegarde de chemin
            # ici (excel_file_path reste None) : c'est l'appelant qui sérialise.
            self.workbook = workbook
        elif create_new:
            self.workbook = openpyxl.Workbook()
            if "Sheet" in self.workbook.sheetnames:
                self.workbook.remove(self.workbook["Sheet"])
        else:
            if not excel_file_path:
                raise ValueError("excel_file_path doit être fourni si create_new=False")
            self.workbook = openpyxl.load_workbook(excel_file_path)

        self.elements: List[ExcelElement] = []
        self.input_mapping: Dict[int, Dict[str, str]] = {}
        self.excel_simple_to_simplified: Dict[Tuple[int, str], str] = {}
        self.data_mapping: Dict[Tuple[int, str], str] = {}
        self.default_mapping: Dict[Tuple[int, str], str] = {}
        self.calculated_mapping: Dict[Tuple[int, str], str] = {}
        self.indicators_mapping: Dict[Tuple[int, str], str] = {}

        self._load_inputs()
        self._load_datas()
        self._load_indicators()

        logger.info(
            f"Chargé {len(self.get_elements_by_src(SourceType.INPUT))} inputs, "
            f"{len(self.get_elements_by_src(SourceType.DATA))} datas, "
            f"{len(self.get_elements_by_src(SourceType.INDICATOR))} indicators"
        )

        inputs = self.get_elements_by_src(SourceType.INPUT)
        datas = self.get_elements_by_src(SourceType.DATA)
        indicators_elements = self.get_elements_by_src(SourceType.INDICATOR)
        self.data_splitter = DataSplitter(inputs, datas, indicators_elements)

        for data in datas:
            data.status = self.data_splitter.status.get(data.excel_simple_name, data.status)

        self._write_inputs_sheets()
        self._write_fixed_datas_sheets()
        self._precompute_indicators_mapping()
        self._write_default_datas_sheets()
        self._write_calculated_datas_sheets()
        self._write_indicators_sheets()

        if self.excel_file_path and not self.create_new:
            self.workbook.save(self.excel_file_path)

    def _write_inputs_sheets(self):
        inputs = self.get_elements_by_src(SourceType.INPUT)
        if inputs:
            input_writter = InputWritter(inputs, self.workbook, self.schema, self.group_id)
            self.input_mapping = input_writter.get_mapping()
            self.excel_simple_to_simplified = input_writter.get_excel_simple_to_simplified_mapping()

    def _load_metadatas(self) -> list:
        """Charge les cellules d'affichage stockées pour ce kind_id."""
        meta_db = database("metadatas")
        if not meta_db.exist():
            return []
        filter_cond = [["kind_id", "=", self.kind_id]] if self.kind_id is not None else []
        return meta_db.get().get_rows_where(filter_cond)

    def _write_fixed_datas_sheets(self):
        fixed_datas = self.get_fixed_datas()
        metadatas = self._load_metadatas()
        if fixed_datas or metadatas:
            datas_fixed_writter = DatasFixedWritter(fixed_datas, metadatas, self.workbook, self.kind_id)
            self.data_mapping = datas_fixed_writter.get_mapping()

    def _precompute_indicators_mapping(self):
        """
        Pré-assigne les positions de cellule des indicateurs (adresse uniquement, aucune
        formule écrite) avant l'écriture des données par défaut/calculées. Une donnée peut
        exceptionnellement dépendre d'un indicateur du même kind (cf. DataSplitter,
        EXCEL_EXPORT_AUDIT_PHASE4_REPORT.md §3) ; sans ce pré-calcul, cette référence en
        avant serait irrésolvable au moment d'écrire la donnée (IndicatorsWritter n'aurait
        pas encore tourné). IndicatorsWritter recalcule exactement la même chose (même
        regroupement par kind_id, même ordre, même numérotation de colonne) au moment
        d'écrire les formules réelles — ce n'est qu'une réservation d'adresses, pas une
        duplication de logique métier.
        """
        indicators = self.get_elements_by_src(SourceType.INDICATOR)
        if not indicators:
            return
        indicators_by_kind: Dict[int, List[ExcelElement]] = {}
        for indicator in indicators:
            indicators_by_kind.setdefault(indicator.kind_id, []).append(indicator)
        kind_ids = list(indicators_by_kind.keys())
        mapping: Dict[Tuple[int, str], str] = {}
        for kind_id in kind_ids:
            sheet_name = "sheet_indicators" if len(kind_ids) == 1 else f"sheet_indicators_{kind_id}"
            for col, indicator in enumerate(indicators_by_kind[kind_id], start=1):
                mapping[(kind_id, indicator.excel_simple_name)] = f"{sheet_name}!{self._col_num_to_letter(col)}2"
        self.indicators_mapping = mapping

    def _col_num_to_letter(self, col_num: int) -> str:
        col_str = ""
        while col_num > 0:
            col_num, remainder = divmod(col_num - 1, 26)
            col_str = chr(remainder + ord('A')) + col_str
        return col_str

    def _write_default_datas_sheets(self):
        default_datas = self.get_calculated_default_datas()
        inputs = self.get_elements_by_src(SourceType.INPUT)
        if default_datas and inputs:
            datas_default_writter = DatasDefaultWritter(
                default_datas, inputs, self.input_mapping, self.data_mapping,
                self.excel_simple_to_simplified, self.workbook,
                indicators_mapping=self.indicators_mapping
            )
            self.default_mapping = datas_default_writter.get_default_mapping()

    def _write_calculated_datas_sheets(self):
        calculated_datas = self.get_calculated_non_default_datas()
        inputs = self.get_elements_by_src(SourceType.INPUT)
        if calculated_datas and inputs:
            datas_calculated_writter = DatasCalculatedWritter(
                calculated_datas, inputs, self.input_mapping, self.data_mapping,
                self.default_mapping, self.excel_simple_to_simplified, self.workbook,
                indicators_mapping=self.indicators_mapping
            )
            self.calculated_mapping = datas_calculated_writter.get_calculated_mapping()

    def _write_indicators_sheets(self):
        indicators = self.get_elements_by_src(SourceType.INDICATOR)
        if indicators:
            indicators_writter = IndicatorsWritter(
                indicators, self.input_mapping, self.data_mapping, self.default_mapping,
                self.calculated_mapping, self.excel_simple_to_simplified, self.workbook
            )
            self.indicators_mapping = indicators_writter.get_indicators_mapping()

    def _load_inputs(self):
        table_name = global_tables["inputs"]
        inputs_db = database(table_name)
        filter_condition = [["kind_id", "=", self.kind_id]] if self.kind_id is not None else []
        rows = inputs_db.get().get_rows_where(filter_condition)
        for row in rows:
            self.elements.append(ExcelElement(
                excel_simple_name=row.get("excel_simple_name", ""),
                src=SourceType.INPUT,
                calculation=None,
                status=ElementStatus.FIXED,
                name=row.get("name"),
                help=row.get("help"),
                type_=row.get("type"),
                kind_id=row.get("kind_id")
            ))

    def _load_datas(self):
        table_name = global_tables["datas"]
        datas_db = database(table_name)
        filter_condition = [["kind_id", "=", self.kind_id]] if self.kind_id is not None else []
        rows = datas_db.get().get_rows_where(filter_condition)
        for row in rows:
            calculation = row.get("calculation")
            self.elements.append(ExcelElement(
                excel_simple_name=row.get("excel_simple_name", ""),
                src=SourceType.DATA,
                calculation=calculation,
                status=ElementStatus.CALCULATED if calculation else ElementStatus.FIXED,
                name=row.get("name"),
                help=row.get("help"),
                type_=row.get("type"),
                kind_id=row.get("kind_id")
            ))

    def _load_indicators(self):
        table_name = global_tables["indicators"]
        indicators_db = database(table_name)
        filter_condition = [["kind_id", "=", self.kind_id]] if self.kind_id is not None else []
        rows = indicators_db.get().get_rows_where(filter_condition)
        for row in rows:
            calculation = row.get("calculation")
            self.elements.append(ExcelElement(
                excel_simple_name=row.get("excel_simple_name", ""),
                src=SourceType.INDICATOR,
                calculation=calculation,
                status=ElementStatus.CALCULATED if calculation else ElementStatus.FIXED,
                name=row.get("name"),
                help=row.get("help"),
                type_=row.get("type"),
                kind_id=row.get("kind_id")
            ))

    def get_elements_by_src(self, src: SourceType) -> List[ExcelElement]:
        return [elem for elem in self.elements if elem.src == src]

    def get_elements_by_kind_id(self, kind_id: int) -> List[ExcelElement]:
        return [elem for elem in self.elements if elem.kind_id == kind_id]

    def get_fixed_datas(self) -> List[ExcelElement]:
        return self.data_splitter.get_fixed_datas()

    def get_calculated_datas(self) -> List[ExcelElement]:
        return self.data_splitter.get_calculated_datas()

    def get_calculated_default_datas(self) -> List[ExcelElement]:
        return self.data_splitter.get_calculated_default_datas()

    def get_calculated_non_default_datas(self) -> List[ExcelElement]:
        return self.data_splitter.get_calculated_non_default_datas()

    def get_data_mapping(self) -> Dict[Tuple[int, str], str]:
        return self.data_mapping

    def get_default_mapping(self) -> Dict[Tuple[int, str], str]:
        return self.default_mapping

    def get_calculated_mapping(self) -> Dict[Tuple[int, str], str]:
        return self.calculated_mapping

    def get_indicators_mapping(self) -> Dict[Tuple[int, str], str]:
        return self.indicators_mapping

    def get_workbook(self) -> openpyxl.Workbook:
        return self.workbook

    def get_excel_file_path(self) -> str:
        return self.excel_file_path

    def get_excel_bytes(self) -> io.BytesIO:
        output = io.BytesIO()
        self.workbook.save(output)
        output.seek(0)
        return output
