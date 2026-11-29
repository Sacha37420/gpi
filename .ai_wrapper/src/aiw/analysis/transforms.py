"""Transformees de Fourier, de Laplace et d'Abel sur un signal mesure.

**Laplace depuis un signal reel : il existe une methode propre.** Pour un signal
causal echantillonne, la transformee unilaterale evaluee sur la droite verticale
`s = sigma + j*omega` est *exactement* la transformee de Fourier du signal
amorti :

    L(sigma + j*omega) = integrale_0^inf f(t) e^{-sigma t} e^{-j omega t} dt
                       = F{ f(t) e^{-sigma t} }(omega)

Multiplier par `e^{-sigma t}` puis faire une FFT suffit donc, sans autre
approximation que la troncature de l'enregistrement et la quadrature. Deux
limites, enoncees partout ou le resultat est rendu :

* l'enregistrement s'arrete a `T` et la queue `t > T` manque. `sigma > 0`
  l'attenue -- cas favorable ; `sigma < 0` l'amplifie, et le resultat peut etre
  faux d'un ordre de grandeur sans que rien ne le signale. `sigma < 0` est donc
  refuse sauf `allow_negative_sigma`, et porte alors un avertissement fort ;
* on obtient un echantillonnage de `L` sur une grille, pas une expression
  analytique. Pour des **poles et des residus** -- ce que l'on cherche souvent
  en disant « Laplace » -- la voie propre est l'ajustement d'un modele
  rationnel : `method="prony"`.

**Ne pas confondre avec l'inversion numerique.** Talbot, Gaver-Stehfest et de
Hoog, que la litterature associe au nom de Laplace, vont de `L(s)` vers `f(t)`.
Ce module fait le trajet inverse, depuis un signal mesure : ces methodes n'y ont
aucun role.

**Abel n'est pas une transformee temporelle.** Elle suppose une symetrie de
revolution : `f(r)` est un profil radial et

    P(y) = 2 integrale_y^inf f(r) r dr / sqrt(r^2 - y^2)

est sa projection laterale. L'appliquer a un signal temporel quelconque ne veut
rien dire ; le module l'exige donc sur une abscisse `r >= 0`, croissante et
reguliere, et refuse le reste en le disant.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, ClassVar

from ..errors import AnalysisError
from .dataset import UNIFORM_TOLERANCE, mesurer_pas

#: Fenetres acceptees. Les noms sont ceux du module, traduits vers scipy.
WINDOWS: tuple[str, ...] = (
    "rect",
    "hann",
    "hamming",
    "blackman",
    "blackmanharris",
    "flattop",
    "tukey",
    "kaiser",
)

DETRENDS: tuple[str, ...] = ("none", "constant", "linear")
SCALINGS: tuple[str, ...] = ("amplitude", "density", "raw")
LAPLACE_METHODS: tuple[str, ...] = ("damped_fft", "quadrature", "prony")
ABEL_METHODS: tuple[str, ...] = ("dasch3", "quadrature", "hankel")
ABEL_DIRECTIONS: tuple[str, ...] = ("forward", "inverse")
TRANSFORM_KINDS: tuple[str, ...] = ("fourier", "laplace", "abel")

# La tolerance sur la regularite du pas, `UNIFORM_TOLERANCE`, vit dans
# `dataset.py` avec le seul calcul du pas (`mesurer_pas`) : elle n'est plus
# redefinie ici.

#: Part maximale de valeurs manquantes reparees par interpolation, et longueur
#: maximale d'un trou. Au-dela, interpoler reviendrait a inventer le signal.
MAX_GAP_SHARE = 0.01
MAX_GAP_LENGTH = 3

#: Nombre de pics rendus dans le resume.
PEAK_COUNT = 5


@dataclass(frozen=True)
class SeuilsSignal:
    """La DQC commune aux trois transformees (et au pretraitement de la
    fonction de transfert) : trous et regularite du pas.

    Les trois seuils etaient des constantes de module ; ils deviennent
    declarables, **valeur calibree en defaut** (to_do §3.2). Seul le
    comportement de repli differe d'une transformee a l'autre --
    reechantillonner ou refuser --, et c'est la transformee qui le porte, pas
    ces seuils.
    """

    max_gap_share: float = MAX_GAP_SHARE
    max_gap_length: int = MAX_GAP_LENGTH
    uniform_tolerance: float = UNIFORM_TOLERANCE

    #: Cles acceptees dans un `params.dqc` de plan.
    CLES: ClassVar[tuple[str, ...]] = ("max_gap_share", "max_gap_length", "uniform_tolerance")

    def __post_init__(self) -> None:
        if not 0.0 <= float(self.max_gap_share) < 1.0:
            raise _refuser(
                f"`max_gap_share` doit etre dans [0, 1[, recu {self.max_gap_share!r}."
            )
        if int(self.max_gap_length) < 0:
            raise _refuser(f"`max_gap_length` doit etre positif, recu {self.max_gap_length!r}.")
        if not 0.0 < float(self.uniform_tolerance) < 1.0:
            raise _refuser(
                f"`uniform_tolerance` doit etre dans ]0, 1[, recu {self.uniform_tolerance!r}."
            )

    @classmethod
    def depuis_params(cls, brut: dict[str, Any] | None) -> SeuilsSignal:
        brut = dict(brut or {})
        try:
            return cls(
                max_gap_share=float(brut.get("max_gap_share", MAX_GAP_SHARE)),
                max_gap_length=int(brut.get("max_gap_length", MAX_GAP_LENGTH)),
                uniform_tolerance=float(brut.get("uniform_tolerance", UNIFORM_TOLERANCE)),
            )
        except (TypeError, ValueError):
            raise _refuser("`dqc` : les seuils doivent etre des nombres.") from None

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_gap_share": self.max_gap_share,
            "max_gap_length": self.max_gap_length,
            "uniform_tolerance": self.uniform_tolerance,
        }


def verifier_cles_dqc(brut: Any, admises: tuple[str, ...]) -> dict[str, Any]:
    """`params.dqc` d'une etape : un objet, des cles fermees."""
    if brut is None:
        return {}
    if not isinstance(brut, dict):
        raise _refuser("`dqc` doit etre un objet.")
    inconnues = sorted(k for k in brut if k not in admises)
    if inconnues:
        raise _refuser(
            f"`dqc` : cle(s) non prevue(s) : {', '.join(inconnues)}. Cles admises : "
            f"{', '.join(admises)}."
        )
    return dict(brut)


