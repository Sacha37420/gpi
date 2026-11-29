"""Mise en page, en-tetes et pieds de page d'un document Word.

python-docx expose bien `Section.header`, mais rien de ce qui rend un en-tete
utile : ni le champ de numero de page, ni la disposition en trois zones
gauche / centre / droite, ni le lien avec la section precedente une fois qu'on
veut le rompre, ni le reglage sans lequel un en-tete de pages paires ne
s'affiche jamais. Ce module ajoute ces pieces.

Quatre choses qu'on apprend en regardant le format et pas la documentation :

**Un en-tete Word n'est pas un texte, c'est une ligne a trois taquets.** Ecrire
« Rapport 2026 » a gauche et le numero de page a droite ne se fait pas en
concatenant des espaces. Et les taquets **s'ajoutent** a ceux du style au lieu
de les remplacer -- c'est meme la raison d'etre de la valeur `clear` du format.
Les styles `Header` et `Footer` du modele par defaut portent des taquets a
4680 et 9360 twips ; sans les effacer, une zone droite s'arrete au taquet centre
du style, et le decalage ne se voit qu'a l'impression.

**Un numero de page est un champ, pas un nombre.** Ecrire « 1 » dans un pied
donne « 1 » sur les 200 pages. Les jetons `{PAGE}`, `{PAGES}`, `{DATE}`,
`{FICHIER}` et `{TITRE}` produisent les champs correspondants.

**Un en-tete de pages paires ne s'affiche pas sans `w:evenAndOddHeaders`**, qui
vit dans `settings.xml` et vaut pour **tout le document**, pas pour la section.
Ecrire un tel en-tete sans ce reglage produit du contenu present dans le fichier
et invisible a l'ecran : le module refuse plutot que de le laisser croire.

**Un en-tete de charte contient un logo ou un tableau**, pas du texte. Le
reecrire en trois zones les supprimerait ; le module refuse tant qu'on ne le lui
demande pas explicitement, et dit ce qui serait perdu.
"""

from __future__ import annotations

from typing import Any

from docx.document import Document as DocumentObject
from docx.enum.section import WD_ORIENT, WD_SECTION_START
from docx.oxml import OxmlElement
from docx.oxml.ns import qn as wqn
from docx.section import Section
from docx.shared import Cm
from docx.text.paragraph import Paragraph

from ..errors import DocumentError
from .schema import PPR_SEQUENCE, SECTPR_SEQUENCE, order_children

#: Jeton ecrit par l'agent -> code de champ Word. Les codes restent en anglais :
#: c'est ce que Word attend, quelle que soit la langue de l'interface.
#:
#: Les guillemets du commutateur de date sont **nus**. Les echapper d'un
#: antislash -- ce qu'une chaine brute Python fait sans le dire -- laisse
#: l'antislash dans le document : il ressort imprime a cote de la date.
FIELD_TOKENS: dict[str, str] = {
    "{PAGE}": "PAGE",
    "{PAGES}": "NUMPAGES",
    "{DATE}": 'DATE \\@ "dd/MM/yyyy"',
    "{FICHIER}": "FILENAME",
    "{TITRE}": "TITLE",
    "{CHEMIN}": "FILENAME \\p",
}

#: Valeur affichee tant qu'aucun logiciel n'a recalcule le champ. Une visionneuse
#: qui ne recalcule pas -- un export PDF fait sans Word -- montre celle-ci.
FIELD_PLACEHOLDERS: dict[str, str] = {
    "PAGE": "1",
    "NUMPAGES": "1",
    "TITLE": "(titre)",
    "FILENAME": "(fichier)",
}

#: Formats de page normalises, en centimetres. Un format nomme evite d'ecrire
#: 21 x 29,7 de memoire -- et de se tromper d'un dixieme sur A3.
PAGE_SIZES: dict[str, tuple[float, float]] = {
    "A5": (14.8, 21.0),
    "A4": (21.0, 29.7),
    "A3": (29.7, 42.0),
    "Letter": (21.59, 27.94),
    "Legal": (21.59, 35.56),
    "Tabloid": (27.94, 43.18),
}

