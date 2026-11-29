"""Environnement d'une étude : génération, objets, bâtiment étudié (lot 2a).

Adapté d'`environment_service.py` du dépôt bilan-thermique — la couche entre
les endpoints et la logique pure (`geodata`, `elevation`, `scene_objects`).
Quatre responsabilités :

- **génération** (`run_generation`, exécutée par `jobs.launch`) : obstacles
  autour du point moyen de l'étude, enregistrés en objets — LiDAR HD × BD TOPO
  (lot 2b) quand le réglage `THERMAL_LIDAR_ENABLED` l'autorise, sinon, ou en
  cas d'échec, chemin de repli BD TOPO / OpenStreetMap (lot 2a) ;
- **objets** (`set_objects_status`) : retirer ou restaurer un obstacle, puis
  recomposer l'enveloppe d'occlusion et périmer l'ombrage ;
- **bâtiment étudié** (`select_building`) : les objets retenus deviennent
  l'enveloppe de base du bâtiment, dans le même repère ;
- **configuration du bâtiment** (`configure_building`, lot 3) : baies,
  parois, ventilation, capacité, toujours reconstruites à partir de
  l'enveloppe de base — et de nouveau chaque fois que celle-ci change ;
- **orthophoto** : emprise, coordonnées de texture, image en cache.

Rien ici n'importe `pyabcd.api` : voir `cleanup._schema`.
"""
import hashlib
import math
import os
import tempfile

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..models import ThermalBuilding, ThermalEnvironment, ThermalResult, ThermalStudy, ThermalWallModel
from . import building_config as bc
from . import elevation, geodata
from . import scene_objects as so
from .geometry import GeometryError
from .jobs import StudyGone
from .orthophoto import ORTHO_IRC_LAYER, ORTHO_RGB_LAYER, decode_jpeg, fetch_orthophoto

JOB_KIND_ENVIRONMENT = 'environment'

# Bornes du module d'origine : au-delà de 250 m, un voisin de 20 m sous-tend
# moins de 5° au-dessus de l'horizon.
RADIUS_MIN_M = 10
RADIUS_MAX_M = 250
TERRAIN_SPACING_M = 10.0

ORTHO_CACHE_DIR = os.path.join(tempfile.gettempdir(), 'pyabcd-bilan-thermique-ortho')

STAGE_LABELS = {
    'ground': "Altitude du sol au point moyen",
    'legacy-buildings': "Bâtiments voisins (BD TOPO, repli OpenStreetMap)",
    'legacy-vegetation': "Végétation (BD TOPO et OpenStreetMap)",
    'legacy-terrain': "Relief du terrain",
    'lidar-index': "Index des dalles LiDAR HD",
    'lidar-read': "Lecture du nuage LiDAR HD",
    'bdtopo': "Emprises BD TOPO",
    'cosia': "Essences des arbres (CoSIA)",
    'rasters': "Terrain, toits et végétation tirés du nuage",
    'registration': "Recalage des emprises BD TOPO sur le LiDAR",
    'buildings': "Toitures relevées",
    'lidar-only': "Bâtiments absents de la BD TOPO",
    'vegetation': "Arbres mesurés",
    'terrain': "Terrain (MNT LiDAR)",
    'done': "Reconstruction terminée",
    'ortho': "Orthophoto : albédo du sol et des toits",
    'selection': "Proposition du bâtiment étudié",
    'save': "Enregistrement",
}

LEGACY_DETAIL = (
    "hauteurs issues des attributs (ou forfaitaires), toits plats, arbres à hauteur forfaitaire."
)
LEGACY_NOTICE = (
    "LiDAR HD désactivé sur cette plateforme (réglage THERMAL_LIDAR_ENABLED) : chemin de repli "
    f"BD TOPO / OpenStreetMap — {LEGACY_DETAIL}"
)

# Ce qui fait renoncer au LiDAR pour le chemin de repli, au lieu de faire
# échouer la génération (to_do § 8 : l'original ne se repliait que sur
# `LidarUnavailable`). `StudyGone` n'en fait pas partie : une étude supprimée
# arrête tout. MemoryError en fait partie — le repli demande bien moins de
# mémoire — mais un pod tué par le noyau ne lève rien : c'est la mesure
# préalable (to_do § 5, lot 2b) qui protège de ce cas.
LIDAR_FALLBACK_ERRORS = (geodata.GeodataError, ValueError, OSError, requests.RequestException,
                         ImportError, MemoryError)


def lidar_enabled():
    """Le chemin LiDAR n'est tenté que si le réglage l'autorise (désactivé par
    défaut : il ne s'active qu'après mesure de la mémoire, to_do § 9, point 2)."""
    return bool(getattr(settings, 'THERMAL_LIDAR_ENABLED', False))


class ServiceError(ValueError):
    """Refus lisible, que l'endpoint rend tel quel."""


# ── Paramètres de génération ───────────────────────────────────────────────────

def generation_params(study, radius_m, include_vegetation=True, include_terrain=True):
    """Contrôle et fige les paramètres d'une génération. Lève ServiceError.

    Le centre est le point moyen de l'étude **au lancement** : c'est lui qui
    deviendra l'origine du repère local, et il ne doit pas dépendre de ce qui
    se passe pendant que la tâche tourne.
    """
    if study.latitude is None or study.longitude is None:
        raise ServiceError(
            "Ce bâtiment n'a aucune ligne géolocalisée : son point moyen est inconnu, et "
            "l'environnement ne peut pas être placé. Renseignez les coordonnées d'au moins une "
            "de ses lignes (API Adresse depuis le formulaire bâtiment, ou collecte RNB)."
        )
    if not geodata.is_in_metropole(study.latitude, study.longitude):
        raise ServiceError(
            "Ce bâtiment est hors de la France métropolitaine et de la Corse : le module "
            "travaille dans le repère Lambert 93, qui n'y est pas valable."
        )
    try:
        radius = float(radius_m)
    except (TypeError, ValueError):
        raise ServiceError("Le rayon doit être un nombre de mètres.") from None
    if not (RADIUS_MIN_M <= radius <= RADIUS_MAX_M) or math.isnan(radius):
        raise ServiceError(f"Le rayon doit être compris entre {RADIUS_MIN_M} et {RADIUS_MAX_M} m.")
    return {
        'lat': float(study.latitude),
        'lon': float(study.longitude),
        'radius_m': radius,
        'include_vegetation': bool(include_vegetation),
        'include_terrain': bool(include_terrain),
        'terrain_spacing_m': TERRAIN_SPACING_M,
        # Figé au lancement, comme le centre : un réglage changé pendant la
        # tâche ne change pas ce qu'elle fait.
        'lidar': lidar_enabled(),
    }


