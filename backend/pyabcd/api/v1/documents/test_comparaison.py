"""Comparaison systématique des modèles à l'import, et rapport de fin d'import."""

import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from ..albert.client import AlbertUsage
from ..albert.errors import AlbertBusy
from . import bench, comparaison, rapport_import

MODELES = ["a", "b", "c"]
CHAMPS = [{"name": n, "type": "str"} for n in ("Commune", "Usage", "Toiture", "Hors parc")]
PART = {"index": 0, "pages": [1], "intitule": "Ecole", "identifiants": {}}


def _extrait(valeurs, triplet=None, rejected=()):
    return {
        "values": valeurs,
        "provenance": {nom: {"citation": f"{nom} {v}", "page": 1, "libelle_source": nom}
                       for nom, v in valeurs.items()},
        "triplets": [triplet] if triplet else [],
        "rejected": list(rejected),
        "truncated": False,
        "usage": AlbertUsage(cost=0.01),
    }


def _extraction(par_modele, echecs=None):
    return {
        "extraits": {(0, m): e for m, e in par_modele.items()},
        "echecs": echecs or {},
    }


def _consolider(par_modele, parc=("Commune", "Usage", "Toiture"), echecs=None):
    return comparaison.consolider_part(PART, MODELES, CHAMPS, _extraction(par_modele, echecs), parc)


class NiveauxTests(SimpleTestCase):
    def _niveaux(self, record):
        return {c["champ"]: c["niveau"] for c in record["comparaison"]}

    def test_les_quatre_niveaux(self):
        record = _consolider({
            "a": _extrait({"Commune": "Ivry", "Usage": "Ecole", "Toiture": "Terrasse", "Hors parc": "x"}),
            "b": _extrait({"Commune": "ivry", "Usage": "Ecole", "Toiture": "Pente"}),
            "c": _extrait({"Commune": "Ivry", "Usage": "Sport"}),
        })
        niveaux = self._niveaux(record)
        self.assertEqual(niveaux["Usage"], comparaison.NIVEAU_A_RELIRE)
        self.assertEqual(niveaux["Toiture"], comparaison.NIVEAU_CONFLIT)
        self.assertEqual(niveaux["Hors parc"], comparaison.NIVEAU_A_RELIRE)

    def test_trois_accords_fiables_deux_concordants(self):
        record = _consolider({
            "a": _extrait({"Commune": "Ivry", "Usage": "Ecole"}),
            "b": _extrait({"Commune": "Ivry", "Usage": "Ecole"}),
            "c": _extrait({"Commune": "Ivry"}),
        })
        niveaux = self._niveaux(record)
        self.assertEqual(niveaux["Commune"], comparaison.NIVEAU_FIABLE)
        self.assertEqual(niveaux["Usage"], comparaison.NIVEAU_CONCORDANT)
        self.assertEqual(record["values"], {"Commune": "Ivry", "Usage": "Ecole"})

    def test_deux_modeles_seulement_ne_font_pas_une_valeur_fiable(self):
        record = _consolider({"a": _extrait({"Commune": "Ivry"}), "b": _extrait({"Commune": "Ivry"})})
        self.assertEqual(self._niveaux(record)["Commune"], comparaison.NIVEAU_CONCORDANT)

    def test_a_relire_et_conflit_ne_sont_pas_appliques_par_defaut(self):
        record = _consolider({
            "a": _extrait({"Usage": "Ecole", "Toiture": "Terrasse"}),
            "b": _extrait({"Usage": "Ecole", "Toiture": "Pente"}),
            "c": _extrait({"Usage": "Sport"}),
        })
        self.assertEqual(record["values"], {})
        self.assertEqual(record["propositions"], {"Usage": "Ecole"})
        self.assertEqual(record["comparaison"][0]["champ"], "Toiture", "le conflit vient d'abord")
        self.assertIsNone(record["comparaison"][0]["valeur"])

    def test_remplissage_limite_aux_champs_du_parc(self):
        record = _consolider({"a": _extrait({"Commune": "Ivry", "Hors parc": "x"})})
        self.assertEqual(record["remplissage"]["champs_du_parc"], 3)
        self.assertEqual(record["remplissage"]["renseignes"], 1)

    def test_part_sans_reponse_en_erreur(self):
        record = _consolider({}, echecs={0: {"a": "ALBERT_BUSY"}})
        self.assertEqual((record["statut"], record["erreur"]), ("erreur", "ALBERT_BUSY"))

    def test_triplet_retenu_a_la_majorite_egalite_blanchie(self):
        record = _consolider({
            "a": _extrait({}, {"id_site": "S1", "id_batiment": "B1", "id_section": ""}),
            "b": _extrait({}, {"id_site": "S1", "id_batiment": "B2", "id_section": ""}),
        })
        self.assertEqual(record["triplets"], [{"id_site": "S1", "id_batiment": "", "id_section": ""}])

    def test_rejet_masque_quand_le_champ_a_une_valeur(self):
        rejet = {"name": "Commune", "value": "Paris", "reason": "citation introuvable"}
        autre = {"name": "Usage", "value": "Ecole", "reason": "citation introuvable"}
        record = _consolider({
            "a": _extrait({"Commune": "Ivry"}),
            "b": _extrait({}, rejected=[rejet, autre]),
            "c": _extrait({}, rejected=[autre]),
        })
        self.assertEqual(len(record["rejected"]), 1)
        self.assertEqual(record["rejected"][0]["modeles"], ["b", "c"])


