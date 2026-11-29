"""Météo horaire (PVGIS TMY, Open-Meteo Archive) et position solaire (lot 4).

Repris de `weather_source.py` du dépôt bilan-thermique. Module de logique pure
comme geodata.py : pas de dépendance aux modèles Django, prend lat/lon/période,
retourne des listes de dicts déjà au format que lit
`building_solver.run_building_simulation` (`weather`). Seule différence avec
geometry.py / shadow.py : il fait des appels réseau.

Open-Meteo Archive ne fournit ni azimut ni élévation solaire — seulement
température et rayonnement. Ce module calcule donc la position solaire réelle
heure par heure (déclinaison + équation du temps de Spencer (1971), formules
citées par https://gml.noaa.gov/grad/solcalc/solareqns.PDF et Duffie & Beckman,
« Solar Engineering of Thermal Processes »), convertie en (élévation, azimut)
par un changement de repère équatorial -> horizon dérivé à la main (voir
_elevation_azimuth) plutôt que la formule cos(azimut) usuelle, dont la
désambiguïsation de quadrant est une source classique d'erreur de signe.
Recoupé dans le module d'origine avec la bibliothèque `astral` sur 7 cas :
écart < 0,4° partout sauf au voisinage du zénith à l'équateur.

Écarts avec l'original, tous volontaires (to_do § 5, lot 4) :

- `USER_AGENT` ne porte plus d'adresse personnelle : c'est celui de
  `geodata.py`, réglé par la variable d'environnement
  `THERMAL_BALANCE_USER_AGENT` (to_do § 8) ;
- **position solaire prise à l'instant que représente le rayonnement**, et
  plus à l'horodatage brut (to_do § 8). Vérifié dans la documentation des
  deux services le 2026-10-06 :
  - Open-Meteo : `direct_normal_irradiance` et `diffuse_radiation` sont des
    « Preceding hour mean » — la valeur horodatée T est la moyenne de
    [T − 1 h, T] : le soleil est pris à T − 30 min ;
  - PVGIS TMY (manuel PVGIS 5, § 9.3 et § 10.2) : l'horodatage du .json est
    HH:00, mais la valeur est celle de la base de rayonnement — PVGIS-SARAH,
    une image satellite *instantanée* prise vers HH:10 en France (HH:05 à
    HH:12 du sud au nord de l'Europe), ou ERA5, une moyenne horaire centrée
    sur HH:30. Le soleil est pris à HH:10 ou HH:30 selon la base annoncée par
    la réponse (`inputs.meteo_data.radiation_db`).
  Le § 8 disait « moyenne de l'heure précédente » pour les deux : c'était
  vrai d'Open-Meteo seulement ;
- **décalage horaire fixe, sans appel réseau** : l'original interrogeait
  Open-Meteo (`timezone=auto`) pour le décalage en vigueur *le jour de la
  récupération* (+2 h en été, +1 h en hiver pour Paris). Le module ne
  travaille qu'en métropole (Lambert 93) : `hour_index` est compté en heure
  normale de la France (UTC+1, `FRANCE_STANDARD_OFFSET_S`), la même quel que
  soit le jour où la série est récupérée. `fetch_utc_offset_seconds` n'est
  pas repris ;
- **pas de repli automatique PVGIS -> Open-Meteo** (`build_tmy_or_fallback_series`
  n'est pas repris) : une année type et une année réelle n'ont pas le même
  sens statistique, et c'est l'utilisateur qui choisit la source. Une panne
  de PVGIS est rapportée avec son motif ;
- les assembleurs rendent aussi la date locale du premier point, d'où se
  déduit la date de tout point (`series_start` + `hour_index` heures, D5).
"""

import math
import time
from datetime import datetime, timedelta, timezone

import requests

from .geodata import USER_AGENT

OPEN_METEO_ARCHIVE_URL = 'https://archive-api.open-meteo.com/v1/archive'
PVGIS_TMY_URL = 'https://re.jrc.ec.europa.eu/api/v5_2/tmy'
HTTP_TIMEOUT_S = 30

