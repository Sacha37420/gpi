# -*- coding: utf-8 -*-
"""
Le registre des cartes (`pyabcd.map`) et ses tables de features — accès base.

Ce qui est pur (lots, profil) vit dans `map_lots.py` ; ce module-ci n'est que
la plomberie qui le relie à PostgreSQL.

**Colonnes du registre.** `map` n'est pas un modèle Django : la table est
créée à la volée par la couche `database`, et ses colonnes ajoutées quand une
écriture les nomme. Celles qu'emploie l'import par lots sont garanties ici, sur
le modèle de `maptemplate` dans `group_set_maptemplate` :

- `type` : `geojson` (et, à venir, `wfs`) ;
- `profil` : le profil des attributs, JSON (cf. `map_lots.Profileur`) ;
- `lots` : nombre de features par lot, JSON — petit, relu par `/v1/maplist` ;
- `features_count` : le compte, pour que `/v1/maplist` ne relise plus toutes
  les lignes de toutes les cartes à chaque appel.

**Colonnes des tables de features** ajoutées par l'import : `spa_id` (le lot),
`import_id` et `paquet`.

Tout nom de table interpolé dans du SQL passe par `map_lots.table_valide` puis
par `psycopg2.sql.Identifier` : il vient du registre, mais le registre est une
table que d'autres écritures ont pu toucher.
"""
import json
import logging

import psycopg2.sql as sql

from ...Database.BDD import database
from ...Database import BDD_schema_cache as schema_cache
from .map_lots import Profileur, table_valide

logger = logging.getLogger(__name__)

SCHEMA = "pyabcd"

COLONNES_REGISTRE = {
    "type": "TEXT",
    "profil": "TEXT",
    "lots": "TEXT",
    "features_count": "BIGINT",
    # Règles cartographiques par défaut de ce fond, communes à tous les
    # groupes (cf. map_regles_defaut.py). Elles disparaissent avec le fond.
    "regles_defaut": "TEXT",
    # Une source WFS (cf. map_wfs.py) : pas de table, l'adresse du service, la
    # couche, son format GeoJSON, ses attributs et sa propriété géométrique.
    "url_wfs": "TEXT",
    "couche_wfs": "TEXT",
    "format_wfs": "TEXT",
    "attributs_wfs": "TEXT",
    "geometrie_wfs": "TEXT",
}

#: Taille des tranches lues pour calculer un profil : borne la mémoire d'une
#: carte de plusieurs dizaines de milliers de features.
TRANCHE = 5000


def identifiant(table):
    if not table_valide(table):
        raise ValueError(f"Nom de table de carte inattendu : {table!r}")
    return sql.Identifier(SCHEMA, table)


def assurer_colonnes_registre(DB_map):
    """Ajoute au registre les colonnes de l'import par lots qui lui manquent."""
    if not DB_map.check().exist():
        return
    existantes = DB_map.get_columns()
    for colonne, type_sql in COLONNES_REGISTRE.items():
        if colonne not in existantes:
            DB_map.set().add_column(colonne, type_sql)


def ligne_de_carte(nom):
    """La ligne de registre d'une carte, ou `None`. La plus ancienne si doublon."""
    DB_map = database("map")
    if not DB_map.check().exist():
        return None
    lignes = DB_map.get_rows_from_attr("name", nom) or []
    if not lignes:
        return None
    return sorted(lignes, key=lambda l: l.get("id") or 0)[0]


def compter_features(table, condition=None, params=None):
    """`SELECT COUNT(*)` sur une table de features. 0 si la table n'existe pas."""
    DB = database(table)
    if not DB.check().exist():
        return 0
    requete = sql.SQL("SELECT COUNT(*) FROM {}").format(identifiant(table))
    if condition is not None:
        requete = requete + sql.SQL(" WHERE ") + condition
    ligne = DB.executeone(requete, params or [])
    return int(ligne[0]) if ligne else 0


def colonnes_de_lot_presentes(table):
    """La table porte-t-elle déjà les colonnes de l'import par lots ?"""
    colonnes = database(table).get_columns()
    return all(c in colonnes for c in ("spa_id", "import_id", "paquet"))


