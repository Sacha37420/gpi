"""Le rapport de contraste entre deux couleurs : un calcul exact, sans dependance.

Aucun moteur de rendu n'est necessaire -- c'est de l'arithmetique sur trois
canaux. La formule vient de WCAG 2.2, et elle est recopiee ici avec ses
constantes plutot que paraphrasee, parce qu'une formule approchee rendrait des
nombres credibles et faux.

**Le seuil applique et son statut.** La regle retenue pour ce depot est le
**refus** sous le seuil, et non l'avertissement. Mais le seuil lui-meme merite
d'etre lu pour ce qu'il est :

- WCAG 2.2 exige **4,5:1** pour du texte courant et **3:1** au-dela de 18 points
  (ou 14 points gras). Presque tout le texte d'un diaporama est au-dela de 18
  points : la norme, appliquee a la lettre, demanderait donc **3:1** ;
- le seuil retenu ici est **4,5:1**, plus strict que ce que la norme impose pour
  cette taille de texte. Le motif est que la projection degrade le contraste --
  lumiere ambiante, video-projecteur, distance -- et que le W3C, pour du materiel
  projete, renvoie explicitement au critere **renforce** (7:1) plutot qu'au
  minimum ;
- **ce choix n'est donc pas sourcé a une norme.** C'est une position plus severe
  que la loi, prise pour un usage particulier. La reserve ne disparait pas parce
  que la decision va dans le sens de la prudence, et `office_capabilities` la
  declare telle quelle.

**LA BORNE, ET ELLE EST AUSSI IMPORTANTE QUE LA REGLE.** Le refus porte sur ce
que **le module ecrit lui-meme**. Ce qui vient d'un theme ou d'un modele que
nous n'avons pas choisi est rendu **en constat**, jamais en refus.

Sans cette borne, la regle se retournerait contre le depot : le theme Office par
defaut -- celui que `pptx_create` produit -- donne **4,03:1** en blanc sur
`accent1`, donc sous le seuil. Une passerelle qui refuserait ce deck refuserait
sa propre creation, et l'utilisateur ne pourrait rien produire sans modele. Le
constat, lui, reste utile : il dit ce qui cloche sans interdire de travailler.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

#: Seuils WCAG 2.2, criteres 1.4.3 (minimum) et 1.4.6 (renforce).
#: `GRAND_TEXTE` s'applique a partir de 18 points, ou 14 points en gras.
CONTRASTE_AA = 4.5
CONTRASTE_AA_GRAND_TEXTE = 3.0
CONTRASTE_AAA = 7.0

#: Taille a partir de laquelle WCAG parle de « grande echelle ».
GRAND_TEXTE_POINTS = 18.0
GRAND_TEXTE_GRAS_POINTS = 14.0

#: Seuil retenu par ce depot pour ce qu'il ecrit lui-meme. Plus strict que la
#: norme pour cette taille de texte (qui demanderait 3:1) -- voir le docstring
#: du module : ce n'est pas un chiffre sourcé, c'est une position.
SEUIL_APPLIQUE = CONTRASTE_AA


def _canal(valeur: int) -> float:
    """Linearisation sRGB d'un canal, formule WCAG.

    Le seuil de 0,04045 a remplace 0,03928 en mai 2021 ; c'est le courant.
    """
    proportion = valeur / 255
    if proportion <= 0.04045:
        return proportion / 12.92
    return ((proportion + 0.055) / 1.055) ** 2.4


def depuis_hexadecimal(couleur: str) -> tuple[int, int, int] | None:
    """`#RRGGBB` ou `RRGGBB` vers trois canaux, ou `None` si illisible.

    `None` plutot qu'une couleur de repli : une couleur qu'on n'a pas su lire ne
    se remplace pas par du noir, sans quoi le rapport rendu serait faux dans le
    sens rassurant.
    """
    texte = str(couleur or "").strip().lstrip("#")
    if len(texte) != 6:
        return None
    try:
        return tuple(int(texte[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return None


def luminance_relative(couleur: str) -> float | None:
    """Luminance relative WCAG, ou `None` si la couleur n'est pas lisible."""
    canaux = depuis_hexadecimal(couleur)
    if canaux is None:
        return None
    rouge, vert, bleu = (_canal(c) for c in canaux)
    return 0.2126 * rouge + 0.7152 * vert + 0.0722 * bleu


def rapport_de_contraste(premiere: str, seconde: str) -> float | None:
    """`(L1 + 0,05) / (L2 + 0,05)`, la plus claire au numerateur.

    Rend `None` si l'une des deux couleurs n'est pas resolvable -- une couleur de
    theme avec nuance, un degrade, un fond en image. **Ne jamais rendre un nombre
    dans ce cas** : un rapport calcule sur une couleur devinee est precisement le
    genre de chiffre rassurant qui fait passer un defaut.
    """
    a = luminance_relative(premiere)
    b = luminance_relative(seconde)
    if a is None or b is None:
        return None
    claire, sombre = max(a, b), min(a, b)
    return (claire + 0.05) / (sombre + 0.05)


