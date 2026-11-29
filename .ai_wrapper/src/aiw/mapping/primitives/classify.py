"""Bornes de classification : **mesurees sur la donnee presente**, jamais restituees.

Interdit n7. Un seuil, un decile, une rupture « naturelle » sont des nombres
qu'un modele produit sans effort et qui ont l'air justes : ils tombent sur des
valeurs rondes, ils separent la carte en zones plausibles, et rien sur la carte
finie ne dit qu'ils n'ont pas ete calcules. D'ou ce module, ou chaque borne sort
d'un calcul sur les valeurs reellement lues.

Partage par l'operation `classifier`, qui produit un champ de classe, et par le
rendu gradue, qui produit des couleurs. Les deux doivent donner **les memes
bornes sur les memes donnees** : une carte dont la legende ne correspond pas au
champ qu'elle pretend representer est le genre d'ecart que personne ne verifie.
"""

from __future__ import annotations

from typing import Any

from ...errors import MappingError

#: Methodes de classification. `manuel` est la seule qui n'ait pas calcule ses
#: bornes, et la seule qui exige de dire d'ou elles viennent.
CLASSIFICATIONS: tuple[str, ...] = (
    "quantiles",
    "jenks",
    "intervalles_egaux",
    "ecarts_types",
    "manuel",
)

#: Au-dela, les bornes de Jenks se calculent sur un echantillon des valeurs
#: distinctes : l'algorithme est quadratique, et une couche nationale le ferait
#: tourner des minutes pour un resultat que l'echantillon donne a la decimale.
JENKS_MAX_VALEURS = 800


def bornes_calculees(valeurs: Any, methode: str, n_classes: int) -> list[float]:
    """Bornes **mesurees sur la donnee presente**, jamais restituees de memoire."""
    import numpy as np

    if methode == "quantiles":
        quantiles = np.linspace(0.0, 1.0, n_classes + 1)
        return [float(b) for b in np.unique(np.quantile(valeurs, quantiles))]

    if methode == "intervalles_egaux":
        bas, haut = float(valeurs.min()), float(valeurs.max())
        if bas == haut:
            raise MappingError(
                "Toutes les valeurs sont identiques : aucun intervalle ne peut les "
                "separer."
            )
        return [float(b) for b in np.linspace(bas, haut, n_classes + 1)]

    if methode == "ecarts_types":
        moyenne, ecart = float(np.mean(valeurs)), float(np.std(valeurs))
        if ecart == 0:
            raise MappingError(
                "L'ecart-type est nul : toutes les valeurs sont identiques, et des "
                "classes en ecarts-types n'auraient aucune largeur."
            )
        moities = n_classes / 2.0
        bornes = [moyenne + (k - moities) * ecart for k in range(n_classes + 1)]
        bornes[0] = min(bornes[0], float(valeurs.min()))
        bornes[-1] = max(bornes[-1], float(valeurs.max()))
        return bornes

    return jenks(valeurs, n_classes)


def jenks(valeurs: Any, n_classes: int) -> list[float]:
    """Ruptures naturelles de Fisher-Jenks, par programmation dynamique.

    L'algorithme est quadratique en nombre de valeurs distinctes : au-dela d'un
    millier, il est joue sur un echantillon regulier des valeurs triees. Le
    resultat differe alors a la decimale pres de l'optimum exact -- et c'est dit
    dans le rapport plutot que tu, parce qu'une borne de classification est un
    nombre que quelqu'un finira par citer.
    """
    import numpy as np

    distinctes = np.unique(valeurs)
    if distinctes.size <= n_classes:
        return [float(b) for b in np.unique(np.append(distinctes, distinctes[-1]))]

    if distinctes.size > JENKS_MAX_VALEURS:
        indices = np.linspace(0, distinctes.size - 1, JENKS_MAX_VALEURS).astype(int)
        distinctes = distinctes[indices]

    n = distinctes.size
    cumul = np.concatenate([[0.0], np.cumsum(distinctes)])
    cumul_carre = np.concatenate([[0.0], np.cumsum(distinctes**2)])

    def variance(debut: int, fin: int) -> float:
        """Somme des ecarts au carre du segment [debut, fin[."""
        compte = fin - debut
        somme = cumul[fin] - cumul[debut]
        return float(cumul_carre[fin] - cumul_carre[debut] - somme * somme / compte)

    cout = np.full((n_classes + 1, n + 1), np.inf)
    coupe = np.zeros((n_classes + 1, n + 1), dtype=int)
    cout[0, 0] = 0.0
    for classe in range(1, n_classes + 1):
        for fin in range(classe, n + 1):
            for debut in range(classe - 1, fin):
                candidat = cout[classe - 1, debut] + variance(debut, fin)
                if candidat < cout[classe, fin]:
                    cout[classe, fin] = candidat
                    coupe[classe, fin] = debut

    bornes = [float(distinctes[-1])]
    fin = n
    for classe in range(n_classes, 0, -1):
        debut = int(coupe[classe, fin])
        bornes.append(float(distinctes[debut]) if debut else float(distinctes[0]))
        fin = debut
    return sorted(set(bornes))


__all__ = [
    "CLASSIFICATIONS",
    "JENKS_MAX_VALEURS",
    "bornes_calculees",
    "jenks",
]
