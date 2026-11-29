"""`office_image_op` : preparer une image avant de l'inserer, sans toucher a la source.

**Un seul outil, quatre operations nommees**, sous le prefixe `office_` plutot
que sous un prefixe neuf : une image sert Word, PowerPoint et les figures, et la
loger dans l'une des trois familles la rendrait introuvable depuis les deux
autres. Un prefixe de plus aurait ete une famille de plus a annoncer et a
charger a chaque session.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..approval.types import KIND_WORD
from ..office.images import PIEGE_EMF, RAPPORTS
from ..runtime import Runtime
from ._common import approve_preview, document_session_key, guarded, with_decision


class _Image(BaseModel):
    """Socle des operations d'image : d'ou l'on lit, ou l'on ecrit.

    `extra="forbid"` pour la meme raison qu'ailleurs : sans lui, un champ hors
    schema est accepte puis jete en silence, et l'agent conclut qu'il a agi.

    **Les noms de champ sont choisis contre les homonymes.** `image_source` et
    non `source` -- `source` designe deja le document d'origine d'une figure
    dans `copier_figure`, et un homonyme aux deux sens differents se renomme
    plutot qu'il ne s'unifie. De meme `largeur_px` et non `largeur_pouces` : ce
    module compte en pixels, l'insertion compte en pouces, et les confondre
    produirait une image mille fois trop grande sans qu'aucune erreur ne soit
    levee.
    """

    model_config = ConfigDict(extra="forbid")

    image_source: str = Field(
        description=(
            "Image a preparer, dans le dossier autorise. Lisible : PNG, JPEG,"
            " WebP, AVIF, TIFF, BMP, GIF, JPEG2000. **Le HEIC n'est pas lisible**"
            " (`pillow-heif` n'est deliberement pas installe)."
        )
    )
    destination: str = Field(
        description=(
            "Fichier a ecrire. **Le fichier source n'est jamais modifie.** Le"
            " format vient de l'extension : .png, .jpg, .tif, .bmp ou .gif --"
            " ceux qu'Office accepte a l'insertion."
        )
    )


class ConvertirImage(_Image):
    """Convertit vers un format insérable dans Office."""

    operation: Literal["convertir"] = "convertir"
    qualite: int = Field(
        default=90, ge=1, le=100, description="Qualite JPEG. Ignoree pour les autres formats."
    )


class RognerImage(_Image):
    """Rogne a une boite donnee en pixels."""

    operation: Literal["rogner"] = "rogner"
    gauche_px: int = Field(default=0, ge=0, description="Bord gauche de la boite, en pixels.")
    haut_px: int = Field(default=0, ge=0, description="Bord superieur de la boite, en pixels.")
    largeur_px: int = Field(gt=0, description="Largeur de la boite, en pixels.")
    hauteur_px: int = Field(gt=0, description="Hauteur de la boite, en pixels.")


class RedimensionnerImage(_Image):
    """Redimensionne, en conservant le rapport si une seule dimension est donnee."""

    operation: Literal["redimensionner"] = "redimensionner"
    largeur_px: int | None = Field(
        default=None, gt=0, description="Largeur visee. Omise, elle suit la hauteur."
    )
    hauteur_px: int | None = Field(
        default=None, gt=0, description="Hauteur visee. Omise, elle suit la largeur."
    )


class CadrerImage(_Image):
    """Rogne **au centre** jusqu'a un rapport, sans jamais deformer."""

    operation: Literal["cadrer"] = "cadrer"
    rapport: Literal["16:9", "4:3", "1:1", "3:2", "a4_paysage", "a4_portrait"] = Field(
        default="16:9",
        description=(
            "Rapport vise. L'image est **rognee au centre**, jamais deformee ni"
            " completee par des bandes : l'apercu dit quel pourcentage est"
            " ecarte. Si le sujet n'est pas au centre, emploie `rogner`."
        ),
    )


OperationDImage = Annotated[
    ConvertirImage | RognerImage | RedimensionnerImage | CadrerImage,
    Field(discriminator="operation"),
]


def register(mcp: Any, runtime: Runtime) -> None:
    @mcp.tool()
    @guarded(runtime, "office_image_op")
    async def office_image_op(
        operation: Annotated[
            OperationDImage,
            Field(description="L'operation de preparation et ses parametres."),
        ],
    ) -> dict[str, Any]:
        """Prepare une image pour Office. **Le fichier source ne bouge jamais.**

        Quatre gestes : `convertir` (un WebP ou un AVIF qu'Office refuse devient
        un PNG), `rogner`, `redimensionner`, et `cadrer` -- qui rogne **au
        centre** jusqu'a un rapport, pour un fond de diapositive.

        **L'apercu dit ce que l'operation coute** : transparence perdue en JPEG,
        pourcentage d'image ecarte par un cadrage, deformation d'un
        redimensionnement a deux dimensions. Rien de cela ne leve d'erreur -- ce
        sont des resultats valides et faux, et l'apercu est la seule occasion de
        les refuser.

        Pas de vectorisation : Office refuse le SVG a l'insertion.

        Details et pieges : `aiw://docs/office`.
        """
        controller = runtime.images()
        charge: dict[str, Any] = operation.model_dump()
        nom = charge.pop("operation")
        preview = await asyncio.to_thread(controller.preview_image_op, nom, charge)
        decision = await approve_preview(
            runtime, KIND_WORD, preview, session_key=document_session_key(preview)
        )
        return with_decision(
            await asyncio.to_thread(controller.apply_image_op, preview), decision
        )


#: Reexporte pour `office_capabilities`, qui doit dire ce qui est possible.
CATALOGUE_IMAGE = {
    "operations": ["convertir", "rogner", "redimensionner", "cadrer"],
    "rapports": sorted(RAPPORTS),
    "piege_emf": PIEGE_EMF,
}
