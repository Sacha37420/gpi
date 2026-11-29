"""Inventaire, extraction et transplantation des figures d'un document Office.

« Figure » designe ici tout ce qu'un document affiche et qui n'est pas du texte :
image matricielle ou vectorielle, graphique, SmartArt, modele 3D, objet
embarque, video, son. Les deux bibliotheques de haut niveau n'en voient qu'une
partie -- python-docx ne connait que l'image en ligne, python-pptx l'image et le
graphique -- et surtout, elles ne savent en *deplacer* aucune d'un document a
l'autre.

**L'inventaire part des relations, pas du XML.** Un document declare dans ses
`_rels` tout ce qu'il embarque ; c'est exhaustif par construction. La lecture du
XML vient ensuite, pour attacher a chaque figure son nom, son texte de
remplacement, sa taille et sa place. Une figure dont le XML n'est pas compris
apparait quand meme, marquee comme non localisee : l'inverse -- partir du XML --
ferait disparaitre en silence tout ce que la passerelle ne sait pas lire.

**Deux regroupements que l'inventaire brut manquerait.** Un SVG est stocke deux
fois (le vecteur et sa vignette matricielle de repli) et un modele 3D aussi (le
modele et sa vue de face) : comptes separement, ils donneraient deux figures la
ou l'utilisateur n'en voit qu'une. Le regroupement se fait sur l'ancre commune,
pas sur une heuristique de nom.
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from ..errors import DocumentError
from .ns import (
    MODEL_3D_SUFFIXES,
    NS,
    WRITABLE_MEDIA_CONTENT_TYPES,
    local_name,
    qn,
    relationship_kind,
)
from .package import OoxmlPackage, Relationship

#: Balises qui delimitent une figure. `mc:AlternateContent` prime sur les autres :
#: il porte a la fois la version moderne et sa reprise VML, qui referencent le
#: meme media et ne doivent compter que pour une figure.
_ANCHOR_TAGS = frozenset(
    {
        qn("mc:AlternateContent"),
        qn("w:drawing"),
        qn("w:object"),
        qn("w:pict"),
        qn("p:pic"),
        qn("p:graphicFrame"),
        qn("a:graphicFrame"),
        qn("p:sp"),
        qn("p:cxnSp"),
        qn("p:bg"),
    }
)

#: Ancres qui ne portent, par construction, qu'**une seule** figure. Seules
#: celles-la autorisent le regroupement d'un SVG avec sa vignette ou d'un modele
#: 3D avec sa vue de face : sur une forme quelconque, deux images peuvent
#: coexister sans rapport l'une avec l'autre.
_SINGLE_FIGURE_ANCHORS = frozenset(
    {qn("w:drawing"), qn("p:pic"), qn("mc:AlternateContent")}
)

#: Types de relation qui designent une figure, par leur dernier segment.
_FIGURE_KINDS: dict[str, str] = {
    "image": "image",
    "chart": "graphique",
    "chartex": "graphique",
    "diagramdata": "smartart",
    "oleobject": "objet_ole",
    "package": "paquet_embarque",
    "video": "video",
    "media": "video",
    "audio": "son",
    "model3d": "modele_3d",
}

#: Segments qui accompagnent une figure sans en etre une : la mise en page, le
#: style et les couleurs d'un SmartArt suivent ses donnees.
_COMPANION_KINDS = frozenset({"diagramlayout", "diagramquickstyle", "diagramcolors", "diagramdrawing"})


@dataclass
class Figure:
    """Une figure telle que l'inventaire la rend."""

    index: int
    kind: str
    host: str
    host_label: str
    rel_id: str
    partname: str | None
    content_type: str
    size_bytes: int | None
    name: str = ""
    description: str = ""
    width_emu: int | None = None
    height_emu: int | None = None
    located: bool = False
    companions: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self, *, pixels: tuple[int, int] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "index": self.index,
            "type": self.kind,
            "emplacement": self.host_label,
            "partie_hote": self.host,
            "rel_id": self.rel_id,
            "partie": self.partname,
            "type_mime": self.content_type,
            "taille_octets": self.size_bytes,
            "nom": self.name,
            "texte_de_remplacement": self.description,
            "localisee": self.located,
        }
        if self.width_emu and self.height_emu:
            payload["affichee_pouces"] = [
                round(self.width_emu / 914400, 3),
                round(self.height_emu / 914400, 3),
            ]
        if pixels:
            payload["pixels"] = list(pixels)
        if self.companions:
            payload["parties_associees"] = self.companions
        if self.warnings:
            payload["warnings"] = self.warnings
        return payload


