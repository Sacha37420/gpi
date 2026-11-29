"""L'arbre d'une formule, résolu et décoré, pour l'écran.

Lecture seule : aucune écriture en base, aucune évaluation.

**Ce qui a changé, et pourquoi.** La première version dépliait tout : chaque
référence rouvrait la cellule visée, chaque plage listait ses cellules une par
une, à chaque branche. Sur l'indicateur `Conseil adaptation` — 66 colonnes
concaténées par `&` imbriqués à gauche, chacune ouvrant un `RECHERCHEV` sur une
plage de 170 cellules — cela produisait un arbre de 65 niveaux, tronqué dès la
première fiche, et de l'ordre de onze mille nœuds de plage dans une seule
réponse. Quatre mesures lèvent cela, et elles tiennent toutes au même principe :
**ne dire chaque chose qu'une fois.**

1. `defs` — une cellule nommée est développée une fois. Les occurrences
   suivantes sont des `repeat_ref`, qui ne répètent pas le contenu. La
   profondeur de récursion devient celle du graphe de références, plus celle
   des expressions empilées.
2. `concat_list` — une chaîne de `&` est aplatie **avant** le test de
   profondeur. 65 niveaux deviennent une liste de 66 éléments.
3. `catalogs` — une plage ne porte plus son contenu, mais le nom d'un
   catalogue servi une seule fois à la racine, **sur toutes ses colonnes** et
   pas seulement celles de la plage : c'est ce qui ressuscite les vingt
   rubriques métier que plus aucune formule ne citait.
4. `consolidation` — la cellule de validation qui s'interpose entre une saisie
   et le calcul cesse d'être une `data` opaque (cf. `consolidation.py`).

**Ce que l'arbre ne fait toujours pas** : il n'évalue rien et ne connaît aucune
valeur de bâtiment. Les valeurs viennent de `POST /v1/calculationformulavalues`,
qui est par bâtiment là où l'arbre est par kind. Les deux se joignent sur le
champ `column`, ajouté ici — c'est la clé de jointure vers les erreurs, la
provenance et le masquage, et la raison pour laquelle il est calculé **ici**
avec le `simplify()` du backend : une seconde implémentation de la réduction de
nom côté frontend serait une seconde source de collisions silencieuses.
"""

from ..Database.BDD import database
from ..Utils.Text import simplify
from . import consolidation as conso
from . import excel_ref
from . import sheet_catalog
from .function_registry import est_operateur, evaluable, moteur

#: Profondeur maximale d'**expression**. Depuis la mémoïsation, elle ne compte
#: plus les références traversées : une formule de 60 niveaux d'opérateurs
#: empilés dans une seule cellule reste pathologique, une chaîne de 60 cellules
#: qui s'appellent ne l'est pas.
MAX_DEPTH = 60

#: Garde sur le graphe de références, distinct de la profondeur d'expression.
MAX_REF_DEPTH = 200

#: Plafond d'un catalogue servi à la racine. `data_adapt` fait 85 lignes sur
#: 22 colonnes, soit 1 870 cellules : largement sous le seuil, et c'est la plus
#: grosse table des treize méthodes. La lecture elle-même vit dans
#: `sheet_catalog`, partagée avec l'inventaire des conseils.
MAX_CATALOG_CELLS = sheet_catalog.MAX_CELLS


#: La lecture d'un AST stocké, en un seul exemplaire (cf. `excel_ref`).
_parse_calc = excel_ref.parse_ast

# Noms privés que ce module portait avant que les primitives d'adresse ne
# partent dans `excel_ref`. Quatre modules les importent d'ici —
# `sql_compiler/kind_compiler.py`, `sql_compiler/dependency_graph.py`,
# `sql_compiler/expression_compiler.py`, `error_dependencies.py` — et une
# importation manquante ici arrête le chargement de `pyabcd/api/__init__.py`,
# donc tout le serveur. Ces alias restent jusqu'à ce que ces modules citent
# `excel_ref` directement ; les retirer sans les corriger casse l'import.
_RANGE_RE = excel_ref.RANGE_RE
_CELL_RE = excel_ref.CELL_RE
_col_to_num = excel_ref.col_to_num
_num_to_col = excel_ref.num_to_col


