from django.db import transaction
from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import JSONParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from .....thermal_balance.cleanup import on_group_deleted
import json

@swagger_auto_schema(
    method='delete',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        properties={
            'group_name': openapi.Schema(type=openapi.TYPE_STRING, description='Nom du groupe à supprimer')
        },
        required=['group_name']
    ),
    responses={
        200: openapi.Response(description="ok"),
        400: openapi.Response(description="bad request"),
    },
    tags=['Groupes']
)
@api_view(['DELETE'])
@parser_classes([JSONParser, FormParser])
def remove_group(request):
    # Vérification des droits
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse(
            {'error': 'Utilisateur non autorisé'},
            status=status.HTTP_401_UNAUTHORIZED
        )
    group_name = request.data.get("group_name")
    if not group_name:
        return JsonResponse(
            {'error': 'MISSING_PARAMETERS'},
            status=status.HTTP_400_BAD_REQUEST
        )
    try:
        DB = database("usergroup")
        group = DB.get_rows_from_attr("name", group_name)
        if not group:
            return JsonResponse(
                {'error': 'GROUP_NOT_FOUND'},
                status=status.HTTP_400_BAD_REQUEST
            )
        # Une seule transaction : le `except` ci-dessous rend un 400 sans relancer,
        # donc sans ce bloc un échec de delete_row laisserait validée la
        # suppression des études thermiques d'un groupe toujours présent.
        with transaction.atomic():
            # Avant la ligne usergroup : les études du module « Bilan thermique »
            # ne tiennent au groupe que par son id, rien ne les emporterait.
            thermal = on_group_deleted(group[0]["id"])
            DB.delete_row(group[0]["id"])
        return JsonResponse(
            {
                "group_name": group_name,
                "status": "deleted",
                "thermal_studies_deleted": thermal["studies_deleted"]
            },
            status=status.HTTP_200_OK
        )
    except Exception as e:
        return JsonResponse(
            {'error': str(e)},
            status=status.HTTP_400_BAD_REQUEST
        )

