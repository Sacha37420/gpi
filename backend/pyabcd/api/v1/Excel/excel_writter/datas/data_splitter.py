from ..types import ExcelElement, ElementStatus
import json
import logging

logger = logging.getLogger(__name__)


class DataSplitter:
    def __init__(self, inputs: list[ExcelElement], datas: list[ExcelElement],
                 indicators: list[ExcelElement] = None):
        self.inputs = inputs
        self.datas = datas
        self.input_simple_names = {elem.excel_simple_name for elem in self.inputs}
        self.data_simple_names = {elem.excel_simple_name for elem in self.datas}
        # Une donnée peut exceptionnellement dépendre d'un indicateur (pas seulement
        # d'inputs/d'autres données) — rare (1 cas sur ~2288 données constaté, kind 1),
        # mais si on ne le voit pas ici la dépendance est invisible : la donnée est
        # classée FIXED (constante) alors qu'elle varie par bâtiment, et son calcul à
        # l'export échoue silencieusement sur une valeur par défaut (0) — cf.
        # EXCEL_EXPORT_AUDIT_PHASE4_REPORT.md §3.
        self.indicator_simple_names = {elem.excel_simple_name for elem in (indicators or [])}
        self.all_simple_names = self.input_simple_names | self.data_simple_names | self.indicator_simple_names
        self.status = {data.excel_simple_name: ElementStatus.UNKNOWN for data in self.datas}
        self.resolve_statuses()

    def _get_dependencies(self, calculation) -> set:
        dependencies = set()
        if isinstance(calculation, str):
            try:
                calc_dict = json.loads(calculation)
            except Exception:
                return dependencies
        else:
            calc_dict = calculation
        self._collect_dependencies(calc_dict, dependencies)
        return dependencies

    def _collect_dependencies(self, dct, dependencies: set):
        if isinstance(dct, dict):
            for value in dct.values():
                self._collect_dependencies(value, dependencies)
        elif isinstance(dct, list):
            for item in dct:
                self._collect_dependencies(item, dependencies)
        elif isinstance(dct, str):
            if dct in self.all_simple_names:
                dependencies.add(dct)

    def resolve_statuses(self):
        changed = True
        iteration = 0
        max_iterations = 50

        while changed and iteration < max_iterations:
            changed = False
            iteration += 1

            for data in self.datas:
                if self.status[data.excel_simple_name] != ElementStatus.UNKNOWN:
                    continue

                if not data.calculation:
                    self.status[data.excel_simple_name] = ElementStatus.FIXED
                    changed = True
                    continue

                deps = self._get_dependencies(data.calculation)
                has_input_dep = any(dep in self.input_simple_names for dep in deps)
                has_calculated_dep = any(
                    self.status.get(dep, ElementStatus.UNKNOWN) == ElementStatus.CALCULATED
                    for dep in deps
                )
                # Un indicateur n'est jamais une constante de compilation (il dépend
                # toujours, in fine, d'inputs du bâtiment) : une dépendance vers un
                # indicateur suffit à elle seule à rendre la donnée CALCULATED, au même
                # titre qu'une dépendance vers un input.
                has_indicator_dep = any(dep in self.indicator_simple_names for dep in deps)
                has_unknown_dep = any(
                    dep in self.data_simple_names and
                    self.status.get(dep, ElementStatus.UNKNOWN) == ElementStatus.UNKNOWN
                    for dep in deps
                )

                if has_unknown_dep:
                    continue
                elif has_input_dep or has_calculated_dep or has_indicator_dep:
                    self.status[data.excel_simple_name] = ElementStatus.CALCULATED
                    changed = True
                else:
                    self.status[data.excel_simple_name] = ElementStatus.FIXED
                    changed = True

        if iteration >= max_iterations:
            logger.warning(f"DataSplitter : limite d'itérations atteinte ({max_iterations})")

        unknown_datas = [
            data.excel_simple_name for data in self.datas
            if self.status[data.excel_simple_name] == ElementStatus.UNKNOWN
        ]
        if unknown_datas:
            details = []
            for name in unknown_datas[:5]:
                data = next(d for d in self.datas if d.excel_simple_name == name)
                if data.calculation:
                    deps = self._get_dependencies(data.calculation)
                    missing = [d for d in deps if d not in self.all_simple_names]
                    still_unknown = [
                        d for d in deps
                        if d in self.data_simple_names and
                        self.status.get(d, ElementStatus.UNKNOWN) == ElementStatus.UNKNOWN
                    ]
                    details.append(f"{name}: missing={missing}, circular={still_unknown}")
            raise ValueError(
                f"Dépendances non résolues pour {unknown_datas}. "
                f"Dépendances circulaires ou manquantes. Détails: {details}"
            )

    def get_fixed_datas(self) -> list[ExcelElement]:
        return [data for data in self.datas if self.status[data.excel_simple_name] == ElementStatus.FIXED]

    def get_calculated_datas(self) -> list[ExcelElement]:
        return [data for data in self.datas if self.status[data.excel_simple_name] == ElementStatus.CALCULATED]

    def get_calculated_default_datas(self) -> list[ExcelElement]:
        return [
            data for data in self.datas
            if self.status[data.excel_simple_name] == ElementStatus.CALCULATED and data.is_default
        ]

    def get_calculated_non_default_datas(self) -> list[ExcelElement]:
        return [
            data for data in self.datas
            if self.status[data.excel_simple_name] == ElementStatus.CALCULATED and not data.is_default
        ]

    def get_unknown_datas(self) -> list[ExcelElement]:
        return [data for data in self.datas if self.status[data.excel_simple_name] == ElementStatus.UNKNOWN]
