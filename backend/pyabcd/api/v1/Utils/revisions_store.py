"""Le journal des éditions bornées — ce qui a changé, par qui, et pourquoi.

**C'est un prérequis, pas un ornement.** Aucun journal n'existait : ni auteur,
ni date, ni empreinte du fichier importé. Une première écriture en ligne
aurait donc été non annulable et non imputable, et c'est l'une des quatre
raisons qui ont fait écarter l'édition générale des formules. Les trois
éditions bornées qui restent autorisées — une constante scalaire, une règle
d'affichage de conseil générée depuis un formulaire, une métadonnée non
calculée — **supposent au préalable cette table**. La voici donc, et le motif
y est obligatoire.

Trois champs portent tout le poids :

- `motif` — refusé s'il est vide. Un diff sans motif ne se relit pas six mois
  plus tard.
- `avant` / `apres` — l'état des deux côtés, en texte. C'est ce qui permet de
  revenir, et de constater qu'un réimport a effacé une édition.

**Un avertissement que l'écriture doit répéter** : `_cleanup_existing_data`
efface sans trace à chaque réimport du classeur. Une règle publiée ici sera
donc détruite par le geste normal de la chaîne de fabrication. Le journal ne
l'empêche pas ; il permet de le voir, et de réappliquer.
"""

import logging
from datetime import datetime, timezone

from ..Database.BDD import database

logger = logging.getLogger(__name__)

TABLE = "revisions"

CIBLE_CONSEIL_REGLE = "conseil_regle"
CIBLE_CONSTANTE = "constante"
CIBLE_METADONNEE = "metadonnee"


def _db():
    return database(TABLE)


def ensure_table():
    """Crée la table si elle manque. À appeler hors `transaction.atomic()`."""
    db = _db()
    if db.exist():
        return
    db.execute(f"""
        CREATE TABLE IF NOT EXISTS {TABLE} (
            id BIGSERIAL PRIMARY KEY,
            kind_id INTEGER,
            cible TEXT NOT NULL,
            reference TEXT,
            auteur TEXT,
            motif TEXT NOT NULL,
            avant TEXT,
            apres TEXT,
            ecrit_le TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    logger.info("Table %s créée", TABLE)


class MotifManquant(ValueError):
    """Un motif vide n'est pas un motif."""


def ecrire(kind_id, cible: str, reference: str, auteur: str,
           motif: str, avant, apres) -> int:
    """Enregistre une révision. Lève `MotifManquant` si le motif est vide.

    L'appelant doit écrire la révision **avant** la modification elle-même, dans
    la même transaction : si la modification échoue, la révision disparaît avec
    elle ; si la révision échoue, la modification n'a pas lieu. Une
    modification sans trace est précisément ce que cette table existe pour
    rendre impossible.
    """
    if not motif or not str(motif).strip():
        raise MotifManquant(
            "Le motif est obligatoire : une modification sans motif ne se "
            "relit pas, et ne s'annule pas en connaissance de cause.")
    ensure_table()
    _db().add_row({
        "kind_id": kind_id,
        "cible": cible,
        "reference": reference,
        "auteur": auteur,
        "motif": str(motif).strip(),
        "avant": None if avant is None else str(avant),
        "apres": None if apres is None else str(apres),
        "ecrit_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    rows = _db().get_rows_where([["reference", "=", reference]])
    return max((r["id"] for r in rows), default=0)


def lire(kind_id=None, cible: str = None, reference: str = None) -> list:
    """L'historique, du plus récent au plus ancien."""
    db = _db()
    if not db.exist():
        return []
    conditions = []
    if kind_id is not None:
        conditions.append(["kind_id", "=", kind_id])
    if cible:
        conditions.append(["cible", "=", cible])
    if reference:
        conditions.append(["reference", "=", reference])
    rows = db.get_rows_where(conditions) if conditions else db.get_all_rows()
    return sorted(rows, key=lambda r: r.get("id") or 0, reverse=True)
