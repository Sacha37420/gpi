"""Controleur Word : apercu par diff, index de paragraphes, garde-fous."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from docx import Document

from aiw.config import Config
from aiw.controllers.word import WordController
from aiw.errors import DocumentError, PathOutsideWorkspace
from aiw.security import WorkspaceGuard

#: PNG transparent de 1x1 pixel, le plus petit fichier valide pour python-docx.
_MINI_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@pytest.fixture
def word(config: Config, guard: WorkspaceGuard) -> WordController:
    return WordController(config.word, guard)


@pytest.fixture
def document(word: WordController) -> str:
    word.apply_create(word.preview_create("note.docx", "Compte rendu"))
    for text in ("Premier paragraphe.", "Deuxieme paragraphe.", "Troisieme paragraphe."):
        word.apply_edit(word.preview_edit("note.docx", "append_paragraph", {"text": text}))
    return "note.docx"


@pytest.fixture
def image(workspace: Path) -> str:
    (workspace / "capture.png").write_bytes(_MINI_PNG)
    return "capture.png"


def test_creation_avec_titre(word: WordController, workspace: Path) -> None:
    word.apply_create(word.preview_create("vide.docx", "Titre"))
    assert (workspace / "vide.docx").exists()
    assert Document(str(workspace / "vide.docx")).paragraphs[0].text == "Titre"


def test_lecture_indexee(word: WordController, document: str) -> None:
    data = word.read(document)
    textes = [p["text"] for p in data["paragraphs"]]
    assert "Deuxieme paragraphe." in textes
    assert data["paragraphs"][0]["index"] == 0


def test_apercu_est_un_diff(word: WordController, document: str) -> None:
    preview = word.preview_edit(
        document, "append_paragraph", {"text": "Un paragraphe ajoute."}
    )
    assert "Un paragraphe ajoute." in preview.body
    assert preview.body.startswith("---") or "+++" in preview.body


def test_apercu_n_ecrit_rien(word: WordController, document: str, workspace: Path) -> None:
    avant = (workspace / document).read_bytes()
    word.preview_edit(document, "append_paragraph", {"text": "Jamais enregistre."})
    assert (workspace / document).read_bytes() == avant


def test_insertion_a_une_position(word: WordController, document: str) -> None:
    word.apply_edit(
        word.preview_edit(document, "insert_paragraph", {"index": 1, "text": "Insere."})
    )
    assert word.read(document)["paragraphs"][1]["text"] == "Insere."


def test_remplacement_de_paragraphe(word: WordController, document: str) -> None:
    word.apply_edit(
        word.preview_edit(document, "replace_paragraph", {"index": 1, "text": "Remplace."})
    )
    assert word.read(document)["paragraphs"][1]["text"] == "Remplace."


def test_suppression_de_paragraphe(word: WordController, document: str) -> None:
    avant = word.read(document)["total_paragraphs"]
    word.apply_edit(word.preview_edit(document, "delete_paragraph", {"index": 1}))
    assert word.read(document)["total_paragraphs"] == avant - 1


def test_index_hors_limites(word: WordController, document: str) -> None:
    with pytest.raises(DocumentError, match="hors limites"):
        word.preview_edit(document, "delete_paragraph", {"index": 999})


def test_remplacement_de_texte(word: WordController, document: str) -> None:
    result = word.apply_edit(
        word.preview_edit(
            document,
            "replace_text",
            {"search": "paragraphe", "replace": "alinea", "match_case": True},
        )
    )
    assert result["result"]["occurrences"] >= 3
    assert "alinea" in word.read(document)["paragraphs"][1]["text"]


def test_remplacement_sans_occurrence(word: WordController, document: str) -> None:
    with pytest.raises(DocumentError, match="Aucune occurrence"):
        word.preview_edit(
            document, "replace_text", {"search": "introuvable-xyz", "replace": "x"}
        )


def test_ajout_de_tableau(word: WordController, document: str) -> None:
    word.apply_edit(
        word.preview_edit(
            document, "add_table", {"rows": [["Nom", "Valeur"], ["a", "1"]]}
        )
    )
    describe = word.describe(document)
    assert describe["tables"] == 1


def test_tableau_irregulier_refuse(word: WordController, document: str) -> None:
    with pytest.raises(DocumentError, match="meme largeur"):
        word.preview_edit(document, "add_table", {"rows": [["a", "b"], ["c"]]})


@pytest.fixture
def tableau(word: WordController, document: str, workspace: Path) -> str:
    """Un tableau dont la premiere cellule de contenu porte du gras, puis un
    second paragraphe sans gras : de quoi verifier l'heritage de mise en forme."""
    word.apply_edit(
        word.preview_edit(document, "add_table", {"rows": [["Rubrique", "Contenu"], ["a", "b"]]})
    )
    doc = Document(str(workspace / document))
    cellule = doc.tables[0].cell(0, 1)
    cellule.paragraphs[0].runs[0].bold = True
    cellule.add_paragraph("seconde ligne")
    doc.save(str(workspace / document))
    return document


