"""Client de l'API GitLab : chercher une issue, en creer une, y ajouter une note.

Ce module ne connait ni le `Runtime`, ni le portail de validation, ni MCP. Il
recoit un corps deja assemble, un jeton deja resolu, et rend une structure --
comme `aiw.pdf.mistral`. C'est ce qui rend verifiable en revue qu'aucun
signalement ne part sans etre passe par la fenetre : le paquet n'a pas de quoi
en ouvrir une.

**L'hote et le projet ne viennent jamais du modele.** Ils sont fixes dans la
configuration, comme `pdf.api_base`. Un outil de publication dont la cible
serait un parametre serait un canal de sortie vers n'importe ou, et la fenetre
de validation n'y montrerait qu'une URL d'apparence anodine.

**Trois operations, pas une de plus** : lister des issues (GET), en creer une
(POST), commenter une issue existante (POST). Ni modification, ni fermeture, ni
suppression, ni televersement de piece jointe. Un agent qui pourrait attacher
un fichier a une issue aurait, par ce seul geste, un moyen de faire sortir tout
ce qu'il a le droit de lire.

**La forme des requetes n'est pas reconstituee de memoire** : chemins et champs
sont ceux de l'API v4 de GitLab (`GET|POST /projects/:id/issues`,
`POST /projects/:id/issues/:iid/notes`, en-tete `PRIVATE-TOKEN`). Le projet est
designe par son chemin encode ou par son identifiant numerique, comme l'API
l'admet. La lecture des reponses reste defensive : un champ ajoute ne doit pas
casser la passerelle, un champ retire doit se voir dans les avertissements.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..errors import GitlabServiceError

#: Ce que la passerelle annonce d'elle-meme au service.
USER_AGENT = "aiw-issues/0.1 (passerelle MCP sous controle humain)"

#: Prefixe de l'API v4.
API_PREFIX = "/api/v4"

#: Longueur de l'extrait du corps d'erreur recopie dans un message.
_ERROR_BODY_CHARS = 400

_HINT = (
    "issue_status donne l'etat du module, la presence du jeton, le projet vise et les "
    "droits qu'il faut. Une erreur du service est rendue telle quelle : ne la contourne "
    "pas par une nouvelle tentative."
)

#: `(methode, url, en-tetes, corps ou None, delai) -> corps brut`. Injecte par
#: les tests : la construction des requetes et la lecture des reponses doivent
#: se verifier sans reseau et sans jeton.
Transport = Callable[[str, str, dict[str, str], bytes | None, int], bytes]


@dataclass
class Issue:
    """Une issue telle que le service la rend, reduite a ce qui sert ici."""

    iid: int
    titre: str
    etat: str
    url: str
    etiquettes: list[str] = field(default_factory=list)
    cree_le: str = ""
    mis_a_jour_le: str = ""
    commentaires: int = 0
    confidentielle: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "iid": self.iid,
            "titre": self.titre,
            "etat": self.etat,
            "url": self.url,
            "etiquettes": list(self.etiquettes),
            "cree_le": self.cree_le,
            "mis_a_jour_le": self.mis_a_jour_le,
            "commentaires": self.commentaires,
            "confidentielle": self.confidentielle,
        }


def base_projet(gitlab_base: str, projet: str) -> str:
    """URL de l'API du projet vise.

    Le chemin du projet est encode entierement, les barres obliques comprises :
    c'est ce que l'API attend pour `groupe/sous-groupe/projet`.
    """
    identifiant = urllib.parse.quote(str(projet).strip().strip("/"), safe="")
    return f"{gitlab_base.rstrip('/')}{API_PREFIX}/projects/{identifiant}"


def url_projet(gitlab_base: str, projet: str) -> str:
    """URL lisible du projet, telle qu'on la donne a un humain."""
    return f"{gitlab_base.rstrip('/')}/{str(projet).strip().strip('/')}"


def chercher(
    *,
    gitlab_base: str,
    projet: str,
    token: str,
    termes: str = "",
    etat: str = "opened",
    etiquettes: list[str] | None = None,
    limite: int = 20,
    timeout_seconds: int = 30,
    max_response_bytes: int = 5 * 1024 * 1024,
    transport: Transport | None = None,
) -> list[Issue]:
    """Liste les issues du projet qui repondent a la recherche.

    `etat` vaut `opened`, `closed` ou `all`. Une recherche vide rend les
    dernieres issues mises a jour : c'est ce qu'on veut quand on cherche a voir
    ce qui a deja ete remonte, sans savoir sous quel titre.
    """
    parametres: list[tuple[str, str]] = [
        ("per_page", str(max(1, min(int(limite), 100)))),
        ("order_by", "updated_at"),
        ("sort", "desc"),
    ]
    if etat in {"opened", "closed"}:
        parametres.append(("state", etat))
    if termes.strip():
        parametres.append(("search", termes.strip()))
        parametres.append(("in", "title,description"))
    if etiquettes:
        parametres.append(("labels", ",".join(etiquettes)))

    url = f"{base_projet(gitlab_base, projet)}/issues?{urllib.parse.urlencode(parametres)}"
    charge = _json(
        _appeler("GET", url, token, None, timeout_seconds, max_response_bytes, transport),
        url,
    )
    if not isinstance(charge, list):
        raise GitlabServiceError(
            "Reponse inattendue a la recherche d'issues : une liste etait attendue, "
            f"{type(charge).__name__} recu.",
            hint=_HINT,
        )
    return [_lire_issue(brut) for brut in charge if isinstance(brut, dict)]