# ── Génération (tâche) ─────────────────────────────────────────────────────────

def run_generation(handle, params):
    """Corps de la tâche `environment`, lancé par `jobs.launch`.

    Les appels réseau se font hors de toute transaction ; l'écriture finale se
    fait en une seule, sous verrou de l'étude. Une étude supprimée entre-temps
    fait abandonner la tâche sans erreur (`StudyGone`)."""
    def report(stage, pct):
        handle.progress(pct, STAGE_LABELS.get(stage, stage))

    source, lidar_meta, ground_albedo = 'legacy', {}, None
    lidar_error = None
    if params.get('lidar'):
        try:
            objects, ground_z, stats, warnings, lidar_meta, ground_albedo = lidar_objects(
                params['lat'], params['lon'], params['radius_m'],
                params['include_vegetation'], params['include_terrain'], report,
            )
            source = 'lidar'
        except LIDAR_FALLBACK_ERRORS as exc:
            lidar_error = str(exc) or type(exc).__name__
    if source == 'legacy':
        objects, ground_z, stats, warnings = legacy_objects(
            params['lat'], params['lon'], params['radius_m'], 0.0, None,
            params['include_vegetation'], params['include_terrain'],
            params.get('terrain_spacing_m') or TERRAIN_SPACING_M, report,
        )
        warnings.insert(0, LEGACY_NOTICE if lidar_error is None else (
            f"LiDAR HD indisponible ({lidar_error}) : repli sur la BD TOPO / OpenStreetMap — {LEGACY_DETAIL}"
        ))
    report('selection', 94)
    proposal = so.propose_selection(objects)
    report('save', 96)
    handle.ensure_study()
    save_environment(handle.study_id, params, objects, ground_z, stats, warnings, proposal,
                     source=source, lidar_meta=lidar_meta, ground_albedo=ground_albedo)


def lidar_objects(lat0, lon0, half, include_veg, include_terrain, report):
    """Chemin LiDAR HD × BD TOPO (lot 2b), repris d'`environment_service.generate`.

    Nuage COPC des dalles qui couvrent la zone, emprises BD TOPO en Lambert 93
    recalées sur le nuage, toitures relevées, bâtiments absents de la BD TOPO,
    arbres mesurés (essence CoSIA), terrain du MNT, puis albédo du sol et des
    toits sur l'orthophoto. Le repère est celui de l'étude : origine au point
    moyen, nord vrai, z = 0 au sol de l'origine mesuré dans le nuage.

    Lève `lidar_source.LidarUnavailable` (zone non couverte, nuage vide,
    service injoignable) ou toute erreur de `LIDAR_FALLBACK_ERRORS` :
    l'appelant se replie alors. Rend (objects, ground_z, stats, warnings,
    lidar_meta, ground_albedo)."""
    from . import lidar_source, observed_env

    frame = so.LocalFrame(lat0, lon0, 0.0, None)
    report('lidar-index', 5)
    margin = half + so.RASTER_MARGIN_M
    tiles = lidar_source.fetch_lidar_tiles(frame.wgs84_bbox(margin + 5))
    if not tiles:
        raise lidar_source.LidarUnavailable("zone pas encore couverte par le LiDAR HD")
    lidar_meta = lidar_source.describe_tiles(tiles)
    report('lidar-read', 10)
    points, read_stats = lidar_source.read_points(
        tiles, frame.l93_bbox(margin + 5),
        progress_cb=lambda done, total: report('lidar-read', 10 + int(20 * done / total)),
    )
    if len(points[0]) < 1000:
        raise lidar_source.LidarUnavailable("nuage vide sur cette zone")

    report('bdtopo', 32)
    warnings_pre = []
    try:
        bdtopo = lidar_source.fetch_bdtopo_buildings_l93(frame.l93_bbox(half + 10), warnings=warnings_pre)
    except geodata.GeodataError as exc:
        bdtopo = []
        warnings_pre.append(
            f"BD TOPO indisponible ({exc}) : bâtiments reconstruits depuis le LiDAR seul, "
            "sans identifiant ni murs rectilignes."
        )
    months = sorted({int(t['acq_end'][5:7]) for t in tiles if len(t['acq_end']) >= 7}
                    | {int(t['acq_start'][5:7]) for t in tiles if len(t['acq_start']) >= 7})
    # CoSIA (conifère / feuillu) pour la forme et la transparence des arbres.
    cosia = None
    if include_veg:
        report('cosia', 34)
        years = [int(t['acq_end'][:4]) for t in tiles if len(t['acq_end']) >= 4]
        cbbox = frame.l93_bbox(half + so.RASTER_MARGIN_M)
        try:
            cosia = observed_env.CosiaImage(lidar_source.fetch_cosia(cbbox, max(years) if years else None), cbbox)
        except (geodata.GeodataError, OSError, ValueError) as exc:
            warnings_pre.append(f"CoSIA indisponible ({exc}) : essence des arbres inconnue.")

    objects, ground_z, stats, warnings, rasters = observed_env.build_objects(
        frame, half, points, bdtopo, months, include_vegetation=include_veg,
        include_terrain=include_terrain, progress_cb=report, return_rasters=True, cosia=cosia,
    )
    del points  # le nuage n'a plus d'usage : la mémoire compte (to_do § 9, point 2)
    warnings = warnings_pre + warnings

    # Orthophotos RVB + infrarouge → albédo du sol (réflexion vers les parois)
    # et albédo de chaque toiture (absorptance, lot 3).
    report('ortho', 90)
    try:
        bbox = frame.l93_bbox(half + so.RASTER_MARGIN_M)
        rgb, _w, _h = fetch_orthophoto(bbox, ORTHO_RGB_LAYER, px_per_m=2.0)
        irc, _w, _h = fetch_orthophoto(bbox, ORTHO_IRC_LAYER, px_per_m=2.0)
        ortho = observed_env.OrthoImage(decode_jpeg(rgb), decode_jpeg(irc), bbox)
        ground_albedo = observed_env.apply_ortho(objects, ortho, frame, rasters, half)
        vals = ground_albedo['values']
        stats['ground_albedo_mean'] = round(sum(vals) / len(vals), 3)
    except (geodata.GeodataError, OSError, ValueError) as exc:
        ground_albedo = None
        warnings.append(f"Orthophoto indisponible ({exc}) : ni albédo du sol ni couleur des toits.")
    stats.update({'lidar_requests': read_stats['requests'],
                  'lidar_mb': round(read_stats['bytes'] / 1e6, 1), 'bdtopo': len(bdtopo)})
    return objects, ground_z, stats, warnings, lidar_meta, ground_albedo


