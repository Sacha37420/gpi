#!/usr/bin/env python3
"""Ecrit les chemins d'interpreteur dans les fichiers de configuration.

Ces fichiers contiennent un chemin qui depend de la machine, et aucun ne peut
etre versionne correctement :

* ``.mcp.json``            -- comment Claude Code lance le serveur ``aiw`` ;
* ``.vscode/mcp.json``     -- idem pour VS Code / Copilot ;
* ``.claude/settings.json``-- l'interpreteur qui execute les hooks Claude Code ;
* ``.vibe/config.toml``    -- idem pour Mistral Vibe, cote serveur MCP, plus les
  quatre blocs ``allowlist`` qui portent le chemin du projet, plus les tables
  ``[tools.aiw_*]`` que le gabarit declare et que le fichier n'a pas encore ;
* ``.vibe/hooks.toml``     -- l'interpreteur (et le chemin absolu du script)
  des hooks Vibe.

Les hooks etaient lances
par ``python`` tout court : sur une Debian ou une Ubuntu, ou seul ``python3``
existe, la commande echoue. Or **un hook qui echoue au lancement ne bloque
rien** -- seuls un ``exit 2`` ou une sortie JSON ``deny`` bloquent. Le
confinement des outils fichiers serait donc silencieusement absent. Ecrire le
chemin resolu supprime cette classe de panne.

Le script est **idempotent** : le relancer apres un deplacement du depot remet
les bons chemins, et ne touche a rien si tout est deja correct. Il ne depend que
de la bibliotheque standard, pour pouvoir tourner avant meme l'installation.

Usage :
    python .ai_wrapper/scripts/configure.py [--python <chemin>] [--check]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

#: Racine du **depot**, pas de la charge utile : ce script vit dans
#: `.ai_wrapper/scripts/`, donc deux crans sous la racine. C'est bien la racine
#: qu'il faut, puisque les cinq fichiers qu'il ecrit vivent dans des dossiers
#: imposes par un outil tiers (`.claude/`, `.vscode/`, `.vibe/`, `.mcp.json`)
#: qui, eux, ne peuvent pas descendre dans `.ai_wrapper/`.
ROOT = Path(__file__).resolve().parents[2]

#: Emplacements ou chercher l'environnement virtuel, dans l'ordre. Le premier
#: est celui d'une installation integree a un depot invite : l'environnement de
#: la passerelle y vit sous `.ai_wrapper/`, pour ne pas se confondre avec celui
#: du projet hote. Le second est la disposition historique, a la racine.
_VENVS = (".ai_wrapper/.venv", ".venv")


def venv_python(root: Path) -> Path:
    """Chemin de l'interpreteur de l'environnement virtuel du depot.

    Rend le premier interpreteur qui existe reellement. Quand aucun n'existe,
    rend celui de la disposition historique (`.venv` a la racine) : c'est ce
    que `main` affichera dans son message d'introuvable, et c'est l'endroit ou
    quelqu'un qui suit le README aura cree son environnement.
    """
    suffixe = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
    candidats = [root.joinpath(*venv.split("/"), *suffixe) for venv in _VENVS]
    return next((c for c in candidats if c.exists()), candidats[-1])


def load(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"[!!] {path} est illisible : {exc}") from exc
    return data if isinstance(data, dict) else {}


def save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def set_in(data: dict, keys: list[str], value: object) -> bool:
    """Pose `value` au bout du chemin `keys`. Renvoie True si quelque chose a change."""
    node = data
    for key in keys[:-1]:
        child = node.get(key)
        if not isinstance(child, dict):
            child = {}
            node[key] = child
        node = child
    if node.get(keys[-1]) == value:
        return False
    node[keys[-1]] = value
    return True


#: (fichier de configuration, gabarit versionne qui le recree). Ces cinq
#: fichiers portent des chemins absolus propres a la machine et sont donc hors
#: du depot ; leur contenu de reference, lui, est versionne dans
#: `.ai_wrapper/scripts/templates/` et se relit en revue. La politique suit
#: donc le clone ; ce sont ses chemins qui ne le suivent plus.
SEEDS: tuple[tuple[str, str], ...] = (
    (".mcp.json", "mcp.json"),
    (".vscode/mcp.json", "vscode-mcp.json"),
    (".claude/settings.json", "claude-settings.json"),
    (".vibe/config.toml", "vibe-config.toml"),
    (".vibe/hooks.toml", "vibe-hooks.toml"),
)


def templates_dir(root: Path) -> Path:
    return root / ".ai_wrapper" / "scripts" / "templates"


def seed_from_templates(root: Path) -> list[str]:
    """Recree les fichiers de configuration absents a partir de leur gabarit.

    Un fichier deja present n'est **jamais** ecrase : il porte peut-etre des
    reglages que quelqu'un a ajoutes a la main, et le gabarit ne sait rien
    d'eux. On ne comble que ce qui manque -- typiquement au premier lancement
    apres un clone, ou ces fichiers n'existent pas puisqu'ils ne sont pas
    versionnes.

    Les chemins de la machine sont ecrits juste apres, par les trois fonctions
    `configure_*` : le gabarit ne fournit que la structure et la politique.
    """
    crees: list[str] = []
    for relatif, gabarit in SEEDS:
        cible = root / relatif
        source = templates_dir(root) / gabarit
        if cible.exists() or not source.is_file():
            continue
        cible.parent.mkdir(parents=True, exist_ok=True)
        cible.write_bytes(source.read_bytes())
        crees.append(relatif)
    return crees


def missing_files(root: Path) -> list[str]:
    """Fichiers de configuration absents que les gabarits sauraient recreer."""
    return [
        relatif
        for relatif, gabarit in SEEDS
        if not (root / relatif).exists() and (templates_dir(root) / gabarit).is_file()
    ]


def configure_mcp(root: Path, interpreter: str) -> list[str]:
    """Declaration du serveur pour Claude Code et pour VS Code."""
    changes: list[str] = []

    claude = root / ".mcp.json"
    data = load(claude)
    touched = set_in(data, ["mcpServers", "aiw", "command"], interpreter)
    touched |= set_in(data, ["mcpServers", "aiw", "args"], ["-m", "aiw"])
    data.setdefault("mcpServers", {}).setdefault("aiw", {}).setdefault("env", {})
    if touched:
        save(claude, data)
        changes.append(".mcp.json")

    vscode = root / ".vscode" / "mcp.json"
    data = load(vscode)
    touched = set_in(data, ["servers", "aiw", "type"], "stdio")
    touched |= set_in(data, ["servers", "aiw", "command"], interpreter)
    touched |= set_in(data, ["servers", "aiw", "args"], ["-m", "aiw"])
    if touched:
        save(vscode, data)
        changes.append(".vscode/mcp.json")

    return changes


#: Isole le segment quote qui porte le chemin du script dans une commande de
#: hook Claude Code -- reconnaissable a `.claude/hooks/`, present nulle part
#: ailleurs dans la commande. Sert d'ancre stable pour reconstruire la
#: commande en entier, quel que soit ce qui la precede (un `python` nu, un
#: interpreteur deja quote, ou plusieurs par suite d'une execution anterieure
#: bogee de cette meme fonction).
_HOOK_SCRIPT_ARG = re.compile(r'"([^"]*\.claude/hooks/[^"]*)"')


def scripts_du_gabarit(root: Path) -> dict[str, str]:
    """`matcher` -> chemin de script attendu, lu dans le gabarit.

    Le gabarit est la reference de **structure** ; ce script-ci n'ecrit que des
    chemins de machine. Sans cette lecture, un hook **renomme** resterait
    declare sous son ancien nom : la fonction reposait jusqu'ici le chemin
    capture tel quel, donc elle reparait un `.venv` deplace mais pas un fichier
    renomme -- et un hook dont le script a disparu fait sortir Python en 2, ce
    qui bloque tous les outils gouvernes par ce hook.

    Le `matcher` sert de cle parce qu'il dit **ce que le hook gouverne**, seul
    renseignement qui ne bouge pas quand le fichier change de nom. Un `matcher`
    absent du gabarit -- quelqu'un a ajoute son propre hook -- ne correspond a
    rien et son chemin est laisse intact : on ne reecrit que ce qu'on connait.
    """
    gabarit = load(templates_dir(root) / "claude-settings.json")
    entries = gabarit.get("hooks", {}).get("PreToolUse", [])
    attendus: dict[str, str] = {}
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("matcher"), str):
            continue
        for hook in entry.get("hooks", []) or []:
            command = hook.get("command") if isinstance(hook, dict) else None
            trouve = _HOOK_SCRIPT_ARG.search(command) if isinstance(command, str) else None
            if trouve:
                attendus[entry["matcher"]] = trouve.group(1)
    return attendus


def commande_attendue(entry: dict, hook: dict, interpreter: str, attendus: dict[str, str]) -> str | None:
    """La commande que ce hook devrait porter, ou None s'il n'est pas concerne.

    Partagee par `configure_hooks` et `_pending` a dessein : deux copies de
    cette regle finiraient par diverger, et `--check` declarerait alors a jour
    une installation que l'ecriture aurait changee.
    """
    command = hook.get("command")
    if not isinstance(command, str) or ".claude/hooks/" not in command:
        return None
    match = _HOOK_SCRIPT_ARG.search(command)
    if not match:
        return None
    # Le chemin du gabarit s'exprime avec `${CLAUDE_PROJECT_DIR}`, resolu par
    # Claude Code : il reste donc valable si le depot est deplace, et c'est
    # pourquoi on le recopie tel quel au lieu de le rendre absolu.
    #
    # `isinstance` avant le `get` : un `matcher` non textuel dans un fichier
    # abime ferait lever `TypeError` a la recherche d'une cle non hachable, et
    # ce script doit rendre un diagnostic, pas une trace d'exception.
    matcher = entry.get("matcher")
    script = (attendus.get(matcher) if isinstance(matcher, str) else None) or match.group(1)
    return f'"{interpreter}" "{script}"'


def configure_hooks(root: Path, interpreter: str) -> list[str]:
    """Interpreteur **et** chemin de script des hooks `PreToolUse`.

    Deux derives sont corrigees, et elles n'ont pas la meme origine :
    l'interpreteur, qui depend de la machine, et le nom du script, qui depend
    de la version de la passerelle. La seconde ne l'etait pas jusqu'ici.

    La commande est **reconstruite en entier** a partir du seul segment
    portant le script, plutot que d'etre editee par prefixe : un decoupage par
    prefixe suppose implicitement que la commande existante ne contient qu'un
    seul programme, ce qui n'est plus vrai des la deuxieme execution si le
    programme est lui-meme quote (le cas courant, un chemin Windows contenant
    des espaces). Reconstruire depuis l'ancre est idempotent par construction,
    et repare une commande deja corrompue par cette hypothese.
    """
    settings_path = root / ".claude" / "settings.json"
    data = load(settings_path)
    entries = data.get("hooks", {}).get("PreToolUse", [])
    if not isinstance(entries, list):
        return []

    attendus = scripts_du_gabarit(root)
    changed = False
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        for hook in entry.get("hooks", []) or []:
            if not isinstance(hook, dict):
                continue
            nouveau = commande_attendue(entry, hook, interpreter, attendus)
            if nouveau is not None and nouveau != hook.get("command"):
                hook["command"] = nouveau
                changed = True

    if changed:
        save(settings_path, data)
        return [".claude/settings.json"]
    return []


def hooks_manquants(root: Path) -> list[str]:
    """Scripts de hook declares dans la configuration mais absents du disque.

    Ce script-ci recree les fichiers de configuration, pas les scripts qu'ils
    appellent : ceux-la doivent suivre le clone. Quand le `.gitignore` de
    l'hote les en empeche -- un projet qui ignore `.claude/` en entier --, la
    configuration est complete et **chaque** outil gouverne est bloque : Python
    sort en 2 sur un fichier introuvable, et c'est le code qui fait refuser
    l'appel par Claude Code. Aucune autre verification ne le voyait.
    """
    racine = Path(os.path.realpath(root)).as_posix()
    manquants: list[str] = []

    def noter(script: str) -> None:
        if not Path(script).is_file():
            manquants.append(script[len(racine) + 1 :] if script.startswith(racine + "/") else script)

    entries = load(root / ".claude" / "settings.json").get("hooks", {}).get("PreToolUse", [])
    for entry in entries if isinstance(entries, list) else []:
        for hook in (entry.get("hooks", []) or []) if isinstance(entry, dict) else []:
            command = hook.get("command") if isinstance(hook, dict) else None
            trouve = _HOOK_SCRIPT_ARG.search(command) if isinstance(command, str) else None
            if trouve:
                noter(trouve.group(1).replace("${CLAUDE_PROJECT_DIR}", racine))

    if (root / ".vibe" / "hooks.toml").exists():
        for script in _chemins_hooks_vibe(root):
            noter(script)

    return list(dict.fromkeys(manquants))


def _signaler_hooks_manquants(manquants: list[str]) -> None:
    print(f"[!!] {len(manquants)} script(s) de hook declare(s) mais absent(s) :")
    for manquant in manquants:
        print(f"     {manquant}")
    print("     Tant qu'ils manquent, l'agent voit ses outils fichiers REFUSES.")
    print("     Ils doivent etre versionnes : verifiez que le .gitignore du projet ne")
    print("     les ignore pas (`git check-ignore -v <chemin>`), puis recuperez-les")
    print("     depuis la machine d'installation, ou relancez integrate.py --update")
    print("     depuis le depot source d'ai_wrapper.")


def _chemins_hooks_vibe(root: Path) -> tuple[str, str]:
    """(block_shell, confine_files) resolus, en barres obliques.

    Factorise parce que `configure_vibe` et `_pending` calculent exactement les
    memes deux chemins : deux copies finiraient par diverger, et `--check`
    declarerait alors a jour une installation que l'ecriture aurait changee.
    """
    hooks = root / ".vibe" / "hooks"
    return (
        Path(os.path.realpath(hooks / "ai_wrapper_block_shell.py")).as_posix(),
        Path(os.path.realpath(hooks / "ai_wrapper_confine_files.py")).as_posix(),
    )


def _replace_toml_command(text: str, anchor: str, new_command: str) -> tuple[str, bool]:
    """Reecrit la valeur du premier `command = "..."` qui suit `anchor`.

    Pas de bibliotheque TOML dans la stdlib pour ecrire (seulement lire, et
    encore, a partir de 3.11) : on s'appuie sur le fait que les gabarits
    `.vibe/*.toml` de ce depot sont figes et entierement sous notre controle,
    donc reperables par une regex ancree sur le couple `[[table]]` / `name`.
    `(?:(?!\\n[ \\t]*\\n|\\n\\[\\[)[\\s\\S])*?` avance caractere par caractere
    sans franchir de ligne vide ni un nouvel en-tete `[[...]]`, ce qui borne la
    recherche au bloc courant.
    """
    # `"(?:\\.|[^"\\])*"` -- une chaine TOML basique complete, guillemets
    # echappes compris (`\"`). `[^"]*` seul s'arreterait au premier `\"`
    # rencontre, puisqu'il ne sait pas qu'il est precede d'un antislash.
    pattern = re.compile(
        rf'({anchor}(?:(?!\n[ \t]*\n|\n\[\[)[\s\S])*?\bcommand\s*=\s*)"(?:\\.|[^"\\])*"'
    )
    new_value = json.dumps(new_command)
    new_text, count = pattern.subn(lambda m: m.group(1) + new_value, text, count=1)
    return new_text, count > 0 and new_text != text


#: Les quatre blocs `[tools.<outil>] allowlist = [...]` de `.vibe/config.toml`.
#: `[^\]]*` suffit a delimiter le tableau parce que les gabarits de ce depot sont
#: figes et ne contiennent que des chemins -- aucun `]` ne s'y trouve.
_ALLOWLIST_BLOCK = re.compile(
    r"(\[tools\.(?:read_file|write_file|edit|grep)\]\s*\nallowlist\s*=\s*)\[[^\]]*\]"
)


def _allowlist_literal(project_root: str) -> str:
    """Le tableau `allowlist` pour ce projet, en chaines TOML **litterales**.

    Litterales (apostrophes simples) et non basiques : un chemin Windows est
    plein d'antislash, qui seraient des echappements dans une chaine basique.
    Le revers est qu'une chaine litterale ne peut contenir aucune apostrophe --
    d'ou le refus plus bas plutot qu'un fichier faux.
    """
    if "'" in project_root:
        raise SystemExit(
            f"[!!] Le chemin du projet contient une apostrophe : {project_root}\n"
            "     Il ne peut pas s'ecrire dans une chaine TOML litterale, et une "
            "chaine basique casserait les antislash de Windows.\n"
            "     Deplacez le depot dans un chemin sans apostrophe."
        )
    separateur = os.sep
    entrees = [project_root, f"{project_root}{separateur}*", f"{project_root}{separateur}**"]
    return "[\n" + "".join(f"    '{entree}',\n" for entree in entrees) + "]"


def _replace_allowlists(text: str, project_root: str) -> tuple[str, bool]:
    """Reecrit les quatre `allowlist` avec le chemin du projet."""
    valeur = _allowlist_literal(project_root)
    new_text, count = _ALLOWLIST_BLOCK.subn(lambda m: m.group(1) + valeur, text)
    return new_text, count > 0 and new_text != text


#: Les tables `[tools.aiw_*]` de `.vibe/config.toml`, une par outil expose.
#: Restreint au prefixe `aiw_` a dessein : les quatre outils fichiers NATIFS
#: (`read_file`, `write_file`, `edit`, `grep`) portent un `allowlist` et non un
#: `permission`, et se regenerent par `_replace_allowlists`. Les ajouter ici
#: leur ecrirait un `permission = "always"` qui n'a aucun sens pour eux.
_TOOL_TABLE = re.compile(r"^\[tools\.(aiw_[a-z_0-9]+)\]", re.M)

#: Ou inserer les tables manquantes : juste avant le bloc des outils natifs,
#: pour que la liste `aiw` reste d'un seul tenant a la relecture. A defaut, en
#: fin de fichier -- TOML se moque de l'ordre des tables, seul l'oeil y gagne.
_EXPERIMENTAL_MARKER = "# ============================================================ EXPERIMENTAL"

_AJOUT_ENTETE = """\
# --- outils ajoutes par scripts/configure.py ---
#
# Livres apres la redaction de ce fichier, et ajoutes ici par le script parce
# qu'un outil absent retomberait sur « ask » sans que rien ne le signale. Meme
# politique que les autres : `aiw` porte lui-meme la validation, un second
# prompt cote IDE serait redondant.

