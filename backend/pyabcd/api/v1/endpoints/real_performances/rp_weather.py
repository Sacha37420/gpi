"""
Module météo des performances réelles : DJU et DJF calculés depuis la position
des bâtiments.

Trois vues :

- `rp_weather_get` — les bâtiments du groupe qui portent un compteur
  d'énergie, avec leur position (`_latitude_` / `_longitude_` de la table
  inputs), leurs bases DJU/DJF, la période couverte par leurs relevés et
  l'état des compteurs DJU/DJF déjà calculés ;
- `rp_weather_config_set` — les bases d'un bâtiment ;
- `rp_weather_apply` — pour chaque bâtiment positionné, interroge Open-Meteo
  Archive (réanalyse ERA5, minimum et maximum journaliers) sur la période
  couverte par ses relevés d'énergie, calcule les degrés jours aux bases du
  bâtiment (`rp_meteo`), et REMPLACE les relevés de ses compteurs DJU/DJF
  `meteo` sur cette période.

**Les compteurs écrits** portent `meter_ref = 'meteo'`, `is_exterior = True`,
le `bat_id` du bâtiment et le niveau de sa ligne : c'est par le `bat_id` que
l'analyse (`rp_meteo.compteurs_climat`) les rattache au bâtiment avant toute
station de site. Un DJU importé d'un fichier n'est jamais touché : il n'a pas
cette référence.

**La position se lit, elle ne s'écrit pas ici** : la page la modifie par
`/v1/valueset`, comme le tableur des données bâtiment, et un parc sans
colonnes `_latitude_` / `_longitude_` est dit tel quel.
"""
import datetime
import logging

import requests
from django.http import JsonResponse
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser

# Même client HTTP que le bilan thermique (retentative unique, User-Agent de
# l'application) : la source est la même, autant la joindre de la même façon.
from .....thermal_balance.weather_source import OPEN_METEO_ARCHIVE_URL, _get_with_retry
from ...Database.BDD import database
from ...enrichment.columns import resoudre
from ...Utils.autorized import autorization
from ...Utils.references import get_table_name
from .rp_analysis_run import ENERGY_TYPES, _ensure_table
from .rp_import_process import _get_or_create_meter
from .rp_meteo import (
    ARCHIVE_DELAY_DAYS,
    ARCHIVE_FIRST_DATE,
    DEFAUT_BASE_DJF,
    DEFAUT_BASE_DJU,
    REF_METEO,
    coordonnees,
    niveau_de_ligne,
    periode_archive,
    serie_degres_jours,
    valider_bases,
)

logger = logging.getLogger(__name__)

CONFIG_COLS = {
    'bat_id': 'INTEGER',
    'base_dju': 'FLOAT8',
    'base_djf': 'FLOAT8',
    'updated_at': 'TEXT',
    'last_applied_at': 'TEXT',
    'last_period_start': 'TEXT',
    'last_period_end': 'TEXT',
    'last_days': 'INTEGER',
    'last_message': 'TEXT',
}

INSERT_BATCH = 2000


# ---------------------------------------------------------------------------
# Lecture commune
# ---------------------------------------------------------------------------

def _config_par_bat(bdd_config):
    if not bdd_config.check().exist():
        return {}
    par_bat = {}
    for row in bdd_config.get_all_rows():
        # Le plus ancien fait foi, comme pour les modèles manuels.
        courant = par_bat.get(row.get('bat_id'))
        if courant is None or row['id'] < courant['id']:
            par_bat[row.get('bat_id')] = row
    return par_bat


def _stats_releves(bdd_readings):
    """{meter_id: (count, dt_min, dt_max)} — une seule requête agrégée."""
    stats = {}
    try:
        if bdd_readings.check().exist():
            rows = bdd_readings.executeall(
                f"SELECT meter_id, COUNT(*), MIN(dt)::text, MAX(dt)::text"
                f" FROM {bdd_readings.table_scheme}.{bdd_readings.table_name}"
                f" GROUP BY meter_id"
            )
            for mid, n, lo, hi in rows:
                stats[mid] = (n, lo, hi)
    except Exception:
        logger.exception("statistiques de relevés illisibles")
    return stats


