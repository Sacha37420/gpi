"""Bibliotheque de fonctions, domaines et croisements.

Deux regles y sont verifiees plus que les autres, parce que les enfreindre
produit un modele d'allure normale et de contenu faux :

* une variable hors domaine est **ecartee avec sa raison**, jamais reparee en
  silence ;
* un produit n'existe que si ses facteurs viennent de colonnes differentes --
  `sq_x1 x ln_x1` n'est pas une interaction, c'est une fonction de `x1`
  deguisee, qui gonfle le `R^2` sans rien apprendre.
"""

from __future__ import annotations

import pytest

from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.errors import AnalysisError

pytestmark = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)


def _schema(**bornes) -> dict:
    """Schema minimal : seuls les champs de domaine comptent ici."""
    colonnes = []
    for nom, (positif, zero, negatif) in bornes.items():
        colonnes.append(
            {
                "name": nom,
                "type": "float",
                "strictly_positive": positif,
                "has_zero": zero,
                "has_negative": negatif,
            }
        )
    return {"columns": colonnes}


def _frame(**colonnes):
    import pandas as pd

    return pd.DataFrame(colonnes)


def _jeu_positif(n: int = 60):
    import numpy as np

    rng = np.random.default_rng(20260821)
    x1 = rng.uniform(1.0, 10.0, n)
    x2 = rng.uniform(2.0, 20.0, n)
    frame = _frame(x1=x1, x2=x2)
    schema = _schema(x1=(True, False, False), x2=(True, False, False))
    return frame, schema


# ----------------------------------------------------------------- bibliotheque


def test_la_bibliotheque_par_defaut_est_complete() -> None:
    from aiw.analysis.features import DEFAULT_FUNCTIONS, library

    noms = [f.nom for f in library()]
    assert noms == list(DEFAULT_FUNCTIONS)
    assert "ln" in noms and "tanh" in noms


def test_fonction_inconnue_refusee() -> None:
    from aiw.analysis.features import library

    with pytest.raises(AnalysisError) as exc:
        library(["id", "arctan"])
    assert "arctan" in exc.value.message
    assert "disponibles" in exc.value.message


def test_id_garde_le_nom_brut() -> None:
    """La formule finale doit rester lisible : `debit`, pas `id_debit`."""
    from aiw.analysis.features import build_features

    frame, schema = _jeu_positif()
    resultat = build_features(frame, schema, ["x1"], functions=["id", "ln"])
    noms = [v.nom for v in resultat.variables]
    assert "x1" in noms
    assert "id_x1" not in noms
    # L'ambiguite est levee par le champ `fonction`, pas par le nom.
    assert resultat.par_nom()["x1"].fonction == "id"


def test_exp_et_tanh_travaillent_sur_la_variable_centree_reduite() -> None:
    """`exp(debit en m3/h)` deborde des 700 : le centrage n'est pas cosmetique."""
    import numpy as np

    from aiw.analysis.features import build_features

    frame = _frame(debit=np.linspace(100.0, 900.0, 50))
    schema = _schema(debit=(True, False, False))
    resultat = build_features(frame, schema, ["debit"], functions=["exp", "tanh"])

    variable = resultat.par_nom()["exp_debit"]
    assert variable.centre == pytest.approx(500.0, rel=1e-6)
    assert variable.echelle > 0
    assert np.all(np.isfinite(resultat.frame["exp_debit"].to_numpy()))
    # Le centrage-reduction doit apparaitre dans la formule.
    assert "frac" in variable.latex


# --------------------------------------------------------------- 5. domaines


def test_une_colonne_negative_ne_produit_ni_ln_ni_sqrt() -> None:
    from aiw.analysis.features import build_features

    frame = _frame(t=[-5.0, -1.0, 0.0, 3.0, 8.0, 12.0])
    schema = _schema(t=(False, True, True))
    resultat = build_features(frame, schema, ["t"], functions=["id", "ln", "sqrt", "sq"])

    noms = [v.nom for v in resultat.variables]
    assert "ln_t" not in noms
    assert "sqrt_t" not in noms
    assert "t" in noms and "sq_t" in noms

    motifs = {r["name"]: r for r in resultat.rejected}
    assert motifs["ln_t"]["reason"] == "domaine"
    assert "negatives" in motifs["ln_t"]["detail"]


