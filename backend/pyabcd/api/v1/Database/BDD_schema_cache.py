"""
Cache du schéma (existence de table + colonnes/types) pour éviter de requêter
`information_schema` à chaque add_row/update_row/get_rows_where/... (cf. Phase 1
to_do_calculate.md — "N+1 de schéma").

Portée : thread-local, vidé au début de chaque requête HTTP par
SchemaCacheMiddleware (pyabcd/cadriciel/api/middleware.py). Pour un script
autonome (hors requête HTTP, ex. backend/pyabcd/scripts/*), le cache vit pour la
durée du process — correct tant que toute mutation de schéma passe par
invalidate() (create_table/add_column/add_columns/_alter_column dans
BDD_set.py), mais ne protège pas contre un AUTRE process/worker qui modifierait
le schéma pendant l'exécution du script (risque déjà présent avant ce cache,
inhérent au déploiement multi-worker — hors périmètre de ce correctif).
"""
import threading

_local = threading.local()


def _store() -> dict:
    if not hasattr(_local, "tables"):
        _local.tables = {}
    return _local.tables


def _key(table_scheme: str, table_name: str):
    return (table_scheme, table_name)


def get_exists(table_scheme: str, table_name: str):
    """Retourne True/False si connu, None si pas encore en cache."""
    entry = _store().get(_key(table_scheme, table_name))
    return entry.get("exists") if entry else None


def set_exists(table_scheme: str, table_name: str, exists: bool):
    _store().setdefault(_key(table_scheme, table_name), {})["exists"] = exists


def get_columns(table_scheme: str, table_name: str):
    """Retourne la liste de colonnes si connue, None si pas encore en cache."""
    entry = _store().get(_key(table_scheme, table_name))
    return entry.get("columns") if entry else None


def set_columns(table_scheme: str, table_name: str, columns: list):
    _store().setdefault(_key(table_scheme, table_name), {})["columns"] = columns


def get_column_types(table_scheme: str, table_name: str):
    """Retourne le dict {colonne: type} si connu, None si pas encore en cache."""
    entry = _store().get(_key(table_scheme, table_name))
    return entry.get("column_types") if entry else None


def set_column_types(table_scheme: str, table_name: str, column_types: dict):
    _store().setdefault(_key(table_scheme, table_name), {})["column_types"] = column_types


def invalidate(table_scheme: str, table_name: str):
    """À appeler après toute mutation du schéma (CREATE TABLE / ADD COLUMN / ALTER COLUMN)."""
    _store().pop(_key(table_scheme, table_name), None)


def clear_all():
    """Vide le cache entier — appelé par SchemaCacheMiddleware au début de chaque requête HTTP."""
    _store().clear()
