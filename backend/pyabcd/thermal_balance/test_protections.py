"""Tests des protections solaires — lots 15 (géométrie, D27), 16 (pose par
façade, D28) et 17 (saisie, D32 ; maille de l'ombre, D33). Sans base ni
réseau, lancés par `manage.py test`.

Contrôle des paramètres (`protections.validate` : bornes, refus lisibles,
lames jointives, profondeur nulle, débords négatifs, catalogue de départ
valide), géométrie (`protections.build` : blocs clos orientés vers
l'extérieur, plaques tournées vers le haut et le dehors, protection ajourée
dans la scène translucide), et, au lancer de rayons sur une fenêtre maillée
finement, la part ombrée d'une casquette égale à `p · tan(angle de profil)`
à une maille près.

Lot 17 : le gabarit de saisie (`DEFAULTS` valides et complets, `fields`,
`fill_defaults`, `summarize`, `reach`), la surcharge `protections` d'une
façade (défauts complétés, ordre de pose fixe, paroi opaque requise, refus
avec le pourcentage protégé), la remarque de maille (D33 : signalée, jamais
refusée) et la conversion des surcharges par la migration 0015.
"""
import importlib
import math

import numpy as np
from django.test import SimpleTestCase

from . import building_config as bc
from . import geometry, shadow
from . import openings as op
from . import protections as pr
from . import scene_objects as so
from .test_building import CATALOGUE, _prism_base

WINDOW = {'s0': 9.0, 't0': 1.0, 's1': 11.0, 't1': 2.2}
CASQUETTE = {'p': 0.5, 'e_haut': 0.0, 'd_g': 3.0, 'd_d': 3.0, 'epaisseur': 0.1}


def _south_plane():
    base = _prism_base()
    return base, op.facade_planes(base['vertices'], base['triangles'])['mur_1']


def _protection(family, params, k=None):
    return {'family': family, 'params': params, 'paroi_model_id': 7, 'k': k}


class ValidateTest(SimpleTestCase):
    databases = []

    def test_catalogue_de_depart_valide(self):
        seed = importlib.import_module('pyabcd.migrations.0014_thermal_solar_protection_catalogue')
        self.assertEqual(len(seed.PROTECTIONS), 6)
        for entry in seed.PROTECTIONS:
            with self.subTest(name=entry['name']):
                pr.validate(entry['family'], entry['params'], entry.get('k'))

    def test_refus(self):
        cases = [
            ('casquette', {**CASQUETTE, 'p': 0.0}, None, 'p'),                     # profondeur nulle
            ('casquette', {**CASQUETTE, 'p': 3.5}, None, 'p'),
            ('casquette', {**CASQUETTE, 'd_g': -0.2}, None, 'négatif'),             # débord négatif
            ('casquette', {**CASQUETTE, 'inconnu': 1}, None, 'non admis'),
            ('casquette', {k: v for k, v in CASQUETTE.items() if k != 'epaisseur'}, None, 'requise'),
            ('joue', {'p': 0.4, 'e_lat': 0.1, 'd_h': 0, 'd_b': 0, 'epaisseur': 0.1}, None, 'cote'),
            ('lames', {'orientation': 'horizontales', 'l': 0.2, 'pas': 0.1, 'beta': 90.0, 'd': 0.1,
                       'd_g': 0, 'd_d': 0, 'd_h': 0, 'd_b': 0}, None, 'jointives'),
            ('balcon', {}, None, 'inconnue'),
            ('casquette', CASQUETTE, 1.0, 'transmittance'),
        ]
        for family, params, k, words in cases:
            with self.subTest(family=family, params=params, k=k):
                with self.assertRaisesRegex(pr.ProtectionError, words):
                    pr.validate(family, params, k)

    def test_lames_au_pas_limite_admises(self):
        params = {'orientation': 'horizontales', 'l': 0.2, 'pas': 0.1, 'beta': 30.0, 'd': 0.1,
                  'd_g': 0, 'd_d': 0, 'd_h': 0, 'd_b': 0}
        out, k = pr.validate('lames', params, 0.4)    # 0,2 × sin 30° = 0,1 : pile au pas
        self.assertEqual((out['pas'], k), (0.1, 0.4))


