"""Baies d'un bâtiment étudié : façades, fenêtres régulières, insertion (lot 3).

Extrait de `facades.py` du dépôt bilan-thermique — les seules fonctions de
géométrie : `facade_planes`, `_group_boundary_ring`, `synthetic_openings`,
`insert_openings`. Rien de la chaîne photo (Panoramax, ONNX, textures), ni
`requests`, ni `bdnb`.

Repère : celui de l'étude (Z-up, mètres, +Y = nord). Une façade est un groupe
de murs `mur_k` hors mitoyens — `mur_ressaut_k` compris, c'est un mur
extérieur au-dessus d'un toit plus bas. Coordonnées de façade (s, t) : s
horizontal, de gauche à droite vu de l'extérieur, t = hauteur au-dessus du
point le plus bas du mur, en mètres.

Écarts avec l'original :

1. **`triangle` n'est plus employé.** Le mur percé est retriangulé par
   `scene_objects._triangulate_polygon` (earcut, sommets alignés remis,
   triangles plats réparés) : même contrat — les sommets rendus sont exactement
   ceux fournis, dans l'ordre, et chacun sert. C'est ce qui garde le contour du
   mur, donc la fermeture de l'enveloppe. Les jonctions en T qu'earcut laisse
   entre des baies alignées sont coupées ensuite (`_split_t_junctions`).
2. **`synthetic_openings` ne recouvre plus ses propres fenêtres.** L'original
   en posait `round(cible / 1,62 m²)` par étage à pas régulier ; au-delà
   d'environ 40 %, le pas devenait plus petit que la fenêtre, et
   `insert_openings` écartait une fenêtre sur deux : 60 % demandés donnaient
   moins que 40 % demandés. Le nombre est désormais plafonné à ce qui tient
   dans la largeur de l'étage, puis la fenêtre s'élargit, puis s'élève, jusqu'à
   approcher la cible. Les fenêtres sont aussi placées dans la partie de
   l'étage où elles tiennent (pignon, ressaut), plus sur toute la largeur.
3. **`insert_openings` rend les baies réellement insérées**, pas leur nombre :
   une baie est rognée au cœur du mur avant insertion, et c'est sa surface
   insérée qui fait le pourcentage obtenu (l'original comptait les baies
   demandées).
4. **Groupe du vitrage** : `vitrage_<suffixe du mur>` (`vitrage_3`,
   `vitrage_ressaut_2`). L'original prenait le second mot du nom du mur, et
   tous les ressauts auraient partagé `vitrage_ressaut`.

**Taux élevés — la trame (façade rideau).** Au-delà de `TRAME_RATIO` (60 %),
les fenêtres ne se posent plus une rangée par étage à dimensions fixes : une
**trame** est calculée (`trame_plan`, `trame_openings`) pour que la surface
vitrée soit **exactement** celle demandée, par un motif répété — une baie de
largeur L et de hauteur h, un trumeau `dl` entre deux baies d'une rangée, un
bandeau `dh` entre deux rangées. C'est le seul chemin qui honore un taux de 60
à 100 % : le chemin historique sature vers 56 %, parce que sa fenêtre type ne
dépasse pas 1,9 m dans un étage de 2,8 m. Le taux reste borné par la géométrie
(`ratio_max` : il faut un cadre opaque, sans quoi le mur ne se triangule plus
et l'enveloppe ne se referme pas) ; au-delà, la trame le dit (`saturated`)
plutôt que de rendre moins que demandé en silence.

Lot 14 (D29) : une façade peut recevoir une **disposition explicite** —
rangées de fenêtres posées par l'utilisateur (`normalize_layout`,
`explicit_openings`). Elle est refusée, jamais rognée : chaque fenêtre fautive
est nommée (« rangée 2, fenêtre 3 ») avec sa raison, et `insert_openings`
reçoit `strict=True`, qui refuse au lieu de rogner. Le rognage silencieux
reste réservé aux baies synthétiques.

Module pur (aucun appel réseau, aucun modèle Django).
"""

import math

import numpy as np
import shapely.geometry as sg
import shapely.ops

from .scene_objects import ROOF_SECTORS, SceneError, _triangulate_polygon

# Fenêtre type du module d'origine, et hauteur d'étage.
STOREY_M = 2.8
WINDOW_W_M = 1.2
WINDOW_H_M = 1.35
# Centre de la fenêtre au-dessus du plancher de l'étage (allège ≈ 0,8 m).
WINDOW_CENTER_M = 1.5
# Hauteur maximale d'une baie élargie : 0,55 m d'allège, 0,35 m sous le
# plancher suivant.
WINDOW_MAX_H_M = 1.9
# Marge entre une baie et le bord du mur (cœur du mur, comme l'original).
EDGE_MARGIN_M = 0.3
# Écart minimal entre deux baies ; `insert_openings` refuse en dessous de 0,16 m.
WINDOW_GAP_M = 0.2

MIN_FACADE_AREA_M2 = 2.0

# Disposition explicite (lot 14) : bornes de saisie. Une fenêtre de moins de
# 30 cm n'en est pas une ; au-delà de 10 × 5 m, c'est un mur-rideau, qui se
# décrit mieux par plusieurs fenêtres. Les plafonds de rangées et de fenêtres
# gardent le maillage et le message de refus lisibles.
LAYOUT_MAX_ROWS = 20
LAYOUT_MAX_WINDOWS = 200
WINDOW_DIM_MIN_M = 0.3
WINDOW_W_MAX_M = 10.0
WINDOW_H_MAX_M = 5.0
LAYOUT_COORD_MAX_M = 500.0
LAYOUT_PLACEMENTS = ('reparti', 'explicite')
# Marge du cœur du mur retenue par `insert_openings` (avant rognage).
INSERT_CORE_MARGIN_M = 0.12

