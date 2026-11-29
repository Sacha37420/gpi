"""
Tests de la conversion des classeurs et des documents Word — sans réseau.

Les fichiers sont **fabriqués dans les tests** : un `.xlsx` par openpyxl, un
`.docx` par `zipfile` et une chaîne XML. Aucun fichier binaire n'entre dans le
dépôt, et chaque cas se lit dans le test qui le produit.

Le test qui compte le plus est `test_le_texte_se_decoupe_comme_un_ocr` : il ne
vérifie pas la conversion mais **le contrat**. Si la forme produite cesse
d'être celle de l'OCR, le découpage par identifiants et la vérification des
citations se dégradent en silence — et c'est exactement le genre de panne que
ce dépôt refuse, parce qu'elle est indiscernable d'un document pauvre.
"""

import io
import zipfile

from django.test import SimpleTestCase

from . import bureautique, splitting

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


# ----------------------------------------------------------------------
# Fabriques
# ----------------------------------------------------------------------

def _classeur(remplir):
    """Classeur en mémoire. `remplir(wb)` reçoit le classeur openpyxl."""
    import openpyxl

    wb = openpyxl.Workbook()
    remplir(wb)
    tampon = io.BytesIO()
    wb.save(tampon)
    return tampon.getvalue()


def _docx(corps_xml):
    """`.docx` minimal : seul `word/document.xml` est lu par la conversion."""
    document = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:document xmlns:w="{W}"><w:body>{corps_xml}</w:body></w:document>'
    )
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as archive:
        # Les deux pièces qu'un lecteur strict attend ; la conversion ne lit
        # que la seconde, mais un .docx sans `[Content_Types].xml` n'en est pas un.
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", document)
    return tampon.getvalue()


def _paragraphe(texte, *, style=None, liste=False, saut=False):
    proprietes = ""
    if style or liste:
        proprietes = "<w:pPr>"
        if style:
            proprietes += f'<w:pStyle w:val="{style}"/>'
        if liste:
            proprietes += "<w:numPr><w:ilvl w:val=\"0\"/></w:numPr>"
        proprietes += "</w:pPr>"
    rupture = '<w:r><w:br w:type="page"/></w:r>' if saut else ""
    return f"<w:p>{proprietes}<w:r><w:t>{texte}</w:t></w:r>{rupture}</w:p>"


# ----------------------------------------------------------------------
# Portier de format
# ----------------------------------------------------------------------

class FormatTests(SimpleTestCase):
    def test_formats_acceptes(self):
        self.assertEqual(bureautique.format_de("audit.xlsx"), "xlsx")
        self.assertEqual(bureautique.format_de("RAPPORT.DOCX"), "docx")
        self.assertEqual(bureautique.format_de("dpe.pdf"), "ocr")
        self.assertTrue(bureautique.est_bureautique("suivi.xlsm"))
        self.assertFalse(bureautique.est_bureautique("dpe.pdf"))

    def test_format_ancien_refuse_avec_la_conduite_a_tenir(self):
        """Un refus franc vaut mieux qu'une conversion approximative — mais il
        doit dire quoi faire."""
        code, detail = bureautique.refus_de_format("vieux.xls")
        self.assertEqual(code, bureautique.FORMAT_ANCIEN)
        self.assertIn(".xlsx", detail)
        code, detail = bureautique.refus_de_format("vieux.doc")
        self.assertEqual(code, bureautique.FORMAT_ANCIEN)
        self.assertIn(".docx", detail)

    def test_csv_renvoie_vers_limport_de_parc(self):
        """Une liste de bâtiments en lignes n'a rien à faire dans un modèle de
        langage : l'import de parc est exact, contrôlé et gratuit."""
        code, detail = bureautique.refus_de_format("parc.csv")
        self.assertEqual(code, bureautique.FORMAT_INCONNU)
        self.assertIn("import de parc", detail)

    def test_un_format_accepte_nest_pas_refuse(self):
        for nom in ("a.pdf", "b.png", "c.jpeg", "d.xlsx", "e.docx"):
            self.assertIsNone(bureautique.refus_de_format(nom), nom)


# ----------------------------------------------------------------------
# Classeurs
# ----------------------------------------------------------------------

