"""Partition en classes : reference nulle, stabilite, parcimonie, reaffectation.

Le test le plus important n'est pas celui qui verifie qu'on trouve trois classes
dans trois blobs : c'est celui qui verifie qu'on n'en trouve **aucune** dans un
nuage unique. Tout jeu de donnees accepte une partition en `k` classes, et un
module qui en rend toujours une ne dit rien.
"""

from __future__ import annotations

import pytest

from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.errors import AnalysisError

pytestmark = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)

REGLAGES = {
    "max_clusters": 8,
    "min_cluster_size": 20,
    "min_silhouette_gain": 0.02,
    # Cinq tirages au lieu de vingt : la suite reste rapide et l'ARI moyen sur
    # cinq sous-echantillons suffit a distinguer une partition stable d'une
    # partition qui change a chaque tirage.
    "stability_draws": 5,
    "stability_ari_min": 0.70,
    "seed": 20260821,
}


def _schema(*noms: str) -> dict:
    return {
        "columns": [
            {
                "name": nom,
                "type": "float",
                "is_constant": False,
                "missing_share": 0.0,
                "strictly_positive": False,
                "has_zero": False,
                "has_negative": True,
            }
            for nom in noms
        ]
    }


def _frame(matrice):
    import pandas as pd

    return pd.DataFrame(matrice, columns=[f"v{i}" for i in range(matrice.shape[1])])


def _lancer(frame, schema, options=None, **surcharges):
    from aiw.analysis.clustering import OperationClustering

    return OperationClustering(
        options=dict(options or {}), reglages={**REGLAGES, **surcharges}
    ).executer(frame, schema).resultat


#: Sommets d'un triangle equilateral. `make_blobs(centers=3)` place les centres
#: au hasard : deux d'entre eux peuvent se retrouver proches, et `k = 2` ne perd
#: alors presque rien en silhouette. Le test parlerait de « trois blobs separes »
#: sur des donnees qui n'en sont pas.
CENTRES = [(0.0, 0.0), (10.0, 0.0), (5.0, 8.66)]


def _blobs(n=600, centres=3, ecart=0.8, graine=7):
    import numpy as np
    from sklearn.datasets import make_blobs

    matrice, _ = make_blobs(
        n_samples=n,
        centers=np.array(CENTRES[:centres]),
        cluster_std=ecart,
        random_state=graine,
    )
    frame = _frame(matrice)
    return frame, _schema(*frame.columns)


# ------------------------------------------------------------- 1. trois blobs


def test_trois_blobs_separes_donnent_trois_classes() -> None:
    frame, schema = _blobs(n=400, centres=3, ecart=0.8)
    resultat = _lancer(frame, schema, {"algorithms": ["kmeans"]})

    retenu = resultat["best"]
    assert retenu is not None
    assert retenu.k == 3
    assert retenu.silhouette > 0.6
    assert retenu.ari_mean > 0.9
    assert len(resultat["clusters"]) == 3
    assert resultat["conclusion"].startswith("3 classes")


def test_la_parcimonie_ne_sacrifie_pas_une_vraie_classe() -> None:
    """Sur trois blobs equidistants, `k = 2` perd beaucoup : la regle ne mord pas."""
    frame, schema = _blobs(n=400, centres=3, ecart=0.8)
    resultat = _lancer(frame, schema, {"algorithms": ["kmeans"]})

    par_k = {c.k: c.silhouette for c in resultat["candidates"] if not c.elimine}
    assert par_k[3] - par_k[2] > 0.02


def test_chaque_classe_est_caracterisee() -> None:
    frame, schema = _blobs(n=400, centres=3, ecart=0.8)
    resultat = _lancer(frame, schema, {"algorithms": ["kmeans"]})

    for classe in resultat["clusters"]:
        assert classe["effectif"] >= 20
        assert set(classe["centre_origine"]) == {"v0", "v1"}
        assert classe["discriminantes"]
        assert all("standardized_gap" in d for d in classe["discriminantes"])