#: Formats de numero de page, tels que `w:pgNumType/@w:fmt` les nomme.
NUMBER_FORMATS: dict[str, str] = {
    "decimal": "1, 2, 3",
    "lowerRoman": "i, ii, iii",
    "upperRoman": "I, II, III",
    "lowerLetter": "a, b, c",
    "upperLetter": "A, B, C",
}

_ORIENTATIONS = {"portrait": WD_ORIENT.PORTRAIT, "paysage": WD_ORIENT.LANDSCAPE}

_START_TYPES = {
    "page": WD_SECTION_START.NEW_PAGE,
    "continu": WD_SECTION_START.CONTINUOUS,
    "colonne": WD_SECTION_START.NEW_COLUMN,
    "page_paire": WD_SECTION_START.EVEN_PAGE,
    "page_impaire": WD_SECTION_START.ODD_PAGE,
}

#: Les six emplacements qu'une section peut porter. Word les distingue tous, et
#: un rapport dont la premiere page ne doit pas etre numerotee ne s'obtient pas
#: autrement.
PLACES = (
    "en_tete",
    "en_tete_premiere_page",
    "en_tete_pages_paires",
    "pied",
    "pied_premiere_page",
    "pied_pages_paires",
)

_ACCESSORS: dict[str, str] = {
    "en_tete": "header",
    "en_tete_premiere_page": "first_page_header",
    "en_tete_pages_paires": "even_page_header",
    "pied": "footer",
    "pied_premiere_page": "first_page_footer",
    "pied_pages_paires": "even_page_footer",
}

_TWIPS_PER_CM = 1440 / 2.54


# ------------------------------------------------------------------- lecture


def describe_sections(doc: DocumentObject) -> list[dict[str, Any]]:
    """Mise en page et en-tetes de chaque section, avec leur contenu."""
    return [_describe_section(index, s) for index, s in enumerate(doc.sections)]


def _describe_section(index: int, section: Section) -> dict[str, Any]:
    width, height = section.page_width, section.page_height
    return {
        "index": index,
        "debut": _start_label(section),
        "format": _page_size_name(width, height),
        "orientation": "paysage" if section.orientation == WD_ORIENT.LANDSCAPE else "portrait",
        "page_cm": [_cm(width), _cm(height)],
        "marges_cm": {
            "haut": _cm(section.top_margin),
            "bas": _cm(section.bottom_margin),
            "gauche": _cm(section.left_margin),
            "droite": _cm(section.right_margin),
            "reliure": _cm(section.gutter),
        },
        "distance_en_tete_cm": _cm(section.header_distance),
        "distance_pied_cm": _cm(section.footer_distance),
        "largeur_utile_cm": _usable_width_cm(section),
        "colonnes": _columns(section),
        "numerotation_des_pages": _page_numbering(section),
        "premiere_page_differente": bool(section.different_first_page_header_footer),
        "emplacements": {place: _describe_place(section, place) for place in PLACES},
    }


def _describe_place(section: Section, place: str) -> dict[str, Any]:
    part = getattr(section, _ACCESSORS[place])
    element = part._element
    return {
        "herite_de_la_section_precedente": bool(part.is_linked_to_previous),
        "paragraphes": [p.text for p in part.paragraphs],
        "tableaux": len(part.tables),
        "figures": len(element.findall(f".//{wqn('w:drawing')}"))
        + len(element.findall(f".//{wqn('w:pict')}")),
        "champs": _fields_in(part),
    }


def _fields_in(part: Any) -> list[str]:
    """Codes de champ presents, pour que l'agent ne les ecrase pas sans le voir."""
    found: list[str] = []
    for node in part._element.iter(wqn("w:instrText")):
        text = (node.text or "").strip()
        if text:
            found.append(text)
    for node in part._element.iter(wqn("w:fldSimple")):
        instruction = (node.get(wqn("w:instr")) or "").strip()
        if instruction:
            found.append(instruction)
    return found


