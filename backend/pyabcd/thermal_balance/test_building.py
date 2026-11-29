"""Tests du bâtiment (lot 3) — sans base ni réseau, lancés par `manage.py test`.

Baies (`openings`) : façades, pignon relevé, fenêtres régulières, insertion
sans `triangle` et enveloppe toujours close ; configuration
(`building_config`) : contrôle de la saisie, assignation par famille,
`direct_factor` (D3), apports internes (D7), volume. Ce qui écrit en base est
testé dans `test_environment_integration.py`.
"""
import shapely.geometry as sg
from django.test import SimpleTestCase

from . import building_config as bc
from . import observed_env
from . import openings as op
from . import scene_objects as so

CATALOGUE = {
    1: {'name': 'Fenêtre double vitrage', 'is_glazing': True},
    2: {'name': 'Mur', 'is_glazing': False},
    3: {'name': 'Toiture', 'is_glazing': False},
    4: {'name': 'Plancher', 'is_glazing': False},
    # Lot 8 : modèles de rechange pour les surcharges par façade.
    5: {'name': 'Mur béton', 'is_glazing': False},
    6: {'name': 'Triple vitrage', 'is_glazing': True},
}


def _rect(x0, y0, x1, y1):
    return sg.Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])


def _building(oid, poly, z0=0.0, z1=6.0):
    verts, tris = so.prism_solid(poly, z0, z1)
    return so.make_object(oid, 'building', 'bdtopo', 'Bâtiment', verts, tris, poly,
                          {'base_z': z0, 'height_m': z1 - z0, 'roof': 'plat'})


def _base(vertices, triangles):
    return {'vertices': vertices, 'triangles': triangles, 'summary': so.envelope_report(vertices, triangles),
            'info': {}}


def _prism_base(poly=None, z1=8.5, neighbours=()):
    obj = _building(1, poly if poly is not None else _rect(0, 0, 20, 10), 0.0, z1)
    obj['status'] = so.STATUS_STUDIED
    vertices, triangles = so.building_envelope_from_object(obj, [obj, *neighbours])
    return _base(vertices, triangles)


def _gable_base():
    """Maison à pignons comme la rend le chemin LiDAR : sommets de contour
    insérés au droit du faîtage (`roof_surface`), murs nommés par arête
    d'emprise (`_edge_groups_for`) — chaque pignon porte deux bandes."""
    rings3d = [[(0, 0, 6), (10, 0, 6), (10, 3, 9), (10, 6, 6), (0, 6, 6), (0, 3, 9)]]
    original = [[(0, 0), (10, 0), (10, 6), (0, 6)]]
    groups = observed_env._edge_groups_for(rings3d, original)
    _v, tris = so._triangulate_polygon([[(x, y) for x, y, _z in rings3d[0]]])
    verts, triangles = so.solid_mesh(rings3d, [], tris, 0.0, groups)
    return _base(*so.building_envelope_from_mesh(verts, triangles, set(), ()))


def _params(**overrides):
    params = {**bc.DEFAULT_PARAMS, 'glazing_model_id': 1, 'wall_model_id': 2, 'roof_model_id': 3,
              'floor_model_id': 4}
    params.update(overrides)
    return bc.validate_params(params, CATALOGUE)


def _volume_25d(vertices, triangles):
    """Formule de `mode-simplifie.component.ts` : Σ aire projetée × hauteur du
    centre au-dessus de la base, sur les triangles de toiture."""
    base = min(v[2] for v in vertices)
    volume = 0.0
    for t in triangles:
        if not (t.get('group') or '').startswith('toiture'):
            continue
        a, b, c = (vertices[i] for i in t['v'])
        projected = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2.0
        volume += projected * ((a[2] + b[2] + c[2]) / 3.0 - base)
    return volume


class FacadeTest(SimpleTestCase):
    def test_prisme_quatre_facades(self):
        base = _prism_base()
        planes = op.facade_planes(base['vertices'], base['triangles'])
        self.assertEqual(sorted(planes), ['mur_1', 'mur_2', 'mur_3', 'mur_4'])
        self.assertAlmostEqual(planes['mur_1']['area'], 20 * 8.5, places=3)
        self.assertAlmostEqual(planes['mur_1']['outline'].area, 20 * 8.5, places=3)

    def test_mitoyen_exclu(self):
        neighbour = _building(2, _rect(20, 0, 30, 10))
        base = _prism_base(neighbours=[neighbour])
        planes = op.facade_planes(base['vertices'], base['triangles'])
        self.assertEqual(len(planes), 3)
        self.assertTrue(all(not g.endswith('_mitoyen') for g in planes))

    def test_pignon_une_seule_facade_pointe_comprise(self):
        # Le mur est (x = 10) porte deux bandes jusqu'à la pointe à 9 m.
        base = _gable_base()
        east = [t for t in base['triangles'] if t['group'] == 'mur_2']
        self.assertEqual(len(east), 4)
        planes = op.facade_planes(base['vertices'], base['triangles'])
        plane = planes['mur_2']
        self.assertAlmostEqual(plane['area'], 6 * 6 + 0.5 * 6 * 3, places=3)
        self.assertAlmostEqual(plane['outline'].area, 45.0, places=3)
        self.assertAlmostEqual(plane['height'], 9.0, places=6)
        self.assertEqual(op.facade_orientation(op.facade_azimuth(plane)), 'E')


