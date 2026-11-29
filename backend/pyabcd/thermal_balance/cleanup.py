"""Nettoyage des études thermiques quand le parc change (to_do § 4.4).

Le lien entre une étude et les lignes d'inputs de son groupe (`tb_study_bat`)
n'est pas une contrainte SQL : la table cible change d'un groupe à l'autre.
C'est ce module qui tient l'intégrité, depuis trois points d'accroche :

- `on_bats_deleted`  — appelé par `bat_remove.py`, avant la suppression des lignes ;
- `on_group_deleted` — appelé par `group_remove.py`, avant celle du groupe ;
- `purge_orphans`    — filet de sécurité, après une suppression faite hors de
  ces deux endpoints (`v1/admin/delete-tables-by-prefix`, intervention en base).

Les colonnes réservées de la transversalité ne sont pas reprojetées ici (ce
module n'importe rien de `pyabcd.api`) mais par les appelants, une fois la
suppression faite : `bat_remove.py` pour les sites des lignes retirées, la
commande `tb_purge_orphans` pour `groups_touched`. Un groupe supprimé n'a plus
de table à vider.

Les lectures du parc passent ici par `django.db.connection` et non par le DAO
`database()` : `BDDCheck.exist()` et `BDDGet.get_columns()` avalent leurs
erreurs et répondent « n'existe pas » / « aucune colonne ». Pour une purge,
c'est le mauvais sens — une lecture en échec ferait supprimer des études.
Ici, une lecture qui échoue lève, et rien n'est supprimé.
"""
import logging
import math
import re

from django.db import DatabaseError, connection, transaction

from ..models import ThermalParcConfig, ThermalParcRun, ThermalResult, ThermalStudy, ThermalStudyBat

logger = logging.getLogger(__name__)

# Un nom de table n'est interpolé dans une requête qu'après ce contrôle.
_IDENTIFIER = re.compile(r'^[A-Za-z0-9_]+$')


def _schema():
    """Schéma des tables du parc.

    Import différé, comme celui de `simplify` plus bas : rien de `pyabcd.api`
    ne s'importe au chargement de ce module. `pyabcd/api/__init__.py` importe
    `bat_remove.py`, qui importe ce module — chargé en premier (depuis
    `manage.py shell`, par exemple), celui-ci déclencherait `pyabcd.api` avant
    d'avoir défini ses propres fonctions, et l'import échouerait.
    """
    from ..api.v1.Database.BDD import mainscheme
    return mainscheme

REASON_BATS_DELETED = (
    "Une partie des lignes du bâtiment a été supprimée du groupe : l'étude a été "
    "conservée, mais elle ne décrit peut-être plus le même bâtiment."
)
REASON_BATS_MISSING = (
    "Une partie des lignes du bâtiment n'existe plus dans le groupe : l'étude a été "
    "conservée, mais elle ne décrit peut-être plus le même bâtiment."
)


def _new_summary():
    return {'studies_deleted': 0, 'studies_updated': 0}


def _inputs_table(tablename):
    """Nom qualifié de la table d'inputs d'un groupe, ou None s'il n'est pas sûr.

    Sans guillemets, comme le DAO `database()` : les deux désignent ainsi la
    même table quelle que soit la casse du préfixe enregistré dans `usergroup`.
    """
    if not tablename or not _IDENTIFIER.match(str(tablename)):
        return None
    return f"{_schema()}.{tablename}inputs"


def _group_tables():
    """{id du groupe: préfixe de ses tables}. Lève si `usergroup` est illisible."""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT id, tablename FROM {_schema()}.usergroup")
        return {row[0]: row[1] for row in cursor.fetchall()}


def _table_exists(qualified_name):
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s)", [qualified_name])
        return cursor.fetchone()[0] is not None


def _existing_input_ids(tablename, bat_ids):
    """Ids de `bat_ids` encore présents dans la table d'inputs du groupe.

    Rend None quand le nom de table n'est pas exploitable (groupe mal formé) :
    l'appelant ne doit alors rien conclure. Une table absente, elle, rend un
    ensemble vide — c'est bien que toutes les lignes ont disparu.
    """
    table = _inputs_table(tablename)
    if table is None:
        return None
    if not _table_exists(table):
        return set()
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT id FROM {table} WHERE id = ANY(%s)", [list(bat_ids)])
        return {row[0] for row in cursor.fetchall()}


def _to_float(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip().replace(',', '.'))
    except ValueError:
        return None
    # NaN et infinis ne sont pas des coordonnées.
    return number if number == number and abs(number) != float('inf') else None


EARTH_RADIUS_M = 6371008.8


