"""Moindres carres, statistiques exactes, et selection de modele.

Le modele est lineaire en ses coefficients : `y = b0 + somme b_j . v_j`, ou les
`v_j` sont les variables construites par `features.py`. C'est ce qui permet une
resolution exacte par decomposition QR et des statistiques exactes plutot
qu'approchees.

Quatre garde-fous portent ce fichier, et aucun n'est cosmetique :

* **le nombre de termes est borne par les donnees**, `k_max = n // obs_per_term`
  plafonne. Sous 20 observations, aucune selection de modele n'est defendable et
  le module refuse plutot que de rendre un resultat qui aurait l'air d'en etre
  un ;
* **un modele comportant un terme negligeable est ecarte**, meme s'il a le
  meilleur `R^2`. Trois criteres l'attrapent : terme indistinguable de zero,
  terme significatif mais sans effet utile, terme redondant avec les autres. Le
  modele retenu n'est donc pas le meilleur en `R^2` : c'est le meilleur parmi
  ceux dont chaque terme se justifie, et le rapport montre les deux ;
* **les decoupes de validation croisee sont creees une fois et partagees**.
  Comparer deux modeles sur des decoupes differentes ne compare rien ;
* **le criblage est calcule sur toutes les donnees.** C'est une fuite, legere
  mais reelle : le `RMSE_cv` en est optimiste. Elle est ecrite dans le resultat
  plutot que passee sous silence, et `nested_cv` permet de la mesurer.
"""

from __future__ import annotations

import hashlib
import itertools
import math
from dataclasses import dataclass, field
from typing import Any

from ..errors import AnalysisError
from .dataset import SEUIL_MANQUANTS, SEUIL_REDONDANCE, diagnostiquer_colonnes
from .features import add_crossings, build_features, screen_univariate
from .nombres import arrondir

#: Sous ce nombre d'observations, aucune selection de modele ne tient.
MIN_OBSERVATIONS = 20

#: Nombre de conditionnement au-dela duquel la matrice est jugee colineaire et
#: le modele rejete sans meme calculer ses statistiques.
MAX_CONDITION_NUMBER = 1e10

#: Ecart d'AICc en dessous duquel deux modeles sont juges equivalents.
AICC_TIE = 2.0

#: Au-dela, la validation croisee n'est faite que sur les survivants les mieux
#: classes. Elle ne sert qu'a departager des modeles proches et a nourrir le
#: rapport : la calculer sur cent mille modeles rejetes couterait des minutes
#: pour un chiffre que personne ne lira.
MAX_CV_MODELS = 2000

#: Shapiro-Wilk perd son sens au-dela de quelques milliers de points.
MAX_SHAPIRO = 5000

REJECT_REASONS: tuple[str, ...] = ("p-value", "effet", "redondance", "colinearite")


@dataclass
class ModelFit:
    """Un modele ajuste : ses coefficients, ses statistiques, et son sort.

    **Son sort ne se change que par `ecarter()`** (to_do_analysis_refonte.md
    §3.7). `status`, `reject_reason` et `reject_term` se lisent comme avant,
    mais ne s'affectent plus : une affectation directe -- y compris a distance,
    sur un element d'une liste qu'on n'a pas produite -- leve `AttributeError`.
    La construction reste ouverte (`_status=...`) : un echec d'ajustement et
    les fixtures de test la font legitimement.
    """

    terms: tuple[str, ...]
    n: int
    coefficients: list[float] = field(default_factory=list)
    std_errors: list[float] = field(default_factory=list)
    t_values: list[float] = field(default_factory=list)
    p_values: list[float] = field(default_factory=list)
    ci_low: list[float] = field(default_factory=list)
    ci_high: list[float] = field(default_factory=list)
    standardized: list[float] = field(default_factory=list)
    vif: list[float] = field(default_factory=list)
    r2: float = 0.0
    r2_adj: float = 0.0
    f_stat: float = 0.0
    f_pvalue: float = 1.0
    rmse: float = 0.0
    mae: float = 0.0
    aic: float = 0.0
    aicc: float = 0.0
    bic: float = 0.0
    durbin_watson: float = 0.0
    shapiro_p: float | None = None
    breusch_pagan_p: float | None = None
    rmse_cv: float | None = None
    rmse_cv_std: float | None = None
    condition_number: float = 0.0
    _status: str = "retenu"
    _reject_reason: str = ""
    _reject_term: str = ""
    akaike_weight: float | None = None

    @property
    def k(self) -> int:
        return len(self.terms)

    @property
    def status(self) -> str:
        return self._status

    @property
    def reject_reason(self) -> str:
        return self._reject_reason

    @property
    def reject_term(self) -> str:
        return self._reject_term

    def ecarter(self, motif: str, terme: str = "") -> None:
        """La seule transition d'etat : `retenu` -> `ecarte`, motif du catalogue.

        Un modele deja ecarte ne l'est pas une seconde fois : son premier motif
        est celui qui a decide, et l'ecraser ferait mentir le rapport.
        """
        if motif not in REJECT_REASONS:
            raise ValueError(
                f"Motif de rejet inconnu : {motif!r}. Motifs : {', '.join(REJECT_REASONS)}."
            )
        if self._status == "ecarte":
            raise ValueError(
                f"Modele {self.terms} deja ecarte pour {self._reject_reason!r} : un second "
                "motif ecraserait celui qui a decide."
            )
        self._status = "ecarte"
        self._reject_reason = motif
        self._reject_term = terme

    def to_dict(self, *, complet: bool = True) -> dict[str, Any]:
        base: dict[str, Any] = {
            "terms": list(self.terms),
            "k": self.k,
            "status": self.status,
            "reject_reason": self.reject_reason,
            "reject_term": self.reject_term,
            "aicc": _r(self.aicc),
            "r2_adj": _r(self.r2_adj),
            "rmse_cv": _r(self.rmse_cv),
            "akaike_weight": _r(self.akaike_weight),
        }
        if not complet:
            return base
        base.update(
            {
                "coefficients": [_r(c) for c in self.coefficients],
                "std_errors": [_r(c) for c in self.std_errors],
                "t_values": [_r(c) for c in self.t_values],
                "p_values": [_r(c) for c in self.p_values],
                "ci_low": [_r(c) for c in self.ci_low],
                "ci_high": [_r(c) for c in self.ci_high],
                "standardized": [_r(c) for c in self.standardized],
                "vif": [_r(c) for c in self.vif],
                "r2": _r(self.r2),
                "f_stat": _r(self.f_stat),
                "f_pvalue": _r(self.f_pvalue),
                "rmse": _r(self.rmse),
                "mae": _r(self.mae),
                "aic": _r(self.aic),
                "bic": _r(self.bic),
                "durbin_watson": _r(self.durbin_watson),
                "shapiro_p": _r(self.shapiro_p),
                "breusch_pagan_p": _r(self.breusch_pagan_p),
                "rmse_cv_std": _r(self.rmse_cv_std),
                "condition_number": _r(self.condition_number),
                "n": self.n,
            }
        )
        return base


