"""Calcul du bilan thermique d'une étude (lot 5) — le cœur que lancera le lot 6.

Module pur : aucun modèle Django, rien de `pyabcd.api` (voir `cleanup._schema`).
Il prend ce que les lots 3 et 4 ont enregistré, sous forme de dictionnaires et
de listes, et rend des dictionnaires prêts à enregistrer dans `ThermalResult`.

Ce qu'il lit, sans en réinventer le format :

- l'enveloppe configurée (`ThermalBuilding.envelope`) : `vertices`,
  `triangles` (`paroi_model_id`, `boundary`, `direct_factor`, `group`) et
  `interior` (`debit_vent_m3h`, `eta_recup_vent`, `c_air_int`,
  `apports_internes_w`, `reference_area_m2`) ;
- le catalogue (`ThermalWallModel`) : `{id: {'layers', 'frame_u',
  'frame_fraction', ...}}` ;
- la série (`ThermalWeather.series`, au format `weather` du solveur, et
  `series_start`) et les consignes ;
- pour l'ombrage : l'enveloppe d'occlusion (`ThermalEnvironment.envelope`) et,
  sur le chemin LiDAR seulement, la grille d'albédo du sol
  (`generation.ground_albedo`) avec les objets terrain.

Ce qu'il fait :

1. `prepare_series` : date de chaque point (`series_start` + `hour_index`
   heures, heure normale de la France), saison (D5), heures manquantes ;
2. `solver_inputs` : géométrie des triangles (l'enveloppe enregistrée ne la
   porte pas), murs mitoyens marqués adiabatiques (D6), plafonds ;
3. `compute_shading` : grille de visibilité solaire, facteurs de vue du ciel
   et de réflexion du sol — ce que le lot 6 enregistrera dans
   `ThermalBuilding.sun_visibility` ;
4. `run_study` : passe A (chaud et froid → besoins, flux par triangle), passe
   B (chaud seul → température d'été en évolution libre, d'où les intégrales
   au-dessus de 26 et 28 °C), sur la même enveloppe, la même série et le même
   ombrage (D4).
"""
import math
from datetime import date, datetime, timedelta, timezone

from . import building_solver as bs
from . import geometry
from . import ground
from . import shadow
from . import solver as wall_solver
from .weather_source import FRANCE_STANDARD_OFFSET_S

# ── Valeurs par défaut du calcul (to_do § 6.4, D8) ─────────────────────────────

DX_MAX_M = 0.02
H_E_W_M2K = 22.0            # constant (D8) : le vent n'entre pas dans h_e
# Lot 11 (D20) : le forfait « sol à 12 °C derrière 0,5 m²·K/W » a disparu —
# le plancher est couplé à la colonne de sol par la résistance ISO 13370
# (voir `ground.py` et `_ground_model` plus bas).

# Intégrales de température (to_do § 6.2), en °C·h.
THRESHOLDS_C = (26.0, 28.0)

# Saisons (D5), bornes incluses, (mois, jour). Une saison peut enjamber le
# 1ᵉʳ janvier. Mai n'appartient à aucune.
SEASON_WINTER = 'winter'
SEASON_SUMMER = 'summer'
SEASONS = {
    SEASON_WINTER: ((10, 1), (4, 30)),
    SEASON_SUMMER: ((6, 1), (9, 30)),
}
SEASON_NAMES = {SEASON_WINTER: "hiver", SEASON_SUMMER: "été"}

# Heures manquantes : voir prepare_series.
MAX_GAP_HOURS = 3
MAX_FILLED_RATIO = 0.01

# Plafond de triangles du module, avec message (lot 5 ; porté de 5 000 à
# 20 000 au lot 10, puis à 200 000 le 2026-10-07). C'est le plafond de
# l'ARCHITECTURE — celui de `geometry` et de l'ombrage — et la borne haute du
# réglage d'administration (`ThermalSetting`, D17). Ce n'est PLUS la valeur
# par défaut : sans réglage enregistré, c'est
# `settings_store.DEFAULT_MAX_TRIANGLES` (20 000) qui s'applique, pour que la
# hausse ne fasse passer personne à 200 000 sans qu'un administrateur l'ait
# décidé. Ancrage mesuré (devbox 2026-10-06,
# `measure_run.py`, 1 630 triangles, 19 581 nœuds, une année) : 24 s pour
# l'ombrage et les deux passes, +61 Mo. À 20 000 triangles (~×12),
# l'extrapolation proportionnelle donne ~5 min et +750 Mo — à MESURER avant
# de s'y fier (to_do § 5, lot 10, « Reste à faire ») : la proportionnalité
# n'a pas été vérifiée au-delà de 1 630, et le pod annonce 1 CPU / 1 Gi.
# À 12 nœuds par triangle, cohérent avec building_solver.MAX_TOTAL_DOF
# (2 400 000), qui reste en place pour les parois plus épaisses. À 200 000,
# l'extrapolation proportionnelle donne ~50 min et ~7,5 Go : hors de portée
# du pod actuel (1 CPU / 1 Gi), atteignable seulement ailleurs.
MAX_TRIANGLES = 200_000

MITOYEN_SUFFIX = '_mitoyen'

LOCAL_TZ = timezone(timedelta(seconds=FRANCE_STANDARD_OFFSET_S))

STAGES = {
    'ground': "Colonne de sol : température par profondeur sur l'année",
    'pass_a': "Passe A : chauffage et refroidissement (besoins, flux par triangle)",
    'pass_b': "Passe B : chauffage seul (évolution libre en été)",
}


