"""Controleur PowerPoint (.pptx), base sur python-pptx.

Meme cycle apercu / validation / application que les controleurs Excel et Word.
Comme pour Word, l'apercu est calcule en **appliquant reellement la modification
a une presentation chargee en memoire**, puis en diffant sa representation
textuelle avant/apres. Rien n'est enregistre avant validation : l'utilisateur
voit le resultat exact, pas l'intention.

Le module s'appelle `powerpoint` et non `pptx` pour ne pas preter a confusion
avec la bibliotheque du meme nom.
"""

from __future__ import annotations

import difflib
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from lxml import etree
from pptx import Presentation
from pptx.presentation import Presentation as PresentationObject
from pptx.util import Inches

from ..config import OfficeConfig
from ..errors import DocumentError, FeatureDisabled
from ..office import chapitres as chapitres_module
from ..office import charte, couleurs, mesure_texte, mouvement, styles_globaux
from ..office import charts as chart_builder
from ..office import figures as figure_tools
from ..office import geometrie_texte as geometrie
from ..office import slides as slide_tools
from ..office import template as template_tools
from ..office import trames as trames_module
from ..office.ns import EMU_PER_INCH, qn
from ..office.package import OoxmlPackage
from ..office.plan_diapositives import (
    MAX_ETAPES,
    EtapeDePlan,
    PlanDeDiapositives,
    RegistreDePlans,
)
from ..office.schema import SLD_SEQUENCE, inserer_ordonne
from ..office.theme import read_theme, theme_partnames
from ..security.paths import BACKUP_DIRNAME, WorkspaceGuard
from .excel import Preview, file_digest
from .word import (
    FIGURE_SOURCE_SUFFIXES,
    IMAGE_SUFFIXES,
    _extract_apply,
    _extract_preview,
)

POWERPOINT_SUFFIXES = (".pptx",)

OPERATIONS = (
    "set_transition",
    "open_chapter",
    "regenerate_markers",
    "add_slide",
    "delete_slide",
    "set_text",
    "set_placeholder",
    "add_textbox",
    "add_image",
    "add_table",
    "set_notes",
    "move_slide",
    "replace_text",
)

#: Operations qui travaillent sur les parties OOXML plutot que sur l'arbre
#: python-pptx : elles ont le meme cycle d'apercu, calcule autrement.
PACKAGE_OPERATIONS = (
    "add_chart",
    "figure_copy",
    "set_background",
    "set_logo",
    "set_hf",
    "set_text_scale",
)

#: Modeles capturables : un modele PowerPoint vient d'une presentation.
TEMPLATE_SUFFIXES = POWERPOINT_SUFFIXES

_MAX_FIGURES_LISTED = 400

_MAX_DIFF_LINES = 300