def _r(valeur: Any, chiffres: int = 10) -> float | None:
    """L'arrondi du module (`nombres.arrondir`), a dix chiffres par defaut."""
    return arrondir(valeur, chiffres)


# ------------------------------------------------------------------ etape C


def k_max_rule(n_effectif: int, obs_per_term: int, max_terms: int) -> tuple[int, str]:
    """`k_max = max(1, min(max_terms, n // obs_per_term))`, avec sa justification.

    La regle rend concrete l'exigence « tres faible devant le nombre de
    valeurs ». La phrase qui l'accompagne est reprise telle quelle dans le
    rapport : un plafond sans son calcul n'est pas verifiable.
    """
    brut = n_effectif // obs_per_term
    k = max(1, min(max_terms, brut))
    regle = (
        f"k_max = max(1, min({max_terms}, {n_effectif} // {obs_per_term})) "
        f"= max(1, min({max_terms}, {brut})) = {k}, soit un terme pour "
        f"{obs_per_term} observations."
    )
    return k, regle


def _verifier_taille(n_effectif: int) -> None:
    if n_effectif < MIN_OBSERVATIONS:
        raise AnalysisError(
            f"{n_effectif} observation(s) completes : aucune selection de modele n'est "
            f"defendable sous {MIN_OBSERVATIONS}. Avec si peu de lignes, le meilleur "
            "modele trouve decrit le bruit de l'echantillon, pas le phenomene.",
            hint="Fournis davantage de donnees, ou fixe les variables a la main et "
            "utilise le modele comme une description, pas comme une selection.",
        )


# ------------------------------------------------------------------ decoupes


def build_folds(n: int, cv_folds: int, cv_repeats: int, seed: int) -> list[tuple[Any, Any]]:
    """Decoupes de validation croisee, creees **une fois** pour tous les modeles.

    Comparer deux modeles sur des decoupes differentes ne compare rien : l'ecart
    mesure alors la chance du tirage autant que la qualite des modeles.
    """
    from sklearn.model_selection import RepeatedKFold

    decoupe = RepeatedKFold(n_splits=cv_folds, n_repeats=cv_repeats, random_state=seed)
    return [(train, test) for train, test in decoupe.split(range(n))]


def folds_fingerprint(folds: list[tuple[Any, Any]]) -> str:
    """Empreinte des decoupes, pour prouver qu'elles sont bien les memes partout."""
    digest = hashlib.sha256()
    for _, test in folds:
        digest.update(bytes(str(list(map(int, test))), "utf-8"))
    return digest.hexdigest()[:16]


# ------------------------------------------------------------------ ajustement


def _design(frame: Any, termes: tuple[str, ...], np: Any) -> Any:
    """Matrice de conception, constante en premiere colonne."""
    colonnes = [np.ones(len(frame))]
    colonnes.extend(frame[t].to_numpy(dtype="float64") for t in termes)
    return np.column_stack(colonnes)


def _ols(x: Any, y: Any, np: Any) -> tuple[Any, Any, float]:
    """Moindres carres par QR. Renvoie `beta`, `(X'X)^-1` et le conditionnement.

    `X'X = R'R`, donc `(X'X)^-1 = R^-1 R^-T` : la QR donne la matrice de
    covariance sans jamais former `X'X`, dont le conditionnement serait le carre
    de celui de `X`.
    """
    conditionnement = float(np.linalg.cond(x))
    if not math.isfinite(conditionnement) or conditionnement > MAX_CONDITION_NUMBER:
        return None, None, conditionnement

    q, r = np.linalg.qr(x)
    try:
        r_inv = np.linalg.inv(r)
    except np.linalg.LinAlgError:
        return None, None, float("inf")
    beta = r_inv @ (q.T @ y)
    return beta, r_inv @ r_inv.T, conditionnement


