"""Partition en classes : candidats, choix du nombre de classes, stabilite.

**Tout jeu de donnees accepte une partition en `k` classes.** La seule question
qui vaille est de savoir si elle veut dire quelque chose, et c'est celle a
laquelle ce module doit repondre -- y compris par « non ».

Quatre garde-fous, dans cet ordre d'importance :

* **une reference nulle.** Chaque colonne est permutee independamment, ce qui
  detruit la structure jointe en conservant les distributions marginales. Un
  candidat dont la silhouette ne bat pas cette reference n'apporte rien qu'un
  tirage au sort n'apporterait : il est elimine. Les memes permutations servent
  a tous les candidats, pour la meme raison que les decoupes de validation
  croisee sont partagees en §4.

  Conserver les marges rend la reference exigeante quand les marges sont
  elles-memes multimodales -- des blobs bien separes en deux dimensions gardent
  apres permutation une silhouette elevee. L'erreur va dans le bon sens : le
  module conclut plus facilement a l'absence de structure qu'a sa presence ;
* **la stabilite.** Un algorithme reajuste sur 80 % des points doit retrouver a
  peu pres la meme partition. L'ARI moyen le mesure. C'est la verification la
  plus utile et la plus souvent omise : une partition instable est un artefact
  du tirage, pas une structure ;
* **la parcimonie.** A qualite comparable, le plus petit `k` gagne. Sans cette
  regle, la silhouette pousse mecaniquement vers plus de classes et le resultat
  devient illisible ;
* **la reaffectation.** Une partition qui ne sait pas classer une observation
  nouvelle n'est pas exploitable en aval. La chaine de transformation est donc
  serialisee, et l'exactitude de reaffectation mesuree.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from ..errors import AnalysisError
from .nombres import arrondir

SCALERS: tuple[str, ...] = ("auto", "standard", "robust", "none")
REDUCERS: tuple[str, ...] = ("auto", "pca", "none")
ALGORITHMS: tuple[str, ...] = ("kmeans", "gmm", "ward", "hdbscan")

#: Part minimale des points qu'une classe doit rassembler, en plus du plancher
#: absolu `min_cluster_size`.
MIN_CLUSTER_SHARE = 0.05

#: Nombre de permutations de la reference nulle **de criblage**. Dix tirages
#: suffisent a ecarter vite ce qui ne bat meme pas le hasard ; ils ne suffisent
#: pas a conclure qu'une partition le bat -- c'est le role du test exact.
NULL_DRAWS = 10

#: Risque de premiere espece du test de la reference nulle, **sur l'ensemble**
#: des candidats de la grille (correction de Bonferroni).
ALPHA_NULLE = 0.05

#: Ecart de silhouette en dessous duquel un candidat stable est prefere a un
#: candidat fragile meilleur.
FRAGILE_TOLERANCE = 0.05

#: Au-dela, une partition n'est pas reaffectable proprement et ne peut pas
#: servir de variable explicative.
MIN_REASSIGNMENT_ARI = 0.80

#: Variance conservee par l'ACP automatique.
PCA_VARIANCE = 0.95

#: Nombre de variables au-dela duquel l'ACP automatique se declenche.
PCA_TRIGGER = 10

#: Part de manquants au-dela de laquelle une colonne est ecartee -- le defaut
#: de `SeuilsClustering.max_missing_share`.
MAX_MISSING_SHARE = 0.20

#: Roles qui excluent une colonne de toute partition, meme nommee dans
#: `inputs` : un identifiant n'est pas une mesure, et `ignore` dit deja qu'on
#: ne veut pas la voir.
ROLES_EXCLUS = frozenset({"identifiant", "ignore"})


# ================================================================== DQC


@dataclass(frozen=True)
class SeuilsClustering:
    """La DQC du clustering : un seul seuil reglable (to_do §3.3).

    Le type numerique, la constance et le role ne sont pas des seuils : ce
    sont des invariants de forme -- une distance ne se calcule ni sur du texte,
    ni sur une colonne sans variance, ni sur un identifiant. Ils ne se reglent
    pas.
    """

    max_missing_share: float = MAX_MISSING_SHARE

    def __post_init__(self) -> None:
        if not 0.0 <= float(self.max_missing_share) <= 1.0:
            raise AnalysisError(
                f"`max_missing_share` doit etre entre 0 et 1, recu {self.max_missing_share!r}."
            )

    @classmethod
    def depuis_params(cls, brut: Any) -> SeuilsClustering:
        """Depuis le `params.dqc` d'une etape : cle fermee, type verifie."""
        if brut is None:
            return cls()
        if not isinstance(brut, dict):
            raise AnalysisError("`dqc` doit etre un objet.")
        inconnues = sorted(k for k in brut if k != "max_missing_share")
        if inconnues:
            raise AnalysisError(
                f"`dqc` : cle(s) non prevue(s) : {', '.join(inconnues)}. Cle admise : "
                "max_missing_share."
            )
        try:
            return cls(max_missing_share=float(brut.get("max_missing_share", MAX_MISSING_SHARE)))
        except (TypeError, ValueError):
            raise AnalysisError("`dqc` : `max_missing_share` doit etre un nombre.") from None

    def to_dict(self) -> dict[str, Any]:
        return {"max_missing_share": self.max_missing_share}


def evaluer_colonnes(
    schema: dict[str, Any], inputs: list[str], seuils: SeuilsClustering
) -> tuple[list[str], list[dict[str, Any]]]:
    """Les colonnes a partitionner, et celles ecartees avec leur motif.

    Pure : ne lit ni le `DataFrame` ni un masque de pli. La decision ne depend
    que du schema, calcule une fois a la preparation -- la comparaison
    inter-branches la rappelle a l'identique a chaque pli.

    Les memes controles valent pour **toutes** les candidates, qu'elles
    viennent de la liste par defaut ou d'`inputs` explicite : type numerique,
    role, constance, part de manquants. Nommer une colonne ne l'exempte de
    rien (correctifs du §3.3 : le role n'etait jamais lu, la constance n'etait
    verifiee que sur la liste par defaut).
    """
    colonnes = {c["name"]: c for c in schema["columns"]}
    inconnues = [nom for nom in inputs if nom not in colonnes]
    if inconnues:
        raise AnalysisError(
            f"Colonne(s) absente(s) du jeu : {', '.join(inconnues)}. Colonnes : "
            f"{', '.join(colonnes)}."
        )
    candidates = list(inputs) or [
        nom for nom, meta in colonnes.items() if meta.get("type") in {"float", "int"}
    ]

    retenues: list[str] = []
    ecartees: list[dict[str, Any]] = []
    for nom in candidates:
        meta = colonnes[nom]
        if meta.get("type") not in {"float", "int"}:
            ecartees.append({"column": nom, "reason": f"type {meta.get('type')} non numerique"})
            continue
        if meta.get("role") in ROLES_EXCLUS:
            ecartees.append({"column": nom, "reason": f"role '{meta.get('role')}'"})
            continue
        if meta.get("is_constant"):
            ecartees.append({"column": nom, "reason": "constante"})
            continue
        part = float(meta.get("missing_share") or 0.0)
        if part > seuils.max_missing_share:
            ecartees.append({"column": nom, "reason": f"{100 * part:.1f} % de manquants"})
            continue
        retenues.append(nom)

    if len(retenues) < 2:
        detail = "; ".join(f"{d['column']} ({d['reason']})" for d in ecartees)
        raise AnalysisError(
            f"{len(retenues)} colonne(s) numerique(s) exploitable(s) : il en faut au "
            "moins deux pour parler de groupes."
            + (f" Ecartees : {detail}." if detail else ""),
            hint="Verifie le schema de la source ; au-dela de "
            f"{100 * seuils.max_missing_share:.0f} % de manquants une colonne est ecartee.",
        )
    return retenues, ecartees


