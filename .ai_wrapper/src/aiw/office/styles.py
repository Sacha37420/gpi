"""Lecture et ecriture des styles Word, au niveau de `styles.xml`.

python-docx expose bien un objet `Style`, mais il n'en donne qu'une facade :
`style.font.size` rend `None` des que la valeur est heritee, et rien ne dit d'ou
elle vient. Un agent qui lit cette facade conclut « aucune taille definie » la ou
le document en impose une par sa chaine `basedOn` -- et ecrit alors une taille en
dur qui casse la charte.

Ce module lit la partie telle qu'elle est et rend deux choses cote a cote :

- `defini` -- ce que *ce* style declare lui-meme ;
- `effectif` -- ce qui s'applique reellement, apres remontee de la chaine
  `basedOn` jusqu'aux `docDefaults`.

Citer `effectif` sans `defini` ferait croire qu'un style porte des valeurs qu'il
herite ; citer `defini` seul ferait croire qu'il n'en porte aucune. Les deux
ensemble se relisent.
"""

from __future__ import annotations

from typing import Any

from docx.styles import BabelFish
from lxml import etree

from ..errors import DocumentError
from .ns import qn
from .package import OoxmlPackage
from .schema import (
    PPR_SEQUENCE,
    RPR_SEQUENCE,
    STYLE_SEQUENCE,
    order_children,
)

#: `w:type` -> libelle rendu. Un style de numerotation n'est pas un style de
#: paragraphe : les confondre fait ecrire une puce la ou il faut un retrait.
STYLE_TYPES = {
    "paragraph": "paragraphe",
    "character": "caractere",
    "table": "tableau",
    "numbering": "numerotation",
}

_ALIGNMENTS = {
    "left": "gauche",
    "start": "gauche",
    "right": "droite",
    "end": "droite",
    "center": "centre",
    "both": "justifie",
    "distribute": "reparti",
}

_UNDERLINES = {"none": "aucun", "single": "simple", "double": "double", "wave": "ondule"}

#: Twips par centimetre : 1440 twips par pouce, 2,54 cm par pouce.
_TWIPS_PER_CM = 1440 / 2.54


def styles_partname(pkg: OoxmlPackage) -> str | None:
    for rel in pkg.rels(pkg.main_partname()).values():
        if rel.reltype.endswith("/styles") and rel.partname:
            return rel.partname
    return None


def read_styles(pkg: OoxmlPackage) -> dict[str, Any]:
    """Catalogue complet des styles, valeurs par defaut du document comprises."""
    partname = styles_partname(pkg)
    if partname is None or not pkg.has(partname):
        return {
            "valeurs_par_defaut": {},
            "styles": [],
            "warnings": [
                "Ce document ne porte pas de partie `styles.xml` : il utilise les "
                "styles integres de Word, qu'il ne declare pas. Aucun style nomme "
                "n'est donc modifiable ici."
            ],
        }
    root = pkg.xml(partname)
    defaults = _read_defaults(root)
    raw = {}
    for node in root.findall(qn("w:style")):
        style_id = str(node.get(qn("w:styleId")) or "")
        if style_id:
            raw[style_id] = node

    styles = []
    for style_id, node in raw.items():
        styles.append(_describe_style(style_id, node, raw, defaults))
    styles.sort(key=lambda s: (s["type"], s["nom"].lower()))
    return {"valeurs_par_defaut": defaults, "styles": styles, "warnings": []}


def _read_defaults(root: etree._Element) -> dict[str, Any]:
    """`w:docDefaults` : le socle dont tout style herite sans le dire."""
    node = root.find(qn("w:docDefaults"))
    if node is None:
        return {}
    rpr = node.find(qn("w:rPrDefault"))
    ppr = node.find(qn("w:pPrDefault"))
    return {
        "police": _read_font(rpr.find(qn("w:rPr"))) if rpr is not None else {},
        "paragraphe": _read_paragraph(ppr.find(qn("w:pPr"))) if ppr is not None else {},
    }


