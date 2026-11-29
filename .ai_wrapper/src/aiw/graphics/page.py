"""Page HTML autonome : une figure qui s'ouvre sans reseau, chez quelqu'un d'autre.

Contraintes, et chacune a sa raison :

* **aucune ressource externe.** Pas de police du web, pas de feuille distante,
  pas de script de CDN. La page doit s'ouvrir dans six mois, sur une machine
  hors ligne, et rendre exactement ce qu'elle rendait le jour de son ecriture ;
* **le theme suit le lecteur** (`prefers-color-scheme`), parce qu'une page qui
  impose son fond blanc dans une interface sombre se lit mal et se photographie
  encore plus mal ;
* **ce qui deborde defile dans son propre conteneur**, jamais le corps de la
  page. Une figure large ne doit pas rendre le texte illisible sur telephone ;
* **le bloc sources est dans la page comme il est dans la figure.** Les deux ne
  font pas doublon : la page se lit en ligne, l'image part dans un diaporama, et
  chacune doit porter sa provenance sur son propre trajet.
"""

from __future__ import annotations

from .lineage import Lineage, sources_block
from .svg import echapper
from .theme import (
    MARGE,
    POLICE,
    TAILLE_NOTE,
    TAILLE_SOUS_TITRE,
    TAILLE_TITRE,
    Palette,
    bloc_style,
)

#: Feuille de style de la page. Ecrite en une chaine plutot que composee : elle
#: est courte, elle ne varie pas, et la lire d'un bloc est plus simple que de
#: reconstituer mentalement une concatenation.
_STYLE = f"""
*{{box-sizing:border-box}}
body{{margin:0;padding:{MARGE}px;background:var(--aiw-fond);color:var(--aiw-texte);
font-family:{POLICE};line-height:1.5}}
main{{max-width:1200px;margin:0 auto}}
h1{{font-size:{TAILLE_TITRE}px;margin:0 0 4px}}
p.sous-titre{{font-size:{TAILLE_SOUS_TITRE}px;color:var(--aiw-texte-faible);margin:0 0 16px}}
figure{{margin:0;background:var(--aiw-fond-figure);border:1px solid var(--aiw-trait-faible);
border-radius:6px;padding:{MARGE // 2}px;overflow-x:auto}}
figure svg,figure .aiw-graphique{{display:block;max-width:100%;height:auto}}
footer{{margin-top:16px;font-size:{TAILLE_NOTE}px;color:var(--aiw-texte-faible)}}
footer ul{{margin:4px 0 0;padding-left:18px}}
"""


def page(
    *,
    titre: str,
    sous_titre: str,
    corps: str,
    texte_de_remplacement: str,
    palette: Palette,
    suit_le_lecteur: bool,
    lineage: Lineage,
) -> str:
    """Document HTML complet portant une figure.

    `corps` est insere tel quel : c'est soit un SVG produit par `svg.document()`,
    soit le fragment `<div>` d'un graphique plotly. Les deux sont ecrits par la
    passerelle -- rien de ce qui vient de l'agent n'arrive ici sans avoir traverse
    `echapper()` en amont.
    """
    sources = sources_block(lineage)
    lignes = "".join(f"<li>{echapper(ligne)}</li>" for ligne in sources)
    style = bloc_style(palette, suit_le_lecteur) + _STYLE
    sous = (
        f'<p class="sous-titre">{echapper(sous_titre)}</p>' if sous_titre else ""
    )
    return (
        "<!doctype html>"
        '<html lang="fr"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{echapper(titre)}</title>"
        f"<style>{style}</style></head>"
        "<body><main>"
        f"<h1>{echapper(titre)}</h1>{sous}"
        f'<figure aria-label="{echapper(texte_de_remplacement)}">{corps}</figure>'
        f"<footer><strong>Sources</strong><ul>{lignes}</ul></footer>"
        "</main></body></html>"
    )


__all__ = ["page"]
