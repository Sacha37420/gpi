"""Tests du catalogue et des règles d'échelle — sans base, sans réseau.

Enregistrés dans `backend/run_pure_tests.py`. Exécution depuis `backend/` :

    python run_pure_tests.py pyabcd.api.v1.transversalite.test_transversalite

Deux familles, et elles ne protègent pas de la même chose.

**Le catalogue** : ce qui s'y vérifie est structurel — injectivité des colonnes,
marge sous la troncature de `simplify`, cohérence des renvois (couverture,
composantes, bouclage), et dérivation des colonnes de site. Une faute y est
silencieuse en production : deux noms qui se simplifient pareil donnent **une**
colonne, et la seconde valeur écrase la première sans un mot.

**Ce que ces tests ne prouvent pas** : qu'aucun nom réservé ne collisionne avec
une colonne déjà présente dans une base déployée. Ils comparent le catalogue à
un échantillon de noms d'inputs connus (ci-dessous), pas aux 372 déclarés ni
aux colonnes réellement créées dans les parcs. Ce contrôle-là demande une base :
c'est le diagnostic du lot 0, et il peut encore faire renommer une entrée.

**Les règles d'échelle** : chaque cas est construit à la main, avec des nombres
dont le résultat se vérifie de tête. Deux tests sont là pour interdire une
faute précise, pas pour couvrir une ligne — `test_moyenne_de_moyennes_differe`
et `test_ratio_de_ratios_differe` montrent le chiffre faux à côté du bon.
"""

import json
import re
import unittest
from typing import ClassVar

from ..enrichment import provenance as prov
from ..Excel.excel_import_errors import ExcelImportError, ExcelImportErrors
from ..Utils.Text import simplify
from . import agregation as ag
from . import catalogue as cat
from . import consommations as cs
from . import controle_import as ci
from . import documentation as dc
from . import lecture_thermique as lt
from . import perimetres as pm
from . import projection as pj
from . import sondes as sd

#: Échantillon de noms d'inputs réellement déclarés par les méthodes de calcul
#: (migrations 0016 à 0028) et de colonnes de service du parc. Aucun nom réservé
#: ne doit se simplifier comme l'un d'eux. Échantillon et non liste complète :
#: voir l'avertissement en tête de fichier.
NOMS_EXISTANTS = (
    "Id Site", "Id Batiment", "Id Section", "_latitude_", "_longitude_",
    "Nom établissement", "Usage", "Adresse", "Commune", "Gestionnaire",
    "Année de rénovation majeure", "Nombre d'occupants", "Surface (SDP en m²)",
    "Densité d'occupation", "Présence d'équipements à fort dégagement calorifique",
    "Aménagement de la parcelle", "Type de végétalisation de la parcelle",
    "Les façades sont des façades rideaux",
    "Taux de vitrage du bâtiment (hors façades nord)",
    "Ratio de vitrages masqués (hors façades nord)",
    "COTATION Apports internes", "COTATION Aménagement de la parcelle",
    "COTATION Sensibilité canicule", "COTATION Risque canicule +2.7",
    "Jours à plus de 35 °C et nuits tropicales", "Niveau d'îlot de chaleur urbain",
    "fioul", "electricite", "gaz", "bois", "granules", "propane", "charbon",
    "surface", "dju", "djf", "intensitedusage", "intensitedeproduction",
)

#: Verrou de dénombrement. Une colonne de plus dans un parc n'est pas un détail
#: (chaque colonne élargit `{groupe}inputs`, rejointe à chaque étage de la
#: chaîne de CTE du compilateur SQL) : l'ajouter doit être un geste conscient,
#: qui passe par la mise à jour de ces trois nombres.
DECLAREES_ATTENDUES = 67
SITE_ATTENDUES = 59
TOTAL_ATTENDU = 126


class CatalogueStructure(unittest.TestCase):
    """Ce qui doit tenir pour que le catalogue soit utilisable en base."""

    def test_denombrement(self):
        self.assertEqual(len(cat.ENTREES_DECLAREES), DECLAREES_ATTENDUES)
        self.assertEqual(len(cat.entrees_site()), SITE_ATTENDUES)
        self.assertEqual(len(cat.CATALOGUE), TOTAL_ATTENDU)

    def test_cles_uniques(self):
        cles = [e.cle for e in cat.CATALOGUE]
        self.assertEqual(len(cles), len(set(cles)), "deux entrées partagent une clé")

    def test_noms_uniques(self):
        noms = [e.nom for e in cat.CATALOGUE]
        self.assertEqual(len(noms), len(set(noms)), "deux entrées partagent un nom affiché")

    def test_colonnes_injectives(self):
        """Deux noms réservés ne peuvent pas rendre la même colonne.

        C'est la faute la plus coûteuse du chantier : la seconde valeur écrirait
        par-dessus la première, et rien ne le dirait.
        """
        par_colonne = {}
        for entree in cat.CATALOGUE:
            autre = par_colonne.get(entree.colonne)
            self.assertIsNone(
                autre,
                f"« {entree.nom} » et « {autre.nom if autre else ''} » rendent la même "
                f"colonne {entree.colonne!r}",
            )
            par_colonne[entree.colonne] = entree
        self.assertEqual(len(par_colonne), len(cat.CATALOGUE))

    def test_colonnes_sont_des_identifiants_sql(self):
        """`simplify` ne rend que des lettres ; le compilateur SQL l'exige
        (`kind_compiler._IDENT_RE`)."""
        for entree in cat.CATALOGUE:
            self.assertRegex(entree.colonne, r'^[a-z][a-z0-9]*$', entree.nom)

    def test_marge_sous_la_troncature(self):
        """Aucune colonne ne doit atteindre le plafond de 50 caractères.

        `simplify` tronque à 50 sans rien dire. Une colonne de 50 caractères
        est peut-être déjà tronquée, et un nom voisin le serait au même endroit :
        on refuse d'approcher le plafond plutôt que de parier sur la marge.
        """
        for entree in cat.CATALOGUE:
            self.assertLess(
                len(entree.colonne), 50,
                f"« {entree.nom} » atteint le plafond de simplify : "
                f"{entree.colonne!r} ({len(entree.colonne)} caractères). Raccourcir le nom.",
            )

    def test_pas_de_collision_avec_les_noms_connus_du_parc(self):
        existantes = {simplify(nom) for nom in NOMS_EXISTANTS}
        for entree in cat.CATALOGUE:
            self.assertNotIn(
                entree.colonne, existantes,
                f"« {entree.nom} » collisionne avec un input déjà déclaré",
            )

    def test_types_connus(self):
        for entree in cat.CATALOGUE:
            self.assertIn(entree.type_input, cat.TYPE_SQL, entree.nom)
            self.assertIn(entree.type_sql, {'DOUBLE PRECISION', 'BIGINT', 'TEXT'}, entree.nom)

    def test_sources_et_echelles_connues(self):
        for entree in cat.CATALOGUE:
            self.assertIn(entree.source, cat.LIBELLE_SOURCE, entree.nom)
            self.assertIn(entree.echelle, cat.LIBELLE_ECHELLE, entree.nom)

    def test_regles_connues(self):
        for entree in cat.CATALOGUE:
            if entree.regle is None:
                continue  # colonne posée par la projection, jamais agrégée
            self.assertIn(entree.regle, ag.REGLES, entree.nom)

    def test_renvois_resolus(self):
        """Couverture, composantes et bouclage désignent des entrées existantes."""
        cles = set(cat.par_cle())
        for entree in cat.CATALOGUE:
            if entree.couverture is not None:
                self.assertIn(entree.couverture, cles, f"couverture de « {entree.nom} »")
            for autre in entree.composantes:
                self.assertIn(autre, cles, f"composante de « {entree.nom} »")
            for autre in entree.bouclage:
                self.assertIn(autre, cles, f"bouclage de « {entree.nom} »")

    def test_un_ratio_declare_ses_deux_composantes(self):
        for entree in cat.CATALOGUE:
            if entree.regle != ag.RATIO_DE_SOMMES:
                continue
            self.assertEqual(
                len(entree.composantes), 2,
                f"« {entree.nom} » : un ratio de sommes déclare (numérateur, dénominateur)",
            )

    def test_bouclage_sur_des_sommes(self):
        """Les familles qui doivent boucler sont des sommes, et il y en a cinq."""
        par_cle = cat.par_cle()
        boucleuses = [e for e in cat.ENTREES_DECLAREES if e.bouclage]
        self.assertEqual(len(boucleuses), 2, "déperdition hivernale et apport estival")
        for entree in boucleuses:
            self.assertEqual(len(entree.bouclage), len(cat.FAMILLES_FLUX))
            for cle in entree.bouclage:
                self.assertEqual(par_cle[cle].regle, ag.SOMME)

    def test_seuls_les_diagnostics_agregent_sur_tout_le_perimetre(self):
        """Décision du 2026-10-24 : la couverture exclut les périmés, donc un
        agrégat de site ne peut pas inclure ce que la couverture écarte. Trois
        colonnes font exception, et ce sont des diagnostics — sans quoi
        « Résultat périmé » ne dirait jamais « Oui », et « Bâtiments attendus »
        ne compterait pas les bâtiments sans résultat.
        """
        exceptions = {e.cle for e in cat.ENTREES_DECLAREES if e.sur_tout_le_perimetre}
        self.assertEqual(exceptions, {'batiments_attendus', 'bt_date_calcul', 'resultat_perime'})

    def test_un_jumeau_herite_de_la_portee_de_son_agregat(self):
        par_cle = cat.par_cle()
        for entree in cat.ENTREES_DECLAREES:
            if not entree.site:
                continue
            jumeau = par_cle[f'site__{entree.cle}']
            self.assertEqual(jumeau.sur_tout_le_perimetre, entree.sur_tout_le_perimetre,
                             entree.nom)

    def test_chaque_aide_dit_ce_que_vaut_une_ligne_potentielle(self):
        """Décision du 2026-10-24 : un potentiel reprend les valeurs du réel.
        Rien dans la ligne ne le dit — l'aide est le seul endroit où l'auteur
        d'une méthode peut l'apprendre, donc elle le dit partout."""
        for entree in cat.CATALOGUE:
            self.assertIn('potentielle', entree.aide, entree.nom)
            self.assertIn('avant', entree.aide, entree.nom)

    def test_une_colonne_structurelle_ne_sagrege_pas(self):
        for entree in cat.CATALOGUE:
            if entree.regle is None:
                self.assertFalse(
                    entree.site,
                    f"« {entree.nom} » est posée par la projection : pas de colonne de site",
                )


class CataloguePortee(unittest.TestCase):
    """L'échelle est une propriété de la colonne, et les colonnes de site sont
    dérivées."""

    def test_nom_de_site_insere_avant_l_unite(self):
        self.assertEqual(
            cat.nom_de_site('BT Besoin de chauffage (kWh)'),
            'BT Besoin de chauffage du site (kWh)',
        )
        self.assertEqual(
            cat.nom_de_site('BT Heures de la saison hivernale'),
            'BT Heures de la saison hivernale du site',
        )

    def test_les_jumeaux_sont_a_l_echelle_du_site(self):
        for entree in cat.entrees_site():
            self.assertEqual(entree.echelle, cat.ECHELLE_SITE, entree.nom)
            self.assertFalse(entree.site, "un jumeau n'engendre pas de jumeau")
            self.assertTrue(entree.cle.startswith('site__'), entree.cle)
            self.assertIn('du site', entree.nom)

    def test_un_jumeau_par_entree_marquee(self):
        marquees = {e.cle for e in cat.ENTREES_DECLAREES if e.site}
        jumeaux = {e.cle.removeprefix('site__') for e in cat.entrees_site()}
        self.assertEqual(marquees, jumeaux)

    def test_aucun_ratio_na_de_colonne_de_site(self):
        """Décision du 2026-10-24 : sommes et extrema seulement.

        Un kWh/m² de site se recalcule depuis les deux sommes ; l'exposer
        inviterait à le confondre avec celui du bâtiment.
        """
        for entree in cat.ENTREES_DECLAREES:
            if entree.regle == ag.RATIO_DE_SOMMES:
                self.assertFalse(entree.site, entree.nom)

    def test_la_couverture_d_un_jumeau_vise_un_jumeau(self):
        """Sinon un agrégat de site renverrait, pour sa couverture, à la colonne
        du bâtiment — qui vaut 1 et laisserait croire le site complet."""
        par_cle = cat.par_cle()
        for entree in cat.entrees_site():
            if entree.couverture is None:
                continue
            self.assertEqual(par_cle[entree.couverture].echelle, cat.ECHELLE_SITE, entree.nom)

    def test_les_dh_moyens_ont_une_colonne_de_site(self):
        """Exception assumée à « sommes et extrema » : la demande nomme
        explicitement le DH moyen par site."""
        par_cle = cat.par_cle()
        for mode in ('chauffage', 'refroidissement'):
            self.assertIn(f'site__dh_{mode}_moy', par_cle)
            self.assertEqual(par_cle[f'dh_{mode}_moy'].regle, ag.MOYENNE)


class CatalogueNoms(unittest.TestCase):

    def test_prefixes(self):
        for entree in cat.CATALOGUE:
            attendu = 'BT ' if entree.source == cat.SOURCE_BT else 'PR '
            self.assertTrue(entree.nom.startswith(attendu), entree.nom)

    def test_est_reserve_compare_les_formes_simplifiees(self):
        self.assertTrue(cat.est_reserve('BT Besoin de chauffage (kWh)'))
        # Casse, espaces et ponctuation ne protègent pas : c'est la colonne qui
        # collisionne, pas le texte.
        self.assertTrue(cat.est_reserve('bt   besoin de chauffage [kwh]'))
        self.assertFalse(cat.est_reserve('Besoin de chauffage retenu (kWh)'))
        self.assertFalse(cat.est_reserve(''))
        self.assertFalse(cat.est_reserve(None))

    def test_l_unite_fait_partie_du_nom(self):
        """« BT Besoin de chauffage » n'est PAS « BT Besoin de chauffage (kWh) ».

        Les deux ne se simplifient pas pareil, donc `est_reserve` ne reconnaît
        que le second. C'est précisément pour cela que les préfixes sont
        réservés en entier (`verdict`) : sans cela, un classeur écrivant le nom
        sans son unité déclarerait un input nouveau, jamais rempli.
        """
        self.assertFalse(cat.est_reserve('BT Besoin de chauffage'))
        statut, _entree, proches = cat.verdict('BT Besoin de chauffage')
        self.assertEqual(statut, cat.PREFIXE_INCONNU)
        self.assertIn('BT Besoin de chauffage (kWh)', proches)

    def test_entree_de(self):
        entree = cat.entree_de('bt besoin de chauffage kwh')
        self.assertIsNotNone(entree)
        self.assertEqual(entree.cle, 'heating_kwh')
        self.assertIsNone(cat.entree_de('Surface (SDP en m²)'))

    def test_verdict_reconnait_une_entree(self):
        statut, entree, proches = cat.verdict('BT Besoin de chauffage (kWh)')
        self.assertEqual(statut, cat.RESERVE)
        self.assertEqual(entree.cle, 'heating_kwh')
        self.assertEqual(proches, ())

    def test_verdict_laisse_passer_un_nom_libre(self):
        for nom in ('Surface (SDP en m²)', 'Besoin de chauffage retenu (kWh)', '', None):
            statut, entree, proches = cat.verdict(nom)
            self.assertEqual(statut, cat.LIBRE, repr(nom))
            self.assertIsNone(entree)
            self.assertEqual(proches, ())

    def test_un_prefixe_reserve_ne_se_lit_pas_sur_la_forme_simplifiee(self):
        """`simplify('Bâtiment …')` commence par « bt » : un input légitime ne
        doit pas être pris pour un nom réservé."""
        self.assertTrue(simplify('Bâtiment mitoyen').startswith('bt'))
        self.assertFalse(cat.porte_un_prefixe_reserve('Bâtiment mitoyen'))
        self.assertEqual(cat.verdict('Bâtiment mitoyen')[0], cat.LIBRE)
        self.assertFalse(cat.porte_un_prefixe_reserve('Prévision de travaux'))
        self.assertEqual(cat.verdict('Prévision de travaux')[0], cat.LIBRE)

    def test_un_prefixe_reserve_se_lit_quelle_que_soit_la_casse(self):
        for nom in ('BT quelque chose', 'bt quelque chose', 'Pr quelque chose'):
            self.assertTrue(cat.porte_un_prefixe_reserve(nom), nom)
            self.assertEqual(cat.verdict(nom)[0], cat.PREFIXE_INCONNU, nom)

    def test_toutes_les_entrees_passent_leur_propre_verdict(self):
        """Garde-fou de cohérence : aucun nom du catalogue ne doit être rendu
        `PREFIXE_INCONNU` par sa propre règle."""
        for entree in cat.CATALOGUE:
            statut, trouvee, _proches = cat.verdict(entree.nom)
            self.assertEqual(statut, cat.RESERVE, entree.nom)
            self.assertEqual(trouvee.cle, entree.cle)

    def test_par_source(self):
        bt = cat.par_source(cat.SOURCE_BT)
        pr = cat.par_source(cat.SOURCE_PR)
        self.assertEqual(len(bt) + len(pr), len(cat.CATALOGUE))
        self.assertTrue(all(e.source == cat.SOURCE_BT for e in bt))


class CatalogueAide(unittest.TestCase):
    """L'aide est la seule documentation que lit l'agent de saisie devant un
    champ grisé. Elle est bâtie par gabarit pour qu'aucune entrée n'y échappe."""

    def test_chaque_aide_dit_que_le_champ_ne_se_saisit_pas(self):
        for entree in cat.CATALOGUE:
            self.assertIn('ne se saisit pas', entree.aide, entree.nom)

    def test_chaque_aide_nomme_son_module_et_son_echelle(self):
        for entree in cat.CATALOGUE:
            self.assertIn(cat.LIBELLE_SOURCE[entree.source], entree.aide, entree.nom)
            self.assertIn(cat.LIBELLE_ECHELLE[entree.echelle], entree.aide, entree.nom)

    def test_l_avertissement_vide_nest_pas_zero_suit_la_couverture(self):
        for entree in cat.CATALOGUE:
            if entree.couverture is None:
                continue
            self.assertIn('Vide ne veut pas dire zéro', entree.aide, entree.nom)
            self.assertIn(cat.par_cle()[entree.couverture].nom, entree.aide, entree.nom)

    def test_l_aide_est_du_html_equilibre(self):
        """Contrôle grossier : autant de balises ouvertes que fermées. L'aide
        est insérée telle quelle dans le formulaire."""
        for entree in cat.CATALOGUE:
            ouvrantes = len(re.findall(r'<(?!/)', entree.aide))
            fermantes = len(re.findall(r'</', entree.aide))
            self.assertEqual(ouvrantes, fermantes, entree.nom)


