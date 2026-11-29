"""Transformations attributaires (to_do §4.2, dossier C) : une carte en entrée,
calcul fondé sur les **seuls attributs** — jamais la géométrie —, une carte en
sortie.

**Dix opérations, deux origines** (synthèse §0/§4bis, mission du lot 4) :

- déjà `family="champs"` dans le catalogue actuel (`aiw.mapping.operations.fields`) :
  `ajouter_champ`, `set_champ`, `champ_calcule`, `renommer_champ`,
  `supprimer_champ`, `caster_champ` ;
- reclassées ici par le dossier C : `classifier`, `normaliser` (étaient
  `family="agregation"`, `aiw.mapping.operations.aggregate`) et
  `filter_attributs`, `trier_limiter` (étaient `family="selection"`,
  `aiw.mapping.operations.selection`).

**Un point dur explicitement résolu : `ResultatOperation` gagne un champ
`literals`.** `ajouter_champ` et `set_champ` sont les deux seules opérations de
toute la refonte (lots 2 à 4) qui font entrer une **valeur** qui ne vient
d'aucune source — l'interdit n°3 du to_do, déjà porté côté ancien catalogue par
`aiw.mapping.operations.OpResult.literals` (voir `fields.py`,
`literal_params=("valeur",)`). Ni `operations_unaires.ResultatOperation` ni
`operations_naires.ResultatOperation` n'en avaient besoin : aucune de leurs 15
+ 8 opérations ne fabrique de constante à enregistrer elle-même (`grille` reçoit
une `Extent` déjà résolue, dont l'éventuel littéral est du ressort du futur
chantier, pas de l'opération). `ResultatOperation` est donc **dupliqué ici avec
un champ de plus**, plutôt que de retoucher les deux fichiers existants —
conforme à la consigne de la mission : lire `operations_unaires.py` et
`operations_naires.py` comme patrons de forme, ne pas les modifier.

**Un second point dur, tranché par omission délibérée : `echantillonner`
(`aiw.mapping.operations.selection.echantillonner`) n'est PAS implémenté ici,
ni ailleurs dans ce lot.** Le dossier C l'a identifié comme un **orphelin des
trois familles** : son critère de sélection (une graine, un rang, une fraction)
n'est ni géométrique ni attributaire — il ne fonde son choix sur aucun des
deux. L'inscrire ici *ou* dans une famille géométrique aurait tranché un
arbitrage que personne n'a posé à l'utilisateur. Il reste donc un cas sans
famille, à traiter explicitement dans une session future — voir le registre du
to_do (§ lot 4) pour le détail.

**Une question restée ouverte, à ne pas trancher ici non plus :
`jointure_attributaire` (`aiw.mapping.operations.joins.jointure_attributaire`).**
Le registre du lot 3 (to_do §7) l'annonçait pour ce lot-ci — elle joint une
**table** du dossier autorisé à une carte, pas une seconde carte, donc ce n'est
pas une opération n-aire au sens du lot 3. Mais l'énoncé de mission de *ce*
lot-ci liste explicitement **dix** opérations et ne la nomme pas. Les deux
textes divergent, et cette implémentation suit l'énoncé de mission reçu (dix
opérations, jointure_attributaire exclue) plutôt que le registre du lot 3 —
sans trancher laquelle des deux sources a raison : voir le registre du to_do
pour le signalement complet. Notons, pour la session qui tranchera, une raison
technique de fond qui pointe dans le même sens que l'exclure *pour l'instant* :
`jointure_attributaire` a besoin d'un `read_table` — un lecteur de table du
dossier autorisé, résolu par un gardien — qui n'existe nulle part dans
`mapping_refonte` aujourd'hui. C'est exactement la même dépendance que
`resolve_extent()` pour `grille`/`filter_emprise` au lot 2 : une résolution qui
suppose un registre ou un accès que seul le futur chantier (lot 5) construira.

**Réemploi, pas réécriture — même discipline que les lots 2 et 3.** Les
fonctions de bas niveau (`as_int`, `boolean_mask`, `counted`, `empty_warning`,
`schema_for`) viennent d'`aiw.mapping.operations._common`, inchangées : elles
opèrent par duck-typing sur `.frame` / `.schema` / `.crs` / `.layer_id`, que
`CarteVecteur` porte tous. `boolean_mask()` a un besoin de plus : elle appelle
`ref.columns()`, alors que `CarteVecteur` n'exposait jusqu'ici que `colonnes()`
(nom français). Plutôt que de réécrire `boolean_mask()` localement — ce qui
aurait dupliqué son refus de type et de forme —, `CarteVecteur.columns()` a été
ajoutée dans `carte_vecteur.py` comme simple alias de `colonnes()` : même
motif exact que `column()`/`source_name()` au lot 2 (« reprise exacte de
`LayerRef`, pour que les fonctions de `_common.py` réemploient `CarteVecteur`
par duck-typing »).

`evaluate_expression`/`Dialect` viennent d'`aiw.expressions`, inchangés (module
partagé entre l'analyse et la cartographie, sans lien avec `OpContext`).
`bornes_calculees`/`CLASSIFICATIONS` viennent d'`aiw.mapping.classify`,
également réemployés tels quels — c'est un module de calcul pur (comme
`aiw.mapping.extent.Extent`, réemployé de la même façon au lot 2), pas un
module de catalogue lié à `OpContext`/`OpResult` : dupliquer l'algorithme de
Jenks (programmation dynamique, ~80 lignes) aurait été un risque bien plus
grand que de l'importer. `read_declared` vient d'`aiw.mapping.lineage`, pour la
même raison.

Les constantes propres à une famille du catalogue actuel (`CAST_TYPES` de
`fields.py`, `NORMALISATIONS` de `aggregate.py`, les deux `Dialect` de
`aiw.mapping.operations`) sont, elles, **recopiées** ici plutôt qu'importées —
même traitement que `CAP_STYLES`/`DISSOLVE_AGGREGATIONS` au lot 2 et
`OVERLAY_MODES`/`PREDICATS` au lot 3 : ce ne sont pas des fonctions de
plomberie du dépôt (seul `_common.py` l'est, par instruction explicite).

`ContexteAttributaire`/`ResultatOperation`/`OperationAttributaire`/le
décorateur `operation_attributaire`/le catalogue fermé sont reconstruits ici,
pas réemployés depuis l'ancien `OpContext`/`OpResult`, pour la même raison
qu'aux lots 2 et 3 : leur `inputs: list[LayerRef]` typerait faux pour
`CarteVecteur`.

**Catalogue fermé, séparé de celui d'`aiw.mapping`** (§3.5) : ce module ne
s'enregistre pas dans `aiw.mapping.operations.CATALOG`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..errors import MappingError
from ..expressions import Dialect, evaluate_expression
from ..names import normalize_identifier
from .attributs import FIXE, INTENSIF, TYPE_PAR_DEFAUT, type_canonique
from .carte_geree import (
    PORTEE_CARTE,
    PORTEE_MORCEAU,
    PORTEES,
    CarteGeree,
)
from .carte_vecteur import CarteVecteur
from .primitives.classify import CLASSIFICATIONS, bornes_calculees
from .primitives.lineage import read_declared
from .primitives.operations._common import (
    as_int,
    boolean_mask,
    counted,
    empty_warning,
    schema_for,
)

_HINT = (
    "Le catalogue des transformations attributaires est fermé : ce qui n'y "
    "figure pas n'existe pas. Un besoin non couvert se signale, il ne se contourne pas."
)

#: Types vers lesquels un champ peut être converti (repris tel quel
#: d'`aiw.mapping.operations.fields.CAST_TYPES`, recopié — ce n'est pas une
#: fonction de plomberie du dépôt).
CAST_TYPES: tuple[str, ...] = ("entier", "reel", "texte", "booleen")

#: Méthodes de normalisation (repris tel quel
#: d'`aiw.mapping.operations.aggregate.NORMALISATIONS`, recopié).
NORMALISATIONS: tuple[str, ...] = ("minmax", "centre_reduit")

#: Vocabulaire de la cartographie sur la grammaire fermée commune (repris tel
#: quel d'`aiw.mapping.operations.FIELD_DIALECT`/`FILTER_DIALECT`, recopiés —
#: définis dans le paquet catalogue de l'ancien module, pas dans `_common.py`).
FIELD_DIALECT = Dialect(
    error=MappingError,
    label="de champ calculé",
    hint=(
        "Un champ calculé n'accepte que des noms de champs, des nombres, les opérateurs "
        "+ - * / ** % , les comparaisons et une liste fixe de fonctions mathématiques. "
        "Un nom de champ inconnu est refusé en listant les champs réellement présents."
    ),
)

FILTER_DIALECT = Dialect(
    error=MappingError,
    label="de filtre",
    hint=(
        "Un filtre n'accepte que des noms de champs, des nombres, les opérateurs "
        "+ - * / ** % , les comparaisons et une liste fixe de fonctions mathématiques. "
        "Un nom de champ inconnu est refusé en listant les champs réellement présents."
    ),
)


@dataclass
class ContexteAttributaire:
    """Ce qu'une opération attributaire reçoit : la carte, les paramètres bruts.

    Pas de champ `emprise` (contrairement à `ContexteUnaire`) : aucune des dix
    opérations de cette famille ne fonde son calcul sur une étendue — la
    règle même de la famille (§4.2 du to_do : « prend une carte, fonde son
    calcul sur les seuls attributs »). Un champ qu'aucune opération n'utilise
    resterait `None` partout, ce qui n'est pas un type honnête (même
    raisonnement que `ContexteNaire` au lot 3, qui n'a pas repris `emprise`
    de `ContexteUnaire` pour la même raison inverse).

    **`carte` et `morceau`, comme partout ailleurs** : le gestionnaire pour
    les faits globaux, le morceau chargé pour les entités du pas. Les
    opérations attributaires sont celles où la distinction se voit le moins —
    presque toutes travaillent ligne à ligne — et c'est précisément pourquoi
    le contrat est le même : deux familles sur trois qui exposeraient une
    carte chargée finiraient par redevenir le chemin ordinaire.

    Les deux exceptions sont réelles et portées par la portée déclarée :
    `classifier` calcule des bornes et `normaliser` des extrema, qui n'ont de
    sens que sur la couche entière.
    """

    carte: CarteGeree
    morceau: CarteVecteur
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

    **Le seul des trois `ResultatOperation` de la refonte à porter
    `literals`** — voir la docstring du module pour le motif (`ajouter_champ`/
    `set_champ` sont les deux seules opérations, sur les 33 livrées jusqu'ici,
    à faire entrer une constante que cette opération doit elle-même
    enregistrer). Même contrat que `aiw.mapping.operations.OpResult.literals` :
    une liste d'entrées `{"champ", "valeur", "origine", "etape"}`, prête à
    être versée dans `Lineage.add_literal(**entree)` par le futur contrôleur
    de chantier (lot 5).
    """

    frame: Any
    schema: list[dict[str, Any]]
    report: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    applied: dict[str, Any] = field(default_factory=dict)
    literals: list[dict[str, Any]] = field(default_factory=list)
    #: Type d'attribut de chaque colonne créée, par nom interne — même contrat
    #: que dans les deux autres familles, contrôlé par le même
    #: `carte_geree.table_de_sortie`.
    types_crees: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class OperationAttributaire:
    """Une entrée du catalogue : un nom, un résumé, une portée, un exécutant."""

    name: str
    summary: str
    portee: str
    run: Callable[[ContexteAttributaire], ResultatOperation]