def legacy_objects(lat0, lon0, half, north, ground_z, include_veg, include_terrain,
                   terrain_spacing, report):
    """Chemin de repli : bâtiments BD TOPO (repli OpenStreetMap), végétation,
    terrain, découpés en objets pour que retirer, restaurer ou retenir un objet
    fonctionne partout.

    z = 0 est fixé à l'altitude du sol au point d'origine quand aucune n'est
    imposée : sans ça, les bâtiments IGN arriveraient à leur altitude NGF
    absolue.

    Écart avec l'original (to_do § 8) : une panne d'OpenStreetMap ne fait plus
    échouer la génération quand la BD TOPO a répondu — elle a seulement dit
    qu'il n'y avait aucun bâtiment, ce qui est une réponse. Seule la panne des
    deux sources est une erreur : une scène sans bâtiment passerait sinon pour
    une zone vide.
    """
    warnings = []
    stats = {}

    def elevation_lookup(points):
        return elevation.fetch_elevations(points)[0]

    report('ground', 5)
    if ground_z is None:
        try:
            ground_z, _src = elevation.ground_altitude(lat0, lon0)
        except elevation.ElevationError as exc:
            warnings.append(f"Altitude du sol indisponible ({exc}) : altitudes relatives approximatives.")

    report('legacy-buildings', 20)
    bbox = geodata.bbox_from_radius(lat0, lon0, half)
    buildings, origin = [], 'osm'
    ign_answered = False
    ign_error = None
    if geodata.is_in_france(lat0, lon0):
        try:
            buildings, origin = geodata.fetch_ign_buildings(bbox, warnings), 'bdtopo'
            ign_answered = True
        except geodata.GeodataError as exc:
            ign_error = exc
            warnings.append(f"{exc} Repli sur OpenStreetMap.")
    if not buildings:
        try:
            buildings, origin = geodata.fetch_osm_buildings(bbox), 'osm'
        except geodata.GeodataError as exc:
            if not ign_answered:
                detail = f"{ign_error} " if ign_error else ""
                raise geodata.GeodataError(
                    f"{detail}{exc} Aucune source de bâtiments n'a répondu : réessayez plus tard."
                ) from exc
            warnings.append(f"La BD TOPO ne connaît aucun bâtiment dans ce rayon, et {exc}")

    for b in buildings:
        b['point_latlon'] = geodata._footprint_center(b['footprint_latlon'])
    base_z = geodata.resolve_base_z(buildings, ground_z, elevation_lookup, warnings, label="bâtiment(s)")

    objects = []
    next_id = [1]

    def new_id():
        next_id[0] += 1
        return next_id[0] - 1

    n_approx = 0
    for b, z0 in zip(buildings, base_z):
        footprint = [geodata._rotate_xy(*geodata.local_xy(p[0], p[1], lat0, lon0), north)
                     for p in b['footprint_latlon']]
        poly = geodata._as_polygon(footprint)
        if poly.is_empty or poly.area < 4.0:
            continue
        try:
            verts, tris = so.prism_solid(poly, z0, z0 + max(b['height_m'], 1.0))
        except (so.SceneError, ValueError):
            continue
        dist = math.hypot(poly.centroid.x, poly.centroid.y)
        n_approx += bool(b.get('approx_height'))
        objects.append(so.make_object(
            new_id(), 'building', origin, 'Bâtiment', verts, tris, poly,
            {'base_z': round(z0, 2), 'height_m': round(b['height_m'], 1),
             'approx_height': b.get('approx_height'), 'distance_m': round(dist, 1), 'roof': 'plat'},
        ))
    if n_approx:
        warnings.append(
            f"Hauteur non renseignée pour {n_approx} bâtiment(s) : estimée depuis le nombre "
            "d'étages, ou forfaitaire (6 m)."
        )

    if include_veg:
        report('legacy-vegetation', 50)
        try:
            veg = geodata.generate_vegetation_mesh(
                lat0, lon0, half, north_offset_deg=north, ground_z_ref=ground_z,
                elevation_lookup=elevation_lookup,
            )
            warnings.extend(veg['warnings'])
            by_obj = {}
            for tri in veg['triangles']:
                by_obj.setdefault(tri['obj'], []).append(tri)
            for tris in by_obj.values():
                used = sorted({i for t in tris for i in t['v']})
                remap = {old: new for new, old in enumerate(used)}
                verts = [veg['vertices'][i] for i in used]
                cx = sum(v[0] for v in verts) / len(verts)
                cy = sum(v[1] for v in verts) / len(verts)
                objects.append(so.make_object(
                    new_id(), 'vegetation', 'bdtopo-osm', 'Végétation', verts,
                    [{'v': [remap[i] for i in t['v']]} for t in tris],
                    info={'distance_m': round(math.hypot(cx, cy), 1)}, k=tris[0]['k'],
                ))
        except geodata.GeodataError as exc:
            warnings.append(f"Végétation non chargée ({exc}).")

    if include_terrain:
        report('legacy-terrain', 70)
        try:
            mesh, source, n = elevation.build_terrain_for_building(
                lat0, lon0, half, terrain_spacing, north_offset_deg=north, ground_z_ref=ground_z,
            )
            objects.append(so.make_object(
                new_id(), 'terrain', source, 'Terrain', mesh['vertices'], mesh['triangles'],
                info={'points': n},
            ))
        except elevation.ElevationError as exc:
            warnings.append(f"Terrain non chargé ({exc}).")

    objects = so._apply_budget(objects, warnings)
    stats.update({
        'buildings': sum(o['kind'] == 'building' for o in objects),
        'trees': sum(o['kind'] == 'vegetation' for o in objects),
        'terrain': any(o['kind'] == 'terrain' for o in objects),
        'buildings_source': origin if buildings else None,
    })
    return objects, ground_z, stats, warnings


