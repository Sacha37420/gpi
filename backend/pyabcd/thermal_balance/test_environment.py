"""Tests de l'environnement (lot 2a) — sans base ni réseau, lancés par `manage.py test`.

Géométrie (`scene_objects`) : triangulation sans `triangle`, prismes, fusion de
prismes, enveloppe close ; sélection automatique (D2) ; règles du chemin de
repli (`services.legacy_objects`, `elevation`, `geodata`) avec les appels réseau
remplacés par des doublures. Ce qui écrit en base est testé à part, en base
réelle, dans `test_environment_integration.py`.
"""
from unittest import mock

import shapely.geometry as sg
from django.test import SimpleTestCase

from ..models import ThermalStudy
from . import elevation, geodata, services
from . import scene_objects as so


def _rect(x0, y0, x1, y1):
    return sg.Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])


def _building(oid, poly, z0=0.0, z1=6.0, status=so.STATUS_ACTIVE):
    verts, tris = so.prism_solid(poly, z0, z1)
    obj = so.make_object(oid, 'building', 'bdtopo', 'Bâtiment', verts, tris, poly,
                         {'base_z': z0, 'height_m': z1 - z0, 'roof': 'plat'})
    obj['status'] = status
    return obj


def _tri_area(verts, t):
    (ax, ay), (bx, by), (cx, cy) = verts[t[0]], verts[t[1]], verts[t[2]]
    return abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) / 2.0


class TriangulationTest(SimpleTestCase):
    def test_sommet_aligne_conserve(self):
        # Le sommet (5, 0) est aligné avec ses voisins : earcut l'écarte, il
        # doit être réintroduit, sans quoi le mur qui s'y appuie ferait une
        # jonction en T.
        ring = [(0, 0), (5, 0), (10, 0), (10, 4), (0, 4)]
        verts, tris = so._triangulate_polygon([ring])
        self.assertEqual(set(int(i) for i in tris.ravel()), set(range(5)))
        self.assertAlmostEqual(sum(_tri_area(verts, t) for t in tris), 40.0)
        self.assertTrue(all(_tri_area(verts, t) > 1e-9 for t in tris))

    def test_polygone_a_trou(self):
        outer = [(0, 0), (10, 0), (10, 10), (0, 10)]
        hole = [(3, 3), (3, 7), (7, 7), (7, 3)]
        verts, tris = so._triangulate_polygon([outer, hole])
        self.assertEqual(set(int(i) for i in tris.ravel()), set(range(8)))
        self.assertAlmostEqual(sum(_tri_area(verts, t) for t in tris), 100.0 - 16.0)

    def test_points_interieurs_acceptes(self):
        # Lot 2a : refusés. Lot 2b : Delaunay contrainte (voir test_lidar.py).
        verts, tris = so._triangulate_polygon([[(0, 0), (1, 0), (1, 1)]], interior_pts=[(0.6, 0.2)])
        self.assertEqual(set(int(i) for i in tris.ravel()), {0, 1, 2, 3})
        self.assertAlmostEqual(sum(_tri_area(verts, t) for t in tris), 0.5)


class PrismTest(SimpleTestCase):
    def test_prisme_clos_et_volume(self):
        verts, tris = so.prism_solid(_rect(0, 0, 10, 6), 0.0, 5.0)
        report = so.envelope_report(verts, tris)
        self.assertTrue(report['closed'])
        self.assertAlmostEqual(report['volume_m3'], 300.0, places=1)
        groups = {t['group'] for t in tris}
        self.assertEqual(groups, {'toiture', 'sol', 'mur_1', 'mur_2', 'mur_3', 'mur_4'})
        self.assertTrue(all(t['boundary'] == 'ground' for t in tris if t['group'] == 'sol'))

    def test_prisme_a_cour_murs_distincts(self):
        poly = sg.Polygon([(0, 0), (20, 0), (20, 20), (0, 20)], [[(5, 5), (5, 15), (15, 15), (15, 5)]])
        verts, tris = so.prism_solid(poly, 0.0, 3.0)
        report = so.envelope_report(verts, tris)
        self.assertTrue(report['closed'])
        self.assertAlmostEqual(report['volume_m3'], 300.0 * 3.0, places=1)
        # Les murs de la cour ne réutilisent pas les noms des murs extérieurs.
        self.assertEqual(report['walls'], 8)

    def test_prisme_sommet_aligne_reste_clos(self):
        poly = sg.Polygon([(0, 0), (4, 0), (8, 0), (8, 5), (0, 5)])
        verts, tris = so.prism_solid(poly, 2.0, 8.0)
        report = so.envelope_report(verts, tris)
        self.assertTrue(report['closed'])
        self.assertAlmostEqual(report['volume_m3'], 40.0 * 6.0, places=1)