_OPERATIONS: dict[str, OperationAttributaire] = {}


def operation_attributaire(
    name: str, summary: str, portee: str
) -> Callable[[Callable], Callable]:
    """Inscrit une fonction au catalogue fermé, contrat en tête (même patron
    que `operations_unaires.operation_unaire()`/`operations_naires.operation_naire()`)."""

    if portee not in PORTEES:
        raise MappingError(
            f"Portée inconnue pour '{name}' : {portee!r}. Portées : {', '.join(PORTEES)}.",
            hint=_HINT,
        )

    def decorer(fonction: Callable[[ContexteAttributaire], ResultatOperation]) -> Callable:
        if name in _OPERATIONS:
            raise MappingError(f"Opération attributaire '{name}' déjà inscrite.", hint=_HINT)
        _OPERATIONS[name] = OperationAttributaire(
            name=name, summary=summary, portee=portee, run=fonction
        )
        return fonction

    return decorer


def operations_attributaires() -> dict[str, OperationAttributaire]:
    """Le catalogue, tel qu'il est au moment de l'appel (même précaution que
    les deux autres familles : un instantané, jamais un nom réassigné)."""
    return dict(_OPERATIONS)


def get(nom: Any) -> OperationAttributaire:
    """Opération du catalogue, ou refus qui liste les opérations réelles."""
    demande = str(nom or "").strip()
    if demande in _OPERATIONS:
        return _OPERATIONS[demande]
    connues = ", ".join(sorted(_OPERATIONS)) or "(catalogue vide)"
    raise MappingError(f"Opération inconnue : {nom!r}. Opérations : {connues}.", hint=_HINT)


