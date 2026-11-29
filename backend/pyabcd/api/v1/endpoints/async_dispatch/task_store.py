import json
import logging
from datetime import datetime, timedelta, timezone

from ...Database.BDD import database

logger = logging.getLogger(__name__)
_TABLE = 'async_user_tasks'

# Une tâche encore STARTED au-delà de ce délai est considérée perdue : sans ça,
# un exécutant mort (pod redémarré en plein traitement) laisserait le frontend
# interroger indéfiniment — c'est exactement le bug "ne finit jamais" d'origine.
STALE_AFTER_MINUTES = 30


def _db():
    return database(_TABLE, historized=False)


def record_task(task_id: str, user_email: str, description: str) -> None:
    try:
        now = datetime.now(timezone.utc).isoformat()
        _db().add_row({
            'task_id': task_id,
            'user_email': user_email,
            'description': description,
            'status': 'PENDING',
            'progress': 0,
            'processed': 0,
            'total': 0,
            'created_at': now,
            'updated_at': now,
            'error': '',
            'result': '',
        })
    except Exception as exc:
        logger.warning(f"record_task failed for {task_id}: {exc}")


def update_task_status(
    task_id: str, task_status: str, progress: int = 0, error: str = '',
    processed: int = 0, total: int = 0, result: str = '',
) -> None:
    """
    Écrit l'état d'une tâche. Appelée par local_executor pendant l'exécution
    (STARTED, puis progression pour les tâches batch) et à la fin
    (SUCCESS/FAILURE) — async_status n'a plus qu'à relire cette table.
    """
    try:
        db = _db()
        if not db.exist():
            return
        rows = db.get_rows_from_attr('task_id', task_id)
        if not rows:
            return
        db.update_row(rows[0]['id'], {
            'status': task_status,
            'progress': progress,
            'processed': processed,
            'total': total,
            'updated_at': datetime.now(timezone.utc).isoformat(),
            'error': error or '',
            'result': result or '',
        })
    except Exception as exc:
        logger.warning(f"update_task_status failed for {task_id}: {exc}")


def mark_started(task_id: str) -> None:
    update_task_status(task_id, 'STARTED')


def mark_success(task_id: str, result) -> None:
    row = get_task(task_id) or {}
    processed = row.get('processed', 0)
    total = row.get('total', 0)
    if isinstance(result, dict):
        processed = result.get('processed', processed)
        total = result.get('total', total)
    try:
        result_json = json.dumps(result)
    except TypeError:
        result_json = json.dumps(str(result))
    update_task_status(task_id, 'SUCCESS', progress=100, processed=processed, total=total, result=result_json)


def mark_failure(task_id: str, error) -> None:
    update_task_status(task_id, 'FAILURE', progress=0, error=str(error)[:4000])


def _is_stale(updated_at_iso: str) -> bool:
    try:
        updated = datetime.fromisoformat(updated_at_iso)
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - updated) > timedelta(minutes=STALE_AFTER_MINUTES)
    except (TypeError, ValueError):
        return False


def get_task(task_id: str) -> dict | None:
    try:
        db = _db()
        if not db.exist():
            return None
        rows = db.get_rows_from_attr('task_id', task_id)
        if not rows:
            return None
        row = rows[0]
        # Le thread qui exécutait la tâche a pu mourir (pod redémarré) sans
        # jamais écrire l'état final : au-delà du délai d'ancienneté, on la
        # considère perdue plutôt que de laisser le frontend polleur indéfiniment.
        if row.get('status') == 'STARTED' and _is_stale(row.get('updated_at')):
            row = dict(row)
            row['status'] = 'FAILURE'
            row['error'] = (
                f"Aucune nouvelle de l'exécutant depuis {STALE_AFTER_MINUTES} minutes — "
                f"la tâche a probablement été interrompue."
            )
        return row
    except Exception as exc:
        logger.warning(f"get_task failed for {task_id}: {exc}")
        return None


def get_user_tasks(user_email: str) -> list:
    try:
        db = _db()
        if not db.exist():
            return []
        rows = db.get_rows_from_attr('user_email', user_email)
        rows.sort(key=lambda r: r.get('created_at', ''), reverse=True)
        return rows
    except Exception as exc:
        logger.warning(f"get_user_tasks failed for {user_email}: {exc}")
        return []
