"""Orchestration des branches et comparaison honnete.

Plusieurs facons de modeliser une meme cible sont essayees, puis comparees. La
comparaison est le seul endroit de tout le module ou une erreur ne se voit pas
du tout : chaque branche prise isolement peut etre juste, et le classement
faux.

Quatre regles la gouvernent, et aucune n'est negociable :

* **memes decoupes.** Un unique jeu de plis est cree au depart et distribue a
  toutes les branches. Comparer deux branches sur des decoupes differentes
  mesure la chance du tirage autant que la qualite des modeles ;
* **tout s'apprend dans le pli d'apprentissage.** La mise a l'echelle,
  l'imputation, l'ACP, **le partitionnement**, le criblage des variables et le
  choix du modele. C'est la faute classique de ce genre de comparaison : un
  partitionnement ajuste sur toutes les donnees rend la branche qui l'emploie
  artificiellement gagnante, et le chiffre obtenu ressemble en tout point a un
  bon resultat ;
* **memes lignes.** Une ligne qu'une branche ne sait pas predire est retiree
  pour **toutes**, et le compte est annonce. Sinon les branches ne repondent
  pas a la meme question ;
* **une reference.** La moyenne de la cible. Une branche qui ne bat pas la
  moyenne est declaree sans valeur, en toutes lettres -- c'est le seul moyen
  d'empecher qu'un classement designe un gagnant la ou il n'y a rien a gagner.

Le departage suit la **regle a une erreur type** : la meilleure erreur gagne,
sauf si une branche plus simple est a moins d'une erreur type, auquel cas la
plus simple l'emporte. Un ecart plus petit que l'incertitude de la mesure n'est
pas un ecart.

**Deux metriques, jamais melangees.** Une cible numerique se juge en RMSE. Une
cible categorielle -- ou une cible numerique binarisee par un seuil declare --
bascule **toutes** les branches en taux d'erreur de classification, regressions
comprises : elles sont alors seuillees, seuil choisi dans le pli
d'apprentissage. C'est la condition pour que la branche automate, qui rend une
etiquette et non un nombre, entre dans la comparaison sans la fausser. Comparer
un taux d'erreur a une RMSE ne veut rien dire, et designer un gagnant sur cette
base encore moins.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from ..errors import AnalysisError
from .clustering import prepare_matrix
from .features import FeatureSet, add_crossings, build_features, screen_univariate
from .nombres import arrondir
from .regression import (
    ModelFit,
    build_folds,
    folds_fingerprint,
    k_max_rule,
    rechercher,
    select_best,
)

#: De la plus simple a la plus complexe. C'est cet ordre qui tranche quand deux
#: branches sont a moins d'une erreur type l'une de l'autre.
#:
#: `clusters_transfert` n'y figure plus (to_do_analysis_refonte.md §3.5) : elle
#: cumulait les deux prealables non satisfaits de « transfert » et de
#: « clusters », aucun chemin du code ne pouvait la rendre applicable, et elle
#: ajoutait une ligne morte a chaque tableau de decision.
ORDRE_SIMPLICITE: tuple[str, ...] = (
    "directe",
    "automate",
    "transfert",
    "clusters",
)

BRANCHES: tuple[str, ...] = ORDRE_SIMPLICITE

#: Pourquoi la branche « transfert » n'est jamais applicable -- la vraie raison,
#: pas seulement « aucun couple declare ».
RAISON_TRANSFERT = (
    "aucun mecanisme de groupement par essai n'existe : la branche exigerait un "
    "descripteur de fonction de transfert par enregistrement, donc un identifiant "
    "d'essai et l'assemblage des descripteurs en variables explicatives. Declarer un "
    "couple de signaux ne suffirait pas. Pour un seul couple, utilise l'operation "
    "`transformee/transfer`."
)

#: Ce que la branche « clusters » est, et ce qu'elle n'est pas -- dit en toutes
#: lettres, dans le rapport comme dans ce qui revient a l'agent (§3.3).
NOTE_CLUSTERS = (
    "La branche « clusters » est une partition KMeans a k heuristique "
    "(max(2, min(max_clusters, n // min_cluster_size, sqrt(n/2)))), refaite dans "
    "chaque pli. La reference nulle par permutation, la stabilite ARI et la "
    "parcimonie de l'operation `clustering/cluster` ne s'y appliquent pas."
)

#: Sous ce nombre de lignes, une classe ne recoit pas de modele propre.
MIN_LIGNES_CLASSE = 20

#: Comment nommer la metrique dans les phrases rendues. Le nom circule avec le
#: chiffre : « 0,08 » ne dit pas s'il s'agit d'une RMSE ou d'un taux d'erreur,
#: et les deux ne se comparent pas.
LIBELLES_METRIQUE: dict[str, str] = {
    "rmse": "RMSE",
    "taux_erreur": "taux d'erreur",
}


#: Champs dont la valeur ne change plus, apres construction, que par une
#: methode dediee (to_do §3.7).
_VERROUILLES = frozenset({"statut", "raison", "metrique"})


@dataclass
class BranchResult:
    """Le sort d'une branche : applicable ou non, et ce qu'elle vaut.

    `erreur_cv` porte la metrique de comparaison, quelle qu'elle soit, et
    `metrique` dit laquelle. Deux champs plutot qu'un nom de champ par metrique :
    la regle a une erreur type et le tableau de decision n'ont ainsi qu'un seul
    chemin de code, donc une seule occasion de se tromper.

    **`statut`, `raison` et `metrique` se posent a la construction, puis ne
    changent que par `declarer_sans_valeur()`, `retenir()` ou
    `ecarter_a_une_erreur_type()`** -- jamais par affectation, y compris a
    distance (§3.7). La construction reste ouverte : les branches non
    applicables et les fixtures de test la font legitimement.
    """

    nom: str
    applicable: bool = True
    raison: str = ""
    metrique: str = "rmse"
    erreur_cv: float | None = None
    erreur_cv_sd: float | None = None
    erreur_cv_se: float | None = None
    mae_cv: float | None = None
    r2_cv: float | None = None
    exactitude_cv: float | None = None
    n_parametres: int | None = None
    aicc: float | None = None
    statut: str = "evaluee"
    detail: dict[str, Any] = field(default_factory=dict)
    predictions: Any = None
    labels: Any = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "_construit", True)

    def __setattr__(self, nom: str, valeur: Any) -> None:
        if nom in _VERROUILLES and getattr(self, "_construit", False):
            raise AttributeError(
                f"`{nom}` d'une branche ne s'affecte pas apres construction : passe par "
                "declarer_sans_valeur(), retenir() ou ecarter_a_une_erreur_type()."
            )
        object.__setattr__(self, nom, valeur)

    def _transition(self, statut: str, raison: str | None = None) -> None:
        object.__setattr__(self, "statut", statut)
        if raison is not None:
            object.__setattr__(self, "raison", raison)

    def declarer_sans_valeur(self, raison: str) -> None:
        """Ne bat pas la reference triviale : elle sort du classement."""
        self._transition("sans valeur", raison)

    def retenir(self) -> None:
        self._transition("retenue")

    def ecarter_a_une_erreur_type(self) -> None:
        """Meilleure en chiffre, mais une branche plus simple tient dans son
        incertitude : c'est la plus simple qui est retenue."""
        self._transition("ecartee a 1 SE")

    @property
    def rang_simplicite(self) -> int:
        return ORDRE_SIMPLICITE.index(self.nom) if self.nom in ORDRE_SIMPLICITE else 99

    @property
    def sorties(self) -> Any:
        """Ce que la branche rend et qui sera juge : etiquettes ou valeurs.

        La branche automate ne produit **que** des etiquettes -- elle n'a pas de
        valeur continue a seuiller. C'est ici que la comparaison choisit ce
        qu'elle regarde, une fois pour toutes.
        """
        return self.labels if self.labels is not None else self.predictions

    def to_dict(self) -> dict[str, Any]:
        return {
            "branche": self.nom,
            "applicable": self.applicable,
            "raison": self.raison,
            "metrique": self.metrique,
            "erreur_cv": _r(self.erreur_cv),
            "erreur_cv_sd": _r(self.erreur_cv_sd),
            "erreur_cv_se": _r(self.erreur_cv_se),
            "mae_cv": _r(self.mae_cv),
            "r2_cv": _r(self.r2_cv),
            "exactitude_cv": _r(self.exactitude_cv),
            "parametres": self.n_parametres,
            "aicc": _r(self.aicc),
            "statut": self.statut,
        }

    def resume_agent(self) -> dict[str, Any]:
        """`to_dict()` **plus** le contenu utile de `detail` (§2.4, §3.5).

        Sans cette fusion, le rapport savait dire la formule du modele complet,
        la regle de classes ou le budget d'Occam, et la reponse a l'agent ne le
        savait pas. Les listes par pli sont agregees (compte, min, max,
        moyenne) : leur detail complet reste dans le rapport HTML.
        """
        resume = self.to_dict()
        if self.detail:
            resume["detail"] = {
                cle: _agreger(valeur) if cle.endswith("_par_pli") else _json_simple(valeur)
                for cle, valeur in self.detail.items()
            }
        if self.nom == "clusters":
            resume["note"] = NOTE_CLUSTERS
        return resume