def _valid_name(brut: Any) -> str:
    """Nom de champ interne, vérifié avant d'atterrir dans un fichier.

    Reprise exacte d'`aiw.mapping.operations.fields._valid_name` : un nom
    libre finirait dans un en-tête de shapefile tronqué à dix caractères, ou
    dans une clé JSON qu'on ne pourrait plus nommer dans une expression.
    """
    demande = str(brut or "").strip()
    if not demande:
        raise MappingError("Le nom du champ est vide.", hint=_HINT)
    return normalize_identifier(demande, fallback="champ")


def _vers_booleen(valeur: Any) -> Any:
    """Booléen d'une valeur de terrain, ou manquant (reprise exacte de
    `aiw.mapping.operations.fields._vers_booleen`).

    Liste fermée des deux côtés : tout ce qui n'y figure pas devient manquant
    plutôt que d'être rangé du côté « vrai » parce qu'il n'est pas vide.
    """
    if valeur is None:
        return None
    if isinstance(valeur, bool):
        return valeur
    if isinstance(valeur, int | float):
        return None if valeur != valeur else bool(valeur)
    texte = str(valeur).strip().lower()
    if texte in ("true", "vrai", "oui", "yes", "1", "y", "o", "x"):
        return True
    if texte in ("false", "faux", "non", "no", "0", "n"):
        return False
    return None


