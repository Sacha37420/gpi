"""Tâches longues du module « Bilan thermique » (to_do § 4.3).

Un thread par tâche, l'état dans `tb_job`, le frontend en polling — même
logique que `endpoints/async_dispatch/local_executor.py`, dont ce module ne
réutilise pourtant pas `trigger()` : celui-ci écrit l'état dans
`async_user_tasks` (`task_store`), et quand sa file est saturée il enregistre
l'échec dans cette table-là sans jamais appeler la fonction. Une tâche `tb_job`
lancée par lui serait alors restée « en attente », verrou tenu, sans que rien
ne le dise.

Quatre règles :

- **Lancement après commit.** `CurrentUserMiddleware` enveloppe chaque requête
  authentifiée dans `transaction.atomic()` : démarré tout de suite, le thread
  chercherait une ligne `tb_job` que sa propre connexion ne voit pas encore.
- **Un seul calcul à la fois pour tout le pod**, tous processus gunicorn
  confondus : le contrôle se fait en base, sous un verrou consultatif Postgres,
  et non par un sémaphore qui ne vaudrait que pour un processus.
- **Ancienneté.** Une tâche sans nouvelle depuis `STALE_AFTER_MINUTES` est
  considérée perdue (pod redémarré en plein calcul) et ne tient plus le verrou.
  Pas de purge au démarrage : avec deux processus, elle tuerait le calcul de
  l'autre. Un battement tient à jour `updated_at` pendant qu'un calcul tourne,
  pour qu'une étape longue et muette ne passe pas pour une tâche perdue.
- **Étude supprimée en cours de calcul** : le thread abandonne sans erreur.
  La cascade a déjà emporté la ligne `tb_job`, il n'y a plus rien à écrire.
"""
import logging
import threading
from datetime import timedelta

from django.db import connection, transaction
from django.utils import timezone

from ..models import ThermalJob, ThermalStudy

logger = logging.getLogger(__name__)

STALE_AFTER_MINUTES = 30
HEARTBEAT_SECONDS = 60

ACTIVE_STATUSES = (ThermalJob.PENDING, ThermalJob.RUNNING)

# Clé du verrou consultatif (« tb_job » en ASCII) : sérialise deux lancements
# simultanés, qui sans lui verraient chacun une table sans tâche active.
_LOCK_KEY = 0x74625F6A6F62

STALE_MESSAGE = (
    f"Aucune nouvelle de l'exécutant depuis {STALE_AFTER_MINUTES} minutes — "
    f"la tâche a probablement été interrompue."
)


class JobBusy(Exception):
    """Un calcul est déjà en attente ou en cours : l'endpoint répond 409."""

    def __init__(self, job):
        self.job = job
        super().__init__(
            f"Un calcul est déjà en cours sur la plateforme (« {job.kind} », "
            f"{job.progress} %). Un seul peut tourner à la fois : réessayez "
            f"quand il sera terminé."
        )


class StudyGone(Exception):
    """L'étude a été supprimée pendant le calcul : le résultat est abandonné."""


def _stale_limit():
    return timezone.now() - timedelta(minutes=STALE_AFTER_MINUTES)


def is_stale(job):
    """True si la tâche est encore marquée active mais muette depuis trop longtemps."""
    return job.status in ACTIVE_STATUSES and job.updated_at < _stale_limit()


def active_job():
    """La tâche qui tient le verrou, ou None. Une tâche trop ancienne ne le tient plus."""
    return (
        ThermalJob.objects
        .filter(status__in=ACTIVE_STATUSES, updated_at__gte=_stale_limit())
        .order_by('created_at')
        .first()
    )


def active_parc_run():
    """Le passage de pipeline du parc qui tient le verrou, ou None (lot 9, D15).

    Même règle d'ancienneté que les tâches d'étude : les deux tables se
    partagent le même verrou consultatif, un seul travail lourd à la fois sur
    la plateforme. Import différé pour que ce module reste importable pendant
    la migration qui crée `tb_parc_run`."""
    from ..models import ThermalParcRun
    return (
        ThermalParcRun.objects
        .filter(status__in=ACTIVE_STATUSES, updated_at__gte=_stale_limit())
        .order_by('created_at')
        .first()
    )


def describe(job):
    """État d'une tâche tel que le frontend doit le lire.

    Une tâche perdue est rendue en erreur sans être réécrite : comme
    `task_store.get_task`, la lecture ne modifie rien.
    """
    status, message = job.status, job.message
    if is_stale(job):
        status, message = ThermalJob.ERROR, STALE_MESSAGE
    return {
        'id': job.pk,
        'study_id': job.study_id,
        'kind': job.kind,
        'status': status,
        'progress': job.progress,
        'message': message,
        'created_by': job.created_by,
        'created_at': job.created_at.isoformat(),
        'updated_at': job.updated_at.isoformat(),
    }


def _set(job_id, **fields):
    """Écrit l'état d'une tâche. Rend 0 si la ligne n'existe plus (étude supprimée)."""
    return ThermalJob.objects.filter(pk=job_id).update(updated_at=timezone.now(), **fields)


