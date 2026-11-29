"""Ligne de commande `aiw`, destinee a l'utilisateur -- pas a l'agent.

C'est ici que se fait la seule operation que l'IA ne peut pas declencher seule
sans intervention humaine : le choix du dossier autorise.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__
from .approval.affichage import retrouver_affichage
from .approval.gate import run_dialog_process, select_folder_dialog
from .config import Config, aiw_home, config_path
from .errors import AiwError
from .runtime import Runtime

OK = "[ok]"
KO = "[!!]"
WARN = "[--]"


def _print(text: str = "") -> None:
    sys.stdout.write(text + "\n")


def _configure_stdout() -> None:
    """La console Windows n'est pas en UTF-8 par defaut."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(ValueError, OSError):
                reconfigure(encoding="utf-8", errors="replace")


# --------------------------------------------------------------------------- commandes


def cmd_select_workspace(args: argparse.Namespace) -> int:
    runtime = Runtime()
    if args.path:
        chosen = runtime.set_workspace(args.path)
        _print(f"{OK} Dossier autorise : {chosen}")
        return 0

    _print("Une fenetre de selection de dossier va s'ouvrir...")
    selected = select_folder_dialog(runtime.config.workspace_root or None)
    if not selected:
        _print(f"{WARN} Selection annulee. Le perimetre est inchange.")
        return 1
    chosen = runtime.set_workspace(selected)
    _print(f"{OK} Dossier autorise : {chosen}")
    _print(f"     Configuration ecrite dans {config_path()}")
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    config = Config.load()
    _print(json.dumps(config.summary(), indent=2, ensure_ascii=False))
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    runtime = Runtime()
    events = runtime.audit.tail(args.number)
    if not events:
        _print("Journal vide.")
        return 0
    for event in events:
        status = event.get("status", "?")
        _print(f"{event.get('ts', '')} {status:<9} {event.get('tool', '')}")
        decision = event.get("decision")
        if decision:
            _print(f"    validation : {decision.get('scope')} via {decision.get('backend')}")
    return 0


def cmd_set_mistral_key(args: argparse.Namespace) -> int:
    """Enregistre la clef d'OCR Mistral. Saisie masquee, jamais en argument.

    Volontairement absent de la ligne de commande : une clef passee en argument
    entre dans l'historique du shell et dans la liste des processus, ou n'importe
    quel programme de la machine peut la lire pendant qu'elle s'execute.
    """
    from .errors import ApprovalUnavailable
    from .secrets import (
        MISTRAL_ENV,
        MISTRAL_SECRET,
        clear_secret,
        describe_secret,
        prompt_and_store,
        setup_steps,
    )

    if args.remove:
        if clear_secret(MISTRAL_SECRET):
            _print(f"{OK} Clef supprimee du fichier de secrets.")
        else:
            _print(f"{WARN} Aucune clef enregistree : rien a supprimer.")
        return 0

    etat = describe_secret(MISTRAL_SECRET, MISTRAL_ENV)
    if args.show:
        if etat["configured"]:
            _print(f"{OK} Clef presente : {etat['length']} caracteres, depuis {etat['origin']}.")
        else:
            _print(
                f"{KO} Aucune clef. Appelle l'outil `pdf_set_key`, ou relance "
                "`aiw set-mistral-key`."
            )
        return 0 if etat["configured"] else 1

    if etat["configured"] and etat["origin"].endswith("(environnement)"):
        _print(
            f"{WARN} {MISTRAL_ENV} est definie dans cet environnement : elle a la "
            "priorite sur le fichier. Ce que vous allez saisir ne servira que si "
            "cette variable disparait."
        )

    for etape in setup_steps():
        _print(f"     {etape}")
    _print("")

    if args.console:
        chemin = _saisir_dans_le_terminal()
    else:
        # La fenetre d'abord : elle masque la saisie comme le terminal, et elle
        # evite au passage que la clef atterrisse dans un historique de shell ou
        # dans un enregistrement de session. Sans affichage graphique, le
        # dialogue retombe seul sur une saisie masquee en console.
        _print("Une fenetre de saisie va s'ouvrir. Colle ta clef d'API Mistral dedans.")
        try:
            chemin = prompt_and_store(
                MISTRAL_SECRET,
                titre="Clef d'API Mistral",
                label="Clef d'API",
                usage=(
                    "Cette clef sert a la transcription de PDF par OCR. Elle est lue "
                    "par la passerelle au moment d'envoyer un document au service, et "
                    "par rien d'autre."
                ),
            )
        except ApprovalUnavailable as exc:
            _print(f"{WARN} Fenetre indisponible ({exc}). Saisie dans le terminal.")
            chemin = _saisir_dans_le_terminal()

    if chemin is None:
        _print(f"{WARN} Saisie annulee. Rien n'a ete enregistre.")
        return 1
    _print(f"{OK} Clef enregistree dans {chemin}")
    if os.name == "nt":
        _print(
            f"{WARN} Sous Windows, les droits du fichier suivent ceux du dossier "
            "parent : verifiez que votre profil n'est pas partage."
        )
    _print("     Relancez le serveur MCP pour qu'il la voie.")
    return 0