def _colonne(nom) -> str | None:
    """Le nom de colonne SQL d'une grandeur, par le `simplify()` du backend."""
    if not nom or not isinstance(nom, str):
        return None
    return simplify(nom)


def resolve_data_name(kind_id: int, excel_simple_name: str) -> str | None:
    """Le nom lisible d'une variable intermédiaire, lu dans `metadatas`.

    L'en-tête est la cellule juste au-dessus. Rend `None` quand la ligne
    d'en-tête est absente (donnée en ligne 1, ou cellule d'en-tête vide dans le
    classeur source) : le frontend affiche alors l'adresse, jamais un libellé
    inventé.
    """
    sheet, col_num, row_num = excel_ref.decomposer(excel_simple_name)
    if not sheet or row_num <= 1:
        return None
    rows = database("metadatas").get_rows_where([
        ["kind_id", "=", kind_id],
        ["sheet", "=", sheet],
        ["col", "=", col_num],
        ["row", "=", row_num - 1],
    ])
    return rows[0]["value"] if rows else None


def _nom_de_data(ctx, excel_simple_name: str) -> str | None:
    """Comme `resolve_data_name`, mais sans une requête par nœud.

    Le lecteur de feuille garde en mémoire les métadonnées d'une feuille
    entière. Sur un arbre qui traverse quelques centaines de cellules
    intermédiaires, la différence est une requête par feuille au lieu d'une
    par nœud.
    """
    sheet, col_num, row_num = excel_ref.decomposer(excel_simple_name)
    if not sheet or row_num <= 1:
        return None
    return ctx.lecteur.cellule(sheet, col_num, row_num - 1)[0]


def load_tables(kind_id: int) -> dict:
    """Les trois tables de méthode d'un kind, indexées par `excel_simple_name`.

    Publique : l'inventaire des conseils et la résolution de valeurs en ont
    besoin, et une seconde indexation donnerait un second ordre de résolution.
    """
    def _index(table_name):
        rows = database(table_name).get_rows_from_attr("kind_id", kind_id)
        return {r["excel_simple_name"]: r for r in rows if r.get("excel_simple_name")}
    return {
        "inputs": _index("inputs"),
        "datas": _index("datas"),
        "indicators": _index("indicators"),
    }


#: Ancien nom, gardé pour les appelants existants.
_load_tables = load_tables


class _Contexte:
    """L'état d'une construction : les tables, ce qui est déjà dit, les compteurs."""

    def __init__(self, kind_id: int, tables: dict):
        self.kind_id = kind_id
        self.tables = tables
        self.defs = {}
        self.en_cours = set()
        self.catalogs = {}
        self.plages_par_feuille = {}
        self.node_count = 0
        self.depth_reached = False
        self.depth_at = []
        self.cycles = []
        self.consolidations = conso.indexer(kind_id, tables)
        self.inputs_par_adresse = conso.indexer_inputs_par_adresse(tables["inputs"])
        self.lecteur = sheet_catalog.LecteurDeFeuille(kind_id, tables)

    def compter(self):
        self.node_count += 1

    def tronquee(self, ou: str | None):
        self.depth_reached = True
        if ou and ou not in self.depth_at:
            self.depth_at.append(ou)


# --- Nœuds nommés : une seule définition, des références ensuite -----------

def _type_de_reference(ref: str, ctx: _Contexte) -> str | None:
    """Ordre de résolution identique à `ExcelReader.get_unknown`."""
    if ref in ctx.tables["indicators"]:
        return "indicator"
    if ref in ctx.tables["datas"]:
        if conso.apparier(ref, ctx.inputs_par_adresse) is not None:
            return "consolidation"
        return "data"
    if ref in ctx.tables["inputs"]:
        return "input"
    return None


