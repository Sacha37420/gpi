from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.http import JsonResponse
from .....models import ThermalBuilding, ThermalEnvironment, ThermalJob
from .....thermal_balance import jobs, services
from ._access import study_for_request


@swagger_auto_schema(
    method='get',
    operation_summary="Scène 3D d'une étude : objets, compte rendu, sélection proposée, bâtiment retenu",
    operation_description=(
        "Lecture seule, rôle ADMIN (tout le module) et membre du groupe. `environment` vaut null tant qu'aucune "
        "génération n'a abouti ; `job` est la dernière tâche de génération de l'étude, pour "
        "reprendre le suivi après une navigation. `environment.id` est l'id de l'étude."
    ),
    manual_parameters=[
        openapi.Parameter('study_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
    ],
    responses={200: openapi.Response("L'environnement, le bâtiment étudié et la dernière tâche")},
    tags=['Bilan thermique'],
)
@api_view(['GET'])
def tb_environment_get(request):
    study, error = study_for_request(request, request.GET.get('study_id'))
    if error:
        return error
    env = ThermalEnvironment.objects.filter(study=study).first()
    # Sans l'ombrage, que le calcul enregistre (lot 6, ~1,7 Mo) et que la page n'affiche pas.
    building = ThermalBuilding.objects.defer('sun_visibility').filter(study=study).first()
    job = ThermalJob.objects.filter(study=study, kind=services.JOB_KIND_ENVIRONMENT).order_by('-created_at').first()
    return JsonResponse({
        'ok': True,
        'study_id': study.pk,
        'environment': services.describe_environment(study, env) if env is not None else None,
        'building': services.describe_building(building),
        'job': jobs.describe(job) if job is not None else None,
        'radius_bounds': [services.RADIUS_MIN_M, services.RADIUS_MAX_M],
    }, status=status.HTTP_200_OK)
