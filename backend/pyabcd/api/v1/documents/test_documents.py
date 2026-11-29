"""
Tests du socle d'extraction documentaire — sans base, sans réseau.

Lancés par `manage.py test pyabcd.api.v1.documents`. Ce sont des
`SimpleTestCase` : Django ne crée aucune base. Ce qui touche la base y est
remplacé par une doublure ; `fields.collect_fields`, lui, n'est testé que par
l'usage.

Deux familles, et la première est celle qui protège le plus :

1. **La chaîne de vérification** (`extraction`) — ce qui est écarté, et
   surtout ce qui ne doit pas l'être. Le test décisif est
   `test_valeur_prise_ailleurs_dans_le_document` : une valeur réellement
   présente dans le document mais dont la citation vient d'un autre endroit.
   C'est le cas que le chemin Mistral laisse passer aujourd'hui, et le seul
   que ni le schéma ni le prompt ne peuvent attraper.

2. **Le découpage** (`splitting`) — et l'exigence qu'un découpage non vérifié
   ne soit jamais appliqué. Un faux découpage attribue les valeurs d'un
   bâtiment à un autre : pire qu'une absence de découpage, parce qu'il ne se
   voit pas.

Le transport Albert est remplacé par une fausse `requests.Session`, redéfinie
ici plutôt qu'importée de `albert/test_albert.py` : un test ne doit pas
dépendre du module de test d'un autre paquet.
"""

import json
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from ..albert import catalog
from ..albert.client import AlbertClient
from . import splitting
from .chunked_upload import ChunkedUpload
from .extraction import _verify_triplets, _verify_values
from .fields import admin_kind_id, help_text, prompt_catalogue, strip_html, type_instruction
from .matching import fuzzy_resolve_building, resolve_building

ACTIVE = dict(ALBERT_ENABLED=True, ALBERT_API_KEY="cle-de-test", ALBERT_MAX_RETRIES=0)


# ----------------------------------------------------------------------
# Doublures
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


CATALOGUE = FakeResponse(
    200,
    {
        "object": "list",
        "data": [
            {"id": "grand", "type": "text-generation", "aliases": [], "max_context_length": 128000},
        ],
    },
)


def _completion(contenu):
    return FakeResponse(
        200,
        {
            "id": "cmpl-1",
            "model": "grand",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": contenu}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "cost": 0.0001},
        },
    )


def _client(responses):
    session = FakeSession(responses)
    return AlbertClient(session=session), session


# ----------------------------------------------------------------------
# 1. Chaîne de vérification des valeurs
# ----------------------------------------------------------------------

CHAMPS = [
    {"name": "Commune", "type": "str"},
    {"name": "Surface utile", "type": "float"},
    {"name": "Toiture", "type": "Terrasse\\Pente\\Mixte"},
    {"name": "Annee de construction", "type": "float"},
]

DOCUMENT = (
    "--- page 1 ---\n"
    "FICHE BATIMENT\n"
    "Commune : PARIS\n"
    "Surface utile : 1 234,5 m2\n"
    "--- page 2 ---\n"
    "Annexe\n"
    "Annee de construction : 1972\n"
    "Toiture : Terrasse\n"
    "Surface de la parcelle : 4 500 m2\n"
)


def _record(champ, valeur, citation, page=1, certitude="explicite", libelle=None):
    """Enregistrement d'extraction. `libelle` vaut par défaut le début de la
    citation, ce qui est le cas normal : le libellé source précède sa valeur."""
    if libelle is None:
        libelle = citation.split(":")[0].strip() or citation[:20]
    return {
        "champ": champ,
        "valeur": valeur,
        "libelle_source": libelle,
        "citation": citation,
        "page": page,
        "certitude": certitude,
    }


