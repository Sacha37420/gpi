"""Saisie d'un secret par fenetre : l'agent declenche, il ne recoit jamais.

L'invariant que ces tests protegent tient en une phrase : **aucune valeur de
secret ne peut atteindre l'agent, ni par un parametre, ni par une reponse, ni
par le journal d'audit**. Ce n'est pas une consigne de prudence -- `guarded()`
recopie les parametres de chaque appel dans le journal, et une clef passee par
la y resterait en clair, durablement, sans que personne ne l'ait voulu.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any

import pytest

from aiw.approval import dialog_proc
from aiw.approval.gate import prompt_secret_dialog
from aiw.config import PdfConfig
from aiw.controllers.pdf import PdfController
from aiw.errors import ApprovalUnavailable
from aiw.secrets import (
    MISTRAL_ENV,
    MISTRAL_SECRET,
    prompt_and_store,
    read_secret,
    setup_steps,
)
from aiw.security import ScratchGuard, WorkspaceGuard

_CLEF = "sk-essai-0123456789abcdef"


@pytest.fixture
def secrets_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cible = tmp_path / "etat-aiw" / "secrets.json"
    monkeypatch.setenv("AIW_HOME", str(tmp_path / "etat-aiw"))
    monkeypatch.setenv("AIW_SECRETS", str(cible))
    monkeypatch.delenv(MISTRAL_ENV, raising=False)
    return cible


@pytest.fixture
def fenetre(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Remplace le sous-processus de dialogue, en gardant sa charge utile."""
    vu: dict[str, Any] = {}

    def faux(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        vu["payload"] = payload
        vu["timeout"] = timeout
        return {"ok": True, "backend": "faux", "cancelled": False, "secret": _CLEF}

    monkeypatch.setattr("aiw.approval.gate.run_dialog_process", faux)
    return vu


# ------------------------------------------------------- le dialogue lui-meme


def test_la_fenetre_est_ouverte_en_mode_secret(fenetre: dict[str, Any]) -> None:
    prompt_secret_dialog(titre="T", label="L", usage="U", destination="/quelque/part")
    assert fenetre["payload"]["mode"] == "secret"
    assert fenetre["payload"]["backend"] == "auto"


def test_la_fenetre_dit_ou_la_valeur_ira(fenetre: dict[str, Any]) -> None:
    """Coller une clef dans une fenetre ouverte par une IA est sinon un acte de foi."""
    prompt_secret_dialog(titre="T", label="L", usage="Sert a ceci.", destination="/x/s.json")
    texte = dialog_proc._secret_text(fenetre["payload"])
    assert "Sert a ceci." in texte
    assert "/x/s.json" in texte
    assert "jamais rendue a l'assistant" in texte


def test_une_annulation_ne_rend_rien(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "aiw.approval.gate.run_dialog_process",
        lambda payload, timeout: {"ok": True, "cancelled": True, "secret": ""},
    )
    assert prompt_secret_dialog(titre="T", label="L", usage="U") is None


def test_une_saisie_vide_vaut_une_annulation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "aiw.approval.gate.run_dialog_process",
        lambda payload, timeout: {"ok": True, "cancelled": False, "secret": "   "},
    )
    assert prompt_secret_dialog(titre="T", label="L", usage="U") is None


def test_une_fenetre_impossible_est_un_refus_lisible(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "aiw.approval.gate.run_dialog_process",
        lambda payload, timeout: {"ok": False, "error": "no_backend", "message": "rien"},
    )
    with pytest.raises(ApprovalUnavailable, match="fenetre de saisie"):
        prompt_secret_dialog(titre="T", label="L", usage="U")


def test_le_mode_secret_a_un_dos_d_ane_par_chemin_d_affichage() -> None:
    """Un mode sans repli console serait inutilisable sur un poste distant."""
    assert set(dialog_proc._SECRET) == set(dialog_proc._APPROVAL)
    assert "console" in dialog_proc._SECRET


def test_le_repartiteur_connait_le_mode_secret() -> None:
    assert dialog_proc._MODES["secret"] is dialog_proc._SECRET
    assert dialog_proc._MODES["folder"] is dialog_proc._FOLDER


# --------------------------------------------------- enregistrement du secret


def test_le_secret_est_ecrit_et_relu(secrets_file: Path, fenetre: dict[str, Any]) -> None:
    chemin = prompt_and_store(MISTRAL_SECRET, titre="T", label="L", usage="U")
    assert chemin == secrets_file
    secret = read_secret(MISTRAL_SECRET, MISTRAL_ENV)
    assert secret is not None
    assert secret.value == _CLEF


