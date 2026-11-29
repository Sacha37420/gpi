# -*- coding: utf-8 -*-
"""Tests des seuils d'un indicateur — sans base, sans réseau.

Enregistrés dans `backend/run_pure_tests.py`. Exécution depuis `backend/` :

    python run_pure_tests.py pyabcd.api.v1.statistiques.test_seuils

Deux garanties, et ce sont les deux qui comptent :

1. **La non-régression des statistiques.** `bornes(None, "direct")` doit rendre
   exactement le découpage que le SQL faisait en dur (1,5 / 2,5 / 3,5, borne
   haute incluse). Si ce test tombe, `/v1/parcinstantane` ne rend plus les mêmes
   chiffres que `/v1/statsgetdata` et le rapport contredit la page.
2. **`-1` n'est jamais une note.** C'est la faute que le radar de la carte
   d'identité a commise : `-1 <= 1,5` ferait du bâtiment non calculé le meilleur
   du parc. `classe()` doit refuser, et non classer.
"""

import unittest

from . import seuils as s


class TestNombre(unittest.TestCase):

    def test_virgule_decimale_lue(self):
        self.assertEqual(s.nombre("1,5"), 1.5)
        self.assertEqual(s.nombre(" 2.5 "), 2.5)

    def test_booleen_refuse(self):
        """`True` vaudrait 1,0 et passerait pour la meilleure note possible."""
        self.assertIsNone(s.nombre(True))
        self.assertIsNone(s.nombre(False))

    def test_illisible_et_vide(self):
        self.assertIsNone(s.nombre(None))
        self.assertIsNone(s.nombre(""))
        self.assertIsNone(s.nombre("très bon"))

    def test_non_fini_refuse(self):
        self.assertIsNone(s.nombre(float("nan")))
        self.assertIsNone(s.nombre(float("inf")))


class TestEstRenseigne(unittest.TestCase):

    def test_moins_un_n_est_pas_renseigne(self):
        self.assertFalse(s.est_renseigne(-1))
        self.assertFalse(s.est_renseigne(-1.0))
        self.assertFalse(s.est_renseigne("-1"))

    def test_une_note_est_renseignee(self):
        for valeur in (1, 1.5, 2, 4):
            self.assertTrue(s.est_renseigne(valeur), valeur)

    def test_zero_est_renseigne(self):
        """0 est une valeur, pas une absence — sur un kWh comme sur une note."""
        self.assertTrue(s.est_renseigne(0))


class TestNormalisation(unittest.TestCase):

    def test_seuils_tries(self):
        self.assertEqual(s.normaliser_seuils([3.5, 1.5, 2.5]), (1.5, 2.5, 3.5))

    def test_seuils_confondus_refuses(self):
        """Deux seuils égaux laisseraient une catégorie vide par construction."""
        self.assertIsNone(s.normaliser_seuils([1.0, 1.0, 2.0]))

    def test_seuils_mal_formes(self):
        self.assertIsNone(s.normaliser_seuils(None))
        self.assertIsNone(s.normaliser_seuils([1.5, 2.5]))
        self.assertIsNone(s.normaliser_seuils([1.5, 2.5, "haut"]))

    def test_sens_par_defaut_direct(self):
        for brut in (None, "", "DIRECT", "autre chose"):
            self.assertEqual(s.normaliser_sens(brut), s.SENS_DIRECT, brut)

    def test_sens_indirect_reconnu(self):
        self.assertEqual(s.normaliser_sens("indirect"), s.SENS_INDIRECT)
        self.assertEqual(s.normaliser_sens(" Indirect "), s.SENS_INDIRECT)

    def test_titres_repli(self):
        self.assertEqual(s.normaliser_titres(None), s.TITRES_NOTE)
        self.assertEqual(s.normaliser_titres(["a", "b"]), s.TITRES_NOTE)
        self.assertEqual(s.normaliser_titres(["a", "b", "c", "d"]), ("a", "b", "c", "d"))


