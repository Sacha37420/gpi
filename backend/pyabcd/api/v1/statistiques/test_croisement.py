# -*- coding: utf-8 -*-
"""Tests du croisement des indicateurs d'un parc — sans base, sans réseau.

Enregistrés dans `backend/run_pure_tests.py`. Exécution depuis `backend/` :

    python run_pure_tests.py pyabcd.api.v1.statistiques.test_croisement

**Les parcs sont écrits à la main, avec des nombres dont le résultat se vérifie
de tête.** Un parc de quatre bâtiments aux notes 4/4, 4/1, 1/4 et 1/1 dit tout
ce qu'il faut sur un classement : qui est premier, qui est à égalité, et ce qui
départage.

**Ce qui est vérifié ici n'a pas besoin de scipy.** Orientation, complétude,
classes, sévérité, classement, imputation : tout cela est du Python sans
dépendance, et c'est volontaire — ce sont les parties qui décident de ce qu'un
rapport affirme. Les tests de regroupement, eux, sont **sautés** si numpy et
scipy manquent (`skipUnless`), pour que la liste par défaut de
`run_pure_tests.py` garde ses dépendances minimales.

**Deux fautes que ces tests existent pour interdire :**

1. un bâtiment peu renseigné qui remonte dans les bons parce que ses trous ne
   comptent pas ;
2. une valeur imputée qui apparaît dans les `contributions`, c'est-à-dire un
   rapport qui écrit « mauvais à cause de X » quand X a été remplacé par la
   médiane du parc.
"""

import unittest

from . import croisement as cr

try:  # pragma: no cover - dépend de l'environnement d'exécution
    import numpy  # noqa: F401
    import scipy  # noqa: F401

    REGROUPEMENT_POSSIBLE = True
except Exception:  # pragma: no cover
    REGROUPEMENT_POSSIBLE = False


def indicateur(colonne, sens="direct", seuils=None, nom=None):
    return {"colonne": colonne, "nom": nom or colonne.upper(), "seuils": seuils, "sens": sens}


def batiment(identifiant, **valeurs):
    return {
        "id": identifiant,
        "identifiants": {"id_site": f"S{identifiant}", "id_batiment": f"B{identifiant}"},
        "valeurs": valeurs,
    }


#: Le parc de référence des tests de classement. Deux indicateurs directs,
#: seuils de note par défaut, et deux bâtiments volontairement incomplets.
DEUX_INDICATEURS = [indicateur("enveloppe"), indicateur("systemes")]

PARC_QUATRE_COINS = [
    batiment(1, enveloppe=4, systemes=4),   # sévérité 4,0 — le pire
    batiment(2, enveloppe=4, systemes=1),   # sévérité 2,5
    batiment(3, enveloppe=1, systemes=4),   # sévérité 2,5 — à égalité avec 2
    batiment(4, enveloppe=1, systemes=1),   # sévérité 1,0 — le meilleur
    batiment(5, enveloppe=3),               # complétude 0,5 : écarté
    batiment(6),                            # aucune valeur : écarté
]


