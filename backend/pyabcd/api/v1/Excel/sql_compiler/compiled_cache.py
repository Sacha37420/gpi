"""Le SQL d'un kind, compilé une fois et non à chaque enregistrement.

**Le problème.** `KindCompiler.compile()` relit les trois tables de méthode,
reconstruit le graphe de dépendances, le trie, résout le mapping de sortie et
compile chaque expression — à chaque appel, pour chaque kind. Les mesures du
dépôt donnent ~330 ms pour les neuf kinds, dont 166 ms pour Canicule
(`.doc/documentation_technique/historique/PHASE2_REPORT.md` §tableau final). Tant qu'un recalcul calculait tout
le parc, ces 330 ms se perdaient dans les secondes d'exécution ; depuis que le
SQL est filtré par bâtiment, elles sont l'essentiel du coût d'une saisie.

**Ce dont le SQL dépend, et rien d'autre** : le kind (ses formules), le nom de
base du groupe (il n'apparaît que dans `pyabcd."{groupe}inputs"`), et la
présence ou non du filtre par bâtiment — deux textes différents, parce qu'un
calcul de parc entier doit garder son plan sans clause `WHERE`. Les
identifiants de bâtiments, eux, n'entrent **pas** dans la clé : ils sont
substitués au marqueur à l'exécution (cf. `kind_compiler.injecter_batiments`),
donc le texte gardé ici est le même d'un bâtiment à l'autre.

Il ne dépend **pas** des types de colonnes de `{groupe}inputs` : le SQL généré
coule toute feuille en texte (`COALESCE(inputs."col"::text, '')`) et toute
sortie en texte. C'est pourquoi ce cache n'a pas besoin d'être branché sur
`BDD_schema_cache.invalidate` — une promotion int→float ou un élargissement en
TEXT ne change pas un caractère du SQL produit.

**Les limites, dites franchement.**

- **Par processus**, comme `kind_analysis_cache` : sous plusieurs ouvriers
  gunicorn, un réimport n'invalide que l'ouvrier qui l'a traité. D'où la durée
  de vie ci-dessous, qui est le filet et non le mécanisme.
- **Coûteux en mémoire** : le SQL de Canicule pèse ~5,8 Mo, les neuf kinds
  ~6,5 Mo au total. D'où un budget en caractères plutôt qu'un nombre d'entrées :
  une borne en entrées ne dirait rien de ce qu'elle laisse grandir.
- L'entrée rendue est **partagée** : ses appelants la lisent, ne la modifient
  jamais.
"""

import logging
import os
import threading
import time
from collections import OrderedDict

logger = logging.getLogger(__name__)

#: Durée de vie, en secondes. Filet pour le cas multi-ouvriers, pas le
#: mécanisme principal : l'invalidation à l'import fait le travail.
DUREE_DE_VIE = 300

#: Budget mémoire, en caractères de SQL gardé. Au-delà, les entrées les moins
#: récemment servies sont oubliées. Par défaut ~24 Mo, soit de quoi garder les
#: neuf kinds d'environ trois groupes à la fois.
BUDGET_CARACTERES = int(os.getenv("SQL_ENGINE_CACHE_CARACTERES", "24000000"))

_verrou = threading.Lock()
#: (kind_id, tablename, filtre_batiments) -> (compiled, horodatage, taille)
_entrees = OrderedDict()


def _maintenant():
    return time.monotonic()


def _cle(kind_id, tablename, filtre_batiments):
    return (int(kind_id), str(tablename), bool(filtre_batiments))


def obtenir(kind_id, tablename, filtre_batiments, fabrique):
    """Le SQL compilé mémorisé, ou le résultat de `fabrique()` mémorisé.

    `fabrique` est appelée **hors du verrou** : elle fait des requêtes, et la
    tenir sous verrou sérialiserait les compilations concurrentes au lieu de
    les éviter. Deux appels simultanés sur un cache froid compileront donc deux
    fois — sans conséquence, le résultat est identique.
    """
    cle = _cle(kind_id, tablename, filtre_batiments)
    maintenant = _maintenant()

    with _verrou:
        entree = _entrees.get(cle)
        if entree is not None and maintenant - entree[1] < DUREE_DE_VIE:
            _entrees.move_to_end(cle)
            return entree[0]

    compiled = fabrique()
    taille = len(compiled.get("sql") or "")

    with _verrou:
        _entrees[cle] = (compiled, _maintenant(), taille)
        _entrees.move_to_end(cle)
        _elaguer()
    return compiled


def _elaguer():
    """Oublie les plus anciennement servies jusqu'à tenir dans le budget.

    Appelée sous verrou. Garde toujours la dernière entrée posée, même si elle
    excède à elle seule le budget : la refuser ne libérerait rien et ferait
    recompiler le kind le plus cher à chaque appel.
    """
    total = sum(e[2] for e in _entrees.values())
    while total > BUDGET_CARACTERES and len(_entrees) > 1:
        cle, (_compiled, _horodatage, taille) = _entrees.popitem(last=False)
        total -= taille
        logger.info("SQL compilé : entrée oubliée faute de place (kind_id=%s, groupe=%s, "
                    "filtre=%s, %d caractères)", cle[0], cle[1], cle[2], taille)


def invalider(kind_id=None):
    """Oublie le SQL d'un kind, pour tous les groupes — ou tout le cache.

    Branché sur `kind_analysis_cache.abonner` en bas de ce fichier : les trois
    points d'invalidation de l'import n'ont rien à savoir de ce cache-ci.
    """
    with _verrou:
        if kind_id is None:
            if _entrees:
                logger.info("SQL compilé : cache entièrement vidé")
            _entrees.clear()
            return
        cible = int(kind_id)
        oubliees = [cle for cle in _entrees if cle[0] == cible]
        for cle in oubliees:
            _entrees.pop(cle, None)
        if oubliees:
            logger.info("SQL compilé : cache vidé pour kind_id=%s (%d entrée(s))",
                        cible, len(oubliees))


def etat():
    """Ce que le cache contient — pour un diagnostic, jamais pour une décision."""
    with _verrou:
        maintenant = _maintenant()
        return {
            "budget_caracteres": BUDGET_CARACTERES,
            "caracteres_gardes": sum(e[2] for e in _entrees.values()),
            "entrees": [
                {"kind_id": cle[0], "groupe": cle[1], "filtre_batiments": cle[2],
                 "caracteres": taille, "age_s": round(maintenant - horodatage, 1)}
                for cle, (_compiled, horodatage, taille) in _entrees.items()
            ],
        }


from .. import kind_analysis_cache  # noqa: E402 — après la définition d'invalider

kind_analysis_cache.abonner(invalider)
