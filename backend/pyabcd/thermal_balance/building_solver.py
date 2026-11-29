"""Solveur thermique 3D — généralisation de solver.py à un bâtiment entier.

Chaque triangle de l'enveloppe est sa propre paroi 1D (mêmes matrices K/C par
unité de surface que solver.py, réutilisées telles quelles), mais tous les
triangles couplent leur dernier nœud au MÊME nœud d'air intérieur — pondéré
par l'aire de chaque triangle (une paroi deux fois plus grande transporte
deux fois plus de flux). Le système global est donc en unités ABSOLUES
(W/K, J/K, W), pas par m² comme dans solver.py : chaque bloc par-triangle
(K, C, et les termes de Robin déjà dedans) est multiplié par son aire avant
insertion dans le système global.

Nombre de triangles pouvant monter à quelques milliers, le système global
(quelques milliers à dizaines de milliers de degrés de liberté, mais
extrêmement creux — chaque triangle n'est couplé qu'à lui-même et au nœud
d'air partagé) est résolu en creux (scipy.sparse), avec factorisation LU en
principe une seule fois — les matrices ne changent pas d'une heure à l'autre
dans le cas de base, seul le second membre change. Deux paramètres, s'ils
varient dans le temps, entrent néanmoins dans la matrice elle-même plutôt que
dans le seul second membre : g_vent (Lot Q, jusqu'à 24 valeurs via un planning
horaire) et h_e (Lot R, jusqu'à quelques dizaines de valeurs via le vent réel)
— la factorisation est alors refaite une fois PAR COMBINAISON DISTINCTE des
deux réellement rencontrée, jamais par heure simulée (voir _factorize_for).

Rayonnement solaire : chaque triangle a sa propre orientation (tilt_deg,
azimuth_deg, normal — calculés par api.geometry à l'import) et sa propre
visibilité solaire précalculée (api.shadow, Lot C) — contrairement à
solver.py où theta_i/h_s étaient donnés directement par ligne météo, ici la
météo ne fournit que la position du soleil (azimuth, élévation) et chaque
triangle calcule son propre cos(theta_i) = normal · direction_soleil.

Extensions de pyabcd (lot 5 du module « Bilan thermique »), toutes neutres
par défaut — un appel qui ne les emploie pas rend exactement ce qu'il rendait :

- `direct_factor` par triangle (D3, défaut 1) : multiplie le rayonnement
  direct avant le cosinus d'incidence ; le diffus et le réfléchi par le sol
  restent entiers ;
- `boundary == 'adiabatic'` (D6, murs mitoyens) : aucune conductance côté
  extérieur, aucun rayonnement, aucun cadre. La paroi garde son inertie, qui
  n'échange qu'avec l'air intérieur ;
- flux par triangle (payload `triangle_flux`) : énergie nette par poste et
  par triangle, et, par saison (`weather[h].season`), énergie sortante et
  entrante ;
- second membre et flux de surface calculés en bloc pour tous les triangles
  (numpy) et non plus par une boucle Python par triangle et par heure — sur
  un an d'heures et quelques milliers de triangles, la boucle coûtait
  plusieurs minutes par passe ;
- `boundary == 'appendage'` (lot 12, D24/D25 — débord, casquette, balcon,
  lame) : un triangle de la forme qui ne borde PAS le volume chauffé. Ses
  DEUX faces sont extérieures : la face avant comme un triangle ordinaire,
  la face arrière (dernier nœud du maillage multicouche) couplée à T_ext par
  h_e et recevant son propre rayonnement, selon la normale opposée. Aucun
  lien avec le nœud d'air — ni h_i, ni solaire transmis, ni cadre, ni volet,
  ni `direct_factor` : il chauffe, sa température est calculée, et rien n'en
  revient à l'intérieur. Il ombre comme tout triangle du bâtiment (il est
  dans le maillage occultant). Négligés (D24) : l'échange de grande
  longueur d'onde avec la façade qu'il surplombe et le solaire qu'il
  réfléchit vers elle.
"""

import math

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

from . import solver as wall_solver
from . import shadow
from .ground import _interp_weights as _ground_interp_weights

DT_SECONDS = 3600.0
# Porté de 60 000 à 240 000 au lot 10 de pyabcd, avec le plafond de triangles
# (simulation.MAX_TRIANGLES, 5 000 → 20 000, soit ~12 nœuds par triangle à la
# maille de 2 cm), puis à 2 400 000 le 2026-10-07 avec le plafond porté à
# 200 000 — même rapport de 12 nœuds par triangle. La mémoire et la durée à
# ces tailles sont EXTRAPOLÉES (ancrage : 19 581 nœuds, 24 s, +61 Mo), pas
# mesurées.
MAX_TOTAL_DOF = 2_400_000
MAX_WEATHER_POINTS = 8784
# triangles x heures — garde-fou du mode 'realtime' (lancer de rayons rejoué
# à chaque heure, contrairement au mode précalculé qui teste une grille fixe
# une fois pour toutes) : au-delà, le calcul monopoliserait le worker du lab
# (--concurrency=1) trop longtemps.
MAX_REALTIME_RAYCAST_OPS = 2_000_000
# Nombre de combinaisons DISTINCTES (g_vent, h_e) — chacune une factorisation
# LU (Lot Q + Lot R) — au-delà duquel on refuse plutôt que de laisser un run
# pathologique (météo artificiellement bruitée) monopoliser le worker. Mesuré
# en réel (to_do.md, Lot R) : ~340 au pire sur un an de vent réel (Paris/Brest)
# combiné à un planning de ventilation à 24 valeurs toutes distinctes — marge
# large.
MAX_DISTINCT_BOUNDARY_COMBOS = 2000


class BuildingSimulationError(ValueError):
    pass


def _length(values):
    """Longueur d'une liste OU d'un tableau numpy (lot 13, stockage binaire de
    l'ombrage) — la vérité d'un tableau ne se teste pas, sa longueur si."""
    return 0 if values is None else len(values)


# ── Lot R : h_e dynamique (vent) et h_i par orientation ──────────────────────

# Corrélation de Jürges — h_e (W/m²K) depuis la vitesse de vent à 10 m (m/s).
# Choisie plutôt que McAdams (5,7 + 3,8·v, très proche numériquement, écart
# <5% sur la plage usuelle) car plus couramment citée en physique du bâtiment
# française — voir to_do.md, Lot R. Une seule valeur pour tout le bâtiment à
# une heure donnée : l'orientation de chaque façade par rapport à la direction
# du vent (face au vent / sous le vent) n'est volontairement PAS modélisée —
# simplification assumée, pas un oubli.
JURGES_A = 5.8
JURGES_B = 3.94


def h_e_from_wind(wind_m_s):
    return JURGES_A + JURGES_B * max(wind_m_s, 0.0)


# ── Lot AB3 : plancher au contact du sol ─────────────────────────────────────

DEFAULT_R_GROUND = 0.5
# Résistance thermique (m²·K/W) du SOL lui-même, en série sous un triangle
# `boundary='ground'` (Lot K). Remplace l'usage de h_e pour ces triangles, qui
# était faux à deux titres :
#   - un dallage n'a pas de film convectif : il est en contact direct avec la
#     terre. Avec h_e = 25, sa résistance côté extérieur valait 0,04 m²·K/W,
#     c'est-à-dire un contact quasi parfait avec une source à `t_ground` — d'où
#     une SURESTIMATION importante des déperditions par le sol, d'autant plus
#     forte que le plancher est bien isolé (la résistance manquante est en série
#     avec la sienne) ;
#   - depuis le Lot R (h_e dérivé du vent), ce couplage à la terre se mettait à
#     osciller avec la vitesse du vent à 10 m, ce qui n'a aucun sens physique.
#     Le Lot K avait noté « un h_e distinct pour le sol reste une extension
#     possible » ; le Lot R a transformé cette approximation acceptable en
#     incohérence.
# 0,5 m²·K/W est le BAS de la fourchette usuelle (ISO 13370 : ~0,5 à 3 selon la
# dimension caractéristique B' = A/(0,5·P) et la conductivité du sol) — choix
# volontairement conservateur, ajustable par calcul. Valeur indicative, pas
# réglementaire : même statut que le catalogue de parois.


def h_ground_from_r(r_ground):
    return 1.0 / max(r_ground, 1e-6)


# ISO 6946 (Rsi) — résistance superficielle intérieure selon la direction du
# flux de chaleur : classée par TYPE d'élément (mur/plafond/plancher), pas par
# le signe instantané du flux à un instant donné — même convention que la
# norme elle-même, cohérent avec le fait que h_i n'a jamais varié dans le
# temps dans ce solveur (seulement, désormais, d'un triangle à l'autre).
H_I_WALL = 7.7      # flux horizontal (mur, tilt_deg proche de 90°)
H_I_CEILING = 10.0  # flux montant (plafond/toiture, tilt_deg proche de 0°)
H_I_FLOOR = 5.9     # flux descendant (plancher/sol, tilt_deg proche de 180°)


def h_i_from_tilt(tilt_deg):
    if tilt_deg <= 60.0:
        return H_I_CEILING
    if tilt_deg >= 120.0:
        return H_I_FLOOR
    return H_I_WALL


# ── Lot J : occultations mobiles (volets, stores) ────────────────────────────

# Catalogue de dispositifs d'occultation, toujours considérés ENTIÈREMENT
# FERMÉS quand actifs (pas de position intermédiaire modélisée) — valeurs
# indicatives usuelles de la physique du bâtiment française, à ajuster projet
# par projet, pas une table réglementaire officielle (même esprit que les U
# indicatifs du catalogue de parois, seed_paroi_catalogue.py).
# - delta_r (m²·K/W) : résistance thermique ADDITIONNELLE en série avec h_e,
#   pour ce triangle uniquement, le temps que le dispositif est fermé.
# - fs_dir/fs_dif (0..1) : fraction de E_dir/E_dif encore transmise fermé —
#   appliquée à e_dir/e_dif avant propagation dans _propagate_solar.
# Un volet roulant est quasi étanche à l'air (ΔR élevé) et totalement opaque ;
# un store extérieur (toile/brise-soleil) isole peu (écran, jeu d'air) mais
# laisse filtrer le diffus même fermé (pas une paroi solide).
SHADING_PROFILES = {
    'volet-roulant': {'delta_r': 0.20, 'fs_dir': 0.0, 'fs_dif': 0.0},
    'store-exterieur': {'delta_r': 0.08, 'fs_dir': 0.15, 'fs_dif': 0.40},
}


