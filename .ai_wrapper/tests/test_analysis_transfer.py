"""Fonction de transfert : estimateurs, coherence, descripteurs.

Chaque test construit un systeme **dont la reponse est connue exactement** --
un filtre numerique dont `scipy.signal.freqz` donne la reponse de reference --
puis verifie que le module la retrouve. C'est le seul controle qui vaille : une
fonction de transfert fausse reste une courbe lisse aux pentes credibles, et
rien dans son allure ne la distingue d'une juste.
"""

from __future__ import annotations

import pytest

from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.errors import AnalysisError

pytestmark = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)

FS = 2000.0
N = 1 << 16


def _premier_ordre(f0: float = 20.0):
    """Passe-bas `1/(1 + s/omega0)` transpose en numerique par bilineaire."""
    from scipy.signal import bilinear

    w0 = 2.0 * 3.141592653589793 * f0
    return bilinear([w0], [1.0, w0], fs=FS)


def _second_ordre(f0: float = 50.0, q: float = 10.0):
    """Resonance `omega0^2 / (s^2 + (omega0/Q) s + omega0^2)`."""
    from scipy.signal import bilinear

    w0 = 2.0 * 3.141592653589793 * f0
    return bilinear([w0**2], [1.0, w0 / q, w0**2], fs=FS)


def _reference(b, a, freq):
    """Reponse exacte du filtre reellement utilise, sur la grille demandee."""
    from scipy.signal import freqz

    _, h = freqz(b, a, worN=freq, fs=FS)
    return h


def _bruit(graine: int = 20260821, n: int = N):
    import numpy as np

    return np.random.default_rng(graine).normal(size=n)


def _abscisse(n: int = N):
    import numpy as np

    return np.arange(n) / FS


def _ecart_median(freq, estime, b, a, bande) -> float:
    import numpy as np

    reference = _reference(b, a, freq)
    dans = (freq >= bande[0]) & (freq <= bande[1]) & (np.abs(reference) > 1e-6)
    return float(
        np.median(np.abs(estime[dans] - reference[dans]) / np.abs(reference[dans]))
    )


# ------------------------------------------------------------------ 1. 1er ordre


def test_premier_ordre_retrouve_exactement() -> None:
    import numpy as np
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre()
    entree = _bruit()
    sortie = lfilter(b, a, entree)

    resultat = transfer_function(_abscisse(), entree, sortie, {"window": "hann"})

    freq = np.asarray(resultat["frequency"])
    h = np.asarray(resultat["h"])
    reference = _reference(b, a, freq)
    dans = (freq >= 1.0) & (freq <= 200.0)

    ecart_module = np.abs(np.abs(h[dans]) - np.abs(reference[dans])) / np.abs(reference[dans])
    assert float(np.max(ecart_module)) < 0.05

    ecart_phase = np.degrees(
        np.abs(np.angle(h[dans] * np.conjugate(reference[dans])))
    )
    assert float(np.max(ecart_phase)) < 3.0

    resume = resultat["summary"]
    assert resume["estimator"] == "h1"
    assert resume["nearest_order"] == 1
    assert resume["high_slope_db_per_decade"] == pytest.approx(-20.0, abs=2.0)
    # La pente se mesure loin de Nyquist : au-dela de fs/5, c'est la chaine
    # d'acquisition qu'on lirait, pas le systeme.
    assert resume["slope_band_hz"][1] <= FS / 5.0 + 1e-9


def test_le_motif_du_choix_est_ecrit() -> None:
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre()
    entree = _bruit()
    resultat = transfer_function(_abscisse(), entree, lfilter(b, a, entree), {})
    motif = resultat["summary"]["estimator_reason"]
    assert "segments" in motif and "sortie" in motif


def test_le_gain_statique_est_rendu() -> None:
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre()
    entree = _bruit()
    resultat = transfer_function(_abscisse(), entree, lfilter(b, a, entree), {})
    # Le passe-bas a un gain unitaire en continu.
    assert resultat["summary"]["static_gain"] == pytest.approx(1.0, rel=0.05)


# -------------------------------------------------------------------- 2. resonance


def test_resonance_f0_et_facteur_de_qualite() -> None:
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _second_ordre(f0=50.0, q=10.0)
    entree = _bruit()
    resultat = transfer_function(_abscisse(), entree, lfilter(b, a, entree), {})

    resume = resultat["summary"]
    assert resume["resonant"] is True
    assert resume["f0_hz"] == pytest.approx(50.0, rel=0.01)
    assert resume["q_factor"] == pytest.approx(10.0, rel=0.10)
    assert resume["phase_at_f0_deg"] == pytest.approx(-90.0, abs=15.0)


def test_un_premier_ordre_n_est_pas_declare_resonant() -> None:
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre()
    entree = _bruit()
    resultat = transfer_function(_abscisse(), entree, lfilter(b, a, entree), {})
    assert resultat["summary"]["resonant"] is False


# --------------------------------------------------------------- 3. bruit sortie


