"""Outils des recettes : lister ce qui a ete enregistre, rejouer un travail.

Une recette est ecrite a chaque execution validee d'un plan d'analyse, d'un
chantier cartographique ou d'un plan PowerPoint. L'utilisateur la rejoue sans
agent (`aiw recette rejouer`) ; ces outils donnent le meme geste a l'agent,
pour qu'il **rejoue** un travail deja valide au lieu de le reconstruire de
memoire -- ce qui serait exactement la derive que la recette evite.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from pydantic import Field

from ..recettes import service as recettes
from ..runtime import Runtime
from ._common import guarded


def register(mcp: Any, runtime: Runtime) -> None:
    @mcp.tool()
    @guarded(runtime, "recette_lister")
    async def recette_lister() -> dict[str, Any]:
        """Les recettes enregistrees dans le dossier autorise. Lecture seule.

        Rend pour chacune son chemin, sa famille, la sortie qu'elle ecrit et
        ses sources nommees -- les noms a passer a `recette_rejouer` pour
        rejouer sur d'autres fichiers. Une recette illisible figure dans la
        liste avec son erreur, sans l'interrompre.

        A appeler AVANT de refaire un travail que l'utilisateur decrit comme
        deja fait (« refais le rapport de mars sur avril ») : s'il existe une
        recette, c'est elle qui se rejoue.
        """
        return await asyncio.to_thread(recettes.lister, runtime)

    @mcp.tool()
    @guarded(runtime, "recette_rejouer")
    async def recette_rejouer(
        chemin: Annotated[
            str,
            Field(
                description=(
                    "Recette a rejouer, relative au dossier autorise "
                    "(ex. 'recettes/bilan.analyse.recette.json')."
                )
            ),
        ],
        sources: Annotated[
            dict[str, str] | None,
            Field(
                description=(
                    "Facultatif : sources a remplacer, {nom de la source: nouveau chemin "
                    "relatif au dossier autorise}. Les noms sont ceux que rend "
                    "recette_lister."
                )
            ),
        ] = None,
        sortie: Annotated[
            str | None,
            Field(
                description=(
                    "Facultatif : autre fichier de sortie, relatif au dossier autorise, "
                    "de meme extension que celle de la recette."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Rejoue une recette : reconstruit le plan, puis l'ecrit. **Demande une validation.**

        Le plan est **reconstruit** depuis la declaration enregistree -- les
        sources sont relues, chaque etape recalculee -- puis soumis a UNE
        fenetre, la meme que l'outil d'execution de la famille, qui dit en plus
        quelle recette est rejouee et ce qui a change dans les sources depuis
        son enregistrement. Annonce l'appel avant de le faire.

        Refus possibles, a rapporter tels quels :

        - `recette_error` : recette illisible, chemin absolu ou hors du
          dossier, source inconnue, ou plan qui ne se reconstruit plus (le
          message porte alors le code et le message de la famille : colonne
          disparue, source absente...) ;
        - `approval_denied`, `approval_expired`, `approval_unavailable` :
          comme partout, trois situations differentes.

        Le rejeu n'ecrit pas de nouvelle recette et ne modifie pas celle-ci.
        Un plan construit pour le rejeu et non ecrit est abandonne : rejouer de
        nouveau reconstruit tout.
        """
        return await recettes.rejouer(
            runtime, chemin, sources=sources, sortie=sortie, origine="recette_rejouer"
        )
