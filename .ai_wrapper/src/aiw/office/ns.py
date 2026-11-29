"""Espaces de noms et types de relation OOXML.

Ecrit ici une fois pour Word, PowerPoint et Excel : les trois formats partagent
le meme emballage OPC, le meme DrawingML et le meme theme. Trois copies de cette
table auraient fini par diverger, et une divergence sur un URI ne se voit pas --
elle se lit dans une figure qui n'apparait pas, six mois plus tard.

**Les modeles 3D, le SVG et SmartArt ne sont pas reconnus par un URI ecrit de
memoire.** Microsoft les a introduits par extension, et leurs URI exacts varient
selon la version d'Office qui a produit le fichier. La detection passe donc par
le *dernier segment* du type de relation et par l'extension du media, tous deux
lisibles dans le fichier lui-meme : un identifiant devine produirait une figure
que Word ouvre en la reparant silencieusement, ce qui est pire qu'un refus.
"""

from __future__ import annotations

#: Prefixes utilisables dans les expressions XPath de ce paquet.
NS: dict[str, str] = {
    # --- emballage OPC
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "dcterms": "http://purl.org/dc/terms/",
    # --- WordprocessingML
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    # Seule extension Word inscrite ici : elle est lue dans `docx/oxml/ns.py`.
    # Les autres (`w15`, `wps`, `wpg`) ont ete retirees -- elles n'etaient
    # employees nulle part et leur URI n'a ete lu ni dans une bibliotheque
    # installee ni dans un fichier reel. Voir `provenance.py`.
    "w14": "http://schemas.microsoft.com/office/word/2010/wordml",
    # --- PresentationML
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "p14": "http://schemas.microsoft.com/office/powerpoint/2010/main",
    # --- SpreadsheetML (pour le classeur embarque d'un graphique)
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    # --- DrawingML
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "dgm": "http://schemas.openxmlformats.org/drawingml/2006/diagram",
    # --- divers
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "v": "urn:schemas-microsoft-com:vml",
    "o": "urn:schemas-microsoft-com:office:office",
}

#: Racine commune des types de relation normalises.
_OFFICE_RT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE_RT = "http://schemas.openxmlformats.org/package/2006/relationships"

RT_OFFICE_DOCUMENT = f"{_OFFICE_RT}/officeDocument"
RT_IMAGE = f"{_OFFICE_RT}/image"
RT_CHART = f"{_OFFICE_RT}/chart"
RT_HYPERLINK = f"{_OFFICE_RT}/hyperlink"
RT_HEADER = f"{_OFFICE_RT}/header"
RT_FOOTER = f"{_OFFICE_RT}/footer"
RT_STYLES = f"{_OFFICE_RT}/styles"
RT_NUMBERING = f"{_OFFICE_RT}/numbering"
RT_SETTINGS = f"{_OFFICE_RT}/settings"
RT_THEME = f"{_OFFICE_RT}/theme"
RT_SLIDE = f"{_OFFICE_RT}/slide"
RT_SLIDE_LAYOUT = f"{_OFFICE_RT}/slideLayout"
RT_SLIDE_MASTER = f"{_OFFICE_RT}/slideMaster"
RT_NOTES_SLIDE = f"{_OFFICE_RT}/notesSlide"
RT_OLE_OBJECT = f"{_OFFICE_RT}/oleObject"
RT_PACKAGE_EMBED = f"{_OFFICE_RT}/package"
RT_CORE_PROPERTIES = f"{_PACKAGE_RT}/metadata/core-properties"

#: Types MIME des parties structurantes, pour `[Content_Types].xml`.
CT_CHART = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
CT_HEADER = "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"
CT_FOOTER = "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"
CT_THEME = "application/vnd.openxmlformats-officedocument.theme+xml"
CT_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: Extension -> type MIME, **pour ce que la passerelle ecrit**. Chaque entree est
#: reprise de `docx/opc/spec.py`, qui transcrit la table de l'ISO/IEC 29500 : ce
#: sont les seuls types de contenu qu'on puisse declarer sans les supposer.
#:
#: La table est volontairement courte. Un `.svg`, un `.webp` ou un `.glb` n'y
#: figure pas : leur type de contenu n'a pas ete lu dans une source verifiable,
#: et un `Default` faux produit un fichier qu'Office ouvre en supprimant le
#: media. Ces formats restent **inventoriables, extractibles et copiables** --
#: la copie reprend le type declare par le document source, donc n'invente rien.
WRITABLE_MEDIA_CONTENT_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpe": "image/jpeg",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".emf": "image/x-emf",
    ".wmf": "image/x-wmf",
}