def save_environment(study_id, params, objects, ground_z, stats, warnings, proposal,
                     source='legacy', lidar_meta=None, ground_albedo=None):
    """Enregistre l'environnement généré et ce qu'il entraîne pour l'étude.

    - le repère local (`georef_*`) est fixé au centre de cette génération ; il
      ne suivra plus le point moyen (to_do § 4.1) ;
    - le bâtiment étudié précédent est vidé de sa géométrie : ses objets et
      son repère n'existent plus. Ses paramètres saisis (vitrages, parois,
      ventilation, capacité, apports) sont **gardés** (lot 3) : ils ne
      dépendent pas de la géométrie, et s'appliquent au bâtiment qui sera
      validé dans le nouvel environnement ;
    - les résultats sont périmés ;
    - l'étude n'est plus « à revoir » : l'environnement vient d'être rebâti
      autour du point moyen actuel, et le bâtiment est à choisir de nouveau.
      Le motif levé est gardé dans le compte rendu.
    """
    if ground_z is not None:
        ground_z = round(float(ground_z), 2)
    with transaction.atomic():
        study = ThermalStudy.objects.select_for_update().filter(pk=study_id).first()
        if study is None:
            raise StudyGone()
        generation = {
            'source': source,
            'lidar': lidar_meta or {},
            # Grille d'albédo du sol (LiDAR seulement), lue par le solveur au
            # lot 6 (`building_solver`, paramètre ground_albedo). Jamais
            # renvoyée au navigateur : voir describe_environment.
            'ground_albedo': ground_albedo,
            'radius_m': params['radius_m'],
            'center': {'latitude': params['lat'], 'longitude': params['lon']},
            'include_vegetation': params['include_vegetation'],
            'include_terrain': params['include_terrain'],
            'terrain_spacing_m': params.get('terrain_spacing_m'),
            'stats': stats,
            'warnings': warnings,
            'proposal_at_generation': proposal,
            'review_cleared': study.review_reason if study.needs_review else None,
            'generated_at': timezone.now().isoformat(),
        }
        ThermalEnvironment.objects.update_or_create(study=study, defaults={
            'scene_objects': objects,
            'envelope': so.compose_envelope(objects),
            'generation': generation,
        })
        study.georef_lat, study.georef_lon = params['lat'], params['lon']
        study.georef_north_offset_deg = 0.0
        study.georef_ground_z = ground_z
        study.needs_review = False
        study.review_reason = ''
        study.save(update_fields=[
            'georef_lat', 'georef_lon', 'georef_north_offset_deg', 'georef_ground_z',
            'needs_review', 'review_reason', 'updated_at',
        ])
        ThermalBuilding.objects.filter(study=study).update(
            object_ids=[], base_envelope={}, envelope={}, sun_visibility={}, sun_visibility_stale=True,
            updated_at=timezone.now(),
        )
        ThermalResult.objects.filter(study=study).update(stale=True)


# ── Objets ─────────────────────────────────────────────────────────────────────

def _locked_environment(study):
    env = ThermalEnvironment.objects.select_for_update().filter(study=study).first()
    if env is None:
        raise ServiceError("Aucun environnement n'a encore été généré pour cette étude.")
    return env


def _thin_control(vertices, triangles, e_min):
    """D31, niveau 2 — contrôle par rayons de l'épaisseur du volume chauffé
    (`shadow.local_thickness`). Rend {'groups': [...], 'triangles', 'area_m2'}
    des triangles mesurés sous `e_min`, groupés par groupe. Lancé APRÈS la
    séparation (`scene_objects.separate_thin`) : il ne reste que ce qui a été
    refusé (aucun nu plan, coupe qui ne se referme pas) ou rendu."""
    from . import geometry, shadow

    try:
        geom = geometry.compute_envelope_geometry(vertices, [dict(t) for t in triangles])
        thickness = shadow.local_thickness({'vertices': vertices, 'triangles': geom}, e_min)
    except (GeometryError, shadow.ShadowError, ValueError) as exc:
        return {'groups': [], 'triangles': 0, 'area_m2': 0.0, 'error': str(exc)}
    groups = {}
    for tri, value in zip(geom, thickness):
        if value is None:
            continue
        entry = groups.setdefault(tri.get('group') or '?', {'group': tri.get('group') or '?', 'triangles': 0,
                                                            'area_m2': 0.0, 'min_m': value})
        entry['triangles'] += 1
        entry['area_m2'] += tri['area']
        entry['min_m'] = min(entry['min_m'], value)
    flagged = sorted(groups.values(), key=lambda g: g['group'])
    for g in flagged:
        g['area_m2'] = round(g['area_m2'], 1)
    return {
        'groups': flagged,
        'triangles': sum(g['triangles'] for g in flagged),
        'area_m2': round(sum(g['area_m2'] for g in flagged), 1),
    }


