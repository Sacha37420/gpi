"""Garde-fou d'execution : liste blanche, interdits systeme, arguments."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from aiw.errors import ForbiddenCommand, PathOutsideWorkspace
from aiw.security import ALWAYS_DENIED_COMMANDS, CommandGuard, shell

#: Nom sous lequel l'interpreteur courant est appele (`python` partout).
PYTHON_NAME = Path(sys.executable).stem

#: La charge utile, ou vivent `scripts/`. Ce fichier de tests est dans
#: `.ai_wrapper/tests/`, donc un cran sous elle.
CHARGE = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def interpreteur_dans_le_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """Garantit que `python` designe un vrai interpreteur.

    Sans cela, sous Windows `shutil.which("python")` peut tomber sur l'alias
    Microsoft Store de `WindowsApps`, qui sort en 9009 sans rien executer -- et
    le test mesurerait ce stub plutot que la logique du garde-fou.
    """
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])


@pytest.mark.parametrize(
    "program", ["cmd", "powershell", "bash", "sh", "reg", "shutdown", "sudo", "curl", "del", "winget"]
)
def test_commandes_systeme_toujours_interdites(
    command_guard: CommandGuard, program: str
) -> None:
    assert program in ALWAYS_DENIED_COMMANDS
    with pytest.raises(ForbiddenCommand):
        command_guard.plan(program, [])


def test_interdit_systeme_prime_sur_la_liste_blanche(command_guard: CommandGuard) -> None:
    """Ajouter `powershell` a la liste blanche ne doit rien changer."""
    command_guard.cfg.allowed = [*command_guard.cfg.allowed, "powershell", "cmd"]
    for program in ("powershell", "cmd"):
        with pytest.raises(ForbiddenCommand, match="interdite"):
            command_guard.plan(program, [])


def test_programme_hors_liste_blanche(command_guard: CommandGuard) -> None:
    with pytest.raises(ForbiddenCommand, match="liste des programmes autorises"):
        command_guard.plan("un-outil-inconnu", [])


@pytest.mark.parametrize("program", ["./script", "sous-dossier/outil", "C:\\Windows\\notepad.exe", "-rf"])
def test_le_programme_doit_etre_un_nom_simple(command_guard: CommandGuard, program: str) -> None:
    with pytest.raises(ForbiddenCommand):
        command_guard.plan(program, [])


def test_extension_normalisee(command_guard: CommandGuard) -> None:
    """`cmd.exe` doit etre reconnu comme `cmd`, pas passer par la faille de l'extension."""
    with pytest.raises(ForbiddenCommand, match="interdite"):
        command_guard.plan("cmd.exe", [])



def test_argument_pointant_hors_du_dossier(command_guard: CommandGuard, outside: Path) -> None:
    with pytest.raises(PathOutsideWorkspace):
        command_guard.plan(PYTHON_NAME, [str(outside / "secret.txt")])



def test_argument_avec_remontee_refuse(command_guard: CommandGuard) -> None:
    with pytest.raises(PathOutsideWorkspace):
        command_guard.plan(PYTHON_NAME, ["--fichier=../../ailleurs/secret.txt"])



def test_argument_relatif_dans_le_dossier_accepte(command_guard: CommandGuard) -> None:
    plan = command_guard.plan(PYTHON_NAME, ["sous-dossier/script.py"])
    assert plan.argv[1] == "sous-dossier/script.py"



def test_url_en_argument_non_traitee_comme_chemin(command_guard: CommandGuard) -> None:
    plan = command_guard.plan(PYTHON_NAME, ["--url=https://exemple.fr/a/b"])
    assert "--url=https://exemple.fr/a/b" in plan.argv


# ------------------------------ les scripts qui reecrivent la politique
#
# Ce refus vise l'accident, pas l'intention : `command_run` valide une
# invocation, il n'isole pas le processus lance, et trois lignes de Python
# refont ce que ces noms-la font. Ce que les tests verrouillent, c'est donc
# que le garde-fou soit **branche** et **etroit** -- pas qu'il soit etanche,
# ce qu'il n'est pas et ne pretend pas etre.


