from django.http import JsonResponse
from django.db import transaction
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils import conseil_regles_store
from ...Excel import kind_analysis_cache
from .calculation_add import _cleanup_existing_data
import logging

logger = logging.getLogger(__name__)

# Catalogue d'un kind : mêmes tables que _cleanup_existing_data (calculation_add.py),
# déjà utilisée en interne pour vider un kind avant réimport -- réutilisée ici telle
# quelle pour la suppression définitive.
CATALOG_TABLES = ["inputs", "datas", "indicators", "metadatas"]

kind_id_param = openapi.Parameter(
    name='kind_id',
    in_=openapi.IN_QUERY,
    description="ID du kind (méthode de calcul) concerné",
    type=openapi.TYPE_INTEGER,
    required=True
)
confirm_name_param = openapi.Parameter(
    name='confirm_name',
    in_=openapi.IN_QUERY,
    description=(
        "Nom exact du kind, requis pour confirmer la suppression définitive "
        "(DELETE uniquement — ignoré en GET)."
    ),
    type=openapi.TYPE_STRING,
    required=False
)


def _count_kind_elements(kind_id: int) -> dict:
    counts = {}
    for table_name in CATALOG_TABLES:
        db = database(table_name)
        counts[table_name] = len(db.get_rows_from_attr("kind_id", kind_id)) if db.exist() else 0
    return counts


@swagger_auto_schema(
    method='get',
    manual_parameters=[kind_id_param],
    responses={
        200: openapi.Response(
            description="Aperçu de ce que la suppression définitive de ce kind supprimerait",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'kind_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'kind_name': openapi.Schema(type=openapi.TYPE_STRING),
                    'counts': openapi.Schema(type=openapi.TYPE_OBJECT),
                    'total': openapi.Schema(type=openapi.TYPE_INTEGER),
                }
            )
        ),
        400: openapi.Response(description="Paramètre manquant ou invalide"),
        401: openapi.Response(description="Utilisateur non autorisé"),
        404: openapi.Response(description="Kind introuvable"),
    },
    tags=['Calculs'],
    operation_description=(
        "Aperçu (sans suppression) du contenu d'un kind — nombre d'inputs/datas/"
        "indicators/metadatas — avant suppression définitive éventuelle."
    )
)
@swagger_auto_schema(
    method='delete',
    manual_parameters=[kind_id_param, confirm_name_param],
    responses={
        200: openapi.Response(description="Kind supprimé définitivement"),
        400: openapi.Response(description="Paramètre manquant, invalide, ou confirmation incorrecte"),
        401: openapi.Response(description="Utilisateur non autorisé"),
        404: openapi.Response(description="Kind introuvable"),
        500: openapi.Response(description="Erreur serveur"),
    },
    tags=['Calculs'],
    operation_description=(
        "Supprime DÉFINITIVEMENT un kind : toutes ses lignes inputs/datas/indicators/"
        "metadatas, puis le kind lui-même. N'affecte PAS les données de groupe "
        "({tablename}default/{tablename}indicators) : leurs colonnes peuvent être "
        "partagées (même nom simplifié) avec un autre kind, donc jamais supprimées "
        "automatiquement ici. Nécessite confirm_name égal au nom exact du kind, en plus "
        "de l'autorisation admin — opération irréversible."
    )
)
@api_view(['GET', 'DELETE'])
def kind_delete(request):
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse(
            {'error': 'Utilisateur non autorisé'},
            status=status.HTTP_401_UNAUTHORIZED
        )

    try:
        kind_id = int(request.GET.get('kind_id'))
    except (TypeError, ValueError):
        return JsonResponse(
            {'error': 'Paramètre kind_id requis (entier)'},
            status=status.HTTP_400_BAD_REQUEST
        )

    kind_db = database("kind")
    kind_rows = kind_db.get_rows_from_attr("id", kind_id)
    if not kind_rows:
        return JsonResponse(
            {'error': f"Aucun kind avec id={kind_id}"},
            status=status.HTTP_404_NOT_FOUND
        )
    kind_name = kind_rows[0]["name"]
    counts = _count_kind_elements(kind_id)

    if request.method == 'GET':
        return JsonResponse({
            'kind_id': kind_id,
            'kind_name': kind_name,
            'counts': counts,
            'total': sum(counts.values()),
        }, status=status.HTTP_200_OK)

    # DELETE : confirmation explicite du nom exigée, au-delà de la seule autorisation
    # admin -- suppression définitive et irréversible.
    confirm_name = request.GET.get('confirm_name')
    if confirm_name != kind_name:
        return JsonResponse({
            'error': (
                "Confirmation manquante ou incorrecte : le paramètre confirm_name doit "
                f"être exactement égal au nom du kind ({kind_name!r})."
            ),
            'kind_id': kind_id,
            'kind_name': kind_name,
            'counts': counts,
        }, status=status.HTTP_400_BAD_REQUEST)

    try:
        with transaction.atomic():
            _cleanup_existing_data(kind_id)
            conseil_regles_store.effacer_kind(kind_id)
            kind_db.delete_row(kind_id)
        # L'analyse mémorisée décrit une méthode qui n'existe plus : la garder
        # ferait servir un fantôme jusqu'à expiration du cache.
        kind_analysis_cache.invalider(kind_id)
    except Exception as e:
        logger.error(f"Erreur suppression kind_id={kind_id} ({kind_name!r}): {e}", exc_info=True)
        return JsonResponse(
            {'error': f"Erreur lors de la suppression : {e}"},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

    logger.warning(f"Kind supprimé définitivement : id={kind_id}, name={kind_name!r}, counts={counts}")
    return JsonResponse({
        'ok': True,
        'kind_id': kind_id,
        'kind_name': kind_name,
        'deleted_counts': counts,
    }, status=status.HTTP_200_OK)
