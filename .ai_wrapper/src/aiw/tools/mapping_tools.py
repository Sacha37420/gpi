"""Outils cartographiques.

Cette famille se comporte comme celle de l'analyse et non comme les cinq
autres : elle calcule dans un dossier de travail qui lui appartient. En
echange, le seul geste qui sorte de ce dossier -- ecrire chez l'utilisateur --
est valide.

La regle qui prime sur toutes les autres, et que chaque outil de cette famille
rappelle : **une donnee cartographique n'entre que par une source identifiee ;
le modele la designe, il ne la fournit jamais.** Aucun outil `map_*` n'accepte
donc de geometrie, de coordonnee, de toponyme ni de valeur de pixel en
parametre -- pas par consigne, mais parce que la signature ne le permet pas.

**Le chantier est la voie unique de production** (to_do_map_refonte.md §9,
arbitrage n5) : `map_chantier_construire` declare et calcule reellement un
chantier complet -- sources, etapes, sortie -- mais uniquement dans le
dossier de travail, sans rien ecrire chez l'utilisateur ; `map_chantier_executer`
est le seul geste qui ecrive reellement, sous une seule fenetre de validation.
Une source n'est jamais qu'un fichier deja resolu par le gardien de
l'utilisateur : il n'y a pas de registre de sources distantes (WFS, OGC API,
WCS), pas d'execution persistante entre appels ni de rendu de carte de
controle -- ces capacites de l'ancien module a dix-sept outils ont disparu
avec la bascule (to_do_map_refonte.md §7, lot 6) plutot que d'etre reprises
sans remplacement reel. Le socle qu'il exposait -- lecteurs, lignee, extent,
raster, primitives d'operations -- survit, lui, sous `aiw.mapping.primitives`.
`map_status` annonce ce qui existe reellement --
dependances, formats, operations, outils -- pour que l'agent n'en invente
pas ; `map_describe` dit ce qu'un fichier contient, pour qu'il n'invente pas
davantage un nom de champ.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from ..recettes import service as recettes
from ..recettes.format import FAMILLE_CARTOGRAPHIE
from ..runtime import Runtime
from ._common import guarded

# La lecture de la declaration, l'apercu, la sauvegarde et l'ecriture vivent
# dans `aiw.controllers.chantier` : la recette rejouee par `aiw recette
# rejouer` y passe aussi, et une seule sequence ne peut pas deriver d'elle-meme.


class LectureDeFichier(BaseModel):
    """Comment lire un fichier a decrire -- et rien d'autre.

    **Un modele ferme, pas un objet libre** : `map_describe` est une lecture, et
    un parametre qui accepterait n'importe quelle structure accepterait une
    geometrie (voir `test_aucun_outil_map_n_accepte_de_donnee_geometrique`).
    Seules les cinq cles qui disent *comment lire* y ont place ; ce qui se
    *declare* (CRS, `nodata`...) appartient au chantier, avec son origine.
    """

    model_config = ConfigDict(extra="forbid")

    couche: str | None = Field(default=None, description="Couche d'un conteneur.")
    feuille: str | None = Field(default=None, description="Feuille d'un classeur.")
    separateur: str | None = Field(default=None, description="Separateur d'un CSV.")
    decimale: str | None = Field(default=None, description="Marque decimale d'un CSV.")
    encodage: str | None = Field(default=None, description="Encodage d'un CSV.")


def _construire_chantier(
    runtime: Runtime,
    working_crs: str,
    sources: list[dict[str, Any]],
    sortie: dict[str, Any],
    steps: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Le travail synchrone de `map_chantier_construire` -- appele via
    `asyncio.to_thread`, comme tout calcul reel de cette famille.

    La declaration est gardee a cote du chantier construit : c'est elle qui
    devient la recette a l'execution."""
    declaration: dict[str, Any] = {
        "working_crs": working_crs,
        "sources": sources,
        "sortie": sortie,
    }
    if steps is not None:
        declaration["steps"] = steps
    return recettes.construire(runtime, FAMILLE_CARTOGRAPHIE, declaration).reponse


