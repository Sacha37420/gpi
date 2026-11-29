"""Controleur Excel (.xlsx / .xlsm), base sur openpyxl.

Toute ecriture suit le meme cycle en trois temps :

1. `preview_*` -- ouvre le classeur, calcule exactement ce qui changerait et
   renvoie un tableau `cellule | avant | apres`, plus l'empreinte du fichier ;
2. l'utilisateur valide cet apercu (couche `aiw.tools`) ;
3. `apply_*` -- verifie que l'empreinte n'a pas bouge, sauvegarde une copie,
   puis ecrit.

La verification d'empreinte ferme la fenetre entre l'apercu et l'ecriture : si
quelqu'un modifie le classeur pendant la validation, l'ecriture est refusee
plutot que d'appliquer un diff devenu faux.
"""

from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.chartsheet.chartsheet import Chartsheet
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import coordinate_from_string, range_boundaries
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

from ..config import OfficeConfig
from ..errors import DocumentError, FeatureDisabled
from ..security.paths import BACKUP_DIRNAME, WorkspaceGuard

EXCEL_SUFFIXES = (".xlsx", ".xlsm")
_MAX_PREVIEW_ROWS = 200
_MAX_EXTEND_ROWS = 2000


@dataclass
class Preview:
    """Description de ce qui *serait* fait, soumise a l'utilisateur."""

    action: str
    details: list[tuple[str, str]] = field(default_factory=list)
    body: str = ""
    #: Empreinte du fichier au moment de l'apercu (`None` si le fichier n'existe pas).
    digest: str | None = None
    #: Donnees normalisees a reappliquer telles quelles.
    payload: dict[str, Any] = field(default_factory=dict)


def file_digest(path: Path) -> str | None:
    """Empreinte du fichier, calculee par blocs.

    Le classeur n'est jamais charge en entier : verifier qu'un fichier n'a pas
    bouge entre l'apercu et l'ecriture ne doit pas couter sa taille en memoire.
    """
    if not path.exists():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1_048_576), b""):
            digest.update(block)
    return digest.hexdigest()[:16]