def _columns(section: Section) -> dict[str, Any]:
    cols = section._sectPr.find(wqn("w:cols"))
    if cols is None:
        return {"nombre": 1, "espacement_cm": None, "largeurs_egales": True}
    return {
        "nombre": _int(cols.get(wqn("w:num")), 1),
        "espacement_cm": _twips_cm(cols.get(wqn("w:space"))),
        "largeurs_egales": cols.get(wqn("w:equalWidth")) not in ("0", "false"),
        "separateur": cols.get(wqn("w:sep")) in ("1", "true"),
    }


def _page_numbering(section: Section) -> dict[str, Any]:
    """`w:pgNumType` : redemarrage et format du numero de page.

    C'est ce qui distingue une preface en chiffres romains d'un corps en chiffres
    arabes. Absent, le numero suit la section precedente.
    """
    node = section._sectPr.find(wqn("w:pgNumType"))
    if node is None:
        return {"depart": None, "format": None, "note": "suit la section precedente"}
    fmt = node.get(wqn("w:fmt"))
    return {
        "depart": _int(node.get(wqn("w:start")), None),
        "format": NUMBER_FORMATS.get(str(fmt), str(fmt)) if fmt else None,
        "format_brut": str(fmt) if fmt else None,
    }


def _start_label(section: Section) -> str:
    for label, value in _START_TYPES.items():
        if section.start_type == value:
            return label
    return str(section.start_type)


def _page_size_name(width: Any, height: Any) -> str:
    if width is None or height is None:
        return "inconnu"
    w, h = sorted((_cm(width) or 0, _cm(height) or 0))
    for name, (pw, ph) in PAGE_SIZES.items():
        if abs(w - pw) < 0.2 and abs(h - ph) < 0.2:
            return name
    return "personnalise"


def _usable_width_cm(section: Section) -> float | None:
    """Largeur de la zone de texte : c'est l'origine des taquets d'en-tete."""
    if section.page_width is None:
        return None
    left = section.left_margin or 0
    right = section.right_margin or 0
    gutter = section.gutter or 0
    return round(max(int(section.page_width) - int(left) - int(right) - int(gutter), 0) / 360000, 2)


# ------------------------------------------------------------------- ecriture


