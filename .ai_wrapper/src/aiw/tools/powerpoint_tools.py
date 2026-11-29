"""Outils PowerPoint.

Meme regle que pour Excel et Word : **toute ecriture est precedee d'une
validation**. Les lectures (describe, read) sont libres. Chaque outil
d'ecriture calcule d'abord un apercu -- un diff du contenu avant/apres -- que
l'utilisateur voit avant de decider, puis n'ecrit que si le fichier n'a pas
change entre-temps.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# `TypeAliasType` seul vient de `typing_extensions` : Python 3.12 pour la
# bibliotheque standard, alors que `requires-python` descend a 3.10.
from typing_extensions import TypeAliasType

from ..approval.types import KIND_POWERPOINT
from ..recettes import service as recettes
from ..recettes.format import FAMILLE_POWERPOINT
from ..runtime import Runtime
from ._common import approve_preview, document_session_key, guarded, with_decision
from .powerpoint_models import (
    OMETTRE_SI_NUL,
    VERS_LE_CONTROLEUR,
    NiveauDeLecture,
    OperationDeFigure,
    OperationPowerPoint,
)

_NO_APPROVAL = {"approved": True, "scope": "not_required", "backend": "policy"}


#: `etage` porte la doctrine : ce qui est pose sur le **masque** se maintient et
#: suit les diapositives a venir ; ce qui est pose sur une diapositive fige. Le
#: defaut est donc le masque, et poser un fond sur une diapositive produit un
#: avertissement plutot qu'un silence.
#:
#: Les deux champs passent par un alias nomme plutot que par un heritage de
#: modele : l'heritage **recopie** le champ dans chaque variante du schema, alias
#: et description compris, la ou `TypeAliasType` l'ecrit une fois en `$defs`. La
#: forme de l'appel ne change pas -- voir `powerpoint_models` pour la mesure.
EtageDeCharte = TypeAliasType(
    "EtageDeCharte",
    Annotated[
        Literal["masque", "mise_en_page", "diapositive"],
        Field(description="Ou ecrire. Le masque se maintient, la diapositive fige."),
    ],
)

IndexDePartie = TypeAliasType(
    "IndexDePartie",
    Annotated[int, Field(ge=0, description="Rang de la partie dans cet etage.")],
)


class _Charte(BaseModel):
    """Socle commun aux gestes de charte : ou l'on ecrit.

    `extra="forbid"` pour la meme raison que dans `powerpoint_models` : sans
    lui, pydantic accepte et jette en silence un champ qui n'est pas au schema.
    Passer `pied` a une pose de fond ne ferait alors **rien**, sans un mot, et
    l'agent conclurait que l'emplacement a ete regle.
    """

    model_config = ConfigDict(extra="forbid")

    etage: EtageDeCharte = "masque"
    index: IndexDePartie = 0


class PoserFond(_Charte):
    """Pose ou retire un fond de couleur **referencee au theme**."""

    operation: Literal["fond"] = "fond"
    role_de_theme: str | None = Field(
        default=None,
        description=(
            "Role du theme : accent1..accent6, bg1, bg2, dk1, dk2, lt1, lt2."
            " `null` retire le fond propre et rend la partie a l'etage superieur."
            " Une valeur hexadecimale n'est pas acceptee : elle figerait la"
            " couleur et ne suivrait plus la charte."
        ),
    )


class PoserLogo(_Charte):
    """Pose une image sur une partie -- le masque, de preference."""

    operation: Literal["logo"] = "logo"
    image_path: str = Field(description="Image du dossier autorise.")
    texte_de_remplacement: str = Field(
        min_length=1,
        description=(
            "Obligatoire : sans lui, la figure est muette pour un lecteur d'ecran"
            " et pour l'export PDF accessible."
        ),
    )
    largeur_pouces: float = Field(default=1.0, gt=0, description="Largeur posee.")
    hauteur_pouces: float | None = Field(
        default=None,
        gt=0,
        description="Deduite du rapport de l'image si elle est lisible.",
    )
    gauche_pouces: float = Field(default=0.3, ge=0, description="Bord gauche.")
    haut_pouces: float = Field(default=0.3, ge=0, description="Bord superieur.")
    nom: str = Field(default="Logo", description="Nom de la forme.")
    deformation_acceptee: bool = Field(
        default=False,
        description=(
            "Autorise un rapport different de celui de l'image. La mention est"
            " alors inscrite dans la fenetre de validation."
        ),
    )


class ReglerEmplacements(_Charte):
    """Regle la visibilite des emplacements de pied, date, en-tete et numero."""

    operation: Literal["emplacements"] = "emplacements"
    date: bool | None = Field(default=None, description="Visibilite de la date.")
    en_tete: bool | None = Field(default=None, description="Visibilite de l'en-tete.")
    pied: bool | None = Field(default=None, description="Visibilite du pied.")
    numero: bool | None = Field(
        default=None, description="Visibilite du numero de diapositive."
    )


class PoserStyleGlobal(_Charte):
    """Pose l'echelle typographique d'un style du catalogue sur le masque."""

    operation: Literal["style_global"] = "style_global"
    cle: Literal["institutionnel", "assertion_evidence", "dix_vingt_trente", "atelier"] = (
        Field(
            description=(
                "Style du catalogue ferme. Ses corps, a l'echelle de ce deck, et ses"
                " regles se lisent par `pptx_inspect(niveau='styles_globaux')`."
            )
        )
    )


#: Union **discriminee** : le schema porte le catalogue ferme des operations et
#: refuse une operation inconnue, une valeur hors enumeration et un parametre
#: obligatoire absent -- avant que le corps de l'outil ne s'execute. C'est ce qui
#: permet la compacite sans payer la perte des refus.
OperationDeCharte = Annotated[
    PoserFond | PoserLogo | ReglerEmplacements | PoserStyleGlobal,
    Field(discriminator="operation"),
]


def _charge_de_controleur(operation: Any) -> dict[str, Any]:
    """Traduit une operation exposee en la charge qu'attend le controleur.

    **Une seule fonction pour `pptx_op` et pour `pptx_plan_add`**, et ce n'est
    pas de l'economie de lignes : deux traductions pour une meme grammaire
    finiraient par diverger, et c'est la seconde qui accepterait ce que la
    premiere refuse. Un plan doit produire exactement ce qu'un appel direct
    produirait, sans quoi « relire le plan » ne renseignerait pas sur ce qui
    sera fait.

    Une largeur ou une hauteur omise **reste omise** : le controleur applique
    sinon sa propre regle -- taille native d'une image, 0,4 pouce par ligne d'un
    tableau -- et lui passer `None` la remplacerait par du vide sans que
    l'apercu le montre.
    """
    charge: dict[str, Any] = operation.model_dump()
    nom = VERS_LE_CONTROLEUR[charge.pop("operation")]
    params = {
        cle: valeur
        for cle, valeur in charge.items()
        if not (valeur is None and cle in OMETTRE_SI_NUL)
    }
    if nom == "add_chart":
        params["legende"] = params.get("legende") or None
    return {"operation": nom, **params}


def register(mcp: Any, runtime: Runtime) -> None:
    async def approve(preview: Any) -> dict[str, Any]:
        if not runtime.config.powerpoint.require_approval_for_writes:
            return dict(_NO_APPROVAL)
        return await approve_preview(
            runtime, KIND_POWERPOINT, preview, session_key=document_session_key(preview)
        )

    async def edit(path: str, operation: str, params: dict[str, Any]) -> dict[str, Any]:
        controller = runtime.powerpoint()
        preview = await asyncio.to_thread(controller.preview_edit, path, operation, params)
        decision = await approve(preview)
        return with_decision(await asyncio.to_thread(controller.apply_edit, preview), decision)

    async def package_edit(
        path: str, operation: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Operations qui touchent aux parties OOXML : graphiques, figures reprises."""
        controller = runtime.powerpoint()
        preview = await asyncio.to_thread(
            controller.preview_package_edit, path, operation, params
        )
        decision = await approve(preview)
        return with_decision(
            await asyncio.to_thread(controller.apply_package_edit, preview), decision
        )

    # ---------------------------------------------------------------------- lectures

    @mcp.tool()
    @guarded(runtime, "pptx_inspect")
    async def pptx_inspect(
        path: Annotated[str, Field(description="Chemin .pptx relatif au dossier autorise.")],
        niveau: Annotated[
            NiveauDeLecture,
            Field(description="Ce qu'on veut lire de la presentation."),
        ],
    ) -> dict[str, Any]:
        """Lit une presentation a sept niveaux de detail. Lecture seule.

        - `structure` : diapositives, titres, mises en page atteignables ;
        - `mises_en_page` : **a lire avant d'ajouter ou de remplir** une
          diapositive. `corps_disponibles` donne les `idx` qui acceptent du
          texte -- une mise en page « Deux contenus » en a deux, et le second
          est inatteignable sans cela ; `index_global` dit lesquelles
          `ajouter_diapositive` peut atteindre, car il ne voit que le premier
          masque. Chaque emplacement porte son **budget** (lignes et signes
          tenables, regime de mesure), chaque masque son **contraste** et son
          echelle typographique ;
        - `styles_globaux` : le catalogue des echelles typographiques, calcule
          pour la hauteur de ce deck, et celle que chaque masque porte ;
        - `contenu` : formes, textes et index de forme, pagine par `start` et
          `limit`. Ces index changent des qu'une forme bouge ;
        - `figures` : images, graphiques, SmartArt, objets embarques, **masques
          compris** -- une figure portee par un masque apparait sur toutes les
          diapositives qui en dependent.

        Details et pieges : `aiw://docs/powerpoint`.
        """
        controller = runtime.powerpoint()
        charge = niveau.model_dump()
        quel = charge.pop("niveau")
        if quel == "structure":
            return await asyncio.to_thread(controller.describe, path)
        if quel == "mises_en_page":
            return await asyncio.to_thread(controller.layouts, path)
        if quel == "figures":
            return await asyncio.to_thread(controller.figures, path)
        if quel == "trames":
            return await asyncio.to_thread(controller.trames, path)
        if quel == "chapitres":
            return await asyncio.to_thread(controller.chapitres, path)
        if quel == "styles_globaux":
            return await asyncio.to_thread(controller.styles_globaux, path)
        return await asyncio.to_thread(
            controller.read, path, charge["start"], charge["limit"]
        )

    # -------------------------------------------------------------------------- plan

    @mcp.tool()
    @guarded(runtime, "pptx_plan_add")
    async def pptx_plan_add(
        path: Annotated[str, Field(description="Chemin de la presentation.")],
        etapes: Annotated[
            list[OperationPowerPoint],
            Field(
                description="Les operations a enchainer, dans l'ordre.",
                min_length=1,
            ),
        ],
    ) -> dict[str, Any]:
        """Empile des ecritures **sans rien executer**. Aucune validation.

        A employer des que la suite d'operations est arretee : quinze appels a
        `pptx_op` ouvrent quinze fenetres, et quinze fenetres d'affilee se
        valident sans etre lues. Un plan n'en ouvre **qu'une**.

        Le plan est **simule** a l'empilement : une etape qui viserait une
        diapositive inexistante est refusee ici, pas a mi-parcours.

        Details et pieges : `aiw://docs/powerpoint`.
        """
        construction = await asyncio.to_thread(
            recettes.construire,
            runtime,
            FAMILLE_POWERPOINT,
            recettes.declaration_powerpoint(path, etapes),
        )
        return construction.reponse

    @mcp.tool()
    @guarded(runtime, "pptx_plan_show")
    async def pptx_plan_show(
        plan_id: Annotated[str, Field(description="Identifiant rendu par `pptx_plan_add`.")],
    ) -> dict[str, Any]:
        """Rend **ce que le plan change**, etape par etape. Lecture seule.

        Pas la liste des appels : leur effet. C'est ce texte qui remplace les
        quinze fenetres, donc c'est tout ce que l'utilisateur verra du travail --
        montre-le-lui avant d'appeler `pptx_plan_run`.

        La simulation emprunte le meme chemin que l'execution : ce qui est
        affiche ici est ce qui sera fait.
        """
        return await asyncio.to_thread(runtime.powerpoint().plan_show, plan_id)

    @mcp.tool()
    @guarded(runtime, "pptx_plan_run")
    async def pptx_plan_run(
        plan_id: Annotated[str, Field(description="Identifiant rendu par `pptx_plan_add`.")],
    ) -> dict[str, Any]:
        """Joue le plan entier. **Une seule validation pour toutes les etapes.**

        **Tout ou rien** : les etapes sont appliquees en memoire, et le fichier
        n'est enregistre que si elles aboutissent toutes. Une etape en echec
        laisse le document **intact** -- appliquer la moitie de ce qui a ete
        approuve serait pire que de ne rien appliquer.

        Un plan joue ne se rejoue pas : il faut en construire un autre. **Un
        plan refuse par l'utilisateur non plus** : il est retire, et le
        reprendre demande un nouveau `pptx_plan_add`. Une fenetre expiree
        (`approval_expired`) ou qui n'a pas pu s'afficher le laisse en place.

        **Le plan est enregistre en recette** dans le meme geste (la fenetre
        le dit) : `recette.chemin` dans la reponse, rejouable sans agent par
        `aiw recette rejouer` et par `recette_rejouer`.
        """
        return await recettes.executer(
            runtime, FAMILLE_POWERPOINT, plan_id, "", origine="pptx_plan_run"
        )

    @mcp.tool()
    @guarded(runtime, "pptx_templates")
    async def pptx_templates() -> dict[str, Any]:
        """Modeles de presentation disponibles dans le dossier autorise. Lecture seule.

        Un modele porte les masques, les mises en page, le theme et la taille de
        diapositive d'une presentation source -- jamais ses diapositives.
        """
        return await asyncio.to_thread(runtime.powerpoint().list_templates)

    # --------------------------------------------------------------------- ecritures

    @mcp.tool()
    @guarded(runtime, "pptx_create")
    async def pptx_create(
        path: Annotated[str, Field(description="Chemin .pptx a creer, relatif au dossier autorise.")],
        title: Annotated[
            str, Field(description="Titre de la diapositive d'ouverture. Vide = presentation vide.")
        ] = "",
    ) -> dict[str, Any]:
        """Cree une presentation. **Demande une validation.**

        Si le fichier existe deja, il sera ECRASE : le dialogue le signale
        explicitement et une sauvegarde est faite au prealable.
        """
        controller = runtime.powerpoint()
        preview = await asyncio.to_thread(controller.preview_create, path, title)
        decision = await approve(preview)
        return with_decision(await asyncio.to_thread(controller.apply_create, preview), decision)

    @mcp.tool()
    @guarded(runtime, "pptx_figure_op")
    async def pptx_figure_op(
        path: Annotated[str, Field(description="Chemin de la presentation.")],
        operation: Annotated[
            OperationDeFigure,
            Field(description="Le geste de figure et ses parametres."),
        ],
    ) -> dict[str, Any]:
        """Pose un graphique natif, ou reprend une figure. **Validation requise.**

        Deux gestes seulement, et ils sont **hors du plan** parce qu'ils
        travaillent au niveau du paquet OOXML : ils ouvrent le `.pptx` comme une
        archive pour y deposer des parties liees -- un classeur embarque pour un
        graphique, les parties d'une figure reprise. Le plan, lui, enchaine des
        operations sur une presentation chargee en memoire ; melanger les deux
        obligerait a les reordonner, et le plan garantit l'ordre.

        `ajouter_graphique` insere un **vrai graphique** : ses donnees partent
        avec lui et il reste modifiable dans PowerPoint. `copier_figure` reprend
        une figure d'un autre document **a l'identique**, `.docx` compris --
        seul chemin pour un SmartArt, un modele 3D ou un SVG.

        Pour tout le reste, passe par `pptx_plan_add` / `pptx_plan_run`.
        """
        charge = _charge_de_controleur(operation)
        nom = charge.pop("operation")
        return await package_edit(path, nom, charge)

    @mcp.tool()
    @guarded(runtime, "pptx_charte")
    async def pptx_charte(
        path: Annotated[str, Field(description="Chemin de la presentation.")],
        params: Annotated[
            OperationDeCharte,
            Field(description="L'operation de charte et ses parametres."),
        ],
    ) -> dict[str, Any]:
        """Pose la charte : fond, logo, emplacements, style global. **Demande une validation.**

        **Sur le masque, pas sur trente diapositives** : ce qui est pose en haut
        se maintient et suit les diapositives a venir, ce qui est pose en bas
        fige. `etage` vaut donc `masque` par defaut.

        Le fond se pose par un **role de theme** (`accent1`, `bg1`...) et jamais
        par une valeur hexadecimale, qui ne suivrait plus la charte. **Un fond
        sur lequel les titres ou le corps tombent sous 4,5:1 de contraste est
        refuse**, en nommant les roles qui passeraient. Un logo hors de son
        rapport est refuse en nommant les deux rapports. La visibilite des
        emplacements se regle sur la mise en page ou le masque, jamais sur une
        diapositive.

        `style_global` pose l'**echelle typographique** d'un style du catalogue
        -- titre et quatre niveaux de puce -- sur le masque, en proportion de
        la hauteur de diapositive. L'apercu nomme ce qui ne suivra pas.

        Details et pieges : `aiw://docs/powerpoint`.
        """
        charge: dict[str, Any] = params.model_dump()
        operation = charge.pop("operation")
        if operation == "fond":
            return await package_edit(path, "set_background", charge)
        if operation == "logo":
            return await package_edit(path, "set_logo", charge)
        if operation == "style_global":
            return await package_edit(path, "set_text_scale", charge)
        visibilite = {
            nom: charge.pop(nom)
            for nom in ("date", "en_tete", "pied", "numero")
            if charge.get(nom) is not None
        }
        charge["visibilite"] = visibilite
        return await package_edit(path, "set_hf", charge)

    @mcp.tool()
    @guarded(runtime, "pptx_figure_extract")
    async def pptx_figure_extract(
        path: Annotated[str, Field(description="Chemin de la presentation.")],
        figures: Annotated[
            list[int],
            Field(
                description="Index des figures a extraire (cf. pptx_inspect, niveau figures).",
                min_length=1,
            ),
        ],
        dossier: Annotated[
            str, Field(description="Dossier de destination, relatif au dossier autorise.")
        ] = ".",
    ) -> dict[str, Any]:
        """Extrait des figures vers des fichiers. **Demande une validation.**

        Plusieurs figures en un seul appel : une fenetre au lieu de huit.
        L'extraction fonctionne sur tout ce que l'inventaire trouve, y compris ce
        que la passerelle ne sait pas reinserer.
        """
        controller = runtime.powerpoint()
        preview = await asyncio.to_thread(
            controller.preview_figure_extract, path, list(figures), dossier
        )
        decision = await approve(preview)
        return with_decision(
            await asyncio.to_thread(controller.apply_figure_extract, preview), decision
        )

    @mcp.tool()
    @guarded(runtime, "pptx_template_capture")
    async def pptx_template_capture(
        source: Annotated[
            str, Field(description="Presentation .pptx dont on reprend la charte.")
        ],
        nom: Annotated[str, Field(description="Nom donne au modele.")],
    ) -> dict[str, Any]:
        """Capture les masques et le theme d'une presentation. **Demande une validation.**

        Ce que le modele reprend -- masques, mises en page, theme, taille de
        diapositive, images de masque -- vient d'une presentation reelle que
        l'utilisateur designe. Les diapositives, elles, ne sont pas reprises : le
        modele est vide, comme un `.potx`.
        """
        controller = runtime.powerpoint()
        preview = await asyncio.to_thread(controller.preview_template_capture, source, nom)
        decision = await approve(preview)
        return with_decision(
            await asyncio.to_thread(controller.apply_template_capture, preview), decision
        )

    @mcp.tool()
    @guarded(runtime, "pptx_create_from_template")
    async def pptx_create_from_template(
        path: Annotated[str, Field(description="Chemin .pptx a creer.")],
        modele: Annotated[str, Field(description="Nom du modele (cf. pptx_templates).")],
        titre: Annotated[
            str, Field(description="Titre de la diapositive d'ouverture. Vide = aucune.")
        ] = "",
    ) -> dict[str, Any]:
        """Cree une presentation deja a la charte. **Demande une validation.**

        A preferer a `pptx_create` des qu'un modele existe : les mises en page,
        le theme et la taille de diapositive sont ceux du modele.

        Il n'existe volontairement pas d'equivalent de « appliquer le modele » a
        une presentation deja remplie : rattacher des diapositives existantes a
        d'autres mises en page deplace et redimensionne leurs espaces reserves
        sans qu'aucune valeur du fichier ne change -- une perte invisible, donc
        invalidable.
        """
        controller = runtime.powerpoint()
        preview = await asyncio.to_thread(
            controller.preview_create_from_template, path, modele, titre
        )
        decision = await approve(preview)
        return with_decision(
            await asyncio.to_thread(controller.apply_create_from_template, preview), decision
        )
