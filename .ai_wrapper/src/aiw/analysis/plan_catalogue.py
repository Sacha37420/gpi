"""Le catalogue ferme des operations d'un plan d'analyse.

Six couples `domaine`/`operation`, jamais sept (to_do_analysis_refonte.md
§2.2). Un couple absent de `CATALOGUE` est refuse **avant tout calcul**, au
meme titre que `_get_operation()` refuse une operation inconnue cote chantier
cartographique (§4, danger n5).

Chaque entree declare :

* son **arite** -- le nombre de sources qu'elle prend, par operation et non
  par domaine : `transfer` en prend deux, distinctes ;
* ses **parametres admis**, fermes eux aussi : un parametre non prevu est
  refuse a la declaration plutot qu'ignore en silence ;
* sa fonction d'execution, qui rend un objet satisfaisant `ResultatEtape`.

**Danger n1 du to_do, applique ici.** `OperationPlan.executer` est un
`Callable`, mais il n'est peuple que par ce module : aucun chemin ne permet a
un plan d'y faire entrer une fonction. Un plan designe une entree du catalogue
par deux chaines, il ne fournit jamais de code.

Chaque executeur construit l'objet d'operation de son domaine
(`OperationRegression`, `OperationClustering`, `OperationAutomate`, une
`Transformation`, `TransferFunction`, la comparaison) et rend son
objet-resultat : ce dernier porte le contrat du §3.6, et sa restitution passe
par l'unique fonction `rapporter_*` de son domaine.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from ..config import AnalysisConfig
from ..errors import AnalysisError
from .report import Document

# ============================================================== contrat commun


@dataclass(frozen=True)
class JeuEnMemoire:
    """Une source du plan, lue et normalisee, telle qu'une operation la recoit.

    Ne porte aucun chemin (danger n2) : `meta` n'a que le chemin *affiche* et
    l'empreinte du fichier lu.
    """

    nom: str
    frame: Any
    schema: dict[str, Any]
    meta: dict[str, Any]

    def colonne_abscisse(self, demandee: str = "") -> tuple[dict[str, Any], Any]:
        """L'abscisse verifiee et ses valeurs (dates en secondes depuis zero).

        Verifiee **ici, quand une transformee la consomme** -- jamais a la
        construction du jeu, que la regression partage sans avoir d'abscisse
        (to_do §3.2) : unicite colonnes derivees comprises, type numerique ou
        date.
        """
        from .dataset import choisir_abscisse, valeurs_abscisse

        meta = choisir_abscisse(self.schema, demandee)
        return meta, valeurs_abscisse(self.frame, meta)


@dataclass(frozen=True)
class ContexteEtape:
    """Ce qu'une operation recoit : ses jeux, ses parametres, la configuration."""

    nom_sortie: str
    params: dict[str, Any]
    jeux: tuple[JeuEnMemoire, ...]
    config: AnalysisConfig


class ResultatEtape(Protocol):
    """Contrat minimal d'un resultat d'etape (§3.6, deux methodes) plus son report.

    `resume_agent()` rend un `dict` JSON-sur, dont `resultats_rendus_a_l_agent`
    selectionne des cles de premier niveau. `rapporter()` alimente un
    `Document` **recu**, jamais instancie par l'objet lui-meme.
    """

    def resume_agent(self) -> dict[str, Any]: ...

    def report(self) -> dict[str, Any]: ...

    def rapporter(self, document: Document, *, theme: str, plotly_js: str) -> None: ...


@dataclass(frozen=True)
class OperationPlan:
    """Une entree du catalogue ferme."""

    domaine: str
    operation: str
    arite: int
    #: Parametres obligatoires, puis facultatifs. Tout autre nom est refuse.
    requis: tuple[str, ...]
    facultatifs: tuple[str, ...]
    executer: Callable[[ContexteEtape], ResultatEtape]

    @property
    def admis(self) -> tuple[str, ...]:
        return self.requis + self.facultatifs


# ================================================================ utilitaires


def colonnes(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["name"]: c for c in schema["columns"]}


