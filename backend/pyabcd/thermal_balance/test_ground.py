"""Tests du sol (lot 11) — sans base ni réseau, lancés par `manage.py test`.

La pièce maîtresse est la validation ANALYTIQUE (D23) : la colonne forcée par
une sinusoïde annuelle pure doit retrouver la solution de Kusuda-Achenbach —
amortissement e^(−z/δ) et déphasage z/δ — à la tolérance de discrétisation
près. C'est le test qui vaut démonstration ; le reste contrôle la géométrie
du terre-plein, les formules ISO 13370, le mur enterré et l'élimination
statique du vide sanitaire. L'accord MENSUEL avec la méthode ISO se vérifie
sur le devbox par `measure_ground.py` (la note de calcul exécutable de D23).
"""
import math

import numpy as np
from django.test import SimpleTestCase

from . import ground


def _sinusoidal_year(mean=10.0, amplitude=8.0, hours=8760):
    """T_ext(h) = mean + A·sin(2π·h/8760) — maximum au quart de l'année."""
    return [mean + amplitude * math.sin(2.0 * math.pi * h / hours) for h in range(hours)]


def _box_envelope(mitoyen=True):
    """Boîte 10 × 10 × 3 m : plancher `sol` (2 triangles), quatre murs (2
    triangles chacun), le mur y = 10 mitoyen si demandé. Aires posées à la
    main — `slab_geometry` lit `area` sans la recalculer."""
    v = [
        [0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0],
        [0, 0, 3], [10, 0, 3], [10, 10, 3], [0, 10, 3],
    ]
    mur3 = 'mur_3_mitoyen' if mitoyen else 'mur_3'
    tris = [
        ('sol', [0, 2, 1]), ('sol', [0, 3, 2]),
        ('mur_1', [0, 1, 5]), ('mur_1', [0, 5, 4]),
        ('mur_2', [1, 2, 6]), ('mur_2', [1, 6, 5]),
        (mur3, [2, 3, 7]), (mur3, [2, 7, 6]),
        ('mur_4', [3, 0, 4]), ('mur_4', [3, 4, 7]),
    ]
    triangles = [{'group': g, 'v': idx, 'area': 50.0 if g == 'sol' else 15.0}
                 for g, idx in tris]
    return v, triangles


class ColumnKusudaTest(SimpleTestCase):
    """La démonstration : sinusoïde annuelle → Kusuda-Achenbach."""
    databases = []

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.column = ground.simulate_column(_sinusoidal_year(), soil_type='inconnu')

    def test_converge_et_moyenne(self):
        self.assertTrue(self.column['converged'])
        self.assertGreaterEqual(self.column['loops'], 2)
        self.assertAlmostEqual(self.column['t_mean_c'], 10.0, places=1)
        # δ = √(2α/ω) : λ = 2, ρc = 2 MJ → α = 1e-6 m²/s → δ ≈ 3,17 m.
        self.assertAlmostEqual(self.column['delta_m'], 3.17, delta=0.03)

    def _daily(self, depth):
        hourly = ground.temperature_at(self.column, depth)
        return hourly.reshape(365, 24).mean(axis=1)

    def test_amortissement_exponentiel(self):
        surface = self._daily(0.0)
        a0 = (surface.max() - surface.min()) / 2.0
        delta = self.column['delta_m']
        for depth in (1.0, 2.0, 2.8):
            daily = self._daily(depth)
            amplitude = (daily.max() - daily.min()) / 2.0
            expected = a0 * math.exp(-depth / delta)
            self.assertAlmostEqual(amplitude, expected, delta=0.08 * a0,
                                   msg=f"amplitude à {depth} m")

    def test_dephasage(self):
        delta = self.column['delta_m']
        lag0 = int(np.argmax(self._daily(0.0)))
        for depth in (1.0, 2.0):
            lag = int(np.argmax(self._daily(depth)))
            expected_days = depth / delta * 365.0 / (2.0 * math.pi)
            self.assertAlmostEqual(((lag - lag0) % 365), expected_days, delta=7.0,
                                   msg=f"déphasage à {depth} m")

    def test_moyenne_a_toute_profondeur(self):
        for depth in (0.5, 2.0, 5.0):
            self.assertAlmostEqual(float(self._daily(depth).mean()), 10.0, delta=0.3)