def test_h1_bat_la_division_directe_quand_le_bruit_est_sur_la_sortie() -> None:
    """Assertion chiffree : H1 doit faire strictement mieux, pas « generalement mieux »."""
    import numpy as np
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre()
    entree = _bruit()
    propre = lfilter(b, a, entree)
    sortie = propre + 0.2 * float(np.std(propre)) * _bruit(graine=7)

    par_h1 = transfer_function(_abscisse(), entree, sortie, {}, estimator="h1")
    par_direct = transfer_function(_abscisse(), entree, sortie, {}, estimator="direct")

    bande = (5.0, 300.0)
    ecart_h1 = _ecart_median(np.asarray(par_h1["frequency"]), np.asarray(par_h1["h"]), b, a, bande)
    ecart_direct = _ecart_median(
        np.asarray(par_direct["frequency"]), np.asarray(par_direct["h"]), b, a, bande
    )
    assert ecart_h1 < ecart_direct


# --------------------------------------------------------------- 4. bruit entree


def test_h2_bat_h1_quand_le_bruit_est_sur_l_entree() -> None:
    import numpy as np
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre()
    vraie_entree = _bruit()
    sortie = lfilter(b, a, vraie_entree)
    mesuree = vraie_entree + 0.3 * float(np.std(vraie_entree)) * _bruit(graine=11)

    par_h1 = transfer_function(_abscisse(), mesuree, sortie, {}, estimator="h1")
    par_h2 = transfer_function(_abscisse(), mesuree, sortie, {}, estimator="h2")

    bande = (5.0, 300.0)
    ecart_h1 = _ecart_median(np.asarray(par_h1["frequency"]), np.asarray(par_h1["h"]), b, a, bande)
    ecart_h2 = _ecart_median(np.asarray(par_h2["frequency"]), np.asarray(par_h2["h"]), b, a, bande)
    assert ecart_h2 < ecart_h1


def test_noise_on_input_choisit_h2() -> None:
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre()
    entree = _bruit()
    resultat = transfer_function(
        _abscisse(), entree, lfilter(b, a, entree), {"noise_on": "input"}
    )
    assert resultat["summary"]["estimator"] == "h2"
    assert "entree" in resultat["summary"]["estimator_reason"]


def test_noise_on_both_choisit_hv() -> None:
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre()
    entree = _bruit()
    resultat = transfer_function(
        _abscisse(), entree, lfilter(b, a, entree), {"noise_on": "both"}
    )
    assert resultat["summary"]["estimator"] == "hv"


def test_hv_retrouve_aussi_le_systeme_sans_bruit() -> None:
    """Controle de conjugaison : avec Hv mal ecrit, on obtient `conj(H)`."""
    import numpy as np
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre()
    entree = _bruit()
    resultat = transfer_function(
        _abscisse(), entree, lfilter(b, a, entree), {}, estimator="hv"
    )
    freq = np.asarray(resultat["frequency"])
    h = np.asarray(resultat["h"])
    reference = _reference(b, a, freq)
    dans = (freq >= 5.0) & (freq <= 200.0)
    ecart = np.degrees(np.angle(h[dans] * np.conjugate(reference[dans])))
    assert abs(float(np.median(ecart))) < 3.0
    # Une phase globalement positive signalerait la conjugaison inversee : un
    # passe-bas retarde toujours.
    assert float(np.median(np.angle(h[dans]))) < 0.0


# ------------------------------------------------------------ 5. trou spectral


def test_trou_spectral_masque_et_retrecit_la_bande() -> None:
    """La ou l'entree n'excite rien, `G/F` ne mesure que du bruit."""
    import numpy as np
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre()
    entree = _bruit()
    spectre = np.fft.rfft(entree)
    freq_source = np.fft.rfftfreq(entree.size, 1.0 / FS)
    spectre[(freq_source > 100.0) & (freq_source < 200.0)] = 0.0
    entree = np.fft.irfft(spectre, n=entree.size)
    sortie = lfilter(b, a, entree)

    resultat = transfer_function(_abscisse(), entree, sortie, {})

    freq = np.asarray(resultat["frequency"])
    utilisable = np.asarray(resultat["usable"], dtype=bool)
    creux = (freq > 110.0) & (freq < 190.0)
    assert not np.any(utilisable[creux])
    assert resultat["summary"]["usable_share"] < 1.0

    # Aucune valeur aberrante ne doit sortir du resume.
    for cle, valeur in resultat["summary"].items():
        if isinstance(valeur, float):
            assert np.isfinite(valeur), cle


# ------------------------------------------------------- 6. signaux incompatibles


def test_pas_differents_refuses_en_nommant_le_signal() -> None:
    import numpy as np

    from aiw.analysis.transfer import check_compatible

    lent = np.arange(1000) / 500.0
    rapide = np.arange(1000) / 1000.0
    with pytest.raises(AnalysisError) as exc:
        check_compatible(lent, rapide, "entree", "sortie")
    assert "entree" in exc.value.message and "sortie" in exc.value.message
    assert "Reechantillonne 'entree'" in (exc.value.hint or "")


