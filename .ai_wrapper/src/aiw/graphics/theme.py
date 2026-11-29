"""Jetons de style partages par les trois familles, et la facon dont ils suivent le theme.

Un seul jeu de jetons pour les graphiques, les logigrammes et les frises : un
document qui melange les trois doit se lire comme un document, pas comme trois
sources differentes collees ensemble. C'est le meme raisonnement que celui de
`analysis/figures.py` sur la palette -- une serie garde sa couleur d'un graphique
a l'autre -- etendu au reste de l'habillage.

**Le theme se pose en variables CSS, pas en couleurs figees.** Une figure ecrite
avec des couleurs en dur ne suit pas le lecteur : posee dans une page sombre,
elle reste un rectangle blanc. Les SVG produits ici portent donc leur propre
bloc `<style>` avec un `@media (prefers-color-scheme: dark)`, ce qui marche
aussi bien pour un `.svg` ouvert seul que pour le meme SVG insere dans une page.

**Sauf pour une image.** Un PNG n'a pas de lecteur a suivre : il est fige au
moment de la capture. En `auto`, le rendu retient donc le theme clair **avec un
fond opaque** -- un PNG transparent pose sur une diapositive sombre donne du
texte noir sur fond noir, et la perte ne se voit qu'a la projection.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..palettes import COULEUR_SANS_DONNEE_LEGENDE, OKABE_ITO

#: Pile de polices systeme. **Aucune police du web** : la page doit s'ouvrir sans
#: reseau, et le rendu d'image ne joint jamais rien. Le choix est aussi ce qui
#: rend la mesure de texte a peu pres previsible (voir `svg.largeur_texte`) : une
#: police telechargee changerait les largeurs sans que la disposition le sache.
POLICE = (
    "'Segoe UI', system-ui, -apple-system, 'Helvetica Neue', Arial, "
    "'Noto Sans', sans-serif"
)

#: Police a chasse fixe, pour les valeurs alignees en colonne.
POLICE_FIXE = "'Cascadia Mono', Consolas, 'DejaVu Sans Mono', monospace"

#: Tailles, en pixels. Une echelle courte : quatre tailles suffisent a hierarchiser
#: une figure, et au-dela on ne hierarchise plus, on decore.
TAILLE_TITRE = 20
TAILLE_SOUS_TITRE = 14
TAILLE_TEXTE = 13
TAILLE_NOTE = 11

#: Marges exterieures d'une figure, en pixels.
MARGE = 24


@dataclass(frozen=True)
class Palette:
    """Les couleurs d'un theme, sous les noms que le dessin emploie."""

    nom: str
    fond: str
    fond_figure: str
    texte: str
    texte_faible: str
    trait: str
    trait_faible: str
    accent: str
    sans_donnee: str


CLAIR = Palette(
    nom="clair",
    fond="#ffffff",
    fond_figure="#ffffff",
    texte="#1a1a1a",
    texte_faible="#5c5c5c",
    trait="#3d3d3d",
    trait_faible="#d0d0d0",
    accent=OKABE_ITO[0],
    sans_donnee=COULEUR_SANS_DONNEE_LEGENDE,
)

SOMBRE = Palette(
    nom="sombre",
    fond="#141414",
    fond_figure="#1c1c1c",
    texte="#f2f2f2",
    texte_faible="#a8a8a8",
    trait="#c8c8c8",
    trait_faible="#3a3a3a",
    accent=OKABE_ITO[5],
    sans_donnee="#4a4a4a",
)

_PALETTES = {"clair": CLAIR, "sombre": SOMBRE}


def resolve(theme: str, *, pour_image: bool = False) -> tuple[Palette, bool]:
    """Palette a employer, et si la figure doit suivre le lecteur.

    Renvoie `(palette, suit_le_lecteur)`. Quand `suit_le_lecteur` est vrai, le
    SVG emet en plus son bloc sombre sous `prefers-color-scheme` : c'est le mode
    `auto`, et c'est le defaut.

    `pour_image=True` le desactive toujours : une capture est figee, et
    `prefers-color-scheme` n'a plus de sens une fois le PNG ecrit.
    """
    nom = (theme or "auto").strip().lower()
    if nom == "auto":
        return CLAIR, not pour_image
    if nom not in _PALETTES:
        raise ValueError(f"theme inconnu : {theme!r} (attendus : auto, clair, sombre)")
    return _PALETTES[nom], False


def variables_css(palette: Palette) -> str:
    """Les jetons d'un theme, en declarations de variables CSS."""
    return (
        f"--aiw-fond:{palette.fond};"
        f"--aiw-fond-figure:{palette.fond_figure};"
        f"--aiw-texte:{palette.texte};"
        f"--aiw-texte-faible:{palette.texte_faible};"
        f"--aiw-trait:{palette.trait};"
        f"--aiw-trait-faible:{palette.trait_faible};"
        f"--aiw-accent:{palette.accent};"
        f"--aiw-sans-donnee:{palette.sans_donnee};"
    )


def bloc_style(palette: Palette, suit_le_lecteur: bool, *, selecteur: str = ":root") -> str:
    """Feuille de style d'une figure : les jetons, et le bloc sombre s'il y a lieu.

    Le bloc sombre n'est emis qu'en `auto`. Un theme explicitement demande est un
    choix de l'utilisateur : le retourner sous `prefers-color-scheme` reviendrait
    a le lui reprendre.
    """
    style = f"{selecteur}{{{variables_css(palette)}}}"
    if suit_le_lecteur:
        style += (
            "@media (prefers-color-scheme: dark){"
            f"{selecteur}{{{variables_css(SOMBRE)}}}"
            "}"
        )
    return style


def couleur_serie(index: int) -> str:
    """Couleur d'une serie par son rang.

    Partagee avec l'analyse et la cartographie : une serie doit garder sa couleur
    d'une figure a l'autre du meme document, sinon le lecteur croit lire deux
    grandeurs differentes.
    """
    return OKABE_ITO[index % len(OKABE_ITO)]


__all__ = [
    "CLAIR",
    "MARGE",
    "POLICE",
    "POLICE_FIXE",
    "SOMBRE",
    "TAILLE_NOTE",
    "TAILLE_SOUS_TITRE",
    "TAILLE_TEXTE",
    "TAILLE_TITRE",
    "Palette",
    "bloc_style",
    "couleur_serie",
    "resolve",
    "variables_css",
]
