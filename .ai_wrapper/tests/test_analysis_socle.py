"""Socle du module d'analyse : second gardien, temporaire, configuration, outils.

Ce que ces tests garantissent, et qui ne doit jamais regresser :

* le temporaire est confine exactement comme le dossier autorise ;
* il ne peut pas se trouver dans le dossier autorise, ni l'inverse ;
* la purge ne sort jamais de sa racine et n'emporte jamais la racine ;
* aucun outil du socle n'ecrit dans le dossier autorise ;
* la passerelle demarre sans les bibliotheques scientifiques.
"""

from __future__ import annotations

import ast
import dataclasses
import json
import os
import re
from pathlib import Path

import pytest

import aiw
from aiw.analysis import (
    INSTALL_COMMAND,
    RUN_ID_PATTERN,
    ScratchSpace,
    missing_dependencies,
    require_deps,
)
from aiw.analysis.scratch import run_created_at, validate_run_id
from aiw.config import AnalysisConfig, Config, analysis_scratch_root
from aiw.controllers.analysis import AnalysisController, bound_result
from aiw.errors import AnalysisError, ConfigError, FeatureDisabled, PathOutsideWorkspace
from aiw.runtime import Runtime
from aiw.security import ScratchGuard, WorkspaceGuard
from aiw.server import build_server


@pytest.fixture
def scratch_root(tmp_path: Path) -> Path:
    return tmp_path / "etat-aiw" / "analysis"


@pytest.fixture
def scratch(scratch_root: Path, workspace: Path) -> ScratchGuard:
    return ScratchGuard(scratch_root, workspace)


@pytest.fixture
def space(scratch: ScratchGuard) -> ScratchSpace:
    return ScratchSpace(scratch)


@pytest.fixture
def controller(
    scratch: ScratchGuard, guard: WorkspaceGuard
) -> AnalysisController:
    return AnalysisController(AnalysisConfig(), guard, scratch)


# --------------------------------------------------------------- confinement


def test_la_racine_est_creee_a_la_demande(scratch_root: Path, workspace: Path) -> None:
    assert not scratch_root.exists()
    guard = ScratchGuard(scratch_root, workspace)
    assert guard.root.is_dir()


def test_racine_dans_le_dossier_autorise_refusee(workspace: Path) -> None:
    """Sinon une ecriture non validee atterrirait chez l'utilisateur."""
    with pytest.raises(ConfigError, match="dossier autorise"):
        ScratchGuard(workspace / "temporaire", workspace)


def test_dossier_autorise_dans_la_racine_refuse(tmp_path: Path) -> None:
    """L'inverse est aussi dangereux : la purge emporterait ses fichiers."""
    racine = tmp_path / "englobant"
    atelier = racine / "atelier"
    atelier.mkdir(parents=True)
    with pytest.raises(ConfigError, match="purge"):
        ScratchGuard(racine, atelier)


def test_sans_dossier_autorise_la_racine_est_acceptee(scratch_root: Path) -> None:
    """Le temporaire doit etre purgeable au demarrage, avant toute selection."""
    assert ScratchGuard(scratch_root).root.is_dir()


def test_racine_qui_est_un_fichier_refusee(tmp_path: Path) -> None:
    fichier = tmp_path / "analysis"
    fichier.write_text("", encoding="utf-8")
    with pytest.raises(ConfigError, match="pas un dossier"):
        ScratchGuard(fichier)


@pytest.mark.parametrize(
    "candidate",
    [
        "..",
        "../secret.txt",
        "run/../../ailleurs.txt",
        "~/.ssh/id_rsa",
        "~",
        "file:///etc/passwd",
        "https://exemple.fr/page",
        "\\\\serveur\\partage\\fichier.txt",
        "//serveur/partage/fichier.txt",
        "",
        "   ",
        "run\x00.csv",
    ],
)
def test_evasions_refusees(scratch: ScratchGuard, candidate: str) -> None:
    with pytest.raises(PathOutsideWorkspace):
        scratch.resolve(candidate)


def test_chemin_absolu_hors_racine_refuse(scratch: ScratchGuard, outside: Path) -> None:
    with pytest.raises(PathOutsideWorkspace):
        scratch.resolve(str(outside / "secret.txt"))


def test_le_message_parle_du_temporaire_pas_du_dossier_autorise(scratch: ScratchGuard) -> None:
    """Deux perimetres distincts : un refus doit dire lequel a ete franchi."""
    with pytest.raises(PathOutsideWorkspace) as exc:
        scratch.resolve("../ailleurs.txt")
    assert "temporaire d'analyse" in exc.value.message
    assert "analysis_status" in (exc.value.hint or "")