"""


def outils_du_gabarit(root: Path) -> list[str]:
    """Les outils `aiw` que le gabarit Vibe declare, dans son ordre d'ecriture.

    Le gabarit est la reference, et il n'y a pas de raison d'en chercher une
    autre : `test_configure.py` verifie qu'il declare **tous** les noms passes a
    `@guarded()`. S'y adosser evite de redire ici le motif qui lit les sources,
    et donc d'avoir deux listes a maintenir -- ce que ce fichier passe son temps
    a eviter par ailleurs.
    """
    gabarit = templates_dir(root) / "vibe-config.toml"
    if not gabarit.is_file():
        return []
    return _TOOL_TABLE.findall(gabarit.read_text(encoding="utf-8"))


def _ajouter_outils_manquants(text: str, attendus: list[str]) -> tuple[str, list[str]]:
    """Ajoute les tables `[tools.aiw_*]` absentes, sans toucher aux presentes.

    Sans cela, un outil livre apres l'installation reste absent du fichier
    **indefiniment** : `seed_from_templates` saute un fichier existant, et les
    deux autres reecritures ne touchent qu'au `command` et aux `allowlist`.
    Aucun chemin ne propageait donc une nouvelle famille vers une installation
    en place. L'outil retombait sur « ask » et demandait une confirmation a
    chaque appel, sans que rien ne le signale -- exactement la panne muette que
    le reste de ce fichier existe pour eviter. C'est arrive a `analysis_*`,
    puis a `office_*`, puis a `figure_*` et `issue_*` : 54 outils d'un coup.

    **Additif uniquement**, et c'est ce qui rend l'operation sure : une table
    deja presente peut porter un `permission` que quelqu'un a choisi -- un
    `"ask"` delibere sur un outil precis -- et le gabarit ne sait rien de ce
    choix. On ne comble que le vide, meme regle que `seed_from_templates`, un
    cran plus fin.

    Le filtre sur `aiw_` est repete ici alors qu'`outils_du_gabarit` l'applique
    deja, et ce n'est pas une precaution de style : ecrire
    `permission = "always"` sous `[tools.write_file]` **auto-approuverait**
    l'outil d'ecriture natif, soit l'exact inverse du confinement que le bloc
    `allowlist` cherche a poser. Une fonction qui ecrit une politique ne doit
    pas dependre de son appelant pour ne pas ecrire la mauvaise.
    """
    presents = set(_TOOL_TABLE.findall(text))
    manquants = [nom for nom in attendus if nom.startswith("aiw_") and nom not in presents]
    if not manquants:
        return text, []

    ajout = _AJOUT_ENTETE + "".join(
        f'[tools.{nom}]\npermission = "always"\n\n' for nom in manquants
    )
    marqueur = text.find(_EXPERIMENTAL_MARKER)
    if marqueur == -1:
        return text.rstrip("\n") + "\n\n\n" + ajout.rstrip("\n") + "\n", manquants
    return text[:marqueur] + ajout + "\n" + text[marqueur:], manquants


def configure_vibe(root: Path, interpreter: str) -> list[str]:
    """Interpreteur, chemins de script et `allowlist` pour Mistral Vibe.

    Miroir de `configure_mcp` + `configure_hooks`, mais en TOML : le serveur
    MCP dans `.vibe/config.toml`, les deux hooks `pre_tool` dans
    `.vibe/hooks.toml`. Le chemin du projet est passe en argument au hook de
    confinement (voir `.vibe/hooks/ai_wrapper_confine_files.py`) plutot que de dependre
    d'une variable d'environnement equivalente a `CLAUDE_PROJECT_DIR`, dont
    l'existence cote Vibe n'est pas confirmee.

    `config.toml` est lu et ecrit **une seule fois** bien qu'il porte deux
    reglages a corriger : deux passes se relisant l'une l'autre finiraient par
    perdre la premiere correction le jour ou l'ordre changerait.
    """
    changes: list[str] = []
    project_root = Path(os.path.realpath(root)).as_posix()

    config_path = root / ".vibe" / "config.toml"
    if config_path.exists():
        text = config_path.read_text(encoding="utf-8")
        text, touched = _replace_toml_command(
            text, r'\[\[mcp_servers\]\]\s*\nname\s*=\s*"aiw"', interpreter
        )
        # Chemin natif ici, et non en barres obliques : `allowlist` est compare
        # par Vibe a des chemins tels que le systeme les ecrit.
        text, touched_allowlist = _replace_allowlists(text, os.path.realpath(root))
        text, ajoutes = _ajouter_outils_manquants(text, outils_du_gabarit(root))
        if touched or touched_allowlist or ajoutes:
            config_path.write_text(text, encoding="utf-8")
            detail = f" (+{len(ajoutes)} outil(s) : {', '.join(ajoutes)})" if ajoutes else ""
            changes.append(".vibe/config.toml" + detail)

    hooks_path = root / ".vibe" / "hooks.toml"
    if hooks_path.exists():
        text = hooks_path.read_text(encoding="utf-8")
        block_shell, confine_files = _chemins_hooks_vibe(root)

        touched_any = False
        text, touched = _replace_toml_command(
            text,
            r'\[\[hooks\]\]\s*\nname\s*=\s*"aiw_block_shell"',
            f'"{interpreter}" "{block_shell}"',
        )
        touched_any |= touched
        text, touched = _replace_toml_command(
            text,
            r'\[\[hooks\]\]\s*\nname\s*=\s*"aiw_confine_files"',
            f'"{interpreter}" "{confine_files}" "{project_root}"',
        )
        touched_any |= touched

        if touched_any:
            hooks_path.write_text(text, encoding="utf-8")
            changes.append(".vibe/hooks.toml")

    return changes


# ------------------------------------------------- approbation du dossier Vibe
#
# Mistral Vibe ne charge la configuration `.vibe/` d'un depot que si son dossier
# figure dans la liste `trusted` de `~/.vibe/trusted_folders.toml`. Sans cela :
# ni hooks de confinement, ni `disabled_tools`, et pas meme la declaration du
# serveur MCP -- l'agent tourne avec tous ses outils natifs et aucune
# passerelle, sans que rien ne le signale. La panne echoue donc *ouverte*, ce
# qui est la pire forme possible pour un dispositif de securite.
#
# Ce qui rend le controle indispensable : **un dossier inconnu n'est pas soumis
# a l'utilisateur, il est inscrit d'office dans `untrusted`**. Aucune fenetre ne
# reviendra proposer de revenir dessus. Sans le present controle, une
# installation peut donc paraitre reussie et n'appliquer strictement aucune des
# regles du depot.
#
# L'approbation n'est jamais accordee d'office : elle se demande, et le defaut
# est le refus. C'est la meme posture que pour le choix du dossier de travail --
# elle n'appartient qu'a la personne devant la machine.

TRUST_FILE = Path.home() / ".vibe" / "trusted_folders.toml"

_TRUST_EXPLICATION = """
Mistral Vibe n'applique la configuration de securite de ce depot -- confinement
des outils fichiers, retrait du terminal integre, declaration du serveur aiw --
que si son dossier est approuve. Vibe ne pose jamais la question lui-meme : un
dossier inconnu est refuse en silence, et la configuration reste inerte.

  fichier concerne    : {fichier}
  dossier a approuver : {dossier}
  etat actuel         : {etat}

