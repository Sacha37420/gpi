"""Tests du lot 12 (première partie) — les appendices : une géométrie qui ombre
et chauffe sans être enveloppe (D24, D25). Sans base ni réseau, lancés par
`manage.py test`.

Solveur (`building_solver`) : un appendice n'a aucun lien avec l'air
intérieur — un appendice qui n'ombre rien rend exactement le résultat sans
lui, une casquette en plein soleil ne change pas T_air alors que la même
plaque dans l'enveloppe le change (le défaut de départ) ; face arrière :
absorptance de la couche intérieure, zéro direct sous une casquette à midi.
Ombrage (`shadow`, `back=True`) et chaîne de calcul (`simulation`) : la
casquette ombre la façade, ses faces arrière ont leurs entrées propres, un
ombrage qui ne les porte pas est périmé. Enveloppe (`scene_objects`,
`building_config`) : ni fermeture ni volume ne bougent, le modèle de mur et
la marque `appendage` sont posés.

Lot 12b — parties minces et basses (D31) : niveau 1 sur l'emprise
(`thin_parts`, `split_heated` : mur de clôture, emprise en L, angle aigu,
partie basse, retour au volume chauffé), niveau 2 par rayons
(`shadow.local_thickness` : dalle et mur minces signalés, cube et toit en A
sans faux positif).
"""
import math

import numpy as np
import shapely.geometry as sg
from django.test import SimpleTestCase

from . import building_config as bc
from . import building_solver as bs
from . import geometry, shadow
from . import scene_objects as so
from . import simulation as sim
from .test_building import _building, _params, _prism_base, _rect
from .test_simulation import (
    CATALOGUE, INSULATED, LIGHT_WALL, SUMMER_START, _box, _envelope, _free, _run, _summer, _weather,
)


def _with_appendage(envelope_specs, appendage_orientation='up', **fields):
    """`_envelope` plus un triangle d'appendice, disjoint des autres."""
    return _envelope(list(envelope_specs) + [(appendage_orientation, {'boundary': 'appendage', **fields})])


def _thermostat():
    return {'mode': 'thermostat', 'h_i': 8.0, 'c_air_int': 300_000.0, 't_min': 19.0, 't_max': 26.0}


# ── Solveur : aucune liaison avec l'intérieur (D24, D25) ───────────────────────

class AppendageSolverTest(SimpleTestCase):
    databases = []

    def test_appendice_qui_n_ombre_rien_ne_change_rien(self):
        # Plancher seul, contre le même plancher plus un appendice en plein
        # soleil — sans ombrage précalculé, rien n'est occulté.
        weather = _weather(48, t_ext=0.0)
        alone = _run(_envelope([('down', {})]), {1: INSULATED}, weather, _thermostat(), t_init=19.0)
        with_app = _run(_with_appendage([('down', {})]), {1: INSULATED}, weather, _thermostat(), t_init=19.0)
        self.assertGreater(alone['heating_kwh'], 0.0)
        self.assertAlmostEqual(with_app['heating_kwh'], alone['heating_kwh'],
                               delta=1e-9 * alone['heating_kwh'])
        for a, b in zip(with_app['t_air'], alone['t_air']):
            self.assertAlmostEqual(a, b, places=9)
        for key in ('envelope_kwh', 'solar_transmitted_kwh', 'frames_kwh', 'hvac_kwh', 'closure_error_kwh'):
            with self.subTest(post=key):
                self.assertAlmostEqual(with_app['balance'][key], alone['balance'][key],
                                       delta=1e-9 * abs(alone['balance'][key]) + 1e-12)

    def test_casquette_chaude_sans_effet_sur_l_air_fondue_avec_effet(self):
        # Le test qui fige le défaut de départ : la même plaque, au soleil,
        # comme appendice puis comme paroi d'enveloppe.
        weather = _weather(24, t_ext=10.0, el=60.0, e_dir=900.0, e_dif=100.0)
        layers = {1: LIGHT_WALL}
        alone = _run(_envelope([('down', {})]), layers, weather, _free())
        appendage = _run(_with_appendage([('down', {})]), layers, weather, _free())
        merged = _run(_envelope([('down', {}), ('up', {})]), layers, weather, _free())
        for a, b in zip(appendage['t_air'], alone['t_air']):
            self.assertAlmostEqual(a, b, places=9)
        self.assertGreater(max(abs(a - b) for a, b in zip(merged['t_air'], alone['t_air'])), 0.1)
        # Elle chauffe bien : sa face au soleil est nettement au-dessus de l'air extérieur.
        self.assertGreater(appendage['final_exterior_surface_temp'][1], 10.0 + 5.0)

    def test_rien_dans_les_flux_par_triangle(self):
        weather = _weather(24, t_ext=5.0)
        result = _run(_with_appendage([('down', {})]), {1: INSULATED}, weather, _thermostat(),
                      t_init=19.0, triangle_flux=True)
        tf = result['triangle_flux']
        for post in ('envelope_kwh', 'solar_transmitted_kwh', 'frames_kwh'):
            with self.subTest(post=post):
                self.assertEqual(tf[post][1], 0.0)

    def test_ni_cadre_ni_volet_ni_facteur_direct(self):
        # Un vitrage marqué appendice : rien n'est transmis à l'air, et un
        # cadre, un volet ou un direct_factor posés sur lui sont sans effet.
        from .test_simulation import GLASS
        weather = _weather(24)
        bare = _run(_with_appendage([('down', {})], paroi_model_id=2), {1: INSULATED, 2: GLASS},
                    weather, _free())
        decorated = _run(
            _with_appendage([('down', {})], paroi_model_id=2, direct_factor=0.0,
                            shading_profile_id='volet-roulant'),
            {1: INSULATED, 2: GLASS}, weather, _free(), frames={2: (1.8, 0.3)},
            planning=[{'volets_fermes': True}] * 24,
        )
        self.assertEqual(bare['balance']['solar_transmitted_kwh'], 0.0)
        self.assertEqual(decorated['balance']['frames_kwh'], 0.0)
        for a, b in zip(bare['t_air'], decorated['t_air']):
            self.assertAlmostEqual(a, b, places=9)


