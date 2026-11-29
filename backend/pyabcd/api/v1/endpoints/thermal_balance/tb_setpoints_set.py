from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from .....thermal_balance import services, weather
from ._access import study_for_request


@swagger_auto_schema(
    method='post',
    operation_summary="Enregistre les consignes de chaud et de froid d'une étude",
    operation_description=(
        "Écriture, rôle ADMIN (tout le module). Synchrone. Chaud entre 5 et 30 °C, froid entre 15 et 40 °C, "
        "chaud strictement inférieur à froid ; une saisie refusée rend 409 avec son motif. "
        "Indépendant de la série : se saisit avant comme après la récupération de la météo. "
        "Toute modification périme les résultats ; des consignes identiques n'écrivent rien "
        "(`changed` faux)."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['study_id', 'heating_setpoint_c', 'cooling_setpoint_c'],
        properties={
            'study_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'heating_setpoint_c': openapi.Schema(type=openapi.TYPE_NUMBER),
            'cooling_setpoint_c': openapi.Schema(type=openapi.TYPE_NUMBER),
        },
    ),
    responses={200: openapi.Response('La météo de l\'étude, consignes comprises')},
    tags=['Bilan thermique'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def tb_setpoints_set(request):
    body = request.data
    study, error = study_for_request(request, body.get('study_id'))
    if error:
        return error
    try:
        row, changed = weather.set_setpoints(study, body.get('heating_setpoint_c'), body.get('cooling_setpoint_c'))
    except services.ServiceError as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_409_CONFLICT)
    return JsonResponse({
        'ok': True,
        'changed': changed,
        'study_id': study.pk,
        'weather': weather.describe_weather(study, row),
    }, status=status.HTTP_200_OK)
