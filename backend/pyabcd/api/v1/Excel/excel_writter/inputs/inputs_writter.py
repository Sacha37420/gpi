import re
from typing import List, Dict, Tuple
from ..types import ExcelElement, SourceType
from ....Utils.Text import simplify
from ....Utils.references import get_table_name, global_tables
from ....Database.BDD import database
import openpyxl

#: Un entier à zéro initial est un **code**, pas une quantité.
#:
#: La version précédente écrivait `float(value)` sans condition : un code
#: « 01 » devenait `1.0`, et plus rien dans le classeur exporté ne disait que
#: le zéro avait disparu. C'est le genre de perte qu'on ne découvre qu'en
#: cherchant pourquoi un rapprochement échoue, des mois plus tard.
_CODE_A_ZERO_INITIAL = re.compile(r'^[+-]?0\d')


def _valeur_pour_excel(valeur):
    """La valeur telle qu'Excel doit la recevoir, sans perte silencieuse.

    Converti en nombre seulement quand la conversion **ne perd rien** :

    - un entier à zéro initial (`01`, `007`) reste du texte — c'est un code ;
    - un nombre entier est écrit en entier et non en flottant, pour qu'une
      cellule ne montre pas `1250.0` là où la base porte `1250` ;
    - tout ce qui n'est pas un nombre reste du texte, comme avant.
    """
    if isinstance(valeur, bool):
        return str(valeur)
    if isinstance(valeur, (int, float)):
        return valeur
    texte = str(valeur).strip()
    if not texte:
        return ""
    if _CODE_A_ZERO_INITIAL.match(texte):
        return str(valeur)
    try:
        nombre = float(texte)
    except (ValueError, TypeError):
        return str(valeur)
    if nombre == int(nombre) and abs(nombre) < 2 ** 53:
        return int(nombre)
    return nombre


