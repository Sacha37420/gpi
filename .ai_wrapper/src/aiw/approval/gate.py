"""Portail de validation : cote serveur.

Le dialogue est affiche par un **processus separe**
(`python -m aiw.approval.dialog_proc`), pour deux raisons :

* le serveur MCP parle le protocole sur son `stdout` ; une bibliotheque
  graphique qui y ecrirait le moindre avertissement corromprait la session ;
* Tk exige le thread principal, que la boucle asyncio du serveur occupe deja.

Le sous-processus est aussi la garantie de temporisation : s'il ne repond pas,
le parent le tue et **refuse** l'action.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from ..audit import AuditLog
from ..config import ApprovalConfig
from ..errors import ApprovalDenied, ApprovalExpired, ApprovalUnavailable
from .overlay import OverlayUnavailable, SessionSupervisee
from .types import KIND_BROWSER, ApprovalDecision, ApprovalRequest

#: Marge accordee au sous-processus au-dela de son propre compte a rebours.
_GRACE_SECONDS = 20

#: Variable d'environnement qui active l'autovalidation, en minutes.
#:
#: **Elle se lit dans l'environnement du processus, jamais dans un fichier du
#: dossier de travail.** La difference n'est pas cosmetique : un `.env` du
#: dossier autorise reste ecrivable par `workspace_write_text` et par un script
#: lance via `command_run`, donc un reglage lu la serait un reglage que l'agent
#: peut se donner a lui-meme -- exactement ce que `Config.validate()` refuse
#: deja en interdisant que le fichier de configuration vive sous la racine de
#: travail. L'environnement du processus parent, lui, n'est atteignable par
#: aucun outil de la passerelle.
#:
#: L'utilisateur qui veut l'ecrire dans son `.env` le peut : c'est a son
#: lanceur (direnv, l'IDE, le shell) de charger ce fichier avant de demarrer le
#: serveur. La passerelle ne l'ouvre pas.
AUTOVALIDATION_ENV = "AIW_AUTOVALIDATION"

#: Familles que l'autovalidation ne couvre jamais, meme active.
#:
#: Le navigateur a deja sa propre delegation, `browser_take_control`, qui est
#: bornee, annoncee et demandee au cas par cas. Le doubler par un reglage pose
#: le matin ferait disparaitre le seul geste ou l'utilisateur voit ce que
#: l'agent s'apprete a faire d'une page -- et ou il lit le `label` avant de
#: decider.
#:
#: La transcription PDF est exclue autrement, par `ApprovalRequest.autovalidable`
#: plutot que par sa famille : `pdf_transcription_write` depose un fichier chez
#: l'utilisateur comme n'importe quelle ecriture et n'a aucune raison d'echapper
#: a l'autovalidation, alors que `pdf_transcribe` fait sortir un document de la
#: machine et le facture a la page.
KINDS_TOUJOURS_VALIDES = frozenset({KIND_BROWSER})


@dataclass(frozen=True)
class Autovalidation:
    """Ce que l'environnement demande, et ce que la passerelle en retient.

    `minutes` a 0 signifie inactive -- c'est le cas par defaut, et le cas de
    toute valeur illisible. `probleme` porte alors de quoi le dire a
    l'utilisateur : une variable mal ecrite qui ne produirait aucun effet et
    aucun message serait pire qu'une variable absente, puisqu'il croirait
    l'avoir activee.
    """

    demande: str = ""
    minutes: int = 0
    probleme: str | None = None

    @property
    def active(self) -> bool:
        return self.minutes > 0

    def to_dict(self) -> dict[str, Any]:
        # `reglage_lu` et non `active` : ce booleen ne dit que ce que
        # l'environnement demande. Savoir si l'autovalidation s'applique
        # *maintenant* demande en plus de regarder la supervision, et c'est
        # `autovalidation_status` qui compose les deux sous le nom `en_vigueur`.
        # Les nommer tous les deux `active` a deja produit un statut qui
        # affichait `active: true` a cote de `terminee: revoque`.
        return {
            "variable": AUTOVALIDATION_ENV,
            "demande": self.demande or None,
            "minutes": self.minutes,
            "reglage_lu": self.active,
            "probleme": self.probleme,
        }


def lire_autovalidation(
    cfg: ApprovalConfig, env: Mapping[str, str] | None = None
) -> Autovalidation:
    """Lit `AIW_AUTOVALIDATION` dans l'environnement et la ramene dans ses bornes.

    Absente, vide, nulle ou illisible : inactive. C'est le sens du defaut, et il
    n'y a pas de valeur qui active l'autovalidation par accident -- il faut un
    nombre de minutes positif, ecrit expres.
    """
    source = os.environ if env is None else env
    demande = (source.get(AUTOVALIDATION_ENV) or "").strip()
    if not demande:
        return Autovalidation()

    try:
        minutes = int(demande)
    except ValueError:
        return Autovalidation(
            demande,
            0,
            f"{AUTOVALIDATION_ENV}={demande!r} n'est pas un nombre de minutes : "
            "l'autovalidation reste inactive et chaque action est validee "
            "normalement. Attendu par exemple 60 pour une heure.",
        )

    if minutes <= 0:
        return Autovalidation(demande, 0)

    plafond = max(1, int(cfg.autovalidation_max_minutes))
    if minutes > plafond:
        return Autovalidation(
            demande,
            plafond,
            f"{AUTOVALIDATION_ENV}={minutes} depasse le plafond de {plafond} minutes "
            "(approval.autovalidation_max_minutes) : ramene a ce plafond.",
        )
    return Autovalidation(demande, minutes)


class ApprovalGate(Protocol):
    async def request(self, req: ApprovalRequest) -> ApprovalDecision: ...

    async def require(self, req: ApprovalRequest) -> ApprovalDecision: ...


class _BaseGate:
    async def require(self, req: ApprovalRequest) -> ApprovalDecision:
        """Comme `request`, mais leve `ApprovalDenied` si l'utilisateur refuse.

        Une expiration leve `ApprovalExpired`, sous-classe de `ApprovalDenied` :
        l'action est refusee dans les deux cas, mais seul le clic est une
        decision de l'utilisateur.
        """
        decision = await self.request(req)  # type: ignore[attr-defined]
        if not decision.approved and decision.expire:
            raise ApprovalExpired(
                f"Aucune reponse dans le delai : {req.action}. La fenetre s'est "
                "affichee, personne n'a repondu -- ce n'est pas un refus de "
                "l'utilisateur."
            )
        if not decision.approved:
            raise ApprovalDenied(
                f"Action refusee par l'utilisateur : {req.action}"
                + (f" ({decision.reason})" if decision.reason else "")
            )
        return decision


def _dialog_env() -> dict[str, str]:
    """Environnement du sous-processus de dialogue.

    On transmet l'environnement complet : le dialogue a besoin de `DISPLAY`,
    `WAYLAND_DISPLAY`, du profil utilisateur, du theme... Ce processus n'execute
    rien pour le compte de l'agent, il ne fait qu'afficher et lire un clic.
    """
    env = dict(os.environ)
    package_parent = str(Path(__file__).resolve().parents[2])
    existing = env.get("PYTHONPATH", "")
    if package_parent not in existing.split(os.pathsep):
        env["PYTHONPATH"] = (
            package_parent + (os.pathsep + existing if existing else "")
        )
    # Defense en profondeur : meme si `dialog_proc.main()` omettait son propre
    # `reconfigure`, ceci force sa stdin/stdout en UTF-8 -- coherent avec le
    # `encoding="utf-8"` impose cote lecture dans `run_dialog_process`. Sans
    # cela, un dossier accentue choisi dans le selecteur revient corrompu sur
    # un Windows dont la locale par defaut n'est pas l'UTF-8.
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run_dialog_process(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    """Lance le dialogue et renvoie sa reponse JSON. Synchrone."""
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "aiw.approval.dialog_proc"],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_dialog_env(),
            creationflags=creationflags,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout", "message": "Le dialogue n'a pas repondu a temps."}
    except OSError as exc:
        return {"ok": False, "error": "spawn_failed", "message": str(exc)}

    for line in reversed((proc.stdout or "").splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    return {
        "ok": False,
        "error": "no_response",
        "message": (proc.stderr or "").strip()[-800:] or "Le dialogue n'a rien renvoye.",
    }


class DialogApprovalGate(_BaseGate):
    """Portail par defaut : boite de dialogue native, refus par defaut."""

    def __init__(self, cfg: ApprovalConfig, audit: AuditLog | None = None) -> None:
        self.cfg = cfg
        self.audit = audit
        #: Autorisations memorisees : clef -> instant d'expiration (monotone).
        #: On stocke l'echeance, pas l'instant d'octroi : une delegation qui
        #: n'expire pas n'est plus une delegation, c'est un blanc-seing.
        self._session: dict[str, float] = {}
        #: Reglage lu une fois, au demarrage du serveur. Le relire a chaque appel
        #: ne servirait a rien : l'environnement d'un processus ne change pas
        #: sous lui, et le lire une fois rend l'etat previsible.
        self.auto = lire_autovalidation(cfg)
        #: Ouverte paresseusement, a la premiere demande reellement couverte :
        #: un serveur demarre sans qu'aucun outil sensible ne soit appele ne doit
        #: pas afficher de fenetre.
        self._auto_session: SessionSupervisee | None = None
        #: Pourquoi l'autovalidation ne s'applique plus. Une fois renseigne, on
        #: ne retente pas : faire clignoter une tentative de fenetre a chaque
        #: action serait pire que la validation normale.
        self.auto_terminee: str | None = None

    def session_entries(self) -> list[str]:
        self._purge_expired()
        return sorted(self._session)

    def _purge_expired(self) -> None:
        now = time.monotonic()
        for key in [k for k, deadline in self._session.items() if deadline <= now]:
            del self._session[key]

    def _ttl_seconds(self, minutes: Any) -> float:
        """Duree demandee, ramenee dans les bornes proposees."""
        try:
            asked = int(minutes)
        except (TypeError, ValueError):
            asked = self.cfg.session_ttl_minutes
        choices = self.cfg.session_ttl_choices or [self.cfg.session_ttl_minutes]
        borne_basse, borne_haute = min(choices), max(choices)
        return max(borne_basse, min(asked, borne_haute)) * 60.0

    # -------------------------------------------------------------- autovalidation

    def autovalidation_status(self) -> dict[str, Any]:
        """Etat rendu par `workspace_status`.

        Un regime ou plus rien ne s'affiche doit au moins se lire quelque part :
        c'est ici, et c'est la seule facon pour l'agent de dire a l'utilisateur
        ce qui est en vigueur.
        """
        etat = self.auto.to_dict()
        etat["terminee"] = self.auto_terminee
        # La seule ligne a lire pour repondre a « est-ce que ca autovalide ? ».
        # Elle est fausse dans le sens sur : une fois la supervision revoquee,
        # elle retombe a faux et n'y revient pas, comme le portail lui-meme.
        etat["en_vigueur"] = self.auto.active and self.auto_terminee is None
        etat["supervision"] = (
            self._auto_session.status() if self._auto_session is not None else None
        )
        etat["jamais_couvert"] = [
            "navigateur (toutes les actions -- voir browser_take_control)",
            "pdf_transcribe (le document sort de la machine, facture a la page)",
        ]
        return etat

    def _ouvrir_supervision(self) -> SessionSupervisee:
        session = SessionSupervisee(
            self.auto.minutes,
            titre="aiw - autovalidation",
            entete="Autovalidation : l'agent agit sans validation",
            bornes=(1, max(1, int(self.cfg.autovalidation_max_minutes))),
        )
        session.start()
        return session

    async def _decision_auto(self, req: ApprovalRequest) -> ApprovalDecision | None:
        """Decision rendue par l'autovalidation, ou `None` si elle ne couvre pas.

        `None` fait retomber l'appelant sur la validation normale : c'est le
        repli sur, et c'est celui qu'on prend a chaque doute -- overlay
        indisponible, revoque, expire, ou geste exclu.
        """
        if not self.auto.active or self.auto_terminee is not None:
            return None
        if req.kind in KINDS_TOUJOURS_VALIDES or not req.autovalidable:
            return None

        if self._auto_session is None:
            try:
                self._auto_session = await asyncio.to_thread(self._ouvrir_supervision)
            except OverlayUnavailable as exc:
                # Sans fenetre de supervision, pas d'autovalidation. C'est le
                # meme invariant que pour `browser_take_control`, et il compte
                # davantage ici : rien n'a precede ce regime, donc l'overlay est
                # la seule chose qui le rende visible.
                self.auto_terminee = str(exc)
                return None

        session = self._auto_session
        if not session.active or not session.announce(f"{req.kind} : {req.action}"):
            self.auto_terminee = session.revoked_reason or "Supervision terminee."
            self._auto_session = None
            return None

        reste = session.remaining_seconds
        return ApprovalDecision(
            approved=True,
            scope="auto",
            backend="autovalidation",
            reason=(
                f"Autovalidee ({AUTOVALIDATION_ENV}={self.auto.minutes} min, encore "
                f"{reste // 60}min {reste % 60:02d}s). Annoncee dans la fenetre de "
                "supervision, non validee individuellement."
            ),
        )

    # --------------------------------------------------------------------- demande

    async def request(self, req: ApprovalRequest) -> ApprovalDecision:
        auto = await self._decision_auto(req)
        if auto is not None:
            self._log(req, auto)
            return auto

        cache_key = f"{req.kind}:{req.session_key}" if req.session_key else None
        self._purge_expired()
        if cache_key and cache_key in self._session:
            reste = int(self._session[cache_key] - time.monotonic())
            decision = ApprovalDecision(
                approved=True,
                scope="cached",
                backend="session",
                reason=(
                    "Deja autorise par l'utilisateur pour cette cible "
                    f"(encore {reste // 60}min {reste % 60:02d}s)."
                ),
            )
            self._log(req, decision)
            return decision

        payload = req.to_payload(
            timeout_seconds=self.cfg.timeout_seconds,
            allow_session=self.cfg.allow_session_scope,
            session_minutes=self.cfg.session_ttl_minutes,
            session_choices=self.cfg.session_ttl_choices,
        )
        payload["backend"] = self.cfg.backend
        body = payload.get("body") or ""
        if len(body) > self.cfg.max_body_chars:
            payload["body"] = body[: self.cfg.max_body_chars] + "\n...[apercu tronque]"

        started = time.monotonic()
        result = await asyncio.to_thread(
            run_dialog_process, payload, self.cfg.timeout_seconds + _GRACE_SECONDS
        )
        elapsed = int((time.monotonic() - started) * 1000)

        if not result.get("ok"):
            error = str(result.get("error", "unknown"))
            message = str(result.get("message", ""))
            if error == "timeout":
                decision = ApprovalDecision(
                    approved=False,
                    backend="timeout",
                    reason="Aucune reponse dans le delai imparti : refus automatique.",
                    elapsed_ms=elapsed,
                    expire=True,
                )
                self._log(req, decision, status="expired")
                return decision
            # Pas de canal de validation : on refuse. Une action non validable
            # ne doit jamais devenir une action autorisee. Mais le journal ne
            # l'inscrit pas en `denied` : personne n'a rien refuse, et une
            # decision attribuee a l'utilisateur qui n'a jamais vu la fenetre
            # est exactement ce qu'un journal d'audit ne doit pas contenir.
            self._log(
                req,
                ApprovalDecision(False, backend=error, reason=message, elapsed_ms=elapsed),
                status="unavailable",
            )
            raise ApprovalUnavailable(
                "Impossible d'afficher la demande de validation "
                f"({error}) : {message}\n"
                "L'action est refusee sans que l'utilisateur ait rien vu : ce n'est "
                "pas sa decision. Dis-lui qu'aucune fenetre n'a pu s'afficher, et "
                "ne relance pas l'action par un autre outil -- toutes passent par "
                "la meme fenetre. Il peut lancer `aiw doctor` pour diagnostiquer."
            )

        approved = bool(result.get("approved"))
        scope = str(result.get("scope", "once"))
        reason = str(result.get("reason", ""))

        if approved and scope == "session" and cache_key and self.cfg.allow_session_scope:
            ttl = self._ttl_seconds(result.get("session_minutes", self.cfg.session_ttl_minutes))
            self._session[cache_key] = time.monotonic() + ttl
            reason = (reason + f" Autorisation memorisee {int(ttl // 60)} min.").strip()

        # Le compte a rebours du dialogue lui-meme (Tk) rend un refus ordinaire
        # marque `expire` : c'est lui qui expire le plus souvent, le delai du
        # processus parent n'etant qu'un filet.
        expire = not approved and bool(result.get("expire"))
        decision = ApprovalDecision(
            approved=approved,
            scope=scope,
            backend=str(result.get("backend", "?")),
            reason=reason,
            elapsed_ms=elapsed,
            expire=expire,
        )
        self._log(req, decision, status="expired" if expire else None)
        return decision

    def _log(
        self, req: ApprovalRequest, decision: ApprovalDecision, *, status: str | None = None
    ) -> None:
        if self.audit:
            self.audit.record(
                tool=f"approval:{req.kind}",
                status=status or ("approved" if decision.approved else "denied"),
                params=req.log_params(),
                decision=decision.to_dict(),
            )


class AutoApproveGate(_BaseGate):
    """Portail qui accepte tout. **Tests uniquement.**

    Refuse de s'instancier hors d'un contexte de test, pour qu'une erreur de
    configuration ne puisse pas desactiver silencieusement la validation.
    """

    def __init__(self) -> None:
        if os.environ.get("AIW_TESTING") != "1":
            raise ApprovalUnavailable(
                "AutoApproveGate est reserve aux tests (AIW_TESTING=1). En usage "
                "normal, la seule facon d'alleger la validation humaine est "
                f"{AUTOVALIDATION_ENV} -- qui reste bornee dans le temps, exclut le "
                "navigateur et la transcription PDF, et exige une fenetre de "
                "supervision affichee."
            )
        self.requests: list[ApprovalRequest] = []

    async def request(self, req: ApprovalRequest) -> ApprovalDecision:
        self.requests.append(req)
        return ApprovalDecision(approved=True, backend="auto-approve-test")


class DenyAllGate(_BaseGate):
    """Portail qui refuse tout : utile pour un mode 'lecture seule'."""

    async def request(self, req: ApprovalRequest) -> ApprovalDecision:
        return ApprovalDecision(
            approved=False, backend="deny-all", reason="Mode lecture seule actif."
        )


def prompt_secret_dialog(
    *,
    titre: str,
    label: str,
    usage: str,
    destination: str = "",
    timeout: float = 300.0,
) -> str | None:
    """Ouvre une fenetre de saisie masquee. Renvoie `None` si l'utilisateur annule.

    **C'est le seul chemin par lequel un secret peut entrer sans terminal**, et
    il suit la meme regle que `select_folder_dialog` : l'appelant decrit ce qu'il
    veut, l'utilisateur fournit la valeur, et un agent ne peut pas la proposer a
    sa place.

    La valeur revient par le tube du sous-processus, comme le chemin d'un
    dossier. Elle ne passe donc ni par un parametre d'outil, ni par le journal
    d'audit -- et l'appelant a la charge de ne pas la reafficher : rien ici ne
    l'en empeche, c'est une discipline de site d'appel.
    """
    payload: dict[str, Any] = {
        "mode": "secret",
        "backend": "auto",
        "titre": titre,
        "label": label,
        "usage": usage,
        "destination": destination,
    }
    result = run_dialog_process(payload, timeout)
    if not result.get("ok"):
        raise ApprovalUnavailable(
            f"Impossible d'ouvrir la fenetre de saisie ({result.get('error')}) : "
            f"{result.get('message', '')}"
        )
    if result.get("cancelled"):
        return None
    valeur = str(result.get("secret") or "").strip()
    return valeur or None


def select_folder_dialog(initial: str | None = None, timeout: float = 300.0) -> str | None:
    """Ouvre le selecteur de dossier natif. Renvoie `None` si l'utilisateur annule.

    C'est le seul chemin par lequel la racine autorisee peut etre definie : un
    agent ne peut pas la fournir en argument.
    """
    payload: dict[str, Any] = {"mode": "folder", "initial": initial or "", "backend": "auto"}
    result = run_dialog_process(payload, timeout)
    if not result.get("ok"):
        raise ApprovalUnavailable(
            f"Impossible d'ouvrir le selecteur de dossier ({result.get('error')}) : "
            f"{result.get('message', '')}"
        )
    path = result.get("path")
    return str(path) if path else None
