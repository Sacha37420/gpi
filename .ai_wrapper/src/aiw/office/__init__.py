"""Socle OOXML partage par les controleurs Word, PowerPoint et Excel.

Ce paquet existe pour une raison precise : **python-docx et python-pptx ne
couvrent pas ce que la passerelle doit savoir faire**. Elles lisent et ecrivent
du texte, un tableau, une image en ligne -- et s'arretent la. Ni theme, ni
numerotations, ni en-tetes utiles, ni inventaire de figures, ni graphique dans
un document Word, ni modele capture depuis un document existant.

La regle qu'on s'impose ici : **descendre au niveau des parties uniquement quand
la bibliotheque de haut niveau ne sait pas faire**, et jamais pour refaire ce
qu'elle fait deja. Un `w:p` insere reste insere par python-docx ; c'est le
graphe de parties, le catalogue de types et les relations qui passent par
`OoxmlPackage`.

Et une seconde, qui decoule de la premiere : **copier plutot que fabriquer**.
Les constructions modernes d'Office -- SmartArt, modele 3D, SVG, graphique --
tiennent dans plusieurs parties liees par des URI d'extension dont la valeur
depend de la version d'Office qui les a ecrits. Les reconstituer de memoire
produit un document que Word ouvre « en reparant », c'est-a-dire en supprimant
la figure sans le dire. Ce paquet sait donc les *deplacer* depuis un document
reel, et refuse d'en inventer.
"""

from __future__ import annotations

from .ns import EMU_PER_CM, EMU_PER_INCH, IMAGE_SUFFIXES, NS, WRITABLE_MEDIA_CONTENT_TYPES, qn
from .package import MAX_PACKAGE_BYTES, OoxmlPackage, Relationship

__all__ = [
    "EMU_PER_CM",
    "EMU_PER_INCH",
    "IMAGE_SUFFIXES",
    "MAX_PACKAGE_BYTES",
    "WRITABLE_MEDIA_CONTENT_TYPES",
    "NS",
    "OoxmlPackage",
    "Relationship",
    "qn",
]
