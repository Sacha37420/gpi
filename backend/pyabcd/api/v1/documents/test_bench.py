"""
Tests du banc d'essai des modèles — sans base, sans réseau.

Ce que ces tests fixent, et qu'il ne faut pas laisser glisser :

1. **Une seule lecture, un seul découpage.** Le texte et les parts sont donnés
   au banc ; il ne refait ni l'un ni l'autre. Un test compte les appels pour
   le prouver : si le banc OCRisait trois fois, la facture à la page
   triplerait et les modèles ne liraient plus le même texte.
2. **Le silence n'est pas un désaccord.** Un modèle qui s'abstient n'a pas
   tort, d'où `concordant` à côté d'`unanime`.
3. **L'intersection exige l'accord**, pas seulement trois réponses : c'est le
   seul taux qui dise ce qu'on pourrait écrire sans relecture humaine.
4. **Un modèle muet est retiré des dénominateurs.** L'y laisser le ferait
   passer pour un modèle qui ne trouve rien, ce qui est faux et accusatoire.
"""

import json

from django.test import SimpleTestCase, override_settings

from ..albert import catalog
from ..albert.client import AlbertClient
from . import bench

ACTIVE = dict(ALBERT_ENABLED=True, ALBERT_API_KEY="cle-de-test", ALBERT_MAX_RETRIES=0)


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
    """Session qui répond **selon le modèle demandé**, pas dans l'ordre.

    Le banc appelle les modèles en boucle ; une file d'attente positionnelle
    rendrait les tests illisibles dès qu'on change l'ordre des parts.
    """

    def __init__(self, catalogue, par_modele, erreurs=None):
        self.catalogue = catalogue
        self.par_modele = par_modele
        self.erreurs = erreurs or {}
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        if url.endswith("/v1/models"):
            return self.catalogue
        if url.endswith("/v1/ocr"):
            raise AssertionError("le banc ne doit jamais OCRiser : la lecture est unique")
        corps = kwargs.get("json") or {}
        modele = corps.get("model")
        if modele in self.erreurs:
            return FakeResponse(self.erreurs[modele], {"detail": "refus simulé"})
        return self.par_modele[modele]

    def close(self):
        pass


CATALOGUE = FakeResponse(200, {"object": "list", "data": [
    {"id": "grand", "type": "text-generation", "max_context_length": 128000,
     "costs": {"prompt_tokens": 1.0, "completion_tokens": 1.0}},
    {"id": "moyen", "type": "text-generation", "max_context_length": 64000,
     "costs": {"prompt_tokens": 0.5, "completion_tokens": 0.5}},
    {"id": "petit", "type": "text-generation", "max_context_length": 32000,
     "costs": {"prompt_tokens": 0.1, "completion_tokens": 0.1}},
    {"id": "quatrieme", "type": "text-generation", "max_context_length": 8000},
    {"id": "ocr", "type": "image-to-text"},
]})


CHAMPS = [
    {"name": "Année de construction", "type": "float", "help": "Année d'achèvement."},
    {"name": "Commune", "type": "str", "help": "Commune du bâtiment."},
    {"name": "Surface utile", "type": "float", "help": "Surface utile en m²."},
]

#: Une part unique, dont le texte porte toutes les valeurs citées ci-dessous :
#: la chaîne de vérification exige que chaque citation s'y lise.
SOURCE = (
    "--- page 1 ---\n"
    "annee de construction : 1945\n"
    "annee de reconstruction : 1974\n"
    "commune : Paris\n"
)

PARTS = [{"index": 0, "text": SOURCE, "pages": [1], "intitule": "", "identifiants": {}}]


def _valeur(champ, valeur, libelle, citation=None):
    return {
        "champ": champ,
        "valeur": valeur,
        "libelle_source": libelle,
        "citation": citation if citation is not None else f"{libelle} : {valeur}",
        "page": 1,
        "certitude": "explicite",
    }


def _reponse(valeurs):
    return FakeResponse(200, {
        "id": "c1", "model": "grand",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {
            "role": "assistant",
            "content": json.dumps({"triplets": [], "valeurs": valeurs}),
        }}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12, "cost": 0.001},
    })


def _client(session):
    return AlbertClient(session=session)


