"""Tests de la météo (lot 4) — sans base ni réseau, lancés par `manage.py test`.

Source (`weather_source`) : position solaire, déphasage corrigé par source,
`hour_index` en heure normale de la France, heures manquantes, erreurs
réseau lisibles, User-Agent sans adresse personnelle. Service (`weather`) :
paramètres figés au lancement, consignes, résumé, tâche jouée sur des
doublures, contrôle du repère. Ce qui écrit en base est testé dans
`test_weather_integration.py`.
"""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

import requests
from django.test import SimpleTestCase

from . import weather as wt
from . import weather_source as ws
from .services import ServiceError

LAT, LON = 47.39, 0.69   # Tours


def _study(**kw):
    values = {'georef_lat': LAT, 'georef_lon': LON, 'georef_north_offset_deg': 0.0,
              'latitude': 47.5, 'longitude': 0.8}
    values.update(kw)
    return SimpleNamespace(**values)


def _tmy_rows(start, hours, year_of=None):
    """Lignes PVGIS TMY horaires à partir de `start` (UTC). `year_of(dt)` donne
    l'année source encodée, pour imiter des mois pris dans des années différentes."""
    rows = []
    for h in range(hours):
        dt = start + timedelta(hours=h)
        year = year_of(dt) if year_of else dt.year
        rows.append({
            'time(UTC)': f"{year:04d}{dt.month:02d}{dt.day:02d}:{dt.hour:02d}00",
            'T2m': 10.0 + (h % 24) / 2, 'Gb(n)': 500.0 if 8 <= dt.hour <= 16 else 0.0,
            'Gd(h)': 100.0 if 7 <= dt.hour <= 17 else 0.0, 'WS10m': 3.0,
        })
    return rows


def _tmy(rows, radiation_db='PVGIS-SARAH2'):
    data = {'outputs': {'tmy_hourly': rows, 'months_selected': [{'month': 1, 'year': 2012}]}}
    if radiation_db is not None:
        data['inputs'] = {'meteo_data': {'radiation_db': radiation_db}}
    return data


def _archive(start, hours, missing=()):
    times, temps, dni, dif, wind = [], [], [], [], []
    for h in range(hours):
        dt = start + timedelta(hours=h)
        times.append(dt.strftime('%Y-%m-%dT%H:%M'))
        temps.append(None if h in missing else 5.0 + h % 24)
        dni.append(300.0)
        dif.append(80.0)
        wind.append(2.0)
    return {'hourly': {'time': times, 'temperature_2m': temps, 'direct_normal_irradiance': dni,
                       'diffuse_radiation': dif, 'wind_speed_10m': wind}}


class SolarPositionTest(SimpleTestCase):

    def test_hauteur_maximale_au_solstice(self):
        # À Tours le 21 juin, le soleil culmine à 90 − 47,39 + 23,44 ≈ 66,05°.
        t0 = datetime(2023, 6, 21, 10, 0, tzinfo=timezone.utc)
        best = max(ws.solar_position(LAT, LON, t0 + timedelta(minutes=m))[1] for m in range(0, 240))
        self.assertAlmostEqual(best, 66.05, delta=0.3)

    def test_azimut_sud_a_midi_solaire(self):
        t0 = datetime(2023, 6, 21, 10, 0, tzinfo=timezone.utc)
        noon = max((t0 + timedelta(minutes=m) for m in range(0, 240)),
                   key=lambda t: ws.solar_position(LAT, LON, t)[1])
        self.assertAlmostEqual(ws.solar_position(LAT, LON, noon)[0], 180.0, delta=1.0)

    def test_cap_du_repere(self):
        self.assertAlmostEqual(ws.to_local_azimuth(123.0, 0.0), 123.0)
        # Repère tourné de 90° : le nord vrai pointe vers l'ouest local.
        self.assertAlmostEqual(ws.to_local_azimuth(0.0, 90.0), 270.0)


