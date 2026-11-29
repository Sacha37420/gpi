"""Calcul d'une étude et lecture de ses résultats (lot 6).

La couche entre les endpoints `tb_run` / `tb_results_get` et le cœur de calcul
du lot 5 (`simulation.py`), qu'elle **appelle** sans rien en refaire : saisons,
heures manquantes, intégrales, plafonds et deux passes restent là-bas. Trois
responsabilités :

- **prérequis** (`prerequisite_facts`, `missing_prerequisites`) : ce qui manque
  pour lancer, dit avec l'étape où le faire — environnement généré, bâtiment
  validé et configuré, toutes les parois assignées, série météo valable pour
  le repère, consignes ;
- **calcul** (`run_calculation`, tâche lancée par `jobs.launch`, type `run`) :
  tout se lit en base **dans la tâche**, pas dans la requête ; ombrage
  recalculé seulement s'il est périmé, puis passes A et B ; une
  `SimulationError` arrive telle quelle dans le message de la tâche ;
- **lecture** (`describe_results`) : derniers résultats, paramètres qui les ont
  produits, état « périmé » et son motif, échelle de la légende — jamais
  l'ombrage, jamais la série horaire (la page ne la trace pas).

**Motif de péremption sans champ de plus.** `ThermalResult.stale` reste la
seule vérité : il est posé par chaque écriture qui change une entrée (lots 1
à 4). Pour en dire le motif, le calcul enregistre dans `params['inputs']` la
date de dernière modification de chacune de ses entrées (étude, environnement,
bâtiment, météo) et les consignes ; la lecture compare à l'état actuel. La même
comparaison, faite à l'enregistrement sous verrou, rattrape une modification
faite **pendant** le calcul : sans elle, un résultat calculé sur les anciennes
consignes repartirait « à jour ».

Rien ici n'importe `pyabcd.api` au chargement : voir `cleanup._schema`. Le parc
n'est pas lu ; il est **écrit** une fois, à la fin du calcul, par la projection
de la transversalité (`project_result`, import différé, échec non bloquant).
"""
import bisect
import math

from django.db import transaction
from django.utils import timezone

from ..models import (
    ThermalBuilding, ThermalEnvironment, ThermalResult, ThermalStudy, ThermalWallModel, ThermalWeather,
)
from . import simulation as sim
from .jobs import StudyGone
from .services import ServiceError
from .weather import SOURCE_LABELS, frame_check

JOB_KIND_RUN = 'run'

STAGES = {
    'start': "Lecture des entrées et contrôle des prérequis",
    'inputs': "Entrées du solveur (géométrie, plafonds)",
    'shading': "Ombrage : visibilité du soleil et du ciel depuis chaque triangle",
    'shading_reused': "Ombrage à jour, repris tel quel",
    **sim.STAGES,
    'save': "Enregistrement des résultats",
}

# Avancement (%) au début de chaque étape, et à sa fin pour celles qui
# défilent. Les passes durent chacune ~12 s sur l'étude mesurée (lot 5),
# l'ombrage moins d'une seconde sur le chemin de repli.
_PROGRESS_START = {'start': 2, 'inputs': 4, 'shading': 5, 'shading_reused': 25,
                   'ground': 25, 'pass_a': 26, 'pass_b': 60, 'save': 96}
_PROGRESS_END = {'ground': 26, 'shading': 25, 'pass_a': 60, 'pass_b': 95}

# Échelle de la légende : voir flux_scale.
SCALE_QUANTILE = 0.98
SCALE_CLASSES = 5
_NICE_STEPS = (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0)

# Bouclage du bilan : au-delà, l'erreur est signalée comme un défaut du calcul.
BALANCE_TOLERANCE = 0.001

BALANCE_ROWS = (
    ('envelope_kwh', "Parois (échange des surfaces intérieures avec l'air)"),
    ('solar_transmitted_kwh', "Solaire transmis par les vitrages"),
    ('frames_kwh', "Cadres des fenêtres"),
    ('ventilation_kwh', "Ventilation"),
    ('internal_gains_kwh', "Apports internes"),
    ('hvac_kwh', "Chauffage − refroidissement (besoins)"),
)


