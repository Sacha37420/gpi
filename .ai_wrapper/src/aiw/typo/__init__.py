"""Metrique du texte : savoir si un texte tient dans un cadre, et le dire.

python-pptx ne mesure rien -- ni la largeur d'une chaine, ni la hauteur d'un
paragraphe, ni le nombre de lignes qu'un cadre accepte. Un agent qui ecrit huit
puces de 120 signes dans un corps de trois pouces produit un fichier
parfaitement valide, que la passerelle enregistre sans un mot, et dont la moitie
du texte est hors cadre a l'ecran. C'est le defaut le plus frequent d'un
diaporama fait par un modele, et **aucun outil ne le signale**.

Ce paquet est la reponse, et il tient en trois idees :

1. **on mesure avec ce qu'on a, et on dit avec quoi** -- c'est `regimes.py` ;
2. **une largeur inconnue n'est pas une largeur de zero** -- un caractere absent
   de la police se signale, une geometrie non resolvable rend `indisponible`, et
   aucun nombre plausible n'est fabrique pour combler un trou ;
3. **la limite se dit avant l'ecriture**, pas apres le refus. Un outil qui decrit
   une mise en page rend le budget de chaque emplacement, pour que l'agent ecrive
   la bonne longueur du premier coup au lieu d'ecrire, d'etre refuse, et de
   raccourcir au juge.

**Il vit hors de `aiw/graphics/`**, et pour deux raisons distinctes. La premiere
est une regle : ce paquet-la est garde par une introspection qui lui interdit de
calculer, parce que « une figure n'est pas un resultat ». La seconde est un fait
d'usage : une metrique de texte sert PowerPoint, Word **et** le lot PDF -- la
loger dans le module de figures la rendrait introuvable depuis les trois.

**Aucune police n'est jamais telechargee.** Ce n'est pas une consigne : aucune
signature de ce paquet n'accepte une URL, un depot de polices ou des octets de
police. Une charte qui exige Marianne sur un poste qui ne l'a pas l'entend dire,
avec le nom de la famille demandee -- elle ne voit pas son budget calcule en
silence sur une police de remplacement.
"""

from __future__ import annotations

from .regimes import (
    MESURES,
    ORIGINES,
    REGIMES,
    SENS,
    TOLERANCE_EMU,
    Regime,
    refus_ferme,
    regime_pour,
)
from .sfnt import Police, SfntError, collection_offsets

#: Conversions d'unites. L'EMU est l'unite canonique : elle est **entiere**,
#: donc sans derive de flottant, et c'est celle qu'OOXML emploie. Les points et
#: les pouces en derivent par division, et ne se reconvertissent pas en EMU --
#: un aller-retour par le point perdrait jusqu'a 0,005 pt.
EMU_PAR_POUCE = 914_400
EMU_PAR_POINT = 12_700


def emu_en_points(emu: int) -> float:
    return emu / EMU_PAR_POINT


def emu_en_pouces(emu: int) -> float:
    return emu / EMU_PAR_POUCE


def points_en_emu(points: float) -> int:
    return int(round(points * EMU_PAR_POINT))


def pouces_en_emu(pouces: float) -> int:
    return int(round(pouces * EMU_PAR_POUCE))


__all__ = [
    "EMU_PAR_POINT",
    "EMU_PAR_POUCE",
    "MESURES",
    "ORIGINES",
    "REGIMES",
    "SENS",
    "TOLERANCE_EMU",
    "Police",
    "Regime",
    "SfntError",
    "collection_offsets",
    "emu_en_points",
    "emu_en_pouces",
    "points_en_emu",
    "pouces_en_emu",
    "refus_ferme",
    "regime_pour",
]
