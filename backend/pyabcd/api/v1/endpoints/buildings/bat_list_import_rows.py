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
import json

@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        properties={
            'import_basename': openapi.Schema(type=openapi.TYPE_STRING, description='Nom de la base de données d\'import')
        },
        required=['import_basename']
    ),
    responses={
        200: openapi.Response(
            description="Liste des row_index présents dans la base d'import",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'ok': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'import_basename': openapi.Schema(type=openapi.TYPE_STRING),
                    'rows': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                'row_index': openapi.Schema(type=openapi.TYPE_INTEGER),
                                'session_id': openapi.Schema(type=openapi.TYPE_STRING),
                                'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                'group_basename': openapi.Schema(type=openapi.TYPE_STRING),
                                'row_data_preview': openapi.Schema(type=openapi.TYPE_OBJECT)
                            }
                        )
                    ),
                    'total_count': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'session_id': openapi.Schema(type=openapi.TYPE_STRING),
                    'group_id': openapi.Schema(type=openapi.TYPE_INTEGER)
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
        ),
        404: openapi.Response(
            description="Base d'import non trouvée",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        )
    },
    tags=['Bâtiments'],
    operation_description="Récupère la liste des row_index présents dans une base de données d'import spécifique."
)
@api_view(["POST", "OPTIONS"])
@parser_classes([JSONParser])
@csrf_exempt
def bat_list_import_rows(request):
    """
    Récupère la liste des row_index présents dans une base de données d'import spécifique.
    """
    
    # Gestion explicite des requêtes OPTIONS pour CORS preflight
    if request.method == 'OPTIONS':
        response = JsonResponse({'status': 'OK'}, status=200)
        response['Access-Control-Allow-Origin'] = '*'
        response['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
        response['Access-Control-Allow-Headers'] = 'accept, accept-encoding, authorization, content-type, dnt, origin, user-agent, x-csrftoken, x-requested-with, x-request-timeout'
        response['Access-Control-Max-Age'] = '86400'
        return response
    
    user_email = request.user.get("email")
    import_basename = request.data.get("import_basename")
    
    if not import_basename:
        return JsonResponse(
            {"error": "Paramètre requis (import_basename)"},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    if not user_email:
        return JsonResponse(
            {'error': 'Utilisateur non authentifié'},
            status=status.HTTP_401_UNAUTHORIZED
        )
    
    # Consultation des lignes d'un import : réservée au rôle GESTIONNAIRE,
    # comme l'import lui-même. Le filtrage par owner_email plus bas reste la
    # barrière principale ; la garde rend l'intention explicite. Le commentaire
    # « Vérification d'autorisation basique » ne couvrait jusqu'ici aucun code.
    if not autorization(user_email).gestionnaire():
        return JsonResponse(
            {'error': "Accès refusé : rôle GESTIONNAIRE requis"},
            status=status.HTTP_403_FORBIDDEN
        )

    try:
        # Convertir import_basename (qui peut être un session_id) en basename correct
        # Si c'est déjà un basename complet, on le garde tel quel
        # Si c'est un session_id, on le convertit au format basename
        if import_basename.startswith('temp_bat_import_'):
            # C'est déjà un basename complet
            search_basename = import_basename
        else:
            # C'est probablement un session_id, convertir en basename
            # session_id format: "xxx-xxx-xxx" -> basename: "temp_bat_import_xxx_xxx_xxx"
            search_basename = f"temp_bat_import_{import_basename.replace('-', '_')}"
        
        # Vérifier que la base d'import appartient bien à l'utilisateur
        import_registry_db = database(user_import_base_name)
        import_records = import_registry_db.get_rows_where([
            ["basename", "=", search_basename],
            ["owner_email", "=", user_email],
            ["type", "=", 'bat_import']
        ])
        
        if not import_records:
            return JsonResponse(
                {"error": "Base d'import non trouvée ou accès non autorisé"},
                status=status.HTTP_404_NOT_FOUND
            )
        
        # Accéder à la base de données d'import avec le basename correct
        temp_db = database(search_basename)
        
        # Récupérer toutes les lignes de la base d'import
        all_rows = temp_db.get_all_rows()
        
        if not all_rows:
            return JsonResponse(
                {
                    'ok': True,
                    'import_basename': import_basename,
                    'rows': [],
                    'total_count': 0,
                    'session_id': None,
                    'group_id': None
                },
                status=status.HTTP_200_OK
            )
        
        # Traiter les données pour l'affichage
        processed_rows = []
        session_id = None
        group_id = None
        
        for row in all_rows:
            # Extraire les informations de base
            row_index = row.get('row_index')
            row_session_id = row.get('session_id')
            row_group_id = row.get('group_id')
            group_basename = row.get('group_basename')
            row_data_str = row.get('row_data', '{}')
            
            # Parser les données pour créer un aperçu
            try:
                row_data = json.loads(row_data_str)
                # Créer un aperçu limité (premières clés seulement)
                row_data_preview = dict(list(row_data.items())[:5])  # Première 5 clés
            except Exception:
                row_data_preview = {'error': 'Données non lisibles'}
            
            processed_rows.append({
                'row_index': row_index,
                'session_id': row_session_id,
                'group_id': row_group_id,
                'group_basename': group_basename,
                'row_data_preview': row_data_preview
            })
            
            # Mémoriser session_id et group_id pour la réponse globale
            if session_id is None:
                session_id = row_session_id
            if group_id is None:
                group_id = row_group_id
        
        # Trier par row_index
        processed_rows.sort(key=lambda x: x.get('row_index', 0))
        
    except Exception as e:
        print(f"Erreur lors de la récupération des lignes d'import: {str(e)}")
        return JsonResponse(
            {"error": f"Erreur database: {str(e)}"},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
    
    return JsonResponse(
        {
            'ok': True,
            'import_basename': import_basename,
            'rows': processed_rows,
            'total_count': len(processed_rows),
            'session_id': session_id,
            'group_id': group_id
        },
        status=status.HTTP_200_OK
    )