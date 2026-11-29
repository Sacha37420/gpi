"""Outils de transcription de documents PDF.

Deux gestes valides, et c'est un de plus que l'analyse ou la cartographie :

* `pdf_transcribe` fait **sortir un document de la machine** ;
* `pdf_transcription_write` depose la transcription chez l'utilisateur.

Le reste lit un cache qui n'appartient a personne. La validation s'intercale ici
-- et nulle part ailleurs -- entre l'apercu produit par le controleur et son
application.

Aucun de ces outils n'a de parametre par lequel une clef d'API pourrait entrer :
`guarded()` recopie les parametres de chaque appel dans le journal d'audit, et
une clef passee par la y resterait en clair. Elle vient de l'environnement ou du
fichier de secrets, tous deux hors de portee du modele.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from pydantic import Field

from ..approval.types import KIND_PDF
from ..runtime import Runtime
from ._common import approve_preview, document_session_key, guarded, with_decision

_NO_APPROVAL = {"approved": True, "scope": "not_required", "backend": "policy"}


def register(mcp: Any, runtime: Runtime) -> None:
    @mcp.tool()
    @guarded(runtime, "pdf_status")
    async def pdf_status() -> dict[str, Any]:
        """Etat du module PDF : clef, service, plafonds, transcriptions en cache.

        A APPELER AVANT toute transcription. C'est le seul outil du module qui
        reponde meme desactive et meme sans clef d'API -- et c'est justement
        quand la clef manque qu'il sert : il dit alors exactement ce que
        l'utilisateur doit faire, ce que tu ne peux ni deviner ni faire a sa
        place.

        Il annonce aussi les transcriptions deja en cache. Une transcription est
        **facturee a la page** : avant d'en demander une, regarde si le document
        n'y est pas deja.

        Quand la clef manque, la reponse porte `credential.setup_steps` : une
        aide en quatre lignes, a montrer telle quelle a l'utilisateur.

        De la clef elle-meme, cet outil ne rend que sa presence, son origine et
        sa longueur -- jamais sa valeur.
        """
        return await asyncio.to_thread(runtime.pdf().status)

    @mcp.tool()
    @guarded(runtime, "pdf_set_key")
    async def pdf_set_key() -> dict[str, Any]:
        """Ouvre une fenetre de saisie pour enregistrer la clef d'API. **Sans parametre.**

        A appeler quand `pdf_status` annonce qu'aucune clef n'est configuree.
        Une fenetre s'ouvre sur la machine de l'utilisateur, il y colle sa clef,
        et elle est enregistree hors du dossier de travail.

        **Tu declenches l'ouverture, tu ne recois rien.** Cet outil n'a aucun
        parametre par lequel une clef pourrait entrer -- ce n'est pas une
        consigne, la signature ne le permet pas -- et sa reponse ne contient ni
        la valeur, ni un fragment, ni les derniers caracteres. Ne demande jamais
        sa clef a l'utilisateur dans la conversation : elle y resterait, et le
        journal d'audit avec.

        Une clef deja en place est **remplacee**, jamais relue : il n'existe
        aucun outil qui rende un secret enregistre.

        Si la fenetre ne peut pas s'ouvrir -- poste sans affichage, session
        distante --, le refus le dit et renvoie vers `aiw set-mistral-key`, qui
        fait la meme chose dans un terminal.
        """
        return await asyncio.to_thread(runtime.pdf().set_credential)

    @mcp.tool()
    @guarded(runtime, "pdf_transcribe")
    async def pdf_transcribe(
        path: Annotated[
            str,
            Field(
                description=(
                    "Chemin .pdf relatif au dossier autorise. Le document est lu et "
                    "envoye au service ; il n'est jamais modifie."
                )
            ),
        ],
        pages: Annotated[
            list[int] | None,
            Field(
                description=(
                    "Pages a transcrire, **numerotees a partir de 0**. Vide = tout le "
                    "document. Sert a limiter le cout sur un document long."
                )
            ),
        ] = None,
        force: Annotated[
            bool,
            Field(
                description=(
                    "Retranscrire un document deja en cache. A ne passer que si "
                    "l'utilisateur le demande : la transcription sera refacturee."
                )
            ),
        ] = False,
    ) -> dict[str, Any]:
        """Transcrit un PDF par OCR. **Demande une validation. Le document sort de la machine.**

        C'est le seul outil de la passerelle qui transmette un document de
        l'utilisateur a un tiers. Annonce-le avant d'appeler, et dis pourquoi :
        la fenetre montre le fichier, sa taille, son empreinte, le service vise
        et le fait que la facturation est a la page.

        **La passerelle ne lit pas le PDF localement.** Elle ne sait donc pas
        combien il compte de pages avant l'appel, et ne fait pas la difference
        entre un scan et un document qui porte deja sa couche texte : les deux
        sont transcrits, et factures. Dis-le a l'utilisateur si le document vient
        d'un traitement de texte -- il n'a peut-etre pas besoin de cet outil.

        La transcription atterrit dans un **cache** hors de son dossier, pas chez
        lui : `pdf_read` la relit gratuitement, `pdf_transcription_write` la
        depose. Un document deja transcrit est refuse en te donnant son `run_id`
        plutot que d'etre refacture.

        **Cite toujours la confiance avec le texte.** La reponse porte une
        moyenne et un minimum par page. Une moyenne de 0,97 avec un minimum de
        0,41 decrit un document dont une page est a relire -- et un OCR qui
        decroche produit du texte fluide, credible et faux, que rien dans le
        texte lui-meme ne signale.
        """
        controleur = runtime.pdf()
        preview = await asyncio.to_thread(controleur.preview_transcribe, path, pages, force)
        if runtime.config.pdf.require_approval_for_transcription:
            decision = await approve_preview(
                runtime,
                KIND_PDF,
                preview,
                # Jamais memorisable : chaque document qui sort de la machine est
                # une decision a part, et le cache fait qu'on ne transcrit pas
                # deux fois le meme.
                session_key=None,
                # Et hors de portee de l'autovalidation, pour la meme raison
                # portee un cran plus loin : une case cochee dans une fenetre
                # qu'on regarde vaut mieux qu'un reglage pose le matin. C'est le
                # seul outil qui fasse sortir un document de la machine, et il
                # est facture a la page.
                autovalidable=False,
            )
        else:
            decision = dict(_NO_APPROVAL)
        return with_decision(
            await asyncio.to_thread(controleur.apply_transcribe, preview), decision
        )

    @mcp.tool()
    @guarded(runtime, "pdf_describe")
    async def pdf_describe(
        run_id: Annotated[str, Field(description="Transcription a decrire (cf. pdf_status).")],
    ) -> dict[str, Any]:
        """Structure d'une transcription en cache : pages, poids, fiabilite. Lecture seule.

        A appeler avant `pdf_read` sur un document long : il donne le nombre de
        pages, leur taille en caracteres et leur score de confiance, donc de quoi
        decider quoi lire -- et quelles pages sont a considerer comme incertaines.
        """
        return await asyncio.to_thread(runtime.pdf().describe, run_id)

    @mcp.tool()
    @guarded(runtime, "pdf_read")
    async def pdf_read(
        run_id: Annotated[str, Field(description="Transcription a lire (cf. pdf_status).")],
        page_start: Annotated[
            int,
            Field(description="Index de la premiere page rendue, a partir de 0.", ge=0),
        ] = 0,
        page_limit: Annotated[
            int,
            Field(description="Nombre maximal de pages rendues. 0 = sans limite de pages.", ge=0),
        ] = 0,
        max_chars: Annotated[
            int,
            Field(
                description=(
                    "Budget en caracteres pour cet appel. 0 = valeur de la "
                    "configuration (pdf.default_read_chars)."
                ),
                ge=0,
            ),
        ] = 0,
    ) -> dict[str, Any]:
        """Lit le texte d'une transcription, page par page. **Gratuit : rien ne repart.**

        La lecture se fait dans le cache : aucune requete, aucune facturation,
        quel que soit le nombre d'appels.

        **Pagine par le nombre de caracteres, pas par les pages** : une page de
        tableau et une page de titre ne pesent pas la meme chose. Quand
        `next_page` n'est pas `null`, il reste du document -- rappelle l'outil
        avec cette valeur en `page_start`.

        Chaque page revient avec son score de confiance. Reprends-les quand tu
        cites la page : c'est la seule chose qui distingue une transcription sure
        d'une transcription plausible.
        """
        return await asyncio.to_thread(
            runtime.pdf().read, run_id, page_start, page_limit, max_chars
        )

    @mcp.tool()
    @guarded(runtime, "pdf_transcription_write")
    async def pdf_transcription_write(
        run_id: Annotated[str, Field(description="Transcription a deposer.")],
        path: Annotated[
            str,
            Field(
                description=(
                    "Chemin .md ou .txt de destination, relatif au dossier autorise. "
                    "C'est le seul endroit ou le module ecrit chez l'utilisateur."
                )
            ),
        ],
    ) -> dict[str, Any]:
        """Ecrit la transcription chez l'utilisateur. **Demande une validation.**

        Contrairement a une ecriture qui cloture un calcul, **le cache n'est pas purge** :
        la transcription a coute de l'argent, la relire ne doit pas la repayer.
        Elle disparaitra d'elle-meme apres son delai de retention.

        La fenetre annonce le nombre de pages, le volume, et les scores de
        confiance : c'est sur eux que l'utilisateur juge si ce texte merite
        d'entrer dans ses dossiers. Un fichier existant est sauvegarde avant
        d'etre remplace.
        """
        controleur = runtime.pdf()
        preview = await asyncio.to_thread(controleur.preview_write, run_id, path)
        if runtime.config.pdf.require_approval_for_writes:
            decision = await approve_preview(
                runtime, KIND_PDF, preview, session_key=document_session_key(preview)
            )
        else:
            decision = dict(_NO_APPROVAL)
        return with_decision(await asyncio.to_thread(controleur.apply_write, preview), decision)

    @mcp.tool()
    @guarded(runtime, "pdf_scratch_list")
    async def pdf_scratch_list(
        run_id: Annotated[
            str,
            Field(
                description=(
                    "Transcription a detailler. Vide = liste toutes celles en cache, "
                    "avec leur document d'origine."
                )
            ),
        ] = "",
    ) -> dict[str, Any]:
        """Contenu du cache de transcription : chemins et tailles.

        Les chemins renvoyes sont **hors du dossier autorise** : ils ne se lisent
        ni avec `workspace_read_text`, ni avec les outils Excel ou Word. Pour le
        texte, c'est `pdf_read` ; pour le donner a l'utilisateur, c'est le chemin
        tel quel.
        """
        return await asyncio.to_thread(runtime.pdf().list_scratch, run_id)

    @mcp.tool()
    @guarded(runtime, "pdf_scratch_purge")
    async def pdf_scratch_purge(
        run_id: Annotated[str, Field(description="Transcription a supprimer du cache.")],
    ) -> dict[str, Any]:
        """Supprime une transcription du cache. Aucune validation demandee.

        Rien de ce qui vit dans le temporaire n'appartient a l'utilisateur, donc
        rien a lui soumettre. Mais **la retrouver coutera un nouvel envoi**,
        facture a la page : ne purge pas pour faire de la place sans qu'il l'ait
        demande. Les transcriptions disparaissent de toute facon d'elles-memes
        apres `pdf.scratch_retention_minutes`.
        """
        return await asyncio.to_thread(runtime.pdf().purge_scratch, run_id)
