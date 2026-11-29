from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from ...Utils.autorized import current_email
from .....thermal_balance import calculation, jobs
from ._access import study_for_request


@swagger_auto_schema(
    method='post',
    operation_summary="Lance le calcul du bilan thermique d'une étude (tâche)",
    operation_description=(
        "Écriture, rôle ADMIN (tout le module). Refus 409 avec la liste de ce qui manque (`missing`) si un "
        "prérequis fait défaut : environnement généré, bâtiment validé et configuré, parois toutes "
        "assignées, série météo valable pour le repère de l'étude, consignes. Sinon une seule "
        "tâche (`run`) : ombrage s'il est périmé, passe A (chaud et froid), passe B (chaud seul). "
        "Une seule tâche lourde à la fois sur la plateforme : 409 si une autre tourne. Suivre la "
        "tâche par v1/thermalbalancejobget, lire les résultats par v1/thermalbalanceresultsget."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['study_id'],
        properties={'study_id': openapi.Schema(type=openapi.TYPE_INTEGER)},
    ),
    responses={202: openapi.Response('La tâche créée, en attente')},
    tags=['Bilan thermique'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def tb_run(request):
    study, error = study_for_request(request, request.data.get('study_id'))
    if error:
        return error
    missing = calculation.missing_prerequisites(calculation.prerequisite_facts(study))
    if missing:
        return JsonResponse({'error': calculation.refusal_message(missing), 'missing': missing},
                            status=status.HTTP_409_CONFLICT)
    try:
        job = jobs.launch(study, calculation.JOB_KIND_RUN, calculation.run_calculation,
                          created_by=current_email(request))
    except jobs.JobBusy as exc:
        # Comme pour la génération et la météo : la tâche occupante n'est rendue que si elle
        # est de cette étude (celle d'un autre groupe porterait l'adresse de son auteur).
        same_study = exc.job.study_id == study.pk
        return JsonResponse({'error': str(exc), 'job': jobs.describe(exc.job) if same_study else None},
                            status=status.HTTP_409_CONFLICT)
    return JsonResponse({'ok': True, 'job': jobs.describe(job)}, status=status.HTTP_202_ACCEPTED)
