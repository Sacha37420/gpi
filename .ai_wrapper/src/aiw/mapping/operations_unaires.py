"""Transformations unaires géométriques (to_do §4.2, dossier C) : une carte
en entrée, calcul fondé sur la géométrie, une carte en sortie.

**Les 16 opérations de cette famille sont toutes livrées ici** (`voronoi`,
ajoutée le 2026-09-30 pour paver les mailles d'une grille, compris). Onze étaient
déjà proprement `family=geometrie` dans le catalogue actuel : tampon,
centroide, point_interieur, simplifier, enveloppe_convexe,
emprise_rectangulaire, reparer, eclater, regrouper, densifier, fusionner.
Quatre de plus, achevées dans ce même lot :

- `grille` — le dossier C l'a signalée comme un cas à part : elle ne lit
  l'entrée que pour son emprise globale, jamais ses entités. C'est un
  générateur paramétré par une `Extent` (§1.1, interdit n°1), pas une
  transformation d'entités existantes. **Elle exige `ctx.emprise` déjà
  résolue** — un `Extent` d'`aiw.mapping.extent`, réemployé tel quel plutôt
  que réécrit (dossier B) — jamais une étendue devinée sur la carte passée
  en entrée. Résoudre une désignation brute (`from_layer`/`from_feature`/
  `literal`) suppose un registre de couches nommées que ce lot n'a pas :
  c'est le travail du futur chantier (lot 5), qui appellera
  `resolve_extent()` avant de construire ce contexte.
- `filter_emprise` — même exigence : `ctx.emprise` déjà résolue, jamais des
  bornes saisies en paramètre nu.
- `mesures_geometriques`, `densite` — reclassées ici par le dossier C (leur
  calcul se fonde sur la géométrie, même si elles écrivent un attribut).
  Portées sans changement de comportement.

**Réemploi, pas réécriture.** Les fonctions de bas niveau
(`geometry_report`, `counted`, `empty_warning`, `positive`, `require_metric`,
`schema_for`) viennent d'`aiw.mapping.operations._common`, inchangées :
elles opèrent par duck-typing sur `.frame` / `.schema` / `.crs` /
`.layer_id`, que `CarteVecteur` porte tous (`CodeEPSG.__str__` rend
`require_metric` compatible sans adaptation). L'objet `Extent` vient
d'`aiw.mapping.extent`, également réemployé tel quel (dossier B) : ce lot
n'en fabrique pas de version `mapping_refonte`-spécifique, exactement comme
`CarteGeree.depuis_fichier` enveloppe `aiw.mapping.readers` sans le
réécrire. Les appels géométriques eux-mêmes (`.buffer()`, `.centroid`,
`.simplify()`...) sont de simples appels shapely/geopandas, réécrits ici
plutôt qu'importés : ce ne sont pas des fonctions à réemployer, ce sont des
lignes de bibliothèque, comme dans le fichier qu'elles remplacent.

**Catalogue fermé, séparé de celui d'`aiw.mapping`** (§3.5) : ce module ne
s'enregistre pas dans `aiw.mapping.operations.CATALOG`, qui reste celui de
l'ancien paquet pendant la période « à côté » (arbitrage n°1).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..errors import MappingError
from .attributs import ADDITIF, FIXE, INTENSIF, NON_RECONSTITUABLE
from .carte_geree import (
    PORTEE_CARTE,
    PORTEE_ENTITE,
    PORTEE_MORCEAU,
    PORTEES,
    CarteGeree,
)
from .carte_vecteur import CarteVecteur
from .primitives.extent import Extent
from .primitives.operations._common import (
    counted,
    empty_warning,
    geometry_report,
    positive,
    require_metric,
    schema_for,
)

_HINT = (
    "Le catalogue des transformations unaires géométriques est fermé : ce qui n'y "
    "figure pas n'existe pas. Un besoin non couvert se signale, il ne se contourne pas."
)

#: Styles de bout et de jointure d'un tampon — vocabulaire français du
#: catalogue, traduit vers shapely au dernier moment (repris tel quel
#: d'`aiw.mapping.operations.geometry`, ce sont des constantes, pas du code).
CAP_STYLES: dict[str, str] = {"rond": "round", "plat": "flat", "carre": "square"}
JOIN_STYLES: dict[str, str] = {"rond": "round", "biseau": "bevel", "angle": "mitre"}

DISSOLVE_AGGREGATIONS: tuple[str, ...] = (
    "compte",
    "somme",
    "moyenne",
    "mediane",
    "min",
    "max",
    "premier",
)
_PANDAS_AGG: dict[str, str] = {
    "compte": "count",
    "somme": "sum",
    "moyenne": "mean",
    "mediane": "median",
    "min": "min",
    "max": "max",
    "premier": "first",
}

#: Formes de maille d'une grille (repris tel quel d'`aiw.mapping.operations.geometry`).
GRID_SHAPES: tuple[str, ...] = ("carre", "hexagone")

#: Unités de surface pour une densité, et leur valeur en mètres carrés.
UNITES_SURFACE: dict[str, float] = {"m2": 1.0, "ha": 10_000.0, "km2": 1_000_000.0}


@dataclass
class ContexteUnaire:
    """Ce qu'une opération unaire reçoit : la carte gérée, le morceau du pas.

    **Deux objets, et la distinction est le cœur du contrat.** `carte` est le
    gestionnaire : il possède la couche entière, sait son emprise, sa table
    d'attributs et ses sous-cartes, mais ne charge rien de lui-même. `morceau`
    est ce que le pilote a chargé **pour ce pas-ci** — une sous-carte, ou une
    sous-carte et ses voisines recollées quand l'opération réclame des entités
    entières.

    Une opération lit ses entités dans `morceau` et ses faits globaux dans
    `carte`. Elle n'appelle jamais `carte.charger()` : décider de charger est
    le rôle du pilote, et une opération qui s'en chargerait rendrait la
    consommation mémoire du chantier imprévisible — exactement ce que la
    séparation des deux objets existe pour empêcher.
    """

    carte: CarteGeree
    morceau: CarteVecteur
    params: dict[str, Any] = field(default_factory=dict)
    #: Emprise **déjà résolue**, jamais une désignation brute : `grille` et
    #: `filter_emprise` en ont besoin, les onze autres l'ignorent. Résoudre
    #: `{"from_layer": ...}` suppose un registre de couches nommées que ce
    #: lot n'a pas (§ docstring du module) — c'est le rôle du futur chantier.
    emprise: Extent | None = None

    def param(self, nom: str, defaut: Any = None, *, requis: bool = False) -> Any:
        if nom not in self.params or self.params[nom] is None:
            if requis:
                raise MappingError(f"Le paramètre '{nom}' est obligatoire.", hint=_HINT)
            return defaut
        return self.params[nom]

    def choice(self, nom: str, valeurs: tuple[str, ...], defaut: str = "") -> str:
        brut = str(self.param(nom, defaut) or defaut).strip().lower()
        if brut not in valeurs:
            raise MappingError(
                f"'{nom}' vaut {brut!r} ; attendu : {', '.join(valeurs)}.", hint=_HINT
            )
        return brut


@dataclass
class ResultatOperation:
    """Ce qu'une opération rend : une carte, ce qu'elle a fait, ce qu'elle avoue.

    `report` porte les comptes qui rendent l'opération vérifiable (interdit
    n°10) ; `applied` porte les paramètres **réellement appliqués**, pas ceux
    demandés — même discipline que `Lineage.add_step()`, dont un futur
    contrôleur (lot 5) alimentera l'entrée avec ces deux champs.
    """

    frame: Any
    schema: list[dict[str, Any]]
    report: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    applied: dict[str, Any] = field(default_factory=dict)
    #: Type d'attribut de **chaque** colonne que l'opération crée, par nom
    #: interne. Vide quand elle n'en crée aucune. Une colonne créée qui
    #: n'y figure pas fait échouer l'étape avant qu'elle ne soit écrite
    #: (`carte_geree.table_de_sortie`) : voir sa docstring pour le motif.
    types_crees: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class OperationUnaire:
    """Une entrée du catalogue : un nom, un résumé, une portée, un exécutant.

    `portee` dit **de quoi l'opération a besoin pour être juste**, et c'est le
    pilote qui la lit, pas le corps de l'opération. Un tampon posé sur un
    morceau borderait la coupure ; il déclare `entite` et reçoit une entité
    recollée. Une réparation ne dépend que du morceau qu'elle répare ; elle
    déclare `morceau` et le parcours reste borné en mémoire. Une fusion dépend
    de toutes les entités ; elle déclare `carte`, et ce mot est la seule
    annonce que la mémoire ne sera pas bornée à ce pas-là.
    """

    name: str
    summary: str
    portee: str
    run: Callable[[ContexteUnaire], ResultatOperation]


_OPERATIONS: dict[str, OperationUnaire] = {}


def operation_unaire(name: str, summary: str, portee: str) -> Callable[[Callable], Callable]:
    """Inscrit une fonction au catalogue fermé, contrat en tête (même patron
    que `aiw.mapping.operations.operation()`).

    `portee` est **obligatoire** et sans défaut. Un défaut aurait forcément été
    `morceau`, la plus permissive : toute opération dont on aurait oublié de
    réfléchir à la portée se serait alors exécutée sur des morceaux coupés, en
    rendant un résultat plausible et faux sans qu'aucune erreur ne le signale.
    """

    if portee not in PORTEES:
        raise MappingError(
            f"Portée inconnue pour '{name}' : {portee!r}. Portées : {', '.join(PORTEES)}.",
            hint=_HINT,
        )

    def decorer(fonction: Callable[[ContexteUnaire], ResultatOperation]) -> Callable:
        if name in _OPERATIONS:
            raise MappingError(f"Opération unaire '{name}' déjà inscrite.", hint=_HINT)
        _OPERATIONS[name] = OperationUnaire(
            name=name, summary=summary, portee=portee, run=fonction
        )
        return fonction

    return decorer


def operations_unaires() -> dict[str, OperationUnaire]:
    """Le catalogue, tel qu'il est au moment de l'appel (même précaution que
    `objects.carte_classes()` : un instantané, jamais un nom réassigné)."""
    return dict(_OPERATIONS)


def get(nom: Any) -> OperationUnaire:
    """Opération du catalogue, ou refus qui liste les opérations réelles."""
    demande = str(nom or "").strip()
    if demande in _OPERATIONS:
        return _OPERATIONS[demande]
    connues = ", ".join(sorted(_OPERATIONS)) or "(catalogue vide)"
    raise MappingError(f"Opération inconnue : {nom!r}. Opérations : {connues}.", hint=_HINT)


def _geometrie(carte: CarteVecteur, nouvelles: Any) -> Any:
    """Remplace la géométrie d'une couche sans toucher à ses attributs."""
    nom = carte.frame.geometry.name
    sortie = carte.frame.copy()
    sortie[nom] = nouvelles
    return sortie.set_geometry(nom)