def _noeud_input(ref: str, ctx: _Contexte) -> dict:
    row = ctx.tables["inputs"][ref]
    ctx.compter()
    feuille, col, ligne = excel_ref.decomposer(ref)
    return {
        "node_type": "input",
        "excel_simple_name": ref,
        "name": row.get("name"),
        "column": _colonne(row.get("name")),
        "sheet": feuille,
        "row": ligne,
        "col": col,
        # L'unité n'est pas une donnée du modèle : elle vit dans le nom ou dans
        # le texte d'aide, et c'est l'aide qu'on sert plutôt que de la deviner.
        "help": row.get("help"),
        "type": row.get("type"),
        "possible_values": row.get("possible_values"),
    }


def _construire_def(ref: str, type_ref: str, ctx: _Contexte, ref_depth: int) -> dict:
    """Le contenu d'une cellule nommée, développé une seule fois."""
    if type_ref == "indicator":
        row = ctx.tables["indicators"][ref]
        noeud = {
            "node_type": "indicator",
            "excel_simple_name": ref,
            "name": row.get("name"),
            "column": _colonne(row.get("name")),
        }
        calc = row.get("calculation")
    elif type_ref == "consolidation":
        input_row = conso.apparier(ref, ctx.inputs_par_adresse) or {}
        analyse = ctx.consolidations["par_input"].get(input_row.get("excel_simple_name"))
        calc = ctx.tables["datas"][ref].get("calculation")
        return _noeud_consolidation(ref, analyse, calc, ctx, ref_depth)
    else:
        row = ctx.tables["datas"][ref]
        feuille, col, ligne = excel_ref.decomposer(ref)
        noeud = {
            "node_type": "data",
            "excel_simple_name": ref,
            "name": _nom_de_data(ctx, ref),
            "column": None,
            "sheet": feuille,
            "row": ligne,
            "col": col,
        }
        calc = row.get("calculation")

    noeud["formula"] = _build_node(_parse_calc(calc), ctx, depth=0, ref_depth=ref_depth + 1)
    return noeud


def _noeud_consolidation(ref: str, analyse, calc, ctx: _Contexte, ref_depth: int) -> dict:
    """La cellule qui s'interpose entre une saisie et le calcul.

    Quand l'aplatissement a réussi, `cas` porte la liste ordonnée des cas et
    `formula` est absente : deux représentations de la même règle finiraient
    par diverger, et `cas` dit tout ce que l'arbre disait, mieux. Quand il a
    échoué, `cas` vaut `None`, `formula` porte l'arbre brut et `n_regles` dit
    combien de règles l'écran doit annoncer comme non reconnues — on ne
    travestit pas une formule qu'on n'a pas comprise.
    """
    feuille, col, ligne = excel_ref.decomposer(ref)
    noeud = {
        "node_type": "consolidation",
        "excel_simple_name": ref,
        "sheet": feuille,
        "row": ligne,
        "col": col,
        "input_ref": None,
        "input_name": None,
        "column": None,
        "cas": None,
        "n_regles": conso.compter_regles(calc),
        "repli": None,
        "reecritures": [],
    }
    if analyse:
        noeud["input_ref"] = analyse["input_ref"]
        noeud["input_name"] = analyse["input_name"]
        noeud["column"] = _colonne(analyse["input_name"])
        noeud["repli"] = analyse["repli"]
        noeud["reecritures"] = analyse["reecritures"]
        if analyse["cas"] is not None:
            noeud["cas"] = [
                {
                    "condition": (_build_node(c["condition"], ctx, 0, ref_depth + 1)
                                  if c["condition"] is not None else None),
                    "valeur_comparee": c["valeur_comparee"],
                    "operateur": c["operateur"],
                    "donne": _build_node(c["donne"], ctx, 0, ref_depth + 1),
                    "genre": c["genre"],
                }
                for c in analyse["cas"]
            ]
    if noeud["cas"] is None:
        noeud["formula"] = _build_node(_parse_calc(calc), ctx,
                                       depth=0, ref_depth=ref_depth + 1)
    return noeud


