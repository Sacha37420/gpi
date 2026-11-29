"""Plomberie commune aux controleurs qui calculent : bornage des reponses.

L'analyse de donnees et la cartographie rendent des reponses de taille tres
variable -- des milliers de fichiers, de modeles ou de couches. Les deux ont donc
besoin de la meme discipline, et elle est ecrite ici une fois : une reponse
d'outil qui noie le contexte de l'agent lui coute plus qu'elle ne lui apprend.
"""

from __future__ import annotations

import json
from typing import Any


def bound_result(payload: dict[str, Any], max_chars: int) -> dict[str, Any]:
    """Ramene une reponse d'outil sous `max_chars` caracteres de JSON.

    On tronque la plus longue liste de la reponse, en disant dans `warnings` ce
    qui a ete coupe et comment voir le reste : une troncature silencieuse ferait
    croire a l'agent qu'il a tout vu.
    """
    if max_chars <= 0 or len(json.dumps(payload, ensure_ascii=False)) <= max_chars:
        return payload

    result = dict(payload)
    warnings = list(result.get("warnings") or [])
    coupes: dict[str, int] = {}

    while len(json.dumps(result, ensure_ascii=False)) > max_chars:
        # `warnings` est exclu : c'est la liste qui *explique* la troncature, la
        # couper reviendrait a tronquer sans le dire.
        cle = max(
            (k for k, v in result.items() if k != "warnings" and isinstance(v, list) and v),
            key=lambda k: len(json.dumps(result[k], ensure_ascii=False)),
            default=None,
        )
        if cle is None:
            break
        garde = len(result[cle]) // 2
        coupes[cle] = coupes.get(cle, 0) + len(result[cle]) - garde
        result[cle] = result[cle][:garde]
        result["warnings"] = warnings + [
            f"'{nom}' tronque : {nombre} entree(s) retirees pour tenir dans les "
            f"{max_chars} caracteres de reponse autorises."
            for nom, nombre in sorted(coupes.items())
        ]

    if coupes:
        result["truncated"] = True
    return result


__all__ = ["bound_result"]
