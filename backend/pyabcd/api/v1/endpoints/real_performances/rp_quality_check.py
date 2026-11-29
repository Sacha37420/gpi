from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
import calendar
import datetime
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ...Utils.references import get_table_name

HEATING_TYPES = {'gaz', 'fioul', 'bois', 'granules', 'reseau_chaleur', 'propane', 'charbon', 'autre'}
COOLING_TYPES = {'reseau_froid'}
ENERGY_TYPES = HEATING_TYPES | COOLING_TYPES | {'electricite'}
CLIMATE_TYPES = {'dju', 'djf'}
ENV_TYPES = {'temperature', 'luminosite', 'humidite', 'co2'} | CLIMATE_TYPES

PEARSON_THRESHOLD = 0.3
MIN_KWH_M2 = 5.0
MAX_KWH_M2 = 500.0
MAX_GAP_HOURS = 5
MIN_YEAR_COVERAGE = 0.95

# Mois saisonniers pour les compteurs température
# Froid : jan–mar + nov–déc de la même année (non contiguë — coupure avr–oct ignorée dans les calculs)
HOT_MONTHS = frozenset({5, 6, 7, 8, 9})      # mai–septembre (contiguë)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_dt(value):
    if isinstance(value, datetime.datetime):
        return value
    s = str(value)[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise ValueError(f"datetime non reconnu: {value!r}")


def _pearson(x, y):
    n = len(x)
    if n < 3:
        return None
    mx, my = sum(x) / n, sum(y) / n
    num = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y))
    den = ((sum((xi - mx) ** 2 for xi in x) * sum((yi - my) ** 2 for yi in y)) ** 0.5)
    return num / den if den else None


def _get_cached_readings(bdd_readings, meter_id, dt_from, dt_to, cache):
    """Charge les relevés d'un compteur dans la période, avec mise en cache."""
    if meter_id not in cache:
        try:
            cache[meter_id] = bdd_readings.get_rows_where([
                ['meter_id', '=', meter_id],
                ['dt', '>=', dt_from],
                ['dt', '<=', dt_to],
            ])
        except Exception:
            cache[meter_id] = []
    return cache[meter_id]


def _readings_for_year(readings, year):
    result = []
    for r in readings:
        try:
            dt = _parse_dt(r['dt'])
            if dt.year == year:
                result.append((dt, float(r['value'])))
        except Exception:
            pass
    return result


def _monthly_groups(year_readings):
    """Returns dict month→list[value]."""
    groups = {m: [] for m in range(1, 13)}
    for dt, val in year_readings:
        groups[dt.month].append(val)
    return groups


def _get_surface(bdd_inputs, meter):
    conditions = [[simplify('id_site'), '=', meter['id_site']]]
    if meter['level'] in ('batiment', 'section') and meter.get('id_batiment'):
        conditions.append([simplify('id_batiment'), '=', meter['id_batiment']])
    if meter['level'] == 'section' and meter.get('id_section'):
        conditions.append([simplify('id_section'), '=', meter['id_section']])
    rows = bdd_inputs.get_rows_where(conditions)
    return sum(float(r.get('surface') or 0) for r in rows)


def _upsert_result(bdd_results, meter_id, year, check_name, is_valid, value, message):
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    data = {
        'meter_id': meter_id,
        'year': year,
        'check_name': check_name,
        'is_valid': is_valid,
        'value': value,
        'message': message,
        'computed_at': now,
    }
    try:
        existing = bdd_results.get_rows_where([
            ['meter_id', '=', meter_id],
            ['year', '=', year],
            ['check_name', '=', check_name],
        ])
        if existing:
            bdd_results.update_row(existing[0]['id'], data)
        else:
            bdd_results.add_row(data)
    except Exception:
        bdd_results.add_row(data)


def _entity_key(meter):
    return f"{meter.get('id_site', '')}|{meter.get('id_batiment', '')}|{meter.get('id_section', '')}"


def _season_days(year, months):
    return sum(calendar.monthrange(year, m)[1] for m in months)


# ---------------------------------------------------------------------------
# Check functions
# ---------------------------------------------------------------------------

