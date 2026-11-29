"""Plomberie commune aux outils MCP : audit, conversion des erreurs, validation."""

from __future__ import annotations

import functools
import time
from collections.abc import Awaitable, Callable
from typing import Any

from ..approval.types import ApprovalRequest
from ..errors import AiwError
from ..mcp_compat import ToolError
from ..runtime import Runtime


def guarded(runtime: Runtime, name: str) -> Callable:
    """Journalise l'appel et convertit les erreurs metier en message exploitable.

    Le modele ne voit jamais de trace d'execution : il recoit un code stable, un
    message en clair et, quand c'est utile, la marche a suivre.
    """

    def decorator(func: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            started = time.monotonic()
            try:
                result = await func(*args, **kwargs)
            except AiwError as exc:
                runtime.audit.record(
                    tool=name,
                    status="refused",
                    params=_loggable(kwargs),
                    detail=exc.to_dict(),
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
                message = f"[{exc.code}] {exc.message}"
                if exc.hint:
                    message += f"\nA faire : {exc.hint}"
                raise ToolError(message) from None
            except Exception as exc:  # noqa: BLE001 - on convertit tout en message propre
                runtime.audit.record(
                    tool=name,
                    status="error",
                    params=_loggable(kwargs),
                    detail=f"{type(exc).__name__}: {exc}",
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
                raise ToolError(f"[internal_error] {type(exc).__name__}: {exc}") from None
            runtime.audit.record(
                tool=name,
                status="ok",
                params=_loggable(kwargs),
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return result

        return wrapper

    return decorator


def _journalisable(valeur: Any) -> Any:
    """Rend `valeur` ecrivable dans le journal d'audit, quelle qu'elle soit.

    **Ce n'est pas une precaution de confort : sans elle, l'outil echoue.** Le
    journal serialise en JSON les parametres de chaque appel ; un parametre
    pydantic -- ce qu'est desormais toute operation d'une union discriminee --
    n'est pas serialisable, et `json.dumps` leve. L'exception remonte comme une
    erreur d'execution de l'outil, **apres** que le travail a ete fait.

    C'est exactement ce qui est arrive : `pptx_charte`, livre au lot 2, echouait
    a **chaque** appel MCP sur « Object of type PoserFond is not JSON
    serializable », et seize tests verts n'en disaient rien -- ils appelaient le
    controleur en direct, jamais l'outil. Les deux gestes consolides du lot 3
    sont nes avec le meme defaut.

    Trois regles, dans cet ordre :

    1. un modele pydantic est **deplie** (`model_dump`), parce que le journal
       doit garder les parametres reels : c'est sa raison d'etre, et un
       `repr()` tronque ne se relit pas ;
    2. les conteneurs sont parcourus, un modele pouvant etre imbrique ;
    3. **rien ne peut faire echouer la journalisation.** Ce qui ne se convertit
       pas devient son `repr()` borne. Un journal degrade vaut mieux qu'un outil
       qui refuse un travail deja accompli.
    """
    dump = getattr(valeur, "model_dump", None)
    if callable(dump):
        try:
            return dump(mode="json")
        except Exception:  # noqa: BLE001 - un modele recalcitrant ne casse pas l'appel
            return repr(valeur)[:500]
    if isinstance(valeur, dict):
        return {str(cle): _journalisable(v) for cle, v in valeur.items()}
    if isinstance(valeur, (list, tuple, set)):
        return [_journalisable(v) for v in valeur]
    if isinstance(valeur, (str, int, float, bool)) or valeur is None:
        return valeur
    return repr(valeur)[:500]


def _loggable(kwargs: dict[str, Any]) -> dict[str, Any]:
    """Les parametres d'un appel, rendus ecrivables dans le journal.

    **Contre-epreuve faite, et a refaire si cette ligne change** : remettre
    `{k: v for ...}` sans `_journalisable` fait echouer huit tests -- les quatre
    niveaux de `pptx_inspect`, les operations du plan, les trois de
    `pptx_charte`, et les deux gardes de la traversee. C'est la preuve que ces
    tests peuvent echouer, sans laquelle leur vert ne dirait rien.
    """
    return {k: _journalisable(v) for k, v in kwargs.items() if k != "self"}


async def approve_preview(
    runtime: Runtime,
    kind: str,
    preview: Any,
    *,
    risk: str = "normal",
    session_key: str | None = None,
    autovalidable: bool = True,
) -> dict[str, Any]:
    """Soumet un apercu de controleur au portail de validation.

    `session_key` rend l'autorisation memorisable pour une duree bornee. Pour
    un document, la clef est son chemin : l'utilisateur delegue les ecritures
    *sur ce fichier*, pas les ecritures en general.

    `autovalidable=False` met le geste hors de portee de l'autovalidation, y
    compris quand l'utilisateur l'a activee pour toute sa session.
    """
    return await runtime.approve(
        ApprovalRequest(
            kind=kind,
            action=preview.action,
            details=list(preview.details),
            body=preview.body,
            risk=risk,
            session_key=session_key,
            autovalidable=autovalidable,
        )
    )


def document_session_key(preview: Any) -> str | None:
    """Clef de memorisation d'un apercu Office : le document **et le geste**.

    Le chemin seul ne suffit pas, et c'est un defaut de portee, pas un detail de
    confort. Tant qu'un geste = un outil, le nom de l'outil distinguait encore
    les ecritures dans ce que l'utilisateur croyait accorder. Des que plusieurs
    gestes passent par un meme outil a operation nommee, « ne plus me demander
    pour ce fichier » couvrirait aussi bien la correction d'une faute de frappe
    que la pose d'un fond de masque -- une autorisation elargie en silence, que
    rien dans le code ne signalerait.

    D'ou la clef composite : la memorisation porte sur **ce fichier et cette
    operation**. Un `params` different ne la rompt pas -- l'utilisateur delegue
    bien un geste repete sur un document --, mais un geste d'une autre nature
    rouvre une fenetre.

    Un apercu sans `operation` (creation, copie, capture) garde le chemin seul :
    ces gestes-la sont deja leur propre operation.
    """
    payload = getattr(preview, "payload", {}) or {}
    path = payload.get("path")
    if not path:
        return None
    operation = payload.get("operation")
    return f"{path}::{operation}" if operation else str(path)


def with_decision(result: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any]:
    """Renvoie le resultat en y attachant la trace de la validation obtenue."""
    return {"ok": True, **result, "approval": decision}
