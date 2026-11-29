"""Une panne d'affichage n'est pas un refus de l'utilisateur.

Constate le 2026-09-25 : un client MCP (Mistral Vibe) lancait le serveur sans
`DISPLAY` ni `WAYLAND_DISPLAY`. `tk` echouait proprement, puis `zenity`
s'arretait en ~100 ms avec un code non nul -- lu comme un clic sur
« Refuser ». Dix-neuf « refus de l'utilisateur » ont ete inscrits au journal
sans qu'aucune fenetre n'apparaisse, et l'agent a recu la consigne de ne pas
contourner une decision qui n'avait jamais ete prise.

Ces tests verrouillent trois choses :

* **dialog_proc** -- seule une fenetre reellement affichee produit un refus ;
  une panne rend le dos d'ane indisponible ;
* **gate** -- quand plus aucun dos d'ane ne s'affiche, l'action est refusee
  sous `approval_unavailable`, et le journal ecrit `unavailable`, pas
  `denied` ;
* **affichage** -- le serveur retrouve l'ecran qu'on ne lui a pas transmis, a
  partir de ce qui existe, et ne choisit jamais entre deux candidats.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from aiw.approval import dialog_proc
from aiw.approval import gate as gate_module
from aiw.approval.affichage import retrouver_affichage
from aiw.approval.gate import DialogApprovalGate
from aiw.approval.types import KIND_EXCEL, ApprovalRequest
from aiw.audit import AuditLog
from aiw.config import ApprovalConfig
from aiw.errors import ApprovalDenied, ApprovalExpired, ApprovalUnavailable

posix = pytest.mark.skipif(sys.platform == "win32", reason="sockets Unix et uid : POSIX")


# ================================================================ dialog_proc


@pytest.fixture
def faux_zenity(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """`zenity` present, un ecran declare, et une reponse pilotable."""
    etat: dict[str, Any] = {"appels": 0, "code": 0, "stdout": "", "stderr": ""}

    def faux_run(args: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        etat["appels"] += 1
        return subprocess.CompletedProcess(args, etat["code"], etat["stdout"], etat["stderr"])

    monkeypatch.setattr(dialog_proc.shutil, "which", lambda nom: f"/usr/bin/{nom}")
    monkeypatch.setattr(dialog_proc.subprocess, "run", faux_run)
    monkeypatch.setenv("DISPLAY", ":0")
    return etat


def _demander(backend: str) -> dict[str, Any]:
    return dialog_proc.run({"kind": "excel", "action": "Ecrire", "backend": backend})


@pytest.mark.parametrize("backend", ["zenity", "kdialog"])
def test_un_clic_sur_refuser_reste_un_refus(faux_zenity, backend) -> None:
    faux_zenity["code"] = 1
    reponse = _demander(backend)
    assert reponse["ok"] is True
    assert reponse["approved"] is False


def test_un_clic_sur_approuver_reste_une_approbation(faux_zenity) -> None:
    assert _demander("zenity")["approved"] is True


def test_zenity_sans_ecran_n_est_pas_un_refus(faux_zenity) -> None:
    """Le cas constate : code 1, comme « Refuser », mais GTK dit pourquoi."""
    faux_zenity["code"] = 1
    faux_zenity["stderr"] = "(zenity:4242): Gtk-WARNING **: cannot open display: "
    reponse = _demander("zenity")
    assert reponse["ok"] is False
    assert reponse["error"] == "no_backend"
    assert "joindre l'ecran" in reponse["message"]


def test_un_avertissement_gtk_ordinaire_n_empeche_pas_un_vrai_refus(faux_zenity) -> None:
    faux_zenity["code"] = 1
    faux_zenity["stderr"] = "Gtk-Message: GtkDialog mapped without a transient parent."
    reponse = _demander("zenity")
    assert reponse["ok"] is True and reponse["approved"] is False


@pytest.mark.parametrize(("backend", "code"), [("zenity", 255), ("zenity", -1), ("kdialog", -6)])
def test_un_code_inattendu_est_une_panne(faux_zenity, backend, code) -> None:
    faux_zenity["code"] = code
    reponse = _demander(backend)
    assert reponse["ok"] is False
    assert f"code {code}" in reponse["message"]


@pytest.mark.parametrize("backend", ["zenity", "kdialog"])
def test_sans_ecran_le_dialogue_n_est_meme_pas_lance(
    faux_zenity, monkeypatch: pytest.MonkeyPatch, backend
) -> None:
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    reponse = _demander(backend)
    assert reponse["ok"] is False
    assert "ni DISPLAY ni WAYLAND_DISPLAY" in reponse["message"]
    assert faux_zenity["appels"] == 0


@pytest.mark.parametrize("mode", ["folder", "secret"])
def test_les_autres_fenetres_suivent_la_meme_regle(faux_zenity, mode) -> None:
    faux_zenity["code"] = 1
    faux_zenity["stderr"] = "qt.qpa.xcb: could not connect to display"
    for backend in ("zenity", "kdialog"):
        reponse = dialog_proc.run({"mode": mode, "backend": backend})
        assert reponse["ok"] is False, (mode, backend)


def test_la_chaine_passe_au_dos_d_ane_suivant(faux_zenity, monkeypatch) -> None:
    """zenity en panne, kdialog affiche : c'est kdialog qui repond."""

    def faux_run(args: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        if args[0].endswith("zenity"):
            return subprocess.CompletedProcess(args, 1, "", "cannot open display")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(dialog_proc.subprocess, "run", faux_run)
    monkeypatch.setattr(dialog_proc, "backend_chain", lambda _b: ["zenity", "kdialog"])
    reponse = _demander("auto")
    assert reponse["backend"] == "kdialog"
    assert reponse["approved"] is True


# ================================================================ gate


async def test_le_journal_n_attribue_pas_la_panne_a_l_utilisateur(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        gate_module,
        "run_dialog_process",
        lambda payload, timeout: {
            "ok": False,
            "error": "no_backend",
            "message": "Aucun dialogue affichable. zenity : aucun affichage",
        },
    )
    journal = AuditLog(tmp_path / "audit.jsonl")
    gate = DialogApprovalGate(ApprovalConfig(), journal)
    with pytest.raises(ApprovalUnavailable, match="sans que l'utilisateur ait rien vu"):
        await gate.require(ApprovalRequest(kind=KIND_EXCEL, action="Ecrire a.xlsx"))
    evenement = journal.tail(1)[0]
    assert evenement["status"] == "unavailable"
    assert evenement["decision"]["backend"] == "no_backend"


@pytest.mark.parametrize(
    "reponse",
    [
        # Le compte a rebours du dialogue Tk : un refus ordinaire, marque.
        {"ok": True, "backend": "tk", "approved": False, "expire": True,
         "reason": "Delai depasse sans reponse : refus automatique."},
        # Le filet du processus parent : le dialogue n'a rien rendu a temps.
        {"ok": False, "error": "timeout", "message": "Le dialogue n'a pas repondu a temps."},
    ],
    ids=["compte_a_rebours", "filet_du_parent"],
)
async def test_une_expiration_n_est_pas_un_refus(
    reponse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Refusee dans les deux cas, mais ni l'erreur ni le journal ne disent que
    l'utilisateur a refuse : il n'a rien decide."""
    monkeypatch.setattr(gate_module, "run_dialog_process", lambda payload, timeout: reponse)
    journal = AuditLog(tmp_path / "audit.jsonl")
    gate = DialogApprovalGate(ApprovalConfig(), journal)
    with pytest.raises(ApprovalExpired, match="ce n'est pas un refus") as refus:
        await gate.require(ApprovalRequest(kind=KIND_EXCEL, action="Ecrire a.xlsx"))
    assert refus.value.code == "approval_expired"
    # Sous-classe : tout ce qui rattrape un refus rattrape aussi l'expiration.
    assert isinstance(refus.value, ApprovalDenied)
    assert journal.tail(1)[0]["status"] == "expired"


async def test_au_portail_un_clic_sur_refuser_reste_un_refus(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        gate_module,
        "run_dialog_process",
        lambda payload, timeout: {
            "ok": True, "backend": "tk", "approved": False, "expire": False,
            "reason": "Refuse par l'utilisateur.",
        },
    )
    journal = AuditLog(tmp_path / "audit.jsonl")
    gate = DialogApprovalGate(ApprovalConfig(), journal)
    with pytest.raises(ApprovalDenied) as refus:
        await gate.require(ApprovalRequest(kind=KIND_EXCEL, action="Ecrire a.xlsx"))
    assert not isinstance(refus.value, ApprovalExpired)
    assert journal.tail(1)[0]["status"] == "denied"


# ================================================================ affichage


def _socket(chemin: Path) -> socket.socket:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(str(chemin))
    return s


@pytest.fixture
def session(tmp_path: Path):
    """Une arborescence `/run/user/<uid>` et `/tmp/.X11-unix` de test.

    Les chemins de socket Unix sont limites a ~100 octets : on reste court.
    """
    racine = Path(os.environ.get("TMPDIR", "/tmp")) / f"aiw-ecran-{os.getpid()}"
    racine.mkdir(exist_ok=True)
    uid = os.getuid()
    runtime = racine / "run" / str(uid)
    x11 = racine / "x11"
    runtime.mkdir(parents=True, exist_ok=True)
    x11.mkdir(exist_ok=True)
    ouverts: list[socket.socket] = []
    yield {
        "racine_runtime": racine / "run",
        "runtime": runtime,
        "x11": x11,
        "uid": uid,
        "domicile": tmp_path,
        "socket": lambda chemin: ouverts.append(_socket(chemin)),
    }
    for s in ouverts:
        s.close()
    import shutil

    shutil.rmtree(racine, ignore_errors=True)


def _retrouver(session, env: dict[str, str] | None = None, **kw: Any):
    return retrouver_affichage(
        env or {},
        plateforme="linux",
        uid=session["uid"],
        racine_runtime=session["racine_runtime"],
        dossier_x11=session["x11"],
        domicile=session["domicile"],
        **kw,
    )


@posix
def test_une_session_wayland_et_xwayland_est_retrouvee(session) -> None:
    session["socket"](session["runtime"] / "wayland-0")
    (session["runtime"] / "wayland-0.lock").write_text("")
    session["socket"](session["x11"] / "X0")
    autorisation = session["runtime"] / ".mutter-Xwaylandauth.QAS3V3"
    autorisation.write_text("")
    resultat = _retrouver(session)
    assert resultat.ajouts == {
        "XDG_RUNTIME_DIR": str(session["runtime"]),
        "WAYLAND_DISPLAY": "wayland-0",
        "DISPLAY": ":0",
        "XAUTHORITY": str(autorisation),
    }


@posix
def test_rien_n_est_remplace_quand_le_client_a_transmis_l_ecran(session) -> None:
    session["socket"](session["runtime"] / "wayland-0")
    assert _retrouver(session, {"DISPLAY": ":1"}).ajouts == {}
    assert _retrouver(session, {"WAYLAND_DISPLAY": "wayland-1"}).ajouts == {}


@posix
def test_deux_sessions_wayland_ne_sont_pas_departagees(session) -> None:
    session["socket"](session["runtime"] / "wayland-0")
    session["socket"](session["runtime"] / "wayland-1")
    resultat = _retrouver(session)
    assert resultat.ajouts == {}
    assert any("plusieurs sessions Wayland" in n for n in resultat.notes)


@posix
def test_un_fichier_ordinaire_n_est_pas_une_socket(session) -> None:
    (session["runtime"] / "wayland-0").write_text("")
    (session["x11"] / "X0").write_text("")
    resultat = _retrouver(session)
    assert resultat.ajouts == {}
    assert "aucune session graphique" in resultat.notes[-1]


@posix
def test_la_socket_d_un_autre_utilisateur_est_ignoree(session) -> None:
    session["socket"](session["x11"] / "X0")
    resultat = retrouver_affichage(
        {},
        plateforme="linux",
        uid=session["uid"] + 1,
        racine_runtime=session["racine_runtime"],
        dossier_x11=session["x11"],
        domicile=session["domicile"],
    )
    assert resultat.ajouts == {}


@posix
def test_xauthority_classique_en_repli(session) -> None:
    session["socket"](session["x11"] / "X1")
    (session["domicile"] / ".Xauthority").write_text("")
    resultat = _retrouver(session)
    assert resultat.ajouts["DISPLAY"] == ":1"
    assert resultat.ajouts["XAUTHORITY"] == str(session["domicile"] / ".Xauthority")


def test_hors_linux_rien_n_est_fait() -> None:
    assert retrouver_affichage({}, plateforme="win32").ajouts == {}
    assert retrouver_affichage({}, plateforme="darwin").ajouts == {}


def test_le_serveur_complete_l_environnement_au_demarrage() -> None:
    import inspect

    from aiw import server

    source = inspect.getsource(server.run)
    assert source.index("completer_affichage()") < source.index("Runtime()")