class SimulationError(ValueError):
    """Entrée refusée ou calcul impossible, avec un message lisible."""


# ── Dates et saisons (D5) ──────────────────────────────────────────────────────

def _in_season(month_day, bounds):
    start, end = bounds
    if start <= end:
        return start <= month_day <= end
    return month_day >= start or month_day <= end


def validate_seasons(seasons):
    """Contrôle des saisons : dates existantes (29 février admis), aucun jour
    dans deux saisons. Rend un dict {étiquette: ((m, j), (m, j))}."""
    out = {}
    for label, bounds in seasons.items():
        try:
            (m1, d1), (m2, d2) = bounds
            date(2000, m1, d1)
            date(2000, m2, d2)
        except (TypeError, ValueError):
            raise SimulationError(
                f"Saison « {label} » : bornes illisibles ({bounds!r}), attendu ((mois, jour), (mois, jour))."
            ) from None
        out[label] = ((m1, d1), (m2, d2))
    day = date(2000, 1, 1)
    while day.year == 2000:
        hits = [label for label, bounds in out.items() if _in_season((day.month, day.day), bounds)]
        if len(hits) > 1:
            raise SimulationError(
                f"Les saisons « {hits[0]} » et « {hits[1]} » se recouvrent (le {day:%d/%m})."
            )
        day += timedelta(days=1)
    return out


def season_of(moment, seasons=SEASONS):
    """Saison d'un instant (seuls le jour et le mois comptent), ou None."""
    month_day = (moment.month, moment.day)
    for label, bounds in seasons.items():
        if _in_season(month_day, bounds):
            return label
    return None


def local_start(series_start):
    """`series_start` en heure normale de la France, sans fuseau.

    Une date lue en base revient en UTC (USE_TZ) : minuit heure normale du
    1ᵉʳ janvier 2001 y vaut 2000-12-31 23:00 UTC. La convertir est ce qui
    garde le 1ᵉʳ janvier en hiver. Une date sans fuseau est prise pour de
    l'heure normale de la France, comme l'écrit le lot 4. Pour une année type,
    l'année est nominale (2001, ou 2000 avec un 29 février) : seuls le jour
    et le mois ont un sens."""
    if series_start is None:
        raise SimulationError("Date de début de la série inconnue : récupérez la météo de nouveau.")
    if isinstance(series_start, str):
        try:
            series_start = datetime.fromisoformat(series_start)
        except ValueError:
            raise SimulationError(f"Date de début de la série illisible : « {series_start} ».") from None
    if series_start.tzinfo is not None:
        series_start = series_start.astimezone(LOCAL_TZ).replace(tzinfo=None)
    return series_start


# ── Série météo ────────────────────────────────────────────────────────────────

def _series_point(raw):
    try:
        point = {
            't_ext': float(raw['t_ext']),
            'sun_azimuth': float(raw['sun_azimuth']),
            'sun_elevation': float(raw['sun_elevation']),
            'e_dir': float(raw['e_dir']),
            'e_dif': float(raw['e_dif']),
            'hour_index': int(raw['hour_index']),
        }
    except (KeyError, TypeError, ValueError):
        raise SimulationError(
            "Série météo incomplète : chaque point doit porter t_ext, sun_azimuth, sun_elevation, e_dir, "
            "e_dif et hour_index. Récupérez la météo de nouveau."
        ) from None
    wind = raw.get('wind_m_s')
    point['wind_m_s'] = float(wind) if wind is not None else None
    return point


def _interpolated(a, b, fraction, hour_index):
    def lerp(x, y):
        return x + (y - x) * fraction
    # Azimut par le plus court chemin : 350° → 10° passe par 0°, pas par 180°.
    turn = (b['sun_azimuth'] - a['sun_azimuth'] + 180.0) % 360.0 - 180.0
    wind = (lerp(a['wind_m_s'], b['wind_m_s'])
            if a['wind_m_s'] is not None and b['wind_m_s'] is not None else None)
    return {
        't_ext': lerp(a['t_ext'], b['t_ext']),
        'sun_azimuth': (a['sun_azimuth'] + turn * fraction) % 360.0,
        'sun_elevation': lerp(a['sun_elevation'], b['sun_elevation']),
        'e_dir': lerp(a['e_dir'], b['e_dir']),
        'e_dif': lerp(a['e_dif'], b['e_dif']),
        'wind_m_s': wind,
        'hour_index': hour_index,
        'filled': True,
    }


