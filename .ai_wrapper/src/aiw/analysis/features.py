"""Bibliotheque de fonctions et construction des variables explicatives.

Le modele reste **lineaire en ses coefficients** : c'est ce qui permet une
resolution exacte par moindres carres et des statistiques exactes. Toute la
non-linearite est portee par les variables construites ici -- `ln(x)`, `1/x`,
`x^2`, et leurs produits.

Trois regles gouvernent ce fichier, et chacune existe parce que l'enfreindre
produit un modele d'allure normale et de contenu faux :

* **le domaine est verifie sur les donnees reelles**, via les champs
  `strictly_positive` / `has_zero` / `has_negative` du schema. Une variable hors
  domaine est **ecartee avec sa raison**, jamais reparee en douce. `allow_shift`
  autorise une seule reparation, explicite, et le decalage entre dans le nom de
  la variable comme dans la formule finale : un `ln` calcule sur des donnees
  translatees ne dit pas la meme chose qu'un `ln`, et le lecteur doit le voir ;
* **`exp` et `tanh` s'appliquent a la variable centree-reduite**, jamais brute.
  `exp(debit en m3/h)` deborde en `inf` des 700 et produit un modele
  numeriquement mort. Le centrage-reduction employe est conserve pour etre
  reapplique a l'identique en prediction ;
* **pas de croisement entre deux transformations d'un meme parametre.**
  `sq_x1 x ln_x1` n'est pas une interaction, c'est une fonction de `x1`
  deguisee en produit de deux variables -- elle gonfle le `R^2` sans rien
  apprendre et fausse le compte des termes. Chaque variable porte donc son
  **origine**, l'ensemble des colonnes sources dont elle depend, et un produit
  n'existe que si les origines de ses facteurs sont disjointes.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..errors import AnalysisError

#: Domaines de definition, verifies sur les donnees et non supposes.
DOMAINES: tuple[str, ...] = ("reel", "positif", "strictement_positif", "non_nul")

#: Marqueur de produit dans le nom d'une variable croisee.
CROSS_SEPARATOR = "__x__"

#: Ecart-type en dessous duquel une variable construite n'apporte rien.
CONSTANT_TOLERANCE = 1e-12

#: Correlation au-dela de laquelle deux variables construites sont considerees
#: comme la meme. Volontairement tres pres de 1 : a ce stade on ne retire que
#: les doublons exacts, le criblage se charge des simples redondances.
DUPLICATE_CORRELATION = 0.9999

#: Plafond dur du nombre de facteurs d'un croisement.
MAX_INTERACTION_ORDER = 3

#: Fraction du decalage applique par `allow_shift`, rapportee a l'etendue.
SHIFT_FRACTION = 1e-3


@dataclass(frozen=True)
class Fonction:
    """Une fonction de la bibliotheque, avec ce qu'il faut pour l'employer sans risque."""

    nom: str
    appliquer: Callable[[Any], Any]
    domaine: str
    latex: str
    monotone: bool
    #: `exp` et `tanh` s'appliquent a la variable centree-reduite. Le drapeau
    #: n'est pas un detail d'implementation : il change ce que le coefficient
    #: signifie, et il doit ressortir dans la formule.
    standardise: bool = False


@dataclass(frozen=True)
class Variable:
    """Une variable explicative construite, et sa tracabilite complete."""

    nom: str
    fonction: str
    origine: frozenset[str]
    latex: str
    #: Decalage applique avant la fonction, quand `allow_shift` l'a autorise.
    shift: float | None = None
    #: Centrage-reduction employe, a reappliquer a l'identique en prediction.
    centre: float | None = None
    echelle: float | None = None
    #: Facteurs d'un croisement, vides pour une variable simple.
    facteurs: tuple[str, ...] = ()

    @property
    def croisee(self) -> bool:
        return bool(self.facteurs)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.nom,
            "function": self.fonction,
            "origin": sorted(self.origine),
            "latex": self.latex,
            "shift": self.shift,
            "center": self.centre,
            "scale": self.echelle,
            "factors": list(self.facteurs),
        }


@dataclass
class FeatureSet:
    """Les variables construites, celles qui ne l'ont pas ete, et pourquoi."""

    frame: Any
    variables: list[Variable] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.variables)

    def par_nom(self) -> dict[str, Variable]:
        return {v.nom: v for v in self.variables}

    def rejeter(self, nom: str, motif: str, detail: str) -> None:
        self.rejected.append({"name": nom, "reason": motif, "detail": detail})


