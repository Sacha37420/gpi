"""Controleur de la recuperation directe d'une URL.

Le seul objet de la famille a connaitre en meme temps la politique, le dossier
autorise et le portail : c'est donc ici qu'est tenue la regle qui la distingue
du navigateur.

* `preview_fetch()` **ne joint rien**. Il decrit ce qui serait fait, verifie la
  politique, et rend un apercu. Rien ne part sur le reseau tant que
  l'utilisateur n'a pas decide.
* `apply_fetch()` fait la requete, une fois, apres validation.

Cette separation n'est pas cosmetique : c'est elle qui rend verifiable en revue
qu'aucune requete ne part sans fenetre. Un controleur qui joindrait le service
pendant l'apercu -- ne serait-ce que pour « verifier que l'URL repond » --
aurait deja fait sortir l'information que l'utilisateur n'a pas encore
autorisee : l'existence de la requete elle-meme.

L'autorisation memorisable porte sur **l'hote**, et l'apercu le dit en toutes
lettres. C'est ce que l'utilisateur a demande -- pouvoir lire vingt pages d'une
documentation sans vingt fenetres -- et c'est aussi ce qui oblige a refuser une
redirection hors hote : sans cela, une autorisation muette pour un hote
vaudrait pour n'importe quel autre.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from ..config import WebConfig
from ..errors import FeatureDisabled, WebError
from ..security.paths import DOWNLOAD_DIRNAME, WorkspaceGuard
from ..web import client
from ..web.hosts import classify, domain_matches, is_link_local, is_private_host
from .excel import Preview

#: Schemas acceptes. Volontairement court : `file:` se lit avec les outils
#: fichiers du dossier autorise, et les schemas opaques (`javascript:`, `data:`)
#: n'ont pas de sens pour une recuperation.
ALLOWED_SCHEMES = ("http", "https")

#: Longueur de l'URL au-dela de laquelle l'action affichee est raccourcie. Une
#: fenetre de validation dont le titre deborde ne se lit plus.
_ACTION_URL_CHARS = 120


class WebController:
    """Politique, apercu et execution d'une recuperation directe."""

    def __init__(
        self,
        cfg: WebConfig,
        guard: WorkspaceGuard,
        transport: client.Transport | None = None,
    ) -> None:
        self.cfg = cfg
        self.guard = guard
        #: Injecte par les tests : la mecanique doit se verifier sans reseau.
        self.transport = transport

    # -------------------------------------------------------------------- politique

    def policy(self) -> dict[str, Any]:
        """Regles en vigueur. Ne leve jamais, meme famille desactivee.

        Repondre « erreur » a la question « qu'as-tu le droit de joindre ? »
        n'aide personne, et pousse l'agent a tatonner URL par URL.
        """
        return {
            "enabled": self.cfg.enabled,
            "approval_required": self.cfg.require_approval,
            "method": "GET uniquement",
            "request_body": "aucun",
            "custom_headers": "aucun en-tete ne peut etre fourni par l'agent",
            "schemes": list(ALLOWED_SCHEMES),
            "allowed_domains": self.cfg.allowed_domains or ["(tous, sous validation)"],
            "blocked_domains": list(self.cfg.blocked_domains),
            "private_hosts": (
                "joignables, signales dans la fenetre"
                if self.cfg.allow_private_hosts
                else "refuses"
            ),
            "link_local_hosts": (
                "joignables" if self.cfg.allow_link_local else "refuses (metadonnees de cloud)"
            ),
            "redirects": (
                f"suivies jusqu'a {self.cfg.max_redirects} fois, dans le meme hote "
                "uniquement ; un changement d'hote est refuse"
            ),
            "limits": {
                "max_response_bytes": self.cfg.max_response_bytes,
                "max_text_chars": self.cfg.max_text_chars,
                "timeout_seconds": self.cfg.timeout_seconds,
            },
            "session_scope": (
                "L'utilisateur peut memoriser son autorisation pour un hote entier, "
                "1 a 20 minutes. Toutes les URL de cet hote passent alors sans fenetre : "
                "annonce quand meme ce que tu vas lire."
            ),
            "downloads_dir": DOWNLOAD_DIRNAME,
            "available_tools": ["web_policy", "web_fetch"],
        }

    # ------------------------------------------------------------------------ apercu

    def check_url(self, url: str) -> tuple[str, str]:
        """URL normalisee et hote, ou refus qui dit quelle regle a joue.

        Aucune requete n'est faite ici : c'est de la politique, pas du reseau.
        """
        if not self.cfg.enabled:
            raise FeatureDisabled(
                "La recuperation directe est desactivee dans la configuration.",
                hint=(
                    "Passe web.enabled a true dans ~/.aiw/config.json puis relance le "
                    "serveur MCP. web_policy repond meme desactive."
                ),
            )
        if not isinstance(url, str) or not url.strip():
            raise WebError("URL vide.")

        parts = urlsplit(url.strip())
        if not parts.scheme:
            raise WebError(
                f"URL sans schema : {url.strip()!r}. Ecris l'adresse en entier, "
                "https:// compris -- completer a ta place reviendrait a choisir "
                "l'hote a ta place."
            )
        scheme = parts.scheme.lower()
        if scheme not in ALLOWED_SCHEMES:
            raise WebError(
                f"Schema refuse : {scheme!r}. Seuls {' et '.join(ALLOWED_SCHEMES)} sont "
                "acceptes. Un fichier du dossier autorise se lit avec "
                "workspace_read_text, pas avec une URL."
            )

        host = (parts.hostname or "").lower()
        if not host:
            raise WebError(f"URL sans nom d'hote : {url.strip()!r}")

        if domain_matches(host, self.cfg.blocked_domains):
            raise WebError(
                f"L'hote {host} figure dans la liste noire de la configuration "
                "(web.blocked_domains). Ce refus vient de l'utilisateur, pas du service."
            )
        if self.cfg.allowed_domains and not domain_matches(host, self.cfg.allowed_domains):
            raise WebError(
                f"L'hote {host} n'est pas dans la liste blanche de la configuration "
                f"(web.allowed_domains : {', '.join(self.cfg.allowed_domains)})."
            )
        if is_link_local(host) and not self.cfg.allow_link_local:
            raise WebError(
                f"L'hote {host} est une adresse de lien local. Ces adresses portent les "
                "services de metadonnees des fournisseurs de cloud -- jetons d'identite "
                "compris -- et ne sont jamais une cible legitime depuis un poste de "
                "travail. Refuse par defaut (web.allow_link_local)."
            )
        if is_private_host(host) and not self.cfg.allow_private_hosts:
            raise WebError(
                f"L'hote {host} est sur le reseau local, et web.allow_private_hosts "
                "vaut false dans la configuration."
            )

        # Reconstruite depuis ses morceaux : le fragment (`#...`) est retire, il
        # n'est jamais envoye au serveur et ferait croire, dans la fenetre, que
        # la requete porte sur autre chose que ce qu'elle demande reellement.
        normalisee = urlunsplit((scheme, parts.netloc, parts.path or "/", parts.query, ""))
        return normalisee, host

    def preview_fetch(self, url: str, label: str = "") -> Preview:
        """Decrit la recuperation sans rien joindre."""
        cible, hote = self.check_url(url)
        nature = classify(hote)
        affichee = cible if len(cible) <= _ACTION_URL_CHARS else cible[:_ACTION_URL_CHARS] + "..."

        details = [
            ("Hote", f"{hote} ({nature})"),
            ("URL", cible),
            ("Methode", "GET, sans corps de requete ni en-tete fourni par l'agent"),
            (
                "Reponse",
                f"{self.cfg.max_response_bytes // (1024 * 1024)} Mo au plus, "
                f"{self.cfg.timeout_seconds} s au plus ; "
                f"{self.cfg.max_text_chars} caracteres rendus a l'agent",
            ),
            (
                "Redirections",
                f"suivies dans {hote} uniquement ; un autre hote est refuse",
            ),
            (
                "Portee",
                f"« ne plus me demander » autorisera TOUTES les URL de {hote} "
                "pendant la duree choisie, sans nouvelle fenetre",
            ),
        ]
        if nature != "internet":
            details.append(
                (
                    "Attention",
                    f"cet hote designe {nature} : la requete ne sort pas vers internet, "
                    "elle vise une machine de votre reseau",
                )
            )

        return Preview(
            action=f"Recuperer {affichee}",
            details=details,
            body=(label.strip() or "(l'agent n'a pas dit pourquoi il veut cette page)"),
            payload={"url": cible, "host": hote, "label": label.strip()},
        )

    # ------------------------------------------------------------------- execution

    def apply_fetch(self, preview: Preview) -> dict[str, Any]:
        """Fait la requete validee, une fois, et borne ce qui revient a l'agent."""
        cible: str = preview.payload["url"]
        hote: str = preview.payload["host"]

        reponse = client.fetch(
            cible,
            client.FetchLimits(
                max_response_bytes=self.cfg.max_response_bytes,
                timeout_seconds=self.cfg.timeout_seconds,
                max_redirects=self.cfg.max_redirects,
            ),
            user_agent=self.cfg.user_agent,
            transport=self.transport,
        )

        # Le client refuse deja les redirections hors hote ; on le reverifie sur
        # l'URL finale. Un transport de test, ou une version future d'urllib, ne
        # doit pas pouvoir faire tomber la garantie annoncee dans la fenetre.
        finale = (urlsplit(reponse.url).hostname or "").lower()
        if finale and finale != hote:
            raise WebError(
                f"La reponse vient de {finale}, alors que l'utilisateur a valide {hote}. "
                "Le contenu est abandonne."
            )

        resultat: dict[str, Any] = {
            "url": reponse.url,
            "requested_url": cible,
            "host": hote,
            "status": reponse.status,
            "content_type": reponse.content_type,
            "bytes": len(reponse.body),
            "elapsed_ms": reponse.elapsed_ms,
            "redirects": list(reponse.redirects),
            "saved_to": None,
            "warnings": [],
            "next_actions": [],
        }

        if reponse.is_textual:
            texte, encodage, avertissements = reponse.text()
            tronque = len(texte) > self.cfg.max_text_chars
            resultat.update(
                {
                    "text": texte[: self.cfg.max_text_chars],
                    "total_chars": len(texte),
                    "truncated": tronque,
                    "encoding": encodage,
                }
            )
            resultat["warnings"].extend(avertissements)
            if tronque:
                # Le corps complet est depose dans le dossier des telechargements
                # plutot que perdu : `workspace_read_text` est pagine, il lira la
                # suite sans qu'une seconde requete parte.
                chemin = self._save(cible, reponse)
                resultat["saved_to"] = chemin
                resultat["warnings"].append(
                    f"Texte coupe a {self.cfg.max_text_chars} caracteres sur "
                    f"{len(texte)}. Le contenu complet est dans {chemin}."
                )
                resultat["next_actions"].append(
                    f"workspace_read_text(path='{chemin}', offset=...) pour lire la suite "
                    "sans refaire la requete."
                )
        else:
            chemin = self._save(cible, reponse)
            resultat.update(
                {
                    "text": "",
                    "total_chars": 0,
                    "truncated": False,
                    "encoding": "",
                    "saved_to": chemin,
                }
            )
            resultat["warnings"].append(
                f"Contenu non textuel ({reponse.content_type or 'type non declare'}) : "
                f"il est enregistre dans {chemin} et n'est pas rendu ici."
            )

        return resultat

    # --------------------------------------------------------------------- interne

    def _save(self, url: str, reponse: client.Response) -> str:
        """Depose le corps dans le dossier des telechargements, sans jamais ecraser.

        Le dossier est celui du navigateur : un contenu recupere est un
        telechargement, quel que soit l'outil qui l'a demande, et l'utilisateur
        n'a qu'un endroit ou aller voir.
        """
        dossier = self.guard.internal_dir(DOWNLOAD_DIRNAME)
        cible = _unique(dossier / client.filename_for(url, reponse.headers))
        try:
            cible.write_bytes(reponse.body)
        except OSError as exc:
            raise WebError(
                f"Contenu recupere mais impossible a enregistrer dans "
                f"{self.guard.display(cible)} : {exc}"
            ) from exc
        return self.guard.display(cible)


def _unique(target: Path) -> Path:
    """Chemin libre : un second appel sur la meme URL n'ecrase pas le premier.

    Deux recuperations de `.../export?date=hier` et `.../export?date=aujourdhui`
    portent le meme nom de fichier. Ecraser rendrait la premiere invisible, et
    c'est le genre de perte qui ne se remarque qu'une fois la source coupee.
    """
    if not target.exists():
        return target
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return target.with_name(f"{target.stem}-{stamp}{target.suffix}")
