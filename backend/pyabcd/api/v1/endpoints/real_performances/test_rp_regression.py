"""
Tests de `rp_regression` — sans base, sans réseau.

**Ce qu'ils protègent.** Le modèle d'une consommation d'électricité peut
porter DJU, DJF, les deux, ou aucun des deux. Trois choses s'y jouent, et
aucune ne se voit depuis l'écran : la régression à deux variables, le choix
automatique de ces variables par corrélation sur les années de référence, et
le cas où DJU et DJF sont colinéaires — fréquent, les mois froids étant les
mois non chauds — où deux coefficients tirés d'un déterminant quasi nul ne
voudraient rien dire.

Sans variable climatique, deux modèles se distinguent, et c'est le second
sujet de ce fichier : la **constante** (un paramètre, R² nul, le modèle natif)
et le **profil mensuel** (douze paramètres, R² de 1 sur une seule année de
référence parce qu'il recopie cette année). `'none'` est l'ancien nom du
profil ; des lignes de modèle en base le portent, et les tests vérifient qu'il
continue de désigner le profil et non la constante — faute de quoi une analyse
passée changerait de sens sans être recalculée.

Les ajustements sont vérifiés sur des données construites pour que le résultat
se dérive à la main, indépendamment de l'algorithme testé.
"""

from django.test import SimpleTestCase

from .rp_regression import (
    CLIMATE_CONSTANTE,
    CLIMATE_DJF,
    CLIMATE_DJU,
    CLIMATE_DJU_DJF,
    CLIMATE_NONE,
    CLIMATE_PROFIL,
    bivariate_regression,
    coefficient_determination,
    indices_qualite,
    modele_brut,
    mois_actif,
    nb_parametres,
    normaliser_climat,
    normaliser_mois,
    theorique,
    utilise_djf,
    utilise_dju,
    utilise_profil,
    variables_pour_electricite,
)


class BivariateRegressionTest(SimpleTestCase):
    def test_ajustement_exact(self):
        """y = 0.6·DJU + 1.5·DJF + 200, exactement : les trois paramètres doivent
        ressortir tels quels, et R² valoir 1."""
        dju = [380.0, 280.0, 120.0, 10.0, 0.0, 150.0]
        djf = [0.0, 0.0, 5.0, 60.0, 140.0, 20.0]
        y = [0.6 * a + 1.5 * b + 200.0 for a, b in zip(dju, djf)]

        a1, a2, b, r2, degenere = bivariate_regression(dju, djf, y)
        self.assertFalse(degenere)
        self.assertAlmostEqual(0.6, a1, places=9)
        self.assertAlmostEqual(1.5, a2, places=9)
        self.assertAlmostEqual(200.0, b, places=7)
        self.assertAlmostEqual(1.0, r2, places=12)

    def test_r2_derive_a_la_main(self):
        """Résidu orthogonal aux deux variables centrées et de somme nulle : il
        laisse les trois paramètres intacts et abaisse R² d'une quantité qui se
        calcule sans l'algorithme testé.

        DJU = [100, 100, 0, 0]  → écarts [ 50,  50, -50, -50]
        DJF = [  0,  40, 0, 40] → écarts [-20,  20, -20,  20]
        Résidu r = [+2, -2, -2, +2] :
          Σr = 0 ; Σ(r·ΔDJU) = 100-100+100-100 = 0 ; Σ(r·ΔDJF) = -40-40+40+40 = 0
          SS_res = Σr² = 16
        """
        dju = [100.0, 100.0, 0.0, 0.0]
        djf = [0.0, 40.0, 0.0, 40.0]
        parfait = [0.5 * a + 2.0 * b + 100.0 for a, b in zip(dju, djf)]
        residu = [2.0, -2.0, -2.0, 2.0]
        y = [p + r for p, r in zip(parfait, residu)]

        a1, a2, b, r2, degenere = bivariate_regression(dju, djf, y)
        self.assertFalse(degenere)
        self.assertAlmostEqual(0.5, a1, places=9)
        self.assertAlmostEqual(2.0, a2, places=9)
        self.assertAlmostEqual(100.0, b, places=7)

        moyenne = sum(y) / len(y)
        ss_tot = sum((v - moyenne) ** 2 for v in y)
        self.assertAlmostEqual(1.0 - 16.0 / ss_tot, r2, places=12)

    def test_variables_colineaires_degenerees(self):
        """DJF = 500 - DJU : le déterminant est nul, aucun couple de
        coefficients n'est déterminé. La fonction le DIT au lieu de rendre du
        bruit — c'est le cas réel, DJU et DJF étant anti-corrélés sur l'année."""
        dju = [400.0, 300.0, 200.0, 100.0, 0.0]
        djf = [500.0 - v for v in dju]
        y = [0.6 * v + 200.0 for v in dju]

        a1, a2, b, r2, degenere = bivariate_regression(dju, djf, y)
        self.assertTrue(degenere)
        self.assertEqual((0.0, 0.0, 0.0, 0.0), (a1, a2, b, r2))

    def test_variable_plate_degeneree(self):
        """Un site sans DJF : la série est à zéro partout, sa variance est
        nulle, et son coefficient n'existe pas."""
        dju = [400.0, 300.0, 200.0, 100.0]
        djf = [0.0, 0.0, 0.0, 0.0]
        y = [0.6 * v + 200.0 for v in dju]
        self.assertTrue(bivariate_regression(dju, djf, y)[4])

    def test_moins_de_trois_points(self):
        """Trois paramètres ne s'ajustent pas sur deux points."""
        self.assertTrue(bivariate_regression([1.0, 2.0], [3.0, 4.0], [5.0, 6.0])[4])


