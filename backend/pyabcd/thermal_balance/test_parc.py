"""Tests de l'orchestration du parc (lot 9, D14 étendue) — sans base ni
réseau, lancés par `manage.py test`.

Configuration (`validate_config`) : cibles, inputs discrets tels quels et
numériques par seuils, défauts d'input, défauts complets ; clef de
combinaison (`combo_key`) : identique à `JSON.stringify` côté page ;
classement (`bin_index`, `bin_label`) ; évaluation (`evaluate`) : constante,
mappage, seuils, défaut d'input sur valeur manquante, sections divergentes
(et NON divergentes quand elles tombent dans la même classe), combinaison
absente, défaut de règle absent. Le pipeline lui-même écrit en base : il est
testé dans `test_parc_integration.py`.
"""
from django.test import SimpleTestCase

from . import parc
from .services import ServiceError

CATALOGUE = {
    1: {'name': 'Fenêtre double vitrage', 'is_glazing': True},
    2: {'name': 'Mur', 'is_glazing': False},
    3: {'name': 'Toiture', 'is_glazing': False},
    4: {'name': 'Plancher', 'is_glazing': False},
    5: {'name': 'Mur béton', 'is_glazing': False},
}

# {col: description} — ce que `input_columns` rendrait pour un groupe de test.
AVAILABLE = {
    'usage': {'col': 'usage', 'discrete': True, 'numeric': False},
    'periode': {'col': 'periode', 'discrete': True, 'numeric': False},
    'surface': {'col': 'surface', 'discrete': False, 'numeric': True},
}


def _defaults(**over):
    defaults = {
        'glazing_pct': 20, 'glazing_model_id': 1, 'wall_model_id': 2, 'roof_model_id': 3,
        'floor_model_id': 4, 'heating_setpoint_c': 19, 'cooling_setpoint_c': 26, 'radius_m': 100,
    }
    defaults.update(over)
    return defaults


def _config(mapping=None, weather=None, defaults=None):
    return {
        'mapping': mapping or {},
        'weather': weather or {'source': 'pvgis-tmy'},
        'defaults': defaults or _defaults(),
    }


def _validated(mapping=None, **kwargs):
    return parc.validate_config(_config(mapping=mapping, **kwargs), AVAILABLE, CATALOGUE)


class DiscreteTest(SimpleTestCase):
    def test_types(self):
        cases = {
            'Oui/Non': (True, False), '1/2/3/4/5': (True, False), 'a\\b': (True, False),
            'str': (True, False), 'bool': (True, False),
            'int': (True, True),           # discret tel quel, ET découpable par seuils
            'float': (False, True),
            'photo': (False, False), '': (False, False), None: (False, False),
        }
        for type_text, (discrete, numeric) in cases.items():
            with self.subTest(type=type_text):
                self.assertEqual((parc.is_discrete(type_text), parc.is_numeric(type_text)),
                                 (discrete, numeric))


class BinTest(SimpleTestCase):
    def test_bin_index(self):
        thresholds = [500.0, 2000.0]
        cases = {'350': 0, '499.9': 0, '500': 1, '1200': 1, '1 999,5': 1, '2000': 2, '9999': 2}
        for raw, expected in cases.items():
            with self.subTest(value=raw):
                self.assertEqual(parc.bin_index(raw, thresholds), expected)
        for raw in ('grand', '', None, 'inf', 'nan'):
            with self.subTest(value=raw):
                self.assertIsNone(parc.bin_index(raw, thresholds))

    def test_bin_label(self):
        thresholds = [500.0, 2000.0]
        self.assertEqual(parc.bin_label(0, thresholds), '< 500')
        self.assertEqual(parc.bin_label(1, thresholds), '500 – 2000')
        self.assertEqual(parc.bin_label(2, thresholds), '≥ 2000')