# ── Solveur : la face arrière ──────────────────────────────────────────────────

def _arrays(envelope, layers):
    triangles = envelope['triangles']
    systems = bs._build_triangle_systems(triangles, layers, 0.01)
    areas = [t['area'] for t in triangles]
    _K, _C, offsets, _air, n_dof = bs._assemble_global_kc(systems, areas, [8.0] * len(triangles))
    arrays = bs._triangle_arrays(systems, offsets, areas, triangles, n_dof,
                                 appendage=[t.get('boundary') == 'appendage' for t in triangles])
    return systems, offsets, arrays


class BackFaceTest(SimpleTestCase):
    databases = []

    def test_absorptance_de_la_couche_interieure(self):
        # Vérifié dans solver.py : chaque couche porte une seule alpha, la
        # face avant ne lit que la première. La face arrière lit la dernière.
        mesh = bs.wall_solver._build_mesh(INSULATED, 0.01)
        front, _interior = bs._solar_unit(INSULATED, mesh)
        back = bs._solar_unit_back(INSULATED, mesh)
        self.assertAlmostEqual(front[0], INSULATED[0]['alpha'])
        self.assertAlmostEqual(float(front.sum()), INSULATED[0]['alpha'])
        self.assertAlmostEqual(back[-1], INSULATED[-1]['alpha'])
        self.assertAlmostEqual(float(back.sum()), INSULATED[-1]['alpha'])

    def test_sous_face_de_casquette_zero_direct_a_midi_en_ete(self):
        # La garde des risques du lot : une erreur de signe ne casserait rien
        # et donnerait des chiffres crédibles.
        point = {'t_ext': 25.0, 'sun_azimuth': 180.0, 'sun_elevation': 64.0, 'e_dir': 850.0, 'e_dif': 0.0}
        direction = shadow.sun_direction(180.0, 64.0)
        ghi = point['e_dir'] * math.sin(math.radians(64.0))
        _s, _o, up = _arrays(_with_appendage([('down', {})], 'up'), {1: INSULATED})
        e_back = bs._back_irradiance(up['back'], point, True, direction, ghi, None)
        self.assertEqual(e_back.tolist(), [0.0])
        # La même plaque retournée : sa face arrière regarde le ciel et prend
        # le direct selon sa normale opposée.
        _s, _o, down = _arrays(_with_appendage([('down', {})], 'down'), {1: INSULATED})
        e_back = bs._back_irradiance(down['back'], point, True, direction, ghi, None)
        self.assertAlmostEqual(float(e_back[0]), 850.0 * math.sin(math.radians(64.0)), places=6)
        # Ciel vu par la sous-face : nul pour une plaque horizontale (isotrope).
        self.assertEqual(up['back']['f_ciel'].tolist(), [0.0])

    def test_face_arriere_au_second_membre_jamais_a_l_air(self):
        envelope = _with_appendage([('down', {})], 'down')
        systems, offsets, arrays = _arrays(envelope, {1: INSULATED})
        n_dof = arrays['solar_to_nodes'].shape[0]
        air_idx = n_dof - 1
        point = {'t_ext': 7.0, 'sun_azimuth': 180.0, 'sun_elevation': 40.0, 'e_dir': 500.0, 'e_dif': 60.0}
        h_e_vec = np.array([25.0, 25.0])
        F = bs._assemble_F_hour(arrays, n_dof, air_idx, h_e_vec, point, h_e_back=25.0)
        F_front = bs._assemble_F_hour({**arrays, 'back': None}, n_dof, air_idx, h_e_vec, point)
        last = offsets[1] + systems[1][0]['n_wall_nodes'] - 1
        self.assertEqual(F[air_idx], F_front[air_idx])
        area = envelope['triangles'][1]['area']
        absorbed = INSULATED[-1]['alpha'] * (500.0 * math.sin(math.radians(40.0)) + 60.0 * 1.0)
        self.assertAlmostEqual(F[last] - F_front[last], (25.0 * 7.0 + absorbed) * area, places=6)
        with self.assertRaisesRegex(bs.BuildingSimulationError, 'face arrière'):
            bs._assemble_F_hour(arrays, n_dof, air_idx, h_e_vec, point)


