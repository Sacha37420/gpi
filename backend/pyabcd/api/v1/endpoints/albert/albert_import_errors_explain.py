"""
Analyse par Albert d'un lot d'erreurs d'import : groupées par cause, ordonnées.

**Pourquoi les erreurs arrivent dans la requête.** Aucune des cinq surfaces
d'ingestion ne mémorise ses échecs : `/v1/calculationadd` répond une chaîne et
s'arrête au premier, `/v1/bataddxlsx` et `/v1/batprocessall` rendent une liste
de chaînes dans leur réponse, l'import de relevés les met dans ses
`warnings`, et les formulaires hors ligne échouent côté navigateur. Le seul
endroit où le lot existe, c'est l'écran de l'utilisateur. Le faire revenir ici
est donc le choix qui n'exige pas de table nouvelle ni de réécriture des cinq
imports.

**Ce que cela implique, et ce que cela n'implique pas.** Le texte soumis vient
du client : il n'est donc pas une source de vérité, et rien ici ne l'écrit
nulle part. La seule dépense est l'appel d'inférence, imputé au groupe de
l'appelant, borné par `diagnostic.imports.MAX_ERREURS`. La sortie du modèle ne
peut désigner que des erreurs **du lot soumis** (par indice, borné au schéma),
donc elle ne peut parler de rien d'autre que ce que l'utilisateur a sous les
yeux.

**Rôle CONTRIBUTEUR.** C'est la garde de celui qui a pu lancer l'import — un
ANALYSTE ne voit pas ces erreurs, un CONTRIBUTEUR les provoque. Rien n'est
écrit : `WriteGuard` n'intervient pas.

**Le `hint` ne se mélange pas avec la sortie du modèle.** La réponse porte
`erreurs` (les erreurs normalisées, avec leur `hint` verbatim) et, dans chaque
groupe, `hints_humains` — ce que l'affichage doit montrer comme venant de
l'équipe technique, distinct du `geste` proposé par le modèle.
"""

import logging

from django.http import JsonResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser

from ...albert import AlbertError
from ...albert.cles import client_pour
from ...diagnostic import imports
from ...Utils.autorized import autorization, current_email

logger = logging.getLogger("pyabcd.albert")


@extend_schema(
    methods=["POST"],
    tags=["Albert"],
    summary="Groupe par cause un lot d'erreurs d'import et dit par où commencer",
    description=(
        "Reçoit les erreurs telles qu'un import vient de les rendre, les regroupe par "
        "cause, ordonne les groupes et traduit chaque message en geste à faire dans le "
        "fichier. Les erreurs sont désignées par leur indice dans le lot soumis : une "
        "erreur citée hors du lot est impossible. Aucun fichier n'est corrigé, rien "
        "n'est écrit. Rôle CONTRIBUTEUR requis."
    ),
    request={
        "application/json": {
            "type": "object",
            "required": ["group_id", "surface", "erreurs"],
            "properties": {
                "group_id": {"type": "integer"},
                "surface": {"type": "string", "enum": sorted(imports.SURFACES)},
                "erreurs": {
                    "type": "array",
                    "description": (
                        "Chaînes libres, ou objets {message, feuille, cellule, formule, "
                        "hint} pour la surface METHODE_CALCUL dont les erreurs sont "
                        "structurées (cf. `error_details` de /v1/calculationadd)"
                    ),
                    "items": {},
                },
            },
        }
    },
    responses={
        200: {
            "type": "object",
            "properties": {
                "surface": {"type": "string"},
                "analyse": {
                    "type": "object",
                    "properties": {
                        "appel_effectue": {"type": "boolean"},
                        "erreur": {"type": "string"},
                        "resume": {"type": "string"},
                        "groupes": {
                            "type": "array",
                            "description": "cause, geste, priorite, erreurs (indices), hints_humains",
                        },
                        "erreurs": {"type": "array", "description": "Erreurs normalisées, hint verbatim"},
                        "rejets": {"type": "array"},
                        "avertissements": {"type": "array", "items": {"type": "string"}},
                        "decomptes": {"type": "object"},
                    },
                },
                "usage": {"type": "object"},
            },
        },
        400: {"type": "object", "properties": {"error": {"type": "string"}}},
        401: {"type": "object", "properties": {"error": {"type": "string"}}},
        403: {"type": "object", "properties": {"error": {"type": "string"}}},
        502: {"type": "object", "properties": {"error": {"type": "string"}}},
    },
)
@api_view(["POST"])
@parser_classes([JSONParser])
def explain_import_errors(request):
    try:
        group_id = int(request.data.get("group_id"))
    except (TypeError, ValueError):
        return JsonResponse({"error": "Paramètre group_id manquant ou invalide"},
                            status=status.HTTP_400_BAD_REQUEST)

    surface = request.data.get("surface")
    if surface not in imports.SURFACES:
        return JsonResponse(
            {"error": "Paramètre surface manquant ou inconnu",
             "surfaces": sorted(imports.SURFACES)},
            status=status.HTTP_400_BAD_REQUEST,
        )

    erreurs = request.data.get("erreurs")
    if not isinstance(erreurs, list) or not erreurs:
        return JsonResponse({"error": "Paramètre erreurs : liste non vide attendue"},
                            status=status.HTTP_400_BAD_REQUEST)

    A = autorization(current_email(request))
    if not A.group(group_id):
        return JsonResponse({"error": "Utilisateur non autorisé"},
                            status=status.HTTP_401_UNAUTHORIZED)
    # Ces erreurs sont celles d'un import : la garde est celle de l'import.
    if not A.contributeur():
        return JsonResponse({"error": "Accès refusé : rôle CONTRIBUTEUR requis"},
                            status=status.HTTP_403_FORBIDDEN)

    try:
        with client_pour(A.email) as client:
            analyse, _usage = imports.analyser(client, erreurs, surface=surface)
            consommation = client.usage.as_dict()
    except AlbertError as exc:
        logger.warning("analyse des erreurs d'import : %s", exc.code)
        return JsonResponse(exc.as_payload(), status=exc.http_status)

    return JsonResponse(
        {"surface": surface, "analyse": analyse, "usage": consommation},
        status=status.HTTP_200_OK,
    )