# ------------------------------------------------------------- la bibliotheque


def _fonctions() -> dict[str, Fonction]:
    """Bibliotheque par defaut. Import differe : numpy n'est pas un socle."""
    import numpy as np

    return {
        "id": Fonction("id", lambda x: x, "reel", "%s", True),
        "ln": Fonction("ln", np.log, "strictement_positif", r"\ln(%s)", True),
        "log10": Fonction("log10", np.log10, "strictement_positif", r"\log_{10}(%s)", True),
        "exp": Fonction("exp", np.exp, "reel", r"e^{%s}", True, standardise=True),
        "inv": Fonction("inv", lambda x: 1.0 / x, "non_nul", r"\frac{1}{%s}", False),
        "sqrt": Fonction("sqrt", np.sqrt, "positif", r"\sqrt{%s}", True),
        "sq": Fonction("sq", lambda x: x**2, "reel", "%s^{2}", False),
        "cube": Fonction("cube", lambda x: x**3, "reel", "%s^{3}", True),
        "tanh": Fonction("tanh", np.tanh, "reel", r"\tanh(%s)", True, standardise=True),
    }


DEFAULT_FUNCTIONS: tuple[str, ...] = (
    "id",
    "ln",
    "log10",
    "exp",
    "inv",
    "sqrt",
    "sq",
    "cube",
    "tanh",
)


def library(noms: list[str] | None = None) -> list[Fonction]:
    """Fonctions demandees, dans un ordre stable."""
    disponibles = _fonctions()
    choisies = list(noms) if noms else list(DEFAULT_FUNCTIONS)
    inconnues = [n for n in choisies if n not in disponibles]
    if inconnues:
        raise AnalysisError(
            f"Fonction(s) inconnue(s) : {', '.join(inconnues)}. Fonctions disponibles : "
            f"{', '.join(sorted(disponibles))}.",
            hint="Retire-les de `options.functions`, ou laisse le defaut qui les prend "
            "toutes.",
        )
    return [disponibles[n] for n in choisies]


# ---------------------------------------------------------- domaine et decalage


def _domaine_ok(domaine: str, colonne: dict[str, Any]) -> tuple[bool, str]:
    """Le domaine tient-il sur les donnees reelles, d'apres le schema ?"""
    negatifs = bool(colonne.get("has_negative"))
    zeros = bool(colonne.get("has_zero"))
    if domaine == "reel":
        return True, ""
    if domaine == "positif":
        return (not negatifs, "la colonne comporte des valeurs negatives")
    if domaine == "strictement_positif":
        if negatifs:
            return False, "la colonne comporte des valeurs negatives"
        if zeros:
            return False, "la colonne comporte des zeros"
        return True, ""
    if domaine == "non_nul":
        return (not zeros, "la colonne comporte des zeros")
    raise AnalysisError(f"Domaine inconnu : {domaine}. Attendus : {', '.join(DOMAINES)}.")


def _decalage(valeurs: Any) -> float:
    """`x - min(x) + delta`, avec `delta` proportionnel a l'etendue.

    Proportionnel et non absolu : un decalage fixe de 1e-3 sur une variable qui
    varie de 1e-9 la detruirait, et sur une variable qui varie de 1e9 ne
    changerait rien.
    """
    import numpy as np

    mini = float(np.nanmin(valeurs))
    etendue = float(np.nanmax(valeurs)) - mini
    delta = SHIFT_FRACTION * etendue if etendue > 0 else SHIFT_FRACTION
    return -mini + delta