# ── Prérequis ──────────────────────────────────────────────────────────────────

def missing_prerequisites(facts):
    """Ce qui manque pour lancer un calcul, dans l'ordre du parcours.

    facts : {'environment', 'building_validated', 'building_configured',
    'building_pending', 'unassigned_groups', 'has_series', 'frame',
    'setpoints'} (voir `prerequisite_facts`). Rend une liste de
    {'code', 'step', 'message'} — `step` est la page où agir.

    **Série qui ne vaut plus pour le repère : refusée**, quel qu'en soit le
    motif (`weather.frame_check`). Un cap différent fausse chaque azimut
    solaire (laissé ouvert par le lot 4). Un point déplacé de plus d'un
    kilomètre n'était qu'un signalement à la page Météo ; il est refusé ici
    aussi : il ne se produit qu'après une régénération autour d'un point moyen
    éloigné — bâtiment mal géolocalisé puis corrigé — et la météo d'un autre
    lieu donnerait des besoins présentables et faux. La récupérer de nouveau
    coûte quelques secondes."""
    missing = []

    def add(code, step, message):
        missing.append({'code': code, 'step': step, 'message': message})

    if not facts.get('environment'):
        add('environment', 'environment',
            "Environnement non généré : générez-le à l'étape Environnement.")
    if not facts.get('building_validated'):
        add('building', 'environment',
            "Aucun bâtiment validé : validez le bâtiment étudié à l'étape Environnement.")
    elif not facts.get('building_configured'):
        if facts.get('building_pending'):
            add('building_configured', 'building',
                "La configuration enregistrée n'a pas pu être réappliquée au bâtiment validé depuis : "
                "réappliquez-la à l'étape Bâtiment.")
        else:
            add('building_configured', 'building',
                "Bâtiment non configuré : choisissez vitrages, parois et ventilation à l'étape Bâtiment.")
    elif facts.get('unassigned_groups'):
        names = ', '.join(g or '(sans nom)' for g in facts['unassigned_groups'])
        add('unassigned', 'building',
            f"Parois sans modèle : {names}. Choisissez un modèle pour chaque famille à l'étape Bâtiment.")
    if not facts.get('has_series'):
        add('weather', 'weather', "Aucune série météo : récupérez-la à l'étape Météo.")
    else:
        frame = facts.get('frame')
        if frame and not frame.get('matches', True):
            add('weather_frame', 'weather',
                ' '.join(frame.get('reasons') or [])
                or "La série ne vaut plus pour le repère de l'étude : récupérez la météo de nouveau.")
    if not facts.get('setpoints'):
        add('setpoints', 'weather', "Consignes de chaud et de froid à enregistrer à l'étape Météo.")
    return missing


def refusal_message(missing):
    return "Calcul impossible :\n" + "\n".join(f"– {m['message']}" for m in missing)


def prerequisite_facts(study):
    """Faits lus en base pour `missing_prerequisites`, sans lire ni les
    maillages, ni la série, ni l'ombrage."""
    buildings = ThermalBuilding.objects.filter(study=study)
    building = buildings.values(
        'object_ids', 'params', 'sun_visibility_stale', 'envelope__openings__unassigned_groups',
    ).first()
    validated = bool(building and building['object_ids'])
    configured = validated and buildings.filter(envelope__has_key='triangles').exists()
    weather = (ThermalWeather.objects.filter(study=study)
               .values('hours_count', 'heating_setpoint_c', 'cooling_setpoint_c', 'fetch_info').first())
    has_series = bool(weather and weather['hours_count'] > 0)
    return {
        'environment': ThermalEnvironment.objects.filter(study=study).exists(),
        'building_validated': validated,
        'building_configured': configured,
        'building_pending': bool(validated and not configured and building['params']),
        'unassigned_groups': (building['envelope__openings__unassigned_groups'] or []) if configured else [],
        'shading_stale': bool(building['sun_visibility_stale']) if building else True,
        'has_series': has_series,
        'frame': frame_check(study, weather['fetch_info']) if has_series else None,
        'setpoints': bool(weather and weather['heating_setpoint_c'] is not None
                          and weather['cooling_setpoint_c'] is not None),
    }


