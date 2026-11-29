#!/usr/bin/env python3
"""Hook pre_tool : refuse tout acces direct au terminal integre de Vibe.

Deuxieme ligne de defense derriere `disabled_tools = ["bash"]` dans
`.vibe/config.toml` et derriere `match = "bash"` dans `.vibe/hooks.toml` (qui
limite deja l'invocation de ce script au seul outil `bash`). Ce refus
explicite survit a la suppression accidentelle de l'un des deux autres
reglages.

Portage de `.claude/hooks/ai_wrapper_block_shell.py`. Format du payload d'apres
docs.mistral.ai/vibe/code/cli/hooks : le payload recu sur stdin porte le nom
d'outil dans `tool_name` ; une reponse `{"decision": "deny", "reason": "..."}`
sur stdout bloque l'appel.

ATTENTION : la campagne du 2026-08-16 (tests/mistral-vibe/RESULTATS.md) a montre
que les hooks `pre_tool` ne se declenchent PAS sous Vibe pilote par l'extension
VS Code (pont vibe-acp). Ce script est donc effectif sous Claude Code, inerte
sous Vibe -- ou c'est `disabled_tools` de `.vibe/config.toml` qui coupe le shell.

Aucune dependance : `json`, `sys`. Le hook tourne avec n'importe quel Python.
"""

from __future__ import annotations

import json
import sys

REASON = (
    "Acces direct au terminal refuse par la politique du projet. "
    "Utilise l'outil MCP `aiw_command_run` : il confine l'execution au dossier "
    "autorise par l'utilisateur, interdit les commandes systeme et demande une "
    "validation humaine. Appelle `aiw_command_policy` pour connaitre les "
    "programmes autorises."
)


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        event = {}

    if not isinstance(event, dict) or event.get("tool_name") != "bash":
        return 0  # aucune decision : le flux d'approbation normal s'applique

    json.dump({"decision": "deny", "reason": REASON}, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
