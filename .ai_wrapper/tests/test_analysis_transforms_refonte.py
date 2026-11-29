"""Transformees refondues (to_do_analysis_refonte.md §3.2, etape 2d du §8).

Ce que ces tests garantissent :

* **l'abscisse** est verifiee quand une transformee la consomme : unicite
  derivees comprises, type numerique ou date, dates en secondes depuis zero ;
* **une classe par transformee**, chaque garde-fou propre etant une methode
  autonome appelee avant le calcul ;
* **`sigma >= 0`** n'est ecrit qu'une fois : la fonction de transfert le
  delegue a la transformee de Laplace ;
* **la regularite du pas** n'a qu'un calcul et qu'une tolerance ;
* **les cinq seuils** hors de portee deviennent declarables, valeur calibree
  en defaut ;
* **la fonction de transfert** est un objet a part, qui prend deux jeux.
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


def _sinus(n: int = 512, dt: float = 0.01):
    import numpy as np

    t = np.arange(n) * dt
    return t, np.sin(2 * np.pi * 5.0 * t)


def _couple(n: int = 4096, dt: float = 0.01, graine: int = 3):
    """Entree large bande, sortie filtree plus un peu de bruit."""
    import numpy as np

    rng = np.random.default_rng(graine)
    t = np.arange(n) * dt
    entree = rng.normal(size=n)
    noyau = np.ones(5) / 5.0
    sortie = np.convolve(entree, noyau, mode="same") + 0.05 * rng.normal(size=n)
    return t, entree, sortie


def _meta(nom: str, type_: str = "float", role: str | None = None) -> dict:
    return {"name": nom, "type": type_, "role": role}


# ============================================================== abscisse


def test_deux_abscisses_sont_refusees_au_lieu_de_prendre_la_premiere() -> None:
    from aiw.analysis.dataset import choisir_abscisse

    schema = {"columns": [_meta("t", role="abscisse"), _meta("t2", role="abscisse")]}
    with pytest.raises(AnalysisError, match="Plusieurs colonnes.*t, t2"):
        choisir_abscisse(schema)


def test_une_abscisse_textuelle_est_refusee_avec_un_message_lisible() -> None:
    from aiw.analysis.dataset import choisir_abscisse

    schema = {"columns": [_meta("jour", "text", "abscisse"), _meta("s")]}
    with pytest.raises(AnalysisError, match="type text"):
        choisir_abscisse(schema)
    with pytest.raises(AnalysisError, match="type text"):
        choisir_abscisse(schema, "jour")


def test_sans_abscisse_le_refus_dit_quoi_faire() -> None:
    from aiw.analysis.dataset import choisir_abscisse

    with pytest.raises(AnalysisError) as exc:
        choisir_abscisse({"columns": [_meta("s")]})
    assert "derivee" in (exc.value.hint or "")


def test_une_date_devient_des_secondes_depuis_zero() -> None:
    import pandas as pd

    from aiw.analysis.plan_catalogue import JeuEnMemoire

    frame = pd.DataFrame(
        {"quand": pd.to_datetime(["2026-01-01 00:00:00", "2026-01-01 00:00:10"]), "s": [1, 2]}
    )
    jeu = JeuEnMemoire(
        nom="j",
        frame=frame,
        schema={"columns": [_meta("quand", "datetime", "abscisse"), _meta("s")]},
        meta={},
    )
    meta, valeurs = jeu.colonne_abscisse()
    assert meta["name"] == "quand"
    assert list(valeurs) == [0.0, 10.0]


def test_une_date_relue_d_un_csv_garde_sa_duree(workspace) -> None:
    """Defaut trouve pendant la refonte : `astype("int64") / 1e9` supposait des
    nanosecondes, et une duree de dix secondes devenait un centieme quand pandas
    rangeait la date en microsecondes -- un facteur mille, sans aucun message.
    Teste sur le chemin reel : lecture, aller-retour CSV, abscisse."""
    from aiw.analysis.dataset import lire_jeu, relire_comme_prepare
    from aiw.analysis.plan_catalogue import JeuEnMemoire

    (workspace / "d.csv").write_text(
        "quand;s\n2026-01-01 00:00:00;1\n2026-01-01 00:00:10;2\n2026-01-01 00:00:20;3\n",
        encoding="utf-8",
    )
    lu = lire_jeu(
        workspace / "d.csv",
        "d.csv",
        {"columns": {"quand": {"type": "datetime", "role": "abscisse"}}},
        run_id="r",
        dataset="principal",
        max_rows=100,
        max_columns=10,
        max_source_bytes=10**6,
        random_seed=1,
    )
    jeu = JeuEnMemoire(nom="d", frame=relire_comme_prepare(lu), schema=lu.schema, meta={})
    _, valeurs = jeu.colonne_abscisse()
    assert list(valeurs) == [0.0, 10.0, 20.0]
    assert lu.schema["uniform_sampling"]["dt"] == 10.0


def test_aucun_controleur_ne_choisit_l_abscisse_a_sa_facon() -> None:
    """Un seul chemin pour l'abscisse, `choisir_abscisse` -- l'ancien
    controleur, qui prenait la premiere candidate, a perdu ses transformees."""
    for nom in ("analysis.py", "analysis_plan.py"):
        source = (Path(aiw.__file__).parent / "controllers" / nom).read_text(encoding="utf-8")
        assert "candidates[0]" not in source, nom


# ================================================================ classes


def test_une_classe_par_transformee_et_pas_une_de_plus() -> None:
    from aiw.analysis.transforms import (
        TRANSFORM_KINDS,
        TRANSFORMATIONS,
        AbelTransformation,
        FourierTransformation,
        LaplaceTransformation,
        Transformation,
    )

    assert tuple(TRANSFORMATIONS) == TRANSFORM_KINDS
    for classe in (FourierTransformation, LaplaceTransformation, AbelTransformation):
        assert issubclass(classe, Transformation)
    # Fourier n'a aucun garde-fou propre : il herite de la base sans rien redefinir.
    assert "verifier" not in FourierTransformation.__dict__


def test_abel_porte_ses_propres_defauts_et_refuse_de_reechantillonner() -> None:
    from aiw.analysis.transforms import AbelTransformation

    assert AbelTransformation().options_par_defaut() == {"window": "rect", "detrend": "none"}
    assert AbelTransformation.reechantillonne is False


def test_la_direction_d_abel_est_verifiee_avant_tout_calcul() -> None:
    """Un signal truffe de trous serait refuse par le pretraitement : c'est
    pourtant la direction manquante qui est dite, parce qu'elle passe avant."""
    import numpy as np

    from aiw.analysis.transforms import transform

    r = np.linspace(0.0, 1.0, 64)
    y = np.full(64, np.nan)
    with pytest.raises(AnalysisError, match="direction"):
        transform(r, y, "abel", {})


