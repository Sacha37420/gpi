from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.http import HttpResponse, JsonResponse
from .....models import ThermalEnvironment
from .....thermal_balance import services
from ._access import study_for_request


@swagger_auto_schema(
    method='get',
    operation_summary="Orthophoto IGN de l'emprise de l'environnement d'une étude (JPEG)",
    operation_description=(
        "Lecture seule, rôle ADMIN (tout le module) et membre du groupe. Drapée sur les toits et le terrain par "
        "la scène 3D. Mise en cache dans le temporaire du pod."
    ),
    manual_parameters=[
        openapi.Parameter('study_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
    ],
    responses={200: openapi.Response('Image JPEG')},
    tags=['Bilan thermique'],
)
@api_view(['GET'])
def tb_orthophoto(request):
    study, error = study_for_request(request, request.GET.get('study_id'))
    if error:
        return error
    env = ThermalEnvironment.objects.filter(study=study).first()
    if env is None:
        return JsonResponse({'error': "Aucun environnement pour cette étude."}, status=status.HTTP_404_NOT_FOUND)
    try:
        data = services.orthophoto_bytes(study, env)
    except services.ServiceError as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
    response = HttpResponse(data, content_type='image/jpeg')
    response['Cache-Control'] = 'private, max-age=86400'
    return response
