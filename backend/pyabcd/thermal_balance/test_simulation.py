"""Tests du lot 5 — extensions du solveur et calcul d'une étude. Sans base ni
réseau, lancés par `manage.py test`.

Solveur (`building_solver`) : vitrage protégé (`direct_factor`), murs mitoyens
adiabatiques, flux par triangle (leurs sommes redonnent les postes du bilan),
second membre vectorisé identique à l'ancienne boucle par triangle. Cœur
(`simulation`) : dates et saisons, heures manquantes, intégrales par trapèzes
(mêmes nombres que « Performances réelles »), entrées du solveur et plafonds,
ombrage, deux passes. Les 95 tests repris (`tests.py`) ne sont pas touchés :
chaque extension est neutre par défaut.
"""
import math
from datetime import datetime, timedelta, timezone
from unittest import mock

import numpy as np
from django.test import SimpleTestCase

from . import building_solver as bs
from . import geometry, shadow
from . import simulation as sim
from . import solver as wall_solver

INSULATED = [
    {'e': 0.02, 'lam': 0.87, 'rho': 1800.0, 'c': 1000.0, 'tau': 0.0, 'r': 0.4, 'alpha': 0.6},
    {'e': 0.08, 'lam': 0.035, 'rho': 25.0, 'c': 1030.0, 'tau': 0.0, 'r': 0.9, 'alpha': 0.1},
    {'e': 0.15, 'lam': 1.05, 'rho': 1400.0, 'c': 1000.0, 'tau': 0.0, 'r': 0.9, 'alpha': 0.1},
]
GLASS = [{'e': 0.004, 'lam': 1.0, 'rho': 2500.0, 'c': 750.0, 'tau': 0.87, 'r': 0.07, 'alpha': 0.06}]
TROMBE = [
    {'e': 0.01, 'lam': 1.0, 'rho': 2500.0, 'c': 750.0, 'tau': 0.9, 'r': 0.0, 'alpha': 0.1},
    {'e': 0.1, 'lam': 1.0, 'rho': 1400.0, 'c': 1000.0, 'tau': 0.0, 'r': 0.9, 'alpha': 0.1},
]
LIGHT_WALL = [{'e': 0.05, 'lam': 0.15, 'rho': 500.0, 'c': 1600.0, 'tau': 0.0, 'r': 0.3, 'alpha': 0.7}]

# Trois sommets par orientation : normale +Z, −Z, ou −Y (façade sud, azimut 180°).
_ORIENTED = {
    'up': lambda x, s: [[x, 0.0, 0.0], [x + s, 0.0, 0.0], [x, s, 0.0]],
    'down': lambda x, s: [[x, 0.0, 0.0], [x, s, 0.0], [x + s, 0.0, 0.0]],
    'south': lambda x, s: [[x, 0.0, 0.0], [x + s, 0.0, 0.0], [x, 0.0, s]],
}


def _envelope(specs, area=2.5):
    """Triangles disjoints, un par (orientation, champs propres au triangle)."""
    side = math.sqrt(2.0 * area)
    vertices, triangles = [], []
    for k, (orientation, fields) in enumerate(specs):
        base = len(vertices)
        vertices.extend(_ORIENTED[orientation](10.0 * k, side))
        triangles.append({'v': [base, base + 1, base + 2], 'paroi_model_id': 1, **fields})
    return {'vertices': vertices, 'triangles': geometry.compute_envelope_geometry(vertices, triangles)}


def _weather(hours, t_ext=None, az=180.0, el=30.0, e_dir=500.0, e_dif=80.0):
    return [
        {'t_ext': (5.0 + 3.0 * math.sin(h / 5.0)) if t_ext is None else t_ext,
         'sun_azimuth': az, 'sun_elevation': el, 'e_dir': e_dir, 'e_dif': e_dif}
        for h in range(hours)
    ]


def _free(c_air=500.0):
    return {'mode': 'free', 'h_i': 8.0, 'c_air_int': c_air}


def _run(envelope, layers, weather, interior, frames=None, sun_visibility=None, **extra):
    payload = {'dx_max': 0.01, 'h_e': 25.0, 'interior': interior, 't_init': 15.0, 'weather': weather, **extra}
    return bs.run_building_simulation(envelope, layers, sun_visibility, payload, paroi_frame_by_id=frames)


# ── Solveur : vitrage protégé (D3) ─────────────────────────────────────────────

