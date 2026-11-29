from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import JSONParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ...Utils.access_key_decorator import accept_access_key
import json

scope_param = openapi.Parameter(
    name='scope',
    in_=openapi.IN_QUERY,
    description=(
        "`membre` : uniquement les groupes dont l'utilisateur est membre, y compris "
        "pour un ADMIN. Absent : un ADMIN reçoit tous les groupes."
    ),
    type=openapi.TYPE_STRING,
    enum=['membre'],
    required=False
)

@swagger_auto_schema(
    method='get',
    manual_parameters=[scope_param],
    responses={
        200: openapi.Response(
            description="Liste de tous les groupes",
            schema=openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        'id': openapi.Schema(type=openapi.TYPE_INTEGER),
                        'name': openapi.Schema(type=openapi.TYPE_STRING),
                        'emails': openapi.Schema(type=openapi.TYPE_STRING),
                        'calculation': openapi.Schema(type=openapi.TYPE_STRING)
                    }
                )
            )
        ),
        400: openapi.Response(
            description="Erreur dans la requête",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        )
    },
    tags=['Groupes']
)
@api_view(['GET'])
@accept_access_key
def get_all_groups(request):
    if hasattr(request, 'api_key_info'):
        key = request.api_key_info
        try:
            DB = database("usergroup")
            available_cols = DB.get_columns()
            req_cols = ["id", "name", "emails"]
            if "calculation" in available_cols:
                req_cols.append("calculation")
            groups = DB.get_rows_from_attr("id", int(key['group_id']))
            for g in groups:
                if "calculation" not in g:
                    g["calculation"] = ""
            return JsonResponse(groups, safe=False, status=status.HTTP_200_OK)
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    # Les pages de travail demandent `scope=membre` : la quasi-totalité des
    # endpoints exige l'appartenance au groupe, ADMIN compris, et lui proposer
    # un groupe dont il n'est pas membre ne lui ouvrirait que des refus. La vue
    # complète reste celle de la gestion des groupes.
    if A.admin() and request.GET.get("scope") != "membre":
        try:
            L_groups = []
            DB = database("usergroup")
            # Vérifie explicitement si la colonne 'calculation' existe pour éviter les exceptions
            available_cols = DB.get_columns()
            req_cols = ["id", "name", "emails"]
            include_calc = "calculation" in available_cols
            if include_calc:
                req_cols.append("calculation")
            groups = DB.get_list(req_cols)
            # Si la colonne n'existe pas, injecte une valeur vide pour compatibilité
            if not include_calc:
                for g in groups:
                    g["calculation"] = ""
            for g in groups:
                L_groups.append(g)
            return JsonResponse(L_groups, safe=False, status=status.HTTP_200_OK)
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
    try:
        L_groups = []
        DB = database("usergroup")
        available_cols = DB.get_columns()
        req_cols = ["id", "name", "emails"]
        include_calc = "calculation" in available_cols
        if include_calc:
            req_cols.append("calculation")
        groups = DB.get_list(req_cols)
        if not include_calc:
            for g in groups:
                g["calculation"] = ""
        for g in groups:
            if A.group(g.get("id")) :
                L_groups.append(g)
        return JsonResponse(L_groups, safe=False, status=status.HTTP_200_OK)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
