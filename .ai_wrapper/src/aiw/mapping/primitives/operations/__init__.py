"""Ce qui reste du catalogue d'operations historique : `LayerRef` seul.

Le catalogue ferme lui-meme (`CATALOG`, `Operation`, `register`, `operation`,
les modules de famille `aggregate`/`fields`/`geometry`/`joins`/`quality`/
`raster`/`selection`) portait `map_op`/`map_plan_*`, retires lors de la
bascule vers `mapping_refonte` (to_do §7, lot 6) : le chantier ne rejoue pas
ce catalogue, chaque famille (`operations_unaires`/`operations_naires`/
`operations_attributaires`) porte desormais le sien.

`LayerRef` seul survit ici parce que `operations/_common.py` -- repris tel
quel par les trois nouvelles familles (`from .primitives.operations._common
import ...`, depuis `aiw.mapping`) -- en depend (`from . import LayerRef`)
pour typer une couche recue en parametre. Le deplacer aurait ete un
changement plus large que ce que le lot 6 demandait.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ....errors import LayerError


@dataclass
class LayerRef:
    """Une couche chargee, telle qu'une operation la recoit.

    Porte son type et son role : c'est la couche qui les connait, pas
    l'appelant.
    """

    layer_id: str
    meta: dict[str, Any]
    #: Renseigne pour une couche vectorielle : un `GeoDataFrame`.
    frame: Any = None
    #: Renseigne pour une couche raster : un `RasterData`, grille et masque
    #: compris. Les deux ne sont jamais tous les deux presents -- une couche a
    #: un type, et c'est elle qui le porte.
    raster: Any = None

    @property
    def type(self) -> str:
        return str(self.meta.get("type", "vecteur"))

    @property
    def kind(self) -> str:
        """Nature d'un raster : `continu` ou `categoriel`. Vide pour un vecteur."""
        return str(self.meta.get("kind", ""))

    @property
    def role(self) -> str:
        return str(self.meta.get("role", "donnee"))

    @property
    def schema(self) -> list[dict[str, Any]]:
        return list(self.meta.get("schema") or [])

    @property
    def crs(self) -> str:
        return str((self.meta.get("crs") or {}).get("travail", ""))

    def columns(self) -> list[str]:
        """Noms internes des champs, geometrie exclue."""
        return [str(champ["name"]) for champ in self.schema]

    def column(self, demande: Any, *, quoi: str = "Champ") -> str:
        """Nom interne d'un champ designe par son nom d'origine ou son nom interne.

        Un nom inconnu leve une erreur qui liste les noms reels ; il n'y a
        jamais de rapprochement au plus proche.
        """
        nom = str(demande or "").strip()
        par_origine = {str(c["source_name"]): str(c["name"]) for c in self.schema}
        internes = set(par_origine.values())
        if nom in par_origine:
            return par_origine[nom]
        if nom in internes:
            return nom
        reels = ", ".join(sorted(par_origine)) or "(aucun)"
        raise LayerError(
            f"{quoi} '{demande}' absent de la couche '{self.layer_id}'. Champs reels : "
            f"{reels}.",
        )

    def source_name(self, interne: str) -> str:
        """Nom d'origine d'un champ : celui que les cartes et les exports affichent."""
        for champ in self.schema:
            if str(champ["name"]) == interne:
                return str(champ["source_name"])
        return interne


__all__ = ["LayerRef"]
