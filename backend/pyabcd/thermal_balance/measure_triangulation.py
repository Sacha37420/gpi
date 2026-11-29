#!/usr/bin/env python3
"""Note de mesure EXÉCUTABLE : la Delaunay contrainte sur de GRANDES emprises.

Reproduit « Triangulation contrainte impossible : trop de bascules d'arêtes »
(`scene_objects._recover_edge`), signalé sur les grands bâtiments, et mesure
ce que coûte le rétablissement des côtés de l'emprise.

Cas d'épreuve : un bâtiment **en peigne** (une barre, des ailes) — la forme
des grands collectifs et des établissements scolaires. Chaque fente est une
concavité profonde : les longs côtés qui la bordent ne sont PAS dans la
Delaunay brute des points, il faut les rétablir, et plusieurs arêtes les
coupent à la fois. Les points intérieurs tiennent lieu de sommets de toiture
relevés au LiDAR (`observed_env.roof_surface` en insère jusqu'à 300 sur un
grand bâtiment, contre 24 au minimum sur une petite maison : c'est cette
différence qui fait apparaître le défaut sur les grands et pas sur les
petits, les petites emprises étant presque toujours convexes).

Trois mesures par emprise :

1. **Le cycle.** L'empreinte de la triangulation est relevée après chaque
   bascule, et remise à zéro à chaque côté traité : un état déjà vu PENDANT
   le rétablissement d'un même côté prouve que la boucle tourne en rond.
   C'était le défaut : le plafond de bascules n'était pas une marge trop
   courte, il arrêtait une boucle infinie.
2. **Le coût.** Nombre de bascules, nombre de reconstructions de la table des
   arêtes (chacune parcourt TOUS les triangles), durée.
3. **Le résultat.** Aire triangulée égale à celle de l'emprise, tous les
   sommets employés, tous les côtés du contour présents.

Relevé du 2026-10-24, avant correction : les trois peignes épuisaient les
20 000 bascules en 10 à 33 s ; la barre et le carré passaient en 0,00 s.

Sans Django, sans réseau, sans base. Exécution, depuis `backend/` :
    python pyabcd/thermal_balance/measure_triangulation.py
"""
import os
import sys
import time

import numpy as np
import shapely.geometry as sg
from shapely.geometry.polygon import orient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from pyabcd.thermal_balance import scene_objects as so  # noqa: E402


def comb(n_teeth, tooth_w=6.0, slot_w=4.0, depth=18.0, spine=9.0):
    """Emprise en peigne : une barre de `spine` m de profondeur, `n_teeth`
    ailes de `tooth_w` m séparées par des fentes de `slot_w` m. Anneau
    extérieur en sens trigonométrique."""
    pitch = tooth_w + slot_w
    width = (n_teeth - 1) * pitch + tooth_w
    pts = [(0.0, 0.0), (width, 0.0)]
    for k in range(n_teeth - 1, -1, -1):
        x0, x1 = k * pitch, k * pitch + tooth_w
        pts += [(x1, spine), (x1, spine + depth), (x0, spine + depth), (x0, spine)]
    return sg.Polygon(pts)


def roof_points(poly, spacing, seed):
    """Points intérieurs façon relevé LiDAR : grille au pas `spacing`, bruitée,
    à plus de 70 cm du contour (le `min_spacing` de `roof_surface`)."""
    rng = np.random.default_rng(seed)
    xmin, ymin, xmax, ymax = poly.bounds
    xs, ys = np.meshgrid(np.arange(xmin, xmax, spacing), np.arange(ymin, ymax, spacing))
    grid = np.column_stack([xs.ravel(), ys.ravel()])
    grid += rng.uniform(-0.2 * spacing, 0.2 * spacing, grid.shape)
    inner = poly.buffer(-0.75)
    return [tuple(p) for p in grid if inner.contains(sg.Point(p))]


