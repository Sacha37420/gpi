"""
Stockage des erreurs de calcul par groupe : table `{tablename}errors`.

Quatrième table du groupe, à côté de `{tablename}inputs` / `{tablename}indicators`
/ `{tablename}default` et suivant exactement la même convention : clé primaire
`id` partagée avec `{tablename}inputs.id` (id du bâtiment/entité), écrite par
`upsert_multiple_rows` (ON CONFLICT (id) DO UPDATE).

Schéma : UNE COLONNE PAR KIND, nommée `kind_<kind_id>`, de type JSONB. Elle
contient la liste des éléments en échec du kind pour ce bâtiment, et elle est
INTÉGRALEMENT REMPLACÉE à chaque calcul de ce kind pour ce bâtiment — pas
d'append, pas d'historique. Un calcul redevenu bon écrit donc `[]`, ce qui
efface les erreurs précédentes.

Distinguer les trois états à la lecture :
- ligne absente / colonne NULL : ce kind n'a jamais été calculé pour ce
  bâtiment (≠ « aucune erreur »).
- `[]` : calculé, aucune erreur.
- liste non vide : les éléments en échec du dernier calcul.

Format d'une entrée (cf. décision de stockage du 2026-08-26 — on ne mémorise
que les NOMS, la remontée vers les inputs suspects est recalculée à la lecture
par `Excel/error_dependencies.py`, donc toujours cohérente avec les formules
actuelles) :

    {"target": "indicator"|"default", "column": "<colonne SQL>",
     "name": "<libellé lisible>", "excel_simple_name": "<cellule>"}

Cas particulier `target = "building"` : le moteur SQL a échoué et le repli
Python a pris la main (cf. `engine_switch.py`). Ce moteur ne sait dire que
« ce bâtiment a échoué », sans nommer de colonne — `column`/`name` valent alors
None et `message` porte l'erreur brute. On l'enregistre quand même : taire
l'échec ferait écrire `[]`, c'est-à-dire « aucune erreur », ce qui serait faux.
"""
import json
import logging

from ..Database.BDD import database

logger = logging.getLogger(__name__)

TABLE_SUFFIX = "errors"


def errors_table_name(group_basename: str) -> str:
    return f"{group_basename}{TABLE_SUFFIX}"


def kind_column(kind_id: int) -> str:
    """Nom de la colonne d'un kind. Minuscules et <= 63 caractères, seules
    contraintes imposées par BDDSet.add_column."""
    return f"kind_{int(kind_id)}"


def element_entry(target: str, column: str, name: str = None, excel_simple_name: str = None) -> dict:
    return {
        "target": target,
        "column": column,
        "name": name,
        "excel_simple_name": excel_simple_name,
    }


def building_entry(message: str) -> dict:
    return {
        "target": "building",
        "column": None,
        "name": None,
        "excel_simple_name": None,
        "message": message,
    }


def write_kind_errors(group_basename: str, kind_id: int, bat_ids: list, errors_by_bat: dict):
    """
    Remplace la colonne du kind pour TOUS les `bat_ids` fournis : ceux absents
    de `errors_by_bat` reçoivent `[]` (calculés sans erreur), ce qui efface le
    résultat d'un calcul précédent.

    Ne lève pas : l'écriture des erreurs ne doit jamais faire échouer un calcul
    par ailleurs réussi — mais journalise, car un échec silencieux laisserait
    croire à tort « aucune erreur » côté lecture. Retourne le nom de la colonne
    écrite, ou None si rien n'a pu être écrit.
    """
    if not bat_ids:
        return None

    column = kind_column(kind_id)
    updates = [
        {column: json.dumps(errors_by_bat.get(b, []), ensure_ascii=False)}
        for b in bat_ids
    ]
    try:
        from django.db import transaction
        # Savepoint : calculateForce tourne dans le atomic() englobant de
        # CurrentUserMiddleware (toute la requête). BDD.py tente déjà un
        # connection.rollback() sur erreur, mais Django l'interdit et lève
        # TransactionManagementError dès qu'un atomic() est actif — ce
        # rollback est donc silencieusement inopérant en pratique (avalé par
        # le except de BDD.py), et sans savepoint ici, un échec d'écriture
        # laisserait la transaction "aborted" pour le reste de la requête
        # (les kinds suivants), malgré ce except qui prétend absorber l'échec.
        with transaction.atomic():
            DB = database(errors_table_name(group_basename))
            DB.set().upsert_multiple_rows(
                rows_ids=list(bat_ids), updates=updates, column_types={column: "JSONB"},
            )
        return column
    except Exception:
        logger.exception(
            "Échec de l'écriture des erreurs de calcul (table=%s, kind_id=%s, %d bâtiments)",
            errors_table_name(group_basename), kind_id, len(bat_ids),
        )
        return None


def read_kind_errors(group_basename: str, bat_ids: list, kind_ids: list) -> dict:
    """
    {bat_id: {kind_id: liste|None}} — None signifiant « jamais calculé » (ligne
    absente ou colonne NULL/absente), à distinguer de `[]` (« calculé, aucune
    erreur »).
    """
    result = {b: {k: None for k in kind_ids} for b in bat_ids}
    DB = database(errors_table_name(group_basename))
    if not DB.check().exist():
        return result

    existing = set(DB.get().get_columns())
    wanted = {kind_column(k): k for k in kind_ids if kind_column(k) in existing}
    if not wanted:
        return result

    for row in DB.get_rows_from_attr("id", list(bat_ids)):
        bat_id = row.get("id")
        if bat_id not in result:
            continue
        for col, kind_id in wanted.items():
            raw = row.get(col)
            if raw is None:
                continue
            if isinstance(raw, str):
                try:
                    raw = json.loads(raw)
                except ValueError:
                    continue
            result[bat_id][kind_id] = raw
    return result