def choisir_colonne(schema: dict[str, Any], nom: str, quoi: str) -> dict[str, Any]:
    """Colonne du schema, ou refus qui liste les colonnes reelles."""
    connues = colonnes(schema)
    if nom not in connues:
        raise AnalysisError(
            f"{quoi} '{nom}' absente du jeu. Colonnes disponibles : {', '.join(connues)}.",
            hint="Les noms de colonnes sont normalises a la lecture : reprends-les tels "
            "que le plan les rend dans ses avertissements de source.",
        )
    return connues[nom]


def serie(frame: Any, colonne: dict[str, Any]) -> Any:
    """Colonne de signal en tableau de flottants, dates en secondes depuis zero.

    L'abscisse, elle, passe par `JeuEnMemoire.colonne_abscisse()`, qui la
    verifie avant de la convertir.
    """
    from .dataset import valeurs_abscisse

    return valeurs_abscisse(frame, colonne)


def reglages_transformee(config: AnalysisConfig, kind: str, options: dict[str, Any]) -> dict[str, Any]:
    """Options d'une transformee : la fenetre par defaut de la configuration,
    puis les defauts **de la classe** (Abel impose `rect` et `none`), puis ce
    que l'appel demande. Imposer la fenetre de la configuration a Abel lui
    faisait ignorer une fenetre qu'il ne veut pas, avec un avertissement a
    chaque appel."""
    from .transforms import transformation

    return {
        "window": config.default_window,
        **transformation(kind).options_par_defaut(),
        **options,
    }


def reglages_regression(config: AnalysisConfig, options: dict[str, Any]) -> dict[str, Any]:
    """Configuration resolue : tout `null` d'`options` retombe sur `AnalysisConfig`.

    Un reglage implicite non trace rend l'analyse irreproductible : le
    dictionnaire produit est repete dans le resultat et dans le rapport.
    """
    defauts = {
        "obs_per_term": config.obs_per_term,
        "max_terms": config.max_terms,
        "screen_top_features": config.screen_top_features,
        "max_models": config.max_models,
        "beam_width": config.beam_width,
        "alpha": config.alpha,
        "beta_min": config.beta_min,
        "delta_r2_min": config.delta_r2_min,
        "cv_folds": config.cv_folds,
        "cv_repeats": config.cv_repeats,
        "seed": config.random_seed,
    }
    return {
        cle: options[cle] if options.get(cle) is not None else valeur
        for cle, valeur in defauts.items()
    }


def reglages_clustering(config: AnalysisConfig, options: dict[str, Any]) -> dict[str, Any]:
    """Reglages resolus de la recherche de partition."""
    return {
        "max_clusters": config.max_clusters,
        "min_cluster_size": options.get("min_cluster_size") or config.min_cluster_size,
        "min_silhouette_gain": options.get("min_silhouette_gain") or config.min_silhouette_gain,
        "stability_draws": options.get("stability_draws") or config.stability_draws,
        "stability_ari_min": config.stability_ari_min,
        "seed": options.get("seed") or config.random_seed,
    }


def _options(ctx: ContexteEtape, *hors: str) -> dict[str, Any]:
    """Les parametres de l'etape moins ceux qui ne sont pas des options."""
    return {cle: valeur for cle, valeur in ctx.params.items() if cle not in hors}


def _entrees(ctx: ContexteEtape) -> list[str]:
    brut = ctx.params.get("inputs") or []
    if not isinstance(brut, list) or not all(isinstance(n, str) for n in brut):
        raise AnalysisError(
            f"Etape '{ctx.nom_sortie}' : `inputs` doit etre une liste de noms de colonnes."
        )
    return list(brut)


def _texte(ctx: ContexteEtape, cle: str) -> str:
    valeur = ctx.params.get(cle)
    if not isinstance(valeur, str) or not valeur.strip():
        raise AnalysisError(
            f"Etape '{ctx.nom_sortie}' : `{cle}` doit etre un nom de colonne non vide."
        )
    return valeur.strip()


# ================================================================ regression

_OPTIONS_REGRESSION = (
    "functions",
    "allow_shift",
    "max_interaction_order",
    "max_terms",
    "obs_per_term",
    "screen_top_features",
    "search",
    "max_models",
    "beam_width",
    "alpha",
    "beta_min",
    "delta_r2_min",
    "cv_folds",
    "cv_repeats",
    "weights",
    "seed",
)