# ── Ombrage et chaîne de calcul ────────────────────────────────────────────────

def _box_with_canopy(depth=1.0, z=2.5):
    """`_box` (6 × 5 × 3 m) plus une casquette ouverte de `depth` m au-dessus
    de la façade sud (mur_1, y = 0), dessus vers le haut."""
    box = _box(mitoyen=False)
    base = len(box['vertices'])
    box['vertices'] = box['vertices'] + [[0, 0, z], [6, 0, z], [6, -depth, z], [0, -depth, z]]
    for v in ([base, base + 2, base + 1], [base, base + 3, base + 2]):
        box['triangles'].append({'v': v, 'group': 'appendice_1', 'paroi_model_id': 1,
                                 'shading_profile_id': None, 'boundary': 'appendage'})
    return box


class ShadingTest(SimpleTestCase):
    databases = []

    def test_la_casquette_ombre_la_facade_sud(self):
        az, el = 180.0, 60.0
        cells = None
        visible = {}
        for label, stored in (('nue', _box(mitoyen=False)), ('casquette', _box_with_canopy())):
            inputs = sim.solver_inputs(stored, CATALOGUE)
            grid = shadow.compute_visibility_grid(inputs['envelope'])
            cells = (grid['azimuths_deg'].index(az), grid['elevations_deg'].index(el))
            visible[label] = [grid['per_triangle'][i][cells[0]][cells[1]] for i in (4, 5)]
        self.assertEqual(visible['nue'], [1, 1])
        self.assertEqual(visible['casquette'], [0, 0])

    def test_faces_arriere_calculees_et_lues(self):
        inputs = sim.solver_inputs(_box_with_canopy(), CATALOGUE)
        self.assertEqual(inputs['appendage'], [12, 13])
        self.assertAlmostEqual(inputs['appendage_area_m2'], 6.0)
        shading = sim.compute_shading(inputs['envelope'])
        self.assertEqual(len(shading['per_triangle']), 14)
        self.assertEqual(len(shading['back_per_triangle']), 2)
        self.assertEqual(len(shading['back_sky_view_factor']), 2)
        # Sous-face : jamais le soleil (élévations ≥ 0), aucun ciel.
        self.assertEqual(np.asarray(shading['back_per_triangle']).max(), 0)
        self.assertEqual(shading['back_sky_view_factor'], [0.0, 0.0])
        result = sim.run_study(_box_with_canopy(), CATALOGUE, _summer(24), SUMMER_START, 19.0, 26.0,
                               sun_visibility=shading)
        tf = result['triangle_flux']
        self.assertEqual(tf['appendage'], [12, 13])
        self.assertEqual(tf['summer_in_kwh_m2'][12:14], [0.0, 0.0])
        self.assertEqual(result['params']['appendage_triangles'], 2)

    def test_ombrage_sans_face_arriere_perime(self):
        inputs = sim.solver_inputs(_box(mitoyen=False), CATALOGUE)
        old = sim.compute_shading(inputs['envelope'])   # d'avant la casquette : 12 triangles
        canopy = sim.solver_inputs(_box_with_canopy(), CATALOGUE)
        front_only = sim.compute_shading(canopy['envelope'])
        front_only.pop('back_per_triangle')
        for stale in (old, front_only):
            with self.subTest(keys=sorted(stale)), self.assertRaisesRegex(sim.SimulationError, 'périmé'):
                sim.run_study(_box_with_canopy(), CATALOGUE, _summer(3), SUMMER_START, 19.0, 26.0,
                              sun_visibility=stale)

    def test_reflexion_du_sol_vue_par_la_sous_face(self):
        # Plaque seule (rien sous elle) et sol uniforme : la formule exacte.
        envelope = _envelope([('up', {'boundary': 'appendage'})])
        albedo = lambda x, y: np.full(np.shape(x), 0.2)  # noqa: E731
        back = shadow.compute_ground_reflection_factors(envelope, None, albedo, back=True)
        front = shadow.compute_ground_reflection_factors(envelope, None, albedo)
        # Sous-face horizontale : elle voit tout le sol, ρ × (1 − cos 180°)/2 = ρ.
        self.assertEqual(len(back), 1)
        self.assertAlmostEqual(back[0], 0.2, places=4)
        # Dessus : aucun sol vu.
        self.assertEqual(front, [0.0])

    def test_aucune_face_arriere_sans_appendice(self):
        envelope = sim.solver_inputs(_box(mitoyen=False), CATALOGUE)['envelope']
        self.assertEqual(shadow.appendage_indices(envelope), [])
        self.assertEqual(shadow.compute_visibility_grid(envelope, back=True)['per_triangle'], [])
        self.assertEqual(shadow.compute_sky_view_factors(envelope, back=True), [])
        self.assertNotIn('back_per_triangle', sim.compute_shading(envelope))