# ============================================================================ ajouter_champ


@operation_attributaire(
    "ajouter_champ",
    "Ajoute un champ portant une valeur constante. La valeur est un littéral.",
    PORTEE_MORCEAU,
)
def ajouter_champ(ctx: ContexteAttributaire) -> ResultatOperation:
    """Crée un champ et y met la même valeur partout.

    **La valeur est enregistrée comme littéral** (interdit n°3) : elle n'a
    été lue nulle part, quelqu'un l'a décidée. Elle sera comptée et montrée
    avant que la couche n'arrive chez l'utilisateur.
    """
    carte = ctx.morceau
    nom = _valid_name(ctx.param("nom", requis=True))
    if nom in carte.colonnes():
        raise MappingError(
            f"Le champ '{nom}' existe déjà dans '{carte.layer_id}'. Utilise set_champ pour "
            "en changer la valeur, ou renommer_champ.",
            hint=_HINT,
        )
    valeur = ctx.param("valeur", requis=True)

    sortie = carte.frame.copy()
    sortie[nom] = valeur

    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, [*carte.schema, {"name": nom, "source_name": nom}]),
        # La meme valeur partout ne depend d'aucune etendue : elle se recopie
        # sur chaque morceau et se reprend telle quelle a la refusion.
        types_crees={nom: FIXE},
        report={"champ": nom, "valeur": valeur, "n_features": int(len(sortie))},
        warnings=[
            f"'{nom}' porte une valeur qui ne vient d'aucune source : elle est inscrite "
            "dans la lignée comme littéral."
        ],
        literals=[
            {
                "champ": f"ajouter_champ.{nom}",
                "valeur": valeur,
                "origine": "litteral",
                "etape": "ajouter_champ",
            }
        ],
        applied={"nom": nom, "valeur": valeur},
    )


# ============================================================================ set_champ


@operation_attributaire(
    "set_champ",
    "Remplace la valeur d'un champ existant par une constante. Littéral.",
    PORTEE_MORCEAU,
)
def set_champ(ctx: ContexteAttributaire) -> ResultatOperation:
    """Écrase un champ existant par une constante.

    Plus destructeur qu'`ajouter_champ` : ce qui était lu dans une source
    disparaît. Le compte des valeurs perdues figure au rapport, parce qu'une
    couche dont un champ a été uniformisé ressemble beaucoup à une couche dont
    ce champ était déjà uniforme.
    """
    carte = ctx.morceau
    champ = carte.column(ctx.param("champ", requis=True))
    valeur = ctx.param("valeur", requis=True)

    distinctes = int(carte.frame[champ].nunique(dropna=True))
    sortie = carte.frame.copy()
    sortie[champ] = valeur

    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, carte.schema),
        report={
            "champ": carte.source_name(champ),
            "valeur": valeur,
            "n_valeurs_distinctes_perdues": distinctes,
        },
        warnings=[
            f"'{carte.source_name(champ)}' portait {distinctes} valeur(s) distincte(s) lues "
            "dans la source ; elles sont remplacées par une constante écrite à la main."
        ],
        literals=[
            {
                "champ": f"set_champ.{champ}",
                "valeur": valeur,
                "origine": "litteral",
                "etape": "set_champ",
            }
        ],
        applied={"champ": champ, "valeur": valeur},
    )


# ============================================================================ champ_calcule