def _regress(ctx: ContexteEtape) -> ResultatEtape:
    from .regression import OperationRegression, SeuilsRegression

    jeu = ctx.jeux[0]
    options = _options(ctx, "target", "inputs", "dqc", "max_plotted_models")
    plafond = ctx.params.get("max_plotted_models")
    return OperationRegression(
        target=_texte(ctx, "target"),
        inputs=tuple(_entrees(ctx)),
        options=options,
        reglages=reglages_regression(ctx.config, options),
        seuils=SeuilsRegression.depuis_params(ctx.params.get("dqc")),
    ).executer(
        jeu.frame,
        jeu.schema,
        nom=ctx.nom_sortie,
        max_plotted_models=(
            ctx.config.max_plotted_models if plafond is None else int(plafond)
        ),
    )


# ================================================================ transformees

_OPTIONS_PREPARATION_SIGNAL = (
    "detrend",
    "window",
    "tukey_alpha",
    "kaiser_beta",
    "pad_to_pow2",
    "log_x",
    "amplitude_scale",
    "dynamic_range_db",
    "unwrap",
)
_OPTIONS_TRANSFORMEE: dict[str, tuple[str, ...]] = {
    "fourier": ("scaling",),
    "laplace": ("method", "sigma", "omega_max", "p", "allow_negative_sigma"),
    "abel": ("direction", "method", "smooth", "smooth_window", "smooth_order"),
}


def _transformee(kind: str) -> Callable[[ContexteEtape], ResultatEtape]:
    def executer(ctx: ContexteEtape) -> ResultatEtape:
        from .transforms import (
            ResultatTransformee,
            SeuilsSignal,
            transformation,
            verifier_cles_dqc,
        )

        jeu = ctx.jeux[0]
        seuils = SeuilsSignal.depuis_params(
            verifier_cles_dqc(ctx.params.get("dqc"), SeuilsSignal.CLES)
        )
        colonne_signal = choisir_colonne(jeu.schema, _texte(ctx, "signal"), "Colonne")
        colonne_abscisse, x = jeu.colonne_abscisse(str(ctx.params.get("abscissa") or ""))
        if colonne_signal["name"] == colonne_abscisse["name"]:
            raise AnalysisError(
                f"Etape '{ctx.nom_sortie}' : le signal et l'abscisse designent la meme "
                f"colonne ('{colonne_signal['name']}')."
            )
        reglages = reglages_transformee(
            ctx.config, kind, _options(ctx, "signal", "abscissa", "dqc")
        )

        debut = time.monotonic()
        prep, resultat = transformation(kind).executer(
            x,
            serie(jeu.frame, colonne_signal),
            reglages,
            seuils=seuils,
            sigma_count=ctx.config.laplace_sigma_count,
        )
        return ResultatTransformee(
            nom=ctx.nom_sortie,
            kind=kind,
            signal=colonne_signal["name"],
            abscisse=colonne_abscisse["name"],
            resultat=resultat,
            seuils=seuils,
            options=reglages,
            duree_s=time.monotonic() - debut,
            prep=prep,
            unite_signal=colonne_signal.get("unit") or "",
            unite_abscisse=colonne_abscisse.get("unit") or "",
        )

    return executer


_OPTIONS_TRANSFERT = (
    *_OPTIONS_PREPARATION_SIGNAL,
    "kind",
    "estimator",
    "nperseg",
    "noverlap",
    "regularization",
    "coherence_min",
    "smooth_octave",
    "noise_on",
    "fit_order",
    "sigma",
    "allow_negative_sigma",
)