def _check_electricity(bdd_results, meter, year, year_readings,
                       all_meters_by_entity, bdd_readings, bdd_inputs,
                       readings_cache, dt_from, dt_to):
    mid = meter['meter_id']
    entity_key = _entity_key(meter)
    monthly = _monthly_groups(year_readings)

    # 1. Couverture mensuelle électricité
    months_with_positive = [m for m, vals in monthly.items() if any(v > 0 for v in vals)]
    all_covered = len(months_with_positive) == 12
    _upsert_result(bdd_results, mid, year, 'electricity_monthly_coverage',
                   all_covered, len(months_with_positive),
                   f"{len(months_with_positive)}/12 mois avec consommation électrique strictement positive")

    # 2. Chauffage présent ou corrélation DJU/électricité
    entity_meters = all_meters_by_entity.get(entity_key, [])
    heating_meters = [m for m in entity_meters if m['meter_type'] in HEATING_TYPES]
    dju_meters = [m for m in entity_meters if m['meter_type'] == 'dju']

    heating_positive = False
    for hm in heating_meters:
        h_readings = _readings_for_year(
            _get_cached_readings(bdd_readings, hm['meter_id'], dt_from, dt_to, readings_cache),
            year,
        )
        if any(v > 0 for _, v in h_readings):
            heating_positive = True
            break

    correlation = None
    if not heating_positive and dju_meters:
        dju_readings = _readings_for_year(
            _get_cached_readings(bdd_readings, dju_meters[0]['meter_id'], dt_from, dt_to, readings_cache),
            year,
        )
        dju_monthly = _monthly_groups(dju_readings)
        paired = [
            (sum(dju_monthly[m]), sum(monthly[m]))
            for m in range(1, 13)
            if dju_monthly[m] and monthly[m]
        ]
        if len(paired) >= 3:
            xs, ys = zip(*paired)
            correlation = _pearson(list(xs), list(ys))

    if heating_positive:
        valid_heat = True
        msg_heat = "Chauffage strictement positif détecté"
    elif correlation is not None:
        valid_heat = abs(correlation) >= PEARSON_THRESHOLD
        msg_heat = f"Corrélation DJU/électricité = {correlation:.3f} (seuil {PEARSON_THRESHOLD})"
    else:
        valid_heat = False
        msg_heat = "Aucun compteur de chauffage positif et pas de compteur DJU disponible"

    _upsert_result(bdd_results, mid, year, 'heating_or_dju_check',
                   valid_heat, correlation, msg_heat)

    # 3. Consommation par m²
    surface = _get_surface(bdd_inputs, meter)
    annual_sum = sum(v for _, v in year_readings)
    if surface > 0:
        kwh_m2 = annual_sum / surface
        valid_m2 = MIN_KWH_M2 <= kwh_m2 <= MAX_KWH_M2
        msg_m2 = f"{kwh_m2:.1f} kWh/m² (seuils {MIN_KWH_M2}–{MAX_KWH_M2})"
    else:
        kwh_m2 = None
        valid_m2 = False
        msg_m2 = "Surface nulle ou absente dans les données bâtiment"

    _upsert_result(bdd_results, mid, year, 'consumption_per_m2',
                   valid_m2, kwh_m2, msg_m2)


def _check_heating_or_cooling(bdd_results, meter, year, year_readings):
    mid = meter['meter_id']
    monthly = _monthly_groups(year_readings)
    months_negative = [m for m, vals in monthly.items() if vals and sum(vals) < 0]
    valid = len(months_negative) == 0
    _upsert_result(bdd_results, mid, year, 'monthly_nonneg',
                   valid, len(months_negative),
                   f"{len(months_negative)} mois avec somme négative")