@operation_attributaire(
    "champ_calcule",
    "Crée un champ à partir des champs existants, par la grammaire fermée.",
    PORTEE_MORCEAU,
)
def champ_calcule(ctx: ContexteAttributaire) -> ResultatOperation:
    """Combine des champs existants. Aucune valeur ne vient de l'extérieur.

    L'expression passe par la même grammaire fermée que les filtres : liste
    blanche de nœuds vérifiée **avant** évaluation, parcours explicite, pas
    d'`eval`. La géométrie est hors de portée (`carte.colonnes()` l'exclut).
    """
    carte = ctx.morceau
    nom = _valid_name(ctx.param("nom", requis=True))
    expression = str(ctx.param("expression", requis=True))
    # La seule creation de colonne que l'operation ne sait pas typer d'elle-
    # meme : `pop / surface` est un rapport, `pop_h + pop_f` une quantite, et
    # l'expression ne dit pas laquelle. Elle se declare donc, avec pour defaut
    # le seul type dont l'erreur se voit a la refusion.
    type_attribut = type_canonique(ctx.param("type_attribut", TYPE_PAR_DEFAUT))

    valeurs = evaluate_expression(
        expression, carte.frame, dialect=FIELD_DIALECT, columns=carte.colonnes()
    )
    sortie = carte.frame.copy()
    sortie[nom] = valeurs

    manquantes = int(sortie[nom].isna().sum())
    avertissements: list[str] = []
    if manquantes:
        avertissements.append(
            f"{manquantes} valeur(s) de '{nom}' sont manquantes : le calcul n'a pas abouti "
            "pour ces entités (division par zéro, racine d'un négatif, champ vide). Elles "
            "restent manquantes, elles ne sont pas remplacées."
        )

    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, [*carte.schema, {"name": nom, "source_name": nom}]),
        types_crees={nom: type_attribut},
        report={
            "champ": nom,
            "expression": expression,
            "n_manquantes": manquantes,
            "type_attribut": type_attribut,
        },
        warnings=avertissements,
        applied={"nom": nom, "expression": expression, "type_attribut": type_attribut},
    )


# ============================================================================ renommer_champ


@operation_attributaire(
    "renommer_champ",
    "Renomme un champ, jusque dans le fichier produit. Le nom du producteur est tracé.",
    PORTEE_MORCEAU,
)
def renommer_champ(ctx: ContexteAttributaire) -> ResultatOperation:
    """Renomme un champ ; par défaut, le nouveau nom est aussi celui du fichier produit.

    Jusqu'au 2026-09-30, seul le nom **interne** changeait : l'export
    réaffichait le nom du producteur (`source_name`), si bien qu'un renommage
    annoncé `apres = 'value'` ressortait sous son ancien nom, sans un mot --
    et qu'aucune opération ne permettait de nommer une propriété comme un
    outil aval l'exige. Le nom du producteur n'est plus perdu pour autant :
    il est rendu au `report` (`nom_producteur`) et un avertissement dit ce
    qui sera écrit.

    `a_l_export=false` garde l'ancien comportement : renommage pour le confort
    des expressions, fichier produit sous le nom du producteur -- et le dit.
    """
    carte = ctx.morceau
    champ = carte.column(ctx.param("champ", requis=True))
    nouveau = _valid_name(ctx.param("nouveau_nom", requis=True))
    a_l_export = ctx.param("a_l_export", True)
    if not isinstance(a_l_export, bool):
        raise MappingError("'a_l_export' doit valoir true ou false.", hint=_HINT)
    if nouveau in carte.colonnes():
        raise MappingError(f"Le champ '{nouveau}' existe déjà dans '{carte.layer_id}'.", hint=_HINT)
    producteur = carte.source_name(champ)
    if a_l_export:
        # Deux propriétés du même nom dans le fichier : l'une écraserait l'autre.
        affiches = {str(c.get("source_name") or c["name"]) for c in carte.schema if str(c["name"]) != champ}
        if nouveau in affiches:
            raise MappingError(
                f"Un autre champ de '{carte.layer_id}' s'écrit déjà '{nouveau}' dans le fichier "
                "produit : les deux propriétés se confondraient. Renomme ou supprime l'autre d'abord.",
                hint=_HINT,
            )

    sortie = carte.frame.rename(columns={champ: nouveau})
    base = [
        {**c, "name": nouveau, **({"source_name": nouveau} if a_l_export else {})}
        if str(c["name"]) == champ
        else c
        for c in carte.schema
    ]
    avertissement = (
        f"'{producteur}' (nom du producteur) sera écrit '{nouveau}' dans le fichier produit."
        if a_l_export
        else f"Renommage interne seulement (a_l_export = false) : le fichier produit gardera "
        f"'{producteur}', le nom du producteur."
    )

    # Un renommage cree une colonne du point de vue du controle de types : le
    # nom est nouveau. Son comportement, lui, n'a pas change -- on reprend
    # donc celui que le champ portait, jamais le defaut, qui ferait recopier
    # une population parce qu'elle a change de nom.
    ancien = {a.nom: a.type for a in ctx.carte.table.attributs}
    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, base),
        types_crees={nouveau: ancien.get(champ, TYPE_PAR_DEFAUT)},
        report={
            "avant": champ,
            "apres": nouveau,
            "nom_producteur": producteur,
            "nom_dans_le_fichier": nouveau if a_l_export else producteur,
        },
        warnings=[avertissement],
        applied={"champ": champ, "nouveau_nom": nouveau, "a_l_export": a_l_export},
    )


