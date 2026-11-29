"""Garde-fou d'execution de commandes.

Modele : l'agent ne fournit **jamais** une ligne de commande, mais un nom de
programme et une liste d'arguments. Il n'y a donc pas de shell dans la chaine,
et donc pas d'injection par `;`, `&&`, backticks ou substitution.

Trois filtres se cumulent, dans cet ordre :

1. `ALWAYS_DENIED_COMMANDS` -- interdits systeme, **non desactivables** par la
   configuration. C'est l'exigence "les commandes systeme sont interdites".
2. la liste blanche `commands.allowed` de la configuration ;
3. la validation des arguments (chemins confines, pas de code inline pour les
   interpreteurs, pas de metacaractere cmd.exe quand la cible est un `.bat`).

Ce que ce module **n'est pas** : un bac a sable. Un programme autorise s'execute
avec les droits de l'utilisateur. Le confinement porte sur *quoi* est lance et
*ou*, pas sur ce que le programme fait ensuite de ses propres droits.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from ..config import SECRET_ENV_MARKERS, CommandsConfig
from ..errors import ForbiddenCommand, PathOutsideWorkspace
from .paths import WorkspaceGuard, is_within

#: Interdits absolus. La configuration ne peut pas les lever : les remettre
#: demanderait de modifier ce fichier, donc de passer par une revue de code.
ALWAYS_DENIED_COMMANDS: frozenset[str] = frozenset(
    {
        # Shells et lanceurs : les autoriser reviendrait a rendre toute la liste
        # blanche caduque (`cmd /c <n'importe quoi>`).
        "cmd", "command", "powershell", "pwsh", "bash", "sh", "zsh", "ksh", "csh",
        "fish", "dash", "busybox", "wsl", "wslconfig", "conhost", "start", "xargs",
        "env", "nohup", "setsid", "script",
        # Execution indirecte / detournement de binaires signes.
        "cscript", "wscript", "mshta", "rundll32", "regsvr32", "certutil",
        "bitsadmin", "installutil", "msbuild", "forfiles", "wmic", "at",
        # Administration systeme et registre.
        "reg", "regedit", "sc", "net", "net1", "netsh", "schtasks", "shutdown",
        "restart", "logoff", "taskkill", "tasklist", "bcdedit", "diskpart",
        "format", "fsutil", "vssadmin", "cipher", "icacls", "cacls", "takeown",
        "attrib", "subst", "mklink", "assoc", "ftype", "setx", "systeminfo",
        "gpupdate", "gpresult", "auditpol", "secedit", "whoami",
        "systemctl", "service", "init", "telinit", "insmod", "rmmod", "modprobe",
        "mount", "umount", "fdisk", "mkfs", "dd", "chroot", "iptables", "ufw",
        "sudo", "su", "doas", "pkexec", "runas", "chown", "chgrp", "usermod",
        "useradd", "userdel", "groupadd", "passwd", "visudo", "crontab",
        "launchctl", "defaults", "csrutil", "osascript", "kill", "killall",
        "pkill", "reboot", "halt", "poweroff",
        # Installation de logiciels : modifie la machine hors dossier autorise.
        "winget", "choco", "scoop", "msiexec", "apt", "apt-get", "aptitude",
        "yum", "dnf", "zypper", "pacman", "snap", "flatpak", "brew", "port",
        "rpm", "dpkg", "gem", "conda",
        # Reseau brut / exfiltration et telechargement d'executables.
        "curl", "wget", "nc", "ncat", "netcat", "telnet", "ftp", "tftp", "ssh",
        "scp", "sftp", "rsync", "socat", "nmap", "openssl", "invoke-webrequest",
        # Effacement massif.
        "rmdir", "rd", "del", "erase", "shred", "wipe",
    }
)

#: Programmes capables d'executer du code arbitraire fourni en argument.
#: Autorises (le developpement en a besoin) mais toujours signales comme risque
#: eleve, jamais memorisables "pour la session", et prives de leurs options de
#: code inline quand `block_inline_interpreter_code` est actif.
INTERPRETERS: frozenset[str] = frozenset(
    {"python", "python3", "py", "node", "deno", "bun", "ruby", "perl", "php",
     "rscript", "julia", "lua", "groovy", "scala", "irb", "ipython"}
)

#: Noms sous lesquels l'agent demande « l'interpreteur Python ». Ils se resolvent
#: sur `sys.executable` -- celui qui fait tourner la passerelle -- et non dans le
#: PATH de la machine : voir `CommandGuard._resolve_python()` pour le pourquoi.
#: `py` n'y figure pas, c'est le lanceur Windows, qui choisit lui-meme sa version.
_PYTHON_PROGRAMS: frozenset[str] = frozenset({"python", "python3"})

#: Options qui font executer une chaine de caracteres au lieu d'un fichier. Ce sont
#: celles dont le sens est stable d'un interprete a l'autre.
_INLINE_CODE_FLAGS: frozenset[str] = frozenset(
    {"-c", "-e", "--eval", "--eval-file", "--command", "-E", "--exec", "-p", "--print"}
)

#: Flags de code inline propres a un seul interprete : les ajouter au set commun
#: creerait des faux positifs. "-r" signifie "require" pour node/ruby (charge un
#: module, pas du code inline) mais "run" pour php (`php -r "<code>"` execute la
#: chaine directement).
_INLINE_CODE_FLAGS_BY_PROGRAM: dict[str, frozenset[str]] = {
    "php": frozenset({"-r"}),
}

#: Sous-commandes qui executent du code fourni en argument, pas un flag. Le
#: filtre par flag ne les voit pas : `deno eval "<code>"` passe le code en
#: premier argument positionnel.
_INLINE_CODE_SUBCOMMANDS_BY_PROGRAM: dict[str, frozenset[str]] = {
    "deno": frozenset({"eval"}),
}

#: Programmes restreints a un sous-ensemble de leurs sous-commandes. Absent de
#: ce dict = toutes les sous-commandes du programme restent possibles (sous
#: reserve des autres filtres). Le premier argument doit correspondre
#: exactement a l'une des sous-commandes listees : un flag global place avant
#: (`-C`, `--git-dir=...`) echoue donc aussi cette verification, ce qui evite
#: qu'il serve a rediriger la commande hors du dossier autorise.
_ALLOWED_SUBCOMMANDS_BY_PROGRAM: dict[str, frozenset[str]] = {
    # Diffs et commits sur la branche courante uniquement : ni changement de
    # branche (checkout/switch/branch), ni reecriture d'historique (rebase,
    # reset, filter-branch), ni operation reseau (push/pull/fetch/clone/remote).
    "git": frozenset({"status", "diff", "add", "commit"}),
}

#: Scripts qui recreent ou reecrivent la politique de securite du projet :
#: `.claude/settings.json`, les hooks de confinement, la declaration du serveur
#: MCP. Ils sont refuses **en argument de n'importe quel programme**, pas
#: seulement d'un interprete : c'est le nom du script qui compte, pas ce qui le
#: lance. Voir `_reject_policy_scripts` pour ce que ce refus vaut, et surtout
#: pour ce qu'il ne vaut pas.
#: `integrate.bat` et `integrate.sh` enchainent `integrate.py` puis l'installeur
#: de la cible : ils reecrivent donc la politique **d'un autre depot**, ce qui
#: n'est pas moins grave. Un enrobage qui echapperait a cette liste parce qu'il
#: delegue le travail serait une porte laissee ouverte a cote de la porte fermee.
_POLICY_SCRIPTS: frozenset[str] = frozenset(
    {
        "configure.py",
        "integrate.py",
        "install.sh",
        "install.bat",
        "install.ps1",
        "integrate.bat",
        "integrate.sh",
    }
)

#: Options qui, meme dans une sous-commande autorisee, en detournent le sens.
#: `commit --amend` reecrit un commit existant au lieu d'en creer un nouveau :
#: ce n'est plus "un commit sur la branche courante" mais une reecriture.
_FORBIDDEN_SUBCOMMAND_FLAGS: dict[str, dict[str, frozenset[str]]] = {
    "git": {"commit": frozenset({"--amend"})},
}

#: Extensions dont l'execution passe par cmd.exe sous Windows : les arguments y
#: sont reinterpretes par l'interpreteur de commandes (cf. "BatBadBut").
_BATCH_SUFFIXES = frozenset({".bat", ".cmd"})
_CMD_METACHARS = re.compile(r'[&|<>^"%!\r\n]')

_EXEC_SUFFIXES = frozenset({".exe", ".com", ".cmd", ".bat", ".ps1", ".sh", ".py"})
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]{1,15}://")
_DRIVE_ABS_RE = re.compile(r"^[A-Za-z]:[\\/]")


def normalize_program(program: str) -> str:
    """Nom canonique servant aux comparaisons de listes (minuscule, sans extension)."""
    name = program.strip().lower()
    suffix = Path(name).suffix
    if suffix in _EXEC_SUFFIXES:
        name = name[: -len(suffix)]
    return name


@dataclass
class CommandPlan:
    """Commande validee, prete a etre soumise a l'utilisateur puis executee."""

    program: str
    normalized: str
    argv: list[str]
    executable: str
    cwd: Path
    env: dict[str, str]
    #: "normal" | "eleve"
    risk: str = "normal"
    notes: list[str] = field(default_factory=list)

    @property
    def display(self) -> str:
        return " ".join(_quote(a) for a in self.argv)

    @property
    def session_key(self) -> str:
        return " ".join([self.executable, *self.argv[1:], str(self.cwd)])


