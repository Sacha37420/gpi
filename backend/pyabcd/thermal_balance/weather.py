"""Météo d'une étude : récupération de la série, consignes (lot 4).

La couche entre les endpoints et `weather_source` (logique pure, réseau).
Trois responsabilités :

- **récupération** (`run_fetch`, tâche lancée par `jobs.launch`, type
  `weather`) : année type PVGIS (par défaut) ou année réelle Open-Meteo
  Archive entre deux dates, au **centre du repère** de l'étude
  (`georef_lat/lon`) et avec son cap (`georef_north_offset_deg`) — pas au
  point moyen courant, sans quoi météo et maillage divergeraient. La série
  est enregistrée dans l'étude (`tb_weather`) et ne passe plus par le
  navigateur ; la page n'en reçoit qu'un résumé ;
- **consignes** (`set_setpoints`) : chaud et froid, chaud < froid, saisissables
  avant la série comme après ;
- **lecture** (`describe_weather`) : ce que la page affiche, sans la série.

Toute nouvelle série et toute modification des consignes périme les
résultats ; l'ombrage, qui ne dépend pas de la météo, n'est pas touché.

Rien ici n'importe `pyabcd.api` : voir `cleanup._schema`.
"""
import math
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone

from django.db import transaction
from django.utils import timezone

from ..models import ThermalResult, ThermalStudy, ThermalWeather
from . import weather_source as ws
from .cleanup import distance_m
from .jobs import StudyGone
from .services import ServiceError

JOB_KIND_WEATHER = 'weather'

SOURCE_TMY = 'pvgis-tmy'
SOURCE_ARCHIVE = 'open-meteo-archive'
SOURCE_LABELS = {
    SOURCE_TMY: "Année type PVGIS (TMY)",
    SOURCE_ARCHIVE: "Année réelle Open-Meteo Archive",
}

# Open-Meteo Archive (ERA5) commence en 1940 et paraît avec quelques jours de
# retard (« 5 jours » d'après sa documentation) : une semaine de marge, sans
# quoi les derniers jours reviennent vides et sont sautés.
ARCHIVE_FIRST_DATE = date(1940, 1, 1)
ARCHIVE_DELAY_DAYS = 7
ARCHIVE_MAX_DAYS = 366

# Bornes des consignes : de quoi couvrir un local peu chauffé comme un local
# climatisé, sans laisser passer une faute de frappe (190 °C, −19 °C).
HEATING_MIN_C, HEATING_MAX_C = 5.0, 30.0
COOLING_MIN_C, COOLING_MAX_C = 15.0, 40.0
DEFAULT_SETPOINTS = {'heating_setpoint_c': 19.0, 'cooling_setpoint_c': 26.0}

# Au-delà, la série a été récupérée pour un autre point que le centre actuel
# du repère (régénération autour d'un point moyen déplacé).
FRAME_DISTANCE_WARNING_M = 1000.0
# Au-delà de 1 % d'heures sautées, l'avertissement est porté au compte rendu.
MISSING_WARNING_RATIO = 0.01

# Année nominale d'une année type : ses mois viennent d'années différentes.
NOMINAL_YEAR = 2001        # non bissextile, cas normal (8 760 heures)
NOMINAL_LEAP_YEAR = 2000   # si la TMY porte un 29 février

LOCAL_TZ = dt_timezone(timedelta(seconds=ws.FRANCE_STANDARD_OFFSET_S))

STAGES = {
    'start': "Préparation",
    'pvgis': "Année type : interrogation de PVGIS",
    'archive': "Année réelle : interrogation d'Open-Meteo Archive",
    'assemble': "Position solaire et assemblage de la série",
    'save': "Enregistrement",
}


# ── Paramètres de récupération ─────────────────────────────────────────────────

