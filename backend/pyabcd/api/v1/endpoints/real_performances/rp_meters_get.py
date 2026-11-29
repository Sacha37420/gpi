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
        openapi.Parameter('bat_ids',  openapi.IN_QUERY, type=openapi.TYPE_STRING,  required=False,
                          description='Liste de bat_id séparés par des virgules pour filtrer les compteurs'),
    ],
    responses={200: openapi.Response('Liste des compteurs')},
    tags=['Performances Réelles'],
)
@api_view(["GET"])
def rp_meters_get(request):
    group_id = request.GET.get("group_id")
    if not group_id:
        return JsonResponse({"error": "group_id requis"}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    if not A.group(int(group_id)):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)

    bat_ids_param = request.GET.get("bat_ids")
    bat_ids_filter = (
        [int(x) for x in bat_ids_param.split(",") if x.strip().lstrip("-").isdigit()]
        if bat_ids_param else None
    )

    try:
        meters_table = get_table_name(group_id=int(group_id), table_type="meters")
        inputs_table = get_table_name(group_id=int(group_id), table_type="inputs")
        bdd_meters = database(meters_table)
        bdd_inputs = database(inputs_table)
    except Exception as e:
        return JsonResponse({"error": f"Erreur database: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    try:
        if bat_ids_filter is not None:
            if not bat_ids_filter:
                meters = []
            else:
                placeholders = ", ".join(["%s"] * len(bat_ids_filter))
                rows = bdd_meters.executeall(
                    f"SELECT * FROM {bdd_meters.table_scheme}.{bdd_meters.table_name}"
                    f" WHERE bat_id IN ({placeholders})",
                    bat_ids_filter,
                )
                cols = bdd_meters.get_columns()
                meters = [dict(zip(cols, row)) for row in rows]
        else:
            meters = bdd_meters.get_all_rows()
    except Exception:
        meters = []

    # Reading stats — one aggregate query for all meters at once
    readings_stats: dict = {}  # meter_id → {reading_count, dt_min, dt_max}
    try:
        readings_table = get_table_name(group_id=int(group_id), table_type="readings")
        bdd_readings = database(readings_table)
        if bdd_readings.check().exist():
            rows = bdd_readings.executeall(
                f"SELECT meter_id, COUNT(*), MIN(dt)::text, MAX(dt)::text"
                f" FROM {bdd_readings.table_scheme}.{bdd_readings.table_name}"
                f" GROUP BY meter_id"
            )
            for row in rows:
                readings_stats[row[0]] = {
                    "reading_count": row[1],
                    "dt_min": row[2],
                    "dt_max": row[3],
                }
    except Exception:
        pass

    # Enrich with bat identifiers
    result = []
    inputs_cache = {}
    for m in meters:
        bat_id = m.get("bat_id")
        if bat_id not in inputs_cache:
            rows = bdd_inputs.get_rows_where([["id", "=", bat_id]])
            inputs_cache[bat_id] = rows[0] if rows else {}
        bat_row = inputs_cache[bat_id]
        mid = m.get("id")
        stats = readings_stats.get(mid, {})
        result.append({
            "meter_id": mid,
            "bat_id": bat_id,
            "level": m.get("level"),
            "meter_type": m.get("meter_type"),
            "meter_ref": m.get("meter_ref", ""),
            "is_exterior": bool(m.get("is_exterior", False)),
            "id_site": bat_row.get("id_site", ""),
            "id_batiment": bat_row.get("id_batiment", ""),
            "id_section": bat_row.get("id_section", ""),
            "reading_count": stats.get("reading_count", 0),
            "dt_min": stats.get("dt_min"),
            "dt_max": stats.get("dt_max"),
        })

    return JsonResponse({"ok": True, "meters": result}, status=status.HTTP_200_OK)
