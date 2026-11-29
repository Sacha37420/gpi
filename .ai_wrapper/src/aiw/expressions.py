"""Grammaire fermee, evaluee sans jamais appeler `eval`.

Une expression est ecrite par le modele, pas par l'utilisateur. La confier a
`eval()`, `exec()` ou `DataFrame.eval()` reviendrait a ouvrir l'execution de code
arbitraire au coeur d'une passerelle dont tout le reste consiste precisement a la
refuser -- `__import__("os").system(...)` tient dans une chaine de quarante
caracteres.

Ce module procede donc en deux temps, et jamais dans l'autre ordre :

1. **Verification.** `ast.parse(expr, mode="eval")` produit un arbre, puis chaque
   noeud est confronte a une liste blanche. Une expression refusee l'est *avant*
   toute evaluation : rien de ce qu'elle contient n'a ete execute.
2. **Evaluation.** Un parcours recursif traite explicitement chaque type de noeud
   autorise. Il n'existe aucun chemin vers du code qui ne soit pas ecrit ici.

Les comparaisons (`< <= > >= == !=`) sont acceptees en plus de ce que liste la
specification : `where(cond, a, b)` y figure, et sans comparaison elle n'aurait
aucune condition a tester. Les comparaisons chainees (`a < b < c`) restent
refusees -- Python les traduit par un `and` qui ne s'applique pas element par
element sur une colonne, et le resultat serait faux sans prevenir.

**Ecrit ici une fois pour les deux modules de calcul.** L'analyse de donnees s'en
sert pour ses colonnes derivees, la cartographie pour ses filtres et ses champs
calcules. Deux copies d'une liste blanche auraient fini par diverger, et une
divergence sur une liste blanche ne se voit pas : elle se lit dans ce qui a
reussi a passer. Chaque module apporte son `Dialect` -- son erreur metier et le
mot par lequel il nomme une expression --, la grammaire, elle, est la meme.
"""

from __future__ import annotations

import ast
import operator
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from .errors import AiwError

#: Fonctions autorisees dans une expression. Definies ici en noms seuls : le
#: message d'erreur doit pouvoir les citer meme quand numpy n'est pas installe.
ALLOWED_FUNCTIONS: tuple[str, ...] = (
    "abs",
    "atan",
    "ceil",
    "clip",
    "cos",
    "cosh",
    "exp",
    "floor",
    "log",
    "log10",
    "max",
    "min",
    "round",
    "sin",
    "sinh",
    "sqrt",
    "tan",
    "tanh",
    "where",
)


@dataclass(frozen=True)
class Dialect:
    """Ce qu'un module apporte a la grammaire commune : son erreur, son vocabulaire.

    `label` est le mot que le module emploie pour une expression -- « derive »
    pour l'analyse, « de filtre » pour la cartographie. Il se lit dans le message
    de refus, et c'est ce qui evite qu'un agent cherche du cote du mauvais outil.
    """

    error: type[AiwError]
    label: str
    hint: str = ""


#: type de noeud -> (symbole affiche, operateur Python)
_BINARY_OPS: dict[type[ast.AST], tuple[str, Callable[[Any, Any], Any]]] = {
    ast.Add: ("+", operator.add),
    ast.Sub: ("-", operator.sub),
    ast.Mult: ("*", operator.mul),
    ast.Div: ("/", operator.truediv),
    ast.Pow: ("**", operator.pow),
    ast.Mod: ("%", operator.mod),
}

_UNARY_OPS: dict[type[ast.AST], tuple[str, Callable[[Any], Any]]] = {
    ast.UAdd: ("+", operator.pos),
    ast.USub: ("-", operator.neg),
}

_COMPARE_OPS: dict[type[ast.AST], tuple[str, Callable[[Any, Any], Any]]] = {
    ast.Eq: ("==", operator.eq),
    ast.NotEq: ("!=", operator.ne),
    ast.Lt: ("<", operator.lt),
    ast.LtE: ("<=", operator.le),
    ast.Gt: (">", operator.gt),
    ast.GtE: (">=", operator.ge),
}

#: Constructions dont le refus merite un message dedie : ce sont celles qu'un
#: modele essaie quand il cherche a sortir de la grammaire.
_REFUS_EXPLICITES: dict[type[ast.AST], str] = {
    ast.Attribute: (
        "les attributs sont refuses (`df.to_csv`, `x.values`) : une expression "
        "derive ne manipule que des colonnes et des nombres"
    ),
    ast.Subscript: "l'indexation (`x[0]`, `df['col']`) est refusee ; nomme la colonne directement",
    ast.Lambda: "les lambdas sont refusees",
    ast.ListComp: "les comprehensions sont refusees",
    ast.SetComp: "les comprehensions sont refusees",
    ast.DictComp: "les comprehensions sont refusees",
    ast.GeneratorExp: "les generateurs sont refuses",
    ast.IfExp: "l'expression conditionnelle `a if c else b` est refusee ; utilise `where(c, a, b)`",
    ast.BoolOp: (
        "`and` et `or` sont refuses : ils ne s'appliquent pas colonne par colonne "
        "et donneraient un resultat faux sans prevenir"
    ),
    ast.JoinedStr: "les chaines formatees sont refusees",
    ast.Starred: "le depaquetage `*` est refuse",
    ast.NamedExpr: "l'affectation `:=` est refusee",
    ast.Await: "`await` est refuse",
}


