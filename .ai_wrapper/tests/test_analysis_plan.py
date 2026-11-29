"""Le mecanisme du plan d'analyse (to_do_analysis_refonte.md §2, etape 1 du §8).

Ce que ces tests garantissent, et qui ne doit jamais regresser :

* la **declaration** est refusee avant tout calcul -- et avant toute lecture
  de fichier -- quand elle sort du catalogue ferme, de l'arite, des
  parametres admis, ou qu'une etape prend en entree la sortie d'une autre ;
* la **construction** calcule reellement, en memoire, sans rien ecrire dans le
  dossier autorise, et echoue en entier sans rien enregistrer ;
* `resultats_rendus_a_l_agent` ne designe que des cles de premier niveau du
  resume reellement produit ;
* l'**execution** n'ecrit qu'apres validation, revérifie l'empreinte avant la
  fenetre et avant l'ecriture, et retire le plan du registre ;
* l'**empreinte** generique garde la surface d'erreur de chaque famille.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.analysis.plan import DemandeResultats, PlanAnalyse, selectionner_resultats
from aiw.analysis.plan_catalogue import CATALOGUE
from aiw.analysis.plans_ouverts import RegistrePlans
from aiw.approval.gate import DenyAllGate
from aiw.config import AnalysisConfig
from aiw.controllers.analysis_plan import PlanAnalyseController, plan_depuis_dicts
from aiw.empreinte import empreinte_structure, json_sur, verifier_empreinte
from aiw.errors import (
    AnalysisError,
    DocumentError,
    MappingError,
    PathOutsideWorkspace,
)
from aiw.runtime import Runtime
from aiw.server import build_server

avec_analyse = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)

# ======================================================================= donnees


def _config() -> AnalysisConfig:
    # Reglages reduits : le mecanisme se verifie sur sa forme, pas sur la
    # precision d'une recherche exhaustive.
    return AnalysisConfig(
        max_terms=2,
        screen_top_features=8,
        beam_width=4,
        cv_folds=3,
        cv_repeats=1,
        max_clusters=3,
        stability_draws=3,
    )


@pytest.fixture
def registre() -> RegistrePlans:
    return RegistrePlans()


@pytest.fixture
def controleur(guard, registre: RegistrePlans) -> PlanAnalyseController:
    return PlanAnalyseController(_config(), guard, registre)


def _ecrire_essai(workspace: Path, nom: str = "essai.csv", n: int = 120) -> str:
    import numpy as np

    rng = np.random.default_rng(20260821)
    x1 = rng.uniform(1.0, 10.0, n)
    x2 = rng.uniform(1.0, 10.0, n)
    y = 2.0 * x1 + 0.5 * x2 + 0.1 * rng.normal(size=n)
    lignes = ["x1;x2;y"]
    lignes += [f"{a:.6f};{b:.6f};{c:.6f}" for a, b, c in zip(x1, x2, y, strict=True)]
    (workspace / nom).write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return nom


def _ecrire_signal(workspace: Path) -> str:
    import numpy as np

    t = np.arange(256) * 0.01
    s = np.sin(2 * np.pi * 5.0 * t)
    lignes = ["t;s"] + [f"{a:.6f};{b:.6f}" for a, b in zip(t, s, strict=True)]
    (workspace / "signal.csv").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return "signal.csv"


def _source(nom: str = "mesures", chemin: str = "essai.csv", **spec) -> dict:
    return {"nom": nom, "chemin": chemin, "display_path": chemin, "spec": spec}


def _etape_regression(nom: str = "modele", entree: str = "mesures", **params) -> dict:
    return {
        "nom_sortie": nom,
        "domaine": "regression",
        "operation": "regress",
        "entrees": [entree],
        "params": {"target": "y", "functions": ["id"], **params},
    }


def _sortie(chemin: str = "rapport.html", resultats: list | None = None) -> dict:
    return {
        "rapport": {"chemin": chemin, "display_path": chemin},
        "resultats_rendus_a_l_agent": resultats or [],
    }


def _contenu(workspace: Path) -> list[str]:
    return sorted(str(p.relative_to(workspace)) for p in workspace.rglob("*"))


# ================================================================ empreinte


def test_empreinte_generique_stable_et_insensible_a_l_ordre() -> None:
    a = {"b": 1, "a": [1, 2]}
    b = {"a": [1, 2], "b": 1}
    assert empreinte_structure(a) == empreinte_structure(b)
    assert len(empreinte_structure(a)) == 16


def test_empreinte_generique_leve_l_erreur_de_la_famille() -> None:
    """Parametree par le type d'erreur : un refus cote analyse n'est pas une
    `MappingError` (§2.7)."""
    with pytest.raises(AnalysisError, match="plan d'analyse"):
        verifier_empreinte({"a": 1}, "0" * 16, error=AnalysisError, quoi="plan d'analyse", hint=None)


def test_l_empreinte_cartographique_garde_mapping_error() -> None:
    from aiw.mapping.gardes import empreinte as carto

    structure = {"etapes": [1]}
    carto.verifier_empreinte(structure, carto.empreinte_structure(structure))
    with pytest.raises(MappingError, match="chantier"):
        carto.verifier_empreinte({"etapes": [1, 2]}, carto.empreinte_structure(structure))


def test_json_sur_rend_du_json_natif() -> None:
    import math

    assert json_sur({"x": math.nan, "y": (1, 2), 3: Path("a")}) == {
        "x": None,
        "y": [1, 2],
        "3": "a",
    }


# ============================================================== declaration


def test_le_catalogue_a_six_couples_d_operation_sur_cinq_domaines() -> None:
    """« Six entrees, jamais sept » -- quatre transformees comptent pour une
    ligne du tableau du §2.2, mais pour quatre couples."""
    assert set(CATALOGUE) == {
        ("regression", "regress"),
        ("transformee", "fourier"),
        ("transformee", "laplace"),
        ("transformee", "abel"),
        ("transformee", "transfer"),
        ("clustering", "cluster"),
        ("automate", "automaton"),
        ("comparaison", "comparer"),
    }
    assert CATALOGUE[("transformee", "transfer")].arite == 2
    assert all(e.arite == 1 for c, e in CATALOGUE.items() if c[1] != "transfer")


def _plan(**surcharges) -> PlanAnalyse:
    return plan_depuis_dicts(
        surcharges.get("sources", [_source()]),
        surcharges.get("etapes", [_etape_regression()]),
        surcharges.get("sortie", _sortie()),
    )


def test_couple_inconnu_refuse_avant_toute_lecture(controleur, workspace) -> None:
    """Le fichier n'existe meme pas : c'est le catalogue qui refuse, pas la lecture."""
    etape = {**_etape_regression(), "operation": "regresser"}
    with pytest.raises(AnalysisError, match="absente du catalogue"):
        controleur.construire([_source(chemin="inexistant.csv")], [etape], _sortie())


def test_arite_verifiee(workspace) -> None:
    etape = _etape_regression()
    etape["entrees"] = ["mesures", "autres"]
    with pytest.raises(AnalysisError, match="1 source"):
        _plan(sources=[_source(), _source("autres")], etapes=[etape])


def test_transfer_refuse_la_meme_source_deux_fois() -> None:
    etape = {
        "nom_sortie": "h",
        "domaine": "transformee",
        "operation": "transfer",
        "entrees": ["mesures", "mesures"],
        "params": {"input_signal": "x1", "output_signal": "y"},
    }
    with pytest.raises(AnalysisError, match="deux fois"):
        _plan(etapes=[etape])


def test_une_etape_ne_prend_pas_la_sortie_d_une_autre() -> None:
    """Le message nomme la nature de ce qui a ete demande (§2.2)."""
    etapes = [_etape_regression(), _etape_regression("second", entree="modele")]
    with pytest.raises(AnalysisError, match="regression/regress, pas un jeu"):
        _plan(etapes=etapes)


def test_source_inconnue_liste_les_sources() -> None:
    with pytest.raises(AnalysisError, match="Sources declarees : mesures"):
        _plan(etapes=[_etape_regression(entree="absente")])


def test_parametre_non_prevu_refuse_en_listant_les_admis() -> None:
    with pytest.raises(AnalysisError, match="non prevu.*Parametres admis"):
        _plan(etapes=[_etape_regression(eval="__import__('os')")])


def test_parametre_obligatoire_absent() -> None:
    etape = _etape_regression()
    del etape["params"]["target"]
    with pytest.raises(AnalysisError, match="obligatoire.*target"):
        _plan(etapes=[etape])


@pytest.mark.parametrize("nom", ["Modele", "a b", "../x", "", "x" * 41])
def test_nom_d_etape_ferme(nom: str) -> None:
    with pytest.raises(AnalysisError, match="invalide"):
        _plan(etapes=[_etape_regression(nom)])


def test_noms_uniques_entre_sources_et_etapes() -> None:
    with pytest.raises(AnalysisError, match="deja utilise"):
        _plan(etapes=[_etape_regression("mesures")])


def test_plan_sans_etape_refuse() -> None:
    with pytest.raises(AnalysisError, match="au moins une etape"):
        _plan(etapes=[])


def test_rapport_non_html_refuse() -> None:
    with pytest.raises(AnalysisError, match=r"\.html"):
        _plan(sortie=_sortie("rapport.docx"))


def test_resultats_etape_absente_ou_nommee_deux_fois() -> None:
    with pytest.raises(AnalysisError, match="absente du plan"):
        _plan(sortie=_sortie(resultats=[{"etape": "autre", "champs": ["r2"]}]))
    with pytest.raises(AnalysisError, match="deux fois"):
        _plan(
            sortie=_sortie(
                resultats=[
                    {"etape": "modele", "champs": ["r2"]},
                    {"etape": "modele", "champs": ["k_max"]},
                ]
            )
        )


def test_cle_demandee_deux_fois_refusee() -> None:
    with pytest.raises(AnalysisError, match="deux fois.*r2"):
        DemandeResultats(etape="modele", champs=("r2", "r2"))


def test_les_objets_du_plan_ne_portent_aucun_chemin_resolu() -> None:
    """Danger n2 : un objet du plan qui memoriserait un `Path` rouvrirait
    l'invariant n1. Le chemin reste la chaine declaree."""
    plan = _plan()
    for objet in (*plan.sources, *plan.etapes, plan.sortie, plan):
        for valeur in vars(objet).values():
            assert not isinstance(valeur, Path)