class AgregationNombres(unittest.TestCase):

    def test_nombres_retient_le_numerique(self):
        self.assertEqual(ag.nombres([1, 2.5, '3', '4,5']), [1.0, 2.5, 3.0, 4.5])

    def test_nombres_ecarte_absences_et_non_nombres(self):
        self.assertEqual(ag.nombres([None, '', '  ', 'abc', 'NC']), [])

    def test_nombres_ecarte_nan_et_infinis(self):
        self.assertEqual(ag.nombres([float('nan'), float('inf'), float('-inf')]), [])

    def test_nombres_ecarte_les_booleens(self):
        """`True` vaudrait 1.0 : un « Oui » converti en booléen quelque part ne
        doit pas entrer dans une somme d'énergie."""
        self.assertEqual(ag.nombres([True, False]), [])

    def test_nombres_apparies_garde_les_places(self):
        self.assertEqual(ag.nombres_apparies([1, None, 'abc', '2']), [1.0, None, None, 2.0])


class AgregationRegles(unittest.TestCase):

    def test_somme(self):
        self.assertEqual(ag.somme([10, 20, 30]), 60.0)
        self.assertEqual(ag.somme([10, None, '', 20]), 30.0)

    def test_somme_sans_valeur_rend_none_et_non_zero(self):
        """Invariant n°1 : un site dont aucun bâtiment n'est calculé n'a pas une
        consommation nulle, il n'a pas de consommation connue."""
        self.assertIsNone(ag.somme([]))
        self.assertIsNone(ag.somme([None, None]))
        self.assertIsNone(ag.somme(None))

    def test_extrema(self):
        self.assertEqual(ag.maximum([26.4, 31.2, 28.0]), 31.2)
        self.assertEqual(ag.minimum([26.4, 31.2, 28.0]), 26.4)
        self.assertIsNone(ag.maximum([None]))
        self.assertIsNone(ag.minimum([]))

    def test_moyenne(self):
        self.assertEqual(ag.moyenne([10, 20, 30, 40]), 25.0)
        self.assertIsNone(ag.moyenne([]))

    def test_moyenne_de_moyennes_differe(self):
        """La faute que `moyenne` interdit de commettre par accident.

        Bâtiment A : une sonde à 100. Bâtiment B : trois sondes à 0.
        Moyenne des quatre sondes = 25. Moyenne des deux moyennes = 50.
        """
        sondes_a, sondes_b = [100.0], [0.0, 0.0, 0.0]
        juste = ag.moyenne(sondes_a + sondes_b)
        faux = ag.moyenne([ag.moyenne(sondes_a), ag.moyenne(sondes_b)])
        self.assertEqual(juste, 25.0)
        self.assertEqual(faux, 50.0)
        self.assertNotEqual(juste, faux)

    def test_ratio_de_sommes(self):
        # 100 kWh sur 10 m², 300 kWh sur 90 m² → 400 / 100 = 4 kWh/m².
        self.assertEqual(ag.ratio_de_sommes([100, 300], [10, 90]), 4.0)

    def test_ratio_de_ratios_differe(self):
        """L'autre faute. 10 kWh/m² et 3,33 kWh/m² → moyenne 6,67, et c'est faux."""
        juste = ag.ratio_de_sommes([100, 300], [10, 90])
        faux = ag.moyenne([100 / 10, 300 / 90])
        self.assertEqual(juste, 4.0)
        self.assertAlmostEqual(faux, 6.6666667, places=5)
        self.assertNotEqual(juste, faux)

    def test_ratio_refuse_un_denominateur_absent_ou_nul(self):
        self.assertIsNone(ag.ratio_de_sommes([100], [0]))
        self.assertIsNone(ag.ratio_de_sommes([100], []))
        self.assertIsNone(ag.ratio_de_sommes([], [10]))

    def test_moyenne_ponderee(self):
        # Un triangle de 90 m² à 1 kWh/m² et un de 10 m² à 10 kWh/m² :
        # pondérée = 190/100 = 1,9 ; non pondérée = 5,5.
        self.assertAlmostEqual(ag.moyenne_ponderee([1.0, 10.0], [90.0, 10.0]), 1.9)
        self.assertEqual(ag.moyenne([1.0, 10.0]), 5.5)

    def test_moyenne_ponderee_ignore_les_poids_nuls_et_absents(self):
        self.assertEqual(ag.moyenne_ponderee([5.0, 99.0], [2.0, 0.0]), 5.0)
        self.assertEqual(ag.moyenne_ponderee([5.0, 99.0], [2.0, None]), 5.0)
        self.assertIsNone(ag.moyenne_ponderee([5.0], [0.0]))

    def test_moyenne_ponderee_garde_les_couples_alignes(self):
        """Une valeur non numérique au milieu ne doit pas décaler les poids."""
        self.assertEqual(ag.moyenne_ponderee([1.0, 'NC', 3.0], [1.0, 1000.0, 1.0]), 2.0)

    def test_pire_cas_textuel(self):
        self.assertEqual(ag.pire_cas_textuel(['Non', 'Oui', 'Non']), 'Oui')
        self.assertEqual(ag.pire_cas_textuel(['Non', 'Non']), 'Non')
        self.assertEqual(ag.pire_cas_textuel(['non', ' OUI ']), 'Oui')
        self.assertIsNone(ag.pire_cas_textuel([]))
        self.assertIsNone(ag.pire_cas_textuel([None, '']))

    def test_identique(self):
        self.assertEqual(ag.identique([19.0, 19.0, 19.0]), 19.0)
        self.assertEqual(ag.identique(['2024-01-01', '2024-01-01']), '2024-01-01')
        self.assertIsNone(ag.identique([19.0, 20.0]), "deux références divergentes → vide")
        self.assertIsNone(ag.identique([]))

    def test_extrema_textuels_pour_les_dates(self):
        dates = ['2026-03-01T08:00:00', '2025-12-31T23:00:00']
        self.assertEqual(ag.min_texte(dates), '2025-12-31T23:00:00')
        self.assertEqual(ag.max_texte(dates), '2026-03-01T08:00:00')

    def test_une_date_ne_passe_pas_par_la_regle_numerique(self):
        """Raison d'être de `MIN_TEXTE` : `minimum` écarterait la valeur et
        rendrait `None` sans rien signaler."""
        self.assertIsNone(ag.minimum(['2026-03-01']))

    def test_couverture(self):
        self.assertEqual(
            ag.couverture([1.0, None, 3.0]),
            {'couverts': 2, 'total': 3, 'complete': False},
        )
        self.assertEqual(
            ag.couverture([1.0, 2.0]),
            {'couverts': 2, 'total': 2, 'complete': True},
        )
        self.assertEqual(
            ag.couverture([]),
            {'couverts': 0, 'total': 0, 'complete': False},
        )


class AgregationDispatch(unittest.TestCase):

    def test_agreger_couvre_toutes_les_regles_du_catalogue(self):
        """Aucune règle déclarée dans le catalogue ne doit faire lever
        `agreger` : c'est le contrat entre les deux modules."""
        utilisees = {e.regle for e in cat.CATALOGUE if e.regle is not None}
        for regle in sorted(utilisees):
            ag.agreger(regle, [1.0, 2.0], denominateurs=[1.0, 1.0])

    def test_agreger_refuse_une_regle_inconnue(self):
        with self.assertRaises(ag.RegleInconnue):
            ag.agreger('mediane', [1.0])

    def test_agreger_passe_les_poids_a_la_moyenne(self):
        self.assertAlmostEqual(
            ag.agreger(ag.MOYENNE, [1.0, 10.0], poids=[90.0, 10.0]), 1.9)
        self.assertEqual(ag.agreger(ag.MOYENNE, [1.0, 10.0]), 5.5)


class ControleImport(unittest.TestCase):
    """Lot 2 : ce qu'un classeur de méthode de calcul peut produire et lire.

    Les classeurs sont figurés par les listes que `ExcelReader` construit — le
    contrôle n'a jamais besoin du fichier lui-même, c'est ce qui le rend
    vérifiable ici.
    """

    FEUILLES_INPUT = ('sheet_Inputs!', 'sheet_inputs!')
    FEUILLES_DEFAUT = ('sheet_Defaults!', 'sheet_Validations!')

    RESERVE = 'BT Besoin de chauffage (kWh)'

    def controler(self, indicateurs=(), inputs=(), datas=()):
        return ci.controler(list(indicateurs), list(inputs), list(datas),
                            self.FEUILLES_INPUT, self.FEUILLES_DEFAUT)

    # ── Un classeur sain ──────────────────────────────────────────────────

    def test_un_classeur_sans_nom_reserve_passe(self):
        erreurs, corrections = self.controler(
            indicateurs=[{'name': 'Risque canicule', 'excel_simple_name': 'sheet_Ind!A2'}],
            inputs=[{'name': 'Surface (SDP en m²)', 'type': 'float',
                     'excel_simple_name': 'sheet_Inputs!M2'}],
        )
        self.assertEqual(erreurs, [])
        self.assertEqual(corrections, {})

    # ── Les sorties sont interdites ───────────────────────────────────────

    def test_un_indicateur_reserve_est_refuse(self):
        erreurs, _ = self.controler(
            indicateurs=[{'name': self.RESERVE, 'excel_simple_name': 'sheet_Ind!C2'}])
        self.assertEqual(len(erreurs), 1)
        erreur = erreurs[0]
        self.assertEqual(erreur.sheet, 'sheet_Ind')
        self.assertEqual(erreur.cell, 'C2')
        # Le message doit dire les trois choses : le nom est réservé, par quel
        # module il est produit, et qu'il reste lisible en entrée.
        self.assertIn('réservé', erreur.message)
        self.assertIn('Bilan thermique', erreur.message)
        self.assertIn('LIRE', erreur.hint)
        self.assertIn("donnée d'entrée", erreur.hint)

    def test_la_casse_et_la_ponctuation_ne_protegent_pas(self):
        erreurs, _ = self.controler(
            indicateurs=[{'name': 'bt   besoin de chauffage [kwh]',
                          'excel_simple_name': 'sheet_Ind!C2'}])
        self.assertEqual(len(erreurs), 1)

    def test_tout_le_catalogue_est_refuse_en_sortie(self):
        indicateurs = [{'name': e.nom, 'excel_simple_name': f'sheet_Ind!A{i}'}
                       for i, e in enumerate(cat.CATALOGUE)]
        erreurs, _ = self.controler(indicateurs=indicateurs)
        self.assertEqual(len(erreurs), len(cat.CATALOGUE))

    def test_un_prefixe_reserve_inconnu_est_refuse_avec_les_noms_proches(self):
        erreurs, _ = self.controler(
            indicateurs=[{'name': 'BT Besoin de chauffage',
                          'excel_simple_name': 'sheet_Ind!C2'}])
        self.assertEqual(len(erreurs), 1)
        self.assertIn('préfixe réservé', erreurs[0].message)
        self.assertIn(self.RESERVE, erreurs[0].hint)
        self.assertIn("L'unité fait partie du nom", erreurs[0].hint)

    def test_le_lot_est_rendu_en_entier(self):
        """Dix indicateurs fautifs rendent dix erreurs, pas une.

        Même discipline que le contrôle « indicateur sans formule » : un
        classeur se corrige d'un seul aller-retour.
        """
        indicateurs = [{'name': self.RESERVE, 'excel_simple_name': f'sheet_Ind!A{i}'}
                       for i in range(10)]
        erreurs, _ = self.controler(indicateurs=indicateurs)
        self.assertEqual(len(erreurs), 10)

    # ── Les valeurs par défaut aussi ──────────────────────────────────────

    def test_une_valeur_par_defaut_sur_un_nom_reserve_est_refusee(self):
        """Le contrôle qu'on oublie : la méthode écraserait la projection."""
        erreurs, _ = self.controler(
            inputs=[{'name': self.RESERVE, 'type': 'float',
                     'excel_simple_name': 'sheet_Inputs!D2'}],
            datas=[{'name': None, 'excel_simple_name': 'sheet_Defaults!D2'}],
        )
        self.assertEqual(len(erreurs), 1)
        # La cellule nommée est la FAUTIVE (celle de la feuille Default), pas
        # celle de l'input, qui est légitime.
        self.assertEqual(erreurs[0].sheet, 'sheet_Defaults')
        self.assertEqual(erreurs[0].cell, 'D2')
        self.assertIn('valeur par défaut', erreurs[0].message)

    def test_une_valeur_par_defaut_sur_un_input_libre_passe(self):
        erreurs, _ = self.controler(
            inputs=[{'name': 'Surface (SDP en m²)', 'type': 'float',
                     'excel_simple_name': 'sheet_Inputs!M2'}],
            datas=[{'name': None, 'excel_simple_name': 'sheet_Defaults!M2'}],
        )
        self.assertEqual(erreurs, [])

    def test_une_cellule_hors_feuille_default_nest_pas_une_sortie(self):
        """Une cellule intermédiaire de calcul n'écrit rien : elle ne doit pas
        être prise pour une valeur par défaut."""
        erreurs, _ = self.controler(
            inputs=[{'name': self.RESERVE, 'type': 'float',
                     'excel_simple_name': 'sheet_Inputs!D2'}],
            datas=[{'name': None, 'excel_simple_name': 'sheet_Calculs!D2'}],
        )
        self.assertEqual(erreurs, [])

    def test_les_feuilles_de_defaut_sont_un_argument(self):
        """Les deux listes de préfixes viennent de l'appelant, jamais d'une
        troisième copie dans ce module."""
        cibles = ci.cibles_par_defaut(
            [{'excel_simple_name': 'AUTRE_DEF!D2'}],
            [{'name': self.RESERVE, 'excel_simple_name': 'AUTRE_IN!D2'}],
            feuilles_input=('AUTRE_IN!',), feuilles_default=('AUTRE_DEF!',),
        )
        self.assertEqual(cibles, [{'name': self.RESERVE,
                                   'excel_simple_name': 'AUTRE_DEF!D2'}])

    # ── Les entrées sont autorisées, à conditions ─────────────────────────

    def test_une_entree_reservee_est_acceptee_et_corrigee(self):
        erreurs, corrections = self.controler(
            inputs=[{'name': self.RESERVE, 'type': 'float',
                     'excel_simple_name': 'sheet_Inputs!D2'}])
        self.assertEqual(erreurs, [])
        correction = corrections['sheet_Inputs!D2']
        self.assertEqual(correction['type'], 'float')
        self.assertIn('ne se saisit pas', correction['help'])

    def test_un_type_absent_est_corrige_en_silence(self):
        """Une absence n'est pas une divergence."""
        for type_vide in (None, '', '   '):
            erreurs, corrections = self.controler(
                inputs=[{'name': self.RESERVE, 'type': type_vide,
                         'excel_simple_name': 'sheet_Inputs!D2'}])
            self.assertEqual(erreurs, [], repr(type_vide))
            self.assertEqual(corrections['sheet_Inputs!D2']['type'], 'float')

    def test_un_type_declare_different_est_refuse(self):
        erreurs, corrections = self.controler(
            inputs=[{'name': self.RESERVE, 'type': 'str',
                     'excel_simple_name': 'sheet_Inputs!D2'}])
        self.assertEqual(len(erreurs), 1)
        self.assertIn('type est imposé', erreurs[0].message)
        self.assertEqual(corrections, {}, "rien n'est corrigé quand on refuse")

    def test_un_type_declare_identique_a_la_casse_pres_passe(self):
        erreurs, _ = self.controler(
            inputs=[{'name': 'BT Résultat périmé (oui/non)', 'type': 'oui/non',
                     'excel_simple_name': 'sheet_Inputs!E2'}])
        self.assertEqual(erreurs, [])

    def test_une_entree_a_prefixe_inconnu_est_refusee(self):
        erreurs, corrections = self.controler(
            inputs=[{'name': 'PR Gain', 'type': 'float',
                     'excel_simple_name': 'sheet_Inputs!F2'}])
        self.assertEqual(len(erreurs), 1)
        self.assertEqual(corrections, {})

    def test_tout_le_catalogue_est_accepte_en_entree(self):
        inputs = [{'name': e.nom, 'type': e.type_input,
                   'excel_simple_name': f'sheet_Inputs!A{i}'}
                  for i, e in enumerate(cat.CATALOGUE)]
        erreurs, corrections = self.controler(inputs=inputs)
        self.assertEqual(erreurs, [])
        self.assertEqual(len(corrections), len(cat.CATALOGUE))

    # ── Le branchement ────────────────────────────────────────────────────

    def test_appliquer_leve_le_lot_et_ne_corrige_rien(self):
        lecteur = _Lecteur(
            indicators=[{'name': self.RESERVE, 'excel_simple_name': 'sheet_Ind!C2'}],
            inputs=[{'name': self.RESERVE, 'type': 'str',
                     'excel_simple_name': 'sheet_Inputs!D2'}],
        )
        with self.assertRaises(ExcelImportErrors) as capture:
            ci.appliquer(lecteur, self.FEUILLES_INPUT, self.FEUILLES_DEFAUT)
        self.assertEqual(len(capture.exception.erreurs), 2)
        self.assertEqual(lecteur.inputs[0]['type'], 'str', "le classeur n'est pas touché")

    def test_appliquer_corrige_et_rend_les_noms_repris(self):
        lecteur = _Lecteur(
            inputs=[
                {'name': self.RESERVE, 'type': 'float',
                 'excel_simple_name': 'sheet_Inputs!D2'},
                {'name': 'Surface (SDP en m²)', 'type': 'float', 'help': 'à moi',
                 'excel_simple_name': 'sheet_Inputs!M2'},
            ],
        )
        reprises = ci.appliquer(lecteur, self.FEUILLES_INPUT, self.FEUILLES_DEFAUT)
        self.assertEqual(reprises, [self.RESERVE])
        self.assertIn('Bilan thermique', lecteur.inputs[0]['help'])
        self.assertEqual(lecteur.inputs[1]['help'], 'à moi', "un input libre est intact")

    def test_chaque_refus_est_affichable(self):
        """`str(erreur)` part tel quel à l'écran : ni vide, ni tronqué."""
        erreurs, _ = self.controler(
            indicateurs=[{'name': self.RESERVE, 'excel_simple_name': 'sheet_Ind!C2'},
                         {'name': 'BT inconnu', 'excel_simple_name': 'sheet_Ind!D2'}],
            inputs=[{'name': self.RESERVE, 'type': 'str',
                     'excel_simple_name': 'sheet_Inputs!D2'}],
        )
        self.assertEqual(len(erreurs), 3)
        for erreur in erreurs:
            self.assertIsInstance(erreur, ExcelImportError)
            self.assertGreater(len(str(erreur)), 80)
            self.assertIn('Suggestion', str(erreur))


