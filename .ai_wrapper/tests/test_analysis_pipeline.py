"""Comparaison des branches : decoupes partagees, anti-fuite, regle a 1 SE.

Le test qui compte est `test_anti_fuite`. Une comparaison ou le partitionnement
serait ajuste sur toutes les donnees rendrait la branche par classes gagnante
sur du bruit pur, avec un `R2` proche de 1 -- et le resultat ressemblerait en
tout point a une decouverte. C'est le seul endroit du module ou une erreur ne
se voit pas du tout : chaque branche prise isolement reste juste, et le
classement est faux.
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
    "obs_per_term": 10,
    "max_terms": 3,
    "screen_top_features": 12,
    "max_models": 200_000,
    "beam_width": 6,
    "alpha": 0.05,
    "beta_min": 0.02,
    "delta_r2_min": 0.001,
    # Trois plis, une repetition : la comparaison se verifie sur sa mecanique,
    # pas sur la precision de son estimation. Chaque pli refait tout le choix de
    # modele, et le cout croit lineairement avec leur nombre.
    "cv_folds": 3,
    "cv_repeats": 1,
    "seed": 20260821,
    "min_lignes": 20,
}

CLUSTER_REGLAGES = {
    "max_clusters": 4,
    "min_cluster_size": 20,
    "min_silhouette_gain": 0.02,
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
                "strictly_positive": True,
                "has_zero": False,
                "has_negative": False,
                "role": None,
            }
            for nom in noms
        ]
    }


def _lancer(frame, schema, cible="y", branches=None, options=None, **surcharges):
    from aiw.analysis.pipeline import run_full

    return run_full(
        frame,
        schema,
        cible,
        [],
        branches or ["directe"],
        options or {"functions": ["id", "ln"]},
        {**REGLAGES, **surcharges},
        CLUSTER_REGLAGES,
    )


def _jeu_lineaire(n=200, bruit=0.1, graine=20260821):
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(graine)
    x1 = rng.uniform(1.0, 10.0, n)
    x2 = rng.uniform(1.0, 10.0, n)
    y = 2.0 * x1 + 0.5 * x2
    y = y + bruit * float(np.std(y)) * rng.normal(size=n)
    return pd.DataFrame({"x1": x1, "x2": x2, "y": y}), _schema("x1", "x2", "y")


def _jeu_categoriel(n=160, classes=2, graine=20260821):
    """Cible categorielle decidee par un seuil sur `x2`.

    `x1` est du bruit pur. La regle est exactement ce qu'un automate a seuil
    exprime, et une regression seuillee l'approche : les deux doivent battre la
    classe majoritaire, ce qui rend la comparaison lisible.

    Cent soixante lignes suffisent : ces tests portent sur la mecanique de la
    bascule en classification, pas sur la precision d'une estimation, et chaque
    pli refait la chaine entiere -- seuils compris.
    """
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(graine)
    x1 = rng.uniform(0.0, 10.0, n)
    x2 = rng.uniform(0.0, 10.0, n)
    if classes == 2:
        etiquettes = np.where(x2 > 3.0, "ok", "ko")
    else:
        etiquettes = np.where(x2 > 6.0, "haut", np.where(x2 > 3.0, "milieu", "bas"))

    frame = pd.DataFrame({"x1": x1, "x2": x2, "classe": etiquettes})
    schema = _schema("x1", "x2")
    schema["columns"].append(
        {
            "name": "classe",
            "type": "string",
            "is_constant": False,
            "missing_share": 0.0,
            "strictly_positive": False,
            "has_zero": False,
            "has_negative": False,
            "role": None,
        }
    )
    return frame, schema


def _jeu_bruit(n=200, graine=5):
    """Aucune relation : la verite est qu'il n'y a rien a trouver."""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(graine)
    return (
        pd.DataFrame(
            {
                "x1": rng.uniform(1.0, 10.0, n),
                "x2": rng.uniform(1.0, 10.0, n),
                "y": rng.normal(size=n),
            }
        ),
        _schema("x1", "x2", "y"),
    )


# ------------------------------------------------------ 1. decoupes partagees


def test_toutes_les_branches_recoivent_les_memes_plis() -> None:
    frame, schema = _jeu_lineaire()
    resultat = _lancer(frame, schema, branches=["directe", "clusters"])

    assert resultat["n_folds"] == 3
    assert len(resultat["folds"]) == 3
    assert resultat["folds_fingerprint"]
    # Les plis couvrent chaque ligne une fois par repetition.
    vus = sorted(i for pli in resultat["folds"] for i in pli)
    assert vus == list(range(resultat["n"]))


def test_l_empreinte_des_plis_est_reproductible() -> None:
    frame, schema = _jeu_lineaire()
    premier = _lancer(frame, schema)
    second = _lancer(frame, schema)
    assert premier["folds_fingerprint"] == second["folds_fingerprint"]
    assert premier["retenue"].erreur_cv == second["retenue"].erreur_cv


# --------------------------------------------------------------- 2. anti-fuite


def test_anti_fuite_sur_du_bruit_pur() -> None:
    """Le test qui protege le resultat contre lui-meme.

    Sur du bruit, un partitionnement ajuste sur toutes les donnees puis une
    regression par classe donnent un `R2` proche de 1. Ici tout est appris dans
    le pli, donc le `R2` hors echantillon doit rester autour de zero et la
    branche etre declaree sans valeur.
    """
    frame, schema = _jeu_bruit(n=200)
    resultat = _lancer(frame, schema, branches=["directe", "clusters"])

    par_nom = {b.nom: b for b in resultat["branches"]}
    for nom in ("directe", "clusters"):
        branche = par_nom[nom]
        if branche.r2_cv is not None:
            assert branche.r2_cv < 0.25, f"{nom} : R2 hors echantillon trop eleve"
        assert branche.statut == "sans valeur"

    assert resultat["retenue"] is None
    assert any("AUCUNE BRANCHE" in a for a in resultat["warnings"])


def test_une_vraie_relation_est_trouvee() -> None:
    """Contre-epreuve : l'anti-fuite ne doit pas rendre le module aveugle."""
    frame, schema = _jeu_lineaire(bruit=0.1)
    resultat = _lancer(frame, schema, branches=["directe"])

    retenue = resultat["retenue"]
    assert retenue is not None
    assert retenue.nom == "directe"
    assert retenue.r2_cv > 0.9
    assert retenue.metrique == "rmse"
    assert retenue.erreur_cv < resultat["reference_erreur"]


