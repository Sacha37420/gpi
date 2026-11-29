from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ...Utils.identifiants import L_identifiants
import requests

group_id_param = openapi.Parameter(
    name='group_id',
    in_=openapi.IN_QUERY,
    description='ID du groupe du bâtiment',
    type=openapi.TYPE_INTEGER,
    required=True
)
site_id_param = openapi.Parameter(
    name='site_id',
    in_=openapi.IN_QUERY,
    description='ID du site',
    type=openapi.TYPE_STRING,
    required=False
)
record_id_param = openapi.Parameter(
	name='record_id',
	in_=openapi.IN_QUERY,
	description='ID du site',
	type=openapi.TYPE_STRING,
	required=False
)

@swagger_auto_schema(
    method='get',
    manual_parameters=[group_id_param, site_id_param, record_id_param],
    responses={
        200: openapi.Response(
            description="Bâtiments RNB récupérés avec succès",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'batiments à recalculer': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING))
                }
            )
        ),
        400: openapi.Response(
            description="Erreur dans la requête",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        401: openapi.Response(
            description="Utilisateur non autorisé",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        )
    },
    tags=['Bâtiments']
)
@api_view(['GET'])
def get_batiments_rnb_unit(request):
    A = autorization(request.user.get("email"))
    group_id = request.GET.get('group_id')
    site_id = request.GET.get('site_id')
    record_id = request.GET.get('record_id')
    if not group_id or ((not site_id) and (not record_id)):
        return JsonResponse({'error': 'MISSING_PARAMETERS'}, status=status.HTTP_400_BAD_REQUEST)
    group_id = int(group_id)
    if not A.group(group_id):
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)
    # Collecte via API externe : écrit de la donnée, réservée au CONTRIBUTEUR.
    if not A.contributeur():
        return JsonResponse({'error': "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)
    DB_group = database("usergroup")
    group = DB_group.get_rows_from_attr('id', group_id)
    if not group or "tablename" not in group[0]:
        return JsonResponse({'error': 'GROUPE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)
    group_basename = group[0]["tablename"]
    DB_inputs = database(f"{group_basename}inputs")
    L_colnames = DB_inputs.get_columns()
    adresse_col = next((c for c in L_colnames if c.lower() == "adresse"), None)
    commune_col = next((c for c in L_colnames if c.lower() == "commune"), None)
    if not adresse_col or not commune_col :
        return JsonResponse({'error': 'COLONNES_MANQUANTES'}, status=status.HTTP_400_BAD_REQUEST)
    if site_id :
        rows_site = DB_inputs.get_rows_from_attr(simplify(L_identifiants[2]), site_id)
    else :
        rows_site = DB_inputs.get_rows_from_attr('id', record_id)
    if not rows_site:
        return JsonResponse({'error': 'SITE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)
    if len(rows_site) != 1:
        return JsonResponse({'error': 'DIVISION_DEJA_EFFECTUEE', 'detail': 'Plus d’un enregistrement pour ce site.'}, status=status.HTTP_400_BAD_REQUEST)
    row = rows_site[0]
    adresse = row.get(adresse_col)
    commune = row.get(commune_col)
    if not adresse or not commune:
        return JsonResponse({'error': 'ADRESSE_COMMUNE_MANQUANTE'}, status=status.HTTP_400_BAD_REQUEST)
    result = []
    rnb_url = f"https://rnb-api.beta.gouv.fr/api/alpha/buildings/address?q={adresse},{commune}"
    rnb_json = None
    try:
        rnb_resp = requests.get(rnb_url)
        if rnb_resp.status_code == 200:
            rnb_json = rnb_resp.json()
            first_bat = True
            for bat in rnb_json.get("results", []):
                new_row = row.copy()
                new_row[simplify(L_identifiants[1])] = bat.get("rnb_id")
                new_row[simplify(L_identifiants[0])] = bat.get("rnb_id")
                coords = bat.get("point", {}).get("coordinates")
                if coords and isinstance(coords, (list, tuple)) and len(coords) == 2:
                    new_row[simplify("_latitude_")] = coords[1]
                    new_row[simplify("_longitude_")] = coords[0]
                if first_bat :
                    #update the original row with the first building info
                    DB_inputs.update_row(row["id"], new_row)
                    first_bat = False
                else :
                    #supprime l'id de new row
                    if "id" in new_row:
                        del new_row["id"]
                    DB_inputs.add_row(new_row)
        #récupération des id de tout les bâtiments à recalculer
        result = [row.get("id") for row in DB_inputs.get_rows_from_attr(simplify(L_identifiants[2]), site_id)]
    except Exception:
        pass
    return JsonResponse({
        "batiments à recalculer": result
    }, status=status.HTTP_200_OK)
