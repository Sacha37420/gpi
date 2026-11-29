"""Points de coupure et alphabet : la couche qui transforme des reels en symboles.

Un automate consomme des symboles, pas des reels. Cette couche fait la
conversion, et **la facon dont elle la fait decide de tout ce qui suit** : un
seuil mal place rend la meilleure fusion d'etats inutile.

Deux principes la gouvernent :

* **on ne cherche que la ou l'optimum peut se trouver.** Fayyad et Irani (1992)
  ont montre que l'optimum d'un critere entropique se situe necessairement parmi
  les *points-frontieres* -- les milieux entre deux valeurs consecutives entre
  lesquelles l'etiquette change. Les enumerer tous coute lineaire ; enumerer
  tous les milieux couterait quadratique pour un resultat identique ;
* **le critere d'arret n'a aucun parametre libre.** La discretisation MDLP
  (Fayyad et Irani, 1993) s'arrete quand decrire la coupure coute plus de bits
  qu'elle n'en fait gagner. C'est precisement pour cette absence de reglage
  qu'elle est retenue : un seuil choisi par un parametre arbitraire ne se
  defend pas dans un rapport.

**Tout est deterministe.** Chaque choix a sa regle de departage, ecrite dans le
code a cote de la comparaison qu'elle tranche. Une regle de departage non
ecrite est un defaut, pas un detail.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from ..errors import AnalysisError

#: Nombre maximal de coupures conservees par variable.
MAX_CUTS_PER_VARIABLE = 4

#: Taille maximale de l'alphabet. Au-dela, la table de transition explose et
#: le budget de bits de la section 4 n'autorise plus aucun etat.
MAX_ALPHABET_SIZE = 8


@dataclass(frozen=True)
class Cut:
    """Une coupure candidate, avec ce qui a justifie de la retenir."""

    variable: int
    threshold: float
    gain: float
    depth: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "variable": self.variable,
            "threshold": round(self.threshold, 10),
            "gain": round(self.gain, 8),
            "depth": self.depth,
        }


@dataclass(frozen=True)
class Alphabet:
    """La correspondance reels -> symboles, et son inverse lisible.

    Une ou deux variables, chacune decoupee par ses seuils. Le numero du symbole
    est l'index lexicographique du couple d'intervalles : c'est ce numerotage qui
    fixe l'ordre canonique de tout le reste, y compris de la renumerotation des
    etats et du hachage du modele.
    """

    variables: tuple[int, ...]
    cuts: tuple[tuple[float, ...], ...]
    names: tuple[str, ...]
    mutual_information: float = 0.0

    @property
    def size(self) -> int:
        taille = 1
        for seuils in self.cuts:
            taille *= len(seuils) + 1
        return taille

    def symbol(self, ligne: Any) -> int:
        """Numero du symbole d'une observation, en ordre lexicographique."""
        numero = 0
        for position, variable in enumerate(self.variables):
            intervalle = 0
            for seuil in self.cuts[position]:
                if float(ligne[variable]) >= seuil:
                    intervalle += 1
            numero = numero * (len(self.cuts[position]) + 1) + intervalle
        return numero

    def encode(self, matrice: Any) -> Any:
        """Convertit une matrice d'observations en suite de symboles."""
        import numpy as np

        donnees = np.asarray(matrice, dtype="float64")
        symboles = np.zeros(donnees.shape[0], dtype="int64")
        for position, variable in enumerate(self.variables):
            seuils = np.asarray(self.cuts[position], dtype="float64")
            intervalle = np.searchsorted(seuils, donnees[:, variable], side="right")
            symboles = symboles * (seuils.size + 1) + intervalle
        return symboles

    def describe(self, symbole: int) -> str:
        """Description lisible d'un symbole : « x2 < 3.4 et x5 >= 1.0 »."""
        morceaux: list[str] = []
        restant = symbole
        for position in reversed(range(len(self.variables))):
            base = len(self.cuts[position]) + 1
            intervalle = restant % base
            restant //= base
            morceaux.append(_intervalle_texte(self.names[position], self.cuts[position], intervalle))
        return " et ".join(reversed(morceaux))

    def to_dict(self) -> dict[str, Any]:
        return {
            "variables": list(self.variables),
            "names": list(self.names),
            "cuts": [list(c) for c in self.cuts],
            "size": self.size,
            "mutual_information": round(self.mutual_information, 8),
            "symbols": [self.describe(s) for s in range(self.size)],
        }


