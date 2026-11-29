# -*- coding: utf-8 -*-
"""
Endpoint : déplace un bâtiment — réel **et** potentiel — en une transaction.

**Pourquoi un endpoint dédié et non `/v1/valueset`.** Rien n'interdit d'écrire
`_latitude_` par la porte générique, et c'est bien le problème : un bâtiment
qui porte un enregistrement potentiel (triplet suffixé `_POT`, cf.
`Utils/access_key_decorator.get_bat_id_from_key`) a **deux** lignes à déplacer.
Deux appels depuis le navigateur, ou deux UPDATE sans transaction, laissent le
réel et le potentiel à deux endroits différents dès que le second échoue — et
plus rien ensuite ne dit lequel des deux est juste. Ici les deux lignes sont
écrites dans un seul `transaction.atomic()`, et un échec n'en déplace aucune.

**La provenance est manuelle, et c'est ce qui protège la coordonnée.** Un
glissement à la souris est une saisie humaine : `provenance.ORIGINE_MANUELLE`
l'enregistre comme telle, et `WriteGuard.peut_ecraser` refusera ensuite de
l'écraser par un géocodage automatique. Sans cette ligne, le prochain parcours
d'enrichissement remettrait le point au centroïde de l'adresse.

**Le déplacement n'est pas ouvert par défaut.** Il faut que le template de
page carte du groupe porte `deplacement.actif = true` : « deux groupes n'ont
pas la même maturité de donnée », et un réglage que seule l'interface
respecterait ne serait pas un réglage. Le refus dit comment l'activer.

**Rôle CONTRIBUTEUR** : c'est une saisie de valeur, à l'unité, comme le
formulaire bâtiment.
"""
import json
import logging

from django.db import transaction
from django.http import JsonResponse
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema

from ...Database.BDD import database
from ...enrichment import provenance as prov
from ...enrichment.columns import resoudre
from ...Utils.autorized import autorization, current_email
from ...Utils.identifiants import L_identifiants
from ...Utils.Text import simplify

logger = logging.getLogger(__name__)

