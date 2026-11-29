#!/usr/bin/env python3
"""
Tests des fonctions PURES de géométrie du domaine cartographique
(`endpoints/maps/`) : aucun accès DB, aucun appel réseau exercé.

Périmètre couvert :

- `map_add.py::get_bbox` (lignes 18-74) — seule fonction géométrique du
  fichier définie au NIVEAU MODULE, donc directement importable.
- `map_add.py::upload_geojson` (lignes 118-553) contient, en revanche, TOUTES
  les autres fonctions demandées — `extract_epsg`, `convert_coords`,
  `convert_geometry`, `point_in_polygon`, `geometries_contain_point`,
  `get_polygon_sample_points`, `geometries_intersect_robust` — comme des
  `def` IMBRIQUÉS dans le corps de la vue (lignes 136-295), donc invisibles
  en tant qu'attributs de module (`map_add.point_in_polygon` n'existe pas).
  Elles ne dépendent d'aucun état de requête (pas de `request`, pas de DB) :
  ce sont de vraies fonctions pures, seulement mal exposées.

  Plutôt que de les réimplémenter (ce qui testerait une copie, pas le code
  réel) ou d'exécuter `upload_geojson` en entier (ce qui exigerait une
  requête DRF multipart, une authentification admin et une base Postgres),
  on récupère leur VRAI objet code compilé via `upload_geojson.__code__
  .co_consts` (c'est là que CPython range les objets code des `def`
  imbriqués) et on le reconstruit en fonction appelable avec
  `types.FunctionType`, en résolvant ses variables libres (`co_freevars`)
  par des cellules de closure (`types.CellType`) construites à la main.
  Aucune valeur de test n'est dérivée de cette machinerie : elle ne fait que
  rebrancher le bytecode réel du fichier, rien n'est réécrit. Voir la section
  « Extraction des closures » ci-dessous.

- `map_getvalue.py::robust_contains` (lignes 15-70) — définie au niveau
  module, importable directement.

Bootstrap Django nécessaire : `map_add.py` et `map_getvalue.py` importent
tous deux `rest_framework.decorators.api_view` et `drf_yasg.utils
.swagger_auto_schema`/`drf_yasg.openapi` au niveau module, comme
`endpoints/buildings/*.py` (cf. `test_buildings_pure.py`, même justification).

Impasses documentées (pas de test au prix d'une valeur devinée) :
- `pyproj` est confirmé présent (`backend/requirements.txt:57`), donc
  `convert_coords`/`convert_geometry` SONT testées — mais uniquement via une
  transformation CRS -> même CRS (EPSG:4326 -> EPSG:4326), dont le résultat
  identité est un comportement documenté de PROJ/pyproj et donc justifiable
  à la main, contrairement à une vraie reprojection (Lambert93 -> WGS84)
  dont la valeur numérique exacte ne se calcule pas sans exécuter pyproj.
- `robust_contains` sur une géométrie invalide (polygone auto-intersectant,
  "bowtie") : le code a un traitement explicite (branche `is_valid` ->
  fallback manuel), donc testé — mais seulement avec un point très éloigné
  de tous les sommets, dont le rejet est vrai sous n'importe quelle
  interprétation possible de l'auto-intersection. Le comportement de GEOS
  sur un point interne/ambigu d'une géométrie invalide n'est pas un fait
  documenté qu'on puisse citer sans exécuter le code pour le découvrir :
  non testé, volontairement.

Suit la convention du dépôt (script autonome, `check`/`check_close`
empilant dans `failures`, `sys.exit(1)` final).

Exécution : `python test_maps_pure.py` depuis ce dossier.
"""
import os
import re
import sys
import types

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from pyabcd.api.v1.endpoints.maps import map_add  # noqa: E402
from pyabcd.api.v1.endpoints.maps import map_getvalue  # noqa: E402
from shapely.geometry import Point  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def check_close(desc, expected, actual, tol=1e-6):
    if actual is None or abs(actual - expected) > tol:
        failures.append(f"{desc}: attendu {expected!r} (±{tol}), obtenu {actual!r}")


# ===========================================================================
# Extraction des closures imbriquées dans map_add.upload_geojson
# ===========================================================================

