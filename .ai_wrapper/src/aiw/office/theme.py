"""Lecture du theme d'un document Office : couleurs, polices, effets.

Le theme est la couche de style la plus haute et la seule que ni python-docx ni
python-pptx n'exposent. C'est pourtant lui qui decide : un style qui declare
`asciiTheme="minorHAnsi"` n'a pas de police propre, il a *celle du theme*.
Rendre son nom resolu sans dire d'ou il vient ferait ecrire une police en dur au
premier changement de charte.

Le meme fichier `theme1.xml` sert dans les trois formats -- c'est la partie la
plus portable d'OOXML -- d'ou un module unique.
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from .ns import local_name, qn
from .package import OoxmlPackage

#: Roles du jeu de couleurs, dans l'ordre ou Office les presente. Les noms
#: `dk1`/`lt1` designent le texte et le fond, pas « du sombre » et « du clair » :
#: en theme sombre, `lt1` est fonce. Le libelle le rappelle.
COLOR_ROLES: dict[str, str] = {
    "dk1": "texte 1",
    "lt1": "fond 1",
    "dk2": "texte 2",
    "lt2": "fond 2",
    "accent1": "accentuation 1",
    "accent2": "accentuation 2",
    "accent3": "accentuation 3",
    "accent4": "accentuation 4",
    "accent5": "accentuation 5",
    "accent6": "accentuation 6",
    "hlink": "lien hypertexte",
    "folHlink": "lien visite",
}


def theme_partnames(pkg: OoxmlPackage) -> list[str]:
    """Parties de theme du paquet, la principale d'abord.

    Une presentation en porte un par masque : citer « le » theme d'un deck a
    deux masques serait faux.
    """
    found: list[str] = []
    main = pkg.main_partname()
    for source in (main, *[r.partname or "" for r in pkg.rels(main).values() if r.partname]):
        if not source or not pkg.has(source):
            continue
        for rel in pkg.rels(source).values():
            if rel.reltype.endswith("/theme") and rel.partname and rel.partname not in found:
                found.append(rel.partname)
    return found


def read_theme(pkg: OoxmlPackage, partname: str) -> dict[str, Any]:
    """Couleurs, polices et jeux d'effets d'une partie de theme."""
    root = pkg.xml(partname)
    elements = root.find(qn("a:themeElements"))
    if elements is None:
        return {"partie": partname, "warnings": ["Theme sans `themeElements` : illisible."]}

    colors = elements.find(qn("a:clrScheme"))
    fonts = elements.find(qn("a:fontScheme"))
    formats = elements.find(qn("a:fmtScheme"))
    return {
        "partie": partname,
        "nom": str(root.get("name") or ""),
        "couleurs": _colors(colors),
        "polices": _fonts(fonts),
        "jeu_d_effets": str(formats.get("name") or "") if formats is not None else "",
    }


def _colors(scheme: etree._Element | None) -> dict[str, Any]:
    if scheme is None:
        return {}
    out: dict[str, Any] = {"jeu": str(scheme.get("name") or "")}
    for node in scheme:
        role = local_name(node.tag)
        if role not in COLOR_ROLES:
            continue
        out[role] = {"role": COLOR_ROLES[role], "valeur": _color_value(node)}
    return out


def _color_value(node: etree._Element) -> str:
    srgb = node.find(qn("a:srgbClr"))
    if srgb is not None:
        return f"#{str(srgb.get('val') or '').upper()}"
    system = node.find(qn("a:sysClr"))
    if system is not None:
        last = system.get("lastClr")
        # `lastClr` est la derniere valeur calculee par Office pour la couleur
        # systeme. Elle depend du systeme d'exploitation : la citer sans le dire
        # laisserait croire a une couleur figee dans le document.
        return f"#{str(last).upper()} (couleur systeme {system.get('val')})" if last else str(
            system.get("val") or ""
        )
    return "?"


def _fonts(scheme: etree._Element | None) -> dict[str, Any]:
    if scheme is None:
        return {}
    out: dict[str, Any] = {"jeu": str(scheme.get("name") or "")}
    for tag, key, role in (
        ("a:majorFont", "titres", "polices des titres (majorHAnsi)"),
        ("a:minorFont", "corps", "police du corps (minorHAnsi)"),
    ):
        node = scheme.find(qn(tag))
        if node is None:
            continue
        latin = node.find(qn("a:latin"))
        out[key] = {
            "role": role,
            "police": str(latin.get("typeface") or "") if latin is not None else "",
            "scripts": [
                {"script": str(f.get("script")), "police": str(f.get("typeface"))}
                for f in node.findall(qn("a:font"))
                if f.get("typeface")
            ][:6],
        }
    return out


__all__ = ["COLOR_ROLES", "read_theme", "theme_partnames"]
