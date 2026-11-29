# -*- coding: utf-8 -*-
"""
Endpoint : les règles cartographiques par défaut, communes à tous les groupes.

- `GET` (utilisateur authentifié) : toutes les règles par défaut, de tous les
  fonds ;
- `POST` (ADMIN) : ajoute une règle aux règles par défaut — ou remplace celle
  qui écrivait déjà la même donnée depuis le même fond ;
- `DELETE` (ADMIN) : retire une règle des règles par défaut, pour tous.

**Où elles vivent.** Avec leur fond, dans le registre des cartes (colonne
`regles_defaut`) : supprimer un fond emporte ses règles par défaut, et une
règle par défaut ne peut pas survivre au fond qu'elle lit.

**Ce que fait un groupe.** Sa règle sur le même couple (fond, donnée)
remplace la règle par défaut *pour lui seul* ; il peut aussi en retirer une
de ses règles sans la redéfinir (`$.regles_defaut_retirees` de son template).
Rien de cela ne passe par ici : un groupe ne modifie les règles par défaut que
par le geste explicite d'y ajouter la sienne.
"""
import json

from django.http import JsonResponse
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser

from ...Database.BDD import database
from ...display.regles_carto import (
    cle_de_regle, ranger_regle_defaut, retirer_regle_defaut, verifier_regle_defaut,
)
from ...Utils.autorized import autorization, current_email
from ..groups.group_catalogue import noms_de_cartes
from .map_registre import assurer_colonnes_registre, ligne_de_carte, lire_json

COLONNE = "regles_defaut"
#: Verrou des écritures : deux administrateurs qui ajoutent une règle au même
#: fond ne doivent pas s'écraser (lecture, modification, écriture).
VERROU = "map_regles_defaut"


def lire_regles_defaut():
    """Toutes les règles par défaut, la source de chacune étant le nom de son fond."""
    DB_map = database("map")
    if not DB_map.check().exist():
        return []
    vus = set()
    regles = []
    for ligne in sorted(DB_map.get_all_rows() or [], key=lambda l: l.get("id") or 0):
        nom = ligne.get("name")
        if not nom or nom in vus:
            continue
        vus.add(nom)
        for regle in lire_json(ligne, COLONNE, []) or []:
            if isinstance(regle, dict):
                # La source est celle du fond qui porte la règle, quoi qu'elle
                # dise : une carte renommée ne doit pas garder des règles qui
                # désignent l'ancien nom.
                regles.append(dict(regle, source=nom))
    return regles


@swagger_auto_schema(
    method='get',
    responses={200: openapi.Response(description="Les règles par défaut de tous les fonds")},
    tags=['Cartes'],
)
@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT, required=['regle'],
        properties={'regle': openapi.Schema(type=openapi.TYPE_OBJECT, description='La règle, complète')},
    ),
    responses={
        200: openapi.Response(description="Règle ajoutée ou remplacée"),
        400: openapi.Response(description="Règle refusée (erreurs du gardien)"),
        404: openapi.Response(description="Fond inconnu"),
    },
    tags=['Cartes'],
)
@swagger_auto_schema(
    method='delete',
    manual_parameters=[
        openapi.Parameter('source', openapi.IN_QUERY, type=openapi.TYPE_STRING, required=True),
        openapi.Parameter('cible', openapi.IN_QUERY, type=openapi.TYPE_STRING, required=False,
                          description="Donnée écrite ; vide pour une règle qui n'écrit rien"),
        openapi.Parameter('nom', openapi.IN_QUERY, type=openapi.TYPE_STRING, required=False,
                          description="Nom d'une règle qui n'écrit rien (à défaut, son attribut)"),
    ],
    responses={200: openapi.Response(description="Règle retirée"), 404: openapi.Response(description="Inconnue")},
    tags=['Cartes'],
)
@api_view(['GET', 'POST', 'DELETE'])
@parser_classes([JSONParser])
def map_regles_defaut(request):
    if request.method == 'GET':
        if not current_email(request):
            return JsonResponse({'error': 'Authentification requise'}, status=status.HTTP_401_UNAUTHORIZED)
        return JsonResponse({'regles': lire_regles_defaut()}, status=status.HTTP_200_OK)

    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    if request.method == 'POST':
        return _ajouter(request.data.get('regle'))
    return _retirer((request.GET.get('source') or '').strip(), (request.GET.get('cible') or '').strip(),
                    (request.GET.get('nom') or '').strip())


def _ajouter(regle):
    erreurs, avertissements = verifier_regle_defaut(regle, cartes=noms_de_cartes())
    if erreurs:
        return JsonResponse({'error': 'REGLE_INVALIDE', 'details': erreurs},
                            status=status.HTTP_400_BAD_REQUEST)
    source = regle['source'].strip()
    ligne = ligne_de_carte(source)
    if ligne is None:
        return JsonResponse({'error': f'MAP_NOT_FOUND: aucun fond « {source} »'},
                            status=status.HTTP_404_NOT_FOUND)

    DB_map = database("map")
    DB_map.execute("SELECT pg_advisory_lock(hashtext(%s))", [VERROU])
    try:
        assurer_colonnes_registre(DB_map)
        actuelle = ligne_de_carte(source)
        existantes = lire_json(actuelle, COLONNE, [])
        regles, remplacee = ranger_regle_defaut(existantes, dict(regle, source=source))
        DB_map.update_row(actuelle["id"], {COLONNE: json.dumps(regles, ensure_ascii=False)})
    finally:
        DB_map.execute("SELECT pg_advisory_unlock(hashtext(%s))", [VERROU])

    partie = cle_de_regle(regle)[1]
    rangee = next(r for r in regles if cle_de_regle(r)[1] == partie)
    return JsonResponse(
        {'regle': rangee, 'remplacee': remplacee, 'avertissements': avertissements},
        status=status.HTTP_200_OK,
    )


def _retirer(source, cible, nom=''):
    """Retire la règle par défaut de cette clé : (fond, donnée écrite), ou (fond, nom)
    pour une règle qui n'écrit rien."""
    if not source or not (cible or nom):
        return JsonResponse({'error': 'MISSING_PARAMETERS: source, et cible ou nom, sont requis'},
                            status=status.HTTP_400_BAD_REQUEST)
    ligne = ligne_de_carte(source)
    if ligne is None:
        return JsonResponse({'error': f'MAP_NOT_FOUND: aucun fond « {source} »'},
                            status=status.HTTP_404_NOT_FOUND)

    DB_map = database("map")
    DB_map.execute("SELECT pg_advisory_lock(hashtext(%s))", [VERROU])
    try:
        actuelle = ligne_de_carte(source)
        regles, retiree = retirer_regle_defaut(lire_json(actuelle, COLONNE, []), cible, nom)
        if retiree:
            DB_map.update_row(actuelle["id"], {COLONNE: json.dumps(regles, ensure_ascii=False)})
    finally:
        DB_map.execute("SELECT pg_advisory_unlock(hashtext(%s))", [VERROU])

    if not retiree:
        return JsonResponse({'error': f'RULE_NOT_FOUND: aucune règle par défaut de « {source} » '
                                      f'vers « {cible or nom} »'},
                            status=status.HTTP_404_NOT_FOUND)
    return JsonResponse({'success': True, 'source': source, 'cible': cible, 'nom': nom},
                        status=status.HTTP_200_OK)