def prepare_series(series, series_start, seasons=SEASONS, max_gap_hours=MAX_GAP_HOURS,
                   max_filled_ratio=MAX_FILLED_RATIO):
    """Points prêts pour le solveur, avec leur saison, et le compte rendu.

    **Pas de temps.** Le solveur enchaîne les points à une heure d'écart sans
    lire `hour_index` : une heure sautée (Open-Meteo saute les heures sans
    donnée, lot 4) raccourcissait la simulation sans rien dire. Tranché ici :

    - un trou d'au plus `max_gap_hours` heures consécutives est **comblé** par
      interpolation linéaire entre ses deux voisins (azimut par le plus court
      chemin), et chaque heure comblée est comptée et dite. Refuser une année
      entière pour une heure manquante serait disproportionné, et sur 1 à 3 h
      l'interpolation d'une grandeur horaire déjà lisse ne pèse rien sur des
      besoins annuels ;
    - un trou plus long est **refusé**, avec sa date : combler une journée
      reviendrait à inventer son soleil et sa température, et le résultat
      dépendrait de cette invention ;
    - au-delà de `max_filled_ratio` d'heures comblées au total (1 %, le seuil
      d'avertissement du lot 4), refus aussi : la série n'est plus une mesure ;
    - une série qui commence ou finit plus tard que prévu n'a pas de trou :
      elle est simplement plus courte, et le compte rendu donne ses bornes et
      ses heures par saison.

    Un pas de temps variable aurait évité d'interpoler, mais pas d'inventer :
    Euler implicite sur deux heures applique la météo de la seconde aux deux
    (maintien d'ordre zéro), et chaque pas distinct coûte une factorisation.

    **Saison** (D5) : celle de `series_start` + `hour_index` heures, en heure
    normale de la France — jamais le rang du point dans la liste."""
    if not series:
        raise SimulationError("Aucune série météo : récupérez-la à l'étape Météo.")
    start = local_start(series_start)
    seasons = validate_seasons(seasons)

    points = []
    gaps = []
    filled = 0
    previous = None
    for raw in series:
        point = _series_point(raw)
        if previous is not None:
            step = point['hour_index'] - previous['hour_index']
            if step <= 0:
                raise SimulationError(
                    f"Série météo non chronologique : l'heure {point['hour_index']} suit l'heure "
                    f"{previous['hour_index']}. Récupérez la météo de nouveau."
                )
            missing = step - 1
            if missing:
                gap_start = start + timedelta(hours=previous['hour_index'] + 1)
                if missing > max_gap_hours:
                    raise SimulationError(
                        f"{missing} heures consécutives sans donnée à partir du {gap_start:%d/%m/%Y à %H h} "
                        f"(heure normale) : au-delà de {max_gap_hours} h, la série n'est pas comblée. "
                        "Récupérez une autre période, ou l'année type."
                    )
                for k in range(1, step):
                    points.append(_interpolated(previous, point, k / step, previous['hour_index'] + k))
                gaps.append({'start': gap_start.isoformat(), 'hours': missing})
                filled += missing
        points.append(point)
        previous = point

    if filled / len(points) > max_filled_ratio:
        raise SimulationError(
            f"{filled} heures sans donnée sur {len(points)} ({100.0 * filled / len(points):.1f} %) : au-delà "
            f"de {100.0 * max_filled_ratio:g} %, la série n'est pas comblée. Récupérez une autre période, "
            "ou l'année type."
        )

    season_hours = {label: 0 for label in seasons}
    for point in points:
        label = season_of(start + timedelta(hours=point['hour_index']), seasons)
        point['season'] = label
        if label is not None:
            season_hours[label] += 1

    first = start + timedelta(hours=points[0]['hour_index'])
    last = start + timedelta(hours=points[-1]['hour_index'])
    report = {
        'start_local': start.isoformat(),
        'first': first.isoformat(),
        'last': last.isoformat(),
        'hours': len(points),
        'hours_read': len(series),
        'filled_hours': filled,
        'gaps': gaps,
        'season_hours': season_hours,
        'seasons': {label: [list(b[0]), list(b[1])] for label, b in seasons.items()},
    }
    return points, report


# ── Intégrales de température (to_do § 6.2) ────────────────────────────────────

def degree_hours(moments, temperatures, threshold_c, seasons_of=None):
    """Intégrale de max(0, T − seuil) dans le temps, en °C·h, par trapèzes.

    Tranché au lot 5 : **trapèzes**, et non la somme horaire écrite au § 6.2.
    C'est le calcul de « Performances réelles »
    (`rp_degree_hours._compute_degree_hours`, mode `cooling`), recopié ici et
    non importé (rien de `pyabcd.api` dans ce module) : les deux modules
    rendent ainsi la même grandeur, ce qui compte pour les rapprocher plus
    tard (§ 10), et un franchissement du seuil entre deux heures compte pour
    le triangle sous la droite qui joint les deux valeurs, au lieu d'une heure
    entière ou de rien. L'écart avec la somme horaire tient aux deux bouts de
    chaque épisode chaud : quelques dixièmes de °C·h par épisode.

    Chaque intervalle est rangé dans le mois (AAAA-MM) et la saison de son
    premier point. La valeur initiale du calcul (consigne de chaud, imposée)
    n'en fait pas partie : l'appelant ne passe que les heures simulées."""
    total = 0.0
    monthly = {}
    by_season = {}
    for i in range(len(temperatures) - 1):
        duration_h = (moments[i + 1] - moments[i]).total_seconds() / 3600.0
        if duration_h <= 0:
            continue
        v1, v2 = temperatures[i], temperatures[i + 1]
        low, high = (v1, v2) if v1 <= v2 else (v2, v1)
        if low >= threshold_c:
            dh = ((low + high) / 2.0 - threshold_c) * duration_h
        elif high >= threshold_c:
            dh = (high - threshold_c) ** 2 / (high - low) * duration_h / 2.0
        else:
            dh = 0.0
        total += dh
        key = f"{moments[i].year}-{moments[i].month:02d}"
        monthly[key] = monthly.get(key, 0.0) + dh
        if seasons_of is not None and seasons_of[i] is not None:
            by_season[seasons_of[i]] = by_season.get(seasons_of[i], 0.0) + dh
    return {
        'threshold_c': threshold_c,
        'total_ch': round(total, 2),
        'monthly': {k: round(v, 2) for k, v in sorted(monthly.items())},
        'by_season': {k: round(v, 2) for k, v in sorted(by_season.items())},
    }


# ── Enveloppe prête pour le solveur ────────────────────────────────────────────