def fit_model(
    frame: Any,
    y: Any,
    termes: tuple[str, ...],
    *,
    poids: Any | None = None,
) -> ModelFit:
    """Ajuste un modele et calcule toutes ses statistiques, a la main.

    Aucune dependance a statsmodels : les grandeurs demandees tiennent en une
    page de numpy et de `scipy.stats`, et les ecrire ici rend verifiable ce qui
    est calcule.
    """
    import numpy as np
    from scipy import stats

    n = len(y)
    k = len(termes)
    modele = ModelFit(terms=termes, n=n)

    x = _design(frame, termes, np)
    yy = np.asarray(y, dtype="float64")
    if poids is not None:
        racine = np.sqrt(np.asarray(poids, dtype="float64"))
        x = x * racine[:, None]
        yy = yy * racine

    ddl = n - k - 1
    if ddl <= 0:
        modele.ecarter("colinearite")
        modele.condition_number = float("inf")
        return modele

    beta, xtx_inv, conditionnement = _ols(x, yy, np)
    modele.condition_number = conditionnement
    if beta is None:
        modele.ecarter("colinearite")
        return modele

    prediction = x @ beta
    residus = yy - prediction
    rss = float(residus @ residus)
    tss = float(np.sum((yy - np.mean(yy)) ** 2))
    if tss <= 0:
        modele.ecarter("colinearite")
        return modele

    sigma2 = rss / ddl
    variances = np.maximum(sigma2 * np.diag(xtx_inv), 0.0)
    se = np.sqrt(variances)
    with np.errstate(divide="ignore", invalid="ignore"):
        t_values = np.where(se > 0, beta / se, 0.0)
    p_values = 2.0 * stats.t.sf(np.abs(t_values), ddl)
    t_critique = float(stats.t.ppf(0.975, ddl))

    ecart_y = float(np.std(yy))
    standardises = [0.0]
    for indice, terme in enumerate(termes, start=1):
        ecart_x = float(np.std(frame[terme].to_numpy(dtype="float64")))
        standardises.append(beta[indice] * ecart_x / ecart_y if ecart_y > 0 else 0.0)

    modele.coefficients = [float(v) for v in beta]
    modele.std_errors = [float(v) for v in se]
    modele.t_values = [float(v) for v in t_values]
    modele.p_values = [float(v) for v in p_values]
    modele.ci_low = [float(b - t_critique * s) for b, s in zip(beta, se, strict=True)]
    modele.ci_high = [float(b + t_critique * s) for b, s in zip(beta, se, strict=True)]
    modele.standardized = standardises
    modele.vif = _vif(frame, termes, np)

    modele.r2 = 1.0 - rss / tss
    modele.r2_adj = 1.0 - (1.0 - modele.r2) * (n - 1) / ddl
    modele.f_stat = ((tss - rss) / k) / sigma2 if k > 0 and sigma2 > 0 else 0.0
    modele.f_pvalue = float(stats.f.sf(modele.f_stat, k, ddl)) if k > 0 else 1.0
    modele.rmse = math.sqrt(rss / n)
    modele.mae = float(np.mean(np.abs(residus)))

    # AIC des moindres carres : `n ln(RSS/n) + 2(k+1)`. La correction de l'AICc
    # est celle de la specification, exprimee en nombre de termes.
    modele.aic = n * math.log(rss / n) + 2.0 * (k + 1) if rss > 0 else -math.inf
    modele.aicc = modele.aic + (2.0 * k * (k + 1) / ddl if ddl > 0 else math.inf)
    modele.bic = n * math.log(rss / n) + math.log(n) * (k + 1) if rss > 0 else -math.inf

    modele.durbin_watson = float(np.sum(np.diff(residus) ** 2) / rss) if rss > 0 else 0.0
    modele.shapiro_p = _shapiro(residus, np, stats)
    modele.breusch_pagan_p = _breusch_pagan(x, residus, n, k, np, stats)
    return modele


def _vif(frame: Any, termes: tuple[str, ...], np: Any) -> list[float]:
    """Facteurs d'inflation de variance, par inversion de la matrice de correlation.

    `VIF_j` est le terme diagonal de l'inverse de la matrice de correlation des
    regresseurs : une seule inversion de taille `k`, au lieu de `k` regressions
    auxiliaires.
    """
    if not termes:
        return [0.0]
    matrice = np.column_stack([frame[t].to_numpy(dtype="float64") for t in termes])
    if matrice.shape[1] == 1:
        return [0.0, 1.0]
    with np.errstate(divide="ignore", invalid="ignore"):
        correlations = np.corrcoef(matrice, rowvar=False)
    correlations = np.nan_to_num(correlations, nan=0.0)
    try:
        inverse = np.linalg.inv(correlations)
    except np.linalg.LinAlgError:
        return [0.0, *[float("inf")] * len(termes)]
    return [0.0, *[float(v) for v in np.diag(inverse)]]


def _shapiro(residus: Any, np: Any, stats: Any) -> float | None:
    """Normalite des residus. Au-dela de quelques milliers de points, le test
    rejette tout et n'apprend plus rien : on prend un echantillon."""
    if residus.size < 3:
        return None
    echantillon = residus
    if residus.size > MAX_SHAPIRO:
        echantillon = np.random.default_rng(0).choice(residus, MAX_SHAPIRO, replace=False)
    try:
        return float(stats.shapiro(echantillon).pvalue)
    except (ValueError, TypeError):
        return None


def _breusch_pagan(x: Any, residus: Any, n: int, k: int, np: Any, stats: Any) -> float | None:
    """Heteroscedasticite : regression des residus au carre sur les regresseurs.

    La statistique `n . R^2` de cette regression auxiliaire suit un `chi2(k)`.
    """
    if k == 0:
        return None
    carres = residus**2
    try:
        beta, *_ = np.linalg.lstsq(x, carres, rcond=None)
    except np.linalg.LinAlgError:
        return None
    prediction = x @ beta
    tss = float(np.sum((carres - np.mean(carres)) ** 2))
    if tss <= 0:
        return None
    r2 = 1.0 - float(np.sum((carres - prediction) ** 2)) / tss
    return float(stats.chi2.sf(n * max(r2, 0.0), k))


# --------------------------------------------------------------- etape E


def evaluate_negligible(
    modele: ModelFit,
    frame: Any,
    y: Any,
    *,
    alpha: float,
    beta_min: float,
    delta_r2_min: float,
    poids: Any | None = None,
) -> None:
    """Marque le modele ecarte s'il comporte au moins un terme negligeable.

    Trois criteres, dont **un seul suffit**. Ils attrapent trois defauts
    differents : un terme indistinguable de zero, un terme significatif mais
    sans effet utile, et un terme dont les autres font deja le travail. Le
    troisieme est le plus couteux -- il demande de reajuster le modele prive de
    ce terme -- et il est donc verifie en dernier.
    """
    if modele.status == "ecarte":
        return

    for indice, terme in enumerate(modele.terms, start=1):
        if modele.p_values[indice] > alpha:
            modele.ecarter("p-value", terme)
            return
        if abs(modele.standardized[indice]) < beta_min:
            modele.ecarter("effet", terme)
            return

    if modele.k <= 1:
        return
    for terme in modele.terms:
        reduits = tuple(t for t in modele.terms if t != terme)
        sans = fit_model(frame, y, reduits, poids=poids)
        if sans.status == "ecarte":
            continue
        if modele.r2_adj - sans.r2_adj < delta_r2_min:
            modele.ecarter("redondance", terme)
            return


