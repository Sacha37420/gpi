"""Espace de travail temporaire des PDF fabriques : executions et purge.

Une **execution** est un sous-dossier de la racine du temporaire, designe par un
`run_id`. Tout ce que la chaine produit avant son export y vit : le document en
cours, ses versions intermediaires, les captures du banc de portabilite et les
metadonnees de lignee.

La mecanique elle-meme -- forme du `run_id`, date lisible sur le nom du dossier,
inventaire, purges -- vit dans `aiw/runs.py`, partagee avec l'analyse, la
cartographie et les figures. Ce fichier ne fixe que ce qui distingue ce
temporaire-ci : son erreur metier, la marche a suivre attachee a ses refus, et
le module cite dans les messages.

**Les cinq temporaires s'ignorent.** Aucun chemin de ce module ne se resout dans
`<AIW_HOME>/analysis`, `<AIW_HOME>/mapping`, `<AIW_HOME>/pdf` ni
`<AIW_HOME>/graphics`, ni l'inverse. Le voisinage avec le cache des
transcriptions merite d'etre nomme : `<AIW_HOME>/pdf` est un prefixe de chaine
de `<AIW_HOME>/pdfdoc`, mais le confinement compare des **composants** de
chemin, pas des prefixes -- les deux zones restent donc disjointes, et un refus
dit toujours laquelle vient d'etre franchie.

**Une particularite, et elle est deliberee** : ce temporaire n'est pas purge
apres l'export. Une carte est le bout d'une chaine ; un jeu de documents se
produit en serie pour un meme dossier -- un rapport, ses annexes, deux variantes
d'un formulaire -- et deposer le troisieme sur douze ne dit rien des neuf
autres. C'est la retention qui reprend la place, ou `pdfdoc_scratch_purge`.
"""

from __future__ import annotations

from ..errors import PdfDocError
from ..runs import (
    RUN_ID_PATTERN,
    RunInfo,
    RunSpace,
    check_run_id,
    count_and_size,
    run_created_at,
)
from ..security.scratch import PDFDOC_SCRATCH_HINT

#: Le module tel qu'il se nomme dans un refus. Cinq temporaires cohabitent, et
#: deux d'entre eux portent « pdf » dans leur nom : un message qui ne dirait pas
#: lequel a ete franchi enverrait l'agent chercher une cle d'API pour un
#: probleme de chemin.
PDFDOC_ORIGIN = "le module de fabrication de PDF"


def validate_run_id(run_id: str) -> str:
    """Refuse tout ce qui n'a pas la forme d'un identifiant d'execution."""
    return check_run_id(
        run_id, error=PdfDocError, hint=PDFDOC_SCRATCH_HINT, origin=PDFDOC_ORIGIN
    )


class ScratchSpace(RunSpace):
    """Cycle de vie des executions de fabrication dans leur temporaire."""

    error = PdfDocError
    hint = PDFDOC_SCRATCH_HINT
    origin = PDFDOC_ORIGIN


__all__ = [
    "PDFDOC_ORIGIN",
    "RUN_ID_PATTERN",
    "RunInfo",
    "ScratchSpace",
    "count_and_size",
    "run_created_at",
    "validate_run_id",
]
