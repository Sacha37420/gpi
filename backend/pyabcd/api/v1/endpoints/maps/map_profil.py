# -*- coding: utf-8 -*-
"""
Endpoint : profil des attributs d'une carte (utilisateur authentifié).

Le profil est calculé à la finalisation d'un import (`/v1/mapfinalize`) et
rangé dans le registre. C'est ce que le paramétrage des règles lit pour
proposer un attribut, analyser sa correspondance avec le type d'une donnée
d'entrée et préremplir les bornes de la représentation — sans télécharger la
carte.

Il n'est pas rendu par `/v1/maplist` : il peut peser plusieurs centaines de
kilo-octets, et la liste est appelée à chaque ouverture de la page carte.
"""
from django.http import JsonResponse
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.decorators import api_view

from ...Utils.autorized import current_email
from .map_registre import lire_json, ligne_de_carte

map_param = openapi.Parameter(
    name='map_name', in_=openapi.IN_QUERY, description='Nom de la carte',
    type=openapi.TYPE_STRING, required=True,
)


@swagger_auto_schema(
    method='get',
    manual_parameters=[map_param],
    responses={
        200: openapi.Response(description="Profil des attributs de la carte"),
        401: openapi.Response(description="Authentification requise"),
        404: openapi.Response(description="Carte inconnue"),
    },
    tags=['Cartes']
)
@api_view(['GET'])
def get_map_profile(request):
    if not current_email(request):
        return JsonResponse({'error': 'Authentification requise'}, status=status.HTTP_401_UNAUTHORIZED)

    nom = request.GET.get('map_name')
    if not nom:
        return JsonResponse({'error': 'MISSING_PARAMETERS: map_name est requis'},
                            status=status.HTTP_400_BAD_REQUEST)
    ligne = ligne_de_carte(nom)
    if ligne is None:
        return JsonResponse({'error': f'MAP_NOT_FOUND: aucune carte « {nom} »'},
                            status=status.HTTP_404_NOT_FOUND)

    # Une source WFS : la liste de ses attributs, et les valeurs d'UN attribut
    # quand on le nomme — les lire toutes d'un coup coûterait une requête au
    # service par attribut.
    if ligne.get('type') == 'wfs':
        from .map_wfs import ErreurFlux, profil_attribut, profil_de_source
        try:
            profil = profil_de_source(ligne)
            attribut = request.GET.get('attribut')
            if attribut:
                if attribut not in profil['attributs']:
                    return JsonResponse({'error': f'ATTRIBUT_INCONNU: « {attribut} »'},
                                        status=status.HTTP_400_BAD_REQUEST)
                lu = profil_attribut(ligne, attribut)
                profil['attributs'][attribut] = lu['attribut']
                profil['features'] = lu['objets']
        except ErreurFlux as exc:
            return JsonResponse({'error': f'WFS_ERROR: {exc}'}, status=exc.statut)
        return JsonResponse({'name': ligne.get('name'), 'type': 'wfs', 'features_count': None,
                             'profil': profil}, status=status.HTTP_200_OK)

    return JsonResponse({
        'name': ligne.get('name'),
        'type': ligne.get('type') or 'geojson',
        'features_count': ligne.get('features_count'),
        # `None` et non un profil vide : une carte importée avant l'import par
        # lots n'a pas de profil, et le paramétrage doit pouvoir le dire.
        'profil': lire_json(ligne, 'profil', None),
    }, status=status.HTTP_200_OK)
