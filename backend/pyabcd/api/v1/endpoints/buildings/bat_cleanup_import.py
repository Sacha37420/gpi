from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import JSONParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from django.views.decorators.csrf import csrf_exempt
from ...Database.BDD import database
from ...Database import BDD_schema_cache as schema_cache
from ...Utils.autorized import autorization
from ...Utils.identifiants import user_import_base_name

@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        properties={
            'session_id': openapi.Schema(type=openapi.TYPE_STRING, description='ID de session de la préparation d\'import à nettoyer'),
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe du bâtiment')
        },
        required=['session_id', 'group_id']
    ),
    responses={
        200: openapi.Response(
            description="Nettoyage réussi",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'ok': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'session_id': openapi.Schema(type=openapi.TYPE_STRING),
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
        )
    },
    tags=['Bâtiments'],
    operation_description="Étape 3 (optionnelle): Nettoie les données temporaires d'une session d'import de bâtiments."
)
@api_view(["POST", "OPTIONS"])
@parser_classes([JSONParser])
@csrf_exempt
def bat_cleanup_import(request):
    """
    Étape 3 (optionnelle): Nettoie les données temporaires d'une session d'import.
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
    
    if not session_id or not group_id:
        return JsonResponse({"error": "Paramètres requis (session_id, group_id)"}, status=status.HTTP_400_BAD_REQUEST)
    
    # Vérification d'autorisation
    A = autorization(request.user.get("email"))
    if not A.group(int(group_id)):
        return JsonResponse(
            {'error': 'Utilisateur non autorisé'},
            status=status.HTTP_401_UNAUTHORIZED
        )
    # Nettoyage d'un import : opération de masse réservée au GESTIONNAIRE.
    if not A.gestionnaire():
        return JsonResponse(
            {'error': "Accès refusé : rôle GESTIONNAIRE requis"},
            status=status.HTTP_403_FORBIDDEN
        )

    try:
        # Base temporaire
        temp_table_name = f"temp_bat_import_{session_id.replace('-', '_')}"
        temp_db = database(temp_table_name)
        
        # Compter les enregistrements avant suppression (optionnel pour les stats)
        try:
            temp_rows = temp_db.get_rows_where([
                ["session_id", "=", session_id],
                ["group_id", "=", int(group_id)]
            ])
            records_count = len(temp_rows)
        except Exception:
            # Si on ne peut pas compter, on suppose qu'il y en avait
            records_count = 1
        
        # 1. Supprimer directement la table temporaire - beaucoup plus efficace
        try:
            temp_db.execute(f"DROP TABLE IF EXISTS {temp_db.table_scheme}.{temp_db.table_name}")
            schema_cache.invalidate(temp_db.table_scheme, temp_db.table_name)
            print(f"Table temporaire {temp_table_name} supprimée avec succès")
        except Exception as e:
            print(f"Erreur lors de la suppression de la table {temp_table_name}: {str(e)}")
            # En cas d'échec, essayer de vider la table
            try:
                temp_db.execute(f"DELETE FROM {temp_db.table_scheme}.{temp_db.table_name} WHERE session_id = %s AND group_id = %s", 
                               [session_id, int(group_id)])
                print(f"Table temporaire {temp_table_name} vidée avec succès")
            except Exception as e2:
                print(f"Erreur lors du vidage de la table {temp_table_name}: {str(e2)}")
                raise e2
        
        # 2. Supprimer l'enregistrement correspondant dans user_import_base_name
        user_email = request.user.get("email")
        if user_email:
            try:
                import_registry_db = database(user_import_base_name)
                deleted_count = import_registry_db.delete_rows_where([
                    ["basename", "=", temp_table_name],
                    ["owner_email", "=", user_email],
                    ["type", "=", 'bat_import']
                ])
                print(f"Enregistrement import supprimé du registre: {deleted_count} ligne(s)")
            except Exception as e:
                print(f"Erreur lors de la suppression du registre d'import: {str(e)}")
                # Ne pas échouer pour cette erreur - la table temporaire est déjà supprimée
        
    except Exception as e:
        return JsonResponse({"error": f"Erreur nettoyage: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    return JsonResponse(
        {
            'ok': True,
            'session_id': session_id,
            'records_deleted': records_count
        },
        status=status.HTTP_200_OK
    )