def _check_env(bdd_results, meter, year, year_readings, months=None, check_suffix=''):
    """Test durée et trou max pour une période contiguë (chaude ou annuelle)."""
    mid = meter['meter_id']

    if months is not None:
        season_readings = [(dt, v) for dt, v in year_readings if dt.month in months]
        season_total_days = _season_days(year, months)
        period_desc = f"période chaude ({len(months)} mois)"
    else:
        season_readings = year_readings
        season_total_days = 366 if (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)) else 365
        period_desc = "année"

    name_duration = f'data_duration_days{check_suffix}'
    name_gap = f'max_gap_hours{check_suffix}'

    if not season_readings:
        _upsert_result(bdd_results, mid, year, name_duration, False, 0, "Aucune donnée")
        _upsert_result(bdd_results, mid, year, name_gap, False, None, "Aucune donnée")
        return

    sorted_readings = sorted(season_readings, key=lambda x: x[0])
    first_dt, last_dt = sorted_readings[0][0], sorted_readings[-1][0]
    duration_days = (last_dt - first_dt).days
    min_days = int(season_total_days * MIN_YEAR_COVERAGE)
    valid_duration = duration_days >= min_days
    _upsert_result(bdd_results, mid, year, name_duration, valid_duration, duration_days,
                   f"Données sur {duration_days} jour(s) sur la {period_desc} (minimum {min_days}j pour {int(MIN_YEAR_COVERAGE*100)}%)")

    if len(sorted_readings) >= 2:
        max_gap = max(
            (sorted_readings[i + 1][0] - sorted_readings[i][0]).total_seconds() / 3600
            for i in range(len(sorted_readings) - 1)
        )
    else:
        max_gap = None

    valid_gap = max_gap is not None and max_gap <= MAX_GAP_HOURS
    _upsert_result(bdd_results, mid, year, name_gap, valid_gap, max_gap,
                   f"Trou max = {max_gap:.1f}h (max autorisé {MAX_GAP_HOURS}h)" if max_gap is not None else "1 seul relevé")


def _check_env_cold(bdd_results, meter, year, year_readings):
    """Période froide jan–mar + nov–déc : non contiguë dans l'année.
    Durée = somme des étendues JFM + ND. Trou max calculé par sous-période
    (la coupure avr–oct n'est jamais comptée comme un trou)."""
    mid = meter['meter_id']

    jfm = sorted([(dt, v) for dt, v in year_readings if dt.month in {1, 2, 3}], key=lambda x: x[0])
    nd  = sorted([(dt, v) for dt, v in year_readings if dt.month in {11, 12}], key=lambda x: x[0])

    if not jfm and not nd:
        _upsert_result(bdd_results, mid, year, 'data_duration_days_cold', False, 0, "Aucune donnée")
        _upsert_result(bdd_results, mid, year, 'max_gap_hours_cold', False, None, "Aucune donnée")
        return

    duration_days = 0
    if jfm:
        duration_days += (jfm[-1][0] - jfm[0][0]).days
    if nd:
        duration_days += (nd[-1][0] - nd[0][0]).days

    cold_total_days = sum(calendar.monthrange(year, m)[1] for m in (1, 2, 3, 11, 12))
    min_days = int(cold_total_days * MIN_YEAR_COVERAGE)
    valid_duration = duration_days >= min_days
    _upsert_result(bdd_results, mid, year, 'data_duration_days_cold', valid_duration, duration_days,
                   f"Données sur {duration_days} jour(s) sur la période froide "
                   f"(jan–mar + nov–déc, minimum {min_days}j pour {int(MIN_YEAR_COVERAGE * 100)}%)")

    max_gap = None
    for sub in [jfm, nd]:
        if len(sub) >= 2:
            g = max((sub[i + 1][0] - sub[i][0]).total_seconds() / 3600 for i in range(len(sub) - 1))
            if max_gap is None or g > max_gap:
                max_gap = g

    valid_gap = max_gap is not None and max_gap <= MAX_GAP_HOURS
    _upsert_result(bdd_results, mid, year, 'max_gap_hours_cold', valid_gap, max_gap,
                   f"Trou max = {max_gap:.1f}h (max autorisé {MAX_GAP_HOURS}h)"
                   if max_gap is not None else "1 seul relevé")


# ---------------------------------------------------------------------------
# Main endpoint
# ---------------------------------------------------------------------------

