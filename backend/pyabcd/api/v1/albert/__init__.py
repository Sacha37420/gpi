"""
Couche d'appel à l'API Albert — la plateforme d'inférence de la DINUM.

Albert API (https://albert.api.etalab.gouv.fr) est portée par la Direction
interministérielle du numérique ; son logiciel est publié sous licence MIT
(dépôt `etalab-ia/opengaterag`). Elle expose, sous une clé en `Bearer` :

- `/v1/chat/completions` — génération, compatible OpenAI, **sortie
  structurée par schéma JSON** comprise ;
- `/v1/embeddings`, `/v1/rerank` — vecteurs et reclassement ;
- `/v1/collections`, `/v1/documents`, `/v1/search` — un index documentaire ;
- `/v1/ocr` — OCR, avec extraction structurée dans le même appel ;
- `/v1/audio/transcriptions` — transcription, diarisation comprise ;
- `/v1/models`, `/v1/me`, `/v1/usage`, `/health` — catalogue, droits,
  consommation, état.

**Organisation de la couche.** `client` est la seule porte de sortie : il
porte la clé, les délais, la politique de reprise et la trace. Au-dessus,
une famille par usage — `completions`, `rag`, `ocr` — qui ne manipulent que
des dictionnaires. À côté, deux modules de garantie : `json_guard` vérifie la
forme d'une réponse, `grounding` vérifie qu'elle se lit dans sa source.
`catalog` découvre les modèles, pour qu'aucun nom ne soit écrit en dur.
`cles` choisit la clé d'un appel — celle que le navigateur de l'utilisateur joint à
sa requête, sinon celle de la plateforme : tout appel fait au nom de quelqu'un part
de `cles.client_pour(email)`.

**L'ordre de ces deux garanties est le point important.** Un schéma respecté
ne dit rien de la véracité : il faut les deux, et dans cet ordre. Toute
réponse qui finit en base passe par `chat_json` (ou
`ocr.ocr_with_annotation`) **puis** par `grounding.filter_values`. Une réponse
destinée à être seulement lue par un humain peut se contenter de la première,
à condition d'être présentée comme une proposition.

Réglages (cf. `settings.py`) : `ALBERT_ENABLED`, `ALBERT_API_KEY`,
`ALBERT_BASE_URL`, `ALBERT_TIMEOUT`, `ALBERT_MAX_RETRIES`,
`ALBERT_ALLOW_USER_KEY`, `ALBERT_LOG_PROMPTS`, `ALBERT_CATALOG_TTL`, et un
`ALBERT_MODEL_*` par rôle de modèle.
"""

from .client import AlbertClient, AlbertUsage
from .errors import (
    AlbertAccountExpired,
    AlbertAuthError,
    AlbertBudgetExceeded,
    AlbertBusy,
    AlbertDisabled,
    AlbertError,
    AlbertInvalidJson,
    AlbertModelNotFound,
    AlbertNetworkError,
    AlbertNotConfigured,
    AlbertPayloadTooLarge,
    AlbertRateLimited,
    AlbertRequestError,
    AlbertSchemaViolation,
    AlbertTimeout,
    AlbertTruncated,
    AlbertUnprocessable,
)

__all__ = [
    "AlbertClient",
    "AlbertUsage",
    "AlbertError",
    "AlbertNotConfigured",
    "AlbertDisabled",
    "AlbertNetworkError",
    "AlbertTimeout",
    "AlbertAuthError",
    "AlbertAccountExpired",
    "AlbertBudgetExceeded",
    "AlbertRequestError",
    "AlbertModelNotFound",
    "AlbertPayloadTooLarge",
    "AlbertUnprocessable",
    "AlbertRateLimited",
    "AlbertBusy",
    "AlbertTruncated",
    "AlbertInvalidJson",
    "AlbertSchemaViolation",
]
