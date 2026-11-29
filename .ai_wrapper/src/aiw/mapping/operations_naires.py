"""Transformations n-aires géométriques (to_do §4.2, dossier C) : deux cartes
en entrée, calcul fondé sur la géométrie, une carte en sortie.

**Toutes les opérations n-aires du catalogue actuel sont strictement
binaires** (`inputs=2`, jamais plus — vérifié indépendamment par les
dossiers C et E, synthèse §2.5). `ContexteNaire` porte donc **deux cartes
nommées, `a` et `b`** — jamais une liste de cardinalité variable : c'est le
point dur nommé par le to_do, et le type le rend structurel plutôt que
conventionnel (§3.2 : « quand un interdit peut devenir un type, il le
devient »). Une future opération à N > 2 entrées, si elle apparaît un jour,
demandera un contexte différent — elle ne forcerait pas celui-ci.

**Huit opérations, deux origines :**

- `decouper`, `intersection`, `difference`, `difference_symetrique`,
  `union` — déjà `family=geometrie` dans le catalogue actuel
  (`aiw.mapping.operations.geometry`), portées ici sans changement de
  comportement.
- `filter_spatial`, `jointure_spatiale`, `jointure_plus_proche` — reclassées
  dans cette famille par le dossier C (aujourd'hui `family=selection` pour
  la première, `family=jointure` pour les deux autres, mais toutes trois
  prennent deux couches et fondent leur calcul sur la géométrie).
  `jointure_attributaire` reste dans `aiw.mapping.operations.joins` : elle
  joint une **table** du dossier autorisé, pas une seconde carte — c'est la
  famille attributaire (lot 4), pas celle-ci.

**Réemploi, pas réécriture — même patron que `operations_unaires.py`, lu en
entier avant d'écrire celui-ci.** Les fonctions de bas niveau
(`counted`, `empty_warning`, `geometry_report`, `positive`, `require_metric`,
`schema_for`) viennent d'`aiw.mapping.operations._common`, inchangées.
`ContexteNaire`/`ResultatOperation`/`OperationNaire`/le décorateur
`operation_naire`/le catalogue fermé sont **reconstruits ici**, pas
réemployés depuis l'ancien `OpContext`/`OpResult` ni depuis
`operations_unaires.ResultatOperation`, pour la même raison qu'au lot 2 : un
contexte à deux cartes nommées n'est ni l'un ni l'autre, et le dupliquer
localement coûte moins qu'un type réemployé qui mentirait sur sa forme.
`param()`/`choice()` sont dupliqués depuis `ContexteUnaire` plutôt
qu'extraits dans un module partagé : c'est le même choix que l'ancien
`OpContext.param()`/`.choice()`, jamais partagés avec rien d'autre dans le
dépôt qu'ils remplacent — dupliquer une petite méthode locale plutôt que
fabriquer une classe mère qui ne porterait aucune garantie (§3.3 : « si deux
classes partagent du code mais aucune garantie, c'est une fonction libre, pas
une classe mère »), et ici ce n'est même pas une fonction libre digne de ce
nom : dix lignes, déjà dupliquées une fois dans ce dépôt sans qu'on y ait vu
un problème.

Les constantes de vocabulaire (`OVERLAY_MODES`, `PREDICATS`,
`JOIN_AGGREGATIONS`) et les petites fonctions de calcul du taux de
correspondance (`TAUX_SUSPECT`, `_taux`, `_avertir_taux`) viennent
d'`aiw.mapping.operations.geometry`/`selection`/`joins` : ce ne sont pas des
fonctions de plomberie du dépôt (seul `_common.py` l'est, par instruction
explicite), donc elles sont **recopiées ici**, comme `CAP_STYLES`/
`JOIN_STYLES`/`DISSOLVE_AGGREGATIONS` l'ont été dans `operations_unaires.py`.
Les appels géopandas eux-mêmes (`gpd.clip`, `gpd.overlay`, `gpd.sjoin`,
`gpd.sjoin_nearest`) sont réécrits ici, liés à `CarteVecteur`, jamais
importés du fichier qu'ils remplacent.

**Catalogue fermé, séparé de celui d'`aiw.mapping`** (§3.5) : ce module ne
s'enregistre pas dans `aiw.mapping.operations.CATALOG`.

**Le découpage n'est pas l'affaire de ces opérations, et c'est le contrat.**
Aucune ne sait si sa couche tient dans une sous-carte ou dans cent : elle
reçoit `morceau_a` et `morceau_b`, déjà chargés pour le pas courant, et
déclare seulement sa **portée** — de quoi elle a besoin pour être juste. Le
reste — quelle sous-carte charger, dans quel ordre, quand la relâcher,
comment recoller une entité coupée — appartient à `CarteGeree.appliquer`.

`jointure_attributaire` (table du dossier autorisé, pas une seconde carte)
reste dans la famille attributaire, lot 4.
"""

