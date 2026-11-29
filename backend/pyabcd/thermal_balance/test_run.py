"""Tests du calcul d'une étude (lot 6) — sans base, lancés par `manage.py test`.

La partie pure de `calculation.py` : prérequis et refus lisible, motif de
péremption, échelle de la légende (bornes rondes, quantile pondéré par l'aire,
mitoyens exclus), bilan par poste et bouclage, préparation de la réponse,
avancement de la tâche. Le parcours en base (tâche jouée de bout en bout,
résultat enregistré puis périmé, étude supprimée, 409) est dans
`test_run_integration.py`.
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from django.test import SimpleTestCase

from . import calculation as calc
from . import simulation as sim

READY = {
    'environment': True, 'building_validated': True, 'building_configured': True,
    'building_pending': False, 'unassigned_groups': [], 'has_series': True,
    'frame': {'matches': True, 'distance_m': 0.0, 'reasons': []}, 'setpoints': True,
}

T0 = datetime(2026, 10, 6, 8, 0, tzinfo=timezone.utc)


def _facts(**kw):
    return {**READY, **kw}


def _codes(missing):
    return [m['code'] for m in missing]


class PrerequisitesTest(SimpleTestCase):
    def test_tout_est_pret(self):
        self.assertEqual([], calc.missing_prerequisites(READY))

    def test_rien_n_est_fait_tout_est_dit_dans_l_ordre_du_parcours(self):
        missing = calc.missing_prerequisites({})
        self.assertEqual(['environment', 'building', 'weather', 'setpoints'], _codes(missing))
        self.assertEqual(['environment', 'environment', 'weather', 'weather'], [m['step'] for m in missing])

    def test_batiment_valide_non_configure(self):
        missing = calc.missing_prerequisites(_facts(building_configured=False))
        self.assertEqual(['building_configured'], _codes(missing))
        self.assertEqual('building', missing[0]['step'])
        self.assertIn('Bâtiment non configuré', missing[0]['message'])

    def test_configuration_a_reappliquer(self):
        missing = calc.missing_prerequisites(_facts(building_configured=False, building_pending=True))
        self.assertIn('réappliquez', missing[0]['message'])

    def test_parois_sans_modele_nommees(self):
        missing = calc.missing_prerequisites(_facts(unassigned_groups=['toiture_2', '']))
        self.assertEqual(['unassigned'], _codes(missing))
        self.assertIn('toiture_2', missing[0]['message'])
        self.assertIn('(sans nom)', missing[0]['message'])

    def test_serie_hors_repere_refusee_avec_son_motif(self):
        frame = {'matches': False, 'distance_m': 0.0,
                 'reasons': ["Le cap du repère a changé (0° → 10°) : les azimuts solaires de la série ne valent plus."]}
        missing = calc.missing_prerequisites(_facts(frame=frame))
        self.assertEqual(['weather_frame'], _codes(missing))
        self.assertIn('cap du repère', missing[0]['message'])

    def test_point_deplace_de_plus_d_un_kilometre_refuse_aussi(self):
        frame = {'matches': False, 'distance_m': 2200.0,
                 'reasons': ["La série a été récupérée à 2.2 km du centre actuel du repère."]}
        self.assertEqual(['weather_frame'], _codes(calc.missing_prerequisites(_facts(frame=frame))))

    def test_serie_sans_point_enregistre_acceptee(self):
        # frame_check rend None quand fetch_info ne porte pas de point.
        self.assertEqual([], calc.missing_prerequisites(_facts(frame=None)))

    def test_consignes_manquantes(self):
        self.assertEqual(['setpoints'], _codes(calc.missing_prerequisites(_facts(setpoints=False))))

    def test_message_de_refus_liste_chaque_manque(self):
        message = calc.refusal_message(calc.missing_prerequisites(_facts(has_series=False, setpoints=False)))
        self.assertTrue(message.startswith("Calcul impossible"))
        self.assertEqual(3, len(message.splitlines()))


class StaleReasonsTest(SimpleTestCase):
    def _stamps(self, **kw):
        values = {'study': T0, 'environment': T0, 'building': T0,
                  'weather': {'updated_at': T0, 'heating_setpoint_c': 19.0, 'cooling_setpoint_c': 26.0,
                              'fetched_at': '2026-10-06T07:00:00+00:00'}}
        values.update(kw)
        return calc.stamps(values['study'], values['environment'], values['building'], values['weather'])

    def test_rien_n_a_change(self):
        self.assertEqual([], calc.stale_reasons(self._stamps(), self._stamps()))

    def test_consignes_changees_avec_avant_et_apres(self):
        later = T0 + timedelta(minutes=5)
        current = self._stamps(weather={'updated_at': later, 'heating_setpoint_c': 20.0,
                                        'cooling_setpoint_c': 26.0, 'fetched_at': '2026-10-06T07:00:00+00:00'})
        reasons = calc.stale_reasons(self._stamps(), current)
        self.assertEqual(1, len(reasons))
        self.assertIn('19 / 26 °C → 20 / 26 °C', reasons[0])

    def test_nouvelle_serie(self):
        later = T0 + timedelta(minutes=5)
        current = self._stamps(weather={'updated_at': later, 'heating_setpoint_c': 19.0,
                                        'cooling_setpoint_c': 26.0, 'fetched_at': '2026-10-06T09:00:00+00:00'})
        self.assertIn('nouvelle série', calc.stale_reasons(self._stamps(), current)[0])

    def test_environnement_batiment_et_lignes(self):
        later = T0 + timedelta(seconds=1)
        reasons = calc.stale_reasons(self._stamps(), self._stamps(study=later, environment=later, building=later))
        self.assertEqual(3, len(reasons))
        self.assertIn('lignes du bâtiment', reasons[0])
        self.assertIn('environnement', reasons[1])
        self.assertIn('bâtiment a changé', reasons[2])

    def test_ligne_disparue(self):
        reasons = calc.stale_reasons(self._stamps(), self._stamps(building=None))
        self.assertEqual(["Le bâtiment étudié n'existe plus."], reasons)

    def test_sans_trace_des_entrees(self):
        self.assertIn('motif inconnu', calc.stale_reasons(None, self._stamps())[0])


class ScaleTest(SimpleTestCase):
    def test_bornes_rondes(self):
        cases = {0.07: 0.08, 1.0: 1.0, 1.01: 1.5, 2.2: 2.5, 7.0: 8.0, 9.0: 10.0, 42.0: 50.0, 130.0: 150.0}
        for value, expected in cases.items():
            self.assertAlmostEqual(expected, calc.nice_ceil(value), msg=value)
        self.assertIsNone(calc.nice_ceil(0.0))
        self.assertIsNone(calc.nice_ceil(-1.0))

    def test_quantile_pondere_par_l_aire(self):
        # Un grand mur à 10, beaucoup de petits triangles de vitrage à 100 :
        # par triangle, le 98ᵉ centile serait 100 ; par l'aire, c'est le mur.
        pairs = [(10.0, 100.0)] + [(100.0, 0.05)] * 20
        self.assertEqual(10.0, calc.weighted_quantile(pairs, 0.98))
        self.assertEqual(100.0, calc.weighted_quantile(pairs, 0.995))

    def test_echelle_de_zero_au_quantile_arrondi(self):
        values = [12.0, 30.0, 45.0, 400.0]
        areas = [50.0, 30.0, 19.0, 1.0]
        scale = calc.flux_scale(values, areas)
        self.assertEqual(0.0, scale['low'])
        self.assertEqual(50.0, scale['high'])   # quantile pondéré 45 → 50
        self.assertEqual([0.0, 10.0, 20.0, 30.0, 40.0, 50.0], scale['steps'])
        self.assertEqual((1, 1.0), (scale['above'], scale['above_area_m2']))
        self.assertEqual((12.0, 400.0), (scale['min'], scale['max']))

    def test_mitoyens_exclus(self):
        values = [0.0, 0.0, 20.0]
        scale = calc.flux_scale(values, [100.0, 100.0, 10.0], excluded=[0, 1])
        self.assertEqual((1, 20.0, 20.0), (scale['counted'], scale['min'], scale['high']))

    def test_tout_nul_pas_d_echelle(self):
        scale = calc.flux_scale([0.0, 0.0], [1.0, 1.0])
        self.assertIsNone(scale['high'])
        self.assertEqual([], scale['steps'])
        self.assertEqual(0.0, scale['max'])

    def test_vide(self):
        self.assertEqual(0, calc.flux_scale([], [])['counted'])


class BalanceTest(SimpleTestCase):
    def test_postes_dans_l_ordre_et_bouclage(self):
        balance = {'envelope_kwh': -900.0, 'solar_transmitted_kwh': 300.0, 'frames_kwh': -50.0,
                   'ventilation_kwh': -400.0, 'internal_gains_kwh': 100.0, 'hvac_kwh': 950.0,
                   'storage_kwh': 0.0, 'closure_error_kwh': 0.0}
        table = calc.balance_table(balance)
        self.assertEqual(['envelope_kwh', 'solar_transmitted_kwh', 'frames_kwh', 'ventilation_kwh',
                          'internal_gains_kwh', 'hvac_kwh'], [r['key'] for r in table['rows']])
        self.assertTrue(table['closed'])
        self.assertEqual(0.0, table['closure_relative'])

    def test_bilan_qui_ne_boucle_pas(self):
        table = calc.balance_table({'envelope_kwh': -100.0, 'hvac_kwh': 90.0, 'closure_error_kwh': -10.0})
        self.assertFalse(table['closed'])
        self.assertAlmostEqual(10.0 / 190.0, table['closure_relative'], places=5)

    def test_sans_bilan(self):
        table = calc.balance_table(None)
        self.assertEqual(([], None, False), (table['rows'], table['closure_relative'], table['closed']))


class PayloadTest(SimpleTestCase):
    def _flux(self):
        return {
            'unit': 'kWh/m²',
            'winter_out_kwh_m2': [10.0, 0.0, 30.0],
            'summer_in_kwh_m2': [1.0, 0.0, 5.0],
            'winter_hours': 5088, 'summer_hours': 2928,
            'adiabatic': [1],
            'area_m2': [2.0, 3.0, 1.0],
            'mesh': {'vertices': [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
                     'triangles': [[0, 1, 2], [0, 1, 3], [0, 2, 3]],
                     'groups': ['mur_1', 'mur_2_mitoyen', 'vitrage_1']},
        }

    def test_reponse(self):
        now = calc.stamps(T0, T0, T0, None)
        params = {'n_triangles': 3, 'warnings': ["Calcul sans ombrage : …"], 'inputs': now}
        payload = calc.result_payload(params, {'heating_kwh': 1.0, 'balance_a': {'hvac_kwh': 1.0}},
                                      self._flux(), False, T0, now)
        self.assertEqual((False, []), (payload['stale'], payload['stale_reasons']))
        self.assertEqual(["Calcul sans ombrage : …"], payload['warnings'])
        self.assertNotIn('inputs', payload['params'])
        self.assertNotIn('warnings', payload['params'])
        self.assertEqual(T0.isoformat(), payload['computed_at'])
        flux = payload['flux']
        self.assertEqual([1], flux['adiabatic'])
        self.assertEqual(3, len(flux['mesh']['triangles']))
        self.assertEqual(len(flux['mesh']['triangles']), len(flux['winter']['values']))
        self.assertEqual(2, flux['winter']['scale']['counted'])     # le mitoyen n'entre pas dans l'échelle
        self.assertEqual(30.0, flux['winter']['scale']['max'])
        self.assertEqual(2928, flux['summer']['hours'])
        self.assertNotIn('series', payload)

    def test_perime_avec_motif(self):
        before = calc.stamps(T0, T0, T0, None)
        now = calc.stamps(T0, T0, T0 + timedelta(seconds=3), None)
        payload = calc.result_payload({'inputs': before}, {}, {}, True, T0, now)
        self.assertTrue(payload['stale'])
        self.assertIn('bâtiment a changé', payload['stale_reasons'][0])

    def test_perime_sans_motif_retrouve(self):
        now = calc.stamps(T0, T0, T0, None)
        payload = calc.result_payload({'inputs': now}, {}, {}, True, T0, now)
        self.assertIn('motif non déterminé', payload['stale_reasons'][0])

    def test_params_d_origine_non_modifies(self):
        params = {'warnings': ['a'], 'inputs': {}}
        calc.result_payload(params, {}, {}, False, T0, calc.stamps(T0, T0, T0, None))
        self.assertEqual({'warnings': ['a'], 'inputs': {}}, params)


class ProgressTest(SimpleTestCase):
    def test_avancement_ecrit_seulement_quand_il_change(self):
        writes = []
        handle = SimpleNamespace(progress=lambda percent, message=None: writes.append((percent, message)))
        progress = calc._Progress(handle)
        progress('start')
        for hour in range(8760):
            progress('pass_a', (hour + 1) / 8760)
        progress('pass_b', 0.0)
        self.assertEqual((2, calc.STAGES['start']), writes[0])
        self.assertLessEqual(len(writes), 2 + 36 + 1)
        self.assertEqual((60, sim.STAGES['pass_a']), writes[-2])
        self.assertEqual((60, sim.STAGES['pass_b']), writes[-1])
        self.assertEqual(sorted(p for p, _m in writes), [p for p, _m in writes])

    def test_chaque_etape_a_son_libelle(self):
        for stage in ('start', 'inputs', 'shading', 'shading_reused', 'pass_a', 'pass_b', 'save'):
            self.assertIn(stage, calc.STAGES)
            self.assertIn(stage, calc._PROGRESS_START)


class ProjectionTest(SimpleTestCase):
    """Le crochet de la transversalité : le calcul projette son site, le parc
    projette une fois à la fin, et un échec ne fait jamais échouer le calcul."""

    PROJETER = 'pyabcd.api.v1.transversalite.projection.projeter_sans_echec'

    def test_le_calcul_projette_le_site_de_son_etude(self):
        from unittest import mock
        study = SimpleNamespace(pk=3, group_id=7, id_site='S1')
        result = SimpleNamespace(pk=11, params={'warnings': ['déjà là']})
        with mock.patch(self.PROJETER, return_value=({'lignes_ecrites': 2}, None)) as projeter, \
             mock.patch.object(calc, 'ThermalResult') as modele:
            calc.project_result(study, result)
        projeter.assert_called_once_with(7, sites=['S1'], contexte='étude 3')
        modele.objects.filter.assert_not_called()

    def test_une_projection_en_echec_devient_un_avertissement_du_resultat(self):
        from unittest import mock
        study = SimpleNamespace(pk=3, group_id=7, id_site='S1')
        result = SimpleNamespace(pk=11, params={'warnings': ['déjà là'], 'job_id': 5})
        with mock.patch(self.PROJETER, return_value=(None, 'Projection en échec.')), \
             mock.patch.object(calc, 'ThermalResult') as modele:
            calc.project_result(study, result)
        modele.objects.filter.assert_called_once_with(pk=11)
        modele.objects.filter.return_value.update.assert_called_once_with(
            params={'warnings': ['déjà là', 'Projection en échec.'], 'job_id': 5})

    def test_le_parc_projette_une_fois_et_rend_le_rapport(self):
        from unittest import mock
        from . import parc
        with mock.patch(self.PROJETER, return_value=(None, 'en échec')) as projeter:
            self.assertEqual(parc.project_group(7), {'rapport': None, 'avertissement': 'en échec'})
        projeter.assert_called_once_with(7, contexte='passage de parc')

    def test_le_parc_ne_projette_pas_batiment_par_batiment(self):
        """Chaque appel de `run_calculation` depuis le pipeline passe
        `projeter=False` : sinon quatre-vingts bâtiments, quatre-vingts
        projections et autant de recalculs (R7)."""
        import ast
        import inspect

        from . import parc
        appels = [
            noeud for noeud in ast.walk(ast.parse(inspect.getsource(parc)))
            if isinstance(noeud, ast.Call) and getattr(noeud.func, 'attr', None) == 'run_calculation'
        ]
        self.assertTrue(appels)
        for appel in appels:
            options = {mot.arg: mot.value for mot in appel.keywords}
            self.assertIn('projeter', options)
            self.assertIs(options['projeter'].value, False)
