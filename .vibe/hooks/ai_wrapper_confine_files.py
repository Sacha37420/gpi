#!/usr/bin/env python3
"""Hook pre_tool : confine les outils fichiers natifs au dossier du projet.

`read_file`, `write_file`, `edit`, `grep` sont implementes par Vibe, pas par le
serveur `aiw`. Le confinement de `WorkspaceGuard` ne les gouverne donc pas : un
serveur MCP *offre* des outils, il n'en retire pas. Ce hook est le seul endroit
ou la regle peut etre posee pour eux -- portage direct de la logique de
`.claude/hooks/ai_wrapper_confine_files.py` (meme resolution `realpath`, meme refus des
liens symboliques qui sortiraient du projet).

Format du payload d'apres docs.mistral.ai/vibe/code/cli/hooks :
  - le hook recoit un evenement JSON sur stdin, avec `tool_name`, `tool_input`
    (arguments bruts du modele) et `cwd` (repertoire de la session) ;
  - une reponse `{"decision": "deny", "reason": "..."}` sur stdout bloque
    l'appel ; une sortie vide laisse l'appel passer ;
  - `read_file`/`write_file`/`edit` portent le chemin dans `file_path` ;
    `grep` le porte dans `path`. `.vibe/hooks.toml` limite deja l'invocation
    de ce script a ces quatre outils (`match`), donc un outil absent de
    `PATH_KEYS` ne devrait normalement jamais atteindre `main()`.

ATTENTION : la campagne du 2026-08-16 (tests/mistral-vibe/RESULTATS.md) a montre
que les hooks `pre_tool` ne se declenchent PAS sous Vibe pilote par l'extension
VS Code. Ce script confine donc les outils fichiers sous Claude Code, mais reste
inerte sous Vibe -- ou le confinement passe par le champ `allowlist` de
`.vibe/config.toml` (section EXPERIMENTAL, a valider par C3'/C4' du protocole).

Le perimetre est passe en argument (`sys.argv[1]`), ecrit par
`scripts/configure.py` au moment de la configuration -- un chemin absolu,
pour ne pas dependre du `cwd` de l'evenement, qui reflete la session et
pourrait deriver si l'agent changeait de repertoire via `bash`. A defaut
d'argument, on retombe sur ce `cwd`, puis sur le dossier courant.

Aucune dependance : `json`, `os`, `sys`. Le hook tourne avec n'importe quel
Python, sans l'environnement virtuel du projet.
"""

from __future__ import annotations

import json
import os
import sys

#: Outil -> noms candidats du parametre qui porte le chemin a confiner, dans
#: l'ordre observe en pratique. Un outil absent de cette table n'est pas
#: concerne : le hook le laisse passer sans decision.
PATH_KEYS = {
    "read_file": ("file_path", "path"),
    "write_file": ("file_path", "path"),
    "edit": ("file_path", "path"),
    "grep": ("path", "file_path"),
}

#: Outils qui **ecrivent**. Le refus de politique ne porte que sur eux : lire
#: un hook ou un `config.toml` reste utile et sans danger.
WRITE_TOOLS = frozenset({"write_file", "edit"})

#: Ce qui porte la politique de securite elle-meme. Miroir exact de la liste de
#: `.claude/hooks/ai_wrapper_confine_files.py` -- les deux hooks gouvernent le
#: meme depot, une divergence entre eux serait un trou par le cote le plus
#: permissif. `.github/` en est absent pour la meme raison qu'en face.
POLICY_PATHS = (".claude", ".vibe", ".vscode", ".mcp.json", ".ai_wrapper")

