"""Le chantier (to_do §4.3, lot 5 — première moitié) : sources, étapes, sortie,
exécutées et rendues en entier avant qu'aucune fenêtre ne s'ouvre.

**Résolution retenue par la synthèse (§2.1), et qui commande tout ce fichier** :
trois dossiers (A, D, F), indépendamment, lisent « vérifier sans rien exécuter »
(to_do §4.3) comme « sans écrire chez l'utilisateur », pas « sans aucun calcul ».
Le chantier tourne donc **en entier**, dans le dossier de travail
(`travail.resoudre_dossier_travail`), avant que le texte ou l'empreinte
n'existent — exactement comme le faisaient `map_op`/`map_plan_run`, retirés
depuis au profit de ce chantier. Chaque étape produit une carte réelle, avec son `report` réel et
ses `warnings` réels ; ce n'est qu'ensuite que `corps_chantier()` et l'empreinte
sont calculés, sur cette même exécution.

**Ce que ce fichier livre** (mission reçue : « orchestration, rendu textuel,
empreinte ») :

- `Chantier` — la déclaration : des sources (des fichiers déjà résolus par un
  gardien, ailleurs), des étapes ordonnées qui désignent leurs entrées **par
  nom** (celui d'une source ou d'une étape antérieure — voir « point dur n°1 »
  ci-dessous), une sortie ;
- `construire()` — l'exécution réelle, dans le dossier de travail, jamais dans
  celui de l'utilisateur ;
- `corps_chantier()` — le texte, qui fusionne les trois gabarits repérés par le
  dossier A (`aiw.mapping.plan.approval_body`, les deux
  `MappingController.preview_export`), dans l'ordre non négociable du §4.3 :
  sources, étapes avec leur effet chiffré, sortie avec ce qu'elle coûte ;
- l'empreinte — `gardes.empreinte.empreinte_structure()` sur la **même**
  structure canonique que celle qui alimente le texte (interdit n°9 : « le
  graphe affiché est celui qui sera exécuté »), et `verifier_avant_execution()`
  / `executer()`, qui la font mordre réellement.

**Ce que ce fichier NE fait PAS**, et ce n'est pas un oubli : aucun outil MCP,
aucune ligne dans `aiw/approval/`. `executer()` ci-dessous EST le geste qui
écrit chez l'utilisateur — mais il n'est gardé ici que par la vérification
d'empreinte, jamais par une fenêtre. C'est le mécanisme qu'une future extension
du portail de validation (session séparée, cf. mission) invoquera **après**
avoir montré `corps_chantier()` et obtenu l'accord de l'utilisateur — pas un
remplacement de cette fenêtre, et pas une autorisation qu'il s'accorderait à
lui-même : sans cette extension, rien n'appelle `executer()` depuis un outil
réel.

## Point dur n°1 — comment une étape désigne ses entrées

**Résolu, pas laissé ouvert.** Chaque étape porte un `nom_sortie` et référence
ses entrées par les `nom_sortie` de sources ou d'étapes déjà déclarées avant
elle dans le chantier (`EtapeChantier.entrees`, un tuple de noms). C'est la
forme suggérée par la mission, retenue telle quelle : un futur outil
`map_..._add` pourra construire un chantier pas à pas de la même manière que
`pptx_plan_add` empile ses étapes, en nommant chaque sortie au fur et à mesure.
La validation de ces références (nom connu, arité correcte selon la famille,
pas de collision de nom) a lieu à la **construction** de l'objet `Chantier`
lui-même (`Chantier.__post_init__`), avant tout calcul — sur le même principe
que `Plan.build()` valide la forme d'un plan sans rien exécuter.

## Point dur n°2 — la résolution des désignations d'emprise et de CRS déclaré

**Partiellement résolu : l'emprise l'est, le CRS déclaré non lu dans un
fichier ne l'est pas (parce qu'aucune des 33 opérations des lots 2-4 n'en a
besoin — voir plus bas).**

`grille` et `filter_emprise` (lot 2) exigent un `Extent` déjà résolu dans leur
contexte ; leur propre module documentait que cette résolution suppose « un
registre de couches nommées que ce lot n'a pas » et renvoyait au chantier. Ce
fichier la fournit : `_layer_bounds_pour()` / `_feature_bounds_pour()`
construisent, depuis le registre des cartes **déjà chargées ou produites à ce
point du chantier**, les deux fonctions de rappel qu'attend
`aiw.mapping.extent.resolve_extent()` (réemployé tel quel, jamais réécrit).
Une étape porte donc, en plus de ses `entrees` nommées, un `emprise` optionnel
au format brut habituel (`{"from_layer": ...}`, `{"from_feature": {...}}`,
`{"literal": [...], "origine": "utilisateur"}`) — restreint aux deux seules
opérations qui en ont l'usage, refusé ailleurs (`Chantier.__post_init__`).

Ce que ce fichier ne fait PAS, et ce n'est pas un oubli non plus : aucune des
33 opérations livrées aux lots 2 à 4 ne prend un CRS déclaré par l'utilisateur
en paramètre (celui d'un fichier qui n'en porte pas est réglé une fois, en
amont, par `CarteGeree.depuis_fichier`/`CarteRaster.depuis_fichier`, avant
que le chantier ne voie la carte). Il n'y a donc rien à résoudre de ce côté à
ce lot — cette moitié du point dur n°2 n'a simplement pas d'objet avec le
catalogue actuel.

## La divergence `jointure_attributaire` — laissée ouverte, et pourquoi

Cette opération (une **table** du dossier autorisé jointe à une carte, pas une
seconde carte) a besoin d'un `read_table` résolu par un gardien. Elle n'est
**pas** implémentée ici : l'ajouter supposerait de modifier
`operations_attributaires.py`, ce que la mission de ce lot interdit
explicitement (« tu n'en réécris aucune »), ou d'inventer un mécanisme dont
personne n'a validé la forme. Ce que ce module peut dire, pour la session qui
tranchera : **si** cette opération rejoint un jour le catalogue attributaire
avec un paramètre désignant une table, le `Chantier` serait l'endroit logique
pour fournir le `read_table` correspondant — exactement comme il fournit
`layer_bounds`/`feature_bounds` à `resolve_extent` ci-dessus —, à condition que
le chemin de cette table soit lui aussi déjà résolu par un gardien avant
d'atteindre le chantier, symétriquement aux sources de carte.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import LayerError, MappingError
from ..security.paths import WorkspaceGuard
from . import operations_attributaires as _attributaires
from . import operations_naires as _naires
from . import operations_unaires as _unaires
from .carte_geree import CarteGeree
from .carte_raster import CarteRaster
from .carte_vecteur import CarteVecteur
from .ecrivains import Ecrivain, Reserve, ecrivain_pour
from .gardes.empreinte import empreinte_structure, verifier_empreinte
from .primitives.crs import working_crs_details
from .primitives.extent import resolve_extent
from .primitives.layers import normalize_layer_id
from .primitives.lineage import Lineage
from .travail import resoudre_dossier_travail

#: Ce qu'un registre de chantier porte. **`CarteGeree` et non `CarteVecteur`** :
#: entre deux étapes, une couche est un gestionnaire qui sait où sont ses
#: sous-cartes, jamais des entités en mémoire. La seule `CarteVecteur` du
#: chantier vit le temps d'un pas, à l'intérieur du pilote.
Carte = CarteGeree | CarteRaster

#: Combien de cartes chaque famille prend en entrée — structurel, pas déclaré
#: par étape : une opération n-aire en prend toujours deux (lot 3), les deux
#: autres familles toujours une (lots 2 et 4).
_ARITE: dict[str, int] = {"unaire": 1, "naire": 2, "attributaire": 1}

#: Les deux seules opérations unaires qui lisent `ctx.emprise` (lot 2). Une
#: emprise fournie à toute autre étape est un paramètre que personne ne
#: consommerait jamais : elle se refuse plutôt que de rester silencieusement
#: ignorée.
_OPERATIONS_AVEC_EMPRISE = frozenset({"grille", "filter_emprise"})

_HINT = (
    "Un chantier décrit des sources identifiées, des étapes qui nomment leurs entrées "
    "parmi les sorties déjà produites, et une sortie. construire() l'exécute en entier "
    "dans le dossier de travail avant que rien ne soit montré."
)


def _get_operation(famille: str, nom: Any) -> Any:
    """L'opération du catalogue de `famille`, ou le refus (qui liste les noms réels)
    que chaque catalogue porte déjà — jamais réimplémenté ici."""
    if famille == "unaire":
        return _unaires.get(nom)
    if famille == "naire":
        return _naires.get(nom)
    return _attributaires.get(nom)


def _json_safe(valeur: Any) -> Any:
    """Coercition défensive vers des types JSON natifs.

    `empreinte_structure()` (gardes/empreinte.py) appelle `json.dumps` sans
    `default=` : un scalaire numpy ou un `Path` glissé dans un `report` ou un
    `applied` par une opération ferait échouer l'empreinte, jamais le calcul
    lui-même. Les opérations des lots 2 à 4 castent déjà explicitement en
    `int`/`float` natifs dans l'immense majorité des cas ; cette fonction est
    le filet, pas le mécanisme principal.
    """
    if isinstance(valeur, dict):
        return {str(cle): _json_safe(v) for cle, v in valeur.items()}
    if isinstance(valeur, list | tuple):
        return [_json_safe(v) for v in valeur]
    if isinstance(valeur, str | int | float | bool) or valeur is None:
        return valeur
    if isinstance(valeur, Path):
        return str(valeur)
    item = getattr(valeur, "item", None)
    if callable(item):
        try:
            return item()
        except (TypeError, ValueError):
            pass
    return str(valeur)


# ================================================================== sources


@dataclass(frozen=True)
class SourceVecteur:
    """Un fichier vectoriel à charger — chemin déjà résolu par un gardien,
    ailleurs (invariant n°1 du dépôt) : ce module ne construit aucun chemin."""

    nom: str
    chemin: Path
    display_path: str
    spec: Any = None
    sidecars: dict[str, Path] | None = None
    max_features: int = 50_000
    role: str = "donnee"

    def __post_init__(self) -> None:
        object.__setattr__(self, "nom", normalize_layer_id(self.nom))


@dataclass(frozen=True)
class SourceRaster:
    """Un fichier raster à charger — mêmes garanties que `SourceVecteur`."""

    nom: str
    chemin: Path
    display_path: str
    spec: dict[str, Any]
    max_pixels: int
    max_bytes: int
    default_resampling: dict[str, str]
    role: str = "donnee"

    def __post_init__(self) -> None:
        object.__setattr__(self, "nom", normalize_layer_id(self.nom))


Source = SourceVecteur | SourceRaster


# =================================================================== étapes


@dataclass(frozen=True)
class EtapeChantier:
    """Une étape : une opération d'un des trois catalogues fermés, ses
    entrées nommées, ses paramètres, sa sortie nommée.

    `emprise` porte une désignation **brute** (`{"from_layer": ...}`, etc.),
    au même format que partout ailleurs dans le dépôt — jamais un `Extent`
    déjà résolu : c'est `construire()` qui la résout, une fois qu'il connaît
    toutes les cartes déjà chargées ou produites avant cette étape (point dur
    n°2, voir la docstring du module).
    """

    nom_sortie: str
    famille: str
    operation: str
    entrees: tuple[str, ...]
    params: dict[str, Any] = field(default_factory=dict)
    emprise: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.famille not in _ARITE:
            raise MappingError(
                f"Famille d'étape inconnue : {self.famille!r}. Attendu : "
                f"{', '.join(_ARITE)}.",
                hint=_HINT,
            )
        object.__setattr__(self, "nom_sortie", normalize_layer_id(self.nom_sortie))
        object.__setattr__(self, "entrees", tuple(normalize_layer_id(n) for n in self.entrees))


# =================================================================== sortie


@dataclass(frozen=True)
class SortieChantier:
    """La sortie : quelle carte déjà produite, où l'écrire, dans quel CRS.

    `chemin` est déjà résolu par un gardien, ailleurs — le chantier ne le
    construit jamais lui-même, et `executer()` (plus bas) ne fait qu'écrire
    à cette adresse déjà confinée.
    """

    layer_id: str
    chemin: Path
    display_path: str
    crs: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "layer_id", normalize_layer_id(self.layer_id))


# ================================================================= chantier


@dataclass(frozen=True)
class Chantier:
    """La déclaration complète : sources, étapes ordonnées, sortie.

    La forme est validée **entièrement à la construction** — noms uniques,
    références connues, arité correcte par famille, opérations réelles du
    catalogue, emprise réservée aux deux opérations qui la consomment — sur
    le même principe que `aiw.mapping.plan.build()` valide un plan sans rien
    exécuter. Une fois construit, un `Chantier` est donc déjà une forme sûre :
    `construire()` (plus bas) ne fait plus que l'exécuter réellement.
    """

    working_crs: str
    sources: tuple[Source, ...]
    sortie: SortieChantier
    etapes: tuple[EtapeChantier, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "sources", tuple(self.sources))
        object.__setattr__(self, "etapes", tuple(self.etapes))

        working_crs_details(self.working_crs)

        if not self.sources:
            raise MappingError("Un chantier exige au moins une source.", hint=_HINT)

        connues: dict[str, str] = {}
        for source in self.sources:
            if source.nom in connues:
                raise MappingError(
                    f"Le nom '{source.nom}' est porté par plus d'une source.", hint=_HINT
                )
            connues[source.nom] = "raster" if isinstance(source, SourceRaster) else "vecteur"

        for etape in self.etapes:
            if etape.nom_sortie in connues:
                raise LayerError(
                    f"L'étape '{etape.nom_sortie}' porte un nom déjà utilisé par une source "
                    "ou une étape antérieure : écraser une carte ferait disparaître sa "
                    "lignée. Donne un `nom_sortie` distinct.",
                    hint=_HINT,
                )

            arite = _ARITE[etape.famille]
            if len(etape.entrees) != arite:
                raise MappingError(
                    f"Étape '{etape.nom_sortie}' ({etape.operation}, famille "
                    f"{etape.famille}) : {arite} entrée(s) attendue(s), "
                    f"{len(etape.entrees)} donnée(s).",
                    hint=_HINT,
                )
            for nom in etape.entrees:
                if nom not in connues:
                    dispo = ", ".join(sorted(connues)) or "(aucune)"
                    raise LayerError(
                        f"Étape '{etape.nom_sortie}' ({etape.operation}) : carte '{nom}' "
                        f"inconnue à ce point du chantier. Cartes disponibles : {dispo}.",
                        hint=_HINT,
                    )
                if connues[nom] == "raster":
                    raise MappingError(
                        f"Étape '{etape.nom_sortie}' ({etape.operation}) : '{nom}' est une "
                        "carte raster. Le raster n'entre pas encore dans ces trois familles "
                        "de transformations (arbitrage n°3, familles propres au raster — "
                        "hors de ce lot).",
                        hint=_HINT,
                    )

            operation = _get_operation(etape.famille, etape.operation)
            if etape.emprise is not None and (
                etape.famille != "unaire" or operation.name not in _OPERATIONS_AVEC_EMPRISE
            ):
                raise MappingError(
                    f"Étape '{etape.nom_sortie}' ({etape.operation}) ne prend pas d'emprise "
                    f"désignée : seules {', '.join(sorted(_OPERATIONS_AVEC_EMPRISE))} en ont "
                    "l'usage.",
                    hint=_HINT,
                )

            connues[etape.nom_sortie] = "vecteur"

        if self.sortie.layer_id not in connues:
            dispo = ", ".join(sorted(connues)) or "(aucune)"
            raise LayerError(
                f"La sortie désigne '{self.sortie.layer_id}', absent du chantier. Cartes "
                f"disponibles : {dispo}.",
                hint=_HINT,
            )


# ========================================================== résolution d'emprise


def _layer_bounds_pour(
    cartes: dict[str, Carte],
) -> Callable[[str], tuple[tuple[float, float, float, float], str]]:
    """Le rappel `layer_bounds` qu'attend `resolve_extent()` (§ point dur n°2),
    construit sur le registre des cartes déjà chargées ou produites."""

    def _rappel(nom: str) -> tuple[tuple[float, float, float, float], str]:
        carte = cartes.get(nom)
        if not isinstance(carte, CarteGeree):
            dispo = ", ".join(sorted(n for n, c in cartes.items() if isinstance(c, CarteGeree)))
            raise LayerError(
                f"'{nom}' n'est pas une carte vectorielle connue à ce point du chantier. "
                f"Cartes disponibles : {dispo or '(aucune)'}.",
                hint=_HINT,
            )
        if carte.n_entites == 0:
            raise LayerError(
                f"'{nom}' est vide : son emprise ne peut pas se calculer.", hint=_HINT
            )
        # L'emprise se lit sur les tuiles, sans charger une seule entite.
        return carte.emprise(), str(carte.crs)

    return _rappel


def _feature_bounds_pour(
    cartes: dict[str, Carte],
) -> Callable[[str, str, Any], tuple[tuple[float, float, float, float], str, int]]:
    """Le rappel `feature_bounds` qu'attend `resolve_extent()`, même registre."""

    def _rappel(
        nom_couche: str, champ: str, valeur: Any
    ) -> tuple[tuple[float, float, float, float], str, int]:
        carte = cartes.get(nom_couche)
        if not isinstance(carte, CarteGeree):
            dispo = ", ".join(sorted(n for n, c in cartes.items() if isinstance(c, CarteGeree)))
            raise LayerError(
                f"'{nom_couche}' n'est pas une carte vectorielle connue à ce point du "
                f"chantier. Cartes disponibles : {dispo or '(aucune)'}.",
                hint=_HINT,
            )
        interne = carte.colonne(champ, quoi="Champ d'emprise")
        bornes, compte = carte.bornes_des_entites(interne, valeur)
        if bornes is None or compte == 0:
            return (0.0, 0.0, 0.0, 0.0), str(carte.crs), 0
        return bornes, str(carte.crs), compte

    return _rappel


