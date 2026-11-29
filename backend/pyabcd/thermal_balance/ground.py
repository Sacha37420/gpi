"""Le sol modélisé (lot 11) : colonne 1D, couplages ISO 13370, vide sanitaire.

Module pur (aucun modèle Django, aucun réseau). Quatre responsabilités :

- **la colonne de sol** (`simulate_column`, D19) : une colonne 1D de 10 m au
  droit du bâtiment, pilotée par la température d'air de la série (échange en
  surface par h, **sans solaire** — le sol au droit d'un bâtiment est
  largement à son ombre, et un bilan de surface complet serait de la fausse
  précision), fond tenu à la moyenne annuelle de la série. Le **régime
  périodique** s'obtient en répétant l'année (au plus `MAX_LOOPS` tours)
  jusqu'à ce que le profil de fin retrouve celui du début à `TOL_K` près :
  sans cela, le premier hiver hériterait d'un sol inventé ;
- **le terre-plein** (`slab_geometry`, `slab_coupling`, D20) : la résistance
  de terre stationnaire ISO 13370 (B′, λ, épaisseur équivalente d_t) — la
  part « terre » seule, les couches du plancher étant déjà maillées par le
  solveur — et la **profondeur de couplage z_eff**, dérivée (pas choisie au
  jugé) : l'amplitude annuelle du flux de notre modèle, U₀·A·e^(−z_eff/δ),
  est égalée au terme périodique extérieur ISO H_pe, d'où
  z_eff = δ·ln(U₀·A/H_pe). La moyenne colle d'office (la colonne tend vers
  la moyenne de l'air en profondeur), l'amplitude colle par construction, et
  le déphasage z_eff/δ (≈ un mois pour z_eff ≈ 1,5 m) est celui qu'ISO
  attribue au terme extérieur. `measure_ground.py` vérifie l'accord mensuel ;
- **le mur enterré** (`wall_lateral_resistance`, D22) : par triangle, une
  résistance de terre en quart de boucle vers la surface,
  R(z) = R_min + (π/2)·z/λ — c'est l'intégrande dont la moyenne sur la
  hauteur enterrée redonne le U de mur de sous-sol ISO 13370 — vers la
  température de la colonne à la profondeur **du triangle** ;
- **le vide sanitaire** (`crawl_conductances`, `crawl_equivalent`, D21) : un
  nœud d'air sans capacité **éliminé statiquement** — une élimination
  exacte, pas une approximation — d'où une conductance équivalente constante
  (le taux de ventilation est constant) et une température équivalente
  horaire, appliquées à la face extérieure du plancher.
"""
import math

import numpy as np
import scipy.linalg

# ── Catalogue de sols (D19, arbitré : catalogue fermé ISO 13370) ───────────────

# λ en W/(m·K), ρc en J/(m³·K) — valeurs ISO 13370, indicatives, même statut
# que le catalogue de parois. « Sans information » reprend sables/graviers,
# la valeur par défaut de la norme.
SOIL_TYPES = {
    'argiles_limons': {'label': "Argiles et limons", 'lam': 1.5, 'rho_c': 3.0e6},
    'sables_graviers': {'label': "Sables et graviers", 'lam': 2.0, 'rho_c': 2.0e6},
    'roche': {'label': "Roche homogène", 'lam': 3.5, 'rho_c': 2.0e6},
    'inconnu': {'label': "Sans information", 'lam': 2.0, 'rho_c': 2.0e6},
}
DEFAULT_SOIL = 'inconnu'

# ── Colonne ────────────────────────────────────────────────────────────────────

# Profondeurs des nœuds (m) : maille croissante — fine en surface où l'onde
# journalière vit, lâche au fond où il ne reste que l'annuelle. 10 m : l'onde
# annuelle y est amortie à moins de 2 % pour les diffusivités du catalogue.
NODE_DEPTHS_M = (0.0, 0.05, 0.10, 0.15, 0.20, 0.30, 0.40, 0.50, 0.70, 1.0,
                 1.4, 2.0, 2.8, 4.0, 5.5, 7.5, 10.0)

# Profondeurs du compte rendu (graphique de la page Calcul, D19 arbitré :
# courbes par profondeur ; la grille complète reste stockée).
REPORT_DEPTHS_M = (0.0, 0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 5.0, 10.0)

H_SURFACE_W_M2K = 22.0      # même convention que h_e du module (D8)
DT_SECONDS = 3600.0
YEAR_SECONDS = 365.0 * 24.0 * 3600.0
MAX_LOOPS = 5
TOL_K = 0.05