def _agreger(valeur: Any) -> Any:
    """Une liste par pli, resumee : compte, min, max, moyenne.

    Une liste de listes (termes par pli) se resume par la taille de chaque
    element ; une liste de dictionnaires par le seul compte.
    """
    if not isinstance(valeur, list | tuple):
        return _json_simple(valeur)
    nombres: list[float] = []
    for element in valeur:
        if isinstance(element, list | tuple):
            nombres.append(float(len(element)))
        elif isinstance(element, int | float) and not isinstance(element, bool):
            nombres.append(float(element))
    if not nombres:
        return {"n": len(valeur)}
    return {
        "n": len(valeur),
        "min": _r(min(nombres)),
        "max": _r(max(nombres)),
        "moyenne": _r(sum(nombres) / len(nombres)),
    }


def _json_simple(valeur: Any) -> Any:
    from ..empreinte import json_sur

    return json_sur(valeur)


def _r(valeur: Any, chiffres: int = 6) -> float | None:
    """L'arrondi du module (`nombres.arrondir`), a six chiffres par defaut."""
    return arrondir(valeur, chiffres)


# ------------------------------------------------------- schema local a un pli


def schema_local(frame: Any, schema: dict[str, Any], masque: Any) -> dict[str, Any]:
    """Recalcule les bornes de domaine sur les seules lignes d'apprentissage.

    Les indicateurs `strictly_positive` / `has_zero` / `has_negative` decident
    quelles fonctions sont admissibles. Les lire sur l'ensemble des donnees
    laisserait le pli de test decider de la forme du modele -- une fuite tenue,
    mais une fuite.
    """
    import numpy as np
    import pandas as pd

    colonnes = []
    for meta in schema["columns"]:
        copie = dict(meta)
        nom = meta["name"]
        if nom in frame.columns and meta.get("type") in {"float", "int"}:
            valeurs = pd.to_numeric(frame.loc[masque, nom], errors="coerce").to_numpy(
                dtype="float64"
            )
            valeurs = valeurs[np.isfinite(valeurs)]
            if valeurs.size:
                copie["has_negative"] = bool(np.any(valeurs < 0))
                copie["has_zero"] = bool(np.any(valeurs == 0))
                copie["strictly_positive"] = bool(np.all(valeurs > 0))
        colonnes.append(copie)
    return {**schema, "columns": colonnes}


# ------------------------------------------------- une regression dans un pli


@dataclass
class ModelePli:
    """Le modele choisi dans un pli, et de quoi predire ailleurs."""

    modele: ModelFit
    design: Any
    termes: tuple[str, ...]

    def predire(self, indices: Any) -> Any:
        import numpy as np

        matrice = np.column_stack(
            [np.ones(len(indices))]
            + [self.design[t].to_numpy(dtype="float64")[indices] for t in self.termes]
        )
        return matrice @ np.asarray(self.modele.coefficients, dtype="float64")


def regression_sur(
    frame: Any,
    schema: dict[str, Any],
    cible: Any,
    entrees: list[str],
    apprentissage: Any,
    options: dict[str, Any],
    reglages: dict[str, Any],
    *,
    k_max_force: int | None = None,
) -> ModelePli | None:
    """Choisit un modele sur les lignes d'apprentissage, applicable partout.

    Les variables sont construites pour **toutes** les lignes mais definies par
    les seules lignes d'apprentissage : c'est ce qui permet de predire le pli de
    test sans qu'il ait participe a quoi que ce soit.
    """
    import numpy as np

    masque = np.asarray(apprentissage, dtype=bool)
    local = schema_local(frame, schema, masque)
    features = build_features(
        frame,
        local,
        entrees,
        functions=options.get("functions"),
        allow_shift=bool(options.get("allow_shift", False)),
        stats_mask=masque,
    )
    if not features.variables:
        return None

    top = int(reglages["screen_top_features"])
    cible_train = np.asarray(cible, dtype="float64")[masque]
    # Le criblage ne voit que les lignes d'apprentissage : c'est precisement ce
    # que §4 signale comme fuite dans son usage direct, et que §6 supprime.
    vue = FeatureSet(frame=features.frame.loc[masque], variables=features.variables)
    pre, _ = screen_univariate(vue, cible_train, top=top)
    add_crossings(
        features,
        max_order=int(options.get("max_interaction_order", 2)),
        retenues=pre,
        budget=10 * top,
    )
    vue = FeatureSet(frame=features.frame.loc[masque], variables=features.variables)
    retenues, _ = screen_univariate(vue, cible_train, top=top)
    if not retenues:
        return None

    n_train = int(masque.sum())
    k_max, _ = k_max_rule(
        n_train, int(reglages["obs_per_term"]), int(reglages["max_terms"])
    )
    if k_max_force is not None:
        k_max = max(1, min(k_max, k_max_force))

    design_train = features.frame.loc[masque, retenues].reset_index(drop=True)
    # Recherche par faisceau, jamais exhaustive : la selection est refaite dans
    # chaque pli, et une enumeration complete multipliee par quinze plis coute
    # des minutes pour un classement que le faisceau donne deja.
    modeles = rechercher(
        design_train,
        cible_train,
        retenues,
        k_max,
        exhaustive=False,
        largeur=int(reglages["beam_width"]),
        poids=None,
        reglages=reglages,
    )
    survivants = [m for m in modeles if m.status == "retenu"]
    # Faute de survivant, on retient le meilleur AICc parmi les ajustables :
    # dans un pli, refuser de predire ferait perdre la ligne pour toutes les
    # branches, ce qui fausserait la comparaison plus que le terme negligeable.
    candidats = survivants or [m for m in modeles if m.coefficients]
    choisi = select_best(candidats) if survivants else _meilleur_aicc(candidats)
    if choisi is None:
        return None
    return ModelePli(modele=choisi, design=features.frame, termes=choisi.terms)


