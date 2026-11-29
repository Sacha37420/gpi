"""
Tests de l'agent de mappage du parc — sans base, sans réseau, sans géométrie.

C'est précisément pour pouvoir écrire ces tests que `agent` et `targets` ne
connaissent ni Django, ni `thermal_balance` : les combinaisons du parc, les
seuils et la validation arrivent par paramètre, et sont ici des fonctions de
quelques lignes.

**Les tests qui comptent le plus** sont ceux de l'espace fermé
(`SchemasTest`) et celui du refus (`AgentTest.test_table_refusee_est_reprise_
puis_ecartee`) : le premier dit qu'une valeur inventée est impossible, le
second qu'une proposition que le serveur refuse n'arrive jamais dans
l'éditeur.
"""

import json

from django.test import SimpleTestCase, override_settings

from ..albert import catalog
from ..albert.client import AlbertClient
from . import agent, targets

ACTIVE = {'ALBERT_ENABLED': True, 'ALBERT_API_KEY': "cle-de-test", 'ALBERT_MAX_RETRIES': 0,
          'ALBERT_MODEL_TEXT': "grand"}

#: Bornes telles que les endpoints les servent (extrait utile).
BORNES = {
    'glazing_pct_max': 100.0,
    'vent_rate_max_vol_h': 10.0,
    'vent_flow_max_m3h': 1000000.0,
    'heat_recovery_max': 0.95,
    'c_vol_min': 1000.0,
    'c_vol_max': 100000.0,
    'gains_max_w_m2': 50.0,
    'reference_area_max_m2': 1000000.0,
    'max_edge_min_m': 0.5,
    'max_edge_max_m': 50.0,
    'heating_min_c': 5.0,
    'heating_max_c': 30.0,
    'cooling_min_c': 15.0,
    'cooling_max_c': 40.0,
    'soil_types': [{'id': 'argile', 'label': 'Argile', 'lam': 1.5},
                   {'id': 'sable', 'label': 'Sable', 'lam': 2.0}],
    'ground_couplings': ['terre_plein', 'vide_sanitaire'],
    'crawl_height_min_m': 0.2,
    'crawl_height_max_m': 2.0,
    'crawl_vent_max_vol_h': 20.0,
    'buried_max_m': 10.0,
}

PAROIS = {
    1: {'name': 'Double vitrage', 'is_glazing': True},
    2: {'name': 'Mur 1975', 'is_glazing': False},
    3: {'name': 'Mur isolé', 'is_glazing': False},
}

INPUTS = [
    {'col': 'anneeconstruction', 'name': 'Année de construction', 'type': 'int',
     'discrete': True, 'numeric': True, 'choices': None, 'help': "Année d'achèvement."},
    {'col': 'surface', 'name': 'Surface (SDP en m²)', 'type': 'float',
     'discrete': False, 'numeric': True, 'choices': None, 'help': "Surface de plancher."},
    {'col': 'faadesrideaux', 'name': 'Les façades sont des façades rideaux', 'type': 'Oui\\Non',
     'discrete': True, 'numeric': False, 'choices': ['Oui', 'Non'],
     'help': "Parois vitrées continues sans structure porteuse apparente."},
    {'col': 'photo', 'name': 'Photo', 'type': 'photo',
     'discrete': False, 'numeric': False, 'choices': None, 'help': ''},
]

MAPPABLE = ('glazing_pct', 'wall_model_id', 'ventilation.mode', 'soil_type',
            'reference_area_m2', 'heating_setpoint_c')


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload or {})
        self.headers = {}
        self.content = self.text.encode("utf-8")

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        if not self.responses:
            raise AssertionError(f"appel inattendu : {method} {url}")
        return self.responses.pop(0)

    def close(self):
        pass


CATALOGUE = FakeResponse(200, {"object": "list", "data": [
    {"id": "grand", "type": "text-generation", "aliases": [], "max_context_length": 128000},
]})


def _completion(contenu):
    return FakeResponse(200, {
        "id": "c1", "model": "grand",
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": contenu}}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7, "cost": 0.0},
    })


def _json(payload):
    return _completion(json.dumps(payload, ensure_ascii=False))


def _client(responses):
    session = FakeSession(responses)
    return AlbertClient(session=session), session