def apply_page_setup(
    doc: DocumentObject, index: int, setup: dict[str, Any]
) -> list[tuple[str, str]]:
    """Applique une mise en page et rend la liste des changements, pour l'apercu.

    L'ordre compte : `format` puis `orientation`. Word stocke la largeur et la
    hauteur, pas une orientation ; passer en paysage apres avoir pose un A4 revient
    a echanger les deux, alors que l'inverse reposerait un A4 portrait par-dessus.
    """
    section = doc.sections[index]
    changes: list[tuple[str, str]] = []

    fmt = setup.get("format")
    explicite = setup.get("largeur_cm") is not None or setup.get("hauteur_cm") is not None
    if fmt and explicite:
        raise DocumentError(
            "`format` et `largeur_cm`/`hauteur_cm` se contredisent : le second "
            "l'emporterait en silence, et l'apercu montrerait deux formats. "
            "Choisis l'un ou l'autre."
        )

    if fmt:
        if fmt not in PAGE_SIZES:
            raise DocumentError(
                f"Format de page inconnu : {fmt!r}. Valeurs possibles : "
                f"{', '.join(PAGE_SIZES)}. Pour un format hors liste, donne "
                "`largeur_cm` et `hauteur_cm`."
            )
        width, height = PAGE_SIZES[fmt]
        section.page_width, section.page_height = Cm(width), Cm(height)
        changes.append(("Format", f"{fmt} ({width} x {height} cm)"))

    if explicite:
        if setup.get("largeur_cm") is None or setup.get("hauteur_cm") is None:
            raise DocumentError(
                "Un format hors liste demande `largeur_cm` **et** `hauteur_cm` : "
                "l'une sans l'autre laisserait une page a moitie redimensionnee."
            )
        section.page_width = Cm(float(setup["largeur_cm"]))
        section.page_height = Cm(float(setup["hauteur_cm"]))
        changes.append(("Format", f"{setup['largeur_cm']} x {setup['hauteur_cm']} cm"))

    orientation = setup.get("orientation")
    if orientation:
        if orientation not in _ORIENTATIONS:
            raise DocumentError(
                f"Orientation inconnue : {orientation!r}. Valeurs possibles : "
                "portrait, paysage."
            )
        wanted = _ORIENTATIONS[orientation]
        width, height = section.page_width, section.page_height
        if width is not None and height is not None:
            landscape = int(width) > int(height)
            if (wanted == WD_ORIENT.LANDSCAPE) != landscape:
                section.page_width, section.page_height = height, width
        section.orientation = wanted
        changes.append(("Orientation", orientation))

    for key, attribute, label in (
        ("marge_haut_cm", "top_margin", "Marge haute"),
        ("marge_bas_cm", "bottom_margin", "Marge basse"),
        ("marge_gauche_cm", "left_margin", "Marge gauche"),
        ("marge_droite_cm", "right_margin", "Marge droite"),
        ("reliure_cm", "gutter", "Reliure"),
        ("distance_en_tete_cm", "header_distance", "Distance en-tete"),
        ("distance_pied_cm", "footer_distance", "Distance pied"),
    ):
        value = setup.get(key)
        if value is None:
            continue
        if float(value) < 0:
            raise DocumentError(
                f"`{key}` doit etre positif ou nul. Word admet une marge haute ou "
                "basse negative, mais la passerelle ne l'offre pas : une marge "
                "negative posee par erreur fait deborder le texte hors de la page."
            )
        setattr(section, attribute, Cm(float(value)))
        changes.append((label, f"{value} cm"))

    changes += _apply_columns(section, setup)
    changes += _apply_page_numbering(section, setup)

    debut = setup.get("debut")
    if debut:
        if debut not in _START_TYPES:
            raise DocumentError(
                f"Type de debut de section inconnu : {debut!r}. Valeurs possibles : "
                f"{', '.join(_START_TYPES)}."
            )
        section.start_type = _START_TYPES[debut]
        changes.append(("Debut de section", debut))

    if setup.get("premiere_page_differente") is not None:
        voulu = bool(setup["premiere_page_differente"])
        section.different_first_page_header_footer = voulu
        changes.append(("Premiere page distincte", "oui" if voulu else "non"))
        if not voulu:
            retirees = _drop_references(section, "first")
            if retirees:
                changes.append(
                    (
                        "Nettoyage",
                        f"{retirees} reference(s) d'en-tete de premiere page retiree(s) : "
                        "sans cela, le document declarerait un en-tete qu'il n'affiche pas.",
                    )
                )

    if setup.get("pages_paires_differentes") is not None:
        voulu = bool(setup["pages_paires_differentes"])
        doc.settings.odd_and_even_pages_header_footer = voulu
        changes.append(
            (
                "Pages paires distinctes",
                ("oui" if voulu else "non")
                + " -- reglage valable pour TOUT le document, pas pour cette section",
            )
        )
        if not voulu:
            for autre in doc.sections:
                _drop_references(autre, "even")

    if not changes:
        raise DocumentError(
            "Aucun reglage fourni : precise au moins un parametre de mise en page."
        )
    # Les enfants de `w:sectPr` forment une sequence imposee : `w:cols` doit
    # preceder `w:titlePg` et `w:docGrid`. Poser un element sans le ranger produit
    # un fichier hors schema, que rien ne signale a l'ecriture.
    order_children(section._sectPr, SECTPR_SEQUENCE)
    return changes