class Perimetres(unittest.TestCase):
    """Lot 3 : le groupement du parc et ce qui s'écrit sur chaque ligne.

    Les parcs sont écrits à la main, et chaque attendu se vérifie de tête. Un
    `catalogue` réduit (`CAT`) sert aux calculs : exercer les 126 colonnes
    rendrait les attendus illisibles, et les règles ne dépendent pas de leur
    nombre. Deux tests exercent quand même le catalogue réel, pour vérifier que
    rien n'y manque.
    """

    #: Un catalogue de quatre colonnes, qui couvre les quatre cas : une somme,
    #: un extremum, un diagnostic à portée élargie, et la couverture.
    CAT = (
        cat.Entree('heating_kwh', 'BT Besoin de chauffage (kWh)', 'kWh', 'float',
                   cat.SOURCE_BT, cat.ECHELLE_BATIMENT, ag.SOMME, site=True,
                   couverture='batiments_calcules', precision='.'),
        cat.Entree('t_air_max_a_c', 'BT Température intérieure maximale (°C)', '°C', 'float',
                   cat.SOURCE_BT, cat.ECHELLE_BATIMENT, ag.MAXIMUM, site=True,
                   couverture='batiments_calcules', precision='.'),
        cat.Entree('resultat_perime', 'BT Résultat périmé (oui/non)', '', 'Oui/Non',
                   cat.SOURCE_BT, cat.ECHELLE_BATIMENT, ag.PIRE_CAS_TEXTUEL, site=True,
                   sur_tout_le_perimetre=True, precision='.'),
        cat.Entree('batiments_calcules', 'BT Bâtiments calculés', '', 'int',
                   cat.SOURCE_BT, cat.ECHELLE_BATIMENT, ag.SOMME, site=True, precision='.'),
        cat.Entree('batiments_attendus', 'BT Bâtiments attendus', '', 'int',
                   cat.SOURCE_BT, cat.ECHELLE_BATIMENT, ag.SOMME, site=True,
                   sur_tout_le_perimetre=True, precision='.'),
        cat.Entree('sections_batiment', 'BT Sections du bâtiment', '', 'int',
                   cat.SOURCE_BT, cat.ECHELLE_BATIMENT, None, precision='.'),
        cat.Entree('ligne_porteuse_batiment', 'BT Ligne porteuse du bâtiment (oui/non)', '',
                   'Oui/Non', cat.SOURCE_BT, cat.ECHELLE_BATIMENT, None, precision='.'),
        cat.Entree('ligne_porteuse_site', 'BT Ligne porteuse du site (oui/non)', '',
                   'Oui/Non', cat.SOURCE_BT, cat.ECHELLE_SITE, None, precision='.'),
    )

    def setUp(self):
        self.catalogue = self.CAT + cat.entrees_site(self.CAT)
        self.col = {e.cle: e.colonne for e in self.catalogue}

    # ── Groupement ────────────────────────────────────────────────────────

    def test_une_ligne_est_une_section_et_se_groupe_par_les_identifiants(self):
        groupement = pm.grouper([
            pm.Ligne(1, 'S1', 'B1', 'SECT1'),
            pm.Ligne(2, 'S1', 'B1', 'SECT2'),
            pm.Ligne(3, 'S1', 'B2', 'SECT1'),
            pm.Ligne(4, 'S2', 'B1', 'SECT1'),
        ])
        self.assertEqual(sorted(groupement.batiments), [('S1', 'B1'), ('S1', 'B2'), ('S2', 'B1')])
        self.assertEqual([ligne.id for ligne in groupement.batiments[('S1', 'B1')]], [1, 2])
        self.assertEqual(groupement.sites['S1'], (('S1', 'B1'), ('S1', 'B2')))
        self.assertEqual(groupement.sites['S2'], (('S2', 'B1'),))

    def test_une_section_unique_vaut_son_batiment_et_son_site(self):
        """La coïncidence du § 2.1 : aucun cas particulier à coder."""
        groupement = pm.grouper([pm.Ligne(1, 'S1', 'B1', 'SECT1')])
        self.assertEqual(groupement.batiments[('S1', 'B1')][0].id, 1)
        self.assertEqual(groupement.sites, {'S1': (('S1', 'B1'),)})

    def test_les_identifiants_sont_normalises(self):
        ligne = pm.ligne_depuis({'id': 7, 'idsite': '  S1 ', 'idbatiment': 'B1',
                                 'idsection': '   '})
        self.assertEqual((ligne.site, ligne.batiment, ligne.section), ('S1', 'B1', None))

    def test_une_ligne_sans_cle_est_comptee_a_part(self):
        groupement = pm.grouper([
            pm.Ligne(1, 'S1', None, 'SECT1'),
            pm.Ligne(2, None, 'B1', 'SECT1'),
            pm.Ligne(3, 'S1', 'B1', None),
        ])
        self.assertEqual([ligne.id for ligne in groupement.sans_cle], [1, 2])
        self.assertEqual(groupement.batiments[('S1', 'B1')][0].id, 3,
                         "une section absente n'empêche pas d'identifier le bâtiment")

    def test_une_ligne_est_potentielle_quand_les_trois_identifiants_le_sont(self):
        self.assertTrue(pm.Ligne(1, 'S1_POT', 'B1_POT', 'SECT1_POT').potentielle)
        # Un seul suffixe ne fait pas un scénario : même condition que
        # `sites.read_rows` et `Groups.get_bats_id`.
        self.assertFalse(pm.Ligne(2, 'S1_POT', 'B1', 'SECT1').potentielle)
        self.assertFalse(pm.Ligne(3, 'S1_POT', 'B1_POT', None).potentielle)

    def test_une_potentielle_se_rattache_au_batiment_reel(self):
        groupement = pm.grouper([
            pm.Ligne(1, 'S1', 'B1', 'SECT1'),
            pm.Ligne(2, 'S1_POT', 'B1_POT', 'SECT1_POT'),
        ])
        self.assertEqual(list(groupement.batiments), [('S1', 'B1')])
        self.assertEqual([ligne.id for ligne in groupement.potentielles[('S1', 'B1')]], [2])
        self.assertEqual(groupement.orphelines, ())

    def test_une_potentielle_sans_reel_est_orpheline(self):
        groupement = pm.grouper([pm.Ligne(2, 'S9_POT', 'B9_POT', 'SECT9_POT')])
        self.assertEqual([ligne.id for ligne in groupement.orphelines], [2])
        self.assertEqual(groupement.batiments, {})

    # ── La reprise sur les sections ───────────────────────────────────────

    def ecrire(self, lignes, resultats, resultats_site=None):
        return pm.valeurs_par_ligne(pm.grouper(lignes), resultats, resultats_site,
                                    catalogue=self.catalogue)

    def test_toutes_les_sections_reprennent_la_valeur_du_batiment(self):
        sortie = self.ecrire(
            [pm.Ligne(1, 'S1', 'B1', 'SECT1'), pm.Ligne(2, 'S1', 'B1', 'SECT2')],
            {('S1', 'B1'): pm.Resultat({'heating_kwh': 120000.0})},
        )
        for identifiant in (1, 2):
            self.assertEqual(sortie[identifiant][self.col['heating_kwh']], 120000.0)
            self.assertEqual(sortie[identifiant][self.col['sections_batiment']], 2)
        # Et c'est bien une reprise, pas une répartition : 120 000 et non 60 000.
        self.assertEqual(sortie[1][self.col['heating_kwh']], 120000.0)

    def test_la_ligne_porteuse_est_unique_par_batiment_et_par_site(self):
        sortie = self.ecrire(
            [pm.Ligne(3, 'S1', 'B1', 'SECT1'), pm.Ligne(1, 'S1', 'B1', 'SECT2'),
             pm.Ligne(2, 'S1', 'B2', 'SECT1')],
            {},
        )
        porteuses_bat = [i for i in sortie
                         if sortie[i][self.col['ligne_porteuse_batiment']] == 'Oui']
        porteuses_site = [i for i in sortie
                          if sortie[i][self.col['ligne_porteuse_site']] == 'Oui']
        self.assertEqual(sorted(porteuses_bat), [1, 2], "une par bâtiment, le plus petit id")
        self.assertEqual(porteuses_site, [1], "une seule pour tout le site")

    def test_une_somme_filtree_sur_la_porteuse_ne_compte_pas_deux_fois(self):
        """Le remède au double compte : trois sections, un seul bâtiment."""
        sortie = self.ecrire(
            [pm.Ligne(i, 'S1', 'B1', f'SECT{i}') for i in range(1, 4)],
            {('S1', 'B1'): pm.Resultat({'heating_kwh': 100.0})},
        )
        self.assertEqual(len(sortie), 3)
        brut = sum(v[self.col['heating_kwh']] for v in sortie.values())
        filtre = sum(v[self.col['heating_kwh']] for v in sortie.values()
                     if v[self.col['ligne_porteuse_batiment']] == 'Oui')
        self.assertEqual(brut, 300.0, "la somme naïve compte le bâtiment trois fois")
        self.assertEqual(filtre, 100.0)

    # ── Couverture et résultats périmés ───────────────────────────────────

    def test_un_batiment_sans_resultat_porte_une_couverture_a_zero(self):
        sortie = self.ecrire([pm.Ligne(1, 'S1', 'B1', 'SECT1')], {})
        self.assertEqual(sortie[1][self.col['batiments_calcules']], 0)
        self.assertEqual(sortie[1][self.col['batiments_attendus']], 1)
        self.assertIsNone(sortie[1][self.col['heating_kwh']])

    def test_un_resultat_perime_est_projete_mais_ne_compte_pas(self):
        """Décision du 2026-10-24 : la valeur est visible, la porte est fermée."""
        sortie = self.ecrire(
            [pm.Ligne(1, 'S1', 'B1', 'SECT1')],
            {('S1', 'B1'): pm.Resultat({'heating_kwh': 120000.0, 'resultat_perime': 'Oui'},
                                       perime=True)},
        )
        self.assertEqual(sortie[1][self.col['heating_kwh']], 120000.0)
        self.assertEqual(sortie[1][self.col['resultat_perime']], 'Oui')
        self.assertEqual(sortie[1][self.col['batiments_calcules']], 0)

    # ── Agrégats de site ──────────────────────────────────────────────────

    def test_les_consommations_se_somment_entre_batiments(self):
        """« des différents bâtiments et pas section » : trois sections, deux
        bâtiments, et la somme du site vaut les deux bâtiments."""
        sortie = self.ecrire(
            [pm.Ligne(1, 'S1', 'B1', 'SECT1'), pm.Ligne(2, 'S1', 'B1', 'SECT2'),
             pm.Ligne(3, 'S1', 'B2', 'SECT1')],
            {('S1', 'B1'): pm.Resultat({'heating_kwh': 100.0}),
             ('S1', 'B2'): pm.Resultat({'heating_kwh': 30.0})},
        )
        for identifiant in (1, 2, 3):
            self.assertEqual(sortie[identifiant][self.col['site__heating_kwh']], 130.0)

    def test_tmax_devient_le_max_des_tmax(self):
        sortie = self.ecrire(
            [pm.Ligne(1, 'S1', 'B1', 'SECT1'), pm.Ligne(2, 'S1', 'B2', 'SECT1')],
            {('S1', 'B1'): pm.Resultat({'t_air_max_a_c': 28.4}),
             ('S1', 'B2'): pm.Resultat({'t_air_max_a_c': 31.2})},
        )
        self.assertEqual(sortie[1][self.col['site__t_air_max_a_c']], 31.2)

    def test_un_site_partiel_le_dit(self):
        sortie = self.ecrire(
            [pm.Ligne(i, 'S1', f'B{i}', 'SECT1') for i in range(1, 4)],
            {('S1', 'B1'): pm.Resultat({'heating_kwh': 100.0})},
        )
        self.assertEqual(len(sortie), 3)
        # La somme ne porte que sur le bâtiment calculé, et la couverture le dit.
        self.assertEqual(sortie[1][self.col['site__heating_kwh']], 100.0)
        self.assertEqual(sortie[1][self.col['site__batiments_calcules']], 1)
        self.assertEqual(sortie[1][self.col['site__batiments_attendus']], 3)

    def test_un_site_sans_batiment_calcule_le_dit_par_zero(self):
        """Lot 5 : couverture nulle, colonnes vides — et la couverture elle-même
        à 0, pas vide : c'est la colonne qu'une formule teste."""
        sortie = self.ecrire(
            [pm.Ligne(1, 'S1', 'B1', 'SECT1'), pm.Ligne(2, 'S1', 'B2', 'SECT1')],
            {('S1', 'B1'): pm.Resultat({'heating_kwh': 900.0, 'resultat_perime': 'Oui'},
                                       perime=True)},
        )
        self.assertEqual(sortie[1][self.col['site__batiments_calcules']], 0)
        self.assertEqual(sortie[1][self.col['site__batiments_attendus']], 2)
        self.assertIsNone(sortie[1][self.col['site__heating_kwh']])
        self.assertEqual(sortie[1][self.col['site__resultat_perime']], 'Oui')

    def test_un_perime_est_exclu_de_la_somme_mais_pas_du_diagnostic(self):
        """Les deux faces de la décision, dans un seul parc.

        B1 frais (100), B2 périmé (900) : la somme du site vaut 100 et non
        1000, la couverture vaut 1 sur 2, et « Résultat périmé du site » dit
        « Oui » — ce qu'il ne pourrait pas dire si son propre agrégat écartait
        les périmés.
        """
        sortie = self.ecrire(
            [pm.Ligne(1, 'S1', 'B1', 'SECT1'), pm.Ligne(2, 'S1', 'B2', 'SECT1')],
            {('S1', 'B1'): pm.Resultat({'heating_kwh': 100.0, 'resultat_perime': 'Non'}),
             ('S1', 'B2'): pm.Resultat({'heating_kwh': 900.0, 'resultat_perime': 'Oui'},
                                       perime=True)},
        )
        self.assertEqual(sortie[1][self.col['site__heating_kwh']], 100.0)
        self.assertEqual(sortie[1][self.col['site__batiments_calcules']], 1)
        self.assertEqual(sortie[1][self.col['site__batiments_attendus']], 2)
        self.assertEqual(sortie[1][self.col['site__resultat_perime']], 'Oui')

    def test_deux_sites_ne_se_melangent_pas(self):
        sortie = self.ecrire(
            [pm.Ligne(1, 'S1', 'B1', 'SECT1'), pm.Ligne(2, 'S2', 'B1', 'SECT1')],
            {('S1', 'B1'): pm.Resultat({'heating_kwh': 100.0}),
             ('S2', 'B1'): pm.Resultat({'heating_kwh': 7.0})},
        )
        self.assertEqual(sortie[1][self.col['site__heating_kwh']], 100.0)
        self.assertEqual(sortie[2][self.col['site__heating_kwh']], 7.0)

    def test_une_colonne_de_site_fournie_par_le_module(self):
        """Quelques colonnes sont produites directement à l'échelle du site
        (une sonde posée au niveau du site) : aucun agrégat à faire."""
        catalogue = self.CAT + (
            cat.Entree('sondes_hors_batiment', 'PR Sondes hors du bâtiment (oui/non)', '',
                       'Oui/Non', cat.SOURCE_PR, cat.ECHELLE_SITE, ag.PIRE_CAS_TEXTUEL,
                       precision='.'),
        )
        catalogue += cat.entrees_site(catalogue)
        sortie = pm.valeurs_par_ligne(
            pm.grouper([pm.Ligne(1, 'S1', 'B1', 'SECT1')]), {},
            {'S1': pm.Resultat({'sondes_hors_batiment': 'Oui'})},
            catalogue=catalogue,
        )
        colonne = cat.par_cle(catalogue)['sondes_hors_batiment'].colonne
        self.assertEqual(sortie[1][colonne], 'Oui')

    #: Une somme de performance réelle et une moyenne, pour les deux tests qui
    #: suivent : leur source n'est pas le bilan thermique.
    CAT_PR = (
        cat.Entree('conso_mesuree_kwh', 'PR Consommation mesurée (kWh)', 'kWh', 'float',
                   cat.SOURCE_PR, cat.ECHELLE_BATIMENT, ag.SOMME, site=True, precision='.'),
        cat.Entree('dh_chauffage_moy', 'PR Degrés-heures de chauffage moyen (°C·h)', '°C·h',
                   'float', cat.SOURCE_PR, cat.ECHELLE_BATIMENT, ag.MOYENNE, site=True,
                   precision='.'),
    )

    def ecrire_pr(self, lignes, resultats, resultats_site=None):
        catalogue = self.CAT + self.CAT_PR
        catalogue += cat.entrees_site(catalogue)
        col = {e.cle: e.colonne for e in catalogue}
        return pm.valeurs_par_ligne(pm.grouper(lignes), resultats, resultats_site,
                                    catalogue=catalogue), col

    def test_des_mesures_sans_etude_ne_font_pas_un_batiment_calcule(self):
        """Un bâtiment qui n'a que des relevés n'a pas de bilan thermique : la
        couverture thermique reste à 0, et ses consommations s'additionnent
        quand même au site — la couverture thermique ne filtre que le thermique."""
        sortie, col = self.ecrire_pr(
            [pm.Ligne(1, 'S1', 'B1', 'SECT1'), pm.Ligne(2, 'S1', 'B2', 'SECT1')],
            {('S1', 'B1'): pm.Resultat({'heating_kwh': 100.0, 'conso_mesuree_kwh': 10.0}),
             ('S1', 'B2'): pm.Resultat({'conso_mesuree_kwh': 32.0}, bilan_thermique=False)},
        )
        self.assertEqual(sortie[2][col['batiments_calcules']], 0)
        self.assertEqual(sortie[1][col['site__batiments_calcules']], 1)
        self.assertEqual(sortie[1][col['site__heating_kwh']], 100.0)
        self.assertEqual(sortie[1][col['site__conso_mesuree_kwh']], 42.0)

    def test_une_moyenne_de_site_ne_se_deduit_jamais_des_batiments(self):
        """Fournie par le module, elle est reprise ; sinon elle reste vide —
        jamais la moyenne des moyennes (ici 300 au lieu de 340)."""
        lignes = [pm.Ligne(1, 'S1', 'B1', 'SECT1'), pm.Ligne(2, 'S1', 'B2', 'SECT1')]
        resultats = {('S1', 'B1'): pm.Resultat({'dh_chauffage_moy': 100.0}, bilan_thermique=False),
                     ('S1', 'B2'): pm.Resultat({'dh_chauffage_moy': 500.0}, bilan_thermique=False)}
        sortie, col = self.ecrire_pr(lignes, resultats)
        self.assertIsNone(sortie[1][col['site__dh_chauffage_moy']])
        sortie, col = self.ecrire_pr(lignes, resultats,
                                     {'S1': pm.Resultat({'site__dh_chauffage_moy': 340.0})})
        self.assertEqual(sortie[2][col['site__dh_chauffage_moy']], 340.0)

    # ── Lignes potentielles ───────────────────────────────────────────────

    def test_une_potentielle_reprend_les_valeurs_du_reel(self):
        """Décision du 2026-10-24."""
        sortie = self.ecrire(
            [pm.Ligne(1, 'S1', 'B1', 'SECT1'),
             pm.Ligne(2, 'S1_POT', 'B1_POT', 'SECT1_POT')],
            {('S1', 'B1'): pm.Resultat({'heating_kwh': 120000.0})},
        )
        self.assertEqual(sortie[2][self.col['heating_kwh']], 120000.0)
        self.assertEqual(sortie[2][self.col['batiments_calcules']], 1)

    def test_une_potentielle_nest_jamais_porteuse(self):
        """Sinon un filtre sur la porteuse compterait le bâtiment deux fois."""
        sortie = self.ecrire(
            [pm.Ligne(1, 'S1', 'B1', 'SECT1'),
             pm.Ligne(2, 'S1_POT', 'B1_POT', 'SECT1_POT')],
            {('S1', 'B1'): pm.Resultat({'heating_kwh': 100.0})},
        )
        self.assertEqual(sortie[2][self.col['ligne_porteuse_batiment']], 'Non')
        self.assertEqual(sortie[2][self.col['ligne_porteuse_site']], 'Non')
        filtre = sum(v[self.col['heating_kwh']] for v in sortie.values()
                     if v[self.col['ligne_porteuse_batiment']] == 'Oui')
        self.assertEqual(filtre, 100.0)

    def test_une_potentielle_orpheline_est_videe(self):
        sortie = self.ecrire([pm.Ligne(2, 'S9_POT', 'B9_POT', 'SECT9_POT')], {})
        self.assertTrue(all(v is None for v in sortie[2].values()))

    # ── Idempotence et nettoyage ──────────────────────────────────────────

    def test_toute_ligne_recoit_toutes_les_colonnes(self):
        """Ce qui rend la projection auto-nettoyante : une colonne inconnue est
        écrite à None, et non laissée telle quelle."""
        attendues = {e.colonne for e in self.catalogue}
        sortie = self.ecrire(
            [pm.Ligne(1, 'S1', 'B1', 'SECT1'), pm.Ligne(2, None, None, None),
             pm.Ligne(3, 'S9_POT', 'B9_POT', 'SECT9_POT')],
            {},
        )
        self.assertEqual(set(sortie), {1, 2, 3})
        for identifiant, colonnes in sortie.items():
            self.assertEqual(set(colonnes), attendues, identifiant)

    def test_rejouer_donne_le_meme_resultat(self):
        lignes = [pm.Ligne(1, 'S1', 'B1', 'SECT1'), pm.Ligne(2, 'S1', 'B2', 'SECT1')]
        resultats = {('S1', 'B1'): pm.Resultat({'heating_kwh': 100.0})}
        self.assertEqual(self.ecrire(lignes, resultats), self.ecrire(lignes, resultats))

    # ── Le catalogue réel ─────────────────────────────────────────────────

    def test_le_catalogue_reel_passe_sans_trou(self):
        """Toutes les colonnes des 126 entrées sont écrites, et les trois
        colonnes structurelles sont bien calculées ici."""
        sortie = pm.valeurs_par_ligne(
            pm.grouper([pm.Ligne(1, 'S1', 'B1', 'SECT1'), pm.Ligne(2, 'S1', 'B1', 'SECT2')]),
            {('S1', 'B1'): pm.Resultat({'heating_kwh': 100.0, 'dh_26': 42.0})},
        )
        colonnes = cat.colonnes()
        self.assertEqual(set(sortie[1]), set(colonnes))
        reel = cat.par_cle()
        self.assertEqual(sortie[1][reel['sections_batiment'].colonne], 2)
        self.assertEqual(sortie[1][reel['heating_kwh'].colonne], 100.0)
        self.assertEqual(sortie[1][reel['site__dh_26'].colonne], 42.0)

    def test_une_structurelle_inconnue_est_refusee(self):
        catalogue = self.CAT + (
            cat.Entree('inventee', 'BT Colonne inventée', '', 'float',
                       cat.SOURCE_BT, cat.ECHELLE_BATIMENT, None, precision='.'),
        )
        with self.assertRaises(pm.ProjectionImpossible):
            pm.valeurs_par_ligne(pm.grouper([pm.Ligne(1, 'S1', 'B1', 'SECT1')]), {},
                                 catalogue=catalogue)

    def test_un_ratio_marque_pour_le_site_est_refuse(self):
        """Un ratio de sommes ne peut pas s'agréger depuis des valeurs déjà
        divisées : le refus nomme la colonne plutôt que de rendre un chiffre."""
        catalogue = self.CAT + (
            cat.Entree('kwh_m2', 'BT Besoin surfacique (kWh/m²)', 'kWh/m²', 'float',
                       cat.SOURCE_BT, cat.ECHELLE_BATIMENT, ag.RATIO_DE_SOMMES,
                       composantes=('heating_kwh', 'heating_kwh'), site=True, precision='.'),
        )
        catalogue += cat.entrees_site(catalogue)
        with self.assertRaises(pm.ProjectionImpossible):
            pm.valeurs_par_ligne(pm.grouper([pm.Ligne(1, 'S1', 'B1', 'SECT1')]),
                                 {('S1', 'B1'): pm.Resultat({'kwh_m2': 1.0})},
                                 catalogue=catalogue)


