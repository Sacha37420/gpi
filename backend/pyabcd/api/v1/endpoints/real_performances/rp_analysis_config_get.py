from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.references import get_table_name

ENERGY_TYPES = {'gaz', 'electricite', 'fioul', 'bois', 'granules', 'reseau_chaleur',
                'reseau_froid', 'propane', 'charbon', 'autre'}
CLIMATE_TYPES = {'dju', 'djf'}

ENERGY_CHECKS = {
    'electricite': {'electricity_monthly_coverage', 'heating_or_dju_check', 'consumption_per_m2'},
    'default':     {'monthly_nonneg'},
}


@swagger_auto_schema(
    method='get',
    operation_summary="Configuration analyse — années disponibles et fluides détectés",
    manual_parameters=[
        openapi.Parameter('group_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
    ],
    responses={200: openapi.Response('ok')},
)
@api_view(['GET'])
def rp_analysis_config_get(request):
    group_id = request.GET.get('group_id')
    if not group_id:
        return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        group_id = int(group_id)
    except ValueError:
        return JsonResponse({'error': 'INVALID_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)

    if not autorization(request.user.get("email")).group(group_id):
        return JsonResponse({'error': 'ACCESS_DENIED'}, status=status.HTTP_403_FORBIDDEN)

    # -----------------------------------------------------------------------
    # Quality data — which years have results
    # -----------------------------------------------------------------------
    qr_table = get_table_name(group_id=group_id, table_type='quality_results')
    bdd_qr = database(qr_table)
    year_quality = {}  # year → {meters_ok, meters_total}
    if bdd_qr.check().exist():
        qr_rows = bdd_qr.get_all_rows()
        for row in qr_rows:
            try:
                year = int(row['year'])
                mt = row.get('meter_type', '')
                checks_expected = (ENERGY_CHECKS['electricite'] if mt == 'electricite'
                                   else ENERGY_CHECKS['default'] if mt in ENERGY_TYPES
                                   else set())
                if not checks_expected or row.get('check_name') not in checks_expected:
                    continue
                if year not in year_quality:
                    year_quality[year] = {'meters_ok': 0, 'meters_total': 0, 'issues': []}
                year_quality[year]['meters_total'] += 1
                if row.get('is_valid'):
                    year_quality[year]['meters_ok'] += 1
                else:
                    year_quality[year]['issues'].append({
                        'meter_id': row.get('meter_id'),
                        'check_name': row.get('check_name'),
                        'message': row.get('message', ''),
                    })
            except Exception:
                pass

    for y, d in year_quality.items():
        d['all_valid'] = d['meters_ok'] == d['meters_total'] and d['meters_total'] > 0

    # -----------------------------------------------------------------------
    # Meters — fluids and climate availability
    # -----------------------------------------------------------------------
    meters_table   = get_table_name(group_id=group_id, table_type='meters')
    inputs_table   = get_table_name(group_id=group_id, table_type='inputs')
    readings_table = get_table_name(group_id=group_id, table_type='readings')
    bdd_meters   = database(meters_table)
    bdd_inputs   = database(inputs_table)
    bdd_readings = database(readings_table)
    fluids_present = set()
    has_dju = False
    has_djf = False
    buildings = {}  # bat_id → {id_site, id_batiment, id_section, fluids}
    meter_id_to_type = {}

    # Précharger les identifiants bâtiments depuis inputs
    inputs_cache = {}
    if bdd_inputs.check().exist():
        for row in bdd_inputs.get_all_rows():
            inputs_cache[row['id']] = row

    if bdd_meters.check().exist():
        meters = bdd_meters.get_all_rows()
        for m in meters:
            mt = m.get('meter_type', '')
            meter_id_to_type[m.get('id')] = mt
            if mt in ENERGY_TYPES:
                fluids_present.add(mt)
                bat_id = m.get('bat_id')
                if bat_id not in buildings:
                    inp = inputs_cache.get(bat_id, {})
                    buildings[bat_id] = {
                        'bat_id': bat_id,
                        'id_site':     inp.get('id_site', ''),
                        'id_batiment': inp.get('id_batiment', ''),
                        'id_section':  inp.get('id_section', ''),
                        'fluids': [],
                    }
                if mt not in buildings[bat_id]['fluids']:
                    buildings[bat_id]['fluids'].append(mt)
            elif mt == 'dju':
                has_dju = True
            elif mt == 'djf':
                has_djf = True

    # -----------------------------------------------------------------------
    # Available years — from actual readings on energy meters (not just QC)
    # -----------------------------------------------------------------------
    available_years = set()
    if bdd_readings.check().exist() and meter_id_to_type:
        energy_meter_ids = [mid for mid, mt in meter_id_to_type.items() if mt in ENERGY_TYPES]
        if energy_meter_ids:
            try:
                placeholders = ', '.join(['%s'] * len(energy_meter_ids))
                rows = bdd_readings.executeall(
                    f"SELECT DISTINCT EXTRACT(YEAR FROM dt::timestamp)::int"
                    f" FROM {bdd_readings.table_scheme}.{bdd_readings.table_name}"
                    f" WHERE meter_id IN ({placeholders})",
                    energy_meter_ids,
                )
                available_years = {row[0] for row in rows}
            except Exception:
                pass

    return JsonResponse({
        'ok': True,
        'year_quality': {str(y): v for y, v in sorted(year_quality.items())},
        'available_years': sorted(available_years),
        'fluids_present': sorted(fluids_present),
        'has_dju': has_dju,
        'has_djf': has_djf,
        'buildings': list(buildings.values()),
        'building_count': len(buildings),
    })
