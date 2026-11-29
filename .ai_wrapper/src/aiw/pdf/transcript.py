"""Ce qu'une transcription devient sur le disque, et comment elle se relit.

Module purement descriptif : il compose des noms, du texte et un manifeste, mais
**n'ouvre aucun fichier et ne construit aucun chemin**. Les chemins naissent tous
du `resolve()` du gardien, dans le controleur -- c'est l'invariant du depot, et
le respecter ici veut dire ne manipuler que des noms relatifs.

Le manifeste est le pivot du cache : il porte de quoi decider si une lecture peut
se servir dans le temporaire au lieu de repayer une transcription, et de quoi
dire a l'utilisateur ce que cette transcription vaut.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .mistral import OcrResult

MANIFEST_NAME = "manifest.json"
DOCUMENT_NAME = "document.md"
RESPONSE_NAME = "reponse.json"
REQUEST_NAME = "requete.json"
PAGES_DIR = "pages"


def page_filename(index: int) -> str:
    """Nom relatif du fichier d'une page. Numerote sur quatre chiffres pour trier."""
    return f"{PAGES_DIR}/{index:04d}.md"


def assemble(result: OcrResult) -> str:
    """Le document entier, pages separees par un marqueur repérable.

    Le marqueur est un commentaire HTML : invisible une fois le markdown rendu,
    lisible dans la source, et il survit a un copier-coller. C'est ce qui permet
    de retrouver de quelle page vient un passage -- sans quoi une citation tiree
    d'une transcription de deux cents pages n'est plus verifiable.
    """
    morceaux: list[str] = []
    for page in result.pages:
        morceaux.append(f"<!-- page {page.index} -->")
        if page.header:
            morceaux.append(f"<!-- en-tete : {page.header} -->")
        morceaux.append(page.markdown.strip())
        if page.footer:
            morceaux.append(f"<!-- pied de page : {page.footer} -->")
    return "\n\n".join(morceaux).strip() + "\n"


def build_manifest(
    result: OcrResult,
    *,
    run_id: str,
    source_path: str,
    source_bytes: int,
    source_digest: str | None,
    endpoint: str,
    requested_model: str,
    requested_pages: list[int] | None,
    confidence_granularity: str | None,
) -> dict[str, Any]:
    """Tout ce qu'il faut pour relire, juger et retrouver cette transcription.

    `source_digest` sert au cache : si le PDF a change depuis, la transcription
    qui vit ici ne le decrit plus, et le dire vaut mieux que de rendre l'ancienne.
    """
    return {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": {
            "path": source_path,
            "bytes": source_bytes,
            "digest": source_digest,
        },
        "service": {
            "endpoint": endpoint,
            "requested_model": requested_model,
            "model": result.model,
            "requested_pages": requested_pages,
            "confidence_scores_granularity": confidence_granularity,
            "elapsed_ms": result.elapsed_ms,
        },
        "usage": dict(result.usage),
        "totals": {
            "pages": len(result.pages),
            "chars": result.total_chars,
            "images": sum(p.images for p in result.pages),
            "tables": sum(p.tables for p in result.pages),
        },
        "confidence": result.confidence_summary(),
        "pages": [
            {**page.to_dict(), "file": page_filename(page.index)} for page in result.pages
        ],
        "warnings": list(result.warnings),
    }


def plan_read(
    manifest: dict[str, Any],
    *,
    page_start: int = 0,
    page_limit: int = 0,
    max_chars: int = 8_000,
) -> tuple[list[dict[str, Any]], int | None, list[str]]:
    """Quelles pages rendre pour tenir dans un budget, et ou reprendre ensuite.

    Le budget est en caracteres et non en pages : une page de tableau et une page
    de titre ne pesent pas la meme chose, et c'est la reponse rendue a l'agent
    qu'il s'agit de borner, pas un nombre de pages.

    Au moins une page est toujours rendue, meme si elle depasse a elle seule le
    budget -- rendre zero page en disant « trop long » ferait tourner l'agent en
    rond.
    """
    toutes = list(manifest.get("pages") or [])
    if not toutes:
        return [], None, ["Le manifeste ne porte aucune page."]

    debut = max(0, int(page_start))
    # La position dans la liste, et non la valeur de l'index : les deux
    # coincident presque toujours, mais une transcription partielle
    # (`pages=[3, 7]`) les separe, et c'est justement la que se glisserait un
    # decalage d'une page.
    depart = next(
        (i for i, p in enumerate(toutes) if int(p.get("index", 0)) >= debut), None
    )
    if depart is None:
        dernier = int(toutes[-1].get("index", 0))
        return [], None, [
            f"Aucune page a partir de l'index {debut} : le document s'arrete a {dernier}."
        ]

    restantes = toutes[depart:]
    if page_limit > 0:
        restantes = restantes[:page_limit]

    retenues: list[dict[str, Any]] = []
    total = 0
    avertissements: list[str] = []
    for page in restantes:
        chars = int(page.get("chars", 0))
        if retenues and total + chars > max_chars:
            break
        retenues.append(page)
        total += chars

    suivante: int | None = None
    position_apres = depart + len(retenues)
    if position_apres < len(toutes):
        suivante = int(toutes[position_apres].get("index", 0))

    if suivante is not None:
        avertissements.append(
            f"{len(retenues)} page(s) rendues sur {len(toutes)}. Rappelle pdf_read avec "
            f"page_start={suivante} pour la suite : la transcription est en cache, "
            "aucune requete ne repartira."
        )
    return retenues, suivante, avertissements


def confidence_note(manifest: dict[str, Any], seuil: float = 0.85) -> list[str]:
    """Ce qu'il faut dire de la fiabilite, quand il y a quelque chose a en dire.

    Un score moyen eleve ne dit rien d'une page precise : c'est le **minimum** qui
    signale la page ou la transcription a decroche. Une moyenne de 0,97 avec un
    minimum de 0,41 decrit un document dont une page est a relire, et une moyenne
    seule ne le montrerait pas.
    """
    confiance = manifest.get("confidence") or {}
    notes: list[str] = []

    sans = int(confiance.get("pages_sans_score") or 0)
    if sans and not confiance.get("moyenne"):
        notes.append(
            "Aucun score de confiance n'accompagne cette transcription : elle est "
            "lisible, mais rien ne dit ce qu'elle vaut. Ne la presente pas comme "
            "verifiee, et propose a l'utilisateur de comparer au document."
        )
        return notes
    if sans:
        notes.append(f"{sans} page(s) sans score de confiance.")

    minimum = confiance.get("minimum")
    if isinstance(minimum, (int, float)) and minimum < seuil:
        faibles = confiance.get("pages_les_moins_sures") or []
        detail = ", ".join(
            f"page {p['index']} ({p['confidence_average']:.2f})"
            for p in faibles[:3]
            if p.get("confidence_average") is not None
        )
        notes.append(
            f"Confiance minimale {minimum:.2f}, sous le seuil de {seuil:.2f}"
            + (f" -- les moins sures : {detail}." if detail else ".")
            + " Cite ces pages comme incertaines plutot que de les reprendre telles "
            "quelles : un OCR qui decroche produit du texte fluide et faux."
        )
    return notes


__all__ = [
    "DOCUMENT_NAME",
    "MANIFEST_NAME",
    "PAGES_DIR",
    "REQUEST_NAME",
    "RESPONSE_NAME",
    "assemble",
    "build_manifest",
    "confidence_note",
    "page_filename",
    "plan_read",
]