class ColumnBasicsTest(SimpleTestCase):
    databases = []

    def test_temperature_constante(self):
        column = ground.simulate_column([12.0] * 240)
        self.assertTrue(column['converged'])
        self.assertAlmostEqual(float(column['temps_c'].max()), 12.0, places=3)
        self.assertAlmostEqual(float(column['temps_c'].min()), 12.0, places=3)

    def test_serie_vide_refusee(self):
        with self.assertRaises(ground.GroundError):
            ground.simulate_column([])

    def test_sol_inconnu_refuse(self):
        with self.assertRaises(ground.GroundError):
            ground.simulate_column([10.0] * 24, soil_type='granite')

    def test_grille_journaliere(self):
        column = ground.simulate_column([10.0 + (h % 24) for h in range(80)])
        grid = ground.daily_grid(column)
        self.assertEqual(grid['depths_m'], list(ground.REPORT_DEPTHS_M))
        # 80 h → 4 jours, le dernier incomplet versé au quatrième.
        self.assertEqual(grid['days'], 4)
        self.assertEqual(len(grid['t_c']), len(ground.REPORT_DEPTHS_M))
        self.assertTrue(all(len(row) == 4 for row in grid['t_c']))

    def test_interpolation_bornee(self):
        column = ground.simulate_column([10.0] * 24)
        self.assertEqual(ground._interp_weights(column['node_depths_m'], -1.0), (0, 0.0))
        i, f = ground._interp_weights(column['node_depths_m'], 99.0)
        self.assertEqual((i, f), (len(column['node_depths_m']) - 2, 1.0))


class SlabGeometryTest(SimpleTestCase):
    databases = []

    def test_perimetre_expose_hors_mitoyens(self):
        v, triangles = _box_envelope(mitoyen=True)
        geo = ground.slab_geometry(v, triangles)
        self.assertEqual(geo['area_m2'], 100.0)
        self.assertEqual(geo['perimeter_m'], 40.0)
        self.assertEqual(geo['exposed_perimeter_m'], 30.0)
        self.assertAlmostEqual(geo['b_prime_m'], 100.0 / 15.0, places=2)

    def test_tout_mitoyen_borne(self):
        v, triangles = _box_envelope(mitoyen=True)
        for tri in triangles:
            if tri['group'].startswith('mur_') and not tri['group'].endswith('_mitoyen'):
                tri['group'] += '_mitoyen'
        geo = ground.slab_geometry(v, triangles)
        self.assertEqual(geo['exposed_perimeter_m'], 0.0)
        self.assertEqual(geo['b_prime_m'], ground.B_PRIME_CAP_M)


