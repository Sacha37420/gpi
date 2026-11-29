"""Le registre des plans d'analyse construits, en attente d'execution ou d'abandon.

Meme mecanique que `aiw/mapping/chantiers_ouverts.py`, **repliquee et non
partagee** (to_do_analysis_refonte.md §2.6) : un identifiant imprevisible
d'une famille ne doit pas pouvoir declencher l'autre. Une table en memoire du
processus serveur, avec les memes limites :

- elle ne survit pas a un redemarrage (`get()` sur un identifiant disparu rend
  une erreur exploitable) ;
- **elle n'a pas de purge par anciennete** -- limitation assumee.
  `Runtime.shutdown()` la vide, et `executer()` retire le plan qu'il ecrit.

Le profil de risque differe de celui d'un chantier oublie : un plan peut avoir
evalue des milliers de modeles. C'est pourquoi `PlanConstruit` ne garde que le
document rendu et la structure canonique, jamais les objets-resultats.

L'identifiant est imprevisible (`secrets.token_hex`) : un plan construit mais
pas encore approuve decrit ce que le prochain appel ecrira chez l'utilisateur.
"""

from __future__ import annotations

import secrets

from ..errors import AnalysisError
from .plan import PlanConstruit

_LONGUEUR_ID = 8

_HINT = (
    "Un plan_id vient de analysis_plan_construire, et ne vaut que pour une seule "
    "execution : rappelle cet outil pour reconstruire le plan si besoin."
)


class RegistrePlans:
    """Plans deja construits, entre `analysis_plan_construire` et
    `analysis_plan_executer`."""

    def __init__(self) -> None:
        self._ouverts: dict[str, PlanConstruit] = {}

    def enregistrer(self, construit: PlanConstruit) -> str:
        """Pose `construit` sous un nouvel identifiant imprevisible, le rend."""
        plan_id = secrets.token_hex(_LONGUEUR_ID)
        while plan_id in self._ouverts:
            plan_id = secrets.token_hex(_LONGUEUR_ID)
        self._ouverts[plan_id] = construit
        return plan_id

    def get(self, plan_id: str) -> PlanConstruit:
        """Le plan pose sous cet identifiant, ou un refus qui dit pourquoi il
        pourrait etre absent."""
        construit = self._ouverts.get(plan_id) if isinstance(plan_id, str) else None
        if construit is None:
            raise AnalysisError(
                f"Plan d'analyse '{plan_id}' introuvable : il a peut-etre deja ete execute "
                "(un plan execute est retire du registre), n'a jamais existe, ou le serveur "
                "a redemarre depuis sa construction.",
                hint=_HINT,
            )
        return construit

    def retirer(self, plan_id: str) -> None:
        """Retire un plan -- sans effet s'il est deja absent."""
        self._ouverts.pop(plan_id, None)

    def clear(self) -> None:
        """Vide le registre -- appele par `Runtime.shutdown()`."""
        self._ouverts.clear()

    def __len__(self) -> int:
        return len(self._ouverts)


__all__ = ["RegistrePlans"]
