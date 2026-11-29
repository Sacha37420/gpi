"""`python -m aiw` demarre le serveur MCP : c'est le point d'entree que
`.mcp.json` et `.vscode/mcp.json` invoquent.

Si le paquet est mal installe (dependance manquante : SDK MCP, Playwright,
openpyxl, python-docx...), l'import de `.server` echoue. Plutot que de
laisser remonter un traceback brut, ce module ecrit un message clair sur
`stderr` avant de sortir : c'est le canal que Claude Code et VS Code
affichent tous deux pour un serveur MCP dont le demarrage echoue. Si
l'interpreteur lui-meme est introuvable (chemin perime, depot deplace), ce
code ne s'execute jamais -- rien ne peut alors afficher de message, c'est une
limite du systeme d'exploitation, pas de ce wrapper.
"""

from __future__ import annotations

import os
import sys


def _report_import_failure(exc: BaseException) -> None:
    script = "scripts\\install.bat" if os.name == "nt" else "sh scripts/install.sh"
    sys.stderr.write(
        "\n[aiw] Le serveur MCP n'a pas pu demarrer : "
        f"{type(exc).__name__}: {exc}\n\n"
        "Cause probable : l'installation est incomplete ou perimee.\n\n"
        f"Corrige en relancant, a la racine du depot : {script}\n"
        "Puis relance Claude Code / VS Code, ou reconnecte le serveur MCP.\n"
    )
    sys.stderr.flush()


if __name__ == "__main__":
    try:
        from .server import run
    except Exception as exc:  # noqa: BLE001 - un import casse doit rester lisible
        _report_import_failure(exc)
        raise SystemExit(2) from exc
    run()
