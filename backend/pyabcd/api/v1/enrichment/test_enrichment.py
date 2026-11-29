"""
Tests de l'enrichissement — sans base, sans réseau.

Lancés par `manage.py test pyabcd.api.v1.enrichment` ou par
`backend/run_pure_tests.py`. Ce sont des `SimpleTestCase` : Django ne crée
aucune base, et les fonctions exercées ici ne la touchent pas. L'orchestrateur
et `WriteGuard.pour_groupe` la touchent, eux, et ne sont donc pas couverts —
c'est dit en fin de fichier.

Cinq familles, par ordre de ce qu'elles protègent :

1. **La fiabilité d'appariement** — ce que l'ancien code ne notait jamais. Le
   test décisif est `test_municipality_est_ecarte` : l'API Adresse rend
   volontiers un centroïde de commune avec un score élevé, et l'ancien code le
   prenait pour la position d'un bâtiment.
2. **La porte d'écriture** — ce qu'elle refuse, et surtout ce qu'elle ne doit
   pas refuser.
3. **L'arbitrage** — qu'une décision ne puisse jamais faire entrer une valeur
   recomposée.
4. **La preuve de la source** (§ 6) — qu'une valeur lue dans la section d'une
   base ne puisse pas être étiquetée d'une autre. C'est l'étiquette qui porte
   la maille, et la maille qui commande l'écriture : sans ce contrôle, une
   valeur de groupe entre sous un appariement de bâtiment.
5. **Ce qui se décide sans dépenser** (§ 7 et 8) — la qualité d'une clé BAN
   qui plafonne la jointure qui s'ensuit, les champs qu'on ne soumet pas, le
   budget qu'on vérifie avant, et les refus qui ne doivent pas faire tomber
   tout un parc.
6. **L'origine déclarée par une porte de saisie** — qu'un corps de requête ne
   puisse pas étiqueter une valeur « enrichissement », ce qui la ferait
   écraser au parcours suivant, et qu'une page de document ou de classeur ne
   puisse pas introduire un vocabulaire que la provenance ne connaît pas.
"""

import json
from contextlib import contextmanager

from django.test import SimpleTestCase, override_settings

from ..albert import catalog
from ..albert.client import AlbertClient
from ..batiments.batiments import Bats
from ..Utils.identifiants import L_identifiants
from ..Utils.Text import simplify
from . import judging, matching, prefill, reference, throttle


@contextmanager
def _transport(faux):
    """Remplace le `requests.get` de la couche de cadencement.

    On remplace l'appel réseau au plus bas niveau plutôt que `get_json` :
    c'est la logique de reprise et de cadence qu'on veut exercer, et elle est
    au-dessus.
    """
    original = throttle.requests.get
    throttle.requests.get = faux
    try:
        yield faux
    finally:
        throttle.requests.get = original
from .columns import resoudre
from .geo import as_float, distance_m, get_bbox
from .writeguard import (
    REFUS_CHAMP_INCONNU,
    REFUS_INDICATEUR,
    REFUS_ORIGINE_INCONNUE,
    REFUS_SAISIE_HUMAINE,
    REFUS_TRANSVERSAL,
    REFUS_TRIPLET,
    REFUS_TYPE,
    WriteGuard,
)
from . import provenance as prov

ACTIVE = dict(ALBERT_ENABLED=True, ALBERT_API_KEY="cle-de-test", ALBERT_MAX_RETRIES=0,
              ALBERT_MODEL_TEXT="grand")


# ----------------------------------------------------------------------
# Doublures Albert (identiques en esprit à celles des autres paquets)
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


# ----------------------------------------------------------------------
# 1. Géométrie et colonnes
# ----------------------------------------------------------------------

class GeoTests(SimpleTestCase):
    def test_bbox_ordre_et_taille(self):
        lon_min, lat_min, lon_max, lat_max = get_bbox(48.87, 2.34, 100)
        self.assertLess(lon_min, 2.34)
        self.assertLess(lat_min, 48.87)
        self.assertGreater(lon_max, 2.34)
        self.assertGreater(lat_max, 48.87)

    def test_distance_connue(self):
        # Deux points du jeu DPE réel, à ~400 m l'un de l'autre.
        d = distance_m(48.868931, 2.337141, 48.86538, 2.33662)
        self.assertIsNotNone(d)
        self.assertTrue(350 < d < 450, d)

    def test_distance_incalculable_rend_none(self):
        """Une distance inconnue n'est pas une distance nulle : la confondre
        ferait passer un candidat sans position pour le plus proche."""
        self.assertIsNone(distance_m(48.0, 2.0, None, 2.0))
        self.assertIsNone(distance_m(48.0, 2.0, "", ""))

    def test_as_float_virgule_decimale(self):
        self.assertEqual(as_float("48,87"), 48.87)
        self.assertEqual(as_float(48.87), 48.87)
        self.assertIsNone(as_float(""))
        self.assertIsNone(as_float(None))


class ColumnsTests(SimpleTestCase):
    def test_resolution_insensible_casse_et_accents(self):
        """L'ancien code comparait par `c.lower() == "adresse"` dans trois
        endpoints sur quatre, ce qui échoue dès qu'une colonne est nommée
        autrement."""
        trouvees = resoudre(["Adresse", "COMMUNE", "_latitude_", "_longitude_", "autre"])
        self.assertEqual(trouvees["adresse"], "Adresse")
        self.assertEqual(trouvees["commune"], "COMMUNE")
        self.assertEqual(trouvees["latitude"], "_latitude_")

    def test_colonne_absente_est_absente_du_resultat(self):
        trouvees = resoudre(["Adresse"])
        self.assertIn("adresse", trouvees)
        self.assertNotIn("commune", trouvees)


# ----------------------------------------------------------------------
# 2. Fiabilité d'appariement
# ----------------------------------------------------------------------

class FiabiliteAdresseTests(SimpleTestCase):
    def test_numero_de_rue_bien_score_est_haut(self):
        niveau, motif = matching.fiabilite_adresse(0.95, "housenumber")
        self.assertEqual(niveau, matching.HAUTE)
        self.assertIsNone(motif)

    def test_municipality_est_ecarte(self):
        """Le test qui compte : un `municipality` est le centroïde de la
        commune. L'ancien code prenait `features[0]` sans rien regarder et
        pouvait donc géolocaliser un bâtiment au milieu du village."""
        niveau, motif = matching.fiabilite_adresse(0.99, "municipality")
        self.assertEqual(niveau, matching.ECARTE)
        self.assertIn("centroïde", motif)

    def test_voie_sans_numero_est_moyenne(self):
        niveau, _ = matching.fiabilite_adresse(0.9, "street")
        self.assertEqual(niveau, matching.MOYENNE)

    def test_score_faible_degrade(self):
        self.assertEqual(matching.fiabilite_adresse(0.6, "housenumber")[0], matching.MOYENNE)
        self.assertEqual(matching.fiabilite_adresse(0.2, "housenumber")[0], matching.BASSE)

    def test_sans_score_est_ecarte(self):
        self.assertEqual(matching.fiabilite_adresse(None, "housenumber")[0], matching.ECARTE)


class AppariementDpeTests(SimpleTestCase):
    CONTEXTE = dict(adresse_parc="10 Rue Saint-Augustin", commune_parc="Paris",
                    lat_parc=48.868931, lon_parc=2.337141)

    DPE = {
        "geo_id": "75102_8493_00010",
        "geo_adresse": "10 Rue Saint-Augustin 75002 Paris",
        "geo_score": 0.97,
        "latitude": 48.868931,
        "longitude": 2.337141,
        "annee_construction": 1945,
    }

    def test_jointure_ban_court_circuite_tout(self):
        appariement = matching.apparier_dpe(self.DPE, cle_ban="75102_8493_00010", **self.CONTEXTE)
        self.assertEqual(appariement.methode, matching.METHODE_CLE_BAN)
        self.assertEqual(appariement.fiabilite, matching.HAUTE)
        self.assertEqual(appariement.score, 1.0)

    def test_sans_cle_ban_score_composite(self):
        appariement = matching.apparier_dpe(self.DPE, **self.CONTEXTE)
        self.assertEqual(appariement.methode, matching.METHODE_ADRESSE)
        self.assertEqual(appariement.fiabilite, matching.HAUTE)
        self.assertGreater(appariement.score, 0.8)

    def test_trop_loin_est_ecarte(self):
        loin = {**self.DPE, "latitude": 48.9, "longitude": 2.4, "geo_id": None}
        appariement = matching.apparier_dpe(loin, **self.CONTEXTE)
        self.assertEqual(appariement.fiabilite, matching.ECARTE)
        self.assertIn("m du bâtiment", appariement.motif)

    def test_partie_de_batiment_affine_la_maille(self):
        """Un DPE portant sur un lot décrit moins qu'un bâtiment entier, et
        c'est ce que l'arbitrage doit savoir."""
        lot = {**self.DPE, "numero_lot": "10"}
        self.assertEqual(matching.apparier_dpe(lot, **self.CONTEXTE).maille, matching.MAILLE_PARTIE)
        vide = {**self.DPE, "numero_lot": "\\N", "partie_batiment": "\\N"}
        self.assertEqual(matching.apparier_dpe(vide, **self.CONTEXTE).maille, matching.MAILLE_BATIMENT)

    def test_composante_absente_nest_pas_comptee_pour_zero(self):
        """Ne pas savoir n'est pas savoir que c'est mauvais : le poids d'une
        composante manquante est redistribué."""
        sans_geo_score = {k: v for k, v in self.DPE.items() if k != "geo_score"}
        sans_geo_score["geo_id"] = None
        appariement = matching.apparier_dpe(sans_geo_score, **self.CONTEXTE)
        self.assertEqual(appariement.fiabilite, matching.HAUTE)

    def test_aucun_candidat_rend_un_motif(self):
        enregistrement, appariement = matching.meilleur_dpe([], **self.CONTEXTE)
        self.assertIsNone(enregistrement)
        self.assertIn("aucun DPE", appariement.motif)

    def test_meilleur_candidat_et_decompte_des_ecartes(self):
        autre = {**self.DPE, "geo_id": "autre", "geo_adresse": "99 Avenue de Rien 75002 Paris",
                 "latitude": 48.8695, "longitude": 2.3380}
        enregistrement, appariement = matching.meilleur_dpe([autre, self.DPE], **self.CONTEXTE)
        self.assertEqual(enregistrement["geo_id"], "75102_8493_00010")
        self.assertEqual(appariement.candidats_ecartes, 1)