def test_copie_reprend_le_document_a_l_identique(
    word: WordController, document: str, workspace: Path
) -> None:
    word.apply_copy(word.preview_copy(document, "copie.docx"))
    assert (workspace / "copie.docx").read_bytes() == (workspace / document).read_bytes()


def test_copie_sur_soi_refusee(word: WordController, document: str) -> None:
    with pytest.raises(DocumentError, match="meme fichier"):
        word.preview_copy(document, document)


def test_set_cell_herite_de_la_mise_en_forme(
    word: WordController, tableau: str, workspace: Path
) -> None:
    word.apply_edit(
        word.preview_edit(
            tableau,
            "set_cell",
            {"table": 0, "row": 0, "column": 1, "lines": ["Titre", "detail 1", "detail 2"]},
        )
    )
    cellule = Document(str(workspace / tableau)).tables[0].cell(0, 1)
    assert [p.text for p in cellule.paragraphs] == ["Titre", "detail 1", "detail 2"]
    # Ligne 0 : mise en forme du paragraphe 0 du modele, donc en gras.
    assert cellule.paragraphs[0].runs[0].bold is True
    # Ligne 2 : au-dela du modele, elle reprend le dernier paragraphe non vide.
    assert cellule.paragraphs[2].runs[0].bold is not True


def test_set_cell_signale_l_extrapolation(word: WordController, tableau: str) -> None:
    resultat = word.apply_edit(
        word.preview_edit(
            tableau,
            "set_cell",
            {"table": 0, "row": 0, "column": 1, "lines": ["a", "b", "c", "d"]},
        )
    )
    assert resultat["result"] == {"paragraphs_written": 4, "model_paragraphs": 2}


def test_set_cell_refuse_une_liste_vide(word: WordController, tableau: str) -> None:
    with pytest.raises(DocumentError, match="liste non vide"):
        word.preview_edit(tableau, "set_cell", {"table": 0, "row": 0, "column": 1, "lines": []})


def test_set_cell_hors_limites(word: WordController, tableau: str) -> None:
    with pytest.raises(DocumentError, match="hors limites"):
        word.preview_edit(tableau, "set_cell", {"table": 0, "row": 9, "column": 0, "lines": ["x"]})


def test_set_cell_sans_tableau(word: WordController, document: str) -> None:
    with pytest.raises(DocumentError, match="aucun tableau"):
        word.preview_edit(document, "set_cell", {"table": 0, "row": 0, "column": 0, "lines": ["x"]})


def test_ligne_dupliquee_a_l_identique(
    word: WordController, tableau: str, workspace: Path
) -> None:
    word.apply_edit(word.preview_edit(tableau, "copy_table_row", {"table": 0, "row": 1}))
    table = Document(str(workspace / tableau)).tables[0]
    assert len(table.rows) == 3
    assert [c.text for c in table.rows[2].cells] == [c.text for c in table.rows[1].cells]


def test_ligne_dupliquee_en_position_donnee(
    word: WordController, tableau: str, workspace: Path
) -> None:
    word.apply_edit(
        word.preview_edit(tableau, "copy_table_row", {"table": 0, "row": 1, "position": 0})
    )
    table = Document(str(workspace / tableau)).tables[0]
    assert table.rows[0].cells[0].text == "a"


def test_position_de_duplication_hors_limites(word: WordController, tableau: str) -> None:
    with pytest.raises(DocumentError, match="hors limites"):
        word.preview_edit(tableau, "copy_table_row", {"table": 0, "row": 0, "position": 99})


