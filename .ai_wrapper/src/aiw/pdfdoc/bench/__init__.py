"""Le banc de portabilite : sonder les moteurs, et ne jamais se taire sur leur absence.

**La regle du §3 ne devient un test que si un moteur peut reellement ouvrir le
document.** Ce paquet dit lesquels sont la, et il le dit meme -- surtout --
quand il n'y en a aucun.

**L'angle mort qu'il faut nommer, parce qu'on le repaie sinon.** La visionneuse
PDF de Chrome n'est pas dans le moteur : c'est une **extension interne** de
Chromium. Or `playwright install chromium` peut ne poser que la **coquille
headless**, qui est un enrobage du module `//content` et ne contient pas
`//chrome`. Un banc lance dessus ouvre bien quelque chose, capture bien une
image, et **ne constate rien** -- il fabrique une preuve de portabilite qui n'en
est pas une, et elle est verte.

D'ou la sonde stricte de ce fichier : elle n'accepte que le prefixe
`chromium-`, jamais `chromium_headless_shell-`. Elle est deliberement **posee a
cote** de `graphics.chromium_status()`, qui accepte les deux -- et qui a raison
de le faire, parce que le module de figures ne montre jamais de fenetre et se
contente de la coquille. Deux besoins differents, deux sondes ; durcir celle des
figures casserait un module qui va bien.
"""

from __future__ import annotations

from pathlib import Path

__all__ = [
    "CHROMIUM_INSTALL_COMMAND",
    "FIREFOX_INSTALL_COMMAND",
    "chromium_complet_status",
    "firefox_status",
    "moteurs",
]

#: Le build complet, et lui seul. Le prefixe de la coquille headless est
#: volontairement absent : voir la docstring du module.
_PREFIXE_CHROMIUM_COMPLET = "chromium-"
_PREFIXE_COQUILLE = "chromium_headless_shell-"
_PREFIXE_FIREFOX = "firefox-"

CHROMIUM_INSTALL_COMMAND = "python -m playwright install chromium"
FIREFOX_INSTALL_COMMAND = "python -m playwright install firefox"


def _registre() -> Path:
    """Registre de Playwright, relu depuis le module de figures plutot que recopie.

    La logique -- `PLAYWRIGHT_BROWSERS_PATH` d'abord, puis le chemin par defaut
    du systeme -- est la meme pour les deux modules, et deux copies auraient
    fini par diverger sur un poste ou l'administrateur a deplace le registre.
    """
    from ...graphics import browsers_root

    return browsers_root()


def _installes(prefixe: str) -> list[str]:
    registre = _registre()
    if not registre.is_dir():
        return []
    try:
        return sorted(
            child.name
            for child in registre.iterdir()
            if child.is_dir() and child.name.startswith(prefixe)
        )
    except OSError:
        # Registre illisible : une sonde ne doit jamais faire echouer un etat.
        return []


def chromium_complet_status() -> dict[str, object]:
    """Presence du chromium **complet**, sans lancer de navigateur.

    Rend aussi `coquille_seule`, qui est le renseignement qui evite de chercher
    longtemps : un poste ou `figure_render` fonctionne mais ou le banc PDF
    refuse n'est pas un poste casse, c'est un poste ou seule la coquille est
    installee.
    """
    complets = _installes(_PREFIXE_CHROMIUM_COMPLET)
    coquilles = _installes(_PREFIXE_COQUILLE)
    return {
        "moteur": "PDFium (Chrome, Edge, derives Chromium)",
        "disponible": bool(complets),
        "versions": complets,
        "coquille_seule": bool(coquilles) and not complets,
        "commande": CHROMIUM_INSTALL_COMMAND if not complets else None,
        "motif": (
            "La visionneuse PDF est une extension interne de Chromium, absente de la "
            "coquille headless. Sur la coquille, le banc ouvrirait un document sans "
            "rien pouvoir constater."
        ),
        "sonde": "presence lue dans le registre de Playwright, sans lancer de navigateur",
    }


def firefox_status() -> dict[str, object]:
    """Presence de Firefox, dont la visionneuse **est** PDF.js.

    C'est la seule voie honnete vers le second moteur : telecharger PDF.js au
    moment du test est exclu -- les tests ne joignent jamais le reseau -- et
    l'embarquer dans le depot l'est aussi.
    """
    versions = _installes(_PREFIXE_FIREFOX)
    return {
        "moteur": "PDF.js (Firefox)",
        "disponible": bool(versions),
        "versions": versions,
        "commande": FIREFOX_INSTALL_COMMAND if not versions else None,
        "motif": (
            "La visionneuse integree de Firefox est PDF.js elle-meme : c'est le seul "
            "chemin vers ce moteur sans reseau et sans embarquer la bibliotheque."
        ),
        "sonde": "presence lue dans le registre de Playwright, sans lancer de navigateur",
    }


def moteurs() -> dict[str, object]:
    """Les trois moteurs de la matrice, et ce que le banc peut reellement eprouver.

    **Les trois nombres comptent, et ils se lisent** : « verifie sur 1 moteur
    sur 2 automatisables, la matrice en decrit 3 ». « Partiellement verifie » ne
    se lit pas, et laisse croire a une couverture qu'on n'a pas.
    """
    chromium = chromium_complet_status()
    firefox = firefox_status()
    automatisables = [chromium, firefox]
    disponibles = [m for m in automatisables if m["disponible"]]
    return {
        "automatisables": automatisables,
        "acrobat": {
            "moteur": "Acrobat Reader",
            "disponible": False,
            "commande": None,
            "motif": (
                "Ne s'automatise pas ici : tout ce qui le concerne reste documentaire. "
                "Affirmer qu'une capacite marche dans Acrobat au seul motif qu'elle est "
                "dans la specification est precisement ce que la matrice interdit."
            ),
        },
        "verifie_sur": len(disponibles),
        "nombre_automatisables": len(automatisables),
        "moteurs_de_la_matrice": 3,
        "reserve": (
            f"Portabilite eprouvee sur {len(disponibles)} moteur(s) sur "
            f"{len(automatisables)} automatisables ; la matrice en decrit 3."
        ),
    }
