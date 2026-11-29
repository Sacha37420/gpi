# -*- coding: utf-8 -*-
"""
Endpoint : clôt l'import d'un lot d'une carte GeoJSON (ADMIN).

Appelé une fois, après que tous les paquets de l'import ont répondu
(`/v1/mapadd`). Deux issues seulement, et c'est tout l'intérêt :

- **l'import est complet** : l'ancienne version du lot est supprimée, les
  autres lots de la carte ne sont pas touchés, puis le profil des attributs et
  le compte de features sont recalculés sur toute la carte ;
- **un paquet manque** : l'import est **annulé** — les features qu'il a
  insérées sont retirées — et l'ancienne version du lot reste en place. Un
  import à moitié fait ne remplace jamais un lot complet.

Pourquoi ne pas remplacer le lot dès le premier paquet : les paquets arrivent
en parallèle et dans le désordre, et un paquet en échec laisserait un lot à
moitié vide sans que rien ne le signale.
"""
from django.http import JsonResponse
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
import psycopg2.sql as sql

from ...Database.BDD import database
from ...Utils.autorized import autorization
from .map_lots import import_id_valide, lot_valide, paquets_manquants, table_valide
from .map_registre import (
    calculer_profil, colonnes_de_lot_presentes, compter_features, enregistrer_profil,
    identifiant, ligne_de_carte, oublier_import, paquets_recus, supprimer_carte_si_vide,
)

#: Borne haute du nombre de paquets annoncé : 100 features par paquet, soit
#: plusieurs millions de features. Au-delà, c'est une erreur d'appel.
MAX_PAQUETS = 100000


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['name', 'lot', 'import_id', 'paquets'],
        properties={
            'name': openapi.Schema(type=openapi.TYPE_STRING, description='Nom de la carte'),
            'lot': openapi.Schema(type=openapi.TYPE_STRING, description='Lot (spa_id) importé'),
            'import_id': openapi.Schema(type=openapi.TYPE_STRING, description="Identifiant de l'import"),
            'paquets': openapi.Schema(type=openapi.TYPE_INTEGER, description='Nombre de paquets envoyés'),
        }
    ),
    responses={
        200: openapi.Response(description="Lot remplacé, profil recalculé"),
        400: openapi.Response(description="Paramètre manquant ou invalide"),
        401: openapi.Response(description="Admin requis"),
        404: openapi.Response(description="Carte inconnue"),
        409: openapi.Response(description="Import incomplet ou vide : annulé, l'ancienne version du lot est "
                                          "conservée — ou la carte retirée si elle n'avait aucun autre lot "
                                          "(`carte_retiree`)"),
    },
    tags=['Cartes']
)
@api_view(['POST'])
@parser_classes([JSONParser])
def finalize_geojson(request):
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    nom = request.data.get('name')
    lot = (request.data.get('lot') or '').strip()
    import_id = (request.data.get('import_id') or '').strip()
    try:
        paquets = int(request.data.get('paquets'))
    except (TypeError, ValueError):
        paquets = 0

    if not nom or not lot_valide(lot) or not import_id_valide(import_id):
        return JsonResponse({'error': 'MISSING_OR_INVALID_PARAMETERS: name, lot et import_id sont requis'},
                            status=status.HTTP_400_BAD_REQUEST)
    if not 1 <= paquets <= MAX_PAQUETS:
        return JsonResponse({'error': f'INVALID_PAQUETS: entre 1 et {MAX_PAQUETS}'},
                            status=status.HTTP_400_BAD_REQUEST)

    ligne = ligne_de_carte(nom)
    if ligne is None:
        return JsonResponse({'error': f'MAP_NOT_FOUND: aucune carte « {nom} »'},
                            status=status.HTTP_404_NOT_FOUND)
    table = ligne.get('name_table')
    if not table_valide(table):
        return JsonResponse({'error': f'INVALID_TABLE: table de carte inattendue ({table!r})'},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    DB = database(table)
    cible = identifiant(table)
    table_prete = DB.check().exist() and colonnes_de_lot_presentes(table)

    def annuler(code, constat, **details):
        """Retire ce que l'import a inséré : l'ancienne version du lot reste.

        Le premier import d'une carte a créé sa ligne de registre avant toute
        feature : s'il est annulé, la carte ne doit pas rester dans la liste
        des fonds, vide. Le message le dit alors : annoncer « l'ancienne
        version est conservée » laissait croire que la carte existait, et
        l'import suivant était pris pour un ajout à une carte en place.
        """
        if table_prete:
            DB.execute(sql.SQL("DELETE FROM {} WHERE import_id = %s").format(cible), [import_id])
        oublier_import(import_id)
        carte_retiree = supprimer_carte_si_vide(nom, table)
        suite = (f"la carte « {nom} », qui n'avait aucun autre lot, est retirée de la liste des fonds"
                 if carte_retiree else f"l'ancienne version du lot « {lot} » est conservée")
        return JsonResponse({'error': code, 'message': f"{constat} ; {suite}", 'carte_retiree': carte_retiree,
                             **details}, status=status.HTTP_409_CONFLICT)

    # Même verrou que map_add : deux finalisations de la même carte ne
    # s'entrelacent pas, et un paquet retardataire de cette carte attend.
    DB.execute("SELECT pg_advisory_lock(hashtext(%s))", [table])
    try:
        recus = paquets_recus(import_id, table)
        manquants = paquets_manquants(paquets, list(recus))
        if manquants:
            return annuler(
                'IMPORT_INCOMPLET',
                f"{len(manquants)} paquet(s) sur {paquets} ne sont pas arrivés",
                paquets_manquants=manquants[:50], nombre_paquets_manquants=len(manquants),
            )

        nouvelles = compter_features(table, sql.SQL("import_id = %s"), [import_id]) if table_prete else 0
        if nouvelles == 0:
            ecartees = sum(e for _, e in recus.values())
            return annuler(
                'IMPORT_VIDE',
                f"Aucune feature valide dans cet import ({ecartees} écartée(s))",
            )

        # Tous les paquets d'un import portent le même lot : s'ils en portent
        # un autre, l'appel ne décrit pas cet import.
        lots_importes = {r[0] for r in DB.executeall(
            sql.SQL("SELECT DISTINCT spa_id FROM {} WHERE import_id = %s").format(cible),
            [import_id],
        )}
        if lots_importes != {lot}:
            return JsonResponse(
                {'error': 'LOT_INCOHERENT',
                 'message': f"Les paquets de cet import portent le(s) lot(s) {sorted(map(str, lots_importes))}, "
                            f"pas « {lot} »."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        remplacees = DB.executeone(
            sql.SQL(
                "WITH supprimees AS (DELETE FROM {} WHERE spa_id = %s "
                "AND import_id IS DISTINCT FROM %s RETURNING 1) SELECT COUNT(*) FROM supprimees"
            ).format(cible),
            [lot, import_id],
        )[0]
        ecartees = sum(e for _, e in recus.values())
        oublier_import(import_id)

        profil = calculer_profil(table)
        enregistrer_profil(ligne, profil)
    finally:
        DB.execute("SELECT pg_advisory_unlock(hashtext(%s))", [table])

    return JsonResponse(
        {
            'success': True,
            'name': nom,
            'lot': lot,
            'features_lot': nouvelles,
            'features_ecartees': ecartees,
            'features_remplacees': int(remplacees),
            'features_total': profil.get('features', 0),
            'lots': profil.get('lots', {}),
            'attributs': sorted(profil.get('attributs', {}).keys()),
        },
        status=status.HTTP_200_OK,
    )
