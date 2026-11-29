"""Le registre des chantiers construits, en attente d'exécution ou d'abandon.

`map_chantier_construire` (lot 5, seconde moitié) calcule un chantier **en
entier** — sources chargées, étapes exécutées, sortie écrite dans le dossier
de travail — avant qu'aucune fenêtre ne s'ouvre (`chantier.construire()`). Le
résultat (`ChantierConstruit`) doit survivre entre cet appel et
`map_chantier_executer`, qui seul ouvre la fenêtre et écrit chez
l'utilisateur : il faut donc un endroit où le poser entre les deux, adressé
par un identifiant que l'agent recopie.

**Ce que ce module n'est pas** : un temporaire sur disque, une persistance,
un cache avec expiration. C'est une table en mémoire du processus serveur,
au même titre que `DialogApprovalGate._session` (autorisations "pour la
session") — mêmes garanties, mêmes limites :

- elle ne survit pas à un redémarrage du serveur (`get()` sur un identifiant
  disparu renvoie une erreur exploitable, jamais une exception opaque) ;
- **elle n'a pas de purge par ancienneté.** Un chantier construit puis jamais
  exécuté ni abandonné reste en mémoire — avec son `ChantierConstruit`, donc
  ses cartes chargées — jusqu'à l'arrêt du serveur. C'est une limitation
  assumée et documentée (to_do §7, registre du lot 5), pas un oubli : une
  purge par TTL est hors du périmètre de ce tour, et `Runtime.shutdown()`
  vide le registre à l'arrêt (`clear()`, plus bas) pour ne pas laisser une
  exécution abandonnée survivre indéfiniment à un serveur long-vivant sur
  la durée d'un simple redémarrage.

L'identifiant est imprévisible (`secrets.token_hex`, jamais un compteur) :
un chantier encore construit mais pas encore approuvé décrit ce que le
prochain appel va écrire chez l'utilisateur, et un identifiant devinable
permettrait à un tiers de le déclencher à la place de l'agent qui l'a
construit.
"""

from __future__ import annotations

import secrets

from ..errors import MappingError
from .chantier import ChantierConstruit

#: Longueur (en octets, donc deux fois plus de caractères hex) de chaque
#: identifiant — assez large pour que la collision ne soit jamais le mode de
#: défaillance pratique, comme les identifiants déjà générés ailleurs dans le
#: dépôt (jetons de session, identifiants de requête).
_LONGUEUR_ID = 8

_HINT = (
    "Un chantier_id vient de map_chantier_construire, et ne vaut que pour une seule "
    "exécution : rappelle cet outil pour reconstruire un chantier si besoin."
)


class RegistreChantiers:
    """Chantiers déjà construits (`chantier.construire()`), en mémoire du
    processus serveur, entre `map_chantier_construire` et
    `map_chantier_executer`."""

    def __init__(self) -> None:
        self._ouverts: dict[str, ChantierConstruit] = {}

    def enregistrer(self, construit: ChantierConstruit) -> str:
        """Pose `construit` sous un nouvel identifiant imprévisible, le rend."""
        chantier_id = secrets.token_hex(_LONGUEUR_ID)
        while chantier_id in self._ouverts:
            chantier_id = secrets.token_hex(_LONGUEUR_ID)
        self._ouverts[chantier_id] = construit
        return chantier_id

    def get(self, chantier_id: str) -> ChantierConstruit:
        """Le chantier posé sous cet identifiant, ou un refus qui dit pourquoi
        il pourrait être absent — déjà exécuté, jamais construit, ou serveur
        redémarré depuis (le registre ne survit pas à un redémarrage)."""
        construit = self._ouverts.get(chantier_id)
        if construit is None:
            raise MappingError(
                f"Chantier '{chantier_id}' introuvable : il a peut-être déjà été "
                "exécuté (un chantier exécuté est retiré du registre), n'a jamais "
                "existé, ou le serveur a redémarré depuis sa construction.",
                hint=_HINT,
            )
        return construit

    def retirer(self, chantier_id: str) -> None:
        """Retire un chantier du registre — sans effet s'il est déjà absent :
        l'appelant qui vient de l'exécuter n'a pas à vérifier qu'il y était
        encore avant de nettoyer derrière lui."""
        self._ouverts.pop(chantier_id, None)

    def clear(self) -> None:
        """Vide le registre — appelé par `Runtime.shutdown()` : un chantier
        construit mais jamais exécuté ne doit pas survivre indéfiniment à un
        serveur long-vivant (voir la note de tête du module)."""
        self._ouverts.clear()


__all__ = ["RegistreChantiers"]