class SyntheticOpeningsTest(SimpleTestCase):
    def _obtained(self, ratio):
        base = _prism_base()
        planes = op.facade_planes(base['vertices'], base['triangles'])
        pl = planes['mur_1']
        requested = op.synthetic_openings(pl, ratio)
        _v, _t, inserted, _reason = op.insert_openings(
            base['vertices'], base['triangles'], 'mur_1', pl, requested, 1)
        self.assertEqual(len(inserted), len(requested), "toutes les baies demandées doivent tenir")
        return sum((o['s1'] - o['s0']) * (o['t1'] - o['t0']) for o in inserted) / pl['area']

    def test_obtenu_croissant_jusqu_a_60(self):
        # L'original recouvrait ses propres fenêtres au-delà de ~40 % :
        # 60 % demandés donnaient moins que 40 %.
        obtained = [self._obtained(r) for r in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6)]
        self.assertEqual(obtained, sorted(obtained))
        self.assertGreater(obtained[-1], 0.5)
        for wanted, got in zip((0.1, 0.2, 0.3, 0.4), obtained):
            self.assertAlmostEqual(got, wanted, delta=0.05)

    def test_fenetres_disjointes_dans_le_mur(self):
        base = _prism_base()
        pl = op.facade_planes(base['vertices'], base['triangles'])['mur_1']
        rects = [sg.box(o['s0'], o['t0'], o['s1'], o['t1']) for o in op.synthetic_openings(pl, 0.6)]
        core = pl['outline'].buffer(-op.EDGE_MARGIN_M)
        self.assertTrue(all(core.contains(r) for r in rects))
        for i, a in enumerate(rects):
            for b in rects[i + 1:]:
                self.assertGreaterEqual(a.distance(b), op.WINDOW_GAP_M - 1e-6)

    def test_mur_etroit_sans_baie(self):
        base = _prism_base(_rect(0, 0, 20, 1.5))
        pl = op.facade_planes(base['vertices'], base['triangles'])['mur_2']
        self.assertEqual(op.synthetic_openings(pl, 0.4), [])

    def test_ratio_nul(self):
        base = _prism_base()
        pl = op.facade_planes(base['vertices'], base['triangles'])['mur_1']
        self.assertEqual(op.synthetic_openings(pl, 0.0), [])


class TrameOpeningsTest(SimpleTestCase):
    """Taux de 60 à 100 % : la trame de façade rideau.

    Ce que ces tests tiennent, et qui est le point de tout le mode : au-delà
    du seuil, le taux demandé est **exactement** obtenu sur un mur
    rectangulaire, et quand la géométrie ne peut pas le porter, le maximum est
    posé et la saturation est DITE."""

    def _plane(self, base=None, group='mur_1'):
        base = base if base is not None else _prism_base()
        return base, op.facade_planes(base['vertices'], base['triangles'])[group]

    def _inserted(self, ratio, base=None, group='mur_1', buried=0.0):
        """(demandées, insérées, taux obtenu) — le taux est mesuré sur les
        baies réellement entrées dans le maillage, comme le fait le rapport."""
        base, pl = self._plane(base, group)
        requested = op.synthetic_openings(pl, ratio, t_min=buried)
        _v, _t, inserted, _reason = op.insert_openings(
            base['vertices'], base['triangles'], group, pl, requested, 1)
        glazed = sum((o['s1'] - o['s0']) * (o['t1'] - o['t0']) for o in inserted)
        return requested, inserted, glazed / op._area_above(pl['outline'], buried)

    def test_taux_exactement_obtenu(self):
        for ratio in (0.65, 0.7, 0.8, 0.9):
            with self.subTest(ratio=ratio):
                requested, inserted, obtained = self._inserted(ratio)
                self.assertEqual(len(inserted), len(requested),
                                 "une baie de trame ne doit être ni rognée ni écartée")
                self.assertAlmostEqual(obtained, ratio, delta=0.01)

    def test_cent_pour_cent_sature_et_le_dit(self):
        # 100 % n'est pas atteignable : il faut un cadre opaque. La trame est
        # posée à son maximum, `saturated` le signale, et le taux obtenu ne
        # tombe pas pour autant — c'est tout ce qu'on peut faire d'honnête.
        _base, pl = self._plane()
        plan = op.trame_plan(pl, 1.0)
        self.assertTrue(plan['saturated'])
        self.assertGreater(plan['ratio_max'], 0.9)
        self.assertLess(plan['ratio_max'], 1.0)
        _req, _ins, obtained = self._inserted(1.0)
        self.assertAlmostEqual(obtained, plan['ratio_max'], delta=0.01)

    def test_motif_regulier_trumeaux_et_bandeaux(self):
        _base, pl = self._plane()
        plan = op.trame_plan(pl, 0.75)
        baies = op.trame_openings(pl, plan)
        self.assertEqual(len(baies), plan['rows'] * plan['cols'])
        self.assertEqual(len({round(o['s1'] - o['s0'], 3) for o in baies}), 1)
        self.assertEqual(len({round(o['t1'] - o['t0'], 3) for o in baies}), 1)
        core = pl['outline'].buffer(-op.TRAME_EDGE_M)
        rects = [sg.box(o['s0'], o['t0'], o['s1'], o['t1']) for o in baies]
        for i, a in enumerate(rects):
            self.assertTrue(core.contains(a.buffer(-1e-6)))
            for b in rects[i + 1:]:
                self.assertGreaterEqual(a.distance(b), op.TRAME_BAND_MIN_M - 1e-3)

    def test_bascule_au_dela_de_soixante(self):
        # À 60 %, le chemin historique, qui sature sous la demande ; juste
        # au-dessus, la trame, qui la tient. La petite discontinuité du taux
        # obtenu au seuil est assumée : c'est le prix du changement de motif.
        _r1, _i1, a_60 = self._inserted(0.60)
        _r2, _i2, a_61 = self._inserted(0.61)
        self.assertLess(a_60, 0.58)
        self.assertAlmostEqual(a_61, 0.61, delta=0.01)

    def test_sous_le_seuil_la_fenetre_type_est_intacte(self):
        _base, pl = self._plane()
        baies = op.synthetic_openings(pl, 0.3)
        self.assertTrue(baies)
        self.assertEqual({(round(o['s1'] - o['s0'], 3), round(o['t1'] - o['t0'], 3))
                          for o in baies},
                         {(op.WINDOW_W_M, op.WINDOW_H_M)})

    def test_enveloppe_close_a_quatre_vingt_dix(self):
        # Le vrai risque du mode : des trous qui couvrent presque tout le mur,
        # triangulés par earcut. Une enveloppe qui ne se referme pas fait
        # refuser la configuration (`configure`), donc ce test garde le mode.
        base = _prism_base()
        vertices, triangles, facades = bc.apply_openings(
            base['vertices'], base['triangles'], 0.9, 1)
        report = so.envelope_report(vertices, triangles)
        self.assertTrue(report['closed'])
        self.assertAlmostEqual(report['volume_m3'], base['summary']['volume_m3'], places=1)
        self.assertTrue(all(f['status'] == 'ok' for f in facades))
        self.assertAlmostEqual(report['areas_m2']['mur'] + report['areas_m2']['vitrage'],
                               base['summary']['areas_m2']['mur'], delta=0.2)

    def test_pignon_trame_reste_clos(self):
        base = _gable_base()
        vertices, triangles, facades = bc.apply_openings(
            base['vertices'], base['triangles'], 0.8, 1)
        self.assertTrue(so.envelope_report(vertices, triangles)['closed'])
        east = next(f for f in facades if f['group'] == 'mur_2')
        self.assertEqual(east['status'], 'ok')
        self.assertGreater(east['inserted'], 0)
        # La pointe écarte des baies : l'obtenu est inférieur au demandé, et
        # jamais supérieur — c'est ce que le rapport doit montrer.
        self.assertLessEqual(east['glazed_ratio'], 0.8 + 1e-6)
        self.assertLessEqual(east['trame']['ratio_max_pct'], 100.0)

    def test_cote_denterrement_respectee(self):
        _req, inserted, obtained = self._inserted(0.8, buried=2.0)
        self.assertTrue(inserted)
        self.assertTrue(all(o['t0'] >= 2.0 - 1e-6 for o in inserted))
        self.assertAlmostEqual(obtained, 0.8, delta=0.01)

    def test_mur_etroit_une_seule_baie_pleine_hauteur(self):
        # 1,5 m de large : aucune fenêtre type n'y tient (deux baies de 1,2 m
        # ne rentrent pas, une seule ne fait pas le taux), mais une trame d'une
        # baie unique, oui.
        base = _prism_base(_rect(0, 0, 20, 1.5))
        pl = op.facade_planes(base['vertices'], base['triangles'])['mur_2']
        self.assertEqual(op.synthetic_openings(pl, 0.4), [])
        plan = op.trame_plan(pl, 0.8)
        self.assertEqual((plan['rows'], plan['cols']), (1, 1))
        self.assertTrue(plan['saturated'])
        self.assertEqual(len(op.trame_openings(pl, plan)), 1)

    def test_rapport_de_trame_par_facade(self):
        base = _prism_base()
        _v, _t, facades = bc.apply_openings(base['vertices'], base['triangles'], 0.8, 1)
        for f in facades:
            with self.subTest(facade=f['group']):
                trame = f['trame']
                self.assertIsNotNone(trame)
                self.assertEqual(trame['windows'], trame['rows'] * trame['cols'])
                self.assertEqual(trame['edge_m'], op.TRAME_EDGE_M)
                self.assertAlmostEqual(f['glazed_ratio'], 0.8, delta=0.01)
        _v, _t, sous_le_seuil = bc.apply_openings(base['vertices'], base['triangles'], 0.3, 1)
        self.assertTrue(all(f['trame'] is None for f in sous_le_seuil))

    def test_saturation_rapportee_par_configure(self):
        env = bc.configure(_prism_base(), _params(glazing_pct=100))
        report = env['openings']
        self.assertEqual(sorted(report['trame_saturated']),
                         ['mur_1', 'mur_2', 'mur_3', 'mur_4'])
        self.assertGreater(report['obtained_pct'], 90.0)
        self.assertLess(report['obtained_pct'], 100.0)


