# -*- coding: utf-8 -*-
"""
Endpoint : récupère le template de page carte géographique d'un groupe.

Troisième template du groupe, dans `usergroup.maptemplate`, à côté de
`template` (carte d'identité) et `globaltemplate` (tableau de bord). Il porte
le sommaire à catégories de la liste des fonds, les deux contenus de bulle —
au clic et au survol —, l'autorisation de déplacer un point à la souris, et les
LCZ du Cerema : une entrée de plus dans la liste des fonds, que le navigateur
lit directement à l'adresse où elle est exposée, avec le calcul que
« Appliquer » en tire.

**Pourquoi un troisième objet et non une clé de plus dans `template`.** Une
fiche en grille et une page de carte n'ont rien en commun : les mêler
obligerait chaque lecteur de l'un à connaître la forme de l'autre, et un
template de carte d'identité refusé pour une faute de sommaire serait
incompréhensible.

**Lecture ouverte aux membres du groupe**, comme les deux autres : c'est une
description d'interface, pas une donnée. L'écriture, elle, est réservée à
l'ADMIN (`group_set_maptemplate`).
"""
from django.http import JsonResponse
from rest_framework import status
from rest_framework.decorators import api_view

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema

from ...Database.BDD import database
from ...Utils.autorized import autorization

COLONNE = 'maptemplate'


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
            description="Template JSON de page carte du groupe (null si non défini)",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'maptemplate': openapi.Schema(
                        type=openapi.TYPE_STRING,
                        description="JSON stringifié du template de page carte, ou null"
                    )
                }
            )
        ),
        400: openapi.Response(description="Paramètre manquant ou invalide"),
        401: openapi.Response(description="Accès non autorisé")
    },
    tags=['Groupes']
)
@api_view(['GET'])
def get_group_map_template(request):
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

        # La colonne est créée à la première écriture : son absence signifie
        # « aucun groupe n'a encore de template de page carte », pas une erreur.
        if COLONNE not in DB.get_columns():
            return JsonResponse({COLONNE: None}, status=status.HTTP_200_OK)

        groups = DB.get_rows_from_attr("id", group_id)
        if not groups:
            return JsonResponse({'error': 'GROUP_NOT_FOUND'}, status=status.HTTP_400_BAD_REQUEST)

        return JsonResponse({COLONNE: groups[0].get(COLONNE)}, status=status.HTTP_200_OK)

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