@pytest.mark.skipif(os.name != "nt", reason="noms reserves specifiques a Windows")
@pytest.mark.parametrize("candidate", ["CON", "nul.csv", "run/COM1", "aux"])
def test_peripheriques_windows_refuses(scratch: ScratchGuard, candidate: str) -> None:
    with pytest.raises(PathOutsideWorkspace):
        scratch.resolve(candidate)


@pytest.mark.skipif(
    os.name == "nt", reason="la creation de liens symboliques demande des droits sous Windows"
)
def test_lien_symbolique_vers_l_exterieur_refuse(scratch: ScratchGuard, outside: Path) -> None:
    (scratch.root / "raccourci").symlink_to(outside)
    with pytest.raises(PathOutsideWorkspace):
        scratch.resolve("raccourci/secret.txt")


def test_chemin_relatif_resolu_dans_la_racine(scratch: ScratchGuard) -> None:
    cible = scratch.resolve("20260821-142233-a7f2/donnees.csv")
    assert cible.parent.parent == scratch.root
    assert scratch.display(cible) == "20260821-142233-a7f2/donnees.csv"


# -------------------------------------------------------------------- purge


def test_purge_refuse_la_racine(scratch: ScratchGuard) -> None:
    with pytest.raises(PathOutsideWorkspace, match="racine"):
        scratch.purge(scratch.root)


def test_purge_refuse_un_chemin_exterieur(scratch: ScratchGuard, outside: Path) -> None:
    with pytest.raises(PathOutsideWorkspace):
        scratch.purge(outside / "secret.txt")
    assert (outside / "secret.txt").exists()


def test_purge_refuse_une_chaine_brute(scratch: ScratchGuard) -> None:
    """Une chaine n'est jamais passee par resolve() : elle n'a rien a faire ici."""
    with pytest.raises(PathOutsideWorkspace, match="resolve"):
        scratch.purge("20260821-142233-a7f2")  # type: ignore[arg-type]


def test_purge_supprime_et_renvoie_la_taille(scratch: ScratchGuard) -> None:
    cible = scratch.resolve("20260821-142233-a7f2/donnees.csv")
    scratch.ensure_parent(cible)
    # En octets : `write_text` traduirait les fins de ligne sous Windows et la
    # taille attendue dependrait alors de la plateforme.
    cible.write_bytes(b"a,b\n1,2\n")
    libere = scratch.purge(cible.parent)
    assert libere == 8
    assert not cible.parent.exists()


def test_purge_d_un_absent_ne_leve_pas(scratch: ScratchGuard) -> None:
    assert scratch.purge(scratch.resolve("20260821-142233-a7f2")) == 0


# ------------------------------------------------------------------ executions


def test_new_run_cree_un_dossier_identifiable(space: ScratchSpace) -> None:
    run_id = space.new_run()
    assert RUN_ID_PATTERN.match(run_id)
    assert (space.guard.root / run_id).is_dir()


def test_la_date_de_creation_se_lit_sur_l_identifiant(space: ScratchSpace) -> None:
    """Aucun fichier de metadonnees : la purge doit survivre a un arret brutal."""
    run_id = space.new_run()
    infos = space.list_runs()
    assert [info.run_id for info in infos] == [run_id]
    assert infos[0].created_at.startswith(run_created_at(run_id).strftime("%Y-%m-%d"))
    assert infos[0].age_minutes < 1


@pytest.mark.parametrize(
    "candidate", ["../..", "..", "run", "", "   ", "20260821-142233", "20260821-142233-ZZZZ"]
)
def test_run_id_invalide_refuse(space: ScratchSpace, candidate: str) -> None:
    with pytest.raises(AnalysisError, match="run_id"):
        space.run_dir(candidate)
    with pytest.raises(AnalysisError, match="run_id"):
        space.purge_run(candidate)


def test_run_id_qui_remonte_ne_supprime_rien(space: ScratchSpace, workspace: Path) -> None:
    with pytest.raises(AnalysisError):
        space.purge_run("../..")
    assert workspace.is_dir()
    assert space.guard.root.is_dir()


def test_resolve_in_refuse_une_evasion_par_le_nom_relatif(space: ScratchSpace) -> None:
    run_id = space.new_run()
    with pytest.raises(PathOutsideWorkspace):
        space.resolve_in(run_id, "../../ailleurs.csv")


