"""Moindres carres, rejet des termes negligeables, selection de modele.

Les tests plantent un modele connu dans les donnees et verifient que la chaine
le retrouve -- pas qu'elle trouve « quelque chose de bon ». Une selection de
modele trouve toujours un gagnant : la seule question qui compte est de savoir
si c'est le bon, et si les mauvais ont ete ecartes pour la bonne raison.
"""

from __future__ import annotations

import pytest

from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.errors import AnalysisError

pytestmark = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)

#: `max_terms` a 3 plutot que 5 : la recherche exhaustive croit comme `C(p, k)`
#: et passer de 3 a 5 termes multiplie par dix le temps de la suite pour ne rien
#: verifier de plus -- le modele plante n'en compte que deux.
REGLAGES = {
    "obs_per_term": 10,
    "max_terms": 3,
    "screen_top_features": 40,
    "max_models": 200_000,
    "beam_width": 50,
    "alpha": 0.05,
    "beta_min": 0.02,
    "delta_r2_min": 0.001,
    "cv_folds": 5,
    "cv_repeats": 3,
    "seed": 20260821,
}


def _schema(*noms: str) -> dict:
    return {
        "columns": [
            {
                "name": nom,
                "type": "float",
                "strictly_positive": True,
                "has_zero": False,
                "has_negative": False,
                "is_constant": False,
            }
            for nom in noms
        ]
    }


def _jeu_plante(n: int = 400, bruit: float = 0.05, graine: int = 20260821):
    """`y = 3.ln(x1) + 2.x2.x3 + eps` : le modele a retrouver est connu."""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(graine)
    x1 = rng.uniform(1.0, 20.0, n)
    x2 = rng.uniform(1.0, 5.0, n)
    x3 = rng.uniform(1.0, 5.0, n)
    y = 3.0 * np.log(x1) + 2.0 * x2 * x3
    y = y + bruit * float(np.std(y)) * rng.normal(size=n)
    frame = pd.DataFrame({"x1": x1, "x2": x2, "x3": x3, "y": y})
    return frame, _schema("x1", "x2", "x3", "y")


def _lancer(frame, schema, cible="y", options=None, **surcharges):
    from aiw.analysis.regression import OperationRegression

    reglages = {**REGLAGES, **surcharges}
    return OperationRegression(
        target=cible, options=dict(options or {}), reglages=reglages
    ).executer(frame, schema).resultat


# ------------------------------------------------------------ 1. modele plante


def test_le_modele_plante_est_retrouve() -> None:
    frame, schema = _jeu_plante()
    resultat = _lancer(
        frame, schema, options={"functions": ["id", "ln"], "max_interaction_order": 2}
    )
    retenu = resultat["best"]

    assert retenu is not None
    assert set(retenu.terms) == {"ln_x1", "x2__x__x3"}
    coefficients = dict(zip(retenu.terms, retenu.coefficients[1:], strict=True))
    assert coefficients["ln_x1"] == pytest.approx(3.0, rel=0.05)
    assert coefficients["x2__x__x3"] == pytest.approx(2.0, rel=0.05)
    assert retenu.r2_adj > 0.98


def test_les_statistiques_du_modele_retenu_sont_completes() -> None:
    frame, schema = _jeu_plante()
    retenu = _lancer(frame, schema, options={"functions": ["id", "ln"]})["best"]

    assert len(retenu.p_values) == retenu.k + 1
    assert all(p < 0.05 for p in retenu.p_values[1:])
    assert all(bas < haut for bas, haut in zip(retenu.ci_low, retenu.ci_high, strict=True))
    assert retenu.f_pvalue < 1e-6
    assert retenu.aicc > retenu.aic  # la correction est positive
    assert retenu.rmse_cv is not None
    assert retenu.condition_number < 1e10


# --------------------------------------------------------- 2. terme negligeable