class Probe:
    """Compte bascules et reconstructions de la table des arêtes, et guette un
    état de triangulation déjà vu pendant le rétablissement d'un même côté."""

    def __init__(self):
        self.flips = 0
        self.maps = 0
        self.worst = 0
        self.cycle = False
        self._seen = set()
        self._flips_here = 0
        self._real = (so._recover_edge, so._flip, so._edge_map)

    def __enter__(self):
        so._recover_edge, so._flip, so._edge_map = self._recover, self._flip, self._map
        return self

    def __exit__(self, *_exc):
        so._recover_edge, so._flip, so._edge_map = self._real
        return False

    def _recover(self, pts, tris, edges, a, b):
        self._seen = set()
        self._flips_here = 0
        try:
            return self._real[0](pts, tris, edges, a, b)
        finally:
            self.worst = max(self.worst, self._flips_here)

    def _flip(self, tris, edges, key, t1, t2, p, q):
        out = self._real[1](tris, edges, key, t1, t2, p, q)
        self.flips += 1
        self._flips_here += 1
        state = frozenset(frozenset(map(int, t)) for t in tris)
        if state in self._seen:
            self.cycle = True
        self._seen.add(state)
        return out

    def _map(self, tris):
        self.maps += 1
        return self._real[2](tris)


def check(poly, rings, pts, tris, n_verts):
    """Ce qu'une triangulation contrainte doit rendre : l'aire de l'emprise,
    tous les sommets, tous les côtés du contour."""
    area = sum(abs(so._orient2d(pts[a], pts[b], pts[c])) / 2.0 for a, b, c in tris)
    if abs(area - poly.area) > 1e-6 * max(1.0, poly.area):
        return f'aire {area:.3f} m² au lieu de {poly.area:.3f}'
    if set(int(i) for i in tris.ravel()) != set(range(n_verts)):
        return 'des sommets ne sont employés par aucun triangle'
    edges = {(min(u, v), max(u, v)) for a, b, c in tris for u, v in ((a, b), (b, c), (c, a))}
    start = 0
    for ring in rings:
        n = len(ring)
        for k in range(n):
            side = (start + k, start + (k + 1) % n)
            if (min(side), max(side)) not in edges:
                return f'côté {side} absent'
        start += n
    return None


def run(label, poly, spacing, seed=20261024):
    poly = orient(so._clean_polygon(poly), 1.0)
    rings = [so._ring_coords(poly.exterior)] + [so._ring_coords(r) for r in poly.interiors]
    verts = [p for ring in rings for p in ring] + roof_points(poly, spacing, seed)
    n_sides = sum(len(r) for r in rings)

    with Probe() as probe:
        start = time.perf_counter()
        try:
            pts, tris = so._constrained_triangulation(verts, rings)
            verdict = check(poly, rings, pts, tris, len(verts)) or f'{len(tris)} triangles'
        except so.SceneError as exc:
            verdict = f'ÉCHEC — {exc}'
        seconds = time.perf_counter() - start

    ok = not probe.cycle and not verdict.startswith(('ÉCHEC', 'aire', 'des sommets', 'côté'))
    print(f'{label:<32} {len(verts):>4} points {n_sides:>3} côtés  '
          f'{probe.flips:>5} bascules ({probe.worst:>3} au pire côté)  '
          f'{probe.maps:>2} tables  {seconds:>6.2f} s')
    print(f'{"":<32} {"CYCLE" if probe.cycle else "sans cycle":<11} → {verdict}')
    return ok


CASES = [
    ('petite maison (carré 10 m)', sg.Polygon([(0, 0), (10, 0), (10, 10), (0, 10)]), 2.0),
    ('barre simple 60 × 12 m', sg.Polygon([(0, 0), (60, 0), (60, 12), (0, 12)]), 2.0),
    ('peigne 3 ailes', comb(3), 1.8),
    ('peigne 5 ailes', comb(5), 1.8),
    ('peigne 7 ailes, fentes de 3 m', comb(7, slot_w=3.0), 1.6),
    ('peigne 9 ailes, fentes de 2,5 m', comb(9, slot_w=2.5, depth=24.0), 1.4),
]


def main():
    print('Delaunay contrainte — emprises de taille croissante\n')
    ok = [run(label, poly, spacing) for label, poly, spacing in CASES]
    print(f'\n{sum(ok)} / {len(ok)} emprises triangulées, sans cycle et conformes.')
    return 0 if all(ok) else 1


if __name__ == '__main__':
    sys.exit(main())
