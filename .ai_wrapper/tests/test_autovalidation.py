"""L'autovalidation : `AIW_AUTOVALIDATION` et ce qu'elle ne couvre pas.

Ce reglage est le seul de la passerelle dont l'effet soit de faire **disparaitre**
les fenetres. Il merite donc des tests qui portent moins sur ce qu'il autorise
que sur ce qu'il refuse d'autoriser :

* il ne s'active pas par accident -- aucune valeur floue ne le declenche ;
* il ne survit pas a l'absence de fenetre de supervision ;
* il ne couvre ni le navigateur ni la transcription PDF ;
* et quand il ne s'applique pas, le repli est la validation normale, jamais
  l'acceptation silencieuse.

Le portail est exerce par ses methodes publiques, avec un faux overlay et un
faux dialogue : monter un vrai `tk` dans une suite de tests le rendrait
dependant d'un serveur graphique.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from aiw.approval.gate import (
    AUTOVALIDATION_ENV,
    DialogApprovalGate,
    lire_autovalidation,
)
from aiw.approval.overlay import OverlayUnavailable
from aiw.approval.types import (
    KIND_BROWSER,
    KIND_EXCEL,
    KIND_PDF,
    ApprovalRequest,
)
from aiw.config import ApprovalConfig


class FausseSupervision:
    """Overlay de test : ne dessine rien, retient ce qu'on lui annonce."""

    def __init__(self, *, active: bool = True, accepte: bool = True) -> None:
        self._active = active
        self._accepte = accepte
        self.annonces: list[str] = []
        self.revoked_reason: str | None = None if active else "Fenetre fermee."
        self.remaining_seconds = 600

    @property
    def active(self) -> bool:
        return self._active

    def announce(self, action: str) -> bool:
        if not self._accepte:
            self.revoked_reason = "La fenetre de supervision ne repond plus."
            return False
        self.annonces.append(action)
        return True

    def status(self) -> dict[str, Any]:
        return {"active": self._active, "remaining_seconds": self.remaining_seconds}


def _portail(
    minutes: str | None,
    *,
    supervision: Any = None,
    echec_overlay: str | None = None,
    plafond: int = 480,
) -> DialogApprovalGate:
    """Un portail dont l'environnement et l'overlay sont maitrises."""
    cfg = ApprovalConfig(autovalidation_max_minutes=plafond)
    env = {AUTOVALIDATION_ENV: minutes} if minutes is not None else {}
    portail = DialogApprovalGate(cfg)
    portail.auto = lire_autovalidation(cfg, env)

    def ouvrir() -> Any:
        if echec_overlay is not None:
            raise OverlayUnavailable(echec_overlay)
        return supervision if supervision is not None else FausseSupervision()

    portail._ouvrir_supervision = ouvrir  # type: ignore[method-assign]
    return portail


def _demande(kind: str = KIND_EXCEL, *, autovalidable: bool = True) -> ApprovalRequest:
    return ApprovalRequest(
        kind=kind, action="ecrire 12 cellules", autovalidable=autovalidable
    )


def _decider(portail: DialogApprovalGate, req: ApprovalRequest) -> Any:
    return asyncio.run(portail.request(req))


# --------------------------------------------------------- lecture de la variable


@pytest.mark.parametrize("valeur", [None, "", "   ", "0", "-5"])
def test_l_autovalidation_est_inactive_par_defaut(valeur: str | None) -> None:
    """Le defaut, et tout ce qui en est proche, laisse la validation en place.

    C'est la propriete la plus importante du lot : il ne doit exister aucune
    valeur qui l'active a moitie ou par megarde.
    """
    cfg = ApprovalConfig()
    env = {AUTOVALIDATION_ENV: valeur} if valeur is not None else {}
    assert lire_autovalidation(cfg, env).active is False


