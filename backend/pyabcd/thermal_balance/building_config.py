"""Configuration du bâtiment étudié : baies, parois, ventilation, capacité (lot 3).

Une configuration repart **toujours de l'enveloppe de base**
(`ThermalBuilding.base_envelope`) : rien de ce qu'elle produit n'est réutilisé
pour la suivante, donc changer un pourcentage reconstruit toutes les baies.

Ce qu'elle écrit dans l'enveloppe, triangle par triangle :

- `paroi_model_id` par famille de groupes — `vitrage_*` (vitrage), `mur_*`
  (mur, mitoyens compris : le calcul les rend adiabatiques, D6 —
  `simulation.solver_inputs` —, mais un triangle sans modèle le bloquerait),
  `toiture*` (toiture), `sol` (plancher, `boundary = 'ground'`) ;
- `direct_factor = 1 − p` sur chaque triangle de vitrage (D3), `p` étant la
  part de vitrage protégé. Le solveur le lit depuis le lot 5.

Les baies sont régulières (pourcentage visé), ou posées à la main sur une
façade surchargée d'une disposition (`layout`, lot 14) — refusée si elle ne
tient pas, jamais rognée (D29).

Et, à côté des triangles, ce que le solveur attend dans `interior` (D7 : les
apports internes, saisis en W/m², y sont convertis en W).

Module pur (aucun modèle Django) : le catalogue lui est passé.
"""

import math

from . import openings as op
from . import scene_objects as so
from .geometry import GeometryError, refine_envelope
from .ground import DEFAULT_SOIL, SOIL_TYPES

# Bornes.
# Vitrage : 0 à 100 %. Deux modes de pose derrière cette borne unique —
# jusqu'à `GLAZING_PCT_TRAME` les fenêtres sont celles du module d'origine
# (une rangée par étage, baie type de 1,2 × 1,35 m élargie puis élevée) ;
# au-delà, une TRAME est calculée pour que la surface vitrée soit exactement
# celle demandée (`openings.trame_plan`). La borne valait 60 % parce que
# c'était celle du module d'origine, et parce qu'au-delà il ne savait pas
# faire : ~56 % obtenus pour 60 % demandés, puis plus rien.
# Un taux demandé que la géométrie du mur ne peut pas porter n'est pas refusé :
# la trame est posée à son maximum et le rapport de façade le dit
# (`trame.saturated`, `trame.ratio_max_pct`). 100 % n'est jamais atteint — il
# faut un cadre opaque, sans quoi le mur ne se triangule plus.
GLAZING_PCT_MAX = 100.0
GLAZING_PCT_TRAME = op.TRAME_RATIO * 100.0
VENT_RATE_MAX_VOL_H = 10.0
VENT_FLOW_MAX_M3H = 1_000_000.0
HEAT_RECOVERY_MAX = 0.95
C_VOL_MIN = 1_000.0             # J/(m³·K) — l'air seul vaut ≈ 1 200
C_VOL_MAX = 100_000.0
GAINS_MAX_W_M2 = 50.0
REFERENCE_AREA_MAX_M2 = 1_000_000.0
ALPHA_EXT_MIN, ALPHA_EXT_MAX = 0.0, 1.0
# Maille maximale (lot 8, D12) : sous 0,5 m le compte de triangles explose
# avant d'apporter quoi que ce soit au calcul ; au-delà de 50 m, aucun côté
# n'est concerné sur un bâtiment réel.
MAX_EDGE_MIN_M = 0.5
MAX_EDGE_MAX_M = 50.0
# Lot 13 (D26) : maille propre aux vitrages et aux appendices — c'est elle qui
# fait la précision de l'ombrage d'une fenêtre (des dizaines de triangles par
# baie : une fenêtre de 1,2 × 1,35 m à 0,2 m en compte ~80). Sous 0,1 m, le
# compte explose sans rien apporter à une grille solaire de 2,5° au mieux.
MAX_EDGE_GLAZING_MIN_M = 0.1
# Lot 13 : au-delà, la vue 3D reçoit un maillage allégé (celui d'avant
# raffinement) et la carte des flux est moyennée par groupe. Ordre de grandeur
# du to_do, à confirmer par la mesure (`measure_results.py`, poids de la
# réponse) : 200 000 triangles en JSON ne tiennent pas dans la page Bâtiment.
VIEW_MAX_TRIANGLES = 50_000
# Le sol (lot 11) : couplage du plancher, vide sanitaire, enterrement.
GROUND_COUPLINGS = ('terre_plein', 'vide_sanitaire')
CRAWL_HEIGHT_MIN_M, CRAWL_HEIGHT_MAX_M = 0.2, 2.0
CRAWL_VENT_MAX_VOL_H = 20.0
BURIED_MAX_M = 10.0

DEFAULT_PARAMS = {
    'glazing_pct': 20.0,
    'protected_pct': 0.0,
    'glazing_model_id': None,
    'wall_model_id': None,
    'roof_model_id': None,
    'floor_model_id': None,
    'ventilation': {'mode': 'rate', 'rate_vol_h': 0.6, 'flow_m3h': None, 'heat_recovery': 0.0},
    # Capacité thermique volumique de l'air intérieur et de ce qu'il échange
    # vite (mobilier) : 1 200 J/(m³·K) est l'air seul, valeur du mode simplifié
    # d'origine. Les parois ont leur propre inertie, portée par leurs couches.
    'c_vol_j_m3k': 1200.0,
    # D7 : optionnels, zéro par défaut.
    'internal_gains_w_m2': 0.0,
    'reference_area_m2': None,
    # Lot 8 : surcharges par groupe de façade ({groupe: {champ: valeur}}) et
    # longueur maximale des côtés des triangles (None : pas de raffinement).
    # Déclarés ici parce que validate_params filtre sur DEFAULT_PARAMS : une
    # clé absente serait silencieusement perdue.
    'overrides': {},
    'max_edge_m': None,
    # Lot 13 (D26) : maille des vitrages et des appendices (None : la maille
    # générale, ou pas de raffinement).
    'max_edge_glazing_m': None,
    # Lot 11 : le sol — type (catalogue fermé D19, arbitré), couplage du
    # plancher (terre-plein ISO par défaut, ou vide sanitaire D21) et
    # profondeur enterrée globale (D22, arbitré : pas de surcharge par
    # façade).
    'soil_type': DEFAULT_SOIL,
    'ground_coupling': 'terre_plein',
    'crawl_height_m': None,
    'crawl_vent_vol_h': 3.0,
    'crawl_wall_model_id': None,
    'buried_depth_m': 0.0,
}