# ------------------------------------------------------- etape D : enumeration


def count_subsets(p: int, k_max: int) -> int:
    return sum(math.comb(p, k) for k in range(1, min(k_max, p) + 1))


def _exhaustive(noms: list[str], k_max: int):
    """Tous les sous-ensembles, termes tries pour que deux executions coincident."""
    for k in range(1, min(k_max, len(noms)) + 1):
        for combinaison in itertools.combinations(noms, k):
            yield tuple(sorted(combinaison))


# ------------------------------------------------------- validation croisee


def cross_validate(
    frame: Any,
    y: Any,
    termes: tuple[str, ...],
    folds: list[tuple[Any, Any]],
    cv_repeats: int,
    poids: Any | None = None,
) -> tuple[float | None, float | None]:
    """`RMSE` de validation croisee sur les decoupes partagees.

    L'ecart-type rendu est celui **entre repetitions**, non entre plis : c'est
    lui qui dit si le classement resisterait a un autre tirage.
    """
    import numpy as np

    n_folds = len(folds) // max(cv_repeats, 1)
    erreurs: list[float] = []
    for train, test in folds:
        x_train = _design(frame.iloc[train], termes, np)
        x_test = _design(frame.iloc[test], termes, np)
        y_train = np.asarray(y, dtype="float64")[train]
        y_test = np.asarray(y, dtype="float64")[test]
        if poids is not None:
            racine = np.sqrt(np.asarray(poids, dtype="float64")[train])
            x_train = x_train * racine[:, None]
            y_train = y_train * racine
        try:
            beta, *_ = np.linalg.lstsq(x_train, y_train, rcond=None)
        except np.linalg.LinAlgError:
            return None, None
        residus = y_test - x_test @ beta
        erreurs.append(float(np.sqrt(np.mean(residus**2))))

    if not erreurs:
        return None, None
    tableau = np.asarray(erreurs, dtype="float64")
    moyenne = float(np.mean(tableau))
    if n_folds > 0 and len(erreurs) % n_folds == 0:
        par_repetition = tableau.reshape(-1, n_folds).mean(axis=1)
        return moyenne, float(np.std(par_repetition))
    return moyenne, float(np.std(tableau))


# ------------------------------------------------------------ etape F : choix


def akaike_weights(modeles: list[ModelFit]) -> list[float]:
    """Poids d'Akaike : « a quel point le premier est meilleur que le deuxieme ».

    C'est la grandeur que l'explication automatique doit citer. Un ecart d'AICc
    seul ne dit rien a qui ne connait pas l'echelle ; un poids de 0,72 contre
    0,21 se lit sans decodeur.
    """
    if not modeles:
        return []
    meilleur = min(m.aicc for m in modeles)
    bruts = [math.exp(-(m.aicc - meilleur) / 2.0) for m in modeles]
    total = sum(bruts)
    return [b / total for b in bruts] if total > 0 else [0.0] * len(modeles)


def select_best(survivants: list[ModelFit]) -> ModelFit | None:
    """AICc, puis `RMSE_cv`, puis le moins de termes, puis l'ordre alphabetique.

    Le dernier critere n'a aucune vertu statistique : il garantit le
    determinisme. Deux executions identiques doivent rendre le meme modele, y
    compris quand deux candidats sont rigoureusement equivalents.
    """
    if not survivants:
        return None
    meilleur = min(survivants, key=lambda m: m.aicc)
    proches = [m for m in survivants if m.aicc - meilleur.aicc < AICC_TIE]
    return min(
        proches,
        key=lambda m: (
            m.rmse_cv if m.rmse_cv is not None else math.inf,
            m.k,
            m.terms,
        ),
    )


# ---------------------------------------------------------------- orchestration


#: Les deux postures de la DQC sur un meme diagnostic.
POSTURES_DQC: tuple[str, ...] = ("decrire", "filtrer")

#: Criteres que la posture « filtrer » applique. La quasi-constance n'en est
#: pas : une indicatrice 0/1 a deux valeurs et reste un regresseur legitime.
#: Elle est signalee, jamais retiree.
_CRITERES_FILTRES = frozenset({"constante", "manquants"})