# ============================================================ CALCULATE


@dataclass
class Preparation:
    """Donnees pretes a partitionner, et la chaine qui y mene.

    La chaine est conservee parametre par parametre -- medianes, centre et
    echelle, composantes -- et non comme un objet scikit-learn : c'est ce qui
    permet de reaffecter une observation nouvelle depuis le seul JSON du
    resultat, sans rien deserialiser.

    Ne porte pas les colonnes ecartees : c'est la sortie de la DQC
    (`evaluer_colonnes`), pas celle de ce calcul.
    """

    matrix: Any
    original: Any
    columns: list[str]
    medians: dict[str, float]
    scaler_kind: str
    center: list[float] = field(default_factory=list)
    scale: list[float] = field(default_factory=list)
    pca_mean: list[float] | None = None
    pca_components: list[list[float]] | None = None
    variance_kept: float | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "columns": list(self.columns),
            "medians": self.medians,
            "scaler": self.scaler_kind,
            "center": self.center,
            "scale": self.scale,
            "pca_mean": self.pca_mean,
            "pca_components": self.pca_components,
            "variance_kept": self.variance_kept,
            "notes": list(self.notes),
        }

    def mettre_a_l_echelle(self, choix: str, np: Any, masque: Any | None = None) -> None:
        if choix not in SCALERS:
            raise AnalysisError(f"`scaler` vaut '{choix}', attendu : {', '.join(SCALERS)}.")
        if choix == "none":
            self.notes.append(
                "AUCUNE MISE A L'ECHELLE : les distances seront dominees par la colonne "
                "dont l'unite est la plus grande. A n'utiliser que si toutes les colonnes "
                "partagent deja une echelle."
            )
            self.center = [0.0] * self.matrix.shape[1]
            self.scale = [1.0] * self.matrix.shape[1]
            return

        appris = self.matrix if masque is None else self.matrix[masque]
        if choix == "auto":
            choix = "robust" if _asymetrique(appris, np) else "standard"
            self.notes.append(
                f"Mise a l'echelle '{choix}' choisie automatiquement : "
                + (
                    "au moins une colonne est fortement asymetrique ou porte des valeurs "
                    "extremes, que la moyenne et l'ecart-type suivraient."
                    if choix == "robust"
                    else "les colonnes sont raisonnablement symetriques."
                )
            )

        if choix == "robust":
            centre = np.median(appris, axis=0)
            q1, q3 = np.percentile(appris, [25, 75], axis=0)
            echelle = q3 - q1
        else:
            centre = np.mean(appris, axis=0)
            echelle = np.std(appris, axis=0)

        echelle = np.where(echelle > 1e-12, echelle, 1.0)
        self.matrix = (self.matrix - centre) / echelle
        self.scaler_kind = choix
        self.center = [float(v) for v in centre]
        self.scale = [float(v) for v in echelle]

    def reduire(self, choix: str, np: Any, masque: Any | None = None) -> None:
        if choix not in REDUCERS:
            raise AnalysisError(f"`reduce` vaut '{choix}', attendu : {', '.join(REDUCERS)}.")
        p = self.matrix.shape[1]
        if choix == "none" or (choix == "auto" and p <= PCA_TRIGGER):
            return

        from sklearn.decomposition import PCA

        acp = PCA(n_components=PCA_VARIANCE, svd_solver="full")
        acp.fit(self.matrix if masque is None else self.matrix[masque])
        self.matrix = acp.transform(self.matrix)
        self.pca_mean = [float(v) for v in acp.mean_]
        self.pca_components = [[float(v) for v in ligne] for ligne in acp.components_]
        self.variance_kept = float(acp.explained_variance_ratio_.sum())
        self.notes.append(
            f"ACP appliquee : {p} variables ramenees a {self.matrix.shape[1]} composantes, "
            f"conservant {100 * self.variance_kept:.1f} % de la variance. Les classes se "
            "lisent desormais dans un espace ou les axes ne sont plus les grandeurs "
            "mesurees ; les centres sont restitues en unites d'origine pour rester "
            "interpretables."
        )

    def appliquer(self, valeurs: Any) -> Any:
        """Rejoue la chaine sur des donnees nouvelles, a l'identique.

        Reapplique les parametres appris -- jamais recalcules sur les nouvelles
        donnees, ce qui deplacerait le repere et rendrait les affectations
        incomparables.
        """
        import numpy as np

        matrice = np.asarray(valeurs, dtype="float64")
        centre = np.asarray(self.center, dtype="float64")
        echelle = np.asarray(self.scale, dtype="float64")
        matrice = (matrice - centre) / echelle
        if self.pca_components is not None and self.pca_mean is not None:
            matrice = (matrice - np.asarray(self.pca_mean)) @ np.asarray(self.pca_components).T
        return matrice


# ============================================================== CLUSTER


