import json
import math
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

def get_bbox(lat, lon, delta_m):
    # 1° latitude ≈ 111 km, 1° longitude ≈ 111 km * cos(latitude)
    delta_deg_lat = delta_m / 111000.0
    delta_deg_lon = delta_m / (111000.0 * math.cos(math.radians(lat)))
    return [lon - delta_deg_lon, lat - delta_deg_lat, lon + delta_deg_lon, lat + delta_deg_lat]

def get_unique_dpe(lat, lon, min_delta=10, max_delta=100, step=10):
    for delta in range(max_delta, min_delta-1, -step):
        bbox = get_bbox(lat, lon, delta)
        bbox_str = ','.join([str(round(x, 8)) for x in bbox])
        url = f"https://data.ademe.fr/data-fair/api/v1/datasets/dpe-tertiaire/lines?page=1&after=1&size=100&bbox={bbox_str}"
        resp = requests.get(url)
        if resp.status_code == 200:
            data = resp.json()
            results = data.get('results', []) if 'results' in data else data.get('lines', [])
            if len(results) == 1:
                return results[0]
            elif len(results) == 0:
                continue
    return None

def levenshtein(a, b):
    # Distance de Levenshtein simple
    if a == b:
        return 0
    if len(a) == 0:
        return len(b)
    if len(b) == 0:
        return len(a)
    v0 = [i for i in range(len(b) + 1)]
    v1 = [0] * (len(b) + 1)
    for i in range(len(a)):
        v1[0] = i + 1
        for j in range(len(b)):
            cost = 0 if a[i] == b[j] else 1
            v1[j + 1] = min(v1[j] + 1, v0[j + 1] + 1, v0[j] + cost)
        v0, v1 = v1, v0
    return v0[len(b)]

def find_best_dpe_by_address(results, adresse, commune, simplify_func, seuil=10):
    cible = simplify_func(adresse) + simplify_func(commune)
    best = None
    best_score = None
    for bat in results:
        geo_adr = bat.get("geo_adresse", "")
        score = levenshtein(simplify_func(geo_adr), cible)
        if best_score is None or score < best_score:
            best = bat
            best_score = score
    if best_score is not None and best_score <= seuil:
        return best
    return None

@swagger_auto_schema(
	method='get',
	manual_parameters=[group_id_param, site_id_param, column_name_param, api_param_param, mapping_param, record_id_param],
	responses={
		200: openapi.Response(
			description="Données DPE Tertiaire récupérées avec succès",
			schema=openapi.Schema(
				type=openapi.TYPE_OBJECT,
				properties={
					'dpe_tertiaire_api_result': openapi.Schema(type=openapi.TYPE_OBJECT)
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
def get_batiment_dpe_tertiaire_unit(request):
	column_name = request.GET.get('column_name')
	api_param = request.GET.get('api_param')
	mapping_str = request.GET.get('mapping')
	mapping = None
	invmapping = {}
	if mapping_str:
		try:
			mapping = json.loads(mapping_str)
			if isinstance(mapping, str):
				mapping = json.loads(mapping)
			for x in mapping:
				invmapping[simplify(mapping[x])] = x
		except Exception:
			mapping = None
	A = autorization(request.user.get("email"))
	group_id = request.GET.get('group_id')
	site_id = request.GET.get('site_id')
	record_id = request.GET.get('record_id')
	if not group_id or ((not site_id) and (not record_id)) :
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
		rows_site = DB_inputs.get_rows_from_attr('id', record_id)
	if not rows_site:
		return JsonResponse({'error': 'SITE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)
	row = rows_site[0]
	adresse = row.get(adresse_col)
	commune = row.get(commune_col)
	if not adresse or not commune:
		return JsonResponse({'error': 'ADRESSE_COMMUNE_MANQUANTE'}, status=status.HTTP_400_BAD_REQUEST)
	# ...existing code...
	dpe_json = None
	api_value = None
	best_dpe = None
	results = []
	lat = row.get(simplify('_latitude_'))
	lon = row.get(simplify('_longitude_'))
	try:
		if lat and lon:
			# On commence par une bbox de 100m
			for delta in range(100,1000,100):
				bbox = get_bbox(float(lat), float(lon), delta)
				bbox_str = ','.join([str(round(x, 8)) for x in bbox])
				dpe_url = f"https://data.ademe.fr/data-fair/api/v1/datasets/dpe-tertiaire/lines?page=1&after=1&size=100&bbox={bbox_str}"
				resp = requests.get(dpe_url)
				if resp.status_code == 200:
					dpe_json = resp.json()
					results = dpe_json.get('results', []) if 'results' in dpe_json else dpe_json.get('lines', [])
					# Si column_name ou api_param sont absents ou "undefined", renvoyer la première bbox avec résultat
					if not column_name or not api_param or column_name == "undefined" or api_param == "undefined":
						# Même correctif que ci-dessous : cette réponse ne porte pas
						# de champ `total`, on teste la liste elle-même.
						if results:
							best_dpe = find_best_dpe_by_address(results, adresse, commune, simplify)
							if best_dpe :
								return JsonResponse({
									"dpe_tertiaire_api_result": [best_dpe]+results,
									"updated_column": None,
									"new_value": None
								}, status=status.HTTP_200_OK)
							return JsonResponse({
								"dpe_tertiaire_api_result": results,
								"updated_column": None,
								"new_value": None
							}, status=status.HTTP_200_OK)
						# Sinon, continuer à agrandir la bbox
					else:
						# Cas normal : on ne s'intéresse qu'à la bbox 100m.
						#
						# CORRECTIF — la condition portait sur `total in [0, "0"]`,
						# c'est-à-dire sur l'ABSENCE de résultat, et elle ne pouvait
						# de toute façon jamais être vraie : pour cette forme d'URL
						# (mode curseur `after=1`), l'API ADEME ne renvoie pas de
						# champ `total` — la réponse porte `next` et `results`. Donc
						# `total` valait None, `None in [0, "0"]` était faux, aucune
						# valeur n'était jamais écrite, et la boucle enchaînait les
						# neuf bbox de 100 à 900 m pour rien. On teste désormais la
						# longueur de `results`, seule information fiable ici.
						if results:
							best_dpe = find_best_dpe_by_address(results, adresse, commune, simplify)
							if best_dpe:
								api_value = best_dpe.get(api_param)
								if invmapping and simplify(api_value) in invmapping:
									api_value = invmapping[simplify(api_value)]
								if api_value is not None:
									for r in rows_site:
										DB_inputs.update_row(r['id'], {simplify(column_name): api_value})
							break
			return JsonResponse({
					"dpe_tertiaire_api_result": {},
					"updated_column": None,
					"new_value": None
				}, status=status.HTTP_200_OK)
	except Exception:
		return JsonResponse({
			"dpe_tertiaire_api_result": results[0] if results and len(results) >= 1 else {},
			"updated_column": None,
			"new_value": api_value
		}, status=status.HTTP_200_OK)

	return JsonResponse({
		"dpe_tertiaire_api_result": results[0] if results and len(results) >= 1 else {},
		"updated_column": column_name,
		"new_value": api_value
	}, status=status.HTTP_200_OK)