# ── Trame de façade rideau ─────────────────────────────────────────────────────
# Au-delà de ce taux, `synthetic_openings` bascule sur la trame : le chemin
# historique ne peut pas aller plus haut (1,9 m de baie dans 2,8 m d'étage,
# soit ~56 % obtenus pour 60 % demandés). En dessous, rien ne change — une
# étude enregistrée garde exactement sa géométrie.
TRAME_RATIO = 0.60
# Cadre opaque laissé au bord du mur par une trame. Plus mince que
# EDGE_MARGIN_M (0,3 m), parce qu'un taux élevé n'est atteignable qu'à ce
# prix ; mais jamais sous INSERT_CORE_MARGIN_M (0,12 m), le cœur que
# `insert_openings` conserve — en dessous les baies seraient rognées et le
# taux obtenu ne serait plus celui calculé. Et jamais nul : un mur
# entièrement vitré n'a plus de contour opaque, ne se triangule plus, et
# l'enveloppe ne se referme pas.
TRAME_EDGE_M = 0.15
# Retrait de sûreté du rectangle de référence : `core.contains(baie)` doit
# rester vrai malgré l'erreur de `buffer()` et l'arrondi au millimètre des
# coordonnées rendues.
TRAME_SAFETY_M = 0.005
# Largeur de cellule visée — un mur-rideau porte un meneau tous ~1,35 m.
# C'est une PRÉFÉRENCE : un taux élevé impose moins de baies, donc plus
# larges, et c'est `trame_plan` qui tranche.
TRAME_CELL_W_M = 1.5
# Épaisseur minimale d'un trumeau et d'un bandeau. `insert_openings` écarte
# une baie à moins de 0,08 m d'une autre ; 0,20 m garde de la marge et reste
# constructible.
TRAME_BAND_MIN_M = WINDOW_GAP_M
# Côté minimal d'une baie de trame. Au-dessous de 0,5 m la baie fait moins de
# 0,25 m², et `insert_openings` écarte ce qui tombe sous 0,2 m² : la trame
# serait calculée puis perdue à l'insertion.
TRAME_WIN_MIN_M = 0.5


class OpeningsError(ValueError):
    """Refus lisible. `problems` porte la liste des fautes, une par fenêtre
    (lot 14), pour qu'un appelant puisse les présenter séparément."""

    def __init__(self, message, problems=None):
        super().__init__(message)
        self.problems = list(problems or [])


def wall_suffix(group):
    """`mur_12` → `12`, `mur_ressaut_2` → `ressaut_2`."""
    return group[len('mur_'):] if group.startswith('mur_') else group


def is_facade_group(group):
    """Mur exposé à l'air extérieur, susceptible de porter des baies."""
    return bool(group) and group.startswith('mur_') and not group.endswith('_mitoyen')


# ── Géométrie des façades ──────────────────────────────────────────────────────

def facade_planes(vertices, triangles, min_area=MIN_FACADE_AREA_M2):
    """Une entrée par groupe de murs exposé (`mur_k`, hors mitoyens) : plan,
    repère (s, t) et contour dans ce repère (repris tel quel).

    u = direction horizontale « vers la droite » vu de l'extérieur, soit
    (−n_y, n_x, 0) pour une normale sortante n ; v = +Z.

    Un mur de pignon relevé par le LiDAR porte plusieurs bandes côte à côte
    (sommets de contour insérés tous les 50 cm, `observed_env.roof_surface`),
    toutes sur la même arête d'emprise : la normale pondérée par l'aire et
    l'union des triangles en (s, t) en font une seule façade, pointe comprise."""
    V = np.asarray(vertices, dtype=float)
    groups = {}
    for idx, tri in enumerate(triangles):
        g = tri.get('group') or ''
        if is_facade_group(g):
            groups.setdefault(g, []).append(idx)
    planes = {}
    for g, idxs in groups.items():
        area_n = np.zeros(3)
        for i in idxs:
            a, b, c = V[triangles[i]['v']]
            area_n += 0.5 * np.cross(b - a, c - a)
        area = float(np.linalg.norm(area_n))
        if area < min_area:
            continue
        n = area_n / area
        n[2] = 0.0
        if np.linalg.norm(n) < 0.5:
            continue
        n /= np.linalg.norm(n)
        u = np.array([-n[1], n[0], 0.0])
        pts = V[sorted({j for i in idxs for j in triangles[i]['v']})]
        s = pts @ u
        s0, s1 = float(s.min()), float(s.max())
        t0, t1 = float(pts[:, 2].min()), float(pts[:, 2].max())
        # point de référence : projection du coin bas-gauche sur le plan
        d = float(pts[0] @ n)
        origin = u * s0 + n * d
        origin[2] = t0
        polys = []
        for i in idxs:
            P = V[triangles[i]['v']]
            ring = [(float((p - origin) @ u), float(p[2] - t0)) for p in P]
            poly = sg.Polygon(ring)
            if poly.is_valid and poly.area > 1e-6:
                polys.append(poly)
        outline = shapely.ops.unary_union(polys) if polys else None
        planes[g] = {
            'group': g, 'origin': origin.tolist(), 'u': u.tolist(), 'n': n.tolist(),
            'width': s1 - s0, 'height': t1 - t0, 'area': area,
            'outline': outline,
        }
    return planes


def facade_azimuth(plane):
    """Azimut de la normale sortante, en degrés depuis le nord, sens horaire —
    même convention que `geometry.compute_triangle_geometry`."""
    n = plane['n']
    return math.degrees(math.atan2(n[0], n[1])) % 360.0


