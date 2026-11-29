# -*- coding: utf-8 -*-
"""Export « valeurs (VBA) » : classeur .xlsm dont la grille ne contient que des
valeurs, avec recalcul hors ligne par macro, et formules OBFUSQUÉES (chiffrées).

Réutilise intégralement la construction de l'export « formules » (Excel_writter),
puis :
  1. extrait, pour chaque colonne de sortie porteuse d'une formule, la formule de
     base (ligne 2), la CHIFFRE (RC4+base64, cf. vba/obfuscation.py) et l'inscrit
     dans une feuille très masquée `sheet_vba_formulas` (le registre lu par
     mod_Recompute.bas, qui déchiffre à l'ouverture) ;
  2. VIDE ces colonnes dans la grille — au repos, aucune formule n'y figure, et
     le registre lui-même ne contient que du texte chiffré.

Le classeur part d'un modèle .xlsm porteur du projet VBA (openpyxl préserve le
VBA existant mais ne sait pas en créer — cf. vba/README_VBA_EXPORT.md).

Obfuscation, pas confidentialité : la clé RC4 est forcément présente (dans le
VBA) puisque le recalcul est hors ligne. Cela arrête le dézippage-lecture, pas
un expert déterminé.
"""
import io
import os
import logging

import openpyxl
from openpyxl.utils import get_column_letter

from .Excel_writter import Excel_writter
from .vba.obfuscation import encrypt_to_b64

logger = logging.getLogger(__name__)

# Feuilles dont les colonnes de formules deviennent « registre chiffré + cellules vides ».
# sheet_data (constantes fixes) et sheet_Inputs/sheet_Ref sont laissées telles quelles.
_OUTPUT_PREFIXES = ("sheet_hidden", "sheet_Defaults", "sheet_indicators")

REGISTRY_SHEET = "sheet_vba_formulas"

DEFAULT_TEMPLATE_PATH = os.path.join(os.path.dirname(__file__), "vba", "template.xlsm")

# Clé d'obfuscation par défaut. DOIT être identique à la constante OBF_KEY de
# mod_Recompute.bas (dans le modèle .xlsm), sinon le déchiffrement échoue.
# À surcharger par settings.EXCEL_VBA_OBF_KEY ou la variable d'env EXCEL_VBA_OBF_KEY
# (ASCII uniquement). Changez-la pour votre projet — et répercutez-la dans le VBA.
DEFAULT_OBF_KEY = "pyabcd-vba-obfuscation-key-change-me"


def _obfuscation_key() -> bytes:
    key = None
    try:
        from django.conf import settings
        key = getattr(settings, "EXCEL_VBA_OBF_KEY", None)
    except Exception:
        key = None
    key = key or os.getenv("EXCEL_VBA_OBF_KEY") or DEFAULT_OBF_KEY
    return key.encode("ascii")


class ExcelVbaWriter:
    def __init__(self, schema: str, kind_id: int, group_id: int, template_path: str = None):
        self.template_path = template_path or DEFAULT_TEMPLATE_PATH
        if not os.path.exists(self.template_path):
            raise FileNotFoundError(
                f"Modèle VBA introuvable : {self.template_path}. "
                f"Créez-le une fois dans Excel (voir "
                f"excel_writter/vba/README_VBA_EXPORT.md), puis déposez-le à ce chemin."
            )

        self.workbook = openpyxl.load_workbook(self.template_path, keep_vba=True)
        Excel_writter(schema=schema, kind_id=kind_id, group_id=group_id, workbook=self.workbook)
        self._extract_registry_and_blank()

    def _is_output_sheet(self, title: str) -> bool:
        return any(title == p or title.startswith(p + "_") for p in _OUTPUT_PREFIXES)

    def _extract_registry_and_blank(self):
        """Déplace les formules des colonnes de sortie (chiffrées) vers le registre
        et vide la grille."""
        registry = []  # (sheet_title, col_letter, formule_sans_egal)

        for ws in list(self.workbook.worksheets):
            if not self._is_output_sheet(ws.title):
                continue
            max_row = ws.max_row
            max_col = ws.max_column
            if max_row < 2:
                continue
            for col in range(1, max_col + 1):
                base = ws.cell(row=2, column=col).value
                if isinstance(base, str) and base.startswith("="):
                    col_letter = get_column_letter(col)
                    # Le "=" initial est retiré : la formule est chiffrée puis stockée
                    # en texte ; le moteur VBA rajoute le "=" après déchiffrement.
                    registry.append((ws.title, col_letter, base[1:]))
                    for r in range(2, max_row + 1):
                        ws.cell(row=r, column=col).value = None

        self._write_registry(registry)

    def _write_registry(self, registry):
        key = _obfuscation_key()

        if REGISTRY_SHEET in self.workbook.sheetnames:
            del self.workbook[REGISTRY_SHEET]
        ws = self.workbook.create_sheet(REGISTRY_SHEET)
        ws.cell(row=1, column=1, value="sheet")
        ws.cell(row=1, column=2, value="col")
        ws.cell(row=1, column=3, value="formula")  # texte CHIFFRÉ (RC4 + base64)
        for i, (sheet_title, col_letter, formula_text) in enumerate(registry, start=2):
            ws.cell(row=i, column=1, value=sheet_title)
            ws.cell(row=i, column=2, value=col_letter)
            ws.cell(row=i, column=3, value=encrypt_to_b64(formula_text, key))
        ws.sheet_state = "veryHidden"
        logger.info("Export VBA : %d colonne(s) de formules chiffrées dans le registre.", len(registry))

    def get_excel_bytes(self) -> io.BytesIO:
        output = io.BytesIO()
        self.workbook.save(output)
        output.seek(0)
        return output