class Sondes(unittest.TestCase):
    """Lot 4 : les degrés-heures mesurés — paramètres, périmètres, statistiques."""

    def lignes(self, *triplets):
        """Raccourci : (meter_id, mois, dh) à t_ref 19, mode chauffage, un calcul."""
        return [sd.LigneDH(m, sd.MODE_CHAUFFAGE, 19.0, mois, dh, '2026-10-01T10:00:00')
                for m, mois, dh in triplets]

    # ── Le dernier calcul fait foi, sonde par sonde (D6) ──────────────────

    def test_chaque_sonde_garde_sa_derniere_execution(self):
        lignes = [
            sd.LigneDH(1, sd.MODE_CHAUFFAGE, 19.0, '2025-01', 700.0, '2026-01-01T09:00:00'),
            sd.LigneDH(1, sd.MODE_CHAUFFAGE, 20.0, '2025-01', 900.0, '2026-06-01T09:00:00'),
            sd.LigneDH(1, sd.MODE_CHAUFFAGE, 20.0, '2025-02', 800.0, '2026-06-01T09:00:00'),
        ]
        execution = sd.dernieres_executions(lignes)[sd.MODE_CHAUFFAGE][1]
        self.assertEqual((execution.t_ref, execution.debut, execution.fin, execution.total),
                         (20.0, '2025-01', '2025-02', 1700.0))

    def test_un_calcul_partiel_ne_retire_rien_aux_autres_sondes(self):
        """Le cas qui a fait préciser D6 : `rp_degree_hours` relancé sur la seule
        sonde 2 ne doit pas faire disparaître la sonde 1, calculée avant."""
        lignes = [
            sd.LigneDH(1, sd.MODE_CHAUFFAGE, 19.0, '2025-01', 700.0, '2026-01-01T09:00:00'),
            sd.LigneDH(2, sd.MODE_CHAUFFAGE, 19.0, '2025-01', 500.0, '2026-06-01T09:00:00'),
        ]
        executions = sd.dernieres_executions(lignes)[sd.MODE_CHAUFFAGE]
        self.assertEqual({i: e.total for i, e in executions.items()}, {1: 700.0, 2: 500.0})

    def test_chaque_mode_a_ses_propres_executions(self):
        lignes = [
            sd.LigneDH(1, sd.MODE_CHAUFFAGE, 19.0, '2025-01', 700.0, '2026-01-01T09:00:00'),
            sd.LigneDH(1, sd.MODE_REFROIDISSEMENT, 26.0, '2025-07', 120.0, '2026-02-01T09:00:00'),
        ]
        executions = sd.dernieres_executions(lignes)
        self.assertEqual(executions[sd.MODE_CHAUFFAGE][1].t_ref, 19.0)
        self.assertEqual(executions[sd.MODE_REFROIDISSEMENT][1].t_ref, 26.0)

    def test_un_mode_absent_na_pas_de_parametres_par_defaut(self):
        """Inventer 19 °C serait affirmer sans source."""
        executions = sd.dernieres_executions(self.lignes((1, '2025-01', 700.0)))
        self.assertNotIn(sd.MODE_REFROIDISSEMENT, executions)
        self.assertEqual(sd.dernieres_executions([]), {})

    def test_la_somme_ne_prend_que_l_execution_retenue(self):
        """Un mois laissé par une exécution antérieure ne s'ajoute pas : sinon la
        somme couvrirait une période que les colonnes de période ne décrivent pas."""
        lignes = [
            sd.LigneDH(1, sd.MODE_CHAUFFAGE, 19.0, '2024-01', 999.0, '2026-01-01T09:00:00'),
            sd.LigneDH(1, sd.MODE_CHAUFFAGE, 19.0, '2025-01', 700.0, '2026-06-01T09:00:00'),
            sd.LigneDH(1, sd.MODE_CHAUFFAGE, 19.0, '2025-02', 300.0, '2026-06-01T09:00:00'),
        ]
        self.assertEqual(sd.dernieres_executions(lignes)[sd.MODE_CHAUFFAGE][1].total, 1000.0)

    def test_des_parametres_qui_divergent_laissent_le_perimetre_vide(self):
        """Deux sondes d'un bâtiment, deux températures de référence : les DH
        restent projetés, mais la température et la période ne le sont pas —
        elles ne décriraient qu'une des deux sondes."""
        groupement = self.parc((1, 'S1', 'B1', 'A'))
        sondes = [sd.Sonde(10, 1, 'section'), sd.Sonde(11, 1, 'section')]
        lignes = [
            sd.LigneDH(10, sd.MODE_CHAUFFAGE, 19.0, '2025-01', 100.0, '2026-01-01T09:00:00'),
            sd.LigneDH(11, sd.MODE_CHAUFFAGE, 21.0, '2025-01', 300.0, '2026-06-01T09:00:00'),
        ]
        valeurs = sd.valeurs_de_performance(groupement, sondes, lignes)[0][('S1', 'B1')]
        self.assertEqual(valeurs['dh_chauffage_moy'], 200.0)
        self.assertIsNone(valeurs['t_ref_chauffage'])
        self.assertEqual(valeurs['periode_debut_chauffage'], '2025-01')
        self.assertEqual(valeurs['pr_date_calcul'], '2026-01-01T09:00:00',
                         "la plus ancienne des dernières exécutions")

    # ── Périmètres ────────────────────────────────────────────────────────

    def parc(self, *lignes):
        return pm.grouper([pm.Ligne(*args) for args in lignes])

    def test_le_perimetre_d_un_batiment_exclut_les_sondes_de_site(self):
        groupement = self.parc((1, 'S1', 'B1', 'SECT1'))
        sondes = [sd.Sonde(10, 1, 'section'), sd.Sonde(11, 1, sd.NIVEAU_SITE)]
        par_batiment, par_site = sd.repartir(groupement, sondes, {10: 700.0, 11: 5000.0})
        self.assertEqual(par_batiment[('S1', 'B1')].valeurs, (700.0,))
        self.assertEqual(sorted(par_site['S1'].valeurs), [700.0, 5000.0])
        self.assertTrue(par_site['S1'].hors_batiment)

    def test_une_sonde_de_site_ne_fait_pas_un_pseudo_batiment(self):
        """Le cas de l'import de performance réelle : la ligne dégénérée
        (S1/S1/S1) forme un bâtiment par son triplet, mais sa mesure porte sur
        le site — elle ne doit pas devenir le résultat de ce pseudo-bâtiment,
        sinon la somme du site la compterait deux fois.
        """
        groupement = self.parc((1, 'S1', 'B1', 'SECT1'), (2, 'S1', 'S1', 'S1'))
        sondes = [sd.Sonde(10, 1, 'section'), sd.Sonde(11, 2, sd.NIVEAU_SITE)]
        par_batiment, par_site = sd.repartir(groupement, sondes, {10: 700.0, 11: 5000.0})
        self.assertNotIn(('S1', 'S1'), par_batiment, "le pseudo-bâtiment reste sans valeur")
        self.assertEqual(sorted(par_site['S1'].valeurs), [700.0, 5000.0])

    def test_le_site_rassemble_les_sondes_de_tous_ses_batiments(self):
        groupement = self.parc((1, 'S1', 'B1', 'SECT1'), (2, 'S1', 'B2', 'SECT1'),
                               (3, 'S2', 'B1', 'SECT1'))
        sondes = [sd.Sonde(10, 1, 'section'), sd.Sonde(11, 2, 'batiment'),
                  sd.Sonde(12, 3, 'section')]
        _bat, par_site = sd.repartir(groupement, sondes, {10: 100.0, 11: 200.0, 12: 900.0})
        self.assertEqual(sorted(par_site['S1'].valeurs), [100.0, 200.0])
        self.assertEqual(par_site['S2'].valeurs, (900.0,))
        self.assertFalse(par_site['S1'].hors_batiment)

    def test_une_sonde_exterieure_est_ecartee_et_comptee(self):
        """Décision du 2026-10-24 : dans un maximum, le défaut EST le résultat."""
        groupement = self.parc((1, 'S1', 'B1', 'SECT1'))
        sondes = [sd.Sonde(10, 1, 'section'), sd.Sonde(11, 1, 'section', exterieure=True)]
        par_batiment, _site = sd.repartir(groupement, sondes, {10: 700.0, 11: 10080.0})
        self.assertEqual(par_batiment[('S1', 'B1')].valeurs, (700.0,))
        self.assertEqual(par_batiment[('S1', 'B1')].ecartees, 1)

    def test_une_sonde_recalee_par_la_qualite_est_ecartee(self):
        groupement = self.parc((1, 'S1', 'B1', 'SECT1'))
        sondes = [sd.Sonde(10, 1, 'section', ecartee=True)]
        par_batiment, _site = sd.repartir(groupement, sondes, {10: 700.0})
        self.assertEqual(par_batiment[('S1', 'B1')].valeurs, ())
        self.assertEqual(par_batiment[('S1', 'B1')].ecartees, 1)

    def test_une_sonde_sans_mesure_nest_ni_retenue_ni_ecartee(self):
        groupement = self.parc((1, 'S1', 'B1', 'SECT1'))
        par_batiment, _site = sd.repartir(groupement, [sd.Sonde(10, 1, 'section')], {})
        self.assertEqual(par_batiment, {})

    def test_une_sonde_hors_hierarchie_est_ignoree(self):
        groupement = self.parc((1, None, None, None))
        par_batiment, par_site = sd.repartir(groupement, [sd.Sonde(10, 1, 'section')],
                                             {10: 700.0})
        self.assertEqual((par_batiment, par_site), ({}, {}))

    # ── Statistiques ──────────────────────────────────────────────────────

    def test_min_moyen_max_sur_les_sondes(self):
        stats = sd.statistiques(sd.Mesures(valeurs=(100.0, 300.0, 800.0)), sd.MODE_CHAUFFAGE)
        self.assertEqual(stats['dh_chauffage_min'], 100.0)
        self.assertEqual(stats['dh_chauffage_moy'], 400.0)
        self.assertEqual(stats['dh_chauffage_max'], 800.0)
        self.assertEqual(stats['sondes_retenues_chauffage'], 3)

    def test_une_seule_sonde_rend_trois_fois_la_meme_valeur(self):
        """À l'échelle d'une section qui ne porte qu'une sonde, min, moyen et max
        se confondent : c'est correct, et c'est ce que l'écran doit montrer."""
        stats = sd.statistiques(sd.Mesures(valeurs=(700.0,)), sd.MODE_CHAUFFAGE)
        self.assertEqual({stats['dh_chauffage_min'], stats['dh_chauffage_moy'],
                          stats['dh_chauffage_max']}, {700.0})

    def test_un_perimetre_vide_rend_none_et_non_zero(self):
        stats = sd.statistiques(None, sd.MODE_REFROIDISSEMENT)
        self.assertIsNone(stats['dh_refroidissement_min'])
        self.assertIsNone(stats['dh_refroidissement_moy'])
        self.assertIsNone(stats['dh_refroidissement_max'])
        self.assertEqual(stats['sondes_retenues_refroidissement'], 0)

    def test_la_moyenne_du_site_nest_pas_la_moyenne_des_batiments(self):
        """Le cas qui justifie que `repartir` rende des valeurs et non des
        statistiques : B1 porte une sonde à 1000, B2 trois sondes à 0.
        La moyenne du site vaut 250, celle des moyennes 500."""
        groupement = self.parc((1, 'S1', 'B1', 'SECT1'), (2, 'S1', 'B2', 'SECT1'),
                               (3, 'S1', 'B2', 'SECT2'), (4, 'S1', 'B2', 'SECT3'))
        sondes = [sd.Sonde(10, 1, 'section'), sd.Sonde(11, 2, 'section'),
                  sd.Sonde(12, 3, 'section'), sd.Sonde(13, 4, 'section')]
        totaux = {10: 1000.0, 11: 0.0, 12: 0.0, 13: 0.0}
        par_batiment, par_site = sd.repartir(groupement, sondes, totaux)
        juste = sd.statistiques(par_site['S1'], sd.MODE_CHAUFFAGE)['dh_chauffage_moy']
        faux = ag.moyenne([
            sd.statistiques(par_batiment[cle], sd.MODE_CHAUFFAGE)['dh_chauffage_moy']
            for cle in (('S1', 'B1'), ('S1', 'B2'))
        ])
        self.assertEqual(juste, 250.0)
        self.assertEqual(faux, 500.0)

    def test_lecture_de_is_exterior(self):
        """Lue par `rp_degree_hours` ET par la projection : les deux doivent
        s'accorder, d'où une seule fonction. Le piège est `'false'`, qui serait
        vrai au sens de Python sur une colonne promue en TEXT."""
        for vrai in (True, 'true', 'True', ' T ', '1', 'oui', 'Yes'):
            self.assertTrue(sd.est_exterieure(vrai), repr(vrai))
        for faux in (False, None, '', 'false', 'False', 'f', '0', 'non', 'NC'):
            self.assertFalse(sd.est_exterieure(faux), repr(faux))

    def test_les_cles_rendues_existent_au_catalogue(self):
        par_cle = cat.par_cle()
        for mode in (sd.MODE_CHAUFFAGE, sd.MODE_REFROIDISSEMENT):
            for cle in sd.statistiques(sd.Mesures(), mode):
                self.assertIn(cle, par_cle, cle)

    def test_les_deux_modes_ne_partagent_aucune_cle(self):
        """Chaque mode a ses sondes retenues et écartées : une clé commune ferait
        écrire au second mode le compte du premier."""
        chauffage = set(sd.statistiques(None, sd.MODE_CHAUFFAGE))
        refroidissement = set(sd.statistiques(None, sd.MODE_REFROIDISSEMENT))
        self.assertEqual(chauffage & refroidissement, set())

    # ── Qualité ───────────────────────────────────────────────────────────

    def test_la_qualite_recale_par_mode(self):
        qualite = [sd.LigneQualite(10, 2025, 'max_gap_hours_cold', False),
                   sd.LigneQualite(11, 2025, 'max_gap_hours_hot', 'false'),
                   sd.LigneQualite(12, 2025, 'max_gap_hours_cold', True),
                   sd.LigneQualite(13, 2025, 'max_gap_hours_cold', None),
                   sd.LigneQualite(14, 2019, 'max_gap_hours_cold', False)]
        self.assertEqual(sd.recalees(qualite, sd.MODE_CHAUFFAGE, [2025]), {10})
        self.assertEqual(sd.recalees(qualite, sd.MODE_REFROIDISSEMENT, [2025]), {11})

    # ── L'assemblage ──────────────────────────────────────────────────────

    def lignes_dh(self, mode, t_ref, totaux, calcule_le='2026-10-01 10:00:00',
                  mois=('2025-01', '2025-02')):
        """Des lignes de DH : chaque total est réparti sur les mois donnés."""
        return [sd.LigneDH(meter_id, mode, t_ref, ym, total / len(mois), calcule_le)
                for meter_id, total in totaux.items() for ym in mois]

    def site_a_sonde_globale(self):
        """B1 porte trois sondes à 100, B2 une à 500 ; une sonde de niveau site,
        à 900, est rattachée à la section dégénérée S1/S1/S1."""
        groupement = self.parc((1, 'S1', 'B1', 'A'), (2, 'S1', 'B2', 'A'), (3, 'S1', 'S1', 'S1'))
        sondes = [sd.Sonde(10, 1, 'batiment'), sd.Sonde(11, 1, 'batiment'),
                  sd.Sonde(12, 1, 'batiment'), sd.Sonde(20, 2, 'batiment'),
                  sd.Sonde(30, 3, sd.NIVEAU_SITE)]
        totaux = {10: 100.0, 11: 100.0, 12: 100.0, 20: 500.0, 30: 900.0}
        return groupement, sondes, totaux

    def test_le_site_est_calcule_sur_son_perimetre_et_projete_tel_quel(self):
        """Le défaut constaté le 2026-10-24 : `valeurs_par_ligne` agrégeait les
        colonnes de site depuis les bâtiments — moyenne 300 au lieu de 340
        (moyenne des moyennes), maximum 500 au lieu de 900 et 4 sondes au lieu
        de 5 (la sonde de site n'appartient à aucun bâtiment)."""
        groupement, sondes, totaux = self.site_a_sonde_globale()
        par_bat, par_site = sd.valeurs_de_performance(
            groupement, sondes, self.lignes_dh(sd.MODE_CHAUFFAGE, 19.0, totaux))
        resultats = {cle: pm.Resultat(valeurs=v, bilan_thermique=False)
                     for cle, v in par_bat.items()}
        sortie = pm.valeurs_par_ligne(groupement, resultats,
                                      {site: pm.Resultat(valeurs=v) for site, v in par_site.items()})
        c = cat.par_cle()
        for ligne in (1, 2, 3):
            self.assertEqual(sortie[ligne][c['site__dh_chauffage_moy'].colonne], 340.0)
            self.assertEqual(sortie[ligne][c['site__dh_chauffage_max'].colonne], 900.0)
            self.assertEqual(sortie[ligne][c['site__dh_chauffage_min'].colonne], 100.0)
            self.assertEqual(sortie[ligne][c['site__sondes_retenues_chauffage'].colonne], 5)
            self.assertEqual(sortie[ligne][c['sondes_hors_batiment'].colonne], ag.OUI)
        # Le bâtiment, lui, garde son propre périmètre…
        self.assertEqual(sortie[1][c['dh_chauffage_moy'].colonne], 100.0)
        self.assertEqual(sortie[2][c['dh_chauffage_max'].colonne], 500.0)
        # …et le pseudo-bâtiment de la sonde de site reste sans valeur.
        self.assertIsNone(sortie[3][c['dh_chauffage_max'].colonne])
        self.assertEqual(sortie[3][c['sondes_retenues_chauffage'].colonne], 0)
        self.assertIsNone(sortie[3][c['t_ref_chauffage'].colonne])

    def test_chaque_mode_a_ses_sondes_sa_periode_et_ses_recalees(self):
        groupement = self.parc((1, 'S1', 'B1', 'A'))
        sondes = [sd.Sonde(10, 1, 'section'), sd.Sonde(11, 1, 'section')]
        lignes = (self.lignes_dh(sd.MODE_CHAUFFAGE, 19.0, {10: 100.0, 11: 300.0})
                  + self.lignes_dh(sd.MODE_REFROIDISSEMENT, 26.0, {10: 40.0, 11: 80.0},
                                   calcule_le='2026-10-02 08:00:00', mois=('2025-07',)))
        # La sonde 11 est trouée en été seulement.
        qualite = [sd.LigneQualite(11, 2025, 'max_gap_hours_hot', False)]
        par_bat, _site = sd.valeurs_de_performance(groupement, sondes, lignes, qualite)
        valeurs = par_bat[('S1', 'B1')]
        self.assertEqual(valeurs['sondes_retenues_chauffage'], 2)
        self.assertEqual(valeurs['sondes_ecartees_chauffage'], 0)
        self.assertEqual(valeurs['dh_chauffage_moy'], 200.0)
        self.assertEqual(valeurs['sondes_retenues_refroidissement'], 1)
        self.assertEqual(valeurs['sondes_ecartees_refroidissement'], 1)
        self.assertEqual(valeurs['dh_refroidissement_max'], 40.0)
        self.assertEqual((valeurs['t_ref_chauffage'], valeurs['t_ref_refroidissement']), (19.0, 26.0))
        self.assertEqual((valeurs['periode_debut_chauffage'], valeurs['periode_fin_chauffage']),
                         ('2025-01', '2025-02'))
        self.assertEqual((valeurs['periode_debut_refroidissement'],
                          valeurs['periode_fin_refroidissement']), ('2025-07', '2025-07'))
        # La plus ancienne des dernières exécutions retenues : tous les DH du
        # bâtiment, chauffage compris, sont au moins aussi récents.
        self.assertEqual(valeurs['pr_date_calcul'], '2026-10-01 10:00:00')

    def test_un_mode_jamais_calcule_reste_vide_et_non_a_zero(self):
        groupement = self.parc((1, 'S1', 'B1', 'A'))
        par_bat, par_site = sd.valeurs_de_performance(
            groupement, [sd.Sonde(10, 1, 'section')],
            self.lignes_dh(sd.MODE_CHAUFFAGE, 19.0, {10: 100.0}))
        self.assertNotIn('sondes_retenues_refroidissement', par_bat[('S1', 'B1')])
        self.assertNotIn('site__dh_refroidissement_moy', par_site['S1'])

    def test_sans_aucun_calcul_rien_n_est_fourni(self):
        groupement = self.parc((1, 'S1', 'B1', 'A'))
        par_bat, par_site = sd.valeurs_de_performance(groupement, [sd.Sonde(10, 1, 'section')], [])
        self.assertEqual((par_bat, par_site), ({('S1', 'B1'): {}}, {'S1': {}}))