class DirectFactorTest(SimpleTestCase):
    databases = []

    def test_facteur_nul_coupe_le_direct_et_garde_le_diffus(self):
        protected = _envelope([('up', {'direct_factor': 0.0})])
        plain = _envelope([('up', {})])
        r_protected = _run(protected, {1: GLASS}, _weather(20), _free())
        # Référence : même vitrage, sans facteur, sous un ciel sans direct.
        r_diffuse = _run(plain, {1: GLASS}, _weather(20, e_dir=0.0), _free())
        self.assertGreater(r_diffuse['balance']['solar_transmitted_kwh'], 0.0)
        self.assertAlmostEqual(r_protected['balance']['solar_transmitted_kwh'],
                               r_diffuse['balance']['solar_transmitted_kwh'], places=9)
        for a, b in zip(r_protected['t_air'], r_diffuse['t_air']):
            self.assertAlmostEqual(a, b, places=9)
        # Sans diffus, plus rien ne passe : le direct est bien nul.
        r_dark = _run(protected, {1: GLASS}, _weather(20, e_dif=0.0), _free())
        self.assertEqual(r_dark['balance']['solar_transmitted_kwh'], 0.0)

    def test_facteur_absent_vaut_un(self):
        r_one = _run(_envelope([('up', {'direct_factor': 1.0})]), {1: GLASS}, _weather(20), _free())
        r_none = _run(_envelope([('up', {})]), {1: GLASS}, _weather(20), _free())
        self.assertEqual(r_one['t_air'], r_none['t_air'])

    def test_facteur_partiel_proportionnel_au_direct(self):
        r_half = _run(_envelope([('up', {'direct_factor': 0.5})]), {1: GLASS}, _weather(20), _free())
        r_ref = _run(_envelope([('up', {})]), {1: GLASS}, _weather(20, e_dir=250.0), _free())
        for a, b in zip(r_half['t_air'], r_ref['t_air']):
            self.assertAlmostEqual(a, b, places=9)

    def test_reflechi_par_le_sol_inchange(self):
        # Soleil au nord d'une façade sud : aucun direct sur elle, mais le sol
        # lui renvoie le global horizontal, direct compris.
        weather = _weather(20, az=0.0)
        reflect = {'ground_reflect_factor': [0.2]}
        r_protected = _run(_envelope([('south', {'direct_factor': 0.0})]), {1: GLASS}, weather, _free(),
                           sun_visibility=reflect)
        r_plain = _run(_envelope([('south', {})]), {1: GLASS}, weather, _free(), sun_visibility=reflect)
        r_without = _run(_envelope([('south', {})]), {1: GLASS}, weather, _free())
        self.assertEqual(r_protected['t_air'], r_plain['t_air'])
        self.assertGreater(r_plain['balance']['solar_transmitted_kwh'],
                           r_without['balance']['solar_transmitted_kwh'] + 1e-6)

    def test_hors_bornes_refuse(self):
        with self.assertRaisesRegex(bs.BuildingSimulationError, 'direct_factor'):
            _run(_envelope([('up', {'direct_factor': 1.5})]), {1: GLASS}, _weather(3), _free())


# ── Solveur : murs mitoyens adiabatiques (D6) ──────────────────────────────────

class AdiabaticTest(SimpleTestCase):
    databases = []

    @staticmethod
    def _thermostat():
        return {'mode': 'thermostat', 'h_i': 8.0, 'c_air_int': 300_000.0, 't_min': 19.0, 't_max': 26.0}

    def test_un_mur_mitoyen_ne_change_pas_le_bilan(self):
        layers = {1: INSULATED}
        # Un cadre sur le modèle : le mitoyen, qui le porte aussi, doit l'ignorer.
        frames = {1: (2.0, 0.2)}
        weather = _weather(48, t_ext=0.0)
        # Plancher seul : ni direct (normale vers le bas) ni diffus (ciel invisible).
        alone = _envelope([('down', {})])
        # Le même, plus un triangle mitoyen en plein soleil.
        with_party = _envelope([('down', {}), ('up', {'boundary': 'adiabatic'})])
        r_alone = _run(alone, layers, weather, self._thermostat(), frames=frames, t_init=19.0)
        r_party = _run(with_party, layers, weather, self._thermostat(), frames=frames, t_init=19.0)

        self.assertGreater(r_alone['heating_kwh'], 0.0)
        self.assertAlmostEqual(r_party['heating_kwh'], r_alone['heating_kwh'],
                               delta=1e-6 * r_alone['heating_kwh'])
        for key in ('envelope_kwh', 'solar_transmitted_kwh', 'frames_kwh', 'hvac_kwh', 'closure_error_kwh'):
            with self.subTest(post=key):
                self.assertAlmostEqual(r_party['balance'][key], r_alone['balance'][key],
                                       delta=1e-6 * abs(r_alone['balance'][key]) + 1e-9)
        # Sa paroi n'a échangé avec rien : elle est restée à la consigne.
        self.assertAlmostEqual(r_party['final_exterior_surface_temp'][1], 19.0, places=6)
        self.assertAlmostEqual(r_party['final_interior_surface_temp'][1], 19.0, places=6)

        # Sans la marque, le même triangle change le bilan.
        exposed = _envelope([('down', {}), ('up', {})])
        r_exposed = _run(exposed, layers, weather, self._thermostat(), frames=frames, t_init=19.0)
        self.assertGreater(abs(r_exposed['heating_kwh'] - r_alone['heating_kwh']), 0.1)

    def test_aucun_triangle_adiabatique_sans_marque(self):
        # Le solveur ne lit pas les noms de groupe : « mur_2_mitoyen » sans
        # `boundary` reste une façade.
        named = _envelope([('down', {}), ('up', {'group': 'mur_2_mitoyen'})])
        plain = _envelope([('down', {}), ('up', {})])
        weather = _weather(24, t_ext=0.0)
        r_named = _run(named, {1: INSULATED}, weather, self._thermostat(), t_init=19.0)
        r_plain = _run(plain, {1: INSULATED}, weather, self._thermostat(), t_init=19.0)
        self.assertEqual(r_named['heating_kwh'], r_plain['heating_kwh'])


# ── Solveur : flux par triangle (§ 6.3) ────────────────────────────────────────

def _day_weather(hours, season_of_hour):
    out = []
    for h in range(hours):
        hod = h % 24
        sun = 6 < hod < 18
        out.append({
            't_ext': 4.0 + 6.0 * math.sin(h / 4.0),
            'sun_azimuth': 90.0 + 15.0 * (hod - 6),
            'sun_elevation': 40.0 * math.sin(math.pi * (hod - 6) / 12.0) if sun else -5.0,
            'e_dir': 600.0 if sun else 0.0,
            'e_dif': 90.0 if sun else 0.0,
            'season': season_of_hour(h),
        })
    return out