# ── Enveloppe : fermeture, volume, configuration ───────────────────────────────

class EnvelopeTest(SimpleTestCase):
    databases = []

    def test_ni_volume_ni_fermeture_ne_changent(self):
        plain = _box(mitoyen=False)
        canopy = _box_with_canopy()
        before = so.envelope_report(plain['vertices'], plain['triangles'])
        after = so.envelope_report(canopy['vertices'], canopy['triangles'])
        self.assertTrue(before['closed'])
        self.assertTrue(after['closed'])
        self.assertEqual(after['volume_m3'], before['volume_m3'])
        self.assertAlmostEqual(after['areas_m2']['appendice'], 6.0)
        self.assertEqual(after['n_appendage_triangles'], 2)
        self.assertEqual(before['areas_m2']['appendice'], 0.0)
        # Sans la marque, la même plaque ouverte casserait la fermeture.
        unmarked = [dict(t, boundary='exterior_air', group='mur_9') if t['group'] == 'appendice_1' else t
                    for t in canopy['triangles']]
        self.assertFalse(so.envelope_report(canopy['vertices'], unmarked)['closed'])

    def test_configuration_pose_le_modele_et_la_marque(self):
        base = _prism_base()
        # Plaque ouverte au-dessus de la façade sud du prisme (mur_1, y = 0).
        n = len(base['vertices'])
        vertices = base['vertices'] + [[2, 0, 7], [8, 0, 7], [8, -1, 7], [2, -1, 7]]
        triangles = base['triangles'] + [
            {'v': [n, n + 2, n + 1], 'group': 'appendice_1', 'boundary': 'exterior_air'},
            {'v': [n, n + 3, n + 2], 'group': 'appendice_1', 'boundary': 'exterior_air'},
        ]
        base = {**base, 'vertices': vertices, 'triangles': triangles,
                'summary': so.envelope_report(vertices, triangles)}
        env = bc.configure(base, _params(glazing_pct=20))
        self.assertTrue(env['summary']['closed'])
        self.assertAlmostEqual(env['summary']['volume_m3'], 20 * 10 * 8.5, places=1)
        appendage = [t for t in env['triangles'] if t['group'] == 'appendice_1']
        self.assertEqual(len(appendage), 2)
        self.assertTrue(all(t['boundary'] == 'appendage' for t in appendage))
        self.assertTrue(all(t['paroi_model_id'] == 2 for t in appendage))
        self.assertEqual(env['openings']['unassigned_groups'], [])
        # Ni baie ni façade : un appendice n'est pas un mur.
        self.assertNotIn('appendice_1', [f['group'] for f in env['openings']['facades']])
        # Son modèle se surcharge comme celui d'un mur.
        env = bc.configure(base, _params(overrides={'appendice_1': {'wall_model_id': 5}}))
        self.assertTrue(all(t['paroi_model_id'] == 5 for t in env['triangles'] if t['group'] == 'appendice_1'))
        with self.assertRaises(bc.ConfigError):
            _params(overrides={'appendice_1': {'glazing_pct': 20}})

    def test_geometrie_de_la_face_arriere(self):
        envelope = sim.solver_inputs(_box_with_canopy(), CATALOGUE)['envelope']
        faces = shadow._target_faces(envelope, back=True)
        self.assertEqual(len(faces), 2)
        for face, i in zip(faces, (12, 13)):
            self.assertEqual(face['normal'], [-c for c in envelope['triangles'][i]['normal']])
            self.assertAlmostEqual(face['tilt_deg'], 180.0)
        # La géométrie de l'enveloppe n'est pas touchée.
        self.assertAlmostEqual(envelope['triangles'][12]['tilt_deg'], 0.0)


