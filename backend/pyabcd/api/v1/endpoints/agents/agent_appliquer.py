"""
Endpoint : écrit dans le parc les propositions validées de l'agent `import_parc`.

C'est le geste de l'utilisateur, et la seule écriture de cet agent. Les propositions
reviennent du navigateur : `application` les réexamine entièrement, et ce qu'elles
prétendent (`existe`, `refus`, aperçu RNB) n'est pas lu.

**Mêmes droits que l'import de classeur** : appartenance au groupe et rôle GESTIONNAIRE,
vérifiés avant de lire quoi que ce soit du groupe.
"""

from django.http import JsonResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser

from ...agents.application import MAX_PROPOSITIONS, appliquer
from ...agents.parc import DEFINITION
from ...Database.BDD import database
from ...Utils.autorized import autorization, current_email


def _refus(code, statut=status.HTTP_400_BAD_REQUEST):
    return JsonResponse({"error": code}, status=statut)


@extend_schema(
    methods=["POST"],
    tags=["Agents"],
    summary="Écrit dans le parc les propositions validées de l'agent de création de parc",
    description=(
        "Chaque proposition est réexaminée comme si elle était neuve : champs, type des "
        "valeurs, identifiants. Une valeur refusée est rendue dans `refus`, sans être "
        "corrigée. Une proposition en échec n'empêche pas les suivantes. Un site est refusé "
        "s'il existe déjà, et rien n'est créé si le RNB est indisponible. Aucun calcul n'est "
        f"lancé : `batiments_a_recalculer` le permet ensuite. {MAX_PROPOSITIONS} propositions "
        "au plus par appel. Rôle GESTIONNAIRE et appartenance au groupe requis."
    ),
    request={
        "application/json": {
            "type": "object",
            "required": ["agent", "group_id", "propositions"],
            "properties": {
                "agent": {"type": "string", "enum": [DEFINITION.id]},
                "group_id": {"type": "integer"},
                "propositions": {
                    "type": "array",
                    "maxItems": MAX_PROPOSITIONS,
                    "items": {"type": "object"},
                },
            },
        }
    },
    responses={
        200: {
            "type": "object",
            "properties": {
                "resultats": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string", "nullable": True},
                            "statut": {
                                "type": "string",
                                "enum": ["cree", "mis_a_jour", "refuse", "erreur"],
                            },
                            "message": {"type": "string"},
                            "batiments": {"type": "array", "items": {"type": "integer"}},
                            "refus": {"type": "array", "items": {"type": "object"}},
                            "rnb": {"type": "object", "nullable": True},
                        },
                    },
                },
                "batiments_a_recalculer": {"type": "array", "items": {"type": "integer"}},
            },
        },
        400: {"type": "object", "properties": {"error": {"type": "string"}}},
        401: {"type": "object", "properties": {"error": {"type": "string"}}},
        403: {"type": "object", "properties": {"error": {"type": "string"}}},
    },
)
@api_view(["POST"])
@parser_classes([JSONParser])
def agent_appliquer(request):
    email = current_email(request)
    # Une chaîne, même vide : `autorization` prendrait `None` pour une requête.
    A = autorization(email or "")
    if not A.connected():
        return _refus("Utilisateur non autorisé", status.HTTP_401_UNAUTHORIZED)

    donnees = request.data if isinstance(request.data, dict) else {}
    if donnees.get("agent") != DEFINITION.id:
        return _refus("AGENT_INCONNU")
    try:
        group_id = int(donnees.get("group_id"))
    except (TypeError, ValueError):
        return _refus("GROUP_ID_INVALIDE")

    propositions = donnees.get("propositions")
    if not isinstance(propositions, list) or not propositions:
        return _refus("PROPOSITIONS_INVALIDES")
    if len(propositions) > MAX_PROPOSITIONS:
        return _refus("TROP_DE_PROPOSITIONS")

    if not A.group(group_id):
        return _refus("Utilisateur non autorisé", status.HTTP_401_UNAUTHORIZED)
    if not A.gestionnaire():
        return _refus("Accès refusé : rôle GESTIONNAIRE requis", status.HTTP_403_FORBIDDEN)

    groupes = database("usergroup").get_rows_from_attr("id", group_id)
    if not groupes or not groupes[0].get("tablename"):
        return _refus("GROUP_NOT_FOUND")

    return JsonResponse(appliquer(groupes[0], propositions, email), status=status.HTTP_200_OK)