class FauxClient:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ExtraireToutTests(SimpleTestCase):
    def test_une_panne_reste_confinee_au_modele(self):
        def extraire(_client, _texte, _champs, *, model, source_label):
            if model == "b":
                raise AlbertBusy("occupé")
            return _extrait({"Commune": "Ivry"})

        part = {**PART, "text": "x"}
        with patch.object(bench, "extract_from_text", side_effect=extraire):
            resultat = bench.extraire_tout(FauxClient(), [part], CHAMPS, MODELES,
                                           nouveau_client=FauxClient, parallelisme=3)
        self.assertEqual(set(resultat["extraits"]), {(0, "a"), (0, "c")})
        self.assertEqual(resultat["erreurs"], {"b": {"ALBERT_BUSY": 1}})
        self.assertEqual(resultat["echecs"], {0: {"b": "ALBERT_BUSY"}})
        self.assertIsInstance(resultat["premiere_erreur"], AlbertBusy)


class RapportTests(SimpleTestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        patcher = patch.object(rapport_import, "racine", return_value=dossier.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.import_id = "a" * 32

    def _payload(self):
        record = _consolider({
            "a": _extrait({"Commune": "=1+1", "Usage": "Ecole"}),
            "b": _extrait({"Commune": "=1+1", "Usage": "Sport"}),
            "c": _extrait({"Commune": "=1+1"}),
        })
        record["match"] = {"status": "matched"}
        return {
            "records": [record],
            "usage": {"cost": 0.5},
            "comparaison": {
                "modeles": [{"modele": "a", "repondu": True, "erreurs": {}, "parts_tronquees": 0,
                             "usage": {"cost": 0.1}}],
                "avertissements": [],
            },
        }

    def _deposer(self, email="moi@test.fr", group_id=5):
        resume = rapport_import.resume_reponse("fiche.xlsx", group_id, email, 200, self._payload())
        self.assertTrue(rapport_import.enregistrer(self.import_id, resume))

    def test_agregation(self):
        self._deposer()
        erreur = rapport_import.resume_reponse("ko.pdf", 5, "moi@test.fr", 502, {"error": "ALBERT_BUSY"})
        rapport_import.enregistrer(self.import_id, erreur)

        rapport = rapport_import.construire(rapport_import.charger(self.import_id, 5, "moi@test.fr"))
        globaux = rapport["global"]
        self.assertEqual((globaux["fichiers"], globaux["fichiers_en_erreur"]), (2, 1))
        self.assertEqual((globaux["cases"], globaux["renseignes"]), (3, 2))
        self.assertEqual(globaux["taux_applicable"], round(1 / 3, 4))
        self.assertEqual(rapport["champs_a_verifier"][0]["champ"], "Usage")

    def test_rapport_reserve_au_meme_utilisateur_et_groupe(self):
        self._deposer()
        self.assertEqual(rapport_import.charger(self.import_id, 5, "autre@test.fr"), [])
        self.assertEqual(rapport_import.charger(self.import_id, 6, "moi@test.fr"), [])

    def test_identifiant_hors_format_refuse(self):
        self.assertFalse(rapport_import.enregistrer("../../x", {}))
        self.assertEqual(rapport_import.charger("../../x", 5, "moi@test.fr"), [])

    def test_excel_sans_formule_issue_dun_document(self):
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            self.skipTest(str(exc))
        import io

        self._deposer()
        contenu = rapport_import.vers_excel(rapport_import.charger(self.import_id, 5, "moi@test.fr"))
        feuille = load_workbook(io.BytesIO(contenu))["Valeurs"]
        cellules = [c for ligne in feuille.iter_rows() for c in ligne if c.value == "=1+1"]
        self.assertTrue(cellules)
        self.assertTrue(all(c.data_type == "s" for c in cellules))


class ModelesParDefautTests(SimpleTestCase):
    def test_le_modele_epingle_passe_en_tete(self):
        candidats = [{"id": "grand"}, {"id": "moyen"}, {"id": "petit"}, {"id": "epingle"}]
        with patch.object(bench.catalog, "models_for_role", return_value=candidats), \
                patch.object(bench.catalog, "ordonner", side_effect=lambda c: c), \
                patch.object(bench.catalog, "resolve_model", return_value="epingle"), \
                patch.object(bench, "_regles", return_value=[]):
            self.assertEqual(bench.modeles_a_comparer(SimpleNamespace()), ["epingle", "grand", "moyen"])