# ============================================================ selection pure


def test_selection_ne_rend_que_les_cles_demandees() -> None:
    resume = {"r2": 0.9, "k_max": 3, "retenu": {"r2": 0.9}}
    assert selectionner_resultats(resume, ("r2",), "modele") == {"r2": 0.9}


def test_selection_refuse_un_chemin_compose() -> None:
    """Aucun `getattr` en chaine : « retenu.r2 » n'est pas une cle (§2.4, regle 1)."""
    with pytest.raises(AnalysisError, match="Cles disponibles : r2, retenu"):
        selectionner_resultats({"r2": 0.9, "retenu": {"r2": 0.9}}, ("retenu.r2",), "modele")


# ============================================================== construction


@avec_analyse
def test_construire_calcule_sans_rien_ecrire(controleur, registre, workspace) -> None:
    _ecrire_essai(workspace)
    avant = _contenu(workspace)

    reponse = controleur.construire(
        [_source()],
        [_etape_regression()],
        _sortie(resultats=[{"etape": "modele", "champs": ["n_effectif", "r2", "terms"]}]),
    )

    assert _contenu(workspace) == avant
    assert len(reponse["empreinte"]) == 16
    assert set(reponse["resultats"]["modele"]) == {"n_effectif", "r2", "terms"}
    assert reponse["resultats"]["modele"]["n_effectif"] == 120
    assert "regression/regress(mesures) -> modele" in reponse["texte"]
    assert "essai.csv" in reponse["texte"]
    assert registre.get(reponse["plan_id"]).empreinte == reponse["empreinte"]
    json.dumps(reponse)  # la reponse est du JSON natif