class TriangleFluxTest(SimpleTestCase):
    databases = []

    ENVELOPE_SPECS = [('up', {'paroi_model_id': 2}), ('south', {}), ('down', {'boundary': 'ground'})]
    LAYERS = {1: INSULATED, 2: GLASS}
    FRAMES = {2: (1.8, 0.25)}
    INTERIOR = {'mode': 'thermostat', 'h_i_auto': True, 'c_air_int': 200_000.0, 't_min': 19.0, 't_max': 24.0,
                'debit_vent_m3h': 50.0, 'apports_internes_w': 150.0}

    def _run(self, weather, **extra):
        return _run(_envelope(self.ENVELOPE_SPECS), self.LAYERS, weather, dict(self.INTERIOR),
                    frames=self.FRAMES, t_init=19.0, t_ground=12.0, **extra)

    def test_la_somme_des_triangles_redonne_les_postes_du_bilan(self):
        weather = _day_weather(48, lambda h: 'winter' if h < 24 else ('summer' if h < 40 else None))
        result = self._run(weather, triangle_flux=True)
        tf, balance = result['triangle_flux'], result['balance']
        for post in ('envelope_kwh', 'solar_transmitted_kwh', 'frames_kwh'):
            with self.subTest(post=post):
                self.assertEqual(len(tf[post]), 3)
                self.assertAlmostEqual(sum(tf[post]), balance[post], delta=1e-9 * max(1.0, abs(balance[post])))
        # Les trois postes sont réellement exercés.
        self.assertNotEqual(balance['solar_transmitted_kwh'], 0.0)
        self.assertNotEqual(balance['frames_kwh'], 0.0)
        # Les heures sans saison ne comptent nulle part.
        self.assertEqual(set(tf['seasons']), {'winter', 'summer'})
        self.assertEqual(tf['seasons']['winter']['hours'], 24)
        self.assertEqual(tf['seasons']['summer']['hours'], 16)

    def test_entrant_moins_sortant_egale_le_net_des_trois_postes(self):
        result = self._run(_day_weather(48, lambda h: 'toute'), triangle_flux=True)
        tf = result['triangle_flux']
        season = tf['seasons']['toute']
        for i in range(3):
            with self.subTest(triangle=i):
                net = tf['envelope_kwh'][i] + tf['solar_transmitted_kwh'][i] + tf['frames_kwh'][i]
                self.assertAlmostEqual(season['in_kwh'][i] - season['out_kwh'][i], net,
                                       delta=1e-9 * max(1.0, abs(net)))
                self.assertGreaterEqual(min(season['in_kwh'][i], season['out_kwh'][i]), 0.0)

    def test_absent_sans_demande(self):
        result = self._run(_day_weather(6, lambda h: 'winter'))
        self.assertNotIn('triangle_flux', result)


# ── Solveur : second membre vectorisé ≡ ancienne boucle par triangle ──────────

def _former_assemble_F_hour(systems, areas, offsets, n_dof, triangles_geom, h_e_vec, point, sky_view_factor,
                            sun_visibility_grid, air_idx, t_ground, frame_g, fs_dir, fs_dif, volet_closed,
                            ground_reflect_factor):
    """Assemblage d'avant le lot 5 — une boucle Python par triangle —, recopié
    de building_solver tel que le lot 0 l'avait repris. Oracle de la
    vectorisation : ce qui change est la manière de calculer, pas le calcul."""
    F = np.zeros(n_dof)
    solar_interior_w = 0.0
    frame_source_w = 0.0
    t_ext = point['t_ext']
    sun_el, sun_az = point['sun_elevation'], point['sun_azimuth']
    e_dir, e_dif = point['e_dir'], point['e_dif']
    sun_up = sun_el > 0.0
    direction = shadow.sun_direction(sun_az, sun_el) if sun_up else None
    ghi = (e_dir * math.sin(math.radians(sun_el)) if sun_up else 0.0) + e_dif
    for i, (mesh, _K, _C, layers) in enumerate(systems):
        off, n, area, geom = offsets[i], mesh['n_wall_nodes'], areas[i], triangles_geom[i]
        if sky_view_factor is not None:
            f_ciel = sky_view_factor[i]
        else:
            f_ciel = (1.0 + math.cos(math.radians(geom['tilt_deg']))) / 2.0
        cos_ti = 0.0
        if sun_up:
            cos_ti = max(float(np.dot(geom['normal'], direction)), 0.0)
            if cos_ti > 0.0 and sun_visibility_grid is not None:
                cos_ti *= shadow.lookup_visibility(sun_visibility_grid, i, sun_az, sun_el)
        if volet_closed:
            e_dir_i, e_dif_i = e_dir * fs_dir[i], e_dif * fs_dif[i]
        else:
            e_dir_i, e_dif_i = e_dir, e_dif
        e_glo = e_dir_i * cos_ti + e_dif_i * f_ciel
        if ground_reflect_factor is not None and ground_reflect_factor[i]:
            e_glo += ground_reflect_factor[i] * ghi * (fs_dif[i] if volet_closed else 1.0)
        t_boundary = t_ground if (geom.get('boundary') == 'ground' and t_ground is not None) else t_ext
        f_local = np.zeros(n)
        f_local[0] += h_e_vec[i] * t_boundary
        for kind, ref, value in wall_solver._propagate_solar(layers, e_glo, mesh):
            if kind == 'surface':
                f_local[ref] += value
            elif kind == 'interior':
                F[air_idx] += value * area
                solar_interior_w += value * area
            else:
                s0, s1 = mesh['layer_start_node'][ref], mesh['layer_end_node'][ref]
                s_vol = value / layers[ref]['e']
                for el_ in range(s0, s1):
                    contrib = s_vol * mesh['element_length'][el_] / 2.0
                    f_local[el_] += contrib
                    f_local[el_ + 1] += contrib
        F[off:off + n] += f_local * area
        if frame_g[i]:
            F[air_idx] += frame_g[i] * t_boundary
            frame_source_w += frame_g[i] * t_boundary
    return F, solar_interior_w, frame_source_w


