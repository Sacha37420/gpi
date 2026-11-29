"""Fonction de transfert entre deux signaux mesures.

Deux signaux, une entree `f` et une sortie `g` sur la meme abscisse. On cherche
`H` tel que `G(omega) = H(omega) . F(omega)`, donc `H = G / F`.

**La division brute est fausse des qu'il y a du bruit ou que `|F|` s'annule**,
et son resultat reste d'allure parfaitement plausible : une courbe lisse, des
pentes credibles, et des valeurs qui n'ont aucun rapport avec le systeme. Ce
module ne livre donc jamais un `H` sans de quoi juger sa fiabilite :

* un **estimateur** choisi selon l'endroit ou se trouve le bruit -- `H1` quand
  il est sur la sortie, `H2` quand il est sur l'entree, `Hv` quand il est des
  deux cotes -- et le motif du choix, ecrit dans le resultat ;
* la **coherence** `gamma^2`, calculee des qu'il y a des segments. Les bandes ou
  elle passe sous le seuil sont grisees sur les graphiques et **exclues de tout
  usage aval** : un descripteur extrait d'une bande incoherente est un nombre
  invente ;
* pour l'estimateur direct, une **regularisation** de Tikhonov et le compte des
  points masques, parce que diviser par un `|F|` a -80 dB produit des pics de
  gain qui n'existent pas.

Les descripteurs renvoyes (gain statique, `f0`, `Q`, pente, retard de groupe)
ne sont pas decoratifs : ce sont exactement les variables explicatives que
l'orchestration injecte ensuite dans une regression.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from ..errors import AnalysisError
from .transforms import LaplaceTransformation, SeuilsSignal, prepare_signal, round_finite

ESTIMATORS: tuple[str, ...] = ("auto", "direct", "h1", "h2", "hv")
NOISE_SIDES: tuple[str, ...] = ("output", "input", "both")
TRANSFER_KINDS: tuple[str, ...] = ("fourier", "laplace")

#: Nombre de segments Welch en dessous duquel la moyenne n'a plus de sens et
#: l'estimateur direct devient le seul choix possible.
MIN_SEGMENTS = 4

#: Ecart relatif tolere entre les pas de deux jeux differents.
DT_TOLERANCE = 1e-9

#: Facteur au-dela duquel un maximum de `|H|` est appele resonance plutot que
#: simple plateau.
RESONANCE_FACTOR = 1.05


def _refuser(message: str, hint: str | None = None) -> AnalysisError:
    return AnalysisError(message, hint=hint)


@dataclass(frozen=True)
class SeuilsTransfert:
    """La DQC de la fonction de transfert -- propre a cette operation, pas une
    extension de plus des transformees (to_do §3.2).

    `min_segments` et `dt_tolerance` etaient des constantes de module ; ils
    deviennent declarables, valeur calibree en defaut. `signal` porte la DQC
    commune du pretraitement (trous, regularite), appliquee aux deux signaux.
    La coherence minimale et la regularisation etaient deja des options.
    """

    min_segments: int = MIN_SEGMENTS
    dt_tolerance: float = DT_TOLERANCE
    signal: SeuilsSignal = field(default_factory=SeuilsSignal)

    CLES: ClassVar[tuple[str, ...]] = ("min_segments", "dt_tolerance", *SeuilsSignal.CLES)

    def __post_init__(self) -> None:
        if int(self.min_segments) < 2:
            raise _refuser(f"`min_segments` doit valoir au moins 2, recu {self.min_segments!r}.")
        if not 0.0 < float(self.dt_tolerance) < 1.0:
            raise _refuser(f"`dt_tolerance` doit etre dans ]0, 1[, recu {self.dt_tolerance!r}.")

    @classmethod
    def depuis_params(cls, brut: dict[str, Any] | None) -> SeuilsTransfert:
        brut = dict(brut or {})
        try:
            return cls(
                min_segments=int(brut.get("min_segments", MIN_SEGMENTS)),
                dt_tolerance=float(brut.get("dt_tolerance", DT_TOLERANCE)),
                signal=SeuilsSignal.depuis_params(
                    {k: v for k, v in brut.items() if k in SeuilsSignal.CLES}
                ),
            )
        except (TypeError, ValueError):
            raise _refuser("`dqc` : les seuils doivent etre des nombres.") from None

    def to_dict(self) -> dict[str, Any]:
        return {
            "min_segments": self.min_segments,
            "dt_tolerance": self.dt_tolerance,
            **self.signal.to_dict(),
        }


# ---------------------------------------------------------------- segmentation


def default_nperseg(n: int) -> int:
    """`min(N//8, 4096)`, ramene a la puissance de 2 inferieure, au moins 64.

    Huit segments au minimum : moyenner sur moins ne reduit pas la variance de
    l'estimation, et la coherence calculee sur deux segments vaut 1 partout,
    ce qui donne une confiance totale en un resultat qui n'en merite aucune.
    """
    brut = min(n // 8, 4096)
    if brut < 64:
        return 64
    puissance = 1
    while puissance * 2 <= brut:
        puissance *= 2
    return puissance


def segment_count(n: int, nperseg: int, noverlap: int) -> int:
    pas = max(nperseg - noverlap, 1)
    return max((n - noverlap) // pas, 0)


# ------------------------------------------------------------------ estimateurs


def _spectres(
    entree: Any, sortie: Any, fs: float, nperseg: int, noverlap: int, fenetre: str
) -> dict[str, Any]:
    """Auto- et interspectres par la methode de Welch, memes reglages des deux cotes.

    Utiliser des fenetres ou des segmentations differentes pour `f` et `g`
    rendrait leur rapport denue de sens : c'est le meme decoupage qui doit
    porter les deux.
    """
    from scipy.signal import csd, welch

    commun = {
        "fs": fs,
        "window": _scipy_window(fenetre),
        "nperseg": nperseg,
        "noverlap": noverlap,
        "detrend": "constant",
    }
    freq, s_ff = welch(entree, **commun)
    _, s_gg = welch(sortie, **commun)
    _, p_fg = csd(entree, sortie, **commun)
    return {"frequency": freq, "s_ff": s_ff, "s_gg": s_gg, "p_fg": p_fg}


def _scipy_window(nom: str) -> Any:
    return "boxcar" if nom == "rect" else nom


def _coherence(spectres: dict[str, Any]) -> Any:
    import numpy as np

    denominateur = spectres["s_ff"] * spectres["s_gg"]
    with np.errstate(divide="ignore", invalid="ignore"):
        gamma = np.abs(spectres["p_fg"]) ** 2 / denominateur
    return np.clip(np.nan_to_num(gamma, nan=0.0), 0.0, 1.0)


def _appliquer_estimateur(nom: str, spectres: dict[str, Any]) -> Any:
    """`H` selon l'estimateur demande.

    Les trois formules se verifient sur le cas sans bruit `G = H.F` : chacune
    doit y rendre exactement `H`. C'est ce controle qui fixe les conjugaisons,
    que la convention de `scipy.signal.csd` (`P_fg = conj(F).G`) rend faciles a
    inverser sans s'en apercevoir.
    """
    import numpy as np

    s_ff, s_gg, p_fg = spectres["s_ff"], spectres["s_gg"], spectres["p_fg"]
    with np.errstate(divide="ignore", invalid="ignore"):
        if nom == "h1":
            # H1 = P_fg / S_ff = conj(F).G / |F|^2 = G/F
            resultat = p_fg / s_ff
        elif nom == "h2":
            # H2 = S_gg / P_gf = |G|^2 / (conj(G).F) = G/F
            resultat = s_gg / np.conjugate(p_fg)
        else:
            # Hv : vecteur propre principal de la matrice spectrale 2x2.
            # Le denominateur est `conj(P_fg)` et non `P_fg` : avec ce dernier
            # le cas sans bruit rendrait `conj(H)` au lieu de `H`.
            ecart = s_gg - s_ff
            racine = np.sqrt(ecart**2 + 4.0 * np.abs(p_fg) ** 2)
            resultat = (ecart + racine) / (2.0 * np.conjugate(p_fg))
    return np.nan_to_num(resultat, nan=0.0, posinf=0.0, neginf=0.0)


def _choisir_estimateur(
    demande: str, segments: int, noise_on: str, min_segments: int = MIN_SEGMENTS
) -> tuple[str, str]:
    """Estimateur retenu et motif, tous deux ecrits dans le resultat -- rendus
    ensemble, pour qu'aucun chemin n'obtienne l'un sans l'autre."""
    if demande != "auto":
        return demande, f"estimateur impose par l'appel ({demande})."

    if segments < min_segments:
        return (
            "direct",
            f"seulement {segments} segment(s) disponible(s), moins que les "
            f"{min_segments} necessaires pour moyenner : l'estimateur direct est le "
            "seul choix possible, et sa fiabilite est degradee.",
        )
    if noise_on == "input":
        return (
            "h2",
            "bruit annonce sur l'entree : H2 = S_gg/P_gf a le biais minimal dans ce cas.",
        )
    if noise_on == "both":
        return (
            "hv",
            "bruit annonce des deux cotes : Hv (moindres carres totaux) est le compromis.",
        )
    return (
        "h1",
        f"{segments} segments disponibles et bruit suppose sur la sortie : "
        "H1 = P_fg/S_ff a le biais minimal, c'est le cas ordinaire.",
    )


def _direct(spectre_f: Any, spectre_g: Any, regularisation: float) -> tuple[Any, Any, int]:
    """Division regularisee, avec masquage des points ou l'entree n'excite rien.

    Deux protections qui se cumulent : Tikhonov borne le gain la ou `|F|` est
    petit, et le masque retire les points ou il est si petit que le rapport ne
    mesure plus que du bruit. Sans elles, un `|F|` a -80 dB produit un pic de
    gain qui n'existe pas et que rien ne distingue d'une resonance.
    """
    import numpy as np

    module = np.abs(spectre_f)
    maximum = float(np.max(module)) or 1.0
    seuil = regularisation * maximum
    lam = (regularisation * maximum) ** 2

    valide = module >= seuil
    with np.errstate(divide="ignore", invalid="ignore"):
        h = np.conjugate(spectre_f) * spectre_g / (module**2 + lam)
    h = np.nan_to_num(h, nan=0.0, posinf=0.0, neginf=0.0)
    return h, valide, int((~valide).sum())


def _lisser_octave(freq: Any, amplitude: Any, phase: Any, octave: float) -> tuple[Any, Any]:
    """Moyenne glissante en fraction d'octave, amplitude et phase separement.

    La phase est lissee apres depliage : moyenner des valeurs repliees a plus ou
    moins pi melangerait des points distants d'un tour complet.
    """
    import numpy as np

    if octave <= 0:
        return amplitude, phase
    facteur = 2.0 ** (octave / 2.0)
    amp = np.array(amplitude, dtype="float64")
    pha = np.unwrap(np.array(phase, dtype="float64"))
    lissee_a = np.empty_like(amp)
    lissee_p = np.empty_like(pha)
    for i, f in enumerate(freq):
        if f <= 0:
            lissee_a[i], lissee_p[i] = amp[i], pha[i]
            continue
        dans = (freq >= f / facteur) & (freq <= f * facteur)
        lissee_a[i] = float(np.mean(amp[dans]))
        lissee_p[i] = float(np.mean(pha[dans]))
    return lissee_a, lissee_p


# ----------------------------------------------------------------- descripteurs


def _descripteurs(
    freq: Any,
    h: Any,
    gamma: Any | None,
    utilisable: Any,
    seuil_coherence: float,
    nyquist: float,
) -> dict[str, Any]:
    """Les grandeurs que l'orchestration reutilisera comme variables explicatives.

    Toutes sont calculees **sur la seule bande utilisable**. Un `f0` lu dans une
    bande incoherente serait un nombre invente, et il serait indiscernable d'un
    vrai une fois recopie dans un tableau.
    """
    import numpy as np

    resume: dict[str, Any] = {}
    if not np.any(utilisable):
        resume["usable_band_hz"] = None
        resume["usable_share"] = 0.0
        resume["reason"] = (
            "Aucune bande exploitable : la coherence reste sous le seuil "
            f"({seuil_coherence}) ou l'entree n'excite pas le systeme. Rien n'est "
            "extrait, plutot que d'extraire depuis du bruit."
        )
        return resume

    f_bande = freq[utilisable]
    h_bande = h[utilisable]
    module = np.abs(h_bande)
    phase = np.unwrap(np.angle(h_bande))

    resume["usable_band_hz"] = [round_finite(f_bande[0]), round_finite(f_bande[-1])]
    resume["usable_share"] = round_finite(float(np.sum(utilisable)) / float(freq.size), 4)
    if gamma is not None:
        resume["coherence_mean"] = round_finite(float(np.mean(gamma[utilisable])), 4)
        resume["coherence_min"] = round_finite(float(np.min(gamma[utilisable])), 4)
    else:
        resume["coherence_mean"] = None
        resume["coherence_min"] = None
        resume["coherence_note"] = (
            "Pas de segments : la coherence n'est pas calculable. La fiabilite de H "
            "ne repose alors que sur le niveau de l'entree."
        )

    # --- gain statique
    # « Atteignable » ne veut pas dire « jusqu'a zero » : le detrend par segment
    # vide la raie continue, et aucune mesure ne descend a omega = 0. Le gain
    # statique est donc rendu quand la bande utilisable atteint les plus basses
    # frequences que l'enregistrement resout -- les cinq premieres raies.
    positives = freq[freq > 0]
    premiere = float(positives[0]) if positives.size else None
    if premiere is not None and float(f_bande[0]) <= premiere * 5.0:
        resume["static_gain"] = round_finite(float(module[0]))
        resume["static_gain_frequency_hz"] = round_finite(float(f_bande[0]))
    else:
        resume["static_gain"] = None
        resume["static_gain_frequency_hz"] = None
        resume["static_gain_reason"] = (
            f"Les basses frequences sont hors bande : rien d'exploitable en dessous de "
            f"{float(f_bande[0]):.4g} Hz, le gain statique n'est pas atteignable."
        )

    # --- resonance
    sommet = int(np.argmax(module))
    reference = float(module[0])
    resonant = (
        0 < sommet < module.size - 1 and float(module[sommet]) > RESONANCE_FACTOR * reference
    )
    resume["resonant"] = bool(resonant)
    if resonant:
        f0 = float(f_bande[sommet])
        pic = float(module[sommet])
        cible = pic / np.sqrt(2.0)
        gauche = sommet
        while gauche > 0 and module[gauche] > cible:
            gauche -= 1
        droite = sommet
        while droite < module.size - 1 and module[droite] > cible:
            droite += 1
        largeur = float(f_bande[droite] - f_bande[gauche])
        resume["f0_hz"] = round_finite(f0)
        resume["h_at_f0"] = round_finite(pic)
        resume["q_factor"] = round_finite(f0 / largeur) if largeur > 0 else None
        resume["phase_at_f0_deg"] = round_finite(float(np.degrees(phase[sommet])))

    # --- pente haute frequence
    resume.update(_pente(f_bande, module, nyquist))

    # --- retard
    if f_bande.size >= 3:
        omega = 2.0 * np.pi * f_bande
        groupe = -np.gradient(phase, omega)
        resume["group_delay_s"] = round_finite(float(np.median(groupe)))
        pente_phase = float(np.polyfit(omega, phase, 1)[0])
        resume["pure_delay_s"] = round_finite(-pente_phase)
    return resume


def _pente(freq: Any, module: Any, nyquist: float) -> dict[str, Any]:
    """Pente de `|H|` en dB/decade sur la decade haute, et l'ordre entier voisin.

    **La mesure s'arrete bien avant Nyquist.** Pres de la moitie de la frequence
    d'echantillonnage, la reponse de tout systeme mesure s'effondre : le filtre
    anti-repliement de la chaine d'acquisition y coupe, et une discretisation
    bilineaire y place un zero. Une pente lue dans cette zone decrit la chaine de
    mesure et non le systeme, et elle fait systematiquement surestimer l'ordre --
    un premier ordre y ressort comme un second.

    La borne haute est donc `fs/5`, ou le sommet de la bande utilisable s'il est
    plus bas. La bande reellement employee est rendue avec le resultat : sans
    elle, un lecteur ne peut pas savoir ce que la pente decrit.
    """
    import numpy as np

    positifs = (freq > 0) & (module > 0)
    if positifs.sum() < 4:
        return {"high_slope_db_per_decade": None, "nearest_order": None}

    f = freq[positifs]
    m = module[positifs]
    haut = min(float(f[-1]), nyquist / 2.5)
    debut = haut / 10.0
    dans = (f >= debut) & (f <= haut)
    if dans.sum() < 4:
        return {
            "high_slope_db_per_decade": None,
            "nearest_order": None,
            "slope_reason": (
                f"La bande exploitable ne couvre pas une decade sous {haut:.4g} Hz "
                f"(plafonnee a fs/5 pour rester loin de Nyquist) : la pente haute "
                "frequence n'est pas mesurable."
            ),
        }

    pente = float(np.polyfit(np.log10(f[dans]), 20.0 * np.log10(m[dans]), 1)[0])
    return {
        "high_slope_db_per_decade": round_finite(pente),
        "nearest_order": int(round(-pente / 20.0)),
        "slope_band_hz": [round_finite(debut), round_finite(haut)],
    }


# --------------------------------------------------------- ajustement d'un ordre


def fit_integer_order(freq: Any, h: Any, order: int) -> dict[str, Any]:
    """Ajuste un modele d'ordre 1 ou 2 sur la reponse mesuree.

    Ordre 1 : `K / (1 + j omega/omega0)`.
    Ordre 2 : `K / (1 + j omega/(Q omega0) - (omega/omega0)^2)`.

    L'ecart RMS relatif est rendu avec le modele, et il n'est jamais facultatif :
    un ajustement d'ordre 2 trouve toujours des parametres, y compris sur une
    reponse qui n'a rien d'un second ordre.
    """
    import numpy as np
    from scipy.optimize import least_squares

    if order not in (1, 2):
        raise _refuser(
            f"`fit_order` vaut {order} : seuls les ordres 1 et 2 sont ajustables.",
            hint="Pour un ordre superieur, lis la pente haute frequence et l'ordre "
            "entier le plus proche, deja presents dans le resume.",
        )

    omega = 2.0 * np.pi * np.asarray(freq, dtype="float64")
    mesure = np.asarray(h, dtype="complex128")
    if omega.size < 4:
        raise _refuser("Bande trop etroite pour ajuster un modele.")

    gain0 = float(np.abs(mesure[0])) or 1.0
    omega0 = float(omega[int(np.argmax(np.abs(mesure)))]) or float(omega[omega.size // 2])

    def modele(p: Any) -> Any:
        if order == 1:
            return p[0] / (1.0 + 1j * omega / max(p[1], 1e-12))
        w0 = max(p[1], 1e-12)
        q = max(p[2], 1e-6)
        return p[0] / (1.0 + 1j * omega / (q * w0) - (omega / w0) ** 2)

    def residu(p: Any) -> Any:
        ecart = modele(p) - mesure
        return np.concatenate([ecart.real, ecart.imag])

    depart = [gain0, omega0] if order == 1 else [gain0, omega0, 1.0]
    solution = least_squares(residu, depart, method="lm", max_nfev=5000)
    ajuste = modele(solution.x)
    rms = float(
        np.linalg.norm(ajuste - mesure) / max(float(np.linalg.norm(mesure)), 1e-300)
    )

    parametres = {"gain": round_finite(solution.x[0]), "omega0": round_finite(solution.x[1])}
    if order == 2:
        parametres["q"] = round_finite(solution.x[2])
    parametres["f0_hz"] = round_finite(solution.x[1] / (2.0 * np.pi))
    return {"order": order, "parameters": parametres, "rms_error": round_finite(rms),
            "response": ajuste}


# ------------------------------------------------------------------- entree unique


def transfer_function(
    x: Any,
    entree: Any,
    sortie: Any,
    options: dict[str, Any] | None = None,
    *,
    kind: str = "fourier",
    estimator: str = "auto",
    coherence_min: float = 0.80,
    default_window: str = "hann",
    seuils: SeuilsTransfert | None = None,
) -> dict[str, Any]:
    """`H(omega) = G(omega)/F(omega)`, avec de quoi juger sa fiabilite."""
    import numpy as np

    seuils = seuils or SeuilsTransfert()
    options = dict(options or {})
    if kind not in TRANSFER_KINDS:
        raise _refuser(
            f"`kind` vaut '{kind}', attendu : {', '.join(TRANSFER_KINDS)}."
        )
    if estimator not in ESTIMATORS:
        raise _refuser(
            f"`estimator` vaut '{estimator}', attendu : {', '.join(ESTIMATORS)}."
        )
    noise_on = str(options.get("noise_on") or "output")
    if noise_on not in NOISE_SIDES:
        raise _refuser(
            f"`noise_on` vaut '{noise_on}', attendu : {', '.join(NOISE_SIDES)}."
        )

    options.setdefault("window", default_window)
    avertissements: list[str] = []

    prep_f = prepare_signal(x, entree, options, seuils=seuils.signal)
    prep_g = prepare_signal(x, sortie, options, seuils=seuils.signal)
    if prep_f.n != prep_g.n:
        raise _refuser(
            f"Les deux signaux n'ont pas la meme longueur apres pretraitement "
            f"({prep_f.n} contre {prep_g.n})."
        )
    avertissements.extend(prep_f.warnings)

    # Laplace : le meme amortissement des deux cotes, sinon le rapport ne
    # decrit plus le systeme mais l'ecart entre deux amortissements. La regle
    # du signe est celle de la transformee de Laplace, deleguee -- jamais
    # reecrite ici. Seule la valeur differe : une seule, contre une grille.
    sigma = float(options.get("sigma") or 0.0)
    if kind == "laplace":
        avertissements.extend(
            LaplaceTransformation.verifier_sigma(
                [sigma],
                allow_negative=bool(options.get("allow_negative_sigma")),
                duree=prep_f.duration,
            )
        )
    temps = prep_f.x - prep_f.x[0]
    amortissement = np.exp(-sigma * temps) if sigma else 1.0

    brut_f = prep_f.y_raw * amortissement
    brut_g = prep_g.y_raw * amortissement
    fenetre_f = prep_f.y * amortissement
    fenetre_g = prep_g.y * amortissement

    # --- spectres pleine resolution, pour la ligne 1 de la figure
    spectre_f = np.fft.rfft(fenetre_f, n=prep_f.n_fft)
    spectre_g = np.fft.rfft(fenetre_g, n=prep_f.n_fft)
    freq_pleine = np.fft.rfftfreq(prep_f.n_fft, prep_f.dt)

    # --- segmentation
    nperseg = int(options.get("nperseg") or default_nperseg(prep_f.n))
    nperseg = min(nperseg, prep_f.n)
    noverlap = int(options.get("noverlap") if options.get("noverlap") is not None else nperseg // 2)
    noverlap = min(max(noverlap, 0), nperseg - 1)
    segments = segment_count(prep_f.n, nperseg, noverlap)

    nom, motif = _choisir_estimateur(estimator, segments, noise_on, seuils.min_segments)
    if nom != "direct" and segments < seuils.min_segments:
        raise _refuser(
            f"L'estimateur '{nom}' demande au moins {seuils.min_segments} segments et "
            f"l'enregistrement n'en fournit que {segments} (N = {prep_f.n}, "
            f"nperseg = {nperseg}).",
            hint="Baisse `nperseg`, ou laisse `estimator='auto'` qui bascule alors sur "
            "l'estimateur direct en le signalant.",
        )

    regularisation = float(options.get("regularization", 1e-3))
    seuil_coherence = float(options.get("coherence_min", coherence_min))

    spectres: dict[str, Any] | None = None
    if nom == "direct":
        freq = freq_pleine
        h, valide, masques = _direct(spectre_f, spectre_g, regularisation)
        gamma = None
        niveau_entree = np.abs(spectre_f)
        avertissements.append(
            f"Estimateur direct : {motif} Aucune coherence n'est calculable, "
            f"{masques} point(s) sur {freq.size} sont masques faute d'excitation "
            "suffisante, et la fiabilite du resultat ne peut pas etre chiffree."
        )
        utilisable = valide
    else:
        spectres = _spectres(brut_f, brut_g, prep_f.fs, nperseg, noverlap, prep_f.window_name)
        freq = spectres["frequency"]
        h = _appliquer_estimateur(nom, spectres)
        gamma = _coherence(spectres)
        niveau_entree = np.sqrt(spectres["s_ff"])
        maximum = float(np.max(niveau_entree)) or 1.0
        masques = int(np.sum(niveau_entree < regularisation * maximum))
        utilisable = (gamma >= seuil_coherence) & (niveau_entree >= regularisation * maximum)

    module = np.abs(h)
    phase = np.angle(h)
    octave = float(options.get("smooth_octave") or 0.0)
    if octave > 0:
        module, phase_lissee = _lisser_octave(freq, module, phase, octave)
        phase = phase_lissee
        h = module * np.exp(1j * phase)
        avertissements.append(
            f"Lissage en 1/{1 / octave:.0f} d'octave applique a |H| et a la phase. "
            "Il rend les courbes lisibles et efface les details plus fins que la "
            "largeur de lissage -- une resonance etroite peut y disparaitre."
        )

    resume = _descripteurs(freq, h, gamma, utilisable, seuil_coherence, prep_f.fs / 2.0)
    resume.update(
        {
            "estimator": nom,
            "estimator_reason": motif,
            "kind": kind,
            "sigma": round_finite(sigma) if kind == "laplace" else None,
            "window": prep_f.window_name,
            "nperseg": nperseg if nom != "direct" else None,
            "noverlap": noverlap if nom != "direct" else None,
            "segments": segments,
            "coherence_min_threshold": seuil_coherence,
            "regularization": regularisation,
            "masked_points": masques,
            "N": prep_f.n,
            "fs": round_finite(prep_f.fs),
            "dqc": seuils.to_dict(),
        }
    )
    resume["reconstruction_error"] = round_finite(
        _erreur_reconstruction(h, utilisable, spectre_f, spectre_g, nom, spectres)
    )

    ajustement = None
    if options.get("fit_order"):
        ajustement = fit_integer_order(
            freq[utilisable], h[utilisable], int(options["fit_order"])
        )
        resume["fit"] = {k: v for k, v in ajustement.items() if k != "response"}

    return {
        "kind": "transfer",
        "frequency": freq,
        "omega": 2.0 * np.pi * freq,
        "h": h,
        "amplitude": module,
        "phase": phase,
        "coherence": gamma,
        "usable": utilisable,
        "input_level": niveau_entree,
        "spectrum_input": spectre_f,
        "spectrum_output": spectre_g,
        "frequency_full": freq_pleine,
        "fit": ajustement,
        "preparation": prep_f.to_dict(),
        "warnings": avertissements,
        "summary": resume,
    }


def _erreur_reconstruction(
    h: Any,
    utilisable: Any,
    spectre_f: Any,
    spectre_g: Any,
    estimateur: str,
    spectres: dict[str, Any] | None,
) -> float | None:
    """`||G - H.F|| / ||G||` sur la bande utilisable.

    Sur la grille de Welch, la norme se calcule depuis les densites sans jamais
    reconstituer les spectres : `E|G - H F|^2 = S_gg - 2 Re(H . P_gf) + |H|^2 S_ff`.
    """
    import numpy as np

    if not np.any(utilisable):
        return None
    if estimateur == "direct":
        residu = np.abs(spectre_g[utilisable] - h[utilisable] * spectre_f[utilisable]) ** 2
        total = np.abs(spectre_g[utilisable]) ** 2
    else:
        if spectres is None:
            return None
        s_ff = spectres["s_ff"][utilisable]
        s_gg = spectres["s_gg"][utilisable]
        p_gf = np.conjugate(spectres["p_fg"][utilisable])
        hb = h[utilisable]
        residu = s_gg - 2.0 * np.real(hb * p_gf) + np.abs(hb) ** 2 * s_ff
        residu = np.maximum(residu, 0.0)
        total = s_gg
    denominateur = float(np.sum(total))
    if denominateur <= 0:
        return None
    return float(np.sqrt(float(np.sum(residu)) / denominateur))


def check_compatible(
    x_entree: Any,
    x_sortie: Any,
    nom_entree: str,
    nom_sortie: str,
    *,
    tolerance: float = DT_TOLERANCE,
) -> None:
    """Deux jeux distincts doivent partager le meme pas et la meme longueur.

    Rapporter deux spectres calcules sur des pas differents ne donne pas une
    fonction de transfert : les deux grilles de frequence ne designent pas les
    memes frequences, et le resultat est un rapport entre grandeurs sans
    rapport. Le message dit lequel des deux rechantillonner.
    """
    import numpy as np

    a = np.asarray(x_entree, dtype="float64")
    b = np.asarray(x_sortie, dtype="float64")
    dt_a = float(np.median(np.diff(a))) if a.size > 1 else 0.0
    dt_b = float(np.median(np.diff(b))) if b.size > 1 else 0.0
    if dt_a <= 0 or dt_b <= 0:
        raise _refuser("Une des deux abscisses n'est pas exploitable (pas nul ou negatif).")

    ecart = abs(dt_a - dt_b) / max(dt_a, dt_b)
    if ecart > tolerance:
        lent, rapide = (nom_entree, nom_sortie) if dt_a > dt_b else (nom_sortie, nom_entree)
        raise _refuser(
            f"Les deux jeux n'ont pas le meme pas d'echantillonnage : "
            f"{nom_entree} a dt = {dt_a:.9g}, {nom_sortie} a dt = {dt_b:.9g} "
            f"(ecart relatif {ecart:.2e}, tolerance {tolerance:g}).",
            hint=f"Reechantillonne '{lent}' au pas de '{rapide}' avant l'appel, ou "
            "prepare les deux signaux dans un meme jeu s'ils viennent du meme "
            "enregistrement.",
        )
    if a.size != b.size:
        court, long_ = (
            (nom_entree, nom_sortie) if a.size < b.size else (nom_sortie, nom_entree)
        )
        raise _refuser(
            f"Les deux jeux n'ont pas le meme nombre de points : {nom_entree} en a "
            f"{a.size}, {nom_sortie} en a {b.size}.",
            hint=f"Tronque '{long_}' a la longueur de '{court}', ou recale les deux "
            "enregistrements sur leur intervalle commun.",
        )


@dataclass(frozen=True)
class TransferFunction:
    """La fonction de transfert : un objet a part, pas une methode portee par
    une transformee (to_do §3.2).

    Elle n'appelle ni la transformee de Fourier ni celle de Laplace : c'est une
    estimation croisee (Welch/CSD) qui ne partage avec elles que le
    pretraitement. Elle prend **deux** jeux distincts, et sa DQC propre
    (`SeuilsTransfert`) verifie d'abord qu'ils partagent pas et longueur.
    `kind` reste limite a Fourier et Laplace : Abel n'a pas de sens ici.
    """

    kind: str = "fourier"
    estimator: str = "auto"
    options: dict[str, Any] = field(default_factory=dict)
    seuils: SeuilsTransfert = field(default_factory=SeuilsTransfert)

    def __post_init__(self) -> None:
        if self.kind not in TRANSFER_KINDS:
            raise _refuser(f"`kind` vaut '{self.kind}', attendu : {', '.join(TRANSFER_KINDS)}.")
        if self.estimator not in ESTIMATORS:
            raise _refuser(
                f"`estimator` vaut '{self.estimator}', attendu : {', '.join(ESTIMATORS)}."
            )

    def calculer(
        self,
        x_entree: Any,
        entree: Any,
        x_sortie: Any,
        sortie: Any,
        *,
        noms: tuple[str, str],
        coherence_min: float,
        default_window: str,
    ) -> dict[str, Any]:
        """Compatibilite des deux grilles, puis estimation -- rien ne se calcule
        sur deux grilles qui ne designent pas les memes frequences."""
        check_compatible(x_entree, x_sortie, *noms, tolerance=self.seuils.dt_tolerance)
        return transfer_function(
            x_entree,
            entree,
            sortie,
            self.options,
            kind=self.kind,
            estimator=self.estimator,
            coherence_min=coherence_min,
            default_window=default_window,
            seuils=self.seuils,
        )


@dataclass(frozen=True)
class ResultatTransfert:
    """Le resultat d'une fonction de transfert dans un plan.

    Le masque de coherence reste un tableau a part dans `resultat["usable"]`,
    jamais applique en place : la figure grise les bandes incoherentes au lieu
    de les supprimer. Aucune transition d'etat apres construction.
    """

    nom: str
    entree: dict[str, str]
    sortie: dict[str, str]
    resultat: dict[str, Any]
    fonction: TransferFunction
    duree_s: float = 0.0

    def resume_agent(self) -> dict[str, Any]:
        return {
            "kind": self.fonction.kind,
            "input": dict(self.entree),
            "output": dict(self.sortie),
            **self.resultat["summary"],
            "preparation": self.resultat["preparation"],
        }

    def explain(self) -> list[str]:
        resume = self.resultat["summary"]
        phrases = [
            f"Fonction de transfert de '{self.entree['signal']}' ({self.entree['source']}) "
            f"vers '{self.sortie['signal']}' ({self.sortie['source']}), estimateur "
            f"{resume['estimator']} : {resume['estimator_reason']}",
            f"{resume['masked_points']} point(s) masque(s) faute d'excitation ; seuil de "
            f"coherence {resume['coherence_min_threshold']}.",
        ]
        if resume.get("reconstruction_error") is not None:
            phrases.append(
                f"Erreur de reconstruction sur la bande utilisable : "
                f"{resume['reconstruction_error']:.4g}."
            )
        return phrases

    def report(self) -> dict[str, Any]:
        return {
            "resume": self.resume_agent(),
            "explication": self.explain(),
            "candidats": None,
            "settings": {
                **self.fonction.options,
                "kind": self.fonction.kind,
                "estimator": self.fonction.estimator,
                "dqc": self.fonction.seuils.to_dict(),
            },
            "warnings": list(self.resultat.get("warnings") or []),
        }

    def rapporter(self, document: Any, *, theme: str, plotly_js: str) -> None:
        from .report import Rubriques, rapporter_transfert

        rapporter_transfert(
            document,
            self.resultat,
            rubriques=Rubriques.pour_etape(self.nom),
            entree=self.entree["signal"],
            sortie=self.sortie["signal"],
            options=self.fonction.options,
            explication=self.explain(),
            theme=theme,
            plotly_js=plotly_js,
        )


__all__ = [
    "DT_TOLERANCE",
    "ESTIMATORS",
    "MIN_SEGMENTS",
    "NOISE_SIDES",
    "TRANSFER_KINDS",
    "ResultatTransfert",
    "SeuilsTransfert",
    "TransferFunction",
    "check_compatible",
    "default_nperseg",
    "fit_integer_order",
    "segment_count",
    "transfer_function",
]
