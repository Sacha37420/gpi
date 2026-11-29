"""Lecture du corps d'un document Word **dans son ordre reel**, et par tranches.

python-docx offre deux vues plates et disjointes : `doc.paragraphs` et
`doc.tables`. Aucune des deux ne dit qu'un tableau se trouve entre le paragraphe
12 et le 13, ni qu'un paragraphe vit *dans* une cellule. Sur une note de deux
pages, on s'en arrange ; sur un rapport de deux cents, l'agent reconstitue un
plan faux et insere au mauvais endroit.

Ce module rend un **flux de blocs** dans l'ordre du document, chaque bloc portant
l'index que les outils d'edition attendent. Deux numerotations coexistent donc,
et c'est voulu :

- `index` -- position dans le corps, tableaux compris. C'est le plan.
- `index_paragraphe` -- position dans `doc.paragraphs`, seule connue des outils
  d'insertion et de remplacement. Absente pour un tableau, et pour tout
  paragraphe qui vit dans une cellule.

Rendre le premier sans le second obligerait a recompter a la main ; rendre le
second seul est ce que fait la lecture actuelle, et c'est exactement ce qui
manque.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from itertools import islice
from typing import Any

from docx.document import Document as DocumentObject
from docx.oxml.ns import qn as wqn
from docx.styles import BabelFish
from docx.table import Table
from docx.text.paragraph import Paragraph

#: Racines de nom d'un style de titre, dans les langues ou Word les traduit.
#: La liste n'est pas decorative : un document allemand nomme ses titres
#: « Uberschrift 1 », et un plan bati sur le seul mot « heading » y rend zero
#: titre -- sur exactement les documents ou le plan compte le plus.
_HEADING_NAME = re.compile(
    r"^(?:heading|titre|title|titolo|t[ií]tulo|[üu]berschrift|kop|rubrik|naslov"
    r"|nag[łl][oó]wek|overskrift|otsikko|c[ií]m)\s*(\d+)?$",
    re.IGNORECASE,
)


class StyleIndex:
    """Table des styles du document, construite **une fois**.

    `paragraph.style.name` declenche, a chaque acces, une recherche XPath dans
    la partie des styles : 0,32 ms par paragraphe mesures. Sur un rapport de
    20 000 paragraphes, rendre les 200 premiers coutait 13,9 secondes -- pour une
    fenetre de lecture de 200 lignes. Le meme travail, styles indexes, prend
    22 millisecondes.

    L'index resout aussi ce que la lecture paragraphe par paragraphe ne voyait
    pas : le niveau de plan pose **dans la definition du style**, qui est
    l'endroit ou Word l'ecrit. Sans lui, un modele d'entreprise dont les styles
    sont renommes rend un plan vide.
    """

    def __init__(self, doc: DocumentObject) -> None:
        self.names: dict[str, str] = {}
        self.levels: dict[str, int | None] = {}
        based: dict[str, str] = {}
        racine = getattr(doc.styles, "element", None)
        if racine is None:  # pragma: no cover - document sans partie de styles
            return
        for node in racine.findall(wqn("w:style")):
            style_id = str(node.get(wqn("w:styleId")) or "")
            if not style_id:
                continue
            nom = node.find(wqn("w:name"))
            self.names[style_id] = str(nom.get(wqn("w:val")) if nom is not None else style_id)
            parent = node.find(wqn("w:basedOn"))
            if parent is not None:
                based[style_id] = str(parent.get(wqn("w:val")) or "")
            self.levels[style_id] = _outline_of(node)

        # Le niveau de plan se transmet par `basedOn` : un style « Chapitre 2 »
        # derive de « Heading 2 » n'en declare pas, il en herite.
        for style_id in list(self.levels):
            vus: set[str] = set()
            courant = style_id
            while self.levels.get(courant) is None and courant in based:
                if courant in vus:
                    break
                vus.add(courant)
                courant = based[courant]
                self.levels[style_id] = self.levels.get(courant)

    def name(self, style_id: str | None) -> str:
        if not style_id:
            return ""
        return BabelFish.internal2ui(self.names.get(style_id, style_id))

    def level(self, style_id: str | None) -> int | None:
        """Niveau de titre du style, par son `outlineLvl` puis par son nom."""
        if not style_id:
            return None
        niveau = self.levels.get(style_id)
        if niveau is not None:
            return niveau + 1
        for candidat in (self.names.get(style_id, ""), style_id):
            match = _HEADING_NAME.match(str(candidat).strip())
            if match:
                return int(match.group(1)) if match.group(1) else 0
            match = re.match(r"^(?:Heading|Titre)(\d+)$", str(candidat).strip())
            if match:
                return int(match.group(1))
        return None


def _outline_of(node: Any) -> int | None:
    ppr = node.find(wqn("w:pPr"))
    if ppr is None:
        return None
    niveau = ppr.find(wqn("w:outlineLvl"))
    if niveau is None:
        return None
    try:
        return int(str(niveau.get(wqn("w:val"))))
    except (TypeError, ValueError):
        return None


def style_id(item: Any) -> str | None:
    """Identifiant de style porte par un paragraphe ou un tableau, sans XPath."""
    # Un element lxml sans enfant est faux au sens booleen : `a or b` choisirait
    # le tableau la ou le paragraphe existe deja mais est vide.
    element = getattr(item, "_p", None)
    if element is None:
        element = getattr(item, "_tbl", None)
    if element is None:
        return None
    if element.tag == wqn("w:tbl"):
        pr = element.find(wqn("w:tblPr"))
        node = pr.find(wqn("w:tblStyle")) if pr is not None else None
    else:
        pr = element.find(wqn("w:pPr"))
        node = pr.find(wqn("w:pStyle")) if pr is not None else None
    return str(node.get(wqn("w:val"))) if node is not None else None


def iter_blocks(doc: DocumentObject) -> Iterator[tuple[str, Any]]:
    """Blocs de premier niveau du corps, dans l'ordre : `('paragraphe'|'tableau', objet)`."""
    for item in doc.iter_inner_content():
        yield ("tableau", item) if isinstance(item, Table) else ("paragraphe", item)