class VectorizedAssemblyTest(SimpleTestCase):
    databases = []

    def test_meme_second_membre_que_l_ancienne_boucle(self):
        envelope = _envelope([
            ('up', {'paroi_model_id': 1, 'shading_profile_id': 'volet-roulant'}),
            ('south', {'paroi_model_id': 2, 'shading_profile_id': 'store-exterieur'}),
            ('up', {'paroi_model_id': 3}),
            ('down', {'paroi_model_id': 1, 'boundary': 'ground'}),
            ('south', {'paroi_model_id': 2}),
        ])
        triangles = envelope['triangles']
        layers = {1: INSULATED, 2: GLASS, 3: TROMBE}
        systems = bs._build_triangle_systems(triangles, layers, 0.01)
        areas = [t['area'] * (0.8 if t['paroi_model_id'] == 2 else 1.0) for t in triangles]
        frame_g = [0.5 if t['paroi_model_id'] == 2 else 0.0 for t in triangles]
        _K, _C, offsets, air_idx, n_dof = bs._assemble_global_kc(systems, areas, [8.0] * 5, frame_g=frame_g)
        azimuths = [float(a) for a in range(0, 360, 15)]
        elevations = [float(e) for e in range(0, 91, 15)]
        grid = {
            'azimuths_deg': azimuths,
            'elevations_deg': elevations,
            # 0, 0,5 ou 1 selon la case : de l'ombre, de la végétation, du soleil.
            'per_triangle': [[[((i + ai + ei) % 3) / 2.0 for ei in range(len(elevations))]
                              for ai in range(len(azimuths))] for i in range(5)],
        }
        sky = [0.9, 0.45, 0.8, 0.0, 0.3]
        reflect = [0.0, 0.1, 0.05, 0.0, 0.12]
        fs_dir = [0.0, 0.15, 1.0, 1.0, 1.0]
        fs_dif = [0.0, 0.4, 1.0, 1.0, 1.0]
        h_e_vec = [1.0 / (1.0 / 25.0 + 0.2), 1.0 / (1.0 / 25.0 + 0.08), 25.0, 2.0, 25.0]
        arrays = bs._triangle_arrays(
            systems, offsets, areas, triangles, n_dof, sky,
            is_ground=[t.get('boundary') == 'ground' for t in triangles], frame_g=frame_g,
            shading_fs_dir=fs_dir, shading_fs_dif=fs_dif, ground_reflect_factor=reflect,
            sun_visibility_grid=grid,
        )
        points = [
            {'t_ext': 8.0, 'sun_azimuth': 170.0, 'sun_elevation': 35.0, 'e_dir': 600.0, 'e_dif': 90.0},
            {'t_ext': 3.0, 'sun_azimuth': 250.0, 'sun_elevation': 10.0, 'e_dir': 200.0, 'e_dif': 40.0},
            {'t_ext': 21.0, 'sun_azimuth': 352.0, 'sun_elevation': 62.0, 'e_dir': 800.0, 'e_dif': 120.0},
            {'t_ext': -2.0, 'sun_azimuth': 0.0, 'sun_elevation': -5.0, 'e_dir': 0.0, 'e_dif': 0.0},
        ]
        for point in points:
            for closed in (False, True):
                with self.subTest(azimuth=point['sun_azimuth'], closed=closed):
                    diagnostics = {}
                    F_new = bs._assemble_F_hour(arrays, n_dof, air_idx, np.asarray(h_e_vec), point,
                                                t_ground=12.0, volet_closed=closed, diagnostics=diagnostics)
                    F_old, solar_old, frame_old = _former_assemble_F_hour(
                        systems, areas, offsets, n_dof, triangles, h_e_vec, point, sky, grid, air_idx,
                        12.0, frame_g, fs_dir, fs_dif, closed, reflect,
                    )
                    np.testing.assert_allclose(F_new, F_old, rtol=1e-12, atol=1e-9)
                    self.assertAlmostEqual(diagnostics['solar_interior_w'], solar_old, places=9)
                    self.assertAlmostEqual(diagnostics['frame_source_w'], frame_old, places=9)
                    self.assertAlmostEqual(float(np.sum(diagnostics['solar_tri_w'])), solar_old, places=9)


# ── Cœur : dates et saisons (D5) ───────────────────────────────────────────────

def _point(hour_index, **fields):
    point = {'t_ext': 10.0, 'sun_azimuth': 180.0, 'sun_elevation': 20.0, 'e_dir': 100.0, 'e_dif': 50.0,
             'wind_m_s': 3.0, 'hour_index': hour_index}
    point.update(fields)
    return point


