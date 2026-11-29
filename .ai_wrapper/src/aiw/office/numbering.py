"""Lecture des listes numerotees et a puces d'un document Word.

`numbering.xml` est la piece manquante quand une liste « ne prend pas le bon
niveau » : un paragraphe ne porte qu'un couple `(numId, ilvl)`, et tout le reste
-- forme du numero, texte de la puce, retrait, redemarrage -- vit ici. python-docx
ne l'expose pas du tout ; sans cette lecture, appliquer un style de liste revient
a essayer au hasard.

La chaine est en deux temps et c'est la source de la confusion la plus courante :
un paragraphe designe un `w:num`, qui n'est qu'un alias pointant vers un
`w:abstractNum` -- la definition reelle, souvent partagee par plusieurs listes.
Modifier une definition abstraite change donc *toutes* les listes qui s'y
rattachent, et l'inventaire le dit en nommant les alias.
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from .ns import qn
from .package import OoxmlPackage

#: `w:numFmt` -> libelle. « bullet » n'est pas un format de nombre : c'est ce qui
#: distingue une liste a puces d'une liste numerotee, et l'inventaire doit le
#: montrer sans qu'on ait a le deduire.
NUMBER_FORMATS = {
    "bullet": "puce",
    "decimal": "1, 2, 3",
    "lowerLetter": "a, b, c",
    "upperLetter": "A, B, C",
    "lowerRoman": "i, ii, iii",
    "upperRoman": "I, II, III",
    "decimalZero": "01, 02, 03",
    "none": "aucun",
}

_TWIPS_PER_CM = 1440 / 2.54


def numbering_partname(pkg: OoxmlPackage) -> str | None:
    for rel in pkg.rels(pkg.main_partname()).values():
        if rel.reltype.endswith("/numbering") and rel.partname:
            return rel.partname
    return None


def read_numbering(pkg: OoxmlPackage) -> dict[str, Any]:
    """Definitions abstraites, alias, et niveaux de chaque liste."""
    partname = numbering_partname(pkg)
    if partname is None or not pkg.has(partname):
        return {"definitions": [], "alias": [], "warnings": []}
    root = pkg.xml(partname)

    aliases: list[dict[str, Any]] = []
    by_abstract: dict[str, list[int]] = {}
    for node in root.findall(qn("w:num")):
        num_id = _int(node.get(qn("w:numId")))
        abstract = _val(node.find(qn("w:abstractNumId")))
        overrides = len(node.findall(qn("w:lvlOverride")))
        if num_id is None:
            continue
        aliases.append(
            {
                "num_id": num_id,
                "definition": abstract,
                "niveaux_redefinis": overrides,
            }
        )
        if abstract is not None:
            by_abstract.setdefault(abstract, []).append(num_id)

    definitions = []
    for node in root.findall(qn("w:abstractNum")):
        abstract_id = str(node.get(qn("w:abstractNumId")) or "")
        used_by = sorted(by_abstract.get(abstract_id, []))
        definitions.append(
            {
                "id": abstract_id,
                "nom": _val(node.find(qn("w:name"))) or "",
                "type": _val(node.find(qn("w:multiLevelType"))) or "",
                "style_associe": _val(node.find(qn("w:numStyleLink")))
                or _val(node.find(qn("w:styleLink")))
                or None,
                "utilisee_par": used_by,
                "niveaux": [_level(lvl) for lvl in node.findall(qn("w:lvl"))],
            }
        )

    warnings = []
    orphelins = [a["num_id"] for a in aliases if a["definition"] is None]
    if orphelins:
        warnings.append(
            f"{len(orphelins)} alias de liste ne designent aucune definition : "
            f"num_id {', '.join(str(o) for o in orphelins[:8])}. Les paragraphes qui "
            "les portent s'afficheront sans numero."
        )
    partagees = [d for d in definitions if len(d["utilisee_par"]) > 1]
    if partagees:
        warnings.append(
            f"{len(partagees)} definition(s) sont partagees par plusieurs listes : "
            "modifier l'une d'elles change toutes les listes qui s'y rattachent."
        )
    return {"definitions": definitions, "alias": aliases, "warnings": warnings}


def _level(lvl: etree._Element) -> dict[str, Any]:
    ind = lvl.find(qn("w:pPr"))
    indent = ind.find(qn("w:ind")) if ind is not None else None
    fmt = _val(lvl.find(qn("w:numFmt"))) or ""
    return {
        "niveau": _int(lvl.get(qn("w:ilvl"))),
        "format": NUMBER_FORMATS.get(fmt, fmt),
        "format_brut": fmt,
        "gabarit": _val(lvl.find(qn("w:lvlText"))) or "",
        "depart": _int(_val(lvl.find(qn("w:start")))),
        "alignement": _val(lvl.find(qn("w:lvlJc"))) or "",
        "style_de_paragraphe": _val(lvl.find(qn("w:pStyle"))) or None,
        "retrait_gauche_cm": _cm(indent.get(qn("w:left"))) if indent is not None else None,
        "retrait_negatif_cm": _cm(indent.get(qn("w:hanging"))) if indent is not None else None,
    }


def _val(node: etree._Element | None) -> str | None:
    if node is None:
        return None
    value = node.get(qn("w:val"))
    return str(value) if value is not None else None


def _int(value: Any) -> int | None:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _cm(value: Any) -> float | None:
    number = _int(value)
    return round(number / _TWIPS_PER_CM, 2) if number is not None else None


__all__ = ["NUMBER_FORMATS", "numbering_partname", "read_numbering"]