class TestClassement(unittest.TestCase):

    def setUp(self):
        self.resultat = cr.croiser(PARC_QUATRE_COINS, DEUX_INDICATEURS, pires=2)

    def test_le_pire_est_le_pire_au_sens_des_seuils(self):
        self.assertEqual(self.resultat["pires"], [1, 2])
        self.assertEqual(self.resultat["batiments"][0]["id"], 1)
        self.assertEqual(self.resultat["batiments"][0]["severite"], 4.0)

    def test_egalite_departagee_puis_ordonnee(self):
        """2 et 3 ont la même sévérité et la même complétude : l'identifiant
        départage, pour que deux exécutions rendent le même rapport."""
        ordre = [b["id"] for b in self.resultat["batiments"]]
        self.assertEqual(ordre, [1, 2, 3, 4])

    def test_les_peu_renseignes_ne_remontent_pas_dans_les_bons(self):
        """Le bâtiment 5, noté 3 sur son seul indicateur renseigné, ne doit
        apparaître NI dans le classement NI parmi les bons : il est écarté, et
        compté."""
        self.assertNotIn(5, [b["id"] for b in self.resultat["batiments"]])
        self.assertEqual(
            [n["id"] for n in self.resultat["non_analysables"]], [6, 5]
        )
        self.assertEqual(self.resultat["ecartes"]["completude"], 1)
        self.assertEqual(self.resultat["ecartes"]["aucune_valeur"], 1)
        self.assertEqual(self.resultat["ecartes"]["seuil"], 0.6)

    def test_completude_rendue_a_cote_de_la_severite(self):
        """Jamais un score unique qui mélange les deux : un 4,0 sur 1 indicateur
        sur 2 n'est pas comparable à un 4,0 sur 2 sur 2, et c'est au lecteur de
        le voir."""
        premier = self.resultat["batiments"][0]
        self.assertEqual(premier["completude"], 1.0)
        self.assertIn("severite", premier)

    def test_effectifs_rendus(self):
        self.assertEqual(self.resultat["effectif_parc"], 6)
        self.assertEqual(self.resultat["effectif_analyse"], 4)

    def test_contributions_nommees_par_severite(self):
        contributions = self.resultat["batiments"][0]["contributions"]
        self.assertEqual([c["classe"] for c in contributions], [4, 4])
        self.assertEqual(contributions[0]["indicateur"], "enveloppe")
        self.assertEqual(contributions[0]["valeur"], 4.0)
        self.assertEqual(contributions[0]["nom"], "ENVELOPPE")

    def test_un_bon_batiment_recoit_tout_de_meme_un_motif(self):
        """Le dernier du classement n'a aucun indicateur mauvais : on nomme
        quand même le plus éloigné du parc, pour qu'aucune ligne du rapport ne
        soit présentée sans un mot sur son motif."""
        dernier = self.resultat["batiments"][-1]
        self.assertEqual(dernier["id"], 4)
        self.assertEqual(len(dernier["contributions"]), 1)

    def test_classement_tronque_annonce(self):
        court = cr.croiser(PARC_QUATRE_COINS, DEUX_INDICATEURS, classement=2)
        self.assertEqual(len(court["batiments"]), 2)
        self.assertTrue(court["classement_tronque"])
        self.assertFalse(self.resultat["classement_tronque"])


class TestSensIndirect(unittest.TestCase):

    def test_une_valeur_haute_sur_un_indirect_est_bonne(self):
        """Sans le sens, « le pire » n'a pas de définition : un 4 sur un
        indicateur indirect est le MEILLEUR, et le classement doit le voir."""
        indicateurs = [indicateur("conso", sens="indirect")]
        parc = [batiment(1, conso=4), batiment(2, conso=1)]
        resultat = cr.croiser(parc, indicateurs, pires=1)
        self.assertEqual(resultat["pires"], [2])
        self.assertEqual(resultat["batiments"][0]["severite"], 4.0)
        self.assertEqual(resultat["batiments"][-1]["severite"], 1.0)


class TestValeurIncomplete(unittest.TestCase):

    def test_moins_un_ne_fait_pas_un_bon_batiment(self):
        """La faute du radar de la carte d'identité : `-1 <= 1,5` ferait du
        bâtiment non calculé le meilleur du parc."""
        indicateurs = [indicateur("enveloppe"), indicateur("systemes")]
        parc = [
            batiment(1, enveloppe=-1, systemes=-1),
            batiment(2, enveloppe=2, systemes=2),
            batiment(3, enveloppe=3, systemes=3),
        ]
        resultat = cr.croiser(parc, indicateurs)
        self.assertEqual([b["id"] for b in resultat["batiments"]], [3, 2])
        self.assertEqual([n["id"] for n in resultat["non_analysables"]], [1])
        self.assertEqual(resultat["ecartes"]["aucune_valeur"], 1)


class TestImputation(unittest.TestCase):

    TROIS = [indicateur("enveloppe"), indicateur("systemes"), indicateur("usage")]

    PARC = [
        batiment(1, enveloppe=4, systemes=4),            # usage manquant : 2/3
        batiment(2, enveloppe=4, systemes=1, usage=1),
        batiment(3, enveloppe=1, systemes=4, usage=4),
        batiment(4, enveloppe=1, systemes=1, usage=1),
    ]

    def setUp(self):
        self.resultat = cr.croiser(self.PARC, self.TROIS, pires=1)
        self.premier = self.resultat["batiments"][0]

    def test_le_batiment_incomplet_reste_analyse(self):
        self.assertEqual(self.premier["id"], 1)
        self.assertAlmostEqual(self.premier["completude"], 0.6667, places=3)

    def test_la_substitution_est_tracee(self):
        self.assertEqual(self.premier["substitues"], ["usage"])
        self.assertEqual(self.premier["manquants"], ["usage"])

    def test_une_valeur_substituee_n_apparait_dans_aucune_contribution(self):
        """La garantie centrale : le rapport ne doit jamais écrire « mauvais à
        cause de l'usage » quand l'usage a été remplacé par la médiane."""
        nommes = [c["indicateur"] for c in self.premier["contributions"]]
        self.assertNotIn("usage", nommes)
        self.assertEqual(sorted(nommes), ["enveloppe", "systemes"])

    def test_la_severite_ne_compte_que_le_renseigne(self):
        """4 et 4 sur deux indicateurs renseignés : 4,0 — et non 3,0, ce que
        donnerait un usage imputé à 1."""
        self.assertEqual(self.premier["severite"], 4.0)