# --------------------------------------------------------- 2. aucune structure


def test_un_nuage_unique_ne_produit_aucune_classe() -> None:
    """La verification qui compte : savoir repondre « non »."""
    import numpy as np

    rng = np.random.default_rng(3)
    frame = _frame(rng.normal(size=(400, 3)))
    resultat = _lancer(frame, _schema(*frame.columns), {"algorithms": ["kmeans"]})

    assert resultat["best"] is None
    assert resultat["conclusion"] == "aucune structure de groupes detectee"
    assert any("AUCUNE STRUCTURE" in a for a in resultat["warnings"])
    assert all(c.elimine for c in resultat["candidates"])
    assert any("aleatoire" in c.reason for c in resultat["candidates"])


def test_l_explication_dit_qu_il_n_y_a_rien() -> None:
    import numpy as np

    from aiw.analysis.clustering import explain

    rng = np.random.default_rng(5)
    frame = _frame(rng.normal(size=(300, 3)))
    resultat = _lancer(frame, _schema(*frame.columns), {"algorithms": ["kmeans"]})
    texte = " ".join(explain(resultat))
    assert "aucune structure de groupes detectee" in texte
    assert "permute" in texte


# ------------------------------------------------------- 3. classes desequilibrees


def test_une_classe_trop_petite_elimine_le_candidat() -> None:
    import numpy as np

    rng = np.random.default_rng(11)
    gros = rng.normal(loc=0.0, scale=1.0, size=(190, 2))
    petit = rng.normal(loc=20.0, scale=0.3, size=(10, 2))
    frame = _frame(np.vstack([gros, petit]))

    resultat = _lancer(frame, _schema(*frame.columns), {"algorithms": ["kmeans"], "k_max": 2})
    candidat = resultat["candidates"][0]
    assert candidat.elimine
    assert "sous le minimum" in candidat.reason
    assert candidat.min_size == 10


# ------------------------------------------------------------- 4. parcimonie


def test_la_parcimonie_prefere_le_plus_petit_k() -> None:
    """Sans cette regle, la silhouette pousse mecaniquement vers plus de classes."""
    from aiw.analysis.clustering import Candidate, select_candidate

    trois = Candidate("kmeans", 3, {}, None, silhouette=0.60, ari_mean=0.95)
    quatre = Candidate("kmeans", 4, {}, None, silhouette=0.61, ari_mean=0.95)
    retenu, motif = select_candidate([trois, quatre], k_min=2, min_gain=0.02)

    assert retenu.k == 3
    assert "Parcimonie" in motif
    assert "0.0100" in motif


def test_un_gain_reel_justifie_le_k_superieur() -> None:
    from aiw.analysis.clustering import Candidate, select_candidate

    trois = Candidate("kmeans", 3, {}, None, silhouette=0.40, ari_mean=0.95)
    quatre = Candidate("kmeans", 4, {}, None, silhouette=0.61, ari_mean=0.95)
    retenu, motif = select_candidate([trois, quatre], k_min=2, min_gain=0.02)

    assert retenu.k == 4
    assert "Aucun k inferieur" in motif


def test_un_candidat_fragile_cede_a_un_candidat_stable_proche() -> None:
    from aiw.analysis.clustering import Candidate, select_candidate

    fragile = Candidate("gmm", 5, {}, None, silhouette=0.62, _status="fragile")
    stable = Candidate("kmeans", 3, {}, None, silhouette=0.60)
    retenu, motif = select_candidate([fragile, stable], k_min=2, min_gain=0.02)

    assert retenu is stable
    assert "fragile" in motif


# ---------------------------------------------------------------- 5. bornes


def test_la_borne_haute_sur_k() -> None:
    from aiw.analysis.clustering import k_max_rule

    k, regle = k_max_rule(100, 8, 20)
    assert k == 5
    assert "floor(100/20) = 5" in regle
    assert k_max_rule(600, 8, 20)[0] == 8
    assert k_max_rule(50, 8, 20)[0] == 2