def test_aucune_methode_n_accepte_une_fonction() -> None:
    """Danger n1 : fenetres, detrends et methodes sont des noms, jamais du code."""
    import inspect

    from aiw.analysis.transforms import TRANSFORMATIONS

    for classe in TRANSFORMATIONS.values():
        for nom, methode in inspect.getmembers(classe, inspect.isfunction):
            for parametre in inspect.signature(methode).parameters.values():
                assert "Callable" not in str(parametre.annotation), (classe, nom)


# ============================================================ sigma >= 0


def test_la_regle_sigma_n_est_ecrite_qu_une_fois() -> None:
    racine = Path(aiw.__file__).parent / "analysis"
    assert "refuse par defaut" not in (racine / "transfer.py").read_text(encoding="utf-8")
    source = (racine / "transforms.py").read_text(encoding="utf-8")
    assert source.count("refuse par defaut") == 1


def test_la_fonction_de_transfert_delegue_le_garde_fou(monkeypatch) -> None:
    from aiw.analysis import transforms
    from aiw.analysis.transfer import transfer_function

    appels: list[list[float]] = []
    reel = transforms.LaplaceTransformation.verifier_sigma

    def espion(sigmas, **kwargs):
        appels.append(list(sigmas))
        return reel(sigmas, **kwargs)

    monkeypatch.setattr(transforms.LaplaceTransformation, "verifier_sigma", staticmethod(espion))
    t, entree, sortie = _couple()
    transfer_function(t, entree, sortie, {"sigma": 0.5}, kind="laplace")
    assert appels == [[0.5]]


