"""Shim de compatibilité `drf_yasg`.

Le code pyabcd décore ses vues avec `@swagger_auto_schema(...)` et construit des
schémas via `drf_yasg.openapi.*` (hérité de l'ancienne stack). Or le cadriciel a
retiré `drf-yasg` (incompatible Django 6) au profit de **drf-spectacular**
(cf `backend/requirements.txt` et `SPECTACULAR_SETTINGS` dans `settings.py`).

Réécrire les ~67 fichiers d'endpoints (635 `openapi.Schema`, etc.) vers
`drf_spectacular` serait massif et risqué. Ce package fournit donc un shim :
- `swagger_auto_schema` devient un décorateur **no-op** (il renvoie la vue inchangée) ;
- `openapi.*` fournit des classes/constantes permissives.

La documentation OpenAPI reste générée par **drf-spectacular** (qui introspecte les
`@api_view`), simplement sans les métadonnées manuelles des anciens décorateurs.

Migration cible (non bloquante) : remplacer progressivement `swagger_auto_schema`
par `drf_spectacular.utils.extend_schema` et supprimer ce shim.
"""

from . import openapi  # noqa: F401
from .utils import swagger_auto_schema  # noqa: F401

__all__ = ["openapi", "swagger_auto_schema"]
