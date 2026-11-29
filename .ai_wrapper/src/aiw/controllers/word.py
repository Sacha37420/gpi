"""Controleur Word (.docx).

Meme cycle apercu / validation / application que le controleur Excel, avec une
particularite : l'apercu est calcule en **appliquant reellement la modification
a un document charge en memoire**, puis en diffant le texte avant/apres. Le
document n'est enregistre qu'apres validation. L'utilisateur voit donc le
resultat exact, pas une description approximative de l'intention.

**Deux niveaux d'ecriture, et ce n'est pas un detail d'implementation.**
python-docx traite le texte, les tableaux et les images en ligne : les
operations de `_mutate` passent par lui. Tout ce qu'il ignore -- definir un
style, poser un graphique, transplanter une figure, appliquer un modele -- passe
par `_mutate_package`, qui manipule les parties OOXML directement (voir
`aiw.office`). Les deux familles partagent le meme cycle d'apercu : ce qui
change est *comment* la modification est calculee, jamais le fait qu'elle soit
montree avant d'etre ecrite.

Une operation de mise en forme ne modifie aucun texte : son apercu ne peut donc
pas etre un diff. Ces operations rendent un `body` explicite -- « ce style
passera de 11 a 13,5 pt » -- faute de quoi la fenetre de validation afficherait
« aucune modification visible », ce qui serait faux.
"""

from __future__ import annotations

import copy
import difflib
import shutil
from datetime import datetime
from itertools import islice
from pathlib import Path
from typing import Any

from docx import Document
from docx.document import Document as DocumentObject
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml import etree

from ..config import OfficeConfig
from ..errors import DocumentError, FeatureDisabled
from ..office import body as body_reader
from ..office import charts as chart_builder
from ..office import figures as figure_tools
from ..office import sections as section_tools
from ..office import template as template_tools
from ..office.ns import (
    EMU_PER_INCH,
    NATIVE_IMAGE_SUFFIXES,
    RT_CHART,
    RT_IMAGE,
    WRITABLE_MEDIA_CONTENT_TYPES,
)
from ..office.ns import NS as ONS
from ..office.ns import qn as oqn
from ..office.numbering import read_numbering
from ..office.package import OoxmlPackage
from ..office.styles import read_styles, upsert_style
from ..office.theme import read_theme, theme_partnames
from ..security.paths import BACKUP_DIRNAME, WorkspaceGuard
from ._common import bound_result
from .excel import Preview, file_digest

WORD_SUFFIXES = (".docx",)

#: Formats acceptes par `word_add_image`. Les quatre premiers passent par
#: python-docx ; `.emf` et `.wmf` passent par l'injection OOXML directe, parce
#: que python-docx refuse une image dont il ne sait pas lire les dimensions --
#: alors que Word, lui, les affiche parfaitement.
IMAGE_SUFFIXES = (*NATIVE_IMAGE_SUFFIXES, ".emf", ".wmf")

#: Formats qu'un document peut *contenir* -- donc qu'on peut en extraire -- sans
#: que la passerelle sache les y inserer. Les distinguer evite de proposer une
#: insertion qui produirait un document repare par Word.
EXTRACT_ONLY_SUFFIXES = (".svg", ".webp", ".heic", ".glb", ".gltf", ".fbx", ".obj", ".stl")

#: Modeles capturables : un modele Word vient d'un document Word.
TEMPLATE_SUFFIXES = WORD_SUFFIXES

#: Documents dont une figure peut etre reprise. Un `.pptx` en fait partie : une
#: charge utile DrawingML est la meme des deux cotes.
FIGURE_SOURCE_SUFFIXES = (".docx", ".pptx")

OPERATIONS = (
    "append_paragraph",
    "insert_paragraph",
    "replace_paragraph",
    "delete_paragraph",
    "add_heading",
    "add_table",
    "add_image",
    "replace_text",
    "set_cell",
    "copy_table_row",
    "format_paragraph",
    "section_setup",
    "header_footer",
)

#: Operations qui travaillent sur les parties OOXML plutot que sur l'arbre
#: python-docx. Elles ont leur propre cycle d'apercu, pour la meme raison :
#: python-docx ne les sait pas faire.
PACKAGE_OPERATIONS = (
    "style_define",
    "add_chart",
    "figure_copy",
    "template_apply",
)

_MAX_DIFF_LINES = 300

#: Bornes de reponse, calibrees sur un budget de 20 000 caracteres de JSON par
#: appel -- celui que le reste de la passerelle s'impose deja (`max_result_chars`
#: de l'analyse, de la cartographie et du PDF). Une figure pese environ
#: 330 caracteres, un tableau resume environ 3 500.
_MAX_FIGURES_LISTED = 60
_MAX_TABLES_LISTED = 5

#: Plafond applique en dernier recours a chaque reponse de lecture. Les bornes
#: ci-dessus reglent le cas nominal ; celui-ci attrape les documents dont les
#: paragraphes sont anormalement longs, qu'aucun compte d'entrees ne borne.
_MAX_RESULT_CHARS = 20_000


