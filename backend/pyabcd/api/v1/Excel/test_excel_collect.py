"""
Tests de la collecte des erreurs d'import Excel — sans base, sans réseau.

**Ce qu'ils protègent.** La lecture d'un classeur s'arrêtait au premier défaut :
dix indicateurs sans formule demandaient dix imports pour être découverts, et
l'analyse des erreurs d'import n'avait jamais qu'une erreur à grouper — ce qui
lui ôtait tout objet, puisque son travail est de dégager une cause commune.

Deux familles :

1. **L'agrégat** (`ExcelImportErrors`) — qu'il reste une `ExcelImportError`
   pour tous les `except` existants, et que son message dise combien d'autres
   problèmes attendent.
2. **Le lecteur** — qu'un contrôle *par élément* collecte, et qu'un défaut
   *structurel* continue de lever seul. La distinction est le cœur du sujet :
   il n'y a rien à collecter quand la lecture ne peut pas commencer.

Le classeur est construit en mémoire avec openpyxl, comme dans
`test_excel_parser.py`. Aucun fichier n'est lu sur le disque.
"""

from django.test import SimpleTestCase
from openpyxl import Workbook

from .ExcelReader import ExcelReader
from .excel_import_errors import ExcelImportError, ExcelImportErrors


def classeur(formules_indicateurs):
    """Un classeur minimal : noms en ligne 1, formules en ligne 2.

    `formules_indicateurs` est une liste de `(nom, formule_ou_None)`. Un `None`
    laisse la cellule de calcul vide — c'est exactement le défaut « indicateur
    sans formule valide ».
    """
    wb = Workbook()
    ind = wb.active
    ind.title = "Ind"
    for rang, (nom, formule) in enumerate(formules_indicateurs):
        colonne = chr(ord("A") + rang)
        ind[f"{colonne}1"] = nom
        if formule is not None:
            ind[f"{colonne}2"] = formule

    inputs_ws = wb.create_sheet("Inputs")
    inputs_ws["A1"] = "Surface"
    inputs_ws["A2"] = 10

    ref_ws = wb.create_sheet("Ref")
    ref_ws["A2"] = "number"
    ref_ws["A3"] = "Surface en m2"
    return wb


class AgregatTests(SimpleTestCase):
    def test_reste_une_excel_import_error(self):
        """Tous les `except ExcelImportError` existants doivent continuer d'attraper."""
        agregat = ExcelImportErrors([ExcelImportError("Un souci.")])
        self.assertIsInstance(agregat, ExcelImportError)

    def test_le_message_dit_combien_d_autres(self):
        agregat = ExcelImportErrors([
            ExcelImportError("Premier souci.", sheet="Ind", cell="A2"),
            ExcelImportError("Deuxième souci."),
            ExcelImportError("Troisième souci."),
        ])
        texte = str(agregat)
        self.assertIn("Premier souci.", texte)
        self.assertIn("Ind!A2", texte)
        self.assertIn("2 autre", texte)

    def test_une_seule_erreur_ne_parle_pas_des_autres(self):
        agregat = ExcelImportErrors([ExcelImportError("Seul souci.")])
        self.assertNotIn("autre", str(agregat))

    def test_les_champs_de_la_premiere_sont_repris(self):
        """Les appelants qui lisaient `.sheet`/`.cell` continuent de marcher."""
        agregat = ExcelImportErrors([
            ExcelImportError("Souci.", sheet="Ind", cell="B2", formula="=A1+", hint="Fermez la parenthèse."),
            ExcelImportError("Autre."),
        ])
        self.assertEqual(agregat.sheet, "Ind")
        self.assertEqual(agregat.cell, "B2")
        self.assertEqual(agregat.formula, "=A1+")
        self.assertEqual(agregat.hint, "Fermez la parenthèse.")

    def test_un_agregat_vide_na_pas_de_sens(self):
        with self.assertRaises(ValueError):
            ExcelImportErrors([])