# --------------------------------------------------------------------- hotes


def word_hosts(pkg: OoxmlPackage) -> list[tuple[str, str]]:
    """Parties d'un `.docx` susceptibles de porter une figure, avec leur libelle.

    Le corps, mais aussi les en-tetes, les pieds, les notes et les commentaires :
    un logo de charte graphique ne vit jamais dans `document.xml`.
    """
    main = pkg.main_partname()
    hosts = [(main, "corps du document")]
    labels = {
        "header": "en-tete",
        "footer": "pied de page",
        "footnotes": "notes de bas de page",
        "endnotes": "notes de fin",
        "comments": "commentaires",
    }
    counters: dict[str, int] = {}
    for rel in sorted(pkg.rels(main).values(), key=lambda r: r.id):
        kind = relationship_kind(rel.reltype)
        if kind not in labels or not rel.partname:
            continue
        counters[kind] = counters.get(kind, 0) + 1
        suffix = f" {counters[kind]}" if kind in ("header", "footer") else ""
        hosts.append((rel.partname, f"{labels[kind]}{suffix}"))
    return hosts


def pptx_hosts(pkg: OoxmlPackage) -> list[tuple[str, str]]:
    """Parties d'un `.pptx` susceptibles de porter une figure.

    Les diapositives d'abord, dans l'ordre de la presentation et non dans celui
    des noms de fichiers -- `slide10.xml` precede `slide2.xml` dans un tri
    alphabetique, et l'index affiche serait alors faux.
    """
    hosts: list[tuple[str, str]] = []
    main = pkg.main_partname()
    for index, partname in enumerate(slide_partnames(pkg)):
        hosts.append((partname, f"diapositive {index}"))
        for rel in pkg.rels(partname).values():
            if relationship_kind(rel.reltype) == "notesslide" and rel.partname:
                hosts.append((rel.partname, f"notes de la diapositive {index}"))
    for rel in sorted(pkg.rels(main).values(), key=lambda r: r.id):
        kind = relationship_kind(rel.reltype)
        if kind == "slidemaster" and rel.partname:
            hosts.append((rel.partname, f"masque {posixpath.basename(rel.partname)}"))
            for child in sorted(pkg.rels(rel.partname).values(), key=lambda r: r.id):
                if relationship_kind(child.reltype) == "slidelayout" and child.partname:
                    hosts.append(
                        (child.partname, f"mise en page {posixpath.basename(child.partname)}")
                    )
    # Un `dict` sur les noms de partie : une mise en page partagee par deux
    # masques ne doit pas faire compter ses figures deux fois.
    unique: dict[str, str] = {}
    for partname, label in hosts:
        unique.setdefault(partname, label)
    return list(unique.items())


def slide_partnames(pkg: OoxmlPackage) -> list[str]:
    """Diapositives dans l'ordre de la presentation."""
    main = pkg.main_partname()
    root = pkg.xml(main)
    rels = pkg.rels(main)
    order: list[str] = []
    lst = root.find(qn("p:sldIdLst"))
    if lst is None:
        return order
    for node in lst.findall(qn("p:sldId")):
        rid = node.get(qn("r:id"))
        rel = rels.get(str(rid))
        if rel and rel.partname:
            order.append(rel.partname)
    return order


# ----------------------------------------------------------------- inventaire


def inventory(pkg: OoxmlPackage, hosts: list[tuple[str, str]]) -> list[Figure]:
    """Toutes les figures des parties donnees, regroupees et numerotees."""
    figures: list[Figure] = []
    for host, label in hosts:
        if not pkg.has(host):
            continue
        figures.extend(_host_figures(pkg, host, label))
    for position, figure in enumerate(figures):
        figure.index = position
    return figures