class BuildTest(SimpleTestCase):
    databases = []

    def test_casquette_et_joues_blocs_clos_vers_l_exterieur(self):
        _base, plane = _south_plane()
        for family, params, blocks in (
                ('casquette', CASQUETTE, 1),
                ('joue', {'p': 0.4, 'cote': 'les_deux', 'e_lat': 0.1, 'd_h': 0.2, 'd_b': 0.0,
                          'epaisseur': 0.12}, 2)):
            with self.subTest(family=family):
                vertices, triangles = pr.build(_protection(family, params), WINDOW, plane, 'protection_1_1')
                self.assertEqual(len(triangles), 12 * blocks)
                self.assertTrue(all(t['boundary'] == 'appendage' and t['group'] == 'protection_1_1'
                                    and t['paroi_model_id'] == 7 for t in triangles))
                # Démarqués pour le contrôle : des solides clos, de volume positif
                # (normales sortantes).
                plain = [dict(t, boundary='exterior_air', group='controle') for t in triangles]
                report = so.envelope_report(vertices, plain)
                self.assertTrue(report['closed'])
                self.assertGreater(report['volume_m3'], 0.0)
        # La casquette est au-dessus du linteau et sort de la façade (sud : −y).
        vertices, _t = pr.build(_protection('casquette', CASQUETTE), WINDOW, plane, 'protection_1_1')
        zs = [v[2] for v in vertices]
        ys = [v[1] for v in vertices]
        self.assertAlmostEqual(min(zs), 2.2, places=3)
        self.assertAlmostEqual(max(zs), 2.3, places=3)
        self.assertAlmostEqual(min(ys), -0.5, places=3)
        self.assertAlmostEqual(max(ys), 0.0, places=3)

    def test_lames_plaques_vers_le_haut_et_le_dehors(self):
        _base, plane = _south_plane()
        n = np.asarray(plane['n'])
        for orientation in ('horizontales', 'verticales'):
            params = {'orientation': orientation, 'l': 0.15, 'pas': 0.12, 'beta': 30.0, 'd': 0.1,
                      'd_g': 0.1, 'd_d': 0.1, 'd_h': 0.1, 'd_b': 0.1}
            with self.subTest(orientation=orientation):
                vertices, triangles = pr.build(_protection('lames', params), WINDOW, plane, 'protection_1_1')
                geom = geometry.compute_envelope_geometry(vertices, triangles)
                self.assertEqual(len(geom) % 2, 0)
                for g in geom:
                    normal = np.asarray(g['normal'])
                    if orientation == 'horizontales':
                        self.assertGreater(normal @ (np.array([0.0, 0.0, 1.0]) + n), 0.0)
                    else:
                        self.assertGreater(normal @ (np.asarray(plane['u']) + n), 0.0)
                # Bord intérieur à 10 cm du nu : toutes les lames devant la façade.
                w = [(np.asarray(v) - np.asarray(plane['origin'])) @ n for v in vertices]
                self.assertGreaterEqual(min(w), 0.1 - 1e-6)

    def test_trop_de_lames_refuse(self):
        _base, plane = _south_plane()
        params = {'orientation': 'horizontales', 'l': 0.02, 'pas': 0.02, 'beta': 0.0, 'd': 0.1,
                  'd_g': 0, 'd_d': 0, 'd_h': 0, 'd_b': 0}
        with self.assertRaisesRegex(pr.ProtectionError, 'au plus 60'):
            pr.build(_protection('lames', params), WINDOW, plane, 'protection_1_1')

    def test_ajouree_dans_la_scene_translucide(self):
        _base, plane = _south_plane()
        vertices, triangles = pr.build(_protection('casquette', CASQUETTE, k=0.4), WINDOW, plane, 'protection_1_1')
        self.assertTrue(all(t['k'] == 0.4 and t['obj'] == 'protection_1_1' for t in triangles))
        self.assertIsNotNone(shadow.build_vegetation_scene({'vertices': vertices, 'triangles': triangles}))