# ------------------------------------------------------ 3. branches inapplicables


def test_la_branche_transfert_est_non_applicable_sans_signaux() -> None:
    frame, schema = _jeu_lineaire()
    resultat = _lancer(frame, schema, branches=["directe", "transfert"])

    transfert = next(b for b in resultat["branches"] if b.nom == "transfert")
    assert transfert.applicable is False
    assert transfert.statut == "non applicable"
    assert "signaux" in transfert.raison
    # Une branche non applicable n'interrompt rien.
    assert resultat["retenue"] is not None


def test_l_automate_est_non_applicable_sur_une_cible_numerique() -> None:
    """L'automate rend une etiquette : sans seuil declare, il n'a rien a predire."""
    frame, schema = _jeu_lineaire()
    resultat = _lancer(frame, schema, branches=["directe", "automate"])
    automate = next(b for b in resultat["branches"] if b.nom == "automate")
    assert automate.applicable is False
    assert "target_threshold" in automate.raison


def test_les_branches_non_applicables_occupent_une_ligne() -> None:
    """Une absence sans raison est indiscernable d'un oubli."""
    frame, schema = _jeu_lineaire()
    resultat = _lancer(frame, schema, branches=["directe", "transfert", "automate"])
    assert len(resultat["branches"]) == 3
    for branche in resultat["branches"]:
        if not branche.applicable:
            assert branche.raison


def test_clusters_transfert_est_retiree_et_le_dit() -> None:
    """Retiree du catalogue (to_do_analysis_refonte.md §3.5) : la demander est
    un refus qui l'explique, pas une ligne « non applicable » de plus -- ni un
    nom ignore en silence."""
    frame, schema = _jeu_lineaire()
    with pytest.raises(AnalysisError, match="clusters_transfert.*retiree"):
        _lancer(frame, schema, branches=["directe", "clusters_transfert"])
    with pytest.raises(AnalysisError, match="inconnue"):
        _lancer(frame, schema, branches=["directe", "fantome"])


# -------------------------------------------------- 4. plafond de termes reduit


