"""Modeles de mise en forme captures depuis un document source de meme type.

Un modele, ici, c'est la **couche de style** d'un document reel : ses styles, son
theme, ses numerotations, sa mise en page, ses en-tetes et ses pieds -- et rien
de son texte. Il se capture depuis un `.docx` ou un `.pptx` que l'utilisateur
designe, parce qu'une charte graphique ne se redecrit pas : elle existe deja dans
les documents de la maison, et toute tentative de la reecrire de memoire produit
un « presque pareil » que personne ne valide.

Deux emplois, et ils ne se confondent pas :

- **partir du modele** -- un document neuf, vide, deja a la charte ;
- **appliquer le modele** -- reposer la couche de style sur un document qui a
  deja son texte.

Le second est le plus utile et le plus dangereux. Un paragraphe qui porte le
style `Titre2` prend l'apparence du `Titre2` du modele ; un paragraphe dont le
style n'existe pas dans le modele **retombe silencieusement sur Normal**. C'est
pourquoi `style_coverage` est calcule et affiche *avant* la validation : le taux
de recouvrement est le seul chiffre qui dise si l'operation va reussir ou aplatir
le document.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from docx.oxml.ns import qn as wqn
from lxml import etree

from ..errors import DocumentError
from .ns import NS, qn
from .numbering import read_numbering
from .package import OoxmlPackage
from .styles import read_styles, styles_partname
from .theme import read_theme, theme_partnames

#: Sous-dossier du dossier autorise ou vivent les modeles, a cote des
#: sauvegardes et des telechargements. Ils appartiennent a l'utilisateur : ils
#: n'ont rien a faire dans un temporaire que la retention efface.
TEMPLATE_DIRNAME = ".aiw-templates"

#: Version du descripteur. Un modele capture par une version anterieure reste
#: lisible ; c'est ce numero qui permettra de le dire le jour ou le format bouge.
DESCRIPTOR_VERSION = 1

#: Parties transplantees par « appliquer le modele ». `settings.xml` en est
#: volontairement absent : il porte les rsid, la compatibilite et le suivi des
#: modifications du document *cible*, que le modele n'a aucune raison d'ecraser.
_STYLE_LAYER = (
    ("styles", "word/styles.xml"),
    ("numbering", "word/numbering.xml"),
    ("fontTable", "word/fontTable.xml"),
    ("theme", "word/theme/theme1.xml"),
)

_LAYER_CONTENT_TYPES = {
    "styles": "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml",
    "numbering": "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml",
    "fontTable": "application/vnd.openxmlformats-officedocument.wordprocessingml.fontTable+xml",
    "theme": "application/vnd.openxmlformats-officedocument.theme+xml",
}

_RT_PREFIX = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


# ------------------------------------------------------------------ capture


def capture_word(pkg: OoxmlPackage) -> tuple[OoxmlPackage, list[str]]:
    """Vide le corps d'un `.docx` en gardant toute sa couche de presentation.

    Ce qui reste : styles, theme, numerotations, mise en page de chaque section,
    en-tetes et pieds -- logos compris, puisqu'ils vivent dans les parties
    d'en-tete et non dans le corps. Ce qui part : le texte, les tableaux, et les
    figures qui n'etaient referencees que par le corps.
    """
    skeleton = OoxmlPackage.from_bytes(pkg.to_bytes())
    main = skeleton.main_partname()
    root = skeleton.xml(main)
    body = root.find(qn("w:body"))
    if body is None:
        raise DocumentError("Ce document n'a pas de corps : il n'est pas exploitable.")

    removed = 0
    sect = body.find(qn("w:sectPr"))
    for child in list(body):
        if child is sect:
            continue
        body.remove(child)
        removed += 1
    # Un corps vide n'est pas conforme : Word attend au moins un paragraphe.
    if sect is not None:
        sect.addprevious(etree.Element(qn("w:p")))
    else:
        etree.SubElement(body, qn("w:p"))
    skeleton.set_xml(main, root)

    notes = [f"{removed} bloc(s) de corps retires : le modele ne porte plus de texte."]
    notes += _drop_orphan_figures(skeleton, main)
    return skeleton, notes


def capture_pptx(pkg: OoxmlPackage) -> tuple[OoxmlPackage, list[str]]:
    """Retire les diapositives d'un `.pptx` en gardant masques et mises en page.

    C'est exactement ce qu'est un `.potx` : les masques, les mises en page, le
    theme, la taille de diapositive et les styles de tableau, sans une seule
    diapositive. Les images qui vivent dans un masque -- un bandeau, un logo --
    restent, parce qu'elles font partie de la charte.
    """
    skeleton = OoxmlPackage.from_bytes(pkg.to_bytes())
    main = skeleton.main_partname()
    root = skeleton.xml(main)
    rels = dict(skeleton.rels(main))

    lst = root.find(qn("p:sldIdLst"))
    removed = 0
    if lst is not None:
        for node in list(lst):
            rid = str(node.get(qn("r:id")) or "")
            rel = rels.pop(rid, None)
            lst.remove(node)
            removed += 1
            if rel and rel.partname:
                for child in skeleton.rels(rel.partname).values():
                    if child.partname and child.reltype.endswith("/notesSlide"):
                        skeleton.remove(child.partname)
                skeleton.remove(rel.partname)
    skeleton.set_xml(main, root)
    skeleton._write_rels(main, rels)

    return skeleton, [f"{removed} diapositive(s) retiree(s) : le modele est vide."]


#: Seules ces familles sont candidates a la suppression lors d'une capture. La
#: liste est **positive** et non une liste d'exceptions : une partie inconnue --
#: `stylesWithEffects.xml`, un `customXml` de charte, un `people.xml` -- doit
#: survivre par defaut. Un modele ampute d'une partie qu'on n'avait pas prevue
#: produit un document que Word repare, et la reparation ne se voit pas.
_DROPPABLE_KINDS = frozenset(
    {"image", "chart", "chartex", "diagramData", "diagramLayout", "diagramQuickStyle",
     "diagramColors", "diagramDrawing", "oleObject", "package", "video", "audio", "media"}
)


def _drop_orphan_figures(pkg: OoxmlPackage, main: str) -> list[str]:
    """Supprime les figures que plus rien ne reference dans la partie principale.

    **Une partie media est souvent partagee.** Word ne stocke qu'une copie d'une
    image inseree deux fois : le logo d'un en-tete et une illustration du corps
    peuvent etre le meme `image1.png`, chacun avec sa relation propre. Retirer la
    partie parce que le corps ne la reference plus casse alors l'en-tete -- et le
    modele produit ne s'ouvre plus du tout.
    """
    root = pkg.xml(main)
    prefix = "{" + NS["r"] + "}"
    used = {
        str(value)
        for node in root.iter()
        for key, value in node.attrib.items()
        if str(key).startswith(prefix)
    }
    #: Parties visees par une relation portee par une **autre** partie du paquet.
    ailleurs: set[str] = set()
    for autre in [""] + pkg.partnames():
        if autre == main:
            continue
        for rel in pkg.rels(autre).values():
            if rel.partname:
                ailleurs.add(rel.partname)

    rels = dict(pkg.rels(main))
    dropped: list[str] = []
    for rid, rel in list(rels.items()):
        if rid in used or rel.external or not rel.partname:
            continue
        if not any(rel.reltype.endswith(f"/{kind}") for kind in _DROPPABLE_KINDS):
            continue
        rels.pop(rid)
        if rel.partname in ailleurs:
            # La relation du corps part, la partie reste : elle sert encore.
            continue
        pkg.remove(rel.partname)
        dropped.append(rel.partname)
    if dropped:
        pkg._write_rels(main, rels)
        return [
            f"{len(dropped)} figure(s) du corps retiree(s) du modele : "
            + ", ".join(sorted(dropped)[:5])
            + ("..." if len(dropped) > 5 else "")
        ]
    return []


def describe_template(pkg: OoxmlPackage, *, kind: str) -> dict[str, Any]:
    """Descripteur lisible d'un modele : ce qu'il apporte, en clair."""
    themes = theme_partnames(pkg)
    payload: dict[str, Any] = {
        "version": DESCRIPTOR_VERSION,
        "type": kind,
        "capture_le": datetime.now().isoformat(timespec="seconds"),
        "themes": [read_theme(pkg, name) for name in themes[:3]],
    }
    if kind == "word":
        styles = read_styles(pkg)
        numbering = read_numbering(pkg)
        payload["styles"] = [
            {
                "id": s["id"],
                "nom": s["nom"],
                "type": s["type"],
                "base_sur": s["base_sur"],
                "dans_la_galerie": s["dans_la_galerie"],
            }
            for s in styles["styles"]
        ]
        payload["nombre_de_styles"] = len(styles["styles"])
        payload["listes"] = len(numbering["definitions"])
        payload["en_tetes"] = sum(
            1
            for rel in pkg.rels(pkg.main_partname()).values()
            if rel.reltype.endswith(("/header", "/footer"))
        )
    else:
        payload["masques"] = _pptx_masters(pkg)
        payload["taille_diapositive_pouces"] = _slide_size(pkg)
    return payload


def _pptx_masters(pkg: OoxmlPackage) -> list[dict[str, Any]]:
    masters: list[dict[str, Any]] = []
    main = pkg.main_partname()
    for rel in sorted(pkg.rels(main).values(), key=lambda r: r.id):
        if not rel.reltype.endswith("/slideMaster") or not rel.partname:
            continue
        layouts = []
        for child in sorted(pkg.rels(rel.partname).values(), key=lambda r: r.id):
            if child.reltype.endswith("/slideLayout") and child.partname:
                root = pkg.xml(child.partname)
                csld = root.find(qn("p:cSld"))
                layouts.append(
                    {
                        "partie": child.partname,
                        "nom": str(csld.get("name") or "") if csld is not None else "",
                        "type": str(root.get("type") or ""),
                    }
                )
        masters.append({"partie": rel.partname, "mises_en_page": layouts})
    return masters


def _slide_size(pkg: OoxmlPackage) -> list[float] | None:
    root = pkg.xml(pkg.main_partname())
    size = root.find(qn("p:sldSz"))
    if size is None:
        return None
    try:
        return [round(int(size.get("cx")) / 914400, 2), round(int(size.get("cy")) / 914400, 2)]
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------- application


def style_coverage(target: OoxmlPackage, template: OoxmlPackage) -> dict[str, Any]:
    """Ce que le modele couvre du document cible, en chiffres.

    Le taux de recouvrement est **le** renseignement a lire avant d'appliquer un
    modele : un style employe par la cible et absent du modele ne provoque aucune
    erreur, il retombe sur Normal. Un document a 60 % de recouvrement ressort
    aplati sans qu'aucun message ne l'ait dit.
    """
    used = _styles_used(target)
    available: set[str] = set()
    if styles_partname(template):
        available = {
            str(node.get(wqn("w:styleId")))
            for node in _styles_root(template).findall(qn("w:style"))
        }

    missing = sorted(s for s in used if s not in available)
    covered = len(used) - len(missing)
    rate = round(100 * covered / len(used), 1) if used else 100.0

    used_nums = _numbering_used(target)
    template_nums = {a["num_id"] for a in read_numbering(template)["alias"]}
    missing_nums = sorted(n for n in used_nums if n not in template_nums)

    warnings: list[str] = []
    if missing:
        warnings.append(
            f"{len(missing)} style(s) employes par le document n'existent pas dans le "
            f"modele : {', '.join(missing[:10])}"
            + ("..." if len(missing) > 10 else "")
            + ". Les paragraphes qui les portent retomberont sur le style Normal."
        )
    if missing_nums:
        warnings.append(
            f"{len(missing_nums)} liste(s) numerotees du document n'existent pas dans "
            f"le modele : num_id {', '.join(str(n) for n in missing_nums[:10])}. "
            "Leurs puces et leurs numeros disparaitront."
        )
    return {
        "styles_employes": len(used),
        "styles_couverts": covered,
        "taux_de_recouvrement_pct": rate,
        "styles_manquants": missing,
        "listes_employees": len(used_nums),
        "listes_manquantes": missing_nums,
        "warnings": warnings,
    }


def _styles_root(pkg: OoxmlPackage) -> etree._Element:
    partname = styles_partname(pkg)
    if partname is None or not pkg.has(partname):
        return etree.Element(qn("w:styles"))
    return pkg.xml(partname)


def _styles_used(pkg: OoxmlPackage) -> set[str]:
    """Identifiants de style effectivement portes par le contenu, partout."""
    used: set[str] = set()
    main = pkg.main_partname()
    parts = [main]
    for rel in pkg.rels(main).values():
        if rel.partname and rel.reltype.endswith(("/header", "/footer", "/footnotes", "/endnotes")):
            parts.append(rel.partname)
    for partname in parts:
        if not pkg.has(partname):
            continue
        root = pkg.xml(partname)
        for tag in ("w:pStyle", "w:rStyle", "w:tblStyle"):
            for node in root.iter(qn(tag)):
                value = node.get(qn("w:val"))
                if value:
                    used.add(str(value))
    return used


def _numbering_used(pkg: OoxmlPackage) -> set[int]:
    used: set[int] = set()
    main = pkg.main_partname()
    if not pkg.has(main):
        return used
    for node in pkg.xml(main).iter(qn("w:numId")):
        value = node.get(qn("w:val"))
        try:
            used.add(int(str(value)))
        except (TypeError, ValueError):
            continue
    return used


def apply_style_layer(target: OoxmlPackage, template: OoxmlPackage) -> dict[str, Any]:
    """Transplante styles, numerotations, polices et theme du modele vers la cible.

    Chaque partie est remplacee **en place** quand la cible en a deja une, et
    creee avec sa relation et son type de contenu quand elle n'en a pas : un
    document sans `numbering.xml` recoit celui du modele, sinon ses listes
    resteraient sans definition.
    """
    applied: list[str] = []
    skipped: list[str] = []
    for kind, default_partname in _STYLE_LAYER:
        source_part = _layer_part(template, kind)
        if source_part is None:
            skipped.append(kind)
            continue
        target_part = _layer_part(target, kind)
        data = template.read(source_part)
        if target_part is None:
            target_part = default_partname
            target.write(target_part, data)
            target.ensure_override(target_part, _LAYER_CONTENT_TYPES[kind])
            target.add_rel(target.main_partname(), f"{_RT_PREFIX}/{kind}", target_part)
        else:
            target.write(target_part, data)
        applied.append(kind)
    return {"parties_appliquees": applied, "parties_absentes_du_modele": skipped}


def _layer_part(pkg: OoxmlPackage, kind: str) -> str | None:
    for rel in pkg.rels(pkg.main_partname()).values():
        if rel.reltype.endswith(f"/{kind}") and rel.partname and pkg.has(rel.partname):
            return rel.partname
    return None


# ----------------------------------------------------------------- descripteur


def write_descriptor(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def read_descriptor(data: bytes) -> dict[str, Any]:
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DocumentError(
            f"Descripteur de modele illisible : {exc}. Recapture le modele."
        ) from exc


__all__ = [
    "DESCRIPTOR_VERSION",
    "TEMPLATE_DIRNAME",
    "apply_style_layer",
    "capture_pptx",
    "capture_word",
    "describe_template",
    "read_descriptor",
    "style_coverage",
    "write_descriptor",
]
