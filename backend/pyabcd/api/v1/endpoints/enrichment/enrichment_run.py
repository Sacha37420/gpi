"""
Lancement d'un parcours d'enrichissement — un seul point d'entrée.

Remplace la boucle du frontend, qui faisait un appel backend par bâtiment et
par champ. Ici le navigateur lance, suit une progression, et lit un rapport.

**Rôle GESTIONNAIRE**, et non CONTRIBUTEUR : un parcours agit sur tout le parc
d'un coup, crée des lignes de bâtiment et écrit des valeurs sur des centaines
d'entités. C'est la même catégorie que l'import de bâtiments ou l'application
d'une carte, pas celle de la saisie d'un champ — voir la hiérarchie des rôles
dans `Utils/autorized.py`.

**À lancer par `/v1/async/dispatch`.** Un parcours sur un parc entier dure des
minutes : tenu dans une requête synchrone, il occupe un worker gunicorn tout
ce temps, et l'API tourne en instance unique. L'endpoint reste appelable
directement pour un essai sur un petit groupe.
"""

import logging

from django.http import JsonResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view

from ...enrichment.orchestrator import SCENARIO_PARC, SCENARIO_SITES, executer
from ...Utils.autorized import autorization, current_email

logger = logging.getLogger("pyabcd.enrichment")


@extend_schema(
    methods=["POST"],
    tags=["Enrichissement"],
    summary="Lance un parcours d'enrichissement sur tout un groupe",
    description=(
        "Deux parcours. `parc` : le parc est déjà découpé en bâtiments — "
        "géolocalisation des bâtiments sans coordonnées, puis récupération des "
        "données BDNB et DPE avec leur fiabilité d'appariement, puis "
        "pré-complétion. `sites` : le même, précédé d'une découverte RNB des "
        "bâtiments de chaque site.\n\n"
        "Seules les phases Adresse et RNB écrivent directement (coordonnées et "
        "lignes de bâtiment) ; toute valeur d'input passe par `WriteGuard`, qui "
        "refuse un champ inconnu, un indicateur calculé, un identifiant du "
        "triplet, une valeur non conforme au type du champ, et n'écrase jamais "
        "une saisie humaine.\n\n"
        "Rôle GESTIONNAIRE requis. À soumettre par `/v1/async/dispatch` sur un "
        "parc de taille réelle."
    ),
    request={
        "application/json": {
            "type": "object",
            "required": ["group_id"],
            "properties": {
                "group_id": {"type": "integer"},
                "scenario": {
                    "type": "string",
                    "enum": [SCENARIO_PARC, SCENARIO_SITES],
                    "description": f"Défaut : {SCENARIO_PARC}",
                },
                "avec_prefill": {
                    "type": "boolean",
                    "description": (
                        "Lance la phase de pré-complétion par Albert (défaut : vrai). "
                        "À faux, le parcours se limite à la géolocalisation et au "
                        "constat des données de référence — utile pour mesurer les "
                        "appariements avant de dépenser du budget d'inférence."
                    ),
                },
            },
        }
    },
    responses={
        200: {
            "type": "object",
            "properties": {
                "phases": {"type": "object", "description": "Compteurs par phase"},
                "pannes": {"type": "object", "description": "Échecs d'appel, par source et par code"},
                "appariements": {"type": "object", "description": "Répartition des fiabilités par source"},
                "usage": {"type": "object", "description": "Jetons, coût et empreinte Albert"},
                "messages": {"type": "array", "items": {"type": "string"}},
                "propositions": {
                    "type": "object",
                    "description": (
                        "Valeurs **prouvées mais non écrites** : appariement de fiabilité "
                        "moyenne, ou arbitrage indécidable. `par_champ` les groupe par champ "
                        "et par source avec dix exemples — la seule forme de relecture "
                        "praticable sur un parc entier. `total` compte tout, `detail` est borné."
                    ),
                },
                "rejets": {
                    "type": "object",
                    "description": (
                        "Valeurs écartées **avec leur motif** : citation introuvable, valeur "
                        "déduite, hors liste fermée, source non reconnue. `par_motif` les "
                        "compte. Un rejet n'est pas une absence de donnée."
                    ),
                },
            },
        },
        400: {"type": "object", "properties": {"error": {"type": "string"}}},
        401: {"type": "object", "properties": {"error": {"type": "string"}}},
        403: {"type": "object", "properties": {"error": {"type": "string"}}},
    },
)
@api_view(["POST"])
def enrichment_run(request):
    donnees = request.data if hasattr(request, "data") else request.POST
    group_id = donnees.get("group_id")
    scenario = (donnees.get("scenario") or SCENARIO_PARC).strip().lower()
    avec_prefill = str(donnees.get("avec_prefill", "true")).lower() not in ("false", "0", "no")

    if not group_id:
        return JsonResponse({"error": "MISSING_PARAMETERS"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        group_id = int(group_id)
    except (ValueError, TypeError):
        return JsonResponse({"error": "INVALID_GROUP_ID_FORMAT"}, status=status.HTTP_400_BAD_REQUEST)
    if scenario not in (SCENARIO_PARC, SCENARIO_SITES):
        return JsonResponse({"error": "SCENARIO_INCONNU"}, status=status.HTTP_400_BAD_REQUEST)

    email = current_email(request)
    A = autorization(email)
    if not A.group(group_id):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)
    # Opération sur tout le parc : création de lignes et écriture en masse.
    if not A.gestionnaire():
        return JsonResponse({"error": "Accès refusé : rôle GESTIONNAIRE requis"},
                            status=status.HTTP_403_FORBIDDEN)

    progression = {"value": 0, "text": ""}
    # Albert coupé ou sans clé est traité **dans** la phase D, qui le dit dans
    # le rapport et laisse les phases précédentes acquises. Il n'y a donc rien
    # à rattraper ici : une reprise à ce niveau relancerait `executer`, et la
    # phase A recréerait par-dessus les lignes de bâtiment qu'elle vient de
    # créer.
    try:
        rapport = executer(
            group_id, scenario,
            user_email=email,
            avec_prefill=avec_prefill,
            progression=progression,
        )
    except ValueError as exc:
        return JsonResponse({"error": "GROUPE_INVALIDE", "detail": str(exc)},
                            status=status.HTTP_400_BAD_REQUEST)

    return JsonResponse(rapport.as_dict(), status=status.HTTP_200_OK)
