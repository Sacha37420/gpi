from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.http import JsonResponse
import json
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.references import get_table_name
from .rp_analysis_run import _enrich_meters, _inputs_by_id, _monthly_totals, _somme_mensuelle
from .rp_meteo import compteurs_climat


def _series_complementaires(group_id, models_out, results_out):
    """Ce que le tableau et le graphique montrent en plus des gains :

    - `reference` : la consommation mensuelle mesurée de chaque compteur sur
      les années de référence de son modèle — la période « avant » du
      graphique, que la table des résultats ne porte pas ;
    - `climate` : les DJU et DJF mensuels de chaque bâtiment sur toutes les
      années concernées (référence et travail), lus sur les relevés tels
      qu'ils sont MAINTENANT — après une modification dans le tableau, c'est
      la nouvelle valeur qui s'affiche, et la bannière rappelle que le
      théorique, lui, date du dernier calcul ;
    - `climate_meters` : les compteurs DJU/DJF retenus par bâtiment, même
      règle que l'analyse (`rp_meteo.compteurs_climat`).

    Tout vide si la table des relevés manque : le reste de la réponse n'en
    dépend pas.
    """
    vide = {'reference': [], 'climate': [], 'climate_meters': {}}
    bdd_readings = database(get_table_name(group_id=group_id, table_type='readings'))
    bdd_meters = database(get_table_name(group_id=group_id, table_type='meters'))
    if not bdd_readings.check().exist() or not bdd_meters.check().exist():
        return vide

    inputs = _inputs_by_id(database(get_table_name(group_id=group_id, table_type='inputs')))
    meters = _enrich_meters(bdd_meters.get_all_rows(), inputs)
    dju_meters = [m for m in meters if m['meter_type'] == 'dju']
    djf_meters = [m for m in meters if m['meter_type'] == 'djf']

    years = set(r['work_year'] for r in results_out)
    ref_years_by_model = {}
    ref_months_by_model = {}
    for m in models_out:
        ref = [int(y) for y in (m.get('ref_years') or []) if str(y).isdigit()]
        ref_years_by_model[m['id']] = ref
        # Même convention qu'au calcul : une année absente de ce dictionnaire
        # a été prise en entier. La série de référence ne montre donc que les
        # mois sur lesquels le modèle a été ajusté.
        mois = {}
        for cle, valeurs in (m.get('ref_months') or {}).items():
            if str(cle).isdigit() and isinstance(valeurs, list):
                mois[int(cle)] = {int(v) for v in valeurs if str(v).isdigit()}
        ref_months_by_model[m['id']] = mois
        years.update(ref)
    if not years:
        return vide
    dt_from = f"{min(years)}-01-01 00:00:00"
    dt_to = f"{max(years)}-12-31 23:59:59"
    cache: dict = {}

    reference = []
    for m in models_out:
        if m.get('is_manual') or m.get('is_global') or not ref_years_by_model[m['id']]:
            continue  # une consigne manuelle n'a ni compteur ni années : rien à montrer
        # Toujours chargé sur TOUTES les années : le cache de _monthly_totals
        # est par compteur, et un même compteur peut porter deux modèles aux
        # années de référence différentes.
        mensuel = _monthly_totals(bdd_readings, m['meter_id'], years, dt_from, dt_to, cache)
        ref = set(ref_years_by_model[m['id']])
        mois_ref = ref_months_by_model[m['id']]
        for (y, mo), kwh in sorted(mensuel.items()):
            if y not in ref:
                continue
            if y in mois_ref and mo not in mois_ref[y]:
                continue  # mois écarté de la période de référence
            reference.append({'model_id': m['id'], 'meter_id': m['meter_id'], 'bat_id': m['bat_id'],
                              'fluid_type': m['fluid_type'], 'year': y, 'month': mo, 'actual_kwh': kwh})

    climate = []
    climate_meters = {}
    for bat_id in sorted({m['bat_id'] for m in models_out if not m.get('is_global')}):
        site = (inputs.get(bat_id) or {}).get('id_site', '') or ''
        dju_ids = compteurs_climat(bat_id, site, dju_meters)
        djf_ids = compteurs_climat(bat_id, site, djf_meters)
        climate_meters[str(bat_id)] = {'dju': dju_ids, 'djf': djf_ids}
        dju = _somme_mensuelle(bdd_readings, dju_ids, years, dt_from, dt_to, cache)
        djf = _somme_mensuelle(bdd_readings, djf_ids, years, dt_from, dt_to, cache)
        for (y, mo) in sorted(set(dju) | set(djf)):
            climate.append({'bat_id': bat_id, 'year': y, 'month': mo,
                            'dju': dju.get((y, mo)), 'djf': djf.get((y, mo))})
    return {'reference': reference, 'climate': climate, 'climate_meters': climate_meters}


