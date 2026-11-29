"""Automate refondu (to_do_analysis_refonte.md §3.4, etape 2c du §8).

Ce que ces tests garantissent :

* **CALCULATE** -- construit une fois par ensemble de lignes et partage par
  les trois regimes (il l'etait quatre fois), fige, et jamais partage entre
  plis de validation croisee ;
* **couture fidele** -- `chaine_complete()`, qu'appelle la comparaison, rend
  exactement ce que rend le chemin partage ;
* **DQC** -- R4 est reellement appliquee avec un seuil declarable, et
  l'absence de R6 est dite avec son motif ;
* **objet englobant** -- les trois automates s'exportent ;
* **DATA** -- la classe positive est une valeur observee, l'ordre d'une suite
  se declare ;
* **`MAX_STATES`** -- une seule source de verite.
"""

from __future__ import annotations

import copy
import dataclasses
from pathlib import Path

import pytest

import aiw
from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.errors import AnalysisError

pytestmark = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)

OPTIONS = {"mode": "statique", "cv_folds": 3, "garantie": "holdout"}
REGLAGES = {"max_states": 12}


def _schema(*noms: str, cible: str = "y") -> dict:
    colonnes = [
        {"name": nom, "type": "float", "is_constant": False, "missing_share": 0.0}
        for nom in noms
    ]
    colonnes.append({"name": cible, "type": "int", "is_constant": False, "missing_share": 0.0})
    return {"columns": colonnes}


def _jeu_statique(n=300, graine=11):
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(graine)
    x1 = rng.uniform(0.0, 10.0, n)
    x2 = rng.uniform(0.0, 10.0, n)
    y = ((x1 >= 5.0) & (x2 >= 3.0)).astype(int)
    return pd.DataFrame({"x1": x1, "x2": x2, "y": y}), _schema("x1", "x2")


def _jeu_sequentiel(n_suites=120, longueur=4, graine=5):
    """Une suite est positive si au moins deux de ses instants depassent 5."""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(graine)
    lignes = []
    for s in range(n_suites):
        valeurs = rng.uniform(0.0, 10.0, longueur)
        etiquette = int((valeurs >= 5.0).sum() >= 2)
        for t, v in enumerate(valeurs):
            lignes.append({"suite": f"s{s:04d}", "t": t, "x": v, "y": etiquette})
    frame = pd.DataFrame(lignes)
    schema = _schema("t", "x")
    schema["columns"].insert(0, {"name": "suite", "type": "text", "is_constant": False})
    return frame, schema


def _run(frame, schema, options=None, **kwargs):
    from aiw.analysis.automaton_learn import OperationAutomate

    return OperationAutomate(
        target="y", options={**OPTIONS, **(options or {})}, reglages=dict(REGLAGES)
    ).executer(frame, schema).resultat


# ============================================================== CALCULATE


def test_calculate_est_construit_une_fois_par_ensemble_de_lignes(monkeypatch) -> None:
    """Un bloc pour les trois regimes, un de plus par pli -- plus quatre
    reconstructions identiques pour un seul ensemble de lignes."""
    from aiw.analysis import automaton_learn
    from aiw.analysis.automaton_learn import CalculAutomate

    tailles: list[int] = []
    reel = CalculAutomate.construire.__func__

    def espion(cls, matrice, *args, **kwargs):
        tailles.append(len(matrice))
        return reel(cls, matrice, *args, **kwargs)

    monkeypatch.setattr(automaton_learn.CalculAutomate, "construire", classmethod(espion))
    frame, schema = _jeu_statique()
    resultat = _run(frame, schema)

    n_plis = resultat["references"]["validation_croisee"]["n_plis"]
    assert len(tailles) == n_plis + 1
    # Le bloc de l'ensemble d'apprentissage est le plus grand ; chaque pli a le
    # sien, construit sur ses seules lignes.
    assert tailles.count(max(tailles)) == 1
    assert max(tailles) == resultat["n_units"]


