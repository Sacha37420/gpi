"""Controleur PowerPoint : apercu par diff, index de diapositives, garde-fous."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from pptx import Presentation

from aiw.config import Config
from aiw.controllers.powerpoint import PowerPointController
from aiw.errors import DocumentError, PathOutsideWorkspace
from aiw.security import WorkspaceGuard

#: PNG transparent de 1x1 pixel, le plus petit fichier valide pour python-pptx.
_MINI_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@pytest.fixture
def pptx(config: Config, guard: WorkspaceGuard) -> PowerPointController:
    return PowerPointController(config.powerpoint, guard)


@pytest.fixture
def deck(pptx: PowerPointController) -> str:
    pptx.apply_create(pptx.preview_create("presentation.pptx", "Titre general"))
    pptx.apply_edit(
        pptx.preview_edit(
            "presentation.pptx",
            "add_slide",
            {"layout": 1, "title": "Constats", "body": "Premier point\nSecond point"},
        )
    )
    return "presentation.pptx"


@pytest.fixture
def image(workspace: Path) -> str:
    (workspace / "capture.png").write_bytes(_MINI_PNG)
    return "capture.png"


def _slide_texts(workspace: Path, nom: str) -> list[str]:
    prs = Presentation(str(workspace / nom))
    textes = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                textes.append(shape.text_frame.text)
    return textes


# ------------------------------------------------------------------------- lectures


def test_creation_et_lecture(pptx: PowerPointController, deck: str) -> None:
    resume = pptx.describe(deck)

    assert resume["slides"] == 2
    assert resume["slides_overview"][0]["title"] == "Titre general"
    assert any(layout["name"] for layout in resume["layouts_available"])


def test_read_expose_les_index_de_forme(pptx: PowerPointController, deck: str) -> None:
    lecture = pptx.read(deck)

    assert lecture["total_slides"] == 2
    formes = lecture["slides"][1]["shapes"]
    assert [f["index"] for f in formes] == list(range(len(formes)))
    assert any("Premier point" in f["text"] for f in formes)


# ------------------------------------------------------------------------ ecritures


def test_ajout_de_diapositive(pptx: PowerPointController, deck: str, workspace: Path) -> None:
    apercu = pptx.preview_edit(deck, "add_slide", {"layout": 1, "title": "Suite"})
    assert "Suite" in apercu.body, "l'apercu doit montrer le texte ajoute"

    pptx.apply_edit(apercu)
    assert "Suite" in _slide_texts(workspace, deck)


def test_suppression_de_diapositive(pptx: PowerPointController, deck: str, workspace: Path) -> None:
    apercu = pptx.preview_edit(deck, "delete_slide", {"slide_index": 1})
    assert "Constats" in apercu.body, "l'apercu doit montrer ce qui disparait"

    pptx.apply_edit(apercu)
    prs = Presentation(str(workspace / deck))
    assert len(prs.slides) == 1
    assert "Constats" not in _slide_texts(workspace, deck)


def test_set_text_remplace_le_contenu(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    pptx.apply_edit(
        pptx.preview_edit(
            deck, "set_text", {"slide_index": 1, "shape_index": 0, "text": "Nouveau titre"}
        )
    )
    assert "Nouveau titre" in _slide_texts(workspace, deck)
    assert "Constats" not in _slide_texts(workspace, deck)


def test_ajout_de_textbox(pptx: PowerPointController, deck: str, workspace: Path) -> None:
    pptx.apply_edit(
        pptx.preview_edit(
            deck, "add_textbox", {"slide_index": 0, "text": "Mention libre", "top_inches": 5.0}
        )
    )
    assert "Mention libre" in _slide_texts(workspace, deck)


def test_ajout_d_image(pptx: PowerPointController, deck: str, image: str, workspace: Path) -> None:
    avant = len(Presentation(str(workspace / deck)).slides[0].shapes)
    pptx.apply_edit(
        pptx.preview_edit(deck, "add_image", {"slide_index": 0, "image_path": image})
    )
    apres = len(Presentation(str(workspace / deck)).slides[0].shapes)

    assert apres == avant + 1


def test_remplacement_de_texte(pptx: PowerPointController, deck: str, workspace: Path) -> None:
    resultat = pptx.apply_edit(
        pptx.preview_edit(
            deck, "replace_text", {"search": "Premier point", "replace": "Point liminaire"}
        )
    )

    assert resultat["result"]["occurrences"] == 1
    assert "Point liminaire" in " ".join(_slide_texts(workspace, deck))


# -------------------------------------------------------------------- garde-fous


def test_operation_inconnue_refusee(pptx: PowerPointController, deck: str) -> None:
    with pytest.raises(DocumentError, match="Operation inconnue"):
        pptx.preview_edit(deck, "faire_le_cafe", {})


def test_index_de_diapositive_hors_limites(pptx: PowerPointController, deck: str) -> None:
    with pytest.raises(DocumentError, match="hors limites"):
        pptx.preview_edit(deck, "delete_slide", {"slide_index": 99})


def test_index_de_forme_hors_limites(pptx: PowerPointController, deck: str) -> None:
    with pytest.raises(DocumentError, match="hors limites"):
        pptx.preview_edit(deck, "set_text", {"slide_index": 0, "shape_index": 99, "text": "x"})


def test_layout_hors_limites(pptx: PowerPointController, deck: str) -> None:
    with pytest.raises(DocumentError, match="hors limites"):
        pptx.preview_edit(deck, "add_slide", {"layout": 99})


def test_titre_refuse_sur_mise_en_page_sans_titre(pptx: PowerPointController, deck: str) -> None:
    # La mise en page 6 du modele par defaut est vierge : pas d'espace titre.
    with pytest.raises(DocumentError, match="titre"):
        pptx.preview_edit(deck, "add_slide", {"layout": 6, "title": "Impossible"})


def test_remplacement_sans_occurrence_echoue(pptx: PowerPointController, deck: str) -> None:
    with pytest.raises(DocumentError, match="Aucune occurrence"):
        pptx.preview_edit(deck, "replace_text", {"search": "absent", "replace": "x"})


def test_refuse_de_sortir_du_perimetre(pptx: PowerPointController) -> None:
    with pytest.raises(PathOutsideWorkspace):
        pptx.preview_create("../evasion.pptx")


def test_refuse_une_extension_etrangere(pptx: PowerPointController) -> None:
    with pytest.raises(PathOutsideWorkspace):
        pptx.preview_create("presentation.docx")


def test_refuse_si_le_fichier_a_change_depuis_l_apercu(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    apercu = pptx.preview_edit(deck, "add_slide", {"layout": 1, "title": "Tardive"})

    prs = Presentation(str(workspace / deck))
    prs.slides.add_slide(prs.slide_layouts[6])
    prs.save(str(workspace / deck))

    with pytest.raises(DocumentError, match="a change depuis l'apercu"):
        pptx.apply_edit(apercu)


def test_sauvegarde_avant_ecriture(pptx: PowerPointController, deck: str) -> None:
    resultat = pptx.apply_edit(
        pptx.preview_edit(deck, "add_slide", {"layout": 1, "title": "Avec sauvegarde"})
    )

    assert resultat["backup"] is not None
