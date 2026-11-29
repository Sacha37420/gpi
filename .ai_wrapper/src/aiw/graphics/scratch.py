"""Espace de travail temporaire du module de figures : executions et purge.

Une **execution** est un sous-dossier de la racine du temporaire, designe par un
`run_id`. Tout ce que la chaine graphique produit avant son export y vit : les
SVG, les specifications de figure, les pages HTML, les images rendues et les
metadonnees de lignee.

La mecanique elle-meme -- forme du `run_id`, date lisible sur le nom du dossier,
inventaire, purges -- vit dans `aiw/runs.py`, partagee avec l'analyse et la
cartographie. Ce fichier ne fixe que ce qui distingue ce temporaire-ci : son
erreur metier, la marche a suivre attachee a ses refus, et le module cite dans
les messages.

**Les cinq temporaires s'ignorent.** Aucun chemin de ce module ne se resout
dans `<AIW_HOME>/analysis`, `<AIW_HOME>/mapping`, `<AIW_HOME>/pdf` ni
`<AIW_HOME>/pdfdoc`, ni l'inverse : une serie produite par une analyse rejoint
une figure en passant par
le dossier autorise -- donc sous le regard de l'utilisateur, comme toute donnee
qui change de mains.

**Une particularite, et elle est deliberee** : ce temporaire n'est pas purge
apres son geste de sortie. Une carte est le bout d'une chaine ; un jeu de
figures se produit en serie pour un meme document, et exporter la troisieme
figure sur douze ne doit pas emporter les neuf autres.
"""

from __future__ import annotations

from ..errors import GraphicsError
from ..runs import (
    RUN_ID_PATTERN,
    RunInfo,
    RunSpace,
    check_run_id,
    count_and_size,
    run_created_at,
)
from ..security.scratch import GRAPHICS_SCRATCH_HINT

#: Le module tel qu'il se nomme dans un refus. Cinq temporaires cohabitent : un
#: message qui ne dirait pas lequel a ete franchi ferait chercher l'agent.
GRAPHICS_ORIGIN = "le module de figures"


def validate_run_id(run_id: str) -> str:
    """Refuse tout ce qui n'a pas la forme d'un identifiant d'execution graphique."""
    return check_run_id(
        run_id, error=GraphicsError, hint=GRAPHICS_SCRATCH_HINT, origin=GRAPHICS_ORIGIN
    )


class ScratchSpace(RunSpace):
    """Cycle de vie des executions graphiques dans leur temporaire."""

    error = GraphicsError
    hint = GRAPHICS_SCRATCH_HINT
    origin = GRAPHICS_ORIGIN


__all__ = [
    "GRAPHICS_ORIGIN",
    "RUN_ID_PATTERN",
    "RunInfo",
    "ScratchSpace",
    "count_and_size",
    "run_created_at",
    "validate_run_id",
]