def _build_triangle_systems(triangles, paroi_layers_by_id, dx_max):
    """Une entrée par triangle : (mesh, K, C, layers), K/C « nues » — par unité
    de surface, SANS h_e ni h_i (posés par _assemble_global_kc/run_building_simulation,
    voir Lot R : h_e varie par HEURE, h_i par TRIANGLE, ni l'un ni l'autre n'est
    plus une constante unique bakeable ici une fois pour toutes). Mise en cache
    par (paroi_model_id, dx_max) uniquement — ce cache ne dépend donc plus des
    coefficients de convection, beaucoup de triangles partageant le même
    modèle de paroi."""
    cache = {}
    systems = []
    total_nodes = 0
    for idx, tri in enumerate(triangles):
        pid = tri.get('paroi_model_id')
        if pid is None:
            raise BuildingSimulationError(f"Triangle {idx} sans modèle de paroi assigné.")
        if pid not in paroi_layers_by_id:
            raise BuildingSimulationError(f"Triangle {idx} : modèle de paroi #{pid} introuvable.")
        # Lot AI : absorptance solaire du parement extérieur propre à ce triangle
        # (mesurée sur l'orthophoto pour une toiture, ou usuelle pour le matériau
        # BD TOPO d'un mur) — remplace celle de la 1ʳᵉ couche du modèle, sans
        # dupliquer le modèle au catalogue. Seulement sur une couche opaque
        # (tau = 0) : r = 1 − alpha garde tau + r + alpha = 1.
        alpha_ext = tri.get('alpha_ext')
        key = (pid, dx_max, alpha_ext)
        if key not in cache:
            layers = paroi_layers_by_id[pid]
            if alpha_ext is not None and layers and layers[0].get('tau', 0) == 0:
                layers = [dict(layers[0], alpha=float(alpha_ext), r=1.0 - float(alpha_ext))] + list(layers[1:])
            mesh = wall_solver._build_mesh(layers, dx_max)
            K, C = wall_solver._assemble_kc(mesh)
            cache[key] = (mesh, K, C, layers)
        systems.append(cache[key])
        total_nodes += cache[key][0]['n_wall_nodes']
        if total_nodes > MAX_TOTAL_DOF:
            raise BuildingSimulationError(
                f"Le maillage total ({total_nodes}+ nœuds) dépasse la limite de {MAX_TOTAL_DOF} — "
                "augmenter dx_max."
            )
    return systems


def _assemble_global_kc(systems, areas, h_i_list, frame_g=None):
    """h_i_list : une valeur PAR TRIANGLE (Lot R — ISO 6946 par orientation via
    h_i_from_tilt, ou la même constante répétée pour tous si h_i_auto est
    désactivé — voir run_building_simulation) : remplace l'ancien h_i scalaire
    unique. frame_g : liste optionnelle (une par triangle, Lot I) — conductance
    directe du cadre de fenêtre vers le nœud d'air, ajoutée à
    K_global[air_idx,air_idx] exactement comme g_vent (Lot G), mais PAR TRIANGLE
    plutôt qu'un terme global unique (des fenêtres différentes peuvent avoir des
    cadres différents). Le cadre n'a pas de nœud de surface propre (pas de
    comportement optique, capacité négligeable — voir ParoiModel.frame_u/
    frame_fraction).

    h_e n'entre PLUS ici (contrairement à h_i) : il varie par HEURE (vent, Lot
    R) ET, depuis le Lot J, PAR TRIANGLE (résistance ajoutée d'un volet/store
    fermé) — posé séparément à chaque combinaison distincte rencontrée, voir
    _h_e_diagonal/_factorize_for."""
    offsets = []
    total = 0
    for mesh, K, C, layers in systems:
        offsets.append(total)
        total += mesh['n_wall_nodes']
    air_idx = total
    n_dof = total + 1

    K_global = sp.lil_matrix((n_dof, n_dof))
    C_global = sp.lil_matrix((n_dof, n_dof))

    for i, (mesh, K, C, layers) in enumerate(systems):
        off = offsets[i]
        n = mesh['n_wall_nodes']
        area = areas[i]
        last = off + n - 1
        h_i = h_i_list[i]

        K_global[off:off + n, off:off + n] += K * area
        C_global[off:off + n, off:off + n] += C * area

        K_global[last, last] += h_i * area
        K_global[last, air_idx] -= h_i * area
        K_global[air_idx, last] -= h_i * area
        K_global[air_idx, air_idx] += h_i * area

        if frame_g is not None and frame_g[i]:
            K_global[air_idx, air_idx] += frame_g[i]

    return K_global.tocsc(), C_global.tocsc(), offsets, air_idx, n_dof


def _h_e_diagonal(h_e_vec, systems, offsets, n_dof, areas, h_e_back_vec=None):
    """Construit la contribution de h_e à K_global : +h_e_vec[i]*area_i sur la
    diagonale du nœud extérieur (le premier) de chaque triangle i. h_e_vec :
    une valeur PAR TRIANGLE — uniforme (= h_e de l'heure) pour tout triangle
    sans volet/store fermé à cette heure, réduite par la résistance ajoutée
    (SHADING_PROFILES) pour les triangles concernés (Lot J). Reconstruite pour
    chaque combinaison DISTINCTE rencontrée (voir _factorize_for) — coût O(nb
    triangles), négligeable devant la factorisation LU elle-même.

    h_e_back_vec (lot 12, optionnel) : conductance de la face ARRIÈRE d'un
    appendice, posée sur la diagonale de son DERNIER nœud — celui qui, pour
    un triangle d'enveloppe, est couplé à l'air intérieur par h_i. Nulle
    pour tout autre triangle."""
    addition = sp.lil_matrix((n_dof, n_dof))
    for i, (mesh, K, C, layers) in enumerate(systems):
        off = offsets[i]
        addition[off, off] += h_e_vec[i] * areas[i]
        if h_e_back_vec is not None and h_e_back_vec[i]:
            last = off + mesh['n_wall_nodes'] - 1
            addition[last, last] += h_e_back_vec[i] * areas[i]
    return addition.tocsc()


def _solar_unit(layers, mesh):
    """Ce que `_propagate_solar` dépose pour 1 W/m² incident sur un modèle de
    paroi : un vecteur par nœud (W/m²) et la part transmise à l'air (W/m²).

    La propagation est linéaire en éclairement — chaque couche en absorbe et
    en transmet une fraction fixe —, donc le dépôt d'une heure est ce vecteur
    multiplié par l'éclairement du triangle (lot 5). Seuls les seuils de
    1e-9 W/m² de `_propagate_solar` n'ont pas d'équivalent ici : ils
    écartaient des contributions inférieures à 1e-9 W/m²."""
    f_unit = np.zeros(mesh['n_wall_nodes'])
    interior = 0.0
    for kind, ref, value in wall_solver._propagate_solar(layers, 1.0, mesh):
        if kind == 'surface':
            f_unit[ref] += value
        elif kind == 'interior':
            interior += value
        else:
            s0, s1 = mesh['layer_start_node'][ref], mesh['layer_end_node'][ref]
            s_vol = value / layers[ref]['e']
            for el_ in range(s0, s1):
                contrib = s_vol * mesh['element_length'][el_] / 2.0
                f_unit[el_] += contrib
                f_unit[el_ + 1] += contrib
    return f_unit, interior


def _solar_unit_back(layers, mesh):
    """Ce que dépose 1 W/m² incident sur la face ARRIÈRE d'une paroi (lot 12,
    appendice) : même propagation que `solver._propagate_solar`, couches
    parcourues de la dernière à la première.

    Une couche n'a qu'une absorptance `alpha`, la même des deux côtés : c'est
    elle qui est lue ici pour la couche intérieure. Vérifié dans `solver.py`
    avant d'écrire : `_propagate_solar` ne parcourt les couches que depuis
    l'extérieur, la face intérieure n'avait donc jamais reçu de rayonnement
    — l'absorptance de sa couche existait, elle n'était simplement pas lue
    de ce côté.

    Une couche opaque arrête la propagation à son interface ARRIÈRE (son
    nœud de fin). Ce qui traverse toute la paroi ressort par la face avant,
    vers l'extérieur : perdu pour le bilan, jamais compté à l'air intérieur
    (l'appendice ne le borde pas)."""
    f_unit = np.zeros(mesh['n_wall_nodes'])
    e_inc = 1.0
    for i in range(len(layers) - 1, -1, -1):
        layer = layers[i]
        if e_inc <= 1e-9:
            break
        absorbed = layer['alpha'] * e_inc
        if layer['tau'] <= 1e-9:
            f_unit[mesh['layer_end_node'][i]] += absorbed
            break
        s0, s1 = mesh['layer_start_node'][i], mesh['layer_end_node'][i]
        s_vol = absorbed / layer['e']
        for el_ in range(s0, s1):
            contrib = s_vol * mesh['element_length'][el_] / 2.0
            f_unit[el_] += contrib
            f_unit[el_ + 1] += contrib
        e_inc = layer['tau'] * e_inc
    return f_unit


def _back_arrays(systems, ext, n_nodes, area, triangles_geom, n_dof, appendage, back_sky_view_factor=None,
                 back_ground_reflect_factor=None, back_visibility_grid=None):
    """Grandeurs de la face arrière des appendices (lot 12), rangées comme
    celles de `_triangle_arrays` mais pour les seuls triangles concernés —
    une entrée par appendice, pas par triangle du bâtiment.

    Sans facteur de vue précalculé : formule du ciel isotrope selon la
    normale opposée, (1 − cos β)/2 ; sans grille : pas d'occlusion."""
    idx = np.nonzero(appendage)[0]
    n_back = len(idx)
    units = {}
    rows, cols, vals = [], [], []
    for k, i in enumerate(idx):
        system = systems[i]
        key = id(system)
        if key not in units:
            mesh, _K, _C, layers = system
            units[key] = _solar_unit_back(layers, mesh)
        f_unit = units[key]
        nz = np.nonzero(f_unit)[0]
        rows.append(ext[i] + nz)
        cols.append(np.full(len(nz), k, dtype=np.int64))
        vals.append(f_unit[nz] * area[i])
    if rows:
        back_to_nodes = sp.csr_matrix(
            (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n_dof, n_back),
        )
    else:
        back_to_nodes = sp.csr_matrix((n_dof, n_back))

    def checked(values, label):
        values = np.asarray(values, dtype=float)
        if len(values) != n_back:
            raise BuildingSimulationError(
                f"Ombrage de la face arrière des appendices : {len(values)} valeur(s) de {label} pour "
                f"{n_back} appendice(s) — il est périmé, recalculez-le."
            )
        return values

    if back_sky_view_factor is not None:
        f_ciel = checked(back_sky_view_factor, 'vue du ciel')
    else:
        f_ciel = np.array([(1.0 - math.cos(math.radians(triangles_geom[i]['tilt_deg']))) / 2.0 for i in idx])
    grid = None
    if back_visibility_grid is not None:
        # Type compact gardé (lot 13), comme la grille des faces avant.
        grid = np.asarray(back_visibility_grid['per_triangle'])
        if len(grid) != n_back:
            raise BuildingSimulationError(
                f"Ombrage de la face arrière des appendices : {len(grid)} valeur(s) de visibilité solaire "
                f"pour {n_back} appendice(s) — il est périmé, recalculez-le."
            )
    return {
        'idx': idx,
        'surf': ext[idx] + n_nodes[idx] - 1,
        'area': area[idx],
        'normals': -np.array([triangles_geom[i]['normal'] for i in idx], dtype=float).reshape(n_back, 3),
        'f_ciel': f_ciel,
        'to_nodes': back_to_nodes,
        'ground_reflect': (checked(back_ground_reflect_factor, 'réflexion du sol')
                           if back_ground_reflect_factor is not None else None),
        'grid': grid,
        'grid_axes': back_visibility_grid,
        # Origines des rayons du mode 'realtime', posées par run_building_simulation.
        'origins': None,
    }


