import os
import logging
import requests as http_requests

from ....cle_albert import ENTETE_CLE
from ..Utils.basic_extraction import Groups
from ..endpoints.async_dispatch.task_store import update_task_status

logger = logging.getLogger(__name__)


def execute_async_batch_request(
    task_id: str,
    method: str,
    path: str,
    params: dict,
    body: dict,
    token: str,
    group_id: int,
    filtre_principal: list,
    filtre_secondaire: list,
    with_pot: bool,
    pot_only: bool,
    id_placeholder_key: str,
    id_placeholder_location: str,
    placeholder_type: str,
    batch_size: int = 100,
    cle_albert: str | None = None,
):
    """
    Exécute une requête HTTP en loopback pour chaque enregistrement du groupe filtré.
    Équivalent backend du RecursiveCallManager frontend.

    Modes :
    - placeholder_type='single' : une requête par ID (id_placeholder_location indique où injecter l'id)
    - placeholder_type='list'   : une requête par lot de batch_size IDs (virgule-séparés en params, liste en body)

    id_placeholder_location : 'params' pour query string, 'body' pour le corps JSON.

    `cle_albert` ne vit qu'ici, en mémoire, comme `token`.
    """
    django_port = os.environ.get('DJANGO_PORT', '8000')
    base_url = os.environ.get('ASYNC_LOOPBACK_URL', f'http://127.0.0.1:{django_port}')
    url = f"{base_url}{path}"
    headers = {'Authorization': f'Bearer {token}'} if token else {}
    if cle_albert:
        headers[ENTETE_CLE] = cle_albert

    group = Groups(group_id)
    all_ids = group.get_bats_id(
        offset=0,
        limit=-1,
        mainFilter=filtre_principal or [],
        subFilter=filtre_secondaire or [],
        with_pot=with_pot,
        pot_only=pot_only,
    )
    total = len(all_ids)

    if total == 0:
        return {'results': [], 'total': 0, 'processed': 0, 'errors': []}

    results = []
    errors = []
    processed = 0

    def make_request(ids_for_request):
        req_params = dict(params or {})
        req_body = dict(body) if body else None

        if id_placeholder_location == 'params':
            if placeholder_type == 'single':
                req_params[id_placeholder_key] = ids_for_request[0]
            else:
                req_params[id_placeholder_key] = ','.join(str(i) for i in ids_for_request)
        else:
            if req_body is None:
                req_body = {}
            if placeholder_type == 'single':
                req_body[id_placeholder_key] = ids_for_request[0]
            else:
                req_body[id_placeholder_key] = ids_for_request

        response = http_requests.request(
            method=method.upper(),
            url=url,
            params=req_params,
            json=req_body if req_body else None,
            headers=headers,
            timeout=300,
        )
        if response.status_code >= 400:
            raise Exception(f"HTTP {response.status_code}: {response.text[:200]}")
        try:
            return response.json()
        except Exception:
            return response.text

    def report_progress():
        # django.tasks n'a pas d'équivalent au meta= de Celery : l'avancement est
        # persisté explicitement dans async_user_tasks, lu par le endpoint de statut.
        update_task_status(
            task_id, 'PROGRESS',
            progress=round(processed / total * 100),
            processed=processed, total=total,
        )

    if placeholder_type == 'single':
        for bat_id in all_ids:
            try:
                results.append(make_request([bat_id]))
            except Exception as exc:
                logger.warning(f"Batch request failed for id={bat_id}: {exc}")
                errors.append({'id': bat_id, 'error': str(exc)})
            processed += 1
            report_progress()
    else:
        for offset in range(0, total, batch_size):
            batch = all_ids[offset:offset + batch_size]
            try:
                results.append(make_request(batch))
            except Exception as exc:
                logger.warning(f"Batch request failed for ids={batch}: {exc}")
                errors.append({'ids': batch, 'error': str(exc)})
            processed += len(batch)
            report_progress()

    return {'results': results, 'total': total, 'processed': processed, 'errors': errors}
