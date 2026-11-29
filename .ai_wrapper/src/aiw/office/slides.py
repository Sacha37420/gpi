"""Masques, mises en page, espaces reserves et parcours des formes PowerPoint.

Trois choses que python-pptx ne fait pas et sans lesquelles un agent travaille a
l'aveugle sur une presentation.

**Le parcours des formes ne descend pas dans les groupes.** `slide.shapes`
n'itere que les enfants directs : une zone de texte placee dans un groupe est
invisible a la lecture, invisible au remplacement de texte, et -- le plus grave --
invisible au diff de l'apercu de validation. L'utilisateur approuve alors
« aucune modification visible » pour une modification bien reelle.

**Un espace reserve ne s'identifie pas de la meme facon a chaque etage.** Entre
une diapositive et sa mise en page, c'est l'`idx` qui apparie ; entre une mise en
page et son masque, c'est le `type`. Se tromper d'etage donne un appariement qui
« marche » sur le modele par defaut et part de travers sur un modele maison.

**Un espace reserve de contenu n'a pas toujours de `type` ecrit.** Une mise en
page « Titre et contenu » ecrit `<p:ph idx="1"/>` sans type ; le type par defaut
vaut alors `obj`. Chercher le corps par « ce qui n'est pas l'index 0 » -- la
tentation naturelle -- retient la legende d'une mise en page « Image avec
legende » a la place de son image, et le premier des deux corps d'une mise en
page « Deux contenus » en ignorant le second.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from pptx.presentation import Presentation as PresentationObject

from ..errors import DocumentError

#: Types d'espace reserve pouvant accueillir du corps de texte, par ordre de
#: preference. `obj` est le contenu generique, et c'est celui que les mises en
#: page courantes emploient **sans l'ecrire**.
BODY_TYPES = ("BODY", "OBJECT", "SUBTITLE")

#: Types qui designent un titre. `CENTER_TITLE` est celui d'une diapositive de
#: garde : l'oublier fait conclure « cette mise en page n'a pas de titre » sur
#: la mise en page qui n'est faite que pour cela.
TITLE_TYPES = ("TITLE", "CENTER_TITLE")

#: Libelles lisibles des types d'espace reserve.
PLACEHOLDER_LABELS: dict[str, str] = {
    "TITLE": "titre",
    "CENTER_TITLE": "titre centre",
    "SUBTITLE": "sous-titre",
    "BODY": "corps",
    "OBJECT": "contenu",
    "PICTURE": "image",
    "CHART": "graphique",
    "TABLE": "tableau",
    "BITMAP": "image clipart",
    "ORG_CHART": "organigramme",
    "MEDIA_CLIP": "media",
    "DATE": "date",
    "FOOTER": "pied",
    "SLIDE_NUMBER": "numero de diapositive",
    "HEADER": "en-tete",
    "SLIDE_IMAGE": "vignette de diapositive",
}


def safe_shapes(container: Any, *, where: str) -> list[Any]:
    """Formes d'un conteneur, avec un refus lisible sur une forme non geree.

    python-pptx ne connait pas `p:contentPart` -- une annotation a l'encre, par
    exemple -- et l'iteration leve alors un `AttributeError` nu, qui remonte a
    l'agent comme une erreur interne. Le message doit dire ce que le fichier
    contient, pas ou le code a bute.
    """
    try:
        return list(container.shapes)
    except AttributeError as exc:
        raise DocumentError(
            f"{where} contient une forme que la passerelle ne sait pas lire "
            f"(annotation a l'encre, ou objet d'une version recente de PowerPoint) : "
            f"{exc}. Les autres diapositives restent lisibles ; celle-ci ne l'est pas."
        ) from exc


def safe_shape_type(shape: Any) -> Any:
    """Type de forme, ou `None` si python-pptx ne sait pas le determiner.

    `Shape.shape_type` leve un `NotImplementedError` nu pour un `<p:sp>` sans
    geometrie reconnue (ni `prstGeom`, ni `custGeom`, ni `txBox`) -- un fichier
    issu d'un autre outil que PowerPoint le produit couramment.
    `GraphicFrame.shape_type` peut aussi rendre `None` (SmartArt). Dans les deux
    cas, `None` vaut mieux qu'une exception qui remonte a l'agent comme une
    erreur interne.
    """
    try:
        return shape.shape_type
    except NotImplementedError:
        return None


def walk_shapes(container: Any, *, where: str, prefix: str = "") -> Iterator[tuple[str, Any]]:
    """Toutes les formes, groupes traverses, avec leur chemin d'index.

    Le chemin (`"3.1.0"`) remplace l'index plat : il designe une forme sans
    ambiguite, y compris a l'interieur de deux niveaux de groupes.
    """
    for position, shape in enumerate(safe_shapes(container, where=where)):
        path = f"{prefix}{position}"
        yield path, shape
        if safe_shape_type(shape) is not None and _is_group(shape):
            yield from walk_shapes(shape, where=where, prefix=f"{path}.")


def _is_group(shape: Any) -> bool:
    # `has_text_frame` est faux sur un groupe, et `shapes` n'existe que sur lui :
    # c'est le seul test qui ne depende pas d'une enumeration.
    return hasattr(shape, "shapes") and not hasattr(shape, "text_frame")


def text_frames(prs: PresentationObject, *, include_notes: bool = True) -> list[Any]:
    """Tous les cadres de texte modifiables, groupes et notes compris.

    Les notes en font partie : un remplacement qui les ignore rend « aucune
    occurrence » sur un texte que l'utilisateur voit dans son fichier.
    """
    frames: list[Any] = []
    for index, slide in enumerate(prs.slides):
        for _path, shape in walk_shapes(slide, where=f"La diapositive {index}"):
            if getattr(shape, "has_text_frame", False):
                frames.append(shape.text_frame)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    for cell in row.cells:
                        frames.append(cell.text_frame)
        if include_notes and slide.has_notes_slide:
            cadre = slide.notes_slide.notes_text_frame
            if cadre is not None:
                frames.append(cadre)
    return frames


# -------------------------------------------------------- espaces reserves


def placeholder_type(shape: Any) -> str:
    """Nom du type d'espace reserve, ou chaine vide si la forme n'en est pas un."""
    try:
        if not shape.is_placeholder:
            return ""
        return str(shape.placeholder_format.type).split(" ")[0]
    except (AttributeError, ValueError, KeyError):
        return ""


def placeholder_index(shape: Any) -> int | None:
    try:
        return int(shape.placeholder_format.idx)
    except (AttributeError, TypeError, ValueError):
        return None


def find_title(container: Any) -> Any | None:
    """Espace reserve de titre, cherche **par son type** et non par son index.

    `shapes.title` de python-pptx ne teste que `idx == 0`. Une mise en page dont
    le titre porte un autre index rend alors `None`, et un corps porte a
    l'index 0 est rendu comme titre : les deux erreurs sont silencieuses et
    symetriques.
    """
    for _path, shape in walk_shapes(container, where="Cette diapositive"):
        if placeholder_type(shape) in TITLE_TYPES:
            return shape
    return None


def body_candidates(container: Any) -> list[Any]:
    """Espaces reserves pouvant accueillir du corps, dans l'ordre des `idx`.

    Une mise en page « Deux contenus » en rend deux, et c'est le renseignement
    qui manque : sans lui, le second est inatteignable.
    """
    trouves: list[tuple[int, Any]] = []
    for _path, shape in walk_shapes(container, where="Cette diapositive"):
        kind = placeholder_type(shape)
        if kind in BODY_TYPES and getattr(shape, "has_text_frame", False):
            trouves.append((placeholder_index(shape) or 0, shape))
    return [shape for _idx, shape in sorted(trouves, key=lambda item: item[0])]


def describe_placeholder(
    shape: Any,
    *,
    mesureur: Any = None,
    masque: Any = None,
    corps_points: float | None = None,
) -> dict[str, Any]:
    """Un espace reserve tel qu'un agent doit le voir pour le remplir.

    Avec un `mesureur`, rend en plus le **budget de texte** de cet emplacement.
    C'est le service que rend `figure_data_describe` du cote des figures, et que
    le §5.3 du lot reclame ici : *la limite se dit avant l'ecriture, pas apres le
    refus*. Un agent qui connait le budget ecrit la bonne longueur du premier
    coup, au lieu d'ecrire, d'etre refuse, et de raccourcir au juge.

    **Le mesureur se construit une fois et se passe**, jamais par appel : bâtir
    l'index des polices coute plusieurs secondes, et une mise en page ordinaire
    compte cinq emplacements.
    """
    kind = placeholder_type(shape)
    payload: dict[str, Any] = {
        "idx": placeholder_index(shape),
        "type": kind,
        "role": PLACEHOLDER_LABELS.get(kind, kind.lower() if kind else ""),
        "nom": str(getattr(shape, "name", "")),
        "accepte_du_texte": bool(getattr(shape, "has_text_frame", False)),
    }
    # La geometrie d'un espace reserve de mise en page se resout en remontant au
    # masque, et python-pptx leve un `KeyError` nu pour quelques types (en-tete,
    # vignette, formes verticales). Rendre `null` vaut mieux qu'une trace.
    try:
        payload["position_pouces"] = [
            round(int(shape.left) / 914400, 2) if shape.left is not None else None,
            round(int(shape.top) / 914400, 2) if shape.top is not None else None,
        ]
        payload["taille_pouces"] = [
            round(int(shape.width) / 914400, 2) if shape.width is not None else None,
            round(int(shape.height) / 914400, 2) if shape.height is not None else None,
        ]
    except Exception:  # noqa: BLE001 - geometrie non resolvable : on le dit
        payload["position_pouces"] = None
        payload["taille_pouces"] = None
        payload["note"] = (
            "Geometrie non resolvable : ce type d'espace reserve n'a pas "
            "d'equivalent dans le masque."
        )

    if mesureur is not None and payload["accepte_du_texte"]:
        payload["budget"] = _budget_de_placeholder(
            shape, mesureur, masque, corps_points, payload
        )
    return payload


def _budget_de_placeholder(
    shape: Any,
    mesureur: Any,
    masque: Any,
    corps_points: float | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Le budget d'un emplacement, ou l'`indisponible` qui dit pourquoi.

    Importe a l'interieur de la fonction : la metrique est un paquet a part, et
    ce module doit rester utilisable sans elle pour tout ce qui ne demande pas
    de budget.
    """
    from ..typo.budget import budget_de_cadre, budget_indisponible
    from .geometrie_texte import boite_de_forme, resoudre_niveaux, styles_de_corps

    kind = str(payload.get("type") or "")
    niveau: dict[str, Any] = {}
    if masque is not None:
        niveau = resoudre_niveaux(shape, kind, masque)[0]
    # `Mesureurs` choisit la police du theme selon le style (titres ou corps) ;
    # un `Mesureur` seul -- les tests -- sert pour tous les emplacements.
    if hasattr(mesureur, "pour"):
        mesureur = mesureur.pour(kind, niveau.get("police"), masque)

    if payload.get("taille_pouces") is None:
        return budget_indisponible(
            mesureur,
            corps_points or 0.0,
            motifs=[
                "Geometrie de l'espace reserve non resolvable : ce type n'a pas"
                f" d'equivalent dans le masque (idx {payload.get('idx')},"
                f" type {payload.get('type')})."
            ],
        )

    boite = boite_de_forme(shape)
    if boite is None:
        return budget_indisponible(
            mesureur,
            corps_points or 0.0,
            motifs=[
                "Marges internes du cadre non resolvables : l'heritage n'a pas pu"
                " etre remonte jusqu'au masque."
            ],
        )

    # Le corps se remonte **par le style de cet emplacement** : un titre herite
    # de `titleStyle`, pas de `bodyStyle`. Lire le bareme des puces pour tous
    # les emplacements donnait a un titre le corps d'une puce.
    taille = corps_points if corps_points is not None else niveau.get("corps_points")
    if taille is None:
        return budget_indisponible(
            mesureur,
            0.0,
            motifs=[
                "Corps non resolu : ni fourni, ni declare par l'emplacement, sa mise en"
                " page, son masque ou la presentation. Un budget calcule sur une taille"
                " supposee serait un chiffre sans source."
            ],
        )

    budget = budget_de_cadre(
        boite, mesureur, float(taille), interligne=float(niveau.get("interligne") or 1.0)
    )
    budget["corps_origine"] = (niveau.get("origines") or {}).get("corps_points", "fourni")
    if masque is not None and kind in BODY_TYPES:
        budget["par_niveau"] = styles_de_corps(masque)
    return budget


