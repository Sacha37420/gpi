from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
import csv
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ...Utils.access_key_decorator import accept_access_key
from ...batiments.batiments import Bats
import json
import statistics
import math
from typing import List, Dict, Any, Optional

def is_numeric(value) -> bool:
    """Vérifie si une valeur peut être convertie en nombre"""
    if value is None:
        return False
    try:
        float(value)
        return True
    except (ValueError, TypeError):
        return False

def to_numeric(value) -> Optional[float]:
    """Convertit une valeur en nombre si possible"""
    if value is None:
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None

def calculate_confidence_interval_95(data: List[float]) -> Dict[str, float]:
    """Calcule l'intervalle de confiance à 95% pour la moyenne"""
    try:
        if len(data) < 2:
            return {'lower': None, 'upper': None}
        
        n = len(data)
        mean = statistics.mean(data)
        std_dev = statistics.stdev(data)
        
        # Si écart-type est 0 (toutes les valeurs identiques)
        if std_dev == 0:
            return {'lower': mean, 'upper': mean}
        
        if n < 30:
            # Utilisation de la distribution t de Student pour n < 30
            # Approximation simple: t ≈ 2.0 pour les petits échantillons
            t_value = 2.0 + (2.0 / n)  # Approximation conservative
        else:
            # Distribution normale pour n >= 30
            t_value = 1.96
        
        std_error = std_dev / math.sqrt(n)
        margin_error = t_value * std_error
        
        return {
            'lower': mean - margin_error,
            'upper': mean + margin_error
        }
    except Exception as e:
        print(f"  ⚠️ Erreur dans calculate_confidence_interval_95: {e}")
        return {'lower': None, 'upper': None}

def calculate_statistics(values: List[Any]) -> Dict[str, Any]:
    """Calcule toutes les statistiques descriptives pour une liste de valeurs"""
    
    # Compter les valeurs par défaut (-1) avant filtrage
    default_values_count = len([v for v in values if to_numeric(v) == -1])
    
    # Filtrer et convertir les valeurs numériques (exclure les -1)
    numeric_values = [to_numeric(v) for v in values if is_numeric(v)]
    numeric_values = [v for v in numeric_values if v is not None and v != -1]
    
    if not numeric_values:
        return {
            'type': 'non_numeric',
            'count': len(values),
            'excluded_default_count': default_values_count,
            'non_null_count': len([v for v in values if v is not None and str(v).strip() != '']),
            'unique_values': list(set(str(v) for v in values if v is not None))[:10],  # Limite à 10 valeurs uniques
            'statistics': None
        }
    
    # Trier les valeurs pour les quantiles
    sorted_values = sorted(numeric_values)
    n = len(sorted_values)
    
    try:
        # Initialiser les statistiques de base avec des valeurs sûres
        stats = {
            'count': n,
            'total_count': len(values),
            'excluded_default_count': default_values_count,
            'missing_count': len(values) - n - default_values_count,
            'mean': None,
            'median': None,
            'mode': None,
            'std_dev': None,
            'variance': None,
            'min': None,
            'max': None,
            'range': None,
            'q1': None,  # Premier quartile
            'q3': None,  # Troisième quartile
            'iqr': None,  # Écart interquartile
            'confidence_interval_95': None,
            'skewness': None,
            'outliers_count': 0
        }
        
        # Moyenne
        try:
            stats['mean'] = statistics.mean(numeric_values)
        except Exception as e:
            print(f"  ⚠️ Erreur calcul moyenne: {e}")
        
        # Médiane
        try:
            stats['median'] = statistics.median(numeric_values)
        except Exception as e:
            print(f"  ⚠️ Erreur calcul médiane: {e}")
        
        # Min, Max, Range
        try:
            stats['min'] = min(numeric_values)
            stats['max'] = max(numeric_values)
            stats['range'] = stats['max'] - stats['min']
        except Exception as e:
            print(f"  ⚠️ Erreur calcul min/max/range: {e}")
        
        # Mode (valeur la plus fréquente)
        try:
            stats['mode'] = statistics.mode(numeric_values)
        except statistics.StatisticsError:
            # Pas de mode unique - normal
            pass
        except Exception as e:
            print(f"  ⚠️ Erreur calcul mode: {e}")
        
        # Écart-type et variance (nécessitent au moins 2 valeurs)
        if n > 1:
            try:
                stats['std_dev'] = statistics.stdev(numeric_values)
            except Exception as e:
                print(f"  ⚠️ Erreur calcul écart-type: {e}")
            
            try:
                stats['variance'] = statistics.variance(numeric_values)
            except Exception as e:
                print(f"  ⚠️ Erreur calcul variance: {e}")
            
            try:
                stats['confidence_interval_95'] = calculate_confidence_interval_95(numeric_values)
            except Exception as e:
                print(f"  ⚠️ Erreur calcul intervalle de confiance: {e}")
        
        # Quartiles (nécessitent au moins 4 valeurs)
        if n >= 4:
            try:
                quantiles = statistics.quantiles(numeric_values, n=4)
                stats['q1'] = quantiles[0]  # 1er quartile
                stats['q3'] = quantiles[2]  # 3ème quartile
                stats['iqr'] = stats['q3'] - stats['q1']
            except Exception as e:
                print(f"  ⚠️ Erreur calcul quartiles: {e}")
            
            # Détection des outliers (nécessite q1, q3, iqr)
            if stats['q1'] is not None and stats['q3'] is not None and stats['iqr'] is not None:
                try:
                    lower_bound = stats['q1'] - 1.5 * stats['iqr']
                    upper_bound = stats['q3'] + 1.5 * stats['iqr']
                    stats['outliers_count'] = len([v for v in numeric_values if v < lower_bound or v > upper_bound])
                except Exception as e:
                    print(f"  ⚠️ Erreur calcul outliers: {e}")
        
        # Asymétrie approximative (skewness)
        if n > 2 and stats['std_dev'] and stats['std_dev'] > 0 and stats['mean'] is not None and stats['median'] is not None:
            try:
                # Coefficient de Pearson simplifié
                stats['skewness'] = 3 * (stats['mean'] - stats['median']) / stats['std_dev']
            except Exception as e:
                print(f"  ⚠️ Erreur calcul skewness: {e}")
        
        return {
            'type': 'numeric',
            'statistics': stats
        }
        
    except Exception as e:
        print(f"❌ ERREUR dans calculate_statistics: {str(e)}")
        print(f"  Valeurs problématiques: {numeric_values[:10]} (échantillon)")
        print(f"  Nombre de valeurs: {len(numeric_values)}")
        print(f"  Valeurs uniques: {set(numeric_values) if numeric_values else 'aucune'}")
        return {
            'type': 'error',
            'error': str(e),
            'count': len(values),
            'debug_values': numeric_values[:5]  # Échantillon pour debug
        }