class ClasseurTests(SimpleTestCase):
    def _simple(self):
        from datetime import datetime

        def remplir(wb):
            feuille = wb.active
            feuille.title = "Enveloppe"
            feuille["A1"] = "Libellé"
            feuille["B1"] = "Valeur"
            feuille["A2"] = "Année de construction"
            feuille["B2"] = 1945
            feuille["A3"] = "Date du diagnostic"
            feuille["B3"] = datetime(2024, 3, 15)
            feuille["A4"] = "Isolation"
            feuille["B4"] = True
            autre = wb.create_sheet("Consommations")
            autre["A1"] = "kWh"
            autre["A2"] = 120000
            wb.create_sheet("Vide")

        return _classeur(remplir)

    def test_une_page_par_feuille_nommee(self):
        texte, pages, avertissements = bureautique.vers_texte(self._simple(), "a.xlsx")
        self.assertIn("--- page 1 (feuille « Enveloppe ») ---", texte)
        self.assertIn("--- page 2 (feuille « Consommations ») ---", texte)
        self.assertEqual([p["numero"] for p in pages], [1, 2])
        self.assertEqual(avertissements, [])

    def test_feuille_sans_valeur_na_pas_de_page(self):
        """Une feuille vide n'apprend rien, et une page vide invite à inventer."""
        texte, pages, _ = bureautique.vers_texte(self._simple(), "a.xlsx")
        self.assertNotIn("Vide", texte)
        self.assertEqual(len(pages), 2)

    def test_les_cellules_sortent_en_tableau_html(self):
        texte, _, _ = bureautique.vers_texte(self._simple(), "a.xlsx")
        self.assertIn("<table>", texte)
        self.assertIn("<td>Année de construction</td><td>1945</td>", texte)

    def test_une_date_sort_a_liso(self):
        """« 03/15/2024 » et « 15/03/2024 » ne se départagent pas : c'est
        l'erreur d'extraction la plus coûteuse, et la seule parade est de ne
        jamais écrire un format ambigu."""
        texte, _, _ = bureautique.vers_texte(self._simple(), "a.xlsx")
        self.assertIn("2024-03-15", texte)
        self.assertNotIn("00:00:00", texte)

    def test_un_booleen_sort_dans_le_vocabulaire_du_classeur(self):
        texte, _, _ = bureautique.vers_texte(self._simple(), "a.xlsx")
        self.assertIn("<td>VRAI</td>", texte)

    def test_cellules_fusionnees_rendues_en_colspan(self):
        """C'est la raison d'être de ce chemin : un OCR perd la frontière des
        cellules, et un en-tête fusionné sur trois colonnes cesse de dire à
        quoi il s'applique."""
        def remplir(wb):
            feuille = wb.active
            feuille.title = "F"
            feuille["A1"] = "Consommations par énergie"
            feuille.merge_cells("A1:C1")
            feuille["A2"] = "Gaz"
            feuille["B2"] = "Élec"
            feuille["C2"] = "Bois"

        texte, _, _ = bureautique.vers_texte(_classeur(remplir), "a.xlsx")
        self.assertIn('<td colspan="3">Consommations par énergie</td>', texte)
        self.assertIn("<td>Gaz</td><td>Élec</td><td>Bois</td>", texte)

    def test_feuille_masquee_lue_et_signalee(self):
        """Un auteur masque souvent la feuille des données brutes — celle qui
        porte les chiffres."""
        def remplir(wb):
            feuille = wb.active
            feuille.title = "Synthèse"
            feuille["A1"] = "voir données"
            brutes = wb.create_sheet("Brutes")
            brutes["A1"] = "Surface"
            brutes["B1"] = 1234.5
            brutes.sheet_state = "hidden"

        texte, _, _ = bureautique.vers_texte(_classeur(remplir), "a.xlsx")
        self.assertIn("feuille « Brutes », masquée", texte)
        self.assertIn("1234.5", texte)

    def test_les_colonnes_vides_de_mise_en_forme_sont_ignorees(self):
        """`max_column` compte la mise en forme : suivre ces bornes produirait
        un tableau de cellules vides."""
        def remplir(wb):
            feuille = wb.active
            feuille.title = "F"
            feuille["A1"] = "Surface"
            feuille["B1"] = 100
            feuille["Z50"] = None

        texte, _, _ = bureautique.vers_texte(_classeur(remplir), "a.xlsx")
        self.assertEqual(texte.count("<tr>"), 1)
        self.assertEqual(texte.count("<td>"), 2)

    def test_classeur_sans_valeurs_calculees_est_dit_tel_quel(self):
        """Un classeur produit par un script n'a jamais été calculé par un
        tableur : `data_only` ne rend que des `None`. Le présenter comme un
        classeur vide serait faux **et** silencieux."""
        def remplir(wb):
            feuille = wb.active
            feuille.title = "F"
            feuille["A1"] = "=1+1"

        texte, _, avertissements = bureautique.vers_texte(_classeur(remplir), "a.xlsx")
        self.assertEqual(texte, "")
        self.assertIn(bureautique.SANS_VALEURS_CALCULEES, avertissements)

    def test_feuille_trop_grande_est_tronquee_et_signalee(self):
        def remplir(wb):
            feuille = wb.active
            feuille.title = "Grande"
            for ligne in range(1, 40):
                feuille.cell(row=ligne, column=1, value=f"ligne {ligne}")

        original = bureautique.MAX_CELLULES_PAR_FEUILLE
        bureautique.MAX_CELLULES_PAR_FEUILLE = 10
        try:
            texte, _, avertissements = bureautique.vers_texte(_classeur(remplir), "a.xlsx")
        finally:
            bureautique.MAX_CELLULES_PAR_FEUILLE = original

        self.assertIn("FEUILLE_TRONQUEE:Grande", avertissements)
        self.assertIn("feuille tronquée", texte)
        self.assertIn("ligne 1<", texte)
        self.assertNotIn("ligne 39", texte)

    def test_fichier_illisible(self):
        with self.assertRaises(bureautique.ConversionImpossible) as capture:
            bureautique.vers_texte(b"ceci n'est pas un classeur", "a.xlsx")
        self.assertEqual(capture.exception.code, bureautique.ARCHIVE_ILLISIBLE)