def _describe_style(
    style_id: str,
    node: etree._Element,
    raw: dict[str, etree._Element],
    defaults: dict[str, Any],
) -> dict[str, Any]:
    chain = _inheritance_chain(style_id, raw)
    kind = STYLE_TYPES.get(str(node.get(qn("w:type")) or ""), "inconnu")
    effective_font: dict[str, Any] = dict(defaults.get("police") or {})
    # Un style de caractere n'a pas de proprietes de paragraphe. Lui recopier le
    # `pPrDefault` du document rendrait un interligne pour un style qui n'en a
    # pas, et l'agent l'ecrirait alors en dur sur les paragraphes.
    effective_par: dict[str, Any] = (
        dict(defaults.get("paragraphe") or {}) if kind in ("paragraphe", "tableau") else {}
    )
    for ancestor_id in reversed(chain):
        ancestor = raw[ancestor_id]
        _merge_font(effective_font, _read_font(ancestor.find(qn("w:rPr"))))
        if kind in ("paragraphe", "tableau"):
            effective_par.update(_read_paragraph(ancestor.find(qn("w:pPr"))))

    interne = _val(node.find(qn("w:name"))) or style_id
    return {
        "id": style_id,
        # `styles.xml` ecrit « heading 1 » la ou Word et python-docx disent
        # « Heading 1 ». Rendre le nom interne ferait chercher un style qui, vu de
        # l'interface, n'existe pas -- et une creation par ce nom produirait un
        # doublon au lieu de modifier le style en place.
        "nom": BabelFish.internal2ui(interne),
        "nom_interne": interne,
        "type": kind,
        "par_defaut": node.get(qn("w:default")) in ("1", "true"),
        "personnalise": node.get(qn("w:customStyle")) in ("1", "true"),
        "base_sur": _val(node.find(qn("w:basedOn"))) or None,
        "chaine_heritage": chain[1:],
        "style_suivant": _val(node.find(qn("w:next"))) or None,
        "style_lie": _val(node.find(qn("w:link"))) or None,
        "verrouille": _on_off(node.find(qn("w:locked"))),
        "masque": _on_off(node.find(qn("w:semiHidden"))),
        "dans_la_galerie": _on_off(node.find(qn("w:qFormat"))),
        "priorite": _int(_val(node.find(qn("w:uiPriority")))),
        "defini": {
            "police": _read_font(node.find(qn("w:rPr"))),
            "paragraphe": _read_paragraph(node.find(qn("w:pPr"))),
            "tableau": _read_table(node),
        },
        "effectif": {"police": effective_font, "paragraphe": effective_par},
    }


def _inheritance_chain(style_id: str, raw: dict[str, etree._Element]) -> list[str]:
    """`style_id` puis ses ancetres, du plus proche au plus lointain.

    Un `basedOn` circulaire -- Word en produit apres certaines fusions de
    documents -- ferait boucler la remontee : `vus` l'arrete au premier retour.
    """
    chain: list[str] = []
    seen: set[str] = set()
    current: str | None = style_id
    while current and current in raw and current not in seen:
        chain.append(current)
        seen.add(current)
        current = _val(raw[current].find(qn("w:basedOn"))) or None
    return chain


# -------------------------------------------------------------------- lecteurs


