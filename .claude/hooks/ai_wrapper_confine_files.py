#!/usr/bin/env python3
"""Hook PreToolUse : confine les outils fichiers natifs au dossier du projet.

`Read`, `Write`, `Edit`, `Glob`, `Grep` sont implementes par Claude Code, pas par
le serveur `aiw`. Le confinement de `WorkspaceGuard` ne les gouverne donc pas :
un serveur MCP *offre* des outils, il n'en retire pas, et le protocole ne prevoit
aucun message par lequel l'hote demanderait au serveur la permission d'ouvrir un
fichier. Ce hook est le seul endroit ou la regle peut etre posee pour eux.

Perimetre retenu : le dossier du projet (`CLAUDE_PROJECT_DIR`). Tout ce qui est
en dehors doit passer par la passerelle `aiw`, qui applique le dossier choisi a
la souris par l'utilisateur et journalise chaque acces. Les deux perimetres
restent ainsi distincts et chacun reste verifiable.

Deux refus s'ajoutent a l'interieur de ce perimetre, et ils ne se ressemblent
pas : la **politique** ne se reecrit pas (`POLICY_PATHS` -- ecriture seule,
seulement dans une passerelle installee, la lecture restant ouverte pour qu'une
regle puisse etre citee) ; les **porteurs de secrets** ne s'ouvrent pas du tout
(`SECRET_SUFFIX` -- lecture comprise, partout). Chaque constante porte sa raison.

Aucune dependance : `json`, `os`, `sys`. Le hook tourne avec n'importe quel
Python, sans l'environnement virtuel du projet.

Contrat d'un hook PreToolUse : l'evenement arrive en JSON sur stdin, et une
sortie JSON avec `permissionDecision: "deny"` bloque l'appel.
"""

from __future__ import annotations

import json
import os
import sys

#: Outil -> nom du parametre qui porte le chemin a confiner. Un outil absent de
#: cette table n'est pas concerne : le hook le laisse passer sans decision.
PATH_KEYS = {
    "Read": "file_path",
    "Write": "file_path",
    "Edit": "file_path",
    "MultiEdit": "file_path",
    "NotebookEdit": "notebook_path",
    "Glob": "path",
    "Grep": "path",
}

#: Outils qui **ecrivent**. Le refus ci-dessous ne porte que sur eux : lire un
#: hook ou un `settings.json` reste utile, sans danger, et souvent necessaire
#: pour repondre a « qu'est-ce qui est en vigueur ici ? ».
WRITE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})

#: Ce qui porte la politique de securite elle-meme, relatif a la racine du
#: projet : les hooks qui confinent, les fichiers qui les declarent, la
#: declaration du serveur MCP, et la charge utile de la passerelle.
#:
#: `.github/` en est volontairement absent : il porte de la prose (les
#: instructions Copilot) et, dans un depot invite, ses workflows d'integration
#: continue, qui ne sont pas notre affaire. Interdire un dossier entier parce
#: qu'un fichier de consignes y vit serait de la surenchere.
POLICY_PATHS = (".claude", ".vibe", ".vscode", ".mcp.json", ".ai_wrapper")

#: Fichiers porteurs de secrets, reconnus par leur **nom** et non par leur
#: emplacement : un `.env` vit a la racine, dans un sous-dossier de service, ou
#: a cote d'un docker-compose. Une liste de chemins comme `POLICY_PATHS` les
#: manquerait tous sauf un.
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
#: demande**. Un `Grep` lance sur tout le projet ne nomme pas `.env` dans ses
#: parametres et peut donc encore en faire apparaitre des lignes dans ses
#: resultats. Sceller ce cas demanderait un filtrage des *sorties*, qu'un hook
#: `PreToolUse` ne voit pas. Ce qui est solide ici, c'est le refus d'ecriture
#: -- donc l'impossibilite pour l'agent d'y deposer sa propre dispense -- et le
#: refus de l'acces direct.
SECRET_SUFFIX = ".env"

#: Marqueur ecrit par l'installeur dans un depot invite. Sa presence distingue
#: une passerelle **installee** d'une passerelle **en cours de developpement**.
#:
#: Dans le depot d'`ai_wrapper` lui-meme il est absent, et c'est voulu :
#: modifier les hooks, les gabarits et les sources **est** le travail qu'on y
#: fait. Ailleurs, il n'existe aucune raison legitime pour qu'un agent reecrive
#: le garde-fou qui le gouverne.
INSTALL_MARKER = (".ai_wrapper", ".installed")

POLICY_REASON = (
    "Ecriture refusee : ce chemin porte la politique de securite du projet.\n"
    "  demande : {raw}\n"
    "  protege : {entree}\n"
    "Les hooks de confinement, les fichiers qui les declarent et la charge "
    "utile de la passerelle ne se modifient pas depuis l'agent qu'ils "
    "gouvernent. La lecture reste ouverte : tu peux verifier ce qui est en "
    "vigueur. Si un changement y est necessaire, dis-le a l'utilisateur en "
    "expliquant lequel et pourquoi -- c'est a lui de le faire, hors session."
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
    "ailleurs, passe par la passerelle : `mcp__aiw__workspace_read_text`, "
    "`mcp__aiw__excel_read` ou `mcp__aiw__word_read`. Elles s'appliquent au "
    "dossier que l'utilisateur a choisi lui-meme et laissent une trace dans le "
    "journal d'audit. Si ce dossier n'est pas le bon, demande a l'utilisateur "
    "d'appeler `mcp__aiw__workspace_select`."
)


def project_root() -> str:
    """Racine autorisee pour les outils natifs.

    `CLAUDE_PROJECT_DIR` est publie aux hooks par Claude Code. Le repli sur le
    dossier courant vaut pour les cas ou la variable n'est pas transmise : c'est
    le meme dossier en pratique, et un repli sur une racine plus large serait
    une porte ouverte.
    """
    return os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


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
    dans le projet et pointant sur `.claude/` passerait le controle.
    """
    for entree in POLICY_PATHS:
        if is_within(target, os.path.realpath(os.path.join(root, entree))):
            return entree
    return None


def deny(reason: str) -> None:
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        },
        sys.stdout,
    )
    sys.stdout.write("\n")


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0  # aucune decision : le flux de permission normal s'applique

    key = PATH_KEYS.get(event.get("tool_name"))
    if key is None:
        return 0

    raw = (event.get("tool_input") or {}).get(key)
    if not isinstance(raw, str) or not raw.strip():
        # `Glob` et `Grep` sans `path` travaillent sur le dossier courant, donc
        # dans le projet. Rien a refuser.
        return 0

    root = project_root()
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
