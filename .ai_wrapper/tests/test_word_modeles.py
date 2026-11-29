"""Modeles de mise en forme : capture depuis un document source, puis application.

Le point sensible de cette famille tient en une phrase : **appliquer un modele a
un document deja redige ne leve aucune erreur, meme quand il l'aplatit**. Un
paragraphe dont le style n'existe pas dans le modele retombe sur Normal, sans
message. Le taux de recouvrement calcule avant validation est le seul chiffre
qui dise si l'operation va reussir -- ces tests verifient qu'il est juste et
qu'il est montre.
"""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from docx import Document
from docx.shared import Pt

from aiw.config import Config
from aiw.controllers.word import WordController
from aiw.errors import DocumentError
from aiw.office.template import TEMPLATE_DIRNAME
from aiw.office.verify import assert_conform
from aiw.security import WorkspaceGuard

_MINI_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@pytest.fixture
def word(config: Config, guard: WorkspaceGuard) -> WordController:
    return WordController(config.word, guard)


@pytest.fixture
def charte(workspace: Path) -> str:
    """Un document de charte : styles maison, logo en en-tete, texte a jeter."""
    (workspace / "logo.png").write_bytes(_MINI_PNG)
    doc = Document()
    style = doc.styles.add_style("Chapeau maison", 1)
    style.base_style = doc.styles["Normal"]
    style.font.size = Pt(13)
    doc.add_heading("Titre de la charte", 1)
    doc.add_paragraph("Texte qui ne doit pas survivre a la capture.")
    doc.add_paragraph("Chapeau", style="Chapeau maison")
    doc.add_picture(str(workspace / "logo.png"))
    doc.add_table(rows=2, cols=2)
    entete = doc.sections[0].header
    entete.paragraphs[0].text = "Direction generale"
    entete.paragraphs[0].add_run().add_picture(str(workspace / "logo.png"))
    doc.save(str(workspace / "charte.docx"))
    return "charte.docx"


@pytest.fixture
def capture(word: WordController, charte: str) -> str:
    word.apply_template_capture(word.preview_template_capture(charte, "maison"))
    return "maison"


# ------------------------------------------------------------------- capture


def test_le_modele_garde_la_forme_et_jette_le_texte(
    word: WordController, capture: str, workspace: Path
) -> None:
    fichier = workspace / TEMPLATE_DIRNAME / "maison.docx"
    assert fichier.exists()
    assert_conform(fichier)
    modele = Document(str(fichier))
    assert all("ne doit pas survivre" not in p.text for p in modele.paragraphs)
    assert modele.tables == []
    assert "Chapeau maison" in [s.name for s in modele.styles]


def test_le_modele_garde_l_en_tete_et_son_logo(
    word: WordController, capture: str, workspace: Path
) -> None:
    """Un logo de charte vit dans l'en-tete : le jeter viderait le modele de sa raison."""
    modele = Document(str(workspace / TEMPLATE_DIRNAME / "maison.docx"))
    entete = modele.sections[0].header
    assert "Direction generale" in entete.paragraphs[0].text
    assert entete._element.findall(
        ".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}drawing"
    )


def test_la_capture_retire_les_figures_du_corps_et_le_dit(
    word: WordController, charte: str
) -> None:
    preview = word.preview_template_capture(charte, "essai")
    assert any("bloc(s) de corps retires" in str(v) for _, v in preview.details)


def test_l_apercu_montre_le_theme_et_les_styles_de_galerie(
    word: WordController, charte: str
) -> None:
    preview = word.preview_template_capture(charte, "essai")
    assert "Theme" in preview.body
    assert "couleurs" in preview.body


def test_le_descripteur_accompagne_le_modele(
    word: WordController, capture: str, workspace: Path
) -> None:
    descripteur = workspace / TEMPLATE_DIRNAME / "maison.json"
    assert descripteur.exists()
    assert b"nombre_de_styles" in descripteur.read_bytes()


def test_les_modeles_se_listent_avec_leurs_comptes(
    word: WordController, capture: str
) -> None:
    modeles = word.list_templates()["modeles"]
    assert [m["nom"] for m in modeles] == ["maison"]
    assert modeles[0]["nombre_de_styles"] > 0


