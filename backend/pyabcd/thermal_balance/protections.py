"""Protections solaires (lot 15, D27 ; saisie du lot 17, D32) — gabarit de
saisie, contrôle et géométrie.

Lot 17 : une protection ne se choisit plus dans un catalogue, elle **se
saisit** sur la façade — une case à cocher par famille, puis ses paramètres,
qui ont une valeur par défaut (`DEFAULTS`) et restent modifiables un à un.
`fields()` rend le gabarit servi au frontend, `fill_defaults()` complète une
saisie partielle, `summarize()` la décrit en une ligne pour le compte rendu.
Les bornes et les refus ci-dessous sont ceux du lot 15, inchangés.

Une protection est une **géométrie**, pas un coefficient : elle produit des
triangles d'appendice (D24 — deux faces extérieures, aucun lien avec l'air
intérieur, D25) posés relativement à une fenêtre, que l'ombrage par lancer de
rayons traite comme tout le reste du bâtiment. C'est la maille (lot 13) qui
fait la précision de l'ombre.

Repère de la fenêtre (D27) : s vers la droite vu de l'extérieur, t vers le
haut, n sortant — celui de `openings.facade_planes` (u, +Z, n), qui est
direct (u × z = n). Une fenêtre est {s0, t0, s1, t1}. Paramètres, en mètres
(angles en degrés), noms de D27 :

- `casquette` : p (profondeur, horizontale, perpendiculaire à la façade),
  e_haut (hauteur de sa sous-face au-dessus du linteau), d_g, d_d (débords
  au-delà des tableaux), epaisseur ;
- `joue` : p, cote (`gauche`, `droite`, `les_deux`), e_lat (écart au
  tableau), d_h, d_b (débords au-delà du linteau et de l'appui), epaisseur ;
- `lames` : orientation (`horizontales`, `verticales`), l (largeur d'une
  lame), pas (entraxe), beta (inclinaison, depuis la perpendiculaire à la
  façade : 0° grand ouvert, 90° fermé contre la façade), d (distance de leur
  bord intérieur au nu), d_g, d_d, d_h, d_b (débords).

Casquette et joue sont des **parallélépipèdes clos** collés au mur (dessus,
dessous, chant, côtés, et la face contre le mur) ; une lame est une
**plaque** (deux triangles, deux faces extérieures). Les appendices sont
posés APRÈS les baies, sans toucher au maillage du mur : le contact est
géométrique, pas topologique. Chaque face porte le modèle de paroi de la
protection : son inertie ne compte que pour sa propre température, puisque
rien n'en revient à l'intérieur (D25) — un bloc clos dont chaque face est une
paroi n'affecte donc pas les besoins.

Une protection **ajourée** porte `k` : ses triangles portent `k` et `obj`, et
passent par la scène translucide de l'ombrage (`shadow.VegetationScene` :
`k` appliqué une fois par objet traversé) au lieu du maillage opaque.

Module pur (ni Django, ni réseau). Refus lisibles : chaque refus cite la
valeur et la borne.
"""
import math

import numpy as np

FAMILIES = ('casquette', 'joue', 'lames')
JOUE_SIDES = ('gauche', 'droite', 'les_deux')
LAME_ORIENTATIONS = ('horizontales', 'verticales')

# Bornes (D27 : « à fixer à l'écriture »). Une profondeur de plus de 3 m est
# un auvent, une épaisseur de plus de 0,5 m un ouvrage ; au-delà de 60 lames
# par fenêtre, le maillage enfle sans rien apprendre de plus.
P_MAX_M = 3.0
OVERHANG_MAX_M = 3.0
OFFSET_MAX_M = 2.0
THICKNESS_MIN_M, THICKNESS_MAX_M = 0.005, 0.5
LAME_WIDTH_MIN_M, LAME_WIDTH_MAX_M = 0.02, 0.6
PITCH_MAX_M = 2.0
LAMES_MAX = 60
K_MIN, K_MAX = 0.0, 1.0

