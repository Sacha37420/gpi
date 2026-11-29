"""
Endpoint : les agents proposés sur une page, et l'état d'Albert pour cet utilisateur.

Le panneau n'appelle jamais Albert à l'aveugle : il sait d'ici quelle clé sera
employée, quels modèles elle voit, et pourquoi l'envoi serait impossible. Albert
indisponible n'est donc pas une erreur de cet endpoint, c'est une information.
"""

from django.http import JsonResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view

from ...agents import registre
from ...albert import AlbertDisabled, AlbertError, AlbertModelNotFound, AlbertNotConfigured, catalog
from ...albert.cles import client_pour
from ...Utils.autorized import autorization, current_email


def etat_albert(email):
    """Disponibilité, clé employée et modèles de génération visibles par cette clé."""
    etat = {"disponible": False, "raison": None, "cle": None, "modeles": [], "modele_defaut": None}
    try:
        client = client_pour(email)
    except (AlbertDisabled, AlbertNotConfigured) as exc:
        etat["raison"] = exc.code
        return etat

    try:
        with client:
            etat["cle"] = "personnelle" if client.cle_personnelle else "application"
            modeles = catalog.ordonner(catalog.models_for_role(client, "text"))
            etat["modeles"] = [
                {"id": modele["id"], "contexte": modele.get("max_context_length")}
                for modele in modeles
            ]
            etat["disponible"] = bool(modeles)
            if not modeles:
                etat["raison"] = AlbertModelNotFound.code
                return etat
            try:
                etat["modele_defaut"] = catalog.resolve_model(client, "text")
            except AlbertModelNotFound:
                # Modèle épinglé retiré du catalogue : l'utilisateur peut en choisir un autre.
                etat["modele_defaut"] = None
    except AlbertError as exc:
        etat["disponible"] = False
        etat["raison"] = exc.code
    return etat


@extend_schema(
    methods=["GET"],
    tags=["Agents"],
    summary="Agents disponibles sur une page, clé et modèles Albert de l'utilisateur",
    responses={
        200: {"type": "object"},
        400: {"type": "object", "properties": {"error": {"type": "string"}}},
        401: {"type": "object", "properties": {"error": {"type": "string"}}},
    },
)
@api_view(["GET"])
def agent_catalogue(request):
    # Testé avant `autorization`, qui n'accepte pas `None` (visiteur sans jeton).
    email = current_email(request)
    if not email:
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)
    A = autorization(email)

    page = request.GET.get("page")
    if page not in registre.PAGES:
        return JsonResponse({"error": "PAGE_INCONNUE"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        group_id = int(request.GET.get("group_id"))
    except (TypeError, ValueError):
        return JsonResponse({"error": "GROUP_ID_INVALIDE"}, status=status.HTTP_400_BAD_REQUEST)

    agents = [
        {
            "id": definition.id,
            "titre": definition.titre,
            "description": definition.description,
            "exemples": list(definition.exemples),
            "page": definition.page,
        }
        for definition in registre.agents_pour(page, A, group_id)
    ]
    return JsonResponse({"agents": agents, "albert": etat_albert(email)}, status=status.HTTP_200_OK)