def build_filter_conditions(filtre_principal: list = None, filtre_secondaire: list = None):
    """Construit les conditions de filtrage à partir des filtres principal et secondaire"""
    
    conditions = []
    
    # Filtre principal
    if filtre_principal:
        for filtre in filtre_principal:
            name = simplify(filtre.get('filter_name'))
            values = filtre.get('filter_value', [])
            ftype = filtre.get('filter_type')
            
            if ftype == 'search' and values:
                # Pour LIKE, on utilise une condition spéciale
                conditions.append({
                    'name': name,
                    'comparison': 'LIKE',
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
    
    # Filtre secondaire (plages numériques)
    if filtre_secondaire:
        for filtre in filtre_secondaire:
            name = simplify(filtre.get('filter_name'))
            min_value = filtre.get('min')
            max_value = filtre.get('max')
            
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
    
    return conditions

def get_filtered_count(group_basename: str, conditions: list) -> int:
    """Récupère le nombre d'enregistrements filtrés sans charger les données"""
    try:
        bats = Bats(group_basename)
        filtered_ids = bats.getIdsWhere(conditions)
        return len(filtered_ids)
    except Exception:
        return 0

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

# Paramètres supprimés - seule la méthode POST est conservée

# Documentation GET supprimée - seule la méthode POST est conservée

def calculate_statistics_for_dataset(param_names: list, group_basename: str, conditions: list) -> Dict[str, Any]:
    """Calcule les statistiques pour un jeu de données donné en utilisant la classe Bats avec les conditions de filtrage"""
    statistics_results = {}

    try:
        # Utilisation de la classe Bats pour récupérer les valeurs de manière cohérente
        bats = Bats(group_basename)

        # Récupération des IDs filtrés une seule fois
        filtered_ids = bats.getIdsWhere(conditions)

        for param_name in param_names:
            # Récupération des valeurs pour tous les bâtiments filtrés en UNE seule
            # requête SQL (au lieu d'une requête par bâtiment, cf. Phase 1 to_do_calculate.md)
            values_by_id = bats.getValuesForIds(filtered_ids, param_name)
            values = [values_by_id.get(building_id) for building_id in filtered_ids]
            
            # Comptage des valeurs par défaut (-1) spécifiquement
            original_count = len(values)
            filtered_values = []
            default_minus_one_count = 0
            other_negative_count = 0
            
            print(f"🔍 DEBUG {param_name} - Valeurs brutes reçues: {len(values)}")
            print(f"  Échantillon des premières valeurs: {values[:10]}")
            
            for value in values:
                if value is not None and is_numeric(value):
                    numeric_value = to_numeric(value)
                    if numeric_value is not None:
                        if numeric_value == -1:
                            # Valeur par défaut spécifique (-1) - à exclure
                            default_minus_one_count += 1
                            print(f"  ⚠️ Valeur par défaut exclue: {numeric_value}")
                        elif numeric_value < 0:
                            # Autres valeurs négatives - à exclure aussi mais comptées séparément
                            other_negative_count += 1
                            print(f"  ⚠️ Autre valeur négative exclue: {numeric_value}")
                        else:
                            filtered_values.append(value)
                    else:
                        filtered_values.append(value)
                else:
                    # Conserver les valeurs non-numériques ou None pour le traitement normal
                    filtered_values.append(value)
            
            total_excluded = default_minus_one_count + other_negative_count
            print(f"  📊 Après filtrage: {len(filtered_values)} valeurs conservées")
            print(f"    - {default_minus_one_count} valeurs par défaut (-1) exclues")
            print(f"    - {other_negative_count} autres valeurs négatives exclues")
            print(f"    - Total exclu: {total_excluded}")
            

            non_null_values = [v for v in filtered_values if v is not None]
            numeric_values = [v for v in filtered_values if is_numeric(v)]
            
            if numeric_values:
                print(f"  ✅ {len(numeric_values)} valeurs numériques valides trouvées")
                print(f"  Valeurs uniques: {set(numeric_values)} (total: {len(set(numeric_values))} distinctes)")
                
                # Calcul des statistiques sur les valeurs filtrées
                stats = calculate_statistics(filtered_values)
                
                print(f"  📈 Type de statistiques calculées: {stats.get('type', 'unknown')}")
                if stats.get('type') == 'error':
                    print(f"  ❌ Erreur dans le calcul: {stats.get('error')}")
                elif stats.get('type') == 'numeric':
                    stat_details = stats.get('statistics', {})
                    print(f"  📊 Statistiques: count={stat_details.get('count')}, mean={stat_details.get('mean')}, std_dev={stat_details.get('std_dev')}")
                
                # Ajouter les informations sur le filtrage aux statistiques
                if isinstance(stats, dict):
                    total_excluded = default_minus_one_count + other_negative_count
                    stats['filtering_info'] = {
                        'original_count': original_count,
                        'default_values_excluded': default_minus_one_count,
                        'other_negative_excluded': other_negative_count,
                        'total_excluded': total_excluded,
                        'filtered_count': len(filtered_values),
                        'exclusion_note': "Valeurs par défaut (-1) et autres valeurs négatives exclues de l'analyse"
                    }
                
                statistics_results[param_name] = stats
            else:
                # Pas de données numériques valides - inclure avec un type spécial pour la transparence
                print(f"❌ Aucune donnée numérique valide pour {param_name} avec ces filtres")
                print(f"  Valeurs après filtrage: {filtered_values[:10]} (échantillon)")
                
                total_excluded = default_minus_one_count + other_negative_count
                statistics_results[param_name] = {
                    'type': 'insufficient_data',
                    'parameter_name': param_name,
                    'count': 0,
                    'excluded_default_count': default_minus_one_count,
                    'filtering_info': {
                        'original_count': original_count,
                        'default_values_excluded': default_minus_one_count,
                        'other_negative_excluded': other_negative_count,
                        'total_excluded': total_excluded,
                        'filtered_count': len(filtered_values),
                        'exclusion_note': f"Aucune donnée valide après filtrage - {default_minus_one_count} valeurs par défaut exclues"
                    },
                    'reason': f"Toutes les valeurs ont été exclues par le filtrage ({total_excluded} exclusions sur {original_count} valeurs)"
                }
            
        print(f"🎯 RÉSULTAT calculate_statistics_for_dataset:")
        print(f"  Paramètres traités: {list(statistics_results.keys())}")
        print(f"  Paramètres demandés: {param_names}")
        print(f"  Différence: {set(param_names) - set(statistics_results.keys())}")
        
        return statistics_results
        
    except Exception as e:
        print(f"❌ ERREUR GLOBALE calculate_statistics_for_dataset: {str(e)}")
        import traceback
        traceback.print_exc()
        return {}

# Nouveau Swagger pour POST
post_group_id_param = openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe du bâtiment')
post_param_names_param = openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING), description='Liste des noms de paramètres recherchés')
post_filtre_principal_param = openapi.Schema(type=openapi.TYPE_ARRAY, items=filtre_principal_schema, description='Filtres principaux (optionnel)')
post_filtre_secondaire_param = openapi.Schema(type=openapi.TYPE_ARRAY, items=filtre_secondaire_schema, description='Filtres secondaires (optionnel)')

