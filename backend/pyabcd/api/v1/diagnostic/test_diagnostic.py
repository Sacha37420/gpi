"""
Tests du diagnostic — sans base, sans réseau.

Lancés par `manage.py test pyabcd.api.v1.diagnostic` ou par
`backend/run_pure_tests.py`. `SimpleTestCase` : aucune base n'est créée, et
les deux modules exercés ici ne la touchent pas. Les endpoints qui les
alimentent, eux, la touchent — ils ne sont pas couverts, c'est dit en fin de
fichier.

Ce que ces tests protègent, par ordre d'importance :

1. **Qu'un fait reste un fait.** `bloque` est affiché d'après les formules du
   kind, pas d'après ce que le modèle en dit ; l'ordre des actions est contrôlé
   sur les décomptes réels et refait s'il est faux ; une erreur d'import est
   désignée par son indice, et un indice hors lot est refusé par le schéma.
2. **Qu'aucun nombre n'apparaisse de nulle part.** C'est la forme que prendrait
   la faute la plus grave ici — « mettez environ 1 500 m² » —, et le seul test
   qui l'attrape est `test_nombre_inedit...`.
3. **Qu'une absence ne se confonde pas avec une panne.** Aucun appel quand il
   n'y a rien à expliquer, et `appel_effectue` qui le dit.
4. **Que le `hint` humain ne se fonde pas dans la prose du modèle.**
"""

import json

from django.test import SimpleTestCase, override_settings

from ..albert import catalog
from ..albert.client import AlbertClient
from ..albert.errors import AlbertSchemaViolation
from ..Excel.excel_import_errors import ExcelImportError
from . import calcul, imports

ACTIVE = dict(ALBERT_ENABLED=True, ALBERT_API_KEY="cle-de-test", ALBERT_MAX_RETRIES=0,
              ALBERT_MODEL_TEXT="grand")


# ----------------------------------------------------------------------
# Doublures Albert (même esprit que celles des trois autres paquets)
# ----------------------------------------------------------------------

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


def _client(responses):
    session = FakeSession(responses)
    return AlbertClient(session=session), session


class BaseAlbert(SimpleTestCase):
    """Le catalogue est mémorisé par le cache de Django : sans cette remise à
    zéro, la réponse `CATALOGUE` d'un test servirait de complétion au suivant."""

    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    def _reponse(self, charge):
        return _completion(json.dumps(charge, ensure_ascii=False))


# ----------------------------------------------------------------------
# 1. Erreurs de calcul
# ----------------------------------------------------------------------

def _elements():
    return [
        {"nom": "Consommation totale", "cible": "indicator", "kind": "Canicule",
         "cause_racine": [], "champs": ["Surface", "Energie principale"]},
        {"nom": "Cotation canicule", "cible": "indicator", "kind": "Canicule",
         "cause_racine": [], "champs": ["Surface"]},
    ]


def _champs():
    return [
        {"nom": "Surface", "valeur": None, "type": "float",
         "aide": "Surface chauffée, en metres carres"},
        {"nom": "Energie principale", "valeur": "Gaz", "type": "Gaz\\Fioul",
         "aide": "Energie de chauffage principale"},
    ]


class MessageCalculTests(SimpleTestCase):
    def test_valeur_absente_est_nommee(self):
        """« absent » est dans le prompt : le modèle doit pouvoir distinguer un
        champ vide d'un champ à zéro."""
        message = calcul.construire_message(_elements(), _champs())
        self.assertIn("valeur actuelle : absent", message)
        self.assertIn("valeur actuelle : Gaz", message)

    def test_decomptes_sont_dans_la_source(self):
        """Les seuls chiffres que le modèle peut écrire sont ceux-là."""
        message = calcul.construire_message(_elements(), _champs())
        self.assertIn("Éléments en échec (2)", message)
        self.assertIn("Champs dont dépendent ces échecs (2)", message)

    def test_consequence_est_signalee_comme_telle(self):
        elements = [{"nom": "Cotation", "cible": "indicator", "kind": None,
                     "cause_racine": ["Consommation totale"], "champs": []}]
        message = calcul.construire_message(elements, _champs())
        self.assertIn("conséquence de l'échec de : « Consommation totale »", message)

    def test_messages_batiment_passent_a_part(self):
        """Il n'existe aucun message par indicateur : seul un échec de
        granularité « bâtiment » en porte un, et il n'est pas à interpréter."""
        message = calcul.construire_message(
            _elements(), _champs(), ["division par zéro dans le moteur Python"]
        )
        self.assertIn("sans nom de colonne (1)", message)
        self.assertIn("division par zéro", message)