# Mêmes bornes que le module d'origine (BuildingWeatherPointSerializer).
T_EXT_MIN, T_EXT_MAX = -60.0, 60.0
E_DIR_MAX = 1400.0
E_DIF_MAX = 600.0
MAX_WEATHER_POINTS = 8784  # un an d'heures, même limite que building_solver.py

# Heure normale de la France métropolitaine (heure d'hiver), fixe.
FRANCE_STANDARD_OFFSET_S = 3600

# Instant que représente une valeur de rayonnement, en minutes après son
# horodatage (voir la docstring du module).
OPEN_METEO_SUN_OFFSET_MIN = -30.0
PVGIS_SARAH_SUN_OFFSET_MIN = 10.0
PVGIS_ERA5_SUN_OFFSET_MIN = 30.0
# Base de rayonnement par défaut de PVGIS 5.2 en Europe, présumée si la
# réponse n'en annonce aucune (et dit alors).
PVGIS_DEFAULT_RADIATION_DB = 'PVGIS-SARAH2'


class WeatherSourceError(Exception):
    pass


def _get_with_retry(url, params, retries=1, backoff_s=2.0):
    """Une seule retentative après un court délai — même principe que
    geodata._request_with_retry. Ne retente PAS sur une réponse HTTP reçue
    avec un code d'erreur (400 « date hors plage », par ex.) : seules les
    erreurs réseau (timeout, DNS, connexion refusée) sont transitoires."""
    last_exc = None
    for attempt in range(retries + 1):
        try:
            return requests.get(url, params=params, headers={'User-Agent': USER_AGENT}, timeout=HTTP_TIMEOUT_S)
        except requests.RequestException as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(backoff_s)
    raise last_exc


def _hour_index_from(dt_utc, first_local_date, utc_offset_seconds):
    """(date locale de référence, heure absolue locale) — `hour_index` est en
    heure LOCALE ; la position solaire, elle, reste calculée sur un instant
    UTC : c'est un instant physique, il ne se décale pas."""
    dt_local = dt_utc + timedelta(seconds=utc_offset_seconds)
    if first_local_date is None:
        first_local_date = dt_local.date()
    return first_local_date, (dt_local.date() - first_local_date).days * 24 + dt_local.hour


# ── Position solaire réelle ─────────────────────────────────────────────────────

def _day_angle(dt_utc):
    """γ (radians) — jour de l'année 1-indexé, formule de Spencer (1971)."""
    n = dt_utc.timetuple().tm_yday
    return 2.0 * math.pi * (n - 1) / 365.0


def _declination_deg(gamma):
    """Déclinaison solaire (°) — série de Fourier de Spencer (1971), précision
    annoncée ~0,0006 rad (~0,03°)."""
    return math.degrees(
        0.006918
        - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma)
    )


def _equation_of_time_min(gamma):
    """Équation du temps (minutes) — même source que _declination_deg."""
    return 229.18 * (
        0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma)
    )


def _elevation_azimuth(lat_deg, decl_deg, hour_angle_deg):
    """Élévation et azimut RÉEL (convention boussole, 0°=Nord, 90°=Est, sens
    horaire) à partir de la latitude, de la déclinaison et de l'angle horaire
    solaire (0°=midi solaire vrai, croît vers l'après-midi).

    Dans le repère local Est/Nord/Zénith de l'observateur à la latitude φ :
        Est    = -cos(δ)·sin(H)
        Nord   =  sin(δ)·cos(φ) - cos(δ)·sin(φ)·cos(H)
        Zénith =  sin(φ)·sin(δ) + cos(φ)·cos(δ)·cos(H)   (= sin(élévation))
    élévation = arcsin(Zénith), azimut = atan2(Est, Nord) mod 360°.
    """
    phi = math.radians(lat_deg)
    decl = math.radians(decl_deg)
    ha = math.radians(hour_angle_deg)

    sin_elevation = math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.cos(ha)
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, sin_elevation))))

    east = -math.cos(decl) * math.sin(ha)
    north = math.sin(decl) * math.cos(phi) - math.cos(decl) * math.sin(phi) * math.cos(ha)
    azimuth = math.degrees(math.atan2(east, north)) % 360.0

    return azimuth, elevation


