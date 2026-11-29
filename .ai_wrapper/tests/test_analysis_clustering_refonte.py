"""Clustering refondu (to_do_analysis_refonte.md §3.3, etape 2b du §8).

Ce que ces tests garantissent :

* **DQC** -- `evaluer_colonnes` est pure (ni `DataFrame`, ni masque de pli)
  et ferme les deux trous trouves : un role `identifiant`/`ignore` exclut sans
  condition, et la constance se verifie aussi sous `inputs` explicite ;
* **CALCULATE** -- `Preparation` ne porte plus la sortie de la DQC, et sa
  chaine se rejoue par ses propres methodes ;
* **verrouillage** (§3.7) -- le sort d'un `Candidate` ne change que par
  `evaluer()` ;
* **`PartitionResult`** -- porte `discriminantes()` et `explain()`, et le
  contrat d'etape du plan.
"""

from __future__ import annotations

import inspect

import pytest

from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.errors import AnalysisError

pytestmark = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)

REGLAGES = {
    "max_clusters": 4,
    "min_cluster_size": 20,
    "min_silhouette_gain": 0.02,
    "stability_draws": 3,
    "stability_ari_min": 0.70,
    "seed": 20260821,
}

CENTRES = [(0.0, 0.0), (10.0, 0.0), (5.0, 8.66)]


def _meta(nom: str, **champs) -> dict:
    return {"name": nom, "type": "float", "is_constant": False, "missing_share": 0.0, **champs}


def _blobs(n: int = 300):
    import numpy as np
    import pandas as pd
    from sklearn.datasets import make_blobs

    matrice, _ = make_blobs(
        n_samples=n, centers=np.array(CENTRES), cluster_std=0.8, random_state=7
    )
    frame = pd.DataFrame(matrice, columns=["v0", "v1"])
    # Un identifiant numerique qui varie : sans le role, il entrerait dans la
    # partition et la dominerait.
    frame["ident"] = np.arange(n) * 1000.0
    frame["fixe"] = 1.0
    schema = {
        "columns": [
            _meta("v0"),
            _meta("v1"),
            _meta("ident", role="identifiant"),
            _meta("fixe", is_constant=True),
        ]
    }
    return frame, schema


# ================================================================== DQC


def test_evaluer_colonnes_est_pure() -> None:
    """Ni `frame` ni `fit_mask` : la decision ne depend que du schema, donc
    jamais du pli."""
    from aiw.analysis.clustering import evaluer_colonnes

    assert list(inspect.signature(evaluer_colonnes).parameters) == [
        "schema",
        "inputs",
        "seuils",
    ]


@pytest.mark.parametrize("role", ["identifiant", "ignore"])
def test_un_role_exclu_ne_rentre_jamais(role) -> None:
    """Trou n1 : le role n'etait jamais lu. Il exclut sans condition, meme
    quand la colonne est nommee explicitement."""
    from aiw.analysis.clustering import SeuilsClustering, evaluer_colonnes

    schema = {"columns": [_meta("a"), _meta("b"), _meta("c", role=role)]}
    for inputs in ([], ["a", "b", "c"]):
        retenues, ecartees = evaluer_colonnes(schema, inputs, SeuilsClustering())
        assert retenues == ["a", "b"]
        assert ecartees == [{"column": "c", "reason": f"role '{role}'"}]


def test_une_constante_nommee_explicitement_est_ecartee() -> None:
    """Trou n2 : la constance n'etait verifiee que sur la liste par defaut."""
    from aiw.analysis.clustering import SeuilsClustering, evaluer_colonnes

    schema = {"columns": [_meta("a"), _meta("b"), _meta("k", is_constant=True)]}
    retenues, ecartees = evaluer_colonnes(schema, ["a", "b", "k"], SeuilsClustering())
    assert retenues == ["a", "b"]
    assert ecartees == [{"column": "k", "reason": "constante"}]


def test_les_deux_trous_sont_fermes_de_bout_en_bout() -> None:
    from aiw.analysis.clustering import OperationClustering

    frame, schema = _blobs()
    resultat = OperationClustering(
        inputs=("v0", "v1", "ident", "fixe"),
        options={"algorithms": ["kmeans"]},
        reglages=REGLAGES,
    ).executer(frame, schema).resultat
    assert resultat["preparation"]["columns"] == ["v0", "v1"]
    assert {d["column"] for d in resultat["dqc"]["ecartees"]} == {"ident", "fixe"}
    assert resultat["best"] is not None and resultat["best"].k == 3