class MergeTest(SimpleTestCase):
    def _merge(self, *objs):
        verts, tris, union, info = so.merge_prisms(list(objs))
        return verts, tris, union, info, so.envelope_report(verts, tris)

    def test_meme_hauteur_mur_commun_disparait(self):
        a = _building(1, _rect(0, 0, 10, 10), 0, 6)
        b = _building(2, _rect(10, 0, 20, 10), 0, 6)
        _v, tris, union, _info, report = self._merge(a, b)
        self.assertTrue(report['closed'])
        self.assertAlmostEqual(report['volume_m3'], 1200.0, places=0)
        self.assertAlmostEqual(union.area, 200.0, places=3)
        self.assertFalse(any(t['group'].startswith('mur_ressaut') for t in tris))
        # Aucun mur à l'intérieur : surface de murs = périmètre de l'union × hauteur.
        self.assertAlmostEqual(report['areas_m2']['mur'], 60.0 * 6.0, places=0)

    def test_hauteurs_differentes_ressaut(self):
        a = _building(1, _rect(0, 0, 10, 10), 0, 6)
        b = _building(2, _rect(10, 0, 15, 10), 0, 3)
        _v, tris, _union, info, report = self._merge(a, b)
        self.assertTrue(report['closed'])
        self.assertAlmostEqual(report['volume_m3'], 600.0 + 150.0, places=0)
        ressaut = [t for t in tris if t['group'].startswith('mur_ressaut')]
        self.assertTrue(ressaut)
        self.assertEqual(info['heights_m'], [3.0, 6.0])

    def test_jonction_en_t(self):
        # Le petit bâtiment touche le milieu d'une façade du grand : le sommet
        # où il s'y raccorde n'existe pas dans l'emprise du grand.
        a = _building(1, _rect(0, 0, 20, 10), 0, 6)
        b = _building(2, _rect(8, 10, 12, 14), 0, 3)
        _v, _t, _u, _i, report = self._merge(a, b)
        self.assertTrue(report['closed'])
        self.assertAlmostEqual(report['volume_m3'], 1200.0 + 48.0, places=0)

    def test_jour_referme(self):
        a = _building(1, _rect(0, 0, 10, 10), 0, 6)
        b = _building(2, _rect(10.2, 0, 20, 10), 0, 6)
        _v, _t, union, _i, report = self._merge(a, b)
        self.assertTrue(report['closed'])
        self.assertAlmostEqual(union.area, 200.0, delta=0.5)

    def test_pied_le_plus_bas(self):
        a = _building(1, _rect(0, 0, 10, 10), 0, 6)
        b = _building(2, _rect(10, 0, 20, 10), 1, 7)
        verts, _t, _u, info, report = self._merge(a, b)
        self.assertTrue(report['closed'])
        self.assertEqual(min(v[2] for v in verts), 0.0)
        self.assertEqual(info['base_z'], 0.0)

    def test_batiments_disjoints_refuses(self):
        a = _building(1, _rect(0, 0, 10, 10))
        b = _building(2, _rect(12, 0, 20, 10))
        with self.assertRaises(so.SceneError):
            so.merge_prisms([a, b])

    def test_enveloppe_du_bati_fusionne(self):
        a = _building(1, _rect(0, 0, 10, 10), 0, 6)
        b = _building(2, _rect(10, 0, 15, 10), 0, 3)
        mv, mt, _u, _i = so.merge_prisms([a, b])
        verts, tris = so.building_envelope_from_mesh(mv, mt, {1, 2}, [a, b])
        groups = {t['group'] for t in tris}
        self.assertIn('toiture_plate', groups)
        self.assertIn('sol', groups)
        self.assertTrue(so.envelope_report(verts, tris)['closed'])


class MitoyenTest(SimpleTestCase):
    def test_mur_le_long_d_un_voisin(self):
        a = _building(1, _rect(0, 0, 10, 10))
        b = _building(2, _rect(10, 0, 20, 10))
        _v, tris = so.building_envelope_from_object(a, [a, b])
        mitoyens = {t['group'] for t in tris if t['group'].endswith('_mitoyen')}
        self.assertEqual(len(mitoyens), 1)

    def test_voisin_retire_ne_compte_pas(self):
        a = _building(1, _rect(0, 0, 10, 10))
        b = _building(2, _rect(10, 0, 20, 10), status=so.STATUS_REMOVED)
        _v, tris = so.building_envelope_from_object(a, [a, b])
        self.assertFalse(any(t['group'].endswith('_mitoyen') for t in tris))