@avec_analyse
def test_la_structure_porte_le_report_par_etape(controleur, registre, workspace) -> None:
    _ecrire_essai(workspace)
    reponse = controleur.construire([_source()], [_etape_regression()], _sortie())
    etape = registre.get(reponse["plan_id"]).structure["etapes"][0]
    assert set(etape["report"]) == {"resume", "explication", "candidats", "settings", "warnings"}
    assert etape["report"]["explication"], "l'explication de la regression est reprise telle quelle"
    assert etape["report"]["settings"]["cv_folds"] == 3


@avec_analyse
def test_cle_absente_du_resume_refusee_sans_plan_enregistre(
    controleur, registre, workspace
) -> None:
    _ecrire_essai(workspace)
    with pytest.raises(AnalysisError, match="Cles disponibles : .*n_effectif"):
        controleur.construire(
            [_source()],
            [_etape_regression()],
            _sortie(resultats=[{"etape": "modele", "champs": ["formule_magique"]}]),
        )
    assert len(registre) == 0


@avec_analyse
def test_cle_conditionnelle_absente_hors_prony(controleur, workspace) -> None:
    """`poles` n'existe qu'en Prony : la validation attend le resume reel (regle 2)."""
    chemin = _ecrire_signal(workspace)
    etape = {
        "nom_sortie": "spectre",
        "domaine": "transformee",
        "operation": "fourier",
        "entrees": ["sig"],
        "params": {"signal": "s"},
    }
    source = _source("sig", chemin, columns={"t": {"role": "abscisse"}})
    reponse = controleur.construire([source], [etape], _sortie())
    assert "transformee/fourier(sig) -> spectre" in reponse["texte"]
    with pytest.raises(AnalysisError, match="poles"):
        controleur.construire(
            [source], [etape], _sortie(resultats=[{"etape": "spectre", "champs": ["poles"]}])
        )