class IsoCouplingTest(SimpleTestCase):
    databases = []

    GEO = {'area_m2': 100.0, 'perimeter_m': 40.0, 'exposed_perimeter_m': 40.0, 'b_prime_m': 5.0}

    def test_u0_decroit_avec_l_isolation(self):
        self.assertGreater(ground.iso_slab_u0(5.0, 2.0, d_t=0.5),
                           ground.iso_slab_u0(5.0, 2.0, d_t=3.0))

    def test_couplage_terre_plein(self):
        coupling = ground.slab_coupling(self.GEO, lam=2.0, delta_m=3.17, r_floor=1.0)
        self.assertGreaterEqual(coupling['r_ground_m2k_w'], ground.R_GROUND_MIN)
        self.assertGreater(coupling['r_ground_m2k_w'], 0.5)   # bien au-delà de l'ancien forfait
        # D20 corrigée : la lecture se fait à z_p = δ·π/6 — un mois de phase,
        # quel que soit le bâtiment — et le gain recale l'amplitude sur H_pe.
        self.assertAlmostEqual(coupling['z_eff_m'], 3.17 * math.pi / 6.0, delta=0.02)
        self.assertGreater(coupling['gain'], 0.0)
        self.assertLessEqual(coupling['gain'], ground.GAIN_MAX)

    def test_grande_dalle_part_periodique_plus_faible(self):
        # Plus le bâtiment est grand, plus la part périodique (périmètre)
        # pèse peu devant le régime permanent : le gain décroît.
        small = dict(self.GEO, area_m2=50.0, exposed_perimeter_m=30.0, b_prime_m=50.0 / 15.0)
        large = dict(self.GEO, area_m2=2000.0, exposed_perimeter_m=180.0, b_prime_m=2000.0 / 90.0)
        gain_small = ground.slab_coupling(small, 2.0, 3.17, r_floor=0.5)['gain']
        gain_large = ground.slab_coupling(large, 2.0, 3.17, r_floor=0.5)['gain']
        self.assertLess(gain_large, gain_small)

    def test_batiment_tout_mitoyen_sans_periodique(self):
        closed = dict(self.GEO, exposed_perimeter_m=0.0, b_prime_m=ground.B_PRIME_CAP_M)
        coupling = ground.slab_coupling(closed, 2.0, 3.17, r_floor=0.5)
        self.assertEqual(coupling['gain'], 0.0)

    def test_serie_de_bord_amplitude_et_moyenne(self):
        column = ground.simulate_column(_sinusoidal_year(hours=8760), 'inconnu')
        coupling = ground.slab_coupling(self.GEO, column['lam'], column['delta_m'], r_floor=1.0)
        series = ground.slab_boundary_series(column, coupling)
        raw = ground.temperature_at(column, coupling['z_eff_m'])
        self.assertAlmostEqual(float(series.mean()), float(raw.mean()), places=6)
        amp_series = (series.max() - series.min()) / 2.0
        amp_raw = (raw.max() - raw.min()) / 2.0
        self.assertAlmostEqual(float(amp_series), coupling['gain'] * float(amp_raw), places=6)

    def test_plancher_enterre_descend(self):
        surface = ground.slab_coupling(self.GEO, 2.0, 3.17, r_floor=0.5)
        buried = ground.slab_coupling(self.GEO, 2.0, 3.17, r_floor=0.5, extra_depth_m=2.0)
        self.assertAlmostEqual(buried['z_eff_m'], surface['z_eff_m'] + 2.0, delta=0.02)
        self.assertGreater(buried['d_t_m'], surface['d_t_m'])
        self.assertLess(buried['u0_w_m2k'], surface['u0_w_m2k'])

    def test_mur_enterre(self):
        self.assertAlmostEqual(ground.wall_lateral_resistance(0.0, 2.0), ground.R_GROUND_MIN)
        r1 = ground.wall_lateral_resistance(1.0, 2.0)
        r2 = ground.wall_lateral_resistance(2.0, 2.0)
        self.assertGreater(r2, r1)
        self.assertAlmostEqual(r1, ground.R_GROUND_MIN + math.pi / 4.0, places=6)


class CrawlSpaceTest(SimpleTestCase):
    databases = []

    GEO = {'area_m2': 100.0, 'perimeter_m': 40.0, 'exposed_perimeter_m': 40.0, 'b_prime_m': 5.0}

    def test_conductances(self):
        c = ground.crawl_conductances(self.GEO, height_m=0.6, vent_vol_h=3.0, u_wall=2.0,
                                      lam=2.0, delta_m=3.17)
        self.assertAlmostEqual(c['volume_m3'], 60.0)
        self.assertAlmostEqual(c['g_vent_w_k'], 0.34 * 3.0 * 60.0, places=1)
        self.assertAlmostEqual(c['g_wall_w_k'], 2.0 * 40.0 * 0.6, places=1)
        self.assertGreater(c['g_soil_w_k'], 0.0)

    def test_elimination_statique(self):
        c = ground.crawl_conductances(self.GEO, 0.6, 3.0, 2.0, 2.0, 3.17)
        t_ext = np.array([0.0, 10.0, -5.0])
        t_soil = np.array([12.0, 12.0, 12.0])
        h_eq, t_eq = ground.crawl_equivalent(t_ext, t_soil, c, self.GEO['area_m2'])
        # T_eq est une moyenne pondérée : toujours entre l'air et le sol.
        for k in range(3):
            lo, hi = min(t_ext[k], t_soil[k]), max(t_ext[k], t_soil[k])
            self.assertGreaterEqual(t_eq[k], lo - 1e-9)
            self.assertLessEqual(t_eq[k], hi + 1e-9)
        # La mise en série ne peut qu'abaisser le coefficient surfacique.
        self.assertLess(h_eq, ground.H_FLOOR_TO_CRAWL)
        self.assertGreater(h_eq, 0.0)

    def test_vide_clos_sans_ventilation(self):
        c = {'g_vent_w_k': 0.0, 'g_wall_w_k': 0.0, 'g_soil_w_k': 0.0}
        h_eq, _t_eq = ground.crawl_equivalent([0.0], [12.0], c, 100.0)
        self.assertEqual(h_eq, 0.0)
