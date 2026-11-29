"""Primitives SVG : echappement, mesure de texte, document accessible.

Le SVG est ecrit ici plutot que confie a une bibliotheque tierce, et c'est une
decision : le rendu reste deterministe, rejouable, relisible en revue, et aucune
bibliotheque JS n'entre dans le depot. Deux appels identiques rendent le meme
fichier a l'octet, ce qui rend une figure comparable d'une execution a l'autre.

**Le piege du texte, traite plutot que decouvert.** La largeur d'un texte SVG ne
se mesure pas sans moteur de rendu, et toute la disposition d'un logigramme en
depend. Ce fichier ne pretend donc pas mesurer : il **estime**, avec une metrique
conservatrice pour la pile de polices declaree dans `theme.py`, et il l'annonce.
Quand un rendu PNG a lieu, la page mesure pour de vrai (`getBBox`) et le rapport
de la figure rend les debordements constates. Le champ dit toujours lequel des
deux regimes l'a rempli -- `estime` ou `mesure`. Une disposition qui pretendrait
mesurer sans moteur mentirait.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..typo.generique import COUPURES as _COUPURES
from ..typo.generique import largeur_generique, mots_secables
from .theme import MARGE, POLICE, TAILLE_NOTE, Palette, bloc_style

# Les chasses, la marge d'estimation et les occasions de coupure vivent
# desormais dans `aiw/typo/generique.py`, qui en est la source unique. Elles
# servaient ici et servent aussi a la metrique des documents Office : en garder
# deux copies mesurees ferait diverger les deux, et personne ne saurait
# laquelle a produit un budget donne.


def echapper(texte: object) -> str:
    """Texte utilisable dans un noeud ou un attribut XML.

    Les cinq entites, sans exception ni raccourci : un libelle de logigramme
    contenant `&` ou `<` produirait sinon un document que le navigateur repare en
    silence, en supprimant ce qu'il ne comprend pas.
    """
    return (
        str(texte)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def largeur_texte(texte: str, taille: float) -> float:
    """Largeur **estimee**, en pixels, avec sa marge de securite.

    Surestime volontairement : voir `aiw/typo/generique.py`. Ne jamais presenter
    le resultat comme une mesure -- c'est `raster.py` qui mesure, et seulement
    quand un rendu a lieu.

    Gain disponible et non encore pris : quand la police d'une figure est
    installee sur la machine, `aiw/typo/` la lit et passe de plus ou moins 40 %
    a plus ou moins 0,62 %. Le branchement se fera avec la pile de polices
    declaree dans `theme.py`, qui n'est pas encore resolue famille par famille.
    """
    return largeur_generique(texte, taille)


def _segments(texte: str) -> list[tuple[str, str]]:
    """Morceaux insecables, chacun avec le separateur qui le precede.

    Rend `(separateur, morceau)` : un espace entre deux mots, une chaine vide
    apres un trait d'union -- qui reste colle au morceau qui le precede. Sans ce
    couple, recoller les morceaux insererait un espace la ou le texte n'en a
    pas, et « retrait-gonflement » s'afficherait « retrait- gonflement ».
    """
    segments: list[tuple[str, str]] = []
    # `mots_secables` et non `str.split()` : ce dernier coupe sur l'espace fine
    # insecable, la ou le francais interdit precisement de couper, et la
    # remplace par une espace ordinaire au recollage.
    for rang, mot in enumerate(mots_secables(texte)):
        debut = 0
        separateur = " " if rang else ""
        for position, caractere in enumerate(mot):
            # `position + 1 < len(mot)` : un trait d'union final ne coupe rien,
            # il n'y a pas de morceau apres lui.
            if caractere in _COUPURES and position + 1 < len(mot):
                segments.append((separateur, mot[debut : position + 1]))
                debut = position + 1
                separateur = ""
        segments.append((separateur, mot[debut:]))
    return segments


def couper(texte: str, largeur_max: float, taille: float, *, lignes_max: int = 4) -> list[str]:
    """Coupe un texte en lignes tenant dans `largeur_max`, sans jamais tronquer en silence.

    La coupe se fait aux espaces **et apres un trait d'union, une barre oblique
    ou un tiret** (voir `_COUPURES`). Un morceau plus large que la boite n'est
    pas tranche : il deborde, et c'est le rapport de la figure qui le signale --
    une cesure au milieu d'un identifiant technique le rendrait meconnaissable.

    Au-dela de `lignes_max`, les lignes restantes sont **fusionnees dans la
    derniere** plutot que jetees : un libelle ampute se lit comme un libelle
    complet, ce qui est pire qu'un libelle trop long.
    """
    segments = _segments(texte)
    if not segments:
        return [""]

    lignes: list[str] = []
    courante = ""
    for separateur, morceau in segments:
        essai = f"{courante}{separateur}{morceau}" if courante else morceau
        if courante and largeur_texte(essai, taille) > largeur_max:
            lignes.append(courante)
            courante = morceau
        else:
            courante = essai
    if courante:
        lignes.append(courante)

    if len(lignes) > lignes_max:
        tete = lignes[: lignes_max - 1]
        # Recoller sans espace derriere un trait d'union : la fusion des lignes
        # excedentaires ne doit pas rendre « retrait- gonflement ».
        reste = ""
        for ligne in lignes[lignes_max - 1 :]:
            if reste and not reste.endswith(_COUPURES):
                reste += " "
            reste += ligne
        tete.append(reste)
        lignes = tete
    return lignes


@dataclass
class Debordement:
    """Un texte plus large que la boite qui le porte."""

    ou: str
    texte: str
    largeur_estimee: float
    largeur_disponible: float

    def to_dict(self) -> dict[str, object]:
        return {
            "ou": self.ou,
            "texte": self.texte,
            "largeur_estimee": round(self.largeur_estimee, 1),
            "largeur_disponible": round(self.largeur_disponible, 1),
        }


@dataclass
class Toile:
    """Un document SVG en cours d'ecriture : ses elements et ses debordements.

    Accumule aussi les debordements constates a l'estimation, pour que le rapport
    de la figure les porte meme quand aucun rendu n'a lieu.
    """

    largeur: float
    hauteur: float
    elements: list[str] = field(default_factory=list)
    debordements: list[Debordement] = field(default_factory=list)

    def ajouter(self, fragment: str) -> None:
        self.elements.append(fragment)

    def verifier_largeur(self, ou: str, texte: str, taille: float, disponible: float) -> None:
        """Note un debordement estime. Ne corrige rien : le signaler suffit."""
        largeur = largeur_texte(texte, taille)
        if largeur > disponible:
            self.debordements.append(Debordement(ou, texte, largeur, disponible))


def rect(
    x: float, y: float, largeur: float, hauteur: float, *, remplissage: str, **attributs: object
) -> str:
    return _balise(
        "rect", x=x, y=y, width=largeur, height=hauteur, fill=remplissage, **attributs
    )


def ligne(x1: float, y1: float, x2: float, y2: float, **attributs: object) -> str:
    return _balise("line", x1=x1, y1=y1, x2=x2, y2=y2, **attributs)


def chemin(d: str, **attributs: object) -> str:
    return _balise("path", d=d, **attributs)


def texte(
    x: float,
    y: float,
    contenu: str,
    *,
    taille: float,
    couleur: str = "var(--aiw-texte)",
    ancrage: str = "start",
    gras: bool = False,
    largeur_max: float | None = None,
    ou: str = "",
    **attributs: object,
) -> str:
    """Un texte SVG. `contenu` est echappe ici, jamais par l'appelant.

    `largeur_max` inscrit la largeur que la disposition a **reservee** pour ce
    texte, dans un attribut `data-largeur-max`. C'est ce que le rendu image lit
    pour mesurer reellement (`raster._MESURE`) : sans lui, la page n'a aucun
    moyen de savoir ce qui aurait du tenir ou. Le porter dans le SVG plutot que
    dans un fichier a cote garantit qu'il suit la figure -- y compris quand elle
    est exportee seule.
    """
    extra: dict[str, object] = dict(attributs)
    if gras:
        extra["font-weight"] = "600"
    if largeur_max is not None:
        extra["data-largeur-max"] = round(float(largeur_max), 1)
        if ou:
            extra["data-ou"] = ou
    ouvrant = _balise(
        "text",
        x=x,
        y=y,
        fill=couleur,
        **{"font-size": taille, "text-anchor": ancrage},
        **extra,
        _ferme=False,
    )
    return f"{ouvrant}{echapper(contenu)}</text>"


def _balise(nom: str, *, _ferme: bool = True, **attributs: object) -> str:
    """Balise SVG dont tous les attributs sont echappes.

    Les nombres sont arrondis a trois decimales : au-dela on ecrit du bruit de
    flottant, le fichier gonfle, et deux executions identiques peuvent differer
    sur le dernier chiffre -- ce qui casserait la reproductibilite a l'octet.
    """
    morceaux: list[str] = []
    for cle, valeur in attributs.items():
        if valeur is None:
            continue
        nom_attribut = cle.replace("_", "-")
        if isinstance(valeur, float):
            valeur = f"{valeur:.3f}".rstrip("0").rstrip(".") or "0"
        elif isinstance(valeur, bool):
            valeur = str(valeur).lower()
        morceaux.append(f'{nom_attribut}="{echapper(valeur)}"')
    corps = " ".join(morceaux)
    return f"<{nom} {corps}/>" if _ferme else f"<{nom} {corps}>"


def document(
    toile: Toile,
    *,
    titre: str,
    texte_de_remplacement: str,
    palette: Palette,
    suit_le_lecteur: bool,
    sources: list[str],
    fond_opaque: bool = True,
) -> str:
    """Assemble le document SVG complet : style, accessibilite, bloc sources.

    Trois choses ne sont pas optionnelles, et chacune repare un manque qui ne se
    voit pas :

    * `<title>` et `<desc>` -- sans eux la figure est muette pour un lecteur
      d'ecran et pour l'export PDF accessible. C'est la signature qui impose le
      texte de remplacement, pas une consigne ;
    * le **bloc sources**, grave dans la figure. Un PNG pose dans un diaporama
      perd son manifeste en route : c'est ici, et seulement ici, que sa
      provenance voyage avec lui ;
    * le bloc `<style>`, qui porte le theme en variables CSS et suit le lecteur
      quand on le lui demande.
    """
    hauteur_sources = _hauteur_bloc_sources(sources)
    hauteur_totale = toile.hauteur + hauteur_sources

    entete = _balise(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        viewBox=f"0 0 {toile.largeur:g} {hauteur_totale:g}",
        width=toile.largeur,
        height=hauteur_totale,
        role="img",
        _ferme=False,
    )
    style = bloc_style(palette, suit_le_lecteur, selecteur="svg")
    morceaux = [
        entete,
        f"<title>{echapper(titre)}</title>",
        f"<desc>{echapper(texte_de_remplacement)}</desc>",
        f"<style>{style}text{{font-family:{POLICE}}}</style>",
    ]
    if fond_opaque:
        morceaux.append(
            rect(0, 0, toile.largeur, hauteur_totale, remplissage="var(--aiw-fond-figure)")
        )
    morceaux.extend(toile.elements)
    morceaux.extend(_bloc_sources(sources, toile.largeur, toile.hauteur))
    morceaux.append("</svg>")
    return "".join(morceaux)


#: Interligne du bloc sources, en pixels.
_INTERLIGNE_SOURCES = 15


def _hauteur_bloc_sources(sources: list[str]) -> float:
    return MARGE / 2 + len(sources) * _INTERLIGNE_SOURCES + MARGE / 2 if sources else 0.0


def _bloc_sources(sources: list[str], largeur: float, y0: float) -> list[str]:
    """Le bloc sources, en bas de figure. Non desactivable : il n'a pas de garde."""
    if not sources:
        return []
    morceaux = [
        ligne(
            MARGE,
            y0 + MARGE / 2,
            largeur - MARGE,
            y0 + MARGE / 2,
            stroke="var(--aiw-trait-faible)",
            **{"stroke-width": 1},
        )
    ]
    for index, source in enumerate(sources):
        morceaux.append(
            texte(
                MARGE,
                y0 + MARGE / 2 + _INTERLIGNE_SOURCES * (index + 1) - 4,
                source,
                taille=TAILLE_NOTE,
                couleur="var(--aiw-texte-faible)",
            )
        )
    return morceaux


__all__ = [
    "Debordement",
    "Toile",
    "chemin",
    "couper",
    "document",
    "echapper",
    "largeur_texte",
    "ligne",
    "rect",
    "texte",
]
