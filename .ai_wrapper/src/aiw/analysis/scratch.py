"""Espace de travail temporaire du module d'analyse : executions et purge.

Une **execution** est un sous-dossier de la racine du temporaire, designe par
un `run_id`. Tout ce qu'une analyse produit avant son rapport final y vit :
jeu normalise, figures, journaux de recherche.

La mecanique elle-meme -- forme du `run_id`, date lisible sur le nom du dossier,
inventaire, purges -- vit dans `aiw/runs.py` : le module cartographique en a
besoin a l'identique, et deux copies auraient fini par diverger. Ce fichier ne
fixe que ce qui distingue ce temporaire-ci : son erreur metier, la marche a
suivre attachee a ses refus, et le module cite dans les messages.
"""

from __future__ import annotations

from ..errors import AnalysisError
from ..runs import (
    RUN_ID_PATTERN,
    RunInfo,
    RunSpace,
    check_run_id,
    count_and_size,
    run_created_at,
)
from ..security.scratch import SCRATCH_HINT

#: Le module tel qu'il se nomme dans un refus. Deux temporaires cohabitent : un
#: message qui ne dirait pas lequel a ete franchi ferait chercher l'agent.
ANALYSIS_ORIGIN = "le module d'analyse"


def validate_run_id(run_id: str) -> str:
    """Refuse tout ce qui n'a pas la forme d'un identifiant d'execution d'analyse."""
    return check_run_id(run_id, error=AnalysisError, hint=SCRATCH_HINT, origin=ANALYSIS_ORIGIN)


class ScratchSpace(RunSpace):
    """Cycle de vie des executions d'analyse dans leur temporaire."""

    error = AnalysisError
    hint = SCRATCH_HINT
    origin = ANALYSIS_ORIGIN


__all__ = [
    "RUN_ID_PATTERN",
    "ANALYSIS_ORIGIN",
    "RunInfo",
    "ScratchSpace",
    "count_and_size",
    "run_created_at",
    "validate_run_id",
]