def _triangle_arrays(systems, offsets, areas, triangles_geom, n_dof, sky_view_factor=None,
                     is_ground=None, adiabatic=None, direct_factor=None, frame_g=None,
                     shading_fs_dir=None, shading_fs_dif=None, ground_reflect_factor=None,
                     sun_visibility_grid=None, appendage=None, back_sky_view_factor=None,
                     back_ground_reflect_factor=None, back_visibility_grid=None):
    """Grandeurs par triangle figées pour tout le calcul, rangées en tableaux
    (lot 5) : c'est ce qui permet d'assembler le second membre d'une heure en
    quelques opérations numpy au lieu d'une boucle Python par triangle.
    Listes par triangle absentes : valeurs neutres (pas de sol, rien
    d'adiabatique, direct entier, pas de cadre, pas de volet).

    `solar_to_nodes` (n_dof × n_triangles) répartit l'éclairement de chaque
    triangle sur les nœuds de sa paroi, déjà multiplié par son aire —
    exactement ce que faisait `F[off:off + n] += f_local * area` pour la part
    solaire.

    appendage (lot 12) : un appendice ne transmet rien à l'air intérieur (ce
    qui traverse sa face avant ressort par l'arrière), et sa face arrière a
    ses propres grandeurs (`arrays['back']`, voir `_back_arrays`). Absent ou
    sans appendice : `arrays['back']` vaut None, rien ne change."""
    n_tri = len(systems)
    ext = np.asarray(offsets, dtype=np.int64)
    n_nodes = np.array([mesh['n_wall_nodes'] for mesh, _K, _C, _layers in systems], dtype=np.int64)
    area = np.asarray(areas, dtype=float)
    units = {}
    rows, cols, vals = [], [], []
    interior_unit = np.zeros(n_tri)
    for i, system in enumerate(systems):
        # Les triangles d'un même modèle partagent le même tuple (cache de
        # _build_triangle_systems) : un seul calcul par modèle.
        key = id(system)
        if key not in units:
            mesh, _K, _C, layers = system
            units[key] = _solar_unit(layers, mesh)
        f_unit, interior = units[key]
        nz = np.nonzero(f_unit)[0]
        rows.append(ext[i] + nz)
        cols.append(np.full(len(nz), i, dtype=np.int64))
        vals.append(f_unit[nz] * area[i])
        interior_unit[i] = interior
    solar_to_nodes = sp.csr_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n_dof, n_tri),
    )
    # Facteur de vue du ciel : valeur précalculée ou recalculée par lancer de
    # rayons si disponible, sinon formule analytique du ciel isotrope sans
    # obstacle (même formule que solver.py).
    if sky_view_factor is not None:
        f_ciel = np.asarray(sky_view_factor, dtype=float)
    else:
        f_ciel = np.array([(1.0 + math.cos(math.radians(g['tilt_deg']))) / 2.0 for g in triangles_geom])
    def per_triangle(values, neutral, dtype=float):
        if values is None:
            return np.full(n_tri, neutral, dtype=dtype)
        return np.asarray(values, dtype=dtype)

    is_appendage = per_triangle(appendage, False, bool)
    back = None
    if is_appendage.any():
        interior_unit[is_appendage] = 0.0
        back = _back_arrays(
            systems, ext, n_nodes, area, triangles_geom, n_dof, is_appendage,
            back_sky_view_factor=back_sky_view_factor, back_ground_reflect_factor=back_ground_reflect_factor,
            back_visibility_grid=back_visibility_grid,
        )

    return {
        'appendage': is_appendage,
        'back': back,
        'ext': ext,
        'surf': ext + n_nodes - 1,
        'area': area,
        'normals': np.array([g['normal'] for g in triangles_geom], dtype=float),
        'f_ciel': f_ciel,
        'solar_to_nodes': solar_to_nodes,
        'interior_unit': interior_unit,
        'is_ground': per_triangle(is_ground, False, bool),
        'adiabatic': per_triangle(adiabatic, False, bool),
        'direct_factor': per_triangle(direct_factor, 1.0),
        'frame_g': per_triangle(frame_g, 0.0),
        'fs_dir': per_triangle(shading_fs_dir, 1.0),
        'fs_dif': per_triangle(shading_fs_dif, 1.0),
        'ground_reflect': (np.asarray(ground_reflect_factor, dtype=float)
                           if ground_reflect_factor is not None else None),
        # Lot 13 : gardée dans son type compact (int8, float16) — convertie en
        # flottants colonne par colonne à la lecture. En float64, une grille
        # de 2,5° sur 20 000 triangles pèserait près d'1 Go.
        'grid': (np.asarray(sun_visibility_grid['per_triangle'])
                 if sun_visibility_grid is not None else None),
        'grid_axes': sun_visibility_grid,
    }


def _grid_weights(sun_visibility, azimuth_deg, elevation_deg):
    """Lot 13 (D26) — lecture bilinéaire : les quatre cases qui encadrent
    (azimut, élévation), et leur poids. La visibilité d'un triangle devient
    continue au passage d'une arête d'ombre, au lieu de basculer d'un bloc à
    la case suivante. L'azimut boucle (345° → 0°), l'élévation est bornée.

    Rend [(ai, ei, poids), …], poids nuls écartés."""
    azimuths = sun_visibility['azimuths_deg']
    elevations = sun_visibility['elevations_deg']
    n_az, n_el = len(azimuths), len(elevations)
    az_step = azimuths[1] - azimuths[0] if n_az > 1 else 360.0
    x = (azimuth_deg % 360.0) / az_step
    a0 = int(math.floor(x)) % n_az
    a1 = (a0 + 1) % n_az
    fa = x - math.floor(x)
    if n_el > 1:
        el_step = elevations[1] - elevations[0]
        y = (min(max(elevation_deg, elevations[0]), elevations[-1]) - elevations[0]) / el_step
        e0 = min(int(math.floor(y)), n_el - 1)
        e1 = min(e0 + 1, n_el - 1)
        fe = (y - e0) if e1 != e0 else 0.0
    else:
        e0 = e1 = 0
        fe = 0.0
    cells = [(a0, e0, (1.0 - fa) * (1.0 - fe)), (a1, e0, fa * (1.0 - fe)),
             (a0, e1, (1.0 - fa) * fe), (a1, e1, fa * fe)]
    return [(a, e, w) for a, e, w in cells if w > 1e-12]


def _grid_visibility(grid, axes, azimuth_deg, elevation_deg):
    """Visibilité de tous les triangles pour une position du soleil : case la
    plus proche (grilles d'avant le lot 13), ou bilinéaire si la grille le
    déclare (`lookup = 'bilinear'`) — les deux coexistent tant qu'un ombrage
    ancien n'est pas recalculé, et les tests du lot 5 lisent l'ancienne règle."""
    if axes.get('lookup') == 'bilinear':
        out = None
        for a, e, w in _grid_weights(axes, azimuth_deg, elevation_deg):
            part = w * grid[:, a, e].astype(float)
            out = part if out is None else out + part
        return out if out is not None else np.zeros(grid.shape[0])
    ai, ei = _grid_cell(axes, azimuth_deg, elevation_deg)
    return grid[:, ai, ei]


def _grid_cell(sun_visibility, azimuth_deg, elevation_deg):
    """Case (azimut, élévation) que lirait shadow.lookup_visibility — même
    règle, pour lire la colonne de tous les triangles d'un coup."""
    azimuths = sun_visibility['azimuths_deg']
    elevations = sun_visibility['elevations_deg']
    az_step = azimuths[1] - azimuths[0] if len(azimuths) > 1 else 360.0
    ai = round((azimuth_deg % 360.0) / az_step) % len(azimuths)
    el_clamped = min(max(elevation_deg, elevations[0]), elevations[-1])
    ei = min(range(len(elevations)), key=lambda k: abs(elevations[k] - el_clamped))
    return ai, ei


def _back_irradiance(back, point, sun_up, direction, ghi, realtime):
    """Éclairement de la face arrière de chaque appendice (lot 12), W/m² :
    direct selon la normale opposée (occultation lue dans la grille de la
    face arrière, ou rejouée en 'realtime'), diffus du ciel vu de ce côté,
    réfléchi par le sol. Ni volet, ni `direct_factor`."""
    n_back = len(back['idx'])
    cos_b = np.zeros(n_back)
    if sun_up and n_back:
        projection = back['normals'] @ direction
        cos_b = np.maximum(projection, 0.0)
        if realtime is not None:
            occluder_intersector, _centroids, vegetation_scene = realtime
            facing = projection > 1e-6
            transmittance = np.zeros(n_back)
            if facing.any():
                idx = np.nonzero(facing)[0]
                origins = back['origins'][idx]
                blocked = occluder_intersector.intersects_any(origins, np.tile(direction, (len(idx), 1)))
                transmittance[idx[~blocked]] = 1.0
                if vegetation_scene is not None:
                    visible = idx[~blocked]
                    if len(visible):
                        transmittance[visible] = vegetation_scene.transmittance(
                            back['origins'][visible], np.tile(direction, (len(visible), 1)),
                        )
            cos_b = cos_b * transmittance
        elif back['grid'] is not None:
            # Même grille d'axes que la face avant (calculées ensemble).
            cos_b = cos_b * _grid_visibility(back['grid'], back['grid_axes'],
                                             point['sun_azimuth'], point['sun_elevation'])
    e_back = point['e_dir'] * cos_b + point['e_dif'] * back['f_ciel']
    if back['ground_reflect'] is not None:
        e_back = e_back + back['ground_reflect'] * ghi
    return e_back


