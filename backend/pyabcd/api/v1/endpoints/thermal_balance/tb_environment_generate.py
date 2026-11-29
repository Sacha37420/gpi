from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from ...Utils.autorized import current_email
from .....thermal_balance import jobs, services
from ._access import study_for_request


@swagger_auto_schema(
    method='post',
    operation_summary="Lance la génération de l'environnement 3D d'une étude (tâche)",
    operation_description=(
        "Écriture, rôle ADMIN (tout le module). Centre : point moyen de l'étude ; rayon 10 à 250 m. "
        "Chemin de repli BD TOPO / OpenStreetMap (lot 2a). Une seule tâche lourde à la fois "
        "sur la plateforme : 409 si une autre tourne. Suivre la tâche par v1/thermalbalancejobget. "
        "Une génération réussie remplace l'environnement, supprime le bâtiment étudié et périme "
        "les résultats."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['study_id', 'radius_m'],
        properties={
            'study_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'radius_m': openapi.Schema(type=openapi.TYPE_NUMBER),
            'include_vegetation': openapi.Schema(type=openapi.TYPE_BOOLEAN),
            'include_terrain': openapi.Schema(type=openapi.TYPE_BOOLEAN),
        },
    ),
    responses={202: openapi.Response('La tâche créée, en attente')},
    tags=['Bilan thermique'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def tb_environment_generate(request):
    body = request.data
    study, error = study_for_request(request, body.get('study_id'))
    if error:
        return error
    try:
        params = services.generation_params(
            study, body.get('radius_m'),
            include_vegetation=body.get('include_vegetation', True),
            include_terrain=body.get('include_terrain', True),
        )
        job = jobs.launch(study, services.JOB_KIND_ENVIRONMENT, services.run_generation, params,
                          created_by=current_email(request))
    except services.ServiceError as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_409_CONFLICT)
    except jobs.JobBusy as exc:
        # La tâche qui occupe la plateforme n'est rendue que si elle est de cette
        # étude : celle d'un autre groupe porterait l'adresse de son auteur.
        same_study = exc.job.study_id == study.pk
        return JsonResponse({'error': str(exc), 'job': jobs.describe(exc.job) if same_study else None},
                            status=status.HTTP_409_CONFLICT)
    return JsonResponse({'ok': True, 'job': jobs.describe(job)}, status=status.HTTP_202_ACCEPTED)