#: Extensions considerees comme des modeles 3D. Ce n'est pas un identifiant
#: OOXML mais un classement interne : la detection croise cette liste avec le
#: type de relation lu dans le fichier. Aucun type MIME n'est affirme ici.
MODEL_3D_SUFFIXES = frozenset({".glb", ".gltf", ".fbx", ".obj", ".stl", ".3mf", ".ply"})

#: Extensions d'image dont python-docx et python-pptx savent lire l'entete, donc
#: deduire les dimensions.
NATIVE_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff")

#: Extensions d'image que la passerelle sait **inserer**. `.emf` et `.wmf` s'y
#: ajoutent par l'injection OOXML directe, a taille imposee : leur type de
#: contenu est atteste, seule leur taille intrinseque est illisible ici.
IMAGE_SUFFIXES = (*NATIVE_IMAGE_SUFFIXES, ".emf", ".wmf")

#: Un point d'ancrage EMU par pouce. DrawingML compte en EMU partout.
EMU_PER_INCH = 914400
EMU_PER_CM = 360000
#: Un point typographique vaut 12700 EMU ; une demi-point est l'unite de `w:sz`.
EMU_PER_POINT = 12700


def qn(tag: str) -> str:
    """`'w:p'` -> `'{...wordprocessingml...}p'`.

    Reproduit `docx.oxml.ns.qn` mais sur la table ci-dessus, qui couvre aussi
    PresentationML et les extensions Microsoft : les deux bibliotheques ont
    chacune la leur, et aucune ne les couvre toutes.
    """
    prefix, _, local = tag.partition(":")
    if not local:
        return tag
    try:
        return f"{{{NS[prefix]}}}{local}"
    except KeyError as exc:  # pragma: no cover - faute de programmation
        raise KeyError(f"Prefixe XML inconnu : {prefix!r}") from exc


def local_name(tag: str) -> str:
    """Nom local d'une balise qualifiee, sans son URI."""
    return tag.rsplit("}", 1)[-1]


def relationship_kind(reltype: str) -> str:
    """Dernier segment d'un type de relation, en minuscules.

    C'est ce segment -- `image`, `chart`, `diagramData`, `model3d` -- qui sert a
    reconnaitre une figure, et non l'URI complet : les extensions Microsoft ont
    change d'URI entre versions d'Office, mais jamais de segment final.
    """
    return reltype.rstrip("/").rsplit("/", 1)[-1].lower()


__all__ = [
    "CT_CHART",
    "CT_FOOTER",
    "CT_HEADER",
    "CT_THEME",
    "CT_XLSX",
    "EMU_PER_CM",
    "EMU_PER_INCH",
    "EMU_PER_POINT",
    "IMAGE_SUFFIXES",
    "WRITABLE_MEDIA_CONTENT_TYPES",
    "MODEL_3D_SUFFIXES",
    "NATIVE_IMAGE_SUFFIXES",
    "NS",
    "RT_CHART",
    "RT_CORE_PROPERTIES",
    "RT_FOOTER",
    "RT_HEADER",
    "RT_HYPERLINK",
    "RT_IMAGE",
    "RT_NOTES_SLIDE",
    "RT_NUMBERING",
    "RT_OFFICE_DOCUMENT",
    "RT_OLE_OBJECT",
    "RT_PACKAGE_EMBED",
    "RT_SETTINGS",
    "RT_SLIDE",
    "RT_SLIDE_LAYOUT",
    "RT_SLIDE_MASTER",
    "RT_STYLES",
    "RT_THEME",
    "local_name",
    "qn",
    "relationship_kind",
]