# ── Entrées d'un calcul et péremption ──────────────────────────────────────────

def _iso(moment):
    return moment.isoformat() if moment else None


def stamps(study_updated_at, environment_updated_at, building_updated_at, weather):
    """État des entrées d'un calcul. weather : None ou {'updated_at',
    'heating_setpoint_c', 'cooling_setpoint_c', 'fetched_at'}."""
    weather = weather or {}
    return {
        'study': _iso(study_updated_at),
        'environment': _iso(environment_updated_at),
        'building': _iso(building_updated_at),
        'weather': _iso(weather.get('updated_at')),
        'heating_setpoint_c': weather.get('heating_setpoint_c'),
        'cooling_setpoint_c': weather.get('cooling_setpoint_c'),
        'weather_fetched_at': weather.get('fetched_at'),
    }


def current_stamps(study):
    """`stamps` lus en base maintenant. `study` doit être frais (relu)."""
    env = ThermalEnvironment.objects.filter(study=study).values_list('updated_at', flat=True).first()
    building = ThermalBuilding.objects.filter(study=study).values_list('updated_at', flat=True).first()
    weather = (ThermalWeather.objects.filter(study=study)
               .values('updated_at', 'heating_setpoint_c', 'cooling_setpoint_c', 'fetch_info__fetched_at')
               .first())
    if weather is not None:
        weather['fetched_at'] = weather.pop('fetch_info__fetched_at')
    return stamps(study.updated_at, env, building, weather)


def _setpoints_text(heating, cooling):
    def fmt(value):
        return f"{value:g}" if value is not None else "—"
    return f"{fmt(heating)} / {fmt(cooling)} °C"


def stale_reasons(snapshot, current):
    """Ce qui a changé depuis le calcul, en clair. Liste vide : rien."""
    if not snapshot:
        return ["Résultat calculé sans trace de ses entrées : motif inconnu."]
    reasons = []
    if current['study'] != snapshot.get('study'):
        reasons.append("Les lignes du bâtiment ont changé depuis le calcul (section ajoutée ou retirée, "
                       "point moyen recalculé).")
    if current['environment'] != snapshot.get('environment'):
        reasons.append("L'environnement a changé depuis le calcul (régénéré, ou obstacles retirés ou restaurés)."
                       if current['environment'] else "L'environnement n'existe plus.")
    if current['building'] != snapshot.get('building'):
        reasons.append("Le bâtiment a changé depuis le calcul (sélection, murs mitoyens ou configuration)."
                       if current['building'] else "Le bâtiment étudié n'existe plus.")
    if current['weather'] != snapshot.get('weather'):
        before = (snapshot.get('heating_setpoint_c'), snapshot.get('cooling_setpoint_c'))
        after = (current['heating_setpoint_c'], current['cooling_setpoint_c'])
        detail = []
        if before != after:
            detail.append(f"Les consignes ont changé depuis le calcul ({_setpoints_text(*before)} → "
                          f"{_setpoints_text(*after)}).")
        if current['weather_fetched_at'] != snapshot.get('weather_fetched_at'):
            detail.append("Une nouvelle série météo a été récupérée depuis le calcul.")
        reasons.extend(detail or ["La météo a changé depuis le calcul."])
    return reasons


# ── Échelle de la légende ──────────────────────────────────────────────────────

def nice_ceil(value):
    """Plus petit nombre « rond » (1 ; 1,5 ; 2 ; 2,5 ; 3 ; 4 ; 5 ; 6 ; 8 × 10ᵏ)
    supérieur ou égal à `value` > 0 : divisé en cinq classes, il donne des
    bornes qui se lisent (0,2 ; 0,3 ; 0,4 ; 0,5 ; 0,6 ; 0,8 ; 1 ; 1,2 ; 1,6 ×
    10ᵏ)."""
    if not value or value <= 0 or not math.isfinite(value):
        return None
    exponent = math.floor(math.log10(value))
    base = 10.0 ** exponent
    for step in _NICE_STEPS:
        if value <= step * base * (1 + 1e-9):
            return round(step * base, 12)
    return round(10.0 * base, 12)