#: Fichiers porteurs de secrets, reconnus par leur **nom** et non par leur
#: emplacement : un `.env` vit a la racine, dans un sous-dossier de service, ou
#: a cote d'un docker-compose. Une liste de chemins comme `POLICY_PATHS` les
#: manquerait tous sauf un. Miroir exact de la valeur de
#: `.claude/hooks/ai_wrapper_confine_files.py`, pour la meme raison que
#: `POLICY_PATHS` : une divergence serait un trou par le cote le plus permissif.
#:
#: Deux conventions coexistent, et les deux sont couvertes : la famille dotenv
#: (`.env`, `.env.local`, `.env.production`) et les fichiers nommes d'apres leur
#: environnement (`prod.env`, `recette.env`).
#:
#: **Ici le refus porte sur la lecture autant que sur l'ecriture**, et c'est
#: l'inverse exact de `POLICY_PATHS` : la politique se lit pour se verifier, un
#: secret ne se lit pas du tout. Un jeton lu par un agent est un jeton parti
#: dans son contexte, puis dans celui du modele -- et rien ne l'en retire
#: ensuite.
#:
#: Le refus ne depend pas du marqueur d'installation, contrairement a celui de
#: `POLICY_PATHS` : un `.env` de ce depot-ci est aussi sensible que celui d'un
#: depot invite, et un garde-fou jamais exerce est un garde-fou dont on
#: decouvre les defauts chez quelqu'un d'autre.
#:
#: Portee reelle, a ne pas surestimer : le controle porte sur le **chemin
#: demande**. Un `grep` lance sur tout le projet ne nomme pas `.env` dans ses
#: parametres et peut donc encore en faire apparaitre des lignes dans ses
#: resultats. Sceller ce cas demanderait un filtrage des *sorties*, qu'un hook
#: `pre_tool` ne voit pas. Ce qui est solide ici, c'est le refus d'ecriture --
#: donc l'impossibilite pour l'agent d'y deposer sa propre dispense -- et le
#: refus de l'acces direct.
SECRET_SUFFIX = ".env"

#: Marqueur ecrit par l'installeur : distingue une passerelle **installee**
#: d'une passerelle **en cours de developpement**. Absent dans le depot
#: d'`ai_wrapper` lui-meme, ou modifier les hooks *est* le travail.
INSTALL_MARKER = (".ai_wrapper", ".installed")

POLICY_REASON = (
    "Ecriture refusee : ce chemin porte la politique de securite du projet.\n"
    "  demande : {raw}\n"
    "  protege : {entree}\n"
    "Les hooks de confinement, les fichiers qui les declarent et la charge "
    "utile de la passerelle ne se modifient pas depuis l'agent qu'ils "
    "gouvernent. La lecture reste ouverte. Si un changement y est necessaire, "
    "dis-le a l'utilisateur en expliquant lequel et pourquoi -- c'est a lui de "
    "le faire, hors session."
)

SECRET_REASON = (
    "Acces refuse : ce fichier porte des secrets.\n"
    "  demande : {raw}\n"
    "  reconnu : {nom}\n"
    "Les fichiers d'environnement (.env, .env.local, prod.env) portent des clefs "
    "d'API, des jetons et des mots de passe. Le refus vaut pour la lecture "
    "autant que pour l'ecriture : un secret lu part dans le contexte du modele, "
    "et rien ne l'en retire ensuite. Si tu as besoin de savoir quelles variables "
    "y sont definies, demande-le a l'utilisateur -- il peut t'en donner les noms "
    "sans les valeurs."
)

REASON = (
    "Chemin hors du dossier du projet, refuse par la politique du projet.\n"
    "  demande : {raw}\n"
    "  resolu  : {target}\n"
    "  projet  : {root}\n"
    "Les outils fichiers natifs sont confines au projet. Pour lire ou ecrire "
    "ailleurs, passe par la passerelle : `aiw_workspace_read_text`, "
    "`aiw_excel_read` ou `aiw_word_read`. Elles s'appliquent au dossier que "
    "l'utilisateur a choisi lui-meme et laissent une trace dans le journal "
    "d'audit. Si ce dossier n'est pas le bon, demande a l'utilisateur "
    "d'appeler `aiw_workspace_select`."
)


def project_root(event: dict) -> str:
    """Racine autorisee pour les outils natifs.

    Ordre de preference : l'argument ecrit par `scripts/configure.py` (fixe,
    resolu une fois pour toutes) ; sinon le `cwd` de l'evenement ; sinon le
    dossier courant du hook. Un repli sur une racine plus large que le projet
    serait une porte ouverte -- aucun des replis ne le fait.
    """
    if len(sys.argv) > 1 and sys.argv[1].strip():
        return os.path.realpath(sys.argv[1])
    cwd = event.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return os.path.realpath(cwd)
    return os.path.realpath(os.getcwd())