def test_trop_peu_d_observations_refuse() -> None:
    import numpy as np

    rng = np.random.default_rng(2)
    frame = _frame(rng.normal(size=(30, 2)))
    with pytest.raises(AnalysisError) as exc:
        _lancer(frame, _schema(*frame.columns))
    assert "30 observation" in exc.value.message
    assert "40" in exc.value.message


def test_une_seule_colonne_numerique_refusee() -> None:
    import pandas as pd

    frame = pd.DataFrame({"v0": range(200)})
    with pytest.raises(AnalysisError, match="au moins deux"):
        _lancer(frame, _schema("v0"))


# ------------------------------------------------------------ 6. reaffectation


def test_la_partition_se_reaffecte() -> None:
    frame, schema = _blobs(n=600, centres=3, ecart=0.8)
    resultat = _lancer(frame, schema, {"algorithms": ["kmeans"]})
    assert resultat["reassignment_ari"] > 0.9


def test_la_chaine_de_transformation_se_rejoue() -> None:
    """Les parametres appris, jamais recalcules : sinon le repere se deplace."""
    import numpy as np

    from aiw.analysis.clustering import prepare_matrix

    frame, schema = _blobs(n=300, centres=3, ecart=0.8)
    prep = prepare_matrix(frame, schema, [], {"scaler": "standard", "reduce": "none"})

    rejoue = prep.appliquer(frame[prep.columns].to_numpy())
    assert np.allclose(rejoue, prep.matrix)

    # Des points nouveaux passent par le meme repere, pas par le leur.
    nouveaux = frame[prep.columns].to_numpy()[:10] + 0.01
    assert prep.appliquer(nouveaux).shape == (10, len(prep.columns))


def test_les_affectations_sont_ecrites() -> None:
    frame, schema = _blobs(n=400, centres=3, ecart=0.8)
    resultat = _lancer(frame, schema, {"algorithms": ["kmeans"]})

    affectations = resultat["assignments"]
    assert list(affectations.columns) == ["ligne", "classe", "distance_au_centre", "bruit"]
    assert len(affectations) == 400
    assert affectations["distance_au_centre"].notna().all()
    assert not affectations["bruit"].any()


# ------------------------------------------------------------ 7. determinisme


def test_deux_executions_donnent_le_meme_resultat() -> None:
    import numpy as np

    frame, schema = _blobs(n=400, centres=3, ecart=0.9)
    options = {"algorithms": ["kmeans"]}
    premier = _lancer(frame, schema, options)
    second = _lancer(frame, schema, options)

    assert premier["best"].k == second["best"].k
    assert premier["best"].silhouette == second["best"].silhouette
    assert premier["best"].ari_mean == second["best"].ari_mean
    assert np.array_equal(premier["best"].labels, second["best"].labels)


# --------------------------------------------------------------- preparation


def test_la_mise_a_l_echelle_est_annoncee() -> None:
    frame, schema = _blobs(n=300, centres=3, ecart=0.8)
    from aiw.analysis.clustering import prepare_matrix

    prep = prepare_matrix(frame, schema, [], {"scaler": "auto", "reduce": "none"})
    assert prep.scaler_kind in {"standard", "robust"}
    assert any("automatiquement" in note for note in prep.notes)


def test_une_colonne_asymetrique_declenche_le_robuste() -> None:
    import numpy as np

    from aiw.analysis.clustering import prepare_matrix

    rng = np.random.default_rng(19)
    normale = rng.normal(size=300)
    asymetrique = rng.exponential(scale=3.0, size=300) ** 2
    frame = _frame(np.column_stack([normale, asymetrique]))
    prep = prepare_matrix(frame, _schema(*frame.columns), [], {"reduce": "none"})
    assert prep.scaler_kind == "robust"


