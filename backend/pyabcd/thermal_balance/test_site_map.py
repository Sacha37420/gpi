"""Tests de la carte des flux d'un site (transversalité, lot 7) — sans base,
lancés par `manage.py test`.

`site_map.assemble` reçoit des études écrites à la main : deux bâtiments d'un
triangle chacun, dont l'attendu se vérifie de tête ou par l'inverse exact des
fonctions de `geodata`.
"""
import math

from django.test import SimpleTestCase

from . import geodata
from . import site_map as sm

LAT, LON = 48.85, 2.35


def _flux(hiver, ete=None, aires=None, **autres):
    n = len(hiver)
    return {
        'winter_out_kwh_m2': hiver, 'summer_in_kwh_m2': ete or [0.0] * n,
        'area_m2': aires or [1.0] * n, 'adiabatic': [], 'appendage': [],
        'mesh': {'vertices': [[0, 0, 0], [1, 0, 0], [0, 1, 0]] + [[0, 0, 1]] * (n - 1),
                 'triangles': [[0, 1, 2]] * n, 'groups': ['mur_1'] * n},
        **autres,
    }


def _etude(id_batiment, flux, lat=LAT, lon=LON, nord=0.0, sol=35.0, **autres):
    return {'id_batiment': id_batiment, 'study_id': 1, 'flux': flux, 'stale': False,
            'computed_at': '2026-10-24T10:00:00', 'georef_lat': lat, 'georef_lon': lon,
            'georef_north_offset_deg': nord, 'georef_ground_z': sol, **autres}


class SiteMapTest(SimpleTestCase):
    databases = []

    def test_les_batiments_rejoignent_le_repere_du_site(self):
        """B2 a son origine 0,001° plus à l'est et un sol 3 m plus haut : son
        sommet (0, 0, 0) tombe à ~73 m à l'est de celle de B1, à 3 m."""
        carte = sm.assemble([_etude('B1', _flux([1.0])),
                             _etude('B2', _flux([1.0]), lon=LON + 0.001, sol=38.0)])
        x, y, z = carte['vertices'][3]
        attendu = math.radians(0.001) * geodata.EARTH_RADIUS_M * math.cos(math.radians(LAT))
        self.assertAlmostEqual(x, attendu, places=2)
        self.assertAlmostEqual(y, 0.0, places=3)
        self.assertEqual(z, 3.0)
        self.assertEqual(carte['vertices'][0], [0.0, 0.0, 0.0], "B1 donne l'origine et le sol")

    def test_la_rotation_du_repere_d_etude_est_defaite(self):
        """Repère d'étude tourné de 30° : le point du site, ramené par la
        rotation directe de `geodata`, redonne le point local de départ."""
        flux = _flux([1.0])
        flux['mesh']['vertices'] = [[10.0, 0.0, 0.0], [0, 0, 0], [0, 1, 0]]
        carte = sm.assemble([_etude('B1', flux, nord=30.0)])
        est, nord, _z = carte['vertices'][0]
        self.assertAlmostEqual(math.hypot(est, nord), 10.0, places=2)
        x, y = geodata._rotate_xy(est, nord, 30.0)
        self.assertAlmostEqual((x, y)[0], 10.0, places=2)
        self.assertAlmostEqual((x, y)[1], 0.0, places=2)

    def test_une_seule_legende_sur_la_concatenation(self):
        """B1 à 10, B2 à 100 : séparément, chaque carte aurait sa propre borne
        haute ; ensemble, une seule, et elle voit les 100."""
        carte = sm.assemble([_etude('B1', _flux([10.0] * 3)), _etude('B2', _flux([100.0] * 3))])
        self.assertEqual(carte['winter']['scale']['max'], 100.0)
        self.assertEqual(carte['winter']['scale']['min'], 10.0)
        self.assertEqual(carte['winter']['values'], [10.0] * 3 + [100.0] * 3)

    def test_les_index_suivent_la_concatenation(self):
        f2 = _flux([5.0, 6.0])
        f2['adiabatic'], f2['appendage'] = [0], [1]
        carte = sm.assemble([_etude('B1', _flux([1.0])), _etude('B2', f2)])
        self.assertEqual(carte['triangles'][1], [3, 4, 5])
        self.assertEqual((carte['adiabatic'], carte['appendage']), ([1], [2]))
        self.assertEqual([(b['id_batiment'], b['first_triangle'], b['triangles'])
                          for b in carte['buildings']], [('B1', 0, 1), ('B2', 1, 2)])
        # Mitoyen et appendice hors de la légende, comme sur la carte d'un bâtiment.
        self.assertEqual(carte['winter']['scale']['counted'], 1)

    def test_chaque_absence_est_nommee_avec_sa_raison(self):
        sans_maillage = _flux([1.0])
        sans_maillage['mesh'] = {}
        carte = sm.assemble([
            _etude('B1', _flux([1.0])),
            {'id_batiment': 'B2', 'study_id': None, 'flux': None},
            _etude('B3', None),
            _etude('B4', sans_maillage),
            _etude('B5', _flux([1.0]), lat=None),
            _etude('B6', _flux([1.0]), sol=None),
        ])
        self.assertEqual([b['id_batiment'] for b in carte['buildings']], ['B1'])
        self.assertEqual(carte['excluded'], [
            {'id_batiment': 'B2', 'raison': sm.SANS_ETUDE},
            {'id_batiment': 'B3', 'raison': sm.SANS_RESULTAT},
            {'id_batiment': 'B4', 'raison': sm.SANS_MAILLAGE},
            {'id_batiment': 'B5', 'raison': sm.SANS_REPERE},
            {'id_batiment': 'B6', 'raison': sm.SANS_ALTITUDE},
        ])

    def test_le_plafond_ecarte_et_nomme(self):
        carte = sm.assemble([_etude('B1', _flux([1.0] * 3)), _etude('B2', _flux([1.0] * 3)),
                             _etude('B3', _flux([1.0]))], plafond=4)
        self.assertEqual([b['id_batiment'] for b in carte['buildings']], ['B1', 'B3'])
        self.assertEqual(carte['excluded'][0]['id_batiment'], 'B2')
        self.assertIn('4 triangles', carte['excluded'][0]['raison'])

    def test_perime_et_allege_sont_dits(self):
        carte = sm.assemble([_etude('B1', _flux([1.0], aggregated={'by': 'group'}), stale=True)])
        self.assertTrue(carte['buildings'][0]['stale'])
        self.assertTrue(carte['aggregated'])

    def test_un_site_sans_aucun_batiment_montrable(self):
        carte = sm.assemble([{'id_batiment': 'B1', 'study_id': None, 'flux': None}])
        self.assertEqual((carte['vertices'], carte['buildings']), ([], []))
        self.assertEqual(len(carte['excluded']), 1)
        self.assertIsNone(carte['winter']['scale']['high'])


