"""Transformees : Fourier, Laplace, Abel, et la convention de trace.

Chaque test numerique confronte le calcul a un resultat **analytique** ou a un
second chemin de calcul independant. C'est la seule facon de savoir qu'une
transformee est juste : une courbe d'allure plausible ne prouve rien, et c'est
precisement le genre d'erreur que personne ne rattrape en aval.
"""

from __future__ import annotations

import pytest

from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.errors import AnalysisError

pytestmark = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)


# ------------------------------------------------------------------ 1. Fourier


def test_un_sinus_se_lit_a_son_amplitude() -> None:
    """Fenetre de Hann + correction de gain coherent : un sinus d'amplitude 2 lit 2.

    Sans la correction, le meme spectre afficherait 1,0 -- faux de 6 dB, et rien
    dans son allure ne le montrerait.
    """
    import numpy as np

    from aiw.analysis.transforms import transform

    fs, n, f0, amplitude = 1000.0, 4000, 50.0, 2.0
    t = np.arange(n) / fs
    y = amplitude * np.sin(2 * np.pi * f0 * t)

    _, resultat = transform(
        t, y, "fourier", {"window": "hann", "pad_to_pow2": False, "scaling": "amplitude"}
    )

    pic = resultat["summary"]["peaks"][0]
    df = resultat["summary"]["df"]
    assert abs(pic["frequency"] - f0) <= df
    assert pic["amplitude"] == pytest.approx(amplitude, rel=0.01)


def test_parseval_sans_fenetre() -> None:
    """Controle interne : l'identite est exacte, un ecart signale un bug de calcul."""
    import numpy as np

    from aiw.analysis.transforms import transform

    rng = np.random.default_rng(20260821)
    t = np.arange(2048) / 500.0
    y = rng.normal(size=t.size)

    _, resultat = transform(t, y, "fourier", {"window": "rect", "pad_to_pow2": False})
    assert resultat["summary"]["parseval_gap"] < 1e-10


def test_le_zero_padding_est_annonce() -> None:
    """Il affine le trace sans ajouter de resolution : le dire ou personne ne le saura."""
    import numpy as np

    from aiw.analysis.transforms import transform

    t = np.arange(1000) / 100.0
    prep, resultat = transform(t, np.sin(t), "fourier", {"pad_to_pow2": True})
    assert prep.n_fft == 1024
    assert any("padding" in a.lower() for a in resultat["warnings"])


# ------------------------------------------------------------------ 2. Laplace


def _exponentielle(taux: float = 3.0, duree: float = 10.0, dt: float = 1e-3):
    import numpy as np

    t = np.arange(0.0, duree, dt)
    return t, np.exp(-taux * t)


def test_laplace_retrouve_la_transformee_analytique() -> None:
    """`f(t) = e^{-3t}` a pour transformee `1/(s+3)`, connue exactement."""
    import numpy as np

    from aiw.analysis.transforms import transform

    t, y = _exponentielle()
    _, resultat = transform(
        t,
        y,
        "laplace",
        {
            "window": "rect",
            "detrend": "none",
            "pad_to_pow2": False,
            "sigma": [0.0, 1.0, 3.0],
            "omega_max": 50.0,
        },
    )

    omega = np.asarray(resultat["omega"])
    for indice, sigma in enumerate(resultat["sigma"]):
        s = sigma + 1j * omega
        attendu = 1.0 / (s + 3.0)
        obtenu = resultat["spectrum"][indice]
        ecart = np.abs(obtenu - attendu) / np.abs(attendu)
        assert float(np.max(ecart[1:-1])) < 1e-3


def test_damped_fft_et_quadrature_concordent() -> None:
    """Deux chemins qui n'ont en commun que la definition de la transformee."""
    import numpy as np

    from aiw.analysis.transforms import transform

    t, y = _exponentielle(duree=2.0, dt=2e-3)
    commun = {
        "window": "rect",
        "detrend": "none",
        "pad_to_pow2": False,
        "sigma": [0.0, 2.0],
        "omega_max": 30.0,
    }
    _, par_fft = transform(t, y, "laplace", {**commun, "method": "damped_fft"})
    _, par_quadrature = transform(t, y, "laplace", {**commun, "method": "quadrature"})

    echelle = float(np.max(np.abs(par_fft["spectrum"])))
    ecart = float(np.max(np.abs(par_fft["spectrum"] - par_quadrature["spectrum"]))) / echelle
    assert ecart < 1e-6