# Familles de groupes → clé du modèle dans les paramètres.
FAMILIES = (
    ('vitrage', 'glazing_model_id', True),
    ('mur', 'wall_model_id', False),
    ('toiture', 'roof_model_id', False),
    ('sol', 'floor_model_id', False),
)

# Lot 8 (D10, D11) : champs surchargeables par groupe, selon sa famille. Le
# grain est le groupe de façade — jamais le triangle, reconstruit à chaque
# application — et le vitrage d'un mur hérite de la surcharge du mur. Les
# grandeurs d'air (ventilation, capacité, apports) restent globales : le
# modèle n'a qu'une zone.
#
# Lot 14 (D29) : `layout` pose les fenêtres d'un mur à la main
# (`openings.normalize_layout`). Exclusif de `glazing_pct` : avec une
# disposition, le pourcentage devient un résultat.
#
# Lot 12 (D24) : un appendice (`appendice_<n>` — débord, mur de clôture,
# dalle mince) prend par défaut le modèle de mur, surchargeable : c'est une
# partie de la construction, pas une paroi nouvelle.
#
# Lot 16 (D28) : des protections posées sur CHAQUE fenêtre de la façade, à la
# place du pourcentage protégé — poser les deux est refusé.
#
# Lot 17 (D32) : elles ne se choisissent plus dans un catalogue, elles se
# saisissent. `protections` est un objet {famille: paramètres} — une famille
# présente est une case cochée. « Au plus une par famille » devient donc
# structurel (une clé ne se répète pas), et les deux joues tiennent dans le
# `cote` d'une seule entrée.
OVERRIDABLE = {
    'mur': ('wall_model_id', 'glazing_pct', 'protected_pct', 'glazing_model_id', 'layout', 'protections'),
    'toiture': ('roof_model_id', 'alpha_ext'),
    'sol': ('floor_model_id',),
    'appendice': ('wall_model_id',),
}


class ConfigError(ValueError):
    pass


def family_of(group):
    """Famille d'un groupe de triangles : vitrage, mur, toiture, sol,
    appendice (lot 12), protection (lot 16), ou None."""
    group = group or ''
    if group.startswith('appendice_'):
        return 'appendice'
    if group.startswith('protection_'):
        return 'protection'
    if group.startswith('vitrage_'):
        return 'vitrage'
    if group.startswith('mur_'):
        return 'mur'
    if group.startswith('toiture'):
        return 'toiture'
    if group == 'sol':
        return 'sol'
    return None


# ── Paramètres ─────────────────────────────────────────────────────────────────

def _number(raw, label, lo, hi, allow_none=False):
    if raw is None or raw == '':
        if allow_none:
            return None
        raise ConfigError(f"{label} : valeur requise.")
    if isinstance(raw, bool):
        raise ConfigError(f"{label} : un nombre est attendu.")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ConfigError(f"{label} : un nombre est attendu.") from None
    if math.isnan(value) or math.isinf(value) or not (lo <= value <= hi):
        raise ConfigError(f"{label} : doit être compris entre {lo:g} et {hi:g}.")
    return value


def _model_id(raw, label, catalogue, glazing):
    if raw is None or raw == '':
        raise ConfigError(f"{label} : choisissez un modèle du catalogue.")
    try:
        model_id = int(raw)
    except (TypeError, ValueError):
        raise ConfigError(f"{label} : identifiant de modèle invalide.") from None
    model = catalogue.get(model_id)
    if model is None:
        raise ConfigError(f"{label} : le modèle {model_id} n'existe pas (ou plus) au catalogue.")
    if bool(model.get('is_glazing')) != glazing:
        kind = "un vitrage" if glazing else "une paroi opaque"
        raise ConfigError(f"{label} : « {model.get('name')} » n'est pas {kind}.")
    return model_id


def _protections(value, label, catalogue):
    """Lot 17 (D32) : protections SAISIES sur la façade — {famille:
    paramètres}. Une famille présente est une case cochée ; ses paramètres
    absents prennent leur valeur par défaut (`protections.DEFAULTS`), les
    autres sont contrôlés par `protections.validate` (bornes du lot 15).

    Chaque entrée porte en plus `paroi_model_id` (une paroi opaque du
    catalogue — c'est une épaisseur et un matériau, pas une dimension) et
    `k` (transmittance d'une protection ajourée, absent ou null si opaque).

    Rend {famille: {'params', 'paroi_model_id', 'k'}} dans l'ordre de pose
    (`pr.FAMILIES`), ou ConfigError."""
    from . import protections as pr

    if not isinstance(value, dict):
        raise ConfigError(f"{label} : objet {{famille: paramètres}} attendu.")
    unknown = sorted(set(value) - set(pr.FAMILIES))
    if unknown:
        raise ConfigError(f"{label} : famille(s) inconnue(s) : {', '.join(unknown)} "
                          f"(admis : {', '.join(pr.FAMILIES)}).")
    out = {}
    # Ordre fixe, pas celui de la saisie : le maillage doit être le même d'une
    # application à l'autre pour les mêmes paramètres.
    for family in pr.FAMILIES:
        if family not in value:
            continue
        entry = value[family]
        if entry is None:
            continue
        if not isinstance(entry, dict):
            raise ConfigError(f"{label}, {family} : paramètres attendus sous forme d'objet.")
        geometry = {k: v for k, v in entry.items() if k not in ('paroi_model_id', 'k')}
        try:
            params, k = pr.validate(family, pr.fill_defaults(family, geometry), entry.get('k'))
        except pr.ProtectionError as exc:
            raise ConfigError(f"{label}, {family} — {exc}") from None
        wall = entry.get('paroi_model_id')
        if wall in (None, ''):
            raise ConfigError(
                f"{label}, {family} : choisissez la paroi de la protection "
                f"(« {pr.DEFAULT_WALL_NAME[family]} » par défaut)."
            )
        out[family] = {
            'params': params,
            'paroi_model_id': _model_id(wall, f"{label}, {family}, paroi", catalogue, False),
            'k': k,
        }
    return out