def test_sigma_negatif_dans_un_transfert_refuse_puis_annonce() -> None:
    from aiw.analysis.transfer import transfer_function

    t, entree, sortie = _couple()
    with pytest.raises(AnalysisError) as exc:
        transfer_function(t, entree, sortie, {"sigma": -0.5}, kind="laplace")
    assert "allow_negative_sigma" in (exc.value.hint or "")
    force = transfer_function(
        t, entree, sortie, {"sigma": -0.5, "allow_negative_sigma": True}, kind="laplace"
    )
    assert any("SIGMA NEGATIF" in a for a in force["warnings"])


# ================================================== regularite du pas


def test_une_seule_tolerance_et_un_seul_calcul_du_pas() -> None:
    from aiw.analysis import dataset, transforms

    assert transforms.UNIFORM_TOLERANCE is dataset.UNIFORM_TOLERANCE
    arbre = ast.parse(
        (Path(aiw.__file__).parent / "analysis" / "transforms.py").read_text(encoding="utf-8")
    )
    affectes = {
        cible.id
        for noeud in ast.walk(arbre)
        if isinstance(noeud, ast.Assign)
        for cible in noeud.targets
        if isinstance(cible, ast.Name)
    }
    assert "UNIFORM_TOLERANCE" not in affectes


def test_preparation_et_transformee_s_accordent_sur_la_regularite() -> None:
    """Le meme calcul decide des deux cotes : un pas annonce irregulier a la
    preparation est reechantillonne par la transformee, et reciproquement."""
    import numpy as np
    import pandas as pd

    from aiw.analysis.dataset import _uniform_sampling
    from aiw.analysis.transforms import transform

    t = np.arange(200) * 0.01
    t[50] += 0.002
    y = np.sin(t)
    annonce = _uniform_sampling(
        pd.DataFrame({"t": t}), [{"name": "t", "role": "abscisse"}]
    )
    _, resultat = transform(t, y, "fourier", {})
    reechantillonne = any("reechantillonne" in a for a in resultat["warnings"])
    assert annonce["uniform"] is False
    assert reechantillonne


# ======================================================= seuils declarables


def test_les_defauts_sont_les_valeurs_calibrees() -> None:
    from aiw.analysis import dataset, transfer, transforms

    signal = transforms.SeuilsSignal()
    assert (signal.max_gap_share, signal.max_gap_length, signal.uniform_tolerance) == (
        transforms.MAX_GAP_SHARE,
        transforms.MAX_GAP_LENGTH,
        dataset.UNIFORM_TOLERANCE,
    )
    croise = transfer.SeuilsTransfert()
    assert (croise.min_segments, croise.dt_tolerance) == (
        transfer.MIN_SEGMENTS,
        transfer.DT_TOLERANCE,
    )


def test_un_trou_plus_long_passe_si_le_seuil_est_declare() -> None:
    import numpy as np

    from aiw.analysis.transforms import SeuilsSignal, transform

    t, y = _sinus(n=1000)
    y[300:305] = np.nan
    with pytest.raises(AnalysisError, match="5 points"):
        transform(t, y, "fourier", {})
    _, resultat = transform(
        t, y, "fourier", {}, seuils=SeuilsSignal(max_gap_length=5)
    )
    assert any("interpol" in a for a in resultat["warnings"])


