"""
État de l'intégration Albert — le premier endpoint à appeler, et le seul qui
n'exige aucun modèle.

Il répond à quatre questions qu'on se pose dans cet ordre quand rien ne
marche : la bascule est-elle levée, une clé est-elle posée, Albert est-il
joignable, et **quels modèles cette clé voit-elle réellement**. La dernière
est celle qui coûte le plus cher à ignorer : les identifiants de modèles
d'Albert dépendent de la clé et changent sans préavis, et c'est ici qu'on
relève les noms à épingler dans `ALBERT_MODEL_*`.

La clé examinée est celle qu'emploieraient les appels de l'utilisateur : la
sienne si son navigateur la joint à la requête, sinon celle de l'application.
`cle` dit laquelle.

Deux niveaux de détail, délibérément. Tout utilisateur connecté a besoin de
savoir si la fonctionnalité est disponible — c'est ce qui pilote l'affichage
d'un bouton. Le budget restant, les plafonds de la clé et le coût des modèles
relèvent de l'exploitation de la plateforme : réservés au rôle ADMIN.
"""

import logging

from django.conf import settings
from django.http import JsonResponse
from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework import status
from rest_framework.decorators import api_view

from ...Utils.autorized import autorization, current_email
from ...albert import AlbertDisabled, AlbertError, AlbertNotConfigured
from ...albert.catalog import ROLES, list_models
from ...albert.cles import client_pour

logger = logging.getLogger("pyabcd.albert")


@extend_schema(
    methods=["GET"],
    tags=["Albert"],
    summary="État de l'intégration Albert (DINUM)",
    description=(
        "Bascule, présence d'une clé, joignabilité de la plateforme et catalogue "
        "des modèles visibles par la clé, regroupés par rôle fonctionnel. "
        "Les champs `budget`, `limits` et le coût des modèles ne sont rendus "
        "qu'au rôle ADMIN."
    ),
    responses={
        200: {
            "type": "object",
            "properties": {
                "enabled": {"type": "boolean", "description": "ALBERT_ENABLED"},
                "configured": {
                    "type": "boolean",
                    "description": "Une clé est utilisable : celle du serveur, ou celle de l'utilisateur",
                },
                "cle": {
                    "type": "string",
                    "nullable": True,
                    "enum": ["personnelle", "application", None],
                    "description": "Clé qu'emploient les appels de cet utilisateur ; null s'il n'y en a aucune",
                },
                "reachable": {"type": "boolean", "description": "/health a répondu"},
                "base_url": {"type": "string"},
                "models": {
                    "type": "object",
                    "description": "Modèles par rôle (text, vision, ocr, embeddings, rerank, audio)",
                },
                "pinned": {
                    "type": "object",
                    "description": "Modèles épinglés par la configuration, par rôle",
                },
                "account": {
                    "type": "object",
                    "description": "ADMIN uniquement : budget restant, plafonds, permissions",
                },
                "error": {"type": "string", "description": "Code d'erreur si l'état n'a pu être établi"},
            },
        },
        401: {"type": "object", "properties": {"error": {"type": "string"}}},
    },
    examples=[
        OpenApiExample(
            "Intégration coupée",
            value={"enabled": False, "configured": False, "cle": None, "reachable": False, "models": {}},
            response_only=True,
        )
    ],
)
@api_view(["GET"])
def albert_status(request):
    A = autorization(current_email(request))
    if not A.connected():
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)

    est_admin = A.admin()
    reponse = {
        "enabled": bool(getattr(settings, "ALBERT_ENABLED", False)),
        "configured": bool(getattr(settings, "ALBERT_API_KEY", "")),
        "cle": None,
        "reachable": False,
        "base_url": getattr(settings, "ALBERT_BASE_URL", ""),
        "models": {},
        "pinned": {
            role: getattr(settings, f"ALBERT_MODEL_{role.upper()}", "") or None
            for role in ROLES
        },
    }

    try:
        client = client_pour(A.email)
    except (AlbertDisabled, AlbertNotConfigured) as exc:
        # Albert coupé ou sans clé n'est pas une panne : c'est l'état voulu d'une
        # plateforme où il n'est pas (encore) ouvert. On répond 200 avec le motif,
        # pour que le front désactive un bouton au lieu d'afficher une erreur à
        # l'utilisateur.
        reponse["error"] = exc.code
        return JsonResponse(reponse, status=status.HTTP_200_OK)

    reponse["configured"] = True
    reponse["cle"] = "personnelle" if client.cle_personnelle else "application"

    try:
        with client:
            try:
                client.ping()
                reponse["reachable"] = True
            except AlbertError as exc:
                reponse["error"] = exc.code
                return JsonResponse(reponse, status=status.HTTP_200_OK)

            modeles = list_models(client)
            par_role = {role: [] for role in ROLES}
            type_vers_role = {type_albert: role for role, type_albert in ROLES.items()}
            for modele in modeles:
                role = type_vers_role.get(modele.get("type"))
                if role is None:
                    continue
                fiche = {
                    "id": modele.get("id"),
                    "aliases": modele.get("aliases") or [],
                    "max_context_length": modele.get("max_context_length"),
                }
                if est_admin:
                    fiche["costs"] = modele.get("costs") or {}
                    fiche["owned_by"] = modele.get("owned_by")
                par_role[role].append(fiche)
            reponse["models"] = par_role

            if est_admin:
                try:
                    moi = client.whoami()
                    reponse["account"] = {
                        "email": moi.get("email"),
                        "organization_id": moi.get("organization_id"),
                        "budget": moi.get("budget"),
                        "permissions": moi.get("permissions") or [],
                        "limits": moi.get("limits") or [],
                        "expires": moi.get("expires"),
                    }
                except AlbertError as exc:
                    # Le catalogue a répondu : l'essentiel est établi, et
                    # l'absence de /v1/me ne doit pas l'effacer.
                    reponse["account"] = {"error": exc.code}
    except AlbertError as exc:
        logger.warning("albert status erreur=%s detail=%s", exc.code, exc.detail)
        reponse["error"] = exc.code

    return JsonResponse(reponse, status=status.HTTP_200_OK)