def _validate_overrides(raw, catalogue):
    """Surcharges par groupe (lot 8, D10/D11), contrôlées champ par champ.

    Les groupes ne sont pas confrontés à l'enveloppe ici — validate_params n'en
    dispose pas : une surcharge dont le groupe n'existe pas (ou plus) est
    détectée par `configure`, qui la rend « orpheline » sans la perdre. Un
    champ à None ou vide signifie « laissé au global » et est retiré."""
    if raw in (None, ''):
        return {}
    if not isinstance(raw, dict):
        raise ConfigError("Surcharges : objet {groupe: {champ: valeur}} attendu.")
    out = {}
    for group, fields in raw.items():
        group = str(group)
        family = family_of(group)
        if family == 'vitrage':
            raise ConfigError(
                f"Surcharge sur « {group} » : un vitrage hérite de la surcharge de son mur "
                f"(« mur_{group[len('vitrage_'):]} »), il ne se surcharge pas séparément."
            )
        if family not in OVERRIDABLE:
            raise ConfigError(
                f"Surcharge sur « {group} » : groupe hors des familles mur, toiture, sol et appendice."
            )
        if not isinstance(fields, dict):
            raise ConfigError(f"Surcharge sur « {group} » : objet {{champ: valeur}} attendu.")
        allowed = OVERRIDABLE[family]
        mitoyen = group.endswith('_mitoyen')
        cleaned = {}
        for field in sorted(fields):
            value = fields[field]
            if field not in allowed:
                raise ConfigError(
                    f"Surcharge sur « {group} » : champ « {field} » non admis pour un groupe "
                    f"{family} (admis : {', '.join(allowed)})."
                )
            if value is None or value == '' or (field == 'protections' and value == {}):
                continue
            if mitoyen and field in ('glazing_pct', 'protected_pct', 'glazing_model_id', 'layout',
                                     'protections'):
                raise ConfigError(
                    f"Surcharge sur « {group} » : un mur mitoyen ne porte pas de baie, son vitrage "
                    "ne se règle pas (D6)."
                )
            label = f"Surcharge « {group} », protections" if field == 'protections' \
                else f"Surcharge « {group} », {field}"
            if field == 'protections':
                posed = _protections(value, label, catalogue)
                if not posed:
                    continue
                cleaned[field] = posed
            elif field == 'layout':
                try:
                    cleaned[field] = op.normalize_layout(value)
                except op.OpeningsError as exc:
                    raise ConfigError(f"Surcharge « {group} », disposition des fenêtres — {exc}") from None
            elif field == 'glazing_pct':
                cleaned[field] = _number(value, label, 0.0, GLAZING_PCT_MAX)
            elif field == 'protected_pct':
                cleaned[field] = _number(value, label, 0.0, 100.0)
            elif field == 'alpha_ext':
                cleaned[field] = _number(value, label, ALPHA_EXT_MIN, ALPHA_EXT_MAX)
            elif field == 'glazing_model_id':
                cleaned[field] = _model_id(value, label, catalogue, True)
            else:  # wall_model_id, roof_model_id, floor_model_id
                cleaned[field] = _model_id(value, label, catalogue, False)
        if 'protections' in cleaned and 'protected_pct' in cleaned:
            raise ConfigError(
                f"Surcharge sur « {group} » : des protections et un pourcentage de vitrage protégé "
                "s'excluent (D28) — le rayonnement direct serait réduit deux fois. Retirez l'un des deux."
            )
        if 'layout' in cleaned and 'glazing_pct' in cleaned:
            raise ConfigError(
                f"Surcharge sur « {group} » : une disposition explicite des fenêtres et un pourcentage de "
                "vitrage s'excluent — avec une disposition, le pourcentage est un résultat. Retirez l'un "
                "des deux."
            )
        if cleaned:
            out[group] = cleaned
    return out


