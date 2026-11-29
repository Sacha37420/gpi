"""Figures d'un document Word : inventaire, extraction, graphiques, transplantation.

Chaque test qui produit un fichier le soumet a `assert_conform`. C'est la
discipline centrale de cette famille : un document OOXML incoherent **ne leve
aucune erreur**. Il se relit meme correctement avec python-docx. C'est Word qui,
a l'ouverture, supprime ce qui cloche -- sans message, et trop tard.
"""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from docx import Document
from docx.shared import Inches
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches as PInches

from aiw.config import Config
from aiw.controllers.word import WordController
from aiw.errors import DocumentError, PathOutsideWorkspace
from aiw.office.package import OoxmlPackage
from aiw.office.verify import assert_conform, verify_file
from aiw.security import WorkspaceGuard

_MINI_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@pytest.fixture
def word(config: Config, guard: WorkspaceGuard) -> WordController:
    return WordController(config.word, guard)


@pytest.fixture
def image(workspace: Path) -> str:
    (workspace / "pixel.png").write_bytes(_MINI_PNG)
    return "pixel.png"


@pytest.fixture
def illustre(workspace: Path, image: str) -> str:
    """Un document avec une image dans le corps et une autre dans l'en-tete."""
    doc = Document()
    doc.add_heading("Rapport", 1)
    doc.add_paragraph("Texte.")
    doc.add_picture(str(workspace / image), width=Inches(2))
    entete = doc.sections[0].header
    entete.paragraphs[0].text = "Charte"
    entete.paragraphs[0].add_run().add_picture(str(workspace / image), width=Inches(1))
    doc.save(str(workspace / "illustre.docx"))
    return "illustre.docx"


@pytest.fixture
def deck(workspace: Path, image: str) -> str:
    """Une presentation avec une image et un graphique natif."""
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Titre"
    slide.shapes.add_picture(str(workspace / image), PInches(1), PInches(2), PInches(2))
    donnees = CategoryChartData()
    donnees.categories = ["a", "b", "c"]
    donnees.add_series("mesure", (1.0, 2.0, 3.0))
    slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, PInches(4), PInches(2), PInches(4), PInches(3), donnees
    )
    prs.save(str(workspace / "deck.pptx"))
    return "deck.pptx"


def _appliquer(word: WordController, path: str, operation: str, params: dict) -> dict:
    return word.apply_package_edit(word.preview_package_edit(path, operation, params))


# ------------------------------------------------------------------ inventaire


def test_l_inventaire_trouve_les_figures_des_en_tetes(
    word: WordController, illustre: str
) -> None:
    """Un logo de charte ne vit jamais dans le corps : le manquer les manque tous."""
    resultat = word.figures(illustre)
    emplacements = {f["emplacement"] for f in resultat["figures"]}
    assert "corps du document" in emplacements
    assert any("en-tete" in e for e in emplacements)
    assert resultat["par_type"]["image"] == 2


def test_chaque_figure_porte_sa_taille_affichee(word: WordController, illustre: str) -> None:
    tailles = [f.get("affichee_pouces") for f in word.figures(illustre)["figures"]]
    assert [2.0, 2.0] in tailles
    assert [1.0, 1.0] in tailles


def test_l_inventaire_est_vide_sur_un_document_sans_figure(
    word: WordController, workspace: Path
) -> None:
    Document().save(str(workspace / "nu.docx"))
    resultat = word.figures("nu.docx")
    assert resultat["total"] == 0
    assert resultat["figures"] == []


# ------------------------------------------------------------------ extraction


def test_extraction_ecrit_les_fichiers_annonces(
    word: WordController, illustre: str, workspace: Path
) -> None:
    preview = word.preview_figure_extract(illustre, [0], "extraits")
    (workspace / "extraits").mkdir()
    resultat = word.apply_figure_extract(preview)
    assert resultat["total"] == 1
    ecrit = workspace / resultat["fichiers"][0]["fichier"]
    assert ecrit.exists()
    assert ecrit.read_bytes() == _MINI_PNG


def test_extraction_groupe_plusieurs_figures_en_un_apercu(
    word: WordController, illustre: str
) -> None:
    """Huit illustrations ne doivent pas ouvrir huit fenetres de validation."""
    preview = word.preview_figure_extract(illustre, [0, 1], ".")
    assert "2 figure(s)" in preview.action
    assert preview.body.count("->") == 2