@dataclass
class SignalPreparation:
    """Signal pret a transformer, et tout ce qu'on lui a fait pour l'y amener.

    Le detail n'est pas decoratif : un spectre fenetre non corrige est faux de
    plusieurs dB et rien dans son allure ne le trahit. Tout ce qui a modifie le
    signal doit ressortir dans le resultat et dans la legende de la figure.
    """

    x: Any  # abscisse reguliere (s ou m)
    y_raw: Any  # signal apres nettoyage et reechantillonnage
    y: Any  # signal effectivement transforme (detrende * fenetre)
    window: Any
    dt: float
    n: int  # points reels
    n_fft: int  # apres zero-padding
    cg: float  # gain coherent, mean(w) -- lecture en amplitude
    ng: float  # gain de puissance, mean(w^2) -- lecture en densite
    window_name: str
    detrend: str
    steps: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return float(self.n * self.dt)

    @property
    def fs(self) -> float:
        return float(1.0 / self.dt)

    def to_dict(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "n_fft": self.n_fft,
            "dt": _round(self.dt),
            "fs": _round(self.fs),
            "T": _round(self.duration),
            "window": self.window_name,
            "detrend": self.detrend,
            "coherent_gain": _round(self.cg),
            "power_gain": _round(self.ng),
            "steps": list(self.steps),
        }


def _trapz(valeurs: Any, abscisse: Any, axis: int = -1) -> Any:
    """`numpy.trapezoid` (numpy >= 2) ou `numpy.trapz` (numpy 1.26).

    Le paquet accepte les deux versions : choisir a l'execution evite d'imposer
    une montee de version pour un simple renommage.
    """
    import numpy as np

    regle = getattr(np, "trapezoid", None) or np.trapz
    return regle(valeurs, abscisse, axis=axis)


def _round(valeur: Any, chiffres: int = 12) -> float | None:
    try:
        resultat = float(valeur)
    except (TypeError, ValueError):
        return None
    if math.isnan(resultat) or math.isinf(resultat):
        return None
    return round(resultat, chiffres)


#: Alias public : les autres modules du paquet arrondissent de la meme facon,
#: et un `NaN` devient `null` partout plutot que de faire echouer un `json.dumps`.
round_finite = _round


def _refuser(message: str, hint: str | None = None) -> AnalysisError:
    return AnalysisError(message, hint=hint)


# ---------------------------------------------------------------- pretraitement


def _fill_gaps(
    x: Any, y: Any, warnings: list[str], steps: list[str], seuils: SeuilsSignal
) -> Any:
    """Interpole les trous isoles, refuse les autres.

    Interpoler une coupure longue revient a inventer le signal sur cette
    portion, puis a en calculer le spectre comme s'il avait ete mesure. Le
    module prefere s'arreter et dire ou sont les trous.
    """
    import numpy as np

    manquants = np.isnan(y)
    n_manquants = int(manquants.sum())
    if n_manquants == 0:
        return y

    # Longueur du plus long trou consecutif.
    plus_long = 0
    courant = 0
    for absent in manquants:
        courant = courant + 1 if absent else 0
        plus_long = max(plus_long, courant)

    part = n_manquants / len(y)
    if part > seuils.max_gap_share or plus_long > seuils.max_gap_length:
        raise _refuser(
            f"Le signal comporte {n_manquants} valeur(s) manquante(s) "
            f"({100 * part:.2f} %), dont un trou de {plus_long} points consecutifs. "
            f"Au-dela de {100 * seuils.max_gap_share:g} % ou de {seuils.max_gap_length} "
            "points consecutifs, les interpoler reviendrait a inventer le signal puis a "
            "en calculer le spectre.",
            hint="Prepare le jeu avec un filtre qui ecarte la periode incriminee, ou "
            "decoupe l'enregistrement en segments continus.",
        )

    rempli = np.interp(x, x[~manquants], y[~manquants])
    warnings.append(
        f"{n_manquants} valeur(s) manquante(s) interpolees lineairement "
        f"(trous isoles, au plus {plus_long} point(s))."
    )
    steps.append(f"interpolation de {n_manquants} point(s) manquant(s)")
    return rempli


def _ensure_uniform(
    x: Any,
    y: Any,
    warnings: list[str],
    steps: list[str],
    *,
    allow_resample: bool = True,
    tolerance: float = UNIFORM_TOLERANCE,
) -> tuple[Any, Any, float]:
    """Reechantillonne sur une grille reguliere si le pas varie.

    Une FFT sur un pas irregulier produit un spectre faux sans rien signaler :
    le reechantillonnage est donc automatique, mais toujours annonce.

    Abel fait exception (`allow_resample=False`). Un profil radial est une
    mesure spatiale : interpoler entre deux rayons revient a inventer de la
    matiere la ou il n'y en a pas de mesuree, et l'inversion amplifie
    precisement ce genre d'invention. Le module refuse et demande un
    reechantillonnage explicite.
    """
    import numpy as np

    if x.size < 4:
        raise _refuser(
            f"Signal trop court : {x.size} point(s). Une transformee demande au moins "
            "4 echantillons, et beaucoup plus pour dire quoi que ce soit d'utile."
        )

    pas = np.diff(x)
    if np.any(pas <= 0):
        raise _refuser(
            "L'abscisse n'est pas strictement croissante. Trie le jeu avec "
            "`sort_by` a la preparation, et retire les abscisses en double avec "
            "`dedupe_on`."
        )

    # Le meme calcul que celui qui annonce la regularite a la preparation.
    dt, gigue = mesurer_pas(x)
    if gigue <= tolerance:
        return x, y, dt

    if not allow_resample:
        raise _refuser(
            f"L'abscisse n'est pas regulierement echantillonnee (gigue relative "
            f"{gigue:.2e}, au-dela de {tolerance:g}). La transformee d'Abel "
            "suppose un profil radial a pas constant : le reechantillonner en silence "
            "reviendrait a inventer de la matiere entre deux rayons mesures, et "
            "l'inversion amplifie exactement ce genre d'invention.",
            hint="Reechantillonne le profil explicitement sur une grille reguliere avant "
            "l'appel -- par une colonne derivee a la preparation, ou par une "
            "preparation dediee.",
        )

    n = int(round((x[-1] - x[0]) / dt)) + 1
    grille = x[0] + dt * np.arange(n)
    reechantillonne = np.interp(grille, x, y)
    warnings.append(
        f"signal reechantillonne : {x.size} -> {n} points, pas {dt:.6g} "
        f"(gigue relative mesuree {gigue:.2e}, au-dela de {tolerance:g})."
    )
    steps.append(f"reechantillonnage lineaire sur un pas de {dt:.6g}")
    return grille, reechantillonne, dt


def _detrend(y: Any, mode: str, x: Any, steps: list[str]) -> Any:
    """Retire une constante ou une pente.

    Une composante continue ecrase le spectre autour de zero ; une derive
    lineaire fuit sur toutes les frequences basses. Retirer l'une ou l'autre
    n'est pas cosmetique.
    """
    import numpy as np

    if mode == "none":
        return y
    if mode == "constant":
        steps.append("retrait de la moyenne")
        return y - float(np.mean(y))
    pente, ordonnee = np.polyfit(x, y, 1)
    steps.append(f"retrait d'une droite (pente {pente:.6g})")
    return y - (pente * x + ordonnee)