# ================================================================ construction


def _fusionner_lignees(cartes: list[Carte]) -> Lineage:
    """Lignée d'une carte née d'une ou deux cartes : elle reprend, elle n'invente pas.

    Même principe que `MappingController._inherit()` (`aiw/controllers/mapping.py`),
    réécrit ici pour `CarteVecteur`/`CarteRaster` plutôt que pour `LayerRef` —
    sources, étapes et littéraux des parents sont recopiés, sources dédupliquées.

    **Limitation assumée, héritée telle quelle de `_inherit()`** (dossier F,
    synthèse §2.5, qui l'avait trouvée comme un vrai défaut du code actuel) :
    le trajet CRS résumé (`lineage.crs`) ne retient que celui de la
    **première** carte — `ctx.a` pour une opération n-aire — quand deux
    entrées ont des trajets distincts. Ce n'est pas silencieux comme
    l'original : le CRS natif de CHAQUE source reste visible individuellement
    dans `lineage.sources` (chaque source y porte son propre `crs_natif`) ;
    seul le résumé de tête, à un seul triplet, est partiel. Le corriger en
    entier demanderait de porter plusieurs trajets dans `Lineage.set_crs()`,
    qui n'accepte qu'un triplet unique — hors de portée de ce lot, puisque
    cela toucherait `aiw.mapping.lineage`, qui ne se modifie pas ici.
    """
    lignee = Lineage()
    for carte in cartes:
        parent = carte.lineage
        for source in parent.sources:
            if source not in lignee.sources:
                lignee.sources.append(dict(source))
        lignee.steps.extend(dict(etape) for etape in parent.steps)
        lignee.literals.extend(dict(litteral) for litteral in parent.literals)
    premier = cartes[0].lineage.crs if cartes else {}
    lignee.set_crs(
        natif=premier.get("natif"),
        travail=str(premier.get("travail") or ""),
        methode=str(premier.get("methode") or "héritée d'une opération"),
    )
    return lignee


