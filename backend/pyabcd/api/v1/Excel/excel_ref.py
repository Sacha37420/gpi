"""Décomposition d'une référence de cellule Excel — un seul exemplaire.

Trois copies de cette logique existaient : `calculation_add._parse_excel_ref`,
`formula_tree_builder._parse_excel_ref` et les regex de plage du même fichier.
Tout ce qui lit une adresse passe désormais par ici.

Les références stockées en base sont **toujours qualifiées par une feuille** :
`ExcelSimplifier` préfixe les références locales avant l'écriture.
"""

import json
import re

RANGE_RE = re.compile(r'^(.*)!([A-Z]+)(\d+):([A-Z]+)(\d+)$')
CELL_RE = re.compile(r'^(.*)!([A-Z]+)(\d+)$')


def parse_ast(calculation):
    """L'AST d'une colonne `calculation`, qu'elle arrive en texte ou en objet.

    Les tables stockent du JSON ; un `ExcelReader` qui vient de lire un
    classeur porte déjà l'objet. Quatre modules faisaient cette conversion,
    chacun avec sa copie — et un littéral invalide en JSON (une chaîne nue) est
    rendu tel quel, ce qui est le comportement voulu et facile à perdre en
    réécrivant la fonction une cinquième fois.
    """
    if isinstance(calculation, str):
        try:
            return json.loads(calculation)
        except (TypeError, ValueError):
            return calculation
    return calculation


def col_to_num(lettres: str) -> int:
    """'A' -> 1, 'Z' -> 26, 'AA' -> 27."""
    num = 0
    for c in lettres:
        num = num * 26 + (ord(c) - 64)
    return num


def num_to_col(n: int) -> str:
    """1 -> 'A', 27 -> 'AA'."""
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(r + 65) + s
    return s


def est_cellule(valeur) -> bool:
    return isinstance(valeur, str) and CELL_RE.match(valeur) is not None


def est_plage(valeur) -> bool:
    return isinstance(valeur, str) and RANGE_RE.match(valeur) is not None


def est_reference(valeur) -> bool:
    return est_cellule(valeur) or est_plage(valeur)


def decomposer(excel_simple_name: str):
    """`'sheet_Inputs!E2'` -> `('sheet_Inputs', 5, 2)`.

    Rend `(None, 0, 0)` pour ce qui n'est pas une adresse, et `(feuille, 0, 0)`
    pour une adresse dont la partie cellule est illisible : les appelants
    testent la feuille, jamais une exception.
    """
    if not isinstance(excel_simple_name, str) or '!' not in excel_simple_name:
        return None, 0, 0
    feuille, cellule = excel_simple_name.split('!', 1)
    m = re.match(r'^([A-Z]+)(\d+)$', cellule)
    if not m:
        return feuille, 0, 0
    lettres, ligne = m.groups()
    return feuille, col_to_num(lettres), int(ligne)


def decomposer_plage(excel_simple_name: str):
    """`'data_adapt!U2:V86'` -> `('data_adapt', 21, 2, 22, 86)`, normalisé.

    Les bornes sont rendues dans l'ordre croissant, quelle que soit celle
    écrite en premier dans le classeur.
    """
    m = RANGE_RE.match(excel_simple_name or '')
    if not m:
        return None, 0, 0, 0, 0
    feuille, c1, l1, c2, l2 = m.groups()
    cmin, cmax = sorted((col_to_num(c1), col_to_num(c2)))
    lmin, lmax = sorted((int(l1), int(l2)))
    return feuille, cmin, lmin, cmax, lmax


def recomposer(feuille: str, col_num: int, ligne: int) -> str:
    return f"{feuille}!{num_to_col(col_num)}{ligne}"