class LectureThermique(unittest.TestCase):
    """Lot 6 : ce qu'un résultat d'étude donne au parc.

    **Ces tests n'ont pas été exécutés** : la fenêtre de validation a expiré
    avant leur première exécution (2026-10-24). Les valeurs attendues sont
    calculées à la main et exactes en virgule flottante binaire, mais c'est le
    lanceur qui doit le confirmer — à lancer en premier à la reprise.

    Le bâtiment d'essai, dont tous les chiffres se vérifient de tête :

    | # | groupe           | aire | hiver | énergie | famille  |
    |---|------------------|------|-------|---------|----------|
    | 0 | `mur_1`          |   10 |   2,0 |      20 | murs     |
    | 1 | `vitrage_1`      |    2 |  10,0 |      20 | vitrages |
    | 2 | `toiture`        |   20 |   1,0 |      20 | toiture  |
    | 3 | `porte_1`        |    8 |   2,5 |      20 | autres   |
    | 4 | `mur_9_mitoyen`  |    5 |   0,0 |       — | exclu    |
    | 5 | `appendice_1`    |    3 |   0,0 |       — | exclu    |

    Aire active 40, total 80 kWh, moyenne surfacique 2,0 kWh/m², maximum
    10,0 kWh/m². En été, seul le vitrage reçoit (30 kWh/m² → 60 kWh).
    """

    FLUX: ClassVar[dict] = {
        'winter_out_kwh_m2': [2.0, 10.0, 1.0, 2.5, 0.0, 0.0],
        'summer_in_kwh_m2': [0.0, 30.0, 0.0, 0.0, 0.0, 0.0],
        'area_m2': [10.0, 2.0, 20.0, 8.0, 5.0, 3.0],
        'adiabatic': [4],
        'appendage': [5],
        'winter_hours': 5088,
        'summer_hours': 2928,
        'mesh': {'groups': ['mur_1', 'vitrage_1', 'toiture', 'porte_1',
                            'mur_9_mitoyen', 'appendice_1']},
    }

    INDICATEURS: ClassVar[dict] = {
        'heating_kwh': 120000.0,
        'cooling_kwh': 8000.0,
        'heating_kwh_b': 121000.0,
        'heating_kwh_m2': 80.0,
        'cooling_kwh_m2': 5.3,
        'reference_area_m2': 1500.0,
        'reference_area_estimated': True,
        't_air_max_a_c': 26.4,
        't_air_max_b_c': 31.2,
        'degree_hours': {'26': {'total_ch': 412.5}, '28': {'total_ch': 96.0}},
        'balance_a': {'envelope_kwh': -100.0, 'solar_transmitted_kwh': 40.0,
                      'frames_kwh': -10.0, 'ventilation_kwh': -30.0,
                      'internal_gains_kwh': 20.0, 'hvac_kwh': 80.0,
                      'closure_error_kwh': 0.0},
    }

    # ── Familles ──────────────────────────────────────────────────────────

    def test_famille_de(self):
        self.assertEqual(lt.famille_de('mur_12'), 'mur')
        self.assertEqual(lt.famille_de('mur_ressaut_2'), 'mur')
        self.assertEqual(lt.famille_de('vitrage_3'), 'vitrage')
        self.assertEqual(lt.famille_de('toiture'), 'toiture')
        self.assertEqual(lt.famille_de('sol'), 'sol')
        # Une porte est une paroi en contact avec l'air : sans le sixième bac,
        # elle disparaîtrait de la répartition sans que la somme le dise.
        self.assertEqual(lt.famille_de('porte_1'), lt.FAMILLE_AUTRES)
        self.assertEqual(lt.famille_de('protection_casquette'), lt.FAMILLE_AUTRES)
        self.assertEqual(lt.famille_de(None), lt.FAMILLE_AUTRES)

    def test_les_familles_du_catalogue_sont_couvertes(self):
        rendues = {lt.famille_de(g) for g in
                   ('mur_1', 'vitrage_1', 'toiture', 'sol', 'porte_1')}
        self.assertEqual(rendues, {cle for cle, _ in cat.FAMILLES_FLUX})

    # ── Indicateurs globaux ───────────────────────────────────────────────

    def test_les_indicateurs_globaux(self):
        valeurs = lt.valeurs_depuis_indicateurs(self.INDICATEURS)
        self.assertEqual(valeurs['heating_kwh'], 120000.0)
        self.assertEqual(valeurs['reference_area_m2'], 1500.0)
        self.assertEqual(valeurs['t_air_max_b_c'], 31.2)
        self.assertEqual(valeurs['reference_area_estimated'], 'Oui')
        self.assertEqual(valeurs['dh_26'], 412.5)
        self.assertEqual(valeurs['dh_28'], 96.0)
        self.assertEqual(valeurs['bilan_parois'], -100.0)
        self.assertEqual(valeurs['bilan_hvac'], 80.0)

    def test_un_indicateur_absent_rend_none_et_non_zero(self):
        valeurs = lt.valeurs_depuis_indicateurs({})
        for cle in ('heating_kwh', 'dh_26', 'bilan_parois', 'reference_area_estimated'):
            self.assertIsNone(valeurs[cle], cle)

    def test_le_bouclage_du_bilan(self):
        bilan = dict(self.INDICATEURS['balance_a'])
        self.assertEqual(lt.valeurs_depuis_indicateurs({'balance_a': bilan})['bilan_boucle'],
                         'Oui')
        # 28 kWh d'erreur sur 280 d'échelle : 10 %, très au-delà du millième.
        bilan['closure_error_kwh'] = 28.0
        self.assertEqual(lt.valeurs_depuis_indicateurs({'balance_a': bilan})['bilan_boucle'],
                         'Non')
        # Sans erreur de bouclage connue, on ne conclut pas : l'absence de
        # preuve n'est pas une preuve.
        bilan.pop('closure_error_kwh')
        self.assertIsNone(lt.valeurs_depuis_indicateurs({'balance_a': bilan})['bilan_boucle'])

    def test_les_cles_rendues_existent_au_catalogue(self):
        par_cle = cat.par_cle()
        valeurs = lt.valeurs_du_resultat(self.INDICATEURS, self.FLUX,
                                         perime=True, calcule_le='2026-10-01T10:00:00')
        for cle in valeurs:
            self.assertIn(cle, par_cle, cle)

    # ── Flux par triangle ─────────────────────────────────────────────────

    def test_les_exclusions_sont_celles_de_la_legende(self):
        self.assertEqual(lt.triangles_retenus(self.FLUX), (0, 1, 2, 3))

    def test_total_moyenne_et_maximum(self):
        valeurs = lt.valeurs_depuis_flux(self.FLUX)
        self.assertEqual(valeurs['surface_active_m2'], 40.0)
        self.assertEqual(valeurs['perte_hiver_kwh'], 80.0)
        self.assertEqual(valeurs['perte_hiver_kwh_m2_moy'], 2.0)
        self.assertEqual(valeurs['perte_hiver_kwh_m2_max'], 10.0)
        self.assertEqual(valeurs['apport_ete_kwh'], 60.0)
        self.assertEqual(valeurs['apport_ete_kwh_m2_moy'], 1.5)
        self.assertEqual(valeurs['apport_ete_kwh_m2_max'], 30.0)
        self.assertEqual(valeurs['heures_hiver'], 5088)

    def test_la_moyenne_surfacique_est_ponderee_par_l_aire(self):
        """2,0 et non 3,875 : le vitrage de 2 m² ne pèse pas autant que la
        toiture de 20 m², et une moyenne simple serait tirée par les petits
        triangles qu'insère le découpage des baies."""
        valeurs = lt.valeurs_depuis_flux(self.FLUX)
        simple = ag.moyenne([2.0, 10.0, 1.0, 2.5])
        self.assertEqual(valeurs['perte_hiver_kwh_m2_moy'], 2.0)
        self.assertEqual(simple, 3.875)

    def test_la_repartition_par_famille(self):
        valeurs = lt.valeurs_depuis_flux(self.FLUX)
        self.assertEqual(valeurs['perte_hiver_mur_kwh'], 20.0)
        self.assertEqual(valeurs['perte_hiver_vitrage_kwh'], 20.0)
        self.assertEqual(valeurs['perte_hiver_toiture_kwh'], 20.0)
        self.assertEqual(valeurs['perte_hiver_autres_kwh'], 20.0)
        # Pas de plancher dans ce bâtiment : zéro, et non « inconnu ».
        self.assertEqual(valeurs['perte_hiver_sol_kwh'], 0.0)
        self.assertEqual(valeurs['apport_ete_vitrage_kwh'], 60.0)
        self.assertEqual(valeurs['apport_ete_mur_kwh'], 0.0)

    def test_les_familles_bouclent_sur_le_total(self):
        """Le contrôle qui empêche une famille oubliée de disparaître."""
        valeurs = lt.valeurs_depuis_flux(self.FLUX)
        self.assertEqual(lt.bouclage_des_familles(valeurs), [])

    def test_un_bouclage_rompu_est_signale(self):
        valeurs = lt.valeurs_depuis_flux(self.FLUX)
        valeurs['perte_hiver_autres_kwh'] = 0.0  # la porte « oubliée »
        ecarts = lt.bouclage_des_familles(valeurs)
        self.assertEqual(len(ecarts), 1)
        self.assertEqual(ecarts[0]['cle'], 'perte_hiver_kwh')
        self.assertEqual(ecarts[0]['ecart'], -20.0)

    def test_une_carte_allegee_refuse_ses_maximums(self):
        """Les totaux et les moyennes survivent à l'allègement, le maximum non :
        le triangle le plus sollicité y est noyé dans la moyenne de son groupe.
        Mieux vaut ne rien dire qu'un chiffre affadi."""
        flux = {**self.FLUX, 'aggregated': {'by': 'group', 'triangles': 200000,
                                            'shown': 1200}}
        valeurs = lt.valeurs_depuis_flux(flux)
        self.assertEqual(valeurs['perte_hiver_kwh'], 80.0)
        self.assertEqual(valeurs['perte_hiver_kwh_m2_moy'], 2.0)
        self.assertIsNone(valeurs['perte_hiver_kwh_m2_max'])
        self.assertIsNone(valeurs['apport_ete_kwh_m2_max'])

    def test_un_maximum_pose_par_le_calcul_fait_foi(self):
        """Ce que le branchement du lot 6 posera : le maximum mesuré sur le
        maillage de CALCUL, avant allègement. Il survit à `lighten_flux`, qui
        rend `{**triangle_flux, ...}`, et il doit alors primer."""
        flux = {**self.FLUX, 'aggregated': {'by': 'group'},
                'winter_out_kwh_m2_max': 42.0, 'summer_in_kwh_m2_max': 99.0}
        valeurs = lt.valeurs_depuis_flux(flux)
        self.assertEqual(valeurs['perte_hiver_kwh_m2_max'], 42.0)
        self.assertEqual(valeurs['apport_ete_kwh_m2_max'], 99.0)
        # Et il prime aussi sur une carte NON agrégée : c'est la mesure la plus
        # fidèle des deux.
        valeurs = lt.valeurs_depuis_flux({**self.FLUX, 'winter_out_kwh_m2_max': 42.0})
        self.assertEqual(valeurs['perte_hiver_kwh_m2_max'], 42.0)

    def test_sans_flux_tout_est_inconnu(self):
        valeurs = lt.valeurs_depuis_flux({})
        for cle in ('surface_active_m2', 'perte_hiver_kwh', 'perte_hiver_kwh_m2_moy',
                    'perte_hiver_mur_kwh', 'heures_hiver'):
            self.assertIsNone(valeurs[cle], cle)

    def test_un_batiment_entierement_mitoyen_na_pas_d_enveloppe_active(self):
        flux = {**self.FLUX, 'adiabatic': [0, 1, 2, 3, 4], 'appendage': [5]}
        valeurs = lt.valeurs_depuis_flux(flux)
        self.assertIsNone(valeurs['surface_active_m2'])
        self.assertIsNone(valeurs['perte_hiver_kwh'])

    # ── Assemblage ────────────────────────────────────────────────────────

    def test_valeurs_du_resultat_porte_la_peremption_et_la_date(self):
        valeurs = lt.valeurs_du_resultat(self.INDICATEURS, self.FLUX, perime=True,
                                         calcule_le='2026-10-01T10:00:00')
        self.assertEqual(valeurs['resultat_perime'], 'Oui')
        self.assertEqual(valeurs['bt_date_calcul'], '2026-10-01T10:00:00')
        self.assertEqual(valeurs['heating_kwh'], 120000.0)
        self.assertEqual(valeurs['perte_hiver_kwh'], 80.0)
        self.assertNotIn('batiments_calcules', valeurs,
                         "la couverture est posée par perimetres, pas ici")

    def test_les_valeurs_se_projettent_sur_un_parc(self):
        """Le bout en bout des deux modules purs : un résultat lu, puis réparti
        sur deux sections et agrégé au site."""
        valeurs = lt.valeurs_du_resultat(self.INDICATEURS, self.FLUX,
                                         calcule_le='2026-10-01T10:00:00')
        sortie = pm.valeurs_par_ligne(
            pm.grouper([pm.Ligne(1, 'S1', 'B1', 'SECT1'), pm.Ligne(2, 'S1', 'B1', 'SECT2')]),
            {('S1', 'B1'): pm.Resultat(valeurs)},
        )
        par_cle = cat.par_cle()
        for identifiant in (1, 2):
            ligne = sortie[identifiant]
            self.assertEqual(ligne[par_cle['heating_kwh'].colonne], 120000.0)
            self.assertEqual(ligne[par_cle['site__heating_kwh'].colonne], 120000.0)
            self.assertEqual(ligne[par_cle['perte_hiver_vitrage_kwh'].colonne], 20.0)
            self.assertEqual(ligne[par_cle['batiments_calcules'].colonne], 1)
            self.assertEqual(ligne[par_cle['sections_batiment'].colonne], 2)


