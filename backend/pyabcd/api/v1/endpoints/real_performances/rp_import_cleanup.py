from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from ...Database.BDD import database
from ...Database import BDD_schema_cache as schema_cache
from ...Utils.autorized import autorization
from .rp_import_session_store import session_delete


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['session_id', 'group_id'],
        properties={
            'session_id': openapi.Schema(type=openapi.TYPE_STRING),
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
        }
    ),
    responses={200: openapi.Response('Nettoyage réussi'), 400: openapi.Response('Erreur')},
    tags=['Performances Réelles'],
)
@api_view(["POST"])
@parser_classes([JSONParser])
def rp_import_cleanup(request):
    session_id = request.data.get("session_id")
    group_id = request.data.get("group_id")

    if not session_id or not group_id:
        return JsonResponse({"error": "Paramètres requis (session_id, group_id)"}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    if not A.group(int(group_id)):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)
    # Nettoyage d'une session d'import : réservé au rôle CONTRIBUTEUR, comme
    # l'import lui-même — c'est son propre brouillon qu'on efface.
    if not A.contributeur():
        return JsonResponse({"error": "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)

    try:
        temp_table_name = f"temp_rp_import_{session_id.replace('-', '_')}"
        temp_db = database(temp_table_name)
        try:
            rows = temp_db.get_rows_where([["session_id", "=", session_id]])
            records_count = len(rows)
        except Exception:
            records_count = 0
        temp_db.execute(f"DROP TABLE IF EXISTS {temp_db.table_scheme}.{temp_db.table_name}")
        schema_cache.invalidate(temp_db.table_scheme, temp_db.table_name)
    except Exception as e:
        return JsonResponse({"error": f"Erreur nettoyage: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    session_delete(session_id)

    return JsonResponse({
        'ok': True,
        'session_id': session_id,
        'records_deleted': records_count,
    }, status=status.HTTP_200_OK)
