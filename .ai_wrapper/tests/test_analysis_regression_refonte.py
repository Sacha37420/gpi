"""Regression refondue (to_do_analysis_refonte.md §3.1, etape 2a du §8).

Ce que ces tests garantissent :

* **DATA** -- un `.gpkg`/`.geojson` se lit par ses attributs, et la geometrie
  n'est jamais construite. Trois niveaux, du plus fort au plus faible : le type
  exact du resultat, le contenu de ses cellules, l'argument de l'appel ;
* **DQC** -- `SeuilsRegression` porte les deux seuils nommes et deux postures
  sur le **meme** diagnostic que `describe_dataset()` ;
* **verrouillage** (§3.7) -- le sort d'un `ModelFit` ne change que par
  `ecarter()`, jamais par affectation ;
* **abscisse** -- son unicite se recompte colonnes derivees comprises.
"""

from __future__ import annotations

import ast
import shutil
from pathlib import Path

import pytest

import aiw
from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.errors import AnalysisError, DatasetError

pytestmark = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)

_DONNEES = Path(__file__).resolve().parent / "donnees"
_COMMUNES = _DONNEES / "points_communes.geojson"

_LIMITES = {
    "max_rows": 200_000,
    "max_columns": 200,
    "max_source_bytes": 10**8,
    "random_seed": 1,
}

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
}


def _lire(chemin: Path, spec: dict | None = None):
    from aiw.analysis.dataset import lire_jeu

    return lire_jeu(chemin, chemin.name, spec or {}, run_id="t", dataset="principal", **_LIMITES)


def _jeu(workspace: Path, spec: dict | None = None, *, lacunaire: bool = True):
    """120 lignes : `y` explique par `x1` et `x2` ; `x1bis` redondante avec `x1` ;
    `trou` a moitie vide ; `drapeau` une indicatrice 0/1."""
    import numpy as np

    from aiw.analysis.dataset import relire_comme_prepare

    rng = np.random.default_rng(20260821)
    n = 120
    x1 = rng.uniform(1.0, 10.0, n)
    x2 = rng.uniform(1.0, 10.0, n)
    y = 2.0 * x1 + 0.5 * x2 + 0.1 * rng.normal(size=n)
    lignes = ["x1;x2;x1bis;trou;drapeau;y"]
    for i in range(n):
        trou = "" if lacunaire and i % 2 else f"{rng.uniform():.6f}"
        lignes.append(
            f"{x1[i]:.6f};{x2[i]:.6f};{2 * x1[i] + 1e-6 * i:.6f};{trou};{i % 2};{y[i]:.6f}"
        )
    (workspace / "jeu.csv").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    # `dropna: none` : sous le defaut `any_used`, les lignes lacunaires sont
    # retirees a la preparation, avant que la DQC n'ait rien a compter.
    lu = _lire(workspace / "jeu.csv", {"dropna": "none", **(spec or {})})
    return relire_comme_prepare(lu), lu.schema


# ===================================================== DATA : attributs seuls


@pytest.fixture
def communes(workspace: Path) -> Path:
    cible = workspace / "communes.geojson"
    shutil.copy(_COMMUNES, cible)
    return cible


@pytest.fixture
def communes_gpkg(workspace: Path) -> Path:
    geopandas = pytest.importorskip("geopandas")
    cible = workspace / "communes.gpkg"
    geopandas.read_file(_COMMUNES).to_file(cible, layer="communes", driver="GPKG")
    return cible


@pytest.mark.parametrize("fixture", ["communes", "communes_gpkg"])
def test_niveau_1_le_resultat_est_exactement_un_dataframe(fixture, request) -> None:
    """`type(...) is`, pas `isinstance` : un `GeoDataFrame` en herite."""
    import pandas as pd

    from aiw.analysis.dataset import _read_attributes

    chemin = request.getfixturevalue(fixture)
    brut = _read_attributes(chemin, {}, {}, [])
    assert type(brut) is pd.DataFrame
    assert type(_lire(chemin).frame) is pd.DataFrame


@pytest.mark.parametrize("fixture", ["communes", "communes_gpkg"])
def test_niveau_2_aucune_cellule_n_est_une_geometrie(fixture, request) -> None:
    shapely = pytest.importorskip("shapely")
    from shapely.geometry.base import BaseGeometry

    assert shapely  # importe pour la classe de base
    chemin = request.getfixturevalue(fixture)
    frame = _lire(chemin).frame
    assert "geometry" not in frame.columns
    for colonne in frame.columns:
        assert not any(isinstance(v, BaseGeometry) for v in frame[colonne]), colonne
    assert set(frame.columns) == {"nom", "population"}


