from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.http import JsonResponse
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.references import get_table_name


@swagger_auto_schema(
    method='get',
    manual_parameters=[
        openapi.Parameter('group_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
        openapi.Parameter('year', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=False,
                          description='Filtrer sur une année précise'),
        openapi.Parameter('meter_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=False),
    ],
    responses={200: openapi.Response('Résultats qualité')},
    tags=['Performances Réelles'],
)
@api_view(["GET"])
def rp_quality_results_get(request):
    group_id = request.GET.get("group_id")
    year = request.GET.get("year")
    meter_id = request.GET.get("meter_id")

    if not group_id:
        return JsonResponse({"error": "group_id requis"}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    if not A.group(int(group_id)):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)

    try:
        quality_table = get_table_name(group_id=int(group_id), table_type="quality_results")
        meters_table = get_table_name(group_id=int(group_id), table_type="meters")
        inputs_table = get_table_name(group_id=int(group_id), table_type="inputs")
        bdd_results = database(quality_table)
        bdd_meters = database(meters_table)
        bdd_inputs = database(inputs_table)
    except Exception as e:
        return JsonResponse({"error": f"Erreur database: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    try:
        conditions = []
        if year:
            conditions.append(["year", "=", int(year)])
        if meter_id:
            conditions.append(["meter_id", "=", int(meter_id)])
        results = bdd_results.get_rows_where(conditions) if conditions else bdd_results.get_all_rows()
    except Exception:
        results = []

    # Enrich with meter info
    meter_cache = {}
    inputs_cache = {}

    def get_meter_info(mid):
        if mid not in meter_cache:
            rows = bdd_meters.get_rows_where([["id", "=", mid]])
            meter_cache[mid] = rows[0] if rows else {}
        m = meter_cache[mid]
        bat_id = m.get("bat_id")
        if bat_id not in inputs_cache:
            irows = bdd_inputs.get_rows_where([["id", "=", bat_id]])
            inputs_cache[bat_id] = irows[0] if irows else {}
        bat = inputs_cache[bat_id]
        return {
            "meter_type": m.get("meter_type", ""),
            "meter_ref":  m.get("meter_ref", "") or "",
            "level": m.get("level", ""),
            "id_site": bat.get("id_site", ""),
            "id_batiment": bat.get("id_batiment", ""),
            "id_section": bat.get("id_section", ""),
        }

    data = []
    for r in results:
        mid = r.get("meter_id")
        info = get_meter_info(mid) if mid else {}
        data.append({
            "id": r.get("id"),
            "meter_id": mid,
            "year": r.get("year"),
            "check_name": r.get("check_name"),
            "is_valid": r.get("is_valid"),
            "value": r.get("value"),
            "message": r.get("message"),
            "computed_at": str(r.get("computed_at", "")),
            **info,
        })

    return JsonResponse({"ok": True, "results": data}, status=status.HTTP_200_OK)