class ProximiteAdresseTests(SimpleTestCase):
    def test_adresse_identique(self):
        note = matching.proximite_adresse("10 Rue Saint-Augustin", "Paris",
                                          "10 Rue Saint-Augustin 75002 Paris")
        self.assertGreater(note, 0.7)

    def test_adresse_etrangere(self):
        note = matching.proximite_adresse("10 Rue Saint-Augustin", "Paris",
                                          "4 Place de la Mairie 29000 Quimper")
        self.assertLess(note, 0.4)

    def test_adresse_longue_nest_pas_penalisee_par_la_troncature(self):
        """Défaut de l'ancien code : `simplify()` tronque à 50 caractères, et
        la cible concaténée pouvait atteindre 100 face à un candidat plafonné à
        50 — la distance était gonflée par la seule troncature, d'autant plus
        que l'adresse était longue."""
        longue = "128 boulevard du Maréchal Jean-Baptiste Leclerc de Hauteclocque"
        note = matching.proximite_adresse(longue, "Clermont-Ferrand",
                                          f"{longue} 63000 Clermont-Ferrand")
        self.assertGreater(note, 0.7)


class ConcordanceTests(SimpleTestCase):
    def test_identite(self):
        self.assertTrue(matching.valeurs_concordent("Oui", "Oui"))
        self.assertTrue(matching.valeurs_concordent("Oui", "oui"))

    def test_meme_nombre_ecrit_autrement(self):
        """« 1234,50 » et « 1234.5 » sont le même nombre : pas un conflit, et
        sans avoir besoin d'aucune tolérance."""
        self.assertTrue(matching.valeurs_concordent("1234,50", "1234.5"))
        self.assertTrue(matching.valeurs_concordent("1 945", "1945"))

    def test_ecart_reel_est_un_conflit(self):
        """Le test qui a rattrapé un défaut : avec une tolérance *relative* de
        2 %, 1945 et 1974 passaient pour concordants — 29 ans ne font que
        1,5 % de 1974 — et la première valeur était écrite sans arbitrage.
        L'égalité stricte est le bon défaut sur une année."""
        self.assertFalse(matching.valeurs_concordent("1945", "1974"))

    def test_tolerance_explicite_quand_lappelant_connait_le_champ(self):
        self.assertTrue(matching.valeurs_concordent("1945", "1947", tolerance_absolue=3))
        self.assertFalse(matching.valeurs_concordent("1945", "1974", tolerance_absolue=3))

    def test_textes_differents_sont_un_conflit(self):
        self.assertFalse(matching.valeurs_concordent("Bureau", "Commerce"))

    def test_valeur_absente_ne_cree_pas_de_conflit(self):
        self.assertTrue(matching.valeurs_concordent(None, "1945"))
        self.assertTrue(matching.valeurs_concordent("", "1945"))


# ----------------------------------------------------------------------
# 3. Fiche de référence
# ----------------------------------------------------------------------

class FicheTests(SimpleTestCase):
    DONNEES = {
        "dpe_tertiaire": {
            "geo_adresse": "10 Rue Saint-Augustin 75002 Paris",
            "annee_construction": 1945,
            "surface_utile": "0.00",
            "partie_batiment": "\\N",
            "secteur_activite": "Commerce",
        },
        "bdnb": {"annee_construction": 1974},
    }

    def _appariements(self):
        return {
            "dpe_tertiaire": matching.Appariement(
                "dpe_tertiaire", methode=matching.METHODE_CLE_BAN, score=1.0,
                fiabilite=matching.HAUTE, maille=matching.MAILLE_BATIMENT,
                candidat_retenu="75102_8493_00010"),
            "bdnb": matching.Appariement(
                "bdnb", methode=matching.METHODE_CLE_BAN, fiabilite=matching.HAUTE,
                maille=matching.MAILLE_GROUPE, candidat_retenu="g1",
                batiments_partageant_la_cle=5),
        }

    def test_absences_ne_sont_pas_recopiees(self):
        """`\\N` et « 0.00 » sont des absences dans le jeu ADEME. Les écrire
        dans la fiche inviterait à les extraire comme des valeurs."""
        texte = reference.fiche(self.DONNEES, self._appariements())
        self.assertNotIn("\\N", texte)
        self.assertNotIn("surface_utile", texte)
        self.assertIn("annee_construction : 1945", texte)

    def test_la_maille_et_la_fiabilite_sont_annoncees(self):
        texte = reference.fiche(self.DONNEES, self._appariements())
        self.assertIn("maille : batiment", texte)
        self.assertIn("maille : groupe", texte)
        self.assertIn("appariement : haute", texte)
        self.assertIn("5 bâtiments du parc partagent cet appariement", texte)

    def test_aucune_table_de_projection(self):
        """Il n'y a aucune projection sûre : ni la maille ni la définition d'un
        champ ne le permettent. « Année de construction (ou dernière rénovation
        majeure) » n'est pas l'`annee_construction` d'un DPE, et une valeur de
        `batiment_groupe` reste une valeur de groupe même quand les deux
        sources s'accordent. Tout passe par l'interprétation."""
        self.assertFalse(hasattr(reference, "PROJECTIONS"))
        self.assertFalse(hasattr(reference, "candidats"))

    def test_les_deux_sources_figurent_dans_la_fiche(self):
        """C'est la fiche qui porte le désaccord : les deux années y sont, avec
        leur maille, et c'est le modèle qui en fera deux candidats."""
        texte = reference.fiche(self.DONNEES, self._appariements())
        self.assertIn("annee_construction : 1945", texte)
        self.assertIn("annee_construction : 1974", texte)

    def test_indices_typologie(self):
        indices = reference.indices_typologie(self.DONNEES)
        self.assertIn(("dpe_tertiaire", "secteur_activite", "Commerce"),
                      [(i["source"], i["champ"], i["valeur"]) for i in indices])

    def test_est_absent(self):
        for absent in (None, "", "\\N", "0.00", 0, "0"):
            self.assertTrue(reference.est_absent(absent), absent)
        for present in ("1945", 1945, "Commerce", "0.5"):
            self.assertFalse(reference.est_absent(present), present)


# ----------------------------------------------------------------------
# 4. La porte d'écriture
# ----------------------------------------------------------------------

#: Les noms de colonnes sont calculés par `simplify`, jamais écrits à la main.
#: Un test qui écrivait « anneedeconstruction » a échoué à juste titre :
#: `simplify` **supprime** les accents au lieu de les translittérer, donc
#: « Année de construction » devient « annedeconstruction », avec un seul « e ».
CHAMPS_FIXTURE = {
    "Commune": "str",
    "Usage": "Bureau\\Commerce\\Enseignement premier degre",
    "Surface": "float",
    "Année de construction": "float",
    "COTATION Apports internes": "float",
}
INDICATEUR_FIXTURE = "COTATION Apports internes"


def _garde(provenances=None):
    """Porte montée à la main : `pour_groupe` lit la base, pas ce test."""
    colonnes = {simplify(nom) for nom in CHAMPS_FIXTURE} | {
        simplify(nom) for nom in ("Id Site", "Id Batiment", "Id Section")
    }
    return WriteGuard(
        1, "bat1",
        colonnes=colonnes,
        types_par_colonne={simplify(nom): [type_] for nom, type_ in CHAMPS_FIXTURE.items()},
        colonnes_indicateurs={simplify(INDICATEUR_FIXTURE)},
        provenances=provenances or {},
    )


