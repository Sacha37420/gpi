"""Apprentissage de l'automate : APTA, fusion d'etats, trace, regimes.

La chaine part d'un arbre des prefixes qui memorise chaque exemple, puis
**fusionne des etats** tant que c'est justifiable. Cette suite de fusions est un
chemin de regularisation, exactement analogue au classement de modeles de la
regression : a une extremite un automate qui recite les donnees, a l'autre un
automate d'un seul etat, et le bon quelque part entre les deux.

Ou exactement ? La reponse ne se lit pas sur l'erreur d'apprentissage -- elle y
serait toujours « le plus d'etats possible ». Elle se lit en **comptant des
bits** : `L_model + L_data`, ou le modele paie sa description et les donnees
paient les erreurs qu'il commet. Aucune constante de regularisation a regler.

Trois regimes, et c'est leur conjonction qui donne le resultat le plus utile :

* `A-` n'accepte que du vrai -- tout ce qu'il accepte est positif ;
* `A+` ne rejette que du faux -- tout ce qu'il rejette est negatif ;
* entre les deux, une **zone d'indecision** dont la part est mesuree.

`L(A-) ⊆ L(f) ⊆ L(A+)` encadre la fonction cherchee. C'est autrement plus
honnete qu'un taux de bonne classification, et cela ne demande aucune hypothese
supplementaire.

**Tout est deterministe.** Aucun tirage, aucune iteration sur un ensemble non
trie, aucune regle de departage implicite.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from ..errors import AnalysisError
from .automaton import Automaton, data_length, model_length

#: Etiquette conventionnelle de la classe positive dans les regimes stricts.
POSITIF = 1
NEGATIF = 0

REGIMES: tuple[str, ...] = ("sans_faux_positifs", "sans_faux_negatifs", "equilibre")
STRATEGIES: tuple[str, ...] = ("auto", "rpni", "edsm", "mdl")
STRICTNESS: tuple[str, ...] = ("structurelle", "empirique")

#: Au-dela, l'arbre des prefixes ne se fusionne plus en un temps raisonnable.
MAX_APTA_STATES = 20_000


@dataclass(frozen=True)
class Sample:
    """Un exemple : une suite de symboles, son etiquette, son identifiant.

    L'identifiant sert aux decoupes deterministes -- plis de validation croisee
    et echantillon reserve. Il n'y a aucun tirage dans ce module : les decoupes
    sont reproductibles a la main par un lecteur du rapport.
    """

    symbols: tuple[int, ...]
    label: int
    identifier: str


@dataclass
class APTA:
    """Arbre des prefixes augmente : un etat par prefixe distinct observe."""

    transitions: list[dict[int, int]] = field(default_factory=list)
    #: Comptes d'etiquettes portes par chaque etat (etats terminaux surtout).
    counts: list[dict[int, int]] = field(default_factory=list)
    #: Nombre de passages par etat, toutes sequences confondues.
    visits: list[int] = field(default_factory=list)
    alphabet_size: int = 0

    @property
    def n_states(self) -> int:
        return len(self.transitions)

    @property
    def depth(self) -> int:
        profondeurs = [0] * self.n_states
        maximum = 0
        for etat in range(self.n_states):
            for cible in self.transitions[etat].values():
                profondeurs[cible] = profondeurs[etat] + 1
                maximum = max(maximum, profondeurs[cible])
        return maximum

    @property
    def branching(self) -> float:
        arcs = sum(len(t) for t in self.transitions)
        return arcs / self.n_states if self.n_states else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "n_states": self.n_states,
            "depth": self.depth,
            "branching": round(self.branching, 4),
            "alphabet_size": self.alphabet_size,
        }


def build_apta(echantillons: list[Sample], alphabet_size: int) -> APTA:
    """Construit l'arbre des prefixes.

    Refuse au-dela de `MAX_APTA_STATES` plutot que de degrader en silence : un
    arbre trop grand ne se fusionne pas en un temps raisonnable, et rendre un
    resultat approche sans le dire serait pire que de s'arreter.
    """
    apta = APTA(transitions=[{}], counts=[{}], visits=[0], alphabet_size=alphabet_size)

    for exemple in echantillons:
        etat = 0
        apta.visits[etat] += 1
        for symbole in exemple.symbols:
            if symbole not in apta.transitions[etat]:
                apta.transitions.append({})
                apta.counts.append({})
                apta.visits.append(0)
                apta.transitions[etat][symbole] = apta.n_states - 1
                if apta.n_states > MAX_APTA_STATES:
                    raise AnalysisError(
                        f"L'arbre des prefixes depasse {MAX_APTA_STATES} etats. "
                        "Il ne se fusionnera pas en un temps raisonnable.",
                        hint="Tronque les sequences a une longueur maximale, reduis "
                        "l'alphabet (`max_alphabet_size`), ou echantillonne les "
                        "sequences -- jamais les instants d'une meme sequence.",
                    )
            etat = apta.transitions[etat][symbole]
            apta.visits[etat] += 1
        apta.counts[etat][exemple.label] = apta.counts[etat].get(exemple.label, 0) + 1
    return apta


def detect_conflicts(echantillons: list[Sample]) -> dict[str, Any]:
    """Suites identiques d'etiquettes contraires.

    Elles rendent **tout** automate deterministe fautif : aucune structure ne
    peut donner deux reponses a la meme entree. Un regime strict est donc
    infaisable des qu'il en existe une, et il faut le dire plutot que de livrer
    un modele qui mentirait sur sa propre garantie.
    """
    par_suite: dict[tuple[int, ...], set[int]] = {}
    comptes: dict[tuple[int, ...], int] = {}
    for exemple in echantillons:
        par_suite.setdefault(exemple.symbols, set()).add(exemple.label)
        comptes[exemple.symbols] = comptes.get(exemple.symbols, 0) + 1

    conflits = sorted(suite for suite, etiquettes in par_suite.items() if len(etiquettes) > 1)
    touches = sum(comptes[suite] for suite in conflits)
    total = len(echantillons)
    return {
        "n_conflicts": len(conflits),
        "conflicts_share": round(touches / total, 6) if total else 0.0,
        "examples": [
            {"symbols": list(suite), "labels": sorted(par_suite[suite])}
            for suite in conflits[:5]
        ],
    }


# --------------------------------------------------------------------- fusion


class _Partition:
    """Union-find simple, avec representant canonique = plus petit indice.

    Le representant est **toujours** le plus petit indice de sa classe : c'est
    ce qui rend la numerotation reproductible sans dependre de l'ordre des
    unions.
    """

    def __init__(self, taille: int) -> None:
        self.parent = list(range(taille))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> int:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return ra
        # departage : le plus petit indice devient le representant.
        petit, grand = (ra, rb) if ra < rb else (rb, ra)
        self.parent[grand] = petit
        return petit

    def blocks(self) -> dict[int, int]:
        """Numerote les classes par ordre croissant de representant."""
        representants = sorted({self.find(x) for x in range(len(self.parent))})
        rang = {r: i for i, r in enumerate(representants)}
        return {x: rang[self.find(x)] for x in range(len(self.parent))}

    def copy(self) -> _Partition:
        clone = _Partition(0)
        clone.parent = list(self.parent)
        return clone


def _etiquette_bloc(apta: APTA, partition: _Partition, bloc: int) -> tuple[int | None, bool]:
    """Etiquette majoritaire d'un bloc et presence d'un desaccord."""
    comptes: dict[int, int] = {}
    for etat in range(apta.n_states):
        if partition.find(etat) != bloc:
            continue
        for etiquette, nombre in apta.counts[etat].items():
            comptes[etiquette] = comptes.get(etiquette, 0) + nombre
    if not comptes:
        return None, False
    # departage : etiquette la plus frequente, puis la plus petite valeur.
    majoritaire = min(sorted(comptes), key=lambda cle: (-comptes[cle], cle))
    return majoritaire, len(comptes) > 1


def _tenter_fusion(
    apta: APTA, partition: _Partition, a: int, b: int, *, tolerer_erreurs: bool
) -> _Partition | None:
    """Fusionne deux etats et propage la determinisation.

    Deux etats fusionnes doivent voir leurs enfants fusionnes symbole par
    symbole, sans quoi `delta` cesserait d'etre deterministe. La propagation
    peut echouer : elle renvoie alors `None`, et la fusion est refusee.

    `tolerer_erreurs` distingue les regimes stricts -- qui refusent toute fusion
    creant une incoherence -- du regime equilibre, ou l'incoherence est permise
    tant que le total de bits baisse.
    """
    essai = partition.copy()
    pile = [(a, b)]
    while pile:
        x, y = pile.pop()
        rx, ry = essai.find(x), essai.find(y)
        if rx == ry:
            continue
        if not tolerer_erreurs:
            ex, _ = _etiquette_bloc(apta, essai, rx)
            ey, _ = _etiquette_bloc(apta, essai, ry)
            if ex is not None and ey is not None and ex != ey:
                return None
        bloc = essai.union(rx, ry)
        # Propagation : les enfants des deux blocs, symbole par symbole.
        enfants: dict[int, list[int]] = {}
        for etat in range(apta.n_states):
            if essai.find(etat) != bloc:
                continue
            for symbole, cible in sorted(apta.transitions[etat].items()):
                enfants.setdefault(symbole, []).append(cible)
        for symbole in sorted(enfants):
            cibles = enfants[symbole]
            for autre in cibles[1:]:
                pile.append((cibles[0], autre))
    return essai


def _sortie(comptes: dict[int, int], regime: str) -> int:
    """Sortie d'un etat selon le regime. C'est **ici** que la garantie se joue.

    `sans_faux_positifs` : un etat n'est acceptant que si son evidence est
    exclusivement positive, et tout etat sans evidence -- puits compris --
    rejette. L'automate reconnait alors un sous-langage : tout ce qu'il accepte
    est positif, y compris sur une entree jamais vue. Sa precision vaut 1 par
    construction ; c'est son rappel qu'il faut rapporter.

    `sans_faux_negatifs` : strictement symetrique.

    La regle s'applique **avant** minimisation : appliquee apres, la
    numerotation des etats aurait change et ne correspondrait plus a l'evidence
    qui l'a justifiee.
    """
    if regime == "sans_faux_positifs":
        return POSITIF if comptes and set(comptes) == {POSITIF} else NEGATIF
    if regime == "sans_faux_negatifs":
        return NEGATIF if comptes and set(comptes) == {NEGATIF} else POSITIF
    if not comptes:
        return NEGATIF
    # departage : etiquette la plus frequente, puis la plus petite valeur.
    return min(sorted(comptes), key=lambda cle: (-comptes[cle], cle))


def _vers_automate(
    apta: APTA,
    partition: _Partition,
    n_classes: int,
    labels: tuple[str, ...],
    regime: str = "equilibre",
) -> Automaton:
    """Construit un automate **total** depuis une partition de l'APTA.

    Les transitions absentes menent a un puits : c'est ce qui permet de dire
    quelque chose d'une entree jamais vue, ce qu'un automate partiel ne peut
    pas faire.
    """
    blocs = partition.blocks()
    n_blocs = max(blocs.values()) + 1
    puits = n_blocs
    n = n_blocs + 1

    delta = [[puits] * apta.alphabet_size for _ in range(n)]
    outputs = [NEGATIF] * n
    visits = [0] * n
    evidence: list[dict[int, int]] = [{} for _ in range(n)]

    for etat in range(apta.n_states):
        bloc = blocs[etat]
        visits[bloc] += apta.visits[etat]
        for symbole, cible in sorted(apta.transitions[etat].items()):
            delta[bloc][symbole] = blocs[cible]
        for etiquette, nombre in apta.counts[etat].items():
            evidence[bloc][etiquette] = evidence[bloc].get(etiquette, 0) + nombre

    for bloc in range(n):
        outputs[bloc] = _sortie(evidence[bloc], regime)

    del n_classes
    return Automaton(
        n_states=n,
        alphabet_size=apta.alphabet_size,
        delta=delta,
        outputs=outputs,
        labels=labels,
        sink=puits,
        visits=visits,
    )


# ----------------------------------------------------------------- la trace


@dataclass
class TraceStep:
    """Un cran du chemin de regularisation."""

    n_states: int
    l_model: int
    l_data: int
    l_total: int
    errors: int
    automaton: Automaton
    n_units: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "n_states": self.n_states,
            "L_model": self.l_model,
            "L_data": self.l_data,
            "L_total": self.l_total,
            "errors": self.errors,
            "error_rate": round(self.errors / max(self.n_units, 1), 6),
        }


def _erreurs(automate: Automaton, echantillons: list[Sample]) -> int:
    return sum(
        1
        for exemple in echantillons
        if automate.predict_sequence(exemple.symbols) != exemple.label
    )


def _mesurer(
    automate: Automaton,
    echantillons: list[Sample],
    n_classes: int,
    n_guards: int,
    n_variables: int,
    cuts_per_variable: int,
) -> TraceStep:
    """Minimise, canonise, puis compte les bits et les erreurs.

    La minimisation vient avant la mesure : deux automates du meme langage
    doivent couter le meme nombre de bits, sinon `L_total` classerait des
    ecritures plutot que des modeles.
    """
    minimal = automate.minimise().canonical()
    longueurs = model_length(
        minimal.n_states, minimal.alphabet_size, n_classes, n_guards,
        n_variables, cuts_per_variable,
    )
    erreurs = _erreurs(minimal, echantillons)
    donnees = data_length(len(echantillons), erreurs, n_classes)
    etape = TraceStep(
        n_states=minimal.n_states,
        l_model=longueurs["L_model"],
        l_data=donnees,
        l_total=longueurs["L_model"] + donnees,
        errors=erreurs,
        automaton=minimal,
    )
    etape.n_units = len(echantillons)
    return etape


def learn_trace(
    echantillons: list[Sample],
    alphabet_size: int,
    *,
    strategy: str = "edsm",
    n_classes: int = 2,
    labels: tuple[str, ...] = ("negatif", "positif"),
    n_guards: int = 1,
    n_variables: int = 1,
    cuts_per_variable: int = 1,
    regime: str = "equilibre",
    apta: APTA | None = None,
) -> tuple[APTA, list[TraceStep]]:
    """Fusionne les etats et rend le chemin complet, du plus fin au plus grossier.

    C'est ce chemin qui remplace un reglage : le nombre d'etats ne se decide pas
    par un parametre mais en choisissant un point sur cette trace, au minimum de
    `L_total` puis en reculant tant que la validation ne se degrade pas.

    Les regimes stricts n'acceptent **aucune** fusion creant une incoherence :
    c'est ce qui rend leur garantie vraie plutot que probable. Le regime
    equilibre avec la strategie `mdl` en tolere, tant que le total de bits
    baisse.

    `apta` : l'arbre deja construit par `CalculAutomate` sur ces memes
    echantillons. Il n'est jamais modifie ici -- la fusion travaille sur une
    partition a part --, ce qui permet de le partager entre les trois regimes.
    """
    if strategy not in STRATEGIES:
        raise AnalysisError(
            f"Strategie '{strategy}' inconnue. Acceptees : {', '.join(STRATEGIES)}."
        )
    if regime not in REGIMES:
        raise AnalysisError(f"Regime '{regime}' inconnu. Acceptes : {', '.join(REGIMES)}.")
    tolerer_erreurs = regime == "equilibre" and strategy == "mdl"

    if apta is None:
        apta = build_apta(echantillons, alphabet_size)
    elif apta.alphabet_size != alphabet_size:
        raise AnalysisError(
            f"APTA construit pour {apta.alphabet_size} symboles, alphabet de {alphabet_size}."
        )
    partition = _Partition(apta.n_states)
    trace = [
        _mesurer(
            _vers_automate(apta, partition, n_classes, labels, regime),
            echantillons, n_classes, n_guards, n_variables, cuts_per_variable,
        )
    ]

    rouges = [0]
    while True:
        bleus = _frange_bleue(apta, partition, rouges)
        if not bleus:
            break
        bleu = bleus[0]

        meilleur: tuple[Any, ...] | None = None
        candidat_partition: _Partition | None = None
        for rouge in sorted(rouges):
            essai = _tenter_fusion(
                apta, partition, rouge, bleu, tolerer_erreurs=tolerer_erreurs
            )
            if essai is None:
                continue
            if strategy == "rpni":
                # RPNI accepte la premiere fusion valide dans l'ordre canonique.
                meilleur, candidat_partition = (0, rouge), essai
                break
            score = _score_candidat(
                apta, essai, echantillons, strategy, n_classes, labels,
                n_guards, n_variables, cuts_per_variable, regime,
            )
            # departage : score decroissant, puis plus petit indice rouge.
            cle = (-score, rouge)
            if meilleur is None or cle < meilleur:
                meilleur, candidat_partition = cle, essai

        if candidat_partition is None:
            rouges.append(bleu)
            continue

        partition = candidat_partition
        trace.append(
            _mesurer(
                _vers_automate(apta, partition, n_classes, labels, regime),
                echantillons, n_classes, n_guards, n_variables, cuts_per_variable,
            )
        )
        rouges = sorted({partition.find(r) for r in rouges})

    return apta, trace


def _score_candidat(
    apta: APTA,
    essai: _Partition,
    echantillons: list[Sample],
    strategy: str,
    n_classes: int,
    labels: tuple[str, ...],
    n_guards: int,
    n_variables: int,
    cuts_per_variable: int,
    regime: str,
) -> float:
    if strategy == "mdl":
        etape = _mesurer(
            _vers_automate(apta, essai, n_classes, labels, regime),
            echantillons, n_classes, n_guards, n_variables, cuts_per_variable,
        )
        # Bits economises : plus c'est grand, meilleure est la fusion.
        return -etape.l_total
    score = 0
    for bloc in sorted({essai.find(x) for x in range(apta.n_states)}):
        comptes: dict[int, int] = {}
        for etat in range(apta.n_states):
            if essai.find(etat) != bloc:
                continue
            for etiquette, nombre in apta.counts[etat].items():
                comptes[etiquette] = comptes.get(etiquette, 0) + nombre
        if comptes:
            score += max(comptes.values()) - 1
    return score


def _frange_bleue(apta: APTA, partition: _Partition, rouges: list[int]) -> list[int]:
    """Etats accessibles depuis les rouges sans en etre, en ordre canonique."""
    ensemble = {partition.find(r) for r in rouges}
    bleus: set[int] = set()
    for etat in range(apta.n_states):
        if partition.find(etat) not in ensemble:
            continue
        for _, cible in sorted(apta.transitions[etat].items()):
            racine = partition.find(cible)
            if racine not in ensemble:
                bleus.add(racine)
    return sorted(bleus)


# ------------------------------------------------------------------- regimes


def encadrement(
    a_moins: Automaton, a_plus: Automaton, echantillons: list[Sample]
) -> dict[str, Any]:
    """La part d'indecision entre les deux automates stricts.

    `L(A-) ⊆ L(f) ⊆ L(A+)` : ce qu'accepte `A-` est certainement positif, ce que
    rejette `A+` est certainement negatif, le reste est indetermine. Rendre
    cette part est plus honnete qu'un taux de bonne classification, et cela ne
    demande aucune hypothese supplementaire.
    """
    certains_positifs = 0
    certains_negatifs = 0
    indetermines = 0
    incoherents = 0

    for exemple in echantillons:
        dans_moins = a_moins.predict_sequence(exemple.symbols) == POSITIF
        dans_plus = a_plus.predict_sequence(exemple.symbols) == POSITIF
        if dans_moins and not dans_plus:
            # L'encadrement serait viole : A- doit etre inclus dans A+.
            incoherents += 1
        elif dans_moins:
            certains_positifs += 1
        elif not dans_plus:
            certains_negatifs += 1
        else:
            indetermines += 1

    total = max(len(echantillons), 1)
    return {
        "certainement_positif": certains_positifs,
        "certainement_negatif": certains_negatifs,
        "indetermine": indetermines,
        "part_indecision": round(indetermines / total, 6),
        "incoherences": incoherents,
        "identiques": indetermines == 0 and incoherents == 0,
    }


# ------------------------------------------------- decoupes deterministes


def split_holdout(
    echantillons: list[Sample], part: float
) -> tuple[list[Sample], list[Sample]]:
    """Reserve un bloc, decoupe par identifiant trie -- **jamais tire au hasard**.

    Le bloc reserve n'est utilise ni pour les seuils, ni pour l'alphabet, ni
    pour la fusion, ni pour la selection. Il est consulte une seule fois, a la
    fin. Toute reutilisation casse la borne : c'est une propriete testable, pas
    une consigne de redaction.
    """
    if not 0.0 < part < 1.0:
        raise AnalysisError(
            f"`holdout_share` vaut {part}, attendu strictement entre 0 et 1."
        )
    identifiants = sorted({e.identifier for e in echantillons})
    n_reserves = max(1, int(round(part * len(identifiants))))
    reserves = set(identifiants[-n_reserves:])
    apprentissage = [e for e in echantillons if e.identifier not in reserves]
    reserve = [e for e in echantillons if e.identifier in reserves]
    if not apprentissage:
        raise AnalysisError(
            "L'echantillon reserve absorbe toutes les donnees : baisse "
            "`holdout_share`."
        )
    return apprentissage, reserve


def deterministic_folds(echantillons: list[Sample], k: int) -> list[list[int]]:
    """Plis par identifiant trie modulo `k`.

    Pas de melange, pas de graine : deux executions donnent les memes plis, et
    un lecteur du rapport peut les reconstituer a la main.
    """
    if k < 2:
        raise AnalysisError(f"`cv_folds` vaut {k}, il en faut au moins 2.")
    identifiants = sorted({e.identifier for e in echantillons})
    appartenance = {ident: i % k for i, ident in enumerate(identifiants)}
    plis: list[list[int]] = [[] for _ in range(k)]
    for position, exemple in enumerate(echantillons):
        plis[appartenance[exemple.identifier]].append(position)
    return plis


def select_step(
    trace: list[TraceStep],
    *,
    m_max: int,
    erreurs_validation: dict[int, tuple[float, float]] | None = None,
) -> tuple[TraceStep, str]:
    """Choisit un cran de la trace : minimum MDL, puis regle a une erreur type.

    Le nombre d'etats n'est **jamais** choisi sur l'erreur d'apprentissage :
    elle designerait toujours l'automate le plus gros. Le minimum de `L_total`
    tranche, puis on recule vers moins d'etats tant que la validation reste dans
    l'incertitude du minimum.
    """
    if not trace:
        raise AnalysisError("Trace vide : aucun automate a selectionner.")

    if m_max <= 0:
        # « Aucun automate a etats n'est justifiable » : le budget d'Occam est
        # epuise par la seule description des seuils. On rend la structure la
        # plus simple de la trace -- la regle sans memoire. C'est un resultat,
        # pas une panne, et l'appelant le signale comme tel.
        plus_simple = min(trace, key=lambda e: (e.n_states, e.l_total))
        return plus_simple, (
            "Aucun automate a etats n'est justifiable par les donnees : le budget de "
            "bits est epuise par la seule description des seuils. La structure la plus "
            f"simple de la trace est rendue a la place ({plus_simple.n_states} etats, "
            "puits compris), et elle vaut regle a seuil sans memoire."
        )

    eligibles = [etape for etape in trace if 0 < etape.n_states <= m_max]
    if not eligibles:
        # Le plafond est atteignable en principe mais aucun cran de la trace n'y
        # descend : on prend le plus petit disponible plutot que de refuser.
        plus_simple = min(trace, key=lambda e: (e.n_states, e.l_total))
        return plus_simple, (
            f"Aucun cran de la trace ne descend sous {m_max} etats ; le plus petit "
            f"disponible en compte {plus_simple.n_states}. La garantie d'Occam ne "
            "couvre donc pas ce modele."
        )

    if not erreurs_validation:
        # departage : L_total croissant, puis moins d'etats.
        meilleur = min(eligibles, key=lambda e: (e.l_total, e.n_states))
        return meilleur, (
            f"Minimum de L_total = {meilleur.l_total} bits a {meilleur.n_states} etats "
            f"({meilleur.l_model} pour le modele, {meilleur.l_data} pour les erreurs)."
        )

    notes = {
        etape.n_states: erreurs_validation[etape.n_states]
        for etape in eligibles
        if etape.n_states in erreurs_validation
    }
    if not notes:
        meilleur = min(eligibles, key=lambda e: (e.l_total, e.n_states))
        return meilleur, "Aucune erreur de validation disponible : minimum de L_total."

    m_optimal = min(sorted(notes), key=lambda m: (notes[m][0], m))
    moyenne, ecart = notes[m_optimal]
    plafond = moyenne + ecart
    m_retenu = min(m for m in sorted(notes) if notes[m][0] <= plafond)
    retenu = next(e for e in eligibles if e.n_states == m_retenu)
    return retenu, (
        f"Erreur de validation minimale a {m_optimal} etats ({moyenne:.4f} ± {ecart:.4f}) ; "
        f"regle a une erreur type : {m_retenu} etats suffisent "
        f"({notes[m_retenu][0]:.4f}). Le nombre d'etats n'est jamais choisi sur "
        "l'erreur d'apprentissage."
    )


#: Seuil par defaut de la regle R4 : le nombre de visites sous lequel un etat
#: n'est pas soutenu par les donnees. C'est la valeur que la figure
#: d'occupation affichait deja, sans qu'aucun calcul ne l'applique.
MIN_VISITS_PER_STATE = 20

#: Pourquoi R6 (transitions non soutenues) n'est pas livree -- rendu tel quel
#: dans le resultat, pour qu'une absence ne se lise pas comme une verification.
R6_NON_LIVREE = (
    "La regle R6 (transitions franchies trop rarement) n'est pas appliquee : elle "
    "porterait sur un compte de franchissements par transition, que l'apprentissage ne "
    "produit pas et que l'automate ne porte pas. Seule R4 (etats visites trop "
    "rarement) est verifiee."
)


def support_violations(automate: Automaton, *, min_visits: int) -> list[dict[str, Any]]:
    """Etats non soutenus par les donnees -- regle R4 seule (to_do §3.4).

    Un etat visite trois fois ne decrit pas une regle, il decrit trois
    trajectoires. Le puits n'est pas examine : il ne decrit rien, par
    construction.

    R6 n'est pas verifiee, et ce n'est pas un oubli : voir `R6_NON_LIVREE`.
    Une garantie partielle mais tenue vaut mieux qu'une garantie nominale et
    morte.
    """
    violations: list[dict[str, Any]] = []
    for etat in range(automate.n_states):
        if etat == automate.sink or not automate.visits:
            continue
        if automate.visits[etat] < min_visits:
            violations.append(
                {
                    "type": "etat_non_soutenu",
                    "etat": etat,
                    "visites": automate.visits[etat],
                    "seuil": min_visits,
                }
            )
    return violations


def confusion(automate: Automaton, echantillons: list[Sample]) -> dict[str, Any]:
    """Matrice de confusion binaire, avec precision et rappel."""
    vp = fp = vn = fn = 0
    for exemple in echantillons:
        predit = automate.predict_sequence(exemple.symbols)
        if predit == POSITIF and exemple.label == POSITIF:
            vp += 1
        elif predit == POSITIF:
            fp += 1
        elif exemple.label == POSITIF:
            fn += 1
        else:
            vn += 1
    total = max(len(echantillons), 1)
    return {
        "vrais_positifs": vp,
        "faux_positifs": fp,
        "vrais_negatifs": vn,
        "faux_negatifs": fn,
        "precision": round(vp / (vp + fp), 6) if vp + fp else None,
        "rappel": round(vp / (vp + fn), 6) if vp + fn else None,
        "erreur": round((fp + fn) / total, 6),
    }


def majority_error(echantillons: list[Sample]) -> float:
    """Erreur de la classe majoritaire : la reference la plus basse qui soit."""
    if not echantillons:
        return 0.0
    comptes: dict[int, int] = {}
    for exemple in echantillons:
        comptes[exemple.label] = comptes.get(exemple.label, 0) + 1
    return 1.0 - max(comptes.values()) / len(echantillons)


def memoryless_error(echantillons: list[Sample], alphabet_size: int) -> float:
    """Erreur de la meilleure regle a seuil **sans memoire** (`m = 1` par symbole).

    C'est la reference qui compte : si l'automate ne la bat pas, la memoire
    d'etat n'est pas justifiee, et le rapport doit l'ecrire en tete plutot qu'en
    note de bas de page.
    """
    if not echantillons:
        return 0.0
    par_symbole: dict[int, dict[int, int]] = {}
    for exemple in echantillons:
        # Sans memoire : seule la derniere observation compte.
        dernier = exemple.symbols[-1] if exemple.symbols else 0
        comptes = par_symbole.setdefault(dernier, {})
        comptes[exemple.label] = comptes.get(exemple.label, 0) + 1
    del alphabet_size

    erreurs = 0
    for comptes in par_symbole.values():
        erreurs += sum(comptes.values()) - max(comptes.values())
    return erreurs / len(echantillons)


def bits_to_parameters(l_model: int, n: int) -> float:
    """Equivalent-parametres d'une longueur de description, pour comparer a §6.

    `L_model / (0,5 log2 N)` : un parametre reel coute environ `0,5 log2 N` bits
    dans les criteres d'information classiques, ce qui rend les deux monnaies
    comparables.
    """
    if n <= 1:
        return float(l_model)
    return l_model / (0.5 * math.log2(n))


# --------------------------------------------------------------- la chaine


@dataclass
class Chaine:
    """Ce qu'une execution complete de la chaine produit.

    Le meme objet est produit dans chaque pli de validation croisee **et** sur
    l'ensemble d'apprentissage. C'est la meme fonction qui les fabrique : la
    regle « tout se refait dans le pli » est ainsi vraie par construction, et
    non par vigilance.
    """

    cuts: dict[int, Any]
    encoding: Any
    apta: APTA
    trace: list[TraceStep]
    retenu: TraceStep
    motif: str
    m_max: int
    occam: dict[str, Any]
    conflits: dict[str, Any]
    candidates: list[dict[str, Any]] = field(default_factory=list)


def encoder(
    matrice: Any,
    identifiants: list[str],
    encoding: Any,
    mode: str,
    etiquettes: Any,
) -> list[Sample]:
    """Transforme les lignes en exemples, selon le mode.

    En mode sequentiel, une sequence donne un mot : un symbole par instant, et
    l'etiquette est celle de la sequence. En mode statique, une ligne donne un
    mot : un symbole par variable, dans l'ordre fixe.
    """
    import numpy as np

    donnees = np.asarray(matrice, dtype="float64")
    if mode == "statique":
        return [
            Sample(
                symbols=encoding.encode_row(donnees[i]),
                label=int(etiquettes[i]),
                identifier=identifiants[i],
            )
            for i in range(donnees.shape[0])
        ]

    symboles = encoding.encode(donnees)
    groupes: dict[str, list[int]] = {}
    for position, identifiant in enumerate(identifiants):
        groupes.setdefault(identifiant, []).append(position)
    return [
        Sample(
            symbols=tuple(int(symboles[i]) for i in positions),
            label=int(etiquettes[positions[0]]),
            identifier=identifiant,
        )
        for identifiant, positions in sorted(groupes.items())
    ]


def chaine_complete(
    matrice: Any,
    etiquettes: Any,
    identifiants: list[str],
    noms: list[str],
    *,
    mode: str,
    regime: str,
    strategy: str,
    options: dict[str, Any],
    reglages: dict[str, Any],
    n_classes: int = 2,
    labels: tuple[str, ...] = ("negatif", "positif"),
) -> Chaine:
    """Seuils, alphabet, APTA, fusion, selection -- **tout**, sur ces lignes seules.

    Appelee telle quelle dans chaque pli d'apprentissage : c'est la « couture
    fidele » de la comparaison inter-branches (to_do §3.4). Un seuil calcule
    sur toutes les donnees puis evalue en validation croisee donne un resultat
    optimiste et faux ; ici la question ne se pose pas, puisque la fonction ne
    voit jamais que ce qu'on lui donne.

    Un `CalculAutomate` neuf par appel : le bloc CALCULATE ne survit jamais a
    l'ensemble de lignes qui l'a produit.
    """
    calcul = CalculAutomate.construire(
        matrice, etiquettes, identifiants, noms, mode=mode, options=options
    )
    return chaine_depuis_calcul(
        calcul,
        regime=regime,
        strategy=strategy,
        options=options,
        reglages=reglages,
        n_classes=n_classes,
        labels=labels,
    )


@dataclass(frozen=True)
class CalculAutomate:
    """CALCULATE de l'automate : discretisation, encodage, conflits, APTA.

    Rien de ce bloc ne depend du regime ni de la strategie de fusion : il se
    construit **une fois** par ensemble de lignes et sert aux trois regimes.
    Avant la refonte, il etait recalcule quatre fois a l'identique par appel.

    **Portee de vie stricte** : construit, utilise pour les regimes d'un meme
    ensemble de lignes, jete. Il ne se partage jamais entre plis de validation
    croisee, ni entre apprentissage et reserve -- ce serait la fuite que
    `_validation_croisee()` interdit (les seuils se recalculent dans chaque pli).

    Expose les trois nombres qui parametrent `L_Sigma` comme attributs simples :
    ni ce bloc ni l'operation ne stockent de `L_model` precalcule ; c'est
    `model_length()`, fonction libre, qui les convertit en bits pour qui en a
    besoin.

    Fige (`frozen`) ; l'APTA qu'il porte n'est jamais modifie par la fusion.
    """

    cuts: dict[int, Any]
    encoding: Any
    candidates: tuple[dict[str, Any], ...]
    echantillons: tuple[Sample, ...]
    conflits: dict[str, Any]
    apta: APTA
    n_guards: int
    n_variables: int
    cuts_per_variable: int

    @property
    def taille_alphabet(self) -> int:
        return int(self.encoding.size)

    @classmethod
    def construire(
        cls,
        matrice: Any,
        etiquettes: Any,
        identifiants: list[str],
        noms: list[str],
        *,
        mode: str,
        options: dict[str, Any],
    ) -> CalculAutomate:
        from .thresholds import all_cuts, build_alphabet, build_static_encoding

        coupures = all_cuts(
            matrice, etiquettes, noms,
            max_cuts=int(options.get("max_cuts_per_variable", 4)),
        )
        candidates: list[dict[str, Any]] = []
        if mode == "statique":
            encoding = build_static_encoding(coupures, noms)
        else:
            encoding, candidates = build_alphabet(
                matrice, etiquettes, coupures, noms,
                max_size=int(options.get("max_alphabet_size", 8)),
            )

        echantillons = encoder(matrice, identifiants, encoding, mode, etiquettes)
        return cls(
            cuts=coupures,
            encoding=encoding,
            candidates=tuple(candidates),
            echantillons=tuple(echantillons),
            conflits=detect_conflicts(echantillons),
            apta=build_apta(echantillons, encoding.size),
            n_guards=sum(len(v) for v in coupures.values()),
            n_variables=len(noms),
            cuts_per_variable=max((len(v) for v in coupures.values()), default=1),
        )


def chaine_depuis_calcul(
    calcul: CalculAutomate,
    *,
    regime: str,
    strategy: str,
    options: dict[str, Any],
    reglages: dict[str, Any],
    n_classes: int = 2,
    labels: tuple[str, ...] = ("negatif", "positif"),
) -> Chaine:
    """L'operation, pour un regime : fusion, plafonds (DQC), selection.

    S'execute une fois par regime contre le meme `CalculAutomate`.
    """
    echantillons = list(calcul.echantillons)
    apta, trace = learn_trace(
        echantillons,
        calcul.taille_alphabet,
        strategy=strategy,
        n_classes=n_classes,
        labels=labels,
        n_guards=calcul.n_guards,
        n_variables=calcul.n_variables,
        cuts_per_variable=calcul.cuts_per_variable,
        regime=regime,
        apta=calcul.apta,
    )

    m_max, occam = _plafonds(
        echantillons, calcul.taille_alphabet, n_classes, calcul.n_guards,
        calcul.n_variables, calcul.cuts_per_variable, options, reglages,
    )
    retenu, motif = select_step(trace, m_max=m_max)
    return Chaine(
        cuts=calcul.cuts,
        encoding=calcul.encoding,
        apta=apta,
        trace=trace,
        retenu=retenu,
        motif=motif,
        m_max=m_max,
        occam=occam,
        conflits=calcul.conflits,
        candidates=list(calcul.candidates),
    )


def _plafonds(
    echantillons: list[Sample],
    taille_alphabet: int,
    n_classes: int,
    n_guards: int,
    n_variables: int,
    cuts_max: int,
    options: dict[str, Any],
    reglages: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    """Les trois plafonds sur le nombre d'etats, et le detail de leur calcul.

    Le detail est rendu et pas seulement le minimum : « aucun automate a etats
    justifiable » est un verdict qui doit montrer ses trois nombres, sinon il
    ressemble a une panne.
    """
    from .automaton import evidence_cap, max_states_for_budget, model_length, occam_budget

    n = len(echantillons)
    epsilon = float(options.get("bound_epsilon", 0.15))
    delta = float(options.get("bound_delta", 0.05))
    garantie = str(options.get("garantie", "les_deux"))

    # Le surcout, c'est `L_Sigma` : le cout de decrire les seuils, qui ne depend
    # pas du nombre d'etats. Il se calcule, il ne se devine pas depuis un
    # `L_model` deja assemble.
    surcout = model_length(
        1, taille_alphabet, n_classes, n_guards, n_variables, cuts_max
    )["L_sigma"]

    budget = occam_budget(n, epsilon, delta)
    m_occam = max_states_for_budget(
        budget, taille_alphabet, n_classes, surcout,
        plafond=int(reglages["max_states"]),
    )
    transitions = sum(len(e.symbols) for e in echantillons)
    m_evidence = evidence_cap(
        transitions, taille_alphabet, int(options.get("cells_evidence", 10))
    )

    plafonds = [int(reglages["max_states"]), m_evidence]
    if garantie in {"occam", "les_deux"}:
        plafonds.append(m_occam)
    m_max = max(0, min(plafonds))

    return m_max, {
        "N": n,
        "epsilon": epsilon,
        "delta": delta,
        "budget_bits": round(budget, 2),
        "surcout_bits": surcout,
        "m_occam": m_occam,
        "m_evidence": m_evidence,
        "m_lisibilite": int(reglages["max_states"]),
        "m_max": m_max,
        "garantie": garantie,
        "aucun_etat_justifiable": m_max == 0,
    }


def certificat_holdout(
    automates: dict[str, Automaton], reserve: list[Sample], delta: float
) -> dict[str, Any]:
    """Consulte l'echantillon reserve. **Une seule fois, a la toute fin.**

    Il n'a servi ni aux seuils, ni a l'alphabet, ni a la fusion, ni a la
    selection. Toute reutilisation anterieure casserait la borne -- et la borne
    est la seule chose que ce certificat apporte.
    """
    if not reserve:
        return {"disponible": False, "raison": "aucun echantillon reserve"}

    from .automaton import holdout_bound

    demi_largeur = holdout_bound(len(reserve), delta, max(len(automates), 1))
    mesures = {}
    for nom, automate in sorted(automates.items()):
        erreurs = _erreurs(automate, reserve)
        taux = erreurs / len(reserve)
        mesures[nom] = {
            "erreur_holdout": round(taux, 6),
            "borne_superieure": round(min(1.0, taux + demi_largeur), 6),
        }
    return {
        "disponible": True,
        "n_holdout": len(reserve),
        "demi_largeur": round(demi_largeur, 6),
        "n_modeles": len(automates),
        "mesures": mesures,
        "note": (
            "L'echantillon reserve n'a servi a aucun choix : ni seuils, ni alphabet, "
            "ni fusion, ni selection. Il est consulte une seule fois, ici."
        ),
    }


@dataclass(frozen=True)
class OperationAutomate:
    """L'operation de l'automate (to_do §3.4) : ne porte que la declaration.

    `reglages["max_states"]` retombe sur `MAX_STATES` -- une seule source de
    verite pour le plafond de lisibilite.
    """

    target: str
    inputs: tuple[str, ...] = ()
    options: dict[str, Any] = field(default_factory=dict)
    reglages: dict[str, Any] = field(default_factory=dict)

    def executer(
        self, frame: Any, schema: dict[str, Any], *, nom: str = "automate"
    ) -> ResultatAutomate:
        import time

        from .automaton import MAX_STATES

        options = dict(self.options or {})
        reglages = {
            **self.reglages,
            "max_states": int(
                self.reglages.get("max_states") or options.get("max_states") or MAX_STATES
            ),
        }
        debut = time.monotonic()
        resultat = _chaine_automate(
            frame, schema, self.target, list(self.inputs), options, reglages
        )
        return ResultatAutomate(nom=nom, resultat=resultat, duree_s=time.monotonic() - debut)


@dataclass(frozen=True)
class ResultatAutomate:
    """L'objet englobant de l'automate : ce que l'agent et le rapport lisent.

    Porte les **trois** automates (un par regime), la trace complete du regime
    principal, l'encadrement, le certificat de reserve, les references et les
    sorties de CALCULATE -- sous les memes cles que `automaton_figures.py` lit
    deja (`trace`, `occam`, `retenu`, `automaton`, `encoding`, `references`,
    `cuts`, `inputs`, et desormais `min_visits_per_state`), pour que la trace
    de fusion garde son role explicatif.

    `model_hash()` identifie un automate deja produit ; il ne se substitue
    jamais a l'empreinte du plan, qui garde une declaration avant calcul.
    Aucune transition d'etat apres construction.
    """

    nom: str
    resultat: dict[str, Any]
    duree_s: float = 0.0

    @property
    def automates(self) -> dict[str, Automaton]:
        return dict(self.resultat["automates"])

    def explain(self) -> list[str]:
        """Le recit du resultat, chaque phrase citant un nombre calcule."""
        r = self.resultat
        occam = r["occam"]
        refs = r["references"]
        phrases = [
            f"{r['n_units']} unite(s) d'apprentissage en mode {r['mode']}, classe positive "
            f"'{r['positive_class']}' ; {r['n_holdout']} unite(s) mises de cote et "
            "consultees une seule fois.",
            f"Plafond sur le nombre d'etats : {occam['m_max']} (lisibilite "
            f"{occam['m_lisibilite']}, evidence {occam['m_evidence']}, Occam "
            f"{occam['m_occam']} pour un budget de {occam['budget_bits']} bits dont "
            f"{occam['surcout_bits']} pour decrire les seuils).",
            f"{r['retenu']['n_states']} etat(s) retenu(s) : {r['retenu']['selection']}",
            f"Erreur d'apprentissage {refs['automate']:.4f}, contre "
            f"{refs['sans_memoire']:.4f} pour la regle sans memoire et "
            f"{refs['classe_majoritaire']:.4f} pour la classe majoritaire.",
        ]
        cadre = r.get("encadrement")
        if cadre:
            phrases.append(
                f"Encadrement : {cadre['certainement_positif']} unite(s) certainement "
                f"positive(s), {cadre['certainement_negatif']} certainement negative(s), "
                f"{cadre['indetermine']} indeterminee(s) (part d'indecision "
                f"{cadre['part_indecision']:.4f})."
            )
        support = r["support"]
        phrases.append(
            f"Regle R4 (au moins {support['min_visits_per_state']} visites par etat) : "
            f"{len(support['violations'])} etat(s) non soutenu(s). {support['R6']}"
        )
        return phrases

    def resume_agent(self) -> dict[str, Any]:
        r = self.resultat
        return {
            "target": r["target"],
            "mode": r["mode"],
            "positive_class": r["positive_class"],
            "n_units": r["n_units"],
            "n_holdout": r["n_holdout"],
            "n_states": r["retenu"]["n_states"],
            "model_hash": r["retenu"]["model_hash"],
            "selection": r["retenu"]["selection"],
            "canonical": r["retenu"]["canonical"],
            "regimes": {
                nom: {k: v for k, v in detail.items() if k not in {"conflits", "dot"}}
                for nom, detail in r["regimes"].items()
            },
            "occam": r["occam"],
            "certificat": r["certificat"],
            "encadrement": r["encadrement"],
            "references": r["references"],
            "support": r["support"],
            "ordre_sequence": r["ordre_sequence"],
            "parametres_equivalents": r["parametres_equivalents"],
        }

    def report(self) -> dict[str, Any]:
        return {
            "resume": self.resume_agent(),
            "explication": self.explain(),
            "candidats": {
                "evalues": len(self.resultat["trace"]),
                "retenus": 1,
                "ecartes": {},
            },
            "settings": {
                **{k: v for k, v in self.resultat["reglages"].items()},
                "min_visits_per_state": self.resultat["min_visits_per_state"],
            },
            "warnings": list(self.resultat["warnings"]),
        }

    def rapporter(self, document: Any, *, theme: str, plotly_js: str) -> None:
        """Le rendu de l'automate sous les rubriques de l'etape -- trace de
        fusion comprise, et la forme canonique de chacun des trois regimes."""
        from .report import Rubriques, rapporter_automate

        rapporter_automate(
            document,
            self.resultat,
            rubriques=Rubriques.pour_etape(self.nom),
            theme=theme,
            plotly_js=plotly_js,
        )


def _chaine_automate(
    frame: Any,
    schema: dict[str, Any],
    target: str,
    inputs: list[str],
    options: dict[str, Any],
    reglages: dict[str, Any],
) -> dict[str, Any]:
    """Chaine complete : reserve, validation croisee, trois regimes, encadrement.

    L'ordre des operations porte les garanties :

    1. l'echantillon reserve est mis de cote **avant tout**, par identifiant
       trie. Rien de ce qui suit ne le voit ;
    2. la validation croisee refait la chaine entiere dans chaque pli -- seuils
       compris. Un seuil calcule sur toutes les donnees puis evalue ainsi
       donnerait un chiffre optimiste et faux ;
    3. les trois regimes sont appris sur l'ensemble d'apprentissage ;
    4. la reserve est consultee une fois, a la fin, pour ces trois automates.
    """
    import numpy as np
    import pandas as pd

    options = dict(options or {})
    colonnes = {c["name"]: c for c in schema["columns"]}
    if target not in colonnes:
        raise AnalysisError(
            f"Cible '{target}' absente du jeu. Colonnes : {', '.join(colonnes)}."
        )

    sequence_id = options.get("sequence_id") or None
    mode = str(options.get("mode") or "auto")
    if mode == "auto":
        mode = "sequentiel" if sequence_id else "statique"
    if mode not in {"sequentiel", "statique"}:
        raise AnalysisError(
            f"`mode` vaut '{mode}', attendu 'sequentiel', 'statique' ou 'auto'."
        )
    if mode == "sequentiel" and not sequence_id:
        raise AnalysisError(
            "Le mode sequentiel exige `sequence_id` : sans lui, rien ne dit quelles "
            "lignes forment une meme suite.",
            hint="Donne le nom de la colonne qui identifie chaque enregistrement, ou "
            "passe en `mode: 'statique'` si les observations sont independantes.",
        )

    entrees = list(inputs) if inputs else [
        nom
        for nom, meta in colonnes.items()
        if nom not in {target, sequence_id}
        and meta.get("type") in {"float", "int"}
        and not meta.get("is_constant")
    ]
    if not entrees:
        raise AnalysisError(f"Aucune variable numerique exploitable a cote de '{target}'.")

    travail = frame.reset_index(drop=True)
    brut = travail[target]
    classes = sorted(pd.unique(brut.dropna()).tolist(), key=str)
    positive = options.get("positive_class")
    if len(classes) != 2 and positive is None:
        raise AnalysisError(
            f"La cible '{target}' porte {len(classes)} valeurs distinctes. Les regimes "
            "stricts raisonnent en un-contre-tous et exigent alors `positive_class`.",
            hint="Precise `positive_class`, ou restreins-toi au regime equilibre.",
        )
    if positive is None:
        positive = classes[-1]
    else:
        # Une **valeur** choisie parmi celles reellement observees, jamais une
        # fonction (to_do §3.4). Une valeur absente -- ou de type different,
        # « 1 » contre 1 -- donnerait sinon des etiquettes toutes negatives,
        # sans que rien ne le signale.
        par_texte = {str(c): c for c in classes}
        if str(positive) not in par_texte:
            raise AnalysisError(
                f"`positive_class` vaut {positive!r}, absente de la cible '{target}'. "
                f"Valeurs observees : {', '.join(par_texte)}."
            )
        positive = par_texte[str(positive)]
    etiquettes = (brut == positive).astype(int).to_numpy()
    labels = (f"non {positive}", str(positive))

    matrice = travail[entrees].apply(pd.to_numeric, errors="coerce").to_numpy(dtype="float64")
    identifiants = (
        travail[sequence_id].astype(str).tolist()
        if sequence_id
        else [f"r{i:07d}" for i in range(len(travail))]
    )

    # 1. La reserve, avant tout le reste.
    tous = [
        Sample(symbols=(), label=int(etiquettes[i]), identifier=identifiants[i])
        for i in range(len(identifiants))
    ]
    part = float(options.get("holdout_share", 0.25))
    garantie = str(options.get("garantie", "les_deux"))
    if garantie in {"holdout", "les_deux"}:
        _, reserve_lignes = split_holdout(tous, part)
        reserves = {e.identifier for e in reserve_lignes}
    else:
        reserves = set()
    masque_apprentissage = np.array([i not in reserves for i in identifiants])
    if masque_apprentissage.sum() < 2:
        raise AnalysisError("L'echantillon reserve absorbe presque tout le jeu.")

    strategy = _strategie(options)
    contexte = {
        "mode": mode,
        "strategy": strategy,
        "options": options,
        "reglages": reglages,
        "labels": labels,
        "noms": entrees,
    }

    # 2. Validation croisee, chaine refaite dans chaque pli.
    validation = _validation_croisee(
        matrice[masque_apprentissage],
        etiquettes[masque_apprentissage],
        [i for i, garde in zip(identifiants, masque_apprentissage, strict=True) if garde],
        contexte,
        int(options.get("cv_folds", 5)),
    )

    # 3. Les trois regimes, sur l'ensemble d'apprentissage -- contre UN SEUL
    #    bloc CALCULATE, construit ici et jete a la fin de cet appel.
    regimes_demandes = list(options.get("regimes") or REGIMES)
    inconnus = [r for r in regimes_demandes if r not in REGIMES]
    if inconnus:
        raise AnalysisError(
            f"Regime '{inconnus[0]}' inconnu. Acceptes : {', '.join(REGIMES)}."
        )
    seuil_support = int(options.get("min_visits_per_state") or MIN_VISITS_PER_STATE)
    if seuil_support < 1:
        raise AnalysisError("`min_visits_per_state` doit valoir au moins 1.")
    apprentissage_ids = [
        i for i, garde in zip(identifiants, masque_apprentissage, strict=True) if garde
    ]
    calcul = CalculAutomate.construire(
        matrice[masque_apprentissage],
        etiquettes[masque_apprentissage],
        apprentissage_ids,
        entrees,
        mode=mode,
        options=options,
    )
    echantillons = list(calcul.echantillons)

    resultats: dict[str, Any] = {}
    automates: dict[str, Automaton] = {}
    chaines: dict[str, Chaine] = {}
    for regime in regimes_demandes:
        chaine = chaine_depuis_calcul(
            calcul,
            regime=regime,
            strategy="rpni" if regime != "equilibre" else strategy,
            options=options,
            reglages=reglages,
            labels=labels,
        )
        chaines[regime] = chaine
        automate = chaine.retenu.automaton
        automates[regime] = automate
        resultats[regime] = {
            "n_states": automate.n_states,
            "model_hash": automate.model_hash(),
            # Les trois automates s'exportent, pas seulement l'equilibre : la
            # forme canonique de A- et de A+ est une reference au meme titre.
            "canonical": automate.canonical_text(calcul.encoding),
            "dot": automate.to_dot(calcul.encoding),
            "confusion": confusion(automate, echantillons),
            "L_model": chaine.retenu.l_model,
            "L_data": chaine.retenu.l_data,
            "L_total": chaine.retenu.l_total,
            "selection": chaine.motif,
            "conflits": chaine.conflits,
            "faisable": chaine.conflits["n_conflicts"] == 0 or regime == "equilibre",
            "support": support_violations(automate, min_visits=seuil_support),
        }
        if not resultats[regime]["faisable"]:
            resultats[regime]["raison"] = (
                f"{chaine.conflits['n_conflicts']} suite(s) identiques portent des "
                "etiquettes contraires : aucun automate deterministe ne peut les "
                "satisfaire toutes. La version structurelle du regime est infaisable."
            )

    # Le regime equilibre avec la strategie demandee *est* la chaine principale :
    # deja calculee dans la boucle quand il y figure, elle n'est pas refaite.
    principale = chaines.get("equilibre") or chaine_depuis_calcul(
        calcul,
        regime="equilibre",
        strategy=strategy,
        options=options,
        reglages=reglages,
        labels=labels,
    )

    # 4. La reserve, consultee une fois.
    reserve_echantillons = (
        encoder(
            matrice[~masque_apprentissage],
            [i for i in identifiants if i in reserves],
            principale.encoding,
            mode,
            etiquettes[~masque_apprentissage],
        )
        if reserves
        else []
    )
    certificat = certificat_holdout(
        automates, reserve_echantillons, float(options.get("bound_delta", 0.05))
    )

    cadre = None
    if "sans_faux_positifs" in automates and "sans_faux_negatifs" in automates:
        cadre = encadrement(
            automates["sans_faux_positifs"], automates["sans_faux_negatifs"], echantillons
        )

    references = {
        "classe_majoritaire": round(majority_error(echantillons), 6),
        "sans_memoire": round(memoryless_error(echantillons, principale.encoding.size), 6),
        "automate": round(principale.retenu.errors / max(len(echantillons), 1), 6),
        "validation_croisee": validation,
    }
    references["memoire_justifiee"] = bool(
        references["automate"] < references["sans_memoire"]
    )

    avertissements = _avertissements(principale, references, cadre, garantie)
    non_soutenus = support_violations(principale.retenu.automaton, min_visits=seuil_support)
    if non_soutenus:
        avertissements.append(
            f"{len(non_soutenus)} etat(s) du modele retenu visite(s) moins de "
            f"{seuil_support} fois (regle R4) : ils decrivent quelques trajectoires, "
            "pas une regle. Le modele n'est pas rejete pour autant -- la selection "
            "reste celle de la borne MDL --, mais ces etats ne se generalisent pas."
        )

    # L'ordre des symboles d'une suite est celui des lignes : c'est une
    # propriete de la donnee, elle se declare (`sort_by`) plutot que de se
    # supposer.
    trie_par = (schema.get("ordre_lignes") or {}).get("trie_par")
    ordre = {
        "mode": mode,
        "trie_par": trie_par,
        "description": (
            "sans objet : en mode statique, chaque ligne est une unite independante."
            if mode == "statique"
            else f"ordre des lignes apres tri par '{trie_par}'."
            if trie_par
            else "ordre des lignes du fichier source, aucun `sort_by` ne l'a fixe."
        ),
    }
    if mode == "sequentiel" and not trie_par:
        avertissements.append(
            "L'ordre des instants de chaque suite est celui des lignes du fichier : "
            "aucun `sort_by` ne l'a fixe a la preparation. Si le fichier n'est pas "
            "deja chronologique, l'automate apprend un ordre qui n'existe pas."
        )

    return {
        "ordre_sequence": ordre,
        "reglages": dict(reglages),
        "automates": automates,
        "min_visits_per_state": seuil_support,
        "support": {
            "regle": "R4",
            "min_visits_per_state": seuil_support,
            "violations": non_soutenus,
            "R6": R6_NON_LIVREE,
        },
        "mode": mode,
        "target": target,
        "inputs": entrees,
        "positive_class": str(positive),
        "n_units": len(echantillons),
        "n_holdout": len(reserve_echantillons),
        "identifiants_apprentissage": sorted({e.identifier for e in echantillons}),
        "identifiants_reserve": sorted(reserves),
        "occam": principale.occam,
        "cuts": {noms: [c.to_dict() for c in liste] for noms, liste in principale.cuts.items()},
        "alphabet": principale.encoding.to_dict(),
        "alphabet_candidates": principale.candidates,
        "apta": principale.apta.to_dict(),
        "conflits": principale.conflits,
        "trace": [etape.to_dict() for etape in principale.trace],
        "retenu": {
            "n_states": principale.retenu.automaton.n_states,
            "model_hash": principale.retenu.automaton.model_hash(principale.encoding),
            "canonical": principale.retenu.automaton.canonical_text(principale.encoding),
            "dot": principale.retenu.automaton.to_dot(principale.encoding),
            "L_model": principale.retenu.l_model,
            "L_total": principale.retenu.l_total,
            "selection": principale.motif,
        },
        "automaton": principale.retenu.automaton,
        "encoding": principale.encoding,
        "samples": echantillons,
        "regimes": resultats,
        "encadrement": cadre,
        "certificat": certificat,
        "references": references,
        "parametres_equivalents": round(
            bits_to_parameters(principale.retenu.l_model, len(echantillons)), 3
        ),
        "warnings": avertissements,
    }


def _strategie(options: dict[str, Any]) -> str:
    choix = str(options.get("merge_strategy") or "auto")
    if choix not in STRATEGIES:
        raise AnalysisError(
            f"`merge_strategy` vaut '{choix}', attendu : {', '.join(STRATEGIES)}."
        )
    return "edsm" if choix == "auto" else choix


def _validation_croisee(
    matrice: Any,
    etiquettes: Any,
    identifiants: list[str],
    contexte: dict[str, Any],
    k: int,
) -> dict[str, Any]:
    """Plis par identifiant trie modulo `k`, chaine refaite dans chacun.

    Aucun melange, aucune graine : un lecteur du rapport peut reconstituer les
    plis a la main.
    """
    import numpy as np

    tous = [
        Sample(symbols=(), label=int(etiquettes[i]), identifier=identifiants[i])
        for i in range(len(identifiants))
    ]
    plis = deterministic_folds(tous, k)
    erreurs: list[float] = []
    par_taille: dict[int, list[float]] = {}

    for pli in plis:
        test = np.zeros(len(identifiants), dtype=bool)
        test[pli] = True
        if test.all() or not test.any():
            continue
        try:
            chaine = chaine_complete(
                matrice[~test],
                etiquettes[~test],
                [identifiants[i] for i in range(len(identifiants)) if not test[i]],
                contexte["noms"],
                mode=contexte["mode"],
                regime="equilibre",
                strategy=contexte["strategy"],
                options=contexte["options"],
                reglages=contexte["reglages"],
                labels=contexte["labels"],
            )
        except AnalysisError:
            continue
        echantillons_test = encoder(
            matrice[test],
            [identifiants[i] for i in range(len(identifiants)) if test[i]],
            chaine.encoding,
            contexte["mode"],
            etiquettes[test],
        )
        if not echantillons_test:
            continue
        taux = _erreurs(chaine.retenu.automaton, echantillons_test) / len(echantillons_test)
        erreurs.append(taux)
        par_taille.setdefault(chaine.retenu.automaton.n_states, []).append(taux)

    if not erreurs:
        return {"disponible": False, "raison": "aucun pli exploitable"}
    tableau = np.asarray(erreurs, dtype="float64")
    return {
        "disponible": True,
        "n_plis": len(erreurs),
        "erreur_moyenne": round(float(np.mean(tableau)), 6),
        "erreur_ecart_type": round(float(np.std(tableau)), 6),
        "par_taille": {
            taille: [round(float(np.mean(v)), 6), round(float(np.std(v)), 6)]
            for taille, v in sorted(par_taille.items())
        },
        "note": (
            "Seuils, alphabet, arbre des prefixes, fusion et selection sont refaits "
            "dans chaque pli. Un seuil calcule sur toutes les donnees donnerait un "
            "chiffre optimiste et faux."
        ),
    }


def _avertissements(
    chaine: Chaine, references: dict[str, Any], cadre: dict[str, Any] | None, garantie: str
) -> list[str]:
    sorties: list[str] = []
    if chaine.occam["aucun_etat_justifiable"]:
        sorties.append(
            f"AUCUN AUTOMATE A ETATS N'EST JUSTIFIABLE : avec N = {chaine.occam['N']}, "
            f"epsilon = {chaine.occam['epsilon']} et delta = {chaine.occam['delta']}, la "
            f"borne d'Occam autorise {chaine.occam['budget_bits']:.0f} bits, moins que "
            f"les {chaine.occam['surcout_bits']} bits qu'il faut deja pour decrire les "
            "seuils. Seule une regle a seuil sans memoire se defend. C'est un resultat, "
            "pas une panne."
        )
    if not references["memoire_justifiee"]:
        sorties.append(
            f"LA MEMOIRE D'ETAT N'EST PAS JUSTIFIEE : l'automate se trompe sur "
            f"{100 * references['automate']:.1f} % des unites, la regle a seuil sans "
            f"memoire sur {100 * references['sans_memoire']:.1f} %. Un automate qui ne "
            "bat pas une regle sans memoire n'apporte rien que sa complexite."
        )
    if chaine.conflits["n_conflicts"]:
        sorties.append(
            f"{chaine.conflits['n_conflicts']} suite(s) identiques portent des "
            f"etiquettes contraires ({100 * chaine.conflits['conflicts_share']:.1f} % des "
            "unites). Aucun automate deterministe ne peut les satisfaire toutes : les "
            "regimes stricts ne sont pas realisables dans leur version structurelle."
        )
    if cadre and cadre.get("identiques"):
        sorties.append(
            "A- et A+ coincident : la fonction est identifiee sans ambiguite sur les "
            "donnees observees. C'est le meilleur resultat possible."
        )
    if garantie == "aucune":
        sorties.append(
            "AUCUNE GARANTIE DE GENERALISATION : `garantie: 'aucune'` desactive le "
            "plafond d'Occam et le certificat par reservation. Le resultat est une "
            "exploration, pas une inference."
        )
    return sorties


__all__ = [
    "MAX_APTA_STATES",
    "MIN_VISITS_PER_STATE",
    "NEGATIF",
    "POSITIF",
    "R6_NON_LIVREE",
    "REGIMES",
    "STRATEGIES",
    "STRICTNESS",
    "APTA",
    "CalculAutomate",
    "Chaine",
    "OperationAutomate",
    "ResultatAutomate",
    "Sample",
    "TraceStep",
    "bits_to_parameters",
    "build_apta",
    "certificat_holdout",
    "chaine_complete",
    "chaine_depuis_calcul",
    "confusion",
    "encoder",
    "detect_conflicts",
    "deterministic_folds",
    "encadrement",
    "learn_trace",
    "majority_error",
    "memoryless_error",
    "select_step",
    "split_holdout",
    "support_violations",
]
