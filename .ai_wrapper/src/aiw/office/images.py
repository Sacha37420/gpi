"""Preparation d'images pour Office : convertir, rogner, redimensionner, cadrer.

Une image mal preparee ne produit pas une erreur -- elle produit une diapositive
deformee, une photo dont on a coupe la tete, ou un document ou l'image a disparu
a l'ouverture parce que son format n'etait pas insérable. Ce module existe pour
que ces quatre gestes soient faits **avant** l'insertion, et sur une copie.

> **Le fichier source ne bouge jamais.** Chaque operation ecrit un **nouveau**
> fichier. Ce n'est pas une precaution de confort : une image est souvent la
> seule copie que l'utilisateur possede, et un rognage est irreversible. Un
> module qui ecrirait en place transformerait une erreur de cadrage en perte de
> donnee.

## Pourquoi Pillow, et pourquoi une borne

Pillow est **deja installee** : c'est une dependance transitive de python-pptx,
donc l'employer ne coute **aucun octet de plus**. Mais la borne que python-pptx
declare est `Pillow>=3.3.2`, qui date de 2016 : un resolveur qui la satisferait
au plus bas donnerait une Pillow **sans WebP moderne ni AVIF** -- precisement
les formats qu'Office refuse et qu'il faut savoir convertir. D'ou la borne
propre, `Pillow>=11`, declaree dans `dependencies`.

`pillow-heif` n'est **pas** ajoute : le HEIC reste non lisible, et c'est dit
plutot que contourne. CairoSVG a ete ecarte -- il tire une chaine de
bibliotheques natives, et la vectorisation ne fait pas partie de ce lot.

## Ce qui n'est pas ici

**Aucune vectorisation.** Office refuse le SVG a l'insertion ; produire du SVG
pour l'y mettre n'aurait servi a rien. Un geste qu'on n'ecrit pas est un geste
qu'on n'a pas a maintenir.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..errors import DocumentError

#: Formats que la passerelle sait **ecrire** et qu'Office accepte a l'insertion.
#: La liste est volontairement plus courte que ce que Pillow sait ecrire : un
#: format qu'Office refuserait ne se propose pas, meme si la bibliotheque le
#: produit.
FORMATS_DE_SORTIE: dict[str, tuple[str, str]] = {
    # extension -> (format Pillow, mode d'image exige)
    "png": ("PNG", "RGBA"),
    "jpg": ("JPEG", "RGB"),
    "jpeg": ("JPEG", "RGB"),
    "tif": ("TIFF", "RGB"),
    "tiff": ("TIFF", "RGB"),
    "bmp": ("BMP", "RGB"),
    "gif": ("GIF", "P"),
}

#: Rapports proposes pour un fond. Fermes : un rapport libre inviterait a taper
#: « 1,77 » quand on veut du 16/9, avec l'erreur d'arrondi qui va avec.
RAPPORTS: dict[str, tuple[int, int]] = {
    "16:9": (16, 9),
    "4:3": (4, 3),
    "1:1": (1, 1),
    "3:2": (3, 2),
    "a4_paysage": (297, 210),
    "a4_portrait": (210, 297),
}

#: Le piege `.emf`, etabli par lecture des deux tables concernees.
#:
#: 1. Pillow n'a **pas** de lecteur EMF : `Image.EXTENSION[".emf"]` vaut `"WMF"`,
#:    et `EMF` n'est pas dans `Image.OPEN` ;
#: 2. `ext_map` de python-pptx (`pptx/parts/image.py`) connait `"WMF": "wmf"` et
#:    **aucune entree EMF**.
#:
#: Un `.emf` insere finit donc enregistre sous l'extension `.wmf`, avec le type
#: de contenu du WMF, alors que ses octets sont de l'EMF.
#:
#: **Non observe sur un EMF reel** : aucun fichier `.emf` n'etait disponible ici,
#: et en fabriquer un ne prouverait rien sur ceux que produisent les
#: applications. Les deux tables sont un **mecanisme**, pas une observation --
#: c'est dit ainsi plutot qu'annonce comme un defaut confirme ou comme un
#: correctif verifie.
PIEGE_EMF = (
    "Un `.emf` est identifie comme WMF par Pillow (aucun lecteur EMF) et par "
    "python-pptx (`ext_map` ignore EMF) : il est enregistre en `.wmf` avec le "
    "type de contenu du WMF alors que ses octets sont de l'EMF. Mecanisme etabli "
    "par lecture des deux tables ; **non observe sur un EMF reel**, faute de "
    "fichier d'essai. Convertis un metafichier en PNG plutot que de compter "
    "dessus."
)


@dataclass
class Rendu:
    """Ce qu'une operation a produit, pour l'apercu comme pour le resultat."""

    largeur_avant: int
    hauteur_avant: int
    largeur_apres: int
    hauteur_apres: int
    format_avant: str
    format_apres: str
    #: Ce que l'operation a **perdu**, s'il y a lieu. Jamais vide par commodite.
    pertes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "avant": {
                "largeur_px": self.largeur_avant,
                "hauteur_px": self.hauteur_avant,
                "format": self.format_avant,
            },
            "apres": {
                "largeur_px": self.largeur_apres,
                "hauteur_px": self.hauteur_apres,
                "format": self.format_apres,
            },
            "pertes": self.pertes,
        }


def _pillow():
    try:
        from PIL import Image  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover - Pillow est une dependance
        raise DocumentError(
            "Pillow n'est pas installe. Il est pourtant declare dans les "
            "dependances : reinstalle le paquet (`pip install -e \".ai_wrapper\"`)."
        ) from exc
    return Image


def format_de_sortie(destination: Path) -> tuple[str, str]:
    """Le format deduit de l'extension de destination, ou un refus qui liste."""
    extension = destination.suffix.lower().lstrip(".")
    if extension not in FORMATS_DE_SORTIE:
        raise DocumentError(
            f"Extension de sortie {extension or '(aucune)'!r} non prise en charge. "
            f"Formats ecrivables et insérables dans Office : "
            f"{', '.join(sorted(FORMATS_DE_SORTIE))}. "
            "Un format qu'Office refuserait n'est pas propose, meme si la "
            "bibliotheque sait le produire."
        )
    return FORMATS_DE_SORTIE[extension]