class WordController:
    def __init__(self, cfg: OfficeConfig, guard: WorkspaceGuard) -> None:
        self.cfg = cfg
        self.guard = guard

    # ------------------------------------------------------------------------ utils

    def _path(self, path: str, *, must_exist: bool = True) -> Path:
        if not self.cfg.enabled:
            raise FeatureDisabled("Les outils Word sont desactives dans la configuration.")
        return self.guard.resolve(
            path, must_exist=must_exist, must_be_file=True, allowed_suffixes=WORD_SUFFIXES
        )

    def _open(self, path: Path) -> DocumentObject:
        try:
            return Document(str(path))
        except Exception as exc:
            raise DocumentError(f"Document illisible ({self.guard.display(path)}) : {exc}") from exc

    def _backup(self, path: Path) -> str | None:
        if not self.cfg.backup_before_write or not path.exists():
            return None
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = self.guard.internal_dir(BACKUP_DIRNAME) / f"{path.stem}-{stamp}{path.suffix}"
        shutil.copy2(path, target)
        return self.guard.display(target)

    def _check_digest(self, path: Path, expected: str | None) -> None:
        if expected is not None and file_digest(path) != expected:
            raise DocumentError(
                f"Le document {self.guard.display(path)} a change depuis l'apercu valide "
                "par l'utilisateur. L'ecriture est annulee : refais un apercu."
            )

    def _save(self, doc: DocumentObject, path: Path) -> None:
        self.guard.ensure_parent(path)
        try:
            doc.save(str(path))
        except PermissionError as exc:
            raise DocumentError(
                f"Ecriture impossible dans {self.guard.display(path)} : le fichier est "
                "probablement ouvert dans Word. Ferme-le et reessaie."
            ) from exc
        except Exception as exc:
            raise DocumentError(f"Echec de l'enregistrement : {exc}") from exc

    # ---------------------------------------------------------------------- lectures

    def describe(self, path: str) -> dict[str, Any]:
        target = self._path(path)
        doc = self._open(target)
        # Un seul index de styles pour tout le describe : lire `p.style.name` par
        # paragraphe couterait ici 12,8 secondes sur un document de 20 000
        # paragraphes, pour un renseignement qui tient en une ligne.
        index = body_reader.StyleIndex(doc)
        styles = sorted(
            {
                nom
                for nom in (index.name(body_reader.style_id(p)) for p in doc.paragraphs)
                if nom
            }
        )
        stats = body_reader.statistics(doc)
        nested = body_reader.nested_paragraphs(doc)

        warnings: list[str] = []
        if nested > stats["paragraphes"]:
            warnings.append(
                f"{nested} paragraphe(s) vivent dans des cellules de tableau, contre "
                f"{stats['paragraphes']} dans le corps : l'essentiel du contenu de ce "
                "document est dans ses tableaux. La lecture par index de paragraphe "
                "n'en montrera presque rien -- passe par `word_read_table`."
            )
        if stats["paragraphes"] > 500:
            warnings.append(
                f"Document long ({stats['paragraphes']} paragraphes, {stats['mots']} mots). "
                "Commence par `word_outline` : le plan situe le contenu sans le lire."
            )
        if stats["titres"] == 0 and stats["paragraphes"] > 30:
            warnings.append(
                "Aucun paragraphe ne porte de niveau de plan : ce document n'a pas de "
                "structure de titres, et `word_outline` rendra un plan vide."
            )

        return {
            "path": self.guard.display(target),
            "paragraphs": len(doc.paragraphs),
            "tables": len(doc.tables),
            "sections": len(doc.sections),
            "styles_used": styles,
            "statistiques": stats,
            "paragraphes_dans_les_tableaux": nested,
            "core_properties": {
                "title": doc.core_properties.title or "",
                "author": doc.core_properties.author or "",
                "modified": str(doc.core_properties.modified or ""),
            },
            "warnings": warnings,
            "note": (
                "`styles_used` ne liste que les styles portes par un paragraphe du corps."
                " Le catalogue complet -- avec le theme, les numerotations et la mise en"
                " forme effective de chaque style -- se lit avec `word_styles`."
            ),
        }

    # ------------------------------------------------------- lectures de structure

    def outline(self, path: str) -> dict[str, Any]:
        """Plan du document et comptes : la lecture a faire en premier."""
        target = self._path(path)
        doc = self._open(target)
        plan = body_reader.outline(doc)
        stats = body_reader.statistics(doc)
        warnings: list[str] = []
        if not plan:
            warnings.append(
                "Aucun titre trouve. Un plan se deduit du niveau de plan (`outlineLvl`)"
                " ou d'un style de titre : ce document n'en porte ni l'un ni l'autre."
                " Lis le corps avec `word_read_body`."
            )
        levels = sorted({entry["niveau"] for entry in plan})
        if len(levels) > 1 and levels != list(range(levels[0], levels[0] + len(levels))):
            warnings.append(
                f"Les niveaux de titre presents sautent des paliers : {levels}. Le plan"
                " reste juste, mais la hierarchie du document est irreguliere."
            )
        return _borner({
            "path": self.guard.display(target),
            "plan": plan,
            "statistiques": stats,
            "warnings": warnings,
            "note": (
                "`bloc` numerote le corps dans son ordre reel, tableaux compris ;"
                " `index_paragraphe` est celui qu'attendent word_insert_paragraph et"
                " word_replace_paragraph. Les deux changent apres toute insertion."
            ),
        })

    def read_body(
        self, path: str, start: int = 0, limit: int = 100, table_rows: int = 5
    ) -> dict[str, Any]:
        """Corps du document dans son ordre reel, par tranches.

        C'est la lecture qui manque a `word_read` : elle seule dit qu'un tableau
        se trouve entre deux paragraphes, et elle seule se pagine sur un document
        long sans rendre quarante tableaux entiers d'un coup.
        """
        target = self._path(path)
        doc = self._open(target)
        payload = body_reader.read_blocks(
            doc, start=start, limit=limit, table_rows=max(0, table_rows)
        )
        tronques = [b for b in payload["blocs"] if b.get("lignes_non_montrees")]
        warnings: list[str] = []
        if tronques:
            warnings.append(
                f"{len(tronques)} tableau(x) ne sont montres que partiellement "
                f"({table_rows} ligne(s) chacun). Lis-les entierement avec "
                "`word_read_table`, qui a son propre defilement."
            )
        return _borner({
            "path": self.guard.display(target),
            **payload,
            "warnings": warnings,
            "note": (
                "Quand `bloc_suivant` n'est pas `null`, il reste du corps : rappelle"
                " l'outil avec cette valeur en `start`."
            ),
        })

    def read_table(
        self, path: str, table: int, start: int = 0, limit: int = 50
    ) -> dict[str, Any]:
        """Un tableau, une fenetre de lignes."""
        target = self._path(path)
        doc = self._open(target)
        total = len(doc.tables)
        if total == 0:
            raise DocumentError("Ce document ne contient aucun tableau.")
        if not 0 <= table < total:
            raise DocumentError(
                f"table={table} hors limites : le document compte {total} tableau(x) "
                f"(index valides 0..{total - 1}). Relis avec word_outline."
            )
        payload = body_reader.read_table(doc, table, start=start, limit=limit)
        return {"path": self.guard.display(target), **payload}

    def styles(self, path: str, filtre: str = "utiles", nom: str = "") -> dict[str, Any]:
        """Catalogue des styles, theme et numerotations : la couche de mise en forme.

        Les trois sont rendus ensemble parce qu'ils ne se lisent pas separement :
        un style qui declare `majorHAnsi` n'a de police que par le theme, et un
        style de liste n'a de puce que par la numerotation qu'il designe.

        **Le filtre par defaut n'est pas une troncature.** Un document Word
        declare typiquement 160 styles dont l'immense majorite ne sert jamais et
        n'apparait meme pas dans son interface. Les rendre tous ferait une
        reponse de 60 000 caracteres dont 90 % de bruit, et la couper ferait
        disparaitre au hasard le style cherche. Le filtre retient ce qui est
        employe, ce qui figure dans la galerie de Word, et ce que ce document a
        cree lui-meme -- puis dit combien il en reste et comment les voir.
        """
        if filtre not in ("utiles", "tous"):
            raise DocumentError(
                f"Filtre inconnu : {filtre!r}. Valeurs possibles : 'utiles' (employes, "
                "galerie et styles maison) ou 'tous'."
            )
        target = self._path(path)
        pkg = OoxmlPackage.open(target)
        catalogue = read_styles(pkg)
        numbering = read_numbering(pkg)
        themes = [read_theme(pkg, name) for name in theme_partnames(pkg)[:2]]

        doc = self._open(target)
        index = body_reader.StyleIndex(doc)
        used = {index.name(body_reader.style_id(p)) for p in doc.paragraphs}
        for entry in catalogue["styles"]:
            entry["employe_dans_le_corps"] = entry["nom"] in used

        total = len(catalogue["styles"])
        if nom:
            retenus = [s for s in catalogue["styles"] if nom in (s["nom"], s["id"])]
            if not retenus:
                proches = [s["nom"] for s in catalogue["styles"] if nom.lower() in s["nom"].lower()]
                raise DocumentError(
                    f"Aucun style nomme {nom!r} dans ce document."
                    + (f" Noms approchants : {', '.join(proches[:8])}." if proches else "")
                )
        elif filtre == "utiles":
            retenus = [
                _resume_de_style(s)
                for s in catalogue["styles"]
                if s["employe_dans_le_corps"] or s["dans_la_galerie"] or s["personnalise"]
            ]
        else:
            retenus = [_resume_de_style(s) for s in catalogue["styles"]]

        warnings = list(catalogue["warnings"]) + list(numbering["warnings"])
        if not themes:
            warnings.append(
                "Ce document ne porte pas de theme : les styles qui declarent une "
                "police de theme (`majorHAnsi`, `minorHAnsi`) s'afficheront avec la "
                "police de repli de Word, qui depend du poste."
            )
        if len(retenus) < total:
            warnings.append(
                f"{total - len(retenus)} style(s) sur {total} ne sont pas listes : ils "
                "ne sont ni employes, ni dans la galerie de Word, ni propres a ce "
                "document. Pour en voir un precis, redemande avec son `nom` ; pour tous "
                "les voir, avec `filtre='tous'`."
            )
        return _borner({
            "path": self.guard.display(target),
            "total_styles": total,
            "styles_listes": len(retenus),
            "valeurs_par_defaut": catalogue["valeurs_par_defaut"],
            "styles": retenus,
            "themes": themes,
            "numerotations": numbering,
            "warnings": warnings,
            "note": (
                "La liste rend un apercu par style ; pour en voir un entier -- avec"
                " `defini`, ce qu'il declare lui-meme, et `effectif`, ce qui s'applique"
                " apres remontee de `base_sur` -- redemande avec son `nom`. Citer l'un"
                " sans l'autre induit en erreur."
            ),
        })

    def sections(self, path: str) -> dict[str, Any]:
        """Mise en page, en-tetes et pieds de chaque section, avec leur contenu."""
        target = self._path(path)
        doc = self._open(target)
        described = section_tools.describe_sections(doc)
        warnings: list[str] = []
        for entry in described:
            if entry["index"] == 0:
                continue
            herites = [
                place
                for place, data in entry["emplacements"].items()
                if data["herite_de_la_section_precedente"]
            ]
            if herites:
                warnings.append(
                    f"Section {entry['index']} : {len(herites)} emplacement(s) heritent"
                    " encore de la section precedente. Y ecrire modifierait aussi la"
                    " section anterieure -- l'outil d'ecriture rompt le lien d'abord,"
                    " et le signale."
                )
        return _borner({
            "path": self.guard.display(target),
            "sections": described,
            "warnings": warnings,
            "note": (
                "Les six emplacements sont distincts : `en_tete_premiere_page` ne"
                " s'affiche que si `premiere_page_differente` est vrai."
            ),
        })

    def figures(self, path: str) -> dict[str, Any]:
        """Inventaire de tout ce que le document affiche et qui n'est pas du texte."""
        target = self._path(path)
        pkg = OoxmlPackage.open(target)
        found = figure_tools.inventory(pkg, figure_tools.word_hosts(pkg))
        rendered = []
        for figure in found[:_MAX_FIGURES_LISTED]:
            pixels = None
            if figure.partname and figure.kind.startswith("image"):
                pixels = figure_tools.pixel_size(pkg.read(figure.partname))
            rendered.append(figure.to_dict(pixels=pixels))

        warnings: list[str] = []
        if len(found) > _MAX_FIGURES_LISTED:
            warnings.append(
                f"{len(found)} figures trouvees, {_MAX_FIGURES_LISTED} listees."
            )
        non_localisees = [f for f in found if not f.located]
        if non_localisees:
            warnings.append(
                f"{len(non_localisees)} figure(s) sont declarees dans les relations mais"
                " introuvables dans le XML : elles restent extractibles, pas copiables."
            )
        externes = [f for f in found if f.partname is None]
        if externes:
            warnings.append(
                f"{len(externes)} figure(s) sont liees et non embarquees : le document"
                " ne les contient pas, il pointe vers un fichier exterieur."
            )
        parts: dict[str, int] = {}
        for figure in found:
            if figure.partname:
                parts[figure.partname] = parts.get(figure.partname, 0) + 1
        partagees = {p: n for p, n in parts.items() if n > 1}
        if partagees:
            warnings.append(
                f"{len(partagees)} media(s) sont affiches a plusieurs endroits : Word"
                " n'en stocke qu'une copie. Les extraire tous rendrait le meme fichier"
                " plusieurs fois, et remplacer la partie changerait toutes les"
                " occurrences a la fois."
            )
        par_type: dict[str, int] = {}
        for figure in found:
            par_type[figure.kind] = par_type.get(figure.kind, 0) + 1
        return _borner({
            "path": self.guard.display(target),
            "total": len(found),
            "par_type": par_type,
            "figures": rendered,
            "warnings": warnings,
            "note": (
                "`index` est la reference a donner a word_figure_extract et"
                " word_figure_copy. Il change des qu'une figure est ajoutee ou retiree."
            ),
        })

    def read(
        self,
        path: str,
        start: int = 0,
        limit: int = 200,
        table_start: int = 0,
        table_limit: int = 50,
    ) -> dict[str, Any]:
        target = self._path(path)
        doc = self._open(target)
        start = max(0, int(start))
        limit = max(1, min(int(limit), 1000))
        table_start = max(0, int(table_start))
        table_limit = max(1, min(int(table_limit), 500))
        # Trancher **avant** de construire, et indexer les styles une seule fois.
        # Construire les 20 000 entrees pour en garder 200 coutait 13,9 secondes,
        # dont l'essentiel en recherches XPath du nom de style, une par
        # paragraphe. Les deux corrections ramenent la meme lecture a 22 ms.
        styles = body_reader.StyleIndex(doc)
        paragraphs = [
            {
                "index": start + offset,
                "style": styles.name(body_reader.style_id(p)),
                "text": p.text,
            }
            for offset, p in enumerate(islice(doc.paragraphs, start, start + limit))
        ]

        tables = []
        toutes = doc.tables
        for index, table in enumerate(toutes[:_MAX_TABLES_LISTED]):
            total_rows = len(table.rows)
            window = table.rows[table_start : table_start + table_limit]
            consumed = table_start + len(window)
            tables.append(
                {
                    "index": index,
                    "rows": total_rows,
                    "columns": len(table.columns),
                    "row_start": table_start,
                    "rows_returned": len(window),
                    "next_row_offset": consumed if consumed < total_rows else None,
                    "preview": [[cell.text for cell in row.cells] for row in window],
                }
            )
        note = "Les index de paragraphe changent apres toute insertion ou suppression."
        warnings: list[str] = []
        if any(t["next_row_offset"] is not None for t in tables):
            note += (
                " Un tableau au moins est tronque : rappelle l'outil avec"
                " `table_start` = `next_row_offset` pour lire la suite."
            )
            warnings.append(
                "`table_start` s'applique a **tous** les tableaux a la fois : sur un"
                " document qui en compte plusieurs, la fenetre est la meme partout."
                " Pour parcourir un tableau precis, `word_read_table` prend son index"
                " et son propre defilement."
            )
        total_paragraphs = len(doc.paragraphs)
        if start + len(paragraphs) < total_paragraphs:
            warnings.append(
                f"{total_paragraphs - start - len(paragraphs)} paragraphe(s) au-dela de"
                f" la fenetre lue : rappelle avec start={start + len(paragraphs)}."
            )
        nested = body_reader.nested_paragraphs(doc)
        if nested > total_paragraphs:
            warnings.append(
                f"{nested} paragraphe(s) vivent dans des cellules et n'apparaissent pas"
                f" ici, contre {total_paragraphs} dans le corps : cette lecture ne"
                " montre pas l'essentiel de ce document."
            )
        if len(toutes) > _MAX_TABLES_LISTED:
            warnings.append(
                f"{len(toutes)} tableaux dans ce document, {_MAX_TABLES_LISTED} montres."
                " Cette lecture rendrait sinon des dizaines de milliers de caracteres."
                " Lis chaque tableau avec `word_read_table`, qui prend son index."
            )
        if len(toutes) and total_paragraphs:
            warnings.append(
                "Cette lecture rend les paragraphes et les tableaux dans deux listes"
                " separees : elle ne dit pas ou les tableaux s'intercalent."
                " `word_read_body` rend le corps dans son ordre reel."
            )
        return _borner({
            "path": self.guard.display(target),
            "total_paragraphs": total_paragraphs,
            "paragraphs": paragraphs,
            "tables": tables,
            "warnings": warnings,
            "note": note,
        })

    # ------------------------------------------------------------------- creation

    def preview_create(self, path: str, title: str = "") -> Preview:
        target = self.guard.resolve(path, allowed_suffixes=WORD_SUFFIXES)
        exists = target.exists()
        return Preview(
            action=("Remplacer" if exists else "Creer")
            + f" le document {self.guard.display(target)}",
            details=[
                ("Fichier", self.guard.display(target)),
                ("Titre initial", title or "(aucun)"),
                ("Existe deja", "OUI - le contenu actuel sera perdu" if exists else "non"),
            ],
            digest=file_digest(target),
            payload={"path": str(target), "title": title},
        )

    def apply_create(self, preview: Preview) -> dict[str, Any]:
        target = Path(preview.payload["path"])
        self._check_digest(target, preview.digest)
        backup = self._backup(target)
        doc = Document()
        title = preview.payload.get("title") or ""
        if title:
            doc.add_heading(title, level=0)
            doc.core_properties.title = title
        self._save(doc, target)
        return {"path": self.guard.display(target), "backup": backup}

    # ------------------------------------------------------------------ duplication

    def preview_copy(self, source: str, target: str) -> Preview:
        """Duplique un document existant pour servir de modele.

        `word_create` produit un document nu : styles par defaut, aucune image,
        aucune trame. Partir d'un modele et n'en remplacer que le texte est la
        seule facon d'obtenir une mise en forme identique a l'original.
        """
        origin = self._path(source)
        destination = self.guard.resolve(target, allowed_suffixes=WORD_SUFFIXES)
        if destination == origin:
            raise DocumentError(
                "La source et la destination designent le meme fichier : la copie "
                "ecraserait le modele."
            )
        doc = self._open(origin)
        exists = destination.exists()
        return Preview(
            action=(
                ("Remplacer" if exists else "Creer")
                + f" {self.guard.display(destination)} d'apres le modele "
                + self.guard.display(origin)
            ),
            details=[
                ("Modele", self.guard.display(origin)),
                ("Destination", self.guard.display(destination)),
                (
                    "Contenu repris",
                    f"{len(doc.paragraphs)} paragraphe(s), {len(doc.tables)} tableau(x)",
                ),
                (
                    "Mise en forme",
                    "copiee a l'identique : styles, images, trames, bordures, largeurs",
                ),
            ],
            body="\n".join(_doc_lines(doc)[:_MAX_DIFF_LINES]),
            digest=file_digest(destination),
            payload={"source": str(origin), "target": str(destination)},
        )

    def apply_copy(self, preview: Preview) -> dict[str, Any]:
        origin = Path(preview.payload["source"])
        destination = Path(preview.payload["target"])
        self._check_digest(destination, preview.digest)
        backup = self._backup(destination)
        self.guard.ensure_parent(destination)
        shutil.copy2(origin, destination)
        doc = self._open(destination)
        return {
            "path": self.guard.display(destination),
            "source": self.guard.display(origin),
            "paragraphs": len(doc.paragraphs),
            "tables": len(doc.tables),
            "backup": backup,
        }

    # -------------------------------------------------------------------- edition

    def preview_edit(self, path: str, operation: str, params: dict[str, Any]) -> Preview:
        if operation not in OPERATIONS:
            raise DocumentError(
                f"Operation inconnue : {operation!r}. Valeurs possibles : {', '.join(OPERATIONS)}"
            )
        target = self._path(path)
        doc = self._open(target)
        before = _doc_lines(doc)
        summary = self._mutate(doc, operation, params)
        after = _doc_lines(doc)

        diff = list(
            difflib.unified_diff(before, after, fromfile="avant", tofile="apres", lineterm="", n=2)
        )
        resume = summary.get("body")
        if diff:
            body = "\n".join(diff[:_MAX_DIFF_LINES])
            if len(diff) > _MAX_DIFF_LINES:
                body += f"\n...[{len(diff) - _MAX_DIFF_LINES} lignes de diff supplementaires]"
            if resume:
                # Le diff seul ne dit pas toujours ce qui s'est passe : un
                # reordonnancement y ressemble a une reecriture complete. Le
                # resume l'annonce, le diff le prouve.
                body = f"{resume}\n\n{body}"
        elif resume:
            # Une mise en forme ne touche a aucun texte : son diff est vide, et
            # afficher « aucune modification » ferait valider a l'aveugle une
            # operation qui, elle, change bel et bien le document.
            body = str(resume)
        else:
            body = "Aucune modification visible du texte."

        details = [
            ("Fichier", self.guard.display(target)),
            ("Operation", operation),
            ("Paragraphes", f"{len(before)} -> {len(after)}"),
        ]
        details += summary.get("details", [])
        return Preview(
            action=summary["action"] + f" dans {self.guard.display(target)}",
            details=details,
            body=body,
            digest=file_digest(target),
            payload={"path": str(target), "operation": operation, "params": params},
        )

    def apply_edit(self, preview: Preview) -> dict[str, Any]:
        target = Path(preview.payload["path"])
        self._check_digest(target, preview.digest)
        backup = self._backup(target)
        doc = self._open(target)
        summary = self._mutate(doc, preview.payload["operation"], preview.payload["params"])
        self._save(doc, target)
        return {
            "path": self.guard.display(target),
            "operation": preview.payload["operation"],
            "result": summary.get("result", {}),
            "paragraphs": len(doc.paragraphs),
            "backup": backup,
        }

    # ------------------------------------------------------------- mutations brutes

    def _mutate(
        self, doc: DocumentObject, operation: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Applique l'operation au document en memoire. Aucun enregistrement ici."""
        if operation == "append_paragraph":
            text = _require_text(params, "text")
            style = params.get("style") or None
            _add_paragraph(doc, text, style)
            return {"action": f"Ajouter un paragraphe ({len(text)} caracteres)"}

        if operation == "insert_paragraph":
            text = _require_text(params, "text")
            index = _require_index(params, len(doc.paragraphs), allow_end=True)
            style = params.get("style") or None
            if index >= len(doc.paragraphs):
                _add_paragraph(doc, text, style)
            else:
                doc.paragraphs[index].insert_paragraph_before(text, style=style)
            return {
                "action": f"Inserer un paragraphe en position {index}",
                "details": [("Position", str(index))],
            }

        if operation == "replace_paragraph":
            text = _require_text(params, "text")
            index = _require_index(params, len(doc.paragraphs))
            paragraph = doc.paragraphs[index]
            old = paragraph.text
            _set_paragraph_text(paragraph, text)
            return {
                "action": f"Remplacer le paragraphe {index}",
                "details": [("Ancien texte", old[:120] or "(vide)")],
            }

        if operation == "delete_paragraph":
            index = _require_index(params, len(doc.paragraphs))
            paragraph = doc.paragraphs[index]
            old = paragraph.text
            element = paragraph._element
            element.getparent().remove(element)
            return {
                "action": f"SUPPRIMER le paragraphe {index}",
                "details": [("Texte supprime", old[:200] or "(vide)")],
            }

        if operation == "add_heading":
            text = _require_text(params, "text")
            level = int(params.get("level", 1))
            if not 0 <= level <= 9:
                raise DocumentError("level doit etre compris entre 0 et 9.")
            doc.add_heading(text, level=level)
            return {"action": f"Ajouter un titre de niveau {level}"}

        if operation == "add_table":
            rows = params.get("rows")
            if not isinstance(rows, list) or not rows or not all(isinstance(r, list) for r in rows):
                raise DocumentError("`rows` doit etre un tableau 2D non vide.")
            width = len(rows[0])
            if width == 0 or any(len(r) != width for r in rows):
                raise DocumentError("Toutes les lignes du tableau doivent avoir la meme largeur.")
            table = doc.add_table(rows=len(rows), cols=width)
            try:
                table.style = params.get("style") or "Table Grid"
            except KeyError:
                table.style = "Table Grid"
            for r, row in enumerate(rows):
                for c, value in enumerate(row):
                    table.cell(r, c).text = "" if value is None else str(value)
            return {
                "action": f"Ajouter un tableau {len(rows)}x{width}",
                "details": [("Dimensions", f"{len(rows)} lignes x {width} colonnes")],
            }

        if operation == "add_image":
            return self._add_image(doc, params)

        if operation == "set_cell":
            lines = params.get("lines")
            if (
                not isinstance(lines, list)
                or not lines
                or not all(isinstance(line, str) for line in lines)
            ):
                raise DocumentError(
                    "`lines` doit etre une liste non vide de chaines, une par paragraphe "
                    "de la cellule."
                )
            cell = _cell_at(doc, params)
            old = cell.text
            inherited = _set_cell_lines(cell, lines)
            details = [
                ("Ancien contenu", old.replace("\n", " ")[:200] or "(vide)"),
                ("Paragraphes ecrits", str(len(lines))),
                (
                    "Mise en forme",
                    f"heritee de la cellule ({inherited} paragraphe(s) modele)",
                ),
            ]
            if len(lines) > inherited:
                details.append(
                    (
                        "Attention",
                        f"{len(lines) - inherited} paragraphe(s) au-dela du modele "
                        "reprennent la mise en forme du dernier paragraphe non vide.",
                    )
                )
            return {
                "action": (
                    f"Remplacer la cellule [tableau {params.get('table')} "
                    f"ligne {params.get('row')} colonne {params.get('column')}]"
                ),
                "details": details,
                "result": {"paragraphs_written": len(lines), "model_paragraphs": inherited},
            }

        if operation == "copy_table_row":
            table = _table_at(doc, params)
            source_index = _require_row(table, params)
            total = len(table.rows)
            position = params.get("position")
            if position is None:
                position = total
            if isinstance(position, bool) or not isinstance(position, int):
                raise DocumentError("`position` doit etre un entier ou etre omis.")
            if not 0 <= position <= total:
                raise DocumentError(
                    f"position={position} hors limites : le tableau compte {total} ligne(s) "
                    f"(valeurs admises 0..{total}, {total} inserant en fin de tableau)."
                )
            _duplicate_row(table, source_index, position)
            return {
                "action": f"Dupliquer la ligne {source_index} du tableau en position {position}",
                "details": [
                    ("Lignes", f"{total} -> {total + 1}"),
                    ("Mise en forme", f"heritee de la ligne {source_index}"),
                ],
                "result": {"rows": len(table.rows), "inserted_at": position},
            }

        if operation == "format_paragraph":
            return self._format_paragraph(doc, params)

        if operation == "section_setup":
            index = _require_section(doc, params)
            changes = section_tools.apply_page_setup(doc, index, params)
            return {
                "action": f"Modifier la mise en page de la section {index}",
                "details": changes,
                "body": "\n".join(f"{label} : {value}" for label, value in changes),
                "result": {"section": index, "reglages": len(changes)},
            }

        if operation == "header_footer":
            index = _require_section(doc, params)
            place = str(params.get("emplacement") or "")
            result = section_tools.write_header_footer(
                doc,
                index,
                place,
                left=str(params.get("gauche") or ""),
                center=str(params.get("centre") or ""),
                right=str(params.get("droite") or ""),
                style=params.get("style") or None,
                ecraser=bool(params.get("ecraser")),
            )
            if result["zones_ecrites"] == 0:
                raise DocumentError(
                    "Les trois zones sont vides : l'appel effacerait l'en-tete sans "
                    "rien y mettre. Si c'est l'intention, dis-le en donnant un espace "
                    "dans l'une des zones."
                )
            details = [
                ("Section", str(index)),
                ("Emplacement", place),
                ("Zones ecrites", str(result["zones_ecrites"])),
            ]
            if result["champs"]:
                details.append(("Champs poses", ", ".join(result["champs"])))
            if result["taquets_herites_effaces"]:
                details.append(
                    (
                        "Taquets",
                        f"{result['taquets_herites_effaces']} taquet(s) herites du style "
                        "sont explicitement effaces : sans cela, une zone droite "
                        "s'arreterait au taquet centre du style.",
                    )
                )
            if result["contenu_supprime"]:
                perdu = result["contenu_supprime"]
                details.append(
                    (
                        "SUPPRIME",
                        f"{perdu['figures']} figure(s) et {perdu['tableaux']} tableau(x) "
                        "de cet en-tete disparaissent -- logo et trame de charte compris.",
                    )
                )
            if result["lien_rompu"]:
                details.append(
                    (
                        "Attention",
                        "cet emplacement heritait de la section precedente ; le lien "
                        "est rompu, les deux sections deviennent independantes.",
                    )
                )
            zones = [
                f"{nom} : {params.get(cle) or '(vide)'}"
                for nom, cle in (("gauche", "gauche"), ("centre", "centre"), ("droite", "droite"))
            ]
            return {
                "action": f"Ecrire {place} de la section {index}",
                "details": details,
                "body": "\n".join(zones),
                "result": result,
            }

        # replace_text
        search = _require_text(params, "search")
        replacement = params.get("replace")
        if not isinstance(replacement, str):
            raise DocumentError("`replace` doit etre une chaine (eventuellement vide).")
        match_case = bool(params.get("match_case", True))
        count, flattened = _replace_everywhere(doc, search, replacement, match_case)
        if count == 0:
            raise DocumentError(
                f"Aucune occurrence de {search!r} trouvee. Rien n'a ete modifie."
            )
        details = [("Occurrences", str(count))]
        if flattened:
            details.append(
                (
                    "Attention",
                    f"{flattened} paragraphe(s) reecrits en bloc : la mise en forme "
                    "interne (gras/italique partiels) y est perdue.",
                )
            )
        return {
            "action": f"Remplacer {count} occurrence(s) de {search!r}",
            "details": details,
            "result": {"occurrences": count, "flattened_paragraphs": flattened},
        }

    # ------------------------------------------------------------------- images

    def _add_image(self, doc: DocumentObject, params: dict[str, Any]) -> dict[str, Any]:
        """Insere une image, a la fin ou a une position donnee.

        Deux chemins, et le message dit lequel a servi : python-docx pour les
        formats dont il sait lire l'entete, injection OOXML pour `.emf` et `.wmf`
        -- que Word affiche parfaitement mais dont python-docx refuse de deduire
        les dimensions. Ce second chemin exige donc une taille explicite : la
        deviner reviendrait a l'inventer.
        """
        image_path = _require_text(params, "image_path")
        resolved = self.guard.resolve(
            image_path, must_exist=True, must_be_file=True, allowed_suffixes=IMAGE_SUFFIXES
        )
        suffix = resolved.suffix.lower()
        width_inches = params.get("width_inches")
        height_inches = params.get("height_inches")
        for key, value in (("width_inches", width_inches), ("height_inches", height_inches)):
            if value is not None and (
                not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0
            ):
                raise DocumentError(f"`{key}` doit etre un nombre strictement positif.")

        index = params.get("index")
        alignment = params.get("alignement")
        alt_text = str(params.get("texte_de_remplacement") or "")

        paragraph = self._image_paragraph(doc, index)
        if alignment:
            paragraph.alignment = _alignment(alignment)

        if suffix in NATIVE_IMAGE_SUFFIXES:
            run = paragraph.add_run()
            kwargs: dict[str, Any] = {}
            if width_inches is not None:
                kwargs["width"] = Inches(float(width_inches))
            if height_inches is not None:
                kwargs["height"] = Inches(float(height_inches))
            try:
                shape = run.add_picture(str(resolved), **kwargs)
            except Exception as exc:
                raise DocumentError(
                    f"Image illisible ({self.guard.display(resolved)}) : {exc}"
                ) from exc
            if alt_text:
                _set_alt_text(run, alt_text)
            taille = f"{shape.width / EMU_PER_INCH:.2f} x {shape.height / EMU_PER_INCH:.2f} pouces"
            chemin = "python-docx"
        else:
            if width_inches is None or height_inches is None:
                raise DocumentError(
                    f"Une image {suffix} n'embarque pas de dimensions que la passerelle "
                    "sache lire : donne `width_inches` **et** `height_inches`. Les "
                    "deviner reviendrait a inventer les proportions de la figure."
                )
            _insert_raw_picture(
                doc,
                paragraph,
                resolved.read_bytes(),
                suffix,
                cx=int(round(float(width_inches) * EMU_PER_INCH)),
                cy=int(round(float(height_inches) * EMU_PER_INCH)),
                name=resolved.name,
                description=alt_text,
            )
            taille = f"{width_inches} x {height_inches} pouces (impose)"
            chemin = "injection OOXML directe"

        return {
            "action": f"Inserer l'image {self.guard.display(resolved)}",
            "details": [
                ("Fichier image", self.guard.display(resolved)),
                ("Taille", taille),
                ("Position", "fin du document" if index is None else f"avant le bloc {index}"),
                # **Le silence etait le vrai defaut.** « (aucun) » se lit comme
                # un champ laisse vide ; l'image muette, elle, ne se voit qu'a
                # l'usage -- par quelqu'un qui emploie un lecteur d'ecran, ou
                # dans un export PDF accessible, c'est-a-dire trop tard et
                # ailleurs. La signature n'a pas change et aucun appel existant
                # ne casse : ce qui disparait, c'est l'absence d'avertissement.
                (
                    "Texte de remplacement",
                    alt_text
                    or "AUCUN - la figure sera muette pour un lecteur d'ecran "
                    "et dans un export PDF accessible",
                ),
                ("Chemin d'insertion", chemin),
            ],
            "result": {"format": suffix, "chemin": chemin},
        }

    def _image_paragraph(self, doc: DocumentObject, index: Any) -> Paragraph:
        """Paragraphe qui portera l'image : nouveau en fin, ou insere avant un bloc."""
        if index is None:
            return doc.add_paragraph()
        if not isinstance(index, int) or isinstance(index, bool):
            raise DocumentError("`index` doit etre un entier (index de bloc) ou etre omis.")
        blocks = list(body_reader.iter_blocks(doc))
        if not 0 <= index <= len(blocks):
            raise DocumentError(
                f"index={index} hors limites : le corps compte {len(blocks)} bloc(s) "
                f"(valeurs admises 0..{len(blocks)}, {len(blocks)} inserant en fin). "
                "Relis avec word_outline."
            )
        if index == len(blocks):
            return doc.add_paragraph()
        _kind, item = blocks[index]
        element = item._element if hasattr(item, "_element") else item._tbl
        paragraph = doc.add_paragraph()
        element.addprevious(paragraph._p)
        return paragraph

    # -------------------------------------------------------------- mise en forme

    def _format_paragraph(self, doc: DocumentObject, params: dict[str, Any]) -> dict[str, Any]:
        """Mise en forme directe d'un paragraphe et de ses `run`.

        La mise en forme directe l'emporte sur le style : elle est donc a reserver
        aux exceptions. Le detail le dit, parce qu'un document dont chaque
        paragraphe porte sa taille en dur ne se remet plus a la charte -- et que
        c'est exactement ce que produit un agent qui ne dispose que de cet outil.
        """
        index = _require_index(params, len(doc.paragraphs))
        paragraph = doc.paragraphs[index]
        applied: list[tuple[str, str]] = []

        style = params.get("style")
        if style:
            try:
                paragraph.style = style
            except KeyError as exc:
                raise DocumentError(
                    f"Style inconnu dans ce document : {style!r}. `word_styles` en donne "
                    "le catalogue ; `word_style_define` en cree un."
                ) from exc
            applied.append(("Style", str(style)))

        police = params.get("police") or {}
        paragraphe = params.get("paragraphe") or {}
        if not style and not police and not paragraphe:
            raise DocumentError(
                "Aucune mise en forme fournie : precise `style`, `police` ou `paragraphe`."
            )

        fmt = paragraph.paragraph_format
        for key, setter, label, unit in (
            ("retrait_gauche_cm", "left_indent", "Retrait gauche", "cm"),
            ("retrait_droite_cm", "right_indent", "Retrait droite", "cm"),
            ("retrait_premiere_ligne_cm", "first_line_indent", "Retrait 1re ligne", "cm"),
            ("espace_avant_pt", "space_before", "Espace avant", "pt"),
            ("espace_apres_pt", "space_after", "Espace apres", "pt"),
        ):
            value = paragraphe.get(key)
            if value is None:
                continue
            setattr(fmt, setter, Cm(float(value)) if unit == "cm" else Pt(float(value)))
            applied.append((label, f"{value} {unit}"))
        if paragraphe.get("alignement"):
            fmt.alignment = _alignment(paragraphe["alignement"])
            applied.append(("Alignement", str(paragraphe["alignement"])))
        if paragraphe.get("interligne") is not None:
            fmt.line_spacing = float(paragraphe["interligne"])
            applied.append(("Interligne", f"{paragraphe['interligne']} ligne(s)"))
        for key, setter, label in (
            ("saut_de_page_avant", "page_break_before", "Saut de page avant"),
            ("solidaire_du_suivant", "keep_with_next", "Solidaire du suivant"),
            ("lignes_solidaires", "keep_together", "Lignes solidaires"),
        ):
            if paragraphe.get(key) is not None:
                setattr(fmt, setter, bool(paragraphe[key]))
                applied.append((label, "oui" if paragraphe[key] else "non"))

        runs = paragraph.runs
        if police and not runs:
            runs = [paragraph.add_run("")]
        for run in runs:
            _apply_font(run.font, police)
        for key, label in (
            ("nom", "Police"),
            ("taille_pt", "Taille"),
            ("gras", "Gras"),
            ("italique", "Italique"),
            ("souligne", "Souligne"),
            ("couleur", "Couleur"),
            ("majuscules", "Majuscules"),
            ("surlignage", "Surlignage"),
        ):
            if police.get(key) is not None:
                applied.append((label, str(police[key])))

        if not applied:
            raise DocumentError("Aucun reglage reconnu dans les parametres fournis.")
        if police or paragraphe:
            applied.append(
                (
                    "Attention",
                    "mise en forme directe : elle l'emporte sur le style et survivra a "
                    "un changement de charte. Pour une regle qui se maintient, definis "
                    "un style avec word_style_define.",
                )
            )
        return {
            "action": f"Mettre en forme le paragraphe {index}",
            "details": applied,
            "body": (
                f"Paragraphe {index} : {paragraph.text[:120] or '(vide)'}\n"
                + "\n".join(f"  {label} -> {value}" for label, value in applied)
            ),
            "result": {"paragraphe": index, "reglages": len(applied)},
        }

    # ------------------------------------------------- operations au niveau OOXML

    def preview_package_edit(
        self, path: str, operation: str, params: dict[str, Any]
    ) -> Preview:
        """Apercu d'une operation qui touche aux parties du document.

        Meme discipline que `preview_edit` : la modification est reellement
        calculee, sur un paquet charge en memoire, puis jetee. Elle sera refaite a
        l'identique apres validation.
        """
        if operation not in PACKAGE_OPERATIONS:
            raise DocumentError(
                f"Operation inconnue : {operation!r}. Valeurs possibles : "
                f"{', '.join(PACKAGE_OPERATIONS)}"
            )
        target = self._path(path)
        pkg = OoxmlPackage.open(target)
        summary = self._mutate_package(pkg, operation, params)
        return Preview(
            action=summary["action"] + f" dans {self.guard.display(target)}",
            details=[("Fichier", self.guard.display(target)), ("Operation", operation)]
            + summary.get("details", []),
            body=summary.get("body"),
            digest=file_digest(target),
            payload={"path": str(target), "operation": operation, "params": params},
        )

    def apply_package_edit(self, preview: Preview) -> dict[str, Any]:
        target = Path(preview.payload["path"])
        self._check_digest(target, preview.digest)
        backup = self._backup(target)
        pkg = OoxmlPackage.open(target)
        summary = self._mutate_package(pkg, preview.payload["operation"], preview.payload["params"])
        self._save_package(pkg, target)
        return {
            "path": self.guard.display(target),
            "operation": preview.payload["operation"],
            "result": summary.get("result", {}),
            "warnings": summary.get("warnings", []),
            "backup": backup,
        }

    def _save_package(self, pkg: OoxmlPackage, path: Path) -> None:
        self.guard.ensure_parent(path)
        try:
            pkg.save(path)
        except PermissionError as exc:
            raise DocumentError(
                f"Ecriture impossible dans {self.guard.display(path)} : le fichier est "
                "probablement ouvert dans Word. Ferme-le et reessaie."
            ) from exc

    def _mutate_package(
        self, pkg: OoxmlPackage, operation: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        if operation == "style_define":
            return self._style_define(pkg, params)
        if operation == "add_chart":
            return self._add_chart(pkg, params)
        if operation == "figure_copy":
            return self._figure_copy(pkg, params)
        return self._template_apply(pkg, params)

    def _style_define(self, pkg: OoxmlPackage, params: dict[str, Any]) -> dict[str, Any]:
        name = _require_text(params, "nom")
        style_type = str(params.get("type") or "paragraphe")
        police = params.get("police") or {}
        paragraphe = params.get("paragraphe") or {}
        if not police and not paragraphe:
            raise DocumentError(
                "Un style sans mise en forme ne sert a rien : donne `police`, "
                "`paragraphe`, ou les deux."
            )
        before = {s["id"]: s for s in read_styles(pkg)["styles"]}
        style_id = str(params.get("id") or "").strip() or _style_id_from(name)
        resolved_id, created = upsert_style(
            pkg,
            style_id=style_id,
            name=name,
            style_type=style_type,
            based_on=params.get("base_sur") or None,
            next_style=params.get("style_suivant") or None,
            font=police,
            paragraph=paragraphe,
        )
        after = {s["id"]: s for s in read_styles(pkg)["styles"]}
        avant = before.get(resolved_id)
        apres = after[resolved_id]
        lines = [f"Style {resolved_id} ({name}) -- {'cree' if created else 'modifie'}"]
        for section, label in (("police", "Police"), ("paragraphe", "Paragraphe")):
            ancien = (avant or {}).get("defini", {}).get(section, {})
            nouveau = apres["defini"].get(section, {})
            for key in sorted(set(ancien) | set(nouveau)):
                if ancien.get(key) != nouveau.get(key):
                    lines.append(
                        f"  {label}.{key} : {ancien.get(key, '(herite)')} -> "
                        f"{nouveau.get(key, '(herite)')}"
                    )
        details = [
            ("Style", f"{name} (id {resolved_id})"),
            ("Type", style_type),
            ("Action", "creation" if created else "modification"),
            ("Base sur", str(params.get("base_sur") or "(rien)")),
        ]
        warnings: list[str] = []
        if not created:
            warnings.append(
                f"Le style {resolved_id} existait deja : **tout le texte qui le porte "
                "change d'apparence**, y compris dans les en-tetes et les tableaux."
            )
        return {
            "action": ("Creer" if created else "Modifier") + f" le style {name!r}",
            "details": details + [("Attention", w) for w in warnings],
            "body": "\n".join(lines),
            "result": {"id": resolved_id, "cree": created},
            "warnings": warnings,
        }

    def _add_chart(self, pkg: OoxmlPackage, params: dict[str, Any]) -> dict[str, Any]:
        kind = str(params.get("type") or "histogramme")
        categories = params.get("categories")
        series = params.get("series")
        if not isinstance(categories, list) or not isinstance(series, list):
            raise DocumentError("`categories` et `series` doivent etre des listes.")
        reserves = chart_builder.validate(kind, categories, series)

        width = float(params.get("width_inches") or 6.0)
        height = float(params.get("height_inches") or 3.5)
        if width <= 0 or height <= 0:
            raise DocumentError("`width_inches` et `height_inches` doivent etre positifs.")
        cx, cy = int(width * EMU_PER_INCH), int(height * EMU_PER_INCH)

        source, chart_part, chart_host = chart_builder.build_chart_package(
            kind=kind,
            categories=categories,
            series=series,
            title=str(params.get("titre") or ""),
            legend=params.get("legende", "bas"),
            width_emu=cx,
            height_emu=cy,
        )
        main = pkg.main_partname()
        copied = pkg.copy_part_graph(source, chart_part, root="word")
        rid = pkg.add_rel(main, RT_CHART, copied)

        graphic = etree.Element(oqn("a:graphic"))
        data = etree.SubElement(graphic, oqn("a:graphicData"))
        data.set("uri", "http://schemas.openxmlformats.org/drawingml/2006/chart")
        node = etree.SubElement(data, oqn("c:chart"))
        node.set(oqn("r:id"), rid)
        drawing = figure_tools.wrap_for_word(
            graphic,
            cx=cx,
            cy=cy,
            doc_pr_id=_next_drawing_id(pkg, main),
            name=str(params.get("titre") or "Graphique"),
            description=str(params.get("texte_de_remplacement") or ""),
        )
        _append_drawing(pkg, main, drawing, params.get("index"))

        apercu = [f"{kind} -- {len(series)} serie(s) sur {len(categories)} categorie(s)"]
        for item in series[:5]:
            valeurs = item["valeurs"]
            apercu.append(
                f"  {item.get('nom') or '(sans nom)'} : "
                + ", ".join("-" if v is None else str(v) for v in valeurs[:8])
                + (" ..." if len(valeurs) > 8 else "")
            )
        return {
            "action": f"Inserer un graphique ({kind})",
            "details": [
                ("Type", kind),
                ("Series", str(len(series))),
                ("Categories", str(len(categories))),
                ("Taille", f"{width} x {height} pouces"),
                ("Donnees", "embarquees dans le document, modifiables dans Word"),
            ]
            + [("Attention", r) for r in reserves],
            "body": "\n".join(apercu),
            "result": {"partie": copied, "type": kind},
            "warnings": reserves,
        }

    def _figure_copy(self, pkg: OoxmlPackage, params: dict[str, Any]) -> dict[str, Any]:
        source_path = _require_text(params, "source")
        origin = self.guard.resolve(
            source_path,
            must_exist=True,
            must_be_file=True,
            allowed_suffixes=FIGURE_SOURCE_SUFFIXES,
        )
        source = OoxmlPackage.open(origin)
        found = _inventory_of(source, origin.suffix.lower())
        index = params.get("figure")
        if not isinstance(index, int) or isinstance(index, bool):
            raise DocumentError("`figure` est obligatoire et doit etre un entier.")
        if not 0 <= index < len(found):
            raise DocumentError(
                f"figure={index} hors limites : {self.guard.display(origin)} compte "
                f"{len(found)} figure(s) (index valides 0..{max(len(found) - 1, 0)}). "
                "Relis son inventaire."
            )
        figure = found[index]
        graphic, forme, (cx, cy) = figure_tools.graphic_payload(source, figure)

        width = params.get("width_inches")
        height = params.get("height_inches")
        if width is not None and height is None and cx and cy:
            height = float(width) * cy / cx
        elif width is None and cx:
            width = cx / EMU_PER_INCH
            height = (cy or cx) / EMU_PER_INCH
        if not width or not height:
            raise DocumentError(
                "La figure source ne declare pas de taille et aucune n'a ete donnee : "
                "precise `width_inches`."
            )

        main = pkg.main_partname()
        copies = figure_tools.rewrite_relationships(
            graphic, source, figure.host, pkg, main, root="word"
        )
        drawing = figure_tools.wrap_for_word(
            graphic,
            cx=int(float(width) * EMU_PER_INCH),
            cy=int(float(height) * EMU_PER_INCH),
            doc_pr_id=_next_drawing_id(pkg, main),
            name=figure.name or f"Figure {index}",
            description=str(params.get("texte_de_remplacement") or figure.description),
        )
        _append_drawing(pkg, main, drawing, params.get("index"))
        return {
            "action": f"Reprendre la figure {index} ({figure.kind}) de {origin.name}",
            "details": [
                ("Source", self.guard.display(origin)),
                ("Figure", f"{index} -- {figure.kind} ({figure.name or 'sans nom'})"),
                ("Emplacement d'origine", figure.host_label),
                ("Taille", f"{float(width):.2f} x {float(height):.2f} pouces"),
                ("Parties copiees", str(len(copies)) if copies else "aucune"),
                (
                    "Nature",
                    "copie conforme : la figure et tout ce qu'elle reference sont "
                    "repris, pas re-fabriques",
                ),
            ],
            "body": (
                f"Figure {index} de {origin.name}\n"
                f"  type   : {figure.kind}\n"
                f"  forme  : {forme}\n"
                f"  parties: {', '.join(copies) if copies else '(aucune)'}"
            ),
            "result": {"type": figure.kind, "parties": copies},
        }

    def _template_apply(self, pkg: OoxmlPackage, params: dict[str, Any]) -> dict[str, Any]:
        name = _require_text(params, "modele")
        skeleton_path = self._template_path(name, ".docx")
        if not skeleton_path.exists():
            raise DocumentError(
                f"Modele inconnu : {name!r}. Aucun fichier {self.guard.display(skeleton_path)}. "
                "Capture-le d'abord depuis un document source avec word_template_capture."
            )
        model = OoxmlPackage.open(skeleton_path)
        coverage = template_tools.style_coverage(pkg, model)
        applied = template_tools.apply_style_layer(pkg, model)

        details = [
            ("Modele", name),
            ("Parties appliquees", ", ".join(applied["parties_appliquees"]) or "aucune"),
            (
                "Recouvrement des styles",
                f"{coverage['styles_couverts']}/{coverage['styles_employes']} "
                f"({coverage['taux_de_recouvrement_pct']} %)",
            ),
        ]
        if applied["parties_absentes_du_modele"]:
            details.append(
                ("Absentes du modele", ", ".join(applied["parties_absentes_du_modele"]))
            )
        details += [("Attention", w) for w in coverage["warnings"]]

        lines = [
            f"Modele : {name}",
            f"Styles employes par le document : {coverage['styles_employes']}",
            f"Couverts par le modele          : {coverage['styles_couverts']}"
            f" ({coverage['taux_de_recouvrement_pct']} %)",
        ]
        if coverage["styles_manquants"]:
            lines.append("Retomberont sur Normal :")
            lines += [f"  - {s}" for s in coverage["styles_manquants"][:25]]
            if len(coverage["styles_manquants"]) > 25:
                lines.append(f"  ... et {len(coverage['styles_manquants']) - 25} autres")
        return {
            "action": f"Appliquer le modele {name!r}",
            "details": details,
            "body": "\n".join(lines),
            "result": {**applied, "recouvrement": coverage},
            "warnings": coverage["warnings"],
        }

    # ------------------------------------------------------------------ modeles

    def _template_dir(self) -> Path:
        return self.guard.internal_dir(template_tools.TEMPLATE_DIRNAME)

    def _template_path(self, name: str, suffix: str) -> Path:
        """Chemin d'un modele. Un nom nettoye en silence serait un nom perdu.

        Corriger `../charte` en `charte` marcherait, et l'utilisateur croirait
        avoir enregistre ailleurs. Le refus nomme ce qui gene.
        """
        safe = "".join(c for c in name if c.isalnum() or c in "-_ ").strip()
        if not safe or safe != name.strip():
            raise DocumentError(
                f"Nom de modele invalide : {name!r}. Lettres, chiffres, tirets, "
                "soulignes et espaces uniquement -- pas de separateur de chemin. "
                "Le modele est range dans un dossier de service, son nom ne le "
                "designe pas."
            )
        return self._template_dir() / f"{safe}{suffix}"

    def list_templates(self) -> dict[str, Any]:
        """Modeles disponibles dans le dossier autorise, avec leur descripteur."""
        folder = self._template_dir()
        entries = []
        for skeleton in sorted(folder.glob("*.docx")):
            descriptor = skeleton.with_suffix(".json")
            payload: dict[str, Any] = {}
            if descriptor.exists():
                payload = template_tools.read_descriptor(descriptor.read_bytes())
            entries.append(
                {
                    "nom": skeleton.stem,
                    "fichier": self.guard.display(skeleton),
                    "taille_octets": skeleton.stat().st_size,
                    "capture_le": payload.get("capture_le"),
                    "nombre_de_styles": payload.get("nombre_de_styles"),
                    "listes": payload.get("listes"),
                    "en_tetes": payload.get("en_tetes"),
                }
            )
        return {
            "dossier": self.guard.display(folder),
            "modeles": entries,
            "note": (
                "Un modele porte la couche de style d'un document source : styles,"
                " theme, numerotations, mise en page, en-tetes et pieds. Jamais son"
                " texte."
            ),
        }

    def preview_template_capture(self, source: str, name: str) -> Preview:
        origin = self._path(source)
        pkg = OoxmlPackage.open(origin)
        skeleton, notes = template_tools.capture_word(pkg)
        descriptor = template_tools.describe_template(skeleton, kind="word")
        descriptor["source"] = self.guard.display(origin)
        descriptor["source_digest"] = file_digest(origin)

        destination = self._template_path(name, ".docx")
        exists = destination.exists()
        themes = descriptor.get("themes") or [{}]
        return Preview(
            action=("Remplacer" if exists else "Enregistrer")
            + f" le modele {name!r} d'apres {self.guard.display(origin)}",
            details=[
                ("Source", self.guard.display(origin)),
                ("Modele", self.guard.display(destination)),
                ("Styles repris", str(descriptor.get("nombre_de_styles", 0))),
                ("Listes reprises", str(descriptor.get("listes", 0))),
                ("En-tetes et pieds repris", str(descriptor.get("en_tetes", 0))),
                ("Theme", str(themes[0].get("nom") or "(aucun)")),
                ("Existe deja", "OUI - il sera remplace" if exists else "non"),
            ]
            + [("Note", n) for n in notes],
            body=_template_body(descriptor, notes),
            digest=file_digest(destination),
            payload={
                "source": str(origin),
                "target": str(destination),
                "descriptor": descriptor,
            },
        )

    def apply_template_capture(self, preview: Preview) -> dict[str, Any]:
        origin = Path(preview.payload["source"])
        destination = Path(preview.payload["target"])
        self._check_digest(destination, preview.digest)
        skeleton, notes = template_tools.capture_word(OoxmlPackage.open(origin))
        self.guard.ensure_parent(destination)
        skeleton.save(destination)
        destination.with_suffix(".json").write_bytes(
            template_tools.write_descriptor(preview.payload["descriptor"])
        )
        return {
            "modele": destination.stem,
            "fichier": self.guard.display(destination),
            "descripteur": self.guard.display(destination.with_suffix(".json")),
            "notes": notes,
        }

    def preview_create_from_template(self, path: str, name: str, title: str = "") -> Preview:
        skeleton = self._template_path(name, ".docx")
        if not skeleton.exists():
            raise DocumentError(
                f"Modele inconnu : {name!r}. Aucun fichier "
                f"{self.guard.display(skeleton)}. Capture-le d'abord avec "
                "word_template_capture, ou appelle word_templates pour voir la liste."
            )
        destination = self.guard.resolve(path, allowed_suffixes=WORD_SUFFIXES)
        exists = destination.exists()
        descriptor_path = skeleton.with_suffix(".json")
        descriptor = (
            template_tools.read_descriptor(descriptor_path.read_bytes())
            if descriptor_path.exists()
            else {}
        )
        return Preview(
            action=("Remplacer" if exists else "Creer")
            + f" {self.guard.display(destination)} d'apres le modele {name!r}",
            details=[
                ("Modele", name),
                ("Destination", self.guard.display(destination)),
                ("Titre initial", title or "(aucun)"),
                ("Styles disponibles", str(descriptor.get("nombre_de_styles", "?"))),
                ("Existe deja", "OUI - le contenu actuel sera perdu" if exists else "non"),
            ],
            digest=file_digest(destination),
            payload={"skeleton": str(skeleton), "target": str(destination), "title": title},
        )

    def apply_create_from_template(self, preview: Preview) -> dict[str, Any]:
        skeleton = Path(preview.payload["skeleton"])
        destination = Path(preview.payload["target"])
        self._check_digest(destination, preview.digest)
        backup = self._backup(destination)
        self.guard.ensure_parent(destination)
        shutil.copy2(skeleton, destination)
        title = preview.payload.get("title") or ""
        if title:
            doc = self._open(destination)
            doc.add_heading(title, level=0)
            doc.core_properties.title = title
            self._save(doc, destination)
        return {
            "path": self.guard.display(destination),
            "modele": skeleton.stem,
            "backup": backup,
        }

    # --------------------------------------------------------- extraction figures

    def preview_figure_extract(
        self, path: str, indexes: list[int], folder: str
    ) -> Preview:
        target = self._path(path)
        pkg = OoxmlPackage.open(target)
        found = figure_tools.inventory(pkg, figure_tools.word_hosts(pkg))
        return _extract_preview(self.guard, target, pkg, found, indexes, folder)

    def apply_figure_extract(self, preview: Preview) -> dict[str, Any]:
        target = Path(preview.payload["path"])
        pkg = OoxmlPackage.open(target)
        return _extract_apply(self.guard, pkg, preview)


# --------------------------------------------------------------------------- aides


def _resume_de_style(entry: dict[str, Any]) -> dict[str, Any]:
    """Vue liste d'un style : de quoi choisir, pas de quoi tout savoir.

    Un style complet -- `defini`, `effectif`, chaine d'heritage, bordures de
    tableau -- pese pres de 700 caracteres. Quarante styles en font 28 000, et le
    catalogue cesse alors d'informer. La vue liste porte de quoi **reconnaitre**
    un style ; `nom` en rend un seul, entier.
    """
    effectif = entry.get("effectif", {})
    police = effectif.get("police", {})
    paragraphe = effectif.get("paragraphe", {})
    apercu = []
    if police.get("nom") or police.get("police_du_theme"):
        apercu.append(str(police.get("nom") or f"theme:{police['police_du_theme']}"))
    if police.get("taille_pt"):
        apercu.append(f"{police['taille_pt']} pt")
    for cle, libelle in (("gras", "gras"), ("italique", "italique")):
        if police.get(cle):
            apercu.append(libelle)
    if paragraphe.get("alignement"):
        apercu.append(str(paragraphe["alignement"]))
    return {
        "id": entry["id"],
        "nom": entry["nom"],
        "type": entry["type"],
        "base_sur": entry["base_sur"],
        "dans_la_galerie": entry["dans_la_galerie"],
        "personnalise": entry["personnalise"],
        "verrouille": entry["verrouille"],
        "employe_dans_le_corps": entry["employe_dans_le_corps"],
        "apercu": ", ".join(apercu) or "(tout herite)",
    }


def _borner(payload: dict[str, Any]) -> dict[str, Any]:
    """Ramene une reponse de lecture sous le budget, en disant ce qui a ete coupe.

    Les bornes d'entrees -- tant de blocs, tant de figures -- reglent le cas
    nominal. Celle-ci attrape ce qu'aucun compte d'entrees ne borne : un document
    dont les paragraphes sont anormalement longs.

    Le curseur est **recalcule** apres la coupe. Sans cela, `bloc_suivant`
    pointerait au-dela de ce qui a ete rendu, et l'agent sauterait du contenu en
    croyant l'avoir lu -- precisement le danger que ce bornage existe pour
    ecarter.
    """
    borne = bound_result(payload, _MAX_RESULT_CHARS)
    blocs = borne.get("blocs")
    if borne.get("truncated") and isinstance(blocs, list):
        if blocs:
            dernier = blocs[-1].get("index")
            if isinstance(dernier, int):
                total = borne.get("total_blocs")
                suivant = dernier + 1
                borne["bloc_suivant"] = suivant if suivant < (total or 0) else None
        else:
            borne["bloc_suivant"] = payload.get("blocs", [{}])[0].get("index")
    return borne


_ALIGNMENTS: dict[str, Any] = {
    "gauche": WD_ALIGN_PARAGRAPH.LEFT,
    "centre": WD_ALIGN_PARAGRAPH.CENTER,
    "droite": WD_ALIGN_PARAGRAPH.RIGHT,
    "justifie": WD_ALIGN_PARAGRAPH.JUSTIFY,
}


def _alignment(value: Any) -> Any:
    if value not in _ALIGNMENTS:
        raise DocumentError(
            f"Alignement inconnu : {value!r}. Valeurs possibles : "
            f"{', '.join(sorted(_ALIGNMENTS))}."
        )
    return _ALIGNMENTS[value]


def _apply_font(font: Any, spec: dict[str, Any]) -> None:
    """Applique une description de police a un `run`, en refusant l'a-peu-pres."""
    if spec.get("nom"):
        font.name = str(spec["nom"])
    if spec.get("taille_pt") is not None:
        size = spec["taille_pt"]
        if not isinstance(size, (int, float)) or isinstance(size, bool) or not 1 <= size <= 1638:
            raise DocumentError("`taille_pt` doit etre un nombre entre 1 et 1638.")
        font.size = Pt(float(size))
    for key, attribute in (
        ("gras", "bold"),
        ("italique", "italic"),
        ("souligne", "underline"),
        ("barre", "strike"),
        ("majuscules", "all_caps"),
        ("petites_majuscules", "small_caps"),
    ):
        if spec.get(key) is not None:
            setattr(font, attribute, bool(spec[key]))
    if spec.get("couleur"):
        font.color.rgb = _rgb(spec["couleur"])
    if spec.get("surlignage"):
        from docx.enum.text import WD_COLOR_INDEX

        nom = str(spec["surlignage"]).upper()
        try:
            font.highlight_color = getattr(WD_COLOR_INDEX, nom)
        except AttributeError as exc:
            valides = sorted(
                m for m in dir(WD_COLOR_INDEX) if m.isupper() and not m.startswith("_")
            )
            raise DocumentError(
                f"Surlignage inconnu : {spec['surlignage']!r}. Valeurs possibles : "
                f"{', '.join(valides)}."
            ) from exc


def _rgb(value: Any) -> RGBColor:
    text = str(value).strip().lstrip("#").upper()
    if len(text) != 6 or any(c not in "0123456789ABCDEF" for c in text):
        raise DocumentError(
            f"Couleur invalide : {value!r}. Attendu six chiffres hexadecimaux, "
            "par exemple '1F4E79' ou '#1F4E79'."
        )
    return RGBColor.from_string(text)


def _set_alt_text(run: Any, text: str) -> None:
    """Pose le texte de remplacement sur le dessin que ce `run` vient de recevoir.

    Ce n'est pas de la decoration : sans lui, la figure est muette pour un lecteur
    d'ecran et pour l'export PDF accessible.
    """
    for node in run._r.iter(qn("wp:docPr")):
        node.set("descr", text)
        return


def _require_section(doc: DocumentObject, params: dict[str, Any]) -> int:
    value = params.get("section", 0)
    if not isinstance(value, int) or isinstance(value, bool):
        raise DocumentError("`section` doit etre un entier.")
    total = len(doc.sections)
    if not 0 <= value < total:
        raise DocumentError(
            f"section={value} hors limites : le document compte {total} section(s) "
            f"(index valides 0..{total - 1}). Relis avec word_sections."
        )
    return value


def _style_id_from(name: str) -> str:
    """Identifiant de style deduit d'un nom lisible. Word veut un jeton sans espace."""
    cleaned = "".join(c for c in name if c.isalnum())
    return cleaned or "StyleAIW"


def _inventory_of(pkg: OoxmlPackage, suffix: str) -> list[figure_tools.Figure]:
    hosts = (
        figure_tools.pptx_hosts(pkg) if suffix == ".pptx" else figure_tools.word_hosts(pkg)
    )
    return figure_tools.inventory(pkg, hosts)


def _next_drawing_id(pkg: OoxmlPackage, partname: str) -> int:
    """Identifiant libre pour un `wp:docPr`. Deux dessins de meme id cassent le document."""
    used = {0}
    for node in pkg.xml(partname).iter():
        if not isinstance(node.tag, str) or not node.tag.endswith("}docPr"):
            continue
        try:
            used.add(int(str(node.get("id"))))
        except (TypeError, ValueError):
            continue
    return max(used) + 1


def _append_drawing(
    pkg: OoxmlPackage, partname: str, drawing: etree._Element, index: Any
) -> None:
    """Pose un dessin dans son propre paragraphe, en fin de corps ou avant un bloc."""
    root = pkg.xml(partname)
    body = root.find(oqn("w:body"))
    if body is None:
        raise DocumentError("Ce document n'a pas de corps exploitable.")
    paragraph = etree.Element(oqn("w:p"))
    run = etree.SubElement(paragraph, oqn("w:r"))
    run.append(drawing)

    blocks = [c for c in body if c.tag in (oqn("w:p"), oqn("w:tbl"))]
    if index is None:
        sect = body.find(oqn("w:sectPr"))
        if sect is not None:
            sect.addprevious(paragraph)
        else:
            body.append(paragraph)
    else:
        if not isinstance(index, int) or isinstance(index, bool):
            raise DocumentError("`index` doit etre un entier (index de bloc) ou etre omis.")
        if not 0 <= index <= len(blocks):
            raise DocumentError(
                f"index={index} hors limites : le corps compte {len(blocks)} bloc(s) "
                f"(valeurs admises 0..{len(blocks)}). Relis avec word_outline."
            )
        if index == len(blocks):
            body.append(paragraph)
        else:
            blocks[index].addprevious(paragraph)
    pkg.set_xml(partname, root)


def _insert_raw_picture(
    doc: DocumentObject,
    paragraph: Paragraph,
    data: bytes,
    suffix: str,
    *,
    cx: int,
    cy: int,
    name: str,
    description: str,
) -> None:
    """Insere une image dont python-docx refuse de lire l'entete (`.emf`, `.wmf`).

    Le refus de python-docx porte sur la *lecture des dimensions*, pas sur la
    validite du format : Word affiche parfaitement un metafichier. On cree donc la
    partie et sa relation a la main, et on ecrit le `w:drawing` avec la taille que
    l'appelant a donnee -- puisque, precisement, personne ici ne sait la deduire.
    """
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part

    package = doc.part.package
    existing = {str(part.partname).lower() for part in package.iter_parts()}
    number = 1
    while f"/word/media/image{number}{suffix}".lower() in existing:
        number += 1
    partname = PackURI(f"/word/media/image{number}{suffix}")
    content_type = WRITABLE_MEDIA_CONTENT_TYPES[suffix]
    image_part = Part(partname, content_type, data, package)
    rid = doc.part.relate_to(image_part, RT_IMAGE)

    graphic = etree.Element(
        oqn("a:graphic"), nsmap={"a": ONS["a"], "pic": ONS["pic"], "r": ONS["r"]}
    )
    graphic_data = etree.SubElement(graphic, oqn("a:graphicData"))
    graphic_data.set("uri", "http://schemas.openxmlformats.org/drawingml/2006/picture")
    pic = etree.SubElement(graphic_data, oqn("pic:pic"))
    nv = etree.SubElement(pic, oqn("pic:nvPicPr"))
    cnv = etree.SubElement(nv, oqn("pic:cNvPr"))
    cnv.set("id", "0")
    cnv.set("name", name)
    if description:
        cnv.set("descr", description)
    etree.SubElement(nv, oqn("pic:cNvPicPr"))
    fill = etree.SubElement(pic, oqn("pic:blipFill"))
    blip = etree.SubElement(fill, oqn("a:blip"))
    blip.set(oqn("r:embed"), rid)
    etree.SubElement(etree.SubElement(fill, oqn("a:stretch")), oqn("a:fillRect"))
    shape = etree.SubElement(pic, oqn("pic:spPr"))
    xfrm = etree.SubElement(shape, oqn("a:xfrm"))
    off = etree.SubElement(xfrm, oqn("a:off"))
    off.set("x", "0")
    off.set("y", "0")
    ext = etree.SubElement(xfrm, oqn("a:ext"))
    ext.set("cx", str(cx))
    ext.set("cy", str(cy))
    geom = etree.SubElement(shape, oqn("a:prstGeom"))
    geom.set("prst", "rect")
    etree.SubElement(geom, oqn("a:avLst"))

    drawing = figure_tools.wrap_for_word(
        graphic,
        cx=cx,
        cy=cy,
        doc_pr_id=_next_doc_pr_id(doc),
        name=name,
        description=description,
    )
    run = paragraph.add_run()
    run._r.append(etree.fromstring(etree.tostring(drawing)))


def _next_doc_pr_id(doc: DocumentObject) -> int:
    """Identifiant de dessin libre dans le corps du document.

    Deux `wp:docPr` de meme identifiant dans une partie : Word n'en garde qu'un.
    Le defaut ne se voit qu'a la troisieme image, quand la premiere disparait.
    """
    used = {0}
    for node in doc.element.body.iter(qn("wp:docPr")):
        try:
            used.add(int(str(node.get("id"))))
        except (TypeError, ValueError):
            continue
    return max(used) + 1


def _template_body(descriptor: dict[str, Any], notes: list[str]) -> str:
    lines = [f"Modele capture depuis {descriptor.get('source', '?')}"]
    themes = descriptor.get("themes") or []
    if themes:
        theme = themes[0]
        couleurs = theme.get("couleurs") or {}
        polices = theme.get("polices") or {}
        lines.append(f"Theme : {theme.get('nom') or '(sans nom)'}")
        accents = [
            f"{couleurs[k]['role']}={couleurs[k]['valeur']}"
            for k in ("accent1", "accent2", "accent3")
            if k in couleurs
        ]
        if accents:
            lines.append("  couleurs : " + ", ".join(accents))
        if polices.get("titres") or polices.get("corps"):
            lines.append(
                "  polices  : titres="
                + str((polices.get("titres") or {}).get("police", "?"))
                + ", corps="
                + str((polices.get("corps") or {}).get("police", "?"))
            )
    galerie = [s for s in descriptor.get("styles", []) if s.get("dans_la_galerie")]
    if galerie:
        lines.append(f"Styles de la galerie ({len(galerie)}) :")
        lines += [f"  - {s['nom']} ({s['type']})" for s in galerie[:20]]
        if len(galerie) > 20:
            lines.append(f"  ... et {len(galerie) - 20} autres")
    lines += [f"Note : {n}" for n in notes]
    return "\n".join(lines)


def _extract_preview(
    guard: WorkspaceGuard,
    target: Path,
    pkg: OoxmlPackage,
    found: list[figure_tools.Figure],
    indexes: list[int],
    folder: str,
) -> Preview:
    """Apercu commun a l'extraction de figures, Word et PowerPoint.

    Groupe volontairement plusieurs figures en un seul apercu : extraire les huit
    illustrations d'un rapport ne doit pas ouvrir huit fenetres.
    """
    if not indexes:
        raise DocumentError("Aucune figure demandee : donne au moins un index.")
    destination = guard.resolve(folder or ".", must_be_dir=True)
    chosen: list[figure_tools.Figure] = []
    for index in indexes:
        if not isinstance(index, int) or isinstance(index, bool):
            raise DocumentError("Les index de figure doivent etre des entiers.")
        if not 0 <= index < len(found):
            raise DocumentError(
                f"figure={index} hors limites : ce document compte {len(found)} "
                f"figure(s) (index valides 0..{max(len(found) - 1, 0)})."
            )
        figure = found[index]
        if figure.partname is None:
            raise DocumentError(
                f"La figure {index} n'est pas embarquee dans le document : elle pointe "
                "vers un fichier exterieur. Il n'y a rien a extraire."
            )
        chosen.append(figure)

    plan: list[dict[str, str]] = []
    used: set[str] = set()
    total = 0
    for figure in chosen:
        filename = figure_tools.suggested_filename(figure)
        stem, dot, suffix = filename.rpartition(".")
        counter = 2
        while filename.lower() in used:
            filename = f"{stem}-{counter}{dot}{suffix}"
            counter += 1
        used.add(filename.lower())
        size = len(pkg.read(figure.partname or ""))
        total += size
        plan.append(
            {
                "index": str(figure.index),
                "type": figure.kind,
                "partie": figure.partname or "",
                "fichier": guard.display(destination / filename),
                "taille": f"{size / 1024:.1f} ko",
            }
        )

    return Preview(
        action=f"Extraire {len(plan)} figure(s) de {guard.display(target)}",
        details=[
            ("Document", guard.display(target)),
            ("Dossier de destination", guard.display(destination)),
            ("Fichiers ecrits", str(len(plan))),
            ("Volume total", f"{total / 1024:.1f} ko"),
        ],
        body="\n".join(
            f"[{p['index']}] {p['type']:<18} {p['taille']:>10}  ->  {p['fichier']}"
            for p in plan
        ),
        digest=None,
        payload={
            "path": str(target),
            "folder": str(destination),
            "plan": [
                {"partie": figure.partname, "fichier": entry["fichier"]}
                for figure, entry in zip(chosen, plan, strict=True)
            ],
        },
    )


def _extract_apply(
    guard: WorkspaceGuard, pkg: OoxmlPackage, preview: Preview
) -> dict[str, Any]:
    folder = Path(preview.payload["folder"])
    written: list[dict[str, Any]] = []
    for entry in preview.payload["plan"]:
        destination = folder / Path(entry["fichier"]).name
        guard.ensure_parent(destination)
        data = pkg.read(entry["partie"])
        destination.write_bytes(data)
        written.append(
            {
                "fichier": guard.display(destination),
                "taille_octets": len(data),
                "source": entry["partie"],
            }
        )
    return {
        "dossier": guard.display(folder),
        "fichiers": written,
        "total": len(written),
    }


def _add_paragraph(doc: DocumentObject, text: str, style: str | None) -> None:
    try:
        doc.add_paragraph(text, style=style)
    except KeyError as exc:
        raise DocumentError(
            f"Style inconnu dans ce document : {style!r}. Utilise word_describe pour "
            "voir les styles disponibles."
        ) from exc


def _set_paragraph_text(paragraph: Any, text: str) -> None:
    """Remplace le texte en conservant la mise en forme du premier `run`."""
    runs = paragraph.runs
    if not runs:
        paragraph.add_run(text)
        return
    runs[0].text = text
    for run in runs[1:]:
        run.text = ""


def _table_at(doc: DocumentObject, params: dict[str, Any]) -> Table:
    index = _require_int(params, "table")
    total = len(doc.tables)
    if total == 0:
        raise DocumentError("Ce document ne contient aucun tableau.")
    if not 0 <= index < total:
        raise DocumentError(
            f"table={index} hors limites : le document compte {total} tableau(x) "
            f"(index valides 0..{total - 1}). Relis avec word_read."
        )
    return doc.tables[index]


def _require_row(table: Table, params: dict[str, Any]) -> int:
    value = _require_int(params, "row")
    total = len(table.rows)
    if not 0 <= value < total:
        raise DocumentError(
            f"row={value} hors limites : ce tableau compte {total} ligne(s) "
            f"(index valides 0..{total - 1}). Relis avec word_read."
        )
    return value


def _cell_at(doc: DocumentObject, params: dict[str, Any]) -> Any:
    table = _table_at(doc, params)
    row = _require_row(table, params)
    column = _require_int(params, "column")
    total = len(table.columns)
    if not 0 <= column < total:
        raise DocumentError(
            f"column={column} hors limites : ce tableau compte {total} colonne(s) "
            f"(index valides 0..{total - 1}). Relis avec word_read."
        )
    return table.cell(row, column)


def _set_cell_lines(cell: Any, lines: list[str]) -> int:
    """Reecrit une cellule en heritant de la mise en forme qu'elle porte deja.

    La ligne `i` reprend celle du paragraphe `i` de la cellule d'origine ; au-dela,
    celle du dernier paragraphe non vide. Un modele dont la premiere ligne est un
    intitule en gras et les suivantes des puces se retrouve donc tel quel, a
    condition de fournir les lignes dans le meme ordre.

    Seuls les `w:p` sont remplaces : la mise en forme de la cellule elle-meme
    (trame de fond, bordures, marges, fusion) n'est pas touchee.

    Renvoie le nombre de paragraphes modeles disponibles, pour que l'appelant
    puisse signaler ce qui a du etre extrapole.
    """
    models = [copy.deepcopy(p._element) for p in cell.paragraphs]
    if not models:
        raise DocumentError(
            "Cette cellule ne contient aucun paragraphe : il n'y a aucune mise en "
            "forme dont heriter."
        )
    fallback = models[-1]
    for element in reversed(models):
        if "".join(element.itertext()).strip():
            fallback = element
            break

    tc = cell._tc
    for element in list(tc.findall(qn("w:p"))):
        tc.remove(element)
    for position, line in enumerate(lines):
        element = copy.deepcopy(models[position] if position < len(models) else fallback)
        tc.append(element)
        _set_paragraph_text(Paragraph(element, cell), line)
    return len(models)


def _duplicate_row(table: Table, source_index: int, position: int) -> None:
    """Insere une copie conforme d'une ligne existante, mise en forme comprise.

    `table.add_row()` ajoute une ligne nue : ni trame, ni bordures, ni hauteur.
    Cloner l'element `w:tr` est le seul moyen d'obtenir une ligne identique aux
    autres.
    """
    clone = copy.deepcopy(table.rows[source_index]._tr)
    if position >= len(table.rows):
        table._tbl.append(clone)
    else:
        table.rows[position]._tr.addprevious(clone)


def _story_paragraphs(doc: DocumentObject) -> tuple[list[Paragraph], int]:
    """Tous les paragraphes du document, en-tetes et pieds compris.

    Les en-tetes ne sont pas un detail : c'est la qu'un modele d'entreprise met
    l'intitule qu'il faut remplacer, a cote d'un logo qu'il ne faut pas toucher.
    Un remplacement qui les ignore rend « 0 occurrence » sur exactement les
    documents ou la substitution comptait.

    Renvoie aussi le nombre d'emplacements d'en-tete et de pied visites, pour que
    l'apercu puisse le dire.
    """
    targets = list(doc.paragraphs)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                targets.extend(cell.paragraphs)

    visites = 0
    for section in doc.sections:
        for accessor in (
            "header",
            "first_page_header",
            "even_page_header",
            "footer",
            "first_page_footer",
            "even_page_footer",
        ):
            part = getattr(section, accessor)
            # Un emplacement lie herite de la section precedente : le visiter
            # reviendrait a compter deux fois les memes occurrences.
            if part.is_linked_to_previous:
                continue
            visites += 1
            targets.extend(part.paragraphs)
            for table in part.tables:
                for row in table.rows:
                    for cell in row.cells:
                        targets.extend(cell.paragraphs)
    return targets, visites


def _replace_everywhere(
    doc: DocumentObject, search: str, replacement: str, match_case: bool
) -> tuple[int, int]:
    count = 0
    flattened = 0
    targets, _ = _story_paragraphs(doc)

    for paragraph in targets:
        hits = _count(paragraph.text, search, match_case)
        if not hits:
            continue
        count += hits
        # Cas simple : l'occurrence tient dans un seul `run`, la mise en forme
        # locale est preservee.
        handled = 0
        for run in paragraph.runs:
            local = _count(run.text, search, match_case)
            if local:
                run.text = _replace(run.text, search, replacement, match_case)
                handled += local
        if handled < hits:
            # L'occurrence est coupee entre plusieurs `run` : il faut reecrire le
            # paragraphe en bloc, ce qui aplatit la mise en forme interne.
            _set_paragraph_text(
                paragraph, _replace(paragraph.text, search, replacement, match_case)
            )
            flattened += 1
    return count, flattened


def _count(haystack: str, needle: str, match_case: bool) -> int:
    if match_case:
        return haystack.count(needle)
    return haystack.lower().count(needle.lower())


def _replace(haystack: str, needle: str, replacement: str, match_case: bool) -> str:
    if match_case:
        return haystack.replace(needle, replacement)
    out = []
    low_hay, low_needle = haystack.lower(), needle.lower()
    index = 0
    while True:
        found = low_hay.find(low_needle, index)
        if found == -1:
            out.append(haystack[index:])
            return "".join(out)
        out.append(haystack[index:found])
        out.append(replacement)
        index = found + len(needle)


def _doc_lines(doc: DocumentObject) -> list[str]:
    lines = [
        f"[{index}] ({p.style.name if p.style is not None else '?'}) {p.text}"
        for index, p in enumerate(doc.paragraphs)
    ]
    for t_index, table in enumerate(doc.tables):
        for r_index, row in enumerate(table.rows):
            lines.append(
                f"[tableau {t_index} ligne {r_index}] "
                + " | ".join(cell.text.replace("\n", " ") for cell in row.cells)
            )
    return lines


def _require_text(params: dict[str, Any], key: str) -> str:
    value = params.get(key)
    if not isinstance(value, str) or not value:
        raise DocumentError(f"Le parametre '{key}' est obligatoire et doit etre une chaine.")
    return value


def _require_int(params: dict[str, Any], key: str) -> int:
    value = params.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise DocumentError(f"Le parametre '{key}' est obligatoire et doit etre un entier.")
    return value


def _require_index(params: dict[str, Any], total: int, *, allow_end: bool = False) -> int:
    value = params.get("index")
    if not isinstance(value, int) or isinstance(value, bool):
        raise DocumentError("Le parametre 'index' est obligatoire et doit etre un entier.")
    upper = total if allow_end else total - 1
    if value < 0 or value > upper:
        raise DocumentError(
            f"index={value} hors limites : le document compte {total} paragraphe(s) "
            f"(index valides 0..{max(upper, 0)}). Relis avec word_read."
        )
    return value