def _saisir_dans_le_terminal(
    secret: str = "", invite: str = "Colle ta clef d'API Mistral", etiquette: str = "Clef"
) -> Path | None:
    """Repli sans interface graphique : saisie masquee, puis enregistrement.

    Reste indispensable sur un serveur sans affichage, ou dans une session
    distante : la fenetre est la porte par defaut, pas la seule.
    """
    from getpass import getpass

    from .secrets import MISTRAL_SECRET, write_secret

    _print(f"{invite} (rien ne s'affiche pendant la saisie).")
    try:
        valeur = getpass(f"{etiquette} : ")
    except (EOFError, KeyboardInterrupt):
        _print("")
        return None
    if not valeur.strip():
        return None
    return write_secret(secret or MISTRAL_SECRET, valeur)


def cmd_set_gitlab_token(args: argparse.Namespace) -> int:
    """Enregistre le jeton GitLab de la remontee de signalements.

    Meme regle que pour la clef d'OCR, et pour la meme raison : un jeton passe
    en argument entre dans l'historique du shell et dans la liste des processus,
    ou n'importe quel programme de la machine peut le lire pendant qu'il
    s'execute.
    """
    from .errors import ApprovalUnavailable
    from .secrets import (
        GITLAB_ENV,
        GITLAB_SECRET,
        clear_secret,
        describe_secret,
        gitlab_setup_steps,
        prompt_and_store,
    )

    if args.remove:
        if clear_secret(GITLAB_SECRET):
            _print(f"{OK} Jeton supprime du fichier de secrets.")
        else:
            _print(f"{WARN} Aucun jeton enregistre : rien a supprimer.")
        return 0

    etat = describe_secret(GITLAB_SECRET, GITLAB_ENV)
    if args.show:
        if etat["configured"]:
            _print(f"{OK} Jeton present : {etat['length']} caracteres, depuis {etat['origin']}.")
        else:
            _print(
                f"{KO} Aucun jeton. Appelle l'outil `issue_set_token`, ou relance "
                "`aiw set-gitlab-token`."
            )
        return 0 if etat["configured"] else 1

    try:
        reglages = Config.load().issues
        base, projet = reglages.gitlab_base, reglages.project
    except AiwError:
        # Une configuration illisible bloque deja tout le reste ; elle ne doit
        # pas empecher d'enregistrer un jeton pour autant.
        base, projet = "https://gitlab.com", "(projet inconnu)"

    if etat["configured"] and str(etat["origin"]).endswith("(environnement)"):
        _print(
            f"{WARN} {GITLAB_ENV} est definie dans cet environnement : elle a la "
            "priorite sur le fichier. Ce que vous allez saisir ne servira que si "
            "cette variable disparait."
        )

    for etape in gitlab_setup_steps(base, projet):
        _print(f"     {etape}")
    _print("")

    usage = (
        "Ce jeton sert a chercher et publier des signalements sur le depot de la "
        f"passerelle ({base.rstrip('/')}/{projet}). Il est lu par la passerelle au "
        "moment d'interroger ce depot, et par rien d'autre."
    )
    if args.console:
        chemin = _saisir_dans_le_terminal(
            GITLAB_SECRET, "Colle ton jeton d'acces personnel GitLab", "Jeton"
        )
    else:
        _print("Une fenetre de saisie va s'ouvrir. Colle ton jeton GitLab dedans.")
        try:
            chemin = prompt_and_store(
                GITLAB_SECRET,
                titre="Jeton d'acces GitLab",
                label="Jeton d'acces personnel",
                usage=usage,
            )
        except ApprovalUnavailable as exc:
            _print(f"{WARN} Fenetre indisponible ({exc}). Saisie dans le terminal.")
            chemin = _saisir_dans_le_terminal(
                GITLAB_SECRET, "Colle ton jeton d'acces personnel GitLab", "Jeton"
            )

    if chemin is None:
        _print(f"{WARN} Saisie annulee. Rien n'a ete enregistre.")
        return 1
    _print(f"{OK} Jeton enregistre dans {chemin}")
    if os.name == "nt":
        _print(
            f"{WARN} Sous Windows, les droits du fichier suivent ceux du dossier "
            "parent : verifiez que votre profil n'est pas partage."
        )
    _print("     Relancez le serveur MCP pour qu'il le voie.")
    return 0


