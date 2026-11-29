"""Ce qu'on peut dire d'un hote avant de le joindre.

Trois questions reviennent partout des qu'une URL est en jeu : ce domaine
figure-t-il dans une liste ? cette adresse est-elle sur le reseau local ? est-ce
une adresse de service interne que personne ne vise jamais volontairement ?

Elles vivent ici plutot que dans chaque appelant. Le module cartographique les
posait deja pour ses sources ; la famille `web_*` les pose pour n'importe quelle
URL, et deux copies de ces regles auraient fini par diverger le jour ou une
nouvelle plage d'adresses devient sensible.

Ce fichier ne joint rien et ne refuse rien : il **classe**. Refuser est une
decision de politique, elle se prend dans le controleur, avec la configuration
sous les yeux.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

#: Adresses de metadonnees des fournisseurs de cloud. Elles ne sont jamais une
#: cible legitime depuis le poste d'un utilisateur, et c'est par elles que passe
#: la variante la plus rentable de la falsification de requete cote serveur :
#: une URL qui a l'air anodine rend un jeton d'identite complet.
LINK_LOCAL_NETWORK = ipaddress.ip_network("169.254.0.0/16")


def host_of(url: str) -> str:
    """Nom d'hote d'une URL, en minuscules, ou chaine vide s'il n'y en a pas."""
    return (urlsplit(url).hostname or "").lower()


def domain_matches(host: str, patterns: list[str]) -> bool:
    """`example.com` couvre `example.com` et ses sous-domaines, pas `notexample.com`.

    Meme regle que la politique de domaines du navigateur : un motif designe un
    domaine et ce qui est dessous, jamais un fragment de nom. Sans le point,
    `exemple.fr` autoriserait `piegeexemple.fr`.
    """
    for raw in patterns:
        pattern = raw.strip().lower().lstrip("*.")
        if not pattern:
            continue
        if host == pattern or host.endswith("." + pattern):
            return True
    return False


def _address(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Adresse IP litterale d'un hote, ou `None` si c'est un nom.

    Aucune resolution DNS n'est tentee : elle couterait un aller-retour reseau
    dans une fonction de classement, et surtout elle donnerait un resultat
    different de celui qu'obtiendra la requete elle-meme. Un nom qui pointe vers
    une adresse privee n'est donc pas reconnu comme tel, et c'est assume : ce
    classement sert a **informer** la fenetre de validation, pas a garantir.
    """
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


def is_loopback(host: str) -> bool:
    """Vrai pour `localhost`, `127.0.0.1`, `::1` et les noms en `.localhost`."""
    if host in {"localhost", "0.0.0.0"}:  # noqa: S104 - compare, n'ecoute pas
        return True
    if host.endswith(".localhost"):
        return True
    address = _address(host)
    return address is not None and address.is_loopback


def is_link_local(host: str) -> bool:
    """Vrai pour les adresses de lien local (169.254.0.0/16 et fe80::/10)."""
    address = _address(host)
    if address is None:
        return False
    if isinstance(address, ipaddress.IPv4Address):
        return address in LINK_LOCAL_NETWORK
    return address.is_link_local


def is_private_host(host: str) -> bool:
    """Vrai si l'hote designe le reseau local ou la machine elle-meme.

    Sert a le **dire** dans la fenetre de validation, pas a refuser d'emblee :
    un service d'entreprise legitime vit souvent sur une adresse privee, et une
    mise au point se fait sur la boucle locale. Ce qui compte est que
    l'utilisateur le voie avant de decider.
    """
    if is_loopback(host) or host.endswith(".local"):
        return True
    address = _address(host)
    return address is not None and (address.is_private or address.is_link_local)


def classify(host: str) -> str:
    """Nature de l'hote en un mot, tel qu'il s'affiche dans la fenetre de validation."""
    if is_link_local(host):
        return "lien local"
    if is_loopback(host):
        return "machine locale"
    if is_private_host(host):
        return "reseau local"
    return "internet"


__all__ = [
    "LINK_LOCAL_NETWORK",
    "classify",
    "domain_matches",
    "host_of",
    "is_link_local",
    "is_loopback",
    "is_private_host",
]