def test_la_branche_de_comparaison_herite_des_correctifs() -> None:
    """`prepare_matrix`, rappele a chaque pli par la comparaison, passe par la
    meme DQC."""
    from aiw.analysis.clustering import prepare_matrix

    frame, schema = _blobs()
    prep = prepare_matrix(frame, schema, ["v0", "v1", "ident"], {"reduce": "none"})
    assert prep.columns == ["v0", "v1"]


def test_colonne_inconnue_refusee_en_listant_les_reelles() -> None:
    from aiw.analysis.clustering import SeuilsClustering, evaluer_colonnes

    with pytest.raises(AnalysisError, match="absente.*Colonnes : a, b"):
        evaluer_colonnes({"columns": [_meta("a"), _meta("b")]}, ["z"], SeuilsClustering())


def test_le_refus_sous_deux_colonnes_dit_ce_qui_a_ete_ecarte() -> None:
    from aiw.analysis.clustering import SeuilsClustering, evaluer_colonnes

    schema = {"columns": [_meta("a"), _meta("b", role="identifiant")]}
    with pytest.raises(AnalysisError, match=r"Ecartees : b \(role 'identifiant'\)"):
        evaluer_colonnes(schema, [], SeuilsClustering())


def test_le_seuil_est_declarable_et_vaut_0_20_par_defaut() -> None:
    from aiw.analysis.clustering import MAX_MISSING_SHARE, SeuilsClustering, evaluer_colonnes

    assert SeuilsClustering().max_missing_share == MAX_MISSING_SHARE == 0.20
    schema = {"columns": [_meta("a"), _meta("b"), _meta("t", missing_share=0.3)]}
    assert evaluer_colonnes(schema, [], SeuilsClustering())[0] == ["a", "b"]
    assert evaluer_colonnes(schema, [], SeuilsClustering(max_missing_share=0.5))[0] == [
        "a",
        "b",
        "t",
    ]


@pytest.mark.parametrize(
    ("brut", "motif"),
    [
        ({"max_missing_share": 2}, "entre 0 et 1"),
        ({"posture": "filtrer"}, "non prevue"),
        ({"max_missing_share": "x"}, "nombre"),
        (0.2, "objet"),
    ],
)
def test_dqc_declaree_est_verifiee(brut, motif) -> None:
    from aiw.analysis.clustering import SeuilsClustering

    with pytest.raises(AnalysisError, match=motif):
        SeuilsClustering.depuis_params(brut)


# ============================================================ CALCULATE


def test_preparation_ne_porte_plus_la_sortie_de_la_dqc() -> None:
    import dataclasses

    from aiw.analysis.clustering import Preparation, preparer_matrice

    assert "dropped" not in {f.name for f in dataclasses.fields(Preparation)}
    assert "schema" not in inspect.signature(preparer_matrice).parameters
    frame, _ = _blobs()
    prep = preparer_matrice(frame, ["v0", "v1"], {"reduce": "none"})
    assert "dropped" not in prep.to_dict()


def test_les_anciennes_fonctions_libres_ont_disparu() -> None:
    """Devenues methodes : les garder libres ferait deux chemins pour un geste."""
    from aiw.analysis import clustering

    for nom in ("apply_preparation", "_mettre_a_l_echelle", "_reduire", "_eliminer",
                "discriminating_variables"):
        assert not hasattr(clustering, nom), nom


# ======================================================= verrouillage (§3.7)


def test_le_sort_d_un_candidat_ne_s_affecte_pas() -> None:
    from aiw.analysis.clustering import Candidate

    candidat = Candidate("kmeans", 3, {}, None)
    for attribut in ("status", "reason"):
        with pytest.raises(AttributeError):
            setattr(candidat, attribut, "elimine")


def test_evaluer_est_la_seule_transition() -> None:
    from aiw.analysis.clustering import Candidate

    petit = Candidate("kmeans", 3, {}, None, min_size=5, min_share=0.02)
    petit.evaluer(min_cluster_size=20, ari_min=0.7)
    assert petit.elimine and "sous le minimum" in petit.reason

    # Un candidat elimine le reste : aucune regle ne le ramene, et son premier
    # motif est celui qui a decide.
    petit.min_size, petit.min_share = 100, 0.5
    petit.evaluer(min_cluster_size=20, ari_min=0.7)
    assert petit.elimine and "sous le minimum" in petit.reason

    instable = Candidate("kmeans", 3, {}, None, min_size=50, min_share=0.3, ari_mean=0.4)
    instable.evaluer(min_cluster_size=20, ari_min=0.7)
    assert instable.fragile