class ProposeSelectionTest(SimpleTestCase):
    def setUp(self):
        # A contient l'origine ; B touche A ; C touche B ; D est loin.
        self.a = _building(1, _rect(-5, -5, 5, 5))
        self.b = _building(2, _rect(5, -5, 12, 5))
        self.c = _building(3, _rect(12.2, -5, 18, 5))
        self.d = _building(4, _rect(60, 60, 70, 70))

    def test_contient_puis_accoles_de_proche_en_proche(self):
        p = so.propose_selection([self.a, self.b, self.c, self.d])
        self.assertEqual((p['mode'], p['seed_id']), ('contains', 1))
        self.assertEqual(p['object_ids'], [1, 2, 3])
        self.assertFalse(p['capped'])

    def test_plafond(self):
        p = so.propose_selection([self.a, self.b, self.c, self.d], max_objects=2)
        self.assertEqual(p['object_ids'], [1, 2])
        self.assertEqual((p['capped'], p['left_out_ids']), (True, [3]))

    def test_plus_proche_signale(self):
        e = _building(5, _rect(6, -3, 12, 3))     # bord à 6 m de l'origine
        p = so.propose_selection([e, self.d])
        self.assertEqual((p['mode'], p['seed_id'], p['seed_distance_m']), ('nearest', 5, 6.0))

    def test_trop_loin_rien_propose(self):
        p = so.propose_selection([self.d])
        self.assertEqual((p['mode'], p['object_ids']), ('none', []))
        self.assertIsNotNone(p['seed_distance_m'])

    def test_objet_retire_ignore(self):
        self.b['status'] = so.STATUS_REMOVED
        p = so.propose_selection([self.a, self.b, self.c])
        self.assertEqual(p['object_ids'], [1])


class ComposeEnvelopeTest(SimpleTestCase):
    def test_seuls_les_actifs_et_terrain_perce(self):
        a = _building(1, _rect(0, 0, 10, 10), status=so.STATUS_STUDIED)
        b = _building(2, _rect(20, 0, 30, 10), status=so.STATUS_REMOVED)
        c = _building(3, _rect(40, 0, 50, 10))
        terrain = so.make_object(4, 'terrain', 'ign', 'Terrain',
                                 [[2, 2, 0], [8, 2, 0], [5, 8, 0], [60, 60, 0], [70, 60, 0], [65, 70, 0]],
                                 [{'v': [0, 1, 2]}, {'v': [3, 4, 5]}])
        env = so.compose_envelope([a, b, c, terrain])
        self.assertEqual({t['obj'] for t in env['triangles']}, {3, 4})
        # Le triangle de terrain sous le bâtiment étudié est retiré, l'autre reste.
        self.assertEqual(sum(t['obj'] == 4 for t in env['triangles']), 1)


class ElevationTest(SimpleTestCase):
    def test_sentinelle_ign_bascule(self):
        response = mock.Mock()
        response.json.return_value = {'elevations': [120.5, -99999]}
        with mock.patch.object(elevation, '_get', return_value=response):
            with self.assertRaises(elevation.ElevationError):
                elevation.fetch_ign_elevations([(47.0, 0.7), (47.001, 0.7)])

    def test_grille_trop_dense(self):
        with self.assertRaises(elevation.ElevationError):
            elevation.terrain_grid_local(250, 2.0)


class GeodataTest(SimpleTestCase):
    def test_reponse_au_plafond_signalee(self):
        warnings = []
        geodata._warn_if_truncated(geodata.MAX_BUILDINGS_PER_REQUEST, "bâtiments", warnings)
        geodata._warn_if_truncated(geodata.MAX_BUILDINGS_PER_REQUEST - 1, "bâtiments", warnings)
        self.assertEqual(len(warnings), 1)

    def test_metropole(self):
        self.assertTrue(geodata.is_in_metropole(47.39, 0.69))       # Tours
        self.assertTrue(geodata.is_in_metropole(42.70, 9.45))       # Bastia
        self.assertFalse(geodata.is_in_metropole(-21.1, 55.5))      # La Réunion
        self.assertFalse(geodata.is_in_metropole(16.24, -61.53))    # Guadeloupe


