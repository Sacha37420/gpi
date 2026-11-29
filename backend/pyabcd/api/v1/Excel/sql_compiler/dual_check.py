"""
Phase 3 (to_do_calculate.md §2) — mode "double calcul + comparaison".

Activé par la variable d'environnement SQL_ENGINE_DUAL_CHECK=true : après
qu'un kind a été calculé et écrit normalement par le moteur Python
(ExcelCalculator, via calculateForce), compile et exécute AUSSI le
compilateur SQL pour le même kind/mêmes bâtiments, compare cellule par
cellule, logge les écarts (kind, bâtiment, cellule, valeur Python, valeur
SQL). Ne modifie JAMAIS le comportement observable de calculateForce : le
résultat retourné à l'appelant reste toujours celui du moteur Python. Toute
erreur ici (compilation SQL, exécution, timeout) est absorbée et logguée,
jamais propagée — une vérification annexe ne doit jamais faire échouer un
calcul qui a déjà réussi côté Python.

Ne PAS activer par défaut en production tant que la confiance n'est pas
établie (cf. to_do_calculate.md Phase 3 §2-3) : ce mode double le travail
(le moteur Python tourne toujours, SQL est un calcul EN PLUS, pas un
remplacement) et n'est donc pas gratuit en performance.

**Deux choses à savoir avant de s'en servir, et l'ordre compte.**

1. `_values_match` tenait un NULL d'échec SQL et un vide légitime Python pour
   un accord — c'est-à-dire exactement la distinction que cette vérification
   existe pour protéger. C'est corrigé ici. Activer le double calcul **avant**
   cette correction ajoutait du coût et une fausse assurance.
2. L'appel est gardé par `if not used_sql_engine:` dans
   `calculation_calculate`, et `SQL_ENGINE_KINDS` absente signifie « SQL pour
   tous les kinds ». Avec la configuration par défaut, cette fonction ne
   tourne donc **jamais**, sauf sur les kinds qui viennent de retomber en repli
   Python. Pour s'en servir réellement il faut aussi forcer `SQL_ENGINE_KINDS=`
   (vide) — et alors c'est une passe de recette, sur un échantillon borné par
   `MAX_BATIMENTS`, jamais un régime d'exécution.
"""
import logging
import os

logger = logging.getLogger(__name__)

ENABLED = os.getenv("SQL_ENGINE_DUAL_CHECK", "false").strip().lower() in ("true", "1", "yes")

TOLERANCE = 1e-9  # cf. to_do_calculate.md Phase 0 §3

#: Nombre maximal de bâtiments comparés en une passe.
#:
#: Le double calcul n'est pas gratuit : le moteur Python tourne toujours, le
#: SQL est un calcul **en plus**. Comparer un parc entier à chaque calcul
#: ajoute du coût sans ajouter d'information — une divergence de compilation se
#: voit sur un bâtiment. La vérification est donc **bornée** : une passe sur un
#: échantillon, pas une seconde exécution du parc.
MAX_BATIMENTS = int(os.getenv("SQL_ENGINE_DUAL_CHECK_MAX_BATS", "5"))


def _values_match(py_val, sql_val) -> bool:
    """Deux valeurs sont-elles d'accord ?

    **Un NULL SQL et un vide Python ne sont pas d'accord.** C'est la
    correction la plus importante de cette fonction, et elle inverse son
    verdict sur toute une classe de cas.

    Par la convention du compilateur (`expression_compiler`, et le commentaire
    de tête de `excel_sql_functions.sql`), un NULL en SQL signifie
    **exclusivement « échec propagé »** — jamais « valeur vide ». Côté Python,
    une chaîne vide est un résultat légitime. La version précédente tenait les
    quatre combinaisons de `None` et `""` pour un accord, et masquait donc
    exactement la divergence la plus grave : « Python a calculé un résultat
    vide, SQL a échoué ». Ce qui relativise fortement le « 0 divergence sur
    1 254 600 comparaisons » dont le moteur SQL tire sa confiance.

    Donc : `None` ≡ échec, `""` ≡ vide, et les deux ne se confondent plus.
    """
    py_echec = py_val is None
    sql_echec = sql_val is None
    if py_echec or sql_echec:
        return py_echec and sql_echec
    if py_val == "" or sql_val == "":
        return py_val == sql_val
    try:
        return abs(float(py_val) - float(sql_val)) <= TOLERANCE
    except (TypeError, ValueError):
        return str(py_val) == str(sql_val)