@pytest.mark.parametrize(
    "argument",
    [
        "configure.py",
        ".ai_wrapper/scripts/configure.py",
        ".ai_wrapper\\scripts\\configure.py",
        "integrate.py",
        "install.sh",
        "install.bat",
        "INSTALL.BAT",
        "integrate.bat",
        "integrate.sh",
        ".ai_wrapper/scripts/integrate.sh",
    ],
)
def test_les_scripts_de_politique_sont_refuses(argument: str) -> None:
    """Quel que soit le chemin qui y mene, et quelle que soit la casse."""
    with pytest.raises(ForbiddenCommand, match="politique de securite"):
        CommandGuard._reject_policy_scripts([argument])


@pytest.mark.parametrize(
    "argument",
    ["analyse.py", "--configure", "installer.py", "reconfigure.py", "install.py", "mon_install.sh"],
)
def test_le_refus_ne_deborde_pas(argument: str) -> None:
    """Il nomme des fichiers precis, pas une famille.

    Un refus qui attraperait `installer.py` ou `--configure` rendrait la
    passerelle penible sans rien proteger de plus, et c'est ainsi qu'un
    garde-fou finit par etre desactive en bloc.
    """
    CommandGuard._reject_policy_scripts([argument])


def test_tout_installeur_livre_figure_dans_la_liste() -> None:
    """Un enrobage ajoute sans rejoindre la liste serait une porte a cote.

    Le refus nomme des fichiers un par un, ce qui est le bon choix -- voir
    `test_le_refus_ne_deborde_pas` -- mais rend l'oubli possible : ajouter un
    script qui enchaine `integrate.py` puis un installeur, et ne pas l'y
    inscrire, laisserait un chemin ouvert a cote du chemin ferme. C'est arrive
    en ecrivant `integrate.bat`.

    Le controle part donc de ce qui est **livre** dans `scripts/`, pas d'une
    seconde liste ecrite a la main : les trois verbes designent les scripts qui
    reecrivent une politique, ici ou chez un hote. Les outils qui ne font que
    repondre -- `find_python.py`, `select_folder.py` -- n'en sont pas et ne
    doivent pas y entrer.
    """
    livres = {
        chemin.name
        for chemin in (CHARGE / "scripts").iterdir()
        if chemin.is_file() and chemin.name.split(".")[0] in {"install", "integrate", "configure"}
    }
    assert livres, "aucun installeur trouve : le controle ne mesure plus rien"
    manquants = sorted(livres - shell._POLICY_SCRIPTS)
    assert not manquants, (
        f"{len(manquants)} installeur(s) livre(s) hors de _POLICY_SCRIPTS : "
        f"{', '.join(manquants)}"
    )


def test_le_refus_est_branche_dans_plan(command_guard: CommandGuard) -> None:
    """Sans cet appel, les tests ci-dessus valideraient du code mort."""
    with pytest.raises(ForbiddenCommand, match="politique de securite"):
        command_guard.plan(PYTHON_NAME, ["configure.py"])


def test_le_refus_ne_se_limite_pas_aux_scripts_python(command_guard: CommandGuard) -> None:
    """C'est le nom du fichier qui compte, pas son extension ni ce qui le lance.

    Le programme reste `PYTHON_NAME` ici pour ne pas faire dependre le test de
    la presence de `node` ou de `sh` sur la machine : ce qui est verifie est
    que le controle n'est pas range derriere le filtre des interpretes, pas
    qu'un shell soit lancable -- il ne l'est pas.
    """
    with pytest.raises(ForbiddenCommand, match="politique de securite"):
        command_guard.plan(PYTHON_NAME, ["install.sh"])



def test_code_inline_refuse(command_guard: CommandGuard) -> None:
    with pytest.raises(ForbiddenCommand, match="code fourni en argument"):
        command_guard.plan(PYTHON_NAME, ["-c", "import os; os.system('calc')"])


