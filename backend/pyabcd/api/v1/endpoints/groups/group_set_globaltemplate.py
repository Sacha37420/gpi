# -*- coding: utf-8 -*-
import json
from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import JSONParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...display.guard import verifier_tableau
from .group_catalogue import noms_de_colonnes


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'globaltemplate'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'globaltemplate': openapi.Schema(type=openapi.TYPE_STRING,
                                             description='JSON stringifié du template (null pour réinitialiser)')
        }
    ),
    responses={
        200: openapi.Response(description="Template mis à jour"),
        400: openapi.Response(description="Paramètre manquant ou JSON invalide"),
        401: openapi.Response(description="Admin requis")
    },
    tags=['Groupes']
)
@api_view(['POST'])
@parser_classes([JSONParser])
def set_group_global_template(request):
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    group_id   = request.data.get('group_id')
    globaltemplate = request.data.get('globaltemplate')

    if not group_id:
        return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        group_id = int(group_id)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'INVALID_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)

    # Le groupe est lu avant le gardien : c'est lui qui donne la liste des
    # colonnes, sans laquelle un paramètre mal orthographié passe sans un mot.
    try:
        DB = database("usergroup")
        groups = DB.get_rows_from_attr("id", group_id)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
    if not groups:
        return JsonResponse({'error': 'GROUP_NOT_FOUND'}, status=status.HTTP_400_BAD_REQUEST)

    avertissements = []
    if globaltemplate is None:
        template_str = None
    else:
        if isinstance(globaltemplate, str):
            try:
                objet = json.loads(globaltemplate)
            except json.JSONDecodeError:
                return JsonResponse({'error': 'INVALID_TEMPLATE_JSON'}, status=status.HTTP_400_BAD_REQUEST)
            template_str = globaltemplate
        else:
            objet = globaltemplate
            template_str = json.dumps(globaltemplate, ensure_ascii=False)

        # Même garde que pour la carte d'identité : un `datasets` incomplet ou
        # un `category_colors` absent plantent le panneau, et rien ne le disait
        # avant l'ouverture de la page.
        erreurs, avertissements = verifier_tableau(objet, colonnes=noms_de_colonnes(groups[0]))
        if erreurs:
            return JsonResponse(
                {'error': 'TEMPLATE_INVALIDE', 'details': erreurs},
                status=status.HTTP_400_BAD_REQUEST,
            )

    try:
        available_cols = DB.get_columns()
        if 'globaltemplate' not in available_cols:
            try:
                DB.set().add_column('globaltemplate', 'TEXT')
            except Exception:
                pass
        DB.update_row(groups[0]['id'], {'globaltemplate': template_str})
        return JsonResponse(
            {'message': 'OK', 'avertissements': avertissements},
            status=status.HTTP_200_OK,
        )
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