def _cibles(only=MAPPABLE):
    return targets.resolve(bounds=BORNES, walls=PAROIS, only=only)


class TargetsTest(SimpleTestCase):
    def test_bornes_viennent_du_serveur_jamais_du_catalogue(self):
        # La borne du vitrage a changé (60 → 100) : c'est `bounds` qui fait
        # foi, et c'est tout l'intérêt de la passer en paramètre.
        resolu = targets.resolve(bounds={**BORNES, 'glazing_pct_max': 60.0},
                                 walls=PAROIS, only=('glazing_pct',))
        self.assertEqual(resolu['glazing_pct']['max'], 60.0)
        self.assertEqual(_cibles(('glazing_pct',))['glazing_pct']['max'], 100.0)

    def test_borne_absente_retombe_sur_le_repli(self):
        resolu = targets.resolve(bounds={}, walls=PAROIS, only=('glazing_pct',))
        self.assertEqual(resolu['glazing_pct']['max'], 100.0)

    def test_modeles_separes_vitres_et_opaques(self):
        resolu = _cibles(('glazing_model_id', 'wall_model_id'))
        self.assertEqual(resolu['glazing_model_id']['ids'], [1])
        self.assertEqual(resolu['wall_model_id']['ids'], [2, 3])

    def test_cible_sans_espace_ferme_est_retiree(self):
        """Le garde-fou central : sans catalogue, pas de proposition de modèle
        — plutôt que la proposition d'un identifiant inventé."""
        self.assertNotIn('wall_model_id', targets.resolve(bounds=BORNES, walls=None))
        self.assertNotIn('soil_type', targets.resolve(bounds={}, walls=PAROIS))

    def test_enum_du_catalogue_de_sols(self):
        resolu = _cibles(('soil_type',))['soil_type']
        self.assertEqual(resolu['values'], ['argile', 'sable'])
        self.assertEqual(resolu['labels']['argile'], 'Argile')

    def test_only_restreint_aux_cibles_du_serveur(self):
        self.assertEqual(sorted(_cibles()), sorted(MAPPABLE))

    def test_cibles_sans_sens_sont_nommees(self):
        self.assertEqual(targets.missing_senses(('glazing_pct', 'nouvelle_cible')),
                         ['nouvelle_cible'])
        self.assertEqual(targets.missing_senses(MAPPABLE), [])

    def test_chaque_cible_a_un_sens_non_vide(self):
        for name, spec in targets.TARGETS.items():
            with self.subTest(cible=name):
                self.assertGreater(len(spec['sense']), 40,
                                   "un sens trop court ne départage rien")
                self.assertIn(spec['kind'], ('number', 'enum', 'model'))


class SchemasTest(SimpleTestCase):
    def test_selection_ferme_cibles_et_colonnes(self):
        schema = agent.selection_schema(['glazing_pct'], ['surface'])
        regle = schema['properties']['regles']['items']
        self.assertEqual(regle['properties']['cible']['enum'], ['glazing_pct'])
        self.assertEqual(regle['properties']['inputs']['items']['enum'], ['surface'])
        self.assertEqual(regle['properties']['inputs']['maxItems'], agent.MAX_RULE_INPUTS)
        self.assertFalse(regle['additionalProperties'])

    def test_valeur_numerique_bornee(self):
        schema = agent.value_schema(_cibles(('glazing_pct',))['glazing_pct'])
        self.assertEqual((schema['minimum'], schema['maximum']), (0.0, 100.0))

    def test_valeur_de_modele_est_un_identifiant_du_catalogue(self):
        schema = agent.value_schema(_cibles(('wall_model_id',))['wall_model_id'])
        self.assertEqual(schema, {'type': 'integer', 'enum': [2, 3]})

    def test_clef_fermee_sur_les_combinaisons_reelles(self):
        schema = agent.fill_schema(_cibles(('glazing_pct',))['glazing_pct'], ['["Oui"]'])
        items = schema['properties']['valeurs']['items']
        self.assertEqual(items['properties']['clef']['enum'], ['["Oui"]'])
        self.assertEqual(schema['required'], ['valeurs'])