def read_blocks(
    doc: DocumentObject,
    *,
    start: int = 0,
    limit: int = 100,
    table_rows: int = 5,
) -> dict[str, Any]:
    """Tranche du corps avec son texte, tableaux resumes.

    `table_rows` borne l'apercu de *chaque* tableau : un rapport qui en contient
    quarante rendrait sinon quarante tableaux entiers dans une seule reponse.
    Pour lire un tableau en entier, c'est l'outil de lecture de tableau qu'il
    faut, avec son propre defilement.
    """
    # Le corps est parcouru **en flux** : materialiser les 20 000 blocs d'un
    # rapport pour en rendre 100 coutait 4,7 Mo de pic memoire et quatre fois le
    # temps. Le total reste exact -- la fin du flux est epuisee sans etre gardee.
    start = max(0, start)
    limit = max(1, limit)
    styles = StyleIndex(doc)
    flux = iter_blocks(doc)

    paragraph_index = 0
    table_index = 0
    total = 0
    for kind, _item in islice(flux, start):
        total += 1
        if kind == "paragraphe":
            paragraph_index += 1
        else:
            table_index += 1
    window = list(islice(flux, limit))
    total += len(window) + sum(1 for _ in flux)

    rendered: list[dict[str, Any]] = []
    for offset, (kind, item) in enumerate(window):
        if kind == "paragraphe":
            rendered.append(
                {
                    "index": start + offset,
                    "type": "paragraphe",
                    "index_paragraphe": paragraph_index,
                    "style": _style_name(item, styles),
                    "niveau_titre": heading_level(item, styles),
                    "texte": item.text,
                    "figures": _figure_count(item),
                }
            )
            paragraph_index += 1
        else:
            total_rows = len(item.rows)
            preview = [
                [cell.text.replace("\n", " ") for cell in row.cells]
                for row in item.rows[:table_rows]
            ]
            rendered.append(
                {
                    "index": start + offset,
                    "type": "tableau",
                    "index_tableau": table_index,
                    "style": _style_name(item, styles),
                    "lignes": total_rows,
                    "colonnes": len(item.columns),
                    "apercu": preview,
                    "lignes_non_montrees": max(total_rows - table_rows, 0),
                }
            )
            table_index += 1

    consumed = start + len(window)
    return {
        "total_blocs": total,
        "blocs": rendered,
        "bloc_suivant": consumed if consumed < total else None,
    }