def _nested_code(outer_func, name):
    """Retrouve le code compilé d'un `def` imbriqué dans le corps
    d'`outer_func`, via `co_consts` de son propre code object. C'est le VRAI
    bytecode de la fonction telle qu'écrite dans map_add.py — rien n'est
    réécrit ni réimplémenté ici."""
    for const in outer_func.__code__.co_consts:
        if isinstance(const, types.CodeType) and const.co_name == name:
            return const
    raise LookupError(f"fonction imbriquée {name!r} introuvable dans {outer_func.__qualname__}")


def _rebuild(code, cells_by_name, argdefs=None):
    """Reconstruit un objet fonction appelable à partir d'un code object
    imbriqué, en résolvant ses variables libres (`co_freevars`) par des
    cellules de closure fournies par NOM (l'ordre réel de `co_freevars` n'a
    pas besoin d'être connu à l'avance : on le relit sur `code` lui-même, donc
    aucune hypothèse d'ordre ne peut faire échouer le branchement)."""
    closure = tuple(cells_by_name[n] for n in code.co_freevars) or None
    return types.FunctionType(code, map_add.__dict__, code.co_name, argdefs, closure)


_outer = map_add.upload_geojson

# extract_epsg : sa seule variable libre est `re` — importé LOCALEMENT dans
# upload_geojson (ligne 121, `import re`), donc local à cette fonction (pas
# le `import re` du haut du module) : c'est pour ça que c'est une fermeture,
# comme le signale l'énoncé de la tâche.
extract_epsg = _rebuild(_nested_code(_outer, 'extract_epsg'), {'re': types.CellType(re)})
check("extract_epsg n'a bien qu'une seule variable libre ('re')",
      ('re',), _nested_code(_outer, 'extract_epsg').co_freevars)

# point_in_polygon : aucune variable libre (n'utilise que des builtins).
point_in_polygon = _rebuild(_nested_code(_outer, 'point_in_polygon'), {})
_cell_pip = types.CellType(point_in_polygon)

# geometries_contain_point / get_polygon_sample_points : dépendent toutes
# deux de point_in_polygon. get_polygon_sample_points a un paramètre par
# défaut `num_points=9` (lu directement depuis la signature en ligne 213 du
# fichier source, jamais exécuté pour l'obtenir).
geometries_contain_point = _rebuild(
    _nested_code(_outer, 'geometries_contain_point'), {'point_in_polygon': _cell_pip})
get_polygon_sample_points = _rebuild(
    _nested_code(_outer, 'get_polygon_sample_points'), {'point_in_polygon': _cell_pip}, argdefs=(9,))
_cell_gcp = types.CellType(geometries_contain_point)
_cell_gpsp = types.CellType(get_polygon_sample_points)

# geometries_intersect_robust : dépend des trois précédentes.
geometries_intersect_robust = _rebuild(
    _nested_code(_outer, 'geometries_intersect_robust'),
    {'point_in_polygon': _cell_pip, 'geometries_contain_point': _cell_gcp,
     'get_polygon_sample_points': _cell_gpsp},
)

# convert_coords / convert_geometry : nécessitent pyproj, confirmé présent
# dans backend/requirements.txt (ligne 57). `convert_coords` est en outre
# récursive sur elle-même : sa propre cellule de closure est créée VIDE puis
# peuplée après coup (auto-référence).
from pyproj import Transformer as _RealTransformer  # noqa: E402

_cell_transformer = types.CellType(_RealTransformer)
_cell_convert_coords = types.CellType()
convert_coords = _rebuild(
    _nested_code(_outer, 'convert_coords'),
    {'Transformer': _cell_transformer, 'convert_coords': _cell_convert_coords},
)
_cell_convert_coords.cell_contents = convert_coords

convert_geometry = _rebuild(
    _nested_code(_outer, 'convert_geometry'), {'convert_coords': _cell_convert_coords})


# ===========================================================================
# map_add.get_bbox(geometry) — lignes 18-74
#   Renvoie (min(xs), max(xs), min(ys), max(ys)) — ATTENTION à l'ORDRE : ce
#   n'est PAS (xmin, ymin, xmax, ymax), l'ordre bbox GeoJSON standard, mais
#   (xmin, xmax, ymin, ymax). Toute erreur, absence de type reconnu, ou
#   coordonnées non exploitables renvoie (0, 0, 0, 0) plutôt que de lever.
# ===========================================================================

def test_get_bbox_point():
    print("--- get_bbox: Point ---")
    geom = {"type": "Point", "coordinates": [5, 7]}
    check("Point (5,7) -> (5,5,7,7)", (5, 5, 7, 7), map_add.get_bbox(geom))


