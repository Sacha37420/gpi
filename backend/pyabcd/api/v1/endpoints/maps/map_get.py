from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from openpyxl import load_workbook
from ...Database.BDD import database
from ...Utils.autorized import current_email
from shapely.geometry import shape, Point
import io
import json


def _objets_wfs(map_info, map_name, latmin, latmax, lngmin, lngmax):
    from .map_wfs import ErreurFlux, objets_dans

    try:
        lus = objets_dans(map_info, lngmin, latmin, lngmax, latmax)
    except ErreurFlux as exc:
        return JsonResponse({'error': f'WFS_ERROR: {exc}'}, status=exc.statut)
    return JsonResponse({
        'type': 'FeatureCollection',
        'source': 'wfs',
        'features': lus['features'],
        'metadata': {
            'map_name': map_name,
            'table_name': None,
            'crs': 'EPSG:4326',
            'bbox': [lngmin, latmin, lngmax, latmax],
            'total_features_in_map': None,
            'features_in_bbox': len(lus['features']),
            # Le service a rendu le maximum demandé : il y a sans doute plus
            # d'objets dans la fenêtre que ceux affichés.
            'tronque': lus['tronque'],
            'query_params': {'latmin': latmin, 'latmax': latmax, 'lngmin': lngmin, 'lngmax': lngmax},
        },
    }, status=status.HTTP_200_OK)

# Swagger parameters for box export
map_param = openapi.Parameter(
    name='map_name',
    in_=openapi.IN_QUERY,
    description='Nom de la carte',
    type=openapi.TYPE_STRING,
    required=True
)
latmin_param = openapi.Parameter(
    name='latmin',
    in_=openapi.IN_QUERY,
    description='Latitude minimale',
    type=openapi.TYPE_NUMBER,
    required=True
)
latmax_param = openapi.Parameter(
    name='latmax',
    in_=openapi.IN_QUERY,
    description='Latitude maximale',
    type=openapi.TYPE_NUMBER,
    required=True
)
lngmin_param = openapi.Parameter(
    name='lngmin',
    in_=openapi.IN_QUERY,
    description='Longitude minimale',
    type=openapi.TYPE_NUMBER,
    required=True
)
lngmax_param = openapi.Parameter(
    name='lngmax',
    in_=openapi.IN_QUERY,
    description='Longitude maximale',
    type=openapi.TYPE_NUMBER,
    required=True
)

