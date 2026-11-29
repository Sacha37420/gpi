"""Empreinte anti-rejeu d'une structure affichee, partagee par deux familles.

Le chantier cartographique (`aiw.mapping.chantier`) et le plan d'analyse
(`aiw.analysis.plan`) suivent le meme contrat : une structure canonique unique
nourrit a la fois le texte montre a l'utilisateur et une empreinte, recomparee
avant toute ecriture. Une divergence entre les deux fait echouer l'execution,
jamais passer.

La mecanique vit ici une fois, comme celle des executions datees vit dans
`aiw/runs.py` : deux copies auraient fini par diverger. Elle est parametree par
le type d'erreur (`error: type[AiwError]`) pour que chaque famille garde sa
propre surface d'erreur -- un refus d'empreinte cote analyse ne doit pas
remonter comme une `MappingError`.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from .errors import AiwError


def json_sur(valeur: Any) -> Any:
    """Coercition defensive vers des types JSON natifs.

    `empreinte_structure()` appelle `json.dumps` sans `default=` : un scalaire
    numpy ou un `Path` glisse dans une structure ferait echouer l'empreinte,
    jamais le calcul lui-meme. Les producteurs castent deja en types natifs
    dans l'immense majorite des cas ; cette fonction est le filet.
    """
    if isinstance(valeur, dict):
        return {str(cle): json_sur(v) for cle, v in valeur.items()}
    if isinstance(valeur, list | tuple):
        return [json_sur(v) for v in valeur]
    if isinstance(valeur, float) and not math.isfinite(valeur):
        # `NaN` n'est pas du JSON : une case « non calculee » se dit `null`.
        return None
    if isinstance(valeur, str | int | float | bool) or valeur is None:
        return valeur
    item = getattr(valeur, "item", None)
    if callable(item):
        try:
            return json_sur(item())
        except (TypeError, ValueError):
            pass
    return str(valeur)


def empreinte_structure(structure: Any) -> str:
    """Empreinte sha256 (16 caracteres hex, comme `file_digest()`) d'une
    structure serialisable en JSON.

    La serialisation est **canonique** : cles triees, separateurs sans
    espace, `ensure_ascii=False` -- deux appels sur la meme structure logique
    rendent toujours la meme empreinte, quel que soit l'ordre dans lequel les
    champs ont ete construits en memoire.
    """
    canonique = json.dumps(structure, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonique.encode("utf-8")).hexdigest()[:16]


def verifier_empreinte(
    structure: Any,
    empreinte_attendue: str,
    *,
    error: type[AiwError],
    quoi: str,
    hint: str | None,
) -> None:
    """Recalcule l'empreinte de `structure` et la compare a celle affichee.

    Leve `error` sur toute divergence -- **jamais** un avertissement : c'est la
    garde elle-meme, pas une aide au diagnostic. `quoi` nomme ce qui est
    verifie dans le message (« chantier », « plan d'analyse »).
    """
    obtenue = empreinte_structure(structure)
    if obtenue != empreinte_attendue:
        raise error(
            f"Empreinte de {quoi} invalide : attendue {empreinte_attendue}, obtenue {obtenue}.",
            hint=hint,
        )


__all__ = ["empreinte_structure", "json_sur", "verifier_empreinte"]
