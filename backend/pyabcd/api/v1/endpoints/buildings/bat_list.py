from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from ...Utils.access_key_decorator import accept_access_key
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
import csv
from ...Database.BDD import database
# from ...Utils.autorized import autorization
# from ...Utils.Text import simplify
# from ...batiments.batiments import Bats
from ...Utils.basic_extraction import Groups
import io
import json

# Définition des schémas pour les filtres
filtre_principal_schema = openapi.Schema(
    type=openapi.TYPE_OBJECT,
    properties={
        'filter_name': openapi.Schema(type=openapi.TYPE_STRING),
        'filter_value': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING)),
        'filter_type': openapi.Schema(type=openapi.TYPE_STRING)
    },
    required=['filter_name', 'filter_value', 'filter_type']
)
filtre_secondaire_schema = openapi.Schema(
    type=openapi.TYPE_OBJECT,
    properties={
        'filter_name': openapi.Schema(type=openapi.TYPE_STRING),
        'min': openapi.Schema(type=openapi.TYPE_NUMBER),
        'max': openapi.Schema(type=openapi.TYPE_NUMBER)
    },
    required=['filter_name', 'min', 'max']
)

@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe (obligatoire)'),
            'filtrePrincipal': openapi.Schema(type=openapi.TYPE_STRING, description='Filtre principal (optionnel, JSON string)'),
            'filtreSecondaire': openapi.Schema(type=openapi.TYPE_STRING, description='Filtre secondaire (optionnel, JSON string)'),
            'offset': openapi.Schema(type=openapi.TYPE_INTEGER, description='Décalage pour la pagination (défaut 0)'),
            'limit': openapi.Schema(type=openapi.TYPE_INTEGER, description='Nombre max de résultats (défaut 100)'),
            'with_pot': openapi.Schema(type=openapi.TYPE_BOOLEAN, description="Inclure les bâtiments potentiels (défaut false)"),
        }
    ),
    responses={
        200: openapi.Response(
            description="Liste des identifiants des bâtiments du groupe filtrés",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'batiment_ids': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_STRING)
                    )
                }
            )
        ),
        400: openapi.Response(
            description="Erreur dans la requête",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        401: openapi.Response(
            description="Utilisateur non autorisé",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        )
    },
    tags=['Bâtiments']
)
@api_view(['POST'])
@parser_classes([FormParser, MultiPartParser, JSONParser])
@accept_access_key
def get_batiment_ids(request):
    if hasattr(request, 'api_key_info'):
        from ...Utils.Text import simplify as _simplify
        key = request.api_key_info
        try:
            DB_group = database("usergroup")
            group = DB_group.get_rows_from_attr("id", int(key['group_id']))
            if not group or "tablename" not in group[0]:
                return JsonResponse({'error': 'GROUPE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)
            group_basename = group[0]["tablename"]
            DB_inputs = database(f"{group_basename}inputs")
            rows = DB_inputs.get_rows_where([
                [_simplify("id_site"), "=", key['id_site']],
                [_simplify("id_batiment"), "=", key['id_batiment']],
                [_simplify("id_section"), "=", key['id_section']],
            ])
            bat_ids = [r['id'] for r in rows] if rows else []
            return JsonResponse({'batiment_ids': bat_ids}, status=200)
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    import json
    # Récupération des paramètres de pagination
    offset = request.data.get('offset')
    try:
        offset = int(offset) if offset is not None else 0
    except Exception:
        offset = 0
    limit = request.data.get('limit')
    try:
        limit = int(limit) if limit is not None else 100
    except Exception:
        limit = 10
    group_id = request.data.get('group_id')
    if not group_id:
        return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    filtre_principal = request.data.get('filtrePrincipal')
    try:
        if isinstance(filtre_principal, str):
            filtre_principal = json.loads(filtre_principal) if filtre_principal else []
        elif filtre_principal is None:
            filtre_principal = []
    except Exception:
        return JsonResponse({'error': 'INVALID_filtrePrincipal'}, status=status.HTTP_400_BAD_REQUEST)
    filtre_secondaire = request.data.get('filtreSecondaire')
    try:
        if isinstance(filtre_secondaire, str):
            filtre_secondaire = json.loads(filtre_secondaire) if filtre_secondaire else []
        elif filtre_secondaire is None:
            filtre_secondaire = []
    except Exception:
        return JsonResponse({'error': 'INVALID_filtreSecondaire'}, status=status.HTTP_400_BAD_REQUEST)
    
    current_group = Groups(group_id)
    if current_group.autorize(request.user.get("email")):
        with_pot = str(request.data.get('with_pot', 'false')).lower() == 'true'
        pot_only = str(request.data.get('pot_only', 'false')).lower() == 'true'
        idfinal = current_group.get_bats_id(offset=offset, limit=limit, mainFilter=filtre_principal, subFilter=filtre_secondaire, with_pot=with_pot, pot_only=pot_only)
        return JsonResponse({'batiment_ids': idfinal}, status=200)
    return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)


    # Ancienne version
    A = autorization(request.user.get("email"))
    group_id = int(group_id)
    if not A.group(group_id):
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)
    # Vérification de la connexion à la base de données
    try:
        DB_group = database("usergroup")
    except Exception as e:
        return JsonResponse({'error': 'ERREUR_DB_USERGROUP'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    try:
        group = DB_group.get_rows_from_attr("id", group_id)
    except Exception as e:
        return JsonResponse({'error': 'ERREUR_REQUETE_GROUPE'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    if not group or "tablename" not in group[0]:
        return JsonResponse({'error': 'GROUPE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)
    
    group_basename = group[0]["tablename"]
    
    # Utilisation de la classe Bats pour gérer automatiquement la cohérence des IDs
    try:
        bats = Bats(group_basename)
    except Exception as e:
        return JsonResponse({'error': f'ERREUR_BATS_{group_basename} : {e}'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    # Application des filtres en utilisant la classe Bats
    if True :
    # try:
        # Vérification spéciale pour les bâtiments potentiels
        pot_filters = {}
        for filtre in filtre_principal:
            name = simplify(filtre.get('filter_name'))
            if name in ['id site', 'id batiment', 'id section']:
                values = filtre.get('filter_value', [])
                if values and len(values) > 0 and str(values[0]).endswith('_POT'):
                    pot_filters[name] = str(values[0])
        
        # Si les 3 filtres principaux se terminent par _POT, ignorer les autres filtres
        if len(pot_filters) == 3 and all(key in pot_filters for key in ['id site', 'id batiment', 'id section']):
            conditions = []
            # Ajouter seulement les 3 filtres _POT
            for name, value in pot_filters.items():
                conditions.append({
                    'name': name,
                    'comparison': '=',
                    'value': value
                })
        else:
            # Construction des conditions pour Bats à partir des filtres
            conditions = []
        
            # Traitement des filtres principaux
            for filtre in filtre_principal:
                name = simplify(filtre.get('filter_name'))
                values = filtre.get('filter_value', [])
                ftype = filtre.get('filter_type')
                
                if ftype == 'search' and values:
                    # Pour LIKE, on utilise une condition spéciale
                    conditions.append({
                        'name': name,
                        'comparison': 'ILIKE',
                        'value': "%" + str(values[0]).replace("'", "''") + "%"
                    })
                elif ftype == 'rem' and values:
                    # Pour chaque valeur à exclure
                    for value in values:
                        conditions.append({
                            'name': name,
                            'comparison': '!=',
                            'value': str(value)
                        })
            
            # Traitement des filtres secondaires (plages numériques)
            for filtre in filtre_secondaire:
                name = simplify(filtre.get('filter_name'))
                min_value = filtre.get('min')
                max_value = filtre.get('max')
                
                # Fonction pour convertir en float avec gestion des virgules
                def parse_float(value):
                    if value is None:
                        return None
                    try:
                        # Si c'est déjà un nombre, le retourner
                        if isinstance(value, (int, float)):
                            return float(value)
                        # Si c'est une chaîne, traiter les virgules
                        if isinstance(value, str):
                            # Remplacer la virgule par un point pour la conversion
                            value_normalized = value.replace(',', '.')
                            return float(value_normalized)
                        return float(value)
                    except (ValueError, TypeError):
                        return None
                
                # Conversion en float avec validation et gestion des virgules
                min_value = parse_float(min_value)
                max_value = parse_float(max_value)
                    
                    
                if min_value is not None:
                    conditions.append({
                        'name': name,
                        'comparison': '>=',
                        'value': min_value
                    })
                
                if max_value is not None:
                    conditions.append({
                        'name': name,
                        'comparison': '<=',
                        'value': max_value
                    })
        
        
        # Récupération des IDs filtrés avec intersection automatique
        idfinal = bats.getIdsWhere(conditions)
        # Application de la pagination
        idfinal = idfinal[offset:offset+limit]
        return JsonResponse({'batiment_ids': idfinal}, status=200)
    else :
    # except Exception as e:
        return JsonResponse({'error': f'ERREUR_FILTRAGE_BATS: {str(e)}'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
