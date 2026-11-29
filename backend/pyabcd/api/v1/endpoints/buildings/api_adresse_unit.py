
import json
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

mapping_param = openapi.Parameter(
	name='mapping',
	in_=openapi.IN_QUERY,
	description='Mapping JSON des valeurs API vers les valeurs à charger (optionnel)',
	type=openapi.TYPE_STRING,
	required=False
)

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
	manual_parameters=[group_id_param, site_id_param, mapping_param, record_id_param],
	responses={
		200: openapi.Response(
			description="Données Adresse récupérées avec succès",
			schema=openapi.Schema(
				type=openapi.TYPE_OBJECT,
				properties={
					'adresse_api_result': openapi.Schema(type=openapi.TYPE_OBJECT),
					'updated_columns': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Schema(type=openapi.TYPE_STRING)),
					'new_values': openapi.Schema(type=openapi.TYPE_OBJECT)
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
def get_batiment_adresse_unit(request):
	# Params
	mapping_str = request.GET.get('mapping')
	mapping = None
	if mapping_str:
		try:
			mapping = json.loads(mapping_str)
		except Exception:
			mapping = None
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
	adresse_col = next((c for c in L_colnames if simplify(c) == simplify("adresse")), None)
	commune_col = next((c for c in L_colnames if simplify(c) == simplify("commune")), None)
	latitude_col = next((c for c in L_colnames if simplify(c) == simplify("_latitude_")), None)
	longitude_col = next((c for c in L_colnames if simplify(c) == simplify("_longitude_")), None)
	if not adresse_col or not commune_col or not latitude_col or not longitude_col:
		return JsonResponse({'error': 'COLONNES_MANQUANTES'}, status=status.HTTP_400_BAD_REQUEST)
	if site_id :
		rows_site = DB_inputs.get_rows_from_attr(simplify(L_identifiants[2]), site_id)
	else :
		rows_site = DB_inputs.get_rows_from_attr('id', record_id)
	if not rows_site:
		return JsonResponse({'error': 'SITE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)
	row = rows_site[0]
	adresse = row.get(adresse_col)
	commune = row.get(commune_col)
	latitude = row.get(latitude_col)
	longitude = row.get(longitude_col)
	if not adresse or not commune:
		return JsonResponse({'error': 'ADRESSE_COMMUNE_MANQUANTE'}, status=status.HTTP_400_BAD_REQUEST)
	# Si latitude et longitude sont déjà présentes, ne pas faire l'appel API
	if latitude is not None and longitude is not None:
		return JsonResponse({
			"adresse_api_result": {},
			"updated_columns": [],
			"new_values": {}
		}, status=status.HTTP_200_OK)
	adresse_url = f"https://api-adresse.data.gouv.fr/search/?q={adresse},{commune}"
	adresse_json = None
	updated_columns = []
	new_values = {}
	try:
		resp = requests.get(adresse_url)
		if resp.status_code == 200:
			adresse_json = resp.json()
			# Extract coordinates from the first feature
			features = adresse_json.get('features', [])
			if features and isinstance(features, list):
				geometry = features[0].get('geometry', {})
				coordinates = geometry.get('coordinates', [])
				if len(coordinates) >= 2:
					longitude_val = coordinates[0]
					latitude_val = coordinates[1]
					# Update latitude if not present
					if latitude is None:
						for row2 in rows_site:
							DB_inputs.update_row(row2['id'], {latitude_col: latitude_val})
						updated_columns.append(latitude_col)
						new_values[latitude_col] = latitude_val
					# Update longitude if not present
					if longitude is None:
						for row2 in rows_site:
							DB_inputs.update_row(row2['id'], {longitude_col: longitude_val})
						updated_columns.append(longitude_col)
						new_values[longitude_col] = longitude_val
	except Exception:
		adresse_json = None
	return JsonResponse({
		"adresse_api_result": adresse_json if adresse_json else {},
		"updated_columns": updated_columns,
		"new_values": new_values
	}, status=status.HTTP_200_OK)
