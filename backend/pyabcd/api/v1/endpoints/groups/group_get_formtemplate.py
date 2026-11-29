# -*- coding: utf-8 -*-
"""
Endpoint : organisation des formulaires de saisie d'un groupe
(`usergroup.formtemplate`).

Même conduite que `group_get_masquage` : la colonne naît à la première
écriture, son absence signifie « aucun groupe n'a encore organisé ses
formulaires » et non une erreur. `null` : le formulaire garde son
organisation automatique (une section par méthode).

Lecture ouverte aux **membres** du groupe : c'est le formulaire de saisie qui
la lit, pas seulement l'écran de réglage.
"""
import json

from django.http import JsonResponse
from rest_framework import status
from rest_framework.decorators import api_view

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema

from ...Database.BDD import database
from ...display import organisation_formulaire
from ...Utils.autorized import autorization

COLONNE = 'formtemplate'


def champs_du_groupe(groupe):
    """Noms des inputs des méthodes du groupe, dans l'ordre des méthodes puis
    des `id` — même règle que `valuedatasget` : la liste `calculation` du
    groupe, ou toutes les méthodes si elle est vide."""
    kinds = None
    brut = (groupe or {}).get('calculation') or ''
    if brut:
        try:
            liste = json.loads(brut)
            if isinstance(liste, list) and liste:
                kinds = {int(x) for x in liste}
        except (TypeError, ValueError):
            kinds = None
    noms, vus = [], set()
    lignes = database("inputs").get_all_rows()
    for ligne in sorted(lignes, key=lambda r: (r.get('kind_id') or 0, r.get('id') or 0)):
        if kinds is not None and ligne.get('kind_id') not in kinds:
            continue
        nom = ligne.get('name')
        if nom and nom not in vus:
            vus.add(nom)
            noms.append(nom)
    return noms


@swagger_auto_schema(
    method='get',
    manual_parameters=[
        openapi.Parameter('group_id', openapi.IN_QUERY, description='ID du groupe',
                          type=openapi.TYPE_INTEGER, required=True)
    ],
    responses={
        200: openapi.Response(
            description="Organisation des formulaires du groupe (null : organisation automatique)",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'formtemplate': openapi.Schema(
                        type=openapi.TYPE_STRING,
                        description="JSON stringifié du réglage enregistré, ou null"),
                    'effectif': openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        description="Réglage appliqué par le formulaire, ou null s'il ne se relit pas"),
                    'section_reste': openapi.Schema(
                        type=openapi.TYPE_STRING,
                        description="Titre de la section des champs non affectés"),
                }
            )
        ),
        400: openapi.Response(description="Paramètre manquant ou invalide"),
        401: openapi.Response(description="Accès non autorisé")
    },
    tags=['Groupes']
)
@api_view(['GET'])
def get_group_formtemplate(request):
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

    vocabulaire = {'section_reste': organisation_formulaire.SECTION_RESTE}
    try:
        DB = database("usergroup")
        if COLONNE not in DB.get_columns():
            return JsonResponse({COLONNE: None, 'effectif': None, **vocabulaire},
                                status=status.HTTP_200_OK)
        groups = DB.get_rows_from_attr("id", group_id)
        if not groups:
            return JsonResponse({'error': 'GROUP_NOT_FOUND'}, status=status.HTTP_400_BAD_REQUEST)
        brut = groups[0].get(COLONNE)
        return JsonResponse(
            {COLONNE: brut, 'effectif': organisation_formulaire.lire(brut), **vocabulaire},
            status=status.HTTP_200_OK)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
