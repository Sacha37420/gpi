"""Sortie chez l'utilisateur : formats, reserves, manifeste de lignee.

Le seul geste du module qui ecrive hors du temporaire. Trois regles le
gouvernent, et elles sont reprises telles quelles dans la fenetre de validation :

* **chaque format avoue ce qu'il coute.** Un `.svg` que Word refuse, un `.png`
  dont le texte est fige, une page de 3,5 Mo : ces reserves se lisent avant de
  valider, pas apres avoir envoye le fichier ;
* **le manifeste part avec la figure.** `<nom>.sources.md` pour qui la recoit,
  `<nom>.sources.json` pour un outil. Il n'est pas desactivable ;
* **une figure a lignee vide ne sort pas** (`lineage.check_exportable`).

Le manifeste et le bloc sources grave dans la figure ne font pas doublon : la
page se lit en ligne avec son manifeste a cote, l'image part dans un diaporama
en le perdant. Chacun couvre un trajet que l'autre ne couvre pas.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..errors import FigureError
from .lineage import Lineage, literal_summary, sources_block
from .spec import OUTPUT_FORMATS, check_output_suffix

#: Suffixes des deux fichiers de lignee ecrits a cote de chaque sortie.
MANIFEST_SUFFIXES: tuple[str, ...] = (".sources.md", ".sources.json")


def check_suffix_available(suffixe: str, meta: dict[str, Any]) -> None:
    """Refuse un format que cette figure-la ne peut pas produire.

    Deux cas, et tous deux se decouvriraient sinon apres validation -- donc trop
    tard, l'utilisateur ayant deja approuve une ecriture qui echoue :

    * un `.png` demande alors qu'aucun rendu n'a eu lieu ;
    * un `.svg` demande sur un graphique plotly, qui n'en produit pas -- c'est
      une page interactive, pas un dessin de la passerelle.
    """
    format_ = OUTPUT_FORMATS[suffixe]
    if suffixe == ".png" and not meta.get("rendu"):
        raise FigureError(
            f"La figure '{meta.get('figure_id')}' n'a pas encore ete rendue en image. "
            "Appelle figure_render avant d'exporter un .png -- le HTML et le SVG, eux, "
            "sont deja disponibles."
        )
    if suffixe == ".svg" and meta.get("famille") == "graphique":
        raise FigureError(
            "Un graphique de donnees ne produit pas de SVG : c'est une figure "
            "interactive. Exporte-le en .html pour le web, ou en .png apres "
            "figure_render pour un document Office."
        )
    if format_["besoin_rendu"] and not meta.get("rendu"):
        raise FigureError(f"Le format {suffixe} demande un rendu prealable (figure_render).")


def caveats(suffixe: str) -> list[str]:
    """Ce que ce format coute, tel que la fenetre l'affichera."""
    return [str(OUTPUT_FORMATS[suffixe]["reserve"])]


def source_for(suffixe: str, paths: Any) -> Path:
    """Artefact du temporaire correspondant au format demande."""
    return {
        ".html": paths.html,
        ".svg": paths.svg,
        ".png": paths.png,
        ".json": paths.json,
    }[suffixe]


def check_output(sortie: Any, index: int) -> dict[str, Any]:
    """Valide la forme d'une demande de sortie, sans rien resoudre encore.

    Le controle de forme est separe de la resolution de chemin pour que le
    message parle de ce que l'agent a ecrit -- « la sortie 2 n'a pas de
    `figure_id` » -- plutot que d'un chemin qu'il n'a pas encore vu.
    """
    if not isinstance(sortie, dict):
        raise FigureError(
            f"La sortie {index} n'est pas un objet. Chaque sortie s'ecrit "
            "{'figure_id': '...', 'path': 'dossier/nom.png'}."
        )
    figure_id = str(sortie.get("figure_id") or "").strip()
    chemin = str(sortie.get("path") or "").strip()
    if not figure_id:
        raise FigureError(f"La sortie {index} ne nomme aucune figure (`figure_id` manquant).")
    if not chemin:
        raise FigureError(f"La sortie {index} n'a pas de chemin de destination (`path`).")
    suffixe = check_output_suffix(Path(chemin).suffix)
    return {"figure_id": figure_id, "path": chemin, "suffixe": suffixe}


def manifest_json(meta: dict[str, Any], lineage: Lineage, cible: str) -> str:
    """Le manifeste lisible par un outil."""
    charge = {
        "figure_id": meta.get("figure_id"),
        "famille": meta.get("famille"),
        "titre": meta.get("titre"),
        "texte_de_remplacement": meta.get("texte_de_remplacement"),
        "fichier": cible,
        "lineage": lineage.to_dict(),
        "rapport": meta.get("rapport"),
        "warnings": list(meta.get("warnings") or []),
        "rendu": meta.get("rendu"),
    }
    return json.dumps(charge, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def manifest_markdown(meta: dict[str, Any], lineage: Lineage, cible: str) -> str:
    """Le manifeste lisible par qui recoit la figure.

    Quand tout est litteral -- un logigramme entierement redige par l'agent -- il
    le dit noir sur blanc. C'est **plus** honnete, pas moins : le lecteur sait
    alors qu'il regarde une redaction et non un releve.
    """
    litteraux = literal_summary(lineage)
    lignes = [
        f"# {meta.get('titre') or meta.get('figure_id')}",
        "",
        f"Fichier : `{cible}`",
        f"Famille : {meta.get('famille')}",
        "",
        "## Sources",
        "",
    ]
    lignes += [f"- {ligne}" for ligne in sources_block(lineage)]
    lignes += ["", "## Valeurs ecrites par l'agent", ""]
    if litteraux["entries"]:
        lignes += [f"- {entree}" for entree in litteraux["entries"]]
    else:
        lignes.append("- Aucune.")

    if lineage.steps:
        lignes += ["", "## Comment cette figure a ete produite", ""]
        for etape in lineage.steps:
            parametres = ", ".join(
                f"{cle} = {valeur}" for cle, valeur in sorted((etape.get("parametres") or {}).items())
            )
            lignes.append(f"- `{etape.get('outil')}` — {parametres or 'sans parametre'}")

    avertissements = list(meta.get("warnings") or [])
    if avertissements:
        lignes += ["", "## Avertissements", ""]
        lignes += [f"- {avertissement}" for avertissement in avertissements]

    lignes += [
        "",
        "---",
        "",
        "Manifeste produit par la passerelle `aiw`. Il n'est pas desactivable : une "
        "figure sans ses sources est exactement l'objet que ce module existe pour "
        "empecher.",
        "",
    ]
    return "\n".join(lignes)


def sidecars(cible: Path) -> dict[str, Path]:
    """Les deux fichiers de lignee, a cote de la sortie.

    Le nom complet du fichier est conserve -- `carte.png.sources.md` et non
    `carte.sources.md`. C'est volontairement redondant : la meme figure exportee
    en `.png` et en `.html` produirait sinon deux manifestes de meme nom, et le
    second effacerait le premier sans que rien ne le signale.
    """
    return {suffixe: cible.with_name(cible.name + suffixe) for suffixe in MANIFEST_SUFFIXES}


__all__ = [
    "MANIFEST_SUFFIXES",
    "caveats",
    "check_output",
    "check_suffix_available",
    "manifest_json",
    "manifest_markdown",
    "sidecars",
    "source_for",
]