# ------------------------------------------------------------- construction


def build_features(
    frame: Any,
    schema: dict[str, Any],
    inputs: list[str],
    *,
    functions: list[str] | None = None,
    allow_shift: bool = False,
    stats_mask: Any | None = None,
) -> FeatureSet:
    """Applique la bibliotheque a chaque colonne d'entree.

    Une variable dont le domaine ne tient pas est ecartee et le motif conserve :
    le rapport doit pouvoir dire « `ln_temperature` n'existe pas parce que la
    temperature descend sous zero », ce qu'un simple silence ne dirait pas.

    `stats_mask` designe les lignes sur lesquelles apprendre ce qui doit
    l'etre -- le centrage-reduction de `exp` et `tanh`, le decalage de
    `allow_shift`, le controle de degenerescence. Les valeurs, elles, sont
    calculees pour **toutes** les lignes. C'est ce qui permet a une validation
    croisee imbriquee de construire les memes variables partout sans que le pli
    de test participe a leur definition : une moyenne apprise sur l'ensemble des
    donnees fait fuir le test dans l'apprentissage, discretement et
    systematiquement.
    """
    import numpy as np
    import pandas as pd

    colonnes = {c["name"]: c for c in schema["columns"]}
    fonctions = library(functions)
    resultat = FeatureSet(frame=pd.DataFrame(index=frame.index))
    # Les colonnes sont accumulees puis assemblees en une fois : inserer une a
    # une dans un DataFrame le fragmente et devient quadratique.
    donnees: dict[str, Any] = {}
    masque = None if stats_mask is None else np.asarray(stats_mask, dtype=bool)

    for nom_colonne in inputs:
        meta = colonnes.get(nom_colonne)
        if meta is None:
            raise AnalysisError(
                f"Colonne '{nom_colonne}' absente du jeu. Colonnes : "
                f"{', '.join(colonnes)}."
            )
        brut = pd.to_numeric(frame[nom_colonne], errors="coerce").to_numpy(dtype="float64")

        for fonction in fonctions:
            _construire_une(
                resultat, donnees, fonction, nom_colonne, meta, brut, allow_shift, masque, np
            )

    resultat.frame = pd.DataFrame(donnees, index=frame.index)
    _ecarter_degenerees(resultat, np, masque)
    _ecarter_doublons(resultat, np, masque)
    return resultat


def _construire_une(
    resultat: FeatureSet,
    donnees: dict[str, Any],
    fonction: Fonction,
    nom_colonne: str,
    meta: dict[str, Any],
    brut: Any,
    allow_shift: bool,
    masque: Any | None,
    np: Any,
) -> None:
    valeurs = brut
    reference = brut if masque is None else brut[masque]
    shift: float | None = None

    ok, motif = _domaine_ok(fonction.domaine, meta)
    if not ok:
        if not allow_shift or fonction.domaine == "reel":
            resultat.rejeter(
                f"{fonction.nom}_{nom_colonne}",
                "domaine",
                f"{fonction.nom} demande un domaine '{fonction.domaine}' et {motif}.",
            )
            return
        shift = _decalage(reference)
        valeurs = brut + shift
        # Le decalage est une reparation, pas une correction : il doit se voir.
        resultat.warnings.append(
            f"{fonction.nom}_shift_{nom_colonne} : la colonne a ete translatee de "
            f"{shift:+.6g} pour entrer dans le domaine '{fonction.domaine}'. Le "
            "coefficient ne s'interprete plus sur la variable d'origine."
        )

    prefixe_shift = "shift_" if shift is not None else ""
    nom = (
        nom_colonne
        if fonction.nom == "id" and shift is None
        else f"{fonction.nom}_{prefixe_shift}{nom_colonne}"
    )

    centre = echelle = None
    if fonction.standardise:
        # Appris sur les lignes de reference, applique a toutes : c'est la
        # difference entre une validation croisee imbriquee et une fuite.
        appris = valeurs if masque is None else valeurs[masque]
        centre = float(np.nanmean(appris))
        echelle = float(np.nanstd(appris))
        if echelle <= CONSTANT_TOLERANCE:
            resultat.rejeter(nom, "constante", "la colonne source est constante.")
            return
        valeurs = (valeurs - centre) / echelle

    with np.errstate(all="ignore"):
        calculees = np.asarray(fonction.appliquer(valeurs), dtype="float64")

    if not np.all(np.isfinite(calculees)):
        # Le domaine a deja ete verifie : un non-fini ici signale un debordement,
        # pas une donnee hors domaine.
        resultat.rejeter(
            nom,
            "non_fini",
            f"{int(np.sum(~np.isfinite(calculees)))} valeur(s) non finies apres "
            f"application de {fonction.nom} -- debordement numerique.",
        )
        return

    latex = fonction.latex % _latex_source(nom_colonne, shift, centre, echelle)
    donnees[nom] = calculees
    resultat.variables.append(
        Variable(
            nom=nom,
            fonction=fonction.nom,
            origine=frozenset({nom_colonne}),
            latex=latex,
            shift=shift,
            centre=centre,
            echelle=echelle,
        )
    )