def lire(
    *,
    gitlab_base: str,
    projet: str,
    token: str,
    iid: int,
    timeout_seconds: int = 30,
    max_response_bytes: int = 5 * 1024 * 1024,
    transport: Transport | None = None,
) -> Issue:
    """Une issue precise, par son numero dans le projet.

    Sert avant de commenter : la fenetre de validation doit montrer **le titre
    de l'issue visee**, sans quoi la personne approuve un commentaire sur un
    numero, ce qui ne veut rien dire.
    """
    url = f"{base_projet(gitlab_base, projet)}/issues/{int(iid)}"
    charge = _json(
        _appeler("GET", url, token, None, timeout_seconds, max_response_bytes, transport),
        url,
    )
    if not isinstance(charge, dict) or "iid" not in charge:
        raise GitlabServiceError(
            f"Le service n'a pas rendu l'issue {iid} sous une forme exploitable.",
            hint=_HINT,
        )
    return _lire_issue(charge)


def creer(
    *,
    gitlab_base: str,
    projet: str,
    token: str,
    titre: str,
    description: str,
    etiquettes: list[str],
    confidentielle: bool,
    timeout_seconds: int = 30,
    max_response_bytes: int = 5 * 1024 * 1024,
    transport: Transport | None = None,
) -> Issue:
    """Cree l'issue et rend celle que le service a enregistree.

    C'est bien l'issue **rendue par le service** qui revient, pas celle qui a
    ete demandee : son numero, son URL et sa confidentialite reelle sont ce
    qu'il faut donner a l'utilisateur, et un service peut tres bien ne pas
    honorer ce qu'on lui demande.
    """
    corps = {
        "title": titre,
        "description": description,
        # Chaine separee par des virgules : la forme que toutes les versions de
        # l'API v4 acceptent.
        "labels": ",".join(etiquettes),
        "confidential": bool(confidentielle),
    }
    url = f"{base_projet(gitlab_base, projet)}/issues"
    charge = _json(
        _appeler(
            "POST",
            url,
            token,
            json.dumps(corps).encode("utf-8"),
            timeout_seconds,
            max_response_bytes,
            transport,
        ),
        url,
    )
    if not isinstance(charge, dict) or "iid" not in charge:
        raise GitlabServiceError(
            "Le service n'a pas rendu l'issue creee : impossible de dire si elle "
            "existe. Va voir le projet avant de republier -- une seconde tentative "
            "creerait un doublon.",
            hint=_HINT,
        )
    return _lire_issue(charge)


def commenter(
    *,
    gitlab_base: str,
    projet: str,
    token: str,
    iid: int,
    message: str,
    timeout_seconds: int = 30,
    max_response_bytes: int = 5 * 1024 * 1024,
    transport: Transport | None = None,
) -> dict[str, Any]:
    """Ajoute une note a une issue existante."""
    url = f"{base_projet(gitlab_base, projet)}/issues/{int(iid)}/notes"
    charge = _json(
        _appeler(
            "POST",
            url,
            token,
            json.dumps({"body": message}).encode("utf-8"),
            timeout_seconds,
            max_response_bytes,
            transport,
        ),
        url,
    )
    if not isinstance(charge, dict):
        raise GitlabServiceError(
            f"Reponse inattendue apres le commentaire sur l'issue {iid}.", hint=_HINT
        )
    return {
        "id": charge.get("id"),
        "cree_le": str(charge.get("created_at") or ""),
        "iid": int(iid),
    }


# ---------------------------------------------------------------------- interne


def _lire_issue(brut: dict[str, Any]) -> Issue:
    """Une issue de la reponse, chaque champ pris tel quel ou constate absent."""
    etiquettes = brut.get("labels")
    return Issue(
        iid=int(brut.get("iid") or 0),
        titre=str(brut.get("title") or ""),
        etat=str(brut.get("state") or ""),
        url=str(brut.get("web_url") or ""),
        etiquettes=[str(x) for x in etiquettes] if isinstance(etiquettes, list) else [],
        cree_le=str(brut.get("created_at") or ""),
        mis_a_jour_le=str(brut.get("updated_at") or ""),
        commentaires=int(brut.get("user_notes_count") or 0),
        confidentielle=bool(brut.get("confidential")),
    )


