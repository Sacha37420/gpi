"""
Découper un document qui parle de plusieurs bâtiments, un enregistrement par part.

**Le problème.** L'extraction documentaire supposait jusqu'ici un document =
un bâtiment. Or un rapport d'audit de parc, un lot de DPE ou un diagnostic
multi-sites parle de dix, cinquante, deux cents bâtiments. Soumis tel quel,
tout se mélangeait : les valeurs des pages 1 à 40 arrivaient dans un seul
dictionnaire, et la résolution de bâtiment en rattachait l'ensemble à **un**
bâtiment. Le résultat n'était pas vide, il était faux — et rien ne le disait.

**Le principe retenu.** On découpe le **texte OCRisé**, pas le fichier PDF.
Trois raisons, dans l'ordre de leur poids :

1. L'OCR est facturé à la page. Découper le PDF puis réOCRiser chaque part
   paierait deux fois les mêmes pages.
2. Les citations qui justifient chaque valeur (cf. `extraction`) doivent
   rester vérifiables **contre le document que l'utilisateur peut ouvrir**.
   Un numéro de page du document d'origine le permet ; un numéro de page dans
   un fragment découpé ne veut plus rien dire.
3. Aucune bibliothèque PDF n'est déclarée dans `backend/requirements.txt`.
   Produire de vrais fichiers par enregistrement en exigerait une — c'est
   faisable (`/v1/ocr` accepte d'ailleurs un paramètre `pages`), mais c'est
   une décision de dépendance, pas un détail d'implémentation.

Une « part » est donc un sous-document autonome : une plage de pages du
document d'origine, son texte, et ce qui l'identifie. Chaque part traverse
ensuite la chaîne d'extraction et de résolution **indépendamment**, comme si
elle avait été déposée seule.

**Deux chemins, et le second ne s'applique que s'il se vérifie.**

- `split_by_identifiers` — déterministe et gratuit. Cherche un libellé
  d'identifiant suivi de sa valeur, page par page ; des pages consécutives
  portant le même identifiant forment une part. C'est le cas fréquent des
  lots « une fiche par bâtiment ».
- `split_by_segmentation` — un appel de modèle sur une **vue condensée** du
  document (le début de chaque page), qui rend des plages de pages. Employé
  seulement quand le premier ne trouve rien.

**Un découpage non vérifié n'est jamais appliqué.** C'est la règle qui tient
tout le module : attribuer les valeurs d'un bâtiment à un autre est plus
grave que de ne pas découper. En cas de doute, on rend le document entier en
une part et on le signale ; l'utilisateur voit alors un résultat incomplet,
ce qui se remarque, au lieu d'un résultat faux, qui ne se remarque pas.
"""

import logging
import re

from ..albert import grounding
from ..albert.completions import build_messages, chat_json
from ..Utils.identifiants import L_identifiants, identifiants_correspondance_osfi

logger = logging.getLogger("pyabcd.albert")

#: Marqueur de page posé par `albert.ocr._assemble` — et par
#: `documents.bureautique`, qui convertit classeurs et documents Word dans la
#: même forme. L'intitulé entre parenthèses est optionnel : il nomme la
#: feuille ou la section d'où vient la page, parce qu'une citation doit
#: renvoyer à quelque chose que l'utilisateur peut rouvrir, et que « page 3 »
#: d'un classeur de douze feuilles ne renvoie à rien. Le numéro reste le
#: premier groupe, et un marqueur d'OCR sans intitulé continue de matcher.
PAGE_MARKER = re.compile(r"^--- page (\d+)(?: \([^)\n]*\))? ---$", re.MULTILINE)

#: Nombre de parts au-delà duquel on refuse le découpage. Un document qui
#: produirait plus de parts que cela est plus probablement mal segmenté qu'il
#: n'est réellement un lot de 300 bâtiments ; et 300 extractions lancées sur un
#: faux découpage, c'est 300 fois le coût pour rien.
MAX_PARTS = 200

#: Caractères de début de page retenus pour la vue condensée. Assez pour
#: qu'un en-tête et un nom d'établissement y figurent, pas assez pour que le
#: document entier y repasse.
APERCU_PAR_PAGE = 400

#: Longueur minimale d'une citation de segmentation. En dessous, elle se
#: retrouverait n'importe où dans le document et ne prouverait rien.
CITATION_MIN = 12