def test_get_bbox_linestring():
    print("--- get_bbox: LineString ---")
    geom = {"type": "LineString", "coordinates": [[0, 0], [4, 3], [10, -2]]}
    check("LineString -> xmin=0,xmax=10,ymin=-2,ymax=3", (0, 10, -2, 3), map_add.get_bbox(geom))


def test_get_bbox_polygon_avec_trou():
    """Le code fait `coords.extend(ring)` pour CHAQUE anneau, trou compris
    (ligne 37-39) : les coordonnées du trou entrent dans le calcul de bbox,
    même si un trou est géométriquement inclus dans l'extérieur et ne change
    donc jamais le résultat numérique en pratique."""
    print("--- get_bbox: Polygon avec anneau intérieur (trou) ---")
    geom = {
        "type": "Polygon",
        "coordinates": [
            [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]],
            [[3, 3], [7, 3], [7, 7], [3, 7], [3, 3]],
        ],
    }
    check("Polygon avec trou -> bbox de l'extérieur (0,10,0,10)", (0, 10, 0, 10), map_add.get_bbox(geom))


def test_get_bbox_multipolygon():
    print("--- get_bbox: MultiPolygon (deux polygones disjoints) ---")
    geom = {
        "type": "MultiPolygon",
        "coordinates": [
            [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]],
            [[[100, 100], [110, 100], [110, 110], [100, 110], [100, 100]]],
        ],
    }
    check("MultiPolygon -> bbox englobant les deux polygones (0,110,0,110)",
          (0, 110, 0, 110), map_add.get_bbox(geom))


def test_get_bbox_cas_par_defaut():
    print("--- get_bbox: cas par défaut (0,0,0,0) ---")
    check("geometry=None -> (0,0,0,0)", (0, 0, 0, 0), map_add.get_bbox(None))
    check("geometry='pas un dict' -> (0,0,0,0)", (0, 0, 0, 0), map_add.get_bbox("pas un dict"))
    check("Point coordinates=[] (falsy) -> (0,0,0,0)",
          (0, 0, 0, 0), map_add.get_bbox({"type": "Point", "coordinates": []}))
    check("Point coordinates=[5] (longueur<2) -> (0,0,0,0)",
          (0, 0, 0, 0), map_add.get_bbox({"type": "Point", "coordinates": [5]}))
    check("type non reconnu ('GeometryCollection') -> (0,0,0,0)",
          (0, 0, 0, 0), map_add.get_bbox({"type": "GeometryCollection", "coordinates": [[1, 2]]}))


def test_get_bbox_filtrage_partiel_vs_total():
    """Découverte : un Point avec une coordonnée non numérique est rejeté
    EN BLOC (le garde-fou `isinstance(coordinates, list) and len>=2` sur
    Point ne filtre rien, il valide ou rejette tout, puis le filtre
    `valid_coords` élimine le seul point -> liste vide -> (0,0,0,0)).
    Une LineString avec UN SEUL point malformé parmi plusieurs, en revanche,
    ne perd QUE ce point : le filtre `valid_coords` opère élément par élément
    sur une liste déjà construite de plusieurs points."""
    print("--- get_bbox: filtrage total (Point) vs partiel (LineString) sur coordonnée invalide ---")
    check("Point avec coordonnée non numérique -> rejet total (0,0,0,0)",
          (0, 0, 0, 0), map_add.get_bbox({"type": "Point", "coordinates": ["a", 5]}))
    check("LineString [[1,2],[3]] -> seul [1,2] valide (len>=2), [3] filtré -> (1,1,2,2)",
          (1, 1, 2, 2), map_add.get_bbox({"type": "LineString", "coordinates": [[1, 2], [3]]}))


# ===========================================================================
# extract_epsg(crs_dict) — closure de upload_geojson, lignes 136-146
#   regex1 = EPSG[:\s]*([0-9]+) ; si échec, regex2 = EPSG::([0-9]+) ; sinon
#   'CRS84' in nom -> EPSG:4326 ; sinon défaut EPSG:4326.
#   DÉCOUVERTE : regex1 (`[:\s]*` = zéro ou plusieurs ':'/espaces) matche
#   DÉJÀ "EPSG::2154" (deux ':' consommés par le `*`) : regex2 est du code
#   mort, jamais atteint en pratique.
# ===========================================================================