def _intervalle_texte(nom: str, seuils: tuple[float, ...], intervalle: int) -> str:
    if not seuils:
        return f"{nom} (indifferent)"
    if intervalle == 0:
        return f"{nom} < {seuils[0]:.6g}"
    if intervalle == len(seuils):
        return f"{nom} >= {seuils[-1]:.6g}"
    return f"{seuils[intervalle - 1]:.6g} <= {nom} < {seuils[intervalle]:.6g}"


# ------------------------------------------------------------------- entropie


def entropy(etiquettes: Any) -> float:
    """Entropie de Shannon en bits."""
    import numpy as np

    valeurs = np.asarray(etiquettes)
    if valeurs.size == 0:
        return 0.0
    _, comptes = np.unique(valeurs, return_counts=True)
    parts = comptes / valeurs.size
    return float(-np.sum(parts * np.log2(parts)))


def information_gain(etiquettes: Any, masque_gauche: Any) -> float:
    """Gain d'information d'une coupure binaire."""
    import numpy as np

    valeurs = np.asarray(etiquettes)
    gauche = valeurs[masque_gauche]
    droite = valeurs[~masque_gauche]
    if gauche.size == 0 or droite.size == 0:
        return 0.0
    total = float(valeurs.size)
    return float(
        entropy(valeurs)
        - (gauche.size / total) * entropy(gauche)
        - (droite.size / total) * entropy(droite)
    )


def boundary_points(valeurs: Any, etiquettes: Any) -> list[float]:
    """Points-frontieres au sens de Fayyad et Irani.

    Milieu entre deux valeurs consecutives distinctes, retenu seulement si
    l'etiquette y change. L'optimum d'un critere entropique s'y trouve
    necessairement : chercher ailleurs coute plus cher pour le meme resultat.
    """
    import numpy as np

    x = np.asarray(valeurs, dtype="float64")
    y = np.asarray(etiquettes)
    ordre = np.argsort(x, kind="stable")
    x, y = x[ordre], y[ordre]

    distinctes = np.unique(x)
    if distinctes.size < 2:
        return []

    frontieres: list[float] = []
    for gauche, droite in zip(distinctes[:-1], distinctes[1:], strict=True):
        classes_gauche = set(y[x == gauche].tolist())
        classes_droite = set(y[x == droite].tolist())
        # Frontiere sauf si les deux groupes sont purs et de meme classe.
        if len(classes_gauche) == 1 and classes_gauche == classes_droite:
            continue
        frontieres.append(float((gauche + droite) / 2.0))
    return frontieres


# ------------------------------------------------------------------- MDLP


def _mdlp_accepte(etiquettes: Any, masque_gauche: Any, gain: float) -> bool:
    """Critere d'arret MDL de Fayyad et Irani (1993).

    La coupure n'est acceptee que si son gain depasse le cout de sa description.
    Aucun parametre libre : c'est ce qui rend le resultat defendable dans un
    rapport, la ou un seuil arbitraire ne le serait pas.
    """
    import numpy as np

    y = np.asarray(etiquettes)
    n = y.size
    if n < 2:
        return False
    gauche, droite = y[masque_gauche], y[~masque_gauche]
    k = np.unique(y).size
    k1 = np.unique(gauche).size
    k2 = np.unique(droite).size

    delta = math.log2(3**k - 2) - (
        k * entropy(y) - k1 * entropy(gauche) - k2 * entropy(droite)
    )
    seuil = (math.log2(n - 1) + delta) / n
    return gain > seuil


def mdlp_cuts(
    valeurs: Any,
    etiquettes: Any,
    variable: int,
    *,
    max_cuts: int = MAX_CUTS_PER_VARIABLE,
) -> list[Cut]:
    """Discretisation MDLP recursive d'une variable.

    Coupe au point de gain maximal, s'arrete quand le critere MDL ne justifie
    plus la coupure, puis plafonne a `max_cuts` en gardant les gains les plus
    forts.

    Departage : gain decroissant, puis seuil croissant.
    """
    import numpy as np

    x = np.asarray(valeurs, dtype="float64")
    y = np.asarray(etiquettes)
    trouvees: list[Cut] = []

    def couper(indices: Any, profondeur: int) -> None:
        if indices.size < 2 or profondeur > 8:
            return
        sous_x, sous_y = x[indices], y[indices]
        candidats = boundary_points(sous_x, sous_y)
        if not candidats:
            return

        meilleur: tuple[float, float] | None = None
        for seuil in candidats:
            gain = information_gain(sous_y, sous_x < seuil)
            # departage : gain decroissant, puis seuil croissant.
            if meilleur is None or gain > meilleur[0]:
                meilleur = (gain, seuil)
        if meilleur is None:
            return

        gain, seuil = meilleur
        masque = sous_x < seuil
        if not _mdlp_accepte(sous_y, masque, gain):
            return
        trouvees.append(Cut(variable=variable, threshold=seuil, gain=gain, depth=profondeur))
        couper(indices[masque], profondeur + 1)
        couper(indices[~masque], profondeur + 1)

    couper(np.arange(x.size), 0)
    # departage : gain decroissant, puis seuil croissant, puis profondeur.
    trouvees.sort(key=lambda c: (-c.gain, c.threshold, c.depth))
    retenues = trouvees[:max_cuts]
    return sorted(retenues, key=lambda c: c.threshold)