def dual_check_kind(kind_id, group_basename, bat_ids, ind_by_id, def_by_id):
    """
    Compare le résultat Python déjà calculé (ind_by_id/def_by_id : {bat_id:
    {colonne: valeur}}, exactement ce qui vient d'être écrit par
    calculateForce pour ce kind) à une exécution du compilateur SQL sur les
    mêmes bâtiments. N'écrit rien, ne lève jamais.
    """
    if not ENABLED:
        return
    # Passe bornée : un échantillon, pas le parc. Cf. MAX_BATIMENTS.
    bat_ids = list(bat_ids)[:MAX_BATIMENTS] if MAX_BATIMENTS > 0 else list(bat_ids)
    try:
        from django.db import connection, transaction
        from . import compiled_cache
        from .kind_compiler import KindCompiler, injecter_batiments
        from .expression_compiler import CompileError
        from .dependency_graph import CycleError

        # Filtré sur l'échantillon comparé (to_do_recalcul.md §3) : la version
        # d'origine calculait le parc entier pour n'en relire que MAX_BATIMENTS
        # lignes.
        compiled = compiled_cache.obtenir(
            kind_id, group_basename, True,
            lambda: KindCompiler(kind_id, group_basename, filtre_batiments=True).compile())
        sql = injecter_batiments(compiled["sql"], bat_ids)

        # Savepoint : calculateForce tourne dans le atomic() englobant de
        # CurrentUserMiddleware. Sans lui, une vraie erreur SQL ici — pourtant
        # absorbée par le except ci-dessous, cf. docstring "ne lève jamais" —
        # laisserait quand même la transaction Postgres "aborted" pour le
        # reste de la requête (les kinds suivants), malgré l'absence
        # d'exception observable côté Python.
        with transaction.atomic():
            with connection.cursor() as c:
                c.execute("SET LOCAL statement_timeout = 30000")
                c.execute(sql)
                cols = [d[0] for d in c.description]
                rows = c.fetchall()
        sql_by_id = {row[cols.index("id")]: dict(zip(cols, row)) for row in rows}

        n_checks = 0
        n_divergences = 0
        for bat_id in bat_ids:
            sql_row = sql_by_id.get(bat_id, {})
            for col, py_val in ind_by_id.get(bat_id, {}).items():
                sql_val = sql_row.get(f"ind__{col}")
                n_checks += 1
                if not _values_match(py_val, sql_val):
                    n_divergences += 1
                    logger.warning(
                        "SQL_ENGINE_DUAL_CHECK divergence kind_id=%s group=%s bat_id=%s "
                        "cellule=%s (indicators) python=%r sql=%r",
                        kind_id, group_basename, bat_id, col, py_val, sql_val,
                    )
            for col, py_val in def_by_id.get(bat_id, {}).items():
                sql_val = sql_row.get(f"def__{col}")
                n_checks += 1
                if not _values_match(py_val, sql_val):
                    n_divergences += 1
                    logger.warning(
                        "SQL_ENGINE_DUAL_CHECK divergence kind_id=%s group=%s bat_id=%s "
                        "cellule=%s (default) python=%r sql=%r",
                        kind_id, group_basename, bat_id, col, py_val, sql_val,
                    )

        log_fn = logger.warning if n_divergences else logger.info
        log_fn(
            "SQL_ENGINE_DUAL_CHECK kind_id=%s group=%s: %d comparaisons, %d divergence(s)",
            kind_id, group_basename, n_checks, n_divergences,
        )
    except (CompileError, CycleError) as e:
        logger.error("SQL_ENGINE_DUAL_CHECK échec de compilation kind_id=%s group=%s: %s", kind_id, group_basename, e)
    except Exception:
        logger.exception("SQL_ENGINE_DUAL_CHECK erreur inattendue kind_id=%s group=%s", kind_id, group_basename)