def test_longueurs_differentes_refusees() -> None:
    import numpy as np

    from aiw.analysis.transfer import check_compatible

    court = np.arange(500) / 1000.0
    long_ = np.arange(900) / 1000.0
    with pytest.raises(AnalysisError) as exc:
        check_compatible(court, long_, "avant", "apres")
    assert "nombre de points" in exc.value.message
    assert "Tronque 'apres'" in (exc.value.hint or "")


def test_pas_identiques_acceptes() -> None:
    import numpy as np

    from aiw.analysis.transfer import check_compatible

    a = np.arange(100) / 1000.0
    check_compatible(a, a.copy(), "a", "b")


# ------------------------------------------------------ 7. enregistrement court


def test_enregistrement_court_bascule_sur_direct() -> None:
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre()
    # 100 points : `nperseg` retombe a son plancher de 64, ce qui ne laisse que
    # deux segments -- moins que les quatre exiges pour moyenner.
    n = 100
    entree = _bruit(n=n)
    sortie = lfilter(b, a, entree)

    resultat = transfer_function(_abscisse(n), entree, sortie, {})
    resume = resultat["summary"]
    assert resume["estimator"] == "direct"
    assert resume["segments"] < 4
    assert resume["coherence_mean"] is None
    assert any("direct" in avertissement for avertissement in resultat["warnings"])
    assert any("coherence" in avertissement for avertissement in resultat["warnings"])


def test_estimateur_impose_impossible_est_refuse() -> None:
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre()
    entree = _bruit(n=100)
    with pytest.raises(AnalysisError) as exc:
        transfer_function(_abscisse(100), entree, lfilter(b, a, entree), {}, estimator="h1")
    assert "segments" in exc.value.message
    assert "nperseg" in (exc.value.hint or "")


def test_nperseg_par_defaut() -> None:
    from aiw.analysis.transfer import default_nperseg

    assert default_nperseg(65536) == 4096
    assert default_nperseg(4096) == 512
    assert default_nperseg(100) == 64


# ---------------------------------------------------------------- ajustement


def test_ajustement_d_ordre_1() -> None:
    from scipy.signal import lfilter

    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre(f0=20.0)
    entree = _bruit()
    resultat = transfer_function(
        _abscisse(), entree, lfilter(b, a, entree), {"fit_order": 1}
    )
    ajustement = resultat["summary"]["fit"]
    assert ajustement["parameters"]["f0_hz"] == pytest.approx(20.0, rel=0.15)
    assert ajustement["rms_error"] < 0.2


def test_ajustement_d_ordre_refuse_au_dela_de_deux() -> None:
    import numpy as np

    from aiw.analysis.transfer import fit_integer_order

    freq = np.linspace(1.0, 100.0, 64)
    with pytest.raises(AnalysisError, match="ordres 1 et 2"):
        fit_integer_order(freq, np.ones_like(freq, dtype="complex128"), 3)


# ------------------------------------------------------------------ 8. figure


def test_la_figure_a_trois_lignes_et_des_degres() -> None:
    from scipy.signal import lfilter

    from aiw.analysis.figures import transfer_figure
    from aiw.analysis.transfer import transfer_function

    b, a = _second_ordre()
    entree = _bruit()
    resultat = transfer_function(_abscisse(), entree, lfilter(b, a, entree), {})
    figure = transfer_figure(
        resultat, label="essai", input_name="excitation", output_name="reponse"
    )

    assert figure.layout.xaxis3 is not None  # trois sous-graphes
    etiquettes = [
        texte
        for axe in ("yaxis", "yaxis2")
        for texte in (getattr(figure.layout, axe).ticktext or ())
    ]
    assert any("°" in texte for texte in etiquettes)
    noms = [trace.name for trace in figure.data]
    assert "|H|" in noms
    assert any("coherence" in (nom or "") for nom in noms)


def test_la_figure_annote_les_zones_hors_coherence() -> None:
    import numpy as np
    from scipy.signal import lfilter

    from aiw.analysis.figures import transfer_figure
    from aiw.analysis.transfer import transfer_function

    b, a = _premier_ordre()
    entree = _bruit()
    spectre = np.fft.rfft(entree)
    freq_source = np.fft.rfftfreq(entree.size, 1.0 / FS)
    spectre[(freq_source > 300.0) & (freq_source < 500.0)] = 0.0
    entree = np.fft.irfft(spectre, n=entree.size)

    resultat = transfer_function(_abscisse(), entree, lfilter(b, a, entree), {})
    figure = transfer_figure(resultat, label="", input_name="e", output_name="s")
    textes = " ".join(a.text or "" for a in figure.layout.annotations)
    assert "coherence insuffisante" in textes


# Le passage par l'ancien controleur (`analysis_transfer_function`) a ete
# retire avec l'outil : le transfert entre deux sources, la colonne absente et
# la reponse bornee sont verifies sur le plan, dans
# `test_analysis_transforms_refonte.py`.
