"""Outils Excel.

Regle n2 du cahier des charges : **toute ecriture est precedee d'une
validation**. Les lectures (describe, read, find) sont libres. Chaque outil
d'ecriture calcule d'abord un apercu -- tableau `cellule | avant | apres` -- que
l'utilisateur voit avant de decider, puis n'ecrit que si le fichier n'a pas
change entre-temps.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from pydantic import Field

from ..approval.types import KIND_EXCEL
from ..runtime import Runtime
from ._common import approve_preview, document_session_key, guarded, with_decision

_NO_APPROVAL = {"approved": True, "scope": "not_required", "backend": "policy"}


def register(mcp: Any, runtime: Runtime) -> None:
    async def approve(preview: Any) -> dict[str, Any]:
        if not runtime.config.excel.require_approval_for_writes:
            return dict(_NO_APPROVAL)
        return await approve_preview(
            runtime, KIND_EXCEL, preview, session_key=document_session_key(preview)
        )

    # ---------------------------------------------------------------------- lectures

    @mcp.tool()
    @guarded(runtime, "excel_describe")
    async def excel_describe(
        path: Annotated[str, Field(description="Chemin .xlsx/.xlsm relatif au dossier autorise.")],
    ) -> dict[str, Any]:
        """Structure d'un classeur : feuilles, dimensions, avertissements.

        A appeler avant toute lecture ciblee ou toute ecriture : donne les noms
        exacts des feuilles et signale la presence de graphiques ou d'images,
        qu'un enregistrement par ce wrapper pourrait faire perdre.
        """
        return await asyncio.to_thread(runtime.excel().describe, path)

    @mcp.tool()
    @guarded(runtime, "excel_read")
    async def excel_read(
        path: Annotated[str, Field(description="Chemin .xlsx/.xlsm relatif au dossier autorise.")],
        sheet: Annotated[str, Field(description="Nom de la feuille. Vide = feuille active.")] = "",
        cell_range: Annotated[
            str, Field(description="Plage bornee, ex. 'A1:D50'. Vide = toute la zone utilisee.")
        ] = "",
        mode: Annotated[
            str, Field(description="'values' pour les valeurs calculees, 'formulas' pour les formules.")
        ] = "values",
    ) -> dict[str, Any]:
        """Lit une plage de cellules. Lecture seule, aucune validation requise.

        En mode 'values', une formule jamais recalculee par Excel renvoie null :
        relis alors en mode 'formulas'.
        """
        return await asyncio.to_thread(
            runtime.excel().read, path, sheet or None, cell_range or None, mode
        )

    @mcp.tool()
    @guarded(runtime, "excel_find")
    async def excel_find(
        path: Annotated[str, Field(description="Chemin du classeur.")],
        query: Annotated[str, Field(description="Texte cherche, insensible a la casse.")],
        sheet: Annotated[str, Field(description="Limiter a une feuille. Vide = toutes.")] = "",
        limit: Annotated[int, Field(description="Nombre maximum de resultats.", ge=1, le=1000)] = 100,
    ) -> dict[str, Any]:
        """Cherche un texte dans les cellules et renvoie leurs coordonnees. Lecture seule."""
        return await asyncio.to_thread(runtime.excel().find, path, query, sheet or None, limit)

    # --------------------------------------------------------------------- ecritures

    @mcp.tool()
    @guarded(runtime, "excel_create")
    async def excel_create(
        path: Annotated[str, Field(description="Chemin .xlsx a creer, relatif au dossier autorise.")],
        sheets: Annotated[
            list[str] | None,
            Field(description="Noms des feuilles a creer, dans l'ordre. Defaut : ['Feuil1']."),
        ] = None,
    ) -> dict[str, Any]:
        """Cree un classeur vide. **Demande une validation.**

        Si le fichier existe deja, il sera ECRASE : le dialogue de validation le
        signale explicitement et une sauvegarde est faite au prealable.
        """
        controller = runtime.excel()
        preview = await asyncio.to_thread(controller.preview_create, path, list(sheets or ["Feuil1"]))
        decision = await approve(preview)
        return with_decision(await asyncio.to_thread(controller.apply_create, preview), decision)

    @mcp.tool()
    @guarded(runtime, "excel_write")
    async def excel_write(
        path: Annotated[str, Field(description="Chemin du classeur existant.")],
        start_cell: Annotated[
            str, Field(description="Cellule superieure gauche de la zone ecrite, ex. 'B3'.")
        ],
        values: Annotated[
            list[list[Any]],
            Field(description="Tableau 2D de valeurs (texte, nombre, booleen, null). Une chaine "
                              "commencant par '=' est ecrite comme formule."),
        ],
        sheet: Annotated[str, Field(description="Nom de la feuille. Vide = feuille active.")] = "",
    ) -> dict[str, Any]:
        """Ecrit un bloc de cellules. **Demande une validation avec le detail avant/apres.**

        Toutes les lignes doivent avoir la meme largeur. L'utilisateur voit la
        liste exacte des cellules modifiees avant de decider.
        """
        controller = runtime.excel()
        preview = await asyncio.to_thread(
            controller.preview_write, path, sheet or None, start_cell, values
        )
        decision = await approve(preview)
        return with_decision(await asyncio.to_thread(controller.apply_write, preview), decision)

    @mcp.tool()
    @guarded(runtime, "excel_append_rows")
    async def excel_append_rows(
        path: Annotated[str, Field(description="Chemin du classeur existant.")],
        rows: Annotated[list[list[Any]], Field(description="Lignes a ajouter a la suite des donnees.")],
        sheet: Annotated[str, Field(description="Nom de la feuille. Vide = feuille active.")] = "",
    ) -> dict[str, Any]:
        """Ajoute des lignes apres la derniere ligne utilisee. **Demande une validation.**"""
        controller = runtime.excel()
        preview = await asyncio.to_thread(controller.preview_append, path, sheet or None, rows)
        decision = await approve(preview)
        return with_decision(await asyncio.to_thread(controller.apply_append, preview), decision)

    @mcp.tool()
    @guarded(runtime, "excel_extend_formula")
    async def excel_extend_formula(
        path: Annotated[str, Field(description="Chemin du classeur existant.")],
        source_range: Annotated[
            str,
            Field(description="Plage d'une seule ligne portant les formules a etendre, ex. 'A2:BZ2'."),
        ],
        row_count: Annotated[
            int, Field(description="Nombre de lignes a generer sous la ligne source.", ge=1, le=2000)
        ],
        sheet: Annotated[str, Field(description="Nom de la feuille. Vide = feuille active.")] = "",
    ) -> dict[str, Any]:
        """Etend une ligne de formules vers le bas. **Demande une validation.**

        Reproduit chaque formule de `source_range` sur `row_count` lignes en
        dessous, en incrementant les references relatives (`sheet_Inputs!F2`
        devient `F3`, `F4`...) et en laissant intactes celles figees par `$`
        (`sheet_data!$F$4`). Une valeur qui n'est pas une formule est recopiee
        telle quelle sur chaque ligne generee.

        Sert a eprouver une methode de calcul sur plusieurs lignes de test,
        dans une copie du classeur reservee a cet usage -- pas a modifier le
        classeur livrable, qui ne doit garder qu'une seule ligne de formule
        pour l'import pyabcd.
        """
        controller = runtime.excel()
        preview = await asyncio.to_thread(
            controller.preview_extend_formula, path, sheet or None, source_range, row_count
        )
        decision = await approve(preview)
        return with_decision(
            await asyncio.to_thread(controller.apply_extend_formula, preview), decision
        )

    @mcp.tool()
    @guarded(runtime, "excel_sheet")
    async def excel_sheet(
        path: Annotated[str, Field(description="Chemin du classeur existant.")],
        operation: Annotated[str, Field(description="'add', 'delete' ou 'rename'.")],
        name: Annotated[str, Field(description="Feuille concernee (ou nom de la feuille a creer).")],
        new_name: Annotated[str, Field(description="Nouveau nom, uniquement pour 'rename'.")] = "",
    ) -> dict[str, Any]:
        """Ajoute, supprime ou renomme une feuille. **Demande une validation.**

        'delete' est irreversible dans le fichier : le dialogue indique le volume
        de donnees perdu et une sauvegarde est faite au prealable.
        """
        controller = runtime.excel()
        preview = await asyncio.to_thread(
            controller.preview_sheet_op, path, operation, name, new_name
        )
        decision = await approve(preview)
        return with_decision(await asyncio.to_thread(controller.apply_sheet_op, preview), decision)

    @mcp.tool()
    @guarded(runtime, "excel_format")
    async def excel_format(
        path: Annotated[str, Field(description="Chemin du classeur existant.")],
        cell_range: Annotated[str, Field(description="Plage bornee, ex. 'A1:D1'.")],
        sheet: Annotated[str, Field(description="Nom de la feuille. Vide = feuille active.")] = "",
        bold: Annotated[bool | None, Field(description="Mettre en gras.")] = None,
        italic: Annotated[bool | None, Field(description="Mettre en italique.")] = None,
        fill_rgb: Annotated[str, Field(description="Couleur de fond hexadecimale, ex. 'FFF2CC'.")] = "",
        number_format: Annotated[
            str, Field(description="Format de nombre Excel, ex. '#,##0.00' ou '0.0%'.")
        ] = "",
        wrap_text: Annotated[bool | None, Field(description="Renvoi a la ligne automatique.")] = None,
        column_width: Annotated[
            float | None, Field(description="Largeur appliquee aux colonnes de la plage.")
        ] = None,
    ) -> dict[str, Any]:
        """Applique une mise en forme a une plage. **Demande une validation.**"""
        style = {
            "bold": bold,
            "italic": italic,
            "fill_rgb": fill_rgb,
            "number_format": number_format,
            "wrap_text": wrap_text,
            "column_width": column_width,
        }
        controller = runtime.excel()
        preview = await asyncio.to_thread(
            controller.preview_format, path, sheet or None, cell_range, style
        )
        decision = await approve(preview)
        return with_decision(await asyncio.to_thread(controller.apply_format, preview), decision)