def test_l_acp_se_declenche_au_dela_de_dix_variables() -> None:
    import numpy as np

    from aiw.analysis.clustering import prepare_matrix

    rng = np.random.default_rng(23)
    base = rng.normal(size=(300, 3))
    # Douze colonnes, mais trois directions reelles : l'ACP doit en retenir peu.
    matrice = base @ rng.normal(size=(3, 12)) + 0.01 * rng.normal(size=(300, 12))
    frame = _frame(matrice)
    prep = prepare_matrix(frame, _schema(*frame.columns), [], {"reduce": "auto"})

    assert prep.pca_components is not None
    assert prep.matrix.shape[1] < 12
    assert prep.variance_kept >= 0.95
    assert any("ACP appliquee" in note for note in prep.notes)


def test_sans_mise_a_l_echelle_l_avertissement_est_fort() -> None:
    from aiw.analysis.clustering import prepare_matrix

    frame, schema = _blobs(n=200, centres=2)
    prep = prepare_matrix(frame, schema, [], {"scaler": "none", "reduce": "none"})
    assert any("AUCUNE MISE A L'ECHELLE" in note for note in prep.notes)


def test_une_colonne_trop_lacunaire_est_ecartee() -> None:
    frame, schema = _blobs(n=300, centres=3)
    schema["columns"][0]["missing_share"] = 0.5
    schema["columns"].append(
        {"name": "v2", "type": "float", "is_constant": False, "missing_share": 0.0}
    )
    frame["v2"] = frame["v1"] * 0.5

    from aiw.analysis.clustering import SeuilsClustering, evaluer_colonnes, prepare_matrix

    prep = prepare_matrix(frame, schema, [], {"reduce": "none"})
    assert "v0" not in prep.columns
    # Les colonnes ecartees sont la sortie de la DQC, plus celle de CALCULATE.
    _, ecartees = evaluer_colonnes(schema, [], SeuilsClustering())
    assert any(d["column"] == "v0" for d in ecartees)


# ------------------------------------------------------------ reference nulle


def test_la_reference_nulle_conserve_les_marges() -> None:
    """Permuter chaque colonne detruit la structure jointe, pas les distributions."""
    import numpy as np

    from aiw.analysis.clustering import _references_nulles

    matrice = np.column_stack([np.arange(100.0), np.arange(100.0) * 2])
    tirages = _references_nulles(matrice, 1, np)

    assert len(tirages) == 10
    for tirage in tirages:
        assert np.array_equal(np.sort(tirage[:, 0]), np.sort(matrice[:, 0]))
        assert np.array_equal(np.sort(tirage[:, 1]), np.sort(matrice[:, 1]))
    assert not np.array_equal(tirages[0], matrice)


def test_les_memes_permutations_servent_a_tous() -> None:
    """Comparer chaque candidat a sa propre reference melangerait qualite et chance."""
    import numpy as np

    from aiw.analysis.clustering import _references_nulles

    matrice = np.random.default_rng(0).normal(size=(50, 3))
    premier = _references_nulles(matrice, 42, np)
    second = _references_nulles(matrice, 42, np)
    assert all(np.array_equal(a, b) for a, b in zip(premier, second, strict=True))


def test_le_seuil_nul_se_durcit_avec_le_nombre_de_candidats() -> None:
    """Un test a 5 % par candidat laisse passer un faux positif sur trente essais."""
    from aiw.analysis.clustering import null_threshold

    un_seul = null_threshold(moyenne=0.30, ecart=0.02, p95=0.333, n_candidats=1)
    trente = null_threshold(moyenne=0.30, ecart=0.02, p95=0.333, n_candidats=30)

    assert trente > un_seul
    # Trente candidats : le seuil monte a environ moyenne + 2,94 ecarts-types.
    assert trente == pytest.approx(0.30 + 2.94 * 0.02, abs=0.005)
    # Le p95 reste un plancher : le seuil ne descend jamais en dessous.
    assert null_threshold(0.30, 0.0, 0.40, 30) == 0.40