class CanopyShadowTest(SimpleTestCase):
    """Au lancer de rayons, sur une fenêtre maillée finement, une casquette
    (quasi infinie pour un soleil plein sud) ombre la part attendue de la
    vitre : profondeur d'ombre p·tan(angle de profil), à une maille près."""
    databases = []

    def test_part_ombree_attendue(self):
        mesh = 0.05
        base, plane = _south_plane()
        opening = {'label': 'window', **WINDOW}
        vertices, triangles, inserted, _r = op.insert_openings(base['vertices'], base['triangles'], 'mur_1',
                                                              plane, [opening], 1)
        self.assertEqual(len(inserted), 1)
        cv, ct = pr.build(_protection('casquette', CASQUETTE), WINDOW, plane, 'protection_1_1')
        offset = len(vertices)
        vertices = vertices + cv
        triangles = triangles + [dict(t, v=[i + offset for i in t['v']]) for t in ct]
        vertices, triangles = geometry.refine_envelope(
            vertices, triangles, math.inf, fine_edge_length=mesh,
            is_fine=lambda t: (t.get('group') or '').startswith('vitrage_'))
        geom = geometry.compute_envelope_geometry(vertices, triangles)
        intersector = shadow.build_occluder_intersector({'vertices': vertices, 'triangles': triangles})
        elevation = 50.0
        direction = shadow.sun_direction(180.0, elevation)
        glazing = [g for g in geom if g['group'].startswith('vitrage_')]
        V = np.asarray(vertices)
        origins = np.array([V[g['v']].mean(axis=0) + np.asarray(g['normal']) * shadow.RAY_ORIGIN_EPSILON
                            for g in glazing])
        blocked = intersector.intersects_any(origins, np.tile(direction, (len(glazing), 1)))
        areas = np.array([g['area'] for g in glazing])
        sunlit = float(areas[~blocked].sum() / areas.sum())
        height = WINDOW['t1'] - WINDOW['t0']
        expected = 1.0 - CASQUETTE['p'] * math.tan(math.radians(elevation)) / height
        self.assertAlmostEqual(sunlit, expected, delta=1.5 * mesh / height)


# ── Lot 17 : le gabarit de saisie (D32) ───────────────────────────────────────

class SaisieTest(SimpleTestCase):
    """Valeurs par défaut, gabarit de saisie, complétion, description."""
    databases = []

    def test_defauts_valides_et_complets(self):
        for family in pr.FAMILIES:
            with self.subTest(family=family):
                # Un défaut doit passer le contrôle tel quel : c'est ce que
                # recevra le serveur quand l'utilisateur coche sans rien changer.
                pr.validate(family, pr.DEFAULTS[family])
                # Et couvrir exactement les paramètres admis — ni manquant (le
                # contrôle le refuserait), ni en trop (idem).
                admitted = {name for name, *_rest in pr.SPECS[family]}
                text = pr.TEXT_PARAMS.get(family)
                if text:
                    admitted.add(text[0])
                self.assertEqual(set(pr.DEFAULTS[family]), admitted)
                self.assertIn(family, pr.DEFAULT_WALL_NAME)
                self.assertIn(family, pr.LABELS)

    def test_gabarit_couvre_les_champs_et_porte_les_bornes(self):
        for family in pr.FAMILIES:
            with self.subTest(family=family):
                fields = pr.fields(family)
                self.assertEqual([f['name'] for f in fields], list(pr.ORDER[family]))
                self.assertEqual({f['name'] for f in fields}, set(pr.DEFAULTS[family]))
                bounds = {name: (lo, hi) for name, lo, hi, _s in pr.SPECS[family]}
                for f in fields:
                    self.assertTrue(f['label'])
                    if f['kind'] == 'number':
                        self.assertEqual((f['min'], f['max']), bounds[f['name']])
                    else:
                        self.assertEqual([c['value'] for c in f['choices']],
                                         list(pr.TEXT_PARAMS[family][1]))
        with self.assertRaisesRegex(pr.ProtectionError, 'inconnue'):
            pr.fields('balcon')

    def test_fill_defaults(self):
        # Rien de saisi : tout le défaut.
        self.assertEqual(pr.fill_defaults('casquette', {}), pr.DEFAULTS['casquette'])
        # Saisi : la valeur de l'utilisateur gagne, le reste est complété.
        filled = pr.fill_defaults('casquette', {'p': 1.4})
        self.assertEqual(filled['p'], 1.4)
        self.assertEqual(filled['epaisseur'], pr.DEFAULTS['casquette']['epaisseur'])
        # Vide ou absent : le défaut, pas un refus — un champ effacé à l'écran.
        self.assertEqual(pr.fill_defaults('casquette', {'p': '', 'd_g': None})['p'],
                         pr.DEFAULTS['casquette']['p'])
        # Une clé inconnue est GARDÉE, pour que `validate` la nomme.
        with self.assertRaisesRegex(pr.ProtectionError, 'non admis'):
            pr.validate('casquette', pr.fill_defaults('casquette', {'profondeur': 1.0}))
        with self.assertRaisesRegex(pr.ProtectionError, 'inconnue'):
            pr.fill_defaults('balcon', {})

    def test_summarize_et_reach(self):
        self.assertIn('profondeur 0.6 m', pr.summarize('casquette', pr.DEFAULTS['casquette']))
        self.assertIn('ajourée (k = 0.4)', pr.summarize('casquette', pr.DEFAULTS['casquette'], 0.4))
        self.assertIn('les deux', pr.summarize('joue', pr.DEFAULTS['joue']))
        self.assertEqual(pr.reach('casquette', pr.DEFAULTS['casquette']), 0.6)
        self.assertEqual(pr.reach('joue', pr.DEFAULTS['joue']), 0.4)
        # Lames : distance au nu + emprise perpendiculaire l·cos β.
        self.assertAlmostEqual(pr.reach('lames', pr.DEFAULTS['lames']),
                               0.1 + 0.15 * math.cos(math.radians(30.0)))