# ── Lot 12b : parties minces et basses, niveau 1 (emprise) ─────────────────────

def _house_with_wall():
    """Emprise 10 × 8 m prolongée d'un mur de clôture de 6 × 0,25 m (to_do)."""
    return _rect(0, 0, 10, 8).union(_rect(10, 3, 16, 3.25))


class ThinPartsTest(SimpleTestCase):
    databases = []

    def test_mur_de_cloture_detache(self):
        heated, parts, _given = so.thin_parts(_house_with_wall(), 1.0)
        self.assertAlmostEqual(heated.area, 80.0, places=2)
        self.assertTrue(heated.equals(_rect(0, 0, 10, 8)))
        self.assertEqual(len(parts), 1)
        self.assertAlmostEqual(parts[0]['area_m2'], 1.5, places=2)
        self.assertAlmostEqual(parts[0]['length_m'], 6.0, places=1)
        self.assertAlmostEqual(parts[0]['width_m'], 0.25, delta=0.02)

    def test_emprise_en_l_rien(self):
        l_shape = _rect(0, 0, 10, 4).union(_rect(0, 4, 4, 10))
        heated, parts, _given = so.thin_parts(l_shape, 1.0)
        self.assertEqual(parts, [])
        self.assertAlmostEqual(heated.area, l_shape.area, places=3)

    def test_angle_aigu_eclat_rendu(self):
        half = math.radians(10.0)   # pointe de 20°
        tip = sg.Polygon([(0, 0), (20 * math.cos(half), -20 * math.sin(half)),
                          (20 * math.cos(half), 20 * math.sin(half))])
        heated, parts, given = so.thin_parts(tip, 1.0)
        self.assertEqual(parts, [])
        self.assertTrue(any(g['reason'] == 'eclat' for g in given))
        self.assertAlmostEqual(heated.area, tip.area, places=6)

    def test_liaison_rendue(self):
        # Deux masses reliées par un couloir de 0,6 m : le séparer couperait le
        # volume chauffé en deux. Il est rendu, et dit.
        dumbbell = _rect(0, 0, 8, 8).union(_rect(8, 3.7, 12, 4.3)).union(_rect(12, 0, 20, 8))
        heated, parts, given = so.thin_parts(dumbbell, 1.0)
        self.assertEqual(parts, [])
        self.assertTrue(any(g['reason'] == 'liaison' for g in given))
        self.assertAlmostEqual(heated.area, dumbbell.area, places=3)