def test_sigma_zero_est_la_transformee_de_fourier() -> None:
    import numpy as np

    from aiw.analysis.transforms import transform

    t, y = _exponentielle(duree=2.0, dt=2e-3)
    _, resultat = transform(
        t,
        y,
        "laplace",
        {"window": "rect", "detrend": "none", "pad_to_pow2": False, "sigma": [0.0, 1.0]},
    )
    assert resultat["summary"]["fourier_sigma0_gap"] < 1e-12
    assert np.isfinite(resultat["summary"]["convergence_abscissa"])


def test_sigma_negatif_refuse_par_defaut() -> None:
    """La troncature s'y trouve amplifiee : le resultat peut etre faux sans le montrer."""
    from aiw.analysis.transforms import transform

    t, y = _exponentielle(duree=1.0, dt=1e-2)
    with pytest.raises(AnalysisError) as exc:
        transform(t, y, "laplace", {"sigma": [-1.0], "window": "rect", "detrend": "none"})
    assert "allow_negative_sigma" in (exc.value.hint or "")


def test_sigma_negatif_autorise_porte_un_avertissement() -> None:
    from aiw.analysis.transforms import transform

    t, y = _exponentielle(duree=1.0, dt=1e-2)
    _, resultat = transform(
        t,
        y,
        "laplace",
        {
            "sigma": [-1.0],
            "allow_negative_sigma": True,
            "window": "rect",
            "detrend": "none",
        },
    )
    assert any("SIGMA NEGATIF" in a for a in resultat["warnings"])


# -------------------------------------------------------------------- 3. Prony


def test_prony_retrouve_les_poles() -> None:
    """Somme de deux modes amortis : les poles sont connus par construction."""
    import numpy as np

    from aiw.analysis.transforms import transform

    dt = 2e-3
    t = np.arange(0.0, 4.0, dt)
    y = 3.0 * np.exp(-2.0 * t) * np.cos(5.0 * t) + np.exp(-0.5 * t)

    _, resultat = transform(
        t, y, "laplace", {"method": "prony", "p": 6, "window": "rect", "detrend": "none"}
    )

    poles = np.array([p["re"] + 1j * p["im"] for p in resultat["poles"]])
    for attendu in (-2.0 + 5.0j, -2.0 - 5.0j, -0.5 + 0.0j):
        assert float(np.min(np.abs(poles - attendu))) < 0.01 * abs(attendu)
    assert resultat["summary"]["reconstruction_error"] < 1e-4
    assert resultat["summary"]["experimental"] is True


# --------------------------------------------------------------------- 4-6. Abel


def _gaussienne(a: float = 1.0, n: int = 200, rmax: float = 5.0):
    import numpy as np

    r = np.linspace(0.0, rmax, n)
    return r, np.exp(-((r / a) ** 2))


def test_abel_direct_retrouve_la_projection_analytique() -> None:
    """La projection d'une gaussienne vaut `a.sqrt(pi).e^{-y^2/a^2}`, exactement."""
    import numpy as np

    from aiw.analysis.transforms import transform

    a = 1.0
    r, f = _gaussienne(a)
    _, resultat = transform(r, f, "abel", {"direction": "forward", "method": "quadrature"})

    attendu = a * np.sqrt(np.pi) * np.exp(-((r / a) ** 2))
    obtenu = np.asarray(resultat["values"])
    utile = slice(0, r.size - 2)
    ecart = np.abs(obtenu[utile] - attendu[utile]) / np.max(attendu)
    assert float(np.max(ecart)) < 0.01


def test_l_operateur_de_dasch_est_fini() -> None:
    """La formule generale diverge en `D[0, 1]` : le cas particulier doit tenir.

    Sans lui, la premiere ligne de l'operateur part a l'infini et le profil
    reconstruit derive pres du centre -- la ou une symetrie de revolution est
    justement la plus sensible.
    """
    import numpy as np

    from aiw.analysis.transforms import _dasch_three_point

    for n in (4, 17, 64):
        operateur = _dasch_three_point(n)
        assert np.all(np.isfinite(operateur))
        assert operateur.shape == (n, n)
    # L'operateur est causal : une projection au rayon j ne renseigne que les
    # rayons superieurs ou egaux, a un point pres (la sous-diagonale de Dasch).
    operateur = _dasch_three_point(16)
    assert np.all(operateur[np.tril_indices(16, k=-2)] == 0.0)


def test_dasch_ne_depend_que_de_la_taille() -> None:
    """La matrice est mise en cache : deux appels doivent rendre le meme objet."""
    from aiw.analysis.transforms import _dasch_three_point

    assert _dasch_three_point(16) is _dasch_three_point(16)