def _host_figures(pkg: OoxmlPackage, host: str, label: str) -> list[Figure]:
    """Figures d'une partie : une par **ancre**, plus les relations orphelines.

    Compter par relation semblait plus sur -- les relations sont exhaustives par
    construction -- mais rend faux le cas courant : Word ne cree **qu'une**
    partie media pour deux insertions de la meme image, et les deux dessins
    partagent alors le meme `rId`. Un inventaire par relation en rend une seule
    figure, avec le nom et le texte de remplacement du premier dessin.

    L'exhaustivite est preservee autrement : ce qui est declare dans les
    relations et n'apparait dans aucune ancre est rendu quand meme, marque comme
    non localise.
    """
    rels = pkg.rels(host)
    figures: list[Figure] = []
    consommes: set[str] = set()

    for anchor in _anchors(pkg, host):
        principaux, absorbes = _anchor_figures(anchor, rels)
        consommes |= set(anchor["rids"])
        for rid in principaux:
            figures.append(
                _build_figure(pkg, host, label, rels[rid], rid, anchor, absorbes, rels)
            )

    for rid, rel in rels.items():
        if rid in consommes or _classify(rel) is None:
            continue
        figure = _build_figure(pkg, host, label, rel, rid, None, set(), rels)
        figure.warnings.append(
            "Reference presente dans les relations mais introuvable dans le XML de "
            "la partie : figure orpheline, ou portee par une construction que la "
            "passerelle ne sait pas lire. Elle reste extractible."
        )
        figures.append(figure)
    return figures


def _anchor_figures(
    anchor: dict[str, Any], rels: dict[str, Relationship]
) -> tuple[list[str], set[str]]:
    """`(rId principaux, rId absorbes)` pour une ancre.

    Un SVG absorbe la vignette matricielle qui lui sert de repli, un modele 3D la
    vue de face qui le represente : comptes separement, ils donneraient deux
    figures la ou l'utilisateur n'en voit qu'une. Le regroupement ne vaut que sur
    une ancre qui **est** une figure -- une forme quelconque peut porter deux
    images sans rapport, et les absorber en ferait disparaitre une.
    """
    classes = [
        (rid, rels[rid], _classify(rels[rid]))
        for rid in anchor["rids"]
        if rid in rels and _classify(rels[rid]) is not None
    ]
    absorbes: set[str] = set()
    if anchor["element"].tag in _SINGLE_FIGURE_ANCHORS:
        for rid, rel, kind in classes:
            if kind == "modele_3d":
                absorbes |= {r for r, _, k in classes if r != rid and k == "image"}
            elif kind == "image" and _suffix(rel) == ".svg":
                absorbes |= {
                    r
                    for r, other, k in classes
                    if r != rid and k == "image" and _suffix(other) != ".svg"
                }
    return [rid for rid, _, _ in classes if rid not in absorbes], absorbes


def _build_figure(
    pkg: OoxmlPackage,
    host: str,
    label: str,
    rel: Relationship,
    rid: str,
    anchor: dict[str, Any] | None,
    absorbes: set[str],
    rels: dict[str, Relationship],
) -> Figure:
    kind = _classify(rel) or "inconnu"
    partname = rel.partname
    if kind == "image" and _suffix(rel) == ".svg":
        kind = "image_svg"
    elif kind == "image" and _suffix(rel) in (".emf", ".wmf"):
        kind = "image_vectorielle"

    figure = Figure(
        index=0,
        kind=kind,
        host=host,
        host_label=label,
        rel_id=rid,
        partname=partname,
        content_type=pkg.content_type(partname) if partname else "",
        size_bytes=len(pkg.parts[partname]) if partname and partname in pkg.parts else None,
        located=anchor is not None,
    )
    if rel.external:
        figure.partname = None
        figure.warnings.append(
            f"Figure liee et non embarquee : {rel.target}. Le document ne la contient "
            "pas ; elle ne peut etre ni extraite ni copiee."
        )
    if anchor is None:
        return figure

    figure.name = anchor["name"]
    figure.description = anchor["description"]
    figure.width_emu = anchor["cx"]
    figure.height_emu = anchor["cy"]
    for other_rid in anchor["rids"]:
        other = rels.get(other_rid)
        if other_rid == rid or other is None or not other.partname:
            continue
        if other_rid in absorbes or relationship_kind(other.reltype) in _COMPANION_KINDS:
            figure.companions.append(
                {
                    "role": relationship_kind(other.reltype),
                    "partie": other.partname,
                    "taille_octets": len(pkg.parts.get(other.partname, b"")) or None,
                }
            )
    return figure