def weighted_quantile(pairs, quantile):
    """Quantile de valeurs pondérées par une aire : la plus petite valeur sous
    laquelle se trouve la part `quantile` de l'aire totale. pairs : [(v, a)]."""
    ordered = sorted(pairs)
    cumulative = []
    total = 0.0
    for _value, area in ordered:
        total += area
        cumulative.append(total)
    index = bisect.bisect_left(cumulative, quantile * total)
    return ordered[min(index, len(ordered) - 1)][0]


def flux_scale(values, areas, excluded=(), quantile=SCALE_QUANTILE, classes=SCALE_CLASSES):
    """Bornes de la légende d'un flux par triangle (kWh/m²).

    **Borne basse : zéro**, pas le minimum : un flux est une quantité, et sa
    couleur la plus pâle doit vouloir dire « presque rien », pas « le moins
    de ce bâtiment ».

    **Borne haute : le quantile à 98 % pondéré par l'aire, arrondi vers le
    haut à un nombre rond** — ni le maximum, ni un quantile par triangle. Un
    vitrage perd ou reçoit par m² dix fois ce que perd un mur isolé : avec le
    maximum, quelques triangles de vitrage écraseraient tous les murs dans la
    première couleur. Par triangle, le quantile serait tiré par les petits
    triangles qu'insère le découpage des baies, nombreux et minuscules ;
    pondéré par l'aire, il décrit la surface qu'on voit. Ce qui dépasse
    (`above`, au plus ~2 % de l'aire) prend une sixième couleur, dite
    « au-delà » ; le minimum et le maximum réels sont rendus à côté, pour que
    la légende ne cache rien.

    Les triangles mitoyens (adiabatiques, zéro par construction) sont exclus :
    ils ne sont pas un flux nul, et compteraient comme tel."""
    excluded = set(excluded)
    pairs = [
        (float(v), float(a)) for i, (v, a) in enumerate(zip(values, areas))
        if i not in excluded and v is not None and a and a > 0 and math.isfinite(v)
    ]
    scale = {
        'low': 0.0, 'high': None, 'min': None, 'max': None, 'quantile': quantile,
        'quantile_value': None, 'classes': classes, 'steps': [], 'above': 0, 'above_area_m2': 0.0,
        'counted': len(pairs),
    }
    if not pairs:
        return scale
    vmax = max(v for v, _a in pairs)
    q = weighted_quantile(pairs, quantile)
    high = nice_ceil(q) or nice_ceil(vmax)
    scale.update({
        'min': round(min(v for v, _a in pairs), 3),
        'max': round(vmax, 3),
        'quantile_value': round(q, 3),
    })
    if high is None:
        # Tout est nul (aucune heure de la saison, par exemple) : pas d'échelle.
        return scale
    above = [(v, a) for v, a in pairs if v > high]
    scale.update({
        'high': high,
        'steps': [round(high * k / classes, 9) for k in range(classes + 1)],
        'above': len(above),
        'above_area_m2': round(sum(a for _v, a in above), 1),
    })
    return scale


# ── Carte des flux allégée (lot 13) ────────────────────────────────────────────

def with_flux_maxima(triangle_flux):
    """Pose les flux surfaciques maximaux du maillage de CALCUL
    (`winter_out_kwh_m2_max`, `summer_in_kwh_m2_max`), avec les exclusions de
    la légende. À appeler avant `lighten_flux` : l'allègement moyenne par
    groupe et noie le triangle le plus sollicité dans sa façade ; ces deux
    clés, elles, lui survivent. Lues par `transversalite.lecture_thermique`.
    Pur."""
    areas = triangle_flux.get('area_m2') or []
    no_flux = set(triangle_flux.get('adiabatic') or ()) | set(triangle_flux.get('appendage') or ())
    return {
        **triangle_flux,
        'winter_out_kwh_m2_max': flux_scale(triangle_flux.get('winter_out_kwh_m2') or [], areas, no_flux)['max'],
        'summer_in_kwh_m2_max': flux_scale(triangle_flux.get('summer_in_kwh_m2') or [], areas, no_flux)['max'],
    }