def _make_window(nom: str, n: int, tukey_alpha: float, kaiser_beta: float) -> Any:
    from scipy.signal import get_window

    if nom == "rect":
        specification: Any = "boxcar"
    elif nom == "tukey":
        specification = ("tukey", tukey_alpha)
    elif nom == "kaiser":
        specification = ("kaiser", kaiser_beta)
    else:
        specification = nom
    return get_window(specification, n, fftbins=True)


def _next_pow2(n: int) -> int:
    puissance = 1
    while puissance < n:
        puissance <<= 1
    return puissance


def prepare_signal(
    x: Any,
    y: Any,
    options: dict[str, Any] | None = None,
    *,
    allow_resample: bool = True,
    seuils: SeuilsSignal | None = None,
) -> SignalPreparation:
    """Applique le pretraitement commun aux trois transformees (CALCULATE).

    Dans l'ordre : trous, uniformite du pas, detrend, fenetre, gains, padding.
    Chaque operation qui modifie le signal est journalisee dans `steps` et,
    quand elle change le resultat de facon non evidente, dans `warnings`.
    """
    import numpy as np

    seuils = seuils or SeuilsSignal()
    options = dict(options or {})
    avertissements: list[str] = []
    etapes: list[str] = []

    abscisse = np.asarray(x, dtype="float64")
    signal = np.asarray(y, dtype="float64")
    if abscisse.shape != signal.shape:
        raise _refuser(
            f"Abscisse ({abscisse.size} points) et signal ({signal.size} points) n'ont "
            "pas la meme longueur."
        )

    signal = _fill_gaps(abscisse, signal, avertissements, etapes, seuils)
    if np.any(np.isnan(abscisse)):
        raise _refuser(
            "L'abscisse comporte des valeurs manquantes. Ecarte-les a la preparation "
            "avec un filtre `notnull` sur cette colonne."
        )
    abscisse, signal, dt = _ensure_uniform(
        abscisse,
        signal,
        avertissements,
        etapes,
        allow_resample=allow_resample,
        tolerance=seuils.uniform_tolerance,
    )

    detrend_mode = str(options.get("detrend") or "constant")
    if detrend_mode not in DETRENDS:
        raise _refuser(
            f"`detrend` vaut '{detrend_mode}', attendu : {', '.join(DETRENDS)}."
        )
    travail = _detrend(signal, detrend_mode, abscisse, etapes)

    nom_fenetre = str(options.get("window") or "hann")
    if nom_fenetre not in WINDOWS:
        raise _refuser(
            f"Fenetre '{nom_fenetre}' inconnue. Fenetres acceptees : {', '.join(WINDOWS)}."
        )
    fenetre = _make_window(
        nom_fenetre,
        travail.size,
        float(options.get("tukey_alpha", 0.25)),
        float(options.get("kaiser_beta", 8.6)),
    )
    travail = travail * fenetre
    if nom_fenetre != "rect":
        etapes.append(f"fenetre {nom_fenetre}")

    cg = float(np.mean(fenetre))
    ng = float(np.mean(fenetre**2))

    n = int(travail.size)
    n_fft = n
    if options.get("pad_to_pow2", True):
        n_fft = _next_pow2(n)
        if n_fft != n:
            etapes.append(f"zero-padding {n} -> {n_fft}")
            avertissements.append(
                f"Zero-padding {n} -> {n_fft} points (facteur d'interpolation "
                f"{n_fft / n:.2f}). Le trace est plus lisse ; la resolution reelle, "
                f"fixee par la duree d'enregistrement, reste 1/T = {1 / (n * dt):.6g}."
            )

    return SignalPreparation(
        x=abscisse,
        y_raw=signal,
        y=travail,
        window=fenetre,
        dt=dt,
        n=n,
        n_fft=n_fft,
        cg=cg,
        ng=ng,
        window_name=nom_fenetre,
        detrend=detrend_mode,
        steps=etapes,
        warnings=avertissements,
    )


# --------------------------------------------------------------------- Fourier


def _integral_dft(g: Any, dt: float, n_fft: int) -> Any:
    """Approxime `integrale g(t) e^{-j omega t} dt` par une FFT.

    Les deux echantillons de bord sont divises par deux : la somme de la FFT
    devient la regle du trapeze, dont l'erreur est en O(dt^2) au lieu de O(dt).
    C'est ce qui permet a Laplace de retrouver une transformee analytique a
    quelques 1e-4 pres au lieu de quelques pourcents.
    """
    import numpy as np

    # `rfft` n'accepte qu'un signal reel, et c'est bien ce qu'on lui donne :
    # `f(t) e^{-sigma t}` reste reel pour sigma reel. Le resultat, lui, est
    # complexe.
    h = np.asarray(g, dtype="float64").copy()
    h[0] *= 0.5
    h[-1] *= 0.5
    return np.fft.rfft(h, n=n_fft) * dt


def _peaks(freq: Any, amplitude: Any, count: int = PEAK_COUNT) -> list[dict[str, Any]]:
    """Pics dominants, avec leur largeur a -3 dB.

    La largeur est lue sur la courbe plutot qu'ajustee : une largeur ajustee sur
    un pic de deux points donnerait un nombre precis et faux.
    """
    import numpy as np

    if amplitude.size < 3:
        return []
    interieur = np.arange(1, amplitude.size - 1)
    sommets = interieur[
        (amplitude[1:-1] > amplitude[:-2]) & (amplitude[1:-1] >= amplitude[2:])
    ]
    if sommets.size == 0:
        return []
    ordre = sommets[np.argsort(amplitude[sommets])[::-1]][:count]

    resultats: list[dict[str, Any]] = []
    seuil_relatif = 1.0 / np.sqrt(2.0)  # -3 dB en amplitude
    for k in sorted(ordre):
        cible = amplitude[k] * seuil_relatif
        gauche = k
        while gauche > 0 and amplitude[gauche] > cible:
            gauche -= 1
        droite = k
        while droite < amplitude.size - 1 and amplitude[droite] > cible:
            droite += 1
        resultats.append(
            {
                "frequency": _round(freq[k]),
                "amplitude": _round(amplitude[k]),
                "width_3db": _round(freq[droite] - freq[gauche]),
            }
        )
    resultats.sort(key=lambda p: p["amplitude"] or 0.0, reverse=True)
    return resultats


def _parseval_gap(y: Any, spectre: Any, n_fft: int) -> float:
    """Ecart relatif de l'identite de Parseval, controle interne du calcul.

    L'identite est exacte pour la paire (signal, DFT) quelle que soit la
    fenetre : un ecart non nul signale une erreur d'implementation, pas un
    probleme de donnees.
    """
    import numpy as np

    energie_temps = float(np.sum(np.asarray(y, dtype="float64") ** 2))
    carres = np.abs(spectre) ** 2
    if n_fft % 2 == 0:
        energie_freq = float(carres[0] + 2 * np.sum(carres[1:-1]) + carres[-1]) / n_fft
    else:
        energie_freq = float(carres[0] + 2 * np.sum(carres[1:])) / n_fft
    return abs(energie_freq - energie_temps) / max(energie_temps, 1e-300)


