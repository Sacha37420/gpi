"""Definition des outils MCP.

Chaque module enregistre une famille d'outils sur l'instance FastMCP. C'est ici
-- et nulle part ailleurs -- que le portail de validation est intercale entre
l'apercu produit par un controleur et son application. Une exception, qui n'en
est pas une : les familles a plan (analyse, cartographie, PowerPoint) le font
par `aiw.recettes.service`, parce que la ligne de commande `aiw recette
rejouer` doit passer par la meme fenetre que l'outil, et non par une copie.

L'enregistrement passe par un **greffier** (`_Greffier`) qui note au passage le
nom de chaque outil declare. Ce releve sert au module de signalement, qui refuse
un rapport nommant un outil qui n'existe pas : un signalement citant
`excel_update` la ou l'outil s'appelle `excel_write` envoie un mainteneur
chercher une chose qui n'existe pas. Le releve est pris a l'enregistrement
plutot que recopie dans une liste, precisement pour qu'il ne puisse pas diverger
de ce qui est reellement expose.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..runtime import Runtime
from . import (
    analysis_tools,
    browser_tools,
    command_tools,
    docs_tools,
    excel_tools,
    graphics_tools,
    image_tools,
    issue_tools,
    mapping_tools,
    office_tools,
    pdf_tools,
    pdfdoc_tools,
    powerpoint_tools,
    recette_tools,
    web_tools,
    word_tools,
    workspace_tools,
)


class _Greffier:
    """Relais transparent vers le serveur MCP, qui note les noms declares.

    Il n'intercepte rien d'autre : le decorateur rendu est celui du serveur, la
    fonction enregistree est la fonction d'origine, et tout attribut inconnu est
    delegue. Un greffier qui modifierait quoi que ce soit deviendrait une
    couche de plus a verifier ; celui-ci se contente de regarder passer.
    """

    def __init__(self, mcp: Any) -> None:
        self._mcp = mcp
        self.noms: list[str] = []

    def tool(self, *args: Any, **kwargs: Any) -> Callable[[Any], Any]:
        decorateur = self._mcp.tool(*args, **kwargs)

        def enregistrer(func: Any) -> Any:
            nom = kwargs.get("name") or getattr(func, "__name__", "")
            if nom:
                self.noms.append(str(nom))
            return decorateur(func)

        return enregistrer

    def __getattr__(self, nom: str) -> Any:
        return getattr(self._mcp, nom)


def register_all(mcp: Any, runtime: Runtime) -> tuple[str, ...]:
    """Enregistre les quinze familles et rend les noms d'outils declares."""
    greffier = _Greffier(mcp)
    # La documentation d'abord : elle se lit avant tout le reste, sans dossier
    # autorise, et c'est le repli des clients qui ne lisent pas les Resources.
    docs_tools.register(greffier, runtime)
    workspace_tools.register(greffier, runtime)
    browser_tools.register(greffier, runtime)
    web_tools.register(greffier, runtime)
    excel_tools.register(greffier, runtime)
    word_tools.register(greffier, runtime)
    powerpoint_tools.register(greffier, runtime)
    office_tools.register(greffier, runtime)
    # Transverse aux trois formats, donc voisin d'`office_*` plutot que d'une
    # des trois familles : une image sert Word, PowerPoint et les figures.
    image_tools.register(greffier, runtime)
    pdf_tools.register(greffier, runtime)
    # Voisin de la transcription dans cette liste comme dans la documentation :
    # les deux familles portent des promesses opposees, et les lire l'une apres
    # l'autre vaut mieux que de les separer par cinq autres.
    pdfdoc_tools.register(greffier, runtime)
    command_tools.register(greffier, runtime)
    analysis_tools.register(greffier, runtime)
    mapping_tools.register(greffier, runtime)
    graphics_tools.register(greffier, runtime)
    # Apres les trois familles a plan dont elle rejoue le travail.
    recette_tools.register(greffier, runtime)
    issue_tools.register(greffier, runtime)

    noms = tuple(greffier.noms)
    # Renseigne apres coup, et non pendant : le module de signalement doit
    # connaitre **toutes** les familles, y compris celles enregistrees apres
    # lui. Le controleur est construit paresseusement, il lira cette valeur.
    runtime.tool_names = noms
    return noms


__all__ = ["register_all"]
