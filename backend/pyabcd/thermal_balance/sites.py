"""Bâtiments d'un groupe, vus par le module (to_do § 5, lot 1).

Un « bâtiment » du module est un couple (Id Site, Id Batiment) de la table
d'inputs du groupe ; il couvre une ligne par section. Ce module lit ces
lignes, les regroupe par couple et calcule leur point moyen.

**Lecture par `django.db.connection`, pas par le DAO `database()`**, pour la
raison donnée en tête de `cleanup.py` : `BDDCheck.exist()` et
`BDDGet.get_columns()` avalent leurs erreurs et répondent « n'existe pas ».
Ici ce serait le mauvais sens deux fois. La liste afficherait « aucun
bâtiment » pour une lecture ratée ; et l'ouverture d'une étude, qui
resynchronise ses liens sur ce qu'elle lit, retirerait tous les liens d'une
étude parce qu'une requête a échoué. Une lecture qui échoue lève donc, et rien
n'est écrit.

**Normalisation des identifiants, faite en SQL et une seule fois** (`_KEY`) :
la valeur est convertie en texte — le catalogue déclare `Id Site` et
`Id Batiment` en 'str', donc en TEXT, mais une table créée à partir d'un
catalogue différent pourrait les porter en nombre —, débarrassée de ses espaces
de bord, et une chaîne vide vaut absence. La liste et l'ouverture emploient la
même expression : un bâtiment proposé à l'écran s'ouvre toujours.

**Lignes « potentielles »** : une ligne dont les trois identifiants se
terminent par `_POT` est une copie de scénario, que le reste de pyabcd écarte
des listes de bâtiments (`Groups.get_bats_id`). Le module les écarte aussi.

Aucun import de `pyabcd.api` au niveau du module : voir `cleanup._schema()`.
"""
import re
from dataclasses import dataclass

from django.db import connection

from .cleanup import _inputs_table, _schema, _table_exists, summarize_coordinates

# Au-delà, les lignes d'un même bâtiment décrivent peut-être des bâtiments
# différents, ou l'une d'elles est mal géolocalisée (to_do § 5, lot 1).
DISPERSION_WARNING_M = 50.0

POTENTIAL_SUFFIX = '_POT'


class GroupNotFound(Exception):
    """Le groupe n'existe pas dans `usergroup`."""


class InputsUnavailable(Exception):
    """La table d'inputs du groupe ne se prête pas à la lecture (message pour l'utilisateur)."""


@dataclass
class InputRow:
    bat_id: int
    id_site: str | None
    id_batiment: str | None
    id_section: str | None
    latitude: object
    longitude: object


def _columns():
    """Noms de colonnes de la table d'inputs, par `simplify` comme partout dans pyabcd.

    `simplify` ne rend que des lettres minuscules : ces noms sont interpolables
    tels quels dans une requête.
    """
    from ..api.v1.Utils.Text import simplify  # différé : voir cleanup._schema()
    return {
        'site': simplify("Id Site"),
        'batiment': simplify("Id Batiment"),
        'section': simplify("Id Section"),
        'latitude': simplify("_latitude_"),
        'longitude': simplify("_longitude_"),
    }


def group_tablename(group_id):
    """Préfixe des tables du groupe. Lève `GroupNotFound` si le groupe n'existe pas."""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT tablename FROM {_schema()}.usergroup WHERE id = %s", [group_id])
        row = cursor.fetchone()
    if row is None:
        raise GroupNotFound(f"Le groupe {group_id} n'existe pas.")
    return row[0]


