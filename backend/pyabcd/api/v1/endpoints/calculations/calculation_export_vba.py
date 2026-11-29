from django.http import HttpResponse, JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Excel.excel_writter.Excel_writter_vba import ExcelVbaWriter
import logging

logger = logging.getLogger(__name__)

# .xlsm (classeur prenant en charge les macros).
XLSM_CONTENT_TYPE = "application/vnd.ms-excel.sheet.macroEnabled.12"

kind_id_param = openapi.Parameter(
    name='kind_id', in_=openapi.IN_QUERY, description='ID du type de calcul (kind).',
    type=openapi.TYPE_INTEGER, required=True
)
group_id_param = openapi.Parameter(
    name='group_id', in_=openapi.IN_QUERY, description='ID du groupe',
    type=openapi.TYPE_INTEGER, required=True
)


@swagger_auto_schema(
    method='get',
    manual_parameters=[kind_id_param, group_id_param],
    responses={
        200: openapi.Response(description="Fichier .xlsm (valeurs + recalcul VBA)"),
        400: openapi.Response(description="Paramètres manquants ou invalides"),
        401: openapi.Response(description="Utilisateur non autorisé"),
        501: openapi.Response(description="Modèle VBA absent côté serveur"),
        500: openapi.Response(description="Erreur serveur"),
    },
    tags=['Calculs']
)
@api_view(['GET'])
def export_excel_vba(request):
    """Export « valeurs (VBA) » : la grille ne contient que des valeurs, le
    recalcul se fait hors ligne par macro (cf. Excel_writter_vba).

    Contrairement à l'export « formules » (calculation_export), il n'expose pas
    les formules dans la grille : il n'est donc PAS restreint aux administrateurs,
    seulement à l'appartenance au groupe.
    """
    from ...Utils.autorized import autorization

    user = request.user
    email = user.get("email") if hasattr(user, "get") else getattr(user, "email", None)
    if not email:
        return JsonResponse({'error': 'Utilisateur non authentifié'}, status=status.HTTP_401_UNAUTHORIZED)
    A = autorization(email)

    try:
        group_id = int(request.GET.get('group_id'))
        kind_id = int(request.GET.get('kind_id'))
    except (TypeError, ValueError):
        return JsonResponse(
            {'error': 'Paramètres group_id et kind_id requis (entiers)'},
            status=status.HTTP_400_BAD_REQUEST
        )

    if not A.group(group_id):
        return JsonResponse(
            {'error': 'Utilisateur non autorisé pour ce groupe'},
            status=status.HTTP_401_UNAUTHORIZED
        )

    if kind_id == -1:
        return JsonResponse(
            {'error': 'Export multi-kind non supporté. Veuillez spécifier un kind_id valide.'},
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        writter = ExcelVbaWriter(schema="pyabcd", kind_id=kind_id, group_id=group_id)
        excel_bytes = writter.get_excel_bytes()
        filename = f"groupe_{group_id}_kind_{kind_id}_export.xlsm"

        response = HttpResponse(excel_bytes.read(), content_type=XLSM_CONTENT_TYPE)
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        logger.info(f"Export Excel VBA réussi : {filename}")
        return response

    except FileNotFoundError as e:
        # Modèle .xlsm non déposé côté serveur : fonctionnalité non disponible.
        logger.error(f"Export VBA impossible (modèle absent) : {e}")
        return JsonResponse({'error': str(e)}, status=status.HTTP_501_NOT_IMPLEMENTED)

    except Exception as e:
        logger.error(f"Erreur lors de l'export VBA group={group_id} kind={kind_id}: {str(e)}", exc_info=True)
        return JsonResponse(
            {'error': f'Erreur inattendue: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