def _assemble_F_hour(arrays, n_dof, air_idx, h_e_vec, point, g_vent=0.0, apports_internes_w=0.0,
                      t_ground=None, t_ground_tri=None, volet_closed=False, realtime=None,
                      diagnostics=None, h_e_back=None):
    """Second membre d'une heure, pour tous les triangles à la fois (lot 5).

    arrays : grandeurs figées par triangle (`_triangle_arrays`) — géométrie,
    répartition solaire, 'is_ground', 'adiabatic', 'direct_factor', 'frame_g',
    'fs_dir'/'fs_dif', 'ground_reflect', 'grid'/'grid_axes'.
    h_e_vec : la valeur DE CETTE HEURE, PAR TRIANGLE (Lot R — constante du
    run ou dérivée du vent, uniforme par défaut ; Lot J — réduite pour les
    triangles dont le volet/store est fermé, voir SHADING_PROFILES/
    _h_e_diagonal ; nulle pour un triangle adiabatique). volet_closed : bool,
    vrai pour l'heure courante si le planning l'indique (Lot Q généralisé),
    sans quoi fs_dir/fs_dif restent inutilisés (aucun triangle n'est "fermé").
    Occlusion du rayon direct — deux sources mutuellement exclusives :
      - arrays['grid'] : lookup dans la grille précalculée (Lot C).
      - realtime = (occluder_intersector, centroids, vegetation_scene) : lancer
        de rayon réel, à l'azimuth/élévation EXACTS de l'heure (mode
        'realtime', pas de discrétisation).
    Aucune des deux : pas de test d'occlusion (cos(theta_i) géométrique seul).

    diagnostics (Lot AB2, optionnel) : dict rempli au passage avec les termes
    du nœud d'air qui ne sont connus QU'ICI — 'solar_interior_w' (rayonnement
    transmis intégralement, Lot U), 'frame_source_w' (somme des
    frame_g[i]*t_boundary[i], Lot I) — et, par triangle (lot 5),
    'solar_tri_w' et 't_boundary'. Absent : aucun coût supplémentaire.

    h_e_back (lot 12) : h_e de l'heure, appliqué à la face arrière des
    appendices (`arrays['back']`) — sa conductance est déjà dans K
    (`_h_e_diagonal`), seule la source h_e·A·T_ext entre ici, avec le
    rayonnement de cette face. Ni l'une ni l'autre ne touche le nœud d'air.
    """
    n_tri = len(arrays['area'])
    t_ext = point['t_ext']
    sun_el = point['sun_elevation']
    sun_az = point['sun_azimuth']
    e_dir = point['e_dir']
    e_dif = point['e_dif']

    sun_up = sun_el > 0.0
    # Lot AI : rayonnement global horizontal — e_dir est normal au soleil,
    # e_dif horizontal. Seule source de la réflexion par le sol.
    ghi = (e_dir * math.sin(math.radians(sun_el)) if sun_up else 0.0) + e_dif

    cos_ti = np.zeros(n_tri)
    if sun_up:
        direction = shadow.sun_direction(sun_az, sun_el)
        projection = arrays['normals'] @ direction
        cos_ti = np.maximum(projection, 0.0)
        if realtime is not None:
            # Test d'occlusion en temps réel : un seul lot de rayons pour tous
            # les triangles faisant face au soleil à cette heure (même principe
            # que shadow.compute_visibility_grid, mais rejoué à chaque heure
            # réelle plutôt que sur une grille précalculée).
            occluder_intersector, centroids, vegetation_scene = realtime
            facing = projection > 1e-6
            transmittance = np.zeros(n_tri)
            if facing.any():
                idx = np.nonzero(facing)[0]
                origins = centroids[idx]
                directions = np.tile(direction, (len(idx), 1))
                blocked = occluder_intersector.intersects_any(origins, directions)
                transmittance[idx[~blocked]] = 1.0
                # Lot Z : la végétation atténue au lieu de bloquer — appliquée
                # aux seuls rayons ayant passé le test opaque, comme dans le
                # précalcul.
                if vegetation_scene is not None:
                    visible = idx[~blocked]
                    if len(visible):
                        transmittance[visible] = vegetation_scene.transmittance(
                            centroids[visible], np.tile(direction, (len(visible), 1)),
                        )
            cos_ti = cos_ti * transmittance
        elif arrays['grid'] is not None:
            # Lot Z : la visibilité solaire n'est plus binaire mais une
            # FRACTION transmise (0 ou 1 sans végétation, comme avant).
            # Lot 13 : lue en bilinéaire si la grille le déclare.
            cos_ti = cos_ti * _grid_visibility(arrays['grid'], arrays['grid_axes'], sun_az, sun_el)

    # Lot J : un volet/store fermé réduit e_dir/e_dif AVANT combinaison — les
    # deux composantes ont des facteurs de réduction différents (un store
    # laisse filtrer plus de diffus que de direct, un volet bloque les deux
    # intégralement). Triangle sans dispositif (1.0) ou volet ouvert cette
    # heure : sans effet. Lot 5 (D3) : direct_factor ne touche que le direct.
    if volet_closed:
        fs_dir, fs_dif = arrays['fs_dir'], arrays['fs_dif']
    else:
        fs_dir = fs_dif = 1.0
    e_glo = (e_dir * fs_dir * arrays['direct_factor']) * cos_ti + (e_dif * fs_dif) * arrays['f_ciel']
    # Lot AI : réflexion par le sol (albédo relevé), traitée comme du diffus —
    # y compris vis-à-vis d'un store fermé (même facteur que e_dif).
    if arrays['ground_reflect'] is not None:
        e_glo = e_glo + arrays['ground_reflect'] * ghi * fs_dif
    # Lot 5 (D6) : un triangle adiabatique ne reçoit aucun rayonnement.
    e_glo[arrays['adiabatic']] = 0.0
    # Lot 11 : un triangle couplé au sol non plus — un plancher l'obtenait
    # déjà par sa géométrie (facteurs de vue nuls vers le bas), un mur
    # enterré vertical ne l'obtiendrait pas. Seulement en mode 'ground' par
    # triangle : le chemin historique reste inchangé.
    if t_ground_tri is not None:
        e_glo[arrays['is_ground']] = 0.0

    # Lot K : un triangle 'ground' échange avec la température de sol
    # constante plutôt qu'avec l'air extérieur ; seule la température cible
    # change ici (sa conductance est dans h_e_vec, Lot AB3). Lot 11 : en
    # mode colonne, chaque triangle couplé a SA température de bord.
    if t_ground_tri is not None:
        t_boundary = np.where(arrays['is_ground'], t_ground_tri, float(t_ext))
    elif t_ground is not None:
        t_boundary = np.where(arrays['is_ground'], float(t_ground), float(t_ext))
    else:
        t_boundary = np.full(n_tri, float(t_ext))

    # Absorption dans les parois (surface ou volume), puis condition de Robin
    # extérieure sur le premier nœud de chaque triangle.
    F = arrays['solar_to_nodes'] @ e_glo
    F[arrays['ext']] += h_e_vec * arrays['area'] * t_boundary

    # Lot 12 (D24) : face arrière des appendices — son rayonnement, et la
    # source de sa convection avec l'air extérieur. Rien vers le nœud d'air.
    back = arrays.get('back')
    if back is not None and len(back['idx']):
        if h_e_back is None:
            raise BuildingSimulationError("Appendices présents : h_e de leur face arrière requis.")
        direction = shadow.sun_direction(sun_az, sun_el) if sun_up else None
        e_back = _back_irradiance(back, point, sun_up, direction, ghi, realtime)
        F = F + back['to_nodes'] @ e_back
        F[back['surf']] += h_e_back * back['area'] * float(t_ext)

    # Rayonnement transmis intégralement (aucune couche opaque rencontrée, ex.
    # un simple/double vitrage) : chauffe directement l'air plutôt que de
    # disparaître du bilan — voir wall_solver._propagate_solar. Cadre de
    # fenêtre (Lot I) : résistance directe vers le nœud d'air, avec le même
    # t_boundary que la paroi elle-même.
    solar_tri_w = arrays['interior_unit'] * arrays['area'] * e_glo
    frame_tri_w = arrays['frame_g'] * t_boundary
    solar_interior_w = float(solar_tri_w.sum())
    frame_source_w = float(frame_tri_w.sum())

    # Renouvellement d'air + apports internes : deux sources directes sur le
    # nœud d'air global — ni la ventilation ni les apports internes
    # (occupants, éclairage, électroménager, Lot H) n'appartiennent à une
    # paroi en particulier, un seul terme de chaque pour tout le bâtiment.
    # apports_internes_w est une puissance directe (W), pas une conductance :
    # pas de multiplication par t_ext, contrairement à g_vent.
    if air_idx is not None:
        F[air_idx] += solar_interior_w + frame_source_w
        if g_vent:
            F[air_idx] += g_vent * t_ext
        if apports_internes_w:
            F[air_idx] += apports_internes_w

    if diagnostics is not None:
        diagnostics['solar_interior_w'] = solar_interior_w
        diagnostics['frame_source_w'] = frame_source_w
        diagnostics['solar_tri_w'] = solar_tri_w
        diagnostics['t_boundary'] = t_boundary

    return F


def _g_vent_from(source):
    """g_vent (W/K absolu) à partir d'un dict portant debit_vent_m3h/eta_recup_vent
    — factorisé pour être appliqué identiquement à `interior` (valeur constante) ou
    à chaque entrée d'un `planning` horaire (Lot Q)."""
    return 0.34 * source.get('debit_vent_m3h', 0.0) * (1.0 - source.get('eta_recup_vent', 0.0))


def _factorize_for(K_global_base, C_global, air_idx, mode, g_vent, h_e_addition):
    """Construit K_global = K_global_base + h_e_addition (Lot R, généralisé Lot
    J — voir _h_e_diagonal ; h_e_addition remplace l'ancien scalaire h_e *
    K_e_pattern du Lot R, pour tolérer un h_e PAR TRIANGLE quand un volet/store
    est fermé) puis K_global[air_idx,air_idx] += g_vent (Lot Q), puis factorise
    (spla.splu, l'opération coûteuse) le(s) système(s) linéaire(s) nécessaires
    au mode donné — à appeler une fois PAR COMBINAISON DISTINCTE (g_vent,
    h_e_addition) rencontrée dans le run (jamais une fois par heure simulée :
    K_global_base/C_global ne sont pas mutées, `.tolil()`/l'addition creuse en
    créent toujours une copie). g_vent : Lot Q (jusqu'à 24 valeurs distinctes
    via `planning`, sinon une seule constante). h_e_addition : Lot R (vent,
    jusqu'à quelques dizaines de valeurs distinctes) x Lot J (volets/stores,
    au plus 2 : ouvert/fermé, un planning cyclique sur 24h comme la ventilation
    — voir to_do.md) — vérifié en réel (Lot R) que le produit reste largement
    absorbable sur un an de données réelles (quelques centaines de combinaisons
    au pire, ~30 s de calcul ; le facteur x2 du Lot J reste dans cette marge).

    Retourne un dict :
      'imposed'    : {'solver', 'col_saved', 'dirichlet_row'}
      'free'       : {'solver'}
      'thermostat' : {'solver', 'pinned_solver', 'A_free', 'col_saved_pinned'}
                      (A_free conservée pour le résidu HVAC, voir la boucle horaire)
    """
    K_global = (K_global_base + h_e_addition).tolil()
    K_global[air_idx, air_idx] += g_vent
    K_global = K_global.tocsc()
    A_free = (C_global / DT_SECONDS + K_global).tocsc()

    if mode == 'imposed':
        dirichlet_row = air_idx
        col_saved = np.asarray(A_free[:, dirichlet_row].todense()).flatten()
        A_pinned_imposed = A_free.tolil()
        A_pinned_imposed[dirichlet_row, :] = 0.0
        A_pinned_imposed[:, dirichlet_row] = 0.0
        A_pinned_imposed[dirichlet_row, dirichlet_row] = 1.0
        A_pinned_imposed = A_pinned_imposed.tocsc()
        return {'solver': spla.splu(A_pinned_imposed), 'col_saved': col_saved, 'dirichlet_row': dirichlet_row}

    if mode == 'free':
        return {'solver': spla.splu(A_free)}

    # thermostat
    free_solver = spla.splu(A_free)
    A_pinned = A_free.tolil()
    col_saved_pinned = np.asarray(A_free[:, air_idx].todense()).flatten()
    A_pinned[air_idx, :] = 0.0
    A_pinned[:, air_idx] = 0.0
    A_pinned[air_idx, air_idx] = 1.0
    A_pinned = A_pinned.tocsc()
    return {
        'solver': free_solver, 'pinned_solver': spla.splu(A_pinned),
        'A_free': A_free, 'col_saved_pinned': col_saved_pinned,
    }