class SeasonTest(SimpleTestCase):
    databases = []

    def test_premier_janvier_lu_en_utc_reste_en_hiver(self):
        # Minuit heure normale du 1ᵉʳ janvier 2001, tel que la base le rend.
        start = sim.local_start(datetime(2000, 12, 31, 23, 0, tzinfo=timezone.utc))
        self.assertEqual(start, datetime(2001, 1, 1, 0, 0))
        self.assertEqual(sim.season_of(start), sim.SEASON_WINTER)

    def test_bornes_incluses(self):
        cases = [
            ((4, 30, 23), 'winter'), ((5, 1, 0), None), ((5, 31, 23), None), ((6, 1, 0), 'summer'),
            ((9, 30, 23), 'summer'), ((10, 1, 0), 'winter'), ((12, 31, 23), 'winter'), ((1, 1, 0), 'winter'),
        ]
        for (month, day, hour), expected in cases:
            with self.subTest(month=month, day=day):
                self.assertEqual(sim.season_of(datetime(2001, month, day, hour)), expected)

    def test_29_fevrier_d_une_annee_type_bissextile(self):
        start = sim.local_start(datetime(2000, 1, 1))
        moment = start + timedelta(hours=(31 + 28) * 24)
        self.assertEqual((moment.month, moment.day), (2, 29))
        self.assertEqual(sim.season_of(moment), sim.SEASON_WINTER)

    def test_saison_tiree_de_hour_index_et_non_du_rang(self):
        points, report = sim.prepare_series([_point(h) for h in (22, 23, 24, 25)], datetime(2001, 5, 31))
        self.assertEqual([p['season'] for p in points], [None, None, 'summer', 'summer'])
        self.assertEqual(report['season_hours'], {'winter': 0, 'summer': 2})
        self.assertEqual(report['first'], '2001-05-31T22:00:00')

    def test_saisons_parametrables(self):
        seasons = {'froid': ((12, 1), (2, 28)), 'chaud': ((7, 1), (8, 31))}
        points, report = sim.prepare_series([_point(h) for h in range(3)], datetime(2001, 7, 15),
                                            seasons=seasons)
        self.assertEqual({p['season'] for p in points}, {'chaud'})
        self.assertEqual(report['season_hours'], {'froid': 0, 'chaud': 3})

    def test_saisons_qui_se_recouvrent_refusees(self):
        with self.assertRaisesRegex(sim.SimulationError, 'se recouvrent'):
            sim.validate_seasons({'a': ((1, 1), (6, 30)), 'b': ((6, 1), (12, 31))})

    def test_date_impossible_refusee(self):
        with self.assertRaisesRegex(sim.SimulationError, 'illisibles'):
            sim.validate_seasons({'a': ((2, 30), (3, 1))})


# ── Cœur : heures manquantes ───────────────────────────────────────────────────

class MissingHoursTest(SimpleTestCase):
    databases = []

    def test_une_heure_manquante_est_comblee_et_comptee(self):
        series = [
            _point(0),
            _point(1, t_ext=10.0, sun_azimuth=350.0, e_dir=100.0),
            _point(3, t_ext=14.0, sun_azimuth=10.0, e_dir=300.0),
            _point(4),
        ]
        points, report = sim.prepare_series(series, datetime(2001, 1, 1), max_filled_ratio=1.0)
        self.assertEqual([p['hour_index'] for p in points], [0, 1, 2, 3, 4])
        filled = points[2]
        self.assertTrue(filled['filled'])
        self.assertAlmostEqual(filled['t_ext'], 12.0)
        self.assertAlmostEqual(filled['e_dir'], 200.0)
        # Par le plus court chemin : 350° → 10° passe par 0°, pas par 180°.
        self.assertAlmostEqual(math.cos(math.radians(filled['sun_azimuth'])), 1.0, places=9)
        self.assertEqual(report['filled_hours'], 1)
        self.assertEqual(report['gaps'], [{'start': '2001-01-01T02:00:00', 'hours': 1}])
        self.assertEqual((report['hours_read'], report['hours']), (4, 5))

    def test_trou_trop_long_refuse_avec_sa_date(self):
        with self.assertRaisesRegex(sim.SimulationError,
                                    '4 heures consécutives sans donnée à partir du 01/01/2001 à 01 h'):
            sim.prepare_series([_point(0), _point(5)], datetime(2001, 1, 1), max_filled_ratio=1.0)

    def test_trop_d_heures_comblees_refuse(self):
        series = [_point(h) for h in range(102) if h not in (30, 60)]
        with self.assertRaisesRegex(sim.SimulationError, '2 heures sans donnée sur 102'):
            sim.prepare_series(series, datetime(2001, 1, 1))

    def test_une_heure_sur_cent_passe(self):
        series = [_point(h) for h in range(101) if h != 50]
        points, report = sim.prepare_series(series, datetime(2001, 1, 1))
        self.assertEqual((len(points), report['filled_hours']), (101, 1))

    def test_les_bords_ne_sont_pas_combles(self):
        points, report = sim.prepare_series([_point(h) for h in range(5, 10)], datetime(2001, 1, 1))
        self.assertEqual(report['filled_hours'], 0)
        self.assertEqual(report['first'], '2001-01-01T05:00:00')
        self.assertEqual(len(points), 5)

    def test_serie_non_chronologique_refusee(self):
        with self.assertRaisesRegex(sim.SimulationError, 'non chronologique'):
            sim.prepare_series([_point(3), _point(3)], datetime(2001, 1, 1))

    def test_point_sans_hour_index_refuse(self):
        point = _point(0)
        del point['hour_index']
        with self.assertRaisesRegex(sim.SimulationError, 'hour_index'):
            sim.prepare_series([point], datetime(2001, 1, 1))

    def test_serie_vide_ou_sans_date_refusee(self):
        with self.assertRaisesRegex(sim.SimulationError, 'Aucune série'):
            sim.prepare_series([], datetime(2001, 1, 1))
        with self.assertRaisesRegex(sim.SimulationError, 'Date de début'):
            sim.prepare_series([_point(0)], None)


# ── Cœur : intégrales de température (§ 6.2) ───────────────────────────────────

def _moments(n, start=datetime(2001, 7, 1)):
    return [start + timedelta(hours=h) for h in range(n)]


