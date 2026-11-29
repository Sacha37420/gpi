"""Tests du lot 13 (première partie, D26) — ombrage à l'échelle de la
fenêtre. Sans base ni réseau, lancés par `manage.py test`.

Grille solaire réglable limitée à la course du soleil (`shadow.sun_course_mask`,
`compute_visibility_grid(cell_mask=…, as_array=True)`), lecture bilinéaire
(`building_solver._grid_weights`, `_grid_visibility` — la case la plus proche
reste la règle des grilles d'avant), stockage binaire (`shading_store.pack` /
`unpack`), maille locale des vitrages et appendices
(`geometry.refine_envelope(fine_edge_length=…)`, `max_edge_glazing_m`).
"""
import math

import numpy as np
from django.test import SimpleTestCase

from . import building_config as bc
from . import building_solver as bs
from . import shading_store, shadow
from . import simulation as sim
from .test_building import _params, _prism_base
from .test_simulation import CATALOGUE, SUMMER_START, _box, _summer


class SunCourseTest(SimpleTestCase):
    databases = []

    def test_course_a_45_degres(self):
        azimuths, elevations = shadow.grid_axes(15.0, 15.0)
        mask = shadow.sun_course_mask(45.0, azimuths, elevations)
        a = {az: i for i, az in enumerate(azimuths)}
        e = {el: i for i, el in enumerate(elevations)}
        # Midi d'été au sud (68,4°) : ses coins sont calculés.
        self.assertTrue(mask[a[180.0], e[60.0]] and mask[a[180.0], e[75.0]])
        # Le soleil n'est jamais au nord à 45° d'élévation, ni au zénith.
        self.assertFalse(mask[a[0.0], e[45.0]])
        self.assertFalse(mask[:, e[90.0]].any())
        # Environ la moitié de la grille, pas toute.
        self.assertLess(mask.sum(), 0.75 * mask.size)
        self.assertGreater(mask.sum(), 0.25 * mask.size)

    def test_chaque_position_reelle_a_ses_quatre_coins(self):
        azimuths, elevations = shadow.grid_axes(5.0, 5.0)
        mask = shadow.sun_course_mask(47.4, azimuths, elevations)
        axes = {'azimuths_deg': azimuths, 'elevations_deg': elevations, 'lookup': 'bilinear'}
        phi = math.radians(47.4)
        for decl_deg in (-23.0, -11.3, 0.7, 17.9, 23.3):
            decl = math.radians(decl_deg)
            for hour_deg in np.arange(-110.0, 110.0, 3.7):
                h = math.radians(hour_deg)
                sin_el = math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.cos(h)
                el = math.degrees(math.asin(sin_el))
                if el <= 0:
                    continue
                az = math.degrees(math.atan2(-math.sin(h), math.tan(decl) * math.cos(phi)
                                             - math.sin(phi) * math.cos(h))) % 360.0
                for ai, ei, _w in bs._grid_weights(axes, az, el):
                    self.assertTrue(mask[ai, ei], (decl_deg, hour_deg, az, el))