def read_table(
    doc: DocumentObject, table_index: int, *, start: int = 0, limit: int = 50
) -> dict[str, Any]:
    """Un tableau, une fenetre de lignes. Le seul moyen de lire un long tableau.

    Les cellules fusionnees repondent au meme emplacement : `row.cells` repete la
    meme cellule pour chaque colonne couverte. Le compte de repetitions est rendu
    plutot que masque -- c'est ce qui explique un tableau qui « a des doublons ».
    """
    tables = doc.tables
    if not tables:
        return {"lignes": 0, "cellules": [], "ligne_suivante": None, "warnings": []}
    table = tables[table_index]
    total = len(table.rows)
    start = max(0, start)
    window = table.rows[start : start + max(1, limit)]

    cells: list[list[str]] = []
    for row in window:
        cells.append([cell.text.replace("\n", " ") for cell in row.cells])

    # Les fusions se comptent dans le XML et non sur les proxys. Un balayage
    # ligne par ligne ne voit que les fusions **horizontales** : une colonne
    # d'intitules fusionnee sur vingt lignes -- le cas le plus courant -- se lit
    # alors comme vingt cellules identiques, sans le moindre avertissement.
    horizontales = 0
    verticales = 0
    for tc in table._tbl.iter(wqn("w:tc")):
        pr = tc.find(wqn("w:tcPr"))
        if pr is None:
            continue
        span = pr.find(wqn("w:gridSpan"))
        largeur = _int(span.get(wqn("w:val")) if span is not None else 1)
        vmerge = pr.find(wqn("w:vMerge"))
        if vmerge is not None and vmerge.get(wqn("w:val")) not in ("restart",):
            verticales += largeur
        else:
            horizontales += max(largeur - 1, 0)

    consumed = start + len(window)
    warnings: list[str] = []
    if horizontales:
        warnings.append(
            f"{horizontales} fusion(s) horizontale(s) : la cellule est repetee sur "
            "chaque colonne couverte. Ecris dans celle de la **premiere colonne** de "
            "la fusion ; repeter l'ecriture sur les suivantes reecrit la meme cellule."
        )
    if verticales:
        warnings.append(
            f"{verticales} fusion(s) verticale(s) : le texte apparait identique sur "
            "chaque ligne couverte. Ecris dans celle de la **premiere ligne** de la "
            "fusion -- les suivantes n'ont pas de contenu propre."
        )
    return {
        "index_tableau": table_index,
        "lignes": total,
        "colonnes": len(table.columns),
        "style": _style_name(table),
        "ligne_debut": start,
        "cellules": cells,
        "ligne_suivante": consumed if consumed < total else None,
        "warnings": warnings,
    }


def outline(doc: DocumentObject) -> list[dict[str, Any]]:
    """Plan du document : titres seuls, avec leur position dans le corps.

    C'est la lecture a faire en premier sur un document long : quelques dizaines
    de lignes suffisent a situer les trois cents paragraphes qu'on ne lira pas.
    """
    plan: list[dict[str, Any]] = []
    styles = StyleIndex(doc)
    paragraph_index = 0
    for index, (kind, item) in enumerate(iter_blocks(doc)):
        if kind != "paragraphe":
            continue
        level = heading_level(item, styles)
        if level is not None and item.text.strip():
            plan.append(
                {
                    "bloc": index,
                    "index_paragraphe": paragraph_index,
                    "niveau": level,
                    "titre": item.text.strip(),
                    "style": _style_name(item, styles),
                }
            )
        paragraph_index += 1
    return plan