@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'dt_from', 'dt_to'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'dt_from': openapi.Schema(type=openapi.TYPE_STRING, description='YYYY-MM-DD'),
            'dt_to': openapi.Schema(type=openapi.TYPE_STRING, description='YYYY-MM-DD'),
        }
    ),
    responses={200: openapi.Response('Analyse terminée'), 400: openapi.Response('Erreur')},
    tags=['Performances Réelles'],
)
@api_view(["POST"])
@parser_classes([JSONParser])
def rp_quality_check(request):
    group_id = request.data.get("group_id")
    dt_from = request.data.get("dt_from")
    dt_to = request.data.get("dt_to")

    if not group_id or not dt_from or not dt_to:
        return JsonResponse({"error": "Paramètres requis (group_id, dt_from, dt_to)"}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    if not A.group(int(group_id)):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)
    # Le contrôle qualité écrit ses résultats en base : rôle CONTRIBUTEUR.
    # La consultation de ces résultats (rp_quality_results_get) reste ouverte.
    if not A.contributeur():
        return JsonResponse({"error": "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)

    try:
        year_from = datetime.datetime.strptime(dt_from[:10], "%Y-%m-%d").year
        year_to = datetime.datetime.strptime(dt_to[:10], "%Y-%m-%d").year
        years = list(range(year_from, year_to + 1))
    except ValueError as e:
        return JsonResponse({"error": f"Format de date invalide: {e}"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        meters_table = get_table_name(group_id=int(group_id), table_type="meters")
        readings_table = get_table_name(group_id=int(group_id), table_type="readings")
        inputs_table = get_table_name(group_id=int(group_id), table_type="inputs")
        quality_table = get_table_name(group_id=int(group_id), table_type="quality_results")
        bdd_meters = database(meters_table)
        bdd_readings = database(readings_table)
        bdd_inputs = database(inputs_table)
        bdd_results = database(quality_table)
    except Exception as e:
        return JsonResponse({"error": f"Erreur database: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    # Load meters with their location info
    try:
        raw_meters = bdd_meters.get_all_rows()
    except Exception:
        raw_meters = []

    inputs_cache = {}
    meters = []
    for m in raw_meters:
        bid = m.get("bat_id")
        if bid not in inputs_cache:
            rows = bdd_inputs.get_rows_where([["id", "=", bid]])
            inputs_cache[bid] = rows[0] if rows else {}
        bat = inputs_cache[bid]
        meters.append({
            "meter_id": m.get("id"),
            "bat_id": bid,
            "level": m.get("level"),
            "meter_type": m.get("meter_type"),
            "id_site": bat.get("id_site", ""),
            "id_batiment": bat.get("id_batiment", ""),
            "id_section": bat.get("id_section", ""),
        })

    # Group meters by entity for cross-meter checks (electricity ↔ heating/DJU)
    all_meters_by_entity = {}
    for m in meters:
        key = _entity_key(m)
        all_meters_by_entity.setdefault(key, []).append(m)

    # Lazy reading cache: meter_id → list[raw row], loaded on first access only.
    # Avoids loading the entire readings table into memory; each meter is fetched
    # once and reused (DJU/heating meters shared across multiple electricity checks).
    dt_from_full = f"{year_from}-01-01 00:00:00"
    dt_to_full = f"{year_to}-12-31 23:59:59"
    readings_cache = {}

    checks_count = 0
    for meter in meters:
        mid = meter["meter_id"]
        meter_readings = _get_cached_readings(bdd_readings, mid, dt_from_full, dt_to_full, readings_cache)
        mtype = meter["meter_type"]

        for year in years:
            year_readings = _readings_for_year(meter_readings, year)

            if mtype == 'electricite':
                _check_electricity(bdd_results, meter, year, year_readings,
                                   all_meters_by_entity, bdd_readings, bdd_inputs,
                                   readings_cache, dt_from_full, dt_to_full)
                checks_count += 3

            elif mtype in HEATING_TYPES | COOLING_TYPES:
                _check_heating_or_cooling(bdd_results, meter, year, year_readings)
                checks_count += 1

            elif mtype == 'temperature':
                _check_env_cold(bdd_results, meter, year, year_readings)
                _check_env(bdd_results, meter, year, year_readings, months=HOT_MONTHS, check_suffix='_hot')
                checks_count += 4

            elif mtype in {'luminosite', 'humidite', 'co2'}:
                _check_env(bdd_results, meter, year, year_readings)
                checks_count += 2

            # dju, djf : pas de test qualité

    return JsonResponse({
        "ok": True,
        "years_analyzed": years,
        "meters_analyzed": len(meters),
        "checks_stored": checks_count,
    }, status=status.HTTP_200_OK)
