"""`Ecrivain` : un par suffixe, catalogue fermé, `verifier()` avant `ecrire()`.

« Un écrivain peut-il refuser avant la validation du chantier, puisque c'est
le seul moment où l'utilisateur décide ? » (dossier D, point dur). Réponse
retenue : oui, à condition que `verifier()` — jamais `ecrire()` — porte
**tous** les refus métier, y compris ceux qui ne l'étaient pas avant.

**Deux défauts réels du code actuel, trouvés par le dossier D, corrigés
ici :**

1. Le refus `.asc` multibande était levé dans `write_raster_output`, appelée
   seulement par l'écriture réelle — donc après la fenêtre. Il migre dans
   `verifier()`.
2. Le refus « `.shp` géométries mixtes » n'existait **nulle part**, malgré
   le caveat statique qui l'annonce. `verifier()` le calcule réellement,
   depuis `CarteVecteur.geometry_types` (déjà disponible, pas recalculé).

**Pas de hiérarchie de classes par suffixe** (recommandation du dossier D,
§3.3 du to_do : « l'héritage sert à partager une garantie, jamais du code »)
— les neuf formats ne partagent aucune garantie qui varierait entre eux,
seulement des données (catalogue déjà fermé dans `aiw.mapping.export`,
réemployé tel quel). Une seule classe `Ecrivain`, une instance par entrée du
catalogue.

Toute la logique de calcul (CRS de sortie, troncature de noms `.shp`,
écriture GDAL) vient d'`aiw.mapping.export`, inchangée — cette classe
réordonne les appels, elle ne les réécrit pas.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..errors import LayerError, MappingError
from .carte_raster import CarteRaster
from .carte_vecteur import CarteVecteur
from .primitives import export as _export_reel
from .primitives.export import EXPORT_FORMATS, ExportFormat
from .primitives.lineage import check_exportable

Carte = CarteVecteur | CarteRaster

_HINT = (
    "verifier() porte tous les refus de format : un chantier qui l'appelle avant la "
    "fenêtre ne doit jamais voir ecrire() refuser à sa place."
)


@dataclass(frozen=True)
class Reserve:
    """Une ligne que la fenêtre de validation doit montrer.

    `dynamique=False` : vraie pour ce format, quelle que soit la donnée
    (`ExportFormat.caveats`). `dynamique=True` : calculée sur **cette**
    carte précise (renommages réels, avertissement RFC 7946 seulement s'il
    s'applique) — jamais une mise en garde générique.
    """

    texte: str
    dynamique: bool = False


def _meta_of(carte: Carte) -> dict[str, Any]:
    """Le dict `{type, role, layer_id}` qu'attendent les fonctions réemployées
    d'`aiw.mapping.export`, construit sans dupliquer leur logique."""
    return {
        "type": "raster" if isinstance(carte, CarteRaster) else "vecteur",
        "role": carte.role,
        "layer_id": carte.layer_id,
    }


@dataclass(frozen=True)
class Ecrivain:
    """Un format de sortie : ce qu'il vérifie avant d'écrire, ce qu'il écrit."""

    format_: ExportFormat

    @property
    def suffix(self) -> str:
        return self.format_.suffix

    # ------------------------------------------------------------- verifier()

    def verifier(
        self, carte: Carte, *, working_crs: str, crs_demande: str | None = None
    ) -> tuple[str, list[Reserve]]:
        """Tous les refus et toutes les réserves, **avant** toute écriture.

        Rend le CRS de sortie effectif et la liste des réserves à montrer.
        Lève sur tout refus métier — y compris les deux ajoutés ici. Jamais
        appelée après `ecrire()` a commencé ; jamais elle-même n'écrit quoi
        que ce soit.
        """
        meta = _meta_of(carte)
        _export_reel.check_exportable_role(meta)
        check_exportable(carte.lineage, layer_id=carte.layer_id)
        _export_reel.check_layer_format(self.format_, meta)

        reserves = [Reserve(texte=c, dynamique=False) for c in self.format_.caveats]

        if isinstance(carte, CarteRaster):
            crs_effectif = crs_demande or str(carte.crs)
            _export_reel.check_raster_output_crs(crs_effectif, working_crs)
            self._verifier_raster(carte, reserves)
            return crs_effectif, reserves

        return self._verifier_vecteur(carte, working_crs, crs_demande, reserves)

    def _verifier_raster(self, carte: CarteRaster, reserves: list[Reserve]) -> None:
        """Défaut n°1 corrigé : le refus multibande migre ici, avant la fenêtre."""
        if self.suffix == ".asc" and carte.n_bands != 1:
            raise MappingError(
                f"La grille ASCII n'écrit qu'une bande, et '{carte.layer_id}' en porte "
                f"{carte.n_bands}. Exporte en .tif, qui les garde toutes, ou extrais la "
                "bande voulue avant l'export.",
                hint=_HINT,
            )

    def _verifier_vecteur(
        self,
        carte: CarteVecteur,
        working_crs: str,
        crs_demande: str | None,
        reserves: list[Reserve],
    ) -> tuple[str, list[Reserve]]:
        bounds = tuple(carte.frame.total_bounds) if carte.n_features else None
        autorises = _export_reel.allowed_output_crs(working_crs, bounds, str(carte.crs))
        crs_effectif, avertissements_crs = _export_reel.resolve_output_crs(
            crs_demande, format_=self.format_, working_crs=working_crs, autorises=autorises
        )
        reserves += [Reserve(texte=a, dynamique=True) for a in avertissements_crs]

        if self.suffix == ".shp":
            self._verifier_shapefile(carte, reserves)

        return crs_effectif, reserves

    def _verifier_shapefile(self, carte: CarteVecteur, reserves: list[Reserve]) -> None:
        """Renommages réels (déjà présents) et défaut n°2 corrigé : le refus
        « géométries mixtes », absent du code actuel malgré le caveat qui
        l'annonce, calculé ici depuis `geometry_types` (déjà disponible)."""
        _, renommes = _export_reel.shapefile_field_map(carte.schema)
        if renommes:
            reserves.append(
                Reserve(texte="Champs renommés : " + "; ".join(renommes), dynamique=True)
            )
        types = carte.geometry_types
        if len(types) > 1:
            raise LayerError(
                f"'{carte.layer_id}' porte plusieurs types de géométrie ({', '.join(types)}) "
                ": un .shp n'en accepte qu'un seul par fichier. Sépare la couche par type "
                "(`eclater`), ou exporte en .gpkg, qui accepte les géométries mixtes.",
                hint=_HINT,
            )

    # ---------------------------------------------------------------- ecrire()

    def ecrire(self, carte: Carte, chemin: Path, *, crs: str, working_crs: str) -> dict[str, Any]:
        """Écrit réellement. Ne doit jamais être appelée sans un `verifier()`
        préalable réussi sur la même carte, le même format, le même CRS."""
        if isinstance(carte, CarteRaster):
            return _export_reel.write_raster_output(
                carte.raster, path=chemin, format_=self.format_, working_crs=working_crs
            )
        if self.format_.family == "table":
            return _export_reel.write_table_output(
                carte.frame,
                path=chemin,
                format_=self.format_,
                crs=crs,
                working_crs=working_crs,
                schema=carte.schema,
            )
        return _export_reel.write_vector_output(
            carte.frame,
            path=chemin,
            format_=self.format_,
            crs=crs,
            schema=carte.schema,
            working_crs=working_crs,
        )


#: Catalogue fermé, construit une fois depuis `aiw.mapping.export.EXPORT_FORMATS`
#: (§3.5 du to_do : pas de construction dynamique par ailleurs — celle-ci a
#: lieu une seule fois, à l'import, à partir d'une donnée déjà fermée).
ECRIVAINS: dict[str, Ecrivain] = {
    suffixe: Ecrivain(format_=format_) for suffixe, format_ in EXPORT_FORMATS.items()
}


def ecrivain_pour(chemin: str, *, disponibles: list[str] | None = None) -> Ecrivain:
    """L'écrivain pour l'extension de `chemin`, ou le refus déjà écrit par
    `aiw.mapping.export.get_format` (formats et pilotes réels, pas recités)."""
    format_ = _export_reel.get_format(chemin, disponibles=disponibles)
    return ECRIVAINS[format_.suffix]


__all__ = ["ECRIVAINS", "Carte", "Ecrivain", "Reserve", "ecrivain_pour"]