#: Libellés sous lesquels un identifiant de bâtiment se présente. Les trois
#: premiers viennent de `Utils/identifiants.L_identifiants`, les suivants de
#: la correspondance OSFI du même module, le reste est la liste — volontairement
#: courte — des variantes rencontrées sur des documents réels. Élargir cette
#: liste rend le découpage plus sensible et plus faux : un libellé trop vague
#: ferait démarrer une part à chaque page qui le contient.
LABELS = (
    list(L_identifiants)
    + list(identifiants_correspondance_osfi.values())
    + [
        "Code site",
        "Code batiment",
        "Identifiant site",
        "Identifiant batiment",
        "Reference site",
        "Reference batiment",
        "Section cadastrale",
    ]
)

#: La valeur s'arrête au premier `<` : dans un tableau, elle est suivie de la
#: balise de fermeture de sa cellule, qui n'en fait pas partie.
_VALEUR = r"[^\s:;|<]{1,40}"

#: Séparateur entre un libellé et sa valeur. Deux formes, et la seconde n'est
#: pas un raffinement : les tableaux sont rendus en HTML **des deux côtés** —
#: par l'OCR d'Albert (`table_format="html"`) comme par la conversion des
#: classeurs — et un identifiant inscrit dans la cellule voisine de son
#: libellé était jusqu'ici invisible au découpage. Une frontière de cellule
#: est un séparateur plus explicite qu'un deux-points, pas moins : elle ne
#: peut pas être une coïncidence de ponctuation.
_SEPARATEUR = r"\s*(?:[:=]|</t[dh]>\s*<t[dh][^>]*>)\s*"


def _motif(label):
    """Motif d'un libellé suivi de sa valeur, séparateur explicite exigé.

    Le séparateur est obligatoire, et c'est délibéré : dans un texte OCRisé,
    « Id Site » suivi d'un simple espace puis d'un mot attrape la moitié d'une
    phrase. Exiger le deux-points — ou une frontière de cellule — réduit le
    rappel et supprime les faux départs de part ; dans ce sens-là, c'est le
    bon compromis.
    """
    mots = [re.escape(m) for m in grounding.normalize(label).split()]
    return re.compile(r"\b" + r"[\s_\-]*".join(mots) + _SEPARATEUR + r"(" + _VALEUR + r")")


_MOTIFS = [(label, _motif(label)) for label in LABELS]


def parse_pages(texte):
    """Découpe le texte assemblé par `albert.ocr` en pages numérotées.

    Rend une liste de `{"numero", "texte"}`. Un texte sans marqueur rend une
    page unique numérotée 1 : le module reste utilisable sur une source qui ne
    vient pas de notre OCR (un transcript, un collage).
    """
    texte = texte or ""
    bornes = list(PAGE_MARKER.finditer(texte))
    if not bornes:
        return [{"numero": 1, "texte": texte.strip()}] if texte.strip() else []

    pages = []
    for i, borne in enumerate(bornes):
        debut = borne.end()
        fin = bornes[i + 1].start() if i + 1 < len(bornes) else len(texte)
        pages.append({"numero": int(borne.group(1)), "texte": texte[debut:fin].strip()})
    return pages


def identifiers_on_page(texte_page):
    """Identifiants lus sur une page, sous forme `{libellé normalisé: valeur}`.

    Les valeurs sont **normalisées** (minuscules, sans accents) : elles ne
    servent qu'à comparer deux pages entre elles, jamais à être écrites. La
    valeur à enregistrer, c'est l'extraction qui la produit, avec sa citation.
    """
    normalise = grounding.normalize(texte_page)
    trouves = {}
    for label, motif in _MOTIFS:
        m = motif.search(normalise)
        if m:
            valeur = m.group(1).strip(" .,;")
            if valeur:
                trouves.setdefault(grounding.normalize(label), valeur)
    return trouves