@avec_analyse
def test_tout_ou_rien_a_la_construction(controleur, registre, workspace) -> None:
    """Une etape en echec apres une etape reussie : rien n'est enregistre."""
    _ecrire_essai(workspace)
    etapes = [_etape_regression(), _etape_regression("second", target="absente")]
    with pytest.raises(AnalysisError, match="absente"):
        controleur.construire([_source()], etapes, _sortie())
    assert len(registre) == 0


@avec_analyse
def test_refus_sous_vingt_observations_propage(controleur, registre, workspace) -> None:
    _ecrire_essai(workspace, n=12)
    with pytest.raises(AnalysisError):
        controleur.construire([_source()], [_etape_regression()], _sortie())
    assert len(registre) == 0


@avec_analyse
def test_rapport_hors_dossier_refuse_avant_calcul(controleur, registre, workspace) -> None:
    _ecrire_essai(workspace)
    with pytest.raises(PathOutsideWorkspace):
        controleur.construire([_source()], [_etape_regression()], _sortie("../fuite.html"))
    assert len(registre) == 0


@avec_analyse
def test_rapport_autre_que_html_refuse_avant_calcul(controleur, registre, workspace) -> None:
    """Repris de l'ancien `analysis_report_write` : le rapport est un `.html`,
    et le refus tombe des la lecture du plan, avant toute source lue."""
    _ecrire_essai(workspace)
    with pytest.raises(AnalysisError, match="fichier .html"):
        controleur.construire([_source()], [_etape_regression()], _sortie("rapport.txt"))
    assert len(registre) == 0


@avec_analyse
def test_derive_en_dictionnaire_refuse_en_montrant_la_forme(controleur, workspace) -> None:
    """`derive` est une liste ordonnee : un dictionnaire `{nom: expression}`
    echouait sur un `AttributeError` sans rapport avec l'erreur reelle."""
    from aiw.errors import DatasetError

    _ecrire_essai(workspace)
    source = _source()
    source["spec"] = {**source.get("spec", {}), "derive": {"x1_ln": "ln(x1)"}}
    with pytest.raises(DatasetError, match=r'\[\{"name": .*"expr"'):
        controleur.construire([source], [_etape_regression()], _sortie())


def test_la_reponse_du_plan_reste_bornee_etape_par_etape(guard) -> None:
    """Repris de l'ancien `analysis_full` : une etape bavarde ne deborde pas le
    contexte de l'agent, et elle n'evince pas les chiffres d'une autre etape --
    chaque etape recoit sa part du plafond."""
    import json

    from aiw.analysis.plans_ouverts import RegistrePlans
    from aiw.config import AnalysisConfig
    from aiw.controllers.analysis_plan import PlanAnalyseController

    petit = PlanAnalyseController(AnalysisConfig(max_result_chars=4000), guard, RegistrePlans())
    bavarde = {"classement": [{"modele": "x" * 50} for _ in range(400)], "warnings": []}
    sobre = {"r2_cv": 0.87, "warnings": []}
    borne = petit._borner({"bavarde": bavarde, "sobre": sobre})

    assert len(json.dumps(borne["bavarde"], ensure_ascii=False)) <= 4000 // 4
    assert borne["bavarde"]["truncated"] is True
    assert borne["sobre"] == sobre


@avec_analyse
def test_source_hors_dossier_refusee(controleur, workspace) -> None:
    with pytest.raises(PathOutsideWorkspace):
        controleur.construire([_source(chemin="../ailleurs/x.csv")], [_etape_regression()], _sortie())