def test_une_tolerance_declaree_evite_le_reechantillonnage() -> None:
    from aiw.analysis.transforms import SeuilsSignal, transform

    t, y = _sinus()
    t[100] += 1e-5
    _, defaut = transform(t, y, "fourier", {})
    _, tolerant = transform(t, y, "fourier", {}, seuils=SeuilsSignal(uniform_tolerance=0.01))
    assert any("reechantillonne" in a for a in defaut["warnings"])
    assert not any("reechantillonne" in a for a in tolerant["warnings"])


def test_min_segments_declare_change_le_choix_de_l_estimateur() -> None:
    from aiw.analysis.transfer import SeuilsTransfert, transfer_function

    t, entree, sortie = _couple(n=1024)
    defaut = transfer_function(t, entree, sortie, {"nperseg": 256})
    exigeant = transfer_function(
        t, entree, sortie, {"nperseg": 256}, seuils=SeuilsTransfert(min_segments=50)
    )
    assert defaut["summary"]["estimator"] == "h1"
    assert exigeant["summary"]["estimator"] == "direct"
    assert "50 necessaires" in exigeant["summary"]["estimator_reason"]


def test_dt_tolerance_declaree_accepte_un_leger_ecart() -> None:
    import numpy as np

    from aiw.analysis.transfer import SeuilsTransfert, TransferFunction

    t, entree, sortie = _couple(n=1024)
    t_decale = t * (1 + 1e-6)
    stricte = TransferFunction()
    with pytest.raises(AnalysisError, match="pas d'echantillonnage"):
        stricte.calculer(
            t, entree, t_decale, sortie, noms=("a", "b"), coherence_min=0.8, default_window="hann"
        )
    souple = TransferFunction(seuils=SeuilsTransfert(dt_tolerance=1e-4))
    resultat = souple.calculer(
        t, entree, t_decale, sortie, noms=("a", "b"), coherence_min=0.8, default_window="hann"
    )
    assert np.all(np.isfinite(resultat["amplitude"]))
    assert resultat["summary"]["dqc"]["dt_tolerance"] == 1e-4


@pytest.mark.parametrize(
    ("classe", "brut", "motif"),
    [
        ("SeuilsSignal", {"max_gap_share": 1.5}, r"\[0, 1\["),
        ("SeuilsSignal", {"uniform_tolerance": 0}, r"\]0, 1\["),
        ("SeuilsSignal", {"max_gap_length": "long"}, "nombres"),
        ("SeuilsTransfert", {"min_segments": 1}, "au moins 2"),
        ("SeuilsTransfert", {"dt_tolerance": 2}, r"\]0, 1\["),
    ],
)
def test_seuils_invalides_refuses(classe, brut, motif) -> None:
    from aiw.analysis import transfer, transforms

    fabrique = getattr(transforms, classe, None) or getattr(transfer, classe)
    with pytest.raises(AnalysisError, match=motif):
        fabrique.depuis_params(brut)


# ================================================================ plan


def _plan(controleur, sources, etape, champs):
    return controleur.construire(
        sources,
        [etape],
        {
            "rapport": {"chemin": "r.html", "display_path": "r.html"},
            "resultats_rendus_a_l_agent": [{"etape": etape["nom_sortie"], "champs": champs}],
        },
    )


@pytest.fixture
def controleur(guard):
    from aiw.analysis.plans_ouverts import RegistrePlans
    from aiw.config import AnalysisConfig
    from aiw.controllers.analysis_plan import PlanAnalyseController

    return PlanAnalyseController(AnalysisConfig(), guard, RegistrePlans())


def _ecrire(workspace: Path, nom: str, colonnes: dict) -> None:
    import pandas as pd

    pd.DataFrame(colonnes).to_csv(workspace / nom, index=False, sep=";")


def _source(nom: str, fichier: str) -> dict:
    return {
        "nom": nom,
        "chemin": fichier,
        "display_path": fichier,
        "spec": {"columns": {"t": {"role": "abscisse"}}},
    }