def test_l_apta_partage_n_est_pas_modifie_par_les_trois_regimes() -> None:
    import numpy as np

    from aiw.analysis.automaton_learn import REGIMES, CalculAutomate, chaine_depuis_calcul

    frame, _ = _jeu_statique()
    matrice = frame[["x1", "x2"]].to_numpy()
    etiquettes = frame["y"].to_numpy()
    identifiants = [f"r{i:07d}" for i in range(len(frame))]
    calcul = CalculAutomate.construire(
        matrice, etiquettes, identifiants, ["x1", "x2"], mode="statique", options={}
    )
    avant = copy.deepcopy((calcul.apta.transitions, calcul.apta.counts, calcul.apta.visits))
    for regime in REGIMES:
        chaine = chaine_depuis_calcul(
            calcul, regime=regime, strategy="rpni" if regime != "equilibre" else "edsm",
            options={}, reglages=REGLAGES,
        )
        assert chaine.apta is calcul.apta
    assert (calcul.apta.transitions, calcul.apta.counts, calcul.apta.visits) == avant
    assert np.array_equal(etiquettes, frame["y"].to_numpy())


def test_calculate_est_fige() -> None:
    from aiw.analysis.automaton_learn import CalculAutomate

    frame, _ = _jeu_statique(n=80)
    calcul = CalculAutomate.construire(
        frame[["x1", "x2"]].to_numpy(), frame["y"].to_numpy(),
        [f"r{i}" for i in range(80)], ["x1", "x2"], mode="statique", options={},
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        calcul.n_guards = 99  # type: ignore[misc]


def test_couture_fidele_chaine_complete_egale_le_chemin_partage() -> None:
    """La comparaison appelle `chaine_complete()` dans chaque pli : elle doit
    rendre exactement le meme modele que le chemin a bloc partage."""
    from aiw.analysis.automaton_learn import (
        CalculAutomate,
        chaine_complete,
        chaine_depuis_calcul,
    )

    frame, _ = _jeu_statique()
    args = (
        frame[["x1", "x2"]].to_numpy(),
        frame["y"].to_numpy(),
        [f"r{i:07d}" for i in range(len(frame))],
        ["x1", "x2"],
    )
    directe = chaine_complete(
        *args, mode="statique", regime="equilibre", strategy="edsm",
        options={}, reglages=REGLAGES,
    )
    partagee = chaine_depuis_calcul(
        CalculAutomate.construire(*args, mode="statique", options={}),
        regime="equilibre", strategy="edsm", options={}, reglages=REGLAGES,
    )
    assert directe.retenu.automaton.model_hash() == partagee.retenu.automaton.model_hash()
    assert [e.to_dict() for e in directe.trace] == [e.to_dict() for e in partagee.trace]


def test_le_modele_retenu_est_celui_du_regime_equilibre() -> None:
    """La chaine principale n'est plus recalculee : c'est le regime equilibre."""
    frame, schema = _jeu_statique()
    resultat = _run(frame, schema)
    assert resultat["regimes"]["equilibre"]["canonical"] == resultat["retenu"]["canonical"]


# ================================================================== DQC


def test_r4_est_appliquee_avec_son_seuil() -> None:
    frame, schema = _jeu_statique()
    resultat = _run(frame, schema)
    assert resultat["support"]["regle"] == "R4"
    assert resultat["min_visits_per_state"] == resultat["support"]["min_visits_per_state"] == 20
    for detail in resultat["regimes"].values():
        assert isinstance(detail["support"], list)


def test_r4_signale_un_etat_maigre_avec_un_seuil_declare() -> None:
    frame, schema = _jeu_statique()
    resultat = _run(frame, schema, {"min_visits_per_state": 10_000})
    violations = resultat["support"]["violations"]
    assert violations and all(v["seuil"] == 10_000 for v in violations)
    assert any("regle R4" in a for a in resultat["warnings"])
    # Signaler n'est pas rejeter : la selection reste celle de la borne MDL.
    reference = _run(frame, schema)
    assert resultat["retenu"]["model_hash"] == reference["retenu"]["model_hash"]


def test_l_absence_de_r6_est_dite_avec_son_motif() -> None:
    import inspect

    from aiw.analysis.automaton_learn import R6_NON_LIVREE, support_violations

    assert list(inspect.signature(support_violations).parameters) == ["automate", "min_visits"]
    frame, schema = _jeu_statique()
    assert _run(frame, schema)["support"]["R6"] == R6_NON_LIVREE
    assert "franchissements" in R6_NON_LIVREE


def test_l_automate_ne_porte_plus_de_compte_par_transition() -> None:
    """`fires` ne servait qu'a R6, jamais renseigne ni propage : un champ vide
    qui laisserait croire que R6 pourrait etre verifiee."""
    from aiw.analysis.automaton import Automaton

    assert "fires" not in {f.name for f in dataclasses.fields(Automaton)}


def test_la_figure_affiche_le_seuil_reellement_applique() -> None:
    source = (
        Path(aiw.__file__).parent / "analysis" / "automaton_figures.py"
    ).read_text(encoding="utf-8")
    assert 'get("min_visits_per_state", 20)' not in source
    assert 'resultat["min_visits_per_state"]' in source


def test_seuil_r4_invalide_refuse() -> None:
    frame, schema = _jeu_statique(n=120)
    with pytest.raises(AnalysisError, match="au moins 1"):
        _run(frame, schema, {"min_visits_per_state": -3})


# ======================================================= objet englobant


def test_les_trois_automates_sortent_du_calcul() -> None:
    """§5 : l'equilibre n'est plus le seul regime qui sorte. Les trois formes
    canoniques -- la reference du modele -- vont a l'agent et au rapport."""
    import html

    from aiw.analysis.automaton_learn import REGIMES, OperationAutomate
    from aiw.analysis.report import Document

    frame, schema = _jeu_statique()
    resultat = OperationAutomate(target="y", options=OPTIONS).executer(frame, schema, nom="a")
    assert set(resultat.automates) == set(REGIMES)
    resume = resultat.resume_agent()["regimes"]
    document = Document(titre="plan")
    resultat.rapporter(document, theme="auto", plotly_js="cdn")
    rendu = html.unescape(document.rendre())
    for regime in REGIMES:
        canonique = resume[regime]["canonical"]
        assert canonique.startswith("# etats:")
        assert canonique == resultat.resultat["regimes"][regime]["canonical"]
        assert canonique.splitlines()[0] in rendu


def test_l_objet_englobant_expose_ce_que_lit_la_figure() -> None:
    """Le deplacement de la trace de fusion vers le domaine transverse ne doit
    rien couter : les memes cles restent la."""
    from aiw.analysis.automaton_learn import OperationAutomate

    frame, schema = _jeu_statique()
    resultat = OperationAutomate(target="y", options=OPTIONS).executer(frame, schema).resultat
    for cle in (
        "trace", "occam", "retenu", "automaton", "encoding", "references", "cuts",
        "inputs", "min_visits_per_state",
    ):
        assert cle in resultat, cle
    assert "m_occam" in resultat["occam"]


def test_l_objet_englobant_satisfait_le_contrat_d_etape() -> None:
    import json

    from aiw.analysis.automaton_learn import OperationAutomate
    from aiw.analysis.report import Document
    from aiw.empreinte import json_sur

    frame, schema = _jeu_statique()
    resultat = OperationAutomate(target="y", options=OPTIONS).executer(frame, schema, nom="auto")
    resume = resultat.resume_agent()
    assert set(resume["regimes"]) == {"sans_faux_positifs", "sans_faux_negatifs", "equilibre"}
    assert all("canonical" in d for d in resume["regimes"].values())
    json.dumps(json_sur(resultat.report()))
    assert any("R4" in phrase for phrase in resultat.explain())

    document = Document(titre="t")
    resultat.rapporter(document, theme="auto", plotly_js="inline")
    # Le meme rendu que le rapport solo -- trace de fusion comprise.
    ancres = [s.ancre for s in document.sections]
    assert all(a.startswith("etape-auto-") for a in ancres)
    assert {"etape-auto-trace", "etape-auto-regimes"} <= set(ancres)


def test_max_states_retombe_sur_la_constante() -> None:
    from aiw.analysis.automaton import MAX_STATES
    from aiw.analysis.automaton_learn import OperationAutomate

    frame, schema = _jeu_statique(n=120)
    resultat = OperationAutomate(target="y", options=OPTIONS).executer(frame, schema)
    assert resultat.resultat["reglages"]["max_states"] == MAX_STATES
    assert resultat.resultat["occam"]["m_lisibilite"] == MAX_STATES


def test_aucun_litteral_12_pour_max_states() -> None:
    racine = Path(aiw.__file__).parent
    for relatif in ("controllers/analysis.py", "analysis/pipeline.py"):
        source = (racine / relatif).read_text(encoding="utf-8")
        assert 'get("max_states") or 12' not in source, relatif


# ================================================================== DATA


def test_classe_positive_absente_refusee_en_listant_les_valeurs() -> None:
    frame, schema = _jeu_statique(n=120)
    with pytest.raises(AnalysisError, match="Valeurs observees : 0, 1"):
        _run(frame, schema, {"positive_class": "oui"})


def test_classe_positive_donnee_en_texte_est_reconnue() -> None:
    """« 1 » contre 1 : avant, des etiquettes toutes negatives, sans un mot."""
    frame, schema = _jeu_statique()
    texte = _run(frame, schema, {"positive_class": "1"})
    nombre = _run(frame, schema, {"positive_class": 1})
    assert texte["retenu"]["model_hash"] == nombre["retenu"]["model_hash"]
    assert texte["positive_class"] == "1"


def test_l_ordre_d_une_suite_se_declare() -> None:
    frame, schema = _jeu_sequentiel()
    options = {"mode": "sequentiel", "sequence_id": "suite", "cv_folds": 3,
               "garantie": "holdout"}
    sans = _run(frame, schema, options)
    assert sans["ordre_sequence"]["trie_par"] is None
    assert any("aucun `sort_by`" in a for a in sans["warnings"])

    schema_trie = {**schema, "ordre_lignes": {"trie_par": "t"}}
    avec = _run(frame, schema_trie, options)
    assert avec["ordre_sequence"]["trie_par"] == "t"
    assert not any("aucun `sort_by`" in a for a in avec["warnings"])


def test_la_lecture_trace_le_tri_des_lignes(workspace) -> None:
    from aiw.analysis.dataset import lire_jeu

    (workspace / "s.csv").write_text("t;x\n2;1\n1;2\n3;3\n", encoding="utf-8")
    limites = {"max_rows": 100, "max_columns": 10, "max_source_bytes": 10**6, "random_seed": 1}
    trie = lire_jeu(workspace / "s.csv", "s.csv", {"sort_by": "t"}, run_id="r",
                    dataset="principal", **limites)
    brut = lire_jeu(workspace / "s.csv", "s.csv", {}, run_id="r", dataset="principal",
                    **limites)
    assert trie.schema["ordre_lignes"] == {"trie_par": "t"}
    assert brut.schema["ordre_lignes"] == {"trie_par": None}


# ================================================================== plan


def test_etape_de_plan_automate(workspace, guard) -> None:
    from aiw.analysis.plans_ouverts import RegistrePlans
    from aiw.config import AnalysisConfig
    from aiw.controllers.analysis_plan import PlanAnalyseController

    frame, _ = _jeu_statique()
    frame.to_csv(workspace / "seuils.csv", index=False, sep=";")
    controleur = PlanAnalyseController(AnalysisConfig(), guard, RegistrePlans())
    reponse = controleur.construire(
        [{"nom": "mesures", "chemin": "seuils.csv", "display_path": "seuils.csv"}],
        [
            {
                "nom_sortie": "auto",
                "domaine": "automate",
                "operation": "automaton",
                "entrees": ["mesures"],
                "params": {"target": "y", **OPTIONS, "min_visits_per_state": 5},
            }
        ],
        {
            "rapport": {"chemin": "r.html", "display_path": "r.html"},
            "resultats_rendus_a_l_agent": [{"etape": "auto", "champs": ["support", "regimes"]}],
        },
    )
    rendu = reponse["resultats"]["auto"]
    assert rendu["support"]["min_visits_per_state"] == 5
    assert len(rendu["regimes"]) == 3
