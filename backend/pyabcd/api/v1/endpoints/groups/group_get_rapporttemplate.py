# -*- coding: utf-8 -*-
"""Le plan de rapport d'un groupe, en lecture.

Mêmes droits que le tableau de bord : **l'appartenance au groupe suffit**.
Un plan de rapport ne porte aucune valeur — il cite des éléments et ordonne des
sections —, et le refuser aux membres interdirait de lire un rapport à ceux pour
qui il est écrit. L'écriture, elle, reste ADMIN
(`group_set_rapporttemplate.py`), comme pour les quatre autres réglages.

Colonne absente = `null`, et non une erreur : un groupe qui n'a jamais ouvert le
bloc « Rapport » n'a pas la colonne, et le frontend doit retomber sur son plan
par défaut sans qu'une page s'affiche en échec.
"""

from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.access_key_decorator import accept_access_key


@swagger_auto_schema(
    method='get',
    manual_parameters=[
        openapi.Parameter('group_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True,
                          description='ID du groupe')
    ],
    responses={
        200: openapi.Response(
            description="Plan de rapport JSON du groupe (null si non défini)",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'rapporttemplate': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        ),
        400: openapi.Response(description="Paramètre manquant ou invalide"),
        401: openapi.Response(description="Accès non autorisé")
    },
    tags=['Groupes']
)
@api_view(['GET'])
@accept_access_key
def get_group_rapport_template(request):
    if hasattr(request, 'api_key_info'):
        group_id = int(request.api_key_info['group_id'])
    else:
        group_id = request.query_params.get('group_id')
        if not group_id:
            return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            group_id = int(group_id)
        except (ValueError, TypeError):
            return JsonResponse({'error': 'INVALID_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
        A = autorization(request.user.get("email"))
        if not A.group(group_id):
            return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    try:
        DB = database("usergroup")
        available_cols = DB.get_columns()
        if 'rapporttemplate' not in available_cols:
            return JsonResponse({'rapporttemplate': None}, status=status.HTTP_200_OK)
        groups = DB.get_rows_from_attr("id", group_id)
        if not groups:
            return JsonResponse({'error': 'GROUP_NOT_FOUND'}, status=status.HTTP_400_BAD_REQUEST)
        return JsonResponse({'rapporttemplate': groups[0].get('rapporttemplate')},
                            status=status.HTTP_200_OK)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
