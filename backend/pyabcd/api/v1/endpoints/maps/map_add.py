from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from openpyxl import load_workbook
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from .map_lots import import_id_valide, lot_valide
from .map_registre import (
    assurer_colonnes_registre, colonnes_de_lot_presentes, identifiant, noter_paquet,
)
import io
import json
import re
import psycopg2.sql as psql
from shapely.geometry import shape

# Fonction utilitaire pour calculer la bbox
def get_bbox(geometry):
    try:
        coords = []
        if not geometry or not isinstance(geometry, dict):
            return (0, 0, 0, 0)
            
        t = geometry.get('type')
        coordinates = geometry.get('coordinates', [])
        
        if not coordinates:
            return (0, 0, 0, 0)
            
        if t == 'Point':
            coords = [coordinates] if isinstance(coordinates, list) and len(coordinates) >= 2 else []
        elif t == 'LineString':
            coords = coordinates if isinstance(coordinates, list) else []
        elif t == 'Polygon':
            coords = []
            if isinstance(coordinates, list):
                for ring in coordinates:
                    if isinstance(ring, list):
                        coords.extend(ring)
        elif t in ['MultiPoint', 'MultiLineString']:
            coords = []
            if isinstance(coordinates, list):
                for part in coordinates:
                    if isinstance(part, list):
                        coords.extend(part)
        elif t == 'MultiPolygon':
            coords = []
            if isinstance(coordinates, list):
                for poly in coordinates:
                    if isinstance(poly, list):
                        for ring in poly:
                            if isinstance(ring, list):
                                coords.extend(ring)
        
        if not coords:
            return (0, 0, 0, 0)
            
        # Filtrer les coordonnées valides
        valid_coords = []
        for c in coords:
            if isinstance(c, list) and len(c) >= 2 and isinstance(c[0], (int, float)) and isinstance(c[1], (int, float)):
                valid_coords.append(c)
        
        if not valid_coords:
            return (0, 0, 0, 0)
            
        xs = [c[0] for c in valid_coords]
        ys = [c[1] for c in valid_coords]
        
        return (min(xs), max(xs), min(ys), max(ys))
        
    except Exception as e:
        # En cas d'erreur, retourner une bbox par défaut
        return (0, 0, 0, 0)

upload_param = openapi.Parameter(
    name='file',
    in_=openapi.IN_FORM,
    description='Fichier GeoJSON à uploader',
    type=openapi.TYPE_FILE,
    required=True
)
name_param = openapi.Parameter(
    name='name',
    in_=openapi.IN_FORM,
    description='Nom de la carte GeoJSON',
    type=openapi.TYPE_STRING,
    required=True
)
lot_param = openapi.Parameter(
    name='lot',
    in_=openapi.IN_FORM,
    description=("Lot (spa_id) auquel appartiennent les features du paquet : réimporter "
                 "un lot le remplace sans toucher aux autres lots de la carte"),
    type=openapi.TYPE_STRING,
    required=True
)
import_id_param = openapi.Parameter(
    name='import_id',
    in_=openapi.IN_FORM,
    description="Identifiant de l'import, commun à tous ses paquets (tiré par le frontend)",
    type=openapi.TYPE_STRING,
    required=True
)
paquet_param = openapi.Parameter(
    name='paquet',
    in_=openapi.IN_FORM,
    description="Numéro du paquet dans l'import, à partir de 0",
    type=openapi.TYPE_INTEGER,
    required=True
)

