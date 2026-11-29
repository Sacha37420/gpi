"""Une requete GET, plafonnee, sans reprise et sans changement d'hote.

Le seul client HTTP de la famille `web_*`, et il est volontairement etroit.
Quatre choses le distinguent d'un `requests.get` :

* **Il ne fait que GET.** Aucun corps de requete, aucun en-tete fourni par le
  modele. Une passerelle qui saurait poster un corps arbitraire vers une URL
  arbitraire serait un canal de sortie pour tout ce qu'elle a le droit de lire,
  et la fenetre de validation ne montrerait qu'une URL d'apparence anodine.
* **Il ne change jamais d'hote.** Une redirection vers un autre hote est refusee
  en nommant la cible. Sans ce controle, l'autorisation donnee pour un hote --
  memorisable, donc parfois muette -- vaudrait pour n'importe quel autre : il
  suffirait d'un `302`.
* **Il ne reprend jamais en silence.** Une erreur HTTP est rendue telle quelle
  avec son code. Trois tentatives qui masquent un 500 transforment une panne en
  contenu partiel, et un contenu partiel ne se voit pas.
* **Il est plafonne** en octets et en duree, et le depassement dit le chiffre
  reel plutot qu'un simple refus.

`urllib.request` de la bibliotheque standard, pas `requests` : ajouter une
dependance au socle pour une requete GET serait payer cher une commodite.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from email.message import Message
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..errors import WebError
from .hosts import host_of

#: Ce que la passerelle annonce d'elle-meme. Un service qui journalise ses
#: appelants doit pouvoir savoir a qui il parle.
USER_AGENT = "aiw-web/0.1 (passerelle MCP sous controle humain)"

#: Longueur de l'extrait de corps recopie dans un message d'erreur. Assez pour
#: reconnaitre un message de service (« cle invalide », « quota depasse »), trop
#: peu pour noyer le contexte de l'agent.
ERROR_BODY_CHARS = 400

#: Types de contenu qui se lisent. Tout le reste est traite comme binaire : le
#: rendre en texte remplirait le contexte de l'agent d'octets illisibles.
_TEXTUAL_TYPES = (
    "text/",
    "application/json",
    "application/xml",
    "application/javascript",
    "application/x-ndjson",
    "application/x-www-form-urlencoded",
)
_TEXTUAL_SUFFIXES = ("+json", "+xml")

_HINT = (
    "web_policy donne les regles en vigueur : schemas, domaines, plafonds. Une "
    "erreur de service est rendue telle quelle : lis-la plutot que de relancer."
)


@dataclass(frozen=True)
class FetchLimits:
    """Plafonds opposes a une recuperation, tels que la configuration les fixe."""

    max_response_bytes: int = 20 * 1024 * 1024
    timeout_seconds: int = 30
    max_redirects: int = 5


@dataclass
class Response:
    """Ce qu'une requete a reellement rendu."""

    url: str
    status: int
    body: bytes
    content_type: str = ""
    charset: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    elapsed_ms: int = 0
    redirects: list[str] = field(default_factory=list)

    @property
    def is_textual(self) -> bool:
        base = self.content_type.split(";")[0].strip().lower()
        if not base:
            # Sans annonce du serveur, on tranche sur le contenu : un octet nul
            # dans les premiers kilo-octets ne se rencontre pas dans du texte.
            return b"\x00" not in self.body[:4096]
        return base.startswith(_TEXTUAL_TYPES) or base.endswith(_TEXTUAL_SUFFIXES)

    def text(self) -> tuple[str, str, list[str]]:
        """Corps decode, encodage retenu, et ce qu'il a fallu supposer pour y arriver."""
        warnings: list[str] = []
        encoding = self.charset or ""
        if not encoding:
            encoding = "utf-8"
            warnings.append(
                "Le serveur n'a pas declare d'encodage : utf-8 suppose. Les caracteres "
                "illisibles sont remplaces, ils ne sont pas devines."
            )
        try:
            return self.body.decode(encoding, errors="replace"), encoding, warnings
        except LookupError:
            warnings.append(
                f"Encodage declare inconnu ({encoding!r}) : utf-8 utilise a la place."
            )
            return self.body.decode("utf-8", errors="replace"), "utf-8", warnings