def solar_position(lat_deg, lon_deg, dt_utc):
    """Position solaire réelle à l'instant dt_utc (datetime UTC). Retourne
    (azimuth_deg, elevation_deg), azimut en convention boussole (0°=Nord) —
    PAS encore la convention du repère local, voir to_local_azimuth."""
    gamma = _day_angle(dt_utc)
    decl_deg = _declination_deg(gamma)
    eot_min = _equation_of_time_min(gamma)

    time_offset_min = eot_min + 4.0 * lon_deg
    minutes_utc = dt_utc.hour * 60.0 + dt_utc.minute + dt_utc.second / 60.0
    true_solar_time_min = minutes_utc + time_offset_min
    hour_angle_deg = (true_solar_time_min / 4.0) - 180.0

    return _elevation_azimuth(lat_deg, decl_deg, hour_angle_deg)


def to_local_azimuth(real_azimuth_deg, north_offset_deg):
    """Azimut réel (boussole, 0°=Nord) -> convention du repère local
    (geometry.py : azimut 0°=+Y, sens horaire, +X=Est) — même rotation que
    geodata._rotate_xy (`georef_north_offset_deg`), appliquée à une direction.
    north_offset_deg=0 -> identité."""
    az = math.radians(real_azimuth_deg)
    east, north = math.sin(az), math.cos(az)
    theta = math.radians(north_offset_deg)
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    local_east = east * cos_t - north * sin_t
    local_north = east * sin_t + north * cos_t
    return math.degrees(math.atan2(local_east, local_north)) % 360.0


def _enrich_hour(lat, lon, dt_utc, t_ext, e_dir_raw, e_dif_raw, north_offset_deg, wind_m_s=None,
                 hour_index=None, sun_offset_min=0.0):
    """Position solaire + bornes pour UNE heure — partagé par les deux sources.

    sun_offset_min : instant que représente le rayonnement, en minutes après
    l'horodatage (écart avec l'original, voir la docstring du module).

    wind_m_s (optionnel) : une valeur manquante n'annule pas l'heure — seul
    `h_e_dynamic` en a besoin, et D8 retient un h_e constant.

    hour_index : heures écoulées depuis minuit (heure locale) du PREMIER jour
    de la série. Porté par point parce que les heures à donnée manquante sont
    sautées : la position dans la liste ne dit plus l'heure réelle."""
    real_azimuth, elevation = solar_position(lat, lon, dt_utc + timedelta(minutes=sun_offset_min))
    local_azimuth = to_local_azimuth(real_azimuth, north_offset_deg)
    return {
        't_ext': max(T_EXT_MIN, min(T_EXT_MAX, t_ext)),
        'sun_azimuth': local_azimuth,
        'sun_elevation': elevation,
        'e_dir': max(0.0, min(E_DIR_MAX, e_dir_raw)),
        'e_dif': max(0.0, min(E_DIF_MAX, e_dif_raw)),
        'wind_m_s': max(0.0, wind_m_s) if wind_m_s is not None else None,
        'hour_index': hour_index,
    }


# ── Open-Meteo Archive (année réelle) ───────────────────────────────────────────

def fetch_open_meteo_archive(lat, lon, start_date, end_date):
    """start_date/end_date : 'YYYY-MM-DD'. Réponse JSON brute d'Open-Meteo
    Archive, heures en UTC (timezone=UTC demandé). Lève WeatherSourceError sur
    toute erreur réseau ou de validation (ex. date hors de la plage couverte)."""
    params = {
        'latitude': lat, 'longitude': lon,
        'start_date': start_date, 'end_date': end_date,
        # Vent en m/s, comme le WS10m de PVGIS (défaut d'Open-Meteo : km/h).
        'hourly': 'temperature_2m,direct_normal_irradiance,diffuse_radiation,wind_speed_10m',
        'wind_speed_unit': 'ms',
        'timezone': 'UTC',
    }
    try:
        resp = _get_with_retry(OPEN_METEO_ARCHIVE_URL, params)
    except requests.RequestException as exc:
        raise WeatherSourceError(f"Open-Meteo Archive injoignable ({exc}).") from exc

    try:
        data = resp.json()
    except ValueError as exc:
        raise WeatherSourceError(
            f"Réponse Open-Meteo Archive illisible (HTTP {resp.status_code}, {exc})."
        ) from exc

    if isinstance(data, dict) and data.get('error'):
        raise WeatherSourceError(f"Open-Meteo Archive : {data.get('reason', 'erreur inconnue')}.")
    if resp.status_code != 200:
        raise WeatherSourceError(f"Open-Meteo Archive : HTTP {resp.status_code}.")

    return data