def register(mcp: Any, runtime: Runtime) -> None:
    @mcp.tool()
    @guarded(runtime, "map_status")
    async def map_status() -> dict[str, Any]:
        """Etat du module cartographique : dependances, catalogue des operations.

        A APPELER AVANT tout travail cartographique. Les bibliotheques
        geospatiales (geopandas, shapely, pyproj, pyogrio, rasterio) sont un
        extra optionnel : la passerelle demarre sans elles, et c'est cet outil --
        le seul qui reponde meme quand rien n'est installe -- qui donne la
        commande d'installation exacte.

        Il dit aussi **quelle GDAL est reellement chargee** : `pyogrio` et
        `rasterio` embarquent chacun la leur, et deux roues d'origines
        differentes cassent l'import de facon illisible, surtout sous Windows.

        Rend le catalogue des trois familles d'operations du chantier
        (unaire, naire, attributaire), les formats de fichiers reellement
        lisibles et ecrivables, et la liste des outils cartographiques
        reellement disponibles -- quatre : `map_status`, `map_describe`,
        `map_chantier_construire`, `map_chantier_executer`. Il n'existe plus
        de registre de sources distantes ni de rendu de carte de controle :
        n'en propose pas. N'annonce a l'utilisateur que ce qui figure dans ces
        listes : une donnee cartographique ne vient jamais de ta memoire, et un
        outil non liste n'existe pas.
        """
        return await asyncio.to_thread(runtime.mapping().status)

    @mcp.tool()
    @guarded(runtime, "map_describe")
    async def map_describe(
        chemin: Annotated[
            str,
            Field(
                description=(
                    "Fichier a decrire, relatif au dossier autorise (vecteur, table ou "
                    "raster -- voir map_status.readable_file_formats)."
                )
            ),
        ],
        spec: Annotated[
            LectureDeFichier | None,
            Field(
                description=(
                    "Optionnel : comment lire le fichier -- 'couche' d'un conteneur, "
                    "'feuille', 'separateur', 'decimale', 'encodage' d'une table."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Ce que contient REELLEMENT un fichier geographique, avant tout chantier.

        A APPELER AVANT map_chantier_construire sur tout fichier que tu n'as pas
        encore decrit. Rend les couches d'un conteneur, les noms et types de
        champs **tels que le producteur les a ecrits**, le type de geometrie, le
        CRS declare (ou son absence), l'encodage, le nombre d'entites -- ou,
        pour un raster, dimensions, resolution, bandes, `nodata` et poids en
        memoire. Sans ce passage tu ecriras `code_insee` la ou le fichier porte
        `insee_com`, et l'erreur ne se verra qu'au refus du chantier.

        `plafonds` confronte le fichier aux plafonds de l'utilisateur
        (`mapping.max_features`, `max_raster_pixels`, `max_raster_bytes`) :
        `chargeable: false` dit, chiffres a l'appui, qu'un chantier sur ce
        fichier sera refuse. Rapporte ces chiffres a l'utilisateur -- c'est a
        lui de filtrer la source ou de relever le plafond, pas a toi.

        **Aucune valeur n'est rendue** : ni coordonnee, ni emprise, ni contenu
        de champ. Une donnee cartographique se designe ; un outil qui rendrait
        des nombres t'inviterait a les recopier. Lecture seule : aucune fenetre
        ne s'ouvre, rien ne change chez l'utilisateur. Lis les `warnings` : CRS
        absent, `nodata` absent, encodage non declare -- ce qui manque se
        demande a l'utilisateur et se declare dans `spec`, jamais de memoire.
        """
        reglages = spec.model_dump(exclude_none=True) if spec is not None else None
        return await asyncio.to_thread(runtime.mapping().describe, chemin, reglages)

    # ---------------------------------------------------------------- chantier

    @mcp.tool()
    @guarded(runtime, "map_chantier_construire")
    async def map_chantier_construire(
        working_crs: Annotated[
            str,
            Field(
                description=(
                    "CRS de travail de ce chantier, sous la forme 'EPSG:<code>' (ex. "
                    "'EPSG:2154'). Ne change pas en cours de chantier."
                )
            ),
        ],
        sources: Annotated[
            list[dict[str, Any]],
            Field(
                description=(
                    "Une source par entree : {'nom': ..., 'chemin': ..., "
                    "'display_path': ..., 'role': 'donnee' (par defaut), "
                    "'type': 'vecteur' (par defaut) ou 'raster'}. 'chemin' est "
                    "relatif au dossier autorise, comme partout ailleurs -- jamais "
                    "un chemin absolu ni '..'. 'spec' optionnel (objet) ; un "
                    "'.shp' embarque automatiquement ses voisins "
                    "'.dbf'/'.shx'/'.prj' s'ils existent. Les plafonds (entites, "
                    "pixels, octets) viennent de la configuration de "
                    "l'utilisateur et ne se passent pas ici."
                )
            ),
        ],
        sortie: Annotated[
            dict[str, Any],
            Field(
                description=(
                    "La sortie du chantier : {'layer_id': ..., 'chemin': ..., "
                    "'display_path': ..., 'crs': absent ou 'EPSG:...'}. 'chemin' "
                    "est relatif au dossier autorise et n'a pas besoin d'exister : "
                    "c'est map_chantier_executer qui le creera."
                )
            ),
        ],
        steps: Annotated[
            list[dict[str, Any]] | None,
            Field(
                description=(
                    "Etapes ordonnees, chacune {'nom_sortie': ..., 'famille': "
                    "'unaire'|'naire'|'attributaire', 'operation': ..., 'entrees': "
                    "[...], 'params': {...}, 'emprise': absent ou designee}. Une "
                    "etape nomme ses entrees PARMI les noms de sources ou d'etapes "
                    "DEJA DECLAREES avant elle, jamais par index. Absent ou vide : "
                    "la sortie est une source telle quelle, sans transformation."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Construit et EXECUTE REELLEMENT un chantier cartographique complet --
        mais UNIQUEMENT dans le dossier de travail. Rien n'est encore ecrit dans
        le dossier de l'utilisateur : aucune fenetre ne s'ouvre ici.

        C'est le chantier, et non `map_op`/`map_plan_run`, qui produit desormais
        une carte livrable (arbitrage n5 : voie de production unique). Chaque
        source est chargee reellement, chaque etape est executee reellement avec
        son `report` et ses `warnings` reels, et l'ecrivain de sortie est deja
        interroge sur ce qu'il refuserait -- geometrie mixte sur un `.shp`,
        raster multibande sur un `.asc`... -- avant que quoi que ce soit ne soit
        montre : un refus de format arrive donc ici, pas a l'execution.

        Le retour porte `texte` (exactement ce qu'une fenetre de validation
        montrerait) et `graphe` (sa disposition deja calculee, ou `None` si le
        dessin echoue -- le texte fait alors seul foi, jamais l'inverse).
        `chantier_id` et `empreinte` sont a recopier tels quels dans
        **map_chantier_executer**, seul geste qui ouvre une fenetre et ecrive
        reellement chez l'utilisateur -- montrant ce meme texte et ce meme
        graphe. Une empreinte perimee entre les deux appels (le chantier a
        change entre-temps) fait refuser l'ecriture plutot que l'autoriser a
        moitie.
        """
        return await asyncio.to_thread(
            _construire_chantier, runtime, working_crs, sources, sortie, steps
        )

    @mcp.tool()
    @guarded(runtime, "map_chantier_executer")
    async def map_chantier_executer(
        chantier_id: Annotated[
            str, Field(description="Identifiant rendu par map_chantier_construire.")
        ],
        empreinte: Annotated[
            str,
            Field(
                description=(
                    "Empreinte rendue par map_chantier_construire, recopiee telle "
                    "quelle : elle est reverifiee contre le chantier reellement "
                    "construit avant toute ecriture."
                )
            ),
        ],
    ) -> dict[str, Any]:
        """Ecrit REELLEMENT le fichier de sortie chez l'utilisateur. SEUL geste
        du chantier qui l'ecrive : ouvre EXACTEMENT une fenetre de validation,
        montrant le meme texte et le meme graphe que ceux deja rendus par
        map_chantier_construire.

        `empreinte` doit etre recopiee telle quelle depuis cette reponse : toute
        divergence avec le chantier reellement construit -- une etape modifiee
        entre l'affichage et cet appel -- fait refuser l'ecriture, jamais
        l'autoriser a moitie.

        Un `chantier_id` inconnu -- deja execute, jamais construit, ou serveur
        redemarre entre-temps -- est refuse en le disant : rappelle
        map_chantier_construire pour repartir. **Un refus de l'utilisateur
        retire le chantier du registre** : rien n'est ecrit, et le rejouer
        demande de le reconstruire. Une fenetre expiree (`approval_expired`) ou
        qui n'a pas pu s'afficher (`approval_unavailable`) le laisse en place,
        soumissible de nouveau avec le meme `chantier_id`. Une fois ecrit, il
        est retire aussi : il ne se rejoue pas deux fois sous ce `chantier_id`.

        **La declaration est enregistree en recette** dans le meme geste (la
        fenetre le dit) : `recette.chemin` dans la reponse, rejouable sans
        agent par `aiw recette rejouer` et par `recette_rejouer`. `chemin` est
        rendu relatif au dossier autorise.
        """
        return await recettes.executer(
            runtime,
            FAMILLE_CARTOGRAPHIE,
            chantier_id,
            empreinte,
            origine="map_chantier_executer",
        )