#: Suffixe des trois identifiants d'un enregistrement potentiel. Même valeur
#: que `access_key_decorator.get_bat_id_from_key` : un seul endroit devrait la
#: porter, mais la dupliquer ici évite d'importer un décorateur d'API pour une
#: constante.
SUFFIXE_POTENTIEL = "_POT"


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'bat_id', 'latitude', 'longitude'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'bat_id': openapi.Schema(type=openapi.TYPE_INTEGER,
                                     description="Bâtiment réel ou potentiel : les deux sont déplacés"),
            'latitude': openapi.Schema(type=openapi.TYPE_NUMBER, description='Degrés décimaux, -90 à 90'),
            'longitude': openapi.Schema(type=openapi.TYPE_NUMBER, description='Degrés décimaux, -180 à 180'),
        }
    ),
    responses={
        200: openapi.Response(
            description="Position écrite sur les lignes concernées",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'message': openapi.Schema(type=openapi.TYPE_STRING),
                    'bat_ids': openapi.Schema(
                        type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_INTEGER),
                        description="Lignes déplacées : le bâtiment, et son potentiel s'il existe"
                    ),
                    'potentiel_deplace': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'colonnes': openapi.Schema(type=openapi.TYPE_OBJECT),
                }
            )
        ),
        400: openapi.Response(description="Paramètres invalides, ou parc sans colonnes de position"),
        401: openapi.Response(description="Utilisateur non autorisé"),
        403: openapi.Response(description="Rôle CONTRIBUTEUR requis, ou déplacement non activé pour ce groupe"),
    },
    tags=['Bâtiments']
)
@api_view(['POST'])
@parser_classes([JSONParser])
def set_building_position(request):
    try:
        group_id = int(request.data.get('group_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'MISSING_OR_INVALID_GROUP_ID'},
                            status=status.HTTP_400_BAD_REQUEST)
    try:
        bat_id = int(request.data.get('bat_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'MISSING_OR_INVALID_BAT_ID'},
                            status=status.HTTP_400_BAD_REQUEST)

    latitude, longitude, erreur = _coordonnees(request.data)
    if erreur:
        return JsonResponse({'error': erreur}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(current_email(request))
    if not A.group(group_id):
        return JsonResponse({'error': 'Utilisateur non autorisé'},
                            status=status.HTTP_401_UNAUTHORIZED)
    if not A.contributeur():
        return JsonResponse({'error': 'Accès refusé : rôle CONTRIBUTEUR requis'},
                            status=status.HTTP_403_FORBIDDEN)

    groups = database("usergroup").get_rows_from_attr("id", group_id)
    if not groups or "tablename" not in groups[0]:
        return JsonResponse({'error': 'Groupe inconnu ou tablename manquant'},
                            status=status.HTTP_400_BAD_REQUEST)
    group_basename = groups[0]["tablename"]

    if not _deplacement_actif(groups[0]):
        return JsonResponse(
            {'error': 'DEPLACEMENT_DESACTIVE',
             'message': "Le déplacement d'un point à la souris n'est pas activé pour ce "
                        "groupe. Un administrateur l'active dans le paramétrage de la page "
                        "carte (déplacement des points)."},
            status=status.HTTP_403_FORBIDDEN,
        )

    DB_inputs = database(f"{group_basename}inputs")
    if not DB_inputs.check().exist():
        return JsonResponse({'error': 'Tables du groupe inexistantes'},
                            status=status.HTTP_400_BAD_REQUEST)

    colonnes = resoudre(DB_inputs.get_columns())
    if "latitude" not in colonnes or "longitude" not in colonnes:
        return JsonResponse(
            {'error': 'COLONNES_DE_POSITION_ABSENTES',
             'message': "Ce parc ne porte pas les colonnes « _latitude_ » et "
                        "« _longitude_ » : il n'y a pas de position à écrire."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    lignes = DB_inputs.get_rows_from_attr("id", bat_id)
    if not lignes:
        return JsonResponse({'error': "Ce bâtiment n'existe pas dans ce groupe"},
                            status=status.HTTP_400_BAD_REQUEST)

    cibles = _lignes_a_deplacer(DB_inputs, lignes[0])

    entree = prov.entree(prov.ORIGINE_MANUELLE, voie=prov.VOIE_DEPLACEMENT_CARTE,
                         libelle_source="glissement du point sur la carte")
    try:
        # Une seule transaction pour les deux lignes **et** leur provenance :
        # une position écrite sans sa provenance serait réécrasable par le
        # prochain enrichissement, ce qui annulerait le geste de l'utilisateur
        # sans que personne ne l'ait demandé.
        with transaction.atomic():
            for identifiant in cibles:
                DB_inputs.update_row(identifiant, {
                    colonnes["latitude"]: latitude,
                    colonnes["longitude"]: longitude,
                })
            prov.ecrire(group_basename, {
                identifiant: {colonnes["latitude"]: entree, colonnes["longitude"]: entree}
                for identifiant in cibles
            })
    except Exception as e:
        logger.exception("Déplacement impossible (group=%s, bat=%s)", group_id, bat_id)
        return JsonResponse(
            {'error': f"Écriture de la position impossible, rien n'a été déplacé : {e}"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    return JsonResponse({
        'message': 'OK',
        'bat_ids': cibles,
        'potentiel_deplace': len(cibles) > 1,
        'colonnes': {'latitude': colonnes["latitude"], 'longitude': colonnes["longitude"]},
    }, status=status.HTTP_200_OK)


def _coordonnees(donnees):
    """Lit et borne la position. Rend `(latitude, longitude, erreur)`.

    Les bornes ne sont pas une coquetterie : une longitude et une latitude
    inversées donnent un point plausible pour le navigateur et un bâtiment en
    mer pour la base.
    """
    try:
        latitude = float(donnees.get('latitude'))
        longitude = float(donnees.get('longitude'))
    except (TypeError, ValueError):
        return None, None, 'LATITUDE_OU_LONGITUDE_INVALIDE'
    if not -90 <= latitude <= 90:
        return None, None, 'LATITUDE_HORS_BORNES'
    if not -180 <= longitude <= 180:
        return None, None, 'LONGITUDE_HORS_BORNES'
    return latitude, longitude, None


def _deplacement_actif(group_row):
    """Le template de page carte du groupe autorise-t-il le déplacement ?

    Faux par défaut : sans template, ou sans bloc `deplacement`, la fonction
    est fermée. Un réglage d'activation doit s'activer.
    """
    brut = group_row.get('maptemplate')
    if not brut:
        return False
    if isinstance(brut, str):
        try:
            brut = json.loads(brut)
        except ValueError:
            logger.info("groupe %s : maptemplate illisible", group_row.get('id'))
            return False
    if not isinstance(brut, dict):
        return False
    return bool((brut.get('deplacement') or {}).get('actif'))


def _lignes_a_deplacer(DB_inputs, ligne):
    """Identifiants des lignes à déplacer : le bâtiment et son jumeau.

    Le lien réel ↔ potentiel est porté par le triplet, dont les trois
    composantes du potentiel sont suffixées `_POT`. On raisonne donc sur le
    triplet **de base**, obtenu en retirant le suffixe, ce qui rend le geste
    identique qu'on ait saisi le point réel ou le potentiel.

    Un triplet incomplet ne fait pas échouer le déplacement : la ligne saisie
    est déplacée seule, ce qui vaut mieux que de refuser de bouger un point
    mal identifié.
    """
    cibles = [ligne['id']]

    colonnes_triplet = {nom: simplify(nom) for nom in L_identifiants}
    base = {}
    for colonne in colonnes_triplet.values():
        valeur = ligne.get(colonne)
        if valeur in (None, ""):
            return cibles
        base[colonne] = str(valeur).removesuffix(SUFFIXE_POTENTIEL)

    # Si la ligne saisie est le potentiel, le jumeau est le réel, et
    # réciproquement : le suffixe à chercher est l'inverse de celui qu'on a.
    deja_potentiel = str(ligne.get(colonnes_triplet[L_identifiants[0]])).endswith(
        SUFFIXE_POTENTIEL
    )
    suffixe = "" if deja_potentiel else SUFFIXE_POTENTIEL

    try:
        jumelles = DB_inputs.get_rows_where(
            [[colonne, "=", f"{valeur}{suffixe}"] for colonne, valeur in base.items()]
        )
    except Exception:
        logger.exception("Recherche du jumeau potentiel impossible")
        return cibles

    for jumelle in jumelles or []:
        if jumelle.get('id') and jumelle['id'] not in cibles:
            cibles.append(jumelle['id'])
    return cibles
