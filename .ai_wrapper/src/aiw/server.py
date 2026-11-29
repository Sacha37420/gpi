"""Serveur MCP (transport stdio).

`stdout` est reserve au protocole MCP : rien d'autre ne doit y etre ecrit. Les
journaux partent sur `stderr`, et les dialogues de validation sont affiches par
un processus separe (voir `aiw.approval.gate`).
"""

from __future__ import annotations

import logging
import sys

from .approval.affichage import completer_affichage
from .mcp_compat import McpServer
from .resources import CATALOGUE, register_docs
from .runtime import Runtime
from .tools import register_all

_FAMILY_LIST = "\n".join(
    f"- `aiw://docs/{slug}` -- {nom} : {description}" for slug, nom, description in CATALOGUE
)

INSTRUCTIONS = f"""\
Passerelle sous controle humain vers le navigateur, la recuperation d'une URL,
Excel, Word, PowerPoint, les PDF, l'execution de commandes, l'analyse de
donnees, la cartographie et les figures. Toutes les capacites passent par ces
outils : il n'y a pas d'autre chemin autorise. La famille `issue_*` sert a
**corriger la passerelle elle-meme**, en remontant ses defauts sur son depot.

Commence par `workspace_status`. Si aucun dossier n'est defini, demande a
l'utilisateur de lancer `workspace_select` -- une fenetre de selection
s'ouvrira chez lui. Tu ne peux pas choisir ce dossier a sa place.

**La documentation de chaque famille n'est pas dans ce texte : lis-la avant
d'utiliser une famille pour la premiere fois dans la session**, et des qu'un
refus ou un resultat t'etonne. Deux chemins vers le meme texte :

- la Resource `aiw://docs/<famille>`, si ton client sait lire les Resources ;
- sinon l'outil `docs(famille=...)` -- un outil s'appelle depuis n'importe quel
  client. `docs()` sans argument rend le sommaire ; `partie=` une seule section.

{_FAMILY_LIST}

Cinq regles valent partout (detail : `perimetre`, `methode`, `validation`) :

1. **Un refus est definitif** -- ni autre outil, ni autre formulation, ni
   decoupage. Le refus d'un outil complet est un resultat a rapporter tel quel.
2. **Toute ecriture ouvre une fenetre chez l'utilisateur** : annonce avant
   l'appel, et groupe le travail -- une fenetre plutot que vingt.
3. **Quand un outil fait le geste, c'est lui qui le fait** : jamais de script
   qui reconstruise ce qu'un outil expose. Un script reste legitime pour ce
   qu'aucun outil ne fait, ecrit par `workspace_write_text` puis lance par
   `command_run`.
4. **Le geste le plus complet** (`analysis_plan_*`, `map_chantier_*`,
   `pptx_plan_*`, `word_create_from_template`) plutot qu'une suite de petits.
5. **Signale les defauts de la passerelle** (`issue_*`), surtout ceux que toi
   seul vois : une valeur que tu as pu fournir sans source, un enchainement
   prevu que tu as refait a la main.
"""


def build_server(runtime: Runtime | None = None) -> McpServer:
    mcp = McpServer(name="aiw", instructions=INSTRUCTIONS)
    register_docs(mcp)
    register_all(mcp, runtime or Runtime())
    return mcp


def run() -> None:
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s aiw %(levelname)s %(message)s",
    )
    log = logging.getLogger("aiw")

    # Avant tout le reste : les fenetres de validation, la supervision et le
    # navigateur heritent de cet environnement. Un client MCP qui ne transmet
    # pas l'acces a l'ecran rendrait sinon chaque validation impossible.
    affichage = completer_affichage()
    if affichage.ajouts:
        log.info(
            "Ecran retrouve (non transmis par le client MCP) : %s",
            ", ".join(f"{nom}={valeur}" for nom, valeur in affichage.ajouts.items()),
        )
    for note in affichage.notes:
        log.warning("Ecran : %s", note)

    try:
        runtime = Runtime()
    except Exception as exc:  # noqa: BLE001 - un demarrage rate doit etre lisible
        log.error("Configuration invalide : %s", exc)
        raise SystemExit(2) from exc

    try:
        perimees = runtime.purge_stale_scratch()
    except Exception as exc:  # noqa: BLE001 - un temporaire recalcitrant n'empeche pas de servir
        log.warning("Temporaires non purges : %s", exc)
    else:
        if perimees:
            log.info("Temporaires : %d execution(s) perimee(s) supprimee(s).", len(perimees))

    if runtime.workspace_selected:
        log.info("Dossier autorise : %s", runtime.config.workspace_root)
    else:
        log.warning(
            "Aucun dossier autorise. Lance `aiw select-workspace` : tant que ce choix "
            "n'est pas fait, fichiers et commandes restent inaccessibles."
        )

    build_server(runtime).run(transport="stdio")


if __name__ == "__main__":
    run()