class VerifyValuesTests(SimpleTestCase):
    def test_chemin_normal(self):
        retenues, provenance, ecartees = _verify_values(
            [_record("Commune", "PARIS", "Commune : PARIS")], DOCUMENT, CHAMPS
        )
        self.assertEqual(retenues, {"Commune": "PARIS"})
        self.assertEqual(provenance["Commune"]["page"], 1)
        self.assertEqual(ecartees, [])

    def test_nom_de_champ_inconnu(self):
        retenues, _, ecartees = _verify_values(
            [_record("Champ Inventé", "x", "FICHE BATIMENT")], DOCUMENT, CHAMPS
        )
        self.assertEqual(retenues, {})
        self.assertIn("inconnu", ecartees[0]["reason"])

    def test_nom_de_champ_a_la_casse_pres_est_accepte(self):
        """Un modèle qui écrit « commune » au lieu de « Commune » ne doit pas
        faire perdre une valeur juste : simplify() normalise les deux côtés."""
        retenues, _, _ = _verify_values(
            [_record("commune", "PARIS", "Commune : PARIS")], DOCUMENT, CHAMPS
        )
        self.assertEqual(retenues, {"Commune": "PARIS"})

    def test_valeur_auto_declaree_deduite_est_ecartee(self):
        retenues, _, ecartees = _verify_values(
            [_record("Commune", "PARIS", "Commune : PARIS", certitude="deduite")], DOCUMENT, CHAMPS
        )
        self.assertEqual(retenues, {})
        self.assertIn("déduite", ecartees[0]["reason"])

    def test_citation_introuvable(self):
        retenues, _, ecartees = _verify_values(
            [_record("Commune", "LYON", "Commune : LYON")], DOCUMENT, CHAMPS
        )
        self.assertEqual(retenues, {})
        self.assertIn("citation introuvable", ecartees[0]["reason"])

    def test_libelle_source_absent_de_la_citation(self):
        """Le libellé montré à l'utilisateur doit être celui du document.

        C'est cet affichage qui lui permet de repérer un mauvais
        rattachement : un libellé reconstitué par le modèle le priverait du
        seul indice dont il dispose.
        """
        retenues, _, ecartees = _verify_values(
            [_record("Commune", "PARIS", "Commune : PARIS", libelle="Ville de rattachement")],
            DOCUMENT,
            CHAMPS,
        )
        self.assertEqual(retenues, {})
        self.assertIn("libellé source", ecartees[0]["reason"])

    def test_libelle_source_est_rendu_dans_la_provenance(self):
        _, provenance, _ = _verify_values(
            [_record("Commune", "PARIS", "Commune : PARIS")], DOCUMENT, CHAMPS
        )
        self.assertEqual(provenance["Commune"]["libelle_source"], "Commune")

    def test_valeur_prise_ailleurs_dans_le_document(self):
        """Le contrôle qui ferme le trou du chemin Mistral.

        « 4500 » existe bien dans le document — c'est la surface de la
        PARCELLE, page 2 — et la citation fournie existe aussi. Mais la valeur
        ne se lit pas DANS sa citation : elle est donc rejetée, là où un
        contrôle portant sur le document entier l'aurait acceptée.
        """
        retenues, _, ecartees = _verify_values(
            [_record("Surface utile", "4500", "Surface utile : 1 234,5 m2")], DOCUMENT, CHAMPS
        )
        self.assertEqual(retenues, {})
        self.assertIn("ne figure pas", ecartees[0]["reason"])

    def test_nombre_a_separateurs_francais_dans_sa_citation(self):
        """« 1234.5 » et « 1 234,5 » sont le même nombre : la valeur est retenue."""
        retenues, _, ecartees = _verify_values(
            [_record("Surface utile", "1234.5", "Surface utile : 1 234,5 m2")], DOCUMENT, CHAMPS
        )
        self.assertEqual(retenues, {"Surface utile": "1234.5"})
        self.assertEqual(ecartees, [])

    def test_liste_fermee_respectee(self):
        retenues, _, _ = _verify_values(
            [_record("Toiture", "Terrasse", "Toiture : Terrasse", page=2)], DOCUMENT, CHAMPS
        )
        self.assertEqual(retenues, {"Toiture": "Terrasse"})

    def test_liste_fermee_hors_options(self):
        retenues, _, ecartees = _verify_values(
            [_record("Toiture", "Zinc", "Toiture : Terrasse", page=2)], DOCUMENT, CHAMPS
        )
        self.assertEqual(retenues, {})
        self.assertIn("liste fermée", ecartees[0]["reason"])

    def test_valeurs_concurrentes_la_premiere_est_retenue(self):
        retenues, _, ecartees = _verify_values(
            [
                _record("Commune", "PARIS", "Commune : PARIS"),
                _record("Commune", "FICHE", "FICHE BATIMENT"),
            ],
            DOCUMENT,
            CHAMPS,
        )
        self.assertEqual(retenues, {"Commune": "PARIS"})
        self.assertIn("valeur concurrente", ecartees[0]["reason"])

    def test_valeur_vide_est_ignoree_sans_etre_signalee(self):
        retenues, _, ecartees = _verify_values(
            [_record("Commune", "", "Commune : PARIS")], DOCUMENT, CHAMPS
        )
        self.assertEqual(retenues, {})
        self.assertEqual(ecartees, [])