def test_une_valeur_illisible_est_inactive_et_le_dit() -> None:
    """Une variable mal ecrite ne doit pas etre un silence.

    Sans message, l'utilisateur croirait l'avoir activee et attribuerait les
    fenetres restantes a une panne.
    """
    reglage = lire_autovalidation(ApprovalConfig(), {AUTOVALIDATION_ENV: "oui"})
    assert reglage.active is False
    assert reglage.probleme is not None
    assert "nombre de minutes" in reglage.probleme


def test_une_duree_est_retenue_telle_quelle() -> None:
    reglage = lire_autovalidation(ApprovalConfig(), {AUTOVALIDATION_ENV: "60"})
    assert (reglage.active, reglage.minutes, reglage.probleme) == (True, 60, None)


def test_une_duree_excessive_est_ramenee_au_plafond() -> None:
    """Un blanc-seing sans fin n'est plus une delegation."""
    cfg = ApprovalConfig(autovalidation_max_minutes=120)
    reglage = lire_autovalidation(cfg, {AUTOVALIDATION_ENV: "99999"})
    assert reglage.minutes == 120
    assert reglage.probleme is not None
    assert "plafond" in reglage.probleme


# ------------------------------------------------------------- ce qu'elle couvre


def test_un_geste_ordinaire_est_autovalide_et_annonce() -> None:
    """Le cas nominal -- et le fait que l'action apparaisse dans la fenetre.

    L'annonce n'est pas un ornement : c'est la seule chose qui reste visible
    quand plus aucune fenetre de validation ne s'ouvre.
    """
    supervision = FausseSupervision()
    portail = _portail("60", supervision=supervision)

    decision = _decider(portail, _demande())

    assert decision.approved is True
    assert decision.scope == "auto"
    assert decision.backend == "autovalidation"
    assert supervision.annonces == ["excel : ecrire 12 cellules"]


def test_l_etat_est_lisible_par_workspace_status() -> None:
    """Un regime ou plus rien ne s'affiche doit au moins se lire quelque part."""
    portail = _portail("60")
    _decider(portail, _demande())

    etat = portail.autovalidation_status()
    assert etat["reglage_lu"] is True
    assert etat["en_vigueur"] is True
    assert etat["minutes"] == 60
    assert etat["variable"] == AUTOVALIDATION_ENV
    assert any("pdf_transcribe" in ligne for ligne in etat["jamais_couvert"])


def test_apres_revocation_le_statut_ne_dit_plus_en_vigueur(monkeypatch: Any) -> None:
    """Le piege que ce champ existe pour eviter, et qui s'est produit en vrai.

    Le reglage reste lu -- la variable est toujours dans l'environnement -- mais
    l'autovalidation ne s'applique plus. Un statut qui rendrait `actif: true`
    dans cet etat dirait exactement le contraire de la verite, et c'est la
    seule ligne que quelqu'un lira pour le savoir.
    """
    monkeypatch.setattr(
        "aiw.approval.gate.run_dialog_process",
        lambda _p, _t: {"ok": True, "approved": True, "scope": "once", "backend": "faux"},
    )
    portail = _portail("60", supervision=FausseSupervision(accepte=False))
    _decider(portail, _demande())

    etat = portail.autovalidation_status()
    assert etat["reglage_lu"] is True
    assert etat["en_vigueur"] is False
    assert etat["terminee"] is not None


# ---------------------------------------------------------- ce qu'elle ne couvre pas


def test_le_navigateur_reste_valide_action_par_action(monkeypatch: Any) -> None:
    """Le navigateur a deja sa delegation, bornee et demandee au cas par cas.

    La doubler par un reglage pose le matin ferait disparaitre le seul endroit
    ou l'utilisateur lit le `label` avant de decider.
    """
    vues: list[dict[str, Any]] = []

    def faux_dialogue(payload: dict[str, Any], _timeout: float) -> dict[str, Any]:
        vues.append(payload)
        return {"ok": True, "approved": True, "scope": "once", "backend": "faux"}

    monkeypatch.setattr("aiw.approval.gate.run_dialog_process", faux_dialogue)
    supervision = FausseSupervision()
    portail = _portail("60", supervision=supervision)

    decision = _decider(portail, _demande(KIND_BROWSER))

    assert decision.scope != "auto"
    assert vues, "le navigateur doit passer par la fenetre de validation"
    assert supervision.annonces == []