class SplitHeatedTest(SimpleTestCase):
    databases = []

    def test_mur_de_cloture_appendice_clos_et_signale(self):
        obj = _building(1, _house_with_wall(), 0.0, 3.0)
        vertices, triangles, info, report = so.split_heated([obj], 1.0, 1.8)
        summary = so.envelope_report(vertices, triangles)
        self.assertTrue(summary['closed'])
        self.assertAlmostEqual(summary['volume_m3'], 10 * 8 * 3, places=1)
        self.assertGreater(summary['n_appendage_triangles'], 0)
        appendage = [t for t in triangles if t['group'] == 'appendice_1']
        self.assertTrue(appendage and all(t['boundary'] == 'appendage' for t in appendage))
        # L'appendice est lui-même un solide clos.
        alone = [dict(t, boundary='exterior_air', group='controle') for t in appendage]
        self.assertTrue(so.envelope_report(vertices, alone)['closed'])
        self.assertEqual(len(report['parts']), 1)
        part = report['parts'][0]
        self.assertEqual((part['kind'], part['threshold'], part['index']), ('mince', 'e_min', 1))
        self.assertIn('thin_parts', info)
        # Contrôle par rayons après le niveau 1 : plus rien de mince.
        from .services import _thin_control
        self.assertEqual(_thin_control(vertices, triangles, 1.0)['triangles'], 0)
        # Le nommage des murs du volume chauffé est celui d'un prisme : pas de baie sur l'appendice.
        envelope_v, envelope_t = so.building_envelope_from_mesh(vertices, triangles, {1}, ())
        self.assertTrue(any(t['group'] == 'appendice_1' for t in envelope_t))

    def test_rien_a_classer_chemin_inchange(self):
        obj = _building(1, _rect(0, 0, 10, 8), 0.0, 3.0)
        vertices, triangles, info, report = so.split_heated([obj], 1.0, 1.8)
        self.assertIsNone(vertices)
        self.assertEqual(report['parts'], [])

    def test_toit_releve_non_traite(self):
        obj = _building(1, _house_with_wall(), 0.0, 3.0)
        obj['info']['roof'] = 'releve'
        self.assertIsNone(so.split_heated([obj], 1.0, 1.8))

    def test_partie_basse_classee(self):
        main = _building(1, _rect(0, 0, 10, 10), 0.0, 6.0)
        low = _building(2, _rect(10, 0, 14, 10), 0.0, 1.2)
        vertices, triangles, _info, report = so.split_heated([main, low], 1.0, 1.8)
        summary = so.envelope_report(vertices, triangles)
        self.assertTrue(summary['closed'])
        self.assertAlmostEqual(summary['volume_m3'], 600.0, places=1)
        self.assertEqual([(p['kind'], p['threshold']) for p in report['parts']], [('basse', 'h_min')])
        self.assertAlmostEqual(report['parts'][0]['height_m'], 1.2)
        self.assertAlmostEqual(report['parts'][0]['area_m2'], 40.0, places=1)

    def test_tout_bas_rien_classe(self):
        a = _building(1, _rect(0, 0, 10, 10), 0.0, 1.5)
        b = _building(2, _rect(10, 0, 14, 10), 0.0, 1.2)
        vertices, _t, _i, report = so.split_heated([a, b], 1.0, 1.8)
        self.assertIsNone(vertices)
        self.assertTrue(report['warnings'])

    def test_rendre_au_volume_chauffe_restitue_l_enveloppe(self):
        obj = _building(1, _house_with_wall(), 0.0, 3.0)
        _v, _t, _i, report = so.split_heated([obj], 1.0, 1.8)
        point = report['parts'][0]['point']
        vertices, triangles, _info, report = so.split_heated([obj], 1.0, 1.8, returned_points=[point])
        # Rien de classé : c'est le chemin d'aujourd'hui (l'objet tel quel) qui s'applique.
        self.assertIsNone(vertices)
        self.assertEqual(report['parts'], [])
        self.assertEqual([g['reason'] for g in report['given_back']], ['utilisateur'])
        self.assertEqual(report['given_back'][0]['point'], point)
        # Une partie basse se rend aussi, en bloc.
        main = _building(1, _rect(0, 0, 10, 10), 0.0, 6.0)
        low = _building(2, _rect(10, 0, 14, 10), 0.0, 1.2)
        _v, _t, _i, report = so.split_heated([main, low], 1.0, 1.8)
        vertices, _t, _i, report = so.split_heated([main, low], 1.0, 1.8,
                                                   returned_points=[report['parts'][0]['point']])
        self.assertIsNone(vertices)
        self.assertEqual(report['given_back'][0]['kind'], 'basse')


# ── Lot 12b : épaisseur par rayons, niveau 2 ───────────────────────────────────

def _measured(vertices, triangles, e_min=1.0, refine=None):
    """(sommets, triangles avec géométrie, épaisseurs) — les sommets après
    raffinement : ce sont eux que désignent les triangles rendus."""
    if refine:
        vertices, triangles = geometry.refine_envelope(vertices, triangles, refine)
    geom = geometry.compute_envelope_geometry(vertices, triangles)
    thickness = shadow.local_thickness({'vertices': vertices, 'triangles': geom}, e_min)
    return vertices, geom, thickness


def _extruded(profile, length=10.0):
    """Volume clos dont `profile` (dans le plan x, z) est la section,
    extrudé de 0 à `length` le long de y : un prisme de `scene_objects`,
    axes y et z échangés, orientation des triangles rétablie."""
    vertices, triangles = so.prism_solid(profile, 0.0, length)
    vertices = [[x, z, y] for x, y, z in vertices]
    triangles = [dict(t, v=[t['v'][0], t['v'][2], t['v'][1]]) for t in triangles]
    return vertices, triangles


