"""L'automate : structure, minimisation, forme canonique, longueurs de description.

Un **automate deterministe de Moore a gardes de seuil** : a un etat et un
symbole correspond **un seul** etat suivant, et la sortie est attachee a l'etat.
C'est cette propriete qui rend le modele lisible, verifiable et reproductible,
et c'est elle qu'il ne faut relacher sous aucun pretexte -- un automate
probabiliste serait plus souple et n'aurait plus rien a garantir.

Le fichier porte aussi la **comptabilite en bits**, qui est le coeur du
raisonnement de l'etape : le nombre d'etats ne se choisit pas en comptant des
parametres mais en comptant des bits, parce que la classe de modeles est
discrete et que la bonne mesure de capacite y est `log2|H|`.

Un point subtil, et facile a manquer : **`L_Sigma` n'est pas facultatif.** Les
seuils sont choisis *sur les donnees*. Ne pas payer leur description
reviendrait a ignorer un choix fait avec l'information meme qu'on pretend
borner -- et cela invaliderait la borne d'Occam. Tout choix guide par les
donnees entre dans `L_model`. C'est ce qui distingue une borne honnete d'une
borne decorative.
"""

from __future__ import annotations

import hashlib
import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from ..errors import AnalysisError

#: Plafond de lisibilite. Au-dela, un diagramme d'etats ne se lit plus, quel que
#: soit ce que les donnees autorisent.
MAX_STATES = 12


def _log2_ceil(valeur: float) -> int:
    """`ceil(log2(x))`, avec 0 bit pour coder un choix unique."""
    if valeur <= 1:
        return 0
    return int(math.ceil(math.log2(valeur)))