Approuver autorise Vibe a lire `.vibe/config.toml`. Ce fichier retire le
terminal integre et les acces reseau directs, mais accorde aussi la lecture
sans confirmation a onze outils `aiw` en lecture seule.

Refuser laisse l'installation pleinement utilisable sous Claude Code, et sans
effet sous Vibe. Vous pourrez revenir dessus avec :
    python .ai_wrapper/scripts/configure.py --trust-vibe
"""

_ETATS = {
    "approuve": "deja approuve",
    "refuse": "refuse (inscrit dans `untrusted`)",
    "inconnu": "inconnu de Vibe (sera refuse d'office a la prochaine ouverture)",
}


def dossier_vibe(root: Path) -> str:
    """Chemin que Vibe inscrit dans ses listes : le sous-dossier `.vibe`.

    C'est la forme observee dans un fichier ecrit par Vibe lui-meme, avec les
    separateurs natifs -- pas la racine du depot.
    """
    return os.path.realpath(root / ".vibe")


def _meme_dossier(a: str, b: str) -> bool:
    """Comparaison insensible a la casse sous Windows, comme les hooks."""
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def _lire_liste(texte: str, nom: str) -> list[str]:
    motif = re.compile(re.escape(nom) + r"\s*=\s*\[(.*?)\]", re.S)
    trouve = motif.search(texte)
    if not trouve:
        return []
    # Les chaines TOML de base partagent les regles d'echappement du JSON.
    return [json.loads(t) for t in re.findall(r'"(?:[^"\\]|\\.)*"', trouve.group(1))]


def _cles_inconnues(texte: str) -> list[str]:
    """Cles de premier niveau autres que les deux attendues.

    Si Vibe en ajoute un jour, mieux vaut ne pas reecrire le fichier : on
    perdrait ce qu'on ne sait pas relire.
    """
    return sorted(
        {
            m.group(1)
            for m in re.finditer(r"^\s*([A-Za-z_][A-Za-z0-9_-]*)\s*=", texte, re.M)
            if m.group(1) not in ("trusted", "untrusted")
        }
    )


def etat_trust(root: Path) -> str:
    """Un de : `vibe-absent`, `illisible`, `approuve`, `refuse`, `inconnu`."""
    if not TRUST_FILE.parent.exists():
        return "vibe-absent"
    if not TRUST_FILE.exists():
        return "inconnu"
    try:
        texte = TRUST_FILE.read_text(encoding="utf-8")
    except OSError:
        return "illisible"
    if _cles_inconnues(texte):
        return "illisible"
    cible = dossier_vibe(root)
    if any(_meme_dossier(x, cible) for x in _lire_liste(texte, "trusted")):
        return "approuve"
    if any(_meme_dossier(x, cible) for x in _lire_liste(texte, "untrusted")):
        return "refuse"
    return "inconnu"


def _rendre_trust(trusted: list[str], untrusted: list[str]) -> str:
    def bloc(nom: str, valeurs: list[str]) -> str:
        if not valeurs:
            return f"{nom} = []\n"
        # `json.dumps` echappe les antislash de la meme facon que TOML.
        lignes = "".join(f"    {json.dumps(v)},\n" for v in valeurs)
        return f"{nom} = [\n{lignes}]\n"

    return bloc("trusted", trusted) + bloc("untrusted", untrusted)


def _ecrire_trust(root: Path) -> Path | None:
    """Approuve le dossier. Rend le chemin de la sauvegarde, ou None."""
    cible = dossier_vibe(root)
    texte = TRUST_FILE.read_text(encoding="utf-8") if TRUST_FILE.exists() else ""

    trusted = [x for x in _lire_liste(texte, "trusted") if not _meme_dossier(x, cible)]
    trusted.append(cible)
    # Retire des deux cotes : laisser l'entree dans `untrusted` reviendrait a
    # parier sur la liste qui l'emporte, et ce pari n'est pas documente.
    untrusted = [x for x in _lire_liste(texte, "untrusted") if not _meme_dossier(x, cible)]

    sauvegarde = None
    if TRUST_FILE.exists():
        sauvegarde = TRUST_FILE.with_name(TRUST_FILE.name + ".aiw-bak")
        sauvegarde.write_text(texte, encoding="utf-8")

    TRUST_FILE.parent.mkdir(parents=True, exist_ok=True)
    TRUST_FILE.write_text(_rendre_trust(trusted, untrusted), encoding="utf-8")
    return sauvegarde


def _demander_accord() -> bool:
    """Defaut : non. Hors terminal, on ne demande pas et on n'approuve pas."""
    if not (sys.stdin and sys.stdin.isatty()):
        print("[--] pas de terminal interactif : approbation non demandee.")
        return False
    try:
        reponse = input("Approuver ce dossier dans Mistral Vibe ? [o/N] ")
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return reponse.strip().lower() in ("o", "oui", "y", "yes")