class WriteGuardValidationTests(SimpleTestCase):
    def test_champ_inconnu(self):
        ok, _, motif = _garde().valider("Champ Inventé", "x")
        self.assertFalse(ok)
        self.assertEqual(motif, REFUS_CHAMP_INCONNU)

    def test_identifiant_du_triplet(self):
        for champ in ("Id Site", "Id Batiment", "Id Section"):
            ok, _, motif = _garde().valider(champ, "X")
            self.assertFalse(ok, champ)
            self.assertEqual(motif, REFUS_TRIPLET)

    def test_indicateur_calcule(self):
        """Une valeur produite par les formules du kind n'est jamais écrite par
        un enrichissement. La table du parc mêlant inputs et indicateurs, rien
        ne l'imposait avant."""
        ok, _, motif = _garde().valider("COTATION Apports internes", "3")
        self.assertFalse(ok)
        self.assertEqual(motif, REFUS_INDICATEUR)

    def test_colonne_reservee_de_la_transversalite(self):
        """Une colonne réservée existe dans la table et porte un type déclaré
        valide — c'est bien la porte qui doit la refuser, pas le hasard d'un
        champ absent : la projection l'écraserait au passage suivant."""
        nom = "BT Besoin de chauffage (kWh)"
        garde = _garde()
        garde.colonnes.add(simplify(nom))
        garde.types_par_colonne[simplify(nom)] = ["float"]
        ok, _, motif = garde.valider(nom, "120000")
        self.assertFalse(ok)
        self.assertEqual(motif, REFUS_TRANSVERSAL)

    def test_liste_fermee_option_exacte(self):
        ok, valeur, _ = _garde().valider("Usage", "Bureau")
        self.assertTrue(ok)
        self.assertEqual(valeur, "Bureau")

    def test_liste_fermee_canonise_la_casse(self):
        """« bureau » saisi devient « Bureau », jamais l'inverse."""
        ok, valeur, _ = _garde().valider("Usage", "bureau")
        self.assertTrue(ok)
        self.assertEqual(valeur, "Bureau")

    def test_liste_fermee_hors_options(self):
        ok, _, motif = _garde().valider("Usage", "Commerce de détail")
        self.assertFalse(ok)
        self.assertIn(REFUS_TYPE, motif)

    def test_float_accepte_la_virgule_et_normalise(self):
        ok, valeur, _ = _garde().valider("Surface", "1 234,5")
        self.assertTrue(ok)
        self.assertEqual(valeur, "1234.5")

    def test_float_entier_reste_sans_decimale(self):
        ok, valeur, _ = _garde().valider("Année de construction", "1945")
        self.assertTrue(ok)
        self.assertEqual(valeur, "1945")

    def test_float_refuse_un_texte(self):
        ok, _, motif = _garde().valider("Surface", "grande")
        self.assertFalse(ok)
        self.assertIn(REFUS_TYPE, motif)

    def test_str_est_libre(self):
        ok, valeur, _ = _garde().valider("Commune", "Saint-Étienne-du-Rouvray")
        self.assertTrue(ok)
        self.assertEqual(valeur, "Saint-Étienne-du-Rouvray")

    def test_valeur_vide(self):
        for vide in (None, "", "   "):
            ok, _, _ = _garde().valider("Commune", vide)
            self.assertFalse(ok, repr(vide))

    def test_antislash_prime_sur_barre_oblique(self):
        """Convention de `type_instruction` : l'antislash découpe, la barre
        oblique peut appartenir à un libellé."""
        garde = WriteGuard(
            1, "bat1", colonnes={"toiture"},
            types_par_colonne={"toiture": ["Terrasse\\Pente/Mixte"]},
            colonnes_indicateurs=set(),
        )
        self.assertTrue(garde.valider("Toiture", "Pente/Mixte")[0])
        self.assertFalse(garde.valider("Toiture", "Pente")[0])

    def test_types_divergents_entre_kinds(self):
        """Un même nom peut porter deux types selon le kind : la valeur passe
        si au moins un l'admet, sinon un champ valide serait inécrivable."""
        garde = WriteGuard(
            1, "bat1", colonnes={"densite"},
            types_par_colonne={"densite": ["Faible\\Forte", "float"]},
            colonnes_indicateurs=set(),
        )
        self.assertTrue(garde.valider("Densite", "Faible")[0])
        self.assertTrue(garde.valider("Densite", "12")[0])
        self.assertFalse(garde.valider("Densite", "Moyenne")[0])


class WriteGuardEcrasementTests(SimpleTestCase):
    def test_case_vide_secrit_toujours(self):
        ok, _ = _garde().peut_ecraser(1, "commune", None)
        self.assertTrue(ok)
        self.assertTrue(_garde().peut_ecraser(1, "commune", "  ")[0])

    def test_saisie_humaine_nest_jamais_ecrasee(self):
        provenances = {1: {"commune": {"origine": prov.ORIGINE_MANUELLE}}}
        ok, motif = _garde(provenances).peut_ecraser(1, "commune", "Lyon")
        self.assertFalse(ok)
        self.assertEqual(motif, REFUS_SAISIE_HUMAINE)

    def test_origine_inconnue_est_traitee_comme_humaine(self):
        """Tout ce qui a été saisi avant l'existence de la table de provenance
        est dans ce cas. Le risque d'un faux positif est sans commune mesure
        avec celui d'effacer du travail."""
        ok, motif = _garde().peut_ecraser(1, "commune", "Lyon")
        self.assertFalse(ok)
        self.assertEqual(motif, REFUS_ORIGINE_INCONNUE)

    def test_valeur_denrichissement_est_rafraichissable(self):
        provenances = {1: {"commune": {"origine": prov.ORIGINE_ENRICHISSEMENT}}}
        ok, _ = _garde(provenances).peut_ecraser(1, "commune", "Lyon")
        self.assertTrue(ok)

    def test_une_origine_connue_est_refusee_sous_son_nom(self):
        """Document lu, carte appliquée, classeur importé : refusés comme une
        saisie humaine, mais **nommés**. Les ranger avec les origines inconnues
        ferait dire au rapport « origine inconnue » d'une valeur dont la
        provenance porte le fichier, la page et la citation."""
        for origine in (prov.ORIGINE_DOCUMENT, prov.ORIGINE_CARTOGRAPHIE,
                        prov.ORIGINE_IMPORT):
            with self.subTest(origine=origine):
                provenances = {1: {"commune": {"origine": origine}}}
                ok, motif = _garde(provenances).peut_ecraser(1, "commune", "Lyon")
                self.assertFalse(ok)
                self.assertIn(origine, motif)
                self.assertNotEqual(motif, REFUS_ORIGINE_INCONNUE)


# ----------------------------------------------------------------------
# 5. Arbitrage
# ----------------------------------------------------------------------

def _candidats():
    return [
        {"source": "bdnb", "libelle_source": "annee_construction", "valeur": "1945",
         "appariement": matching.Appariement("bdnb", methode=matching.METHODE_CLE_BAN,
                                             fiabilite=matching.HAUTE,
                                             maille=matching.MAILLE_GROUPE,
                                             batiments_partageant_la_cle=5)},
        {"source": "dpe_tertiaire", "libelle_source": "annee_construction", "valeur": "1974",
         "appariement": matching.Appariement("dpe_tertiaire", methode=matching.METHODE_CLE_BAN,
                                             fiabilite=matching.HAUTE,
                                             maille=matching.MAILLE_BATIMENT)},
    ]


class ArbitrageSchemaTests(SimpleTestCase):
    def test_enumerations_bornees_aux_candidats(self):
        """C'est ce qui rend l'arbitrage sûr : `json_guard` refusera toute
        troisième valeur ou toute source inventée."""
        schema = judging.arbitrage_schema(_candidats())
        self.assertEqual(schema["properties"]["decision"]["enum"],
                         ["bdnb", "dpe_tertiaire", judging.INDECIDABLE])
        self.assertEqual(schema["properties"]["valeur_retenue"]["enum"], ["1945", "1974"])


@override_settings(**ACTIVE)
class ArbitrageTests(SimpleTestCase):
    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    def _reponse(self, charge):
        return _completion(json.dumps(charge))

    def test_decision_coherente(self):
        client, _ = _client([CATALOGUE, self._reponse({
            "decision": "dpe_tertiaire", "valeur_retenue": "1974",
            "motif": "le DPE décrit le bâtiment, la BDNB un groupe de cinq",
        })])
        resultat, _ = judging.arbitrer(client, "Année de construction", "Sens…", _candidats())
        self.assertEqual(resultat["decision"], "dpe_tertiaire")
        self.assertEqual(resultat["valeur_retenue"], "1974")
        self.assertEqual(resultat["libelle_source"], "annee_construction")

    def test_valeur_ne_correspondant_pas_a_la_source_devient_indecidable(self):
        """Le contrôle que l'énumération ne fait pas : désigner la BDNB en
        rendant la valeur du DPE est hors schéma dans l'esprit, pas dans la
        lettre. On refuse plutôt que d'écrire une valeur recomposée."""
        client, _ = _client([CATALOGUE, self._reponse({
            "decision": "bdnb", "valeur_retenue": "1974", "motif": "…",
        })])
        resultat, _ = judging.arbitrer(client, "Année de construction", None, _candidats())
        self.assertEqual(resultat["decision"], judging.INDECIDABLE)
        self.assertIn("ne correspond pas", resultat["motif"])

    def test_indecidable_nest_pas_un_echec(self):
        client, _ = _client([CATALOGUE, self._reponse({
            "decision": judging.INDECIDABLE,
            "motif": "une aile reconstruite et un corps principal",
        })])
        resultat, _ = judging.arbitrer(client, "Année de construction", None, _candidats())
        self.assertEqual(resultat["decision"], judging.INDECIDABLE)
        self.assertIsNone(resultat["valeur_retenue"])

    def test_un_seul_candidat_nest_pas_un_arbitrage(self):
        client, _ = _client([])
        with self.assertRaises(ValueError):
            judging.arbitrer(client, "x", None, _candidats()[:1])

    def test_candidat_le_plus_fin(self):
        """Repli déterministe : sans Albert, on sait encore laquelle des deux
        sources est la plus précise par construction."""
        self.assertEqual(judging.candidat_le_plus_fin(_candidats())["source"], "dpe_tertiaire")


