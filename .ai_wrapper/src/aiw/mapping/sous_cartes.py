"""Le vocabulaire de la grille : une emprise, une case.

**Ce module ne découpe plus rien.** C'est `CarteGeree` qui possède une carte,
la découpe si elle est lourde, et décide de ce qui est chargé à chaque pas.
Ne restent ici que les deux types que ce découpage emploie, gardés à part
parce qu'ils sont du vocabulaire partagé : `carte_geree` les écrit, les
opérations les lisent, et aucun des deux n'appartient à l'autre.

**Ce qui a été retiré, et pourquoi c'est un retrait et non une perte.** Ce
module portait une autre stratégie de découpage — `grille_de_tuiles`,
`entites_dans_tuile`, `tuiles_necessaires`, `reassembler` — qui **dupliquait**
une entité entière dans chaque tuile qu'elle touche, puis dédoublonnait au
réassemblage. Elle était correcte et testée, et elle n'a jamais eu d'appelant :
`CarteGeree` **coupe** au lieu de dupliquer, parce que c'est la seule des deux
qui borne réellement la mémoire — dupliquer une entité dans chaque tuile fait
grossir le total au lieu de le plafonner, et une entité qui traverse dix
tuiles y tient dix fois.

Garder deux stratégies contraires, dont une seule en service, ne coûte pas
qu'un fichier : six mois plus tard, plus rien ne dit laquelle fait foi. Ce qui
manquait à la seconde — l'identifiant posé avant la coupe, la table
d'attributs, la refusion — vit dans `attributs.py` et `carte_geree.py`.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Une emprise rectangulaire : `(xmin, ymin, xmax, ymax)`, dans le CRS de
#: travail du chantier. Jamais une saisie d'agent — elle se calcule sur des
#: tuiles ou se lit sur des géométries.
Bbox = tuple[float, float, float, float]


@dataclass(frozen=True)
class Tuile:
    """Une case de la grille de découpe, et sa place dans cette grille.

    `colonne` et `ligne` ne sont pas décoratifs : ce sont eux qui donnent le
    voisinage — donc ce qu'il faut charger pour reconstituer une entité coupée
    — et l'ordre serpentin du parcours. Une tuile réduite à sa `bbox`
    obligerait à redéduire l'adjacence par comparaison de coordonnées, sur des
    flottants, à chaque pas.

    Gelée : une tuile écrite sur disque et la tuile en mémoire qui la décrit
    doivent rester la même chose, et un champ modifiable rendrait le fichier
    et son descripteur silencieusement divergents.
    """

    colonne: int
    ligne: int
    bbox: Bbox

    def elargie(self, marge: float) -> Bbox:
        """La bbox de la tuile, élargie d'une marge — jamais négative.

        Le rayon de recherche d'une jointure au plus proche, typiquement : une
        marge négative rétrécirait la zone de recherche au lieu de l'étendre,
        et rendrait un « aucun voisin » qui ne dirait rien du terrain.
        """
        xmin, ymin, xmax, ymax = self.bbox
        m = max(marge, 0.0)
        return (xmin - m, ymin - m, xmax + m, ymax + m)


__all__ = ["Bbox", "Tuile"]