# ------------------------------------------------------------- 8. les figures


def test_les_cinq_figures_sont_produites() -> None:
    from aiw.analysis.figures import clustering_figures

    frame, schema = _blobs(n=200, centres=3, ecart=0.8)
    resultat = _lancer(frame, schema, {"algorithms": ["kmeans"]})
    figures = clustering_figures(resultat)

    assert set(figures) == {"choix_k", "projection", "silhouette", "centres", "stabilite"}


def test_le_diagramme_de_silhouette_porte_une_barre_par_point() -> None:
    import numpy as np

    from aiw.analysis.figures import clustering_figures

    frame, schema = _blobs(n=300, centres=3, ecart=0.8)
    resultat = _lancer(frame, schema, {"algorithms": ["kmeans"]})
    silhouette = clustering_figures(resultat)["silhouette"]

    total = sum(len(trace.x) for trace in silhouette.data if trace.type == "bar")
    assert total == 300
    assert np.all(np.asarray(resultat["best"].labels) >= 0)


def test_la_projection_annonce_la_variance_expliquee() -> None:
    import numpy as np

    from aiw.analysis.figures import clustering_figures

    rng = np.random.default_rng(29)
    base = rng.normal(size=(300, 3))
    matrice = np.vstack([base, base + 8.0]) @ rng.normal(size=(3, 5))
    frame = _frame(matrice)
    resultat = _lancer(frame, _schema(*frame.columns), {"algorithms": ["kmeans"], "k_max": 3})
    if resultat["best"] is None:
        pytest.skip("aucune partition retenue sur ce jeu")

    projection = clustering_figures(resultat)["projection"]
    assert "% de variance" in projection.layout.xaxis.title.text


def test_sans_partition_seules_deux_figures_existent() -> None:
    import numpy as np

    from aiw.analysis.figures import clustering_figures

    rng = np.random.default_rng(31)
    frame = _frame(rng.normal(size=(300, 3)))
    resultat = _lancer(frame, _schema(*frame.columns), {"algorithms": ["kmeans"]})

    figures = clustering_figures(resultat)
    assert "choix_k" in figures
    assert "projection" not in figures


def _rapport(resultat) -> str:
    """Le seul chemin vers un document : `rapporter_partition()` dans un
    `Document` -- ce que fait une etape de plan."""
    from aiw.analysis.report import Document, Rubriques, rapporter_partition

    document = Document(titre="partition")
    rapporter_partition(
        document, resultat, rubriques=Rubriques(), theme="auto", plotly_js="inline"
    )
    return document.rendre_verifie(theme="auto", warn_html_bytes=10 * 1024 * 1024)[0]


def test_le_rapport_dit_qu_il_n_y_a_rien() -> None:
    import numpy as np

    rng = np.random.default_rng(37)
    frame = _frame(rng.normal(size=(300, 3)))
    resultat = _lancer(frame, _schema(*frame.columns), {"algorithms": ["kmeans"]})
    html = _rapport(resultat)

    assert "Aucune structure de groupes detectee" in html
    assert html.count("plotly.js v") <= 1


def test_le_rapport_porte_le_tableau_des_classes() -> None:
    frame, schema = _blobs(n=300, centres=3, ecart=0.8)
    resultat = _lancer(frame, schema, {"algorithms": ["kmeans"]})
    html = _rapport(resultat)

    assert "ce qui la distingue" in html
    assert resultat["selection_reason"] in html
    for classe in resultat["clusters"]:
        assert str(classe["effectif"]) in html


def test_le_seuil_applique_est_celui_qui_decide() -> None:
    frame, schema = _blobs(n=400, centres=3, ecart=0.8)
    resultat = _lancer(frame, schema, {"algorithms": ["kmeans"]})
    retenu = resultat["best"]

    assert retenu.null_threshold >= retenu.sil_null_p95
    assert retenu.silhouette > retenu.null_threshold