class CollecteParElementTests(SimpleTestCase):
    def test_trois_indicateurs_sans_formule_donnent_trois_erreurs(self):
        """Le cas qui motive tout : un import, trois défauts, une seule lecture."""
        wb = classeur([
            ("Note toiture", None),
            ("Note façade", None),
            ("Note menuiseries", None),
        ])
        lecteur = ExcelReader(wb=wb)

        with self.assertRaises(ExcelImportErrors) as capture:
            lecteur.add_indicators("Ind", 1, 2)

        erreurs = capture.exception.erreurs
        self.assertEqual(len(erreurs), 3)
        noms = " ".join(e.message for e in erreurs)
        for attendu in ("Note toiture", "Note façade", "Note menuiseries"):
            self.assertIn(attendu, noms)

    def test_chaque_erreur_garde_sa_cellule(self):
        """Sans la cellule, un lot de dix erreurs ne se corrige pas."""
        wb = classeur([("Note toiture", None), ("Note façade", None)])
        lecteur = ExcelReader(wb=wb)

        with self.assertRaises(ExcelImportErrors) as capture:
            lecteur.add_indicators("Ind", 1, 2)

        cellules = sorted(e.cell for e in capture.exception.erreurs)
        self.assertEqual(cellules, ["A2", "B2"])
        for erreur in capture.exception.erreurs:
            self.assertEqual(erreur.sheet, "Ind")

    def test_les_indicateurs_valides_ne_sont_pas_perdus(self):
        """Seuls les fautifs manquent de `calculation` ; les autres l'ont."""
        wb = classeur([("Bon", "=Inputs!A2+1"), ("Mauvais", None)])
        lecteur = ExcelReader(wb=wb)

        with self.assertRaises(ExcelImportErrors) as capture:
            lecteur.add_indicators("Ind", 1, 2)

        self.assertEqual(len(capture.exception.erreurs), 1)
        bons = [x for x in lecteur.indicators if "calculation" in x]
        self.assertEqual([x["name"] for x in bons], ["Bon"])

    def test_un_classeur_sain_ne_leve_rien(self):
        wb = classeur([("Bon", "=Inputs!A2+1")])
        lecteur = ExcelReader(wb=wb)
        lecteur.add_indicators("Ind", 1, 2)
        self.assertEqual(len(lecteur.indicators), 1)
        self.assertIn("calculation", lecteur.indicators[0])


class DefautStructurelTests(SimpleTestCase):
    """Ce qui empêche la lecture de commencer lève seul, et c'est voulu."""

    def test_feuille_absente_leve_une_erreur_simple(self):
        wb = classeur([("Bon", "=Inputs!A2+1")])
        lecteur = ExcelReader(wb=wb)

        with self.assertRaises(ExcelImportError) as capture:
            lecteur.add_indicators("FeuilleQuiNExistePas", 1, 2)

        self.assertNotIsInstance(capture.exception, ExcelImportErrors)
        self.assertIn("n'existe pas", str(capture.exception))

    def test_la_feuille_absente_dit_celles_qui_existent(self):
        wb = classeur([("Bon", "=Inputs!A2+1")])
        lecteur = ExcelReader(wb=wb)
        with self.assertRaises(ExcelImportError) as capture:
            lecteur.add_indicators("Absente", 1, 2)
        self.assertIn("Ind", str(capture.exception))


class ReferencesNonQualifieesTests(SimpleTestCase):
    def test_deux_references_locales_sont_collectees_ensemble(self):
        """`get_unknown` parcourt indicateurs puis données avant de rendre la main."""
        lecteur = ExcelReader(wb=Workbook())
        lecteur.indicators = [
            {"excel_simple_name": "Ind!A2", "name": "Premier", "calculation": "B5"},
            {"excel_simple_name": "Ind!B2", "name": "Second", "calculation": "C7"},
        ]
        lecteur.datas = []
        lecteur.inputs = []

        with self.assertRaises(ExcelImportErrors) as capture:
            lecteur.get_unknown()

        self.assertEqual(len(capture.exception.erreurs), 2)
        formules = sorted(e.formula for e in capture.exception.erreurs)
        self.assertEqual(formules, ["B5", "C7"])

    def test_une_reference_qualifiee_ne_leve_pas(self):
        lecteur = ExcelReader(wb=Workbook())
        lecteur.indicators = [
            {"excel_simple_name": "Ind!A2", "name": "Premier", "calculation": "Inputs!A2"},
        ]
        lecteur.datas = []
        lecteur.inputs = []
        lecteur.get_unknown()
        self.assertEqual(lecteur.unknown, ["Inputs!A2"])