@override_settings(**ACTIVE)
class ModelesAComparerTests(SimpleTestCase):
    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    def _session(self):
        return FakeSession(CATALOGUE, {})

    def test_defaut_trois_premiers_dans_lordre_deterministe(self):
        """Le même ordre que le choix automatique : le banc compare donc le
        modèle qui sert en production et ses deux suivants, et le rapport est
        reproductible d'un déploiement à l'autre."""
        client = _client(self._session())
        self.assertEqual(bench.modeles_a_comparer(client), ["grand", "moyen", "petit"])

    def test_les_modeles_dun_autre_role_sont_exclus(self):
        client = _client(self._session())
        self.assertNotIn("ocr", bench.modeles_a_comparer(client, nombre=5))

    def test_noms_explicites_respectes(self):
        client = _client(self._session())
        self.assertEqual(bench.modeles_a_comparer(client, ["petit", "grand"]),
                         ["petit", "grand"])

    @override_settings(ALBERT_MODELS_BENCH="moyen, petit")
    def test_reglage_ALBERT_MODELS_BENCH(self):
        client = _client(self._session())
        self.assertEqual(bench.modeles_a_comparer(client), ["moyen", "petit"])

    def test_modele_demande_absent_leve(self):
        """Remplacer en silence un modèle demandé par un autre fausserait
        toute la comparaison."""
        from ..albert.errors import AlbertModelNotFound

        client = _client(self._session())
        with self.assertRaises(AlbertModelNotFound):
            bench.modeles_a_comparer(client, ["inexistant"])