@avec_analyse
def test_la_lecture_en_memoire_egale_la_relecture_du_temporaire(tmp_path, workspace) -> None:
    """Les fonctions de calcul ont toujours recu le jeu *relu* du CSV normalise :
    le plan doit leur donner exactement le meme."""
    from aiw.analysis.dataset import (
        DatasetPaths,
        lire_jeu,
        load_prepared,
        prepare_dataset,
        relire_comme_prepare,
    )

    _ecrire_essai(workspace)
    source = workspace / "essai.csv"
    reglages = {
        "max_rows": 200_000,
        "max_columns": 200,
        "max_source_bytes": 10**8,
        "random_seed": 1,
    }
    dossier = tmp_path / "tmp-prep"
    dossier.mkdir()
    chemins = DatasetPaths(
        data=dossier / "d.csv", schema=dossier / "s.json", meta=dossier / "m.json", log=dossier / "l.json"
    )
    prepare_dataset(source, "essai.csv", {}, run_id="r", dataset="principal", paths=chemins, **reglages)
    relu, _ = load_prepared(chemins)
    memoire = relire_comme_prepare(
        lire_jeu(source, "essai.csv", {}, run_id="r", dataset="principal", **reglages)
    )
    assert list(relu.columns) == list(memoire.columns)
    assert (relu.dtypes == memoire.dtypes).all()
    assert relu.equals(memoire)


# ================================================================== execution


@avec_analyse
def test_executer_ecrit_le_rapport_construit_et_retire_le_plan(
    controleur, registre, workspace
) -> None:
    _ecrire_essai(workspace)
    reponse = controleur.construire(
        [_source()],
        [_etape_regression()],
        _sortie(resultats=[{"etape": "modele", "champs": ["r2"]}]),
    )
    construit = registre.get(reponse["plan_id"])

    apercu = controleur.preview_executer(reponse["plan_id"], reponse["empreinte"])
    assert apercu.body == reponse["texte"]
    assert not (workspace / "rapport.html").exists(), "l'apercu n'ecrit rien"

    ecrit = controleur.apply_executer(apercu)
    assert (workspace / "rapport.html").read_text(encoding="utf-8") == construit.html
    assert ecrit["resultats"] == reponse["resultats"]
    assert len(registre) == 0
    with pytest.raises(AnalysisError, match="introuvable"):
        controleur.preview_executer(reponse["plan_id"], reponse["empreinte"])


@avec_analyse
def test_empreinte_perimee_refusee_avant_la_fenetre(controleur, workspace) -> None:
    _ecrire_essai(workspace)
    reponse = controleur.construire([_source()], [_etape_regression()], _sortie())
    with pytest.raises(AnalysisError, match="Empreinte de plan d'analyse invalide"):
        controleur.preview_executer(reponse["plan_id"], "0" * 16)
    assert not (workspace / "rapport.html").exists()


@avec_analyse
def test_structure_modifiee_apres_apercu_refusee_a_l_ecriture(
    controleur, registre, workspace
) -> None:
    _ecrire_essai(workspace)
    reponse = controleur.construire([_source()], [_etape_regression()], _sortie())
    apercu = controleur.preview_executer(reponse["plan_id"], reponse["empreinte"])
    registre.get(reponse["plan_id"]).structure["etapes"][0]["params"]["alpha"] = 0.5
    with pytest.raises(AnalysisError, match="Empreinte"):
        controleur.apply_executer(apercu)
    assert not (workspace / "rapport.html").exists()


@avec_analyse
def test_fichier_change_pendant_la_fenetre(controleur, workspace) -> None:
    _ecrire_essai(workspace)
    reponse = controleur.construire([_source()], [_etape_regression()], _sortie())
    apercu = controleur.preview_executer(reponse["plan_id"], reponse["empreinte"])
    (workspace / "rapport.html").write_text("intrus", encoding="utf-8")
    with pytest.raises(DocumentError, match="a change"):
        controleur.apply_executer(apercu)


@avec_analyse
def test_fichier_existant_sauvegarde(controleur, workspace) -> None:
    _ecrire_essai(workspace)
    (workspace / "rapport.html").write_text("ancien", encoding="utf-8")
    reponse = controleur.construire([_source()], [_etape_regression()], _sortie())
    apercu = controleur.preview_executer(reponse["plan_id"], reponse["empreinte"])
    assert apercu.action.startswith("REMPLACER")
    ecrit = controleur.apply_executer(apercu)
    assert ecrit["backup"]


