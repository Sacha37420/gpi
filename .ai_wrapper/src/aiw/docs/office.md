# Transverse Office — ce qui est possible, ce qui est sain

`office_capabilities`, `office_verify`. Deux outils, aucune écriture.

**`office_capabilities` avant de promettre une figure.** Il rend les formats
insérables, les types de graphique, les jetons de champ — et surtout la liste de
ce qui **n'est pas** pris en charge, avec sa raison. Sans elle, tu essaies, tu
échoues, et tu conclus à une panne là où il s'agit d'un refus délibéré.

**`office_verify` après une suite de modifications**, en particulier après avoir
copié une figure, appliqué un modèle ou défini des styles. Un document OOXML
incohérent ne lève aucune erreur à l'écriture : c'est Word qui, à l'ouverture,
supprime ce qui cloche sans prévenir. L'outil contrôle qu'aucune référence de
relation ne pend, que toute partie référencée existe et porte un type de contenu,
qu'aucun dessin ne partage un identifiant, et que les éléments dont le schéma
impose la place y sont.

**Il voit désormais l'ordre des éléments côté PresentationML**, et c'est un
ajout qui comble un angle mort entier : le contrôle s'en tenait aux parties
`/word/`, de sorte qu'une diapositive dont le fond était posé après l'arbre des
formes rendait **zéro manquement**. Le défaut n'était visible nulle part
ailleurs non plus — python-pptx relit un fond mal placé sans broncher et rend la
bonne couleur. Le seul témoin possible était PowerPoint, qui répare à
l'ouverture, sans message. C'est classé en **erreur**, pas en réserve : une
réserve se lit et s'ignore, or c'est précisément le défaut dont aucun autre
témoin n'existe.

Les manquements sont classés : une **erreur** signifie que le document sera
réparé ou refusé, une **réserve** qu'il s'ouvrira mais que quelque chose n'est pas
propre. « Conforme » ne veut pas dire « valide au sens du schéma XSD » : la
passerelle n'embarque pas les schémas d'ISO 29500, elle vérifie les invariants
qu'aucune bibliothèque ne vérifie et qui, eux, cassent en silence.
