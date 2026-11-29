"""Les declarations en attente d'execution, pour en faire une recette.

Entre la construction d'un plan et son execution, le registre de chaque
famille garde le plan **construit** -- un rapport rendu, des cartes chargees,
des etapes simulees. Aucun ne garde la declaration qui l'a produit, et c'est
elle, pas le resultat, qui se rejoue. Ce registre-ci la garde a cote, sous la
meme cle `(famille, identifiant)`.

Meme duree de vie que les registres de famille : en memoire, vide a l'arret et
a chaque changement de dossier autorise (voir `Runtime.set_workspace`). Une
declaration ecrite contre l'ancien dossier ne doit pas devenir une recette du
nouveau.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class DeclarationEnAttente:
    #: Declaration normalisee : chaque chemin relatif au dossier autorise.
    declaration: dict[str, Any]
    #: Empreinte du plan construit et empreinte de chaque source lue.
    controle: dict[str, Any] = field(default_factory=dict)


class RegistreDeclarations:
    def __init__(self) -> None:
        self._en_attente: dict[tuple[str, str], DeclarationEnAttente] = {}

    def poser(self, famille: str, ident: str, attente: DeclarationEnAttente) -> None:
        """Pose ou remplace : un identifiant reutilise (les plans PowerPoint
        tournent sur `pp01`...`pp99`) porte la declaration de son dernier plan."""
        self._en_attente[(famille, ident)] = attente

    def obtenir(self, famille: str, ident: str) -> DeclarationEnAttente | None:
        return self._en_attente.get((famille, ident))

    def retirer(self, famille: str, ident: str) -> None:
        self._en_attente.pop((famille, ident), None)

    def clear(self) -> None:
        self._en_attente.clear()

    def __len__(self) -> int:
        return len(self._en_attente)


__all__ = ["DeclarationEnAttente", "RegistreDeclarations"]