def split_by_identifiers(pages):
    """Parts formées par des pages consécutives portant le même identifiant.

    Rend `None` quand le découpage n'a pas lieu d'être : aucune page ne porte
    d'identifiant, ou toutes portent le même (le document parle bien d'un seul
    bâtiment). Rendre `None` plutôt qu'une part unique permet à l'appelant de
    distinguer « rien à découper » de « découpé en une part ».
    """
    porteuses = [(p, identifiers_on_page(p["texte"])) for p in pages]
    if not any(ids for _, ids in porteuses):
        return None

    parts = []
    for page, ids in porteuses:
        signature = tuple(sorted(ids.items()))
        if parts and (signature == parts[-1]["_signature"] or not ids):
            # Une page sans identifiant est rattachée à la part en cours : dans
            # une fiche de plusieurs pages, l'identifiant n'est imprimé qu'une
            # fois, sur la première.
            parts[-1]["pages"].append(page)
            continue
        parts.append({"_signature": signature, "pages": [page], "identifiants": ids})

    # Les pages qui précèdent le premier identifiant — garde, sommaire,
    # méthodologie — forment une part sans identifiant. On l'écarte : la
    # garder ferait compter deux enregistrements là où il n'y en a qu'un, et
    # `multi_record` viderait alors `values` pour un document qui ne parle
    # bien que d'un seul bâtiment. Une page sans identifiant *après* un
    # identifiant a déjà été rattachée à sa part, elle n'est pas concernée.
    identifiees = [p for p in parts if p["identifiants"]]

    if len(identifiees) < 2:
        return None
    return identifiees


SEGMENTATION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["segments"],
    "properties": {
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["page_debut", "page_fin", "intitule", "citation"],
                "properties": {
                    "page_debut": {"type": "integer", "minimum": 1},
                    "page_fin": {"type": "integer", "minimum": 1},
                    "intitule": {"type": "string", "maxLength": 200},
                    "citation": {"type": "string", "minLength": CITATION_MIN, "maxLength": 300},
                },
            },
        }
    },
}

SEGMENTATION_SYSTEM = """Tu assistes les utilisateurs de pyabcd, une plateforme publique de calcul
d'indicateurs sur un patrimoine bâti exploitée par des collectivités
territoriales et le Cerema.

Ta tâche : dire si un document technique traite de PLUSIEURS bâtiments, et si
oui, à quelles pages commence et se termine la partie consacrée à chacun.

On te fournit le début de chaque page du document, précédé de son numéro.

Règles :
- Un segment = la plage de pages consacrée à UN bâtiment (ou à un site, quand
  le document ne descend pas plus bas). « page_debut » et « page_fin » sont des
  numéros de page tels qu'ils te sont donnés, bornes incluses.
- Les segments ne se chevauchent pas et sont rendus dans l'ordre croissant des
  pages. Les pages de garde, sommaires, annexes et méthodologies générales
  n'appartiennent à aucun segment : laisse-les en dehors plutôt que de les
  rattacher au bâtiment voisin.
- « intitule » : ce qui désigne le bâtiment dans le document (nom
  d'établissement, adresse, identifiant), recopié tel qu'il y est écrit.
- « citation » : un fragment recopié MOT POUR MOT de l'une des pages du
  segment, qui montre que ce segment parle bien de ce bâtiment. Cette citation
  est vérifiée automatiquement contre les pages que tu as déclarées : si elle
  ne s'y retrouve pas, TOUT le découpage est rejeté et le document sera traité
  comme s'il ne parlait que d'un seul bâtiment.
- Si le document ne traite que d'un seul bâtiment, rends un seul segment
  couvrant ses pages.
- Si tu ne parviens pas à délimiter les parties avec certitude, rends une liste
  de segments VIDE. C'est une réponse acceptable et utile : elle vaut mieux
  qu'un découpage approximatif, qui ferait attribuer les données d'un bâtiment
  à un autre.

Tu ne décides rien d'autre. Tu ne cherches pas de valeurs, tu ne juges pas la
qualité du document : tu délimites des plages de pages."""


def _vue_condensee(pages, apercu=APERCU_PAR_PAGE):
    morceaux = []
    for page in pages:
        extrait = re.sub(r"\s+", " ", page["texte"])[:apercu].strip()
        morceaux.append(f"[page {page['numero']}] {extrait}")
    return "\n".join(morceaux)