# Paramètres admis par famille : (nom, borne basse, borne haute, borne basse
# stricte). Les champs textuels sont contrôlés à part.
SPECS = {
    'casquette': (('p', 0.0, P_MAX_M, True), ('e_haut', 0.0, OFFSET_MAX_M, False),
                  ('d_g', 0.0, OVERHANG_MAX_M, False), ('d_d', 0.0, OVERHANG_MAX_M, False),
                  ('epaisseur', THICKNESS_MIN_M, THICKNESS_MAX_M, False)),
    'joue': (('p', 0.0, P_MAX_M, True), ('e_lat', 0.0, OFFSET_MAX_M, False),
             ('d_h', 0.0, OVERHANG_MAX_M, False), ('d_b', 0.0, OVERHANG_MAX_M, False),
             ('epaisseur', THICKNESS_MIN_M, THICKNESS_MAX_M, False)),
    'lames': (('l', LAME_WIDTH_MIN_M, LAME_WIDTH_MAX_M, False), ('pas', 0.0, PITCH_MAX_M, True),
              ('beta', 0.0, 90.0, False), ('d', 0.0, OFFSET_MAX_M, False),
              ('d_g', 0.0, OVERHANG_MAX_M, False), ('d_d', 0.0, OVERHANG_MAX_M, False),
              ('d_h', 0.0, OVERHANG_MAX_M, False), ('d_b', 0.0, OVERHANG_MAX_M, False)),
}
TEXT_PARAMS = {'joue': ('cote', JOUE_SIDES), 'lames': ('orientation', LAME_ORIENTATIONS)}


class ProtectionError(ValueError):
    pass


# ── Saisie (lot 17, D32) ──────────────────────────────────────────────────────
#
# Une protection se saisit sur la façade : une case à cocher par famille, puis
# ses paramètres, qui ont une valeur par défaut et restent modifiables un à un.
# Ces défauts sont ceux des modèles types les plus courants du catalogue
# `tb_solar_protection` supprimé (migration 0014) : la table ne nommait que des
# jeux de paramètres, et c'est ici que les valeurs vivent désormais — module
# pur, donc testable sans base.

LABELS = {'casquette': 'Casquette', 'joue': 'Joues latérales',
          'lames': 'Brise-soleil à lames'}

DEFAULTS = {
    'casquette': {'p': 0.6, 'e_haut': 0.2, 'd_g': 0.3, 'd_d': 0.3, 'epaisseur': 0.12},
    'joue': {'p': 0.4, 'cote': 'les_deux', 'e_lat': 0.1, 'd_h': 0.2, 'd_b': 0.0,
             'epaisseur': 0.12},
    'lames': {'orientation': 'horizontales', 'l': 0.15, 'pas': 0.12, 'beta': 30.0, 'd': 0.1,
              'd_g': 0.1, 'd_d': 0.1, 'd_h': 0.1, 'd_b': 0.1},
}

# Paroi proposée par défaut à chaque famille, par NOM : le catalogue
# `tb_wall_model` porte des identifiants qui dépendent de la base, jamais
# écrits en dur. Ces trois parois viennent de la migration 0014, qui les a
# laissées au catalogue des parois (D32).
DEFAULT_WALL_NAME = {
    'casquette': 'Protection — dalle béton 12 cm',
    'joue': 'Protection — dalle béton 12 cm',
    'lames': 'Protection — lame bois 27 mm',
}

# Ordre d'affichage des champs, famille par famille — le champ textuel d'abord
# quand il y en a un : c'est lui qui donne son sens au reste.
ORDER = {
    'casquette': ('p', 'e_haut', 'd_g', 'd_d', 'epaisseur'),
    'joue': ('cote', 'p', 'e_lat', 'd_h', 'd_b', 'epaisseur'),
    'lames': ('orientation', 'l', 'pas', 'beta', 'd', 'd_g', 'd_d', 'd_h', 'd_b'),
}

PARAM_LABELS = {
    'p': ('Profondeur', 'm'),
    'e_haut': ('Hauteur au-dessus du linteau', 'm'),
    'e_lat': ('Écart au tableau', 'm'),
    'epaisseur': ('Épaisseur', 'm'),
    'd_g': ('Débord gauche', 'm'),
    'd_d': ('Débord droit', 'm'),
    'd_h': ('Débord haut', 'm'),
    'd_b': ('Débord bas', 'm'),
    'cote': ('Côté', ''),
    'orientation': ('Orientation', ''),
    'l': ('Largeur de lame', 'm'),
    'pas': ('Entraxe', 'm'),
    'beta': ('Inclinaison depuis la perpendiculaire', '°'),
    'd': ('Distance au nu de la façade', 'm'),
}