class DegreeHoursTest(SimpleTestCase):
    databases = []

    def test_trapezes_avec_franchissement(self):
        # (25 → 27) : triangle de 1 °C sur une demi-heure = 0,25 ;
        # (27 → 29) : trapèze de hauteur moyenne 2 °C sur une heure = 2.
        # La somme horaire du § 6.2 aurait donné 1 + 3 = 4.
        result = sim.degree_hours(_moments(3), [25.0, 27.0, 29.0], 26.0)
        self.assertAlmostEqual(result['total_ch'], 2.25)

    def test_au_dessus_et_en_dessous_partout(self):
        self.assertAlmostEqual(sim.degree_hours(_moments(3), [30.0] * 3, 26.0)['total_ch'], 8.0)
        self.assertEqual(sim.degree_hours(_moments(3), [20.0] * 3, 26.0)['total_ch'], 0.0)

    def test_mois_et_saison_du_premier_point(self):
        moments = [datetime(2001, 6, 30, 23), datetime(2001, 7, 1, 0), datetime(2001, 7, 1, 1)]
        result = sim.degree_hours(moments, [30.0] * 3, 26.0, ['summer'] * 3)
        self.assertEqual(result['monthly'], {'2001-06': 4.0, '2001-07': 4.0})
        self.assertEqual(result['by_season'], {'summer': 8.0})

    def test_memes_nombres_que_performances_reelles(self):
        # Import différé : rien de pyabcd.api au chargement des modules du bilan.
        from ..api.v1.endpoints.real_performances.rp_degree_hours import _compute_degree_hours
        temps = [24.0 + 5.0 * math.sin(h / 3.0) for h in range(72)]
        moments = _moments(72)
        ours = sim.degree_hours(moments, temps, 26.0)
        theirs = _compute_degree_hours(list(zip(moments, temps)), 26.0, 'cooling')
        self.assertEqual(ours['total_ch'], theirs['total_dh'])
        self.assertEqual(ours['monthly'], theirs['monthly'])


# ── Cœur : entrées du solveur, plafonds ────────────────────────────────────────

def _box(mitoyen=True):
    """Boîte de 6 × 5 × 3 m fermée (normales sortantes), au format de
    ThermalBuilding.envelope : un mur mitoyen à l'est, plancher sur terre-plein."""
    length, width, height = 6.0, 5.0, 3.0
    vertices = [[0, 0, 0], [length, 0, 0], [length, width, 0], [0, width, 0],
                [0, 0, height], [length, 0, height], [length, width, height], [0, width, height]]
    east = 'mur_2_mitoyen' if mitoyen else 'mur_2'
    faces = [
        ('sol', [0, 2, 1]), ('sol', [0, 3, 2]),
        ('toiture_plate', [4, 5, 6]), ('toiture_plate', [4, 6, 7]),
        ('mur_1', [0, 1, 5]), ('mur_1', [0, 5, 4]),
        (east, [1, 2, 6]), (east, [1, 6, 5]),
        ('mur_3', [2, 3, 7]), ('mur_3', [2, 7, 6]),
        ('mur_4', [3, 0, 4]), ('mur_4', [3, 4, 7]),
    ]
    triangles = [
        {'v': v, 'group': group, 'paroi_model_id': 1, 'shading_profile_id': None,
         'boundary': 'ground' if group == 'sol' else 'exterior_air'}
        for group, v in faces
    ]
    volume = length * width * height
    interior = {
        'volume_m3': volume, 'debit_vent_m3h': 0.6 * volume, 'eta_recup_vent': 0.0,
        'c_air_int': 1200.0 * volume, 'reference_area_m2': 30.0, 'reference_area_estimated': True,
        'storeys_estimated': 1, 'apports_internes_w': 300.0,
    }
    return {'vertices': vertices, 'triangles': triangles, 'interior': interior}


CATALOGUE = {1: {'name': 'Mur léger', 'layers': LIGHT_WALL, 'is_glazing': False,
                 'frame_u': None, 'frame_fraction': None}}


class SolverInputsTest(SimpleTestCase):
    databases = []

    def test_mitoyens_adiabatiques_et_geometrie_recalculee(self):
        stored = _box()
        inputs = sim.solver_inputs(stored, CATALOGUE)
        triangles = inputs['envelope']['triangles']
        self.assertEqual(inputs['adiabatic'], [6, 7])
        self.assertEqual([t['boundary'] for t in triangles[6:8]], ['adiabatic', 'adiabatic'])
        self.assertEqual(triangles[0]['boundary'], 'ground')
        self.assertEqual(triangles[2]['boundary'], 'exterior_air')
        self.assertAlmostEqual(inputs['adiabatic_area_m2'], 15.0)
        self.assertAlmostEqual(sum(t['area'] for t in triangles), 2 * (30.0 + 18.0 + 15.0))
        self.assertAlmostEqual(triangles[2]['tilt_deg'], 0.0)
        # 0,05 m à 0,02 m de maille : 3 éléments, 4 nœuds par triangle.
        self.assertEqual(inputs['n_nodes'], 12 * 4)
        # L'enveloppe enregistrée n'est pas touchée.
        self.assertEqual(stored['triangles'][6]['boundary'], 'exterior_air')
        self.assertNotIn('area', stored['triangles'][0])

    def test_paroi_sans_modele_refusee_avec_son_groupe(self):
        envelope = _box()
        envelope['triangles'][4]['paroi_model_id'] = None
        with self.assertRaisesRegex(sim.SimulationError, 'mur_1'):
            sim.solver_inputs(envelope, CATALOGUE)

    def test_modele_inconnu_refuse(self):
        envelope = _box()
        envelope['triangles'][4]['paroi_model_id'] = 99
        with self.assertRaisesRegex(sim.SimulationError, '99'):
            sim.solver_inputs(envelope, CATALOGUE)

    def test_plafond_de_triangles(self):
        with self.assertRaisesRegex(sim.SimulationError, 'compte 12 triangles.*plafonné à 10'):
            sim.solver_inputs(_box(), CATALOGUE, max_triangles=10)

    def test_plafond_de_noeuds_sans_parler_de_dx_max(self):
        with mock.patch.object(bs, 'MAX_TOTAL_DOF', 40):
            with self.assertRaisesRegex(sim.SimulationError, '48 nœuds') as caught:
                sim.solver_inputs(_box(), CATALOGUE)
        self.assertNotIn('dx_max', str(caught.exception))

    def test_cadres_du_catalogue(self):
        catalogue = {**CATALOGUE, 2: {'name': 'Fenêtre', 'layers': GLASS, 'is_glazing': True,
                                      'frame_u': 1.5, 'frame_fraction': 0.2}}
        envelope = _box()
        for tri in envelope['triangles'][2:4]:
            tri['paroi_model_id'] = 2
        inputs = sim.solver_inputs(envelope, catalogue)
        self.assertEqual(inputs['paroi_frame_by_id'], {2: (1.5, 0.2)})
        self.assertEqual(set(inputs['paroi_layers_by_id']), {1, 2})

    def test_batiment_non_configure(self):
        with self.assertRaisesRegex(sim.SimulationError, 'Bâtiment'):
            sim.solver_inputs({}, CATALOGUE)

    def test_objets_terrain(self):
        objects = [{'id': 1, 'kind': 'building'}, {'id': 7, 'kind': 'terrain'}, {'id': 9, 'kind': 'vegetation'}]
        self.assertEqual(sim.terrain_object_ids(objects), [7])