def test_abel_inverse_retrouve_le_profil() -> None:
    """`dasch3` applique a la projection analytique doit rendre la gaussienne."""
    import numpy as np

    from aiw.analysis.transforms import transform

    a = 1.0
    r, f = _gaussienne(a)
    projection = a * np.sqrt(np.pi) * np.exp(-((r / a) ** 2))

    _, resultat = transform(r, projection, "abel", {"direction": "inverse", "method": "dasch3"})
    obtenu = np.asarray(resultat["values"])
    utile = slice(0, r.size - 2)
    ecart = np.abs(obtenu[utile] - f[utile]) / np.max(f)
    assert float(np.max(ecart)) < 0.02


def test_abel_aller_retour() -> None:
    import numpy as np

    from aiw.analysis.transforms import transform

    r, f = _gaussienne()
    _, direct = transform(r, f, "abel", {"direction": "forward", "method": "quadrature"})
    _, retour = transform(
        r, np.asarray(direct["values"]), "abel", {"direction": "inverse", "method": "dasch3"}
    )
    obtenu = np.asarray(retour["values"])
    utile = slice(0, r.size - 2)
    ecart = np.abs(obtenu[utile] - f[utile]) / np.max(f)
    assert float(np.max(ecart)) < 0.01


def test_controle_croise_hankel() -> None:
    """`F{A{f}} = H0{f}` : deux chemins de calcul sans rien de commun.

    L'ecart residuel n'est pas nul, et il ne peut pas l'etre : la projection
    directe suppose `f` affine sur chaque intervalle, ce qui coute une erreur en
    `O(dr^2)`. Plutot que de fixer un seuil arbitraire, on verifie **l'ordre de
    convergence** -- un ecart de quadrature est divise par quatre quand on
    double la resolution, un ecart de formule ne bouge pas. C'est cette
    distinction qui dit si les deux chemins calculent bien la meme chose.
    """
    from aiw.analysis.transforms import transform

    ecarts = {}
    for n in (128, 256, 512):
        r, f = _gaussienne(n=n, rmax=6.0)
        _, resultat = transform(r, f, "abel", {"direction": "forward", "method": "quadrature"})
        ecarts[n] = resultat["summary"]["hankel_check"]

    assert ecarts[512] < 1e-4
    assert 3.0 < ecarts[128] / ecarts[256] < 5.0
    assert 3.0 < ecarts[256] / ecarts[512] < 5.0