def all_cuts(
    matrice: Any,
    etiquettes: Any,
    noms: list[str],
    *,
    max_cuts: int = MAX_CUTS_PER_VARIABLE,
) -> dict[int, list[Cut]]:
    """Coupures retenues pour chaque variable, dans l'ordre des colonnes."""
    import numpy as np

    donnees = np.asarray(matrice, dtype="float64")
    resultat: dict[int, list[Cut]] = {}
    for variable in range(donnees.shape[1]):
        coupures = mdlp_cuts(
            donnees[:, variable], etiquettes, variable, max_cuts=max_cuts
        )
        if coupures:
            resultat[variable] = coupures
    del noms
    return resultat


# ------------------------------------------------------------------ alphabet


def mutual_information(symboles: Any, etiquettes: Any) -> float:
    """Information mutuelle, en bits, entre un symbole et l'etiquette."""
    import numpy as np

    s = np.asarray(symboles)
    y = np.asarray(etiquettes)
    if s.size == 0:
        return 0.0
    return float(entropy(y) - _entropie_conditionnelle(s, y, np))


def _entropie_conditionnelle(symboles: Any, etiquettes: Any, np: Any) -> float:
    total = float(symboles.size)
    accumulateur = 0.0
    for valeur in np.unique(symboles):
        dedans = symboles == valeur
        accumulateur += (dedans.sum() / total) * entropy(etiquettes[dedans])
    return accumulateur


def build_alphabet(
    matrice: Any,
    etiquettes: Any,
    coupures: dict[int, list[Cut]],
    noms: list[str],
    *,
    max_size: int = MAX_ALPHABET_SIZE,
) -> tuple[Alphabet, list[dict[str, Any]]]:
    """Choisit la combinaison d'au plus deux variables la plus informative.

    Renvoie l'alphabet retenu **et le tableau complet des candidates** : le
    choix doit etre verifiable par un lecteur du rapport, pas seulement annonce.

    Departage : information mutuelle decroissante, puis alphabet le plus petit,
    puis indices de colonnes croissants, puis seuils croissants.
    """
    import itertools

    import numpy as np

    if not coupures:
        raise AnalysisError(
            "Aucune coupure n'a survecu au critere MDL : prise seule, aucune variable "
            "ne separe les classes de facon defendable.",
            hint="Deux cas possibles. Soit le jeu ne porte aucune structure a seuil, et "
            "c'est un resultat. Soit la structure est purement interactive -- un OU "
            "exclusif, par exemple -- auquel cas chaque variable prise seule est sans "
            "information et la discretisation univariee ne peut rien voir : construis "
            "alors une colonne derivee (produit, difference) a la preparation.",
        )

    donnees = np.asarray(matrice, dtype="float64")
    candidates: list[dict[str, Any]] = []
    variables = sorted(coupures)

    combinaisons: list[tuple[int, ...]] = [(v,) for v in variables]
    combinaisons += list(itertools.combinations(variables, 2))

    meilleur: Alphabet | None = None
    meilleur_cle: tuple[Any, ...] | None = None
    for combinaison in combinaisons:
        seuils = tuple(tuple(c.threshold for c in coupures[v]) for v in combinaison)
        taille = 1
        for jeu in seuils:
            taille *= len(jeu) + 1
        if taille > max_size:
            candidates.append(
                {
                    "variables": [noms[v] for v in combinaison],
                    "size": taille,
                    "mutual_information": None,
                    "retenue": False,
                    "raison": f"alphabet de {taille} symboles, au-dela de {max_size}",
                }
            )
            continue

        alphabet = Alphabet(
            variables=combinaison,
            cuts=seuils,
            names=tuple(noms[v] for v in combinaison),
        )
        info = mutual_information(alphabet.encode(donnees), etiquettes)
        candidates.append(
            {
                "variables": [noms[v] for v in combinaison],
                "size": taille,
                "mutual_information": round(info, 8),
                "retenue": False,
                "raison": "",
            }
        )
        # departage : information decroissante, alphabet croissant, indices croissants.
        cle = (-info, taille, combinaison)
        if meilleur_cle is None or cle < meilleur_cle:
            meilleur_cle = cle
            meilleur = Alphabet(
                variables=combinaison,
                cuts=seuils,
                names=alphabet.names,
                mutual_information=info,
            )

    if meilleur is None:
        raise AnalysisError(
            f"Aucune combinaison de variables ne tient dans un alphabet de {max_size} "
            "symboles.",
            hint="Baisse `max_cuts_per_variable`, ou releve `max_alphabet_size` en "
            "sachant que la table de transition croit avec lui.",
        )

    candidates.sort(key=lambda c: (-(c["mutual_information"] or -1.0), c["size"]))
    for ligne in candidates:
        if ligne["variables"] == [noms[v] for v in meilleur.variables]:
            ligne["retenue"] = True
            break
    return meilleur, candidates


