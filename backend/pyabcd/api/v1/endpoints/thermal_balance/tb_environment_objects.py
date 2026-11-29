from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from .....models import ThermalBuilding
from .....thermal_balance import services
from ._access import study_for_request


@swagger_auto_schema(
    method='post',
    operation_summary="Retire ou restaure des obstacles de l'environnement d'une étude",
    operation_description=(
        "Écriture, rôle ADMIN (tout le module). `status` vaut `removed` (l'objet ne masque plus le soleil) "
        "ou `active` (restauré). Les objets du bâtiment étudié se modifient par "
        "v1/thermalbalancebuildingselect. L'ombrage et les résultats sont périmés ; l'enveloppe du "
        "bâtiment étudié est recalculée (ses murs mitoyens dépendent des voisins)."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['study_id', 'ids', 'status'],
        properties={
            'study_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'ids': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Schema(type=openapi.TYPE_INTEGER)),
            'status': openapi.Schema(type=openapi.TYPE_STRING, enum=['active', 'removed']),
        },
    ),
    responses={200: openapi.Response("L'environnement à jour")},
    tags=['Bilan thermique'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def tb_environment_objects(request):
    body = request.data
    study, error = study_for_request(request, body.get('study_id'))
    if error:
        return error
    ids = body.get('ids')
    if not isinstance(ids, list):
        return JsonResponse({'error': 'ids requis (liste d\'entiers)'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        env = services.set_objects_status(study, ids, body.get('status'))
    except services.ServiceError as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_409_CONFLICT)
    except (TypeError, ValueError):
        return JsonResponse({'error': "ids requis (liste d'entiers)"}, status=status.HTTP_400_BAD_REQUEST)
    return JsonResponse({
        'ok': True,
        'environment': services.describe_environment(study, env),
        'building': services.describe_building(
            ThermalBuilding.objects.defer('sun_visibility').filter(study=study).first()),
    }, status=status.HTTP_200_OK)