def _charger_source(chantier: Chantier, source: Source, *, gardien_travail: WorkspaceGuard) -> Carte:
    if isinstance(source, SourceRaster):
        return CarteRaster.depuis_fichier(
            source.chemin,
            layer_id=source.nom,
            display_path=source.display_path,
            working_crs=chantier.working_crs,
            spec=source.spec,
            max_pixels=source.max_pixels,
            max_bytes=source.max_bytes,
            default_resampling=source.default_resampling,
            role=source.role,
        )
    return CarteGeree.depuis_fichier(
        source.chemin,
        gardien_travail=gardien_travail,
        prefixe=f"sources/{source.nom}",
        layer_id=source.nom,
        display_path=source.display_path,
        working_crs=chantier.working_crs,
        spec=source.spec,
        sidecars=source.sidecars,
        max_features=source.max_features,
        # **Pas encore déclarable depuis le MCP**, et le `None` est explicite
        # plutôt que masqué derrière un `getattr` qui ferait croire au
        # contraire. Tous les champs valent donc `fixe`, ce qui est sûr pour
        # l'aller-retour — un `fixe` est recopié sur chaque morceau et repris
        # tel quel à la refusion, donc la valeur d'origine ressort intacte.
        # Ce qui manque est la possibilité de déclarer `additif` : une somme
        # sur des morceaux, ou une opération de portée `morceau` sur une
        # quantité, n'aurait pas le bon total. Exposer ce paramètre est un
        # ajout au schéma de `map_chantier_construire`, donc au budget d'outil.
        types_attributs=None,
        role=source.role,
    )