def lighten_flux(triangle_flux, envelope, limit=None):
    """Flux par triangle ramenés sur le maillage allégé de l'enveloppe
    (`envelope['view']`, celui d'avant raffinement) quand le maillage calculé
    dépasse `limit` (`building_config.VIEW_MAX_TRIANGLES`) : chaque triangle
    de la vue prend la moyenne, pondérée par l'aire, des flux de SON GROUPE
    (une façade, un vitrage, un pan de toiture). Le détail à l'intérieur d'un
    groupe est perdu — c'est dit (`aggregated`). Sans vue, ou sous la limite :
    rendu tel quel. Pur."""
    from . import building_config as bc
    from .geometry import compute_envelope_geometry

    limit = bc.VIEW_MAX_TRIANGLES if limit is None else limit
    view = (envelope or {}).get('view')
    groups = triangle_flux.get('mesh', {}).get('groups') or []
    if not view or len(groups) <= limit:
        return triangle_flux
    areas = triangle_flux.get('area_m2') or []

    def by_group(values):
        sums, weights = {}, {}
        for g, v, a in zip(groups, values or [], areas):
            sums[g] = sums.get(g, 0.0) + v * a
            weights[g] = weights.get(g, 0.0) + a
        return {g: sums[g] / weights[g] for g in sums if weights[g] > 0}

    winter = by_group(triangle_flux.get('winter_out_kwh_m2'))
    summer = by_group(triangle_flux.get('summer_in_kwh_m2'))
    view_tris = view['triangles']
    view_groups = [t.get('group') for t in view_tris]
    view_geom = compute_envelope_geometry(view['vertices'], [{'v': t['v']} for t in view_tris])
    adiabatic = {groups[i] for i in triangle_flux.get('adiabatic') or ()}
    appendage = {groups[i] for i in triangle_flux.get('appendage') or ()}
    return {
        **triangle_flux,
        'winter_out_kwh_m2': [round(winter.get(g, 0.0), 4) for g in view_groups],
        'summer_in_kwh_m2': [round(summer.get(g, 0.0), 4) for g in view_groups],
        'area_m2': [round(g['area'], 4) for g in view_geom],
        'adiabatic': [i for i, g in enumerate(view_groups) if g in adiabatic],
        'appendage': [i for i, g in enumerate(view_groups) if g in appendage],
        'mesh': {'vertices': view['vertices'], 'triangles': [t['v'] for t in view_tris], 'groups': view_groups},
        'aggregated': {'by': 'group', 'triangles': len(groups), 'shown': len(view_tris)},
    }


# ── Bilan par poste ────────────────────────────────────────────────────────────

def balance_table(balance):
    """Bilan de la passe A par poste (kWh, positif = gain pour l'air), et la
    qualité du bouclage : erreur rapportée à la somme des postes en valeur
    absolue. Un bilan qui ne boucle pas signale un défaut du calcul, pas du
    bâtiment."""
    balance = balance or {}
    rows = [{'key': key, 'label': label, 'kwh': balance.get(key)} for key, label in BALANCE_ROWS
            if balance.get(key) is not None]
    closure = balance.get('closure_error_kwh')
    scale = sum(abs(r['kwh']) for r in rows)
    relative = abs(closure) / scale if closure is not None and scale > 0 else None
    return {
        'rows': rows,
        'storage_kwh': balance.get('storage_kwh'),
        'closure_error_kwh': closure,
        'closure_relative': round(relative, 6) if relative is not None else None,
        'tolerance': BALANCE_TOLERANCE,
        'closed': relative is not None and relative <= BALANCE_TOLERANCE,
    }


# ── Lecture ────────────────────────────────────────────────────────────────────