# ── Lot 16 : protections posées sur une façade (D28), saisies au lot 17 ────────

CASQUETTE_1M = {'p': 1.0, 'e_haut': 0.2, 'd_g': 0.5, 'd_d': 0.5, 'epaisseur': 0.12,
                'paroi_model_id': 2}
CASQUETTE_FILANTE = {'p': 0.6, 'e_haut': 0.2, 'd_g': 3.0, 'd_d': 3.0, 'epaisseur': 0.12,
                     'paroi_model_id': 2}
JOUES = {'p': 0.4, 'cote': 'les_deux', 'e_lat': 0.1, 'd_h': 0.2, 'd_b': 0.0, 'epaisseur': 0.12,
         'paroi_model_id': 2}


def _with(overrides, **params):
    raw = {**bc.DEFAULT_PARAMS, 'glazing_model_id': 1, 'wall_model_id': 2, 'roof_model_id': 3,
           'floor_model_id': 4, **params, 'overrides': overrides}
    return bc.validate_params(raw, CATALOGUE)


class FacadeProtectionParamsTest(SimpleTestCase):
    databases = []

    def test_saisie_admise(self):
        params = _with({'mur_1': {'protections': {'casquette': CASQUETTE_1M}}})
        posed = params['overrides']['mur_1']['protections']
        self.assertEqual(list(posed), ['casquette'])
        self.assertEqual(posed['casquette']['params']['p'], 1.0)
        self.assertEqual(posed['casquette']['paroi_model_id'], 2)
        self.assertIsNone(posed['casquette']['k'])
        # Rien de posé : la surcharge disparaît.
        self.assertEqual(_with({'mur_1': {'protections': {}}})['overrides'], {})

    def test_defauts_completes_a_la_saisie(self):
        """Cocher une famille et ne saisir qu'une cote suffit : le reste prend
        son défaut, et le serveur rend la géométrie complète (D32)."""
        posed = _with({'mur_1': {'protections': {'casquette': {'p': 1.4, 'paroi_model_id': 2}}}})
        casquette = posed['overrides']['mur_1']['protections']['casquette']['params']
        self.assertEqual(casquette['p'], 1.4)
        self.assertEqual(casquette['epaisseur'], pr.DEFAULTS['casquette']['epaisseur'])
        self.assertEqual(set(casquette), set(pr.DEFAULTS['casquette']))

    def test_ordre_de_pose_fixe(self):
        """L'ordre de la saisie ne change pas celui de la pose : le maillage
        doit être le même d'une application à l'autre."""
        params = _with({'mur_1': {'protections': {'lames': {**pr.DEFAULTS['lames'],
                                                            'paroi_model_id': 2},
                                                  'casquette': CASQUETTE_1M}}})
        self.assertEqual(list(params['overrides']['mur_1']['protections']), ['casquette', 'lames'])

    def test_ajouree(self):
        posed = _with({'mur_1': {'protections': {'casquette': {**CASQUETTE_1M, 'k': 0.4}}}})
        self.assertEqual(posed['overrides']['mur_1']['protections']['casquette']['k'], 0.4)

    def test_refus(self):
        cases = [
            # D28 : protections et pourcentage protégé s'excluent.
            ({'mur_1': {'protections': {'casquette': CASQUETTE_1M}, 'protected_pct': 30}}, "s'excluent"),
            ({'mur_2_mitoyen': {'protections': {'casquette': CASQUETTE_1M}}}, 'mitoyen'),
            ({'mur_1': {'protections': {'balcon': {}}}}, 'inconnue'),
            ({'mur_1': {'protections': 'casquette'}}, 'attendu'),
            ({'mur_1': {'protections': {'casquette': 'profonde'}}}, 'objet'),
            # Bornes du lot 15, inchangées : le refus cite la valeur et la borne.
            ({'mur_1': {'protections': {'casquette': {**CASQUETTE_1M, 'p': 0.0}}}}, 'casquette, p'),
            ({'mur_1': {'protections': {'casquette': {**CASQUETTE_1M, 'd_g': -1.0}}}}, 'négatif'),
            ({'mur_1': {'protections': {'casquette': {**CASQUETTE_1M, 'k': 1.0}}}}, 'transmittance'),
            # La paroi : requise, et opaque (un vitrage n'est pas une casquette).
            ({'mur_1': {'protections': {'casquette': {**CASQUETTE_1M, 'paroi_model_id': None}}}},
             'choisissez la paroi'),
            ({'mur_1': {'protections': {'casquette': {**CASQUETTE_1M, 'paroi_model_id': 1}}}},
             "n'est pas une paroi opaque"),
            ({'mur_1': {'protections': {'casquette': {**CASQUETTE_1M, 'paroi_model_id': 99}}}},
             "n'existe pas"),
        ]
        for overrides, words in cases:
            with self.subTest(overrides=overrides), self.assertRaisesRegex(bc.ConfigError, words):
                _with(overrides)