@dataclass(frozen=True)
class SeuilsRegression:
    """La DQC de la regression : deux seuils nommes, deux postures.

    Le calcul est celui de `describe_dataset()` -- constance, quasi-constance,
    part de manquants, redondance par paire (`dataset.diagnostiquer_colonnes`)
    --, restreint aux colonnes d'entree candidates. La posture ne change que
    ce qu'on fait du resultat :

    * `decrire` (defaut) : les verdicts sont rendus, rien n'est retire -- le
      comportement d'avant la refonte ;
    * `filtrer` : les colonnes constantes, trop lacunaires ou redondantes sont
      retirees **avant** la construction des variables, donc avant que la
      recherche ne les voie. D'une paire redondante, la seconde dans l'ordre
      des entrees part ; la premiere reste.

    Porte sur les **variables candidates**, jamais sur les termes d'un modele
    ajuste (c'est `evaluate_negligible()`), ni sur le volume d'observations
    (c'est `_verifier_taille()`).
    """

    max_missing_share: float = SEUIL_MANQUANTS
    max_abs_correlation: float = SEUIL_REDONDANCE
    posture: str = "decrire"

    def __post_init__(self) -> None:
        if self.posture not in POSTURES_DQC:
            raise AnalysisError(
                f"Posture de DQC inconnue : {self.posture!r}. Postures : "
                f"{', '.join(POSTURES_DQC)}."
            )
        if not 0.0 <= float(self.max_missing_share) <= 1.0:
            raise AnalysisError(
                f"`max_missing_share` doit etre entre 0 et 1, recu {self.max_missing_share!r}."
            )
        if not 0.0 < float(self.max_abs_correlation) <= 1.0:
            raise AnalysisError(
                "`max_abs_correlation` doit etre dans ]0, 1], recu "
                f"{self.max_abs_correlation!r}."
            )

    @classmethod
    def depuis_params(cls, brut: Any) -> SeuilsRegression:
        """Depuis le `params.dqc` d'une etape : cles fermees, types verifies."""
        if brut is None:
            return cls()
        if not isinstance(brut, dict):
            raise AnalysisError("`dqc` doit etre un objet.")
        admises = ("max_missing_share", "max_abs_correlation", "posture")
        inconnues = sorted(k for k in brut if k not in admises)
        if inconnues:
            raise AnalysisError(
                f"`dqc` : cle(s) non prevue(s) : {', '.join(inconnues)}. Cles admises : "
                f"{', '.join(admises)}."
            )
        try:
            return cls(
                max_missing_share=float(brut.get("max_missing_share", SEUIL_MANQUANTS)),
                max_abs_correlation=float(brut.get("max_abs_correlation", SEUIL_REDONDANCE)),
                posture=str(brut.get("posture", "decrire")),
            )
        except (TypeError, ValueError):
            raise AnalysisError("`dqc` : les seuils doivent etre des nombres.") from None

    def to_dict(self) -> dict[str, Any]:
        return {
            "posture": self.posture,
            "max_missing_share": self.max_missing_share,
            "max_abs_correlation": self.max_abs_correlation,
        }

    def appliquer(
        self, frame: Any, schema: dict[str, Any], entrees: list[str]
    ) -> tuple[list[str], dict[str, Any]]:
        """Les entrees gardees, et le compte rendu du diagnostic."""
        diagnostic = diagnostiquer_colonnes(
            frame,
            schema,
            colonnes=entrees,
            max_missing_share=self.max_missing_share,
            max_abs_correlation=self.max_abs_correlation,
        )
        retirees: list[dict[str, str]] = []
        if self.posture == "filtrer":
            ecartees: dict[str, str] = {}
            for verdict in diagnostic["a_ecarter"]:
                if verdict["critere"] in _CRITERES_FILTRES:
                    ecartees.setdefault(verdict["colonne"], verdict["motif"])
            rang = {nom: i for i, nom in enumerate(entrees)}
            for paire in sorted(
                diagnostic["redondantes"],
                key=lambda p: (rang.get(p["a"], 0), rang.get(p["b"], 0)),
            ):
                a, b = paire["a"], paire["b"]
                if a in ecartees or b in ecartees:
                    continue
                seconde, premiere = (b, a) if rang.get(a, 0) <= rang.get(b, 0) else (a, b)
                ecartees[seconde] = f"redondante avec {premiere} (r = {paire['pearson']})"
            retirees = [{"colonne": n, "motif": m} for n, m in ecartees.items()]
            gardees = [n for n in entrees if n not in ecartees]
        else:
            gardees = list(entrees)
        return gardees, {
            **self.to_dict(),
            "signalees": diagnostic["a_ecarter"],
            "redondantes": diagnostic["redondantes"],
            "retirees": retirees,
        }


@dataclass(frozen=True)
class OperationRegression:
    """REGRESS : l'operation de la regression, et le seul endroit qui enchaine
    ses briques (to_do_analysis_refonte.md §3.1).

    L'ordre porte les garanties : DQC sur les candidates, construction des
    variables (CALCULATE, aveugle a la cible), puis le ballet a trois temps
    propre a REGRESS -- cribler, restreindre les croisements par ce criblage,
    cribler a nouveau --, puis la recherche. Les briques restent des fonctions
    libres ; cet objet ne porte que la declaration, jamais un chemin.
    """

    target: str
    inputs: tuple[str, ...] = ()
    options: dict[str, Any] = field(default_factory=dict)
    reglages: dict[str, Any] = field(default_factory=dict)
    seuils: SeuilsRegression = field(default_factory=SeuilsRegression)

    def executer(
        self,
        frame: Any,
        schema: dict[str, Any],
        *,
        nom: str = "regression",
        max_plotted_models: int = 20,
    ) -> Any:
        import time

        debut = time.monotonic()
        resultat = _chaine_regression(
            frame, schema, self.target, list(self.inputs), self.options, self.reglages, self.seuils
        )
        return ResultatRegression(
            nom=nom,
            resultat=resultat,
            duree_s=time.monotonic() - debut,
            max_plotted_models=max_plotted_models,
        )


