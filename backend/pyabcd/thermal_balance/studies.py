"""Ouverture d'une étude et resynchronisation de ses liens (to_do § 4.4, lot 1).

Ouvrir l'étude d'un couple (Id Site, Id Batiment) la crée si elle n'existe
pas, puis aligne sa liste de liens (`tb_study_bat`) sur les lignes que la
table d'inputs porte **maintenant** pour ce couple :

- une ligne nouvelle (section ajoutée, ou ligne dont l'Id Site / l'Id Batiment
  vient d'être changé vers ce couple) est rattachée ;
- une ligne liée qui n'y figure plus est détachée, et l'on dit si elle a
  disparu de la table ou si elle porte désormais un autre couple ;
- le point moyen est recalculé à **chaque** ouverture, pas seulement quand la
  liste change : une latitude corrigée sur une ligne existante est aussi une
  modification de valeur qu'aucun point d'accroche ne signale.

L'étude passe « à revoir » si une ligne a été détachée — même règle que D9 pour
une suppression partielle, appliquée par `cleanup.py` — ou si le point moyen
s'est déplacé de plus de 5 m. Ses résultats sont alors marqués périmés.

Une ouverture qui ne change rien n'écrit rien : `updated_at` ne bouge pas.

Ce que l'ouverture ne fait jamais : supprimer une étude. Si plus aucune ligne
ne porte son couple, elle est laissée telle quelle et l'appel est refusé
(`BuildingNotFound`) — la suppression d'une étude relève du nettoyage
(`cleanup.py`) et du rôle GESTIONNAIRE, pas d'une lecture.
"""
from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError, transaction

from ..models import ThermalBuilding, ThermalResult, ThermalStudy, ThermalStudyBat, ThermalWeather
from . import sites
from .cleanup import _existing_input_ids, _point, distance_m, summarize_coordinates

# Au-delà, le point moyen a changé de bâtiment plutôt que de précision.
MOVE_THRESHOLD_M = 5.0

REASON_ROWS_LEFT = (
    "Une partie des lignes du bâtiment n'en fait plus partie (supprimées du groupe, ou "
    "leur Id Site / Id Batiment a changé) : l'étude a été conservée, mais elle ne décrit "
    "peut-être plus le même bâtiment."
)
REASON_MOVED = (
    "Les coordonnées du bâtiment ont changé : son point moyen s'est déplacé de {distance:.0f} m. "
    "L'environnement et le bâtiment ont peut-être été construits au mauvais endroit."
)
REASON_COORDINATES_LOST = (
    "Plus aucune ligne du bâtiment n'a de coordonnées exploitables : son point moyen est "
    "effacé. Ce qui a déjà été construit garde sa position, mais elle n'est plus vérifiable."
)


class BuildingNotFound(Exception):
    """Aucune ligne du groupe ne porte ce couple (Id Site, Id Batiment)."""

    def __init__(self, message, study=None):
        super().__init__(message)
        self.study = study


def _locked_study(group_id, id_site, id_batiment):
    return (
        ThermalStudy.objects.select_for_update()
        .filter(group_id=group_id, id_site=id_site, id_batiment=id_batiment)
        .first()
    )


def _create_study(group_id, id_site, id_batiment, created_by):
    """Crée l'étude, ou rend celle qu'une ouverture concurrente vient de créer."""
    try:
        with transaction.atomic():
            return ThermalStudy.objects.create(
                group_id=group_id, id_site=id_site, id_batiment=id_batiment,
                created_by=created_by or '',
            ), True
    except IntegrityError:
        # Contrainte d'unicité (groupe, site, bâtiment) : l'autre ouverture a gagné.
        return _locked_study(group_id, id_site, id_batiment), False


def _resync(study, tablename, rows, created):
    """Aligne les liens et le point moyen de `study` sur `rows`. Rend le compte rendu."""
    live_ids = {row.bat_id for row in rows}
    linked_ids = set(study.bats.values_list('bat_id', flat=True))
    added = sorted(live_ids - linked_ids)
    removed = sorted(linked_ids - live_ids)

    if added:
        ThermalStudyBat.objects.bulk_create([
            ThermalStudyBat(study=study, group_id=study.group_id, bat_id=bat_id) for bat_id in added
        ])
    rekeyed, missing = [], []
    if removed:
        study.bats.filter(bat_id__in=removed).delete()
        still_there = _existing_input_ids(tablename, removed) or set()
        rekeyed = [bat_id for bat_id in removed if bat_id in still_there]
        missing = [bat_id for bat_id in removed if bat_id not in still_there]

    summary = summarize_coordinates([(row.latitude, row.longitude) for row in rows])
    new_point = (summary['latitude'], summary['longitude'])
    old_point = (study.latitude, study.longitude)
    moved_m = None
    reasons = []
    changed_fields = set()

    if new_point[0] is not None and old_point[0] is not None:
        # Calculé même quand le point n'a pas bougé : le compte rendu dit alors 0 m,
        # pas « inconnu ».
        moved_m = distance_m(old_point[0], old_point[1], new_point[0], new_point[1])
    if new_point != old_point:
        if moved_m is not None:
            if moved_m > MOVE_THRESHOLD_M:
                reasons.append(REASON_MOVED.format(distance=moved_m))
        elif old_point[0] is not None:
            # Effacé plutôt que gardé : la lecture a réussi, l'absence est réelle.
            # Le repère local (`georef_*`) n'est pas touché.
            reasons.append(REASON_COORDINATES_LOST)
        study.latitude, study.longitude = new_point
        changed_fields |= {'latitude', 'longitude'}
    if removed:
        reasons.append(REASON_ROWS_LEFT)

    if reasons:
        study.needs_review = True
        # Le motif le plus récent d'abord ; un motif déjà posé n'est pas effacé
        # par une ouverture, seulement complété.
        previous = study.review_reason.strip()
        study.review_reason = "\n".join(reasons + ([previous] if previous else []))
        changed_fields |= {'needs_review', 'review_reason'}
    if reasons or added:
        # Une section ajoutée change le bâtiment, même sans le déplacer.
        ThermalResult.objects.filter(study=study).update(stale=True)

    if changed_fields:
        study.save(update_fields=sorted(changed_fields | {'updated_at'}))

    return {
        'created': created,
        'rows_added': added,
        'rows_removed_missing': missing,
        'rows_removed_rekeyed': rekeyed,
        'moved_m': moved_m,
        'marked_for_review': bool(reasons),
        'changed': created or bool(added or removed or changed_fields),
    }


