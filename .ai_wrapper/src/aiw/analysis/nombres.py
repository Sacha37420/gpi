"""L'arrondi JSON-sur du module, ecrit une fois.

`regression.py`, `clustering.py` et `pipeline.py` en portaient chacun une copie
identique, ligne a ligne ; seule la precision par defaut differait
(to_do_analysis_refonte.md §3.5). Chacun garde sa precision, pas son code.
"""

from __future__ import annotations

import math
from typing import Any


def arrondir(valeur: Any, chiffres: int) -> float | None:
    """Flottant arrondi, ou `None` pour ce qui n'est pas un nombre fini.

    Un `NaN` ou un infini devient `null` : ce n'est pas du JSON, et une case
    « non calcule » ne doit pas se lire comme un nombre.
    """
    if valeur is None:
        return None
    try:
        resultat = float(valeur)
    except (TypeError, ValueError):
        return None
    if math.isnan(resultat) or math.isinf(resultat):
        return None
    return round(resultat, chiffres)


__all__ = ["arrondir"]