@swagger_auto_schema(
    method='post',
    manual_parameters=[upload_param, name_param, lot_param, import_id_param, paquet_param],
    responses={
        200: openapi.Response(
            description="Carte GeoJSON uploadée avec succès",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'filename': openapi.Schema(type=openapi.TYPE_STRING),
                    'name': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        400: openapi.Response(
            description="Erreur dans l’upload ou dans les données",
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

@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser])
def upload_geojson(request):
    import re
    
    # Vérification des autorisations
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse(
            {'error': 'Utilisateur non autorisé'},
            status=status.HTTP_401_UNAUTHORIZED
        )
    
    try:
        from pyproj import Transformer
    except ImportError:
        return JsonResponse({'error': 'pyproj doit être installé (pip install pyproj)'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def extract_epsg(crs_dict):
        crs_name = crs_dict.get('properties', {}).get('name', '') if crs_dict else ''
        match = re.search(r'EPSG[:\s]*([0-9]+)', crs_name)
        if match:
            return f"EPSG:{match.group(1)}"
        match = re.search(r'EPSG::([0-9]+)', crs_name)
        if match:
            return f"EPSG:{match.group(1)}"
        if 'CRS84' in crs_name:
            return 'EPSG:4326'
        return 'EPSG:4326'

    def convert_coords(coords, src_crs):
        transformer = Transformer.from_crs(src_crs, "EPSG:4326", always_xy=True)
        if isinstance(coords[0], (float, int)):
            return list(transformer.transform(coords[0], coords[1]))
        return [convert_coords(c, src_crs) for c in coords]

    def convert_geometry(geometry, src_crs):
        if not geometry:
            return geometry
        t = geometry.get('type')
        coords = geometry.get('coordinates', [])
        if t in ['Point', 'LineString', 'MultiPoint', 'MultiLineString', 'Polygon', 'MultiPolygon']:
            new_coords = convert_coords(coords, src_crs)
            return {**geometry, 'coordinates': new_coords}
        return geometry

    def point_in_polygon(x, y, polygon_coords):
        """
        Test point-in-polygon avec l'algorithme ray casting
        polygon_coords: liste de [lng, lat] formant le polygone
        """
        n = len(polygon_coords)
        if n < 3:
            return False
            
        inside = False
        j = n - 1
        
        for i in range(n):
            xi, yi = polygon_coords[i]
            xj, yj = polygon_coords[j]
            
            if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
                inside = not inside
            j = i
            
        return inside

    def geometries_contain_point(geometries, x, y):
        """
        Vérifie si le point (x, y) est contenu dans au moins une des géométries
        """
        for geometry in geometries:
            if not geometry or not geometry.get('type'):
                continue
                
            geom_type = geometry.get('type')
            coords = geometry.get('coordinates', [])
            
            if geom_type == 'Polygon':
                # Tester le ring extérieur uniquement (index 0)
                if coords and len(coords) > 0 and point_in_polygon(x, y, coords[0]):
                    return True
                    
            elif geom_type == 'MultiPolygon':
                # Tester chaque polygone
                for polygon in coords:
                    if polygon and len(polygon) > 0 and point_in_polygon(x, y, polygon[0]):
                        return True
                        
            # Pour les autres types (Point, LineString), on peut implémenter des tests spécifiques
            # Pour l'instant, on considère qu'il n'y a pas d'intersection
            
        return False

    def get_polygon_sample_points(coords, num_points=9):
        """
        Génère des points d'échantillonnage dans un polygone pour tester l'intersection
        Retourne centre + points sur le périmètre + points internes
        """
        if not coords or len(coords) < 3:
            return []
            
        # Calcul de la bbox du polygone
        xs = [p[0] for p in coords]
        ys = [p[1] for p in coords]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        
        # Points de test : centre + grille 3x3 dans la bbox
        points = []
        for i in range(3):
            for j in range(3):
                x = min_x + (max_x - min_x) * i / 2
                y = min_y + (max_y - min_y) * j / 2
                # Vérifier que le point est dans le polygone avant de l'ajouter
                if point_in_polygon(x, y, coords):
                    points.append((x, y))
                    
        return points

    def geometries_intersect_robust(old_geometry, new_geometries):
        """
        Test d'intersection robuste entre une ancienne géométrie et les nouvelles
        Utilise un échantillonnage de points pour détecter les chevauchements partiels
        """
        if not old_geometry or not old_geometry.get('type'):
            return False
            
        old_type = old_geometry.get('type')
        old_coords = old_geometry.get('coordinates', [])
        
        # Générer des points d'échantillonnage de l'ancienne géométrie
        sample_points = []
        
        if old_type == 'Polygon':
            if old_coords and len(old_coords) > 0:
                sample_points = get_polygon_sample_points(old_coords[0])
                
        elif old_type == 'MultiPolygon':
            for polygon in old_coords:
                if polygon and len(polygon) > 0:
                    sample_points.extend(get_polygon_sample_points(polygon[0]))
        
        # Si on a des points d'échantillonnage, tester s'ils sont dans les nouvelles géométries
        if sample_points:
            for x, y in sample_points:
                if geometries_contain_point(new_geometries, x, y):
                    return True
                    
        # Test inverse : échantillonner les nouvelles géométries et tester dans l'ancienne
        for new_geometry in new_geometries:
            if not new_geometry or not new_geometry.get('type'):
                continue
                
            new_type = new_geometry.get('type')
            new_coords = new_geometry.get('coordinates', [])
            
            new_sample_points = []
            if new_type == 'Polygon':
                if new_coords and len(new_coords) > 0:
                    new_sample_points = get_polygon_sample_points(new_coords[0])
            elif new_type == 'MultiPolygon':
                for polygon in new_coords:
                    if polygon and len(polygon) > 0:
                        new_sample_points.extend(get_polygon_sample_points(polygon[0]))
            
            # Tester si les points des nouvelles géométries sont dans l'ancienne
            for x, y in new_sample_points:
                if old_type == 'Polygon' and old_coords and len(old_coords) > 0:
                    if point_in_polygon(x, y, old_coords[0]):
                        return True
                elif old_type == 'MultiPolygon':
                    for polygon in old_coords:
                        if polygon and len(polygon) > 0 and point_in_polygon(x, y, polygon[0]):
                            return True
        
        return False

    # Validation des paramètres d'entrée
    file = request.FILES.get('file')
    name = request.POST.get('name')
    debug_messages = []  # Liste pour collecter les messages de debug
    
    if not file or not name:
        return JsonResponse(
            {'error': 'MISSING_FILE_OR_NAME'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Validation du type de fichier
    if not file.name.lower().endswith(('.geojson', '.json')):
        return JsonResponse(
            {'error': 'INVALID_FILE_TYPE: Seuls les fichiers .geojson et .json sont acceptés'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Validation du nom (caractères autorisés)
    if not re.match(r'^[a-zA-Z0-9_\s\-]+$', name):
        return JsonResponse(
            {'error': 'INVALID_NAME: Le nom ne doit contenir que des lettres, chiffres, espaces, tirets et underscores'},
            status=status.HTTP_400_BAD_REQUEST
        )
    # `simplify` ne garde que les lettres et les chiffres : un nom fait de
    # tirets et d'espaces donnerait la table `map_`, que rien ne distingue.
    if not simplify(name):
        return JsonResponse(
            {'error': 'INVALID_NAME: Le nom doit contenir au moins une lettre ou un chiffre'},
            status=status.HTTP_400_BAD_REQUEST
        )

    # Le lot (spa_id), l'import et le numéro de paquet. Tous trois sont exigés :
    # sans lot, un réimport doublerait les features ; sans import_id ni numéro
    # de paquet, un paquet relancé se doublerait, et la finalisation ne
    # pourrait pas savoir si l'import est complet (cf. map_lots.py).
    lot = (request.POST.get('lot') or '').strip()
    import_id = (request.POST.get('import_id') or '').strip()
    try:
        paquet = int(request.POST.get('paquet', ''))
    except (TypeError, ValueError):
        paquet = -1
    if not lot_valide(lot):
        return JsonResponse(
            {'error': 'INVALID_LOT: le lot (spa_id) est requis — lettres, chiffres, espaces, '
                      '« _ », « . » et « - », 80 caractères au plus'},
            status=status.HTTP_400_BAD_REQUEST
        )
    if not import_id_valide(import_id) or paquet < 0:
        return JsonResponse(
            {'error': "INVALID_IMPORT: import_id (8 à 64 caractères) et paquet (entier ≥ 0) sont requis"},
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        # Lecture et parsing du fichier GeoJSON
        geojson_content = file.read().decode('utf-8')
        geojson_data = json.loads(geojson_content)
        
        # Validation de la structure GeoJSON
        if not isinstance(geojson_data, dict):
            raise ValueError("Le fichier doit contenir un objet JSON valide")
        
        if geojson_data.get('type') != 'FeatureCollection':
            raise ValueError("Le GeoJSON doit être de type 'FeatureCollection'")
        
        features = geojson_data.get('features', [])
        if not isinstance(features, list):
            raise ValueError("Le champ 'features' doit être un tableau")
            
        if len(features) == 0:
            raise ValueError("Le GeoJSON doit contenir au moins une feature")
            
    except json.JSONDecodeError as e:
        return JsonResponse(
            {'error': f'INVALID_JSON: {str(e)}'},
            status=status.HTTP_400_BAD_REQUEST
        )
    except UnicodeDecodeError as e:
        return JsonResponse(
            {'error': f'ENCODING_ERROR: {str(e)}'},
            status=status.HTTP_400_BAD_REQUEST
        )
    except ValueError as e:
        return JsonResponse(
            {'error': f'INVALID_GEOJSON_STRUCTURE: {str(e)}'},
            status=status.HTTP_400_BAD_REQUEST
        )
    except Exception as e:
        return JsonResponse(
            {'error': f'FILE_PROCESSING_ERROR: {str(e)}'},
            status=status.HTTP_400_BAD_REQUEST
        )

    crs_dict = geojson_data.get('crs', {})
    src_crs = extract_epsg(crs_dict)
    
    try:
        # Gestion de la base de données
        table_name = f"map_{simplify(name)}"
        DB_map = database('map')

        # Plusieurs paquets d'une même carte arrivent en parallèle (upload par
        # chunks, cf. map.component.ts / importerLot). Un verrou advisory scope
        # au nom de table sérialise les requêtes concurrentes pour LA MÊME carte
        # le temps de la décision insert/update ; les autres cartes ne sont pas
        # affectées, et le verrou est relâché avant l'insertion des features.
        #
        # **Ce verrou ne suffit pas pour une carte neuve.** Chaque requête est
        # une seule transaction (CurrentUserMiddleware) : l'INSERT du premier
        # paquet n'est visible qu'à la fin de SA requête, et un second paquet
        # qui prend le verrou entre-temps voit encore « pas de ligne », crée la
        # sienne, puis tente de créer la même table de features. C'est pourquoi
        # le frontend envoie le premier paquet seul et attend sa réponse avant
        # d'envoyer les autres.

        # Une source WFS porte déjà ce nom : un import la doublerait dans la
        # liste des fonds, et les règles qui la nomment ne sauraient plus
        # laquelle lire.
        if DB_map.check().exist() and any(
            l.get('type') == 'wfs' for l in DB_map.get_rows_from_attr('name', name) or []
        ):
            return JsonResponse(
                {'error': f'NAME_TAKEN: « {name} » est le nom d\'un flux WFS ; choisissez-en un autre'},
                status=status.HTTP_400_BAD_REQUEST
            )

        DB_map.execute("SELECT pg_advisory_lock(hashtext(%s))", [table_name])
        try:
            assurer_colonnes_registre(DB_map)
            # Vérification si la carte existe déjà
            existing = DB_map.get_rows_from_attr('name_table', table_name)
            ligne_voulue = {
                'name': name,
                'name_table': table_name,
                'crs': src_crs,
                'type': 'geojson'
            }

            if existing:
                # Mise à jour d'une carte existante — SEULEMENT si quelque chose
                # change. Chaque requête est une transaction entière
                # (CurrentUserMiddleware) : un UPDATE de la ligne de registre en
                # garde le verrou jusqu'à la fin du paquet, ses 100 features
                # comprises. Tous les paquets d'un import mettant à jour la même
                # ligne, ils s'exécutaient l'un après l'autre, chacun en
                # attendant la fin du précédent — et en tenant pendant ce temps
                # le verrou consultatif ci-dessus. Les derniers en vol
                # dépassaient le délai du proxy, et le navigateur les renvoyait
                # pendant que les originaux tournaient encore. Les paquets d'un
                # même import écrivent les mêmes valeurs : seul le premier a
                # quelque chose à changer.
                map_id = existing[0]['id']
                if any(existing[0].get(cle) != valeur for cle, valeur in ligne_voulue.items()):
                    DB_map.update_row(map_id, ligne_voulue)
            else:
                # Création d'une nouvelle carte. Sa table de features est créée
                # par le premier `add_row` : le frontend envoie le premier
                # paquet seul, et n'envoie les autres qu'une fois sa réponse
                # reçue — la table et cette ligne sont alors validées.
                DB_map.add_row(ligne_voulue)
            DB_features = database(table_name)
        finally:
            DB_map.execute("SELECT pg_advisory_unlock(hashtext(%s))", [table_name])

        features = geojson_data.get('features', [])
        if not features:
            raise ValueError("Aucune feature trouvée dans le GeoJSON")

        # Un paquet relancé (erreur réseau, double clic) ne doit pas se doubler :
        # on efface ce qu'un envoi précédent du MÊME paquet du MÊME import a
        # inséré. Rien d'autre n'est touché ici — l'ancienne version du lot
        # n'est supprimée qu'à la finalisation, une fois tous les paquets
        # arrivés (cf. map_finalize.py). Supprimer le lot dès le premier paquet
        # serait faux : les paquets arrivent en parallèle, dans le désordre.
        if DB_features.check().exist() and colonnes_de_lot_presentes(table_name):
            DB_features.execute(
                psql.SQL("DELETE FROM {} WHERE import_id = %s AND paquet = %s").format(
                    identifiant(table_name)
                ),
                [import_id, paquet],
            )

    except Exception as e:
        import traceback
        error_details = {
            'error': f'DATABASE_SETUP_ERROR: {str(e)}',
            'error_type': type(e).__name__,
            'traceback': traceback.format_exc()
        }
        return JsonResponse(
            error_details,
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
    
    # Rattrapage de la séquence d'ID, au premier paquet seulement, et en avant
    # seulement. Elle ne peut être en retard que si des lignes ont été écrites
    # avec un id explicite (restauration, copie) ; les insertions de l'import,
    # elles, la tirent par nextval, qui est sûr en parallèle.
    #
    # **Ne jamais la remettre à MAX(id) + 1 à chaque paquet**, comme avant :
    # MAX(id) ne voit pas les lignes que les autres paquets ont insérées sans
    # les avoir encore validées (une requête = une transaction). Chaque paquet
    # ramenait donc la séquence en arrière, sous des id déjà distribués : le
    # suivant tirait ces id, attendait la fin du paquet qui les tenait, puis
    # échouait sur la clé primaire. Tant que les paquets s'attendaient les uns
    # les autres (cf. la ligne de registre plus haut), MAX(id) était juste et
    # rien ne se voyait ; dès qu'ils sont partis vraiment en parallèle, presque
    # tous ont échoué. Le premier paquet, lui, part seul.
    if paquet == 0:
        try:
            if DB_features.check().exist():
                DB_features.execute(
                    psql.SQL(
                        "SELECT setval(pg_get_serial_sequence(%s, 'id'), m.maxi) "
                        "FROM (SELECT MAX(id) AS maxi FROM {}) AS m "
                        "WHERE m.maxi IS NOT NULL AND m.maxi > COALESCE(pg_sequence_last_value("
                        "pg_get_serial_sequence(%s, 'id')::regclass), 0)"
                    ).format(identifiant(table_name)),
                    [f"pyabcd.{table_name}", f"pyabcd.{table_name}"],
                )
        except Exception as seq_error:
            # Rien de grave : nextval reste juste tant que personne n'écrit d'id à la main.
            print(f"Avertissement: Impossible de rattraper la séquence: {seq_error}")

    try:
        # Enregistrement des features avec conversion CRS et bbox
        features_count = 0
        # Les features écartées, sous forme exploitable. `debug_messages` les
        # mentionnait déjà, mais noyées parmi une ligne de succès par feature :
        # impossible d'en faire un décompte, encore moins une analyse. Ici un
        # enregistrement par rejet, avec son rang, son type et son motif — ce
        # que l'explication des erreurs d'import attend en entrée.
        features_ecartees = []

        def _ecarter(index, feature_geometry, motif, detail=None):
            features_ecartees.append({
                'index': index,
                'type_geometrie': (feature_geometry or {}).get('type') if isinstance(feature_geometry, dict) else None,
                'motif': motif,
                'detail': str(detail) if detail is not None else None,
            })
            debug_messages.append(f"DEBUG: Feature {index} ignorée - {motif}")

        for idx, feature in enumerate(features):
            geometry = feature.get('geometry', {})
            properties = feature.get('properties', {})

            # Validation de la géométrie
            if not geometry or not geometry.get('type'):
                _ecarter(idx, geometry, 'pas de géométrie valide')
                continue  # Skip les features sans géométrie valide

            # Conversion automatique en WGS84 si nécessaire
            if src_crs != 'EPSG:4326':
                try:
                    geometry = convert_geometry(geometry, src_crs)
                    debug_messages.append(f"DEBUG: Feature {idx} - conversion CRS réussie")
                except Exception as crs_error:
                    _ecarter(idx, geometry, f'conversion CRS {src_crs} vers EPSG:4326 impossible', crs_error)
                    continue  # Skip cette feature en cas d'erreur de conversion

            bbox_result = get_bbox(geometry)
            if not isinstance(bbox_result, tuple) or len(bbox_result) != 4:
                _ecarter(idx, geometry, 'bbox invalide')
                continue  # Skip cette feature si bbox invalide
            xmin, xmax, ymin, ymax = bbox_result

            # Ajout de la nouvelle feature. Les propriétés sont celles du
            # fichier, inchangées : le lot vit dans sa propre colonne.
            DB_features.add_row({
                'type': feature.get('type', 'Feature'),
                'geometry': json.dumps(geometry, ensure_ascii=False),
                'properties': json.dumps(properties, ensure_ascii=False),
                'coordxmin': xmin,
                'coordxmax': xmax,
                'coordymin': ymin,
                'coordymax': ymax,
                'spa_id': lot,
                'import_id': import_id,
                'paquet': paquet
            })
            features_count += 1
            debug_messages.append(f"DEBUG: Feature {idx} ajoutée avec succès")

        # L'accusé de réception, en dernier : seul un paquet traité jusqu'au
        # bout compte pour la finalisation — y compris un paquet dont toutes
        # les features ont été écartées, qui n'a laissé aucune ligne.
        noter_paquet(import_id, table_name, paquet, features_count, len(features_ecartees))

    except Exception as e:
        import traceback
        error_details = {
            'error': f'FEATURES_PROCESSING_ERROR: {str(e)}',
            'error_type': type(e).__name__,
            'traceback': traceback.format_exc(),
            'features_processed': features_count if 'features_count' in locals() else 0
        }
        if 'debug_messages' in locals():
            error_details['debug_messages'] = debug_messages
        return JsonResponse(
            error_details,
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
    
    return JsonResponse(
        {
            'filename': file.name,
            'name': name,
            'table_name': table_name,
            'lot': lot,
            'import_id': import_id,
            'paquet': paquet,
            'crs': src_crs,
            'features_count': features_count,
            'total_features': len(geojson_data.get('features', [])),
            # Les features que l'import a laissées de côté, avec leur motif.
            # Un succès partiel n'est pas un succès : sans cette liste, un
            # fichier dont la moitié des features n'ont pas pu être converties
            # s'affichait comme importé.
            'features_ecartees': features_ecartees,
            'success': True,
            'debug_messages': debug_messages  # Inclure les messages de debug
        },
        status=status.HTTP_200_OK
    )