def test_niveau_3_read_geometry_false_est_l_argument_passe(communes, monkeypatch) -> None:
    """Attrape une regression qui retirerait le parametre sans casser les deux
    premiers tests sur un fichier ou, par accident, rien ne ressemble a une
    geometrie."""
    import pyogrio

    from aiw.analysis.dataset import _read_attributes

    appels: list[dict] = []
    reel = pyogrio.read_dataframe

    def espion(*args, **kwargs):
        appels.append(kwargs)
        return reel(*args, **kwargs)

    monkeypatch.setattr(pyogrio, "read_dataframe", espion)
    _read_attributes(communes, {}, {}, [])
    assert appels and all(a.get("read_geometry") is False for a in appels)


def test_les_attributs_gardent_leur_type(communes) -> None:
    import pyogrio

    n_entites = pyogrio.read_info(str(communes))["features"]
    lu = _lire(communes, {"dropna": "none"})
    types = {c["name"]: c["type"] for c in lu.schema["columns"]}
    assert types["population"] in {"int", "float"}
    assert lu.schema["n_rows"] == n_entites
    # Une population `null` (Rennes) reste un manquant, compte et annonce :
    # sous le `dropna` par defaut, sa ligne part, et un avertissement le dit.
    assert lu.schema["columns"][1]["n_missing"] == 1
    defaut = _lire(communes)
    assert defaut.schema["n_rows"] == n_entites - 1
    assert any("dropna" in a for a in defaut.schema["warnings"])


def test_couche_inconnue_refusee_en_listant_les_reelles(communes_gpkg) -> None:
    with pytest.raises(DatasetError, match="Couches reellement presentes : communes"):
        _lire(communes_gpkg, {"layer": "absente"})


def test_cle_de_classeur_refusee_sur_une_couche(communes) -> None:
    with pytest.raises(DatasetError, match="sheet"):
        _lire(communes, {"sheet": "Feuil1"})


def test_layer_refuse_sur_un_csv(workspace) -> None:
    _jeu(workspace)
    with pytest.raises(DatasetError, match="layer"):
        _lire(workspace / "jeu.csv", {"layer": "x"})


def test_shp_hors_du_premier_lot() -> None:
    from aiw.analysis.dataset import SOURCE_SUFFIXES

    assert ".shp" not in SOURCE_SUFFIXES
    assert {".gpkg", ".geojson"} <= set(SOURCE_SUFFIXES)


def test_le_lecteur_n_appelle_pas_le_lecteur_cartographique() -> None:
    """Sa seule fonction qui rend des lignes materialise la geometrie."""
    source = (Path(aiw.__file__).parent / "analysis" / "dataset.py").read_text(encoding="utf-8")
    assert "mapping" not in {
        partie
        for noeud in ast.walk(ast.parse(source))
        if isinstance(noeud, ast.ImportFrom) and noeud.module
        for partie in noeud.module.split(".")
    }


def test_plan_de_bout_en_bout_sur_un_gpkg(workspace, guard) -> None:
    """Une regression declaree dans un plan, sur les attributs d'un GeoPackage."""
    geopandas = pytest.importorskip("geopandas")
    import numpy as np
    from shapely.geometry import Point

    from aiw.analysis.plans_ouverts import RegistrePlans
    from aiw.config import AnalysisConfig
    from aiw.controllers.analysis_plan import PlanAnalyseController

    rng = np.random.default_rng(3)
    n = 80
    x1 = rng.uniform(1.0, 10.0, n)
    couche = geopandas.GeoDataFrame(
        {"x1": x1, "y": 3.0 * x1 + 0.1 * rng.normal(size=n)},
        geometry=[Point(float(i), float(i)) for i in range(n)],
        crs="EPSG:2154",
    )
    couche.to_file(workspace / "zones.gpkg", layer="zones", driver="GPKG")

    controleur = PlanAnalyseController(
        AnalysisConfig(max_terms=2, cv_folds=3, cv_repeats=1), guard, RegistrePlans()
    )
    reponse = controleur.construire(
        [{"nom": "zones", "chemin": "zones.gpkg", "display_path": "zones.gpkg"}],
        [
            {
                "nom_sortie": "modele",
                "domaine": "regression",
                "operation": "regress",
                "entrees": ["zones"],
                "params": {"target": "y", "functions": ["id"]},
            }
        ],
        {
            "rapport": {"chemin": "r.html", "display_path": "r.html"},
            "resultats_rendus_a_l_agent": [{"etape": "modele", "champs": ["n_effectif", "terms"]}],
        },
    )
    assert reponse["resultats"]["modele"] == {"n_effectif": 80, "terms": ["x1"]}


# ================================================================== DQC