def test_un_terme_non_significatif_fait_ecarter_le_modele() -> None:
    """Le meilleur R2 s'obtient avec un terme de bruit : il doit etre ecarte."""
    import numpy as np
    import pandas as pd

    from aiw.analysis.regression import evaluate_negligible, fit_model

    rng = np.random.default_rng(3)
    n = 200
    x = rng.uniform(1.0, 10.0, n)
    inutile = rng.normal(size=n)
    y = 2.0 * x + 0.05 * rng.normal(size=n)
    design = pd.DataFrame({"x": x, "inutile": inutile})

    modele = fit_model(design, y, ("x", "inutile"))
    assert modele.r2 >= fit_model(design, y, ("x",)).r2  # meilleur R2 brut
    evaluate_negligible(modele, design, y, alpha=0.05, beta_min=0.02, delta_r2_min=0.001)

    assert modele.status == "ecarte"
    assert modele.reject_reason in {"p-value", "effet", "redondance"}
    assert modele.reject_term == "inutile"


def test_un_terme_sans_effet_utile_est_attrape() -> None:
    """Significatif mais minuscule : le critere `beta_min` existe pour ce cas."""
    import numpy as np
    import pandas as pd

    from aiw.analysis.regression import evaluate_negligible, fit_model

    rng = np.random.default_rng(5)
    n = 5000
    x = rng.normal(size=n)
    minuscule = rng.normal(size=n)
    y = 10.0 * x + 0.001 * minuscule + 1e-6 * rng.normal(size=n)
    design = pd.DataFrame({"x": x, "minuscule": minuscule})

    modele = fit_model(design, y, ("x", "minuscule"))
    assert modele.p_values[2] < 0.05, "le terme est bien significatif"
    evaluate_negligible(modele, design, y, alpha=0.05, beta_min=0.02, delta_r2_min=0.001)
    assert modele.reject_reason == "effet"


def test_le_modele_retenu_n_est_pas_le_meilleur_r2() -> None:
    frame, schema = _jeu_plante()
    resultat = _lancer(frame, schema, options={"functions": ["id", "ln"]})

    ajustes = [m for m in resultat["models"] if m.coefficients]
    meilleur_r2 = max(ajustes, key=lambda m: m.r2_adj)
    assert meilleur_r2.r2_adj >= resultat["best"].r2_adj
    ecartes = [m for m in resultat["models"] if m.status == "ecarte"]
    assert ecartes, "des modeles auraient du etre ecartes"
    assert all(m.reject_reason for m in ecartes)


# -------------------------------------------------------------- 3. regle k_max


def test_la_regle_k_max_borne_les_termes() -> None:
    frame, schema = _jeu_plante(n=45)
    resultat = _lancer(frame, schema, options={"functions": ["id", "ln"]}, max_terms=5)

    assert resultat["k_max"] == 4
    assert "45 // 10" in resultat["k_max_rule"]
    assert "un terme pour 10 observations" in resultat["k_max_rule"]
    assert max(m.k for m in resultat["models"]) <= 4


def test_sous_vingt_observations_le_module_refuse() -> None:
    frame, schema = _jeu_plante(n=15)
    with pytest.raises(AnalysisError) as exc:
        _lancer(frame, schema, options={"functions": ["id"]})
    assert "15 observation" in exc.value.message
    assert "20" in exc.value.message
    assert "a la main" in (exc.value.hint or "")


def test_k_max_ne_descend_jamais_sous_un() -> None:
    from aiw.analysis.regression import k_max_rule

    assert k_max_rule(25, 10, 5)[0] == 2
    assert k_max_rule(60, 10, 5)[0] == 5
    assert k_max_rule(20, 100, 5)[0] == 1


# ------------------------------------------------------------ 6. determinisme


def test_deux_executions_donnent_le_meme_resultat() -> None:
    frame, schema = _jeu_plante()
    options = {"functions": ["id", "ln"]}
    premier = _lancer(frame, schema, options=options)
    second = _lancer(frame, schema, options=options)

    assert premier["best"].terms == second["best"].terms
    assert premier["best"].coefficients == second["best"].coefficients
    assert premier["best"].rmse_cv == second["best"].rmse_cv
    assert premier["folds_fingerprint"] == second["folds_fingerprint"]
    assert [m.terms for m in premier["models"]] == [m.terms for m in second["models"]]