class VerifyValuesDansUnTableauTests(SimpleTestCase):
    """Un classeur converti : libellé et valeur sont dans deux cellules."""

    CHAMPS = [
        {"name": "Surface", "type": "float"},
        {"name": "Année", "type": "float"},
        {"name": "Nature des murs", "type": "Murs béton, Maçonnerie/Ossature légère"},
        {"name": "Travaux", "type": "<15 ans/>15 ans"},
    ]
    SOURCE = (
        "--- page 1 (feuille « Fiche ») ---\n<table>\n"
        '<tr><td colspan="2">Surface SDP</td><td></td><td>335,5</td></tr>\n'
        "<tr><td>Murs</td><td>Béton banché</td></tr>\n"
        "<tr><td>Etanchéité</td><td>&lt;15 ans</td></tr>\n"
        "<tr><td>Année</td><td></td></tr>\n"
        "<tr><td>Niveaux</td><td>1939</td></tr>\n"
        "</table>"
    )

    def _verifier(self, *records):
        return _verify_values(list(records), self.SOURCE, self.CHAMPS)

    def test_citation_sans_balises_a_cheval_sur_deux_cellules(self):
        retenues, provenance, ecartees = self._verifier(
            _record("Surface", "335.5", "Surface SDP : 335,5", libelle="Surface SDP")
        )
        self.assertEqual(ecartees, [])
        self.assertEqual(retenues, {"Surface": "335.5"})
        self.assertEqual(provenance["Surface"]["citation"], "Surface SDP : 335,5")

    def test_citation_avec_balises(self):
        retenues, provenance, _ = self._verifier(
            _record("Surface", "335.5", "<td>Surface SDP</td><td>335,5</td>", libelle="Surface SDP")
        )
        self.assertEqual(retenues, {"Surface": "335.5"})
        self.assertNotIn("<td>", provenance["Surface"]["citation"])

    def test_option_de_liste_etablie_par_le_passage(self):
        retenues, _, ecartees = self._verifier(
            _record("Nature des murs", "Murs béton, Maçonnerie", "Murs Béton banché", libelle="Murs")
        )
        self.assertEqual(ecartees, [])
        self.assertEqual(retenues, {"Nature des murs": "Murs béton, Maçonnerie"})

    def test_chevron_dune_valeur_nest_pas_une_balise(self):
        retenues, _, _ = self._verifier(
            _record("Travaux", "<15 ans", "Etanchéité <15 ans", libelle="Etanchéité")
        )
        self.assertEqual(retenues, {"Travaux": "<15 ans"})

    def test_mot_absent_du_document_reste_rejete(self):
        retenues, _, ecartees = self._verifier(
            _record("Nature des murs", "Ossature légère", "Murs Ossature bois", libelle="Murs")
        )
        self.assertEqual(retenues, {})
        self.assertIn("citation introuvable", ecartees[0]["reason"])

    def test_libelle_vide_ne_prend_pas_la_valeur_de_la_ligne_suivante(self):
        retenues, _, ecartees = self._verifier(
            _record("Année", "1939", "Année Niveaux 1939", libelle="Année")
        )
        self.assertEqual(retenues, {})
        self.assertIn("citation introuvable", ecartees[0]["reason"])

    def test_attribut_html_nest_pas_une_valeur(self):
        retenues, _, ecartees = self._verifier(
            _record("Surface", "2", '<td colspan="2">Surface SDP</td>', libelle="Surface SDP")
        )
        self.assertEqual(retenues, {})
        self.assertIn("ne figure pas", ecartees[0]["reason"])


class FakeGroup:
    """Parc réduit à ce que lit le rattachement."""

    CHAMPS = {
        "id site": "Id_Site", "id batiment": "Id_Batiment", "id section": "Id_Section",
        "nom établissement": "Nom établissement", "adresse": "Adresse", "commune": "Commune",
    }

    def __init__(self, batiments):
        self.batiments = batiments

    def get_bats_id(self, offset, limit, mainFilter, subFilter):
        return [id_ for id_, bat in self.batiments.items()
                if all(self._retenu(bat, f) for f in mainFilter)][offset:offset + limit]

    def _retenu(self, bat, filtre):
        lu = bat.get(self.CHAMPS[filtre["filter_name"].lower()], "")
        cherche = filtre["filter_value"][0]
        if filtre["filter_type"] == "exact":
            return lu == cherche
        return cherche.lower() in lu.lower()

    def get_values(self, bats_ids, param_names, prioritize_indicators=False):
        return {"reponse": [[self.batiments[b].get(n, "") for n in param_names] for b in bats_ids]}