def test_abel_dans_un_plan_n_herite_plus_de_la_fenetre_de_configuration(
    controleur, workspace
) -> None:
    import numpy as np

    r = np.linspace(0.0, 3.0, 128)
    _ecrire(workspace, "profil.csv", {"t": r, "f": np.exp(-(r**2))})
    reponse = _plan(
        controleur,
        [_source("profil", "profil.csv")],
        {
            "nom_sortie": "projection",
            "domaine": "transformee",
            "operation": "abel",
            "entrees": ["profil"],
            "params": {"signal": "f", "direction": "forward"},
        },
        ["preparation", "direction"],
    )
    rendu = reponse["resultats"]["projection"]
    assert rendu["direction"] == "forward"
    assert rendu["preparation"]["window"] == "rect"
    assert "ignoree par Abel" not in reponse["texte"]


def test_fourier_dans_un_plan_avec_dqc(controleur, workspace) -> None:
    import numpy as np

    t, y = _sinus(n=1000)
    y[300:305] = np.nan
    _ecrire(workspace, "s.csv", {"t": t, "s": y})
    etape = {
        "nom_sortie": "spectre",
        "domaine": "transformee",
        "operation": "fourier",
        "entrees": ["mesures"],
        "params": {"signal": "s"},
    }
    sources = [{**_source("mesures", "s.csv"), "spec": {**_source("m", "s.csv")["spec"],
                                                           "dropna": "none"}}]
    with pytest.raises(AnalysisError, match="5 points"):
        _plan(controleur, sources, etape, ["dqc"])
    etape["params"]["dqc"] = {"max_gap_length": 5}
    reponse = _plan(controleur, sources, etape, ["dqc"])
    assert reponse["resultats"]["spectre"]["dqc"]["max_gap_length"] == 5
    etape["params"]["dqc"] = {"min_segments": 3}
    with pytest.raises(AnalysisError, match="non prevue"):
        _plan(controleur, sources, etape, ["dqc"])


def test_transfert_dans_un_plan_entre_deux_sources(controleur, workspace) -> None:
    t, entree, sortie = _couple()
    _ecrire(workspace, "entree.csv", {"t": t, "f": entree})
    _ecrire(workspace, "sortie.csv", {"t": t, "g": sortie})
    reponse = _plan(
        controleur,
        [_source("excitation", "entree.csv"), _source("reponse", "sortie.csv")],
        {
            "nom_sortie": "h",
            "domaine": "transformee",
            "operation": "transfer",
            "entrees": ["excitation", "reponse"],
            "params": {
                "input_signal": "f",
                "output_signal": "g",
                "dqc": {"min_segments": 6},
            },
        },
        ["estimator", "input", "output", "dqc"],
    )
    rendu = reponse["resultats"]["h"]
    assert rendu["input"] == {"source": "excitation", "signal": "f"}
    assert rendu["output"] == {"source": "reponse", "signal": "g"}
    assert rendu["dqc"]["min_segments"] == 6
    assert rendu["estimator"] == "h1"
    # Etape 4b : la section du rapport porte la figure, pas seulement un tableau.
    document = controleur.registre.get(reponse["plan_id"]).html
    section = document.split('<section id="etape-h-transfert">', 1)[1].split("</section>")[0]
    assert "Fonction de transfert — f -&gt; g" in section
    assert "Plotly.newPlot" in section


def test_une_transformee_rend_sa_figure_dans_le_rapport_du_plan(controleur, workspace) -> None:
    t, y = _sinus(n=1000)
    _ecrire(workspace, "s.csv", {"t": t, "s": y})
    reponse = _plan(
        controleur,
        [_source("mesures", "s.csv")],
        {
            "nom_sortie": "spectre",
            "domaine": "transformee",
            "operation": "fourier",
            "entrees": ["mesures"],
            "params": {"signal": "s"},
        },
        ["peaks"],
    )
    document = controleur.registre.get(reponse["plan_id"]).html
    section = document.split('<section id="etape-spectre-transformee">', 1)[1]
    section = section.split("</section>")[0]
    assert "spectre — Transformee de fourier — s" in section
    assert "Plotly.newPlot" in section
