"""La charte d'un deck : fond, emplacements de pied, et leur visibilite.

**Ce qui est pose en haut se maintient, ce qui est pose en bas fige.** C'est
l'argument de `word_style_define` contre `word_format`, transpose aux
diapositives : un fond pose sur le **masque** suit toutes les diapositives qui
en dependent, y compris celles qui n'existent pas encore ; le meme fond pose
diapositive par diapositive ne se remet plus a la charte, et c'est exactement ce
que produit un agent qui n'a que le geste unitaire.

Trois choses vivent ici, et la troisieme est un piege plus qu'un geste.

**Le fond** (`p:bg`) se pose en **premier enfant** de `p:cSld`. L'appondre
apres `p:spTree` -- ce qu'un `append` naif fait -- produit un fichier que
python-pptx relit sans broncher, dont `background.fill.type` rend la bonne
valeur, et que PowerPoint repare en silence. D'ou le passage oblige par
`inserer_ordonne`.

**Les couleurs de theme ne se reecrivent pas.** Un fond se pose par un
`a:schemeClr`, qui suit le theme : si la charte change, le fond suit. Une valeur
hexadecimale fige, et la passerelle ne sait pas calculer ce qu'Office tire d'un
`accent1` avec nuance -- l'ecrire de memoire donnerait un ton different du reste
du document.

**`p:hf` conditionne l'affichage, et son absence ne veut pas dire « masque ».**
Les quatre attributs valent **`true` par defaut** : un `p:hf` absent signifie
que les quatre emplacements sont **actives**. On n'ecrit donc un `p:hf` que pour
**masquer**, jamais pour montrer. Et l'inverse est le piege : ecrire du texte
dans un emplacement desactive produit un contenu **present dans le fichier et
invisible a l'ecran** -- le pire des deux mondes, puisque rien ne le signale ni
a l'ecriture ni a la relecture. Le refus nomme donc le reglage, comme le fait
deja le cote Word pour `premiere_page_differente`.
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from .ns import qn
from .schema import CSLD_SEQUENCE, SLDLAYOUT_SEQUENCE, SLDMASTER_SEQUENCE, inserer_ordonne

#: Les quatre emplacements que `p:hf` commande, et le nom de leur attribut.
#: **Tous valent `true` quand l'attribut est absent** : c'est le texte de la
#: norme, et c'est ce qui rend « pas de `p:hf` » equivalent a « tout est
#: visible ».
EMPLACEMENTS: dict[str, str] = {
    "date": "dt",
    "en_tete": "hdr",
    "pied": "ftr",
    "numero": "sldNum",
}

#: Ou `p:hf` a le droit de vivre, et la sequence de chaque hote. **`p:sld` n'y
#: figure pas** : un `p:hf` ne se pose pas sur une diapositive, le schema ne
#: l'y admet pas.
HOTES_DE_HF: dict[str, tuple[str, ...]] = {
    "p:sldLayout": SLDLAYOUT_SEQUENCE,
    "p:sldMaster": SLDMASTER_SEQUENCE,
}


def _racine(partie: etree._Element) -> str:
    return etree.QName(partie).localname


def lire_hf(racine: etree._Element) -> dict[str, bool]:
    """L'etat des quatre emplacements, defauts appliques.

    Rend toujours les quatre : « absent » n'est pas une reponse exploitable, et
    l'absence a un sens precis -- active.
    """
    noeud = racine.find(qn("p:hf"))
    etat: dict[str, bool] = {}
    for nom, attribut in EMPLACEMENTS.items():
        if noeud is None:
            etat[nom] = True
            continue
        valeur = noeud.get(attribut)
        etat[nom] = True if valeur is None else valeur not in ("0", "false")
    return etat


def poser_hf(racine: etree._Element, visibilite: dict[str, bool]) -> etree._Element:
    """Ecrit ou met a jour le `p:hf` d'une mise en page ou d'un masque.

    Refuse sur une diapositive : le schema n'y admet pas cet element, et
    l'ecrire produirait un fichier que PowerPoint repare.
    """
    nom = _racine(racine)
    sequence = HOTES_DE_HF.get(f"p:{nom}")
    if sequence is None:
        raise ValueError(
            f"`p:hf` ne se pose pas sur `{nom}` : le schema ne l'admet que sur une"
            " mise en page, un masque, un masque de notes ou un masque de document."
            " La visibilite des emplacements est une propriete de la mise en page,"
            " pas de la diapositive."
        )

    noeud = racine.find(qn("p:hf"))
    if noeud is None:
        noeud = inserer_ordonne(racine, etree.Element(qn("p:hf")), sequence)

    for cle, visible in visibilite.items():
        attribut = EMPLACEMENTS.get(cle)
        if attribut is None:
            raise ValueError(
                f"Emplacement inconnu : {cle!r}. Attendus : {sorted(EMPLACEMENTS)}."
            )
        if visible:
            # On **retire** l'attribut plutot que d'ecrire "1" : le defaut du
            # schema est deja `true`, et un fichier qui ne dit rien est plus
            # simple a relire qu'un fichier qui redit le defaut.
            if noeud.get(attribut) is not None:
                del noeud.attrib[attribut]
        else:
            noeud.set(attribut, "0")
    return noeud


def refus_d_emplacement_masque(
    racine: etree._Element, emplacement: str, *, ou: str
) -> str | None:
    """Le motif du refus si cet emplacement est masque, `None` sinon.

    **Le message nomme le reglage**, parce que « ca ne s'affichera pas » sans
    dire quoi changer laisse l'agent deviner -- et il devinera mal. C'est le
    patron du refus deja employe cote Word pour `premiere_page_differente`.
    """
    if emplacement not in EMPLACEMENTS:
        return f"Emplacement inconnu : {emplacement!r}."
    if lire_hf(racine).get(emplacement, True):
        return None
    attribut = EMPLACEMENTS[emplacement]
    return (
        f"L'emplacement « {emplacement} » est desactive par `p:hf/@{attribut}=\"0\"`"
        f" sur {ou}. Y ecrire produirait un contenu present dans le fichier et"
        " invisible a l'ecran. Active d'abord cet emplacement, ou ecris ailleurs."
    )


def poser_fond_theme(csld: etree._Element, role: str) -> etree._Element:
    """Un fond de couleur unie **reference au theme**, pose au bon endroit.

    `role` est un role du theme (`accent1`, `bg1`, `dk2`...) et non une couleur :
    c'est ce qui fait qu'un changement de charte emporte le fond avec lui.

    L'element est insere par `inserer_ordonne`, donc en **premier** enfant de
    `p:cSld`. Un `append` naif le placerait apres `p:spTree` : python-pptx le
    relirait sans broncher, et PowerPoint le reparerait en silence.
    """
    if not role or not str(role).strip():
        raise ValueError("Le role de theme est obligatoire : `accent1`, `bg1`, `dk2`...")

    ancien = csld.find(qn("p:bg"))
    if ancien is not None:
        csld.remove(ancien)

    fond = etree.Element(qn("p:bg"))
    proprietes = etree.SubElement(fond, qn("p:bgPr"))
    remplissage = etree.SubElement(proprietes, qn("a:solidFill"))
    etree.SubElement(remplissage, qn("a:schemeClr")).set("val", str(role).strip())
    # `a:effectLst` vide : le schema de `p:bgPr` attend un effet apres le
    # remplissage, et python-pptx en ecrit un lui aussi.
    etree.SubElement(proprietes, qn("a:effectLst"))
    return inserer_ordonne(csld, fond, CSLD_SEQUENCE)


def retirer_fond(csld: etree._Element) -> bool:
    """Retire le fond propre, s'il y en a un. Rend `True` s'il a ete retire.

    Retirer un fond propre **rend la diapositive a sa mise en page** : c'est le
    geste qui repare un deck dont chaque diapositive porte son fond.
    """
    fond = csld.find(qn("p:bg"))
    if fond is None:
        return False
    csld.remove(fond)
    return True


def decrire_fond(csld: etree._Element) -> dict[str, Any] | None:
    """Ce qu'un `p:cSld` porte comme fond propre, ou `None`."""
    fond = csld.find(qn("p:bg"))
    if fond is None:
        return None
    scheme = fond.find(f".//{qn('a:schemeClr')}")
    if scheme is not None:
        return {"nature": "couleur unie", "reference": f"theme:{scheme.get('val')}"}
    srgb = fond.find(f".//{qn('a:srgbClr')}")
    if srgb is not None:
        return {"nature": "couleur unie", "reference": f"#{srgb.get('val')}"}
    for balise, nature in (
        (qn("a:blipFill"), "image"),
        (qn("a:gradFill"), "degrade"),
        (qn("a:pattFill"), "motif"),
        (qn("a:noFill"), "aucun"),
    ):
        if fond.find(f".//{balise}") is not None:
            return {"nature": nature, "reference": None}
    reference = fond.find(qn("p:bgRef"))
    if reference is not None:
        return {"nature": "reference de theme", "reference": reference.get("idx")}
    return {"nature": "inconnue", "reference": None}