def approuver_dossier_vibe(root: Path, accord: str | None) -> None:
    """Demande l'approbation du dossier, et l'inscrit si elle est donnee.

    `accord` vaut `"oui"` ou `"non"` quand la ligne de commande a tranche,
    `None` quand il faut poser la question.
    """
    etat = etat_trust(root)

    if etat == "vibe-absent":
        print("[--] Mistral Vibe ne semble pas installe (aucun ~/.vibe).")
        print("     Relancez ce script apres son premier lancement.")
        return

    if etat == "approuve":
        print("[ok] dossier approuve dans Mistral Vibe.")
        return

    if etat == "illisible":
        print(f"[!!] {TRUST_FILE} est illisible ou porte des cles inattendues.")
        print("     Approbation a faire a la main, ou via `/trust` dans Vibe.")
        return

    if accord == "non":
        print("[--] approbation Vibe passee (--no-trust-vibe).")
        return

    if accord != "oui":
        print(
            _TRUST_EXPLICATION.format(
                fichier=TRUST_FILE,
                dossier=dossier_vibe(root),
                etat=_ETATS.get(etat, etat),
            )
        )
        if not _demander_accord():
            print()
            print("[--] dossier NON approuve : sous Vibe, l'installation est inerte.")
            print("     Ni hooks, ni retrait du terminal, ni serveur aiw.")
            print("     Pour l'activer plus tard : python .ai_wrapper/scripts/configure.py --trust-vibe")
            return

    try:
        sauvegarde = _ecrire_trust(root)
    except OSError as exc:
        print(f"[!!] ecriture impossible dans {TRUST_FILE} : {exc}")
        return

    print(f"[ok] dossier approuve : {dossier_vibe(root)}")
    print(f"     inscrit dans {TRUST_FILE}")
    if sauvegarde:
        print(f"     sauvegarde de l'etat precedent : {sauvegarde}")
    print("     Rouvrez le projet dans Vibe pour que la configuration se charge.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Ecrit les chemins d'interpreteur locaux.")
    parser.add_argument(
        "--python",
        dest="interpreter",
        default=None,
        help="Interpreteur a inscrire. Defaut : celui de .venv, sinon celui qui execute ce script.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="N'ecrit rien ; sort en 1 si un fichier devait etre modifie, "
             "ou si le dossier n'est pas approuve dans Mistral Vibe.",
    )
    accord = parser.add_mutually_exclusive_group()
    accord.add_argument(
        "--trust-vibe",
        action="store_true",
        help="Approuve le dossier dans Mistral Vibe sans poser la question.",
    )
    accord.add_argument(
        "--no-trust-vibe",
        action="store_true",
        help="Ne pose pas la question et n'approuve rien (installation automatisee).",
    )
    args = parser.parse_args()

    if args.interpreter:
        chosen = Path(args.interpreter)
    elif venv_python(ROOT).exists():
        chosen = venv_python(ROOT)
    else:
        chosen = Path(sys.executable)

    # Chemin absolu, en barres obliques : accepte par Windows comme par POSIX, et
    # sans echappement dans le JSON.
    #
    # `abspath` et non `realpath` : seule la normalisation est voulue ici, pas la
    # dereference des liens. Sous Linux et macOS, `python -m venv` pose
    # `.venv/bin/python` comme un **lien** vers l'interpreteur de base ; le
    # resoudre inscrirait ce dernier, c'est-a-dire un Python prive du
    # `site-packages` du venv -- donc sans `aiw`. Le serveur MCP mourait alors sur
    # `ModuleNotFoundError` avant tout dialogue, et l'hote n'en montrait qu'un
    # `Connection closed`. Sous Windows le defaut ne se voyait pas : `venv` y
    # **copie** `python.exe` au lieu de le lier, et `realpath` le rendait
    # inchange.
    interpreter = Path(os.path.abspath(chosen)).as_posix()

    if not Path(interpreter).exists():
        print(f"[!!] Interpreteur introuvable : {interpreter}")
        return 2

    if args.check:
        besoin = _pending(ROOT, interpreter)
        etat = etat_trust(ROOT)
        manquants = hooks_manquants(ROOT)
        if besoin:
            print("[--] a reconfigurer : " + ", ".join(besoin))
        if manquants:
            _signaler_hooks_manquants(manquants)
        if etat in ("refuse", "inconnu"):
            print(f"[--] dossier non approuve dans Mistral Vibe ({_ETATS[etat]}) :")
            print("     la configuration .vibe/ n'y est pas chargee du tout.")
        if besoin or manquants or etat in ("refuse", "inconnu"):
            return 1
        print("[ok] configuration a jour.")
        return 0

    # Les gabarits d'abord : les trois fonctions suivantes ecrivent **dans** ces
    # fichiers, et ne savent pas les creer. Apres un clone, ils n'existent pas.
    crees = seed_from_templates(ROOT)
    changes = (
        configure_mcp(ROOT, interpreter)
        + configure_hooks(ROOT, interpreter)
        + configure_vibe(ROOT, interpreter)
    )
    print(f"[ok] interpreteur : {interpreter}")
    if crees:
        print("     fichiers recrees depuis .ai_wrapper/scripts/templates/ : " + ", ".join(crees))
    if changes:
        print("     fichiers mis a jour : " + ", ".join(changes))
    elif not crees:
        print("     configuration deja a jour.")

    if args.trust_vibe:
        accord = "oui"
    elif args.no_trust_vibe:
        accord = "non"
    else:
        accord = None
    approuver_dossier_vibe(ROOT, accord)

    # En dernier, et en echec : c'est la seule panne de cette liste qui rend
    # l'agent inutilisable, et un `install.*` qui s'annoncerait reussi la
    # cacherait jusqu'a la premiere session.
    manquants = hooks_manquants(ROOT)
    if manquants:
        print()
        _signaler_hooks_manquants(manquants)
        return 1
    return 0


