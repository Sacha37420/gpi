from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.http import JsonResponse
from .....models import ThermalJob
from .....thermal_balance import jobs
from ._access import module_refusal


@swagger_auto_schema(
    method='get',
    operation_summary="État d'une tâche du module Bilan thermique",
    operation_description=(
        "Lecture seule, rôle ADMIN (tout le module) et membre du groupe de l'étude. Une tâche muette depuis "
        "30 minutes est rendue en erreur (to_do § 4.3). 404 si la tâche n'existe plus — "
        "notamment quand son étude a été supprimée."
    ),
    manual_parameters=[
        openapi.Parameter('job_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
    ],
    responses={200: openapi.Response('La tâche')},
    tags=['Bilan thermique'],
)
@api_view(['GET'])
def tb_job_get(request):
    try:
        job_id = int(request.GET.get('job_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'job_id requis (entier)'}, status=status.HTTP_400_BAD_REQUEST)
    job = ThermalJob.objects.select_related('study').filter(pk=job_id).first()
    if job is None:
        return JsonResponse({'error': "Tâche introuvable (son étude a pu être supprimée)."},
                            status=status.HTTP_404_NOT_FOUND)
    refusal = module_refusal(request, job.study.group_id)
    if refusal is not None:
        return refusal
    return JsonResponse({'ok': True, 'job': jobs.describe(job)}, status=status.HTTP_200_OK)
