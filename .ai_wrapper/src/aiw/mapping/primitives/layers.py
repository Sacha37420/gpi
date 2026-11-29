"""Identifiant de couche : ce qui reste du stockage des couches par execution.

La generation d'avant le chantier ecrivait chaque couche dans le temporaire
d'une execution -- GeoJSON projete, `.meta.json`, manifeste, figures -- et ce
module portait ce stockage. Le chantier (2026-09-24) garde ses cartes en
memoire ou dans son dossier de travail, et n'ecrit que la sortie validee : de
ce module, il ne reste que la validation d'un identifiant de couche, qui sert
toujours a nommer les sorties d'etape.
"""

from __future__ import annotations

import re
from typing import Any

from ...errors import LayerError
from ...names import normalize_identifier

#: Un `layer_id` fabrique des noms de fichiers et se cite dans les messages : il
#: ne peut pas etre libre.
LAYER_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

_LAYER_HINT = (
    "Un identifiant de couche nomme la sortie d'une etape du chantier : minuscules, "
    "chiffres, '_' ou '-', 40 caracteres au plus."
)


def normalize_layer_id(raw: Any, *, defaut: str = "couche") -> str:
    """Valide un identifiant de couche : il sert a fabriquer des noms de fichiers."""
    nom = normalize_identifier(raw or defaut, fallback=defaut)
    if not LAYER_ID_PATTERN.match(nom):
        raise LayerError(
            f"Identifiant de couche invalide : {raw!r}. Attendu : minuscules, chiffres, "
            "'_' ou '-', 40 caracteres au plus.",
            hint=_LAYER_HINT,
        )
    return nom


__all__ = ["LAYER_ID_PATTERN", "normalize_layer_id"]