class SchemaCalculTests(SimpleTestCase):
    def test_enumerations_fabriquees_a_lappel(self):
        schema = calcul.schema_explication(["Surface"], ["Cotation canicule"])
        action = schema["properties"]["actions"]["items"]["properties"]
        self.assertEqual(action["champ"]["enum"], ["Surface"])
        self.assertEqual(action["bloque"]["items"]["enum"], ["Cotation canicule"])


@override_settings(**ACTIVE)
class ExplicationTests(BaseAlbert):
    def test_sans_element_aucun_appel(self):
        """Rien à expliquer n'est pas une panne, et ne coûte rien."""
        client, session = _client([])
        rapport, usage = calcul.expliquer(client, [], _champs())
        self.assertFalse(rapport["appel_effectue"])
        self.assertIsNone(usage)
        self.assertEqual(session.calls, [])

    def test_sans_champ_aucun_appel(self):
        """Sans champ, l'énumération serait vide : l'appel ne pourrait produire
        aucune action vérifiable. On le dit plutôt que de le payer."""
        client, session = _client([])
        rapport, _ = calcul.expliquer(client, _elements(), [])
        self.assertFalse(rapport["appel_effectue"])
        self.assertIn("aucun champ", rapport["erreur"])
        self.assertEqual(session.calls, [])

    def test_actions_retenues_et_bloque_vrai(self):
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "Deux éléments en échec, un champ à renseigner.",
            "actions": [
                {"champ": "Surface", "pourquoi": "Le champ est absent.",
                 "bloque": ["Consommation totale", "Cotation canicule"]},
            ],
        })])
        rapport, _ = calcul.expliquer(client, _elements(), _champs())
        self.assertTrue(rapport["appel_effectue"])
        self.assertEqual(len(rapport["actions"]), 1)
        self.assertEqual(rapport["actions"][0]["bloque_total"], 2)
        self.assertEqual(rapport["decomptes"]["champs_sans_action"], ["Energie principale"])

    def test_bloque_affiche_est_celui_des_formules(self):
        """Nous connaissons la relation : il n'y a aucune raison de relayer la
        version du modèle. Un lien inventé est signalé, pas affiché."""
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "",
            "actions": [
                {"champ": "Energie principale", "pourquoi": "Valeur à confirmer.",
                 "bloque": ["Consommation totale", "Cotation canicule"]},
            ],
        })])
        rapport, _ = calcul.expliquer(client, _elements(), _champs())
        self.assertEqual(rapport["actions"][0]["bloque"], ["Consommation totale"])
        self.assertTrue(any("ne commande pas" in a for a in rapport["avertissements"]))

    def test_ordre_faux_est_refait(self):
        """La seule hiérarchie demandée est contrôlable : « Surface » débloque
        deux éléments, « Energie principale » un seul."""
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "",
            "actions": [
                {"champ": "Energie principale", "pourquoi": "A confirmer."},
                {"champ": "Surface", "pourquoi": "Absent."},
            ],
        })])
        rapport, _ = calcul.expliquer(client, _elements(), _champs())
        self.assertEqual([a["champ"] for a in rapport["actions"]],
                         ["Surface", "Energie principale"])
        self.assertTrue(any("ordre rendu" in a for a in rapport["avertissements"]))

    def test_nombre_inedit_ecarte_laction(self):
        """La faute la plus grave : suggérer une valeur. Elle se voit au nombre
        qui n'est nulle part dans la source."""
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "",
            "actions": [
                {"champ": "Surface", "pourquoi": "Indiquez environ 1500 m2."},
            ],
        })])
        rapport, _ = calcul.expliquer(client, _elements(), _champs())
        self.assertEqual(rapport["actions"], [])
        self.assertEqual(len(rapport["rejets"]), 1)
        self.assertIn("1500", rapport["rejets"][0]["motif"])

    def test_resume_avec_nombre_inedit_est_ecarte_seul(self):
        """Le résumé tombe, les actions restent : elles sont vérifiables."""
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "3 indicateurs sur 7 ont échoué.",
            "actions": [{"champ": "Surface", "pourquoi": "Le champ est absent."}],
        })])
        rapport, _ = calcul.expliquer(client, _elements(), _champs())
        self.assertIsNone(rapport["resume"])
        self.assertEqual(len(rapport["actions"]), 1)
        self.assertTrue(any(r["quoi"] == "resume" for r in rapport["rejets"]))

    def test_champ_cite_deux_fois_ne_donne_quune_action(self):
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "",
            "actions": [
                {"champ": "Surface", "pourquoi": "Le champ est absent."},
                {"champ": "Surface", "pourquoi": "Le champ est toujours absent."},
            ],
        })])
        rapport, _ = calcul.expliquer(client, _elements(), _champs())
        self.assertEqual(len(rapport["actions"]), 1)
        self.assertIn("déjà l'objet", rapport["rejets"][0]["motif"])

    def test_champ_hors_enumeration_fait_echouer_lappel(self):
        """L'espace fermé est le garde-fou principal : `json_guard` refuse, la
        reprise échoue aussi, et l'appel le dit plutôt que de livrer un champ
        qui n'existe pas."""
        hors_liste = self._reponse({
            "resume": "", "actions": [{"champ": "Surface utile", "pourquoi": "x"}],
        })
        client, _ = _client([CATALOGUE, hors_liste, hors_liste])
        with self.assertRaises(AlbertSchemaViolation):
            calcul.expliquer(client, _elements(), _champs())


