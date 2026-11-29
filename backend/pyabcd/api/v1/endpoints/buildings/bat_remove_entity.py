from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import JSONParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from django.views.decorators.csrf import csrf_exempt
from ...Database.BDD import database
from ...Utils.autorized import autorization

@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        properties={
            'session_id': openapi.Schema(type=openapi.TYPE_STRING, description='ID de session de la préparation d\'import'),
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe du bâtiment'),
            'row_index': openapi.Schema(type=openapi.TYPE_INTEGER, description='Index de la ligne à supprimer')
        },
        required=['session_id', 'group_id', 'row_index']
    ),
    responses={
        200: openapi.Response(
            description="Suppression réussie de la ligne",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'ok': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'row_index': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'status': openapi.Schema(type=openapi.TYPE_STRING),
                    'message': openapi.Schema(type=openapi.TYPE_STRING),
                    'records_deleted': openapi.Schema(type=openapi.TYPE_INTEGER)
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
        404: openapi.Response(
            description="Ligne non trouvée",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        )
    },
    tags=['Bâtiments'],
    operation_description="Étape 2.5: Supprime une ligne spécifique de la base temporaire après traitement réussi."
)
@api_view(["POST", "OPTIONS"])
@parser_classes([JSONParser])
@csrf_exempt
def bat_remove_entity(request):
    """
    Étape 2.5: Supprime une ligne spécifique de la base temporaire après traitement réussi.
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
    # Suppression : réservée au rôle GESTIONNAIRE.
    if not A.gestionnaire():
        return JsonResponse(
            {'error': "Accès refusé : rôle GESTIONNAIRE requis"},
            status=status.HTTP_403_FORBIDDEN
        )

    # Suppression de la ligne spécifique
    try:
        # Base temporaire
        temp_table_name = f"temp_bat_import_{session_id.replace('-', '_')}"
        temp_db = database(temp_table_name)
        
        # Vérifier que la ligne existe avant de la supprimer
        temp_rows = temp_db.get_rows_where([
            ["session_id", "=", session_id],
            ["group_id", "=", int(group_id)],
            ["row_index", "=", int(row_index)]
        ])
        
        if not temp_rows:
            return JsonResponse(
                {"error": f"Aucune donnée trouvée pour la ligne {row_index}"}, 
                status=status.HTTP_404_NOT_FOUND
            )
        
        # Supprimer la ligne spécifique
        deleted_count = temp_db.delete_rows_where([
            ["session_id", "=", session_id],
            ["group_id", "=", int(group_id)],
            ["row_index", "=", int(row_index)]
        ])
        
        print(f"BAT Remove Entity - Ligne {row_index} supprimée de la session {session_id}")
        
    except Exception as e:
        print(f"Erreur lors de la suppression de la ligne {row_index}: {str(e)}")
        return JsonResponse(
            {"error": f"Erreur database: {str(e)}"}, 
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
    
    return JsonResponse(
        {
            'ok': True,
            'row_index': int(row_index),
            'status': 'deleted',
            'message': f'Ligne {row_index} supprimée avec succès',
            'records_deleted': deleted_count if deleted_count else 1
        },
        status=status.HTTP_200_OK
    )