def test_la_construction_reste_ouverte() -> None:
    from aiw.analysis.clustering import Candidate

    candidat = Candidate("gmm", 2, {}, None, _status="elimine", _reason="ajustement impossible")
    assert candidat.elimine
    assert candidat.to_dict()["reason"] == "ajustement impossible"


# ======================================================= PartitionResult


def test_partition_result_porte_explain_et_discriminantes() -> None:
    from aiw.analysis.clustering import OperationClustering, explain

    frame, schema = _blobs()
    partition = OperationClustering(
        inputs=("v0", "v1"), options={"algorithms": ["kmeans"]}, reglages=REGLAGES
    ).executer(frame, schema, nom="groupes")

    assert partition.explain() == explain(partition.resultat)
    for classe in partition.resultat["clusters"]:
        assert classe["discriminantes"] == partition.discriminantes(classe["classe"])
    assert partition.discriminantes(99) == []


def test_partition_result_satisfait_le_contrat_d_etape() -> None:
    import json

    from aiw.analysis.clustering import OperationClustering
    from aiw.analysis.report import Document
    from aiw.empreinte import json_sur

    frame, schema = _blobs()
    partition = OperationClustering(
        inputs=("v0", "v1", "ident"), options={"algorithms": ["kmeans"]}, reglages=REGLAGES
    ).executer(frame, schema, nom="groupes")

    resume = partition.resume_agent()
    assert resume["columns"] == ["v0", "v1"]
    assert resume["dqc"]["ecartees"] == [{"column": "ident", "reason": "role 'identifiant'"}]
    json.dumps(json_sur(partition.report()))

    document = Document(titre="t")
    partition.rapporter(document, theme="auto", plotly_js="inline")
    # Le meme rendu que le rapport solo, sous les rubriques de l'etape.
    ancres = [s.ancre for s in document.sections]
    assert ancres[0] == "etape-groupes-preparation"
    assert all(a.startswith("etape-groupes-") for a in ancres)
    assert "etape-groupes-candidats" in ancres


def test_aucune_structure_reste_une_reponse_valide() -> None:
    import numpy as np
    import pandas as pd

    from aiw.analysis.clustering import OperationClustering

    # Configuration de `test_analysis_clustering.py::test_un_nuage_unique_...`,
    # dont la conclusion « aucune structure » est deja etablie : ce test-ci
    # verifie le contrat de `PartitionResult`, pas la reference nulle.
    rng = np.random.default_rng(3)
    frame = pd.DataFrame(rng.normal(size=(400, 3)), columns=["a", "b", "c"])
    schema = {"columns": [_meta("a"), _meta("b"), _meta("c")]}
    partition = OperationClustering(
        options={"algorithms": ["kmeans"]},
        reglages={**REGLAGES, "max_clusters": 8, "stability_draws": 5},
    ).executer(frame, schema)
    assert partition.retenu is None
    assert partition.resume_agent()["conclusion"] == "aucune structure de groupes detectee"


# ============================================== reference nulle : test exact


def _bruit(graine: int):
    import numpy as np
    import pandas as pd

    frame = pd.DataFrame(np.random.default_rng(graine).normal(size=(300, 3)), columns=list("abc"))
    return frame, {"columns": [_meta(c) for c in frame.columns]}


def test_le_faux_positif_constate_est_rejete_par_le_test_exact() -> None:
    """Graine 13 : un bruit gaussien sans structure dont le criblage a dix
    permutations retenait une partition (silhouette 0,2571 contre un seuil de
    0,2570). Sa p-valeur reelle est d'environ 0,025, au-dessus du seuil de 0,01
    corrige pour cinq candidats : le test exact la rejette."""
    from aiw.analysis.clustering import OperationClustering

    frame, schema = _bruit(13)
    resultat = OperationClustering(
        options={"algorithms": ["kmeans"]}, reglages={**REGLAGES, "max_clusters": 6}
    ).executer(frame, schema).resultat

    assert resultat["best"] is None
    essais = resultat["null_test"]["essais"]
    assert essais and not any(e["confirme"] for e in essais)
    rejete = next(c for c in resultat["candidates"] if c.p_permutation is not None)
    assert "test exact" in rejete.reason
    # Le refus est acquis bien avant les 99 permutations : sur du bruit, le
    # test coute quelques dizaines d'ajustements, pas le budget entier.
    assert rejete.n_permutations < 99