def ouvrir(source: Path):
    """Ouvre l'image, ou refuse en disant ce qui est lisible."""
    Image = _pillow()
    try:
        image = Image.open(source)
        image.load()
    except FileNotFoundError as exc:
        raise DocumentError(f"Image introuvable : {source.name}") from exc
    except Exception as exc:  # noqa: BLE001 - toute lecture ratee se dit pareil
        raise DocumentError(
            f"Image illisible ({source.name}) : {exc}. Les formats lisibles ici "
            "incluent PNG, JPEG, WebP, AVIF, TIFF, BMP, GIF ; le HEIC n'est "
            "**pas** lisible (`pillow-heif` n'est pas installe, deliberement)."
        ) from exc
    return image


def _pertes_de_conversion(image, format_cible: str, mode_cible: str) -> list[str]:
    """Ce que la conversion va coûter, dit **avant** de l'appliquer."""
    pertes: list[str] = []
    transparent = image.mode in {"RGBA", "LA", "PA"} or "transparency" in image.info
    if transparent and mode_cible == "RGB":
        pertes.append(
            "la transparence sera perdue (aplatie sur du blanc) : "
            f"{format_cible} ne la porte pas"
        )
    if format_cible == "JPEG":
        pertes.append("compression avec perte : une nouvelle compression degrade l'image")
    if format_cible == "GIF":
        pertes.append("palette reduite a 256 couleurs")
    if getattr(image, "n_frames", 1) > 1 and format_cible not in {"GIF", "TIFF"}:
        pertes.append(
            f"l'image porte {image.n_frames} images (animation ou pages) : "
            "seule la premiere sera conservee"
        )
    return pertes


def convertir(image, destination: Path, *, qualite: int = 90, cible: Any = None) -> Rendu:
    """Ecrit l'image dans le format deduit de **l'extension de `destination`**.

    `cible` separe deliberement deux choses que l'on confond volontiers : **d'ou
    vient le format** (l'extension de `destination`, toujours) et **ou vont les
    octets**. Passer un tampon en memoire comme `cible` simule l'operation
    exactement -- memes conversions, memes pertes, memes dimensions -- sans rien
    poser sur le disque de l'utilisateur. C'est ce qui permet a l'apercu et a
    l'ecriture d'emprunter le **meme chemin**, au lieu d'une description ecrite a
    cote qui pourrait deriver.
    """
    format_cible, mode_cible = format_de_sortie(destination)
    pertes = _pertes_de_conversion(image, format_cible, mode_cible)
    sortie = image
    if mode_cible == "RGB" and image.mode != "RGB":
        Image = _pillow()
        fond = Image.new("RGB", image.size, (255, 255, 255))
        if image.mode in {"RGBA", "LA", "PA"}:
            fond.paste(image.convert("RGBA"), mask=image.convert("RGBA").split()[-1])
        else:
            fond.paste(image.convert("RGB"))
        sortie = fond
    elif mode_cible == "RGBA" and image.mode != "RGBA":
        sortie = image.convert("RGBA")
    elif mode_cible == "P" and image.mode != "P":
        sortie = image.convert("P", palette=1)

    options: dict[str, Any] = {}
    if format_cible == "JPEG":
        options["quality"] = max(1, min(100, qualite))
    sortie.save(cible if cible is not None else destination, format_cible, **options)
    return Rendu(
        largeur_avant=image.width,
        hauteur_avant=image.height,
        largeur_apres=sortie.width,
        hauteur_apres=sortie.height,
        format_avant=str(image.format or "?"),
        format_apres=format_cible,
        pertes=pertes,
    )


