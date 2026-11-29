"""Orchestration du parc (lot 9) — état et rapport d'un passage."""
from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.http import JsonResponse
from .....models import ThermalParcRun
from .....thermal_balance import parc
from ._access import module_refusal


@swagger_auto_schema(
    method='get',
    operation_summary="État et rapport du dernier passage de pipeline d'un groupe",
    operation_description=(
        "Lecture seule, rôle ADMIN (tout le module) et membre du groupe. Rend le passage désigné par `run_id`, ou le "
        "plus récent du groupe. Le rapport est écrit au fil de l'eau, bâtiment par bâtiment : il se "
        "lit pendant que le passage tourne. Un passage muet depuis 30 minutes est rendu en erreur, "
        "comme une tâche d'étude."
    ),
    manual_parameters=[
        openapi.Parameter('group_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
        openapi.Parameter('run_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=False),
    ],
    responses={200: openapi.Response("Le passage, ou run: null")},
    tags=['Bilan thermique'],
)
@api_view(['GET'])
def tb_parc_run_get(request):
    try:
        group_id = int(request.GET.get('group_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'group_id requis (entier)'}, status=status.HTTP_400_BAD_REQUEST)

    refusal = module_refusal(request, group_id)
    if refusal is not None:
        return refusal

    runs = ThermalParcRun.objects.filter(group_id=group_id)
    run_id = request.GET.get('run_id')
    if run_id is not None:
        try:
            runs = runs.filter(pk=int(run_id))
        except (TypeError, ValueError):
            return JsonResponse({'error': 'run_id invalide'}, status=status.HTTP_400_BAD_REQUEST)
    return JsonResponse({'ok': True, 'run': parc.describe_run(runs.first())}, status=status.HTTP_200_OK)
