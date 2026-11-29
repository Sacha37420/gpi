from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from .....thermal_balance import services
from ._access import study_for_request
from .tb_building_get import bounds


@swagger_auto_schema(
    method='post',
    operation_summary="Configure le bâtiment étudié : vitrages, parois, ventilation, capacité, apports",
    operation_description=(
        "Écriture, rôle ADMIN (tout le module). Synchrone. Toujours à partir de l'enveloppe de base : les baies "
        "sont reconstruites à chaque appel. `params` : glazing_pct (0–60), protected_pct (0–100), "
        "glazing_model_id, wall_model_id, roof_model_id, floor_model_id, ventilation {mode: rate|flow, "
        "rate_vol_h, flow_m3h, heat_recovery}, c_vol_j_m3k, internal_gains_w_m2, reference_area_m2. "
        "Une saisie refusée rend 409 avec son motif. Toute modification périme l'ombrage et les "
        "résultats ; une configuration identique n'écrit rien (`changed` faux)."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['study_id', 'params'],
        properties={
            'study_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'params': openapi.Schema(type=openapi.TYPE_OBJECT),
        },
    ),
    responses={200: openapi.Response("Le bâtiment configuré et son compte rendu")},
    tags=['Bilan thermique'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def tb_building_configure(request):
    body = request.data
    study, error = study_for_request(request, body.get('study_id'))
    if error:
        return error
    params = body.get('params')
    if not isinstance(params, dict):
        return JsonResponse({'error': "params requis (objet)"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        building, changed = services.configure_building(study, params)
    except services.ServiceError as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_409_CONFLICT)
    return JsonResponse({
        'ok': True,
        'changed': changed,
        'study_id': study.pk,
        'building': services.describe_building_config(building),
        'bounds': bounds(),
    }, status=status.HTTP_200_OK)