def split_by_segmentation(client, pages, *, model=None, apercu=APERCU_PAR_PAGE):
    """Découpage assisté par un modèle, appliqué seulement s'il se vérifie.

    Rend la liste des parts, ou `None` — soit que le modèle ait répondu qu'il
    ne savait pas, soit qu'une vérification ait échoué. Dans les deux cas
    l'appelant retombe sur le document entier.
    """
    if len(pages) < 2:
        return None

    numeros = {p["numero"]: p for p in pages}
    messages = build_messages(SEGMENTATION_SYSTEM, _vue_condensee(pages, apercu))
    donnees, usage, _ = chat_json(
        messages,
        schema=SEGMENTATION_SCHEMA,
        schema_name="segmentation_document",
        client=client,
        model=model,
    )

    segments = donnees.get("segments") or []
    if not segments:
        logger.info("albert segmentation : le modèle n'a pas su délimiter, document non découpé")
        return None
    if len(segments) > MAX_PARTS:
        logger.warning(
            "albert segmentation rejetée : %s segments pour %s pages (plafond %s)",
            len(segments), len(pages), MAX_PARTS,
        )
        return None

    refus = _verifier_segments(segments, numeros)
    if refus:
        logger.warning("albert segmentation rejetée : %s", refus)
        return None

    parts = []
    for segment in segments:
        pages_du_segment = [
            numeros[n] for n in range(segment["page_debut"], segment["page_fin"] + 1) if n in numeros
        ]
        parts.append({
            "pages": pages_du_segment,
            "identifiants": {},
            "intitule": (segment.get("intitule") or "").strip(),
        })

    if len(parts) < 2:
        return None
    logger.info(
        "albert segmentation : %s parts sur %s pages (coût %.6f)",
        len(parts), len(pages), usage.cost,
    )
    return parts


def _verifier_segments(segments, numeros):
    """Rend le motif de rejet du découpage, ou `None` s'il est recevable.

    Quatre contrôles, et le dernier est celui qui compte : la citation doit se
    lire dans les pages que le segment revendique. Sans lui, un modèle pourrait
    déclarer n'importe quelles bornes et le découpage passerait les trois
    premiers.
    """
    precedent_fin = 0
    for i, segment in enumerate(segments):
        debut, fin = segment["page_debut"], segment["page_fin"]
        if debut not in numeros or fin not in numeros:
            return f"segment {i} hors du document (pages {debut}-{fin})"
        if debut > fin:
            return f"segment {i} à bornes inversées ({debut} > {fin})"
        if debut <= precedent_fin:
            return f"segment {i} chevauche le précédent (débute en {debut}, le précédent finit en {precedent_fin})"
        precedent_fin = fin

        texte = " ".join(
            numeros[n]["texte"] for n in range(debut, fin + 1) if n in numeros
        )
        citation = grounding.normalize(segment.get("citation"))
        if len(citation) < CITATION_MIN:
            return f"segment {i} : citation trop courte pour prouver quoi que ce soit"
        if citation not in grounding.normalize(texte):
            return f"segment {i} : citation introuvable dans les pages {debut}-{fin}"
    return None


def split_into_records(client, texte, *, allow_segmentation=True, model=None):
    """Parts du document, une par enregistrement. Toujours au moins une.

    Rend `(parts, methode)` où `methode` vaut :

    - `"identifiants"` — découpage déterministe sur les libellés d'identifiant ;
    - `"segmentation"` — découpage assisté, vérifié ;
    - `"document_entier"` — aucun découpage, le document est traité d'un bloc.

    Chaque part porte `index`, `pages` (numéros du document d'origine), `text`,
    `identifiants` et `intitule`. `pages` conserve les numéros **d'origine** :
    c'est ce qui permet de renvoyer l'utilisateur à la bonne page du fichier
    qu'il a déposé.
    """
    pages = parse_pages(texte)
    if not pages:
        return [], "document_entier"

    parts = split_by_identifiers(pages)
    methode = "identifiants"

    if parts is None and allow_segmentation and len(pages) > 1:
        parts = split_by_segmentation(client, pages, model=model)
        methode = "segmentation"

    if parts is None:
        parts, methode = [{"pages": pages, "identifiants": {}, "intitule": ""}], "document_entier"

    return [_finaliser(i, part, methode) for i, part in enumerate(parts)], methode


def _finaliser(index, part, methode):
    pages = part["pages"]
    return {
        "index": index,
        "pages": [p["numero"] for p in pages],
        "text": "\n\n".join(f"--- page {p['numero']} ---\n{p['texte']}" for p in pages),
        "identifiants": part.get("identifiants") or {},
        "intitule": part.get("intitule") or "",
        "method": methode,
    }