class JobHandle:
    """Ce que reçoit la fonction exécutée, en premier argument."""

    def __init__(self, job_id, study_id):
        self.job_id = job_id
        self.study_id = study_id

    def study_exists(self):
        return ThermalStudy.objects.filter(pk=self.study_id).exists()

    def ensure_study(self):
        """À appeler avant d'écrire un résultat. Lève `StudyGone` si l'étude a disparu."""
        if not self.study_exists():
            raise StudyGone()

    def progress(self, percent, message=None):
        """Avancement, de 0 à 100. Lève `StudyGone` si la tâche n'existe plus.

        C'est ce qui arrête tôt un calcul devenu sans objet, au lieu de le
        laisser occuper le pod jusqu'au bout pour un résultat que personne ne
        lira.
        """
        fields = {'progress': max(0, min(100, int(percent)))}
        if message is not None:
            fields['message'] = message
        if not _set(self.job_id, **fields):
            raise StudyGone()


def launch(study, kind, func, *args, created_by="", **kwargs):
    """Enregistre une tâche et démarre `func(handle, *args, **kwargs)` après commit.

    Lève `JobBusy` si un calcul est déjà en attente ou en cours. Rend la ligne
    `ThermalJob` créée, encore en attente.
    """
    with transaction.atomic():
        with connection.cursor() as cursor:
            # Verrou de transaction : relâché au commit de la requête, donc
            # après que la ligne créée ci-dessous est devenue visible.
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_LOCK_KEY])
        busy = active_job()
        if busy is not None:
            raise JobBusy(busy)
        # Lot 9 : un passage de pipeline du parc occupe la plateforme au même
        # titre qu'une tâche d'étude. `ThermalParcRun` porte `kind` ('parc')
        # et `study_id` (None), ce que lisent JobBusy et les endpoints.
        parc = active_parc_run()
        if parc is not None:
            raise JobBusy(parc)
        # Les tâches perdues sont closes ici, au moment où l'on constate
        # qu'elles ne tiennent plus le verrou — pas au démarrage du pod.
        ThermalJob.objects.filter(status__in=ACTIVE_STATUSES).update(
            status=ThermalJob.ERROR, message=STALE_MESSAGE, updated_at=timezone.now(),
        )
        job = ThermalJob.objects.create(study=study, kind=kind, created_by=created_by or "")
    transaction.on_commit(lambda: _start_thread(job.pk, func, args, kwargs))
    return job


def _start_thread(job_id, func, args, kwargs):
    threading.Thread(
        target=_thread_main,
        args=(job_id, func, args, kwargs),
        name=f'tb-job-{job_id}',
        daemon=True,
    ).start()


def _thread_main(job_id, func, args, kwargs):
    stop = threading.Event()
    threading.Thread(
        target=_heartbeat, args=(job_id, stop), name=f'tb-beat-{job_id}', daemon=True,
    ).start()
    try:
        execute(job_id, func, args, kwargs)
    finally:
        stop.set()
        # Django ouvre une connexion par thread : sans ça, elles s'accumulent.
        connection.close()


def _heartbeat(job_id, stop):
    try:
        while not stop.wait(HEARTBEAT_SECONDS):
            try:
                ThermalJob.objects.filter(pk=job_id, status__in=ACTIVE_STATUSES).update(
                    updated_at=timezone.now(),
                )
            except Exception:
                logger.warning("Bilan thermique : battement de la tâche %s en échec.", job_id, exc_info=True)
    finally:
        connection.close()


def execute(job_id, func, args=(), kwargs=None):
    """Exécute `func(handle, *args, **kwargs)` et tient `tb_job` à jour.

    Synchrone, et sans fermer la connexion : c'est `_thread_main` qui l'appelle
    en production, et les tests l'appellent directement.
    """
    job = ThermalJob.objects.filter(pk=job_id).first()
    if job is None:
        logger.info("Bilan thermique : tâche %s introuvable au démarrage (étude supprimée).", job_id)
        return
    handle = JobHandle(job_id, job.study_id)
    _set(job_id, status=ThermalJob.RUNNING, progress=0, message='')
    try:
        func(handle, *args, **(kwargs or {}))
    except StudyGone:
        logger.info("Bilan thermique : tâche %s abandonnée, l'étude a été supprimée.", job_id)
        return
    except Exception as exc:
        try:
            if not handle.study_exists():
                # L'écriture a pu échouer précisément parce que l'étude venait
                # de disparaître : ce n'est pas une erreur à rapporter.
                logger.info("Bilan thermique : tâche %s abandonnée, l'étude a été supprimée.", job_id)
                return
            logger.exception("Bilan thermique : tâche %s en échec", job_id)
            _set(job_id, status=ThermalJob.ERROR, message=str(exc) or type(exc).__name__)
        except Exception:
            # La tâche reste alors « en cours » en base ; l'ancienneté la
            # rattrape et relâche le verrou.
            logger.exception("Bilan thermique : tâche %s, impossible d'enregistrer l'échec", job_id)
        return
    _set(job_id, status=ThermalJob.DONE, progress=100)