class WallTriangulationTest(SimpleTestCase):
    def test_baies_alignees_sans_jonction_en_t(self):
        # Constaté sur le devbox le 2026-10-06 : avec des baies d'une même
        # rangée, earcut laissait une arête traverser un coin de baie.
        outer = [(0, 0), (12, 0), (12, 3), (0, 3)]
        holes = [[(x, 1), (x, 2), (x + 2, 2), (x + 2, 1)] for x in (1, 4, 7)]
        rings = [outer] + holes
        verts, tris = op._triangulate_wall(rings)
        count = {}
        for t in tris:
            for u, v in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
                key = (min(int(u), int(v)), max(int(u), int(v)))
                count[key] = count.get(key, 0) + 1
        boundary, start = set(), 0
        for ring in rings:
            n = len(ring)
            boundary |= {(min(start + k, start + (k + 1) % n), max(start + k, start + (k + 1) % n))
                         for k in range(n)}
            start += n
        self.assertEqual({e for e, c in count.items() if c == 1}, boundary)
        self.assertTrue(all(c in (1, 2) for c in count.values()))
        self.assertAlmostEqual(sum(abs((verts[b][0] - verts[a][0]) * (verts[c][1] - verts[a][1])
                                       - (verts[b][1] - verts[a][1]) * (verts[c][0] - verts[a][0])) / 2
                                   for a, b, c in tris), 36.0 - 3 * 2.0)


class InsertOpeningsTest(SimpleTestCase):
    def test_enveloppe_close_et_groupes(self):
        base = _prism_base()
        vertices, triangles, facades = bc.apply_openings(base['vertices'], base['triangles'], 0.3, 1)
        report = so.envelope_report(vertices, triangles)
        self.assertTrue(report['closed'])
        self.assertAlmostEqual(report['volume_m3'], base['summary']['volume_m3'], places=1)
        groups = {t['group'] for t in triangles}
        self.assertTrue({'vitrage_1', 'vitrage_2', 'vitrage_3', 'vitrage_4'} <= groups)
        # La surface comptée au rapport est celle des triangles de vitrage.
        self.assertAlmostEqual(report['areas_m2']['vitrage'], sum(f['glazed_m2'] for f in facades), delta=0.2)
        self.assertAlmostEqual(report['areas_m2']['mur'] + report['areas_m2']['vitrage'],
                               base['summary']['areas_m2']['mur'], delta=0.2)

    def test_pignon_perce_reste_clos(self):
        base = _gable_base()
        vertices, triangles, facades = bc.apply_openings(base['vertices'], base['triangles'], 0.3, 1)
        self.assertTrue(so.envelope_report(vertices, triangles)['closed'])
        east = next(f for f in facades if f['group'] == 'mur_2')
        self.assertEqual(east['status'], 'ok')
        self.assertGreater(east['inserted'], 0)

    def test_cour_interieure_vitree(self):
        poly = sg.Polygon([(0, 0), (30, 0), (30, 30), (0, 30)], [[(10, 10), (10, 20), (20, 20), (20, 10)]])
        base = _prism_base(poly, z1=6.0)
        vertices, triangles, facades = bc.apply_openings(base['vertices'], base['triangles'], 0.25, 1)
        self.assertTrue(so.envelope_report(vertices, triangles)['closed'])
        self.assertEqual(len(facades), 8)
        self.assertTrue(all(f['inserted'] > 0 for f in facades))

    def test_ressaut_vitre_sous_son_propre_nom(self):
        objs = [_building(1, _rect(0, 0, 10, 10), 0, 9), _building(2, _rect(10, 0, 20, 10), 0, 3)]
        mv, mt, _poly, _info = so.merge_prisms(objs)
        base = _base(*so.building_envelope_from_mesh(mv, mt, {1, 2}, ()))
        vertices, triangles, facades = bc.apply_openings(base['vertices'], base['triangles'], 0.3, 1)
        self.assertTrue(so.envelope_report(vertices, triangles)['closed'])
        groups = {t['group'] for t in triangles}
        self.assertIn('vitrage_ressaut_1', groups)
        self.assertIn('mur_ressaut_1', [f['group'] for f in facades])

    def test_base_inchangee(self):
        base = _prism_base()
        before = (len(base['vertices']), [dict(t) for t in base['triangles']])
        bc.configure(base, _params(glazing_pct=40))
        self.assertEqual(before, (len(base['vertices']), base['triangles']))


