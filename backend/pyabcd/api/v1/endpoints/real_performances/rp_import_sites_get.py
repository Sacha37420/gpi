from rest_framework.decorators import api_view
from rest_framework import status
from django.http import JsonResponse
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.references import get_table_name
from ...Utils.Text import simplify

_COL_ID_SITE = simplify("id_site")  # → "idsite" (simplify strips underscores)


@api_view(["GET"])
def rp_import_sites_get(request):
    group_id = request.query_params.get("group_id")
    if not group_id:
        return JsonResponse({"error": "group_id requis"}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    if not A.group(int(group_id)):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)

    try:
        inputs_table = get_table_name(group_id=int(group_id), table_type="inputs")
        bdd = database(inputs_table)
        rows = bdd.get_all_rows()
        sites = sorted(set(
            str(r.get(_COL_ID_SITE, "")).strip()
            for r in rows
            if r.get(_COL_ID_SITE) and str(r.get(_COL_ID_SITE)).strip()
        ))
        return JsonResponse({"ok": True, "sites": sites}, status=status.HTTP_200_OK)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
