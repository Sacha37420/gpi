"""Ecriture de fichiers texte : apercu integral, confinement, sauvegarde."""

from __future__ import annotations

from pathlib import Path

import pytest

from aiw.controllers.text import MAX_CONTENT_CHARS, TextController
from aiw.errors import AiwError, DocumentError
from aiw.security import WorkspaceGuard


@pytest.fixture
def controller(guard: WorkspaceGuard) -> TextController:
    return TextController(guard)


def _ecrire(controller: TextController, path: str, contenu: str, *, append: bool = False) -> dict:
    preview = controller.preview_write(path, contenu, append=append)
    return controller.apply_write(preview)


def test_cree_un_fichier(controller: TextController, workspace: Path) -> None:
    resultat = _ecrire(controller, "script.py", "print('bonjour')\n")

    assert (workspace / "script.py").read_text(encoding="utf-8") == "print('bonjour')\n"
    assert resultat["written_chars"] == len("print('bonjour')\n")
    assert resultat["backup"] is None


def test_l_apercu_montre_le_contenu_integral(controller: TextController) -> None:
    contenu = "ligne 1\nligne 2\n"
    preview = controller.preview_write("note.txt", contenu, append=False)

    # C'est la garantie que la validation est informee : sans le corps complet,
    # approuver ne veut rien dire.
    assert preview.body == contenu


def test_refuse_un_contenu_trop_long_pour_etre_relu(controller: TextController) -> None:
    with pytest.raises(DocumentError, match="apercu"):
        controller.preview_write("gros.txt", "x" * (MAX_CONTENT_CHARS + 1), append=False)


def test_sauvegarde_avant_de_remplacer(controller: TextController, workspace: Path) -> None:
    _ecrire(controller, "notes.txt", "version 1\n")
    resultat = _ecrire(controller, "notes.txt", "version 2\n")

    assert (workspace / "notes.txt").read_text(encoding="utf-8") == "version 2\n"
    assert resultat["backup"] is not None


def test_ajout_en_fin_de_fichier(controller: TextController, workspace: Path) -> None:
    _ecrire(controller, "journal.txt", "debut\n")
    _ecrire(controller, "journal.txt", "suite\n", append=True)

    assert (workspace / "journal.txt").read_text(encoding="utf-8") == "debut\nsuite\n"


def test_refuse_les_formats_qui_ont_leur_outil(controller: TextController) -> None:
    for nom in ("classeur.xlsx", "note.docx", "doc.pdf"):
        with pytest.raises(DocumentError, match="refusee"):
            controller.preview_write(nom, "contenu", append=False)


def test_refuse_de_sortir_du_perimetre(controller: TextController) -> None:
    with pytest.raises(AiwError):
        controller.preview_write("../evasion.txt", "contenu", append=False)


def test_refuse_si_le_fichier_a_change_depuis_l_apercu(
    controller: TextController, workspace: Path
) -> None:
    preview = controller.preview_write("notes.txt", "nouveau\n", append=False)
    (workspace / "notes.txt").write_text("modifie entre-temps", encoding="utf-8")

    with pytest.raises(DocumentError, match="a change depuis l'apercu"):
        controller.apply_write(preview)


def test_cree_les_dossiers_parents(controller: TextController, workspace: Path) -> None:
    _ecrire(controller, "sous-dossier/outils/script.py", "pass\n")

    assert (workspace / "sous-dossier" / "outils" / "script.py").exists()
