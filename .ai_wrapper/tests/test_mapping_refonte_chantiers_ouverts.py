"""`RegistreChantiers`, en isolation — pas seulement à travers les outils MCP.

Ce que ces tests garantissent :

* un chantier enregistré se relit sous l'identifiant rendu, et deux
  enregistrements successifs rendent deux identifiants distincts ;
* un identifiant inconnu lève un refus exploitable, jamais un `KeyError` brut ;
* `retirer()` rend un chantier introuvable, et ne lève rien s'il l'est déjà ;
* `clear()` vide tout le registre en un geste (ce que `Runtime.shutdown()`
  appelle, pour ne pas laisser un chantier abandonné survivre indéfiniment).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiw.errors import MappingError
from aiw.mapping.chantier import (
    Chantier,
    SortieChantier,
    SourceVecteur,
    construire,
)
from aiw.mapping.chantiers_ouverts import RegistreChantiers
from aiw.security.paths import WorkspaceGuard

_DONNEES = Path(__file__).resolve().parent / "donnees"
_COMMUNES = _DONNEES / "points_communes.geojson"
_CRS_FRANCE = "EPSG:2154"


@pytest.fixture(autouse=True)
def aiw_home_isole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sans ceci, le repli du dossier de travail écrirait dans le vrai
    `~/.aiw` de la machine qui exécute la suite (même motif que
    `test_mapping_refonte_chantier.py`)."""
    monkeypatch.setenv("AIW_HOME", str(tmp_path / "aiw-home"))


@pytest.fixture
def espace(tmp_path: Path) -> Path:
    dossier = tmp_path / "espace_utilisateur"
    dossier.mkdir()
    return dossier


def _construit_reel(espace: Path):
    """Un `ChantierConstruit` réel — la classe ne prend rien d'autre, et un
    registre qui n'aurait jamais vu l'objet réel ne prouverait rien."""
    guard = WorkspaceGuard(espace)
    destination = espace / "communes.gpkg"
    chantier = Chantier(
        working_crs=_CRS_FRANCE,
        sources=(
            SourceVecteur(
                nom="communes", chemin=_COMMUNES, display_path="points_communes.geojson"
            ),
        ),
        sortie=SortieChantier(
            layer_id="communes", chemin=destination, display_path="communes.gpkg"
        ),
    )
    return construire(chantier, guard, project_dir=None)


def test_enregistrer_puis_get_rend_le_meme_objet(espace: Path) -> None:
    registre = RegistreChantiers()
    construit = _construit_reel(espace)

    chantier_id = registre.enregistrer(construit)

    assert isinstance(chantier_id, str) and chantier_id
    assert registre.get(chantier_id) is construit


def test_deux_enregistrements_rendent_deux_identifiants_distincts(espace: Path) -> None:
    registre = RegistreChantiers()
    premier = registre.enregistrer(_construit_reel(espace))
    second = registre.enregistrer(_construit_reel(espace))

    assert premier != second
    assert registre.get(premier) is not registre.get(second)


def test_get_sur_un_identifiant_inconnu_leve_un_refus_exploitable() -> None:
    registre = RegistreChantiers()
    with pytest.raises(MappingError, match="introuvable"):
        registre.get("0123456789abcdef")


def test_retirer_puis_get_redevient_introuvable(espace: Path) -> None:
    registre = RegistreChantiers()
    chantier_id = registre.enregistrer(_construit_reel(espace))

    registre.retirer(chantier_id)

    with pytest.raises(MappingError, match="introuvable"):
        registre.get(chantier_id)


def test_retirer_un_identifiant_deja_absent_ne_leve_rien() -> None:
    registre = RegistreChantiers()
    registre.retirer("jamais-enregistre")  # ne doit pas lever


def test_clear_vide_tout_le_registre(espace: Path) -> None:
    registre = RegistreChantiers()
    premier = registre.enregistrer(_construit_reel(espace))
    second = registre.enregistrer(_construit_reel(espace))

    registre.clear()

    with pytest.raises(MappingError, match="introuvable"):
        registre.get(premier)
    with pytest.raises(MappingError, match="introuvable"):
        registre.get(second)