class ResolveBuildingTests(SimpleTestCase):
    BATIMENTS = {
        1: {"Id_Site": "S10", "Id_Batiment": "S10B01", "Id_Section": "S10B01",
            "Nom établissement": "Ecole Marat", "Adresse": "1 rue Marat", "Commune": "Ivry"},
        2: {"Id_Site": "S10", "Id_Batiment": "S10B02", "Id_Section": "S10B02",
            "Nom établissement": "Gymnase Marat", "Adresse": "1 rue Marat", "Commune": "Ivry"},
        3: {"Id_Site": "S105", "Id_Batiment": "S105B01", "Id_Section": "S105B01",
            "Nom établissement": "Salle de danse", "Adresse": "2 rue Blanqui", "Commune": "Ivry"},
    }

    def _resoudre(self, values=None, triplets=()):
        with patch("pyabcd.api.v1.documents.matching.admin_names", return_value=["Id_Site"]):
            return resolve_building(FakeGroup(self.BATIMENTS), values or {}, 10, triplets)

    @staticmethod
    def _triplet(site="", batiment="", section=""):
        return {"id_site": site, "id_batiment": batiment, "id_section": section}

    def test_triplet_complet_sans_adresse(self):
        match = self._resoudre(triplets=[self._triplet("S10", "S10B02", "S10B02")])
        self.assertEqual((match["status"], match["bat_id"], match["strategy"]), ("matched", 2, "triplet"))

    def test_identifiant_compare_strictement(self):
        match = self._resoudre(triplets=[self._triplet("S105")])
        self.assertEqual((match["status"], match["bat_id"]), ("matched", 3))

    def test_site_departage_par_le_nom(self):
        match = self._resoudre({"Nom établissement": "Gymnase"}, [self._triplet("S10")])
        self.assertEqual((match["bat_id"], match["strategy"]), (2, "site_nom"))

    def test_site_ambigu_ne_part_pas_sur_un_autre_site(self):
        match = self._resoudre({"Nom établissement": "Salle de danse"}, [self._triplet("S10")])
        self.assertEqual((match["status"], match["candidates_count"]), ("ambiguous", 2))

    def test_nom_seul_sans_commune_ni_adresse(self):
        match = self._resoudre({"Nom établissement": "Salle de danse"})
        self.assertEqual((match["bat_id"], match["strategy"]), (3, "nom"))

    def test_repli_flou_sans_commune(self):
        with patch("pyabcd.api.v1.documents.matching.admin_names", return_value=["Id_Site"]):
            match, _ = fuzzy_resolve_building(
                FakeGroup(self.BATIMENTS), {"Nom établissement": "Sale de danse"}, 10
            )
        self.assertEqual((match["status"], match["bat_id"]), ("fuzzy_match", 3))

    def test_repli_flou_sans_commune_refuse_un_nom_eloigne(self):
        match, motif = fuzzy_resolve_building(
            FakeGroup(self.BATIMENTS), {"Nom établissement": "Piscine municipale"}, 10
        )
        self.assertIsNone(match)
        self.assertIn("trop éloigné", motif)


class VerifyTripletsTests(SimpleTestCase):
    SOURCE = "Code Site : S42\nIdentifiant batiment : B7\n"

    def test_composantes_presentes_conservees(self):
        triplets, rejets = _verify_triplets(
            [{"id_site": "S42", "id_batiment": "B7", "id_section": ""}], self.SOURCE
        )
        self.assertEqual(triplets[0], {"id_site": "S42", "id_batiment": "B7", "id_section": ""})
        self.assertEqual(rejets, [])

    def test_composante_absente_blanchie_et_signalee(self):
        triplets, rejets = _verify_triplets(
            [{"id_site": "S42", "id_batiment": "B7", "id_section": "Z99"}], self.SOURCE
        )
        self.assertEqual(triplets[0]["id_section"], "")
        self.assertEqual(len(rejets), 1)
        self.assertIn("absent du document", rejets[0]["reason"])


# ----------------------------------------------------------------------
# 1 bis. Le sens des champs : l'aide portée au prompt
# ----------------------------------------------------------------------

AIDE_AVEC_ENCADRE = (
    "<ul><li>Donn&eacute;e de la collectivit&eacute;</li></ul>"
    "<div class='encadre'><b>Quel est le nom de l'&eacute;tablissement ?</b><br>"
    "Indiquez le nom officiel ou usuel du b&acirc;timent, tel qu'il appara&icirc;t "
    "dans les documents administratifs.</div>"
)

AIDE_SANS_ENCADRE = (
    "<ul><li>Donn&eacute;e de la collectivit&eacute;</li>"
    "<li>Identifiant complet du b&acirc;timent</li>"
    "<li>Cet identifiant doit &ecirc;tre unique</li></ul>"
)


