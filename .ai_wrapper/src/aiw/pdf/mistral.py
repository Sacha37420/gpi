"""Appel du service d'OCR de Mistral : une requete, un refus lisible, aucune reprise.

Ce module ne connait ni le `Runtime`, ni le portail de validation, ni MCP. Il
recoit des octets deja lus par le controleur, une clef deja resolue, et rend une
structure. C'est ce qui rend verifiable en revue qu'aucun document ne part sans
etre passe par la fenetre : le paquet n'a pas de quoi en ouvrir une.

**La forme de la requete et de la reponse n'est pas reconstituee de memoire.**
Elle a ete relevee sur les modeles du SDK officiel `mistralai/client-python`,
qui sont generes depuis la specification OpenAPI du service :
`docs/models/ocrrequest.md`, `documenturlchunk.md`, `ocrresponse.md`,
`ocrpageobject.md`, `ocrusageinfo.md`, `ocrpageconfidencescores.md`. Un seul
element n'en vient pas et reste une convention : le **chemin** `/v1/ocr`. S'il
etait faux, le service repondrait 404 des le premier appel -- une panne bruyante,
donc acceptable.

La lecture reste defensive malgre cela. Un service qui ajoute un champ ne doit
pas casser la passerelle, et un service qui en retire un doit le faire savoir
dans les avertissements plutot que de rendre une transcription silencieusement
amputee.
"""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..errors import OcrServiceError

#: Ce que la passerelle annonce d'elle-meme au service.
USER_AGENT = "aiw-pdf/0.1 (passerelle MCP sous controle humain)"

#: Chemin de l'operation OCR, relatif a `pdf.api_base`.
OCR_PATH = "/v1/ocr"

#: Longueur de l'extrait du corps d'erreur recopie dans un message. Assez pour
#: reconnaitre ce que dit le service, trop peu pour noyer le contexte de l'agent.
_ERROR_BODY_CHARS = 500

_HINT = (
    "pdf_status donne l'etat du module, la presence de la clef et le service vise. "
    "Une erreur du service est rendue telle quelle : ne la contourne pas par une "
    "nouvelle tentative."
)

#: Reponse du transport : le corps brut. Toute erreur HTTP est levee.
Transport = Callable[[str, dict[str, str], bytes, int], bytes]


@dataclass(frozen=True)
class OcrOptions:
    """Ce qu'on demande au service, tel que la configuration le fixe."""

    model: str = "mistral-ocr-latest"
    pages: list[int] | None = None
    include_image_base64: bool = False
    extract_header: bool = True
    extract_footer: bool = True
    confidence_scores_granularity: str | None = "page"


@dataclass
class OcrPage:
    """Une page transcrite, et ce qui permet de juger sa transcription."""

    index: int
    markdown: str
    images: int = 0
    tables: int = 0
    hyperlinks: int = 0
    header: str = ""
    footer: str = ""
    dimensions: dict[str, Any] = field(default_factory=dict)
    #: `None` quand le service n'a pas rendu de score -- ce qui n'est pas la meme
    #: chose qu'un score nul, et se dit autrement.
    confidence_average: float | None = None
    confidence_minimum: float | None = None

    @property
    def chars(self) -> int:
        return len(self.markdown)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "chars": self.chars,
            "images": self.images,
            "tables": self.tables,
            "hyperlinks": self.hyperlinks,
            "header": self.header,
            "footer": self.footer,
            "confidence_average": self.confidence_average,
            "confidence_minimum": self.confidence_minimum,
        }


