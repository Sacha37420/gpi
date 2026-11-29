"""
Tests du bloc `recalculation` rendu par les deux portes de saisie
(to_do_recalcul.md §4.2, lot 2).

**Ce que ces tests protègent, et contre quoi.** La boucle « un appel de
`calculateForce` par kind de la base » a été remplacée par un unique appel
`calculateForce(-1, [bat_id], group_id, colonnes_modifiees=...)`. Les clés de
la réponse, elles, n'ont pas le droit de bouger : `POST /public-api/valueset`
les documente, et des appelants tiers peuvent les lire. Chaque test ci-dessous
fixe une correspondance entre un retour de `calculateForce` et le bloc rendu —
y compris pour les cas que l'ancienne boucle produisait, afin qu'un tiers ne
voie aucune différence là où il n'y en a pas.

Le seul statut nouveau est `not_needed` : aucune méthode du groupe ne lit la
colonne modifiée. Il est testé explicitement, avec son `success_rate` à 100 —
un appelant qui ne lit que ce taux ne doit pas croire à un échec.

Exécution, depuis `backend/` :
    python run_pure_tests.py pyabcd.api.v1.endpoints.values.test_recalcul_resume
"""

import unittest

from . import recalcul_resume as rr

#: Les clés que la porte publique documente : aucune ne doit disparaître.
CLES_DU_CONTRAT = {'status', 'calculations_attempted', 'calculations_successful',
                   'calculations_failed', 'success_rate'}


class ContratDeLaReponse(unittest.TestCase):

    def test_tous_les_calculs_reussis(self):
        bloc = rr.resume(True, {'status': 'success', 'successful_kinds': 3,
                                'total_kinds': 3, 'kind_ids': [1, 4, 8]},
                         noms={1: 'Carbone', 4: 'RGA', 8: 'Canicule'})
        self.assertEqual(bloc['status'], 'all_success')
        self.assertEqual(bloc['calculations_attempted'], 3)
        self.assertEqual(bloc['calculations_successful'], 3)
        self.assertEqual(bloc['calculations_failed'], 0)
        self.assertEqual(bloc['success_rate'], 100.0)
        self.assertEqual(bloc['kind_ids'], [1, 4, 8])
        self.assertFalse(CLES_DU_CONTRAT - set(bloc), "clé du contrat manquante")
        self.assertEqual([(d['kind_name'], d['status']) for d in bloc['details']],
                         [('Carbone', 'success'), ('RGA', 'success'),
                          ('Canicule', 'success')])

    def test_succes_partiel(self):
        bloc = rr.resume(True, {
            'status': 'partial', 'successful_kinds': 2, 'total_kinds': 3,
            'kind_ids': [1, 4, 8], 'failed_kinds': [4],
            'not_calculated': [{'bat_id': 7, 'kind_id': 4, 'error': 'colonne en échec'}],
        }, noms={1: 'Carbone', 4: 'RGA', 8: 'Canicule'})
        self.assertEqual(bloc['status'], 'partial_success')
        self.assertEqual(bloc['calculations_failed'], 1)
        self.assertEqual(bloc['success_rate'], 66.67)
        rga = next(d for d in bloc['details'] if d['kind_id'] == 4)
        self.assertEqual((rga['status'], rga['error']), ('failed', 'colonne en échec'))
        carbone = next(d for d in bloc['details'] if d['kind_id'] == 1)
        self.assertNotIn('error', carbone)

    def test_tous_les_calculs_echoues(self):
        bloc = rr.resume(False, {
            'error': 'Tous les calculs ont échoué', 'successful_kinds': 0,
            'total_kinds': 2, 'kind_ids': [1, 4], 'failed_kinds': [1, 4],
            'not_calculated': [{'kind_id': 1, 'error': 'boum'},
                               {'kind_id': 4, 'error': 'boum'}],
        })
        self.assertEqual(bloc['status'], 'all_failed')
        self.assertEqual(bloc['calculations_attempted'], 2)
        self.assertEqual(bloc['calculations_failed'], 2)
        self.assertEqual(bloc['success_rate'], 0.0)
        self.assertEqual([d['kind_name'] for d in bloc['details']],
                         ['Kind_1', 'Kind_4'],
                         "un libellé manquant retombe sur Kind_<id>, comme avant")

    def test_les_avertissements_remontent(self):
        reserve = "kind_id=8 : ajouté pour une colonne de sortie partagée"
        bloc = rr.resume(True, {'successful_kinds': 1, 'total_kinds': 1,
                                'kind_ids': [8], 'warnings': [reserve]})
        self.assertEqual(bloc['warnings'], [reserve])

    def test_refus_avant_tout_calcul(self):
        bloc = rr.resume_derreur('GROUPE_INCONNU')
        self.assertEqual(bloc['status'], 'error')
        self.assertEqual(bloc['message'], 'GROUPE_INCONNU')
        self.assertEqual((bloc['calculations_attempted'],
                          bloc['calculations_successful'],
                          bloc['calculations_failed']), (0, 0, 0))

    def test_tout_statut_produit_est_declare(self):
        produits = {
            rr.resume(True, {'successful_kinds': 1, 'total_kinds': 1,
                             'kind_ids': [1]})['status'],
            rr.resume(True, {'successful_kinds': 1, 'total_kinds': 2,
                             'kind_ids': [1, 2], 'failed_kinds': [2]})['status'],
            rr.resume(False, {'successful_kinds': 0, 'total_kinds': 1,
                              'kind_ids': [1]})['status'],
            rr.resume(True, {'successful_kinds': 0, 'total_kinds': 0,
                             'kind_ids': []})['status'],
            rr.resume_derreur('x')['status'],
        }
        self.assertFalse(produits - set(rr.STATUTS))


class RienARecalculer(unittest.TestCase):
    """Le statut nouveau, et le cas limite dont il doit se distinguer."""

    def test_aucune_methode_ne_lit_la_colonne(self):
        bloc = rr.resume(True, {
            'status': 'success', 'successful_kinds': 0, 'total_kinds': 0,
            'kind_ids': [],
            'message': 'Aucune méthode de calcul ne dépend des colonnes modifiées',
        })
        self.assertEqual(bloc['status'], 'not_needed')
        self.assertEqual(bloc['calculations_attempted'], 0)
        self.assertEqual(bloc['calculations_failed'], 0)
        # Le point qui compte : un appelant qui ne lit que le taux ne doit pas
        # conclure à un échec.
        self.assertEqual(bloc['success_rate'], 100.0)
        self.assertEqual(bloc['details'], [])
        self.assertIn('dépend', bloc['message'])

    def test_un_refus_sans_aucun_kind_nomme_reste_une_erreur(self):
        # Cas limite : `calculateForce` échoue avant d'avoir pu retenir un
        # kind. Zéro méthode tentée ET success=False : confondre ce cas avec
        # `not_needed` ferait passer un refus pour un succès.
        bloc = rr.resume(False, {'error': 'Aucun type de calcul disponible pour ce groupe',
                                 'total_kinds': 0, 'kind_ids': []})
        self.assertEqual(bloc['status'], 'error')
        self.assertEqual(bloc['success_rate'], 0.0)