CHOICE_LABELS = {'gauche': 'Gauche', 'droite': 'Droite', 'les_deux': 'Les deux',
                 'horizontales': 'Horizontales', 'verticales': 'Verticales'}


def fields(family):
    """Gabarit de saisie d'une famille : la liste ORDONNÉE de ses paramètres,
    chacun avec son libellé, son unité, sa nature et ses bornes — servie au
    frontend, qui dessine les champs sans redéclarer la liste (D32).

    Les bornes viennent de `SPECS` et les choix de `TEXT_PARAMS` : une seule
    source, ici, pour le contrôle et pour la saisie."""
    if family not in FAMILIES:
        raise ProtectionError(f"Famille « {family} » inconnue (attendu {', '.join(FAMILIES)}).")
    numbers = {name: (lo, hi, strict) for name, lo, hi, strict in SPECS[family]}
    text = TEXT_PARAMS.get(family)
    out = []
    for name in ORDER[family]:
        label, unit = PARAM_LABELS[name]
        if text and name == text[0]:
            out.append({'name': name, 'label': label, 'unit': unit, 'kind': 'choice',
                        'choices': [{'value': c, 'label': CHOICE_LABELS[c]} for c in text[1]]})
            continue
        lo, hi, strict = numbers[name]
        out.append({'name': name, 'label': label, 'unit': unit, 'kind': 'number',
                    'min': lo, 'max': hi, 'strict_low': strict})
    return out


def fill_defaults(family, params):
    """Saisie complétée des valeurs par défaut de la famille : un paramètre
    absent prend son défaut, un paramètre saisi est gardé tel quel (il sera
    contrôlé par `validate`). Rend un dictionnaire neuf.

    Une clé non admise est gardée elle aussi, pour que `validate` la refuse en
    la nommant plutôt que de la perdre en silence."""
    if family not in FAMILIES:
        raise ProtectionError(f"Famille « {family} » inconnue (attendu {', '.join(FAMILIES)}).")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise ProtectionError(f"{family} : paramètres attendus sous forme d'objet.")
    given = {k: v for k, v in params.items() if v is not None and v != ''}
    return {**DEFAULTS[family], **given}


def summarize(family, params, k=None):
    """Une ligne qui décrit la protection saisie, pour le compte rendu — ce que
    le nom du catalogue disait avant la saisie à la main (D32)."""
    def g(name):
        value = params.get(name)
        return f"{value:g}" if isinstance(value, (int, float)) and not isinstance(value, bool) else value
    if family == 'casquette':
        text = (f"profondeur {g('p')} m, {g('e_haut')} m au-dessus du linteau, "
                f"débords {g('d_g')} / {g('d_d')} m, épaisseur {g('epaisseur')} m")
    elif family == 'joue':
        side = CHOICE_LABELS.get(params.get('cote'), params.get('cote')).lower()
        text = (f"profondeur {g('p')} m, {side}, à {g('e_lat')} m du tableau, "
                f"débords {g('d_h')} / {g('d_b')} m")
    else:
        text = (f"lames {params.get('orientation')} de {g('l')} m, pas {g('pas')} m, "
                f"{g('beta')}°, à {g('d')} m du nu")
    return text + (f", ajourée (k = {k:g})" if k is not None else "")


# Lot 17 (D33) : profondeur saillante d'une protection — ce qui dépasse du nu
# de la façade, et donc ce qui fait la taille de l'ombre portée. Sert à
# conseiller une maille de vitrage (`building_config`), pas à contrôler.
def reach(family, params):
    """Distance au nu de la façade du point le plus saillant, en mètres."""
    if family in ('casquette', 'joue'):
        return float(params['p'])
    return float(params['d']) + float(params['l']) * math.cos(math.radians(float(params['beta'])))


# ── Contrôle ──────────────────────────────────────────────────────────────────

def _number(raw, label, lo, hi, strict_low=False):
    if raw is None or raw == '' or isinstance(raw, bool):
        raise ProtectionError(f"{label} : valeur requise.")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ProtectionError(f"{label} : un nombre est attendu.") from None
    if math.isnan(value) or math.isinf(value):
        raise ProtectionError(f"{label} : un nombre est attendu.")
    if value < 0:
        raise ProtectionError(f"{label} : {value:g} — négatif, refusé (borne basse {lo:g}).")
    if (value <= lo if strict_low else value < lo) or value > hi:
        low = f"strictement plus de {lo:g}" if strict_low else f"au moins {lo:g}"
        raise ProtectionError(f"{label} : {value:g} — attendu {low} et au plus {hi:g}.")
    return value