@dataclass
class OcrResult:
    """Ce que le service a rendu, plus ce qu'il a fallu constater pour le lire."""

    pages: list[OcrPage]
    model: str
    usage: dict[str, Any]
    elapsed_ms: int
    raw: dict[str, Any]
    warnings: list[str] = field(default_factory=list)

    @property
    def total_chars(self) -> int:
        return sum(page.chars for page in self.pages)

    def confidence_summary(self) -> dict[str, Any]:
        """Les deux nombres a citer avec toute transcription, ou leur absence.

        `pages_sans_score` n'est pas un detail : si le service n'a rien rendu, la
        transcription reste utilisable mais **rien ne dit ce qu'elle vaut**, et
        c'est ce que l'appelant doit rapporter plutot qu'un silence.
        """
        moyennes = [p.confidence_average for p in self.pages if p.confidence_average is not None]
        minima = [p.confidence_minimum for p in self.pages if p.confidence_minimum is not None]
        return {
            "pages_notees": len(moyennes),
            "pages_sans_score": len(self.pages) - len(moyennes),
            "moyenne": round(sum(moyennes) / len(moyennes), 4) if moyennes else None,
            "minimum": round(min(minima), 4) if minima else None,
            "pages_les_moins_sures": [
                {"index": p.index, "confidence_average": p.confidence_average}
                for p in sorted(
                    (p for p in self.pages if p.confidence_average is not None),
                    key=lambda p: p.confidence_average or 0.0,
                )[:5]
            ],
        }


def endpoint(api_base: str) -> str:
    """URL complete de l'operation OCR."""
    return api_base.rstrip("/") + OCR_PATH


def data_uri(content: bytes) -> str:
    """Document encode pour voyager dans le corps JSON de la requete.

    Le service accepte une URL dans `document_url` ; une URL de donnees en est
    une, et c'est la seule qui n'exige pas que le document soit d'abord
    televerse quelque part. L'encodage gonfle le document d'environ un tiers,
    d'ou le plafond `pdf.max_source_bytes` applique en amont par le controleur.
    """
    return "data:application/pdf;base64," + base64.b64encode(content).decode("ascii")


def build_payload(content: bytes, filename: str, options: OcrOptions) -> dict[str, Any]:
    """Corps de la requete, sans la clef -- elle voyage dans l'en-tete.

    Separe de l'envoi pour etre verifiable : un test peut controler ce qui part
    sans qu'aucune requete ne parte.
    """
    payload: dict[str, Any] = {
        "model": options.model,
        "document": {
            "type": "document_url",
            "document_url": data_uri(content),
            "document_name": filename,
        },
        "include_image_base64": options.include_image_base64,
        "extract_header": options.extract_header,
        "extract_footer": options.extract_footer,
    }
    if options.confidence_scores_granularity:
        payload["confidence_scores_granularity"] = options.confidence_scores_granularity
    if options.pages is not None:
        # Les index de page du service commencent a 0 : c'est ecrit dans son
        # modele, et c'est le genre de decalage qui rend une transcription
        # plausible et fausse d'une page.
        payload["pages"] = list(options.pages)
    return payload