class LocalThicknessTest(SimpleTestCase):
    databases = []

    def test_cube_rien(self):
        vertices, triangles = so.prism_solid(_rect(0, 0, 10, 10), 0.0, 10.0)
        _v, _geom, thickness = _measured(vertices, triangles)
        self.assertEqual([t for t in thickness if t is not None], [])

    def test_mur_vertical_mince_signale(self):
        vertices, triangles = so.prism_solid(_house_with_wall(), 0.0, 3.0)
        _v, _geom, thickness = _measured(vertices, triangles)
        flagged = [t for t in thickness if t is not None]
        self.assertTrue(flagged)
        for value in flagged:
            self.assertAlmostEqual(value, 0.25, delta=0.01)

    def test_dalle_horizontale_fondue_signalee(self):
        # Casquette de 1 m × 0,2 m fondue dans le volume : ses deux faces
        # horizontales sont mesurées à 0,2 m.
        profile = _rect(0, 0, 10, 3).union(_rect(10, 2.4, 11, 2.6))
        vertices, triangles = _extruded(profile)
        self.assertTrue(so.envelope_report(vertices, triangles)['closed'])
        _v, geom, thickness = _measured(vertices, triangles)
        flagged = [(g, t) for g, t in zip(geom, thickness) if t is not None]
        self.assertEqual(len(flagged), 4)
        for g, value in flagged:
            self.assertAlmostEqual(value, 0.2, delta=0.01)
            self.assertAlmostEqual(abs(g['normal'][2]), 1.0, places=6)

    def test_toit_en_a_et_comble_sans_faux_positif(self):
        # Pans jusqu'au plancher : au pied, le plancher touche le pan à
        # quelques centimètres, mais les deux faces se rejoignent (coin), elles
        # ne se regardent pas.
        for label, apex_z in (('toit en A', 4.0), ('comble à 30°', 5.0 * math.tan(math.radians(30.0)))):
            with self.subTest(cas=label):
                profile = sg.Polygon([(0, 0), (10, 0), (5, apex_z)])
                vertices, triangles = _extruded(profile)
                vertices, geom, thickness = _measured(vertices, triangles, refine=0.5)
                # Le cas est réellement exercé : des triangles de plancher sont au pied des pans.
                floor_near_eave = [g for g in geom if g['normal'][2] < -0.99
                                   and min(vertices[i][0] for i in g['v']) < 0.3]
                self.assertTrue(floor_near_eave)
                self.assertEqual([t for t in thickness if t is not None], [])

    def test_vis_a_vis_rendus(self):
        vertices, triangles = so.prism_solid(_house_with_wall(), 0.0, 3.0)
        geom = geometry.compute_envelope_geometry(vertices, triangles)
        thickness, partners = shadow.local_thickness({'vertices': vertices, 'triangles': geom}, 1.0,
                                                     with_partners=True)
        for i, value in enumerate(thickness):
            if value is None:
                self.assertIsNone(partners[i])
            else:
                # Le vis-à-vis d'une face de la bande est l'autre face de la bande.
                self.assertIsNotNone(thickness[partners[i]])

    def test_appendice_ni_mesure_ni_obstacle(self):
        obj = _building(1, _house_with_wall(), 0.0, 3.0)
        vertices, triangles, _info, _report = so.split_heated([obj], 1.0, 1.8)
        _v, geom, thickness = _measured(vertices, triangles)
        for g, value in zip(geom, thickness):
            if g['boundary'] == 'appendage':
                self.assertIsNone(value)
        self.assertEqual([t for t in thickness if t is not None], [])


# ── Lot 12c : séparation au niveau 2, toit relevé au niveau 1 ──────────────────

def _appendage_only(triangles):
    """Les triangles d'appendice, démarqués, pour contrôler leur solide seul."""
    return [dict(t, boundary='exterior_air', group='controle') for t in triangles if t['boundary'] == 'appendage']