def test_describe_et_dqc_partagent_le_meme_calcul(workspace) -> None:
    """Un seul calcul, deux usages : les verdicts de la DQC sont ceux que
    `describe_dataset()` rend, restreints aux candidates."""
    from aiw.analysis.dataset import diagnostiquer_colonnes
    from aiw.analysis.regression import SeuilsRegression

    frame, schema = _jeu(workspace)
    entrees = ["x1", "x2", "x1bis", "trou", "drapeau"]
    _, dqc = SeuilsRegression().appliquer(frame, schema, entrees)
    diagnostic = diagnostiquer_colonnes(frame, schema, colonnes=entrees)
    assert dqc["signalees"] == diagnostic["a_ecarter"]
    assert dqc["redondantes"] == diagnostic["redondantes"]


def test_les_seuils_sont_nommes() -> None:
    from aiw.analysis.dataset import SEUIL_MANQUANTS, SEUIL_REDONDANCE
    from aiw.analysis.regression import SeuilsRegression

    assert (SEUIL_MANQUANTS, SEUIL_REDONDANCE) == (0.30, 0.98)
    seuils = SeuilsRegression()
    assert (seuils.max_missing_share, seuils.max_abs_correlation, seuils.posture) == (
        0.30,
        0.98,
        "decrire",
    )
    source = (Path(aiw.__file__).parent / "analysis" / "dataset.py").read_text(encoding="utf-8")
    assert "> 0.30" not in source and "> 0.98" not in source


def test_posture_decrire_ne_retire_rien(workspace) -> None:
    from aiw.analysis.regression import SeuilsRegression

    frame, schema = _jeu(workspace)
    entrees = ["x1", "x2", "x1bis", "trou", "drapeau"]
    gardees, dqc = SeuilsRegression().appliquer(frame, schema, entrees)
    assert gardees == entrees
    assert dqc["retirees"] == []
    assert {v["colonne"] for v in dqc["signalees"] if v["critere"] == "manquants"} == {"trou"}
    assert {(p["a"], p["b"]) for p in dqc["redondantes"]} == {("x1", "x1bis")}


def test_posture_filtrer_retire_avant_la_construction(workspace) -> None:
    from aiw.analysis.regression import OperationRegression, SeuilsRegression

    frame, schema = _jeu(workspace)
    resultat = (
        OperationRegression(
            target="y",
            inputs=("x1", "x2", "x1bis", "trou", "drapeau"),
            options={"functions": ["id"]},
            reglages=REGLAGES,
            seuils=SeuilsRegression(posture="filtrer"),
        )
        .executer(frame, schema)
        .resultat
    )
    retirees = {r["colonne"] for r in resultat["dqc"]["retirees"]}
    # La seconde de la paire redondante part, la premiere reste ; l'indicatrice
    # quasi-constante est signalee, jamais retiree.
    assert retirees == {"trou", "x1bis"}
    assert resultat["inputs"] == ["x1", "x2", "drapeau"]
    assert "x1bis" not in resultat["variables"]
    assert any("DQC : 'trou' retiree" in a for a in resultat["warnings"])


def test_un_seuil_declare_change_le_verdict(workspace) -> None:
    from aiw.analysis.regression import SeuilsRegression

    frame, schema = _jeu(workspace)
    gardees, _ = SeuilsRegression(max_missing_share=0.9, posture="filtrer").appliquer(
        frame, schema, ["x2", "trou"]
    )
    assert gardees == ["x2", "trou"]


def test_filtrer_tout_est_un_refus_qui_le_dit(workspace) -> None:
    from aiw.analysis.regression import OperationRegression, SeuilsRegression

    frame, schema = _jeu(workspace)
    with pytest.raises(AnalysisError, match="toutes retirees"):
        OperationRegression(
            target="y",
            inputs=("trou",),
            reglages=REGLAGES,
            seuils=SeuilsRegression(posture="filtrer"),
        ).executer(frame, schema)


@pytest.mark.parametrize(
    ("brut", "motif"),
    [
        ({"posture": "exclure"}, "Posture"),
        ({"max_missing_share": 1.5}, "entre 0 et 1"),
        ({"max_abs_correlation": 0}, r"\]0, 1\]"),
        ({"seuil": 0.2}, "non prevue"),
        ({"max_missing_share": "beaucoup"}, "nombres"),
        ("filtrer", "objet"),
    ],
)
def test_dqc_declaree_est_verifiee(brut, motif) -> None:
    from aiw.analysis.regression import SeuilsRegression

    with pytest.raises(AnalysisError, match=motif):
        SeuilsRegression.depuis_params(brut)