class ConfigureTest(SimpleTestCase):
    def test_assignation_par_famille(self):
        neighbour = _building(2, _rect(20, 0, 30, 10))
        base = _prism_base(neighbours=[neighbour])
        env = bc.configure(base, _params(glazing_pct=25, protected_pct=40))
        self.assertTrue(env['summary']['closed'])
        expected = {'vitrage': 1, 'mur': 2, 'toiture': 3, 'sol': 4}
        for t in env['triangles']:
            family = bc.family_of(t['group'])
            self.assertEqual(t['paroi_model_id'], expected[family], t['group'])
            if family == 'vitrage':
                self.assertAlmostEqual(t['direct_factor'], 0.6)
            else:
                self.assertNotIn('direct_factor', t)
            if family == 'sol':
                self.assertEqual(t['boundary'], 'ground')
        self.assertEqual(env['openings']['unassigned_groups'], [])
        # Pas de vitrage sur le mitoyen, qui garde son modèle de mur.
        self.assertEqual(len(env['openings']['mitoyen_walls']), 1)
        self.assertFalse(any(t['group'].startswith('vitrage_') and 'mitoyen' in t['group']
                             for t in env['triangles']))
        self.assertEqual(len(env['openings']['facades']), 3)

    def test_obtenu_rapporte(self):
        env = bc.configure(_prism_base(), _params(glazing_pct=30))
        report = env['openings']
        self.assertEqual(report['requested_pct'], 30.0)
        self.assertAlmostEqual(report['obtained_pct'], 30.0, delta=5.0)
        self.assertEqual(report['windows'], sum(f['inserted'] for f in report['facades']))
        self.assertTrue(all(f['status'] == 'ok' for f in report['facades']))

    def test_sans_vitrage(self):
        env = bc.configure(_prism_base(), _params(glazing_pct=0, glazing_model_id=None))
        self.assertFalse(any(t['group'].startswith('vitrage_') for t in env['triangles']))
        self.assertTrue(all(f['status'] == 'sans_vitrage' for f in env['openings']['facades']))
        self.assertEqual(env['openings']['obtained_pct'], 0.0)

    def test_interieur(self):
        base = _prism_base()   # 20 × 10 × 8,5 m : 1 700 m³, trois niveaux
        env = bc.configure(base, _params(ventilation={'mode': 'rate', 'rate_vol_h': 0.5, 'heat_recovery': 0.75},
                                         c_vol_j_m3k=1500, internal_gains_w_m2=4))
        interior = env['interior']
        self.assertAlmostEqual(interior['volume_m3'], 1700.0, places=1)
        self.assertAlmostEqual(interior['debit_vent_m3h'], 850.0, places=1)
        self.assertEqual(interior['eta_recup_vent'], 0.75)
        self.assertAlmostEqual(interior['c_air_int'], 1500 * 1700.0, places=0)
        self.assertEqual(interior['storeys_estimated'], 3)
        self.assertTrue(interior['reference_area_estimated'])
        self.assertAlmostEqual(interior['reference_area_m2'], 600.0, places=1)
        self.assertAlmostEqual(interior['apports_internes_w'], 2400.0, places=1)

    def test_debit_et_surface_saisis(self):
        env = bc.configure(_prism_base(), _params(ventilation={'mode': 'flow', 'flow_m3h': 300},
                                                  internal_gains_w_m2=5, reference_area_m2=450))
        self.assertEqual(env['interior']['debit_vent_m3h'], 300.0)
        self.assertFalse(env['interior']['reference_area_estimated'])
        self.assertAlmostEqual(env['interior']['apports_internes_w'], 2250.0)

    def test_apports_nuls_par_defaut(self):
        env = bc.configure(_prism_base(), _params())
        self.assertEqual(env['interior']['apports_internes_w'], 0.0)

    def test_volume_trimesh_egal_a_la_formule_du_mode_simplifie(self):
        objs = [_building(1, _rect(0, 0, 10, 10), 0, 9), _building(2, _rect(10, 0, 20, 10), 0, 3)]
        mv, mt, _poly, _info = so.merge_prisms(objs)
        for base in (_prism_base(), _gable_base(), _base(mv, mt)):
            self.assertAlmostEqual(base['summary']['volume_m3'],
                                   _volume_25d(base['vertices'], base['triangles']), delta=0.1)