def _transfer(ctx: ContexteEtape) -> ResultatEtape:
    from .transfer import ResultatTransfert, SeuilsTransfert, TransferFunction
    from .transforms import verifier_cles_dqc

    jeu_e, jeu_s = ctx.jeux
    fonction = TransferFunction(
        kind=str(ctx.params.get("kind") or "fourier"),
        estimator=str(ctx.params.get("estimator") or "auto"),
        options=_options(
            ctx, "input_signal", "output_signal", "abscissa", "kind", "estimator", "dqc"
        ),
        seuils=SeuilsTransfert.depuis_params(
            verifier_cles_dqc(ctx.params.get("dqc"), SeuilsTransfert.CLES)
        ),
    )
    colonne_e = choisir_colonne(jeu_e.schema, _texte(ctx, "input_signal"), "Colonne d'entree")
    colonne_s = choisir_colonne(jeu_s.schema, _texte(ctx, "output_signal"), "Colonne de sortie")
    abscisse = str(ctx.params.get("abscissa") or "")
    _, x_e = jeu_e.colonne_abscisse(abscisse)
    _, x_s = jeu_s.colonne_abscisse(abscisse)

    debut = time.monotonic()
    # Deux sources distinctes, toujours (§2.2) : `calculer()` verifie d'abord
    # que leurs grilles coincident.
    resultat = fonction.calculer(
        x_e,
        serie(jeu_e.frame, colonne_e),
        x_s,
        serie(jeu_s.frame, colonne_s),
        noms=(jeu_e.nom, jeu_s.nom),
        coherence_min=ctx.config.coherence_min,
        default_window=ctx.config.default_window,
    )
    return ResultatTransfert(
        nom=ctx.nom_sortie,
        entree={"source": jeu_e.nom, "signal": colonne_e["name"]},
        sortie={"source": jeu_s.nom, "signal": colonne_s["name"]},
        resultat=resultat,
        fonction=fonction,
        duree_s=time.monotonic() - debut,
    )


# ================================================================ clustering

_OPTIONS_CLUSTERING = (
    "scaler",
    "reduce",
    "algorithms",
    "k_min",
    "k_max",
    "min_cluster_size",
    "min_silhouette_gain",
    "stability_draws",
    "seed",
)


def _cluster(ctx: ContexteEtape) -> ResultatEtape:
    from .clustering import OperationClustering, SeuilsClustering

    jeu = ctx.jeux[0]
    options = _options(ctx, "inputs", "dqc")
    return OperationClustering(
        inputs=tuple(_entrees(ctx)),
        options=options,
        reglages=reglages_clustering(ctx.config, options),
        seuils=SeuilsClustering.depuis_params(ctx.params.get("dqc")),
    ).executer(jeu.frame, jeu.schema, nom=ctx.nom_sortie)


# ================================================================== automate

_OPTIONS_AUTOMATE = (
    "mode",
    "sequence_id",
    "positive_class",
    "regimes",
    "garantie",
    "bound_epsilon",
    "bound_delta",
    "holdout_share",
    "max_cuts_per_variable",
    "max_alphabet_size",
    "max_states",
    "merge_strategy",
    "cv_folds",
    "cells_evidence",
    "min_visits_per_state",
)


def _automaton(ctx: ContexteEtape) -> ResultatEtape:
    from .automaton_learn import OperationAutomate

    jeu = ctx.jeux[0]
    return OperationAutomate(
        target=_texte(ctx, "target"),
        inputs=tuple(_entrees(ctx)),
        options=_options(ctx, "target", "inputs"),
    ).executer(jeu.frame, jeu.schema, nom=ctx.nom_sortie)


# ================================================================ comparaison

_OPTIONS_COMPARAISON = (
    *_OPTIONS_REGRESSION,
    *(o for o in _OPTIONS_AUTOMATE if o not in _OPTIONS_REGRESSION),
    "target_threshold",
)


def _comparer(ctx: ContexteEtape) -> ResultatEtape:
    from .pipeline import ResultatComparaison, run_full

    jeu = ctx.jeux[0]
    options = _options(ctx, "target", "inputs", "branches")
    branches = ctx.params.get("branches") or []
    if not isinstance(branches, list) or not all(isinstance(b, str) for b in branches):
        raise AnalysisError(
            f"Etape '{ctx.nom_sortie}' : `branches` doit etre une liste de noms de branches."
        )
    reglages = {**reglages_regression(ctx.config, options), "min_lignes": 20}
    debut = time.monotonic()
    comparaison = run_full(
        jeu.frame,
        jeu.schema,
        _texte(ctx, "target"),
        _entrees(ctx),
        list(branches),
        options,
        reglages,
        reglages_clustering(ctx.config, {}),
    )
    return ResultatComparaison(
        nom=ctx.nom_sortie, resultat=comparaison, duree_s=time.monotonic() - debut
    )