class QuantileThresholdsTest(SimpleTestCase):
    """Les seuils d'un input numérique sont calculés par le serveur, jamais
    choisis par l'agent de mappage : c'est ce qui garde le premier interdit du
    socle (aucun nombre produit par le modèle)."""

    def test_trois_classes_par_quantiles(self):
        valeurs = [str(v) for v in range(0, 300, 10)]       # 0, 10, … 290
        seuils = parc.quantile_thresholds(valeurs)
        self.assertEqual(len(seuils), 2)
        self.assertLess(seuils[0], seuils[1])
        self.assertGreater(seuils[0], 0)
        self.assertLessEqual(seuils[1], 290)

    def test_saisies_a_la_francaise(self):
        seuils = parc.quantile_thresholds(['1 000', '2 000,5', '3 000', '4 000', None, 'grand'])
        self.assertTrue(seuils)
        self.assertTrue(all(isinstance(s, float) for s in seuils))

    def test_arrondi_lisible(self):
        # Un seuil se lit dans un libellé de classe : 1230 plutôt que 1234,567.
        seuils = parc.quantile_thresholds(['1234.567', '1234.567', '9876.54', '9876.54'],
                                          classes=2)
        self.assertEqual(seuils, [5560.0])

    def test_rien_a_decouper(self):
        for valeurs in ([], ['12'], ['7', '7', '7'], ['a', 'b'], None):
            with self.subTest(valeurs=valeurs):
                self.assertEqual(parc.quantile_thresholds(valeurs), [])

    def test_classes_bornees_par_max_thresholds(self):
        valeurs = [str(v) for v in range(1000)]
        seuils = parc.quantile_thresholds(valeurs, classes=99)
        self.assertLessEqual(len(seuils), parc.MAX_THRESHOLDS)
        self.assertEqual(seuils, sorted(set(seuils)))

    def test_seuils_utilisables_par_une_regle(self):
        """Le contrat qui compte : ce que rend `quantile_thresholds` doit
        passer `_validate_input_spec` — sinon l'agent proposerait des règles
        que le serveur refuse."""
        seuils = parc.quantile_thresholds([str(v) for v in range(0, 300, 10)])
        spec = parc._validate_input_spec(
            "test", {'col': 'surface', 'thresholds': seuils}, AVAILABLE)
        self.assertEqual(spec['thresholds'], seuils)


class ComboKeyTest(SimpleTestCase):
    def test_json_stringify(self):
        # La page construit ses clefs avec JSON.stringify : même forme exacte,
        # séparateurs sans espace, null pour une valeur absente.
        self.assertEqual(parc.combo_key(['a', None]), '["a",null]')
        self.assertEqual(parc.combo_key(['Oui']), '["Oui"]')
        self.assertEqual(parc.combo_key([1]), '["1"]')  # tout passe en texte
        self.assertEqual(parc.combo_key(['é']), '["é"]')  # pas d'échappement ASCII


class ValidateConfigTest(SimpleTestCase):
    def test_minimal(self):
        config = _validated()
        self.assertEqual(config['weather'], {'source': 'pvgis-tmy', 'start_date': None, 'end_date': None})
        self.assertEqual(config['defaults']['heating_setpoint_c'], 19.0)
        self.assertEqual(config['defaults']['wall_model_id'], 2)
        self.assertEqual(config['defaults']['radius_m'], 100.0)
        self.assertEqual(config['mapping'], {})

    def test_regles(self):
        config = _validated(mapping={
            'wall_model_id': {'inputs': ['periode'], 'table': {'["avant 1948"]': 5}, 'default': 2},
            'internal_gains_w_m2': {'value': 5},
            'c_vol_j_m3k': {'inputs': [{'col': 'surface', 'thresholds': [500, 2000], 'default': 800}],
                            'table': {'["1"]': 1500}, 'default': 1200},
        })
        # La forme historique (chaîne) est normalisée en objet.
        self.assertEqual(config['mapping']['wall_model_id']['inputs'],
                         [{'col': 'periode', 'thresholds': None, 'default': None}])
        self.assertEqual(config['mapping']['internal_gains_w_m2'], {'value': 5})
        spec = config['mapping']['c_vol_j_m3k']['inputs'][0]
        self.assertEqual((spec['col'], spec['thresholds'], spec['default']),
                         ('surface', [500.0, 2000.0], 800))

    def test_refus(self):
        cases = [
            {'mapping': {'inconnu': {'value': 1}}},                      # cible inconnue
            {'mapping': {'glazing_pct': {'inputs': ['surface'], 'table': {}, 'default': 20}}},  # numérique sans seuils
            {'mapping': {'glazing_pct': {'inputs': ['absent'], 'table': {}, 'default': 20}}},   # colonne inconnue
            {'mapping': {'glazing_pct': {'inputs': [], 'table': {}}}},   # aucun input
            {'mapping': {'glazing_pct': {'table': {}}}},                 # ni value ni inputs
            {'mapping': {'glazing_pct': {'value': {'objet': 1}}}},       # valeur non scalaire
            # Seuils : sur un discret, non croissants, trop nombreux, illisibles.
            {'mapping': {'glazing_pct': {'inputs': [{'col': 'usage', 'thresholds': [1]}], 'table': {}}}},
            {'mapping': {'glazing_pct': {'inputs': [{'col': 'surface', 'thresholds': [500, 500]}], 'table': {}}}},
            {'mapping': {'glazing_pct': {'inputs': [{'col': 'surface', 'thresholds': list(range(9))}], 'table': {}}}},
            {'mapping': {'glazing_pct': {'inputs': [{'col': 'surface', 'thresholds': ['grand']}], 'table': {}}}},
            {'weather': {'source': 'inconnue'}},
            {'weather': {'source': 'open-meteo-archive'}},               # archive sans dates
            {'defaults': _defaults(wall_model_id=None)},                 # modèle manquant
            {'defaults': _defaults(heating_setpoint_c=27, cooling_setpoint_c=26)},
            {'defaults': _defaults(radius_m=5)},
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ServiceError):
                parc.validate_config(_config(**case), AVAILABLE, CATALOGUE)

    def test_defaults_portent_le_lot_8(self):
        # Les défauts passent par validate_params : surcharges et maille y sont.
        config = _validated(defaults=_defaults(max_edge_m=3))
        self.assertEqual(config['defaults']['max_edge_m'], 3.0)
        self.assertEqual(config['defaults']['overrides'], {})