def _quote(arg: str) -> str:
    return f'"{arg}"' if (" " in arg or not arg) else arg


class CommandGuard:
    def __init__(self, cfg: CommandsConfig, guard: WorkspaceGuard) -> None:
        self.cfg = cfg
        self.guard = guard

    # ------------------------------------------------------------------- politique

    def policy(self) -> dict[str, object]:
        return {
            "enabled": self.cfg.enabled,
            "approval_required": self.cfg.require_approval,
            "workspace_root": str(self.guard.root),
            "allowed_programs": sorted(self.cfg.allowed),
            "always_denied_examples": sorted(ALWAYS_DENIED_COMMANDS)[:25],
            "always_denied_count": len(ALWAYS_DENIED_COMMANDS),
            "interpreters_flagged_high_risk": sorted(INTERPRETERS),
            "inline_interpreter_code_blocked": self.cfg.block_inline_interpreter_code,
            # Annonce plutot que decouverte par refus : c'est la raison d'etre
            # de cette methode. Le commentaire dit aussi ce que le refus ne
            # vaut pas, pour qu'il ne soit pas cite comme une garantie.
            "policy_scripts_denied_as_arguments": sorted(_POLICY_SCRIPTS),
            "policy_scripts_note": (
                "Ces scripts reecrivent les hooks, `settings.json` et la declaration du "
                "serveur MCP. Le refus vise l'accident, pas l'intention : `command_run` "
                "valide une invocation, il n'isole pas le processus lance. Mettre a jour "
                "la passerelle est un geste de l'utilisateur, hors session."
            ),
            "restricted_subcommands": {
                program: sorted(subs) for program, subs in _ALLOWED_SUBCOMMANDS_BY_PROGRAM.items()
            },
            "timeout_seconds": self.cfg.timeout_seconds,
            "max_output_bytes": self.cfg.max_output_bytes,
            "notes": [
                "Aucun shell n'est utilise : ni pipe, ni redirection, ni '&&'.",
                "Le programme est un nom simple ; un chemin ou une extension .bat/.ps1 "
                "situe dans le dossier de travail n'est pas executable.",
                "'python' designe l'interpreteur qui fait tourner la passerelle, jamais "
                "celui que le PATH de la machine offre en premier. Sur un poste portant "
                "plusieurs Python, c'est ce qui garantit que `python -m pytest` voit bien "
                "les bibliotheques du depot. Les autres programmes se resolvent, eux, "
                "dans le PATH.",
                "Le dossier d'execution est force dans le dossier autorise.",
                "'git' est restreint a status/diff/add/commit : pas de changement de "
                "branche, pas de push/pull/fetch/clone, pas de reecriture d'historique "
                "(reset, rebase, amend...).",
            ],
        }

    # ------------------------------------------------------------------ preparation

    def plan(self, program: str, args: list[str] | None, cwd: str | None = None) -> CommandPlan:
        if not self.cfg.enabled:
            raise ForbiddenCommand("L'execution de commandes est desactivee dans la configuration.")
        if not isinstance(program, str) or not program.strip():
            raise ForbiddenCommand("Nom de programme vide.")

        program = program.strip()
        args = list(args or [])
        notes: list[str] = []

        # 1. Le programme doit etre un nom simple. Interdire les separateurs
        #    empeche d'executer un binaire depose dans le dossier de travail.
        if program.startswith("-"):
            raise ForbiddenCommand(f"Nom de programme invalide : {program!r}")
        if os.sep in program or "/" in program or "\\" in program:
            raise ForbiddenCommand(
                f"Le programme doit etre un nom simple, pas un chemin : {program!r}. "
                "Executer un binaire depose dans le dossier de travail est refuse."
            )
        if ".." in program or "\x00" in program:
            raise ForbiddenCommand(f"Nom de programme invalide : {program!r}")

        norm = normalize_program(program)

        # 2. Interdits absolus, avant meme la liste blanche.
        if norm in ALWAYS_DENIED_COMMANDS:
            raise ForbiddenCommand(
                f"'{program}' est une commande systeme interdite par le wrapper "
                "(shell, administration, reseau, installation ou effacement). "
                "Cette interdiction n'est pas configurable."
            )

        # 3. Liste blanche.
        allowed = {normalize_program(p) for p in self.cfg.allowed}
        if norm not in allowed:
            raise ForbiddenCommand(
                f"'{program}' n'est pas dans la liste des programmes autorises. "
                f"Autorises : {', '.join(sorted(allowed)) or '(aucun)'}. "
                "L'utilisateur peut en ajouter dans ~/.aiw/config.json."
            )

        # 4. Dossier d'execution, confine.
        work_dir = (
            self.guard.resolve(cwd, must_exist=True, must_be_dir=True) if cwd else self.guard.root
        )
        if not work_dir.is_dir():
            raise PathOutsideWorkspace(f"Dossier d'execution introuvable : {cwd}")

        # 5. Resolution de l'executable. `python` designe l'interpreteur de la
        #    passerelle ; tout le reste se resout dans un PATH nettoye.
        env = self._build_env()
        interprete = self._resolve_python(norm)
        executable = interprete or self._which(program, env.get("PATH", ""))
        if executable is None:
            raise ForbiddenCommand(
                f"'{program}' est autorise mais introuvable dans le PATH. "
                "Verifie qu'il est installe."
            )
        # L'interpreteur de la passerelle echappe au refus qui suit, et lui seul.
        # La regle protege contre le lancement d'un binaire que l'agent aurait
        # depose dans le dossier de travail ; `sys.executable` est par definition
        # le binaire qui execute deja ce controle. Le lancer n'accorde donc rien
        # qui ne soit deja accorde, et l'exception est necessaire : un depot qui
        # porte son propre `.venv` -- le cas de celui-ci -- a son interpreteur
        # **dans** le dossier de travail.
        if not interprete and (
            is_within(executable, self.guard.root)
            or is_within(os.path.realpath(executable), self.guard.root)
        ):
            raise ForbiddenCommand(
                f"'{program}' se resout vers {executable}, situe dans le dossier de "
                "travail. Un executable ecrit par l'agent ne peut pas etre lance."
            )

        # 6. Arguments.
        risk = "normal"
        is_batch = Path(executable).suffix.lower() in _BATCH_SUFFIXES
        if is_batch:
            notes.append(
                "Cible .bat/.cmd : les arguments contenant & | < > ^ \" % ! sont refuses "
                "car cmd.exe les reinterprete."
            )
        if norm in INTERPRETERS:
            risk = "eleve"
            notes.append(
                f"'{program}' est un interpreteur : une fois lance, il peut faire tout ce "
                "que l'utilisateur peut faire. La validation ne peut pas etre memorisee."
            )

        checked_args = [self._check_arg(a, batch=is_batch) for a in args]
        if self.cfg.block_inline_interpreter_code and norm in INTERPRETERS:
            self._reject_inline_code(program, norm, checked_args)
        self._check_subcommand(program, norm, checked_args)
        self._reject_policy_scripts(checked_args)

        return CommandPlan(
            program=program,
            normalized=norm,
            argv=[executable, *checked_args],
            executable=executable,
            cwd=work_dir,
            env=env,
            risk=risk,
            notes=notes,
        )

    # ----------------------------------------------------------------- verifications

    def _check_arg(self, arg: object, *, batch: bool) -> str:
        if not isinstance(arg, str):
            raise ForbiddenCommand(f"Argument non textuel : {arg!r}")
        if "\x00" in arg:
            raise ForbiddenCommand("Argument invalide (octet nul).")
        if len(arg) > 8192:
            raise ForbiddenCommand("Argument trop long (> 8192 caracteres).")
        if batch and _CMD_METACHARS.search(arg):
            raise ForbiddenCommand(
                f"Argument refuse pour un script .bat/.cmd : {arg!r}. "
                "Les caracteres & | < > ^ \" % ! y sont reinterpretes par cmd.exe."
            )
        if self.cfg.block_paths_outside_workspace_in_args:
            self._check_path_like(arg)
        return arg

    def _check_path_like(self, arg: str) -> None:
        """Refuse un argument qui designe un fichier hors du dossier autorise."""
        value = arg
        if value.startswith("-"):
            # `--output=/etc/passwd` : seule la valeur nous interesse.
            if "=" not in value:
                return
            value = value.split("=", 1)[1]
        if not value or _SCHEME_RE.match(value):
            return  # une URL n'est pas un chemin du systeme de fichiers
        looks_like_path = (
            value.startswith(("/", "\\", "~"))
            or bool(_DRIVE_ABS_RE.match(value))
            or "/" in value
            or "\\" in value
        )
        if not looks_like_path:
            return
        try:
            self.guard.resolve(value)
        except PathOutsideWorkspace as exc:
            raise PathOutsideWorkspace(
                f"L'argument {arg!r} designe un emplacement hors du dossier autorise.\n{exc}"
            ) from exc

    @staticmethod
    def _check_subcommand(program: str, norm: str, args: list[str]) -> None:
        allowed = _ALLOWED_SUBCOMMANDS_BY_PROGRAM.get(norm)
        if allowed is None:
            return
        head = args[0] if args else None
        if head not in allowed:
            found = "(aucune sous-commande fournie)" if head is None else f"{head!r} n'en fait pas partie."
            raise ForbiddenCommand(
                f"'{program}' est restreint a certaines sous-commandes : "
                f"{', '.join(sorted(allowed))}. {found}"
            )
        forbidden = _FORBIDDEN_SUBCOMMAND_FLAGS.get(norm, {}).get(head, frozenset())
        for arg in args[1:]:
            if arg.split("=", 1)[0] in forbidden:
                raise ForbiddenCommand(
                    f"'{program} {head} {arg}' n'est pas autorise : seuls de nouveaux "
                    "commits sur la branche courante le sont, pas la reecriture d'un "
                    "commit existant."
                )

    @staticmethod
    def _reject_inline_code(program: str, norm: str, args: list[str]) -> None:
        subcommands = _INLINE_CODE_SUBCOMMANDS_BY_PROGRAM.get(norm)
        if subcommands and args and args[0] in subcommands:
            raise ForbiddenCommand(
                f"'{program} {args[0]}' execute du code fourni en argument : c'est refuse. "
                "Ecris le code dans un fichier du dossier de travail (relisible et "
                "versionnable) puis execute ce fichier."
            )
        flags = _INLINE_CODE_FLAGS | _INLINE_CODE_FLAGS_BY_PROGRAM.get(norm, frozenset())
        for arg in args:
            head = arg.split("=", 1)[0]
            if head in flags:
                raise ForbiddenCommand(
                    f"'{program} {arg}' execute du code fourni en argument : c'est refuse. "
                    "Ecris le code dans un fichier du dossier de travail (relisible et "
                    "versionnable) puis execute ce fichier."
                )

    @staticmethod
    def _reject_policy_scripts(args: list[str]) -> None:
        """Refuse les scripts qui reecrivent la politique de securite du projet.

        **Ce n'est pas une protection, et il ne faut pas la presenter comme
        telle.** `command_run` valide une invocation ; il n'isole pas le
        processus qu'il lance (`Popen` avec un `argv`, un `cwd` et un `env` --
        ni job object, ni seccomp, ni AppContainer). Un script de trois lignes
        ecrit dans le dossier de travail refait ce que ces noms-la font, et rien
        ici ne l'en empeche. La barriere reelle est l'apercu integral de
        `workspace_write_text`, c'est-a-dire quelqu'un qui lit le code.

        Ce refus vise l'**accident**, qui est le cas frequent : l'agent gene par
        un hook relance serviablement l'installeur, et la fenetre de validation
        affiche « executer python configure.py » -- pas « reecrire vos hooks et
        votre `settings.json` ». La granularite de la fenetre est le programme,
        pas son effet ; c'est ce decalage que ce refus comble.

        Mettre a jour la passerelle est un geste de l'utilisateur, hors session.
        """
        for arg in args:
            nom = arg.replace("\\", "/").rsplit("/", 1)[-1].lower()
            if nom in _POLICY_SCRIPTS:
                raise ForbiddenCommand(
                    f"Refuse : '{nom}' reecrit la politique de securite du projet -- "
                    "hooks de confinement, `settings.json`, declaration du serveur MCP. "
                    "Mettre a jour la passerelle est un geste de l'utilisateur, hors "
                    "session : dis-lui ce qu'il faudrait relancer, et attends."
                )

    # ------------------------------------------------------------------ environnement

    def _build_env(self) -> dict[str, str]:
        """Environnement minimal : liste blanche de variables, secrets retires."""
        passthrough = {name.upper() for name in self.cfg.env_passthrough}
        env: dict[str, str] = {}
        for key, value in os.environ.items():
            upper = key.upper()
            if upper not in passthrough:
                continue
            if any(marker in upper for marker in SECRET_ENV_MARKERS):
                continue
            env[key] = value
        env.update(self.cfg.env_extra)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        # Un PATH pointant dans le dossier de travail permettrait de faire passer
        # un binaire ecrit par l'agent pour un programme autorise.
        if "PATH" in env:
            entries = [
                p
                for p in env["PATH"].split(os.pathsep)
                if p.strip() and not is_within(p, self.guard.root)
            ]
            env["PATH"] = os.pathsep.join(entries)
        return env

    def _resolve_python(self, norm: str) -> str | None:
        """`python` designe l'interpreteur qui fait tourner la passerelle.

        **Pourquoi ce cas particulier.** Laisser le PATH de la machine decider
        quel Python repond est la meme classe de danger que laisser
        l'environnement decider quelle base EPSG repond (`mapping.pin_proj_data`)
        : l'agent croit s'adresser a l'environnement du depot, et il tombe sur un
        autre interprete, avec d'autres bibliotheques installees.

        Le cas chanceux est un `ModuleNotFoundError`, qui se voit. Le cas genant
        est un Python qui a *presque* les memes paquets, dans d'autres versions :
        les tests passent ou echouent pour des raisons qui n'ont rien a voir avec
        le depot, et rien ne le signale. C'est exactement ce qui se produit sur un
        poste portant a la fois un Python systeme, le `.venv` d'un depot et un
        environnement conda -- soit la configuration courante d'un poste de
        developpement.

        **Aucune permission n'est elargie** : `python` reste soumis a la liste
        blanche, au marquage « interpreteur » (risque eleve, validation jamais
        memorisable) et au refus du code en ligne. Seule la cible change, et elle
        devient celle que l'utilisateur a installee pour ce depot.

        Renvoie `None` si l'interpreteur ne se lit pas -- Python embarque dans un
        hote qui ne renseigne pas `sys.executable` -- et la resolution retombe
        alors sur le PATH.
        """
        if norm not in _PYTHON_PROGRAMS:
            return None
        return os.path.abspath(sys.executable) if sys.executable else None

    def _which(self, program: str, path: str) -> str | None:
        """`shutil.which` sans le repertoire courant et sans le dossier de travail.

        `shutil.which` insere `os.curdir` en tete du PATH sous Windows ; on ne
        peut donc pas s'en servir tel quel pour un confinement.
        """
        entries = [p for p in path.split(os.pathsep) if p.strip()]
        entries = [p for p in entries if not is_within(p, self.guard.root)]
        found = shutil.which(program, path=os.pathsep.join(entries))
        if found is None:
            return None
        found = os.path.abspath(found)
        # `shutil.which` a pu resoudre via le repertoire courant du serveur, qui
        # ne fait partie d'aucune des entrees filtrees ci-dessus. On verifie donc
        # que le fichier trouve vient bien d'un repertoire du PATH nettoye. La
        # cible finale d'un lien (npm -> npm-cli.js) peut vivre ailleurs : c'est
        # `plan()` qui verifie qu'elle n'est pas dans le dossier de travail.
        allowed_dirs = {os.path.normcase(os.path.abspath(p)) for p in entries}
        if os.path.normcase(os.path.dirname(found)) not in allowed_dirs:
            return None
        return found

    # -------------------------------------------------------------------- execution

    def execute(self, plan: CommandPlan) -> dict[str, object]:
        timeout = self.cfg.timeout_seconds
        creationflags = 0
        start_new_session = False
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        else:
            start_new_session = True

        timed_out = False
        try:
            proc = subprocess.Popen(  # noqa: S603 - argv liste, shell=False, cible validee
                plan.argv,
                cwd=str(plan.cwd),
                env=plan.env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
                creationflags=creationflags,
                start_new_session=start_new_session,
            )
        except FileNotFoundError as exc:
            raise ForbiddenCommand(f"Programme introuvable a l'execution : {plan.program}") from exc
        except OSError as exc:
            raise ForbiddenCommand(f"Echec du lancement de {plan.program} : {exc}") from exc

        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            self._terminate(proc, start_new_session)
            out, err = proc.communicate()

        return {
            "exit_code": proc.returncode,
            "timed_out": timed_out,
            "stdout": self._decode(out),
            "stderr": self._decode(err),
        }

    @staticmethod
    def _terminate(proc: subprocess.Popen, new_session: bool) -> None:
        try:
            if new_session:
                os.killpg(os.getpgid(proc.pid), 9)
            else:
                proc.kill()
        except (OSError, ProcessLookupError):
            proc.kill()

    def _decode(self, raw: bytes | None) -> str:
        if not raw:
            return ""
        limit = self.cfg.max_output_bytes
        truncated = len(raw) > limit
        text = raw[:limit].decode("utf-8", errors="replace")
        if truncated:
            text += f"\n...[sortie tronquee a {limit} octets]"
        return text
