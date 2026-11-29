"""Journal d'audit.

Une ligne JSON par evenement, en append. C'est la seule trace permettant de
repondre apres coup a "qu'est-ce que l'agent a fait, et qu'est-ce que j'ai
valide ?". Le journal ne doit jamais faire echouer une operation : toute erreur
d'ecriture est avalee.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_MAX_VALUE_CHARS = 600


def _shrink(value: Any) -> Any:
    """Tronque les valeurs volumineuses : le journal doit rester lisible."""
    if isinstance(value, str):
        return value if len(value) <= _MAX_VALUE_CHARS else value[:_MAX_VALUE_CHARS] + "...[tronque]"
    if isinstance(value, dict):
        return {k: _shrink(v) for k, v in list(value.items())[:40]}
    if isinstance(value, (list, tuple)):
        shrunk = [_shrink(v) for v in list(value)[:40]]
        if len(value) > 40:
            shrunk.append(f"...[{len(value) - 40} elements omis]")
        return shrunk
    return value


class AuditLog:
    def __init__(self, path: Path, enabled: bool = True) -> None:
        self.path = path
        self.enabled = enabled
        self._lock = threading.Lock()

    def record(
        self,
        *,
        tool: str,
        status: str,
        params: dict[str, Any] | None = None,
        decision: dict[str, Any] | None = None,
        detail: Any = None,
        duration_ms: int | None = None,
    ) -> None:
        if not self.enabled:
            return
        entry: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "pid": os.getpid(),
            "tool": tool,
            "status": status,
        }
        if params is not None:
            entry["params"] = _shrink(params)
        if decision is not None:
            entry["decision"] = decision
        if detail is not None:
            entry["detail"] = _shrink(detail)
        if duration_ms is not None:
            entry["duration_ms"] = duration_ms
        line = json.dumps(entry, ensure_ascii=False)
        try:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
        except OSError:
            # Un journal indisponible ne doit pas casser l'outil ; le refus de
            # l'utilisateur reste applique de toute facon.
            pass

    def tail(self, limit: int = 50) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        out: list[dict[str, Any]] = []
        for line in lines[-limit:]:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out