# --------------------------------------------------------------------- le logo

#: Type de relation d'une image. Prefixe normalise : sa provenance est la norme.
RELATION_IMAGE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
)

#: Ecart de rapport tolere avant de parler de deformation. Un rapport calcule a
#: partir de pouces arrondis ne retombe jamais exactement sur celui de la
#: source ; 1 % est un choix, pas une mesure, et il est declare comme tel.
TOLERANCE_DE_RAPPORT = 0.01


def verifier_rapport(
    largeur_source: int,
    hauteur_source: int,
    largeur_emu: int,
    hauteur_emu: int,
) -> str | None:
    """Le motif du refus si les dimensions deforment l'image, `None` sinon.

    **Un logo etire est le defaut de charte le plus visible et le moins
    signale** : personne ne le mesure, tout le monde le voit. Le refus nomme
    **les deux rapports** et le pourcentage de deformation, pour que la
    correction soit evidente plutot qu'a chercher.
    """
    if not largeur_source or not hauteur_source or not largeur_emu or not hauteur_emu:
        return None  # sans rapport source, il n'y a rien a comparer : voir plus bas
    source = largeur_source / hauteur_source
    demande = largeur_emu / hauteur_emu
    if abs(demande - source) / source <= TOLERANCE_DE_RAPPORT:
        return None
    ecart = abs(demande - source) / source * 100
    hauteur_juste = largeur_emu / source / 914400
    return (
        f"Les dimensions demandees ne respectent pas le rapport de l'image."
        f" Source : {largeur_source} x {hauteur_source} px, rapport {source:.3f}."
        f" Demande : rapport {demande:.3f}, soit {ecart:.1f} % de deformation."
        f" Corrige : {hauteur_juste:.3f} pouce(s) de haut pour cette largeur."
        " Si l'etirement est voulu, passe `deformation_acceptee=True`."
    )