def _parse_date(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ServiceError(f"{label} requise (AAAA-MM-JJ).")
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ServiceError(f"{label} illisible : « {value} » (attendu AAAA-MM-JJ).") from None


def fetch_params(study, source=None, start_date=None, end_date=None, today=None):
    """Contrôle et fige les paramètres d'une récupération. Lève ServiceError.

    Le point est le centre du repère **au lancement**, comme le centre d'une
    génération : il ne doit pas dépendre de ce qui se passe pendant que la
    tâche tourne."""
    if study.georef_lat is None or study.georef_lon is None:
        raise ServiceError(
            "Générez d'abord l'environnement (étape Environnement) : la météo est récupérée au "
            "centre de son repère, pour que la position du soleil et le maillage concordent."
        )
    source = source or SOURCE_TMY
    if source not in SOURCE_LABELS:
        raise ServiceError(f"Source inconnue : « {source} » (attendu {SOURCE_TMY} ou {SOURCE_ARCHIVE}).")
    params = {
        'source': source,
        'lat': float(study.georef_lat),
        'lon': float(study.georef_lon),
        'north_offset_deg': float(study.georef_north_offset_deg or 0.0),
        'start_date': None,
        'end_date': None,
    }
    if source == SOURCE_ARCHIVE:
        today = today or timezone.localdate()
        start = _parse_date(start_date, "Date de début")
        end = _parse_date(end_date, "Date de fin")
        latest = today - timedelta(days=ARCHIVE_DELAY_DAYS)
        if start < ARCHIVE_FIRST_DATE:
            raise ServiceError(f"Open-Meteo Archive commence le {ARCHIVE_FIRST_DATE:%d/%m/%Y}.")
        if end < start:
            raise ServiceError("La date de fin précède la date de début.")
        if end > latest:
            raise ServiceError(
                f"Date de fin au plus tard le {latest:%d/%m/%Y} : l'archive paraît avec quelques jours "
                f"de retard ({ARCHIVE_DELAY_DAYS} jours de marge ici)."
            )
        if (end - start).days + 1 > ARCHIVE_MAX_DAYS:
            raise ServiceError(
                f"Période de {(end - start).days + 1} jours : au plus {ARCHIVE_MAX_DAYS} (un an), "
                "limite du calcul."
            )
        params['start_date'], params['end_date'] = start.isoformat(), end.isoformat()
    return params


# ── Résumé ─────────────────────────────────────────────────────────────────────

def _compact(point):
    """Arrondis qui divisent par deux le poids JSON de la série, très en deçà
    de la précision des sources (0,1 °C, 1 W/m²)."""
    wind = point.get('wind_m_s')
    return {
        't_ext': round(point['t_ext'], 2),
        'sun_azimuth': round(point['sun_azimuth'], 3),
        'sun_elevation': round(point['sun_elevation'], 3),
        'e_dir': round(point['e_dir'], 1),
        'e_dif': round(point['e_dif'], 1),
        'wind_m_s': round(wind, 2) if wind is not None else None,
        'hour_index': point['hour_index'],
    }


def summarize_series(series, series_start):
    """Résumé d'une série : extrêmes, moyenne, rayonnement global horizontal
    cumulé, et températures journalières (minimum, moyenne, maximum) pour la
    courbe — 365 jours au lieu de 8 760 heures. La date d'un jour vient de
    `series_start` et de `hour_index`, jamais du rang du point."""
    temps = [p['t_ext'] for p in series]
    ghi_wh = 0.0
    days = {}
    for p in series:
        el = p['sun_elevation']
        ghi_wh += (p['e_dir'] * math.sin(math.radians(el)) if el > 0 else 0.0) + p['e_dif']
        days.setdefault(p['hour_index'] // 24, []).append(p['t_ext'])
    first_day = series_start.date() if isinstance(series_start, datetime) else series_start
    daily = {'dates': [], 't_min': [], 't_mean': [], 't_max': []}
    for index in sorted(days):
        values = days[index]
        daily['dates'].append((first_day + timedelta(days=index)).isoformat())
        daily['t_min'].append(round(min(values), 1))
        daily['t_mean'].append(round(sum(values) / len(values), 1))
        daily['t_max'].append(round(max(values), 1))
    last = max(p['hour_index'] for p in series)
    return {
        't_min_c': round(min(temps), 1),
        't_max_c': round(max(temps), 1),
        't_mean_c': round(sum(temps) / len(temps), 2),
        'ghi_kwh_m2': round(ghi_wh / 1000.0, 1),
        'first_date': daily['dates'][0],
        'last_date': (first_day + timedelta(days=last // 24)).isoformat(),
        'days': len(daily['dates']),
    }, daily


# ── Récupération (tâche) ───────────────────────────────────────────────────────

def _tmy_series(handle, params, warnings):
    data = ws.fetch_pvgis_tmy(params['lat'], params['lon'])
    handle.progress(60, STAGES['assemble'])
    radiation_db, presumed = ws.pvgis_radiation_db(data)
    sun_offset = ws.pvgis_sun_offset_min(radiation_db)
    if presumed:
        warnings.append(
            f"PVGIS n'a pas annoncé sa base de rayonnement : {radiation_db} présumée (base par défaut "
            "de PVGIS 5.2 en Europe), position solaire prise à HH:10."
        )
    if sun_offset is None:
        warnings.append(
            f"Base de rayonnement « {radiation_db} » sans convention horaire connue : position solaire "
            "prise à l'horodatage (HH:00), sans correction."
        )
        sun_offset = 0.0
    series, n_missing, first_date = ws._assemble_tmy_series(
        params['lat'], params['lon'], data, north_offset_deg=params['north_offset_deg'],
        utc_offset_seconds=ws.FRANCE_STANDARD_OFFSET_S, sun_offset_min=sun_offset,
    )
    hourly = ((data.get('outputs') or {}).get('tmy_hourly')) or []
    # Lu sur les horodatages, pas sur le nombre de jours : avec le décalage
    # d'une heure, la dernière heure d'une année normale tombe déjà le
    # 1ᵉʳ janvier suivant.
    leap = any(str(row.get('time(UTC)') or '')[4:8] == '0229' for row in hourly)
    nominal = NOMINAL_LEAP_YEAR if leap else NOMINAL_YEAR
    months = ((data.get('outputs') or {}).get('months_selected')) or []
    info = {
        'radiation_db': radiation_db,
        'radiation_db_presumed': presumed,
        'sun_offset_min': sun_offset,
        'nominal_year': nominal,
        'months_selected': [
            {'month': m.get('month'), 'year': m.get('year')} for m in months if isinstance(m, dict)
        ],
    }
    start = datetime(nominal, first_date.month, first_date.day, tzinfo=LOCAL_TZ)
    return series, n_missing, start, info


def _archive_series(handle, params):
    data = ws.fetch_open_meteo_archive(params['lat'], params['lon'], params['start_date'], params['end_date'])
    handle.progress(60, STAGES['assemble'])
    series, n_missing, first_date = ws._assemble_weather_series(
        params['lat'], params['lon'], data, north_offset_deg=params['north_offset_deg'],
        utc_offset_seconds=ws.FRANCE_STANDARD_OFFSET_S,
    )
    start = datetime(first_date.year, first_date.month, first_date.day, tzinfo=LOCAL_TZ)
    return series, n_missing, start, {'sun_offset_min': ws.OPEN_METEO_SUN_OFFSET_MIN, 'nominal_year': None}


def run_fetch(handle, params):
    """Corps de la tâche `weather`, lancé par `jobs.launch`.

    Les appels réseau se font hors de toute transaction ; l'écriture se fait en
    une seule, sous verrou de l'étude. Une `WeatherSourceError` (service
    injoignable, zone non couverte, période refusée) arrive telle quelle dans
    le message de la tâche ; la série précédente n'est pas touchée."""
    handle.progress(2, STAGES['start'])
    warnings = []
    if params['source'] == SOURCE_TMY:
        handle.progress(10, STAGES['pvgis'])
        series, n_missing, start, extra = _tmy_series(handle, params, warnings)
    else:
        handle.progress(10, STAGES['archive'])
        series, n_missing, start, extra = _archive_series(handle, params)
    series = [_compact(p) for p in series]
    total = len(series) + n_missing
    if n_missing and n_missing / total > MISSING_WARNING_RATIO:
        warnings.append(
            f"{n_missing} heure(s) sur {total} sans donnée, sautées : la série n'est pas continue."
        )
    summary, daily = summarize_series(series, start)
    info = {
        'source': params['source'],
        'source_label': SOURCE_LABELS[params['source']],
        'requested': ({'start_date': params['start_date'], 'end_date': params['end_date']}
                      if params['source'] == SOURCE_ARCHIVE else None),
        'point': {'latitude': params['lat'], 'longitude': params['lon']},
        'north_offset_deg': params['north_offset_deg'],
        'utc_offset_s': ws.FRANCE_STANDARD_OFFSET_S,
        **extra,
        'warnings': warnings,
        'summary': summary,
        'daily': daily,
        'fetched_at': timezone.now().isoformat(),
    }
    handle.progress(90, STAGES['save'])
    handle.ensure_study()
    save_series(handle.study_id, params['source'], series, start, n_missing, info)


def save_series(study_id, source, series, series_start, n_missing, info):
    """Enregistre une série, en gardant les consignes, et périme les résultats."""
    with transaction.atomic():
        study = ThermalStudy.objects.select_for_update().filter(pk=study_id).first()
        if study is None:
            raise StudyGone()
        ThermalWeather.objects.update_or_create(study=study, defaults={
            'source': source,
            'series': series,
            'series_start': series_start,
            'hours_count': len(series),
            'missing_hours_count': n_missing,
            'fetch_info': info,
        })
        ThermalResult.objects.filter(study=study).update(stale=True)


# ── Consignes ──────────────────────────────────────────────────────────────────

def _temperature(value, label, low, high):
    if isinstance(value, bool) or value is None or value == '':
        raise ServiceError(f"{label} requise (°C).")
    try:
        number = float(value.replace(',', '.')) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        raise ServiceError(f"{label} illisible : « {value} ».") from None
    if not math.isfinite(number) or not (low <= number <= high):
        raise ServiceError(f"{label} : entre {low:g} et {high:g} °C.")
    return round(number, 2)


def validate_setpoints(heating, cooling):
    """(chaud, froid) contrôlés. Lève ServiceError."""
    h = _temperature(heating, "Consigne de chaud", HEATING_MIN_C, HEATING_MAX_C)
    c = _temperature(cooling, "Consigne de froid", COOLING_MIN_C, COOLING_MAX_C)
    if h >= c:
        raise ServiceError(
            f"La consigne de chaud ({h:g} °C) doit être inférieure à la consigne de froid ({c:g} °C)."
        )
    return h, c


def set_setpoints(study, heating, cooling):
    """Enregistre les consignes. Des consignes identiques n'écrivent rien ;
    sinon les résultats sont périmés. Rend (weather, changed)."""
    h, c = validate_setpoints(heating, cooling)
    with transaction.atomic():
        weather = ThermalWeather.objects.select_for_update().defer('series').filter(study=study).first()
        if weather is not None and (weather.heating_setpoint_c, weather.cooling_setpoint_c) == (h, c):
            return weather, False
        if weather is None:
            weather = ThermalWeather.objects.create(study=study, heating_setpoint_c=h, cooling_setpoint_c=c)
        else:
            weather.heating_setpoint_c, weather.cooling_setpoint_c = h, c
            weather.save(update_fields=['heating_setpoint_c', 'cooling_setpoint_c', 'updated_at'])
        ThermalResult.objects.filter(study=study).update(stale=True)
    return weather, True


# ── Lecture ────────────────────────────────────────────────────────────────────

def frame_check(study, info):
    """La série vaut-elle encore pour le repère actuel de l'étude ?

    Le cap entre dans chaque azimut solaire : une série récupérée avec un
    autre cap est fausse, il faut la récupérer de nouveau. Le point, lui, ne
    compte qu'au-delà d'un kilomètre — bien moins que la maille des sources."""
    point = (info or {}).get('point') or {}
    if point.get('latitude') is None:
        return None
    reasons = []
    north_then = float(info.get('north_offset_deg') or 0.0)
    north_now = float(study.georef_north_offset_deg or 0.0)
    if abs(north_then - north_now) > 1e-6:
        reasons.append(
            f"Le cap du repère a changé ({north_then:g}° → {north_now:g}°) : les azimuts solaires de la "
            "série ne valent plus. Récupérez la météo de nouveau."
        )
    moved = None
    if study.georef_lat is not None and study.georef_lon is not None:
        moved = distance_m(point['latitude'], point['longitude'], study.georef_lat, study.georef_lon)
        if moved > FRAME_DISTANCE_WARNING_M:
            reasons.append(
                f"La série a été récupérée à {moved / 1000:.1f} km du centre actuel du repère "
                "(environnement régénéré ailleurs). Récupérez la météo de nouveau."
            )
    return {'matches': not reasons, 'distance_m': round(moved, 1) if moved is not None else None,
            'reasons': reasons}


def describe_weather(study, weather):
    """État de la météo pour la page — jamais la série elle-même."""
    if weather is None:
        return {
            'has_series': False,
            'heating_setpoint_c': None,
            'cooling_setpoint_c': None,
            'setpoints_set': False,
        }
    info = weather.fetch_info or {}
    has_series = weather.hours_count > 0
    return {
        'has_series': has_series,
        'source': weather.source or None,
        'source_label': SOURCE_LABELS.get(weather.source),
        'series_start': weather.series_start.isoformat() if weather.series_start else None,
        'hours_count': weather.hours_count,
        'missing_hours_count': weather.missing_hours_count,
        'info': info if has_series else None,
        'frame': frame_check(study, info) if has_series else None,
        'heating_setpoint_c': weather.heating_setpoint_c,
        'cooling_setpoint_c': weather.cooling_setpoint_c,
        'setpoints_set': weather.heating_setpoint_c is not None and weather.cooling_setpoint_c is not None,
        'updated_at': weather.updated_at.isoformat() if weather.updated_at else None,
    }


def bounds():
    """Bornes de saisie, pour que la page les affiche telles que le serveur les applique."""
    return {
        'heating_min_c': HEATING_MIN_C,
        'heating_max_c': HEATING_MAX_C,
        'cooling_min_c': COOLING_MIN_C,
        'cooling_max_c': COOLING_MAX_C,
        'archive_first_date': ARCHIVE_FIRST_DATE.isoformat(),
        'archive_delay_days': ARCHIVE_DELAY_DAYS,
        'archive_max_days': ARCHIVE_MAX_DAYS,
        'default_setpoints': DEFAULT_SETPOINTS,
        'sources': [{'id': k, 'label': v} for k, v in SOURCE_LABELS.items()],
    }
