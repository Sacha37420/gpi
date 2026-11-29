#!/usr/bin/env python3
"""
Tests du dispatcher de tâches en arrière-plan
`endpoints/async_dispatch/` + `tasks/ping_task.py`. Dernier lot (A10) de la
série, aucun test n'existait sur ce périmètre. Suit la convention du dépôt
(script autonome, `check` empilant dans `failures`, `sys.exit(1)` final) — cf.
`../../IPMVP/test_ipmvp.py`, dont ce fichier reprend le style le plus récent.

Bootstrap Django nécessaire : `task_store.py` importe `...Database.BDD.database`
(touche `django.db.transaction`/`connection` au niveau module) ;
`local_executor.py` importe directement `django.db.connection` ;
`dispatch_status_view.py` importe `rest_framework.decorators.api_view` et
`drf_yasg.utils.swagger_auto_schema` — même justification que
`test_rp_analysis_run.py`/`test_buildings_pure.py`. `tasks/ping_task.py` est
pur (seul `time` importé) mais partage ce fichier.

Périmètre couvert :

- `tasks/ping_task.py::ping` — fonction de diagnostic explicitement documentée
  comme sans accès réseau/DB (docstring : "ne fait AUCUN appel réseau"). Testée
  directement : valeurs par défaut, arguments positionnels/nommés, absence
  d'effet de bord.
- `endpoints/async_dispatch/task_store.py::_is_stale` — fonction pure (calcul
  de délai depuis un timestamp ISO). `STALE_AFTER_MINUTES = 30` (task_store.py:13)
  est lu directement dans le code, jamais deviné : les cas sont construits de
  part et d'autre de ce seuil avec une marge de 1 minute pour absorber le
  temps d'exécution du test lui-même (comparer un timestamp figé au moment de
  l'appel à `datetime.now()` pris DANS `_is_stale` introduit un décalage de
  quelques millisecondes, négligeable face à cette marge).
- `endpoints/async_dispatch/dispatch_status_view.py::async_dispatch_status` —
  vue effectivement pure (`return Response({'dispatch_active':
  settings.DISPATCH_ENABLED})`, aucune lecture de `request`), mais décorée par
  `@api_view(['GET'])` puis `@swagger_auto_schema(...)`. La invoquer normalement
  (comme le ferait le routeur Django) exigerait un `HttpRequest` réel ET une
  authentification JWT (settings.py : `DEFAULT_PERMISSION_CLASSES =
  IsAuthenticated` hors mode "guest") — hors de portée d'un test pur. Le
  chemin retenu ici l'extrait de la mécanique DRF plutôt que de la contourner :
  `rest_framework.decorators.api_view` transforme la fonction en
  `WrappedAPIView.as_view()`, et `APIView.as_view()` pose explicitement
  `view.cls = WrappedAPIView` sur l'objet renvoyé (comportement documenté et
  stable de DRF) ; `csrf_exempt()` (appliqué en dernier par `as_view()`)
  l'enveloppe via `functools.wraps`, qui copie `__dict__` — donc `.cls` survit
  aussi à cette étape. La méthode `get` posée sur `WrappedAPIView` par
  `api_view` ignore entièrement `self` : elle exécute le corps ORIGINAL de la
  fonction, sans toucher à `request`. `async_dispatch_status.cls().get(objet_factice)`
  exécute donc réellement `async_dispatch_status(objet_factice)` telle
  qu'écrite, sans dispatch DRF, sans authentification, avec un objet requête
  minimal factice. Le test vérifie d'abord que `.cls` est bien présent
  (`hasattr`) et documente l'impasse dans `failures` si ce n'est pas le cas
  plutôt que de laisser une `AttributeError` non gérée interrompre le script.
- `endpoints/async_dispatch/local_executor.py::trigger`/`_run` — testés avec
  `ping_task.ping` comme `func` (aucun accès réseau/DB côté tâche). Deux
  familles de tests :
  1. Tests PURS : `local_executor.mark_started`/`mark_success`/`mark_failure`
     sont monkeypatchés SUR LE MODULE `local_executor` (ce sont des noms
     importés — `from .task_store import mark_started, ...`, local_executor.py:15
     — résolus dynamiquement dans le namespace du module à l'appel, donc
     remplaçables comme un attribut, exactement comme `model.load_data =
     lambda ...` dans test_ipmvp.py). Ils capturent les notifications sans
     jamais toucher la table `async_user_tasks` : succès, nommage/statut
     daemon du thread, plafonnement de concurrence par le sémaphore
     `MAX_CONCURRENT`, gestion d'exception. `django.db.connection.close()`
     (appelé dans le `finally` de `_run`) ne requiert PAS de connexion
     ouverte pour être un no-op sûr (Django : `if self.connection is None:
     return`) — ces tests n'ouvrent donc aucune connexion réelle.
  2. UN test d'intégration légère (annoncé comme tel dans son propre
     docstring) qui passe par le VRAI `task_store` : `record_task`/`get_task`
     exécutent de vraies requêtes SQL. Écrit quand même car il a une valeur
     réelle (preuve bout-en-bout que dispatch -> thread -> DB fonctionne),
     mais il échouera proprement (timeout documenté, pas un crash) si aucune
     Postgres n'est accessible dans l'environnement d'exécution — ce n'est
     alors pas un défaut du code testé.

Hors périmètre, volontairement non testé ici (vues DRF réelles, DB-dépendantes,
ou requêtes HTTP loopback réelles, cf. consigne de la tâche) :
`dispatch_view.py`, `dispatch_file_view.py`, `status_view.py`, `tasks_view.py`,
`tasks/async_request_task.py`, `tasks/async_batch_request_task.py`,
`tasks/async_file_request_task.py`.

Exécution : `python test_async_dispatch_pure.py` depuis ce dossier.
"""
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from django.conf import settings  # noqa: E402
from rest_framework.response import Response  # noqa: E402