class HelpTextTests(SimpleTestCase):
    def test_encadre_prime_sur_le_reste_de_laide(self):
        """L'encadré porte l'explication utile : la question et sa réponse.

        Le reste de l'aide est du contexte (« Donnée de la collectivité ») qui
        ne dit pas ce que le champ attend.
        """
        texte = help_text(AIDE_AVEC_ENCADRE)
        self.assertIn("Quel est le nom de l'établissement ?", texte)
        self.assertIn("nom officiel ou usuel", texte)
        self.assertNotIn("Donnée de la collectivité", texte)

    def test_sans_encadre_toute_laide_est_prise(self):
        texte = help_text(AIDE_SANS_ENCADRE)
        self.assertIn("Donnée de la collectivité", texte)
        self.assertIn("Identifiant complet du bâtiment", texte)
        self.assertIn("unique", texte)

    def test_aide_vide(self):
        self.assertEqual(help_text(""), "")
        self.assertEqual(help_text(None), "")

    def test_div_imbrique_dans_lencadre(self):
        """Une expression régulière s'arrêterait au premier `</div>` et
        couperait l'explication en deux : les div sont comptés."""
        aide = "<div class='encadre'>Debut <div><b>milieu</b></div> fin</div><p>hors</p>"
        texte = help_text(aide)
        self.assertIn("Debut", texte)
        self.assertIn("milieu", texte)
        self.assertIn("fin", texte)
        self.assertNotIn("hors", texte)

    def test_classe_entre_guillemets_doubles_et_classes_multiples(self):
        aide = '<div class="important encadre">Explication</div>'
        self.assertEqual(help_text(aide), "Explication")

    def test_classe_qui_nest_pas_un_encadre(self):
        aide = "<div class='fiche-conseil'>Conseil</div>"
        self.assertEqual(help_text(aide), "Conseil", "repli sur l'aide entière")

    def test_encadre_jamais_referme(self):
        aide = "<div class='encadre'>Explication tronquée dans la base"
        self.assertIn("Explication tronquée", help_text(aide))

    def test_puces_preservees(self):
        texte = strip_html("<ul><li>un</li><li>deux</li></ul>")
        self.assertEqual(texte, "- un\n- deux")

    def test_troncature_sur_une_frontiere_de_mot(self):
        aide = "<div class='encadre'>" + ("mot " * 200) + "</div>"
        texte = help_text(aide, max_chars=50)
        self.assertTrue(texte.endswith("[…]"))
        self.assertLessEqual(len(texte), 54)
        self.assertNotIn("mo […]", texte, "coupé au milieu d'un mot")

    def test_max_chars_nul_retire_laide(self):
        self.assertEqual(help_text(AIDE_AVEC_ENCADRE, max_chars=0), "")


class PromptCatalogueTests(SimpleTestCase):
    CHAMPS = [
        {"name": "Nom établissement", "type": "str", "help": AIDE_AVEC_ENCADRE},
        {"name": "Id Site", "type": "str", "help": AIDE_SANS_ENCADRE},
        {"name": "Sans aide", "type": "float", "help": ""},
    ]

    def test_le_sens_du_champ_est_dans_le_catalogue(self):
        catalogue = prompt_catalogue(self.CHAMPS)
        self.assertIn('- "Nom établissement" (type classique : str)', catalogue)
        self.assertIn("Sens du champ : Quel est le nom de l'établissement ?", catalogue)

    def test_champ_sans_aide_na_pas_de_ligne_de_sens(self):
        catalogue = prompt_catalogue([self.CHAMPS[2]])
        self.assertIn('- "Sans aide"', catalogue)
        self.assertNotIn("Sens du champ", catalogue)

    def test_aide_multiligne_aplatie(self):
        catalogue = prompt_catalogue([self.CHAMPS[1]])
        lignes_de_sens = [l for l in catalogue.splitlines() if "Sens du champ" in l]
        self.assertEqual(len(lignes_de_sens), 1, "une aide à puces tient sur une ligne")
        self.assertIn("·", lignes_de_sens[0])

    def test_budget_reduit_laide_avant_de_la_retirer(self):
        """Le catalogue doit tenir dans la fenêtre sans évincer le document.

        L'aide est réduite de moitié tant qu'il le faut, et seulement retirée
        en dernier recours — un sens manquant produit des valeurs fausses, là
        qu'un document tronqué ne produit que des valeurs manquantes.
        """
        long = [{
            "name": "Champ bavard",
            "type": "str",
            "help": "<div class='encadre'>" + ("explication " * 150) + "</div>",
        }]
        complet = prompt_catalogue(long, help_chars=400)
        serre = prompt_catalogue(long, help_chars=400, budget_chars=300)

        self.assertGreater(len(complet), 300)
        self.assertIn("Sens du champ", serre, "l'aide est réduite, pas retirée")
        self.assertLessEqual(len(serre), 300)
        self.assertTrue(serre.rstrip().endswith("[…]"), "troncature signalée")

    def test_budget_intenable_retire_laide_et_garde_les_champs(self):
        minuscule = prompt_catalogue(self.CHAMPS, help_chars=400, budget_chars=80)
        self.assertNotIn("Sens du champ", minuscule)
        self.assertIn('"Id Site"', minuscule, "les champs eux-mêmes ne sont jamais retirés")

    def test_instruction_de_type_pour_une_liste_fermee(self):
        self.assertIn(
            "liste fermée",
            prompt_catalogue([{"name": "Toiture", "type": "Terrasse\\Pente", "help": ""}]),
        )
        self.assertEqual(type_instruction(""), "type classique : str (texte libre)")