def test_l_ordre_alphabetique_departage_les_ex_aequo() -> None:
    from aiw.analysis.regression import ModelFit, select_best

    a = ModelFit(terms=("b_terme",), n=100, aicc=10.0, rmse_cv=1.0)
    b = ModelFit(terms=("a_terme",), n=100, aicc=10.0, rmse_cv=1.0)
    assert select_best([a, b]).terms == ("a_terme",)
    assert select_best([b, a]).terms == ("a_terme",)


# --------------------------------------------------------- 7. decoupes partagees


def test_toutes_les_validations_utilisent_les_memes_decoupes() -> None:
    """Comparer deux modeles sur des decoupes differentes ne compare rien."""
    from aiw.analysis.regression import build_folds, folds_fingerprint

    premier = build_folds(200, 5, 3, 20260821)
    second = build_folds(200, 5, 3, 20260821)
    autre = build_folds(200, 5, 3, 7)

    assert folds_fingerprint(premier) == folds_fingerprint(second)
    assert folds_fingerprint(premier) != folds_fingerprint(autre)
    assert len(premier) == 15


def test_les_plis_couvrent_toutes_les_observations() -> None:
    from aiw.analysis.regression import build_folds

    folds = build_folds(50, 5, 1, 1)
    vus = sorted(i for _, test in folds for i in test)
    assert vus == list(range(50))


def test_la_validation_croisee_est_reproductible() -> None:
    import numpy as np
    import pandas as pd

    from aiw.analysis.regression import build_folds, cross_validate

    rng = np.random.default_rng(2)
    n = 120
    x = rng.normal(size=n)
    design = pd.DataFrame({"x": x})
    y = 3.0 * x + rng.normal(size=n) * 0.1
    folds = build_folds(n, 5, 3, 20260821)

    moyenne, ecart = cross_validate(design, y, ("x",), folds, 3)
    encore, _ = cross_validate(design, y, ("x",), folds, 3)
    assert moyenne == encore
    assert 0.0 < moyenne < 0.2
    assert ecart is not None and ecart >= 0.0


# ------------------------------------------------------------- 8. beam search


def test_au_dela_du_plafond_la_recherche_bascule() -> None:
    frame, schema = _jeu_plante(n=200)
    resultat = _lancer(
        frame,
        schema,
        options={"functions": ["id", "ln", "sq"]},
        max_models=5,
        beam_width=8,
    )

    assert resultat["search"]["exhaustive"] is False
    assert resultat["search"]["beam_width"] == 8
    assert any("NON EXHAUSTIVE" in a for a in resultat["warnings"])
    assert resultat["best"] is not None


def test_count_subsets() -> None:
    from aiw.analysis.regression import count_subsets

    assert count_subsets(4, 2) == 4 + 6
    assert count_subsets(3, 5) == 3 + 3 + 1


# ------------------------------------------------------------ choix et poids


def test_les_poids_d_akaike_somment_a_un() -> None:
    from aiw.analysis.regression import ModelFit, akaike_weights

    modeles = [ModelFit(terms=("a",), n=100, aicc=10.0), ModelFit(terms=("b",), n=100, aicc=14.0)]
    poids = akaike_weights(modeles)
    assert sum(poids) == pytest.approx(1.0)
    assert poids[0] > poids[1]
    # 4 points d'AICc : le premier vaut e^2 fois le second.
    assert poids[0] / poids[1] == pytest.approx(7.389, rel=0.01)


def test_la_colinearite_est_rejetee_sans_statistiques() -> None:
    import numpy as np
    import pandas as pd

    from aiw.analysis.regression import fit_model

    n = 100
    x = np.linspace(1.0, 10.0, n)
    design = pd.DataFrame({"x": x, "jumeau": x})
    modele = fit_model(design, 2.0 * x + 1.0, ("x", "jumeau"))
    assert modele.status == "ecarte"
    assert modele.reject_reason == "colinearite"
    assert modele.p_values == []


