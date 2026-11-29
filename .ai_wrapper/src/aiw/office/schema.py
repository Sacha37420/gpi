"""Ordres imposes par le schema WordprocessingML aux enfants de quelques elements.

`w:style`, `w:pPr` et `w:rPr` sont des `xsd:sequence` : leurs enfants doivent
apparaitre dans un ordre fixe. Ce n'est pas une convention de presentation --
c'est une contrainte du format, et **elle ne se signale pas**. Un `w:pPr` dont le
`w:jc` precede le `w:spacing` ne provoque aucune erreur a l'ecriture : Word
ouvre le document, le repare, et la reparation peut retirer le style entier.
L'utilisateur a valide une modification qui n'existe plus, et le journal d'audit
dit « succes ».

D'ou ce module : **on ecrit d'abord, on range ensuite**. Ecrire dans l'ordre en
posant chaque propriete au bon endroit obligerait chaque fonction d'ecriture a
connaitre les 39 positions de `w:rPr` ; les ranger apres coup ne demande que de
connaitre la table, une fois.

Les trois sequences sont **recopiees des sources de python-docx**
(`docx/oxml/styles.py`, `docx/oxml/text/font.py`, `docx/oxml/text/parfmt.py`),
qui transcrivent le `xsd:sequence` d'ISO/IEC 29500. Un test les compare a ces
memes sources : si la bibliotheque change, la divergence se voit tout de suite
plutot que six mois plus tard, dans un document qui s'ouvre mal.
"""

from __future__ import annotations

from lxml import etree

from .ns import qn

#: Enfants de `w:style`, dans l'ordre. Source : `docx/oxml/styles.py`, `CT_Style._tag_seq`.
STYLE_SEQUENCE: tuple[str, ...] = (
    "w:name", "w:aliases", "w:basedOn", "w:next", "w:link", "w:autoRedefine",
    "w:hidden", "w:uiPriority", "w:semiHidden", "w:unhideWhenUsed", "w:qFormat", "w:locked",
    "w:personal", "w:personalCompose", "w:personalReply", "w:rsid", "w:pPr", "w:rPr",
    "w:tblPr", "w:trPr", "w:tcPr", "w:tblStylePr",
)

#: Enfants de `w:rPr`. Source : `docx/oxml/text/font.py`, `CT_RPr._tag_seq`.
#: A retenir, parce que c'est contre-intuitif : `w:color` (19e) precede `w:sz`
#: (24e), et `w:u` (27e) les suit tous les deux.
RPR_SEQUENCE: tuple[str, ...] = (
    "w:rStyle", "w:rFonts", "w:b", "w:bCs", "w:i", "w:iCs",
    "w:caps", "w:smallCaps", "w:strike", "w:dstrike", "w:outline", "w:shadow",
    "w:emboss", "w:imprint", "w:noProof", "w:snapToGrid", "w:vanish", "w:webHidden",
    "w:color", "w:spacing", "w:w", "w:kern", "w:position", "w:sz",
    "w:szCs", "w:highlight", "w:u", "w:effect", "w:bdr", "w:shd",
    "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang",
    "w:eastAsianLayout", "w:specVanish", "w:oMath",
)

#: Enfants de `w:pPr`. Source : `docx/oxml/text/parfmt.py`, `CT_PPr._tag_seq`.
#: A retenir : `w:shd` (10e) precede `w:tabs` et `w:spacing` ; `w:jc` (27e) vient
#: *apres* `w:spacing` et `w:ind` ; `w:outlineLvl` (31e) est presque dernier.
PPR_SEQUENCE: tuple[str, ...] = (
    "w:pStyle", "w:keepNext", "w:keepLines", "w:pageBreakBefore", "w:framePr", "w:widowControl",
    "w:numPr", "w:suppressLineNumbers", "w:pBdr", "w:shd", "w:tabs", "w:suppressAutoHyphens",
    "w:kinsoku", "w:wordWrap", "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE",
    "w:autoSpaceDN", "w:bidi", "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
    "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc", "w:textDirection",
    "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle",
    "w:rPr", "w:sectPr", "w:pPrChange",
)