class BilinearTest(SimpleTestCase):
    databases = []

    def _axes(self, lookup='bilinear'):
        azimuths, elevations = shadow.grid_axes(15.0, 15.0)
        return {'azimuths_deg': azimuths, 'elevations_deg': elevations, 'lookup': lookup}

    def test_interpolation_et_bouclage(self):
        axes = self._axes()
        n_az, n_el = len(axes['azimuths_deg']), len(axes['elevations_deg'])
        # Valeur = indice d'azimut + 100 × indice d'élévation : linéaire par case.
        grid = np.array([[[ai + 100 * ei for ei in range(n_el)] for ai in range(n_az)]], dtype=np.int32)
        self.assertAlmostEqual(float(bs._grid_visibility(grid, axes, 187.5, 30.0)[0]), 12.5 + 200)
        self.assertAlmostEqual(float(bs._grid_visibility(grid, axes, 180.0, 37.5)[0]), 12 + 250)
        # Entre 345° et 0° : la moitié de chaque.
        self.assertAlmostEqual(float(bs._grid_visibility(grid, axes, 352.5, 0.0)[0]), (23 + 0) / 2.0)
        # Au zénith, l'élévation est bornée.
        self.assertAlmostEqual(float(bs._grid_visibility(grid, axes, 0.0, 95.0)[0]), 600)

    def test_continue_au_passage_d_une_arete_d_ombre(self):
        axes = self._axes()
        grid = np.zeros((1, len(axes['azimuths_deg']), len(axes['elevations_deg'])), dtype=np.int8)
        grid[0, :, 3:] = 1   # visible au-dessus de 45°
        values = [float(bs._grid_visibility(grid, axes, 180.0, el)[0]) for el in np.arange(30.0, 45.01, 1.5)]
        self.assertEqual(values, sorted(values))
        self.assertAlmostEqual(values[0], 0.0)
        self.assertAlmostEqual(values[-1], 1.0)
        self.assertTrue(any(0.0 < v < 1.0 for v in values))

    def test_grille_d_avant_case_la_plus_proche(self):
        axes = self._axes(lookup=None)
        grid = np.zeros((1, len(axes['azimuths_deg']), len(axes['elevations_deg'])))
        grid[0, 12, 2] = 1.0
        self.assertEqual(float(bs._grid_visibility(grid, axes, 183.0, 32.0)[0]), 1.0)
        self.assertEqual(float(bs._grid_visibility(grid, axes, 190.0, 32.0)[0]), 0.0)


class MaskedGridTest(SimpleTestCase):
    databases = []

    def test_cases_masquees_identiques_ailleurs_a_zero(self):
        envelope = sim.solver_inputs(_box(mitoyen=False), CATALOGUE)['envelope']
        full = shadow.compute_visibility_grid(envelope, azimuth_step_deg=15.0, elevation_step_deg=15.0)
        mask = shadow.sun_course_mask(45.0, full['azimuths_deg'], full['elevations_deg'])
        masked = shadow.compute_visibility_grid(envelope, azimuth_step_deg=15.0, elevation_step_deg=15.0,
                                                cell_mask=mask, as_array=True)
        self.assertEqual(masked['per_triangle'].dtype, np.int8)
        full_array = np.asarray(full['per_triangle'])
        np.testing.assert_array_equal(masked['per_triangle'][:, mask], full_array[:, mask])
        self.assertEqual(int(np.abs(masked['per_triangle'][:, ~mask]).sum()), 0)

    def test_ombrage_regle_lu_par_le_calcul(self):
        inputs = sim.solver_inputs(_box(mitoyen=False), CATALOGUE)
        shading = sim.compute_shading(inputs['envelope'], grid_step_deg=5.0, latitude_deg=47.4)
        self.assertEqual(shading['lookup'], 'bilinear')
        self.assertEqual(shading['grid_step_deg'], 5.0)
        self.assertLess(shading['cells_computed'], shading['cells_total'])
        self.assertIsInstance(shading['per_triangle'], np.ndarray)
        # Le calcul lit un tableau numpy sans jamais en tester la vérité.
        result = sim.run_study(_box(mitoyen=False), CATALOGUE, _summer(24), SUMMER_START, 19.0, 26.0,
                               sun_visibility=shading)
        self.assertEqual(result['params']['shading_grid']['grid_step_deg'], 5.0)
        with self.assertRaises(sim.SimulationError):
            sim.compute_shading(inputs['envelope'], grid_step_deg=7.0)