@override_settings(**ACTIVE)
class ComparaisonTests(SimpleTestCase):
    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    def _comparer(self, par_modele, *, erreurs=None, modeles=("grand", "moyen", "petit"),
                  applicables=None):
        session = FakeSession(CATALOGUE, par_modele, erreurs)
        client = _client(session)
        rapport = bench.comparer(
            client, PARTS, CHAMPS, list(modeles),
            noms_applicables=applicables if applicables is not None
            else [c["name"] for c in CHAMPS],
        )
        return rapport, session

    # ---- incohérences ------------------------------------------------

    def test_accord_unanime(self):
        valeurs = [_valeur("Année de construction", "1945", "annee de construction")]
        rapport, _ = self._comparer({m: _reponse(valeurs) for m in ("grand", "moyen", "petit")})
        champ = rapport["incoherences"]["par_enregistrement"][0]["champs"][0]
        self.assertEqual(champ["accord"], bench.ACCORD_UNANIME)
        self.assertEqual(champ["repondants"], 3)
        self.assertEqual(len(champ["classes"]), 1)

    def test_valeurs_equivalentes_ne_font_pas_un_desaccord(self):
        """« 1234,50 » et « 1234.5 » sont le même nombre : les compter comme un
        désaccord ferait payer un examen humain pour une virgule."""
        rapport, _ = self._comparer({
            "grand": _reponse([_valeur("Année de construction", "1945", "annee de construction")]),
            "moyen": _reponse([_valeur("Année de construction", "1945.0", "annee de construction",
                                       citation="annee de construction : 1945")]),
            "petit": _reponse([_valeur("Année de construction", "1945", "annee de construction")]),
        })
        champ = rapport["incoherences"]["par_enregistrement"][0]["champs"][0]
        self.assertEqual(champ["accord"], bench.ACCORD_UNANIME)

    def test_desaccord_majoritaire_porte_les_citations_et_les_libelles(self):
        """Deux modèles qui rendent la même valeur sous deux libellés source
        différents ne sont pas d'accord : ils ont eu de la chance. C'est la
        colonne la plus instructive du rapport."""
        rapport, _ = self._comparer({
            "grand": _reponse([_valeur("Année de construction", "1945", "annee de construction")]),
            "moyen": _reponse([_valeur("Année de construction", "1945", "annee de construction")]),
            "petit": _reponse([_valeur("Année de construction", "1974", "annee de reconstruction")]),
        })
        champ = rapport["incoherences"]["par_enregistrement"][0]["champs"][0]
        self.assertEqual(champ["accord"], bench.ACCORD_MAJORITAIRE)
        self.assertEqual(len(champ["classes"]), 2)
        minoritaire = [c for c in champ["classes"] if c["valeur"] == "1974"][0]
        self.assertEqual(minoritaire["modeles"], ["petit"])
        self.assertEqual(minoritaire["libelles_source"]["petit"], "annee de reconstruction")
        self.assertIn("1974", minoritaire["citations"]["petit"])
        # 1945 contre 1974 : 1,5 %. Le chiffre ne tranche rien, il dit si le
        # désaccord porte sur un ordre de grandeur ou sur une décimale.
        self.assertLess(champ["ecart_relatif"], 0.02)

    def test_desaccord_partage(self):
        rapport, _ = self._comparer(
            {
                "grand": _reponse([_valeur("Année de construction", "1945", "annee de construction")]),
                "moyen": _reponse([_valeur("Année de construction", "1974", "annee de reconstruction")]),
            },
            modeles=("grand", "moyen"),
        )
        champ = rapport["incoherences"]["par_enregistrement"][0]["champs"][0]
        self.assertEqual(champ["accord"], bench.ACCORD_PARTAGE)

    def test_une_abstention_nest_pas_un_desaccord(self):
        """Un modèle qui ne rend rien n'a pas tort : l'accord est
        « concordant », pas « majoritaire »."""
        rapport, _ = self._comparer({
            "grand": _reponse([_valeur("Année de construction", "1945", "annee de construction")]),
            "moyen": _reponse([_valeur("Année de construction", "1945", "annee de construction")]),
            "petit": _reponse([]),
        })
        champ = rapport["incoherences"]["par_enregistrement"][0]["champs"][0]
        self.assertEqual(champ["accord"], bench.ACCORD_CONCORDANT)
        self.assertEqual(champ["repondants"], 2)
        self.assertEqual(champ["interroges"], 3)

    def test_un_seul_repondant(self):
        rapport, _ = self._comparer({
            "grand": _reponse([_valeur("Commune", "Paris", "commune")]),
            "moyen": _reponse([]),
            "petit": _reponse([]),
        })
        champ = rapport["incoherences"]["par_enregistrement"][0]["champs"][0]
        self.assertEqual(champ["accord"], bench.ACCORD_UNIQUE)

    def test_classement_par_dispersion(self):
        """La sortie la plus actionnable : un champ en tête signale presque
        toujours une aide de champ insuffisante, donc une correction dans
        `inputs.help` et non dans le code."""
        rapport, _ = self._comparer({
            "grand": _reponse([
                _valeur("Année de construction", "1945", "annee de construction"),
                _valeur("Commune", "Paris", "commune"),
            ]),
            "moyen": _reponse([
                _valeur("Année de construction", "1974", "annee de reconstruction"),
                _valeur("Commune", "Paris", "commune"),
            ]),
            "petit": _reponse([
                _valeur("Année de construction", "1945", "annee de construction"),
                _valeur("Commune", "Paris", "commune"),
            ]),
        })
        par_champ = rapport["incoherences"]["par_champ"]
        self.assertEqual(par_champ[0]["champ"], "Année de construction")
        self.assertEqual(par_champ[0]["dispersion"], 1.0)
        self.assertEqual(par_champ[1]["champ"], "Commune")
        self.assertEqual(par_champ[1]["dispersion"], 0.0)
        self.assertEqual(len(par_champ[0]["exemples"]), 1)

    # ---- remplissage -------------------------------------------------

    def test_taux_par_modele_union_et_intersection(self):
        """L'intersection exige l'**accord**, pas trois réponses : c'est le
        seul taux qui dise ce qu'on pourrait écrire sans relecture."""
        rapport, _ = self._comparer({
            "grand": _reponse([
                _valeur("Année de construction", "1945", "annee de construction"),
                _valeur("Commune", "Paris", "commune"),
            ]),
            "moyen": _reponse([
                _valeur("Année de construction", "1945", "annee de construction"),
            ]),
            "petit": _reponse([
                _valeur("Année de construction", "1974", "annee de reconstruction"),
            ]),
        })
        global_ = rapport["remplissage"]["global"]
        # Les taux sont arrondis à quatre décimales : un rapport n'a pas besoin
        # de seize chiffres, d'où la comparaison à `places=4`.
        # 3 champs du parc : « grand » en remplit 2, les autres 1.
        self.assertAlmostEqual(global_["par_modele"]["grand"], 2 / 3, places=4)
        self.assertAlmostEqual(global_["par_modele"]["moyen"], 1 / 3, places=4)
        # Union : année + commune = 2 champs sur 3.
        self.assertAlmostEqual(global_["union"], 2 / 3, places=4)
        # Intersection : l'année est remplie par les trois mais en désaccord,
        # la commune par un seul. Donc aucun champ sûr.
        self.assertEqual(global_["intersection"], 0.0)

    def test_intersection_exige_tous_les_modeles(self):
        valeurs = [_valeur("Commune", "Paris", "commune")]
        rapport, _ = self._comparer({m: _reponse(valeurs) for m in ("grand", "moyen", "petit")})
        par_champ = {ligne["champ"]: ligne for ligne in rapport["remplissage"]["par_champ"]}
        self.assertEqual(par_champ["Commune"]["intersection"], 1.0)
        self.assertEqual(par_champ["Surface utile"]["intersection"], 0.0)
        self.assertEqual(par_champ["Surface utile"]["union"], 0.0)

    def test_les_deux_denominateurs_sont_rendus(self):
        """Un taux calculé sur un ensemble de champs différent de celui que la
        production soumet ne la prédit pas : on rend les deux nombres."""
        rapport, _ = self._comparer(
            {m: _reponse([]) for m in ("grand", "moyen", "petit")},
            applicables=["Commune"],
        )
        self.assertEqual(rapport["denominateurs"]["champs_soumis"], 3)
        self.assertEqual(rapport["denominateurs"]["champs_du_parc"], 1)
        self.assertEqual([l["champ"] for l in rapport["remplissage"]["par_champ"]], ["Commune"])

    def test_aucun_champ_applicable_rend_none_et_non_zero(self):
        """« Aucun champ applicable » n'est pas « aucun champ rempli » :
        afficher 0 % ferait croire à un échec là où il n'y a pas de mesure."""
        rapport, _ = self._comparer(
            {m: _reponse([]) for m in ("grand", "moyen", "petit")},
            applicables=[],
        )
        self.assertIsNone(rapport["remplissage"]["global"]["union"])

    # ---- modèles en panne, coût, lecture unique ----------------------

    def test_un_modele_muet_est_retire_des_denominateurs(self):
        """L'y laisser le ferait passer pour un modèle qui ne trouve rien."""
        valeurs = [_valeur("Commune", "Paris", "commune")]
        rapport, _ = self._comparer(
            {"grand": _reponse(valeurs), "moyen": _reponse(valeurs)},
            erreurs={"petit": 503},
        )
        etats = {e["modele"]: e for e in rapport["modeles"]}
        self.assertFalse(etats["petit"]["repondu"])
        self.assertIn("ALBERT_BUSY", etats["petit"]["erreurs"])
        self.assertNotIn("petit", rapport["remplissage"]["global"]["par_modele"])
        champ = rapport["incoherences"]["par_enregistrement"][0]["champs"][0]
        self.assertEqual(champ["accord"], bench.ACCORD_UNANIME)
        self.assertTrue(any("Aucune réponse" in m for m in rapport["avertissements"]))

    def test_le_cout_est_rendu_par_modele(self):
        """Sans le coût en face du taux de remplissage, le rapport ferait
        choisir le modèle le plus bavard."""
        valeurs = [_valeur("Commune", "Paris", "commune")]
        rapport, _ = self._comparer({m: _reponse(valeurs) for m in ("grand", "moyen", "petit")})
        for etat in rapport["modeles"]:
            self.assertEqual(etat["usage"]["cost"], 0.001)
            self.assertEqual(etat["usage"]["total_tokens"], 12)

    def test_une_seule_lecture_et_une_extraction_par_couple(self):
        """La `FakeSession` lève si l'on appelle `/v1/ocr`. Et il doit y avoir
        exactement une extraction par (part × modèle), pas une de plus."""
        valeurs = [_valeur("Commune", "Paris", "commune")]
        _, session = self._comparer({m: _reponse(valeurs) for m in ("grand", "moyen", "petit")})
        completions = [c for c in session.calls if c["url"].endswith("/v1/chat/completions")]
        self.assertEqual(len(completions), 3)
        self.assertEqual({c["json"]["model"] for c in completions},
                         {"grand", "moyen", "petit"})

    def test_le_rapport_ne_designe_aucun_gagnant(self):
        """L'unanimité n'est pas la vérité : trois modèles de lignée voisine se
        trompent aux mêmes endroits. Le rapport mesure, il ne décide pas."""
        valeurs = [_valeur("Commune", "Paris", "commune")]
        rapport, _ = self._comparer({m: _reponse(valeurs) for m in ("grand", "moyen", "petit")})
        self.assertNotIn("gagnant", rapport)
        self.assertNotIn("meilleur", rapport)
        self.assertNotIn("recommandation", rapport)
