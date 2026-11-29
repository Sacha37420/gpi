"""Tests de l'assistant « Formulaires », sans base ni modèle : la mémoire du tour
porte les champs du groupe, le contexte porte ce que l'éditeur affiche."""

from django.test import SimpleTestCase

from ..albert.json_guard import validate
from ..display import organisation_formulaire as of
from . import formulaires as fo
from .outils import Tour

CHAMPS = [
    {"nom": "Nom établissement", "methode": "Administratif", "type": "str"},
    {"nom": "Surface (SDP en m²)", "methode": "Administratif", "type": "float"},
    {"nom": "Consommation d'électricité", "methode": "Énergie", "type": "float"},
    {"nom": "COTATION Vitrage", "methode": "Confort", "type": "float"},
    {"nom": "Commentaires COTATION Vitrage", "methode": "Confort", "type": "str"},
]


def tour(organisation=None):
    contexte = {"template": organisation} if organisation is not None else {}
    return Tour(client=None, modele="m", email="a@b.fr", group_id=1,
                group_row={"id": 1, "name": "Parc"}, contexte=contexte,
                memoire={"champs_formulaire": [dict(c) for c in CHAMPS]})


def outil(nom):
    return next(o for o in fo.outils() if o.nom == nom)


def modifier(t, *gestes):
    return outil("modifier_organisation").executer({"gestes": list(gestes)}, t)


class FormulairesTest(SimpleTestCase):
    def test_gestes_conformes_au_schema(self):
        arguments = {"gestes": [
            {"geste": "creer_section", "titre": "Bâti", "position": 1},
            {"geste": "ranger", "champs": ["Surface (SDP en m²)"], "section": "Bâti"},
        ]}
        self.assertEqual(validate(arguments, outil("modifier_organisation").parametres), [])

    def test_lecture_sans_reglage_dit_l_organisation_automatique(self):
        resultat = outil("lire_organisation").executer({}, tour())
        self.assertFalse(resultat.donnees["personnalisee"])

    def test_partir_de_l_automatique(self):
        t = tour()
        resultat = modifier(t, {"geste": "partir_de_l_automatique"})
        self.assertTrue(resultat.ok)
        [p] = resultat.propositions
        self.assertEqual(p["template_type"], "formulaires")
        sections = p["template"]["sections"]
        self.assertEqual([s["titre"] for s in sections], ["Administratif", "Énergie", "Confort"])
        self.assertEqual(sections[2]["champs"], [])
        self.assertEqual(sections[2]["sous_sections"],
                         [{"titre": "Cotation Vitrage",
                           "champs": ["COTATION Vitrage", "Commentaires COTATION Vitrage"]}])
        self.assertEqual(of.verifier(p["template"], [c["nom"] for c in CHAMPS]), ([], []))
        self.assertNotIn("template", resultat.donnees)  # le template ne repart pas au modèle

    def test_ranger_deplace_et_refuse_l_inconnu(self):
        t = tour({"sections": [{"titre": "A", "champs": ["Nom établissement", "Surface (SDP en m²)"]}]})
        resultat = modifier(
            t,
            {"geste": "creer_section", "titre": "Bâti"},
            {"geste": "creer_sous_section", "section": "bati", "titre": "Dimensions"},
            {"geste": "ranger", "section": "Bâti", "sous_section": "Dimensions",
             "champs": ["surface (sdp en m2)", "Hauteur sous plafond"]},
            {"geste": "ranger", "section": "Inexistante", "champs": ["Nom établissement"]},
        )
        self.assertTrue(resultat.ok)
        [p] = resultat.propositions
        a, bati = p["template"]["sections"]
        self.assertEqual(a["champs"], ["Nom établissement"])  # déplacé, pas dupliqué
        self.assertEqual(bati["sous_sections"][0]["champs"], ["Surface (SDP en m²)"])
        self.assertIn("Hauteur sous plafond", p["changements"][2])  # écarté, dit
        self.assertEqual(len(p["refus"]), 1)
        self.assertIn("introuvable", p["refus"][0])
        self.assertEqual(p["diff"]["ajoutes"], ["Bâti"])
        self.assertEqual(p["diff"]["modifies"], ["A"])
        # Les champs laissés à « Autres champs » sont signalés.
        self.assertTrue(any(of.SECTION_RESTE in x for x in p["avertissements"]))

    def test_propositions_enchainees_dans_le_tour(self):
        t = tour()
        modifier(t, {"geste": "creer_section", "titre": "Bâti"})
        resultat = modifier(t, {"geste": "ranger", "section": "Bâti", "champs": ["Nom établissement"]})
        [p] = resultat.propositions
        self.assertEqual(p["template"]["sections"][0]["champs"], ["Nom établissement"])
        self.assertIs(t.memoire["template"], p["template"])

    def test_tout_refuse_ne_propose_rien(self):
        resultat = modifier(tour(), {"geste": "supprimer", "section": "Rien"})
        self.assertFalse(resultat.ok)
        self.assertEqual(resultat.propositions, [])

    def test_renommer_deplacer_supprimer(self):
        t = tour({"sections": [{"titre": "A", "champs": []}, {"titre": "B", "champs": ["Nom établissement"]}]})
        resultat = modifier(t,
                            {"geste": "deplacer", "section": "B", "position": 1},
                            {"geste": "renommer", "section": "A", "nouveau": "Divers"},
                            {"geste": "supprimer", "section": "Divers"})
        [p] = resultat.propositions
        self.assertEqual([s["titre"] for s in p["template"]["sections"]], ["B"])
        self.assertEqual(p["diff"]["retires"], ["A"])

    def test_lister_les_non_ranges(self):
        t = tour({"sections": [{"titre": "A", "champs": ["Nom établissement"]}]})
        resultat = outil("lister_champs").executer({"non_ranges": True}, t)
        self.assertEqual(resultat.donnees["total"], len(CHAMPS) - 1)
        resultat = outil("lister_champs").executer({"recherche": "nom"}, t)
        self.assertEqual(resultat.donnees["champs"][0]["range_dans"], "A")
