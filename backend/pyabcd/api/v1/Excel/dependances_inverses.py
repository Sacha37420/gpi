"""Quelles sorties dépendent d'une colonne de saisie — l'inverse de la
relation que le dépôt savait déjà construire.

**Ce qui manquait, et ce qui ne manquait pas.** `error_dependencies` répond
depuis longtemps à « de quels inputs cette sortie dépend-elle ? », pour
désigner les suspects d'une erreur de calcul. Le diagnostic le dit noir sur
blanc (`diagnostic/calcul.py`) : « Nous connaissons exactement quels éléments
dépendent de quel champ : c'est l'inverse de la relation que nous avons
fournie. » Ce module ne construit donc **aucun nouvel arbre** : il retourne
celui qui existe, à partir des objets déjà bâtis par
`KindErrorResolver` — aucune lecture de base de plus que son analyse.

**À quoi ça sert.** Un commentaire libre modifié ne doit déclencher aucun
calcul ; une surface modifiée doit déclencher les seules méthodes qui la
lisent. `kinds_touches` répond à cette question-là, et c'est tout ce que le
recalcul incrémental demande (to_do_recalcul.md §7, décision D5 : on recalcule
un kind **entier** dès qu'une de ses sorties est touchée, ce qui évite le piège
de la table `errors`, réécrite par kind).

## Les deux garanties

1. **Le doute recalcule.** Un kind dont l'analyse échoue, ou qui ne déclare
   aucune sortie, est **retenu** avec un avertissement. L'erreur à ne jamais
   commettre est de lire « je n'ai pas pu savoir » comme « rien ne dépend de
   cette colonne » : la première coûte du temps, la seconde laisse un
   indicateur périmé à l'écran.
2. **Une sortie partagée tire tous ses écrivains.** Si deux kinds écrivent la
   même colonne physique de `{groupe}default`, le dernier exécuté gagne. Ne
   recalculer que l'un des deux change donc l'identité du dernier écrivain, et
   la valeur finale avec — c'est la divergence trouvée en Phase 4
   (`.doc/documentation_technique/historique/PHASE4_REPORT.md` §2). `kinds_touches` étend donc son choix
   jusqu'au point fixe, et rend des kinds **triés** : l'ordre croissant est ce
   qui rend le résultat reproductible.

## Où c'est gardé

Dans `kind_analysis_cache`, sous la clé « dependances_inverses » : c'est une
analyse de classeur, elle ne change qu'au réimport, et les trois points
d'invalidation existent déjà (`calculation_add`, `kind_delete`,
`calculation_conseil_regle`). Rien n'est persisté en base — décision D3.
"""

import logging

from . import kind_analysis_cache
from .error_dependencies import KindErrorResolver
from ..Utils.Text import simplify

logger = logging.getLogger(__name__)

CLE_CACHE = "dependances_inverses"


def _fabriquer(kind_id: int) -> dict:
    """La carte d'un kind, construite depuis son résolveur d'erreurs.

    Rend `{"sorties_par_input": {colonne de saisie: {(cible, colonne), ...}},
    "sorties": {(cible, colonne), ...}}` — `cible` valant "indicator" ou
    "default", comme `resolve_output_details`.
    """
    resolveur = KindErrorResolver(kind_id)

    sorties_par_input = {}
    sorties = set()
    for cellule, detail in resolveur.output_details.items():
        sortie = (detail["target"], detail["column"])
        sorties.add(sortie)
        for ref in resolveur.inputs_dune_cellule(cellule):
            ligne = resolveur.tables["inputs"].get(ref)
            if not ligne or not ligne.get("name"):
                continue
            sorties_par_input.setdefault(simplify(ligne["name"]), set()).add(sortie)

    return {"sorties_par_input": sorties_par_input, "sorties": sorties}


def carte(kind_id: int) -> dict:
    """La carte inverse d'un kind, mémorisée. Lève ce que l'analyse lève."""
    return kind_analysis_cache.obtenir(kind_id, CLE_CACHE, lambda: _fabriquer(kind_id))


