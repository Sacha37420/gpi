"""État du module cartographique, et description d'un fichier avant chantier.

**Ce fichier ne calcule rien** depuis la bascule vers le chantier
(to_do §7, lot 6) : `map_chantier_construire`/`map_chantier_executer`
(`aiw/tools/mapping_tools.py`) appellent directement
`aiw.mapping.chantier` et `Runtime.chantiers()`, jamais ce
contrôleur. Il ne reste ici que ce que `map_status` a besoin d'annoncer --
dépendances géospatiales installées, GDAL/PROJ réellement chargés, catalogue
des trois familles d'opérations -- pour que l'agent n'invente ni un outil ni
une opération qui n'existe pas -- et ce que `map_describe` rend d'un fichier
(couches, champs, CRS, compte face aux plafonds), pour qu'il n'invente pas
davantage un nom de champ. Il ne résout pas le dossier de travail lui-
même : le résoudre en dehors d'un chantier réel créerait ce dossier rien que
pour répondre à `map_status`, ce qu'un outil de lecture seule ne doit pas
faire (voir `mapping.travail.resoudre_dossier_travail`, appelé par
`chantier.construire()`, qui rend déjà cette alerte dans sa propre réponse).

Avant la bascule, ce fichier portait aussi le registre des sources
distantes (WFS, OGC API - Features, WCS), le chargement de fichier vers une
exécution nommée par `run_id`, le catalogue `map_op`/`map_plan_*` et le
rendu de carte de contrôle (`map_render`) : dix-sept outils au total. Le
chantier ne les rejoue pas sous ces noms -- il n'y a pas de registre de
sources distantes, pas d'exécution persistante entre appels, pas de rendu --
et ces capacités disparaissent avec eux (to_do_map_refonte.md §9, arbitrage
n°2, tranché par l'utilisateur le 2026-09-24 : ce qui a un remplaçant est
remplacé, le reste est retiré). La description d'un fichier est revenue le
2026-09-26 sous le nom `map_describe`, à la demande de l'utilisateur : sans
elle, un nom de champ faux ne se découvrait qu'au refus du chantier.
"""

from __future__ import annotations

from typing import Any

from ..config import MappingConfig
from ..errors import FeatureDisabled
from ..mapping.operations_attributaires import operations_attributaires
from ..mapping.operations_naires import operations_naires
from ..mapping.operations_unaires import operations_unaires
from ..mapping.primitives import (
    INSTALL_COMMAND,
    loaded_gdal,
    loaded_proj,
    missing_dependencies,
    proj_conflict,
)
from ..mapping.primitives.export import available_suffixes
from ..mapping.primitives.readers import READABLE_SUFFIXES, describe_local_file
from ..security.paths import WorkspaceGuard
from ._common import bound_result

#: Outils réellement disponibles. Annoncé par `status()` : un outil annoncé
#: mais absent est exactement ce qui pousse un modèle à inventer un appel,
#: puis à broder sur son résultat.
AVAILABLE_TOOLS: tuple[str, ...] = (
    "map_status",
    "map_describe",
    "map_chantier_construire",
    "map_chantier_executer",
)

#: Voisins d'un shapefile a resoudre par le gardien pour le decrire.
_VOISINS_SHP = (".dbf", ".shx", ".prj", ".cpg")


