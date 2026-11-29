"""Les grammaires fermees des trois familles, et leurs refus.

**Le catalogue est ferme.** Ce qui n'y figure pas n'existe pas, et un besoin non
couvert se signale a l'utilisateur plutot que de se contourner par un
enchainement astucieux. C'est le raisonnement du catalogue d'operations
cartographiques, applique au dessin : une forme libre accepterait exactement ce
que ce module refuse.

Chaque refus **liste ce qui existe**. Un message qui dirait seulement « type
inconnu » ferait tourner l'agent en rond, et c'est ainsi qu'on provoque les
contournements qu'on cherchait a eviter.
"""

from __future__ import annotations

from typing import Any

from ..errors import FigureError

# --------------------------------------------------------- graphiques de donnees

#: Types de graphique, et pour chacun son equivalent natif dans un document
#: Office. `ooxml` n'est pas decoratif : quand il est renseigne, **le graphique
#: natif est meilleur** dans un document Word ou une presentation -- ses donnees
#: partent avec lui dans un classeur embarque, et il reste modifiable dans
#: Office. Une image PNG y perd tout cela. Cette colonne est ce qui permet a
#: `figure_catalog` de le dire plutot que de laisser l'agent choisir au hasard.
#:
#: Les quatorze premiers reprennent **mot pour mot** le vocabulaire de
#: `aiw/office/charts.py` : un « histogramme » doit designer la meme chose des
#: deux cotes, sinon l'agent apprend deux vocabulaires pour un seul objet.
CHART_TYPES: dict[str, dict[str, Any]] = {
    "histogramme": {"ooxml": "histogramme", "axes": "xy", "series": "n"},
    "histogramme_empile": {"ooxml": "histogramme_empile", "axes": "xy", "series": "n"},
    "barres": {"ooxml": "barres", "axes": "xy", "series": "n"},
    "barres_empilees": {"ooxml": "barres_empilees", "axes": "xy", "series": "n"},
    "lignes": {"ooxml": "lignes", "axes": "xy", "series": "n"},
    "lignes_marqueurs": {"ooxml": "lignes_marqueurs", "axes": "xy", "series": "n"},
    "aires": {"ooxml": "aires", "axes": "xy", "series": "n"},
    "aires_empilees": {"ooxml": "aires_empilees", "axes": "xy", "series": "n"},
    "secteurs": {"ooxml": "secteurs", "axes": "aucun", "series": "1"},
    "anneau": {"ooxml": "anneau", "axes": "aucun", "series": "1"},
    "radar": {"ooxml": "radar", "axes": "polaire", "series": "n"},
    "radar_marqueurs": {"ooxml": "radar_marqueurs", "axes": "polaire", "series": "n"},
    "nuage": {"ooxml": "nuage", "axes": "xy", "series": "n"},
    "nuage_lignes": {"ooxml": "nuage_lignes", "axes": "xy", "series": "n"},
    # Ce que plotly sait faire et qu'OOXML ne sait pas. Chaque ajout se
    # justifie, sinon un catalogue ferme cesse de l'etre.
    "marches": {"ooxml": None, "axes": "xy", "series": "n"},
    "boites": {"ooxml": None, "axes": "xy", "series": "n"},
    "bulles": {"ooxml": None, "axes": "xy", "series": "n"},
    "cascade": {"ooxml": None, "axes": "xy", "series": "1"},
    "entonnoir": {"ooxml": None, "axes": "xy", "series": "1"},
    "heatmap": {"ooxml": None, "axes": "xy", "series": "n"},
}

#: Ce que chaque type attend, en clair. Sert la docstring de `figure_catalog` :
#: un agent qui lit « une seule serie » ne proposera pas un camembert a cinq
#: series, et n'aura pas a le decouvrir par un refus.
CHART_NOTES: dict[str, str] = {
    "secteurs": "une seule serie, valeurs positives : un camembert de deux series n'existe pas.",
    "anneau": "une seule serie, valeurs positives.",
    "cascade": "une seule serie ; les valeurs sont des variations, pas des niveaux.",
    "entonnoir": "une seule serie, valeurs decroissantes attendues.",
    "bulles": "trois valeurs par point : x, y, et la taille de la bulle.",
    "heatmap": "une valeur par croisement de deux categories.",
    "boites": "la distribution complete de chaque serie, pas ses quartiles deja calcules.",
}