def test_une_vraie_structure_passe_le_test_exact_avec_tout_son_budget() -> None:
    import math

    from aiw.analysis.clustering import ALPHA_NULLE, OperationClustering

    frame, schema = _blobs()
    schema = {"columns": [_meta("v0"), _meta("v1")]}
    resultat = OperationClustering(
        inputs=("v0", "v1"), options={"algorithms": ["kmeans"]}, reglages=REGLAGES
    ).executer(frame, schema).resultat

    retenu = resultat["best"]
    m = resultat["null_test"]["candidats"]
    budget = math.ceil(m / ALPHA_NULLE) - 1
    assert retenu is not None and retenu.k == 3
    assert retenu.n_permutations == budget
    # Aucune permutation n'egale la vraie partition : p est au plancher.
    assert retenu.p_permutation == pytest.approx(1 / (budget + 1))
    assert retenu.p_permutation <= ALPHA_NULLE / m
    assert "Test exact" in resultat["selection_reason"]


def test_le_test_exact_s_arrete_des_que_le_refus_est_acquis() -> None:
    import numpy as np

    from aiw.analysis.clustering import test_exact_nul

    matrice = np.random.default_rng(1).normal(size=(120, 2))
    # Une silhouette de -1 est battue par toutes les permutations.
    p, tirees, seuil = test_exact_nul("kmeans", 2, {}, matrice, -1.0, 5, 7, np)
    assert tirees == 1
    assert seuil == pytest.approx(0.01)
    assert p > seuil


def test_le_sort_d_un_candidat_passe_par_le_test_exact_se_consigne() -> None:
    from aiw.analysis.clustering import Candidate

    candidat = Candidate(algorithm="kmeans", k=3, params={}, labels=None)
    candidat.confirmer_hors_hasard(0.004, 99, 0.01)
    assert not candidat.elimine and candidat.p_permutation == 0.004

    candidat = Candidate(algorithm="kmeans", k=3, params={}, labels=None)
    candidat.confirmer_hors_hasard(0.03, 40, 0.01)
    assert candidat.elimine
    assert "p = 0.0300 sur 40" in candidat.reason
    assert candidat.to_dict()["n_permutations"] == 40


# ================================================================== plan


def test_etape_de_plan_avec_dqc_declaree(workspace, guard) -> None:
    import numpy as np

    from aiw.analysis.plans_ouverts import RegistrePlans
    from aiw.config import AnalysisConfig
    from aiw.controllers.analysis_plan import PlanAnalyseController

    frame, _ = _blobs()
    frame["trou"] = np.where(np.arange(len(frame)) % 3 == 0, np.nan, 1.0 + frame["v0"])
    frame.to_csv(workspace / "points.csv", index=False, sep=";")

    controleur = PlanAnalyseController(
        AnalysisConfig(max_clusters=4, stability_draws=3), guard, RegistrePlans()
    )
    etape = {
        "nom_sortie": "groupes",
        "domaine": "clustering",
        "operation": "cluster",
        "entrees": ["points"],
        "params": {
            "inputs": ["v0", "v1", "trou"],
            "algorithms": ["kmeans"],
            "dqc": {"max_missing_share": 0.5},
        },
    }
    source = {
        "nom": "points",
        "chemin": "points.csv",
        "display_path": "points.csv",
        "spec": {"dropna": "none", "columns": {"ident": {"role": "identifiant"}}},
    }
    sortie = {
        "rapport": {"chemin": "r.html", "display_path": "r.html"},
        "resultats_rendus_a_l_agent": [{"etape": "groupes", "champs": ["columns", "dqc"]}],
    }
    reponse = controleur.construire([source], [etape], sortie)
    assert reponse["resultats"]["groupes"]["columns"] == ["v0", "v1", "trou"]
    assert reponse["resultats"]["groupes"]["dqc"]["max_missing_share"] == 0.5

    etape["params"]["dqc"] = {"max_missing_share": 0.1}
    reponse = controleur.construire([source], [etape], sortie)
    assert reponse["resultats"]["groupes"]["columns"] == ["v0", "v1"]