def is_mitoyen(group):
    return (group or '').endswith(MITOYEN_SUFFIX)


def solver_inputs(envelope, catalogue, max_triangles=MAX_TRIANGLES, dx_max=DX_MAX_M):
    """Enveloppe, couches et cadres au format de `run_building_simulation`.

    - géométrie recalculée depuis les sommets (aire, normale, inclinaison,
      azimut) : l'enveloppe enregistrée au lot 3 ne la porte pas ;
    - triangles des groupes `*_mitoyen` marqués `boundary = 'adiabatic'` (D6).
      Le solveur ne déduit jamais cette marque d'un nom de groupe ;
    - plafond de triangles du module, puis plafond de nœuds du solveur, chacun
      avec un message qui dit quoi faire — `dx_max` est fixé ici (§ 6.4), le
      « augmenter dx_max » du solveur n'aurait pas de sens pour l'utilisateur.

    catalogue : {id: {'layers', 'frame_u', 'frame_fraction', ...}}."""
    if not envelope or not envelope.get('triangles'):
        raise SimulationError(
            "Le bâtiment n'est pas configuré : appliquez la configuration à l'étape Bâtiment."
        )
    triangles_in = envelope['triangles']
    n = len(triangles_in)
    if n > max_triangles:
        raise SimulationError(
            f"Le bâtiment compte {n} triangles : le calcul est plafonné à {max_triangles} dans ce module "
            "(durée et mémoire d'un calcul dans le pod de l'API). Réduisez le pourcentage de vitrage, "
            "ou le nombre d'objets fusionnés à l'étape Environnement."
        )
    without_model = sorted({t.get('group') or '?' for t in triangles_in if t.get('paroi_model_id') is None})
    if without_model:
        raise SimulationError(
            f"Parois sans modèle : {', '.join(without_model)}. Appliquez la configuration à l'étape Bâtiment."
        )
    unknown = sorted({t['paroi_model_id'] for t in triangles_in if t['paroi_model_id'] not in catalogue})
    if unknown:
        raise SimulationError(
            f"Modèle(s) de paroi introuvable(s) au catalogue : {', '.join(str(u) for u in unknown)}. "
            "Réappliquez la configuration à l'étape Bâtiment."
        )

    prepared = []
    for t in triangles_in:
        tri = dict(t)
        if is_mitoyen(tri.get('group')):
            tri['boundary'] = 'adiabatic'
        prepared.append(tri)
    try:
        prepared = geometry.compute_envelope_geometry(envelope['vertices'], prepared)
    except geometry.GeometryError as exc:
        raise SimulationError(f"Enveloppe inexploitable : {exc}") from exc

    # Lot 11 (D22) : enterrement partiel. Un triangle de mur exposé dont le
    # CENTRE est sous la cote d'enterrement bascule en couplage sol, avec SA
    # profondeur — la finesse de la bande est celle de la maille (D12). Un
    # mitoyen ne s'enterre pas (déjà adiabatique) ; le vitrage n'existe pas
    # sous la cote (les baies sont posées au-dessus, voir openings).
    buried_depth = float((envelope.get('ground') or {}).get('buried_depth_m') or 0.0)
    buried_idx = []
    if buried_depth > 0.0:
        vertices = envelope['vertices']
        z_base = min(v[2] for v in vertices)
        for i, tri in enumerate(prepared):
            group = tri.get('group') or ''
            if not group.startswith('mur_') or tri.get('boundary') == 'adiabatic':
                continue
            z_centre = sum(vertices[j][2] for j in tri['v']) / 3.0 - z_base
            if z_centre < buried_depth:
                tri['boundary'] = 'ground'
                tri['ground_depth_m'] = round(buried_depth - z_centre, 3)
                buried_idx.append(i)

    nodes_per_model = {}
    total_nodes = 0
    for tri in prepared:
        pid = tri['paroi_model_id']
        if pid not in nodes_per_model:
            try:
                mesh = wall_solver._build_mesh(catalogue[pid]['layers'], dx_max)
            except (wall_solver.SimulationError, KeyError, TypeError) as exc:
                name = catalogue[pid].get('name') or pid
                raise SimulationError(f"Modèle de paroi « {name} » inexploitable : {exc}") from exc
            nodes_per_model[pid] = mesh['n_wall_nodes']
        total_nodes += nodes_per_model[pid]
    if total_nodes > bs.MAX_TOTAL_DOF:
        raise SimulationError(
            f"Le bâtiment compte {n} triangles, soit {total_nodes} nœuds de calcul à {dx_max:g} m de "
            f"maille : le solveur est plafonné à {bs.MAX_TOTAL_DOF}. Réduisez le pourcentage de vitrage, "
            "ou le nombre d'objets fusionnés à l'étape Environnement."
        )

    used = sorted(nodes_per_model)
    frames = {}
    for pid in used:
        model = catalogue[pid]
        if model.get('frame_u') is not None and model.get('frame_fraction'):
            frames[pid] = (float(model['frame_u']), float(model['frame_fraction']))
    adiabatic = [i for i, tri in enumerate(prepared) if tri.get('boundary') == 'adiabatic']
    # Lot 12 (D24) : appendices — hors de l'enveloppe chauffée, deux faces
    # extérieures. La marque vient de la configuration (`building_config`),
    # jamais déduite ici.
    appendage = [i for i, tri in enumerate(prepared) if tri.get('boundary') == 'appendage']
    return {
        'envelope': {'vertices': envelope['vertices'], 'triangles': prepared},
        'paroi_layers_by_id': {pid: catalogue[pid]['layers'] for pid in used},
        'paroi_frame_by_id': frames,
        'n_triangles': n,
        'n_nodes': total_nodes,
        'adiabatic': adiabatic,
        'adiabatic_area_m2': round(sum(prepared[i]['area'] for i in adiabatic), 1),
        'appendage': appendage,
        'appendage_area_m2': round(sum(prepared[i]['area'] for i in appendage), 1),
        # Lot 11 (D22) : triangles de mur enterrés par la cote saisie.
        'buried_depth_m': buried_depth,
        'buried': buried_idx,
        'buried_area_m2': round(sum(prepared[i]['area'] for i in buried_idx), 1),
    }


