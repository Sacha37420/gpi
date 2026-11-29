"""Garde n4 (to_do §2.2) : le graphe execute est celui qui a ete affiche.

« Le graphe porte une empreinte calculee au moment de l'affichage, recomparee
avant execution. Une etape ajoutee entre les deux fait echouer l'execution,
pas passer. »

Le dossier A (synthese, §2.2) avait mesure que ce mecanisme **n'existait pas**
dans la generation precedente : `map_plan_run`, retire depuis, construisait son
`Preview` avec `digest=None` en dur, la garantie etant purement structurelle
(aucun outil ne permettait de modifier un plan deja cree). Ce module fournit le
mecanisme reutilisable, sur le modele de `file_digest()`
(`controllers/excel.py`) deja employe pour Excel/Word/PowerPoint/figures --
adapte ici a une **structure**, puisqu'au moment de l'affichage du chantier
aucun fichier cible n'existe encore pour en prendre l'empreinte.

**A cablar au lot 5** (le chantier lui-meme n'existe pas avant), sur la
structure canonique complete qui alimente a la fois le texte affiche et
l'execution -- jamais une reconstruction separee (interdit n9 : « le graphe
affiche est celui qui sera execute »).

La mecanique elle-meme vit dans `aiw/empreinte.py` depuis que le plan
d'analyse en a besoin a l'identique (to_do_analysis_refonte.md §2.7) : ce
module n'en garde que la liaison a `MappingError`, pour qu'un refus cote carte
reste une erreur cartographique.
"""

from __future__ import annotations

from typing import Any

from ...empreinte import empreinte_structure
from ...empreinte import verifier_empreinte as _verifier
from ...errors import MappingError

_HINT = (
    "Le chantier a change entre son affichage et son execution : une etape a ete "
    "ajoutee, retiree ou modifiee apres que la fenetre de validation a montre le "
    "graphe. Rejoue la construction du chantier et fais-le revalider."
)


def verifier_empreinte(structure: Any, empreinte_attendue: str) -> None:
    """Recalcule l'empreinte de `structure` et la compare a celle affichee.

    Leve `MappingError` sur toute divergence -- **jamais** un avertissement :
    c'est la garde n4 elle-meme, pas une aide au diagnostic. L'appelant ne
    doit pas pouvoir continuer sur un chantier dont la structure a change.
    """
    _verifier(
        structure, empreinte_attendue, error=MappingError, quoi="chantier", hint=_HINT
    )


__all__ = ["empreinte_structure", "verifier_empreinte"]