class VariablesPourElectriciteTest(SimpleTestCase):
    def test_les_deux_au_dessus_du_seuil(self):
        self.assertEqual(CLIMATE_DJU_DJF, variables_pour_electricite(0.8, 0.5))

    def test_valeur_absolue_et_non_signe(self):
        """Une consommation qui DÉCROÎT quand les DJU montent est tout aussi
        expliquée par les DJU : c'est |r| qui décide, pas son signe."""
        self.assertEqual(CLIMATE_DJU_DJF, variables_pour_electricite(-0.9, -0.7))
        self.assertEqual(CLIMATE_DJU, variables_pour_electricite(-0.9, 0.1))

    def test_une_seule_variable(self):
        self.assertEqual(CLIMATE_DJU, variables_pour_electricite(0.6, 0.1))
        self.assertEqual(CLIMATE_DJF, variables_pour_electricite(0.1, 0.6))

    def test_aucune_correlation_suffisante_donne_la_constante(self):
        """Et NON le profil mensuel. Rien n'a été mesuré qui explique cette
        consommation : un modèle à un paramètre l'énonce, là où douze
        affirmeraient une saisonnalité que personne n'a vérifiée."""
        self.assertEqual(CLIMATE_CONSTANTE, variables_pour_electricite(0.1, 0.2))

    def test_serie_absente_vaut_absence_et_non_zero(self):
        """None, c'est « pas de sonde sur le site » ou « moins de trois mois
        comparables » : l'autre variable doit pouvoir être retenue seule."""
        self.assertEqual(CLIMATE_DJU, variables_pour_electricite(0.9, None))
        self.assertEqual(CLIMATE_DJF, variables_pour_electricite(None, 0.9))
        self.assertEqual(CLIMATE_CONSTANTE, variables_pour_electricite(None, None))

    def test_seuil_inclusif(self):
        self.assertEqual(CLIMATE_DJU, variables_pour_electricite(0.3, 0.0))
        self.assertEqual(CLIMATE_CONSTANTE, variables_pour_electricite(0.29, 0.0))


class UtiliseTest(SimpleTestCase):
    def test_quelles_series_charger(self):
        self.assertEqual([True, False], [utilise_dju(CLIMATE_DJU), utilise_djf(CLIMATE_DJU)])
        self.assertEqual([False, True], [utilise_dju(CLIMATE_DJF), utilise_djf(CLIMATE_DJF)])
        self.assertEqual([True, True], [utilise_dju(CLIMATE_DJU_DJF), utilise_djf(CLIMATE_DJU_DJF)])
        self.assertEqual([False, False], [utilise_dju(CLIMATE_NONE), utilise_djf(CLIMATE_NONE)])
        self.assertEqual(
            [False, False], [utilise_dju(CLIMATE_CONSTANTE), utilise_djf(CLIMATE_CONSTANTE)])