def _latex_source(nom: str, shift: float | None, centre: float | None, echelle: float | None) -> str:
    """Ecrit dans la formule ce qui a ete fait a la variable avant la fonction."""
    texte = _echapper_latex(nom)
    if shift is not None:
        texte = f"({texte} {shift:+.6g})"
    if centre is not None and echelle is not None:
        texte = rf"\frac{{{texte} - {centre:.6g}}}{{{echelle:.6g}}}"
    return texte


def _echapper_latex(nom: str) -> str:
    return nom.replace("_", r"\_")


def _ecarter_degenerees(resultat: FeatureSet, np: Any, masque: Any | None = None) -> None:
    """Retire les variables constantes : un regresseur sans variance n'explique rien."""
    survivantes: list[Variable] = []
    a_retirer: list[str] = []
    for variable in resultat.variables:
        colonne = resultat.frame[variable.nom].to_numpy(dtype="float64")
        if masque is not None:
            colonne = colonne[masque]
        ecart = float(np.nanstd(colonne))
        if ecart < CONSTANT_TOLERANCE:
            resultat.rejeter(
                variable.nom,
                "constante",
                f"ecart-type {ecart:.3g}, sous {CONSTANT_TOLERANCE:g}.",
            )
            a_retirer.append(variable.nom)
            continue
        survivantes.append(variable)
    if a_retirer:
        resultat.frame = resultat.frame.drop(columns=a_retirer)
    resultat.variables = survivantes


def _ecarter_doublons(resultat: FeatureSet, np: Any, masque: Any | None = None) -> None:
    """Retire les variables identiques a une deja gardee.

    `sqrt_x` sur une variable qui est deja une racine reproduit `id_x` a la
    precision machine : les garder toutes deux rendrait la matrice singuliere
    sans rien apporter. La premiere rencontree gagne, l'ordre de la bibliotheque
    etant stable.
    """
    if len(resultat.variables) < 2:
        return

    gardees: list[Variable] = []
    colonnes: list[Any] = []
    a_retirer: list[str] = []
    for variable in resultat.variables:
        candidate = resultat.frame[variable.nom].to_numpy(dtype="float64")
        if masque is not None:
            candidate = candidate[masque]
        doublon = next(
            (
                gardee.nom
                for gardee, reference in zip(gardees, colonnes, strict=True)
                if _correlation(candidate, reference, np) > DUPLICATE_CORRELATION
            ),
            None,
        )
        if doublon is not None:
            resultat.rejeter(
                variable.nom,
                "redondance",
                f"|r| > {DUPLICATE_CORRELATION} avec '{doublon}', deja retenue.",
            )
            a_retirer.append(variable.nom)
            continue
        gardees.append(variable)
        colonnes.append(candidate)
    if a_retirer:
        resultat.frame = resultat.frame.drop(columns=a_retirer)
    resultat.variables = gardees


