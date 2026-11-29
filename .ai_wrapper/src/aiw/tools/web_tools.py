"""Outils de recuperation directe d'une URL.

Deux outils seulement : les regles, et la requete. La validation s'intercale
ici -- et nulle part ailleurs -- entre l'apercu produit par le controleur et son
application, comme pour toutes les autres familles.

La particularite de celle-ci est la **portee de l'autorisation** : la clef de
memorisation est l'hote. Cocher « ne plus me demander » ouvre donc tout un site
pour la duree choisie, ce que la fenetre annonce explicitement.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from pydantic import Field

from ..approval.types import KIND_WEB
from ..runtime import Runtime
from ._common import approve_preview, guarded, with_decision

_NO_APPROVAL = {"approved": True, "scope": "not_required", "backend": "policy"}


def register(mcp: Any, runtime: Runtime) -> None:
    @mcp.tool()
    @guarded(runtime, "web_policy")
    async def web_policy() -> dict[str, Any]:
        """Regles de la recuperation directe : schemas, hotes, plafonds, portee.

        A APPELER AVANT de tatonner apres un refus. Cet outil repond meme quand
        la famille est desactivee : c'est son role de dire ce qui est joignable.

        Il donne aussi ce que la fenetre de validation permet a l'utilisateur --
        notamment qu'il peut autoriser un **hote entier** pour 1 a 20 minutes.
        Quand c'est le cas, tes appels suivants vers cet hote ne rouvrent aucune
        fenetre : continue d'annoncer ce que tu vas lire, l'utilisateur ne le
        verra plus autrement.
        """
        return await asyncio.to_thread(runtime.web().policy)

    @mcp.tool()
    @guarded(runtime, "web_fetch")
    async def web_fetch(
        url: Annotated[
            str,
            Field(
                description=(
                    "URL complete a recuperer, https:// compris. GET uniquement : "
                    "ni corps de requete, ni en-tete, ni authentification."
                )
            ),
        ],
        label: Annotated[
            str,
            Field(
                description=(
                    "Ce que tu cherches sur cette page, en une phrase. C'est ce que "
                    "l'utilisateur lit pour decider : un label vide l'oblige a "
                    "approuver a l'aveugle."
                )
            ),
        ] = "",
    ) -> dict[str, Any]:
        """Recupere le contenu d'une URL. **Demande une validation.**

        Complement du navigateur, pas son remplacant : pas de rendu, pas de
        JavaScript, pas de session. C'est l'outil d'une page de documentation,
        d'un fichier brut ou d'une reponse d'API publique -- pour un site qui
        exige de cliquer ou de se connecter, c'est `browser_navigate`.

        **Une seule requete, jamais rejouee.** Une erreur du service est rendue
        telle quelle avec son code : ne la contourne pas par une nouvelle
        tentative. Une redirection vers un autre hote est refusee en nommant la
        cible -- relance alors sur l'URL finale, elle sera presentee pour cet
        hote-la.

        **Renseigne `label`** : la fenetre affiche l'hote, l'URL entiere, les
        plafonds, et le fait que l'utilisateur peut autoriser tout l'hote pour
        1 a 20 minutes. Ton `label` est la seule chose qui lui dise *pourquoi*.

        Le texte revient tronque a `web.max_text_chars` ; au-dela, le contenu
        complet est ecrit dans `.aiw-downloads/` et la reponse donne le chemin --
        `workspace_read_text` est pagine, il lira la suite sans nouvelle requete.
        Un contenu non textuel n'est jamais rendu ici : il est enregistre, et
        c'est son chemin qui revient.
        """
        controller = runtime.web()
        preview = await asyncio.to_thread(controller.preview_fetch, url, label)
        if runtime.config.web.require_approval:
            decision = await approve_preview(
                runtime,
                KIND_WEB,
                preview,
                # L'hote, et non l'URL : c'est la portee que l'utilisateur choisit
                # quand il coche « ne plus me demander ». L'apercu le dit en
                # toutes lettres, et le refus des redirections hors hote est ce
                # qui l'empeche de deborder.
                session_key=preview.payload["host"],
            )
        else:
            decision = dict(_NO_APPROVAL)
        return with_decision(await asyncio.to_thread(controller.apply_fetch, preview), decision)
