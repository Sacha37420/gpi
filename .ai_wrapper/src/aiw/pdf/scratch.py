"""Espace temporaire du module PDF : une execution par transcription.

Meme mecanique que pour l'analyse et la cartographie -- elle vit dans
`aiw/runs.py` et ne se recopie pas. Ce fichier ne fixe que ce qui distingue ce
temporaire-ci : son erreur metier, la marche a suivre attachee a ses refus, et
le module cite dans les messages.

Une difference de fond avec les deux autres, qui explique sa retention plus
longue : **ce qui vit ici a ete facture a la page**. Une execution d'analyse
perdue se recalcule pour rien ; une transcription perdue se repaie.
"""

from __future__ import annotations

from ..errors import PdfError
from ..runs import (
    RUN_ID_PATTERN,
    RunInfo,
    RunSpace,
    check_run_id,
    count_and_size,
    run_created_at,
)
from ..security.scratch import PDF_SCRATCH_HINT

#: Le module tel qu'il se nomme dans un refus. Trois temporaires cohabitent : un
#: message qui ne dirait pas lequel a ete franchi ferait chercher l'agent.
PDF_ORIGIN = "le module PDF"


def validate_run_id(run_id: str) -> str:
    """Refuse tout ce qui n'a pas la forme d'un identifiant de transcription."""
    return check_run_id(run_id, error=PdfError, hint=PDF_SCRATCH_HINT, origin=PDF_ORIGIN)


class ScratchSpace(RunSpace):
    """Cycle de vie des transcriptions dans leur temporaire."""

    error = PdfError
    hint = PDF_SCRATCH_HINT
    origin = PDF_ORIGIN


__all__ = [
    "PDF_ORIGIN",
    "RUN_ID_PATTERN",
    "RunInfo",
    "ScratchSpace",
    "count_and_size",
    "run_created_at",
    "validate_run_id",
]
