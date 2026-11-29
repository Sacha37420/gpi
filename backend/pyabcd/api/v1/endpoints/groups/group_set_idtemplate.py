# -*- coding: utf-8 -*-
"""
Endpoint : modifie le template de carte d'identité d'un groupe (admin uniquement)
"""
import json
from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import JSONParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...display.guard import verifier_carte
from .group_catalogue import noms_de_colonnes


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'template'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe'),
            'template': openapi.Schema(
                type=openapi.TYPE_STRING,
                description='JSON stringifié du template (null pour réinitialiser)'
            )
        }
    ),
    responses={
        200: openapi.Response(
            description="Template mis à jour",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'message': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        ),
        400: openapi.Response(description="Paramètre manquant ou JSON invalide"),
        401: openapi.Response(description="Admin requis")
    },
    tags=['Groupes']
)
@api_view(['POST'])
@parser_classes([JSONParser])
def set_group_id_template(request):
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    group_id = request.data.get('group_id')
    template = request.data.get('template')

    if not group_id:
        return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        group_id = int(group_id)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'INVALID_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)

    # Le groupe est lu avant le gardien : c'est lui qui donne la liste des
    # colonnes, sans laquelle un `field` mal orthographié passe sans un mot.
    try:
        DB = database("usergroup")
        groups = DB.get_rows_from_attr("id", group_id)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
    if not groups:
        return JsonResponse({'error': 'GROUP_NOT_FOUND'}, status=status.HTTP_400_BAD_REQUEST)

    # Accepte null pour réinitialiser, sinon valide le JSON
    avertissements = []
    if template is None:
        template_str = None
    else:
        if isinstance(template, str):
            try:
                objet = json.loads(template)
            except json.JSONDecodeError:
                return JsonResponse({'error': 'INVALID_TEMPLATE_JSON'}, status=status.HTTP_400_BAD_REQUEST)
            template_str = template
        else:
            # dict envoyé directement — re-sérialiser
            objet = template
            template_str = json.dumps(template, ensure_ascii=False)

        # Un JSON qui parse n'est pas un template : `"42"` parsait, et un
        # `position` absent suffisait à faire planter la fiche de tous les
        # bâtiments du groupe. Le gardien ne refuse que ce sur quoi le
        # renderer casse réellement ; le reste ressort en avertissements, que
        # l'éditeur affiche sans empêcher l'enregistrement.
        erreurs, avertissements = verifier_carte(objet, colonnes=noms_de_colonnes(groups[0]))
        if erreurs:
            return JsonResponse(
                {'error': 'TEMPLATE_INVALIDE', 'details': erreurs},
                status=status.HTTP_400_BAD_REQUEST,
            )

    try:
        available_cols = DB.get_columns()

        if 'template' not in available_cols:
            try:
                DB.set().add_column('template', 'TEXT')
            except Exception:
                pass

        DB.update_row(groups[0]['id'], {'template': template_str})
        return JsonResponse(
            {'message': 'OK', 'avertissements': avertissements},
            status=status.HTTP_200_OK,
        )

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