# ============================================================================ tampon


@operation_unaire("tampon", "Zone tampon en mètres autour de chaque entité.", PORTEE_ENTITE)
def tampon(ctx: ContexteUnaire) -> ResultatOperation:
    """Tampon en mètres. Une distance négative érode, et se signale."""
    carte = ctx.morceau
    require_metric(carte, "tampon")
    distance = float(ctx.param("distance_m", requis=True))
    segments = int(ctx.param("segments", 16) or 16)
    bout = ctx.choice("style_bout", tuple(CAP_STYLES), "rond")
    jointure = ctx.choice("style_jointure", tuple(JOIN_STYLES), "rond")

    sortie = _geometrie(
        carte,
        carte.frame.geometry.buffer(
            distance,
            resolution=segments,
            cap_style=CAP_STYLES[bout],
            join_style=JOIN_STYLES[jointure],
        ),
    )
    rapport = geometry_report(sortie)
    avertissements: list[str] = []
    if distance < 0:
        avertissements.append(
            f"Distance négative ({distance} m) : c'est une érosion. "
            f"{rapport['n_geometries_vides']} entité(s) en ressortent vides."
        )
    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, carte.schema),
        report={"distance_m": distance, "segments": segments, **rapport},
        warnings=avertissements,
        applied={
            "distance_m": distance,
            "segments": segments,
            "style_bout": bout,
            "style_jointure": jointure,
        },
    )