class EvaluateTest(SimpleTestCase):
    """`values_by_col` : {col: [valeurs distinctes des sections]}."""

    def _evaluate(self, mapping, values):
        config = _validated(mapping=mapping)
        return parc.evaluate(config['mapping'], config['defaults'], values)

    def test_constante_et_mappage(self):
        params, setpoints, notes = self._evaluate({
            'internal_gains_w_m2': {'value': 5},
            'wall_model_id': {'inputs': ['periode'], 'table': {'["avant 1948"]': 5}, 'default': 2},
            'heating_setpoint_c': {'inputs': ['usage'], 'table': {'["Bureau"]': 20}, 'default': 19},
        }, {'periode': ['avant 1948'], 'usage': ['Bureau']})
        self.assertEqual(params['internal_gains_w_m2'], 5)
        self.assertEqual(params['wall_model_id'], 5)
        self.assertEqual(setpoints['heating_setpoint_c'], 20)
        self.assertEqual({n['target']: n['source'] for n in notes},
                         {'internal_gains_w_m2': 'constante', 'wall_model_id': 'mappage',
                          'heating_setpoint_c': 'mappage'})

    def test_combinaison_absente(self):
        params, _setpoints, notes = self._evaluate({
            'wall_model_id': {'inputs': ['periode'], 'table': {'["avant 1948"]': 5}, 'default': 2},
        }, {'periode': ['après 2000']})
        self.assertEqual(params['wall_model_id'], 2)
        note = notes[0]
        self.assertEqual(note['source'], 'defaut')
        self.assertIn('combinaison absente', note['why'])

    def test_sections_divergentes(self):
        params, _setpoints, notes = self._evaluate({
            'wall_model_id': {'inputs': ['periode'], 'table': {'["avant 1948"]': 5}, 'default': 2},
        }, {'periode': ['avant 1948', 'après 2000']})
        self.assertEqual(params['wall_model_id'], 2)
        self.assertIn('sections divergentes', notes[0]['why'])

    def test_seuils(self):
        mapping = {
            'c_vol_j_m3k': {'inputs': [{'col': 'surface', 'thresholds': [500, 2000]}],
                            'table': {'["0"]': 1300, '["1"]': 1500, '["2"]': 1800}, 'default': 1200},
        }
        for raw, expected in (('350', 1300), ('1200', 1500), ('2500', 1800)):
            params, _s, notes = self._evaluate(mapping, {'surface': [raw]})
            self.assertEqual(params['c_vol_j_m3k'], expected, raw)
            self.assertEqual(notes[0]['source'], 'mappage')

    def test_seuils_meme_classe_pas_divergent(self):
        # 1 200 et 1 500 m² tombent entre les mêmes seuils : les sections sont
        # d'accord sur la classe, pas de divergence (D14 étendue).
        params, _s, notes = self._evaluate({
            'c_vol_j_m3k': {'inputs': [{'col': 'surface', 'thresholds': [500, 2000]}],
                            'table': {'["1"]': 1500}, 'default': 1200},
        }, {'surface': ['1200', '1500']})
        self.assertEqual(params['c_vol_j_m3k'], 1500)
        self.assertEqual(notes[0]['source'], 'mappage')

    def test_seuils_classes_differentes_divergent(self):
        params, _s, notes = self._evaluate({
            'c_vol_j_m3k': {'inputs': [{'col': 'surface', 'thresholds': [500, 2000]}],
                            'table': {'["1"]': 1500}, 'default': 1200},
        }, {'surface': ['350', '1200']})
        self.assertEqual(params['c_vol_j_m3k'], 1200)
        self.assertIn('classes de seuils différentes', notes[0]['why'])

    def test_valeur_non_numerique(self):
        params, _s, notes = self._evaluate({
            'c_vol_j_m3k': {'inputs': [{'col': 'surface', 'thresholds': [500, 2000]}],
                            'table': {'["1"]': 1500}, 'default': 1200},
        }, {'surface': ['grande']})
        self.assertEqual(params['c_vol_j_m3k'], 1200)
        self.assertIn('non numérique', notes[0]['why'])

    def test_defaut_d_input_sur_valeur_manquante(self):
        # Le bâtiment ne précise pas sa surface : le défaut de L'INPUT (800)
        # s'y substitue, est classé, et la combinaison se résout (D14 étendue).
        params, _s, notes = self._evaluate({
            'c_vol_j_m3k': {'inputs': [{'col': 'surface', 'thresholds': [500, 2000], 'default': 800}],
                            'table': {'["1"]': 1500}, 'default': 1200},
        }, {'surface': [None]})
        self.assertEqual(params['c_vol_j_m3k'], 1500)
        self.assertEqual(notes[0]['source'], 'mappage')

    def test_valeur_manquante_sans_defaut_d_input(self):
        params, _s, notes = self._evaluate({
            'wall_model_id': {'inputs': ['periode'], 'table': {'["avant 1948"]': 5}, 'default': 2},
        }, {})
        self.assertEqual(params['wall_model_id'], 2)
        self.assertIn('valeur manquante', notes[0]['why'])

    def test_defaut_d_input_sur_discret(self):
        params, _s, notes = self._evaluate({
            'wall_model_id': {'inputs': [{'col': 'periode', 'default': 'avant 1948'}],
                              'table': {'["avant 1948"]': 5}, 'default': 2},
        }, {'periode': [None]})
        self.assertEqual(params['wall_model_id'], 5)
        self.assertEqual(notes[0]['source'], 'mappage')

    def test_sans_defaut_la_valeur_globale_reste(self):
        # Règle sans défaut et combinaison absente : la valeur des défauts du
        # groupe reste en place, et la note le dit.
        params, _setpoints, notes = self._evaluate({
            'wall_model_id': {'inputs': ['periode'], 'table': {'["avant 1948"]': 5}},
        }, {'periode': ['après 2000']})
        self.assertEqual(params['wall_model_id'], 2)  # défaut du groupe
        self.assertEqual(notes[0]['source'], 'defaut_global')

    def test_ventilation_imbriquee(self):
        params, _setpoints, _notes = self._evaluate({
            'ventilation.rate_vol_h': {'inputs': ['usage'], 'table': {'["Bureau"]': 1.0}, 'default': 0.6},
        }, {'usage': ['Bureau']})
        self.assertEqual(params['ventilation']['rate_vol_h'], 1.0)

    def test_combinaison_multiple(self):
        params, _setpoints, _notes = self._evaluate({
            'glazing_pct': {'inputs': ['usage', {'col': 'surface', 'thresholds': [1000]}],
                            'table': {'["Bureau","0"]': 15, '["Bureau","1"]': 25}, 'default': 20},
        }, {'usage': ['Bureau'], 'surface': ['1400']})
        self.assertEqual(params['glazing_pct'], 25)

    def test_mappage_colonnes(self):
        config = _validated(mapping={
            'glazing_pct': {'inputs': ['usage', {'col': 'surface', 'thresholds': [1000]}],
                            'table': {}, 'default': 20},
            'wall_model_id': {'inputs': ['periode'], 'table': {}, 'default': 2},
        })
        self.assertEqual(parc.mapping_columns(config['mapping']), ['usage', 'surface', 'periode'])