def result_payload(params, indicators, triangle_flux, stale, computed_at, current):
    """Ce que la page reçoit d'un résultat enregistré — sans la série horaire
    (`ThermalResult.series`), que la page ne trace pas, ni les traces
    internes (`params['inputs']`)."""
    params = dict(params or {})
    snapshot = params.pop('inputs', None)
    reasons = stale_reasons(snapshot, current) if stale else []
    if stale and not reasons:
        reasons = ["Une entrée du calcul a changé depuis (motif non déterminé)."]
    tf = triangle_flux or {}
    areas = tf.get('area_m2') or []
    adiabatic = sorted(tf.get('adiabatic') or [])
    # Lot 12 : un appendice n'a aucun flux vers l'air (zéro par construction) —
    # hors de l'échelle, comme un mitoyen, pour ne pas tirer le quantile vers 0.
    appendage = sorted(tf.get('appendage') or [])
    no_flux = sorted(set(adiabatic) | set(appendage))
    winter = tf.get('winter_out_kwh_m2') or []
    summer = tf.get('summer_in_kwh_m2') or []
    return {
        'computed_at': _iso(computed_at),
        'stale': bool(stale),
        'stale_reasons': reasons,
        'warnings': params.pop('warnings', []) or [],
        'params': params,
        'indicators': indicators or {},
        'balance': balance_table((indicators or {}).get('balance_a')),
        'flux': {
            'unit': tf.get('unit', 'kWh/m²'),
            'winter': {'values': winter, 'hours': tf.get('winter_hours', 0),
                       'scale': flux_scale(winter, areas, no_flux)},
            'summer': {'values': summer, 'hours': tf.get('summer_hours', 0),
                       'scale': flux_scale(summer, areas, no_flux)},
            'adiabatic': adiabatic,
            'appendage': appendage,
            # Lot 13 : moyennés par groupe sur un maillage allégé, ou None.
            'aggregated': tf.get('aggregated'),
            'area_m2': areas,
            # Maillage qui a produit les flux, dans leur ordre : la vue le
            # reçoit avec eux, jamais l'enveloppe actuelle, qui a pu changer.
            'mesh': tf.get('mesh'),
        },
    }


def describe_results(study):
    """Derniers résultats d'une étude, ou None."""
    row = ThermalResult.objects.defer('series').filter(study=study).first()
    if row is None:
        return None
    return result_payload(row.params, row.indicators, row.triangle_flux, row.stale, row.computed_at,
                          current_stamps(study))


# ── Calcul (tâche) ─────────────────────────────────────────────────────────────

def solver_catalogue():
    """Catalogue au format qu'attend `simulation` (voir `measure_run.py`)."""
    return {
        m.id: {'name': m.name, 'layers': m.layers, 'frame_u': m.frame_u,
               'frame_fraction': m.frame_fraction, 'is_glazing': m.is_glazing}
        for m in ThermalWallModel.objects.all()
    }


def roof_alpha_note(base_info, params, catalogue):
    """Absorptance de toiture mesurée sur l'orthophoto (chemin LiDAR), **non
    appliquée** : rendue à côté de celle du modèle choisi, pour que la page
    montre l'écart. None si rien n'a été mesuré (chemin de repli)."""
    info = base_info or {}
    if info.get('roof_albedo') is None:
        return None
    from .observed_env import suggest_materials

    measured = suggest_materials(info).get('roof_alpha')
    model = catalogue.get((params or {}).get('roof_model_id')) or {}
    layers = model.get('layers') or []
    return {
        'albedo': info['roof_albedo'],
        'measured_alpha': measured,
        'model_name': model.get('name'),
        'model_alpha': layers[0].get('alpha') if layers else None,
        'applied': False,
    }


class _Progress:
    """Avancement de la tâche, écrit seulement quand le pourcentage ou l'étape
    change : le solveur rappelle à chaque heure (8 760 fois par passe)."""

    def __init__(self, handle):
        self.handle = handle
        self.last = None

    def __call__(self, stage, fraction=0.0):
        start = _PROGRESS_START[stage]
        end = _PROGRESS_END.get(stage, start)
        percent = int(start + (end - start) * max(0.0, min(1.0, fraction)))
        if (percent, stage) != self.last:
            self.last = (percent, stage)
            self.handle.progress(percent, STAGES[stage])