@dataclass(frozen=True)
class ResultatRegression:
    """Le resultat d'une recherche de modele, et ce qu'il sait en dire.

    Satisfait le contrat d'etape du plan : `resume_agent()`, `report()`,
    `rapporter()`. Aucune transition d'etat apres construction.
    """

    nom: str
    resultat: dict[str, Any]
    duree_s: float = 0.0
    #: Nombre de modeles suivants dont le rapport montre les graphiques.
    max_plotted_models: int = 20

    @property
    def retenu(self) -> ModelFit | None:
        return self.resultat["best"]

    def resume_agent(self) -> dict[str, Any]:
        resultat = self.resultat
        retenu = self.retenu
        resume: dict[str, Any] = {
            "target": resultat["target"],
            "inputs": list(resultat["inputs"]),
            "n_effectif": resultat["n_effectif"],
            "k_max": resultat["k_max"],
            "k_max_rule": resultat["k_max_rule"],
            "features_built": resultat["features"]["built"],
            "features_crossed": resultat["features"]["crossed"],
            "models_evaluated": resultat["search"]["models_evaluated"],
            "exhaustive": resultat["search"]["exhaustive"],
            "survivors": len(resultat["survivors"]),
            "folds_fingerprint": resultat["folds_fingerprint"],
            "dqc": resultat["dqc"],
            "retenu": retenu.to_dict() if retenu else None,
        }
        if retenu is not None:
            complet = retenu.to_dict()
            for cle in ("terms", "coefficients", "p_values", "r2", "r2_adj", "rmse_cv", "aicc"):
                resume[cle] = complet[cle]
        return resume

    def report(self) -> dict[str, Any]:
        ecartes: dict[str, int] = {}
        for modele in self.resultat["models"]:
            if modele.status == "ecarte":
                ecartes[modele.reject_reason] = ecartes.get(modele.reject_reason, 0) + 1
        return {
            "resume": self.resume_agent(),
            "explication": explain(self.resultat, self.resultat["variables"]),
            "candidats": {
                "evalues": self.resultat["search"]["models_evaluated"],
                "retenus": len(self.resultat["survivors"]),
                "ecartes": ecartes,
            },
            "settings": {**self.resultat["settings"], "dqc": self.resultat["dqc"]["posture"]},
            "warnings": list(self.resultat["warnings"]),
        }

    def rapporter(self, document: Any, *, theme: str, plotly_js: str) -> None:
        """Le rendu de la regression, sous les rubriques de l'etape."""
        from .report import Rubriques, rapporter_regression

        rapporter_regression(
            document,
            self.resultat,
            rubriques=Rubriques.pour_etape(self.nom),
            theme=theme,
            plotly_js=plotly_js,
            max_plotted_models=self.max_plotted_models,
        )


def _chaine_regression(
    frame: Any,
    schema: dict[str, Any],
    target: str,
    inputs: list[str],
    options: dict[str, Any],
    reglages: dict[str, Any],
    seuils: SeuilsRegression,
) -> dict[str, Any]:
    import numpy as np
    import pandas as pd

    avertissements: list[str] = []
    colonnes = {c["name"]: c for c in schema["columns"]}
    if target not in colonnes:
        raise AnalysisError(
            f"Cible '{target}' absente du jeu. Colonnes : {', '.join(colonnes)}."
        )
    inconnues = [n for n in inputs if n not in colonnes]
    if inconnues:
        raise AnalysisError(
            f"Colonne(s) d'entree absente(s) du jeu : {', '.join(inconnues)}. Colonnes : "
            f"{', '.join(colonnes)}."
        )

    entrees = list(inputs) if inputs else _entrees_par_defaut(colonnes, target)
    if entrees:
        entrees, dqc = seuils.appliquer(frame, schema, entrees)
        for retiree in dqc["retirees"]:
            avertissements.append(
                f"DQC : '{retiree['colonne']}' retiree avant la construction des variables "
                f"({retiree['motif']})."
            )
    else:
        dqc = {**seuils.to_dict(), "signalees": [], "redondantes": [], "retirees": []}
    if not entrees:
        raise AnalysisError(
            f"Aucune colonne d'entree exploitable a cote de '{target}'. Il faut au "
            "moins une colonne numerique non constante"
            + (", et la DQC en posture « filtrer » les a toutes retirees." if dqc["retirees"] else "."),
            hint="Verifie le schema de la source, ou relache les seuils de `dqc`.",
        )

    features = build_features(
        frame,
        schema,
        entrees,
        functions=options.get("functions"),
        allow_shift=bool(options.get("allow_shift", False)),
    )
    avertissements.extend(features.warnings)
    if not features.variables:
        raise AnalysisError(
            "Aucune variable explicative n'a pu etre construite : toutes ont ete "
            "ecartees par leur domaine ou parce qu'elles sont constantes.",
            hint="Regarde le detail des rejets, ou active `allow_shift` si des colonnes "
            "sont negatives.",
        )

    cible = pd.to_numeric(frame[target], errors="coerce").to_numpy(dtype="float64")
    top = int(reglages["screen_top_features"])

    # Premier criblage : il ne sert qu'a decider *quelles* variables croiser
    # quand le budget de produits est depasse.
    pre_retenues, _ = screen_univariate(features, cible, top=top)
    deja_dit = len(features.warnings)
    add_crossings(
        features,
        max_order=int(options.get("max_interaction_order", 2)),
        retenues=pre_retenues,
        budget=10 * top,
    )
    avertissements.extend(features.warnings[deja_dit:])

    # Second criblage, apres croisements : les produits doivent concourir avec
    # les variables simples, pas s'y ajouter d'office.
    retenues, criblage = screen_univariate(features, cible, top=top)

    complet = features.frame[retenues].notna().all(axis=1) & pd.Series(
        np.isfinite(cible), index=features.frame.index
    )
    n_effectif = int(complet.sum())
    _verifier_taille(n_effectif)

    design = features.frame.loc[complet, retenues].reset_index(drop=True)
    y = cible[complet.to_numpy()]
    poids = _poids(frame, options.get("weights"), complet, np)

    k_max, regle = k_max_rule(
        n_effectif, int(reglages["obs_per_term"]), int(reglages["max_terms"])
    )

    total = count_subsets(len(retenues), k_max)
    recherche = str(options.get("search") or "auto")
    exhaustive = recherche != "beam" and total <= int(reglages["max_models"])

    folds = build_folds(
        n_effectif, int(reglages["cv_folds"]), int(reglages["cv_repeats"]), int(reglages["seed"])
    )

    modeles = rechercher(
        design,
        y,
        retenues,
        k_max,
        exhaustive=exhaustive,
        largeur=int(reglages["beam_width"]),
        poids=poids,
        reglages=reglages,
    )
    if not exhaustive:
        avertissements.append(
            f"RECHERCHE NON EXHAUSTIVE : {total} sous-ensembles possibles, au-dela du "
            f"plafond de {reglages['max_models']}. Une recherche par faisceau de largeur "
            f"{reglages['beam_width']} a examine {len(modeles)} modeles. L'optimum "
            "global n'est pas garanti."
        )

    _valider_les_survivants(design, y, modeles, poids, folds, int(reglages["cv_repeats"]))
    survivants = [m for m in modeles if m.status == "retenu"]
    retenu = select_best(survivants)

    if retenu is None:
        avertissements.append(
            "Aucun modele ne survit au rejet des termes negligeables : dans chaque "
            "combinaison essayee, au moins un terme est indistinguable de zero, sans "
            "effet utile, ou redondant. C'est un resultat, pas un echec -- il dit que "
            "ces variables n'expliquent pas la cible."
        )

    # Les poids d'Akaike se calculent sur les seuls survivants : ils repondent a
    # « lequel de ces modeles defendables croire », pas « lequel de tous ».
    poids_akaike = akaike_weights(survivants)
    for modele, poids_a in zip(survivants, poids_akaike, strict=True):
        modele.akaike_weight = poids_a

    return {
        "target": target,
        "inputs": entrees,
        "n_effectif": n_effectif,
        "k_max": k_max,
        "k_max_rule": regle,
        "features": {
            "built": len(features.variables),
            "crossed": sum(1 for v in features.variables if v.croisee),
            "rejected": features.rejected,
            "screened": retenues,
        },
        "screening": criblage,
        "search": {
            "exhaustive": exhaustive,
            "subsets_possible": total,
            "models_evaluated": len(modeles),
            "beam_width": None if exhaustive else int(reglages["beam_width"]),
        },
        "models": modeles,
        "survivors": survivants,
        "akaike_weights": poids_akaike,
        "best": retenu,
        "folds_fingerprint": folds_fingerprint(folds),
        "n_folds": len(folds),
        "settings": dict(reglages),
        "variables": {v.nom: v.to_dict() for v in features.variables},
        # La matrice et la cible remontent avec le resultat plutot que d'etre
        # recalculees par l'appelant : deux constructions separees des memes
        # variables finiraient par diverger, et le rapport tracerait alors autre
        # chose que ce qui a ete ajuste.
        "design": design,
        "y": y,
        "warnings": avertissements,
        "leak_note": (
            "Selection des variables non incluse dans la validation croisee : le "
            "criblage a ete calcule sur toutes les donnees, donc le RMSE_cv est "
            "optimiste. `nested_cv` mesure l'ampleur de cette fuite."
        ),
        "target_std": float(np.std(y)),
        "dqc": dqc,
    }


