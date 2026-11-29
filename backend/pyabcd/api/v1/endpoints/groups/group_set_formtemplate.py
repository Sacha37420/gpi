# -*- coding: utf-8 -*-
"""
Endpoint : modifie l'organisation des formulaires de saisie d'un groupe (ADMIN).

Même conduite que `group_set_masquage` : le gardien
(`display.organisation_formulaire.verifier`) refuse en 400 avec le chemin de
chaque fautif, et rend ses avertissements dans la réponse 200 — section vide,
champ inconnu du groupe, champs laissés à « Autres champs ». L'écran les
affiche sans empêcher l'enregistrement.

`null` remet l'organisation automatique.
"""
import json

from django.http import JsonResponse
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema

from ...Database.BDD import database
from ...display import organisation_formulaire
from ...Utils.autorized import autorization
from .group_get_formtemplate import champs_du_groupe

COLONNE = 'formtemplate'


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'formtemplate'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe'),
            'formtemplate': openapi.Schema(
                type=openapi.TYPE_STRING,
                description="Réglage {sections: [{titre, champs, sous_sections: [{titre, champs}]}]}, "
                            "objet ou JSON stringifié (null : organisation automatique)"),
        }
    ),
    responses={
        200: openapi.Response(
            description="Réglage mis à jour, avec les avertissements du gardien",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'message': openapi.Schema(type=openapi.TYPE_STRING),
                    'avertissements': openapi.Schema(
                        type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING)),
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
def set_group_formtemplate(request):
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    group_id = request.data.get('group_id')
    reglage = request.data.get(COLONNE)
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

    avertissements = []
    if reglage is None:
        reglage_str = None
    else:
        if isinstance(reglage, str):
            try:
                objet = json.loads(reglage)
            except json.JSONDecodeError:
                return JsonResponse({'error': 'INVALID_FORMTEMPLATE_JSON'},
                                    status=status.HTTP_400_BAD_REQUEST)
        else:
            objet = reglage
        erreurs, avertissements = organisation_formulaire.verifier(
            objet, champs_du_groupe(groups[0]))
        if erreurs:
            return JsonResponse({'error': 'FORMTEMPLATE_INVALIDE', 'details': erreurs},
                                status=status.HTTP_400_BAD_REQUEST)
        reglage_str = json.dumps(objet, ensure_ascii=False)

    try:
        if COLONNE not in DB.get_columns():
            try:
                DB.set().add_column(COLONNE, 'TEXT')
            except Exception:
                # Deux administrateurs qui enregistrent en même temps : le
                # perdant reçoit « column already exists », l'état voulu.
                pass
        DB.update_row(groups[0]['id'], {COLONNE: reglage_str})
        return JsonResponse({'message': 'OK', 'avertissements': avertissements},
                            status=status.HTTP_200_OK)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
