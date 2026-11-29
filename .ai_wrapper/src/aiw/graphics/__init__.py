"""Calcul pur du module de figures.

Ce paquet ne connait ni le serveur MCP, ni le portail de validation, ni le
`Runtime`. Il recoit des chemins deja rendus par un gardien et des dataclasses
de configuration -- exactement comme `aiw/analysis/` et `aiw/mapping/`, dont il
est la troisieme declinaison : memes gardiens, meme temporaire hors zone
utilisateur, meme unique ecriture validee en bout de chaine.

**Les trois familles se degradent separement**, et c'est ce qui distingue ce
module des deux autres :

* les **logigrammes** et les **frises** n'exigent rien du tout. Ils sont du SVG
  ecrit ici, avec la bibliotheque standard : ils fonctionnent sur une passerelle
  ou aucun extra n'est installe ;
* les **graphiques de donnees** exigent `plotly`, deja tire par les extras
  `[analysis]` et `[mapping]` ;
* le **rendu PNG** exige le binaire chromium de Playwright. Playwright est une
  dependance socle du depot, mais son navigateur s'installe a part, et il n'est
  pas garanti present.

Refuser tout le module parce que l'un des trois manque cacherait les deux
autres. `figure_status` est le seul endroit ou l'absence est constatee, et il
dit laquelle.

La regle qui prime sur toutes les autres vaut pour tout ce qui sera ecrit ici :
**une figure n'est pas un resultat, et elle dit toujours d'ou viennent ses
nombres.** Sa premiere moitie se tient par une absence -- ce paquet n'importe ni
numpy, ni pandas, ni scipy, ni scikit-learn, et un test echoue s'il le fait :
un module qui ne peut pas ajuster ne proposera pas d'ajuster. Sa seconde moitie
se tient par la forme des signatures, et non par une consigne dans une
docstring, qui se contourne.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from ..optional_deps import missing_distributions, require_extra
from .scratch import GRAPHICS_ORIGIN, RUN_ID_PATTERN, RunInfo, ScratchSpace

#: (module importable, nom de distribution a installer). Seuls les graphiques de
#: donnees en dependent : les deux autres familles s'en passent entierement.
CHART_DEPENDENCIES: tuple[tuple[str, str], ...] = (("plotly", "plotly"),)

#: Le pilote Playwright. Il est au socle du depot -- le navigateur valide s'en
#: sert -- mais on ne suppose pas sa presence : une installation partielle doit
#: se raconter plutot que d'echouer a la premiere capture.
RENDER_DEPENDENCIES: tuple[tuple[str, str], ...] = (("playwright", "playwright"),)

#: Commande exacte a donner a l'utilisateur, depuis le depot ai_wrapper.
INSTALL_COMMAND = 'pip install -e ".[graphics]"'

#: Le navigateur ne s'installe pas par `pip` : c'est une commande a part, et
#: c'est la panne la plus courante d'un poste ou le reste fonctionne.
CHROMIUM_INSTALL_COMMAND = "python -m playwright install chromium"

#: Prefixes des dossiers deposes par `playwright install chromium` dans son
#: registre. Deux entrees, et les deux comptent : depuis Playwright 1.49, une
#: installation minimale ne pose que la coquille headless, qui suffit largement
#: ici -- ce module ne montre jamais de fenetre.
_CHROMIUM_PREFIXES: tuple[str, ...] = ("chromium-", "chromium_headless_shell-")


def missing_chart_dependencies() -> list[str]:
    """Noms de distribution des bibliotheques de graphiques absentes."""
    return missing_distributions(CHART_DEPENDENCIES)


def charts_available() -> bool:
    """Vrai si `figure_chart` peut reellement tracer."""
    return not missing_chart_dependencies()


def require_chart_deps() -> None:
    """Verifie la dependance des graphiques, separement du reste du module.

    Le decoupage compte : sans `plotly`, les logigrammes et les frises
    continuent de se dessiner, de se rendre et de s'exporter. Refuser
    l'ensemble cacherait ce qui marche, et `figure_status` ne pourrait plus le
    dire.
    """
    require_extra(
        missing_chart_dependencies(),
        module_label="Les graphiques de donnees",
        install_command=INSTALL_COMMAND,
        others=(
            "Les logigrammes et les frises fonctionnent sans, et les autres familles "
            "d'outils aussi."
        ),
    )


def missing_render_dependencies() -> list[str]:
    """Noms de distribution des bibliotheques de rendu absentes."""
    return missing_distributions(RENDER_DEPENDENCIES)


def browsers_root() -> Path:
    """Registre ou Playwright depose ses navigateurs, sans rien importer.

    `PLAYWRIGHT_BROWSERS_PATH` prime, comme pour Playwright lui-meme ; sinon le
    chemin par defaut du systeme. Le lire plutot que de le supposer evite de
    declarer chromium absent sur un poste ou l'administrateur a deplace le
    registre -- cas courant en entreprise, ou le profil utilisateur est
    itinerant.
    """
    impose = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if impose:
        return Path(impose).expanduser()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        racine = Path(base) if base else Path.home() / "AppData" / "Local"
        return racine / "ms-playwright"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    return Path.home() / ".cache" / "ms-playwright"


def chromium_status() -> dict[str, object]:
    """Ce qu'on peut dire du navigateur de rendu **sans le lancer**.

    Une sonde du registre, et elle s'annonce comme telle. Lancer un navigateur
    pour repondre a « es-tu disponible ? » couterait une seconde et un processus
    a chaque appel de `figure_status`, qui est justement l'outil qu'on appelle
    en premier et souvent.

    La sonde peut se tromper dans un seul sens -- annoncer present un navigateur
    installe puis casse -- et c'est le sens acceptable : la tentative de rendu
    echouera alors avec un message qui nomme la commande d'installation. Elle ne
    peut pas se tromper dans l'autre : un registre vide veut bien dire qu'aucun
    `playwright install` n'a eu lieu.
    """
    registre = browsers_root()
    installes: list[str] = []
    if registre.is_dir():
        try:
            installes = sorted(
                child.name
                for child in registre.iterdir()
                if child.is_dir() and child.name.startswith(_CHROMIUM_PREFIXES)
            )
        except OSError:
            # Registre illisible : la sonde ne doit jamais faire echouer l'etat.
            installes = []
    return {
        "registre": str(registre),
        "chromium": bool(installes),
        "versions": installes,
        "install_command": CHROMIUM_INSTALL_COMMAND,
        "sonde": (
            "presence lue dans le registre de Playwright, sans lancer de navigateur"
        ),
    }


def chromium_available() -> bool:
    """Vrai si un chromium parait installe dans le registre de Playwright."""
    return bool(chromium_status()["chromium"])


__all__ = [
    "CHART_DEPENDENCIES",
    "CHROMIUM_INSTALL_COMMAND",
    "GRAPHICS_ORIGIN",
    "INSTALL_COMMAND",
    "RENDER_DEPENDENCIES",
    "RUN_ID_PATTERN",
    "RunInfo",
    "ScratchSpace",
    "browsers_root",
    "charts_available",
    "chromium_available",
    "chromium_status",
    "missing_chart_dependencies",
    "missing_render_dependencies",
    "require_chart_deps",
]