def _executer_etape(
    chantier: Chantier,
    etape: EtapeChantier,
    cartes: dict[str, Carte],
) -> tuple[CarteGeree, dict[str, Any]]:
    """Exécute une étape, sous-carte par sous-carte, et rend la carte produite.

    **L'étape ne choisit plus ce qu'elle charge.** Elle fournit au pilote une
    fonction qui sait traiter *un* morceau ; c'est `CarteGeree.appliquer` qui
    décide lequel, dans quel ordre, et quand le relâcher. Pour une opération à
    deux cartes, l'emprise du morceau de la première désigne ce qu'il faut
    charger de la seconde — la couche B n'est donc jamais entière en mémoire
    sous prétexte qu'elle est « la petite ».
    """
    entree_cartes = [cartes[nom] for nom in etape.entrees]
    principale = entree_cartes[0]
    litteraux: list[dict[str, Any]] = []

    litteral_emprise: dict[str, Any] | None = None
    emprise_parcours: tuple[float, float, float, float] | None = None
    if etape.famille == "unaire":
        operation: Any = _unaires.get(etape.operation)
        emprise = None
        if etape.emprise is not None:
            emprise = resolve_extent(
                etape.emprise,
                working_crs=chantier.working_crs,
                layer_bounds=_layer_bounds_pour(cartes),
                feature_bounds=_feature_bounds_pour(cartes),
                etape=etape.operation,
            )
            litteral_emprise = emprise.literal if emprise is not None else None
            if emprise is not None:
                emprise_parcours = tuple(float(v) for v in emprise.bounds)

        def executer(morceau: CarteVecteur) -> Any:
            return operation.run(
                _unaires.ContexteUnaire(
                    carte=principale, morceau=morceau, params=etape.params, emprise=emprise
                )
            )

    elif etape.famille == "naire":
        operation = _naires.get(etape.operation)
        seconde = entree_cartes[1]

        def executer(morceau: CarteVecteur) -> Any:
            # L'emprise de travail de la seconde couche vient des bbox des
            # objets de la premiere -- pas d'un parametre, pas de la couche
            # entiere. C'est ce qui permet de croiser 10 Go et 400 Mo.
            emprise_b = tuple(float(v) for v in morceau.frame.total_bounds)
            morceau_b = seconde.charger(emprise_b)
            seconde.decharger(sauf=emprise_b)
            return operation.run(
                _naires.ContexteNaire(
                    a=principale,
                    b=seconde,
                    morceau_a=morceau,
                    morceau_b=morceau_b,
                    params=etape.params,
                )
            )

    else:
        operation = _attributaires.get(etape.operation)

        def executer(morceau: CarteVecteur) -> Any:
            resultat = operation.run(
                _attributaires.ContexteAttributaire(
                    carte=principale, morceau=morceau, params=etape.params
                )
            )
            for litteral in getattr(resultat, "literals", None) or []:
                if litteral not in litteraux:
                    litteraux.append(dict(litteral))
            return resultat

    carte_produite, parcours = principale.appliquer(
        executer,
        portee=operation.portee,
        layer_id=etape.nom_sortie,
        display_path=etape.nom_sortie,
        prefixe=f"etapes/{etape.nom_sortie}",
        emprise=emprise_parcours,
        operation=operation.name,
    )

    if litteral_emprise is not None:
        litteraux = [*litteraux, litteral_emprise]

    rapports = parcours["rapports"]
    report: dict[str, Any] = dict(rapports[0]) if len(rapports) == 1 else {"par_sous_carte": rapports}
    report.update(
        {
            cle: parcours[cle]
            for cle in (
                "portee",
                "sous_cartes_visitees",
                "sous_cartes_ecrites",
                "sous_cartes_chargees_au_pic",
                "entites_non_reconstituees",
            )
        }
    )
    applied = parcours["applied"]

    lignee = _fusionner_lignees(entree_cartes)
    lignee.add_step(
        operation.name,
        entrees=list(etape.entrees),
        sortie=etape.nom_sortie,
        parametres=_json_safe(applied),
        origine="chantier",
        rapport=_json_safe(report),
    )
    for litteral in litteraux:
        lignee.add_literal(**litteral)
    carte_produite.lineage = lignee

    rapport_etape = {
        "nom_sortie": etape.nom_sortie,
        "famille": etape.famille,
        "operation": operation.name,
        "entrees": list(etape.entrees),
        "applied": _json_safe(applied),
        "report": _json_safe(report),
        "warnings": list(carte_produite.warnings),
        "literals": [_json_safe(dict(litteral)) for litteral in litteraux],
    }
    return carte_produite, rapport_etape