# --------------------------------------------------------------- logigrammes

#: Formes de noeud d'un logigramme. Fermees comme le reste : une forme libre
#: rendrait le dessin dependant de ce que l'agent croit qu'un losange veut dire.
FLOW_SHAPES: dict[str, str] = {
    "debut": "point d'entree du processus, forme arrondie",
    "fin": "point de sortie, forme arrondie",
    "action": "une etape qui fait quelque chose, rectangle",
    "decision": "un choix, losange -- ses branches portent obligatoirement un libelle",
    "document": "une piece produite ou consommee, bas ondule",
    "entree_sortie": "une donnee qui entre ou qui sort, parallelogramme",
    "sous_processus": "un processus decrit ailleurs, rectangle a double bord",
    "connecteur": "un renvoi vers une autre partie du schema, cercle",
}

#: Orientations admises. Le haut vers le bas est la convention francaise des
#: logigrammes de procedure ; la gauche vers la droite convient aux chaines
#: longues et peu ramifiees.
FLOW_DIRECTIONS: tuple[str, ...] = ("haut_bas", "gauche_droite")

# --------------------------------------------------------------------- frises

#: Echelles de temps d'une frise. **Les deux ne disent pas la meme chose**, et
#: c'est pourquoi la seconde porte une mention sur la figure : un axe
#: `par_evenement` n'est plus un axe du temps, et une frise dont l'axe est
#: faussement metrique est le meme mensonge qu'un axe tronque.
TIMELINE_SCALES: dict[str, str] = {
    "reguliere": "l'axe est proportionnel a la duree : deux ans font deux fois un an.",
    "par_evenement": (
        "les evenements sont espaces regulierement. Ce n'est PLUS un axe du temps, "
        "et la figure le porte ecrit."
    ),
}

#: Precisions de date, deduites de la forme ISO 8601 ecrite. `1943` reste
#: `1943` : il ne devient pas un 1er janvier, et la figure l'affiche tel quel.
DATE_PRECISIONS: dict[str, str] = {
    "annee": "AAAA",
    "mois": "AAAA-MM",
    "jour": "AAAA-MM-JJ",
}

# -------------------------------------------------------------------- sorties

#: Formats d'export, et **ce que chacun coute**. La reserve n'est pas un
#: commentaire : elle est reprise telle quelle dans la fenetre de validation,
#: comme le fait deja l'export cartographique. Un format qui n'avoue pas sa
#: perte la fait decouvrir apres coup, quand le fichier est deja parti.
OUTPUT_FORMATS: dict[str, dict[str, Any]] = {
    ".html": {
        "quoi": "page autonome, hors ligne, interactive pour un graphique",
        "reserve": (
            "pese environ 3,5 Mo quand plotly.js est integre : c'est le prix du "
            "« s'ouvre sans reseau »."
        ),
        "office": False,
        "besoin_rendu": False,
    },
    ".png": {
        "quoi": "image matricielle, la seule porte vers Word et PowerPoint",
        "reserve": (
            "le texte n'est plus ni selectionnable, ni cherchable, ni redimensionnable "
            "sans perte. L'image n'est pas reproductible a l'octet d'une machine a "
            "l'autre : les polices disponibles changent."
        ),
        "office": True,
        "besoin_rendu": True,
    },
    ".svg": {
        "quoi": "vectoriel, leger, parfait pour le web et pour un PDF",
        "reserve": (
            "Word et PowerPoint REFUSENT le SVG a l'insertion. Pour un document Office, "
            "exporte un .png. Disponible pour les logigrammes et les frises, qui sont "
            "dessines ici ; un graphique plotly passe par le rendu."
        ),
        "office": False,
        "besoin_rendu": False,
    },
    ".json": {
        "quoi": "la figure rejouable, pour reconstruire sans recalculer",
        "reserve": "ce n'est pas une image : rien ne s'affiche en l'ouvrant.",
        "office": False,
        "besoin_rendu": False,
    },
}