def describe_layouts(
    prs: PresentationObject, *, mesureur: Any = None
) -> list[dict[str, Any]]:
    """Masques et mises en page, avec leurs espaces reserves.

    C'est ce qui manque a l'inventaire actuel : le nom d'une mise en page ne dit
    pas ce qu'on peut y ecrire, ni sous quel `idx`.

    Avec un `mesureur`, chaque emplacement porte en plus son **budget de
    texte** -- combien de lignes et de signes il accepte, avec le regime qui l'a
    calcule. Le mesureur est construit **une fois** par l'appelant : l'index des
    polices coute plusieurs secondes, et une presentation ordinaire compte une
    cinquantaine d'emplacements.
    """
    masques: list[dict[str, Any]] = []
    for master_index, master in enumerate(prs.slide_masters):
        mises_en_page = []
        for index, layout in enumerate(master.slide_layouts):
            placeholders = [
                describe_placeholder(p, mesureur=mesureur, masque=master)
                for p in layout.placeholders
            ]
            mises_en_page.append(
                {
                    "index": index,
                    "index_global": _global_index(prs, layout),
                    "nom": str(layout.name),
                    "espaces_reserves": placeholders,
                    "titre_disponible": any(p["type"] in TITLE_TYPES for p in placeholders),
                    "corps_disponibles": [
                        p["idx"] for p in placeholders if p["type"] in BODY_TYPES
                    ],
                }
            )
        masques.append(
            {
                "index": master_index,
                "nom": str(master.name or f"masque {master_index + 1}"),
                "mises_en_page": mises_en_page,
            }
        )
    return masques


def _global_index(prs: PresentationObject, layout: Any) -> int | None:
    """Index de la mise en page dans `prs.slide_layouts`, s'il y figure.

    `prs.slide_layouts` ne voit que celles du **premier** masque. Sur une
    presentation a deux masques -- ce que produit une copie de diapositive avec
    transplantation -- la moitie des mises en page n'a pas d'index global, et
    c'est le renseignement a donner plutot qu'un numero faux.
    """
    for index, autre in enumerate(prs.slide_layouts):
        if autre.part is layout.part:
            return index
    return None