class AncienNomDuProfilTest(SimpleTestCase):
    """`'none'` est l'ancien nom du profil mensuel, et doit le rester.

    Les lignes de modèle déjà en base le portent. Le réinterpréter en constante
    changerait après coup le sens d'analyses passées : un modèle à douze
    moyennes serait relu comme une moyenne unique, et son `monthly_baseline`
    ignoré au profit d'un `intercept` qui vaut zéro — donc un théorique nul
    toute l'année.
    """

    def test_les_deux_noms_designent_le_profil(self):
        self.assertTrue(utilise_profil(CLIMATE_PROFIL))
        self.assertTrue(utilise_profil(CLIMATE_NONE))
        self.assertFalse(utilise_profil(CLIMATE_CONSTANTE))
        self.assertFalse(utilise_profil(CLIMATE_DJU))

    def test_normalisation_pour_les_comparaisons(self):
        """Une consigne enregistrée sous le nouveau nom et un modèle calculé
        sous l'ancien désignent le même modèle."""
        self.assertEqual(CLIMATE_PROFIL, normaliser_climat(CLIMATE_NONE))
        self.assertEqual(CLIMATE_PROFIL, normaliser_climat(CLIMATE_PROFIL))
        self.assertEqual(CLIMATE_CONSTANTE, normaliser_climat(CLIMATE_CONSTANTE))
        self.assertEqual(CLIMATE_DJU, normaliser_climat(CLIMATE_DJU))

    def test_l_ancien_nom_lit_toujours_la_baseline(self):
        """Le théorique d'un modèle `'none'` vient de son profil mensuel, pas
        de son `intercept` : c'est ce qui garantit qu'une ligne ancienne garde
        exactement les chiffres qu'elle avait."""
        self.assertAlmostEqual(
            420.0, theorique(CLIMATE_NONE, 9.9, 9.9, 777.0, 300.0, 50.0, 420.0))


class ConstanteTest(SimpleTestCase):
    """La constante — UN paramètre, porté par `intercept`.

    C'est le modèle de qui n'a pas de variable explicative, et tout son intérêt
    est de le dire : R² nul, mais des degrés de liberté qui rendent enfin
    CV(RMSE) et NMBE calculables sur une seule année de référence.
    """

    def test_ignore_le_climat_et_le_profil(self):
        """Ni DJU, ni DJF, ni la valeur du mois : seul `intercept` compte."""
        self.assertAlmostEqual(
            1200.0,
            theorique(CLIMATE_CONSTANTE, 9.9, 9.9, 1200.0, 300.0, 50.0, 420.0))

    def test_meme_valeur_tous_les_mois(self):
        """La propriété attendue : le théorique ne dépend plus du mois."""
        valeurs = {
            modele_brut(CLIMATE_CONSTANTE, 0.0, 0.0, 1200.0, dju, djf, profil)
            for dju, djf, profil in ((300.0, 0.0, 980.0), (0.0, 120.0, 1540.0), (0.0, 0.0, 0.0))
        }
        self.assertEqual({1200.0}, valeurs)

    def test_un_seul_parametre(self):
        self.assertEqual(1, nb_parametres(CLIMATE_CONSTANTE))
        # Le nombre de mois ne change rien : il ne concerne que le profil.
        self.assertEqual(1, nb_parametres(CLIMATE_CONSTANTE, 7))

    def test_r2_nul_par_construction(self):
        """Prédire la moyenne laisse des résidus égaux aux écarts à la moyenne :
        SCE = SCT, donc R² = 0. Ce zéro est un résultat — « ce poste n'est pas
        expliqué » — et non un modèle raté."""
        y = [900.0, 1100.0, 1300.0, 1500.0]
        moyenne = sum(y) / len(y)
        self.assertAlmostEqual(0.0, coefficient_determination(y, [moyenne] * len(y)))

    def test_indices_calculables_sur_une_seule_annee(self):
        """Le gain décisif face au profil mensuel : douze mois et un paramètre
        laissent onze degrés de liberté, là où douze paramètres n'en laissaient
        aucun et faisaient rendre `(None, None)`."""
        y = [1000.0] * 11 + [1120.0]
        moyenne = sum(y) / len(y)
        cv_rmse, nmbe = indices_qualite(y, [moyenne] * 12, nb_parametres(CLIMATE_CONSTANTE))
        self.assertIsNotNone(cv_rmse)
        self.assertIsNotNone(nmbe)
        # Le profil mensuel, sur les mêmes points, n'a aucun degré de liberté.
        self.assertEqual((None, None), indices_qualite(y, y, nb_parametres(CLIMATE_PROFIL, 12)))