def test_abel_par_hankel_donne_la_meme_projection() -> None:
    import numpy as np

    from aiw.analysis.transforms import transform

    a = 1.0
    r, f = _gaussienne(a, n=256, rmax=6.0)
    _, par_hankel = transform(r, f, "abel", {"direction": "forward", "method": "hankel"})

    attendu = a * np.sqrt(np.pi) * np.exp(-((r / a) ** 2))
    obtenu = np.asarray(par_hankel["values"])
    utile = slice(0, r.size // 2)
    ecart = np.abs(obtenu[utile] - attendu[utile]) / np.max(attendu)
    assert float(np.max(ecart)) < 0.02


def test_le_resultat_d_abel_est_reel() -> None:
    from aiw.analysis.transforms import transform

    r, f = _gaussienne()
    _, resultat = transform(r, f, "abel", {"direction": "forward"})
    assert resultat["complex"] is False
    assert "phase" not in resultat


# --------------------------------------------------------------------- 7. refus


def test_abel_exige_une_direction() -> None:
    """Les deux sens donnent une courbe plausible ; un seul repond a la question."""
    from aiw.analysis.transforms import transform

    r, f = _gaussienne()
    with pytest.raises(AnalysisError, match="direction"):
        transform(r, f, "abel", {})


def test_abel_refuse_un_rayon_negatif() -> None:
    import numpy as np

    from aiw.analysis.transforms import transform

    r = np.linspace(-2.0, 2.0, 100)
    with pytest.raises(AnalysisError) as exc:
        transform(r, np.exp(-(r**2)), "abel", {"direction": "forward"})
    assert "revolution" in exc.value.message
    assert "filtre" in (exc.value.hint or "")


def test_abel_refuse_un_pas_irregulier() -> None:
    import numpy as np

    from aiw.analysis.transforms import transform

    r = np.concatenate([np.linspace(0.0, 1.0, 50), np.linspace(1.2, 4.0, 30)])
    with pytest.raises(AnalysisError) as exc:
        transform(r, np.exp(-(r**2)), "abel", {"direction": "forward"})
    assert "reguli" in exc.value.message


def test_fourier_refuse_un_trou_long() -> None:
    import numpy as np

    from aiw.analysis.transforms import transform

    t = np.arange(1000) / 100.0
    y = np.sin(t)
    y[300:320] = np.nan
    with pytest.raises(AnalysisError) as exc:
        transform(t, y, "fourier", {})
    assert "20 points" in exc.value.message
    assert "segments continus" in (exc.value.hint or "")


def test_fourier_repare_un_trou_isole() -> None:
    import numpy as np

    from aiw.analysis.transforms import transform

    t = np.arange(1000) / 100.0
    y = np.sin(t)
    y[500] = np.nan
    _, resultat = transform(t, y, "fourier", {})
    assert any("interpol" in a for a in resultat["warnings"])


def test_abscisse_non_croissante_refusee() -> None:
    import numpy as np

    from aiw.analysis.transforms import transform

    t = np.array([0.0, 0.1, 0.05, 0.2, 0.3])
    with pytest.raises(AnalysisError, match="croissante"):
        transform(t, np.zeros_like(t), "fourier", {})


def test_reechantillonnage_annonce() -> None:
    import numpy as np

    from aiw.analysis.transforms import transform

    t = np.concatenate([np.arange(0, 5, 0.01), np.arange(5, 10, 0.02)])
    _, resultat = transform(t, np.sin(t), "fourier", {})
    assert any("reechantillonn" in a for a in resultat["warnings"])


# ---------------------------------------------- 8. convention de trace et figures


def test_les_graduations_de_phase_sont_en_degres() -> None:
    """Sans cela l'axe mentirait : la coordonnee tracee n'est pas la phase."""
    import numpy as np

    from aiw.analysis.figures import complex_axis

    omega = np.linspace(0.1, 100.0, 256)
    amplitude = 1.0 / np.sqrt(1.0 + omega**2)
    phase = -np.arctan(omega)

    axe, depliees = complex_axis([amplitude], [phase], scale="db")

    assert any("°" in texte for texte in axe.ticktext)
    assert any("dB" in texte for texte in axe.ticktext)
    # L'amplitude occupe la moitie haute, la phase la moitie basse.
    assert float(np.max(axe.amplitude_y(amplitude))) <= axe.a_disp_max + 1e-9
    assert float(np.max(axe.phase_y(depliees[0]))) <= 1e-9
    assert float(np.min(axe.phase_y(depliees[0]))) >= -axe.a_disp_max - 1e-9


def test_la_phase_nulle_a_un_repere_juste() -> None:
    import numpy as np

    from aiw.analysis.figures import complex_axis

    phase = np.linspace(-np.pi / 2, np.pi / 2, 64)
    axe, _ = complex_axis([np.ones_like(phase)], [phase], scale="lin")
    # phi = 0 est au milieu de l'intervalle : le repere doit tomber a mi-hauteur.
    assert axe.zero_phase_y == pytest.approx(-axe.a_disp_max / 2, rel=1e-6)


def test_echelle_choisie_selon_la_dynamique() -> None:
    import numpy as np

    from aiw.analysis.figures import complex_axis

    plate = np.array([1.0, 0.9, 1.1])
    etendue = np.array([1.0, 1e-4, 1e-2])
    assert complex_axis([plate], [np.zeros(3)])[0].scale == "lin"
    assert complex_axis([etendue], [np.zeros(3)])[0].scale == "db"


def test_la_figure_porte_le_signal_le_transforme_et_la_fenetre() -> None:
    """Voir la fenetre est le seul moyen de comprendre les bords du spectre."""
    import numpy as np

    from aiw.analysis.figures import transform_figure
    from aiw.analysis.transforms import transform

    t = np.arange(512) / 200.0
    prep, resultat = transform(t, np.sin(2 * np.pi * 10 * t), "fourier", {"window": "hann"})
    figure = transform_figure(
        prep,
        resultat,
        label="essai",
        signal_name="tension",
        abscissa_name="temps",
        signal_unit="V",
        abscissa_unit="s",
    )
    noms = [trace.name for trace in figure.data]
    assert "signal mesure" in noms
    assert any("transforme" in nom for nom in noms)
    assert any("fenetre hann" in nom for nom in noms)


def test_laplace_multi_sigma_ajoute_la_carte() -> None:
    import numpy as np

    from aiw.analysis.figures import transform_figure
    from aiw.analysis.transforms import transform

    t, y = _exponentielle(duree=1.0, dt=1e-2)
    prep, resultat = transform(
        t,
        y,
        "laplace",
        {"sigma": [0.0, 1.0, 2.0], "window": "rect", "detrend": "none"},
    )
    figure = transform_figure(
        prep, resultat, label="", signal_name="s", abscissa_name="t"
    )
    assert any(trace.type == "heatmap" for trace in figure.data)
    assert np.asarray(resultat["spectrum"]).shape[0] == 3


# Le passage par l'ancien controleur (`analysis_transform`) a ete retire avec
# l'outil : l'abscisse deduite du role, la colonne absente qui liste les
# colonnes et la reponse bornee sont verifiees sur le plan, dans
# `test_analysis_transforms_refonte.py`.