@operation_unaire(
    "centroide",
    "Centre de gravité de chaque entité. Peut tomber hors du polygone.",
    PORTEE_ENTITE,
)
def centroide(ctx: ContexteUnaire) -> ResultatOperation:
    carte = ctx.morceau
    sortie = _geometrie(carte, carte.frame.geometry.centroid)
    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, carte.schema),
        report=geometry_report(sortie),
        warnings=[
            "Un centroïde n'est pas garanti à l'intérieur de sa forme : sur une géométrie "
            "concave il tombe dehors. Utilise point_interieur si le point doit y être."
        ],
    )


@operation_unaire(
    "point_interieur", "Un point garanti à l'intérieur de chaque entité.", PORTEE_ENTITE
)
def point_interieur(ctx: ContexteUnaire) -> ResultatOperation:
    carte = ctx.morceau
    sortie = _geometrie(carte, carte.frame.geometry.representative_point())
    return ResultatOperation(
        frame=sortie, schema=schema_for(sortie, carte.schema), report=geometry_report(sortie)
    )


@operation_unaire(
    "simplifier", "Simplifie les contours à une tolérance donnée, en mètres.", PORTEE_ENTITE
)
def simplifier(ctx: ContexteUnaire) -> ResultatOperation:
    """Douglas-Peucker, topologie préservée par défaut — sans quoi les
    polygones voisins se décollent (voir le module qu'elle remplace)."""
    carte = ctx.morceau
    require_metric(carte, "simplifier")
    tolerance = positive(ctx.param("tolerance_m", requis=True), "tolerance_m")
    preserver = bool(ctx.param("preserver_topologie", True))

    sortie = _geometrie(carte, carte.frame.geometry.simplify(tolerance, preserve_topology=preserver))
    avertissements = []
    if not preserver:
        avertissements.append(
            "Topologie non préservée : les polygones voisins ne partagent plus leur "
            "frontière, et il reste des liserés entre eux."
        )
    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, carte.schema),
        report={"tolerance_m": tolerance, "preserver_topologie": preserver, **geometry_report(sortie)},
        warnings=avertissements,
        applied={"tolerance_m": tolerance, "preserver_topologie": preserver},
    )