def test_extract_epsg_urn_double_deux_points():
    print("--- extract_epsg: URN complet 'EPSG::2154' (matché par regex1, regex2 est du code mort) ---")
    crs = {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::2154"}}
    check("URN EPSG::2154 -> 'EPSG:2154'", "EPSG:2154", extract_epsg(crs))


def test_extract_epsg_forme_simple():
    print("--- extract_epsg: forme simple 'EPSG:4326' ---")
    crs = {"type": "name", "properties": {"name": "EPSG:4326"}}
    check("EPSG:4326 -> 'EPSG:4326'", "EPSG:4326", extract_epsg(crs))


def test_extract_epsg_espace_au_lieu_de_deux_points():
    print("--- extract_epsg: 'EPSG 2154' avec espace (regex1 accepte aussi \\s) ---")
    crs = {"type": "name", "properties": {"name": "EPSG 2154"}}
    check("'EPSG 2154' -> 'EPSG:2154'", "EPSG:2154", extract_epsg(crs))


def test_extract_epsg_crs84():
    print("--- extract_epsg: CRS84 (pas de nombre EPSG dans le nom) -> EPSG:4326 ---")
    crs = {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}}
    check("URN CRS84 -> 'EPSG:4326'", "EPSG:4326", extract_epsg(crs))


def test_extract_epsg_absent_ou_vide():
    print("--- extract_epsg: crs absent (None) ou vide ({}) -> défaut EPSG:4326 ---")
    check("crs_dict=None -> 'EPSG:4326'", "EPSG:4326", extract_epsg(None))
    check("crs_dict={} -> 'EPSG:4326'", "EPSG:4326", extract_epsg({}))


def test_extract_epsg_nom_sans_epsg_ni_crs84():
    print("--- extract_epsg: nom quelconque sans EPSG ni CRS84 -> défaut EPSG:4326 ---")
    crs = {"type": "name", "properties": {"name": "Ma Projection Maison"}}
    check("nom sans EPSG/CRS84 -> 'EPSG:4326'", "EPSG:4326", extract_epsg(crs))


# ===========================================================================
# point_in_polygon(x, y, polygon_coords) — ray casting, closure lignes 164-184
#
# Dérivation à la main pour un rectangle fermé, sommets
# (min_x,min_y)->(max_x,min_y)->(max_x,max_y)->(min_x,max_y)->fermeture,
# en rejouant l'algorithme edge par edge (j = indice précédent) :
#  - edge "bas"  (min_x,min_y)->(max_x,min_y) : horizontale, ne bascule jamais
#    (yi==yj, la condition `(yi>y)!=(yj>y)` est toujours fausse) ;
#  - edge "haut" (min_x,max_y)->(max_x,max_y) : idem, jamais ;
#  - edge "droite" (verticale, x=max_x) : bascule ssi min_y<=y<max_y ET
#    x<max_x ;
#  - edge "gauche" (verticale, x=min_x) : bascule ssi min_y<=y<max_y ET
#    x<min_x.
# Combinées (XOR des deux seules edges qui basculent), le résultat net est :
#   inside(x,y) = (min_x <= x < max_x) AND (min_y <= y < max_y)
# — un rectangle demi-ouvert : bord bas et bord gauche INCLUS, bord haut et
# bord droit EXCLUS, un sommet hérite de ses deux bords. Vérifié pas à pas
# (trace edge par edge) pour le carré [0,10]x[0,10] ci-dessous.
# ===========================================================================

_carre = [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]  # anneau fermé, style GeoJSON


def test_point_in_polygon_interieur_et_exterieur():
    print("--- point_in_polygon: nettement dedans / nettement dehors ---")
    check("(5,5) nettement dedans -> True", True, point_in_polygon(5, 5, _carre))
    check("(15,15) nettement dehors -> True", False, point_in_polygon(15, 15, _carre))


def test_point_in_polygon_bords_et_sommets():
    """Comportement demi-ouvert dérivé ci-dessus, vérifié point par point :
    bord bas (5,0) et bord gauche (0,5) inclus ; bord haut (5,10) et bord
    droit (10,5) exclus ; le sommet (0,0) hérite de ses deux bords inclus
    (bas+gauche) -> True, le sommet (10,10) hérite de ses deux bords exclus
    (haut+droit) -> False."""
    print("--- point_in_polygon: bords et sommets (comportement demi-ouvert réel du code) ---")
    check("bord bas (5,0) -> True (inclus)", True, point_in_polygon(5, 0, _carre))
    check("bord gauche (0,5) -> True (inclus)", True, point_in_polygon(0, 5, _carre))
    check("bord haut (5,10) -> False (exclu)", False, point_in_polygon(5, 10, _carre))
    check("bord droit (10,5) -> False (exclu)", False, point_in_polygon(10, 5, _carre))
    check("sommet (0,0) [bas+gauche, inclus des deux côtés] -> True", True, point_in_polygon(0, 0, _carre))
    check("sommet (10,10) [haut+droit, exclus des deux côtés] -> False", False, point_in_polygon(10, 10, _carre))