@override_settings(**ACTIVE)
class TypologieTests(SimpleTestCase):
    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    INDICES = [{"source": "dpe_tertiaire", "champ": "secteur_activite", "valeur": "Commerce"}]

    def test_sans_typologie_aucun_appel(self):
        """Un appel qui ne peut rien conclure est un appel payé pour rien."""
        client, session = _client([])
        verdict, usage = judging.verifier_typologie(client, None, self.INDICES)
        self.assertEqual(verdict["coherence"], judging.INDETERMINEE)
        self.assertIsNone(usage)
        self.assertEqual(session.calls, [])

    def test_sans_indice_aucun_appel(self):
        client, session = _client([])
        verdict, _ = judging.verifier_typologie(client, "Bureau", [])
        self.assertEqual(verdict["coherence"], judging.INDETERMINEE)
        self.assertEqual(session.calls, [])

    def test_incoherence_detectee(self):
        client, _ = _client([CATALOGUE, _completion(json.dumps({
            "coherence": judging.INCOHERENTE,
            "motif": "usage scolaire contre secteur commerce",
            "champs_en_conflit": ["secteur_activite"],
        }))])
        verdict, _ = judging.verifier_typologie(client, "Enseignement premier degré", self.INDICES)
        self.assertEqual(verdict["coherence"], judging.INCOHERENTE)
        self.assertEqual(verdict["champs_en_conflit"], ["secteur_activite"])

    def test_champ_en_conflit_invente_est_ecarte(self):
        client, _ = _client([CATALOGUE, _completion(json.dumps({
            "coherence": judging.INCOHERENTE, "motif": "…",
            "champs_en_conflit": ["champ_qui_nexiste_pas"],
        }))])
        verdict, _ = judging.verifier_typologie(client, "Bureau", self.INDICES)
        self.assertEqual(verdict["champs_en_conflit"], [])


# ----------------------------------------------------------------------
# Cadencement des appels aux référentiels publics
# ----------------------------------------------------------------------


class FausseReponse:
    def __init__(self, status_code=200, payload=None, headers=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.headers = headers or {}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FauxTransport:
    """Remplace `requests.get` et note ce qu'on lui a demandé."""

    def __init__(self, reponses):
        self.reponses = list(reponses)
        self.appels = []

    def __call__(self, url, params=None, timeout=None):
        self.appels.append((url, params))
        if not self.reponses:
            return FausseReponse(200, {"ok": True})
        suivante = self.reponses.pop(0)
        if isinstance(suivante, Exception):
            raise suivante
        return suivante


class HorlogeFictive:
    """Horloge et sommeil simulés : les tests n'attendent jamais vraiment."""

    def __init__(self):
        self.instant = 0.0
        self.sommeils = []

    def __call__(self):
        return self.instant

    def dormir(self, duree):
        self.sommeils.append(duree)
        self.instant += duree


def cadenceur_de_test(reponses, **reglages):
    horloge = HorlogeFictive()
    cadenceur = throttle.Cadenceur(dormir=horloge.dormir, horloge=horloge)
    transport = FauxTransport(reponses)
    return cadenceur, transport, horloge


class RetryAfterTests(SimpleTestCase):
    def test_secondes(self):
        reponse = FausseReponse(429, headers={"Retry-After": "30"})
        self.assertEqual(throttle._retry_after(reponse), 30.0)

    def test_date_http(self):
        """Un service qui répond par une date ne doit pas être ignoré.

        L'ignorer ferait repartir trop tôt, donc reprendre un refus par un
        refus — exactement ce qu'on cherche à éviter.
        """
        import datetime
        from email.utils import format_datetime

        cible = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=45)
        reponse = FausseReponse(429, headers={"Retry-After": format_datetime(cible)})
        attendu = throttle._retry_after(reponse)
        self.assertIsNotNone(attendu)
        self.assertTrue(40 <= attendu <= 50, attendu)

    def test_absent_ou_illisible(self):
        self.assertIsNone(throttle._retry_after(FausseReponse(429)))
        self.assertIsNone(
            throttle._retry_after(FausseReponse(429, headers={"Retry-After": "bientôt"}))
        )


class RegulateurTests(SimpleTestCase):
    def test_les_departs_sont_espaces(self):
        horloge = HorlogeFictive()
        regulateur = throttle.Regulateur(
            "x", cadence=2.0, dormir=horloge.dormir, horloge=horloge
        )
        self.assertEqual(regulateur.reserver(), 0.0)  # le premier ne patiente pas
        self.assertAlmostEqual(regulateur.reserver(), 0.5)

    def test_un_refus_double_l_intervalle(self):
        regulateur = throttle.Regulateur("x", cadence=10.0)
        self.assertAlmostEqual(regulateur.intervalle, 0.1)
        self.assertAlmostEqual(regulateur.ralentir(), 0.2)
        self.assertAlmostEqual(regulateur.ralentir(), 0.4)

    def test_la_detente_ne_depasse_jamais_le_nominal(self):
        """On ne va jamais plus vite que ce qu'on a déclaré sûr."""
        regulateur = throttle.Regulateur("x", cadence=10.0)
        regulateur.ralentir()
        regulateur.ralentir()
        for _ in range(200):
            regulateur.detendre()
        self.assertAlmostEqual(regulateur.intervalle, regulateur.intervalle_nominal)

    def test_la_detente_demande_une_serie_de_succes(self):
        regulateur = throttle.Regulateur("x", cadence=10.0)
        regulateur.ralentir()
        apres_refus = regulateur.intervalle
        for _ in range(throttle.SUCCES_AVANT_DETENTE - 1):
            regulateur.detendre()
        self.assertAlmostEqual(regulateur.intervalle, apres_refus)
        regulateur.detendre()
        self.assertLess(regulateur.intervalle, apres_refus)

    def test_l_intervalle_est_plafonne(self):
        regulateur = throttle.Regulateur("x", cadence=10.0)
        for _ in range(50):
            regulateur.ralentir()
        self.assertEqual(regulateur.intervalle, throttle.INTERVALLE_MAX)


class CadenceurTests(SimpleTestCase):
    def test_appel_normal(self):
        cadenceur, transport, _ = cadenceur_de_test([FausseReponse(200, {"a": 1})])
        with _transport(transport):
            payload, erreur = cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
        self.assertEqual(payload, {"a": 1})
        self.assertIsNone(erreur)
        self.assertEqual(cadenceur.compteurs.appels, 1)

    def test_un_429_est_repris_et_peut_aboutir(self):
        cadenceur, transport, horloge = cadenceur_de_test([
            FausseReponse(429, headers={"Retry-After": "2"}),
            FausseReponse(200, {"a": 1}),
        ])
        with _transport(transport):
            payload, erreur = cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
        self.assertEqual(payload, {"a": 1})
        self.assertIsNone(erreur)
        self.assertEqual(cadenceur.compteurs.reprises_reussies, 1)
        self.assertTrue(any(s >= 2 for s in horloge.sommeils),
                        f"le Retry-After de 2 s n'a pas été respecté : {horloge.sommeils}")

    def test_un_429_compte_comme_refus_meme_quand_la_reprise_reussit(self):
        """La marge consommée doit se voir, sinon on ne sait pas qu'on frôle."""
        cadenceur, transport, _ = cadenceur_de_test([
            FausseReponse(429), FausseReponse(200, {"a": 1}),
        ])
        with _transport(transport):
            cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
        self.assertEqual(cadenceur.compteurs.refus, {"api.bdnb.io:429": 1})

    def test_un_404_n_est_jamais_repris(self):
        """Déterministe : insister ne ferait que consommer du quota."""
        cadenceur, transport, _ = cadenceur_de_test([
            FausseReponse(404), FausseReponse(200, {"a": 1}),
        ])
        with _transport(transport):
            payload, erreur = cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
        self.assertIsNone(payload)
        self.assertEqual(erreur, "SERVICE_404")
        self.assertEqual(len(transport.appels), 1)

    @override_settings(ENRICHMENT_TENTATIVES=2)
    def test_reprise_epuisee_rend_une_erreur_pas_un_vide(self):
        """Un refus doit rester un refus : c'est tout le sens de (donnees, erreur)."""
        cadenceur, transport, _ = cadenceur_de_test([
            FausseReponse(429), FausseReponse(429),
        ])
        with _transport(transport):
            payload, erreur = cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
        self.assertIsNone(payload)
        self.assertEqual(erreur, "SERVICE_429")
        self.assertEqual(len(transport.appels), 2)

    @override_settings(ENRICHMENT_TENTATIVES=1)
    def test_retry_after_demesure_abandonne_sans_attendre(self):
        cadenceur, transport, horloge = cadenceur_de_test([
            FausseReponse(429, headers={"Retry-After": "3600"}),
        ])
        with _transport(transport):
            payload, erreur = cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
        self.assertIsNone(payload)
        self.assertEqual(erreur, "SERVICE_429")
        self.assertEqual(horloge.sommeils, [])

    @override_settings(ENRICHMENT_TENTATIVES=1)
    def test_erreur_reseau_et_delai_se_distinguent(self):
        import requests as rq

        cadenceur, transport, _ = cadenceur_de_test([rq.Timeout("trop long")])
        with _transport(transport):
            _, erreur = cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
        self.assertEqual(erreur, throttle.ERREUR_DELAI)

        cadenceur, transport, _ = cadenceur_de_test([rq.ConnectionError("coupé")])
        with _transport(transport):
            _, erreur = cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
        self.assertEqual(erreur, throttle.ERREUR_RESEAU)

    @override_settings(ENRICHMENT_TENTATIVES=1)
    def test_json_illisible_n_est_pas_une_absence(self):
        cadenceur, transport, _ = cadenceur_de_test([
            FausseReponse(200, ValueError("pas du json")),
        ])
        with _transport(transport):
            payload, erreur = cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
        self.assertIsNone(payload)
        self.assertEqual(erreur, throttle.ERREUR_ILLISIBLE)

    @override_settings(ENRICHMENT_TENTATIVES=1, ENRICHMENT_REFUS_CONSECUTIFS_MAX=3)
    def test_le_disjoncteur_coupe_un_hote_qui_refuse_sans_cesse(self):
        """Sans lui, 492 bâtiments × reprises = des heures pour rien."""
        cadenceur, transport, _ = cadenceur_de_test([FausseReponse(429)] * 10)
        with _transport(transport):
            for _ in range(3):
                cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
            self.assertIn("api.bdnb.io", cadenceur.compteurs.injoignables)
            payload, erreur = cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
        self.assertIsNone(payload)
        self.assertEqual(erreur, throttle.ERREUR_INJOIGNABLE)
        # L'appel coupé n'a pas été émis.
        self.assertEqual(len(transport.appels), 3)

    @override_settings(ENRICHMENT_TENTATIVES=3, ENRICHMENT_REFUS_CONSECUTIFS_MAX=3)
    def test_le_disjoncteur_compte_les_appels_et_non_les_tentatives(self):
        """Sinon une mauvaise minute de la BDNB écarterait la source du parc.

        Avec trois tentatives par appel, compter les tentatives ferait
        atteindre un seuil de 20 dès le septième bâtiment.
        """
        cadenceur, transport, _ = cadenceur_de_test([FausseReponse(429)] * 12)
        with _transport(transport):
            for _ in range(2):
                cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")

        # Six tentatives repoussées — la marge consommée se mesure ainsi —
        # mais seulement deux appels perdus, donc le disjoncteur reste fermé.
        self.assertEqual(cadenceur.compteurs.refus, {"api.bdnb.io:429": 6})
        self.assertEqual(cadenceur.compteurs.consecutifs["api.bdnb.io"], 2)
        self.assertEqual(cadenceur.compteurs.injoignables, {})

    @override_settings(ENRICHMENT_TENTATIVES=1, ENRICHMENT_REFUS_CONSECUTIFS_MAX=3,
                       ENRICHMENT_SONDAGE_S=60)
    def test_un_hote_coupe_est_sonde_plus_tard(self):
        cadenceur, transport, horloge = cadenceur_de_test(
            [FausseReponse(429)] * 3 + [FausseReponse(200, {"a": 1})]
        )
        with _transport(transport):
            for _ in range(3):
                cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
            horloge.instant += 61
            payload, erreur = cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
        self.assertEqual(payload, {"a": 1})
        self.assertIsNone(erreur)
        self.assertNotIn("api.bdnb.io", cadenceur.compteurs.injoignables)

    @override_settings(ENRICHMENT_TENTATIVES=1, ENRICHMENT_REFUS_CONSECUTIFS_MAX=3)
    def test_un_succes_remet_la_serie_a_zero(self):
        cadenceur, transport, _ = cadenceur_de_test([
            FausseReponse(429), FausseReponse(429),
            FausseReponse(200, {"a": 1}),
            FausseReponse(429), FausseReponse(429),
        ])
        with _transport(transport):
            for _ in range(5):
                cadenceur.get_json("https://api.bdnb.io/v1/bdnb/x")
        self.assertEqual(cadenceur.compteurs.injoignables, {})

    def test_chaque_hote_a_sa_propre_cadence(self):
        cadenceur, transport, _ = cadenceur_de_test([])
        bdnb = cadenceur._regulateur("api.bdnb.io")
        geo = cadenceur._regulateur("data.geopf.fr")
        self.assertGreater(bdnb.intervalle_nominal, geo.intervalle_nominal)

    @override_settings(ENRICHMENT_CADENCES={"api.bdnb.io": 0.5})
    def test_la_cadence_est_surchargeable(self):
        regulateur = throttle.Regulateur("api.bdnb.io")
        self.assertAlmostEqual(regulateur.intervalle_nominal, 2.0)


