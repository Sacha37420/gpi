"""Orchestration du parc (lot 9) — lancement du pipeline (tâche de groupe, D15)."""
from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from ...Utils.autorized import current_email
from .....models import ThermalParcRun
from .....thermal_balance import jobs, parc
from .....thermal_balance.services import ServiceError
from ._access import module_refusal


@swagger_auto_schema(
    method='post',
    operation_summary="Lance le pipeline du bilan thermique sur tous les bâtiments d'un groupe",
    operation_description=(
        "Écriture, rôle ADMIN (tout le module). Un bâtiment à la fois, en série : étude, environnement, "
        "sélection automatique, configuration mappée, météo, consignes, calcul — erreurs consignées "
        "par bâtiment, sans arrêter le parc. `mode` : « completer » (défaut — chaque étape n'est "
        "faite que si elle manque ou est périmée, une étape existante n'est jamais réécrite, donc "
        "un affinage manuel survit) ou « tout_refaire ». Un seul travail lourd à la fois sur la "
        "plateforme : 409 si une tâche d'étude ou un autre passage tourne. Suivre par "
        "v1/thermalbalanceparcrunget, arrêter par v1/thermalbalanceparcstop."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'mode': openapi.Schema(type=openapi.TYPE_STRING, enum=['completer', 'tout_refaire']),
        },
    ),
    responses={202: openapi.Response('Le passage créé, en attente')},
    tags=['Bilan thermique'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def tb_parc_run(request):
    try:
        group_id = int(request.data.get('group_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'group_id requis (entier)'}, status=status.HTTP_400_BAD_REQUEST)

    refusal = module_refusal(request, group_id)
    if refusal is not None:
        return refusal

    mode = request.data.get('mode') or ThermalParcRun.MODE_COMPLETE
    try:
        run = parc.start_run(group_id, mode, created_by=current_email(request))
    except ServiceError as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_409_CONFLICT)
    except jobs.JobBusy as exc:
        # La tâche occupante n'est détaillée que si elle est de ce groupe : celle
        # d'un autre groupe porterait l'adresse de son auteur.
        busy = exc.job
        same_group = getattr(busy, 'group_id', None) == group_id
        return JsonResponse({
            'error': str(exc),
            'run': parc.describe_run(busy) if same_group and isinstance(busy, ThermalParcRun) else None,
        }, status=status.HTTP_409_CONFLICT)
    return JsonResponse({'ok': True, 'run': parc.describe_run(run)}, status=status.HTTP_202_ACCEPTED)