def _cartes(kind_ids) -> tuple[dict, list]:
    """`({kind_id: carte ou None}, avertissements)`. `None` : analyse
    inutilisable, donc kind à recalculer par précaution (cf. garantie 1)."""
    cartes, avertissements = {}, []
    for kind_id in kind_ids:
        try:
            carte_du_kind = carte(kind_id)
        except Exception as exc:  # noqa: BLE001 — cf. garantie 1 de l'en-tête
            logger.warning("dépendances inverses : analyse du kind %s impossible (%s), "
                           "kind recalculé par précaution", kind_id, exc)
            cartes[kind_id] = None
            avertissements.append(
                f"kind_id={kind_id} : dépendances illisibles ({exc}), recalculé en entier")
            continue
        if not carte_du_kind["sorties"]:
            # Un kind sans aucune sortie connue : soit il n'en a pas (rien à
            # recalculer, le retenir ne coûte qu'un tour de boucle), soit sa
            # lecture a rendu des tables vides sans lever. On ne distingue pas,
            # et on ne parie pas.
            logger.warning("dépendances inverses : le kind %s ne déclare aucune sortie, "
                           "kind recalculé par précaution", kind_id)
            cartes[kind_id] = None
            avertissements.append(
                f"kind_id={kind_id} : aucune sortie connue, recalculé en entier")
            continue
        cartes[kind_id] = carte_du_kind
    return cartes, avertissements


def kinds_touches(kind_ids, colonnes) -> tuple[list, list]:
    """Les kinds à recalculer quand `colonnes` ont changé, et les réserves.

    `kind_ids` : les kinds candidats — en pratique ceux du groupe, déjà
    restreints par `usergroup.calculation`. `colonnes` : des noms de colonnes
    de `{groupe}inputs`, c'est-à-dire des `simplify(nom d'input)` — la forme que
    les portes de saisie manipulent déjà.

    Rend `(kinds triés, avertissements)`. Une liste vide veut dire « aucune
    méthode ne lit ces colonnes » : il n'y a rien à recalculer, et ce n'est pas
    une erreur.
    """
    colonnes = {c for c in (colonnes or ()) if c}
    kind_ids = list(kind_ids)
    cartes, avertissements = _cartes(kind_ids)

    retenus = set()
    for kind_id in kind_ids:
        carte_du_kind = cartes[kind_id]
        if carte_du_kind is None:
            retenus.add(kind_id)
        elif any(colonne in carte_du_kind["sorties_par_input"] for colonne in colonnes):
            retenus.add(kind_id)

    # Garantie 2 : point fixe sur les colonnes de sortie partagées. Retenir un
    # kind peut en tirer un autre, qui peut en tirer un troisième.
    while True:
        partagees = set()
        for kind_id in retenus:
            if cartes[kind_id]:
                partagees |= cartes[kind_id]["sorties"]
        nouveaux = [
            kind_id for kind_id in kind_ids
            if kind_id not in retenus and cartes[kind_id]
            and cartes[kind_id]["sorties"] & partagees
        ]
        if not nouveaux:
            break
        for kind_id in nouveaux:
            logger.info("dépendances inverses : kind %s ajouté au recalcul — il écrit une "
                        "colonne de sortie partagée avec un kind déjà retenu", kind_id)
        avertissements.extend(
            f"kind_id={kind_id} : ajouté pour une colonne de sortie partagée"
            for kind_id in nouveaux)
        retenus.update(nouveaux)

    return sorted(retenus), avertissements


def colonnes_de_sortie_partagees(kind_ids) -> dict:
    """`{(cible, colonne): [kind_id, ...]}` pour les sorties écrites par plus
    d'un kind.

    L'inventaire que to_do_recalcul.md §10.5 laissait à produire. Vide est le
    résultat attendu — le compilateur SQL ne génère plus une colonne que pour
    le kind qui porte la formule —, et c'est précisément pour cela qu'il faut
    pouvoir le vérifier plutôt que de le supposer. À figer dans un test de
    non-régression une fois lu sur une vraie base.
    """
    ecrivains = {}
    for kind_id in kind_ids:
        for sortie in carte(kind_id)["sorties"]:
            ecrivains.setdefault(sortie, []).append(kind_id)
    return {sortie: sorted(kinds) for sortie, kinds in ecrivains.items() if len(kinds) > 1}