class Consommations(unittest.TestCase):
    """Lot 8 : modèle appliqué en dernier, année du périmètre, compteur de site
    ou compteurs des bâtiments — jamais les deux."""

    def ligne(self, meter_id, bat_id, annee, mois, mesure, theorique, quand='2026-06-01', modele=1):
        return cs.LigneAnalyse(meter_id, bat_id, annee, mois, mesure, theorique,
                               theorique - mesure, quand, modele)

    def parc(self, *lignes):
        return pm.grouper([pm.Ligne(*args) for args in lignes])

    def test_seul_le_modele_applique_en_dernier_compte(self):
        """Deux modèles sur les mêmes mois : la mesure n'est comptée qu'une fois,
        la théorique est celle du dernier modèle appliqué."""
        lignes = [
            self.ligne(10, 1, 2025, 1, 100.0, 150.0, quand='2026-01-01', modele=1),
            self.ligne(10, 1, 2025, 2, 200.0, 250.0, quand='2026-01-01', modele=1),
            self.ligne(10, 1, 2025, 1, 100.0, 120.0, quand='2026-06-01', modele=2),
            self.ligne(10, 1, 2025, 2, 200.0, 210.0, quand='2026-06-01', modele=2),
        ]
        par_bat, _site = cs.valeurs_de_consommation(
            self.parc((1, 'S1', 'B1', 'A')), [cs.Compteur(10, 1, 'batiment')], lignes)
        valeurs = par_bat[('S1', 'B1')]
        self.assertEqual(valeurs['conso_mesuree_kwh'], 300.0)
        self.assertEqual(valeurs['conso_theorique_kwh'], 330.0)
        self.assertEqual(valeurs['gain_kwh'], 30.0)
        self.assertEqual(valeurs['compteurs_retenus'], 1)

    def test_l_annee_est_celle_du_perimetre(self):
        """B1 a 2025, B2 seulement 2024 : chaque bâtiment son année ; le site,
        la sienne (2025), qui ne compte donc que B1."""
        groupement = self.parc((1, 'S1', 'B1', 'A'), (2, 'S1', 'B2', 'A'))
        compteurs = [cs.Compteur(10, 1, 'batiment'), cs.Compteur(20, 2, 'section')]
        lignes = [self.ligne(10, 1, 2024, 1, 50.0, 60.0), self.ligne(10, 1, 2025, 1, 100.0, 110.0),
                  self.ligne(20, 2, 2024, 1, 70.0, 80.0)]
        par_bat, par_site = cs.valeurs_de_consommation(groupement, compteurs, lignes)
        self.assertEqual((par_bat[('S1', 'B1')]['annee_travail'],
                          par_bat[('S1', 'B1')]['conso_mesuree_kwh']), (2025, 100.0))
        self.assertEqual((par_bat[('S1', 'B2')]['annee_travail'],
                          par_bat[('S1', 'B2')]['conso_mesuree_kwh']), (2024, 70.0))
        self.assertEqual(par_site['S1']['site__annee_travail'], 2025)
        self.assertEqual(par_site['S1']['site__conso_mesuree_kwh'], 100.0)
        self.assertEqual(par_site['S1']['site__compteurs_retenus'], 1)

    def test_un_compteur_de_site_remplace_ceux_des_batiments(self):
        """Le compteur général (900) et ses sous-compteurs (400 + 500) : le site
        vaut 900, jamais 1 800 ; le pseudo-bâtiment du compteur général reste vide."""
        groupement = self.parc((1, 'S1', 'B1', 'A'), (2, 'S1', 'B2', 'A'), (3, 'S1', 'S1', 'S1'))
        compteurs = [cs.Compteur(10, 1, 'batiment'), cs.Compteur(20, 2, 'batiment'),
                     cs.Compteur(30, 3, sd.NIVEAU_SITE)]
        lignes = [self.ligne(10, 1, 2025, 1, 400.0, 400.0), self.ligne(20, 2, 2025, 1, 500.0, 500.0),
                  self.ligne(30, 3, 2025, 1, 900.0, 900.0)]
        par_bat, par_site = cs.valeurs_de_consommation(groupement, compteurs, lignes)
        self.assertEqual(par_site['S1']['site__conso_mesuree_kwh'], 900.0)
        self.assertEqual(par_bat[('S1', 'B1')]['conso_mesuree_kwh'], 400.0)
        self.assertEqual(par_bat[('S1', 'S1')], {})

    def test_sans_compteur_de_site_le_site_additionne_ses_batiments(self):
        groupement = self.parc((1, 'S1', 'B1', 'A'), (2, 'S1', 'B2', 'A'))
        compteurs = [cs.Compteur(10, 1, 'batiment'), cs.Compteur(20, 2, 'batiment')]
        lignes = [self.ligne(10, 1, 2025, 1, 400.0, 450.0), self.ligne(20, 2, 2025, 3, 500.0, 520.0)]
        _bat, par_site = cs.valeurs_de_consommation(groupement, compteurs, lignes)
        self.assertEqual(par_site['S1']['site__conso_mesuree_kwh'], 900.0)
        self.assertEqual(par_site['S1']['site__compteurs_retenus'], 2)

    def test_sans_resultat_rien_n_est_fourni(self):
        par_bat, par_site = cs.valeurs_de_consommation(
            self.parc((1, 'S1', 'B1', 'A')), [cs.Compteur(10, 1, 'batiment')], [])
        self.assertEqual((par_bat, par_site), ({('S1', 'B1'): {}}, {'S1': {}}))

    def test_projete_sur_les_sections_et_le_site(self):
        """De bout en bout avec `perimetres` : la valeur du bâtiment sur ses
        deux sections, celle du site fournie telle quelle, et toutes les clés
        rendues existent au catalogue."""
        groupement = self.parc((1, 'S1', 'B1', 'A'), (2, 'S1', 'B1', 'B'))
        par_bat, par_site = cs.valeurs_de_consommation(
            groupement, [cs.Compteur(10, 2, 'section')], [self.ligne(10, 2, 2025, 1, 42.0, 50.0)])
        resultats, site = pj.assembler(groupement, {}, par_bat, par_site)
        sortie = pm.valeurs_par_ligne(groupement, resultats, site)
        c = cat.par_cle()
        for id_ in (1, 2):
            self.assertEqual(sortie[id_][c['conso_mesuree_kwh'].colonne], 42.0)
            self.assertEqual(sortie[id_][c['site__conso_mesuree_kwh'].colonne], 42.0)
            self.assertEqual(sortie[id_][c['batiments_calcules'].colonne], 0,
                             "des relevés ne font pas un bâtiment calculé")
        for cle in list(par_bat[('S1', 'B1')]) + list(par_site['S1']):
            self.assertIn(cle, c)


class Projection(unittest.TestCase):
    """Lot 3, § 6.2 de la passation : le planificateur de la projection.

    L'exécutant (`appliquer`, `projeter`) touche la base et n'est pas exercé ;
    tout ce qu'il fait est décidé ici, et vérifié ici.
    """

    C = cat.par_cle()

    @staticmethod
    def provenance_figee(entree):
        return {'origine': pj.ORIGINE_PAR_SOURCE[entree.source], 'cle': entree.cle}

    def col(self, cle):
        return self.C[cle].colonne

    # ── Le typage ─────────────────────────────────────────────────────────

    def test_chaque_valeur_est_typee_par_le_catalogue(self):
        self.assertEqual(pj.canonique(self.C['heating_kwh'], '12.5'), 12.5)
        self.assertEqual(pj.canonique(self.C['heating_kwh'], 3), 3.0)
        self.assertIsInstance(pj.canonique(self.C['heating_kwh'], 3), float)
        self.assertEqual(pj.canonique(self.C['sections_batiment'], 2.0), 2)
        self.assertIsInstance(pj.canonique(self.C['sections_batiment'], 2.0), int)
        self.assertEqual(pj.canonique(self.C['resultat_perime'], ' Oui '), 'Oui')
        for vide in (None, '', '   ', float('nan')):
            self.assertIsNone(pj.canonique(self.C['heating_kwh'], vide), repr(vide))

    def test_une_valeur_inconvertible_est_un_defaut_du_module(self):
        with self.assertRaises(pm.ProjectionImpossible):
            pj.canonique(self.C['heating_kwh'], 'beaucoup')

    def test_l_egalite_survit_a_une_colonne_nee_texte(self):
        self.assertTrue(pj.egales(self.C['heating_kwh'], '12.5', 12.5))
        self.assertTrue(pj.egales(self.C['sections_batiment'], 3, 3.0))
        self.assertTrue(pj.egales(self.C['heating_kwh'], '', None))
        self.assertFalse(pj.egales(self.C['heating_kwh'], 0.0, None),
                         "zéro n'est pas vide : c'est tout le piège du module")

    # ── Le plan ───────────────────────────────────────────────────────────

    def plan(self, existantes, valeurs, actuelles=None, provenances=None):
        return pj.plan_d_ecriture(existantes, valeurs, actuelles, provenances,
                                  provenance_de=self.provenance_figee)

    def test_une_colonne_nait_seulement_si_elle_a_une_valeur(self):
        chauffage, froid = self.col('heating_kwh'), self.col('cooling_kwh')
        plan = self.plan({}, {1: {chauffage: 100.0, froid: None}, 2: {chauffage: None, froid: None}})
        self.assertEqual(plan.colonnes_a_creer, ((chauffage, 'DOUBLE PRECISION'),))
        self.assertEqual(plan.mises_a_jour, {1: {chauffage: 100.0}})

    def test_seules_les_cellules_qui_changent_sont_ecrites(self):
        chauffage, perime = self.col('heating_kwh'), self.col('resultat_perime')
        existantes = {chauffage: 'DOUBLE PRECISION', perime: 'TEXT'}
        plan = self.plan(existantes, {1: {chauffage: 100.0, perime: 'Non'}},
                         {1: {chauffage: 100.0, perime: 'Oui'}},
                         {1: {perime: {'origine': prov.ORIGINE_BILAN_THERMIQUE}}})
        self.assertEqual(plan.mises_a_jour, {1: {perime: 'Non'}})
        self.assertEqual(plan.provenances, {1: {perime: {'origine': 'bilan_thermique',
                                                         'cle': 'resultat_perime'}}})
        self.assertEqual(plan.ecrasements, ())

    def test_vider_une_valeur_projetee_n_est_pas_un_ecrasement(self):
        chauffage = self.col('heating_kwh')
        plan = self.plan({chauffage: 'DOUBLE PRECISION'}, {1: {chauffage: None}},
                         {1: {chauffage: 100.0}},
                         {1: {chauffage: {'origine': prov.ORIGINE_BILAN_THERMIQUE}}})
        self.assertEqual(plan.mises_a_jour, {1: {chauffage: None}})
        self.assertEqual(plan.ecrasements, ())

    def test_une_valeur_qui_ne_venait_pas_d_une_projection_est_ecrasee_et_dite(self):
        chauffage = self.col('heating_kwh')
        plan = self.plan({chauffage: 'DOUBLE PRECISION'},
                         {1: {chauffage: 100.0}, 2: {chauffage: 100.0}},
                         {1: {chauffage: 7.0}, 2: {chauffage: 8.0}},
                         {2: {chauffage: {'origine': prov.ORIGINE_MANUELLE}}})
        self.assertEqual(plan.mises_a_jour, {1: {chauffage: 100.0}, 2: {chauffage: 100.0}})
        self.assertEqual(plan.ecrasements, ((1, chauffage, 7.0, None),
                                            (2, chauffage, 8.0, prov.ORIGINE_MANUELLE)))

    def test_l_origine_suit_le_module(self):
        plan = pj.plan_d_ecriture({}, {1: {self.col('heating_kwh'): 1.0,
                                           self.col('dh_chauffage_max'): 2.0}})
        entrees = plan.provenances[1]
        self.assertEqual(entrees[self.col('heating_kwh')]['origine'], prov.ORIGINE_BILAN_THERMIQUE)
        self.assertEqual(entrees[self.col('dh_chauffage_max')]['origine'],
                         prov.ORIGINE_PERFORMANCE_REELLE)
        self.assertEqual(entrees[self.col('heating_kwh')]['voie'], prov.VOIE_PROJECTION)
        self.assertEqual(entrees[self.col('heating_kwh')]['libelle_source'], 'heating_kwh')

    def test_un_groupe_sans_donnee_ne_recoit_aucune_colonne(self):
        """Sans étude ni mesure, `perimetres` remplit quand même la structure
        (sections, porteuses, bâtiments attendus) : elle ne doit pas, à elle
        seule, élargir la table du groupe."""
        groupement = pm.grouper([pm.Ligne(1, 'S1', 'B1', 'A'), pm.Ligne(2, 'S1', 'B2', 'A')])
        valeurs = pm.valeurs_par_ligne(groupement, {})
        plan = pj.plan_d_ecriture({}, valeurs)
        self.assertTrue(plan.vide, plan.resume())
        # Dès qu'une colonne de données existe, la structure suit.
        plan = pj.plan_d_ecriture({self.col('heating_kwh'): 'DOUBLE PRECISION'}, valeurs)
        self.assertIn((self.col('sections_batiment'), 'BIGINT'), plan.colonnes_a_creer)

    def test_les_cles_de_structure_existent_au_catalogue(self):
        self.assertLessEqual(pj.CLES_DE_STRUCTURE, set(self.C))

    def test_un_type_divergent_est_signale_sans_etre_corrige(self):
        chauffage = self.col('heating_kwh')
        plan = self.plan({chauffage: 'TEXT'}, {1: {chauffage: 100.0}})
        self.assertEqual(plan.types_divergents, ((chauffage, 'TEXT', 'DOUBLE PRECISION'),))
        self.assertEqual(plan.colonnes_a_creer, ())
        self.assertEqual(plan.mises_a_jour, {1: {chauffage: 100.0}})

    # ── Portée, assemblage, recalcul ──────────────────────────────────────

    def test_la_portee_est_le_site_et_ses_potentielles(self):
        groupement = pm.grouper([pm.Ligne(1, 'S1', 'B1', 'A'), pm.Ligne(2, 'S1', 'B2', 'A'),
                                 pm.Ligne(3, 'S2', 'B1', 'A'),
                                 pm.Ligne(4, 'S1_POT', 'B1_POT', 'A_POT'),
                                 pm.Ligne(5, None, None, None)])
        valeurs = {i: {} for i in range(1, 6)}
        self.assertEqual(sorted(pj.restreindre(valeurs, groupement, ['S1'])), [1, 2, 4])
        self.assertEqual(sorted(pj.restreindre(valeurs, groupement)), [1, 2, 3, 4, 5])

    def test_l_assemblage_distingue_mesures_et_etude(self):
        groupement = pm.grouper([pm.Ligne(1, 'S1', 'B1', 'A'), pm.Ligne(2, 'S1', 'B2', 'A'),
                                 pm.Ligne(3, 'S1', 'B3', 'A')])
        thermiques = {('S1', 'B1'): pm.Resultat({'heating_kwh': 10.0}, perime=True)}
        resultats, site = pj.assembler(
            groupement, thermiques,
            {('S1', 'B1'): {'dh_chauffage_max': 5.0}, ('S1', 'B2'): {'dh_chauffage_max': 6.0},
             ('S1', 'B3'): {}},
            {'S1': {'site__dh_chauffage_max': 6.0}})
        self.assertEqual(resultats[('S1', 'B1')].valeurs,
                         {'heating_kwh': 10.0, 'dh_chauffage_max': 5.0})
        self.assertTrue(resultats[('S1', 'B1')].perime)
        self.assertFalse(resultats[('S1', 'B2')].bilan_thermique)
        self.assertNotIn(('S1', 'B3'), resultats)
        self.assertEqual(site['S1'].valeurs, {'site__dh_chauffage_max': 6.0})

    def test_seuls_les_kinds_du_groupe_sont_recalcules(self):
        self.assertEqual(pj.kinds_a_recalculer([3, 7, 9], [1, 7, 9]), [7, 9])
        self.assertEqual(pj.kinds_a_recalculer([9, 3], None), [3, 9])

    # ── De bout en bout, sur le vrai catalogue ────────────────────────────

    def test_projeter_rejouer_puis_supprimer_l_etude(self):
        """Les trois critères du § 6.2, sans base : une étude remplit les
        colonnes de ses sections ; rejouer ne change rien ; l'étude supprimée,
        les colonnes se vident — et celles des mesures restent."""
        groupement = pm.grouper([pm.Ligne(1, 'S1', 'B1', 'A'), pm.Ligne(2, 'S1', 'B1', 'B')])
        etude = {('S1', 'B1'): pm.Resultat({'heating_kwh': 120000.0, 'resultat_perime': 'Non'})}
        pr_bat, pr_site = sd.valeurs_de_performance(
            groupement, [sd.Sonde(10, 1, 'section')],
            [sd.LigneDH(10, sd.MODE_CHAUFFAGE, 19.0, '2025-01', 700.0, '2026-10-01')])

        provenances = {}

        def passage(thermiques, existantes, actuelles):
            resultats, site = pj.assembler(groupement, thermiques, pr_bat, pr_site)
            valeurs = pm.valeurs_par_ligne(groupement, resultats, site)
            return pj.plan_d_ecriture(existantes, valeurs, actuelles, provenances,
                                      provenance_de=self.provenance_figee)

        def appliquer(plan, existantes, actuelles):
            # Ce que fait `projection.appliquer`, en mémoire : colonnes, cellules,
            # provenance fusionnée.
            existantes = {**existantes, **dict(plan.colonnes_a_creer)}
            actuelles = {i: dict(v) for i, v in actuelles.items()}
            for id_, maj in plan.mises_a_jour.items():
                actuelles.setdefault(id_, {}).update(maj)
            for id_, entrees in plan.provenances.items():
                provenances.setdefault(id_, {}).update(entrees)
            return existantes, actuelles

        premier = passage(etude, {}, {})
        self.assertEqual(premier.ecrasements, ())
        existantes, actuelles = appliquer(premier, {}, {})
        for id_ in (1, 2):
            self.assertEqual(actuelles[id_][self.col('heating_kwh')], 120000.0)
            self.assertEqual(actuelles[id_][self.col('dh_chauffage_max')], 700.0)
            self.assertEqual(actuelles[id_][self.col('sections_batiment')], 2)
        self.assertEqual(actuelles[1][self.col('ligne_porteuse_batiment')], ag.OUI)
        self.assertEqual(actuelles[2][self.col('ligne_porteuse_batiment')], ag.NON)
        self.assertNotIn(self.col('conso_mesuree_kwh'), existantes,
                         "aucune valeur : la colonne ne naît pas")

        self.assertTrue(passage(etude, existantes, actuelles).vide, "rejouer ne change rien")

        apres = passage({}, existantes, actuelles)
        _existantes, actuelles = appliquer(apres, existantes, actuelles)
        self.assertIsNone(actuelles[1][self.col('heating_kwh')])
        self.assertIsNone(actuelles[1][self.col('site__heating_kwh')])
        self.assertEqual(actuelles[1][self.col('batiments_calcules')], 0)
        self.assertEqual(actuelles[1][self.col('dh_chauffage_max')], 700.0)
        self.assertEqual(apres.ecrasements, ())


