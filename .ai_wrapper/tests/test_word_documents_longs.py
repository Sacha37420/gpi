"""Documents longs : justesse des comptes, bornes de reponse, stabilite des index.

Deux dangers opposes, et le second est le pire. Une reponse trop grosse noie le
contexte de l'agent ; une reponse **fausse ou tronquee en silence** lui fait
croire qu'il a tout vu. Ces tests portent surtout sur le second : un compte de
cellules faux desactive l'avertissement qui devait empecher l'agent de conclure
trop vite.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn as wqn

from aiw.config import Config
from aiw.controllers.word import WordController
from aiw.errors import DocumentError
from aiw.office import body as body_reader
from aiw.security import WorkspaceGuard

#: Budget de reponse que le reste de la passerelle s'impose deja
#: (`max_result_chars` de l'analyse, de la cartographie et du PDF).
_BUDGET = 20_000


@pytest.fixture
def word(config: Config, guard: WorkspaceGuard) -> WordController:
    return WordController(config.word, guard)


@pytest.fixture
def fiche(workspace: Path) -> str:
    """Tout le contenu dans un tableau : le cas d'un CV ou d'une fiche technique."""
    doc = Document()
    doc.add_paragraph("Introduction.")
    table = doc.add_table(rows=60, cols=4)
    for ligne in range(60):
        for colonne in range(4):
            table.cell(ligne, colonne).text = f"c{ligne}{colonne}"
    doc.save(str(workspace / "fiche.docx"))
    return "fiche.docx"


# ---------------------------------------------------- justesse des comptes


def test_les_paragraphes_des_cellules_sont_comptes_exactement(
    word: WordController, workspace: Path, fiche: str
) -> None:
    """Le compte pilote l'avertissement « le contenu est dans les tableaux »."""
    doc = Document(str(workspace / fiche))
    assert body_reader.nested_paragraphs(doc) == 240


def test_le_compte_est_stable_d_une_lecture_a_l_autre(
    word: WordController, workspace: Path, fiche: str
) -> None:
    """Un dedoublonnage par identite d'objet donnait un resultat different a chaque fois."""
    comptes = {
        body_reader.nested_paragraphs(Document(str(workspace / fiche))) for _ in range(5)
    }
    assert comptes == {240}


def test_les_cellules_fusionnees_ne_sont_comptees_qu_une_fois(
    word: WordController, workspace: Path
) -> None:
    doc = Document()
    table = doc.add_table(rows=3, cols=3)
    table.cell(0, 0).merge(table.cell(0, 2))
    doc.save(str(workspace / "fusion.docx"))
    relu = Document(str(workspace / "fusion.docx"))
    # Sept cellules reelles : la fusion en remplace trois par une.
    assert body_reader.statistics(relu)["cellules_de_tableau"] == 7


def test_un_tableau_imbrique_est_compte(word: WordController, workspace: Path) -> None:
    """`doc.tables` ne rend que le premier niveau : le reste disparaissait."""
    doc = Document()
    exterieur = doc.add_table(rows=1, cols=1)
    interieur = exterieur.cell(0, 0).add_table(rows=2, cols=2)
    for ligne in range(2):
        for colonne in range(2):
            interieur.cell(ligne, colonne).text = "x"
    doc.save(str(workspace / "imbrique.docx"))
    stats = body_reader.statistics(Document(str(workspace / "imbrique.docx")))
    assert stats["tableaux"] == 2
    assert stats["tableaux_de_premier_niveau"] == 1
    assert stats["cellules_de_tableau"] == 5


def test_l_avertissement_se_declenche_sur_un_document_tout_en_tableau(
    word: WordController, fiche: str
) -> None:
    """Le scenario que cet avertissement existe pour empecher."""
    resultat = word.describe(fiche)
    assert resultat["paragraphes_dans_les_tableaux"] > resultat["statistiques"]["paragraphes"]
    assert any("cellules de tableau" in w for w in resultat["warnings"])


# --------------------------------------------------------------- fusions