def _read_font(rpr: etree._Element | None) -> dict[str, Any]:
    if rpr is None:
        return {}
    out: dict[str, Any] = {}
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is not None:
        # `w:cs` est la police des ecritures complexes, pas la police latine :
        # la rendre sous `nom` ferait presenter un style en arabe comme un style
        # en Arial.
        name = fonts.get(qn("w:ascii")) or fonts.get(qn("w:hAnsi"))
        theme = fonts.get(qn("w:asciiTheme")) or fonts.get(qn("w:hAnsiTheme"))
        if name:
            out["nom"] = str(name)
        if theme:
            # `majorHAnsi` / `minorHAnsi` renvoient au theme : citer le nom resolu
            # sans dire qu'il vient du theme ferait croire a une police figee.
            out["police_du_theme"] = str(theme)
    size = _val(rpr.find(qn("w:sz")))
    if size:
        out["taille_pt"] = _half_points(size)
    for tag, key in (("w:b", "gras"), ("w:i", "italique"), ("w:strike", "barre")):
        node = rpr.find(qn(tag))
        if node is not None:
            out[key] = node.get(qn("w:val")) not in ("0", "false")
    underline = rpr.find(qn("w:u"))
    if underline is not None:
        value = str(underline.get(qn("w:val")) or "single")
        # `none` doit se relire **faux**, pas « aucun » : une chaine non vide est
        # vraie, et relire puis reecrire un style allumerait le soulignement que
        # le document prenait soin d'eteindre.
        out["souligne"] = False if value == "none" else _UNDERLINES.get(value, value)
    color = rpr.find(qn("w:color"))
    if color is not None:
        # Deux renseignements distincts, jamais fondus : la valeur ecrite et le
        # role de theme dont elle se reclame. Les confondre rend une couleur qui
        # ne se reecrit pas.
        valeur = color.get(qn("w:val"))
        out["couleur"] = (
            "auto" if valeur in (None, "auto") else f"#{str(valeur).upper()}"
        )
        theme_color = color.get(qn("w:themeColor"))
        if theme_color:
            out["couleur_du_theme"] = str(theme_color)
            nuance = color.get(qn("w:themeShade")) or color.get(qn("w:themeTint"))
            if nuance:
                out["nuance_du_theme"] = str(nuance)
    caps = rpr.find(qn("w:caps"))
    if caps is not None:
        out["majuscules"] = caps.get(qn("w:val")) not in ("0", "false")
    small = rpr.find(qn("w:smallCaps"))
    if small is not None:
        out["petites_majuscules"] = small.get(qn("w:val")) not in ("0", "false")
    highlight = _val(rpr.find(qn("w:highlight")))
    if highlight:
        out["surlignage"] = highlight
    return out


def _read_paragraph(ppr: etree._Element | None) -> dict[str, Any]:
    if ppr is None:
        return {}
    out: dict[str, Any] = {}
    align = _val(ppr.find(qn("w:jc")))
    if align:
        out["alignement"] = _ALIGNMENTS.get(align, align)
    ind = ppr.find(qn("w:ind"))
    if ind is not None:
        for attr, key in (
            ("w:left", "retrait_gauche_cm"),
            ("w:start", "retrait_gauche_cm"),
            ("w:right", "retrait_droite_cm"),
            ("w:end", "retrait_droite_cm"),
            ("w:firstLine", "retrait_premiere_ligne_cm"),
            ("w:hanging", "retrait_negatif_cm"),
        ):
            value = ind.get(qn(attr))
            if value is not None:
                out[key] = _twips_to_cm(value)
    spacing = ppr.find(qn("w:spacing"))
    if spacing is not None:
        for attr, key in (("w:before", "espace_avant_pt"), ("w:after", "espace_apres_pt")):
            value = spacing.get(qn(attr))
            if value is not None:
                out[key] = _twips_to_points(value)
        line = spacing.get(qn("w:line"))
        if line is not None:
            rule = str(spacing.get(qn("w:lineRule")) or "auto")
            # Un nombre, pas une phrase : cette valeur doit pouvoir etre reinjectee
            # telle quelle dans l'ecriture. « 1.15 ligne(s) » ne se reecrit pas.
            out["interligne"] = (
                round(_int(line, 0) / 240, 2) if rule == "auto" else _twips_to_points(line)
            )
            out["interligne_unite"] = "lignes" if rule == "auto" else f"points ({rule})"
    for tag, key in (
        ("w:keepNext", "solidaire_du_suivant"),
        ("w:keepLines", "lignes_solidaires"),
        ("w:pageBreakBefore", "saut_de_page_avant"),
        ("w:widowControl", "eviter_lignes_isolees"),
        # Sans elle, un style de liste ajoute son espacement entre chaque puce :
        # c'est la propriete la plus visible d'un style de liste, et la plus
        # souvent oubliee.
        ("w:contextualSpacing", "espacement_contextuel"),
    ):
        node = ppr.find(qn(tag))
        if node is not None:
            out[key] = node.get(qn("w:val")) not in ("0", "false")
    outline = _val(ppr.find(qn("w:outlineLvl")))
    if outline is not None:
        out["niveau_plan"] = _int(outline)
    numpr = ppr.find(qn("w:numPr"))
    if numpr is not None:
        out["numerotation"] = {
            "num_id": _int(_val(numpr.find(qn("w:numId")))),
            "niveau": _int(_val(numpr.find(qn("w:ilvl")))),
        }
    shading = ppr.find(qn("w:shd"))
    if shading is not None:
        out["trame"] = _color(shading, attribute="w:fill")
    return out