class TestIndicateursEcartes(unittest.TestCase):

    def test_un_indicateur_que_le_parc_ne_porte_pas_est_retire(self):
        """Et non compté manquant pour tout le monde : sinon un groupe à treize
        méthodes dont trois n'ont jamais tourné verrait tous ses bâtiments
        tomber sous le seuil de complétude."""
        indicateurs = [indicateur("enveloppe"), indicateur("jamais_calcule")]
        parc = [
            batiment(1, enveloppe=4, jamais_calcule=None),
            batiment(2, enveloppe=3, jamais_calcule=-1),
            batiment(3, enveloppe=2),
        ]
        resultat = cr.croiser(parc, indicateurs)
        self.assertEqual(resultat["indicateurs"], ["enveloppe"])
        self.assertEqual(
            [e["colonne"] for e in resultat["indicateurs_ecartes"]], ["jamais_calcule"]
        )
        self.assertIn("moins de deux valeurs", resultat["indicateurs_ecartes"][0]["raison"])
        # Les trois bâtiments restent analysables : leur complétude est de 1,
        # calculée sur le seul indicateur que le parc porte.
        self.assertEqual(resultat["effectif_analyse"], 3)
        self.assertEqual(resultat["batiments"][0]["completude"], 1.0)

    def test_un_indicateur_sans_dispersion_compte_mais_ne_regroupe_pas(self):
        indicateurs = [indicateur("enveloppe"), indicateur("partout_pareil")]
        parc = [
            batiment(1, enveloppe=4, partout_pareil=2),
            batiment(2, enveloppe=1, partout_pareil=2),
        ]
        resultat = cr.croiser(parc, indicateurs)
        self.assertEqual(sorted(resultat["indicateurs"]), ["enveloppe", "partout_pareil"])
        self.assertEqual(resultat["indicateurs_disperses"], ["enveloppe"])
        self.assertIn(
            "identiques", resultat["indicateurs_ecartes"][0]["raison"]
        )


class TestEchecsNommes(unittest.TestCase):
    """Un échec n'est pas une absence : la réponse dit toujours pourquoi."""

    def test_parc_vide(self):
        resultat = cr.croiser([], DEUX_INDICATEURS)
        self.assertIsNone(resultat["methode"])
        self.assertIn("population est vide", resultat["methode_raison"])

    def test_aucun_indicateur(self):
        resultat = cr.croiser(PARC_QUATRE_COINS, [])
        self.assertIn("aucun indicateur exploitable", resultat["methode_raison"])

    def test_aucun_batiment_analysable(self):
        """Chaque indicateur est renseigné deux fois — donc retenu — mais aucun
        bâtiment ne porte les deux : la réponse dit le seuil et les comptes."""
        parc = [
            batiment(1, enveloppe=2), batiment(2, enveloppe=3),
            batiment(3, systemes=2), batiment(4, systemes=3),
        ]
        resultat = cr.croiser(parc, DEUX_INDICATEURS, completude_min=0.9)
        self.assertEqual(resultat["effectif_analyse"], 0)
        self.assertEqual(resultat["ecartes"]["completude"], 4)
        self.assertEqual(resultat["ecartes"]["aucune_valeur"], 0)
        self.assertIn("seuil de complétude", resultat["methode_raison"])

    def test_un_parc_sans_dispersion_rend_tout_de_meme_un_classement(self):
        indicateurs = [indicateur("enveloppe")]
        parc = [batiment(i, enveloppe=3) for i in range(1, 6)]
        resultat = cr.croiser(parc, indicateurs, pires=2)
        self.assertEqual(resultat["pires"], [1, 2])
        self.assertEqual(resultat["profils"], [])
        self.assertIsNone(resultat["methode"])
        self.assertIn("aucun indicateur dispersé", resultat["methode_raison"])

    def test_effectif_trop_faible_pour_regrouper(self):
        parc = [batiment(1, enveloppe=4, systemes=4), batiment(2, enveloppe=1, systemes=1)]
        resultat = cr.croiser(parc, DEUX_INDICATEURS)
        self.assertEqual(resultat["effectif_analyse"], 2)
        self.assertIsNone(resultat["methode"])
        self.assertIn("au moins", resultat["methode_raison"])
        self.assertEqual(len(resultat["batiments"]), 2)


