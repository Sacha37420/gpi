"""Objets d'environnement : repère, prismes, composition, bâtiment étudié (lot 2a).

Extrait de `observed_env.py` du dépôt bilan-thermique — la partie qui ne dépend
pas du LiDAR et dont le chemin de repli (BD TOPO / OpenStreetMap) a besoin :

- le repère local `LocalFrame` (Lambert 93 ↔ local), qui sert au drapage de
  l'orthophoto ;
- le prisme d'un bâtiment à toit plat (`prism_solid`, `solid_mesh`) ;
- l'objet d'environnement (`make_object`) et la composition de l'enveloppe
  d'occlusion à partir des objets actifs (`compose_envelope`) ;
- l'enveloppe du bâtiment étudié tirée d'un objet (`building_envelope_from_*`),
  avec la détection des murs mitoyens ;
- le plafond de triangles (`_apply_budget`).

Le lot 2b copiera le reste d'`observed_env.py` (rasters LiDAR, toitures
relevées, arbres mesurés) et importera d'ici ce qui est commun, au lieu de le
recopier.

Trois écarts avec l'original :

1. **`triangle` n'est plus employé.** `_triangulate_polygon` passait par la
   bibliothèque `triangle` (licence non commerciale), y compris pour le
   plancher et le toit plat d'un simple prisme. Elle est remplacée par
   `mapbox_earcut` sans point intérieur (lot 2a), et par une Delaunay
   contrainte écrite sur scipy avec points intérieurs, pour les toitures
   relevées par le LiDAR (lot 2b, to_do § 9, point 1).
2. **Sélection automatique du bâtiment (D2)**, neuve : `propose_selection`.
3. **Fusion de prismes**, neuve : `merge_prisms`. `observed_env.merge_objects`
   relevait les hauteurs par lancer de rayons et reconstruisait une toiture
   triangulée avec points intérieurs — donc `triangle`. Sur des prismes à toit
   plat, l'information est exacte sans cela : chaque partie a sa hauteur, et
   un ressaut entre deux parties devient un mur vertical.

Module pur (aucun appel réseau, aucun modèle Django).
"""

import math
from collections import deque

import numpy as np
import shapely
import shapely.geometry as sg
import shapely.ops
from shapely.geometry.polygon import orient

STATUS_ACTIVE = 'active'
STATUS_REMOVED = 'removed'
STATUS_STUDIED = 'studied'

# Marge au-delà de la zone demandée, pour l'orthophoto : un bâtiment à cheval
# sur la limite doit être vu en entier.
RASTER_MARGIN_M = 30.0

MAX_ENV_TRIANGLES = 60_000

# D2 — sélection automatique du bâtiment étudié et de ses accolés.
AUTO_SELECTION_MAX_OBJECTS = 20
ADJACENCY_TOLERANCE_M = 0.3
# Les coordonnées d'un bâtiment viennent souvent de l'API Adresse, donc d'un
# point posé sur la voie (to_do § 9, point 4) : à défaut d'emprise qui le
# contienne, le bâtiment le plus proche est proposé jusqu'à cette distance.
NEAREST_MAX_M = 15.0

# Grille d'arrondi de la fusion : deux emprises voisines dont les sommets
# diffèrent de quelques microns après les tampons ne doivent pas produire de
# copeaux de quelques microns de large.
MERGE_PRECISION_M = 0.01


class SceneError(ValueError):
    pass


# ── Repère local ───────────────────────────────────────────────────────────────

class LocalFrame:
    """Lambert 93 ↔ repère local de l'étude (repris tel quel).

    Deux corrections que l'équirectangulaire de geodata.local_xy ignore parce
    qu'il part du WGS84 — ici on part du Lambert 93, où elles ne sont plus
    négligeables :
    - **convergence des méridiens** : le nord du quadrillage Lambert 93 n'est
      le nord vrai que sur le méridien 3° E ;
    - **facteur d'échelle** de la projection (±0,1 %).

    Les deux sont mesurés numériquement (pyproj + géodésique) au point
    d'origine, plutôt que recalculés de mémoire par formule."""

    def __init__(self, lat0, lon0, north_offset_deg=0.0, ground_z=None):
        from pyproj import Geod, Transformer

        self.lat0 = float(lat0)
        self.lon0 = float(lon0)
        self.north_offset_deg = float(north_offset_deg or 0.0)
        self.ground_z = ground_z
        self._fwd = Transformer.from_crs('EPSG:4326', 'EPSG:2154', always_xy=True)
        self._inv = Transformer.from_crs('EPSG:2154', 'EPSG:4326', always_xy=True)
        self.e0, self.n0 = self._fwd.transform(self.lon0, self.lat0)

        step = 1e-3
        e1, n1 = self._fwd.transform(self.lon0, self.lat0 + step)
        # Angle (sens horaire) du nord vrai mesuré depuis le nord du quadrillage.
        self.convergence_rad = math.atan2(e1 - self.e0, n1 - self.n0)
        grid_dist = math.hypot(e1 - self.e0, n1 - self.n0)
        _az, _baz, true_dist = Geod(ellps='GRS80').inv(self.lon0, self.lat0, self.lon0, self.lat0 + step)
        self.scale = grid_dist / true_dist
        # Rotation trigonométrique appliquée à un vecteur du quadrillage : elle
        # amène le nord vrai sur +Y (convergence), puis applique le cap
        # exactement comme geodata._rotate_xy.
        self.rotation_rad = self.convergence_rad + math.radians(self.north_offset_deg)
        self._cos = math.cos(self.rotation_rad)
        self._sin = math.sin(self.rotation_rad)

    def to_local(self, e, n):
        dx = (np.asarray(e, dtype=float) - self.e0) / self.scale
        dy = (np.asarray(n, dtype=float) - self.n0) / self.scale
        return dx * self._cos - dy * self._sin, dx * self._sin + dy * self._cos

    def to_l93(self, x, y):
        x = np.asarray(x, dtype=float)
        y = np.asarray(y, dtype=float)
        dx = x * self._cos + y * self._sin
        dy = -x * self._sin + y * self._cos
        return self.e0 + dx * self.scale, self.n0 + dy * self.scale

    def latlon(self, x, y):
        e, n = self.to_l93(x, y)
        lon, lat = self._inv.transform(e, n)
        return lat, lon

    def l93_bbox(self, half_m):
        """Emprise Lambert 93 (xmin, ymin, xmax, ymax) couvrant le carré local
        [-half, half]² — tourné, donc on prend l'enveloppe de ses coins."""
        corners = np.array([[-half_m, -half_m], [half_m, -half_m], [half_m, half_m], [-half_m, half_m]])
        e, n = self.to_l93(corners[:, 0], corners[:, 1])
        return float(e.min()), float(n.min()), float(e.max()), float(n.max())

    def wgs84_bbox(self, half_m):
        corners = np.array([[-half_m, -half_m], [half_m, -half_m], [half_m, half_m], [-half_m, half_m]])
        lat, lon = self.latlon(corners[:, 0], corners[:, 1])
        return float(np.min(lat)), float(np.min(lon)), float(np.max(lat)), float(np.max(lon))


# ── Triangulation d'un polygone plan ───────────────────────────────────────────

def _ring_coords(ring):
    coords = list(ring.coords)
    if len(coords) > 1 and coords[0] == coords[-1]:
        coords = coords[:-1]
    return coords


def _point_on_segment(p, a, b, tol=1e-6):
    """Paramètre t ∈ ]0, 1[ de p sur le segment ab, ou None s'il n'y est pas."""
    abx, aby = b[0] - a[0], b[1] - a[1]
    length2 = abx * abx + aby * aby
    if length2 <= 0.0:
        return None
    apx, apy = p[0] - a[0], p[1] - a[1]
    t = (apx * abx + apy * aby) / length2
    if not (1e-9 < t < 1.0 - 1e-9):
        return None
    # Distance de p à la droite (ab).
    if abs(apx * aby - apy * abx) / math.sqrt(length2) > tol:
        return None
    return t


def _restore_dropped_vertices(verts, tris):
    """Réintroduit les sommets qu'earcut a écartés.

    earcut retire d'un anneau les sommets alignés avec leurs voisins. Le
    triangle qui borde ce côté ne passe alors plus par eux, alors que le mur
    vertical, lui, s'appuie dessus : l'enveloppe resterait géométriquement
    close, mais avec une jonction en T, qui la fait compter comme ouverte.
    Chaque sommet écarté, posé sur le côté d'un triangle, coupe ce triangle en
    deux (orientation conservée)."""
    used = set(int(i) for i in tris.ravel())
    dropped = [i for i in range(len(verts)) if i not in used]
    if not dropped:
        return tris
    tris = [list(map(int, t)) for t in tris]
    for p in dropped:
        point = verts[p]
        for ti, tri in enumerate(tris):
            hit = None
            for k in range(3):
                a, b = tri[k], tri[(k + 1) % 3]
                if _point_on_segment(point, verts[a], verts[b]) is not None:
                    hit = k
                    break
            if hit is None:
                continue
            a, b, c = tri[hit], tri[(hit + 1) % 3], tri[(hit + 2) % 3]
            tris[ti] = [a, p, c]
            tris.append([p, b, c])
            break
        else:
            raise SceneError(
                "Triangulation de l'emprise impossible : un sommet de son contour n'est sur aucun "
                "triangle (anneaux qui se recoupent ?)."
            )
    return np.asarray(tris, dtype=np.int64)