def _environment_terrain(study):
    objects = ThermalEnvironment.objects.filter(study=study).values_list('scene_objects', flat=True).first()
    return sim.terrain_object_ids(objects)


def run_calculation(handle, projeter=True):
    """Corps de la tâche `run`, lancé par `jobs.launch`.

    1. relit l'étude et refait le contrôle des prérequis : l'état a pu changer
       entre la requête et le démarrage ;
    2. `simulation.solver_inputs` ; ombrage (`compute_shading`, sur
       l'enveloppe qu'il rend) **seulement s'il est périmé** ou ne correspond
       plus au nombre de triangles ou au pas de grille réglé, enregistré en
       binaire dans `tb_shading` (lot 13, `shading_store`) — à condition que
       le bâtiment n'ait pas changé entre-temps, sans toucher à sa date de
       modification ;
    3. `simulation.run_study` (passes A et B) ;
    4. enregistrement (`save_result`) ;
    5. projection dans le parc (`project_result`) — sauf `projeter=False`, que
       passe le pipeline de parc, qui projette une seule fois à la fin.

    Une `SimulationError` (plafond, série trouée, paroi inexploitable…) arrive
    telle quelle dans le message de la tâche ; une étude supprimée en cours de
    route est abandonnée sans erreur (`StudyGone`, levée par l'avancement ou
    à l'enregistrement)."""
    progress = _Progress(handle)
    progress('start')
    study = ThermalStudy.objects.filter(pk=handle.study_id).first()
    if study is None:
        raise StudyGone()
    missing = missing_prerequisites(prerequisite_facts(study))
    if missing:
        raise ServiceError(refusal_message(missing))

    env = ThermalEnvironment.objects.only('envelope', 'generation', 'updated_at').get(study=study)
    # Sans l'ombrage JSON d'avant le lot 13 : `shading_store.load` le relit
    # seul, s'il existe encore, pour le convertir.
    building = ThermalBuilding.objects.defer('sun_visibility').get(study=study)
    weather = ThermalWeather.objects.get(study=study)
    catalogue = solver_catalogue()
    info = weather.fetch_info or {}
    snapshot = stamps(study.updated_at, env.updated_at, building.updated_at, {
        'updated_at': weather.updated_at,
        'heating_setpoint_c': weather.heating_setpoint_c,
        'cooling_setpoint_c': weather.cooling_setpoint_c,
        'fetched_at': info.get('fetched_at'),
    })

    progress('inputs')
    # Plafond de triangles en vigueur (réglage d'administration, lot 10) : lu
    # ICI, au démarrage de la tâche — un plafond abaissé après qu'une grosse
    # enveloppe a été configurée refuse son calcul, avec le compte.
    from .settings_store import grid_step, max_triangles
    limit = max_triangles()
    step = grid_step()
    inputs = sim.solver_inputs(building.envelope, catalogue, max_triangles=limit)
    # Lot 13 : l'ombrage vit en binaire dans `tb_shading`, lu ici seulement
    # (un ombrage JSON d'avant est converti à cette lecture).
    from . import shading_store
    shading = None if building.sun_visibility_stale else shading_store.load(study)

    def count(key):
        values = (shading or {}).get(key)
        return 0 if values is None else len(values)

    # Lot 12 : un ombrage d'avant les appendices n'a pas leurs faces arrière.
    # Lot 13 : un ombrage d'un autre pas de grille que le réglage est refait.
    reused = (shading is not None
              and count('per_triangle') == inputs['n_triangles']
              and count('back_per_triangle') == len(inputs['appendage'])
              and float(shading.get('grid_step_deg') or 15.0) == step)
    if reused:
        progress('shading_reused')
    else:
        progress('shading')
        generation = env.generation or {}
        ground_albedo = generation.get('ground_albedo')
        terrain = _environment_terrain(study) if ground_albedo else ()
        shading = sim.compute_shading(
            inputs['envelope'], env.envelope, ground_albedo, terrain,
            progress_cb=lambda done, total: progress('shading', done / total if total else 1.0),
            grid_step_deg=step, latitude_deg=study.georef_lat,
        )
        handle.ensure_study()
        # Filtré sur la date de modification lue : un bâtiment reconfiguré
        # pendant l'ombrage ne reçoit pas un ombrage calculé sur l'ancien.
        # `update` ne touche pas `updated_at` : l'ombrage n'est pas une
        # modification du bâtiment, et ne doit pas périmer ce résultat.
        # Lot 13 : l'ombrage part dans `tb_shading` ; le JSON est vidé.
        fresh = ThermalBuilding.objects.filter(pk=building.pk, updated_at=building.updated_at).update(
            sun_visibility={}, sun_visibility_stale=False,
        )
        if fresh:
            shading_store.save(study, shading)

    result = sim.run_study(
        building.envelope, catalogue, weather.series, weather.series_start,
        weather.heating_setpoint_c, weather.cooling_setpoint_c,
        sun_visibility=shading, max_triangles=limit, progress_cb=progress,
    )

    params = dict(result['params'])
    params.update({
        'warnings': list(result['warnings']),
        'inputs': snapshot,
        'shading_reused': reused,
        'weather': {
            'source': weather.source,
            'source_label': SOURCE_LABELS.get(weather.source),
            'nominal_year': info.get('nominal_year'),
            'requested': info.get('requested'),
            'fetched_at': info.get('fetched_at'),
        },
        'roof_alpha': roof_alpha_note((building.base_envelope or {}).get('info'), building.params, catalogue),
        'job_id': handle.job_id,
    })
    envelope = building.envelope
    triangle_flux = dict(result['triangle_flux'])
    triangle_flux['mesh'] = {
        'vertices': envelope['vertices'],
        'triangles': [t['v'] for t in envelope['triangles']],
        'groups': [t.get('group') for t in envelope['triangles']],
    }
    # Lot 13 : au-delà de VIEW_MAX_TRIANGLES, la carte des flux est moyennée
    # par groupe sur le maillage allégé — 200 000 triangles ne vont pas au
    # navigateur. Les maxima sont pris avant, sur le maillage de calcul.
    triangle_flux = lighten_flux(with_flux_maxima(triangle_flux), envelope)
    progress('save')
    saved, _reasons = save_result(handle.study_id, snapshot, params, result['indicators'], result['series'],
                                  triangle_flux)
    if projeter:
        project_result(study, saved)