# ── ISO 13370 — constantes des couplages ───────────────────────────────────────

R_SI_FLOOR = 0.17           # ISO 6946, flux descendant
R_SE = 0.04
# Épaisseur de mur au niveau du sol, qui entre dans l'épaisseur équivalente
# d_t = w + λ(Rsi + Rf + Rse). Forfait assumé : elle n'est connue nulle part.
W_WALL_M = 0.30
# Plancher de la résistance de terre : la part « terre » ne descend jamais à
# zéro, même pour un très grand B′ (contact imparfait, constriction).
R_GROUND_MIN = 0.10
# Phase du terme périodique extérieur (D20, corrigée après la première
# recette du 2026-10-07) : ISO 13370 place ce terme à ENVIRON UN MOIS de
# retard sur l'air, quel que soit le bâtiment — il est dominé par le
# périmètre proche de la surface. Une profondeur de lecture unique calait
# l'amplitude mais emportait une phase z/δ (~3 mois à 5 m : grande dalle
# isolée HORS CRITÈRE à 19,8 %). D'où la séparation : la MOYENNE vient de la
# colonne, le terme PÉRIODIQUE se lit à z_p = δ·(2π/12) — un mois de
# déphasage exactement — et son amplitude est recalée sur H_pe par un gain
# explicite (voir `slab_coupling`/`slab_boundary_series`).
Z_PERIODIC_FACTOR = math.pi / 6.0
# Garde-fou du gain : ~1 pour une petite maison, <1 pour une grande dalle ;
# au-delà de 1,5 quelque chose cloche dans les entrées.
GAIN_MAX = 1.5
# B′ quand le périmètre exposé est nul (bâtiment entièrement mitoyen) : le
# plancher ne « voit » la surface nulle part, couplage profond.
B_PRIME_CAP_M = 100.0

# Vide sanitaire (D21) : coefficient surfacique plancher → air du vide (flux
# descendant, ISO 6946) et capacité volumique de l'air (comme g_vent).
H_FLOOR_TO_CRAWL = 5.9
AIR_WH_M3K = 0.34


class GroundError(ValueError):
    """Entrée refusée ou calcul impossible, avec un message lisible."""


def soil_properties(soil_type):
    """(λ, ρc, libellé) d'un type du catalogue. Lève GroundError sinon."""
    soil = SOIL_TYPES.get(soil_type or DEFAULT_SOIL)
    if soil is None:
        raise GroundError(
            f"Type de sol inconnu : « {soil_type} » (admis : {', '.join(SOIL_TYPES)})."
        )
    return soil['lam'], soil['rho_c'], soil['label']


def annual_delta_m(lam, rho_c):
    """Profondeur de pénétration de l'onde ANNUELLE : δ = √(2α/ω). C'est elle
    qui fixe l'amortissement e^(−z/δ) et le déphasage z/δ (en radians d'année)
    de la température du sol — ~3,2 m pour λ = 2, ρc = 2 MJ/(m³·K)."""
    omega = 2.0 * math.pi / YEAR_SECONDS
    alpha = lam / rho_c
    return math.sqrt(2.0 * alpha / omega)


