"""Le dossier de travail cartographique : les trois états du §4.1.3.

Confirmé sûr, confirmé dangereux, indéterminé — testés séparément, sur des
`tmp_path` fabriqués (ici, fabriquer des arrangements de dossiers est un
test unitaire ordinaire, pas une prétention sur un fichier producteur réel).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiw.config import mapping_scratch_root
from aiw.mapping.travail import (
    NOM_DOSSIER_SERVICE,
    project_dir_depuis_environnement,
    resoudre_dossier_travail,
)
from aiw.security.paths import WorkspaceGuard
from aiw.security.scratch import ScratchGuard


@pytest.fixture(autouse=True)
def aiw_home_isole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sans ceci, le repli (`mapping_scratch_root()`) ecrirait dans le
    vrai ~/.aiw de la machine qui execute la suite -- exactement le genre
    d'effet de bord que la discipline des gardiens existe pour empecher."""
    monkeypatch.setenv("AIW_HOME", str(tmp_path / "aiw-home"))


@pytest.fixture
def espace(tmp_path: Path) -> Path:
    dossier = tmp_path / "espace_utilisateur"
    dossier.mkdir()
    return dossier


def test_confirme_sur_utilise_le_perimetre_autorise(espace: Path, tmp_path: Path) -> None:
    guard = WorkspaceGuard(espace)
    projet = tmp_path / "un_projet_ailleurs"
    projet.mkdir()

    gardien, alerte = resoudre_dossier_travail(guard, project_dir=projet)

    assert alerte is None
    assert isinstance(gardien, WorkspaceGuard)
    assert gardien.root == (espace / NOM_DOSSIER_SERVICE).resolve()


def test_confirme_dangereux_replie_et_alerte(espace: Path) -> None:
    """Le perimetre autorise EST le projet (le cas de ce depot-ci aujourd'hui,
    verifie en direct par le dossier E) : l'alerte se declenche et le module
    replie, il ne place pas le dossier de travail dans le projet quand meme."""
    guard = WorkspaceGuard(espace)

    gardien, alerte = resoudre_dossier_travail(guard, project_dir=espace)

    assert alerte is not None
    assert "hors de la passerelle" in alerte
    assert isinstance(gardien, ScratchGuard)
    assert gardien.root == mapping_scratch_root().resolve()


def test_indetermine_replie_sans_alerte(espace: Path) -> None:
    """CLAUDE_PROJECT_DIR absent : repli identique au cas dangereux, mais
    sans alerte -- ce n'est pas un risque confirme, seulement inconnu."""
    guard = WorkspaceGuard(espace)

    gardien, alerte = resoudre_dossier_travail(guard, project_dir=None)

    assert alerte is None
    assert isinstance(gardien, ScratchGuard)
    # La racine affichee par workspace_status est celle ou l'on ecrit vraiment.
    assert gardien.root == mapping_scratch_root().resolve()


def test_le_repli_reste_utilisable_pour_ecrire(espace: Path, tmp_path: Path) -> None:
    """Garde-fou : le gardien rendu dans le cas de repli doit reellement
    fonctionner, pas seulement etre du bon type."""
    guard = WorkspaceGuard(espace)
    gardien, _ = resoudre_dossier_travail(guard, project_dir=None)
    cible = gardien.resolve("essai.txt")
    cible.write_text("contenu", encoding="utf-8")
    assert cible.read_text(encoding="utf-8") == "contenu"


def test_le_perimetre_confirme_sur_reste_lui_aussi_utilisable(espace: Path, tmp_path: Path) -> None:
    guard = WorkspaceGuard(espace)
    projet = tmp_path / "un_projet_ailleurs"
    projet.mkdir()
    gardien, _ = resoudre_dossier_travail(guard, project_dir=projet)
    cible = gardien.resolve("essai.txt")
    cible.write_text("contenu", encoding="utf-8")
    assert cible.read_text(encoding="utf-8") == "contenu"
    assert cible.is_relative_to(espace)


def test_project_dir_depuis_environnement_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    assert project_dir_depuis_environnement() is None


def test_project_dir_depuis_environnement_present(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert project_dir_depuis_environnement() == tmp_path
