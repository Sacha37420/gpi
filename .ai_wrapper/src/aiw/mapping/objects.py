"""Le catalogue ferme des classes `Carte` — ecrit maintenant, peuple plus tard.

Le to_do (§3.5) est explicite : « Pas de `**kwargs`, pas de `setattr`, pas de
construction de classe a l'execution, pas de registre peuple par decorateur
magique. Le catalogue des classes est ecrit et ferme, comme l'est aujourd'hui
le catalogue d'operations. Une classe qui n'y figure pas n'existe pas pour le
MCP. »

Ce module fournit ce catalogue et son mecanisme d'inscription — sur le meme
patron que `aiw.mapping.operations.CATALOG`/`register()`/`operation()` — avant
qu'aucune classe `Carte` reelle n'existe. C'est delibere : le lot 0 livre
l'infrastructure, le lot 1 la peuple. Un catalogue vide n'est pas une
faiblesse du test qui le verifie (voir `tests/test_mapping_refonte_gardes.py`,
garde n2) — c'est le seul moment ou la garde s'ecrit sans se calibrer sur une
entree existante.

**Decision retenue (dossier B, arbitrage implicite tranche par la synthese) :
pas de classe mere `Carte`.** `CarteVecteur` et `CarteRaster` ne partageront
aucun champ metier reel (voir la synthese, §2 «B» et §3 «divergences»). Le
catalogue est donc un **tuple ferme de classes independantes**, au meme
patron que `EXPORT_FORMATS` dans `aiw.mapping.export` : une donnee ecrite, pas
une hierarchie construite pour le confort d'un test.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from ..errors import MappingError

_T = TypeVar("_T", bound=type)

#: Stockage interne, mutable par construction (comme `operations.CATALOG`,
#: qui est un dict mute en place). **Ne pas importer ce nom directement** :
#: `from .objects import _CARTE_CLASSES` capturerait un instantane fige au
#: moment de l'import, avant que les lots suivants n'aient fini de s'inscrire.
#: `carte_classes()` est la seule facade a utiliser.
_CARTE_CLASSES: list[type] = []

#: Noms deja inscrits, pour refuser un doublon sans parcourir la liste a
#: chaque enregistrement.
_NOMS_INSCRITS: set[str] = set()

_HINT = (
    "Le catalogue de classes cartographiques est ferme : une classe absente "
    "de aiw.mapping.objects.carte_classes() n'existe pas pour le MCP."
)


def register_carte_class(classe: _T) -> _T:
    """Inscrit une classe au catalogue ferme. Refuse un doublon de nom.

    Decorateur de classe, sur le meme principe que `operation()` pour le
    catalogue d'operations : la declaration reste juste au-dessus du code
    qu'elle gouverne.
    """
    nom = classe.__name__
    if nom in _NOMS_INSCRITS:
        raise MappingError(f"Classe '{nom}' deja inscrite au catalogue.", hint=_HINT)
    _NOMS_INSCRITS.add(nom)
    _CARTE_CLASSES.append(classe)
    return classe


def carte_classes() -> tuple[type, ...]:
    """Le catalogue ferme, tel qu'il est **au moment de l'appel**.

    Rend un instantane (`tuple`), pas la liste interne : l'appelant ne peut
    pas la muter par effet de bord.
    """
    return tuple(_CARTE_CLASSES)


def garantie(methode: Callable[..., Any]) -> Callable[..., Any]:
    """Marque une methode comme portant une garantie du depot.

    Une methode ainsi marquee est celle dont une sous-classe ne peut pas
    affaiblir le refus sans que la garde n2 (introspection de la hierarchie)
    le detecte : toute redefinition doit appeler `super().<methode>(...)`.
    Ne change rien au comportement d'appel — c'est un marqueur pour
    l'introspection, jamais une decoration fonctionnelle.
    """
    methode.__garantie__ = True  # type: ignore[attr-defined]
    return methode


def est_garantie(methode: Callable[..., Any]) -> bool:
    """Vrai si `methode` a ete marquee par `@garantie`."""
    return bool(getattr(methode, "__garantie__", False))


__all__ = [
    "carte_classes",
    "est_garantie",
    "garantie",
    "register_carte_class",
]