def _refuser(dialect: Dialect, raison: str, expr: str) -> AiwError:
    """Toutes les erreurs de ce module passent par la : meme forme, meme conseil."""
    return dialect.error(
        f"Expression {dialect.label} refusee : {raison}.\n  expression : {expr}",
        hint=(
            dialect.hint
            or f"Une expression {dialect.label} n'accepte que des noms de colonnes, des "
            "nombres, les operateurs + - * / ** % , les comparaisons, et les fonctions : "
            f"{', '.join(ALLOWED_FUNCTIONS)}."
        ),
    )


def validate_expression(
    expr: str, columns: Sequence[str], *, dialect: Dialect
) -> ast.Expression:
    """Analyse `expr` et refuse tout ce qui sort de la grammaire.

    Renvoie l'arbre verifie. Aucune valeur n'est calculee ici : c'est ce qui
    permet d'affirmer qu'une expression refusee n'a jamais rien execute.
    """
    if not isinstance(expr, str) or not expr.strip():
        raise _refuser(dialect, "expression vide", str(expr))

    try:
        arbre = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise _refuser(dialect, f"syntaxe invalide ({exc.msg})", expr) from None

    _valider_noeud(arbre.body, expr, set(columns), dialect)
    return arbre


def _valider_noeud(
    noeud: ast.AST, expr: str, colonnes: set[str], dialect: Dialect
) -> None:
    """Verifie un noeud puis descend dans ceux que la grammaire autorise.

    La descente est explicite, et non un `ast.walk` : le nom de fonction d'un
    appel est lui aussi un `ast.Name`, et un parcours plat le confondrait avec
    une reference de colonne. Ne visiter que ce qu'on autorise rend la cloture
    de la grammaire structurelle -- il n'existe pas de branche de l'arbre que
    personne ne regarde.
    """
    for interdit, raison in _REFUS_EXPLICITES.items():
        if isinstance(noeud, interdit):
            raise _refuser(dialect, raison, expr)

    if isinstance(noeud, ast.Constant):
        # `isinstance(True, int)` est vrai : les booleens doivent etre ecartes
        # explicitement, sinon `True + 1` passerait pour de l'arithmetique.
        if isinstance(noeud.value, bool) or not isinstance(noeud.value, int | float):
            raise _refuser(
                dialect,
                f"seuls les nombres sont acceptes comme litteraux, pas {noeud.value!r}",
                expr,
            )
        return

    if isinstance(noeud, ast.Name):
        if noeud.id.startswith("_"):
            raise _refuser(dialect, f"le nom '{noeud.id}' commence par '_'", expr)
        if noeud.id not in colonnes:
            disponibles = ", ".join(sorted(colonnes)) or "(aucune)"
            raise _refuser(
                dialect,
                f"colonne '{noeud.id}' inconnue. Colonnes disponibles : {disponibles}",
                expr,
            )
        return

    if isinstance(noeud, ast.BinOp):
        if type(noeud.op) not in _BINARY_OPS:
            raise _refuser(
                dialect, f"operateur '{type(noeud.op).__name__}' non autorise", expr
            )
        _valider_noeud(noeud.left, expr, colonnes, dialect)
        _valider_noeud(noeud.right, expr, colonnes, dialect)
        return

    if isinstance(noeud, ast.UnaryOp):
        if type(noeud.op) not in _UNARY_OPS:
            raise _refuser(
                dialect, f"operateur unaire '{type(noeud.op).__name__}' non autorise", expr
            )
        _valider_noeud(noeud.operand, expr, colonnes, dialect)
        return

    if isinstance(noeud, ast.Compare):
        if len(noeud.ops) != 1:
            raise _refuser(
                dialect,
                "les comparaisons chainees (`a < b < c`) sont refusees : Python les traduit "
                "par un `and` qui ne s'applique pas colonne par colonne",
                expr,
            )
        if type(noeud.ops[0]) not in _COMPARE_OPS:
            raise _refuser(
                dialect, f"comparaison '{type(noeud.ops[0]).__name__}' non autorisee", expr
            )
        _valider_noeud(noeud.left, expr, colonnes, dialect)
        _valider_noeud(noeud.comparators[0], expr, colonnes, dialect)
        return

    if isinstance(noeud, ast.Call):
        if not isinstance(noeud.func, ast.Name):
            raise _refuser(dialect, "seuls les appels de fonctions nommees sont autorises", expr)
        if noeud.func.id not in ALLOWED_FUNCTIONS:
            raise _refuser(
                dialect,
                f"fonction '{noeud.func.id}' non autorisee. Autorisees : "
                f"{', '.join(ALLOWED_FUNCTIONS)}",
                expr,
            )
        if noeud.keywords:
            raise _refuser(
                dialect, f"les arguments nommes sont refuses dans '{noeud.func.id}(...)'", expr
            )
        if not noeud.args:
            raise _refuser(dialect, f"'{noeud.func.id}(...)' appelee sans argument", expr)
        # `noeud.func` n'est volontairement pas visite : c'est un nom de
        # fonction deja verifie, pas une colonne.
        for argument in noeud.args:
            _valider_noeud(argument, expr, colonnes, dialect)
        return

    raise _refuser(dialect, f"construction '{type(noeud).__name__}' non autorisee", expr)


