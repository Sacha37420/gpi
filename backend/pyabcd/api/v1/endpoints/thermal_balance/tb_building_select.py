from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from .....thermal_balance import services
from ._access import study_for_request


@swagger_auto_schema(
    method='post',
    operation_summary="Valide les objets de l'environnement qui forment le bâtiment étudié",
    operation_description=(
        "Écriture, rôle ADMIN (tout le module). Un objet : son volume devient l'enveloppe de base. "
        "Plusieurs : enveloppe reconstruite sur l'union des emprises (elles doivent se toucher). "
        "Refus si l'enveloppe ne se referme pas. Les objets retenus cessent d'être des obstacles ; "
        "l'ombrage et les résultats sont périmés."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['study_id', 'object_ids'],
        properties={
            'study_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'object_ids': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Schema(type=openapi.TYPE_INTEGER)),
        },
    ),
    responses={200: openapi.Response("Le bâtiment étudié et l'environnement à jour")},
    tags=['Bilan thermique'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def tb_building_select(request):
    body = request.data
    study, error = study_for_request(request, body.get('study_id'))
    if error:
        return error
    object_ids = body.get('object_ids')
    if not isinstance(object_ids, list):
        return JsonResponse({'error': "object_ids requis (liste d'entiers)"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        building, env = services.select_building(study, object_ids)
    except services.ServiceError as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_409_CONFLICT)
    except (TypeError, ValueError):
        return JsonResponse({'error': "object_ids requis (liste d'entiers)"}, status=status.HTTP_400_BAD_REQUEST)
    return JsonResponse({
        'ok': True,
        'building': services.describe_building(building),
        'environment': services.describe_environment(study, env),
    }, status=status.HTTP_200_OK)