# ── Ombrage ────────────────────────────────────────────────────────────────────

def terrain_object_ids(scene_objects):
    """Identifiants des objets terrain : les seuls qui renvoient la lumière
    dans le calcul de réflexion par le sol."""
    return [o['id'] for o in scene_objects or () if o.get('kind') == 'terrain']


def _length(values):
    return 0 if values is None else len(values)


def compute_shading(prepared_envelope, environment_envelope=None, ground_albedo=None,
                    ground_obj_ids=(), progress_cb=None, grid_step_deg=None, latitude_deg=None):
    """Ombrage précalculé de l'enveloppe prête pour le solveur
    (`solver_inputs(...)['envelope']`), au format que lit
    `run_building_simulation` : grille de visibilité solaire (15° × 15°),
    facteurs de vue du ciel et, si l'environnement porte une grille d'albédo
    (chemin LiDAR), facteurs de réflexion du sol.

    Calculé une fois pour les deux passes : la réflexion par le sol, que le
    solveur calculerait lui-même à chaque appel s'il recevait la grille
    d'albédo, est rangée ici dans le résultat.

    Lot 12 : si l'enveloppe porte des appendices, la face arrière de chacun
    a ses entrées propres (`back_per_triangle`, `back_sky_view_factor`,
    `back_ground_reflect_factor`, une par appendice) — en plus, pas à la
    place : la grille des triangles garde sa forme.

    Lot 13 (D26) : `grid_step_deg` (15, 10, 5 ou 2,5°, réglage
    d'administration) et, si la latitude est connue, seules les cases que le
    soleil visite réellement sont calculées (`shadow.sun_course_mask`). Avec
    `grid_step_deg`, la grille rendue est un tableau numpy compact, lue en
    bilinéaire par le solveur (`lookup`), et décrite (`grid_step_deg`,
    `latitude_deg`, `cells_computed`, `cells_total`). Sans : la grille
    d'avant, 15°, liste, case la plus proche — inchangée."""
    env = environment_envelope if environment_envelope and environment_envelope.get('triangles') else None
    grid_options = {}
    meta = {}
    if grid_step_deg is not None:
        step = float(grid_step_deg)
        if step not in shadow.GRID_STEPS_DEG:
            raise SimulationError(f"Pas de grille solaire {step:g}° non admis "
                                  f"({', '.join(f'{s:g}' for s in shadow.GRID_STEPS_DEG)}°).")
        azimuths, elevations = shadow.grid_axes(step, step)
        mask = (shadow.sun_course_mask(latitude_deg, azimuths, elevations)
                if latitude_deg is not None else None)
        grid_options = {'azimuth_step_deg': step, 'elevation_step_deg': step, 'cell_mask': mask,
                        'as_array': True}
        meta = {
            'lookup': 'bilinear',
            'grid_step_deg': step,
            'latitude_deg': latitude_deg,
            'cells_total': len(azimuths) * len(elevations),
            'cells_computed': int(mask.sum()) if mask is not None else len(azimuths) * len(elevations),
        }
    try:
        grid = shadow.compute_visibility_grid(prepared_envelope, env, progress_cb=progress_cb, **grid_options)
        grid.update(meta)
        grid['sky_view_factor'] = shadow.compute_sky_view_factors(prepared_envelope, env)
        albedo_at = None
        if ground_albedo:
            from .observed_env import albedo_lookup
            albedo_at = albedo_lookup(ground_albedo)
            grid['ground_reflect_factor'] = shadow.compute_ground_reflection_factors(
                prepared_envelope, env, albedo_at, ground_obj_ids=set(ground_obj_ids),
            )
        if shadow.appendage_indices(prepared_envelope):
            back = shadow.compute_visibility_grid(prepared_envelope, env, back=True, **grid_options)
            grid['back_per_triangle'] = back['per_triangle']
            grid['back_sky_view_factor'] = shadow.compute_sky_view_factors(prepared_envelope, env, back=True)
            if albedo_at is not None:
                grid['back_ground_reflect_factor'] = shadow.compute_ground_reflection_factors(
                    prepared_envelope, env, albedo_at, ground_obj_ids=set(ground_obj_ids), back=True,
                )
    except shadow.ShadowError as exc:
        raise SimulationError(f"Ombrage impossible : {exc}") from exc
    return grid


# ── Le sol (lot 11, D19-D22) ───────────────────────────────────────────────────

def _floor_resistance(catalogue, triangles):
    """(Σ e/λ des couches du modèle du plancher `sol`, id du modèle) — ces
    couches sont déjà maillées par le solveur : `ground.slab_coupling` les
    retire de la résistance de terre pour ne pas les compter deux fois."""
    model_id = next((t.get('paroi_model_id') for t in triangles
                     if (t.get('group') or '') == 'sol'), None)
    if model_id is None or model_id not in catalogue:
        return 0.0, model_id
    layers = catalogue[model_id].get('layers') or []
    return sum(layer['e'] / layer['lam'] for layer in layers), model_id


