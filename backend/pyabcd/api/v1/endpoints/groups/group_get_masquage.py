# -*- coding: utf-8 -*-
"""
Endpoint : réglage de masquage par origine d'un groupe.

Même conduite que `group_get_maptemplate` : la colonne naît à la première
écriture, son absence signifie « aucun groupe n'a encore réglé le masquage »
et non une erreur. La réponse porte en plus le **réglage effectif**
(`effectif`), c'est-à-dire ce que le formulaire appliquera réellement — défaut
compris — pour qu'un écran de réglage n'ait pas à reproduire la règle de repli.
"""
from django.http import JsonResponse
from rest_framework import status
from rest_framework.decorators import api_view

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema

from ...Database.BDD import database
from ...display import masquage
from ...Utils.autorized import autorization

COLONNE = 'masquage'


@swagger_auto_schema(
    method='get',
    manual_parameters=[
        openapi.Parameter(
            'group_id', openapi.IN_QUERY,
            description='ID du groupe',
            type=openapi.TYPE_INTEGER,
            required=True
        )
    ],
    responses={
        200: openapi.Response(
            description="Réglage de masquage du groupe (null si non défini) et réglage effectif",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'masquage': openapi.Schema(
                        type=openapi.TYPE_STRING,
                        description="JSON stringifié du réglage enregistré, ou null"
                    ),
                    'effectif': openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        description="Réglage appliqué par le formulaire, défaut compris"
                    ),
                    'etats': openapi.Schema(
                        type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING),
                        description="États possibles d'un champ occupé"
                    ),
                    'origines': openapi.Schema(
                        type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING),
                        description="Origines réglables, « inconnue » comprise"
                    ),
                }
            )
        ),
        400: openapi.Response(description="Paramètre manquant ou invalide"),
        401: openapi.Response(description="Accès non autorisé")
    },
    tags=['Groupes']
)
@api_view(['GET'])
def get_group_masquage(request):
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

    # Le vocabulaire accompagne la réponse : un écran de réglage ne doit pas
    # recopier la liste des origines ni celle des états, qui vivent dans
    # `display.masquage` et bougeront avec les portes de saisie.
    vocabulaire = {
        'etats': list(masquage.ETATS),
        'origines': list(masquage.ORIGINES),
    }

    try:
        DB = database("usergroup")

        if COLONNE not in DB.get_columns():
            return JsonResponse(
                {COLONNE: None, 'effectif': masquage.defaut(), **vocabulaire},
                status=status.HTTP_200_OK)

        groups = DB.get_rows_from_attr("id", group_id)
        if not groups:
            return JsonResponse({'error': 'GROUP_NOT_FOUND'}, status=status.HTTP_400_BAD_REQUEST)

        brut = groups[0].get(COLONNE)
        return JsonResponse(
            {COLONNE: brut, 'effectif': masquage.lire(brut), **vocabulaire},
            status=status.HTTP_200_OK)

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