def test_extraction_refuse_un_index_hors_limites(word: WordController, illustre: str) -> None:
    with pytest.raises(DocumentError, match="2 figure"):
        word.preview_figure_extract(illustre, [9], ".")


def test_extraction_refuse_un_dossier_hors_perimetre(
    word: WordController, illustre: str
) -> None:
    with pytest.raises(PathOutsideWorkspace):
        word.preview_figure_extract(illustre, [0], "../ailleurs")


def test_deux_figures_de_meme_nom_ne_s_ecrasent_pas(
    word: WordController, illustre: str
) -> None:
    preview = word.preview_figure_extract(illustre, [0, 1], ".")
    noms = [e["fichier"] for e in preview.payload["plan"]]
    assert len(set(noms)) == 2


# ------------------------------------------------------------------ graphiques


def test_un_graphique_est_natif_et_emmene_ses_donnees(
    word: WordController, illustre: str, workspace: Path
) -> None:
    """Un graphique dont les donnees ne suivent pas n'est plus modifiable."""
    _appliquer(
        word,
        illustre,
        "add_chart",
        {
            "type": "histogramme",
            "categories": ["a", "b"],
            "series": [{"nom": "s", "valeurs": [1, 2]}],
            "titre": "Essai",
        },
    )
    assert_conform(workspace / illustre)
    pkg = OoxmlPackage.open(workspace / illustre)
    assert any(p.startswith("word/charts/") for p in pkg.partnames())
    assert any(p.endswith(".xlsx") for p in pkg.partnames())
    assert word.figures(illustre)["par_type"]["graphique"] == 1


def test_un_graphique_refuse_des_series_incoherentes(
    word: WordController, illustre: str
) -> None:
    with pytest.raises(DocumentError, match="1 valeur"):
        word.preview_package_edit(
            illustre,
            "add_chart",
            {
                "type": "lignes",
                "categories": ["a", "b"],
                "series": [{"nom": "s", "valeurs": [1]}],
            },
        )


def test_l_apercu_d_un_graphique_montre_les_donnees(
    word: WordController, illustre: str
) -> None:
    preview = word.preview_package_edit(
        illustre,
        "add_chart",
        {
            "type": "histogramme",
            "categories": ["a", "b"],
            "series": [{"nom": "mesure", "valeurs": [10, 20]}],
        },
    )
    assert "mesure" in preview.body
    assert "10" in preview.body


def test_deux_graphiques_ne_partagent_pas_un_identifiant(
    word: WordController, illustre: str, workspace: Path
) -> None:
    """Word ne garde qu'un dessin par identifiant : le second effacerait le premier."""
    for titre in ("premier", "second"):
        _appliquer(
            word,
            illustre,
            "add_chart",
            {
                "type": "histogramme",
                "categories": ["a"],
                "series": [{"nom": titre, "valeurs": [1]}],
                "titre": titre,
            },
        )
    assert_conform(workspace / illustre)
    assert word.figures(illustre)["par_type"]["graphique"] == 2


# -------------------------------------------------------------- transplantation


def test_un_graphique_de_presentation_entre_dans_un_document(
    word: WordController, illustre: str, deck: str, workspace: Path
) -> None:
    """Le seul chemin possible : la passerelle deplace la figure, ne la fabrique pas."""
    inventaire = OoxmlPackage.open(workspace / deck)
    from aiw.office.figures import inventory, pptx_hosts

    figures = inventory(inventaire, pptx_hosts(inventaire))
    index = next(f.index for f in figures if f.kind == "graphique")

    resultat = _appliquer(word, illustre, "figure_copy", {"source": deck, "figure": index})
    assert resultat["result"]["type"] == "graphique"
    assert_conform(workspace / illustre)
    assert word.figures(illustre)["par_type"]["graphique"] == 1
    # Le classeur des donnees a suivi : sans lui, le graphique n'est plus editable.
    pkg = OoxmlPackage.open(workspace / illustre)
    assert any(p.endswith(".xlsx") for p in pkg.partnames())