def _meilleur_aicc(modeles: list[ModelFit]) -> ModelFit | None:
    return min(modeles, key=lambda m: m.aicc) if modeles else None


# ----------------------------------------------------------------- branche A


def branche_directe(
    frame: Any,
    schema: dict[str, Any],
    cible: Any,
    entrees: list[str],
    folds: list[tuple[Any, Any]],
    options: dict[str, Any],
    reglages: dict[str, Any],
    cible01: Any = None,
) -> tuple[Any, Any, int, dict[str, Any]]:
    """Regression sur les parametres bruts. C'est la reference des autres branches.

    Quand `cible01` est fourni, la comparaison se joue en classification : les
    valeurs predites sont seuillees, et le seuil est choisi sur les seules
    lignes d'apprentissage du pli. Le choisir sur le pli de test rendrait cette
    branche artificiellement bonne face a l'automate, qui ne se seuille pas.
    """
    import numpy as np

    n = len(cible)
    predictions = np.full(n, np.nan)
    labels = np.full(n, np.nan) if cible01 is not None else None
    y01 = np.asarray(cible01, dtype="float64") if cible01 is not None else None
    termes: list[int] = []
    seuils: list[float] = []
    for train, test in folds:
        masque = np.zeros(n, dtype=bool)
        masque[train] = True
        modele = regression_sur(frame, schema, cible, entrees, masque, options, reglages)
        if modele is None:
            continue
        predictions[test] = modele.predire(test)
        termes.append(modele.modele.k)
        if labels is not None:
            apprentissage = np.flatnonzero(masque)
            seuil = seuil_optimal(modele.predire(apprentissage), y01[apprentissage])
            _poser_labels(labels, test, predictions, seuil)
            seuils.append(round(seuil, 6))

    complet = regression_sur(
        frame, schema, cible, entrees, np.ones(n, dtype=bool), options, reglages
    )
    parametres = (complet.modele.k + 1) if complet else 1
    detail = {
        "termes_par_pli": termes,
        "modele_complet": complet.modele.to_dict() if complet else None,
        "termes": list(complet.termes) if complet else [],
    }
    if seuils:
        detail["seuils_par_pli"] = seuils
    return predictions, labels, parametres, detail


# ----------------------------------------------------- seuillage d'une branche


def seuil_optimal(scores: Any, cible01: Any) -> float:
    """Seuil de classification qui minimise l'erreur sur les lignes fournies.

    Appele avec les seules lignes d'apprentissage du pli. Balaye les milieux
    entre valeurs consecutives distinctes, ce qui couvre toutes les partitions
    possibles sans en privilegier aucune.
    """
    import numpy as np

    valeurs = np.asarray(scores, dtype="float64")
    y = np.asarray(cible01, dtype="float64")
    bons = np.isfinite(valeurs) & np.isfinite(y)
    if not np.any(bons):
        return 0.5
    valeurs, y = valeurs[bons], y[bons]
    uniques = np.unique(valeurs)
    if uniques.size < 2:
        return float(uniques[0])
    candidats = (uniques[:-1] + uniques[1:]) / 2.0
    erreurs = np.array(
        [float(np.mean((valeurs > s).astype("float64") != y)) for s in candidats]
    )
    # departage : le plus petit seuil, car `argmin` rend le premier minimum et
    # `candidats` est croissant. Deux executions rendent ainsi le meme nombre.
    return float(candidats[int(np.argmin(erreurs))])


def _poser_labels(labels: Any, indices: Any, predictions: Any, seuil: float) -> None:
    """Applique au pli de test le seuil choisi dans son pli d'apprentissage.

    Une valeur non finie ne devient pas une etiquette : elle reste absente, et
    la ligne sortira de la comparaison pour toutes les branches a la fois.
    """
    import numpy as np

    idx = np.asarray(indices, dtype=int)
    brut = np.asarray(predictions, dtype="float64")[idx]
    valeurs = np.full(idx.shape[0], np.nan)
    fini = np.isfinite(brut)
    valeurs[fini] = (brut[fini] > seuil).astype("float64")
    labels[idx] = valeurs


# ----------------------------------------------------------------- branche C


def branche_clusters(
    frame: Any,
    schema: dict[str, Any],
    cible: Any,
    entrees: list[str],
    folds: list[tuple[Any, Any]],
    options: dict[str, Any],
    reglages: dict[str, Any],
    cluster_reglages: dict[str, Any],
    cible01: Any = None,
) -> tuple[Any, Any, int, dict[str, Any]]:
    """Partition puis regression par classe, tout appris dans le pli.

    Le cout de la branche comprend **la partition elle-meme** : les modeles par
    classe plus `K - 1` parametres. Sans ce terme, une branche par classes gagne
    toujours, pour de mauvaises raisons -- elle dispose de plus de degres de
    liberte sans jamais les payer.
    """
    import numpy as np
    from sklearn.cluster import KMeans
    from sklearn.neighbors import KNeighborsClassifier

    n = len(cible)
    predictions = np.full(n, np.nan)
    labels = np.full(n, np.nan) if cible01 is not None else None
    y01 = np.asarray(cible01, dtype="float64") if cible01 is not None else None
    k_global, _ = k_max_rule(n, int(reglages["obs_per_term"]), int(reglages["max_terms"]))
    k_classe_max = max(1, k_global - 1)
    tailles: list[int] = []
    seuils: list[float] = []

    for train, test in folds:
        masque = np.zeros(n, dtype=bool)
        masque[train] = True
        try:
            prep = prepare_matrix(frame, schema, entrees, options, fit_mask=masque)
        except AnalysisError:
            continue

        n_classes = _nombre_de_classes(int(masque.sum()), cluster_reglages)
        modele = KMeans(
            n_clusters=n_classes, n_init=10, random_state=int(reglages["seed"])
        )
        etiquettes_train = modele.fit_predict(prep.matrix[masque])
        classifieur = KNeighborsClassifier(n_neighbors=min(5, int(masque.sum())))
        classifieur.fit(prep.matrix[masque], etiquettes_train)
        etiquettes = classifieur.predict(prep.matrix)
        etiquettes[masque] = etiquettes_train
        tailles.append(n_classes)

        pred_train = _predire_par_classe(
            frame, schema, cible, entrees, masque, etiquettes, test,
            predictions, options, reglages, k_classe_max,
        )
        if labels is not None:
            apprentissage = np.flatnonzero(masque)
            seuil = seuil_optimal(pred_train[apprentissage], y01[apprentissage])
            _poser_labels(labels, test, predictions, seuil)
            seuils.append(round(seuil, 6))

    parametres = _cout_partition(
        frame, schema, cible, entrees, options, reglages, cluster_reglages, k_classe_max
    )
    detail = {
        "classes_par_pli": tailles,
        "k_max_classe": k_classe_max,
        "regle_k_max_classe": (
            f"k_max_classe = max(1, min(k_max_global - 1 = {k_classe_max}, "
            f"n_classe // {reglages['obs_per_term']}))"
        ),
    }
    if seuils:
        detail["seuils_par_pli"] = seuils
    return predictions, labels, parametres, detail