@unittest.skipUnless(REGROUPEMENT_POSSIBLE, "numpy et scipy indisponibles")
class TestRegroupement(unittest.TestCase):
    """Deux familles franches, et ce que la réponse doit en dire."""

    @staticmethod
    def parc_deux_familles():
        bons = [batiment(i, enveloppe=1, systemes=1) for i in range(1, 11)]
        mauvais = [batiment(i, enveloppe=4, systemes=4) for i in range(11, 21)]
        return bons + mauvais

    def setUp(self):
        self.resultat = cr.croiser(
            self.parc_deux_familles(), DEUX_INDICATEURS, classes=2, pires=3
        )

    def test_ward_sous_le_seuil_de_bascule(self):
        self.assertEqual(self.resultat["methode"], "ward")
        self.assertIsNone(self.resultat["graine"])
        self.assertIn("Déterministe", self.resultat["methode_raison"])

    def test_deux_classes_et_leur_silhouette(self):
        self.assertEqual(self.resultat["classes"], 2)
        self.assertEqual(len(self.resultat["profils"]), 2)
        self.assertEqual(self.resultat["silhouette_sur"], 20)
        self.assertGreater(self.resultat["silhouettes"]["2"], 0.9)

    def test_la_classe_la_plus_severe_porte_le_plus_grand_numero(self):
        """Un numéro de classe doit vouloir dire quelque chose dans un rapport."""
        profils = self.resultat["profils"]
        self.assertEqual([p["classe"] for p in profils], [1, 2])
        self.assertLess(profils[0]["severite_moyenne"], profils[1]["severite_moyenne"])
        self.assertEqual(profils[1]["severite_moyenne"], 4.0)

    def test_profils_sur_les_valeurs_reelles(self):
        severe = self.resultat["profils"][1]
        self.assertEqual(severe["effectif"], 10)
        self.assertEqual(severe["moyennes"]["enveloppe"], 4.0)
        self.assertGreater(severe["ecarts_au_parc"]["enveloppe"], 0.9)

    def test_distinctifs_nomment_la_classe(self):
        severe = self.resultat["profils"][1]
        self.assertEqual(sorted(severe["distinctifs"]), ["enveloppe", "systemes"])

    def test_deux_executions_rendent_le_meme_rapport(self):
        """La raison du choix de Ward sous le seuil de bascule."""
        autre = cr.croiser(self.parc_deux_familles(), DEUX_INDICATEURS, classes=2, pires=3)
        self.assertEqual(autre["batiments"], self.resultat["batiments"])
        self.assertEqual(autre["profils"], self.resultat["profils"])
        self.assertEqual(autre["silhouettes"], self.resultat["silhouettes"])

    def test_bascule_sur_les_k_moyennes_et_aveu_de_la_graine(self):
        """Le seuil de bascule est abaissé pour exercer la voie des grands parcs
        sur vingt bâtiments : au-dessus, `pdist` ne tiendrait pas en mémoire, et
        la méthode employée doit toujours être dite — graine comprise."""
        resultat = cr.croiser(
            self.parc_deux_familles(), DEUX_INDICATEURS, classes=2, seuil_bascule=5
        )
        self.assertEqual(resultat["methode"], "kmeans2")
        self.assertEqual(resultat["graine"], cr.GRAINE)
        self.assertEqual(resultat["seuil_bascule"], 5)
        self.assertEqual(resultat["classes"], 2)
        self.assertEqual(len(resultat["profils"]), 2)
        self.assertEqual(resultat["profils"][1]["severite_moyenne"], 4.0)

    def test_nombre_de_classes_automatique(self):
        auto = cr.croiser(self.parc_deux_familles(), DEUX_INDICATEURS)
        self.assertEqual(auto["classes"], 2)
        self.assertEqual(sorted(auto["silhouettes"]), ["2"])

    def test_la_forme_du_profil_distingue_deux_familles_de_meme_severite(self):
        """L'apport du regroupement, et sa seule justification : « enveloppe
        mauvaise, systèmes bons » et son inverse ont la MÊME sévérité, et le
        classement ne peut pas les distinguer."""
        parc = (
            [batiment(i, enveloppe=4, systemes=1) for i in range(1, 11)]
            + [batiment(i, enveloppe=1, systemes=4) for i in range(11, 21)]
        )
        resultat = cr.croiser(parc, DEUX_INDICATEURS, classes=2)
        severites = {p["severite_moyenne"] for p in resultat["profils"]}
        self.assertEqual(severites, {2.5})
        enveloppes = sorted(p["moyennes"]["enveloppe"] for p in resultat["profils"])
        self.assertEqual(enveloppes, [1.0, 4.0])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