class SeparateThinTest(SimpleTestCase):
    databases = []

    def test_casquette_fondue_coupee_au_nu_du_mur(self):
        # Le test du to_do : la casquette est coupée au nu du mur, le volume
        # chauffé reste clos et retrouve le volume du prisme sans casquette.
        profile = _rect(0, 0, 10, 3).union(_rect(10, 2.4, 11, 2.6))
        vertices, triangles = _extruded(profile)
        out_v, out_t, report = so.separate_thin(vertices, triangles, 1.0)
        self.assertEqual(len(report['parts']), 1, report)
        part = report['parts'][0]
        self.assertEqual((part['kind'], part['level'], part['index']), ('mince', 2, 1))
        self.assertAlmostEqual(part['width_m'], 0.2, delta=0.01)
        self.assertAlmostEqual(part['z_m'], 2.5, delta=0.01)
        self.assertAlmostEqual(part['area_m2'], 10.0, delta=0.01)
        summary = so.envelope_report(out_v, out_t)
        self.assertTrue(summary['closed'])
        self.assertAlmostEqual(summary['volume_m3'], 10 * 3 * 10, places=1)
        appendage = so.envelope_report(out_v, _appendage_only(out_t))
        self.assertTrue(appendage['closed'])
        self.assertAlmostEqual(appendage['volume_m3'], 1.0 * 0.2 * 10, places=2)
        self.assertTrue(all(t['group'] == 'appendice_1' for t in out_t if t['boundary'] == 'appendage'))
        # La section du mur prend le groupe du mur : plus de trou, plus rien de mince.
        _v, _g, thickness = _measured(out_v, out_t)
        self.assertEqual([t for t in thickness if t is not None], [])
        self.assertEqual(report['refused'], [])

    def test_mur_de_cloture_dans_un_maillage_comme_au_niveau_1(self):
        vertices, triangles = so.prism_solid(_house_with_wall(), 0.0, 3.0)
        out_v, out_t, report = so.separate_thin(vertices, triangles, 1.0)
        self.assertEqual(len(report['parts']), 1)
        summary = so.envelope_report(out_v, out_t)
        self.assertTrue(summary['closed'])
        self.assertAlmostEqual(summary['volume_m3'], 10 * 8 * 3, places=1)
        self.assertAlmostEqual(so.envelope_report(out_v, _appendage_only(out_t))['volume_m3'],
                               6 * 0.25 * 3, places=2)
        # Les murs du volume chauffé gardent leurs noms.
        self.assertTrue({t['group'] for t in out_t if t['boundary'] != 'appendage'}
                        <= {t['group'] for t in triangles})

    def test_aucun_nu_plan_refuse_en_le_disant(self):
        # Une dalle seule : elle ne dépasse d'aucune face, rien n'est coupé.
        vertices, triangles = so.prism_solid(_rect(0, 0, 10, 10), 0.0, 1.0)
        vertices = [[x, y, z * 0.2] for x, y, z in vertices]
        out_v, out_t, report = so.separate_thin(vertices, triangles, 1.0)
        self.assertEqual(report['parts'], [])
        self.assertEqual(len(report['refused']), 1)
        self.assertIn('nu plan', report['refused'][0]['reason'])
        self.assertEqual(len(out_t), len(triangles))
        self.assertAlmostEqual(so.envelope_report(out_v, out_t)['volume_m3'], 20.0, places=1)

    def test_coupe_qui_emporterait_une_aile_refusee(self):
        # Le plan du mur (x = 10) d'où dépasse la bande porte aussi une aile :
        # couper emporterait deux morceaux. Refusé, rien n'est coupé.
        footprint = _rect(0, 0, 10, 8).union(_rect(10, 6, 20, 8)).union(_rect(10, 2, 16, 2.25))
        vertices, triangles = so.prism_solid(footprint, 0.0, 3.0)
        out_v, out_t, report = so.separate_thin(vertices, triangles, 1.0)
        self.assertEqual(report['parts'], [])
        self.assertTrue(report['refused'])
        self.assertAlmostEqual(so.envelope_report(out_v, out_t)['volume_m3'], footprint.area * 3, places=1)

    def test_partie_rendue_non_coupee(self):
        vertices, triangles = so.prism_solid(_house_with_wall(), 0.0, 3.0)
        _v, _t, report = so.separate_thin(vertices, triangles, 1.0)
        point = report['parts'][0]['point']
        out_v, out_t, report = so.separate_thin(vertices, triangles, 1.0, returned_points=[point])
        self.assertEqual(report['parts'], [])
        self.assertEqual([g['reason'] for g in report['given_back']], ['utilisateur'])
        self.assertAlmostEqual(so.envelope_report(out_v, out_t)['volume_m3'], (80 + 1.5) * 3, places=1)

    def test_toit_en_a_rien_a_couper(self):
        vertices, triangles = _extruded(sg.Polygon([(0, 0), (10, 0), (5, 4)]))
        vertices, triangles = geometry.refine_envelope(vertices, triangles, 0.5)
        _v, out_t, report = so.separate_thin(vertices, triangles, 1.0)
        self.assertEqual((report['parts'], report['refused']), ([], []))
        self.assertEqual(len(out_t), len(triangles))


class SurveyedRoofSplitTest(SimpleTestCase):
    """Niveau 1 sur un toit relevé : le volume chauffé est relu sur le
    maillage de l'objet, la partie mince mesurée sur elle seule."""
    databases = []

    def test_mur_de_cloture_sur_toit_releve(self):
        from . import observed_env

        obj = _building(1, _house_with_wall(), 0.0, 3.0)
        obj['info']['roof'] = 'relevé LiDAR'
        self.assertIsNone(so.split_heated([obj], 1.0, 1.8))   # sans relevé : non traité
        surveyed = observed_env.SurveyedRoof([obj])
        vertices, triangles, info, report = so.split_heated([obj], 1.0, 1.8, surveyed=surveyed)
        summary = so.envelope_report(vertices, triangles)
        self.assertTrue(summary['closed'])
        self.assertAlmostEqual(summary['volume_m3'], 10 * 8 * 3, delta=1.0)
        self.assertEqual([p['kind'] for p in report['parts']], ['mince'])
        self.assertAlmostEqual(report['parts'][0]['height_m'], 3.0, delta=0.05)
        self.assertEqual(info['roof'], 'relevé LiDAR')
        self.assertAlmostEqual(surveyed.top(_rect(10, 3, 16, 3.25)), 3.0, delta=0.01)