class ValidateParamsTest(SimpleTestCase):
    def test_refus(self):
        cases = [
            # La borne est 100 % depuis la trame : 61 % est désormais valide.
            {'glazing_pct': 101},
            {'glazing_pct': -1},
            {'glazing_pct': 'beaucoup'},
            {'protected_pct': -1},
            {'glazing_model_id': 2},                 # paroi opaque à la place d'un vitrage
            {'wall_model_id': 1},                    # vitrage à la place d'un mur
            {'roof_model_id': 404},
            {'floor_model_id': None},
            {'ventilation': {'mode': 'flow', 'flow_m3h': None}},
            {'ventilation': {'mode': 'x'}},
            {'ventilation': {'mode': 'rate', 'rate_vol_h': 11}},
            {'ventilation': {'mode': 'rate', 'rate_vol_h': 0.5, 'heat_recovery': 0.99}},
            {'c_vol_j_m3k': 10},
            {'internal_gains_w_m2': 80},
            {'reference_area_m2': 0},
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(bc.ConfigError):
                _params(**case)

    def test_vitrage_facultatif_sans_baie(self):
        params = _params(glazing_pct=0, glazing_model_id=None)
        self.assertIsNone(params['glazing_model_id'])
        with self.assertRaises(bc.ConfigError):
            _params(glazing_pct=10, glazing_model_id=None)

    def test_valeurs_par_defaut(self):
        params = _params()
        self.assertEqual(params['internal_gains_w_m2'], 0.0)
        self.assertEqual(params['ventilation']['heat_recovery'], 0.0)
        self.assertIsNone(params['reference_area_m2'])
        self.assertNotIn('inconnu', bc.validate_params({**_params(), 'inconnu': 1}, CATALOGUE))
        # Lot 8 : les deux clés nouvelles survivent au filtre de validate_params.
        self.assertEqual(params['overrides'], {})
        self.assertIsNone(params['max_edge_m'])


class OverridesTest(SimpleTestCase):
    """Lot 8 (D10/D11) : surcharges par groupe de façade."""

    def test_refus(self):
        cases = [
            {'vitrage_1': {'glazing_model_id': 6}},      # le vitrage hérite de son mur
            {'porte_1': {'wall_model_id': 5}},           # famille hors mur/toiture/sol
            {'mur_1': {'alpha_ext': 0.5}},               # champ d'une autre famille
            {'mur_1': {'inconnu': 1}},
            {'mur_1': 'pas un objet'},
            {'mur_2_mitoyen': {'glazing_pct': 20}},      # un mitoyen ne porte pas de baie (D6)
            {'toiture_plate': {'alpha_ext': 1.2}},       # hors bornes
            {'mur_1': {'wall_model_id': 1}},             # vitrage à la place d'un mur
            {'mur_1': {'glazing_model_id': 2}},          # paroi opaque à la place d'un vitrage
            {'sol': {'floor_model_id': 404}},
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(bc.ConfigError):
                _params(overrides=case)

    def test_champ_vide_retire(self):
        params = _params(overrides={'mur_1': {'wall_model_id': None, 'glazing_pct': ''}, 'sol': {}})
        self.assertEqual(params['overrides'], {})

    def test_vitrage_global_requis_si_facade_vitree(self):
        with self.assertRaises(bc.ConfigError):
            _params(glazing_pct=0, glazing_model_id=None, overrides={'mur_1': {'glazing_pct': 30}})
        params = _params(glazing_pct=0, glazing_model_id=None,
                         overrides={'mur_1': {'glazing_pct': 30, 'glazing_model_id': 6}})
        self.assertEqual(params['overrides']['mur_1']['glazing_model_id'], 6)

    def test_assignation_surchargee(self):
        env = bc.configure(_prism_base(), _params(
            glazing_pct=20, protected_pct=0,
            overrides={'mur_1': {'wall_model_id': 5, 'glazing_pct': 40, 'protected_pct': 50,
                                 'glazing_model_id': 6}},
        ))
        self.assertTrue(env['summary']['closed'])
        for t in env['triangles']:
            group = t['group']
            if group == 'mur_1':
                self.assertEqual(t['paroi_model_id'], 5)
            elif group.startswith('mur_'):
                self.assertEqual(t['paroi_model_id'], 2)
            elif group == 'vitrage_1':
                self.assertEqual(t['paroi_model_id'], 6)
                self.assertAlmostEqual(t['direct_factor'], 0.5)
            elif group.startswith('vitrage_'):
                self.assertEqual(t['paroi_model_id'], 1)
                self.assertAlmostEqual(t['direct_factor'], 1.0)
        by_group = {f['group']: f for f in env['openings']['facades']}
        self.assertEqual(by_group['mur_1']['requested_pct'], 40.0)
        self.assertEqual(by_group['mur_1']['overridden'],
                         ['glazing_model_id', 'glazing_pct', 'protected_pct', 'wall_model_id'])
        self.assertEqual(by_group['mur_2']['requested_pct'], 20.0)
        self.assertEqual(by_group['mur_2']['overridden'], [])
        # Le mur surchargé à 40 % porte plus de vitrage que son opposé à 20 %.
        self.assertGreater(by_group['mur_1']['glazed_m2'], by_group['mur_3']['glazed_m2'])
        self.assertEqual(env['openings']['orphan_overrides'], [])
        # Le compte rendu dit, façade par façade, le facteur que le solveur lira.
        self.assertEqual(by_group['mur_1']['protected_pct'], 50.0)
        self.assertAlmostEqual(by_group['mur_1']['direct_factor'], 0.5)
        self.assertAlmostEqual(by_group['mur_2']['direct_factor'], 1.0)
        self.assertAlmostEqual(env['openings']['direct_factor'], 1.0)
        self.assertTrue(env['openings']['direct_factor_varies'])

    def test_facteur_direct_uniforme_sans_surcharge(self):
        env = bc.configure(_prism_base(), _params(glazing_pct=20, protected_pct=30))
        for fac in env['openings']['facades']:
            self.assertAlmostEqual(fac['direct_factor'], 0.7)
        self.assertFalse(env['openings']['direct_factor_varies'])

    def test_alpha_ext_toiture(self):
        base = _prism_base()
        roof_group = next(t['group'] for t in base['triangles'] if t['group'].startswith('toiture'))
        env = bc.configure(base, _params(overrides={roof_group: {'alpha_ext': 0.85}}))
        roof = [t for t in env['triangles'] if t['group'] == roof_group]
        self.assertTrue(roof)
        self.assertTrue(all(t.get('alpha_ext') == 0.85 for t in roof))
        self.assertTrue(all('alpha_ext' not in t or t['alpha_ext'] is None
                            for t in env['triangles'] if not t['group'].startswith('toiture')))

    def test_mitoyen_modele_admis(self):
        neighbour = _building(2, _rect(20, 0, 30, 10))
        base = _prism_base(neighbours=[neighbour])
        mitoyen = next(t['group'] for t in base['triangles'] if t['group'].endswith('_mitoyen'))
        env = bc.configure(base, _params(overrides={mitoyen: {'wall_model_id': 5}}))
        walls = [t for t in env['triangles'] if t['group'] == mitoyen]
        self.assertTrue(all(t['paroi_model_id'] == 5 for t in walls))

    def test_orpheline_rapportee(self):
        env = bc.configure(_prism_base(), _params(overrides={'mur_99': {'wall_model_id': 5}}))
        self.assertEqual(env['openings']['orphan_overrides'], ['mur_99'])
        self.assertFalse(any(t['paroi_model_id'] == 5 for t in env['triangles']))


class RefineTest(SimpleTestCase):
    """Lot 8 (D12) : maille maximale, raffinement après baies et assignation."""

    def test_bornes(self):
        for value in (0.4, 60, 'fin'):
            with self.subTest(value=value), self.assertRaises(bc.ConfigError):
                _params(max_edge_m=value)

    def test_sans_raffinement_rapport_none(self):
        env = bc.configure(_prism_base(), _params())
        self.assertIsNone(env['openings']['refine'])

    def test_raffinement_applique(self):
        env = bc.configure(_prism_base(), _params(glazing_pct=20, protected_pct=30, max_edge_m=3.0))
        refine = env['openings']['refine']
        self.assertEqual(refine['max_edge_m'], 3.0)
        self.assertGreater(refine['triangles_after'], refine['triangles_before'])
        self.assertEqual(refine['triangles_after'], len(env['triangles']))
        self.assertTrue(env['summary']['closed'])
        vertices = env['vertices']
        for t in env['triangles']:
            # Aucun côté au-delà de la maille demandée.
            a, b, c = (vertices[i] for i in t['v'])
            for p, q in ((a, b), (b, c), (c, a)):
                self.assertLessEqual(sum((x - y) ** 2 for x, y in zip(p, q)) ** 0.5, 3.0 + 1e-6)
            # Les enfants héritent du modèle et du direct_factor du parent.
            self.assertIsNotNone(t['paroi_model_id'])
            if bc.family_of(t['group']) == 'vitrage':
                self.assertAlmostEqual(t['direct_factor'], 0.7)
            if bc.family_of(t['group']) == 'sol':
                self.assertEqual(t['boundary'], 'ground')

    def test_plafond_refuse_avec_le_compte(self):
        # Le plafond vient de l'appelant (réglage d'administration, lot 10) :
        # un plafond serré fait refuser le raffinement avec le compte. Maille
        # de 3 m, dont test_raffinement_applique prouve qu'elle reste sous la
        # limite de `geometry` — constaté sur le devbox (2026-10-07) : 0,5 m
        # sur ce prisme dépasse les 20 000 triangles de `geometry` AVANT le
        # plafond du solveur (la bissection par le plus long côté produit
        # bien plus que le ratio des aires ne le laissait croire).
        with self.assertRaises(bc.ConfigError) as ctx:
            bc.configure(_prism_base(), _params(max_edge_m=3.0), max_triangles=200)
        self.assertIn('plafond', str(ctx.exception))

    def test_plafond_par_defaut_architecture(self):
        # Sans plafond fourni, c'est celui de l'architecture qui s'applique.
        from .simulation import MAX_TRIANGLES
        from .geometry import MAX_TRIANGLES as GEOMETRY_MAX
        from .shadow import MAX_TRIANGLES_FOR_SHADOW
        self.assertEqual(MAX_TRIANGLES, 200_000)
        # Un seul plafond d'architecture : géométrie, ombrage et calcul.
        self.assertEqual((GEOMETRY_MAX, MAX_TRIANGLES_FOR_SHADOW), (MAX_TRIANGLES, MAX_TRIANGLES))
        env = bc.configure(_prism_base(), _params(max_edge_m=3.0))
        self.assertLessEqual(env['openings']['refine']['triangles_after'], MAX_TRIANGLES)

    def test_hors_limite_geometrie_dit_quoi_faire(self):
        # Le refus de `geometry` en plein raffinement est enveloppé en
        # ConfigError et dit d'augmenter la maille (constaté sur le devbox,
        # 2026-10-07). À 200 000, ce prisme ne l'atteint plus à 0,5 m : la
        # limite est rabaissée le temps du test, qui porte sur le message.
        from unittest import mock
        from . import geometry
        with mock.patch.object(geometry, 'MAX_TRIANGLES', 20_000), \
                self.assertRaises(bc.ConfigError) as ctx:
            bc.configure(_prism_base(), _params(max_edge_m=0.5))
        self.assertIn('augmenter la taille maximale', str(ctx.exception))


class GroundParamsTest(SimpleTestCase):
    """Lot 11 : saisie du sol — type, couplage, vide sanitaire, enterrement."""

    def test_defauts(self):
        params = _params()
        self.assertEqual(params['soil_type'], 'inconnu')
        self.assertEqual(params['ground_coupling'], 'terre_plein')
        self.assertIsNone(params['crawl_height_m'])
        self.assertEqual(params['buried_depth_m'], 0.0)

    def test_refus(self):
        cases = [
            {'soil_type': 'granite'},
            {'ground_coupling': 'pilotis'},
            {'ground_coupling': 'vide_sanitaire'},                       # hauteur et muret requis
            {'ground_coupling': 'vide_sanitaire', 'crawl_height_m': 0.6,
             'crawl_wall_model_id': 1},                                  # vitrage en muret
            {'ground_coupling': 'vide_sanitaire', 'crawl_height_m': 3.0,
             'crawl_wall_model_id': 2},                                  # hauteur hors bornes
            {'buried_depth_m': -1},
            {'buried_depth_m': 12},
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(bc.ConfigError):
                _params(**case)

    def test_vide_sanitaire_valide(self):
        params = _params(ground_coupling='vide_sanitaire', crawl_height_m=0.6,
                         crawl_vent_vol_h=4.0, crawl_wall_model_id=2)
        self.assertEqual(params['crawl_height_m'], 0.6)
        self.assertEqual(params['crawl_wall_model_id'], 2)
        # En terre-plein, les champs du vide sont remis à None.
        params = _params(crawl_height_m=0.6, crawl_wall_model_id=2)
        self.assertIsNone(params['crawl_height_m'])
        self.assertIsNone(params['crawl_wall_model_id'])

    def test_enveloppe_porte_le_sol(self):
        env = bc.configure(_prism_base(), _params(soil_type='roche', buried_depth_m=1.2))
        self.assertEqual(env['ground'], {
            'soil_type': 'roche', 'coupling': 'terre_plein', 'crawl_height_m': None,
            'crawl_vent_vol_h': None, 'crawl_wall_model_id': None, 'buried_depth_m': 1.2,
        })
        self.assertEqual(env['openings']['ground']['soil_type'], 'roche')

    def test_enterrement_total_refuse(self):
        with self.assertRaises(bc.ConfigError) as ctx:
            bc.configure(_prism_base(), _params(buried_depth_m=9.0))
        self.assertIn('hauteur', str(ctx.exception))


class BuriedOpeningsTest(SimpleTestCase):
    """Lot 11 (D22, arbitré) : les baies se posent au-dessus de la cote."""

    def test_aucune_baie_sous_la_cote(self):
        buried = 2.0
        env = bc.configure(_prism_base(), _params(glazing_pct=30, buried_depth_m=buried))
        glazing = [t for t in env['triangles'] if t['group'].startswith('vitrage_')]
        self.assertTrue(glazing)
        z_min = min(env['vertices'][i][2] for t in glazing for i in t['v'])
        self.assertGreaterEqual(z_min, buried - 1e-6)
        for facade in env['openings']['facades']:
            self.assertEqual(facade['buried_m'], 2.0)

    def test_cible_sur_la_surface_restante(self):
        # Même pourcentage demandé : enterré, la surface de référence est
        # celle au-dessus de la cote, donc MOINS de vitrage posé qu'à nu.
        plain = bc.configure(_prism_base(), _params(glazing_pct=30))
        buried = bc.configure(_prism_base(), _params(glazing_pct=30, buried_depth_m=2.0))
        self.assertLess(buried['openings']['glazed_m2'], plain['openings']['glazed_m2'])
        self.assertGreater(buried['openings']['glazed_m2'], 0.0)

    def test_sans_enterrement_inchange(self):
        before = bc.configure(_prism_base(), _params(glazing_pct=25))
        self.assertTrue(all(f['buried_m'] == 0.0 for f in before['openings']['facades']))


def _row(placement='explicite', sill=1.0, height=1.35, width=1.2, **extra):
    row = {'placement': placement, 'sill_m': sill, 'height_m': height, 'width_m': width}
    row.update(extra)
    return row


class LayoutTest(SimpleTestCase):
    """Lot 14 (D29) : fenêtres posées à la main — refusées, jamais rognées.

    `_prism_base()` : `mur_1` est le mur de 20 m (8,5 m de haut), son cœur
    va de 0,3 à 19,7 m en s et de 0,3 à 8,2 m en t."""

    TWO_ROWS = {'rows': [
        _row('reparti', sill=0.9, count=5),
        _row('explicite', sill=3.7, width=[1.2, 2.0], s0_m=[2.0, 10.0]),
    ]}

    def _plane(self, base, group='mur_1'):
        return op.facade_planes(base['vertices'], base['triangles'])[group]

    def _refusal(self, base, layout, group='mur_1', **params):
        with self.assertRaises(bc.ConfigError) as ctx:
            bc.configure(base, _params(overrides={group: {'layout': layout}}, **params))
        return str(ctx.exception)

    def test_forme_refusee(self):
        cases = [
            {},
            {'rows': []},
            {'rows': [_row(s0_m=[1.0])], 'glazing_pct': 20},              # champ non admis
            {'rows': [_row('ailleurs', s0_m=[1.0])]},
            {'rows': [_row('reparti', count=0)]},
            {'rows': [_row('reparti', count=2.5)]},
            {'rows': [_row('reparti', count=3, s0_m=[1.0])]},             # s0_m hors de « reparti »
            {'rows': [_row('explicite')]},                                # s0_m manquant
            {'rows': [_row(s0_m=[1.0, 4.0], width=[1.2])]},               # une largeur pour deux fenêtres
            {'rows': [_row(s0_m=[-1.0])]},
            {'rows': [_row(s0_m=[1.0], height=0.1)]},
            {'rows': [_row(s0_m=[1.0], width=12)]},
            {'rows': [_row(s0_m=['un'])]},
            {'rows': [_row(s0_m=[1.0])] * (op.LAYOUT_MAX_ROWS + 1)},
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(op.OpeningsError):
                op.normalize_layout(case)
        # Passée par la saisie, la faute devient une ConfigError lisible.
        with self.assertRaises(bc.ConfigError) as ctx:
            _params(overrides={'mur_1': {'layout': {'rows': [_row('reparti', count=0)]}}})
        self.assertIn('disposition', str(ctx.exception))

    def test_exclusif_du_pourcentage(self):
        with self.assertRaises(bc.ConfigError) as ctx:
            _params(overrides={'mur_1': {'layout': self.TWO_ROWS, 'glazing_pct': 30}})
        self.assertIn("s'excluent", str(ctx.exception))
        # Pourcentage laissé vide : seul le layout reste.
        params = _params(overrides={'mur_1': {'layout': self.TWO_ROWS, 'glazing_pct': None}})
        self.assertEqual(sorted(params['overrides']['mur_1']), ['layout'])

    def test_mitoyen_et_vitrage_requis(self):
        with self.assertRaises(bc.ConfigError):
            _params(overrides={'mur_2_mitoyen': {'layout': self.TWO_ROWS}})
        # Une disposition demande un modèle de vitrage, global ou propre.
        with self.assertRaises(bc.ConfigError):
            _params(glazing_pct=0, glazing_model_id=None, overrides={'mur_1': {'layout': self.TWO_ROWS}})

    def test_mur_rectangulaire_deux_rangees(self):
        base = _prism_base()
        windows = op.explicit_openings(self._plane(base), op.normalize_layout(self.TWO_ROWS))
        self.assertEqual([w['name'] for w in windows],
                         [f"rangée 1, fenêtre {j}" for j in range(1, 6)]
                         + ["rangée 2, fenêtre 1", "rangée 2, fenêtre 2"])
        first_row = windows[:5]
        # Répartition régulière centrée sur le cœur du mur (0,3 → 19,7 m).
        self.assertAlmostEqual(first_row[0]['s0'] + first_row[-1]['s1'], 20.0, places=2)
        gaps = [b['s0'] - a['s1'] for a, b in zip(first_row, first_row[1:])]
        self.assertAlmostEqual(max(gaps) - min(gaps), 0.0, places=2)
        self.assertEqual((windows[6]['s0'], windows[6]['s1'], windows[6]['t0']), (10.0, 12.0, 3.7))

        env = bc.configure(base, _params(glazing_pct=20, overrides={'mur_1': {'layout': self.TWO_ROWS}}))
        # Fermeture et volume après insertion.
        self.assertTrue(env['summary']['closed'])
        self.assertAlmostEqual(env['summary']['volume_m3'], base['summary']['volume_m3'], places=1)
        fac = {f['group']: f for f in env['openings']['facades']}
        mur_1 = fac['mur_1']
        self.assertEqual(mur_1['status'], 'disposition')
        self.assertIsNone(mur_1['requested_pct'])
        self.assertEqual((mur_1['requested'], mur_1['inserted']), (7, 7))
        glazed = 5 * 1.2 * 1.35 + 1.35 * (1.2 + 2.0)
        self.assertAlmostEqual(mur_1['glazed_m2'], glazed, places=2)
        self.assertAlmostEqual(mur_1['glazed_ratio'], glazed / 170.0, places=3)
        self.assertEqual(mur_1['overridden'], ['layout'])
        # Les autres façades gardent le pourcentage global.
        self.assertEqual(fac['mur_2']['status'], 'ok')
        self.assertEqual(fac['mur_2']['requested_pct'], 20.0)
        # Élévation rendue à la page : contour, cœur, baies posées exactement.
        self.assertEqual(len(mur_1['elevation']['windows']), 7)
        self.assertAlmostEqual(sg.Polygon(mur_1['elevation']['outline'][0]).area, 170.0, places=1)
        self.assertTrue(mur_1['elevation']['core'])
        placed = sorted((w['s0'], w['t0'], w['s1'], w['t1']) for w in mur_1['elevation']['windows'])
        self.assertEqual(placed, sorted((w['s0'], w['t0'], w['s1'], w['t1']) for w in windows))

    def test_pignon_fenetre_dans_la_pointe_refusee(self):
        # Pignon est (mur_2) : 6 m de large, pointe à 9 m au milieu (s = 3).
        base = _gable_base()
        layout = op.normalize_layout({'rows': [_row(sill=6.4, height=1.0, width=1.0, s0_m=[0.5, 2.5])]})
        with self.assertRaises(op.OpeningsError) as ctx:
            op.explicit_openings(self._plane(base, 'mur_2'), layout)
        self.assertEqual(len(ctx.exception.problems), 1)
        self.assertIn('rangée 1, fenêtre 1', ctx.exception.problems[0])
        self.assertIn('déborde du mur', ctx.exception.problems[0])
        # La fenêtre centrée sous la pointe tient, et l'enveloppe reste close.
        ok = {'rows': [_row(sill=6.4, height=1.0, width=1.0, s0_m=[2.5])]}
        env = bc.configure(base, _params(overrides={'mur_2': {'layout': ok}}))
        self.assertTrue(env['summary']['closed'])
        east = next(f for f in env['openings']['facades'] if f['group'] == 'mur_2')
        self.assertEqual(east['inserted'], 1)

    def test_chevauchement_refuse(self):
        base = _prism_base()
        message = self._refusal(base, {'rows': [
            _row(s0_m=[2.0, 3.0, 5.0, 6.3]),                 # 2 chevauche 1 ; 4 à 0,1 m de 3
            _row(sill=2.2, s0_m=[12.0]),                     # rangées distinctes, 0,15 m d'écart
            _row(sill=0.7, s0_m=[12.0]),                     # (haut à 2,05 m, bas de la 2 à 2,2 m)
        ]})
        self.assertIn("« mur_1 » — rangée 1, fenêtre 2 : chevauche rangée 1, fenêtre 1", message)
        self.assertIn("rangée 1, fenêtre 4 : à moins de", message)
        self.assertIn("rangée 3, fenêtre 1 : à moins de", message)
        self.assertNotIn("rangée 1, fenêtre 3 :", message)
        # Trop de fenêtres réparties pour la largeur : refus avec le compte.
        message = self._refusal(base, {'rows': [_row('reparti', count=20)]})
        self.assertIn("ne tiennent pas", message)
        self.assertIn("au plus", message)

    def test_hors_du_coeur_refuse_jamais_rogne(self):
        base = _prism_base()
        message = self._refusal(base, {'rows': [_row(s0_m=[19.0])]})   # 19,0 → 20,2 m : déborde
        self.assertIn("rangée 1, fenêtre 1 : déborde du mur", message)
        message = self._refusal(base, {'rows': [_row(s0_m=[0.1])]})    # dans le mur, hors du cœur
        self.assertIn("hors du cœur", message)

    def test_insertion_stricte(self):
        base = _prism_base()
        plane = self._plane(base)
        opening = {'label': 'window', 's0': -0.5, 't0': 1.0, 's1': 1.0, 't1': 2.0, 'name': 'rangée 1, fenêtre 1'}
        # Baies synthétiques : rognée au cœur, en silence (comportement historique).
        _v, _t, inserted, _r = op.insert_openings(base['vertices'], base['triangles'], 'mur_1', plane,
                                                  [opening], 1)
        self.assertEqual(len(inserted), 1)
        self.assertGreater(inserted[0]['s0'], 0.0)
        # Disposition : refusée, nommée.
        with self.assertRaises(op.OpeningsError) as ctx:
            op.insert_openings(base['vertices'], base['triangles'], 'mur_1', plane, [opening], 1, strict=True)
        self.assertIn('rangée 1, fenêtre 1', str(ctx.exception))

    def test_enterrement(self):
        base = _prism_base()
        message = self._refusal(base, {'rows': [_row(sill=1.0, s0_m=[2.0])]}, buried_depth_m=2.0)
        self.assertIn("sous la cote d'enterrement", message)
        env = bc.configure(base, _params(buried_depth_m=2.0,
                                         overrides={'mur_1': {'layout': {'rows': [_row(sill=2.2, s0_m=[2.0])]}}}))
        self.assertEqual(next(f for f in env['openings']['facades'] if f['group'] == 'mur_1')['inserted'], 1)

    def test_mur_qui_n_est_pas_une_facade(self):
        # 20 × 0,2 m : les deux petits murs font 1,7 m², sous le seuil d'une façade.
        base = _prism_base(_rect(0, 0, 20, 0.2))
        small = sorted(op.facade_planes(base['vertices'], base['triangles']))
        tiny = next(t['group'] for t in base['triangles']
                    if op.is_facade_group(t['group']) and t['group'] not in small)
        message = self._refusal(base, {'rows': [_row(s0_m=[0.0])]}, group=tiny)
        self.assertIn("pas une façade exploitable", message)

    def test_reapplication_apres_changement_de_mur(self):
        # Fenêtre à 15 m sur le mur de 20 m : posée. Le mur passe à 12 m
        # (régénération) : la même saisie est refusée, en nommant la fenêtre.
        params = _params(overrides={'mur_1': {'layout': {'rows': [_row(s0_m=[2.0, 15.0])]}}})
        env = bc.configure(_prism_base(), params)
        self.assertTrue(env['summary']['closed'])
        shorter = _prism_base(_rect(0, 0, 12, 10))
        self.assertAlmostEqual(self._plane(shorter)['width'], 12.0, places=3)
        with self.assertRaises(bc.ConfigError) as ctx:
            bc.configure(shorter, params)
        message = str(ctx.exception)
        self.assertIn("« mur_1 » — rangée 1, fenêtre 2 : déborde du mur", message)
        self.assertNotIn("fenêtre 1 :", message)
        self.assertIn("jamais rognée", message)