def test_php_dash_r_refuse() -> None:
    """`-r` execute du code inline pour php, contrairement a node/ruby ou il sert a
    charger un module ('require'). Teste `_reject_inline_code` directement : php
    n'a aucune raison d'etre installe sur la machine de test.
    """
    with pytest.raises(ForbiddenCommand, match="code fourni en argument"):
        CommandGuard._reject_inline_code("php", "php", ["-r", "phpinfo();"])


def test_dash_r_libre_pour_les_autres_interpretes() -> None:
    """`-r` ne doit pas etre bloque en dehors de php (faux positif sinon)."""
    CommandGuard._reject_inline_code("node", "node", ["-r", "dotenv/config", "script.js"])


def test_deno_eval_refuse() -> None:
    """`deno eval "<code>"` passe le code en sous-commande, pas en flag."""
    with pytest.raises(ForbiddenCommand, match="code fourni en argument"):
        CommandGuard._reject_inline_code("deno", "deno", ["eval", "console.log(1)"])


def test_eval_hors_premiere_position_libre() -> None:
    """`eval` n'est une sous-commande dangereuse qu'en tete d'argument ; ailleurs
    c'est un argument ordinaire (ex. filtre de nom de test).
    """
    CommandGuard._reject_inline_code("deno", "deno", ["test", "eval"])



def test_interpreteur_marque_risque_eleve(command_guard: CommandGuard) -> None:
    plan = command_guard.plan(PYTHON_NAME, ["--version"])
    assert plan.risk == "eleve"
    assert plan.notes



def test_cwd_hors_dossier_refuse(command_guard: CommandGuard, outside: Path) -> None:
    with pytest.raises(PathOutsideWorkspace):
        command_guard.plan(PYTHON_NAME, ["--version"], cwd=str(outside))