@dataclass
class Candidate:
    """Une partition candidate et tout ce qui permet de la juger.

    **Son sort ne se change que par `evaluer()`** (to_do §3.3, §3.7) : `status`
    et `reason` se lisent, ils ne s'affectent pas. La construction reste
    ouverte (`_status=...`) : l'echec d'ajustement -- « rien a evaluer » -- et
    les fixtures de `select_candidate()` la font legitimement.
    """

    algorithm: str
    k: int
    params: dict[str, Any]
    labels: Any
    silhouette: float = 0.0
    calinski: float = 0.0
    davies: float = 0.0
    bic: float | None = None
    min_size: int = 0
    min_share: float = 0.0
    noise_share: float = 0.0
    #: Inertie intra-classe, pour la courbe du coude.
    inertia: float | None = None
    ari_mean: float | None = None
    ari_std: float | None = None
    #: Les ARI de chaque sous-echantillon. La moyenne cache une distribution
    #: bimodale -- un algorithme qui trouve deux partitions differentes selon le
    #: tirage a une moyenne rassurante et un comportement erratique.
    ari_scores: list[float] = field(default_factory=list)
    sil_null_p95: float | None = None
    sil_null_mean: float | None = None
    sil_null_std: float | None = None
    #: Seuil de **criblage**, corrige du nombre de candidats (voir
    #: `null_threshold`). Le `p95` reste rendu, mais il ne decide pas.
    null_threshold: float | None = None
    #: P-valeur du test exact par permutations, et nombre de permutations
    #: tirees -- renseignes pour le seul candidat soumis a ce test (voir
    #: `test_exact_nul`). `None` : le candidat n'a pas eu a le passer.
    p_permutation: float | None = None
    n_permutations: int | None = None
    _status: str = "retenu"
    _reason: str = ""

    @property
    def status(self) -> str:
        return self._status

    @property
    def reason(self) -> str:
        return self._reason

    def evaluer(self, min_cluster_size: int, ari_min: float) -> None:
        """Regles d'elimination, appliquees avant tout classement -- la seule
        voie par laquelle un candidat devient `elimine` ou `fragile` apres
        construction.

        Appelee a mesure que l'information arrive (taille, puis reference
        nulle, puis stabilite). Un candidat deja elimine le reste : aucune
        regle ne le ramene, et son premier motif est celui qui a decide.
        """
        if self.elimine:
            return
        if self.k < 2:
            self._marquer("elimine", "moins de deux classes formees")
            return
        if self.min_size < min_cluster_size or self.min_share < MIN_CLUSTER_SHARE:
            self._marquer(
                "elimine",
                f"classe de {self.min_size} point(s) "
                f"({100 * self.min_share:.1f} %), sous le minimum de "
                f"{min_cluster_size} points et {100 * MIN_CLUSTER_SHARE:.0f} %",
            )
            return
        if self.null_threshold is not None and self.silhouette <= self.null_threshold:
            self._marquer(
                "elimine",
                f"pas mieux que l'aleatoire : silhouette {self.silhouette:.4f} contre un "
                f"seuil de {self.null_threshold:.4f} sur donnees permutees "
                f"(moyenne {self.sil_null_mean:.4f})",
            )
            return
        if self.ari_mean is not None and self.ari_mean < ari_min:
            self._marquer(
                "fragile",
                f"stabilite faible : ARI moyen {self.ari_mean:.3f} sous le seuil de "
                f"{ari_min}. La partition change quand on retire un point sur cinq.",
            )

    def confirmer_hors_hasard(self, p: float, n: int, seuil: float) -> None:
        """Consigne le test exact et elimine le candidat s'il ne le passe pas.

        Seconde voie, avec `evaluer()`, par laquelle le sort d'un candidat
        change apres construction : le test exact n'arrive qu'une fois le
        candidat choisi, quand toutes les autres regles ont deja joue.
        """
        self.p_permutation = p
        self.n_permutations = n
        if self.elimine or p <= seuil:
            return
        self._marquer(
            "elimine",
            f"pas mieux que l'aleatoire au test exact : p = {p:.4f} sur {n} "
            f"permutation(s), au-dela du seuil de {seuil:.4f} ({100 * ALPHA_NULLE:.0f} % "
            "reparti sur les candidats de la grille)",
        )

    def _marquer(self, statut: str, motif: str) -> None:
        self._status = statut
        self._reason = motif

    @property
    def fragile(self) -> bool:
        return self.status == "fragile"

    @property
    def elimine(self) -> bool:
        return self.status == "elimine"

    def to_dict(self) -> dict[str, Any]:
        return {
            "algorithm": self.algorithm,
            "k": self.k,
            "params": self.params,
            "silhouette": _r(self.silhouette),
            "calinski_harabasz": _r(self.calinski),
            "davies_bouldin": _r(self.davies),
            "bic": _r(self.bic),
            "inertia": _r(self.inertia),
            "min_size": self.min_size,
            "min_share": _r(self.min_share, 4),
            "noise_share": _r(self.noise_share, 4),
            "ari_mean": _r(self.ari_mean, 4),
            "ari_std": _r(self.ari_std, 4),
            "sil_null_p95": _r(self.sil_null_p95),
            "sil_null_mean": _r(self.sil_null_mean),
            "sil_null_std": _r(self.sil_null_std),
            "null_threshold": _r(self.null_threshold),
            "p_permutation": _r(self.p_permutation, 4),
            "n_permutations": self.n_permutations,
            "status": self.status,
            "reason": self.reason,
        }


def _r(valeur: Any, chiffres: int = 6) -> float | None:
    """L'arrondi du module (`nombres.arrondir`), a six chiffres par defaut."""
    return arrondir(valeur, chiffres)


# ------------------------------------------------------------------ etape A


def prepare_matrix(
    frame: Any,
    schema: dict[str, Any],
    inputs: list[str],
    options: dict[str, Any],
    fit_mask: Any | None = None,
    seuils: SeuilsClustering | None = None,
) -> Preparation:
    """DQC puis CALCULATE, en un appel -- la forme qu'attend la branche
    « clusters » de la comparaison, qui la rappelle a chaque pli.

    Les colonnes ecartees ne sont pas rendues ici : qui en a besoin appelle
    `evaluer_colonnes()` lui-meme.
    """
    retenues, _ = evaluer_colonnes(schema, list(inputs), seuils or SeuilsClustering())
    return preparer_matrice(frame, retenues, options, fit_mask)


def preparer_matrice(
    frame: Any,
    retenues: list[str],
    options: dict[str, Any],
    fit_mask: Any | None = None,
) -> Preparation:
    """Imputation, mise a l'echelle, reduction -- sur des colonnes deja
    choisies par la DQC. Ne lit pas le schema.

    La mise a l'echelle n'est pas optionnelle par confort : une distance
    euclidienne entre un debit en m3/h et une temperature en degres n'a aucun
    sens, et le resultat serait entierement decide par la colonne dont l'unite
    est la plus grande.

    `fit_mask` designe les lignes sur lesquelles **apprendre** medianes, centre,
    echelle et composantes ; la transformation s'applique ensuite a toutes. Sans
    cette separation, une validation croisee imbriquee laisserait le pli de test
    participer au calcul du repere -- et la branche qui partitionne gagnerait
    artificiellement.
    """
    import numpy as np
    import pandas as pd

    notes: list[str] = []
    brut = frame[retenues].apply(pd.to_numeric, errors="coerce")
    reference = brut if fit_mask is None else brut[np.asarray(fit_mask, dtype=bool)]
    medianes = {nom: float(reference[nom].median()) for nom in retenues}
    manquants = {nom: int(brut[nom].isna().sum()) for nom in retenues}
    if any(manquants.values()):
        notes.append(
            "Manquants imputes par la mediane : "
            + ", ".join(f"{nom} ({n})" for nom, n in manquants.items() if n)
            + "."
        )
    original = brut.fillna(pd.Series(medianes)).to_numpy(dtype="float64")

    prep = Preparation(
        matrix=original,
        original=original,
        columns=list(retenues),
        medians=medianes,
        scaler_kind="none",
        notes=notes,
    )
    masque = None if fit_mask is None else np.asarray(fit_mask, dtype=bool)
    prep.mettre_a_l_echelle(str(options.get("scaler") or "auto"), np, masque)
    prep.reduire(str(options.get("reduce") or "auto"), np, masque)
    return prep