def is_within(candidate: str, root: str) -> bool:
    """Vrai si `candidate` est `root` ou un de ses descendants.

    `normcase` parce que sous Windows `C:\\Projet` et `c:\\projet` designent le
    meme dossier : une comparaison sensible a la casse laisserait passer une
    evasion triviale.
    """
    c = os.path.normcase(os.path.normpath(candidate))
    r = os.path.normcase(os.path.normpath(root))
    return c == r or c.startswith(r.rstrip(os.sep) + os.sep)


def passerelle_installee(root: str) -> bool:
    """Vrai si la passerelle est installee ici, faux si elle y est developpee."""
    return os.path.exists(os.path.join(root, *INSTALL_MARKER))


def fichier_secret(nom: str) -> bool:
    """Vrai si ce nom de fichier est celui d'un porteur de secrets.

    `lower()` parce que sous Windows `.ENV` et `.env` designent le meme fichier,
    et qu'une comparaison sensible a la casse laisserait passer l'evasion la plus
    triviale qui soit.
    """
    nom = nom.lower()
    # `endswith` couvre `.env` lui-meme et `prod.env` ; `startswith` couvre la
    # famille `.env.local` / `.env.production`, que le premier manque.
    return nom.endswith(SECRET_SUFFIX) or nom.startswith(SECRET_SUFFIX + ".")


def entree_de_politique(target: str, root: str) -> str | None:
    """Rend l'entree de `POLICY_PATHS` que `target` touche, ou None.

    `realpath` sur chaque entree comme sur la cible : sans cela, un lien pose
    dans le projet et pointant sur `.vibe/` passerait le controle.
    """
    for entree in POLICY_PATHS:
        if is_within(target, os.path.realpath(os.path.join(root, entree))):
            return entree
    return None


def deny(reason: str) -> None:
    json.dump({"decision": "deny", "reason": reason}, sys.stdout)
    sys.stdout.write("\n")


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0  # aucune decision : le flux d'approbation normal s'applique

    if not isinstance(event, dict):
        return 0

    keys = PATH_KEYS.get(event.get("tool_name") or "")
    if keys is None:
        return 0

    tool_input = event.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    raw = next((tool_input[k] for k in keys if isinstance(tool_input.get(k), str)), None)
    if not raw or not raw.strip():
        # `grep` sans chemin travaille sur le dossier courant, donc dans le
        # projet. Rien a refuser.
        return 0

    root = project_root(event)
    try:
        # `expanduser` d'abord : '~' designe le profil utilisateur, pas un
        # sous-dossier du projet. `join` laisse un chemin absolu inchange.
        # `realpath` deference liens symboliques et jonctions NTFS : un lien
        # pose dans le projet ne permet pas d'en sortir.
        target = os.path.realpath(os.path.join(root, os.path.expanduser(raw)))
    except (OSError, ValueError):
        deny(f"Chemin illisible, refuse par prudence : {raw!r}")
        return 0

    if not is_within(target, root):
        deny(REASON.format(raw=raw, target=target, root=root))
        return 0

    # Perimetre des secrets, independant des deux autres : ni gouverne par le
    # marqueur d'installation, ni restreint aux outils qui ecrivent.
    #
    # On eprouve le nom **demande** et le nom **resolu**, car chacun rattrape ce
    # que l'autre laisse passer : sans le premier, un lien nomme `.env` et
    # pointant sur `valeurs.txt` serait servi ; sans le second, un lien nomme
    # `anodin.txt` et pointant sur `.env` le serait aussi.
    for nom in (os.path.basename(raw.rstrip("/\\")), os.path.basename(target)):
        if fichier_secret(nom):
            deny(SECRET_REASON.format(raw=raw, nom=nom))
            return 0

    # Second perimetre, a l'interieur du premier : la passerelle ne se laisse
    # pas reecrire par l'agent qu'elle gouverne. Ne s'applique qu'a une
    # installation, jamais au depot ou la passerelle se developpe.
    if event.get("tool_name") in WRITE_TOOLS and passerelle_installee(root):
        entree = entree_de_politique(target, root)
        if entree is not None:
            deny(POLICY_REASON.format(raw=raw, entree=entree))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