def _read_table(node: etree._Element) -> dict[str, Any]:
    tbl_pr = node.find(qn("w:tblPr"))
    if tbl_pr is None:
        return {}
    out: dict[str, Any] = {}
    borders = tbl_pr.find(qn("w:tblBorders"))
    if borders is not None:
        out["bordures"] = {
            _local(edge.tag): {
                "style": str(edge.get(qn("w:val")) or ""),
                "epaisseur_pt": _eighth_points(edge.get(qn("w:sz"))),
                "couleur": _color(edge),
            }
            for edge in borders
        }
    shading = tbl_pr.find(qn("w:shd"))
    if shading is not None:
        out["trame"] = _color(shading, attribute="w:fill")
    conditional = [
        str(band.get(qn("w:type")))
        for band in node.findall(qn("w:tblStylePr"))
        if band.get(qn("w:type"))
    ]
    if conditional:
        out["mises_en_forme_conditionnelles"] = conditional
    return out


# ---------------------------------------------------------------------- ecriture


def upsert_style(
    pkg: OoxmlPackage,
    *,
    style_id: str,
    name: str,
    style_type: str,
    based_on: str | None,
    next_style: str | None,
    font: dict[str, Any],
    paragraph: dict[str, Any],
) -> tuple[str, bool]:
    """Cree ou met a jour un style. Renvoie `(id, cree)`.

    Ecrire dans `styles.xml` plutot que sur chaque paragraphe est ce qui
    distingue une mise en forme qui se maintient d'une mise en forme qui derive :
    changer le style change tout ce qui le porte, y compris ce qui sera ecrit
    apres. python-docx sait creer un style vide, mais pas y poser bordures,
    trame ni numerotation -- d'ou ce passage direct.
    """
    partname = styles_partname(pkg)
    if partname is None or not pkg.has(partname):
        raise DocumentError(
            "Ce document ne porte pas de partie `styles.xml` : aucun style nomme n'y "
            "est declare, il n'y a donc rien a modifier. Pars d'un document produit "
            "par Word, ou d'un modele, plutot que d'un fichier nu."
        )
    reverse = {v: k for k, v in STYLE_TYPES.items()}
    if style_type not in reverse:
        raise DocumentError(
            f"Type de style inconnu : {style_type!r}. Valeurs possibles : "
            f"{', '.join(sorted(reverse))}."
        )
    root = pkg.xml(partname)
    wanted = reverse[style_type]
    interne = BabelFish.ui2internal(name)
    existing = _find_style(root, style_id, interne, wanted)

    created = existing is None
    if existing is None:
        existing = etree.SubElement(root, qn("w:style"))
        existing.set(qn("w:type"), wanted)
        existing.set(qn("w:styleId"), style_id)
        existing.set(qn("w:customStyle"), "1")
        name_node = etree.SubElement(existing, qn("w:name"))
        name_node.set(qn("w:val"), interne)
        # Sans ces deux-la, Word connait le style mais ne le propose nulle part :
        # il n'apparait ni dans la galerie ni dans le volet des styles, et
        # l'utilisateur conclut que la creation a echoue.
        etree.SubElement(existing, qn("w:qFormat"))
        priorite = etree.SubElement(existing, qn("w:uiPriority"))
        priorite.set(qn("w:val"), "59")
    else:
        style_id = str(existing.get(qn("w:styleId")))
        if _on_off(existing.find(qn("w:locked"))):
            raise DocumentError(
                f"Le style {style_id!r} porte un verrou dans ce document. Cree un style "
                "derive avec `base_sur` plutot que de le forcer."
            )

    _set_child(existing, "w:basedOn", based_on)
    _set_child(existing, "w:next", next_style)
    if font:
        _write_font(_ensure(existing, "w:rPr"), font)
    if paragraph:
        _write_paragraph(_ensure(existing, "w:pPr"), paragraph)

    # Ranger, et ranger a trois niveaux. Le schema impose une sequence aux
    # enfants de `w:style`, mais aussi a ceux de `w:rPr` et de `w:pPr` -- ou
    # `w:color` precede `w:sz`, et `w:jc` suit `w:spacing`. Un desordre ne leve
    # rien a l'ecriture : Word ouvre le document en le reparant, et la reparation
    # peut retirer le style entier.
    order_children(existing, STYLE_SEQUENCE)
    rpr = existing.find(qn("w:rPr"))
    if rpr is not None:
        order_children(rpr, RPR_SEQUENCE)
    ppr = existing.find(qn("w:pPr"))
    if ppr is not None:
        order_children(ppr, PPR_SEQUENCE)
    pkg.set_xml(partname, root)
    return style_id, created


