"""Supprime toutes les cartes GeoJSON chargées : l'import passe aux lots.

**Pourquoi tout supprimer.** Les cartes chargées jusqu'ici suivaient une
convention de fichier préparé — l'attribut `value` lu sous le bâtiment, une
`colorvalue` pour la couleur, un `spa_id` suffixé `_paquetN` *dans* les
propriétés et cherché par `LIKE`. L'import par lots range le lot dans sa propre
colonne, laisse les propriétés intactes et calcule un profil des attributs à
la finalisation. Adapter l'existant aurait voulu dire extraire les `spa_id` du
JSON, ôter les suffixes, recalculer les profils : un second chemin à garder
pour des fichiers qui se réimportent. La suppression a été acceptée.

**Ce qui est supprimé** :

- chaque table nommée par le registre (`pyabcd.map.name_table`) ;
- les tables orphelines d'un import interrompu : `map_…` qui portent la
  colonne `coordxmin`, signature d'une table de features. Ce double critère
  évite de toucher une autre table dont le nom commencerait par `map_` ;
- toutes les lignes du registre `pyabcd.map`, qui reste en place.

**Irréversible** : le retour arrière ne recrée rien. Faire un instantané de la
base avant d'appliquer, et garder les fichiers sources pour les réimporter.

Les catégories des templates de page carte qui citaient ces cartes ne cassent
rien : le paramétrage les montre déjà « introuvable, conservé ».

Après la migration, redémarrer le backend : le cache de schéma
(`BDD_schema_cache`) est propre à chaque processus et connaît encore les
tables supprimées.

Écrite à la main : à contrôler sur le devbox par

    python manage.py makemigrations --check --dry-run

qui doit répondre « No changes detected » (aucun modèle n'est touché).
"""
import re

from django.db import migrations

MOTIF_TABLE_CARTE = re.compile(r"^map_[a-z0-9_]+$")


def _tables_de_cartes(cursor):
    tables = set()
    cursor.execute("SELECT to_regclass('pyabcd.map')")
    if cursor.fetchone()[0] is not None:
        cursor.execute("SELECT DISTINCT name_table FROM pyabcd.map WHERE name_table IS NOT NULL")
        tables.update(r[0] for r in cursor.fetchall())
    cursor.execute(
        "SELECT table_name FROM information_schema.columns "
        "WHERE table_schema = 'pyabcd' AND column_name = 'coordxmin' "
        "AND table_name LIKE 'map\\_%%'"
    )
    tables.update(r[0] for r in cursor.fetchall())
    return sorted(t for t in tables if t and MOTIF_TABLE_CARTE.match(t))


def supprimer_les_cartes(apps, schema_editor):
    # `pyabcd.*` est propre à PostgreSQL : sur tout autre moteur on ne fait
    # rien plutôt que d'échouer (même garde que 0016).
    if schema_editor.connection.vendor != "postgresql":
        return
    from psycopg2 import sql

    with schema_editor.connection.cursor() as cursor:
        for table in _tables_de_cartes(cursor):
            # CASCADE emporte la séquence SERIAL de la table, qu'elle possède.
            cursor.execute(sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(
                sql.Identifier("pyabcd", table)
            ))
        cursor.execute("SELECT to_regclass('pyabcd.map')")
        if cursor.fetchone()[0] is not None:
            cursor.execute("DELETE FROM pyabcd.map")


class Migration(migrations.Migration):

    dependencies = [
        ("pyabcd", "0030_retrait_albert_cle_utilisateur"),
    ]

    operations = [
        migrations.RunPython(supprimer_les_cartes, migrations.RunPython.noop),
    ]
