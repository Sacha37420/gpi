"""Configuration, portail de validation et enregistrement des outils MCP."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from aiw.approval import ApprovalRequest, AutoApproveGate
from aiw.approval.gate import DenyAllGate
from aiw.config import Config
from aiw.errors import ApprovalDenied, ApprovalUnavailable, WorkspaceNotSelected
from aiw.resources import FAMILIES
from aiw.runtime import Runtime
from aiw.server import build_server

# ------------------------------------------------------------------------ configuration


def test_aller_retour_disque(tmp_path: Path, workspace: Path) -> None:
    cfg = Config()
    cfg.set_workspace(workspace)
    cfg.commands.allowed = ["git"]
    target = tmp_path / "config.json"
    cfg.save(target)

    relu = Config.load(target)
    assert relu.workspace_root == str(workspace)
    assert relu.commands.allowed == ["git"]
    assert relu.workspace_selected_at


def test_cles_inconnues_ignorees(tmp_path: Path) -> None:
    target = tmp_path / "config.json"
    target.write_text('{"version": 1, "inconnu": 42, "browser": {"headless": true}}', "utf-8")
    assert Config.load(target).browser.headless is True


def test_configuration_dans_le_dossier_de_travail_refusee(workspace: Path) -> None:
    """Sinon une commande autorisee pourrait reecrire ses propres autorisations."""
    cfg = Config()
    cfg.set_workspace(workspace)
    with pytest.raises(Exception, match="dossier"):
        cfg.validate(workspace / "config.json")


def test_valeurs_invalides_refusees(workspace: Path) -> None:
    cfg = Config()
    cfg.approval.timeout_seconds = 1
    with pytest.raises(Exception, match="timeout_seconds"):
        cfg.validate()


# ---------------------------------------------------------------------------- portail


async def test_refus_leve_une_erreur() -> None:
    with pytest.raises(ApprovalDenied):
        await DenyAllGate().require(ApprovalRequest(kind="commande", action="Test"))


async def test_acceptation_enregistre_la_demande() -> None:
    gate = AutoApproveGate()
    decision = await gate.require(ApprovalRequest(kind="excel", action="Ecrire A1"))
    assert decision.approved
    assert gate.requests[0].action == "Ecrire A1"


def test_auto_approbation_interdite_hors_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AIW_TESTING", raising=False)
    with pytest.raises(ApprovalUnavailable):
        AutoApproveGate()
    monkeypatch.setenv("AIW_TESTING", "1")


# ---------------------------------------------------------------------------- runtime


def test_sans_dossier_choisi_tout_est_refuse(tmp_path: Path) -> None:
    runtime = Runtime(config=Config(), gate=AutoApproveGate())
    assert not runtime.workspace_selected
    with pytest.raises(WorkspaceNotSelected):
        runtime.guard()


def test_changement_de_dossier_invalide_les_controleurs(
    runtime: Runtime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AIW_CONFIG", str(tmp_path / "ailleurs" / "config.json"))
    premier = runtime.excel()
    autre = tmp_path / "second-atelier"
    autre.mkdir()
    runtime.set_workspace(autre)
    assert runtime.excel() is not premier
    assert runtime.guard().root == Path(os.path.realpath(autre))


# --------------------------------------------------------------- derive du dossier partage


def test_pas_de_derive_signalee_sans_changement_externe(runtime: Runtime) -> None:
    assert runtime.workspace_drift() is None


def test_le_propre_changement_de_la_session_n_est_pas_signale_comme_une_derive(
    runtime: Runtime, tmp_path: Path
) -> None:
    autre = tmp_path / "propre-dossier"
    autre.mkdir()
    runtime.set_workspace(autre)
    assert runtime.workspace_drift() is None


def test_le_changement_d_une_autre_session_est_signale(runtime: Runtime, tmp_path: Path) -> None:
    """`~/.aiw/config.json` est unique par machine : une autre session (ou la
    CLI) peut le reecrire pendant que celle-ci tourne. `workspace_drift` doit
    le signaler plutot que de laisser cette session pretendre etre a jour."""
    premier = tmp_path / "premier"
    premier.mkdir()
    runtime.set_workspace(premier)

    autre = tmp_path / "autre-session"
    autre.mkdir()
    time.sleep(0.01)  # granularite non nulle du mtime sur certains systemes de fichiers
    config_disque = Config.load()
    config_disque.set_workspace(autre)
    config_disque.save()

    derive = runtime.workspace_drift()
    assert derive is not None
    assert derive["dossier_charge_par_cette_session"] == str(premier)
    assert derive["dossier_actuel_sur_le_disque"] == str(autre)


# ------------------------------------------------------------------------- outils MCP


async def test_tous_les_outils_s_enregistrent(runtime: Runtime) -> None:
    """Valide aussi la generation des schemas JSON par le SDK MCP."""
    server = build_server(runtime)
    tools = await server.list_tools()
    noms = {tool.name for tool in tools}

    attendus = {
        "workspace_status",
        "workspace_select",
        "workspace_list",
        "workspace_read_text",
        "audit_tail",
        "browser_navigate",
        "browser_snapshot",
        "browser_click",
        "browser_type",
        "browser_close",
        "excel_describe",
        "excel_read",
        "excel_write",
        "excel_append_rows",
        "excel_sheet",
        "word_read",
        "word_create",
        "word_replace_text",
        "command_policy",
        "command_run",
    }
    assert attendus <= noms
    assert all(tool.description for tool in tools), "chaque outil doit etre documente"


async def test_appel_de_workspace_status(runtime: Runtime) -> None:
    server = build_server(runtime)
    result = await server.call_tool("workspace_status", {})
    assert result


async def test_erreur_metier_convertie_en_message(runtime: Runtime) -> None:
    server = build_server(runtime)
    with pytest.raises(Exception, match="path_outside_workspace|forbidden_command"):
        await server.call_tool("command_run", {"program": "powershell", "args": []})


# --------------------------------------------------------------------- resources MCP


async def test_une_resource_par_famille(runtime: Runtime) -> None:
    """Documentation hierarchisee : une Resource adressable par famille,

    plutot qu'un seul bloc d'instructions couvrant les douze a la fois.
    """
    server = build_server(runtime)
    resources = await server.list_resources()
    uris = {str(r.uri) for r in resources}

    attendues = {
        f"aiw://docs/{slug}" for slug in ("excel", "word", "cartographie", "signalement")
    }
    assert attendues <= uris
    assert len(resources) == len(FAMILIES)
    assert all(r.description for r in resources), "chaque Resource doit etre documentee"


async def test_lecture_d_une_resource_rend_son_contenu(runtime: Runtime) -> None:
    server = build_server(runtime)
    contents = await server.read_resource("aiw://docs/excel")
    texte = "".join(
        c.content if isinstance(c.content, str) else c.content.decode("utf-8") for c in contents
    )
    assert "excel_write" in texte
    assert "excel_extend_formula" in texte


async def test_instructions_renvoient_vers_les_resources(runtime: Runtime) -> None:
    """Les regles par famille vivent dans les Resources, pas dans le bloc

    d'instructions envoye a chaque connexion : celui-ci doit rester court et
    se contenter d'y renvoyer.
    """
    server = build_server(runtime)
    assert "aiw://docs/excel" in server.instructions
    assert "aiw://docs/cartographie" in server.instructions
    # Une regle autrefois specifique a une famille (ex. Georisques/DRIAS) ne
    # doit plus etre detaillee ici : elle a demenage dans sa Resource.
    #
    # **Pourquoi un plafond, et pourquoi celui-ci.** Ce bloc part vers **tout
    # client MCP, a chaque connexion, pour toujours** : il se paie a chaque
    # session de chaque agent, et personne ne le relit jamais pour l'alleger.
    # Le plafond existe donc pour empecher qu'il regrossisse famille apres
    # famille, chacune ajoutant « seulement trois lignes ».
    #
    # **Il est passe de 60 a 65 le 22 septembre 2026, et c'est une decision de
    # l'utilisateur**, prise apres qu'un lot a bute dessus : la base etait a 58
    # lignes, et l'ajout d'une famille ne laissait plus la place a la regle que
    # sa specification exigeait. Le lot a remonte le conflit sans toucher a
    # cette ligne, et c'est ainsi qu'il fallait faire.
    #
    # **Relever n'est donc pas la marche normale.** Si tu butes ici, la reponse
    # par defaut reste de deplacer ton texte dans la Resource de ta famille --
    # c'est ce que la premiere phrase de cette docstring demande. Relever une
    # seconde fois se decide comme la premiere : en le remontant, pas en
    # editant ce nombre.
    assert len(server.instructions.splitlines()) < 65