@dataclass
class Automaton:
    """Automate de Moore deterministe et **total**.

    `delta[q][a]` est toujours defini : il n'existe pas de transition manquante.
    Un puits absorbant tient lieu de « rien ne correspond », ce qui permet aux
    regimes stricts de garantir quelque chose sur des entrees jamais vues.
    """

    n_states: int
    alphabet_size: int
    delta: list[list[int]]
    outputs: list[int]
    labels: tuple[str, ...] = ()
    #: Indice du puits absorbant, s'il existe.
    sink: int | None = None
    #: Nombre de visites par etat, renseigne apres passage des donnees. C'est
    #: lui que la regle de support R4 examine. Il n'existe pas de compte par
    #: transition : R6 n'est pas livree (`automaton_learn.R6_NON_LIVREE`).
    visits: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        if len(self.delta) != self.n_states:
            raise AnalysisError(
                f"Table de transition incoherente : {len(self.delta)} lignes pour "
                f"{self.n_states} etats."
            )
        for ligne in self.delta:
            if len(ligne) != self.alphabet_size:
                raise AnalysisError(
                    f"Transition incomplete : {len(ligne)} symboles pour un alphabet "
                    f"de {self.alphabet_size}. `delta` doit etre totale."
                )
        if len(self.outputs) != self.n_states:
            raise AnalysisError("Autant de sorties que d'etats sont attendues.")

    # ------------------------------------------------------------------ lecture

    def run(self, symboles: Any) -> list[int]:
        """Suite des etats visites, en partant de `q0 = 0`."""
        etat = 0
        chemin = [etat]
        for symbole in symboles:
            etat = self.delta[etat][int(symbole)]
            chemin.append(etat)
        return chemin

    def final_state(self, symboles: Any) -> int:
        etat = 0
        for symbole in symboles:
            etat = self.delta[etat][int(symbole)]
        return etat

    def predict_sequence(self, symboles: Any) -> int:
        """Sortie lue dans l'etat final -- une etiquette par sequence."""
        return self.outputs[self.final_state(symboles)]

    # ------------------------------------------------------------ minimisation

    def minimise(self) -> Automaton:
        """Fusionne les etats equivalents, par raffinement de partition.

        L'algorithme est celui de Moore : partition initiale par sortie, puis
        raffinement jusqu'au point fixe. Il rend le **meme automate minimal**
        que Hopcroft, en `O(n^2 s)` au lieu de `O(n log n)` -- une difference
        sans objet ici, ou `n <= 12` par construction, et le code se relit.

        Deux automates reconnaissant le meme langage donnent alors le meme
        objet : c'est ce qui rend le hachage du modele significatif.
        """
        partition = {q: self.outputs[q] for q in range(self.n_states)}
        while True:
            signature = {
                q: (partition[q], tuple(partition[self.delta[q][a]] for a in range(self.alphabet_size)))
                for q in range(self.n_states)
            }
            # departage : ordre d'apparition des signatures, lui-meme fixe par
            # l'ordre des etats. Deux executions donnent la meme numerotation.
            blocs: dict[tuple[Any, ...], int] = {}
            nouvelle: dict[int, int] = {}
            for q in range(self.n_states):
                cle = signature[q]
                if cle not in blocs:
                    blocs[cle] = len(blocs)
                nouvelle[q] = blocs[cle]
            if nouvelle == partition:
                break
            partition = nouvelle

        n = len(set(partition.values()))
        delta = [[0] * self.alphabet_size for _ in range(n)]
        outputs = [0] * n
        visits = [0] * n if self.visits else []
        for q in range(self.n_states):
            bloc = partition[q]
            outputs[bloc] = self.outputs[q]
            for a in range(self.alphabet_size):
                delta[bloc][a] = partition[self.delta[q][a]]
            if visits:
                visits[bloc] += self.visits[q]

        return Automaton(
            n_states=n,
            alphabet_size=self.alphabet_size,
            delta=delta,
            outputs=outputs,
            labels=self.labels,
            sink=partition[self.sink] if self.sink is not None else None,
            visits=visits,
        )

    # -------------------------------------------------------- forme canonique

    def canonical(self) -> Automaton:
        """Renumerote les etats par parcours en largeur depuis `q0`.

        Les voisins sont visites dans l'ordre des symboles. Le numero d'un etat
        est son ordre de decouverte : deux executions produisent alors la meme
        numerotation, et donc le meme texte et le meme hachage.
        """
        ordre: list[int] = []
        vus = {0}
        file = deque([0])
        while file:
            q = file.popleft()
            ordre.append(q)
            for a in range(self.alphabet_size):
                cible = self.delta[q][a]
                if cible not in vus:
                    vus.add(cible)
                    file.append(cible)
        # Les etats inatteignables ne figurent pas dans le modele : ils ne
        # peuvent rien decrire, et les coder couterait des bits pour rien.
        rang = {q: i for i, q in enumerate(ordre)}
        n = len(ordre)
        delta = [[rang[self.delta[q][a]] for a in range(self.alphabet_size)] for q in ordre]
        outputs = [self.outputs[q] for q in ordre]
        visits = [self.visits[q] for q in ordre] if self.visits else []
        return Automaton(
            n_states=n,
            alphabet_size=self.alphabet_size,
            delta=delta,
            outputs=outputs,
            labels=self.labels,
            sink=rang.get(self.sink) if self.sink is not None else None,
            visits=visits,
        )

    def canonical_text(self, alphabet: Any = None) -> str:
        """Forme textuelle canonique. C'est elle qui est hachee, et elle se diffe.

        Toujours lisible, toujours comparable d'une execution a l'autre : c'est
        la reference du modele, plus que n'importe quel dessin.
        """
        lignes = [f"# etats: {self.n_states}", f"# symboles: {self.alphabet_size}"]
        for q in range(self.n_states):
            sortie = self.labels[self.outputs[q]] if self.labels else str(self.outputs[q])
            marque = " (puits)" if q == self.sink else ""
            lignes.append(f"{q}: {sortie}{marque}")
        for q in range(self.n_states):
            for a in range(self.alphabet_size):
                garde = alphabet.describe(a) if alphabet is not None else f"symbole {a}"
                lignes.append(f"{q} --{garde}--> {self.delta[q][a]}")
        return "\n".join(lignes) + "\n"

    def model_hash(self, alphabet: Any = None) -> str:
        return hashlib.sha256(self.canonical_text(alphabet).encode("utf-8")).hexdigest()[:16]

    def to_dot(self, alphabet: Any = None) -> str:
        """Graphviz, pour qui en dispose. Le texte canonique reste la reference."""
        lignes = ["digraph automate {", "  rankdir=LR;", '  q0 [shape=point];', "  q0 -> 0;"]
        for q in range(self.n_states):
            sortie = self.labels[self.outputs[q]] if self.labels else str(self.outputs[q])
            forme = "doublecircle" if q != self.sink else "octagon"
            lignes.append(f'  {q} [shape={forme}, label="{q}\\n{sortie}"];')
        for q in range(self.n_states):
            for a in range(self.alphabet_size):
                garde = alphabet.describe(a) if alphabet is not None else f"a{a}"
                lignes.append(f'  {q} -> {self.delta[q][a]} [label="{garde}"];')
        lignes.append("}")
        return "\n".join(lignes) + "\n"

    def to_dict(self) -> dict[str, Any]:
        return {
            "n_states": self.n_states,
            "alphabet_size": self.alphabet_size,
            "delta": [list(ligne) for ligne in self.delta],
            "outputs": list(self.outputs),
            "labels": list(self.labels),
            "sink": self.sink,
            "visits": list(self.visits),
        }


# ------------------------------------------------- comptabilite en bits


def model_length(
    n_states: int, alphabet_size: int, n_classes: int, n_guards: int, n_variables: int,
    cuts_per_variable: int,
) -> dict[str, int]:
    """Longueur de description du modele, terme par terme.

    Le detail est rendu et non seulement le total : le rapport doit pouvoir
    montrer d'ou viennent les bits, faute de quoi le plafond d'etats ressemble a
    un verdict sans motif.
    """
    l_delta = n_states * alphabet_size * _log2_ceil(n_states + 1)
    l_lambda = n_states * _log2_ceil(n_classes)
    l_sigma = n_guards * (
        _log2_ceil(max(n_variables, 1)) + _log2_ceil(max(cuts_per_variable, 1)) + 1
    )
    l_meta = 2 * _log2_ceil(n_states + 1) + 2 * _log2_ceil(alphabet_size + 1)
    return {
        "L_delta": l_delta,
        "L_lambda": l_lambda,
        "L_sigma": l_sigma,
        "L_meta": l_meta,
        "L_model": l_delta + l_lambda + l_sigma + l_meta,
    }