def cmd_test_dialog(_args: argparse.Namespace) -> int:
    """Affiche un dialogue de validation factice pour verifier la chaine graphique."""
    payload = {
        "mode": "approval",
        "kind": "commande",
        "action": "Test du portail de validation",
        "details": [
            ["Origine", "aiw test-dialog"],
            ["Effet reel", "aucun"],
        ],
        "body": (
            "Ceci est un test.\n\n"
            "Si tu vois cette fenetre, le canal de validation fonctionne : les\n"
            "demandes du serveur MCP s'afficheront de la meme facon.\n\n"
            "Reponds ce que tu veux, aucune action ne sera executee."
        ),
        "risk": "normal",
        "timeout_seconds": 120,
        "allow_session": True,
        "backend": "auto",
    }
    result = run_dialog_process(payload, timeout=140)
    _print(json.dumps(result, indent=2, ensure_ascii=False))
    if not result.get("ok"):
        _print(f"\n{KO} Aucun dialogue n'a pu s'afficher : toute action serait refusee.")
        return 1
    _print(f"\n{OK} Canal de validation operationnel ({result.get('backend')}).")
    return 0


def cmd_doctor(_args: argparse.Namespace) -> int:
    problems = 0

    _print(f"ai_wrapper {__version__}")
    _print(f"Python     {sys.version.split()[0]} ({sys.executable})")
    _print(f"Etat       {aiw_home()}")
    _print(f"Config     {config_path()}")
    _print("")

    for module, label, extra in (
        ("mcp", "SDK MCP", "pip install mcp"),
        ("openpyxl", "Excel (openpyxl)", "pip install openpyxl"),
        ("docx", "Word (python-docx)", "pip install python-docx"),
        ("playwright", "Navigateur (playwright)", "pip install playwright"),
    ):
        try:
            __import__(module)
        except ImportError:
            _print(f"{KO} {label} absent -> {extra}")
            problems += 1
        else:
            _print(f"{OK} {label}")

    try:
        import tkinter  # noqa: F401
    except ImportError:
        _print(f"{WARN} tkinter absent : repli sur MessageBox/zenity/kdialog/console.")
    else:
        _print(f"{OK} tkinter (dialogues detailles)")

    chromium = _chromium_status()
    if chromium is True:
        _print(f"{OK} Chromium installe")
    elif chromium is False:
        _print(f"{KO} Chromium absent -> python -m playwright install chromium")
        problems += 1

    _print("")
    try:
        config = Config.load()
    except AiwError as exc:
        _print(f"{KO} Configuration : {exc}")
        return problems + 1

    if not config.workspace_root:
        _print(f"{KO} Aucun dossier autorise -> aiw select-workspace")
        problems += 1
    else:
        root = Path(config.workspace_root)
        if root.is_dir():
            _print(f"{OK} Dossier autorise : {root}")
        else:
            _print(f"{KO} Le dossier autorise n'existe plus : {root}")
            problems += 1

    from .secrets import (
        GITLAB_ENV,
        GITLAB_SECRET,
        MISTRAL_ENV,
        MISTRAL_SECRET,
        describe_secret,
    )

    clef = describe_secret(MISTRAL_SECRET, MISTRAL_ENV)
    if clef["configured"]:
        _print(f"{OK} Clef Mistral : {clef['length']} caracteres, depuis {clef['origin']}")
    else:
        # Pas un probleme : la transcription PDF est une capacite parmi d'autres,
        # et tout le reste fonctionne sans clef.
        _print(f"{WARN} Aucune clef Mistral -> aiw set-mistral-key (transcription PDF)")

    jeton = describe_secret(GITLAB_SECRET, GITLAB_ENV)
    if jeton["configured"]:
        _print(f"{OK} Jeton GitLab : {jeton['length']} caracteres, depuis {jeton['origin']}")
    else:
        # Pas un probleme non plus, mais celui-ci se voit autrement : sans jeton,
        # les defauts de la passerelle restent dans la session ou ils sont
        # apparus, et personne ne les corrige.
        _print(
            f"{WARN} Aucun jeton GitLab -> aiw set-gitlab-token (remontee de "
            f"signalements vers {config.issues.project})"
        )

    for name in ("zenity", "kdialog"):
        if shutil.which(name):
            _print(f"{OK} {name} disponible (repli graphique)")

    if sys.platform.startswith("linux"):
        # Ce que voit *ce* terminal. Le serveur, lui, voit ce que son client MCP
        # lui transmet : s'il ne transmet rien, le serveur retrouve l'ecran au
        # demarrage de la meme facon, et l'ecrit dans son journal (stderr).
        ecran = os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")
        if ecran:
            _print(f"{OK} Ecran : {ecran}")
        else:
            retrouve = retrouver_affichage(os.environ)
            if retrouve.ajouts:
                _print(
                    f"{WARN} Ecran non transmis, retrouve : "
                    + ", ".join(f"{k}={v}" for k, v in retrouve.ajouts.items())
                )
            else:
                problems += 1
                _print(
                    f"{KO} Aucun ecran ({'; '.join(retrouve.notes)}) : aucune "
                    "fenetre de validation ne peut s'afficher, toute action sera refusee."
                )

    _print("")
    if problems:
        _print(f"{KO} {problems} probleme(s) a corriger.")
    else:
        _print(f"{OK} Tout est en place. Teste le dialogue avec : aiw test-dialog")
    return 1 if problems else 0