def _asymetrique(matrice: Any, np: Any) -> bool:
    """Vrai si une colonne justifie un traitement robuste."""
    from scipy import stats

    for colonne in matrice.T:
        if abs(float(stats.skew(colonne))) > 2.0:
            return True
        q1, q3 = np.percentile(colonne, [25, 75])
        iqr = q3 - q1
        if iqr <= 0:
            continue
        hors = np.mean((colonne < q1 - 3 * iqr) | (colonne > q3 + 3 * iqr))
        if hors > 0.05:
            return True
    return False


# ------------------------------------------------------------------ etape B


def k_max_rule(n: int, max_clusters: int, min_cluster_size: int) -> tuple[int, str]:
    """Borne haute sur `k`, et la regle qui l'a produite."""
    racine = int(math.floor(math.sqrt(n / 2.0)))
    plancher = int(math.floor(n / min_cluster_size)) if min_cluster_size > 0 else n
    k = max(2, min(max_clusters, racine, plancher))
    regle = (
        f"k_max = max(2, min({max_clusters}, floor(sqrt({n}/2)) = {racine}, "
        f"floor({n}/{min_cluster_size}) = {plancher})) = {k}."
    )
    return k, regle


def _verifier_taille(n: int, min_cluster_size: int) -> None:
    if n < 2 * min_cluster_size:
        raise AnalysisError(
            f"{n} observation(s) pour un minimum de {min_cluster_size} points par "
            f"classe : il en faudrait au moins {2 * min_cluster_size} pour former deux "
            "classes defendables. Le clustering n'est pas defendable ici.",
            hint="Fournis davantage de donnees, ou baisse `min_cluster_size` en sachant "
            "qu'une classe de dix points ne se generalise pas.",
        )


# ------------------------------------------------------------------ etape C


def _ajuster(algorithme: str, matrice: Any, k: int, params: dict[str, Any], seed: int) -> Any:
    """Ajuste un algorithme et rend ses etiquettes. `-1` designe le bruit."""
    from sklearn.cluster import DBSCAN, AgglomerativeClustering, KMeans
    from sklearn.mixture import GaussianMixture

    if algorithme == "kmeans":
        return KMeans(n_clusters=k, n_init=10, random_state=seed).fit_predict(matrice)
    if algorithme == "gmm":
        modele = GaussianMixture(
            n_components=k,
            covariance_type=params.get("covariance_type", "full"),
            random_state=seed,
        )
        return modele.fit_predict(matrice)
    if algorithme == "ward":
        return AgglomerativeClustering(n_clusters=k, linkage="ward").fit_predict(matrice)
    if algorithme == "hdbscan":
        try:
            from sklearn.cluster import HDBSCAN
        except ImportError:  # pragma: no cover - scikit-learn < 1.3
            return DBSCAN(
                eps=params.get("eps", 0.5), min_samples=params["min_cluster_size"]
            ).fit_predict(matrice)
        # `copy=True` explicite : la matrice preparee est partagee par tous les
        # candidats, par les tirages de la reference nulle et par les
        # sous-echantillons de stabilite. Une modification sur place la
        # corromprait pour tout ce qui suit, sans rien signaler.
        try:
            estimateur = HDBSCAN(min_cluster_size=params["min_cluster_size"], copy=True)
        except TypeError:  # pragma: no cover - version sans le parametre
            estimateur = HDBSCAN(min_cluster_size=params["min_cluster_size"])
        return estimateur.fit_predict(matrice)
    raise AnalysisError(
        f"Algorithme '{algorithme}' inconnu. Acceptes : {', '.join(ALGORITHMS)}."
    )