def data_length(n: int, erreurs: int, n_classes: int) -> int:
    """Longueur de description des donnees : on code les **erreurs**, pas les donnees.

    Un modele parfait coute alors presque rien a decrire, un modele fautif paie
    exactement ses fautes. C'est ce qui fait de `L_model + L_data` un critere de
    selection sans constante de regularisation a regler.
    """
    if n <= 0:
        return 0
    e = min(max(erreurs, 0), n)
    combinaisons = math.comb(n, e)
    # Le compte des erreurs, puis lesquelles, puis leur valeur corrigee.
    cout_compte = _log2_ceil(n + 1)
    cout_positions = int(math.ceil(math.log2(combinaisons))) if combinaisons > 1 else 0
    cout_valeurs = e * _log2_ceil(max(n_classes - 1, 1))
    return cout_compte + cout_positions + cout_valeurs


def occam_budget(n: int, epsilon: float, delta: float) -> float:
    """Budget de bits autorise par la borne d'Occam.

    Pour une classe finie `H` et `N` observations i.i.d., avec probabilite au
    moins `1 - delta` :

        err_vraie <= err_empirique + sqrt((ln|H| + ln(1/delta)) / (2N))

    Exiger un ecart d'au plus `epsilon` donne, avec `ln|H| = L_model . ln 2` :

        L_model <= (2 N epsilon^2 - ln(1/delta)) / ln 2

    C'est **la** garantie de l'etape : elle interdit formellement le
    surapprentissage, elle se calcule exactement, et elle ne depend d'aucun
    reglage cache -- `epsilon` et `delta` sont des exigences de l'utilisateur.
    """
    if n <= 0 or epsilon <= 0 or not 0 < delta < 1:
        raise AnalysisError(
            "Borne d'Occam : `N > 0`, `epsilon > 0` et `0 < delta < 1` sont exiges."
        )
    return (2.0 * n * epsilon**2 - math.log(1.0 / delta)) / math.log(2.0)


def max_states_for_budget(
    budget_bits: float,
    alphabet_size: int,
    n_classes: int,
    overhead_bits: int,
    plafond: int = MAX_STATES,
) -> int:
    """Plus grand `m` dont la description tient dans le budget.

    `overhead_bits` porte le seul `L_Sigma` -- le cout des seuils, qui ne depend
    pas du nombre d'etats. `L_meta`, lui, en depend : il est donc compte dans le
    cout de chaque `m`, terme pour terme comme dans `model_length`. Le sortir en
    surcout fixe ferait une borne fausse, et dans le sens dangereux : trop
    permissive.

    Renvoie **0** quand meme un seul etat ne tient pas. Ce n'est pas une panne :
    c'est le resultat « aucun automate a etats n'est justifiable, seule une
    regle a seuil sans memoire l'est », et il doit etre presente comme tel.
    """
    disponible = budget_bits - overhead_bits
    if disponible < 0:
        return 0
    for m in range(1, plafond + 1):
        cout = (
            m * alphabet_size * _log2_ceil(m + 1)
            + m * _log2_ceil(n_classes)
            + 2 * _log2_ceil(m + 1)
            + 2 * _log2_ceil(alphabet_size + 1)
        )
        if cout > disponible:
            return m - 1
    return plafond


def holdout_bound(n_holdout: int, delta: float, n_modeles: int = 3) -> float:
    """Demi-largeur du certificat par echantillon reserve.

        err_vraie <= err_holdout + sqrt((ln k + ln(1/delta)) / (2 N))

    Independante de la taille du modele : c'est la garantie la plus utile en
    pratique, et la seconde monnaie du module -- soit on paie en longueur de
    description, soit on paie en donnees mises de cote.
    """
    if n_holdout <= 0 or not 0 < delta < 1:
        raise AnalysisError(
            "Certificat par reservation : `N_holdout > 0` et `0 < delta < 1` sont exiges."
        )
    return math.sqrt(
        (math.log(max(n_modeles, 1)) + math.log(1.0 / delta)) / (2.0 * n_holdout)
    )


def evidence_cap(n_transitions: int, alphabet_size: int, cells_evidence: int) -> int:
    """Plafond par evidence : assez de franchissements par case de la table."""
    if alphabet_size <= 0 or cells_evidence <= 0:
        return MAX_STATES
    return max(0, n_transitions // (cells_evidence * alphabet_size))


__all__ = [
    "MAX_STATES",
    "Automaton",
    "data_length",
    "evidence_cap",
    "holdout_bound",
    "max_states_for_budget",
    "model_length",
    "occam_budget",
]