class ExcelController:
    def __init__(self, cfg: OfficeConfig, guard: WorkspaceGuard) -> None:
        self.cfg = cfg
        self.guard = guard

    # ------------------------------------------------------------------------ utils

    def _path(self, path: str, *, must_exist: bool = True) -> Path:
        if not self.cfg.enabled:
            raise FeatureDisabled("Les outils Excel sont desactives dans la configuration.")
        return self.guard.resolve(
            path, must_exist=must_exist, must_be_file=True, allowed_suffixes=EXCEL_SUFFIXES
        )

    def _open(self, path: Path, *, values: bool) -> Workbook:
        try:
            return load_workbook(
                filename=str(path),
                data_only=values,
                keep_vba=path.suffix.lower() == ".xlsm",
            )
        except Exception as exc:
            raise DocumentError(f"Classeur illisible ({self.guard.display(path)}) : {exc}") from exc

    @staticmethod
    def _sheet(wb: Workbook, name: str | None) -> Any:
        ws = wb.active if name is None else None
        if name is not None:
            if name not in wb.sheetnames:
                raise DocumentError(
                    f"Feuille introuvable : {name!r}. Feuilles disponibles : "
                    f"{', '.join(wb.sheetnames)}"
                )
            ws = wb[name]
        if isinstance(ws, Chartsheet):
            raise DocumentError(
                f"'{ws.title}' est une feuille graphique (chartsheet) : elle n'a pas de "
                "cellules a lire, chercher ou ecrire. Vise une autre feuille."
            )
        return ws

    def _backup(self, path: Path) -> str | None:
        if not self.cfg.backup_before_write or not path.exists():
            return None
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = self.guard.internal_dir(BACKUP_DIRNAME) / f"{path.stem}-{stamp}{path.suffix}"
        shutil.copy2(path, target)
        return self.guard.display(target)

    def _check_digest(self, path: Path, expected: str | None) -> None:
        current = file_digest(path)
        if expected is not None and current != expected:
            raise DocumentError(
                f"Le fichier {self.guard.display(path)} a change depuis l'apercu valide "
                "par l'utilisateur. L'ecriture est annulee : refais un apercu."
            )

    def _save(self, wb: Workbook, path: Path) -> None:
        self.guard.ensure_parent(path)
        try:
            wb.save(str(path))
        except PermissionError as exc:
            raise DocumentError(
                f"Ecriture impossible dans {self.guard.display(path)} : le fichier est "
                "probablement ouvert dans Excel. Ferme-le et reessaie."
            ) from exc
        except Exception as exc:
            raise DocumentError(f"Echec de l'enregistrement : {exc}") from exc

    # ---------------------------------------------------------------------- lectures

    def describe(self, path: str) -> dict[str, Any]:
        target = self._path(path)
        wb = self._open(target, values=False)
        sheets = []
        warnings: list[str] = []
        for name in wb.sheetnames:
            ws = wb[name]
            if isinstance(ws, Chartsheet):
                sheets.append(
                    {
                        "name": name,
                        "rows": None,
                        "columns": None,
                        "range": None,
                        "hidden": ws.sheet_state != "visible",
                        "type": "chartsheet",
                    }
                )
                warnings.append(
                    f"'{name}' est une feuille graphique (chartsheet) : pas de cellules, "
                    "illisible par excel_read/excel_find/excel_write."
                )
                continue
            sheets.append(
                {
                    "name": name,
                    "rows": ws.max_row,
                    "columns": ws.max_column,
                    "range": f"A1:{get_column_letter(max(ws.max_column, 1))}{max(ws.max_row, 1)}",
                    "hidden": ws.sheet_state != "visible",
                    "type": "worksheet",
                }
            )
            if getattr(ws, "_charts", None):
                warnings.append(f"'{name}' contient {len(ws._charts)} graphique(s).")
            if getattr(ws, "_images", None):
                warnings.append(f"'{name}' contient {len(ws._images)} image(s).")
        if target.suffix.lower() == ".xlsm":
            warnings.append("Classeur a macros : les macros sont preservees (keep_vba).")
        if warnings:
            warnings.append(
                "openpyxl reecrit le fichier a chaque enregistrement : graphiques, "
                "images et tableaux croises peuvent etre perdus. Fais une copie avant."
            )
        return {
            "path": self.guard.display(target),
            "sheets": sheets,
            "active_sheet": wb.active.title if wb.active else None,
            "warnings": warnings,
        }

    def read(
        self,
        path: str,
        sheet: str | None = None,
        cell_range: str | None = None,
        mode: str = "values",
    ) -> dict[str, Any]:
        if mode not in {"values", "formulas"}:
            raise DocumentError("mode doit valoir 'values' ou 'formulas'.")
        target = self._path(path)
        wb = self._open(target, values=(mode == "values"))
        ws = self._sheet(wb, sheet)

        if cell_range:
            min_col, min_row, max_col, max_row = _boundaries(cell_range)
        else:
            min_col, min_row = 1, 1
            max_col, max_row = max(ws.max_column, 1), max(ws.max_row, 1)

        cells = (max_col - min_col + 1) * (max_row - min_row + 1)
        if cells > self.cfg.max_cells_per_read:
            raise DocumentError(
                f"Plage trop vaste ({cells} cellules, maximum {self.cfg.max_cells_per_read}). "
                "Precise un `cell_range` plus petit."
            )

        rows: list[list[Any]] = []
        for row in ws.iter_rows(
            min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col
        ):
            rows.append([_jsonable(c.value) for c in row])

        return {
            "path": self.guard.display(target),
            "sheet": ws.title,
            "range": f"{get_column_letter(min_col)}{min_row}:{get_column_letter(max_col)}{max_row}",
            "mode": mode,
            "rows": rows,
            "note": (
                "mode=values renvoie la derniere valeur calculee enregistree par Excel ; "
                "une formule jamais recalculee par Excel apparait a None."
                if mode == "values"
                else None
            ),
        }

    def find(self, path: str, query: str, sheet: str | None = None, limit: int = 100) -> dict:
        target = self._path(path)
        wb = self._open(target, values=True)
        needle = str(query).lower()
        hits: list[dict[str, Any]] = []
        names = [sheet] if sheet else wb.sheetnames
        for name in names:
            ws = self._sheet(wb, name)
            for row in ws.iter_rows():
                for cell in row:
                    if cell.value is None:
                        continue
                    if needle in str(cell.value).lower():
                        hits.append(
                            {
                                "sheet": ws.title,
                                "cell": cell.coordinate,
                                "value": _jsonable(cell.value),
                            }
                        )
                        if len(hits) >= limit:
                            return {"query": query, "hits": hits, "truncated": True}
        return {"query": query, "hits": hits, "truncated": False}

    # ------------------------------------------------------------------ creation

    def preview_create(self, path: str, sheets: list[str] | None = None) -> Preview:
        target = self.guard.resolve(path, allowed_suffixes=EXCEL_SUFFIXES)
        names = [s for s in (sheets or ["Feuil1"]) if isinstance(s, str) and s.strip()]
        if not names:
            raise DocumentError("Il faut au moins un nom de feuille.")
        exists = target.exists()
        return Preview(
            action=("Remplacer" if exists else "Creer")
            + f" le classeur {self.guard.display(target)}",
            details=[
                ("Fichier", self.guard.display(target)),
                ("Feuilles", ", ".join(names)),
                ("Existe deja", "OUI - le contenu actuel sera perdu" if exists else "non"),
            ],
            digest=file_digest(target),
            payload={"path": str(target), "sheets": names, "existed": exists},
        )

    def apply_create(self, preview: Preview) -> dict[str, Any]:
        target = Path(preview.payload["path"])
        self._check_digest(target, preview.digest)
        backup = self._backup(target)
        wb = Workbook()
        default = wb.active
        for index, name in enumerate(preview.payload["sheets"]):
            if index == 0:
                default.title = name
            else:
                wb.create_sheet(title=name)
        self._save(wb, target)
        return {
            "path": self.guard.display(target),
            "sheets": preview.payload["sheets"],
            "backup": backup,
        }

    # -------------------------------------------------------------------- ecriture

    def preview_write(
        self, path: str, sheet: str | None, start_cell: str, values: list[list[Any]]
    ) -> Preview:
        target = self._path(path)
        rows = _normalize_grid(values)
        wb = self._open(target, values=False)
        ws = self._sheet(wb, sheet)
        col_letter, row_index = _parse_cell(start_cell)
        start_col = _column_index(col_letter)

        changes: list[tuple[str, Any, Any]] = []
        formulas = 0
        for r, row in enumerate(rows):
            for c, new in enumerate(row):
                coord = f"{get_column_letter(start_col + c)}{row_index + r}"
                old = ws[coord].value
                if isinstance(new, str) and new.startswith("="):
                    formulas += 1
                if _jsonable(old) != _jsonable(new):
                    changes.append((coord, old, new))

        body = _diff_table(changes)
        details = [
            ("Fichier", self.guard.display(target)),
            ("Feuille", ws.title),
            (
                "Plage",
                f"{start_cell.upper()}:{get_column_letter(start_col + len(rows[0]) - 1)}"
                f"{row_index + len(rows) - 1}",
            ),
            ("Cellules modifiees", str(len(changes))),
        ]
        if formulas:
            details.append(("Formules ecrites", str(formulas)))
        return Preview(
            action=f"Ecrire {len(changes)} cellule(s) dans "
            f"{self.guard.display(target)} [{ws.title}]",
            details=details,
            body=body,
            digest=file_digest(target),
            payload={
                "path": str(target),
                "sheet": ws.title,
                "start_cell": start_cell.upper(),
                "rows": rows,
                "changed": len(changes),
            },
        )

    def apply_write(self, preview: Preview) -> dict[str, Any]:
        target = Path(preview.payload["path"])
        self._check_digest(target, preview.digest)
        backup = self._backup(target)
        wb = self._open(target, values=False)
        ws = self._sheet(wb, preview.payload["sheet"])
        col_letter, row_index = _parse_cell(preview.payload["start_cell"])
        start_col = _column_index(col_letter)
        for r, row in enumerate(preview.payload["rows"]):
            for c, value in enumerate(row):
                ws.cell(row=row_index + r, column=start_col + c, value=value)
        self._save(wb, target)
        return {
            "path": self.guard.display(target),
            "sheet": ws.title,
            "cells_written": sum(len(r) for r in preview.payload["rows"]),
            "cells_changed": preview.payload["changed"],
            "backup": backup,
        }

    # ------------------------------------------------------------------ ajout lignes

    def preview_append(self, path: str, sheet: str | None, rows: list[list[Any]]) -> Preview:
        target = self._path(path)
        grid = _normalize_grid(rows)
        wb = self._open(target, values=False)
        ws = self._sheet(wb, sheet)
        first_row = ws.max_row + 1
        body = "\n".join(
            f"ligne {first_row + i} : " + " | ".join(_short(v) for v in row)
            for i, row in enumerate(grid[:_MAX_PREVIEW_ROWS])
        )
        if len(grid) > _MAX_PREVIEW_ROWS:
            body += f"\n...[{len(grid) - _MAX_PREVIEW_ROWS} lignes supplementaires]"
        return Preview(
            action=f"Ajouter {len(grid)} ligne(s) a "
            f"{self.guard.display(target)} [{ws.title}]",
            details=[
                ("Fichier", self.guard.display(target)),
                ("Feuille", ws.title),
                ("Premiere ligne", str(first_row)),
                ("Lignes ajoutees", str(len(grid))),
            ],
            body=body,
            digest=file_digest(target),
            payload={"path": str(target), "sheet": ws.title, "rows": grid},
        )

    def apply_append(self, preview: Preview) -> dict[str, Any]:
        target = Path(preview.payload["path"])
        self._check_digest(target, preview.digest)
        backup = self._backup(target)
        wb = self._open(target, values=False)
        ws = self._sheet(wb, preview.payload["sheet"])
        for row in preview.payload["rows"]:
            ws.append(row)
        self._save(wb, target)
        return {
            "path": self.guard.display(target),
            "sheet": ws.title,
            "rows_appended": len(preview.payload["rows"]),
            "backup": backup,
        }

    # ------------------------------------------------------------ extension de formule

    def preview_extend_formula(
        self, path: str, sheet: str | None, source_range: str, row_count: int
    ) -> Preview:
        target = self._path(path)
        if not (1 <= row_count <= _MAX_EXTEND_ROWS):
            raise DocumentError(
                f"row_count doit etre compris entre 1 et {_MAX_EXTEND_ROWS} (recu {row_count})."
            )
        min_col, min_row, max_col, max_row = _boundaries(source_range)
        if max_row != min_row:
            raise DocumentError(
                f"source_range doit designer une seule ligne (recu {source_range!r}, "
                f"lignes {min_row} a {max_row})."
            )
        wb = self._open(target, values=False)
        ws = self._sheet(wb, sheet)
        source_cells = [ws.cell(row=min_row, column=col).value for col in range(min_col, max_col + 1)]

        changes: list[tuple[str, Any, Any]] = []
        generated: list[list[Any]] = []
        formulas = 0
        for offset in range(1, row_count + 1):
            target_row = min_row + offset
            row_values: list[Any] = []
            for idx, source_value in enumerate(source_cells):
                col = min_col + idx
                new_value = _extend_cell(source_value, offset)
                if isinstance(new_value, str) and new_value.startswith("="):
                    formulas += 1
                row_values.append(new_value)
                coord = f"{get_column_letter(col)}{target_row}"
                old = ws[coord].value
                if _jsonable(old) != _jsonable(new_value):
                    changes.append((coord, old, new_value))
            generated.append(row_values)

        body = _diff_table(changes)
        details = [
            ("Fichier", self.guard.display(target)),
            ("Feuille", ws.title),
            ("Ligne source", source_range.upper()),
            ("Lignes generees", f"{min_row + 1} a {min_row + row_count} ({row_count})"),
            ("Cellules modifiees", str(len(changes))),
        ]
        if formulas:
            details.append(("Formules etendues", str(formulas)))
        return Preview(
            action=f"Etendre {source_range.upper()} sur {row_count} ligne(s) dans "
            f"{self.guard.display(target)} [{ws.title}]",
            details=details,
            body=body,
            digest=file_digest(target),
            payload={
                "path": str(target),
                "sheet": ws.title,
                "min_col": min_col,
                "start_row": min_row + 1,
                "rows": generated,
                "changed": len(changes),
            },
        )

    def apply_extend_formula(self, preview: Preview) -> dict[str, Any]:
        target = Path(preview.payload["path"])
        self._check_digest(target, preview.digest)
        backup = self._backup(target)
        wb = self._open(target, values=False)
        ws = self._sheet(wb, preview.payload["sheet"])
        start_row = preview.payload["start_row"]
        min_col = preview.payload["min_col"]
        for r, row in enumerate(preview.payload["rows"]):
            for c, value in enumerate(row):
                ws.cell(row=start_row + r, column=min_col + c, value=value)
        self._save(wb, target)
        return {
            "path": self.guard.display(target),
            "sheet": ws.title,
            "rows_generated": len(preview.payload["rows"]),
            "cells_changed": preview.payload["changed"],
            "backup": backup,
        }

    # ------------------------------------------------------------------- feuilles

    def preview_sheet_op(self, path: str, operation: str, name: str, new_name: str = "") -> Preview:
        target = self._path(path)
        wb = self._open(target, values=False)
        if operation not in {"add", "delete", "rename"}:
            raise DocumentError("operation doit valoir add, delete ou rename.")
        if operation == "add" and name in wb.sheetnames:
            raise DocumentError(f"La feuille {name!r} existe deja.")
        if operation in {"delete", "rename"} and name not in wb.sheetnames:
            raise DocumentError(f"Feuille introuvable : {name!r}")
        if operation == "delete" and len(wb.sheetnames) == 1:
            raise DocumentError("Impossible de supprimer la derniere feuille du classeur.")
        if operation == "rename" and not new_name.strip():
            raise DocumentError("new_name est obligatoire pour un renommage.")

        labels = {
            "add": f"Ajouter la feuille '{name}'",
            "delete": f"SUPPRIMER la feuille '{name}' et tout son contenu",
            "rename": f"Renommer la feuille '{name}' en '{new_name}'",
        }
        body = ""
        if operation == "delete":
            ws = wb[name]
            body = (
                f"La feuille contient {ws.max_row} ligne(s) x {ws.max_column} colonne(s). "
                "Cette suppression est definitive (une sauvegarde est faite au prealable)."
            )
        return Preview(
            action=f"{labels[operation]} dans {self.guard.display(target)}",
            details=[
                ("Fichier", self.guard.display(target)),
                ("Operation", operation),
                ("Feuilles actuelles", ", ".join(wb.sheetnames)),
            ],
            body=body,
            digest=file_digest(target),
            payload={
                "path": str(target),
                "operation": operation,
                "name": name,
                "new_name": new_name,
            },
        )

    def apply_sheet_op(self, preview: Preview) -> dict[str, Any]:
        target = Path(preview.payload["path"])
        self._check_digest(target, preview.digest)
        backup = self._backup(target)
        wb = self._open(target, values=False)
        operation = preview.payload["operation"]
        name = preview.payload["name"]
        if operation == "add":
            wb.create_sheet(title=name)
        elif operation == "delete":
            del wb[name]
        else:
            wb[name].title = preview.payload["new_name"]
        self._save(wb, target)
        return {
            "path": self.guard.display(target),
            "operation": operation,
            "sheets": wb.sheetnames,
            "backup": backup,
        }

    # --------------------------------------------------------------------- format

    def preview_format(self, path: str, sheet: str | None, cell_range: str, style: dict) -> Preview:
        target = self._path(path)
        wb = self._open(target, values=False)
        ws = self._sheet(wb, sheet)
        _boundaries(cell_range)
        applied = {k: v for k, v in style.items() if v not in (None, "")}
        if not applied:
            raise DocumentError(
                "Aucun attribut de style fourni (bold, italic, fill_rgb, number_format, "
                "wrap_text, column_width)."
            )
        return Preview(
            action=f"Mettre en forme {cell_range} dans "
            f"{self.guard.display(target)} [{ws.title}]",
            details=[("Fichier", self.guard.display(target)), ("Feuille", ws.title),
                     ("Plage", cell_range)],
            body="\n".join(f"{k} = {v}" for k, v in applied.items()),
            digest=file_digest(target),
            payload={
                "path": str(target),
                "sheet": ws.title,
                "range": cell_range,
                "style": applied,
            },
        )

    def apply_format(self, preview: Preview) -> dict[str, Any]:
        target = Path(preview.payload["path"])
        self._check_digest(target, preview.digest)
        backup = self._backup(target)
        wb = self._open(target, values=False)
        ws = self._sheet(wb, preview.payload["sheet"])
        style = preview.payload["style"]
        min_col, min_row, max_col, max_row = _boundaries(preview.payload["range"])

        for row in ws.iter_rows(
            min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col
        ):
            for cell in row:
                if "bold" in style or "italic" in style:
                    cell.font = Font(
                        bold=bool(style.get("bold", cell.font.bold)),
                        italic=bool(style.get("italic", cell.font.italic)),
                    )
                if style.get("fill_rgb"):
                    rgb = str(style["fill_rgb"]).lstrip("#").upper()
                    cell.fill = PatternFill(start_color=rgb, end_color=rgb, fill_type="solid")
                if style.get("number_format"):
                    cell.number_format = str(style["number_format"])
                if "wrap_text" in style:
                    cell.alignment = Alignment(wrap_text=bool(style["wrap_text"]))
        if style.get("column_width"):
            for col in range(min_col, max_col + 1):
                ws.column_dimensions[get_column_letter(col)].width = float(style["column_width"])

        self._save(wb, target)
        return {
            "path": self.guard.display(target),
            "sheet": ws.title,
            "range": preview.payload["range"],
            "backup": backup,
        }


