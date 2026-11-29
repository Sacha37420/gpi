"""Verification de coherence d'un paquet Office produit par la passerelle.

Ce module est le garde-fou d'ensemble. Chaque famille d'ecriture -- styles,
mise en page, figures, graphiques, modeles -- manipule des parties, des
relations et des types de contenu ; chacune est juste isolement, et **c'est leur
composition qui casse**. Une figure transplantee laisse un `rId` pendant, un
style ecrit range mal ses enfants, un modele applique retire une partie qu'une
autre reference encore : rien de tout cela ne leve d'exception. Word ouvre le
fichier « en le reparant », c'est-a-dire en supprimant ce qui cloche, sans le
dire a personne.

La verification porte donc sur les invariants que **personne d'autre ne verifie**
et qu'aucune bibliotheque n'impose :

1. tout `rId` employe dans le XML d'une partie est declare dans ses relations ;
2. toute relation interne vise une partie qui existe ;
3. toute partie a un type de contenu declare, par `Default` ou par `Override` ;
4. deux dessins d'une meme partie ne portent pas le meme identifiant ;
5. les elements dont le schema impose la place -- `w:sectPr` en dernier,
   `w:pPr` en premier -- y sont ;
6. le document se rouvre avec la bibliotheque de haut niveau.

Les manquements sont classes en **erreurs** -- le document sera repare ou refuse
-- et en **reserves** -- il s'ouvrira, mais quelque chose n'est pas propre.
Rendre les deux ensemble sans les distinguer ferait ignorer les premieres.
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .ns import NS, local_name, qn, relationship_kind
from .package import OoxmlPackage
from .schema import PML_SEQUENCES, is_ordered

#: Les sequences PresentationML, indexees par le **nom qualifie** de l'element
#: parent, pour un acces direct pendant le parcours de l'arbre.
_PML_PAR_TAG: dict[str, tuple[str, ...]] = {
    qn(tag): sequence for tag, sequence in PML_SEQUENCES.items()
}

#: Familles de relation qui designent une figure. Une relation de figure jamais
#: employee dans le XML est une reserve : le media pese pour rien.
_FIGURE_RELS = frozenset(
    {"image", "chart", "chartex", "diagramdata", "oleobject", "package", "video", "audio"}
)

#: Balise -> enfant qui doit venir en premier. Word ne signale pas un desordre :
#: il l'ignore, et la mise en forme disparait sans message.
_FIRST_CHILD = {
    qn("w:p"): qn("w:pPr"),
    qn("w:r"): qn("w:rPr"),
    qn("w:tc"): qn("w:tcPr"),
    qn("w:tr"): qn("w:trPr"),
    qn("w:tbl"): qn("w:tblPr"),
}


@dataclass(frozen=True)
class Issue:
    """Un manquement constate, avec de quoi le situer."""

    severity: str
    code: str
    part: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "gravite": self.severity,
            "code": self.code,
            "partie": self.part,
            "message": self.message,
        }


def verify_package(pkg: OoxmlPackage) -> list[Issue]:
    """Tous les invariants structurels, sur un paquet deja charge."""
    issues: list[Issue] = []
    issues += _check_content_types(pkg)
    issues += _check_relationships(pkg)
    issues += _check_drawing_ids(pkg)
    issues += _check_child_order(pkg)
    issues += _check_pml_child_order(pkg)
    issues += _check_drawing_shapes(pkg)
    issues += _check_reachable(pkg)
    return issues


def verify_file(path: Path | str, *, reopen: bool = True) -> dict[str, Any]:
    """Verifie un fichier sur disque et rend un compte rendu exploitable.

    `reopen` ajoute l'epreuve decisive : la bibliotheque de haut niveau
    accepte-t-elle le fichier ? Elle est plus severe que nos controles sur
    certains points et plus laxiste sur d'autres -- les deux ensemble valent
    mieux que l'un ou l'autre.
    """
    target = Path(path)
    pkg = OoxmlPackage.open(target)
    issues = verify_package(pkg)
    if reopen:
        issues += _check_reopen(target)

    erreurs = [i for i in issues if i.severity == "erreur"]
    reserves = [i for i in issues if i.severity == "reserve"]
    return {
        "fichier": target.name,
        "conforme": not erreurs,
        "erreurs": [i.to_dict() for i in erreurs],
        "reserves": [i.to_dict() for i in reserves],
        "parties": len(pkg.partnames()),
        "note": (
            "« conforme » signifie qu'aucun invariant structurel n'est enfreint."
            " Ce n'est pas une validation contre le schema XSD complet, que la"
            " passerelle n'embarque pas."
        ),
    }


# ------------------------------------------------------------------ controles


def _check_content_types(pkg: OoxmlPackage) -> list[Issue]:
    issues: list[Issue] = []
    for partname in pkg.partnames():
        if not pkg.content_type(partname):
            issues.append(
                Issue(
                    "erreur",
                    "type_de_contenu_manquant",
                    partname,
                    f"Aucun type de contenu declare pour {partname} : ni `Default` pour "
                    f"l'extension .{posixpath.splitext(partname)[1].lstrip('.')}, ni "
                    "`Override` pour cette partie. Office refusera d'ouvrir le fichier.",
                )
            )
    return issues


def _check_relationships(pkg: OoxmlPackage) -> list[Issue]:
    issues: list[Issue] = []
    prefix = "{" + NS["r"] + "}"
    for partname in pkg.partnames():
        if not _is_xml(pkg, partname):
            continue
        rels = pkg.rels(partname)
        try:
            root = pkg.xml(partname)
        except Exception:  # noqa: BLE001 - un XML illisible est signale plus bas
            issues.append(
                Issue("erreur", "xml_illisible", partname, f"{partname} n'est pas du XML valide.")
            )
            continue

        used: set[str] = set()
        for node in root.iter():
            if not isinstance(node.tag, str):
                continue
            for key, value in node.attrib.items():
                name = str(key)
                if not value or (not name.startswith(prefix) and name != qn("o:relid")):
                    continue
                used.add(str(value))
                if str(value) not in rels:
                    issues.append(
                        Issue(
                            "erreur",
                            "relation_pendante",
                            partname,
                            f"<{local_name(node.tag)}> emploie {value} dans {partname}, "
                            "qui ne declare pas cette relation. La figure ou le lien "
                            "correspondant sera supprime a l'ouverture.",
                        )
                    )

        for rid, rel in rels.items():
            if rel.external or not rel.partname:
                continue
            if not pkg.has(rel.partname):
                issues.append(
                    Issue(
                        "erreur",
                        "partie_absente",
                        partname,
                        f"{rid} vise {rel.partname}, absente du document.",
                    )
                )
            elif rid not in used and relationship_kind(rel.reltype) in _FIGURE_RELS:
                issues.append(
                    Issue(
                        "reserve",
                        "figure_orpheline",
                        partname,
                        f"{rid} designe {rel.partname} ({relationship_kind(rel.reltype)}) "
                        "mais aucun element du XML ne l'emploie : le document porte ce "
                        "media sans l'afficher.",
                    )
                )
    return issues


def _check_drawing_ids(pkg: OoxmlPackage) -> list[Issue]:
    """Deux dessins de meme identifiant dans une partie : Word en perd un."""
    issues: list[Issue] = []
    for partname in pkg.partnames():
        if not _is_xml(pkg, partname):
            continue
        try:
            root = pkg.xml(partname)
        except Exception:  # noqa: BLE001 - deja signale par le controle precedent
            continue
        for tag, label in ((("docPr",), "wp:docPr"), (("cNvPr",), "cNvPr")):
            seen: dict[str, int] = {}
            for node in root.iter():
                if not isinstance(node.tag, str) or local_name(node.tag) not in tag:
                    continue
                identifier = str(node.get("id") or "")
                # `pic:cNvPr id="0"` est ce que python-docx ecrit pour **chaque**
                # image ("Word doesn't seem to use this, but does not omit it").
                # Le compter en double signalerait un defaut sur un document
                # parfaitement sain -- et une reserve systematique sur un cas
                # normal apprend a ignorer les reserves.
                if identifier == "0" and node.tag == qn("pic:cNvPr"):
                    continue
                if identifier:
                    seen[identifier] = seen.get(identifier, 0) + 1
            doubles = sorted(k for k, v in seen.items() if v > 1)
            if doubles:
                issues.append(
                    Issue(
                        "erreur" if label == "wp:docPr" else "reserve",
                        "identifiant_de_dessin_duplique",
                        partname,
                        f"{len(doubles)} identifiant(s) {label} en double dans "
                        f"{partname} : {', '.join(doubles[:8])}. Word ne garde qu'un "
                        "dessin par identifiant.",
                    )
                )
    return issues


def _check_child_order(pkg: OoxmlPackage) -> list[Issue]:
    issues: list[Issue] = []
    for partname in pkg.partnames():
        if not _is_xml(pkg, partname) or "/word/" not in f"/{partname}":
            continue
        try:
            root = pkg.xml(partname)
        except Exception:  # noqa: BLE001 - deja signale
            continue

        body = root.find(qn("w:body"))
        if body is not None and len(body):
            sect = body.find(qn("w:sectPr"))
            if sect is not None and body[-1] is not sect:
                issues.append(
                    Issue(
                        "erreur",
                        "sectpr_mal_place",
                        partname,
                        "`w:sectPr` n'est pas le dernier enfant de `w:body` : la mise "
                        "en page de la derniere section sera perdue.",
                    )
                )

        misplaced: dict[str, int] = {}
        for node in root.iter():
            if not isinstance(node.tag, str) or node.tag not in _FIRST_CHILD:
                continue
            expected = _FIRST_CHILD[node.tag]
            children = [c.tag for c in node if isinstance(c.tag, str)]
            if expected in children and children[0] != expected:
                key = local_name(expected)
                misplaced[key] = misplaced.get(key, 0) + 1
        for tag, count in sorted(misplaced.items()):
            issues.append(
                Issue(
                    "erreur",
                    "enfant_mal_place",
                    partname,
                    f"{count} element(s) `{tag}` ne sont pas en premiere position dans "
                    "leur parent. Word ignore une propriete mal placee, sans message : "
                    "la mise en forme disparait silencieusement.",
                )
            )
    return issues


def _check_pml_child_order(pkg: OoxmlPackage) -> list[Issue]:
    """L'ordre des enfants cote PresentationML.

    **Ce controle n'existait pas, et son absence etait le trou le plus large de
    ce module.** `_check_child_order` s'enferme dans les parties `/word/` : une
    diapositive dont le `p:bg` est pose apres `p:spTree`, ou dont la
    `p:transition` suit le `p:timing`, traversait `office_verify` en rendant
    **zero manquement**.

    Le pire n'est pas qu'il passait : c'est qu'il passait **partout ailleurs
    aussi**. python-pptx relit un `p:bg` mal place sans broncher et
    `slide.background.fill.type` rend la bonne valeur -- la relecture ne revele
    donc rien. Le seul temoin possible etait PowerPoint, et il ne parle pas : il
    repare a l'ouverture, en silence.

    Gravite **erreur** et non reserve : une reserve se lit et s'ignore, or c'est
    exactement le defaut dont on vient d'etablir qu'aucun autre temoin n'existe.
    """
    issues: list[Issue] = []
    for partname in pkg.partnames():
        if not _is_xml(pkg, partname) or "/ppt/" not in f"/{partname}":
            continue
        try:
            root = pkg.xml(partname)
        except Exception:  # noqa: BLE001 - deja signale
            continue

        for noeud in root.iter():
            if not isinstance(noeud.tag, str):
                continue
            attendu = _PML_PAR_TAG.get(noeud.tag)
            if attendu is None:
                continue
            if is_ordered(noeud, attendu):
                continue
            rang = {qn(tag): position for position, tag in enumerate(attendu)}
            lus = [local_name(c.tag) for c in noeud if c.tag in rang]
            issues.append(
                Issue(
                    "erreur",
                    "enfant_mal_place",
                    partname,
                    f"Les enfants de `{local_name(noeud.tag)}` ne suivent pas l'ordre "
                    f"impose par le schema : {', '.join(lus)}. Attendu : "
                    f"{' , '.join(attendu)}. PowerPoint ouvre le fichier en reparant, "
                    "sans message -- l'element deplace peut disparaitre.",
                )
            )
    return issues


def _check_drawing_shapes(pkg: OoxmlPackage) -> list[Issue]:
    """Les deux formes d'image, et ce qui les distingue vraiment.

    PresentationML et DrawingML decrivent l'image avec les memes balises sous
    deux espaces de noms -- d'ou la tentation de transposer l'une en l'autre en
    renommant. Une seule difference casse tout : `p:nvPicPr` **exige** un
    `p:nvPr`, et `pic:nvPicPr` n'en admet aucun. Aucune des deux bibliotheques ne
    le signale a l'enregistrement, et la premiere ne le signale meme pas a la
    relecture.
    """
    issues: list[Issue] = []
    for partname in pkg.partnames():
        if not _is_xml(pkg, partname):
            continue
        try:
            root = pkg.xml(partname)
        except Exception:  # noqa: BLE001 - deja signale
            continue
        for node in root.iter(qn("p:nvPicPr")):
            if node.find(qn("p:nvPr")) is None:
                issues.append(
                    Issue(
                        "erreur",
                        "nvpr_manquant",
                        partname,
                        "Un `p:nvPicPr` ne porte pas de `p:nvPr`, que PresentationML "
                        "rend obligatoire. La forme se relit, mais toute lecture de "
                        "ses proprietes non visuelles echoue.",
                    )
                )
        for node in root.iter(qn("pic:nvPicPr")):
            if node.find(qn("pic:nvPr")) is not None:
                issues.append(
                    Issue(
                        "erreur",
                        "nvpr_en_trop",
                        partname,
                        "Un `pic:nvPicPr` porte un `pic:nvPr`, qui n'existe pas en "
                        "DrawingML. C'est la trace d'une image de diapositive "
                        "transposee sans nettoyage : Word supprimera la figure.",
                    )
                )
        for node in root.iter(qn("a:graphicData")):
            if not (node.get("uri") or "").strip():
                issues.append(
                    Issue(
                        "erreur",
                        "graphicdata_sans_uri",
                        partname,
                        "Un `a:graphicData` n'a pas d'`uri` : rien ne dit quelle sorte "
                        "de figure il porte, et elle ne s'affichera pas.",
                    )
                )
    return issues


def _check_reachable(pkg: OoxmlPackage) -> list[Issue]:
    """Parties qu'aucun chemin de relations n'atteint depuis la racine du paquet.

    Une partie inatteignable pese sans rien afficher. C'est ce que laisse une
    suppression de diapositive incomplete ou une capture de modele qui retire une
    partie sans retirer sa relation.
    """
    atteintes: set[str] = set()
    a_visiter = [""]
    while a_visiter:
        source = a_visiter.pop()
        for rel in pkg.rels(source).values():
            if rel.external or not rel.partname or rel.partname in atteintes:
                continue
            atteintes.add(rel.partname)
            a_visiter.append(rel.partname)

    orphelines = sorted(set(pkg.partnames()) - atteintes)
    if not orphelines:
        return []
    return [
        Issue(
            "reserve",
            "partie_inatteignable",
            orphelines[0],
            f"{len(orphelines)} partie(s) ne sont atteintes par aucune relation : "
            + ", ".join(orphelines[:6])
            + ("..." if len(orphelines) > 6 else "")
            + ". Elles alourdissent le fichier sans rien y afficher.",
        )
    ]


def _check_reopen(path: Path) -> list[Issue]:
    suffix = path.suffix.lower()
    try:
        if suffix == ".docx":
            from docx import Document

            Document(str(path))
        elif suffix == ".pptx":
            from pptx import Presentation

            Presentation(str(path))
        else:
            return []
    except Exception as exc:  # noqa: BLE001 - toute defaillance est un resultat
        return [
            Issue(
                "erreur",
                "reouverture_impossible",
                path.name,
                f"La bibliotheque de haut niveau refuse le fichier produit : "
                f"{type(exc).__name__}: {exc}",
            )
        ]
    return []


def _is_xml(pkg: OoxmlPackage, partname: str) -> bool:
    if pkg.content_type(partname).endswith("+xml"):
        return True
    return posixpath.splitext(partname)[1].lower() == ".xml"


def assert_conform(path: Path | str) -> None:
    """Leve si le fichier enfreint un invariant. Destine aux tests.

    Le message porte les manquements, pas seulement leur nombre : un echec de
    test qui dit « 3 erreurs » oblige a relancer a la main pour savoir
    lesquelles.
    """
    report = verify_file(path)
    if report["conforme"]:
        return
    lignes = [f"{i['code']} [{i['partie']}] {i['message']}" for i in report["erreurs"]]
    raise AssertionError(
        f"{report['fichier']} enfreint {len(lignes)} invariant(s) :\n  " + "\n  ".join(lignes)
    )


__all__ = ["Issue", "assert_conform", "verify_file", "verify_package"]
