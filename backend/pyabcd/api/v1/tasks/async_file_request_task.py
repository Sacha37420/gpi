import os
import logging
import requests as http_requests

from ....cle_albert import ENTETE_CLE
from ..Utils import temp_file_store

logger = logging.getLogger(__name__)


def execute_async_file_request(
    method: str,
    path: str,
    params: dict,
    file_id: str,
    filename: str,
    field_name: str,
    extra_fields: dict,
    token: str,
    cle_albert: str | None = None,
):
    """
    Exécute une requête multipart en loopback vers Django.
    Le fichier est lu depuis la table temp_files puis supprimé après usage.
    `cle_albert` ne vit qu'ici, en mémoire, comme `token`.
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
        file_data = temp_file_store.read(file_id)
        files = {field_name: (file_data['filename'], file_data['content'], file_data['content_type'])}

        response = http_requests.request(
            method=method.upper(),
            url=url,
            params=params or {},
            files=files,
            data=extra_fields or {},
            headers=headers,
            timeout=300,
        )

        try:
            data = response.json()
        except Exception:
            data = response.text
        return {"status_code": response.status_code, "data": data}

    except Exception as exc:
        logger.error(f"Async file request failed: {method} {url} — {exc}")
        raise

    finally:
        try:
            temp_file_store.delete(file_id)
        except Exception as cleanup_exc:
            logger.warning(f"Impossible de supprimer le fichier temporaire {file_id}: {cleanup_exc}")