class ShadingStoreTest(SimpleTestCase):
    databases = []

    def test_aller_retour(self):
        inputs = sim.solver_inputs(_box(mitoyen=False), CATALOGUE)
        shading = sim.compute_shading(inputs['envelope'], grid_step_deg=10.0, latitude_deg=45.0)
        data, meta = shading_store.pack(shading)
        self.assertEqual((meta['format'], meta['n_triangles'], meta['grid_step_deg']), (1, 12, 10.0))
        self.assertLess(meta['bytes'], meta['raw_bytes'])
        back = shading_store.unpack(data, meta)
        np.testing.assert_array_equal(back['per_triangle'], shading['per_triangle'])
        np.testing.assert_allclose(back['sky_view_factor'], shading['sky_view_factor'], rtol=1e-6)
        self.assertEqual((back['lookup'], back['azimuths_deg']), ('bilinear', shading['azimuths_deg']))

    def test_ombrage_json_d_avant(self):
        legacy = {'azimuths_deg': [0.0, 180.0], 'elevations_deg': [0.0, 45.0],
                  'per_triangle': [[[1, 0], [0, 1]]], 'sky_view_factor': [0.5]}
        back = shading_store.unpack(*shading_store.pack(legacy))
        self.assertEqual(back['per_triangle'].dtype, np.int8)
        self.assertNotIn('lookup', back)   # case la plus proche, comme il a été calculé
        fractions = {**legacy, 'per_triangle': [[[0.25, 0.0], [0.0, 1.0]]]}
        self.assertEqual(shading_store.unpack(*shading_store.pack(fractions))['per_triangle'].dtype, np.float16)

    def test_format_inconnu_refuse(self):
        data, meta = shading_store.pack({'azimuths_deg': [0.0], 'elevations_deg': [0.0], 'per_triangle': [[[1]]]})
        with self.assertRaises(shading_store.ShadingStoreError):
            shading_store.unpack(data, {**meta, 'format': 99})