@swagger_auto_schema(
    method='get',
    manual_parameters=[map_param, latmin_param, latmax_param, lngmin_param, lngmax_param],
    responses={
        200: openapi.Response(
            description="FeatureCollection GeoJSON avec métadonnées",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'type': openapi.Schema(
                        type=openapi.TYPE_STRING,
                        description='Type GeoJSON (FeatureCollection)'
                    ),
                    'features': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                'id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                'type': openapi.Schema(type=openapi.TYPE_STRING),
                                'geometry': openapi.Schema(type=openapi.TYPE_OBJECT),
                                'properties': openapi.Schema(type=openapi.TYPE_OBJECT),
                                'bbox': openapi.Schema(
                                    type=openapi.TYPE_ARRAY,
                                    items=openapi.Items(type=openapi.TYPE_NUMBER),
                                    description='[xmin, ymin, xmax, ymax]'
                                )
                            }
                        ),
                        description='Features intersectant la bounding box'
                    ),
                    'metadata': openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        properties={
                            'map_name': openapi.Schema(type=openapi.TYPE_STRING),
                            'table_name': openapi.Schema(type=openapi.TYPE_STRING),
                            'crs': openapi.Schema(type=openapi.TYPE_STRING),
                            'bbox': openapi.Schema(
                                type=openapi.TYPE_ARRAY,
                                items=openapi.Items(type=openapi.TYPE_NUMBER)
                            ),
                            'total_features_in_map': openapi.Schema(type=openapi.TYPE_INTEGER),
                            'features_in_bbox': openapi.Schema(type=openapi.TYPE_INTEGER),
                            'query_params': openapi.Schema(type=openapi.TYPE_OBJECT)
                        },
                        description='Métadonnées sur la requête et la carte'
                    )
                }
            )
        ),
        400: openapi.Response(
            description="Paramètres manquants ou invalides",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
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
        404: openapi.Response(
            description="Carte non trouvée",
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
def export_box_features(request):
    # Consultation des features d'une carte : ouverte à tout utilisateur
    # authentifié (principe « GUEST consulte »), mais plus aux porteurs de clé
    # d'accès. `@accept_access_key` laissait la clé publique d'UN bâtiment lire
    # n'importe quelle carte, et aucune page publique n'appelle cet endpoint.
    if not current_email(request):
        return JsonResponse({'error': 'Authentification requise'}, status=401)


    # Récupération et validation des paramètres
    map_name = request.GET.get('map_name')
    latmin = request.GET.get('latmin')
    latmax = request.GET.get('latmax')
    lngmin = request.GET.get('lngmin')
    lngmax = request.GET.get('lngmax')
    
    # Validation présence des paramètres
    if not map_name or latmin is None or latmax is None or lngmin is None or lngmax is None:
        return JsonResponse(
            {'error': 'MISSING_PARAMETERS: Tous les paramètres (map_name, latmin, latmax, lngmin, lngmax) sont requis'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Validation et conversion des coordonnées
    try:
        latmin = float(latmin)
        latmax = float(latmax)
        lngmin = float(lngmin)
        lngmax = float(lngmax)
        
        # Validation logique des coordonnées
        if latmin >= latmax:
            raise ValueError("latmin doit être inférieur à latmax")
        if lngmin >= lngmax:
            raise ValueError("lngmin doit être inférieur à lngmax")
        if not (-90 <= latmin <= 90 and -90 <= latmax <= 90):
            raise ValueError("Les latitudes doivent être entre -90 et 90")
        if not (-180 <= lngmin <= 180 and -180 <= lngmax <= 180):
            raise ValueError("Les longitudes doivent être entre -180 et 180")
            
    except ValueError as e:
        return JsonResponse(
            {'error': f'INVALID_COORDINATES: {str(e)}'},
            status=status.HTTP_400_BAD_REQUEST
        )
    except Exception:
        return JsonResponse(
            {'error': 'INVALID_COORDINATES: Format numérique requis'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    try:
        # Récupération du name_table depuis le registre map
        DB_map = database('map')
        map_records = DB_map.get_rows_from_attr('name', map_name)

        if not map_records:
            return JsonResponse(
                {'error': f'MAP_NOT_FOUND: Aucune carte trouvée avec le nom "{map_name}"'},
                status=status.HTTP_404_NOT_FOUND
            )

        map_info = map_records[0]

        # Une source WFS n'a pas de table : ses objets sont lus chez le
        # service, allégés et reprojetés (cf. map_wfs.objets_dans). La réponse
        # garde la forme de celle d'un fond importé.
        if map_info.get('type') == 'wfs':
            return _objets_wfs(map_info, map_name, latmin, latmax, lngmin, lngmax)

        table_name = map_info['name_table']

        # Accès à la table des features avec filtrage spatial direct
        DB_features = database(table_name)
        features = DB_features.get_rows_where([
            ["coordxmax", ">=", str(lngmin)],
            ["coordxmin", "<=", str(lngmax)],
            ["coordymax", ">=", str(latmin)],
            ["coordymin", "<=", str(latmax)]
        ])
        
    except Exception as e:
        return JsonResponse(
            {'error': f'DATABASE_ERROR: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
    
    # Filtrage spatial optimisé
    result_features = []
    total_features = len(features)
    
    for feat in features:
        # Vérification de l'intersection avec la bounding box
        if (
            feat['coordxmax'] >= lngmin and feat['coordxmin'] <= lngmax and
            feat['coordymax'] >= latmin and feat['coordymin'] <= latmax
        ):
            try:
                # Parse du geometry JSON
                geometry = json.loads(feat['geometry']) if isinstance(feat['geometry'], str) else feat['geometry']
                properties = json.loads(feat['properties']) if isinstance(feat['properties'], str) else feat['properties']
                
                result_features.append({
                    'id': feat['id'],
                    'type': feat.get('type', 'Feature'),
                    'geometry': geometry,
                    'properties': properties,
                    # Le lot (spa_id) de la feature, hors de ses propriétés :
                    # celles-ci sont restées celles du fichier importé.
                    'lot': feat.get('spa_id'),
                    'bbox': [feat['coordxmin'], feat['coordymin'], feat['coordxmax'], feat['coordymax']]
                })
            except (json.JSONDecodeError, KeyError) as e:
                # Skip les features avec des données corrompues mais log l'erreur
                continue
    
    # Réponse enrichie
    return JsonResponse({
        'type': 'FeatureCollection',
        'source': 'geojson',
        'features': result_features,
        'metadata': {
            'map_name': map_name,
            'table_name': table_name,
            'crs': map_info.get('crs', 'EPSG:4326'),
            'bbox': [lngmin, latmin, lngmax, latmax],
            'total_features_in_map': total_features,
            'features_in_bbox': len(result_features),
            'query_params': {
                'latmin': latmin,
                'latmax': latmax,
                'lngmin': lngmin,
                'lngmax': lngmax
            }
        }
    }, status=status.HTTP_200_OK)