def _build_ref_node(ref: str, ctx: _Contexte, ref_depth: int) -> dict:
    """Une référence : nœud plein à la première rencontre, renvoi ensuite."""
    type_ref = _type_de_reference(ref, ctx)

    if type_ref == "input":
        return _noeud_input(ref, ctx)

    if type_ref is None:
        # Cellule référencée mais jamais résolue à l'import. Ne devrait pas
        # arriver (`ExcelReader.extand_all` le garantit) ; repli défensif, et
        # dit comme tel plutôt que déguisé en donnée.
        ctx.compter()
        feuille, col, ligne = excel_ref.decomposer(ref)
        return {
            "node_type": "unresolved_ref",
            "excel_simple_name": ref,
            "sheet": feuille,
            "row": ligne,
            "col": col,
        }

    ctx.compter()
    renvoi = {
        "node_type": "ref",
        "ref_type": type_ref,
        "excel_simple_name": ref,
        "name": None,
        "column": None,
    }

    if ref in ctx.en_cours:
        # Boucle : la cellule s'appelle elle-même, directement ou non. À ne pas
        # confondre avec une répétition, qui est légitime.
        if ref not in ctx.cycles:
            ctx.cycles.append(ref)
        renvoi["node_type"] = "cycle_ref"
        return renvoi

    if ref in ctx.defs:
        deja = ctx.defs[ref]
        renvoi["node_type"] = "repeat_ref"
        renvoi["name"] = deja.get("name") or deja.get("input_name")
        renvoi["column"] = deja.get("column")
        return renvoi

    if ref_depth > MAX_REF_DEPTH:
        ctx.tronquee(ref)
        renvoi["node_type"] = "truncated"
        return renvoi

    ctx.en_cours.add(ref)
    try:
        # Réservé avant construction : une cellule qui se référence deux fois
        # dans sa propre formule ne doit pas se construire deux fois.
        ctx.defs[ref] = {"node_type": type_ref, "excel_simple_name": ref}
        ctx.defs[ref] = _construire_def(ref, type_ref, ctx, ref_depth)
    finally:
        ctx.en_cours.discard(ref)

    deja = ctx.defs[ref]
    renvoi["name"] = deja.get("name") or deja.get("input_name")
    renvoi["column"] = deja.get("column")
    return renvoi


# --- Plages et catalogues --------------------------------------------------

def _build_range_node(ref: str, ctx: _Contexte) -> dict:
    """Une plage n'affiche jamais son contenu : elle nomme un catalogue.

    *Le contenu se consulte dans le catalogue, servi une fois à la racine.*
    C'est ce qui fait passer `data_adapt!U2:V86`, répété sur 66 branches, de
    onze mille nœuds à une occurrence.
    """
    ctx.compter()
    feuille, cmin, lmin, cmax, lmax = excel_ref.decomposer_plage(ref)
    if not feuille:
        return {"node_type": "constant", "value": ref}

    suivi = ctx.plages_par_feuille.setdefault(
        feuille, {"row_min": lmin, "row_max": lmax, "refs": []})
    suivi["row_min"] = min(suivi["row_min"], lmin)
    suivi["row_max"] = max(suivi["row_max"], lmax)
    if ref not in suivi["refs"]:
        suivi["refs"].append(ref)

    return {
        "node_type": "range",
        "excel_simple_name": ref,
        "catalog": feuille,
        "n_rows": lmax - lmin + 1,
        "n_cols": cmax - cmin + 1,
        "col_min": cmin,
        "col_max": cmax,
        "row_min": lmin,
        "row_max": lmax,
    }


def _construire_catalogues(ctx: _Contexte):
    """Un catalogue par feuille citée en plage, sur **toutes** ses colonnes.

    Servir les 22 colonnes d'une table de fiches plutôt que les deux que la
    plage cite ne coûte rien — les cellules sont déjà en base — et c'est la
    condition pour qu'un écran puisse grouper par rubrique. Les vingt
    rubriques métier existaient ; aucune formule ne les citait, donc aucun
    chemin de lecture ne les joignait au reste.
    """
    for feuille, suivi in ctx.plages_par_feuille.items():
        catalogue = sheet_catalog.lire(
            ctx.lecteur, feuille,
            row_min=suivi["row_min"], row_max=suivi["row_max"],
            max_cells=MAX_CATALOG_CELLS,
        )
        catalogue["refs"] = suivi["refs"]
        ctx.catalogs[feuille] = catalogue


