"""Carte de controle du theme : la figure qui prouve que la chaine tient.

Elle n'est **pas** un outil MCP, et c'est delibere : elle ne represente aucune
donnee de l'utilisateur, elle ne repond a aucune question, et l'exposer
inviterait a la poser dans un document ou elle n'aurait rien a faire.

Elle sert a deux choses, toutes deux internes :

* **eprouver la chaine complete** -- jetons de theme, SVG accessible, bloc
  sources, page autonome, ecriture dans le temporaire, export valide -- sans
  attendre qu'une famille de figures existe ;
* **documenter les jetons** en les montrant. Une palette decrite dans un
  commentaire se verifie mal ; la meme palette dessinee se verifie d'un coup
  d'oeil, dans les deux themes.
"""

from __future__ import annotations

from typing import Any

from . import svg as svg_tools
from .lineage import SOURCE_REDACTION, Lineage, sources_block
from .theme import (
    MARGE,
    TAILLE_NOTE,
    TAILLE_SOUS_TITRE,
    TAILLE_TEXTE,
    TAILLE_TITRE,
    couleur_serie,
)
from .theme import resolve as resolve_theme

#: Ce que la carte montre, dans l'ordre. Les huit couleurs de la palette
#: categorielle, puis les jetons de texte et de trait.
_ECHANTILLONS = 8

LARGEUR = 720
HAUTEUR = 300


def build(titre: str, *, theme: str) -> tuple[str, dict[str, Any], Lineage, list[str]]:
    """Construit la carte : son SVG, son rapport, sa lignee, ses avertissements."""
    palette, suit_le_lecteur = resolve_theme(theme)
    toile = svg_tools.Toile(largeur=LARGEUR, hauteur=HAUTEUR)

    toile.ajouter(
        svg_tools.texte(MARGE, MARGE + TAILLE_TITRE, titre, taille=TAILLE_TITRE, gras=True)
    )
    sous_titre = f"Jetons du theme « {theme} » — palette Okabe-Ito, lisible en dichromatie"
    disponible = LARGEUR - 2 * MARGE
    toile.ajouter(
        svg_tools.texte(
            MARGE,
            MARGE + TAILLE_TITRE + TAILLE_SOUS_TITRE + 8,
            sous_titre,
            taille=TAILLE_SOUS_TITRE,
            couleur="var(--aiw-texte-faible)",
            # La largeur reservee suit la figure : c'est elle que le rendu image
            # mesurera pour de vrai, la ou la disposition n'a pu qu'estimer.
            largeur_max=disponible,
            ou="sous-titre",
        )
    )
    toile.verifier_largeur("sous-titre", sous_titre, TAILLE_SOUS_TITRE, disponible)

    # Les huit couleurs de serie, cote a cote.
    y = 110
    largeur_case = (LARGEUR - 2 * MARGE) / _ECHANTILLONS
    for index in range(_ECHANTILLONS):
        x = MARGE + index * largeur_case
        toile.ajouter(
            svg_tools.rect(
                x, y, largeur_case - 4, 48, remplissage=couleur_serie(index), rx=3
            )
        )
        toile.ajouter(
            svg_tools.texte(
                x + (largeur_case - 4) / 2,
                y + 68,
                f"s{index + 1}",
                taille=TAILLE_NOTE,
                couleur="var(--aiw-texte-faible)",
                ancrage="middle",
            )
        )

    # Les jetons de trait et de texte, pour verifier le contraste dans les deux
    # themes : c'est la seule chose qu'un commentaire ne peut pas montrer.
    y = 210
    toile.ajouter(
        svg_tools.ligne(
            MARGE, y, LARGEUR - MARGE, y, stroke="var(--aiw-trait)", **{"stroke-width": 2}
        )
    )
    toile.ajouter(
        svg_tools.ligne(
            MARGE, y + 10, LARGEUR - MARGE, y + 10, stroke="var(--aiw-trait-faible)",
            **{"stroke-width": 1},
        )
    )
    toile.ajouter(
        svg_tools.texte(
            MARGE, y + 40, "texte courant", taille=TAILLE_TEXTE, couleur="var(--aiw-texte)"
        )
    )
    toile.ajouter(
        svg_tools.texte(
            MARGE + 160,
            y + 40,
            "texte secondaire",
            taille=TAILLE_TEXTE,
            couleur="var(--aiw-texte-faible)",
        )
    )
    toile.ajouter(
        svg_tools.rect(MARGE + 330, y + 26, 90, 18, remplissage="var(--aiw-sans-donnee)", rx=3)
    )
    toile.ajouter(
        svg_tools.texte(
            MARGE + 430,
            y + 40,
            "sans donnee",
            taille=TAILLE_TEXTE,
            couleur="var(--aiw-texte-faible)",
        )
    )

    lignee = Lineage()
    lignee.add_source(
        SOURCE_REDACTION,
        "carte de controle du theme",
        detail="aucune donnee : cette figure ne represente que des jetons de style",
    )
    lignee.add_step("carte_de_controle", parametres={"theme": theme})

    rapport = {
        "couleurs": _ECHANTILLONS,
        "suit_le_lecteur": suit_le_lecteur,
        "dimensions_svg": [LARGEUR, HAUTEUR],
        "debordements": [d.to_dict() for d in toile.debordements],
        "regime_de_mesure": "estime",
    }
    avertissements = [
        "Cette figure ne represente aucune donnee : elle sert a verifier les jetons "
        "de style. Ne la pose dans aucun document.",
    ]
    if toile.debordements:
        avertissements.append(
            f"{len(toile.debordements)} texte(s) plus large(s) que leur boite, a "
            "l'estimation. Un rendu image mesurerait pour de vrai."
        )
    dessin = svg_document(toile, titre, palette, suit_le_lecteur, lignee)
    return dessin, rapport, lignee, avertissements


def svg_document(
    toile: svg_tools.Toile, titre: str, palette: Any, suit_le_lecteur: bool, lignee: Lineage
) -> str:
    """Assemble le SVG de la carte, bloc sources compris."""
    return svg_tools.document(
        toile,
        titre=titre,
        texte_de_remplacement=(
            "Carte de controle des jetons de style : huit couleurs de serie, les "
            "niveaux de trait et de texte, et la teinte des donnees absentes."
        ),
        palette=palette,
        suit_le_lecteur=suit_le_lecteur,
        sources=sources_block(lignee),
    )


__all__ = ["HAUTEUR", "LARGEUR", "build"]
