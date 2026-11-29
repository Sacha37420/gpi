from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from django.db import connection
import psycopg2.sql as sql
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Database import BDD_schema_cache as schema_cache
from ...Utils.autorized import autorization
from .map_lots import table_valide
from .map_registre import (
    calculer_profil, colonnes_de_lot_presentes, compter_features, enregistrer_profil, identifiant,
)

map_param = openapi.Parameter(
    name='map_name',
    in_=openapi.IN_QUERY,
    description='Nom de la carte à supprimer',
    type=openapi.TYPE_STRING,
    required=True
)
lot_param = openapi.Parameter(
    name='lot',
    in_=openapi.IN_QUERY,
    description=("Lot (spa_id) à supprimer seul. Absent : toute la carte. Le dernier lot "
                 "supprimé emporte la carte."),
    type=openapi.TYPE_STRING,
    required=False
)

@swagger_auto_schema(
    method='delete',
    manual_parameters=[map_param, lot_param],
    responses={
        200: openapi.Response(
            description="Carte supprimée avec succès",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'success': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'name': openapi.Schema(type=openapi.TYPE_STRING),
                    'table_name': openapi.Schema(type=openapi.TYPE_STRING),
                    'features_deleted': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'registry_rows_removed': openapi.Schema(
                        type=openapi.TYPE_INTEGER,
                        description="Nombre de lignes de registre supprimées (>1 si des doublons existaient pour ce nom)"
                    )
                }
            )
        ),
        400: openapi.Response(
            description="Paramètre manquant",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        ),
        401: openapi.Response(
            description="Non autorisé",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        ),
        404: openapi.Response(
            description="Carte non trouvée",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        ),
        500: openapi.Response(
            description="Erreur serveur",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        )
    },
    tags=['Cartes']
)
@api_view(['DELETE'])
def delete_map(request):
    # Vérification des autorisations (admin uniquement, comme pour mapadd)
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse(
            {'error': 'Utilisateur non autorisé'},
            status=status.HTTP_401_UNAUTHORIZED
        )

    map_name = request.GET.get('map_name')
    if not map_name:
        return JsonResponse(
            {'error': 'MISSING_PARAMETERS: map_name est requis'},
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        # Récupération de la carte depuis le registre
        DB_map = database('map')
        map_records = DB_map.get_rows_from_attr('name', map_name)

        if not map_records:
            return JsonResponse(
                {'error': f'MAP_NOT_FOUND: Aucune carte trouvée avec le nom "{map_name}"'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Une course de création concurrente lors d'un upload par paquets (cf.
        # map_add.py) peut avoir laissé plusieurs lignes de registre pour le
        # même nom, toutes pointant vers la même table_name : on les nettoie
        # toutes, pas seulement la première, pour ne jamais laisser une ligne
        # orpheline référencer une table qui vient d'être supprimée.
        table_names = sorted({r['name_table'] for r in map_records if r.get('name_table')})

        # Un lot seul : la carte d'inondation dont on retire un département.
        # Les autres lots restent, et le profil est recalculé sans celui-ci.
        lot = (request.GET.get('lot') or '').strip()
        if lot:
            reponse = _supprimer_un_lot(map_name, lot, table_names, map_records)
            if reponse is not None:
                return reponse

        # Comptage des features avant suppression (best-effort, informatif)
        features_deleted = 0
        for tn in table_names:
            try:
                features_deleted += compter_features(tn) if table_valide(tn) else 0
            except Exception:
                pass

        # Suppression de toutes les lignes du registre 'map' pour ce nom
        for map_info in map_records:
            DB_map.delete_row(map_info['id'])

        # Suppression de chaque table de features distincte référencée
        with connection.cursor() as cur:
            for tn in table_names:
                query = sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(
                    sql.Identifier('pyabcd', tn)
                )
                cur.execute(query)
                schema_cache.invalidate('pyabcd', tn)

    except Exception as e:
        return JsonResponse(
            {'error': f'DATABASE_ERROR: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

    return JsonResponse(
        {
            'success': True,
            'name': map_name,
            'lot': None,
            'carte_supprimee': True,
            'table_name': table_names[0] if table_names else None,
            'features_deleted': features_deleted,
            'registry_rows_removed': len(map_records)
        },
        status=status.HTTP_200_OK
    )


def _supprimer_un_lot(map_name, lot, table_names, map_records):
    """Retire un lot de la carte. Rend `None` quand c'était le dernier : c'est
    alors toute la carte que l'appelant supprime, une carte vide n'ayant plus
    rien à offrir à la liste des fonds."""
    if len(table_names) != 1 or not table_valide(table_names[0]):
        return JsonResponse({'error': 'INVALID_TABLE: carte sans table de features exploitable'},
                            status=status.HTTP_400_BAD_REQUEST)
    table = table_names[0]
    if not database(table).check().exist() or not colonnes_de_lot_presentes(table):
        return JsonResponse({'error': f'LOT_NOT_FOUND: la carte « {map_name} » n\'a pas de lots'},
                            status=status.HTTP_404_NOT_FOUND)

    cible = sql.SQL("spa_id = %s")
    du_lot = compter_features(table, cible, [lot])
    if du_lot == 0:
        return JsonResponse({'error': f'LOT_NOT_FOUND: aucun lot « {lot} » dans « {map_name} »'},
                            status=status.HTTP_404_NOT_FOUND)
    if compter_features(table) == du_lot:
        return None

    database(table).execute(
        sql.SQL("DELETE FROM {} WHERE spa_id = %s").format(identifiant(table)), [lot]
    )
    profil = calculer_profil(table)
    ligne = sorted(map_records, key=lambda l: l.get('id') or 0)[0]
    enregistrer_profil(ligne, profil)
    return JsonResponse(
        {
            'success': True,
            'name': map_name,
            'lot': lot,
            'carte_supprimee': False,
            'table_name': table,
            'features_deleted': du_lot,
            'features_restantes': profil.get('features', 0),
            'lots': profil.get('lots', {}),
            'registry_rows_removed': 0
        },
        status=status.HTTP_200_OK
    )