def _appeler(
    methode: str,
    url: str,
    token: str,
    corps: bytes | None,
    timeout: int,
    max_response_bytes: int,
    transport: Transport | None,
) -> bytes:
    entetes = {
        "PRIVATE-TOKEN": token,
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if corps is not None:
        entetes["Content-Type"] = "application/json"

    brut = (transport or _urllib_appel)(methode, url, entetes, corps, timeout)
    if len(brut) > max_response_bytes:
        raise GitlabServiceError(
            f"Reponse au-dela de {max_response_bytes} octets "
            "(issues.max_response_bytes). Elle est refusee plutot que tronquee.",
            hint=_HINT,
        )
    return brut


def _json(brut: bytes, url: str) -> Any:
    try:
        return json.loads(brut.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        debut = brut[:_ERROR_BODY_CHARS].decode("utf-8", "replace")
        raise GitlabServiceError(
            f"Reponse illisible comme JSON depuis {url} : {exc}. Debut recu : {debut!r}. "
            "Une page HTML a cet endroit signale d'ordinaire un portail "
            "d'authentification ou un mandataire qui s'interpose.",
            hint=_HINT,
        ) from exc


def _urllib_appel(
    methode: str, url: str, headers: dict[str, str], body: bytes | None, timeout: int
) -> bytes:
    """Requete unique, sans reprise, avec un message par code de refus courant.

    Les en-tetes ne sont jamais recopies dans un message d'erreur : l'un d'eux
    porte le jeton.
    """
    requete = urllib.request.Request(url, data=body, method=methode)  # noqa: S310 - https verifie
    for nom, valeur in headers.items():
        requete.add_header(nom, valeur)
    try:
        with urllib.request.urlopen(requete, timeout=timeout) as reponse:  # noqa: S310
            return bytes(reponse.read())
    except urllib.error.HTTPError as exc:
        raise GitlabServiceError(_message_http(exc, url, methode), hint=_HINT) from exc
    except urllib.error.URLError as exc:
        raise GitlabServiceError(
            f"Service injoignable ({url}) : {getattr(exc, 'reason', exc)}. Ce peut etre "
            f"un delai depasse ({timeout} s), un reseau coupe, un mandataire qui refuse, "
            "ou une instance interne joignable seulement depuis le reseau de la "
            "structure.",
            hint=_HINT,
        ) from exc
    except TimeoutError as exc:
        raise GitlabServiceError(
            f"Delai depasse ({timeout} s) sur {url}. Si la requete etait une creation "
            "d'issue, **elle a pu aboutir** : va voir le projet avant de republier.",
            hint=_HINT,
        ) from exc


def _message_http(exc: urllib.error.HTTPError, url: str, methode: str) -> str:
    """Ce que dit un code de refus, en termes actionnables."""
    try:
        detail = exc.read(_ERROR_BODY_CHARS).decode("utf-8", "replace").strip()
    except Exception:  # noqa: BLE001 - un corps illisible ne doit pas masquer le code
        detail = ""

    explications = {
        401: (
            "Le jeton a ete refuse : absent, expire ou revoque. Il ne peut pas venir de "
            "toi -- `issue_status` affiche la marche a suivre dans "
            "`credential.setup_steps`."
        ),
        403: (
            "Le jeton est valide mais n'a pas le droit demande. Une creation d'issue "
            "exige la portee `api` ; un jeton en `read_api` seul laisse chercher et "
            "refuse de publier. Le compte doit aussi etre membre du projet avec au "
            "moins le role Rapporteur."
        ),
        404: (
            f"Le service ne connait pas {url}. Sur GitLab, un projet prive rend 404 et "
            "non 403 quand le jeton n'y a pas acces : verifie `issues.project` et "
            "l'appartenance du compte au projet."
        ),
        409: "Conflit signale par le service. Va voir le projet plutot que de reessayer.",
        422: (
            "Le service a refuse la forme de la requete -- souvent une etiquette "
            "interdite par un reglage du projet, ou un titre vide. C'est un ecart entre "
            "la passerelle et l'instance : signale-le a l'utilisateur."
        ),
        429: (
            "Cadence depassee. N'insiste pas : chaque tentative compte, et l'utilisateur "
            "decidera quand reprendre."
        ),
    }
    base = f"Le service a repondu {exc.code} {exc.reason} sur {methode} {url}."
    conseil = explications.get(exc.code, "")
    corps = f" Debut de sa reponse : {detail!r}" if detail else ""
    return " ".join(part for part in (base, conseil) if part) + corps


__all__ = [
    "API_PREFIX",
    "USER_AGENT",
    "Issue",
    "Transport",
    "base_projet",
    "chercher",
    "commenter",
    "creer",
    "lire",
    "url_projet",
]