def _assemble_weather_series(lat, lon, data, north_offset_deg=0.0, utc_offset_seconds=0):
    """Partie pure (testable sans réseau) : réponse JSON d'Open-Meteo Archive ->
    (series, n_missing, first_local_date)."""
    hourly = data.get('hourly') or {}
    times = hourly.get('time') or []
    temps = hourly.get('temperature_2m') or []
    dni = hourly.get('direct_normal_irradiance') or []
    dif = hourly.get('diffuse_radiation') or []
    wind = hourly.get('wind_speed_10m') or []

    if not times:
        raise WeatherSourceError("Open-Meteo Archive n'a retourné aucune donnée horaire pour cette période.")
    if len(times) > MAX_WEATHER_POINTS:
        raise WeatherSourceError(
            f"{len(times)} heures demandées, au-delà de la limite de {MAX_WEATHER_POINTS} "
            "(un an) — réduire la période."
        )

    series = []
    n_missing = 0
    first_date = None
    for i, t in enumerate(times):
        t_ext = temps[i] if i < len(temps) else None
        e_dir_raw = dni[i] if i < len(dni) else None
        e_dif_raw = dif[i] if i < len(dif) else None
        if t_ext is None or e_dir_raw is None or e_dif_raw is None:
            # Donnée manquante (bord de la couverture temporelle) : l'heure est
            # sautée plutôt qu'inventée, et comptée.
            n_missing += 1
            continue

        wind_m_s = wind[i] if i < len(wind) else None
        dt_utc = datetime.fromisoformat(t).replace(tzinfo=timezone.utc)
        # hour_index dérivé de la DATE de la ligne, jamais de sa position :
        # insensible aux heures sautées, même à une journée entière manquante.
        first_date, hour_index = _hour_index_from(dt_utc, first_date, utc_offset_seconds)
        series.append(_enrich_hour(lat, lon, dt_utc, t_ext, e_dir_raw, e_dif_raw, north_offset_deg,
                                   wind_m_s=wind_m_s, hour_index=hour_index,
                                   sun_offset_min=OPEN_METEO_SUN_OFFSET_MIN))

    if not series:
        raise WeatherSourceError("Toutes les heures de cette période ont une donnée manquante côté Open-Meteo.")

    return series, n_missing, first_date


def build_weather_series(lat, lon, start_date, end_date, north_offset_deg=0.0, utc_offset_seconds=0):
    """Année réelle datée. Rend (series, n_missing, first_local_date)."""
    data = fetch_open_meteo_archive(lat, lon, start_date, end_date)
    return _assemble_weather_series(lat, lon, data, north_offset_deg=north_offset_deg,
                                    utc_offset_seconds=utc_offset_seconds)


# ── PVGIS TMY (année type) ──────────────────────────────────────────────────────

def _parse_pvgis_timestamp(ts):
    """'YYYYMMDD:HHMM' (format PVGIS) -> datetime UTC. L'année encodée est celle
    du mois source : une TMY assemble des mois d'années différentes (voir
    outputs.months_selected). Sans incidence sur la position solaire, qui ne
    dépend que du jour de l'année."""
    date_part, time_part = ts.split(':')
    year, month, day = int(date_part[0:4]), int(date_part[4:6]), int(date_part[6:8])
    hour, minute = int(time_part[0:2]), int(time_part[2:4])
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