def _find_style(
    root: etree._Element, style_id: str, name: str, wanted_type: str
) -> etree._Element | None:
    """Le style vise, par identifiant puis par nom -- **et toujours par type**.

    Deux pieges que l'appariement naif ne voit pas :

    - `Quote` est un style de paragraphe et `QuoteChar` un style de caractere,
      de meme nom affiche. Chercher par nom avant d'avoir epuise les
      identifiants reecrit l'un a la place de l'autre, et le resultat depend de
      l'ordre du document ;
    - poser un `w:pPr` sur un style de caractere ne leve aucune erreur. Word le
      repare, c'est-a-dire le supprime.
    """
    styles = root.findall(qn("w:style"))
    for node in styles:
        if str(node.get(qn("w:styleId"))) == style_id:
            actuel = str(node.get(qn("w:type")) or "")
            if actuel != wanted_type:
                raise DocumentError(
                    f"Le style {style_id!r} existe deja dans ce document, mais c'est un "
                    f"style de type {STYLE_TYPES.get(actuel, actuel)!r}, pas "
                    f"{STYLE_TYPES.get(wanted_type, wanted_type)!r}. Choisis un autre "
                    "identifiant, ou le type reel."
                )
            return node
    for node in styles:
        if _val(node.find(qn("w:name"))) == name and node.get(qn("w:type")) == wanted_type:
            return node
    return None


def _ensure(parent: etree._Element, tag: str) -> etree._Element:
    node = parent.find(qn(tag))
    if node is None:
        node = etree.SubElement(parent, qn(tag))
    return node


def _set_child(parent: etree._Element, tag: str, value: str | None) -> None:
    node = parent.find(qn(tag))
    if value is None:
        if node is not None:
            parent.remove(node)
        return
    if node is None:
        node = etree.SubElement(parent, qn(tag))
    node.set(qn("w:val"), value)


def _toggle(parent: etree._Element, tag: str, value: bool | None) -> None:
    node = parent.find(qn(tag))
    if value is None:
        return
    if node is None:
        node = etree.SubElement(parent, qn(tag))
    node.set(qn("w:val"), "1" if value else "0")