class FacadeProtectionConfigureTest(SimpleTestCase):
    databases = []

    def _configure(self, overrides, latitude=47.4, **params):
        return bc.configure(_prism_base(), _with(overrides, glazing_pct=20, **params),
                            latitude_deg=latitude)

    def test_posees_sur_chaque_fenetre_a_la_place_du_pourcentage(self):
        env = self._configure({'mur_1': {'protections': {'casquette': CASQUETTE_1M}}}, protected_pct=30)
        self.assertTrue(env['summary']['closed'])
        facades = {f['group']: f for f in env['openings']['facades']}
        south = facades['mur_1']
        self.assertGreater(south['inserted'], 0)
        self.assertEqual([p['family'] for p in south['protections']], ['casquette'])
        self.assertEqual(south['protections'][0]['label'], pr.LABELS['casquette'])
        self.assertIn('profondeur 1 m', south['protections'][0]['summary'])
        self.assertEqual(south['protection_triangles'], 12 * south['inserted'])
        self.assertEqual(south['protection_reach_m'], 1.0)
        self.assertEqual((south['protected_pct'], south['direct_factor']), (0.0, 1.0))
        self.assertAlmostEqual(facades['mur_2']['direct_factor'], 0.7)   # le global ailleurs
        groups = {t['group'] for t in env['triangles'] if t['group'].startswith('protection_')}
        self.assertEqual(groups, {f'protection_1_{n}' for n in range(1, south['inserted'] + 1)})
        for t in env['triangles']:
            if t['group'].startswith('protection_'):
                self.assertEqual((t['boundary'], t['paroi_model_id']), ('appendage', 2))
            elif t['group'] == 'vitrage_1':
                self.assertAlmostEqual(t['direct_factor'], 1.0)
            elif t['group'] == 'vitrage_2':
                self.assertAlmostEqual(t['direct_factor'], 0.7)
        self.assertEqual(env['openings']['unassigned_groups'], [])
        self.assertGreater(env['summary']['areas_m2']['appendice'], 0.0)

    def test_ajouree_un_objet_par_famille_et_par_fenetre(self):
        """`k` doit s'appliquer une fois par protection traversée : chaque
        protection posée est un objet distinct de la scène translucide."""
        env = self._configure({'mur_1': {'protections': {'casquette': {**CASQUETTE_1M, 'k': 0.4},
                                                         'joue': JOUES}}})
        south = {f['group']: f for f in env['openings']['facades']}['mur_1']
        ajourees = [t for t in env['triangles'] if t.get('k') is not None]
        self.assertTrue(all(t['k'] == 0.4 for t in ajourees))
        # Un objet par fenêtre, pour la casquette seule : les joues sont opaques.
        self.assertEqual({t['obj'] for t in ajourees},
                         {f'protection_1_{n}_casquette' for n in range(1, south['inserted'] + 1)})

    def test_coupe_l_ete_pas_l_hiver(self):
        env = self._configure({'mur_1': {'protections': {'casquette': CASQUETTE_1M}}})
        noon = {f['group']: f for f in env['openings']['facades']}['mur_1']['direct_noon']
        # 21 juin, soleil à 66° : la casquette de 1 m couvre toute la baie ;
        # 21 décembre, soleil à 19° : elle n'en masque que le haut.
        self.assertLess(noon['june'], 0.2)
        self.assertGreater(noon['december'], 0.7)
        # Latitude inconnue : non calculé, et dit.
        env = self._configure({'mur_1': {'protections': {'casquette': CASQUETTE_1M}}}, latitude=None)
        self.assertIsNone({f['group']: f for f in env['openings']['facades']}['mur_1']['direct_noon'])

    def test_casquettes_filantes_recouvrement_dit(self):
        env = self._configure({'mur_1': {'protections': {'casquette': CASQUETTE_FILANTE}}})
        south = {f['group']: f for f in env['openings']['facades']}['mur_1']
        self.assertGreater(south['protection_overlaps'], 0)
        env = self._configure({'mur_1': {'protections': {'casquette': CASQUETTE_1M}}})
        self.assertEqual({f['group']: f for f in env['openings']['facades']}['mur_1']['protection_overlaps'], 0)

    def test_maillees_finement_avec_les_vitrages(self):
        env = self._configure({'mur_1': {'protections': {'casquette': CASQUETTE_1M, 'joue': JOUES}}},
                              max_edge_glazing_m=0.3)
        self.assertTrue(env['summary']['closed'])
        vertices = env['vertices']
        for t in env['triangles']:
            if t['group'].startswith('protection_'):
                a, b, c = (vertices[i] for i in t['v'])
                self.assertLessEqual(max(math.dist(a, b), math.dist(b, c), math.dist(c, a)), 0.3 + 1e-9)