# ----------------------------------------------------------------------
# 2. Erreurs d'import
# ----------------------------------------------------------------------

class NormalisationTests(SimpleTestCase):
    def test_excel_import_error(self):
        """La seule erreur d'import déjà structurée du dépôt."""
        erreur = ExcelImportError(
            "Formule illisible.", sheet="Calculs", cell="B12",
            formula="=SI(A1>0;A1;)", hint="Fermer la parenthèse de SI.",
        )
        normalise = imports.normaliser(erreur)
        self.assertEqual(normalise["message"], "Formule illisible.")
        self.assertEqual(normalise["feuille"], "Calculs")
        self.assertEqual(normalise["cellule"], "B12")
        self.assertEqual(normalise["formule"], "=SI(A1>0;A1;)")
        self.assertEqual(normalise["hint"], "Fermer la parenthèse de SI.")

    def test_prefixe_ligne_devient_une_localisation_sans_rien_perdre(self):
        """`bat_add_xlsx` et `bat_process_all` écrivent la localisation dans le
        texte. On la lit en plus ; on ne retire rien du message."""
        normalise = imports.normaliser("Ligne 12: Id Site absent")
        self.assertEqual(normalise["localisation"], "ligne 12 du fichier")
        self.assertEqual(normalise["message"], "Ligne 12: Id Site absent")

    def test_prefixe_compteur(self):
        normalise = imports.normaliser("Compteur 'ELEC' ref='A12' : type inconnu")
        self.assertEqual(normalise["localisation"], "Compteur 'ELEC' ref='A12'")

    def test_code_de_refus_geojson(self):
        normalise = imports.normaliser("INVALID_GEOJSON_STRUCTURE: features manquant")
        self.assertEqual(normalise["localisation"], "code INVALID_GEOJSON_STRUCTURE")

    def test_message_sans_prefixe_reste_entier(self):
        normalise = imports.normaliser("quelque chose a échoué")
        self.assertIsNone(normalise["localisation"])
        self.assertEqual(normalise["message"], "quelque chose a échoué")

    def test_dictionnaire_du_frontend(self):
        """La forme que renvoie `error_details` de /v1/calculationadd."""
        normalise = imports.normaliser({
            "message": "Cellule vide.", "sheet": "Ref", "cell": "C3",
            "hint": "Renseigner la cellule.", "inconnu": "à écarter",
        })
        self.assertEqual(normalise["feuille"], "Ref")
        self.assertEqual(normalise["cellule"], "C3")
        self.assertNotIn("inconnu", normalise)