def _elementwise(
    pairwise: Callable[[Any, Any], Any], reducer: Callable[[Any], Any]
) -> Callable[..., Any]:
    """`min(a, b)` compare deux colonnes ; `min(a)` reduit une colonne a un nombre.

    Les deux lectures sont legitimes et un modele ecrit l'une comme l'autre :
    le nombre d'arguments tranche, comme en Python.
    """

    def appliquer(*args: Any) -> Any:
        if len(args) == 1:
            return reducer(args[0])
        resultat = args[0]
        for autre in args[1:]:
            resultat = pairwise(resultat, autre)
        return resultat

    return appliquer


def _functions() -> dict[str, Callable[..., Any]]:
    """Table des fonctions autorisees, batie sur numpy.

    Import differe : ce module est atteint par des controleurs qui doivent
    pouvoir exister sans numpy installe.
    """
    import numpy as np

    return {
        "abs": np.abs,
        "atan": np.arctan,
        "ceil": np.ceil,
        "clip": np.clip,
        "cos": np.cos,
        "cosh": np.cosh,
        "exp": np.exp,
        "floor": np.floor,
        "log": np.log,
        "log10": np.log10,
        "max": _elementwise(np.maximum, np.max),
        "min": _elementwise(np.minimum, np.min),
        "round": np.round,
        "sin": np.sin,
        "sinh": np.sinh,
        "sqrt": np.sqrt,
        "tan": np.tan,
        "tanh": np.tanh,
        "where": np.where,
    }


def evaluate_expression(
    expr: str, frame: Any, *, dialect: Dialect, columns: Sequence[str] | None = None
) -> Any:
    """Verifie puis evalue `expr` sur les colonnes de `frame`.

    L'ordre compte : `validate_expression` d'abord, toujours.

    `columns` restreint ce que l'expression a le droit de nommer. La
    cartographie s'en sert pour tenir la colonne de geometrie hors de portee :
    additionner des polygones n'a aucun sens, et le refus doit venir de la
    grammaire plutot que d'une erreur de pandas trois etages plus bas.
    """
    noms = list(frame.columns) if columns is None else list(columns)
    arbre = validate_expression(expr, noms, dialect=dialect)
    return _evaluer(arbre.body, expr, frame, _functions(), dialect)


def _evaluer(
    noeud: ast.AST,
    expr: str,
    frame: Any,
    fonctions: dict[str, Callable[..., Any]],
    dialect: Dialect,
) -> Any:
    if isinstance(noeud, ast.Constant):
        return noeud.value

    if isinstance(noeud, ast.Name):
        return frame[noeud.id]

    if isinstance(noeud, ast.BinOp):
        _, applique = _BINARY_OPS[type(noeud.op)]
        return applique(
            _evaluer(noeud.left, expr, frame, fonctions, dialect),
            _evaluer(noeud.right, expr, frame, fonctions, dialect),
        )

    if isinstance(noeud, ast.UnaryOp):
        _, applique_un = _UNARY_OPS[type(noeud.op)]
        return applique_un(_evaluer(noeud.operand, expr, frame, fonctions, dialect))

    if isinstance(noeud, ast.Compare):
        _, compare = _COMPARE_OPS[type(noeud.ops[0])]
        return compare(
            _evaluer(noeud.left, expr, frame, fonctions, dialect),
            _evaluer(noeud.comparators[0], expr, frame, fonctions, dialect),
        )

    if isinstance(noeud, ast.Call) and isinstance(noeud.func, ast.Name):
        # Le `isinstance` sur `func` est deja garanti par la verification. Le
        # reecrire ici plutot que de l'affirmer par `assert` evite qu'un
        # interpreteur lance avec -O ne laisse passer un appel non nomme.
        arguments = [_evaluer(a, expr, frame, fonctions, dialect) for a in noeud.args]
        try:
            return fonctions[noeud.func.id](*arguments)
        except (TypeError, ValueError) as exc:
            raise _refuser(
                dialect, f"'{noeud.func.id}(...)' a refuse ses arguments ({exc})", expr
            ) from None

    # Inatteignable : `validate_expression` a deja refuse tout le reste. Le
    # garde-fou reste, parce qu'un ajout distrait a la liste blanche ne doit pas
    # se traduire par un comportement silencieux.
    raise _refuser(dialect, f"construction '{type(noeud).__name__}' non evaluable", expr)


__all__ = [
    "ALLOWED_FUNCTIONS",
    "Dialect",
    "evaluate_expression",
    "validate_expression",
]