def explain(resultat: dict[str, Any], variables: dict[str, Any]) -> list[str]:
    """Gabarit rempli par les nombres reellement calcules.

    Pas de texte libre, pas d'appel a un modele de langage : chaque phrase cite
    une valeur presente dans le resultat, et un test verifie que les deux
    concordent. Une explication qui derive des chiffres qu'elle commente est
    pire qu'aucune explication.
    """
    modele: ModelFit | None = resultat["best"]
    infos = resultat["features"]
    recherche = resultat["search"]
    phrases: list[str] = []

    domaines = sum(1 for r in infos["rejected"] if r["reason"] == "domaine")
    phrases.append(
        f"{infos['built']} variables explicatives ont ete construites a partir de "
        f"{len(resultat['inputs'])} parametre(s) d'entree, dont {infos['crossed']} par "
        f"croisement. {domaines} ont ete ecartees parce que leur domaine de definition "
        f"ne tenait pas sur les donnees, {len(infos['rejected']) - domaines} pour une "
        "autre raison (constante, redondance, debordement)."
    )
    phrases.append(resultat["k_max_rule"])

    if recherche["exhaustive"]:
        phrases.append(
            f"La recherche a ete exhaustive : les {recherche['models_evaluated']} "
            "combinaisons possibles ont toutes ete ajustees."
        )
    else:
        phrases.append(
            f"La recherche n'a pas ete exhaustive : {recherche['subsets_possible']} "
            f"combinaisons etaient possibles, une recherche par faisceau de largeur "
            f"{recherche['beam_width']} en a examine {recherche['models_evaluated']}. "
            "L'optimum global n'est pas garanti."
        )

    motifs: dict[str, int] = {}
    for candidat in resultat["models"]:
        if candidat.status == "ecarte":
            motifs[candidat.reject_reason] = motifs.get(candidat.reject_reason, 0) + 1
    if motifs:
        detail = ", ".join(f"{n} pour {m}" for m, n in sorted(motifs.items()))
        phrases.append(
            f"{sum(motifs.values())} modeles ont ete ecartes parce qu'au moins un de "
            f"leurs termes est negligeable : {detail}. Le modele retenu n'est donc pas "
            "le meilleur en R2 -- c'est le meilleur parmi ceux dont chaque terme se "
            "justifie."
        )

    if modele is None:
        phrases.append(
            "Aucun modele ne survit a ce filtre. C'est un resultat : ces variables "
            "n'expliquent pas la cible d'une facon qui se defende."
        )
        return phrases

    formule = " + ".join(
        f"{modele.coefficients[i]:+.6g}.{t}" for i, t in enumerate(modele.terms, start=1)
    )
    phrases.append(
        f"Modele retenu : {resultat['target']} = {modele.coefficients[0]:.6g} {formule}. "
        f"R2 ajuste {modele.r2_adj:.4f}"
        + (
            f", RMSE de validation croisee {modele.rmse_cv:.6g}."
            if modele.rmse_cv is not None
            else "."
        )
    )

    suivants = [m for m in resultat["survivors"] if m is not modele]
    if suivants:
        second = min(suivants, key=lambda m: m.aicc)
        delta = second.aicc - modele.aicc
        poids = modele.akaike_weight or 0.0
        poids_second = second.akaike_weight or 0.0
        phrase = (
            f"Le suivant est distant de {delta:.2f} d'AICc "
            f"(poids d'Akaike {poids:.3f} contre {poids_second:.3f})."
        )
        if second.r2_adj > modele.r2_adj:
            ecart = 100.0 * (second.r2_adj - modele.r2_adj)
            phrase += (
                f" Il explique {ecart:.2f} point(s) de variance de plus avec "
                f"{second.k - modele.k:+d} terme(s), ce que l'AICc ne juge pas rentable."
            )
        phrases.append(phrase)

    contributions = sorted(
        (
            (abs(modele.standardized[i]), t, modele.standardized[i])
            for i, t in enumerate(modele.terms, start=1)
        ),
        reverse=True,
    )
    phrases.append(
        "Contribution de chaque terme, en coefficient standardise : "
        + ", ".join(f"{nom} {valeur:+.3f}" for _, nom, valeur in contributions)
        + "."
    )
    phrases.extend(reserves(modele, resultat))
    return phrases


