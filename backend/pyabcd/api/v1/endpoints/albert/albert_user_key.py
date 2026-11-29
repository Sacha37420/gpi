"""
La clé d'API Albert personnelle : est-elle permise, et celle-ci est-elle bonne ?

**Le serveur ne conserve aucune clé.** Elle reste dans le navigateur de l'utilisateur,
qui la joint à ses requêtes d'IA dans l'en-tête `X-Albert-Key` (`pyabcd.cle_albert`).

`GET` dit si les clés personnelles sont permises. `POST` fait vérifier par Albert la
clé jointe à la requête, avant que le navigateur ne la retienne : elle remplacera celle
de l'application pour tous les appels de l'utilisateur, sans repli si elle échoue.
Trois issues sont distinguées, car la suite à donner diffère : la clé est refusée
(`400 CLE_REFUSEE`, à corriger), elle n'a pas la forme d'une clé (`400 CLE_INVALIDE`,
à recopier), ou Albert n'a pas pu répondre (`502 ALBERT_INJOIGNABLE`, à retenter).

**La clé ne figure dans aucune réponse ni aucun journal.** Le `except Exception` de la
vérification y contribue : sans lui, une erreur imprévue laisserait Django afficher, en
mode `DEBUG`, les variables locales de la pile, et donc la clé.
"""

import logging

from django.http import JsonResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view

from .....cle_albert import autorisee, cle_de_la_requete
from ...albert import AlbertDisabled, AlbertError, AlbertNotConfigured, cles
from ...Utils.autorized import current_email

logger = logging.getLogger("pyabcd.albert")

_ETAT = {
    "type": "object",
    "properties": {
        "autorisee": {"type": "boolean", "description": "ALBERT_ALLOW_USER_KEY"},
    },
}
_ERREUR = {
    "type": "object",
    "properties": {"error": {"type": "string"}, "detail": {"type": "string"}},
}


@extend_schema(
    methods=["GET"],
    tags=["Albert"],
    summary="Les clés Albert personnelles sont-elles permises ?",
    responses={200: _ETAT, 401: _ERREUR},
)
@extend_schema(
    methods=["POST"],
    tags=["Albert"],
    summary="Fait vérifier par Albert la clé jointe à la requête, sans la conserver",
    description=(
        "La clé arrive dans l'en-tête `X-Albert-Key`. Refus : `400 CLE_INVALIDE` (absente "
        "ou mal formée), `400 CLE_REFUSEE` (Albert, voir `motif`), "
        "`403 CLE_PERSONNELLE_DESACTIVEE` (`ALBERT_ALLOW_USER_KEY`), "
        "`502 ALBERT_INJOIGNABLE` (vérification impossible, voir `cause`)."
    ),
    request=None,
    responses={200: _ETAT, 400: _ERREUR, 401: _ERREUR, 403: _ERREUR, 502: _ERREUR},
)
@api_view(["GET", "POST"])
def albert_user_key(request):
    email = current_email(request)
    if not email:
        return JsonResponse({"error": "Utilisateur non autorisé"},
                            status=status.HTTP_401_UNAUTHORIZED)

    if request.method == "POST":
        return _verifier(email)
    return JsonResponse({"autorisee": autorisee()}, status=status.HTTP_200_OK)


def _verifier(email):
    if not autorisee():
        return JsonResponse(
            {
                "error": "CLE_PERSONNELLE_DESACTIVEE",
                "detail": "L'administrateur a désactivé les clés Albert personnelles.",
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    try:
        cles.verifier_cle(cle_de_la_requete(), email=email)
        return JsonResponse({"autorisee": True}, status=status.HTTP_200_OK)
    except cles.CleMalFormee as exc:
        return JsonResponse({"error": "CLE_INVALIDE", "detail": str(exc)},
                            status=status.HTTP_400_BAD_REQUEST)
    except cles.CleRefusee as exc:
        logger.info("albert cle personnelle refusee email=%s motif=%s", email, exc.motif)
        return JsonResponse({"error": "CLE_REFUSEE", "motif": exc.motif, "detail": exc.detail},
                            status=status.HTTP_400_BAD_REQUEST)
    except (AlbertDisabled, AlbertNotConfigured) as exc:
        return JsonResponse(exc.as_payload(), status=exc.http_status)
    except AlbertError as exc:
        # Une panne ne dit rien de la clé : on ne la déclare ni bonne ni mauvaise.
        logger.warning("albert cle personnelle non verifiee email=%s cause=%s", email, exc.code)
        return JsonResponse(
            {
                "error": "ALBERT_INJOIGNABLE",
                "cause": exc.code,
                "detail": "Albert n'a pas pu vérifier cette clé : elle n'a pas été "
                          "retenue. Réessayez dans quelques instants.",
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )
    except Exception as exc:  # voir l'en-tête du module : seul le type est journalisé
        logger.error("albert cle personnelle : verification en echec (%s)", type(exc).__name__)
        return JsonResponse({"error": "CLE_NON_VERIFIEE"},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)