class SiteResultsEndpointTest(SimpleTestCase):
    """`v1/thermalbalancesiteresultsget`, par son point d'entrée DRF : membre du
    groupe et rôle ADMIN exigés (tout le module), site inconnu en 404. Les droits
    sont lus par `_access`, la lecture (`describe_site`) est doublée."""
    databases = []

    def _get(self, params, membre=True, admin=True, lecture=None):
        from unittest import mock

        from rest_framework.test import APIRequestFactory, force_authenticate

        from ..api.v1.endpoints.thermal_balance import _access
        from ..api.v1.endpoints.thermal_balance import tb_site_results_get as module
        requete = APIRequestFactory().get('/v1/thermalbalancesiteresultsget', params)
        force_authenticate(requete, user={'email': 'agent@exemple.fr'})
        droits = mock.MagicMock()
        droits.return_value.group.return_value = membre
        droits.return_value.admin.return_value = admin
        with mock.patch.object(_access, 'autorization', droits), \
             mock.patch.object(module, 'transaction'), \
             mock.patch.object(module.services, 'describe_site',
                               lecture or mock.Mock(return_value={'id_site': 'S1', 'map': {}})) as lu:
            return module.tb_site_results_get(requete), lu

    def test_un_admin_membre_lit_la_carte_de_son_site(self):
        reponse, lu = self._get({'group_id': 7, 'id_site': 'S1'})
        self.assertEqual(reponse.status_code, 200)
        lu.assert_called_once_with(7, 'S1')

    def test_un_non_membre_est_refuse(self):
        reponse, lu = self._get({'group_id': 7, 'id_site': 'S1'}, membre=False)
        self.assertEqual(reponse.status_code, 403)
        lu.assert_not_called()

    def test_un_membre_sans_role_admin_est_refuse(self):
        # Le module entier est réservé à l'ADMIN : être membre du groupe ne suffit plus.
        reponse, lu = self._get({'group_id': 7, 'id_site': 'S1'}, admin=False)
        self.assertEqual(reponse.status_code, 403)
        lu.assert_not_called()

    def test_un_site_inconnu_est_un_404(self):
        from unittest import mock

        from . import services
        reponse, _lu = self._get({'group_id': 7, 'id_site': 'S9'},
                                 lecture=mock.Mock(side_effect=services.ServiceError("inconnu")))
        self.assertEqual(reponse.status_code, 404)

    def test_les_parametres_sont_exiges(self):
        self.assertEqual(self._get({'group_id': 7})[0].status_code, 400)
        self.assertEqual(self._get({'id_site': 'S1'})[0].status_code, 400)
