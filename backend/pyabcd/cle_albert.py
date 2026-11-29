"""
La clé d'API Albert d'un utilisateur, le temps d'une requête.

Par défaut, les appels à Albert passent par la clé de la plateforme
(`ALBERT_API_KEY`). Un utilisateur peut employer la sienne : elle vit dans **son
navigateur**, qui la joint à ses requêtes d'IA dans l'en-tête `X-Albert-Key`.

**Le serveur ne la conserve jamais** : ni base, ni cache, ni fichier, ni journal.
Elle n'existe qu'en mémoire, le temps de la requête qui l'apporte. Une tâche de fond
(`/v1/async/dispatch`) la garde de même jusqu'à son appel en boucle locale, comme
elle y garde le jeton de connexion.

Ce middleware est le seul à lire l'en-tête. Il le retire de la requête dès l'entrée,
pour qu'une page d'erreur, un journal ou une vue ne puisse pas le recopier, et place
la clé dans une variable de contexte que lit `albert.cles.client_pour`. Une variable
de contexte ne suit pas dans un autre fil : `AlbertClient.jumeau` y pourvoit.

Ce module n'importe rien de `pyabcd.api` au chargement : Django lit les middlewares
au démarrage, et ce paquet entraînerait tous les endpoints.
"""

import re
from contextlib import contextmanager
from contextvars import ContextVar

from django.conf import settings
from django.http import JsonResponse

ENTETE_CLE = "X-Albert-Key"
_ENTETE_META = "HTTP_X_ALBERT_KEY"

#: Forme d'un jeton `Bearer` (RFC 6750). Une clé qui s'en écarte est refusée avant
#: d'atteindre un en-tête sortant : `requests` recopierait la valeur fautive dans son
#: message d'erreur, et ce message finit dans la trace.
FORMAT_CLE = re.compile(r"[A-Za-z0-9._~+/-]+=*")

LONGUEUR_MIN = 16
LONGUEUR_MAX = 4096

_cle_courante = ContextVar("cle_albert", default=None)


def autorisee():
    """Les clés personnelles sont-elles permises sur cette plateforme ?"""
    return bool(getattr(settings, "ALBERT_ALLOW_USER_KEY", True))


def forme_valide(cle):
    """Ce texte peut-il être une clé ? Albert seul dira si elle est bonne."""
    return (isinstance(cle, str)
            and LONGUEUR_MIN <= len(cle) <= LONGUEUR_MAX
            and FORMAT_CLE.fullmatch(cle) is not None)


def cle_de_la_requete():
    """La clé apportée par la requête en cours, ou `None` : celle de l'application servira."""
    return _cle_courante.get() if autorisee() else None


@contextmanager
def cle_pour_la_requete(cle):
    """Rend `cle` disponible le temps du bloc, puis l'oublie, même en cas d'erreur."""
    jeton = _cle_courante.set(cle)
    try:
        yield
    finally:
        _cle_courante.reset(jeton)


def _refus_cle_mal_formee():
    # Importé ici : voir l'en-tête du module.
    from .api.v1.albert.errors import AlbertAuthError

    erreur = AlbertAuthError(user_key=True)
    return JsonResponse(erreur.as_payload(), status=erreur.http_status)


class CleAlbertMiddleware:
    """Sort la clé de la requête et la tient à disposition le temps de son traitement.

    Placé juste après `CorsMiddleware` : un refus doit garder ses en-têtes CORS pour
    que le navigateur le laisse lire, et tout le reste de la chaîne doit trouver une
    requête déjà sans clé.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        cle = (request.META.pop(_ENTETE_META, None) or "").strip()
        # `CorsMiddleware` a lu les en-têtes : `request.headers` les garde en cache.
        request.__dict__.pop("headers", None)

        if not cle or not autorisee():
            return self.get_response(request)
        if not forme_valide(cle):
            return _refus_cle_mal_formee()
        with cle_pour_la_requete(cle):
            return self.get_response(request)