def test_prompt_and_store_ne_rend_que_le_chemin(
    secrets_file: Path, fenetre: dict[str, Any]
) -> None:
    """Un appelant ne doit pas pouvoir journaliser la valeur, meme par erreur."""
    resultat = prompt_and_store(MISTRAL_SECRET, titre="T", label="L", usage="U")
    assert isinstance(resultat, Path)
    assert _CLEF not in str(resultat)


def test_une_annulation_n_ecrit_aucun_fichier(
    secrets_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "aiw.approval.gate.run_dialog_process",
        lambda payload, timeout: {"ok": True, "cancelled": True, "secret": ""},
    )
    assert prompt_and_store(MISTRAL_SECRET, titre="T", label="L", usage="U") is None
    assert not secrets_file.exists()


# ------------------------------------------------------------- l'outil MCP


@pytest.fixture
def pdf(tmp_path: Path, workspace: Path) -> PdfController:
    scratch = ScratchGuard(tmp_path / "cache-pdf", str(workspace))
    return PdfController(PdfConfig(), WorkspaceGuard(workspace), scratch)


def test_l_outil_n_a_aucun_parametre() -> None:
    """La signature est la garantie, pas la docstring : rien ne peut entrer."""
    assert inspect.signature(PdfController.set_credential).parameters.keys() == {"self"}


def test_la_reponse_ne_contient_aucune_trace_du_secret(
    pdf: PdfController, secrets_file: Path, fenetre: dict[str, Any]
) -> None:
    resultat = pdf.set_credential()
    rendu = json.dumps(resultat, ensure_ascii=False)
    assert resultat["enregistree"] is True
    assert _CLEF not in rendu
    # Ni la valeur, ni un fragment : quatre caracteres suffisent a reconnaitre
    # une clef dans un journal, et n'aident personne.
    assert _CLEF[:6] not in rendu
    assert _CLEF[-4:] not in rendu


def test_la_reponse_dit_la_longueur_sans_la_valeur(
    pdf: PdfController, secrets_file: Path, fenetre: dict[str, Any]
) -> None:
    """Assez pour reconnaitre un collage tronque, jamais assez pour s'en servir."""
    resultat = pdf.set_credential()
    assert resultat["credential"]["length"] == len(_CLEF)
    assert resultat["credential"]["configured"] is True


def test_une_annulation_est_rendue_sans_erreur(
    pdf: PdfController, secrets_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "aiw.approval.gate.run_dialog_process",
        lambda payload, timeout: {"ok": True, "cancelled": True, "secret": ""},
    )
    resultat = pdf.set_credential()
    assert resultat["enregistree"] is False
    assert "annulee" in resultat["raison"]


def test_une_variable_d_environnement_prioritaire_est_signalee(
    pdf: PdfController, secrets_file: Path, fenetre: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sinon l'utilisateur croit avoir change la clef alors qu'elle est ignoree."""
    monkeypatch.setenv(MISTRAL_ENV, "clef-de-l-environnement")
    resultat = pdf.set_credential()
    assert any("prime sur le fichier" in w for w in resultat["warnings"])


# --------------------------------------------------------- marche a suivre


def test_la_marche_a_suivre_nomme_l_outil_avant_le_terminal(secrets_file: Path) -> None:
    """Une marche a suivre qui commence par « ouvre un terminal » se contourne."""
    etapes = " ".join(setup_steps())
    assert "pdf_set_key" in etapes
    assert etapes.index("pdf_set_key") < etapes.index("aiw set-mistral-key")


def test_le_statut_renvoie_la_marche_a_suivre_quand_la_clef_manque(
    pdf: PdfController, secrets_file: Path
) -> None:
    etat = pdf.status()
    assert etat["credential"]["configured"] is False
    assert any("pdf_set_key" in etape for etape in etat["credential"]["setup_steps"])


def test_aucun_outil_pdf_n_accepte_un_secret_en_parametre() -> None:
    """Le garde-fou central, verifie sur les signatures et non sur l'intention."""
    import re

    source = Path(__file__).resolve().parents[1] / "src" / "aiw" / "tools" / "pdf_tools.py"
    texte = source.read_text(encoding="utf-8")
    suspects = re.findall(r"^\s{8}(\w*(?:key|clef|token|secret|password)\w*)\s*:", texte, re.M | re.I)
    assert not suspects, f"parametre(s) suspect(s) : {suspects}"