def _classify(rel: Relationship) -> str | None:
    kind = relationship_kind(rel.reltype)
    suffix = _suffix(rel)
    if suffix in MODEL_3D_SUFFIXES or "model3d" in kind:
        return "modele_3d"
    return _FIGURE_KINDS.get(kind)


def _suffix(rel: Relationship) -> str:
    return posixpath.splitext(rel.partname or rel.target)[1].lower()


def _anchors(pkg: OoxmlPackage, host: str) -> list[dict[str, Any]]:
    """Ancres du XML d'une partie, avec les `rId` qu'elles portent."""
    root = pkg.xml(host)
    groups: dict[int, dict[str, Any]] = {}
    for element in root.iter():
        rids = _rids_of(element)
        if not rids:
            continue
        anchor = _anchor_of(element)
        if anchor is None:
            continue
        entry = groups.setdefault(
            id(anchor),
            {"element": anchor, "rids": [], "name": "", "description": "", "cx": None, "cy": None},
        )
        for rid in rids:
            if rid not in entry["rids"]:
                entry["rids"].append(rid)
    for entry in groups.values():
        _describe_anchor(entry)
    return list(groups.values())


def _rids_of(element: etree._Element) -> list[str]:
    """Identifiants de relation portes par un element, `o:relid` (VML) compris."""
    prefix = "{" + NS["r"] + "}"
    found = [str(v) for k, v in element.attrib.items() if str(k).startswith(prefix) and v]
    vml = element.get(qn("o:relid"))
    if vml:
        found.append(str(vml))
    return found


def _anchor_of(element: etree._Element) -> etree._Element | None:
    nearest: etree._Element | None = None
    alternate: etree._Element | None = None
    node: etree._Element | None = element
    while node is not None:
        if node.tag in _ANCHOR_TAGS:
            if node.tag == qn("mc:AlternateContent"):
                alternate = node
            elif nearest is None:
                nearest = node
        node = node.getparent()
    # Surtout pas `alternate or nearest` : un element lxml sans enfant est faux
    # au sens booleen, et lxml previent qu'il rendra toujours vrai un jour. Le
    # test doit porter sur l'existence, pas sur la verite.
    return alternate if alternate is not None else nearest


def _describe_anchor(entry: dict[str, Any]) -> None:
    anchor = entry["element"]
    for node in anchor.iter():
        tag = local_name(node.tag)
        if tag in ("docPr", "cNvPr"):
            # Deux gardes distinctes : un `wp:docPr` peut porter un texte de
            # remplacement et un nom vide. Une garde unique sur le nom laisserait
            # alors passer la description au `pic:cNvPr` suivant, qui n'en a pas
            # -- et l'accessibilite du document disparaitrait en silence.
            if not entry["name"]:
                entry["name"] = str(node.get("name") or "")
            if not entry["description"]:
                entry["description"] = str(node.get("descr") or node.get("title") or "")
        elif tag == "extent" and entry["cx"] is None:
            entry["cx"] = _int(node.get("cx"))
            entry["cy"] = _int(node.get("cy"))
        elif tag == "ext" and entry["cx"] is None and node.getparent() is not None:
            if local_name(node.getparent().tag) == "xfrm":
                entry["cx"] = _int(node.get("cx"))
                entry["cy"] = _int(node.get("cy"))


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------- extraction


def suggested_filename(figure: Figure) -> str:
    """Nom de fichier propose pour une extraction, extension comprise."""
    if not figure.partname:
        raise DocumentError("Cette figure n'est pas embarquee dans le document.")
    base = posixpath.splitext(posixpath.basename(figure.partname))[0]
    suffix = posixpath.splitext(figure.partname)[1]
    if not suffix:
        suffix = _suffix_for(figure.content_type)
    label = (figure.name or base).strip() or base
    safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in label).strip() or base
    return f"{safe}{suffix}"