def affiche(rapport: float) -> float:
    """Un rapport a deux decimales, **tronque** et jamais arrondi.

    4,4995 arrondi s'affiche « 4,50 » a cote d'un seuil de 4,5 qu'il ne passe
    pas : le message se contredit. Tronquer l'affiche « 4,49 » -- l'arrondi dans
    le sens sur, comme la comparaison elle-meme.
    """
    return math.floor(rapport * 100) / 100


def seuil_pour(taille_points: float, *, gras: bool = False) -> float:
    """Le seuil **de la norme** pour cette taille, qui n'est pas celui applique."""
    plancher = GRAND_TEXTE_GRAS_POINTS if gras else GRAND_TEXTE_POINTS
    return CONTRASTE_AA_GRAND_TEXTE if taille_points >= plancher else CONTRASTE_AA


@dataclass(frozen=True)
class Verdict:
    """Ce que vaut un couple de couleurs, et ce qu'on a le droit d'en faire."""

    rapport: float | None
    seuil: float
    #: "conforme" | "insuffisant" | "non_calculable"
    etat: str
    #: True quand le module ecrit lui-meme les couleurs : le refus s'applique.
    #: False quand elles viennent d'un theme ou d'un modele : constat seulement.
    refusable: bool
    message: str

    @property
    def refuse(self) -> bool:
        return self.refusable and self.etat == "insuffisant"

    def to_dict(self) -> dict[str, object]:
        return {
            "rapport": None if self.rapport is None else affiche(self.rapport),
            "seuil": self.seuil,
            "etat": self.etat,
            "refuse": self.refuse,
            "message": self.message,
        }


def evaluer(
    texte: str,
    fond: str,
    *,
    nous_ecrivons: bool,
    seuil: float = SEUIL_APPLIQUE,
) -> Verdict:
    """Le verdict d'un couple de couleurs, **borne par son origine**.

    `nous_ecrivons` est le parametre qui porte toute la borne, et il n'a pas de
    valeur par defaut : l'appelant doit dire s'il pose ces couleurs ou s'il les
    constate. Un defaut le laisserait glisser, et la regle se retournerait contre
    le depot -- le theme Office par defaut est deja a 4,03:1.

    **Sans arrondi avant comparaison** : WCAG le precise, 4,499 ne passe pas un
    seuil de 4,5. Arrondir d'abord ferait passer ce qui ne passe pas.
    """
    rapport = rapport_de_contraste(texte, fond)
    if rapport is None:
        return Verdict(
            rapport=None,
            seuil=seuil,
            etat="non_calculable",
            refusable=False,
            message=(
                "Contraste non calculable : au moins une des deux couleurs n'est pas"
                " resolvable (couleur de theme avec nuance, degrade, ou fond en"
                " image). Aucun rapport n'est rendu -- un nombre calcule sur une"
                " couleur devinee serait rassurant et faux."
            ),
        )

    if rapport >= seuil:
        return Verdict(
            rapport=rapport,
            seuil=seuil,
            etat="conforme",
            refusable=nous_ecrivons,
            message=f"Contraste {affiche(rapport):.2f}:1 pour un seuil de {seuil}:1.",
        )

    if nous_ecrivons:
        message = (
            f"Contraste insuffisant : {affiche(rapport):.2f}:1 entre le texte ({texte}) et le"
            f" fond ({fond}), pour un seuil de {seuil}:1. Choisis une autre couleur,"
            " ou assombris le fond."
        )
    else:
        message = (
            f"Constat : le contraste entre le texte ({texte}) et le fond ({fond})"
            f" vaut {affiche(rapport):.2f}:1, sous le seuil de {seuil}:1. Ces couleurs"
            " viennent du theme ou du modele, pas de la passerelle : elles sont"
            " rapportees, pas refusees. Le modele capture est l'endroit ou les"
            " corriger."
        )
    return Verdict(
        rapport=rapport,
        seuil=seuil,
        etat="insuffisant",
        refusable=nous_ecrivons,
        message=message,
    )


__all__ = [
    "CONTRASTE_AA",
    "CONTRASTE_AAA",
    "CONTRASTE_AA_GRAND_TEXTE",
    "GRAND_TEXTE_GRAS_POINTS",
    "GRAND_TEXTE_POINTS",
    "SEUIL_APPLIQUE",
    "Verdict",
    "affiche",
    "depuis_hexadecimal",
    "evaluer",
    "luminance_relative",
    "rapport_de_contraste",
    "seuil_pour",
]