# ============================================================================ supprimer_champ


@operation_attributaire("supprimer_champ", "Retire des champs de la couche.", PORTEE_MORCEAU)
def supprimer_champ(ctx: ContexteAttributaire) -> ResultatOperation:
    """Retire des champs, en disant lesquels.

    Une suppression silencieuse se retrouve à l'export, quand un champ attendu
    manque et que plus personne ne sait à quelle étape il est parti.
    """
    carte = ctx.morceau
    demandes = ctx.param("champs", requis=True)
    if not isinstance(demandes, list) or not demandes:
        raise MappingError("'champs' doit être une liste non vide de noms de champs.", hint=_HINT)

    internes = [carte.column(nom) for nom in demandes]
    restants = [c for c in carte.colonnes() if c not in internes]
    if not restants:
        raise MappingError(
            "Supprimer tous les champs laisserait une couche sans attributs : plus rien "
            "ne pourrait y être joint, classé ou étiqueté.",
            hint=_HINT,
        )

    sortie = carte.frame.drop(columns=internes)
    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, carte.schema),
        report={
            "supprimes": [carte.source_name(nom) for nom in internes],
            "restants": len(restants),
        },
        applied={"champs": internes},
    )


# ============================================================================ caster_champ


@operation_attributaire(
    "caster_champ",
    "Convertit le type d'un champ. Les conversions ratées se comptent.",
    PORTEE_MORCEAU,
)
def caster_champ(ctx: ContexteAttributaire) -> ResultatOperation:
    """Convertit un champ, et **compte ce qui n'a pas pu l'être**.

    Une conversion qui échoue ne fait pas échouer l'opération : la valeur
    devient manquante et le compte figure au rapport — un fichier de terrain
    contient toujours quelques « n/a », et refuser le tout obligerait à le
    nettoyer avant de savoir s'il a un intérêt.
    """
    import pandas as pd

    carte = ctx.morceau
    champ = carte.column(ctx.param("champ", requis=True))
    cible = ctx.choice("type", CAST_TYPES)

    avant_manquantes = int(carte.frame[champ].isna().sum())
    sortie = carte.frame.copy()
    colonne = sortie[champ]

    if cible in ("entier", "reel"):
        converti = pd.to_numeric(colonne, errors="coerce")
        if cible == "entier":
            # `Int64` et non `int64` : le type nullable de pandas garde les
            # manquants manquants, là où `int64` les remplacerait par un nombre.
            converti = converti.round().astype("Int64")
        sortie[champ] = converti
    elif cible == "booleen":
        sortie[champ] = colonne.map(_vers_booleen).astype("boolean")
    else:
        sortie[champ] = colonne.astype("string")

    perdues = int(sortie[champ].isna().sum()) - avant_manquantes
    avertissements: list[str] = []
    if perdues > 0:
        avertissements.append(
            f"{perdues} valeur(s) de '{carte.source_name(champ)}' n'ont pas pu être "
            f"converties en {cible} : elles deviennent manquantes. Une valeur manquante "
            "reste manquante, elle n'est pas remplacée par zéro."
        )

    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, carte.schema),
        report={
            "champ": carte.source_name(champ),
            "type": cible,
            "n_conversions_ratees": max(perdues, 0),
        },
        warnings=avertissements,
        applied={"champ": champ, "type": cible},
    )


# ============================================================================ classifier


def _bornes_declarees(ctx: ContexteAttributaire) -> tuple[list[float], dict[str, Any]]:
    """Bornes manuelles : elles doivent dire d'où elles viennent."""
    brut = ctx.param("bornes", requis=True)
    valeurs, litteral = read_declared(
        brut,
        champ="classifier.bornes",
        cle="valeurs",
        etape="classifier",
        quoi="Des bornes de classification fournies à la main",
    )
    if not isinstance(valeurs, list | tuple) or len(valeurs) < 3:
        raise MappingError(
            "Des bornes manuelles demandent au moins trois nombres (deux classes) : "
            f"reçu {valeurs!r}.",
            hint=_HINT,
        )
    bornes = [float(v) for v in valeurs]
    if any(bornes[i] >= bornes[i + 1] for i in range(len(bornes) - 1)):
        raise MappingError(
            f"Les bornes doivent être strictement croissantes : {bornes}.", hint=_HINT
        )
    litteral["valeur"] = bornes
    return bornes, litteral