def _apply_columns(section: Section, setup: dict[str, Any]) -> list[tuple[str, str]]:
    colonnes = setup.get("colonnes")
    if colonnes is None:
        return []
    if not isinstance(colonnes, int) or isinstance(colonnes, bool) or not 1 <= colonnes <= 12:
        raise DocumentError("`colonnes` doit etre un entier de 1 a 12.")
    cols = section._sectPr.find(wqn("w:cols"))
    if cols is None:
        cols = OxmlElement("w:cols")
        section._sectPr.append(cols)
    # Les `w:col` decrivent des largeurs individuelles. Les laisser en place en
    # passant a `equalWidth="1"` produit un etat contradictoire : trois colonnes
    # annoncees, deux largeurs declarees.
    for ancien in list(cols):
        cols.remove(ancien)
    cols.set(wqn("w:num"), str(colonnes))
    cols.set(wqn("w:equalWidth"), "1")
    espacement = setup.get("espacement_colonnes_cm")
    if espacement is not None:
        cols.set(wqn("w:space"), str(int(round(float(espacement) * _TWIPS_PER_CM))))
    if setup.get("separateur_colonnes") is not None:
        cols.set(wqn("w:sep"), "1" if setup["separateur_colonnes"] else "0")
    return [("Colonnes", str(colonnes))]


def _apply_page_numbering(section: Section, setup: dict[str, Any]) -> list[tuple[str, str]]:
    depart = setup.get("numerotation_depart")
    fmt = setup.get("numerotation_format")
    if depart is None and fmt is None:
        return []
    if fmt is not None and fmt not in NUMBER_FORMATS:
        raise DocumentError(
            f"Format de numerotation inconnu : {fmt!r}. Valeurs possibles : "
            f"{', '.join(NUMBER_FORMATS)}."
        )
    node = section._sectPr.find(wqn("w:pgNumType"))
    if node is None:
        node = OxmlElement("w:pgNumType")
        section._sectPr.append(node)
    changes: list[tuple[str, str]] = []
    if depart is not None:
        if not isinstance(depart, int) or isinstance(depart, bool) or depart < 0:
            raise DocumentError("`numerotation_depart` doit etre un entier positif ou nul.")
        node.set(wqn("w:start"), str(depart))
        changes.append(("Numerotation", f"redemarre a {depart}"))
    if fmt is not None:
        node.set(wqn("w:fmt"), fmt)
        changes.append(("Format des numeros", f"{fmt} ({NUMBER_FORMATS[fmt]})"))
    return changes


def _drop_references(section: Section, kind: str) -> int:
    """Retire les references d'en-tete et de pied d'un type donne.

    Desactiver « premiere page differente » sans retirer sa reference laisse un
    document qui declare un en-tete qu'il n'affiche pas : `describe_sections`
    rendrait alors deux renseignements contradictoires.
    """
    retirees = 0
    for tag in ("w:headerReference", "w:footerReference"):
        for node in list(section._sectPr.findall(wqn(tag))):
            if node.get(wqn("w:type")) == kind:
                section._sectPr.remove(node)
                retirees += 1
    return retirees