class PowerPointController:
    def __init__(self, cfg: OfficeConfig, guard: WorkspaceGuard) -> None:
        self.cfg = cfg
        self.guard = guard
        #: Les plans en cours. Non persistes : voir `plan_diapositives`.
        self.plans = RegistreDePlans()

    # ------------------------------------------------------------------------ utils

    def _path(self, path: str, *, must_exist: bool = True) -> Path:
        if not self.cfg.enabled:
            raise FeatureDisabled("Les outils PowerPoint sont desactives dans la configuration.")
        return self.guard.resolve(
            path, must_exist=must_exist, must_be_file=True, allowed_suffixes=POWERPOINT_SUFFIXES
        )

    def _open(self, path: Path) -> PresentationObject:
        try:
            return Presentation(str(path))
        except Exception as exc:
            raise DocumentError(
                f"Presentation illisible ({self.guard.display(path)}) : {exc}"
            ) from exc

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
                f"La presentation {self.guard.display(path)} a change depuis l'apercu valide "
                "par l'utilisateur. L'ecriture est annulee : refais un apercu."
            )

    def _save(self, prs: PresentationObject, path: Path) -> None:
        self.guard.ensure_parent(path)
        try:
            prs.save(str(path))
        except PermissionError as exc:
            raise DocumentError(
                f"Ecriture impossible dans {self.guard.display(path)} : le fichier est "
                "probablement ouvert dans PowerPoint. Ferme-le et reessaie."
            ) from exc
        except Exception as exc:
            raise DocumentError(f"Echec de l'enregistrement : {exc}") from exc

    # ---------------------------------------------------------------------- lectures

    def describe(self, path: str) -> dict[str, Any]:
        target = self._path(path)
        prs = self._open(target)
        layouts = [
            {"index": index, "name": layout.name}
            for index, layout in enumerate(prs.slide_layouts)
        ]
        slides = []
        formes_totales = 0
        for index, slide in enumerate(prs.slides):
            formes = list(slide_tools.walk_shapes(slide, where=f"La diapositive {index}"))
            formes_totales += len(formes)
            slides.append(
                {
                    "index": index,
                    "layout": slide.slide_layout.name,
                    "shapes": len(formes),
                    "groupes": sum(1 for _p, s in formes if "." in _p) > 0,
                    "notes": bool(slide.has_notes_slide),
                    "title": _slide_title(slide),
                }
            )

        warnings: list[str] = []
        if len(prs.slide_masters) > 1:
            warnings.append(
                f"Cette presentation porte {len(prs.slide_masters)} masques. "
                "`layouts_available` ne montre que les mises en page du premier : "
                "`pptx_inspect (niveau mises_en_page)` les rend toutes, masque par masque."
            )
        if any(s["groupes"] for s in slides):
            warnings.append(
                "Certaines diapositives contiennent des groupes. Les formes qu'ils "
                "portent sont comptees ici et lues par `pptx_inspect (niveau contenu)`, mais leur index "
                "est un chemin (`2.1`), pas un entier."
            )
        return {
            "path": self.guard.display(target),
            "slides": len(prs.slides),
            "formes_totales": formes_totales,
            "masques": len(prs.slide_masters),
            "slide_size": {
                "width_inches": round(prs.slide_width / 914400, 2) if prs.slide_width else None,
                "height_inches": round(prs.slide_height / 914400, 2) if prs.slide_height else None,
            },
            "layouts_available": layouts,
            "slides_overview": slides,
            "core_properties": {
                "title": prs.core_properties.title or "",
                "author": prs.core_properties.author or "",
                "modified": str(prs.core_properties.modified or ""),
            },
            "warnings": warnings,
            "note": (
                "`layouts_available` ne donne que des noms. Pour savoir ce qu'une mise"
                " en page permet d'ecrire -- et sous quel `idx` -- passe par"
                " `pptx_inspect (niveau mises_en_page)`."
            ),
        }

    def layouts(self, path: str) -> dict[str, Any]:
        """Masques, mises en page, espaces reserves et theme. Lecture seule.

        C'est le catalogue a lire avant d'ajouter une diapositive : le nom d'une
        mise en page ne dit pas ce qu'on peut y ecrire.
        """
        target = self._path(path)
        prs = self._open(target)
        pkg = OoxmlPackage.open(target)
        # Un seul jeu de mesureurs pour tout le document : l'index des polices
        # de la machine est partage par le processus, la resolution d'une
        # famille par cette lecture.
        masques = slide_tools.describe_layouts(prs, mesureur=mesure_texte.Mesureurs())
        themes = [read_theme(pkg, name) for name in theme_partnames(pkg)[:3]]
        hauteur = _hauteur_pouces(prs)
        for decrit, masque in zip(masques, prs.slide_masters, strict=False):
            partie = str(masque.part.partname).lstrip("/")
            # Constat, jamais refus : ces couleurs viennent du modele, pas de
            # la passerelle (voir `office.contraste`).
            decrit["contraste"] = couleurs.bilan_de_contraste(
                pkg, partie, nous_ecrivons=False
            )
            decrit["echelle_typographique"] = styles_globaux.echelle_du_masque(masque.element)
            decrit["style_global"] = (
                styles_globaux.reconnaitre(masque.element, hauteur) if hauteur else None
            )

        sans_corps = [
            f"{m['index']}.{layout['index']} {layout['nom']}"
            for m in masques
            for layout in m["mises_en_page"]
            if not layout["corps_disponibles"]
        ]
        warnings: list[str] = []
        if sans_corps:
            warnings.append(
                f"{len(sans_corps)} mise(s) en page n'ont aucun espace reserve au corps"
                f" : {', '.join(sans_corps[:6])}. Y demander un `body` echoue ;"
                " `ajouter_bloc_de_texte` place un bloc libre."
            )
        multiples = [
            f"{layout['nom']} (idx {layout['corps_disponibles']})"
            for m in masques
            for layout in m["mises_en_page"]
            if len(layout["corps_disponibles"]) > 1
        ]
        if multiples:
            warnings.append(
                f"{len(multiples)} mise(s) en page ont plusieurs corps :"
                f" {', '.join(multiples[:4])}. Designe celui que tu vises par son `idx`"
                " avec `remplir_emplacement` -- sans quoi seul le premier est"
                " atteignable."
            )
        for decrit in masques:
            for cle, texte in decrit["contraste"].get("textes", {}).items():
                if texte.get("etat") == "insuffisant":
                    warnings.append(f"Masque {decrit['index']}, {cle} : {texte['message']}")
        return {
            "path": self.guard.display(target),
            "taille_diapositive_pouces": [
                round(prs.slide_width / EMU_PER_INCH, 2) if prs.slide_width else None,
                round(prs.slide_height / EMU_PER_INCH, 2) if prs.slide_height else None,
            ],
            "masques": masques,
            "themes": themes,
            "warnings": warnings,
            "note": (
                "`index` est l'index de la mise en page **dans son masque** ;"
                " `index_global` est celui qu'attend `ajouter_diapositive`, et il vaut"
                " `null` pour une mise en page qui n'appartient pas au premier masque."
                " Chaque emplacement textuel porte son `budget` : lignes et signes"
                " tenables, avec le `regime` qui les a calcules -- `exact` si la police"
                " du theme est installee, `estime` sinon."
            ),
        }

    def styles_globaux(self, path: str) -> dict[str, Any]:
        """Le catalogue des styles globaux, **a l'echelle de ce deck**. Lecture seule.

        Un style global choisit l'usage du theme -- l'echelle typographique --
        sans reecrire le theme. Ses corps se calculent en proportion de la
        hauteur de diapositive : les memes points sur un 4/3 et un 16/9 de meme
        hauteur, pas sur un format plus bas.
        """
        target = self._path(path)
        prs = self._open(target)
        hauteur = _hauteur_pouces(prs)
        if not hauteur:
            raise DocumentError(
                "Hauteur de diapositive illisible : l'echelle d'un style global se"
                " calcule en proportion de cette hauteur."
            )
        return {
            "path": self.guard.display(target),
            "hauteur_diapositive_pouces": round(hauteur, 3),
            "catalogue": styles_globaux.catalogue_pour(hauteur),
            "ecartes": dict(styles_globaux.ECARTES),
            "masques": [
                {
                    "index": rang,
                    "echelle_actuelle": styles_globaux.echelle_du_masque(masque.element),
                    "style_reconnu": styles_globaux.reconnaitre(masque.element, hauteur),
                }
                for rang, masque in enumerate(prs.slide_masters)
            ],
            "note": (
                "Le style se pose par `pptx_charte(operation='style_global')`, sur le"
                " masque. Il ne laisse aucune marque cachee : il se relit dans les"
                " corps du masque (`style_reconnu`). Retoucher un corps a la main fait"
                " perdre la reconnaissance, et c'est juste."
            ),
        }

    def figures(self, path: str) -> dict[str, Any]:
        """Inventaire des figures de la presentation, masques compris."""
        target = self._path(path)
        pkg = OoxmlPackage.open(target)
        found = figure_tools.inventory(pkg, figure_tools.pptx_hosts(pkg))
        rendered = []
        for figure in found[:_MAX_FIGURES_LISTED]:
            pixels = None
            if figure.partname and figure.kind.startswith("image"):
                pixels = figure_tools.pixel_size(pkg.read(figure.partname))
            rendered.append(figure.to_dict(pixels=pixels))

        par_type: dict[str, int] = {}
        for figure in found:
            par_type[figure.kind] = par_type.get(figure.kind, 0) + 1
        warnings: list[str] = []
        dans_masques = [f for f in found if "masque" in f.host_label or "mise en page" in f.host_label]
        if dans_masques:
            warnings.append(
                f"{len(dans_masques)} figure(s) vivent dans un masque ou une mise en"
                " page : elles apparaissent sur toutes les diapositives qui en"
                " dependent. Les modifier change toute la presentation."
            )
        return {
            "path": self.guard.display(target),
            "total": len(found),
            "par_type": par_type,
            "figures": rendered,
            "warnings": warnings,
            "note": (
                "`index` est la reference a donner a pptx_figure_extract et"
                " copier_figure ; il change des qu'une figure est ajoutee."
            ),
        }

    def read(
        self, path: str, start: int = 0, limit: int = 20, notes: bool = True
    ) -> dict[str, Any]:
        target = self._path(path)
        prs = self._open(target)
        start = max(0, int(start))
        limit = max(1, min(int(limit), 200))
        total = len(prs.slides)

        slides = []
        groupes = 0
        for index, slide in list(enumerate(prs.slides))[start : start + limit]:
            shapes = []
            for chemin, shape in slide_tools.walk_shapes(
                slide, where=f"La diapositive {index}"
            ):
                if "." in chemin:
                    groupes += 1
                shapes.append(_describe_shape(chemin, shape))
            entree: dict[str, Any] = {
                "index": index,
                "layout": slide.slide_layout.name,
                "shapes": shapes,
            }
            if notes and slide.has_notes_slide:
                cadre = slide.notes_slide.notes_text_frame
                entree["notes"] = cadre.text if cadre is not None else ""
            slides.append(entree)

        consomme = start + len(slides)
        warnings: list[str] = []
        if groupes:
            warnings.append(
                f"{groupes} forme(s) se trouvent dans un groupe : leur index est un"
                " chemin (`2.1`), pas un entier. `poser_texte` prend un index entier"
                " et ne les atteint pas -- passe par le remplacement de texte, qui"
                " traverse les groupes."
            )
        return {
            "path": self.guard.display(target),
            "total_slides": total,
            "slides": slides,
            "diapositive_suivante": consomme if consomme < total else None,
            "warnings": warnings,
            "note": (
                "Les index de diapositive et de forme changent apres toute insertion "
                "ou suppression : relis avant d'enchainer deux modifications."
            ),
        }

    # ------------------------------------------------------------------- creation

    def preview_create(self, path: str, title: str = "") -> Preview:
        target = self.guard.resolve(path, allowed_suffixes=POWERPOINT_SUFFIXES)
        exists = target.exists()
        return Preview(
            action=("Remplacer" if exists else "Creer")
            + f" la presentation {self.guard.display(target)}",
            details=[
                ("Fichier", self.guard.display(target)),
                ("Diapositive de titre", title or "(aucune)"),
                ("Existe deja", "OUI - le contenu actuel sera perdu" if exists else "non"),
            ],
            digest=file_digest(target),
            payload={"path": str(target), "title": title},
        )

    def apply_create(self, preview: Preview) -> dict[str, Any]:
        target = Path(preview.payload["path"])
        self._check_digest(target, preview.digest)
        backup = self._backup(target)
        prs = Presentation()
        title = preview.payload.get("title") or ""
        if title:
            slide = prs.slides.add_slide(prs.slide_layouts[0])
            if slide.shapes.title is not None:
                slide.shapes.title.text = title
            prs.core_properties.title = title
        self._save(prs, target)
        return {"path": self.guard.display(target), "slides": len(prs.slides), "backup": backup}

    # -------------------------------------------------------------------- edition

    def preview_edit(self, path: str, operation: str, params: dict[str, Any]) -> Preview:
        if operation not in OPERATIONS:
            raise DocumentError(
                f"Operation inconnue : {operation!r}. Valeurs possibles : {', '.join(OPERATIONS)}"
            )
        target = self._path(path)
        prs = self._open(target)
        before = _deck_lines(prs)
        summary = self._mutate(prs, operation, params)
        after = _deck_lines(prs)

        diff = list(
            difflib.unified_diff(before, after, fromfile="avant", tofile="apres", lineterm="", n=2)
        )
        resume = summary.get("body")
        if not diff:
            # Une operation qui ne touche a aucun texte -- des notes remplacees
            # par les memes, une mise en forme -- a un diff vide. Afficher
            # « aucune modification » ferait valider a l'aveugle.
            body = str(resume) if resume else "Aucune modification visible du contenu."
        else:
            body = "\n".join(diff[:_MAX_DIFF_LINES])
            if len(diff) > _MAX_DIFF_LINES:
                body += f"\n...[{len(diff) - _MAX_DIFF_LINES} lignes de diff supplementaires]"
            if resume:
                # Le diff d'un reordonnancement ressemble a une reecriture
                # complete : le resume dit ce qui s'est reellement passe.
                body = f"{resume}\n\n{body}"

        details = [
            ("Fichier", self.guard.display(target)),
            ("Operation", operation),
            ("Diapositives", f"{_slide_count(before)} -> {_slide_count(after)}"),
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
        prs = self._open(target)
        summary = self._mutate(prs, preview.payload["operation"], preview.payload["params"])
        self._save(prs, target)
        return {
            "path": self.guard.display(target),
            "operation": preview.payload["operation"],
            "result": summary.get("result", {}),
            "slides": len(prs.slides),
            "backup": backup,
        }

    @staticmethod
    def _effet_d_une_etape(
        summary: dict[str, Any], avant: list[str], apres: list[str]
    ) -> str:
        """Ce que **cette etape** change, et non ce qu'on lui a demande.

        C'est l'exigence qui fait la valeur du plan : `pptx_plan_show` remplace
        les N fenetres, donc ce qu'on y lit est tout ce que l'utilisateur verra
        du travail. « operation set_text sur la diapositive 4 » ne se verifie
        pas ; « titre : "Ancien" -> "Nouveau" » se verifie.

        Le resume du controleur ne suffit pas toujours : `set_text` rend l'ancien
        texte dans ses details mais **pas le nouveau**, qui n'apparaissait que
        dans le diff global de l'apercu unitaire. On recalcule donc un diff
        **par etape**, ce que l'appel unitaire n'avait pas besoin de faire.
        """
        action = str(summary.get("action") or "")
        lignes = [
            ligne
            for ligne in difflib.unified_diff(avant, apres, lineterm="", n=0)
            if ligne[:1] in {"+", "-"} and not ligne.startswith(("+++", "---"))
        ]
        if not lignes:
            resume = summary.get("body")
            # Une etape sans effet textuel -- des notes, une mise en forme -- ne
            # doit pas s'afficher « aucun changement » : ce serait faire valider
            # a l'aveugle une etape qui agit bel et bien.
            return f"{action} ({resume})" if resume else f"{action} (aucun changement visible)"
        change = " ; ".join(ligne.strip()[:80] for ligne in lignes[:6])
        if len(lignes) > 6:
            change += f" ; ...({len(lignes) - 6} autres lignes)"
        return f"{action} : {change}"

    def trames(self, path: str) -> dict[str, Any]:
        """Le catalogue de trames, **confronte aux mises en page de ce fichier**.

        Lecture seule. Une trame declare ce qu'elle reclame, une mise en page ce
        qu'elle porte, et l'appariement dit lesquelles peuvent l'accueillir --
        avec les `idx` a employer, pour qu'il n'y ait rien a deviner ensuite.
        """
        target = self._path(path)
        mises_en_page = [
            mep
            for masque in self.layouts(path).get("masques", [])
            for mep in masque.get("mises_en_page", [])
        ]
        catalogue = trames_module.catalogue_pour(mises_en_page)
        possibles = [entree for entree in catalogue if entree["compatible"]]
        return {
            "path": self.guard.display(target),
            "mises_en_page_examinees": len(mises_en_page),
            "trames": catalogue,
            "compatibles": len(possibles),
            "note": (
                "Une trame « compatible » a un emplacement pour chacun de ses besoins ; "
                "cela ne dit rien de sa taille, de sa position ni de sa police -- le "
                "budget de texte (niveau mises_en_page) repond a cette question. "
                "Et un modele maison dont les espaces reserves ont ete renommes ou "
                "clones a la main peut rendre « aucune mise en page compatible » alors "
                "qu'il convient a l'oeil : choisis-la toi-meme plutot que de forcer."
            ),
        }

    def _ouvertures_et_formes(
        self, prs: PresentationObject
    ) -> tuple[list[tuple[int, str]], list[dict[str, Any]]]:
        """Les marques d'ouverture de chapitre, et les noms de forme par diapositive."""
        ouvertures: list[tuple[int, str]] = []
        diapositives: list[dict[str, Any]] = []
        for index, diapositive in enumerate(prs.slides):
            noms = [str(forme.name) for forme in diapositive.shapes]
            diapositives.append({"index": index, "noms_de_forme": noms})
            for forme in diapositive.shapes:
                if chapitres_module.est_ouverture(str(forme.name)):
                    titre = ""
                    if getattr(forme, "has_text_frame", False):
                        titre = forme.text_frame.text.strip()
                    ouvertures.append((index, titre or f"(sans titre, diapositive {index})"))
                    break
        return ouvertures, diapositives

    @staticmethod
    def _sections_powerpoint(prs: PresentationObject) -> dict[str, Any]:
        """Les **vraies** sections `p14`, si le fichier en porte.

        Les ignorer laisserait croire qu'il n'y en a pas. La passerelle ne sait
        pas les ecrire -- `p14` est dans `EXTENSIONS_NON_ECRITES` -- mais elle
        doit les **voir** et dire que les deux decoupages ne se correspondent
        pas.
        """
        xml = etree.tostring(prs.part._element, encoding="unicode")
        noms = re.findall(r'<p14:section\b[^>]*\bname="([^"]*)"', xml)
        presentes = "sectionLst" in xml
        return {
            "presentes": presentes,
            "noms": noms,
            "note": (
                "Ce fichier porte des sections PowerPoint. **Elles ne correspondent "
                "pas aux chapitres de la passerelle** : ce sont deux decoupages "
                "independants, et modifier l'un ne change pas l'autre. La passerelle "
                "sait les lire, pas les ecrire."
                if presentes
                else "Aucune section PowerPoint dans ce fichier."
            ),
        }

    def chapitres(self, path: str) -> dict[str, Any]:
        """Le decoupage logique de la passerelle, et l'etat de ses reperes.

        Lecture seule. Rend **trois choses distinctes** : les chapitres calcules
        depuis les marques, l'etat de chaque fil d'Ariane pose (a jour ou
        perime), et les vraies sections PowerPoint quand il y en a.
        """
        target = self._path(path)
        prs = self._open(target)
        total = len(prs.slides)
        ouvertures, diapositives = self._ouvertures_et_formes(prs)
        decoupage = chapitres_module.decouper(ouvertures, total)
        etat = chapitres_module.etat_des_reperes(diapositives, decoupage, total)
        return {
            "path": self.guard.display(target),
            "total_diapositives": total,
            "chapitres": [c.to_dict() for c in decoupage],
            **etat,
            "sections_powerpoint": self._sections_powerpoint(prs),
            "nature": chapitres_module.AVERTISSEMENT_NATURE,
            "reserve": chapitres_module.AVERTISSEMENT_MARQUE,
            "a_faire": (
                "Des reperes sont perimes : regenere-les (operation "
                "`regenerer_reperes`). Un repere perime ne se corrige pas a la "
                "main -- la regeneration refait le fil de chaque diapositive."
                if etat["perime"]
                else "Tous les reperes poses correspondent a l'etat reel du deck."
            ),
        }

    # ------------------------------------------------------------------------ plan

    def plan_add(self, path: str, etapes: list[dict[str, Any]]) -> dict[str, Any]:
        """Empile des etapes **sans rien executer**, et refuse une forme fautive ici.

        Une etape mal formee doit echouer maintenant, pas a mi-parcours : c'est
        toute la raison d'etre du `add` separe. La verification va plus loin que
        le nom de l'operation -- le plan est **simule** dans la foulee, en
        memoire, sans jamais enregistrer. Une etape qui viserait une diapositive
        inexistante est donc refusee a l'empilement, alors qu'un simple controle
        de forme l'aurait laissee passer jusqu'au `run`.
        """
        if not etapes:
            raise DocumentError("Un plan vide n'a rien a faire valider.")
        if len(etapes) > MAX_ETAPES:
            raise DocumentError(
                f"{len(etapes)} etapes : au-dela de {MAX_ETAPES}, un plan cesse d'etre "
                "relisible par la personne qui doit le valider, et c'est sa relecture "
                "qui fait la garantie. Decoupe en plusieurs plans."
            )
        target = self._path(path)
        plan = self.plans.nouveau(self.guard.display(target))
        for rang, brut in enumerate(etapes):
            operation = brut.get("operation")
            if operation not in OPERATIONS:
                self.plans.oublier(plan.plan_id)
                raise DocumentError(
                    f"Etape {rang + 1} : operation inconnue {operation!r}. "
                    f"Valeurs possibles : {', '.join(OPERATIONS)}"
                )
            params = {k: v for k, v in brut.items() if k != "operation"}
            plan.etapes.append(EtapeDePlan(index=rang + 1, operation=operation, params=params))

        try:
            self._simuler(plan, target)
        except DocumentError:
            # Un plan qu'on ne peut pas simuler ne doit pas rester empile : on
            # le retire, pour qu'un `show` ulterieur ne rende pas un plan dont
            # on sait deja qu'il echouera.
            self.plans.oublier(plan.plan_id)
            raise
        debordements = _debordements_du_plan(plan)
        rendu: dict[str, Any] = {
            "plan_id": plan.plan_id,
            "path": plan.path,
            "etapes": len(plan.etapes),
            "note": (
                "Rien n'a ete ecrit. `pptx_plan_show` rend ce que le plan change ; "
                "`pptx_plan_run` l'execute en une seule fenetre."
            ),
        }
        if debordements:
            # Dit **avant** la fenetre : c'est le moment ou raccourcir ne coute
            # qu'un nouveau plan.
            rendu["debordements"] = debordements
            rendu["a_faire"] = (
                f"{len(debordements)} debordement(s) mesure(s). Raccourcis le texte en "
                "cause (le budget de chaque emplacement est dans pptx_inspect, niveau "
                "mises_en_page) et reconstruis le plan -- ou dis-le a l'utilisateur. "
                "La fenetre de validation les affichera de toute facon."
            )
        return rendu

    def plan_show(self, plan_id: str) -> dict[str, Any]:
        """Rend **l'effet** du plan, pas la liste de ses appels.

        C'est ce qui remplace les quinze fenetres : ce que l'utilisateur lit ici
        est tout ce qu'il verra du travail. La simulation emprunte **le meme
        chemin** que `run` -- sans quoi l'affichage pourrait deriver de ce qui
        sera reellement execute.
        """
        plan = self.plans.obtenir(plan_id)
        target = self._path(plan.path)
        avant, apres = self._simuler(plan, target)
        rendu = plan.to_dict()
        rendu["diapositives"] = f"{_slide_count(avant)} -> {_slide_count(apres)}"
        rendu["note"] = (
            "Aucune ecriture n'a eu lieu. Les effets ci-dessus sont calcules sur une "
            "copie en memoire ; `pptx_plan_run` les applique en une seule fenetre."
        )
        return rendu

    def _simuler(
        self, plan: PlanDeDiapositives, target: Path
    ) -> tuple[list[str], list[str]]:
        """Joue le plan **en memoire** et remplit l'effet de chaque etape.

        Aucun enregistrement. C'est le chemin unique de `add`, `show` et `run` :
        ce que l'un montre est ce que l'autre executera.
        """
        prs = self._open(target)
        avant = _deck_lines(prs)
        courant = avant
        for etape in plan.etapes:
            try:
                summary = self._mutate(prs, etape.operation, etape.params)
            except DocumentError as exc:
                raise DocumentError(
                    f"Etape {etape.index} ({etape.operation}) : {exc.message} "
                    "Rien n'a ete ecrit -- un plan s'applique en entier ou pas du tout."
                ) from None
            suivant = _deck_lines(prs)
            etape.effet = self._effet_d_une_etape(summary, courant, suivant)
            etape.details = list(summary.get("details", []))
            etape.debordements = list(summary.get("debordements", []))
            courant = suivant
        return avant, courant

    def preview_plan(self, plan_id: str) -> Preview:
        """**Une** fenetre pour tout le plan, montrant ce que les N etapes changent."""
        plan = self.plans.obtenir(plan_id)
        if plan.joue:
            raise DocumentError(
                f"Le plan {plan.plan_id} a deja ete joue. Construis-en un nouveau : "
                "rejouer un plan appliquerait ses etapes une seconde fois."
            )
        target = self._path(plan.path)
        avant, apres = self._simuler(plan, target)

        diff = list(
            difflib.unified_diff(avant, apres, fromfile="avant", tofile="apres", lineterm="", n=2)
        )
        lignes = [f"{len(plan.etapes)} etape(s) sur {self.guard.display(target)} :", ""]
        for etape in plan.etapes:
            effet = etape.effet.replace("\n", " ")
            lignes.append(f"  {etape.index:2}. {etape.operation} -- {effet[:160]}")
        debordements = _debordements_du_plan(plan)
        if debordements:
            lignes += ["", f"DEBORDEMENTS MESURES ({len(debordements)}) :"]
            lignes += [
                f"  etape {d['etape']} -- {mesure_texte.resume_de_debordement(d)}"
                for d in debordements
            ]
        corps = "\n".join(lignes)
        if diff:
            reste = diff[:_MAX_DIFF_LINES]
            corps += "\n\n" + "\n".join(reste)
            if len(diff) > _MAX_DIFF_LINES:
                corps += f"\n...[{len(diff) - _MAX_DIFF_LINES} lignes de diff supplementaires]"

        return Preview(
            action=f"Jouer le plan {plan.plan_id} ({len(plan.etapes)} etapes) "
            f"dans {self.guard.display(target)}",
            details=[
                ("Fichier", self.guard.display(target)),
                ("Plan", plan.plan_id),
                ("Etapes", str(len(plan.etapes))),
                ("Diapositives", f"{_slide_count(avant)} -> {_slide_count(apres)}"),
                (
                    "En cas d'echec",
                    "rien n'est ecrit : le plan s'applique en entier ou pas du tout",
                ),
            ],
            body=corps,
            digest=file_digest(target),
            payload={"path": str(target), "operation": f"plan:{plan.plan_id}", "plan": plan.plan_id},
        )

    def apply_plan(self, preview: Preview) -> dict[str, Any]:
        """Rejoue le plan et n'enregistre **que si toutes les etapes aboutissent**."""
        plan = self.plans.obtenir(preview.payload["plan"])
        target = Path(preview.payload["path"])
        self._check_digest(target, preview.digest)
        backup = self._backup(target)
        prs = self._open(target)
        resultats = []
        for etape in plan.etapes:
            summary = self._mutate(prs, etape.operation, etape.params)
            resultats.append(
                {
                    "etape": etape.index,
                    "operation": etape.operation,
                    "result": summary.get("result", {}),
                }
            )
        # L'enregistrement n'a lieu qu'ici : une etape en echec aurait leve plus
        # haut, et le fichier serait reste intact.
        self._save(prs, target)
        plan.joue = True
        return {
            "path": self.guard.display(target),
            "plan_id": plan.plan_id,
            "etapes": resultats,
            "slides": len(prs.slides),
            "backup": backup,
        }

    # ------------------------------------------------------------- mutations brutes

    def _ouvrir_chapitre(
        self, prs: PresentationObject, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Marque une diapositive comme ouvrant un chapitre.

        **La marque est posee sur la diapositive**, pas dans une table d'index :
        c'est ce qui fait que le decoupage reste juste apres une insertion sans
        qu'on ait rien a refaire.
        """
        index = _require_slide_index(params, len(prs.slides))
        titre = str(params.get("titre_du_chapitre") or "").strip()
        if not titre:
            raise DocumentError(
                "`titre_du_chapitre` est obligatoire : un chapitre sans titre n'a pas de fil."
            )
        diapositive = prs.slides[index]
        ancien = None
        for forme in list(diapositive.shapes):
            if chapitres_module.est_ouverture(str(forme.name)):
                ancien = forme.text_frame.text if forme.has_text_frame else ""
                forme._element.getparent().remove(forme._element)
        # La forme est hors du cadre visible : elle porte une marque, pas du
        # contenu. L'y laisser visible ajouterait un texte que personne n'a
        # demande sur chaque ouverture de chapitre.
        boite = diapositive.shapes.add_textbox(Inches(-2), Inches(-2), Inches(1.5), Inches(0.3))
        boite.name = chapitres_module.MARQUE_CHAPITRE
        boite.text_frame.text = titre
        return {
            "action": f"Ouvrir le chapitre « {titre} » a la diapositive {index}",
            "body": (
                f"chapitre : {ancien!r} -> {titre!r}"
                if ancien is not None
                else f"nouvelle ouverture de chapitre : {titre!r}"
            ),
            "details": [
                ("Diapositive", str(index)),
                ("Nature", chapitres_module.AVERTISSEMENT_NATURE),
            ],
            "result": {"slide_index": index, "titre": titre, "remplace": ancien},
        }

    def _regenerer_reperes(
        self, prs: PresentationObject, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Refait **tous** les fils d'Ariane, jamais une retouche.

        La regeneration en entier est ce qui rend le repere vrai par
        construction : une retouche laisserait les diapositives qu'on a cru
        inchangees porter un fil calcule d'un autre etat.
        """
        total = len(prs.slides)
        ouvertures, _ = self._ouvertures_et_formes(prs)
        decoupage = chapitres_module.decouper(ouvertures, total)
        if not decoupage:
            raise DocumentError(
                "Aucun chapitre n'est ouvert : il n'y a pas de fil d'Ariane a calculer. "
                "Marque d'abord les diapositives qui ouvrent un chapitre "
                "(operation `ouvrir_chapitre`)."
            )
        haut = float(params.get("haut_pouces", 0.15))
        gauche = float(params.get("gauche_pouces", 0.4))
        largeur = float(params.get("largeur_pouces", 9.0))
        poses, retires, vides = 0, 0, 0
        for index, diapositive in enumerate(prs.slides):
            for forme in list(diapositive.shapes):
                if chapitres_module.empreinte_de_fil(str(forme.name)) is not None:
                    forme._element.getparent().remove(forme._element)
                    retires += 1
            texte = chapitres_module.fil_pour(decoupage, index)
            if not texte:
                # Hors chapitre -- typiquement la couverture. On ne pose rien
                # plutot qu'un fil vide, qui serait un cadre sans contenu.
                vides += 1
                continue
            boite = diapositive.shapes.add_textbox(
                Inches(gauche), Inches(haut), Inches(largeur), Inches(0.3)
            )
            boite.name = chapitres_module.nom_de_fil(
                chapitres_module.calculer_empreinte(texte, total)
            )
            boite.text_frame.text = texte
            poses += 1
        return {
            "action": f"Regenerer les reperes d'avancement ({poses} diapositive(s))",
            "body": (
                f"{len(decoupage)} chapitre(s) : "
                + " > ".join(c.titre for c in decoupage)
                + f"\n{retires} ancien(s) repere(s) retire(s), {poses} pose(s), "
                f"{vides} diapositive(s) hors chapitre laissee(s) sans fil."
            ),
            "details": [
                ("Chapitres", str(len(decoupage))),
                ("Reperes poses", str(poses)),
                ("Anciens retires", str(retires)),
                ("Nature", chapitres_module.AVERTISSEMENT_NATURE),
                ("Reserve", chapitres_module.AVERTISSEMENT_MARQUE),
            ],
            "result": {
                "chapitres": len(decoupage),
                "poses": poses,
                "retires": retires,
                "hors_chapitre": vides,
            },
        }

    def _poser_transition(
        self, prs: PresentationObject, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Pose ou retire la transition d'une diapositive.

        **Seul geste de mouvement livre, et c'est un resultat.** L'avance
        automatique et les constructions de paragraphe ont ete mesurees
        indisponibles (voir `mouvement.py`) ; les animations d'objet sont
        ecartees par arbitrage, faute d'apercu honnete possible.

        L'insertion passe obligatoirement par `inserer_ordonne` : `p:transition`
        vient **apres** `p:cSld` et `p:clrMapOvr`, **avant** `p:timing` et
        `p:extLst`. Un `append` naif produirait un ordre faux que python-pptx
        relit sans broncher et que PowerPoint repare en silence -- c'est le
        defaut que le lot 2 a rendu detectable, et cette operation est son
        premier employeur reel.
        """
        index = _require_slide_index(params, len(prs.slides))
        cle = str(params.get("transition") or "")
        entree = mouvement.CATALOGUE_TRANSITIONS.get(cle)
        if entree is None:
            raise DocumentError(
                f"Transition inconnue : {cle!r}. Valeurs possibles : "
                f"{', '.join(mouvement.transitions_disponibles())}."
            )
        vitesse_fr = str(params.get("vitesse") or "moyenne")
        vitesse = mouvement.VITESSES_FR.get(vitesse_fr)
        if vitesse is None:
            raise DocumentError(
                f"Vitesse inconnue : {vitesse_fr!r}. Valeurs possibles : "
                f"{', '.join(sorted(mouvement.VITESSES_FR))}."
            )

        diapositive = prs.slides[index]
        racine = diapositive.element
        ancienne = racine.find(qn("p:transition"))
        avant = "aucune"
        if ancienne is not None:
            effets = [
                etree.QName(e).localname
                for e in ancienne
                if isinstance(e.tag, str) and etree.QName(e).localname != "sndAc"
            ]
            avant = effets[0] if effets else "sans effet"
            racine.remove(ancienne)

        if entree.element is None:
            return {
                "action": f"Retirer la transition de la diapositive {index}",
                "body": f"transition : {avant} -> aucune",
                "details": [("Diapositive", str(index)), ("Avant", avant)],
                "result": {"slide_index": index, "transition": None},
            }

        noeud = etree.Element(qn("p:transition"))
        noeud.set("spd", vitesse)
        effet = etree.SubElement(noeud, qn(entree.element))
        for nom, valeur in entree.attributs_fixes.items():
            effet.set(nom, valeur)
        # **Contre-epreuve faite, et a refaire si cette ligne change** : un
        # `racine.append(noeud)` produit `cSld, clrMapOvr, timing, transition`
        # -- un ordre faux que python-pptx relit sans broncher et que PowerPoint
        # repare en silence. Le test de sequence passe alors au rouge.
        inserer_ordonne(racine, noeud, SLD_SEQUENCE)
        return {
            "action": f"Poser la transition « {entree.libelle} » sur la diapositive {index}",
            "body": f"transition : {avant} -> {entree.rendu} ({vitesse_fr})",
            "details": [
                ("Diapositive", str(index)),
                ("Effet", entree.rendu),
                ("Vitesse", f"{vitesse_fr} ({vitesse})"),
                (
                    "Avance",
                    "au clic - l'avance automatique n'est pas livrable, "
                    "l'unite de `advTm` n'etant sourcee nulle part",
                ),
            ],
            "result": {"slide_index": index, "transition": cle, "vitesse": vitesse},
        }

    @staticmethod
    def _constat_de_debordement(
        slide: Any, index: int, formes: list[tuple[Any, str]]
    ) -> dict[str, Any]:
        """Ce que le texte qu'on vient de poser fait deborder -- mesure, pas devine.

        **Un constat, jamais un refus.** En regime `estime` la metrique
        surestime : refuser sur elle interdirait d'ecrire ce qui tient peut-etre.
        Le constat entre dans les details de l'apercu, donc dans la fenetre, et
        dans la reponse de `pptx_plan_add` -- avant que rien ne soit ecrit, ce
        qui laisse le temps de raccourcir.
        """
        masque = slide.slide_layout.slide_master
        mesureurs = mesure_texte.Mesureurs()
        trouves: list[dict[str, Any]] = []
        non_mesures: list[str] = []
        for forme, libelle in formes:
            if forme is None:
                continue
            rendu = mesure_texte.debordements_de_forme(
                forme, masque=masque, mesureurs=mesureurs, ou=f"diapositive {index}, {libelle}"
            )
            trouves += rendu["debordements"]
            if rendu["non_calcule"] and rendu["non_calcule"] != "cadre vide":
                non_mesures.append(f"{libelle} : {rendu['non_calcule']}")
        details = [("DEBORDEMENT", mesure_texte.resume_de_debordement(t)) for t in trouves]
        if non_mesures:
            details.append(("Debordement non mesure", " ; ".join(non_mesures)))
        return {"details": details, "debordements": trouves}

    def _mutate(
        self, prs: PresentationObject, operation: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Applique l'operation a la presentation en memoire. Aucun enregistrement ici."""
        if operation == "set_transition":
            return self._poser_transition(prs, params)
        if operation == "open_chapter":
            return self._ouvrir_chapitre(prs, params)
        if operation == "regenerate_markers":
            return self._regenerer_reperes(prs, params)
        if operation == "add_slide":
            layout_index = params.get("layout", 1)
            if not isinstance(layout_index, int) or isinstance(layout_index, bool):
                raise DocumentError("`layout` doit etre un entier (index de mise en page).")
            if not 0 <= layout_index < len(prs.slide_layouts):
                raise DocumentError(
                    f"layout={layout_index} hors limites : la presentation propose "
                    f"{len(prs.slide_layouts)} mises en page (0..{len(prs.slide_layouts) - 1}). "
                    "Utilise pptx_inspect (niveau structure) pour voir leurs noms."
                )
            layout = prs.slide_layouts[layout_index]
            slide = prs.slides.add_slide(layout)

            title = params.get("title")
            if title:
                if slide.shapes.title is None:
                    raise DocumentError(
                        f"La mise en page {layout_index} ({layout.name!r}) n'a pas d'espace "
                        "reserve au titre. Choisis une autre mise en page, ou ajoute un "
                        "textbox apres coup."
                    )
                slide.shapes.title.text = str(title)

            body = params.get("body")
            lignes = _body_lines(body)
            cible = None
            if lignes:
                cible = _body_placeholder(slide)
                if cible is None:
                    raise DocumentError(
                        f"La mise en page {layout_index} ({layout.name!r}) n'a pas d'espace "
                        "reserve au corps de texte. Utilise add_textbox pour placer un bloc "
                        "libre."
                    )
                frame = cible.text_frame
                frame.text = lignes[0]
                for ligne in lignes[1:]:
                    frame.add_paragraph().text = ligne

            rang = len(prs.slides) - 1
            constat = self._constat_de_debordement(
                slide,
                rang,
                [(slide.shapes.title if title else None, "titre"), (cible, "corps")],
            )
            return {
                "action": f"Ajouter une diapositive (mise en page {layout_index})",
                "details": [
                    ("Mise en page", f"{layout_index} - {layout.name}"),
                    ("Titre", str(title) if title else "(aucun)"),
                    ("Lignes de corps", str(len(lignes))),
                    *constat["details"],
                ],
                "debordements": constat["debordements"],
                "result": {"slide_index": rang},
            }

        if operation == "delete_slide":
            index = _require_slide_index(params, len(prs.slides))
            slide = prs.slides[index]
            apercu = _slide_title(slide) or _first_text(slide) or "(sans texte)"
            _drop_slide(prs, index)
            return {
                "action": f"SUPPRIMER la diapositive {index}",
                "details": [("Contenu supprime", apercu[:200])],
            }

        if operation == "set_text":
            index = _require_slide_index(params, len(prs.slides))
            slide = prs.slides[index]
            shape_index = params.get("shape_index")
            if not isinstance(shape_index, int) or isinstance(shape_index, bool):
                raise DocumentError(
                    "`shape_index` est obligatoire et doit etre un entier. Relis la "
                    "diapositive avec pptx_inspect (niveau contenu) pour connaitre les index."
                )
            shapes = list(slide.shapes)
            if not 0 <= shape_index < len(shapes):
                raise DocumentError(
                    f"shape_index={shape_index} hors limites : la diapositive {index} compte "
                    f"{len(shapes)} forme(s) (0..{max(len(shapes) - 1, 0)})."
                )
            shape = shapes[shape_index]
            if not getattr(shape, "has_text_frame", False):
                raise DocumentError(
                    f"La forme {shape_index} ({shape.name!r}) ne contient pas de texte : "
                    "elle ne peut pas etre modifiee par set_text."
                )
            text = params.get("text")
            if not isinstance(text, str):
                raise DocumentError("`text` doit etre une chaine (eventuellement vide).")
            ancien = shape.text_frame.text
            lignes = text.split("\n")
            frame = shape.text_frame
            frame.text = lignes[0]
            for ligne in lignes[1:]:
                frame.add_paragraph().text = ligne
            constat = self._constat_de_debordement(
                slide, index, [(shape, f"forme {shape_index}")]
            )
            return {
                "action": f"Remplacer le texte de la forme {shape_index} (diapositive {index})",
                "details": [
                    ("Ancien texte", ancien[:120] or "(vide)"),
                    (
                        "Attention",
                        "la mise en forme interne du bloc (gras/italique partiels) est perdue",
                    ),
                    *constat["details"],
                ],
                "debordements": constat["debordements"],
            }

        if operation == "add_textbox":
            index = _require_slide_index(params, len(prs.slides))
            slide = prs.slides[index]
            text = params.get("text")
            if not isinstance(text, str) or not text:
                raise DocumentError("`text` est obligatoire et doit etre une chaine non vide.")
            left = _inches(params, "left_inches", 1.0)
            top = _inches(params, "top_inches", 1.0)
            width = _inches(params, "width_inches", 8.0)
            height = _inches(params, "height_inches", 1.0)
            box = slide.shapes.add_textbox(left, top, width, height)
            lignes = text.split("\n")
            frame = box.text_frame
            # `word_wrap = True` corrige le defaut de python-pptx, qui ecrit
            # `wrap="none"` : sans cela le bloc ne reviendrait jamais a la ligne.
            frame.word_wrap = True
            frame.text = lignes[0]
            for ligne in lignes[1:]:
                frame.add_paragraph().text = ligne
            # `add_textbox` laisse un `a:spAutoFit` : la forme **s'etend** pour
            # contenir son texte au lieu de le laisser deborder. Rien ne se voit
            # donc a la relecture, et le bloc peut recouvrir ses voisins a la
            # projection. On ne change pas ce reglage en silence -- le retirer
            # ferait deborder le texte, ce qui est un autre compromis, et
            # l'utilisateur n'a choisi ni l'un ni l'autre. On le **dit**.
            boite = geometrie.boite_de_forme(box)
            details = [
                ("Position", f"{left / EMU_PER_INCH:.1f} x {top / EMU_PER_INCH:.1f} pouces"),
                ("Taille", f"{width / EMU_PER_INCH:.1f} x {height / EMU_PER_INCH:.1f} pouces"),
            ]
            if boite is not None and boite.ajustement_automatique == "forme_s_adapte":
                details.append(("Si le texte depasse", boite.consequence_du_depassement))
            constat = self._constat_de_debordement(slide, index, [(box, "bloc de texte")])
            return {
                "action": f"Ajouter un bloc de texte a la diapositive {index}",
                "details": details + constat["details"],
                "debordements": constat["debordements"],
            }

        if operation == "add_image":
            index = _require_slide_index(params, len(prs.slides))
            slide = prs.slides[index]
            image_path = params.get("image_path")
            if not isinstance(image_path, str) or not image_path:
                raise DocumentError("`image_path` est obligatoire et doit etre une chaine.")
            resolved = self.guard.resolve(
                image_path, must_exist=True, must_be_file=True, allowed_suffixes=IMAGE_SUFFIXES
            )
            left = _inches(params, "left_inches", 1.0)
            top = _inches(params, "top_inches", 1.0)
            kwargs: dict[str, Any] = {}
            if params.get("width_inches") is not None:
                kwargs["width"] = _inches(params, "width_inches", 4.0)
            if params.get("hauteur_pouces") is not None:
                kwargs["height"] = _inches(params, "hauteur_pouces", 3.0)
            try:
                forme = slide.shapes.add_picture(str(resolved), left, top, **kwargs)
            except Exception as exc:
                raise DocumentError(
                    f"Image illisible ({self.guard.display(resolved)}) : {exc}"
                ) from exc
            # Le texte de remplacement se pose dans la propriete `descr` du
            # `cNvPr`, la meme que Word emploie. Sans lui la figure est muette
            # pour un lecteur d'ecran et pour l'export PDF accessible.
            alternatif = str(params.get("texte_de_remplacement") or "")
            if alternatif:
                forme._element._nvXxPr.cNvPr.set("descr", alternatif)
            return {
                "action": f"Inserer une image dans la diapositive {index}",
                "details": [
                    ("Fichier image", self.guard.display(resolved)),
                    (
                        "Largeur",
                        f"{params['width_inches']} pouces"
                        if params.get("width_inches") is not None
                        else "(taille native)",
                    ),
                    (
                        "Hauteur",
                        f"{params['hauteur_pouces']} pouces"
                        if params.get("hauteur_pouces") is not None
                        else "(a l'echelle de la largeur)",
                    ),
                    (
                        "Texte de remplacement",
                        alternatif or "AUCUN - la figure sera muette pour un lecteur d'ecran",
                    ),
                ],
            }

        if operation == "set_placeholder":
            return self._set_placeholder(prs, params)

        if operation == "add_table":
            return self._add_table(prs, params)

        if operation == "set_notes":
            index = _require_slide_index(params, len(prs.slides))
            slide = prs.slides[index]
            texte = params.get("text")
            if not isinstance(texte, str):
                raise DocumentError("`text` doit etre une chaine (eventuellement vide).")
            cadre = slide.notes_slide.notes_text_frame
            if cadre is None:
                raise DocumentError(
                    "Le masque de notes de cette presentation n'a pas d'espace reserve "
                    "au corps : il n'y a nulle part ou ecrire les notes."
                )
            ancien = cadre.text
            lignes = texte.split("\n")
            cadre.text = lignes[0]
            for ligne in lignes[1:]:
                cadre.add_paragraph().text = ligne
            return {
                "action": f"Ecrire les notes de la diapositive {index}",
                "details": [
                    ("Diapositive", str(index)),
                    ("Anciennes notes", ancien[:120] or "(aucune)"),
                    ("Longueur", f"{len(texte)} caracteres"),
                ],
                "body": texte[:600],
                "result": {"slide_index": index, "caracteres": len(texte)},
            }

        if operation == "move_slide":
            return _move_slide(prs, params)

        # replace_text
        search = params.get("search")
        if not isinstance(search, str) or not search:
            raise DocumentError("`search` est obligatoire et doit etre une chaine non vide.")
        replacement = params.get("replace")
        if not isinstance(replacement, str):
            raise DocumentError("`replace` doit etre une chaine (eventuellement vide).")
        match_case = bool(params.get("match_case", True))
        count, flattened = _replace_everywhere(prs, search, replacement, match_case)
        if count == 0:
            raise DocumentError(f"Aucune occurrence de {search!r} trouvee. Rien n'a ete modifie.")
        details = [("Occurrences", str(count))]
        if flattened:
            details.append(
                (
                    "Attention",
                    f"{flattened} paragraphe(s) reecrits en bloc : la mise en forme "
                    "interne y est perdue.",
                )
            )
        return {
            "action": f"Remplacer {count} occurrence(s) de {search!r}",
            "details": details,
            "result": {"occurrences": count, "flattened_paragraphs": flattened},
        }


    # ---------------------------------------------------- espaces reserves

    def _set_placeholder(
        self, prs: PresentationObject, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Remplit un espace reserve designe par son `idx`, avec des niveaux de puce.

        `set_text` designe une forme par son rang d'affichage, qui change des
        qu'on ajoute quoi que ce soit. Un `idx` d'espace reserve, lui, ne bouge
        pas : c'est la reference stable pour remplir un modele.
        """
        index = _require_slide_index(params, len(prs.slides))
        slide = prs.slides[index]
        wanted = params.get("ph_idx")
        if not isinstance(wanted, int) or isinstance(wanted, bool):
            raise DocumentError("`ph_idx` est obligatoire et doit etre un entier.")

        disponibles = {
            slide_tools.placeholder_index(shape): shape
            for _chemin, shape in slide_tools.walk_shapes(
                slide, where=f"La diapositive {index}"
            )
            if getattr(shape, "is_placeholder", False)
        }
        cible = disponibles.get(wanted)
        if cible is None:
            presents = ", ".join(
                f"{idx} ({slide_tools.placeholder_type(s) or 'sans type'})"
                for idx, s in sorted(disponibles.items(), key=lambda kv: kv[0] or 0)
            )
            prevus = [
                p["idx"]
                for p in (
                    slide_tools.describe_placeholder(ph)
                    for ph in slide.slide_layout.placeholders
                )
            ]
            manquants = [i for i in prevus if i not in disponibles]
            message = (
                f"La diapositive {index} n'a pas d'espace reserve d'idx={wanted}. "
                f"Elle en porte : {presents or 'aucun'}."
            )
            if manquants:
                message += (
                    f" Sa mise en page ({slide.slide_layout.name}) en prevoit d'autres "
                    f"(idx {', '.join(str(m) for m in manquants)}) qui n'ont pas ete "
                    "clones sur cette diapositive : emploie ajouter_bloc_de_texte, ou refais "
                    "la diapositive."
                )
            raise DocumentError(message)
        if not getattr(cible, "has_text_frame", False):
            raise DocumentError(
                f"L'espace reserve idx={wanted} de la diapositive {index} "
                f"({slide_tools.placeholder_type(cible)}) n'accueille pas de texte."
            )

        lignes = params.get("lines")
        if not isinstance(lignes, list) or not lignes:
            raise DocumentError(
                "`lines` doit etre une liste non vide. Chaque element est soit une "
                "chaine, soit un objet {\"texte\": ..., \"niveau\": 0}."
            )
        ancien = cible.text_frame.text
        cadre = cible.text_frame
        cadre.clear()
        for position, brut in enumerate(lignes):
            texte, niveau = _ligne_de_corps(brut, position)
            paragraphe = cadre.paragraphs[0] if position == 0 else cadre.add_paragraph()
            paragraphe.text = texte
            if niveau:
                paragraphe.level = niveau
        constat = self._constat_de_debordement(
            slide, index, [(cible, f"emplacement idx {wanted}")]
        )
        return {
            "action": (
                f"Remplir l'espace reserve {wanted} de la diapositive {index}"
            ),
            "details": [
                ("Diapositive", str(index)),
                ("Espace reserve", f"idx {wanted} -- {slide_tools.placeholder_type(cible)}"),
                ("Ancien contenu", ancien.replace("\n", " ")[:120] or "(vide)"),
                ("Lignes ecrites", str(len(lignes))),
                *constat["details"],
            ],
            "debordements": constat["debordements"],
            "result": {"slide_index": index, "ph_idx": wanted, "lignes": len(lignes)},
        }

    def _add_table(self, prs: PresentationObject, params: dict[str, Any]) -> dict[str, Any]:
        index = _require_slide_index(params, len(prs.slides))
        slide = prs.slides[index]
        rows = params.get("rows")
        if not isinstance(rows, list) or not rows or not all(isinstance(r, list) for r in rows):
            raise DocumentError("`rows` doit etre un tableau 2D non vide.")
        largeur = len(rows[0])
        if largeur == 0 or any(len(r) != largeur for r in rows):
            raise DocumentError("Toutes les lignes du tableau doivent avoir la meme largeur.")

        left = _inches(params, "left_inches", 1.0)
        top = _inches(params, "top_inches", 1.5)
        width = _inches(params, "width_inches", 8.0)
        height = _inches(params, "height_inches", 0.4 * len(rows))
        forme = slide.shapes.add_table(len(rows), largeur, left, top, width, height)
        table = forme.table
        for r, ligne in enumerate(rows):
            for c, valeur in enumerate(ligne):
                table.cell(r, c).text = "" if valeur is None else str(valeur)
        return {
            "action": f"Ajouter un tableau {len(rows)}x{largeur} a la diapositive {index}",
            "details": [
                ("Dimensions", f"{len(rows)} lignes x {largeur} colonnes"),
                (
                    "Style",
                    "style integre par defaut de PowerPoint -- le style du modele n'est "
                    "pas applique, python-pptx ne sait pas le choisir",
                ),
            ],
            "result": {"slide_index": index, "lignes": len(rows), "colonnes": largeur},
        }

    # ------------------------------------------- operations au niveau OOXML

    def preview_package_edit(
        self, path: str, operation: str, params: dict[str, Any]
    ) -> Preview:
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
        self.guard.ensure_parent(target)
        try:
            pkg.save(target)
        except PermissionError as exc:
            raise DocumentError(
                f"Ecriture impossible dans {self.guard.display(target)} : le fichier "
                "est probablement ouvert dans PowerPoint. Ferme-le et reessaie."
            ) from exc
        return {
            "path": self.guard.display(target),
            "operation": preview.payload["operation"],
            "result": summary.get("result", {}),
            "warnings": summary.get("warnings", []),
            "backup": backup,
        }

    def _mutate_package(
        self, pkg: OoxmlPackage, operation: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        if operation == "add_chart":
            return self._add_chart(pkg, params)
        if operation == "set_background":
            return self._set_background(pkg, params)
        if operation == "set_logo":
            return self._set_logo(pkg, params)
        if operation == "set_hf":
            return self._set_hf(pkg, params)
        if operation == "set_text_scale":
            return self._set_text_scale(pkg, params)
        return self._figure_copy(pkg, params)

    # ------------------------------------------------------------------ charte

    def _cible_de_charte(self, pkg: OoxmlPackage, params: dict[str, Any]) -> tuple[str, str]:
        """La partie visee et son libelle en clair.

        Trois etages, et le defaut est le **masque** : ce qui est pose en haut se
        maintient, ce qui est pose en bas fige. Un fond pose diapositive par
        diapositive ne se remet plus a la charte, et c'est exactement ce que
        produit un agent qui n'a que le geste unitaire.
        """
        etage = str(params.get("etage") or "masque")
        index = params.get("index")
        index = 0 if index is None else int(index)

        if etage == "masque":
            parties = sorted(
                n for n in pkg.partnames() if n.startswith("ppt/slideMasters/slideMaster")
            )
            libelle = f"le masque {index}"
        elif etage == "mise_en_page":
            parties = sorted(
                n for n in pkg.partnames() if n.startswith("ppt/slideLayouts/slideLayout")
            )
            libelle = f"la mise en page {index}"
        elif etage == "diapositive":
            parties = figure_tools.slide_partnames(pkg)
            libelle = f"la diapositive {index}"
        else:
            raise DocumentError(
                f"`etage` inconnu : {etage!r}. Attendus : masque, mise_en_page,"
                " diapositive."
            )
        if not parties:
            raise DocumentError(f"Aucune partie pour l'etage {etage!r}.")
        if not 0 <= index < len(parties):
            raise DocumentError(
                f"index={index} hors limites : cet etage compte {len(parties)}"
                f" partie(s) (index valides 0..{len(parties) - 1})."
            )
        return parties[index], libelle

    def _set_background(
        self, pkg: OoxmlPackage, params: dict[str, Any]
    ) -> dict[str, Any]:
        partname, libelle = self._cible_de_charte(pkg, params)
        role = params.get("role_de_theme")
        racine = pkg.xml(partname)
        csld = racine.find(qn("p:cSld"))
        if csld is None:
            raise DocumentError(f"{partname} n'a pas de `p:cSld`.")

        avant = charte.decrire_fond(csld)
        if role is None:
            retire = charte.retirer_fond(csld)
            if not retire:
                raise DocumentError(
                    f"{libelle} ne porte aucun fond propre : il n'y a rien a retirer."
                )
            action = f"Retirer le fond propre de {libelle}"
            apres = None
        else:
            charte.poser_fond_theme(csld, str(role))
            action = f"Poser un fond de couleur de theme sur {libelle}"
            apres = charte.decrire_fond(csld)
        pkg.set_xml(partname, racine)

        # La borne de `office.contraste` : un fond que la passerelle pose est
        # refusable ; celui qu'on retrouve en retirant le sien vient du modele,
        # il se constate.
        bilan = couleurs.bilan_de_contraste(pkg, partname, nous_ecrivons=role is not None)
        if bilan.get("refuse"):
            # Titres et corps partagent souvent la meme couleur : un motif, pas deux.
            motifs = list(
                dict.fromkeys(t["message"] for t in bilan["textes"].values() if t.get("refuse"))
            )
            passeraient = bilan.get("roles_qui_passeraient") or []
            raise DocumentError(
                " ".join(motifs)
                + (
                    f" Roles de fond sur lesquels titres et corps passent tous deux :"
                    f" {', '.join(passeraient)}."
                    if passeraient
                    else " Aucun role du theme ne porte a la fois les titres et le corps"
                    " au seuil : la charte elle-meme est a revoir."
                )
            )

        details = [
            ("Partie", partname),
            ("Avant", _fond_en_clair(avant)),
            ("Apres", _fond_en_clair(apres)),
        ]
        details += _lignes_de_contraste(bilan)
        if params.get("etage") == "diapositive":
            details.append(
                (
                    "Attention",
                    "Un fond pose sur une diapositive fige : il ne suivra plus la"
                    " charte. Le masque est l'etage qui se maintient.",
                )
            )
        return {
            "action": action,
            "details": details,
            "body": f"{libelle}\n  avant : {_fond_en_clair(avant)}\n"
            f"  apres : {_fond_en_clair(apres)}",
            "result": {"partie": partname},
        }

    def _set_text_scale(
        self, pkg: OoxmlPackage, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Pose l'echelle typographique d'un style global sur un masque.

        **Sur le masque seulement** : c'est l'etage ou une echelle se maintient
        et suit les diapositives a venir. Ce qui ne suivra pas -- une mise en
        page qui impose son propre corps, une diapositive aux corps ecrits en
        dur -- est nomme dans l'apercu plutot que decouvert a la projection.
        """
        if str(params.get("etage") or "masque") != "masque":
            raise DocumentError(
                "Un style global se pose sur le masque, jamais sur une mise en page ou une"
                " diapositive : c'est l'echelle de tout le deck, et posee plus bas elle"
                " figerait une partie du deck a une autre echelle que le reste."
            )
        choisi = styles_globaux.style(str(params.get("cle") or ""))
        if choisi is None:
            raise DocumentError(
                f"Style global inconnu : {params.get('cle')!r}. Catalogue :"
                f" {', '.join(styles_globaux.styles_disponibles())}."
            )
        partname, libelle = self._cible_de_charte(pkg, params)
        hauteur = _hauteur_du_paquet(pkg)
        if not hauteur:
            raise DocumentError(
                "Hauteur de diapositive illisible dans presentation.xml : l'echelle d'un"
                " style global se calcule en proportion de cette hauteur."
            )

        racine = pkg.xml(partname)
        pose = styles_globaux.poser_echelle(racine, choisi, hauteur)
        if not pose["changes"]:
            raise DocumentError(
                f"{libelle} ne porte aucun des niveaux de texte ou l'echelle s'ecrit :"
                f" {', '.join(pose['non_poses'])}. Rien ne serait change."
            )
        pkg.set_xml(partname, racine)

        details = [("Partie", partname), ("Style", f"{choisi.libelle} ({choisi.cle})")]
        details += [
            (role, f"{'?' if avant is None else f'{avant:g}'} pt -> {apres:g} pt")
            for role, avant, apres in pose["changes"]
        ]
        if pose["non_poses"]:
            details.append(("Non poses", "; ".join(pose["non_poses"])))
        imposes = _corps_imposes_par_les_mises_en_page(pkg, partname)
        if imposes:
            details.append(
                (
                    "Ne suivront pas",
                    f"{len(imposes)} emplacement(s) de mise en page imposent leur propre"
                    f" corps : {', '.join(imposes[:6])}",
                )
            )
        en_dur = _diapositives_aux_corps_en_dur(pkg)
        if en_dur:
            details.append(
                (
                    "Corps ecrits en dur",
                    f"diapositive(s) {', '.join(str(i) for i in en_dur[:12])} : ces textes"
                    " gardent leur taille, quel que soit le masque",
                )
            )
        diapositives = len(figure_tools.slide_partnames(pkg))
        if choisi.diapositives_max is not None and diapositives > choisi.diapositives_max + 2:
            details.append(
                (
                    "Hors du style",
                    f"{diapositives} diapositives pour {choisi.diapositives_max} de contenu"
                    " au plus (hors couverture et fin)",
                )
            )
        for reserve in choisi.reserves:
            details.append(("Regle du style", reserve))
        return {
            "action": f"Poser l'echelle « {choisi.libelle} » sur {libelle}",
            "details": details,
            "body": "\n".join(f"{k} : {v}" for k, v in details),
            "result": {
                "partie": partname,
                "style": choisi.cle,
                "corps_points": {role: apres for role, _avant, apres in pose["changes"]},
            },
        }

    def _set_logo(self, pkg: OoxmlPackage, params: dict[str, Any]) -> dict[str, Any]:
        partname, libelle = self._cible_de_charte(pkg, params)
        chemin = params.get("image_path")
        if not isinstance(chemin, str) or not chemin:
            raise DocumentError("`image_path` est obligatoire et doit etre une chaine.")
        alt = params.get("texte_de_remplacement")
        if not isinstance(alt, str) or not alt.strip():
            raise DocumentError(
                "`texte_de_remplacement` est obligatoire : sans lui, le logo est muet"
                " pour un lecteur d'ecran et pour l'export PDF accessible."
            )
        source = self.guard.resolve(
            chemin, must_exist=True, must_be_file=True, allowed_suffixes=IMAGE_SUFFIXES
        )
        octets = source.read_bytes()

        largeur = float(params.get("largeur_pouces") or 1.0)
        cx = int(largeur * EMU_PER_INCH)
        pixels = figure_tools.pixel_size(octets)
        hauteur = params.get("hauteur_pouces")
        if hauteur is None and pixels:
            hauteur = largeur * pixels[1] / pixels[0]
        if hauteur is None:
            raise DocumentError(
                "La hauteur n'est pas deductible pour ce format : donne"
                " `hauteur_pouces`. Deviner les proportions reviendrait a les"
                " inventer."
            )
        cy = int(float(hauteur) * EMU_PER_INCH)

        motif = (
            charte.verifier_rapport(pixels[0], pixels[1], cx, cy) if pixels else None
        )
        if motif and not params.get("deformation_acceptee"):
            raise DocumentError(motif)

        charte.poser_logo(
            pkg,
            partname,
            octets,
            source.suffix,
            x_emu=int(float(params.get("gauche_pouces") or 0.3) * EMU_PER_INCH),
            y_emu=int(float(params.get("haut_pouces") or 0.3) * EMU_PER_INCH),
            cx_emu=cx,
            cy_emu=cy,
            shape_id=_next_shape_id(pkg, partname),
            nom=str(params.get("nom") or "Logo"),
            texte_de_remplacement=alt.strip(),
        )
        details = [
            ("Partie", partname),
            ("Image", self.guard.display(source)),
            (
                "Source",
                f"{pixels[0]} x {pixels[1]} px" if pixels else "dimensions non lisibles",
            ),
            ("Taille posee", f"{largeur:.2f} x {float(hauteur):.2f} pouces"),
            ("Texte de remplacement", alt.strip()),
        ]
        if motif:
            details.append(("Deformation acceptee", motif))
        return {
            "action": f"Poser un logo sur {libelle}",
            "details": details,
            "body": (
                f"{libelle}\n  image : {self.guard.display(source)}\n"
                f"  taille : {largeur:.2f} x {float(hauteur):.2f} pouces\n"
                f"  texte de remplacement : {alt.strip()}"
            ),
            "result": {"partie": partname},
        }

    def _set_hf(self, pkg: OoxmlPackage, params: dict[str, Any]) -> dict[str, Any]:
        etage = str(params.get("etage") or "masque")
        if etage == "diapositive":
            raise DocumentError(
                "La visibilite des emplacements est une propriete de la mise en page"
                " ou du masque, pas de la diapositive : le schema n'admet pas `p:hf`"
                " sur un `p:sld`."
            )
        partname, libelle = self._cible_de_charte(pkg, params)
        visibilite = params.get("visibilite")
        if not isinstance(visibilite, dict) or not visibilite:
            raise DocumentError(
                "`visibilite` doit etre un objet non vide, par exemple"
                ' {"numero": true, "pied": false}.'
            )
        racine = pkg.xml(partname)
        avant = charte.lire_hf(racine)
        try:
            charte.poser_hf(racine, {k: bool(v) for k, v in visibilite.items()})
        except ValueError as err:
            raise DocumentError(str(err)) from err
        apres = charte.lire_hf(racine)
        pkg.set_xml(partname, racine)

        lignes = [
            f"  {nom} : {'visible' if avant[nom] else 'masque'} -> "
            f"{'visible' if apres[nom] else 'masque'}"
            for nom in sorted(avant)
            if avant[nom] != apres[nom]
        ]
        return {
            "action": f"Regler la visibilite des emplacements de {libelle}",
            "details": [
                ("Partie", partname),
                *[
                    (nom, f"{'visible' if avant[nom] else 'masque'} -> "
                          f"{'visible' if apres[nom] else 'masque'}")
                    for nom in sorted(avant)
                    if avant[nom] != apres[nom]
                ],
            ],
            "body": f"{libelle}\n" + ("\n".join(lignes) or "  (aucun changement)"),
            "result": {"partie": partname, "visibilite": apres},
        }

    def _add_chart(self, pkg: OoxmlPackage, params: dict[str, Any]) -> dict[str, Any]:
        slides = figure_tools.slide_partnames(pkg)
        index = _require_slide_index(params, len(slides))
        kind = str(params.get("type") or "histogramme")
        categories = params.get("categories")
        series = params.get("series")
        if not isinstance(categories, list) or not isinstance(series, list):
            raise DocumentError("`categories` et `series` doivent etre des listes.")
        reserves = chart_builder.validate(kind, categories, series)

        cx = int(float(params.get("width_inches") or 6.0) * EMU_PER_INCH)
        cy = int(float(params.get("height_inches") or 3.5) * EMU_PER_INCH)
        source, chart_part, chart_host = chart_builder.build_chart_package(
            kind=kind,
            categories=categories,
            series=series,
            title=str(params.get("titre") or ""),
            legend=params.get("legende", "bas"),
            width_emu=cx,
            height_emu=cy,
        )
        figures = figure_tools.inventory(source, [(chart_host, "graphique")])
        figure = next(f for f in figures if f.kind == "graphique")
        graphic, _forme, _taille = figure_tools.graphic_payload(source, figure)

        host = slides[index]
        copies = figure_tools.rewrite_relationships(
            graphic, source, chart_host, pkg, host, root="ppt"
        )
        forme = figure_tools.wrap_for_pptx(
            graphic,
            x=int(float(params.get("left_inches") or 1.0) * EMU_PER_INCH),
            y=int(float(params.get("top_inches") or 1.5) * EMU_PER_INCH),
            cx=cx,
            cy=cy,
            shape_id=_next_shape_id(pkg, host),
            name=str(params.get("titre") or "Graphique"),
            description="",
        )
        _append_shape(pkg, host, forme)
        apercu = [f"{kind} -- {len(series)} serie(s) sur {len(categories)} categorie(s)"]
        for item in series[:5]:
            apercu.append(
                f"  {item.get('nom') or '(sans nom)'} : "
                + ", ".join("-" if v is None else str(v) for v in item["valeurs"][:8])
            )
        return {
            "action": f"Inserer un graphique ({kind}) dans la diapositive {index}",
            "details": [
                ("Type", kind),
                ("Series", str(len(series))),
                ("Categories", str(len(categories))),
                ("Donnees", "embarquees, modifiables dans PowerPoint"),
            ]
            + [("Attention", r) for r in reserves],
            "body": "\n".join(apercu),
            "result": {"slide_index": index, "parties": copies},
            "warnings": reserves,
        }

    def _figure_copy(self, pkg: OoxmlPackage, params: dict[str, Any]) -> dict[str, Any]:
        slides = figure_tools.slide_partnames(pkg)
        index = _require_slide_index(params, len(slides))
        source_path = params.get("source")
        if not isinstance(source_path, str) or not source_path:
            raise DocumentError("`source` est obligatoire et doit etre une chaine.")
        origin = self.guard.resolve(
            source_path,
            must_exist=True,
            must_be_file=True,
            allowed_suffixes=FIGURE_SOURCE_SUFFIXES,
        )
        source = OoxmlPackage.open(origin)
        hosts = (
            figure_tools.pptx_hosts(source)
            if origin.suffix.lower() == ".pptx"
            else figure_tools.word_hosts(source)
        )
        found = figure_tools.inventory(source, hosts)
        figure_index = params.get("figure")
        if not isinstance(figure_index, int) or isinstance(figure_index, bool):
            raise DocumentError("`figure` est obligatoire et doit etre un entier.")
        if not 0 <= figure_index < len(found):
            raise DocumentError(
                f"figure={figure_index} hors limites : {self.guard.display(origin)} "
                f"compte {len(found)} figure(s) (index valides "
                f"0..{max(len(found) - 1, 0)})."
            )
        figure = found[figure_index]
        graphic, forme_source, (cx, cy) = figure_tools.graphic_payload(source, figure)

        largeur = params.get("width_inches")
        hauteur = params.get("height_inches")
        if largeur is not None and hauteur is None and cx and cy:
            hauteur = float(largeur) * cy / cx
        elif largeur is None and cx:
            largeur, hauteur = cx / EMU_PER_INCH, (cy or cx) / EMU_PER_INCH
        if not largeur or not hauteur:
            raise DocumentError(
                "La figure source ne declare pas de taille et aucune n'a ete donnee : "
                "precise `width_inches`."
            )

        host = slides[index]
        copies = figure_tools.rewrite_relationships(
            graphic, source, figure.host, pkg, host, root="ppt"
        )
        forme = figure_tools.wrap_for_pptx(
            graphic,
            x=int(float(params.get("left_inches") or 1.0) * EMU_PER_INCH),
            y=int(float(params.get("top_inches") or 1.5) * EMU_PER_INCH),
            cx=int(float(largeur) * EMU_PER_INCH),
            cy=int(float(hauteur) * EMU_PER_INCH),
            shape_id=_next_shape_id(pkg, host),
            name=figure.name or f"Figure {figure_index}",
            description=figure.description,
        )
        _append_shape(pkg, host, forme)
        return {
            "action": (
                f"Reprendre la figure {figure_index} ({figure.kind}) de {origin.name} "
                f"dans la diapositive {index}"
            ),
            "details": [
                ("Source", self.guard.display(origin)),
                ("Figure", f"{figure_index} -- {figure.kind}"),
                ("Emplacement d'origine", figure.host_label),
                ("Taille", f"{float(largeur):.2f} x {float(hauteur):.2f} pouces"),
                ("Parties copiees", str(len(copies)) if copies else "aucune"),
            ],
            "body": (
                f"Figure {figure_index} de {origin.name}\n"
                f"  type   : {figure.kind}\n"
                f"  forme  : {forme_source}\n"
                f"  parties: {', '.join(copies) if copies else '(aucune)'}"
            ),
            "result": {"slide_index": index, "type": figure.kind, "parties": copies},
        }

    # ------------------------------------------------------ figures et modeles

    def preview_figure_extract(self, path: str, indexes: list[int], folder: str) -> Preview:
        target = self._path(path)
        pkg = OoxmlPackage.open(target)
        found = figure_tools.inventory(pkg, figure_tools.pptx_hosts(pkg))
        return _extract_preview(self.guard, target, pkg, found, indexes, folder)

    def apply_figure_extract(self, preview: Preview) -> dict[str, Any]:
        pkg = OoxmlPackage.open(Path(preview.payload["path"]))
        return _extract_apply(self.guard, pkg, preview)

    def _template_dir(self) -> Path:
        return self.guard.internal_dir(template_tools.TEMPLATE_DIRNAME)

    def _template_path(self, name: str) -> Path:
        safe = "".join(c for c in name if c.isalnum() or c in "-_ ").strip()
        if not safe or safe != name.strip():
            raise DocumentError(
                f"Nom de modele invalide : {name!r}. Lettres, chiffres, tirets, "
                "soulignes et espaces uniquement -- pas de separateur de chemin."
            )
        return self._template_dir() / f"{safe}.pptx"

    def list_templates(self) -> dict[str, Any]:
        folder = self._template_dir()
        entrees = []
        for squelette in sorted(folder.glob("*.pptx")):
            descripteur = squelette.with_suffix(".json")
            payload: dict[str, Any] = {}
            if descripteur.exists():
                payload = template_tools.read_descriptor(descripteur.read_bytes())
            entrees.append(
                {
                    "nom": squelette.stem,
                    "fichier": self.guard.display(squelette),
                    "taille_octets": squelette.stat().st_size,
                    "capture_le": payload.get("capture_le"),
                    "masques": len(payload.get("masques") or []),
                    "taille_diapositive_pouces": payload.get("taille_diapositive_pouces"),
                }
            )
        return {
            "dossier": self.guard.display(folder),
            "modeles": entrees,
            "note": (
                "Un modele PowerPoint porte les masques, les mises en page, le theme et"
                " la taille de diapositive d'une presentation source. Jamais ses"
                " diapositives."
            ),
        }

    def preview_template_capture(self, source: str, name: str) -> Preview:
        origin = self._path(source)
        pkg = OoxmlPackage.open(origin)
        squelette, notes = template_tools.capture_pptx(pkg)
        descripteur = template_tools.describe_template(squelette, kind="powerpoint")
        descripteur["source"] = self.guard.display(origin)

        destination = self._template_path(name)
        exists = destination.exists()
        masques = descripteur.get("masques") or []
        mises_en_page = sum(len(m.get("mises_en_page") or []) for m in masques)
        lignes = [f"Modele capture depuis {self.guard.display(origin)}"]
        for masque in masques:
            lignes.append(f"Masque {masque['partie']} :")
            lignes += [
                f"  - {mp['nom'] or mp['partie']}" for mp in (masque.get("mises_en_page") or [])
            ]
        return Preview(
            action=("Remplacer" if exists else "Enregistrer")
            + f" le modele {name!r} d'apres {self.guard.display(origin)}",
            details=[
                ("Source", self.guard.display(origin)),
                ("Modele", self.guard.display(destination)),
                ("Masques repris", str(len(masques))),
                ("Mises en page reprises", str(mises_en_page)),
                (
                    "Taille de diapositive",
                    " x ".join(
                        str(v) for v in (descripteur.get("taille_diapositive_pouces") or ["?"])
                    )
                    + " pouces",
                ),
                ("Existe deja", "OUI - il sera remplace" if exists else "non"),
            ]
            + [("Note", n) for n in notes],
            body="\n".join(lignes),
            digest=file_digest(destination),
            payload={
                "source": str(origin),
                "target": str(destination),
                "descriptor": descripteur,
            },
        )

    def apply_template_capture(self, preview: Preview) -> dict[str, Any]:
        origin = Path(preview.payload["source"])
        destination = Path(preview.payload["target"])
        self._check_digest(destination, preview.digest)
        squelette, notes = template_tools.capture_pptx(OoxmlPackage.open(origin))
        self.guard.ensure_parent(destination)
        squelette.save(destination)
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
        squelette = self._template_path(name)
        if not squelette.exists():
            raise DocumentError(
                f"Modele inconnu : {name!r}. Aucun fichier "
                f"{self.guard.display(squelette)}. Capture-le d'abord avec "
                "pptx_template_capture, ou appelle pptx_templates pour voir la liste."
            )
        destination = self.guard.resolve(path, allowed_suffixes=POWERPOINT_SUFFIXES)
        exists = destination.exists()
        return Preview(
            action=("Remplacer" if exists else "Creer")
            + f" {self.guard.display(destination)} d'apres le modele {name!r}",
            details=[
                ("Modele", name),
                ("Destination", self.guard.display(destination)),
                ("Diapositive de titre", title or "(aucune)"),
                ("Existe deja", "OUI - le contenu actuel sera perdu" if exists else "non"),
            ],
            digest=file_digest(destination),
            payload={"skeleton": str(squelette), "target": str(destination), "title": title},
        )

    def apply_create_from_template(self, preview: Preview) -> dict[str, Any]:
        squelette = Path(preview.payload["skeleton"])
        destination = Path(preview.payload["target"])
        self._check_digest(destination, preview.digest)
        backup = self._backup(destination)
        self.guard.ensure_parent(destination)
        shutil.copy2(squelette, destination)
        titre = preview.payload.get("title") or ""
        if titre:
            prs = self._open(destination)
            slide = prs.slides.add_slide(prs.slide_layouts[0])
            cible = slide_tools.find_title(slide)
            if cible is not None:
                cible.text_frame.text = titre
            prs.core_properties.title = titre
            self._save(prs, destination)
        return {
            "path": self.guard.display(destination),
            "modele": squelette.stem,
            "backup": backup,
        }


# --------------------------------------------------------------------------- aides


def _ligne_de_corps(brut: Any, position: int) -> tuple[str, int]:
    """`"texte"` ou `{"texte": ..., "niveau": n}` -> `(texte, niveau)`.

    Le niveau est ce qui manque a une ecriture par bloc de texte : sans lui,
    toutes les puces sont de premier rang, et c'est justement la hierarchie qui
    fait un corps de diapositive.
    """
    if isinstance(brut, str):
        return brut, 0
    if isinstance(brut, dict):
        texte = brut.get("texte")
        niveau = brut.get("niveau", 0)
        if not isinstance(texte, str):
            raise DocumentError(f"`lines[{position}].texte` doit etre une chaine.")
        if not isinstance(niveau, int) or isinstance(niveau, bool) or not 0 <= niveau <= 8:
            raise DocumentError(f"`lines[{position}].niveau` doit etre un entier de 0 a 8.")
        return texte, niveau
    raise DocumentError(
        f"`lines[{position}]` doit etre une chaine ou un objet "
        "{\"texte\": ..., \"niveau\": 0}."
    )


def _lignes_de_contraste(bilan: dict[str, Any]) -> list[tuple[str, str]]:
    """Le contraste en clair, pour la fenetre : un rapport, ou pourquoi il n'y en a pas."""
    lignes: list[tuple[str, str]] = []
    for cle, texte in (bilan.get("textes") or {}).items():
        if texte.get("rapport") is None:
            lignes.append((f"Contraste {cle}", f"non calculable -- {texte.get('origine', '')}"))
            continue
        lignes.append(
            (
                f"Contraste {cle}",
                f"{texte['rapport']}:1 ({texte['couleur_hex']} sur {bilan['fond_hex']},"
                f" seuil {texte['seuil']}:1) -- {texte['etat']}",
            )
        )
    return lignes


def _debordements_du_plan(plan: PlanDeDiapositives) -> list[dict[str, Any]]:
    """Les debordements de toutes les etapes, chacun rattache a la sienne."""
    return [{"etape": etape.index, **d} for etape in plan.etapes for d in etape.debordements]


def _hauteur_du_paquet(pkg: OoxmlPackage) -> float | None:
    """Hauteur de diapositive lue dans `p:sldSz`, en pouces."""
    taille = pkg.xml(pkg.main_partname()).find(qn("p:sldSz"))
    try:
        return int(taille.get("cy")) / EMU_PER_INCH if taille is not None else None
    except (TypeError, ValueError):
        return None


def _corps_imposes_par_les_mises_en_page(pkg: OoxmlPackage, masque: str) -> list[str]:
    """Les emplacements de mise en page qui declarent leur propre corps.

    Ils ne suivront pas l'echelle du masque : leur `a:lstStyle` gagne sur lui.
    Les nommer vaut mieux que de les laisser decouvrir a la projection.
    """
    imposes: list[str] = []
    for partie in sorted(n for n in pkg.partnames() if n.startswith("ppt/slideLayouts/slideLayout")):
        if not partie.endswith(".xml") or couleurs.masque_de(pkg, partie) != masque:
            continue
        racine = pkg.xml(partie)
        csld = racine.find(qn("p:cSld"))
        nom = csld.get("name") if csld is not None else partie
        for forme in racine.iter(qn("p:sp")):
            ph = forme.find(f"{qn('p:nvSpPr')}/{qn('p:nvPr')}/{qn('p:ph')}")
            taille = forme.find(
                f"{qn('p:txBody')}/{qn('a:lstStyle')}/{qn('a:lvl1pPr')}/{qn('a:defRPr')}"
            )
            if ph is not None and taille is not None and taille.get("sz"):
                imposes.append(f"{nom} ({ph.get('type') or 'corps'})")
    return imposes


def _diapositives_aux_corps_en_dur(pkg: OoxmlPackage) -> list[int]:
    """Les diapositives dont un segment de texte porte sa taille en propre."""
    rangs: list[int] = []
    for rang, partie in enumerate(figure_tools.slide_partnames(pkg)):
        if any(noeud.get("sz") for noeud in pkg.xml(partie).iter(qn("a:rPr"))):
            rangs.append(rang)
    return rangs


def _hauteur_pouces(prs: PresentationObject) -> float | None:
    return prs.slide_height / EMU_PER_INCH if prs.slide_height else None


def _move_slide(prs: PresentationObject, params: dict[str, Any]) -> dict[str, Any]:
    """Reordonne une diapositive.

    Deplacer l'entree de la liste ordonnee suffit : les parties ne bougent pas,
    et le nom `slideN.xml` ne suit jamais l'ordre d'affichage -- s'y fier serait
    l'erreur.
    """
    total = len(prs.slides)
    depuis = _require_slide_index(params, total)
    vers = params.get("vers")
    if not isinstance(vers, int) or isinstance(vers, bool):
        raise DocumentError("`vers` est obligatoire et doit etre un entier.")
    if not 0 <= vers < total:
        raise DocumentError(
            f"vers={vers} hors limites : la presentation compte {total} diapositive(s) "
            f"(index valides 0..{total - 1})."
        )
    if depuis == vers:
        raise DocumentError("La diapositive est deja a cette position.")

    titres = [_slide_title(s) or f"(diapositive {i})" for i, s in enumerate(prs.slides)]
    liste = prs.slides._sldIdLst
    entrees = list(liste)
    cible = entrees[depuis]
    liste.remove(cible)
    restantes = list(liste)
    if vers >= len(restantes):
        liste.append(cible)
    else:
        restantes[vers].addprevious(cible)

    apres = titres[:]
    apres.insert(vers, apres.pop(depuis))
    return {
        "action": f"Deplacer la diapositive {depuis} en position {vers}",
        "details": [("De", str(depuis)), ("Vers", str(vers))],
        "body": (
            "avant : " + " | ".join(t[:24] for t in titres) + "\n"
            "apres : " + " | ".join(t[:24] for t in apres)
        ),
        "result": {"de": depuis, "vers": vers},
    }


def _fond_en_clair(decrit: dict[str, Any] | None) -> str:
    """Un fond rendu lisible pour la fenetre de validation.

    L'autovalidation etant active, aucune fenetre ne s'ouvre : cette ligne est la
    **seule** description que l'utilisateur aura du geste. « Poser un fond » ne
    vaut rien ; « couleur unie theme:accent1 » se verifie.
    """
    if decrit is None:
        return "aucun fond propre (herite de l'etage superieur)"
    reference = decrit.get("reference")
    return f"{decrit['nature']}{f' {reference}' if reference else ''}"


def _next_shape_id(pkg: OoxmlPackage, partname: str) -> int:
    """Identifiant de forme libre dans une diapositive."""
    used = {0}
    for node in pkg.xml(partname).iter():
        if isinstance(node.tag, str) and node.tag.endswith("}cNvPr"):
            try:
                used.add(int(str(node.get("id"))))
            except (TypeError, ValueError):
                continue
    return max(used) + 1


def _append_shape(pkg: OoxmlPackage, partname: str, shape: etree._Element) -> None:
    from ..office.ns import qn as oqn

    root = pkg.xml(partname)
    csld = root.find(oqn("p:cSld"))
    tree = csld.find(oqn("p:spTree")) if csld is not None else None
    if tree is None:
        raise DocumentError(f"La diapositive {partname} n'a pas d'arbre de formes.")
    tree.append(shape)
    pkg.set_xml(partname, root)


def _describe_shape(chemin: str, shape: Any) -> dict[str, Any]:
    """Une forme telle qu'un agent doit la voir pour agir dessus.

    L'index reste un **entier** pour une forme de premier niveau : c'est ce
    qu'attend `poser_texte`, et le changer casserait la seule reference que
    l'agent possede. Une forme imbriquee dans un groupe porte un chemin
    (`"2.1"`), qui dit du meme coup qu'elle n'est pas atteignable par cet outil.
    """
    entree: dict[str, Any] = {
        "index": int(chemin) if "." not in chemin else chemin,
        "name": str(getattr(shape, "name", "")),
        "kind": str(slide_tools.safe_shape_type(shape) or "inconnu"),
        "is_placeholder": bool(getattr(shape, "is_placeholder", False)),
        "has_text": bool(getattr(shape, "has_text_frame", False)),
        "text": shape.text_frame.text if getattr(shape, "has_text_frame", False) else "",
    }
    if entree["is_placeholder"]:
        entree["ph_idx"] = slide_tools.placeholder_index(shape)
        entree["ph_type"] = slide_tools.placeholder_type(shape)
    for attribut, cle in (("left", "x"), ("top", "y"), ("width", "cx"), ("height", "cy")):
        valeur = getattr(shape, attribut, None)
        entree.setdefault("position_pouces", {})[cle] = (
            round(int(valeur) / EMU_PER_INCH, 2) if valeur is not None else None
        )
    if getattr(shape, "has_table", False):
        table = shape.table
        entree["tableau"] = {
            "lignes": len(table.rows),
            "colonnes": len(table.columns),
            "cellules": [
                [cell.text.replace("\n", " ") for cell in row.cells]
                for row in table.rows[:5]
            ],
            "lignes_non_montrees": max(len(table.rows) - 5, 0),
        }
    if getattr(shape, "has_chart", False):
        chart = shape.chart
        entree["graphique"] = {
            "type": str(chart.chart_type),
            "series": [str(s.name) for s in chart.plots[0].series] if chart.plots else [],
            "categories": [str(c) for c in list(chart.plots[0].categories)[:10]]
            if chart.plots
            else [],
        }
    return entree


def _slide_title(slide: Any) -> str:
    """Titre de la diapositive, cherche **par son type** et non par son index.

    `slide.shapes.title` ne teste que l'index 0. Une mise en page dont le titre
    porte un autre index rend alors « pas de titre » ; pire, un corps place a
    l'index 0 est rendu comme titre. Les deux erreurs sont silencieuses.
    """
    try:
        titre = slide_tools.find_title(slide)
    except DocumentError:
        return ""
    if titre is None or not getattr(titre, "has_text_frame", False):
        return ""
    return titre.text_frame.text


def _first_text(slide: Any) -> str:
    for shape in slide.shapes:
        if getattr(shape, "has_text_frame", False) and shape.text_frame.text:
            return shape.text_frame.text
    return ""


def _body_placeholder(slide: Any) -> Any:
    """Premier espace reserve pouvant accueillir du corps de texte.

    Le retenir par « ce qui n'est pas l'index 0 » -- la regle qui vient a
    l'esprit -- se trompe dans quatre cas au moins du modele par defaut : sur
    « Image avec legende », elle retient l'espace reserve a l'image, qui accepte
    du texte ; sur « Comparaison », l'intitule de 0,7 pouce au lieu du contenu ;
    sur « Deux contenus », elle ignore le second ; et sur une mise en page dont
    le titre n'est pas a l'index 0, elle ecrase le titre.

    L'appariement se fait donc par **type** d'espace reserve.
    """
    candidats = slide_tools.body_candidates(slide)
    return candidats[0] if candidats else None


def _body_lines(body: Any) -> list[str]:
    if body is None or body == "":
        return []
    if isinstance(body, str):
        return body.split("\n")
    if isinstance(body, list) and all(isinstance(item, str) for item in body):
        return list(body)
    raise DocumentError("`body` doit etre une chaine ou une liste de chaines.")


def _drop_slide(prs: PresentationObject, index: int) -> None:
    """Retire une diapositive.

    python-pptx n'expose pas de suppression : il faut retirer l'entree de la
    liste ordonnee **et** la relation qui la porte, faute de quoi le fichier
    conserve une partie orpheline.
    """
    liste = prs.slides._sldIdLst
    entrees = list(liste)
    cible = entrees[index]
    prs.part.drop_rel(cible.rId)
    liste.remove(cible)


def _inches(params: dict[str, Any], key: str, default: float) -> Any:
    value = params.get(key, default)
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
        raise DocumentError(f"`{key}` doit etre un nombre positif, exprime en pouces.")
    return Inches(float(value))


def _require_slide_index(params: dict[str, Any], total: int) -> int:
    value = params.get("slide_index")
    if not isinstance(value, int) or isinstance(value, bool):
        raise DocumentError("Le parametre 'slide_index' est obligatoire et doit etre un entier.")
    if value < 0 or value > total - 1:
        raise DocumentError(
            f"slide_index={value} hors limites : la presentation compte {total} "
            f"diapositive(s) (index valides 0..{max(total - 1, 0)}). "
            "Relis avec pptx_inspect (niveau contenu)."
        )
    return value


def _text_frames(prs: PresentationObject) -> list[Any]:
    """Tous les cadres modifiables, **groupes et notes compris**.

    Sans les groupes ni les notes, un remplissage refuse « aucune occurrence
    trouvee » sur un texte que l'utilisateur voit dans son fichier -- et le refus
    est alors plus trompeur qu'utile.
    """
    return slide_tools.text_frames(prs, include_notes=True)


def _replace_everywhere(
    prs: PresentationObject, search: str, replacement: str, match_case: bool
) -> tuple[int, int]:
    count = 0
    flattened = 0
    for frame in _text_frames(prs):
        for paragraph in frame.paragraphs:
            texte = "".join(run.text for run in paragraph.runs)
            hits = _count(texte, search, match_case)
            if not hits:
                continue
            count += hits
            # Cas simple : l'occurrence tient dans un seul `run`, la mise en
            # forme locale survit.
            traites = 0
            for run in paragraph.runs:
                local = _count(run.text, search, match_case)
                if local:
                    run.text = _replace(run.text, search, replacement, match_case)
                    traites += local
            if traites < hits:
                # L'occurrence est coupee entre plusieurs `run` : on reecrit le
                # paragraphe en bloc, ce qui aplatit sa mise en forme interne.
                nouveau = _replace(texte, search, replacement, match_case)
                for run in paragraph.runs[1:]:
                    run.text = ""
                if paragraph.runs:
                    paragraph.runs[0].text = nouveau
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


#: Ce qu'un remplissage de fond declare, traduit en clair. Le nom de l'element
#: suffit a dire la nature du fond ; sa valeur exacte, elle, se lit dans les
#: lignes de couleur.
_FONDS = {
    "a:solidFill": "couleur unie",
    "a:gradFill": "degrade",
    "a:blipFill": "image",
    "a:pattFill": "motif",
    "a:noFill": "aucun",
    "a:grpFill": "herite du groupe",
}


def _couleur_en_clair(noeud: Any) -> str:
    """La couleur d'un remplissage, **sans jamais la resoudre**.

    Une couleur de theme se rend par son role (`accent1`), pas par l'hexadecimal
    qu'Office en tire : la passerelle ne sait pas calculer ce qu'une nuance
    produit, et l'ecrire donnerait un ton different du reste du document.
    """
    scheme = noeud.find(f".//{qn('a:schemeClr')}")
    if scheme is not None:
        nuances = [local for local in ("lumMod", "lumOff", "shade", "tint")
                   if scheme.find(qn(f"a:{local}")) is not None]
        suffixe = f" ({', '.join(nuances)})" if nuances else ""
        return f"theme:{scheme.get('val')}{suffixe}"
    srgb = noeud.find(f".//{qn('a:srgbClr')}")
    if srgb is not None:
        return f"#{srgb.get('val')}"
    return "non resolue"


def _ligne_de_fond(slide: Any, index: int) -> list[str]:
    """Le fond propre d'une diapositive, s'il en porte un.

    Un fond ne produit **aucune ligne de texte** : sans cette ligne, poser un
    fond afficherait « Aucune modification visible du contenu » dans la fenetre
    de validation, c'est-a-dire ferait valider a l'aveugle.
    """
    csld = slide.element.find(qn("p:cSld"))
    if csld is None:
        return []
    fond = csld.find(qn("p:bg"))
    if fond is None:
        return []
    for balise, libelle in _FONDS.items():
        noeud = fond.find(f".//{qn(balise)}")
        if noeud is not None:
            detail = (
                f" {_couleur_en_clair(noeud)}"
                if balise in ("a:solidFill", "a:gradFill")
                else ""
            )
            return [f"[{index} fond] {libelle}{detail} (propre a la diapositive)"]
    reference = fond.find(qn("p:bgRef"))
    if reference is not None:
        return [f"[{index} fond] reference de theme idx={reference.get('idx')}"]
    return [f"[{index} fond] present, nature non reconnue"]


def _ligne_de_transition(slide: Any, index: int) -> list[str]:
    """La transition d'une diapositive, rendue par son nom et son enchainement.

    Une transition ne se voit qu'a la projection : la fenetre ne peut pas en
    montrer l'apparence. Elle peut en revanche montrer **la decision** -- quel
    effet, a quelle vitesse, et si l'on avance au clic -- et c'est ce que
    l'utilisateur a choisi.
    """
    transition = slide.element.find(qn("p:transition"))
    if transition is None:
        return []
    effets = [
        etree.QName(enfant).localname
        for enfant in transition
        if isinstance(enfant.tag, str) and etree.QName(enfant).localname != "sndAc"
    ]
    nom = effets[0] if effets else "sans effet"
    vitesse = transition.get("spd") or "fast (defaut)"
    au_clic = transition.get("advClick", "1") not in ("0", "false")
    avance = "au clic" if au_clic else "automatique"
    return [f"[{index} transition] {nom} -- vitesse : {vitesse} -- avance : {avance}"]


def _texte_de_cadre(cadre: Any) -> list[str]:
    """Le texte d'un cadre, **les champs rendus comme des champs**.

    `text_frame.text` rend la valeur **en cache** d'un `a:fld` : un numero de
    diapositive s'y affiche « 4 ». Un « 4 » ecrit en dur et un vrai champ sont
    alors indiscernables dans la fenetre de validation -- ce qui viderait de son
    controle la regle « le numero s'ecrit avec le champ, jamais en clair ».
    """
    lignes: list[str] = []
    for paragraphe in cadre._txBody.findall(qn("a:p")):
        morceaux: list[str] = []
        for enfant in paragraphe:
            if not isinstance(enfant.tag, str):
                continue
            local = etree.QName(enfant).localname
            if local == "r":
                noeud = enfant.find(qn("a:t"))
                morceaux.append(noeud.text or "" if noeud is not None else "")
            elif local == "fld":
                morceaux.append(f"{{champ:{enfant.get('type') or 'inconnu'}}}")
            elif local == "br":
                morceaux.append("\n")
        lignes.extend("".join(morceaux).split("\n"))
    return lignes or [""]


def _deck_lines(prs: PresentationObject) -> list[str]:
    """Representation textuelle stable, utilisee pour le diff de l'apercu.

    **Descend dans les groupes et rend les notes.** Sans cela, modifier une zone
    de texte groupee produit un diff vide, et la fenetre de validation affiche
    « aucune modification visible » pour une modification bien reelle : le
    contraire de ce qu'un apercu doit faire.

    **Rend aussi ce qui n'est pas du texte** -- fond, transition, champs -- pour
    la meme raison, poussee d'un cran : un fond, une transition ou une police ne
    produisent aucune ligne de diff, et la fenetre afficherait « Aucune
    modification visible du contenu » pour une modification bien reelle. C'est
    exactement ce qui fait valider a l'aveugle, et c'est ce que le §8.1 du lot
    designe comme redhibitoire.
    """
    lines: list[str] = []
    largeur = getattr(prs, "slide_width", None)
    hauteur = getattr(prs, "slide_height", None)
    if largeur and hauteur:
        lines.append(
            f"=== presentation : {largeur / EMU_PER_INCH:.3f} x "
            f"{hauteur / EMU_PER_INCH:.3f} pouces ==="
        )
    for index, slide in enumerate(prs.slides):
        lines.append(f"=== diapositive {index} ({slide.slide_layout.name}) ===")
        lines.extend(_ligne_de_fond(slide, index))
        lines.extend(_ligne_de_transition(slide, index))
        for chemin, shape in slide_tools.walk_shapes(slide, where=f"La diapositive {index}"):
            if getattr(shape, "has_text_frame", False):
                for texte in _texte_de_cadre(shape.text_frame):
                    lines.append(f"[{index}.{chemin}] {texte}")
            elif getattr(shape, "has_table", False):
                for r_index, row in enumerate(shape.table.rows):
                    contenu = " | ".join(cell.text.replace("\n", " ") for cell in row.cells)
                    lines.append(f"[{index}.{chemin} tableau ligne {r_index}] {contenu}")
            else:
                genre = slide_tools.safe_shape_type(shape) or "inconnu"
                lines.append(f"[{index}.{chemin}] <{genre}> {shape.name}")
        if slide.has_notes_slide:
            cadre = slide.notes_slide.notes_text_frame
            for texte in (cadre.text if cadre is not None else "").split("\n"):
                lines.append(f"[{index} notes] {texte}")
    return lines


def _slide_count(lines: list[str]) -> int:
    return sum(1 for line in lines if line.startswith("=== diapositive "))