@operation_attributaire(
    "classifier",
    "Range les valeurs en classes. Les bornes sont calculées, sauf en manuel.",
    # Des quantiles calcules sur une tuile ne sont pas ceux de la couche : la
    # meme valeur tomberait dans deux classes differentes selon l'endroit.
    PORTEE_CARTE,
)
def classifier(ctx: ContexteAttributaire) -> ResultatOperation:
    """Classification en `n` classes, **bornes calculées sur la donnée**.

    Quatre méthodes calculent leurs bornes et les rendent : c'est ce que le
    rapport doit citer, pas le nom de la méthode. `manuel` accepte des bornes
    fournies, mais elles portent alors `origine: "utilisateur"` et sont
    comptées comme littéraux — des seuils écrits de mémoire ont l'air aussi
    justes que des seuils mesurés.
    """
    import numpy as np
    import pandas as pd

    carte = ctx.morceau
    champ = carte.column(ctx.param("champ", requis=True))
    methode = ctx.choice("methode", CLASSIFICATIONS, "quantiles")

    valeurs = carte.frame[champ].astype("float64")
    presentes = valeurs.dropna().to_numpy()
    if presentes.size == 0:
        raise MappingError(
            f"'{carte.source_name(champ)}' ne porte aucune valeur exploitable : il n'y a "
            "rien à classer.",
            hint=_HINT,
        )

    literals: list[dict[str, Any]] = []
    if methode == "manuel":
        bornes, litteral = _bornes_declarees(ctx)
        literals.append(litteral)
        n_classes = len(bornes) - 1
    else:
        n_classes = as_int(ctx.param("n_classes", 5), "n_classes", minimum=2)
        bornes = bornes_calculees(presentes, methode, n_classes)
        n_classes = len(bornes) - 1

    tableau = np.asarray(bornes, dtype="float64")
    nom = f"{champ}_classe"
    sortie = carte.frame.copy()
    # `include_lowest` : sans lui la plus petite valeur tombe hors de sa
    # propre classe et devient manquante, ce qui se voit sur la carte comme
    # un trou.
    sortie[nom] = pd.cut(
        valeurs, bins=tableau, labels=False, include_lowest=True, duplicates="drop"
    )

    effectifs = sortie[nom].value_counts(dropna=False).sort_index()
    hors_classe = int(sortie[nom].isna().sum()) - int(valeurs.isna().sum())

    avertissements: list[str] = []
    if hors_classe > 0:
        avertissements.append(
            f"{hors_classe} valeur(s) tombent hors des bornes et restent sans classe. "
            "Sur une carte, elles seront vides -- ce qui ne se distingue pas d'une "
            "donnée absente."
        )
    if methode == "manuel":
        avertissements.append(
            "Bornes fournies et non calculées : elles sont comptées comme littéraux et "
            "affichées à la validation."
        )

    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, [*carte.schema, {"name": nom, "source_name": nom}]),
        # Un numero de classe : il se recopie, il ne se somme ni ne se moyenne.
        types_crees={nom: FIXE},
        report={
            "champ": carte.source_name(champ),
            "methode": methode,
            "n_classes": n_classes,
            "bornes": [round(float(b), 6) for b in bornes],
            "effectifs": {str(k): int(v) for k, v in effectifs.items()},
            "n_sans_classe": max(hors_classe, 0),
        },
        warnings=avertissements,
        literals=literals,
        applied={"champ": champ, "methode": methode, "bornes": [float(b) for b in bornes]},
    )


# ============================================================================ normaliser