def test_une_image_de_diapositive_entre_sans_element_orphelin(
    word: WordController, illustre: str, deck: str, workspace: Path
) -> None:
    """`p:nvPr` n'existe pas en DrawingML : transpose tel quel, Word perd l'image."""
    from aiw.office.figures import inventory, pptx_hosts

    source = OoxmlPackage.open(workspace / deck)
    index = next(f.index for f in inventory(source, pptx_hosts(source)) if f.kind == "image")

    _appliquer(word, illustre, "figure_copy", {"source": deck, "figure": index})
    rapport = verify_file(workspace / illustre)
    assert rapport["conforme"], rapport["erreurs"]
    assert not [i for i in rapport["erreurs"] if i["code"] == "nvpr_en_trop"]


def test_une_figure_reprise_ne_laisse_aucune_relation_pendante(
    word: WordController, illustre: str, workspace: Path
) -> None:
    """Sans reecriture des `rId`, la figure pointerait vers le document d'origine."""
    autre = Document()
    autre.add_picture(str(workspace / "pixel.png"), width=Inches(1))
    autre.save(str(workspace / "autre.docx"))

    _appliquer(word, illustre, "figure_copy", {"source": "autre.docx", "figure": 0})
    rapport = verify_file(workspace / illustre)
    assert not [i for i in rapport["erreurs"] if i["code"] == "relation_pendante"]
    assert rapport["conforme"], rapport["erreurs"]


def test_copier_une_figure_hors_limites_dit_combien_il_y_en_a(
    word: WordController, illustre: str, deck: str
) -> None:
    with pytest.raises(DocumentError, match="figure"):
        word.preview_package_edit(illustre, "figure_copy", {"source": deck, "figure": 42})


def test_l_apercu_d_une_copie_nomme_les_parties_entrainees(
    word: WordController, illustre: str, deck: str, workspace: Path
) -> None:
    from aiw.office.figures import inventory, pptx_hosts

    source = OoxmlPackage.open(workspace / deck)
    index = next(f.index for f in inventory(source, pptx_hosts(source)) if f.kind == "graphique")
    preview = word.preview_package_edit(illustre, "figure_copy", {"source": deck, "figure": index})
    assert "chart" in preview.body
    assert any("copie conforme" in str(v) for _, v in preview.details)


# ---------------------------------------------------------------------- images


def test_une_image_s_insere_a_une_position_donnee(
    word: WordController, illustre: str, image: str, workspace: Path
) -> None:
    word.apply_edit(
        word.preview_edit(
            illustre,
            "add_image",
            {"image_path": image, "width_inches": 1.0, "index": 0},
        )
    )
    assert_conform(workspace / illustre)
    blocs = word.read_body(illustre)["blocs"]
    assert blocs[0]["figures"] == 1


def test_le_texte_de_remplacement_est_conserve(
    word: WordController, illustre: str, image: str
) -> None:
    """Sans lui, la figure est muette pour un lecteur d'ecran."""
    word.apply_edit(
        word.preview_edit(
            illustre,
            "add_image",
            {
                "image_path": image,
                "width_inches": 1.0,
                "texte_de_remplacement": "Schema de principe",
            },
        )
    )
    descriptions = [f["texte_de_remplacement"] for f in word.figures(illustre)["figures"]]
    assert "Schema de principe" in descriptions


def test_un_format_non_inserable_est_refuse_avec_son_extension(
    word: WordController, illustre: str, workspace: Path
) -> None:
    (workspace / "logo.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", "utf-8")
    with pytest.raises(PathOutsideWorkspace, match="Extension refusee"):
        word.preview_edit(illustre, "add_image", {"image_path": "logo.svg"})


def test_un_metafichier_exige_ses_deux_dimensions(
    word: WordController, illustre: str, workspace: Path
) -> None:
    """Personne ici ne sait lire la taille d'un EMF : la deviner serait l'inventer."""
    (workspace / "dessin.emf").write_bytes(b"\x01\x00\x00\x00" + b"\x00" * 100)
    with pytest.raises(DocumentError, match="height_inches"):
        word.preview_edit(
            illustre, "add_image", {"image_path": "dessin.emf", "width_inches": 2.0}
        )


def test_trois_images_ne_partagent_pas_un_identifiant_de_dessin(
    word: WordController, illustre: str, image: str, workspace: Path
) -> None:
    for _ in range(3):
        word.apply_edit(
            word.preview_edit(
                illustre, "add_image", {"image_path": image, "width_inches": 1.0}
            )
        )
    rapport = verify_file(workspace / illustre)
    assert not [
        i for i in rapport["erreurs"] if i["code"] == "identifiant_de_dessin_duplique"
    ], rapport["erreurs"]