def _write_font(rpr: etree._Element, font: dict[str, Any]) -> None:
    """Ecrit une police en **effacant ce qu'elle remplace**.

    `w:rFonts` peut porter a la fois `ascii` et `asciiTheme`, `w:color` a la fois
    `val` et `themeColor`. Poser la nouvelle valeur a cote de l'ancienne laisse
    deux declarations concurrentes : la relecture rend l'une, Word affiche
    l'autre, et l'apercu de validation montre une modification qui n'a pas lieu.
    """
    name = font.get("nom")
    if name:
        fonts = _ensure(rpr, "w:rFonts")
        for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            fonts.attrib.pop(qn(attr), None)
        for attr in ("w:ascii", "w:hAnsi", "w:cs"):
            fonts.set(qn(attr), str(name))
    size = font.get("taille_pt")
    if size is not None:
        for tag in ("w:sz", "w:szCs"):
            _set_child(rpr, tag, str(int(round(float(size) * 2))))
    _toggle(rpr, "w:b", font.get("gras"))
    _toggle(rpr, "w:i", font.get("italique"))
    if font.get("souligne") is not None:
        demande = font["souligne"]
        # `False`, `"aucun"` et `"none"` disent tous « pas de soulignement ». Ne
        # tester que la verite booleenne ferait de « aucun » un soulignement,
        # puisqu'une chaine non vide est vraie.
        eteint = demande in (False, "aucun", "none", "")
        valeur = {"simple": "single", "double": "double", "ondule": "wave"}.get(
            str(demande), "single"
        )
        _set_child(rpr, "w:u", "none" if eteint else valeur)
    couleur = font.get("couleur")
    if couleur:
        if str(couleur).startswith("theme:"):
            raise DocumentError(
                f"Couleur de theme non ecrivable : {couleur!r}. La passerelle ne sait "
                "pas calculer la nuance qu'Office applique a une couleur de theme, et "
                "l'ecrire de memoire donnerait un ton different du reste du document. "
                "Donne une valeur hexadecimale, ou laisse le style heriter."
            )
        _set_child(rpr, "w:color", _normalize_hex(couleur))
        node = rpr.find(qn("w:color"))
        for attr in ("w:themeColor", "w:themeShade", "w:themeTint"):
            node.attrib.pop(qn(attr), None)
    if font.get("majuscules") is not None:
        _toggle(rpr, "w:caps", font["majuscules"])


def _write_paragraph(ppr: etree._Element, paragraph: dict[str, Any]) -> None:
    align = paragraph.get("alignement")
    if align:
        reverse = {"gauche": "left", "droite": "right", "centre": "center", "justifie": "both"}
        if align not in reverse:
            raise DocumentError(
                f"Alignement inconnu : {align!r}. Valeurs possibles : "
                f"{', '.join(sorted(reverse))}."
            )
        _set_child(ppr, "w:jc", reverse[align])
    indents = {
        "w:left": paragraph.get("retrait_gauche_cm"),
        "w:right": paragraph.get("retrait_droite_cm"),
        "w:firstLine": paragraph.get("retrait_premiere_ligne_cm"),
    }
    if any(v is not None for v in indents.values()):
        ind = _ensure(ppr, "w:ind")
        # `w:start`/`w:end` sont les formes recentes de `w:left`/`w:right`, et
        # `w:hanging` neutralise `w:firstLine` quel que soit ce dernier. Poser la
        # nouvelle valeur sans retirer sa concurrente rend un retrait inoperant --
        # et c'est justement le cas de tous les styles de liste.
        concurrents = {
            "w:left": ("w:start",),
            "w:right": ("w:end",),
            "w:firstLine": ("w:hanging",),
        }
        for attr, value in indents.items():
            if value is None:
                continue
            for autre in concurrents[attr]:
                ind.attrib.pop(qn(autre), None)
            ind.set(qn(attr), str(int(round(float(value) * _TWIPS_PER_CM))))
    spacings = {
        "w:before": paragraph.get("espace_avant_pt"),
        "w:after": paragraph.get("espace_apres_pt"),
    }
    line = paragraph.get("interligne")
    if any(v is not None for v in spacings.values()) or line is not None:
        spacing = _ensure(ppr, "w:spacing")
        for attr, value in spacings.items():
            if value is not None:
                spacing.set(qn(attr), str(int(round(float(value) * 20))))
        if line is not None:
            spacing.set(qn("w:line"), str(int(round(float(line) * 240))))
            spacing.set(qn("w:lineRule"), "auto")
    _toggle(ppr, "w:keepNext", paragraph.get("solidaire_du_suivant"))
    _toggle(ppr, "w:pageBreakBefore", paragraph.get("saut_de_page_avant"))
    niveau = paragraph.get("niveau_plan")
    if niveau is not None:
        _set_child(ppr, "w:outlineLvl", str(int(niveau)))
    if paragraph.get("espacement_contextuel") is not None:
        _toggle(ppr, "w:contextualSpacing", paragraph["espacement_contextuel"])
    trame = paragraph.get("trame")
    if trame:
        if str(trame).startswith("theme:"):
            raise DocumentError(
                f"Trame de theme non ecrivable : {trame!r}. Donne une valeur "
                "hexadecimale, ou laisse le style heriter."
            )
        shd = _ensure(ppr, "w:shd")
        for attr in ("w:themeFill", "w:themeFillShade", "w:themeFillTint"):
            shd.attrib.pop(qn(attr), None)
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), _normalize_hex(trame))