def _nombre_de_classes(n_train: int, cluster_reglages: dict[str, Any]) -> int:
    """Nombre de classes du pli, borne comme en §5."""
    plancher = max(2, n_train // int(cluster_reglages["min_cluster_size"]))
    return max(2, min(int(cluster_reglages["max_clusters"]), plancher, int(math.sqrt(n_train / 2))))


def _predire_par_classe(
    frame: Any,
    schema: dict[str, Any],
    cible: Any,
    entrees: list[str],
    masque: Any,
    etiquettes: Any,
    test: Any,
    predictions: Any,
    options: dict[str, Any],
    reglages: dict[str, Any],
    k_classe_max: int,
) -> Any:
    """Un modele par classe, avec repli sur le modele global.

    Une classe trop petite ne recoit pas de modele propre : ses points sont
    rattaches au modele global. Les laisser sans prediction reviendrait a
    retirer des lignes pour cette branche seulement, donc a comparer des
    branches qui ne repondent pas a la meme question.

    Renvoie aussi les predictions **sur les lignes d'apprentissage du pli** :
    c'est ce dont le seuil de classification a besoin, et il n'a pas le droit
    de regarder ailleurs.
    """
    import numpy as np

    predictions_train = np.full(len(predictions), np.nan)
    global_modele = regression_sur(frame, schema, cible, entrees, masque, options, reglages)
    for classe in np.unique(etiquettes[masque]):
        dans_train = masque & (etiquettes == classe)
        cibles_test = np.array([i for i in test if etiquettes[i] == classe], dtype=int)
        modele = None
        if int(dans_train.sum()) >= MIN_LIGNES_CLASSE:
            modele = regression_sur(
                frame, schema, cible, entrees, dans_train, options, reglages,
                k_max_force=k_classe_max,
            )
        modele = modele or global_modele
        if modele is None:
            continue
        if cibles_test.size:
            predictions[cibles_test] = modele.predire(cibles_test)
        indices_train = np.flatnonzero(dans_train)
        if indices_train.size:
            predictions_train[indices_train] = modele.predire(indices_train)
    return predictions_train


def _cout_partition(
    frame: Any,
    schema: dict[str, Any],
    cible: Any,
    entrees: list[str],
    options: dict[str, Any],
    reglages: dict[str, Any],
    cluster_reglages: dict[str, Any],
    k_classe_max: int,
) -> int:
    """`somme (k_c + 1) + (K - 1)` : les modeles **et** la partition."""
    import numpy as np
    from sklearn.cluster import KMeans

    n = len(cible)
    tout = np.ones(n, dtype=bool)
    try:
        prep = prepare_matrix(frame, schema, entrees, options, fit_mask=tout)
    except AnalysisError:
        return 1
    n_classes = _nombre_de_classes(n, cluster_reglages)
    etiquettes = KMeans(
        n_clusters=n_classes, n_init=10, random_state=int(reglages["seed"])
    ).fit_predict(prep.matrix)

    total = n_classes - 1
    for classe in np.unique(etiquettes):
        dedans = etiquettes == classe
        if int(dedans.sum()) < MIN_LIGNES_CLASSE:
            continue
        modele = regression_sur(
            frame, schema, cible, entrees, dedans, options, reglages,
            k_max_force=k_classe_max,
        )
        total += (modele.modele.k + 1) if modele else 1
    return total


# ----------------------------------------------------------------- branche D


def branche_automate(
    frame: Any,
    schema: dict[str, Any],
    cible01: Any,
    entrees: list[str],
    folds: list[tuple[Any, Any]],
    options: dict[str, Any],
    reglages: dict[str, Any],
) -> tuple[Any, int, dict[str, Any]]:
    """Automate a seuil, chaine refaite dans chaque pli -- seuils compris.

    Cette branche rend une etiquette, jamais un nombre : elle n'a pas de seuil
    de decision a choisir, la ou les regressions en ont un. C'est exactement
    pourquoi la comparaison entiere bascule en classification des que cette
    branche est applicable.

    Le cout declare est `L_model` converti en equivalent-parametres
    `L_model / (0,5 log2 N)` : les bits et les parametres sont deux monnaies, et
    le departage de parcimonie a besoin qu'elles soient converties, pas
    juxtaposees.
    """
    import numpy as np
    import pandas as pd

    from .automaton_learn import bits_to_parameters, encoder

    n = len(cible01)
    labels = np.full(n, np.nan)
    matrice = (
        frame[entrees].apply(pd.to_numeric, errors="coerce").to_numpy(dtype="float64")
    )
    y = np.asarray(cible01, dtype="float64")
    etats: list[int] = []
    longueurs: list[int] = []

    for train, test in folds:
        masque = np.zeros(n, dtype=bool)
        masque[train] = True
        chaine = _chaine_pli(matrice, y, entrees, masque, options, reglages)
        if chaine is None:
            continue
        automate = chaine.retenu.automaton
        indices = np.asarray(test, dtype=int)
        exemples = encoder(
            matrice[indices],
            [f"r{i:07d}" for i in indices],
            chaine.encoding,
            "statique",
            np.nan_to_num(y[indices]).astype("int64"),
        )
        labels[indices] = [
            float(automate.predict_sequence(exemple.symbols)) for exemple in exemples
        ]
        etats.append(automate.n_states)
        longueurs.append(chaine.retenu.l_model)

    complet = _chaine_pli(matrice, y, entrees, np.ones(n, dtype=bool), options, reglages)
    l_model = complet.retenu.l_model if complet else (max(longueurs) if longueurs else 0)
    equivalents = bits_to_parameters(l_model, n)
    detail = {
        "etats_par_pli": etats,
        "L_model_par_pli": longueurs,
        "L_model": l_model,
        "parametres_equivalents": round(equivalents, 3),
        "regle_parametres": "parametres = L_model / (0,5 log2 N), arrondi",
        "n_states": complet.retenu.automaton.n_states if complet else None,
        "m_max": complet.m_max if complet else None,
        "occam": complet.occam if complet else None,
        "selection": complet.motif if complet else "",
        "model_hash": (
            complet.retenu.automaton.model_hash(complet.encoding) if complet else None
        ),
    }
    return labels, max(1, int(round(equivalents))), detail


def _chaine_pli(
    matrice: Any,
    etiquettes: Any,
    entrees: list[str],
    masque: Any,
    options: dict[str, Any],
    reglages: dict[str, Any],
) -> Any:
    """Seuils, alphabet, APTA, fusion et selection sur les seules lignes du masque.

    Aucun raccourci : c'est la meme fonction qu'appelle l'etape
    `automate/automaton` du plan sur l'ensemble complet. Recalculer les seuils une seule fois, globalement,
    donnerait un taux d'erreur optimiste et faux -- la faute que §6 combat
    partout ailleurs.
    """
    import numpy as np

    from .automaton import MAX_STATES
    from .automaton_learn import chaine_complete

    indices = np.flatnonzero(np.asarray(masque, dtype=bool))
    strategie = str(options.get("merge_strategy") or "auto")
    try:
        return chaine_complete(
            matrice[indices],
            np.nan_to_num(np.asarray(etiquettes, dtype="float64")[indices]).astype("int64"),
            [f"r{i:07d}" for i in indices],
            entrees,
            mode="statique",
            regime="equilibre",
            strategy="edsm" if strategie == "auto" else strategie,
            options=options,
            reglages={**reglages, "max_states": int(options.get("max_states") or MAX_STATES)},
        )
    except AnalysisError:
        # Un pli sans seuil exploitable ne predit rien : ses lignes sortiront de
        # la comparaison pour toutes les branches, ce qui est la regle.
        return None


# ------------------------------------------------------------------ metriques


def evaluer(predictions: Any, cible: Any, folds: list[tuple[Any, Any]]) -> dict[str, Any]:
    """`RMSE`, `MAE` et `R2` hors echantillon, pli par pli puis resumes.

    L'erreur type est calculee entre plis : c'est elle qui dit si un ecart entre
    deux branches depasse l'incertitude de la mesure.
    """
    import numpy as np

    y = np.asarray(cible, dtype="float64")
    pred = np.asarray(predictions, dtype="float64")
    par_pli: list[float] = []
    for _, test in folds:
        indices = np.asarray(test, dtype=int)
        valides = np.isfinite(pred[indices]) & np.isfinite(y[indices])
        if not np.any(valides):
            continue
        erreurs = y[indices][valides] - pred[indices][valides]
        par_pli.append(float(np.sqrt(np.mean(erreurs**2))))

    valides = np.isfinite(pred) & np.isfinite(y)
    if not np.any(valides) or not par_pli:
        return {"rmse": None, "rmse_sd": None, "rmse_se": None, "mae": None, "r2": None}

    residus = y[valides] - pred[valides]
    variance = float(np.sum((y[valides] - np.mean(y[valides])) ** 2))
    tableau = np.asarray(par_pli, dtype="float64")
    return {
        "rmse": float(np.mean(tableau)),
        "rmse_sd": float(np.std(tableau)),
        "rmse_se": float(np.std(tableau) / math.sqrt(len(par_pli))),
        "mae": float(np.mean(np.abs(residus))),
        "r2": 1.0 - float(np.sum(residus**2)) / variance if variance > 0 else None,
        "n_predites": int(np.sum(valides)),
    }


def evaluer_classes(
    labels: Any, cible01: Any, folds: list[tuple[Any, Any]]
) -> dict[str, Any]:
    """Taux d'erreur hors echantillon, pli par pli puis resume.

    Meme structure que `evaluer` : moyenne des plis, ecart-type entre plis, et
    erreur type. C'est cette derniere qui alimente la regle a une erreur type,
    exactement comme en regression -- une seule regle de departage pour les deux
    metriques.
    """
    import numpy as np

    y = np.asarray(cible01, dtype="float64")
    pred = np.asarray(labels, dtype="float64")
    par_pli: list[float] = []
    for _, test in folds:
        indices = np.asarray(test, dtype=int)
        valides = np.isfinite(pred[indices]) & np.isfinite(y[indices])
        if not np.any(valides):
            continue
        par_pli.append(float(np.mean(pred[indices][valides] != y[indices][valides])))

    valides = np.isfinite(pred) & np.isfinite(y)
    if not np.any(valides) or not par_pli:
        return {
            "erreur": None, "erreur_sd": None, "erreur_se": None,
            "exactitude": None, "n_predites": 0,
        }

    tableau = np.asarray(par_pli, dtype="float64")
    return {
        "erreur": float(np.mean(tableau)),
        "erreur_sd": float(np.std(tableau)),
        "erreur_se": float(np.std(tableau) / math.sqrt(len(par_pli))),
        "exactitude": 1.0 - float(np.mean(pred[valides] != y[valides])),
        "n_predites": int(np.sum(valides)),
    }


def aicc_groupe(predictions: Any, cible: Any, n_parametres: int) -> float | None:
    """AICc calcule sur l'ensemble des points, avec le cout complet de la branche."""
    import numpy as np

    y = np.asarray(cible, dtype="float64")
    pred = np.asarray(predictions, dtype="float64")
    valides = np.isfinite(pred) & np.isfinite(y)
    n = int(np.sum(valides))
    if n <= n_parametres + 1:
        return None
    rss = float(np.sum((y[valides] - pred[valides]) ** 2))
    if rss <= 0:
        return None
    aic = n * math.log(rss / n) + 2.0 * n_parametres
    return aic + 2.0 * n_parametres * (n_parametres + 1) / (n - n_parametres - 1)


# ---------------------------------------------------------------- comparaison


def lignes_communes(branches: list[BranchResult], n: int) -> Any:
    """Lignes que **toutes** les branches evaluees savent predire.

    Une branche qui predit moins de lignes qu'une autre repond a une question
    plus facile. Le denominateur commun est la seule facon de les comparer.
    """
    import numpy as np

    commun = np.ones(n, dtype=bool)
    for branche in branches:
        if branche.sorties is None:
            continue
        commun &= np.isfinite(np.asarray(branche.sorties, dtype="float64"))
    return commun


def comparer(
    branches: list[BranchResult],
    reference_erreur: float,
    metrique: str = "rmse",
) -> tuple[BranchResult | None, str]:
    """Regle a une erreur type, avec la reference triviale comme plancher.

    Un ecart plus petit que l'incertitude de la mesure n'est pas un ecart : la
    branche la plus simple l'emporte alors, et le texte doit citer les deux
    chiffres pour que le lecteur en juge.

    `metrique` ne change rien au departage -- seulement le nom donne au chiffre
    dans les phrases rendues. Un « 0,08 » sans son unite ne se relit pas.
    """
    libelle = LIBELLES_METRIQUE.get(metrique, metrique)
    evaluees = [
        b
        for b in branches
        if b.applicable and b.erreur_cv is not None and b.statut != "sans valeur"
    ]
    if not evaluees:
        return None, (
            "Aucune branche exploitable : toutes sont non applicables ou ne battent pas "
            f"la reference triviale ({libelle} de reference {reference_erreur:.6g})."
        )

    meilleure = min(evaluees, key=lambda b: b.erreur_cv)
    erreur_type = meilleure.erreur_cv_se or 0.0
    plafond = meilleure.erreur_cv + erreur_type
    plus_simples = [
        b
        for b in evaluees
        if b.rang_simplicite < meilleure.rang_simplicite and b.erreur_cv <= plafond
    ]
    if not plus_simples:
        return meilleure, (
            f"La branche « {meilleure.nom} » obtient le plus faible {libelle} de "
            f"validation croisee ({meilleure.erreur_cv:.6g}) et aucune branche plus "
            f"simple ne s'en approche a moins d'une erreur type ({erreur_type:.6g})."
        )

    retenue = min(plus_simples, key=lambda b: b.rang_simplicite)
    ecart = (
        100.0 * (retenue.erreur_cv - meilleure.erreur_cv) / max(meilleure.erreur_cv, 1e-300)
    )
    # Une transition, par la methode dediee -- plus une affectation a distance
    # sur une branche que cette fonction n'a pas produite.
    meilleure.ecarter_a_une_erreur_type()
    return retenue, (
        f"La branche « {meilleure.nom} » obtient un {libelle} plus faible de "
        f"{ecart:.1f} %, ce qui reste dans l'incertitude de la validation croisee "
        f"(±{erreur_type:.6g}) ; la branche « {retenue.nom} », plus simple, est retenue."
    )


def reference_moyenne(cible: Any, folds: list[tuple[Any, Any]]) -> tuple[Any, float]:
    """Modele de reference : la moyenne du pli d'apprentissage.

    Une branche qui ne bat pas ce modele-la n'apporte rien, et le dire est le
    seul moyen d'eviter qu'un classement designe un gagnant la ou il n'y a rien
    a gagner.
    """
    import numpy as np

    y = np.asarray(cible, dtype="float64")
    predictions = np.full(y.shape[0], np.nan)
    for train, test in folds:
        predictions[test] = float(np.mean(y[train]))
    mesures = evaluer(predictions, y, folds)
    return predictions, float(mesures["rmse"] or 0.0)


def reference_majoritaire(
    cible01: Any, folds: list[tuple[Any, Any]]
) -> tuple[Any, float]:
    """Modele de reference en classification : la classe majoritaire du pli.

    Le pendant exact de `reference_moyenne`. Une branche qui ne bat pas « je
    reponds toujours la classe la plus frequente » n'apporte rien, et sur une
    cible desequilibree c'est le piege le plus courant : 95 % de bonnes reponses
    peut n'etre que 95 % de negatifs.
    """
    import numpy as np

    y = np.asarray(cible01, dtype="float64")
    labels = np.full(y.shape[0], np.nan)
    for train, test in folds:
        apprentissage = y[np.asarray(train, dtype=int)]
        apprentissage = apprentissage[np.isfinite(apprentissage)]
        # departage : la classe positive, pour que l'egalite parfaite ne depende
        # pas de l'ordre des lignes.
        labels[test] = 1.0 if apprentissage.size and apprentissage.mean() >= 0.5 else 0.0
    mesures = evaluer_classes(labels, y, folds)
    return labels, float(mesures["erreur"] or 0.0)


def cible_de_comparaison(
    brut: Any, meta: dict[str, Any], options: dict[str, Any]
) -> dict[str, Any]:
    """Decide si la comparaison se juge en regression ou en classification.

    §8 impose que la branche automate s'evalue sur les **memes** plis et avec la
    **meme** metrique que les autres. Une cible categorielle bascule donc toutes
    les branches en classification. Le choix est fait ici, une seule fois, et
    circule ensuite avec son motif : un lecteur du rapport doit pouvoir dire
    pourquoi il lit un taux d'erreur plutot qu'une RMSE.
    """
    import numpy as np
    import pandas as pd

    seuil = options.get("target_threshold")
    numerique = meta.get("type") in {"float", "int"}

    if numerique:
        valeurs = pd.to_numeric(brut, errors="coerce").to_numpy(dtype="float64")
        if seuil is None:
            return {
                "mode": "regression",
                "y": valeurs,
                "y01": None,
                "positive": None,
                "regle": "cible numerique : les branches sont jugees en RMSE.",
            }
        y01 = np.where(
            np.isfinite(valeurs), (valeurs > float(seuil)).astype("float64"), np.nan
        )
        return {
            "mode": "classification",
            "y": y01,
            "y01": y01,
            "positive": f"> {float(seuil):.6g}",
            "regle": (
                f"cible numerique binarisee par le seuil declare {float(seuil):.6g} : "
                "toutes les branches sont jugees en taux d'erreur."
            ),
        }

    texte = brut.astype("string")
    classes = sorted({str(v) for v in pd.unique(texte.dropna()).tolist()})
    if len(classes) < 2:
        raise AnalysisError(
            f"La cible '{meta['name']}' ne prend qu'une seule valeur : il n'y a rien a "
            "predire."
        )
    positive = options.get("positive_class")
    if positive is None:
        if len(classes) > 2:
            raise AnalysisError(
                f"La cible '{meta['name']}' porte {len(classes)} valeurs distinctes. La "
                "comparaison se joue en un-contre-tous et ne peut pas choisir a ta place "
                "laquelle est la classe positive.",
                hint=f"Passe `positive_class` parmi : {', '.join(classes)}.",
            )
        positive = classes[-1]
    if str(positive) not in classes:
        raise AnalysisError(
            f"`positive_class` vaut '{positive}', absent de la cible "
            f"'{meta['name']}'. Valeurs presentes : {', '.join(classes)}."
        )

    manquant = texte.isna().to_numpy()
    egal = (texte.fillna("") == str(positive)).to_numpy(dtype=bool)
    y01 = np.where(manquant, np.nan, egal.astype("float64"))
    return {
        "mode": "classification",
        "y": y01,
        "y01": y01,
        "positive": str(positive),
        "regle": (
            f"cible categorielle : « {positive} » contre le reste, toutes les branches "
            "jugees en taux d'erreur."
        ),
    }


def run_full(
    frame: Any,
    schema: dict[str, Any],
    target: str,
    inputs: list[str],
    branches: list[str],
    options: dict[str, Any],
    reglages: dict[str, Any],
    cluster_reglages: dict[str, Any],
) -> dict[str, Any]:
    """Evalue les branches demandees, les compare, et designe la gagnante.

    `frame` doit porter un index positionnel continu : les decoupes de
    validation croisee et les masques travaillent en position, et un index
    trou-de-gruyere les ferait pointer ailleurs.
    """
    import numpy as np

    colonnes = {c["name"]: c for c in schema["columns"]}
    if target not in colonnes:
        raise AnalysisError(
            f"Cible '{target}' absente du jeu. Colonnes : {', '.join(colonnes)}."
        )

    entrees = list(inputs) if inputs else [
        nom
        for nom, meta in colonnes.items()
        if nom != target
        and meta.get("type") in {"float", "int"}
        and not meta.get("is_constant")
        and meta.get("role") != "identifiant"
    ]
    if target in entrees:
        raise AnalysisError(
            f"La cible '{target}' figure parmi les variables explicatives. La branche "
            "par classes partitionnerait alors sur la reponse elle-meme, et tout ce qui "
            "suit serait circulaire : le modele retrouverait ce qu'il a servi a "
            "construire.",
            hint=f"Retire '{target}' de `inputs`.",
        )
    if not entrees:
        raise AnalysisError(
            f"Aucune variable explicative exploitable a cote de '{target}'."
        )

    travail = frame.reset_index(drop=True)
    info = cible_de_comparaison(travail[target], colonnes[target], options)
    cible = info["y"]
    utilisables = np.isfinite(cible)
    if int(utilisables.sum()) < int(reglages["min_lignes"]):
        raise AnalysisError(
            f"{int(utilisables.sum())} ligne(s) exploitables pour la cible "
            f"'{target}' : trop peu pour comparer des modeles."
        )
    travail = travail.loc[utilisables].reset_index(drop=True)
    cible = cible[utilisables]
    cible01 = info["y01"][utilisables] if info["y01"] is not None else None
    n = int(cible.size)
    classification = info["mode"] == "classification"
    metrique = "taux_erreur" if classification else "rmse"

    folds = build_folds(
        n, int(reglages["cv_folds"]), int(reglages["cv_repeats"]), int(reglages["seed"])
    )
    empreinte = folds_fingerprint(folds)
    resultats: list[BranchResult] = []
    demandees = list(branches) or list(BRANCHES)
    # Un nom inconnu etait ignore en silence : l'appelant croyait comparer une
    # branche qui ne l'etait pas.
    inconnues = [b for b in demandees if b not in BRANCHES]
    if inconnues:
        raise AnalysisError(
            f"Branche(s) inconnue(s) : {', '.join(inconnues)}. Branches : "
            f"{', '.join(BRANCHES)}."
            + (
                " « clusters_transfert » a ete retiree : aucun chemin ne pouvait la "
                "rendre applicable."
                if "clusters_transfert" in inconnues
                else ""
            )
        )

    # Le nom de la metrique est pose sur **toutes** les lignes, a leur
    # construction, y compris les non applicables : le tableau de decision en
    # tire son en-tete, et une ligne annoncant une autre metrique que ses
    # voisines serait illisible.
    for nom in demandees:
        resultats.append(
            _executer_branche(
                nom, travail, schema, cible, entrees, folds, options, reglages,
                cluster_reglages, cible01, metrique=metrique,
            )
        )

    evaluees = [b for b in resultats if b.sorties is not None]
    commun = lignes_communes(evaluees, n)
    retirees = int(n - commun.sum())

    if classification:
        _, erreur_reference = reference_majoritaire(cible01, folds)
        libelle_reference = "la classe majoritaire du pli d'apprentissage"
    else:
        _, erreur_reference = reference_moyenne(cible, folds)
        libelle_reference = "la moyenne de la cible"

    for branche in evaluees:
        sorties = np.asarray(branche.sorties, dtype="float64").copy()
        sorties[~commun] = np.nan
        if classification:
            mesures = evaluer_classes(sorties, cible01, folds)
            branche.erreur_cv = mesures["erreur"]
            branche.erreur_cv_sd = mesures["erreur_sd"]
            branche.erreur_cv_se = mesures["erreur_se"]
            branche.exactitude_cv = mesures["exactitude"]
            # L'AICc de §6 est gaussien : l'appliquer a des etiquettes 0/1
            # produirait un nombre qui ressemble a un critere sans en etre un.
        else:
            mesures = evaluer(sorties, cible, folds)
            branche.erreur_cv = mesures["rmse"]
            branche.erreur_cv_sd = mesures["rmse_sd"]
            branche.erreur_cv_se = mesures["rmse_se"]
            branche.mae_cv = mesures["mae"]
            branche.r2_cv = mesures["r2"]
            branche.aicc = aicc_groupe(sorties, cible, branche.n_parametres or 1)
        if branche.erreur_cv is None or branche.erreur_cv >= erreur_reference:
            branche.declarer_sans_valeur(
                f"n'ameliore pas {libelle_reference} "
                f"({LIBELLES_METRIQUE[metrique]} {branche.erreur_cv:.6g} contre "
                f"{erreur_reference:.6g})"
                if branche.erreur_cv is not None
                else "aucune prediction exploitable"
            )

    retenue, motif = comparer(resultats, erreur_reference, metrique)
    if retenue is not None:
        retenue.retenir()

    avertissements: list[str] = []
    if retirees:
        avertissements.append(
            f"{retirees} ligne(s) retirees de la comparaison : au moins une branche ne "
            "savait pas les predire. Elles le sont pour toutes, sinon les branches ne "
            "repondraient pas a la meme question."
        )
    if retenue is None:
        avertissements.append(
            f"AUCUNE BRANCHE N'APPORTE QUELQUE CHOSE : aucune ne bat {libelle_reference}. "
            "C'est un resultat -- ces variables n'expliquent pas cette cible."
        )
    if any(b.nom == "clusters" and b.applicable for b in resultats):
        avertissements.append(NOTE_CLUSTERS)
    if classification:
        avertissements.append(
            f"Comparaison en classification ({info['regle']}). Les branches de "
            "regression sont seuillees, seuil choisi dans le pli d'apprentissage : "
            "leur chiffre n'est pas une RMSE et ne se compare pas a celle d'une autre "
            "execution."
        )

    return {
        "target": target,
        "inputs": entrees,
        "n": n,
        "mode": info["mode"],
        "metrique": metrique,
        "positive_class": info["positive"],
        "regle_cible": info["regle"],
        "lignes_retirees": retirees,
        "folds_fingerprint": empreinte,
        "n_folds": len(folds),
        "folds": [[int(i) for i in test] for _, test in folds],
        "reference_erreur": _r(erreur_reference),
        "reference_libelle": libelle_reference,
        "target_std": _r(float(np.std(cible))),
        "branches": resultats,
        "retenue": retenue,
        "motif": motif,
        "settings": dict(reglages),
        "warnings": avertissements,
    }


def _executer_branche(
    nom: str,
    frame: Any,
    schema: dict[str, Any],
    cible: Any,
    entrees: list[str],
    folds: list[tuple[Any, Any]],
    options: dict[str, Any],
    reglages: dict[str, Any],
    cluster_reglages: dict[str, Any],
    cible01: Any = None,
    *,
    metrique: str = "rmse",
) -> BranchResult:
    """Execute une branche, ou explique pourquoi elle ne s'applique pas.

    Une branche non applicable n'est pas une erreur : elle occupe une ligne du
    tableau de decision avec sa raison, ce qui vaut mieux qu'une absence dont
    personne ne saura si elle est un oubli.
    """
    if nom == "directe":
        predictions, labels, parametres, detail = branche_directe(
            frame, schema, cible, entrees, folds, options, reglages, cible01
        )
        return BranchResult(
            nom=nom, metrique=metrique, predictions=predictions, labels=labels,
            n_parametres=parametres, detail=detail,
        )

    if nom == "clusters":
        if len(cible) < 2 * int(cluster_reglages["min_cluster_size"]):
            return BranchResult(
                nom=nom,
                metrique=metrique,
                applicable=False,
                statut="non applicable",
                raison=(
                    f"{len(cible)} lignes pour un minimum de "
                    f"{cluster_reglages['min_cluster_size']} par classe : il en faudrait "
                    f"au moins {2 * int(cluster_reglages['min_cluster_size'])}."
                ),
            )
        predictions, labels, parametres, detail = branche_clusters(
            frame, schema, cible, entrees, folds, options, reglages, cluster_reglages,
            cible01,
        )
        return BranchResult(
            nom=nom, metrique=metrique, predictions=predictions, labels=labels,
            n_parametres=parametres, detail=detail,
        )

    if nom == "transfert":
        return BranchResult(
            nom=nom,
            metrique=metrique,
            applicable=False,
            statut="non applicable",
            raison=RAISON_TRANSFERT,
        )

    return _branche_automate_ou_raison(
        frame, schema, cible01, entrees, folds, options, reglages, metrique
    )


def _branche_automate_ou_raison(
    frame: Any,
    schema: dict[str, Any],
    cible01: Any,
    entrees: list[str],
    folds: list[tuple[Any, Any]],
    options: dict[str, Any],
    reglages: dict[str, Any],
    metrique: str = "rmse",
) -> BranchResult:
    """Filtre les trois cas ou l'automate n'a pas sa place dans la comparaison.

    Le refus de `garantie: "aucune"` est une erreur et non une ligne « non
    applicable » : c'est un reglage que l'appelant a choisi, et le laisser
    passer ferait entrer dans le classement une branche sans borne de
    generalisation, qui gagnerait pour cette seule raison.
    """
    if cible01 is None:
        return BranchResult(
            nom="automate",
            metrique=metrique,
            applicable=False,
            statut="non applicable",
            raison=(
                "la cible est numerique et aucun seuil n'est declare : l'automate rend "
                "une etiquette, pas un nombre. Passe `target_threshold` pour la "
                "binariser, ou vise une cible categorielle."
            ),
        )
    if options.get("sequence_id"):
        return BranchResult(
            nom="automate",
            metrique=metrique,
            applicable=False,
            statut="non applicable",
            raison=(
                "`sequence_id` est declare, mais les plis de §6 decoupent par ligne et "
                "couperaient les suites en deux -- ce qui ferait fuir l'apprentissage "
                "dans le test. Pour le mode sequentiel, une etape automate/automaton "
                "du plan."
            ),
        )
    if str(options.get("garantie", "les_deux")) == "aucune":
        raise AnalysisError(
            "`garantie: \"aucune\"` n'a pas sa place dans une comparaison : la branche "
            "automate y entrerait sans borne de generalisation, et gagnerait pour cette "
            "seule raison.",
            hint="Retire `garantie` (defaut 'les_deux'), ou retire 'automate' de "
            "`branches`. `garantie: \"aucune\"` reste disponible dans une etape "
            "automate/automaton du plan, pour explorer.",
        )

    labels, parametres, detail = branche_automate(
        frame, schema, cible01, entrees, folds, options, reglages
    )
    return BranchResult(
        nom="automate", metrique=metrique, labels=labels, n_parametres=parametres,
        detail=detail,
    )


def divergence_directe(comparaison: dict[str, Any], termes_detailles: list[str]) -> str | None:
    """Avertissement si le modele note par la comparaison et le modele detaille
    separement ne sont pas les memes -- **seulement s'il y a divergence**.

    La branche « directe » cherche par faisceau, sans validation croisee des
    survivants ; la regression detaillee peut chercher exhaustivement. Les deux
    ne sont pas unifiees (arbitrage du §3.5) : le rapport dit donc quand elles
    ne designent pas le meme modele, plutot que de laisser la synthese citer
    l'un et le tableau de decision noter l'autre.
    """
    directe = next(
        (b for b in comparaison["branches"] if b.nom == "directe" and b.applicable), None
    )
    if directe is None:
        return None
    notes = sorted(directe.detail.get("termes") or [])
    detailles = sorted(termes_detailles)
    if notes == detailles:
        return None
    return (
        "DIVERGENCE ENTRE LES DEUX MODELES DE REGRESSION : la branche « directe » de la "
        f"comparaison note le modele [{', '.join(notes) or 'constante seule'}], le modele "
        f"detaille separement retient [{', '.join(detailles) or 'aucun'}]. La comparaison "
        "cherche par faisceau sans validation croisee des survivants ; la regression "
        "detaillee peut chercher exhaustivement. Le chiffre du tableau de decision et la "
        "formule detaillee ne designent donc pas le meme modele."
    )


@dataclass(frozen=True)
class ResultatComparaison:
    """L'objet-resultat de la comparaison (§3.5) : l'**ensemble** des branches,
    la decision et son motif -- pas une `BranchResult` isolee.

    Satisfait le meme contrat a deux methodes que les quatre domaines ; son
    `rapporter()` rend la synthese, le tableau de decision, les donnees
    comparees, chaque branche, la justification et de quoi reproduire. Aucune
    transition d'etat apres construction.
    """

    nom: str
    resultat: dict[str, Any]
    duree_s: float = 0.0

    @property
    def retenue(self) -> BranchResult | None:
        return self.resultat["retenue"]

    def explain(self) -> list[str]:
        from .report import _pourquoi

        return [p for p in [self.resultat["motif"], *_pourquoi(self.resultat)] if p]

    def resume_agent(self) -> dict[str, Any]:
        r = self.resultat
        retenue = self.retenue
        return {
            "target": r["target"],
            "mode": r["mode"],
            "metrique": r["metrique"],
            "metrique_libelle": LIBELLES_METRIQUE[r["metrique"]],
            "n": r["n"],
            "lignes_retirees": r["lignes_retirees"],
            "retenue": retenue.nom if retenue else None,
            "erreur_cv": _r(retenue.erreur_cv) if retenue else None,
            "erreur_cv_sd": _r(retenue.erreur_cv_sd) if retenue else None,
            "reference_erreur": r["reference_erreur"],
            "reference_libelle": r["reference_libelle"],
            "motif": r["motif"],
            "folds_fingerprint": r["folds_fingerprint"],
            "positive_class": r["positive_class"],
            "classement": [b.resume_agent() for b in r["branches"]],
        }

    def report(self) -> dict[str, Any]:
        return {
            "resume": self.resume_agent(),
            "explication": self.explain(),
            "candidats": {
                "evalues": sum(1 for b in self.resultat["branches"] if b.applicable),
                "retenus": 0 if self.retenue is None else 1,
                "ecartes": {
                    b.nom: b.statut
                    for b in self.resultat["branches"]
                    if b is not self.retenue
                },
            },
            "settings": dict(self.resultat["settings"]),
            "warnings": list(self.resultat["warnings"]),
        }

    def rapporter(self, document: Any, *, theme: str, plotly_js: str) -> None:
        from .report import rapporter_comparaison

        # Le titre est echappe au rendu par `Document`, pas ici.
        rapporter_comparaison(
            document,
            self.resultat,
            ancre=f"etape-{self.nom}",
            titre=f"Comparaison des branches — {self.resultat['target']} ({self.nom})",
        )


__all__ = [
    "BRANCHES",
    "LIBELLES_METRIQUE",
    "MIN_LIGNES_CLASSE",
    "NOTE_CLUSTERS",
    "ORDRE_SIMPLICITE",
    "RAISON_TRANSFERT",
    "BranchResult",
    "ResultatComparaison",
    "divergence_directe",
    "ModelePli",
    "aicc_groupe",
    "branche_automate",
    "branche_clusters",
    "branche_directe",
    "build_folds",
    "cible_de_comparaison",
    "comparer",
    "evaluer",
    "evaluer_classes",
    "folds_fingerprint",
    "lignes_communes",
    "reference_majoritaire",
    "reference_moyenne",
    "regression_sur",
    "run_full",
    "schema_local",
    "seuil_optimal",
]