# --------------------------------------------------------------------------- aides


def _boundaries(cell_range: str) -> tuple[int, int, int, int]:
    try:
        min_col, min_row, max_col, max_row = range_boundaries(str(cell_range).upper())
    except Exception as exc:
        raise DocumentError(f"Plage invalide : {cell_range!r} (attendu par ex. 'A1:D20')") from exc
    if None in (min_col, min_row, max_col, max_row):
        raise DocumentError(f"Plage incomplete : {cell_range!r}. Donne une plage bornee (A1:D20).")
    return int(min_col), int(min_row), int(max_col), int(max_row)


def _parse_cell(cell: str) -> tuple[str, int]:
    try:
        letter, row = coordinate_from_string(str(cell).upper())
    except Exception as exc:
        raise DocumentError(f"Cellule invalide : {cell!r} (attendu par ex. 'B4')") from exc
    return str(letter), int(row)


def _column_index(letter: str) -> int:
    index = 0
    for char in letter:
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index


def _normalize_grid(values: Any) -> list[list[Any]]:
    if not isinstance(values, list) or not values:
        raise DocumentError("`values` doit etre une liste non vide de lignes.")
    rows: list[list[Any]] = []
    for row in values:
        if not isinstance(row, list):
            raise DocumentError("Chaque ligne doit etre une liste de valeurs (tableau 2D).")
        for cell in row:
            if not isinstance(cell, (str, int, float, bool, type(None))):
                raise DocumentError(
                    f"Valeur de cellule non supportee : {type(cell).__name__}. "
                    "Utilise du texte, un nombre, un booleen ou null."
                )
        rows.append(list(row))
    width = len(rows[0])
    if any(len(r) != width for r in rows):
        raise DocumentError("Toutes les lignes doivent avoir le meme nombre de colonnes.")
    return rows


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, ArrayFormula):
        return value.text  # deja prefixe par "=" par le lecteur openpyxl
    if isinstance(value, DataTableFormula):
        return f"=DATATABLE({value.ref})" if value.ref else "=DATATABLE()"
    return str(value)