def transcribe(
    content: bytes,
    filename: str,
    *,
    api_key: str,
    api_base: str,
    options: OcrOptions,
    timeout_seconds: int = 300,
    max_response_bytes: int = 100 * 1024 * 1024,
    transport: Transport | None = None,
) -> OcrResult:
    """Envoie le document et rend sa transcription, ou leve `OcrServiceError`.

    `transport` existe pour les tests : la construction de la requete, la lecture
    de la reponse et les refus doivent se verifier sans reseau et sans clef.
    """
    url = endpoint(api_base)
    corps = json.dumps(build_payload(content, filename, options)).encode("utf-8")
    entetes = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }

    depart = time.monotonic()
    brut = (transport or _urllib_post)(url, entetes, corps, timeout_seconds)
    ecoule = int((time.monotonic() - depart) * 1000)

    if len(brut) > max_response_bytes:
        raise OcrServiceError(
            f"Reponse au-dela de {max_response_bytes} octets (pdf.max_response_bytes). "
            "Elle est refusee plutot que tronquee : une transcription coupee au milieu "
            "ne se distingue pas d'une transcription complete.",
            hint=_HINT,
        )

    try:
        charge = json.loads(brut.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OcrServiceError(
            f"Reponse illisible comme JSON : {exc}. Debut recu : "
            f"{brut[:_ERROR_BODY_CHARS].decode('utf-8', 'replace')!r}",
            hint=_HINT,
        ) from exc

    pages, modele, usage, avertissements = parse_response(charge, options)
    return OcrResult(
        pages=pages,
        model=modele,
        usage=usage,
        elapsed_ms=ecoule,
        raw=charge,
        warnings=avertissements,
    )


def parse_response(
    charge: Any, options: OcrOptions | None = None
) -> tuple[list[OcrPage], str, dict[str, Any], list[str]]:
    """Lit la reponse du service sans jamais completer ce qui manque.

    Un champ absent devient un avertissement, pas une valeur par defaut
    silencieuse : une page vide qui se presenterait comme une page transcrite
    est exactement ce qu'on ne doit pas pouvoir produire ici.
    """
    avertissements: list[str] = []

    if not isinstance(charge, dict):
        raise OcrServiceError(
            f"Reponse inattendue : un objet JSON etait attendu, {type(charge).__name__} "
            "recu.",
            hint=_HINT,
        )
    brut_pages = charge.get("pages")
    if not isinstance(brut_pages, list):
        raise OcrServiceError(
            "Reponse sans liste 'pages' : la transcription ne peut pas etre lue. "
            f"Cles recues : {', '.join(sorted(map(str, charge))) or '(aucune)'}.",
            hint=_HINT,
        )
    if not brut_pages:
        raise OcrServiceError(
            "Le service a rendu zero page. Le document est peut-etre vide, protege "
            "par mot de passe, ou la selection de pages ne designe rien.",
            hint=_HINT,
        )

    pages: list[OcrPage] = []
    sans_texte: list[int] = []
    for position, brut in enumerate(brut_pages):
        if not isinstance(brut, dict):
            avertissements.append(
                f"Page en position {position} illisible ({type(brut).__name__}) : ignoree."
            )
            continue
        page = _lire_page(brut, position)
        if not page.markdown.strip():
            sans_texte.append(page.index)
        pages.append(page)

    if not pages:
        raise OcrServiceError(
            "Aucune page exploitable dans la reponse du service.", hint=_HINT
        )
    if sans_texte:
        avertissements.append(
            f"{len(sans_texte)} page(s) sans aucun texte : {_extrait_index(sans_texte)}. "
            "Une page blanche, une illustration pleine page ou un scan illisible "
            "donnent le meme resultat -- va voir le document avant de conclure."
        )

    usage = charge.get("usage_info") or charge.get("usage") or {}
    if not isinstance(usage, dict):
        usage = {}
    traitees = usage.get("pages_processed")
    if isinstance(traitees, int) and traitees != len(pages):
        avertissements.append(
            f"Le service annonce {traitees} page(s) traitee(s) mais en a rendu "
            f"{len(pages)}. La transcription est peut-etre incomplete."
        )

    if options is not None and options.confidence_scores_granularity:
        notees = sum(1 for p in pages if p.confidence_average is not None)
        if notees == 0:
            avertissements.append(
                "Des scores de confiance ont ete demandes "
                f"(granularite '{options.confidence_scores_granularity}') mais le "
                "service n'en a rendu aucun. La transcription reste lisible, mais "
                "rien ne dit ce qu'elle vaut : ne la presente pas comme verifiee."
            )

    modele = str(charge.get("model") or "")
    if not modele:
        avertissements.append(
            "Le service n'a pas dit quel modele a fait la transcription : elle ne "
            "sera pas reproductible a l'identique."
        )
    return pages, modele, usage, avertissements


def _lire_page(brut: dict[str, Any], position: int) -> OcrPage:
    """Une page de la reponse, chaque champ pris tel qu'il est ou constate absent."""
    index = brut.get("index")
    scores = brut.get("confidence_scores")
    scores = scores if isinstance(scores, dict) else {}
    return OcrPage(
        index=index if isinstance(index, int) else position,
        markdown=str(brut.get("markdown") or ""),
        images=_compte(brut.get("images")),
        tables=_compte(brut.get("tables")),
        hyperlinks=_compte(brut.get("hyperlinks")),
        header=str(brut.get("header") or ""),
        footer=str(brut.get("footer") or ""),
        dimensions=brut.get("dimensions") if isinstance(brut.get("dimensions"), dict) else {},
        confidence_average=_flottant(scores.get("average_page_confidence_score")),
        confidence_minimum=_flottant(scores.get("minimum_page_confidence_score")),
    )


def _compte(valeur: Any) -> int:
    return len(valeur) if isinstance(valeur, list) else 0


def _flottant(valeur: Any) -> float | None:
    """Un score, ou `None`. Jamais 0.0 par defaut : ce serait un score execrable."""
    if isinstance(valeur, (int, float)) and not isinstance(valeur, bool):
        return float(valeur)
    return None


def _extrait_index(index: list[int], limite: int = 10) -> str:
    tete = ", ".join(str(i) for i in index[:limite])
    return tete + (f" (et {len(index) - limite} autres)" if len(index) > limite else "")


def _urllib_post(url: str, headers: dict[str, str], body: bytes, timeout: int) -> bytes:
    """POST JSON, sans reprise, avec un message par code de refus courant.

    Les en-tetes ne sont jamais recopies dans un message d'erreur : l'un d'eux
    porte la clef.
    """
    requete = urllib.request.Request(url, data=body, method="POST")  # noqa: S310 - https verifie
    for nom, valeur in headers.items():
        requete.add_header(nom, valeur)

    try:
        with urllib.request.urlopen(requete, timeout=timeout) as reponse:  # noqa: S310
            return bytes(reponse.read())
    except urllib.error.HTTPError as exc:
        raise OcrServiceError(_message_http(exc, url), hint=_HINT) from exc
    except urllib.error.URLError as exc:
        raise OcrServiceError(
            f"Service injoignable ({url}) : {getattr(exc, 'reason', exc)}. Ce peut etre "
            f"un delai depasse ({timeout} s), un reseau coupe, ou un proxy qui refuse.",
            hint=_HINT,
        ) from exc
    except TimeoutError as exc:
        raise OcrServiceError(
            f"Delai depasse ({timeout} s) sur {url}. Un document de plusieurs centaines "
            "de pages peut demander davantage : `pdf.timeout_seconds` le regle. Le "
            "document a bien ete envoye -- il a pu etre facture.",
            hint=_HINT,
        ) from exc


def _message_http(exc: urllib.error.HTTPError, url: str) -> str:
    """Ce que dit un code de refus, en termes actionnables."""
    detail = ""
    try:
        detail = exc.read(_ERROR_BODY_CHARS).decode("utf-8", "replace").strip()
    except Exception:  # noqa: BLE001 - un corps illisible ne doit pas masquer le code
        detail = ""

    explications = {
        401: (
            "La clef d'API a ete refusee. Demande a l'utilisateur de la reenregistrer "
            "avec `aiw set-mistral-key` ou de verifier MISTRAL_API_KEY. Tu ne peux ni "
            "la lire, ni la corriger toi-meme."
        ),
        403: "La clef est valide mais n'a pas acces a l'OCR sur ce compte.",
        404: (
            f"Le service ne connait pas {url}. Verifie `pdf.api_base` dans "
            "~/.aiw/config.json : le chemin de l'operation OCR a pu changer."
        ),
        413: (
            "Le document est trop gros pour le service. Reduis-le, ou transcris une "
            "partie des pages avec le parametre `pages`."
        ),
        422: (
            "Le service a refuse la forme de la requete. C'est un ecart entre la "
            "passerelle et l'API : signale-le a l'utilisateur plutot que de reessayer."
        ),
        429: (
            "Quota ou cadence depasse. N'insiste pas : chaque tentative compte, et "
            "l'utilisateur decidera quand reprendre."
        ),
    }
    base = f"Le service a repondu {exc.code} {exc.reason} sur {url}."
    conseil = explications.get(exc.code, "")
    corps = f" Debut de sa reponse : {detail!r}" if detail else ""
    return " ".join(part for part in (base, conseil) if part) + corps


__all__ = [
    "OCR_PATH",
    "USER_AGENT",
    "OcrOptions",
    "OcrPage",
    "OcrResult",
    "Transport",
    "build_payload",
    "data_uri",
    "endpoint",
    "parse_response",
    "transcribe",
]
