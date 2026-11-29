# -*- coding: utf-8 -*-
"""
Endpoints : les données affichables sur les points des bâtiments.

- `GET /v1/mapdonneescatalogue?group_id=` (authentifié) : les entrées et les
  indicateurs de chaque méthode du groupe, l'indicateur final marqué. C'est
  ce que le paramétrage propose de rendre affichable ;
- `GET /v1/mapdonneesdefaut` (authentifié) : les données affichables par
  défaut, communes à tous les groupes ;
- `POST /v1/mapdonneesdefaut` (ADMIN) `{donnee}` : en ajoute une, ou remplace
  celle du même nom ;
- `DELETE /v1/mapdonneesdefaut?nom=` (ADMIN) : en retire une, pour tous.

**Pourquoi un catalogue à part de `/v1/valuedatas`.** En vue toutes méthodes,
celui-ci fusionne les entrées par nom et ne rend que l'indicateur final de
chaque méthode : le paramétrage, lui, doit voir toutes les données de toutes
les méthodes, et savoir de laquelle chacune vient. Les analyses et les filtres
se servent de `/v1/valuedatas` tel qu'il est : on n'y touche pas.

**L'indicateur final** est celui de `/v1/valuedatas` (`indicateur_final`) : la
page carte, en vue toutes méthodes, propose exactement ceux qu'il rend.

**Où vivent les valeurs par défaut.** Dans une table à elles,
`carte_donnees_defaut`, en une ligne : la liste entière, dans l'ordre des
ajouts. Ce n'est pas le registre des cartes — une donnée affichée n'appartient
à aucun fond.
"""
import json
import logging

from django.http import JsonResponse
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser

from ...Database.BDD import database
from ...display.donnees_batiments import (
    ranger_donnee_defaut, retirer_donnee_defaut, verifier_donnee_defaut,
)
from ...Utils.autorized import autorization, current_email
from ..groups.group_catalogue import kind_ids_du_groupe
from ..values.indicateur_final import indicateur_final, indicateurs_dans_l_ordre

logger = logging.getLogger(__name__)

TABLE_DEFAUTS = "carte_donnees_defaut"
#: Verrou des écritures : deux administrateurs qui ajoutent une donnée en même
#: temps ne doivent pas s'écraser (lecture, modification, écriture).
VERROU = "carte_donnees_defaut"


def _json(brut, defaut):
    if not brut:
        return defaut
    if not isinstance(brut, str):
        return brut
    try:
        return json.loads(brut)
    except (TypeError, ValueError):
        return defaut


def _type_indicateur(nom):
    """Le type d'un indicateur, comme `/v1/valuedatas` le donne."""
    return "str" if "conseil" in (nom or "").lower() else "float"


# ── Catalogue ────────────────────────────────────────────────────────────────


def catalogue_du_groupe(group_row):
    """Les méthodes du groupe, chacune avec ses entrées et ses indicateurs."""
    noms_kinds = {k.get("id"): k.get("name") for k in database("kind").get_all_rows() or []}
    DB_inputs = database("inputs")
    DB_indicators = database("indicators")

    methodes = []
    for kind_id in kind_ids_du_groupe(group_row):
        entrees = [
            {"name": ligne["name"], "type": ligne.get("type") or ""}
            for ligne in sorted(DB_inputs.get_rows_from_attr("kind_id", kind_id) or [],
                                key=lambda l: l.get("id") or 0)
            if ligne.get("name")
        ]
        indicateurs_bruts = indicateurs_dans_l_ordre(DB_indicators.get_rows_from_attr("kind_id", kind_id))
        final = indicateur_final(indicateurs_bruts)
        indicateurs = [
            {
                "name": ligne["name"],
                "type": _type_indicateur(ligne["name"]),
                "seuils": _json(ligne.get("seuils"), None),
                "sens": ligne.get("sens"),
                "titres": _json(ligne.get("titres"), None),
                "final": ligne is final,
            }
            for ligne in indicateurs_bruts
            if ligne.get("name")
        ]
        methodes.append({
            "id": kind_id,
            "nom": noms_kinds.get(kind_id) or f"Méthode {kind_id}",
            "entrees": entrees,
            "indicateurs": indicateurs,
        })
    return sorted(methodes, key=lambda m: str(m["nom"]))


