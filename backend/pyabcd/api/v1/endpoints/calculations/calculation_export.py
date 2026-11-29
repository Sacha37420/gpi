from django.http import HttpResponse, JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Excel.excel_writter.Excel_writter import Excel_writter
import logging

logger = logging.getLogger(__name__)

kind_id_param = openapi.Parameter(
    name='kind_id',
    in_=openapi.IN_QUERY,
    description='ID du type de calcul (kind).',
    type=openapi.TYPE_INTEGER,
    required=True
)
group_id_param = openapi.Parameter(
    name='group_id',
    in_=openapi.IN_QUERY,
    description='ID du groupe',
    type=openapi.TYPE_INTEGER,
    required=True
)

@swagger_auto_schema(
    method='get',
    manual_parameters=[kind_id_param, group_id_param],
    responses={
        200: openapi.Response(
            description="Fichier Excel exporté avec succès",
            content={'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': {}}
        ),
        400: openapi.Response(
            description="Paramètres manquants ou invalides",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT,
                                  properties={'error': openapi.Schema(type=openapi.TYPE_STRING)})
        ),
        401: openapi.Response(
            description="Utilisateur non autorisé",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT,
                                  properties={'error': openapi.Schema(type=openapi.TYPE_STRING)})
        ),
        403: openapi.Response(
            description="Réservé aux administrateurs",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT,
                                  properties={'error': openapi.Schema(type=openapi.TYPE_STRING)})
        ),
        500: openapi.Response(
            description="Erreur serveur",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT,
                                  properties={'error': openapi.Schema(type=openapi.TYPE_STRING)})
        )
    },
    tags=['Calculs']
)
@api_view(['GET'])
def export_excel(request):
    from ...Utils.autorized import autorization

    # Export « formules » : le classeur produit expose les méthodes de calcul
    # (formules réelles). Il est donc RÉSERVÉ AUX ADMINISTRATEURS — même critère
    # que l'endpoint v1/authisadmin qui pilote l'affichage du bouton côté UI.
    # (Le futur export « valeurs seules / VBA » aura son propre endpoint sans
    # cette restriction.)
    user = request.user
    email = user.get("email") if hasattr(user, "get") else getattr(user, "email", None)
    if not email or not autorization(email).admin():
        return JsonResponse(
            {'error': "Export réservé aux administrateurs"},
            status=status.HTTP_403_FORBIDDEN
        )

    A = autorization(email)

    try:
        group_id = int(request.GET.get('group_id'))
        kind_id = int(request.GET.get('kind_id'))
    except (TypeError, ValueError):
        return JsonResponse(
            {'error': 'Paramètres group_id et kind_id requis (entiers)'},
            status=status.HTTP_400_BAD_REQUEST
        )

    # Défense en profondeur : en plus d'être admin, l'utilisateur doit être
    # rattaché au groupe. Choix conservateur (jamais plus permissif qu'avant) ;
    # si les admins doivent pouvoir exporter n'importe quel groupe, retirer ce test.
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
        writter = Excel_writter(
            schema="pyabcd",
            excel_file_path=None,
            kind_id=kind_id,
            group_id=group_id,
            create_new=True
        )

        excel_bytes = writter.get_excel_bytes()
        filename = f"groupe_{group_id}_kind_{kind_id}_export.xlsx"

        response = HttpResponse(
            excel_bytes.read(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        logger.info(f"Export Excel réussi : {filename}")
        return response

    except Exception as e:
        logger.error(f"Erreur lors de l'export Excel group={group_id} kind={kind_id}: {str(e)}", exc_info=True)
        return JsonResponse(
            {'error': f'Erreur inattendue: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