def write_header_footer(
    doc: DocumentObject,
    index: int,
    place: str,
    *,
    left: str = "",
    center: str = "",
    right: str = "",
    style: str | None = None,
    ecraser: bool = False,
) -> dict[str, Any]:
    """Reecrit un en-tete ou un pied en trois zones, jetons de champ compris.

    Rompt le lien avec la section precedente : sans cela, ecrire dans la section
    2 modifierait la section 1, ce qui est la surprise la plus frequente de
    l'edition des en-tetes.
    """
    if place not in _ACCESSORS:
        raise DocumentError(
            f"Emplacement inconnu : {place!r}. Valeurs possibles : {', '.join(PLACES)}."
        )
    section = doc.sections[index]

    if place.endswith("premiere_page") and not section.different_first_page_header_footer:
        raise DocumentError(
            f"La section {index} n'a pas de premiere page distincte : l'emplacement "
            f"{place!r} existerait dans le fichier sans jamais s'afficher. Active "
            "d'abord `premiere_page_differente` avec l'outil de mise en page."
        )
    if place.endswith("pages_paires") and not doc.settings.odd_and_even_pages_header_footer:
        raise DocumentError(
            "Ce document ne distingue pas les pages paires des impaires : un "
            f"{place!r} y serait present dans le fichier et invisible a l'ecran. "
            "Active d'abord `pages_paires_differentes` avec l'outil de mise en page "
            "-- attention, ce reglage vaut pour TOUT le document, pas pour une "
            "section."
        )

    part = getattr(section, _ACCESSORS[place])
    was_linked = bool(part.is_linked_to_previous)
    part.is_linked_to_previous = False
    part = getattr(section, _ACCESSORS[place])

    perdus = _existing_content(part)
    if (perdus["figures"] or perdus["tableaux"]) and not ecraser:
        raise DocumentError(
            f"Cet emplacement contient {perdus['figures']} figure(s) et "
            f"{perdus['tableaux']} tableau(x) -- typiquement le logo et la trame "
            "d'une charte. Les reecrire en trois zones les supprimerait. "
            "Pour ne changer que le texte, emploie le remplacement de texte, qui "
            "traverse aussi les en-tetes. Pour remplacer malgre tout, redemande "
            "avec `ecraser`."
        )

    paragraph = part.paragraphs[0] if part.paragraphs else part.add_paragraph()
    for extra in list(part.paragraphs[1:]):
        extra._element.getparent().remove(extra._element)
    for table in list(part.tables):
        table._tbl.getparent().remove(table._tbl)
    _clear_runs(paragraph)
    if style:
        try:
            paragraph.style = style
        except KeyError as exc:
            raise DocumentError(
                f"Style inconnu dans ce document : {style!r}. Les en-tetes utilisent "
                "d'ordinaire 'Header' et les pieds 'Footer'."
            ) from exc

    effaces = _set_tab_stops(paragraph, section)
    # Le nombre de tabulations est la distance entre la zone precedemment ecrite
    # et celle-ci, jamais une tabulation par zone : un pied dont seule la zone
    # droite est remplie en demande deux, sinon son texte s'arrete au taquet
    # centre -- et le decalage ne se voit qu'a l'impression.
    zones = (left, center, right)
    position = 0
    written: list[str] = []
    champs: list[str] = []
    for zone_index, text in enumerate(zones):
        if not text:
            continue
        for _ in range(zone_index - position):
            _add_tab(paragraph)
        position = zone_index
        champs += _write_segment(paragraph, text)
        written.append(text)

    return {
        "emplacement": place,
        "section": index,
        "lien_rompu": was_linked,
        "zones_ecrites": len(written),
        "champs": sorted(set(champs)),
        "taquets_herites_effaces": effaces,
        "contenu_supprime": perdus if (perdus["figures"] or perdus["tableaux"]) else {},
    }


def _existing_content(part: Any) -> dict[str, int]:
    element = part._element
    return {
        "figures": len(element.findall(f".//{wqn('w:drawing')}"))
        + len(element.findall(f".//{wqn('w:pict')}")),
        "tableaux": len(part.tables),
        "paragraphes": len(part.paragraphs),
    }


def _clear_runs(paragraph: Paragraph) -> None:
    for child in list(paragraph._p):
        if child.tag != wqn("w:pPr"):
            paragraph._p.remove(child)


def _inherited_tab_positions(paragraph: Paragraph) -> list[int]:
    """Positions des taquets que le style du paragraphe apporte deja.

    Un taquet de mise en forme directe **s'ajoute** a ceux du style au lieu de
    les remplacer -- la valeur `clear` du format n'existerait pas autrement. Sans
    ce releve, une zone droite s'arrete au taquet centre du style.
    """
    positions: list[int] = []
    style = paragraph.style
    seen: set[int] = set()
    while style is not None and id(style) not in seen:
        seen.add(id(style))
        fmt = getattr(style, "paragraph_format", None)
        stops = getattr(fmt, "tab_stops", None)
        if stops is not None:
            for stop in stops:
                if stop.position is not None:
                    positions.append(int(stop.position))
        style = getattr(style, "base_style", None)
    return sorted(set(positions))