def _short(value: Any, limit: int = 40) -> str:
    text = "" if value is None else str(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


_QUOTED_STRING = re.compile(r'"[^"]*"')
_CELL_REFERENCE = re.compile(
    r"(?P<sheet>[A-Za-z_][A-Za-z0-9_]*!)?"
    r"(?P<colabs>\$?)(?P<col>[A-Za-z]{1,3})"
    r"(?P<rowabs>\$?)(?P<row>\d+)"
)


def _shift_row(match: re.Match[str], offset: int) -> str:
    if match.group("rowabs"):
        return match.group(0)
    new_row = int(match.group("row")) + offset
    return f"{match.group('sheet') or ''}{match.group('colabs')}{match.group('col')}{new_row}"


def _translate_formula_body(body: str, offset: int) -> str:
    """Incremente les references relatives d'une formule (sans le `=` initial).

    Une reference figee par `$` devant le numero de ligne (`sheet_data!$F$4`)
    n'est jamais touchee. Le corps est d'abord decoupe autour des chaines
    litteraires (entre guillemets doubles) pour qu'un texte qui ressemble a
    une reference -- une valeur de repli, par exemple -- n'en devienne pas une.
    """
    pieces = _QUOTED_STRING.split(body)
    quotes = _QUOTED_STRING.findall(body)
    out: list[str] = []
    for i, piece in enumerate(pieces):
        out.append(_CELL_REFERENCE.sub(lambda m: _shift_row(m, offset), piece))
        if i < len(quotes):
            out.append(quotes[i])
    return "".join(out)


def _extend_cell(value: Any, offset: int) -> Any:
    """Reproduit `value` decalee de `offset` ligne(s) vers le bas.

    Une formule (chaine commencant par `=`) voit ses references relatives
    incrementees ; toute autre valeur -- formule figee par `$` comprise dans
    ses references -- est recopiee a l'identique.
    """
    if isinstance(value, str) and value.startswith("="):
        return "=" + _translate_formula_body(value[1:], offset)
    return value


def _diff_table(changes: list[tuple[str, Any, Any]]) -> str:
    if not changes:
        return "Aucune cellule ne change : les valeurs demandees sont deja en place."
    lines = [f"{'CELLULE':<10} {'AVANT':<40} {'APRES':<40}", "-" * 92]
    for coord, old, new in changes[:_MAX_PREVIEW_ROWS]:
        lines.append(f"{coord:<10} {_short(old):<40} {_short(new):<40}")
    if len(changes) > _MAX_PREVIEW_ROWS:
        lines.append(f"...[{len(changes) - _MAX_PREVIEW_ROWS} modifications supplementaires]")
    return "\n".join(lines)