def test_la_transcription_pdf_reste_validee(monkeypatch: Any) -> None:
    """Le seul outil qui fasse sortir un document de la machine, facture a la page.

    L'exclusion passe par `autovalidable` et non par la famille : l'ecriture
    locale d'une transcription est une ecriture comme une autre.
    """
    vues: list[dict[str, Any]] = []

    def faux_dialogue(payload: dict[str, Any], _timeout: float) -> dict[str, Any]:
        vues.append(payload)
        return {"ok": True, "approved": True, "scope": "once", "backend": "faux"}

    monkeypatch.setattr("aiw.approval.gate.run_dialog_process", faux_dialogue)
    portail = _portail("60")

    decision = _decider(portail, _demande(KIND_PDF, autovalidable=False))

    assert decision.scope != "auto"
    assert vues, "la transcription doit passer par la fenetre de validation"


def test_l_ecriture_locale_d_une_transcription_reste_autovalidee() -> None:
    """L'autre moitie de la distinction, qui merite son test.

    Exclure toute la famille `pdf` serait plus simple et plus faux : deposer un
    fichier chez l'utilisateur ne fait rien sortir de sa machine.
    """
    portail = _portail("60")
    assert _decider(portail, _demande(KIND_PDF)).scope == "auto"


# ------------------------------------------------------- sans supervision, rien


def test_sans_fenetre_de_supervision_il_n_y_a_pas_d_autovalidation(
    monkeypatch: Any,
) -> None:
    """L'invariant qui rend le regime acceptable.

    Rien ne precede l'autovalidation -- aucune fenetre ou l'utilisateur l'aurait
    accordee : l'overlay est la seule chose qui la rende visible. Sans lui, le
    repli est la validation normale, jamais l'acceptation.
    """
    vues: list[dict[str, Any]] = []

    def faux_dialogue(payload: dict[str, Any], _timeout: float) -> dict[str, Any]:
        vues.append(payload)
        return {"ok": True, "approved": True, "scope": "once", "backend": "faux"}

    monkeypatch.setattr("aiw.approval.gate.run_dialog_process", faux_dialogue)
    portail = _portail("60", echec_overlay="tkinter absent")

    decision = _decider(portail, _demande())

    assert decision.scope != "auto"
    assert vues, "sans overlay, la fenetre de validation reprend la main"
    assert portail.auto_terminee is not None
    assert "tkinter" in portail.auto_terminee


def test_une_supervision_revoquee_rend_la_main(monkeypatch: Any) -> None:
    """L'utilisateur ferme la fenetre : la validation revient, et ne repart pas.

    On verifie aussi qu'on ne retente pas d'ouvrir l'overlay a l'appel suivant --
    faire clignoter une fenetre a chaque action serait pire que la validation.
    """
    appels = {"dialogues": 0}

    def faux_dialogue(_payload: dict[str, Any], _timeout: float) -> dict[str, Any]:
        appels["dialogues"] += 1
        return {"ok": True, "approved": True, "scope": "once", "backend": "faux"}

    monkeypatch.setattr("aiw.approval.gate.run_dialog_process", faux_dialogue)
    supervision = FausseSupervision(accepte=False)
    portail = _portail("60", supervision=supervision)

    premiere = _decider(portail, _demande())
    seconde = _decider(portail, _demande())

    assert premiere.scope != "auto"
    assert seconde.scope != "auto"
    assert appels["dialogues"] == 2
    assert portail.auto_terminee is not None


def test_sans_variable_aucune_fenetre_de_supervision_n_est_ouverte() -> None:
    """Le cas de tous les jours : le mecanisme doit rester entierement dormant."""
    portail = _portail(None, echec_overlay="l'overlay ne doit pas etre sollicite")

    reglage = portail.autovalidation_status()
    assert reglage["reglage_lu"] is False
    assert reglage["en_vigueur"] is False
    assert reglage["supervision"] is None