@dataclass(frozen=True)
class StaticEncoding:
    """Mode statique : chaque **variable** fournit un symbole, dans un ordre fixe.

    L'automate lit alors `(x_pi(1), ..., x_pi(d))` et devient un programme de
    branchement ordonne a seuils -- un arbre de decision oblivious reduit en
    graphe par fusion des sous-fonctions identiques.

    C'est legitime et utile, mais il faut le dire : **si aucune fusion n'est
    possible, le resultat est un arbre et la structure d'automate n'apporte
    rien.** Le rapport doit l'ecrire dans ce cas.
    """

    order: tuple[int, ...]
    cuts: tuple[tuple[float, ...], ...]
    names: tuple[str, ...]

    @property
    def size(self) -> int:
        """Un symbole par intervalle, l'alphabet couvrant la variable la plus decoupee."""
        return max((len(seuils) + 1 for seuils in self.cuts), default=1)

    def encode_row(self, ligne: Any) -> tuple[int, ...]:
        mot = []
        for position, variable in enumerate(self.order):
            intervalle = 0
            for seuil in self.cuts[position]:
                if float(ligne[variable]) >= seuil:
                    intervalle += 1
            mot.append(intervalle)
        return tuple(mot)

    def describe_position(self, position: int, symbole: int) -> str:
        return _intervalle_texte(self.names[position], self.cuts[position], symbole)

    def describe(self, symbole: int) -> str:
        """Ce que signifie un indice d'intervalle, a chaque profondeur.

        En mode statique, l'automate est *oblivious* : le symbole lu au niveau
        `d` porte sur la variable `order[d]`. Un meme indice ne designe donc pas
        la meme condition partout, contrairement au mode sequentiel ou un
        symbole a un sens unique. Les rendre toutes est la seule description
        honnete -- en donner une seule laisserait croire a un sens global qui
        n'existe pas.
        """
        morceaux = [
            self.describe_position(position, min(symbole, len(self.cuts[position])))
            for position in range(len(self.order))
        ]
        return f"intervalle {symbole} [{' | '.join(morceaux)}]"

    def to_dict(self) -> dict[str, Any]:
        return {
            "order": list(self.order),
            "names": list(self.names),
            "cuts": [list(c) for c in self.cuts],
            "size": self.size,
        }


def build_static_encoding(
    coupures: dict[int, list[Cut]], noms: list[str]
) -> StaticEncoding:
    """Ordre des variables par gain decroissant.

    Departage : gain total decroissant, puis indice de colonne croissant. C'est
    cet ordre qui fixe la forme du diagramme, donc le nombre d'etats : le
    changer changerait le modele, et il ne doit rien devoir au hasard.
    """
    if not coupures:
        raise AnalysisError(
            "Aucune coupure n'a survecu au critere MDL : le mode statique n'a rien a "
            "lire, aucune variable ne separant les classes prise seule.",
            hint="Soit le jeu ne porte aucune structure a seuil, et c'est un resultat. "
            "Soit la structure est purement interactive -- un OU exclusif -- et la "
            "discretisation univariee ne peut rien voir : construis alors une colonne "
            "derivee a la preparation.",
        )
    # departage : gain total decroissant, puis indice de colonne croissant.
    ordre = sorted(
        coupures, key=lambda v: (-sum(c.gain for c in coupures[v]), v)
    )
    return StaticEncoding(
        order=tuple(ordre),
        cuts=tuple(tuple(c.threshold for c in coupures[v]) for v in ordre),
        names=tuple(noms[v] for v in ordre),
    )


__all__ = [
    "MAX_ALPHABET_SIZE",
    "MAX_CUTS_PER_VARIABLE",
    "Alphabet",
    "Cut",
    "StaticEncoding",
    "all_cuts",
    "boundary_points",
    "build_alphabet",
    "build_static_encoding",
    "entropy",
    "information_gain",
    "mdlp_cuts",
    "mutual_information",
]
