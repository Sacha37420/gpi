"""Le verdict des règles de conseil, écrit à l'import, relu à l'affichage.

**Pourquoi stocker.** Décider si une condition est structurellement toujours
vraie demande de résoudre chaque vote, de remonter à l'input consolidé, de lire
son domaine déclaré et de borner la somme sur ce domaine. C'est une analyse de
classeur, pas une requête d'affichage : la refaire à chaque ouverture d'écran
reviendrait à payer l'import à chaque regard, et à faire dépendre un temps de
réponse d'un travail qui ne change qu'au réimport.

Donc : le vérificateur d'import produit le verdict, cette table le garde,
l'écran le lit.

**Et quand rien n'a été écrit ?** Les treize méthodes en place ont été
importées avant que ce verdict existe, et personne ne les réimportera pour un
écran. La lecture le dit alors franchement — `source: "calcule_a_la_demande"` —
et l'appelant recalcule. Une table vide n'est pas « aucune règle constante » ;
c'est « on ne sait pas encore », et les deux ne s'affichent pas de la même
façon.

Trois états, comme pour les erreurs de calcul :

- aucune ligne pour ce kind  → jamais analysé
- une ligne par colonne      → analysé
- `verdict = 'indecidable'`  → analysé, et la forme n'a pas été reconnue
"""

import json
import logging

from ..Database.BDD import database

logger = logging.getLogger(__name__)

TABLE = "conseilregles"


def _db():
    return database(TABLE)


def ensure_table():
    """Crée la table si elle manque. À appeler hors `transaction.atomic()`.

    Même geste que `calculation_add._ensure_metadatas_table` : le DDL doit être
    auto-commité, sans quoi un rollback de la transaction d'import emporterait
    la table avec les données.
    """
    db = _db()
    if db.exist():
        return
    db.execute(f"""
        CREATE TABLE IF NOT EXISTS {TABLE} (
            id BIGSERIAL PRIMARY KEY,
            kind_id INTEGER NOT NULL,
            indicator_name TEXT,
            cellule TEXT,
            numero TEXT,
            verdict TEXT,
            raison TEXT,
            seuil DOUBLE PRECISION,
            operateur TEXT,
            votes TEXT,
            champs TEXT,
            analyse_le TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    logger.info("Table %s créée", TABLE)


def effacer_kind(kind_id: int):
    """Les règles d'un kind, effacées avant réécriture.

    Appelé par l'import, au même endroit que `_cleanup_existing_data` : une
    règle qui survivrait à un réimport décrirait un classeur qui n'existe plus.
    """
    db = _db()
    if not db.exist():
        return
    for row in db.get_rows_from_attr("kind_id", kind_id):
        db.delete_row(row["id"])


def ecrire(kind_id: int, analyses: list):
    """Écrit le verdict de chaque colonne de conseil d'un kind.

    `analyses` est la liste rendue par `conseils.analyser_indicateur`, une
    entrée par indicateur de conseil.
    """
    ensure_table()
    effacer_kind(kind_id)
    db = _db()
    for analyse in analyses:
        for colonne in analyse["colonnes"]:
            condition = colonne["condition"]
            db.add_row({
                "kind_id": kind_id,
                "indicator_name": analyse.get("name"),
                "cellule": colonne["cellule"],
                "numero": colonne["numero"],
                "verdict": condition["verdict"],
                "raison": condition["raison"],
                "seuil": condition["seuil"],
                "operateur": condition["operateur"],
                "votes": json.dumps(condition["votes"], ensure_ascii=False),
                "champs": json.dumps(condition["champs"], ensure_ascii=False),
            })


def lire(kind_id: int):
    """`{cellule: verdict}` pour un kind, ou `None` s'il n'a jamais été analysé.

    `None` et `{}` ne disent pas la même chose, et l'appelant doit les
    distinguer : `None` = jamais analysé, `{}` = analysé, aucune colonne de
    conseil.
    """
    db = _db()
    if not db.exist():
        return None
    rows = db.get_rows_from_attr("kind_id", kind_id)
    if not rows:
        return None
    par_cellule = {}
    for row in rows:
        par_cellule[row.get("cellule")] = {
            "verdict": row.get("verdict"),
            "raison": row.get("raison"),
            "seuil": row.get("seuil"),
            "operateur": row.get("operateur"),
            "numero": row.get("numero"),
            "indicator_name": row.get("indicator_name"),
            "votes": _json(row.get("votes")),
            "champs": _json(row.get("champs")),
            "analyse_le": str(row.get("analyse_le")) if row.get("analyse_le") else None,
        }
    return par_cellule


def _json(brut):
    if not brut:
        return []
    try:
        return json.loads(brut)
    except (TypeError, ValueError):
        return []