def reserves(modele: ModelFit, resultat: dict[str, Any]) -> list[str]:
    """Les reserves, chacune n'apparaissant que si son test la declenche.

    Une liste de reserves systematiques ne se lit plus. Une reserve qui
    n'apparait que quand elle s'applique se lit.
    """
    sorties: list[str] = []
    vif_max = max(modele.vif[1:], default=0.0)
    if vif_max > 10:
        sorties.append(
            f"Colinearite residuelle : VIF maximal {vif_max:.1f}. Les coefficients sont "
            "instables et leur interpretation individuelle est fragile, meme si la "
            "prediction reste valide."
        )
    if modele.shapiro_p is not None and modele.shapiro_p < 0.05:
        sorties.append(
            f"Residus non normaux (Shapiro-Wilk p = {modele.shapiro_p:.4g}) : les "
            "intervalles de confiance et les p-values sont approximatifs."
        )
    if modele.breusch_pagan_p is not None and modele.breusch_pagan_p < 0.05:
        sorties.append(
            f"Heteroscedasticite (Breusch-Pagan p = {modele.breusch_pagan_p:.4g}) : la "
            "variance de l'erreur depend des regresseurs, les erreurs types sont "
            "sous-estimees."
        )
    if not 1.5 <= modele.durbin_watson <= 2.5:
        sorties.append(
            f"Autocorrelation des residus (Durbin-Watson {modele.durbin_watson:.2f}) : "
            "les observations ne sont pas independantes, ce que les moindres carres "
            "supposent."
        )
    sorties.append(resultat["leak_note"])
    return sorties


def _entrees_par_defaut(colonnes: dict[str, Any], target: str) -> list[str]:
    return [
        nom
        for nom, meta in colonnes.items()
        if nom != target
        and meta.get("type") in {"float", "int"}
        and not meta.get("is_constant")
        and meta.get("role") != "identifiant"
    ]


def _poids(frame: Any, nom: str | None, complet: Any, np: Any) -> Any | None:
    if not nom:
        return None
    if nom not in frame.columns:
        raise AnalysisError(
            f"Colonne de ponderation '{nom}' absente du jeu."
        )
    valeurs = np.asarray(frame.loc[complet, nom], dtype="float64")
    if np.any(valeurs < 0) or not np.all(np.isfinite(valeurs)):
        raise AnalysisError(
            f"La ponderation '{nom}' comporte des valeurs negatives ou non finies."
        )
    return valeurs


def _ajuster_un(
    design: Any, y: Any, termes: tuple[str, ...], poids: Any | None, reglages: dict[str, Any]
) -> ModelFit:
    modele = fit_model(design, y, termes, poids=poids)
    if modele.status != "ecarte":
        evaluate_negligible(
            modele,
            design,
            y,
            alpha=float(reglages["alpha"]),
            beta_min=float(reglages["beta_min"]),
            delta_r2_min=float(reglages["delta_r2_min"]),
            poids=poids,
        )
    return modele


def rechercher(
    design: Any,
    y: Any,
    noms: list[str],
    k_max: int,
    *,
    exhaustive: bool,
    largeur: int,
    poids: Any | None,
    reglages: dict[str, Any],
) -> list[ModelFit]:
    """Enumere ou explore par faisceau, en ajustant reellement chaque candidat.

    Le faisceau retient les `largeur` meilleurs **par AICc**, ce qui suppose de
    les avoir ajustes : classer les candidats sur un indice de criblage ne
    donnerait pas une recherche par faisceau mais une liste d'esperances.

    Un modele portant un terme negligeable reste eligible comme parent : il est
    ecarte de la *selection*, pas de l'exploration, et son extension a un terme
    de plus peut tres bien tenir.
    """
    if exhaustive:
        return [
            _ajuster_un(design, y, termes, poids, reglages)
            for termes in _exhaustive(noms, k_max)
        ]

    tous: list[ModelFit] = []
    courant: list[tuple[str, ...]] = [(nom,) for nom in noms]
    for taille in range(1, k_max + 1):
        ajustes = [_ajuster_un(design, y, termes, poids, reglages) for termes in courant]
        tous.extend(ajustes)
        if taille >= k_max:
            break
        viables = [m for m in ajustes if m.reject_reason != "colinearite"]
        meilleurs = sorted(viables, key=lambda m: m.aicc)[:largeur]
        suivants: set[tuple[str, ...]] = set()
        for modele in meilleurs:
            for nom in noms:
                if nom not in modele.terms:
                    suivants.add(tuple(sorted((*modele.terms, nom))))
        if not suivants:
            break
        courant = sorted(suivants)
    return tous


def _valider_les_survivants(
    design: Any,
    y: Any,
    modeles: list[ModelFit],
    poids: Any | None,
    folds: list[tuple[Any, Any]],
    cv_repeats: int,
) -> None:
    """Validation croisee des seuls survivants, les mieux classes d'abord.

    Elle ne sert qu'a departager des modeles proches en AICc et a nourrir le
    rapport. La calculer sur des dizaines de milliers de modeles deja ecartes
    couterait des minutes pour un chiffre que personne ne lira.
    """
    survivants = sorted((m for m in modeles if m.status == "retenu"), key=lambda m: m.aicc)
    for modele in survivants[:MAX_CV_MODELS]:
        modele.rmse_cv, modele.rmse_cv_std = cross_validate(
            design, y, modele.terms, folds, cv_repeats, poids
        )
