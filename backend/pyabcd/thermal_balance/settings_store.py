"""Réglages d'administration du module (lot 10, D17).

Un seul réglage aujourd'hui : **le plafond de triangles d'un bâtiment**,
`max_triangles`. Il s'applique à tous les groupes et tous les utilisateurs,
et il est lu par la configuration du bâtiment (refus d'un raffinement qui le
dépasserait), par le calcul (refus d'une enveloppe au-delà) et par la page
Bâtiment (affichage de la borne).

Deux bornes et un défaut, et leur raison :

- **haute** : `simulation.MAX_TRIANGLES` (200 000 depuis le 2026-10-07), le
  plafond de l'ARCHITECTURE — géométrie et ombrage plafonnés au même
  nombre. L'administrateur peut y monter ; la mémoire et la durée au-delà de
  20 000 sont extrapolées, pas mesurées (~+750 Mo à 20 000, ~7,5 Go à
  200 000 : hors de portée d'un pod à 1 Gi) ;
- **basse** : 500 — en dessous, même un bâtiment simple vitré est refusé ;
- **défaut** : `DEFAULT_MAX_TRIANGLES` (20 000), appliqué tant qu'aucun
  réglage n'est enregistré, ou si la valeur en base est illisible. Jusqu'au
  2026-10-07, le défaut était le plafond d'architecture ; les séparer évite
  que la hausse du plafond fasse passer tout le monde à 200 000 sans
  décision.

Lu en base à chaque usage (une requête légère), jamais mis en cache : avec
deux processus gunicorn, un cache ferait coexister deux valeurs après un
changement.

Lot 12 (D31) : deux réglages de plus, les seuils de classement en
appendice — `e_min` (élément mince, 1,0 m par défaut, de 0,3 à 2,0 m) et
`h_min` (partie basse, 1,8 m par défaut, de 1,0 à 2,5 m). Lus au moment de
valider le bâtiment étudié. Les changer ne reclasse pas les bâtiments déjà
validés : ils le seront à leur prochaine validation.
"""
from ..models import ThermalSetting
from .scene_objects import E_MIN_M, H_MIN_M
from .shadow import DEFAULT_AZIMUTH_STEP_DEG, GRID_STEPS_DEG
from .simulation import MAX_TRIANGLES as MAX_TRIANGLES_CEILING

KEY_MAX_TRIANGLES = 'max_triangles'
MAX_TRIANGLES_MIN = 500
DEFAULT_MAX_TRIANGLES = 20_000

KEY_E_MIN = 'thin_e_min_m'
KEY_H_MIN = 'thin_h_min_m'
E_MIN_BOUNDS = (0.3, 2.0)
H_MIN_BOUNDS = (1.0, 2.5)

# Lot 13 (D26) : pas de la grille d'ombrage, parmi GRID_STEPS_DEG.
KEY_GRID_STEP = 'shadow_grid_step_deg'
DEFAULT_GRID_STEP_DEG = DEFAULT_AZIMUTH_STEP_DEG


def max_triangles():
    """Plafond de triangles en vigueur : le réglage enregistré, borné, ou
    `DEFAULT_MAX_TRIANGLES`. Une valeur illisible en base (ligne modifiée à
    la main) retombe sur le défaut plutôt que de bloquer tout calcul."""
    raw = (ThermalSetting.objects.filter(key=KEY_MAX_TRIANGLES)
           .values_list('value', flat=True).first())
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_MAX_TRIANGLES
    return max(MAX_TRIANGLES_MIN, min(MAX_TRIANGLES_CEILING, value))


def set_max_triangles(raw, updated_by=''):
    """Enregistre le plafond. Lève ValueError (message lisible) hors bornes.
    Rend la valeur enregistrée."""
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError("Plafond de triangles : un entier est attendu.") from None
    if not (MAX_TRIANGLES_MIN <= value <= MAX_TRIANGLES_CEILING):
        raise ValueError(
            f"Plafond de triangles : entre {MAX_TRIANGLES_MIN} et {MAX_TRIANGLES_CEILING}. "
            f"{MAX_TRIANGLES_CEILING} est le plafond de l'architecture (géométrie, ombrage) : il ne se "
            "dépasse pas par ce réglage."
        )
    ThermalSetting.objects.update_or_create(
        key=KEY_MAX_TRIANGLES, defaults={'value': value, 'updated_by': updated_by or ''})
    return value