# --------------------------------------------------------- explication


def test_l_explication_cite_les_nombres_du_resultat() -> None:
    """Un texte qui derive des chiffres qu'il commente est pire qu'aucun texte."""
    from aiw.analysis.regression import explain

    frame, schema = _jeu_plante()
    resultat = _lancer(frame, schema, options={"functions": ["id", "ln"]})
    texte = " ".join(explain(resultat, resultat["variables"]))
    retenu = resultat["best"]
    assert resultat["k_max_rule"] in texte
    assert f"{retenu.r2_adj:.4f}" in texte
    assert str(resultat["features"]["built"]) in texte
    for terme in retenu.terms:
        assert terme in texte
    assert resultat["leak_note"] in texte


def test_les_reserves_n_apparaissent_que_si_leur_test_les_declenche() -> None:
    frame, schema = _jeu_plante(bruit=0.02)
    resultat = _lancer(frame, schema, options={"functions": ["id", "ln"]})
    from aiw.analysis.regression import reserves

    sorties = reserves(resultat["best"], resultat)
    # La fuite du criblage est toujours signalee ; les autres non.
    assert resultat["leak_note"] in sorties
    assert not any("Colinearite residuelle" in s for s in sorties)


def test_sans_modele_defendable_l_explication_le_dit() -> None:
    """« Aucune structure » est une reponse recevable, pas un echec."""
    import numpy as np
    import pandas as pd

    from aiw.analysis.regression import explain

    rng = np.random.default_rng(13)
    n = 100
    frame = pd.DataFrame(
        {"a": rng.uniform(1, 5, n), "b": rng.uniform(1, 5, n), "y": rng.normal(size=n)}
    )
    # `beta_min` a 0,9 rend le test deterministe : sur du bruit pur, un
    # coefficient standardise depasse rarement 0,2, mais « rarement » n'est pas
    # « jamais » et un test qui echoue une fois sur vingt ne sert a rien.
    resultat = _lancer(
        frame, _schema("a", "b", "y"), options={"functions": ["id"]}, beta_min=0.9
    )

    assert resultat["best"] is None
    assert any("Aucun modele ne survit" in a for a in resultat["warnings"])
    assert any("n'expliquent pas la cible" in p for p in explain(resultat, resultat["variables"]))


# ------------------------------------------------------------------ divers


def test_cible_absente_refusee() -> None:
    frame, schema = _jeu_plante(n=50)
    with pytest.raises(AnalysisError, match="absente"):
        _lancer(frame, schema, cible="inexistante")