def facade_orientation(azimuth_deg):
    return ROOF_SECTORS[int(((azimuth_deg + 22.5) % 360.0) // 45.0)]


def outline_rings(geom, digits=2):
    """Anneaux (s, t) d'un contour de façade — extérieurs et trous — pour
    l'élévation de la page Bâtiment (lot 14). [] pour une géométrie vide."""
    if geom is None or geom.is_empty:
        return []
    rings = []
    for poly in getattr(geom, 'geoms', [geom]):
        if poly.geom_type != 'Polygon':
            continue
        for ring in [poly.exterior, *poly.interiors]:
            rings.append([[round(x, digits), round(y, digits)] for x, y in ring.coords])
    return rings


# ── Fenêtres régulières ────────────────────────────────────────────────────────

def _line_intervals(geom, t):
    """Intervalles en s de la droite horizontale t à l'intérieur de `geom`."""
    xmin, _ymin, xmax, _ymax = geom.bounds
    cut = sg.LineString([(xmin - 1.0, t), (xmax + 1.0, t)]).intersection(geom)
    out = []
    for part in getattr(cut, 'geoms', [cut]):
        if part.geom_type == 'LineString' and part.length > 0:
            xs = [c[0] for c in part.coords]
            out.append((min(xs), max(xs)))
    return out


def _band_interval(core, t_lo, t_hi):
    """Plus long intervalle [a, b] où le bas ET le haut d'une baie (t_lo, t_hi)
    sont dans le cœur du mur — approximation exacte pour un mur rectangulaire,
    un pignon ou un mur à ressaut. `core.contains` reste l'arbitre final."""
    best = None
    for a0, b0 in _line_intervals(core, t_lo):
        for a1, b1 in _line_intervals(core, t_hi):
            a, b = max(a0, a1), min(b0, b1)
            if b > a and (best is None or b - a > best[1] - best[0]):
                best = (a, b)
    return best


def _fit_count(length, width, gap=WINDOW_GAP_M):
    """Nombre de baies de largeur `width` qui tiennent sur `length`, avec un
    écart d'au moins `gap` entre elles et aux deux bouts."""
    return max(0, int(math.floor((length - gap) / (width + gap) + 1e-9)))


def _area_above(outline, t_min):
    """Surface du mur au-dessus de la cote d'enterrement (lot 11, D22) : la
    surface de référence du taux de vitrage. `t_min` nul : tout le mur."""
    if t_min <= 0:
        return outline.area
    minx, _miny, maxx, maxy = outline.bounds
    above = outline.intersection(sg.box(minx - 1.0, t_min, maxx + 1.0, maxy + 1.0))
    return above.area


def synthetic_openings(plane, ratio, storey_m=STOREY_M, win_w=WINDOW_W_M, win_h=WINDOW_H_M,
                       t_min=0.0):
    """Fenêtres régulières visant `ratio` (surface des baies / surface du mur).

    **Au-delà de `TRAME_RATIO`, c'est une trame** (`trame_plan`) : la fenêtre
    type et la rangée par étage ne peuvent pas porter un taux élevé. Le repli
    sur le chemin historique n'a lieu que si la trame ne se construit pas
    (mur minuscule, baies sous `TRAME_WIN_MIN_M`) — jamais zéro baie là où
    l'historique en posait. `win_w` et `win_h` ne concernent donc que le
    chemin historique.

    Une rangée par étage, centrée à 1,5 m au-dessus du plancher de l'étage. Le
    nombre de fenêtres de 1,2 × 1,35 m qui approche la cible est réparti sur les
    étages, du bas vers le haut. Un étage qui ne peut pas en loger autant en
    pose le plus qu'il peut, puis les élargit, puis les élève (jusqu'à 1,9 m),
    pour approcher sa part de la cible — sans jamais les faire se recouvrir.

    Ce qui ne tient pas est perdu, et c'est voulu : le pourcentage obtenu,
    mesuré sur les baies insérées, le dit. Les fenêtres sont discrètes : il
    diffère toujours un peu du pourcentage demandé.

    `t_min` (lot 11, D22 — cote d'enterrement) : aucune baie dont le bas
    passerait sous cette cote ; la cible `ratio` se cherche sur la surface du
    mur AU-DESSUS de la cote (la grille des étages, elle, reste ancrée au
    pied du mur : les planchers ne suivent pas le terrain). À 0, le
    comportement est exactement l'historique."""
    outline = plane['outline']
    if outline is None or ratio <= 0:
        return []
    if ratio > TRAME_RATIO + 1e-9:
        plan = trame_plan(plane, ratio, storey_m=storey_m, t_min=t_min)
        if plan is not None:
            return trame_openings(plane, plan)
    core = outline.buffer(-EDGE_MARGIN_M)
    if core.is_empty:
        return []
    area_ref = _area_above(outline, t_min)
    if area_ref <= 0:
        return []
    target = ratio * area_ref
    n_total = int(round(target / (win_w * win_h)))
    if n_total <= 0:
        return []
    n_storeys = max(1, int(plane['height'] // storey_m))
    allowed = [k for k in range(n_storeys)
               if k * storey_m + WINDOW_CENTER_M - win_h / 2.0 >= t_min - 1e-9]
    if not allowed:
        return []
    base, extra = divmod(n_total, len(allowed))

    out = []
    for rank, k in enumerate(allowed):
        wanted = base + (1 if rank < extra else 0)
        if wanted == 0:
            continue
        t_mid = k * storey_m + WINDOW_CENTER_M
        band = _band_interval(core, t_mid - win_h / 2, t_mid + win_h / 2)
        if band is None:
            continue
        length = band[1] - band[0]
        n_fit = _fit_count(length, win_w)
        if n_fit == 0:
            continue
        n = min(wanted, n_fit)
        w, h = win_w, win_h
        if wanted > n_fit:
            # Plus de fenêtres que de place : on garde ce qui tient, plus
            # larges, puis plus hautes, pour la même part de la cible.
            area_k = wanted * win_w * win_h
            w = min((length - (n + 1) * WINDOW_GAP_M) / n, area_k / (n * win_h))
            w = max(w, win_w)
            if n * w * h < area_k:
                h_up = min(WINDOW_MAX_H_M, area_k / (n * w))
                # Lot 11 : le rehaussement ne doit pas replonger sous la cote.
                if t_min > 0:
                    h_up = min(h_up, 2.0 * (t_mid - t_min))
                if h_up > h:
                    band_up = _band_interval(core, t_mid - h_up / 2, t_mid + h_up / 2)
                    if band_up is not None and band_up[1] - band_up[0] >= n * w + (n + 1) * WINDOW_GAP_M - 1e-9:
                        h, band, length = h_up, band_up, band_up[1] - band_up[0]
        space = (length - n * w) / (n + 1)
        for j in range(n):
            s0 = band[0] + space + j * (w + space)
            rect = sg.box(s0, t_mid - h / 2, s0 + w, t_mid + h / 2)
            if core.contains(rect):
                out.append({'label': 'window', 'score': None,
                            's0': round(s0, 3), 't0': round(t_mid - h / 2, 3),
                            's1': round(s0 + w, 3), 't1': round(t_mid + h / 2, 3),
                            'synthetic': True})
    return out


# ── Trame de façade rideau ─────────────────────────────────────────────────────

def trame_plan(plane, ratio, storey_m=STOREY_M, t_min=0.0):
    """Trame visant **exactement** `ratio` sur un mur, ou None.

    Le motif est celui d'un mur-rideau : une baie de `window_w_m` ×
    `window_h_m`, répétée `cols` fois par rangée et sur `rows` rangées, avec
    un trumeau de `band_w_m` entre deux baies d'une rangée et un bandeau de
    `band_h_m` entre deux rangées. Le bloc est posé dans le **rectangle de
    référence** — la boîte du cœur du mur (`TRAME_EDGE_M` de cadre opaque),
    au-dessus de la cote d'enterrement.

    **Pourquoi c'est exact.** Sur un mur rectangulaire, les baies remplissent
    le rectangle de référence : la surface vitrée vaut `fh · fv · W · H`, où
    `fh` et `fv` sont les parts de la largeur et de la hauteur réellement
    vitrées. Il suffit donc de choisir `fh · fv = ratio / ratio_max`, et
    l'épaisseur des trumeaux et des bandeaux s'en déduit — c'est le calcul
    inverse de « combien de fenêtres tiennent ? ». Sur un mur qui n'est pas
    rectangulaire (pignon, ressaut, cour), les baies hors du cœur du mur sont
    écartées par `trame_openings` et le taux obtenu est inférieur au demandé :
    il est mesuré et rapporté, jamais supposé.

    **Les trois choses qui bornent le taux**, et qui font `ratio_max` :
    le cadre opaque (`TRAME_EDGE_M`), sans lequel le mur ne se triangule plus ;
    l'épaisseur minimale d'un trumeau ou d'un bandeau (`TRAME_BAND_MIN_M`),
    qui est aussi ce qui empêche `insert_openings` d'écarter deux baies trop
    proches ; le côté minimal d'une baie (`TRAME_WIN_MIN_M`). Quand le taux
    demandé dépasse `ratio_max`, la trame est calculée **à son maximum** et
    `saturated` le dit : 100 % demandés sur un mur de 20 × 8,5 m donnent
    ~95 %, et c'est la bonne réponse — pas un refus, pas un silence.

    Le nombre de rangées part des étages (une rangée par niveau de
    `storey_m`, comme les baies historiques) et le nombre de baies par rangée
    de `TRAME_CELL_W_M` ; **l'un ou l'autre diminue** tant que les bandes
    imposées par la grille empêchent d'atteindre le taux — on retire une baie
    là où elle coûte le plus de mur opaque. À la limite il reste une baie par
    rangée, c'est-à-dire un bandeau filant par étage, puis une seule baie :
    un mur de verre.
    """
    outline = plane['outline']
    if outline is None or ratio <= 0:
        return None
    core = outline.buffer(-TRAME_EDGE_M)
    if core.is_empty:
        return None
    area_ref = _area_above(outline, t_min)
    if area_ref <= 0:
        return None
    s_lo, t_lo, s_hi, t_hi = core.bounds
    s_lo, s_hi = s_lo + TRAME_SAFETY_M, s_hi - TRAME_SAFETY_M
    t_lo, t_hi = max(t_lo + TRAME_SAFETY_M, t_min), t_hi - TRAME_SAFETY_M
    width, height = s_hi - s_lo, t_hi - t_lo
    if width < TRAME_WIN_MIN_M or height < TRAME_WIN_MIN_M:
        return None
    # Deux plafonds, et il faut les deux. `rect_ratio` est ce que la trame
    # remplit — la boîte du cœur du mur — et c'est lui qui fixe `rho`.
    # `ratio_max` est le plafond HONNÊTE, qui tient compte de la forme : sur un
    # pignon, la boîte est plus grande que le mur et `rect_ratio` dépasse 1,
    # ce qui n'a aucun sens à l'écran et ferait croire à un taux atteignable.
    rect_ratio = width * height / area_ref
    if rect_ratio <= 0:
        return None
    ratio_max = min(rect_ratio, core.area / area_ref, 1.0)
    rho = min(ratio, rect_ratio) / rect_ratio

    usable_h = max(plane['height'] - t_min, 0.0)
    n_r = max(1, int(usable_h // storey_m))
    n_c = max(1, round(width / TRAME_CELL_W_M))
    while True:
        # Part maximale vitrable dans chaque direction, une fois les bandes
        # minimales de la grille retirées.
        fh_cap = 1.0 - (n_c - 1) * TRAME_BAND_MIN_M / width
        fv_cap = 1.0 - (n_r - 1) * TRAME_BAND_MIN_M / height
        if min(fh_cap, fv_cap) > 0.0 and rho <= fh_cap * fv_cap + 1e-12:
            # Parts égales dans les deux directions quand c'est possible : les
            # baies gardent alors les proportions de leur cellule. Sinon la
            # direction saturée prend son maximum et l'autre compense.
            share = math.sqrt(rho)
            fh = min(share, fh_cap)
            fv = rho / fh
            if fv > fv_cap:
                fv, fh = fv_cap, rho / fv_cap
            win_w, win_h = width * fh / n_c, height * fv / n_r
            if win_w >= TRAME_WIN_MIN_M and win_h >= TRAME_WIN_MIN_M:
                break
        if n_c <= 1 and n_r <= 1:
            return None
        if n_c > 1 and (n_r <= 1 or (n_c - 1) / width >= (n_r - 1) / height):
            n_c -= 1
        else:
            n_r -= 1

    return {
        'rows': n_r,
        'cols': n_c,
        'window_w_m': win_w,
        'window_h_m': win_h,
        'band_w_m': width * (1.0 - fh) / (n_c - 1) if n_c > 1 else 0.0,
        'band_h_m': height * (1.0 - fv) / (n_r - 1) if n_r > 1 else 0.0,
        'requested_ratio': ratio,
        'ratio_max': ratio_max,
        'saturated': ratio > ratio_max + 1e-9,
        'edge_m': TRAME_EDGE_M,
        # Rectangle de référence, pour `trame_openings` seul.
        's_lo': s_lo,
        't_lo': t_lo,
        'width_m': width,
        'height_m': height,
    }


def trame_openings(plane, plan):
    """Baies d'une trame (`trame_plan`) : `rows` × `cols` baies identiques,
    bloc centré dans le rectangle de référence.

    Une baie qui ne tient pas dans le cœur du mur est écartée — la pointe d'un
    pignon, un ressaut, le retour d'une cour. C'est le même parti que les
    baies historiques : ce qui ne tient pas est perdu, et le taux obtenu,
    mesuré sur les baies insérées, le dit."""
    outline = plane['outline'] if plane else None
    if outline is None or plan is None:
        return []
    core = outline.buffer(-plan['edge_m'])
    if core.is_empty:
        return []
    n_c, n_r = plan['cols'], plan['rows']
    w, h = plan['window_w_m'], plan['window_h_m']
    dw, dh = plan['band_w_m'], plan['band_h_m']
    s_start = plan['s_lo'] + (plan['width_m'] - (n_c * w + (n_c - 1) * dw)) / 2.0
    t_start = plan['t_lo'] + (plan['height_m'] - (n_r * h + (n_r - 1) * dh)) / 2.0
    out = []
    for i in range(n_r):
        t0 = t_start + i * (h + dh)
        for j in range(n_c):
            s0 = s_start + j * (w + dw)
            if core.contains(sg.box(s0, t0, s0 + w, t0 + h)):
                out.append({'label': 'window', 'score': None,
                            's0': round(s0, 3), 't0': round(t0, 3),
                            's1': round(s0 + w, 3), 't1': round(t0 + h, 3),
                            'synthetic': True})
    return out


def trame_report(plan):
    """Ce que la page affiche d'une trame : arrondi, sans le rectangle de
    référence. None quand la façade n'en porte pas."""
    if plan is None:
        return None
    return {
        'rows': plan['rows'],
        'cols': plan['cols'],
        'windows': plan['rows'] * plan['cols'],
        'window_w_m': round(plan['window_w_m'], 2),
        'window_h_m': round(plan['window_h_m'], 2),
        'band_w_m': round(plan['band_w_m'], 2),
        'band_h_m': round(plan['band_h_m'], 2),
        'edge_m': round(plan['edge_m'], 2),
        'ratio_max_pct': round(100.0 * plan['ratio_max'], 1),
        'saturated': bool(plan['saturated']),
    }


# ── Disposition explicite (lot 14, D29) ────────────────────────────────────────

def _layout_number(raw, label, lo, hi):
    if raw is None or raw == '' or isinstance(raw, bool):
        raise OpeningsError(f"{label} : un nombre est attendu.")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise OpeningsError(f"{label} : un nombre est attendu.") from None
    if math.isnan(value) or math.isinf(value) or not (lo <= value <= hi):
        raise OpeningsError(f"{label} : doit être compris entre {lo:g} et {hi:g} m.")
    return value


def _layout_list(raw, label, lo, hi):
    if not isinstance(raw, (list, tuple)) or not raw:
        raise OpeningsError(f"{label} : liste de nombres attendue (au moins un).")
    return [_layout_number(x, f"{label} n° {k}", lo, hi) for k, x in enumerate(raw, 1)]


def normalize_layout(raw):
    """Contrôle une disposition explicite et la rend sous forme normale.

        {'rows': [{'sill_m', 'height_m', 'placement': 'reparti', 'width_m', 'count'}
                  | {'sill_m', 'height_m', 'placement': 'explicite',
                     's0_m': [..], 'width_m': nombre | [.. une par fenêtre]}]}

    Repère de la façade (`facade_planes`) : `s` depuis le bord gauche vu de
    l'extérieur, `t` depuis le pied du mur. `sill_m` est la hauteur de
    l'allège (bas de la fenêtre). Seule la FORME est contrôlée ici ; ce qui
    dépend du mur (cœur, pignon, enterrement, voisines) l'est par
    `explicit_openings`. Lève OpeningsError, message lisible."""
    if not isinstance(raw, dict):
        raise OpeningsError("Disposition : objet {rows: [...]} attendu.")
    unknown = sorted(set(raw) - {'rows'})
    if unknown:
        raise OpeningsError(f"Disposition : champ(s) non admis : {', '.join(unknown)} (admis : rows).")
    rows = raw.get('rows')
    if not isinstance(rows, (list, tuple)) or not rows:
        raise OpeningsError("Disposition : au moins une rangée de fenêtres est attendue.")
    if len(rows) > LAYOUT_MAX_ROWS:
        raise OpeningsError(f"Disposition : {len(rows)} rangées, au plus {LAYOUT_MAX_ROWS}.")
    out, total = [], 0
    for i, row in enumerate(rows, 1):
        where = f"Rangée {i}"
        if not isinstance(row, dict):
            raise OpeningsError(f"{where} : objet attendu.")
        placement = row.get('placement')
        if placement not in LAYOUT_PLACEMENTS:
            raise OpeningsError(f"{where} : placement « {placement} » inconnu "
                                f"(attendu {' ou '.join(LAYOUT_PLACEMENTS)}).")
        admitted = {'sill_m', 'height_m', 'width_m', 'placement'} | (
            {'count'} if placement == 'reparti' else {'s0_m'})
        unknown = sorted(set(row) - admitted)
        if unknown:
            raise OpeningsError(f"{where} : champ(s) non admis en placement « {placement} » : "
                                f"{', '.join(unknown)} (admis : {', '.join(sorted(admitted))}).")
        norm = {
            'placement': placement,
            'sill_m': _layout_number(row.get('sill_m'), f"{where}, allège", 0.0, LAYOUT_COORD_MAX_M),
            'height_m': _layout_number(row.get('height_m'), f"{where}, hauteur",
                                       WINDOW_DIM_MIN_M, WINDOW_H_MAX_M),
        }
        if placement == 'reparti':
            norm['width_m'] = _layout_number(row.get('width_m'), f"{where}, largeur",
                                             WINDOW_DIM_MIN_M, WINDOW_W_MAX_M)
            count = row.get('count')
            if isinstance(count, bool) or not isinstance(count, (int, float)) or not math.isfinite(count) \
                    or count != int(count) or not (1 <= count <= LAYOUT_MAX_WINDOWS):
                raise OpeningsError(f"{where} : nombre de fenêtres entier attendu, de 1 à {LAYOUT_MAX_WINDOWS}.")
            norm['count'] = int(count)
            total += norm['count']
        else:
            s0s = _layout_list(row.get('s0_m'), f"{where}, bord gauche", 0.0, LAYOUT_COORD_MAX_M)
            width = row.get('width_m')
            if isinstance(width, (list, tuple)):
                widths = _layout_list(width, f"{where}, largeur", WINDOW_DIM_MIN_M, WINDOW_W_MAX_M)
                if len(widths) != len(s0s):
                    raise OpeningsError(
                        f"{where} : {len(widths)} largeur(s) pour {len(s0s)} fenêtre(s) — une largeur "
                        "commune, ou une par fenêtre."
                    )
                norm['width_m'] = widths
            else:
                norm['width_m'] = _layout_number(width, f"{where}, largeur", WINDOW_DIM_MIN_M, WINDOW_W_MAX_M)
            norm['s0_m'] = s0s
            total += len(s0s)
        out.append(norm)
    if total > LAYOUT_MAX_WINDOWS:
        raise OpeningsError(f"Disposition : {total} fenêtres sur la façade, au plus {LAYOUT_MAX_WINDOWS}.")
    return {'rows': out}


def window_name(row, index):
    return f"rangée {row}, fenêtre {index}"


def explicit_openings(plane, layout, t_min=0.0):
    """Fenêtres d'une disposition explicite (déjà passée par
    `normalize_layout`), dans le repère (s, t) de `plane`.

    `reparti` : `count` fenêtres de `width_m`, réparties à intervalles égaux
    sur la plus longue bande du cœur du mur à cette hauteur (`_band_interval`,
    comme les baies synthétiques) — centrées par construction. `explicite` :
    une fenêtre par bord gauche `s0_m`, de largeur commune ou propre.

    D29 : rien n'est rogné ni écarté. Une fenêtre hors du cœur du mur (marge
    de `EDGE_MARGIN_M`, pignon compris), sous la cote d'enterrement `t_min`,
    ou à moins de `WINDOW_GAP_M` d'une autre (toutes rangées confondues) fait
    lever une OpeningsError qui les nomme TOUTES, une ligne par faute.

    Rend [{label, score, s0, t0, s1, t1, synthetic: False, name}]."""
    outline = plane.get('outline')
    if outline is None or outline.is_empty:
        raise OpeningsError("Mur sans contour exploitable : aucune fenêtre ne peut y être posée.")
    core = outline.buffer(-EDGE_MARGIN_M)
    problems = []
    windows = []
    for i, row in enumerate(layout['rows'], 1):
        t0 = row['sill_m']
        t1 = t0 + row['height_m']
        if row['placement'] == 'reparti':
            n, w = row['count'], row['width_m']
            band = None if core.is_empty else _band_interval(core, t0, t1)
            if band is None:
                problems.append(f"rangée {i} : le cœur du mur n'a aucune largeur libre entre "
                                f"{t0:.2f} et {t1:.2f} m de hauteur.")
                continue
            length = band[1] - band[0]
            space = (length - n * w) / (n + 1)
            if space < WINDOW_GAP_M - 1e-9:
                problems.append(
                    f"rangée {i} : {n} fenêtre(s) de {w:g} m ne tiennent pas sur les {length:.2f} m "
                    f"libres à cette hauteur (au plus {_fit_count(length, w)}, écart de "
                    f"{WINDOW_GAP_M:g} m compris)."
                )
                continue
            spans = [(band[0] + space + j * (w + space), w) for j in range(n)]
        else:
            widths = row['width_m'] if isinstance(row['width_m'], list) else [row['width_m']] * len(row['s0_m'])
            spans = list(zip(row['s0_m'], widths))
        for j, (s0, w) in enumerate(spans, 1):
            windows.append({'label': 'window', 'score': None,
                            's0': round(s0, 3), 't0': round(t0, 3),
                            's1': round(s0 + w, 3), 't1': round(t1, 3),
                            'synthetic': False, 'name': window_name(i, j)})

    rects = [sg.box(o['s0'], o['t0'], o['s1'], o['t1']) for o in windows]
    for k, (o, rect) in enumerate(zip(windows, rects)):
        reasons = []
        if t_min > 0 and o['t0'] < t_min - 1e-9:
            reasons.append(f"sous la cote d'enterrement (allège à {o['t0']:.2f} m, cote à {t_min:.2f} m)")
        if not outline.contains(rect):
            reasons.append("déborde du mur (pignon et ressaut compris)")
        elif not core.contains(rect):
            reasons.append(f"à moins de {EDGE_MARGIN_M:g} m du bord du mur (hors du cœur)")
        for other, rect_b in zip(windows[:k], rects[:k]):
            if rect.intersection(rect_b).area > 1e-9:
                reasons.append(f"chevauche {other['name']}")
            elif rect.distance(rect_b) < WINDOW_GAP_M - 1e-9:
                reasons.append(f"à moins de {WINDOW_GAP_M:g} m de {other['name']}")
        if reasons:
            problems.append(f"{o['name']} : {' ; '.join(reasons)}.")
    if problems:
        raise OpeningsError("\n".join(problems), problems)
    return windows


# ── Insertion dans le maillage ─────────────────────────────────────────────────

T_JUNCTION_TOL_M = 1e-7


def _split_t_junctions(pts, tris):
    """Coupe chaque arête qui passe par un sommet sans s'y arrêter.

    earcut relie chaque trou au contour par un pont tiré vers la gauche. Des
    baies d'une même rangée ont leurs bords bas alignés : le pont entre deux
    baies voisines court dans le prolongement de ces bords, et earcut retire
    alors l'un des deux exemplaires du coin, devenu aligné avec ses voisins.
    Le coin reste employé d'un côté, mais une arête le traverse de l'autre —
    jonction en T, que `_restore_dropped_vertices` ne voit pas (il ne traite
    que les sommets que plus aucun triangle n'emploie). Constaté sur le devbox
    le 2026-10-06 : toute enveloppe vitrée était refusée comme non close.

    Un triangle (a, b, c) dont l'arête (a, b) porte p devient (a, p, c) et
    (p, b, c) : orientation conservée, aucun sommet ajouté. Un seul passage
    suffit : les arêtes créées sont des morceaux d'arêtes déjà examinées, ou
    vont de p au sommet opposé, à l'intérieur d'un triangle où aucun sommet
    ne se trouve."""
    pts = np.asarray(pts, dtype=float)
    tris = [list(map(int, t)) for t in tris]
    for p in range(len(pts)):
        T = np.asarray(tris, dtype=np.int64)
        hits = []
        for k in range(3):
            a, b = T[:, k], T[:, (k + 1) % 3]
            A, AB = pts[a], pts[b] - pts[a]
            AP = pts[p] - A
            length2 = (AB ** 2).sum(axis=1)
            safe = np.where(length2 > 0, length2, 1.0)
            t = (AP * AB).sum(axis=1) / safe
            dist = np.abs(AP[:, 0] * AB[:, 1] - AP[:, 1] * AB[:, 0]) / np.sqrt(safe)
            on_edge = ((length2 > 0) & (t > 1e-9) & (t < 1.0 - 1e-9) & (dist < T_JUNCTION_TOL_M)
                       & (a != p) & (b != p))
            hits.extend((int(ti), k) for ti in np.nonzero(on_edge)[0])
        for ti, k in hits:
            tri = tris[ti]
            a, b, c = tri[k], tri[(k + 1) % 3], tri[(k + 2) % 3]
            tris[ti] = [a, p, c]
            tris.append([p, b, c])
    return np.asarray(tris, dtype=np.int64)


def _triangulate_wall(rings):
    """Mur percé : `scene_objects._triangulate_polygon`, puis jonctions en T
    coupées. Mêmes sommets, dans le même ordre."""
    verts2d, tris = _triangulate_polygon(rings)
    return verts2d, _split_t_junctions(verts2d, tris)

def _group_boundary_ring(vertices, triangles, idxs):
    """Contour (indices de sommets, dans l'ordre) d'un groupe de triangles
    coplanaires : arêtes n'appartenant qu'à un seul triangle du groupe, chaînées
    dans le sens des triangles. Conserver EXACTEMENT ces sommets garantit que
    le mur retriangulé reste raccordé au toit, au sol et aux murs voisins
    (repris tel quel)."""
    count = {}
    for i in idxs:
        a, b, c = triangles[i]['v']
        for e in ((a, b), (b, c), (c, a)):
            key = (min(e), max(e))
            count[key] = count.get(key, 0) + 1
    nxt = {}
    for i in idxs:
        a, b, c = triangles[i]['v']
        for u_, v_ in ((a, b), (b, c), (c, a)):
            if count[(min(u_, v_), max(u_, v_))] == 1:
                nxt[u_] = v_
    if not nxt:
        return None
    rings = []
    seen = set()
    for start in nxt:
        if start in seen:
            continue
        ring = [start]
        seen.add(start)
        cur = nxt[start]
        while cur != start:
            if cur in seen or cur not in nxt:
                return None
            ring.append(cur)
            seen.add(cur)
            cur = nxt[cur]
        rings.append(ring)
    if len(rings) != 1:
        return None      # mur percé ou en plusieurs morceaux : non traité
    return rings[0]


def insert_openings(vertices, triangles, group, plane, openings, glazing_model_id, door_model_id=None,
                    strict=False):
    """Retriangule le mur `group` avec ses baies : chaque vitrage devient un
    trou rectangulaire dans le mur, rempli par deux triangles du groupe
    `vitrage_<suffixe>` (modèle de vitrage) ; une porte, par ceux du groupe
    `porte_<suffixe>` (modèle du mur, ou door_model_id). Le contour du mur est
    conservé sommet pour sommet (voir _group_boundary_ring) : le volume reste
    fermé.

    Retourne (vertices, triangles, inserted, reason) : `inserted` est la liste
    des baies réellement insérées, rognées au cœur du mur — {label, s0, t0,
    s1, t1} ; `reason` vaut None, ou dit pourquoi le mur est laissé tel quel
    (`forme` : contour non traitable, `vide` : aucune baie n'y tient).

    `strict` (lot 14, D29 — disposition posée par l'utilisateur) : rien n'est
    rogné ni écarté. Une baie qui sort du cœur du mur ou touche une voisine,
    un contour non traitable, lèvent une OpeningsError qui nomme chaque baie
    (clé `name` de la baie, à défaut ses coordonnées)."""
    idxs = [i for i, t in enumerate(triangles) if t.get('group') == group]
    ring = _group_boundary_ring(vertices, triangles, idxs)
    if ring is None:
        if strict:
            raise OpeningsError("contour du mur non traitable (mur percé ou en plusieurs morceaux) : "
                                "la disposition ne peut pas y être posée.")
        return vertices, triangles, [], 'forme'
    if not openings:
        return vertices, triangles, [], 'vide'
    o = np.asarray(plane['origin'], dtype=float)
    u = np.asarray(plane['u'], dtype=float)
    n = np.asarray(plane['n'], dtype=float)
    V = np.asarray(vertices, dtype=float)
    ring_st = [(float((V[k] - o) @ u), float(V[k][2] - o[2])) for k in ring]
    wall = sg.Polygon(ring_st)
    if not wall.is_valid or wall.area < 1.0:
        if strict:
            raise OpeningsError("contour du mur invalide ou de moins de 1 m² : la disposition ne peut pas "
                                "y être posée.")
        return vertices, triangles, [], 'forme'
    core = wall.buffer(-INSERT_CORE_MARGIN_M)
    rects = []
    names = []
    problems = []
    for op in sorted(openings, key=lambda a: -((a['s1'] - a['s0']) * (a['t1'] - a['t0']))):
        box = sg.box(op['s0'], op['t0'], op['s1'], op['t1'])
        if strict:
            name = op.get('name') or f"baie [{op['s0']:g} ; {op['t0']:g}]"
            if not core.contains(box):
                problems.append(f"{name} : hors du cœur du mur (marge de {INSERT_CORE_MARGIN_M:g} m).")
                continue
            clash = next((other for (x, _l), other in zip(rects, names) if box.buffer(0.08).intersects(x)), None)
            if clash is not None:
                problems.append(f"{name} : touche {clash}.")
                continue
            rects.append((box, op['label']))
            names.append(name)
            continue
        r = box.intersection(core)
        if r.is_empty or r.area < 0.2:
            continue
        r = sg.box(*r.bounds)
        if any(r.buffer(0.08).intersects(x) for x, _l in rects):
            continue
        rects.append((r, op['label']))
        names.append(op.get('name'))
    if problems:
        raise OpeningsError("\n".join(problems), problems)
    if not rects:
        return vertices, triangles, [], 'vide'

    holes = []
    for r, _label in rects:
        x0, y0, x1, y1 = r.bounds
        holes.append([(x0, y0), (x0, y1), (x1, y1), (x1, y0)])
    try:
        _verts2d, tris = _triangulate_wall([ring_st] + holes)
    except SceneError as exc:
        if strict:
            raise OpeningsError(f"le mur percé de ses fenêtres ne se triangule pas ({exc}).") from exc
        return vertices, triangles, [], 'forme'

    def to3d(s, t):
        p = o + u * s
        p[2] = o[2] + t
        return [round(float(c), 4) for c in p]

    new_vertices = [list(v) for v in vertices]
    index_of = {}
    for k, vid in enumerate(ring):
        index_of[k] = vid
    base = len(ring)
    for h_i, hole in enumerate(holes):
        for c_i, (s, t) in enumerate(hole):
            index_of[base + 4 * h_i + c_i] = len(new_vertices)
            new_vertices.append(to3d(s, t))

    template = dict(triangles[idxs[0]])
    template.pop('v', None)
    for key in ('area', 'normal', 'tilt_deg', 'azimuth_deg'):
        template.pop(key, None)
    suffix = wall_suffix(group)

    def oriented(a, b, c):
        pa, pb, pc = (np.asarray(new_vertices[x]) for x in (a, b, c))
        return [a, b, c] if np.cross(pb - pa, pc - pa) @ n > 0 else [a, c, b]

    removed = set(idxs)
    out_tris = [t for i, t in enumerate(triangles) if i not in removed]
    for a, b, c in tris:
        out_tris.append({**template, 'v': oriented(index_of[int(a)], index_of[int(b)], index_of[int(c)])})
    inserted = []
    for h_i, (r, label) in enumerate(rects):
        q = [index_of[base + 4 * h_i + c_i] for c_i in range(4)]
        if label == 'door':
            extra = {**template, 'group': f'porte_{suffix}'}
            if door_model_id is not None:
                extra['paroi_model_id'] = door_model_id
        else:
            extra = {**template, 'group': f'vitrage_{suffix}', 'paroi_model_id': glazing_model_id,
                     'alpha_ext': None}
        out_tris.append({**extra, 'v': oriented(q[0], q[1], q[2])})
        out_tris.append({**extra, 'v': oriented(q[0], q[2], q[3])})
        x0, y0, x1, y1 = r.bounds
        placed = {'label': label, 's0': round(x0, 3), 't0': round(y0, 3),
                  's1': round(x1, 3), 't1': round(y1, 3)}
        if names[h_i]:
            placed['name'] = names[h_i]
        inserted.append(placed)
    return new_vertices, out_tris, inserted, None
