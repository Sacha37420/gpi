"""Autorisations memorisees : bornees dans le temps et par cible.

Une delegation qui n'expire pas n'en est plus une. Ces tests verrouillent les
deux proprietes qui font la difference : l'echeance est reellement verifiee, et
la clef distingue les cibles.
"""

from __future__ import annotations

from typing import Any

import pytest

from aiw.approval import gate as gate_module
from aiw.approval.gate import DialogApprovalGate
from aiw.approval.types import KIND_EXCEL, ApprovalRequest
from aiw.config import ApprovalConfig


class Horloge:
    """Horloge monotone pilotee par le test."""

    def __init__(self) -> None:
        self.instant = 1000.0

    def __call__(self) -> float:
        return self.instant

    def avancer(self, secondes: float) -> None:
        self.instant += secondes


@pytest.fixture
def horloge(monkeypatch: pytest.MonkeyPatch) -> Horloge:
    faux = Horloge()
    monkeypatch.setattr(gate_module.time, "monotonic", faux)
    return faux


@pytest.fixture
def dialogue(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Faux dialogue : compte les ouvertures et renvoie une reponse pilotable."""
    etat: dict[str, Any] = {"appels": 0, "reponse": {"ok": True, "approved": True, "scope": "once"}}

    def faux_dialogue(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        etat["appels"] += 1
        etat["dernier_payload"] = payload
        return dict(etat["reponse"])

    monkeypatch.setattr(gate_module, "run_dialog_process", faux_dialogue)
    return etat


def _gate(**kwargs: Any) -> DialogApprovalGate:
    return DialogApprovalGate(ApprovalConfig(**kwargs))


def _demande(cible: str) -> ApprovalRequest:
    return ApprovalRequest(kind=KIND_EXCEL, action=f"Ecrire {cible}", session_key=cible)


async def test_sans_autorisation_memorisee_le_dialogue_revient(dialogue: dict[str, Any]) -> None:
    gate = _gate()
    await gate.request(_demande("/a/classeur.xlsx"))
    await gate.request(_demande("/a/classeur.xlsx"))

    assert dialogue["appels"] == 2


async def test_autorisation_memorisee_evite_le_dialogue(
    dialogue: dict[str, Any], horloge: Horloge
) -> None:
    dialogue["reponse"] = {"ok": True, "approved": True, "scope": "session", "session_minutes": 10}
    gate = _gate()

    premiere = await gate.request(_demande("/a/classeur.xlsx"))
    seconde = await gate.request(_demande("/a/classeur.xlsx"))

    assert dialogue["appels"] == 1
    assert premiere.scope == "session"
    assert seconde.scope == "cached"
    assert seconde.approved


async def test_l_autorisation_expire(dialogue: dict[str, Any], horloge: Horloge) -> None:
    dialogue["reponse"] = {"ok": True, "approved": True, "scope": "session", "session_minutes": 1}
    gate = _gate()

    await gate.request(_demande("/a/classeur.xlsx"))
    horloge.avancer(59)
    await gate.request(_demande("/a/classeur.xlsx"))
    assert dialogue["appels"] == 1, "l'autorisation devrait courir encore"

    horloge.avancer(2)
    await gate.request(_demande("/a/classeur.xlsx"))
    assert dialogue["appels"] == 2, "passe l'echeance, la validation est redemandee"


async def test_l_autorisation_ne_vaut_que_pour_sa_cible(
    dialogue: dict[str, Any], horloge: Horloge
) -> None:
    dialogue["reponse"] = {"ok": True, "approved": True, "scope": "session", "session_minutes": 10}
    gate = _gate()

    await gate.request(_demande("/a/classeur.xlsx"))
    await gate.request(_demande("/a/autre.xlsx"))

    assert dialogue["appels"] == 2, "un autre document exige sa propre validation"


async def test_duree_hors_bornes_ramenee_au_maximum(
    dialogue: dict[str, Any], horloge: Horloge
) -> None:
    dialogue["reponse"] = {"ok": True, "approved": True, "scope": "session", "session_minutes": 999}
    gate = _gate(session_ttl_choices=[1, 5, 10, 20])

    await gate.request(_demande("/a/classeur.xlsx"))
    horloge.avancer(20 * 60 - 1)
    await gate.request(_demande("/a/classeur.xlsx"))
    assert dialogue["appels"] == 1

    horloge.avancer(2)
    await gate.request(_demande("/a/classeur.xlsx"))
    assert dialogue["appels"] == 2, "20 minutes est le plafond, meme si le dialogue en demande 999"


async def test_duree_illisible_retombe_sur_le_defaut(
    dialogue: dict[str, Any], horloge: Horloge
) -> None:
    dialogue["reponse"] = {
        "ok": True,
        "approved": True,
        "scope": "session",
        "session_minutes": "n'importe quoi",
    }
    gate = _gate(session_ttl_minutes=5, session_ttl_choices=[1, 5, 10, 20])

    await gate.request(_demande("/a/classeur.xlsx"))
    horloge.avancer(5 * 60 + 1)
    await gate.request(_demande("/a/classeur.xlsx"))

    assert dialogue["appels"] == 2


async def test_sans_clef_rien_n_est_memorise(dialogue: dict[str, Any], horloge: Horloge) -> None:
    dialogue["reponse"] = {"ok": True, "approved": True, "scope": "session", "session_minutes": 20}
    gate = _gate()
    sans_clef = ApprovalRequest(kind=KIND_EXCEL, action="Action ponctuelle")

    await gate.request(sans_clef)
    await gate.request(sans_clef)

    assert dialogue["appels"] == 2


async def test_un_refus_n_est_jamais_memorise(dialogue: dict[str, Any], horloge: Horloge) -> None:
    dialogue["reponse"] = {"ok": True, "approved": False, "scope": "session", "session_minutes": 20}
    gate = _gate()

    await gate.request(_demande("/a/classeur.xlsx"))
    await gate.request(_demande("/a/classeur.xlsx"))

    assert dialogue["appels"] == 2


async def test_le_dialogue_recoit_les_durees_proposees(dialogue: dict[str, Any]) -> None:
    gate = _gate(session_ttl_minutes=5, session_ttl_choices=[1, 5, 10, 20])
    await gate.request(_demande("/a/classeur.xlsx"))

    payload = dialogue["dernier_payload"]
    assert payload["session_minutes"] == 5
    assert payload["session_choices"] == [1, 5, 10, 20]
    assert payload["allow_session"] is True


async def test_les_entrees_expirees_disparaissent_du_recapitulatif(
    dialogue: dict[str, Any], horloge: Horloge
) -> None:
    dialogue["reponse"] = {"ok": True, "approved": True, "scope": "session", "session_minutes": 1}
    gate = _gate()

    await gate.request(_demande("/a/classeur.xlsx"))
    assert gate.session_entries() == [f"{KIND_EXCEL}:/a/classeur.xlsx"]

    horloge.avancer(61)
    assert gate.session_entries() == []