def _ign_building(lat, lon, half_deg=0.00005, base_z=100.0, height=7.0):
    return {
        'footprint_latlon': [[lat - half_deg, lon - half_deg], [lat - half_deg, lon + half_deg],
                             [lat + half_deg, lon + half_deg], [lat + half_deg, lon - half_deg]],
        'height_m': height, 'approx_height': False, 'base_z': base_z, 'source': 'ign',
    }


class LegacyObjectsTest(SimpleTestCase):
    """Règles du chemin de repli, réseau remplacé par des doublures."""

    def _run(self):
        return services.legacy_objects(47.39, 0.69, 100, 0.0, None, False, False, 10.0,
                                       lambda stage, pct: None)

    def test_batiment_pose_au_sol_de_reference(self):
        with mock.patch.object(elevation, 'ground_altitude', return_value=(98.0, 'ign')), \
                mock.patch.object(geodata, 'fetch_ign_buildings', return_value=[_ign_building(47.39, 0.69)]):
            objects, ground_z, stats, _w = self._run()
        self.assertEqual(ground_z, 98.0)
        self.assertEqual(stats['buildings'], 1)
        building = objects[0]
        self.assertEqual(building['info']['base_z'], 2.0)
        self.assertAlmostEqual(min(v[2] for v in building['vertices']), 2.0)
        self.assertAlmostEqual(max(v[2] for v in building['vertices']), 9.0)

    def test_osm_en_panne_mais_bdtopo_a_repondu(self):
        with mock.patch.object(elevation, 'ground_altitude', return_value=(98.0, 'ign')), \
                mock.patch.object(geodata, 'fetch_ign_buildings', return_value=[]), \
                mock.patch.object(geodata, 'fetch_osm_buildings', side_effect=geodata.GeodataError("Overpass HS.")):
            objects, _g, stats, warnings = self._run()
        self.assertEqual((objects, stats['buildings']), ([], 0))
        self.assertTrue(any('Overpass HS.' in w for w in warnings))

    def test_les_deux_sources_en_panne(self):
        with mock.patch.object(elevation, 'ground_altitude', return_value=(98.0, 'ign')), \
                mock.patch.object(geodata, 'fetch_ign_buildings', side_effect=geodata.GeodataError("IGN HS.")), \
                mock.patch.object(geodata, 'fetch_osm_buildings', side_effect=geodata.GeodataError("Overpass HS.")):
            with self.assertRaises(geodata.GeodataError):
                self._run()


class OrthoDescriptorTest(SimpleTestCase):
    def test_origine_au_centre_de_l_image(self):
        from ..models import ThermalEnvironment
        study = ThermalStudy(pk=7, georef_lat=47.39, georef_lon=0.69, georef_north_offset_deg=0.0)
        env = ThermalEnvironment(generation={'radius_m': 100})
        d = services.ortho_descriptor(study, env)
        self.assertAlmostEqual(d['u'][2], 0.5, places=6)
        self.assertAlmostEqual(d['v'][2], 0.5, places=6)
        # 100 m vers l'est avancent d'environ 100 / (2 × 130) de la largeur de
        # l'image — un peu moins : l'emprise Lambert 93 est tournée de la
        # convergence des méridiens (1,7° à Tours), donc un peu plus large.
        u_east = d['u'][0] * 100 + d['u'][2]
        self.assertAlmostEqual(u_east - 0.5, 100 / 260, delta=0.02)

    def test_hors_metropole_pas_d_orthophoto(self):
        from ..models import ThermalEnvironment
        study = ThermalStudy(pk=7, georef_lat=-21.1, georef_lon=55.5)
        self.assertIsNone(services.ortho_descriptor(study, ThermalEnvironment(generation={'radius_m': 100})))


class GenerationParamsTest(SimpleTestCase):
    def test_controles(self):
        study = ThermalStudy(group_id=1, id_site='S', id_batiment='B', latitude=47.39, longitude=0.69)
        params = services.generation_params(study, 150)
        self.assertEqual((params['lat'], params['lon'], params['radius_m']), (47.39, 0.69, 150.0))
        for radius in (5, 300, 'abc', None):
            with self.assertRaises(services.ServiceError):
                services.generation_params(study, radius)

    def test_sans_point_moyen_et_hors_metropole(self):
        with self.assertRaises(services.ServiceError):
            services.generation_params(ThermalStudy(latitude=None, longitude=None), 100)
        with self.assertRaises(services.ServiceError):
            services.generation_params(ThermalStudy(latitude=-21.1, longitude=55.5), 100)