class CompteurFiabiliteTests(SimpleTestCase):
    """Le défaut qui rendait le rapport trompeur."""

    def test_un_refus_ne_compte_pas_comme_un_ecarte(self):
        from .orchestrator import NON_INTERROGE, _compter_fiabilite

        compteurs = {}
        apparie = matching.Appariement("bdnb", methode=matching.METHODE_GEOCODAGE,
                                       fiabilite=matching.ECARTE,
                                       motif="géocodage impossible (SERVICE_429)")
        _compter_fiabilite(compteurs, apparie, "SERVICE_429")
        self.assertEqual(compteurs, {NON_INTERROGE: 1})

    def test_un_rejet_sur_le_fond_reste_un_ecarte(self):
        from .orchestrator import _compter_fiabilite

        compteurs = {}
        apparie = matching.Appariement("bdnb", methode=matching.METHODE_GEOCODAGE,
                                       fiabilite=matching.ECARTE,
                                       motif="aucune fiche pour cette adresse")
        _compter_fiabilite(compteurs, apparie, None)
        self.assertEqual(compteurs, {matching.ECARTE: 1})


# ----------------------------------------------------------------------
# 6. La source déclarée se prouve comme une valeur (lot A1)
# ----------------------------------------------------------------------

#: Deux sections qui portent le **même champ source avec deux valeurs
#: différentes** : c'est exactement la configuration où une étiquette de source
#: non vérifiée fait entrer une valeur de groupe sous un appariement de
#: bâtiment.
DONNEES_DEUX_SOURCES = {
    "dpe_tertiaire": {"annee_construction": 1945, "geo_adresse": "10 Rue Saint-Augustin"},
    "bdnb": {"annee_construction": 1974},
}

CHAMPS_PREFILL = [
    {"name": "Année de construction", "type": "float",
     "help": "<div class='encadre'>Année d'achèvement du bâtiment.</div>"},
    {"name": "Commune", "type": "str", "help": "Commune d'implantation."},
]


def _appariements_deux_sources():
    return {
        "dpe_tertiaire": matching.Appariement(
            "dpe_tertiaire", methode=matching.METHODE_CLE_BAN, score=1.0,
            fiabilite=matching.HAUTE, maille=matching.MAILLE_BATIMENT,
            candidat_retenu="75102_8493_00010"),
        "bdnb": matching.Appariement(
            "bdnb", methode=matching.METHODE_CLE_BAN, score=1.0,
            fiabilite=matching.HAUTE, maille=matching.MAILLE_GROUPE,
            candidat_retenu="g1", batiments_partageant_la_cle=5),
    }


def _valeur(source, valeur="1945", champ="Année de construction",
            libelle="annee_construction", citation=None):
    return {
        "champ": champ,
        "valeur": valeur,
        "libelle_source": libelle,
        "citation": citation if citation is not None else f"{libelle} : {valeur}",
        "source": source,
        "certitude": "explicite",
    }


class SectionsTests(SimpleTestCase):
    def test_une_section_par_source_et_assemblage_identique_a_la_fiche(self):
        """Le texte soumis doit être exactement la concaténation des textes
        vérifiés : deux assemblages différents rouvriraient le trou que la
        vérification par section ferme."""
        sections = reference.sections(DONNEES_DEUX_SOURCES, _appariements_deux_sources())
        self.assertEqual(set(sections), {"dpe_tertiaire", "bdnb"})
        self.assertIn("annee_construction : 1945", sections["dpe_tertiaire"])
        self.assertIn("annee_construction : 1974", sections["bdnb"])
        self.assertNotIn("1974", sections["dpe_tertiaire"])
        self.assertEqual(
            reference.assembler(sections),
            reference.fiche(DONNEES_DEUX_SOURCES, _appariements_deux_sources()),
        )

    def test_source_sans_valeur_lisible_na_pas_de_section(self):
        """Pas de section, donc pas de source citable : on ne peut pas se
        réclamer d'une base qui n'a rien dit."""
        sections = reference.sections({"bdnb": {"annee_construction": "\\N"}}, {})
        self.assertEqual(sections, {})

    def test_zero_significatif(self):
        """`etage : 0` est un rez-de-chaussée, pas un champ vide — et c'est
        l'indication qui dit que le DPE ne couvre qu'une partie du bâtiment."""
        self.assertFalse(reference.est_absent(0, "etage"))
        self.assertTrue(reference.est_absent(0, "surface_utile"))
        self.assertTrue(reference.est_absent(0))


@override_settings(**ACTIVE)
class PrefillPreuveDeSourceTests(SimpleTestCase):
    """Le défaut que ce lot ferme : la citation était cherchée dans la fiche
    entière, donc une valeur lue dans la section du DPE pouvait être étiquetée
    BDNB. Or c'est l'étiquette qui porte la maille, et la maille qui commande
    l'écriture : une valeur de groupe pouvait entrer sous un appariement de
    bâtiment à 1,0."""

    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    def _sections(self):
        return reference.sections(DONNEES_DEUX_SOURCES, _appariements_deux_sources())

    def _precompleter(self, valeurs, selection=("Année de construction",)):
        client, session = _client([
            CATALOGUE,
            _completion(json.dumps({"champs": list(selection)})),
            _completion(json.dumps({"valeurs": valeurs})),
        ])
        resultat = prefill.precompleter(client, self._sections(), CHAMPS_PREFILL)
        return resultat, session

    def test_valeur_citee_dans_sa_propre_section_est_retenue(self):
        resultat, _ = self._precompleter([_valeur("dpe_tertiaire")])
        candidats = resultat["candidats"]["Année de construction"]
        self.assertEqual(len(candidats), 1)
        self.assertEqual(candidats[0]["valeur"], "1945")
        self.assertEqual(candidats[0]["source"], "dpe_tertiaire")

    def test_citation_prise_dans_une_autre_section_est_rejetee(self):
        """« 1945 » ne se lit que dans la section du DPE : le déclarer BDNB ne
        peut plus passer, alors que la citation existe bien dans la fiche."""
        resultat, _ = self._precompleter([_valeur("bdnb", valeur="1945")])
        self.assertEqual(resultat["candidats"], {})
        self.assertEqual(len(resultat["rejected"]), 1)
        self.assertIn("citation introuvable", resultat["rejected"][0]["reason"])

    def test_source_inconnue_est_rejetee_et_non_promue_en_candidat(self):
        """Un candidat sans appariement n'a ni maille ni fiabilité : le laisser
        passer, c'était contourner l'exigence d'écriture."""
        resultat, _ = self._precompleter([_valeur("cadastre")])
        self.assertEqual(resultat["candidats"], {})
        self.assertIn("absente de la fiche", resultat["rejected"][0]["reason"])

    def test_source_rendue_avec_une_autre_casse_est_canonisee(self):
        """Une différence de casse ne doit pas coûter une valeur juste — mais
        le candidat porte le nom canonique, pas celui rendu par le modèle,
        sans quoi l'orchestrateur ne retrouverait pas l'appariement."""
        resultat, _ = self._precompleter([_valeur("DPE_Tertiaire")])
        self.assertEqual(
            resultat["candidats"]["Année de construction"][0]["source"], "dpe_tertiaire")

    def test_deux_sources_en_desaccord_donnent_deux_candidats(self):
        """Ce que `verify_values` seul rejetterait comme une contradiction : ici
        c'est le désaccord qu'on veut capturer pour l'arbitrer."""
        resultat, _ = self._precompleter([
            _valeur("dpe_tertiaire", valeur="1945"),
            _valeur("bdnb", valeur="1974"),
        ])
        candidats = resultat["candidats"]["Année de construction"]
        self.assertEqual({c["valeur"] for c in candidats}, {"1945", "1974"})