# ── Cœur : les deux passes (D4) ────────────────────────────────────────────────

# Minuit heure normale, tels que la base les rend (UTC).
SUMMER_START = datetime(2001, 6, 30, 23, 0, tzinfo=timezone.utc)   # 1ᵉʳ juillet
WINTER_START = datetime(2000, 12, 31, 23, 0, tzinfo=timezone.utc)  # 1ᵉʳ janvier


def _series(hours, t_mean, t_amplitude, e_dir, el_max):
    series = []
    for h in range(hours):
        hod = h % 24
        el = el_max * math.sin(math.pi * (hod - 6) / 12.0) if 6 < hod < 18 else -10.0
        series.append({
            't_ext': t_mean + t_amplitude * math.sin(2.0 * math.pi * (hod - 9) / 24.0),
            'sun_azimuth': (90.0 + 15.0 * (hod - 6)) % 360.0,
            'sun_elevation': el,
            'e_dir': e_dir if el > 0 else 0.0,
            'e_dif': 120.0 if el > 0 else 0.0,
            'wind_m_s': 2.0,
            'hour_index': h,
        })
    return series


def _summer(hours=72):
    return _series(hours, 30.0, 6.0, 700.0, 60.0)


def _winter(hours=48):
    return _series(hours, 2.0, 4.0, 300.0, 18.0)


class RunStudyTest(SimpleTestCase):
    databases = []

    def test_ete_besoins_en_passe_a_integrales_en_passe_b(self):
        stages = []
        result = sim.run_study(_box(), CATALOGUE, _summer(), SUMMER_START, 19.0, 26.0,
                               progress_cb=lambda stage, fraction: stages.append((stage, fraction)))
        ind = result['indicators']
        self.assertGreater(ind['cooling_kwh'], 0.0)
        # Passe A : le froid tient la consigne ; passe B : l'été évolue librement.
        self.assertLessEqual(ind['t_air_max_a_c'], 26.0 + 1e-6)
        self.assertGreater(ind['t_air_max_b_c'], 26.0)
        self.assertGreaterEqual(ind['balance_b']['hvac_kwh'], 0.0)
        d26 = ind['degree_hours']['26']
        d28 = ind['degree_hours']['28']
        self.assertGreater(d26['total_ch'], 0.0)
        self.assertLessEqual(d28['total_ch'], d26['total_ch'])
        self.assertEqual(set(d26['by_season']), {'summer'})
        self.assertAlmostEqual(ind['cooling_kwh_m2'], ind['cooling_kwh'] / 30.0, places=1)

        tf = result['triangle_flux']
        self.assertEqual(tf['adiabatic'], [6, 7])
        self.assertEqual(tf['summer_in_kwh_m2'][6:8], [0.0, 0.0])
        self.assertGreater(tf['summer_in_kwh_m2'][2], 0.0)   # toiture au soleil
        self.assertEqual((tf['summer_hours'], tf['winter_hours']), (72, 0))
        self.assertEqual(len(tf['area_m2']), 12)

        self.assertTrue(any('« hiver »' in w for w in result['warnings']))
        self.assertTrue(any('sans ombrage' in w for w in result['warnings']))
        params = result['params']
        self.assertEqual(params['t_init_c'], 19.0)
        self.assertEqual((params['h_e_w_m2k'], params['dx_max_m']), (22.0, 0.02))
        # Lot 11 : le forfait sol a disparu, la colonne et le couplage ISO
        # sont dans params['ground'] — grille du graphique comprise.
        g = params['ground']
        self.assertEqual(g['coupling'], 'terre_plein')
        self.assertEqual(g['soil'], 'inconnu')
        self.assertTrue(g['converged'])
        self.assertIsNotNone(g['slab'])
        self.assertAlmostEqual(g['slab']['exposed_perimeter_m'], 17.0)
        self.assertGreater(g['slab']['r_ground_m2k_w'], 0.5)
        self.assertEqual(g['daily']['days'], 3)
        self.assertEqual(len(g['daily']['t_c']), len(g['daily']['depths_m']))
        self.assertEqual(params['adiabatic_triangles'], 2)
        self.assertEqual(len(result['series']['t_air_b']), 72)
        self.assertEqual({s for s, _f in stages}, {'ground', 'pass_a', 'pass_b'})
        self.assertEqual(stages[-1], ('pass_b', 1.0))

    def test_hiver_les_deux_passes_concordent(self):
        result = sim.run_study(_box(), CATALOGUE, _winter(), WINTER_START, 19.0, 26.0)
        ind = result['indicators']
        self.assertGreater(ind['heating_kwh'], 0.0)
        self.assertEqual(ind['cooling_kwh'], 0.0)
        # Le froid ne se déclenche jamais : la passe B refait la passe A.
        self.assertAlmostEqual(ind['heating_kwh_b'], ind['heating_kwh'], places=6)
        self.assertEqual(ind['degree_hours']['26']['total_ch'], 0.0)
        tf = result['triangle_flux']
        self.assertGreater(tf['winter_out_kwh_m2'][4], 0.0)
        self.assertEqual(tf['winter_out_kwh_m2'][6], 0.0)
        self.assertEqual((tf['winter_hours'], tf['summer_hours']), (48, 0))

    def test_heure_comblee_dite(self):
        series = [p for p in _winter(240) if p['hour_index'] != 100]
        result = sim.run_study(_box(), CATALOGUE, series, WINTER_START, 19.0, 26.0)
        self.assertEqual(result['params']['series']['filled_hours'], 1)
        self.assertTrue(any('comblée' in w for w in result['warnings']))

    def test_consignes_controlees(self):
        with self.assertRaisesRegex(sim.SimulationError, 'inférieure'):
            sim.run_study(_box(), CATALOGUE, _winter(3), WINTER_START, 21.0, 20.0)
        with self.assertRaisesRegex(sim.SimulationError, 'requises'):
            sim.run_study(_box(), CATALOGUE, _winter(3), WINTER_START, None, 26.0)

    def test_ombrage_perime_refuse(self):
        stale = {'azimuths_deg': [0.0], 'elevations_deg': [0.0], 'per_triangle': [[[1]]] * 3}
        with self.assertRaisesRegex(sim.SimulationError, 'périmé'):
            sim.run_study(_box(), CATALOGUE, _winter(3), WINTER_START, 19.0, 26.0, sun_visibility=stale)

    def test_ombrage_calcule_sur_l_enveloppe_preparee(self):
        inputs = sim.solver_inputs(_box(), CATALOGUE)
        shading = sim.compute_shading(inputs['envelope'])
        self.assertEqual(len(shading['per_triangle']), 12)
        self.assertEqual(len(shading['sky_view_factor']), 12)
        self.assertNotIn('ground_reflect_factor', shading)
        result = sim.run_study(_box(), CATALOGUE, _summer(24), SUMMER_START, 19.0, 26.0, sun_visibility=shading)
        self.assertTrue(result['params']['shading'])
        self.assertFalse(any('sans ombrage' in w for w in result['warnings']))