def validate_params(raw, catalogue):
    """Contrôle la saisie et rend les paramètres complets, valeurs par défaut
    comprises. Lève ConfigError avec un message lisible.

    catalogue : {id: {'name', 'is_glazing'}} — le catalogue des parois, qui
    sert aussi aux protections saisies (lot 17, D32 : leur paroi en est un
    modèle opaque)."""
    if not isinstance(raw, dict):
        raise ConfigError("Paramètres attendus sous forme d'objet.")
    p = {**DEFAULT_PARAMS, **{k: v for k, v in raw.items() if k in DEFAULT_PARAMS}}
    out = {
        'glazing_pct': _number(p['glazing_pct'], "Pourcentage de vitrage", 0.0, GLAZING_PCT_MAX),
        'protected_pct': _number(p['protected_pct'], "Pourcentage de vitrage protégé", 0.0, 100.0),
    }
    out['glazing_model_id'] = (
        _model_id(p['glazing_model_id'], "Vitrage", catalogue, True)
        if out['glazing_pct'] > 0 or p['glazing_model_id'] not in (None, '') else None
    )
    out['wall_model_id'] = _model_id(p['wall_model_id'], "Murs", catalogue, False)
    out['roof_model_id'] = _model_id(p['roof_model_id'], "Toiture", catalogue, False)
    out['floor_model_id'] = _model_id(p['floor_model_id'], "Plancher bas", catalogue, False)

    vent = p['ventilation'] if isinstance(p['ventilation'], dict) else {}
    mode = vent.get('mode', 'rate')
    if mode not in ('rate', 'flow'):
        raise ConfigError("Ventilation : mode « rate » (vol/h) ou « flow » (m³/h) attendu.")
    out['ventilation'] = {
        'mode': mode,
        'rate_vol_h': _number(vent.get('rate_vol_h'), "Taux de renouvellement d'air",
                              0.0, VENT_RATE_MAX_VOL_H, allow_none=mode != 'rate'),
        'flow_m3h': _number(vent.get('flow_m3h'), "Débit de ventilation",
                            0.0, VENT_FLOW_MAX_M3H, allow_none=mode != 'flow'),
        'heat_recovery': _number(vent.get('heat_recovery', 0.0), "Rendement de récupération",
                                 0.0, HEAT_RECOVERY_MAX, allow_none=True) or 0.0,
    }
    out['c_vol_j_m3k'] = _number(p['c_vol_j_m3k'], "Capacité thermique volumique", C_VOL_MIN, C_VOL_MAX)
    out['internal_gains_w_m2'] = _number(p['internal_gains_w_m2'], "Apports internes",
                                         0.0, GAINS_MAX_W_M2, allow_none=True) or 0.0
    out['reference_area_m2'] = _number(p['reference_area_m2'], "Surface de référence",
                                       1.0, REFERENCE_AREA_MAX_M2, allow_none=True)
    # Lot 8 : surcharges par façade (D10/D11) et finesse de maille (D12).
    out['overrides'] = _validate_overrides(p['overrides'], catalogue)
    out['max_edge_m'] = _number(p['max_edge_m'], "Maille maximale", MAX_EDGE_MIN_M, MAX_EDGE_MAX_M,
                                allow_none=True)
    out['max_edge_glazing_m'] = _number(p['max_edge_glazing_m'], "Maille des vitrages et appendices",
                                        MAX_EDGE_GLAZING_MIN_M, MAX_EDGE_MAX_M, allow_none=True)
    if out['max_edge_glazing_m'] is not None and out['max_edge_m'] is not None \
            and out['max_edge_glazing_m'] > out['max_edge_m']:
        raise ConfigError(
            f"Maille des vitrages ({out['max_edge_glazing_m']:g} m) plus grossière que la maille générale "
            f"({out['max_edge_m']:g} m) : elle n'aurait aucun effet. Laissez-la vide, ou affinez-la."
        )
    # Lot 11 : le sol.
    soil = p['soil_type'] or DEFAULT_SOIL
    if soil not in SOIL_TYPES:
        raise ConfigError(f"Type de sol inconnu : « {soil} » (admis : {', '.join(SOIL_TYPES)}).")
    out['soil_type'] = soil
    coupling = p['ground_coupling'] or 'terre_plein'
    if coupling not in GROUND_COUPLINGS:
        raise ConfigError(
            f"Couplage au sol inconnu : « {coupling} » (attendu {' ou '.join(GROUND_COUPLINGS)})."
        )
    out['ground_coupling'] = coupling
    if coupling == 'vide_sanitaire':
        out['crawl_height_m'] = _number(p['crawl_height_m'], "Hauteur du vide sanitaire",
                                        CRAWL_HEIGHT_MIN_M, CRAWL_HEIGHT_MAX_M)
        out['crawl_vent_vol_h'] = _number(p['crawl_vent_vol_h'], "Ventilation du vide sanitaire",
                                          0.0, CRAWL_VENT_MAX_VOL_H)
        out['crawl_wall_model_id'] = _model_id(p['crawl_wall_model_id'],
                                               "Muret du vide sanitaire", catalogue, False)
    else:
        out['crawl_height_m'] = None
        out['crawl_vent_vol_h'] = None
        out['crawl_wall_model_id'] = None
    out['buried_depth_m'] = _number(p['buried_depth_m'], "Profondeur enterrée",
                                    0.0, BURIED_MAX_M, allow_none=True) or 0.0
    if out['glazing_model_id'] is None:
        glazed = sorted(g for g, f in out['overrides'].items()
                        if (f.get('glazing_pct', 0) > 0 or 'layout' in f) and 'glazing_model_id' not in f)
        if glazed:
            raise ConfigError(
                "Vitrage : choisissez un modèle du catalogue — des façades surchargées en demandent "
                f"({', '.join(glazed)}) sans modèle propre."
            )
    return out


# ── Enveloppe ──────────────────────────────────────────────────────────────────

def _natural_key(group):
    tail = op.wall_suffix(group)
    parts = tail.split('_')
    return (len(parts), [int(x) if x.isdigit() else x for x in parts])