def statistics(doc: DocumentObject) -> dict[str, Any]:
    """Comptes qui disent si un document est « long » -- et par quel bout."""
    paragraphs = 0
    characters = 0
    words = 0
    empty = 0
    headings = 0
    styles = StyleIndex(doc)
    for kind, item in iter_blocks(doc):
        if kind != "paragraphe":
            continue
        paragraphs += 1
        text = item.text
        characters += len(text)
        words += len(text.split())
        if not text.strip():
            empty += 1
        if heading_level(item, styles) is not None:
            headings += 1

    # Le contenu des tableaux se compte sur les `w:tc` du XML, pas sur
    # `row.cells` : ce dernier repete une cellule fusionnee une fois par colonne
    # couverte, ce qui compterait son texte deux ou trois fois -- et ignore les
    # tableaux imbriques, qui ne figurent pas dans `doc.tables`.
    body = doc.element.body
    cellules = 0
    for tc in body.iter(wqn("w:tc")):
        cellules += 1
        texte = "".join(node.text or "" for node in tc.iter(wqn("w:t")))
        characters += len(texte)
        words += len(texte.split())
    return {
        "paragraphes": paragraphs,
        "paragraphes_vides": empty,
        "titres": headings,
        "tableaux": len(list(body.iter(wqn("w:tbl")))),
        "tableaux_de_premier_niveau": len(doc.tables),
        "cellules_de_tableau": cellules,
        "mots": words,
        "caracteres": characters,
        "sauts_de_page_explicites": len(body.findall(f".//{wqn('w:br')}[@{wqn('w:type')}='page']")),
        "sections": len(doc.sections),
    }


def nested_paragraphs(doc: DocumentObject) -> int:
    """Paragraphes qui vivent dans une cellule, donc absents de `doc.paragraphs`.

    Un CV ou une fiche technique met tout son contenu dans un tableau : la
    lecture par index de paragraphe y rend alors presque rien, et rien ne le
    signale. Ce compte est la pour que le signal existe.
    """
    # Le compte se fait sur le XML et non sur les proxys de python-docx, pour
    # deux raisons qui se cumulent :
    #
    # - `row.cells` rend la meme cellule une fois par colonne couverte par une
    #   fusion, et dedoublonner par `id()` ne marche pas : le proxy est libere
    #   des le tour suivant et son adresse recyclee. Deux cellules sans rapport
    #   se retrouvent alors confondues, et le compte varie d'une execution a
    #   l'autre sur le meme fichier ;
    # - `doc.tables` ne rend que le premier niveau : les cellules d'un tableau
    #   imbrique n'y sont pas.
    #
    # Chaque `w:tc` apparait exactement une fois dans l'arbre : il n'y a ni
    # dedoublonnage a faire, ni identite a deviner, et l'imbrication est couverte
    # sans effort.
    body = doc.element.body
    return sum(len(tc.findall(wqn("w:p"))) for tc in body.iter(wqn("w:tc")))


def heading_level(paragraph: Paragraph, index: StyleIndex | None = None) -> int | None:
    """Niveau de titre, ou `None`, en trois replis.

    Le niveau pose **sur le paragraphe** l'emporte -- c'est une decision de
    l'auteur. Vient ensuite celui que porte la **definition du style**, qui est
    l'endroit ou Word l'ecrit et que la lecture du seul paragraphe manquait
    entierement. Le nom du style ne sert qu'en dernier recours, parce qu'il
    depend de la langue de l'interface qui a cree le document.
    """
    ppr = paragraph._p.find(wqn("w:pPr"))
    if ppr is not None:
        node = ppr.find(wqn("w:outlineLvl"))
        if node is not None:
            value = node.get(wqn("w:val"))
            try:
                return int(str(value)) + 1
            except (TypeError, ValueError):
                pass
    table = index if index is not None else StyleIndex(_owner(paragraph))
    return table.level(style_id(paragraph))


def _owner(paragraph: Paragraph) -> Any:
    """Document auquel appartient un paragraphe, pour construire un index isole."""
    return paragraph.part.document


def _style_name(item: Any, index: StyleIndex | None = None) -> str:
    if index is not None:
        return index.name(style_id(item))
    style = getattr(item, "style", None)
    return str(style.name) if style is not None and style.name else ""


def _int(value: Any, defaut: int = 1) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return defaut


def _figure_count(paragraph: Paragraph) -> int:
    """Figures ancrees dans ce paragraphe, dessins et objets confondus."""
    total = len(paragraph._p.findall(f".//{wqn('w:drawing')}"))
    total += len(paragraph._p.findall(f".//{wqn('w:object')}"))
    return total


__all__ = [
    "StyleIndex",
    "heading_level",
    "iter_blocks",
    "nested_paragraphs",
    "outline",
    "read_blocks",
    "read_table",
    "statistics",
    "style_id",
]
