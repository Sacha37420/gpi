"""
OCR Albert — `/v1/ocr`, avec extraction structurée en un seul appel.

`mistral_pdf_process.py` procède en deux temps : OCR du PDF, puis appel de
complétion sur le texte obtenu. Albert sait faire les deux d'un coup, via
`document_annotation_format` (un schéma JSON) et `document_annotation_prompt`
(la consigne) : le modèle lit le document et rend directement l'objet
structuré, avec le markdown des pages dans la même réponse.

**Les deux chemins restent utiles, et le choix n'est pas qu'une affaire de
nombre d'appels.**

- `ocr_with_annotation()` — un appel, une facture, et le modèle voit la
  *mise en page* : un tableau reste un tableau, une valeur reste accolée à son
  libellé. C'est décisif sur des fiches et des tableaux d'audit, là où la
  linéarisation en markdown éloigne une valeur de son en-tête de colonne.
- `ocr_text()` puis `completions.chat_json()` — deux appels, mais on maîtrise
  ce qui est soumis : on peut borner la source à la fenêtre du modèle
  (`catalog.context_budget`), découper un document de 200 pages, ou n'en
  traiter que certaines pages. On garde aussi la main sur le schéma, la
  température et la reprise.

Dans les deux cas, le markdown des pages est conservé : **c'est la source
contre laquelle `grounding` vérifie les valeurs**. Sans lui, l'extraction
n'est pas vérifiable, et une extraction non vérifiable ne doit pas alimenter
la base.
"""

import base64
import json

from .catalog import resolve_model
from .client import AlbertUsage
from .errors import AlbertInvalidJson, AlbertPayloadTooLarge, AlbertSchemaViolation
from .json_guard import validate

#: Même plafond que `mistral_pdf_process.MAX_FILE_SIZE`, pour que les deux
#: chemins refusent les mêmes fichiers. Albert répond 413 au-delà de sa propre
#: limite, qu'il ne publie pas : la nôtre est la plus basse des deux.
MAX_SOURCE_BYTES = 20 * 1024 * 1024

#: L'OCR d'un document de plusieurs dizaines de pages dépasse largement le
#: délai d'une complétion courte.
OCR_TIMEOUT = 300


def _data_uri(content, *, mime):
    return f"data:{mime};base64,{base64.b64encode(content).decode('ascii')}"


def _document(content, *, filename, mime):
    if len(content) > MAX_SOURCE_BYTES:
        raise AlbertPayloadTooLarge(
            f"Document de {len(content) // (1024 * 1024)} Mo, plafond local "
            f"{MAX_SOURCE_BYTES // (1024 * 1024)} Mo."
        )
    if mime.startswith("image/"):
        return {"type": "image_url", "image_url": {"url": _data_uri(content, mime=mime)}}
    return {
        "type": "document_url",
        "document_name": filename,
        "document_url": _data_uri(content, mime=mime),
    }


def ocr_text(
    client,
    content,
    *,
    filename="document.pdf",
    mime="application/pdf",
    model=None,
    pages=None,
    table_format="html",
    extract_header=False,
    extract_footer=False,
):
    """OCRise un document. Rend `(texte_markdown, pages, usage)`.

    `table_format="html"` et non `"markdown"` : un tableau markdown aux
    cellules fusionnées perd la correspondance ligne/colonne, et les fiches de
    diagnostic en sont pleines. En HTML, `colspan` et `rowspan` survivent, et
    le modèle d'extraction y lit encore quelle valeur appartient à quelle
    ligne. C'est le format à garder tant qu'on extrait des tableaux.

    `pages` est **indexé à partir de 0** chez Albert — une erreur d'un rang y
    décale tout le document.
    """
    corps = {
        "model": resolve_model(client, "ocr", name=model),
        "document": _document(content, filename=filename, mime=mime),
        "table_format": table_format,
        "extract_header": extract_header,
        "extract_footer": extract_footer,
        "include_image_base64": False,
    }
    if pages is not None:
        corps["pages"] = list(pages)

    payload = client.post_json("/v1/ocr", corps, label="ocr", timeout=OCR_TIMEOUT)
    pages_lues = (payload or {}).get("pages") or []
    texte = _assemble(pages_lues)
    return texte, pages_lues, AlbertUsage.from_response(payload)


