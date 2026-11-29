"""Geometrie de page : formats, marges, zone imprimable -- et l'origine de chaque nombre.

**Une source unique par grandeur, et elle est en points.** Un format de page
s'ecrit en millimetres dans une norme, en pouces dans la documentation d'un
moteur, et en points dans le fichier PDF ; les trois ne tombent pas exactement
sur la meme valeur. A4 vaut 210 x 297 mm, soit 595,28 x 841,89 pt -- mais la
documentation de Playwright l'annonce en `8.27in x 11.7in`, soit 595,44 x 842,40
pt, ecart d'environ 0,2 mm. Invisible a l'oeil, et suffisant pour qu'un cadre
calcule sur l'une et dessine selon l'autre derive. D'ou : **une seule valeur, en
points, et les millimetres rendus a l'affichage sont derives d'elle.**

**Chaque nombre dit d'ou il vient.** Les dimensions de page portent leur
`origine`, sur le meme principe que `Boite.marges_origine` dans `aiw.typo` :
rendre une valeur par defaut est permis, la faire passer pour une lecture ne
l'est pas. Les marges et la hauteur d'une ligne manuscrite n'ont **aucune source
normative lue** -- elles sont des valeurs du gabarit, declarees comme telles,
affichees, et refusables par l'utilisateur. Les inventer en silence serait la
faute d'`extent` en cartographie, transposee a la mise en page.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Un point PostScript vaut 1/72 de pouce, et un pouce 25,4 mm. Ces deux
#: constantes-la sont des definitions, pas des mesures.
POINTS_PAR_POUCE = 72.0
MM_PAR_POUCE = 25.4


def mm_en_points(mm: float) -> float:
    """Millimetres vers points. Conversion exacte, sans arrondi intermediaire."""
    return mm / MM_PAR_POUCE * POINTS_PAR_POUCE


def points_en_mm(points: float) -> float:
    """Points vers millimetres, pour l'affichage. La valeur de reference reste le point."""
    return points / POINTS_PAR_POUCE * MM_PAR_POUCE


@dataclass(frozen=True)
class Format:
    """Un format de page, defini une fois, en points."""

    identifiant: str
    intitule: str
    largeur_pt: float
    hauteur_pt: float
    #: D'ou viennent ces dimensions. Jamais vide.
    origine: str

    def paysage(self) -> tuple[float, float]:
        return (self.hauteur_pt, self.largeur_pt)


#: Le catalogue ferme des formats. Ce qui n'y figure pas n'existe pas : un
#: format libre laisserait poser des dimensions dont aucun budget ne saurait
#: quoi faire, et dont personne ne dirait d'ou elles viennent.
#:
#: **L'origine est honnete sur ce qu'elle vaut** : la serie A est une norme
#: (ISO 216) que la passerelle **n'a pas lue a la source** -- elle n'est
#: disponible qu'en PDF, et ce module n'en lit aucun. Les valeurs sont celles,
#: usuelles et concordantes, de la serie ; leur ecart eventuel a la norme n'a
#: pas ete verifie, et c'est dit plutot que tu.
FORMATS: tuple[Format, ...] = (
    Format(
        identifiant="A4",
        intitule="A4 (210 x 297 mm)",
        largeur_pt=mm_en_points(210.0),
        hauteur_pt=mm_en_points(297.0),
        origine="serie ISO 216, valeur usuelle ; la norme n'a pas ete lue a la source",
    ),
    Format(
        identifiant="A5",
        intitule="A5 (148 x 210 mm)",
        largeur_pt=mm_en_points(148.0),
        hauteur_pt=mm_en_points(210.0),
        origine="serie ISO 216, valeur usuelle ; la norme n'a pas ete lue a la source",
    ),
    Format(
        identifiant="Letter",
        intitule="Letter (8,5 x 11 pouces)",
        largeur_pt=8.5 * POINTS_PAR_POUCE,
        hauteur_pt=11.0 * POINTS_PAR_POUCE,
        origine="format nord-americain usuel, defini en pouces entiers",
    ),
)


def format_par_identifiant(identifiant: str) -> Format | None:
    for f in FORMATS:
        if f.identifiant.lower() == identifiant.lower():
            return f
    return None


def formats_admis() -> list[str]:
    """Les identifiants admis, pour un refus qui **liste ce qui existe**."""
    return [f.identifiant for f in FORMATS]


@dataclass(frozen=True)
class Marges:
    """Marges d'une page, en points, avec l'origine de leurs valeurs.

    `origine` suit la grammaire de `Boite.marges_origine` dans `aiw.typo` :
    `defaut_declare` quand elles viennent du gabarit, `fournies` quand
    l'utilisateur les a donnees. Il n'y a pas de `lues` ici -- un document qu'on
    fabrique n'a pas de marges a lire quelque part.
    """

    haut_pt: float
    bas_pt: float
    gauche_pt: float
    droite_pt: float
    origine: str = "defaut_declare"

    def __post_init__(self) -> None:
        if self.origine not in {"defaut_declare", "fournies"}:
            raise ValueError(
                f"origine de marges inconnue : {self.origine!r}. "
                "Admises : 'defaut_declare' (valeur du gabarit), 'fournies' "
                "(donnees par l'utilisateur). Une valeur par defaut est permise ; "
                "la faire passer pour autre chose ne l'est pas."
            )


def zone_imprimable(
    format_: Format, marges: Marges, *, paysage: bool = False
) -> tuple[float, float, float, float]:
    """Rectangle utile de la page, en points : (x, y, largeur, hauteur).

    C'est **la** grandeur contre laquelle tout cadre est verifie. Un champ pose
    hors d'elle ne produit aucune erreur : il s'affiche a l'ecran et se fait
    rogner a l'impression, ce que personne ne voit avant d'avoir imprime.
    """
    largeur, hauteur = (format_.paysage() if paysage else (format_.largeur_pt, format_.hauteur_pt))
    utile_largeur = largeur - marges.gauche_pt - marges.droite_pt
    utile_hauteur = hauteur - marges.haut_pt - marges.bas_pt
    if utile_largeur <= 0 or utile_hauteur <= 0:
        raise ValueError(
            "Les marges ne laissent aucune zone imprimable : "
            f"{points_en_mm(largeur):.0f} x {points_en_mm(hauteur):.0f} mm de page "
            f"pour {points_en_mm(marges.gauche_pt + marges.droite_pt):.0f} mm de "
            "marges horizontales."
        )
    return (marges.gauche_pt, marges.bas_pt, utile_largeur, utile_hauteur)


__all__ = [
    "FORMATS",
    "MM_PAR_POUCE",
    "POINTS_PAR_POUCE",
    "Format",
    "Marges",
    "format_par_identifiant",
    "formats_admis",
    "mm_en_points",
    "points_en_mm",
    "zone_imprimable",
]
