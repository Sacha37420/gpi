from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.db import DatabaseError, transaction
from django.http import JsonResponse
from .....thermal_balance import sites
from .....thermal_balance.studies import studies_by_building
from ._access import module_refusal


@swagger_auto_schema(
    method='get',
    operation_summary="Sites et bâtiments d'un groupe, avec leur point moyen et l'étude existante",
    operation_description=(
        "Lecture seule, rôle ADMIN (tout le module) et membre du groupe : rien n'est créé ni "
        "resynchronisé. Un bâtiment sans étude est rendu avec `study: null`. "
        "`can_write` dit si l'utilisateur peut ouvrir (donc créer) une étude : toujours vrai "
        "pour qui passe le contrôle, conservé pour le frontend."
    ),
    manual_parameters=[
        openapi.Parameter('group_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
    ],
    responses={200: openapi.Response('Sites et bâtiments du groupe')},
    tags=['Bilan thermique'],
)
@api_view(["GET"])
def tb_sites_get(request):
    try:
        group_id = int(request.GET.get("group_id"))
    except (TypeError, ValueError):
        return JsonResponse({"error": "group_id requis (entier)"}, status=status.HTTP_400_BAD_REQUEST)

    refusal = module_refusal(request, group_id)
    if refusal is not None:
        return refusal

    try:
        # Point de sauvegarde : une lecture en échec ne doit pas laisser avortée
        # la transaction que `CurrentUserMiddleware` ouvre autour de la requête.
        with transaction.atomic():
            listing = sites.list_buildings(group_id)
            studies = studies_by_building(group_id, {
                (site['id_site'], building['id_batiment']): building['bat_ids']
                for site in listing['sites'] for building in site['buildings']
            })
    except sites.GroupNotFound as exc:
        return JsonResponse({"error": str(exc)}, status=status.HTTP_404_NOT_FOUND)
    except sites.InputsUnavailable as exc:
        return JsonResponse({"error": str(exc)}, status=status.HTTP_409_CONFLICT)
    except DatabaseError as exc:
        return JsonResponse({"error": f"Lecture de la table d'inputs impossible : {exc}"},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    for site in listing['sites']:
        for building in site['buildings']:
            building['study'] = studies.get((site['id_site'], building['id_batiment']))
            # Les ids de lignes ne servent qu'à comparer avec les liens de l'étude.
            del building['bat_ids']

    return JsonResponse({
        "ok": True,
        "group_id": group_id,
        "can_write": True,
        "sites": listing['sites'],
        "rows_without_key": listing['rows_without_key'],
    }, status=status.HTTP_200_OK)