def _threshold(key, default, bounds):
    raw = ThermalSetting.objects.filter(key=key).values_list('value', flat=True).first()
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if value != value:  # NaN
        return default
    return max(bounds[0], min(bounds[1], value))


def thin_thresholds():
    """(e_min, h_min) en vigueur, en mètres (D31). Une valeur illisible en
    base retombe sur le défaut, une valeur hors bornes est bornée."""
    return _threshold(KEY_E_MIN, E_MIN_M, E_MIN_BOUNDS), _threshold(KEY_H_MIN, H_MIN_M, H_MIN_BOUNDS)


def set_thin_thresholds(e_min=None, h_min=None, updated_by=''):
    """Enregistre e_min et/ou h_min. Lève ValueError (message lisible) hors
    bornes ; rien n'est écrit si l'un des deux est refusé."""
    writes = []
    for raw, key, bounds, label in ((e_min, KEY_E_MIN, E_MIN_BOUNDS, "Épaisseur minimale e_min"),
                                    (h_min, KEY_H_MIN, H_MIN_BOUNDS, "Hauteur minimale h_min")):
        if raw is None:
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{label} : un nombre est attendu.") from None
        if not (bounds[0] <= value <= bounds[1]):
            raise ValueError(f"{label} : entre {bounds[0]:g} et {bounds[1]:g} m.")
        writes.append((key, value))
    for key, value in writes:
        ThermalSetting.objects.update_or_create(key=key, defaults={'value': value, 'updated_by': updated_by or ''})
    return thin_thresholds()


def grid_step():
    """Pas de la grille d'ombrage en vigueur (degrés). Une valeur illisible ou
    hors de la liste retombe sur le défaut (15°)."""
    raw = ThermalSetting.objects.filter(key=KEY_GRID_STEP).values_list('value', flat=True).first()
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_GRID_STEP_DEG
    return value if value in GRID_STEPS_DEG else DEFAULT_GRID_STEP_DEG


def set_grid_step(raw, updated_by=''):
    """Enregistre le pas de la grille d'ombrage. Lève ValueError hors de la
    liste. Un changement périme les ombrages existants à leur prochain usage
    (le calcul compare le pas enregistré avec l'ombrage)."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ValueError("Pas de la grille d'ombrage : un nombre est attendu.") from None
    if value not in GRID_STEPS_DEG:
        raise ValueError(
            f"Pas de la grille d'ombrage : {', '.join(f'{s:g}' for s in GRID_STEPS_DEG)}° seulement."
        )
    ThermalSetting.objects.update_or_create(key=KEY_GRID_STEP, defaults={'value': value,
                                                                         'updated_by': updated_by or ''})
    return value


def describe():
    """Les réglages tels que la page d'administration les affiche."""
    row = ThermalSetting.objects.filter(key=KEY_MAX_TRIANGLES).first()
    e_min, h_min = thin_thresholds()
    thin_rows = {r.key: r for r in ThermalSetting.objects.filter(key__in=(KEY_E_MIN, KEY_H_MIN))}
    return {
        'max_triangles': max_triangles(),
        'max_triangles_min': MAX_TRIANGLES_MIN,
        'max_triangles_ceiling': MAX_TRIANGLES_CEILING,
        'max_triangles_default': DEFAULT_MAX_TRIANGLES,
        'is_overridden': row is not None,
        'updated_by': (row.updated_by or None) if row else None,
        'updated_at': row.updated_at.isoformat() if row else None,
        # Lot 12 (D31) : seuils de classement en appendice.
        'thin_e_min_m': e_min,
        'thin_e_min_default': E_MIN_M,
        'thin_e_min_bounds': list(E_MIN_BOUNDS),
        'thin_h_min_m': h_min,
        'thin_h_min_default': H_MIN_M,
        'thin_h_min_bounds': list(H_MIN_BOUNDS),
        'thin_is_overridden': bool(thin_rows),
        # Lot 13 (D26) : grille d'ombrage.
        'shadow_grid_step_deg': grid_step(),
        'shadow_grid_steps': list(GRID_STEPS_DEG),
        'shadow_grid_step_default': DEFAULT_GRID_STEP_DEG,
    }