@override_settings(**ACTIVE)
class AgentTest(SimpleTestCase):
    """Le déroulé complet, transport doublé : un appel de sélection, puis un
    appel par cible retenue."""

    def setUp(self):
        catalog.invalidate()
        self.combos_demandes = []

    def tearDown(self):
        catalog.invalidate()

    # — doublures injectées —

    def _combos_for(self, specs):
        self.combos_demandes.append([dict(s) for s in specs])
        return ([
            {'key': '["Oui"]', 'values': ['Oui'], 'count': 4},
            {'key': '["Non"]', 'values': ['Non'], 'count': 11},
            {'key': None, 'values': ['∅'], 'count': 2},
        ], False)

    def _thresholds_for(self, col):
        return [1975.0, 2000.0]

    def _verify_ok(self, mapping):
        return [], []

    def _verify_refuse(self, mapping):
        return ["« glazing_pct » : Pourcentage de vitrage : doit être compris entre 0 et 100."], []

    def _selection(self, regles, commentaire="vu"):
        return _json({'regles': regles, 'commentaire': commentaire})

    def _remplissage(self, valeurs, defaut=None, commentaire="ok"):
        payload = {'valeurs': valeurs, 'commentaire': commentaire}
        if defaut is not None:
            payload['defaut'] = defaut
        return _json(payload)

    # — tests —

    def test_mappage_propose_et_couverture(self):
        client, _session = _client([
            CATALOGUE,
            self._selection([{'cible': 'glazing_pct', 'inputs': ['faadesrideaux'],
                             'pourquoi': "une façade rideau est presque entièrement vitrée"}]),
            self._remplissage([{'clef': '["Oui"]', 'valeur': 85},
                               {'clef': '["Non"]', 'valeur': 20}], defaut=20),
        ])
        rapport, usage = agent.propose(
            client, targets=_cibles(), inputs=INPUTS, combos_for=self._combos_for,
            thresholds_for=self._thresholds_for, verify=self._verify_ok)

        self.assertTrue(rapport['appel_effectue'])
        self.assertEqual(rapport['propose'], {'glazing_pct': {
            'inputs': [{'col': 'faadesrideaux', 'thresholds': None, 'default': None}],
            'table': {'["Oui"]': 85, '["Non"]': 20},
            'default': 20,
        }})
        self.assertEqual(rapport['erreurs'], [])
        self.assertEqual(rapport['appels'], 2)
        couverture = rapport['couverture']['glazing_pct']
        self.assertEqual(couverture['mappees'], 2)
        self.assertEqual(couverture['batiments_mappes'], 15)
        # La combinaison irrésoluble n'est pas soumise, et n'est pas comptée
        # comme mappable : elle retombera sur le défaut.
        self.assertEqual(couverture['combinaisons'], 2)
        self.assertEqual(rapport['retenues'][0]['pourquoi'][:4], 'une ')
        self.assertIsNotNone(usage)

    def test_seuils_viennent_du_serveur_jamais_du_modele(self):
        client, _session = _client([
            CATALOGUE,
            self._selection([{'cible': 'reference_area_m2', 'inputs': ['surface'],
                             'pourquoi': "la surface de plancher est la surface de référence"}]),
            self._remplissage([{'clef': '["Oui"]', 'valeur': 1200.0}]),
        ])
        rapport, _usage = agent.propose(
            client, targets=_cibles(), inputs=INPUTS, combos_for=self._combos_for,
            thresholds_for=self._thresholds_for, verify=self._verify_ok)
        specs = rapport['propose']['reference_area_m2']['inputs']
        self.assertEqual(specs, [{'col': 'surface', 'thresholds': [1975.0, 2000.0],
                                  'default': None}])
        # Et ce sont bien ces seuils qui ont servi à demander les combinaisons.
        self.assertEqual(self.combos_demandes[0][0]['thresholds'], [1975.0, 2000.0])

    def test_numerique_sans_seuils_calculables_est_ecarte(self):
        client, _session = _client([
            CATALOGUE,
            self._selection([{'cible': 'reference_area_m2', 'inputs': ['surface'],
                             'pourquoi': "la surface de plancher est la surface de référence"}]),
        ])
        rapport, _usage = agent.propose(
            client, targets=_cibles(), inputs=INPUTS, combos_for=self._combos_for,
            thresholds_for=lambda col: [], verify=self._verify_ok)
        self.assertEqual(rapport['propose'], {})
        self.assertEqual(len(rapport['ecartees']), 1)
        self.assertIn('classes de valeurs', rapport['ecartees'][0]['motif'])
        self.assertEqual(rapport['appels'], 1)

    def test_table_refusee_est_reprise_puis_ecartee(self):
        """Une table que le serveur refuse ne doit jamais atteindre l'éditeur :
        une reprise, puis l'écart avec son motif."""
        client, _session = _client([
            CATALOGUE,
            self._selection([{'cible': 'glazing_pct', 'inputs': ['faadesrideaux'],
                             'pourquoi': "une façade rideau est presque entièrement vitrée"}]),
            self._remplissage([{'clef': '["Oui"]', 'valeur': 85}]),
            self._remplissage([{'clef': '["Oui"]', 'valeur': 85}]),
        ])
        rapport, _usage = agent.propose(
            client, targets=_cibles(), inputs=INPUTS, combos_for=self._combos_for,
            thresholds_for=self._thresholds_for, verify=self._verify_refuse)
        self.assertFalse(rapport['propose'])
        self.assertEqual(len(rapport['ecartees']), 1)
        self.assertIn('refusée par la validation', rapport['ecartees'][0]['motif'])
        self.assertEqual(rapport['appels'], 3)

    def test_plafond_de_cibles(self):
        client, _session = _client([
            CATALOGUE,
            self._selection([
                {'cible': 'glazing_pct', 'inputs': ['faadesrideaux'], 'pourquoi': "x" * 12},
                {'cible': 'wall_model_id', 'inputs': ['faadesrideaux'], 'pourquoi': "y" * 12},
            ]),
            self._remplissage([{'clef': '["Oui"]', 'valeur': 85}]),
        ])
        rapport, _usage = agent.propose(
            client, targets=_cibles(), inputs=INPUTS, combos_for=self._combos_for,
            thresholds_for=self._thresholds_for, verify=self._verify_ok,
            max_targets=1)
        self.assertEqual(list(rapport['propose']), ['glazing_pct'])
        self.assertIn('au-delà des 1 cibles', rapport['ecartees'][0]['motif'])

    def test_cible_proposee_deux_fois(self):
        client, _session = _client([
            CATALOGUE,
            self._selection([
                {'cible': 'glazing_pct', 'inputs': ['faadesrideaux'], 'pourquoi': "x" * 12},
                {'cible': 'glazing_pct', 'inputs': ['anneeconstruction'], 'pourquoi': "y" * 12},
            ]),
            self._remplissage([{'clef': '["Oui"]', 'valeur': 85}]),
        ])
        rapport, _usage = agent.propose(
            client, targets=_cibles(), inputs=INPUTS, combos_for=self._combos_for,
            thresholds_for=self._thresholds_for, verify=self._verify_ok)
        self.assertEqual(list(rapport['propose']), ['glazing_pct'])
        self.assertIn('plusieurs fois', rapport['ecartees'][0]['motif'])

    def test_selection_vide_aucun_remplissage(self):
        """Une liste vide est une réponse normale : beaucoup de parcs n'ont
        aucun input qui renseigne la physique."""
        client, session = _client([CATALOGUE, self._selection([], commentaire="rien de sûr")])
        rapport, _usage = agent.propose(
            client, targets=_cibles(), inputs=INPUTS, combos_for=self._combos_for,
            thresholds_for=self._thresholds_for, verify=self._verify_ok)
        self.assertEqual(rapport['propose'], {})
        self.assertEqual(rapport['commentaire'], "rien de sûr")
        self.assertEqual(rapport['appels'], 1)
        self.assertEqual(session.responses, [])

    def test_sans_cible_ni_input_aucun_appel(self):
        client, session = _client([])
        rapport, usage = agent.propose(
            client, targets={}, inputs=INPUTS, combos_for=self._combos_for,
            thresholds_for=self._thresholds_for, verify=self._verify_ok)
        self.assertFalse(rapport['appel_effectue'])
        self.assertIsNone(usage)
        self.assertEqual(session.calls, [])

        client, session = _client([])
        rapport, usage = agent.propose(
            client, targets=_cibles(), inputs=[INPUTS[3]], combos_for=self._combos_for,
            thresholds_for=self._thresholds_for, verify=self._verify_ok)
        self.assertFalse(rapport['appel_effectue'])
        self.assertIn('exploitable', rapport['erreur'])
        self.assertEqual(session.calls, [])

    def test_clef_repetee_garde_la_premiere(self):
        client, _session = _client([
            CATALOGUE,
            self._selection([{'cible': 'glazing_pct', 'inputs': ['faadesrideaux'],
                             'pourquoi': "x" * 12}]),
            self._remplissage([{'clef': '["Oui"]', 'valeur': 85},
                               {'clef': '["Oui"]', 'valeur': 30}]),
        ])
        rapport, _usage = agent.propose(
            client, targets=_cibles(), inputs=INPUTS, combos_for=self._combos_for,
            thresholds_for=self._thresholds_for, verify=self._verify_ok)
        self.assertEqual(rapport['propose']['glazing_pct']['table'], {'["Oui"]': 85})

    def test_aucune_combinaison_lisible(self):
        client, _session = _client([
            CATALOGUE,
            self._selection([{'cible': 'glazing_pct', 'inputs': ['faadesrideaux'],
                             'pourquoi': "x" * 12}]),
        ])
        rapport, _usage = agent.propose(
            client, targets=_cibles(), inputs=INPUTS,
            combos_for=lambda specs: ([{'key': None, 'values': ['∅'], 'count': 3}], False),
            thresholds_for=self._thresholds_for, verify=self._verify_ok)
        self.assertEqual(rapport['propose'], {})
        self.assertIn('aucune combinaison lisible', rapport['ecartees'][0]['motif'])

    def test_mappage_assemble_refuse_est_rendu_sous_refuse(self):
        """Un refus qui n'apparaît qu'à l'assemblage est un désaccord ENTRE
        règles : le mappage est montré, pas appliqué."""
        appels = {'n': 0}

        def verify(mapping):
            appels['n'] += 1
            if len(mapping) > 1:
                return ["La consigne de chaud doit être inférieure à la consigne de froid."], []
            return [], []

        client, _session = _client([
            CATALOGUE,
            self._selection([
                {'cible': 'glazing_pct', 'inputs': ['faadesrideaux'], 'pourquoi': "x" * 12},
                {'cible': 'heating_setpoint_c', 'inputs': ['faadesrideaux'],
                 'pourquoi': "y" * 12},
            ]),
            self._remplissage([{'clef': '["Oui"]', 'valeur': 85}]),
            self._remplissage([{'clef': '["Oui"]', 'valeur': 28}]),
        ])
        rapport, _usage = agent.propose(
            client, targets=_cibles(), inputs=INPUTS, combos_for=self._combos_for,
            thresholds_for=self._thresholds_for, verify=verify)
        self.assertIsNone(rapport['propose'])
        self.assertEqual(sorted(rapport['refuse']), ['glazing_pct', 'heating_setpoint_c'])
        self.assertTrue(rapport['erreurs'])

    def test_prompt_porte_le_sens_des_champs_et_les_combinaisons(self):
        """Sans le sens du champ, un agent range une valeur juste dans la
        mauvaise cible : c'est la pièce à ne jamais perdre du prompt."""
        client, session = _client([
            CATALOGUE,
            self._selection([{'cible': 'glazing_pct', 'inputs': ['faadesrideaux'],
                             'pourquoi': "x" * 12}]),
            self._remplissage([{'clef': '["Oui"]', 'valeur': 85}]),
        ])
        agent.propose(client, targets=_cibles(), inputs=INPUTS,
                      combos_for=self._combos_for, thresholds_for=self._thresholds_for,
                      verify=self._verify_ok)
        remplissage = json.dumps(session.calls[-1]['json'], ensure_ascii=False)
        self.assertIn('Sens du champ', remplissage)
        self.assertIn('structure porteuse apparente', remplissage)
        self.assertIn('bâtiment(s)', remplissage)
        # Les clefs de combinaison sont écrites telles que le serveur les
        # fabrique : c'est ce que le modèle doit recopier.
        self.assertIn('Oui', remplissage)
        # Le socle et la dérogation explicite sont dans le message système.
        systeme = session.calls[-1]['json']['messages'][0]['content']
        self.assertIn('pyabcd', systeme)
        self.assertIn('CE QUE CETTE TÂCHE CHANGE AU SOCLE', systeme)