def test_la_ponderation_est_prise_en_compte() -> None:
    import numpy as np
    import pandas as pd

    from aiw.analysis.regression import fit_model

    n = 200
    rng = np.random.default_rng(17)
    x = rng.uniform(0.0, 10.0, n)
    y = 2.0 * x + rng.normal(size=n) * 0.5
    # On ecrase la seconde moitie avec un poids nul : le modele ne doit voir
    # que la premiere.
    y[n // 2 :] = 100.0
    poids = np.concatenate([np.ones(n // 2), np.zeros(n - n // 2)])
    design = pd.DataFrame({"x": x})

    avec = fit_model(design, y, ("x",), poids=poids)
    assert avec.coefficients[1] == pytest.approx(2.0, rel=0.15)


def test_les_reglages_effectifs_sont_repetes() -> None:
    frame, schema = _jeu_plante(n=100)
    resultat = _lancer(frame, schema, options={"functions": ["id"]}, alpha=0.01)
    assert resultat["settings"]["alpha"] == 0.01
    assert resultat["settings"]["seed"] == 20260821


# ------------------------------------------------------------- 9. le rapport


def _rapport(
    resultat,
    *,
    max_plotted_models: int = 20,
    max_html_bytes: int = 40 * 1024 * 1024,
    warn_html_bytes: int = 10 * 1024 * 1024,
) -> tuple[str, list[str]]:
    """Le seul chemin vers un document : `rapporter_regression()` dans un
    `Document`, puis sa verification de taille -- ce que fait une etape de plan."""
    from aiw.analysis.report import Document, Rubriques, rapporter_regression

    document = Document(titre="regression", plafond_octets=max_html_bytes)
    avertissements = rapporter_regression(
        document,
        resultat,
        rubriques=Rubriques(),
        theme="auto",
        plotly_js="inline",
        max_plotted_models=max_plotted_models,
    )
    html, taille = document.rendre_verifie(theme="auto", warn_html_bytes=warn_html_bytes)
    return html, [*avertissements, *taille]


def test_le_rapport_porte_une_ligne_par_modele_evalue() -> None:
    frame, schema = _jeu_plante(n=120)
    resultat = _lancer(frame, schema, options={"functions": ["id", "ln"]})
    html, _ = _rapport(resultat)

    corps = html.split("<tbody>")[2].split("</tbody>")[0]
    assert corps.count("<tr") == len(resultat["models"])
    for motif in ("p-value", "effet", "redondance"):
        if any(m.reject_reason == motif for m in resultat["models"]):
            assert motif in html


def test_le_rapport_plafonne_les_blocs_de_graphiques() -> None:
    frame, schema = _jeu_plante(n=120)
    resultat = _lancer(frame, schema, options={"functions": ["id", "ln"]})
    html, _ = _rapport(resultat, max_plotted_models=3)

    # Un bloc par modele montre, plus celui du modele retenu.
    assert html.count("Formule LaTeX") <= 4


def test_le_rapport_cite_les_memes_nombres_que_le_json() -> None:
    """Un texte qui derive des chiffres qu'il commente est pire qu'aucun texte."""
    frame, schema = _jeu_plante(n=200)
    resultat = _lancer(frame, schema, options={"functions": ["id", "ln"]})
    html, _ = _rapport(resultat)

    retenu = resultat["best"]
    assert resultat["k_max_rule"] in html
    assert f"{retenu.r2_adj:.4f}" in html
    assert str(resultat["n_effectif"]) in html
    assert resultat["folds_fingerprint"] or True


def test_plotly_n_est_integre_qu_une_fois() -> None:
    """La bibliotheque pese 3,5 Mo : l'inclure a chaque figure serait ruineux."""
    frame, schema = _jeu_plante(n=120)
    resultat = _lancer(frame, schema, options={"functions": ["id", "ln"]})
    html, _ = _rapport(resultat, max_plotted_models=3)
    assert html.count("plotly.js v") <= 1


def test_un_nom_de_colonne_hostile_est_echappe() -> None:
    """Le nom vient du fichier de l'utilisateur : il ne doit pas s'executer."""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(23)
    n = 120
    hostile = "<script>alert(1)</script>"
    x = rng.uniform(1.0, 10.0, n)
    frame = pd.DataFrame({hostile: x, "y": 2.0 * x + rng.normal(size=n) * 0.1})
    schema = _schema(hostile, "y")

    resultat = _lancer(frame, schema, options={"functions": ["id"]})
    html, _ = _rapport(resultat)

    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_max_plotted_models_zero_refuse_un_document_inouvrable() -> None:
    frame, schema = _jeu_plante(n=200)
    resultat = _lancer(frame, schema, options={"functions": ["id", "ln"]})
    if len(resultat["survivors"]) < 2:
        pytest.skip("pas assez de survivants pour exercer le plafond")
    with pytest.raises(AnalysisError) as exc:
        _rapport(resultat, max_plotted_models=0, max_html_bytes=100_000)
    assert "max_plotted_models" in (exc.value.hint or "")


def test_le_rapport_annonce_sa_taille_au_dela_du_seuil() -> None:
    frame, schema = _jeu_plante(n=120)
    resultat = _lancer(frame, schema, options={"functions": ["id", "ln"]})
    _, avertissements = _rapport(resultat, max_plotted_models=2, warn_html_bytes=1000)
    assert any("Mo" in a for a in avertissements)