def _lecture_de_source(carte: Carte) -> dict[str, Any]:
    """Ce que la lecture d'une source a décidé ou constaté, pour la fenêtre.

    Sans ce bloc, la fenêtre de validation taisait exactement ce qui ne se lit
    pas dans la donnée : le CRS déclaré de colonnes de coordonnées, un CRS de
    travail accepté hors de son domaine (`spec.hors_domaine`), les géométries
    réparées ou les encodages devinés. La lignée les gardait ; l'utilisateur
    validait sans les voir.
    """
    lignee = getattr(carte, "lineage", None)
    n_entites = getattr(carte, "n_entites", None)
    return {
        "n_entites": int(n_entites) if isinstance(n_entites, int) else None,
        "crs_trajet": _json_safe(dict(getattr(lignee, "crs", None) or {})),
        "litteraux": [_json_safe(dict(lit)) for lit in getattr(lignee, "literals", None) or []],
        "avertissements": [str(a) for a in getattr(carte, "warnings", None) or []],
    }


def _structure_canonique(
    chantier: Chantier,
    cartes: dict[str, Carte],
    rapports_etapes: list[dict[str, Any]],
    crs_effectif: str,
    format_suffixe: str,
    reserves: list[Reserve],
) -> dict[str, Any]:
    """La structure **unique** qui alimente à la fois `corps_chantier()` et
    l'empreinte (interdit n°9 : « le graphe affiché est celui qui sera
    exécuté ») — jamais une reconstruction séparée pour l'un ou pour l'autre.
    """
    sources_lues: list[dict[str, Any]] = []
    for source in chantier.sources:
        for entree in cartes[source.nom].lineage.sources:
            if entree not in sources_lues:
                sources_lues.append(dict(entree))

    return {
        "working_crs": chantier.working_crs,
        "sources": [
            {
                "nom": source.nom,
                "type": "raster" if isinstance(source, SourceRaster) else "vecteur",
                "display_path": source.display_path,
                "role": source.role,
                **_lecture_de_source(cartes[source.nom]),
            }
            for source in chantier.sources
        ],
        "sources_lues": sources_lues,
        "etapes": rapports_etapes,
        "sortie": {
            "layer_id": chantier.sortie.layer_id,
            "display_path": chantier.sortie.display_path,
            "crs_demande": chantier.sortie.crs,
            "crs_effectif": crs_effectif,
            "format": format_suffixe,
            "reserves": [{"texte": r.texte, "dynamique": r.dynamique} for r in reserves],
        },
    }