def poser_logo(
    pkg: Any,
    partname: str,
    octets: bytes,
    suffixe: str,
    *,
    x_emu: int,
    y_emu: int,
    cx_emu: int,
    cy_emu: int,
    shape_id: int,
    nom: str = "Logo",
    texte_de_remplacement: str,
) -> etree._Element:
    """Pose une image dans le `p:spTree` d'une partie -- masque compris.

    **Sur le masque, pas sur trente diapositives.** Un logo pose diapositive par
    diapositive ne se remet plus a la charte, et il faut le retirer trente fois
    pour le changer une. Un `ph type="ftr"` ne convient pas non plus : un espace
    reserve de pied ne recoit que du texte.

    `texte_de_remplacement` est **obligatoire** : sans lui la figure est muette
    pour un lecteur d'ecran et pour l'export PDF accessible.
    """
    if not texte_de_remplacement or not texte_de_remplacement.strip():
        raise ValueError(
            "`texte_de_remplacement` est obligatoire : sans lui, le logo est muet"
            " pour un lecteur d'ecran et pour l'export PDF accessible."
        )

    extension = suffixe.lstrip(".").lower()
    pkg.ensure_default(extension)

    # Un nom de media libre : on ne reecrit jamais une partie existante.
    existants = {n for n in pkg.partnames() if n.startswith("ppt/media/")}
    rang = 1
    while f"ppt/media/aiw_logo{rang}.{extension}" in existants:
        rang += 1
    media = f"ppt/media/aiw_logo{rang}.{extension}"
    pkg.write(media, octets)
    rid = pkg.add_rel(partname, RELATION_IMAGE, media)

    pic = etree.Element(qn("p:pic"))
    nv = etree.SubElement(pic, qn("p:nvPicPr"))
    cnv = etree.SubElement(nv, qn("p:cNvPr"))
    cnv.set("id", str(shape_id))
    cnv.set("name", nom)
    cnv.set("descr", texte_de_remplacement.strip())
    etree.SubElement(nv, qn("p:cNvPicPr"))
    # `p:nvPr` est obligatoire et son absence est **silencieuse** a l'ecriture :
    # l'erreur ne sort que lorsqu'un code touche `nvPicPr.nvPr`, c'est-a-dire
    # trop tard pour en deduire d'ou elle vient.
    etree.SubElement(nv, qn("p:nvPr"))

    blip_fill = etree.SubElement(pic, qn("p:blipFill"))
    blip = etree.SubElement(blip_fill, qn("a:blip"))
    blip.set(qn("r:embed"), rid)
    etree.SubElement(etree.SubElement(blip_fill, qn("a:stretch")), qn("a:fillRect"))

    sp_pr = etree.SubElement(pic, qn("p:spPr"))
    xfrm = etree.SubElement(sp_pr, qn("a:xfrm"))
    off = etree.SubElement(xfrm, qn("a:off"))
    off.set("x", str(int(x_emu)))
    off.set("y", str(int(y_emu)))
    ext = etree.SubElement(xfrm, qn("a:ext"))
    ext.set("cx", str(int(cx_emu)))
    ext.set("cy", str(int(cy_emu)))
    geom = etree.SubElement(sp_pr, qn("a:prstGeom"))
    geom.set("prst", "rect")
    etree.SubElement(geom, qn("a:avLst"))

    racine = pkg.xml(partname)
    csld = racine.find(qn("p:cSld"))
    arbre = csld.find(qn("p:spTree")) if csld is not None else None
    if arbre is None:
        raise ValueError(f"{partname} n'a pas d'arbre de formes.")
    # `append` est correct **ici** : les enfants de `p:spTree` sont une suite de
    # formes, et leur ordre est le plan de superposition, pas une sequence de
    # schema. Ce n'est pas le cas de `p:cSld`, ou `p:bg` doit venir en premier.
    arbre.append(pic)
    pkg.set_xml(partname, racine)
    return pic


__all__ = [
    "EMPLACEMENTS",
    "HOTES_DE_HF",
    "RELATION_IMAGE",
    "TOLERANCE_DE_RAPPORT",
    "decrire_fond",
    "lire_hf",
    "poser_fond_theme",
    "poser_hf",
    "poser_logo",
    "refus_d_emplacement_masque",
    "retirer_fond",
    "verifier_rapport",
]