def _correlation(a: Any, b: Any, np: Any) -> float:
    valides = np.isfinite(a) & np.isfinite(b)
    if valides.sum() < 3:
        return 0.0
    x, y = a[valides], b[valides]
    sx, sy = float(np.std(x)), float(np.std(y))
    if sx < CONSTANT_TOLERANCE or sy < CONSTANT_TOLERANCE:
        return 0.0
    return abs(float(np.corrcoef(x, y)[0, 1]))


# ------------------------------------------------------------------ criblage


def screen_univariate(
    features: FeatureSet, cible: Any, *, top: int, correlation_max: float = 0.98
) -> tuple[list[str], list[dict[str, Any]]]:
    """Classe les variables par `R^2` de la regression simple sur la cible.

    Pour une regression simple avec constante, `R^2 = r^2` : le carre de la
    correlation suffit, sans ajuster quoi que ce soit.

    Renvoie les noms retenus et **le tableau complet**, recalees comprises. Le
    rapport doit montrer ce qui a ete ecarte : une variable absente du modele
    final sans trace de son passage est indiscernable d'une variable oubliee.
    """
    import numpy as np

    y = np.asarray(cible, dtype="float64")
    tableau: list[dict[str, Any]] = []
    for variable in features.variables:
        colonne = features.frame[variable.nom].to_numpy(dtype="float64")
        r = _correlation_signee(colonne, y, np)
        tableau.append(
            {
                "name": variable.nom,
                "function": variable.fonction,
                "origin": sorted(variable.origine),
                "r": round(r, 8),
                "r2": round(r * r, 8),
                "status": "retenue",
                "reason": "",
            }
        )
    tableau.sort(key=lambda ligne: ligne["r2"], reverse=True)

    retenues: list[str] = []
    colonnes: list[Any] = []
    for ligne in tableau:
        if len(retenues) >= top:
            ligne["status"] = "ecartee"
            ligne["reason"] = f"au-dela des {top} premieres au criblage"
            continue
        candidate = features.frame[ligne["name"]].to_numpy(dtype="float64")
        jumelle = next(
            (
                nom
                for nom, reference in zip(retenues, colonnes, strict=True)
                if _correlation(candidate, reference, np) > correlation_max
            ),
            None,
        )
        if jumelle is not None:
            ligne["status"] = "ecartee"
            ligne["reason"] = f"|r| > {correlation_max} avec '{jumelle}', mieux classee"
            continue
        retenues.append(ligne["name"])
        colonnes.append(candidate)
    return retenues, tableau


def _correlation_signee(a: Any, b: Any, np: Any) -> float:
    valides = np.isfinite(a) & np.isfinite(b)
    if valides.sum() < 3:
        return 0.0
    x, y = a[valides], b[valides]
    if float(np.std(x)) < CONSTANT_TOLERANCE or float(np.std(y)) < CONSTANT_TOLERANCE:
        return 0.0
    return float(np.corrcoef(x, y)[0, 1])


# ---------------------------------------------------------------- croisements


def potential_crossings(
    variables: list[Variable], max_order: int, limite: int | None = None
) -> int:
    """Combien de produits la regle d'origines disjointes autorise.

    Compte avant construction : c'est ce nombre qui decide si l'on peut tout
    construire ou s'il faut se restreindre aux variables bien classees.

    `limite` arrete le comptage des qu'il est depasse. L'appelant ne veut
    generalement savoir que « est-ce au-dessus du budget ? », et enumerer
    plusieurs millions de combinaisons pour repondre oui serait absurde.
    """
    total = 0
    for ordre in range(2, max_order + 1):
        for combinaison in itertools.combinations(variables, ordre):
            if _origines_disjointes(combinaison):
                total += 1
                if limite is not None and total > limite:
                    return total
    return total