def _build_envelope(objects, object_ids, e_min=so.E_MIN_M, h_min=so.H_MIN_M, returned_points=()):
    """(vertices, triangles, info) de l'enveloppe de base formée par `object_ids`.

    Lot 12 (D31) : les parties minces (`e_min`) et basses (`h_min`) d'un
    bâtiment à toit plat sont classées d'office en appendice
    (`scene_objects.split_heated`, niveau 1 — toit relevé compris depuis le
    lot 12c, relu sur les maillages), sauf celles que l'utilisateur a
    rendues au volume chauffé (`returned_points`, repère local). Puis le
    niveau 2 (`scene_objects.separate_thin`) sépare au plan du nu ce que
    l'épaisseur par rayons trouve encore mince, ou le refuse en le disant ;
    le contrôle final dit ce qui reste. Le tout est rendu dans
    `info['thin_parts']`."""
    objs = []
    for oid in object_ids:
        obj = so.find_object(objects, oid)
        if obj is None:
            raise ServiceError(f"Objet {oid} introuvable dans cet environnement.")
        if obj['kind'] != 'building':
            raise ServiceError(f"L'objet {oid} n'est pas un bâtiment : seuls des bâtiments forment le bâtiment étudié.")
        if obj['status'] == so.STATUS_REMOVED:
            raise ServiceError(f"Le bâtiment {oid} a été retiré de la scène : restaurez-le d'abord.")
        objs.append(obj)
    try:
        # Lot 12c : un toit relevé est relu sur les maillages des objets.
        surveyed = None
        if not all(o['info'].get('roof') == 'plat' for o in objs):
            from . import observed_env
            surveyed = observed_env.SurveyedRoof(objs)
        split = so.split_heated(objs, e_min, h_min, returned_points, surveyed=surveyed)
        report = split[3] if split is not None else None
        if split is not None and split[0] is not None:
            mv, mt, info, _report = split
            vertices, triangles = so.building_envelope_from_mesh(mv, mt, set(object_ids), objects)
        elif len(objs) == 1:
            info = dict(objs[0]['info'])
            vertices, triangles = so.building_envelope_from_object(objs[0], objects)
        else:
            if all(o['info'].get('roof') == 'plat' for o in objs):
                # Prismes à toit plat (repli) : fusion exacte, sans relevé.
                mv, mt, _poly, info = so.merge_prisms(objs)
            else:
                # Une toiture relevée au moins : hauteurs relevées par lancer
                # de rayons, toiture refaite sur l'union (module d'origine).
                from . import observed_env
                mv, mt, _poly, info = observed_env.merge_objects(objs)
            vertices, triangles = so.building_envelope_from_mesh(mv, mt, set(object_ids), objects)
    except (so.SceneError, GeometryError) as exc:
        raise ServiceError(str(exc)) from exc
    if report is None:
        report = {'e_min_m': e_min, 'h_min_m': h_min, 'parts': [], 'given_back': [],
                  'warnings': ["Emprise absente ou parties disjointes : le classement par l'emprise "
                               "(niveau 1) ne s'applique pas, seule la mesure par rayons a lieu."]}
    # Lot 12c : niveau 2 — ce qui reste mince est séparé d'office au plan du
    # nu, ou refusé en le disant. Ses numéros suivent ceux du niveau 1.
    try:
        vertices, triangles, level2 = so.separate_thin(
            vertices, triangles, e_min, returned_points,
            first_index=1 + max([p.get('index', 0) for p in report['parts']] or [0]))
    except (so.SceneError, GeometryError, ValueError) as exc:
        level2 = {'parts': [], 'given_back': [], 'refused': [],
                  'error': f"Séparation par le maillage impossible : {exc}"}
    # Une partie rendue au niveau 1 est retrouvée mince au niveau 2, qui la
    # rend aussi : dite une seule fois.
    seen_points = [g['point'] for g in report['given_back']]
    given_back_2 = [g for g in level2['given_back']
                    if not any(math.dist(g['point'], p) <= so.RETURN_MATCH_M for p in seen_points)]
    report = {
        **report,
        'parts': report['parts'] + level2['parts'],
        'given_back': report['given_back'] + given_back_2,
        'refused': level2['refused'],
        'warnings': report['warnings'] + ([level2['error']] if level2.get('error') else []),
    }
    report['control'] = _thin_control(vertices, triangles, e_min)
    info = {**info, 'thin_parts': report}
    return vertices, triangles, info


def _latitude(study):
    """Latitude du repère de l'étude, relue en base (comme `_frame`), ou None."""
    return (ThermalStudy.objects.filter(pk=study.pk).values_list('georef_lat', flat=True).first())


def _frame(study):
    """Repère local de l'étude, relu EN BASE : une régénération le recentre
    (`save_environment`), et un objet `study` tenu par l'appelant peut être
    antérieur — constaté sur le devbox le 2026-10-07, une position s'en
    trouvait enregistrée en local au lieu du Lambert 93, donc perdue à la
    régénération suivante."""
    georef = (ThermalStudy.objects.filter(pk=study.pk)
              .values('georef_lat', 'georef_lon', 'georef_north_offset_deg').first()) or {}
    if georef.get('georef_lat') is None or georef.get('georef_lon') is None:
        return None
    return so.LocalFrame(georef['georef_lat'], georef['georef_lon'], georef.get('georef_north_offset_deg') or 0.0)


def _returns_local(study, returns):
    """[(entrée enregistrée, (x, y) local)] — Lambert 93 si l'étude a un
    repère (il survit à une régénération, qui le recentre), sinon local."""
    frame = _frame(study)
    out = []
    for entry in returns or ():
        if not isinstance(entry, dict):
            continue
        if 'e' in entry and 'n' in entry and frame is not None:
            x, y = frame.to_local(entry['e'], entry['n'])
            out.append((entry, (float(x), float(y))))
        elif 'x' in entry and 'y' in entry:
            out.append((entry, (float(entry['x']), float(entry['y']))))
    return out


def _store_building(study, env, object_ids):
    """Recalcule l'enveloppe de base de `object_ids` et l'enregistre.

    Refuse une enveloppe qui ne se referme pas : le volume, les déperditions et
    l'ombrage depuis l'intérieur seraient faux sans que rien ne le montre.

    Si des paramètres ont déjà été saisis (lot 3), l'enveloppe configurée est
    reconstruite sur la nouvelle base — un voisin retiré change les murs
    mitoyens, donc les façades à vitrer. Si elle ne peut plus l'être (un
    modèle a disparu du catalogue, une disposition de fenêtres ne tient plus
    sur le mur changé — lot 14, D29 : refusée, jamais rognée), elle reste
    sans triangles, garde le motif du refus (`refused`), et la page Bâtiment
    demande de réappliquer la configuration ; la validation, elle, aboutit.

    Lot 12 (D31) : seuils `e_min`/`h_min` lus ICI (réglage d'administration),
    et parties rendues au volume chauffé reprises de la ligne existante
    (`heated_returns`, jamais vidée par une régénération)."""
    from .settings_store import thin_thresholds

    existing = ThermalBuilding.objects.filter(study=study).first()
    e_min, h_min = thin_thresholds()
    returned = [p for _e, p in _returns_local(study, existing.heated_returns if existing else ())]
    vertices, triangles, info = _build_envelope(env.scene_objects, object_ids, e_min, h_min, returned)
    try:
        summary = so.envelope_report(vertices, triangles)
    except GeometryError as exc:
        raise ServiceError(str(exc)) from exc
    if not summary['closed']:
        raise ServiceError(
            "L'enveloppe obtenue ne se referme pas : elle ne peut pas servir au calcul. "
            "Essayez avec moins de bâtiments, ou un seul."
        )
    base = {'vertices': vertices, 'triangles': triangles, 'summary': summary, 'info': info}
    envelope = {}
    if existing is not None and existing.params:
        try:
            envelope = bc.configure(base, bc.validate_params(existing.params, wall_catalogue()),
                                    max_triangles=_max_triangles(), latitude_deg=_latitude(study))
        except bc.ConfigError as exc:
            # Sans clé `triangles` : l'étude reste « non configurée » partout
            # (`calculation` filtre sur `envelope__has_key='triangles'`).
            envelope = {'refused': str(exc)}
    building, _created = ThermalBuilding.objects.update_or_create(study=study, defaults={
        'object_ids': list(object_ids),
        'base_envelope': base,
        'envelope': envelope,
        'sun_visibility': {},
        'sun_visibility_stale': True,
    })
    ThermalResult.objects.filter(study=study).update(stale=True)
    return building


