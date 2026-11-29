"""Outils navigateur.

Regle n1 du cahier des charges : **toute action sur le navigateur est validee
par l'utilisateur**. Les actions qui modifient l'etat (navigation, clic, saisie,
touche, selection) demandent une validation a chaque appel et ne sont jamais
memorisables. Les lectures (snapshot, texte, capture) sont validees elles aussi
tant que `browser.require_approval_for_reads` vaut `true` -- valeur par defaut ;
elles acceptent alors la portee "pour la session", page par page.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any
from urllib.parse import urlparse

from pydantic import Field

from ..approval.overlay import (
    BORNE_BASSE_MINUTES,
    BORNE_HAUTE_MINUTES,
    BrowserControlSession,
    OverlayUnavailable,
)
from ..approval.types import KIND_BROWSER, ApprovalRequest
from ..mcp_compat import ToolError
from ..runtime import Runtime
from ._common import guarded, with_decision

_NO_APPROVAL = {"approved": True, "scope": "not_required", "backend": "policy"}


def register(mcp: Any, runtime: Runtime) -> None:
    def controle_actif() -> bool:
        """Session de controle en cours ? Purge la session eteinte au passage."""
        session = runtime.browser_control
        if session is None:
            return False
        if session.active:
            return True
        runtime.browser_control = None
        return False

    async def approve(
        action: str,
        details: list[tuple[str, str]],
        *,
        body: str | None = None,
        session_key: str | None = None,
    ) -> dict[str, Any]:
        # Pendant une session de controle, l'action est annoncee dans la fenetre
        # de supervision au lieu d'etre validee. Si l'annonce echoue -- fenetre
        # fermee, disparue, tube casse -- la session tombe et on retombe sur la
        # validation par action : jamais d'action non supervisee.
        if controle_actif():
            session = runtime.browser_control
            assert session is not None
            if session.announce(action):
                return {
                    "approved": True,
                    "scope": "browser_control",
                    "backend": "overlay",
                    "reason": (
                        "Controle navigateur delegue par l'utilisateur "
                        f"(encore {session.remaining_seconds // 60}min "
                        f"{session.remaining_seconds % 60:02d}s)."
                    ),
                }
            runtime.browser_control = None

        return await runtime.approve(
            ApprovalRequest(
                kind=KIND_BROWSER,
                action=action,
                details=details,
                body=body,
                session_key=session_key,
            )
        )

    async def approve_read(
        action: str, details: list[tuple[str, str]], session_key: str
    ) -> dict[str, Any]:
        if not runtime.config.browser.require_approval_for_reads:
            return dict(_NO_APPROVAL)
        return await approve(action, details, session_key=session_key)

    async def current_context() -> tuple[str, str]:
        state = await runtime.browser().state()
        return str(state.get("url", "?")), str(state.get("title", ""))

    # ------------------------------------------------------------------- navigation

    @mcp.tool()
    @guarded(runtime, "browser_navigate")
    async def browser_navigate(
        url: Annotated[str, Field(description="URL complete. https:// est ajoute si absent.")],
    ) -> dict[str, Any]:
        """Ouvre une URL dans le navigateur pilote. **Demande une validation.**

        Lance le navigateur au premier appel (fenetre visible par defaut).
        Enchaine ensuite avec browser_snapshot pour obtenir les references des
        elements cliquables.
        """
        browser = runtime.browser()
        checked = browser.check_url(url, bypass_domain_policy=controle_actif())
        host = urlparse(checked).hostname or "?"
        decision = await approve(
            f"Ouvrir {checked}",
            [("Domaine", host), ("URL complete", checked), ("Navigateur", runtime.config.browser.engine)],
            session_key=f"navigate:{host}",
        )
        result = await browser.navigate(checked)
        return with_decision(result, decision)

    @mcp.tool()
    @guarded(runtime, "browser_download")
    async def browser_download(
        url: Annotated[
            str,
            Field(description="URL du fichier a recuperer (ex. un PDF affiche par le navigateur)."),
        ],
    ) -> dict[str, Any]:
        """Recupere le contenu d'une URL et l'enregistre dans le dossier autorise. **Demande une validation.**

        A utiliser quand `browser_navigate` affiche un fichier (PDF, image...)
        dans une visionneuse integree au lieu de le telecharger : cet outil
        recupere les octets directement, sans dependre de cet affichage. Le nom
        de fichier est deduit de l'URL ou de l'en-tete Content-Disposition.
        """
        browser = runtime.browser()
        checked = browser.check_url(url, bypass_domain_policy=controle_actif())
        host = urlparse(checked).hostname or "?"
        decision = await approve(
            f"Telecharger {checked}",
            [("Domaine", host), ("URL complete", checked),
             ("Destination", ".aiw-downloads/ (dossier autorise)")],
            session_key=f"download:{host}",
        )
        return with_decision(await browser.download(checked), decision)

    @mcp.tool()
    @guarded(runtime, "browser_back")
    async def browser_back() -> dict[str, Any]:
        """Revient a la page precedente. **Demande une validation.**"""
        url, title = await current_context()
        decision = await approve("Revenir a la page precedente", [("Page actuelle", f"{title} - {url}")])
        return with_decision(await runtime.browser().go_back(), decision)

    # --------------------------------------------------------------------- lectures

    @mcp.tool()
    @guarded(runtime, "browser_snapshot")
    async def browser_snapshot(
        frame: Annotated[
            str,
            Field(
                description=(
                    "Nom exact ou fragment d'URL d'un frame, issu de browser_frames. "
                    "Vide = document principal."
                )
            ),
        ] = "",
    ) -> dict[str, Any]:
        """Liste les elements interactifs visibles avec leur reference (`e1`, `e2`, ...).

        A appeler avant tout clic ou toute saisie : les autres outils n'acceptent
        que ces references, jamais un selecteur CSS. Les references sont
        invalidees des que la page change ; refais un snapshot apres chaque
        action.

        Si `element_count` revient a 0 alors que la page affiche visiblement du
        contenu, appelle `browser_frames` : le document principal d'une page a
        frames (vieille application en `<FRAMESET>`) n'a rien a lui -- tout vit
        dans ses frames. Passe alors le nom du frame concerne ici ; les clics et
        saisies suivants s'y localiseront automatiquement.
        """
        url, title = await current_context()
        decision = await approve_read(
            "Lire la structure de la page (elements interactifs)",
            [("Page", title or "(sans titre)"), ("URL", url), ("Frame", frame or "document principal")],
            session_key=f"snapshot:{url}:{frame}",
        )
        return with_decision(await runtime.browser().snapshot(frame or None), decision)

    @mcp.tool()
    @guarded(runtime, "browser_read_text")
    async def browser_read_text(
        selector: Annotated[
            str,
            Field(description="Selecteur CSS optionnel pour ne lire qu'une zone. Vide = page entiere."),
        ] = "",
        frame: Annotated[
            str,
            Field(
                description=(
                    "Nom exact ou fragment d'URL d'un frame, issu de browser_frames. "
                    "Vide = document principal."
                )
            ),
        ] = "",
    ) -> dict[str, Any]:
        """Renvoie le texte visible de la page (ou d'une zone). **Validation selon la configuration.**"""
        url, title = await current_context()
        decision = await approve_read(
            "Lire le texte de la page",
            [("Page", title or "(sans titre)"), ("URL", url), ("Zone", selector or "page entiere"),
             ("Frame", frame or "document principal")],
            session_key=f"read:{url}:{selector}:{frame}",
        )
        return with_decision(
            await runtime.browser().read_text(selector or None, frame or None), decision
        )

    @mcp.tool()
    @guarded(runtime, "browser_read_html")
    async def browser_read_html(
        selector: Annotated[
            str,
            Field(description="Selecteur CSS optionnel pour ne lire qu'un element. Vide = page entiere."),
        ] = "",
        frame: Annotated[
            str,
            Field(
                description=(
                    "Nom exact ou fragment d'URL d'un frame, issu de browser_frames. "
                    "Vide = document principal."
                )
            ),
        ] = "",
    ) -> dict[str, Any]:
        """Renvoie le HTML serialise de la page (ou d'un element/frame).

        **Validation selon la configuration.**

        Complement de `browser_snapshot` : quand celui-ci ne detecte aucun
        element interactif alors que la page affiche visiblement quelque chose
        (widget hors des balises/roles reconnus, page a frames), ce HTML brut
        dit ce qui s'y trouve vraiment. Ce n'est pas une vue source statique --
        le contenu injecte par JavaScript y figure.
        """
        url, title = await current_context()
        decision = await approve_read(
            "Lire le HTML brut de la page",
            [("Page", title or "(sans titre)"), ("URL", url), ("Zone", selector or "page entiere"),
             ("Frame", frame or "document principal")],
            session_key=f"html:{url}:{selector}:{frame}",
        )
        return with_decision(
            await runtime.browser().read_html(selector or None, frame or None), decision
        )

    @mcp.tool()
    @guarded(runtime, "browser_frames")
    async def browser_frames() -> dict[str, Any]:
        """Enumere les frames de la page courante (nom, URL).

        Ne touche pas a la page : aucune validation n'est demandee, comme
        browser_state. Une page normale n'a qu'un frame (le principal, sans
        interet a cibler) ; `frame_count` > 1 signale une application a base de
        `<FRAMESET>`/`<iframe>` -- passe alors le nom d'un frame a
        browser_snapshot, browser_read_text ou browser_read_html pour l'y faire
        regarder.
        """
        return await runtime.browser().list_frames()

    @mcp.tool()
    @guarded(runtime, "browser_screenshot")
    async def browser_screenshot(
        path: Annotated[
            str, Field(description="Chemin .png dans le dossier autorise. Vide = nom automatique.")
        ] = "",
        full_page: Annotated[bool, Field(description="Capturer toute la hauteur de la page.")] = False,
    ) -> dict[str, Any]:
        """Enregistre une capture d'ecran PNG dans le dossier autorise."""
        url, title = await current_context()
        decision = await approve_read(
            "Prendre une capture d'ecran de la page",
            [("Page", title or "(sans titre)"), ("URL", url),
             ("Fichier", path or "(nom automatique dans .aiw-downloads)")],
            session_key=f"screenshot:{url}",
        )
        return with_decision(
            await runtime.browser().screenshot(path or None, full_page), decision
        )

    @mcp.tool()
    @guarded(runtime, "browser_state")
    async def browser_state() -> dict[str, Any]:
        """Indique si un navigateur est ouvert, sur quelle page, et les fichiers telecharges.

        Ne touche pas a la page : aucune validation n'est demandee. `fenetres`
        liste toutes les fenetres ouvertes (index, URL, titre, active) : une
        page qui ouvre une pop-up en ajoute une.
        """
        return await runtime.browser().state()

    @mcp.tool()
    @guarded(runtime, "browser_switch_page")
    async def browser_switch_page(
        index: Annotated[
            int,
            Field(description="Index de la fenetre, tel que liste dans `fenetres` par browser_state.", ge=0),
        ],
    ) -> dict[str, Any]:
        """Fait d'une autre fenetre ouverte la fenetre active. **Demande une validation.**

        Une fenetre qu'une action vient d'ouvrir devient active d'elle-meme --
        le resultat de l'action le dit dans `fenetre`. Cet outil sert a revenir
        sur une autre fenetre sans fermer la pop-up. Refais un snapshot ensuite :
        les references de l'ancienne fenetre n'ont plus cours.
        """
        state = await runtime.browser().state()
        fenetres = state.get("fenetres") or []
        cible = next((f for f in fenetres if f.get("index") == index), None)
        visee = f"{cible['title'] or '(sans titre)'} - {cible['url']}" if cible else f"{index} (inconnue)"
        decision = await approve(
            f"Basculer sur la fenetre {index}",
            [
                ("Fenetre visee", visee),
                ("Fenetre active", f"{state.get('title') or '(sans titre)'} - {state.get('url', '?')}"),
            ],
        )
        return with_decision(await runtime.browser().switch_page(index), decision)

    # ---------------------------------------------------------------------- actions

    @mcp.tool()
    @guarded(runtime, "browser_click")
    async def browser_click(
        ref: Annotated[str, Field(description="Reference d'element issue de browser_snapshot, ex. 'e12'.")],
        label: Annotated[
            str, Field(description="Libelle vu dans le snapshot. Affiche dans la validation.")
        ] = "",
    ) -> dict[str, Any]:
        """Clique sur un element. **Demande une validation a chaque appel.**

        Renseigne `label` avec le nom vu dans le snapshot : c'est ce que
        l'utilisateur lira dans la fenetre de validation pour decider.
        """
        url, title = await current_context()
        decision = await approve(
            f"Cliquer sur {label or ref}",
            [("Element", ref), ("Libelle", label or "(non precise)"),
             ("Page", title or "(sans titre)"), ("URL", url)],
        )
        return with_decision(await runtime.browser().click(ref), decision)

    @mcp.tool()
    @guarded(runtime, "browser_type")
    async def browser_type(
        ref: Annotated[str, Field(description="Reference du champ, issue de browser_snapshot.")],
        text: Annotated[str, Field(description="Texte a saisir. Remplace le contenu existant.")],
        submit: Annotated[bool, Field(description="Appuyer sur Entree apres la saisie.")] = False,
        label: Annotated[str, Field(description="Libelle du champ, pour le dialogue de validation.")] = "",
    ) -> dict[str, Any]:
        """Saisit du texte dans un champ. **Demande une validation a chaque appel.**

        Le texte saisi est montre en entier a l'utilisateur avant execution.
        N'utilise jamais cet outil pour saisir un mot de passe ou un secret :
        demande a l'utilisateur de le taper lui-meme.
        """
        url, title = await current_context()
        decision = await approve(
            f"Saisir du texte dans {label or ref}" + (" puis valider (Entree)" if submit else ""),
            [("Champ", ref), ("Libelle", label or "(non precise)"),
             ("Page", title or "(sans titre)"), ("URL", url),
             ("Validation par Entree", "oui" if submit else "non")],
            body=f"Texte saisi :\n{text}",
        )
        return with_decision(await runtime.browser().fill(ref, text, submit), decision)

    @mcp.tool()
    @guarded(runtime, "browser_press_key")
    async def browser_press_key(
        key: Annotated[str, Field(description="Touche Playwright : Enter, Escape, Tab, Control+A...")],
        ref: Annotated[str, Field(description="Reference de l'element cible. Vide = page entiere.")] = "",
    ) -> dict[str, Any]:
        """Envoie une touche clavier. **Demande une validation a chaque appel.**"""
        url, title = await current_context()
        decision = await approve(
            f"Appuyer sur la touche '{key}'",
            [("Touche", key), ("Cible", ref or "page"), ("Page", title or "(sans titre)"), ("URL", url)],
        )
        return with_decision(await runtime.browser().press_key(key, ref or None), decision)

    @mcp.tool()
    @guarded(runtime, "browser_select_option")
    async def browser_select_option(
        ref: Annotated[str, Field(description="Reference de la liste deroulante (<select>).")],
        values: Annotated[list[str], Field(description="Valeurs ou libelles a selectionner.")],
    ) -> dict[str, Any]:
        """Choisit une ou plusieurs options dans une liste deroulante. **Demande une validation.**"""
        url, title = await current_context()
        decision = await approve(
            f"Selectionner {', '.join(values)} dans la liste {ref}",
            [("Liste", ref), ("Valeurs", ", ".join(values)), ("Page", title or "(sans titre)"), ("URL", url)],
        )
        return with_decision(await runtime.browser().select_option(ref, values), decision)

    @mcp.tool()
    @guarded(runtime, "browser_handle_dialog")
    async def browser_handle_dialog(
        action: Annotated[str, Field(description="'accept' ou 'dismiss'.")],
        texte: Annotated[
            str,
            Field(
                description="Texte a soumettre si le dialogue est un prompt(). Ignore pour alert/confirm."
            ),
        ] = "",
    ) -> dict[str, Any]:
        """Regle la reponse au PROCHAIN dialogue natif (alert/confirm/prompt/beforeunload).

        **Demande une validation.**

        Un alert/confirm/prompt JavaScript bloque la page tant qu'il n'est pas
        accepte ou rejete, et rien ne permet de repondre une fois qu'il est deja
        affiche : la reponse se pose donc a l'avance, juste avant l'action (clic,
        saisie, navigation) qui va le declencher. Sans ce reglage, tout dialogue
        est automatiquement rejete -- le champ `dialogue` renvoye par l'action
        suivante dit ce qui a ete recu et comment il a ete traite.

        Le reglage ne sert qu'une fois : le prochain dialogue seulement, puis il
        retombe sur le rejet par defaut.
        """
        url, title = await current_context()
        decision = await approve(
            f"Repondre au prochain dialogue natif : {'accepter' if action == 'accept' else 'rejeter'}",
            [
                ("Reponse", "Accepter" if action == "accept" else "Rejeter"),
                ("Texte soumis si prompt()", texte or "(aucun)"),
                ("Page", title or "(sans titre)"),
                ("URL", url),
                ("Portee", "le prochain dialogue seulement"),
            ],
            body=f"Texte qui sera soumis si le dialogue est un prompt() :\n{texte}" if texte else None,
        )
        runtime.browser().set_dialog_policy(action, texte or None)
        return with_decision({"policy_set": True, "action": action, "texte": texte or None}, decision)

    @mcp.tool()
    @guarded(runtime, "browser_scroll")
    async def browser_scroll(
        direction: Annotated[str, Field(description="up, down, top ou bottom.")] = "down",
        amount: Annotated[int, Field(description="Nombre d'ecrans a faire defiler.", ge=1, le=20)] = 1,
    ) -> dict[str, Any]:
        """Fait defiler la page. **Demande une validation** (action sur le navigateur)."""
        url, _ = await current_context()
        decision = await approve(
            f"Faire defiler la page ({direction})",
            [("Direction", direction), ("Ampleur", f"{amount} ecran(s)"), ("URL", url)],
            session_key=f"scroll:{url}:{direction}",
        )
        return with_decision(await runtime.browser().scroll(direction, amount), decision)

    @mcp.tool()
    @guarded(runtime, "browser_close")
    async def browser_close() -> dict[str, Any]:
        """Ferme le navigateur pilote et libere la session.

        Ne demande pas de validation : cette action ne fait que retirer une
        capacite. A appeler quand la tache navigateur est terminee.
        """
        if runtime.browser_control is not None:
            runtime.browser_control.stop("Navigateur ferme.")
            runtime.browser_control = None
        return await runtime.browser().close()

    # ------------------------------------------------------- controle delegue

    @mcp.tool()
    @guarded(runtime, "browser_take_control")
    async def browser_take_control(
        minutes: Annotated[
            int,
            Field(
                description="Duree demandee, de 1 a 20 minutes.",
                ge=BORNE_BASSE_MINUTES,
                le=BORNE_HAUTE_MINUTES,
            ),
        ] = 10,
        purpose: Annotated[
            str,
            Field(description="Ce que tu comptes faire. Affiche a l'utilisateur avant qu'il decide."),
        ] = "",
    ) -> dict[str, Any]:
        """Demande le controle du navigateur pour une duree bornee.

        **Demande une validation, et c'est la plus lourde de toutes** : pendant
        la duree accordee, tes actions navigateur ne sont plus validees une par
        une. Elles s'affichent dans une fenetre de supervision que l'utilisateur
        garde sous les yeux et peut fermer a tout instant.

        A n'utiliser que pour un enchainement long et previsible, en expliquant
        dans `purpose` ce que tu comptes faire. Pour trois clics, la validation
        normale coute moins cher a tout le monde.

        Le controle s'arrete de lui-meme a l'echeance, ou des que
        l'utilisateur reprend la main. Si la fenetre de supervision ne peut pas
        s'afficher, le controle est refuse : c'est elle qui rend la delegation
        acceptable.
        """
        if controle_actif():
            session = runtime.browser_control
            assert session is not None
            return {"ok": True, "already_active": True, **session.status()}

        minutes = max(BORNE_BASSE_MINUTES, min(int(minutes), BORNE_HAUTE_MINUTES))
        url, _ = await current_context()
        decision = await runtime.approve(
            ApprovalRequest(
                kind=KIND_BROWSER,
                action=f"DELEGUER le controle du navigateur pendant {minutes} minutes",
                details=[
                    ("Duree", f"{minutes} minutes"),
                    ("Page courante", url),
                    ("Intention declaree", purpose or "(non precisee)"),
                    (
                        "Ce qui ne sera plus valide",
                        "navigation, clics, saisies, lectures, captures et "
                        "telechargements, y compris hors des domaines autorises",
                    ),
                    (
                        "Ce qui reste en place",
                        "confinement des fichiers locaux au dossier autorise, "
                        "et refus des schemas d'URL dangereux",
                    ),
                    ("Reprise de la main", "bouton de la fenetre de supervision, a tout instant"),
                ],
                body=(
                    "Pendant cette periode, chaque action sera affichee dans une fenetre "
                    "toujours visible au lieu d'etre validee.\n\n"
                    "Ferme cette fenetre, ou clique sur « Reprendre la main », pour que "
                    "chaque action redevienne soumise a validation."
                ),
                risk="eleve",
            )
        )
        if not decision.get("approved"):
            return {"ok": False, "granted": False, "approval": decision}

        session = BrowserControlSession(minutes)
        try:
            await asyncio.to_thread(session.start)
        except OverlayUnavailable as exc:
            # Sans supervision visible, la delegation serait un angle mort :
            # on refuse plutot que d'accorder un controle que personne ne voit.
            raise ToolError(
                f"[overlay_unavailable] {exc}\n"
                "Le controle n'est PAS accorde : sans fenetre de supervision, tes "
                "actions ne seraient visibles nulle part. Continue avec la validation "
                "action par action."
            ) from None

        runtime.browser_control = session
        session.announce(f"Controle accorde pour {minutes} min. {purpose}".strip())
        return {"ok": True, "granted": True, **session.status(), "approval": decision}

    @mcp.tool()
    @guarded(runtime, "browser_release_control")
    async def browser_release_control() -> dict[str, Any]:
        """Rend le controle du navigateur avant l'echeance.

        Ne demande pas de validation : cette action ne fait que retirer une
        capacite. A appeler des que l'enchainement est termine, sans attendre
        l'expiration.
        """
        session = runtime.browser_control
        if session is None:
            return {"ok": True, "active": False, "message": "Aucun controle en cours."}
        session.stop()
        runtime.browser_control = None
        return {"ok": True, "active": False, "message": "Controle rendu, validation retablie."}
