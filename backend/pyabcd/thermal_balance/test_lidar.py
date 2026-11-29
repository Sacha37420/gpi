"""Tests du chemin LiDAR HD (lot 2b) — sans base ni réseau, lancés par `manage.py test`.

- Delaunay contrainte (`scene_objects._constrained_triangulation`), qui
  remplace `triangle` pour les toitures relevées ;
- chaîne complète `observed_env.build_objects` sur un nuage **synthétique** :
  une maison à deux pans dont l'emprise BD TOPO est décalée exprès de
  (2 m, 1 m) — le recalage doit la ramener —, une emprise BD TOPO sans rien
  dessous (démolie), un toit sans emprise (bâtiment absent de la BD TOPO) ;
- fusion d'une toiture relevée et d'un prisme (`observed_env.merge_objects`) ;
- lecture BD TOPO arrêtée au plafond, signalée.

Ce qui dépend des services IGN (index des dalles, nuage COPC, orthophotos) se
mesure avec `measure_lidar.py` sur le devbox.
"""
import math
from unittest import mock

import numpy as np
import shapely.geometry as sg
from django.test import SimpleTestCase

from . import lidar_source, observed_env
from . import scene_objects as so


def _area(pts, tris):
    total = 0.0
    for a, b, c in tris:
        total += abs(so._orient2d(pts[a], pts[b], pts[c])) / 2.0
    return total


def _edges(tris):
    return {(min(u, v), max(u, v)) for a, b, c in tris for u, v in ((a, b), (b, c), (c, a))}


class ConstrainedTriangulationTest(SimpleTestCase):
    def test_carre_et_points_interieurs(self):
        ring = [(0, 0), (10, 0), (10, 10), (0, 10)]
        interior = [(3, 3), (7, 2), (5, 8), (2, 6)]
        pts, tris = so._triangulate_polygon([ring], interior)
        self.assertEqual(len(pts), 8)
        self.assertEqual(set(int(i) for i in tris.ravel()), set(range(8)))
        self.assertAlmostEqual(_area(pts, tris), 100.0)

    def test_encoche_profonde_cotes_retablis(self):
        # L'encoche en V descend jusqu'à (5, 1) : la Delaunay brute relie les
        # points de part et d'autre à travers elle ; les deux côtés de l'encoche
        # doivent être rétablis et les triangles extérieurs écartés.
        ring = [(0, 0), (10, 0), (10, 10), (5, 1), (0, 10)]
        interior = [(5, 0.5), (2, 5), (8, 5), (1.5, 2), (8.5, 2)]
        pts, tris = so._triangulate_polygon([ring], interior)
        self.assertEqual(set(int(i) for i in tris.ravel()), set(range(len(ring) + len(interior))))
        self.assertAlmostEqual(_area(pts, tris), 100.0 - 45.0)
        edges = _edges(tris)
        for k in range(len(ring)):
            a, b = k, (k + 1) % len(ring)
            self.assertIn((min(a, b), max(a, b)), edges)

    def test_trou_et_points_interieurs(self):
        outer = [(0, 0), (20, 0), (20, 20), (0, 20)]
        hole = [(8, 8), (8, 12), (12, 12), (12, 8)]
        interior = [(4, 4), (16, 4), (16, 16), (4, 16), (10, 3)]
        pts, tris = so._triangulate_polygon([outer, hole], interior)
        self.assertAlmostEqual(_area(pts, tris), 400.0 - 16.0)
        self.assertEqual(set(int(i) for i in tris.ravel()), set(range(13)))

    def test_triangle_plat_coupe_le_voisin(self):
        pts = np.array([(0, 0), (5, 1e-9), (10, 0), (5, 5)], dtype=float)
        tris = so._remove_slivers(pts, [[0, 1, 2], [0, 2, 3]])
        self.assertEqual(len(tris), 2)
        self.assertAlmostEqual(_area(pts, tris), 25.0)
        self.assertTrue(all(abs(so._orient2d(*(pts[i] for i in t))) > 1e-6 for t in tris))

    def test_triangle_plat_au_bord_retire(self):
        # Constaté sur le devbox (2026-10-06) : triangle plat sans voisin de
        # l'autre côté de sa corde — il borde la triangulation, il est retiré.
        pts = np.array([(0, 0), (5, 1e-9), (10, 0), (5, 5)], dtype=float)
        tris = so._remove_slivers(pts, [[0, 1, 2], [0, 1, 3], [1, 2, 3]])
        self.assertEqual(sorted(sorted(map(int, t)) for t in tris), [[0, 1, 3], [1, 2, 3]])

    def test_point_hors_emprise_refuse(self):
        with self.assertRaises(so.SceneError):
            so._triangulate_polygon([[(0, 0), (10, 0), (10, 10), (0, 10)]], [(15, 5)])

    def test_emprise_en_peigne_grand_batiment(self):
        """Régression : « trop de bascules d'arêtes » sur les grands bâtiments.

        Une barre à trois ailes — la forme des grands collectifs — et des
        points de toiture au pas de 1,8 m. Chaque fente est une concavité
        profonde : la Delaunay brute ne porte PAS les longs côtés qui la
        bordent, et plusieurs arêtes les coupent à la fois. `_recover_edge`
        choisissait alors l'arête à basculer dans l'ordre arbitraire d'un
        dictionnaire, donc souvent celle qu'il venait de créer, qu'il
        rebasculait aussitôt — un aller-retour sans fin, qui épuisait son
        plafond de 20 000 bascules après une dizaine de secondes. Les petites
        emprises passaient, étant presque toujours convexes.

        Note de mesure : `measure_triangulation.py`."""
        pitch, tooth, spine, depth = 10.0, 6.0, 9.0, 18.0
        width = 2 * pitch + tooth
        ring = [(0.0, 0.0), (width, 0.0)]
        for k in (2, 1, 0):
            x0, x1 = k * pitch, k * pitch + tooth
            ring += [(x1, spine), (x1, spine + depth), (x0, spine + depth), (x0, spine)]
        poly = sg.Polygon(ring)

        rng = np.random.default_rng(20261024)
        xs, ys = np.meshgrid(np.arange(0.0, width, 1.8), np.arange(0.0, spine + depth, 1.8))
        grid = np.column_stack([xs.ravel(), ys.ravel()]) + rng.uniform(-0.36, 0.36, (xs.size, 2))
        inner = poly.buffer(-0.75)
        interior = [tuple(p) for p in grid if inner.contains(sg.Point(p))]
        self.assertGreater(len(interior), 100)

        pts, tris = so._triangulate_polygon([ring], interior)
        self.assertAlmostEqual(_area(pts, tris), poly.area, delta=1e-6 * poly.area)
        self.assertEqual(set(int(i) for i in tris.ravel()), set(range(len(ring) + len(interior))))
        edges = _edges(tris)
        for k in range(len(ring)):
            self.assertIn((min(k, (k + 1) % len(ring)), max(k, (k + 1) % len(ring))), edges)


