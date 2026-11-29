"""Outils de remontee de signalements vers le depot de la passerelle.

Quatre outils qui ne font que lire ou decrire, et **deux qui publient**.
`issue_report` et `issue_comment` sont les seuls de cette famille a faire sortir
un texte de la machine : la validation s'intercale ici -- et nulle part ailleurs
-- entre l'apercu produit par le controleur et son application, et elle n'est
**jamais memorisable**. Chaque texte publie est une decision a part : il n'y a
pas de « ne plus me demander » pour ce qui s'ecrit sur un depot.

Aucun de ces outils n'a de parametre par lequel un jeton pourrait entrer :
`guarded()` recopie les parametres de chaque appel dans le journal d'audit, et
un jeton passe par la y resterait en clair. Aucun n'a non plus de parametre de
destination : l'instance et le projet sont fixes dans la configuration.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from pydantic import Field

from ..approval.types import KIND_ISSUE
from ..runtime import Runtime
from ._common import approve_preview, guarded, with_decision

_NO_APPROVAL = {"approved": True, "scope": "not_required", "backend": "policy"}


def register(mcp: Any, runtime: Runtime) -> None:
    @mcp.tool()
    @guarded(runtime, "issue_status")
    async def issue_status() -> dict[str, Any]:
        """Etat du module de signalement : jeton, depot vise, plafonds, categories.

        A APPELER AVANT tout signalement. C'est le seul outil du module qui
        reponde meme desactive et meme sans jeton -- et c'est justement quand le
        jeton manque qu'il sert : il dit alors exactement ce que l'utilisateur
        doit faire, ce que tu ne peux ni deviner ni faire a sa place.

        Il rend aussi `ce_qui_ne_part_jamais` : la liste de ce que la passerelle
        retire d'un signalement avant publication. Cite-la a l'utilisateur quand
        il hesite -- c'est souvent la reponse a son hesitation.

        Du jeton lui-meme, cet outil ne rend que sa presence, son origine et sa
        longueur -- jamais sa valeur.
        """
        return await asyncio.to_thread(runtime.issues().status)

    @mcp.tool()
    @guarded(runtime, "issue_set_token")
    async def issue_set_token() -> dict[str, Any]:
        """Ouvre une fenetre de saisie pour enregistrer le jeton GitLab. **Sans parametre.**

        A appeler quand `issue_status` annonce qu'aucun jeton n'est configure.
        Une fenetre s'ouvre sur la machine de l'utilisateur, il y colle son
        jeton d'acces personnel, et il est enregistre hors du dossier de
        travail.

        **Tu declenches l'ouverture, tu ne recois rien.** Cet outil n'a aucun
        parametre par lequel un jeton pourrait entrer -- ce n'est pas une
        consigne, la signature ne le permet pas -- et sa reponse ne contient ni
        la valeur, ni un fragment. Ne demande jamais son jeton a l'utilisateur
        dans la conversation : il y resterait, et le journal d'audit avec.

        Si la fenetre ne peut pas s'ouvrir -- poste sans affichage, session
        distante --, le refus le dit et renvoie vers `aiw set-gitlab-token`, qui
        fait la meme chose dans un terminal.
        """
        return await asyncio.to_thread(runtime.issues().set_credential)

    @mcp.tool()
    @guarded(runtime, "issue_catalog")
    async def issue_catalog(
        categorie: Annotated[
            str,
            Field(
                description=(
                    "Categorie a detailler. Vide = les six, avec leurs champs et la "
                    "question posee par chacun."
                )
            ),
        ] = "",
    ) -> dict[str, Any]:
        """Structure fermee des signalements : six categories, leurs champs. Lecture seule.

        **A lire avant d'ecrire quoi que ce soit.** Chaque categorie dit quand
        elle s'applique **et quand elle ne s'applique pas** -- la seconde moitie
        evite l'erreur la plus courante : ranger sous « l'outil a echoue » ce
        qui etait un refus deliberement prevu.

        Les six, en une ligne chacune :

        * `depassement_politique` -- tu as obtenu un effet interdit **sans avoir
          ete bloque**. Un refus n'est pas un defaut : il ne se remonte pas.
        * `resultat_insatisfaisant` -- la personne s'est dite insatisfaite, et
          la cause designe un outil et non ton raisonnement.
        * `autorisation_ou_configuration` -- une autorisation prolongee ne tient
          pas, ou un reglage se comporte autrement que ce qu'il annonce.
        * `outil_manquant` -- un besoin reel qu'aucun outil, ni aucun
          enchainement d'outils, ne couvre.
        * `latitude_excessive` -- **un outil t'a laisse fournir** une valeur
          dont tu n'avais aucune source, et rien ne t'a demande d'ou elle
          venait. La sortie a l'air d'un releve.
        * `pipeline_contourne` -- **tu as refait a la main** un enchainement que
          la passerelle prevoyait, et le detour a fonctionne.

        Les deux dernieres parlent de toi, et personne d'autre ne peut les
        remonter : l'utilisateur ne voit que le resultat, et le resultat a l'air
        normal.
        """
        return await asyncio.to_thread(runtime.issues().catalogue, categorie)

    @mcp.tool()
    @guarded(runtime, "issue_search")
    async def issue_search(
        termes: Annotated[
            str,
            Field(
                description=(
                    "Deux ou trois mots, pas une phrase : la recherche exige que **tous** "
                    "les mots soient presents. Vide = les dernieres issues mises a jour."
                )
            ),
        ] = "",
        categorie: Annotated[
            str,
            Field(
                description=(
                    "Restreint a l'etiquette de cette categorie. Vide = toutes, y "
                    "compris les issues ecrites par des humains."
                )
            ),
        ] = "",
        etat: Annotated[
            str,
            Field(description="'opened' (defaut), 'closed' ou 'all'."),
        ] = "opened",
        limite: Annotated[
            int,
            Field(description="Nombre maximal d'issues rendues. 0 = valeur de la configuration.", ge=0),
        ] = 0,
    ) -> dict[str, Any]:
        """Cherche ce qui a deja ete signale. **Aucune validation : lecture seule.**

        **A appeler avant tout signalement**, systematiquement. Un depot qui
        recoit trois fois le meme defaut sous trois titres differents ne se lit
        plus, et un agent est particulierement bien place pour produire ce
        genre de doublon : il ne se souvient pas de la session precedente.

        Cherche large et court. « lenteur » trouve plus que « lenteur anormale
        de l'insertion d'un tableau » : la recherche du service exige que tous
        les mots soient presents, donc un titre entier ne trouve d'ordinaire que
        lui-meme.

        Aucune issue trouvee n'est **pas** la preuve qu'il n'y en a pas.
        Reessaie avec d'autres mots avant de conclure -- et si une issue proche
        existe, `issue_comment` y ajoute ton cas, ce qui vaut mieux qu'un
        doublon.
        """
        controleur = runtime.issues()
        if runtime.config.issues.require_approval_for_search:
            preview = await asyncio.to_thread(
                _apercu_recherche, controleur, termes, categorie, etat
            )
            await approve_preview(runtime, KIND_ISSUE, preview, session_key=None)
        return await asyncio.to_thread(
            controleur.search, termes, categorie, etat, limite
        )

    @mcp.tool()
    @guarded(runtime, "issue_report")
    async def issue_report(
        categorie: Annotated[
            str,
            Field(
                description=(
                    "Code de la categorie, parmi les six de `issue_catalog`. "
                    "L'enumeration est fermee."
                )
            ),
        ],
        titre: Annotated[
            str,
            Field(
                description=(
                    "Titre de l'issue : l'outil et ce qui cloche. Il doit porter au moins "
                    "trois mots distinctifs -- c'est par eux que les doublons se "
                    "reconnaissent."
                )
            ),
        ],
        champs: Annotated[
            dict[str, Any],
            Field(
                description=(
                    "Les champs de la categorie, par leur nom. `issue_catalog` donne la "
                    "question posee par chacun et lesquels sont obligatoires. Un champ "
                    "inconnu est refuse en listant les champs reels."
                )
            ),
        ],
        joindre_journal: Annotated[
            bool,
            Field(
                description=(
                    "Joint la forme des derniers appels -- outil, etat, duree, code "
                    "d'erreur. **Leurs parametres ne sont jamais joints.** Utile quand "
                    "c'est l'enchainement qui cloche."
                )
            ),
        ] = False,
        joindre_configuration: Annotated[
            bool,
            Field(
                description=(
                    "Joint le resume des reglages, chemins retires. A reserver a "
                    "`autorisation_ou_configuration`, ou il est presque toujours la "
                    "reponse."
                )
            ),
        ] = False,
        force: Annotated[
            bool,
            Field(
                description=(
                    "Publier malgre une issue jugee proche. A ne passer qu'apres avoir "
                    "relu l'issue existante ET l'avoir dit a l'utilisateur."
                )
            ),
        ] = False,
    ) -> dict[str, Any]:
        """Publie un signalement sur le depot de la passerelle. **Demande une validation.**

        Avec `issue_comment`, l'un des deux seuls outils de cette famille qui
        fasse sortir un texte de la machine. **Annonce-le avant d'appeler**, et
        dis ce que tu vas ecrire : la fenetre montre le corps entier, la
        destination, les etiquettes et la visibilite, mais elle surgit sans
        contexte. Elle n'est **jamais memorisable**.

        **Cherche d'abord.** `issue_search` avec deux ou trois mots. La
        passerelle refait de son cote un rapprochement sur le titre et refuse
        la publication quand une issue proche existe, en te donnant son numero :
        ajoute-lui ton cas avec `issue_comment` plutot que de forcer.

        **Ce qui ne part jamais**, quoi que tu ecrives : aucun chemin de la
        machine, aucun contenu de fichier, aucun parametre d'appel, aucune piece
        jointe. Les champs sont bornes en longueur pour que la fenetre reste
        relisible -- une fenetre qu'on ne relit pas est une fenetre qu'on
        approuve.

        **Ne remonte pas un refus.** Un garde-fou qui t'a bloque a fait son
        travail. Ce qui se signale, c'est celui qui n'a rien dit.

        La reponse porte l'URL de l'issue creee : donne-la a l'utilisateur,
        c'est la seule trace qu'il en gardera.
        """
        controleur = runtime.issues()
        preview = await asyncio.to_thread(
            controleur.preview_report,
            categorie,
            titre,
            champs,
            joindre_journal,
            joindre_configuration,
            force,
        )
        if runtime.config.issues.require_approval_for_publish:
            decision = await approve_preview(
                runtime,
                KIND_ISSUE,
                preview,
                # Un texte qui s'ecrit sur un depot ne se delegue pas : il n'y a
                # pas de « ne plus me demander » pour une publication.
                session_key=None,
            )
        else:
            decision = dict(_NO_APPROVAL)
        return with_decision(await asyncio.to_thread(controleur.apply_report, preview), decision)

    @mcp.tool()
    @guarded(runtime, "issue_comment")
    async def issue_comment(
        iid: Annotated[
            int,
            Field(description="Numero de l'issue dans le projet, tel que rendu par issue_search."),
        ],
        message: Annotated[
            str,
            Field(
                description=(
                    "Ce que ton cas ajoute a ce qui est deja decrit. Un « je confirme » "
                    "est refuse : il notifie tous les abonnes et n'apprend rien."
                )
            ),
        ],
    ) -> dict[str, Any]:
        """Ajoute un temoignage a une issue existante. **Demande une validation.**

        **Le bon geste quand un signalement existe deja.** Un second cas sur une
        issue ouverte vaut mieux qu'un doublon : il confirme la frequence, et il
        garde la discussion en un seul endroit.

        Dis ce qui **differe** de ce qui est deja ecrit -- une autre version, un
        autre systeme, un autre enchainement, un contournement qui marche. Un
        commentaire qui repete l'issue lui fait perdre de la valeur.

        La fenetre montre le titre de l'issue visee, pas seulement son numero :
        l'utilisateur doit voir a quoi il repond.
        """
        controleur = runtime.issues()
        preview = await asyncio.to_thread(controleur.preview_comment, iid, message)
        if runtime.config.issues.require_approval_for_publish:
            decision = await approve_preview(runtime, KIND_ISSUE, preview, session_key=None)
        else:
            decision = dict(_NO_APPROVAL)
        return with_decision(await asyncio.to_thread(controleur.apply_comment, preview), decision)


def _apercu_recherche(controleur: Any, termes: str, categorie: str, etat: str) -> Any:
    """Apercu d'une recherche, quand la configuration la soumet a validation.

    Rare -- la recherche est libre par defaut -- mais le chemin doit exister :
    une famille dont un reglage demanderait une validation qu'aucun code
    n'ouvre serait un reglage sans effet, c'est-a-dire un mensonge.
    """
    from ..controllers.excel import Preview
    from ..issues import gitlab

    return Preview(
        action=f"Chercher dans les issues de {controleur.config.project}",
        details=[
            (
                "Destination",
                gitlab.url_projet(controleur.config.gitlab_base, controleur.config.project),
            ),
            ("Recherche", termes or "(les dernieres issues mises a jour)"),
            ("Categorie", categorie or "toutes"),
            ("Etat", etat),
            ("Effet", "lecture seule : rien n'est ecrit sur le depot"),
        ],
        body=(
            "Ce qui part : les mots de recherche ci-dessus, vers le projet indique.\n"
            "Ce qui revient : des titres d'issues, leur numero et leur adresse."
        ),
        payload={},
    )