from __future__ import annotations

import statistics
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..errors import MappingError
from .attributs import ADDITIF, TYPE_PAR_DEFAUT
from .carte_geree import (
    PORTEE_CARTE,
    PORTEE_ENTITE,
    PORTEE_MORCEAU,
    PORTEES,
    CarteGeree,
)
from .carte_vecteur import CarteVecteur
from .primitives.operations._common import (
    counted,
    empty_warning,
    geometry_report,
    positive,
    require_metric,
    schema_for,
)

_HINT = (
    "Le catalogue des transformations n-aires géométriques est fermé : ce qui n'y "
    "figure pas n'existe pas. Un besoin non couvert se signale, il ne se contourne pas."
)

#: Recouvrements admis par les quatre opérations d'overlay (repris tel quel
#: d'`aiw.mapping.operations.geometry.OVERLAY_MODES`, vocabulaire français
#: traduit vers geopandas au dernier moment).
OVERLAY_MODES: dict[str, str] = {
    "intersection": "intersection",
    "difference": "difference",
    "difference_symetrique": "symmetric_difference",
    "union": "union",
}

#: Prédicats spatiaux admis, liste fermée (repris tel quel
#: d'`aiw.mapping.operations.selection.PREDICATS`).
PREDICATS: tuple[str, ...] = (
    "intersects",
    "within",
    "contains",
    "disjoint",
    "touches",
    "crosses",
    "overlaps",
)