class SelectionPlafondTests(SimpleTestCase):
    @override_settings(**ACTIVE)
    def test_au_dela_du_plafond_tous_les_champs_passent(self):
        """Le code rendait une liste vide là où son commentaire annonçait
        l'inverse : le bâtiment devenait muet pour la faute du modèle. La
        sélection n'est qu'un filtre d'économie — la justesse est tenue en aval
        par la chaîne de vérification, qui s'applique de la même façon."""
        catalog.invalidate()
        champs = [{"name": f"Champ {i}", "type": "str", "help": ""}
                  for i in range(prefill.SELECTION_MAX + 10)]
        noms = [c["name"] for c in champs]
        client, _ = _client([CATALOGUE, _completion(json.dumps({"champs": noms}))])
        retenus, _ = prefill.selectionner(client, "fiche", champs)
        catalog.invalidate()
        self.assertEqual(retenus, noms)


# ----------------------------------------------------------------------
# 7. La clé BAN porte sa qualité (lot A2)
# ----------------------------------------------------------------------

class QualiteDeLaCleBanTests(SimpleTestCase):
    """Une jointure exacte sur une clé approximative n'est pas une preuve
    haute. La phase B écarte ou signale un géocodage faible avant d'écrire une
    coordonnée ; il n'y a aucune raison que la même clé devienne une certitude
    deux appels plus loin."""

    def test_plafonner(self):
        self.assertEqual(matching.plafonner(matching.HAUTE, matching.BASSE), matching.BASSE)
        self.assertEqual(matching.plafonner(matching.MOYENNE, matching.HAUTE), matching.MOYENNE)
        self.assertEqual(matching.plafonner(matching.HAUTE, None), matching.HAUTE)

    def test_cle_de_fiabilite_haute_vaut_un_score_parfait(self):
        fiabilite, score, motif = matching.fiabilite_par_cle_ban(matching.HAUTE, 0.93)
        self.assertEqual(fiabilite, matching.HAUTE)
        self.assertEqual(score, 1.0)
        self.assertIsNone(motif)

    def test_sans_information_sur_la_cle_on_ne_plafonne_pas(self):
        """L'appelant qui ne dit rien de la provenance de la clé n'a pas à
        voir son appariement dégradé : c'est le cas des appels directs."""
        self.assertEqual(matching.fiabilite_par_cle_ban()[0], matching.HAUTE)

    def test_cle_moyenne_degrade_et_rend_le_score_du_maillon_faible(self):
        fiabilite, score, motif = matching.fiabilite_par_cle_ban(matching.MOYENNE, 0.62)
        self.assertEqual(fiabilite, matching.MOYENNE)
        self.assertEqual(score, 0.62)
        self.assertIn("géocodage", motif)

    def test_dpe_joint_sur_une_cle_moyenne_nest_pas_ecrivable(self):
        appariement = matching.apparier_dpe(
            AppariementDpeTests.DPE, cle_ban="75102_8493_00010",
            fiabilite_cle=matching.MOYENNE, score_cle=0.62,
            **AppariementDpeTests.CONTEXTE,
        )
        self.assertEqual(appariement.methode, matching.METHODE_CLE_BAN)
        self.assertEqual(appariement.fiabilite, matching.MOYENNE)
        self.assertEqual(appariement.score, 0.62)
        self.assertFalse(appariement.ecrivable)


# ----------------------------------------------------------------------
# 8. Ce que l'orchestrateur décide sans toucher la base (lots A1, A3, A4)
# ----------------------------------------------------------------------

def _compteurs():
    return {"sans_desaccord": 0, "arbitrages": 0, "indecidables": 0,
            "concordances_a_mailles_differentes": 0, "propositions": 0,
            "candidats_sans_appariement": 0}


class TrancherTests(SimpleTestCase):
    def _rapport(self):
        from .orchestrator import Rapport

        return Rapport()

    def test_candidat_sans_appariement_nest_pas_ecrit_mais_est_consigne(self):
        from .orchestrator import _trancher

        compteurs = _compteurs()
        rapport = self._rapport()
        candidats = [{"source": "?", "valeur": "1945", "citation": "annee : 1945",
                      "appariement": None}]
        retenu, voie = _trancher(None, 1, "Année de construction", None, candidats,
                                 compteurs, rapport)
        self.assertIsNone(retenu)
        self.assertIsNone(voie)
        self.assertEqual(compteurs["candidats_sans_appariement"], 1)
        self.assertEqual(rapport.rejets_total, 1)
        self.assertIn("non reconnue", rapport.rejets[0]["motif"])

    def test_candidat_de_fiabilite_moyenne_est_propose(self):
        """La moitié manquante du contrat : l'interface annonce depuis le début
        que « les moyens sont proposés », et rien ne les collectait."""
        from .orchestrator import _trancher

        rapport = self._rapport()
        compteurs = _compteurs()
        candidats = [{"source": "bdnb", "valeur": "1974", "citation": "annee : 1974",
                      "libelle_source": "annee_construction",
                      "appariement": matching.Appariement(
                          "bdnb", methode=matching.METHODE_GEOCODAGE,
                          fiabilite=matching.MOYENNE, maille=matching.MAILLE_GROUPE)}]
        retenu, _ = _trancher(None, 7, "Année de construction", None, candidats,
                              compteurs, rapport)
        self.assertIsNone(retenu)
        self.assertEqual(compteurs["propositions"], 1)
        proposition = rapport.propositions[0]
        self.assertEqual(proposition["bat_id"], 7)
        self.assertEqual(proposition["valeur"], "1974")
        self.assertEqual(proposition["maille"], matching.MAILLE_GROUPE)
        self.assertEqual(proposition["citation"], "annee : 1974")
        self.assertEqual(rapport.rejets_total, 0)

    def test_candidat_unique_et_haut_est_retenu_sans_appel(self):
        """Aucun client n'est fourni : si l'implémentation appelait le modèle
        pour un candidat unique, ce test lèverait."""
        from .orchestrator import _trancher

        candidats = [{"source": "dpe_tertiaire", "valeur": "1945",
                      "appariement": matching.Appariement(
                          "dpe_tertiaire", methode=matching.METHODE_CLE_BAN,
                          fiabilite=matching.HAUTE)}]
        compteurs = _compteurs()
        rapport = self._rapport()
        retenu, voie = _trancher(None, 1, "x", None, candidats, compteurs, rapport)
        self.assertEqual(retenu["valeur"], "1945")
        self.assertEqual(voie, prov.VOIE_INTERPRETATION)
        self.assertEqual(compteurs["sans_desaccord"], 1)
        self.assertEqual(rapport.propositions_total, 0)


class RapportSortiesTests(SimpleTestCase):
    """Trois sorties, et non une seule : écrit, proposé, rejeté. Les deux
    dernières étaient calculées puis jetées, si bien qu'un parcours ayant
    trouvé quarante valeurs toutes écartées se lisait comme un parcours qui
    n'avait rien trouvé."""

    def _rapport(self):
        from .orchestrator import Rapport

        return Rapport()

    def test_le_detail_est_borne_mais_le_total_reste_exact(self):
        from .orchestrator import MAX_DETAIL

        rapport = self._rapport()
        for i in range(MAX_DETAIL + 25):
            rapport.proposer({"champ": "Surface utile", "source": "dpe_tertiaire",
                              "fiabilite": "moyenne", "motif": "m", "valeur": str(i)})
        self.assertEqual(rapport.propositions_total, MAX_DETAIL + 25)
        self.assertEqual(len(rapport.as_dict()["propositions"]["detail"]), MAX_DETAIL)
        self.assertEqual(rapport.as_dict()["propositions"]["total"], MAX_DETAIL + 25)

    def test_agregation_par_champ_et_par_source(self):
        """La seule relecture praticable sur un parc entier : une règle à juger,
        pas 280 cas à reprendre."""
        from .orchestrator import MAX_EXEMPLES

        rapport = self._rapport()
        for i in range(12):
            rapport.proposer({"champ": "Surface utile", "source": "dpe_tertiaire",
                              "fiabilite": "moyenne", "maille": "batiment",
                              "motif": "appariement de fiabilité moyenne",
                              "valeur": str(100 + i), "bat_id": i,
                              "libelle_source": "surface_utile", "citation": "c"})
        rapport.proposer({"champ": "Année de construction", "source": "bdnb",
                          "fiabilite": "moyenne", "maille": "groupe",
                          "motif": "appariement de fiabilité moyenne", "valeur": "1974"})

        par_champ = rapport.as_dict()["propositions"]["par_champ"]
        self.assertEqual(par_champ[0]["champ"], "Surface utile")
        self.assertEqual(par_champ[0]["nombre"], 12)
        self.assertEqual(len(par_champ[0]["exemples"]), MAX_EXEMPLES)
        self.assertEqual(par_champ[1]["nombre"], 1)

    def test_les_rejets_sont_comptes_par_motif(self):
        rapport = self._rapport()
        rapport.rejeter({"champ": "a", "motif": "citation introuvable dans le document"})
        rapport.rejeter({"champ": "b", "motif": "citation introuvable dans le document"})
        rapport.rejeter({"champ": "c", "motif": "valeur déduite et non lue explicitement"})
        par_motif = rapport.as_dict()["rejets"]["par_motif"]
        self.assertEqual(par_motif["citation introuvable dans le document"], 2)
        self.assertEqual(par_motif["valeur déduite et non lue explicitement"], 1)