def fetch_pvgis_tmy(lat, lon):
    """Réponse JSON brute de PVGIS TMY (JRC, Commission européenne — gratuite,
    sans clé). Lève WeatherSourceError si la zone n'est pas couverte (PVGIS
    répond « Location over the sea » aussi pour une zone non couverte) ou en
    cas d'erreur réseau."""
    params = {'lat': lat, 'lon': lon, 'outputformat': 'json'}
    try:
        resp = _get_with_retry(PVGIS_TMY_URL, params)
    except requests.RequestException as exc:
        raise WeatherSourceError(f"PVGIS TMY injoignable ({exc}).") from exc

    try:
        data = resp.json()
    except ValueError as exc:
        raise WeatherSourceError(f"Réponse PVGIS TMY illisible (HTTP {resp.status_code}, {exc}).") from exc

    if resp.status_code != 200 or not isinstance(data, dict) or 'outputs' not in data:
        reason = data.get('message') if isinstance(data, dict) else None
        raise WeatherSourceError(f"PVGIS TMY : {reason or f'HTTP {resp.status_code}'}.")

    return data


def pvgis_radiation_db(data):
    """(base de rayonnement, présumée ?) annoncée par une réponse PVGIS TMY."""
    db = (((data.get('inputs') or {}).get('meteo_data') or {}).get('radiation_db'))
    if isinstance(db, str) and db.strip():
        return db.strip(), False
    return PVGIS_DEFAULT_RADIATION_DB, True


def pvgis_sun_offset_min(radiation_db):
    """Instant que représente le rayonnement d'une TMY PVGIS, en minutes après
    HH:00 (manuel PVGIS 5, § 9.3 et § 10.2) ; None pour une base inconnue."""
    db = radiation_db.upper()
    if 'SARAH' in db:
        return PVGIS_SARAH_SUN_OFFSET_MIN
    if 'ERA5' in db or 'COSMO' in db:
        # ERA5 : moyenne centrée sur HH:30. COSMO : moyenne de l'heure qui
        # commence à HH:00, donc centrée sur HH:30 elle aussi.
        return PVGIS_ERA5_SUN_OFFSET_MIN
    return None


def _assemble_tmy_series(lat, lon, data, north_offset_deg=0.0, utc_offset_seconds=0, sun_offset_min=0.0):
    """Partie pure (testable sans réseau) : réponse JSON de PVGIS TMY ->
    (series, n_missing, first_local_date). Gb(n) et Gd(h) sont les mêmes
    grandeurs que direct_normal_irradiance / diffuse_radiation d'Open-Meteo ;
    WS10m est en m/s."""
    hourly = ((data.get('outputs') or {}).get('tmy_hourly')) or []

    if not hourly:
        raise WeatherSourceError("PVGIS TMY n'a retourné aucune donnée horaire.")
    if len(hourly) > MAX_WEATHER_POINTS:
        raise WeatherSourceError(
            f"{len(hourly)} heures reçues de PVGIS TMY, au-delà de la limite de {MAX_WEATHER_POINTS}."
        )

    series = []
    n_missing = 0
    # hour_index compté par CHANGEMENT DE (mois, jour), pas par différence de
    # dates : les mois viennent d'années source différentes, une soustraction
    # sauterait d'années entières d'un mois à l'autre.
    day_index = -1
    previous_day = None
    first_date = None
    for row in hourly:
        ts = row.get('time(UTC)')
        t_ext = row.get('T2m')
        e_dir_raw = row.get('Gb(n)')
        e_dif_raw = row.get('Gd(h)')
        if ts is None or t_ext is None or e_dir_raw is None or e_dif_raw is None:
            n_missing += 1
            continue

        dt_utc = _parse_pvgis_timestamp(ts)
        dt_local = dt_utc + timedelta(seconds=utc_offset_seconds)
        if first_date is None:
            first_date = dt_local.date()
        current_day = (dt_local.month, dt_local.day)
        if current_day != previous_day:
            day_index += 1
            previous_day = current_day
        series.append(_enrich_hour(
            lat, lon, dt_utc, t_ext, e_dir_raw, e_dif_raw, north_offset_deg, wind_m_s=row.get('WS10m'),
            hour_index=day_index * 24 + dt_local.hour, sun_offset_min=sun_offset_min,
        ))

    if not series:
        raise WeatherSourceError("Toutes les heures TMY ont une donnée manquante côté PVGIS.")

    return series, n_missing, first_date