def test_le_plafond_de_termes_est_reduit_par_classe() -> None:
    frame, schema = _jeu_lineaire(n=140)
    resultat = _lancer(frame, schema, branches=["clusters"])

    clusters = next(b for b in resultat["branches"] if b.nom == "clusters")
    if not clusters.applicable:
        pytest.skip("branche non applicable sur ce jeu")
    global_k = REGLAGES["max_terms"]
    assert clusters.detail["k_max_classe"] == global_k - 1
    assert "k_max_global - 1" in clusters.detail["regle_k_max_classe"]


def test_le_cout_de_la_branche_comprend_la_partition() -> None:
    """Sans le cout de la partition, la branche par classes gagne toujours."""
    frame, schema = _jeu_lineaire(n=140)
    resultat = _lancer(frame, schema, branches=["directe", "clusters"])

    par_nom = {b.nom: b for b in resultat["branches"]}
    if not par_nom["clusters"].applicable:
        pytest.skip("branche non applicable sur ce jeu")
    assert par_nom["clusters"].n_parametres > par_nom["directe"].n_parametres


# ------------------------------------------------------------ 5. regle a 1 SE


def test_la_regle_a_une_erreur_type_prefere_la_branche_simple() -> None:
    from aiw.analysis.pipeline import BranchResult, comparer

    simple = BranchResult(nom="directe", erreur_cv=0.1003, erreur_cv_se=0.004)
    complexe = BranchResult(nom="clusters", erreur_cv=0.1000, erreur_cv_se=0.004)

    retenue, motif = comparer([simple, complexe], reference_erreur=1.0)

    assert retenue is simple
    assert "plus simple, est retenue" in motif
    assert "0.3 %" in motif
    assert complexe.statut == "ecartee a 1 SE"


def test_un_ecart_reel_fait_gagner_la_branche_complexe() -> None:
    from aiw.analysis.pipeline import BranchResult, comparer

    simple = BranchResult(nom="directe", erreur_cv=0.20, erreur_cv_se=0.004)
    complexe = BranchResult(nom="clusters", erreur_cv=0.10, erreur_cv_se=0.004)

    retenue, motif = comparer([simple, complexe], reference_erreur=1.0)
    assert retenue is complexe
    assert "aucune branche plus simple" in motif


def test_l_automate_bat_la_branche_directe_a_egalite_de_performance() -> None:
    """Rang de simplicite : directe < automate < transfert < clusters."""
    from aiw.analysis.pipeline import BranchResult, comparer

    automate = BranchResult(nom="automate", erreur_cv=0.101, erreur_cv_se=0.01)
    clusters = BranchResult(nom="clusters", erreur_cv=0.100, erreur_cv_se=0.01)

    retenue, _ = comparer([automate, clusters], reference_erreur=0.5, metrique="taux_erreur")
    assert retenue is automate


def test_le_nom_de_la_metrique_voyage_avec_le_chiffre() -> None:
    from aiw.analysis.pipeline import BranchResult, comparer

    _, motif = comparer(
        [BranchResult(nom="directe", erreur_cv=0.1, erreur_cv_se=0.01)],
        reference_erreur=0.5,
        metrique="taux_erreur",
    )
    assert "taux d'erreur" in motif


def test_une_branche_sans_valeur_ne_gagne_pas() -> None:
    from aiw.analysis.pipeline import BranchResult, comparer

    sans_valeur = BranchResult(nom="directe", erreur_cv=0.05, statut="sans valeur")
    autre = BranchResult(nom="clusters", erreur_cv=0.30, erreur_cv_se=0.01)

    retenue, _ = comparer([sans_valeur, autre], reference_erreur=1.0)
    assert retenue is autre


def test_sans_branche_exploitable_le_module_le_dit() -> None:
    from aiw.analysis.pipeline import BranchResult, comparer

    retenue, motif = comparer(
        [BranchResult(nom="directe", applicable=False, statut="non applicable")],
        reference_erreur=1.0,
    )
    assert retenue is None
    assert "Aucune branche exploitable" in motif


# ---------------------------------------------- 6. cible dans les explicatives


def test_la_cible_parmi_les_explicatives_est_refusee() -> None:
    """Partitionner sur la reponse rend tout ce qui suit circulaire."""
    from aiw.analysis.pipeline import run_full

    frame, schema = _jeu_lineaire()
    with pytest.raises(AnalysisError) as exc:
        run_full(
            frame, schema, "y", ["x1", "y"], ["directe"], {},
            REGLAGES, CLUSTER_REGLAGES,
        )
    assert "circulaire" in exc.value.message
    assert "Retire 'y'" in (exc.value.hint or "")