def test_point_in_polygon_moins_de_3_sommets():
    print("--- point_in_polygon: polygone dégénéré (< 3 sommets) -> False ---")
    check("2 sommets seulement -> False", False, point_in_polygon(5, 5, [[0, 0], [1, 1]]))


# ===========================================================================
# geometries_contain_point(geometries, x, y) — closure lignes 186-211
#   Polygon : teste UNIQUEMENT coords[0] (anneau extérieur) ; MultiPolygon :
#   teste l'anneau extérieur de chaque polygone ; tout autre type est ignoré
#   (aucune intersection testée, cf. commentaire ligne 208-209).
#   DÉCOUVERTE : contrairement à map_getvalue.robust_contains (qui traite
#   explicitement les trous via Shapely), cette fonction ne consulte JAMAIS
#   les anneaux intérieurs (coords[1:]) — un point dans un trou est donc
#   déclaré "contenu" ici, alors qu'il ne le serait pas avec robust_contains.
# ===========================================================================

_carre_avec_trou = {
    "type": "Polygon",
    "coordinates": [
        [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]],
        [[3, 3], [7, 3], [7, 7], [3, 7], [3, 3]],
    ],
}


def test_geometries_contain_point_polygon_simple():
    print("--- geometries_contain_point: Polygon simple ---")
    check("(5,5) dans le carré -> True", True, geometries_contain_point([_carre_avec_trou], 5, 5))
    check("(20,20) hors du carré -> False", False, geometries_contain_point([{"type": "Polygon", "coordinates": [_carre]}], 20, 20))


def test_geometries_contain_point_ignore_les_trous():
    """Le point (5,5) est géométriquement DANS le trou [3,7]x[3,7] du
    polygone `_carre_avec_trou`, mais `geometries_contain_point` ne teste
    que l'anneau extérieur (coords[0]) : il est donc déclaré contenu quand
    même. Contraste volontaire avec test_robust_contains_polygone_avec_trou
    (map_getvalue.py) qui, lui, exclut correctement ce même point."""
    print("--- geometries_contain_point: DÉCOUVERTE - les trous ne sont jamais consultés ---")
    check("(5,5), dans le trou géométrique, reste 'contenu' (trou ignoré) -> True",
          True, geometries_contain_point([_carre_avec_trou], 5, 5))


def test_geometries_contain_point_multipolygon():
    print("--- geometries_contain_point: MultiPolygon (teste chaque polygone) ---")
    multi = {
        "type": "MultiPolygon",
        "coordinates": [
            [_carre],
            [[[100, 100], [110, 100], [110, 110], [100, 110], [100, 100]]],
        ],
    }
    check("(105,105), dans le 2e polygone seulement -> True", True, geometries_contain_point([multi], 105, 105))
    check("(50,50), dans aucun des deux -> False", False, geometries_contain_point([multi], 50, 50))


def test_geometries_contain_point_types_non_geres_et_liste_vide():
    print("--- geometries_contain_point: LineString ignorée, liste vide -> False ---")
    check("liste vide -> False", False, geometries_contain_point([], 5, 5))
    check("LineString (type non géré, jamais d'intersection) -> False",
          False, geometries_contain_point([{"type": "LineString", "coordinates": [[0, 0], [10, 10]]}], 5, 5))


# ===========================================================================
# get_polygon_sample_points(coords, num_points=9) — closure lignes 213-237
#   Grille 3x3 FIXE dans la bbox de `coords` (num_points est un paramètre
#   mort : jamais utilisé dans le corps, la grille est toujours 3x3=9,
#   quelle que soit sa valeur) ; ne garde que les points qui passent
#   point_in_polygon (donc strictement à l'intérieur au sens demi-ouvert
#   dérivé plus haut).
#   Pour _carre = [0,10]x[0,10], grille aux abscisses/ordonnées {0,5,10} :
#   seuls (0,0),(0,5),(5,0),(5,5) passent le test (cf. dérivation
#   point_in_polygon ci-dessus), dans l'ordre d'itération (i puis j).
# ===========================================================================