def apply_openings(base_vertices, base_triangles, ratio, glazing_model_id, overrides=None,
                   buried_m=0.0):
    """Baies régulières sur chaque façade exposée, à partir de l'enveloppe de
    BASE. Rend (vertices, triangles, rapport par façade). Le rapport compte
    les baies **insérées** (surface rognée comprise), pas celles demandées.

    Lot 8 (D10/D11) : une façade surchargée prend son propre pourcentage
    (`glazing_pct`) et son propre modèle de vitrage (`glazing_model_id`) ;
    les autres gardent le global. Le rapport dit, par façade, le pourcentage
    effectivement demandé (`requested_pct`) et les champs surchargés
    (`overridden`).

    Lot 11 (D22, arbitré) : `buried_m` est la cote d'enterrement — les
    rangées de baies se posent AU-DESSUS, le pourcentage se cherche sur la
    surface restante, et le rapport dit par façade ce que l'enterrement a
    retiré — jamais un refus.

    Lot 14 (D29) : une façade surchargée d'une disposition (`layout`) reçoit
    exactement les fenêtres décrites (`openings.explicit_openings`), insérées
    en mode strict. Une disposition qui ne tient pas — y compris après une
    régénération qui a changé le mur — fait lever une ConfigError qui nomme,
    façade par façade, chaque fenêtre fautive et sa raison : jamais rognée.
    Le pourcentage obtenu en est un résultat (`requested_pct` à None,
    `status = 'disposition'`).

    Au-delà de `GLAZING_PCT_TRAME`, les baies d'une façade sont celles d'une
    **trame** (`openings.trame_plan`) et non plus la fenêtre type par étage :
    le rapport porte alors `trame` — rangées, baies, trumeaux, bandeaux, et le
    maximum que la géométrie du mur peut porter. Le cadre opaque est plus
    mince (`openings.TRAME_EDGE_M`), et c'est lui que `elevation.core`
    dessine, sans quoi les baies paraîtraient hors du cœur du mur.

    Chaque façade porte aussi son élévation (`elevation` : contour et cœur du
    mur en (s, t), baies posées), que la page Bâtiment dessine."""
    overrides = overrides or {}
    vertices = [list(v) for v in base_vertices]
    triangles = [dict(t) for t in base_triangles]
    planes = op.facade_planes(vertices, triangles)
    facades = []
    refused = []
    for g in sorted(planes, key=_natural_key):
        pl = planes[g]
        ov = overrides.get(g) or {}
        layout = ov.get('layout')
        ratio_g = ov['glazing_pct'] / 100.0 if 'glazing_pct' in ov else ratio
        model_g = ov.get('glazing_model_id') or glazing_model_id
        plan = None
        if layout:
            try:
                requested = op.explicit_openings(pl, layout, t_min=buried_m)
                vertices, triangles, inserted, reason = op.insert_openings(
                    vertices, triangles, g, pl, requested, model_g, strict=True)
            except op.OpeningsError as exc:
                refused.append((g, exc.problems or [str(exc)]))
                continue
        else:
            # La trame est calculée ICI, et pas seulement dans
            # `synthetic_openings` (qui sait aussi y basculer), parce que le
            # rapport de façade doit porter le motif retenu : c'est la seule
            # façon de lire à l'écran POURQUOI un taux élevé donne ces baies-là.
            plan = (op.trame_plan(pl, ratio_g, t_min=buried_m)
                    if ratio_g > op.TRAME_RATIO else None)
            requested = (op.trame_openings(pl, plan) if plan is not None
                         else op.synthetic_openings(pl, ratio_g, t_min=buried_m))
            vertices, triangles, inserted, reason = op.insert_openings(
                vertices, triangles, g, pl, requested, model_g)
        glazed = sum((o['s1'] - o['s0']) * (o['t1'] - o['t0']) for o in inserted if o['label'] == 'window')
        if layout:
            status = 'disposition'
        elif inserted:
            status = 'ok'
        elif reason == 'forme':
            status = 'non_traitable'
        elif ratio_g <= 0:
            status = 'sans_vitrage'
        else:
            status = 'trop_petite'
        azimuth = op.facade_azimuth(pl)
        facades.append({
            'group': g,
            'azimuth_deg': round(azimuth, 1),
            'orientation': op.facade_orientation(azimuth),
            'width_m': round(pl['width'], 2),
            'height_m': round(pl['height'], 2),
            'area_m2': round(pl['area'], 2),
            'requested': len(requested),
            'inserted': len(inserted),
            'glazed_m2': round(glazed, 2),
            'glazed_ratio': round(glazed / max(pl['area'], 1e-6), 4),
            # Lot 14 : avec une disposition, rien n'est demandé en pourcentage.
            'requested_pct': None if layout else round(ratio_g * 100.0, 1),
            'overridden': sorted(ov),
            'buried_m': round(min(buried_m, pl['height']), 2) if buried_m > 0 else 0.0,
            'status': status,
            # Trame (taux élevé) : le motif retenu, ou None pour la fenêtre type.
            'trame': op.trame_report(plan),
            'elevation': {
                'outline': op.outline_rings(pl['outline']),
                'core': op.outline_rings(
                    pl['outline'].buffer(-(plan['edge_m'] if plan else op.EDGE_MARGIN_M))
                    if pl['outline'] is not None else None),
                'windows': [{k: o[k] for k in ('label', 's0', 't0', 's1', 't1')} for o in inserted],
            },
        })
    # Une disposition sur un mur présent mais qui n'est pas une façade (moins
    # de 2 m², ou pas vertical) serait ignorée en silence : refusée aussi.
    # Un groupe absent de l'enveloppe reste une surcharge orpheline (lot 8).
    present = {t.get('group') for t in triangles}
    for g in sorted(overrides):
        if (overrides[g] or {}).get('layout') and g in present and g not in planes:
            refused.append((g, ["ce mur n'est pas une façade exploitable (moins de "
                                f"{op.MIN_FACADE_AREA_M2:g} m², ou pas vertical) : aucune fenêtre ne s'y pose."]))
    if refused:
        lines = [f"« {g} » — {p}" for g, problems in refused for p in problems]
        raise ConfigError(
            "Disposition des fenêtres refusée (elle n'est jamais rognée) :\n" + "\n".join(lines)
        )
    return vertices, triangles, facades


def _assign(triangles, params):
    """Modèle de paroi par famille, surcharges par groupe (lot 8, D10/D11),
    `direct_factor` sur les vitrages (D3), `alpha_ext` sur une toiture
    surchargée. Rend la liste des groupes laissés sans modèle (famille
    inconnue).

    Lot 12 (D24) : un appendice prend le modèle de mur (ou sa surcharge) et
    la marque `boundary = 'appendage'`, que le solveur lit — elle n'est
    jamais déduite du nom plus loin."""
    model_for = {family: params[key] for family, key, _glazing in FAMILIES}
    model_for['appendice'] = params['wall_model_id']
    overrides = params.get('overrides') or {}
    model_field = {'mur': 'wall_model_id', 'toiture': 'roof_model_id', 'sol': 'floor_model_id',
                   'appendice': 'wall_model_id'}
    unassigned = set()
    for tri in triangles:
        group = tri.get('group') or ''
        family = family_of(group)
        if family is None:
            unassigned.add(group)
            continue
        if family == 'protection':
            # Lot 16 : une protection porte déjà SON modèle (catalogue des
            # protections) et sa marque d'appendice — rien n'est réassigné.
            if tri.get('paroi_model_id') is None:
                unassigned.add(group)
            tri.pop('direct_factor', None)
            continue
        # Le vitrage hérite de la surcharge de SON mur (D10).
        owner = f"mur_{group[len('vitrage_'):]}" if family == 'vitrage' else group
        ov = overrides.get(owner) or {}
        if family == 'vitrage':
            model = ov.get('glazing_model_id') or model_for['vitrage']
        else:
            model = ov.get(model_field[family]) or model_for[family]
        if model is None:
            unassigned.add(group)
            continue
        tri['paroi_model_id'] = model
        if family == 'vitrage':
            # Lot 16 (D28) : une façade à protections ignore le pourcentage
            # protégé global — c'est leur géométrie qui ombre.
            protected = 0.0 if ov.get('protections') else ov.get('protected_pct', params['protected_pct'])
            tri['direct_factor'] = round(1.0 - protected / 100.0, 6)
        else:
            tri.pop('direct_factor', None)
        if family == 'toiture' and ov.get('alpha_ext') is not None:
            tri['alpha_ext'] = ov['alpha_ext']
        if family == 'sol':
            tri['boundary'] = 'ground'
        if family == 'appendice':
            tri['boundary'] = 'appendage'
    return sorted(unassigned)


def estimated_storeys(volume_m3, floor_m2):
    """Niveaux estimés : hauteur moyenne (volume / emprise) en étages de 2,8 m."""
    if not volume_m3 or not floor_m2:
        return None
    return max(1, int(round(volume_m3 / floor_m2 / op.STOREY_M)))