def test_une_fusion_horizontale_est_signalee(word: WordController, workspace: Path) -> None:
    doc = Document()
    table = doc.add_table(rows=2, cols=3)
    table.cell(0, 0).merge(table.cell(0, 2))
    doc.save(str(workspace / "h.docx"))
    warnings = word.read_table("h.docx", 0)["warnings"]
    assert any("horizontale" in w and "premiere colonne" in w for w in warnings)


def test_une_fusion_verticale_est_signalee(word: WordController, workspace: Path) -> None:
    """Le cas le plus courant, et celui qu'un balayage ligne par ligne manque."""
    doc = Document()
    table = doc.add_table(rows=4, cols=2)
    table.cell(0, 0).merge(table.cell(3, 0))
    table.cell(0, 0).text = "Intitule"
    doc.save(str(workspace / "v.docx"))
    warnings = word.read_table("v.docx", 0)["warnings"]
    assert any("verticale" in w and "premiere ligne" in w for w in warnings)


# ------------------------------------------------------- niveaux de titre


def test_un_style_renomme_portant_un_niveau_de_plan_fait_un_titre(
    word: WordController, workspace: Path
) -> None:
    """Word ecrit `outlineLvl` dans la **definition du style**, pas sur le paragraphe."""
    doc = Document()
    style = doc.styles.add_style("Chapitre maison", 1)
    style.base_style = doc.styles["Normal"]
    ppr = style.element.get_or_add_pPr()
    niveau = OxmlElement("w:outlineLvl")
    niveau.set(wqn("w:val"), "0")
    ppr.append(niveau)
    doc.add_paragraph("Premiere partie", style="Chapitre maison")
    doc.save(str(workspace / "maison.docx"))

    plan = word.outline("maison.docx")["plan"]
    assert [e["titre"] for e in plan] == ["Premiere partie"]
    assert plan[0]["niveau"] == 1


def test_un_style_derive_herite_du_niveau_de_plan(
    word: WordController, workspace: Path
) -> None:
    doc = Document()
    style = doc.styles.add_style("Section maison", 1)
    style.base_style = doc.styles["Heading 2"]
    doc.add_paragraph("Une section", style="Section maison")
    doc.save(str(workspace / "derive.docx"))
    plan = word.outline("derive.docx")["plan"]
    assert plan and plan[0]["niveau"] == 2


def test_les_titres_se_reconnaissent_dans_d_autres_langues(
    word: WordController, workspace: Path
) -> None:
    """Un document allemand ou italien ne doit pas rendre un plan vide."""
    for nom, attendu in (("Uberschrift 1", 1), ("Titolo 2", 2), ("Rubrik 3", 3)):
        doc = Document()
        style = doc.styles.add_style(nom, 1)
        style.base_style = doc.styles["Normal"]
        doc.add_paragraph("Un titre", style=nom)
        doc.save(str(workspace / "langue.docx"))
        plan = word.outline("langue.docx")["plan"]
        assert plan, f"{nom} n'a pas ete reconnu comme titre"
        assert plan[0]["niveau"] == attendu, nom


def test_un_titre_a_deux_chiffres_est_reconnu(word: WordController, workspace: Path) -> None:
    doc = Document()
    style = doc.styles.add_style("Heading 10", 1)
    style.base_style = doc.styles["Normal"]
    doc.add_paragraph("Profondeur 10", style="Heading 10")
    doc.save(str(workspace / "dix.docx"))
    plan = word.outline("dix.docx")["plan"]
    assert plan and plan[0]["niveau"] == 10


# ------------------------------------------------------ bornes de reponse


def test_la_lecture_plate_borne_le_nombre_de_tableaux(
    word: WordController, workspace: Path
) -> None:
    """Quarante tableaux entiers faisaient 150 000 caracteres de reponse."""
    doc = Document()
    for _ in range(12):
        table = doc.add_table(rows=25, cols=5)
        for ligne in range(25):
            for colonne in range(5):
                table.cell(ligne, colonne).text = f"valeur {ligne}-{colonne}"
    doc.save(str(workspace / "beaucoup.docx"))

    resultat = word.read("beaucoup.docx")
    assert len(resultat["tables"]) <= 5
    assert any("12 tableaux" in w and "word_read_table" in w for w in resultat["warnings"])
    assert len(json.dumps(resultat, ensure_ascii=False)) < _BUDGET