class TestBornes(unittest.TestCase):

    def test_decoupage_historique_inchange(self):
        """Le découpage du SQL de `stats_get_data`, à l'identique."""
        self.assertEqual(
            s.bornes(None, "direct"),
            ((None, 1.5), (1.5, 2.5), (2.5, 3.5), (3.5, None)),
        )

    def test_indirect_est_le_miroir(self):
        self.assertEqual(
            s.bornes(None, "indirect"),
            ((3.5, None), (2.5, 3.5), (1.5, 2.5), (None, 1.5)),
        )

    def test_seuils_de_la_methode_honores(self):
        self.assertEqual(
            s.bornes([10, 20, 30], "direct"),
            ((None, 10.0), (10.0, 20.0), (20.0, 30.0), (30.0, None)),
        )

    def test_quatre_intervalles_toujours(self):
        for seuils in (None, [1, 2, 3], [0.1, 0.2, 0.3]):
            for sens in ("direct", "indirect"):
                self.assertEqual(len(s.bornes(seuils, sens)), 4)


class TestClasse(unittest.TestCase):

    def test_borne_haute_incluse(self):
        """La convention du SQL : `bas < v <= haut`. Un 1,5 est « très bon »."""
        self.assertEqual(s.classe(1.5, None, "direct"), 1)
        self.assertEqual(s.classe(1.51, None, "direct"), 2)
        self.assertEqual(s.classe(2.5, None, "direct"), 2)
        self.assertEqual(s.classe(3.5, None, "direct"), 3)
        self.assertEqual(s.classe(3.51, None, "direct"), 4)

    def test_un_est_toujours_le_meilleur(self):
        """Direct ou indirect, la classe 1 est le meilleur : c'est ce qui permet
        de moyenner des classes venues de méthodes différentes."""
        self.assertEqual(s.classe(1, None, "direct"), 1)
        self.assertEqual(s.classe(4, None, "indirect"), 1)
        self.assertEqual(s.classe(4, None, "direct"), 4)
        self.assertEqual(s.classe(1, None, "indirect"), 4)

    def test_moins_un_refuse(self):
        self.assertIsNone(s.classe(-1, None, "direct"))
        self.assertIsNone(s.classe(-1, None, "indirect"))

    def test_absent_ou_illisible_refuse(self):
        self.assertIsNone(s.classe(None, None, "direct"))
        self.assertIsNone(s.classe("conseil : isoler", None, "direct"))

    def test_hors_echelle_reste_classe(self):
        """Une note de 7 sur une échelle de 1 à 4 reste « très mauvaise » : c'est
        une valeur aberrante, pas une absence, et l'écarter la cacherait."""
        self.assertEqual(s.classe(7, None, "direct"), 4)
        self.assertEqual(s.classe(0, None, "direct"), 1)


class TestOrienter(unittest.TestCase):

    def test_direct_inchange(self):
        self.assertEqual(s.orienter(2.3, None, "direct"), 2.3)

    def test_indirect_miroite_sur_l_echelle_de_note(self):
        self.assertEqual(s.orienter(1, None, "indirect"), 4.0)
        self.assertEqual(s.orienter(4, None, "indirect"), 1.0)
        self.assertEqual(s.orienter(2.5, None, "indirect"), 2.5)

    def test_indirect_miroite_sur_les_seuils_de_la_methode(self):
        self.assertEqual(s.orienter(12, [10, 20, 30], "indirect"), 28.0)

    def test_coherence_avec_la_classe(self):
        """Hors des seuils eux-mêmes, la classe de la valeur miroitée en direct
        est celle de la valeur brute en indirect. C'est ce qui rend l'écart au
        parc et la sévérité comparables entre méthodes."""
        for valeur in (1, 1.4, 2, 3, 4):
            miroir = s.orienter(valeur, None, "indirect")
            self.assertEqual(
                s.classe(valeur, None, "indirect"),
                s.classe(miroir, None, "direct"),
                valeur,
            )

    def test_sur_un_seuil_le_miroir_decale_d_une_classe(self):
        """La raison pour laquelle la classe ne se déduit JAMAIS de la valeur
        orientée. Un intervalle `bas < v <= haut` devient `[…, …)` par miroir :
        une valeur exactement sur un seuil change de côté. `classe()` travaille
        donc toujours sur la valeur brute, et l'orientation ne sert qu'à
        centrer-réduire."""
        self.assertEqual(s.classe(2.5, None, "indirect"), 3)
        self.assertEqual(s.classe(s.orienter(2.5, None, "indirect"), None, "direct"), 2)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
