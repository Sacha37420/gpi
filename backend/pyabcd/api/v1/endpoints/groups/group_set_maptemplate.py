# -*- coding: utf-8 -*-
"""
Endpoint : modifie le template de page carte géographique d'un groupe (ADMIN).

Même conduite que `group_set_idtemplate` : le gardien (`display.guard`) refuse
en 400 avec le chemin de chaque fautif, et rend ses avertissements dans la
réponse 200 — l'éditeur les affiche sans empêcher l'enregistrement.

**Trois listes sont ici renseignées, et pas dans les deux autres endpoints** :
`colonnes` (les champs et indicateurs des kinds du groupe), `cartes` (les
cartes de la liste, une par règle nommée) et `sources` (les fonds enregistrés,
que les règles lisent). Sans elles, le gardien ne peut rien dire d'un `field`
mal orthographié, d'une catégorie qui range une carte disparue, ni d'une règle
qui lit un fond supprimé — et c'est précisément la faute la plus facile à
commettre dans un sommaire écrit à la main. Toutes restent des
**avertissements** : un groupe mêle plusieurs kinds, et un fond peut être
ajouté après coup.
"""
import json

from django.http import JsonResponse
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema

from ...Database.BDD import database
from ...display.guard import verifier_page_carte
from ...Utils.autorized import autorization
from .group_catalogue import noms_de_cartes, noms_de_colonnes, noms_des_cartes_de

COLONNE = 'maptemplate'


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'maptemplate'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe'),
            'maptemplate': openapi.Schema(
                type=openapi.TYPE_STRING,
                description='JSON stringifié du template de page carte (null pour réinitialiser)'
            )
        }
    ),
    responses={
        200: openapi.Response(
            description="Template mis à jour, avec les avertissements du gardien",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'message': openapi.Schema(type=openapi.TYPE_STRING),
                    'avertissements': openapi.Schema(
                        type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING)
                    ),
                }
            )
        ),
        400: openapi.Response(description="Paramètre manquant, JSON invalide, ou template refusé"),
        401: openapi.Response(description="Admin requis")
    },
    tags=['Groupes']
)
@api_view(['POST'])
@parser_classes([JSONParser])
def set_group_map_template(request):
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    group_id = request.data.get('group_id')
    template = request.data.get(COLONNE, request.data.get('template'))

    if not group_id:
        return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        group_id = int(group_id)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'INVALID_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        DB = database("usergroup")
        groups = DB.get_rows_from_attr("id", group_id)
        if not groups:
            return JsonResponse({'error': 'GROUP_NOT_FOUND'}, status=status.HTTP_400_BAD_REQUEST)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    # Accepte null pour réinitialiser : la page carte retombe alors sur son
    # template par défaut, qui est livré avec le frontend.
    avertissements = []
    if template is None:
        template_str = None
    else:
        if isinstance(template, str):
            try:
                objet = json.loads(template)
            except json.JSONDecodeError:
                return JsonResponse({'error': 'INVALID_TEMPLATE_JSON'},
                                    status=status.HTTP_400_BAD_REQUEST)
            template_str = template
        else:
            objet = template
            template_str = json.dumps(template, ensure_ascii=False)

        erreurs, avertissements = verifier_page_carte(
            objet,
            colonnes=noms_de_colonnes(groups[0]),
            cartes=noms_des_cartes_de(objet),
            sources=noms_de_cartes(),
        )
        if erreurs:
            return JsonResponse(
                {'error': 'TEMPLATE_INVALIDE', 'details': erreurs},
                status=status.HTTP_400_BAD_REQUEST,
            )

    try:
        if COLONNE not in DB.get_columns():
            try:
                DB.set().add_column(COLONNE, 'TEXT')
            except Exception:
                # Deux administrateurs qui enregistrent en même temps : le
                # perdant reçoit « column already exists », ce qui est l'état
                # voulu. Même tolérance que `group_set_idtemplate`.
                pass

        DB.update_row(groups[0]['id'], {COLONNE: template_str})
        return JsonResponse(
            {'message': 'OK', 'avertissements': avertissements},
            status=status.HTTP_200_OK,
        )

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
