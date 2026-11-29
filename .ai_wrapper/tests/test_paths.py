"""Confinement des chemins : ce sont les tests qui garantissent l'exigence n3."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from aiw.errors import PathOutsideWorkspace
from aiw.security import WorkspaceGuard


def test_chemin_relatif_resolu_dans_la_racine(guard: WorkspaceGuard, workspace: Path) -> None:
    assert guard.resolve("notes.txt") == workspace / "notes.txt"
    assert guard.resolve("sous-dossier/rapport.xlsx").parent == workspace / "sous-dossier"


@pytest.mark.parametrize(
    "candidate",
    [
        "..",
        "../secret.txt",
        "sous-dossier/../../ailleurs/secret.txt",
        "~/.ssh/id_rsa",
        "~",
        "file:///etc/passwd",
        "https://exemple.fr/page",
        "\\\\serveur\\partage\\fichier.txt",
        "//serveur/partage/fichier.txt",
        "",
        "   ",
    ],
)
def test_evasions_refusees(guard: WorkspaceGuard, candidate: str) -> None:
    with pytest.raises(PathOutsideWorkspace):
        guard.resolve(candidate)


def test_chemin_absolu_hors_racine_refuse(guard: WorkspaceGuard, outside: Path) -> None:
    with pytest.raises(PathOutsideWorkspace):
        guard.resolve(str(outside / "secret.txt"))


def test_chemin_absolu_dans_la_racine_accepte(guard: WorkspaceGuard, workspace: Path) -> None:
    assert guard.resolve(str(workspace / "notes.txt")) == workspace / "notes.txt"


def test_octet_nul_refuse(guard: WorkspaceGuard) -> None:
    with pytest.raises(PathOutsideWorkspace):
        guard.resolve("notes\x00.txt")


@pytest.mark.skipif(os.name != "nt", reason="noms reserves specifiques a Windows")
@pytest.mark.parametrize("candidate", ["CON", "nul.txt", "sous-dossier/COM1", "aux"])
def test_peripheriques_windows_refuses(guard: WorkspaceGuard, candidate: str) -> None:
    with pytest.raises(PathOutsideWorkspace):
        guard.resolve(candidate)


@pytest.mark.skipif(
    os.name == "nt", reason="la creation de liens symboliques demande des droits sous Windows"
)
def test_lien_symbolique_vers_l_exterieur_refuse(
    guard: WorkspaceGuard, workspace: Path, outside: Path
) -> None:
    link = workspace / "raccourci"
    link.symlink_to(outside)
    with pytest.raises(PathOutsideWorkspace):
        guard.resolve("raccourci/secret.txt")


def test_extension_imposee(guard: WorkspaceGuard) -> None:
    with pytest.raises(PathOutsideWorkspace):
        guard.resolve("notes.txt", allowed_suffixes=(".xlsx",))


def test_must_exist(guard: WorkspaceGuard) -> None:
    with pytest.raises(PathOutsideWorkspace):
        guard.resolve("absent.txt", must_exist=True)


def test_racine_inexistante_refusee(tmp_path: Path) -> None:
    with pytest.raises(PathOutsideWorkspace):
        WorkspaceGuard(tmp_path / "jamais-cree")


def test_display_relatif(guard: WorkspaceGuard, workspace: Path) -> None:
    assert guard.display(workspace / "sous-dossier" / "a.txt") == "sous-dossier/a.txt"