def validate(family, params, k=None):
    """Paramètres contrôlés et normalisés (flottants, champs textuels
    vérifiés), ou ProtectionError qui cite la valeur et la borne. Contrôle
    aussi la transmittance `k` d'une protection ajourée (None : opaque).

    Rend (params, k)."""
    if family not in FAMILIES:
        raise ProtectionError(f"Famille « {family} » inconnue (attendu {', '.join(FAMILIES)}).")
    if not isinstance(params, dict):
        raise ProtectionError("Paramètres attendus sous forme d'objet.")
    specs = SPECS[family]
    admitted = {name for name, *_rest in specs}
    text = TEXT_PARAMS.get(family)
    if text:
        admitted.add(text[0])
    unknown = sorted(set(params) - admitted)
    if unknown:
        raise ProtectionError(f"{family} : paramètre(s) non admis : {', '.join(unknown)} "
                              f"(admis : {', '.join(sorted(admitted))}).")
    out = {}
    for name, lo, hi, strict in specs:
        out[name] = _number(params.get(name), f"{family}, {name}", lo, hi, strict)
    if text:
        name, choices = text
        value = params.get(name)
        if value not in choices:
            raise ProtectionError(f"{family}, {name} : « {value} » (attendu {' ou '.join(choices)}).")
        out[name] = value
    if family == 'lames':
        # Lames jointives : leur épaisseur projetée dans le sens du pas dépasse
        # l'entraxe — elles se touchent ou se recouvrent (D27 : pas ≥ l·sin β).
        projected = out['l'] * math.sin(math.radians(out['beta']))
        if out['pas'] < projected - 1e-9:
            raise ProtectionError(
                f"lames : pas de {out['pas']:g} m sous l'épaisseur projetée des lames "
                f"({out['l']:g} × sin {out['beta']:g}° = {projected:.3f} m) — lames jointives, refusées."
            )
    if k is not None:
        k = _number(k, "transmittance k (protection ajourée)", K_MIN, K_MAX, strict_low=True)
        if k >= 1.0:
            raise ProtectionError("transmittance k : 1 laisserait tout passer — une protection ajourée "
                                  "a 0 < k < 1.")
    return out, k


# ── Géométrie ─────────────────────────────────────────────────────────────────

def _to_world(plane):
    """(s, t, w) → point du repère de l'étude."""
    o = np.asarray(plane['origin'], dtype=float)
    u = np.asarray(plane['u'], dtype=float)
    n = np.asarray(plane['n'], dtype=float)

    def point(s, t, w):
        p = o + u * s + n * w
        p[2] = o[2] + t
        return [round(float(c), 4) for c in p]
    return point


def _box(s_range, t_range, w_range):
    """Parallélépipède en (s, t, w) : 8 sommets, 12 triangles orientés vers
    l'extérieur (le repère (u, z, n) est direct : l'orientation se règle en
    (s, t, w) et vaut dans l'étude)."""
    corners = [(s, t, w) for s in s_range for t in t_range for w in w_range]
    center = np.mean(corners, axis=0)
    # Faces : indices des coins (s, t, w) ∈ {0,1}³ → i = 4·is + 2·it + iw.
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris = []
    for a, b, c, dd in quads:
        for tri in ((a, b, c), (a, c, dd)):
            pa, pb, pc = (np.asarray(corners[i]) for i in tri)
            normal = np.cross(pb - pa, pc - pa)
            if normal @ ((pa + pb + pc) / 3.0 - center) < 0:
                tri = (tri[0], tri[2], tri[1])
            tris.append(tri)
    return corners, tris


def _plate(corners, reference):
    """Plaque à quatre coins (s, t, w), dans l'ordre du contour : deux
    triangles, face avant tournée du côté de `reference`."""
    tris = [(0, 1, 2), (0, 2, 3)]
    pa, pb, pc = (np.asarray(corners[i]) for i in tris[0])
    if np.cross(pb - pa, pc - pa) @ np.asarray(reference, dtype=float) < 0:
        tris = [(0, 2, 1), (0, 3, 2)]
    return list(corners), tris


