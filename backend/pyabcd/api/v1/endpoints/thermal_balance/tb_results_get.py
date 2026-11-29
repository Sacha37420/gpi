from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.http import JsonResponse
from .....models import ThermalJob
from .....thermal_balance import calculation, jobs
from ._access import study_for_request


@swagger_auto_schema(
    method='get',
    operation_summary="Derniers résultats d'une étude, prérequis du calcul et dernière tâche",
    operation_description=(
        "Lecture seule, rôle ADMIN (tout le module) et membre du groupe. `result` vaut null tant qu'aucun calcul "
        "n'a abouti ; sinon indicateurs, bilan par poste, flux par triangle avec l'échelle de la "
        "légende et le maillage qui les a produits, paramètres du calcul, avertissements, état "
        "« périmé » et son motif. Jamais l'ombrage ni la série horaire. `prerequisites.missing` "
        "dit ce qui manque pour lancer ; `job` est la dernière tâche de calcul, pour reprendre "
        "le suivi après une navigation ; `can_write` dit si l'utilisateur peut lancer — toujours "
        "vrai pour qui passe le contrôle, conservé pour le frontend."
    ),
    manual_parameters=[
        openapi.Parameter('study_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
    ],
    responses={200: openapi.Response('Les résultats, les prérequis et la dernière tâche')},
    tags=['Bilan thermique'],
)
@api_view(['GET'])
def tb_results_get(request):
    study, error = study_for_request(request, request.GET.get('study_id'))
    if error:
        return error
    facts = calculation.prerequisite_facts(study)
    missing = calculation.missing_prerequisites(facts)
    job = ThermalJob.objects.filter(study=study, kind=calculation.JOB_KIND_RUN).order_by('-created_at').first()
    return JsonResponse({
        'ok': True,
        'study_id': study.pk,
        'can_write': True,
        'prerequisites': {
            'ready': not missing,
            'missing': missing,
            'shading_stale': facts['shading_stale'],
        },
        'result': calculation.describe_results(study),
        'job': jobs.describe(job) if job is not None else None,
    }, status=status.HTTP_200_OK)