def test_cible_absente_refusee() -> None:
    frame, schema = _jeu_lineaire()
    with pytest.raises(AnalysisError, match="absente"):
        _lancer(frame, schema, cible="inconnue")


# ------------------------------------------------------------- memes lignes


def test_les_lignes_non_predites_sont_retirees_pour_toutes() -> None:
    import numpy as np

    from aiw.analysis.pipeline import BranchResult, lignes_communes

    a = BranchResult(nom="directe", predictions=np.array([1.0, 2.0, np.nan, 4.0]))
    b = BranchResult(nom="clusters", predictions=np.array([1.0, np.nan, 3.0, 4.0]))

    commun = lignes_communes([a, b], 4)
    assert list(commun) == [True, False, False, True]


def test_la_reference_est_la_moyenne_du_pli() -> None:
    """La moyenne apprise sur le pli d'apprentissage, pas sur tout le jeu."""
    import numpy as np

    from aiw.analysis.pipeline import build_folds, reference_moyenne

    y = np.arange(40.0)
    folds = build_folds(40, 4, 1, 1)
    predictions, rmse = reference_moyenne(y, folds)

    assert np.isfinite(predictions).all()
    assert rmse > 0
    # Chaque prediction est une moyenne de 30 valeurs, jamais la moyenne globale.
    assert not np.allclose(predictions, float(np.mean(y)))


# --------------------------------- 9 (§8). branche automate et classification


def test_une_cible_categorielle_bascule_toute_la_comparaison() -> None:
    """La regle de §8 : meme metrique pour toutes les branches, ou rien.

    Comparer un taux d'erreur a une RMSE ne veut rien dire. Des que l'automate
    est applicable, *toutes* les branches passent en classification -- les
    regressions y sont seuillees.
    """
    frame, schema = _jeu_categoriel()
    resultat = _lancer(
        frame, schema, cible="classe", branches=["directe", "automate"], options={}
    )

    assert resultat["mode"] == "classification"
    assert resultat["metrique"] == "taux_erreur"
    assert resultat["positive_class"] == "ok"
    assert resultat["reference_libelle"].startswith("la classe majoritaire")
    for branche in resultat["branches"]:
        assert branche.metrique == "taux_erreur"
        assert branche.exactitude_cv is not None
        # L'AICc de §6 est gaussien : il n'a pas de sens sur des etiquettes.
        assert branche.aicc is None


def test_la_branche_automate_est_evaluee_et_chiffre_son_cout() -> None:
    frame, schema = _jeu_categoriel()
    resultat = _lancer(
        frame, schema, cible="classe", branches=["directe", "automate"], options={}
    )

    automate = next(b for b in resultat["branches"] if b.nom == "automate")
    assert automate.applicable is True
    assert automate.erreur_cv is not None
    assert automate.erreur_cv < resultat["reference_erreur"]
    assert automate.statut != "sans valeur"

    # Le cout est declare en equivalent-parametres, pas en bits : sinon la
    # colonne « parametres » melangerait deux monnaies.
    assert automate.detail["L_model"] > 0
    assert automate.detail["parametres_equivalents"] > 0
    assert "L_model / (0,5 log2 N)" in automate.detail["regle_parametres"]
    # La chaine est refaite dans chaque pli : un automate par pli, pas un seul.
    assert len(automate.detail["etats_par_pli"]) == resultat["n_folds"]


def test_un_seuil_declare_binarise_une_cible_numerique() -> None:
    frame, schema = _jeu_lineaire(n=120)
    resultat = _lancer(
        frame,
        schema,
        branches=["automate"],
        options={"target_threshold": 12.0},
    )

    assert resultat["metrique"] == "taux_erreur"
    assert "12" in resultat["regle_cible"]
    automate = next(b for b in resultat["branches"] if b.nom == "automate")
    assert automate.applicable is True


def test_une_cible_a_trois_classes_exige_la_classe_positive() -> None:
    frame, schema = _jeu_categoriel(classes=3)
    with pytest.raises(AnalysisError) as exc:
        _lancer(frame, schema, cible="classe", branches=["directe"], options={})
    assert "un-contre-tous" in exc.value.message
    assert "positive_class" in (exc.value.hint or "")


