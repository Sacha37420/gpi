import os
import logging
import requests as http_requests

from ....cle_albert import ENTETE_CLE

logger = logging.getLogger(__name__)

# Sous les 30 minutes au-delà desquelles task_store tient la tâche pour perdue.
# L'OCR d'un document peut à lui seul occuper 5 minutes, avant toute extraction.
LOOPBACK_TIMEOUT_SECONDS = 25 * 60


def execute_async_request(method: str, path: str, params: dict, body: dict, token: str,
                          cle_albert: str | None = None):
    """
    Exécute une requête HTTP en loopback vers le serveur Django courant.
    Utilisé par l'endpoint /api/v1/async/dispatch, exécutée dans un thread en
    arrière-plan (voir endpoints/async_dispatch/local_executor.py) — pas de
    worker séparé. La variable ASYNC_LOOPBACK_URL permet de configurer l'URL
    de base (défaut : http://localhost:8000).

    `cle_albert`, reçue avec la requête d'origine, ne vit qu'ici, en mémoire, comme
    `token` : aucune trace de la tâche ne la porte.
    """
    django_port = os.environ.get('DJANGO_PORT', '8000')
    base_url = os.environ.get('ASYNC_LOOPBACK_URL', f'http://127.0.0.1:{django_port}')
    url = f"{base_url}{path}"

    headers = {}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    if cle_albert:
        headers[ENTETE_CLE] = cle_albert

    try:
        response = http_requests.request(
            method=method.upper(),
            url=url,
            params=params or {},
            json=body if body else None,
            headers=headers,
            timeout=LOOPBACK_TIMEOUT_SECONDS,
        )
        try:
            data = response.json()
        except Exception:
            data = response.text
        return {"status_code": response.status_code, "data": data}
    except Exception as exc:
        logger.error(f"Async request failed: {method} {url} — {exc}")
        raise