#: Agrégations admises quand une jointure spatiale rencontre plusieurs
#: correspondances (repris tel quel d'`aiw.mapping.operations.joins`).
JOIN_AGGREGATIONS: tuple[str, ...] = (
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

#: En dessous, une jointure est signalée comme suspecte — pas refusée : une
#: jointure partielle est parfois exactement ce qu'on veut, mais elle ne
#: doit jamais passer inaperçue (repris tel quel d'`aiw.mapping.operations.joins`).
TAUX_SUSPECT = 0.5


def _taux(correspondantes: int, total: int) -> float:
    return round(correspondantes / total, 4) if total else 0.0


def _avertir_taux(taux: float, gauche: str, droite: str) -> list[str]:
    if taux >= TAUX_SUSPECT:
        return []
    return [
        f"Taux de correspondance de {taux:.1%} seulement entre '{gauche}' et '{droite}'. "
        "Vérifie que les clés ont le même type et la même forme (zéros initiaux, espaces, "
        "casse) avant de cartographier ce résultat : une jointure ratée produit une carte "
        "complète où presque tout est manquant."
    ]


def _types_venus_de_b(
    ctx: ContexteNaire, schema_sortie: list[dict[str, Any]], schema_a: list[dict[str, Any]]
) -> dict[str, str]:
    """Le type des colonnes apportées par la seconde couche.

    **Celui qu'elles avaient dans B**, pas un défaut. Une population jointe
    depuis B reste additive ; la retyper `fixe` parce qu'elle est « nouvelle »
    du point de vue de A la ferait recopier dans chaque morceau, et la somme
    finale vaudrait plusieurs fois la population réelle.

    Une colonne que B ne connaît pas — un nom suffixé par une collision
    d'`overlay`, typiquement — retombe sur le défaut, qui est le seul dont
    l'erreur se détecte à la refusion.
    """
    connus = {str(champ["name"]) for champ in schema_a}
    par_nom = {attribut.nom: attribut.type for attribut in ctx.b.table.attributs}
    return {
        str(champ["name"]): par_nom.get(str(champ["name"]), TYPE_PAR_DEFAUT)
        for champ in schema_sortie
        if str(champ["name"]) not in connus
    }


@dataclass
class ContexteNaire:
    """Ce qu'une opération n-aire reçoit : **deux** cartes nommées, jamais une liste.

    C'est le point dur du to_do (§B de la mission) rendu structurel : une
    signature qui porterait `cartes: list[CarteVecteur]` autoriserait par
    construction ce qu'aucune opération du catalogue actuel ne fait — plus
    de deux entrées — et le typage ne le refuserait pas avant l'exécution.
    `a`/`b` refuse cette possibilité par la forme même du type.

    **Quatre champs, et la paire de gauche n'a pas le même rôle que celle de
    droite.** `a` et `b` sont les **gestionnaires** : ils possèdent les deux
    couches entières et répondent des faits globaux — l'emprise, la table
    d'attributs, la liste complète des valeurs d'un champ à travers toutes les
    sous-cartes. `morceau_a` et `morceau_b` sont ce que le pilote a chargé
    pour ce pas-ci, et `morceau_b` est **découpé sur l'emprise de
    `morceau_a`** : c'est ainsi qu'une couche de dix gigaoctets croise une
    couche de quatre cents mégaoctets sans que l'une ou l'autre soit jamais
    entière en mémoire.

    La distinction compte au-delà de la mémoire. `tabuler_surfaces` doit
    connaître **toutes** les valeurs distinctes du champ ciblé, y compris
    celles qu'aucune entité du pas courant ne porte — sans quoi le nombre de
    colonnes changerait d'une tuile à l'autre. Cette liste se demande à `b`,
    jamais à `morceau_b`.
    """

    a: CarteGeree
    b: CarteGeree
    morceau_a: CarteVecteur
    morceau_b: CarteVecteur
    params: dict[str, Any] = field(default_factory=dict)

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

    Même forme exacte que `operations_unaires.ResultatOperation` — dupliquée
    plutôt qu'importée, voir la docstring du module pour le motif.
    """

    frame: Any
    schema: list[dict[str, Any]]
    report: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    applied: dict[str, Any] = field(default_factory=dict)
    #: Type d'attribut de chaque colonne créée, par nom interne — même contrat
    #: qu'en unaire, et contrôlé par le même `table_de_sortie`.
    types_crees: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class OperationNaire:
    """Une entrée du catalogue : un nom, un résumé, une portée, un exécutant.

    La portée se lit sur la **première** couche, celle que le pilote parcourt.
    La seconde n'est jamais parcourue : elle est chargée sur l'emprise du pas.
    """

    name: str
    summary: str
    portee: str
    run: Callable[[ContexteNaire], ResultatOperation]


_OPERATIONS: dict[str, OperationNaire] = {}


def operation_naire(name: str, summary: str, portee: str) -> Callable[[Callable], Callable]:
    """Inscrit une fonction au catalogue fermé, contrat en tête (même patron
    que `operations_unaires.operation_unaire()`)."""

    if portee not in PORTEES:
        raise MappingError(
            f"Portée inconnue pour '{name}' : {portee!r}. Portées : {', '.join(PORTEES)}.",
            hint=_HINT,
        )

    def decorer(fonction: Callable[[ContexteNaire], ResultatOperation]) -> Callable:
        if name in _OPERATIONS:
            raise MappingError(f"Opération n-aire '{name}' déjà inscrite.", hint=_HINT)
        _OPERATIONS[name] = OperationNaire(
            name=name, summary=summary, portee=portee, run=fonction
        )
        return fonction

    return decorer


def operations_naires() -> dict[str, OperationNaire]:
    """Le catalogue, tel qu'il est au moment de l'appel (même précaution que
    `objects.carte_classes()`/`operations_unaires.operations_unaires()` : un
    instantané, jamais un nom réassigné)."""
    return dict(_OPERATIONS)


def get(nom: Any) -> OperationNaire:
    """Opération du catalogue, ou refus qui liste les opérations réelles."""
    demande = str(nom or "").strip()
    if demande in _OPERATIONS:
        return _OPERATIONS[demande]
    connues = ", ".join(sorted(_OPERATIONS)) or "(catalogue vide)"
    raise MappingError(f"Opération inconnue : {nom!r}. Opérations : {connues}.", hint=_HINT)


# ============================================================================ decouper


@operation_naire(
    "decouper", "Decoupe une couche par les geometries d'une autre (clip).", PORTEE_MORCEAU
)
def decouper(ctx: ContexteNaire) -> ResultatOperation:
    """Découpe (clip) : garde ce qui tombe dans la seconde couche, coupe le reste."""
    import geopandas as gpd

    base, masque = ctx.morceau_a, ctx.morceau_b
    sortie = gpd.clip(base.frame, masque.frame)
    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, base.schema),
        report=counted(
            len(base.frame), len(sortie), couche_masque=masque.layer_id, **geometry_report(sortie)
        ),
        warnings=empty_warning(sortie, "decouper"),
        applied={"couche_masque": masque.layer_id},
    )


# ============================================================================ overlay


def _overlay(ctx: ContexteNaire, mode: str) -> ResultatOperation:
    """Corps commun des quatre recouvrements : même comptabilité, même réserve."""
    import geopandas as gpd

    base, autre = ctx.morceau_a, ctx.morceau_b
    sortie = gpd.overlay(base.frame, autre.frame, how=OVERLAY_MODES[mode], keep_geom_type=False)
    schema = schema_for(sortie, [*base.schema, *autre.schema])
    return ResultatOperation(
        frame=sortie,
        schema=schema,
        types_crees=_types_venus_de_b(ctx, schema, base.schema),
        report=counted(
            len(base.frame),
            len(sortie),
            operation=mode,
            n_entites_b=int(len(autre.frame)),
            **geometry_report(sortie),
        ),
        warnings=empty_warning(sortie, mode)
        + [
            "Un recouvrement decoupe les entites : les champs de surface ou de population "
            "portes par les entites d'origine ne valent plus pour les morceaux produits."
        ],
        applied={"couche_b": autre.layer_id},
    )


@operation_naire("intersection", "Parties communes aux deux couches.", PORTEE_MORCEAU)
def intersection(ctx: ContexteNaire) -> ResultatOperation:
    return _overlay(ctx, "intersection")


@operation_naire(
    "difference", "Parties de la premiere couche absentes de la seconde.", PORTEE_MORCEAU
)
def difference(ctx: ContexteNaire) -> ResultatOperation:
    return _overlay(ctx, "difference")


@operation_naire(
    "difference_symetrique",
    "Parties appartenant a l'une ou l'autre couche, mais pas aux deux.",
    # Les entites de sortie ne sont celles d'aucune des deux entrees : leur
    # identite se refait, ce qui suppose de les voir toutes a la fois.
    PORTEE_CARTE,
)
def difference_symetrique(ctx: ContexteNaire) -> ResultatOperation:
    return _overlay(ctx, "difference_symetrique")


@operation_naire(
    "union",
    "Toutes les parties des deux couches, decoupees a leurs intersections.",
    PORTEE_CARTE,
)
def union(ctx: ContexteNaire) -> ResultatOperation:
    return _overlay(ctx, "union")


# ============================================================================ filter_spatial


@operation_naire(
    "filter_spatial",
    "Garde les entites dont la geometrie verifie un predicat avec une autre couche.",
    # Un predicat se verifie sur l'entite entiere : un morceau peut ne pas
    # toucher le masque alors que l'entite le touche ailleurs.
    PORTEE_ENTITE,
)
def filter_spatial(ctx: ContexteNaire) -> ResultatOperation:
    """Filtre par un prédicat spatial contre une **couche masque**.

    Le masque est une couche, jamais une géométrie littérale : c'est
    l'interdit n°1 appliqué ici. `disjoint` se calcule par complément de
    `intersects` — le faire autrement demanderait un parcours quadratique
    que personne ne remarquerait avant la première couche nationale.
    """
    import geopandas as gpd

    ref, masque = ctx.morceau_a, ctx.morceau_b
    predicat = ctx.choice("predicat", PREDICATS, "intersects")

    colonnes_masque = masque.frame[[masque.frame.geometry.name]]
    jointure = gpd.sjoin(
        ref.frame,
        colonnes_masque,
        predicate="intersects" if predicat == "disjoint" else predicat,
        how="inner",
    )
    touchees = ref.frame.index.isin(set(jointure.index))
    garde = ~touchees if predicat == "disjoint" else touchees
    retenues = ref.frame[garde]

    return ResultatOperation(
        frame=retenues,
        schema=schema_for(retenues, ref.schema),
        report=counted(
            len(ref.frame),
            len(retenues),
            predicat=predicat,
            couche_masque=masque.layer_id,
            n_entites_masque=int(len(masque.frame)),
        ),
        warnings=empty_warning(retenues, "filter_spatial"),
        applied={"predicat": predicat, "couche_masque": masque.layer_id},
    )


# ============================================================================ jointure_spatiale


def _sans_correspondance(autre: CarteVecteur, jointure: Any) -> int:
    """Entités de gauche qui n'ont rencontré personne."""
    colonnes_b = [c for c in autre.colonnes() if c in jointure.columns]
    if not colonnes_b:
        return 0
    par_entite = jointure.groupby(level=0)[colonnes_b[0]].apply(lambda s: s.notna().any())
    return int((~par_entite).sum())


def _agreger_jointure(
    ref: CarteVecteur, autre: CarteVecteur, jointure: Any, demandes: dict[str, Any]
) -> Any:
    """Ramène une jointure à une ligne par entité de gauche, selon les agrégations."""
    agregations: dict[str, str] = {}
    for champ, mesure in demandes.items():
        interne = autre.column(champ, quoi="Champ de la couche jointe")
        if interne not in jointure.columns:  # pragma: no cover - suffixe applique
            interne = f"{interne}_b"
        nom_mesure = str(mesure).strip().lower()
        if nom_mesure not in JOIN_AGGREGATIONS:
            raise MappingError(
                f"Agrégation inconnue pour '{champ}' : {mesure!r}. Attendu : "
                f"{', '.join(JOIN_AGGREGATIONS)}.",
                hint=_HINT,
            )
        agregations[interne] = _PANDAS_AGG[nom_mesure]

    resume = jointure.groupby(level=0).agg(agregations)
    base = ref.frame.copy()
    for colonne in resume.columns:
        base[colonne] = resume[colonne]
    return base


@operation_naire(
    "jointure_spatiale",
    "Joint les attributs d'une autre couche par predicat spatial. Taux rendu.",
    PORTEE_ENTITE,
)
def jointure_spatiale(ctx: ContexteNaire) -> ResultatOperation:
    """Jointure par position, **correspondances multiples comptées**.

    Le choix de l'agrégation est obligatoire dès qu'une entité en rencontre
    plusieurs : sans lui, la première venue l'emporterait selon l'ordre du
    fichier, et deux exécutions sur des données identiques mais triées
    autrement ne donneraient pas la même carte.
    """
    import geopandas as gpd

    ref, autre = ctx.morceau_a, ctx.morceau_b
    predicat = ctx.choice("predicat", PREDICATS, "intersects")
    if predicat == "disjoint":
        raise MappingError(
            "Une jointure spatiale sur 'disjoint' n'a pas de sens : elle rapprocherait "
            "chaque entite de presque toutes les autres. Utilise filter_spatial pour "
            "selectionner ce qui ne touche rien.",
            hint=_HINT,
        )

    jointure = gpd.sjoin(ref.frame, autre.frame, predicate=predicat, how="left", rsuffix="_b")
    multiples = int(jointure.index.duplicated().sum())
    demandes = ctx.param("agregations", {}) or {}

    if multiples and not demandes:
        raise MappingError(
            f"{multiples} entite(s) de '{ref.layer_id}' correspondent a plusieurs entites "
            f"de '{autre.layer_id}'. Declare une agregation par champ ('agregations') : "
            "garder la premiere venue ferait dependre le resultat de l'ordre du fichier.",
            hint=f"Agregations admises : {', '.join(JOIN_AGGREGATIONS)}.",
        )

    if multiples:
        sortie = _agreger_jointure(ref, autre, jointure, demandes)
    else:
        sortie = jointure.drop(columns=[c for c in ("index_b",) if c in jointure.columns])

    correspondantes = int(len(ref.frame) - _sans_correspondance(autre, jointure))
    taux = _taux(correspondantes, len(ref.frame))
    schema = schema_for(sortie, [*ref.schema, *autre.schema])

    return ResultatOperation(
        frame=sortie,
        schema=schema,
        types_crees=_types_venus_de_b(ctx, schema, ref.schema),
        report=counted(
            len(ref.frame),
            len(sortie),
            predicat=predicat,
            couche_b=autre.layer_id,
            n_correspondances=correspondantes,
            taux_correspondance=taux,
            n_correspondances_multiples=multiples,
        ),
        warnings=_avertir_taux(taux, ref.layer_id, autre.layer_id),
        applied={"predicat": predicat, "couche_b": autre.layer_id, "agregations": demandes},
    )


# ============================================================================ jointure_plus_proche


@operation_naire(
    "jointure_plus_proche",
    "Joint l'entite la plus proche, sous une distance maximale obligatoire.",
    PORTEE_ENTITE,
)
def jointure_plus_proche(ctx: ContexteNaire) -> ResultatOperation:
    """Jointure au plus proche, **distance maximale obligatoire**.

    Sans plafond, tout point trouve un voisin, aussi absurde soit-il : une
    station de mesure se verrait rattachée à une commune située à 200 km, et
    la carte n'en dirait rien. Le plafond est donc un paramètre requis, pas
    un réglage.
    """
    import geopandas as gpd

    ref, autre = ctx.morceau_a, ctx.morceau_b
    require_metric(ref, "jointure_plus_proche")
    distance_max = positive(ctx.param("distance_max_m", requis=True), "distance_max_m")

    jointure = gpd.sjoin_nearest(
        ref.frame,
        autre.frame,
        how="left",
        max_distance=distance_max,
        distance_col="distance_m",
        rsuffix="_b",
    )
    # `sjoin_nearest` peut rendre plusieurs voisins ex aequo : on garde le
    # premier par index, apres tri sur la distance, pour que le resultat ne
    # depende pas de l'ordre du fichier.
    jointure = jointure.sort_values("distance_m", kind="stable")
    sortie = jointure[~jointure.index.duplicated(keep="first")].sort_index()
    sortie = sortie.drop(columns=[c for c in ("index_b",) if c in sortie.columns])

    correspondantes = int(sortie["distance_m"].notna().sum())
    taux = _taux(correspondantes, len(ref.frame))
    avertissements = _avertir_taux(taux, ref.layer_id, autre.layer_id)
    if correspondantes < len(ref.frame):
        avertissements.append(
            f"{len(ref.frame) - correspondantes} entite(s) n'ont aucun voisin a moins de "
            f"{distance_max} m : leurs champs joints restent manquants, ils ne sont pas "
            "combles."
        )
    schema = schema_for(sortie, [*ref.schema, *autre.schema])

    return ResultatOperation(
        frame=sortie,
        schema=schema,
        types_crees=_types_venus_de_b(ctx, schema, ref.schema),
        report=counted(
            len(ref.frame),
            len(sortie),
            couche_b=autre.layer_id,
            distance_max_m=distance_max,
            n_correspondances=correspondantes,
            taux_correspondance=taux,
            distance_max_observee=float(sortie["distance_m"].max()) if correspondantes else None,
        ),
        warnings=avertissements,
        applied={"couche_b": autre.layer_id, "distance_max_m": distance_max},
    )


# ============================================================================ tabuler_surfaces

#: Au-dela, l'operation refuse **avec le compte reel** plutot que de tronquer.
#: Le motif n'est pas la performance : une nomenclature a 800 postes produirait
#: 800 colonnes, un fichier que personne ne relit, et un export `.shp` qui
#: echouerait plus tard et moins clairement. Un plafond bas force a classer
#: d'abord -- avec `classifier` ou `champ_calcule` -- et classer est le vrai
#: travail.
PLAFOND_CLASSES = 50

#: Les entites dont l'attribut est vide forment **une classe a part entiere**,
#: pas un rebut. Les ecarter ferait mentir le taux de couverture : un polygone
#: couvert a 100 % par une donnee dont la moitie n'est pas renseignee
#: paraitrait couvert a 50 %, et la distinction entre « pas couvert » et
#: « couvert sans attribut » est justement celle qui interesse.
CLASSE_SANS_VALEUR = "sans_valeur"

#: Tolerance relative avant de declarer qu'une somme de surfaces depasse l'aire
#: du polygone. Purement numerique : une union de morceaux issus de decoupes
#: successives ne retombe jamais au dernier bit sur l'aire d'origine.
TOLERANCE_RECOUVREMENT = 1e-9

#: Au-dela, `.shp` tronquera le nom a dix caracteres a l'ecriture, et deux
#: colonnes distinctes peuvent y devenir une seule. Ce n'est pas un refus ici --
#: l'export a son propre controle de collision, qui voit les noms reels au
#: moment ou il ecrit -- mais un avertissement des maintenant coute moins cher
#: qu'une decouverte a l'export.
LONGUEUR_NOM_SHP = 10


def _assainir(valeur: Any) -> str:
    """Fragment de nom de colonne tire d'une **valeur de donnee**.

    Ce n'est pas un detail cosmetique : c'est le seul endroit du module ou une
    valeur venue du producteur determine le **schema** du fichier ecrit chez
    l'utilisateur. Le nom n'est donc invente par personne -- ni par l'agent, ni
    par la passerelle -- mais il n'est controle par personne non plus : une
    valeur peut porter une apostrophe, un retour a la ligne ou deux cents
    caracteres. D'ou une regle ecrite, et un refus plus haut quand deux valeurs
    se confondent apres passage ici.
    """
    sans_accent = "".join(
        c for c in unicodedata.normalize("NFKD", str(valeur)) if not unicodedata.combining(c)
    )
    propre = "".join(c if c.isalnum() else "_" for c in sans_accent.lower())
    while "__" in propre:
        propre = propre.replace("__", "_")
    return propre.strip("_")


def _cle(valeur: Any) -> Any:
    """Valeur de classe ramenee a un scalaire Python, `None` si elle manque.

    Les deux passes -- l'inventaire des valeurs distinctes et le calcul des
    surfaces -- doivent produire **exactement les memes cles**, sans quoi une
    classe inventoriee ne retrouverait pas sa colonne. Passer par une seule
    fonction est ce qui le garantit.
    """
    import pandas as pd

    if valeur is None:
        return None
    try:
        if pd.isna(valeur):
            return None
    except (TypeError, ValueError):  # tableau ou type exotique : ce n'est pas un vide
        pass
    return valeur.item() if hasattr(valeur, "item") else valeur


def _valeurs_distinctes(classes: CarteGeree, champ: str) -> list[Any]:
    """Toutes les valeurs distinctes, **triees, les manquantes en dernier**.

    L'ordre est fixe pour que deux executions sur la meme donnee rendent les
    memes colonnes dans le meme ordre : un fichier de sortie dont les colonnes
    changent de place d'une execution a l'autre ne se compare plus au
    precedent.

    **La liste vient du gestionnaire, pas du morceau charge.** C'est ce qui
    garantit qu'une classe absente de la tuile courante recoit quand meme sa
    colonne, a zero : sans cela le tableau n'aurait pas la meme largeur d'une
    tuile a l'autre, et le resultat dependrait du decoupage.
    """
    return [_cle(v) for v in classes.valeurs_distinctes(champ)]


def _colonnes_par_classe(valeurs: list[Any], prefixe: str) -> dict[Any, str]:
    """Correspondance valeur -> nom de colonne, **collision refusee**.

    Suffixer en silence (`_1`, `_2`) rendrait un fichier ou deux classes
    differentes portent des noms que rien ne distingue pour qui le relit six
    mois plus tard. Le refus nomme les deux valeurs en cause : c'est
    l'utilisateur qui sait laquelle renommer.
    """
    par_colonne: dict[str, Any] = {}
    correspondance: dict[Any, str] = {}
    for valeur in valeurs:
        etiquette = CLASSE_SANS_VALEUR if valeur is None else _assainir(valeur)
        if not etiquette:
            raise MappingError(
                f"La valeur {valeur!r} ne donne aucun nom de colonne utilisable : elle ne "
                "contient ni lettre ni chiffre. Renomme-la dans la donnee, ou regroupe-la "
                "avec `champ_calcule` avant de tabuler.",
                hint=_HINT,
            )
        colonne = f"{prefixe}_{etiquette}"
        if colonne in par_colonne:
            raise MappingError(
                f"Deux valeurs distinctes donnent la meme colonne {colonne!r} : "
                f"{par_colonne[colonne]!r} et {valeur!r}. Accents, casse et ponctuation "
                "sont normalises pour en faire un nom de champ, et ces deux valeurs s'y "
                "confondent. Renomme-en une, ou regroupe-les explicitement.",
                hint=_HINT,
            )
        par_colonne[colonne] = valeur
        correspondance[valeur] = colonne
    return correspondance


@operation_naire(
    "tabuler_surfaces",
    "Une colonne de surface par classe de la seconde couche. Couverture rendue.",
    # Une surface d'intersection se mesure contre l'entite entiere : sur un
    # morceau, elle serait celle du morceau, et la couverture rendue n'aurait
    # aucun sens.
    PORTEE_ENTITE,
)
def tabuler_surfaces(ctx: ContexteNaire) -> ResultatOperation:
    """Surface d'intersection de chaque entite de A avec chaque **classe** de B.

    Pour chaque entite de la premiere couche et chaque valeur distincte d'un
    champ de la seconde, une colonne portant l'aire de l'intersection entre
    l'entite et **l'ensemble** des entites de B qui portent cette valeur.

    **« L'ensemble » veut dire leur union, jamais la somme de leurs
    intersections.** Deux entites de B qui portent la meme valeur peuvent se
    recouvrir ; sommer leurs intersections avec le polygone compterait deux
    fois la zone commune, et rendrait des surfaces superieures a celle du
    polygone sans qu'aucune erreur ne se leve. D'ou `unary_union` des morceaux
    **avant** de prendre l'aire.

    **L'union porte sur les traces dans le polygone, pas sur les entites de B.**
    Unir les entites entieres d'une classe a l'echelle de la carte serait
    couteux et inutile : ce qui compte est leur trace dans le polygone, et ces
    traces sont petites. C'est aussi ce qui rend l'operation **sure sous le
    decoupage** : l'union est associative, commutative et **idempotente**, donc
    une meme entite de B rencontree deux fois s'unit a elle-meme et l'ordre
    des sous-cartes n'a aucun effet. Un accumulateur qui additionnerait des
    aires, lui, exigerait une deduplication prealable -- celui-ci n'en a pas
    besoin.

    **Ce que le rapport porte, et qui est le vrai livrable.** Le taux de
    couverture de chaque entite -- la somme des surfaces rapportee a son aire
    propre -- dit d'un coup si les deux cartes se parlent : une mediane a 0,12
    signale qu'on croise deux couches qui ne se recouvrent presque pas, et
    aucune colonne de surface ne le montrerait. Le compte des entites dont la
    somme **depasse** leur aire signale, lui, que des classes de B se
    recouvrent entre elles -- ce n'est pas une panne, c'est une propriete de la
    donnee, et elle se dit parce qu'un lecteur qui additionnerait les colonnes
    obtiendrait plus de 100 %.
    """
    import pandas as pd
    from shapely.ops import unary_union

    cible, classes = ctx.morceau_a, ctx.morceau_b
    cible.refuser_si_fond_de_plan(operation="tabuler_surfaces")
    classes.refuser_si_fond_de_plan(operation="tabuler_surfaces")
    require_metric(cible, "tabuler_surfaces")

    champ = classes.column(ctx.param("champ_classe", requis=True), quoi="Champ de classe")
    prefixe = _assainir(ctx.param("prefixe", "surf"))
    if not prefixe:
        raise MappingError(
            "'prefixe' ne donne aucun nom utilisable : il lui faut au moins une lettre ou "
            "un chiffre.",
            hint=_HINT,
        )

    # Sur le gestionnaire, jamais sur le morceau : voir `_valeurs_distinctes`.
    valeurs = _valeurs_distinctes(ctx.b, champ)
    if len(valeurs) > PLAFOND_CLASSES:
        raise MappingError(
            f"Le champ '{classes.source_name(champ)}' de '{classes.layer_id}' porte "
            f"{len(valeurs)} valeurs distinctes, pour un plafond de {PLAFOND_CLASSES}. "
            "Autant de colonnes ne se relisent pas, et `.shp` les refuserait a l'ecriture. "
            "Regroupe les classes d'abord, avec `classifier` ou `champ_calcule`.",
            hint=_HINT,
        )
    correspondance = _colonnes_par_classe(valeurs, prefixe)

    index = classes.frame.sindex
    geometries_b = classes.frame.geometry
    valeurs_b = classes.frame[champ]

    surfaces: dict[str, list[float]] = {colonne: [] for colonne in correspondance.values()}
    couvertures: list[float] = []
    n_depassements = 0
    n_sans_aire = 0

    for geometrie in cible.frame.geometry:
        ligne = dict.fromkeys(surfaces, 0.0)
        total = 0.0
        if geometrie is not None and not geometrie.is_empty:
            par_valeur: dict[Any, list[int]] = {}
            for position in index.query(geometrie, predicate="intersects"):
                par_valeur.setdefault(_cle(valeurs_b.iloc[position]), []).append(int(position))
            for valeur, positions in par_valeur.items():
                morceaux = [
                    trace
                    for autre in geometries_b.iloc[positions]
                    if autre is not None and not autre.is_empty
                    for trace in (autre.intersection(geometrie),)
                    if not trace.is_empty
                ]
                if not morceaux:
                    continue
                aire = float(unary_union(morceaux).area)
                ligne[correspondance[valeur]] = aire
                total += aire
        for colonne, aire in ligne.items():
            surfaces[colonne].append(aire)

        aire_propre = float(geometrie.area) if geometrie is not None else 0.0
        if aire_propre > 0:
            couvertures.append(total / aire_propre)
            if total > aire_propre * (1.0 + TOLERANCE_RECOUVREMENT):
                n_depassements += 1
        else:
            n_sans_aire += 1

    sortie = cible.frame.copy()
    for colonne, valeurs_colonne in surfaces.items():
        sortie[colonne] = pd.Series(valeurs_colonne, index=sortie.index, dtype="float64")

    avertissements = empty_warning(sortie, "tabuler_surfaces")
    if n_sans_aire:
        avertissements.append(
            f"{n_sans_aire} entite(s) de '{cible.layer_id}' n'ont aucune aire -- points, "
            "lignes, ou geometries vides. Leurs colonnes valent 0 et leur couverture n'est "
            "pas calculable : elles ne sont pas comptees dans les statistiques de couverture."
        )
    if couvertures and statistics.median(couvertures) < 0.5:
        avertissements.append(
            f"Couverture mediane de {statistics.median(couvertures):.1%} seulement : plus de "
            f"la moitie de l'aire des entites de '{cible.layer_id}' n'est couverte par aucune "
            f"classe de '{classes.layer_id}'. Verifie que les deux couches portent bien sur "
            "le meme territoire avant de lire ces surfaces."
        )
    if n_depassements:
        avertissements.append(
            f"Sur {n_depassements} entite(s), la somme des surfaces depasse l'aire de "
            f"l'entite : des classes de '{classes.layer_id}' se recouvrent entre elles. Ce "
            "n'est pas une erreur de calcul, c'est une propriete de la donnee -- mais "
            "additionner les colonnes donnera plus de 100 %."
        )
    trop_longues = [c for c in surfaces if len(c) > LONGUEUR_NOM_SHP]
    if trop_longues:
        avertissements.append(
            f"{len(trop_longues)} nom(s) de colonne depassent {LONGUEUR_NOM_SHP} caracteres "
            f"(par exemple {trop_longues[0]!r}) : un export `.shp` les tronquera, et deux "
            "colonnes peuvent alors se confondre. Le GeoPackage ne tronque pas."
        )

    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, cible.schema),
        # Chaque colonne porte une **aire** : elle se partage au prorata quand
        # l'entite est coupee, et se somme quand ses morceaux se recollent.
        types_crees=dict.fromkeys(correspondance.values(), ADDITIF),
        report=counted(
            len(cible.frame),
            len(sortie),
            couche_classes=classes.layer_id,
            champ_classe=classes.source_name(champ),
            n_classes=len(valeurs),
            plafond_classes=PLAFOND_CLASSES,
            colonnes_par_classe={
                (CLASSE_SANS_VALEUR if v is None else str(v)): c for v, c in correspondance.items()
            },
            unite_surface="m2",
            couverture_min=round(min(couvertures), 4) if couvertures else None,
            couverture_mediane=round(statistics.median(couvertures), 4) if couvertures else None,
            couverture_max=round(max(couvertures), 4) if couvertures else None,
            n_entites_sans_aire=n_sans_aire,
            n_sommes_superieures_a_l_aire=n_depassements,
        ),
        warnings=avertissements,
        applied={
            "couche_classes": classes.layer_id,
            "champ_classe": classes.source_name(champ),
            "prefixe": prefixe,
        },
    )


__all__ = [
    "CLASSE_SANS_VALEUR",
    "JOIN_AGGREGATIONS",
    "LONGUEUR_NOM_SHP",
    "OVERLAY_MODES",
    "PLAFOND_CLASSES",
    "PREDICATS",
    "TAUX_SUSPECT",
    "TOLERANCE_RECOUVREMENT",
    "ContexteNaire",
    "OperationNaire",
    "ResultatOperation",
    "get",
    "operation_naire",
    "operations_naires",
]