class OpenMeteoAssemblyTest(SimpleTestCase):

    def test_soleil_au_milieu_de_l_heure_precedente(self):
        start = datetime(2023, 6, 21, 0, 0, tzinfo=timezone.utc)
        series, missing, first = ws._assemble_weather_series(LAT, LON, _archive(start, 24))
        self.assertEqual((len(series), missing, first), (24, 0, date(2023, 6, 21)))
        # 09:00 UTC : le soleil monte vite, la demi-heure se voit (≈ 5°).
        dt = start + timedelta(hours=9)
        expected = ws.solar_position(LAT, LON, dt - timedelta(minutes=30))
        self.assertAlmostEqual(series[9]['sun_elevation'], expected[1], places=6)
        self.assertAlmostEqual(series[9]['sun_azimuth'], expected[0], places=6)
        uncorrected = ws.solar_position(LAT, LON, dt)[1]
        self.assertGreater(uncorrected - series[9]['sun_elevation'], 3.0)

    def test_heure_normale_et_heures_manquantes(self):
        start = datetime(2023, 1, 1, 0, 0, tzinfo=timezone.utc)
        series, missing, first = ws._assemble_weather_series(
            LAT, LON, _archive(start, 48, missing=range(5, 29)),
            utc_offset_seconds=ws.FRANCE_STANDARD_OFFSET_S)
        self.assertEqual(missing, 24)
        self.assertEqual(first, date(2023, 1, 1))
        # 00:00 UTC = 01:00 en heure normale ; l'index suit la date, pas le rang.
        self.assertEqual(series[0]['hour_index'], 1)
        self.assertEqual(series[5]['hour_index'], 30)

    def test_aucune_donnee(self):
        with self.assertRaises(ws.WeatherSourceError):
            ws._assemble_weather_series(LAT, LON, {'hourly': {'time': []}})


class PvgisAssemblyTest(SimpleTestCase):

    def test_convention_horaire_par_base(self):
        self.assertEqual(ws.pvgis_sun_offset_min('PVGIS-SARAH2'), 10.0)
        self.assertEqual(ws.pvgis_sun_offset_min('PVGIS-SARAH3'), 10.0)
        self.assertEqual(ws.pvgis_sun_offset_min('PVGIS-ERA5'), 30.0)
        self.assertIsNone(ws.pvgis_sun_offset_min('PVGIS-NSRDB'))
        self.assertEqual(ws.pvgis_radiation_db(_tmy([], 'PVGIS-ERA5')), ('PVGIS-ERA5', False))
        self.assertEqual(ws.pvgis_radiation_db(_tmy([], None)), (ws.PVGIS_DEFAULT_RADIATION_DB, True))

    def test_mois_d_annees_differentes_restent_continus(self):
        # 31 janvier pris en 2012, 1ᵉʳ février en 2008 : l'index ne saute pas.
        rows = _tmy_rows(datetime(2012, 1, 31, tzinfo=timezone.utc), 48,
                         year_of=lambda dt: 2012 if dt.month == 1 else 2008)
        series, missing, first = ws._assemble_tmy_series(
            LAT, LON, _tmy(rows), utc_offset_seconds=ws.FRANCE_STANDARD_OFFSET_S, sun_offset_min=10.0)
        self.assertEqual(missing, 0)
        self.assertEqual([p['hour_index'] for p in series], list(range(1, 49)))
        self.assertEqual((first.month, first.day), (1, 31))

    def test_soleil_a_hh10_pour_sarah(self):
        rows = _tmy_rows(datetime(2015, 6, 21, tzinfo=timezone.utc), 24)
        series, _missing, _first = ws._assemble_tmy_series(LAT, LON, _tmy(rows), sun_offset_min=10.0)
        dt = datetime(2015, 6, 21, 9, 10, tzinfo=timezone.utc)
        self.assertAlmostEqual(series[9]['sun_elevation'], ws.solar_position(LAT, LON, dt)[1], places=6)


