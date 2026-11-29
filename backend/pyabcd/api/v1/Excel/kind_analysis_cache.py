"""L'analyse d'une méthode de calcul, faite une fois et non à chaque regard.

**Le problème que ce module résout.** Analyser les conseils d'un kind demande de
charger ses trois tables, d'aplatir la concaténation de son indicateur, de
résoudre chaque vote jusqu'à l'input consolidé et de lire le catalogue entier.
C'est une analyse de **classeur** : son résultat ne change qu'au réimport. Or
l'écran d'analyse affiche une carte par bâtiment, et chaque carte interrogeait
l'inventaire — donc refaisait l'analyse complète. À cinquante bâtiments à
l'écran, cinquante analyses du même classeur, en parallèle.

Le cache est posé **ici et pas dans la vue**, pour une raison : la vue est le
mauvais endroit pour décider de la durée de vie d'une donnée dont la fraîcheur
dépend de l'import. L'invalidation est explicite, appelée par l'import
lui-même.

**Les limites, dites franchement.**

- Le cache est **par processus**. Sous plusieurs ouvriers gunicorn, un import
  n'invalide que l'ouvrier qui l'a traité. D'où la durée de vie courte
  ci-dessous, qui est le filet et non le mécanisme : elle borne la fenêtre
  pendant laquelle un autre ouvrier peut servir une analyse périmée.
- Il ne garde que ce qui dépend du **kind**. Rien de ce qui dépend d'un
  bâtiment n'y entre jamais : ces valeurs sont volatiles, et les mêler
  détruirait l'intérêt du cache en plus d'être faux.
"""

import logging
import threading
import time

logger = logging.getLogger(__name__)

#: Durée de vie, en secondes. Filet pour le cas multi-processus, pas le
#: mécanisme principal : l'invalidation explicite à l'import fait le travail.
DUREE_DE_VIE = 300

#: Nombre de kinds gardés. Il y en a treize ; la borne protège d'une dérive.
MAX_ENTREES = 32

_verrou = threading.Lock()
_entrees = {}
_abonnes = []


def _maintenant():
    return time.monotonic()


def abonner(rappel):
    """Être prévenu de toute invalidation, pour les caches qui vivent ailleurs.

    Un même classeur alimente plusieurs mémoires : l'analyse gardée ici, et le
    SQL compilé gardé par `sql_compiler/compiled_cache.py` — qui ne tient pas
    dans ce cache-ci, parce qu'il dépend aussi du groupe et pèse quelques
    mégaoctets par kind. Plutôt que d'ajouter un quatrième point
    d'invalidation à l'import (il y en a déjà trois : `calculation_add`,
    `kind_delete`, `calculation_conseil_regle`), les autres mémoires
    s'abonnent ici : l'import continue d'appeler `invalider` et rien d'autre.

    `rappel` reçoit le `kind_id` invalidé, ou `None` pour « tous ». Il est
    appelé **hors du verrou**, et son exception est journalisée sans remonter :
    une mémoire secondaire qui refuse d'oublier ne doit pas faire échouer un
    import.
    """
    with _verrou:
        if rappel not in _abonnes:
            _abonnes.append(rappel)


def invalider(kind_id=None):
    """Oublie l'analyse d'un kind, ou de tous.

    Appelé par l'import, dans le même geste que `_cleanup_existing_data` : une
    analyse qui survivrait à un réimport décrirait un classeur qui n'existe
    plus. Prévient ensuite les abonnés (cf. `abonner`).
    """
    with _verrou:
        if kind_id is None:
            _entrees.clear()
            logger.info("Analyses de kind : cache entièrement vidé")
        elif _entrees.pop(int(kind_id), None) is not None:
            logger.info("Analyses de kind : cache vidé pour kind_id=%s", kind_id)
        abonnes = list(_abonnes)

    for rappel in abonnes:
        try:
            rappel(kind_id)
        except Exception:  # noqa: BLE001 — cf. docstring d'abonner
            logger.exception("Analyses de kind : un abonné a refusé d'oublier kind_id=%s",
                             kind_id)


def obtenir(kind_id: int, cle: str, fabrique):
    """L'analyse mémorisée, ou le résultat de `fabrique()` mémorisé.

    `cle` sépare plusieurs analyses du même kind (l'arbre, les conseils, les
    champs d'une règle) pour qu'elles ne s'évincent pas l'une l'autre.

    `fabrique` est appelée **hors du verrou** : elle fait des requêtes, et la
    tenir sous verrou sérialiserait les requêtes concurrentes au lieu de les
    accélérer. Deux appels simultanés sur un cache froid feront donc le travail
    deux fois — c'est le compromis voulu, et il est sans conséquence puisque le
    résultat est identique.
    """
    kind_id = int(kind_id)
    maintenant = _maintenant()

    with _verrou:
        entree = _entrees.get(kind_id, {}).get(cle)
        if entree is not None and maintenant - entree[1] < DUREE_DE_VIE:
            return entree[0]

    valeur = fabrique()

    with _verrou:
        if len(_entrees) >= MAX_ENTREES and kind_id not in _entrees:
            # Évince l'entrée la plus ancienne, toutes clés confondues.
            plus_ancien = min(
                _entrees,
                key=lambda k: min((v[1] for v in _entrees[k].values()), default=0))
            _entrees.pop(plus_ancien, None)
        _entrees.setdefault(kind_id, {})[cle] = (valeur, _maintenant())
    return valeur


def etat():
    """Ce que le cache contient — pour un diagnostic, jamais pour une décision."""
    with _verrou:
        return {
            str(kind_id): {
                "cles": sorted(par_cle),
                "age_s": {cle: round(_maintenant() - horodatage, 1)
                          for cle, (_v, horodatage) in par_cle.items()},
            }
            for kind_id, par_cle in _entrees.items()
        }