# --- Expressions -----------------------------------------------------------

_NOMS_CONCAT = {"&", "CONCAT"}


def _aplatir_concat(value, ctx: _Contexte, depth: int, ref_depth: int) -> list:
    """Les éléments d'une chaîne de `&`, dans l'ordre de lecture.

    Fait **avant** le test de profondeur : c'est tout l'intérêt. Une
    concaténation de 66 colonnes est écrite par Excel en `&` imbriqués à
    gauche, soit 65 niveaux ; aplatie, c'est une liste de 66 éléments et plus
    rien ne la tronque.
    """
    items = []
    pile = [value]
    while pile:
        courant = pile.pop()
        if (isinstance(courant, dict) and "function" in courant
                and str(courant["function"]).upper() in _NOMS_CONCAT):
            args = courant.get("arguments") or []
            for arg in reversed(args):
                pile.append(arg)
            continue
        items.append(courant)
    return [_build_node(item, ctx, depth + 1, ref_depth) for item in items]


def _build_node(value, ctx: _Contexte, depth: int, ref_depth: int) -> dict:
    if depth > MAX_DEPTH:
        ctx.tronquee(None)
        ctx.compter()
        return {"node_type": "truncated"}

    if isinstance(value, dict) and "function" in value:
        nom = value["function"]
        if str(nom).upper() in _NOMS_CONCAT:
            items = _aplatir_concat(value, ctx, depth, ref_depth)
            ctx.compter()
            return {"node_type": "concat_list", "items": items}
        ctx.compter()
        return {
            "node_type": "function",
            "function_name": nom,
            "operateur": est_operateur(nom),
            "evaluable": evaluable(nom),
            "moteur": moteur(nom),
            "arguments": [
                _build_node(arg, ctx, depth + 1, ref_depth)
                for arg in value.get("arguments", [])
            ],
        }

    if isinstance(value, str):
        if excel_ref.est_plage(value):
            return _build_range_node(value, ctx)
        if excel_ref.est_cellule(value):
            return _build_ref_node(value, ctx, ref_depth)
        ctx.compter()
        return {"node_type": "constant", "value": value}

    # Littéral non-string résiduel (nombre, booléen, None) : les valeurs sont
    # stockées en chaînes dans l'AST, gardé en repli défensif.
    ctx.compter()
    return {"node_type": "constant", "value": value}


# --- Entrée publique -------------------------------------------------------

def build_formula_tree(kind_id: int, excel_simple_name: str, calculation) -> dict:
    """Le document d'arbre complet d'une formule.

    Rend, et c'est un **changement de contrat** par rapport à la version qui
    rendait le nœud racine seul :

        {
          'root':          nœud racine,
          'defs':          {excel_simple_name: nœud développé une seule fois},
          'catalogs':      {feuille: catalogue, toutes colonnes},
          'depth_limited': {'reached': bool, 'at': [excel_simple_name]},
          'node_count':    int,
          'cycles':        [excel_simple_name],
        }

    `node_count` et `depth_limited` ne sont pas décoratifs : la linéarisation
    en table de dérivation parcourt les mêmes nœuds que l'arbre, et la
    troncature frappe **ici**, côté serveur. Ce qui disparaît en mode table est
    le coût du DOM, pas celui de l'arbre — un écran qui se présenterait comme
    complet sur un arbre tronqué mentirait.
    """
    tables = load_tables(kind_id)
    ctx = _Contexte(kind_id, tables)
    # La racine est déjà « en cours » : une formule qui se référence elle-même
    # doit rendre `cycle_ref`, pas boucler.
    ctx.en_cours.add(excel_simple_name)
    root = _build_node(_parse_calc(calculation), ctx, depth=0, ref_depth=0)
    ctx.en_cours.discard(excel_simple_name)
    _construire_catalogues(ctx)

    return {
        "root": root,
        "defs": ctx.defs,
        "catalogs": ctx.catalogs,
        "depth_limited": {"reached": ctx.depth_reached, "at": ctx.depth_at},
        "node_count": ctx.node_count,
        "cycles": ctx.cycles,
    }