class MigrationConversionTest(SimpleTestCase):
    """Lot 17 — la conversion des surcharges enregistrées (migration 0015) est
    la seule marche irréversible du lot : une façade qui portait « Casquette
    béton 1,0 m » doit retrouver SES paramètres, pas les défauts."""
    databases = []

    CATALOGUE_0014 = {
        7: {'id': 7, 'name': 'Casquette béton 1,0 m', 'family': 'casquette', 'paroi_model_id': 2,
            'k': None, 'params': {'p': 1.0, 'e_haut': 0.2, 'd_g': 0.5, 'd_d': 0.5, 'epaisseur': 0.12}},
        8: {'id': 8, 'name': 'Joues 0,4 m', 'family': 'joue', 'paroi_model_id': 2, 'k': None,
            'params': {'p': 0.4, 'cote': 'les_deux', 'e_lat': 0.1, 'd_h': 0.2, 'd_b': 0.0,
                       'epaisseur': 0.12}},
    }

    def _convert(self, overrides):
        migration = importlib.import_module('pyabcd.migrations.0015_thermal_protections_saisies')
        touched = migration.convert_overrides(overrides, self.CATALOGUE_0014)
        return overrides, touched

    def test_parametres_du_catalogue_retrouves(self):
        overrides, touched = self._convert({'mur_1': {'protection_ids': [7, 8], 'glazing_pct': 30}})
        self.assertTrue(touched)
        posed = overrides['mur_1']['protections']
        self.assertEqual(set(posed), {'casquette', 'joue'})
        self.assertEqual(posed['casquette']['p'], 1.0)
        self.assertEqual(posed['casquette']['paroi_model_id'], 2)
        self.assertEqual(posed['joue']['cote'], 'les_deux')
        # L'ancien champ est parti, le reste de la surcharge est intact.
        self.assertNotIn('protection_ids', overrides['mur_1'])
        self.assertEqual(overrides['mur_1']['glazing_pct'], 30)
        # Et le converti passe le contrôle d'aujourd'hui.
        self.assertEqual(list(_with(overrides)['overrides']['mur_1']['protections']),
                         ['casquette', 'joue'])

    def test_identifiant_mort_ignore_et_surcharge_intacte(self):
        overrides, touched = self._convert({'mur_1': {'protection_ids': [99]},
                                            'mur_2': {'wall_model_id': 5}})
        self.assertTrue(touched)
        # Rien d'inventé : pas de `protections`, et plus de `protection_ids`.
        self.assertEqual(overrides['mur_1'], {})
        self.assertEqual(overrides['mur_2'], {'wall_model_id': 5})

    def test_rien_a_convertir(self):
        overrides = {'mur_1': {'glazing_pct': 25}}
        _out, touched = self._convert(overrides)
        self.assertFalse(touched)
        self.assertEqual(overrides, {'mur_1': {'glazing_pct': 25}})


