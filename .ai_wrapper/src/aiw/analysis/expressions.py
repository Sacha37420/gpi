"""Expressions `derive` : le vocabulaire de l'analyse sur la grammaire commune.

La grammaire elle-meme -- liste blanche de noeuds, verification avant toute
evaluation, parcours explicite sans `eval` -- vit dans `aiw/expressions.py`,
partagee avec le module cartographique, qui en a exactement le meme besoin pour
ses filtres et ses champs calcules. Deux copies d'une liste blanche auraient fini
par diverger, et une divergence sur une liste blanche ne se voit pas : elle se
lit dans ce qui a reussi a passer.

Ce fichier ne fixe que ce qui appartient a l'analyse : son erreur metier
(`DatasetError`, que l'agent reconnait a son code) et le mot par lequel elle
nomme une expression. Les messages de refus restent mot pour mot ceux que les
outils d'analyse rendaient deja.
"""

from __future__ import annotations

import ast
from collections.abc import Sequence
from typing import Any

from ..errors import DatasetError
from ..expressions import ALLOWED_FUNCTIONS, Dialect
from ..expressions import evaluate_expression as _evaluate
from ..expressions import validate_expression as _validate

#: Le vocabulaire de l'analyse : « Expression derive refusee : ... ».
DERIVE = Dialect(error=DatasetError, label="derive")


def validate_expression(expr: str, columns: Sequence[str]) -> ast.Expression:
    """Analyse `expr` et refuse tout ce qui sort de la grammaire.

    Renvoie l'arbre verifie. Aucune valeur n'est calculee ici : c'est ce qui
    permet d'affirmer qu'une expression refusee n'a jamais rien execute.
    """
    return _validate(expr, columns, dialect=DERIVE)


def evaluate_expression(expr: str, frame: Any) -> Any:
    """Verifie puis evalue `expr` sur les colonnes de `frame`.

    L'ordre compte : `validate_expression` d'abord, toujours.
    """
    return _evaluate(expr, frame, dialect=DERIVE)


__all__ = ["ALLOWED_FUNCTIONS", "DERIVE", "evaluate_expression", "validate_expression"]