def set_thin_part_heated(study, point, heated):
    """Lot 12 (D31) — revenir après coup sur le classement d'office.

    `heated=True` : la partie classée appendice qui porte ce point
    (`info.thin_parts.parts[].point`) est rendue au volume chauffé — une
    pièce étroite réelle existe. `heated=False` : une partie rendue
    (`given_back[].point`, motif « utilisateur ») est reclassée en appendice.
    Le choix est enregistré par POSITION (`heated_returns`, Lambert 93 quand
    l'étude a un repère), puis l'enveloppe de base est reconstruite — et la
    configuration réappliquée, comme pour un voisin retiré. Rend le bâtiment.
    Lève ServiceError."""
    try:
        x, y = float(point[0]), float(point[1])
    except (TypeError, ValueError, IndexError, KeyError):
        raise ServiceError("Point attendu : [x, y] dans le repère de l'étude.") from None
    with transaction.atomic():
        env = _locked_environment(study)
        building = ThermalBuilding.objects.select_for_update().filter(study=study).first()
        if building is None or not building.object_ids or not building.base_envelope:
            raise ServiceError("Aucun bâtiment validé : validez d'abord le bâtiment étudié à l'étape Environnement.")
        report = ((building.base_envelope.get('info') or {}).get('thin_parts')) or {}

        def near(p):
            return math.dist((x, y), (float(p[0]), float(p[1]))) <= so.RETURN_MATCH_M

        returns = list(building.heated_returns or [])
        if heated:
            if not any(near(part['point']) for part in report.get('parts') or ()):
                raise ServiceError("Aucune partie classée en appendice à cet endroit : rechargez la page.")
            frame = _frame(study)
            if frame is not None:
                e, n = frame.to_l93(x, y)
                returns.append({'e': round(float(e), 2), 'n': round(float(n), 2)})
            else:
                returns.append({'x': round(x, 2), 'y': round(y, 2)})
        else:
            kept = [entry for entry, p in _returns_local(study, returns) if not near(p)]
            unreadable = [entry for entry in returns if entry not in [e for e, _p in _returns_local(study, returns)]]
            if len(kept) + len(unreadable) == len(returns):
                raise ServiceError("Aucune partie rendue au volume chauffé à cet endroit : rechargez la page.")
            returns = kept + unreadable
        building.heated_returns = returns
        building.save(update_fields=['heated_returns'])
        return _store_building(study, env, building.object_ids)


def set_objects_status(study, ids, status):
    """Retire ou restaure des obstacles, puis recompose l'enveloppe d'occlusion.

    Un objet du bâtiment étudié ne se retire ni ne se restaure ici : il change
    par la sélection (`select_building`). Si un bâtiment étudié existe, son
    enveloppe est recalculée, parce qu'un voisin retiré ou restauré change ses
    murs mitoyens ; son ombrage et les résultats sont périmés."""
    if status not in (so.STATUS_ACTIVE, so.STATUS_REMOVED):
        raise ServiceError("Statut attendu : « active » ou « removed ».")
    wanted = list(dict.fromkeys(int(i) for i in ids))
    if not wanted:
        raise ServiceError("Aucun objet désigné.")
    with transaction.atomic():
        env = _locked_environment(study)
        objects = env.scene_objects or []
        for oid in wanted:
            obj = so.find_object(objects, oid)
            if obj is None:
                raise ServiceError(f"Objet {oid} introuvable dans cet environnement.")
            if obj['status'] == so.STATUS_STUDIED:
                raise ServiceError(
                    f"L'objet {oid} fait partie du bâtiment étudié : modifiez la sélection du bâtiment."
                )
            obj['status'] = status
            obj['reason'] = "Retiré par l'utilisateur." if status == so.STATUS_REMOVED else None
        env.envelope = so.compose_envelope(objects)
        env.scene_objects = objects
        env.save(update_fields=['scene_objects', 'envelope', 'updated_at'])
        building = ThermalBuilding.objects.filter(study=study).first()
        if building is not None and building.object_ids:
            _store_building(study, env, building.object_ids)
        else:
            ThermalResult.objects.filter(study=study).update(stale=True)
    return env


def select_building(study, object_ids):
    """Les objets `object_ids` deviennent le bâtiment étudié (D2, validation).

    Un objet : son prisme devient l'enveloppe. Plusieurs : enveloppe
    reconstruite sur l'union des emprises (`scene_objects.merge_prisms`) —
    jamais la juxtaposition des volumes, qui garderait les murs entre parties
    comme des parois extérieures. Les objets retenus passent `studied` (ils ne
    sont plus des obstacles), ceux d'une sélection précédente redeviennent des
    obstacles ; l'enveloppe d'occlusion est recomposée, l'ombrage et les
    résultats sont périmés.

    Rend (building, env)."""
    ids = list(dict.fromkeys(int(i) for i in object_ids))
    if not ids:
        raise ServiceError("Sélectionnez au moins un bâtiment.")
    with transaction.atomic():
        env = _locked_environment(study)
        objects = env.scene_objects or []
        for obj in objects:
            if obj['status'] == so.STATUS_STUDIED:
                obj['status'] = so.STATUS_ACTIVE
                obj['reason'] = None
                obj['building_id'] = None
        building = _store_building(study, env, ids)
        merged = len(ids) > 1
        for oid in ids:
            obj = so.find_object(objects, oid)
            obj['status'] = so.STATUS_STUDIED
            obj['building_id'] = study.pk
            obj['reason'] = ("Fusionné avec d'autres emprises en un seul bâtiment étudié."
                             if merged else "Bâtiment étudié.")
        env.scene_objects = objects
        env.envelope = so.compose_envelope(objects)
        env.save(update_fields=['scene_objects', 'envelope', 'updated_at'])
    return building, env


# ── Configuration du bâtiment (lot 3) ──────────────────────────────────────────

def _max_triangles():
    """Plafond de triangles en vigueur (réglage d'administration, lot 10).

    Import différé : `settings_store` importe `simulation`, donc le solveur
    (numpy, scipy) — inutile aux chemins de ce module qui n'en ont pas besoin."""
    from .settings_store import max_triangles
    return max_triangles()


