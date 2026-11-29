"""Tests du gardien de l'organisation des formulaires (`usergroup.formtemplate`)."""

import json

from django.test import SimpleTestCase

from . import organisation_formulaire as of

CONNUS = ["Nom établissement", "Usage", "Commune", "Surface (SDP en m²)"]

VALIDE = {"sections": [
    {"titre": "Identification", "champs": ["Nom établissement", "Usage"],
     "sous_sections": [{"titre": "Localisation", "champs": ["Commune"]}]},
    {"titre": "Bâti", "champs": ["Surface (SDP en m²)"]},
]}


class OrganisationFormulaireTest(SimpleTestCase):
    def test_reglage_complet_sans_erreur_ni_avertissement(self):
        self.assertEqual(of.verifier(VALIDE, CONNUS), ([], []))

    def test_null_et_vide_rendent_l_organisation_automatique(self):
        self.assertIsNone(of.lire(None))
        self.assertIsNone(of.lire(""))

    def test_lire_rend_le_reglage(self):
        self.assertEqual(of.lire(json.dumps(VALIDE)), VALIDE)

    def test_lire_un_reglage_casse_retombe_sur_l_automatique(self):
        self.assertIsNone(of.lire("{pas du json"))
        self.assertIsNone(of.lire(json.dumps({"sections": "non"})))

    def test_champ_en_double_refuse(self):
        reglage = {"sections": [{"titre": "A", "champs": ["Usage"]},
                                {"titre": "B", "sous_sections": [{"titre": "C", "champs": ["Usage"]}]}]}
        erreurs, _ = of.verifier(reglage)
        self.assertEqual(len(erreurs), 1)
        self.assertIn("déjà rangé", erreurs[0])

    def test_titre_vide_et_cles_inconnues_refuses(self):
        erreurs, _ = of.verifier({"sections": [{"titre": " ", "couleur": "rouge"}], "x": 1})
        self.assertEqual(len(erreurs), 3)

    def test_formes_invalides(self):
        self.assertTrue(of.verifier([])[0])
        self.assertTrue(of.verifier({"sections": [1]})[0])
        self.assertTrue(of.verifier({"sections": [{"titre": "A", "champs": "Usage"}]})[0])
        self.assertTrue(of.verifier({"sections": [{"titre": "A", "sous_sections": {}}]})[0])

    def test_avertissements_sans_blocage(self):
        reglage = {"sections": [{"titre": "Vide"},
                                {"titre": "A", "champs": ["Usage", "Champ disparu"]}]}
        erreurs, avertissements = of.verifier(reglage, CONNUS)
        self.assertEqual(erreurs, [])
        texte = " ".join(avertissements)
        self.assertIn("ne contient aucun champ", texte)
        self.assertIn("Champ disparu", texte)
        self.assertIn(of.SECTION_RESTE, texte)  # 3 champs du groupe non rangés