def simulate_column(t_ext_series, soil_type=DEFAULT_SOIL, h_surface=H_SURFACE_W_M2K,
                    node_depths=NODE_DEPTHS_M, max_loops=MAX_LOOPS, tol_k=TOL_K):
    """La colonne de sol au droit du bâtiment (D19).

    t_ext_series : températures d'air horaires de la série PRÉPARÉE (heures
    comblées comprises) — la colonne et le bâtiment voient le même air.

    Schéma : Euler implicite au pas horaire, (C/Δt + K)·T₊ = C/Δt·T + F, le
    même que les parois — la matrice (17 nœuds, tridiagonale + conditions)
    est factorisée une fois (LU dense) et resservie à chaque heure. Surface :
    Robin h_surface vers T_ext, sans solaire (D19 arbitré). Fond : Dirichlet
    à la moyenne de la série (le sol profond est la moyenne du climat).

    Rend {'node_depths_m', 'temps_c' (n_heures × n_nœuds, la dernière année
    jouée), 'soil', 'soil_label', 'lam', 'rho_c', 't_mean_c', 'delta_m',
    'loops', 'converged'}. `converged` faux est un résultat à rapporter, pas
    une panne : la dernière année jouée reste la meilleure estimation."""
    temps_ext = np.asarray([float(t) for t in t_ext_series], dtype=float)
    if temps_ext.size == 0:
        raise GroundError("Série de températures vide : la colonne de sol n'a rien à intégrer.")
    lam, rho_c, label = soil_properties(soil_type)
    depths = np.asarray(node_depths, dtype=float)
    n = depths.size
    t_mean = float(temps_ext.mean())

    # Assemblage 1D : conductances λ/dx entre nœuds voisins, capacités
    # concentrées ρc·dx/2 de part et d'autre — même discrétisation que les
    # parois (solver._assemble_kc), réécrite ici sur les profondeurs réelles.
    K = np.zeros((n, n))
    C = np.zeros(n)
    for i in range(n - 1):
        dx = depths[i + 1] - depths[i]
        k = lam / dx
        K[i, i] += k
        K[i, i + 1] -= k
        K[i + 1, i] -= k
        K[i + 1, i + 1] += k
        cap = rho_c * dx / 2.0
        C[i] += cap
        C[i + 1] += cap
    K[0, 0] += h_surface

    A = K + np.diag(C / DT_SECONDS)
    # Fond en Dirichlet : la dernière ligne devient T = t_mean.
    A[n - 1, :] = 0.0
    A[n - 1, n - 1] = 1.0
    lu = scipy.linalg.lu_factor(A)

    c_dt = C / DT_SECONDS
    T = np.full(n, t_mean)
    temps = np.empty((temps_ext.size, n))
    loops = 0
    converged = False
    for loop in range(max_loops):
        loops = loop + 1
        start = T.copy()
        for h in range(temps_ext.size):
            b = c_dt * T
            b[0] += h_surface * temps_ext[h]
            b[n - 1] = t_mean
            T = scipy.linalg.lu_solve(lu, b)
            temps[h] = T
        if float(np.max(np.abs(T - start))) < tol_k:
            converged = True
            break

    return {
        'node_depths_m': [float(d) for d in depths],
        'temps_c': temps,
        'soil': soil_type or DEFAULT_SOIL,
        'soil_label': label,
        'lam': lam,
        'rho_c': rho_c,
        't_mean_c': round(t_mean, 2),
        'delta_m': round(annual_delta_m(lam, rho_c), 3),
        'loops': loops,
        'converged': converged,
    }


def _interp_weights(node_depths, depth):
    """(i, fraction) tels que T(depth) = (1−f)·T[i] + f·T[i+1], borné aux
    extrémités de la colonne."""
    depths = list(node_depths)
    if depth <= depths[0]:
        return 0, 0.0
    if depth >= depths[-1]:
        return len(depths) - 2, 1.0
    for i in range(len(depths) - 1):
        if depth <= depths[i + 1]:
            return i, (depth - depths[i]) / (depths[i + 1] - depths[i])
    return len(depths) - 2, 1.0


def temperature_at(column, depth_m):
    """Température horaire de la colonne à une profondeur (ndarray, n_heures)."""
    i, f = _interp_weights(column['node_depths_m'], float(depth_m))
    temps = column['temps_c']
    return temps[:, i] * (1.0 - f) + temps[:, i + 1] * f