def _set_tab_stops(paragraph: Paragraph, section: Section) -> int:
    """Taquet centre au milieu de la surface utile, taquet droit a son bord.

    Renvoie le nombre de taquets herites explicitement effaces, pour que
    l'apercu puisse le dire.
    """
    usable = _usable_width_cm(section)
    if usable is None:
        return 0
    herites = _inherited_tab_positions(paragraph)
    half = int(round(usable / 2 * _TWIPS_PER_CM))
    full = int(round(usable * _TWIPS_PER_CM))

    ppr = paragraph._p.get_or_add_pPr()
    for old in ppr.findall(wqn("w:tabs")):
        ppr.remove(old)
    tabs = OxmlElement("w:tabs")
    for position in herites:
        if position in (half, full):
            continue
        efface = OxmlElement("w:tab")
        efface.set(wqn("w:val"), "clear")
        efface.set(wqn("w:pos"), str(position))
        tabs.append(efface)
    for position, alignment in ((half, "center"), (full, "right")):
        tab = OxmlElement("w:tab")
        tab.set(wqn("w:val"), alignment)
        tab.set(wqn("w:pos"), str(position))
        tabs.append(tab)
    ppr.append(tabs)
    # `w:tabs` est le 11e enfant de `w:pPr` : appondu, il se retrouve apres
    # `w:spacing`, `w:jc` et `w:rPr` d'un modele existant, et le fichier sort du
    # schema sans que rien ne le signale.
    order_children(ppr, PPR_SEQUENCE)
    return len([p for p in herites if p not in (half, full)])


def _add_tab(paragraph: Paragraph) -> None:
    run = paragraph.add_run()
    run._r.append(OxmlElement("w:tab"))


def _write_segment(paragraph: Paragraph, text: str) -> list[str]:
    """Ecrit un fragment en remplacant les jetons par de vrais champs Word.

    Renvoie les codes de champ reellement poses. Les detecter zone par zone
    plutot que sur la concatenation des trois evite d'annoncer un `{PAGE}` forme
    par la fin d'une zone et le debut de la suivante.
    """
    poses: list[str] = []
    rest = text
    while rest:
        token = min(
            (t for t in FIELD_TOKENS if t in rest),
            key=lambda t: (rest.index(t), -len(t)),
            default=None,
        )
        if token is None:
            paragraph.add_run(rest)
            return poses
        before, _, rest = rest.partition(token)
        if before:
            paragraph.add_run(before)
        instruction = FIELD_TOKENS[token]
        add_field(paragraph, instruction)
        poses.append(instruction.split()[0])
    return poses


def add_field(paragraph: Paragraph, instruction: str) -> None:
    """Insere un champ Word (`PAGE`, `NUMPAGES`, `DATE`...) dans un paragraphe.

    Un champ tient en cinq `run` : debut, instruction, separateur, valeur en
    cache, fin. La valeur en cache est ce qu'affiche une visionneuse qui ne
    recalcule pas les champs -- un export PDF fait sans Word. La laisser vide
    donne un en-tete vide dans ces cas-la, d'ou une valeur pour chaque code et
    pas seulement pour les numeros de page.
    """
    begin = paragraph.add_run()
    _field_char(begin, "begin")
    instr = paragraph.add_run()
    node = OxmlElement("w:instrText")
    node.set(wqn("xml:space"), "preserve")
    node.text = f" {instruction} "
    instr._r.append(node)
    separate = paragraph.add_run()
    _field_char(separate, "separate")
    code = instruction.split()[0]
    paragraph.add_run(FIELD_PLACEHOLDERS.get(code, f"({code.lower()})"))
    end = paragraph.add_run()
    _field_char(end, "end")


def _field_char(run: Any, kind: str) -> None:
    node = OxmlElement("w:fldChar")
    node.set(wqn("w:fldCharType"), kind)
    run._r.append(node)


def _cm(value: Any) -> float | None:
    return round(int(value) / 360000, 2) if value is not None else None


def _twips_cm(value: Any) -> float | None:
    number = _int(value, None)
    return round(number / _TWIPS_PER_CM, 2) if number is not None else None


def _int(value: Any, default: Any) -> Any:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return default


__all__ = [
    "FIELD_TOKENS",
    "NUMBER_FORMATS",
    "PAGE_SIZES",
    "PLACES",
    "add_field",
    "apply_page_setup",
    "describe_sections",
    "write_header_footer",
]