def fourier_transform(prep: SignalPreparation, options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Spectre d'un signal reel, en amplitude, en densite ou brut."""
    import numpy as np

    options = dict(options or {})
    scaling = str(options.get("scaling") or "amplitude")
    if scaling not in SCALINGS:
        raise _refuser(f"`scaling` vaut '{scaling}', attendu : {', '.join(SCALINGS)}.")

    spectre = np.fft.rfft(prep.y, n=prep.n_fft)
    freq = np.fft.rfftfreq(prep.n_fft, prep.dt)
    omega = 2.0 * np.pi * freq

    module = np.abs(spectre)
    if scaling == "amplitude":
        # 2|X|/(N.CG) : un sinus d'amplitude A doit se lire A. Le continu et
        # Nyquist ne sont pas doubles, ils n'ont pas de frequence miroir.
        valeurs = 2.0 * module / (prep.n * prep.cg)
        valeurs[0] = module[0] / (prep.n * prep.cg)
        if prep.n_fft % 2 == 0:
            valeurs[-1] = module[-1] / (prep.n * prep.cg)
        correction = "gain coherent CG = mean(w)"
        unite = "unite du signal"
    elif scaling == "density":
        valeurs = 2.0 * module**2 / (prep.fs * prep.n * prep.ng)
        valeurs[0] = module[0] ** 2 / (prep.fs * prep.n * prep.ng)
        if prep.n_fft % 2 == 0:
            valeurs[-1] = module[-1] ** 2 / (prep.fs * prep.n * prep.ng)
        correction = "gain de puissance NG = mean(w^2)"
        unite = "unite^2/Hz"
    else:
        valeurs = module
        correction = "aucune (module brut de la DFT)"
        unite = "sans"

    phase = np.angle(spectre)
    return {
        "kind": "fourier",
        "omega": omega,
        "frequency": freq,
        "spectrum": spectre,
        "amplitude": valeurs,
        "phase": phase,
        "complex": True,
        "summary": {
            "scaling": scaling,
            "correction": correction,
            "amplitude_unit": unite,
            "fs": _round(prep.fs),
            "df": _round(freq[1] - freq[0]) if freq.size > 1 else None,
            "N": prep.n,
            "N_fft": prep.n_fft,
            "T": _round(prep.duration),
            "window": prep.window_name,
            "peaks": _peaks(freq, valeurs),
            "total_energy": _round(float(np.sum(prep.y**2))),
            "parseval_gap": _round(_parseval_gap(prep.y, spectre, prep.n_fft), 15),
        },
    }


# --------------------------------------------------------------------- Laplace


def _sigma_grid(options: dict[str, Any], duree: float, count: int) -> list[float]:
    """Valeurs de sigma balayees par defaut.

    De 0 (Fourier) a 5/T : au-dela, `e^{-sigma t}` a deja ecrase la fin de
    l'enregistrement et la transformee ne decrit plus que son debut. La
    repartition est geometrique, parce que l'interet se concentre pres de zero.
    """
    import numpy as np

    brut = options.get("sigma")
    if brut is not None:
        valeurs = [float(s) for s in (brut if isinstance(brut, list | tuple) else [brut])]
        return valeurs
    haut = 5.0 / duree
    if count <= 1:
        return [0.0]
    return [0.0, *[float(s) for s in np.geomspace(haut / 2 ** (count - 2), haut, count - 1)]]


def _laplace_quadrature(prep: SignalPreparation, sigmas: list[float], omega: Any) -> Any:
    """Evaluation directe `somme f(t_n) e^{-s t_n} dt`, regle du trapeze.

    Plus lente que la FFT, mais utilisable sur une liste arbitraire de points
    `s`, hors grille. C'est elle qui sert de reference : elle n'a en commun avec
    `damped_fft` que la definition de la transformee, donc leur accord verifie
    reellement l'implementation.

    Le noyau est calcule par blocs de pulsations : la matrice complete
    `(omega, t)` peserait plusieurs centaines de Mo sur un enregistrement long.
    """
    import numpy as np

    temps = prep.x - prep.x[0]
    lignes = []
    for s in sigmas:
        amorti = prep.y * np.exp(-s * temps)
        ligne = np.empty(omega.size, dtype="complex128")
        for debut in range(0, omega.size, 256):
            bloc = omega[debut : debut + 256]
            noyau = np.exp(-1j * np.outer(bloc, temps))
            ligne[debut : debut + 256] = _trapz(noyau * amorti[None, :], temps, axis=1)
        lignes.append(ligne)
    return np.vstack(lignes)


def laplace_transform(
    prep: SignalPreparation, options: dict[str, Any] | None = None, *, sigma_count: int = 5
) -> dict[str, Any]:
    """`L(sigma + j omega)` d'un signal causal, par FFT du signal amorti."""
    import numpy as np

    options = dict(options or {})
    methode = str(options.get("method") or "damped_fft")
    if methode not in LAPLACE_METHODS:
        raise _refuser(
            f"`method` vaut '{methode}', attendu : {', '.join(LAPLACE_METHODS)}."
        )

    if methode == "prony":
        return _prony(prep, options)

    sigmas = _sigma_grid(options, prep.duration, sigma_count)
    avertissements = LaplaceTransformation.verifier_sigma(
        sigmas,
        allow_negative=bool(options.get("allow_negative_sigma")),
        duree=prep.duration,
    )

    temps = prep.x - prep.x[0]
    freq = np.fft.rfftfreq(prep.n_fft, prep.dt)
    omega = 2.0 * np.pi * freq
    omega_max = options.get("omega_max")
    garde = omega <= float(omega_max) if omega_max else np.ones_like(omega, dtype=bool)

    if methode == "quadrature":
        valeurs = _laplace_quadrature(prep, sigmas, omega[garde])
    else:
        valeurs = np.vstack(
            [
                _integral_dft(prep.y * np.exp(-s * temps), prep.dt, prep.n_fft)[garde]
                for s in sigmas
            ]
        )

    # Controle interne : la ligne sigma = 0 doit etre la transformee de Fourier
    # elle-meme. L'ecart n'est pas nul par magie, il l'est parce que c'est le
    # meme operateur discret -- ce test attrape une erreur d'indexation de la
    # liste des sigma, pas une erreur de theorie.
    reference = _integral_dft(prep.y, prep.dt, prep.n_fft)[garde]
    ecart_zero = None
    if any(abs(s) < 1e-15 for s in sigmas):
        indice = next(i for i, s in enumerate(sigmas) if abs(s) < 1e-15)
        echelle = float(np.max(np.abs(reference))) or 1.0
        ecart_zero = _round(float(np.max(np.abs(valeurs[indice] - reference))) / echelle, 15)

    abscisse_convergence = _estimate_abscissa(prep)
    return {
        "kind": "laplace",
        "omega": omega[garde],
        "frequency": freq[garde],
        "sigma": sigmas,
        "spectrum": valeurs,
        "amplitude": np.abs(valeurs),
        "phase": np.angle(valeurs),
        "complex": True,
        "warnings": avertissements,
        "summary": {
            "method": methode,
            "sigma": [_round(s) for s in sigmas],
            "omega_max": _round(float(omega[garde][-1])) if np.any(garde) else None,
            "convergence_abscissa": _round(abscisse_convergence),
            "fourier_sigma0_gap": ecart_zero,
            "T": _round(prep.duration),
            "N": prep.n,
            "window": prep.window_name,
            "note": (
                "L(sigma + j omega) = F{f(t) e^{-sigma t}}(omega). La ligne sigma = 0 est "
                "la transformee de Fourier. Quadrature : regle du trapeze."
            ),
        },
    }


def _estimate_abscissa(prep: SignalPreparation) -> float:
    """Abscisse de convergence estimee, par la pente du logarithme de l'enveloppe.

    Estimation grossiere et annoncee comme telle : elle sert a dire si le signal
    decroit (sigma_c < 0, tout sigma >= 0 convient) ou croit (sigma_c > 0, il
    faut sigma > sigma_c pour que l'integrale converge).
    """
    import numpy as np

    enveloppe = np.abs(prep.y_raw)
    seuil = float(np.max(enveloppe)) * 1e-6
    utile = enveloppe > seuil
    if utile.sum() < 4:
        return 0.0
    temps = (prep.x - prep.x[0])[utile]
    pente = np.polyfit(temps, np.log(enveloppe[utile]), 1)[0]
    return float(pente)


def _prony(prep: SignalPreparation, options: dict[str, Any]) -> dict[str, Any]:
    """Modele rationnel `L(s) = somme r_i/(s - p_i)` ajuste sur le signal.

    **Experimental.** Prony au sens des moindres carres : prediction lineaire,
    racines du polynome caracteristique, puis residus par Vandermonde. Sensible
    au bruit et a l'ordre choisi ; l'erreur de reconstruction est rendue pour
    que le resultat ne soit jamais lu sans elle.
    """
    import numpy as np

    ordre = int(options.get("p", 6))
    signal = prep.y_raw - float(np.mean(prep.y_raw)) if prep.detrend != "none" else prep.y_raw
    n = signal.size
    if ordre < 1 or 2 * ordre >= n:
        raise _refuser(
            f"Ordre de Prony invalide : p = {ordre} pour {n} echantillons. Il faut "
            f"1 <= p < {n // 2}."
        )

    # Prediction lineaire : y[n] = -somme a_k y[n-k], resolue au sens des moindres
    # carres sur toutes les fenetres disponibles.
    matrice = np.column_stack([signal[ordre - 1 - k : n - 1 - k] for k in range(ordre)])
    cible = signal[ordre:]
    coefficients, *_ = np.linalg.lstsq(matrice, cible, rcond=None)

    racines = np.roots(np.concatenate(([1.0], -coefficients)))
    racines = racines[np.abs(racines) > 0]
    if racines.size == 0:
        raise _refuser(
            "Prony n'a trouve aucun mode exploitable. Baisse l'ordre `p` ou verifie que "
            "le signal ressemble bien a une somme d'exponentielles amorties."
        )

    indices = np.arange(n)
    vandermonde = racines[None, :] ** indices[:, None]
    residus, *_ = np.linalg.lstsq(vandermonde, signal, rcond=None)

    poles = np.log(racines.astype("complex128")) / prep.dt
    reconstruit = np.real(vandermonde @ residus)
    erreur = float(
        np.linalg.norm(signal - reconstruit) / max(float(np.linalg.norm(signal)), 1e-300)
    )

    instables = [i for i, p in enumerate(poles) if p.real > 0]
    avertissements = ["Prony est marque experimental : lis toujours l'erreur de reconstruction."]
    if instables:
        avertissements.append(
            f"{len(instables)} pole(s) a partie reelle positive : le modele decrit un "
            "signal qui diverge. Sur un signal mesure c'est presque toujours le signe "
            "d'un ordre trop eleve ou d'un bruit ajuste comme un mode."
        )
    if erreur > 0.1:
        avertissements.append(
            f"Erreur de reconstruction {100 * erreur:.1f} % : le modele rationnel ne "
            "represente pas ce signal. Ne lis ni les poles ni les residus."
        )

    return {
        "kind": "laplace",
        "complex": True,
        "poles": [{"re": _round(p.real), "im": _round(p.imag)} for p in poles],
        "residues": [{"re": _round(r.real), "im": _round(r.imag)} for r in residus],
        "reconstruction": reconstruit,
        "x": prep.x,
        "warnings": avertissements,
        "summary": {
            "method": "prony",
            "experimental": True,
            "order": ordre,
            "n_modes": int(racines.size),
            "reconstruction_error": _round(erreur),
            "unstable_poles": len(instables),
            "note": (
                "L(s) = somme r_i/(s - p_i), poles en rad/s. Prony ajuste un modele : "
                "l'erreur de reconstruction dit s'il a un sens."
            ),
        },
    }


# ------------------------------------------------------------------------ Abel


def _abel_forward_matrix(r: Any, y: Any) -> Any:
    """Operateur de projection, singularite integree analytiquement.

    Sur `[r_i, r_i+1]` la fonction est supposee affine, et les deux primitives
    sont connues :

        A(r) = sqrt(r^2 - y^2)
        B(r) = (r.sqrt(r^2 - y^2) + y^2.ln(r + sqrt(r^2 - y^2))) / 2

    La singularite en `r = y` disparait donc a la main. Un trapeze applique a
    l'integrande brut `f(r).r/sqrt(r^2-y^2)` divergerait au premier point.

    L'assemblage est vectorise : en double boucle Python, un profil de 5 000
    points demanderait 25 millions d'iterations, soit plusieurs minutes pour une
    matrice que numpy remplit en une fraction de seconde. L'erreur residuelle de
    l'approximation affine est en `O(dr^2)` -- c'est elle, et non une erreur de
    formule, que mesure le controle croise de Hankel.
    """
    import numpy as np

    rayons = np.asarray(r, dtype="float64")
    lateral = np.asarray(y, dtype="float64")[:, None]
    r0 = rayons[:-1][None, :]
    r1 = rayons[1:][None, :]

    actif = r1 > lateral
    bas = np.maximum(r0, lateral)
    carre = lateral**2

    a_haut = np.sqrt(np.maximum(r1**2 - carre, 0.0))
    a_bas = np.sqrt(np.maximum(bas**2 - carre, 0.0))
    b_haut = 0.5 * (r1 * a_haut + carre * _log_defini(r1 + a_haut))
    b_bas = 0.5 * (bas * a_bas + carre * _log_defini(bas + a_bas))

    delta_a = np.where(actif, a_haut - a_bas, 0.0)
    delta_b = np.where(actif, b_haut - b_bas, 0.0)

    # f affine sur l'intervalle, ecrite `alpha + beta.r` pour chaque extremite.
    pente = 1.0 / (r1 - r0)
    gauche = 2.0 * ((1.0 + pente * r0) * delta_a - pente * delta_b)
    droite = 2.0 * ((-pente * r0) * delta_a + pente * delta_b)

    matrice = np.zeros((lateral.size, rayons.size))
    matrice[:, :-1] += gauche
    matrice[:, 1:] += droite
    return matrice


def _log_defini(valeurs: Any) -> Any:
    """`log` prolonge par zero en zero.

    L'argument n'est nul que lorsque `y = 0` et `r = 0`, et il est alors
    multiplie par `y^2 = 0` : la valeur de prolongement n'a aucun effet, elle
    evite seulement un `-inf` qui produirait un NaN.
    """
    import numpy as np

    return np.where(valeurs > 0, np.log(np.maximum(valeurs, 1e-300)), 0.0)


def _dasch_three_point(n: int) -> Any:
    """Operateur d'inversion d'Abel a trois points (Dasch, 1992).

    `f = D . P / dr`. Stable sur des donnees bruitees regulierement
    echantillonnees, ce qui en fait la methode de reference pour un profil
    mesure. La matrice ne depend que de `n` : elle est mise en cache.

    Coefficients de C. J. Dasch, « One-dimensional tomography: a comparison of
    Abel, onion-peeling, and filtered backprojection methods », Appl. Opt. 31,
    1146 (1992), section B. Verifies terme a terme contre l'implementation de
    reference de PyAbel (`abel/dasch.py`, `_bs_three_point`).

    **Le terme `D[0, 1]` ne suit pas la formule generale.** Celle-ci y ferait
    intervenir `I0(0, 0)`, qui diverge -- un logarithme divise par `2j = 0`.
    Dasch lui substitue la valeur `1/pi`. Sans ce cas particulier, la premiere
    ligne de l'operateur est fausse et le profil reconstruit derive pres du
    centre, la ou une symetrie de revolution est justement la plus sensible.
    """
    import numpy as np

    if n in _DASCH_CACHE:
        return _DASCH_CACHE[n]
    if n < 4:
        raise _refuser(
            f"L'operateur d'Abel a trois points demande au moins 4 points, recu {n}."
        )

    def i0(i: int, j: int) -> float:
        if j < i:
            return 0.0
        haut = np.sqrt(max((2 * j + 1) ** 2 - 4 * i * i, 0.0)) + (2 * j + 1)
        if j == i:
            # `i0(0, 0)` n'apparait que multiplie par `2j = 0` : le denominateur
            # de repli evite seulement un `log(inf)` qui propagerait un NaN.
            bas = 2 * j if j > 0 else 1.0
        else:
            bas = np.sqrt(max((2 * j - 1) ** 2 - 4 * i * i, 0.0)) + (2 * j - 1)
        if bas <= 0:
            return 0.0
        return float(np.log(haut / bas) / (2.0 * np.pi))

    def i1(i: int, j: int) -> float:
        if j < i:
            return 0.0
        haut = np.sqrt(max((2 * j + 1) ** 2 - 4 * i * i, 0.0))
        bas = 0.0 if j == i else np.sqrt(max((2 * j - 1) ** 2 - 4 * i * i, 0.0))
        return float((haut - bas) / (2.0 * np.pi) - 2 * j * i0(i, j))

    matrice = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            if j < i - 1:
                continue
            valeur = i0(i, j + 1) - i1(i, j + 1)
            if j >= i:
                valeur += 2.0 * i1(i, j)
            if j >= i + 1:
                if i == 0 and j == 1:
                    valeur -= 1.0 / np.pi  # cas particulier, voir la docstring
                else:
                    valeur -= i0(i, j - 1) + i1(i, j - 1)
            matrice[i, j] = valeur

    if not np.all(np.isfinite(matrice)):
        raise _refuser(
            f"L'operateur d'Abel a trois points comporte des valeurs non finies pour "
            f"n = {n}. C'est un defaut du module, pas des donnees."
        )
    _DASCH_CACHE[n] = matrice
    return matrice


_DASCH_CACHE: dict[int, Any] = {}


def _hankel_zero(r: Any, f: Any, k: Any) -> Any:
    """Transformee de Hankel d'ordre 0, par quadrature directe.

    `H0{f}(k) = 2 pi integrale f(r) J0(k r) r dr`. Sert de chemin de calcul
    independant : `F{A{f}} = H0{f}`, et deux implementations qui n'ont rien en
    commun doivent tomber sur le meme resultat.
    """
    import numpy as np
    from scipy.special import j0

    integrande = f[None, :] * j0(np.outer(k, r)) * r[None, :]
    return 2.0 * np.pi * _trapz(integrande, r, axis=1)


def abel_transform(prep: SignalPreparation, options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Projection laterale d'un profil radial, ou son inversion.

    Le resultat est **reel** : pas de convention amplitude/phase, une seule
    courbe.
    """
    import numpy as np

    options = dict(options or {})
    direction = AbelTransformation.verifier_direction(options)

    methode = str(options.get("method") or ("dasch3" if direction == "inverse" else "quadrature"))
    if methode not in ABEL_METHODS:
        raise _refuser(f"`method` vaut '{methode}', attendu : {', '.join(ABEL_METHODS)}.")

    # Pas de recentrage automatique : une abscisse negative signale que la
    # colonne choisie n'est pas un rayon, et la decaler en silence produirait un
    # resultat d'allure plausible qui ne repond pas a la question.
    r = np.asarray(prep.x, dtype="float64")
    dr = AbelTransformation.verifier_rayon(r)
    # Abel travaille sur le profil lui-meme : fenetrer un profil radial
    # deformerait la projection sans rien apporter.
    valeurs_entree = np.asarray(prep.y_raw, dtype="float64")
    avertissements: list[str] = []
    if prep.window_name != "rect":
        avertissements.append(
            f"La fenetre '{prep.window_name}' est ignoree par Abel : elle deformerait le "
            "profil radial. Le calcul porte sur le profil non fenetre."
        )

    resume: dict[str, Any] = {"direction": direction, "method": methode, "dr": _round(dr), "N": r.size}

    if direction == "forward":
        if methode == "hankel":
            # Grille de `k` plus fine que celle des rayons : c'est elle qui porte
            # l'erreur de quadrature du chemin de retour, et elle ne coute qu'une
            # matrice de plus.
            k = np.linspace(0.0, np.pi / dr, 4 * r.size)
            hankel = _hankel_zero(r, valeurs_entree, k)
            # P(y) = (1/2pi) integrale H0(k) e^{jky} dk, reelle et paire.
            sortie = np.array(
                [float(_trapz(hankel * np.cos(k * yj), k) / np.pi) for yj in r]
            )
        else:
            sortie = _abel_forward_matrix(r, r) @ valeurs_entree
        abscisse_sortie = r
        nom_sortie = "P(y)"
    else:
        lisse = options.get("smooth")
        entree = valeurs_entree
        if lisse:
            from scipy.signal import savgol_filter

            longueur = int(options.get("smooth_window", 11))
            longueur = max(5, longueur + (1 - longueur % 2))
            entree = savgol_filter(entree, longueur, int(options.get("smooth_order", 3)))
            avertissements.append(
                f"Lissage Savitzky-Golay applique avant inversion (fenetre {longueur}). "
                "Il reduit le bruit amplifie par l'inversion, au prix d'un lissage des "
                "structures fines reelles."
            )
        if methode == "quadrature":
            # Inversion de l'operateur direct, qui est triangulaire superieur.
            sortie = np.linalg.lstsq(_abel_forward_matrix(r, r), entree, rcond=None)[0]
        else:
            sortie = (_dasch_three_point(r.size) @ entree) / dr
        abscisse_sortie = r
        nom_sortie = "f(r)"

        # L'inversion amplifie le bruit haute frequence : donner une mesure
        # plutot qu'un avertissement generique.
        residu = float(np.std(np.diff(sortie, 2))) if sortie.size > 3 else 0.0
        echelle = float(np.max(np.abs(sortie))) or 1.0
        resume["noise_amplification"] = _round(residu / echelle)
        if residu / echelle > 0.1:
            avertissements.append(
                f"Bruit amplifie par l'inversion : la courbure residuelle vaut "
                f"{100 * residu / echelle:.0f} % de l'amplitude. Active `smooth` si le "
                "profil mesure est bruite."
            )

    if direction == "forward" and methode != "hankel" and r.size >= 8:
        # Controle croise : F{A{f}} doit valoir H0{f}. Deux chemins qui n'ont
        # rien en commun ; leur desaccord signale une erreur de calcul.
        resume["hankel_check"] = _round(_hankel_gap(r, valeurs_entree, sortie, dr))

    return {
        "kind": "abel",
        "x": abscisse_sortie,
        "values": sortie,
        "input": valeurs_entree,
        "complex": False,
        "output_name": nom_sortie,
        "warnings": avertissements,
        "summary": resume,
    }


def _hankel_gap(r: Any, f: Any, projection: Any, dr: float) -> float:
    """Ecart relatif entre `F{A{f}}` et `H0{f}`, sur la moitie basse du spectre."""
    import numpy as np

    k = 2.0 * np.pi * np.fft.rfftfreq(r.size, dr)
    # `P(y)` est paire : son integrale sur R vaut exactement deux fois celle sur
    # R+, et la partie reelle de l'integrale a un cote donne le cosinus.
    par_fourier = 2.0 * np.real(_integral_dft(projection, dr, r.size))
    par_hankel = _hankel_zero(r, f, k)

    # La comparaison ne porte que sur la bande ou la transformee vaut encore
    # quelque chose. Au-dela, les deux quadratures approchent zero et leur ecart
    # relatif ne mesure plus que l'arrondi -- un chiffre impressionnant et vide.
    echelle = float(np.max(np.abs(par_hankel))) or 1.0
    utile = np.abs(par_hankel) >= 1e-3 * echelle
    if not np.any(utile):
        return 0.0
    return float(np.max(np.abs(par_fourier[utile] - par_hankel[utile]))) / echelle


# --------------------------------------------------------------- les classes


class Transformation:
    """Contrat commun aux trois transformees (to_do §3.2) : `preparer()` puis
    `calculer()`, encadres par `verifier()`.

    `preparer()` delegue au pretraitement commun, avec la DQC de base
    (`SeuilsSignal`) ; seul le comportement de repli sur un pas irregulier
    change d'une classe a l'autre (`reechantillonne`). Chaque garde-fou propre
    a une classe est une **methode publique et autonome**, appelee avant le
    calcul plutot que noyee dedans -- c'est ce qui permet a la fonction de
    transfert de reutiliser celui de Laplace au lieu de le reecrire.

    Aucune methode n'accepte de fonction : fenetres, detrends, methodes sont
    des catalogues fermes, verifies par nom.
    """

    kind: ClassVar[str] = ""
    #: Reechantillonner un pas irregulier (en l'annoncant) plutot que refuser.
    reechantillonne: ClassVar[bool] = True

    def options_par_defaut(self) -> dict[str, Any]:
        """Les options que cette transformee impose sauf demande explicite."""
        return {}

    def verifier(self, options: dict[str, Any]) -> None:
        """Garde-fous propres, avant tout calcul. Rien pour la base."""

    def preparer(
        self, x: Any, y: Any, options: dict[str, Any], seuils: SeuilsSignal
    ) -> SignalPreparation:
        return prepare_signal(
            x, y, options, allow_resample=self.reechantillonne, seuils=seuils
        )

    def calculer(
        self, prep: SignalPreparation, options: dict[str, Any], *, sigma_count: int
    ) -> dict[str, Any]:
        raise NotImplementedError

    def executer(
        self,
        x: Any,
        y: Any,
        options: dict[str, Any] | None = None,
        *,
        seuils: SeuilsSignal | None = None,
        sigma_count: int = 5,
    ) -> tuple[SignalPreparation, dict[str, Any]]:
        """Options par defaut, garde-fous, pretraitement, calcul -- dans cet ordre."""
        reglages = {**self.options_par_defaut(), **dict(options or {})}
        self.verifier(reglages)
        prep = self.preparer(x, y, reglages, seuils or SeuilsSignal())
        resultat = self.calculer(prep, reglages, sigma_count=sigma_count)
        resultat.setdefault("warnings", [])
        resultat["warnings"] = [*prep.warnings, *resultat["warnings"]]
        resultat["preparation"] = prep.to_dict()
        return prep, resultat


class FourierTransformation(Transformation):
    """Aucun garde-fou propre au-dela de la base."""

    kind = "fourier"

    def calculer(
        self, prep: SignalPreparation, options: dict[str, Any], *, sigma_count: int
    ) -> dict[str, Any]:
        return fourier_transform(prep, options)


class LaplaceTransformation(Transformation):
    """Porte le garde-fou `sigma >= 0`, reutilise par la fonction de transfert."""

    kind = "laplace"

    @staticmethod
    def verifier_sigma(
        sigmas: list[float], *, allow_negative: bool, duree: float | None
    ) -> list[str]:
        """Refuse `sigma < 0` par defaut ; rend l'avertissement s'il est force.

        La seule ecriture de la regle dans le module : la transformee de Laplace
        et la fonction de transfert l'appellent toutes deux. L'enregistrement
        s'arrete a T ; `e^{-sigma t}` avec `sigma < 0` amplifie la queue
        manquante au lieu de l'attenuer, et le resultat peut etre faux d'un
        ordre de grandeur sans que rien ne le signale.
        """
        negatifs = [s for s in sigmas if s < 0]
        if not negatifs:
            return []
        valeurs = ", ".join(f"{s:g}" for s in negatifs)
        fin = f"T = {duree:.6g}" if duree is not None else "la duree enregistree"
        if not allow_negative:
            raise _refuser(
                f"sigma < 0 demande ({valeurs}), et refuse par defaut. L'enregistrement "
                f"s'arrete a {fin} : la queue manquante, qu'un sigma positif attenue, se "
                "trouve au contraire amplifiee par e^{-sigma t} avec sigma < 0. Le "
                "resultat peut etre faux d'un ordre de grandeur sans que rien ne le "
                "signale.",
                hint="Passe `allow_negative_sigma: true` si tu sais que le signal est "
                "reellement nul apres la fin de l'enregistrement ; le rapport portera "
                "alors un avertissement.",
            )
        return [
            f"SIGMA NEGATIF : {valeurs}. La troncature de l'enregistrement a {fin} est "
            "amplifiee, pas attenuee. Ne lis ces courbes que si le signal est "
            "reellement nul au-dela."
        ]

    def calculer(
        self, prep: SignalPreparation, options: dict[str, Any], *, sigma_count: int
    ) -> dict[str, Any]:
        return laplace_transform(prep, options, sigma_count=sigma_count)


class AbelTransformation(Transformation):
    """Porte la direction obligatoire et le controle radial ; ne fenetre pas.

    Un profil radial est une mesure spatiale : le reechantillonner inventerait
    de la matiere entre deux rayons, et le fenetrer deformerait la projection.
    Ces choix appartiennent a cette classe, pas a un aiguillage externe.
    """

    kind = "abel"
    reechantillonne = False

    def options_par_defaut(self) -> dict[str, Any]:
        return {"window": "rect", "detrend": "none"}

    def verifier(self, options: dict[str, Any]) -> None:
        self.verifier_direction(options)

    @staticmethod
    def verifier_direction(options: dict[str, Any]) -> str:
        direction = options.get("direction")
        if direction not in ABEL_DIRECTIONS:
            raise _refuser(
                "`direction` est obligatoire pour Abel et vaut "
                f"{', '.join(ABEL_DIRECTIONS)} -- 'forward' projette un profil radial "
                "f(r) vers P(y), 'inverse' remonte d'une projection mesuree vers le "
                "profil. Le module ne devine pas : les deux donnent un resultat "
                "d'allure plausible et un seul repond a la question posee."
            )
        return str(direction)

    @staticmethod
    def verifier_rayon(r: Any) -> float:
        """Un rayon ne peut pas etre negatif. La regularite du pas a deja ete
        exigee par le pretraitement, qui refuse de reechantillonner ici."""
        import numpy as np

        if np.any(r < 0):
            raise _refuser(
                "La transformee d'Abel suppose une symetrie de revolution : l'abscisse "
                "est un rayon, elle ne peut pas etre negative. "
                f"Minimum trouve : {float(np.min(r)):.6g}.",
                hint="Prepare le jeu avec un filtre `>= 0` sur la colonne d'abscisse, ou "
                "choisis la colonne qui porte reellement le rayon. Sur un profil mesure "
                "de part et d'autre du centre, ne garde qu'une moitie.",
            )
        return float(np.median(np.diff(r)))

    def calculer(
        self, prep: SignalPreparation, options: dict[str, Any], *, sigma_count: int
    ) -> dict[str, Any]:
        return abel_transform(prep, options)


#: Le catalogue ferme : trois transformees, pas une de plus.
TRANSFORMATIONS: dict[str, type[Transformation]] = {
    classe.kind: classe
    for classe in (FourierTransformation, LaplaceTransformation, AbelTransformation)
}


def transformation(kind: str) -> Transformation:
    if kind not in TRANSFORMATIONS:
        raise _refuser(
            f"Transformee '{kind}' inconnue. Valeurs acceptees : {', '.join(TRANSFORM_KINDS)}."
        )
    return TRANSFORMATIONS[kind]()


@dataclass(frozen=True)
class ResultatTransformee:
    """Le resultat d'une transformee dans un plan. Aucune transition d'etat."""

    nom: str
    kind: str
    signal: str
    abscisse: str
    resultat: dict[str, Any]
    seuils: SeuilsSignal
    options: dict[str, Any]
    duree_s: float = 0.0
    #: La preparation du signal, que la figure trace (signal, fenetre).
    prep: SignalPreparation | None = None
    unite_signal: str = ""
    unite_abscisse: str = ""

    def resume_agent(self) -> dict[str, Any]:
        resume: dict[str, Any] = {
            "kind": self.kind,
            "signal": self.signal,
            "abscissa": self.abscisse,
            **self.resultat["summary"],
            "preparation": self.resultat["preparation"],
            "dqc": self.seuils.to_dict(),
        }
        # Cles conditionnelles (§2.4, regle 2) : elles n'existent qu'en Prony.
        if self.resultat.get("poles"):
            resume["poles"] = self.resultat["poles"]
            resume["residues"] = self.resultat["residues"]
        return resume

    def explain(self) -> list[str]:
        prep = self.resultat["preparation"]
        phrases = [
            f"Transformee de {self.kind} de '{self.signal}' en fonction de "
            f"'{self.abscisse}' : {prep['n']} points, pas {prep['dt']}, fenetre "
            f"{prep['window']}, detrend {prep['detrend']}."
        ]
        if prep["steps"]:
            phrases.append("Pretraitement applique : " + "; ".join(prep["steps"]) + ".")
        return phrases

    def report(self) -> dict[str, Any]:
        return {
            "resume": self.resume_agent(),
            "explication": self.explain(),
            "candidats": None,
            "settings": {**self.options, "dqc": self.seuils.to_dict()},
            "warnings": list(self.resultat.get("warnings") or []),
        }

    def rapporter(self, document: Any, *, theme: str, plotly_js: str) -> None:
        """La figure de la transformee, que ce domaine n'avait jamais portee
        dans un document -- seulement dans un fichier a part (§3.6)."""
        from .report import Rubriques, rapporter_transformee

        rapporter_transformee(
            document,
            self.prep,
            self.resultat,
            rubriques=Rubriques.pour_etape(self.nom),
            signal={"name": self.signal, "unit": self.unite_signal},
            abscisse={"name": self.abscisse, "unit": self.unite_abscisse},
            options=self.options,
            explication=self.explain(),
            theme=theme,
            plotly_js=plotly_js,
        )


def transform(
    x: Any,
    y: Any,
    kind: str,
    options: dict[str, Any] | None = None,
    *,
    sigma_count: int = 5,
    seuils: SeuilsSignal | None = None,
) -> tuple[SignalPreparation, dict[str, Any]]:
    """Point d'entree unique : la classe de la transformee demandee."""
    return transformation(kind).executer(
        x, y, options, seuils=seuils, sigma_count=sigma_count
    )