def interior_inputs(params, summary):
    """Entrées « intérieur » du solveur, dérivées des paramètres et de
    l'enveloppe close : débit, rendement, capacité de l'air, apports internes.

    Apports internes (D7) : saisis en W/m² de surface de référence. Sans
    surface saisie, elle est estimée à emprise au sol × niveaux estimés — et
    dite estimée."""
    volume = summary.get('volume_m3')
    if volume is None:
        raise ConfigError("Volume inconnu : l'enveloppe ne se referme pas.")
    vent = params['ventilation']
    flow = vent['rate_vol_h'] * volume if vent['mode'] == 'rate' else vent['flow_m3h']
    floor = (summary.get('areas_m2') or {}).get('sol') or 0.0
    storeys = estimated_storeys(volume, floor)
    reference = params.get('reference_area_m2')
    estimated = reference is None
    if estimated:
        reference = floor * storeys if storeys else None
    gains_w = params['internal_gains_w_m2'] * reference if reference else 0.0
    return {
        'volume_m3': volume,
        'debit_vent_m3h': round(flow, 2),
        'eta_recup_vent': vent['heat_recovery'],
        'c_air_int': round(params['c_vol_j_m3k'] * volume, 1),
        'reference_area_m2': round(reference, 1) if reference else None,
        'reference_area_estimated': estimated,
        'storeys_estimated': storeys,
        'apports_internes_w': round(gains_w, 1),
    }


NOON_DATES = (('june', 23.44), ('december', -23.44))


def _place_protections(vertices, triangles, facades, planes, overrides):
    """Lot 16 (D28) : les protections d'une façade (`protections`, saisies au
    lot 17) posées sur CHACUNE de ses fenêtres — baies synthétiques ou
    disposition du lot 14, telles qu'insérées (`elevation.windows`). Groupe
    `protection_<suffixe du mur>_<n° de fenêtre>` ; une protection ajourée
    prend un objet propre (`obj`), pour que sa transmittance s'applique une
    fois par protection traversée. Posées APRÈS les baies, sans toucher au
    maillage du mur (lot 15).

    Deux protections de fenêtres voisines qui se recouvrent (casquettes
    filantes) restent telles quelles — l'ombrage n'en est pas faussé — et le
    recouvrement est compté (`protection_overlaps`). Modifie `vertices`,
    `triangles` et les façades en place. Lève ConfigError."""
    from . import protections as pr

    for fac in facades:
        posed = (overrides.get(fac['group']) or {}).get('protections') or {}
        if not posed:
            continue
        plane = planes[fac['group']]
        suffix = op.wall_suffix(fac['group'])
        windows = [w for w in (fac.get('elevation') or {}).get('windows', []) if w['label'] == 'window']
        boxes = []
        n_tris = 0
        for n, window in enumerate(windows, 1):
            group = f'protection_{suffix}_{n}'
            box = None
            for family, spec in posed.items():
                try:
                    pv, pt = pr.build({'family': family, 'params': spec['params'],
                                       'paroi_model_id': spec['paroi_model_id'], 'k': spec.get('k')},
                                      window, plane, group)
                except pr.ProtectionError as exc:
                    raise ConfigError(
                        f"Protection « {pr.LABELS[family]} » sur « {fac['group']} », fenêtre {n} : {exc}"
                    ) from None
                offset = len(vertices)
                vertices.extend(pv)
                for tri in pt:
                    tri = {**tri, 'v': [i + offset for i in tri['v']]}
                    if 'obj' in tri:
                        tri['obj'] = f'{group}_{family}'
                    triangles.append(tri)
                n_tris += len(pt)
                pbox = [[min(v[k] for v in pv), max(v[k] for v in pv)] for k in range(3)]
                box = pbox if box is None else [[min(box[k][0], pbox[k][0]), max(box[k][1], pbox[k][1])]
                                                for k in range(3)]
            if box is not None:
                boxes.append(box)
        overlaps = sum(
            1 for i in range(len(boxes)) for j in range(i + 1, len(boxes))
            if all(min(boxes[i][k][1], boxes[j][k][1]) - max(boxes[i][k][0], boxes[j][k][0]) > 1e-6
                   for k in range(3))
        )
        fac['protections'] = [{'family': family, 'label': pr.LABELS[family],
                               'summary': pr.summarize(family, spec['params'], spec.get('k'))}
                              for family, spec in posed.items()]
        fac['protection_triangles'] = n_tris
        fac['protection_overlaps'] = overlaps
        fac['protection_reach_m'] = round(max(pr.reach(f, s['params']) for f, s in posed.items()), 3)
        # D28 : les protections remplacent le pourcentage protégé, global compris.
        fac['protected_pct'] = 0.0
        fac['direct_factor'] = 1.0


# Lot 17 (D33) : la maille du vitrage place le bord de l'ombre d'une
# protection, qui est un parallélogramme oblique et non une bande horizontale.
# Conseil : au plus la plus petite dimension de baie divisée par ce facteur…
MESH_WINDOW_DIVISOR = 6.0
# … et au plus la profondeur saillante de la protection divisée par celui-ci.
MESH_REACH_DIVISOR = 3.0
# Plancher du conseil : la maille des vitrages ne descend pas sous
# MAX_EDGE_GLAZING_MIN_M, inutile de conseiller plus fin.
MESH_ADVICE_MIN_M = MAX_EDGE_GLAZING_MIN_M


def _protection_mesh(facades, params):
    """Lot 17 (D33) : par façade à protections, la maille en vigueur pour ses
    vitrages, celle que la géométrie posée demanderait, et si la première est
    trop grossière.

    **Remarque, jamais refus** : une maille grossière reste légitime pour un
    dégrossissage. Rend None (aucune façade protégée) ou pose
    `fac['protection_mesh'] = {'edge_m', 'advised_m', 'coarse'}` ; `edge_m` à
    None veut dire « aucun raffinement demandé » — une baie d'un ou deux
    triangles est alors tout au soleil ou tout à l'ombre."""
    edge = params.get('max_edge_glazing_m') or params.get('max_edge_m')
    for fac in facades:
        if not fac.get('protections'):
            continue
        windows = [w for w in (fac.get('elevation') or {}).get('windows', []) if w['label'] == 'window']
        sizes = [min(w['s1'] - w['s0'], w['t1'] - w['t0']) for w in windows]
        advised = fac.get('protection_reach_m', 0.0) / MESH_REACH_DIVISOR
        if sizes:
            advised = min(advised, min(sizes) / MESH_WINDOW_DIVISOR)
        advised = max(round(advised, 2), MESH_ADVICE_MIN_M)
        fac['protection_mesh'] = {
            'edge_m': edge,
            'advised_m': advised,
            'coarse': edge is None or edge > advised + 1e-9,
        }


