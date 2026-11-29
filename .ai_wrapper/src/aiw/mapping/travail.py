"""Le dossier de travail cartographique : où il vit, et l'alerte du §4.1.3.

« Le dossier de travail vit donc dans le périmètre autorisé d'aiw... Et le
module alerte quand ce périmètre est à portée des outils natifs : quand le
dossier autorisé est le dossier du projet, ou le contient. »

**Trois états, pas deux** (synthèse, arbitrage n°6) : confirmé sûr (le
service dir et le projet sont disjoints), confirmé dangereux (le service dir
tombe dans le projet), et **indéterminé** (`CLAUDE_PROJECT_DIR` absent — le
point NON VÉRIFIÉ le plus important de toute l'analyse : rien ne prouve que
le serveur `aiw` reçoit cette variable). Seul le premier état place
réellement le dossier de travail dans le périmètre autorisé ; les deux
autres replient sur le temporaire hors périmètre (`mapping_scratch_root()`,
`<AIW_HOME>/mapping`), qui est **strictement additif** : jamais pire que le
régime d'avant, potentiellement mieux.

**Un `Path` nu n'est jamais rendu par ce module** — seulement un gardien
(`WorkspaceGuard` ou `ScratchGuard`, les deux exposant le même `.resolve()`)
sur lequel tout code appelant doit passer pour atteindre le dossier choisi.
Rendre un `Path` obligerait chaque appelant à reconstruire ses propres
sous-chemins à la main, exactement ce que l'invariant n°1 du dépôt interdit.

La racine de repli est `mapping_scratch_root()`, celle que `workspace_status`
affiche. Pendant la construction « à côté » (arbitrage n°1), le nouveau paquet
avait sa propre racine (`<AIW_HOME>/mapping_refonte`) ; les deux paquets
fusionnés, elle n'avait plus de raison d'être et laissait `workspace_status`
annoncer un dossier où rien n'était écrit. Un `mapping_refonte` resté sous
`<AIW_HOME>` d'une version antérieure ne sert plus et peut être supprimé.
"""

from __future__ import annotations

import os
from pathlib import Path

from ..config import mapping_scratch_root
from ..security.paths import WorkspaceGuard
from ..security.scratch import ScratchGuard
from .gardes.chemins import alerte_si_perimetre_contient_projet

#: Nom du dossier de service, dans le périmètre autorisé (si l'état confirmé
#: sûr s'applique) — visible par l'utilisateur, nommé explicitement pour ne
#: pas ressembler à un dossier caché anonyme (coût d'explicabilité signalé
#: par le dossier E, §A.2).
NOM_DOSSIER_SERVICE = ".aiw-mapping-travail"

_ZONE_REPLI = "dossier de travail cartographique (repli hors périmètre)"
_HINT_REPLI = (
    "Ce dossier de travail vit hors du périmètre autorisé parce que le signal qui "
    "permettrait de vérifier sa sûreté dans le périmètre est absent ou défavorable "
    "(voir map_status). Il est confiné comme les temporaires de l'analyse et des "
    "figures, et n'appartient pas à l'utilisateur."
)


def project_dir_depuis_environnement() -> Path | None:
    """`CLAUDE_PROJECT_DIR`, si le processus serveur la reçoit — jamais supposée.

    Premier appel réel, dans ce dépôt, à cette variable depuis `aiw/` lui-même
    (le dossier E a vérifié qu'aucun autre point du paquet ne la lit). Rend
    `None` si elle est absente : c'est l'état « indéterminé », traité comme
    tel par `resoudre_dossier_travail()`, jamais comme un risque confirmé.
    """
    brut = os.environ.get("CLAUDE_PROJECT_DIR")
    if not brut:
        return None
    return Path(brut)


def resoudre_dossier_travail(
    guard: WorkspaceGuard, *, project_dir: Path | None
) -> tuple[WorkspaceGuard | ScratchGuard, str | None]:
    """Le gardien du dossier de travail cartographique, et l'alerte éventuelle.

    Rend `(gardien, alerte)`. `gardien` expose `.resolve(...)`, exactement
    comme `WorkspaceGuard`/`ScratchGuard` partout ailleurs dans le dépôt —
    tout code qui écrit dans le dossier de travail doit passer par lui,
    jamais construire un chemin à la main sur la valeur qu'il rendrait.

    `alerte` est le message à faire remonter (par exemple dans un futur
    `map_status`) si l'état est confirmé dangereux — `None` dans les deux
    autres cas (confirmé sûr, ou indéterminé : ce n'est **pas** la même
    chose qu'une absence de risque, seulement une absence de risque
    *confirmé*).
    """
    candidat = guard.internal_dir(NOM_DOSSIER_SERVICE)
    alerte = alerte_si_perimetre_contient_projet(candidat, project_dir)

    if project_dir is not None and alerte is None:
        return WorkspaceGuard(candidat), None

    repli = ScratchGuard(
        mapping_scratch_root(), guard.root, zone=_ZONE_REPLI, hint=_HINT_REPLI
    )
    return repli, alerte


__all__ = [
    "NOM_DOSSIER_SERVICE",
    "project_dir_depuis_environnement",
    "resoudre_dossier_travail",
]
