from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.autorized import current_email
from .map_lots import table_valide
from .map_registre import compter_features, lire_json

@swagger_auto_schema(
    method='get',
    responses={
        200: openapi.Response(
            description="Liste des cartes disponibles avec métadonnées",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'maps': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                'id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID unique de la carte'),
                                'name': openapi.Schema(type=openapi.TYPE_STRING, description='Nom de la carte'),
                                'table_name': openapi.Schema(type=openapi.TYPE_STRING, description='Nom de la table des features'),
                                'type': openapi.Schema(type=openapi.TYPE_STRING, description='Type de source (geojson)'),
                                'crs': openapi.Schema(type=openapi.TYPE_STRING, description='Système de coordonnées'),
                                'lots': openapi.Schema(type=openapi.TYPE_OBJECT, description='Nombre de features par lot (spa_id)'),
                                'features_count': openapi.Schema(type=openapi.TYPE_INTEGER, description='Nombre de features dans la carte'),
                                'created_at': openapi.Schema(type=openapi.TYPE_STRING, description='Date de création (si disponible)'),
                                'updated_at': openapi.Schema(type=openapi.TYPE_STRING, description='Date de mise à jour (si disponible)')
                            }
                        )
                    ),
                    'total_maps': openapi.Schema(type=openapi.TYPE_INTEGER, description='Nombre total de cartes'),
                    'metadata': openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        properties={
                            'request_timestamp': openapi.Schema(type=openapi.TYPE_STRING),
                            'total_features_across_all_maps': openapi.Schema(type=openapi.TYPE_INTEGER),
                            'duplicate_registry_rows_removed': openapi.Schema(
                                type=openapi.TYPE_INTEGER,
                                description="Lignes de registre en doublon (même table_name) nettoyées automatiquement lors de cet appel"
                            )
                        }
                    )
                }
            )
        ),
        401: openapi.Response(
            description="Non autorisé",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        500: openapi.Response(
            description="Erreur serveur",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        )
    },
    tags=['Cartes']
)
@api_view(['GET'])
def list_maps(request):
    # Consultation du catalogue de cartes : ouverte à tout utilisateur
    # authentifié (principe « GUEST consulte »), mais plus aux porteurs de clé
    # d'accès. `@accept_access_key` laissait la clé publique d'UN bâtiment
    # lister toutes les cartes, et aucune page publique n'appelle cet endpoint.
    if not current_email(request):
        return JsonResponse({'error': 'Authentification requise'}, status=401)

    from datetime import datetime

    try:
        # Récupération de la liste des cartes
        DB_map = database('map')
        maps = DB_map.get_all_rows()

        if not maps:
            return JsonResponse({
                'maps': [],
                'total_maps': 0,
                'metadata': {
                    'request_timestamp': datetime.now().isoformat(),
                    'total_features_across_all_maps': 0,
                    'duplicate_registry_rows_removed': 0
                }
            }, status=status.HTTP_200_OK)

        # Déduplication automatique du registre : une course de création
        # concurrente lors d'un upload par paquets (cf. map_add.py, désormais
        # protégée par un verrou) a pu laisser plusieurs lignes pour la même
        # table_name. Elles portent toutes les mêmes métadonnées (name, crs) et
        # pointent vers LA MÊME table de features : on ne garde que la plus
        # ancienne (id le plus petit) et on supprime les lignes de registre en
        # trop. La table de features elle-même n'est jamais touchée ici.
        seen_table_names = set()
        deduped_maps = []
        duplicates_removed = 0
        for map_data in sorted(maps, key=lambda m: m.get('id') or 0):
            table_name = map_data.get('name_table')
            dedup_key = table_name or f"__id_{map_data.get('id')}"
            if dedup_key in seen_table_names:
                try:
                    DB_map.delete_row(map_data['id'])
                    duplicates_removed += 1
                except Exception:
                    # Best-effort : si la suppression échoue, on garde quand
                    # même la ligne hors de la réponse pour ne pas la doubler
                    # dans le total affiché.
                    pass
                continue
            seen_table_names.add(dedup_key)
            deduped_maps.append(map_data)
        maps = deduped_maps

        if not maps:
            return JsonResponse({
                'maps': [],
                'total_maps': 0,
                'metadata': {
                    'request_timestamp': datetime.now().isoformat(),
                    'total_features_across_all_maps': 0,
                    'duplicate_registry_rows_removed': duplicates_removed
                }
            }, status=status.HTTP_200_OK)

        # Enrichissement des données de chaque carte
        enriched_maps = []
        total_features_all_maps = 0
        
        for map_data in maps:
            try:
                # Informations de base
                map_info = {
                    'id': map_data.get('id'),
                    'name': map_data.get('name'),
                    'table_name': map_data.get('name_table'),
                    'type': map_data.get('type') or 'geojson',
                    'crs': map_data.get('crs', 'EPSG:4326'),
                    # Nombre de features par lot (spa_id), écrit à la
                    # finalisation de chaque import : c'est ce qui permet de
                    # voir quels départements d'une carte sont déjà importés.
                    'lots': lire_json(map_data, 'lots', {}),
                    'created_at': map_data.get('created_at'),
                    'updated_at': map_data.get('updated_at')
                }

                # Le compte est celui que la finalisation a écrit. À défaut
                # (import interrompu avant sa finalisation), un COUNT(*) —
                # et non plus la lecture de toutes les lignes de la carte.
                features_count = map_data.get('features_count')
                table_name = map_data.get('name_table')
                if features_count is None and table_valide(table_name):
                    try:
                        features_count = compter_features(table_name)
                    except Exception:
                        features_count = 0
                features_count = int(features_count or 0)
                map_info['features_count'] = features_count
                total_features_all_maps += features_count

                enriched_maps.append(map_info)
                
            except Exception as e:
                # Si erreur sur une carte spécifique, on la skip mais on continue
                continue
        
        # Réponse enrichie
        response_data = {
            'maps': enriched_maps,
            'total_maps': len(enriched_maps),
            'metadata': {
                'request_timestamp': datetime.now().isoformat(),
                'total_features_across_all_maps': total_features_all_maps,
                'duplicate_registry_rows_removed': duplicates_removed
            }
        }
        
        return JsonResponse(response_data, status=status.HTTP_200_OK)
        
    except Exception as e:
        return JsonResponse(
            {'error': f'DATABASE_ERROR: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