def ocr_with_annotation(
    client,
    content,
    *,
    schema,
    schema_name,
    prompt,
    filename="document.pdf",
    mime="application/pdf",
    model=None,
    pages=None,
    table_format="html",
    strict=True,
):
    """OCR **et** extraction structurée en un appel.

    Rend `(donnees, texte_markdown, pages, usage)`. Le texte est rendu avec
    les données précisément pour que l'appelant puisse passer les deux à
    `grounding.filter_values` : l'extraction d'Albert n'est pas plus digne de
    confiance parce qu'elle vient du même appel que l'OCR.

    Le schéma est revalidé localement, comme dans `completions.chat_json` et
    pour la même raison. En revanche **il n'y a pas de reprise possible ici** :
    une seconde tentative réOCRiserait le document et en doublerait le coût à
    la page. Un schéma violé remonte donc tel quel ; c'est un cas où il faut
    basculer sur le chemin en deux appels, qui sait, lui, se reprendre.
    """
    corps = {
        "model": resolve_model(client, "ocr", name=model),
        "document": _document(content, filename=filename, mime=mime),
        "table_format": table_format,
        "include_image_base64": False,
        "document_annotation_format": {
            "type": "json_schema",
            "json_schema": {"name": schema_name, "schema": schema, "strict": bool(strict)},
        },
        "document_annotation_prompt": prompt,
    }
    if pages is not None:
        corps["pages"] = list(pages)

    payload = client.post_json("/v1/ocr", corps, label="ocr_annotation", timeout=OCR_TIMEOUT)
    pages_lues = (payload or {}).get("pages") or []
    texte = _assemble(pages_lues)

    brut = (payload or {}).get("document_annotation")
    if not brut:
        raise AlbertInvalidJson(
            "Albert a OCRisé le document sans rendre `document_annotation` : "
            "le modèle d'OCR servi ne gère peut-être pas l'extraction structurée. "
            "Basculer sur ocr_text() puis completions.chat_json()."
        )
    try:
        donnees = json.loads(brut) if isinstance(brut, str) else brut
    except ValueError as exc:
        raise AlbertInvalidJson(
            "`document_annotation` n'est pas un JSON analysable.",
            detail=f"{exc} | début : {str(brut)[:200]}",
        ) from exc

    violations = validate(donnees, schema)
    if violations:
        raise AlbertSchemaViolation(
            "L'annotation rendue par l'OCR est hors du schéma demandé.",
            violations=violations,
        )

    return donnees, texte, pages_lues, AlbertUsage.from_response(payload)


def _assemble(pages):
    """Markdown du document, pages séparées et numérotées.

    Le numéro de page n'est pas décoratif : c'est lui qui permet de dire à
    l'utilisateur *où* une valeur a été lue, et donc de l'y renvoyer. Les
    pages sont triées sur leur `index` — Albert ne promet pas de les rendre
    dans l'ordre, et un document reconstitué à l'envers fausserait toute
    citation.
    """
    morceaux = []
    for page in sorted(pages, key=lambda p: p.get("index") or 0):
        contenu = (page.get("markdown") or "").strip()
        tableaux = [
            (t.get("content") or "").strip()
            for t in page.get("tables") or []
            if (t.get("content") or "").strip()
        ]
        if not contenu and not tableaux:
            continue
        # Les tableaux sont rendus à part par Albert ; les recoller évite
        # qu'une valeur présente dans un tableau soit jugée « absente du
        # document » par le contrôle d'ancrage.
        corps = "\n\n".join([contenu] + tableaux) if tableaux else contenu
        morceaux.append(f"--- page {(page.get('index') or 0) + 1} ---\n{corps}")
    return "\n\n".join(morceaux)


def pages_processed(payload):
    """Nombre de pages facturées, tel qu'Albert le rapporte (`usage_info`)."""
    info = (payload or {}).get("usage_info") or {}
    return info.get("pages_processed")
