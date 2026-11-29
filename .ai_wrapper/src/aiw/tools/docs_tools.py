"""L'outil `docs` : la documentation de la passerelle, pour tout client.

Le meme texte est expose en Resource MCP (`aiw://docs/<slug>`), mais lire une
Resource est une capacite du **client**, et tous ne l'ont pas. Un outil, lui,
s'appelle partout : c'est le chemin de repli, et il rend exactement le meme
texte (`aiw.resources`).

Lecture seule, sans fenetre, et sans dossier autorise : la documentation doit
se lire avant meme qu'un perimetre soit choisi -- c'est souvent elle qui dit
comment le choisir.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from .. import resources
from ..errors import AiwError
from ..runtime import Runtime
from ._common import guarded

Famille = Literal[
    "perimetre",
    "methode",
    "validation",
    "navigateur",
    "web",
    "excel",
    "word",
    "powerpoint",
    "office",
    "pdf",
    "pdfdoc",
    "commandes",
    "analyse",
    "cartographie",
    "figures",
    "recettes",
    "signalement",
]

_NOMS = (
    "Les noms d'outils sont ecrits sans prefixe (`excel_write`) : c'est leur nom "
    "cote serveur. Ton client peut les exposer prefixes (`aiw_excel_write`, "
    "`mcp__aiw__excel_write`)."
)


class DocError(AiwError):
    code = "doc_error"


def register(mcp: Any, runtime: Runtime) -> None:
    @mcp.tool()
    @guarded(runtime, "docs")
    async def docs(
        famille: Annotated[
            Famille | None,
            Field(
                description=(
                    "Documentation a lire. Absent : le sommaire de toutes les "
                    "documentations, avec leur role."
                )
            ),
        ] = None,
        partie: Annotated[
            str,
            Field(
                description=(
                    "Optionnel : un mot du titre d'une section (`## ...`) pour n'en "
                    "lire qu'une. La reponse liste toujours les sections disponibles."
                )
            ),
        ] = "",
    ) -> dict[str, Any]:
        """La documentation de la passerelle. Lecture seule, aucune fenetre.

        **A lire avant d'utiliser une famille pour la premiere fois dans une
        session**, et des qu'un refus ou un resultat t'etonne : les regles de
        chaque famille -- deroule normal, pieges connus, ce qui est refuse et
        pourquoi -- vivent ici, pas dans ton prompt systeme.

        Sans argument : le sommaire. Avec `famille` : le document entier, et la
        liste de ses sections. Avec `partie` en plus : une seule section, pour
        les longs documents (`powerpoint`, `analyse`, `cartographie`).

        Le meme texte est expose en Resource `aiw://docs/<famille>` : si ton
        client sait lire les Resources, les deux chemins se valent.
        """
        if famille is None:
            return {
                "documentations": [
                    {
                        "famille": slug,
                        "nom": nom,
                        "role": description,
                        "resource": f"aiw://docs/{slug}",
                    }
                    for slug, nom, description in resources.CATALOGUE
                ],
                "lire": "docs(famille='<famille>'), ou docs(famille=..., partie='<mot du titre>')",
                "note": _NOMS,
            }

        texte = resources.contenu(famille)
        titres = resources.sections(texte)
        if partie.strip():
            extrait = resources.partie(texte, partie)
            if extrait is None:
                raise DocError(
                    f"Aucune section de `{famille}` ne contient {partie!r} dans son titre.",
                    hint="Sections disponibles : " + " | ".join(titres),
                )
            texte = extrait
        return {
            "famille": famille,
            "resource": f"aiw://docs/{famille}",
            "sections": titres,
            "contenu": texte,
            "note": _NOMS,
        }


__all__ = ["register"]
