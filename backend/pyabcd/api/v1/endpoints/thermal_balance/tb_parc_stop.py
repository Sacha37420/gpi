"""Orchestration du parc (lot 9) — demande d'arrêt du passage en cours."""
from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from .....thermal_balance import parc
from ._access import module_refusal


@swagger_auto_schema(
    method='post',
    operation_summary="Demande l'arrêt du passage de pipeline en cours sur un groupe",
    operation_description=(
        "Écriture, rôle ADMIN (tout le module). Le passage s'arrête à la fin du bâtiment en cours — jamais au "
        "milieu d'une étape, qui laisserait une étude à moitié écrite. Les bâtiments non traités sont "
        "consignés tels quels au rapport. 404 si aucun passage de ce groupe n'est actif."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id'],
        properties={'group_id': openapi.Schema(type=openapi.TYPE_INTEGER)},
    ),
    responses={200: openapi.Response("Le passage, arrêt demandé")},
    tags=['Bilan thermique'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def tb_parc_stop(request):
    try:
        group_id = int(request.data.get('group_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'group_id requis (entier)'}, status=status.HTTP_400_BAD_REQUEST)

    refusal = module_refusal(request, group_id)
    if refusal is not None:
        return refusal

    run = parc.request_stop(group_id)
    if run is None:
        return JsonResponse({'error': "Aucun passage de pipeline actif pour ce groupe."},
                            status=status.HTTP_404_NOT_FOUND)
    return JsonResponse({'ok': True, 'run': parc.describe_run(run)}, status=status.HTTP_200_OK)
