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
    operation_summary="Rend une partie classée appendice au volume chauffé, ou l'y reclasse (lot 12, D31)",
    operation_description=(
        "Écriture, rôle ADMIN (tout le module). Les parties minces (e_min) et basses (h_min) sont classées d'office "
        "en appendice à la validation du bâtiment ; `heated: true` rend au volume chauffé celle qui porte "
        "`point` (une pièce étroite réelle existe), `heated: false` la reclasse. Le choix est enregistré "
        "par position et réappliqué à chaque validation, régénération comprise. L'enveloppe de base est "
        "reconstruite, la configuration réappliquée ; l'ombrage et les résultats sont périmés."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['study_id', 'point', 'heated'],
        properties={
            'study_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'point': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Schema(type=openapi.TYPE_NUMBER)),
            'heated': openapi.Schema(type=openapi.TYPE_BOOLEAN),
        },
    ),
    responses={200: openapi.Response("Le bâtiment à jour, comme v1/thermalbalancebuildingget")},
    tags=['Bilan thermique'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def tb_building_thin_part(request):
    body = request.data
    study, error = study_for_request(request, body.get('study_id'))
    if error:
        return error
    if not isinstance(body.get('heated'), bool):
        return JsonResponse({'error': "heated requis (booléen)"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        building = services.set_thin_part_heated(study, body.get('point'), body['heated'])
    except services.ServiceError as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_409_CONFLICT)
    return JsonResponse({
        'ok': True,
        'study_id': study.pk,
        'building': services.describe_building_config(building),
        'bounds': bounds(),
    }, status=status.HTTP_200_OK)
