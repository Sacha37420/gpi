"""`CarteRaster` : une grille chargée — valeurs, `nodata`, nature, lignée.

Même décision que `CarteVecteur` : pas de classe mère commune (synthèse §2/§3).
`depuis_fichier` enveloppe `aiw.mapping.raster.read.read_raster_file`, déjà
correct, plutôt que de relire un GeoTIFF depuis zéro.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import LayerError
from .carte_vecteur import ROLES
from .crs import CodeEPSG
from .objects import garantie, register_carte_class
from .primitives.lineage import Lineage
from .primitives.raster import RasterData
from .primitives.raster.read import read_raster_file
from .primitives.readers import file_digest


@register_carte_class
@dataclass
class CarteRaster:
    """Une grille, ses valeurs, son `nodata`, sa nature, sa lignée.

    `raster.kind` (`continu`/`categoriel`) porte déjà, dans
    `aiw.mapping.raster.RasterData`, l'invariant qui interdit une méthode
    interpolante sur un catégoriel (`check_resampling`) — réemployé tel quel,
    pas redéclaré ici.
    """

    layer_id: str
    role: str
    crs: CodeEPSG
    raster: RasterData
    lineage: Lineage
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.role not in ROLES:
            raise LayerError(
                f"Rôle de couche inconnu : {self.role!r}. Attendu : {', '.join(ROLES)}.",
                hint="Une couche est 'donnee' (une mesure) ou 'fond_de_plan' (des pixels "
                "de rendu, sans valeur lisible).",
            )

    @property
    def kind(self) -> str:
        return self.raster.kind

    @property
    def n_bands(self) -> int:
        return self.raster.count

    @garantie
    def refuser_si_fond_de_plan(self, *, operation: str) -> None:
        """Symétrique de `CarteVecteur.refuser_si_fond_de_plan` (interdit n°11)."""
        if self.role == "fond_de_plan":
            raise LayerError(
                f"'{self.layer_id}' est un fond de plan : ses pixels sont des couleurs de "
                f"rendu, pas des valeurs. '{operation}' la refuse en entrée.",
                hint="Un fond de plan se pose sous une carte ; il ne se croise avec rien.",
            )

    @classmethod
    def depuis_fichier(
        cls,
        chemin: Path,
        *,
        layer_id: str,
        display_path: str,
        working_crs: str,
        spec: dict[str, Any],
        max_pixels: int,
        max_bytes: int,
        default_resampling: dict[str, str],
        role: str = "donnee",
    ) -> CarteRaster:
        donnees, trajet, avertissements, litteraux = read_raster_file(
            chemin,
            display_path,
            working_crs=working_crs,
            spec=spec,
            max_pixels=max_pixels,
            max_bytes=max_bytes,
            default_resampling=default_resampling,
        )

        lineage = Lineage()
        lineage.add_file_source(
            display_path=display_path,
            file_format=chemin.suffix.lower(),
            digest=file_digest(chemin),
            size_bytes=chemin.stat().st_size,
            native_crs=trajet.get("natif"),
        )
        lineage.set_crs(
            natif=trajet.get("natif"),
            travail=str(trajet.get("travail") or working_crs),
            methode=str(trajet.get("methode") or ""),
        )
        for litteral in litteraux:
            lineage.add_literal(**litteral)

        return cls(
            layer_id=layer_id,
            role=role,
            crs=CodeEPSG.travail(working_crs),
            raster=donnees,
            lineage=lineage,
            warnings=list(avertissements),
        )


__all__ = ["CarteRaster"]
