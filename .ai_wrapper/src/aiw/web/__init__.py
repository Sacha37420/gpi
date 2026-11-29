"""Recuperation directe d'une URL : le calcul, sans le portail ni le Runtime.

Ce paquet ne connait ni le serveur MCP, ni le portail de validation, ni le
`Runtime`. Il recoit une URL deja verifiee par le controleur et des plafonds, et
rend des octets. C'est ce qui rend verifiable en revue qu'aucune requete ne part
sans etre passee par la politique du controleur : le paquet n'a pas de quoi
ouvrir une fenetre, donc pas de quoi s'en dispenser.

Bibliotheque standard uniquement : cette famille est un socle, pas un extra. Une
passerelle qui ne saurait plus lire une page parce qu'une roue manque n'aurait
pas le comportement qu'on attend d'elle.
"""

from __future__ import annotations

from .client import USER_AGENT, FetchLimits, Response, fetch, filename_for
from .hosts import classify, domain_matches, host_of, is_link_local, is_private_host

__all__ = [
    "USER_AGENT",
    "FetchLimits",
    "Response",
    "classify",
    "domain_matches",
    "fetch",
    "filename_for",
    "host_of",
    "is_link_local",
    "is_private_host",
]