class Miroirs(unittest.TestCase):
    """Les constantes recopiées sont-elles encore celles de leur source ?

    Plusieurs modules purs de la transversalité **recopient** des constantes du
    module thermique et de `rp_degree_hours`, parce que les importer tirerait
    numpy, trimesh, le solveur ou les décorateurs DRF, et qu'un module pur doit
    rester vérifiable sans eux. Une copie dérive en silence : ces tests sont la
    seule chose qui le dira.

    **Ils s'ignorent là où ces modules ne s'importent pas.** Le lanceur pur
    configure `INSTALLED_APPS=[]` : trois d'entre eux (ceux qui touchent
    `calculation` et `sites`, qui chargent les modèles) s'y ignorent **toujours**,
    même sur l'hôte. Ils ne s'exécutent tous que sous Django complet, et
    `manage.py test` ne descend pas seul dans `api/v1` (pas d'`__init__.py`) :
    il faut nommer le module —
    `venv/bin/python manage.py test pyabcd.api.v1.transversalite.test_transversalite`.
    Aucun de ces tests ne demande de base.
    """

    def importer(self, chemin, *noms):
        """Importe des noms, ou ignore le test en disant ce qui manque."""
        try:
            module = __import__(chemin, fromlist=list(noms))
            return [getattr(module, nom) for nom in noms]
        except Exception as exc:  # noqa: BLE001 — un import lourd lève autre chose qu'ImportError
            self.skipTest(f"{chemin} non importable ici : {exc}")

    def test_seuils_des_degres_heures(self):
        (seuils,) = self.importer('pyabcd.thermal_balance.simulation', 'THRESHOLDS_C')
        self.assertEqual(tuple(cat.SEUILS_DH_C), tuple(seuils),
                         "catalogue.SEUILS_DH_C a dérivé : les noms réservés « au-dessus de "
                         "26 °C » et « 28 °C » sont devenus faux")

    def test_tolerance_de_bouclage(self):
        (tolerance,) = self.importer('pyabcd.thermal_balance.calculation', 'BALANCE_TOLERANCE')
        self.assertEqual(lt.TOLERANCE_BOUCLAGE, tolerance)

    def test_le_maximum_du_calcul_survit_a_l_allegement(self):
        """Le branchement du lot 6, de bout en bout : `with_flux_maxima` sur le
        maillage de calcul, puis `lighten_flux`, puis la lecture. Sans lui, une
        carte allégée rend des maxima `None`."""
        with_flux_maxima, lighten_flux = self.importer(
            'pyabcd.thermal_balance.calculation', 'with_flux_maxima', 'lighten_flux')
        # La vue couvre la même surface que le maillage de calcul (4 m²), comme
        # une vraie enveloppe d'avant raffinement : le total en dépend.
        envelope = {'view': {'vertices': [[0, 0, 0], [4, 0, 0], [0, 2, 0]],
                             'triangles': [{'v': [0, 1, 2], 'group': 'mur_1'}]}}
        flux = {'winter_out_kwh_m2': [1.0, 3.0], 'summer_in_kwh_m2': [5.0, 1.0],
                'area_m2': [1.0, 3.0], 'adiabatic': [], 'appendage': [],
                'mesh': {'vertices': [], 'triangles': [[0, 1, 2]] * 2, 'groups': ['mur_1', 'mur_1']}}
        allegee = lighten_flux(with_flux_maxima(flux), envelope, limit=1)
        self.assertTrue(allegee.get('aggregated'))
        valeurs = lt.valeurs_depuis_flux(allegee)
        self.assertEqual(valeurs['perte_hiver_kwh_m2_max'], 3.0)
        self.assertEqual(valeurs['apport_ete_kwh_m2_max'], 5.0)
        self.assertEqual(valeurs['perte_hiver_kwh'], 10.0)

    def test_postes_du_bilan(self):
        (rows,) = self.importer('pyabcd.thermal_balance.calculation', 'BALANCE_ROWS')
        self.assertEqual(set(lt.POSTES), {champ for champ, _libelle in rows},
                         "un poste du bilan a été ajouté ou retiré : lecture_thermique.POSTES "
                         "et les six noms réservés « BT Bilan … » doivent suivre")

    def test_familles_de_parois(self):
        """`famille_de` doit s'accorder avec `building_config.family_of`, à une
        différence voulue près : ce qui n'est ni mur, ni vitrage, ni toiture, ni
        plancher tombe dans « autres parois », là où l'originale rend
        `appendice`, `protection` ou `None`."""
        (family_of,) = self.importer('pyabcd.thermal_balance.building_config', 'family_of')
        groupes = ('mur_1', 'mur_ressaut_2', 'mur_9_mitoyen', 'vitrage_3', 'vitrage_ressaut_1',
                   'toiture', 'toiture_2', 'sol', 'porte_4', 'appendice_1',
                   'protection_casquette', '', None)
        for groupe in groupes:
            mienne, originale = lt.famille_de(groupe), family_of(groupe)
            if mienne == lt.FAMILLE_AUTRES:
                self.assertIn(originale, ('appendice', 'protection', None), repr(groupe))
            else:
                self.assertEqual(mienne, originale, repr(groupe))

    def test_suffixe_des_lignes_potentielles(self):
        (suffixe,) = self.importer('pyabcd.thermal_balance.sites', 'POTENTIAL_SUFFIX')
        self.assertEqual(pm.POTENTIEL_SUFFIXE, suffixe)

    def test_colonnes_du_triplet(self):
        """Les trois identifiants, et l'ordre dans lequel `L_identifiants` les
        donne — section d'abord, ce qui surprend et qu'un test doit figer."""
        (identifiants,) = self.importer('pyabcd.api.v1.Utils.identifiants', 'L_identifiants')
        self.assertEqual(pm.colonnes_du_triplet(),
                         tuple(simplify(nom) for nom in identifiants))

    def test_modes_des_degres_heures(self):
        (checks,) = self.importer(
            'pyabcd.api.v1.endpoints.real_performances.rp_degree_hours', '_QUALITY_CHECKS')
        self.assertEqual(set(sd.CLE_PAR_MODE), set(checks),
                         "rp_degree_hours connaît un mode que sondes.CLE_PAR_MODE ignore")

    def test_controles_qualite_par_mode(self):
        """Une sonde recalée par la page doit l'être par la projection, et
        inversement : sinon le chiffre projeté n'est pas celui qu'on affiche."""
        (checks,) = self.importer(
            'pyabcd.api.v1.endpoints.real_performances.rp_degree_hours', '_QUALITY_CHECKS')
        self.assertEqual({mode: set(noms) for mode, noms in sd.CONTROLES_PAR_MODE.items()},
                         {mode: set(noms) for mode, noms in checks.items()})

    def test_type_sql_des_colonnes(self):
        """La correspondance type déclaré → type SQL doit être celle du code qui
        crée réellement la colonne à l'import d'une méthode."""
        (convertir,) = self.importer(
            'pyabcd.api.v1.endpoints.calculations.calculation_add', '_convert_excel_type_to_sql')
        for type_input, type_sql in cat.TYPE_SQL.items():
            self.assertEqual(convertir(type_input), type_sql, type_input)

    def test_les_feuilles_de_defaut_du_compilateur(self):
        """`controle_import` reçoit ces listes en argument ; l'endpoint passe
        celles du compilateur. Si elles divergeaient de celles du moteur Python,
        un refus pourrait manquer."""
        feuilles_sql = self.importer(
            'pyabcd.api.v1.Excel.sql_compiler.kind_compiler',
            'Input_sheet_name', 'Default_sheet_name')
        feuilles_py = self.importer(
            'pyabcd.api.v1.Utils.basic_extraction',
            'Input_sheet_name', 'Default_sheet_name')
        self.assertEqual(set(feuilles_sql[0]), set(feuilles_py[0]))
        self.assertEqual(set(feuilles_sql[1]), set(feuilles_py[1]))


class CablageDeLaProjection(unittest.TestCase):
    """`projection.projeter` de bout en bout, la base remplacée par des doublures
    en mémoire : lectures de `extraction`, table du parc, provenance et
    `calculateForce`. Ce n'est pas une preuve en base — le SQL d'`extraction`
    n'y passe pas —, mais tout le reste du chemin réel y passe : l'ordre des
    gestes, les colonnes créées avec leur type, le recalcul croisé, le rejeu à
    vide, le vidage.

    S'ignore où `calculation_calculate` ne s'importe pas (lanceur pur).
    """

    def setUp(self):
        try:
            from ..endpoints.calculations import calculation_calculate as cc
            from . import extraction as ex
        except Exception as exc:  # noqa: BLE001 — un import lourd lève autre chose qu'ImportError
            self.skipTest(f"calculation_calculate ou extraction non importable ici : {exc}")
        self.cc, self.ex = cc, ex
        self.table = {1: {}, 2: {}}
        self.types, self.provs, self.gestes = {}, {}, []

    def projeter(self, etude):
        from unittest import mock

        test = self

        class Table:
            def add_column(self, colonne, type_sql):
                test.types[colonne] = type_sql
                test.gestes.append('add_column')

            def update_row(self, id_, maj):
                test.table[id_].update(maj)
                test.gestes.append('update_row')

        def etat(_prefixe, _reservees, ids):
            return dict(self.types), {i: {c: self.table[i].get(c) for c in self.types} for i in ids}

        def ecrire(_prefixe, par_ligne):
            for id_, entrees in par_ligne.items():
                self.provs.setdefault(id_, {}).update(entrees)

        lignes = [pm.Ligne(1, 'S1', 'B1', 'A'), pm.Ligne(2, 'S1', 'B1', 'B')]
        with mock.patch.object(self.ex, 'lignes_du_groupe', return_value=('grp', lignes)), \
             mock.patch.object(self.ex, 'resultats_thermiques', return_value=iter(etude)), \
             mock.patch.object(self.ex, 'sondes_du_groupe', return_value=None), \
             mock.patch.object(self.ex, 'degres_heures_du_groupe', return_value=None), \
             mock.patch.object(self.ex, 'qualite_du_groupe', return_value=None), \
             mock.patch.object(self.ex, 'compteurs_du_groupe', return_value=None), \
             mock.patch.object(self.ex, 'analyses_du_groupe', return_value=None), \
             mock.patch.object(self.ex, 'etat_des_colonnes', side_effect=etat), \
             mock.patch.object(self.ex, 'kinds_lisant_un_nom_reserve', return_value=[4, 8]), \
             mock.patch.object(self.ex, 'kinds_du_groupe', return_value=[8, 9]), \
             mock.patch('pyabcd.api.v1.Database.BDD.database', return_value=Table()), \
             mock.patch.object(pj.prov, 'lire',
                               side_effect=lambda _p, ids: {i: self.provs.get(i, {}) for i in ids}), \
             mock.patch.object(pj.prov, 'ecrire', side_effect=ecrire), \
             mock.patch.object(self.cc, 'calculateForce', return_value=(True, {}, 200)) as calcul:
            rapport = pj.projeter(7)
        return rapport, calcul

    def test_projeter_rejouer_vider(self):
        chauffage = cat.par_cle()['heating_kwh'].colonne
        etude = [(('S1', 'B1'), pm.Resultat({'heating_kwh': 5.0}))]

        rapport, calcul = self.projeter(etude)
        self.assertIn(chauffage, rapport['colonnes_creees'])
        self.assertEqual(self.types[chauffage], 'DOUBLE PRECISION')
        self.assertEqual(self.gestes[0], 'add_column', "les colonnes avant les lignes")
        self.assertEqual(self.table[2][chauffage], 5.0)
        # Seul le kind lu ET employé par le groupe, sur les lignes écrites.
        self.assertEqual([c.args for c in calcul.call_args_list], [(8, [1, 2], 7)])

        gestes = len(self.gestes)
        rapport, calcul = self.projeter(etude)
        self.assertEqual((rapport['lignes_ecrites'], len(self.gestes) - gestes), (0, 0))
        self.assertEqual(calcul.call_count, 0)

        rapport, _calcul = self.projeter([])
        self.assertIsNone(self.table[1][chauffage])
        self.assertEqual(rapport['ecrasements'], 0)


class Documentation(unittest.TestCase):
    """Lot 9 : la documentation sort du catalogue, jamais d'une copie."""

    def test_la_description_porte_tout_le_catalogue_par_module(self):
        doc = dc.description()
        noms = [e['nom'] for source in doc['sources'] for e in source['entrees']]
        self.assertEqual(sorted(noms), sorted(e.nom for e in cat.CATALOGUE))
        self.assertEqual([s['libelle'] for s in doc['sources']],
                         ['Bilan thermique', 'Performances réelles'])
        self.assertEqual(doc['prefixes'], ['BT', 'PR'])
        self.assertEqual(len(doc['pieges']), 3)

    def test_chaque_regle_a_son_libelle(self):
        self.assertLessEqual({e.regle for e in cat.CATALOGUE}, set(dc.LIBELLE_REGLE))

    def test_la_couverture_est_donnee_par_son_nom(self):
        doc = dc.description()
        chauffage = next(e for s in doc['sources'] for e in s['entrees']
                         if e['nom'] == 'BT Besoin de chauffage (kWh)')
        self.assertEqual(chauffage['couverture'], 'BT Bâtiments calculés')
        self.assertIn('Vide ne veut pas dire zéro', chauffage['aide'])

    def test_la_fiche_du_depot_est_celle_du_catalogue(self):
        """Sinon : `venv/bin/python pyabcd/scripts/generer_fiche_noms_reserves.py`."""
        import os
        racine = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
        chemin = os.path.join(racine, '.doc', 'documentation_utilisateur', 'inputs_transversaux',
                              'README.md')
        with open(chemin, encoding='utf-8') as fichier:
            self.assertEqual(fichier.read(), dc.fiche_markdown(),
                             "fiche périmée : relancez scripts/generer_fiche_noms_reserves.py")


class _DoubluresDRF:
    """Mixin : appeler un endpoint par son vrai point d'entrée DRF, la base et
    l'autorisation remplacées par des doublures. S'ignore là où Django complet
    manque (lanceur pur) ou les endpoints ne s'importent pas."""

    CHAUFFAGE = 'BT Besoin de chauffage (kWh)'

    def setUp(self):
        from django.apps import apps
        if not apps.is_installed('django.contrib.contenttypes'):
            # Lanceur pur (INSTALLED_APPS=[]) : la pile d'authentification DRF
            # charge des modèles, les endpoints ne s'y exécutent pas.
            self.skipTest("Django complet requis : manage.py test, en nommant ce module")
        try:
            from rest_framework.test import APIRequestFactory, force_authenticate
            from ..batiments import batiments
            from ..endpoints.buildings import api_bdnb_unit, bat_add_xlsx
            from ..endpoints.values import value_datas_get, value_getrow, value_set, value_set_public
        except Exception as exc:  # noqa: BLE001 — un import lourd lève autre chose qu'ImportError
            self.skipTest(f"endpoints non importables ici : {exc}")
        self.fabrique, self.authentifier = APIRequestFactory(), force_authenticate
        self.batiments, self.bdnb, self.xlsx = batiments, api_bdnb_unit, bat_add_xlsx
        self.datas, self.getrow = value_datas_get, value_getrow
        self.set, self.set_public = value_set, value_set_public
        self.colonne = simplify(self.CHAUFFAGE)

    @staticmethod
    def autorise():
        from unittest import mock
        droits = mock.MagicMock()
        for role in ('group', 'contributeur', 'gestionnaire', 'admin'):
            getattr(droits, role).return_value = True
        return mock.MagicMock(return_value=droits)

    def base(self, tables):
        """Une façade `database(nom)` : une MagicMock par table, configurée par
        `tables` — `{nom: {méthode: valeur rendue}}`."""
        from unittest import mock
        doublures = {}

        def facade(nom, *_args, **_kwargs):
            if nom not in doublures:
                doublure = mock.MagicMock()
                for methode, rendu in tables.get(nom, {}).items():
                    getattr(doublure, methode).return_value = rendu
                doublures[nom] = doublure
            return doublures[nom]
        return facade, doublures

    def parc(self):
        return {
            'usergroup': {'get_rows_from_attr': [{'id': 7, 'tablename': 'grp'}]},
            'grpinputs': {'get_rows_from_attr': [{'id': 1}],
                          'get_columns': [self.colonne, 'surface']},
        }