def _suffix_for(content_type: str) -> str:
    for suffix, mime in WRITABLE_MEDIA_CONTENT_TYPES.items():
        if mime == content_type:
            return suffix
    return ".bin"


def pixel_size(data: bytes) -> tuple[int, int] | None:
    """Dimensions en pixels, quand Pillow est installe et sait lire le format.

    Pillow n'est pas une dependance declaree : l'absence de dimensions n'est pas
    une erreur, c'est un renseignement en moins, et il vaut mieux le dire que de
    rendre un chiffre invente.
    """
    try:
        from io import BytesIO

        from PIL import Image  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001 - Pillow absent ou casse : on s'en passe
        return None
    try:
        with Image.open(BytesIO(data)) as image:
            return (int(image.width), int(image.height))
    except Exception:  # noqa: BLE001 - format non reconnu (SVG, EMF, 3D)
        return None


# ------------------------------------------------------------ transplantation


def graphic_payload(
    pkg: OoxmlPackage, figure: Figure
) -> tuple[etree._Element, str, tuple[int | None, int | None]]:
    """Charge utile portable d'une figure : son `a:graphic`, sa forme, sa taille.

    Ramener toute figure a un `a:graphic` est ce qui rend la copie possible entre
    Word et PowerPoint : les deux formats different par l'*ancrage* -- une ligne
    de texte d'un cote, un cadre positionne de l'autre -- mais partagent le
    contenu. Une image PowerPoint (`p:pic`) est transposee vers sa forme
    DrawingML (`pic:pic`), qui est le meme arbre sous un autre espace de noms.
    """
    anchors = [a for a in _anchors(pkg, figure.host) if figure.rel_id in a["rids"]]
    if not anchors:
        raise DocumentError(
            f"La figure {figure.index} ({figure.kind}) n'a pas d'ancre lisible dans "
            f"{figure.host} : elle peut etre extraite, pas copiee. "
            "Extrais-la puis reinsere-la comme image."
        )
    anchor = anchors[0]["element"]
    size = (anchors[0]["cx"], anchors[0]["cy"])

    if anchor.tag == qn("mc:AlternateContent"):
        choice = anchor.find(qn("mc:Choice"))
        anchor = choice[0] if choice is not None and len(choice) else anchor[0][0]

    graphic = _find(anchor, qn("a:graphic"))
    if graphic is not None:
        return _deepcopy(graphic), "graphic", size

    if anchor.tag == qn("p:pic"):
        return _pptx_pic_to_drawingml(anchor), "picture", size

    raise DocumentError(
        f"La figure {figure.index} est portee par un {local_name(anchor.tag)} que la "
        "passerelle ne sait pas transposer (objet OLE ancien, forme VML). Extrais le "
        "media avec l'outil d'extraction, puis insere-le comme image."
    )


def _find(root: etree._Element, tag: str) -> etree._Element | None:
    if root.tag == tag:
        return root
    for node in root.iter(tag):
        return node
    return None


def _deepcopy(element: etree._Element) -> etree._Element:
    return etree.fromstring(etree.tostring(element))


def _pptx_pic_to_drawingml(pic: etree._Element) -> etree._Element:
    """`p:pic` -> `a:graphic/a:graphicData/pic:pic`, meme arbre, autre prefixe.

    PresentationML et DrawingML decrivent l'image avec les memes balises sous
    deux espaces de noms differents. La transposition est donc mecanique, et
    c'est ce qui permet a une image de diapositive d'entrer telle quelle dans un
    document Word.
    """
    graphic = etree.Element(
        qn("a:graphic"), nsmap={"a": NS["a"], "pic": NS["pic"], "r": NS["r"]}
    )
    data = etree.SubElement(graphic, qn("a:graphicData"))
    data.set("uri", NS["pic"])
    copy = _deepcopy(pic)
    p_prefix = "{" + NS["p"] + "}"
    for node in copy.iter():
        if isinstance(node.tag, str) and node.tag.startswith(p_prefix):
            node.tag = qn("pic:" + local_name(node.tag))
    # `p:nvPr` n'a **pas** d'equivalent DrawingML : `pic:nvPicPr` ne connait que
    # `pic:cNvPr` et `pic:cNvPicPr`. Transpose tel quel, il produit un `pic:nvPr`
    # qui n'existe dans aucun schema -- Word ouvre alors le document en le
    # reparant, c'est-a-dire en supprimant l'image, sans message.
    for orphelin in copy.findall(f".//{qn('pic:nvPr')}"):
        orphelin.getparent().remove(orphelin)
    etree.cleanup_namespaces(copy)
    data.append(copy)
    return graphic