def test_un_nom_de_modele_invalide_est_refuse(word: WordController, charte: str) -> None:
    with pytest.raises(DocumentError, match="Nom de modele invalide"):
        word.preview_template_capture(charte, "../evasion")


# ------------------------------------------------- creation depuis un modele


def test_un_document_neuf_nait_deja_a_la_charte(
    word: WordController, capture: str, workspace: Path
) -> None:
    word.apply_create_from_template(
        word.preview_create_from_template("neuf.docx", "maison", "Rapport 2026")
    )
    assert_conform(workspace / "neuf.docx")
    doc = Document(str(workspace / "neuf.docx"))
    assert "Chapeau maison" in [s.name for s in doc.styles]
    assert "Direction generale" in doc.sections[0].header.paragraphs[0].text
    assert any("Rapport 2026" in p.text for p in doc.paragraphs)


def test_partir_d_un_modele_inconnu_oriente_vers_la_liste(word: WordController) -> None:
    with pytest.raises(DocumentError, match="word_templates"):
        word.preview_create_from_template("neuf.docx", "absent")


# ------------------------------------------------------------- application


def test_le_taux_de_recouvrement_est_calcule_avant_validation(
    word: WordController, capture: str, workspace: Path
) -> None:
    """C'est le seul chiffre qui dise si l'operation va reussir ou aplatir."""
    doc = Document()
    doc.add_heading("Titre", 1)
    doc.add_paragraph("Corps.")
    doc.save(str(workspace / "cible.docx"))

    preview = word.preview_package_edit("cible.docx", "template_apply", {"modele": "maison"})
    assert "Recouvrement des styles" in [label for label, _ in preview.details]
    assert "%" in preview.body


def test_un_style_absent_du_modele_est_nomme_avant_l_application(
    word: WordController, capture: str, workspace: Path
) -> None:
    """Le paragraphe retomberait sur Normal, en silence : le refus doit venir avant."""
    doc = Document()
    inconnu = doc.styles.add_style("Style qui n_existe pas ailleurs", 1)
    inconnu.base_style = doc.styles["Normal"]
    doc.add_paragraph("Texte.", style="Style qui n_existe pas ailleurs")
    doc.save(str(workspace / "cible.docx"))

    preview = word.preview_package_edit("cible.docx", "template_apply", {"modele": "maison"})
    assert "Retomberont sur Normal" in preview.body
    assert any("retomberont sur le style Normal" in str(v) for _, v in preview.details)


def test_l_application_transplante_la_couche_de_style(
    word: WordController, capture: str, workspace: Path
) -> None:
    doc = Document()
    doc.add_heading("Titre", 1)
    doc.add_paragraph("Corps.")
    doc.save(str(workspace / "cible.docx"))

    resultat = word.apply_package_edit(
        word.preview_package_edit("cible.docx", "template_apply", {"modele": "maison"})
    )
    assert "styles" in resultat["result"]["parties_appliquees"]
    assert "theme" in resultat["result"]["parties_appliquees"]
    assert_conform(workspace / "cible.docx")
    # Le texte du document cible n'a pas bouge : seule sa presentation a change.
    relu = Document(str(workspace / "cible.docx"))
    assert [p.text for p in relu.paragraphs] == ["Titre", "Corps."]
    assert "Chapeau maison" in [s.name for s in relu.styles]


def test_appliquer_un_modele_inconnu_oriente_vers_la_capture(
    word: WordController, workspace: Path
) -> None:
    Document().save(str(workspace / "cible.docx"))
    with pytest.raises(DocumentError, match="word_template_capture"):
        word.preview_package_edit("cible.docx", "template_apply", {"modele": "absent"})


def test_un_recouvrement_complet_ne_produit_aucune_reserve(
    word: WordController, capture: str, workspace: Path
) -> None:
    doc = Document()
    doc.add_paragraph("Rien que du Normal.")
    doc.save(str(workspace / "cible.docx"))
    preview = word.preview_package_edit("cible.docx", "template_apply", {"modele": "maison"})
    assert "100.0 %" in preview.body or "100 %" in preview.body