@operation_unaire("enveloppe_convexe", "Enveloppe convexe de chaque entité.", PORTEE_ENTITE)
def enveloppe_convexe(ctx: ContexteUnaire) -> ResultatOperation:
    carte = ctx.morceau
    sortie = _geometrie(carte, carte.frame.geometry.convex_hull)
    return ResultatOperation(
        frame=sortie, schema=schema_for(sortie, carte.schema), report=geometry_report(sortie)
    )


@operation_unaire("emprise_rectangulaire", "Rectangle englobant de chaque entité.", PORTEE_ENTITE)
def emprise_rectangulaire(ctx: ContexteUnaire) -> ResultatOperation:
    carte = ctx.morceau
    sortie = _geometrie(carte, carte.frame.geometry.envelope)
    return ResultatOperation(
        frame=sortie, schema=schema_for(sortie, carte.schema), report=geometry_report(sortie)
    )


@operation_unaire(
    "reparer",
    "Répare les géométries invalides. Le compte des touchées est rendu.",
    PORTEE_MORCEAU,
)
def reparer(ctx: ContexteUnaire) -> ResultatOperation:
    import shapely

    carte = ctx.morceau
    geometries = carte.frame.geometry
    presentes = geometries[~geometries.isna()]
    avant = int((~presentes.is_valid).sum()) if len(presentes) else 0

    sortie = _geometrie(
        carte,
        geometries.apply(lambda g: shapely.make_valid(g) if g is not None and not g.is_valid else g),
    )
    restantes_serie = sortie.geometry[~sortie.geometry.isna()]
    restantes = int((~restantes_serie.is_valid).sum()) if len(restantes_serie) else 0

    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, carte.schema),
        report={
            "n_invalides_avant": avant,
            "n_reparees": max(avant - restantes, 0),
            "n_invalides_restantes": restantes,
            **geometry_report(sortie),
        },
        warnings=[
            f"{max(avant - restantes, 0)} géométrie(s) réparée(s) : leur forme a changé."
        ]
        if avant
        else [],
        applied={"methode": "make_valid"},
    )


@operation_unaire(
    "eclater", "Sépare les géométries multiples en une entité par partie.", PORTEE_CARTE
)
def eclater(ctx: ContexteUnaire) -> ResultatOperation:
    carte = ctx.morceau
    sortie = carte.frame.explode(index_parts=False).reset_index(drop=True)
    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, carte.schema),
        report=counted(len(carte.frame), len(sortie), **geometry_report(sortie)),
        warnings=[
            "Les attributs ont été recopiés sur chaque partie : ne somme pas un champ "
            "après un éclatement."
        ],
    )


@operation_unaire(
    "regrouper",
    "Regroupe en multipart les entités qui partagent tous leurs attributs.",
    PORTEE_CARTE,
)
def regrouper(ctx: ContexteUnaire) -> ResultatOperation:
    carte = ctx.morceau
    colonnes = carte.colonnes()
    if not colonnes:
        raise MappingError(
            "La couche n'a aucun attribut : regrouper la réduirait à une seule entité "
            "sans qu'aucun critère ne l'ait décidé. Utilise fusionner si c'est voulu.",
            hint=_HINT,
        )
    sortie = carte.frame.dissolve(by=colonnes, as_index=False)
    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, carte.schema),
        report=counted(len(carte.frame), len(sortie), champs=colonnes, **geometry_report(sortie)),
        applied={"champs": colonnes},
    )


@operation_unaire(
    "densifier",
    "Ajoute des sommets pour qu'aucun segment ne dépasse un pas donné.",
    PORTEE_MORCEAU,
)
def densifier(ctx: ContexteUnaire) -> ResultatOperation:
    import shapely

    carte = ctx.morceau
    require_metric(carte, "densifier")
    pas = positive(ctx.param("pas_m", requis=True), "pas_m")

    sortie = _geometrie(
        carte,
        carte.frame.geometry.apply(
            lambda g: None if g is None else shapely.segmentize(g, max_segment_length=pas)
        ),
    )
    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, carte.schema),
        report={"pas_m": pas, **geometry_report(sortie)},
        applied={"pas_m": pas},
    )