class FakeKindTable:
    """Table `kind` réduite à la recherche par nom."""

    def __init__(self, kinds):
        self.kinds = kinds

    def get_rows_where(self, conditions):
        [[colonne, operateur, valeur]] = conditions
        assert (colonne, operateur) == ("name", "=")
        return [{"id": id_, "name": nom} for nom, id_ in self.kinds.items() if nom == valeur]


class AdminKindIdTests(SimpleTestCase):
    def _id_avec(self, kinds):
        with patch("pyabcd.api.v1.documents.fields.database", return_value=FakeKindTable(kinds)):
            return admin_kind_id()

    def test_nom_actuel(self):
        self.assertEqual(self._id_avec({"IDF Canicule": 1, "IDF Administrative": 10}), 10)

    def test_nom_historique(self):
        self.assertEqual(self._id_avec({"Evaluation Administrative": 8}), 8)

    def test_le_nom_actuel_prime(self):
        kinds = {"Evaluation Administrative": 8, "IDF Administrative": 10}
        self.assertEqual(self._id_avec(kinds), 10)

    def test_absent(self):
        self.assertIsNone(self._id_avec({"IDF Canicule": 1}))


class ChunkedUploadTests(SimpleTestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.dossier = dossier.name

    def _depot(self):
        depot = ChunkedUpload("test", 1000)
        depot.chunk_dir = self.dossier
        return depot

    def test_deux_processus_partagent_la_session(self):
        session_id, erreur = self._depot().open_session(2, {"group_id": 5})
        self.assertIsNone(erreur)

        self._depot().store_chunk(session_id, 0, SimpleUploadedFile("c", b"ab"))
        self._depot().store_chunk(session_id, 1, SimpleUploadedFile("c", b"cd"))
        contenu, session, erreur = self._depot().assemble(session_id)

        self.assertIsNone(erreur)
        self.assertEqual(contenu, b"abcd")
        self.assertEqual(session["group_id"], 5)

    def test_session_close_apres_assemblage(self):
        depot = self._depot()
        session_id, _ = depot.open_session(1, {})
        depot.store_chunk(session_id, 0, SimpleUploadedFile("c", b"a"))
        depot.assemble(session_id)
        self.assertEqual(depot.assemble(session_id)[2], "INVALID_OR_EXPIRED_SESSION")

    def test_identifiant_hors_format_refuse(self):
        self.assertIsNone(self._depot().get("../../etc/passwd"))


class CompleteUploadTests(SimpleTestCase):
    def test_accepte_le_json_du_rejeu_asynchrone(self):
        # `run_pure_tests.py` n'installe pas toutes les dépendances des endpoints.
        try:
            from ..endpoints.albert import albert_chunked_upload as module
        except ImportError as exc:
            self.skipTest(f"endpoint non importable ici : {exc}")

        requete = APIRequestFactory().post(
            "/v1/albertdocumentupload/complete", {"session_id": "inconnue"}, format="json"
        )
        force_authenticate(requete, user=SimpleNamespace(is_authenticated=True))
        with patch.object(
            module.UPLOADS, "assemble", return_value=(None, None, "INVALID_OR_EXPIRED_SESSION")
        ) as assemble:
            reponse = module.complete_upload(requete)

        self.assertEqual(reponse.status_code, 400)
        assemble.assert_called_once_with("inconnue")


# ----------------------------------------------------------------------
# 2. Découpage
# ----------------------------------------------------------------------

class ParsePagesTests(SimpleTestCase):
    def test_marqueurs(self):
        pages = splitting.parse_pages("--- page 1 ---\nA\n\n--- page 4 ---\nB")
        self.assertEqual([p["numero"] for p in pages], [1, 4])
        self.assertEqual(pages[0]["texte"], "A")
        self.assertEqual(pages[1]["texte"], "B")

    def test_sans_marqueur_une_page(self):
        pages = splitting.parse_pages("texte brut")
        self.assertEqual(pages, [{"numero": 1, "texte": "texte brut"}])

    def test_vide(self):
        self.assertEqual(splitting.parse_pages(""), [])
        self.assertEqual(splitting.parse_pages("   "), [])


class IdentifiersTests(SimpleTestCase):
    def test_libelle_avec_deux_points(self):
        ids = splitting.identifiers_on_page("Id Site : A12\nSurface : 300")
        self.assertEqual(ids.get("id site"), "a12")

    def test_libelle_accentue(self):
        ids = splitting.identifiers_on_page("Code bâtiment RT = B9")
        self.assertEqual(ids.get("code batiment rt"), "b9")

    def test_sans_separateur_rien_nest_detecte(self):
        """Volontairement conservateur : « Id Site A12 » n'est pas reconnu.

        Exiger le deux-points réduit le rappel et supprime les faux départs de
        part, qui coûtent beaucoup plus cher qu'un découpage manqué.
        """
        self.assertEqual(splitting.identifiers_on_page("Id Site A12"), {})


class SplitByIdentifiersTests(SimpleTestCase):
    def _pages(self, textes):
        return [{"numero": i + 1, "texte": t} for i, t in enumerate(textes)]

    def test_aucun_identifiant(self):
        self.assertIsNone(splitting.split_by_identifiers(self._pages(["Blabla", "Encore"])))

    def test_meme_identifiant_partout(self):
        pages = self._pages(["Id Site : A\nx", "Id Site : A\ny"])
        self.assertIsNone(splitting.split_by_identifiers(pages))

    def test_deux_batiments(self):
        pages = self._pages(["Id Site : A\nx", "Id Site : B\ny"])
        parts = splitting.split_by_identifiers(pages)
        self.assertEqual(len(parts), 2)
        self.assertEqual([p["numero"] for p in parts[0]["pages"]], [1])
        self.assertEqual([p["numero"] for p in parts[1]["pages"]], [2])

    def test_page_sans_identifiant_rattachee_a_la_part_en_cours(self):
        """Dans une fiche de plusieurs pages, l'identifiant n'est imprimé qu'une fois."""
        pages = self._pages(["Id Site : A\nx", "suite de la fiche A", "Id Site : B\ny"])
        parts = splitting.split_by_identifiers(pages)
        self.assertEqual(len(parts), 2)
        self.assertEqual([p["numero"] for p in parts[0]["pages"]], [1, 2])

    def test_page_de_garde_ne_compte_pas_pour_un_enregistrement(self):
        """Garde + un seul bâtiment = un seul enregistrement, pas deux.

        Sans cet écart, `multi_record` serait vrai et viderait `values` pour un
        document qui ne parle bien que d'un bâtiment.
        """
        pages = self._pages(["RAPPORT D'AUDIT\nSommaire", "Id Site : A\nx", "suite"])
        self.assertIsNone(splitting.split_by_identifiers(pages))

    def test_garde_puis_deux_batiments(self):
        pages = self._pages(["RAPPORT\nSommaire", "Id Site : A\nx", "Id Site : B\ny"])
        parts = splitting.split_by_identifiers(pages)
        self.assertEqual(len(parts), 2)
        self.assertEqual([p["numero"] for p in parts[0]["pages"]], [2])


class VerifierSegmentsTests(SimpleTestCase):
    NUMEROS = {
        1: {"numero": 1, "texte": "Fiche du groupe scolaire Jean Moulin, Paris"},
        2: {"numero": 2, "texte": "Fiche du gymnase Pierre de Coubertin, Lyon"},
    }

    def test_valide(self):
        segments = [{"page_debut": 1, "page_fin": 1, "intitule": "Jean Moulin", "citation": "groupe scolaire Jean Moulin"}]
        self.assertIsNone(splitting._verifier_segments(segments, self.NUMEROS))

    def test_hors_du_document(self):
        segments = [{"page_debut": 1, "page_fin": 9, "intitule": "x", "citation": "groupe scolaire Jean Moulin"}]
        self.assertIn("hors du document", splitting._verifier_segments(segments, self.NUMEROS))

    def test_bornes_inversees(self):
        segments = [{"page_debut": 2, "page_fin": 1, "intitule": "x", "citation": "groupe scolaire Jean Moulin"}]
        self.assertIn("bornes inversées", splitting._verifier_segments(segments, self.NUMEROS))

    def test_chevauchement(self):
        segments = [
            {"page_debut": 1, "page_fin": 2, "intitule": "a", "citation": "groupe scolaire Jean Moulin"},
            {"page_debut": 2, "page_fin": 2, "intitule": "b", "citation": "gymnase Pierre de Coubertin"},
        ]
        self.assertIn("chevauche", splitting._verifier_segments(segments, self.NUMEROS))

    def test_citation_dans_les_mauvaises_pages(self):
        """La citation parle du gymnase mais le segment déclare la page du groupe scolaire."""
        segments = [{"page_debut": 1, "page_fin": 1, "intitule": "x", "citation": "gymnase Pierre de Coubertin"}]
        self.assertIn("citation introuvable", splitting._verifier_segments(segments, self.NUMEROS))

    def test_citation_trop_courte(self):
        segments = [{"page_debut": 1, "page_fin": 1, "intitule": "x", "citation": "Paris"}]
        self.assertIn("trop courte", splitting._verifier_segments(segments, self.NUMEROS))


@override_settings(**{**ACTIVE, "ALBERT_MODEL_TEXT": "grand"})
class SegmentationTests(SimpleTestCase):
    PAGES = [
        {"numero": 1, "texte": "Fiche du groupe scolaire Jean Moulin, Paris"},
        {"numero": 2, "texte": "Fiche du gymnase Pierre de Coubertin, Lyon"},
    ]

    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    def _reponse(self, segments):
        return _completion(json.dumps({"segments": segments}))

    def test_decoupage_verifie_est_applique(self):
        client, _ = _client([CATALOGUE, self._reponse([
            {"page_debut": 1, "page_fin": 1, "intitule": "Jean Moulin", "citation": "groupe scolaire Jean Moulin"},
            {"page_debut": 2, "page_fin": 2, "intitule": "Coubertin", "citation": "gymnase Pierre de Coubertin"},
        ])])
        parts = splitting.split_by_segmentation(client, self.PAGES)
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[0]["intitule"], "Jean Moulin")

    def test_citation_fausse_rejette_tout_le_decoupage(self):
        """Pas de rattrapage segment par segment : un découpage non vérifiable
        est abandonné en entier, et le document est traité d'un bloc."""
        client, _ = _client([CATALOGUE, self._reponse([
            {"page_debut": 1, "page_fin": 1, "intitule": "a", "citation": "gymnase Pierre de Coubertin"},
            {"page_debut": 2, "page_fin": 2, "intitule": "b", "citation": "gymnase Pierre de Coubertin"},
        ])])
        self.assertIsNone(splitting.split_by_segmentation(client, self.PAGES))

    def test_modele_qui_ne_sait_pas(self):
        client, _ = _client([CATALOGUE, self._reponse([])])
        self.assertIsNone(splitting.split_by_segmentation(client, self.PAGES))

    def test_un_seul_segment_nest_pas_un_decoupage(self):
        client, _ = _client([CATALOGUE, self._reponse([
            {"page_debut": 1, "page_fin": 2, "intitule": "a", "citation": "groupe scolaire Jean Moulin"},
        ])])
        self.assertIsNone(splitting.split_by_segmentation(client, self.PAGES))

    def test_trop_de_segments(self):
        segments = [
            {"page_debut": 1, "page_fin": 1, "intitule": str(i), "citation": "groupe scolaire Jean Moulin"}
            for i in range(splitting.MAX_PARTS + 1)
        ]
        client, _ = _client([CATALOGUE, self._reponse(segments)])
        self.assertIsNone(splitting.split_by_segmentation(client, self.PAGES))

    def test_document_dune_page_nappelle_pas_le_modele(self):
        client, session = _client([])
        self.assertIsNone(splitting.split_by_segmentation(client, self.PAGES[:1]))
        self.assertEqual(session.calls, [])