# ----------------------------------------------------------------------
# Documents Word
# ----------------------------------------------------------------------

class DocxTests(SimpleTestCase):
    def test_titres_paragraphes_et_listes(self):
        corps = (
            _paragraphe("Diagnostic", style="Heading1")
            + _paragraphe("Le bâtiment est en brique.")
            + _paragraphe("Toiture terrasse", liste=True)
        )
        texte, _, _ = bureautique.vers_texte(_docx(corps), "a.docx")
        self.assertIn("<h2>Diagnostic</h2>", texte)
        self.assertIn("<p>Le bâtiment est en brique.</p>", texte)
        self.assertIn("<li>Toiture terrasse</li>", texte)

    def test_style_de_titre_francais(self):
        """Le `styleId` reste anglais chez Word, mais d'autres générateurs
        écrivent « Titre1 »."""
        texte, _, _ = bureautique.vers_texte(
            _docx(_paragraphe("Site A", style="Titre2")), "a.docx")
        self.assertIn("<h3>Site A</h3>", texte)

    def test_saut_de_page_explicite_fait_une_page(self):
        corps = (
            _paragraphe("Bâtiment A", saut=True)
            + _paragraphe("Bâtiment B")
        )
        texte, pages, _ = bureautique.vers_texte(_docx(corps), "a.docx")
        self.assertEqual(len(pages), 2)
        self.assertIn("--- page 2 ---", texte)

    def test_a_defaut_les_titres_de_niveau_1_font_les_sections(self):
        """Un rapport multi-bâtiments porte un titre par bâtiment, et c'est le
        découpage que `splitting` saura exploiter. Le marqueur dit « section »
        parce qu'un .docx n'a pas de pages avant d'être rendu."""
        corps = (
            _paragraphe("Bâtiment A", style="Heading1")
            + _paragraphe("Surface : 100 m²")
            + _paragraphe("Bâtiment B", style="Heading1")
            + _paragraphe("Surface : 200 m²")
        )
        texte, pages, _ = bureautique.vers_texte(_docx(corps), "a.docx")
        self.assertEqual(len(pages), 2)
        self.assertIn("--- page 1 (section « Bâtiment A ») ---", texte)
        self.assertIn("--- page 2 (section « Bâtiment B ») ---", texte)

    def test_un_seul_titre_ne_decoupe_pas(self):
        corps = _paragraphe("Rapport", style="Heading1") + _paragraphe("Texte.")
        texte, pages, _ = bureautique.vers_texte(_docx(corps), "a.docx")
        self.assertEqual(len(pages), 1)
        self.assertIn("--- page 1 ---", texte)

    def test_tableau_avec_gridspan_et_vmerge(self):
        corps = (
            f'<w:tbl xmlns:w="{W}">'
            '<w:tr><w:trPr><w:tblHeader/></w:trPr>'
            '<w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr><w:p><w:r><w:t>Surfaces</w:t></w:r></w:p></w:tc>'
            "</w:tr>"
            "<w:tr>"
            '<w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr><w:p><w:r><w:t>Aile nord</w:t></w:r></w:p></w:tc>'
            "<w:tc><w:p><w:r><w:t>120</w:t></w:r></w:p></w:tc>"
            "</w:tr>"
            "<w:tr>"
            "<w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p/></w:tc>"
            "<w:tc><w:p><w:r><w:t>80</w:t></w:r></w:p></w:tc>"
            "</w:tr>"
            "</w:tbl>"
        )
        texte, _, _ = bureautique.vers_texte(_docx(corps), "a.docx")
        self.assertIn('<th colspan="2">Surfaces</th>', texte)
        self.assertIn('<td rowspan="2">Aile nord</td><td>120</td>', texte)
        # La continuation est absorbée, pas rendue comme une cellule vide.
        self.assertIn("<tr><td>80</td></tr>", texte)

    def test_le_code_dun_champ_nest_pas_du_texte(self):
        """`w:instrText` porte la formule de renvoi, jamais la valeur affichée :
        l'extraire ferait citer « PAGEREF _Toc12 » comme une donnée."""
        corps = (
            f'<w:p xmlns:w="{W}"><w:r><w:instrText>PAGEREF _Toc12</w:instrText></w:r>'
            "<w:r><w:t>Surface : 100</w:t></w:r></w:p>"
        )
        texte, _, _ = bureautique.vers_texte(_docx(corps), "a.docx")
        self.assertIn("Surface : 100", texte)
        self.assertNotIn("PAGEREF", texte)

    def test_le_repli_de_compatibilite_ne_double_pas_le_texte(self):
        """`mc:Fallback` est la version de repli d'un contenu déjà présent dans
        `mc:Choice` : le lire doublerait chaque valeur, et un nombre lu deux
        fois se cite aussi bien une fois de trop."""
        mc = "http://schemas.openxmlformats.org/markup-compatibility/2006"
        corps = (
            f'<w:p xmlns:w="{W}" xmlns:mc="{mc}"><mc:AlternateContent>'
            "<mc:Choice><w:r><w:t>Surface 100</w:t></w:r></mc:Choice>"
            "<mc:Fallback><w:r><w:t>Surface 100</w:t></w:r></mc:Fallback>"
            "</mc:AlternateContent></w:p>"
        )
        texte, _, _ = bureautique.vers_texte(_docx(corps), "a.docx")
        self.assertEqual(texte.count("Surface 100"), 1)

    def test_archive_sans_corps(self):
        tampon = io.BytesIO()
        with zipfile.ZipFile(tampon, "w") as archive:
            archive.writestr("autre.xml", "<x/>")
        with self.assertRaises(bureautique.ConversionImpossible) as capture:
            bureautique.vers_texte(tampon.getvalue(), "a.docx")
        self.assertEqual(capture.exception.code, bureautique.DOCX_SANS_CORPS)

    def test_docx_qui_nest_pas_une_archive(self):
        with self.assertRaises(bureautique.ConversionImpossible) as capture:
            bureautique.vers_texte(b"\xd0\xcf\x11\xe0 vieux .doc renomme", "a.docx")
        self.assertEqual(capture.exception.code, bureautique.ARCHIVE_ILLISIBLE)