class ProtectionMeshAdviceTest(SimpleTestCase):
    """Lot 17 (D33) : la maille du vitrage place le bord de l'ombre. Une maille
    trop grossière est SIGNALÉE, jamais refusée."""
    databases = []

    def _south(self, **params):
        env = bc.configure(_prism_base(),
                           _with({'mur_1': {'protections': {'casquette': CASQUETTE_1M}}},
                                 glazing_pct=20, **params), latitude_deg=47.4)
        return {f['group']: f for f in env['openings']['facades']}['mur_1']

    def test_sans_raffinement_signale(self):
        mesh = self._south()['protection_mesh']
        self.assertIsNone(mesh['edge_m'])
        self.assertTrue(mesh['coarse'])
        # Jamais sous la maille la plus fine admise pour un vitrage.
        self.assertGreaterEqual(mesh['advised_m'], bc.MAX_EDGE_GLAZING_MIN_M)

    def test_maille_conseillee_ne_signale_plus(self):
        advised = self._south()['protection_mesh']['advised_m']
        self.assertFalse(self._south(max_edge_glazing_m=advised)['protection_mesh']['coarse'])
        # Deux fois plus grossière : signalée de nouveau, et la configuration
        # passe quand même (remarque, pas refus).
        coarse = self._south(max_edge_glazing_m=round(2 * advised, 2))
        self.assertTrue(coarse['protection_mesh']['coarse'])
        self.assertGreater(coarse['inserted'], 0)

    def test_maille_generale_seule_compte_aussi(self):
        """Sans maille propre aux vitrages, c'est la maille générale qui les
        subdivise — et c'est donc elle qui est jugée."""
        mesh = self._south(max_edge_m=1.0)['protection_mesh']
        self.assertEqual(mesh['edge_m'], 1.0)
        self.assertTrue(mesh['coarse'])

    def test_facade_sans_protection_sans_remarque(self):
        env = bc.configure(_prism_base(),
                           _with({'mur_1': {'protections': {'casquette': CASQUETTE_1M}}}, glazing_pct=20),
                           latitude_deg=47.4)
        facades = {f['group']: f for f in env['openings']['facades']}
        self.assertIn('protection_mesh', facades['mur_1'])
        self.assertNotIn('protection_mesh', facades['mur_2'])


class SolarByFacadeTest(SimpleTestCase):
    """La page Calcul reçoit le solaire transmis par façade (passe A)."""
    databases = []

    def test_par_mur_proprietaire(self):
        from . import simulation as sim
        from .test_simulation import CATALOGUE as SOLVER_CATALOGUE, GLASS, SUMMER_START, _box, _summer
        box = _box(mitoyen=False)
        for t in box['triangles'][4:6]:                 # mur_1, sud
            t['group'], t['paroi_model_id'] = 'vitrage_1', 2
        catalogue = {**SOLVER_CATALOGUE, 2: {'name': 'Vitrage', 'layers': GLASS, 'is_glazing': True,
                                             'frame_u': None, 'frame_fraction': None}}
        result = sim.run_study(box, catalogue, _summer(24), SUMMER_START, 19.0, 26.0)
        by_facade = result['indicators']['solar_transmitted_by_facade_kwh']
        self.assertEqual(list(by_facade), ['mur_1'])
        self.assertGreater(by_facade['mur_1'], 0.0)
        self.assertAlmostEqual(by_facade['mur_1'], result['indicators']['balance_a']['solar_transmitted_kwh'],
                               delta=0.2)
