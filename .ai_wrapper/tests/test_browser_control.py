"""Controle navigateur delegue : sans supervision visible, pas de controle.

L'invariant verrouille ici est le seul qui rende la delegation acceptable : si
la fenetre de supervision ne s'affiche pas, ne repond plus, ou disparait, la
session tombe et chaque action redevient soumise a validation.
"""

from __future__ import annotations

import json
import queue
import time
from typing import Any

import pytest

from aiw.approval.overlay import (
    BORNE_HAUTE_MINUTES,
    BrowserControlSession,
    OverlayUnavailable,
)


class FauxTube:
    """Remplace stdin/stdout du processus overlay.

    L'iteration **bloque** quand il n'y a plus rien a lire, comme le ferait le
    tube d'un vrai sous-processus. Sans cela le surveillant conclurait aussitot
    a la disparition de la fenetre.
    """

    def __init__(self, lignes: list[str] | None = None) -> None:
        self.file: queue.Queue = queue.Queue()
        for ligne in lignes or []:
            self.file.put(ligne)
        self.ecrit: list[str] = []
        self.casse = False

    # cote stdout (lecture par le serveur)
    def readline(self) -> str:
        try:
            return self.file.get_nowait()
        except queue.Empty:
            return ""

    def __iter__(self):
        while True:
            ligne = self.file.get()
            if ligne is None:
                return
            yield ligne

    def fermer(self) -> None:
        """Simule la fermeture du tube par le processus."""
        self.file.put(None)

    # cote stdin (ecriture par le serveur)
    def write(self, data: str) -> None:
        if self.casse:
            raise BrokenPipeError("tube ferme")
        self.ecrit.append(data)

    def flush(self) -> None:
        if self.casse:
            raise BrokenPipeError("tube ferme")


class FauxProcessus:
    def __init__(self, sortie: list[str]) -> None:
        self.stdout = FauxTube(sortie)
        self.stdin = FauxTube()
        self.termine = False

    def terminate(self) -> None:
        self.termine = True


def _session(sortie: list[str], minutes: int = 10) -> tuple[BrowserControlSession, FauxProcessus]:
    proc = FauxProcessus(sortie)
    session = BrowserControlSession(minutes, env={}, spawn=lambda _m, _e: proc)
    return session, proc


# ------------------------------------------------------- refus quand rien ne s'affiche


def test_sans_fenetre_le_controle_est_refuse() -> None:
    session, _ = _session([])

    with pytest.raises(OverlayUnavailable):
        session.start()
    assert not session.active


def test_fenetre_en_erreur_le_controle_est_refuse() -> None:
    session, proc = _session([json.dumps({"ready": False, "error": "tkinter absent"}) + "\n"])

    with pytest.raises(OverlayUnavailable, match="tkinter absent"):
        session.start()
    assert proc.termine, "le processus doit etre arrete si la fenetre n'est pas prete"


def test_processus_impossible_a_lancer() -> None:
    def spawn_qui_echoue(_minutes: int, _env: dict[str, str]) -> Any:
        raise OSError("executable introuvable")

    session = BrowserControlSession(5, env={}, spawn=spawn_qui_echoue)
    with pytest.raises(OverlayUnavailable, match="introuvable"):
        session.start()


# --------------------------------------------------------------- session nominale


def test_session_active_apres_handshake() -> None:
    session, _ = _session([json.dumps({"ready": True}) + "\n"])
    session.start()

    assert session.active
    assert session.remaining_seconds > 0
    assert session.status()["granted_minutes"] == 10


def test_les_actions_sont_annoncees() -> None:
    session, proc = _session([json.dumps({"ready": True}) + "\n"])
    session.start()

    assert session.announce("Ouvrir example.org")
    envoye = json.loads(proc.stdin.ecrit[-1])
    assert envoye["action"] == "Ouvrir example.org"


def test_un_tube_casse_termine_la_session() -> None:
    session, proc = _session([json.dumps({"ready": True}) + "\n"])
    session.start()
    proc.stdin.casse = True

    assert not session.announce("Cliquer quelque part")
    assert not session.active
    assert "ne repond plus" in (session.revoked_reason or "")


def test_apres_arret_plus_aucune_annonce() -> None:
    session, _ = _session([json.dumps({"ready": True}) + "\n"])
    session.start()
    session.stop()

    assert not session.active
    assert not session.announce("Action tardive")


def test_revocation_par_la_fenetre() -> None:
    sortie = [
        json.dumps({"ready": True}) + "\n",
        json.dumps({"revoked": True, "reason": "Revoque par l'utilisateur."}) + "\n",
    ]
    session, _ = _session(sortie)
    session.start()

    # Le fil de surveillance consomme la seconde ligne.
    for _ in range(100):
        if not session.active:
            break
        time.sleep(0.01)

    assert not session.active
    assert "utilisateur" in (session.revoked_reason or "")


def test_expiration_par_echeance() -> None:
    session, _ = _session([json.dumps({"ready": True}) + "\n"], minutes=1)
    session.start()
    session._deadline = time.monotonic() - 1  # echeance depassee

    assert not session.active
    assert "Echeance" in (session.revoked_reason or "")


def test_disparition_de_la_fenetre_termine_la_session() -> None:
    session, proc = _session([json.dumps({"ready": True}) + "\n"])
    session.start()
    assert session.active

    proc.stdout.fermer()  # la fenetre meurt sans rien dire
    for _ in range(100):
        if not session.active:
            break
        time.sleep(0.01)

    assert not session.active
    assert "disparu" in (session.revoked_reason or "")


def test_duree_bornee_a_vingt_minutes() -> None:
    session, _ = _session([json.dumps({"ready": True}) + "\n"], minutes=999)
    assert session.minutes == BORNE_HAUTE_MINUTES


def test_duree_bornee_en_bas() -> None:
    session, _ = _session([json.dumps({"ready": True}) + "\n"], minutes=0)
    assert session.minutes == 1