class LightViewTest(SimpleTestCase):
    """Lot 13b : au-delà de VIEW_MAX_TRIANGLES, vue et carte des flux allégées
    (limite abaissée le temps du test)."""
    databases = []

    def _configured(self):
        from unittest import mock
        with mock.patch.object(bc, 'VIEW_MAX_TRIANGLES', 100):
            return bc.configure(_prism_base(), _params(glazing_pct=20, max_edge_m=1.0))

    def test_vue_gardee_seulement_au_dela(self):
        env = self._configured()
        self.assertIn('view', env)
        self.assertLess(len(env['view']['triangles']), len(env['triangles']))
        self.assertEqual({t['group'] for t in env['view']['triangles']}, {t['group'] for t in env['triangles']})
        small = bc.configure(_prism_base(), _params(glazing_pct=20, max_edge_m=1.0))
        self.assertNotIn('view', small)   # sous la limite réelle : rien de plus stocké

    def test_page_batiment_recoit_la_vue(self):
        from types import SimpleNamespace
        from unittest import mock
        from . import services
        env = self._configured()
        building = SimpleNamespace(object_ids=[1], base_envelope=_prism_base(), envelope=env, params={},
                                   sun_visibility_stale=True, updated_at=None)
        with mock.patch.object(bc, 'VIEW_MAX_TRIANGLES', 100):
            payload = services.describe_building_config(building, catalogue={})
        self.assertEqual(payload['envelope_lightened'],
                         {'shown': len(env['view']['triangles']), 'total': len(env['triangles'])})
        self.assertEqual(len(payload['envelope']['triangles']), len(env['view']['triangles']))

    def test_flux_moyennes_par_groupe(self):
        from .calculation import lighten_flux
        envelope = {'view': {'vertices': [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
                             'triangles': [{'v': [0, 1, 2], 'group': 'mur_1'}, {'v': [0, 1, 3], 'group': 'mur_2'}]}}
        tf = {
            'winter_out_kwh_m2': [1.0, 3.0, 10.0], 'summer_in_kwh_m2': [0.0, 0.0, 2.0],
            'area_m2': [1.0, 3.0, 2.0], 'adiabatic': [], 'appendage': [2],
            'mesh': {'vertices': [], 'triangles': [[0, 1, 2]] * 3, 'groups': ['mur_1', 'mur_1', 'mur_2']},
        }
        light = lighten_flux(tf, envelope, limit=2)
        # mur_1 : (1×1 + 3×3) / 4 = 2,5 ; mur_2 : 10.
        self.assertEqual(light['winter_out_kwh_m2'], [2.5, 10.0])
        self.assertEqual(light['appendage'], [1])
        self.assertEqual(light['aggregated'], {'by': 'group', 'triangles': 3, 'shown': 2})
        self.assertEqual(len(light['area_m2']), 2)
        # Sous la limite, ou sans vue : inchangé.
        self.assertIs(lighten_flux(tf, envelope, limit=10), tf)
        self.assertIs(lighten_flux(tf, {}, limit=2), tf)

    def test_maxima_poses_avant_allegement_survivent(self):
        from .calculation import lighten_flux, with_flux_maxima
        envelope = {'view': {'vertices': [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
                             'triangles': [{'v': [0, 1, 2], 'group': 'mur_1'}, {'v': [0, 1, 3], 'group': 'mur_2'}]}}
        tf = {
            'winter_out_kwh_m2': [1.0, 3.0, 10.0, 50.0], 'summer_in_kwh_m2': [4.0, 0.0, 2.0, 0.0],
            'area_m2': [1.0, 3.0, 2.0, 1.0], 'adiabatic': [3], 'appendage': [2],
            'mesh': {'vertices': [], 'triangles': [[0, 1, 2]] * 4,
                     'groups': ['mur_1', 'mur_1', 'mur_2', 'mur_2']},
        }
        posed = with_flux_maxima(tf)
        # Le mitoyen (50) et l'appendice (10) sont exclus, comme dans la légende.
        self.assertEqual((posed['winter_out_kwh_m2_max'], posed['summer_in_kwh_m2_max']), (3.0, 4.0))
        light = lighten_flux(posed, envelope, limit=2)
        # mur_1 moyenné à 2,5 : le maximum 3 n'existe plus que dans la clé posée.
        self.assertEqual(light['winter_out_kwh_m2'][0], 2.5)
        self.assertEqual((light['winter_out_kwh_m2_max'], light['summer_in_kwh_m2_max']), (3.0, 4.0))
        self.assertNotIn('winter_out_kwh_m2_max', tf)


class LocalMeshTest(SimpleTestCase):
    databases = []

    def test_maille_des_vitrages_seule(self):
        env = bc.configure(_prism_base(), _params(glazing_pct=20, max_edge_glazing_m=0.5))
        self.assertTrue(env['summary']['closed'])
        refine = env['openings']['refine']
        self.assertIsNone(refine['max_edge_m'])
        self.assertEqual(refine['max_edge_glazing_m'], 0.5)
        self.assertGreater(refine['fine_triangles'], 0)
        vertices = env['vertices']
        longest_wall = 0.0
        for t in env['triangles']:
            a, b, c = (vertices[i] for i in t['v'])
            edges = [math.dist(p, q) for p, q in ((a, b), (b, c), (c, a))]
            if bc.family_of(t['group']) == 'vitrage':
                self.assertLessEqual(max(edges), 0.5 + 1e-9)
            elif bc.family_of(t['group']) == 'mur':
                longest_wall = max(longest_wall, max(edges))
        # Les murs, eux, ne sont pas raffinés partout : la maille reste locale
        # (la coupe se propage un peu autour des baies, D26, pas jusqu'au bout).
        self.assertGreater(longest_wall, 2.0)

    def test_maille_des_vitrages_plus_grossiere_refusee(self):
        with self.assertRaises(bc.ConfigError):
            _params(max_edge_m=1.0, max_edge_glazing_m=2.0)
        with self.assertRaises(bc.ConfigError):
            _params(max_edge_glazing_m=0.05)
        params = _params(max_edge_m=3.0, max_edge_glazing_m=0.5)
        self.assertEqual((params['max_edge_m'], params['max_edge_glazing_m']), (3.0, 0.5))