# ── Nuage synthétique ────────────────────────────────────────────────────────

LAT0, LON0 = 47.39, 0.69
HALF = 30.0
SHIFT = (2.0, 1.0)          # erreur de digitalisation simulée de la BD TOPO
GROUND = 100.0


def _rect_ring(x0, y0, x1, y1, dx=0.0, dy=0.0):
    return [(x0 + dx, y0 + dy), (x1 + dx, y0 + dy), (x1 + dx, y1 + dy), (x0 + dx, y1 + dy), (x0 + dx, y0 + dy)]


def _scene(frame):
    """Nuage (e, n, z, classe) et emprises BD TOPO, en Lambert 93.

    Maison x ∈ [-6, 6], y ∈ [-4, 4] : égout à 6 m, faîtage à 9 m le long de x.
    Remise x ∈ [-20, -12], y ∈ [12, 18] : toit plat à 5 m, absente de la BD TOPO.
    Emprise BD TOPO en x ∈ [15, 22], y ∈ [10, 16] : rien dessous (démolie).
    Les emprises BD TOPO sont toutes décalées de SHIFT."""
    r = HALF + so.RASTER_MARGIN_M + 5
    g = np.arange(-r, r, 0.5) + 0.25
    X, Y = np.meshgrid(g, g)
    X, Y = X.ravel(), Y.ravel()
    house = (np.abs(X) <= 6) & (np.abs(Y) <= 4)
    shed = (X >= -20) & (X <= -12) & (Y >= 12) & (Y <= 18)
    gx, gy = X[~(house | shed)], Y[~(house | shed)]

    hx, hy = np.meshgrid(np.arange(-5.9, 6.0, 0.35), np.arange(-3.9, 4.0, 0.35))
    hx, hy = hx.ravel(), hy.ravel()
    hz = GROUND + 9.0 - 0.75 * np.abs(hy)
    sx, sy = np.meshgrid(np.arange(-19.9, -12.0, 0.35), np.arange(12.1, 18.0, 0.35))
    sx, sy = sx.ravel(), sy.ravel()

    x = np.concatenate([gx, hx, sx])
    y = np.concatenate([gy, hy, sy])
    z = np.concatenate([np.full(len(gx), GROUND), hz, np.full(len(sx), GROUND + 5.0)])
    cls = np.concatenate([np.full(len(gx), lidar_source.CLASS_GROUND),
                          np.full(len(hx) + len(sx), lidar_source.CLASS_BUILDING)]).astype(np.uint8)
    e, n = frame.to_l93(x, y)

    def l93(ring):
        arr = np.asarray(ring, dtype=float)
        ee, nn = frame.to_l93(arr[:, 0], arr[:, 1])
        return list(zip(ee.tolist(), nn.tolist()))

    bdtopo = [
        {'id': 'MAISON', 'rings': [l93(_rect_ring(-6, -4, 6, 4, *SHIFT))], 'hauteur': 9.0, 'etages': None,
         'nature': 'Indifférenciée', 'usage': 'Résidentiel', 'mat_murs': None, 'mat_toit': None,
         'annee': None, 'logements': 1},
        {'id': 'DEMOLI', 'rings': [l93(_rect_ring(15, 10, 22, 16, *SHIFT))], 'hauteur': 7.0, 'etages': None,
         'nature': 'Indifférenciée', 'usage': 'Annexe', 'mat_murs': None, 'mat_toit': None,
         'annee': None, 'logements': None},
    ]
    return (e, n, z, cls), bdtopo