def run_building_simulation(building_envelope, paroi_layers_by_id, sun_visibility, payload,
                             environment_envelope=None, progress_cb=None, paroi_frame_by_id=None,
                             ground_albedo=None, ground_obj_ids=()):
    """payload : {dx_max, h_e, h_e_dynamic?, interior: {mode, h_i?, h_i_auto?, c_air_int,
    t_int?, t_min?, t_max?, debit_vent_m3h?, eta_recup_vent?, apports_internes_w?}, t_init,
    weather: [{t_ext, sun_azimuth, sun_elevation, e_dir, e_dif, wind_m_s?, t_min?, t_max?}, ...],
    shadow_mode: 'precomputed' | 'realtime' (défaut 'precomputed')} — h_e_dynamic/h_i_auto :
    voir plus bas (Lot R).

    weather[h].t_min/t_max (optionnels, mode 'thermostat' uniquement — Lot V,
    calendrier d'occupation) : consignes de CETTE heure, remplacent
    interior.t_min/t_max (qui restent le repli pour toute heure sans
    surcharge). Résolus côté client à partir d'un profil d'usage (scolaire,
    tertiaire, habitation — climatisés ou non) et d'un calendrier
    (jour de la semaine du premier point, jours ouvrés, plages de vacances) —
    aucune notion de date calendaire réelle côté serveur, qui reçoit
    simplement deux nombres optionnels par heure. Sans incidence sur la
    factorisation (contrairement à g_vent/h_e/volets_fermes) : t_min/t_max
    n'entrent jamais dans K, seulement dans le choix du second membre à
    chaque heure (voir la boucle horaire) — donc pas de nouvelle combinaison
    à mettre en cache.

    paroi_frame_by_id (Lot I, optionnel) : {paroi_model_id: (frame_u, frame_fraction)} pour
    les seuls modèles de paroi qui ont un cadre (voir ParoiModel.frame_u/frame_fraction —
    frame_u déjà inclusif des résistances superficielles, comme Uf/Uw dans le vocabulaire
    fenêtre standard). Pour un triangle dont le paroi_model_id y figure : le maillage
    multicouche existant (solaire, capacité) garde sa physique complète mais sur l'aire
    RÉDUITE (1 - frame_fraction) * aire_triangle — le cadre lui-même est traité comme une
    résistance directe extérieur -> nœud d'air, exactement comme g_vent (Lot G), de
    conductance frame_fraction * frame_u * aire_triangle (voir _assemble_global_kc/
    _assemble_F_hour). Pas de nœud de surface propre pour le cadre : pas de comportement
    optique (tau=0 implicite), capacité thermique négligeable — hypothèses assumées, cf.
    to_do.md Lot I.

    debit_vent_m3h/eta_recup_vent (modes 'free'/'thermostat' uniquement, ignorés en 'imposed') :
    renouvellement d'air (infiltrations/VMC), voir le calcul de g_vent plus bas.

    apports_internes_w (modes 'free'/'thermostat' uniquement, ignoré en 'imposed' — Lot H) :
    puissance constante (occupants, éclairage, électroménager) injectée directement au nœud
    d'air global via F[air_idx].

    t_ground (payload, Lot K) : température de sol constante — utilisée à la place de
    weather[h]['t_ext'] pour tout triangle dont envelope.triangles[i]['boundary'] == 'ground'.
    Sans effet sur les triangles 'exterior_air' (comportement historique, défaut).

    r_ground (payload, Lot AB3, défaut DEFAULT_R_GROUND) : résistance du SOL
    (m²·K/W) sous ces mêmes triangles. Leur conductance côté extérieur vaut
    1/r_ground, en remplacement de h_e — un dallage n'a pas de film convectif, et
    depuis le Lot R son couplage à la terre variait avec le vent. Voir
    DEFAULT_R_GROUND pour le choix de la valeur.

    planning (payload, optionnel — Lot Q) : liste de 24 dicts {debit_vent_m3h?,
    eta_recup_vent?, apports_internes_w?, volets_fermes?}, un par heure de la
    journée (index 0 = minuit), qui REMPLACENT les constantes de `interior`
    heure par heure — debit_vent_m3h/eta_recup_vent/apports_internes_w modes
    'free'/'thermostat' uniquement, comme pour les constantes équivalentes.
    Absent (défaut) -> comportement inchangé (valeurs constantes de `interior`).
    heure_debut (payload, 0-23, défaut 0) : heure du premier point de `weather`,
    utilisée pour indexer le planning (`planning[(heure_debut + hour_idx) % 24]`)
    UNIQUEMENT pour les points qui ne portent pas `hour_index` (Lot AB1 — série
    collée à la main). Dès que la météo vient du fetch, chaque point porte son
    heure absolue réelle et `heure_debut` n'est plus consulté : une heure
    manquante dans la série (Open-Meteo saute les données absentes) décalait
    sinon tout le planning et les volets pour le reste du run, définitivement et
    sans aucun signe.

    planning_ferme (payload, optionnel — Lot AG) : second jeu de 24 créneaux,
    appliqué aux heures dont le point météo porte `occupied: false` (résolu côté
    client depuis le calendrier d'occupation, comme t_min/t_max — le serveur ne
    connaît toujours aucune date). Absent : `planning` s'applique à toutes les
    heures, comportement du Lot Q inchangé. Double au plus le nombre de valeurs
    distinctes de g_vent, donc de factorisations — mesuré largement dans la marge
    de MAX_DISTINCT_BOUNDARY_COMBOS.

    volets_fermes (planning[slot], optionnel booléen, défaut False — Lot J) :
    UN SEUL planning pour TOUS les triangles ayant un `shading_profile_id`
    (envelope.triangles[i], voir SHADING_PROFILES) — pas un planning par
    fenêtre, cas d'usage visé : « tout ferme le soir ». Contrairement à
    debit_vent_m3h/apports_internes_w, s'applique dans TOUS les modes
    intérieurs (y compris 'imposed') : h_e touche l'équation de CHAQUE
    triangle, pas seulement le nœud d'air libre. Quand actif pour un triangle
    à une heure donnée : la résistance `delta_r` du profil s'ajoute en série à
    h_e pour CE triangle seulement (`1/(1/h_e + delta_r)`, voir
    _h_e_diagonal), et `e_dir`/`e_dif` sont réduits par `fs_dir`/`fs_dif` avant
    propagation solaire (voir _assemble_F_hour). Toujours ENTIÈREMENT fermé
    quand actif — aucune position intermédiaire modélisée.

    h_e_dynamic (payload, optionnel booléen, défaut False — Lot R) : si True,
    h_e de chaque heure est dérivé de weather[h]['wind_m_s'] (requis pour
    CHAQUE heure dans ce cas — voir BuildingCalculRequestSerializer) via
    h_e_from_wind (corrélation de Jürges), plutôt que la constante `h_e` du
    payload (alors ignorée). Le vent est arrondi au m/s le plus proche avant
    conversion — indispensable pour borner le nombre de valeurs DISTINCTES de
    h_e rencontrées (vérifié en réel : 14-21 sur une année complète, Paris et
    Brest — voir to_do.md) plutôt qu'une par heure si le vent brut (continu)
    était utilisé tel quel.

    h_i_auto (payload.interior, optionnel booléen, défaut False — Lot R) : si
    True, h_i de chaque triangle est dérivé de son tilt_deg (déjà calculé par
    api.geometry) via h_i_from_tilt (ISO 6946 : mur/plafond/plancher), plutôt
    que la constante `interior.h_i` (alors ignorée, et non requise). Contrairement
    à h_e, h_i_auto ne varie jamais dans le temps (seulement d'un triangle à
    l'autre) : aucun impact sur le nombre de factorisations.

    Point dur traité : g_vent (Lot Q), h_e (Lot R) ET volets_fermes (Lot J)
    entrent dans K_global (pas seulement F), donc la factorisation LU
    (spla.splu, l'étape coûteuse) est refaite une fois PAR COMBINAISON
    DISTINCTE (g_vent, h_e_addition) rencontrée — h_e_addition dépendant lui-
    même de (h_e, volets_fermes) — au plus 24 valeurs de g_vent (planning) x
    quelques dizaines de valeurs de h_e (vent réel arrondi) x 2 (volets
    ouverts/fermés), jamais une par heure simulée — voir _factorize_for
    (bundles construits PARESSEUSEMENT, seulement les combinaisons réellement
    rencontrées, pas le produit cartésien complet) et MAX_DISTINCT_BOUNDARY_COMBOS
    pour le garde-fou. apports_internes_w, lui, n'affecte que F (déjà recalculé
    à chaque heure) : aucun problème de factorisation de ce côté.

    'precomputed' : utilise la grille d'ombrage + facteur de vue du ciel déjà
    calculés (api.shadow, Lot C) — rapide, discrétisé sur une grille
    (azimuth, élévation), nécessite d'avoir lancé le précalcul au préalable.
    'realtime' : reconstruit le maillage occulteur une seule fois puis relance
    un vrai lancer de rayons à l'azimuth/élévation EXACTS de chaque heure —
    aucune discrétisation, mais nettement plus lent (jusqu'à ~50x plus de
    lancers de rayons qu'un précalcul sur un an d'heures) ; le facteur de vue
    du ciel est aussi recalculé une fois (pas par heure, il ne dépend que de
    la géométrie) plutôt que d'utiliser la formule analytique par défaut.

    Extensions du lot 5 (pyabcd), toutes neutres par défaut :

    direct_factor (envelope.triangles[i], optionnel, 0..1, défaut 1 — D3) :
    part du rayonnement DIRECT qui atteint ce triangle (vitrage protégé).
    Multiplie e_dir avant le cosinus d'incidence ; le diffus et le réfléchi
    par le sol sont inchangés.

    boundary == 'adiabatic' (envelope.triangles[i] — D6, murs mitoyens) :
    conductance côté extérieur nulle (ni h_e, ni sol, ni volet), aucun
    rayonnement, aucun cadre. Le triangle garde son maillage et son inertie,
    qui n'échangent qu'avec l'air intérieur. Jamais déduit du nom de groupe :
    c'est à l'appelant de poser la marque.

    boundary == 'appendage' (lot 12, D24/D25) : voir l'en-tête du module.
    Face avant : comme un triangle exposé (h_e, rayonnement, sa visibilité).
    Face arrière : h_e de l'heure vers T_ext (ni volet, ni sol) et son propre
    rayonnement, lu dans sun_visibility['back_per_triangle'],
    ['back_sky_view_factor'] et ['back_ground_reflect_factor'] — une entrée
    par appendice, dans l'ordre des triangles (shadow, `back=True`). Sans
    elles : ciel isotrope selon la normale opposée, sans occlusion. Aucun
    h_i, aucun cadre, aucun volet, `direct_factor` ignoré ; rien dans le
    bilan du nœud d'air ni dans `triangle_flux` (zéros).

    triangle_flux (payload, optionnel booléen, défaut False) : rend en plus
    `triangle_flux`, par triangle et en kWh sur tout le calcul, l'énergie
    nette vers l'air de chacun des trois postes qui passent par une paroi —
    `envelope_kwh` (hᵢ·Aᵢ·(T_surf,i − T_air)), `solar_transmitted_kwh`,
    `frames_kwh` ; leurs sommes sont les postes du même nom de `balance`.
    Et, pour chaque étiquette `weather[h].season` rencontrée (chaîne
    quelconque, None = hors saison), le nombre d'heures et, par triangle,
    l'énergie sortante Σ max(0, −qᵢ) et entrante Σ max(0, qᵢ), qᵢ étant la
    somme des trois postes à l'heure h (to_do § 6.3).
    """
    triangles = building_envelope['triangles']
    if not triangles:
        raise BuildingSimulationError("Le bâtiment n'a aucun triangle.")

    dx_max = payload['dx_max']
    h_e_constant = payload['h_e']
    h_e_dynamic = payload.get('h_e_dynamic', False)
    interior = payload['interior']
    h_i_auto = interior.get('h_i_auto', False)
    mode = interior['mode']
    t_init = payload['t_init']
    weather = payload['weather']
    shadow_mode = payload.get('shadow_mode', 'precomputed')
    t_ground = payload.get('t_ground')

    if len(weather) > MAX_WEATHER_POINTS:
        raise BuildingSimulationError(f"{len(weather)} pas horaires, au-delà de la limite de {MAX_WEATHER_POINTS}.")
    if not weather:
        raise BuildingSimulationError("La série météo est vide.")
    if shadow_mode not in ('precomputed', 'realtime'):
        raise BuildingSimulationError(f"shadow_mode inconnu : {shadow_mode!r}")
    if shadow_mode == 'realtime' and len(triangles) * len(weather) > MAX_REALTIME_RAYCAST_OPS:
        raise BuildingSimulationError(
            f"{len(triangles)} triangles × {len(weather)} heures dépasse la limite du mode temps réel "
            f"({MAX_REALTIME_RAYCAST_OPS} — utiliser le mode précalculé, ou réduire le maillage/la période)."
        )
    if h_e_dynamic:
        # Garde-fou défensif — le serializer valide déjà ceci, mais
        # run_building_simulation reste appelable directement (voir tests.py).
        missing = [i for i, p in enumerate(weather) if p.get('wind_m_s') is None]
        if missing:
            raise BuildingSimulationError(
                f"h_e_dynamic actif : vent manquant pour {len(missing)} heure(s) (ex. index {missing[0]})."
            )
    if not h_i_auto and 'h_i' not in interior:
        raise BuildingSimulationError("interior.h_i est requis sauf si interior.h_i_auto est activé.")

    areas = [tri['area'] for tri in triangles]

    # Lot 5 (D6) : un triangle adiabatique (mur mitoyen) n'échange qu'avec
    # l'air intérieur — voir h_e_vec et _assemble_F_hour.
    is_adiabatic = [tri.get('boundary') == 'adiabatic' for tri in triangles]
    # Lot 12 (D24) : un appendice ne borde pas le volume chauffé — ses deux
    # faces sont extérieures, rien ne le relie au nœud d'air.
    is_appendage = [tri.get('boundary') == 'appendage' for tri in triangles]
    n_appendage = sum(is_appendage)
    # Lot 5 (D3) : part du rayonnement direct qui atteint chaque triangle.
    direct_factor = []
    for i, tri in enumerate(triangles):
        value = tri.get('direct_factor')
        # Lot 12 : un appendice n'a pas de vitrage protégé — le facteur, s'il
        # était posé, est ignoré.
        value = 1.0 if value is None or is_appendage[i] else float(value)
        if not 0.0 <= value <= 1.0:
            raise BuildingSimulationError(
                f"Triangle {i} : direct_factor doit être dans [0, 1] (obtenu {value!r})."
            )
        direct_factor.append(value)

    # Cadre de fenêtre (Lot I) : réduit l'aire "vitrage" (maillage multicouche
    # existant, solaire+capacité inchangés) à (1-frame_fraction)*aire pour les
    # triangles concernés, et calcule la conductance directe du cadre
    # (frame_fraction*frame_u*aire, sur l'aire ORIGINALE — c'est bien l'aire du
    # cadre lui-même) — voir _assemble_global_kc/_assemble_F_hour pour son usage.
    frame_g = [0.0] * len(triangles)
    if paroi_frame_by_id:
        for i, tri in enumerate(triangles):
            frame_info = paroi_frame_by_id.get(tri.get('paroi_model_id'))
            # Lot 5 : un triangle adiabatique n'a pas de cadre vers l'extérieur ;
            # lot 12 : un appendice n'en a pas vers l'intérieur (D25).
            if frame_info is None or is_adiabatic[i] or is_appendage[i]:
                continue
            frame_u, frame_fraction = frame_info
            if not (0.0 <= frame_fraction < 1.0):
                # frame_fraction == 1.0 annulerait entièrement l'aire "vitrage" du
                # triangle -> lignes nulles dans la matrice globale -> système
                # singulier (voir ParoiModelSerializer.frame_fraction, plafonné à
                # 0,95 côté API — ce garde-fou couvre tout appelant direct de
                # run_building_simulation, hors du serializer).
                raise BuildingSimulationError(
                    f"frame_fraction doit être dans [0, 1[ (obtenu {frame_fraction!r})."
                )
            frame_g[i] = frame_fraction * frame_u * areas[i]
            areas[i] = areas[i] * (1.0 - frame_fraction)

    occluder_intersector = None
    centroids = None
    sky_view_factor = None
    sun_visibility_grid = None

    vegetation_scene = None
    # Lot 12 : grandeurs de la face arrière des appendices (None : ciel
    # isotrope, sans occlusion).
    back_visibility_grid = None
    back_sky_view_factor = None
    back_origins = None
    if shadow_mode == 'realtime':
        occluder_intersector = shadow.build_occluder_intersector(building_envelope, environment_envelope)
        vegetation_scene = shadow.build_vegetation_scene(building_envelope, environment_envelope)
        vertices = building_envelope['vertices']
        centroids = np.array([
            np.mean([vertices[j] for j in tri['v']], axis=0) + np.array(tri['normal']) * shadow.RAY_ORIGIN_EPSILON
            for tri in triangles
        ])
        sky_view_factor = shadow.compute_sky_view_factors(building_envelope, environment_envelope)
        if n_appendage:
            back_origins = np.array([
                np.mean([vertices[j] for j in tri['v']], axis=0)
                - np.array(tri['normal']) * shadow.RAY_ORIGIN_EPSILON
                for tri, app in zip(triangles, is_appendage) if app
            ])
            back_sky_view_factor = shadow.compute_sky_view_factors(
                building_envelope, environment_envelope, back=True)
    elif sun_visibility is not None and _length(sun_visibility.get('per_triangle')):
        sun_visibility_grid = sun_visibility
        if 'sky_view_factor' in sun_visibility:
            sky_view_factor = sun_visibility['sky_view_factor']
        if n_appendage:
            if sun_visibility.get('back_per_triangle') is None:
                raise BuildingSimulationError(
                    f"{n_appendage} triangle(s) d'appendice, mais l'ombrage ne porte pas leur face arrière : "
                    "il est périmé, recalculez-le."
                )
            back_visibility_grid = {
                'azimuths_deg': sun_visibility['azimuths_deg'],
                'elevations_deg': sun_visibility['elevations_deg'],
                'per_triangle': sun_visibility['back_per_triangle'],
                'lookup': sun_visibility.get('lookup'),
            }
            back_sky_view_factor = sun_visibility.get('back_sky_view_factor')

    # Lot AI : réflexion par le sol. Seulement si l'environnement porte un
    # albédo relevé (environnement observé) — sinon aucun terme, exactement le
    # comportement antérieur (obstacles et sol noirs).
    ground_reflect_factor = None
    back_ground_reflect_factor = None
    if ground_albedo:
        if shadow_mode == 'realtime' or not _length((sun_visibility or {}).get('ground_reflect_factor')):
            from . import observed_env
            albedo_at = observed_env.albedo_lookup(ground_albedo)
            ground_reflect_factor = shadow.compute_ground_reflection_factors(
                building_envelope, environment_envelope, albedo_at, ground_obj_ids=set(ground_obj_ids),
            )
            if n_appendage:
                back_ground_reflect_factor = shadow.compute_ground_reflection_factors(
                    building_envelope, environment_envelope, albedo_at, ground_obj_ids=set(ground_obj_ids),
                    back=True,
                )
        else:
            ground_reflect_factor = sun_visibility['ground_reflect_factor']
            back_ground_reflect_factor = sun_visibility.get('back_ground_reflect_factor')
    elif sun_visibility and _length(sun_visibility.get('ground_reflect_factor')) and shadow_mode != 'realtime':
        ground_reflect_factor = sun_visibility['ground_reflect_factor']
        back_ground_reflect_factor = sun_visibility.get('back_ground_reflect_factor')
    # h_i (Lot R) : soit une constante répétée pour tous les triangles (défaut,
    # comportement historique), soit dérivée de tilt_deg par triangle (ISO 6946
    # via h_i_from_tilt) si interior.h_i_auto est activé.
    if h_i_auto:
        h_i_list = [h_i_from_tilt(tri['tilt_deg']) for tri in triangles]
    else:
        h_i_list = [interior['h_i']] * len(triangles)
    # Lot 12 (D24/D25) : aucun couplage d'un appendice avec l'air intérieur —
    # rien sur la ligne du nœud d'air, et zéro dans le flux d'enveloppe.
    h_i_list = [0.0 if app else h for h, app in zip(h_i_list, is_appendage)]

    # Occultations mobiles (Lot J) : propriété STATIQUE de chaque triangle
    # (quel dispositif, s'il y en a un) — ce qui varie par heure est seulement
    # SI le dispositif est fermé (volets_fermes, planning). Défauts (1.0/1.0)
    # neutres : un triangle sans shading_profile_id n'est jamais affecté, même
    # si volets_fermes est actif à cette heure (delta_r=0.0 -> h_e inchangé).
    # Lot AB3 : un triangle au contact du sol n'échange ni avec l'air extérieur
    # ni au travers d'un volet — sa conductance côté extérieur est la seule
    # résistance du sol, constante dans le temps (ni vent, ni planning).
    is_ground = [tri.get('boundary') == 'ground' for tri in triangles]
    h_ground = h_ground_from_r(payload.get('r_ground', DEFAULT_R_GROUND))

    # Lot 11 de pyabcd : couplages au sol PAR TRIANGLE. payload['ground']
    # porte la colonne de sol (températures horaires par profondeur, alignées
    # sur `weather` par POSITION), une conductance par triangle couplé ('h',
    # None = non couplé), et la source de sa température : 'col' (la colonne,
    # lue à 'depth_m') ou 'vide' (la série équivalente extra['vide'], vide
    # sanitaire). Absent : comportement historique t_ground/r_ground,
    # inchangé octet pour octet.
    ground_model = payload.get('ground')
    ground_h_vec = [None] * len(triangles)
    ground_col_temps = None
    ground_col_mask = ground_col_idx = ground_col_w = None
    ground_series = {}
    if ground_model is not None:
        g_h = ground_model['h']
        g_depth = ground_model['depth_m']
        g_kind = ground_model['kind']
        if not (len(g_h) == len(g_depth) == len(g_kind) == len(triangles)):
            raise BuildingSimulationError("payload['ground'] : listes par triangle de mauvaise longueur.")
        ground_h_vec = [None if v is None else float(v) for v in g_h]
        is_ground = [v is not None for v in ground_h_vec]
        column = ground_model['column']
        node_depths = list(column['node_depths_m'])
        ground_col_temps = np.asarray(column['temps_c'], dtype=float)
        if ground_col_temps.shape[0] < len(weather):
            raise BuildingSimulationError(
                "payload['ground'] : la colonne de sol couvre moins d'heures que la météo."
            )
        cols, idx0, fracs = [], [], []
        by_series = {}
        for i in range(len(triangles)):
            kind = g_kind[i]
            if kind == 'col':
                k, f = _ground_interp_weights(node_depths, float(g_depth[i] or 0.0))
                cols.append(i)
                idx0.append(k)
                fracs.append(f)
            elif kind is not None:
                # Série de bord dédiée (plancher 'slab', vide sanitaire
                # 'vide', …) : la clef désigne extra[clef].
                by_series.setdefault(kind, []).append(i)
        ground_col_mask = np.asarray(cols, dtype=np.int64)
        ground_col_idx = np.asarray(idx0, dtype=np.int64)
        ground_col_w = np.asarray(fracs, dtype=float)
        extra = ground_model.get('extra') or {}
        for kind, idxs in by_series.items():
            if kind not in extra:
                raise BuildingSimulationError(
                    f"payload['ground'] : série de bord « {kind} » absente d'extra."
                )
            series = np.asarray(extra[kind], dtype=float)
            if series.shape[0] < len(weather):
                raise BuildingSimulationError(
                    f"payload['ground'] : la série « {kind} » couvre moins d'heures que la météo."
                )
            ground_series[kind] = (np.asarray(idxs, dtype=np.int64), series)

    shading_delta_r = []
    shading_fs_dir = []
    shading_fs_dif = []
    for tri, app in zip(triangles, is_appendage):
        # Lot 12 : un appendice ne porte pas de volet.
        profile = None if app else SHADING_PROFILES.get(tri.get('shading_profile_id'))
        if profile is None:
            shading_delta_r.append(0.0)
            shading_fs_dir.append(1.0)
            shading_fs_dif.append(1.0)
        else:
            shading_delta_r.append(profile['delta_r'])
            shading_fs_dir.append(profile['fs_dir'])
            shading_fs_dif.append(profile['fs_dif'])

    systems = _build_triangle_systems(triangles, paroi_layers_by_id, dx_max)
    K_global, C_global, offsets, air_idx, n_dof = _assemble_global_kc(
        systems, areas, h_i_list, frame_g=frame_g,
    )
    # Lot 5 : tout ce que l'assemblage horaire lit par triangle, en tableaux.
    arrays = _triangle_arrays(
        systems, offsets, areas, triangles, n_dof, sky_view_factor,
        is_ground=is_ground, adiabatic=is_adiabatic, direct_factor=direct_factor, frame_g=frame_g,
        shading_fs_dir=shading_fs_dir, shading_fs_dif=shading_fs_dif,
        ground_reflect_factor=ground_reflect_factor, sun_visibility_grid=sun_visibility_grid,
        appendage=is_appendage, back_sky_view_factor=back_sky_view_factor,
        back_ground_reflect_factor=back_ground_reflect_factor, back_visibility_grid=back_visibility_grid,
    )
    if arrays['back'] is not None:
        arrays['back']['origins'] = back_origins
    realtime = (occluder_intersector, centroids, vegetation_scene) if occluder_intersector is not None else None
    hi_area = np.asarray(h_i_list, dtype=float) * arrays['area']

    planning = payload.get('planning')
    planning_ferme = payload.get('planning_ferme')
    heure_debut = payload.get('heure_debut', 0)

    # g_vent_by_slot/apports_by_slot : listes de 24 valeurs (une par heure de la
    # journée, Lot Q) si `planning` est fourni, sinon None -> une seule valeur
    # constante pour tout le run (comportement des Lots G/H, inchangé). Comme
    # avant, sans effet en mode 'imposed' (Dirichlet écrase la ligne du nœud
    # d'air) : le planning n'est pas exploité dans ce mode, exactement comme
    # les constantes équivalentes.
    g_vent_by_slot = None
    apports_by_slot = None
    g_vent_constant = 0.0
    apports_constant = 0.0
    # Lot AG : second jeu de créneaux pour les jours de FERMETURE. Le calendrier
    # d'occupation (Lot V) ne pilotait que les consignes de thermostat : un bureau
    # dont le thermostat passait en hors gel le dimanche restait ventilé au débit
    # d'occupation et continuait de recevoir ses apports internes ce jour-là.
    # L'incohérence n'existait pas avant le Lot V — c'est lui qui a introduit un
    # calendrier d'un seul côté.
    g_vent_by_slot_ferme = None
    apports_by_slot_ferme = None

    if mode in ('free', 'thermostat'):
        if planning:
            g_vent_by_slot = [_g_vent_from(p) for p in planning]
            apports_by_slot = [p.get('apports_internes_w', 0.0) for p in planning]
            if planning_ferme:
                g_vent_by_slot_ferme = [_g_vent_from(p) for p in planning_ferme]
                apports_by_slot_ferme = [p.get('apports_internes_w', 0.0) for p in planning_ferme]
        else:
            # 0,34 Wh/(m3.K) = capacité thermique volumique de l'air (valeur
            # usuelle) ; (1 - eta_recup_vent) réduit la perte nette pour une VMC
            # double flux à récupération de chaleur — voir _g_vent_from.
            g_vent_constant = _g_vent_from(interior)
            apports_constant = interior.get('apports_internes_w', 0.0)

    # volet_by_slot (Lot J) : contrairement à g_vent/apports_internes_w
    # ci-dessus, PAS conditionné au mode — h_e touche l'équation de CHAQUE
    # triangle, pas seulement le nœud d'air libre, donc un volet fermé a un
    # effet même en mode 'imposed'. Absent de `planning` (ou `planning`
    # absent) -> jamais fermé, comportement inchangé.
    volet_by_slot = [bool(p.get('volets_fermes', False)) for p in planning] if planning else None
    volet_by_slot_ferme = (
        [bool(p.get('volets_fermes', False)) for p in planning_ferme] if planning_ferme else None
    )

    if mode in ('free', 'thermostat'):
        C_global = C_global.tolil()
        C_global[air_idx, air_idx] += interior['c_air_int']
        C_global = C_global.tocsc()
        if mode == 'thermostat':
            # Constantes de repli — voir plus bas (boucle horaire) pour la
            # surcharge optionnelle par heure (Lot V, calendrier d'occupation).
            t_min_constant = interior['t_min']
            t_max_constant = interior['t_max']
    elif mode != 'imposed':
        raise BuildingSimulationError(f"Mode intérieur inconnu : {mode!r}")
    # mode == 'imposed' : T_air figée par Dirichlet, sans nœud d'air libre — la
    # ventilation n'a aucune incidence sur la solution (même raisonnement que le
    # mode 'imposed' de solver.py).

    # Factorisation LU (spla.splu, l'étape coûteuse) : une fois PAR COMBINAISON
    # DISTINCTE (g_vent, h_e, volets_fermes) rencontrée — construite
    # PARESSEUSEMENT (au premier usage, mise en cache) plutôt que le produit
    # cartésien complet à l'avance : sur un an de données réelles, les
    # combinaisons RÉELLEMENT rencontrées sont nettement moins nombreuses que
    # g_vent_classes x h_e_classes x 2 (vérifié en réel, to_do.md Lot R ; le
    # facteur x2 du Lot J reste dans la marge déjà mesurée) — voir
    # _factorize_for/_h_e_diagonal.
    bundles = {}
    # C/Δt ne change pas d'une heure à l'autre (C est diagonale) : divisée une
    # fois, au lieu d'une matrice creuse recréée à chaque pas (lot 5).
    C_dt = C_global / DT_SECONDS

    T = np.full(n_dof, float(t_init))
    t_air_series = [float(T[air_idx])]
    heating_j = 0.0
    cooling_j = 0.0
    flux_series = []  # flux net (W) de l'enveloppe vers l'intérieur, par heure

    # Flux par triangle (lot 5, to_do § 6.3) : seulement sur demande.
    want_triangle_flux = bool(payload.get('triangle_flux'))
    n_tri = len(triangles)
    if want_triangle_flux:
        tri_envelope_j = np.zeros(n_tri)
        tri_solar_j = np.zeros(n_tri)
        tri_frames_j = np.zeros(n_tri)
        season_acc = {}

    # Bilan par poste au nœud d'air (Lot AB2). Le dashboard n'affichait que le
    # canal « surfaces d'enveloppe » sous le libellé « gains »/« pertes », alors
    # que trois autres postes alimentent le MÊME nœud d'air — dont le solaire
    # transmis par les vitrages, qui peut être le premier gain d'un bâtiment
    # vitré (et que le Lot U avait justement rétabli pour qu'il cesse de
    # disparaître du bilan… sans pour autant le rendre visible).
    #
    # Identité discrète EXACTE vérifiée par ces postes, à chaque pas :
    #   C_air/Δt · (T_air,n+1 − T_air,n)
    #     = Σ hᵢ·Aᵢ·(T_surf,i − T_air)      surfaces d'enveloppe
    #     + Σ frame_g[i]·(t_bound,i − T_air) cadres de fenêtre (Lot I)
    #     + g_vent·(t_ext − T_air)           renouvellement d'air (Lots G/Q)
    #     + apports_internes_w               apports internes (Lots H/Q)
    #     + Σ solaire transmis·aire          rayonnement traversant (Lot U)
    #     + hvac                             chauffage/climatisation
    # C'est le résidu de la ligne du nœud d'air ; le contrôle de bouclage
    # ci-dessous est donc un vrai test de conservation d'énergie, et non une
    # tautologie (les postes sont reconstruits à partir des températures
    # résolues, pas relus depuis F).
    #
    # Sans objet en mode 'imposed' : la ligne du nœud d'air y est écrasée par
    # Dirichlet, donc AUCUN de ces postes n'agit sur la solution (même
    # raisonnement que g_vent/apports_internes_w, déjà ignorés dans ce mode).
    track_balance = mode in ('free', 'thermostat')
    frame_g_total = sum(frame_g)
    balance_j = {
        'envelope': 0.0, 'solar_transmitted': 0.0, 'internal_gains': 0.0,
        'ventilation': 0.0, 'frames': 0.0, 'hvac': 0.0,
    }
    hour_diagnostics = {} if (track_balance or want_triangle_flux) else None

    n_hours_total = len(weather)
    for hour_idx, point in enumerate(weather):
        # Créneau horaire de CE point (Lot AB1) : `hour_index` porté par le point
        # lui-même quand la météo vient du fetch (dérivé de son horodatage réel),
        # sinon repli sur la position dans la liste. `.get(...) is not None` et
        # non `.get(cle, repli)` : le serializer (default=None) rend la clé
        # toujours présente avec la valeur None — même piège que t_min/t_max
        # plus bas, déjà rencontré au Lot V.
        point_hour_index = point.get('hour_index')
        slot = ((point_hour_index if point_hour_index is not None else heure_debut + hour_idx) % 24)

        # `occupied` porté par le point météo (Lot AG) : `.get(...) is not None`
        # et non `.get(cle, repli)` — le serializer (default=None) rend la clé
        # toujours présente, même piège que t_min/t_max et hour_index.
        point_occupied = point.get('occupied')
        closed = point_occupied is False

        if g_vent_by_slot is not None:
            use_ferme = closed and g_vent_by_slot_ferme is not None
            g_vent = (g_vent_by_slot_ferme if use_ferme else g_vent_by_slot)[slot]
            apports_internes_w = (apports_by_slot_ferme if use_ferme else apports_by_slot)[slot]
        else:
            g_vent = g_vent_constant
            apports_internes_w = apports_constant

        if h_e_dynamic:
            # Arrondi au m/s le plus proche AVANT la formule de Jürges : c'est ce
            # qui borne le nombre de valeurs distinctes de h_e (14-21 sur un an
            # réel, vérifié) plutôt qu'une par heure si le vent continu brut
            # entrait directement dans h_e_from_wind.
            h_e = h_e_from_wind(round(point['wind_m_s']))
        else:
            h_e = h_e_constant

        if closed and volet_by_slot_ferme is not None:
            volet_closed = volet_by_slot_ferme[slot]
        elif volet_by_slot is not None:
            volet_closed = volet_by_slot[slot]
        else:
            volet_closed = False

        key = (g_vent, h_e, volet_closed)
        bundle = bundles.get(key)
        if bundle is None:
            if len(bundles) >= MAX_DISTINCT_BOUNDARY_COMBOS:
                raise BuildingSimulationError(
                    f"Plus de {MAX_DISTINCT_BOUNDARY_COMBOS} combinaisons distinctes "
                    "(ventilation x vent x volets) rencontrées — série météo anormalement bruitée."
                )
            # h_e_vec : uniforme (= h_e) si les volets sont ouverts cette heure,
            # sinon réduit PAR TRIANGLE selon shading_delta_r (0.0 pour un
            # triangle sans dispositif -> h_e inchangé pour lui, voir Lot J).
            # Un triangle 'ground' (Lot AB3) est hors de ces deux mécanismes :
            # ni vent (h_e), ni volet — la terre, pas l'air extérieur. Un
            # triangle adiabatique (lot 5, D6) n'a aucune conductance de ce côté.
            h_e_vec = [
                0.0 if is_adiabatic[i]
                # Lot 11 : conductance de sol PAR TRIANGLE (terre-plein ISO,
                # mur enterré, vide sanitaire) ; à défaut, l'historique.
                else (ground_h_vec[i] if ground_h_vec[i] is not None
                      else h_ground if is_ground[i]
                      else (1.0 / (1.0 / h_e + shading_delta_r[i]) if volet_closed else h_e))
                for i in range(len(triangles))
            ]
            # Lot 12 : face arrière d'un appendice — h_e de l'heure (vent
            # compris), sans volet ni sol.
            h_e_back_vec = [h_e if app else 0.0 for app in is_appendage] if n_appendage else None
            h_e_addition = _h_e_diagonal(h_e_vec, systems, offsets, n_dof, areas, h_e_back_vec=h_e_back_vec)
            bundle = _factorize_for(K_global, C_global, air_idx, mode, g_vent, h_e_addition)
            bundle['h_e_vec'] = np.asarray(h_e_vec, dtype=float)
            bundles[key] = bundle

        # Lot 11 : températures de bord des triangles couplés au sol, lues
        # dans la colonne à la profondeur de chacun (ou dans la série du
        # vide), à la POSITION de l'heure dans la série.
        t_ground_tri = None
        if ground_model is not None:
            t_ground_tri = np.full(len(triangles), float(point['t_ext']))
            if len(ground_col_mask):
                th = ground_col_temps[hour_idx]
                t_ground_tri[ground_col_mask] = (
                    th[ground_col_idx] * (1.0 - ground_col_w) + th[ground_col_idx + 1] * ground_col_w
                )
            for mask, series in ground_series.values():
                t_ground_tri[mask] = series[hour_idx]

        F = _assemble_F_hour(
            arrays, n_dof, air_idx, bundle['h_e_vec'], point,
            g_vent=g_vent, apports_internes_w=apports_internes_w, t_ground=t_ground,
            t_ground_tri=t_ground_tri,
            volet_closed=volet_closed, realtime=realtime, diagnostics=hour_diagnostics,
            h_e_back=h_e if n_appendage else None,
        )
        b_free = C_dt @ T + F

        if mode == 'imposed':
            b = b_free - bundle['col_saved'] * interior['t_int']
            b[bundle['dirichlet_row']] = interior['t_int']
            T_next = bundle['solver'].solve(b)
            hvac = 0.0
        elif mode == 'free':
            T_next = bundle['solver'].solve(b_free)
            hvac = 0.0
        else:  # thermostat
            # Lot V : t_min/t_max de CETTE heure si le calendrier d'occupation
            # (résolu côté client à partir d'un profil d'usage) en fournit un
            # pour ce point météo, sinon repli sur les constantes du run —
            # sans incidence sur la factorisation (voir plus haut, t_min/t_max
            # n'entrent jamais dans K, seulement dans le second membre).
            # ATTENTION : point.get('t_min', repli) est FAUX ici — le serializer
            # (default=None) rend la clé toujours présente, avec la valeur
            # None quand rien n'est fourni ; .get() ne retombe alors JAMAIS
            # sur le repli (piège vérifié en réel avant d'écrire ce code).
            point_t_min = point.get('t_min')
            point_t_max = point.get('t_max')
            t_min = point_t_min if point_t_min is not None else t_min_constant
            t_max = point_t_max if point_t_max is not None else t_max_constant
            if t_min >= t_max:
                raise BuildingSimulationError(
                    f"Heure {hour_idx} : t_min ({t_min!r}) doit être strictement inférieur à t_max ({t_max!r})."
                )
            T_candidate = bundle['solver'].solve(b_free)
            air_temp = T_candidate[air_idx]
            if air_temp < t_min:
                t_pin = t_min
            elif air_temp > t_max:
                t_pin = t_max
            else:
                t_pin = None

            if t_pin is None:
                T_next = T_candidate
                hvac = 0.0
            else:
                b_pinned = b_free - bundle['col_saved_pinned'] * t_pin
                b_pinned[air_idx] = t_pin
                T_next = bundle['pinned_solver'].solve(b_pinned)
                # Résidu à la ligne du DOF d'air pincé : exactement la puissance
                # HVAC qu'il a fallu injecter (positif) ou retirer (négatif) pour
                # que la solution pincée reste cohérente avec le système d'origine.
                hvac = float((bundle['A_free'] @ T_next)[air_idx] - b_free[air_idx])
                if hvac > 0:
                    heating_j += hvac * DT_SECONDS
                else:
                    cooling_j += -hvac * DT_SECONDS

        # Flux net de l'enveloppe vers l'intérieur à cette heure : somme, sur
        # tous les triangles, de h_i*A_i*(T_surface,i - T_air) — c'est
        # exactement ce que chaque paroi injecte dans le nœud d'air. h_i_list[i]
        # (Lot R) remplace l'ancien h_i scalaire unique. Calculé en bloc pour
        # tous les triangles (lot 5) : c'était une boucle Python par triangle.
        t_air_next = T_next[air_idx]
        q_envelope = hi_area * (T_next[arrays['surf']] - t_air_next)
        flux = float(q_envelope.sum())
        flux_series.append(flux)

        if want_triangle_flux:
            # Les trois postes qui passent par une paroi, par triangle — leurs
            # sommes sont les postes 'envelope', 'solar_transmitted' et
            # 'frames' du bilan ci-dessous.
            q_solar = hour_diagnostics['solar_tri_w']
            q_frames = arrays['frame_g'] * (hour_diagnostics['t_boundary'] - t_air_next)
            tri_envelope_j += q_envelope * DT_SECONDS
            tri_solar_j += q_solar * DT_SECONDS
            tri_frames_j += q_frames * DT_SECONDS
            season = point.get('season')
            if season is not None:
                acc = season_acc.get(season)
                if acc is None:
                    acc = season_acc[season] = {'hours': 0, 'out': np.zeros(n_tri), 'in': np.zeros(n_tri)}
                q_total = q_envelope + q_solar + q_frames
                acc['hours'] += 1
                acc['out'] += np.maximum(-q_total, 0.0) * DT_SECONDS
                acc['in'] += np.maximum(q_total, 0.0) * DT_SECONDS

        if track_balance:
            # Chaque poste est une PUISSANCE NETTE vers l'air, évaluée à la fin
            # du pas (schéma implicite) — cohérent avec `flux` juste au-dessus.
            balance_j['envelope'] += flux * DT_SECONDS
            balance_j['solar_transmitted'] += hour_diagnostics['solar_interior_w'] * DT_SECONDS
            balance_j['internal_gains'] += apports_internes_w * DT_SECONDS
            balance_j['ventilation'] += g_vent * (point['t_ext'] - t_air_next) * DT_SECONDS
            balance_j['frames'] += (
                hour_diagnostics['frame_source_w'] - frame_g_total * t_air_next
            ) * DT_SECONDS
            balance_j['hvac'] += hvac * DT_SECONDS

        T = T_next
        t_air_series.append(float(t_air_next))

        if progress_cb:
            progress_cb(hour_idx + 1, n_hours_total)

    t_air_arr = np.array(t_air_series[1:])
    flux_arr = np.array(flux_series)
    positive_kwh = float(flux_arr[flux_arr > 0].sum()) * DT_SECONDS / 3.6e6
    negative_kwh = float(flux_arr[flux_arr < 0].sum()) * DT_SECONDS / 3.6e6

    # État final par triangle (dernière heure), pour une visualisation 3D du
    # résultat — pas toute la série temporelle par nœud (bien trop volumineux
    # pour un an d'heures × des milliers de triangles).
    final_exterior_surface_temp = []
    final_interior_surface_temp = []
    for i, (mesh, K, C, layers) in enumerate(systems):
        off = offsets[i]
        n = mesh['n_wall_nodes']
        final_exterior_surface_temp.append(float(T[off]))
        final_interior_surface_temp.append(float(T[off + n - 1]))

    balance = None
    if track_balance:
        # Le stockage télescope : seuls les deux bouts comptent.
        storage_j = interior['c_air_int'] * (t_air_series[-1] - t_air_series[0])
        total_j = sum(balance_j.values())
        balance = {f'{k}_kwh': v / 3.6e6 for k, v in balance_j.items()}
        balance['storage_kwh'] = storage_j / 3.6e6
        balance['closure_error_kwh'] = (total_j - storage_j) / 3.6e6

    extra = {}
    if want_triangle_flux:
        def kwh(values):
            return (values / 3.6e6).tolist()
        extra['triangle_flux'] = {
            'envelope_kwh': kwh(tri_envelope_j),
            'solar_transmitted_kwh': kwh(tri_solar_j),
            'frames_kwh': kwh(tri_frames_j),
            'seasons': {
                label: {'hours': acc['hours'], 'out_kwh': kwh(acc['out']), 'in_kwh': kwh(acc['in'])}
                for label, acc in season_acc.items()
            },
        }

    return {
        **extra,
        'hours': len(weather),
        'balance': balance,
        't_air': t_air_series,
        't_air_mean': float(t_air_arr.mean()),
        'heating_kwh': heating_j / 3.6e6,
        'cooling_kwh': cooling_j / 3.6e6,
        'final_exterior_surface_temp': final_exterior_surface_temp,
        'final_interior_surface_temp': final_interior_surface_temp,
        'envelope_flux_w': flux_series,
        'flux_positive_kwh': positive_kwh,
        'flux_negative_kwh': negative_kwh,
    }
