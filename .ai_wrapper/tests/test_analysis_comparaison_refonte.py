"""Comparaison inter-branches refondue (to_do_analysis_refonte.md §3.5, etape 4a).

Ce que ces tests garantissent :

* **verrouillage** (§3.7) -- `statut`, `raison` et `metrique` d'une branche se
  posent a la construction et ne changent que par une methode dediee, y
  compris quand `comparer()` agit sur une branche qu'elle n'a pas produite ;
* **`resume_agent()`** rend a l'agent le detail que le rapport savait deja
  dire, les listes par pli agregees ;
* **les deux stubs** -- « transfert » garde sa ligne avec la vraie raison,
  « clusters_transfert » est retiree ;
* **la branche « clusters »** dit, partout, qu'elle n'a pas les garanties de
  `clustering/cluster` ;
* **la divergence** entre modele note et modele detaille n'est signalee que
  si elle existe ;
* **une seule source** pour l'arrondi et pour le nom de la metrique.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import aiw
from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.errors import AnalysisError

pytestmark = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)

REGLAGES = {
    "obs_per_term": 10,
    "max_terms": 2,
    "screen_top_features": 8,
    "max_models": 200_000,
    "beam_width": 4,
    "alpha": 0.05,
    "beta_min": 0.02,
    "delta_r2_min": 0.001,
    "cv_folds": 3,
    "cv_repeats": 1,
    "seed": 20260821,
    "min_lignes": 20,
}
CLUSTER_REGLAGES = {
    "max_clusters": 3,
    "min_cluster_size": 20,
    "min_silhouette_gain": 0.02,
    "stability_draws": 3,
    "stability_ari_min": 0.70,
    "seed": 20260821,
}

_ANALYSE = Path(aiw.__file__).parent / "analysis"


def _jeu(n: int = 160):
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(4)
    x1 = rng.uniform(1.0, 10.0, n)
    x2 = rng.uniform(1.0, 10.0, n)
    y = 2.0 * x1 + 0.5 * x2 + 0.3 * rng.normal(size=n)
    schema = {
        "columns": [
            {"name": nom, "type": "float", "is_constant": False, "missing_share": 0.0,
             "strictly_positive": True, "has_zero": False, "has_negative": False, "role": None}
            for nom in ("x1", "x2", "y")
        ]
    }
    return pd.DataFrame({"x1": x1, "x2": x2, "y": y}), schema


def _comparer(branches, options=None):
    from aiw.analysis.pipeline import run_full

    frame, schema = _jeu()
    return run_full(
        frame, schema, "y", [], branches, options or {"functions": ["id"]},
        REGLAGES, CLUSTER_REGLAGES,
    )


# ============================================================ verrouillage


def test_le_sort_d_une_branche_ne_s_affecte_pas() -> None:
    from aiw.analysis.pipeline import BranchResult

    branche = BranchResult(nom="directe", statut="evaluee", metrique="rmse")
    for champ in ("statut", "raison", "metrique"):
        with pytest.raises(AttributeError, match="ne s'affecte pas"):
            setattr(branche, champ, "autre")


def test_les_transitions_passent_par_des_methodes() -> None:
    from aiw.analysis.pipeline import BranchResult

    branche = BranchResult(nom="directe")
    branche.declarer_sans_valeur("ne bat pas la moyenne")
    assert (branche.statut, branche.raison) == ("sans valeur", "ne bat pas la moyenne")
    autre = BranchResult(nom="clusters")
    autre.retenir()
    assert autre.statut == "retenue"
    # Les mesures, elles, restent des valeurs calculees apres coup.
    autre.erreur_cv = 0.5


def test_aucune_affectation_directe_du_sort_dans_la_comparaison() -> None:
    fautifs = []
    arbre = ast.parse((_ANALYSE / "pipeline.py").read_text(encoding="utf-8"))
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Assign):
            for cible in noeud.targets:
                if (
                    isinstance(cible, ast.Attribute)
                    and cible.attr in {"statut", "raison", "metrique"}
                    and not (isinstance(cible.value, ast.Name) and cible.value.id == "self")
                ):
                    fautifs.append(noeud.lineno)
    assert not fautifs


def test_la_metrique_est_posee_a_la_construction_sur_toutes_les_lignes() -> None:
    resultat = _comparer(
        ["directe", "transfert"], {"functions": ["id"], "target_threshold": 12.0}
    )
    assert {b.metrique for b in resultat["branches"]} == {"taux_erreur"}


# ============================================================ resume_agent


def test_resume_agent_fusionne_le_detail_agrege() -> None:
    resultat = _comparer(["directe"])
    directe = resultat["branches"][0]
    resume = directe.resume_agent()
    assert set(directe.to_dict()) <= set(resume)
    detail = resume["detail"]
    assert detail["termes"] == directe.detail["termes"]
    assert detail["modele_complet"]["terms"] == directe.detail["termes"]
    # Une liste par pli se resume ; elle ne se recopie pas.
    assert set(detail["termes_par_pli"]) == {"n", "min", "max", "moyenne"}
    assert detail["termes_par_pli"]["n"] == len(directe.detail["termes_par_pli"])


def test_l_agregation_d_une_liste_par_pli() -> None:
    from aiw.analysis.pipeline import _agreger

    assert _agreger([3, 5, 4]) == {"n": 3, "min": 3.0, "max": 5.0, "moyenne": 4.0}
    assert _agreger([["a"], ["a", "b"]]) == {"n": 2, "min": 1.0, "max": 2.0, "moyenne": 1.5}
    assert _agreger([{"x": 1}]) == {"n": 1}


# ================================================================== stubs


def test_transfert_garde_sa_ligne_avec_la_vraie_raison() -> None:
    from aiw.analysis.pipeline import BRANCHES, RAISON_TRANSFERT

    resultat = _comparer(["directe", "transfert"])
    transfert = next(b for b in resultat["branches"] if b.nom == "transfert")
    assert transfert.raison == RAISON_TRANSFERT
    assert "groupement par essai" in RAISON_TRANSFERT
    assert "clusters_transfert" not in BRANCHES


# ======================================================= branche clusters


def test_la_branche_clusters_dit_ce_qu_elle_n_est_pas() -> None:
    from aiw.analysis.pipeline import NOTE_CLUSTERS, ResultatComparaison
    from aiw.analysis.report import Document

    resultat = _comparer(["directe", "clusters"])
    clusters = next(b for b in resultat["branches"] if b.nom == "clusters")
    assert clusters.applicable
    assert clusters.resume_agent()["note"] == NOTE_CLUSTERS
    assert NOTE_CLUSTERS in resultat["warnings"]
    document = Document(titre="plan")
    ResultatComparaison(nom="cmp", resultat=resultat).rapporter(
        document, theme="auto", plotly_js="cdn"
    )
    html = document.rendre()
    assert "stabilite ARI" in html and "a k heuristique" in html
    # Ce que le rapport composite portait, et que la section du plan reprend.
    assert "Donnees" in html and resultat["folds_fingerprint"] in html


# ============================================================= divergence


def _comparaison_factice(termes):
    from aiw.analysis.pipeline import BranchResult

    return {"branches": [BranchResult(nom="directe", detail={"termes": termes})]}


def test_divergence_signalee_seulement_si_elle_existe() -> None:
    from aiw.analysis.pipeline import divergence_directe

    assert divergence_directe(_comparaison_factice(["x1", "x2"]), ["x2", "x1"]) is None
    message = divergence_directe(_comparaison_factice(["x1"]), ["x1", "x2"])
    assert message and "DIVERGENCE" in message and "[x1]" in message


def test_la_coherence_entre_etapes_d_un_plan() -> None:
    from aiw.analysis.pipeline import ResultatComparaison
    from aiw.analysis.plan import EtapePlan
    from aiw.analysis.plan_catalogue import verifier_coherence
    from aiw.analysis.regression import ModelFit, ResultatRegression

    etapes = (
        EtapePlan("modele", "regression", "regress", ("m",), {"target": "y"}),
        EtapePlan("duel", "comparaison", "comparer", ("m",), {"target": "y"}),
        EtapePlan("autre", "regression", "regress", ("m",), {"target": "z"}),
    )
    objets = {
        "modele": ResultatRegression(nom="modele", resultat={"best": ModelFit(("x1", "x2"), 10)}),
        "autre": ResultatRegression(nom="autre", resultat={"best": ModelFit(("x9",), 10)}),
        "duel": ResultatComparaison(nom="duel", resultat=_comparaison_factice(["x1"])),
    }
    avertissements = verifier_coherence(etapes, objets)
    # Une seule : la regression d'une autre cible n'est pas comparable.
    assert len(avertissements) == 1
    assert "'duel' et 'modele'" in avertissements[0]
    objets["modele"] = ResultatRegression(nom="modele", resultat={"best": ModelFit(("x1",), 10)})
    assert verifier_coherence(etapes, objets) == []


# ========================================================= sources uniques


def test_un_seul_code_d_arrondi() -> None:
    for fichier in ("regression.py", "clustering.py", "pipeline.py"):
        source = (_ANALYSE / fichier).read_text(encoding="utf-8")
        assert "return arrondir(valeur, chiffres)" in source, fichier
        assert "round(resultat, chiffres)" not in source, fichier


def test_le_nom_de_la_metrique_vient_du_pipeline(monkeypatch) -> None:
    from aiw.analysis import pipeline
    from aiw.analysis.report import _libelle_metrique

    monkeypatch.setitem(pipeline.LIBELLES_METRIQUE, "rmse", "RMSE (source unique)")
    assert _libelle_metrique({"metrique": "rmse"}) == "RMSE (source unique)"


# ================================================================== plan


def test_etape_comparer_dans_un_plan(guard, workspace) -> None:
    from aiw.analysis.plans_ouverts import RegistrePlans
    from aiw.config import AnalysisConfig
    from aiw.controllers.analysis_plan import PlanAnalyseController

    frame, _ = _jeu()
    frame.to_csv(workspace / "m.csv", index=False, sep=";")
    registre = RegistrePlans()
    controleur = PlanAnalyseController(
        AnalysisConfig(max_terms=2, cv_folds=3, cv_repeats=1), guard, registre
    )
    reponse = controleur.construire(
        [{"nom": "m", "chemin": "m.csv", "display_path": "m.csv"}],
        [
            {
                "nom_sortie": "duel",
                "domaine": "comparaison",
                "operation": "comparer",
                "entrees": ["m"],
                "params": {"target": "y", "branches": ["directe", "transfert"],
                           "functions": ["id"]},
            }
        ],
        {
            "rapport": {"chemin": "r.html", "display_path": "r.html"},
            "resultats_rendus_a_l_agent": [
                {"etape": "duel", "champs": ["retenue", "metrique_libelle", "classement"]}
            ],
        },
    )
    rendu = reponse["resultats"]["duel"]
    assert rendu["retenue"] == "directe"
    assert rendu["metrique_libelle"] == "RMSE"
    directe = next(b for b in rendu["classement"] if b["branche"] == "directe")
    assert "detail" in directe
    html = registre.get(reponse["plan_id"]).html
    assert 'id="etape-duel"' in html and "Tableau de decision" in html
    with pytest.raises(AnalysisError, match="retiree"):
        controleur.construire(
            [{"nom": "m", "chemin": "m.csv", "display_path": "m.csv"}],
            [
                {
                    "nom_sortie": "duel",
                    "domaine": "comparaison",
                    "operation": "comparer",
                    "entrees": ["m"],
                    "params": {"target": "y", "branches": ["clusters_transfert"]},
                }
            ],
            {"rapport": {"chemin": "r.html", "display_path": "r.html"}},
        )