class ChampsSoumisTests(SimpleTestCase):
    """`collect_fields` rend les 372 inputs de toutes les méthodes ; la table
    du groupe n'en porte qu'une part. Soumettre les autres, c'est payer une
    extraction pour un refus certain — et mettre en concurrence trois
    « Surface… » de trois méthodes."""

    CHAMPS = [{"name": "Commune", "type": "str"},
              {"name": "Surface utile", "type": "float"}]

    def test_un_champ_absent_de_la_table_nest_pas_soumis(self):
        from .orchestrator import _filtrer_champs

        retenus = _filtrer_champs(self.CHAMPS, {simplify("Commune")})
        self.assertEqual([c["name"] for c in retenus], ["Commune"])

    def test_les_colonnes_reservees_ne_sont_jamais_soumises(self):
        from .orchestrator import COLONNES_RESERVEES, _filtrer_champs

        for colonne in COLONNES_RESERVEES:
            self.assertEqual(_filtrer_champs([{"name": colonne}], {colonne}), [],
                             f"{colonne} est projetée par la transversalité")


class PorteDEntreeDeLaPhaseDTests(SimpleTestCase):
    """Aucune valeur ne peut être écrite depuis un appariement qui n'atteint
    pas la fiabilité haute. Un bâtiment dont aucune source ne l'atteint
    coûtait pourtant une porte de cohérence, une sélection et N paquets — le
    filtre existait, mais après la dépense."""

    def _appeler(self, appariements):
        from .orchestrator import Rapport, _precompleter_batiment

        compteurs = {**_compteurs(), "sans_source_ecrivable": 0, "typologie_fermee": 0}
        # `client` et `garde` sont `None` : si l'implémentation allait au-delà
        # de la porte, le test lèverait au lieu de passer silencieusement.
        _precompleter_batiment(
            None, 1,
            {"donnees": {"bdnb": {"annee_construction": 1974}}, "appariements": appariements},
            {"colonne_typologie": None}, {}, CHAMPS_PREFILL, {}, None, Rapport(), compteurs,
        )
        return compteurs

    def test_aucune_source_ecrivable_nappelle_rien(self):
        compteurs = self._appeler({"bdnb": matching.Appariement(
            "bdnb", methode=matching.METHODE_GEOCODAGE, fiabilite=matching.MOYENNE)})
        self.assertEqual(compteurs["sans_source_ecrivable"], 1)

    @override_settings(ALBERT_ENABLED=False)
    def test_une_source_haute_ouvre_la_porte(self):
        """Le pendant, et il compte autant : la porte ne doit pas fermer sur un
        bâtiment traitable. Le traitement va donc jusqu'à vouloir appeler
        Albert — ici coupé, d'où `AlbertDisabled`, et aucun appel réseau."""
        from ..albert import AlbertDisabled

        with self.assertRaises(AlbertDisabled):
            self._appeler({"bdnb": matching.Appariement(
                "bdnb", methode=matching.METHODE_CLE_BAN, fiabilite=matching.HAUTE)})


class BudgetTests(SimpleTestCase):
    """Un parcours qui s'arrête au milieu faute de budget a dépensé sans rien
    livrer. On refuse un budget explicitement épuisé — et on n'invente aucune
    estimation du coût à venir, qui dépend de fiches qu'on ne connaît qu'en
    les traitant."""

    class _Client:
        def __init__(self, reponse):
            self._reponse = reponse

        def whoami(self):
            if isinstance(self._reponse, Exception):
                raise self._reponse
            return self._reponse

    def _rapport(self):
        from .orchestrator import Rapport

        return Rapport()

    def test_budget_epuise_refuse(self):
        from .orchestrator import _budget_disponible

        rapport = self._rapport()
        self.assertFalse(_budget_disponible(self._Client({"budget": 0}), rapport))
        self.assertIn("budget", rapport.messages[0].lower())

    def test_budget_disponible_est_rapporte(self):
        from .orchestrator import _budget_disponible

        rapport = self._rapport()
        self.assertTrue(_budget_disponible(self._Client({"budget": 12.5}), rapport))
        self.assertIn("12.5", rapport.messages[0])

    def test_budget_illisible_ne_bloque_pas(self):
        """`/v1/me` est un diagnostic, pas un verrou : une clé sans droit de
        lecture sur son budget ne doit pas empêcher un parcours."""
        from ..albert import AlbertError
        from .orchestrator import _budget_disponible

        rapport = self._rapport()
        self.assertTrue(_budget_disponible(self._Client(AlbertError("403")), rapport))
        self.assertEqual(rapport.messages, [])

    def test_erreurs_fatales_arretent_le_parcours(self):
        """Un budget épuisé ou une clé invalide ne viennent pas du bâtiment
        traité : les retenter cinq fois ne rattrape rien."""
        from ..albert import AlbertBudgetExceeded, AlbertRateLimited
        from .orchestrator import ERREURS_FATALES

        self.assertTrue(isinstance(AlbertBudgetExceeded(), ERREURS_FATALES))
        self.assertFalse(isinstance(AlbertRateLimited(), ERREURS_FATALES))


@override_settings(**ACTIVE)
class TypologieHorsSchemaTests(SimpleTestCase):
    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    def test_hors_schema_rend_indeterminee_sans_faire_tomber_la_phase(self):
        """`arbitrer` le faisait déjà, `verifier_typologie` non : un hors-schéma
        sur une porte de cohérence remontait jusqu'à l'orchestrateur et
        arrêtait la pré-complétion pour tout le parc restant."""
        hors_schema = _completion(json.dumps({"coherence": "peut-etre", "motif": "x"}))
        client, _ = _client([CATALOGUE, hors_schema, hors_schema])
        verdict, usage = judging.verifier_typologie(
            client, "Bureau",
            [{"source": "bdnb", "champ": "type_batiment_groupe", "valeur": "Commerce"}],
        )
        self.assertEqual(verdict["coherence"], judging.INDETERMINEE)
        self.assertIn("hors schéma", verdict["motif"])
        self.assertIsNone(usage)


class OrigineDeSaisieTests(SimpleTestCase):
    """Ce qu'une porte de saisie peut déclarer, et ce qu'elle ne peut pas.

    `value_set` reçoit l'origine dans un corps de requête : c'est un appelant
    qui l'affirme, pas le serveur qui la constate. Le filtre est donc la seule
    chose qui empêche une étiquette de circuler sans contrôle.
    """

    def test_les_quatre_origines_declarables_passent(self):
        for declaree in ("manuelle", "document", "cartographie", "import"):
            with self.subTest(origine=declaree):
                self.assertEqual(prov.origine_de_saisie(declaree), declaree)

    def test_enrichissement_est_refuse_et_ramene_a_manuelle(self):
        """Le cas qui compte. Accepter « enrichissement » ici permettrait
        d'étiqueter une saisie humaine comme rafraîchissable : le parcours
        suivant l'écraserait, puisque `peut_ecraser` ne protège que ce qui
        n'est pas d'origine enrichissement."""
        self.assertEqual(
            prov.origine_de_saisie(prov.ORIGINE_ENRICHISSEMENT), prov.ORIGINE_MANUELLE)

    def test_les_origines_projetees_sont_refusees(self):
        for projetee in (prov.ORIGINE_BILAN_THERMIQUE, prov.ORIGINE_PERFORMANCE_REELLE):
            with self.subTest(origine=projetee):
                self.assertEqual(prov.origine_de_saisie(projetee), prov.ORIGINE_MANUELLE)

    def test_absente_inconnue_ou_vide_retombe_sur_manuelle(self):
        """Le formulaire ne déclare rien : c'est le cas le plus fréquent, et
        « manuelle » est l'étiquette la plus protectrice."""
        for declaree in (None, "", "   ", "machin", 42):
            with self.subTest(origine=declaree):
                self.assertEqual(prov.origine_de_saisie(declaree), prov.ORIGINE_MANUELLE)

    def test_la_casse_et_les_espaces_ne_font_pas_echouer_la_declaration(self):
        self.assertEqual(prov.origine_de_saisie("  Document "), prov.ORIGINE_DOCUMENT)

    def test_un_defaut_explicite_est_respecte(self):
        """Un appelant peut imposer son propre repli — l'import, par exemple,
        ne retombe pas sur « manuelle » mais sur sa propre origine."""
        self.assertEqual(
            prov.origine_de_saisie("inconnue", prov.ORIGINE_IMPORT), prov.ORIGINE_IMPORT)


