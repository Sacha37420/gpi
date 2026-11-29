from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import JSONParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from django.views.decorators.csrf import csrf_exempt
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.identifiants import user_import_base_name
import datetime

@swagger_auto_schema(
    method='get',
    responses={
        200: openapi.Response(
            description="Liste des bases de données d'import créées par l'utilisateur",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'ok': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'imports': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                'basename': openapi.Schema(type=openapi.TYPE_STRING),
                                'owner_email': openapi.Schema(type=openapi.TYPE_STRING),
                                'type': openapi.Schema(type=openapi.TYPE_STRING),
                                'created_at': openapi.Schema(type=openapi.TYPE_STRING),
                                'session_id': openapi.Schema(type=openapi.TYPE_STRING)
                            }
                        )
                    ),
                    'total_count': openapi.Schema(type=openapi.TYPE_INTEGER)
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
    tags=['Bâtiments'],
    operation_description="Récupère la liste des bases de données d'import créées par l'utilisateur connecté."
)
@api_view(["GET", "OPTIONS"])
@parser_classes([JSONParser])
@csrf_exempt
def bat_list_user_imports(request):
    """
    Récupère la liste des bases de données d'import créées par l'utilisateur connecté.
    """
    
    # Gestion explicite des requêtes OPTIONS pour CORS preflight
    if request.method == 'OPTIONS':
        response = JsonResponse({'status': 'OK'}, status=200)
        response['Access-Control-Allow-Origin'] = '*'
        response['Access-Control-Allow-Methods'] = 'GET, OPTIONS'
        response['Access-Control-Allow-Headers'] = 'accept, accept-encoding, authorization, content-type, dnt, origin, user-agent, x-csrftoken, x-requested-with, x-request-timeout'
        response['Access-Control-Max-Age'] = '86400'
        return response
    
    user_email = request.user.get("email")
    if not user_email:
        return JsonResponse(
            {'error': 'Utilisateur non authentifié'},
            status=status.HTTP_401_UNAUTHORIZED
        )
    
    # Consultation de ses propres imports : réservée au rôle GESTIONNAIRE,
    # comme l'import lui-même. Le filtrage par owner_email plus bas reste la
    # barrière principale ; la garde rend l'intention explicite — `A` était
    # jusqu'ici construit puis jamais utilisé.
    A = autorization(user_email)
    if not A.gestionnaire():
        return JsonResponse(
            {'error': "Accès refusé : rôle GESTIONNAIRE requis"},
            status=status.HTTP_403_FORBIDDEN
        )

    try:
        # Récupérer les bases de données d'import de l'utilisateur
        import_db = database(user_import_base_name)
        user_imports = import_db.get_rows_where([
            ["owner_email", "=", user_email],
            ["type", "=", 'bat_import']
        ])
        
        # Enrichir les données avec des informations dérivées
        enriched_imports = []
        for import_record in user_imports:
            enriched_record = dict(import_record)
            
            # Extraire le session_id depuis le basename
            basename = import_record.get('basename', '')
            if basename.startswith('temp_bat_import_'):
                session_id = basename.replace('temp_bat_import_', '').replace('_', '-')
                enriched_record['session_id'] = session_id
            else:
                enriched_record['session_id'] = 'unknown'
            
            # Ajouter une date de création estimée si disponible
            if 'created_at' not in enriched_record or not enriched_record['created_at']:
                enriched_record['created_at'] = 'Non disponible'
            
            enriched_imports.append(enriched_record)
        
        # Trier par date de création (plus récent en premier) si disponible
        enriched_imports.sort(key=lambda x: x.get('created_at', ''), reverse=True)
        
    except Exception as e:
        print(f"Erreur lors de la récupération des imports utilisateur: {str(e)}")
        return JsonResponse(
            {"error": f"Erreur database: {str(e)}"},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
    
    return JsonResponse(
        {
            'ok': True,
            'imports': enriched_imports,
            'total_count': len(enriched_imports)
        },
        status=status.HTTP_200_OK
    )