# ============================================================ chemin MCP reel


def _reduire(runtime: Runtime) -> None:
    for cle, valeur in vars(_config()).items():
        setattr(runtime.config.analysis, cle, valeur)


@avec_analyse
async def test_chemin_mcp_construire_puis_executer(runtime: Runtime, workspace) -> None:
    _reduire(runtime)
    _ecrire_essai(workspace)
    serveur = build_server(runtime)
    await serveur.call_tool(
        "analysis_plan_construire",
        {"sources": [_source()], "etapes": [_etape_regression()], "sortie": _sortie()},
    )
    registre = runtime.analysis_plans()
    assert len(registre) == 1
    plan_id, construit = next(iter(registre._ouverts.items()))

    await serveur.call_tool(
        "analysis_plan_executer", {"plan_id": plan_id, "empreinte": construit.empreinte}
    )
    assert (workspace / "rapport.html").is_file()
    assert len(registre) == 0


class _GateQuiExpire(DenyAllGate):
    """La fenetre s'affiche et personne ne repond."""

    async def request(self, req):  # type: ignore[no-untyped-def]
        from aiw.approval.types import ApprovalDecision

        return ApprovalDecision(approved=False, backend="timeout", expire=True)


async def _executer_sous(gate, config, tmp_path, workspace, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("AIW_HOME", str(tmp_path / "aiw-home"))
    monkeypatch.setenv("AIW_CONFIG", str(tmp_path / "aiw-home" / "config.json"))
    runtime = Runtime(config=config, gate=gate)
    _reduire(runtime)
    _ecrire_essai(workspace)
    reponse = runtime.analysis_plan().construire(
        [_source()], [_etape_regression()], _sortie()
    )
    with pytest.raises(Exception) as refus:
        await build_server(runtime).call_tool(
            "analysis_plan_executer",
            {"plan_id": reponse["plan_id"], "empreinte": reponse["empreinte"]},
        )
    assert not (workspace / "rapport.html").exists()
    return runtime, str(refus.value)


@avec_analyse
async def test_un_refus_de_l_utilisateur_retire_le_plan(
    config, tmp_path, workspace, monkeypatch
) -> None:
    """Il a vu ce que le plan ecrirait et l'a ecarte : le garder ne servirait
    qu'a le rejouer contre son avis."""
    runtime, message = await _executer_sous(
        DenyAllGate(), config, tmp_path, workspace, monkeypatch
    )
    assert "approval_denied" in message
    assert len(runtime.analysis_plans()) == 0


@avec_analyse
async def test_une_fenetre_expiree_garde_le_plan(
    config, tmp_path, workspace, monkeypatch
) -> None:
    """Personne n'a rien decide : le plan reste soumissible avec le meme id."""
    runtime, message = await _executer_sous(
        _GateQuiExpire(), config, tmp_path, workspace, monkeypatch
    )
    assert "approval_expired" in message
    assert len(runtime.analysis_plans()) == 1


async def test_le_registre_est_vide_a_l_arret(runtime: Runtime) -> None:
    from aiw.analysis.plan import PlanConstruit

    registre = runtime.analysis_plans()
    registre.enregistrer(
        PlanConstruit(plan=None, structure={}, empreinte="", html="", resultats={}, warnings=[])  # type: ignore[arg-type]
    )
    await runtime.shutdown()
    assert len(registre) == 0


def test_le_registre_est_invalide_au_changement_de_dossier(
    runtime: Runtime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AIW_CONFIG", str(tmp_path / "ailleurs" / "config.json"))
    registre, controleur = runtime.analysis_plans(), runtime.analysis_plan()
    autre = tmp_path / "autre-atelier"
    autre.mkdir()
    runtime.set_workspace(autre)
    assert runtime.analysis_plans() is not registre
    assert runtime.analysis_plan() is not controleur


def test_identifiants_imprevisibles() -> None:
    from aiw.analysis.plan import PlanConstruit

    registre = RegistrePlans()
    vide = PlanConstruit(plan=None, structure={}, empreinte="", html="", resultats={}, warnings=[])  # type: ignore[arg-type]
    ids = {registre.enregistrer(vide) for _ in range(50)}
    assert len(ids) == 50
    assert all(len(i) == 16 for i in ids)