def _noon_direct(vertices, triangles, facades, latitude_deg):
    """Lot 16 : part du rayonnement direct que reçoivent les vitrages d'une
    façade à protections, le 21 juin et le 21 décembre à midi solaire —
    calculée par le même lancer de rayons que l'ombrage, sur ces deux
    directions seulement, contre le bâtiment et ses protections (sans les
    voisins : c'est l'effet des protections qu'elle montre). Rapportée au
    direct qu'ils recevraient sans aucun obstacle : 1 = rien n'ombre, 0 =
    tout. None si le soleil ne frappe pas la façade à ce moment (nord), ou si
    la latitude est inconnue. Ce sont les deux chiffres qui montrent qu'une
    casquette n'est pas un `protected_pct` : elle coupe l'été, pas l'hiver."""
    targets = [fac for fac in facades if fac.get('protections')]
    if not targets:
        return
    if latitude_deg is None:
        for fac in targets:
            fac['direct_noon'] = None
        return
    import numpy as np

    from . import geometry, shadow

    geom = geometry.compute_envelope_geometry(vertices, triangles)
    envelope = {'vertices': vertices, 'triangles': triangles}
    intersector = shadow.build_occluder_intersector(envelope)
    vegetation = shadow.build_vegetation_scene(envelope)
    V = np.asarray(vertices, dtype=float)
    for fac in targets:
        glazing = f"vitrage_{op.wall_suffix(fac['group'])}"
        idx = [i for i, g in enumerate(geom) if g.get('group') == glazing]
        out = {}
        for label, decl in NOON_DATES:
            elevation = 90.0 - abs(float(latitude_deg) - decl)
            azimuth = 180.0 if latitude_deg >= decl else 0.0
            if elevation <= 0 or not idx:
                out[label] = None
                continue
            direction = shadow.sun_direction(azimuth, elevation)
            normals = np.asarray([geom[i]['normal'] for i in idx], dtype=float)
            areas = np.asarray([geom[i]['area'] for i in idx], dtype=float)
            cos = normals @ direction
            facing = cos > 1e-6
            if not facing.any():
                out[label] = None
                continue
            centers = np.asarray([V[geom[i]['v']].mean(axis=0) for i in idx])[facing]
            origins = centers + normals[facing] * shadow.RAY_ORIGIN_EPSILON
            directions = np.tile(direction, (len(origins), 1))
            transmitted = (~intersector.intersects_any(origins, directions)).astype(float)
            if vegetation is not None and transmitted.any():
                visible = transmitted > 0
                transmitted[visible] = vegetation.transmittance(origins[visible], directions[visible])
            weight = areas[facing] * cos[facing]
            out[label] = round(float((weight * transmitted).sum() / weight.sum()), 3)
        fac['direct_noon'] = out