from pyabcd.api.v1.tasks import ping_task  # noqa: E402
from pyabcd.api.v1.endpoints.async_dispatch import task_store  # noqa: E402
from pyabcd.api.v1.endpoints.async_dispatch import local_executor  # noqa: E402
from pyabcd.api.v1.endpoints.async_dispatch.dispatch_status_view import async_dispatch_status  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


# Sauvegarde des fonctions réelles de task_store telles qu'importées dans
# local_executor, pour restauration systématique après chaque monkeypatch.
_orig_mark_started = local_executor.mark_started
_orig_mark_success = local_executor.mark_success
_orig_mark_failure = local_executor.mark_failure


def _restore_task_store_hooks():
    local_executor.mark_started = _orig_mark_started
    local_executor.mark_success = _orig_mark_success
    local_executor.mark_failure = _orig_mark_failure


# ---------------------------------------------------------------------------
# tasks/ping_task.py::ping — pure, aucun accès réseau/DB (docstring explicite,
# ping_task.py:4-14)
# ---------------------------------------------------------------------------

def test_ping_valeurs_par_defaut():
    result = ping_task.ping()
    check("ping() par défaut: clés du dict", {'pong', 'sum', 'run_time'}, set(result.keys()))
    check("ping() par défaut: pong", True, result['pong'])
    check("ping() par défaut: sum = 1+2 (x=1, y=2 par défaut)", 3, result['sum'])
    check("ping() par défaut: run_time est une chaîne", True, isinstance(result['run_time'], str))
    check(
        "ping() par défaut: run_time au format '%Y-%m-%d %H:%M:%S'",
        True, bool(re.fullmatch(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}', result['run_time'])),
    )


def test_ping_arguments_positionnels():
    result = ping_task.ping(10, 20)
    check("ping(10, 20): sum", 30, result['sum'])
    check("ping(10, 20): pong", True, result['pong'])


def test_ping_arguments_nommes_et_negatifs():
    result = ping_task.ping(x=-5, y=2)
    check("ping(x=-5, y=2): sum", -3, result['sum'])


def test_ping_aucun_effet_de_bord_entre_deux_appels():
    """ping ne lit/n'écrit aucun état module-level (seul `time` est importé,
    ping_task.py:1) : deux appels indépendants avec les mêmes arguments
    donnent le même `sum`/`pong`, quel que soit l'ordre ou le nombre d'appels
    précédents."""
    first = ping_task.ping(7, 8)
    second = ping_task.ping(7, 8)
    check("ping: premier appel, sum=15", 15, first['sum'])
    check("ping: second appel identique, sum=15 (pas d'état accumulé)", 15, second['sum'])
    check("ping: pong toujours True aux deux appels", True, first['pong'] and second['pong'])


# ---------------------------------------------------------------------------
# task_store.py::_is_stale — pure, seuil STALE_AFTER_MINUTES lu dans le code
# (task_store.py:13, 91-98)
# ---------------------------------------------------------------------------

def test_stale_after_minutes_vaut_30():
    """Ancre le seuil exact utilisé par le code, lu directement (pas deviné)."""
    check("STALE_AFTER_MINUTES", 30, task_store.STALE_AFTER_MINUTES)


def test_is_stale_timestamp_recent_non_perime():
    ts = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    check("_is_stale, 5 min (bien sous le seuil de 30): False", False, task_store._is_stale(ts))


def test_is_stale_juste_sous_le_seuil():
    ts = (datetime.now(timezone.utc) - timedelta(minutes=29)).isoformat()
    check("_is_stale, 29 min (juste sous 30): False", False, task_store._is_stale(ts))


def test_is_stale_juste_au_dessus_du_seuil():
    ts = (datetime.now(timezone.utc) - timedelta(minutes=31)).isoformat()
    check("_is_stale, 31 min (juste au-dessus de 30): True", True, task_store._is_stale(ts))


def test_is_stale_datetime_naif_recent_traite_comme_utc():
    """task_store.py:94-95 : un timestamp naïf (sans tzinfo) est réinterprété
    comme UTC (`replace(tzinfo=timezone.utc)`), pas rejeté."""
    ts = (datetime.now(timezone.utc) - timedelta(minutes=5)).replace(tzinfo=None).isoformat()
    check("_is_stale, naïf 5 min: False", False, task_store._is_stale(ts))


def test_is_stale_datetime_naif_ancien_traite_comme_utc():
    ts = (datetime.now(timezone.utc) - timedelta(minutes=40)).replace(tzinfo=None).isoformat()
    check("_is_stale, naïf 40 min: True", True, task_store._is_stale(ts))


def test_is_stale_format_invalide_renvoie_false():
    """task_store.py:97-98 : `except (TypeError, ValueError): return False` —
    un timestamp invalide n'est PAS considéré périmé (pas d'exception
    propagée, pas de crash de get_task)."""
    check("_is_stale, chaîne non-ISO: False", False, task_store._is_stale("pas-une-date"))
    check("_is_stale, chaîne vide: False", False, task_store._is_stale(""))


def test_is_stale_none_renvoie_false():
    """`datetime.fromisoformat(None)` lève TypeError -> capturé -> False."""
    check("_is_stale, None: False", False, task_store._is_stale(None))


# ---------------------------------------------------------------------------
# dispatch_status_view.py::async_dispatch_status — pure une fois extraite de
# la mécanique @api_view (voir docstring de fichier pour la justification
# complète du chemin `.cls()`)
# ---------------------------------------------------------------------------

def test_async_dispatch_status_forward_le_reglage_dispatch_enabled():
    fake_request = type('FakeRequest', (), {})()

    if not hasattr(async_dispatch_status, 'cls'):
        failures.append(
            "impasse (test_async_dispatch_status_forward_le_reglage_dispatch_enabled) : "
            "async_dispatch_status n'expose pas .cls (normalement posé par "
            "APIView.as_view() puis propagé via functools.wraps dans csrf_exempt) — "
            "l'extraction pure hors du dispatch DRF n'est plus possible avec les "
            "versions installées de DRF/drf-spectacular ; passer par le dispatch "
            "complet exigerait une authentification JWT réelle, hors périmètre d'un "
            "test pur. Voir le docstring de ce fichier."
        )
        return

    try:
        view = async_dispatch_status.cls()
        response = view.get(fake_request)
    except Exception as exc:
        failures.append(
            f"impasse (test_async_dispatch_status_forward_le_reglage_dispatch_enabled) : "
            f"l'extraction via .cls().get(objet_factice) a échoué ({exc!r})."
        )
        return

    check("async_dispatch_status: renvoie un Response DRF", True, isinstance(response, Response))
    check(
        "async_dispatch_status: corps = {'dispatch_active': settings.DISPATCH_ENABLED}",
        {'dispatch_active': settings.DISPATCH_ENABLED}, response.data,
    )


# ---------------------------------------------------------------------------
# local_executor.py::trigger / _run — testés avec ping_task.ping (aucun accès
# réseau/DB côté tâche). mark_started/mark_success/mark_failure monkeypatchés
# sur le module local_executor pour rester purs (voir docstring de fichier).
# ---------------------------------------------------------------------------

def test_trigger_execute_ping_et_notifie_le_succes():
    calls = {}
    done = threading.Event()

    def fake_mark_started(task_id):
        calls['started'] = task_id

    def fake_mark_success(task_id, result):
        calls['success'] = (task_id, result)
        done.set()

    local_executor.mark_started = fake_mark_started
    local_executor.mark_success = fake_mark_success
    try:
        task_id = 'test-task-ping-1'
        local_executor.trigger(task_id, ping_task.ping, 3, y=7)
        finished = done.wait(timeout=5)
        check("trigger+ping: le thread se termine avant le timeout de 5s", True, finished)
        check("trigger+ping: mark_started reçoit le bon task_id", task_id, calls.get('started'))
        success_task_id, result = calls.get('success', (None, None))
        check("trigger+ping: mark_success reçoit le bon task_id", task_id, success_task_id)
        check("trigger+ping: mark_success reçoit pong=True", True, bool(result) and result.get('pong'))
        check("trigger+ping: mark_success reçoit sum=3+7=10", 10, result.get('sum') if result else None)
    finally:
        _restore_task_store_hooks()


def test_trigger_cree_un_thread_daemon_nomme_avec_prefixe_async():
    """local_executor.py:50-55 : le thread est créé avec `daemon=True` et
    `name=f'async-{task_id[:8]}'`. Un wrapper local (`slow_ping`) dort 100ms
    avant de déléguer à `ping_task.ping` — uniquement pour laisser le temps
    d'observer le thread vivant via `threading.enumerate()` ; le calcul
    exécuté reste celui de `ping`, toujours sans réseau/DB."""
    def slow_ping(x=1, y=2):
        time.sleep(0.1)
        return ping_task.ping(x, y)

    local_executor.mark_started = lambda task_id: None
    local_executor.mark_success = lambda task_id, result: None
    try:
        task_id = 'abcdefgh-task-2'
        expected_name = f'async-{task_id[:8]}'
        local_executor.trigger(task_id, slow_ping)
        time.sleep(0.02)
        matching = [t for t in threading.enumerate() if t.name == expected_name]
        check(
            "trigger: exactement un thread nommé 'async-<8 premiers chars du task_id>' est vivant",
            1, len(matching),
        )
        if matching:
            check("trigger: ce thread est daemon", True, matching[0].daemon)
        time.sleep(0.2)  # laisse le thread se terminer avant le test suivant
    finally:
        _restore_task_store_hooks()


def test_run_semaphore_limite_les_executions_concurrentes():
    """local_executor.py:19-22 : `_slots = threading.Semaphore(MAX_CONCURRENT)`
    plafonne le nombre de tâches exécutées EN MÊME TEMPS. On lance
    MAX_CONCURRENT tâches bloquantes (qui attendent un `threading.Event`
    commun) puis une tâche supplémentaire : celle-ci ne doit démarrer qu'une
    fois un slot libéré, jamais avant."""
    release_gate = threading.Event()
    started_count = {'n': 0}
    started_lock = threading.Lock()
    extra_started = threading.Event()

    def blocking_task():
        with started_lock:
            started_count['n'] += 1
        release_gate.wait(timeout=5)
        return {'ok': True}

    def extra_task():
        extra_started.set()
        return {'ok': True}

    local_executor.mark_started = lambda task_id: None
    local_executor.mark_success = lambda task_id, result: None
    local_executor.mark_failure = lambda task_id, error: None
    try:
        time.sleep(0.05)  # laisse les tests précédents relâcher leurs slots
        for i in range(local_executor.MAX_CONCURRENT):
            local_executor.trigger(f'sat-{i}', blocking_task)

        deadline = time.time() + 3
        while started_count['n'] < local_executor.MAX_CONCURRENT and time.time() < deadline:
            time.sleep(0.01)
        check(
            f"semaphore: les {local_executor.MAX_CONCURRENT} tâches bloquantes ont toutes démarré",
            local_executor.MAX_CONCURRENT, started_count['n'],
        )

        local_executor.trigger('sat-extra', extra_task)
        check(
            "semaphore: la tâche supplémentaire N'A PAS démarré tant qu'aucun slot n'est libre",
            False, extra_started.wait(timeout=0.3),
        )

        release_gate.set()  # libère les MAX_CONCURRENT tâches bloquantes
        check(
            "semaphore: la tâche supplémentaire démarre une fois un slot libéré",
            True, extra_started.wait(timeout=5),
        )
        time.sleep(0.2)  # laisse toutes les tâches se terminer proprement
    finally:
        _restore_task_store_hooks()


def test_run_exception_appelle_mark_failure_et_libere_le_semaphore():
    """local_executor.py:36-43 : une exception levée par `func` est capturée,
    traduite en `mark_failure(task_id, str(exc))`, et le `finally` libère le
    slot de sémaphore même dans ce cas — vérifié ici en déclenchant une tâche
    normale juste après et en constatant qu'elle démarre sans blocage."""
    calls = {}
    done = threading.Event()

    def fake_mark_failure(task_id, error):
        calls['failure'] = (task_id, error)
        done.set()

    def failing_task():
        raise ValueError("boom-de-test")

    local_executor.mark_started = lambda task_id: None
    local_executor.mark_failure = fake_mark_failure
    try:
        local_executor.trigger('fail-task-1', failing_task)
        finished = done.wait(timeout=5)
        check("run: mark_failure appelé après l'exception, avant le timeout", True, finished)
        task_id, error = calls.get('failure', (None, None))
        check("run: mark_failure reçoit le bon task_id", 'fail-task-1', task_id)
        check("run: mark_failure reçoit str(exc)", "boom-de-test", error)

        done2 = threading.Event()

        def fake_mark_success(task_id, result):
            done2.set()

        local_executor.mark_success = fake_mark_success
        local_executor.trigger('after-fail-task', ping_task.ping)
        check(
            "run: le slot est bien libéré après l'échec (la tâche suivante démarre, pas de deadlock)",
            True, done2.wait(timeout=2),
        )
    finally:
        _restore_task_store_hooks()


def test_trigger_bout_en_bout_avec_task_store_reel():
    """
    *** TEST D'INTÉGRATION LÉGÈRE — nécessite une vraie connexion PostgreSQL ***
    Contrairement aux tests précédents (qui monkeypatchent mark_started/
    mark_success/mark_failure sur le module local_executor pour rester purs),
    celui-ci passe par le VRAI `task_store` : `record_task` et `get_task`
    exécutent de vraies requêtes SQL sur la table `async_user_tasks`
    (task_store.py:16-17, `database(_TABLE, historized=False)`). Si aucune
    base n'est accessible dans l'environnement d'exécution de ce script, ce
    test échouera proprement (le polling ci-dessous atteint son délai
    d'attente sans jamais voir de statut terminal — task_store avale déjà ses
    propres exceptions DB en interne, cf. task_store.py, donc pas de crash,
    juste un statut absent) : ce n'est alors pas un défaut du code testé,
    seulement une dépendance d'environnement, documentée ici plutôt que
    dissimulée sous un mock. Le `try/except` autour du corps du test est un
    filet de sécurité supplémentaire, pour ne jamais interrompre le script
    même en cas d'échec inattendu non couvert par task_store lui-même.
    """
    task_id = f'pure-test-{int(time.time() * 1000)}'
    try:
        task_store.record_task(task_id, 'test@example.com', 'test ping bout-en-bout')
        local_executor.trigger(task_id, ping_task.ping, 5, y=9)

        deadline = time.time() + 8
        row = None
        while time.time() < deadline:
            row = task_store.get_task(task_id)
            if row and row.get('status') in ('SUCCESS', 'FAILURE'):
                break
            time.sleep(0.1)

        reached_terminal = bool(row) and row.get('status') in ('SUCCESS', 'FAILURE')
        check(
            "task_store réel: la tâche atteint un statut terminal avant le timeout de 8s "
            "(sinon : DB non accessible dans cet environnement, cf. docstring)",
            True, reached_terminal,
        )
        if reached_terminal:
            check("task_store réel: statut SUCCESS", 'SUCCESS', row.get('status'))
            result = json.loads(row.get('result') or '{}')
            check("task_store réel: résultat pong=True", True, result.get('pong'))
            check("task_store réel: résultat sum=5+9=14", 14, result.get('sum'))
    except Exception as exc:
        failures.append(
            f"test_trigger_bout_en_bout_avec_task_store_reel : exception inattendue "
            f"({exc!r}) — probablement une DB Postgres non accessible dans cet "
            f"environnement ; ce test d'intégration légère nécessite une vraie "
            f"connexion (voir docstring)."
        )


if __name__ == "__main__":
    test_ping_valeurs_par_defaut()
    test_ping_arguments_positionnels()
    test_ping_arguments_nommes_et_negatifs()
    test_ping_aucun_effet_de_bord_entre_deux_appels()

    test_stale_after_minutes_vaut_30()
    test_is_stale_timestamp_recent_non_perime()
    test_is_stale_juste_sous_le_seuil()
    test_is_stale_juste_au_dessus_du_seuil()
    test_is_stale_datetime_naif_recent_traite_comme_utc()
    test_is_stale_datetime_naif_ancien_traite_comme_utc()
    test_is_stale_format_invalide_renvoie_false()
    test_is_stale_none_renvoie_false()

    test_async_dispatch_status_forward_le_reglage_dispatch_enabled()

    test_trigger_execute_ping_et_notifie_le_succes()
    test_trigger_cree_un_thread_daemon_nomme_avec_prefixe_async()
    test_run_semaphore_limite_les_executions_concurrentes()
    test_run_exception_appelle_mark_failure_et_libere_le_semaphore()
    test_trigger_bout_en_bout_avec_task_store_reel()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