def test_la_classe_positive_declaree_est_respectee() -> None:
    frame, schema = _jeu_categoriel(classes=3)
    resultat = _lancer(
        frame,
        schema,
        cible="classe",
        branches=["directe"],
        options={"positive_class": "haut"},
    )
    assert resultat["positive_class"] == "haut"


def test_garantie_aucune_est_refusee_depuis_la_comparaison() -> None:
    """Une branche sans borne gagnerait pour cette seule raison."""
    frame, schema = _jeu_categoriel()
    with pytest.raises(AnalysisError) as exc:
        _lancer(
            frame,
            schema,
            cible="classe",
            branches=["automate"],
            options={"garantie": "aucune"},
        )
    assert "borne de generalisation" in exc.value.message
    assert "automate/automaton" in (exc.value.hint or "")


def test_l_automate_refuse_les_suites_dans_la_comparaison() -> None:
    """Les plis de §6 decoupent par ligne : ils couperaient les suites en deux."""
    frame, schema = _jeu_categoriel()
    resultat = _lancer(
        frame,
        schema,
        cible="classe",
        branches=["automate"],
        options={"sequence_id": "x1"},
    )
    automate = next(b for b in resultat["branches"] if b.nom == "automate")
    assert automate.applicable is False
    assert "automate/automaton" in automate.raison


def test_le_seuil_de_classification_minimise_l_erreur() -> None:
    from aiw.analysis.pipeline import seuil_optimal

    scores = [0.0, 0.1, 0.2, 0.8, 0.9, 1.0]
    y = [0.0, 0.0, 0.0, 1.0, 1.0, 1.0]
    seuil = seuil_optimal(scores, y)

    assert 0.2 < seuil < 0.8
    # departage : le plus petit seuil qui atteint le minimum.
    assert seuil == pytest.approx(0.5)


def test_la_reference_de_classification_est_la_classe_majoritaire() -> None:
    """Sur une cible desequilibree, 90 % de bonnes reponses peut n'etre rien."""
    import numpy as np

    from aiw.analysis.pipeline import build_folds, reference_majoritaire

    y = np.zeros(100)
    y[:10] = 1.0
    folds = build_folds(100, 4, 1, 1)
    labels, erreur = reference_majoritaire(y, folds)

    assert set(np.unique(labels)) == {0.0}
    assert erreur == pytest.approx(0.1, abs=0.05)


# ------------------------------------------------ schema local a un pli


def test_le_schema_local_relit_les_bornes_sur_le_pli() -> None:
    """Le domaine des fonctions ne doit pas dependre du pli de test."""
    import numpy as np
    import pandas as pd

    from aiw.analysis.pipeline import schema_local

    frame = pd.DataFrame({"x": [1.0, 2.0, 3.0, -5.0]})
    schema = _schema("x")
    masque = np.array([True, True, True, False])

    local = schema_local(frame, schema, masque)
    colonne = local["columns"][0]
    assert colonne["strictly_positive"] is True
    assert colonne["has_negative"] is False

    tout = schema_local(frame, schema, np.ones(4, dtype=bool))
    assert tout["columns"][0]["has_negative"] is True


# Le cycle de vie du temporaire de l'ancien `analysis_full` (ecriture,
# purge, refus, sauvegarde, extension, chemin) a ete retire avec l'outil : le
# plan n'a plus de temporaire, et l'ecriture de son rapport -- sauvegarde,
# extension, chemin, reponse bornee -- est verifiee dans `test_analysis_plan.py`.


def test_le_centrage_est_appris_sur_les_seules_lignes_d_apprentissage() -> None:
    import numpy as np
    import pandas as pd

    from aiw.analysis.features import build_features

    frame = pd.DataFrame({"x": [1.0, 2.0, 3.0, 100.0]})
    schema = _schema("x")
    masque = np.array([True, True, True, False])

    partiel = build_features(frame, schema, ["x"], functions=["exp"], stats_mask=masque)
    complet = build_features(frame, schema, ["x"], functions=["exp"])

    assert partiel.par_nom()["exp_x"].centre == pytest.approx(2.0)
    assert complet.par_nom()["exp_x"].centre == pytest.approx(26.5)
    # Les valeurs, elles, existent pour toutes les lignes.
    assert len(partiel.frame) == 4