@operation_unaire(
    "fusionner",
    "Fusionne les entités par champs. Les attributs non agrégés sont abandonnés.",
    PORTEE_CARTE,
)
def fusionner(ctx: ContexteUnaire) -> ResultatOperation:
    """Dissolution par champs, avec abandon **explicite** du reste — jamais
    la première valeur venue gardée en silence."""
    carte = ctx.morceau
    champs = ctx.param("champs", requis=True)
    if not isinstance(champs, list) or not champs:
        raise MappingError("'champs' doit être une liste non vide.", hint=_HINT)
    par = [carte.column(nom) for nom in champs]

    demandes = ctx.param("agregations", {}) or {}
    if not isinstance(demandes, dict):
        raise MappingError("'agregations' doit associer un champ à une mesure.", hint=_HINT)

    agregations: dict[str, str] = {}
    for champ, mesure in demandes.items():
        interne = carte.column(champ)
        nom_mesure = str(mesure).strip().lower()
        if nom_mesure not in DISSOLVE_AGGREGATIONS:
            raise MappingError(
                f"Agrégation inconnue pour '{champ}' : {mesure!r}. Attendu : "
                f"{', '.join(DISSOLVE_AGGREGATIONS)}.",
                hint=_HINT,
            )
        agregations[interne] = _PANDAS_AGG[nom_mesure]

    abandonnes = [c for c in carte.colonnes() if c not in par and c not in agregations]
    travail = carte.frame.drop(columns=abandonnes) if abandonnes else carte.frame
    sortie = travail.dissolve(by=par, aggfunc=agregations or "first", as_index=False)

    avertissements: list[str] = []
    if abandonnes:
        avertissements.append(
            f"{len(abandonnes)} champ(s) abandonné(s) faute d'agrégation déclarée : "
            f"{', '.join(carte.source_name(c) for c in abandonnes)}."
        )

    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, carte.schema),
        report=counted(
            len(carte.frame),
            len(sortie),
            champs=[carte.source_name(c) for c in par],
            agregations={carte.source_name(k): v for k, v in agregations.items()},
            champs_abandonnes=[carte.source_name(c) for c in abandonnes],
        ),
        warnings=avertissements,
        applied={"champs": par, "agregations": agregations},
    )


# ============================================================================ voronoi

#: Formes de la limite d'une cellule de Voronoï autour de son point.
VORONOI_LIMITES: tuple[str, ...] = ("carre", "disque")