class TheoriqueTest(SimpleTestCase):
    def test_une_variable_lit_la_bonne_serie(self):
        """`slope` est le coefficient de la première variable déclarée : pour
        'djf', c'est la série DJF qu'il multiplie, et les DJU sont ignorés."""
        self.assertAlmostEqual(
            0.6 * 300.0 + 200.0,
            theorique(CLIMATE_DJU, 0.6, None, 200.0, 300.0, 50.0, 0.0))
        self.assertAlmostEqual(
            0.6 * 50.0 + 200.0,
            theorique(CLIMATE_DJF, 0.6, None, 200.0, 300.0, 50.0, 0.0))

    def test_deux_variables(self):
        self.assertAlmostEqual(
            0.6 * 300.0 + 1.5 * 50.0 + 200.0,
            theorique(CLIMATE_DJU_DJF, 0.6, 1.5, 200.0, 300.0, 50.0, 0.0))

    def test_baseline_ignore_le_climat(self):
        self.assertAlmostEqual(
            420.0, theorique(CLIMATE_NONE, 9.9, 9.9, 9.9, 300.0, 50.0, 420.0))

    def test_jamais_negatif(self):
        """Une droite ajustée sur des mois de chauffe, prolongée jusqu'à un mois
        d'été, donne un théorique négatif — donc un gain supérieur à la
        consommation réelle."""
        self.assertEqual(0.0, theorique(CLIMATE_DJU, 0.6, None, -500.0, 0.0, 0.0, 0.0))
        self.assertEqual(0.0, theorique(CLIMATE_NONE, 0.0, None, 0.0, 0.0, 0.0, -10.0))


class IndicesQualiteTest(SimpleTestCase):
    """R², CV(RMSE) et NMBE — les trois indicateurs que montre la vue.

    Les attendus sont dérivés à la main sur des résidus choisis, pour ne pas
    vérifier l'algorithme par lui-même.
    """

    def test_modele_brut_ne_plafonne_pas(self):
        """`theorique` plancher à zéro, `modele_brut` non : c'est sur la valeur
        brute que se mesurent les résidus d'un ajustement."""
        self.assertAlmostEqual(
            -300.0, modele_brut(CLIMATE_DJU, 0.6, None, -300.0, 0.0, 0.0, 0.0))
        self.assertEqual(
            0.0, theorique(CLIMATE_DJU, 0.6, None, -300.0, 0.0, 0.0, 0.0))

    def test_nb_parametres(self):
        self.assertEqual(2, nb_parametres(CLIMATE_DJU))
        self.assertEqual(2, nb_parametres(CLIMATE_DJF))
        self.assertEqual(3, nb_parametres(CLIMATE_DJU_DJF))
        # Profil mensuel : une moyenne par mois PRÉSENT.
        self.assertEqual(12, nb_parametres(CLIMATE_PROFIL))
        self.assertEqual(12, nb_parametres(CLIMATE_NONE))
        self.assertEqual(7, nb_parametres(CLIMATE_NONE, 7))
        self.assertEqual(1, nb_parametres(CLIMATE_NONE, 0))

    def test_ajustement_parfait(self):
        """Aucun résidu : R² = 1, CV(RMSE) = 0, NMBE = 0."""
        y = [100.0, 200.0, 300.0, 400.0, 500.0]
        self.assertAlmostEqual(1.0, coefficient_determination(y, list(y)))
        cv, nmbe = indices_qualite(y, list(y), 2)
        self.assertAlmostEqual(0.0, cv)
        self.assertAlmostEqual(0.0, nmbe)

    def test_valeurs_derivees_a_la_main(self):
        """ȳ = 100, résidus ±10 sur quatre points, p = 2 donc n − p = 2.

        Σrésidus = 0 → NMBE = 0.
        Σrésidus² = 400 ; RMSE = √(400/2) = √200 ≈ 14,1421 ;
        CV(RMSE) = 14,1421/100 × 100 ≈ 14,14 %.
        """
        y = [90.0, 110.0, 90.0, 110.0]
        y_pred = [100.0, 100.0, 100.0, 100.0]
        cv, nmbe = indices_qualite(y, y_pred, 2)
        self.assertAlmostEqual(14.142135623730951, cv, places=9)
        self.assertAlmostEqual(0.0, nmbe, places=12)

    def test_biais_systematique_detecte(self):
        """Modèle qui sous-estime de 10 partout : ȳ = 100, n = 4, p = 2.

        Σrésidus = 40 → NMBE = 40/(2×100) × 100 = 20 % : hors du ±5 % de
        l'ASHRAE G14, et c'est bien ce que le NMBE est là pour attraper.
        """
        y = [100.0, 100.0, 100.0, 100.0]
        y_pred = [90.0, 90.0, 90.0, 90.0]
        _, nmbe = indices_qualite(y, y_pred, 2)
        self.assertAlmostEqual(20.0, nmbe, places=12)

    def test_indefini_sans_degre_de_liberte(self):
        """Autant de paramètres que de points : aucun degré de liberté
        résiduel. Le cas d'une baseline mensuelle sur une seule année."""
        y = [100.0, 120.0]
        self.assertEqual((None, None), indices_qualite(y, [100.0, 120.0], 2))
        self.assertEqual((None, None), indices_qualite(y, [100.0, 120.0], 5))
        self.assertEqual((None, None), indices_qualite([], [], 2))

    def test_indefini_si_moyenne_nulle(self):
        """On ne normalise pas par zéro — un compteur à consommation nulle n'a
        pas un mauvais modèle, il n'a pas d'indicateur."""
        self.assertEqual((None, None), indices_qualite([0.0, 0.0, 0.0], [0.0, 0.0, 0.0], 2))

    def test_r2_de_la_baseline_mensuelle(self):
        """La baseline a un R² : celui du mois de l'année comme seul prédicteur.

        Deux années, deux mois : janvier 100 et 140 (moyenne 120), juillet 20
        et 40 (moyenne 30). ȳ = 75.
        SCT = 25² + 65² + 55² + 35² = 625+4225+3025+1225 = 9100.
        SCE = 20² + 20² + 10² + 10² = 1000.
        R² = 1 − 1000/9100 ≈ 0,8901.
        """
        y = [100.0, 140.0, 20.0, 40.0]
        y_pred = [120.0, 120.0, 30.0, 30.0]
        self.assertAlmostEqual(1.0 - 1000.0 / 9100.0, coefficient_determination(y, y_pred), places=12)

    def test_r2_sans_point_ou_serie_plate(self):
        self.assertIsNone(coefficient_determination([], []))
        self.assertAlmostEqual(1.0, coefficient_determination([5.0, 5.0], [5.0, 5.0]))
        self.assertAlmostEqual(0.0, coefficient_determination([5.0, 5.0], [6.0, 4.0]))