def test_get_polygon_sample_points_carre():
    print("--- get_polygon_sample_points: grille 3x3 sur le carré [0,10]x[0,10] ---")
    check("4 points internes/bords inclus, dans l'ordre d'itération",
          [(0, 0), (0, 5), (5, 0), (5, 5)], get_polygon_sample_points(_carre))


def test_get_polygon_sample_points_moins_de_3_points():
    print("--- get_polygon_sample_points: moins de 3 points -> [] ---")
    check("2 points -> []", [], get_polygon_sample_points([[0, 0], [1, 1]]))


# ===========================================================================
# geometries_intersect_robust(old_geometry, new_geometries) — lignes 239-295
#   Échantillonne old_geometry (get_polygon_sample_points sur son anneau
#   extérieur) et teste chaque point contre new_geometries ; si rien ne
#   matche, fait le test inverse (échantillonne chaque new_geometry, teste
#   contre old_geometry). Ne gère (des deux côtés) que Polygon/MultiPolygon.
# ===========================================================================

_carre_b_chevauche = {"type": "Polygon", "coordinates": [[[5, 5], [15, 5], [15, 15], [5, 15], [5, 5]]]}
_carre_loin = {"type": "Polygon", "coordinates": [[[100, 100], [110, 100], [110, 110], [100, 110], [100, 100]]]}
_carre_a = {"type": "Polygon", "coordinates": [_carre]}


def test_geometries_intersect_robust_chevauchement_partiel():
    """A=[0,10]x[0,10], B=[5,15]x[5,15] (chevauchement sur [5,10]x[5,10]).
    Échantillons de A : (0,0),(0,5),(5,0),(5,5). Contre la règle de B
    (5<=x<15 et 5<=y<15) : seul (5,5) est dans B -> True dès le 1er passage."""
    print("--- geometries_intersect_robust: deux carrés qui se chevauchent partiellement -> True ---")
    check("A et B se chevauchent -> True", True, geometries_intersect_robust(_carre_a, [_carre_b_chevauche]))


def test_geometries_intersect_robust_disjoints():
    """A=[0,10]x[0,10] et carré lointain [100,110]x[100,110] : aucun
    échantillon de A n'entre dans le lointain, ni l'inverse -> False."""
    print("--- geometries_intersect_robust: deux carrés disjoints -> False ---")
    check("A et le carré lointain ne se touchent pas -> False",
          False, geometries_intersect_robust(_carre_a, [_carre_loin]))


def test_geometries_intersect_robust_identiques():
    print("--- geometries_intersect_robust: deux polygones identiques -> True ---")
    check("A contre lui-même -> True", True, geometries_intersect_robust(_carre_a, [_carre_a]))


def test_geometries_intersect_robust_old_geometry_non_polygonale():
    """old_geometry de type Point : ni 'Polygon' ni 'MultiPolygon', donc
    aucun échantillon généré (1er passage vide) ET aucune des deux branches
    de test inverse (`old_type == 'Polygon'`/`'MultiPolygon'`) ne peut
    jamais matcher -> False quel que soit new_geometries."""
    print("--- geometries_intersect_robust: old_geometry de type Point (non géré) -> False ---")
    old_point = {"type": "Point", "coordinates": [5, 5]}
    check("old_geometry=Point -> False (jamais géré, même si B le recouvre)",
          False, geometries_intersect_robust(old_point, [_carre_a]))


def test_geometries_intersect_robust_old_geometry_absente_ou_vide():
    print("--- geometries_intersect_robust: old_geometry absente/vide -> False ---")
    check("old_geometry=None -> False", False, geometries_intersect_robust(None, [_carre_a]))
    check("old_geometry Polygon avec coordinates=[] -> False",
          False, geometries_intersect_robust({"type": "Polygon", "coordinates": []}, [_carre_a]))


# ===========================================================================
# convert_coords / convert_geometry — closures lignes 148-162, nécessitent
# pyproj (confirmé dans backend/requirements.txt:57). Testées UNIQUEMENT via
# une transformation CRS -> LUI-MÊME (EPSG:4326 -> EPSG:4326) : PROJ/pyproj
# documente qu'une transformation entre deux définitions identiques est une
# identité, ce qui est justifiable à la main sans exécuter de reprojection
# réelle (Lambert93 -> WGS84 ne l'est pas : non testé, cf. docstring de tête).
# ===========================================================================