@override_settings(**{**ACTIVE, "ALBERT_MODEL_TEXT": "grand"})
class SplitIntoRecordsTests(SimpleTestCase):
    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    def test_identifiants_priment_et_nappellent_pas_le_modele(self):
        texte = "--- page 1 ---\nId Site : A\nx\n\n--- page 2 ---\nId Site : B\ny"
        client, session = _client([])
        parts, methode = splitting.split_into_records(client, texte)
        self.assertEqual(methode, "identifiants")
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[0]["pages"], [1])
        self.assertEqual(session.calls, [], "le chemin déterministe ne coûte rien")

    def test_repli_document_entier(self):
        texte = "--- page 1 ---\nRien d'identifiable"
        client, _ = _client([])
        parts, methode = splitting.split_into_records(client, texte)
        self.assertEqual(methode, "document_entier")
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0]["pages"], [1])

    def test_segmentation_desactivable(self):
        texte = "--- page 1 ---\nFiche A\n\n--- page 2 ---\nFiche B"
        client, session = _client([])
        parts, methode = splitting.split_into_records(client, texte, allow_segmentation=False)
        self.assertEqual(methode, "document_entier")
        self.assertEqual(len(parts), 1)
        self.assertEqual(session.calls, [])

    def test_les_numeros_de_page_dorigine_sont_conserves(self):
        """La citation d'une valeur renvoie à la page du fichier déposé : les
        numéros d'origine doivent survivre au découpage."""
        texte = "--- page 7 ---\nId Site : A\nx\n\n--- page 8 ---\nId Site : B\ny"
        client, _ = _client([])
        parts, _ = splitting.split_into_records(client, texte)
        self.assertEqual(parts[0]["pages"], [7])
        self.assertEqual(parts[1]["pages"], [8])
        self.assertIn("--- page 8 ---", parts[1]["text"])