#: Interroge Playwright depuis un processus jetable. `sync_playwright()` laisse
#: une tache asyncio en vol quand on ne fait qu'interroger un chemin, et son
#: bruit d'arret polluerait la sortie du diagnostic.
_CHROMIUM_PROBE = (
    "from playwright.sync_api import sync_playwright\n"
    "with sync_playwright() as pw: print(pw.chromium.executable_path)\n"
)


def _chromium_status() -> bool | None:
    """`True` installe, `False` absent, `None` si Playwright n'est pas la."""
    try:
        import playwright  # noqa: F401
    except ImportError:
        return None
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _CHROMIUM_PROBE],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    chemin = (proc.stdout or "").strip().splitlines()
    return bool(chemin and Path(chemin[-1]).exists())


def cmd_serve(_args: argparse.Namespace) -> int:
    from .server import run

    run()
    return 0


# ------------------------------------------------------------------------- recettes

#: Codes de sortie de `aiw recette rejouer`, distincts pour qu'un script qui
#: l'enchaine sache ce qui s'est passe sans lire la sortie. Une erreur de
#: recette ou de famille (`recette_error`, `analysis_error`...) sort en 2,
#: comme toute `AiwError` de la ligne de commande.
SORTIE_REFUSEE = 1
SORTIE_EXPIREE = 3
SORTIE_SANS_FENETRE = 4
SORTIE_ERREUR_INTERNE = 5