# ------------------------------------------------------------------- controles


def _refus(quoi: str, valeur: Any, connus: Any) -> FigureError:
    """Refus qui liste ce qui existe. Jamais de rapprochement au plus proche."""
    return FigureError(
        f"{quoi} inconnu : {valeur!r}. Le catalogue est ferme, et ce qui n'y figure pas "
        f"n'existe pas. Valeurs acceptees : {', '.join(sorted(connus))}."
    )


def check_chart_type(kind: Any) -> str:
    """Type de graphique du catalogue, ou refus qui liste le catalogue."""
    nom = str(kind or "").strip().lower()
    if nom not in CHART_TYPES:
        raise _refus("Type de graphique", kind, CHART_TYPES)
    return nom


def check_flow_shape(shape: Any) -> str:
    """Forme de noeud du catalogue, ou refus qui liste les formes."""
    nom = str(shape or "").strip().lower()
    if nom not in FLOW_SHAPES:
        raise _refus("Forme de noeud", shape, FLOW_SHAPES)
    return nom


def check_flow_direction(direction: Any) -> str:
    nom = str(direction or "haut_bas").strip().lower()
    if nom not in FLOW_DIRECTIONS:
        raise _refus("Sens de lecture", direction, FLOW_DIRECTIONS)
    return nom


def check_timeline_scale(scale: Any) -> str:
    nom = str(scale or "reguliere").strip().lower()
    if nom not in TIMELINE_SCALES:
        raise _refus("Echelle de frise", scale, TIMELINE_SCALES)
    return nom


def check_output_suffix(suffix: Any) -> str:
    """Extension de sortie du catalogue, ou refus qui liste les formats."""
    nom = str(suffix or "").strip().lower()
    if nom not in OUTPUT_FORMATS:
        raise _refus("Format de sortie", suffix, OUTPUT_FORMATS)
    return nom


def catalog_summary() -> dict[str, Any]:
    """Le catalogue tel que `figure_catalog` l'annonce.

    Rend aussi l'equivalent OOXML de chaque type, parce que la bonne reponse
    dans un document Office n'est souvent pas cette famille-ci : `word_add_chart`
    y produit un graphique natif, modifiable, dont les donnees voyagent avec lui.
    """
    return {
        "graphiques": [
            {
                "type": nom,
                "series": attributs["series"],
                "axes": attributs["axes"],
                "equivalent_ooxml": attributs["ooxml"],
                "note": CHART_NOTES.get(nom, ""),
            }
            for nom, attributs in CHART_TYPES.items()
        ],
        "logigramme": {
            "formes": [{"type": nom, "quoi": quoi} for nom, quoi in FLOW_SHAPES.items()],
            "sens": list(FLOW_DIRECTIONS),
        },
        "frise": {
            "echelles": [{"nom": nom, "quoi": quoi} for nom, quoi in TIMELINE_SCALES.items()],
            "dates": [
                {"precision": nom, "forme": forme} for nom, forme in DATE_PRECISIONS.items()
            ],
        },
        "formats_de_sortie": [
            {
                "extension": suffixe,
                "quoi": attributs["quoi"],
                "reserve": attributs["reserve"],
                "inserable_dans_office": attributs["office"],
                "demande_le_rendu": attributs["besoin_rendu"],
            }
            for suffixe, attributs in OUTPUT_FORMATS.items()
        ],
    }


__all__ = [
    "CHART_NOTES",
    "CHART_TYPES",
    "DATE_PRECISIONS",
    "FLOW_DIRECTIONS",
    "FLOW_SHAPES",
    "OUTPUT_FORMATS",
    "TIMELINE_SCALES",
    "catalog_summary",
    "check_chart_type",
    "check_flow_direction",
    "check_flow_shape",
    "check_output_suffix",
    "check_timeline_scale",
]