def _charger(group_id, bat_ids_filter=None):
    """Tout ce que les trois vues lisent : bâtiments à compteur d'énergie,
    position, bases, couverture, compteurs météo existants."""
    bdd_inputs = database(get_table_name(group_id=group_id, table_type='inputs'))
    bdd_meters = database(get_table_name(group_id=group_id, table_type='meters'))
    bdd_readings = database(get_table_name(group_id=group_id, table_type='readings'))
    bdd_config = database(get_table_name(group_id=group_id, table_type='weather_config'))

    colonnes = resoudre(bdd_inputs.get_columns()) if bdd_inputs.check().exist() else {}
    col_lat, col_lon = colonnes.get('latitude'), colonnes.get('longitude')

    inputs = {}
    if bdd_inputs.check().exist():
        for row in bdd_inputs.get_all_rows():
            inputs[row['id']] = row

    meters = bdd_meters.get_all_rows() if bdd_meters.check().exist() else []
    stats = _stats_releves(bdd_readings)
    config = _config_par_bat(bdd_config)

    par_bat = {}
    for m in meters:
        bat_id = m.get('bat_id')
        if bat_ids_filter is not None and bat_id not in bat_ids_filter:
            continue
        mt = m.get('meter_type')
        if mt in ENERGY_TYPES:
            par_bat.setdefault(bat_id, {'energie': [], 'meteo': {}})['energie'].append(m)
        elif mt in ('dju', 'djf') and (m.get('meter_ref') or '') == REF_METEO:
            par_bat.setdefault(bat_id, {'energie': [], 'meteo': {}})['meteo'][mt] = m

    batiments = []
    for bat_id, d in par_bat.items():
        if not d['energie']:
            continue  # un compteur météo orphelin ne fait pas un bâtiment à analyser
        inp = inputs.get(bat_id) or {}
        couverture = None
        n_total, lo, hi = 0, None, None
        for m in d['energie']:
            n, mlo, mhi = stats.get(m['id'], (0, None, None))
            n_total += n
            if mlo and (lo is None or mlo < lo):
                lo = mlo
            if mhi and (hi is None or mhi > hi):
                hi = mhi
        if n_total:
            couverture = {'dt_min': lo, 'dt_max': hi, 'readings': n_total, 'meters': len(d['energie'])}
        meteo = {}
        for mt in ('dju', 'djf'):
            m = d['meteo'].get(mt)
            if m is None:
                meteo[mt] = None
            else:
                n, mlo, mhi = stats.get(m['id'], (0, None, None))
                meteo[mt] = {'meter_id': m['id'], 'readings': n, 'dt_min': mlo, 'dt_max': mhi}
        cfg = config.get(bat_id) or {}
        position = coordonnees(inp.get(col_lat) if col_lat else None, inp.get(col_lon) if col_lon else None)
        batiments.append({
            'bat_id': bat_id,
            'id_site': inp.get('id_site', '') or '',
            'id_batiment': inp.get('id_batiment', '') or '',
            'id_section': inp.get('id_section', '') or '',
            'latitude': position[0] if position else None,
            'longitude': position[1] if position else None,
            'latitude_brute': inp.get(col_lat) if col_lat else None,
            'longitude_brute': inp.get(col_lon) if col_lon else None,
            'base_dju': float(cfg['base_dju']) if cfg.get('base_dju') is not None else DEFAUT_BASE_DJU,
            'base_djf': float(cfg['base_djf']) if cfg.get('base_djf') is not None else DEFAUT_BASE_DJF,
            'config_saved': bool(cfg),
            'coverage': couverture,
            'meteo': meteo,
            'last_applied_at': cfg.get('last_applied_at'),
            'last_message': cfg.get('last_message'),
        })
    batiments.sort(key=lambda b: (b['id_site'], b['id_batiment'], b['id_section']))

    return {
        'bdd_inputs': bdd_inputs, 'bdd_meters': bdd_meters, 'bdd_readings': bdd_readings,
        'bdd_config': bdd_config, 'config': config,
        'position_columns': {'latitude': col_lat, 'longitude': col_lon},
        'batiments': batiments,
    }


def _archive_info(aujourd_hui=None):
    aujourd_hui = aujourd_hui or datetime.date.today()
    return {
        'first_date': ARCHIVE_FIRST_DATE.isoformat(),
        'delay_days': ARCHIVE_DELAY_DAYS,
        'latest_date': (aujourd_hui - datetime.timedelta(days=ARCHIVE_DELAY_DAYS)).isoformat(),
    }


def _reponse_batiments(etat):
    return {
        'ok': True,
        'has_position_columns': bool(etat['position_columns']['latitude'] and etat['position_columns']['longitude']),
        'position_columns': etat['position_columns'],
        'defaults': {'base_dju': DEFAUT_BASE_DJU, 'base_djf': DEFAUT_BASE_DJF},
        'archive': _archive_info(),
        'buildings': etat['batiments'],
    }