def calculer_profil(table):
    """Profil de toute la carte, lu par tranches d'identifiants croissants."""
    DB = database(table)
    profileur = Profileur()
    if not DB.check().exist():
        return profileur.rendre()
    avec_lot = "spa_id" in DB.get_columns()
    colonnes = sql.SQL("id, properties, spa_id") if avec_lot else sql.SQL("id, properties, NULL")
    requete = sql.SQL("SELECT {} FROM {} WHERE id > %s ORDER BY id LIMIT %s").format(
        colonnes, identifiant(table)
    )
    dernier = 0
    while True:
        lignes = DB.executeall(requete, [dernier, TRANCHE])
        if not lignes:
            break
        for id_, proprietes, lot in lignes:
            dernier = id_
            try:
                objet = json.loads(proprietes) if isinstance(proprietes, str) else proprietes
            except (TypeError, ValueError):
                objet = None
            profileur.ajouter(objet, lot)
        if len(lignes) < TRANCHE:
            break
    return profileur.rendre()


def enregistrer_profil(ligne, profil):
    """Écrit profil, lots et compte dans la ligne de registre de la carte."""
    DB_map = database("map")
    assurer_colonnes_registre(DB_map)
    DB_map.update_row(ligne["id"], {
        "profil": json.dumps(profil, ensure_ascii=False),
        "lots": json.dumps(profil.get("lots", {}), ensure_ascii=False),
        "features_count": int(profil.get("features", 0)),
    })


def supprimer_carte_si_vide(nom, table):
    """Retire une carte sans aucune feature : sa table et ses lignes de registre.

    Rend vrai si la carte a été retirée. Sert après l'annulation du premier
    import d'une carte, qui a créé la ligne de registre avant toute feature.
    """
    if compter_features(table) > 0:
        return False
    DB = database(table)
    if DB.check().exist():
        DB.execute(sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(identifiant(table)))
        schema_cache.invalidate(SCHEMA, table)
    DB_map = database("map")
    for ligne in DB_map.get_rows_from_attr("name", nom) or []:
        DB_map.delete_row(ligne["id"])
    return True


# ── Accusés de réception des paquets ─────────────────────────────────────────
#
# La finalisation doit savoir quels paquets d'un import sont arrivés. Les
# compter dans la table de features ne suffit pas : un paquet dont toutes les
# features ont été écartées (géométrie absente, conversion de CRS impossible)
# n'y laisse aucune ligne, et l'import serait annulé à tort, indéfiniment.
#
# Le nom ne commence pas par `map_` : c'est le préfixe des tables de features,
# que la migration 0031 et `table_valide` reconnaissent.

TABLE_RECUS = "carte_import_paquet"


def noter_paquet(import_id, table, paquet, features, ecartees):
    """Note qu'un paquet a été traité jusqu'au bout. Une relance remplace l'accusé."""
    DB = database(TABLE_RECUS)
    if DB.check().exist():
        DB.delete_rows_where([["import_id", "=", import_id], ["paquet", "=", int(paquet)]])
    DB.add_row({
        "import_id": import_id,
        "table_name": table,
        "paquet": int(paquet),
        "features": int(features),
        "ecartees": int(ecartees),
    })


def paquets_recus(import_id, table):
    """Accusés de réception d'un import : `{paquet: (features, écartées)}`."""
    DB = database(TABLE_RECUS)
    if not DB.check().exist():
        return {}
    recus = {}
    for ligne in DB.get_rows_where([["import_id", "=", import_id], ["table_name", "=", table]]) or []:
        try:
            recus[int(ligne["paquet"])] = (int(ligne.get("features") or 0), int(ligne.get("ecartees") or 0))
        except (TypeError, ValueError):
            continue
    return recus


def oublier_import(import_id):
    """Retire les accusés d'un import finalisé ou annulé."""
    DB = database(TABLE_RECUS)
    if DB.check().exist():
        DB.delete_rows_where([["import_id", "=", import_id]])


def lire_json(ligne, colonne, defaut):
    brut = (ligne or {}).get(colonne)
    if not brut:
        return defaut
    try:
        return json.loads(brut) if isinstance(brut, str) else brut
    except (TypeError, ValueError):
        logger.warning("Registre des cartes : colonne %s illisible pour %s",
                       colonne, (ligne or {}).get("name"))
        return defaut
