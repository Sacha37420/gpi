from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import JSONParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from django.views.decorators.csrf import csrf_exempt
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...batiments.batiments import Bats
from ...enrichment import provenance as prov
import json

@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        properties={
            'session_id': openapi.Schema(type=openapi.TYPE_STRING, description='ID de session de la préparation d\'import'),
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe du bâtiment'),
            'process_all': openapi.Schema(type=openapi.TYPE_BOOLEAN, description='Si true, traite toutes les lignes en une fois', default=False)
        },
        required=['session_id', 'group_id']
    ),
    responses={
        200: openapi.Response(
            description="Traitement en lot réussi",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'ok': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'total_rows': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'success_count': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'error_count': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'operations': openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        properties={
                            'created': openapi.Schema(type=openapi.TYPE_INTEGER),
                            'updated': openapi.Schema(type=openapi.TYPE_INTEGER)
                        }
                    ),
                    'buildings_to_recalculate': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                'building_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                'operation': openapi.Schema(type=openapi.TYPE_STRING)
                            }
                        )
                    ),
                    'success_rate': openapi.Schema(type=openapi.TYPE_NUMBER),
                    'status_message': openapi.Schema(type=openapi.TYPE_STRING),
                    'errors': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Schema(type=openapi.TYPE_STRING)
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
        )
    },
    tags=['Bâtiments'],
    operation_description="Traite toutes les lignes d'une session d'import en lot pour reproduire le comportement original de bat_add_xlsx."
)
@api_view(["POST", "OPTIONS"])
@parser_classes([JSONParser])
@csrf_exempt
def bat_process_all(request):
    """
    Traite toutes les lignes d'une session d'import en lot pour reproduire le comportement original.
    """
    
    # Gestion explicite des requêtes OPTIONS pour CORS preflight
    if request.method == 'OPTIONS':
        response = JsonResponse({'status': 'OK'}, status=200)
        response['Access-Control-Allow-Origin'] = '*'
        response['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
        response['Access-Control-Allow-Headers'] = 'accept, accept-encoding, authorization, content-type, dnt, origin, user-agent, x-csrftoken, x-requested-with, x-request-timeout'
        response['Access-Control-Max-Age'] = '86400'
        return response
    
    user = request.user
    session_id = request.data.get("session_id")
    group_id = request.data.get("group_id")
    process_all = request.data.get("process_all", False)
    
    if not session_id or not group_id:
        return JsonResponse({"error": "Paramètres requis (session_id, group_id)"}, status=status.HTTP_400_BAD_REQUEST)
    
    # Vérification d'autorisation
    A = autorization(request.user.get("email"))
    if not A.group(int(group_id)):
        return JsonResponse(
            {'error': 'Utilisateur non autorisé'},
            status=status.HTTP_401_UNAUTHORIZED
        )
    # Traitement de tout l'import : opération de masse, GESTIONNAIRE.
    if not A.gestionnaire():
        return JsonResponse(
            {'error': "Accès refusé : rôle GESTIONNAIRE requis"},
            status=status.HTTP_403_FORBIDDEN
        )

    # Initialisation des bases de données
    try:
        # Base temporaire
        temp_table_name = f"temp_bat_import_{session_id.replace('-', '_')}"
        temp_db = database(temp_table_name)
        
        # Récupérer toutes les données de la session
        temp_rows = temp_db.get_rows_where([
            ["session_id", "=", session_id],
            ["group_id", "=", int(group_id)]
        ])
        
        if not temp_rows:
            return JsonResponse({"error": "Aucune donnée trouvée pour cette session"}, status=status.HTTP_404_NOT_FOUND)
        
        # Trier par row_index pour traiter dans l'ordre
        temp_rows.sort(key=lambda x: x['row_index'])
        
        group_basename = temp_rows[0]['group_basename']
        # `.get` : une session préparée avant l'ajout de cette colonne est
        # encore en base. La source sera alors absente de la provenance, ce qui
        # est exact — mieux qu'un nom de fichier deviné.
        filename = temp_rows[0].get('filename')

    except Exception as e:
        return JsonResponse({"error": f"Erreur database: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    # Traitement avec la classe Bats (reproduction du comportement original)
    try:
        bats = Bats(group_basename)
        
        # Statistiques de traitement
        success_count = 0
        error_count = 0
        errors = []
        created_count = 0
        updated_count = 0
        buildings_to_recalculate = []
        
        # Étape 1 : parsing JSON de toutes les lignes (identique à l'original, pas
        # d'accès DB ici) — on ne garde que les lignes valides pour le traitement
        # batché ci-dessous, les erreurs de parsing sont comptabilisées immédiatement.
        parsed_rows = []  # [(row_number, row_data)]
        for temp_row in temp_rows:
            row_index = temp_row['row_index']
            row_number = row_index + 1  # Numérotation humaine
            row_data_str = temp_row['row_data']
            try:
                row_data = json.loads(row_data_str)
            except Exception as e:
                error_msg = f"Ligne {row_number}: Erreur parsing JSON - {str(e)[:100]}"
                errors.append(error_msg)
                error_count += 1
                continue
            parsed_rows.append((row_number, row_data))

        # Étape 2 : traitement batché (un nombre minimal d'allers-retours DB au lieu
        # d'un add_line() par ligne importée, cf. Phase 1 to_do_calculate.md).
        # Utilisation de la classe Bats SANS calculs automatiques (comme dans l'original)
        batch_results = bats.add_lines_batch(
            [row_data for _, row_data in parsed_rows], auto_calculate=False,
            # Une entrée par ligne : chacune cite son propre rang, celui que
            # les messages d'erreur de cet endpoint emploient déjà.
            provenances=[
                prov.entree(prov.ORIGINE_IMPORT, source=filename,
                            citation=f"enregistrement {row_number} du classeur")
                for row_number, _ in parsed_rows
            ],
        )

        # Colonnes réservées retirées par Bats (transversalité, § 7.4), à dire.
        colonnes_reservees = sorted({
            nom for result in batch_results for nom in result.get('reserved_ignored', [])
        })

        for (row_number, row_data), result in zip(parsed_rows, batch_results):
            try:
                if result['status'] == 'success':
                    success_count += 1
                    
                    # Compter les opérations spécifiques
                    if result['operation'].startswith('created'):
                        try:
                            created_buildings = int(result['operation'].split(" ")[-1])
                            created_count += created_buildings
                        except:
                            created_count += 1
                        operation_type = 'created'
                    elif result['operation'].startswith('updated'):
                        try:
                            updated_buildings = int(result['operation'].split(" ")[-1])
                            updated_count += updated_buildings
                        except:
                            updated_count += 1
                        operation_type = 'updated'
                    else:
                        operation_type = 'unknown'
                    
                    # Ajouter les bâtiments à la liste de recalcul
                    if 'building_id' in result and result['building_id']:
                        building_ids = result['building_id']
                        if isinstance(building_ids, list):
                            for building_id in building_ids:
                                buildings_to_recalculate.append({
                                    'building_id': building_id,
                                    'group_id': int(group_id),
                                    'operation': operation_type,
                                    'row_number': row_number
                                })
                        else:
                            buildings_to_recalculate.append({
                                'building_id': building_ids,
                                'group_id': int(group_id),
                                'operation': operation_type,
                                'row_number': row_number
                            })
                    else:
                        print(f"⚠️ Ligne {row_number}: Aucun building_id retourné par la classe Bats")
                else:
                    error_msg = f"Ligne {row_number}: {result['message']}"
                    errors.append(error_msg)
                    try:
                        error_count += int(result['operation'].split(" ")[-1])
                    except:
                        error_count += 1
            except Exception as e:
                error_msg = f'Ligne {row_number}: Erreur inattendue - {str(e)[:100]}'
                errors.append(error_msg)
                error_count += 1
        
        # Nettoyage de la liste de recalcul - supprimer les entrées sans building_id
        buildings_to_recalculate = [
            building for building in buildings_to_recalculate 
            if building.get('building_id') is not None
        ]
        
        # Statistiques de correspondance ligne/bâtiment
        lines_with_buildings = len(buildings_to_recalculate)
        lines_without_buildings = success_count - lines_with_buildings
        
        if lines_without_buildings > 0:
            print(f"⚠️ {lines_without_buildings} lignes traitées n'ont pas retourné d'ID de bâtiment pour le recalcul")
        
        # Si trop d'erreurs, retourner une erreur globale
        if error_count > 0 and error_count >= len(temp_rows) / 2:
            return JsonResponse(
                {
                    'error': 'TOO_MANY_ERRORS',
                    'details': errors[:10],  # Limiter les détails d'erreur
                    'success_count': success_count,
                    'error_count': error_count
                },
                status=status.HTTP_400_BAD_REQUEST
            )
            
    except Exception as e:
        import logging
        logging.error(f"Erreur lors du traitement en lot: {str(e)}")
        return JsonResponse(
            {'error': 'DATABASE_ERROR'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
    
    # Réponse de succès avec statistiques détaillées (identique à l'original)
    response_data = {
        'ok': True,
        'total_rows': len(temp_rows),
        'success_count': success_count,
        'error_count': error_count,
        'operations': {
            'created': created_count,
            'updated': updated_count
        },
        'buildings_to_recalculate': buildings_to_recalculate,
        'processing_method': 'Bats_without_auto_calculations_batch',
        'recalculation': {
            'mode': 'liste_bâtiments',
            'buildings_count': len(buildings_to_recalculate),
            'message': f'{len(buildings_to_recalculate)} bâtiments nécessitent un recalcul' if buildings_to_recalculate else 'Aucun bâtiment à recalculer'
        }
    }
    
    # Ajouter les erreurs si il y en a (mais pas trop)
    if errors:
        response_data['errors'] = errors[:5]  # Limiter à 5 erreurs max
        response_data['has_more_errors'] = len(errors) > 5
    
    # Ajouter des informations sur la performance
    success_rate = (success_count / len(temp_rows)) * 100 if len(temp_rows) > 0 else 0
    response_data['success_rate'] = round(success_rate, 2)
    
    # Message de statut global (identique à l'original)
    if error_count == 0:
        if buildings_to_recalculate:
            response_data['status_message'] = f"✅ Traitement réussi: {success_count} bâtiments traités, {len(buildings_to_recalculate)} à recalculer"
        else:
            response_data['status_message'] = f"✅ Traitement réussi: {success_count} bâtiments traités, aucun recalcul nécessaire"
    elif success_count > error_count:
        response_data['status_message'] = f"⚠️ Traitement partiellement réussi: {success_count} succès, {error_count} erreurs"
    else:
        response_data['status_message'] = f"❌ Nombreuses erreurs: {error_count} erreurs sur {len(temp_rows)} lignes"
    if colonnes_reservees:
        response_data['reserved_columns_ignored'] = colonnes_reservees
        response_data['status_message'] += (
            f" — {len(colonnes_reservees)} colonne(s) réservée(s) ignorée(s), remplie(s) "
            "automatiquement par le Bilan thermique ou les Performances réelles : "
            + ", ".join(colonnes_reservees)
        )
    
    return JsonResponse(response_data, status=status.HTTP_200_OK)