def test_execution_inconnue_signalee(space: ScratchSpace) -> None:
    with pytest.raises(AnalysisError, match="inconnue"):
        space.run_dir("20200101-000000-abcd")


def test_purge_run_libere_la_place(space: ScratchSpace) -> None:
    run_id = space.new_run()
    space.resolve_in(run_id, "donnees.csv").write_bytes(b"a,b\n")
    resultat = space.purge_run(run_id)
    assert resultat["removed"] is True
    assert resultat["freed_bytes"] == 4
    assert space.list_runs() == []


def test_purge_par_anciennete(space: ScratchSpace) -> None:
    recent = space.new_run()
    ancien = "20200101-000000-abcd"
    space.guard.resolve(ancien).mkdir()

    assert space.purge_older_than(60) == [ancien]
    assert [info.run_id for info in space.list_runs()] == [recent]


def test_purge_par_anciennete_desactivable(space: ScratchSpace) -> None:
    space.guard.resolve("20200101-000000-abcd").mkdir()
    assert space.purge_older_than(0) == []


def test_les_entrees_etrangeres_sont_ignorees(space: ScratchSpace) -> None:
    """Le temporaire appartient au module, mais il ne supprime pas ce qu'il n'a pas ecrit."""
    intrus = space.guard.resolve("notes-personnelles")
    intrus.mkdir()
    assert space.list_runs() == []
    assert space.purge_older_than(1) == []
    assert intrus.exists()


# ------------------------------------------------------------------ dependances


def test_require_deps_dit_comment_installer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("aiw.analysis.missing_dependencies", lambda: ["numpy", "plotly"])
    with pytest.raises(FeatureDisabled) as exc:
        require_deps()
    assert "numpy, plotly" in exc.value.message
    assert INSTALL_COMMAND in exc.value.message


