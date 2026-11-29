from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.response import Response
from rest_framework import status
from django.db import connection
import psycopg2.sql as sql
from ...Database import BDD_schema_cache as schema_cache
from ...Utils.autorized import autorization

@swagger_auto_schema(
    method='post',
    manual_parameters=[
        openapi.Parameter('prefix', openapi.IN_QUERY, description="Préfixe des tables à supprimer", type=openapi.TYPE_STRING, required=True),
        openapi.Parameter('force', openapi.IN_QUERY, description="Forcer la suppression de plus de 50 tables (maximum 1000)", type=openapi.TYPE_BOOLEAN, required=False, default=False)
    ],
    responses={
        200: openapi.Response(
            description="Tables supprimées avec succès",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'message': openapi.Schema(type=openapi.TYPE_STRING),
                    'deleted_tables': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_STRING)
                    ),
                    'errors': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_STRING)
                    )
                }
            )
        ),
        400: openapi.Response(
            description="Erreur dans les paramètres",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        401: openapi.Response(
            description="Accès non autorisé",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        500: openapi.Response(
            description="Erreur serveur",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        )
    },
    tags=['Files-Admin']
)
@api_view(['POST'])
def admin_delete_tables_by_prefix(request):
    """
    Supprime toutes les tables dont le nom commence par le préfixe donné (admin only).
    Utilisez force=true pour supprimer plus de 50 tables (maximum 1000).
    """
    prefix = request.query_params.get('prefix')
    force = request.query_params.get('force', 'false').lower() == 'true'
    
    if not prefix:
        return Response({'error': 'Le préfixe est requis.'}, status=status.HTTP_400_BAD_REQUEST)
    A = autorization(request.user.get("email"))
    if not A.admin():
        return Response(
            {"error": "Accès refusé: droits administrateur requis"},
            status=status.HTTP_401_UNAUTHORIZED
        )
    try:
        # Utilisation de la connexion Django pour rester dans l'écosystème Django
        with connection.cursor() as cur:
            # Récupérer les tables à supprimer
            cur.execute("""
                SELECT tablename FROM pg_tables WHERE schemaname = 'pyabcd' AND tablename LIKE %s
            """, (prefix + '%',))
            tables = [row[0] for row in cur.fetchall()]
            
            # Limite de sécurité : 50 tables par défaut, 1000 avec force=true
            max_tables = 1000 if force else 50
            if len(tables) > max_tables:
                force_message = "" if force else " Utilisez force=true pour augmenter la limite à 1000 tables."
                return Response(
                    {'error': f'Trop de tables trouvées ({len(tables)}). Limite de sécurité: {max_tables} tables maximum.{force_message}'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            
            if not tables:
                return Response({'message': f'Aucune table trouvée avec le préfixe "{prefix}"', 'deleted_tables': []}, status=status.HTTP_200_OK)
            
            deleted = []
            errors = []
            
            for table in tables:
                try:
                    # Utiliser sql.Identifier pour correctement échapper le nom de table
                    query = sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(
                        sql.Identifier('pyabcd', table)
                    )
                    cur.execute(query)
                    schema_cache.invalidate('pyabcd', table)
                    deleted.append(table)
                except Exception as e:
                    errors.append(f"Erreur suppression table {table}: {str(e)}")
            
            # La connexion se ferme automatiquement avec Django
        
        response_data = {'deleted_tables': deleted}
        if errors:
            response_data['errors'] = errors
            response_data['message'] = f"{len(deleted)} tables supprimées, {len(errors)} erreurs"
        else:
            response_data['message'] = f"{len(deleted)} tables supprimées avec succès"
        
        return Response(response_data, status=status.HTTP_200_OK)
        
    except psycopg2.Error as e:
        return Response(
            {'error': f'Erreur de base de données: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
    except Exception as e:
        return Response(
            {'error': f'Erreur inattendue: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