class MappingController:
    """État du module cartographique, et description d'un fichier avant chantier.

    Ne calcule rien : la description lit l'en-tête d'un fichier sans le
    transformer ni rien écrire, et le chantier vit dans `aiw.mapping.chantier`.
    """

    def __init__(self, config: MappingConfig, guard: WorkspaceGuard) -> None:
        self.config = config
        self.guard = guard

    def describe(self, chemin: str, spec: dict[str, Any] | None = None) -> dict[str, Any]:
        """Ce que contient réellement un fichier du dossier autorisé, confronté
        aux plafonds de l'utilisateur -- **avant** qu'un chantier ne le lise.

        Lecture seule, sans fenêtre, comme `excel_describe` : rien ne change
        chez l'utilisateur. Aucune valeur n'est rendue (ni coordonnée, ni
        emprise, ni contenu de champ) : une donnée cartographique se désigne.
        """
        if not self.config.enabled:
            raise FeatureDisabled(
                "Le module cartographique est désactivé : passe mapping.enabled à true "
                "dans ~/.aiw/config.json puis relance le serveur MCP."
            )
        absents = missing_dependencies()
        if absents:
            raise FeatureDisabled(
                f"Bibliothèques absentes : {', '.join(absents)}. Lance `{INSTALL_COMMAND}` "
                "dans le dépôt ai_wrapper."
            )
        cible = self.guard.resolve(
            chemin, must_exist=True, must_be_file=True, allowed_suffixes=READABLE_SUFFIXES
        )
        voisins = {}
        if cible.suffix.lower() == ".shp":
            for suffixe in _VOISINS_SHP:
                voisin = cible.with_suffix(suffixe)
                if voisin.exists():
                    voisins[suffixe] = self.guard.resolve(
                        self.guard.display(voisin), must_exist=True, must_be_file=True
                    )
        detail = describe_local_file(
            cible, self.guard.display(cible), sidecars=voisins, spec=spec
        )
        detail["plafonds"] = self._plafonds(detail)
        detail["next_actions"] = [
            "Désigne ce fichier comme source de map_chantier_construire, avec les noms de "
            "champs tels qu'ils figurent dans `fields` -- jamais de mémoire.",
            "Ce que le fichier ne déclare pas (CRS, nodata, type de donnée d'un raster) se "
            "demande à l'utilisateur, puis se déclare dans `spec` avec son origine.",
        ]
        return bound_result(detail, self.config.max_result_chars)

    def _plafonds(self, detail: dict[str, Any]) -> dict[str, Any]:
        """Le fichier face aux plafonds de la configuration : le test préalable.

        Un chantier sur une source trop grosse échoue après l'avoir lue ; ce
        compte le dit avant, avec les chiffres réels, pour que l'utilisateur
        décide de filtrer la source ou de relever son plafond.
        """
        if detail.get("kind") == "raster":
            pixels, octets = detail.get("n_pixels"), detail.get("memory_bytes")
            depasse: list[str] = []
            if pixels is not None and pixels > self.config.max_raster_pixels:
                depasse.append(
                    f"{pixels} pixels pour {self.config.max_raster_pixels} autorisés "
                    "(mapping.max_raster_pixels)"
                )
            if octets is not None and octets > self.config.max_raster_bytes:
                depasse.append(
                    f"{octets} octets en mémoire pour {self.config.max_raster_bytes} "
                    "autorisés (mapping.max_raster_bytes)"
                )
            return {
                "max_raster_pixels": self.config.max_raster_pixels,
                "max_raster_bytes": self.config.max_raster_bytes,
                "chargeable": not depasse,
                "depassements": depasse,
            }
        compte = detail.get("n_features")
        if compte is None:
            return {
                "max_features": self.config.max_features,
                "chargeable": None,
                "depassements": [],
                "note": (
                    "Nombre d'entités inconnu sans lecture complète (table, ou format "
                    "qui ne sait pas compter) : le plafond sera opposé par le chantier."
                ),
            }
        depasse = (
            [f"{compte} entités pour {self.config.max_features} autorisées (mapping.max_features)"]
            if compte > self.config.max_features
            else []
        )
        return {
            "max_features": self.config.max_features,
            "chargeable": not depasse,
            "depassements": depasse,
        }

    def status(self) -> dict[str, Any]:
        """Ce que le modèle ne peut pas deviner sur l'installation.

        Ne lève jamais : c'est le seul outil qui doit répondre alors même que
        le module est désactivé ou que rien n'est installé.
        """
        absents = missing_dependencies()
        warnings: list[str] = []
        if not self.config.enabled:
            warnings.append(
                "Le module cartographique est désactivé : passe mapping.enabled à "
                "true dans ~/.aiw/config.json puis relance le serveur MCP."
            )
        if absents:
            warnings.append(
                f"Bibliothèques absentes : {', '.join(absents)}. La lecture de "
                f"données et le calcul sont indisponibles tant que "
                f"`{INSTALL_COMMAND}` n'a pas été lancé dans le dépôt ai_wrapper. "
                "Les autres familles d'outils fonctionnent sans."
            )
        conflit = proj_conflict()
        if conflit:
            warnings.append(conflit)

        warnings.append(
            "Aucune source distante (WFS, OGC API - Features, WCS) n'est prise en "
            "charge : seules les sources fichier du dossier autorisé le sont. Un "
            "besoin de flux distant se signale à l'utilisateur ; il ne se contourne "
            "pas."
        )
        warnings.append(
            "Ce module ne rend plus de carte de contrôle : relis directement le "
            "fichier écrit par map_chantier_executer, ou compose une figure avec "
            "la famille figure_* si une image est nécessaire."
        )

        payload: dict[str, Any] = {
            "step": "status",
            "enabled": self.config.enabled,
            "dependencies": {
                "installed": not absents,
                "missing": absents,
                "install_command": INSTALL_COMMAND,
                "gdal": loaded_gdal(),
                "proj": loaded_proj(),
            },
            "readable_file_formats": list(READABLE_SUFFIXES),
            "writable_file_formats": available_suffixes(with_deps=not absents),
            #: Convention de la maison, pas une valeur imposee : `working_crs` est
            #: un parametre obligatoire de `map_chantier_construire`, sans defaut.
            "default_crs": self.config.default_crs,
            "operations": self._operations(),
            "available_tools": list(AVAILABLE_TOOLS),
            "warnings": warnings,
            "next_actions": [],
        }
        return bound_result(payload, self.config.max_result_chars)

    def _operations(self) -> list[dict[str, Any]]:
        """Catalogue des trois familles du chantier, tel que
        `map_chantier_construire` les accepte dans `steps[].famille`."""
        par_famille = (
            ("unaire", operations_unaires()),
            ("naire", operations_naires()),
            ("attributaire", operations_attributaires()),
        )
        return [
            {"famille": famille, "operation": nom, "resume": catalogue[nom].summary}
            for famille, catalogue in par_famille
            for nom in sorted(catalogue)
        ]