@swagger_auto_schema(
    method='get',
    operation_summary="Résultats d'analyse performance (modèles + gains mensuels + référence et DJU/DJF)",
    manual_parameters=[
        openapi.Parameter('group_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
        openapi.Parameter('work_year', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=False),
        openapi.Parameter('bat_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=False),
    ],
    responses={200: openapi.Response('ok')},
)
@api_view(['GET'])
def rp_analysis_results_get(request):
    group_id = request.GET.get('group_id')
    work_year = request.GET.get('work_year')
    bat_id_filter = request.GET.get('bat_id')

    if not group_id:
        return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        group_id = int(group_id)
    except ValueError:
        return JsonResponse({'error': 'INVALID_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)

    if not autorization(request.user.get("email")).group(group_id):
        return JsonResponse({'error': 'ACCESS_DENIED'}, status=status.HTTP_403_FORBIDDEN)

    models_table = get_table_name(group_id=group_id, table_type='analysis_models')
    results_table = get_table_name(group_id=group_id, table_type='analysis_results')
    bdd_models = database(models_table)
    bdd_results = database(results_table)

    if not bdd_models.check().exist():
        return JsonResponse({'ok': True, 'models': [], 'results': [],
                            'reference': [], 'climate': [], 'climate_meters': {}})

    # Load models (optionally filtered by bat_id)
    if bat_id_filter:
        try:
            bat_id_filter = int(bat_id_filter)
            models_rows = bdd_models.get_rows_where([['bat_id', '=', bat_id_filter]])
        except ValueError:
            models_rows = []
    else:
        models_rows = bdd_models.get_all_rows()

    # Enrich models: parse JSON fields
    models_out = []
    model_ids = set()
    for m in models_rows:
        mid = m['id']
        model_ids.add(mid)
        models_out.append({
            'id': mid,
            'meter_id': m.get('meter_id', 0),
            'meter_ref': m.get('meter_ref', '') or '',
            'fluid_type': m['fluid_type'],
            'bat_id': m['bat_id'],
            'climate_type': m['climate_type'],
            'climate_meter_ids': _safe_json(m.get('climate_meter_ids'), []),
            'ref_years': _safe_json(m.get('ref_years'), []),
            # {"2022": [1,2,3]} pour les seules années de référence prises en
            # partie ; {} veut dire « années entières ».
            'ref_months': _safe_json(m.get('ref_months'), {}) or {},
            'heating_months': _safe_json(m.get('heating_months'), []) or [],
            'slope': m.get('slope'),
            'slope_djf': m.get('slope_djf'),
            'intercept': m.get('intercept'),
            'r2': m.get('r2'),
            # En pourcentage. None quand ils n'ont pas de sens (moins de points
            # que de paramètres ajustés) ou que le modèle est antérieur à leur
            # introduction : la vue l'écrit « non calculé », pas « 0 ».
            'cv_rmse': m.get('cv_rmse'),
            'nmbe': m.get('nmbe'),
            'monthly_baseline': _safe_json(m.get('monthly_baseline'), None),
            'is_manual': bool(m.get('is_manual', False)),
            'is_global': bool(m.get('is_global', False)),
            'created_at': str(m.get('created_at', '')),
        })

    # Load results
    results_out = []
    if bdd_results.check().exist() and model_ids:
        all_results = bdd_results.get_all_rows()
        for r in all_results:
            if r['model_id'] not in model_ids:
                continue
            if work_year and r['work_year'] != int(work_year):
                continue
            results_out.append({
                'id': r['id'],
                'model_id': r['model_id'],
                'meter_id': r.get('meter_id', 0),
                'work_year': r['work_year'],
                'work_month': r['work_month'],
                'bat_id': r['bat_id'],
                'actual_kwh': r.get('actual_kwh'),
                'theoretical_kwh': r.get('theoretical_kwh'),
                'gain_kwh': r.get('gain_kwh'),
                # Le calcul qui a écrit cette ligne. Sans lui, la vue ne peut
                # pas distinguer les lignes du dernier passage de celles qu'un
                # essai précédent a laissées sous le même modèle : c'est la règle
                # que `transversalite/consommations.dernieres_applications`
                # applique déjà côté parc, et le champ manquait ici. Rendu en
                # texte, et comparable : toutes les lignes passent par le même
                # `str(datetime)`, donc l'ordre lexicographique est l'ordre
                # chronologique. Vide pour une ligne antérieure, ce que la vue
                # traite comme « indatable », sans écarter personne.
                'computed_at': str(r.get('computed_at', '') or ''),
            })

    try:
        complementaires = _series_complementaires(group_id, models_out, results_out)
    except Exception:
        # Les gains restent lisibles sans les séries d'appoint ; l'erreur est
        # dite plutôt que de faire tomber toute la page.
        complementaires = {'reference': [], 'climate': [], 'climate_meters': {},
                           'series_error': 'Séries de référence et DJU/DJF illisibles'}

    return JsonResponse({
        'ok': True,
        'models': models_out,
        'results': results_out,
        **complementaires,
    })


def _safe_json(val, default):
    if val is None:
        return default
    try:
        return json.loads(val)
    except Exception:
        return default
