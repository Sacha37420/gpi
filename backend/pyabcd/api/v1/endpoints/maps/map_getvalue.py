from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from openpyxl import load_workbook
from ...Database.BDD import database
from shapely.geometry import shape, Point, Polygon
from ...Utils.autorized import autorization, current_email
import io
import json

def robust_contains(geometry_data, point):
    """
    Test robuste pour vérifier si un point est contenu dans une géométrie.
    Utilise Shapely pour Polygon/MultiPolygon, mais vérifie explicitement les trous.
    """
    try:
        geom_type = geometry_data.get('type')
        if geom_type == 'Polygon':
            coords = geometry_data['coordinates']
            if len(coords) == 0:
                return False
            poly = Polygon(coords[0], coords[1:] if len(coords) > 1 else None)
            # Shapely gère les trous, mais on vérifie aussi le bord
            if poly.is_valid:
                return poly.contains(point)
            # fallback custom si polygone non valide
            exterior_ring = coords[0]
            exterior_poly = Polygon(exterior_ring)
            if not exterior_poly.contains(point):
                return False
            for hole_ring in coords[1:]:
                hole_poly = Polygon(hole_ring)
                if hole_poly.contains(point):
                    return False
            return True
        elif geom_type == 'MultiPolygon':
            for polygon_coords in geometry_data['coordinates']:
                if len(polygon_coords) == 0:
                    continue
                poly = Polygon(polygon_coords[0], polygon_coords[1:] if len(polygon_coords) > 1 else None)
                if poly.is_valid:
                    if poly.contains(point):
                        return True
                else:
                    exterior_ring = polygon_coords[0]
                    exterior_poly = Polygon(exterior_ring)
                    if not exterior_poly.contains(point):
                        continue
                    point_in_hole = False
                    for hole_ring in polygon_coords[1:]:
                        hole_poly = Polygon(hole_ring)
                        if hole_poly.contains(point):
                            point_in_hole = True
                            break
                    if not point_in_hole:
                        return True
            return False
        else:
            poly = shape(geometry_data)
            return poly.contains(point)
    except Exception:
        try:
            poly = shape(geometry_data)
            return poly.contains(point)
        except:
            return False

# Swagger parameters for value lookup
map_param = openapi.Parameter(
    name='map_name',
    in_=openapi.IN_QUERY,
    description='Nom de la carte',
    type=openapi.TYPE_STRING,
    required=True
)
attr_param = openapi.Parameter(
    name='attribute',
    in_=openapi.IN_QUERY,
    description="Nom de l'attribut à lire",
    type=openapi.TYPE_STRING,
    required=True
)
lat_param = openapi.Parameter(
    name='lat',
    in_=openapi.IN_QUERY,
    description='Latitude',
    type=openapi.TYPE_NUMBER,
    required=True
)
lon_param = openapi.Parameter(
    name='lon',
    in_=openapi.IN_QUERY,
    description='Longitude',
    type=openapi.TYPE_NUMBER,
    required=True
)

@swagger_auto_schema(
    method='get',
    manual_parameters=[map_param, attr_param, lat_param, lon_param],
    responses={
        200: openapi.Response(
            description="Valeur de l'attribut pour le polygone contenant le point",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'value': openapi.Schema(type=openapi.TYPE_STRING),
                    'feature_id': openapi.Schema(type=openapi.TYPE_INTEGER)
                }
            )
        ),
        404: openapi.Response(
            description="Aucun polygone ne contient ce point",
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
def get_attribute_value(request):
    # Cet endpoint ne sert qu'à l'application d'une carte aux bâtiments
    # (map.component -> applyGeoJsonToBuildings), une opération de masse :
    # elle est réservée au rôle GESTIONNAIRE. Il importait `autorization`
    # depuis l'origine sans jamais l'appeler — tout compte authentifié, et
    # tout porteur de clé d'accès, pouvait lire n'importe quelle carte.
    #
    # Le `@accept_access_key` a été retiré : un porteur de clé n'a pas de rôle,
    # il aurait été refusé ici de toute façon, et le garder aurait laissé croire
    # que cet endpoint sert encore l'accès public.
    A = autorization(current_email(request))
    if not A.gestionnaire():
        return JsonResponse(
            {'error': "Accès refusé : rôle GESTIONNAIRE requis"},
            status=403,
        )

    map_name = request.GET.get('map_name')
    attribute = request.GET.get('attribute')
    lat = request.GET.get('lat')
    lon = request.GET.get('lon')
    fast = request.GET.get('fast', 'false').lower() == 'true'
    if not map_name or not attribute or lat is None or lon is None:
        return JsonResponse({'error': 'MISSING_PARAMETERS'}, status=400)
    try:
        lat = float(lat)
        lon = float(lon)
    except Exception:
        return JsonResponse({'error': 'INVALID_COORDINATES'}, status=400)
    DB_map = database('map')
    map_records = DB_map.get_rows_from_attr('name', map_name)
    if not map_records:
        return JsonResponse({'error': 'MAP_NOT_FOUND'}, status=404)

    # Une source WFS : la valeur est lue chez le service, par GetPropertyValue
    # (cf. map_wfs.valeur_sous). Même réponse qu'un fond importé — la même
    # absence (404 NO_POLYGON_FOUND) pour un point hors de la couche.
    if map_records[0].get('type') == 'wfs':
        from .map_wfs import ErreurFlux, valeur_sous
        try:
            valeur = valeur_sous(map_records[0], attribute, lat, lon)
        except ErreurFlux as exc:
            return JsonResponse({'error': f'WFS_ERROR: {exc}'}, status=exc.statut)
        if valeur is None:
            return JsonResponse({'error': 'NO_POLYGON_FOUND'}, status=404)
        return JsonResponse({'value': valeur, 'feature_id': None}, status=200)

    table_name = map_records[0]['name_table']
    DB_features = database(table_name)
    features = DB_features.get_rows_where(Lwhere=[["coordxmin","<=",str(lon)],["coordxmax",">=",str(lon)],["coordymin","<=",str(lat)],["coordymax",">=",str(lat)]])
    point = Point(lon, lat)  # Attention: GeoJSON = (lon, lat)
    # Retourner la première feature qui contient le point
    for feat in features:
        geometry = json.loads(feat['geometry'])
        if geometry['type'] not in ['Polygon', 'MultiPolygon']:
            continue
        if fast:
            try:
                if shape(geometry).contains(point):
                    props = json.loads(feat['properties'])
                    value = props.get(attribute, None)
                    return JsonResponse({'value': value, 'feature_id': feat['id']}, status=200)
            except Exception:
                continue
        else:
            if robust_contains(geometry, point):
                props = json.loads(feat['properties'])
                value = props.get(attribute, None)
                return JsonResponse({'value': value, 'feature_id': feat['id']}, status=200)
    return JsonResponse({'error': 'NO_POLYGON_FOUND'}, status=404)

