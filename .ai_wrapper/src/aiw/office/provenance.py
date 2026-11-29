"""Registre de provenance des identifiants OOXML employes par la passerelle.

Un fichier Office est tenu par des identifiants opaques : des URI d'espace de
noms, des URI de type de relation, des URI de `graphicData`, des types MIME, des
GUID d'extension. Aucun n'est devinable, et **aucun ne signale son erreur** :
Office ouvre un document qui en porte un faux « en le reparant », c'est-a-dire en
supprimant l'element concerne, sans message.

Ce registre existe pour que cette regle soit verifiable plutot que promise. Il
declare, pour chaque identifiant non evident, **d'ou on le tient**. Le test
`test_office_provenance` refuse toute chaine qui ressemble a un identifiant et
qui n'y figure pas : ajouter un URI a la volee fait echouer la suite, et c'est
exactement l'effet recherche.

Trois familles, et elles ne se justifient pas de la meme facon :

- **normalisee** : les URI sous `schemas.openxmlformats.org`, `purl.org/dc` et
  les espaces VML `urn:schemas-microsoft-com`. Ils sont fixes par ECMA-376 /
  ISO 29500 et par Dublin Core : leur provenance est la norme elle-meme, et une
  regle de prefixe suffit.
- **lue** : les extensions Microsoft (`schemas.microsoft.com/...`) et les GUID.
  Chacune doit nommer le fichier ou la ligne de code ou elle a ete lue.
- **absente** : ce que la passerelle a choisi de **ne pas** implementer faute de
  pouvoir le verifier. Cette liste n'est pas un pense-bete : c'est la reponse a
  donner quand on demande pourquoi tel format n'est pas pris en charge.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

#: Prefixes dont la provenance est la norme. Un URI qui commence par l'un d'eux
#: n'a pas a etre declare individuellement.
NORMALIZED_PREFIXES = (
    "http://schemas.openxmlformats.org/",
    "http://purl.org/dc/",
    "urn:schemas-microsoft-com:vml",
    "urn:schemas-microsoft-com:office:office",
)


@dataclass(frozen=True)
class Provenance:
    """Ou un identifiant a ete lu, et a quoi il sert ici."""

    #: "norme" | "lu" -- jamais "suppose".
    nature: str
    #: Fichier, ligne ou commande exacte d'ou l'identifiant a ete tire.
    origine: str
    #: Ce que la passerelle en fait.
    usage: str


#: Identifiants hors norme employes par le code. Chaque entree doit pouvoir etre
#: reverifiee : `origine` nomme un fichier lisible sur cette machine.
REGISTRY: dict[str, Provenance] = {
    "http://schemas.microsoft.com/office/word/2010/wordml": Provenance(
        nature="lu",
        origine=".venv/Lib/site-packages/docx/oxml/ns.py (prefixe 'w14')",
        usage="Lecture seule : reconnaitre les elements Word 2010 d'un document existant.",
    ),
    "http://schemas.microsoft.com/office/powerpoint/2010/main": Provenance(
        nature="lu",
        origine=(
            "Declare comme `xmlns:p14` dans `ppt/presProps.xml` (p14:discardImageEditData,"
            " p14:defaultImageDpi) et dans les onze mises en page et le masque"
            " (p14:creationId) du modele livre avec python-pptx 1.0.2"
            " (.venv/Lib/site-packages/pptx/templates/default.pptx)."
        ),
        usage="Lecture seule : reconnaitre les elements PowerPoint 2010.",
    ),
}

#: Espaces de noms d'extension que la passerelle **n'ecrit jamais**, quoi qu'il
#: arrive. C'est la borne de l'exception ECMA-376 ci-dessous, et elle est aussi
#: importante que l'exception elle-meme : sans elle, « le nom de l'element est
#: lisible dans une source » autoriserait la Morphose et les transitions de 2010,
#: dont les identifiants ne sont lisibles nulle part qu'on ait consultee.
EXTENSIONS_NON_ECRITES: tuple[str, ...] = (
    "http://schemas.microsoft.com/office/powerpoint/2010/main",   # p14
    "http://schemas.microsoft.com/office/powerpoint/2012/main",   # p15
    "http://schemas.microsoft.com/office/powerpoint/2015/main",   # p16
)

#: Identifiants retires apres verification. Ils avaient ete ecrits de memoire et
#: n'ont ete retrouves ni dans une bibliotheque installee ni dans un fichier
#: reel. Les garder ici plutot que les effacer evite qu'ils reviennent.
WITHDRAWN: dict[str, str] = {
    "http://schemas.microsoft.com/office/word/2012/wordml": (
        "prefixe `w15` : absent de docx/oxml/ns.py et des fichiers produits. Non employe."
    ),
    "http://schemas.microsoft.com/office/word/2010/wordprocessingShape": (
        "prefixe `wps` : absent de docx/oxml/ns.py. Non employe."
    ),
    "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup": (
        "prefixe `wpg` : absent de docx/oxml/ns.py. Non employe."
    ),
    "http://schemas.microsoft.com/office/drawing/2010/main": (
        "prefixe `a14` : absent de pptx/oxml/ns.py. Non employe."
    ),
    "http://schemas.microsoft.com/office/drawing/2014/chartex": (
        "prefixe `cx` : non retrouve dans les fichiers d'essai. La detection d'un"
        " graphique moderne passe par le dernier segment du type de relation, qui lui"
        " est lu dans le fichier."
    ),
    "model/gltf-binary, application/vnd.autodesk.fbx, image/webp, image/heic": (
        "types MIME de medias non attestes : retires de la table des types ecrivables."
        " Ces formats restent inventoriables, extractibles et copiables -- la copie"
        " reprend le type que le document source declare."
    ),
}


#: Ce que la passerelle **n'implemente pas**, et pourquoi. Ce n'est pas une
#: liste de regrets : c'est ce qu'il faut repondre a la demande, et ce qui
#: interdit de combler le manque en devinant.
NOT_IMPLEMENTED: dict[str, str] = {
    "avance automatique d'une diapositive": (
        "Elle se poserait par `p:transition/@advTm`. L'attribut n'apparait **ni dans le"
        " code installe, ni dans aucune des presentations disponibles** : son unite"
        " n'est sourcable nulle part ici. Ecrire une duree reviendrait a parier entre"
        " secondes et millisecondes -- un facteur 1000 qui ne leve aucune erreur et qui"
        " ne se voit qu'a la projection, devant la salle. Meme motif que `p14:dur`."
        " **Consequence : le style `pecha_kucha` n'est pas livre non plus**, puisqu'il"
        " *est* l'avance automatique : un Pecha Kucha qui n'avance pas seul n'en est"
        " pas un."
    ),
    "construction de paragraphe (apparition des puces une a une)": (
        "Un `p:bldP` declare le decoupage, mais l'animation vit dans `p:tnLst`, dont les"
        " nœuds portent des `presetID` opaques. Ces gestes se **prelevent** dans un"
        " fichier reel et ne se reecrivent jamais. Aucune des presentations disponibles"
        " ne porte de `p:bldP` : `CATALOGUE_CONSTRUCTIONS` est donc livre vide, ce qui"
        " est un resultat et non un oubli. Il se remplira le jour ou un `.pptx` de"
        " reference sera fourni."
    ),
    "animation d'objet (entree, sortie, emphase)": (
        "Ecartee par arbitrage, et **le motif n'est pas le risque OOXML** : ce qui"
        " distingue « Zoom » de « Fondu » est *uniquement* l'apparence. Une fenetre de"
        " validation ne peut pas en rendre compte honnetement -- elle afficherait un nom"
        " d'effet sans pouvoir montrer ce qu'il fait. Ce qui ne se montre pas ne se"
        " valide pas, donc ne s'ecrit pas."
    ),
    "insertion d'un SVG": (
        "Word stocke un SVG comme une image matricielle de repli **plus** une extension"
        " DrawingML portant le vecteur. L'URI de cette extension n'a pas ete lu dans un"
        " fichier reel ni dans une bibliotheque installee. L'ecrire de memoire produirait"
        " un document ou Word supprime la figure a l'ouverture. La passerelle sait en"
        " revanche **extraire** un SVG deja present et **copier** la figure qui le porte,"
        " puisque cela ne demande aucun identifiant nouveau."
    ),
    "insertion d'un modele 3D": (
        "Meme raison, avec un degre de plus : un modele 3D est un media (`.glb`), une"
        " vue de face matricielle, une extension DrawingML et un type de relation propre."
        " Aucun de ces identifiants n'a ete lu dans un fichier reel. L'inventaire, "
        " l'extraction et la copie depuis un document qui en contient deja restent"
        " possibles -- ce sont precisement les gestes qui ne fabriquent rien."
    ),
    "creation d'un SmartArt": (
        "Un SmartArt tient dans quatre parties liees (donnees, mise en page, style,"
        " couleurs) dont la mise en page est un programme a part entiere. La passerelle"
        " sait le copier depuis un document existant, pas le composer."
    ),
    "insertion d'un objet OLE": (
        "Un objet embarque porte une representation VML dependante du document"
        " d'origine. Il est inventorie et extractible, mais sa transplantation n'est pas"
        " offerte : elle produirait un cadre vide dans la moitie des cas."
    ),
    "insertion d'un WebP ou d'un HEIC": (
        "Ni python-docx ni python-pptx ne lisent l'entete de ces formats, et le type de"
        " contenu qu'Office attend pour eux n'a pas ete verifie sur un fichier reel."
        " Convertis en PNG avant insertion."
    ),
}


#: Ce qui ressemble a un identifiant dans une chaine de caracteres Python.
_URI_RE = re.compile(r"(?:https?://[^\s\"'<>]+|urn:[a-zA-Z0-9.:-]+)")
_GUID_RE = re.compile(r"\{[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}")


def is_normalized(identifier: str) -> bool:
    return identifier.startswith(NORMALIZED_PREFIXES)


def ecriture_autorisee(uri: str) -> bool:
    """Vrai si un element de cet espace de noms peut etre **construit** ici.

    C'est l'exception ECMA-376, et elle est bornee. Le probleme qu'elle resout :
    l'interdit « aucune animation n'est ecrite a partir de XML fabrique », pris a
    la lettre, interdit aussi d'ecrire `<p:fade/>` -- donc livre un catalogue de
    transitions vide, c'est-a-dire inutilisable.

    Or le mobile de cet interdit est l'identifiant **opaque** : un URI
    d'extension, un GUID, un entier de prereglage, dont rien ne dit qu'il est
    faux et qu'Office supprime en silence. `<p:fade thruBlk="1"/>` n'en contient
    aucun : le nom de l'element, son type et le domaine de chacun de ses
    attributs sont lisibles dans ECMA-376. Refuser celui-la tout en autorisant
    le `<a:off x=... y=...>` que `figures.py` ecrit deja serait incoherent.

    La regle tient donc en deux clauses, et la seconde n'est pas negociable :

    1. un element d'un espace **normalise** (ECMA-376 / ISO 29500) se construit
       sans declaration individuelle, comme aujourd'hui pour DrawingML ;
    2. un element d'un espace d'**extension** ne se construit **jamais**, meme
       si son nom a ete lu quelque part. Il se **copie** depuis un fichier reel,
       ou il n'existe pas.

    La clause 2 vise nommement p14 (les 19 transitions de 2010), p15
    (`prstTrans`, dont l'attribut `prst` est une chaine libre sans liste de
    valeurs licites publiee) et la Morphose, que le SDK Open XML de Microsoft ne
    modelise pas du tout. Lire un de ces URI pour **reconnaitre** un element
    reste permis -- c'est l'usage declare au registre.
    """
    if uri in EXTENSIONS_NON_ECRITES:
        return False
    return is_normalized(uri)


def scanned_paths(root: Path) -> list[Path]:
    """Fichiers soumis au controle de provenance.

    **Le perimetre est celui qui ecrit dans un document Office**, et lui seul.
    Le reste de la passerelle manipule des URL -- services web, flux
    cartographiques, console d'API -- qui n'ont rien a voir avec des
    identifiants OOXML : les y soumettre noierait la regle sous des faux
    positifs, et une regle noyee ne se respecte plus.
    """
    office = sorted((root / "office").glob("*.py"))
    controllers = [
        root / "controllers" / name for name in ("word.py", "powerpoint.py", "excel.py")
    ]
    return [p for p in office + controllers if p.exists()]


def undeclared(paths: list[Path]) -> list[tuple[str, str]]:
    """Identifiants employes par le code et absents du registre.

    Rend `(identifiant, fichier:ligne)`. Une liste non vide doit faire echouer un
    test : c'est la seule facon d'empecher qu'un URI entre « juste pour essayer »
    et y reste.
    """
    found: list[tuple[str, str]] = []
    for path in paths:
        # Le registre se cite lui-meme, y compris les identifiants retires :
        # se scanner reviendrait a se declarer en infraction.
        if path.name == "provenance.py":
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for number, line in enumerate(lines, start=1):
            # Un URI cite dans un commentaire documente ; il ne s'ecrit pas dans
            # un fichier. Seul le code compte.
            if line.strip().startswith("#"):
                continue
            for match in _URI_RE.findall(line) + _GUID_RE.findall(line):
                identifier = match.rstrip("\",')")
                if is_normalized(identifier) or identifier in REGISTRY:
                    continue
                found.append((identifier, f"{path.name}:{number}"))
    return found


def report() -> dict[str, object]:
    """Etat du registre, pour un outil de diagnostic."""
    return {
        "prefixes_normalises": list(NORMALIZED_PREFIXES),
        "identifiants_declares": {
            identifier: {
                "nature": p.nature,
                "origine": p.origine,
                "usage": p.usage,
            }
            for identifier, p in sorted(REGISTRY.items())
        },
        "non_implemente": dict(sorted(NOT_IMPLEMENTED.items())),
        "note": (
            "Un identifiant absent de ce registre ne doit pas etre ecrit dans un"
            " document. La regle est verifiee par un test, pas seulement enoncee."
        ),
    }


__all__ = [
    "EXTENSIONS_NON_ECRITES",
    "NORMALIZED_PREFIXES",
    "NOT_IMPLEMENTED",
    "REGISTRY",
    "Provenance",
    "ecriture_autorisee",
    "is_normalized",
    "report",
    "scanned_paths",
    "undeclared",
]