def test_une_colonne_a_zeros_ne_produit_pas_d_inverse() -> None:
    from aiw.analysis.features import build_features

    frame = _frame(q=[0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
    schema = _schema(q=(False, True, False))
    resultat = build_features(frame, schema, ["q"], functions=["inv", "sqrt"])

    noms = [v.nom for v in resultat.variables]
    assert "inv_q" not in noms
    assert "sqrt_q" in noms  # le domaine positif tolere le zero
    assert any("zeros" in r["detail"] for r in resultat.rejected)


def test_allow_shift_produit_une_variable_nommee_et_tracee() -> None:
    """Une reparation doit se voir dans le nom, la formule et les avertissements."""
    from aiw.analysis.features import build_features

    frame = _frame(t=[-5.0, -1.0, 0.0, 3.0, 8.0, 12.0])
    schema = _schema(t=(False, True, True))
    resultat = build_features(
        frame, schema, ["t"], functions=["ln"], allow_shift=True
    )

    variable = resultat.par_nom()["ln_shift_t"]
    assert variable.shift == pytest.approx(5.0 + 1e-3 * 17.0)
    assert "+5" in variable.latex
    assert any("translatee" in a for a in resultat.warnings)
    import numpy as np

    assert np.all(np.isfinite(resultat.frame["ln_shift_t"].to_numpy()))


def test_sans_allow_shift_aucune_reparation() -> None:
    from aiw.analysis.features import build_features

    frame = _frame(t=[-5.0, -1.0, 3.0])
    schema = _schema(t=(False, False, True))
    resultat = build_features(frame, schema, ["t"], functions=["ln"], allow_shift=False)
    assert resultat.variables == []
    assert resultat.warnings == []


# --------------------------------------------------------- variables degenerees


def test_une_colonne_constante_est_ecartee() -> None:
    from aiw.analysis.features import build_features

    frame = _frame(c=[3.0] * 20)
    schema = _schema(c=(True, False, False))
    resultat = build_features(frame, schema, ["c"], functions=["id", "sq"])
    assert resultat.variables == []
    assert all(r["reason"] == "constante" for r in resultat.rejected)


def test_les_doublons_exacts_sont_ecartes() -> None:
    """Deux colonnes affines l'une de l'autre donnent la meme variable.

    Les garder toutes deux rendrait la matrice de conception singuliere sans
    rien apporter. La premiere rencontree gagne, l'ordre etant stable.
    """
    import numpy as np

    base = np.linspace(1.0, 10.0, 40)
    from aiw.analysis.features import build_features

    frame = _frame(a=base, b=2.0 * base + 3.0)
    schema = _schema(a=(True, False, False), b=(True, False, False))
    resultat = build_features(frame, schema, ["a", "b"], functions=["id"])

    assert [v.nom for v in resultat.variables] == ["a"]
    rejet = resultat.rejected[0]
    assert rejet["name"] == "b"
    assert rejet["reason"] == "redondance"
    assert "'a'" in rejet["detail"]


def test_colonne_absente_du_schema_refusee() -> None:
    from aiw.analysis.features import build_features

    frame, schema = _jeu_positif()
    with pytest.raises(AnalysisError, match="absente"):
        build_features(frame, schema, ["inexistante"])


# ------------------------------------------------------------- 4. croisements


def test_pas_de_croisement_entre_deux_transformations_d_un_meme_parametre() -> None:
    """La regle centrale : `sq_x1 x ln_x1` n'est pas une interaction."""
    from aiw.analysis.features import CROSS_SEPARATOR, add_crossings, build_features

    frame, schema = _jeu_positif()
    resultat = build_features(frame, schema, ["x1", "x2"], functions=["ln", "sq"])
    add_crossings(resultat, max_order=2)

    croisees = [v for v in resultat.variables if v.croisee]
    assert croisees, "des croisements auraient du etre construits"
    for variable in croisees:
        facteurs = variable.nom.split(CROSS_SEPARATOR)
        origines = [resultat.par_nom()[f].origine for f in facteurs]
        assert len(set().union(*origines)) == len(facteurs)

    noms = {v.nom for v in resultat.variables}
    assert f"ln_x1{CROSS_SEPARATOR}sq_x1" not in noms
    assert f"sq_x1{CROSS_SEPARATOR}ln_x1" not in noms
    assert f"ln_x1{CROSS_SEPARATOR}sq_x2" in noms


def test_le_croisement_porte_les_deux_origines() -> None:
    from aiw.analysis.features import add_crossings, build_features

    frame, schema = _jeu_positif()
    resultat = build_features(frame, schema, ["x1", "x2"], functions=["ln", "sqrt"])
    add_crossings(resultat, max_order=2)

    croisee = next(v for v in resultat.variables if v.croisee)
    assert croisee.origine == frozenset({"x1", "x2"})
    assert croisee.fonction == "produit"
    assert len(croisee.facteurs) == 2


def test_l_ordre_des_facteurs_est_impose() -> None:
    """Sans ordre alphabetique, `A x B` et `B x A` seraient deux variables jumelles."""
    from aiw.analysis.features import CROSS_SEPARATOR, add_crossings, build_features

    frame, schema = _jeu_positif()
    resultat = build_features(frame, schema, ["x1", "x2"], functions=["ln"])
    add_crossings(resultat, max_order=2)

    for variable in (v for v in resultat.variables if v.croisee):
        facteurs = variable.nom.split(CROSS_SEPARATOR)
        assert facteurs == sorted(facteurs)


def test_le_produit_vaut_bien_le_produit() -> None:
    import numpy as np

    from aiw.analysis.features import CROSS_SEPARATOR, add_crossings, build_features

    frame, schema = _jeu_positif()
    resultat = build_features(frame, schema, ["x1", "x2"], functions=["ln"])
    add_crossings(resultat, max_order=2)

    nom = f"ln_x1{CROSS_SEPARATOR}ln_x2"
    attendu = resultat.frame["ln_x1"].to_numpy() * resultat.frame["ln_x2"].to_numpy()
    assert np.allclose(resultat.frame[nom].to_numpy(), attendu)


def test_ordre_trois_plafonne() -> None:
    from aiw.analysis.features import MAX_INTERACTION_ORDER, add_crossings, build_features

    frame = _frame(
        a=[1.0, 2, 3, 4, 5, 6], b=[2.0, 3, 5, 7, 11, 13], c=[1.0, 4, 9, 16, 25, 36],
        d=[3.0, 1, 4, 1, 5, 9],
    )
    schema = _schema(
        a=(True, False, False), b=(True, False, False),
        c=(True, False, False), d=(True, False, False),
    )
    resultat = build_features(frame, schema, ["a", "b", "c", "d"], functions=["id"])
    add_crossings(resultat, max_order=9)

    ordres = [len(v.facteurs) for v in resultat.variables if v.croisee]
    assert max(ordres) == MAX_INTERACTION_ORDER
    assert any("ramene" in a for a in resultat.warnings)


def test_le_budget_restreint_aux_variables_bien_classees() -> None:
    """Une recherche restreinte qui se presenterait comme exhaustive mentirait."""
    from aiw.analysis.features import add_crossings, build_features

    frame, schema = _jeu_positif()
    resultat = build_features(frame, schema, ["x1", "x2"], functions=["id", "sq"])
    add_crossings(resultat, max_order=2, retenues=["x1", "x2"], budget=2)

    assert any("budget" in a for a in resultat.warnings)
    croisees = [v.nom for v in resultat.variables if v.croisee]
    assert croisees == ["x1__x__x2"]


def test_potential_crossings_s_arrete_au_budget() -> None:
    from aiw.analysis.features import build_features, potential_crossings

    frame, schema = _jeu_positif()
    resultat = build_features(frame, schema, ["x1", "x2"], functions=["id", "sq"])
    # 2 fonctions x 2 fonctions, origines disjointes.
    assert potential_crossings(resultat.variables, 2) == 4
    # Le comptage s'arrete des le budget depasse, sans enumerer le reste.
    assert potential_crossings(resultat.variables, 2, limite=2) == 3


# ------------------------------------------------------------------ criblage


def test_le_criblage_classe_par_r2_et_garde_la_trace_des_recalees() -> None:
    import numpy as np

    from aiw.analysis.features import build_features, screen_univariate

    n = 200
    rng = np.random.default_rng(7)
    x1 = rng.uniform(1.0, 10.0, n)
    x2 = rng.uniform(1.0, 10.0, n)
    cible = 3.0 * np.log(x1) + 0.01 * x2

    frame = _frame(x1=x1, x2=x2)
    schema = _schema(x1=(True, False, False), x2=(True, False, False))
    resultat = build_features(frame, schema, ["x1", "x2"], functions=["id", "ln"])

    retenues, tableau = screen_univariate(resultat, cible, top=2)

    assert tableau[0]["name"] == "ln_x1"
    assert tableau[0]["r2"] > 0.9
    assert len(retenues) <= 2
    # Le tableau complet, recalees comprises : une variable absente sans trace
    # est indiscernable d'une variable oubliee.
    assert len(tableau) == len(resultat.variables)
    assert any(ligne["status"] == "ecartee" for ligne in tableau)


def test_le_criblage_ecarte_les_variables_jumelles() -> None:
    import numpy as np

    from aiw.analysis.features import build_features, screen_univariate

    n = 150
    rng = np.random.default_rng(11)
    x = rng.uniform(1.0, 5.0, n)
    # Correlation d'environ 0,998 : au-dessus du seuil du criblage (0,98), en
    # dessous de celui des doublons exacts (0,9999) qui l'aurait deja ecartee.
    frame = _frame(x=x, presque=x * 2.0 + 0.15 * rng.normal(size=n))
    schema = _schema(x=(True, False, False), presque=(True, False, False))
    resultat = build_features(frame, schema, ["x", "presque"], functions=["id"])
    assert len(resultat.variables) == 2

    _, tableau = screen_univariate(resultat, x + rng.normal(size=n) * 0.01, top=10)
    ecartees = [ligne for ligne in tableau if ligne["status"] == "ecartee"]
    assert len(ecartees) == 1
    assert "mieux classee" in ecartees[0]["reason"]