def _paires(valeurs: list[str] | None) -> dict[str, str]:
    """`--source nom=chemin`, repete, en dictionnaire."""
    from .recettes.format import RecetteError

    paires: dict[str, str] = {}
    for brut in valeurs or []:
        nom, egal, chemin = brut.partition("=")
        if not egal or not nom.strip() or not chemin.strip():
            raise RecetteError(
                f"--source {brut!r} : attendu NOM=CHEMIN, par exemple "
                "--source releves=donnees/avril.csv."
            )
        if nom.strip() in paires:
            raise RecetteError(f"--source : la source {nom.strip()!r} est donnee deux fois.")
        paires[nom.strip()] = chemin.strip()
    return paires


def cmd_recette_lister(_args: argparse.Namespace) -> int:
    from .recettes.service import lister

    rendu = lister(Runtime())
    recettes = rendu["recettes"]
    if not recettes:
        _print(f"{WARN} Aucune recette dans {rendu['dossier']}/.")
        return 0
    _print(f"Recettes de {rendu['dossier']}/ :")
    for recette in recettes:
        if not recette["lisible"]:
            _print(f"{KO} {recette['chemin']}")
            _print(f"     {recette['erreur']}")
            continue
        _print(f"{OK} {recette['chemin']}")
        _print(f"     {recette['famille']} -> {recette['sortie']}  ({recette['creee_le']})")
        if recette["sources"]:
            _print(
                "     sources : "
                + ", ".join(f"{nom}={chemin}" for nom, chemin in recette["sources"].items())
            )
    if rendu.get("tronque"):
        _print(f"{WARN} {rendu['tronque']}")
    return 0


def cmd_recette_montrer(args: argparse.Namespace) -> int:
    from .recettes import format as fmt

    runtime = Runtime()
    guard = runtime.guard()
    recette = fmt.lire(guard, args.chemin)
    if args.json:
        _print(json.dumps(recette.to_dict(), indent=2, ensure_ascii=False))
        return 0
    actuelles = fmt.empreintes_sources(guard, recette.famille, recette.declaration)
    constats = fmt.ecarts(recette, actuelles)
    _print(f"Recette   {args.chemin}")
    _print(f"Famille   {recette.famille}")
    _print(f"Creee le  {recette.creee_le or '?'} (par {recette.origine or '?'})")
    _print(f"Ecrit     {recette.sortie()}")
    for nom, chemin in recette.sources().items():
        _print(f"Source    {nom} = {chemin}")
    if constats:
        for constat in constats:
            _print(f"{WARN} {constat}")
    elif actuelles:
        _print(f"{OK} Sources identiques a l'enregistrement.")
    _print("")
    _print(f"Rejouer : aiw recette rejouer {args.chemin}")
    return 0