def daily_grid(column, depths=REPORT_DEPTHS_M):
    """La grille du graphique (D19, courbes par profondeur) : moyennes
    journalières à chaque profondeur du compte rendu. Les heures d'un jour
    incomplet en fin de série sont versées au dernier jour."""
    n_hours = column['temps_c'].shape[0]
    n_days = max(1, math.ceil(n_hours / 24.0))
    day_of_hour = np.minimum(np.arange(n_hours) // 24, n_days - 1)
    counts = np.bincount(day_of_hour, minlength=n_days)
    out = []
    for depth in depths:
        hourly = temperature_at(column, depth)
        sums = np.bincount(day_of_hour, weights=hourly, minlength=n_days)
        out.append([round(float(s / c), 2) for s, c in zip(sums, counts)])
    return {'depths_m': [float(d) for d in depths], 'days': int(n_days), 't_c': out}


# ── Terre-plein (D20) ──────────────────────────────────────────────────────────

def _edge_length(vertices, i, j):
    a, b = vertices[i], vertices[j]
    return math.dist(a, b)


def slab_geometry(vertices, triangles):
    """Aire du plancher, périmètre, périmètre EXPOSÉ (hors murs mitoyens) et
    B′ = A/(0,5·P_exposé) — ISO 13370, le périmètre qui compte est celui où
    la chaleur peut rejoindre la surface.

    Lu sur l'enveloppe fermée : une arête partagée entre un triangle `sol` et
    un triangle `mur_*` est une arête de périmètre ; elle est exposée si le
    mur n'est pas mitoyen. Les aires sont celles déjà calculées par la
    géométrie (`compute_envelope_geometry`)."""
    area = 0.0
    edge_groups = {}
    for tri in triangles:
        group = tri.get('group') or ''
        if group == 'sol':
            area += float(tri['area'])
        v = tri['v']
        for a, b in ((v[0], v[1]), (v[1], v[2]), (v[2], v[0])):
            key = (a, b) if a < b else (b, a)
            edge_groups.setdefault(key, []).append(group)
    perimeter = 0.0
    exposed = 0.0
    for (a, b), groups in edge_groups.items():
        if 'sol' not in groups:
            continue
        walls = [g for g in groups if g.startswith('mur_')]
        if not walls:
            continue
        length = _edge_length(vertices, a, b)
        perimeter += length
        if not any(g.endswith('_mitoyen') for g in walls):
            exposed += length
    b_prime = area / (0.5 * exposed) if exposed > 1e-6 else B_PRIME_CAP_M
    return {
        'area_m2': round(area, 2),
        'perimeter_m': round(perimeter, 2),
        'exposed_perimeter_m': round(exposed, 2),
        'b_prime_m': round(min(b_prime, B_PRIME_CAP_M), 2),
    }


def iso_slab_u0(b_prime, lam, d_t):
    """Coefficient U stationnaire d'un plancher sur terre-plein, ISO 13370
    (résistances superficielles et plancher inclus via d_t)."""
    if d_t < b_prime:
        return 2.0 * lam / (math.pi * b_prime + d_t) * math.log(math.pi * b_prime / d_t + 1.0)
    return lam / (0.457 * b_prime + d_t)


def slab_coupling(geometry, lam, delta_m, r_floor, extra_depth_m=0.0):
    """Le couplage d'un plancher à la colonne (D20, corrigée le 2026-10-07).

    geometry : `slab_geometry`. r_floor : résistance des couches du plancher
    (Σ e/λ du modèle) — DÉJÀ maillées par le solveur : elles entrent dans
    d_t pour les formules ISO mais sont RETIRÉES de la résistance rendue,
    pour ne pas les compter deux fois. extra_depth_m : profondeur du plancher
    sous la surface (bâtiment enterré) — ISO l'ajoute pour moitié à
    l'épaisseur équivalente, et la lecture descend d'autant.

    La température de bord (voir `slab_boundary_series`) sépare moyenne et
    terme périodique : lecture de la colonne à z_eff = δ·π/6 (+ profondeur du
    plancher) — la PHASE d'un mois qu'ISO attribue au terme extérieur —
    et amplitude recalée sur H_pe par `gain` = (H_pe/(U₀A))·e^{z_eff/δ},
    borné à GAIN_MAX ; H_pe nul (bâtiment entièrement mitoyen) donne un
    gain nul, donc une température de bord constante à la moyenne.

    Rend {'d_t_m', 'u0_w_m2k', 'r_ground_m2k_w', 'h_w_m2k', 'h_pe_w_k',
    'z_eff_m', 'gain'}."""
    area = geometry['area_m2']
    exposed_p = geometry['exposed_perimeter_m']
    b_prime = geometry['b_prime_m']
    d_t = W_WALL_M + lam * (R_SI_FLOOR + r_floor + R_SE) + 0.5 * extra_depth_m
    u0 = iso_slab_u0(b_prime, lam, d_t)
    r_ground = max(R_GROUND_MIN, 1.0 / u0 - (R_SI_FLOOR + r_floor + R_SE))
    h_pe = 0.37 * exposed_p * lam * math.log(delta_m / d_t + 1.0) if exposed_p > 1e-6 else 0.0
    z_eff = Z_PERIODIC_FACTOR * delta_m + max(0.0, extra_depth_m)
    z_eff = min(z_eff, NODE_DEPTHS_M[-1])
    if h_pe > 1e-9 and u0 * area > 1e-9:
        gain = min(GAIN_MAX, (h_pe / (u0 * area)) * math.exp(z_eff / delta_m))
    else:
        gain = 0.0
    return {
        'd_t_m': round(d_t, 3),
        'u0_w_m2k': round(u0, 4),
        'r_ground_m2k_w': round(r_ground, 3),
        'h_w_m2k': round(1.0 / r_ground, 4),
        'h_pe_w_k': round(h_pe, 2),
        'z_eff_m': round(z_eff, 2),
        'gain': round(gain, 4),
    }


def slab_boundary_series(column, coupling):
    """Température de bord horaire d'un plancher (D20 corrigée) : la moyenne
    de la colonne à z_eff, plus le terme périodique lu à la même profondeur
    (phase ISO ~1 mois), recalé en amplitude sur H_pe par `gain`."""
    base = temperature_at(column, coupling['z_eff_m'])
    mean = float(base.mean())
    return mean + coupling['gain'] * (base - mean)


# ── Mur enterré (D22) ──────────────────────────────────────────────────────────

def wall_lateral_resistance(depth_m, lam):
    """Résistance de terre d'un point de mur enterré à la profondeur z : le
    chemin en quart de boucle vers la surface, R(z) = R_min + (π/2)·z/λ.
    C'est l'intégrande dont la moyenne sur la hauteur enterrée redonne le U
    de mur de sous-sol ISO 13370 — ici chaque triangle prend la sienne, et la
    température de la colonne à SA profondeur."""
    return R_GROUND_MIN + (math.pi / 2.0) * max(0.0, float(depth_m)) / lam


# ── Vide sanitaire (D21) ───────────────────────────────────────────────────────

def crawl_conductances(geometry, height_m, vent_vol_h, u_wall, lam, delta_m):
    """Les trois conductances du vide (W/K), et le couplage de son sol.

    - ventilation : 0,34 · n · V, V = aire × hauteur — taux saisi (D21
      arbitré), vers T_ext ;
    - murets : U_muret × périmètre exposé × hauteur, vers T_ext ;
    - sol du vide : un terre-plein NU (r_floor = 0) sous le vide, dont la
      température de bord vient de `slab_boundary_series` (même séparation
      moyenne/périodique que le terre-plein).

    Rend {'g_vent_w_k', 'g_wall_w_k', 'g_soil_w_k', 'z_eff_m', 'volume_m3',
    'soil_coupling'}."""
    area = geometry['area_m2']
    volume = area * height_m
    g_vent = AIR_WH_M3K * vent_vol_h * volume
    g_wall = u_wall * geometry['exposed_perimeter_m'] * height_m
    soil = slab_coupling(geometry, lam, delta_m, r_floor=0.0)
    g_soil = soil['h_w_m2k'] * area
    return {
        'g_vent_w_k': round(g_vent, 2),
        'g_wall_w_k': round(g_wall, 2),
        'g_soil_w_k': round(g_soil, 2),
        'z_eff_m': soil['z_eff_m'],
        'volume_m3': round(volume, 1),
        'soil_coupling': soil,
    }


def crawl_equivalent(t_ext, t_soil, conductances, area_m2, h_floor=H_FLOOR_TO_CRAWL):
    """Élimination statique du nœud du vide (D21) — exacte, le nœud n'a pas
    de capacité : le plancher voit une conductance ÉQUIVALENTE constante et
    une température équivalente horaire.

    T_vide = (G_vent·T_ext + G_mur·T_ext + G_sol·T_sol + h·A·T_plancher) / ΣG
    s'élimine en série : h_eq = h·G_autres / (h·A + G_autres) (par m²), et
    T_eq = ((G_vent + G_mur)·T_ext + G_sol·T_sol) / G_autres. h_eq est
    constante parce que le taux de ventilation l'est — aucune factorisation
    supplémentaire côté solveur.

    Rend (h_eq_w_m2k, t_eq ndarray n_heures)."""
    g_vent = conductances['g_vent_w_k']
    g_wall = conductances['g_wall_w_k']
    g_soil = conductances['g_soil_w_k']
    g_other = g_vent + g_wall + g_soil
    t_ext = np.asarray(t_ext, dtype=float)
    t_soil = np.asarray(t_soil, dtype=float)
    if g_other <= 1e-9:
        # Vide parfaitement clos et non ventilé : le plancher ne voit rien.
        return 0.0, t_ext * 0.0
    t_eq = ((g_vent + g_wall) * t_ext + g_soil * t_soil) / g_other
    h_area = h_floor * area_m2
    h_eq = (h_area * g_other / (h_area + g_other)) / area_m2
    return round(float(h_eq), 4), t_eq