def _crawl_wall_u(catalogue, model_id):
    """U d'un muret de vide sanitaire (ISO 6946, flux horizontal, résistances
    superficielles comprises)."""
    layers = (catalogue.get(model_id) or {}).get('layers') or []
    return 1.0 / (0.13 + sum(layer['e'] / layer['lam'] for layer in layers) + 0.04)


def build_ground_model(inputs, catalogue, ground_cfg, points):
    """La colonne de sol et les couplages par triangle (lot 11).

    Rend (payload, report) : le premier part au solveur
    (`run_building_simulation`, clé 'ground' — conductance, profondeur ou
    série équivalente par triangle), le second aux paramètres du résultat,
    grille journalière du graphique comprise. Lève SimulationError."""
    triangles = inputs['envelope']['triangles']
    n_tri = len(triangles)
    ground_cfg = ground_cfg or {}
    soil_type = ground_cfg.get('soil_type') or ground.DEFAULT_SOIL
    coupling_mode = ground_cfg.get('coupling') or 'terre_plein'
    t_ext = [p['t_ext'] for p in points]
    try:
        column = ground.simulate_column(t_ext, soil_type)
        geo = ground.slab_geometry(inputs['envelope']['vertices'], triangles)
    except ground.GroundError as exc:
        raise SimulationError(str(exc)) from exc
    lam, delta = column['lam'], column['delta_m']
    buried_depth = float(inputs.get('buried_depth_m') or 0.0)

    tri_h = [None] * n_tri
    tri_depth = [None] * n_tri
    tri_kind = [None] * n_tri
    # Murs enterrés (D22) : chaque triangle prend la résistance latérale de
    # SA profondeur, et lira la colonne à cette profondeur.
    for i in inputs.get('buried') or ():
        depth = float(triangles[i].get('ground_depth_m') or 0.0)
        tri_h[i] = round(1.0 / ground.wall_lateral_resistance(depth, lam), 4)
        tri_depth[i] = depth
        tri_kind[i] = 'col'

    r_floor, floor_model = _floor_resistance(catalogue, triangles)
    floor_idx = [i for i, t in enumerate(triangles) if (t.get('group') or '') == 'sol']
    extra = {}
    slab = None
    crawl = None
    if coupling_mode == 'vide_sanitaire':
        u_wall = _crawl_wall_u(catalogue, ground_cfg.get('crawl_wall_model_id'))
        crawl = ground.crawl_conductances(
            geo, float(ground_cfg.get('crawl_height_m') or 0.0),
            float(ground_cfg.get('crawl_vent_vol_h') or 0.0), u_wall, lam, delta,
        )
        t_soil = ground.slab_boundary_series(column, crawl['soil_coupling'])
        h_eq, t_eq = ground.crawl_equivalent(t_ext, t_soil, crawl, geo['area_m2'] or 1.0)
        for i in floor_idx:
            tri_h[i] = h_eq
            tri_kind[i] = 'vide'
        extra['vide'] = t_eq
        crawl = {**crawl, 'u_wall_w_m2k': round(u_wall, 3), 'h_eq_w_m2k': h_eq}
    else:
        slab = ground.slab_coupling(geo, lam, delta, r_floor, extra_depth_m=buried_depth)
        # D20 corrigée : la température de bord du plancher sépare moyenne et
        # terme périodique (phase ISO ~1 mois, amplitude recalée sur H_pe) —
        # une série dédiée, pas une lecture brute de la colonne.
        extra['slab'] = ground.slab_boundary_series(column, slab)
        for i in floor_idx:
            tri_h[i] = slab['h_w_m2k']
            tri_kind[i] = 'slab'

    payload = {'column': column, 'h': tri_h, 'depth_m': tri_depth, 'kind': tri_kind, 'extra': extra}
    report = {
        'soil': column['soil'],
        'soil_label': column['soil_label'],
        'lam_w_mk': lam,
        't_mean_c': column['t_mean_c'],
        'delta_m': delta,
        'loops': column['loops'],
        'converged': column['converged'],
        'coupling': coupling_mode,
        'slab': {**geo, **slab} if slab is not None else None,
        'crawl': {**geo, **crawl} if crawl is not None else None,
        'buried_depth_m': buried_depth,
        'buried_triangles': len(inputs.get('buried') or ()),
        'buried_area_m2': inputs.get('buried_area_m2', 0.0),
        'floor_model_id': floor_model,
        'daily': ground.daily_grid(column),
    }
    return payload, report


# ── Les deux passes (D4) ───────────────────────────────────────────────────────

def _setpoints(heating, cooling):
    try:
        heating, cooling = float(heating), float(cooling)
    except (TypeError, ValueError):
        raise SimulationError("Consignes de chaud et de froid requises : saisissez-les à l'étape Météo.") from None
    if not (math.isfinite(heating) and math.isfinite(cooling)) or heating >= cooling:
        raise SimulationError(
            f"La consigne de chaud ({heating:g} °C) doit être inférieure à la consigne de froid ({cooling:g} °C)."
        )
    return heating, cooling


def _interior(envelope):
    interior = envelope.get('interior') or {}
    c_air = interior.get('c_air_int')
    if not c_air or c_air <= 0:
        raise SimulationError(
            "Capacité thermique de l'air inconnue : appliquez la configuration à l'étape Bâtiment."
        )
    return interior