def _document_a_grand_tableau(word: WordController, document: str, lignes: int) -> str:
    contenu = [[f"L{i}", f"V{i}"] for i in range(lignes)]
    word.apply_edit(word.preview_edit(document, "add_table", {"rows": contenu}))
    return document


def test_tableau_lu_au_dela_de_cinq_lignes(word: WordController, document: str) -> None:
    # Un CV ou une fiche tient entier dans un tableau : le tronquer a cinq
    # lignes rendait le document illisible sans qu'aucun champ ne le signale.
    _document_a_grand_tableau(word, document, 9)
    table = word.read(document)["tables"][0]
    assert table["rows"] == 9
    assert table["rows_returned"] == 9
    assert table["next_row_offset"] is None
    assert table["preview"][8] == ["L8", "V8"]


def test_tableau_pagine(word: WordController, document: str) -> None:
    _document_a_grand_tableau(word, document, 12)

    debut = word.read(document, table_limit=5)["tables"][0]
    assert debut["rows"] == 12
    assert debut["row_start"] == 0
    assert debut["rows_returned"] == 5
    assert debut["next_row_offset"] == 5
    assert debut["preview"][0] == ["L0", "V0"]

    suite = word.read(document, table_start=debut["next_row_offset"], table_limit=5)
    assert suite["tables"][0]["preview"][0] == ["L5", "V5"]
    assert suite["tables"][0]["next_row_offset"] == 10

    fin = word.read(document, table_start=10, table_limit=5)["tables"][0]
    assert fin["rows_returned"] == 2
    assert fin["next_row_offset"] is None


def test_troncature_de_tableau_signalee(word: WordController, document: str) -> None:
    _document_a_grand_tableau(word, document, 12)
    assert "table_start" in word.read(document, table_limit=5)["note"]
    assert "table_start" not in word.read(document)["note"]


def test_ajout_d_image(word: WordController, document: str, image: str) -> None:
    avant = word.describe(document)["paragraphs"]
    word.apply_edit(
        word.preview_edit(document, "add_image", {"image_path": image, "width_inches": 3})
    )
    describe = word.describe(document)
    assert describe["paragraphs"] == avant + 1
    # Le paragraphe ajoute contient l'image (une relation `graphic`), pas de texte.
    assert word.read(document)["paragraphs"][-1]["text"] == ""


def test_image_hors_perimetre_refusee(word: WordController, document: str, outside: Path) -> None:
    (outside / "secret.png").write_bytes(_MINI_PNG)
    with pytest.raises(PathOutsideWorkspace):
        word.preview_edit(document, "add_image", {"image_path": str(outside / "secret.png")})


def test_image_extension_refusee(word: WordController, document: str, workspace: Path) -> None:
    (workspace / "notes.txt").write_text("pas une image", encoding="utf-8")
    with pytest.raises(PathOutsideWorkspace, match="[Ee]xtension"):
        word.preview_edit(document, "add_image", {"image_path": "notes.txt"})


def test_image_introuvable(word: WordController, document: str) -> None:
    with pytest.raises(PathOutsideWorkspace, match="n'existe pas"):
        word.preview_edit(document, "add_image", {"image_path": "absente.png"})


def test_image_largeur_invalide_refusee(word: WordController, document: str, image: str) -> None:
    with pytest.raises(DocumentError, match="positif"):
        word.preview_edit(document, "add_image", {"image_path": image, "width_inches": -1})


def test_operation_inconnue(word: WordController, document: str) -> None:
    with pytest.raises(DocumentError, match="Operation inconnue"):
        word.preview_edit(document, "formater_tout", {})


def test_ecriture_refusee_si_le_document_a_change(
    word: WordController, document: str, workspace: Path
) -> None:
    preview = word.preview_edit(document, "append_paragraph", {"text": "Tardif."})
    doc = Document(str(workspace / document))
    doc.add_paragraph("Modification concurrente.")
    doc.save(str(workspace / document))
    with pytest.raises(DocumentError, match="a change depuis l'apercu"):
        word.apply_edit(preview)


def test_chemin_hors_perimetre(word: WordController, outside: Path) -> None:
    with pytest.raises(PathOutsideWorkspace):
        word.describe(str(outside / "ailleurs.docx"))
