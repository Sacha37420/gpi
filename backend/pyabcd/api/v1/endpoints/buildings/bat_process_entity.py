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
            'row_index': openapi.Schema(type=openapi.TYPE_INTEGER, description='Index de la ligne à traiter')
        },
        required=['session_id', 'group_id', 'row_index']
    ),
    responses={
        200: openapi.Response(
            description="Traitement réussi pour la ligne",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'ok': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'row_index': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'status': openapi.Schema(type=openapi.TYPE_STRING),
                    'message': openapi.Schema(type=openapi.TYPE_STRING),
                    'operation': openapi.Schema(type=openapi.TYPE_STRING),
                    'building_id': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Schema(type=openapi.TYPE_INTEGER)
                    ),
                    'operation_type': openapi.Schema(type=openapi.TYPE_STRING),
                    'buildings_to_recalculate': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                'building_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                'operation': openapi.Schema(type=openapi.TYPE_STRING),
                                'row_number': openapi.Schema(type=openapi.TYPE_INTEGER)
                            }
                        )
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
    operation_description="Étape 2: Traite une ligne spécifique depuis les données temporaires et l'ajoute aux tables finales."
)
@api_view(["POST", "OPTIONS"])
@parser_classes([JSONParser])
@csrf_exempt
def bat_process_entity(request):
    """
    Étape 2: Traite une ligne spécifique depuis la base temporaire et l'insère dans les tables finales.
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
    row_index = request.data.get("row_index")
    
    if session_id is None or group_id is None or row_index is None:
        return JsonResponse({"error": "Paramètres requis (session_id, group_id, row_index)"}, status=status.HTTP_400_BAD_REQUEST)
    
    # Vérification d'autorisation
    A = autorization(request.user.get("email"))
    if not A.group(int(group_id)):
        return JsonResponse(
            {'error': 'Utilisateur non autorisé'},
            status=status.HTTP_401_UNAUTHORIZED
        )
    # Traitement d'une entité importée : opération de masse, GESTIONNAIRE.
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
        
        # Récupérer les données de la ligne spécifique
        temp_rows = temp_db.get_rows_where([
            ["session_id", "=", session_id],
            ["group_id", "=", int(group_id)],
            ["row_index", "=", int(row_index)]
        ])
        
        if not temp_rows:
            return JsonResponse({"error": f"Aucune donnée trouvée pour la ligne {row_index}"}, status=status.HTTP_404_NOT_FOUND)
        
        temp_row = temp_rows[0]
        group_basename = temp_row['group_basename']
        row_data_str = temp_row['row_data']
        # `.get` et non `[...]` : une session préparée avant l'ajout de cette
        # colonne est encore en base et doit pouvoir être traitée. La source
        # sera simplement absente de la provenance, ce qui est exact.
        filename = temp_row.get('filename')
        
        # Deserializer les données JSON
        try:
            row_data = json.loads(row_data_str)
        except Exception as e:
            return JsonResponse({"error": f"Erreur parsing données ligne (JSON): {str(e)}"}, status=status.HTTP_400_BAD_REQUEST)
        
    except Exception as e:
        return JsonResponse({"error": f"Erreur database: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    # Traitement avec la classe Bats
    try:
        bats = Bats(group_basename)
        
        # Utilisation de la classe Bats SANS calculs automatiques (comme dans l'original)
        result = bats.add_line(
            row_data,
            auto_calculate=False,
            # Les enregistrements sont comptés à partir de 1, comme le fait
            # l'autre porte d'import (`bataddxlsx`), alors que `row_index` est
            # un index interne à partir de 0 : une même ligne du même classeur
            # doit porter la même citation par les deux chemins.
            provenance=prov.entree(
                prov.ORIGINE_IMPORT,
                source=filename,
                citation=f"enregistrement {int(row_index) + 1} du classeur",
            ),
        )
        
        # Préparer la réponse en fonction du résultat
        response_data = {
            'ok': True,
            'row_index': int(row_index),
            'status': result['status'],
            'message': result.get('message', ''),
            'operation': result.get('operation', ''),
            'building_id': result.get('building_id', []),
            'buildings_to_recalculate': [],
            # Colonnes réservées retirées par Bats (transversalité, § 7.4).
            'reserved_columns_ignored': result.get('reserved_ignored', []),
        }
        
        if result['status'] == 'success':
            # Déterminer le type d'opération
            if result['operation'].startswith('created'):
                operation_type = 'created'
            elif result['operation'].startswith('updated'):
                operation_type = 'updated'
            else:
                operation_type = 'unknown'
            
            response_data['operation_type'] = operation_type
            
            # Ajouter les bâtiments à la liste de recalcul
            if 'building_id' in result and result['building_id']:
                building_ids = result['building_id']
                if isinstance(building_ids, list):
                    for building_id in building_ids:
                        response_data['buildings_to_recalculate'].append({
                            'building_id': building_id,
                            'group_id': int(group_id),
                            'operation': operation_type,
                            'row_number': int(row_index) + 1  # +1 pour correspondre à la numérotation humaine
                        })
                else:
                    response_data['buildings_to_recalculate'].append({
                        'building_id': building_ids,
                        'group_id': int(group_id),
                        'operation': operation_type,
                        'row_number': int(row_index) + 1
                    })
        else:
            # En cas d'erreur, inclure les détails
            response_data['operation_type'] = 'error'
        
    except Exception as e:
        return JsonResponse({
            'ok': False,
            'row_index': int(row_index),
            'status': 'error',
            'message': f'Erreur inattendue - {str(e)[:100]}',
            'operation': '',
            'building_id': [],
            'operation_type': 'error',
            'buildings_to_recalculate': []
        }, status=status.HTTP_200_OK)  # Retourner 200 car c'est une erreur métier, pas technique
    
    return JsonResponse(response_data, status=status.HTTP_200_OK)