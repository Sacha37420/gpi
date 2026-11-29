"""Palettes du depot : une liste fermee, et les raisons de chaque choix.

Partage par les figures d'analyse et par les cartes. Une couleur n'est pas un
ornement : sur une carte choroplethe, c'est **la** variable que le lecteur lit,
et une rampe mal choisie fabrique des groupes qui n'existent pas dans la donnee.

Trois familles, et elles ne sont pas interchangeables :

* **categorielle** -- des classes sans ordre (un type d'occupation du sol, une
  commune). Les teintes doivent se distinguer sans se hierarchiser : aucune ne
  doit paraitre « plus grande » qu'une autre.
* **sequentielle** -- une grandeur ordonnee qui va du peu au beaucoup (une
  population, une altitude). La **luminosite** varie de facon monotone, ce qui
  la rend lisible en noir et blanc comme en vision dichromate.
* **divergente** -- une grandeur ordonnee autour d'un **point pivot qui a un
  sens** (un ecart a la moyenne, un solde, une anomalie de temperature). A
  n'employer que quand ce pivot existe : une divergente posee sur une grandeur
  purement croissante invente une rupture au milieu de l'echelle.

La palette categorielle est celle d'Okabe et Ito, concue pour rester lisible en
deuteranopie et en protanopie -- les deux formes les plus repandues de vision
dichromate. Le jaune arrive tard : il passe mal sur fond clair.

Les rampes sequentielles et divergentes de ce fichier sont **propres au depot**.
Elles ne pretendent reproduire aucun jeu publie : leur luminosite a ete ordonnee
pour ce seul usage, et les nommer d'apres un schema connu laisserait croire a une
equivalence qui n'a pas ete verifiee.
"""

from __future__ import annotations

#: Palette categorielle accessible (Okabe-Ito). Une serie garde sa couleur d'un
#: graphique a l'autre du meme document, et d'une carte a l'autre de la meme
#: execution.
OKABE_ITO: tuple[str, ...] = (
    "#0072B2",  # bleu
    "#E69F00",  # orange
    "#009E73",  # vert
    "#D55E00",  # vermillon
    "#CC79A7",  # mauve
    "#56B4E9",  # bleu ciel
    "#7F7F7F",  # gris
    "#F0E442",  # jaune
)

#: Rampes sequentielles : luminosite monotone, du clair au fonce. C'est cette
#: monotonie qui fait qu'une carte imprimee en niveaux de gris reste juste.
SEQUENTIELLES: dict[str, tuple[str, ...]] = {
    "bleu": ("#EFF6FB", "#C8DFF0", "#94C2E1", "#589FCD", "#2A78B0", "#0F4C81"),
    "vert": ("#EFF7F1", "#C9E5D2", "#95CEAB", "#5BB081", "#2E8B5C", "#12603B"),
    "chaud": ("#FEF3E2", "#FBDCB0", "#F5BC74", "#E89440", "#CE6C1B", "#9C4508"),
    "gris": ("#F5F5F5", "#DCDCDC", "#BDBDBD", "#949494", "#666666", "#3B3B3B"),
}

#: Rampes divergentes : deux teintes opposees, un milieu neutre et clair. Le
#: milieu doit tomber sur le pivot, sinon la carte affirme une symetrie fausse.
DIVERGENTES: dict[str, tuple[str, ...]] = {
    "rouge_bleu": ("#B2182B", "#EF8A62", "#F7F7F7", "#67A9CF", "#2166AC"),
    "brun_vert": ("#8C510A", "#D8B365", "#F5F5F5", "#5AB4AC", "#01665E"),
}

#: Le catalogue ferme, tel que les outils l'annoncent. Ce qui n'y figure pas
#: n'existe pas : une palette libre ferait entrer un choix de rendu que personne
#: n'a relu, et le rendu est ce que le lecteur croit voir.
PALETTES: dict[str, dict[str, tuple[str, ...]]] = {
    "categorielle": {"okabe_ito": OKABE_ITO},
    "sequentielle": dict(SEQUENTIELLES),
    "divergente": dict(DIVERGENTES),
}

#: Fond transparent : la page porte sa propre couleur, la figure la suit.
TRANSPARENT = "rgba(0,0,0,0)"

#: Ce que porte une entite sans valeur. **Jamais une couleur de la rampe** : un
#: trou de donnee affiche comme une valeur basse est un mensonge, et c'est le
#: plus facile a commettre. Le gris ne fait partie d'aucune rampe de ce fichier,
#: et il est nomme en legende plutot que laisse a l'interpretation.
#:
#: Un pixel sans valeur, lui, n'est pas gris mais **transparent** : sur une
#: grille il n'y a rien a montrer, et le fond doit se voir a travers.
COULEUR_SANS_DONNEE_LEGENDE = "#E0E0E0"


def categorielle(index: int, nom: str = "okabe_ito") -> str:
    """Couleur d'une classe, par son rang. Cycle au-dela de la palette."""
    palette = PALETTES["categorielle"][nom]
    return palette[index % len(palette)]


def noms(famille: str) -> list[str]:
    """Palettes reellement disponibles dans une famille, pour un message d'erreur."""
    return sorted(PALETTES.get(famille, {}))


__all__ = [
    "COULEUR_SANS_DONNEE_LEGENDE",
    "DIVERGENTES",
    "OKABE_ITO",
    "PALETTES",
    "SEQUENTIELLES",
    "TRANSPARENT",
    "categorielle",
    "noms",
]