@operation_unaire(
    "voronoi",
    "Cellule de Voronoï de chaque point, bornée à une distance donnée. Pavage sans trou.",
    PORTEE_CARTE,
)
def voronoi(ctx: ContexteUnaire) -> ResultatOperation:
    """Une cellule par point : la zone plus proche de lui que de tout autre.

    **Portée `carte`** : une cellule dépend de tous ses voisins, la calculer
    sur un morceau coupé la ferait s'étendre jusqu'à la coupure. Le pilote
    rend donc la couche entière.

    **`limite_m` est obligatoire.** En bordure du semis -- une côte, une
    frontière --, une cellule de Voronoï n'a pas de voisin pour la fermer :
    elle s'étendrait jusqu'au cadre du calcul, c'est-à-dire n'importe où.
    Chaque cellule est donc coupée par un carré (ou un disque) de demi-côté
    `limite_m` centré sur son point. À l'intérieur d'un semis plus dense que
    la limite, rien n'est coupé : les cellules restent jointives. Le rapport
    compte celles qui l'ont été.

    Sur une grille régulière, les cellules intérieures sont les mailles
    elles-mêmes -- mais jointives par construction, là où un tampon carré
    posé point par point laisse des jours dès que les coordonnées sont
    arrondies.
    """
    import shapely
    from shapely.geometry import MultiPoint, box

    carte = ctx.morceau
    require_metric(carte, "voronoi")
    limite = positive(ctx.param("limite_m", requis=True), "limite_m")
    forme = ctx.choice("forme_limite", VORONOI_LIMITES, "carre")

    geometries = carte.frame.geometry
    absentes = int((geometries.isna() | geometries.is_empty).sum())
    if absentes:
        raise MappingError(
            f"{absentes} entité(s) sans géométrie : un point absent n'a pas de cellule, et "
            "l'omettre agrandirait en silence celles de ses voisins.",
            hint=_HINT,
        )
    types = sorted(set(geometries.geom_type))
    if types != ["Point"]:
        raise MappingError(
            f"'voronoi' pave autour de points ; la couche porte : {', '.join(types)}. "
            "Passe d'abord par centroide ou point_interieur si c'est voulu.",
            hint=_HINT,
        )
    if len(geometries) < 2:
        raise MappingError("'voronoi' demande au moins deux points.", hint=_HINT)
    doublons = int(geometries.to_wkb().duplicated().sum())
    if doublons:
        raise MappingError(
            f"{doublons} point(s) en double : deux points confondus partagent une seule "
            "cellule, et l'un des deux n'en aurait pas. Dédoublonne la source d'abord.",
            hint=_HINT,
        )

    points = list(geometries)
    minx, miny, maxx, maxy = geometries.total_bounds
    cadre = box(minx - 2 * limite, miny - 2 * limite, maxx + 2 * limite, maxy + 2 * limite)
    cellules = list(shapely.voronoi_polygons(MultiPoint(points), extend_to=cadre).geoms)

    # Rattachement cellule -> point par index spatial : l'ordre de sortie de
    # `voronoi_polygons` ne suit l'entrée qu'avec `ordered=True`, absent avant
    # shapely 2.1. Chaque point est strictement intérieur à exactement une cellule.
    arbre = shapely.STRtree(cellules)
    indices_points, indices_cellules = arbre.query(points, predicate="within")
    if len(set(indices_points)) != len(points) or len(indices_points) != len(points):
        raise MappingError(
            f"Rattachement des cellules incomplet : {len(set(indices_points))} point(s) "
            f"sur {len(points)} ont trouvé une cellule unique. Le semis est peut-être "
            "dégénéré (points alignés, quasi confondus).",
            hint=_HINT,
        )
    par_point = dict(zip(indices_points.tolist(), indices_cellules.tolist(), strict=True))

    bornees = []
    n_coupees = 0
    for i, point in enumerate(points):
        cellule = cellules[par_point[i]]
        if forme == "carre":
            borne = box(point.x - limite, point.y - limite, point.x + limite, point.y + limite)
        else:
            borne = point.buffer(limite, resolution=16)
        # Une cellule que la limite couvre reste intacte, sans intersection :
        # recalculer sa forme la ferait bouger au bruit de flottant près, et
        # deux voisines ne partageraient plus exactement leur frontière.
        if borne.covers(cellule):
            bornees.append(cellule)
        else:
            n_coupees += 1
            bornees.append(cellule.intersection(borne))

    sortie = _geometrie(carte, bornees)
    avertissements: list[str] = []
    if n_coupees:
        avertissements.append(
            f"{n_coupees} cellule(s) sur {len(points)} coupée(s) par la limite de {limite} m "
            f"({forme}) : ce sont les cellules de bord du semis -- ou toutes, si la limite "
            "est plus courte que la demi-distance entre voisins. Elles ne s'étendent pas "
            "jusqu'à la médiatrice."
        )
    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, carte.schema),
        report={
            "limite_m": limite,
            "forme_limite": forme,
            "n_points": len(points),
            "n_cellules_coupees": n_coupees,
            **geometry_report(sortie),
        },
        warnings=avertissements,
        applied={"limite_m": limite, "forme_limite": forme},
    )


# ============================================================================ grille


def _mailles(
    minx: float, miny: float, maxx: float, maxy: float, maille: float, forme: str
) -> list[Any]:
    """Pavage de l'emprise. Déterministe : même entrée, même sortie, même ordre.

    Reprise à l'identique d'`aiw.mapping.operations.geometry._mailles` : c'est
    du calcul géométrique pur (shapely), pas une fonction de plomberie du
    dépôt — même statut que `.buffer()`/`.centroid` plus haut, réécrite ici
    plutôt qu'importée depuis un module de famille qui n'est pas censé être
    réemployé (seul `_common.py` l'est).
    """
    import math

    from shapely.geometry import Polygon

    cellules: list[Any] = []
    if forme == "carre":
        colonnes = max(1, math.ceil((maxx - minx) / maille))
        lignes = max(1, math.ceil((maxy - miny) / maille))
        for ligne in range(lignes):
            for colonne in range(colonnes):
                x = minx + colonne * maille
                y = miny + ligne * maille
                cellules.append(
                    Polygon(
                        [
                            (x, y),
                            (x + maille, y),
                            (x + maille, y + maille),
                            (x, y + maille),
                        ]
                    )
                )
        return cellules

    # Hexagones pointe en haut : largeur = sqrt(3) * rayon, hauteur = 2 * rayon.
    # `maille` est le diametre du cercle inscrit, ce qui rend deux mailles
    # comparables entre les deux formes.
    rayon = maille / math.sqrt(3.0)
    pas_x = maille
    pas_y = 1.5 * rayon
    lignes = max(1, math.ceil((maxy - miny) / pas_y))
    colonnes = max(1, math.ceil((maxx - minx) / pas_x))
    for ligne in range(lignes):
        decalage = (maille / 2.0) if ligne % 2 else 0.0
        for colonne in range(colonnes):
            cx = minx + decalage + colonne * pas_x
            cy = miny + ligne * pas_y
            sommets = [
                (
                    cx + rayon * math.sin(math.pi / 3.0 * k),
                    cy + rayon * math.cos(math.pi / 3.0 * k),
                )
                for k in range(6)
            ]
            cellules.append(Polygon(sommets))
    return cellules