class SaisonDeChauffeTest(SimpleTestCase):
    """`normaliser_mois` rend `()` pour « aucune restriction ».

    Trois entrées très différentes y mènent — rien, les douze mois, de
    l'illisible — et c'est voulu : dans les trois cas aucun mois n'est écarté.
    Les appelants qui doivent refuser l'illisible recomptent les mois valides
    eux-mêmes (`rp_analysis_run._mois_entier`), ce que vérifient leurs propres
    tests.
    """

    def test_liste_vide_ou_absente_vaut_toute_lannee(self):
        self.assertEqual((), normaliser_mois(None))
        self.assertEqual((), normaliser_mois([]))

    def test_douze_mois_valent_toute_lannee(self):
        self.assertEqual((), normaliser_mois(list(range(1, 13))))

    def test_tri_et_dedoublonnage(self):
        self.assertEqual((1, 3, 10), normaliser_mois([10, 3, 1, 3, '10']))

    def test_valeurs_hors_bornes_ecartees(self):
        self.assertEqual((2,), normaliser_mois([0, 2, 13, -1, 'mars', None]))

    def test_mois_actif_sans_restriction(self):
        """Saison vide : tous les mois comptent, comme avant cette saisie."""
        self.assertTrue(all(mois_actif((), mo) for mo in range(1, 13)))

    def test_mois_actif_avec_saison(self):
        saison = (10, 11, 12, 1, 2, 3)
        self.assertTrue(mois_actif(saison, 1))
        self.assertTrue(mois_actif(saison, 12))
        self.assertFalse(mois_actif(saison, 7))

    def test_theorique_nul_hors_saison_est_la_decision_de_lappelant(self):
        """`theorique` ne connaît pas la saison : c'est `rp_analysis_run` qui
        met zéro hors des mois retenus. Le test fige la composition des deux,
        qui est ce que voit l'utilisateur."""
        saison = (10, 11, 12, 1, 2, 3)
        attendu_janvier = 0.6 * 300.0 + 200.0
        for mois, attendu in ((1, attendu_janvier), (7, 0.0)):
            valeur = (theorique(CLIMATE_DJU, 0.6, None, 200.0, 300.0, 0.0, 0.0)
                      if mois_actif(saison, mois) else 0.0)
            self.assertAlmostEqual(attendu, valeur)