def test_require_deps_passe_quand_tout_est_la(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("aiw.analysis.missing_dependencies", lambda: [])
    require_deps()


def test_une_dependance_absente_est_nommee_par_sa_distribution() -> None:
    """« sklearn absent » enverrait vers un `pip install sklearn` qui n'installe pas ca."""
    assert "sklearn" not in missing_dependencies()


def test_aucun_import_lourd_au_niveau_module() -> None:
    """La passerelle doit demarrer sans numpy : ce test le verifie sur la source.

    Plus solide qu'un controle de `sys.modules`, qu'un autre test pourrait
    polluer en important pandas de son cote.
    """
    lourds = {"numpy", "pandas", "scipy", "sklearn", "plotly", "statsmodels"}
    fautifs: list[str] = []
    for fichier in Path(aiw.__file__).parent.rglob("*.py"):
        arbre = ast.parse(fichier.read_text(encoding="utf-8"), filename=str(fichier))
        for noeud in arbre.body:  # niveau module uniquement
            noms: list[str] = []
            if isinstance(noeud, ast.Import):
                noms = [alias.name for alias in noeud.names]
            elif isinstance(noeud, ast.ImportFrom) and noeud.module:
                noms = [noeud.module]
            for nom in noms:
                if nom.split(".")[0] in lourds:
                    fautifs.append(f"{fichier.name}: {nom}")
    assert not fautifs, f"import lourd au niveau module : {fautifs}"


# --------------------------------------------------------------- configuration


def test_valeurs_par_defaut_presentes() -> None:
    analysis = Config().analysis
    assert analysis.enabled is True
    assert analysis.max_terms == 5
    assert analysis.random_seed == 20260821


def test_aucun_reglage_ne_dispense_de_la_validation_ni_de_la_sauvegarde() -> None:
    """Ces trois cles etaient affichees par workspace_status sans rien regler :
    l'ecriture du rapport est toujours validee et precedee d'une sauvegarde.
    Une cle restee dans un config.json ancien est ignoree, pas refusee."""
    noms = {f.name for f in dataclasses.fields(AnalysisConfig)}
    assert not noms & {"require_approval_for_writes", "backup_before_write", "timeout_seconds"}
    ancien = Config.from_dict({"analysis": {"require_approval_for_writes": False}})
    assert ancien.summary()["analysis"]["approval_required_for_writes"] is True


def test_aller_retour_disque(tmp_path: Path, workspace: Path) -> None:
    cfg = Config()
    cfg.set_workspace(workspace)
    cfg.analysis.max_clusters = 12
    cible = tmp_path / "config.json"
    cfg.save(cible)
    assert Config.load(cible).analysis.max_clusters == 12


@pytest.mark.parametrize(
    ("champ", "valeur", "motif"),
    [
        ("obs_per_term", 2, "obs_per_term"),
        ("max_terms", 0, "max_terms"),
        ("max_terms", 13, "max_terms"),
        ("max_clusters", 1, "max_clusters"),
        ("max_clusters", 31, "max_clusters"),
        ("cv_folds", 1, "cv_folds"),
        ("plotly_js", "svg", "plotly_js"),
    ],
)
def test_valeurs_invalides_refusees(champ: str, valeur: object, motif: str) -> None:
    cfg = Config()
    setattr(cfg.analysis, champ, valeur)
    with pytest.raises(ConfigError, match=motif):
        cfg.validate()


def test_le_resume_annonce_le_temporaire() -> None:
    resume = Config().summary()["analysis"]
    assert resume["scratch_root"] == str(analysis_scratch_root())
    assert set(resume) >= {
        "enabled",
        "approval_required_for_writes",
        "max_rows",
        "max_terms",
        "max_clusters",
        "random_seed",
        "scratch_root",
    }


def test_le_temporaire_suit_aiw_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AIW_HOME", str(tmp_path / "ailleurs"))
    assert analysis_scratch_root() == tmp_path / "ailleurs" / "analysis"


# ------------------------------------------------------------------ controleur


def test_status_repond_meme_sans_dependances(
    controller: AnalysisController, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aiw.controllers.analysis.missing_dependencies", lambda: ["numpy"])
    etat = controller.status()
    assert etat["dependencies"]["installed"] is False
    assert etat["dependencies"]["install_command"] == INSTALL_COMMAND
    assert any("numpy" in avertissement for avertissement in etat["warnings"])


def test_status_repond_meme_desactive(scratch: ScratchGuard, guard: WorkspaceGuard) -> None:
    config = AnalysisConfig(enabled=False)
    controleur = AnalysisController(config, guard, scratch)
    assert controleur.status()["enabled"] is False
    with pytest.raises(FeatureDisabled):
        controleur.list_scratch()
    with pytest.raises(FeatureDisabled):
        controleur.purge_scratch("20260821-142233-a7f2")


def test_status_annonce_les_outils_reellement_disponibles(controller: AnalysisController) -> None:
    assert controller.status()["available_tools"] == [
        "analysis_status",
        "analysis_prepare",
        "analysis_describe",
        "analysis_plan_construire",
        "analysis_plan_executer",
        "analysis_scratch_list",
        "analysis_scratch_purge",
    ]


def test_status_dit_ou_est_passe_le_travail_des_outils_retires(
    controller: AnalysisController,
) -> None:
    """Un agent qui a lu une ancienne documentation cherchera `analysis_full` :
    le statut lui dit ou le travail est passe, plutot que de le laisser
    conclure a une panne."""
    retires = controller.status()["retired_tools"]
    assert set(retires) == {
        "analysis_transform",
        "analysis_transfer_function",
        "analysis_regression",
        "analysis_clustering",
        "analysis_automaton",
        "analysis_full",
        "analysis_report_write",
    }
    assert retires["analysis_full"] == "etape comparaison/comparer d'un plan"
    assert not set(retires) & set(controller.status()["available_tools"])


def test_status_n_annonce_ni_plus_ni_moins_que_les_outils_enregistres(
    controller: AnalysisController,
) -> None:
    """La liste annoncee est ce sur quoi l'agent se fonde ; elle doit etre exacte.

    Une liste recopiee a la main ne se compare qu'a elle-meme : c'est ainsi que
    `pdf_status` a annonce sept outils pour huit exposes pendant plusieurs
    versions. La reference est le nom passe a `@guarded()`, qui enregistre
    reellement l'outil aupres du serveur MCP.
    """
    source = (
        Path(aiw.__file__).parent / "tools" / "analysis_tools.py"
    ).read_text(encoding="utf-8")
    enregistres = set(re.findall(r'@guarded\(runtime, "(analysis_[a-z_0-9]+)"\)', source))
    assert set(controller.status()["available_tools"]) == enregistres


def test_status_donne_la_regle_de_k_max(controller: AnalysisController) -> None:
    """k_max depend de n : donner un nombre serait faux pour tous les jeux sauf un."""
    assert controller.status()["limits"]["k_max_rule"] == "k_max = min(5, n // 10)"


def test_list_et_purge_via_le_controleur(controller: AnalysisController) -> None:
    run_id = controller.scratch.new_run()
    controller.scratch.resolve_in(run_id, "figures/f1.json").parent.mkdir(parents=True)
    controller.scratch.resolve_in(run_id, "figures/f1.json").write_text("{}", encoding="utf-8")

    detail = controller.list_scratch(run_id)
    assert detail["files"] == [{"path": "figures/f1.json", "size_bytes": 2}]

    controller.purge_scratch(run_id)
    assert controller.list_scratch()["runs"] == []


# ------------------------------------------------------- plafond de contexte


def test_bound_result_laisse_passer_ce_qui_tient() -> None:
    petit = {"step": "status", "runs": [1, 2, 3]}
    assert bound_result(petit, 20_000) is petit


def test_bound_result_tronque_la_plus_longue_liste() -> None:
    gros = {"step": "status", "runs": [{"run_id": f"r{i}" * 20} for i in range(500)]}
    borne = bound_result(gros, 2_000)
    assert len(str(borne)) < 2_500
    assert borne["truncated"] is True
    assert len(borne["runs"]) < 500
    assert any("tronque" in avertissement for avertissement in borne["warnings"])


def test_bound_result_ne_tronque_pas_ses_propres_avertissements() -> None:
    gros = {"warnings": ["a" * 200 for _ in range(50)]}
    borne = bound_result(gros, 500)
    assert len(borne["warnings"]) == 50


def test_les_reponses_du_socle_sont_bornees(
    scratch: ScratchGuard, guard: WorkspaceGuard
) -> None:
    """Aucune reponse d'outil ne doit noyer le contexte de l'agent."""
    config = AnalysisConfig(max_result_chars=1_200)
    controleur = AnalysisController(config, guard, scratch)
    for _ in range(60):
        controleur.scratch.new_run()

    liste = controleur.list_scratch()
    assert liste["truncated"] is True
    assert len(liste["runs"]) < 60
    assert len(json.dumps(liste, ensure_ascii=False)) <= 1_200
    assert any("tronque" in avertissement for avertissement in liste["warnings"])


# --------------------------------------------------------------------- runtime


def test_le_controleur_est_invalide_au_changement_de_dossier(
    runtime: Runtime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AIW_CONFIG", str(tmp_path / "ailleurs" / "config.json"))
    premier = runtime.analysis()
    autre = tmp_path / "second-atelier"
    autre.mkdir()
    runtime.set_workspace(autre)
    assert runtime.analysis() is not premier
    assert runtime.scratch_guard() is not premier.scratch.guard


def test_powerpoint_et_texte_aussi_invalides(
    runtime: Runtime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un controleur ne doit jamais survivre au dossier pour lequel il a ete construit."""
    monkeypatch.setenv("AIW_CONFIG", str(tmp_path / "ailleurs" / "config.json"))
    pptx, texte = runtime.powerpoint(), runtime.text()
    autre = tmp_path / "troisieme-atelier"
    autre.mkdir()
    runtime.set_workspace(autre)
    assert runtime.powerpoint() is not pptx
    assert runtime.text() is not texte


def test_le_temporaire_est_hors_du_dossier_autorise(runtime: Runtime, workspace: Path) -> None:
    racine = runtime.scratch_guard().root
    assert not str(racine).startswith(str(workspace))


def test_purge_au_demarrage(runtime: Runtime) -> None:
    space = ScratchSpace(runtime.scratch_guard())
    ancien = "20200101-000000-abcd"
    space.guard.resolve(ancien).mkdir()
    recent = space.new_run()

    assert runtime.purge_stale_scratch() == [ancien]
    assert [info.run_id for info in space.list_runs()] == [recent]


def test_purge_au_demarrage_ignoree_si_desactive(runtime: Runtime) -> None:
    runtime.config.analysis.enabled = False
    space = ScratchSpace(runtime.scratch_guard())
    space.guard.resolve("20200101-000000-abcd").mkdir()
    assert runtime.purge_stale_scratch() == []


async def test_l_exploration_survit_a_l_arret(runtime: Runtime) -> None:
    """Rien ne dit qu'une exploration a servi : elle survit a l'arret, et c'est
    la purge par anciennete qui la reprend au demarrage suivant."""
    controleur = runtime.analysis()
    exploration = controleur.scratch.new_run()

    await runtime.shutdown()
    assert [info.run_id for info in controleur.scratch.list_runs()] == [exploration]


# ---------------------------------------------------------------- outils MCP


async def test_les_outils_d_analyse_s_enregistrent(runtime: Runtime) -> None:
    tools = await build_server(runtime).list_tools()
    noms = {tool.name for tool in tools}
    analyse = {nom for nom in noms if nom.startswith("analysis_")}
    assert analyse == {
        "analysis_status",
        "analysis_prepare",
        "analysis_describe",
        "analysis_plan_construire",
        "analysis_plan_executer",
        "analysis_scratch_list",
        "analysis_scratch_purge",
    }


async def test_appel_de_analysis_status(runtime: Runtime) -> None:
    resultat = await build_server(runtime).call_tool("analysis_status", {})
    assert resultat


async def test_un_run_id_invalide_devient_un_message_exploitable(runtime: Runtime) -> None:
    server = build_server(runtime)
    with pytest.raises(Exception, match="analysis_error"):
        await server.call_tool("analysis_scratch_purge", {"run_id": "../.."})


async def test_aucun_outil_du_socle_ne_touche_au_dossier_autorise(
    runtime: Runtime, workspace: Path
) -> None:
    """L'invariant de la famille : le calcul ecrit dans le temporaire, nulle part ailleurs."""
    avant = sorted(str(p.relative_to(workspace)) for p in workspace.rglob("*"))
    server = build_server(runtime)

    run_id = runtime.analysis().scratch.new_run()
    await server.call_tool("analysis_status", {})
    await server.call_tool("analysis_scratch_list", {})
    await server.call_tool("analysis_scratch_list", {"run_id": run_id})
    await server.call_tool("analysis_scratch_purge", {"run_id": run_id})

    apres = sorted(str(p.relative_to(workspace)) for p in workspace.rglob("*"))
    assert avant == apres


def test_le_portail_n_est_appele_qu_aux_endroits_prevus() -> None:
    """Un geste validable, et un seul depuis la fin de la refonte :
    `analysis_plan_executer` (to_do_analysis_refonte.md §2).
    `analysis_report_write`, qui ecrivait le rapport d'une execution par
    `run_id`, a ete retire avec le modele qu'il servait.

    Tout le reste explore ou calcule -- dans un temporaire ou en memoire --
    sans rien ecrire chez l'utilisateur. Un `approve_preview` ailleurs
    signifierait qu'une autre ecriture chez lui existe -- ou qu'un calcul
    demande une validation qu'il ne peut pas juger.
    """
    racine = Path(aiw.__file__).parent
    for fichier in (
        *sorted((racine / "analysis").rglob("*.py")),
        racine / "controllers" / "analysis.py",
        racine / "controllers" / "analysis_plan.py",
    ):
        source = fichier.read_text(encoding="utf-8")
        assert "approve_preview" not in source, fichier.name
        assert "ApprovalRequest" not in source, fichier.name

    outils = (racine / "tools" / "analysis_tools.py").read_text(encoding="utf-8")
    assert outils.count("approve_preview(") == 1
    corps = outils.split("async def analysis_plan_executer")[1].split("@mcp.tool()")[0]
    assert corps.count("approve_preview(") == 1


def test_le_controleur_separe_l_apercu_de_l_application() -> None:
    """C'est cette separation qui rend l'invariant verifiable en revue."""
    from aiw.controllers.analysis_plan import PlanAnalyseController

    assert hasattr(PlanAnalyseController, "preview_executer")
    assert hasattr(PlanAnalyseController, "apply_executer")


def test_le_module_de_calcul_ignore_le_runtime_et_mcp() -> None:
    """`src/aiw/analysis/` ne connait ni Runtime, ni portail de validation, ni MCP.

    C'est ce qui rend verifiable en revue qu'aucun calcul ne peut ecrire hors du
    temporaire : le paquet n'a tout simplement pas de quoi le faire.
    """
    interdits = {"mcp", "runtime", "approval", "mcp_compat"}
    fautifs: list[str] = []
    for fichier in (Path(aiw.__file__).parent / "analysis").rglob("*.py"):
        arbre = ast.parse(fichier.read_text(encoding="utf-8"), filename=str(fichier))
        for noeud in ast.walk(arbre):
            noms: list[str] = []
            if isinstance(noeud, ast.Import):
                noms = [alias.name for alias in noeud.names]
            elif isinstance(noeud, ast.ImportFrom) and noeud.module:
                noms = noeud.module.split(".")
            if interdits & set(noms):
                fautifs.append(f"{fichier.name}: {noms}")
    assert not fautifs, f"le calcul ne doit pas connaitre ces modules : {fautifs}"


def test_validate_run_id_rend_la_forme_nettoyee() -> None:
    assert validate_run_id("  20260821-142233-a7f2  ") == "20260821-142233-a7f2"