def _pending(root: Path, interpreter: str) -> list[str]:
    """Liste les fichiers qui seraient modifies, sans rien ecrire."""
    # Un fichier absent sera recree depuis son gabarit : c'est une modification a
    # venir, et `--check` doit la signaler comme les autres.
    besoin: list[str] = list(missing_files(root))
    if load(root / ".mcp.json").get("mcpServers", {}).get("aiw", {}).get("command") != interpreter:
        besoin.append(".mcp.json")
    if load(root / ".vscode" / "mcp.json").get("servers", {}).get("aiw", {}).get(
        "command"
    ) != interpreter:
        besoin.append(".vscode/mcp.json")
    entries = load(root / ".claude" / "settings.json").get("hooks", {}).get("PreToolUse", [])
    attendus = scripts_du_gabarit(root)
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        for hook in entry.get("hooks", []) or []:
            if not isinstance(hook, dict):
                continue
            attendu = commande_attendue(entry, hook, interpreter, attendus)
            if attendu is not None and attendu != hook.get("command"):
                besoin.append(".claude/settings.json")
                break

    config_toml = root / ".vibe" / "config.toml"
    if config_toml.exists():
        text = config_toml.read_text(encoding="utf-8")
        _, touched = _replace_toml_command(
            text, r'\[\[mcp_servers\]\]\s*\nname\s*=\s*"aiw"', interpreter
        )
        _, touched_allowlist = _replace_allowlists(text, os.path.realpath(root))
        _, ajoutes = _ajouter_outils_manquants(text, outils_du_gabarit(root))
        if touched or touched_allowlist or ajoutes:
            besoin.append(".vibe/config.toml")

    hooks_toml = root / ".vibe" / "hooks.toml"
    if hooks_toml.exists():
        project_root = Path(os.path.realpath(root)).as_posix()
        block_shell, confine_files = _chemins_hooks_vibe(root)
        text = hooks_toml.read_text(encoding="utf-8")
        _, touched_a = _replace_toml_command(
            text, r'\[\[hooks\]\]\s*\nname\s*=\s*"aiw_block_shell"', f'"{interpreter}" "{block_shell}"'
        )
        _, touched_b = _replace_toml_command(
            text,
            r'\[\[hooks\]\]\s*\nname\s*=\s*"aiw_confine_files"',
            f'"{interpreter}" "{confine_files}" "{project_root}"',
        )
        if touched_a or touched_b:
            besoin.append(".vibe/hooks.toml")

    # Un fichier absent est signale deux fois : une fois parce qu'il sera recree
    # depuis son gabarit, une fois parce que son contenu vide ne porte pas le bon
    # interpreteur. C'est le meme travail : on ne le liste qu'une fois.
    return list(dict.fromkeys(besoin))


if __name__ == "__main__":
    raise SystemExit(main())