def test_environnement_nettoye(command_guard: CommandGuard, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MON_API_TOKEN", "secret-a-ne-pas-fuiter")
    monkeypatch.setenv("VARIABLE_QUELCONQUE", "valeur")
    plan = command_guard.plan(PYTHON_NAME, ["--version"])
    assert "MON_API_TOKEN" not in plan.env
    assert "VARIABLE_QUELCONQUE" not in plan.env
    assert "PATH" in plan.env



def test_path_ne_contient_pas_le_dossier_de_travail(
    command_guard: CommandGuard, workspace: Path
) -> None:
    plan = command_guard.plan(PYTHON_NAME, ["--version"])
    entries = [Path(p) for p in plan.env["PATH"].split(";" if sys.platform == "win32" else ":") if p]
    assert all(workspace not in (entry, *entry.parents) for entry in entries)



def test_execution_reelle(command_guard: CommandGuard) -> None:
    plan = command_guard.plan(PYTHON_NAME, ["--version"])
    result = command_guard.execute(plan)
    assert result["exit_code"] == 0
    assert not result["timed_out"]
    assert "Python" in (result["stdout"] + result["stderr"])


# ------------------------------------------------- l'interpreteur de la passerelle


@pytest.mark.parametrize("nom", ["python", "python3", "python.exe"])
def test_python_designe_l_interpreteur_de_la_passerelle(
    command_guard: CommandGuard, nom: str
) -> None:
    """Le PATH de la machine ne decide pas quel Python repond.

    Un poste de developpement porte couramment trois Python -- celui du systeme,
    le `.venv` du depot, un environnement conda -- et le premier du PATH n'est
    presque jamais celui du depot. Le cas chanceux est un `ModuleNotFoundError` ;
    le cas genant est un interprete qui a *presque* les memes paquets, et dont
    rien ne signale qu'il n'est pas le bon.
    """
    assert command_guard.plan(nom, ["--version"]).argv[0] == os.path.abspath(sys.executable)


def test_les_autres_programmes_restent_resolus_dans_le_path(
    command_guard: CommandGuard,
) -> None:
    """L'exception ne vaut que pour Python : `git` se resout comme avant."""
    argv = command_guard.plan("git", ["status"]).argv
    assert Path(argv[0]).stem.lower() == "git"
    assert argv[0] != os.path.abspath(sys.executable)


def test_l_interpreteur_du_depot_est_lancable_meme_depuis_le_dossier_de_travail(
    tmp_path: Path,
) -> None:
    """Un depot qui porte son propre `.venv` a son interpreteur dans le perimetre.

    La regle generale -- « un executable ecrit par l'agent ne se lance pas » --
    refuserait ce cas. L'exception vise `sys.executable` et lui seul : c'est par
    definition le binaire qui execute deja ce controle, donc le lancer n'accorde
    rien qui ne soit deja accorde.
    """
    from aiw.config import CommandsConfig
    from aiw.security import WorkspaceGuard

    # Un dossier autorise qui contient l'interpreteur courant, comme le fait un
    # depot dont le `.venv` vit a sa racine.
    racine = Path(sys.executable).parent.parent.parent
    guard = WorkspaceGuard(racine)
    garde = CommandGuard(CommandsConfig(), guard)

    assert garde.plan("python", ["--version"]).argv[0] == os.path.abspath(sys.executable)


def test_un_autre_executable_du_dossier_de_travail_reste_refuse(
    command_guard: CommandGuard, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L'exception ne s'etend pas : elle vaut pour l'interpreteur, pas pour le reste."""
    faux = workspace / "outils"
    faux.mkdir()
    (faux / "git.exe").write_bytes(b"MZ")
    monkeypatch.setenv("PATH", str(faux))
    with pytest.raises(ForbiddenCommand):
        command_guard.plan("git", ["status"])


def test_la_politique_annonce_la_regle(command_guard: CommandGuard) -> None:
    """Ce qui n'est pas dit se decouvre par un echec, et fait tatonner l'agent."""
    notes = " ".join(command_guard.policy()["notes"])
    assert "interpreteur qui fait tourner la passerelle" in notes


def test_desactivation_globale(command_guard: CommandGuard) -> None:
    command_guard.cfg.enabled = False
    with pytest.raises(ForbiddenCommand, match="desactivee"):
        command_guard.plan("git", ["status"])


def test_politique_lisible(command_guard: CommandGuard) -> None:
    policy = command_guard.policy()
    assert policy["always_denied_count"] > 50
    assert "git" in policy["allowed_programs"]
    assert policy["restricted_subcommands"]["git"] == ["add", "commit", "diff", "status"]


@pytest.mark.parametrize("args", [["status"], ["status", "--short"], ["diff"], ["diff", "--stat"],
                                   ["add", "fichier.py"], ["commit", "-m", "message"]])
def test_git_sous_commande_autorisee(command_guard: CommandGuard, args: list[str]) -> None:
    plan = command_guard.plan("git", args)
    assert plan.argv[1:] == args


@pytest.mark.parametrize(
    "args",
    [
        ["push"],
        ["push", "origin", "main"],
        ["checkout", "autre-branche"],
        ["switch", "autre-branche"],
        ["branch", "-D", "autre-branche"],
        ["reset", "--hard"],
        ["rebase", "main"],
        ["merge", "autre-branche"],
        ["clone", "https://exemple.fr/depot.git"],
        ["remote", "add", "x", "https://exemple.fr/depot.git"],
        [],
        ["-C", "status"],
    ],
)
def test_git_sous_commande_refusee(command_guard: CommandGuard, args: list[str]) -> None:
    with pytest.raises(ForbiddenCommand, match="restreint"):
        command_guard.plan("git", args)


def test_git_commit_amend_refuse(command_guard: CommandGuard) -> None:
    with pytest.raises(ForbiddenCommand, match="reecriture"):
        command_guard.plan("git", ["commit", "--amend"])


def test_git_commit_amend_egal_refuse(command_guard: CommandGuard) -> None:
    with pytest.raises(ForbiddenCommand, match="reecriture"):
        command_guard.plan("git", ["commit", "--amend=false"])