@operation_unaire(
    "grille",
    "Grille reguliere (carree ou hexagonale) sur une emprise designee. Geometrie pure, deterministe.",
    PORTEE_CARTE,
)
def grille(ctx: ContexteUnaire) -> ResultatOperation:
    """Grille sur une emprise **désignée**, jamais sur celle, implicite, de la carte.

    `ctx.morceau` ne sert qu'à porter le CRS de travail de l'exécution — ses
    entités ne sont jamais lues (dossier C : « elle ne lit l'entrée que pour
    son emprise globale, jamais ses entités »). L'emprise réelle vient de
    `ctx.emprise`, un `Extent` déjà résolu : voir la docstring du module pour
    pourquoi cette résolution n'a pas sa place ici.
    """
    carte = ctx.morceau
    require_metric(carte, "grille")
    if ctx.emprise is None:
        raise MappingError(
            "'grille' exige une emprise désignée (ctx.emprise) : un Extent déjà résolu, "
            "jamais une étendue devinée sur la carte. Désigne une couche, des entités, ou "
            "un littéral avec son origine.",
            hint=_HINT,
        )
    if str(carte.crs) != ctx.emprise.crs:
        raise MappingError(
            f"L'emprise est en {ctx.emprise.crs}, la carte '{carte.layer_id}' en "
            f"{carte.crs} : le CRS de travail d'une exécution ne change pas en cours de "
            "route. Reprojette l'emprise avant de construire ce contexte.",
            hint=_HINT,
        )
    maille = positive(ctx.param("maille_m", requis=True), "maille_m")
    forme = ctx.choice("forme", GRID_SHAPES, "carre")

    minx, miny, maxx, maxy = ctx.emprise.bounds
    cellules = _mailles(minx, miny, maxx, maxy, maille, forme)
    if not cellules:
        raise MappingError(
            f"La maille demandée ({maille} m) est plus grande que l'emprise : la grille "
            "serait vide.",
            hint=_HINT,
        )

    import geopandas as gpd

    sortie = gpd.GeoDataFrame(
        {"cellule": list(range(len(cellules)))}, geometry=cellules, crs=str(carte.crs)
    )
    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, [{"name": "cellule", "source_name": "cellule"}]),
        # Un numero de maille : il identifie, il ne se somme pas et ne se
        # moyenne pas. Et la grille ne nait pas d'entites coupees -- ses
        # cellules sont fabriquees, pas heritees.
        types_crees={"cellule": FIXE},
        report={
            "forme": forme,
            "maille_m": maille,
            "emprise": [round(v, 3) for v in (minx, miny, maxx, maxy)],
            "emprise_origine": ctx.emprise.origin,
            "n_cellules": len(cellules),
        },
        applied={"forme": forme, "maille_m": maille},
    )


# ============================================================================ filter_emprise


@operation_unaire(
    "filter_emprise",
    "Garde les entites qui intersectent une emprise designee.",
    PORTEE_MORCEAU,
)
def filter_emprise(ctx: ContexteUnaire) -> ResultatOperation:
    """Filtre par une emprise **désignée**, jamais saisie en quatre nombres nus."""
    carte = ctx.morceau
    if ctx.emprise is None:
        raise MappingError(
            "'filter_emprise' exige une emprise désignée (ctx.emprise), jamais quatre "
            "nombres saisis directement.",
            hint=_HINT,
        )
    if str(carte.crs) != ctx.emprise.crs:
        raise MappingError(
            f"L'emprise est en {ctx.emprise.crs}, la carte '{carte.layer_id}' en "
            f"{carte.crs} : le CRS de travail d'une exécution ne change pas en cours de "
            "route. Reprojette l'emprise avant de construire ce contexte.",
            hint=_HINT,
        )
    minx, miny, maxx, maxy = ctx.emprise.bounds
    retenues = carte.frame.cx[minx:maxx, miny:maxy]

    return ResultatOperation(
        frame=retenues,
        schema=schema_for(retenues, carte.schema),
        report=counted(
            len(carte.frame),
            len(retenues),
            emprise=[round(v, 3) for v in (minx, miny, maxx, maxy)],
            emprise_origine=ctx.emprise.origin,
        ),
        warnings=empty_warning(retenues, "filter_emprise"),
        applied={"emprise": [minx, miny, maxx, maxy]},
    )


# ============================================================================ mesures_geometriques