def rogner(
    image, boite: tuple[int, int, int, int], destination: Path, *, cible: Any = None
) -> Rendu:
    """Rogne a une boite en pixels, puis ecrit."""
    gauche, haut, largeur, hauteur = boite
    if largeur <= 0 or hauteur <= 0:
        raise DocumentError("La largeur et la hauteur du rognage doivent etre positives.")
    if gauche + largeur > image.width or haut + hauteur > image.height:
        raise DocumentError(
            f"Le rognage sort de l'image : demande {gauche}+{largeur} x {haut}+{hauteur} "
            f"sur une image de {image.width} x {image.height} px. "
            "Aucun pixel n'est invente : resserre la boite."
        )
    rogne = image.crop((gauche, haut, gauche + largeur, haut + hauteur))
    rendu = convertir(rogne, destination, cible=cible)
    rendu.largeur_avant, rendu.hauteur_avant = image.width, image.height
    rendu.format_avant = str(image.format or "?")
    rendu.pertes.insert(
        0,
        f"{image.width * image.height - largeur * hauteur} pixels ecartes "
        "(le fichier source n'est pas modifie)",
    )
    return rendu


def redimensionner(
    image,
    largeur: int | None,
    hauteur: int | None,
    destination: Path,
    *,
    cible: Any = None,
) -> Rendu:
    """Redimensionne en conservant le rapport si une seule dimension est donnee."""
    if largeur is None and hauteur is None:
        raise DocumentError("Donne au moins `largeur_px` ou `hauteur_px`.")
    rapport = image.width / image.height
    if largeur is None:
        largeur = max(1, round(hauteur * rapport))
    elif hauteur is None:
        hauteur = max(1, round(largeur / rapport))
    Image = _pillow()
    redim = image.resize((largeur, hauteur), Image.Resampling.LANCZOS)
    rendu = convertir(redim, destination, cible=cible)
    rendu.largeur_avant, rendu.hauteur_avant = image.width, image.height
    rendu.format_avant = str(image.format or "?")
    nouveau_rapport = largeur / hauteur
    if abs(nouveau_rapport - rapport) > 0.01:
        rendu.pertes.insert(
            0,
            f"l'image est deformee : rapport {rapport:.3f} -> {nouveau_rapport:.3f}. "
            "Donne une seule dimension pour conserver les proportions.",
        )
    return rendu


def cadrer_au_rapport(
    image, rapport: str, destination: Path, *, cible: Any = None
) -> Rendu:
    """Rogne **au centre** jusqu'au rapport demande, sans jamais deformer.

    C'est la reponse a « cette photo doit servir de fond 16/9 » : deformer
    l'image pour la faire entrer serait la maniere la plus visible de la gacher,
    et completer par des bandes serait inventer des pixels. On coupe donc, et on
    **dit combien** on a coupe.
    """
    if rapport not in RAPPORTS:
        raise DocumentError(
            f"Rapport {rapport!r} inconnu. Valeurs possibles : {', '.join(RAPPORTS)}."
        )
    cible_l, cible_h = RAPPORTS[rapport]
    vise = cible_l / cible_h
    actuel = image.width / image.height
    if actuel > vise:
        largeur = max(1, round(image.height * vise))
        hauteur = image.height
    else:
        largeur = image.width
        hauteur = max(1, round(image.width / vise))
    gauche = (image.width - largeur) // 2
    haut = (image.height - hauteur) // 2
    rendu = rogner(image, (gauche, haut, largeur, hauteur), destination, cible=cible)
    part = 100 * (1 - (largeur * hauteur) / (image.width * image.height))
    rendu.pertes[0] = (
        f"{part:.1f} % de l'image ecartee par un rognage **centre** pour atteindre "
        f"le rapport {rapport} (le fichier source n'est pas modifie). "
        "Si le sujet n'est pas au centre, emploie `rogner` avec ta propre boite."
    )
    return rendu