def rewrite_relationships(
    graphic: etree._Element,
    source: OoxmlPackage,
    source_host: str,
    target: OoxmlPackage,
    target_host: str,
    *,
    root: str,
) -> list[str]:
    """Recopie les parties visees et reecrit les `rId` de la charge utile.

    Sans ce passage, la figure inseree pointerait vers des relations du document
    d'origine : Word l'ouvrirait en signalant une erreur, PowerPoint afficherait
    un cadre vide. Renvoie les noms des parties copiees, pour l'apercu.
    """
    source_rels = source.rels(source_host)
    seen: dict[str, str] = {}
    mapping: dict[str, str] = {}
    copied: list[str] = []
    prefix = "{" + NS["r"] + "}"

    for node in graphic.iter():
        for key in list(node.attrib):
            name = str(key)
            if not name.startswith(prefix) and name != qn("o:relid"):
                continue
            old = str(node.get(key))
            if not old:
                continue
            if old not in mapping:
                rel = source_rels.get(old)
                if rel is None:
                    raise DocumentError(
                        f"La figure reference la relation {old}, absente de "
                        f"{source_host}. Le document source est incoherent."
                    )
                if rel.external:
                    mapping[old] = target.add_rel(
                        target_host, rel.reltype, rel.target, external=True
                    )
                else:
                    partname = target.copy_part_graph(
                        source, rel.partname or "", root=root, seen=seen
                    )
                    copied.append(partname)
                    mapping[old] = target.add_rel(target_host, rel.reltype, partname)
            node.set(key, mapping[old])
    return copied


def wrap_for_word(
    graphic: etree._Element,
    *,
    cx: int,
    cy: int,
    doc_pr_id: int,
    name: str,
    description: str,
) -> etree._Element:
    """Enveloppe une charge utile dans un `w:drawing` en ligne.

    La structure est **exactement** celle du gabarit de python-docx
    (`docx/oxml/shape.py`, `CT_Inline._inline_xml`) : `wp:extent`, `wp:docPr`,
    `wp:cNvGraphicFramePr`, `a:graphic`. Ni `distT/distB/distL/distR` ni
    `wp:effectExtent` -- ils sont sans doute admis, mais « sans doute » est
    precisement ce que ce paquet s'interdit d'ecrire.

    Les espaces de noms sont declares ici et pas plus haut : la racine
    `w:document` de python-docx ne declare ni `a` ni `pic`, et lxml inventerait
    alors des prefixes `ns0:`. Corrects au sens des URI, mais illisibles au diff.
    """
    drawing = etree.Element(
        qn("w:drawing"),
        nsmap={"w": NS["w"], "wp": NS["wp"], "a": NS["a"], "pic": NS["pic"], "r": NS["r"]},
    )
    inline = etree.SubElement(drawing, qn("wp:inline"))
    extent = etree.SubElement(inline, qn("wp:extent"))
    extent.set("cx", str(cx))
    extent.set("cy", str(cy))
    doc_pr = etree.SubElement(inline, qn("wp:docPr"))
    doc_pr.set("id", str(doc_pr_id))
    doc_pr.set("name", name or f"Figure {doc_pr_id}")
    if description:
        doc_pr.set("descr", description)
    frame = etree.SubElement(inline, qn("wp:cNvGraphicFramePr"))
    locks = etree.SubElement(frame, qn("a:graphicFrameLocks"))
    locks.set("noChangeAspect", "1")
    inline.append(graphic)
    return drawing