def _bat_ids(valeur):
    """Liste d'entiers depuis un paramètre GET 'a,b,c' ou un corps JSON ; None si absent."""
    if valeur in (None, '', []):
        return None
    if isinstance(valeur, str):
        valeur = valeur.split(',')
    ids = set()
    for v in valeur:
        try:
            ids.add(int(v))
        except (TypeError, ValueError):
            pass
    return ids


# ---------------------------------------------------------------------------
# GET
# ---------------------------------------------------------------------------

@swagger_auto_schema(
    method='get',
    operation_summary="Météo — bâtiments, position, bases DJU/DJF, couverture et compteurs calculés",
    manual_parameters=[
        openapi.Parameter('group_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
        openapi.Parameter('bat_ids', openapi.IN_QUERY, type=openapi.TYPE_STRING, required=False,
                          description='bat_id séparés par des virgules'),
    ],
    responses={200: openapi.Response('ok')},
    tags=['Performances Réelles'],
)
@api_view(['GET'])
def rp_weather_get(request):
    try:
        group_id = int(request.GET.get('group_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'MISSING_OR_INVALID_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    if not autorization(request.user.get("email")).group(group_id):
        return JsonResponse({'error': 'ACCESS_DENIED'}, status=status.HTTP_403_FORBIDDEN)
    etat = _charger(group_id, _bat_ids(request.GET.get('bat_ids')))
    return JsonResponse(_reponse_batiments(etat))


# ---------------------------------------------------------------------------
# Bases
# ---------------------------------------------------------------------------

@swagger_auto_schema(
    method='post',
    operation_summary="Météo — enregistre les bases DJU/DJF d'un bâtiment",
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'bat_id', 'base_dju', 'base_djf'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'bat_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'base_dju': openapi.Schema(type=openapi.TYPE_NUMBER, description='°C, défaut 18'),
            'base_djf': openapi.Schema(type=openapi.TYPE_NUMBER, description='°C, défaut 24'),
        },
    ),
    responses={200: openapi.Response('ok')},
    tags=['Performances Réelles'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def rp_weather_config_set(request):
    body = request.data
    try:
        group_id = int(body.get('group_id'))
        bat_id = int(body.get('bat_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'MISSING_OR_INVALID_IDS'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        base_dju, base_djf = valider_bases(body.get('base_dju'), body.get('base_djf'))
    except ValueError as exc:
        return JsonResponse({'error': 'BASES_INVALIDES', 'message': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    if not A.group(group_id):
        return JsonResponse({'error': 'ACCESS_DENIED'}, status=status.HTTP_403_FORBIDDEN)
    if not A.contributeur():
        return JsonResponse({'error': "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)

    bdd_config = database(get_table_name(group_id=group_id, table_type='weather_config'))
    _, echecs = _ensure_table(bdd_config, CONFIG_COLS)
    if echecs:
        return JsonResponse({'error': 'SCHEMA_TYPES_NON_REPARES', 'colonnes': echecs},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    _ecrire_config(bdd_config, bat_id, {
        'base_dju': base_dju, 'base_djf': base_djf,
        'updated_at': datetime.datetime.now().isoformat(timespec='seconds'),
    })
    return JsonResponse({'ok': True, 'bat_id': bat_id, 'base_dju': base_dju, 'base_djf': base_djf})


def _ecrire_config(bdd_config, bat_id, valeurs):
    existing = bdd_config.get_rows_where([['bat_id', '=', bat_id]])
    if existing:
        bdd_config.update_row(min(existing, key=lambda r: r['id'])['id'], valeurs)
    else:
        bdd_config.add_row({'bat_id': bat_id, 'base_dju': DEFAUT_BASE_DJU, 'base_djf': DEFAUT_BASE_DJF,
                            'updated_at': '', 'last_applied_at': '', 'last_period_start': '',
                            'last_period_end': '', 'last_days': 0, 'last_message': '', **valeurs})


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------

class MeteoError(Exception):
    pass


def fetch_open_meteo_daily(lat, lon, debut, fin):
    """Minimum et maximum journaliers d'Open-Meteo Archive, en heure de Paris
    (une journée civile française, pas une journée UTC). Rend
    `(dates, t_min, t_max)` ; lève MeteoError sur toute erreur."""
    params = {
        'latitude': lat, 'longitude': lon,
        'start_date': debut.isoformat(), 'end_date': fin.isoformat(),
        'daily': 'temperature_2m_max,temperature_2m_min',
        'timezone': 'Europe/Paris',
    }
    try:
        resp = _get_with_retry(OPEN_METEO_ARCHIVE_URL, params)
    except requests.RequestException as exc:
        raise MeteoError(f"Open-Meteo Archive injoignable ({exc}).") from exc
    try:
        data = resp.json()
    except ValueError as exc:
        raise MeteoError(f"Réponse Open-Meteo illisible (HTTP {resp.status_code}).") from exc
    if isinstance(data, dict) and data.get('error'):
        raise MeteoError(f"Open-Meteo Archive : {data.get('reason', 'erreur inconnue')}.")
    if resp.status_code != 200:
        raise MeteoError(f"Open-Meteo Archive : HTTP {resp.status_code}.")
    daily = (data or {}).get('daily') or {}
    dates = daily.get('time') or []
    if not dates:
        raise MeteoError("Open-Meteo Archive n'a rendu aucune journée pour cette période.")
    return dates, daily.get('temperature_2m_min') or [], daily.get('temperature_2m_max') or []


def _remplacer_releves(bdd_readings, meter_id, debut, fin, releves):
    """Supprime les relevés du compteur sur [debut, fin] et insère `releves`
    (liste de `(dt, valeur)`). La table naît au premier relevé, comme à
    l'import."""
    if not releves:
        return 0
    if not bdd_readings.check().exist():
        dt0, v0 = releves[0]
        bdd_readings.add_row({'meter_id': meter_id, 'dt': dt0, 'value': float(v0)})
        releves = releves[1:]
        inserted = 1
    else:
        tbl = f"{bdd_readings.table_scheme}.{bdd_readings.table_name}"
        bdd_readings.execute(
            f"DELETE FROM {tbl} WHERE meter_id = %s AND dt >= %s AND dt <= %s",
            [meter_id, f"{debut.isoformat()} 00:00:00", f"{fin.isoformat()} 23:59:59"],
        )
        inserted = 0
    tbl = f"{bdd_readings.table_scheme}.{bdd_readings.table_name}"
    for i in range(0, len(releves), INSERT_BATCH):
        lot = releves[i:i + INSERT_BATCH]
        ph = ', '.join(['(%s, %s, %s)'] * len(lot))
        params = [p for dt, val in lot for p in (meter_id, dt, float(val))]
        bdd_readings.execute(f"INSERT INTO {tbl} (meter_id, dt, value) VALUES {ph}", params)
        inserted += len(lot)
    return inserted


def appliquer_batiment(bat, etat, aujourd_hui=None, fetch=fetch_open_meteo_daily):
    """Calcule et écrit les DJU/DJF d'un bâtiment. Rend un dict de compte
    rendu : `status` vaut 'applied', 'skipped' ou 'error', et `message` dit
    pourquoi."""
    aujourd_hui = aujourd_hui or datetime.date.today()
    base = {'bat_id': bat['bat_id'], 'id_site': bat['id_site'], 'id_batiment': bat['id_batiment'],
            'id_section': bat['id_section']}
    if bat['latitude'] is None or bat['longitude'] is None:
        return {**base, 'status': 'skipped', 'message': "position absente ou hors bornes : renseignez latitude et longitude"}
    if not bat['coverage']:
        return {**base, 'status': 'skipped', 'message': "aucun relevé d'énergie : rien à couvrir"}
    periode = periode_archive(bat['coverage']['dt_min'], bat['coverage']['dt_max'], aujourd_hui)
    if periode is None:
        return {**base, 'status': 'skipped',
                'message': f"relevés trop récents : l'archive s'arrête {ARCHIVE_DELAY_DAYS} jours avant aujourd'hui"}
    debut, fin = periode

    try:
        dates, t_min, t_max = fetch(bat['latitude'], bat['longitude'], debut, fin)
    except MeteoError as exc:
        return {**base, 'status': 'error', 'message': str(exc)}
    serie, manquants = serie_degres_jours(dates, t_min, t_max, bat['base_dju'], bat['base_djf'])
    if not serie:
        return {**base, 'status': 'error', 'message': "toutes les journées de la période sont sans donnée côté Open-Meteo"}

    niveau = niveau_de_ligne(bat['id_site'], bat['id_batiment'], bat['id_section'])
    totaux = {}
    ecrits = {}
    for mt, index in (('dju', 1), ('djf', 2)):
        meter_id, _ = _get_or_create_meter(etat['bdd_meters'], bat['bat_id'], niveau, mt,
                                           meter_ref=REF_METEO, is_exterior=True)
        releves = [(f"{s[0]} 00:00:00", s[index]) for s in serie]
        ecrits[mt] = _remplacer_releves(etat['bdd_readings'], meter_id, debut, fin, releves)
        totaux[mt] = round(sum(s[index] for s in serie), 1)

    message = (f"{len(serie)} jours du {debut.isoformat()} au {fin.isoformat()} — "
               f"DJU {totaux['dju']:g} (base {bat['base_dju']:g} °C), DJF {totaux['djf']:g} (base {bat['base_djf']:g} °C)"
               + (f", {manquants} jour(s) sans donnée sauté(s)" if manquants else ""))
    _ensure_table(etat['bdd_config'], CONFIG_COLS)
    _ecrire_config(etat['bdd_config'], bat['bat_id'], {
        'base_dju': bat['base_dju'], 'base_djf': bat['base_djf'],
        'last_applied_at': datetime.datetime.now().isoformat(timespec='seconds'),
        'last_period_start': debut.isoformat(), 'last_period_end': fin.isoformat(),
        'last_days': len(serie), 'last_message': message,
    })
    return {**base, 'status': 'applied', 'message': message, 'period': {'start': debut.isoformat(), 'end': fin.isoformat()},
            'days': len(serie), 'missing_days': manquants, 'dju_total': totaux['dju'], 'djf_total': totaux['djf'],
            'readings_written': ecrits, 'base_dju': bat['base_dju'], 'base_djf': bat['base_djf']}


@swagger_auto_schema(
    method='post',
    operation_summary="Météo — calcule et remplace les DJU/DJF des bâtiments positionnés",
    operation_description=(
        "Pour chaque bâtiment (tous ceux du groupe, ou `bat_ids`) qui porte une position et des relevés "
        "d'énergie : minimum et maximum journaliers Open-Meteo Archive sur la période couverte par ses relevés, "
        "degrés jours aux bases du bâtiment, et REMPLACEMENT des relevés de ses compteurs DJU/DJF `meteo` sur "
        "cette période. Un appel réseau par bâtiment : la réponse peut prendre plusieurs secondes. Écriture, "
        "rôle CONTRIBUTEUR."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'bat_ids': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Schema(type=openapi.TYPE_INTEGER)),
        },
    ),
    responses={200: openapi.Response('ok')},
    tags=['Performances Réelles'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def rp_weather_apply(request):
    body = request.data
    try:
        group_id = int(body.get('group_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'MISSING_OR_INVALID_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    A = autorization(request.user.get("email"))
    if not A.group(group_id):
        return JsonResponse({'error': 'ACCESS_DENIED'}, status=status.HTTP_403_FORBIDDEN)
    if not A.contributeur():
        return JsonResponse({'error': "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)

    etat = _charger(group_id, _bat_ids(body.get('bat_ids')))
    if not etat['batiments']:
        return JsonResponse({'error': 'NO_BUILDINGS', 'message': "Aucun bâtiment à compteur d'énergie dans la sélection."},
                            status=status.HTTP_400_BAD_REQUEST)
    if not (etat['position_columns']['latitude'] and etat['position_columns']['longitude']):
        return JsonResponse({'error': 'COLONNES_DE_POSITION_ABSENTES',
                             'message': "Ce parc ne porte pas les colonnes « _latitude_ » et « _longitude_ »."},
                            status=status.HTTP_400_BAD_REQUEST)

    comptes_rendus = []
    for bat in etat['batiments']:
        try:
            comptes_rendus.append(appliquer_batiment(bat, etat))
        except Exception as exc:  # une base qui refuse une écriture ne doit pas cacher les autres bâtiments
            logger.exception("météo : échec sur le bâtiment %s", bat['bat_id'])
            comptes_rendus.append({'bat_id': bat['bat_id'], 'id_site': bat['id_site'], 'id_batiment': bat['id_batiment'],
                                   'id_section': bat['id_section'], 'status': 'error', 'message': f"écriture impossible : {exc}"})

    # Relecture : la page affiche l'état après écriture sans second appel.
    etat_apres = _charger(group_id, _bat_ids(body.get('bat_ids')))
    return JsonResponse({
        **_reponse_batiments(etat_apres),
        'applied': [c for c in comptes_rendus if c['status'] == 'applied'],
        'skipped': [c for c in comptes_rendus if c['status'] == 'skipped'],
        'errors': [c for c in comptes_rendus if c['status'] == 'error'],
    })