class PortesDEcriture(_DoubluresDRF, unittest.TestCase):
    """§ 7.4 : les portes qui écrivent `{groupe}inputs` refusent ou ignorent une
    colonne réservée. Chaque refus est accompagné de son témoin : la même
    requête sur une colonne ordinaire passe la porte."""

    # ── Saisie manuelle et saisie par clé ─────────────────────────────────

    def poster_saisie(self, param):
        from unittest import mock
        facade, doublures = self.base(self.parc())
        requete = self.fabrique.post('/v1/valueset', {'group_id': 7, 'bat_id': 1, 'param_name': param,
                                                      'value': '12', 'recalculate': 'false'},
                                     format='json')
        self.authentifier(requete, user={'email': 'agent@exemple.fr'})
        with mock.patch.object(self.set, 'autorization', self.autorise()), \
             mock.patch.object(self.set, 'database', side_effect=facade):
            reponse = self.set.set_value(requete)
        return reponse, doublures['grpinputs']

    def test_la_saisie_manuelle_refuse_une_colonne_reservee(self):
        reponse, table = self.poster_saisie(self.CHAUFFAGE)
        self.assertEqual(reponse.status_code, 403)
        corps = json.loads(reponse.content)
        self.assertEqual(corps['error'], cat.CODE_REFUS_ECRITURE)
        self.assertIn('Bilan thermique', corps['message'])
        table.update_row.assert_not_called()
        _reponse, table = self.poster_saisie('Surface')
        table.update_row.assert_called_once_with(1, {'surface': '12'})

    def poster_saisie_par_cle(self, param):
        from unittest import mock
        facade, doublures = self.base(self.parc())
        requete = self.fabrique.post('/v1/valuesetpublic?access_key=k',
                                     {'param_name': param, 'value': '12', 'recalculate': 'false'},
                                     format='json')
        cle = {'group_id': 7, 'id_site': 'S1', 'id_batiment': 'B1', 'id_section': 'A'}
        with mock.patch.object(self.set_public.AccessKeyAuth, 'authenticate',
                               return_value=(True, cle, 200)), \
             mock.patch.object(self.set_public, 'get_bat_id_from_key', return_value=1), \
             mock.patch.object(self.set_public, 'database', side_effect=facade):
            reponse = self.set_public.set_value_public(requete)
        return reponse, doublures['grpinputs']

    def test_la_saisie_par_cle_refuse_une_colonne_reservee(self):
        reponse, table = self.poster_saisie_par_cle(self.CHAUFFAGE)
        self.assertEqual(reponse.status_code, 403)
        self.assertEqual(json.loads(reponse.content)['error'], cat.CODE_REFUS_ECRITURE)
        table.update_row.assert_not_called()
        _reponse, table = self.poster_saisie_par_cle('Surface')
        table.update_row.assert_called_once_with(1, {'surface': '12'})

    # ── Import de parc ────────────────────────────────────────────────────

    def test_bats_retire_les_colonnes_reservees_avant_toute_ecriture(self):
        valeurs, retirees = self.batiments.sans_colonnes_reservees(
            {'idsite': 'S1', self.colonne: 5.0, 'surface': 120})
        self.assertEqual(valeurs, {'idsite': 'S1', 'surface': 120})
        self.assertEqual(retirees, [self.CHAUFFAGE])

    def test_l_import_de_parc_ignore_une_colonne_reservee_et_le_dit(self):
        import io
        from unittest import mock

        from django.core.files.uploadedfile import SimpleUploadedFile
        from openpyxl import Workbook
        classeur = Workbook()
        feuille = classeur.active
        feuille.append(['Id Site', 'Id Batiment', 'Id Section', self.CHAUFFAGE, 'Surface'])
        feuille.append(['S1', 'B1', 'A', 120000, 450])
        flux = io.BytesIO()
        classeur.save(flux)
        fichier = SimpleUploadedFile('parc.xlsx', flux.getvalue())
        requete = self.fabrique.post('/v1/bataddxlsx', {'group_id': 7, 'nhead': 1, 'file': fichier},
                                     format='multipart')
        self.authentifier(requete, user={'email': 'agent@exemple.fr'})
        bats = mock.MagicMock()
        bats.return_value.add_line.return_value = {'status': 'success', 'operation': 'created 1',
                                                   'building_id': [1]}
        facade, _doublures = self.base(self.parc())
        with mock.patch.object(self.xlsx, 'autorization', self.autorise()), \
             mock.patch.object(self.xlsx, 'database', side_effect=facade), \
             mock.patch.object(self.xlsx, 'Bats', bats):
            reponse = self.xlsx.add_bat_from_excel(requete)
        self.assertEqual(reponse.status_code, 200, reponse.content)
        ecrit = bats.return_value.add_line.call_args.args[0]
        self.assertNotIn(self.colonne, ecrit)
        self.assertEqual(ecrit['surface'], 450)
        corps = json.loads(reponse.content)
        self.assertEqual([c['name'] for c in corps['reserved_columns_ignored']], [self.CHAUFFAGE])
        self.assertIn('réservée', corps['status_message'])

    # ── Collecte unitaire ─────────────────────────────────────────────────

    def test_la_collecte_bdnb_refuse_avant_tout_appel_externe(self):
        from unittest import mock
        requete = self.fabrique.get('/v1/bdnbunit', {'group_id': 7, 'record_id': 1,
                                                    'column_name': self.CHAUFFAGE, 'api_param': 'x'})
        self.authentifier(requete, user={'email': 'agent@exemple.fr'})
        with mock.patch.object(self.bdnb, 'autorization', self.autorise()), \
             mock.patch.object(self.bdnb, 'database') as base, \
             mock.patch.object(self.bdnb.requests, 'get') as appel:
            reponse = self.bdnb.get_batiment_bdnb_unit(requete)
        self.assertEqual(reponse.status_code, 403)
        self.assertEqual(json.loads(reponse.content)['error'], cat.CODE_REFUS_ECRITURE)
        appel.assert_not_called()
        base.assert_not_called()

    # ── Lecture ───────────────────────────────────────────────────────────

    def test_la_lecture_dit_la_source_le_module_et_la_date(self):
        from unittest import mock
        tables = {
            'usergroup': {'get_rows_from_attr': [{'id': 7, 'tablename': 'grp'}]},
            'grpinputs': {'get_rows_from_attr': [{'id': 1, self.colonne: 5.0, 'surface': 450}]},
            # Un indicateur homonyme ne doit jamais l'emporter : aucune méthode ne
            # peut produire un nom réservé, et le lire là serait lire un fantôme.
            'grpindicators': {'get_rows_from_attr': [{'id': 1, self.colonne: 999.0}]},
            'grpdefault': {'get_rows_from_attr': []},
        }
        facade, _doublures = self.base(tables)
        requete = self.fabrique.post('/v1/valuegetrow', {'group_id': 7, 'bat_id': 1,
                                                        'param_names': [self.CHAUFFAGE, 'Surface'],
                                                        'prioritize_indicators': True},
                                     format='json')
        self.authentifier(requete, user={'email': 'agent@exemple.fr'})
        provenances = {1: {self.colonne: {'origine': prov.ORIGINE_BILAN_THERMIQUE,
                                          'date': '2026-10-24'}}}
        with mock.patch.object(self.getrow, 'autorization', self.autorise()), \
             mock.patch.object(self.getrow, 'database', side_effect=facade), \
             mock.patch.object(self.getrow.prov, 'lire', return_value=provenances):
            reponse = self.getrow.get_values_post(requete)
        corps = json.loads(reponse.content)
        self.assertEqual(corps['values'][0], 5.0)
        self.assertEqual(corps['sources'], ['transversal', 'inputs'])
        self.assertEqual(corps['transversal'],
                         [{'module': 'Bilan thermique', 'date': '2026-10-24'}, None])

    def test_la_lecture_rend_la_provenance_de_toute_valeur(self):
        """Lot A6 du document 07. La provenance n'était lue que pour les
        colonnes réservées : une valeur écrite par un enrichissement — BDNB,
        DPE, document OCRisé — s'affichait donc exactement comme une saisie
        humaine vérifiée. La trace existait en base, et personne ne la voyait.
        """
        from unittest import mock
        tables = {
            'usergroup': {'get_rows_from_attr': [{'id': 7, 'tablename': 'grp'}]},
            'grpinputs': {'get_rows_from_attr': [{'id': 1, 'surface': 450}]},
            'grpindicators': {'get_rows_from_attr': []},
            'grpdefault': {'get_rows_from_attr': []},
        }
        facade, _doublures = self.base(tables)
        requete = self.fabrique.post('/v1/valuegetrow',
                                     {'group_id': 7, 'bat_id': 1, 'param_names': ['Surface']},
                                     format='json')
        self.authentifier(requete, user={'email': 'agent@exemple.fr'})
        provenances = {1: {'surface': {
            'origine': prov.ORIGINE_ENRICHISSEMENT,
            'source': 'dpe_tertiaire',
            'voie': prov.VOIE_INTERPRETATION,
            'libelle_source': 'surface_utile',
            'citation': 'surface_utile : 450',
            'date': '2026-10-30',
            'appariement': {'fiabilite': 'haute', 'maille': 'batiment',
                            'methode': 'cle_ban', 'score': 1.0},
        }}}
        with mock.patch.object(self.getrow, 'autorization', self.autorise()), \
             mock.patch.object(self.getrow, 'database', side_effect=facade), \
             mock.patch.object(self.getrow.prov, 'lire', return_value=provenances):
            reponse = self.getrow.get_values_post(requete)
        corps = json.loads(reponse.content)
        entree = corps['provenance'][0]
        self.assertEqual(entree['origine'], prov.ORIGINE_ENRICHISSEMENT)
        self.assertEqual(entree['source'], 'dpe_tertiaire')
        # Le libellé d'origine est la ligne qui révèle un mauvais rattachement :
        # une surface juste, rangée dans la mauvaise surface.
        self.assertEqual(entree['libelle_source'], 'surface_utile')
        self.assertEqual(entree['citation'], 'surface_utile : 450')
        self.assertEqual(entree['fiabilite'], 'haute')
        self.assertEqual(entree['maille'], 'batiment')

    def test_une_valeur_sans_provenance_connue_naffirme_rien(self):
        """`None`, et non « saisie à la main » : c'est le cas de toutes les
        valeurs écrites avant l'existence de la table de provenance, et le
        formulaire ne doit rien affirmer dessus."""
        from unittest import mock
        tables = {
            'usergroup': {'get_rows_from_attr': [{'id': 7, 'tablename': 'grp'}]},
            'grpinputs': {'get_rows_from_attr': [{'id': 1, 'surface': 450}]},
            'grpindicators': {'get_rows_from_attr': []},
            'grpdefault': {'get_rows_from_attr': []},
        }
        facade, _doublures = self.base(tables)
        requete = self.fabrique.post('/v1/valuegetrow',
                                     {'group_id': 7, 'bat_id': 1, 'param_names': ['Surface']},
                                     format='json')
        self.authentifier(requete, user={'email': 'agent@exemple.fr'})
        with mock.patch.object(self.getrow, 'autorization', self.autorise()), \
             mock.patch.object(self.getrow, 'database', side_effect=facade), \
             mock.patch.object(self.getrow.prov, 'lire', return_value={}):
            reponse = self.getrow.get_values_post(requete)
        self.assertEqual(json.loads(reponse.content)['provenance'], [None])


class Crochets(_DoubluresDRF, unittest.TestCase):
    """§ 6.4 : l'endpoint à la demande, et la reprojection après une
    suppression de lignes — par leurs vrais points d'entrée DRF."""

    def setUp(self):
        super().setUp()
        import importlib

        from ..endpoints.buildings import bat_remove
        # Le paquet réexporte la fonction sous le nom du module : on veut le module.
        self.endpoint = importlib.import_module(
            'pyabcd.api.v1.endpoints.transversalite.transversalite_projeter')
        self.bat_remove = bat_remove

    def projeter_a_la_demande(self, corps, projeter=None, droits=None):
        from unittest import mock
        requete = self.fabrique.post('/v1/transversaliteprojeter', corps, format='json')
        self.authentifier(requete, user={'email': 'agent@exemple.fr'})
        with mock.patch.object(self.endpoint, 'autorization', droits or self.autorise()), \
             mock.patch.object(self.endpoint.projection, 'projeter',
                               projeter or mock.Mock(return_value={'lignes_ecrites': 0})) as appel:
            reponse = self.endpoint.transversalite_projeter(requete)
        return reponse, appel

    def test_le_catalogue_se_lit_par_son_endpoint(self):
        import importlib
        module = importlib.import_module(
            'pyabcd.api.v1.endpoints.transversalite.transversalite_catalogue_get')
        requete = self.fabrique.get('/v1/transversalitecatalogueget')
        self.authentifier(requete, user={'email': 'agent@exemple.fr'})
        reponse = module.transversalite_catalogue_get(requete)
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(json.loads(reponse.content), json.loads(json.dumps(dc.description())))

    def test_la_projection_a_la_demande_porte_sur_un_groupe_ou_un_site(self):
        reponse, appel = self.projeter_a_la_demande({'group_id': 7})
        self.assertEqual(reponse.status_code, 200)
        appel.assert_called_once_with(7, sites=None)
        _reponse, appel = self.projeter_a_la_demande({'group_id': 7, 'site': ' S1 '})
        appel.assert_called_once_with(7, sites=['S1'])

    def test_la_projection_a_la_demande_exige_le_role_contributeur(self):
        droits = self.autorise()
        droits.return_value.contributeur.return_value = False
        reponse, appel = self.projeter_a_la_demande({'group_id': 7}, droits=droits)
        self.assertEqual(reponse.status_code, 403)
        appel.assert_not_called()

    def test_un_parc_illisible_est_un_409_et_rien_n_est_ecrit(self):
        from unittest import mock

        from . import extraction as ex
        reponse, _appel = self.projeter_a_la_demande(
            {'group_id': 7}, projeter=mock.Mock(side_effect=ex.LectureImpossible("table absente")))
        self.assertEqual(reponse.status_code, 409)
        self.assertEqual(json.loads(reponse.content)['error'], 'PARC_ILLISIBLE')

    def test_un_calcul_de_degres_heures_projette_le_groupe_apres_l_enregistrement(self):
        """Posé une fois D6 précisée (chaque sonde garde sa dernière exécution) :
        un calcul partiel ne retire plus rien aux autres sondes."""
        from datetime import datetime
        from unittest import mock

        import importlib
        module = importlib.import_module('pyabcd.api.v1.endpoints.real_performances.rp_degree_hours')
        tables = {
            'grpmeters': {'get_all_rows': [{'id': 10, 'meter_type': 'temperature', 'bat_id': 1,
                                            'is_exterior': False}]},
            'grpreadings': {'executeall': [(10, datetime(2025, 1, 1), 15.0),
                                           (10, datetime(2025, 1, 2), 15.0)]},
        }
        facade, _doublures = self.base(tables)
        requete = self.fabrique.post('/v1/rpdegreehours', {
            'group_id': 7, 'meter_ids': [10], 'dt_from': '2025-01-01', 'dt_to': '2025-01-31'},
            format='json')
        self.authentifier(requete, user={'email': 'agent@exemple.fr'})
        ordre = []
        with mock.patch.object(module, 'autorization', self.autorise()), \
             mock.patch.object(module, 'get_table_name', side_effect=lambda group_id, table_type: f'grp{table_type}'), \
             mock.patch.object(module, 'database', side_effect=facade), \
             mock.patch.object(module, '_filter_by_quality', return_value=([10], [])), \
             mock.patch.object(module, '_save_dh_results', side_effect=lambda *a: ordre.append('enregistrement')), \
             mock.patch.object(module, 'projeter_sans_echec',
                               side_effect=lambda *a, **k: ordre.append('projection') or (None, 'en échec')) as projeter:
            reponse = module.rp_degree_hours(requete)
        self.assertEqual(reponse.status_code, 200, reponse.content)
        projeter.assert_called_once_with(7, contexte='degrés-heures')
        self.assertEqual(ordre, ['enregistrement', 'projection'])
        corps = json.loads(reponse.content)
        self.assertEqual(corps['warnings'], ['en échec'])
        self.assertEqual(corps['total_dh'], 96.0, "4 °C sous 19 °C pendant 24 h")

    def test_une_suppression_reprojette_ses_sites_sans_dependre_de_la_projection(self):
        from unittest import mock
        tables = {
            'usergroup': {'get_rows_from_attr': [{'id': 7, 'tablename': 'grp'}]},
            'grpinputs': {'get_rows_from_attr': [{'id': 1, 'idsite': 'S1'}, {'id': 2, 'idsite': ' S2 '}]},
        }
        facade, doublures = self.base(tables)
        requete = self.fabrique.delete('/v1/batremove?group_id=7&bat_ids=1,2')
        self.authentifier(requete, user={'email': 'agent@exemple.fr'})
        ordre = []
        with mock.patch.object(self.bat_remove, 'autorization', self.autorise()), \
             mock.patch.object(self.bat_remove, 'transaction'), \
             mock.patch.object(self.bat_remove, 'database', side_effect=facade), \
             mock.patch.object(self.bat_remove, 'on_bats_deleted',
                               return_value={'studies_deleted': 1, 'studies_updated': 0}), \
             mock.patch.object(self.bat_remove, 'projeter_sans_echec',
                               side_effect=lambda *a, **k: ordre.append('projection')
                               or (None, 'projection en échec')) as projeter:
            doublures_suppression = facade('grpinputs')
            doublures_suppression.remove.return_value.delete_rows_where.side_effect = \
                lambda *_a: ordre.append('suppression')
            reponse = self.bat_remove.remove_batiment(requete)
        self.assertEqual(reponse.status_code, 200, reponse.content)
        projeter.assert_called_once_with(7, sites=['S1', 'S2'], contexte='suppression de lignes')
        self.assertEqual(ordre[-1], 'projection', "la projection vient après la suppression")
        self.assertEqual(json.loads(reponse.content)['warnings'], ['projection en échec'])
        # Lot 10 : erreurs de calcul et provenance suivent la ligne supprimée.
        for table in ('grperrors', 'grpprovenance', 'grpinputs'):
            doublures[table].remove.return_value.delete_rows_where.assert_called_once_with(
                [['id', 'IN', (1, 2)]])


class _Lecteur:
    """Le strict nécessaire d'un `ExcelReader` pour `appliquer` : trois listes."""

    def __init__(self, indicators=(), inputs=(), datas=()):
        self.indicators = list(indicators)
        self.inputs = list(inputs)
        self.datas = list(datas)


if __name__ == '__main__':  # pragma: no cover
    unittest.main(verbosity=2)