@dataclass
class ChantierConstruit:
    """Le résultat d'une exécution réelle : les cartes produites, un compte
    rendu par étape, la structure canonique et son empreinte.

    `structure` est un `dict` ordinaire, donc mutable : c'est délibéré, et
    c'est ce qui rend `verifier_avant_execution()` testable sans persistance
    réelle — muter cet objet (ou une copie destinée à tenir lieu de « version
    persistée ») simule exactement ce qu'une divergence entre affichage et
    exécution produirait dans un futur mécanisme de persistance.
    """

    chantier: Chantier
    cartes: dict[str, Carte]
    #: La couche de sortie **recollée**, prête pour l'écrivain. Calculée une
    #: seule fois, à la construction, et gardée : `verifier()` l'a jugée
    #: exportable, et c'est cet objet-là — pas une seconde refusion qui
    #: pourrait différer — qu'`executer()` écrit chez l'utilisateur.
    carte_sortie: CarteVecteur | CarteRaster
    rapports_etapes: list[dict[str, Any]]
    ecrivain: Ecrivain
    reserves_sortie: list[Reserve]
    crs_sortie_effectif: str
    chemin_travail: Path
    alerte_travail: str | None
    structure: dict[str, Any]
    empreinte: str


def construire(
    chantier: Chantier,
    guard_utilisateur: WorkspaceGuard,
    *,
    project_dir: Path | None = None,
) -> ChantierConstruit:
    """Exécute le chantier **en entier**, dans le dossier de travail — jamais
    dans le dossier de l'utilisateur (résolution retenue au §2.1 de la
    synthèse). Rien n'est encore écrit chez l'utilisateur au retour de cet
    appel : c'est `executer()`, plus bas, qui fait ce geste, et seulement
    après vérification de l'empreinte.

    Chaque étape produit une carte réelle (son `report`, ses `warnings` sont
    ceux d'un calcul réellement effectué, pas d'une prévision statique) avant
    que la structure canonique — donc le texte, donc l'empreinte — n'existe.
    L'écrivain de sortie est interrogé ici (`Ecrivain.verifier()`) : un refus
    de format (géométries mixtes sur un `.shp`, raster multibande sur un
    `.asc`...) a donc lieu **avant** que quoi que ce soit ne soit montré,
    comme le veut le contrat de `verifier()`/`ecrire()` posé au lot 1.
    """
    travail_guard, alerte_travail = resoudre_dossier_travail(guard_utilisateur, project_dir=project_dir)

    cartes: dict[str, Carte] = {
        source.nom: _charger_source(chantier, source, gardien_travail=travail_guard)
        for source in chantier.sources
    }

    rapports_etapes: list[dict[str, Any]] = []
    for etape in chantier.etapes:
        carte_produite, rapport_etape = _executer_etape(chantier, etape, cartes)
        cartes[etape.nom_sortie] = carte_produite
        rapports_etapes.append(rapport_etape)

    produite = cartes[chantier.sortie.layer_id]
    # Le seul chargement complet de toute la chaine, et c'est le dernier :
    # ecrire un fichier demande de le voir en entier. C'est aussi ici que les
    # morceaux se recollent, chaque champ selon son type declare.
    carte_sortie = produite.pour_ecriture() if isinstance(produite, CarteGeree) else produite
    ecrivain = ecrivain_pour(str(chantier.sortie.chemin))
    crs_effectif, reserves = ecrivain.verifier(
        carte_sortie, working_crs=chantier.working_crs, crs_demande=chantier.sortie.crs
    )

    chemin_travail = travail_guard.resolve(f"{chantier.sortie.layer_id}{ecrivain.suffix}")
    ecrivain.ecrire(carte_sortie, chemin_travail, crs=crs_effectif, working_crs=chantier.working_crs)

    structure = _structure_canonique(
        chantier, cartes, rapports_etapes, crs_effectif, ecrivain.suffix, reserves
    )
    empreinte = empreinte_structure(structure)

    return ChantierConstruit(
        chantier=chantier,
        cartes=cartes,
        carte_sortie=carte_sortie,
        rapports_etapes=rapports_etapes,
        ecrivain=ecrivain,
        reserves_sortie=reserves,
        crs_sortie_effectif=crs_effectif,
        chemin_travail=chemin_travail,
        alerte_travail=alerte_travail,
        structure=structure,
        empreinte=empreinte,
    )