@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        properties={
            'group_id': post_group_id_param,
            'param_names': post_param_names_param,
            'filtrePrincipal': post_filtre_principal_param,
            'filtreSecondaire': post_filtre_secondaire_param
        },
        required=['group_id','param_names']
    ),
    responses={
        200: openapi.Response(
            description="Statistiques descriptives comparatives avec/sans filtres",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'no_filter': openapi.Schema(type=openapi.TYPE_OBJECT),
                    'principal_filter_only': openapi.Schema(type=openapi.TYPE_OBJECT),
                    'both_filters': openapi.Schema(type=openapi.TYPE_OBJECT),
                    'summary': openapi.Schema(type=openapi.TYPE_OBJECT)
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
    tags=['Values']
)
@api_view(['POST'])
@accept_access_key
def get_all_values_resume_post(request):
    try:
        data = json.loads(request.body.decode('utf-8'))
    except Exception:
        return JsonResponse({'error': 'INVALID_JSON'}, status=status.HTTP_400_BAD_REQUEST)

    group_id = data.get('group_id')
    param_names = data.get('param_names')
    filtre_principal = data.get('filtrePrincipal', [])
    filtre_secondaire = data.get('filtreSecondaire', [])

    if hasattr(request, 'api_key_info'):
        group_id = int(request.api_key_info['group_id'])
    else:
        A = autorization(request.user.get("email"))
        if not group_id or not param_names:
            return JsonResponse({'error': 'MISSING_PARAMETERS'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            group_id = int(group_id)
        except (ValueError, TypeError):
            return JsonResponse({'error': 'INVALID_PARAMETERS_FORMAT'}, status=status.HTTP_400_BAD_REQUEST)
        param_names = [simplify(x.strip()) for x in param_names if x and isinstance(x, str)]
        if not A.group(group_id):
            return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    if not group_id or not param_names:
        return JsonResponse({'error': 'MISSING_PARAMETERS'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        group_id = int(group_id)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'INVALID_PARAMETERS_FORMAT'}, status=status.HTTP_400_BAD_REQUEST)

    param_names = [simplify(x.strip()) for x in param_names if x and isinstance(x, str)]
    
    DB_group = database("usergroup")
    group = DB_group.get_rows_from_attr("id", group_id)
    if not group or "tablename" not in group[0]:
        return JsonResponse({'error': 'GROUPE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)
    
    group_basename = group[0]["tablename"]
    
    try:
        import time
        start_time = time.time()

        # 1. Statistiques sans aucun filtre
        conditions_no_filter = build_filter_conditions()
        stats_no_filter = calculate_statistics_for_dataset(param_names, group_basename, conditions_no_filter)

        # 2. Statistiques avec filtre principal seulement
        conditions_principal_only = build_filter_conditions(filtre_principal, None)
        stats_principal_only = calculate_statistics_for_dataset(param_names, group_basename, conditions_principal_only)

        # 3. Statistiques avec les deux filtres
        conditions_both_filters = build_filter_conditions(filtre_principal, filtre_secondaire)
        stats_both_filters = calculate_statistics_for_dataset(param_names, group_basename, conditions_both_filters)

        processing_time = round(time.time() - start_time, 2)

        # Calcul des résumés comparatifs - utiliser les nombres d'IDs cohérents
        total_no_filter = get_filtered_count(group_basename, conditions_no_filter)
        total_principal_only = get_filtered_count(group_basename, conditions_principal_only)
        total_both_filters = get_filtered_count(group_basename, conditions_both_filters)

        
        filter_reduction_percentage = 0
        if total_no_filter > 0:
            filter_reduction_percentage = ((total_no_filter - total_both_filters) / total_no_filter) * 100
        
        return JsonResponse(
            {
                'no_filter': {
                    'statistics': stats_no_filter,
                    'total_records': total_no_filter,
                    'description': "Données complètes sans filtres"
                },
                'principal_filter_only': {
                    'statistics': stats_principal_only,
                    'total_records': total_principal_only,
                    'description': "Données avec filtre principal seulement"
                },
                'both_filters': {
                    'statistics': stats_both_filters,
                    'total_records': total_both_filters,
                    'description': "Données avec filtre principal et secondaire"
                },
                'summary': {
                    'group_id': group_id,
                    'parameters_count': len(param_names),
                    'parameters_analyzed': param_names,
                    'total_records_no_filter': total_no_filter,
                    'total_records_principal_filter': total_principal_only,
                    'total_records_both_filters': total_both_filters,
                    'filter_reduction_percentage': round(filter_reduction_percentage, 2),
                    'has_principal_filter': bool(filtre_principal),
                    'has_secondaire_filter': bool(filtre_secondaire)
                },
                'performance_info': {
                    'processing_time_seconds': processing_time
                }
            },
            status=status.HTTP_200_OK
        )
        
    except Exception as e:
        return JsonResponse(
            {'error': f'DATABASE_ERROR: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

