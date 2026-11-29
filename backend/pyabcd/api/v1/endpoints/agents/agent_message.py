"""
Endpoint : un message à un agent, sa réponse écrite et ses propositions.

**Rien n'est écrit ici.** Les outils lisent ; ce qui changerait quelque chose
revient sous forme de proposition, appliquée ensuite par un geste de l'utilisateur.

**Rien n'est conservé non plus.** Le navigateur porte la conversation : le serveur
n'a ni session à purger, ni historique à protéger.

Un tour peut enchaîner plusieurs appels au modèle et au réseau : le panneau le lance
par `/v1/async/dispatch` quand ce mode est actif.
"""

import json
import logging

from django.http import JsonResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser

from ...agents import boucle, protocole, registre
from ...agents.outils import Tour
from ...albert import AlbertError
from ...albert.catalog import resolve_model
from ...albert.cles import client_pour
from ...Database.BDD import database
from ...Utils.autorized import autorization, current_email

logger = logging.getLogger("pyabcd.agents")

#: Un template complet tient largement dans cette borne ; au-delà, c'est une erreur.
MAX_CONTEXTE = 1_500_000


def _refus(code, statut=status.HTTP_400_BAD_REQUEST):
    return JsonResponse({"error": code}, status=statut)


@extend_schema(
    methods=["POST"],
    tags=["Agents"],
    summary="Envoie un message à un agent latéral",
    description=(
        "L'agent peut appeler ses outils en plusieurs étapes, puis répond par écrit. Il "
        "n'écrit rien : ses changements sont rendus sous forme de propositions à valider."
    ),
    request={
        "application/json": {
            "type": "object",
            "required": ["agent", "group_id", "messages"],
            "properties": {
                "agent": {"type": "string"},
                "group_id": {"type": "integer"},
                "modele": {"type": "string", "nullable": True},
                "messages": {"type": "array", "items": {"type": "object"}},
                "contexte": {"type": "object"},
            },
        }
    },
    responses={
        200: {"type": "object"},
        400: {"type": "object", "properties": {"error": {"type": "string"}}},
        401: {"type": "object", "properties": {"error": {"type": "string"}}},
        403: {"type": "object", "properties": {"error": {"type": "string"}}},
        502: {"type": "object", "properties": {"error": {"type": "string"}}},
    },
)
@api_view(["POST"])
@parser_classes([JSONParser])
def agent_message(request):
    # Testé avant `autorization`, qui n'accepte pas `None` (visiteur sans jeton).
    email = current_email(request)
    if not email:
        return _refus("Utilisateur non autorisé", status.HTTP_401_UNAUTHORIZED)
    A = autorization(email)

    donnees = request.data if isinstance(request.data, dict) else {}
    definition = registre.DEFINITIONS.get(donnees.get("agent"))
    if definition is None:
        return _refus("AGENT_INCONNU")
    try:
        group_id = int(donnees.get("group_id"))
    except (TypeError, ValueError):
        return _refus("GROUP_ID_INVALIDE")

    groupes = database("usergroup").get_rows_from_attr("id", group_id)
    if not groupes:
        return _refus("GROUP_NOT_FOUND")
    if not definition.autorise(A, group_id):
        return _refus("AGENT_NON_AUTORISE", status.HTTP_403_FORBIDDEN)

    messages, erreur = protocole.valider_messages(donnees.get("messages"))
    if erreur:
        return _refus(erreur)

    contexte = donnees.get("contexte")
    if contexte is None:
        contexte = {}
    if not isinstance(contexte, dict):
        return _refus("CONTEXTE_INVALIDE")
    if len(json.dumps(contexte, ensure_ascii=False, default=str)) > MAX_CONTEXTE:
        return _refus("CONTEXTE_TROP_VOLUMINEUX")

    modele_demande = donnees.get("modele") or None
    if modele_demande is not None and not isinstance(modele_demande, str):
        return _refus("MODELE_INVALIDE")

    try:
        with client_pour(email) as client:
            # Résolu une fois : tout le tour emploie le même modèle, et un nom retiré
            # du catalogue échoue ici avec un message clair plutôt qu'en cours de route.
            modele = resolve_model(client, "text", name=modele_demande)
            tour = Tour(
                client=client,
                modele=modele,
                email=email,
                group_id=group_id,
                group_row=groupes[0],
                contexte=contexte,
            )
            resultat = boucle.executer(definition, messages, tour)
            resultat["modele"] = modele
            resultat["usage"] = client.usage.as_dict()
    except AlbertError as exc:
        logger.warning("agent %s : %s", definition.id, exc.code)
        return JsonResponse(exc.as_payload(), status=exc.http_status)

    return JsonResponse(resultat, status=status.HTTP_200_OK)
