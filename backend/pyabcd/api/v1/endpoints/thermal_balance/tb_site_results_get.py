from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.db import DatabaseError, transaction
from django.http import JsonResponse
from .....thermal_balance import services, sites
from ._access import module_refusal


@swagger_auto_schema(
    method='get',
    operation_summary="Carte des flux d'un site : ses bâtiments étudiés dans un repère commun",
    operation_description=(
        "Lecture seule, rôle ADMIN (tout le module) et membre du groupe. Les résultats repris "
        "dans le parc (colonnes « BT … ») restent, eux, lisibles par tous les membres par les "
        "endpoints ordinaires des valeurs. Chaque bâtiment du site (au sens du parc) "
        "est rendu montré — sommets ramenés au repère du site, altitude absolue — ou écarté avec sa "
        "raison : sans étude, sans résultat, sans maillage, sans repère, sans altitude de sol, "
        "au-delà du plafond de triangles du site. Une seule légende, calculée sur l'ensemble des "
        "bâtiments montrés."
    ),
    manual_parameters=[
        openapi.Parameter('group_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
        openapi.Parameter('id_site', openapi.IN_QUERY, type=openapi.TYPE_STRING, required=True),
    ],
    responses={200: openapi.Response('La carte du site'), 404: openapi.Response('Site ou groupe inconnu')},
    tags=['Bilan thermique'],
)
@api_view(["GET"])
def tb_site_results_get(request):
    try:
        group_id = int(request.GET.get("group_id"))
    except (TypeError, ValueError):
        return JsonResponse({"error": "group_id requis (entier)"}, status=status.HTTP_400_BAD_REQUEST)
    id_site = (request.GET.get("id_site") or "").strip()
    if not id_site:
        return JsonResponse({"error": "id_site requis"}, status=status.HTTP_400_BAD_REQUEST)
    refusal = module_refusal(request, group_id)
    if refusal is not None:
        return refusal
    try:
        # Point de sauvegarde, comme tb_sites_get : une lecture en échec ne doit
        # pas laisser avortée la transaction ouverte autour de la requête.
        with transaction.atomic():
            payload = services.describe_site(group_id, id_site)
    except (sites.GroupNotFound, services.ServiceError) as exc:
        return JsonResponse({"error": str(exc)}, status=status.HTTP_404_NOT_FOUND)
    except sites.InputsUnavailable as exc:
        return JsonResponse({"error": str(exc)}, status=status.HTTP_409_CONFLICT)
    except DatabaseError as exc:
        return JsonResponse({"error": f"Lecture impossible : {exc}"},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    return JsonResponse(payload, status=status.HTTP_200_OK)
