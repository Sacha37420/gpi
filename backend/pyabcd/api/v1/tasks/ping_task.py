import time


def ping(x: int = 1, y: int = 2):
    """
    Tâche de diagnostic : ne fait AUCUN appel réseau (pas de loopback Django).
    Sert à vérifier que le thread d'exécution (endpoints/async_dispatch/local_executor.py)
    tourne bien et renvoie un résultat via /v1/async/dispatch + /v1/async/status.
    """
    return {
        'pong': True,
        'sum': x + y,
        'run_time': time.strftime('%Y-%m-%d %H:%M:%S'),
    }