class NetworkTest(SimpleTestCase):

    def test_user_agent_sans_adresse(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = _tmy(_tmy_rows(datetime(2015, 1, 1, tzinfo=timezone.utc), 2))
        with mock.patch.object(ws.requests, 'get', return_value=response) as get:
            ws.fetch_pvgis_tmy(LAT, LON)
        user_agent = get.call_args.kwargs['headers']['User-Agent']
        self.assertNotIn('@', user_agent)
        self.assertEqual(user_agent, ws.USER_AGENT)

    def test_service_injoignable_lisible(self):
        with mock.patch.object(ws.requests, 'get', side_effect=requests.ConnectionError("refusée")), \
                mock.patch.object(ws.time, 'sleep'):
            with self.assertRaisesRegex(ws.WeatherSourceError, "PVGIS TMY injoignable"):
                ws.fetch_pvgis_tmy(LAT, LON)

    def test_zone_non_couverte_lisible(self):
        response = mock.Mock(status_code=400)
        response.json.return_value = {'message': 'Location over the sea. Please, select another location'}
        with mock.patch.object(ws.requests, 'get', return_value=response):
            with self.assertRaisesRegex(ws.WeatherSourceError, "Location over the sea"):
                ws.fetch_pvgis_tmy(LAT, LON)

    def test_archive_refus_lisible(self):
        response = mock.Mock(status_code=400)
        response.json.return_value = {'error': True, 'reason': 'Parameter start_date is out of allowed range'}
        with mock.patch.object(ws.requests, 'get', return_value=response):
            with self.assertRaisesRegex(ws.WeatherSourceError, "out of allowed range"):
                ws.fetch_open_meteo_archive(LAT, LON, '2023-01-01', '2023-12-31')


class FetchParamsTest(SimpleTestCase):
    TODAY = date(2026, 10, 6)

    def test_sans_environnement(self):
        with self.assertRaisesRegex(ServiceError, "environnement"):
            wt.fetch_params(_study(georef_lat=None, georef_lon=None))

    def test_centre_du_repere_pas_point_moyen(self):
        params = wt.fetch_params(_study(georef_north_offset_deg=12.5))
        self.assertEqual((params['source'], params['lat'], params['lon'], params['north_offset_deg']),
                         (wt.SOURCE_TMY, LAT, LON, 12.5))

    def test_annee_reelle_bornes(self):
        def params(start, end):
            return wt.fetch_params(_study(), wt.SOURCE_ARCHIVE, start, end, today=self.TODAY)
        ok = params('2025-01-01', '2025-12-31')
        self.assertEqual((ok['start_date'], ok['end_date']), ('2025-01-01', '2025-12-31'))
        params('2024-01-01', '2024-12-31')   # 366 jours : accepté
        for start, end, motif in [
            ('2024-01-01', '2025-01-01', 'au plus'),
            ('2025-02-01', '2025-01-01', 'précède'),
            ('1939-12-31', '1940-01-31', '1940'),
            ('2026-09-01', '2026-10-01', 'retard'),
            ('01/01/2025', '2025-12-31', 'illisible'),
            (None, '2025-12-31', 'requise'),
        ]:
            with self.assertRaisesRegex(ServiceError, motif):
                params(start, end)

    def test_source_inconnue(self):
        with self.assertRaisesRegex(ServiceError, "Source inconnue"):
            wt.fetch_params(_study(), 'meteo-france')


class SetpointsTest(SimpleTestCase):

    def test_valides(self):
        self.assertEqual(wt.validate_setpoints(19, 26), (19.0, 26.0))
        self.assertEqual(wt.validate_setpoints('19,5', '27'), (19.5, 27.0))

    def test_refus(self):
        for heating, cooling, motif in [
            (26, 26, 'inférieure'), (27, 26, 'inférieure'), (4, 26, 'entre 5'), (19, 41, 'entre 15'),
            (None, 26, 'requise'), (True, 26, 'requise'), ('x', 26, 'illisible'),
            (float('nan'), 26, 'entre'), (19, float('inf'), 'entre'),
        ]:
            with self.assertRaisesRegex(ServiceError, motif):
                wt.validate_setpoints(heating, cooling)


class SummaryTest(SimpleTestCase):

    def test_jours_dates_par_hour_index(self):
        start = datetime(2001, 1, 1, tzinfo=wt.LOCAL_TZ)
        series = [{'t_ext': 2.0, 'sun_elevation': -5.0, 'e_dir': 0.0, 'e_dif': 0.0, 'hour_index': 1},
                  {'t_ext': 8.0, 'sun_elevation': 30.0, 'e_dir': 200.0, 'e_dif': 100.0, 'hour_index': 12},
                  # 2 janvier manquant : le jour suivant reste daté du 3.
                  {'t_ext': 4.0, 'sun_elevation': -1.0, 'e_dir': 0.0, 'e_dif': 0.0, 'hour_index': 50}]
        summary, daily = wt.summarize_series(series, start)
        self.assertEqual(daily['dates'], ['2001-01-01', '2001-01-03'])
        self.assertEqual((daily['t_min'], daily['t_mean'], daily['t_max']), ([2.0, 4.0], [5.0, 4.0], [8.0, 4.0]))
        self.assertEqual((summary['t_min_c'], summary['t_max_c'], summary['last_date']), (2.0, 8.0, '2001-01-03'))
        self.assertAlmostEqual(summary['ghi_kwh_m2'], 0.2, places=1)   # 200·sin 30° + 100 Wh


class _Handle:
    study_id = 1

    def __init__(self):
        self.steps = []

    def progress(self, pct, message=None):
        self.steps.append((pct, message))

    def ensure_study(self):
        pass


class RunFetchTest(SimpleTestCase):

    def _run(self, params, **patches):
        handle = _Handle()
        with mock.patch.object(wt, 'save_series') as save, \
                mock.patch.multiple(ws, **patches):
            wt.run_fetch(handle, params)
        return handle, save.call_args.args

    def test_annee_type(self):
        rows = _tmy_rows(datetime(2012, 1, 1, tzinfo=timezone.utc), 72)
        handle, (study_id, source, series, start, missing, info) = self._run(
            wt.fetch_params(_study()), fetch_pvgis_tmy=mock.Mock(return_value=_tmy(rows)))
        self.assertEqual((study_id, source, len(series), missing), (1, wt.SOURCE_TMY, 72, 0))
        self.assertEqual(start, datetime(wt.NOMINAL_YEAR, 1, 1, tzinfo=wt.LOCAL_TZ))
        self.assertEqual((info['radiation_db'], info['sun_offset_min'], info['nominal_year']),
                         ('PVGIS-SARAH2', 10.0, wt.NOMINAL_YEAR))
        self.assertEqual(info['point'], {'latitude': LAT, 'longitude': LON})
        self.assertEqual(info['warnings'], [])
        self.assertEqual(info['summary']['days'], 4)   # 72 h depuis 01:00 locale
        self.assertEqual(set(series[0]), {'t_ext', 'sun_azimuth', 'sun_elevation', 'e_dir', 'e_dif',
                                          'wind_m_s', 'hour_index'})
        self.assertEqual(handle.steps[-1][0], 90)

    def test_base_non_annoncee_signalee(self):
        rows = _tmy_rows(datetime(2012, 1, 1, tzinfo=timezone.utc), 24)
        _handle, args = self._run(wt.fetch_params(_study()),
                                  fetch_pvgis_tmy=mock.Mock(return_value=_tmy(rows, None)))
        info = args[5]
        self.assertTrue(info['radiation_db_presumed'])
        self.assertIn('présumée', info['warnings'][0])

    def test_annee_reelle(self):
        params = wt.fetch_params(_study(), wt.SOURCE_ARCHIVE, '2025-03-01', '2025-03-03',
                                 today=date(2026, 10, 6))
        data = _archive(datetime(2025, 3, 1, tzinfo=timezone.utc), 72, missing=range(10))
        _handle, (_sid, source, series, start, missing, info) = self._run(
            params, fetch_open_meteo_archive=mock.Mock(return_value=data))
        self.assertEqual((source, len(series), missing), (wt.SOURCE_ARCHIVE, 62, 10))
        self.assertEqual(start, datetime(2025, 3, 1, tzinfo=wt.LOCAL_TZ))
        self.assertEqual(info['requested'], {'start_date': '2025-03-01', 'end_date': '2025-03-03'})
        self.assertEqual(info['sun_offset_min'], ws.OPEN_METEO_SUN_OFFSET_MIN)
        self.assertIn('sautées', info['warnings'][0])

    def test_erreur_reseau_dans_le_message(self):
        with mock.patch.object(ws, 'fetch_pvgis_tmy',
                               side_effect=ws.WeatherSourceError("PVGIS TMY injoignable (timeout).")), \
                mock.patch.object(wt, 'save_series') as save:
            with self.assertRaisesRegex(ws.WeatherSourceError, "injoignable"):
                wt.run_fetch(_Handle(), wt.fetch_params(_study()))
        save.assert_not_called()


class FrameCheckTest(SimpleTestCase):
    INFO = {'point': {'latitude': LAT, 'longitude': LON}, 'north_offset_deg': 0.0}

    def test_meme_repere(self):
        check = wt.frame_check(_study(), self.INFO)
        self.assertEqual((check['matches'], check['distance_m'], check['reasons']), (True, 0.0, []))

    def test_cap_change(self):
        check = wt.frame_check(_study(georef_north_offset_deg=15.0), self.INFO)
        self.assertFalse(check['matches'])
        self.assertIn('cap', check['reasons'][0])

    def test_repere_deplace(self):
        check = wt.frame_check(_study(georef_lat=LAT + 0.02), self.INFO)
        self.assertFalse(check['matches'])
        self.assertIn('km', check['reasons'][0])

    def test_sans_meteo(self):
        self.assertEqual(wt.describe_weather(_study(), None)['has_series'], False)