def cmd_recette_rejouer(args: argparse.Namespace) -> int:
    """Rejoue une recette sous une fenetre de validation, sans agent."""
    import asyncio
    import time

    from .errors import ApprovalDenied, ApprovalExpired, ApprovalUnavailable
    from .recettes.service import rejouer

    runtime = Runtime()
    sources = _paires(args.source)
    params = {"chemin": args.chemin, "sources": sources, "sortie": args.sortie}
    debut = time.monotonic()

    def journaliser(status: str, detail: object = None) -> None:
        runtime.audit.record(
            tool="cli:recette_rejouer",
            status=status,
            params=params,
            detail=detail,
            duration_ms=int((time.monotonic() - debut) * 1000),
        )

    _print(f"Reconstruction de {args.chemin}, puis une fenetre de validation...")
    try:
        resultat = asyncio.run(
            rejouer(
                runtime,
                args.chemin,
                sources=sources,
                sortie=args.sortie,
                origine="aiw recette rejouer",
            )
        )
    except ApprovalExpired as exc:
        journaliser("refused", exc.to_dict())
        _print(f"{WARN} Personne n'a repondu a la fenetre dans le delai : rien n'a ete ecrit.")
        return SORTIE_EXPIREE
    except ApprovalDenied as exc:
        journaliser("refused", exc.to_dict())
        _print(f"{WARN} Refuse dans la fenetre de validation : rien n'a ete ecrit.")
        return SORTIE_REFUSEE
    except ApprovalUnavailable as exc:
        journaliser("refused", exc.to_dict())
        _print(f"{KO} Aucune fenetre de validation n'a pu s'afficher : rien n'a ete ecrit.")
        _print("     Verifie l'installation avec : aiw doctor, puis aiw test-dialog")
        return SORTIE_SANS_FENETRE
    except AiwError as exc:
        journaliser("refused", exc.to_dict())
        raise
    except Exception as exc:  # noqa: BLE001 - dernier filet : un message, pas une trace
        journaliser("error", f"{type(exc).__name__}: {exc}")
        _print(f"{KO} Erreur inattendue pendant l'ecriture : {type(exc).__name__}: {exc}")
        _print("     Rien ne garantit que l'ecriture a eu lieu : verifie le fichier de sortie.")
        return SORTIE_ERREUR_INTERNE

    journaliser("ok")
    ecrit = resultat.get("path") or resultat.get("chemin")
    _print(f"{OK} Ecrit : {ecrit}")
    if resultat.get("backup"):
        _print(f"     Ancienne version sauvegardee : {resultat['backup']}")
    for constat in resultat.get("recette", {}).get("ecarts") or []:
        _print(f"{WARN} {constat}")
    return 0