# =================================================================== texte


def _effet(report: dict[str, Any]) -> str:
    """Le `report` réel d'une étape, rendu en une ligne — son effet chiffré,
    pas le nom de l'opération, qui figure déjà dans le libellé de l'étape.

    Rendu générique (`champ = valeur`, pas une phrase sur mesure par
    opération) : les 33 opérations des lots 2 à 4 ont chacune un vocabulaire
    de `report` différent, et leur donner à chacune une formulation française
    dédiée (comme l'exemple « rattache 34 968 communes... » du to_do) est un
    travail de rédaction à part entière, hors du temps imparti à cette moitié
    de lot. Ce que ce rendu garantit, en attendant : chaque chiffre affiché
    est réel et nommé — jamais paraphrasé, jamais un nom d'opération à sa
    place.
    """
    if not report:
        return "(cette opération ne rend aucun compte chiffré)"
    return ", ".join(f"{cle} = {valeur!r}" for cle, valeur in report.items())


def _ligne_litteral(litteral: dict[str, Any]) -> str:
    """Une valeur qui ne vient pas de la donnée, marquée selon qui l'a décidée.

    `utilisateur` : il l'a donnée, l'agent l'a transmise (un CRS de colonnes,
    une acceptation hors domaine). Toute autre origine : l'agent l'a écrite
    lui-même, et c'est ce que l'utilisateur doit repérer d'abord.
    """
    qui = (
        "valeur déclarée par l'utilisateur"
        if litteral.get("origine") == "utilisateur"
        else "valeur écrite par l'agent"
    )
    return (
        f"[!] {qui} : {litteral.get('champ', '?')} = {litteral.get('valeur')!r} "
        f"(origine : {litteral.get('origine', '?')})"
    )