def distance_m(lat1, lon1, lat2, lon2):
    """Distance en mètres entre deux points (haversine), en degrés décimaux."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def _point(latitude, longitude):
    """(latitude, longitude) en flottants, ou None si la ligne n'est pas géolocalisée.

    Hors bornes, ou exactement (0, 0) — la valeur que laisse un géocodage raté,
    au large du golfe de Guinée — : ce n'est pas une position, et la compter
    déplacerait la moyenne de plusieurs milliers de kilomètres.
    """
    lat, lon = _to_float(latitude), _to_float(longitude)
    if lat is None or lon is None:
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    if lat == 0.0 and lon == 0.0:
        return None
    return lat, lon


def summarize_coordinates(pairs):
    """Point moyen d'un ensemble de lignes, et ce qu'il vaut.

    `pairs` : une paire (latitude, longitude) brute par ligne, telle que lue en
    base. Rend {'latitude', 'longitude', 'rows_used', 'rows_excluded',
    'dispersion_m'} — `dispersion_m` est la distance maximale d'une ligne
    retenue au point moyen. Sans aucune ligne géolocalisée, latitude,
    longitude et dispersion valent None.

    C'est le seul calcul de point moyen du module : `mean_coordinates` (D9),
    la liste des bâtiments et l'ouverture d'une étude passent tous par lui.
    """
    points, excluded = [], 0
    for latitude, longitude in pairs:
        point = _point(latitude, longitude)
        if point is None:
            excluded += 1
        else:
            points.append(point)
    summary = {
        'latitude': None, 'longitude': None,
        'rows_used': len(points), 'rows_excluded': excluded, 'dispersion_m': None,
    }
    if not points:
        return summary
    latitude = sum(lat for lat, _ in points) / len(points)
    longitude = sum(lon for _, lon in points) / len(points)
    summary['latitude'], summary['longitude'] = latitude, longitude
    summary['dispersion_m'] = max(distance_m(latitude, longitude, lat, lon) for lat, lon in points)
    return summary


def coordinate_summary(group_id, bat_ids, group_tables=None):
    """`summarize_coordinates` sur les lignes d'inputs `bat_ids` du groupe.

    Les ids absents de la table ne sont pas des lignes : ils ne sont comptés
    nulle part. Rend None quand la table est illisible (groupe ou table
    introuvable, colonnes absentes, requête en échec).
    """
    if not bat_ids:
        return None
    from ..api.v1.Utils.Text import simplify  # différé : voir _schema()
    try:
        # Savepoint : une requête en échec ici ne doit pas avorter la
        # transaction de la requête HTTP qui porte la suppression.
        with transaction.atomic():
            tables = group_tables if group_tables is not None else _group_tables()
            table = _inputs_table(tables.get(group_id))
            if table is None or not _table_exists(table):
                return None
            # simplify() ne rend que des lettres minuscules : interpolable tel quel.
            lat_col = simplify("_latitude_")
            lon_col = simplify("_longitude_")
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT {lat_col}, {lon_col} FROM {table} WHERE id = ANY(%s)",
                    [list(bat_ids)],
                )
                rows = cursor.fetchall()
    except DatabaseError:
        logger.warning(
            "Bilan thermique : coordonnées moyennes illisibles pour le groupe %s.",
            group_id, exc_info=True,
        )
        return None
    return summarize_coordinates(rows)


def mean_coordinates(group_id, bat_ids, group_tables=None):
    """Moyenne (latitude, longitude) des lignes d'inputs `bat_ids` du groupe.

    Les lignes sans coordonnées exploitables sont exclues. Rend None quand rien
    n'est calculable (groupe ou table introuvable, colonnes absentes, aucune
    ligne géolocalisée) : l'appelant garde alors les coordonnées qu'il avait.
    """
    summary = coordinate_summary(group_id, bat_ids, group_tables)
    if summary is None or summary['latitude'] is None:
        return None
    return summary['latitude'], summary['longitude']


def _settle(study_ids, reason, summary, group_tables=None):
    """Applique D9 aux études dont des liens viennent d'être retirés.

    Plus aucune ligne : l'étude est supprimée, et la cascade emporte son
    environnement, son bâtiment, sa météo, ses résultats, ses tâches. Sinon
    elle est conservée, ses coordonnées moyennes recalculées sur les lignes
    restantes, et elle passe « à revoir » avec ses résultats.
    """
    for study in ThermalStudy.objects.filter(pk__in=study_ids):
        remaining = list(study.bats.values_list('bat_id', flat=True))
        if not remaining:
            study.delete()
            summary['studies_deleted'] += 1
            continue
        coordinates = mean_coordinates(study.group_id, remaining, group_tables)
        if coordinates is not None:
            study.latitude, study.longitude = coordinates
        study.needs_review = True
        study.review_reason = reason
        study.save(update_fields=['latitude', 'longitude', 'needs_review', 'review_reason', 'updated_at'])
        ThermalResult.objects.filter(study=study).update(stale=True)
        summary['studies_updated'] += 1


def on_bats_deleted(group_id, bat_ids):
    """À appeler AVANT de supprimer les lignes `bat_ids` de la table d'inputs.

    Avant, et non après : les coordonnées moyennes d'une étude conservée se
    recalculent sur ses lignes restantes, qui doivent encore être lisibles — et
    `bat_remove.py` impose de vider les tables dérivées avant `inputs`.

    Rend {'studies_deleted': n, 'studies_updated': m}.
    """
    summary = _new_summary()
    bat_ids = [int(bat_id) for bat_id in bat_ids]
    if not bat_ids:
        return summary
    with transaction.atomic():
        links = ThermalStudyBat.objects.filter(group_id=group_id, bat_id__in=bat_ids)
        study_ids = sorted(set(links.values_list('study_id', flat=True)))
        if not study_ids:
            return summary
        links.delete()
        _settle(study_ids, REASON_BATS_DELETED, summary)
    return summary


def on_group_deleted(group_id):
    """À appeler avant de supprimer le groupe : supprime toutes ses études,
    sa configuration d'orchestration et ses passages de pipeline (lot 9 —
    `group_id` y est une clé logique, comme sur `tb_study`).

    Rend {'studies_deleted': n, 'studies_updated': 0}.
    """
    summary = _new_summary()
    with transaction.atomic():
        studies = ThermalStudy.objects.filter(group_id=group_id)
        summary['studies_deleted'] = studies.count()
        studies.delete()
        ThermalParcConfig.objects.filter(group_id=group_id).delete()
        ThermalParcRun.objects.filter(group_id=group_id).delete()
    return summary


def purge_orphans():
    """Supprime ce qui ne se rattache plus à rien dans le parc.

    - les études dont le groupe n'existe plus dans `usergroup` ;
    - les liens dont la ligne d'inputs n'existe plus, avec D9 pour leurs études.

    Refuse d'agir si `usergroup` est illisible (l'exception remonte) ou vide :
    une table vide signifierait « toutes les études sont orphelines », et c'est
    bien plus souvent une lecture ratée qu'un parc réellement vidé.

    Rend {'studies_deleted': n, 'studies_updated': m, 'links_removed': k,
    'groups_touched': [group_id, ...]}.
    """
    summary = _new_summary()
    summary['links_removed'] = 0
    # Groupes dont des études ont été supprimées ou passées « à revoir » : leurs
    # colonnes réservées (transversalité) sont à reprojeter, ce que fait la
    # commande — pas ce module, qui n'importe rien de `pyabcd.api`.
    summary['groups_touched'] = []
    with transaction.atomic():
        group_tables = _group_tables()
        if not group_tables:
            raise RuntimeError(
                "Purge refusée : la table usergroup ne contient aucun groupe. "
                "Toutes les études seraient supprimées."
            )

        orphans = ThermalStudy.objects.exclude(group_id__in=list(group_tables))
        summary['studies_deleted'] = orphans.count()
        orphans.delete()
        # Lot 9 : configuration et passages d'un groupe disparu suivent ses études.
        ThermalParcConfig.objects.exclude(group_id__in=list(group_tables)).delete()
        ThermalParcRun.objects.exclude(group_id__in=list(group_tables)).delete()

        group_ids = sorted(set(ThermalStudyBat.objects.values_list('group_id', flat=True)))
        for group_id in group_ids:
            links = ThermalStudyBat.objects.filter(group_id=group_id)
            bat_ids = set(links.values_list('bat_id', flat=True))
            existing = _existing_input_ids(group_tables.get(group_id), bat_ids)
            if existing is None:
                logger.warning(
                    "Bilan thermique : groupe %s sans nom de table exploitable, "
                    "ses études ne sont pas contrôlées.", group_id,
                )
                continue
            missing = bat_ids - existing
            if not missing:
                continue
            gone = links.filter(bat_id__in=missing)
            study_ids = sorted(set(gone.values_list('study_id', flat=True)))
            summary['links_removed'] += gone.count()
            gone.delete()
            _settle(study_ids, REASON_BATS_MISSING, summary, group_tables)
            summary['groups_touched'].append(group_id)
    return summary