@swagger_auto_schema(
    method='get',
    manual_parameters=[
        openapi.Parameter('group_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
    ],
    responses={
        200: openapi.Response(description="Les entrées et indicateurs de chaque méthode du groupe"),
        400: openapi.Response(description="Groupe manquant ou inconnu"),
    },
    tags=['Cartes'],
)
@api_view(['GET'])
def map_donnees_catalogue(request):
    if not current_email(request):
        return JsonResponse({'error': 'Authentification requise'}, status=status.HTTP_401_UNAUTHORIZED)
    try:
        group_id = int(request.GET.get('group_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'INVALID_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    groupes = database("usergroup").get_rows_from_attr("id", group_id)
    if not groupes:
        return JsonResponse({'error': 'GROUP_NOT_FOUND'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        return JsonResponse({'methodes': catalogue_du_groupe(groupes[0])}, status=status.HTTP_200_OK)
    except Exception as e:
        logger.exception("Catalogue des données du groupe %s illisible", group_id)
        return JsonResponse({'error': f'INTERNAL_ERROR: {e}'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# ── Valeurs par défaut ───────────────────────────────────────────────────────


def lire_donnees_defaut():
    """`(données, ligne)` : la liste des données par défaut, et la ligne qui la porte."""
    DB = database(TABLE_DEFAUTS)
    if not DB.check().exist():
        return [], None
    lignes = sorted(DB.get_all_rows() or [], key=lambda l: l.get("id") or 0)
    if not lignes:
        return [], None
    ligne = lignes[0]
    donnees = _json(ligne.get("donnees"), [])
    return [d for d in donnees if isinstance(d, dict)] if isinstance(donnees, list) else [], ligne


def _ecrire_donnees_defaut(donnees, ligne):
    DB = database(TABLE_DEFAUTS)
    texte = json.dumps(donnees, ensure_ascii=False)
    if ligne is None:
        DB.add_row({"donnees": texte})
    else:
        DB.update_row(ligne["id"], {"donnees": texte})


@swagger_auto_schema(
    method='get',
    responses={200: openapi.Response(description="Les données affichables par défaut")},
    tags=['Cartes'],
)
@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT, required=['donnee'],
        properties={'donnee': openapi.Schema(type=openapi.TYPE_OBJECT, description='La donnée affichée')},
    ),
    responses={
        200: openapi.Response(description="Donnée ajoutée ou remplacée"),
        400: openapi.Response(description="Donnée refusée (erreurs du gardien)"),
    },
    tags=['Cartes'],
)
@swagger_auto_schema(
    method='delete',
    manual_parameters=[openapi.Parameter('nom', openapi.IN_QUERY, type=openapi.TYPE_STRING, required=True)],
    responses={200: openapi.Response(description="Donnée retirée"), 404: openapi.Response(description="Inconnue")},
    tags=['Cartes'],
)
@api_view(['GET', 'POST', 'DELETE'])
@parser_classes([JSONParser])
def map_donnees_defaut(request):
    if request.method == 'GET':
        if not current_email(request):
            return JsonResponse({'error': 'Authentification requise'}, status=status.HTTP_401_UNAUTHORIZED)
        donnees, _ = lire_donnees_defaut()
        return JsonResponse({'donnees': donnees}, status=status.HTTP_200_OK)

    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    if request.method == 'POST':
        return _ajouter(request.data.get('donnee'))
    return _retirer((request.GET.get('nom') or '').strip())


def _ajouter(donnee):
    erreurs, avertissements = verifier_donnee_defaut(donnee)
    if erreurs:
        return JsonResponse({'error': 'DONNEE_INVALIDE', 'details': erreurs},
                            status=status.HTTP_400_BAD_REQUEST)
    donnee = dict(donnee, nom=donnee['nom'].strip())

    DB = database(TABLE_DEFAUTS)
    DB.execute("SELECT pg_advisory_lock(hashtext(%s))", [VERROU])
    try:
        existantes, ligne = lire_donnees_defaut()
        donnees, remplacee = ranger_donnee_defaut(existantes, donnee)
        _ecrire_donnees_defaut(donnees, ligne)
    finally:
        DB.execute("SELECT pg_advisory_unlock(hashtext(%s))", [VERROU])

    return JsonResponse(
        {'donnee': donnee, 'remplacee': remplacee, 'avertissements': avertissements},
        status=status.HTTP_200_OK,
    )


def _retirer(nom):
    if not nom:
        return JsonResponse({'error': 'MISSING_PARAMETERS: nom est requis'},
                            status=status.HTTP_400_BAD_REQUEST)
    DB = database(TABLE_DEFAUTS)
    DB.execute("SELECT pg_advisory_lock(hashtext(%s))", [VERROU])
    try:
        existantes, ligne = lire_donnees_defaut()
        donnees, retiree = retirer_donnee_defaut(existantes, nom)
        if retiree:
            _ecrire_donnees_defaut(donnees, ligne)
    finally:
        DB.execute("SELECT pg_advisory_unlock(hashtext(%s))", [VERROU])

    if not retiree:
        return JsonResponse({'error': f'DONNEE_INCONNUE: « {nom} » n\'est pas une donnée par défaut'},
                            status=status.HTTP_404_NOT_FOUND)
    return JsonResponse({'success': True, 'nom': nom}, status=status.HTTP_200_OK)