def _grille(algorithmes: list[str], k_min: int, k_max: int, min_cluster_size: int):
    """Les couples (algorithme, k, parametres) a evaluer."""
    for nom in algorithmes:
        if nom == "gmm":
            for k in range(k_min, k_max + 1):
                for covariance in ("full", "diag"):
                    yield nom, k, {"covariance_type": covariance}
        elif nom == "hdbscan":
            # `hdbscan` decide lui-meme du nombre de classes : c'est la taille
            # minimale qu'on balaie, et `k` se lit sur le resultat.
            for taille in (
                max(5, min_cluster_size // 2),
                min_cluster_size,
                min_cluster_size * 2,
            ):
                yield nom, 0, {"min_cluster_size": int(taille)}
        else:
            for k in range(k_min, k_max + 1):
                yield nom, k, {}


# ------------------------------------------------------------------ etape D


def _metriques(matrice: Any, etiquettes: Any, np: Any) -> dict[str, Any]:
    """Silhouette et contre-epreuves, calculees hors points de bruit."""
    from sklearn.metrics import (
        calinski_harabasz_score,
        davies_bouldin_score,
        silhouette_score,
    )

    utiles = etiquettes >= 0
    bruit = float(np.mean(~utiles))
    valeurs = etiquettes[utiles]
    donnees = matrice[utiles]
    distinctes = np.unique(valeurs)

    if distinctes.size < 2 or donnees.shape[0] <= distinctes.size:
        return {
            "silhouette": -1.0,
            "calinski": 0.0,
            "davies": math.inf,
            "k": int(distinctes.size),
            "noise_share": bruit,
            "min_size": 0,
            "min_share": 0.0,
        }

    tailles = [int(np.sum(valeurs == c)) for c in distinctes]
    return {
        "silhouette": float(silhouette_score(donnees, valeurs)),
        "calinski": float(calinski_harabasz_score(donnees, valeurs)),
        "davies": float(davies_bouldin_score(donnees, valeurs)),
        "k": int(distinctes.size),
        "noise_share": bruit,
        "min_size": min(tailles),
        "min_share": min(tailles) / float(etiquettes.size),
    }


def _references_nulles(matrice: Any, seed: int, np: Any) -> list[Any]:
    """Jeux ou chaque colonne est permutee independamment.

    La structure jointe disparait, les distributions marginales restent. Les
    memes tirages servent a tous les candidats : comparer chacun a sa propre
    reference melangerait la qualite du candidat et la chance de son tirage.
    """
    generateur = np.random.default_rng(seed)
    tirages = []
    for _ in range(NULL_DRAWS):
        permute = matrice.copy()
        for colonne in range(permute.shape[1]):
            generateur.shuffle(permute[:, colonne])
        tirages.append(permute)
    return tirages


def _silhouette_nulle(
    algorithme: str, k: int, params: dict[str, Any], tirages: list[Any], seed: int, np: Any
) -> tuple[float, float, float]:
    """Silhouette obtenue sur les donnees permutees : `p95`, moyenne, ecart-type."""
    valeurs = []
    for tirage in tirages:
        try:
            etiquettes = _ajuster(algorithme, tirage, k, params, seed)
        except (ValueError, MemoryError):
            continue
        valeurs.append(_metriques(tirage, etiquettes, np)["silhouette"])
    if not valeurs:
        return 1.0, 1.0, 0.0
    tableau = np.asarray(valeurs, dtype="float64")
    return (
        float(np.percentile(tableau, 95)),
        float(np.mean(tableau)),
        float(np.std(tableau)),
    )


def test_exact_nul(
    algorithme: str,
    k: int,
    params: dict[str, Any],
    matrice: Any,
    silhouette: float,
    n_candidats: int,
    seed: int,
    np: Any,
) -> tuple[float, int, float]:
    """Test exact de la reference nulle : `(p, permutations tirees, seuil)`.

    **Pourquoi il faut ce test, mesure plutot que suppose.** Le criblage par
    `moyenne + z . ecart-type` sur dix permutations laissait passer environ
    18 % de partitions sur un bruit gaussien sans aucune structure (4 graines
    sur 22, `kmeans`, 300 x 3), pour une promesse de 5 %. Les quatre avaient,
    sur 200 permutations, une p-valeur de 0,020 a 0,035 contre un seuil de
    0,01. Deux causes, qui se cumulent : dix tirages sous-estiment l'ecart-type
    (0,0045 contre 0,0073), et la silhouette nulle a une queue droite plus
    lourde qu'une loi normale -- si bien que meme cent tirages et un quantile
    de Student laissaient encore passer trois cas sur quatre.

    Sous l'hypothese « aucune structure », permuter chaque colonne rend un jeu
    **echangeable** avec les donnees : la p-valeur empirique
    `(1 + #{permutations >= donnees}) / (1 + N)` est donc exacte, sans aucune
    hypothese de forme. Il faut seulement assez de permutations pour qu'elle
    puisse descendre sous `ALPHA_NULLE / n_candidats` :
    `N = ceil(n_candidats / ALPHA_NULLE) - 1`.

    **Arret anticipe.** Le refus est acquis des que le nombre de permutations
    qui egalent ou battent les donnees depasse ce que le seuil tolere : sur du
    bruit, il tombe en quelques dizaines d'ajustements. Seule une vraie
    structure paie les `N` ajustements.
    """
    import math

    seuil = ALPHA_NULLE / max(n_candidats, 1)
    total = math.ceil(max(n_candidats, 1) / ALPHA_NULLE) - 1
    # Nombre de depassements que le seuil tolere encore : au-dela, meme si
    # toutes les permutations restantes etaient battues, p resterait trop grand.
    tolere = math.floor(seuil * (total + 1)) - 1
    generateur = np.random.default_rng(seed + 1)
    depassements = 0
    tirees = 0
    for _ in range(total):
        permute = matrice.copy()
        for colonne in range(permute.shape[1]):
            generateur.shuffle(permute[:, colonne])
        tirees += 1
        try:
            etiquettes = _ajuster(algorithme, permute, k, params, seed)
            valeur = _metriques(permute, etiquettes, np)["silhouette"]
        except (ValueError, MemoryError):
            # Une permutation qu'on ne sait pas partitionner ne temoigne ni
            # pour ni contre : elle compte comme battue, par prudence -- c'est
            # le sens qui ne fabrique pas de structure.
            valeur = float("inf")
        if valeur >= silhouette:
            depassements += 1
            if depassements > tolere:
                break
    return (1 + depassements) / (1 + tirees), tirees, seuil


def null_threshold(moyenne: float, ecart: float, p95: float, n_candidats: int) -> float:
    """Seuil de **criblage** de la reference nulle, corrige du nombre de candidats.

    Ce seuil ne decide plus seul (voir `test_exact_nul`) : il ecarte a peu de
    frais ce qui ne bat meme pas dix permutations, et le candidat finalement
    choisi passe ensuite le test exact.

    La specification retient le 95e centile de la reference. Pris tel quel, c'est
    un test a 5 % applique separement a chaque candidat : sur une trentaine de
    partitions essayees, la probabilite qu'au moins une survive par pur hasard
    depasse 75 %. Le module inventerait des classes exactement la ou il doit
    savoir repondre « non », ce qui est sa premiere raison d'etre.

    Le seuil est donc celui d'un test a 5 % **sur l'ensemble** des candidats
    (correction de Bonferroni), estime par `moyenne + z . ecart-type` -- avec dix
    tirages, une moyenne et un ecart-type s'estiment, un centile a 99,8 % non.
    Le `p95` reste rendu dans le resultat : il documente la reference, il ne
    decide plus.
    """
    from scipy import stats

    if ecart <= 0:
        return max(p95, moyenne)
    z = float(stats.norm.ppf(1.0 - 0.05 / max(n_candidats, 1)))
    return max(p95, moyenne + z * ecart)


def _stabilite(
    algorithme: str,
    k: int,
    params: dict[str, Any],
    matrice: Any,
    reference: Any,
    draws: int,
    seed: int,
    np: Any,
) -> list[float]:
    """ARI entre la partition de reference et celle obtenue sur 80 % des points.

    Une partition qu'un reajustement sur quatre points sur cinq ne retrouve pas
    est un artefact du tirage. C'est la verification la plus utile du lot, et
    celle qu'on omet le plus souvent.

    Les scores sont rendus un par un, pas seulement resumes : une moyenne de
    0,75 obtenue par moities de 1,0 et 0,5 ne decrit pas le meme algorithme
    qu'une moyenne de 0,75 bien groupee.
    """
    from sklearn.metrics import adjusted_rand_score

    generateur = np.random.default_rng(seed)
    n = matrice.shape[0]
    taille = int(0.8 * n)
    scores: list[float] = []
    for _ in range(draws):
        indices = generateur.choice(n, taille, replace=False)
        try:
            etiquettes = _ajuster(algorithme, matrice[indices], k, params, seed)
        except (ValueError, MemoryError):
            continue
        scores.append(float(adjusted_rand_score(reference[indices], etiquettes)))
    return scores


def _inertie(matrice: Any, etiquettes: Any, np: Any) -> float:
    """Somme des carres intra-classe, pour la courbe du coude."""
    total = 0.0
    for classe in sorted(set(int(v) for v in etiquettes if v >= 0)):
        points = matrice[etiquettes == classe]
        total += float(np.sum((points - points.mean(axis=0)) ** 2))
    return total


def select_candidate(
    candidats: list[Candidate], k_min: int, min_gain: float
) -> tuple[Candidate | None, str]:
    """Meilleure silhouette, puis on remonte vers les `k` plus petits.

    C'est la regle qui empeche mecaniquement l'inflation du nombre de classes :
    la silhouette pousse vers plus de classes, et sans contrepoids le resultat
    devient illisible. Elle est rendue telle quelle dans le rapport.
    """
    survivants = [c for c in candidats if not c.elimine]
    if not survivants:
        return None, "aucun candidat ne survit aux regles d'elimination"

    meilleur = _meilleur(survivants)
    if meilleur.fragile:
        stables = [
            c
            for c in survivants
            if not c.fragile and meilleur.silhouette - c.silhouette <= FRAGILE_TOLERANCE
        ]
        if stables:
            remplacant = _meilleur(stables)
            explication = (
                f"Le meilleur candidat ({meilleur.algorithm}, k = {meilleur.k}, "
                f"silhouette {meilleur.silhouette:.4f}) est fragile ; un candidat stable "
                f"a moins de {FRAGILE_TOLERANCE} de silhouette lui est prefere."
            )
            meilleur = remplacant
        else:
            explication = (
                "Tous les candidats sont fragiles : le meilleur est retenu, mais sa "
                "stabilite ne permet pas de s'y fier."
            )
    else:
        explication = ""

    for k in range(k_min, meilleur.k):
        a_ce_k = [c for c in survivants if c.k == k]
        stables_ici = [c for c in a_ce_k if not c.fragile]
        retenus = stables_ici or a_ce_k
        if not retenus:
            continue
        candidat = _meilleur(retenus)
        perte = meilleur.silhouette - candidat.silhouette
        if perte < min_gain:
            return candidat, (
                f"{explication} Parcimonie : k = {k} ne perd que {perte:.4f} de "
                f"silhouette face a k = {meilleur.k} ({candidat.silhouette:.4f} contre "
                f"{meilleur.silhouette:.4f}), moins que le gain minimal exige de "
                f"{min_gain}. Le plus petit k qui tient cette condition est retenu."
            ).strip()

    return meilleur, (
        f"{explication} Aucun k inferieur ne tient a moins de {min_gain} de silhouette : "
        f"k = {meilleur.k} est retenu."
    ).strip()


def _meilleur(candidats: list[Candidate]) -> Candidate:
    """Meilleure silhouette, departagee par le plus petit `k` puis par le nom.

    Les deux derniers criteres n'ont aucune vertu statistique : ils garantissent
    que deux executions identiques rendent le meme candidat.
    """
    return max(candidats, key=lambda c: (c.silhouette, -c.k, c.algorithm))


# ------------------------------------------------------------------ etape E


def cluster_centers(matrice: Any, etiquettes: Any, np: Any) -> dict[int, Any]:
    return {
        int(classe): matrice[etiquettes == classe].mean(axis=0)
        for classe in sorted(set(int(v) for v in etiquettes if v >= 0))
    }


def reassignment_ari(matrice: Any, etiquettes: Any, seed: int, plis: int = 5) -> float | None:
    """Exactitude de reaffectation : le classifieur retrouve-t-il la partition ?

    Une partition qu'aucun classifieur ne sait reproduire sur des points qu'il
    n'a pas vus ne peut pas servir de variable explicative : elle decrit ces
    points-la, pas une regle.
    """
    import numpy as np
    from sklearn.metrics import adjusted_rand_score
    from sklearn.model_selection import StratifiedKFold
    from sklearn.neighbors import KNeighborsClassifier

    utiles = etiquettes >= 0
    x, y = matrice[utiles], etiquettes[utiles]
    _, comptes = np.unique(y, return_counts=True)
    if y.size < 10 or comptes.min() < 2:
        return None

    decoupe = StratifiedKFold(
        n_splits=min(plis, int(comptes.min())), shuffle=True, random_state=seed
    )
    scores = []
    for train, test in decoupe.split(x, y):
        modele = KNeighborsClassifier(n_neighbors=min(5, len(train)))
        modele.fit(x[train], y[train])
        scores.append(float(adjusted_rand_score(y[test], modele.predict(x[test]))))
    return float(np.mean(scores)) if scores else None


@dataclass(frozen=True)
class OperationClustering:
    """CLUSTER : l'operation du clustering (to_do §3.3), pendant de
    `OperationRegression`.

    Enchaine DQC (`evaluer_colonnes`), CALCULATE (`preparer_matrice`), puis
    `evaluer_grille()` -- reference nulle commune, stabilite, elimination -- et
    le choix par parcimonie. Ne porte que la declaration, jamais un chemin.
    """

    inputs: tuple[str, ...] = ()
    options: dict[str, Any] = field(default_factory=dict)
    reglages: dict[str, Any] = field(default_factory=dict)
    seuils: SeuilsClustering = field(default_factory=SeuilsClustering)

    def executer(
        self, frame: Any, schema: dict[str, Any], *, nom: str = "clustering"
    ) -> PartitionResult:
        import time

        import pandas as pd

        debut = time.monotonic()
        options = dict(self.options or {})
        reglages = self.reglages
        retenues, ecartees = evaluer_colonnes(schema, list(self.inputs), self.seuils)
        prep = preparer_matrice(frame, retenues, options)
        matrice = prep.matrix
        n = int(matrice.shape[0])

        min_cluster_size = int(reglages["min_cluster_size"])
        _verifier_taille(n, min_cluster_size)

        k_max, regle = k_max_rule(n, int(reglages["max_clusters"]), min_cluster_size)
        if options.get("k_max"):
            k_max = min(int(options["k_max"]), k_max)
        k_min = max(2, int(options.get("k_min") or 2))
        seed = int(reglages["seed"])

        algorithmes = list(options.get("algorithms") or ALGORITHMS)
        inconnus = [a for a in algorithmes if a not in ALGORITHMS]
        if inconnus:
            raise AnalysisError(
                f"Algorithme(s) inconnu(s) : {', '.join(inconnus)}. Acceptes : "
                f"{', '.join(ALGORITHMS)}."
            )

        candidats = self.evaluer_grille(matrice, algorithmes, k_min, k_max)
        retenu, motif, test_exact = self.choisir_hors_hasard(matrice, candidats, k_min)

        resultat: dict[str, Any] = {
            "n": n,
            "k_min": k_min,
            "k_max": k_max,
            "k_max_rule": regle,
            "preparation": prep.to_dict(),
            # La sortie de la DQC, a part de celle de CALCULATE.
            "dqc": {**self.seuils.to_dict(), "ecartees": ecartees},
            # La matrice preparee et les valeurs d'origine remontent avec le
            # resultat : les figures doivent tracer exactement ce qui a ete
            # partitionne, pas une reconstruction qui finirait par en differer.
            "matrix": matrice,
            "original": prep.original,
            "candidates": candidats,
            "best": retenu,
            "selection_reason": motif,
            "null_test": test_exact,
            "settings": dict(reglages),
            "warnings": list(prep.notes),
            "conclusion": "",
            "assignments": None,
            "clusters": [],
            "reassignment_ari": None,
        }

        if retenu is None:
            resultat["conclusion"] = "aucune structure de groupes detectee"
            resultat["warnings"].append(
                f"AUCUNE STRUCTURE DETECTEE : {len(candidats)} candidats evalues, tous "
                "elimines. C'est un resultat, pas un echec : ces variables ne separent pas "
                "les observations en groupes qu'un tirage au sort ne produirait pas."
            )
        else:
            _restituer(resultat, retenu, prep, matrice, seed, pd)
        return PartitionResult(nom=nom, resultat=resultat, duree_s=time.monotonic() - debut)

    def choisir_hors_hasard(
        self, matrice: Any, candidats: list[Candidate], k_min: int
    ) -> tuple[Candidate | None, str, dict[str, Any]]:
        """La parcimonie choisit, le test exact confirme ; un refus relance le choix.

        Seul le candidat choisi paie le test exact -- c'est ce qui en rend le
        cout supportable sur une grille de vingt candidats. Le seuil reste
        corrige du nombre de candidats de **toute** la grille : le choix a eu
        lieu apres les avoir tous regardes, et c'est ce regard qui se paie.
        """
        import numpy as np

        seed = int(self.reglages["seed"])
        min_gain = float(self.reglages["min_silhouette_gain"])
        n_candidats = len(candidats)
        essais: list[dict[str, Any]] = []
        while True:
            retenu, motif = select_candidate(candidats, k_min, min_gain)
            if retenu is None or retenu.p_permutation is not None:
                break
            p, tirees, seuil = test_exact_nul(
                retenu.algorithm,
                retenu.k,
                retenu.params,
                matrice,
                retenu.silhouette,
                n_candidats,
                seed,
                np,
            )
            retenu.confirmer_hors_hasard(p, tirees, seuil)
            essais.append(
                {
                    "algorithm": retenu.algorithm,
                    "k": retenu.k,
                    "p": _r(p, 4),
                    "permutations": tirees,
                    "confirme": not retenu.elimine,
                }
            )
            if not retenu.elimine:
                motif = (
                    f"{motif} Test exact de la reference nulle : p = {p:.4f} sur "
                    f"{tirees} permutations, sous le seuil de {seuil:.4f}."
                )
                break
        return (
            retenu,
            motif,
            {
                "alpha": ALPHA_NULLE,
                "candidats": n_candidats,
                "seuil_p": _r(ALPHA_NULLE / max(n_candidats, 1), 6),
                "essais": essais,
            },
        )

    def evaluer_grille(
        self, matrice: Any, algorithmes: list[str], k_min: int, k_max: int
    ) -> list[Candidate]:
        """Ajuste et juge chaque candidat de la grille, sur une reference nulle
        **commune** : les memes permutations pour tous, et un seuil corrige du
        nombre de candidats connu d'avance."""
        import numpy as np

        reglages = self.reglages
        min_cluster_size = int(reglages["min_cluster_size"])
        seed = int(reglages["seed"])
        tirages_nuls = _references_nulles(matrice, seed, np)
        draws = int(reglages["stability_draws"])
        ari_min = float(reglages["stability_ari_min"])
        grille = list(_grille(algorithmes, k_min, k_max, min_cluster_size))
        # Le nombre de candidats est connu d'avance : c'est lui qui corrige le
        # seuil de la reference nulle, faute de quoi essayer plus de partitions
        # suffirait a en faire survivre une.
        n_candidats = len(grille)

        candidats: list[Candidate] = []
        for algorithme, k, params in grille:
            try:
                etiquettes = _ajuster(algorithme, matrice, k, params, seed)
            except (ValueError, MemoryError) as exc:
                # « Rien a evaluer » n'est pas une regle d'elimination : c'est
                # l'une des deux constructions directes legitimes.
                candidats.append(
                    Candidate(
                        algorithm=algorithme,
                        k=k,
                        params=params,
                        labels=None,
                        _status="elimine",
                        _reason=f"ajustement impossible : {exc}",
                    )
                )
                continue

            mesures = _metriques(matrice, etiquettes, np)
            candidat = Candidate(
                algorithm=algorithme,
                k=mesures["k"],
                params=params,
                labels=etiquettes,
                silhouette=mesures["silhouette"],
                calinski=mesures["calinski"],
                davies=mesures["davies"],
                min_size=mesures["min_size"],
                min_share=mesures["min_share"],
                noise_share=mesures["noise_share"],
                inertia=_inertie(matrice, etiquettes, np),
            )
            if algorithme == "gmm":
                candidat.bic = _bic_gmm(matrice, k, params, seed)

            # L'ordre compte : la regle de taille est gratuite, la reference
            # nulle et la stabilite coutent trente ajustements chacune. Un
            # candidat deja elimine ne les merite pas.
            candidat.evaluer(min_cluster_size, ari_min)
            if not candidat.elimine:
                p95, moyenne, ecart = _silhouette_nulle(
                    algorithme, k, params, tirages_nuls, seed, np
                )
                candidat.sil_null_p95 = p95
                candidat.sil_null_mean = moyenne
                candidat.sil_null_std = ecart
                candidat.null_threshold = null_threshold(moyenne, ecart, p95, n_candidats)
                candidat.evaluer(min_cluster_size, ari_min)
            if not candidat.elimine:
                candidat.ari_scores = _stabilite(
                    algorithme, k, params, matrice, etiquettes, draws, seed, np
                )
                if candidat.ari_scores:
                    candidat.ari_mean = float(np.mean(candidat.ari_scores))
                    candidat.ari_std = float(np.std(candidat.ari_scores))
                candidat.evaluer(min_cluster_size, ari_min)
            candidats.append(candidat)
        return candidats



def _bic_gmm(matrice: Any, k: int, params: dict[str, Any], seed: int) -> float | None:
    from sklearn.mixture import GaussianMixture

    modele = GaussianMixture(
        n_components=k, covariance_type=params.get("covariance_type", "full"), random_state=seed
    )
    try:
        modele.fit(matrice)
    except ValueError:
        return None
    return float(modele.bic(matrice))


def _restituer(
    resultat: dict[str, Any],
    retenu: Candidate,
    prep: Preparation,
    matrice: Any,
    seed: int,
    pd: Any,
) -> None:
    """Centres, affectations et qualite de reaffectation de la partition retenue.

    Les centres sont rendus **dans les unites d'origine** en plus de l'espace
    prepare : un tableau d'interpretation ou les axes sont des composantes
    principales ne s'interprete pas.
    """
    import numpy as np

    partition = PartitionResult(nom="", resultat=resultat)
    etiquettes = retenu.labels
    centres = cluster_centers(matrice, etiquettes, np)
    ari = reassignment_ari(matrice, etiquettes, seed)
    resultat["reassignment_ari"] = _r(ari, 4)
    if ari is not None and ari < MIN_REASSIGNMENT_ARI:
        resultat["warnings"].append(
            f"Partition difficilement reaffectable (ARI de reaffectation {ari:.3f} < "
            f"{MIN_REASSIGNMENT_ARI}) : un classifieur ne retrouve pas ces classes sur "
            "des points qu'il n'a pas vus. Elle decrit cet echantillon, pas une regle, "
            "et ne devrait pas servir de variable explicative."
        )

    distances = np.full(etiquettes.shape[0], np.nan)
    for classe, centre in centres.items():
        dedans = etiquettes == classe
        distances[dedans] = np.linalg.norm(matrice[dedans] - centre, axis=1)

    resultat["assignments"] = pd.DataFrame(
        {
            "ligne": np.arange(etiquettes.shape[0]),
            "classe": etiquettes,
            "distance_au_centre": distances,
            "bruit": etiquettes < 0,
        }
    )

    total = float(etiquettes.shape[0])
    classes = []
    for classe, centre in centres.items():
        dedans = etiquettes == classe
        effectif = int(np.sum(dedans))
        classes.append(
            {
                "classe": classe,
                "effectif": effectif,
                "part": _r(effectif / total, 4),
                "centre_prepare": [_r(float(v)) for v in centre],
                "centre_origine": {
                    nom: _r(float(prep.original[dedans].mean(axis=0)[i]), 6)
                    for i, nom in enumerate(prep.columns)
                },
                "discriminantes": partition.discriminantes(classe),
            }
        )
    resultat["clusters"] = classes
    resultat["conclusion"] = (
        f"{len(classes)} classes retenues ({retenu.algorithm}, silhouette "
        f"{retenu.silhouette:.4f})"
    )


@dataclass(frozen=True)
class PartitionResult:
    """La partition **retenue** et ce qu'elle sait dire d'elle-meme -- distincte
    de `Candidate`, qui n'est qu'un essai parmi d'autres (to_do §3.3).

    Porte les deux savoirs du domaine qui ne sont pas de la mise en page :
    `discriminantes()` (un calcul statistique) et `explain()` (quel gabarit de
    phrase correspond a quels nombres). Le domaine transverse les consomme
    pour assembler la section, il ne les reimplemente pas. Satisfait le
    contrat d'etape du plan ; aucune transition d'etat apres construction.
    """

    nom: str
    resultat: dict[str, Any]
    duree_s: float = 0.0

    @property
    def retenu(self) -> Candidate | None:
        return self.resultat["best"]

    def discriminantes(self, classe: int, combien: int = 3) -> list[dict[str, Any]]:
        """Les variables qui separent le plus une classe du centre global.

        Mesurees en ecart standardise : un ecart de 3 sur une variable qui
        varie peu est plus parlant qu'un ecart de 100 sur une variable qui
        varie beaucoup.
        """
        import numpy as np

        if self.retenu is None:
            return []
        original = self.resultat["original"]
        colonnes = self.resultat["preparation"]["columns"]
        dedans = self.retenu.labels == classe
        if not np.any(dedans):
            return []
        global_moyenne = original.mean(axis=0)
        global_ecart = np.where(original.std(axis=0) > 1e-12, original.std(axis=0), 1.0)
        ecarts = (original[dedans].mean(axis=0) - global_moyenne) / global_ecart
        ordre = np.argsort(-np.abs(ecarts))[:combien]
        return [
            {
                "variable": colonnes[i],
                "standardized_gap": _r(float(ecarts[i]), 4),
                "mean": _r(float(original[dedans].mean(axis=0)[i]), 6),
            }
            for i in ordre
        ]

    def explain(self) -> list[str]:
        """Gabarit rempli par les nombres reellement calcules, comme en §4."""
        return _expliquer(self.resultat)

    def resume_agent(self) -> dict[str, Any]:
        resultat = self.resultat
        retenu = self.retenu
        return {
            "n": resultat["n"],
            "k_max": resultat["k_max"],
            "k_max_rule": resultat["k_max_rule"],
            "candidates": len(resultat["candidates"]),
            "eliminated": sum(1 for c in resultat["candidates"] if c.elimine),
            "conclusion": resultat["conclusion"],
            "selection_reason": resultat["selection_reason"],
            "null_test": resultat.get("null_test"),
            "reassignment_ari": resultat["reassignment_ari"],
            "scaler": resultat["preparation"]["scaler"],
            "columns": list(resultat["preparation"]["columns"]),
            "dqc": {
                "max_missing_share": resultat["dqc"]["max_missing_share"],
                "ecartees": list(resultat["dqc"]["ecartees"]),
            },
            "retenu": retenu.to_dict() if retenu else None,
            "clusters": resultat["clusters"],
        }

    def report(self) -> dict[str, Any]:
        elimines: dict[str, int] = {}
        for candidat in self.resultat["candidates"]:
            if candidat.elimine:
                motif = candidat.reason.split(" :")[0].split(",")[0] or "non precise"
                elimines[motif] = elimines.get(motif, 0) + 1
        return {
            "resume": self.resume_agent(),
            "explication": self.explain(),
            "candidats": {
                "evalues": len(self.resultat["candidates"]),
                "retenus": 0 if self.retenu is None else 1,
                "ecartes": elimines,
            },
            "settings": {
                **self.resultat["settings"],
                "max_missing_share": self.resultat["dqc"]["max_missing_share"],
            },
            "warnings": list(self.resultat["warnings"]),
        }

    def rapporter(self, document: Any, *, theme: str, plotly_js: str) -> None:
        """Le rendu de la partition, sous les rubriques de l'etape."""
        from .report import Rubriques, rapporter_partition

        rapporter_partition(
            document,
            self.resultat,
            rubriques=Rubriques.pour_etape(self.nom),
            theme=theme,
            plotly_js=plotly_js,
        )


def explain(resultat: dict[str, Any]) -> list[str]:
    """`PartitionResult.explain()` sur un dictionnaire de resultat -- la forme
    qu'attendent encore les appelants d'avant le plan."""
    return PartitionResult(nom="clustering", resultat=resultat).explain()


def _expliquer(resultat: dict[str, Any]) -> list[str]:
    candidats = resultat["candidates"]
    retenu = resultat["best"]
    phrases: list[str] = []

    motifs: dict[str, int] = {}
    for candidat in candidats:
        if candidat.elimine:
            cle = candidat.reason.split(" :")[0].split(",")[0]
            motifs[cle] = motifs.get(cle, 0) + 1
    detail = ", ".join(f"{n} pour {m}" for m, n in sorted(motifs.items())) or "aucun"
    phrases.append(
        f"{len(candidats)} partitions candidates ont ete evaluees sur "
        f"{resultat['n']} observations. {sum(motifs.values())} ont ete eliminees "
        f"({detail})."
    )
    phrases.append(resultat["k_max_rule"])

    if retenu is None:
        phrases.append(
            "Aucune partition ne survit. Tout jeu de donnees accepte une partition en "
            "k classes ; celles essayees ici ne font pas mieux que des donnees dont on "
            "a permute chaque colonne independamment. Conclusion : aucune structure de "
            "groupes detectee."
        )
        return phrases

    phrases.append(resultat["selection_reason"])
    phrases.append(
        f"Partition retenue : {retenu.algorithm}, {retenu.k} classes, silhouette "
        f"{retenu.silhouette:.4f} contre un seuil de criblage de {retenu.null_threshold:.4f} "
        f"sur donnees permutees (moyenne {retenu.sil_null_mean:.4f}), puis confirmee par le "
        f"test exact : p = {retenu.p_permutation:.4f} sur {retenu.n_permutations} "
        f"permutations, seuil corrige du nombre de candidats essayes. Stabilite : ARI "
        f"moyen {retenu.ari_mean:.3f}"
        + (f" (ecart-type {retenu.ari_std:.3f})." if retenu.ari_std is not None else ".")
    )
    if resultat["reassignment_ari"] is not None:
        phrases.append(
            f"Reaffectation : un classifieur entraine sur 80 % des points retrouve les "
            f"classes des 20 % restants avec un ARI de "
            f"{resultat['reassignment_ari']:.3f}."
        )

    for classe in resultat["clusters"]:
        traits = ", ".join(
            f"{d['variable']} {d['standardized_gap']:+.2f} ecart-type"
            for d in classe["discriminantes"]
        )
        phrases.append(
            f"Classe {classe['classe']} : {classe['effectif']} observations "
            f"({100 * classe['part']:.1f} %), caracterisee par {traits}."
        )
    return phrases