def _existing_columns(tablename):
    """Colonnes réelles de la table d'inputs du groupe.

    Le DAO crée les tables sans guillemets : Postgres a rangé leur nom en
    minuscules, et c'est sous cette forme qu'on le cherche.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s",
            [_schema().lower(), f"{tablename}inputs".lower()],
        )
        return {row[0] for row in cursor.fetchall()}


def _key(column):
    """Identifiant normalisé : texte, sans espaces de bord, NULL si vide."""
    return f"NULLIF(btrim({column}::text), '')"


def _ends_with_pot(column):
    return f"COALESCE(right({column}::text, {len(POTENTIAL_SUFFIX)}) = '{POTENTIAL_SUFFIX}', false)"


def read_rows(group_id, id_site=None, id_batiment=None):
    """Lignes d'inputs du groupe, potentielles exclues.

    Avec `id_site` et `id_batiment`, seulement celles de ce bâtiment — comparés
    après la même normalisation que la liste. Rend (tablename, [InputRow, ...]),
    triées par id. Une table d'inputs absente rend une liste vide : le groupe
    n'a encore aucun bâtiment.

    Lève `GroupNotFound`, `InputsUnavailable` (nom de table inexploitable,
    colonne d'identifiant absente), ou l'erreur de base telle quelle.
    """
    tablename = group_tablename(group_id)
    table = _inputs_table(tablename)
    if table is None:
        raise InputsUnavailable(
            f"Le nom des tables du groupe {group_id} n'est pas exploitable ({tablename!r})."
        )
    if not _table_exists(table):
        return tablename, []

    names = _columns()
    existing = _existing_columns(tablename)
    missing = [names[key] for key in ('site', 'batiment') if names[key] not in existing]
    if missing:
        raise InputsUnavailable(
            "La table d'inputs du groupe n'a pas de colonne "
            + " ni de colonne ".join(missing)
            + " : ses bâtiments ne peuvent pas être identifiés par site et bâtiment."
        )

    def optional(key):
        return names[key] if names[key] in existing else 'NULL'

    site, batiment, section = names['site'], names['batiment'], optional('section')
    potential = (
        f"({_ends_with_pot(site)} AND {_ends_with_pot(batiment)} AND {_ends_with_pot(section)})"
    )
    sql = (
        f"SELECT id, {_key(site)}, {_key(batiment)}, {_key(section)}, "
        f"{optional('latitude')}, {optional('longitude')} "
        f"FROM {table} WHERE NOT {potential}"
    )
    params = []
    if id_site is not None or id_batiment is not None:
        sql += f" AND {_key(site)} = %s AND {_key(batiment)} = %s"
        params = [id_site, id_batiment]
    sql += " ORDER BY id"

    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = [InputRow(*row) for row in cursor.fetchall()]
    return tablename, rows


def coordinate_warnings(summary, rows_count):
    """Avertissements sur le point moyen d'un bâtiment, rédigés pour la page.

    Une liste de {'code', 'message'} : la liste des bâtiments et l'ouverture
    d'une étude disent la même chose avec les mêmes mots.
    """
    warnings = []
    if summary['latitude'] is None:
        warnings.append({
            'code': 'no_coordinates',
            'message': (
                "Aucune ligne de ce bâtiment n'a de latitude et de longitude exploitables : "
                "l'environnement ne peut pas être situé. Renseignez-les par l'API Adresse "
                "(bouton du formulaire bâtiment) ou par la collecte RNB (Bâtiments › Usage "
                "avancé › Collecte via API), puis rouvrez l'étude. Le module ne propose pas "
                "de saisie libre de coordonnées."
            ),
        })
        return warnings
    if summary['rows_excluded']:
        warnings.append({
            'code': 'rows_without_coordinates',
            'message': (
                f"{summary['rows_excluded']} ligne(s) sur {rows_count} n'ont pas de coordonnées "
                f"exploitables et sont écartées du point moyen."
            ),
        })
    if summary['dispersion_m'] is not None and summary['dispersion_m'] > DISPERSION_WARNING_M:
        warnings.append({
            'code': 'dispersion',
            'message': (
                f"Une ligne de ce bâtiment est à {summary['dispersion_m']:.0f} m du point moyen "
                f"(plus de {DISPERSION_WARNING_M:.0f} m) : les sections décrivent peut-être des "
                f"bâtiments différents, ou l'une d'elles est mal géolocalisée."
            ),
        })
    return warnings


def describe_building(rows):
    """Point moyen et avertissements d'un bâtiment, à partir de ses lignes."""
    summary = summarize_coordinates([(row.latitude, row.longitude) for row in rows])
    return {
        'rows': len(rows),
        'coordinates': summary,
        'warnings': coordinate_warnings(summary, len(rows)),
    }


def _natural_key(text):
    """« S2 » avant « S10 » : les identifiants mêlent souvent lettres et numéros."""
    return [(0, int(part), '') if part.isdigit() else (1, 0, part.casefold())
            for part in re.split(r'(\d+)', text)]


def list_buildings(group_id):
    """Bâtiments du groupe, groupés par site.

    Rend {'sites': [{'id_site', 'buildings': [{'id_batiment', 'bat_ids',
    'rows', 'coordinates', 'warnings'}]}], 'rows_without_key': n} —
    `rows_without_key` compte les lignes sans Id Site ou sans Id Batiment,
    qu'aucune étude ne peut couvrir.
    """
    _tablename, rows = read_rows(group_id)
    grouped, without_key = {}, 0
    for row in rows:
        if row.id_site is None or row.id_batiment is None:
            without_key += 1
            continue
        grouped.setdefault(row.id_site, {}).setdefault(row.id_batiment, []).append(row)

    sites = []
    for id_site in sorted(grouped, key=_natural_key):
        buildings = []
        for id_batiment in sorted(grouped[id_site], key=_natural_key):
            building_rows = grouped[id_site][id_batiment]
            building = {'id_batiment': id_batiment, 'bat_ids': [row.bat_id for row in building_rows]}
            building.update(describe_building(building_rows))
            buildings.append(building)
        sites.append({'id_site': id_site, 'buildings': buildings})
    return {'sites': sites, 'rows_without_key': without_key}