def test_la_posture_par_defaut_decrit_sans_retirer(workspace) -> None:
    """Sans `dqc` declaree, la regression decrit ce qu'elle voit et ne retire
    aucune colonne : memes entrees, une cle `dqc` de plus."""
    from aiw.analysis.regression import OperationRegression

    frame, schema = _jeu(workspace)
    resultat = OperationRegression(
        target="y", inputs=("x1", "x2"), options={"functions": ["id"]}, reglages=REGLAGES
    ).executer(frame, schema).resultat
    assert resultat["inputs"] == ["x1", "x2"]
    assert resultat["dqc"]["posture"] == "decrire"
    assert resultat["dqc"]["retirees"] == []


def test_une_entree_inconnue_est_refusee_en_listant_les_colonnes(workspace) -> None:
    from aiw.analysis.regression import OperationRegression

    frame, schema = _jeu(workspace)
    with pytest.raises(AnalysisError, match="absente.*Colonnes : x1"):
        OperationRegression(target="y", inputs=("x9",), reglages=REGLAGES).executer(
            frame, schema
        )


# ======================================================= verrouillage (§3.7)


def test_le_sort_d_un_modele_ne_s_affecte_pas() -> None:
    from aiw.analysis.regression import ModelFit

    modele = ModelFit(terms=("a",), n=100)
    for attribut in ("status", "reject_reason", "reject_term"):
        with pytest.raises(AttributeError):
            setattr(modele, attribut, "ecarte")


def test_ecarter_est_la_seule_transition() -> None:
    from aiw.analysis.regression import ModelFit

    modele = ModelFit(terms=("a",), n=100)
    modele.ecarter("p-value", "a")
    assert (modele.status, modele.reject_reason, modele.reject_term) == ("ecarte", "p-value", "a")
    with pytest.raises(ValueError, match="deja ecarte"):
        modele.ecarter("effet", "a")
    with pytest.raises(ValueError, match="inconnu"):
        ModelFit(terms=("b",), n=100).ecarter("parce_que")


def test_la_construction_reste_ouverte() -> None:
    from aiw.analysis.regression import ModelFit

    modele = ModelFit(terms=("a",), n=10, _status="ecarte", _reject_reason="colinearite")
    assert modele.status == "ecarte"
    assert modele.to_dict()["reject_reason"] == "colinearite"


def test_aucune_affectation_directe_du_sort_dans_le_module() -> None:
    """Vaut pour `ModelFit` (2a) et `Candidate` (2b) : leur sort ne s'affecte
    que de l'interieur, par `ecarter()` ou `evaluer()`."""
    motif = ("status", "reject_reason", "reject_term", "reason")
    fautifs = []
    for fichier in (Path(aiw.__file__).parent / "analysis").rglob("*.py"):
        for noeud in ast.walk(ast.parse(fichier.read_text(encoding="utf-8"))):
            if isinstance(noeud, ast.Assign | ast.AugAssign):
                cibles = noeud.targets if isinstance(noeud, ast.Assign) else [noeud.target]
                for cible in cibles:
                    elements = cible.elts if isinstance(cible, ast.Tuple) else [cible]
                    for element in elements:
                        if (
                            isinstance(element, ast.Attribute)
                            and element.attr in motif
                            and not (isinstance(element.value, ast.Name) and element.value.id == "self")
                        ):
                            fautifs.append(f"{fichier.name}:{noeud.lineno}")
    assert not fautifs


# ============================================================== abscisse


def _signal(workspace: Path) -> Path:
    lignes = ["t;s"] + [f"{i * 0.1:.3f};{i % 7}" for i in range(40)]
    chemin = workspace / "signal.csv"
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return chemin


def test_une_derivee_ne_peut_pas_porter_une_seconde_abscisse(workspace) -> None:
    spec = {
        "columns": {"t": {"role": "abscisse"}},
        "derive": [{"name": "t2", "expr": "t * 2", "role": "abscisse"}],
    }
    with pytest.raises(DatasetError, match="t, t2.*derivees comprises"):
        _lire(_signal(workspace), spec)


def test_une_derivee_peut_porter_l_unique_abscisse(workspace) -> None:
    spec = {"derive": [{"name": "t2", "expr": "t * 2", "role": "abscisse"}]}
    lu = _lire(_signal(workspace), spec)
    assert [c["name"] for c in lu.schema["columns"] if c["role"] == "abscisse"] == ["t2"]
    assert lu.schema["uniform_sampling"]["column"] == "t2"


def test_role_inconnu_refuse_sur_une_derivee(workspace) -> None:
    spec = {"derive": [{"name": "t2", "expr": "t * 2", "role": "temps"}]}
    with pytest.raises(DatasetError, match="Role 'temps' inconnu"):
        _lire(_signal(workspace), spec)
