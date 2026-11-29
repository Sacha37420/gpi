"""
Tests de `rp_meteo` — sans base, sans réseau.

**Ce qu'ils protègent.** Trois choses que l'écran ne montre pas : la formule
des degrés jours (une base mal placée inverse DJU et DJF sans que rien ne
casse), le choix des compteurs climatiques d'un bâtiment (prendre ceux du
voisin donne une régression plausible et fausse), et la modification d'un
mois (un facteur appliqué à la mauvaise liste additionne deux fois).

Toutes les valeurs sont choisies pour que le résultat se dérive à la main.
"""
import datetime

from django.test import SimpleTestCase

from .rp_meteo import (
    DEFAUT_BASE_DJF,
    DEFAUT_BASE_DJU,
    bornes_du_mois,
    compteurs_climat,
    coordonnees,
    degres_jours,
    niveau_de_ligne,
    periode_archive,
    repartir_total,
    serie_degres_jours,
    valider_bases,
)


class DegresJoursTest(SimpleTestCase):
    def test_jour_froid_ne_donne_que_des_dju(self):
        """Min 2, max 8 : moyenne 5 → DJU = 18 − 5 = 13, DJF = 0."""
        dju, djf = degres_jours(2.0, 8.0, 18.0, 24.0)
        self.assertEqual((13.0, 0.0), (dju, djf))

    def test_jour_chaud_ne_donne_que_des_djf(self):
        """Min 22, max 34 : moyenne 28 → DJU = 0, DJF = 28 − 24 = 4."""
        dju, djf = degres_jours(22.0, 34.0, 18.0, 24.0)
        self.assertEqual((0.0, 4.0), (dju, djf))

    def test_jour_tempere_ne_donne_rien(self):
        """Moyenne 20, entre les deux bases : ni chauffage ni refroidissement."""
        self.assertEqual((0.0, 0.0), degres_jours(15.0, 25.0, 18.0, 24.0))

    def test_bases_par_defaut(self):
        """18 °C et 24 °C, les valeurs que la page propose."""
        self.assertEqual(18.0, DEFAUT_BASE_DJU)
        self.assertEqual(24.0, DEFAUT_BASE_DJF)
        self.assertEqual(degres_jours(2.0, 8.0), degres_jours(2.0, 8.0, 18.0, 24.0))

    def test_serie_saute_et_compte_les_jours_sans_donnee(self):
        """Le deuxième jour n'a pas de maximum : il n'est ni inventé ni
        compté comme nul, il est sauté et compté."""
        serie, manquants = serie_degres_jours(
            ['2024-01-01', '2024-01-02', '2024-01-03'],
            [2.0, 3.0, 20.0], [8.0, None, 32.0], 18.0, 24.0)
        self.assertEqual(1, manquants)
        self.assertEqual([('2024-01-01', 13.0, 0.0), ('2024-01-03', 0.0, 2.0)], serie)

    def test_valider_bases_accepte_la_virgule_et_borne(self):
        self.assertEqual((18.5, 24.0), valider_bases('18,5', 24))
        with self.assertRaises(ValueError):
            valider_bases(180, 24)
        with self.assertRaises(ValueError):
            valider_bases(18, '')


class BatimentTest(SimpleTestCase):
    def test_coordonnees_lues_avec_virgule(self):
        self.assertEqual((47.5, 0.07), coordonnees('47,5', '0.07'))

    def test_coordonnees_absentes_ou_hors_bornes(self):
        self.assertIsNone(coordonnees(None, 2.0))
        self.assertIsNone(coordonnees('', 2.0))
        self.assertIsNone(coordonnees(480.0, 2.0))
        self.assertIsNone(coordonnees('abc', 2.0))

    def test_niveau_suit_les_replis_de_l_import(self):
        """L'import recopie le site dans le bâtiment absent et le bâtiment dans
        la section absente : ces copies ne font pas un niveau de plus."""
        self.assertEqual('site', niveau_de_ligne('S', 'S', 'S'))
        self.assertEqual('batiment', niveau_de_ligne('S', 'B1', 'B1'))
        self.assertEqual('section', niveau_de_ligne('S', 'B1', 'Z2'))
        self.assertEqual('site', niveau_de_ligne('S', '', ''))

    def test_periode_archive_bornee_au_retard_de_l_archive(self):
        """Des relevés jusqu'à hier : l'archive s'arrête sept jours avant."""
        aujourd_hui = datetime.date(2026, 10, 27)
        periode = periode_archive('2023-01-01 00:00:00', '2026-10-26 23:00:00', aujourd_hui)
        self.assertEqual((datetime.date(2023, 1, 1), datetime.date(2026, 10, 20)), periode)

    def test_periode_archive_vide_quand_tout_est_trop_recent(self):
        aujourd_hui = datetime.date(2026, 10, 27)
        self.assertIsNone(periode_archive('2026-10-22', '2026-10-26', aujourd_hui))
        self.assertIsNone(periode_archive(None, '2026-10-26', aujourd_hui))


class CompteursClimatTest(SimpleTestCase):
    def setUp(self):
        self.compteurs = [
            {'meter_id': 1, 'bat_id': 10, 'id_site': 'LILLE', 'level': 'batiment'},
            {'meter_id': 2, 'bat_id': 11, 'id_site': 'LILLE', 'level': 'batiment'},
            {'meter_id': 3, 'bat_id': 12, 'id_site': 'LILLE', 'level': 'site'},
            {'meter_id': 4, 'bat_id': 20, 'id_site': 'MARSEILLE', 'level': 'batiment'},
        ]

    def test_le_batiment_prend_ses_propres_compteurs(self):
        self.assertEqual([1], compteurs_climat(10, 'LILLE', self.compteurs))

    def test_sans_compteur_propre_ceux_de_niveau_site(self):
        """Le bâtiment 13 n'a rien : il prend la station du site (3), pas les
        DJU des bâtiments 10 et 11, qui ne décrivent que leurs toits."""
        self.assertEqual([3], compteurs_climat(13, 'LILLE', self.compteurs))

    def test_sans_station_de_site_tous_ceux_du_site(self):
        """Comportement historique de l'analyse, gardé pour les groupes qui
        n'ont que des DJU importés au niveau bâtiment."""
        sans_station = [m for m in self.compteurs if m['level'] != 'site']
        self.assertEqual([1, 2], compteurs_climat(13, 'LILLE', sans_station))

    def test_un_autre_site_ne_prete_rien(self):
        self.assertEqual([], compteurs_climat(30, 'LYON', self.compteurs))


class RepartirTotalTest(SimpleTestCase):
    def test_proportionnel(self):
        """[10, 30] → 80 : facteur 2, [20, 60]."""
        self.assertEqual([20.0, 60.0], repartir_total([10.0, 30.0], 80.0))

    def test_uniforme_quand_tout_est_nul(self):
        self.assertEqual([5.0, 5.0, 5.0], repartir_total([0.0, 0.0, 0.0], 15.0))

    def test_a_zero(self):
        self.assertEqual([0.0, 0.0], repartir_total([4.0, 6.0], 0.0))

    def test_refus_sans_releve_et_negatif(self):
        with self.assertRaises(ValueError):
            repartir_total([], 10.0)
        with self.assertRaises(ValueError):
            repartir_total([1.0], -1.0)

    def test_bornes_du_mois(self):
        self.assertEqual(('2024-02-01 00:00:00', '2024-02-29 23:59:59'), bornes_du_mois(2024, 2))
        self.assertEqual(('2023-12-01 00:00:00', '2023-12-31 23:59:59'), bornes_du_mois(2023, 12))
