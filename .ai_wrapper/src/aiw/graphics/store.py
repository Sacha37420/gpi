"""Ce qu'une figure laisse dans le temporaire, et sous quels noms.

Une figure vit sous un `figure_id` normalise et quatre fichiers au plus :

* `<id>.svg` -- le dessin, pour les familles que la passerelle trace elle-meme ;
* `<id>.json` -- la figure rejouable : specification plotly, ou description du
  logigramme ou de la frise. C'est **la reference** d'une figure, avec le SVG ;
* `<id>.html` -- la page autonome ;
* `<id>.png` -- l'image, quand un rendu a eu lieu ;
* `<id>.meta.json` -- ce que la figure sait d'elle-meme : sa famille, sa lignee,
  son rapport, ses avertissements, son texte de remplacement.

Aucun de ces chemins n'est construit a la main : ils partent tous du
`resolve_in()` de l'execution, donc du gardien du temporaire.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..errors import FigureError
from ..names import normalize_identifier
from .lineage import Lineage

#: Sous-dossier des figures dans une execution. Un seul niveau : une execution
#: porte quelques figures, pas une arborescence.
FIGURES_DIRNAME = "figures"

#: Extensions produites, dans l'ordre ou elles se lisent.
ARTEFACTS: tuple[str, ...] = (".svg", ".json", ".html", ".png", ".meta.json")


def normalize_figure_id(brut: Any, *, defaut: str = "figure") -> str:
    """Identifiant de figure exploitable par du code, nom d'origine conserve ailleurs.

    Reutilise `aiw/names.py`, partage avec l'analyse et la cartographie : deux
    normalisations differentes finiraient par diverger, et une divergence sur les
    noms ne se voit pas -- elle se lit six mois plus tard dans un fichier
    introuvable.
    """
    nom = normalize_identifier(brut or defaut, fallback=defaut)
    return nom[:60]


def relative_paths(figure_id: str) -> dict[str, str]:
    """Chemins relatifs a l'execution, pour chaque artefact d'une figure."""
    nom = normalize_figure_id(figure_id)
    return {
        "svg": f"{FIGURES_DIRNAME}/{nom}.svg",
        "json": f"{FIGURES_DIRNAME}/{nom}.json",
        "html": f"{FIGURES_DIRNAME}/{nom}.html",
        "png": f"{FIGURES_DIRNAME}/{nom}.png",
        "meta": f"{FIGURES_DIRNAME}/{nom}.meta.json",
    }


@dataclass
class FigurePaths:
    """Les chemins absolus d'une figure, deja resolus par le gardien."""

    svg: Path
    json: Path
    html: Path
    png: Path
    meta: Path

    def artifacts(self, display: Any) -> dict[str, str]:
        """Ce qui existe reellement sur le disque, en chemins lisibles."""
        return {
            nom: display(chemin)
            for nom, chemin in (
                ("svg", self.svg),
                ("json", self.json),
                ("html", self.html),
                ("png", self.png),
                ("meta", self.meta),
            )
            if chemin.exists()
        }


def write_figure(
    paths: FigurePaths,
    *,
    figure_id: str,
    famille: str,
    titre: str,
    sous_titre: str,
    texte_de_remplacement: str,
    svg: str | None,
    figure_json: dict[str, Any] | None,
    html: str,
    lineage: Lineage,
    rapport: dict[str, Any],
    warnings: list[str],
    theme: str,
) -> dict[str, Any]:
    """Ecrit les artefacts d'une figure et rend ses metadonnees.

    `newline="\\n"` partout : deux executions identiques doivent rendre le meme
    octet, y compris sous Windows ou `write_text` traduirait les fins de ligne.
    C'est ce qui rend une figure comparable d'une execution a l'autre.
    """
    if svg is not None:
        paths.svg.write_text(svg, encoding="utf-8", newline="\n")
    if figure_json is not None:
        paths.json.write_text(
            json.dumps(figure_json, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
            newline="\n",
        )
    paths.html.write_text(html, encoding="utf-8", newline="\n")

    meta = {
        "figure_id": figure_id,
        "famille": famille,
        "titre": titre,
        "sous_titre": sous_titre,
        "texte_de_remplacement": texte_de_remplacement,
        "theme": theme,
        "lineage": lineage.to_dict(),
        "rapport": rapport,
        "warnings": list(warnings),
        # Rempli par `figure_render` : tant qu'il vaut None, aucune image n'existe
        # et l'export en `.png` doit refuser plutot que d'ecrire un fichier vide.
        "rendu": None,
    }
    write_meta(paths.meta, meta)
    return meta


def write_meta(chemin: Path, meta: dict[str, Any]) -> None:
    chemin.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
        newline="\n",
    )


def read_meta(chemin: Path) -> dict[str, Any]:
    """Metadonnees d'une figure, ou refus qui dit qu'elle n'existe pas."""
    if not chemin.exists():
        raise FigureError(
            f"Figure inconnue dans cette execution : {chemin.stem.replace('.meta', '')}. "
            "Appelle figure_list pour voir celles qui existent."
        )
    try:
        charge = json.loads(chemin.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise FigureError(f"Metadonnees de figure illisibles ({chemin.name}) : {exc}") from exc
    if not isinstance(charge, dict):
        raise FigureError(f"Metadonnees de figure invalides ({chemin.name}).")
    return charge


def summary(meta: dict[str, Any]) -> dict[str, Any]:
    """Vue courte d'une figure, telle que `figure_list` la rend."""
    rendu = meta.get("rendu") or {}
    return {
        "figure_id": meta.get("figure_id"),
        "famille": meta.get("famille"),
        "titre": meta.get("titre"),
        "theme": meta.get("theme"),
        "rendue": bool(rendu),
        "dimensions_px": rendu.get("dimensions_px"),
        "warnings": list(meta.get("warnings") or []),
    }


def list_figures(run_dir: Path) -> list[dict[str, Any]]:
    """Figures d'une execution, de la plus recemment ecrite a la plus ancienne."""
    dossier = run_dir / FIGURES_DIRNAME
    if not dossier.is_dir():
        return []
    metas: list[tuple[float, dict[str, Any]]] = []
    for chemin in dossier.glob("*.meta.json"):
        try:
            metas.append((chemin.stat().st_mtime, read_meta(chemin)))
        except (FigureError, OSError):
            # Une figure a moitie ecrite ne doit pas empecher de lister les autres.
            continue
    return [summary(meta) for _, meta in sorted(metas, key=lambda paire: paire[0], reverse=True)]


__all__ = [
    "ARTEFACTS",
    "FIGURES_DIRNAME",
    "FigurePaths",
    "list_figures",
    "normalize_figure_id",
    "read_meta",
    "relative_paths",
    "summary",
    "write_figure",
    "write_meta",
]
