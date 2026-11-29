# -*- coding: utf-8 -*-
"""
Endpoint : modifie le réglage de masquage par origine d'un groupe (ADMIN).

Même conduite que `group_set_maptemplate` : le gardien
(`display.masquage.verifier`) refuse en 400 avec le chemin de chaque fautif, et
rend ses avertissements dans la réponse 200 — l'écran les affiche sans
empêcher l'enregistrement.

La frontière entre les deux est celle du paquet `display` : une **erreur** est
un réglage qui ne se relirait pas (un état qui n'existe pas, une origine
inventée) ; un **avertissement** porte sur l'intention — cacher ce qu'un agent
a saisi lui-même, ou cacher les origines inconnues sur un parc ancien, sont
des choix légitimes dans certains cas et des pièges dans la plupart.
"""
import json

from django.http import JsonResponse
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema

from ...Database.BDD import database
from ...display import masquage
from ...Utils.autorized import autorization

COLONNE = 'masquage'


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'masquage'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe'),
            'masquage': openapi.Schema(
                type=openapi.TYPE_STRING,
                description="Réglage {origines: {origine: visible|lecture_seule|cache}}, "
                            "objet ou JSON stringifié (null pour réinitialiser)"
            )
        }
    ),
    responses={
        200: openapi.Response(
            description="Réglage mis à jour, avec les avertissements du gardien",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'message': openapi.Schema(type=openapi.TYPE_STRING),
                    'effectif': openapi.Schema(type=openapi.TYPE_OBJECT),
                    'avertissements': openapi.Schema(
                        type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING)
                    ),
                }
            )
        ),
        400: openapi.Response(description="Paramètre manquant, JSON invalide, ou réglage refusé"),
        401: openapi.Response(description="Admin requis")
    },
    tags=['Groupes']
)
@api_view(['POST'])
@parser_classes([JSONParser])
def set_group_masquage(request):
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    group_id = request.data.get('group_id')
    reglage = request.data.get(COLONNE, request.data.get('reglage'))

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

    # Accepte null pour réinitialiser : le formulaire retombe alors sur le
    # défaut livré avec le code, où tout est visible.
    avertissements = []
    if reglage is None:
        reglage_str = None
        objet = None
    else:
        if isinstance(reglage, str):
            try:
                objet = json.loads(reglage)
            except json.JSONDecodeError:
                return JsonResponse({'error': 'INVALID_MASQUAGE_JSON'},
                                    status=status.HTTP_400_BAD_REQUEST)
            reglage_str = reglage
        else:
            objet = reglage
            reglage_str = json.dumps(reglage, ensure_ascii=False)

        erreurs, avertissements = masquage.verifier(objet)
        if erreurs:
            return JsonResponse(
                {'error': 'MASQUAGE_INVALIDE', 'details': erreurs},
                status=status.HTTP_400_BAD_REQUEST,
            )

    try:
        if COLONNE not in DB.get_columns():
            try:
                DB.set().add_column(COLONNE, 'TEXT')
            except Exception:
                # Deux administrateurs qui enregistrent en même temps : le
                # perdant reçoit « column already exists », ce qui est l'état
                # voulu. Même tolérance que `group_set_maptemplate`.
                pass

        DB.update_row(groups[0]['id'], {COLONNE: reglage_str})
        return JsonResponse(
            {'message': 'OK', 'effectif': masquage.lire(objet),
             'avertissements': avertissements},
            status=status.HTTP_200_OK,
        )

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