def wall_catalogue():
    """{id: {'name', 'is_glazing'}} du catalogue `tb_wall_model`."""
    return {
        row['id']: {'name': row['name'], 'is_glazing': row['is_glazing']}
        for row in ThermalWallModel.objects.values('id', 'name', 'is_glazing')
    }


def suggest_models(info, catalogue=None):
    """Parois proposées par défaut d'après les attributs BD TOPO du bâtiment
    (matériaux, année) — `observed_env.suggest_materials`, repris tel quel.

    Seuls les objets du chemin LiDAR portent ces attributs (`mat_murs`,
    `mat_toit`, `annee`) ; sur le chemin de repli, rien n'est proposé, plutôt
    qu'une isolation inventée. Une proposition ne fait que préremplir le
    formulaire : rien n'est appliqué sans que l'utilisateur valide.

    Rend None, ou {'wall_model_id', 'roof_model_id', 'floor_model_id' (ou
    None chacun), 'basis'}."""
    info = info or {}
    if not any(info.get(k) for k in ('mat_murs', 'mat_toit', 'annee')):
        return None
    from . import observed_env

    suggestion = observed_env.suggest_materials(info)
    catalogue = wall_catalogue() if catalogue is None else catalogue
    by_name = {m['name']: mid for mid, m in catalogue.items() if not m['is_glazing']}
    out = {
        'wall_model_id': by_name.get(suggestion.get('wall')),
        'roof_model_id': by_name.get(suggestion.get('roof')),
        'floor_model_id': by_name.get(suggestion.get('floor')),
        'basis': suggestion.get('basis'),
    }
    if out['wall_model_id'] is None and out['roof_model_id'] is None and out['floor_model_id'] is None:
        return None
    return out


def configure_building(study, raw_params):
    """Applique une configuration au bâtiment étudié, à partir de son
    enveloppe de base. Lève ServiceError (saisie refusée, aucun bâtiment).

    Une configuration identique à celle enregistrée, déjà appliquée, n'écrit
    rien. Sinon : paramètres et enveloppe enregistrés, ombrage et résultats
    périmés. Rend (building, changed)."""
    with transaction.atomic():
        building = ThermalBuilding.objects.select_for_update().filter(study=study).first()
        if building is None or not building.object_ids or not building.base_envelope:
            raise ServiceError(
                "Aucun bâtiment validé : validez d'abord le bâtiment étudié à l'étape Environnement."
            )
        try:
            params = bc.validate_params(raw_params, wall_catalogue())
            if params == building.params and (building.envelope or {}).get('triangles'):
                return building, False
            envelope = bc.configure(building.base_envelope, params, max_triangles=_max_triangles(),
                                    latitude_deg=_latitude(study))
        except bc.ConfigError as exc:
            raise ServiceError(str(exc)) from exc
        building.params = params
        building.envelope = envelope
        building.sun_visibility = {}
        building.sun_visibility_stale = True
        building.save(update_fields=['params', 'envelope', 'sun_visibility', 'sun_visibility_stale', 'updated_at'])
        ThermalResult.objects.filter(study=study).update(stale=True)
    return building, True


def measured_roof_alpha(info):
    """Absorptance de toiture mesurée sur l'orthophoto (chemin LiDAR), pour que
    la page Bâtiment la propose en surcharge `alpha_ext` (lot 8, D11). Jamais
    appliquée d'office : c'est l'utilisateur qui pose la surcharge, en voyant
    la mesure. None sur le chemin de repli (rien n'a été mesuré)."""
    info = info or {}
    if info.get('roof_albedo') is None:
        return None
    from .observed_env import suggest_materials
    return suggest_materials(info).get('roof_alpha')


def describe_building_config(building, catalogue=None):
    """État du bâtiment pour la page Bâtiment.

    `envelope` porte les triangles à afficher, réduits à ce que la vue colore
    (sommets, groupe, modèle) : l'enveloppe configurée si elle existe, sinon
    l'enveloppe de base (`envelope_is_base`). `pending` : des paramètres sont
    enregistrés, mais l'enveloppe configurée a dû être abandonnée (modèle
    retiré du catalogue) — à réappliquer."""
    if building is None or not building.object_ids:
        return {
            'validated': False,
            'params': (building.params or None) if building is not None else None,
            'defaults': bc.DEFAULT_PARAMS,
        }
    base = building.base_envelope or {}
    configured = building.envelope or {}
    shown = configured if configured.get('triangles') else base
    # Lot 13 : au-delà de VIEW_MAX_TRIANGLES, la vue reçoit le maillage
    # d'avant raffinement (même géométrie, mêmes groupes), et le dit.
    lightened = None
    total = len(shown.get('triangles') or [])
    if total > bc.VIEW_MAX_TRIANGLES and shown.get('view'):
        shown = shown['view']
        lightened = {'shown': len(shown['triangles']), 'total': total}
    return {
        'validated': True,
        'object_ids': building.object_ids,
        'info': base.get('info'),
        'base_summary': base.get('summary'),
        'params': building.params or None,
        'defaults': bc.DEFAULT_PARAMS,
        'configured': bool(configured.get('triangles')),
        'pending': bool(building.params) and not configured.get('triangles'),
        # Lot 14 : pourquoi la saisie n'a pas pu être réappliquée (une
        # disposition de fenêtres qui ne tient plus nomme chaque fenêtre).
        'pending_reason': configured.get('refused') if not configured.get('triangles') else None,
        'summary': configured.get('summary'),
        'openings': configured.get('openings'),
        'interior': configured.get('interior'),
        'envelope_is_base': not configured.get('triangles'),
        'envelope_lightened': lightened,
        'envelope': {
            'vertices': shown.get('vertices') or [],
            'triangles': [
                {'v': t['v'], 'group': t.get('group'), 'paroi_model_id': t.get('paroi_model_id')}
                for t in shown.get('triangles') or []
            ],
        },
        'suggestion': suggest_models(base.get('info'), catalogue),
        'measured_roof_alpha': measured_roof_alpha(base.get('info')),
        'sun_visibility_stale': building.sun_visibility_stale,
        'updated_at': building.updated_at.isoformat() if building.updated_at else None,
    }


# ── Orthophoto ─────────────────────────────────────────────────────────────────