# ----------------------------------------------------------------------
# Le contrat avec le reste de la chaîne
# ----------------------------------------------------------------------

class ContratAvecLOcrTests(SimpleTestCase):
    """Si la forme produite cesse d'être celle de l'OCR, le découpage par
    identifiants et l'ancrage des citations se dégradent **en silence**."""

    def test_le_texte_se_decoupe_comme_un_ocr(self):
        def remplir(wb):
            premiere = wb.active
            premiere.title = "Bâtiment A"
            premiere["A1"] = "Id Batiment"
            premiere["B1"] = "BAT-A"
            seconde = wb.create_sheet("Bâtiment B")
            seconde["A1"] = "Id Batiment"
            seconde["B1"] = "BAT-B"

        texte, _, _ = bureautique.vers_texte(_classeur(remplir), "a.xlsx")
        pages = splitting.parse_pages(texte)
        self.assertEqual([p["numero"] for p in pages], [1, 2])

        parts = splitting.split_by_identifiers(pages)
        self.assertIsNotNone(parts, "le découpage par identifiants doit s'appliquer")
        self.assertEqual(len(parts), 2)

    def test_le_marqueur_de_locr_reste_reconnu(self):
        """La détente du motif ne doit pas casser le chemin PDF."""
        pages = splitting.parse_pages("--- page 1 ---\nun\n\n--- page 2 ---\ndeux")
        self.assertEqual([p["numero"] for p in pages], [1, 2])
        self.assertEqual(pages[0]["texte"], "un")

    def test_une_citation_du_classeur_sancre_dans_le_texte(self):
        """Ce qui est converti doit pouvoir être cité : la valeur se lit dans
        sa citation, et la citation dans la source."""
        from ..albert import grounding

        def remplir(wb):
            feuille = wb.active
            feuille.title = "F"
            feuille["A1"] = "Surface utile"
            feuille["B1"] = 1234.5

        texte, _, _ = bureautique.vers_texte(_classeur(remplir), "a.xlsx")
        citation = "<td>Surface utile</td><td>1234.5</td>"
        self.assertIn(grounding.normalize(citation), grounding.normalize(texte))
        ok, motif = grounding.is_grounded("1234,5", citation, policy=grounding.NUMERIC)
        self.assertTrue(ok, motif)
