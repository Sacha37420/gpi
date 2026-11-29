from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from ...Utils.autorized import current_email
from .....thermal_balance import jobs, services, weather
from ._access import study_for_request


@swagger_auto_schema(
    method='post',
    operation_summary="Lance la récupération de la météo horaire d'une étude (tâche)",
    operation_description=(
        "Écriture, rôle ADMIN (tout le module). `source` : `pvgis-tmy` (année type, par défaut) ou "
        "`open-meteo-archive` (année réelle entre `start_date` et `end_date`, AAAA-MM-JJ, au plus "
        "366 jours). Point de calcul : centre du repère de l'étude (environnement généré requis), "
        "cap du repère appliqué aux azimuts solaires. La série est enregistrée dans l'étude ; elle "
        "périme les résultats. Une seule tâche lourde à la fois sur la plateforme : 409 si une "
        "autre tourne. Suivre la tâche par v1/thermalbalancejobget."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['study_id'],
        properties={
            'study_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'source': openapi.Schema(type=openapi.TYPE_STRING, enum=[weather.SOURCE_TMY, weather.SOURCE_ARCHIVE]),
            'start_date': openapi.Schema(type=openapi.TYPE_STRING, format=openapi.FORMAT_DATE),
            'end_date': openapi.Schema(type=openapi.TYPE_STRING, format=openapi.FORMAT_DATE),
        },
    ),
    responses={202: openapi.Response('La tâche créée, en attente')},
    tags=['Bilan thermique'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def tb_weather_fetch(request):
    body = request.data
    study, error = study_for_request(request, body.get('study_id'))
    if error:
        return error
    try:
        params = weather.fetch_params(study, body.get('source'), body.get('start_date'), body.get('end_date'))
        job = jobs.launch(study, weather.JOB_KIND_WEATHER, weather.run_fetch, params,
                          created_by=current_email(request))
    except services.ServiceError as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_409_CONFLICT)
    except jobs.JobBusy as exc:
        # Comme pour la génération : la tâche occupante n'est rendue que si elle
        # est de cette étude (celle d'un autre groupe porterait l'adresse de son auteur).
        same_study = exc.job.study_id == study.pk
        return JsonResponse({'error': str(exc), 'job': jobs.describe(exc.job) if same_study else None},
                            status=status.HTTP_409_CONFLICT)
    return JsonResponse({'ok': True, 'job': jobs.describe(job)}, status=status.HTTP_202_ACCEPTED)
