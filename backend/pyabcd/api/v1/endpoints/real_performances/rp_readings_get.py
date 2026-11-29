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
        openapi.Parameter('meter_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
        openapi.Parameter('dt_from', openapi.IN_QUERY, type=openapi.TYPE_STRING, required=False,
                          description='Début de la période (YYYY-MM-DD ou YYYY-MM-DD HH:MM:SS)'),
        openapi.Parameter('dt_to', openapi.IN_QUERY, type=openapi.TYPE_STRING, required=False,
                          description='Fin de la période (YYYY-MM-DD ou YYYY-MM-DD HH:MM:SS)'),
    ],
    responses={200: openapi.Response('Relevés du compteur')},
    tags=['Performances Réelles'],
)
@api_view(["GET"])
def rp_readings_get(request):
    group_id = request.GET.get("group_id")
    meter_id = request.GET.get("meter_id")
    dt_from = request.GET.get("dt_from")
    dt_to = request.GET.get("dt_to")

    if not group_id or not meter_id:
        return JsonResponse({"error": "group_id et meter_id sont requis"}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    if not A.group(int(group_id)):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)

    try:
        readings_table = get_table_name(group_id=int(group_id), table_type="readings")
        bdd_readings = database(readings_table)
    except Exception as e:
        return JsonResponse({"error": f"Erreur database: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    try:
        conditions = [["meter_id", "=", int(meter_id)]]
        if dt_from:
            conditions.append(["dt", ">=", dt_from])
        if dt_to:
            conditions.append(["dt", "<=", dt_to])
        readings = bdd_readings.get_rows_where(conditions)
    except Exception:
        readings = []

    data = [{"id": r.get("id"), "dt": str(r.get("dt", "")), "value": r.get("value")} for r in readings]
    data.sort(key=lambda x: x["dt"])

    return JsonResponse({"ok": True, "meter_id": int(meter_id), "readings": data}, status=status.HTTP_200_OK)