#: Enfants de `w:sectPr`. Source : `docx/oxml/section.py`, `CT_SectPr._tag_seq`,
#: precede des deux references d'en-tete et de pied que la sequence ne liste pas
#: (elles forment un `(headerReference | footerReference)*` qui vient avant tout
#: le reste, et qui peut donc s'entrelacer).
#:
#: A retenir : `w:cols` est en 12e position, donc **avant** `w:titlePg` et
#: `w:docGrid`. L'appondre en fin de `sectPr` -- ce que fait un `SubElement`
#: naif -- place les colonnes apres la grille de document.
SECTPR_SEQUENCE: tuple[str, ...] = (
    "w:headerReference", "w:footerReference",
    "w:footnotePr", "w:endnotePr", "w:type", "w:pgSz", "w:pgMar",
    "w:paperSrc", "w:pgBorders", "w:lnNumType", "w:pgNumType", "w:cols",
    "w:formProt", "w:vAlign", "w:noEndnote", "w:titlePg", "w:textDirection",
    "w:bidi", "w:rtlGutter", "w:docGrid", "w:printerSettings", "w:sectPrChange",
)

#: Enfants de `w:numPr`, dans l'ordre. Court, mais l'inverse fait perdre la puce.
NUMPR_SEQUENCE: tuple[str, ...] = ("w:ilvl", "w:numId")


# --------------------------------------------------------------- PresentationML
#
# Memes raisons, meme mecanique, et un danger de plus : **rien dans la passerelle
# ne voyait un ordre PresentationML faux** avant que ces tables n'existent.
# `_check_child_order` s'enfermait dans les parties `/word/`, et un `p:bg` pose
# apres `p:spTree` traversait `office_verify` en rendant zero manquement --
# tout en restant parfaitement lisible par python-pptx, ce qui rend le defaut
# invisible a la relecture comme a l'ecriture.
#
# Les sequences sont recopiees des `_tag_seq` de python-pptx
# (`pptx/oxml/slide.py`, `pptx/oxml/shapes/shared.py`), qui transcrivent le
# `xsd:sequence` d'ECMA-376. Elles ont ete recoupees avec deux sources
# independantes : la transcription du schema sur Schema Central et le schema
# PresentationML du SDK Open XML de Microsoft. Un test les compare aux sources
# de la bibliotheque installee.
#
# **A retenir, parce que c'est le piege qui coute** : `p:extLst` est **dernier**
# partout. Un `append()` naif place donc l'element ajoute apres lui des que la
# partie en porte un -- et une partie produite par PowerPoint en porte presque
# toujours, la ou une partie produite par python-pptx n'en porte pas. Les tests
# passent, la production casse.

#: Enfants de `p:sld`. Source : `CT_Slide._tag_seq`.
SLD_SEQUENCE: tuple[str, ...] = (
    "p:cSld", "p:clrMapOvr", "p:transition", "p:timing", "p:extLst",
)

#: Enfants de `p:sldLayout`. Source : `CT_SlideLayout._tag_seq`.
#: `p:hf` s'intercale entre `p:timing` et `p:extLst`.
SLDLAYOUT_SEQUENCE: tuple[str, ...] = (
    "p:cSld", "p:clrMapOvr", "p:transition", "p:timing", "p:hf", "p:extLst",
)

#: Enfants de `p:sldMaster`. Source : `CT_SlideMaster._tag_seq`.
#: A retenir : `p:hf` vient **avant** `p:txStyles`, et non juste avant `extLst`.
SLDMASTER_SEQUENCE: tuple[str, ...] = (
    "p:cSld", "p:clrMap", "p:sldLayoutIdLst", "p:transition", "p:timing",
    "p:hf", "p:txStyles", "p:extLst",
)

#: Enfants de `p:notesMaster`. Source : `CT_NotesMaster._tag_seq`.
NOTESMASTER_SEQUENCE: tuple[str, ...] = (
    "p:cSld", "p:clrMap", "p:hf", "p:notesStyle", "p:extLst",
)