def _origines_disjointes(combinaison: tuple[Variable, ...]) -> bool:
    """Aucune colonne source partagee entre les facteurs.

    C'est la regle qui interdit `sq_x1 x ln_x1` : ce produit n'est pas une
    interaction entre deux grandeurs, c'est une fonction de `x1` qui se ferait
    passer pour un terme croise.
    """
    vues: set[str] = set()
    for variable in combinaison:
        if vues & variable.origine:
            return False
        vues |= variable.origine
    return True


def add_crossings(
    features: FeatureSet,
    *,
    max_order: int = 2,
    retenues: list[str] | None = None,
    budget: int | None = None,
) -> FeatureSet:
    """Ajoute les produits de variables d'origines disjointes.

    Quand le nombre de produits possibles depasse `budget`, seules les variables
    deja bien classees au criblage sont croisees, et le fait est ecrit dans les
    avertissements : une recherche restreinte qui se presente comme exhaustive
    est un mensonge par omission.
    """
    import numpy as np
    import pandas as pd

    ordre = min(int(max_order), MAX_INTERACTION_ORDER)
    if ordre < 2:
        return features
    if int(max_order) > MAX_INTERACTION_ORDER:
        features.warnings.append(
            f"`max_interaction_order` ramene de {int(max_order)} a "
            f"{MAX_INTERACTION_ORDER} : au-dela, le nombre de produits explose et "
            "aucun terme d'ordre 4 n'est interpretable."
        )

    base = list(features.variables)
    possibles = potential_crossings(base, ordre, limite=budget)
    if budget is not None and possibles > budget and retenues:
        garde = set(retenues)
        base = [v for v in base if v.nom in garde]
        features.warnings.append(
            f"{possibles} croisements possibles, au-dela du budget de {budget} : "
            f"seules les {len(base)} variables les mieux classees au criblage sont "
            "croisees. La recherche n'explore donc pas tous les produits."
        )

    par_nom = features.par_nom()
    colonnes = {nom: features.frame[nom].to_numpy(dtype="float64") for nom in par_nom}
    nouvelles: list[Variable] = []
    donnees: dict[str, Any] = {}

    for taille in range(2, ordre + 1):
        for combinaison in itertools.combinations(base, taille):
            if not _origines_disjointes(combinaison):
                continue
            # Ordre alphabetique impose : sans lui, `A x B` et `B x A`
            # deviendraient deux variables distinctes et identiques.
            facteurs = tuple(sorted(v.nom for v in combinaison))
            nom = CROSS_SEPARATOR.join(facteurs)
            if nom in donnees or nom in features.frame.columns:
                continue

            produit = np.ones(len(features.frame), dtype="float64")
            for facteur in facteurs:
                produit = produit * colonnes[facteur]
            if not np.all(np.isfinite(produit)):
                features.rejeter(nom, "non_fini", "debordement numerique dans le produit.")
                continue

            donnees[nom] = produit
            origines: frozenset[str] = frozenset()
            latex = []
            for facteur in facteurs:
                variable = par_nom[facteur]
                origines |= variable.origine
                latex.append(variable.latex)
            nouvelles.append(
                Variable(
                    nom=nom,
                    fonction="produit",
                    origine=origines,
                    latex=r" \cdot ".join(latex),
                    facteurs=facteurs,
                )
            )

    if donnees:
        features.frame = pd.concat(
            [features.frame, pd.DataFrame(donnees, index=features.frame.index)], axis=1
        )
    features.variables.extend(nouvelles)
    # Seules les constantes sont retirees ici. La deduplication par correlation
    # est quadratique ; sur des milliers de produits elle couterait plus que la
    # regression elle-meme, et la redondance restante est traitee en aval -- par
    # le criblage, puis par le rejet sur nombre de conditionnement.
    _ecarter_degenerees(features, np)
    return features


__all__ = [
    "CROSS_SEPARATOR",
    "DEFAULT_FUNCTIONS",
    "DOMAINES",
    "MAX_INTERACTION_ORDER",
    "FeatureSet",
    "Fonction",
    "Variable",
    "add_crossings",
    "build_features",
    "library",
    "potential_crossings",
    "screen_univariate",
]
