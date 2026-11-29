"""Tests de la commande `manage.py tb_purge_orphans` (lot 7) — sans base, lancés
par `manage.py test`.

La purge elle-même (`cleanup.purge_orphans`) est testée en base réelle dans
`test_cleanup_integration.py`, avec un scénario qui passe par la commande. Ici,
seul ce que la commande ajoute : simulation annulée, comptes écrits, refus
traduit en erreur de commande. La transaction et la purge sont remplacées.
"""
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

COMMAND = 'pyabcd.management.commands.tb_purge_orphans'
SUMMARY = {'studies_deleted': 2, 'studies_updated': 1, 'links_removed': 5}


class PurgeCommandTest(SimpleTestCase):
    def _call(self, *args, purge=None, projeter=None):
        out = StringIO()
        with mock.patch(f'{COMMAND}.transaction') as transaction, \
                mock.patch(f'{COMMAND}.cleanup.purge_orphans', purge or mock.Mock(return_value=SUMMARY)), \
                mock.patch('pyabcd.api.v1.transversalite.projection.projeter_sans_echec',
                           projeter or mock.Mock(return_value=({}, None))):
            # Un MagicMock rend un __exit__ « vrai », qui avalerait l'exception.
            transaction.atomic.return_value.__exit__.return_value = False
            call_command('tb_purge_orphans', *args, stdout=out, stderr=out)
        return out.getvalue(), transaction

    def test_purge_ecrit_les_trois_comptes(self):
        output, transaction = self._call()
        self.assertIn("études supprimées : 2", output)
        self.assertIn("études modifiées (à revoir) : 1", output)
        self.assertIn("liens retirés : 5", output)
        self.assertNotIn("Simulation", output)
        transaction.set_rollback.assert_not_called()

    def test_simulation_annule_la_transaction(self):
        output, transaction = self._call('--dry-run')
        transaction.atomic.assert_called_once()
        transaction.set_rollback.assert_called_once_with(True)
        self.assertTrue(output.startswith("Simulation (rien n'est écrit)"))
        self.assertIn("études supprimées : 2", output)

    def test_refus_de_la_purge_en_erreur_de_commande(self):
        refus = mock.Mock(side_effect=RuntimeError("Purge refusée : la table usergroup ne contient aucun groupe."))
        with self.assertRaisesMessage(CommandError, "usergroup ne contient aucun groupe"):
            self._call(purge=refus)

    def test_les_groupes_touches_sont_reprojetes(self):
        """Transversalité : une étude supprimée ou passée « à revoir » change les
        colonnes réservées de son groupe. Reprojeté après la purge, jamais en
        simulation, et un échec se dit sans faire échouer la commande."""
        purge = mock.Mock(return_value={**SUMMARY, 'groups_touched': [3, 4]})
        projeter = mock.Mock(side_effect=[({}, None), (None, 'projection en échec')])
        output, _transaction = self._call(purge=purge, projeter=projeter)
        self.assertEqual([c.args for c in projeter.call_args_list], [(3,), (4,)])
        self.assertIn("Groupe 4 : projection en échec", output)

        projeter = mock.Mock(return_value=({}, None))
        self._call('--dry-run', purge=purge, projeter=projeter)
        projeter.assert_not_called()