#: Enfants de `p:cSld`. Source : `CT_CommonSlideData._tag_seq`.
#: **`p:bg` est premier** : l'appondre apres `p:spTree` produit un fond que
#: python-pptx relit sans broncher et que PowerPoint repare en silence.
CSLD_SEQUENCE: tuple[str, ...] = (
    "p:bg", "p:spTree", "p:custDataLst", "p:controls", "p:extLst",
)

#: Racine de partie -> sequence attendue. C'est la table que `verify.py`
#: consulte : elle dit du meme coup quelles parties sont controlables et
#: lesquelles ne le sont pas encore.
#:
#: **`p:presentation` en est volontairement absent.** python-pptx n'expose pas de
#: `_tag_seq` pour `CT_Presentation`, seulement des listes partielles de
#: successeurs, et les deux dossiers d'analyse qui l'ont regarde ont diverge sur
#: la position de son `p:extLst`. Inscrire une sequence non etablie ferait
#: « ranger » un fichier selon un ordre suppose, ce qui est pire que de ne pas
#: le ranger du tout.
PML_SEQUENCES: dict[str, tuple[str, ...]] = {
    "p:sld": SLD_SEQUENCE,
    "p:sldLayout": SLDLAYOUT_SEQUENCE,
    "p:sldMaster": SLDMASTER_SEQUENCE,
    "p:notesMaster": NOTESMASTER_SEQUENCE,
    "p:cSld": CSLD_SEQUENCE,
}


def order_children(node: etree._Element, sequence: tuple[str, ...]) -> None:
    """Range les enfants de `node` selon `sequence`, en place.

    Le tri est **stable** et les elements inconnus de la sequence sont repousses
    en fin sans changer d'ordre entre eux : ranger ne doit jamais supprimer ni
    reordonner ce qu'on ne comprend pas. Un `w:pPr` portant une extension
    proprietaire garde donc son extension, apres les elements connus.
    """
    rank = {qn(tag): position for position, tag in enumerate(sequence)}
    ceiling = len(sequence)
    children = list(node)
    ordered = sorted(children, key=lambda child: rank.get(child.tag, ceiling))
    if ordered == children:
        return
    for child in ordered:
        node.append(child)


def is_ordered(node: etree._Element, sequence: tuple[str, ...]) -> bool:
    """Vrai si les enfants connus de `node` respectent deja `sequence`."""
    rank = {qn(tag): position for position, tag in enumerate(sequence)}
    positions = [rank[c.tag] for c in node if c.tag in rank]
    return all(a <= b for a, b in zip(positions, positions[1:], strict=False))


def inserer_ordonne(
    parent: etree._Element, element: etree._Element, sequence: tuple[str, ...]
) -> etree._Element:
    """Insere `element` a sa place de schema, et rend l'element insere.

    **La seule porte d'insertion de ce depot pour un element de structure.**
    `parent.append(element)` est le geste a ne jamais faire : il place l'ajout en
    dernier, donc apres un `p:extLst` que presque toute partie produite par
    PowerPoint porte -- et les tests, eux, travaillent sur des fichiers produits
    par python-pptx, qui n'en portent pas. Les tests passent, la production
    casse.

    On ecrit d'abord, on range ensuite : c'est la doctrine du module, et elle
    evite a chaque fonction d'ecriture de connaitre les positions par cœur.
    """
    parent.append(element)
    order_children(parent, sequence)
    return element


__all__ = [
    "CSLD_SEQUENCE",
    "NOTESMASTER_SEQUENCE",
    "NUMPR_SEQUENCE",
    "PML_SEQUENCES",
    "PPR_SEQUENCE",
    "RPR_SEQUENCE",
    "SECTPR_SEQUENCE",
    "SLDLAYOUT_SEQUENCE",
    "SLDMASTER_SEQUENCE",
    "SLD_SEQUENCE",
    "STYLE_SEQUENCE",
    "inserer_ordonne",
    "is_ordered",
    "order_children",
]