def test_convert_coords_identite_meme_crs():
    print("--- convert_coords: EPSG:4326 -> EPSG:4326 (identité documentée par PROJ) ---")
    out = convert_coords([2.3522, 48.8566], "EPSG:4326")
    check_close("longitude inchangée", 2.3522, out[0], tol=1e-6)
    check_close("latitude inchangée", 48.8566, out[1], tol=1e-6)


def test_convert_coords_recursif_sur_liste_de_points():
    print("--- convert_coords: récursion sur une liste de points (style LineString) ---")
    out = convert_coords([[2.35, 48.85], [2.36, 48.86]], "EPSG:4326")
    check_close("premier point, x", 2.35, out[0][0], tol=1e-6)
    check_close("premier point, y", 48.85, out[0][1], tol=1e-6)
    check_close("second point, x", 2.36, out[1][0], tol=1e-6)
    check_close("second point, y", 48.86, out[1][1], tol=1e-6)


def test_convert_geometry_point_identite():
    print("--- convert_geometry: Point, EPSG:4326 -> EPSG:4326 ---")
    geom = convert_geometry({"type": "Point", "coordinates": [2.3522, 48.8566]}, "EPSG:4326")
    check("type conservé", "Point", geom["type"])
    check_close("x inchangé", 2.3522, geom["coordinates"][0], tol=1e-6)
    check_close("y inchangé", 48.8566, geom["coordinates"][1], tol=1e-6)


def test_convert_geometry_type_non_gere_et_cas_vides():
    print("--- convert_geometry: type non géré / geometry vide -> renvoyée telle quelle ---")
    gc = {"type": "GeometryCollection", "geometries": []}
    check("type non listé -> geometry renvoyée inchangée (identité d'objet)", gc, convert_geometry(gc, "EPSG:4326"))
    check("geometry=None -> None", None, convert_geometry(None, "EPSG:4326"))
    check("geometry={} (falsy) -> {}", {}, convert_geometry({}, "EPSG:4326"))


# ===========================================================================
# map_getvalue.robust_contains(geometry_data, point) — lignes 15-70
#   Polygon/MultiPolygon : construit un vrai shapely.Polygon(shell, holes) et
#   utilise `.contains()` (trous correctement exclus) ; autre type : fallback
#   générique `shape(...).contains(point)`. `.contains()` exclut le bord
#   (sémantique DE-9IM documentée de Shapely : le bord n'appartient pas à
#   l'intérieur) — comportement cité, pas deviné.
# ===========================================================================

_poly_avec_trou = {
    "type": "Polygon",
    "coordinates": [
        [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]],
        [[3, 3], [7, 3], [7, 7], [3, 7], [3, 3]],
    ],
}


def test_robust_contains_polygone_avec_trou():
    print("--- robust_contains: Polygon avec trou (trous correctement exclus, via Shapely) ---")
    check("(1,1) dans l'anneau, hors du trou -> True", True, map_getvalue.robust_contains(_poly_avec_trou, Point(1, 1)))
    check("(5,5) DANS le trou -> False", False, map_getvalue.robust_contains(_poly_avec_trou, Point(5, 5)))
    check("(20,20) hors de tout -> False", False, map_getvalue.robust_contains(_poly_avec_trou, Point(20, 20)))
    check("(0,5) sur le bord extérieur -> False (bord exclu de .contains())",
          False, map_getvalue.robust_contains(_poly_avec_trou, Point(0, 5)))
    check("(5,3) sur le bord du trou -> False (bord exclu)",
          False, map_getvalue.robust_contains(_poly_avec_trou, Point(5, 3)))


def test_robust_contains_multipolygon():
    print("--- robust_contains: MultiPolygon (chaque polygone testé) ---")
    multi = {
        "type": "MultiPolygon",
        "coordinates": [
            [_carre],
            [[[100, 100], [110, 100], [110, 110], [100, 110], [100, 100]]],
        ],
    }
    check("(105,105), 2e polygone -> True", True, map_getvalue.robust_contains(multi, Point(105, 105)))
    check("(50,50), dans aucun -> False", False, map_getvalue.robust_contains(multi, Point(50, 50)))


