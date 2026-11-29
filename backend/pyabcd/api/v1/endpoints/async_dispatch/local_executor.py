"""Exécutant in-process : un thread par tâche, l'état en base.

Même logique que legitree/jobs/local.py : pas de worker séparé à déployer, le
endpoint /v1/async/dispatch rend la main tout de suite (le thread démarre en
tâche de fond) — c'est ce qui évite un 504 gateway sur les traitements longs.
Une tâche ne survit pas au redémarrage du pod ; c'est le garde-fou d'ancienneté
de task_store.get_task qui le rattrape côté lecture.
"""

import logging
import threading

from django.db import connection

from .task_store import mark_started, mark_success, mark_failure

logger = logging.getLogger(__name__)

# Plafonne les traitements concurrents : rien n'empêche plusieurs dispatchs
# (ou un dispatch batch qui en imbrique) de partir en même temps.
MAX_CONCURRENT = 4
_slots = threading.Semaphore(MAX_CONCURRENT)


def _run(task_id, func, args, kwargs):
    acquired = _slots.acquire(timeout=300)
    if not acquired:
        mark_failure(task_id, 'File saturée : trop de tâches simultanées, réessayez.')
        connection.close()
        return

    try:
        mark_started(task_id)
        result = func(*args, **kwargs)
        mark_success(task_id, result)
    except Exception as exc:
        logger.exception('Tâche async %s en échec', task_id)
        try:
            mark_failure(task_id, str(exc))
        except Exception:
            logger.exception("Tâche async %s : impossible d'enregistrer l'échec", task_id)
    finally:
        _slots.release()
        # Django ouvre une connexion par thread : sans ça, elles s'accumulent.
        connection.close()


def trigger(task_id, func, *args, **kwargs):
    """Démarre `func(*args, **kwargs)` dans un thread et rend la main immédiatement."""
    threading.Thread(
        target=_run,
        args=(task_id, func, args, kwargs),
        name=f'async-{task_id[:8]}',
        daemon=True,
    ).start()