def _orient2d(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_cross(a, b, c, d):
    """Vrai si les segments ab et cd se coupent en un point intérieur aux deux."""
    d1, d2 = _orient2d(a, b, c), _orient2d(a, b, d)
    d3, d4 = _orient2d(c, d, a), _orient2d(c, d, b)
    return d1 * d2 < 0 and d3 * d4 < 0


def _edge_map(tris):
    edges = {}
    for ti, (a, b, c) in enumerate(tris):
        for u, v in ((a, b), (b, c), (c, a)):
            edges.setdefault((min(u, v), max(u, v)), []).append(ti)
    return edges


def _crossed_edges(pts, tris, edges, a, b):
    """Arêtes coupées par le segment (a, b), **dans l'ordre**, de a vers b.

    On part du triangle qui touche `a` et par lequel le segment sort, puis on
    passe de triangle en triangle par l'arête qu'il traverse. L'ordre n'est
    pas un agrément : la première arête de la liste a `a` pour sommet opposé,
    donc la basculer crée une arête ISSUE de `a`, qui ne peut plus couper
    (a, b) — une arête coupante de moins, à coup sûr. C'est ce qui fait
    avancer la reconstruction.

    Rend None quand le pas suivant n'est pas défini : aucune arête ne sort de
    `a`, un sommet est posé SUR le segment, ou le segment quitte la
    triangulation. Aucun de ces cas ne se répare par bascules."""
    pa, pb = pts[a], pts[b]
    here = None
    for ti, tri in enumerate(tris):
        if a not in tri:
            continue
        i, j = (k for k in tri if k != a)
        if _segments_cross(pa, pb, pts[i], pts[j]):
            here, u, v = ti, i, j
            break
    if here is None:
        return None
    crossed = []
    while len(crossed) <= len(tris):
        key = (min(u, v), max(u, v))
        crossed.append(key)
        owners = edges.get(key, ())
        if len(owners) != 2:
            return None
        nxt = owners[0] if owners[1] == here else owners[1]
        w = next(k for k in tris[nxt] if k not in (u, v))
        if w == b:
            return crossed
        if _segments_cross(pa, pb, pts[u], pts[w]):
            v = w
        elif _segments_cross(pa, pb, pts[v], pts[w]):
            u = w
        else:
            return None
        here = nxt
    # La marche avance le long de (a, b) et ne revient jamais sur un triangle :
    # dépasser leur nombre, c'est que la triangulation reçue est incohérente.
    return None


def _flip(tris, edges, key, t1, t2, p, q):
    """Bascule l'arête `key` = (u, v) du quadrilatère u-p-v-q en (p, q), et
    tient `edges` à jour au lieu de la reconstruire : les deux triangles
    gardent leur rang, l'arête (v, p) passe de t1 à t2 et l'arête (u, q) de
    t2 à t1. Quatre entrées touchées, pas un parcours de tous les triangles."""
    u, v = key
    tris[t1] = [u, p, q]
    tris[t2] = [v, q, p]
    del edges[key]
    edges[(min(p, q), max(p, q))] = [t1, t2]
    for moved, old, new in (((v, p), t1, t2), ((u, q), t2, t1)):
        owners = edges[(min(*moved), max(*moved))]
        owners[owners.index(old)] = new


def _recover_edge(pts, tris, edges, a, b):
    """Fait apparaître l'arête (a, b) dans la triangulation par bascules
    d'arêtes (Sloan, 1993). Aucun sommet n'est ajouté. `tris` et `edges` sont
    modifiés en place.

    Les arêtes coupées sont relevées **dans l'ordre** par `_crossed_edges`,
    puis traitées en FILE : une arête dont le quadrilatère n'est pas convexe
    repart en fin de file, et la diagonale créée par une bascule aussi. Les
    deux règles comptent, et c'est là que la version d'avant se perdait —
    elle prenait l'arête à basculer dans l'ordre arbitraire d'un
    dictionnaire, donc souvent celle qu'elle venait de créer, qu'elle
    rebasculait aussitôt : un aller-retour sans fin, qui épuisait son plafond
    de bascules et faisait échouer le toit (constaté sur les emprises
    concaves — barres en peigne, cours, redans — c'est-à-dire sur les grands
    bâtiments, les petits étant presque toujours convexes).

    Le nombre d'arêtes coupantes ne peut que décroître : une bascule retire
    celle qu'elle traite et n'en rajoute une que si la diagonale créée coupe
    encore. Un tour de file complet sans une seule bascule est donc l'arrêt
    exact, et le plafond de bascules n'est plus qu'un garde-fou."""
    key = (min(a, b), max(a, b))
    if key in edges:
        return
    crossed = _crossed_edges(pts, tris, edges, a, b)
    if crossed is None:
        raise SceneError(
            "Triangulation contrainte impossible (un sommet est posé sur le contour) : "
            "contour qui se recoupe ?"
        )
    pa, pb = pts[a], pts[b]
    pending = deque(crossed)
    # Distance de bascules entre deux triangulations d'un polygone à n sommets :
    # quadratique en n. La cavité en a len(crossed) + 3.
    budget = 4 * len(crossed) ** 2 + 32
    stalled = 0
    while pending:
        edge = pending.popleft()
        owners = edges.get(edge, ())
        if len(owners) != 2:
            raise SceneError("Triangulation contrainte impossible : arête coupante au bord.")
        t1, t2 = owners
        p = next(i for i in tris[t1] if i not in edge)
        q = next(i for i in tris[t2] if i not in edge)
        # Bascule permise seulement si le quadrilatère u-p-v-q est strictement
        # convexe, c'est-à-dire si pq coupe uv.
        if not _segments_cross(pts[p], pts[q], pts[edge[0]], pts[edge[1]]):
            pending.append(edge)
            stalled += 1
            if stalled > len(pending):
                raise SceneError(
                    "Triangulation contrainte impossible (aucune arête basculable) : "
                    "contour qui se recoupe ?"
                )
            continue
        _flip(tris, edges, edge, t1, t2, p, q)
        stalled = 0
        budget -= 1
        if budget < 0:
            raise SceneError("Triangulation contrainte impossible : trop de bascules d'arêtes.")
        if _segments_cross(pa, pb, pts[p], pts[q]):
            pending.append((min(p, q), max(p, q)))
    if key not in edges:
        raise SceneError("Triangulation contrainte impossible : côté du contour non rétabli.")


SLIVER_HEIGHT_M = 1e-6


def _remove_slivers(pts, tris):
    """Supprime les triangles plats (hauteur sous `SLIVER_HEIGHT_M`).

    Trois sommets presque alignés le long du contour — points insérés tous les
    50 cm sur un mur droit par `roof_surface`, à l'arrondi près — donnent un
    triangle d'aire quasi nulle. `solid_mesh` l'écarte (et `geometry` le
    refuse), et l'arête qu'il portait ne serait plus partagée : l'enveloppe
    s'ouvrirait. Le triangle plat (u, m, w), où m est entre u et w, est
    retiré, et son voisin par l'arête (u, w) est coupé en m — ce qui garde
    toutes les arêtes du contour et n'ajoute aucun sommet."""
    tris = [list(map(int, t)) for t in tris]
    for _ in range(10 * len(tris) + 10):
        target = None
        for ti, tri in enumerate(tris):
            pa, pb, pc = (pts[i] for i in tri)
            longest = max(math.dist(pa, pb), math.dist(pb, pc), math.dist(pc, pa))
            if longest > 0 and abs(_orient2d(pa, pb, pc)) / longest >= SLIVER_HEIGHT_M:
                continue
            for k in range(3):
                m, u, w = tri[k], tri[(k + 1) % 3], tri[(k + 2) % 3]
                if _point_on_segment(pts[m], pts[u], pts[w], tol=10 * SLIVER_HEIGHT_M) is not None:
                    target = (ti, m, u, w)
                    break
            if target is None:
                raise SceneError("Triangulation de l'emprise impossible : sommets confondus.")
            break
        if target is None:
            return np.asarray(tris, dtype=np.int64)
        ti, m, u, w = target
        neighbour = next((tj for tj, t in enumerate(tris) if tj != ti and u in t and w in t), None)
        if neighbour is None:
            # Aucun triangle de l'autre côté de (u, w) : le triangle plat borde
            # la triangulation, il est HORS de l'emprise (m à peine en dedans de
            # la corde, gardé par l'arrondi du test de position). Les côtés
            # (u, m) et (m, w) du contour ont leurs triangles intérieurs : il
            # suffit de le retirer. Constaté sur le devbox le 2026-10-06.
            tris.pop(ti)
            continue
        q = next(i for i in tris[neighbour] if i not in (u, w))
        tris[neighbour] = [u, m, q]
        tris[ti] = [m, w, q]
    raise SceneError("Triangulation de l'emprise impossible : triangles plats en boucle.")


def _constrained_triangulation(verts, rings):
    """Triangulation de Delaunay **contrainte** d'un polygone à trous avec des
    points intérieurs, sans point ajouté — ce que faisait `triangle` avec
    l'option 'p' (lot 2b, choix de l'utilisateur du 2026-10-06 : scipy, BSD,
    plutôt que `triangle`, licence non commerciale).

    Delaunay de tous les points (scipy / Qhull), puis chaque côté des anneaux
    absent de la triangulation y est rétabli par bascules d'arêtes, puis les
    triangles hors du polygone (concavités, trous) sont écartés. Les côtés du
    contour étant tous présents, un triangle est entièrement dedans ou
    entièrement dehors : son centre de gravité suffit à trancher."""
    from scipy.spatial import Delaunay

    pts = np.asarray(verts, dtype=np.float64).reshape(-1, 2)
    try:
        delaunay = Delaunay(pts)
    except Exception as exc:  # noqa: BLE001 — QhullError n'est pas importable partout
        raise SceneError(f"Triangulation de l'emprise impossible ({exc}).") from exc
    if len(getattr(delaunay, 'coplanar', [])):
        raise SceneError("Triangulation de l'emprise impossible : sommets confondus.")
    tris = [list(map(int, s)) for s in delaunay.simplices]

    # Table des arêtes construite UNE fois, puis tenue à jour par chaque
    # bascule : la reconstruire à chaque tour parcourait tous les triangles,
    # ce qui rendait le rétablissement quadratique (dix secondes et plus sur
    # un grand bâtiment, avant même d'échouer).
    edges = _edge_map(tris)
    start = 0
    for ring in rings:
        n = len(ring)
        for k in range(n):
            _recover_edge(pts, tris, edges, start + k, start + (k + 1) % n)
        start += n

    tris = np.asarray(tris, dtype=np.int64)
    polygon = sg.Polygon(rings[0], rings[1:])
    centers = pts[tris].mean(axis=1)
    tris = tris[shapely.contains_xy(polygon, centers[:, 0], centers[:, 1])]
    if len(tris) == 0 or len(set(int(i) for i in tris.ravel())) != len(pts):
        raise SceneError(
            "Triangulation de l'emprise impossible : un point du toit tombe hors de l'emprise."
        )
    return pts, _remove_slivers(pts, tris)


def _triangulate_polygon(ring_pts, interior_pts=()):
    """Triangulation d'un polygone plan à trous, sans point ajouté.

    ring_pts : liste d'anneaux [(x, y), ...] (extérieur puis trous) ;
    interior_pts : points intérieurs imposés (sommets d'une toiture relevée).
    Retourne (vertices (N, 2), triangles (M, 3)) : les N sommets sont
    exactement ceux fournis — anneaux puis points intérieurs, dans l'ordre —,
    et **chacun est employé** par au moins un triangle : c'est ce qui garde
    les murs raccordés au toit et au plancher. Même contrat que l'original.

    Sans point intérieur : earcut (toit plat, plancher). Avec : Delaunay
    contrainte (`_constrained_triangulation`)."""
    verts, ends = [], []
    for ring in ring_pts:
        verts.extend((float(x), float(y)) for x, y in ring)
        ends.append(len(verts))
    if len(verts) < 3:
        raise SceneError("Emprise dégénérée (moins de trois sommets).")
    if len(interior_pts):
        rings = [[(float(x), float(y)) for x, y in ring] for ring in ring_pts]
        verts.extend((float(p[0]), float(p[1])) for p in interior_pts)
        return _constrained_triangulation(verts, rings)

    import mapbox_earcut

    array = np.asarray(verts, dtype=np.float64).reshape(-1, 2)
    indices = mapbox_earcut.triangulate_float64(array, np.asarray(ends, dtype=np.uint32))
    tris = np.asarray(indices, dtype=np.int64).reshape(-1, 3)
    if len(tris) == 0:
        raise SceneError("Triangulation de l'emprise impossible (anneaux qui se recoupent ?).")
    return array, _remove_slivers(array, _restore_dropped_vertices(verts, tris))


def _clean_polygon(poly):
    """Polygone valide, sans sommet répété : un sommet doublé ferait un mur de
    longueur nulle, donc deux triangles dégénérés."""
    poly = shapely.remove_repeated_points(poly, 1e-3)
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.geom_type == 'MultiPolygon':
        poly = max(poly.geoms, key=lambda g: g.area)
    if poly.geom_type != 'Polygon' or poly.is_empty:
        raise SceneError("Emprise dégénérée.")
    return poly


# ── Maillage d'un bâtiment : murs verticaux + toiture + plancher ──────────────

def solid_mesh(rings3d, interior, roof_tris, base_z, edge_groups=None):
    """Assemble un volume fermé : plancher à base_z, murs verticaux montant
    jusqu'à l'égout de chaque sommet du contour, toiture (repris tel quel).

    rings3d : anneaux orientés (extérieur trigonométrique, trous horaires),
    sommets (x, y, z_toit). Les normales sont sortantes par construction :
    pour une arête a→b d'un anneau trigonométrique, le triangle
    (a_bas, b_bas, b_haut) a pour normale h·(dy, −dx, 0), à droite du sens de
    parcours, donc vers l'extérieur ; sur un trou (horaire) la même formule
    pointe vers la cour, qui est l'extérieur du volume.

    edge_groups[r][k] : nom du groupe du mur porté par l'arête k de l'anneau r
    (l'arête k va du sommet k au sommet k+1). Retourne (vertices, triangles)
    au format enveloppe (group/boundary)."""
    vertices = []
    top_index, bot_index = [], []
    for ring in rings3d:
        top_index.append([])
        bot_index.append([])
        for x, y, z in ring:
            z_top = max(z, base_z + 1.0)
            top_index[-1].append(len(vertices))
            vertices.append([x, y, z_top])
    for r, ring in enumerate(rings3d):
        for x, y, _z in ring:
            bot_index[r].append(len(vertices))
            vertices.append([x, y, base_z])
    interior_index = []
    for x, y, z in interior:
        interior_index.append(len(vertices))
        vertices.append([x, y, max(z, base_z + 1.0)])

    triangles = []
    flat_top = [i for ring in top_index for i in ring] + interior_index
    for a, b, c in roof_tris:
        ia, ib, ic = flat_top[a], flat_top[b], flat_top[c]
        pa, pb, pc = vertices[ia], vertices[ib], vertices[ic]
        signed = (pb[0] - pa[0]) * (pc[1] - pa[1]) - (pb[1] - pa[1]) * (pc[0] - pa[0])
        if abs(signed) < 1e-10:
            continue
        tri = [ia, ib, ic] if signed > 0 else [ia, ic, ib]
        triangles.append({'v': tri, 'group': 'toiture', 'boundary': 'exterior_air'})

    for r, ring in enumerate(rings3d):
        n = len(ring)
        for k in range(n):
            a_t, b_t = top_index[r][k], top_index[r][(k + 1) % n]
            a_b, b_b = bot_index[r][k], bot_index[r][(k + 1) % n]
            group = edge_groups[r][k] if edge_groups else 'mur'
            triangles.append({'v': [a_b, b_b, b_t], 'group': group, 'boundary': 'exterior_air'})
            triangles.append({'v': [a_b, b_t, a_t], 'group': group, 'boundary': 'exterior_air'})

    # Plancher : même contour, triangulé sans point intérieur, normale vers le bas.
    ring2d = [[(x, y) for x, y, _z in ring] for ring in rings3d]
    _v, floor_tris = _triangulate_polygon(ring2d)
    flat_bot = [i for ring in bot_index for i in ring]
    for a, b, c in floor_tris:
        ia, ib, ic = flat_bot[a], flat_bot[b], flat_bot[c]
        pa, pb, pc = vertices[ia], vertices[ib], vertices[ic]
        signed = (pb[0] - pa[0]) * (pc[1] - pa[1]) - (pb[1] - pa[1]) * (pc[0] - pa[0])
        if abs(signed) < 1e-10:
            continue
        tri = [ia, ic, ib] if signed > 0 else [ia, ib, ic]
        triangles.append({'v': tri, 'group': 'sol', 'boundary': 'ground'})
    return vertices, triangles


def prism_solid(poly, z0, z1, group_prefix='mur'):
    """Prisme droit (bâtiment sans relevé de toit) — même assembleur que les
    bâtiments, toit plat. Murs numérotés `mur_1..mur_N` comme les arêtes de
    l'emprise, anneaux intérieurs compris."""
    poly = orient(_clean_polygon(poly), 1.0)
    rings = [_ring_coords(poly.exterior)] + [_ring_coords(r) for r in poly.interiors]
    rings3d = [[(x, y, z1) for x, y in ring] for ring in rings]
    _v, tris = _triangulate_polygon([list(r) for r in rings])
    groups, counter = [], 0
    for ring in rings:
        groups.append([f'{group_prefix}_{counter + k + 1}' for k in range(len(ring))])
        counter += len(ring)
    return solid_mesh(rings3d, [], tris, z0, groups)


# ── Objets, composition ────────────────────────────────────────────────────────

def make_object(obj_id, kind, origin, label, vertices, triangles, footprint=None, info=None,
                status=STATUS_ACTIVE, reason=None, k=None):
    return {
        'id': int(obj_id), 'kind': kind, 'status': status, 'origin': origin, 'label': label,
        'reason': reason, 'info': info or {}, 'building_id': None,
        'footprint': _poly_to_rings(footprint) if footprint is not None else None,
        'vertices': [[round(c, 3) for c in v] for v in vertices],
        'triangles': triangles, 'k': k,
    }


def _poly_to_rings(poly):
    poly = orient(poly, 1.0)
    return [[[round(x, 3), round(y, 3)] for x, y in _ring_coords(poly.exterior)]] + [
        [[round(x, 3), round(y, 3)] for x, y in _ring_coords(r)] for r in poly.interiors
    ]


def rings_to_poly(rings):
    if not rings:
        return None
    poly = sg.Polygon(rings[0], rings[1:])
    return poly if poly.is_valid else poly.buffer(0)


def find_object(objects, obj_id):
    for obj in objects or []:
        if obj['id'] == obj_id:
            return obj
    return None


def compose_envelope(objects):
    """Enveloppe d'occlusion à partir des objets ACTIFS — seul format lu par
    shadow.py. Chaque triangle porte `obj` (identifiant d'objet) ; ceux de la
    végétation portent aussi `k`, ce qui les fait passer par la scène
    translucide au lieu du maillage opaque.

    Le terrain est percé sous l'emprise de tout bâtiment ÉTUDIÉ : sans ça, un
    terrain en pente traverserait son plancher et ses murs, et bloquerait des
    rayons partant de sa propre enveloppe."""
    studied = [rings_to_poly(o['footprint']) for o in objects
               if o.get('status') == STATUS_STUDIED and o.get('footprint')]
    studied = [p.buffer(0.3) for p in studied if p is not None and not p.is_empty]
    studied_union = shapely.ops.unary_union(studied) if studied else None

    vertices, triangles = [], []
    for obj in objects:
        if obj.get('status') != STATUS_ACTIVE:
            continue
        offset = len(vertices)
        verts = obj['vertices']
        vertices.extend(verts)
        k = obj.get('k')
        for tri in obj['triangles']:
            v = tri['v']
            if obj['kind'] == 'terrain' and studied_union is not None:
                cx = (verts[v[0]][0] + verts[v[1]][0] + verts[v[2]][0]) / 3.0
                cy = (verts[v[0]][1] + verts[v[1]][1] + verts[v[2]][1]) / 3.0
                if studied_union.contains(sg.Point(cx, cy)):
                    continue
            out = {'v': [v[0] + offset, v[1] + offset, v[2] + offset], 'obj': obj['id']}
            if k is not None:
                out['k'] = k
            triangles.append(out)
    return {'vertices': vertices, 'triangles': triangles}


def _apply_budget(objects, warnings):
    """Plafond de triangles : terrain d'abord (il porte le relief lointain),
    puis bâtiments et végétation par distance croissante. Ce qui dépasse est
    abandonné (pas conservé retiré : ce serait autant de poids mort)."""
    def dist(o):
        return o['info'].get('distance_m', 0.0)
    ordered = sorted(objects, key=lambda o: (o['kind'] != 'terrain', dist(o)))
    kept, total, dropped = [], 0, {'building': 0, 'vegetation': 0}
    for obj in ordered:
        n = len(obj['triangles'])
        if total + n > MAX_ENV_TRIANGLES and obj['kind'] != 'terrain':
            dropped[obj['kind']] = dropped.get(obj['kind'], 0) + 1
            continue
        kept.append(obj)
        total += n
    if dropped['building'] or dropped['vegetation']:
        warnings.append(
            f"Limite de {MAX_ENV_TRIANGLES} triangles atteinte : {dropped['building']} bâtiment(s) et "
            f"{dropped['vegetation']} arbre(s) les plus éloignés abandonnés — réduire le rayon pour tout garder."
        )
    kept.sort(key=lambda o: o['id'])
    return kept


# ── D2 — sélection automatique du bâtiment étudié ─────────────────────────────

def propose_selection(objects, max_objects=AUTO_SELECTION_MAX_OBJECTS,
                      tolerance_m=ADJACENCY_TOLERANCE_M, nearest_max_m=NEAREST_MAX_M):
    """Bâtiment étudié proposé, et ses accolés (D2).

    L'origine du repère est le point moyen de l'étude. Le bâtiment de départ
    est l'objet `building` dont l'emprise contient ce point (le plus petit,
    si plusieurs se recouvrent) ; à défaut, le plus proche à moins de
    `nearest_max_m`, et la proposition le dit (`mode = 'nearest'`). Puis, de
    proche en proche, les bâtiments dont l'emprise est à moins de
    `tolerance_m` d'un bâtiment déjà retenu, jusqu'à `max_objects` objets.
    Au-delà, la propagation s'arrête et les accolés laissés de côté sont
    comptés : en centre-ville, sans plafond, elle ramènerait l'îlot entier.

    Les objets retirés ne sont pas proposés. Rien n'est écrit : c'est une
    proposition, que l'utilisateur ajuste avant de valider.
    """
    origin = sg.Point(0.0, 0.0)
    candidates = []
    for obj in objects or []:
        if obj.get('kind') != 'building' or obj.get('status') == STATUS_REMOVED:
            continue
        poly = rings_to_poly(obj.get('footprint'))
        if poly is None or poly.is_empty:
            continue
        candidates.append((obj['id'], poly))

    proposal = {
        'object_ids': [], 'seed_id': None, 'mode': 'none', 'seed_distance_m': None,
        'capped': False, 'left_out_ids': [],
        'max_objects': max_objects, 'tolerance_m': tolerance_m, 'nearest_max_m': nearest_max_m,
    }
    if not candidates:
        return proposal

    containing = [c for c in candidates if c[1].covers(origin)]
    if containing:
        seed_id, seed_poly = min(containing, key=lambda c: c[1].area)
        proposal.update(mode='contains', seed_distance_m=0.0)
    else:
        seed_id, seed_poly = min(candidates, key=lambda c: c[1].distance(origin))
        distance = seed_poly.distance(origin)
        proposal['seed_distance_m'] = round(distance, 1)
        if distance > nearest_max_m:
            # Le plus proche est trop loin pour être pris pour le bâtiment :
            # mieux vaut ne rien proposer que de proposer le voisin.
            return proposal
        proposal['mode'] = 'nearest'

    polys = dict(candidates)
    # Ordre déterministe : distance au bâtiment de départ, puis identifiant.
    order = sorted(candidates, key=lambda c: (c[1].distance(seed_poly), c[0]))
    selected = [seed_id]
    chosen = {seed_id}
    left_out = set()
    queue = deque([seed_id])
    while queue:
        current = polys[queue.popleft()]
        for oid, poly in order:
            if oid in chosen or oid in left_out:
                continue
            if poly.distance(current) > tolerance_m:
                continue
            if len(selected) >= max_objects:
                left_out.add(oid)
                continue
            selected.append(oid)
            chosen.add(oid)
            queue.append(oid)

    proposal.update(
        object_ids=selected, seed_id=seed_id,
        capped=bool(left_out), left_out_ids=sorted(left_out),
    )
    return proposal


# ── Bâtiment étudié à partir d'objets ──────────────────────────────────────────

ROOF_SECTORS = ['N', 'NE', 'E', 'SE', 'S', 'SO', 'O', 'NO']


def building_envelope_from_object(obj, other_objects=()):
    """Voir building_envelope_from_mesh — cas d'un objet unique."""
    return building_envelope_from_mesh(obj['vertices'], obj['triangles'], {obj['id']}, other_objects)


def building_envelope_from_mesh(vertices, triangles, exclude_ids, other_objects=()):
    """Enveloppe du bâtiment étudié à partir d'objet(s) de l'environnement,
    DANS LE MÊME REPÈRE : aucun changement de coordonnées, c'est ce qui
    garantit l'alignement parfait entre le bâtiment étudié et ses voisins.

    Groupes : `mur_k` (une arête d'emprise), suffixé `_mitoyen` si un autre
    bâtiment actif longe cette arête (le mur n'est alors pas exposé à l'air
    extérieur — D6 le rendra adiabatique au lot 5), `toiture_<orientation>`
    par pan (ou `toiture_plate`), `sol` (au contact du terrain)."""
    from . import geometry

    vertices = [list(v) for v in vertices]
    triangles = [dict(t) for t in triangles]
    geom = geometry.compute_envelope_geometry(vertices, [{'v': t['v']} for t in triangles])

    neighbours = [rings_to_poly(o['footprint']) for o in other_objects
                  if o.get('kind') == 'building' and o.get('status') == STATUS_ACTIVE
                  and o.get('footprint') and o['id'] not in exclude_ids]
    neighbours = [p for p in neighbours if p is not None and not p.is_empty]
    shared_walls = _shared_wall_groups(vertices, triangles, neighbours)

    out = []
    for tri, g in zip(triangles, geom):
        group = tri.get('group') or 'toiture'
        boundary = tri.get('boundary', 'exterior_air')
        if group == 'toiture':
            if g['tilt_deg'] < 10.0:
                group = 'toiture_plate'
            else:
                sector = ROOF_SECTORS[int(((g['azimuth_deg'] + 22.5) % 360.0) // 45.0)]
                group = f'toiture_{sector}'
        elif group in shared_walls:
            group = f'{group}_mitoyen'
        out.append({'v': list(tri['v']), 'group': group, 'paroi_model_id': None,
                    'boundary': boundary, 'shading_profile_id': None})
    return vertices, out


def _shared_wall_groups(vertices, triangles, neighbours):
    if not neighbours:
        return set()
    union = shapely.ops.unary_union([p.buffer(0.4) for p in neighbours])
    groups = {}
    for tri in triangles:
        g = tri.get('group') or ''
        if not g.startswith('mur_'):
            continue
        for i in tri['v']:
            groups.setdefault(g, set()).add((round(vertices[i][0], 3), round(vertices[i][1], 3)))
    shared = set()
    for g, pts in groups.items():
        pts = sorted(pts)
        if len(pts) < 2:
            continue
        line = sg.LineString([pts[0], pts[-1]]) if len(pts) == 2 else sg.MultiPoint(pts).convex_hull
        if line.length <= 0:
            continue
        inside = line.intersection(union)
        if inside.length / line.length > 0.6:
            shared.add(g)
    return shared


# ── Plusieurs prismes = un seul bâtiment ───────────────────────────────────────

def _wall_strip(col_a, col_b, levels_a, levels_b, z_lo, z_hi, vid):
    """Pan de mur vertical entre deux colonnes a et b, de z_lo à z_hi, normale
    à droite de a→b.

    Chaque colonne est coupée à toutes les hauteurs qu'elle porte (sol, toits
    des parties qui s'y rejoignent) : deux murs qui se touchent par une arête
    verticale la partagent alors segment par segment, sans jonction en T. Le
    pan est triangulé « en échelle » entre les deux colonnes — chaque
    triangle a deux sommets sur une colonne et un sur l'autre, jamais
    dégénéré."""
    eps = 1e-6
    za = sorted(z for z in levels_a if z_lo - eps <= z <= z_hi + eps)
    zb = sorted(z for z in levels_b if z_lo - eps <= z <= z_hi + eps)
    tris = []
    i = j = 0
    while i < len(za) - 1 or j < len(zb) - 1:
        advance_a = j == len(zb) - 1 or (i < len(za) - 1 and za[i + 1] <= zb[j + 1])
        if advance_a:
            tris.append([vid(col_a, za[i]), vid(col_b, zb[j]), vid(col_a, za[i + 1])])
            i += 1
        else:
            tris.append([vid(col_a, za[i]), vid(col_b, zb[j]), vid(col_b, zb[j + 1])])
            j += 1
    return tris


def _polygonal(geom):
    """Partie surfacique d'un résultat d'intersection, ou None. Deux emprises
    qui se touchent rendent aussi des segments et des points, dont le contour
    n'est pas défini."""
    polys = [g for g in getattr(geom, 'geoms', [geom])
             if g.geom_type in ('Polygon', 'MultiPolygon') and not g.is_empty and g.area > 0]
    if not polys:
        return None
    return polys[0] if len(polys) == 1 else shapely.ops.unary_union(polys)


def merge_prisms(objs):
    """Un bâtiment réel découpé en plusieurs emprises BD TOPO (corps
    principal, extension, garage accolé) doit être étudié comme UN volume :
    les murs entre ces parties sont intérieurs. Assembler les maillages tels
    quels les garderait comme parois exposées — erreur directe sur les
    déperditions.

    Comme `observed_env.merge_objects` : les jours de quelques centimètres
    entre emprises voisines sont refermés (union tamponnée de 0,3 m puis
    dé-tamponnée), et les parties qui ne se touchent pas sont refusées. Puis,
    sur des prismes à toit plat :

    - l'union est découpée en faces par les contours des parties ; chaque
      face prend la hauteur de la plus haute partie qui la couvre (un jour
      refermé prend celle de la partie la plus proche) ;
    - chaque face a son toit plat à sa hauteur, et son plancher à la base
      commune (le pied le plus bas des parties) ;
    - entre deux faces de hauteurs différentes, le ressaut devient un mur
      vertical, du toit le plus bas au plus haut — exact pour des toits plats ;
      entre deux faces de même hauteur, rien : c'est l'intérieur ;
    - sur le contour de l'union, un mur de la base au toit de la face.

    Retourne (vertices, triangles, polygone de l'union, info). Les murs
    extérieurs sont numérotés `mur_k` comme les arêtes de l'union ; les
    ressauts, `mur_ressaut_k`.
    """
    if len(objs) < 2:
        raise SceneError("La fusion demande au moins deux bâtiments.")
    polys = []
    for obj in objs:
        poly = rings_to_poly(obj.get('footprint'))
        if poly is None or poly.is_empty or not obj.get('vertices'):
            raise SceneError(f"L'objet {obj.get('id')} n'a pas d'emprise : il ne peut pas être fusionné.")
        polys.append(poly)

    union = shapely.ops.unary_union(
        [p.buffer(0.3, join_style='mitre') for p in polys]
    ).buffer(-0.3, join_style='mitre')
    union = shapely.set_precision(union, MERGE_PRECISION_M)
    if union.geom_type != 'Polygon' or union.is_empty:
        raise SceneError(
            "Les bâtiments sélectionnés ne se touchent pas : ils ne forment pas un seul volume."
        )
    union = orient(union, 1.0)

    base_z = float(min(min(v[2] for v in o['vertices']) for o in objs))
    parts = []
    for obj, poly in zip(objs, polys):
        top = float(max(v[2] for v in obj['vertices']))
        clipped = _polygonal(shapely.set_precision(poly, MERGE_PRECISION_M).intersection(union))
        if clipped is not None:
            parts.append((clipped, top))
    if not parts:
        raise SceneError("Emprises des bâtiments sélectionnés inexploitables.")

    # Découpage de l'union en faces par les contours des parties : l'union des
    # contours les « nœude » (chaque croisement devient un sommet commun), et
    # deux faces voisines partagent alors exactement les mêmes sommets.
    noded = shapely.ops.unary_union([union.boundary] + [c.boundary for c, _ in parts])
    faces = []
    for face in shapely.ops.polygonize(list(getattr(noded, 'geoms', [noded]))):
        if face.is_empty or face.area <= 0:
            continue
        probe = face.representative_point()
        if not union.contains(probe):
            continue  # cour intérieure de l'union
        covering = [top for c, top in parts if c.contains(probe)]
        if covering:
            height = max(covering)
        else:
            height = min(parts, key=lambda pt: pt[0].distance(probe))[1]
        faces.append((orient(face, 1.0), max(height, base_z + 1.0)))
    if not faces:
        raise SceneError("Découpage des emprises fusionnées impossible.")

    vertices, index_of = [], {}

    def vid(xy, z):
        key = (round(xy[0], 6), round(xy[1], 6), round(z, 4))
        found = index_of.get(key)
        if found is None:
            found = len(vertices)
            index_of[key] = found
            vertices.append([float(xy[0]), float(xy[1]), float(z)])
        return found

    def xy_key(p):
        return (round(p[0], 6), round(p[1], 6))

    levels = {}
    edges = {}
    triangles = []
    for fi, (face, height) in enumerate(faces):
        rings = [_ring_coords(face.exterior)] + [_ring_coords(r) for r in face.interiors]
        for ring in rings:
            n = len(ring)
            for k in range(n):
                a, b = xy_key(ring[k]), xy_key(ring[(k + 1) % n])
                levels.setdefault(a, {base_z}).add(height)
                edges.setdefault((min(a, b), max(a, b)), []).append((fi, a, b))

        flat, tris = _triangulate_polygon(rings)
        for t in tris:
            pa, pb, pc = flat[t[0]], flat[t[1]], flat[t[2]]
            signed = (pb[0] - pa[0]) * (pc[1] - pa[1]) - (pb[1] - pa[1]) * (pc[0] - pa[0])
            up = [t[0], t[1], t[2]] if signed > 0 else [t[0], t[2], t[1]]
            triangles.append({'v': [vid(flat[i], height) for i in up],
                              'group': 'toiture', 'boundary': 'exterior_air'})
            triangles.append({'v': [vid(flat[i], base_z) for i in (up[0], up[2], up[1])],
                              'group': 'sol', 'boundary': 'ground'})

    # Murs extérieurs nommés d'après l'arête de l'union qu'ils portent.
    outline = []
    for ring in [_ring_coords(union.exterior)] + [_ring_coords(r) for r in union.interiors]:
        n = len(ring)
        outline.extend(sg.LineString([ring[k], ring[(k + 1) % n]]) for k in range(n))

    step_groups = {}
    for records in edges.values():
        if len(records) == 1:
            fi, a, b = records[0]
            z_lo, z_hi = base_z, faces[fi][1]
            mid = sg.Point((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            group = f'mur_{int(np.argmin([line.distance(mid) for line in outline])) + 1}'
        elif len(records) == 2:
            (fi, a, b), (fj, _a2, _b2) = records
            hi, hj = faces[fi][1], faces[fj][1]
            if abs(hi - hj) < 1e-6:
                continue  # même hauteur des deux côtés : intérieur du volume
            if hj > hi:
                # Le mur se parcourt avec la face haute à sa gauche.
                fi, fj, hi, hj = fj, fi, hj, hi
                a, b = records[1][1], records[1][2]
            z_lo, z_hi = hj, hi
            pair = (fi, fj)
            group = step_groups.setdefault(pair, f'mur_ressaut_{len(step_groups) + 1}')
        else:
            raise SceneError("Découpage des emprises fusionnées incohérent (arête partagée par plus de deux faces).")
        for tri in _wall_strip(a, b, levels[a], levels[b], z_lo, z_hi, vid):
            triangles.append({'v': tri, 'group': group, 'boundary': 'exterior_air'})

    areas = [p.area for p in polys]
    main = objs[int(np.argmax(areas))]
    info = {key: main['info'].get(key) for key in ('usage', 'nature') if main['info'].get(key) is not None}
    info.update({
        'merged_ids': [o['id'] for o in objs],
        'base_z': round(base_z, 2),
        'height_m': round(max(v[2] for v in vertices) - base_z, 2),
        'heights_m': sorted({round(h - base_z, 2) for _f, h in faces}),
        'roof': 'plat',
    })
    return vertices, triangles, union, info


# ── Parties minces et basses (lot 12, D31, niveau 1 — emprise) ────────────────

# Seuils arbitrés le 2026-10-07 (D31), réglables par l'administrateur
# (`settings_store`) : sous `E_MIN_M` entre deux faces opposées, aucun espace
# intérieur ne tient ; sous `H_MIN_M` de hauteur libre, une partie posée au sol
# n'est pas habitable.
E_MIN_M = 1.0
H_MIN_M = 1.8
# Éclats : ce que l'ouverture retire aux angles aigus, rendu au volume chauffé.
THIN_MIN_LENGTH_M = 1.0
THIN_MIN_AREA_M2 = 0.5
# Une partie rendue au volume chauffé est retrouvée, à la régénération, si sa
# nouvelle emprise passe à moins de cette distance du point enregistré.
RETURN_MATCH_M = 0.5


def thin_parts(poly, e_min=E_MIN_M):
    """Parties d'une emprise trop minces pour contenir l'intérieur (D31).

    Ouverture morphologique 2D : érosion puis dilatation de e_min/2, joints
    **en onglet** pour qu'un angle droit survive intact. Ce que l'ouverture
    retire est mince horizontalement (mur de clôture, refend saillant,
    acrotère pris dans l'emprise). Les morceaux de moins de 1 m de long ou de
    0,5 m² — les éclats d'angles aigus, que l'onglet borné coupe — sont
    rendus au volume chauffé.

    Une partie mince qui relie deux masses (couloir étroit) les couperait en
    deux volumes : elle est rendue au volume chauffé, et dite (`reason`).

    Rend (polygone chauffé, [{'polygon', 'width_m', 'area_m2', 'length_m'}],
    [parties rendues, même forme, avec 'reason']). Module pur."""
    poly = poly if poly.is_valid else poly.buffer(0)
    half = e_min / 2.0
    opened = (poly.buffer(-half, join_style='mitre')
              .buffer(half, join_style='mitre')
              .intersection(poly))
    removed = poly.difference(opened)

    def describe(piece):
        rect = piece.minimum_rotated_rectangle
        coords = list(rect.exterior.coords) if rect.geom_type == 'Polygon' else []
        sides = [math.dist(coords[k], coords[k + 1]) for k in range(len(coords) - 1)] or [0.0]
        return {
            'polygon': piece,
            # Largeur moyenne d'une bande : 2·A / P (exacte pour une bande longue).
            'width_m': round(2.0 * piece.area / piece.length, 2) if piece.length > 0 else 0.0,
            'area_m2': round(piece.area, 2),
            'length_m': round(max(sides), 2),
        }

    parts, given_back = [], []
    for piece in getattr(removed, 'geoms', [removed]):
        if piece.geom_type != 'Polygon' or piece.is_empty or piece.area <= 1e-9:
            continue
        item = describe(piece)
        if item['length_m'] < THIN_MIN_LENGTH_M or item['area_m2'] < THIN_MIN_AREA_M2:
            given_back.append({**item, 'reason': 'eclat'})
        else:
            parts.append(item)
    if not parts:
        # Rien de classé : l'emprise rendue est celle reçue, au micron près —
        # pas recalée sur la grille de MERGE_PRECISION_M (constaté sur le
        # devbox le 2026-10-07 : 0,045 m² perdus à la pointe d'un angle aigu).
        return poly, [], given_back
    heated = poly.difference(shapely.ops.unary_union([p['polygon'] for p in parts]))
    heated = shapely.set_precision(heated, MERGE_PRECISION_M)
    if heated.geom_type != 'Polygon':
        # Le volume chauffé se couperait en plusieurs morceaux : tout est rendu.
        given_back.extend({**p, 'reason': 'liaison'} for p in parts)
        return poly, [], given_back
    return heated, parts, given_back


def _appendage_prism(poly, z0, z1, index):
    """Solide clos d'une partie classée appendice : tous ses triangles dans le
    groupe `appendice_<index>`, `boundary = 'appendage'` (D24)."""
    vertices, triangles = prism_solid(poly, z0, max(z1, z0 + 0.1))
    for tri in triangles:
        tri['group'] = f'appendice_{index}'
        tri['boundary'] = 'appendage'
    return vertices, triangles


def _append_mesh(vertices, triangles, extra_vertices, extra_triangles):
    offset = len(vertices)
    vertices.extend(list(v) for v in extra_vertices)
    for tri in extra_triangles:
        triangles.append({**tri, 'v': [i + offset for i in tri['v']]})


def _is_returned(poly, returned_points):
    return any(poly.distance(sg.Point(p[0], p[1])) <= RETURN_MATCH_M for p in returned_points or ())


def split_heated(objs, e_min=E_MIN_M, h_min=H_MIN_M, returned_points=(), surveyed=None):
    """Volume chauffé et appendices du bâtiment étudié (un objet, ou plusieurs
    fusionnés) — D31, niveau 1.

    Toit plat : prismes, exacts. Toit relevé au LiDAR (lot 12c) : seulement
    si `surveyed` est fourni (`observed_env.SurveyedRoof` sur les mêmes
    objets) — le volume chauffé est reconstruit sur l'emprise ouverte avec la
    toiture relue sur les maillages, et chaque partie mince prend la hauteur
    du toit mesurée SUR ELLE SEULE (un solide à dessus plat : un mur de
    clôture, un acrotère se lisent par leur arase).

    - **partie basse** (plusieurs objets seulement) : un objet dont la
      hauteur est sous `h_min` sort du volume chauffé et devient un solide
      appendice, sur son emprise hors des autres ;
    - **partie mince** : `thin_parts` sur l'emprise (ou l'union) des parties
      chauffées ; chacune devient un solide appendice accolé, à la hauteur de
      la plus haute partie qui la couvre.

    Le volume chauffé est **reconstruit sur l'emprise ouverte** : il reste
    clos par construction, sans couture à inventer.

    `returned_points` : points (x, y) du repère local des parties que
    l'utilisateur a rendues au volume chauffé — retrouvées par position, pas
    par numéro.

    Rend None si la détection ne s'applique pas (toit relevé, emprise
    absente, parties disjointes) ; sinon (vertices, triangles, info, report),
    où vertices, triangles et info valent None quand rien n'est classé — le
    chemin d'avant s'applique alors, inchangé, mais le rapport dit encore ce
    qui a été rendu. Lève SceneError."""
    flat = all(o.get('info', {}).get('roof') == 'plat' for o in objs)
    if not flat and surveyed is None:
        return None
    polys = []
    for obj in objs:
        poly = rings_to_poly(obj.get('footprint'))
        if poly is None or poly.is_empty:
            return None
        polys.append(poly)
    base_z = float(min(min(v[2] for v in o['vertices']) for o in objs))
    tops = [float(max(v[2] for v in o['vertices'])) for o in objs]

    report = {'e_min_m': e_min, 'h_min_m': h_min, 'parts': [], 'given_back': [], 'warnings': []}
    appendage_solids = []

    def record(kind, piece, z_top, measure):
        point = piece.representative_point()
        entry = {
            'kind': kind,
            'point': [round(point.x, 2), round(point.y, 2)],
            'area_m2': round(piece.area, 2),
            'height_m': round(z_top - base_z, 2),
            **measure,
        }
        if _is_returned(piece, returned_points):
            report['given_back'].append({**entry, 'reason': 'utilisateur'})
            return False
        entry['index'] = len(report['parts']) + 1
        report['parts'].append(entry)
        appendage_solids.append((piece, z_top, entry['index']))
        return True

    # Parties basses (D31, h_min) — seulement s'il reste un volume chauffé.
    heated_idx = list(range(len(objs)))
    if len(objs) > 1:
        low = [k for k in heated_idx if tops[k] - base_z < h_min]
        if low and len(low) < len(objs):
            high_union = shapely.ops.unary_union([polys[k] for k in heated_idx if k not in low])
            kept_low = []
            for k in low:
                piece = _polygonal(polys[k].difference(high_union))
                if piece is None:
                    continue
                pieces = [g for g in getattr(piece, 'geoms', [piece]) if g.area > 1e-6]
                if not pieces:
                    continue
                # Une partie basse se rend en bloc : l'objet entier reste chauffé.
                if any(_is_returned(g, returned_points) for g in pieces):
                    point = pieces[0].representative_point()
                    report['given_back'].append({
                        'kind': 'basse', 'point': [round(point.x, 2), round(point.y, 2)],
                        'area_m2': round(sum(g.area for g in pieces), 2),
                        'height_m': round(tops[k] - base_z, 2), 'threshold': 'h_min', 'reason': 'utilisateur',
                    })
                    continue
                for g in pieces:
                    record('basse', g, tops[k], {'threshold': 'h_min'})
                kept_low.append(k)
            heated_idx = [k for k in heated_idx if k not in kept_low]
        elif low:
            report['warnings'].append(
                f"Toutes les parties sont sous h_min ({h_min:g} m) : aucune n'est classée en partie basse."
            )

    heated_polys = [polys[k] for k in heated_idx]
    if len(heated_polys) == 1:
        union = heated_polys[0]
    else:
        union = shapely.ops.unary_union(
            [p.buffer(0.3, join_style='mitre') for p in heated_polys]
        ).buffer(-0.3, join_style='mitre')
        union = shapely.set_precision(union, MERGE_PRECISION_M)
    if union.geom_type != 'Polygon':
        return None   # disjoint : merge_prisms le refusera, avec son message
    heated_poly, parts, given_back = thin_parts(union, e_min)
    report['given_back'].extend(
        {'kind': 'mince', 'point': [round(g['polygon'].representative_point().x, 2),
                                    round(g['polygon'].representative_point().y, 2)],
         'area_m2': g['area_m2'], 'width_m': g['width_m'], 'reason': g['reason']}
        for g in given_back if g['reason'] == 'liaison'
    )
    returned_thin = []
    for part in parts:
        piece = part['polygon']
        covering = [tops[k] for k in heated_idx if polys[k].intersection(piece).area > 1e-6]
        z_top = max(covering) if covering else max(tops[k] for k in heated_idx)
        if not flat:
            # Toit relevé : la hauteur de la partie elle-même, pas le faîtage
            # du bâtiment qu'elle prolonge.
            measured = surveyed.top(piece)
            if measured is not None:
                z_top = measured
        if not record('mince', piece, z_top, {'threshold': 'e_min', 'width_m': part['width_m'],
                                              'length_m': part['length_m']}):
            returned_thin.append(piece)
    if returned_thin:
        heated_poly = shapely.set_precision(
            shapely.ops.unary_union([heated_poly, *returned_thin]), MERGE_PRECISION_M)
        heated_poly = _polygonal(heated_poly) or union

    if not report['parts']:
        # Rien de classé (ou tout rendu) : le chemin d'avant, inchangé.
        return None, None, None, report

    # Volume chauffé reconstruit sur l'emprise ouverte.
    if not flat:
        vertices, triangles = surveyed.solid(heated_poly)
        info = surveyed.info(polys)
    elif len(heated_idx) == 1:
        k = heated_idx[0]
        vertices, triangles = prism_solid(heated_poly, base_z, tops[k])
        info = dict(objs[k].get('info') or {})
    else:
        clipped = []
        for k in heated_idx:
            piece = _polygonal(polys[k].intersection(heated_poly))
            if piece is None:
                continue
            if piece.geom_type == 'MultiPolygon':
                piece = max(piece.geoms, key=lambda g: g.area)
            clipped.append({**objs[k], 'footprint': _poly_to_rings(piece)})
        if len(clipped) == 1:
            k_obj = clipped[0]
            vertices, triangles = prism_solid(heated_poly, base_z, float(max(v[2] for v in k_obj['vertices'])))
            info = dict(k_obj.get('info') or {})
        else:
            vertices, triangles, _union, info = merge_prisms(clipped)
    vertices = [list(v) for v in vertices]
    triangles = [dict(t) for t in triangles]
    for poly, z_top, index in appendage_solids:
        av, at = _appendage_prism(poly, base_z, z_top, index)
        _append_mesh(vertices, triangles, av, at)
    info = {**info, 'thin_parts': report}
    return vertices, triangles, info, report


# ── Parties minces, niveau 2 (maillage) — lot 12c ──────────────────────────────

# Un sommet à moins de cette distance du plan de coupe est DANS le plan.
PLANE_TOL_M = 1e-4
SEPARATION_MAX_PARTS = 10
# Le morceau séparé doit rester mince : au plus une face × e_min, avec cette
# marge. Au-delà, le plan du nu emporte autre chose que la partie (l'aile
# d'un bâtiment en L qui dépasse du même plan) : refusé, jamais coupé.
SEPARATION_VOLUME_MARGIN = 1.5


def _is_appendage_tri(tri):
    return tri.get('boundary') == 'appendage' or (tri.get('group') or '').startswith('appendice_')


def _clip_to_plane(vertices, faces, n, d, keep, cache):
    """Garde d'un maillage le côté `keep` du plan n·x = d (−1 : n·x < d,
    +1 : n·x > d). Une face à cheval est coupée (Sutherland-Hodgman sur le
    triangle, puis éventail : orientation conservée) ; le point de coupe d'une
    arête est créé une fois et partagé (`cache`, commun aux deux côtés), ce qui
    garde le maillage conforme. Une face DANS le plan borde le côté gardé si
    elle regarde l'autre côté (le mur dont dépasse une casquette).

    Rend la liste des faces gardées, (a, b, c, indice de la face d'origine) ;
    `vertices` reçoit les points de coupe (liste modifiée en place)."""
    Vn = np.asarray(vertices, dtype=float)
    s = Vn @ n - d
    side = np.where(np.abs(s) <= PLANE_TOL_M, 0, np.sign(s)).astype(int)

    def cut(a, b):
        key = (min(a, b), max(a, b))
        idx = cache.get(key)
        if idx is None:
            t = s[a] / (s[a] - s[b])
            point = Vn[a] + t * (Vn[b] - Vn[a])
            idx = len(vertices)
            vertices.append([float(c) for c in point])
            cache[key] = idx
        return idx

    kept = []
    for fi, (a, b, c) in enumerate(faces):
        sides = (side[a], side[b], side[c])
        if sides == (0, 0, 0):
            normal = np.cross(Vn[b] - Vn[a], Vn[c] - Vn[a])
            if float(normal @ n) * keep < 0:
                kept.append((a, b, c, fi))
            continue
        if all(x != -keep for x in sides):
            kept.append((a, b, c, fi))
            continue
        if all(x != keep for x in sides):
            continue
        ring = (a, b, c)
        poly = []
        for k in range(3):
            p, q = ring[k], ring[(k + 1) % 3]
            if side[p] != -keep:
                poly.append(p)
            if side[p] * side[q] == -1:
                poly.append(cut(p, q))
        for k in range(1, len(poly) - 1):
            kept.append((poly[0], poly[k], poly[k + 1], fi))
    return kept


def _plane_basis(n):
    helper = np.array([0.0, 0.0, 1.0]) if abs(n[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    e1 = np.cross(n, helper)
    e1 /= np.linalg.norm(e1)
    return e1, np.cross(n, e1)


def _cap_faces(vertices, kept, n, d, keep):
    """Section qui referme le côté gardé : les arêtes laissées seules par la
    coupe, chaînées en anneaux, doivent être DANS le plan ; chaque anneau
    extérieur et ses trous sont triangulés sans point ajouté
    (`_triangulate_polygon`), et chaque face orientée vers l'extérieur du
    côté gardé (normale −keep·n). Lève SceneError si le côté ne se referme
    pas dans le plan."""
    directed = set()
    for a, b, c, _src in kept:
        for u, v in ((a, b), (b, c), (c, a)):
            if (u, v) in directed:
                raise SceneError("maillage non manifold au droit de la coupe")
            directed.add((u, v))
    boundary = [(u, v) for (u, v) in directed if (v, u) not in directed]
    if not boundary:
        return []
    Vn = np.asarray(vertices, dtype=float)
    for u, v in boundary:
        if abs(Vn[u] @ n - d) > 10 * PLANE_TOL_M or abs(Vn[v] @ n - d) > 10 * PLANE_TOL_M:
            raise SceneError("le volume ne se referme pas dans le plan du nu")
    nxt = {}
    for u, v in boundary:
        if u in nxt:
            raise SceneError("section pincée (un sommet porte deux contours)")
        nxt[u] = v
    loops, seen = [], set()
    for start in nxt:
        if start in seen:
            continue
        loop, cur = [], start
        while cur not in seen:
            seen.add(cur)
            loop.append(cur)
            cur = nxt.get(cur)
            if cur is None:
                raise SceneError("section ouverte")
        if cur != start:
            raise SceneError("section en boucles entremêlées")
        loops.append(loop)
    e1, e2 = _plane_basis(n)
    rings2d = [[(float(Vn[i] @ e1), float(Vn[i] @ e2)) for i in loop] for loop in loops]
    polys = [sg.Polygon(r) for r in rings2d]
    if any(not p.is_valid or p.area <= 1e-9 for p in polys):
        raise SceneError("section invalide (contour qui se recoupe)")
    depth = [sum(1 for j, q in enumerate(polys) if j != i and q.contains(p.representative_point()))
             for i, p in enumerate(polys)]
    outward = -keep * n
    caps = []
    for i, poly in enumerate(polys):
        if depth[i] % 2:
            continue
        holes = [j for j, q in enumerate(polys)
                 if depth[j] == depth[i] + 1 and poly.contains(q.representative_point())]
        rings = [rings2d[i]] + [rings2d[j] for j in holes]
        index = list(loops[i]) + [k for j in holes for k in loops[j]]
        _v, tris = _triangulate_polygon(rings)
        for t in tris:
            a, b, c = (index[int(k)] for k in t)
            if np.cross(Vn[b] - Vn[a], Vn[c] - Vn[a]) @ outward < 0:
                b, c = c, b
            caps.append((a, b, c))
    return caps


def _closed_single(vertices, faces):
    """(clos, nombre de morceaux, volume) d'un ensemble de faces."""
    import trimesh

    mesh = trimesh.Trimesh(np.asarray(vertices, dtype=float), np.asarray(faces, dtype=np.int64), process=False)
    closed = bool(mesh.is_watertight and mesh.is_winding_consistent)
    components = trimesh.graph.connected_components(mesh.face_adjacency, nodes=np.arange(len(faces)))
    return closed, len(components), float(mesh.volume) if closed else None


def _thin_groups(faces, thin, partners):
    """Parties minces : chaque triangle mince avec son vis-à-vis, et les
    triangles minces voisins par une arête, réunis (union-find)."""
    nodes = set(thin) | {partners[i] for i in thin if partners[i] is not None}
    parent = {i: i for i in nodes}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj

    for i in thin:
        if partners[i] is not None:
            union(i, partners[i])
    edges = {}
    for i in nodes:
        a, b, c = faces[i]
        for u, v in ((a, b), (b, c), (c, a)):
            edges.setdefault((min(u, v), max(u, v)), []).append(i)
    for owners in edges.values():
        for j in owners[1:]:
            union(owners[0], j)
    groups = {}
    for i in nodes:
        groups.setdefault(find(i), set()).add(i)
    return list(groups.values())


def _nu_plane(vertices, faces, geom, group):
    """Plan du nu d'où la partie dépasse : celui d'une face VOISINE de la
    partie (hors partie, par une arête) qui laisse toute la partie de son
    côté extérieur — le mur pour une casquette fondue, le toit pour un
    acrotère. Parmi plusieurs, celui que portent le plus de faces voisines
    (en aire). Rend (n, d, indice de la face) ou None."""
    edges = {}
    for i, (a, b, c) in enumerate(faces):
        for u, v in ((a, b), (b, c), (c, a)):
            edges.setdefault((min(u, v), max(u, v)), []).append(i)
    neighbours = set()
    for i in group:
        a, b, c = faces[i]
        for u, v in ((a, b), (b, c), (c, a)):
            neighbours.update(j for j in edges[(min(u, v), max(u, v))] if j not in group)
    Vn = np.asarray(vertices, dtype=float)
    points = Vn[sorted({k for i in group for k in faces[i]})]
    candidates = {}
    for j in neighbours:
        n = np.asarray(geom[j]['normal'], dtype=float)
        d = float(n @ Vn[faces[j][0]])
        s = points @ n - d
        if s.min() < -1e-3 or s.max() < 0.05:
            continue
        key = (tuple(np.round(n, 3)), round(d, 2))
        entry = candidates.setdefault(key, [n, d, 0.0, j])
        entry[2] += geom[j]['area']
    if not candidates:
        return None
    n, d, _area, j = max(candidates.values(), key=lambda e: e[2])
    return n, d, j


def _cut_part(vertices, heated, geom, plane, max_volume, index):
    """Coupe au plan du nu : (sommets, triangles chauffés, triangles de
    l'appendice) — ou SceneError, sans rien modifier, si l'un des deux
    côtés ne se referme pas, si le volume chauffé se coupe en plusieurs
    morceaux, ou si le morceau séparé n'est pas la seule partie mince."""
    from . import geometry

    n, d, nu_face = plane
    vertices = [list(v) for v in vertices]
    faces = [t['v'] for t in heated]
    cache = {}
    inner = _clip_to_plane(vertices, faces, n, d, -1, cache)
    outer = _clip_to_plane(vertices, faces, n, d, +1, cache)
    inner_caps = _cap_faces(vertices, inner, n, d, -1)
    outer_caps = _cap_faces(vertices, outer, n, d, +1)
    inner_faces = [f[:3] for f in inner] + inner_caps
    outer_faces = [f[:3] for f in outer] + outer_caps
    if not outer_faces or not inner_faces:
        raise SceneError("la coupe ne sépare rien")
    closed, pieces, _volume = _closed_single(vertices, inner_faces)
    if not closed or pieces != 1:
        raise SceneError("le volume chauffé ne se referme pas d'un seul tenant après la coupe")
    closed, pieces, volume = _closed_single(vertices, outer_faces)
    if not closed or pieces != 1:
        raise SceneError("le plan du nu emporte plusieurs morceaux, ou un morceau ouvert")
    if volume is None or volume > max_volume:
        raise SceneError(f"le plan du nu emporte {volume or 0:.1f} m³, bien plus que la partie mince")
    nu = heated[nu_face]
    new_heated = [{**heated[src], 'v': [a, b, c]} for a, b, c, src in inner]
    new_heated += [{**nu, 'v': list(cap)} for cap in inner_caps]
    appendage = [{'v': list(f), 'group': f'appendice_{index}', 'boundary': 'appendage',
                  'paroi_model_id': None, 'shading_profile_id': None} for f in outer_faces]
    try:
        geometry.compute_envelope_geometry(vertices, new_heated + appendage)
    except geometry.GeometryError as exc:
        raise SceneError(f"la coupe produit des triangles dégénérés ({exc})") from exc
    return vertices, new_heated, appendage


def separate_thin(vertices, triangles, e_min=E_MIN_M, returned_points=(), first_index=1,
                  max_parts=SEPARATION_MAX_PARTS):
    """D31, niveau 2 : ce que l'épaisseur par rayons trouve encore mince dans
    le volume chauffé est **séparé d'office** au plan du nu et signalé.

    Pour chaque partie (triangles minces, leurs vis-à-vis, et leurs voisins
    minces) : plan du nu (`_nu_plane`), coupe des deux côtés, sections
    refermées, contrôles (`_cut_part`). La partie devient un solide clos
    `appendice_<n>` ; le volume chauffé la perd, et sa section prend le
    groupe de la face du nu (le mur, le toit). Une partie sans nu plan, ou
    dont la coupe ne passe pas les contrôles, est **refusée en le disant**
    et reste dans le volume chauffé. Une partie rendue par l'utilisateur
    (`returned_points`, retrouvée par position) n'est pas coupée.

    Rend (vertices, triangles, {'parts', 'given_back', 'refused'}). Les
    appendices déjà présents sont gardés tels quels. Module pur."""
    from . import geometry, shadow

    vertices = [list(v) for v in vertices]
    heated = [dict(t) for t in triangles if not _is_appendage_tri(t)]
    others = [dict(t) for t in triangles if _is_appendage_tri(t)]
    report = {'parts': [], 'given_back': [], 'refused': []}
    seen = set()
    index = first_index
    for _ in range(4 * max_parts):
        if len(report['parts']) >= max_parts:
            break
        geom = geometry.compute_envelope_geometry(vertices, heated)
        thickness, partners = shadow.local_thickness({'vertices': vertices, 'triangles': geom}, e_min,
                                                     with_partners=True)
        thin = [i for i, t in enumerate(thickness) if t is not None]
        if not thin:
            break
        faces = [t['v'] for t in heated]
        progressed = False
        for group in sorted(_thin_groups(faces, thin, partners), key=len, reverse=True):
            areas = np.array([geom[i]['area'] for i in group])
            centers = np.array([np.mean([vertices[k] for k in faces[i]], axis=0) for i in group])
            center = (centers * areas[:, None]).sum(axis=0) / areas.sum()
            signature = tuple(round(float(c), 1) for c in center)
            if signature in seen:
                continue
            seen.add(signature)
            entry = {
                'kind': 'mince', 'level': 2, 'threshold': 'e_min',
                'point': [round(float(center[0]), 2), round(float(center[1]), 2)],
                'z_m': round(float(center[2]), 2),
                # Une face de la partie : la moitié des faces mesurées.
                'area_m2': round(float(areas.sum()) / 2.0, 2),
                'width_m': round(float(np.median([thickness[i] for i in group if thickness[i] is not None])), 2),
            }
            if any(math.dist(entry['point'], p) <= RETURN_MATCH_M for p in returned_points or ()):
                report['given_back'].append({**entry, 'reason': 'utilisateur'})
                continue
            plane = _nu_plane(vertices, faces, geom, group)
            if plane is None:
                report['refused'].append({**entry, 'reason': "aucun nu plan : la partie ne dépasse d'aucune face"})
                continue
            max_volume = SEPARATION_VOLUME_MARGIN * entry['area_m2'] * e_min
            try:
                vertices, heated, appendage = _cut_part(vertices, heated, geom, plane, max_volume, index)
            except SceneError as exc:
                report['refused'].append({**entry, 'reason': str(exc)})
                continue
            others.extend(appendage)
            report['parts'].append({**entry, 'index': index})
            index += 1
            progressed = True
            break   # les indices ont changé : on remesure
        if not progressed:
            break
    # Sommets inutilisés (faces coupées) retirés, indices renumérotés.
    out = heated + others
    used = sorted({k for t in out for k in t['v']})
    remap = {old: new for new, old in enumerate(used)}
    return ([vertices[k] for k in used],
            [{**t, 'v': [remap[k] for k in t['v']]} for t in out],
            report)


# ── Contrôle d'une enveloppe ───────────────────────────────────────────────────

def envelope_report(vertices, triangles):
    """Fermeture, volume et aires par famille d'une enveloppe de bâtiment.

    `closed` : chaque arête est partagée par exactement deux triangles et les
    normales sont cohérentes (trimesh). Le volume n'a de sens que si
    l'enveloppe est close ; il est None sinon.

    Lot 12 (D24) : fermeture et volume portent sur le seul VOLUME CHAUFFÉ.
    Un appendice — triangle `boundary = 'appendage'` ou groupe
    `appendice_<n>` — n'y entre pas : il peut être une surface ouverte, ou un
    solide clos accolé, sans rien changer à l'un ni à l'autre. Son aire est
    rendue à part (`areas_m2.appendice`, `n_appendage_triangles`)."""
    import trimesh

    from . import geometry

    def is_appendage(tri):
        return tri.get('boundary') == 'appendage' or (tri.get('group') or '').startswith('appendice_')

    heated = [t for t in triangles if not is_appendage(t)]
    if not heated:
        raise geometry.GeometryError("Aucun triangle de volume chauffé : l'enveloppe n'est faite que d'appendices.")
    mesh = trimesh.Trimesh(
        vertices=np.asarray(vertices, dtype=float),
        faces=np.asarray([t['v'] for t in heated], dtype=np.int64),
        process=False,
    )
    closed = bool(mesh.is_watertight and mesh.is_winding_consistent)
    volume = float(mesh.volume) if closed else None
    # `vitrage` : baies insérées au lot 3 ; `mur` est alors la partie opaque.
    areas = {'mur': 0.0, 'mur_mitoyen': 0.0, 'vitrage': 0.0, 'toiture': 0.0, 'sol': 0.0, 'appendice': 0.0}
    for tri, geom in zip(triangles, geometry.compute_envelope_geometry(vertices, triangles)):
        group = tri.get('group') or ''
        if is_appendage(tri):
            areas['appendice'] += geom['area']
        elif group.startswith('mur_'):
            areas['mur_mitoyen' if group.endswith('_mitoyen') else 'mur'] += geom['area']
        elif group.startswith('vitrage_'):
            areas['vitrage'] += geom['area']
        elif group.startswith('toiture'):
            areas['toiture'] += geom['area']
        elif group == 'sol':
            areas['sol'] += geom['area']
    return {
        'closed': closed,
        'volume_m3': round(volume, 1) if volume is not None else None,
        'n_triangles': len(triangles),
        'n_appendage_triangles': len(triangles) - len(heated),
        'n_vertices': len(vertices),
        'areas_m2': {k: round(v, 1) for k, v in areas.items()},
        'walls': len({t['group'] for t in triangles if (t.get('group') or '').startswith('mur_')}),
    }