# ----------------------------------------------------------------------- outils


def _on_off(node: etree._Element | None) -> bool:
    """Vrai si un drapeau `ST_OnOff` est present **et** actif.

    `<w:locked w:val="0"/>` declare explicitement l'absence de verrou. Le lire
    comme un verrou fait refuser une modification parfaitement legitime, en
    orientant vers un contournement inutile.
    """
    if node is None:
        return False
    return node.get(qn("w:val")) not in ("0", "false", "off")


def _merge_font(base: dict[str, Any], layer: dict[str, Any]) -> None:
    """Superpose une couche de police en respectant ce qui s'exclut.

    Une police litterale et une police de theme viennent du meme `w:rFonts` et ne
    peuvent pas coexister : les fusionner cle a cle rendrait les deux cote a cote,
    sans dire laquelle s'applique -- exactement l'ambiguite que ce module existe
    pour lever.
    """
    if "nom" in layer:
        base.pop("police_du_theme", None)
    if "police_du_theme" in layer:
        base.pop("nom", None)
    if "couleur" in layer:
        base.pop("couleur_du_theme", None)
        base.pop("nuance_du_theme", None)
    base.update(layer)


def _val(node: etree._Element | None) -> str | None:
    if node is None:
        return None
    value = node.get(qn("w:val"))
    return str(value) if value is not None else None


def _local(tag: Any) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _int(value: Any, default: Any = None) -> Any:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return default


def _half_points(value: Any) -> float | None:
    number = _int(value)
    return round(number / 2, 1) if number is not None else None


def _eighth_points(value: Any) -> float | None:
    number = _int(value)
    return round(number / 8, 2) if number is not None else None


def _twips_to_points(value: Any) -> float | None:
    number = _int(value)
    return round(number / 20, 1) if number is not None else None


def _twips_to_cm(value: Any) -> float | None:
    number = _int(value)
    return round(number / _TWIPS_PER_CM, 2) if number is not None else None


def _color(node: etree._Element, *, attribute: str = "w:val") -> str:
    value = node.get(qn(attribute))
    theme = node.get(qn("w:themeColor")) or node.get(qn("w:themeFill"))
    if theme:
        return f"theme:{theme}"
    if value in (None, "auto"):
        return "auto"
    return f"#{str(value).upper()}"


def _normalize_hex(value: str) -> str:
    text = str(value).strip().lstrip("#").upper()
    if len(text) != 6 or any(c not in "0123456789ABCDEF" for c in text):
        raise DocumentError(
            f"Couleur invalide : {value!r}. Attendu six chiffres hexadecimaux, "
            "par exemple '1F4E79' ou '#1F4E79'."
        )
    return text


__all__ = ["STYLE_TYPES", "read_styles", "styles_partname", "upsert_style"]