@operation_attributaire(
    "normaliser",
    "Ramène un champ à une échelle comparable (min-max ou centré-réduit).",
    # Meme motif que `classifier` : les extrema d'une tuile ne sont pas ceux
    # de la couche, et une valeur normalisee par tuile n'est comparable a rien.
    PORTEE_CARTE,
)
def normaliser(ctx: ContexteAttributaire) -> ResultatOperation:
    """Normalisation min-max ou centré-réduit, bornes calculées sur la donnée."""
    import numpy as np

    carte = ctx.morceau
    champ = carte.column(ctx.param("champ", requis=True))
    methode = ctx.choice("methode", NORMALISATIONS, "minmax")

    valeurs = carte.frame[champ].astype("float64")
    presentes = valeurs.dropna()
    if presentes.empty:
        raise MappingError(
            f"'{carte.source_name(champ)}' ne porte aucune valeur : rien à normaliser.",
            hint=_HINT,
        )

    if methode == "minmax":
        bas, haut = float(presentes.min()), float(presentes.max())
        if bas == haut:
            raise MappingError(
                "Toutes les valeurs sont identiques : une normalisation min-max "
                "diviserait par zéro.",
                hint=_HINT,
            )
        resultat = (valeurs - bas) / (haut - bas)
        reperes = {"min": bas, "max": haut}
    else:
        moyenne, ecart = float(presentes.mean()), float(presentes.std(ddof=0))
        if ecart == 0:
            raise MappingError(
                "L'écart-type est nul : un centrage-réduction diviserait par zéro.",
                hint=_HINT,
            )
        resultat = (valeurs - moyenne) / ecart
        reperes = {"moyenne": moyenne, "ecart_type": ecart}

    nom = f"{champ}_{methode}"
    sortie = carte.frame.copy()
    sortie[nom] = resultat.replace([np.inf, -np.inf], np.nan)

    return ResultatOperation(
        frame=sortie,
        schema=schema_for(sortie, [*carte.schema, {"name": nom, "source_name": nom}]),
        # Une valeur normalisee est un rapport : elle se moyenne en ponderant
        # par la surface, jamais ne se somme.
        types_crees={nom: INTENSIF},
        report={
            "champ": carte.source_name(champ),
            "methode": methode,
            "reperes": {cle: round(v, 6) for cle, v in reperes.items()},
            "sortie": nom,
        },
        warnings=[
            "Les repères sont ceux de cette couche : une valeur normalisée n'est "
            "comparable qu'à l'intérieur d'elle."
        ],
        applied={"champ": champ, "methode": methode},
    )


# ============================================================================ filter_attributs


@operation_attributaire(
    "filter_attributs",
    "Garde les entités dont l'expression est vraie. Grammaire fermée.",
    PORTEE_MORCEAU,
)
def filter_attributs(ctx: ContexteAttributaire) -> ResultatOperation:
    """Filtre par une expression de la grammaire fermée.

    Ni `eval`, ni `DataFrame.query` : l'expression est vérifiée contre une
    liste blanche de nœuds **avant** d'être évaluée par un parcours explicite.
    La colonne de géométrie est tenue hors de portée par `carte.columns()`.
    """
    carte = ctx.morceau
    expression = str(ctx.param("expression", requis=True))
    masque = boolean_mask(expression, carte, FILTER_DIALECT)
    retenues = carte.frame[masque]

    return ResultatOperation(
        frame=retenues,
        schema=schema_for(retenues, carte.schema),
        report=counted(len(carte.frame), len(retenues), expression=expression),
        warnings=empty_warning(retenues, "filter_attributs"),
        applied={"expression": expression},
    )


# ============================================================================ trier_limiter


@operation_attributaire(
    "trier_limiter",
    "Trie sur un champ et garde les n premières entités.",
    # Un « top 10 » par tuile n'est pas le top 10 de la couche.
    PORTEE_CARTE,
)
def trier_limiter(ctx: ContexteAttributaire) -> ResultatOperation:
    """Un « top 10 » se **calcule** : il ne se choisit pas à la main.

    Le tri porte sur un champ existant, et les valeurs manquantes finissent
    toujours en queue quel que soit le sens : sans cela, un tri décroissant sur
    un champ à trous rendrait des entités sans valeur en tête du classement.
    """
    carte = ctx.morceau
    champ = carte.column(ctx.param("champ", requis=True))
    sens = ctx.choice("sens", ("desc", "asc"), "desc")
    combien = as_int(ctx.param("n", requis=True), "n")

    triees = carte.frame.sort_values(
        by=champ, ascending=(sens == "asc"), na_position="last", kind="stable"
    )
    retenues = triees.head(combien)
    manquantes = int(carte.frame[champ].isna().sum())

    avertissements = empty_warning(retenues, "trier_limiter")
    if manquantes:
        avertissements.append(
            f"{manquantes} entité(s) n'ont pas de valeur pour '{carte.source_name(champ)}' : "
            "elles sont classées en queue et ne peuvent donc pas entrer dans un premier "
            "rang."
        )

    return ResultatOperation(
        frame=retenues,
        schema=schema_for(retenues, carte.schema),
        report=counted(
            len(carte.frame),
            len(retenues),
            champ=carte.source_name(champ),
            sens=sens,
            n_demande=combien,
            n_sans_valeur=manquantes,
        ),
        warnings=avertissements,
        applied={"champ": champ, "sens": sens, "n": combien},
    )


__all__ = [
    "CAST_TYPES",
    "FIELD_DIALECT",
    "FILTER_DIALECT",
    "NORMALISATIONS",
    "ContexteAttributaire",
    "OperationAttributaire",
    "ResultatOperation",
    "get",
    "operation_attributaire",
    "operations_attributaires",
]