def wrap_for_pptx(
    graphic: etree._Element,
    *,
    x: int,
    y: int,
    cx: int,
    cy: int,
    shape_id: int,
    name: str,
    description: str,
) -> etree._Element:
    """Enveloppe une charge utile dans une forme de diapositive.

    Une image redevient un `p:pic` -- transposition inverse de celle qui l'en a
    sortie -- car PowerPoint refuse une image presentee comme cadre graphique.
    Tout le reste (graphique, SmartArt, tableau) passe par `p:graphicFrame`.
    """
    data = graphic.find(qn("a:graphicData"))
    uri = str(data.get("uri")) if data is not None else ""
    if uri == NS["pic"] and data is not None and len(data):
        pic = _deepcopy(data[0])
        pic_prefix = "{" + NS["pic"] + "}"
        for node in pic.iter():
            if isinstance(node.tag, str) and node.tag.startswith(pic_prefix):
                node.tag = qn("p:" + local_name(node.tag))
        etree.cleanup_namespaces(pic)
        _ensure_nv_pr(pic)
        _set_identity(pic, shape_id, name, description)
        _set_transform(pic, x, y, cx, cy)
        return pic

    frame = etree.Element(qn("p:graphicFrame"), nsmap={"p": NS["p"], "a": NS["a"]})
    nv = etree.SubElement(frame, qn("p:nvGraphicFramePr"))
    cnv = etree.SubElement(nv, qn("p:cNvPr"))
    cnv.set("id", str(shape_id))
    cnv.set("name", name or f"Figure {shape_id}")
    if description:
        cnv.set("descr", description)
    etree.SubElement(nv, qn("p:cNvGraphicFramePr"))
    etree.SubElement(nv, qn("p:nvPr"))
    xfrm = etree.SubElement(frame, qn("p:xfrm"))
    off = etree.SubElement(xfrm, qn("a:off"))
    off.set("x", str(x))
    off.set("y", str(y))
    ext = etree.SubElement(xfrm, qn("a:ext"))
    ext.set("cx", str(cx))
    ext.set("cy", str(cy))
    frame.append(graphic)
    return frame


def _ensure_nv_pr(pic: etree._Element) -> None:
    """Ajoute le `p:nvPr` qu'exige PresentationML et que DrawingML n'a pas.

    Le manque est silencieux a l'ouverture : python-pptx relit le fichier et rend
    meme le nom de la forme. L'erreur ne sort que lorsqu'un code touche
    `nvPicPr.nvPr` -- c'est-a-dire trop tard pour en deduire d'ou elle vient.
    """
    for nv in pic.iter(qn("p:nvPicPr")):
        if nv.find(qn("p:nvPr")) is None:
            etree.SubElement(nv, qn("p:nvPr"))
        return


def _set_identity(shape: etree._Element, shape_id: int, name: str, description: str) -> None:
    for node in shape.iter():
        if local_name(node.tag) == "cNvPr":
            node.set("id", str(shape_id))
            node.set("name", name or f"Figure {shape_id}")
            if description:
                node.set("descr", description)
            return


def _set_transform(shape: etree._Element, x: int, y: int, cx: int, cy: int) -> None:
    for node in shape.iter(qn("a:xfrm")):
        # `find()` rend un element sans enfant, et un element lxml sans enfant est
        # faux au sens booleen : le raccourci `find(...) or SubElement(...)`
        # creerait un second `a:off` a chaque appel. Le test doit etre explicite.
        off = node.find(qn("a:off"))
        if off is None:
            off = etree.SubElement(node, qn("a:off"))
        off.set("x", str(x))
        off.set("y", str(y))
        ext = node.find(qn("a:ext"))
        if ext is None:
            ext = etree.SubElement(node, qn("a:ext"))
        ext.set("cx", str(cx))
        ext.set("cy", str(cy))
        return


__all__ = [
    "Figure",
    "graphic_payload",
    "inventory",
    "pixel_size",
    "pptx_hosts",
    "rewrite_relationships",
    "slide_partnames",
    "suggested_filename",
    "word_hosts",
    "wrap_for_pptx",
    "wrap_for_word",
]