def project_result(study, result):
    """Projette le site de l'étude dans le parc (transversalité), après
    l'enregistrement. **Première écriture du module vers le parc** : import
    différé (voir `cleanup._schema`), et un échec ne fait pas échouer le calcul —
    il s'ajoute aux avertissements du résultat enregistré."""
    from ..api.v1.transversalite.projection import projeter_sans_echec

    _rapport, avertissement = projeter_sans_echec(study.group_id, sites=[study.id_site],
                                                  contexte=f"étude {study.pk}")
    if avertissement:
        params = dict(result.params or {})
        params['warnings'] = [*(params.get('warnings') or []), avertissement]
        ThermalResult.objects.filter(pk=result.pk).update(params=params)


def save_result(study_id, snapshot, params, indicators, series, triangle_flux):
    """Enregistre le dernier résultat de l'étude (l'historique n'est pas gardé).

    Sous les mêmes verrous, pris dans le même ordre, que les écritures qui
    périment les résultats (étude, environnement, bâtiment, météo) : une
    modification faite pendant le calcul est vue ici, et le résultat repart
    périmé, avec son motif, au lieu de repartir « à jour ». Rend (result,
    motifs)."""
    with transaction.atomic():
        study = ThermalStudy.objects.select_for_update().filter(pk=study_id).first()
        if study is None:
            raise StudyGone()
        for model in (ThermalEnvironment, ThermalBuilding, ThermalWeather):
            list(model.objects.select_for_update().filter(study=study).only('id'))
        reasons = stale_reasons(snapshot, current_stamps(study))
        result, _created = ThermalResult.objects.update_or_create(study=study, defaults={
            'params': params,
            'indicators': indicators,
            'series': series,
            'triangle_flux': triangle_flux,
            'stale': bool(reasons),
            'computed_at': timezone.now(),
        })
    return result, reasons