class EntreeDeSaisieTests(SimpleTestCase):
    def test_la_voie_est_deduite_de_lorigine_et_non_declaree(self):
        """Une lecture de document est une interprétation ; une saisie n'a pas
        de voie. L'appelant ne choisit pas ce vocabulaire."""
        document = prov.entree_de_saisie("document")
        self.assertEqual(document["voie"], prov.VOIE_INTERPRETATION)
        self.assertIsNone(prov.entree_de_saisie("manuelle")["voie"])
        self.assertIsNone(prov.entree_de_saisie("cartographie")["voie"])

    def test_les_champs_vides_ne_sont_pas_enregistres_comme_des_chaines_vides(self):
        """Une citation vide n'est pas une citation : la rendre `None` est ce
        qui permet au formulaire de ne rien afficher plutôt qu'un cadre vide."""
        entree = prov.entree_de_saisie("manuelle", source="  ", citation="", libelle_source=None)
        self.assertIsNone(entree["source"])
        self.assertIsNone(entree["citation"])
        self.assertIsNone(entree["libelle_source"])

    def test_la_citation_et_le_libelle_sont_conserves_tels_quels(self):
        entree = prov.entree_de_saisie(
            "document", source="fiche.pdf",
            libelle_source="Surface de plancher", citation="Surface de plancher : 1 240 m²",
            page=3)
        self.assertEqual(entree["origine"], prov.ORIGINE_DOCUMENT)
        self.assertEqual(entree["source"], "fiche.pdf")
        self.assertEqual(entree["libelle_source"], "Surface de plancher")
        self.assertEqual(entree["citation"], "Surface de plancher : 1 240 m²")
        self.assertEqual(entree["page"], 3)

    def test_une_page_illisible_vaut_mieux_absente_quinventee(self):
        """La page sert à retrouver un fragment dans un document ; un numéro
        faux envoie le relecteur au mauvais endroit, ce qui est pire que pas
        de numéro du tout."""
        for brut in (None, "", "page 3", 0, -2, 3.7, True):
            with self.subTest(page=brut):
                self.assertIsNone(prov.numero_de_page(brut))
        self.assertEqual(prov.numero_de_page("4"), 4)
        self.assertEqual(prov.numero_de_page(4), 4)
        self.assertEqual(prov.numero_de_page(4.0), 4)


class ProvenanceDesColonnesImporteesTests(SimpleTestCase):
    """Quelles colonnes d'un import reçoivent une provenance.

    `Bats` ne s'instancie pas sans base — son constructeur lit les colonnes du
    groupe. La méthode, elle, ne lit que `inputsnames` : on l'exerce donc sur
    un porteur minimal, qui est exactement ce dont elle a besoin.
    """

    class _Porteur:
        inputsnames = []
        _provenance_des_colonnes = Bats._provenance_des_colonnes

    def _porteur(self, inputsnames):
        porteur = self._Porteur()
        porteur.inputsnames = inputsnames
        return porteur

    def test_le_triplet_didentifiants_ne_porte_pas_de_provenance(self):
        """Le triplet désigne l'enregistrement : ce n'est pas une donnée dont
        on puisse dire d'où elle vient, et les portes de saisie refusent
        d'ailleurs de le modifier."""
        porteur = self._porteur(
            [simplify(nom) for nom in L_identifiants] + [simplify("Commune")])
        colonnes = porteur._provenance_des_colonnes(
            {L_identifiants[0]: "S1", "Commune": "Ivry"},
            prov.entree(prov.ORIGINE_IMPORT))
        self.assertEqual(list(colonnes), [simplify("Commune")])

    def test_une_colonne_inconnue_du_parc_est_ignoree(self):
        """Un en-tête de classeur qui ne correspond à aucun champ ne crée pas
        de donnée — donc pas de provenance non plus."""
        porteur = self._porteur([simplify("Commune")])
        colonnes = porteur._provenance_des_colonnes(
            {"Colonne de travail du bureau d'études": "x"},
            prov.entree(prov.ORIGINE_IMPORT))
        self.assertEqual(colonnes, {})

    def test_chaque_colonne_ecrite_porte_la_meme_entree(self):
        """Un import attribue une seule origine à toute la ligne : le classeur
        et le rang de l'enregistrement sont les mêmes pour tous ses champs."""
        entree = prov.entree(prov.ORIGINE_IMPORT, source="parc.xlsx",
                             citation="enregistrement 12 du classeur")
        porteur = self._porteur([simplify("Commune"), simplify("Surface")])
        colonnes = porteur._provenance_des_colonnes(
            {"Commune": "Ivry", "Surface": 1240}, entree)
        self.assertEqual(set(colonnes), {simplify("Commune"), simplify("Surface")})
        self.assertTrue(all(valeur is entree for valeur in colonnes.values()))


class ColonnesTechniquesTests(SimpleTestCase):
    def test_refusees_par_la_porte_d_ecriture(self):
        from .writeguard import REFUS_TECHNIQUE, WriteGuard

        garde = WriteGuard(1, "bat", colonnes=["id", "batid", "groupids", "commune"],
                           types_par_colonne={}, colonnes_indicateurs=[])
        for colonne in ("id", "batid", "groupids"):
            self.assertEqual(garde.valider(colonne, "3"), (False, None, REFUS_TECHNIQUE))
        self.assertTrue(garde.valider("Commune", "Ivry")[0])


class PagesRnbTests(SimpleTestCase):
    """Le RNB pagine ses réponses : un site ne doit pas perdre des bâtiments."""

    URL = "https://rnb-api.beta.gouv.fr/api/alpha/buildings/address"

    class Cadenceur:
        def __init__(self, reponses):
            self.reponses = list(reponses)
            self.appels = []

        def get_json(self, url, params=None):
            self.appels.append((url, params))
            return self.reponses.pop(0)

    def batiments(self, *reponses):
        from . import sources
        self.cadenceur = self.Cadenceur(reponses)
        return sources.rnb_batiments("1 rue X", "Ivry", cadenceur=self.cadenceur)

    def test_toutes_les_pages_sont_lues(self):
        suite = f"{self.URL}/?cursor=2&q=x"
        batiments, methode, erreur = self.batiments(
            ({"results": [{"rnb_id": "A"}], "next": suite}, None),
            ({"results": [{"rnb_id": "B"}], "next": None}, None),
        )
        self.assertEqual([b["rnb_id"] for b in batiments], ["A", "B"])
        self.assertEqual((methode, erreur), ("adresse", None))
        self.assertEqual(self.cadenceur.appels[1], (suite, None))

    def test_page_en_panne_ne_rend_pas_une_liste_partielle(self):
        batiments, methode, erreur = self.batiments(
            ({"results": [{"rnb_id": "A"}], "next": f"{self.URL}/?cursor=2"}, None),
            (None, "RESEAU"),
        )
        self.assertEqual((batiments, methode, erreur), ([], None, "RESEAU"))

    def test_page_suivante_sur_un_autre_hote_refusee(self):
        batiments, _, erreur = self.batiments(
            ({"results": [{"rnb_id": "A"}], "next": "https://ailleurs.example/p2"}, None),
        )
        self.assertEqual(batiments, [])
        self.assertIsNotNone(erreur)
        self.assertEqual(len(self.cadenceur.appels), 1)


class SitesADecouperTests(SimpleTestCase):
    """Relancer la découverte RNB ne doit pas multiplier les bâtiments."""

    @staticmethod
    def _inventaire(*lignes):
        return {
            "lignes": [{"id": i, "idsite": s, "idbatiment": b} for i, (s, b) in enumerate(lignes)],
            "colonne_site": "idsite",
            "colonne_batiment": "idbatiment",
        }

    def _decouper(self, *lignes):
        from .orchestrator import _sites_a_decouper
        retenues, deja = _sites_a_decouper(self._inventaire(*lignes))
        return [ligne["idsite"] for ligne in retenues], deja

    def test_site_sans_batiment_retenu(self):
        self.assertEqual(self._decouper(("S1", ""), ("S2", None)), (["S1", "S2"], 0))

    def test_identifiant_provisoire_retenu(self):
        self.assertEqual(self._decouper(("S1", "S1")), (["S1"], 0))

    def test_site_deja_rattache_au_rnb_ignore(self):
        self.assertEqual(self._decouper(("S1", "PG46YY6YWCX8")), ([], 1))

    def test_site_a_plusieurs_lignes_ignore(self):
        self.assertEqual(self._decouper(("S1", "B1"), ("S1", "B2")), ([], 1))

    def test_lignes_sans_site_traitees_separement(self):
        self.assertEqual(self._decouper(("", ""), ("", "")), (["", ""], 0))


# ----------------------------------------------------------------------
# Ce que ces tests ne couvrent pas
# ----------------------------------------------------------------------
#
# `orchestrator.executer`, `WriteGuard.pour_groupe`, `provenance.lire/ecrire`
# et `sources.*` touchent la base ou le réseau. Ils demandent un environnement
# backend complet, et c'est `manage.py test` qui les exercera — ou le premier
# parcours sur un groupe de quelques bâtiments, lancé avec `avec_prefill=False`
# pour mesurer les appariements avant de dépenser du budget d'inférence.
#
# Le cadencement est couvert ci-dessus par un transport et une horloge
# simulés : aucun test n'attend réellement. Ce qu'ils ne disent pas, c'est si
# les cadences nominales sont les bonnes — elles ne sont pas mesurées, et seul
# un parcours réel le dira. C'est pourquoi le rapport porte désormais le temps
# d'attente et le décompte des refus : ce sont eux qui permettront de les
# régler.