def configure(base_envelope, params, max_triangles=None, latitude_deg=None):
    """Enveloppe configurée à partir de l'enveloppe de base et de paramètres
    déjà contrôlés (`validate_params`). Lève ConfigError si l'enveloppe ne se
    referme plus après insertion des baies — ce qui serait un défaut, pas une
    saisie à corriger.

    max_triangles (lot 10) : plafond appliqué au raffinement — l'appelant
    Django y passe le réglage d'administration (`settings_store`) ; None
    retombe sur `simulation.MAX_TRIANGLES` (le plafond d'architecture).

    latitude_deg (lot 16) : latitude de l'étude, pour la part du direct à
    midi aux solstices (None : non calculée).

    Rend {'vertices', 'triangles', 'summary', 'openings', 'interior'}."""
    if not base_envelope or not base_envelope.get('triangles'):
        raise ConfigError("Aucun bâtiment validé : validez d'abord le bâtiment étudié à l'étape Environnement.")
    ratio = params['glazing_pct'] / 100.0
    overrides = params.get('overrides') or {}
    # Lot 11 (D22) : la cote d'enterrement ne peut pas avaler le bâtiment.
    buried = float(params.get('buried_depth_m') or 0.0)
    if buried > 0:
        zs = [v[2] for v in base_envelope['vertices']]
        height = max(zs) - min(zs)
        if buried >= height:
            raise ConfigError(
                f"Profondeur enterrée ({buried:g} m) supérieure ou égale à la hauteur du bâtiment "
                f"({height:.1f} m) : un bâtiment entièrement enterré n'est pas modélisable."
            )
    vertices, triangles, facades = apply_openings(
        base_envelope['vertices'], base_envelope['triangles'], ratio, params['glazing_model_id'],
        overrides=overrides, buried_m=buried)
    # Part protégée effective par façade — la même règle que `_assign` (le
    # vitrage hérite de la surcharge de son mur) : le compte rendu dit ce que
    # le solveur lira, pas seulement le global.
    for fac in facades:
        protected = (overrides.get(fac['group']) or {}).get('protected_pct', params['protected_pct'])
        fac['protected_pct'] = protected
        fac['direct_factor'] = round(1.0 - protected / 100.0, 6)
    # Lot 16 (D28) : protections posées sur chaque fenêtre des façades qui en
    # portent — AVANT l'assignation (elles gardent leur modèle) et AVANT le
    # raffinement (maillées finement avec les vitrages).
    if any((ov or {}).get('protections') for ov in overrides.values()):
        planes = op.facade_planes(base_envelope['vertices'], base_envelope['triangles'])
        _place_protections(vertices, triangles, facades, planes, overrides)
        # Lot 17 (D33) : la maille conseillée se déduit des baies et de la
        # géométrie posée — donc après la pose, et avant le raffinement, dont
        # elle ne dépend pas (c'est le réglage qui est jugé, pas son effet).
        _protection_mesh(facades, params)
    unassigned = _assign(triangles, params)
    # Raffinement (lot 8, D12) : APRÈS les baies — raffiner avant ajouterait
    # des sommets sur le contour que `_group_boundary_ring` exige unique — et
    # après l'assignation, pour que les enfants héritent de `paroi_model_id`,
    # `direct_factor`, `boundary` et `alpha_ext`.
    #
    # Lot 13 (D26) : une maille propre aux vitrages et aux appendices
    # (`max_edge_glazing_m`), plus fine que la maille générale, ou seule.
    refine = None
    view = None
    max_edge = params.get('max_edge_m')
    fine_edge = params.get('max_edge_glazing_m')
    if max_edge or fine_edge:
        n_before = len(triangles)
        # Lot 13 : le maillage d'avant raffinement, gardé pour la vue 3D
        # quand le raffiné serait trop lourd pour le navigateur (VIEW_MAX).
        view = {'vertices': [list(v) for v in vertices],
                'triangles': [{'v': list(t['v']), 'group': t.get('group'),
                               'paroi_model_id': t.get('paroi_model_id'), 'boundary': t.get('boundary')}
                              for t in triangles]}
        label = f"{max_edge:g} m" if max_edge else "maille générale absente"
        if fine_edge:
            label += f", vitrages et appendices à {fine_edge:g} m"
        try:
            vertices, triangles = refine_envelope(
                vertices, triangles, max_edge or math.inf, fine_edge_length=fine_edge,
                is_fine=lambda t: family_of(t.get('group')) in ('vitrage', 'appendice', 'protection'),
            )
        except GeometryError as exc:
            raise ConfigError(f"Raffinement ({label}) impossible : {exc}") from exc
        # Refusé ici, avec le compte : découvrir le plafond du solveur au
        # lancement du calcul serait trop tard. Le plafond vient de l'appelant
        # (réglage d'administration, lot 10) ; à défaut, celui du module.
        # Import différé : `simulation` charge le solveur (numpy, scipy),
        # inutile à une configuration sans raffinement.
        if max_triangles is None:
            from .simulation import MAX_TRIANGLES
            max_triangles = MAX_TRIANGLES
        if len(triangles) > max_triangles:
            raise ConfigError(
                f"Raffinement ({label}) : {len(triangles)} triangles, au-delà du "
                f"plafond de calcul de {max_triangles}. Augmentez la maille maximale."
            )
        refine = {'max_edge_m': max_edge, 'max_edge_glazing_m': fine_edge, 'triangles_before': n_before,
                  'triangles_after': len(triangles),
                  'fine_triangles': sum(1 for t in triangles
                                        if family_of(t.get('group')) in ('vitrage', 'appendice', 'protection'))}
    try:
        summary = so.envelope_report(vertices, triangles)
    except GeometryError as exc:
        raise ConfigError(f"Enveloppe avec baies inexploitable : {exc}") from exc
    if not summary['closed']:
        raise ConfigError(
            "L'enveloppe ne se referme plus après insertion des baies : configuration refusée. "
            "Essayez un autre pourcentage de vitrage, et signalez le bâtiment."
        )
    # Lot 16 : part du direct reçue à midi aux solstices, sur le maillage final.
    _noon_direct(vertices, triangles, facades, latitude_deg)

    base_triangles = base_envelope['triangles']
    mitoyen_walls = sorted({t['group'] for t in base_triangles if (t.get('group') or '').endswith('_mitoyen')})
    facade_groups = {t['group'] for t in base_triangles if op.is_facade_group(t.get('group'))}
    global_direct = round(1.0 - params['protected_pct'] / 100.0, 6)
    exposed_area = sum(f['area_m2'] for f in facades)
    glazed_area = sum(f['glazed_m2'] for f in facades)
    report = {
        'requested_pct': params['glazing_pct'],
        # Sur la surface des façades exposées (hors mitoyens), baies cadre compris.
        'obtained_pct': round(100.0 * glazed_area / exposed_area, 1) if exposed_area > 0 else 0.0,
        'glazed_m2': round(glazed_area, 1),
        'exposed_wall_m2': round(exposed_area, 1),
        'windows': sum(f['inserted'] for f in facades),
        # Façades dont le taux demandé dépasse ce que leur géométrie peut
        # porter : la trame y est posée à son maximum, jamais refusée — et
        # c'est dit, parce qu'un taux obtenu inférieur au taux saisi sans un
        # mot est exactement le défaut que l'ancienne borne cachait.
        'trame_saturated': [f['group'] for f in facades
                            if (f.get('trame') or {}).get('saturated')],
        'facades': facades,
        'mitoyen_walls': mitoyen_walls,
        # Murs exposés trop petits pour être une façade (< 2 m²) : jamais vitrés.
        'small_walls': sorted(facade_groups - {f['group'] for f in facades}, key=_natural_key),
        'unassigned_groups': unassigned,
        # Facteur du global seul : une façade surchargée porte le sien
        # (`facades[].direct_factor`), et `direct_factor_varies` le signale.
        'direct_factor': global_direct,
        'direct_factor_varies': any(f['direct_factor'] != global_direct
                                    for f in facades if f['glazed_m2'] > 0),
        # Lot 8 : surcharges dont le groupe n'existe pas (ou plus) dans
        # l'enveloppe de base — ni appliquées ni perdues, à retirer ou à
        # reposer sur le bon groupe depuis la page.
        'orphan_overrides': sorted(g for g in overrides
                                   if g not in {t.get('group') for t in base_triangles}),
        'refine': refine,
    }
    # Lot 11 : ce que le solveur lira du sol (simulation.build_ground_model).
    ground_cfg = {
        'soil_type': params.get('soil_type') or DEFAULT_SOIL,
        'coupling': params.get('ground_coupling') or 'terre_plein',
        'crawl_height_m': params.get('crawl_height_m'),
        'crawl_vent_vol_h': params.get('crawl_vent_vol_h'),
        'crawl_wall_model_id': params.get('crawl_wall_model_id'),
        'buried_depth_m': buried,
    }
    report['ground'] = ground_cfg
    out = {
        'vertices': vertices,
        'triangles': triangles,
        'summary': summary,
        'openings': report,
        'interior': interior_inputs(params, summary),
        'ground': ground_cfg,
    }
    # Lot 13 : au-delà de VIEW_MAX_TRIANGLES, la vue 3D et la carte des flux
    # reçoivent le maillage d'avant raffinement (même géométrie, mêmes
    # groupes) — gardé seulement dans ce cas.
    if view is not None and len(triangles) > VIEW_MAX_TRIANGLES:
        out['view'] = view
    return out
