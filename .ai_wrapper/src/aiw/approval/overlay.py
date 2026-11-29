"""Session d'actions non validees une a une, supervisee par une fenetre overlay.

Pendant une session, les actions ne sont plus validees une par une : elles sont
**annoncees** dans une fenetre toujours visible, que l'utilisateur peut fermer a
tout instant pour reprendre la main.

L'invariant qui rend cette delegation acceptable : **sans fenetre de
supervision, pas de delegation**. Si l'overlay ne demarre pas, ne repond pas, ou
disparait en cours de route, la session s'arrete et chaque action redevient
soumise a validation. Une delegation qu'on ne voit pas n'est pas une
delegation, c'est un angle mort.

Deux appelants s'en servent, et leurs bornes different :

* `browser_take_control` -- delegation demandee par l'agent, donc courte et
  toujours precedee d'une fenetre de validation (1 a 20 minutes) ;
* l'**autovalidation** (`AIW_AUTOVALIDATION`, voir `gate.py`) -- reglage pose
  par l'utilisateur hors session, qui peut couvrir une journee de travail.
  Aucune fenetre ne la precede puisque personne n'est la pour la valider :
  l'overlay est alors la seule chose qui la rende visible, ce qui rend
  l'invariant ci-dessus encore plus decisif.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

#: Delai laisse a la fenetre pour signaler qu'elle est affichee.
_READY_TIMEOUT = 15.0

BORNE_BASSE_MINUTES = 1
BORNE_HAUTE_MINUTES = 20

#: Libelles par defaut, ceux du controle navigateur delegue. L'autovalidation
#: passe les siens : une fenetre qui annoncerait le navigateur pendant qu'on
#: ecrit un classeur mentirait sur ce qu'elle supervise, et c'est precisement ce
#: qu'elle est censee montrer.
TITRE_NAVIGATEUR = "aiw - controle navigateur"
ENTETE_NAVIGATEUR = "L'agent pilote le navigateur"


class OverlayUnavailable(RuntimeError):
    """La fenetre de supervision n'a pas pu s'afficher : la delegation est refusee."""


def _spawn_overlay(
    minutes: int,
    env: dict[str, str],
    *,
    titre: str = TITRE_NAVIGATEUR,
    entete: str = ENTETE_NAVIGATEUR,
) -> subprocess.Popen:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "aiw.approval.overlay_proc",
            json.dumps({"minutes": minutes, "titre": titre, "entete": entete}),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=env,
        creationflags=creationflags,
    )


class SessionSupervisee:
    """Pilote la fenetre de supervision et porte l'echeance de la delegation.

    `bornes` encadre la duree acceptee. Le defaut est celui du controle
    navigateur ; l'autovalidation passe le sien, plus large, parce qu'elle n'est
    pas demandee par l'agent au fil de l'eau mais posee par l'utilisateur avant
    le demarrage du serveur.

    `spawn` garde volontairement une signature a deux arguments
    `(minutes, env)` : c'est ce qu'injectent les tests, et les libelles sont
    fermes dans la fermeture plutot qu'ajoutes au contrat.
    """

    def __init__(
        self,
        minutes: int,
        *,
        env: dict[str, str] | None = None,
        spawn: Callable[[int, dict[str, str]], Any] | None = None,
        titre: str = TITRE_NAVIGATEUR,
        entete: str = ENTETE_NAVIGATEUR,
        bornes: tuple[int, int] = (BORNE_BASSE_MINUTES, BORNE_HAUTE_MINUTES),
    ) -> None:
        basse, haute = bornes
        self.minutes = max(basse, min(int(minutes), haute))
        self._spawn = spawn or (
            lambda m, e: _spawn_overlay(m, e, titre=titre, entete=entete)
        )
        self._env = env or dict(os.environ)
        self._proc: Any = None
        self._deadline = 0.0
        self._revoked_reason: str | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ cycle de vie

    def start(self) -> None:
        """Affiche la fenetre. Leve `OverlayUnavailable` si elle ne repond pas."""
        try:
            proc = self._spawn(self.minutes, self._env)
        except OSError as exc:
            raise OverlayUnavailable(
                f"Impossible de lancer la fenetre de supervision : {exc}"
            ) from exc

        premiere = _read_json_line(proc, _READY_TIMEOUT)
        if not premiere or not premiere.get("ready"):
            detail = (premiere or {}).get("error", "aucune reponse de la fenetre")
            _terminate(proc)
            raise OverlayUnavailable(f"La fenetre de supervision ne s'est pas affichee : {detail}")

        self._proc = proc
        self._deadline = time.monotonic() + self.minutes * 60
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self) -> None:
        """Ecoute la fenetre : revocation, expiration, ou disparition."""
        proc = self._proc
        try:
            for ligne in proc.stdout:
                ligne = ligne.strip()
                if not ligne.startswith("{"):
                    continue
                try:
                    message = json.loads(ligne)
                except json.JSONDecodeError:
                    continue
                if message.get("revoked"):
                    self._revoke(str(message.get("reason") or "Revoque par l'utilisateur."))
                    return
                if message.get("expired"):
                    self._revoke("Echeance atteinte.")
                    return
        except Exception:  # noqa: BLE001 - le tube peut se fermer brutalement
            pass
        # Sortie de boucle sans message explicite : la fenetre a disparu.
        self._revoke("La fenetre de supervision a disparu.")

    def _revoke(self, reason: str) -> None:
        with self._lock:
            if self._revoked_reason is None:
                self._revoked_reason = reason

    def stop(self, reason: str = "Controle rendu.") -> None:
        self._revoke(reason)
        if self._proc is not None:
            _terminate(self._proc)
            self._proc = None

    # ---------------------------------------------------------------------- etat

    @property
    def active(self) -> bool:
        if self._proc is None or self._revoked_reason is not None:
            return False
        if time.monotonic() >= self._deadline:
            self._revoke("Echeance atteinte.")
            return False
        return True

    @property
    def revoked_reason(self) -> str | None:
        return self._revoked_reason

    @property
    def remaining_seconds(self) -> int:
        return max(0, int(self._deadline - time.monotonic()))

    def status(self) -> dict[str, Any]:
        return {
            "active": self.active,
            "remaining_seconds": self.remaining_seconds,
            "granted_minutes": self.minutes,
            "ended_reason": self._revoked_reason,
        }

    # ------------------------------------------------------------------ annonces

    def announce(self, action: str) -> bool:
        """Affiche une action dans la fenetre.

        Renvoie `False` si l'annonce n'a pas pu etre transmise : l'appelant doit
        alors considerer la session terminee et revenir a la validation par
        action. On ne laisse jamais l'agent agir sans que l'utilisateur voie.
        """
        if not self.active:
            return False
        try:
            self._proc.stdin.write(json.dumps({"action": action}, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()
        except Exception:  # noqa: BLE001 - tube casse = plus de supervision
            self._revoke("La fenetre de supervision ne repond plus.")
            return False
        return True


#: Ancien nom, garde parce qu'il est employe par `browser_tools`, `runtime` et
#: leurs tests. La classe a servi au seul controle navigateur avant que
#: l'autovalidation ne s'appuie sur le meme mecanisme.
BrowserControlSession = SessionSupervisee


def _read_json_line(proc: Any, timeout: float) -> dict[str, Any] | None:
    """Lit une ligne JSON sur la sortie du processus, sans bloquer indefiniment."""
    resultat: dict[str, Any] = {}

    def lire() -> None:
        try:
            ligne = proc.stdout.readline()
            if ligne and ligne.strip().startswith("{"):
                resultat.update(json.loads(ligne))
        except Exception:  # noqa: BLE001
            pass

    fil = threading.Thread(target=lire, daemon=True)
    fil.start()
    fil.join(timeout)
    return resultat or None


def _terminate(proc: Any) -> None:
    with contextlib.suppress(Exception):
        proc.terminate()
