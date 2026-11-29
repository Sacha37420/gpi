from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
import datetime
from ...Database.BDD import database
# Une seule lecture de `is_exterior` pour l'endpoint et pour la projection
# transversale : les deux doivent s'accorder sur ce que « extérieure » veut
# dire, sans quoi le chiffre affiché et le chiffre projeté divergeraient.
from ...transversalite.sondes import est_exterieure
from ...transversalite.projection import projeter_sans_echec
from ...Utils.autorized import autorization
from ...Utils.references import get_table_name


_DH_RESULTS_COLS = {
    'meter_id': 0,
    'mode': '',
    't_ref': 0.0,
    'year_month': '',
    'dh': 0.0,
    'computed_at': '',
}

_QUALITY_CHECKS = {
    'heating': {'data_duration_days_cold', 'max_gap_hours_cold'},
    'cooling': {'data_duration_days_hot',  'max_gap_hours_hot'},
}

_MOTIF_EXTERIEURE = (
    "sonde extérieure : les degrés-heures réglementaires décrivent le confort "
    "INTÉRIEUR, et une sonde de façade en accumule plusieurs fois plus — elle "
    "écraserait toute lecture par maximum"
)


def _parse_dt(value):
    if isinstance(value, datetime.datetime):
        return value
    s = str(value)[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(s, fmt)
        except ValueError:
            pass
    raise ValueError(f"datetime non reconnu: {value!r}")


def _compute_degree_hours(readings, t_ref, mode):
    """
    Trapezoidal integration of max(0, T_ref - T) (heating) or max(0, T - T_ref) (cooling)
    over the time series.

    readings: list of (datetime, float) sorted by time.
    Returns: {total_dh, monthly: {(year, month): dh}}
    """
    if len(readings) < 2:
        return {'total_dh': 0.0, 'monthly': {}}

    total_dh = 0.0
    monthly = {}

    for i in range(len(readings) - 1):
        dt1, v1 = readings[i]
        dt2, v2 = readings[i + 1]
        duration_h = (dt2 - dt1).total_seconds() / 3600.0
        if duration_h <= 0:
            continue

        # Réordonner par température : low = min(T), high = max(T)
        # Convention : T(t1) <= T(t2) indépendamment de l'ordre chronologique
        low, high = (v1, v2) if v1 <= v2 else (v2, v1)

        if mode == 'heating':
            if high <= t_ref:
                # Intervalle entier sous le seuil → trapèze
                dh = (t_ref - (low + high) / 2.0) * duration_h
            elif low <= t_ref:
                # Franchissement : triangle sur la portion froide
                dh = (t_ref - low) ** 2 / (high - low) * duration_h / 2.0
            else:
                # Intervalle entier au-dessus du seuil → 0
                dh = 0.0
        else:  # cooling
            if low >= t_ref:
                # Intervalle entier au-dessus du seuil → trapèze
                dh = ((low + high) / 2.0 - t_ref) * duration_h
            elif high >= t_ref:
                # Franchissement : triangle sur la portion chaude
                dh = (high - t_ref) ** 2 / (high - low) * duration_h / 2.0
            else:
                # Intervalle entier sous le seuil → 0
                dh = 0.0

        total_dh += dh
        key = (dt1.year, dt1.month)
        monthly[key] = monthly.get(key, 0.0) + dh

    return {
        'total_dh': round(total_dh, 2),
        'monthly': {f"{y}-{m:02d}": round(v, 2) for (y, m), v in sorted(monthly.items())},
    }


def _ensure_table(bdd, cols):
    if not bdd.check().exist():
        bdd.create_table(cols)
    else:
        existing = set(bdd.get_columns())
        for col in cols:
            if col != 'id' and col not in existing:
                try:
                    bdd.add_column(col, cols[col])
                except Exception:
                    pass


def _filter_by_quality(group_id, meter_ids, years, mode):
    """
    Retourne (valid_ids, excluded) où excluded est une liste de dicts
    {meter_id, reasons:[str]}.

    Un compteur est exclu si au moins un test qualité pertinent pour le mode
    (froid pour heating, chaud pour cooling) est invalide sur l'une des années.
    Les compteurs sans données de qualité ne sont PAS exclus.
    """
    checks = _QUALITY_CHECKS.get(mode, set())
    if not checks:
        return meter_ids, []

    try:
        qt = get_table_name(group_id=group_id, table_type='quality_results')
        bdd_q = database(qt)
        if not bdd_q.check().exist():
            return meter_ids, []

        placeholders_m = ', '.join(['%s'] * len(meter_ids))
        placeholders_y = ', '.join(['%s'] * len(years))
        placeholders_c = ', '.join(['%s'] * len(checks))
        rows = bdd_q.executeall(
            f"SELECT meter_id, year, check_name, message"
            f" FROM {bdd_q.table_scheme}.{bdd_q.table_name}"
            f" WHERE meter_id IN ({placeholders_m})"
            f"   AND year IN ({placeholders_y})"
            f"   AND check_name IN ({placeholders_c})"
            f"   AND is_valid = false",
            meter_ids + years + list(checks),
        )
    except Exception:
        return meter_ids, []

    failing = {}
    for (mid, year, check_name, message) in rows:
        failing.setdefault(mid, []).append(f"{check_name} invalide ({year}) : {message}")

    valid_ids = [mid for mid in meter_ids if mid not in failing]
    excluded = [{'meter_id': mid, 'reasons': reasons} for mid, reasons in failing.items()]
    return valid_ids, excluded


def _save_dh_results(group_id, per_meter, mode, t_ref):
    """Upsert par (meter_id, mode, t_ref, year_month)."""
    try:
        dh_table = get_table_name(group_id=group_id, table_type='degree_hours_results')
        bdd_dh = database(dh_table)
        _ensure_table(bdd_dh, _DH_RESULTS_COLS)
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        t_ref_rounded = round(t_ref, 1)
        for mid, data in per_meter.items():
            for ym, dh_val in data['monthly'].items():
                row = {
                    'meter_id': mid,
                    'mode': mode,
                    't_ref': t_ref_rounded,
                    'year_month': ym,
                    'dh': dh_val,
                    'computed_at': now,
                }
                existing = bdd_dh.get_rows_where([
                    ['meter_id', '=', mid],
                    ['mode', '=', mode],
                    ['t_ref', '=', t_ref_rounded],
                    ['year_month', '=', ym],
                ])
                if existing:
                    bdd_dh.update_row(existing[0]['id'], row)
                else:
                    bdd_dh.add_row(row)
    except Exception:
        pass  # sauvegarde non bloquante


@swagger_auto_schema(
    method='post',
    operation_summary="Calculer les degrés heures réglementaires à partir de capteurs de température",
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'meter_ids', 'dt_from', 'dt_to'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'meter_ids': openapi.Schema(type=openapi.TYPE_ARRAY,
                                        items=openapi.Schema(type=openapi.TYPE_INTEGER)),
            'dt_from': openapi.Schema(type=openapi.TYPE_STRING, description='YYYY-MM-DD'),
            'dt_to': openapi.Schema(type=openapi.TYPE_STRING, description='YYYY-MM-DD'),
            't_ref': openapi.Schema(type=openapi.TYPE_NUMBER, description='Température de référence (défaut 19 °C)'),
            'mode': openapi.Schema(type=openapi.TYPE_STRING,
                                   description='"heating" (défaut) ou "cooling"'),
        },
    ),
    responses={200: openapi.Response('ok')},
)
@api_view(['POST'])
@parser_classes([JSONParser])
def rp_degree_hours(request):
    body = request.data
    group_id = body.get('group_id')
    meter_ids = body.get('meter_ids', [])
    dt_from_str = body.get('dt_from', '')
    dt_to_str = body.get('dt_to', '')
    t_ref = float(body.get('t_ref', 19.0))
    mode = body.get('mode', 'heating')

    if not group_id:
        return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    if not meter_ids:
        return JsonResponse({'error': 'MISSING_METER_IDS'}, status=status.HTTP_400_BAD_REQUEST)
    if not dt_from_str or not dt_to_str:
        return JsonResponse({'error': 'MISSING_DATES'}, status=status.HTTP_400_BAD_REQUEST)
    if mode not in ('heating', 'cooling'):
        return JsonResponse({'error': 'INVALID_MODE'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        group_id = int(group_id)
        meter_ids = [int(mid) for mid in meter_ids]
        dt_from = datetime.datetime.strptime(dt_from_str[:10], '%Y-%m-%d')
        dt_to = datetime.datetime.strptime(dt_to_str[:10], '%Y-%m-%d').replace(
            hour=23, minute=59, second=59)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'INVALID_PARAMS'}, status=status.HTTP_400_BAD_REQUEST)

    if not autorization(request.user.get("email")).group(group_id):
        return JsonResponse({'error': 'ACCESS_DENIED'}, status=status.HTTP_403_FORBIDDEN)

    ALLOWED_TYPES = {'temperature'}

    # -----------------------------------------------------------------------
    # Verify meters exist and are climate sensors; enrich with bat identifiers
    # -----------------------------------------------------------------------
    meters_table = get_table_name(group_id=group_id, table_type='meters')
    inputs_table = get_table_name(group_id=group_id, table_type='inputs')
    bdd_meters = database(meters_table)
    bdd_inputs = database(inputs_table)
    if not bdd_meters.check().exist():
        return JsonResponse({'error': 'NO_METERS_TABLE'}, status=status.HTTP_400_BAD_REQUEST)

    # meters table uses column 'id' for the meter primary key
    meters_info = {m['id']: m for m in bdd_meters.get_all_rows()}

    # Preload inputs for id_site / id_batiment lookup
    inputs_cache = {}
    if bdd_inputs.check().exist():
        for row in bdd_inputs.get_all_rows():
            inputs_cache[row['id']] = row

    for mid in meter_ids:
        m = meters_info.get(mid)
        if not m:
            return JsonResponse({'error': f'METER_NOT_FOUND:{mid}'}, status=status.HTTP_400_BAD_REQUEST)
        if m.get('meter_type') not in ALLOWED_TYPES:
            return JsonResponse({'error': f'INVALID_METER_TYPE:{mid}'}, status=status.HTTP_400_BAD_REQUEST)

    # -----------------------------------------------------------------------
    # Écarter les sondes extérieures (2026-10-24). Jusqu'ici seul `meter_type`
    # était contrôlé : une sonde de façade entrait donc dans des degrés-heures
    # censés décrire le confort intérieur. Le défaut se diluait dans la somme
    # rendue ici, mais il devient le résultat dès qu'on lit ces valeurs par
    # maximum, ce que fait la projection transversale. Écartées et NOMMÉES,
    # plutôt que refusées : c'est le mécanisme que l'endpoint emploie déjà pour
    # le contrôle qualité, et refuser casserait un appel qui passait.
    # -----------------------------------------------------------------------
    interieures, exclues_exterieures = [], []
    for mid in meter_ids:
        if est_exterieure(meters_info[mid].get('is_exterior')):
            exclues_exterieures.append({'meter_id': mid, 'reasons': [_MOTIF_EXTERIEURE]})
        else:
            interieures.append(mid)

    # -----------------------------------------------------------------------
    # Filter meters by quality checks (non-blocking: no quality data → included)
    # -----------------------------------------------------------------------
    years = list(range(dt_from.year, dt_to.year + 1))
    valid_meter_ids, excluded_meters = _filter_by_quality(group_id, interieures, years, mode)
    excluded_meters = exclues_exterieures + excluded_meters

    # -----------------------------------------------------------------------
    # Load readings filtered by meter_ids + date range in SQL (no full scan)
    # -----------------------------------------------------------------------
    if not valid_meter_ids:
        return JsonResponse({
            'ok': True,
            'mode': mode,
            't_ref': t_ref,
            'dt_from': dt_from_str,
            'dt_to': dt_to_str,
            'total_dh': 0.0,
            'monthly': {},
            'per_meter': [],
            'excluded_meters': excluded_meters,
        })

    readings_table = get_table_name(group_id=group_id, table_type='readings')
    bdd_readings = database(readings_table)
    if not bdd_readings.check().exist():
        return JsonResponse({'error': 'NO_READINGS_TABLE'}, status=status.HTTP_400_BAD_REQUEST)

    placeholders = ', '.join(['%s'] * len(valid_meter_ids))
    dt_from_sql = dt_from.strftime('%Y-%m-%d %H:%M:%S')
    dt_to_sql = dt_to.strftime('%Y-%m-%d %H:%M:%S')
    try:
        raw_rows = bdd_readings.executeall(
            f"SELECT meter_id, dt, value"
            f" FROM {bdd_readings.table_scheme}.{bdd_readings.table_name}"
            f" WHERE meter_id IN ({placeholders})"
            f"   AND dt >= %s AND dt <= %s"
            f" ORDER BY meter_id, dt",
            valid_meter_ids + [dt_from_sql, dt_to_sql],
        )
    except Exception as e:
        return JsonResponse({'error': f'DB_ERROR:{e}'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    readings_by_meter = {}
    for (mid, dt_raw, value) in raw_rows:
        try:
            readings_by_meter.setdefault(mid, []).append((_parse_dt(dt_raw), float(value)))
        except Exception:
            pass

    # -----------------------------------------------------------------------
    # Compute degree-hours per meter, then aggregate
    # -----------------------------------------------------------------------
    per_meter = {}
    total_dh = 0.0
    global_monthly = {}

    for mid in valid_meter_ids:
        m_info = meters_info[mid]
        inp = inputs_cache.get(m_info.get('bat_id'), {})
        readings = readings_by_meter.get(mid, [])
        result = _compute_degree_hours(readings, t_ref, mode)
        per_meter[mid] = {
            'meter_id': mid,
            'id_site':     inp.get('id_site', ''),
            'id_batiment': inp.get('id_batiment', ''),
            'id_section':  inp.get('id_section', ''),
            'reading_count': len(readings),
            'total_dh': result['total_dh'],
            'monthly': result['monthly'],
        }
        total_dh += result['total_dh']
        for ym, dh in result['monthly'].items():
            global_monthly[ym] = global_monthly.get(ym, 0.0) + dh

    # -----------------------------------------------------------------------
    # Save results
    # -----------------------------------------------------------------------
    _save_dh_results(group_id, per_meter, mode, t_ref)

    # Transversalité : les DH projetés dans le parc suivent ce calcul. Chaque
    # sonde y garde sa dernière exécution, donc un calcul partiel ne retire rien
    # aux autres ; une projection en échec ne fait pas échouer celui-ci.
    _rapport, avertissement = projeter_sans_echec(group_id, contexte="degrés-heures")

    return JsonResponse({
        'warnings': [avertissement] if avertissement else [],
        'ok': True,
        'mode': mode,
        't_ref': t_ref,
        'dt_from': dt_from_str,
        'dt_to': dt_to_str,
        'total_dh': round(total_dh, 2),
        'monthly': {k: round(v, 2) for k, v in sorted(global_monthly.items())},
        'per_meter': list(per_meter.values()),
        'excluded_meters': excluded_meters,
    })