class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse une redirection qui sortirait de l'hote valide par l'utilisateur.

    Sans elle, la validation ne vaudrait rien : il suffirait qu'un service
    reponde `302` pour que la passerelle aille chercher ailleurs ce que
    l'utilisateur croyait avoir autorise ici -- et, avec une autorisation
    memorisee pour l'hote, sans qu'aucune fenetre ne s'ouvre.
    """

    def __init__(self, host: str, seen: list[str]) -> None:
        self.host = host
        self.seen = seen

    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> Any:
        cible = host_of(newurl)
        if cible != self.host:
            raise WebError(
                f"Redirection refusee : {self.host} renvoie vers "
                f"{cible or '(sans hote)'}, qui n'est pas l'hote valide par "
                "l'utilisateur. Relance web_fetch sur l'URL finale : elle sera "
                "presentee pour cet hote-la.",
                hint=_HINT,
            )
        self.seen.append(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


Transport = Callable[[str, dict[str, str], FetchLimits], Response]


def fetch(
    url: str,
    limits: FetchLimits,
    *,
    user_agent: str = "",
    transport: Transport | None = None,
) -> Response:
    """Recupere une URL, ou leve `WebError` en disant ce qui s'est passe.

    `transport` existe pour les tests : la mecanique de plafonnement, de
    decodage et de refus doit pouvoir se verifier sans reseau. En production il
    reste `None` et c'est `urllib` qui repond.
    """
    entetes = {
        "User-Agent": user_agent or USER_AGENT,
        # Pas de compression : `Content-Length` cesserait de dire la taille reelle
        # du contenu, et le plafond en octets porterait alors sur autre chose que
        # ce que l'agent va lire.
        "Accept-Encoding": "identity",
    }
    return (transport or _urllib_transport)(url, entetes, limits)


def _urllib_transport(url: str, headers: dict[str, str], limits: FetchLimits) -> Response:
    hote = host_of(url)
    redirections: list[str] = []
    requete = urllib.request.Request(url, method="GET")  # noqa: S310 - schema verifie en amont
    for nom, valeur in headers.items():
        requete.add_header(nom, valeur)

    redirect = _SameHostRedirect(hote, redirections)
    redirect.max_redirections = max(0, limits.max_redirects)
    opener = urllib.request.build_opener(redirect)

    depart = time.monotonic()
    try:
        with opener.open(requete, timeout=limits.timeout_seconds) as reponse:
            # Un octet de plus que le plafond : c'est ce qui permet de dire
            # « depasse » au lieu de rendre un contenu tronque qui aurait l'air
            # complet.
            corps = reponse.read(limits.max_response_bytes + 1)
            statut = int(reponse.status)
            entetes = {cle.lower(): valeur for cle, valeur in reponse.headers.items()}
            type_contenu = str(reponse.headers.get("Content-Type", ""))
            charset = str(reponse.headers.get_content_charset() or "")
            finale = str(reponse.geturl())
    except urllib.error.HTTPError as exc:
        raise WebError(
            f"Le serveur a repondu {exc.code} {exc.reason} sur {url}. {_extrait(exc)}",
            hint=_HINT,
        ) from exc
    except urllib.error.URLError as exc:
        raison = getattr(exc, "reason", exc)
        raise WebError(
            f"Hote injoignable ({url}) : {raison}. Ce peut etre un delai depasse "
            f"({limits.timeout_seconds} s), un nom qui ne resout pas, un certificat "
            "refuse, ou un reseau coupe.",
            hint=_HINT,
        ) from exc
    except TimeoutError as exc:
        raise WebError(
            f"Delai depasse ({limits.timeout_seconds} s) sur {url}.", hint=_HINT
        ) from exc

    if len(corps) > limits.max_response_bytes:
        raise WebError(
            f"Reponse au-dela de {limits.max_response_bytes} octets "
            "(web.max_response_bytes). Elle est refusee plutot que tronquee : un "
            "contenu coupe au milieu ne se distingue pas d'un contenu complet.",
            hint=_HINT,
        )

    return Response(
        url=finale,
        status=statut,
        body=corps,
        content_type=type_contenu,
        charset=charset,
        headers=entetes,
        elapsed_ms=int((time.monotonic() - depart) * 1000),
        redirects=redirections,
    )


def _extrait(exc: urllib.error.HTTPError) -> str:
    """Debut du corps d'erreur : c'est souvent la qu'un service dit ce qui cloche."""
    try:
        corps = exc.read(ERROR_BODY_CHARS)
    except Exception:  # noqa: BLE001 - un corps illisible ne doit pas masquer le code HTTP
        return ""
    texte = corps.decode("utf-8", "replace").strip()
    return f"Debut de sa reponse : {texte!r}" if texte else ""


def filename_for(url: str, headers: dict[str, str]) -> str:
    """Nom de fichier sur, deduit de l'en-tete du serveur ou de l'URL.

    `Path(...).name` isole le nom de tout chemin fabrique par le serveur : meme
    un `Content-Disposition` du type `filename="../../evil.pdf"` n'en tire que
    `evil.pdf`.
    """
    # `email.message` sait defaire les formes que la norme autorise -- guillemets,
    # `filename*=UTF-8''...` -- la ou une expression reguliere n'en couvre qu'une.
    message = Message()
    message["content-disposition"] = headers.get("content-disposition", "")
    candidat = message.get_filename() or ""
    if not candidat:
        candidat = Path(urlsplit(url).path).name
    if not candidat:
        candidat = f"page-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    return Path(candidat).name


__all__ = [
    "ERROR_BODY_CHARS",
    "USER_AGENT",
    "FetchLimits",
    "Response",
    "Transport",
    "fetch",
    "filename_for",
]