# ── Cœur : le sol (lot 11) ─────────────────────────────────────────────────────

class GroundIntegrationTest(SimpleTestCase):
    databases = []

    def _buried_box(self, depth):
        env = _box()
        env['ground'] = {'soil_type': 'inconnu', 'coupling': 'terre_plein', 'buried_depth_m': depth}
        return env

    def test_solver_inputs_marque_la_bande_enterree(self):
        inputs = sim.solver_inputs(self._buried_box(2.0), CATALOGUE)
        triangles = inputs['envelope']['triangles']
        # Murs exposés : mur_1, mur_3, mur_4 (le mitoyen ne s'enterre pas).
        # Chaque mur est deux triangles : [0,1,5] (centre z = 1 m) et
        # [0,5,4] (centre z = 2 m) — seul le premier passe sous la cote.
        self.assertEqual(inputs['buried'], [4, 8, 10])
        for i in inputs['buried']:
            self.assertEqual(triangles[i]['boundary'], 'ground')
            self.assertAlmostEqual(triangles[i]['ground_depth_m'], 1.0, places=3)
        self.assertEqual([t['boundary'] for t in triangles[6:8]], ['adiabatic', 'adiabatic'])
        # Triangles bas de mur_1 (9 m²), mur_3 (9 m²) et mur_4 (7,5 m²).
        self.assertAlmostEqual(inputs['buried_area_m2'], 25.5, places=1)

    def test_run_study_enterre(self):
        result = sim.run_study(self._buried_box(1.5), CATALOGUE, _winter(48), WINTER_START, 19.0, 26.0)
        g = result['params']['ground']
        self.assertEqual(g['buried_triangles'], 3)
        self.assertGreater(g['buried_area_m2'], 0.0)
        self.assertGreater(result['indicators']['heating_kwh'], 0.0)
        # Un triangle enterré ne reçoit aucun rayonnement : la part solaire de
        # son flux est nulle, et le solveur rend des flux finis partout.
        summer = sim.run_study(self._buried_box(1.5), CATALOGUE, _summer(72), SUMMER_START, 19.0, 26.0)
        self.assertEqual(summer['params']['ground']['buried_triangles'], 3)
        tf = summer['triangle_flux']
        self.assertTrue(all(math.isfinite(v) for v in tf['summer_in_kwh_m2']))
        self.assertTrue(all(math.isfinite(v) for v in tf['winter_out_kwh_m2']))

    def test_run_study_vide_sanitaire(self):
        env = _box()
        env['ground'] = {
            'soil_type': 'sables_graviers', 'coupling': 'vide_sanitaire',
            'crawl_height_m': 0.6, 'crawl_vent_vol_h': 3.0, 'crawl_wall_model_id': 1,
        }
        result = sim.run_study(env, CATALOGUE, _winter(48), WINTER_START, 19.0, 26.0)
        g = result['params']['ground']
        self.assertEqual(g['coupling'], 'vide_sanitaire')
        self.assertIsNone(g['slab'])
        crawl = g['crawl']
        self.assertGreater(crawl['g_vent_w_k'], 0.0)
        self.assertGreater(crawl['h_eq_w_m2k'], 0.0)
        self.assertLess(crawl['h_eq_w_m2k'], 5.9)
        self.assertGreater(result['indicators']['heating_kwh'], 0.0)

    def test_profondeur_sous_serie_courte_converge(self):
        # 48 h répétées : la colonne converge vite, et la grille suit la série.
        result = sim.run_study(self._buried_box(0.0), CATALOGUE, _winter(48), WINTER_START, 19.0, 26.0)
        g = result['params']['ground']
        self.assertTrue(g['converged'])
        self.assertEqual(g['daily']['days'], 2)