def test_l_inventaire_des_figures_est_borne(word: WordController, workspace: Path) -> None:
    import base64

    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
        "+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    (workspace / "pixel.png").write_bytes(png)
    doc = Document()
    for _ in range(80):
        doc.add_picture(str(workspace / "pixel.png"))
    doc.save(str(workspace / "album.docx"))

    resultat = word.figures("album.docx")
    assert resultat["total"] == 80
    assert len(resultat["figures"]) <= 60
    assert any("figures trouvees" in w for w in resultat["warnings"])
    assert len(json.dumps(resultat, ensure_ascii=False)) < _BUDGET


def test_les_lectures_d_un_document_long_tiennent_dans_le_budget(
    word: WordController, workspace: Path
) -> None:
    doc = Document()
    for numero in range(1200):
        style = "Heading 1" if numero % 40 == 0 else None
        doc.add_paragraph(f"Paragraphe {numero} d'un rapport un peu long.", style=style)
    doc.save(str(workspace / "long.docx"))

    for nom, resultat in (
        ("describe", word.describe("long.docx")),
        ("outline", word.outline("long.docx")),
        ("read", word.read("long.docx")),
        ("read_body", word.read_body("long.docx")),
    ):
        taille = len(json.dumps(resultat, ensure_ascii=False))
        assert taille < _BUDGET, f"{nom} rend {taille} caracteres"


# ------------------------------------------------------ stabilite des index


def test_l_index_de_tableau_survit_a_une_insertion_de_paragraphe(
    word: WordController, workspace: Path
) -> None:
    """C'est la seule numerotation stable : elle fait de word_read_table la lecture
    reutilisable apres une modification."""
    doc = Document()
    doc.add_paragraph("Avant.")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "repere"
    doc.add_paragraph("Apres.")
    doc.save(str(workspace / "mixte.docx"))

    avant = word.read_table("mixte.docx", 0)["cellules"][0][0]
    word.apply_edit(
        word.preview_edit("mixte.docx", "insert_paragraph", {"index": 0, "text": "Insere."})
    )
    assert word.read_table("mixte.docx", 0)["cellules"][0][0] == avant


def test_les_index_de_bloc_se_decalent_et_la_note_le_dit(
    word: WordController, workspace: Path
) -> None:
    doc = Document()
    doc.add_paragraph("Un.")
    doc.add_table(rows=1, cols=1)
    doc.add_paragraph("Deux.")
    doc.save(str(workspace / "mixte.docx"))

    avant = word.read_body("mixte.docx")["blocs"]
    word.apply_edit(
        word.preview_edit("mixte.docx", "insert_paragraph", {"index": 0, "text": "Zero."})
    )
    apres = word.read_body("mixte.docx")["blocs"]
    assert avant[1]["type"] == "tableau"
    assert apres[1]["type"] == "paragraphe"
    assert apres[2]["type"] == "tableau"
    assert "changent" in word.outline("mixte.docx")["note"]


# ------------------------------------------------------------ plafonds


def test_une_archive_qui_gonflerait_trop_est_refusee_avant_lecture(
    workspace: Path,
) -> None:
    """Le plafond du fichier compresse ne protege pas la memoire : un XML
    repetitif se comprime d'un facteur superieur a deux cents."""
    import zipfile

    from aiw.office import package as package_mod

    bombe = workspace / "gonflee.docx"
    with zipfile.ZipFile(bombe, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("gros.xml", "<a/>" * 4_000_000)

    ancien = package_mod.MAX_EXPANDED_BYTES
    package_mod.MAX_EXPANDED_BYTES = 1_000_000
    try:
        with pytest.raises(DocumentError, match="decompresse"):
            package_mod.OoxmlPackage.open(bombe)
    finally:
        package_mod.MAX_EXPANDED_BYTES = ancien