def _round_list(values, ndigits):
    return [round(float(v), ndigits) for v in values]


def run_study(envelope, catalogue, series, series_start, heating_setpoint_c, cooling_setpoint_c,
              sun_visibility=None, seasons=SEASONS, thresholds=THRESHOLDS_C, max_triangles=MAX_TRIANGLES,
              progress_cb=None):
    """Bilan d'une étude : deux passes sur la même enveloppe, la même série et
    le même ombrage (D4).

    - **Passe A** — thermostat entre la consigne de chaud et celle de froid :
      besoins de chaud et de froid (§ 6.1), bilan par poste, flux par triangle
      (§ 6.3 : sortant en hiver, entrant en été, en kWh/m² ; zéro pour un
      triangle mitoyen, D6) ;
    - **Passe B** — chaud seul, froid neutralisé : la température d'été évolue
      librement, d'où les intégrales au-dessus de 26 et 28 °C (§ 6.2).

    Les deux partent de la consigne de chaud ; valeurs du § 6.4 (dx 0,02 m,
    h_e 22 W/m²·K constant, h_i par orientation). Le sol (lot 11) : colonne
    1D au droit du bâtiment et couplages ISO 13370 — terre-plein, vide
    sanitaire, murs enterrés — calculés une fois pour les deux passes
    (`build_ground_model`). `sun_visibility` : résultat de `compute_shading` sur la même
    enveloppe (None : calcul sans ombrage, dit dans les avertissements).

    progress_cb(stage, fraction) : stage ∈ STAGES, fraction de 0 à 1.

    Rend {'params', 'indicators', 'series', 'triangle_flux', 'warnings'}.
    Lève SimulationError."""
    heating, cooling = _setpoints(heating_setpoint_c, cooling_setpoint_c)
    inputs = solver_inputs(envelope, catalogue, max_triangles=max_triangles)
    interior_in = _interior(envelope)
    points, series_report = prepare_series(series, series_start, seasons)
    seasons = validate_seasons(seasons)
    n_tri = inputs['n_triangles']

    warnings = []
    if sun_visibility:
        n_shaded = _length(sun_visibility.get('per_triangle'))
        if n_shaded != n_tri:
            raise SimulationError(
                f"Ombrage calculé pour {n_shaded} triangles, le bâtiment en compte {n_tri} : "
                "il est périmé, recalculez-le."
            )
        # Lot 12 : la face arrière des appendices a ses propres entrées.
        n_back = _length(sun_visibility.get('back_per_triangle'))
        if n_back != len(inputs['appendage']):
            raise SimulationError(
                f"Ombrage calculé pour {n_back} face(s) arrière d'appendice, le bâtiment en compte "
                f"{len(inputs['appendage'])} : il est périmé, recalculez-le."
            )
    else:
        warnings.append("Calcul sans ombrage : ni obstacles, ni auto-ombrage, ciel entièrement visible.")
    if series_report['filled_hours']:
        warnings.append(
            f"{series_report['filled_hours']} heure(s) sans donnée comblée(s) par interpolation linéaire "
            f"({len(series_report['gaps'])} trou(s) d'au plus {MAX_GAP_HOURS} h)."
        )
    for label in seasons:
        if not series_report['season_hours'].get(label):
            warnings.append(
                f"La série ne couvre aucune heure de la saison « {SEASON_NAMES.get(label, label)} » : "
                "ses flux valent zéro."
            )

    # Lot 11 : la colonne de sol et les couplages (terre-plein ISO, murs
    # enterrés, vide sanitaire) — calculés une fois, pour les deux passes.
    if progress_cb is not None:
        progress_cb('ground', 0.0)
    ground_payload, ground_report = build_ground_model(
        inputs, catalogue, envelope.get('ground'), points)
    if progress_cb is not None:
        progress_cb('ground', 1.0)
    if not ground_report['converged']:
        warnings.append(
            f"La colonne de sol n'a pas atteint le régime périodique en {ground_report['loops']} "
            "répétitions de l'année : les températures de sol du début de série sont incertaines."
        )

    interior = {
        'mode': 'thermostat',
        'h_i_auto': True,
        'c_air_int': float(interior_in['c_air_int']),
        'debit_vent_m3h': float(interior_in.get('debit_vent_m3h') or 0.0),
        'eta_recup_vent': float(interior_in.get('eta_recup_vent') or 0.0),
        'apports_internes_w': float(interior_in.get('apports_internes_w') or 0.0),
        't_min': heating,
        't_max': cooling,
    }
    payload_a = {
        'dx_max': DX_MAX_M,
        'h_e': H_E_W_M2K,
        'interior': interior,
        't_init': heating,
        'weather': points,
        'shadow_mode': 'precomputed',
        'ground': ground_payload,
        'triangle_flux': True,
    }
    # Froid neutralisé : aucune température n'est au-dessus de l'infini.
    payload_b = {**payload_a, 'interior': {**interior, 't_max': math.inf}, 'triangle_flux': False}

    def solver_progress(stage):
        if progress_cb is None:
            return None
        return lambda done, total: progress_cb(stage, done / total)

    try:
        result_a = bs.run_building_simulation(
            inputs['envelope'], inputs['paroi_layers_by_id'], sun_visibility or None, payload_a,
            progress_cb=solver_progress('pass_a'), paroi_frame_by_id=inputs['paroi_frame_by_id'],
        )
        result_b = bs.run_building_simulation(
            inputs['envelope'], inputs['paroi_layers_by_id'], sun_visibility or None, payload_b,
            progress_cb=solver_progress('pass_b'), paroi_frame_by_id=inputs['paroi_frame_by_id'],
        )
    except (bs.BuildingSimulationError, wall_solver.SimulationError) as exc:
        raise SimulationError(str(exc)) from exc

    start = local_start(series_start)
    moments = [start + timedelta(hours=p['hour_index']) for p in points]
    point_seasons = [p['season'] for p in points]
    t_air_a = result_a['t_air'][1:]
    t_air_b = result_b['t_air'][1:]
    degree = {f'{t:g}': degree_hours(moments, t_air_b, t, point_seasons) for t in thresholds}

    # Flux par triangle (§ 6.3), en kWh/m² de l'aire du triangle (cadre
    # compris). Un mitoyen vaut zéro : ce qui reste de son flux n'est que
    # l'échange de son inertie avec l'air, interne à la zone.
    triangles = inputs['envelope']['triangles']
    adiabatic = set(inputs['adiabatic'])
    seasons_flux = result_a['triangle_flux']['seasons']

    def per_m2(label, key):
        values = (seasons_flux.get(label) or {}).get(key)
        if values is None:
            return [0.0] * n_tri
        return [0.0 if i in adiabatic else round(values[i] / triangles[i]['area'], 4) for i in range(n_tri)]

    triangle_flux = {
        'unit': 'kWh/m²',
        'winter_out_kwh_m2': per_m2(SEASON_WINTER, 'out_kwh'),
        'summer_in_kwh_m2': per_m2(SEASON_SUMMER, 'in_kwh'),
        'winter_hours': (seasons_flux.get(SEASON_WINTER) or {}).get('hours', 0),
        'summer_hours': (seasons_flux.get(SEASON_SUMMER) or {}).get('hours', 0),
        'adiabatic': sorted(adiabatic),
        # Lot 12 : appendices, zéro par construction (aucun lien avec l'air).
        'appendage': list(inputs['appendage']),
        'area_m2': _round_list((t['area'] for t in triangles), 4),
    }

    # Lot 16 : solaire transmis par façade (passe A) — la somme, par mur, des
    # vitrages qui lui appartiennent (`vitrage_<suffixe>` → `mur_<suffixe>`).
    # C'est là qu'on constate l'effet d'une protection posée sur une façade.
    solar_by_facade = {}
    for tri, kwh in zip(triangles, result_a['triangle_flux'].get('solar_transmitted_kwh') or []):
        group = tri.get('group') or ''
        if group.startswith('vitrage_'):
            wall = f"mur_{group[len('vitrage_'):]}"
            solar_by_facade[wall] = solar_by_facade.get(wall, 0.0) + kwh

    reference = interior_in.get('reference_area_m2')

    def per_area(kwh):
        return round(kwh / reference, 2) if reference else None

    def rounded_balance(balance):
        return {k: round(v, 2) for k, v in (balance or {}).items()}

    indicators = {
        'heating_kwh': round(result_a['heating_kwh'], 1),
        'cooling_kwh': round(result_a['cooling_kwh'], 1),
        'heating_kwh_m2': per_area(result_a['heating_kwh']),
        'cooling_kwh_m2': per_area(result_a['cooling_kwh']),
        'reference_area_m2': reference,
        'reference_area_estimated': interior_in.get('reference_area_estimated'),
        'degree_hours': degree,
        'balance_a': rounded_balance(result_a['balance']),
        'balance_b': rounded_balance(result_b['balance']),
        # Passe B : chauffage sans froid. Égal à la passe A tant que le froid
        # ne s'y déclenche jamais.
        'heating_kwh_b': round(result_b['heating_kwh'], 1),
        't_air_max_a_c': round(max(t_air_a), 2),
        't_air_max_b_c': round(max(t_air_b), 2),
        'solar_transmitted_by_facade_kwh': {g: round(v, 1) for g, v in sorted(solar_by_facade.items())},
    }
    params = {
        'dx_max_m': DX_MAX_M,
        'h_e_w_m2k': H_E_W_M2K,
        'h_i': 'orientation (ISO 6946)',
        # Lot 11 : le sol — colonne, couplage et grille du graphique.
        'ground': ground_report,
        't_init_c': heating,
        'heating_setpoint_c': heating,
        'cooling_setpoint_c': cooling,
        'thresholds_c': list(thresholds),
        'interior': {k: v for k, v in interior.items() if k not in ('t_min', 't_max')},
        'n_triangles': n_tri,
        'n_nodes': inputs['n_nodes'],
        'adiabatic_triangles': len(adiabatic),
        'adiabatic_area_m2': inputs['adiabatic_area_m2'],
        'appendage_triangles': len(inputs['appendage']),
        'appendage_area_m2': inputs['appendage_area_m2'],
        'shading': bool(sun_visibility),
        # Lot 13 : grille de l'ombrage (pas, lecture, cases calculées), ou None.
        'shading_grid': ({k: sun_visibility.get(k) for k in
                          ('grid_step_deg', 'lookup', 'latitude_deg', 'cells_computed', 'cells_total')}
                         if sun_visibility and sun_visibility.get('grid_step_deg') is not None else None),
        'max_triangles': max_triangles,
        'series': series_report,
    }
    series_out = {
        'hour_index': [p['hour_index'] for p in points],
        't_air_a': _round_list(t_air_a, 2),
        't_air_b': _round_list(t_air_b, 2),
    }
    return {
        'params': params,
        'indicators': indicators,
        'series': series_out,
        'triangle_flux': triangle_flux,
        'warnings': warnings,
    }