def verifier_coherence(etapes: tuple[Any, ...], resultats: dict[str, Any]) -> list[str]:
    """Avertissements qui portent sur **plusieurs** etapes d'un meme plan.

    Une seule regle aujourd'hui (§3.5) : quand un plan declare, sur la meme
    source et pour la meme cible, une etape `regression/regress` et une etape
    `comparaison/comparer`, le modele detaille par la premiere et celui que la
    seconde note dans sa branche « directe » peuvent differer. L'avertissement
    n'apparait que si la divergence est reellement constatee.
    """
    from .pipeline import ResultatComparaison, divergence_directe
    from .regression import ResultatRegression

    sorties: list[str] = []
    for comparaison in etapes:
        objet = resultats.get(comparaison.nom_sortie)
        if not isinstance(objet, ResultatComparaison):
            continue
        for regression in etapes:
            detail = resultats.get(regression.nom_sortie)
            if (
                not isinstance(detail, ResultatRegression)
                or tuple(regression.entrees) != tuple(comparaison.entrees)
                or regression.params.get("target") != comparaison.params.get("target")
            ):
                continue
            termes = list(detail.retenu.terms) if detail.retenu is not None else []
            divergence = divergence_directe(objet.resultat, termes)
            if divergence:
                sorties.append(
                    f"Etapes '{comparaison.nom_sortie}' et '{regression.nom_sortie}' : "
                    f"{divergence}"
                )
    return sorties


# ================================================================== catalogue

_ENTREES = (
    OperationPlan(
        "regression",
        "regress",
        1,
        ("target",),
        ("inputs", "dqc", "max_plotted_models", *_OPTIONS_REGRESSION),
        _regress,
    ),
    *(
        OperationPlan(
            "transformee",
            kind,
            1,
            ("signal",),
            ("abscissa", "dqc", *_OPTIONS_PREPARATION_SIGNAL, *_OPTIONS_TRANSFORMEE[kind]),
            _transformee(kind),
        )
        for kind in ("fourier", "laplace", "abel")
    ),
    OperationPlan(
        "transformee",
        "transfer",
        2,
        ("input_signal", "output_signal"),
        ("abscissa", "dqc", *_OPTIONS_TRANSFERT),
        _transfer,
    ),
    OperationPlan(
        "clustering", "cluster", 1, (), ("inputs", "dqc", *_OPTIONS_CLUSTERING), _cluster
    ),
    OperationPlan(
        "automate", "automaton", 1, ("target",), ("inputs", *_OPTIONS_AUTOMATE), _automaton
    ),
    OperationPlan(
        "comparaison",
        "comparer",
        1,
        ("target",),
        ("inputs", "branches", *_OPTIONS_COMPARAISON),
        _comparer,
    ),
)

#: Le catalogue ferme, indexe par couple. Rien d'autre ne l'alimente.
CATALOGUE: dict[tuple[str, str], OperationPlan] = {
    (entree.domaine, entree.operation): entree for entree in _ENTREES
}


def operation(domaine: str, nom: str) -> OperationPlan:
    """L'entree du catalogue, ou le refus qui liste les couples reels."""
    trouvee = CATALOGUE.get((domaine, nom))
    if trouvee is None:
        couples = ", ".join(f"{d}/{o}" for d, o in CATALOGUE)
        raise AnalysisError(
            f"Operation '{domaine}/{nom}' absente du catalogue. Couples acceptes : {couples}.",
            hint="Le catalogue d'un plan d'analyse est ferme : un besoin qu'il ne couvre pas "
            "se signale, il ne se reconstruit pas par un enchainement d'etapes.",
        )
    return trouvee


__all__ = [
    "CATALOGUE",
    "ContexteEtape",
    "JeuEnMemoire",
    "OperationPlan",
    "ResultatEtape",
    "choisir_colonne",
    "operation",
    "reglages_clustering",
    "reglages_regression",
    "reglages_transformee",
    "serie",
    "verifier_coherence",
]
