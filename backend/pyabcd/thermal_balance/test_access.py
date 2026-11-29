"""Droits du module Bilan thermique — sans base, lancés par `manage.py test`.

Tout le module est réservé au rôle ADMIN, lecture comprise, et l'appartenance au
groupe reste exigée (`endpoints/thermal_balance/_access.py`). Ces tests doublent
`autorization` et les lectures en base : ils vérifient la règle et, surtout, que
les deux voies de lancement — la voie directe (`tb_run`) et l'orchestrateur
(`tb_parc_run`) — ne démarrent rien pour qui n'est pas ADMIN.

Les scénarios avec une vraie base (`test_*_integration.py`) couvrent les autres
endpoints, un par un.
"""
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase


def _droits(membre=True, admin=True):
    droits = mock.MagicMock()
    droits.return_value.group.return_value = membre
    droits.return_value.admin.return_value = admin
    return droits


class ModuleRefusalTest(SimpleTestCase):
    """`module_refusal` : connexion, puis groupe, puis rôle ADMIN."""
    databases = []

    def _refus(self, email='agent@exemple.fr', group_id=7, **droits):
        from ..api.v1.endpoints.thermal_balance import _access
        requete = SimpleNamespace(user={'email': email})
        with mock.patch.object(_access, 'autorization', _droits(**droits)) as fabrique:
            return _access.module_refusal(requete, group_id), fabrique

    def test_un_admin_membre_passe(self):
        refus, _fabrique = self._refus()
        self.assertIsNone(refus)

    def test_un_membre_sans_role_admin_est_refuse(self):
        refus, _fabrique = self._refus(admin=False)
        self.assertEqual(refus.status_code, 403)
        self.assertIn(b'ADMIN', refus.content)

    def test_un_admin_hors_du_groupe_est_refuse(self):
        # ADMIN ouvre le module, pas les données d'un groupe dont on n'est pas membre.
        refus, _fabrique = self._refus(membre=False)
        self.assertEqual(refus.status_code, 403)
        self.assertIn('membre'.encode(), refus.content)

    def test_sans_groupe_seul_le_role_compte(self):
        # Catalogues et réglages globaux : aucun groupe à contrôler.
        refus, fabrique = self._refus(group_id=None, membre=False)
        self.assertIsNone(refus)
        fabrique.return_value.group.assert_not_called()

    def test_sans_email_refus_sans_lever(self):
        # `autorization(None)` prendrait None pour une requête et lèverait.
        refus, fabrique = self._refus(email=None)
        self.assertEqual(refus.status_code, 403)
        fabrique.assert_not_called()


class LancementsReservesAuxAdminsTest(SimpleTestCase):
    """Les deux voies de lancement refusent tout non-ADMIN avant de rien démarrer."""
    databases = []

    def _post(self, view, body):
        from rest_framework.test import APIRequestFactory, force_authenticate
        requete = APIRequestFactory().post('/v1/thermalbalance', body, format='json')
        force_authenticate(requete, user={'email': 'agent@exemple.fr'})
        return view(requete)

    def test_orchestrateur_refuse_au_membre_non_admin(self):
        from ..api.v1.endpoints.thermal_balance import _access
        from ..api.v1.endpoints.thermal_balance import tb_parc_run as module
        with mock.patch.object(_access, 'autorization', _droits(admin=False)), \
             mock.patch.object(module.parc, 'start_run') as demarre:
            reponse = self._post(module.tb_parc_run, {'group_id': 7})
        self.assertEqual(reponse.status_code, 403)
        demarre.assert_not_called()

    def test_orchestrateur_lance_pour_un_admin_membre(self):
        from ..api.v1.endpoints.thermal_balance import _access
        from ..api.v1.endpoints.thermal_balance import tb_parc_run as module
        with mock.patch.object(_access, 'autorization', _droits()), \
             mock.patch.object(module.parc, 'start_run') as demarre, \
             mock.patch.object(module.parc, 'describe_run', return_value={'id': 1}):
            reponse = self._post(module.tb_parc_run, {'group_id': 7})
        self.assertEqual(reponse.status_code, 202)
        demarre.assert_called_once()

    def test_voie_directe_refusee_au_membre_non_admin(self):
        from ..api.v1.endpoints.thermal_balance import _access
        from ..api.v1.endpoints.thermal_balance import tb_run as module
        etude = SimpleNamespace(pk=3, group_id=7)
        with mock.patch.object(_access, 'autorization', _droits(admin=False)), \
             mock.patch.object(_access, 'ThermalStudy') as modele, \
             mock.patch.object(module.jobs, 'launch') as lance:
            modele.objects.filter.return_value.first.return_value = etude
            reponse = self._post(module.tb_run, {'study_id': 3})
        self.assertEqual(reponse.status_code, 403)
        lance.assert_not_called()

    def test_generation_d_environnement_refusee_au_membre_non_admin(self):
        from ..api.v1.endpoints.thermal_balance import _access
        from ..api.v1.endpoints.thermal_balance import tb_environment_generate as module
        etude = SimpleNamespace(pk=3, group_id=7)
        with mock.patch.object(_access, 'autorization', _droits(admin=False)), \
             mock.patch.object(_access, 'ThermalStudy') as modele, \
             mock.patch.object(module.jobs, 'launch') as lance:
            modele.objects.filter.return_value.first.return_value = etude
            reponse = self._post(module.tb_environment_generate, {'study_id': 3, 'radius_m': 100})
        self.assertEqual(reponse.status_code, 403)
        lance.assert_not_called()
