"""Tests du point moyen d'un bâtiment (lot 1) — sans base, lancés par `manage.py test`.

Le calcul lui-même (`cleanup.summarize_coordinates`) est pur ; ce qui lit la
table d'inputs est testé à part, en base réelle, dans
`test_study_open_integration.py`.
"""
from django.test import SimpleTestCase

from .cleanup import distance_m, summarize_coordinates
from .sites import DISPERSION_WARNING_M, _natural_key, coordinate_warnings


class DistanceTest(SimpleTestCase):
    def test_point_identique(self):
        self.assertEqual(distance_m(48.0, 2.0, 48.0, 2.0), 0.0)

    def test_un_millieme_de_degre_de_latitude(self):
        # 0,001° de latitude ≈ 111,2 m partout.
        self.assertAlmostEqual(distance_m(48.0, 2.0, 48.001, 2.0), 111.2, delta=0.2)

    def test_longitude_raccourcie_par_la_latitude(self):
        # À 60° de latitude, un degré de longitude vaut la moitié d'un degré à l'équateur.
        equateur = distance_m(0.0, 0.0, 0.0, 0.001)
        self.assertAlmostEqual(distance_m(60.0, 0.0, 60.0, 0.001), equateur / 2, delta=0.1)


class SummarizeCoordinatesTest(SimpleTestCase):
    def test_moyenne_et_dispersion(self):
        summary = summarize_coordinates([(48.0, 2.0), (48.002, 2.0)])
        self.assertAlmostEqual(summary['latitude'], 48.001)
        self.assertAlmostEqual(summary['longitude'], 2.0)
        self.assertEqual((summary['rows_used'], summary['rows_excluded']), (2, 0))
        # Chaque ligne est à 0,001° du point moyen.
        self.assertAlmostEqual(summary['dispersion_m'], 111.2, delta=0.2)

    def test_lignes_exclues_et_comptees(self):
        summary = summarize_coordinates([
            (48.0, 2.0),
            (None, 2.0),        # sans latitude
            ('', ''),           # vide
            ('abc', 2.0),       # illisible
            (0, 0),             # géocodage raté
            (95.0, 2.0),        # hors bornes
            ('48,0', '2,0'),    # virgule décimale : lisible
        ])
        self.assertEqual((summary['rows_used'], summary['rows_excluded']), (2, 5))
        self.assertAlmostEqual(summary['latitude'], 48.0)
        self.assertEqual(summary['dispersion_m'], 0.0)

    def test_aucune_ligne_geolocalisee(self):
        summary = summarize_coordinates([(None, None), (0.0, 0.0)])
        self.assertEqual(summary, {
            'latitude': None, 'longitude': None,
            'rows_used': 0, 'rows_excluded': 2, 'dispersion_m': None,
        })

    def test_aucune_ligne(self):
        self.assertEqual(summarize_coordinates([])['rows_used'], 0)


class CoordinateWarningsTest(SimpleTestCase):
    def _codes(self, pairs):
        return [w['code'] for w in coordinate_warnings(summarize_coordinates(pairs), len(pairs))]

    def test_sans_coordonnees_seul_avertissement(self):
        self.assertEqual(self._codes([(None, None), (None, None)]), ['no_coordinates'])

    def test_message_renvoie_vers_la_collecte(self):
        message = coordinate_warnings(summarize_coordinates([(None, None)]), 1)[0]['message']
        self.assertIn('API Adresse', message)
        self.assertIn('RNB', message)

    def test_ligne_exclue(self):
        self.assertEqual(self._codes([(48.0, 2.0), (None, None)]), ['rows_without_coordinates'])

    def test_dispersion_au_dela_du_seuil(self):
        # Deux lignes à ~111 m l'une de l'autre : chacune à ~56 m du point moyen,
        # au-delà de DISPERSION_WARNING_M (50 m).
        self.assertEqual(DISPERSION_WARNING_M, 50.0)
        self.assertEqual(self._codes([(48.0, 2.0), (48.001, 2.0)]), ['dispersion'])

    def test_dispersion_en_deca_du_seuil(self):
        self.assertEqual(self._codes([(48.0, 2.0), (48.0005, 2.0)]), [])


class NaturalKeyTest(SimpleTestCase):
    def test_numeros_dans_l_ordre(self):
        self.assertEqual(sorted(['S10', 's2', 'S1', 'B'], key=_natural_key), ['B', 'S1', 's2', 'S10'])