def open_study(group_id, id_site, id_batiment, created_by=''):
    """Ouvre ou crée l'étude du couple, et la resynchronise.

    Rend (study, building, sync) : l'étude à jour, la description du bâtiment
    (`sites.describe_building` et ses lignes), le compte rendu de la
    resynchronisation. Lève `sites.GroupNotFound`, `sites.InputsUnavailable`,
    `BuildingNotFound`, ou l'erreur de base — et dans tous ces cas rien n'est
    écrit.
    """
    id_site, id_batiment = str(id_site).strip(), str(id_batiment).strip()
    with transaction.atomic():
        tablename, rows = sites.read_rows(group_id, id_site, id_batiment)
        study = _locked_study(group_id, id_site, id_batiment)
        if not rows:
            message = (
                f"Aucune ligne du groupe ne porte l'Id Site « {id_site} » et l'Id Batiment "
                f"« {id_batiment} »."
            )
            if study is not None:
                message += (
                    " Une étude existe encore pour ce couple : l'ouverture ne la modifie ni ne "
                    "la supprime."
                )
            raise BuildingNotFound(message, study=study)

        created = False
        if study is None:
            study, created = _create_study(group_id, id_site, id_batiment, created_by)
        sync = _resync(study, tablename, rows, created)

    building = {
        'id_site': id_site,
        'id_batiment': id_batiment,
        'lines': [
            {
                'bat_id': row.bat_id,
                'id_section': row.id_section,
                'latitude': row.latitude,
                'longitude': row.longitude,
                'geolocated': _point(row.latitude, row.longitude) is not None,
            }
            for row in rows
        ],
    }
    building.update(sites.describe_building(rows))
    return study, building, sync


def describe_study(study):
    """État d'une étude, pour la page : identité, position, « à revoir », étapes faites."""
    result = ThermalResult.objects.filter(study=study).values('stale', 'computed_at').first()
    # Une ligne de bâtiment sans objets est celle qu'une régénération a vidée
    # en gardant ses paramètres (lot 3) : il n'y a pas de bâtiment validé.
    buildings = ThermalBuilding.objects.filter(study=study)
    building_validated = bool(buildings.values_list('object_ids', flat=True).first())
    # Sans relire l'enveloppe, qui pèse le poids du maillage.
    building_configured = building_validated and buildings.filter(envelope__has_key='triangles').exists()
    # Les consignes se saisissent avant la série (lot 4) : une ligne `tb_weather`
    # peut exister sans série. Lu sans la série, qui pèse plus d'un Mo.
    weather = (ThermalWeather.objects.filter(study=study)
               .values('hours_count', 'heating_setpoint_c', 'cooling_setpoint_c').first())
    return {
        'id': study.pk,
        'group_id': study.group_id,
        'id_site': study.id_site,
        'id_batiment': study.id_batiment,
        'latitude': study.latitude,
        'longitude': study.longitude,
        'needs_review': study.needs_review,
        'review_reason': study.review_reason,
        'bat_ids': sorted(study.bats.values_list('bat_id', flat=True)),
        'created_by': study.created_by,
        'created_at': study.created_at.isoformat() if study.created_at else None,
        'updated_at': study.updated_at.isoformat() if study.updated_at else None,
        'steps': {
            'environment': _has(study, 'environment'),
            'building': building_validated,
            'building_configured': building_configured,
            'weather': bool(weather and weather['hours_count'] > 0),
            'setpoints': bool(weather and weather['heating_setpoint_c'] is not None
                              and weather['cooling_setpoint_c'] is not None),
            'result': result is not None,
            'result_stale': bool(result and result['stale']),
        },
    }


def _has(study, relation):
    """True si la relation un-à-un `relation` de l'étude existe."""
    try:
        getattr(study, relation)
    except ObjectDoesNotExist:
        return False
    return True


def studies_by_building(group_id, buildings):
    """État résumé des études existantes, pour la liste des bâtiments.

    `buildings` : {(id_site, id_batiment): [bat_id, ...]} tel que lu maintenant.
    Rend {(id_site, id_batiment): {'id', 'needs_review', 'links_match'}} —
    `links_match` dit si les liens enregistrés correspondent encore aux lignes
    lues : faux, l'étude sera resynchronisée à sa prochaine ouverture. Rien
    n'est écrit ici.
    """
    links = {}
    for study_id, bat_id in ThermalStudyBat.objects.filter(group_id=group_id).values_list('study_id', 'bat_id'):
        links.setdefault(study_id, set()).add(bat_id)
    out = {}
    for study in ThermalStudy.objects.filter(group_id=group_id).only('id', 'id_site', 'id_batiment', 'needs_review'):
        key = (study.id_site, study.id_batiment)
        out[key] = {
            'id': study.pk,
            'needs_review': study.needs_review,
            'links_match': links.get(study.pk, set()) == set(buildings.get(key, [])),
        }
    return out