def test_robust_contains_type_non_polygonal_fallback_shape():
    """Un Point n'a, par définition OGC, aucun bord (son intérieur EST le
    point lui-même) : `.contains()` d'un point sur un point identique est
    donc True (comportement DE-9IM documenté, pas une exécution copiée)."""
    print("--- robust_contains: type non Polygon/MultiPolygon -> fallback shape().contains() ---")
    p = {"type": "Point", "coordinates": [5, 5]}
    check("Point contre le même point -> True", True, map_getvalue.robust_contains(p, Point(5, 5)))
    check("Point contre un point différent -> False", False, map_getvalue.robust_contains(p, Point(6, 6)))


def test_robust_contains_geometrie_malformee_double_echec():
    """geometry_data={} : `.get('type')` renvoie None (pas 'Polygon' ni
    'MultiPolygon') -> branche `else: shape(geometry_data)` -> lève (pas de
    clé 'type' exploitable par shape()) -> capturé par le except externe ->
    NOUVELLE tentative identique dans le except interne -> échoue pareil ->
    `except: return False`. Le résultat est déterministe (même appel raté
    deux fois de suite) sans dépendre du message d'erreur exact de shapely."""
    print("--- robust_contains: geometry_data={} -> double échec de shape() -> False ---")
    check("{} -> False", False, map_getvalue.robust_contains({}, Point(0, 0)))


def test_robust_contains_polygon_coordinates_vide():
    print("--- robust_contains: Polygon avec coordinates=[] -> False (garde explicite) ---")
    check("coordinates=[] -> False", False, map_getvalue.robust_contains({"type": "Polygon", "coordinates": []}, Point(0, 0)))


def test_robust_contains_geometrie_invalide_point_eloigne():
    """Polygone auto-intersectant ('bowtie') : `poly.is_valid` est False
    (une géométrie qui s'auto-intersecte n'est, par définition OGC, jamais
    simple/valide), ce qui déclenche la branche de secours manuelle
    (lignes 30-39/48-60). Seul un point très éloigné de tous les sommets est
    testé ici : son rejet est vrai sous n'importe quelle interprétation de
    l'auto-intersection retenue par GEOS. Le comportement sur un point
    interne/ambigu (proche du croisement) N'EST PAS testé : ce n'est pas un
    fait documenté qu'on puisse citer sans exécuter le code pour le
    découvrir, cf. impasse en tête de fichier."""
    print("--- robust_contains: polygone auto-intersectant, point éloigné -> False ---")
    bowtie = {"type": "Polygon", "coordinates": [[[0, 0], [10, 10], [10, 0], [0, 10], [0, 0]]]}
    check("point à (1000,1000), loin de tout sommet -> False",
          False, map_getvalue.robust_contains(bowtie, Point(1000, 1000)))


if __name__ == "__main__":
    test_get_bbox_point()
    test_get_bbox_linestring()
    test_get_bbox_polygon_avec_trou()
    test_get_bbox_multipolygon()
    test_get_bbox_cas_par_defaut()
    test_get_bbox_filtrage_partiel_vs_total()

    test_extract_epsg_urn_double_deux_points()
    test_extract_epsg_forme_simple()
    test_extract_epsg_espace_au_lieu_de_deux_points()
    test_extract_epsg_crs84()
    test_extract_epsg_absent_ou_vide()
    test_extract_epsg_nom_sans_epsg_ni_crs84()

    test_point_in_polygon_interieur_et_exterieur()
    test_point_in_polygon_bords_et_sommets()
    test_point_in_polygon_moins_de_3_sommets()

    test_geometries_contain_point_polygon_simple()
    test_geometries_contain_point_ignore_les_trous()
    test_geometries_contain_point_multipolygon()
    test_geometries_contain_point_types_non_geres_et_liste_vide()

    test_get_polygon_sample_points_carre()
    test_get_polygon_sample_points_moins_de_3_points()

    test_geometries_intersect_robust_chevauchement_partiel()
    test_geometries_intersect_robust_disjoints()
    test_geometries_intersect_robust_identiques()
    test_geometries_intersect_robust_old_geometry_non_polygonale()
    test_geometries_intersect_robust_old_geometry_absente_ou_vide()

    test_convert_coords_identite_meme_crs()
    test_convert_coords_recursif_sur_liste_de_points()
    test_convert_geometry_point_identite()
    test_convert_geometry_type_non_gere_et_cas_vides()

    test_robust_contains_polygone_avec_trou()
    test_robust_contains_multipolygon()
    test_robust_contains_type_non_polygonal_fallback_shape()
    test_robust_contains_geometrie_malformee_double_echec()
    test_robust_contains_polygon_coordinates_vide()
    test_robust_contains_geometrie_invalide_point_eloigne()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
