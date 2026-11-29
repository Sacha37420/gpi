from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.db import DatabaseError
from django.http import JsonResponse
from ...Utils.autorized import current_email
from .....thermal_balance import sites, studies
from ._access import module_refusal


@swagger_auto_schema(
    method='post',
    operation_summary="Ouvre ou crée l'étude d'un couple site + bâtiment, et la resynchronise",
    operation_description=(
        "Écriture : crée l'étude si elle n'existe pas, puis aligne ses liens et son "
        "point moyen sur la table d'inputs du groupe (to_do § 4.4). Rôle ADMIN (tout le module)."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'id_site', 'id_batiment'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'id_site': openapi.Schema(type=openapi.TYPE_STRING),
            'id_batiment': openapi.Schema(type=openapi.TYPE_STRING),
        },
    ),
    responses={200: openapi.Response("L'étude, le bâtiment et le compte rendu de resynchronisation")},
    tags=['Bilan thermique'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def tb_study_open(request):
    body = request.data
    try:
        group_id = int(body.get('group_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'group_id requis (entier)'}, status=status.HTTP_400_BAD_REQUEST)
    id_site = str(body.get('id_site') or '').strip()
    id_batiment = str(body.get('id_batiment') or '').strip()
    if not id_site or not id_batiment:
        return JsonResponse({'error': 'id_site et id_batiment requis'}, status=status.HTTP_400_BAD_REQUEST)

    email = current_email(request)
    refusal = module_refusal(request, group_id)
    if refusal is not None:
        return refusal

    try:
        study, building, sync = studies.open_study(group_id, id_site, id_batiment, created_by=email)
        payload = studies.describe_study(study)
    except sites.GroupNotFound as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_404_NOT_FOUND)
    except studies.BuildingNotFound as exc:
        return JsonResponse({'error': str(exc), 'study_id': getattr(exc.study, 'pk', None)},
                            status=status.HTTP_404_NOT_FOUND)
    except sites.InputsUnavailable as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_409_CONFLICT)
    except DatabaseError as exc:
        return JsonResponse({'error': f"Lecture de la table d'inputs impossible : {exc}"},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    return JsonResponse({'ok': True, 'study': payload, 'building': building, 'sync': sync},
                        status=status.HTTP_200_OK)