@operation_unaire(
    "mesures_geometriques",
    "Ajoute aire, perimetre ou longueur, en unites du CRS de travail.",
    PORTEE_ENTITE,
)
def mesures_geometriques(ctx: ContexteUnaire) -> ResultatOperation:
    """Aire en m², périmètre et longueur en m.

    **Conforme n'est pas équivalent.** Le Lambert 93 préserve les angles, pas
    exactement les surfaces : le biais reste petit sur la métropole, mais il
    existe, et une aire rendue ici n'est pas une mesure géodésique.
    """
    carte = ctx.morceau
    require_metric(carte, "mesures_geometriques")
    veut_aire = bool(ctx.param("aire", False))
    veut_perimetre = bool(ctx.param("perimetre", False))
    veut_longueur = bool(ctx.param("longueur", False))
    if not (veut_aire or veut_perimetre or veut_longueur):
        raise MappingError(
            "Demande au moins une mesure : aire, perimetre ou longueur.", hint=_HINT
        )

    sortie = carte.frame.copy()
    ajouts: list[dict[str, str]] = []
    # Les trois mesures ne se comportent pas de la meme facon au bord d'une
    # tuile, et c'est la seule difference qui compte ici : une aire et une
    # longueur se partagent entre les morceaux, un perimetre non -- couper
    # cree des bords qui n'existaient pas, donc aucune recombinaison ne
    # retrouve le perimetre d'origine.
    types: dict[str, str] = {}
    if veut_aire:
        sortie["aire_m2"] = carte.frame.geometry.area
        ajouts.append({"name": "aire_m2", "source_name": "aire_m2"})
        types["aire_m2"] = ADDITIF
    if veut_perimetre:
        sortie["perimetre_m"] = carte.frame.geometry.boundary.length
        ajouts.append({"name": "perimetre_m", "source_name": "perimetre_m"})
        types["perimetre_m"] = NON_RECONSTITUABLE
    if veut_longueur:
        sortie["longueur_m"] = carte.frame.geometry.length
        ajouts.append({"name": "longueur_m", "source_name": "longueur_m"})
        types["longueur_m"] = ADDITIF

    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, [*carte.schema, *ajouts]),
        types_crees=types,
        report={"mesures": [a["name"] for a in ajouts], "crs": str(carte.crs)},
        warnings=[
            f"Mesures calculées dans {carte.crs}, qui est conforme et non équivalent : les "
            "angles sont préservés, les surfaces le sont presque. Ce ne sont pas des "
            "mesures géodésiques."
        ],
        applied={"aire": veut_aire, "perimetre": veut_perimetre, "longueur": veut_longueur},
    )


# ============================================================================ densite


@operation_unaire("densite", "Rapporte un champ a la surface de chaque entite.", PORTEE_ENTITE)
def densite(ctx: ContexteUnaire) -> ResultatOperation:
    """Densité = champ / surface, dans l'unité demandée.

    Les entités d'aire nulle — un point, une ligne — rendent une densité
    manquante et non une division par zéro déguisée en infini.
    """
    import numpy as np

    carte = ctx.morceau
    require_metric(carte, "densite")
    champ = carte.column(ctx.param("champ", requis=True))
    unite = ctx.choice("unite_surface", tuple(UNITES_SURFACE), "km2")

    aires = carte.frame.geometry.area / UNITES_SURFACE[unite]
    nom = f"{champ}_par_{unite}"
    sortie = carte.frame.copy()
    sortie[nom] = np.where(aires > 0, carte.frame[champ] / aires.replace(0, np.nan), np.nan)

    sans_surface = int((aires <= 0).sum())
    avertissements = []
    if sans_surface:
        avertissements.append(
            f"{sans_surface} entite(s) n'ont pas de surface (point ou ligne) : leur "
            "densite reste manquante, elle n'est pas mise a zero."
        )

    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, [*carte.schema, {"name": nom, "source_name": nom}]),
        # Une densite est un rapport : elle se recopie a la decoupe et se
        # reconstitue par une moyenne ponderee par la surface, jamais par une
        # somme -- qui la multiplierait par le nombre de morceaux.
        types_crees={nom: INTENSIF},
        report={"champ": carte.source_name(champ), "unite_surface": unite, "sortie": nom},
        warnings=avertissements,
        applied={"champ": champ, "unite_surface": unite},
    )


__all__ = [
    "CAP_STYLES",
    "DISSOLVE_AGGREGATIONS",
    "GRID_SHAPES",
    "JOIN_STYLES",
    "UNITES_SURFACE",
    "VORONOI_LIMITES",
    "ContexteUnaire",
    "OperationUnaire",
    "ResultatOperation",
    "get",
    "operation_unaire",
    "operations_unaires",
]
