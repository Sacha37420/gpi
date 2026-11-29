#!/usr/bin/env python3
"""Hook PreToolUse : refuse tout acces direct au terminal.

Deuxieme ligne de defense derriere les regles `permissions.deny`. Les regles de
permission suffisent normalement -- un `deny` retire meme l'outil du contexte du
modele -- mais elles vivent dans un fichier que quelqu'un peut modifier ou
oublier de propager. Ce hook rend le contournement visible : il refuse et
explique par ou passer.

Contrat d'un hook PreToolUse : l'evenement arrive en JSON sur stdin, et une
sortie JSON avec `permissionDecision: "deny"` bloque l'appel.
"""

from __future__ import annotations

import json
import sys

BLOCKED = {"Bash", "PowerShell", "BashOutput", "KillShell"}

REASON = (
    "Acces direct au terminal refuse par la politique du projet. "
    "Utilise l'outil MCP `mcp__aiw__command_run` : il confine l'execution au "
    "dossier autorise par l'utilisateur, interdit les commandes systeme et "
    "demande une validation humaine. Appelle `mcp__aiw__command_policy` pour "
    "connaitre les programmes autorises."
)


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        event = {}

    if event.get("tool_name") not in BLOCKED:
        return 0  # aucune decision : le flux de permission normal s'applique

    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": REASON,
            }
        },
        sys.stdout,
    )
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