class SchemaImportTests(SimpleTestCase):
    def test_indices_bornes_au_lot(self):
        """`maximum` fait le travail d'une énumération : un indice hors lot est
        refusé par le validateur, pas par une relecture facultative."""
        schema = imports.groupes_schema(3)
        items = schema["properties"]["groupes"]["items"]["properties"]["erreurs"]["items"]
        self.assertEqual(items["minimum"], 0)
        self.assertEqual(items["maximum"], 2)


def _lot():
    return [
        "Ligne 3: Id Site absent",
        "Ligne 7: Id Site absent",
        "Ligne 9: Surface illisible",
    ]


@override_settings(**ACTIVE)
class AnalyseImportTests(BaseAlbert):
    def test_aucune_erreur_aucun_appel(self):
        client, session = _client([])
        rapport, usage = imports.analyser(client, [], surface="BATIMENTS_XLSX")
        self.assertFalse(rapport["appel_effectue"])
        self.assertIsNone(usage)
        self.assertEqual(session.calls, [])

    def test_groupement_et_erreurs_non_couvertes(self):
        """Une erreur qu'aucun groupe ne couvre est un décompte, pas un échec."""
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "3 erreurs, 1 cause commune.",
            "groupes": [
                {"cause": "Id Site absent", "erreurs": [0, 1],
                 "geste": "Remplir la colonne Id Site.", "priorite": 1},
            ],
        })])
        rapport, _ = imports.analyser(client, _lot(), surface="BATIMENTS_XLSX")
        self.assertEqual(rapport["groupes"][0]["erreurs"], [0, 1])
        self.assertEqual(rapport["decomptes"]["erreurs_non_couvertes"], [2])

    def test_erreur_citee_deux_fois_nest_comptee_quune_fois(self):
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "",
            "groupes": [
                {"cause": "Id Site absent", "erreurs": [0, 1], "geste": "Remplir.",
                 "priorite": 1},
                {"cause": "Colonne absente", "erreurs": [1, 2], "geste": "Ajouter.",
                 "priorite": 2},
            ],
        })])
        rapport, _ = imports.analyser(client, _lot(), surface="BATIMENTS_XLSX")
        self.assertEqual(rapport["groupes"][0]["erreurs"], [0, 1])
        self.assertEqual(rapport["groupes"][1]["erreurs"], [2])
        self.assertTrue(any("déjà dans le groupe" in a for a in rapport["avertissements"]))

    def test_priorite_ordonne_les_groupes(self):
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "",
            "groupes": [
                {"cause": "Surface illisible", "erreurs": [2], "geste": "Corriger.",
                 "priorite": 2},
                {"cause": "Id Site absent", "erreurs": [0, 1], "geste": "Remplir.",
                 "priorite": 1},
            ],
        })])
        rapport, _ = imports.analyser(client, _lot(), surface="BATIMENTS_XLSX")
        self.assertEqual([g["cause"] for g in rapport["groupes"]],
                         ["Id Site absent", "Surface illisible"])

    def test_hint_humain_rendu_a_part_et_verbatim(self):
        erreur = ExcelImportError(
            "Formule illisible.", sheet="Calculs", cell="B12",
            hint="Fermer la parenthèse de la fonction SI.",
        )
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "",
            "groupes": [{"cause": "Formule mal fermée", "erreurs": [0],
                         "geste": "Ouvrir la feuille Calculs et corriger la cellule B12.",
                         "priorite": 1}],
        })])
        rapport, _ = imports.analyser(client, [erreur], surface="METHODE_CALCUL")
        self.assertEqual(rapport["groupes"][0]["hints_humains"],
                         ["Fermer la parenthèse de la fonction SI."])
        self.assertEqual(rapport["erreurs"][0]["hint"],
                         "Fermer la parenthèse de la fonction SI.")

    def test_geste_qui_recopie_le_hint_est_signale(self):
        """Affiché deux fois, le conseil perdrait sa provenance : c'est le seul
        texte dont la source est sûre."""
        erreur = ExcelImportError(
            "Formule illisible.", cell="B12",
            hint="Fermer la parenthèse de la fonction SI.",
        )
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "",
            "groupes": [{"cause": "Formule mal fermée", "erreurs": [0],
                         "geste": "Fermer la parenthèse de la fonction SI.",
                         "priorite": 1}],
        })])
        rapport, _ = imports.analyser(client, [erreur], surface="METHODE_CALCUL")
        self.assertTrue(any("recopie une suggestion" in a
                            for a in rapport["avertissements"]))

    def test_nombre_inedit_ecarte_le_groupe(self):
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "",
            "groupes": [{"cause": "Id Site absent", "erreurs": [0, 1],
                         "geste": "Les 42 premières lignes sont à reprendre.",
                         "priorite": 1}],
        })])
        rapport, _ = imports.analyser(client, _lot(), surface="BATIMENTS_XLSX")
        self.assertEqual(rapport["groupes"], [])
        self.assertIn("42", rapport["rejets"][0]["motif"])

    def test_indice_hors_lot_fait_echouer_lappel(self):
        hors_lot = self._reponse({
            "resume": "",
            "groupes": [{"cause": "x", "erreurs": [7], "geste": "y", "priorite": 1}],
        })
        client, _ = _client([CATALOGUE, hors_lot, hors_lot])
        with self.assertRaises(AlbertSchemaViolation):
            imports.analyser(client, _lot(), surface="BATIMENTS_XLSX")

    def test_surface_inconnue_est_dite(self):
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "", "groupes": [{"cause": "c", "erreurs": [0], "geste": "g"}],
        })])
        rapport, _ = imports.analyser(client, _lot()[:1], surface="AUTRE_CHOSE")
        self.assertTrue(any("inconnue" in a for a in rapport["avertissements"]))

    def test_lot_au_dela_du_plafond_est_compte_pas_tu(self):
        """Mille erreurs feraient tronquer la réponse, et une troncature est
        indiscernable d'un résultat vide."""
        lot = [f"Ligne {i}: Id Site absent" for i in range(imports.MAX_ERREURS + 5)]
        client, _ = _client([CATALOGUE, self._reponse({
            "resume": "",
            "groupes": [{"cause": "Id Site absent", "erreurs": [0], "geste": "Remplir.",
                         "priorite": 1}],
        })])
        rapport, _ = imports.analyser(client, lot, surface="BATIMENTS_XLSX")
        self.assertEqual(rapport["decomptes"]["erreurs_non_soumises"], 5)
        self.assertEqual(rapport["decomptes"]["erreurs_recues"], len(lot))
        self.assertTrue(any("comptées, pas analysées" in a
                            for a in rapport["avertissements"]))


# ----------------------------------------------------------------------
# Ce que ces tests ne couvrent pas
# ----------------------------------------------------------------------
#
# * `endpoints/albert/albert_calculation_errors_explain.py` et
#   `…_import_errors_explain.py` : ils lisent la base (rapport d'erreurs,
#   valeurs du bâtiment, aides des inputs) et vérifient des rôles. À exercer
#   par `manage.py test` dans un backend complet.
# * `calculation_errors_get.build_errors_report` : même raison. La refonte qui
#   l'a extrait de la vue n'a pas changé une ligne de sa logique, mais elle
#   n'est pas couverte par un test.
# * La qualité des explications elles-mêmes. Ces tests prouvent qu'une
#   explication fausse est refusée, pas qu'une explication juste est utile :
#   cela se juge à l'écran, sur de vraies erreurs.
