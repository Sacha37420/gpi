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
from ...transversalite.catalogue import CODE_REFUS_ECRITURE, refus_d_ecriture
import requests


def find(elem, key2):
	if isinstance(elem,dict):
		if key2 in elem :
			return elem[key2]
		else :
			for k in elem:
				ose = find(elem[k], key2)
				if not(ose == None) :
					return ose
	if isinstance(elem,list):
		for o in elem:
			ose = find(o, key2)
			if not(ose == None) :
				return ose
	return None
	

column_name_param = openapi.Parameter(
	name='column_name',
	in_=openapi.IN_QUERY,
	description='Nom de la colonne à mettre à jour',
	type=openapi.TYPE_STRING,
	required=True
)
api_param_param = openapi.Parameter(
	name='api_param',
	in_=openapi.IN_QUERY,
	description='Nom du paramètre renvoyé par l’API',
	type=openapi.TYPE_STRING,
	required=True
)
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
	manual_parameters=[group_id_param, site_id_param, column_name_param, api_param_param, mapping_param, record_id_param ],
	responses={
		200: openapi.Response(
			description="Données BDNB récupérées avec succès",
			schema=openapi.Schema(
				type=openapi.TYPE_OBJECT,
				properties={
					'bdnb_api_result': openapi.Schema(type=openapi.TYPE_OBJECT)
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
def get_batiment_bdnb_unit(request):
	column_name = request.GET.get('column_name')
	api_param = request.GET.get('api_param')
	mapping_str = request.GET.get('mapping')
	mapping = None
	invmapping = {}
	if mapping_str:
		try:
			mapping = json.loads(mapping_str)
			# Correction : si mapping est une chaîne, le décoder une fois de plus
			if isinstance(mapping, str):
				mapping = json.loads(mapping)
			for x in mapping:
				invmapping[simplify(mapping[x])] = x
		except Exception:
			mapping = None
	A = autorization(request.user.get("email"))
	group_id = request.GET.get('group_id')
	site_id = request.GET.get('site_id')
	rec_id = request.GET.get('record_id')
	if not group_id or ((not site_id) and (not rec_id)) :
		return JsonResponse({'error': 'MISSING_PARAMETERS'}, status=status.HTTP_400_BAD_REQUEST)
	group_id = int(group_id)
	if not A.group(group_id):
		return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)
	# Collecte via API externe : écrit de la donnée, réservée au CONTRIBUTEUR.
	if not A.contributeur():
		return JsonResponse({'error': "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)
	# Colonne réservée (transversalité, § 7.4) : projetée, jamais collectée.
	# Refusée avant l'appel externe, qui ne servirait à rien.
	refus = refus_d_ecriture(column_name) if column_name else None
	if refus:
		return JsonResponse({'error': CODE_REFUS_ECRITURE, 'message': refus}, status=status.HTTP_403_FORBIDDEN)
	DB_group = database("usergroup")
	group = DB_group.get_rows_from_attr('id', group_id)
	if not group or "tablename" not in group[0]:
		return JsonResponse({'error': 'GROUPE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)
	group_basename = group[0]["tablename"]
	DB_inputs = database(f"{group_basename}inputs")
	L_colnames = DB_inputs.get_columns()
	adresse_col = next((c for c in L_colnames if c.lower() == "adresse"), None)
	commune_col = next((c for c in L_colnames if c.lower() == "commune"), None)
	if not adresse_col or not commune_col:
		return JsonResponse({'error': 'COLONNES_MANQUANTES'}, status=status.HTTP_400_BAD_REQUEST)
	if site_id :
		rows_site = DB_inputs.get_rows_from_attr(simplify(L_identifiants[2]), site_id)
	else :
		rows_site = DB_inputs.get_rows_from_attr('id',rec_id)
	if not rows_site or len(rows_site) == 0:
		return JsonResponse({'error': 'SITE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)
	adresse = rows_site[0].get(adresse_col)
	commune = rows_site[0].get(commune_col)
	if not adresse or not commune:
		return JsonResponse({'error': 'ADRESSE_COMMUNE_MANQUANTE'}, status=status.HTTP_400_BAD_REQUEST)
	bdnb_url = f"https://api.bdnb.io/v1/bdnb/geocodage?q={adresse},{commune}"
	bdnb_json = None
	api_value = None
	try:
		resp = requests.get(bdnb_url)
		if resp.status_code == 200:
			bdnb_json = resp.json()
			bat_group_id = bdnb_json.get('features',[])[0].get('properties',{}).get('id')
			bdnb_url2 = f"https://api.bdnb.io/v1/bdnb/donnees/batiment_groupe_complet/adresse?limit=1&cle_interop_adr=eq.{bat_group_id}"
			resp2 = requests.get(bdnb_url2)
			if resp2.status_code == 200:
				bdnb_json = resp2.json()
				if column_name and api_param:
					
						value = find(bdnb_json, api_param)
						if invmapping and simplify(value) in invmapping:
							api_value = invmapping[simplify(value)]
						else:
							api_value = value
						for row in rows_site :
							row[simplify(column_name)] = api_value
							DB_inputs.update_row(row['id'], {simplify(column_name): api_value})
	except Exception:
		bdnb_json = None
	return JsonResponse({
		"bdnb_api_result": bdnb_json if bdnb_json else {},
		"updated_column": column_name,
		"new_value": api_value
	}, status=status.HTTP_200_OK)