def corps_chantier(construit: ChantierConstruit) -> str:
    """Le texte que la fenêtre de validation montrera — fusion des trois
    gabarits repérés par le dossier A, dans l'ordre non négociable du §4.3 :

    1. les sources, identifiées (nom, date de lecture, licence) ;
    2. chaque étape avec son effet chiffré, valeurs écrites à la main
       marquées à part ;
    3. la sortie : format, CRS, chemin, et ce que ce format coûte.

    Calculé sur `construit.structure` — la même donnée que l'empreinte —,
    jamais recalculé séparément (interdit n°9).
    """
    structure = construit.structure
    lignes: list[str] = [f"CRS de travail : {structure['working_crs']}", "", "Sources", ""]

    if structure["sources_lues"]:
        for source in structure["sources_lues"]:
            lignes.append(
                f"  {source.get('reference', '?')} ({source.get('kind', '?')}) — lue le "
                f"{source.get('read_at', '?')}, licence : {source.get('licence', 'non déclarée')}"
            )
    else:
        lignes.append("  (aucune — ce chantier ne devrait pas être exportable)")

    for source in structure["sources"]:
        lignes += ["", f"  Lecture de « {source['nom']} » ({source['display_path']})"]
        if source.get("n_entites") is not None:
            lignes.append(f"        {source['n_entites']} entité(s) chargée(s)")
        trajet = source.get("crs_trajet") or {}
        if trajet:
            lignes.append(
                f"        CRS : {trajet.get('natif') or '?'} -> {trajet.get('travail') or '?'}"
                + (f" ({trajet['methode']})" if trajet.get("methode") else "")
            )
        for litteral in source.get("litteraux") or []:
            lignes.append(f"        {_ligne_litteral(litteral)}")
        for avertissement in source.get("avertissements") or []:
            lignes.append(f"        - {avertissement}")

    lignes += ["", "Étapes", ""]
    if structure["etapes"]:
        for indice, etape in enumerate(structure["etapes"], start=1):
            entrees = " + ".join(etape["entrees"])
            lignes.append(f"  {indice}. {etape['operation']}({entrees}) -> {etape['nom_sortie']}")
            lignes.append(f"        {_effet(etape['report'])}")
            for litteral in etape.get("literals") or []:
                lignes.append(f"        {_ligne_litteral(litteral)}")
            for avertissement in etape.get("warnings") or []:
                lignes.append(f"        - {avertissement}")
    else:
        lignes.append("  (aucune — la sortie est une source, non transformée)")

    sortie = structure["sortie"]
    lignes += ["", "Sortie", ""]
    lignes.append(
        f"  {sortie['display_path']} — {sortie['format']}, CRS {sortie['crs_effectif']}"
    )
    if sortie["reserves"]:
        for reserve in sortie["reserves"]:
            marque = "[calculée sur cette carte] " if reserve["dynamique"] else ""
            lignes.append(f"      - {marque}{reserve['texte']}")
    else:
        lignes.append("      (aucune réserve de format)")

    return "\n".join(lignes)


# ================================================================ exécution


def verifier_avant_execution(structure_persistee: dict[str, Any], empreinte_affichee: str) -> None:
    """Garde n°4 (`gardes/empreinte.py`), appliquée au chantier : lève si la
    structure diffère de celle dont `empreinte_affichee` a été calculée.

    Mince exprès : la garde n°4 est déjà écrite et testée isolément
    (`test_verifier_empreinte_leve_sur_toute_divergence`) ; ce module
    l'applique, il ne la réimplémente pas.
    """
    verifier_empreinte(structure_persistee, empreinte_affichee)


def executer(construit: ChantierConstruit, empreinte_affichee: str) -> dict[str, Any]:
    """Le geste qui écrit chez l'utilisateur — le seul de ce module.

    Gardé ici **par l'empreinte seule** : la fenêtre qui l'autoriserait
    vraiment appartient au portail de validation étendu, hors de portée de
    cette moitié de lot (voir la docstring du module). Un futur contrôleur
    n'appelle cette fonction qu'après avoir montré `corps_chantier()` et
    obtenu l'accord de l'utilisateur — jamais avant, et jamais en lui
    substituant cette seule vérification.

    Réécrit depuis la carte en mémoire (`Ecrivain.ecrire()`, une seconde
    fois) plutôt que de copier le fichier déjà posé dans le dossier de
    travail : un copier d'octets ne gérerait pas correctement un format
    multi-fichiers (`.shp` et ses voisins `.dbf`/`.shx`/`.prj`), et repasser
    par `Ecrivain.ecrire()` garantit que le fichier livré est produit par le
    même chemin que celui qu'`Ecrivain.verifier()` a jugé exportable.
    """
    verifier_avant_execution(construit.structure, empreinte_affichee)

    chantier = construit.chantier
    resultat = construit.ecrivain.ecrire(
        construit.carte_sortie,
        chantier.sortie.chemin,
        crs=construit.crs_sortie_effectif,
        working_crs=chantier.working_crs,
    )
    return {
        "chemin": str(chantier.sortie.chemin),
        "format": construit.ecrivain.suffix,
        "crs": construit.crs_sortie_effectif,
        **resultat,
    }


__all__ = [
    "Chantier",
    "ChantierConstruit",
    "EtapeChantier",
    "Source",
    "SourceRaster",
    "SourceVecteur",
    "SortieChantier",
    "construire",
    "corps_chantier",
    "executer",
    "verifier_avant_execution",
]