# ------------------------------------------------------------------------------ main


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aiw",
        description=(
            "Passerelle sous controle humain : navigateur, Excel, Word et commandes "
            "confinees pour agents IA."
        ),
    )
    parser.add_argument("--version", action="version", version=f"ai_wrapper {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    select = sub.add_parser(
        "select-workspace",
        help="Choisir le dossier dans lequel l'IA sera autorisee a travailler.",
    )
    select.add_argument(
        "path",
        nargs="?",
        help="Chemin du dossier. Omis, une fenetre de selection native s'ouvre.",
    )
    select.set_defaults(func=cmd_select_workspace)

    sub.add_parser("status", help="Afficher la configuration effective.").set_defaults(
        func=cmd_status
    )
    sub.add_parser("doctor", help="Verifier l'installation et le perimetre.").set_defaults(
        func=cmd_doctor
    )
    sub.add_parser(
        "test-dialog", help="Afficher un dialogue de validation factice."
    ).set_defaults(func=cmd_test_dialog)

    clef = sub.add_parser(
        "set-mistral-key",
        help="Enregistrer la clef d'API Mistral utilisee par la transcription PDF.",
        description=(
            "Ouvre une fenetre de saisie masquee, et enregistre la clef dans "
            "<AIW_HOME>/secrets.json, hors du dossier de travail. La clef n'est "
            "jamais donnee en argument : un argument entre dans l'historique du "
            "shell et dans la liste des processus. L'agent ne peut ni la lire, ni "
            "la fournir -- il peut seulement demander l'ouverture de la fenetre, "
            "avec l'outil `pdf_set_key`."
        ),
    )
    clef.add_argument(
        "--show", action="store_true", help="Dire si une clef est en place, sans l'afficher."
    )
    clef.add_argument("--remove", action="store_true", help="Supprimer la clef enregistree.")
    clef.add_argument(
        "--console",
        action="store_true",
        help="Saisir dans le terminal plutot que dans une fenetre (poste sans affichage).",
    )
    clef.set_defaults(func=cmd_set_mistral_key)

    jeton = sub.add_parser(
        "set-gitlab-token",
        help="Enregistrer le jeton GitLab utilise par la remontee de signalements.",
        description=(
            "Ouvre une fenetre de saisie masquee, et enregistre le jeton dans "
            "<AIW_HOME>/secrets.json, hors du dossier de travail. Comme la clef "
            "d'OCR, il n'est jamais donne en argument : un argument entre dans "
            "l'historique du shell et dans la liste des processus. L'agent ne peut "
            "ni le lire, ni le fournir -- il peut seulement demander l'ouverture de "
            "la fenetre, avec l'outil `issue_set_token`."
        ),
    )
    jeton.add_argument(
        "--show", action="store_true", help="Dire si un jeton est en place, sans l'afficher."
    )
    jeton.add_argument("--remove", action="store_true", help="Supprimer le jeton enregistre.")
    jeton.add_argument(
        "--console",
        action="store_true",
        help="Saisir dans le terminal plutot que dans une fenetre (poste sans affichage).",
    )
    jeton.set_defaults(func=cmd_set_gitlab_token)

    sub.add_parser("serve", help="Demarrer le serveur MCP (stdio).").set_defaults(func=cmd_serve)

    audit = sub.add_parser("audit", help="Afficher les derniers evenements du journal.")
    audit.add_argument("-n", "--number", type=int, default=30, help="Nombre d'evenements.")
    audit.set_defaults(func=cmd_audit)

    recette = sub.add_parser(
        "recette",
        help="Lister, montrer ou rejouer un travail enregistre, sans agent.",
        description=(
            "Une recette est ecrite dans le dossier autorise a chaque execution validee "
            "d'un plan d'analyse, d'un chantier cartographique ou d'un plan PowerPoint. "
            "Tous les chemins sont relatifs au dossier autorise."
        ),
    )
    actions = recette.add_subparsers(dest="action", required=True)
    actions.add_parser("lister", help="Les recettes du dossier autorise.").set_defaults(
        func=cmd_recette_lister
    )
    montrer = actions.add_parser("montrer", help="Ce qu'une recette fait, et ses sources.")
    montrer.add_argument("chemin", help="Recette, relative au dossier autorise.")
    montrer.add_argument("--json", action="store_true", help="La recette complete, en JSON.")
    montrer.set_defaults(func=cmd_recette_montrer)
    rejeu = actions.add_parser(
        "rejouer",
        help="Reconstruire le travail et l'ecrire, sous une fenetre de validation.",
        description=(
            "Reconstruit le plan depuis la recette (sources relues, etapes recalculees) "
            "puis ouvre la meme fenetre de validation que l'outil de l'agent. Codes de "
            f"sortie : 0 ecrit, {SORTIE_REFUSEE} refuse, 2 erreur de recette ou de "
            f"calcul, {SORTIE_EXPIREE} fenetre expiree, {SORTIE_SANS_FENETRE} aucune "
            f"fenetre possible, {SORTIE_ERREUR_INTERNE} erreur inattendue."
        ),
    )
    rejeu.add_argument("chemin", help="Recette, relative au dossier autorise.")
    rejeu.add_argument(
        "--source",
        action="append",
        metavar="NOM=CHEMIN",
        help="Remplacer une source (repetable). Chemin relatif au dossier autorise.",
    )
    rejeu.add_argument(
        "--sortie",
        metavar="CHEMIN",
        help="Ecrire ailleurs (meme extension), relatif au dossier autorise.",
    )
    rejeu.set_defaults(func=cmd_recette_rejouer)

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdout()
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except AiwError as exc:
        _print(f"{KO} [{exc.code}] {exc.message}")
        if exc.hint:
            _print(f"     {exc.hint}")
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