def _ortho_extent(study, env):
    radius = (env.generation or {}).get('radius_m')
    if study.georef_lat is None or radius is None or not geodata.is_in_metropole(study.georef_lat, study.georef_lon):
        return None, None
    frame = so.LocalFrame(study.georef_lat, study.georef_lon, study.georef_north_offset_deg or 0.0)
    return frame, frame.l93_bbox(float(radius) + so.RASTER_MARGIN_M)


def ortho_descriptor(study, env):
    """Coordonnées de texture de l'orthophoto : u = u[0]·x + u[1]·y + u[2], idem v."""
    frame, bbox = _ortho_extent(study, env)
    if frame is None:
        return None
    xmin, ymin, xmax, ymax = bbox
    # E = e0 + s(x·cos + y·sin) ; N = n0 + s(−x·sin + y·cos) — voir LocalFrame.to_l93.
    c, sn, k = frame._cos, frame._sin, frame.scale
    w, h = xmax - xmin, ymax - ymin
    return {
        'u': [k * c / w, k * sn / w, (frame.e0 - xmin) / w],
        'v': [-k * sn / h, k * c / h, (frame.n0 - ymin) / h],
        'url': f'v1/thermalbalanceorthophoto?study_id={study.pk}',
    }


def orthophoto_bytes(study, env):
    """JPEG de l'emprise, mis en cache dans le temporaire du pod (sans éviction,
    perdu à chaque redéploiement : to_do § 8)."""
    frame, bbox = _ortho_extent(study, env)
    if frame is None:
        raise ServiceError("Pas d'orthophoto pour cet environnement (non géoréférencé ou hors métropole).")
    key = hashlib.sha1(repr(tuple(round(b, 2) for b in bbox)).encode()).hexdigest()
    path = os.path.join(ORTHO_CACHE_DIR, f'{key}.jpg')
    if os.path.exists(path):
        with open(path, 'rb') as fh:
            return fh.read()
    try:
        data, _w, _h = fetch_orthophoto(bbox, ORTHO_RGB_LAYER)
    except geodata.GeodataError as exc:
        raise ServiceError(str(exc)) from exc
    os.makedirs(ORTHO_CACHE_DIR, exist_ok=True)
    # Écrit puis renommé : deux requêtes simultanées ne lisent jamais un fichier à moitié écrit.
    tmp = f'{path}.{os.getpid()}.tmp'
    with open(tmp, 'wb') as fh:
        fh.write(data)
    os.replace(tmp, path)
    return data


# ── Lecture ────────────────────────────────────────────────────────────────────

def describe_building(building):
    """Bâtiment validé, pour la page Environnement — None tant qu'aucun ne
    l'est. Une ligne sans objets est celle qu'une régénération a vidée en
    gardant ses paramètres (lot 3) : il n'y a pas de bâtiment validé."""
    if building is None or not building.object_ids:
        return None
    base = building.base_envelope or {}
    return {
        'object_ids': building.object_ids,
        'summary': base.get('summary'),
        'info': base.get('info'),
        'configured': bool((building.envelope or {}).get('triangles')),
        'sun_visibility_stale': building.sun_visibility_stale,
        'updated_at': building.updated_at.isoformat() if building.updated_at else None,
    }


def describe_environment(study, env):
    """Scène telle que l'attend `env-scene` (type `EnvironmentMesh` du frontend).

    `id` est l'id de l'ÉTUDE : une étude porte un seul environnement, et c'est
    lui que reçoit la route de l'orthophoto. L'enveloppe d'occlusion n'est pas
    renvoyée — la scène se construit à partir des objets, et elle pèserait
    autant qu'eux une seconde fois.
    """
    return {
        'id': study.pk,
        'name': f"{study.id_site} / {study.id_batiment}",
        'description': '',
        'envelope': {'vertices': [], 'triangles': []},
        'envelope_triangles': len((env.envelope or {}).get('triangles') or []),
        'georef_lat': study.georef_lat,
        'georef_lon': study.georef_lon,
        'georef_north_offset_deg': study.georef_north_offset_deg,
        'georef_ground_z': study.georef_ground_z,
        'objects': env.scene_objects or [],
        # Sans la grille d'albédo du sol : plusieurs centaines de ko dont la
        # page n'a pas l'usage (sa moyenne est dans stats.ground_albedo_mean).
        'generation': {k: v for k, v in (env.generation or {}).items() if k != 'ground_albedo'},
        'studied_buildings': {},
        'ortho': ortho_descriptor(study, env),
        # Recalculée à chaque lecture : elle tient compte des objets retirés depuis.
        'proposal': so.propose_selection(env.scene_objects or []),
        'created_at': env.created_at.isoformat() if env.created_at else None,
        'updated_at': env.updated_at.isoformat() if env.updated_at else None,
    }


# ── Carte de site (transversalité, lot 7) ──────────────────────────────────────

def describe_site(group_id, id_site):
    """La carte des flux d'un site : chacun de ses bâtiments du parc, montré ou
    écarté avec sa raison (`site_map.assemble`). Lecture seule.

    Le périmètre est celui du parc (`sites.list_buildings`), pas celui des
    études : un bâtiment sans étude figure parmi les absents, et c'est le but.
    Les cartes sont lues une à une, sans l'ombrage ni la série horaire.
    """
    from . import site_map, sites

    listing = sites.list_buildings(group_id)
    site = next((s for s in listing['sites'] if s['id_site'] == id_site), None)
    if site is None:
        raise ServiceError(f"Le site « {id_site} » n'existe pas dans ce groupe.")
    studies = {s.id_batiment: s for s in ThermalStudy.objects.filter(group_id=group_id, id_site=id_site)}
    etudes = []
    for building in site['buildings']:
        study = studies.get(building['id_batiment'])
        result = (ThermalResult.objects.filter(study=study)
                  .values('triangle_flux', 'stale', 'computed_at').first()) if study else None
        etudes.append({
            'id_batiment': building['id_batiment'],
            'study_id': study.pk if study else None,
            'flux': result['triangle_flux'] if result else None,
            'stale': bool(result and result['stale']),
            'computed_at': result['computed_at'].isoformat() if result and result['computed_at'] else None,
            'georef_lat': study.georef_lat if study else None,
            'georef_lon': study.georef_lon if study else None,
            'georef_north_offset_deg': study.georef_north_offset_deg if study else 0.0,
            'georef_ground_z': study.georef_ground_z if study else None,
        })
    return {'id_site': id_site, 'map': site_map.assemble(etudes)}