class BuildObjectsTest(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.frame = so.LocalFrame(LAT0, LON0, 0.0, None)
        points, bdtopo = _scene(cls.frame)
        cls.objects, cls.ground_z, cls.stats, cls.warnings = observed_env.build_objects(
            cls.frame, HALF, points, bdtopo, [3], include_vegetation=False, include_terrain=True,
        )
        cls.by_id = {o['info'].get('bdtopo_id'): o for o in cls.objects if o['kind'] == 'building'}

    def test_sol_de_reference(self):
        self.assertAlmostEqual(self.ground_z, GROUND, delta=0.2)

    def test_recalage_ramene_l_emprise(self):
        dx, dy = self.stats['global_shift_m']
        self.assertAlmostEqual(dx, -SHIFT[0], delta=0.5)
        self.assertAlmostEqual(dy, -SHIFT[1], delta=0.5)
        house = self.by_id['MAISON']
        shift = house['info']['shift_m']
        self.assertAlmostEqual(shift[0], -SHIFT[0], delta=0.5)
        self.assertAlmostEqual(shift[1], -SHIFT[1], delta=0.5)
        center = so.rings_to_poly(house['footprint']).centroid
        self.assertLess(math.hypot(center.x, center.y), 0.5)
        self.assertGreater(house['info']['lidar_cover'], house['info']['lidar_cover_before'])
        self.assertTrue(any('recalées' in w for w in self.warnings))

    def test_toiture_relevee(self):
        house = self.by_id['MAISON']
        self.assertEqual((house['origin'], house['info']['roof']), ('bdtopo+lidar', 'relevé LiDAR'))
        self.assertAlmostEqual(house['info']['height_m'], 9.0, delta=0.6)
        roof = [t for t in house['triangles'] if t['group'] == 'toiture']
        # Deux pans : plus que les deux triangles d'un toit plat.
        self.assertGreater(len(roof), 2)

    def test_enveloppe_close_et_volume(self):
        house = self.by_id['MAISON']
        verts, tris = so.building_envelope_from_object(house, self.objects)
        report = so.envelope_report(verts, tris)
        self.assertTrue(report['closed'])
        # 12 × 8 × 6 + 12 × 8 × 3 / 2 = 720 m³ ; TIN et simplification : ±8 %.
        self.assertAlmostEqual(report['volume_m3'], 720.0, delta=720.0 * 0.08)
        groups = {t['group'] for t in tris}
        self.assertTrue(any(g.startswith('toiture_') and g != 'toiture_plate' for g in groups))

    def test_emprise_sans_toit_retiree(self):
        ghost = self.by_id['DEMOLI']
        self.assertEqual(ghost['status'], so.STATUS_REMOVED)
        self.assertEqual(self.stats['buildings_absent'], 1)

    def test_batiment_absent_de_la_bdtopo(self):
        lidar_only = [o for o in self.objects if o['kind'] == 'building' and o['origin'] == 'lidar']
        self.assertEqual(len(lidar_only), 1)
        poly = so.rings_to_poly(lidar_only[0]['footprint'])
        self.assertAlmostEqual(poly.area, 48.0, delta=12.0)

    def test_terrain(self):
        self.assertEqual(sum(o['kind'] == 'terrain' for o in self.objects), 1)

    def test_fusion_toiture_relevee_et_prisme(self):
        house = self.by_id['MAISON']
        poly = so.rings_to_poly(house['footprint'])
        minx, miny, maxx, maxy = poly.bounds
        annex_poly = sg.box(maxx, miny, maxx + 4.0, maxy)
        verts, tris = so.prism_solid(annex_poly, 0.0, 4.0)
        annex = so.make_object(999, 'building', 'bdtopo', 'Annexe', verts, tris, annex_poly,
                               {'base_z': 0.0, 'height_m': 4.0, 'roof': 'plat'})
        mv, mt, _union, info = observed_env.merge_objects([house, annex])
        report = so.envelope_report(mv, mt)
        self.assertTrue(report['closed'])
        expected = 720.0 + 4.0 * (maxy - miny) * 4.0
        self.assertAlmostEqual(report['volume_m3'], expected, delta=expected * 0.1)
        self.assertEqual(info['merged_ids'], [house['id'], 999])


class BdtopoTruncationTest(SimpleTestCase):
    def test_plafond_signale(self):
        feature = {'geometry': {'type': 'Polygon', 'coordinates': [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]]},
                   'properties': {'cleabs': 'B'}}
        response = mock.Mock()
        response.json.return_value = {'features': [feature] * 1000}
        warnings = []
        with mock.patch.object(lidar_source, '_throttled_get', return_value=response):
            buildings = lidar_source.fetch_bdtopo_buildings_l93((0, 0, 100, 100), max_features=1000,
                                                                warnings=warnings)
        self.assertEqual(len(buildings), 1000)
        self.assertEqual(len(warnings), 1)
