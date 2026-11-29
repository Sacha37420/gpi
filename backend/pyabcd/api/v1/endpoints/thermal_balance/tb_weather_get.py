from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.http import JsonResponse
from .....models import ThermalJob, ThermalWeather
from .....thermal_balance import jobs, weather
from ._access import study_for_request


@swagger_auto_schema(
    method='get',
    operation_summary="Météo d'une étude : source, résumé, températures journalières, consignes",
    operation_description=(
        "Lecture seule, rôle ADMIN (tout le module) et membre du groupe. Ne renvoie jamais la série horaire : "
        "seulement son résumé et les températures journalières (minimum, moyenne, maximum) qui "
        "servent à la courbe. `frame` dit si la série vaut encore pour le repère actuel de "
        "l'étude. `job` est la dernière tâche de récupération, pour reprendre le suivi après une "
        "navigation."
    ),
    manual_parameters=[
        openapi.Parameter('study_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
    ],
    responses={200: openapi.Response('La météo, la dernière tâche et les bornes de saisie')},
    tags=['Bilan thermique'],
)
@api_view(['GET'])
def tb_weather_get(request):
    study, error = study_for_request(request, request.GET.get('study_id'))
    if error:
        return error
    row = ThermalWeather.objects.defer('series').filter(study=study).first()
    job = ThermalJob.objects.filter(study=study, kind=weather.JOB_KIND_WEATHER).order_by('-created_at').first()
    return JsonResponse({
        'ok': True,
        'study_id': study.pk,
        'has_environment': study.georef_lat is not None,
        'weather': weather.describe_weather(study, row),
        'job': jobs.describe(job) if job is not None else None,
        'bounds': weather.bounds(),
    }, status=status.HTTP_200_OK)