def _solids(family, p, window):
    """Liste de (coins (s, t, w), triangles) d'une protection."""
    s0, t0, s1, t1 = window['s0'], window['t0'], window['s1'], window['t1']
    if family == 'casquette':
        bottom = t1 + p['e_haut']
        return [_box((s0 - p['d_g'], s1 + p['d_d']), (bottom, bottom + p['epaisseur']), (0.0, p['p']))]
    if family == 'joue':
        t_range = (t0 - p['d_b'], t1 + p['d_h'])
        out = []
        if p['cote'] in ('gauche', 'les_deux'):
            right = s0 - p['e_lat']
            out.append(_box((right - p['epaisseur'], right), t_range, (0.0, p['p'])))
        if p['cote'] in ('droite', 'les_deux'):
            left = s1 + p['e_lat']
            out.append(_box((left, left + p['epaisseur']), t_range, (0.0, p['p'])))
        return out
    # Lames : bord intérieur à la distance d du nu, inclinées de beta depuis
    # la perpendiculaire à la façade, centres espacés de `pas`, centrés sur la
    # zone couverte (fenêtre et débords).
    beta = math.radians(p['beta'])
    depth = p['l'] * math.cos(beta)          # emprise perpendiculaire à la façade
    rise = p['l'] * math.sin(beta)           # emprise dans le sens du pas
    w_in, w_out = p['d'], p['d'] + depth
    if p['orientation'] == 'horizontales':
        lo, hi = t0 - p['d_b'], t1 + p['d_h']
        span = (s0 - p['d_g'], s1 + p['d_d'])
    else:
        lo, hi = s0 - p['d_g'], s1 + p['d_d']
        span = (t0 - p['d_b'], t1 + p['d_h'])
    count = int(math.floor((hi - lo) / p['pas'] + 1e-9)) + 1
    if count > LAMES_MAX:
        raise ProtectionError(
            f"lames : {count} lames sur cette fenêtre (pas de {p['pas']:g} m sur {hi - lo:.2f} m), "
            f"au plus {LAMES_MAX}. Augmentez le pas."
        )
    first = (lo + hi) / 2.0 - (count - 1) * p['pas'] / 2.0
    out = []
    for j in range(count):
        c = first + j * p['pas']
        if p['orientation'] == 'horizontales':
            # Bord intérieur en haut, bord extérieur en bas (lame qui plonge
            # vers l'extérieur) ; face avant vers le haut et le dehors.
            inner, outer = c + rise / 2.0, c - rise / 2.0
            corners = [(span[0], inner, w_in), (span[1], inner, w_in),
                       (span[1], outer, w_out), (span[0], outer, w_out)]
            out.append(_plate(corners, (0.0, 1.0, 1.0)))
        else:
            inner, outer = c - rise / 2.0, c + rise / 2.0
            corners = [(inner, span[0], w_in), (inner, span[1], w_in),
                       (outer, span[1], w_out), (outer, span[0], w_out)]
            out.append(_plate(corners, (1.0, 0.0, 1.0)))
    return out


def build(protection, window, plane, group):
    """Triangles d'appendice d'une protection pour une fenêtre.

    protection : {'family', 'params', 'paroi_model_id', 'k'?} — params déjà
    contrôlés (`validate`), ou contrôlés ici. window : {s0, t0, s1, t1} dans
    le repère de `plane` (`openings.facade_planes`). group :
    `protection_<suffixe du mur>_<n° de fenêtre>`.

    Rend (vertices, triangles) : sommets propres à la protection (à décaler
    par l'appelant), triangles `boundary = 'appendage'`, `group`,
    `paroi_model_id` ; plus `k` et `obj` pour une protection ajourée. Lève
    ProtectionError."""
    family = protection['family']
    params, k = validate(family, protection['params'], protection.get('k'))
    point = _to_world(plane)
    vertices, triangles = [], []
    for corners, tris in _solids(family, params, window):
        base = len(vertices)
        vertices.extend(point(*c) for c in corners)
        for a, b, c in tris:
            tri = {'v': [base + a, base + b, base + c], 'group': group, 'boundary': 'appendage',
                   'paroi_model_id': protection.get('paroi_model_id'), 'shading_profile_id': None}
            if k is not None:
                tri['k'] = k
                tri['obj'] = group
            triangles.append(tri)
    return vertices, triangles