class InputWritter:
    def __init__(self, inputs: List[ExcelElement], workbook: openpyxl.Workbook, schema: str = "pyabcd", group_id: int = None):
        """
        Initialise InputWritter avec les inputs chargées et le workbook Excel ouvert.
        Étape 1 : Regrouper les inputs par simplified_name.
        """
        self.inputs = [elem for elem in inputs if elem.src == SourceType.INPUT]
        self.workbook = workbook
        self.schema = schema
        self.group_id = group_id

        # Étape 1 : Créer la liste des simplified_names et le mapping
        self.simplified_names: List[str] = []
        self.simplified_to_name: Dict[str, str] = {}  # simplified_name -> premier name
        self.simplified_to_elements: Dict[str, List[ExcelElement]] = {}  # simplified_name -> liste des elements
        # (kind_id, excel_simple_name) -> simplified_name, pour conversion des formules.
        # Clé par kind_id : excel_simple_name seul n'est pas unique entre kinds (chaque kind
        # vient d'un classeur Excel d'origine distinct qui réutilise les mêmes adresses de
        # cellule pour des champs différents, ex. sheet_Inputs!J2 désigne 9 champs différents
        # selon le kind) — un dict à plat écraserait silencieusement les autres kinds pour la
        # même adresse (cf. EXCEL_EXPORT_AUDIT_PHASE1_REPORT.md §2.2).
        self.excel_simple_to_simplified: Dict[Tuple[int, str], str] = {}

        simplified_set = set()
        for input_elem in self.inputs:
            if input_elem.name:
                simplified = simplify(input_elem.name)
                # Stocker le premier name pour chaque simplified_name
                if simplified not in self.simplified_to_name:
                    self.simplified_to_name[simplified] = input_elem.name
                # Stocker tous les éléments pour chaque simplified_name
                if simplified not in self.simplified_to_elements:
                    self.simplified_to_elements[simplified] = []
                self.simplified_to_elements[simplified].append(input_elem)
                # Créer le mapping (kind_id, excel_simple_name) -> simplified_name
                if input_elem.excel_simple_name:
                    self.excel_simple_to_simplified[(input_elem.kind_id, input_elem.excel_simple_name)] = simplified
                    # Variante sans $ pour la recherche
                    excel_name_no_dollar = input_elem.excel_simple_name.replace('$', '')
                    if excel_name_no_dollar != input_elem.excel_simple_name:
                        self.excel_simple_to_simplified[(input_elem.kind_id, excel_name_no_dollar)] = simplified
                if simplified not in simplified_set:
                    simplified_set.add(simplified)
                    self.simplified_names.append(simplified)

        self._create_sheet_ref()
        self._create_sheet_inputs()

    def _get_first_name_for_simplified(self, simplified_name: str) -> str:
        """Retourne le premier name associé au simplified_name."""
        return self.simplified_to_name.get(simplified_name, "")

    def _create_sheet_inputs(self):
        """
        Crée la sheet "sheet_Inputs" unique :
        - Ligne 1 : les premiers names correspondant aux simplified_names
        - Lignes suivantes : les enregistrements de la table locale d'inputs du groupe
        - Les colonnes correspondent aux simplified_names (filtrés par kind_id dans la table globale)
        """
        # Obtenir tous les kind_ids depuis les inputs pour créer le mapping
        kind_ids = sorted(set(elem.kind_id for elem in self.inputs if elem.kind_id is not None))
        if not kind_ids:
            return

        self.mapping: Dict[int, Dict[str, str]] = {}  # Mapping kind_id -> {simplified_name: cellule}

        # Créer une seule sheet "sheet_Inputs"
        sheet_name = "sheet_Inputs"
        if sheet_name in self.workbook.sheetnames:
            sheet = self.workbook[sheet_name]
        else:
            sheet = self.workbook.create_sheet(sheet_name)

        # Ligne 1 : premiers names des simplified_names
        for col, simplified_name in enumerate(self.simplified_names, start=1):
            name = self._get_first_name_for_simplified(simplified_name)
            sheet.cell(row=1, column=col, value=name)

        # Récupérer les rows de LA table locale du groupe (une seule table)
        all_rows = []
        if self.group_id is not None:
            table_name = get_table_name(group_id=self.group_id, table_type="inputs")
            if table_name:
                inputs_db = database(table_name)
                all_rows = inputs_db.get().get_rows_where([])

        # Si aucune donnée, créer au moins une ligne vide pour le mapping
        if not all_rows:
            all_rows = [{}]

        # Écrire toutes les lignes de données dans la sheet unique
        # On ne prend que les colonnes correspondant aux simplified_names
        for row_idx, row in enumerate(all_rows, start=2):
            for col, simplified_name in enumerate(self.simplified_names, start=1):
                value = row.get(simplified_name)
                if value is not None:
                    sheet.cell(row=row_idx, column=col,
                               value=_valeur_pour_excel(value))
                else:
                    sheet.cell(row=row_idx, column=col, value="")

        # Créer le mapping pour tous les kind_id pointant vers la même cellule de référence (row=2)
        for kind_id in kind_ids:
            if kind_id not in self.mapping:
                self.mapping[kind_id] = {}
            for col, simplified_name in enumerate(self.simplified_names, start=1):
                col_letter = self._col_num_to_letter(col)
                cell_ref = f"{sheet_name}!{col_letter}2"
                # Le mapping reste UNIQUEMENT avec simplified_name comme clé
                self.mapping[kind_id][simplified_name] = cell_ref

    def get_excel_simple_to_simplified_mapping(self) -> Dict[Tuple[int, str], str]:
        """Retourne le mapping (kind_id, excel_simple_name) -> simplified_name pour conversion des formules."""
        return self.excel_simple_to_simplified

    def _get_types_for_simplified(self, simplified_name: str) -> str:
        """Réunit les types des inputs associés au simplified_name."""
        elements = self.simplified_to_elements.get(simplified_name, [])
        types = [elem.type_ for elem in elements if elem.type_]
        if not types:
            return ""
        
        # Vérifier si un type est "str" ou "float" : correspondance stricte requise
        if any(t in ["str", "float"] for t in types):
            unique_types = set(types)
            if len(unique_types) > 1:
                raise ValueError(f"Types incompatibles pour {simplified_name}: {unique_types}")
            return list(unique_types)[0]
        
        # Sinon, traiter comme ensembles de valeurs séparées par "/" ou "\"
        all_values = set()
        separator = "/"
        for t in types:
            if "/" in t:
                parts = t.split("/")
            elif "\\" in t:
                parts = t.split("\\")
                separator = "\\"
            else:
                parts = [t]
            all_values.update(parts)
        
        return separator.join(sorted(all_values))

    def _get_helps_for_simplified(self, simplified_name: str) -> str:
        """Conserve l'help la plus longue des inputs associés au simplified_name."""
        elements = self.simplified_to_elements.get(simplified_name, [])
        helps = [elem.help for elem in elements if elem.help]
        if not helps:
            return ""
        return max(helps, key=len)  # La plus longue

    def get_mapping(self) -> Dict[int, Dict[str, str]]:
        """Retourne le mapping kind_id -> {simplified_name: cellule}."""
        return self.mapping

    def _col_num_to_letter(self, col_num: int) -> str:
        """Convertit un numéro de colonne en lettre Excel."""
        col_str = ""
        while col_num > 0:
            col_num, remainder = divmod(col_num - 1, 26)
            col_str = chr(remainder + ord('A')) + col_str
        return col_str

    def _create_sheet_ref(self):
        """
        Crée la sheet "sheet_Ref" avec :
        - Ligne 1 : les premiers names correspondant aux simplified_names
        - Ligne 2 : les types réunis
        - Ligne 3 : les helps réunis
        """
        if "sheet_Ref" in self.workbook.sheetnames:
            sheet = self.workbook["sheet_Ref"]
        else:
            sheet = self.workbook.create_sheet("sheet_Ref")

        # Ligne 1 : premiers names des simplified_names
        for col, simplified_name in enumerate(self.simplified_names, start=1):
            name = self._get_first_name_for_simplified(simplified_name)
            sheet.cell(row=1, column=col, value=name)

        # Ligne 2 : types réunis
        for col, simplified_name in enumerate(self.simplified_names, start=1):
            types_str = self._get_types_for_simplified(simplified_name)
            sheet.cell(row=2, column=col, value=types_str)

        # Ligne 3 : helps réunis
        for col, simplified_name in enumerate(self.simplified_names, start=1):
            helps_str = self._get_helps_for_simplified(simplified_name)
            sheet.cell(row=3, column=col, value=helps_str)