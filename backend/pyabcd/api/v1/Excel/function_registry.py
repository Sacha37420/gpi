"""Registre unique des fonctions Excel : qui sait évaluer quoi.

**Pourquoi ce fichier existe.** Quatre tables de noms coexistaient dans le
dépôt, et aucune n'était la source des autres :

1. le dispatch de l'évaluateur Python (`ExcelCalculator.__calculate`) ;
2. le dispatch du compilateur SQL (`ExpressionCompiler._compile_function`) ;
3. la table de traduction française de l'import (`ExcelParser._FR_TO_EN`) ;
4. la table de ré-export vers Excel (`FormulaGenerator._map_function_name`) ;
   plus une cinquième côté frontend (`formula-pseudocode.util.ts`).

Elles ne se recouvrent pas, et c'est de là que viennent les trois défauts les
plus coûteux : `ARRONDI` se traduit mais ne s'évalue pas, `<>` se parse et se
ré-exporte mais ne s'évalue nulle part, `OR` / `NOT` / `SQRT` / `HLOOKUP`
s'évaluent en Python et font basculer le kind entier en repli sans que rien ne
le dise.

Ce module est la seule autorité. Il est lu par :

- `formula_tree_builder` — champs `evaluable` et `moteur` de chaque nœud
  `function`, pour que l'écran dise « repli Python » ou « non évaluable » ;
- `import_checks` — refus ou avertissement à l'import.

Le registre est **écrit à la main et vérifié par un test** (`tests/
test_function_registry.py`), plutôt que déduit du code source par expression
régulière. Déduire aurait fait de ce fichier un quatrième dialecte de plus à
maintenir ; le test, lui, échoue bruyamment dès qu'un dispatch bouge.
"""

# --- Les deux moteurs ------------------------------------------------------

#: Noms dispatchés par `ExcelCalculator.__calculate` (ExcelCalculator.py:569-651).
#: Un nom absent d'ici lève `Exception("Fonction X à implémenter")` au calcul.
MOTEUR_PYTHON = frozenset({
    "SUM", "+",
    "CONCAT", "&",
    "DIFF", "-",
    "MULT", "*",
    "=", "==",
    "<", ">", "<=", ">=",
    "DIV", "/",
    "MEAN", "AVERAGE",
    "AND", "OR", "NOT",
    "IF",
    "INT", "NEG",
    "MAX", "MIN",
    "VLOOKUP", "HLOOKUP",
    "ABS", "SQRT", "POWER",
    "RSQ", "SUMPRODUCT",
})

#: Noms compilés par `ExpressionCompiler._compile_function`
#: (sql_compiler/expression_compiler.py:177-225). Un nom absent lève
#: `CompileError`, qui fait basculer **le kind entier** en repli Python
#: (calculation_calculate.py:184-194) — tous bâtiments, toutes colonnes.
MOTEUR_SQL = frozenset({
    "SUM", "+",
    "DIFF", "-",
    "MULT", "*",
    "DIV", "/",
    "NEG",
    "MAX", "MIN",
    "MEAN", "AVERAGE",
    "INT", "ABS", "POWER",
    "CONCAT", "&",
    "=", "==",
    "<", "<=", ">", ">=",
    "AND",
    "IF",
    "VLOOKUP",
    "RSQ", "SUMPRODUCT",
})

#: Évaluables en Python mais pas en SQL. Leur seule présence dans une cellule
#: déclasse tout le kind. C'est le contenu de l'avertissement d'import.
REPLI_PYTHON = frozenset(MOTEUR_PYTHON - MOTEUR_SQL)   # OR, NOT, SQRT, HLOOKUP

#: Noms que la chaîne connaît (import ou ré-export) mais qu'**aucun** moteur
#: n'évalue. Une formule qui en contient s'importe, s'affiche, se ré-exporte —
#: et échoue au calcul.
#:
#: `<>` : produit par le parseur (ExcelParser.py:177-182), ré-exporté
#: (formula_generator.py:182), évalué par personne.
#: `XLOOKUP` : `excel_xlookup` existe (ExcelCalculator.py:515) mais aucune
#: branche du dispatch ne la teste ; `RECHERCHEX` y mène pourtant par
#: traduction.
CONNUS_NON_EVALUABLES = frozenset({"<>", "XLOOKUP"})

#: Cibles anglaises de `ExcelParser._FR_TO_EN` qu'aucun moteur n'évalue. Une
#: formule française parfaitement légitime du classeur source y mène
#: silencieusement. `ROUND` est le cas qui coûte le plus cher : le générateur
#: réémet `ROUND` vers Excel (formula_generator.py:245), donc le classeur
#: exporté arrondit là où le backend n'a jamais arrondi.
CIBLES_FR_NON_EVALUABLES = frozenset({
    "MEDIAN", "ROUND", "ROUNDUP", "ROUNDDOWN", "CEILING", "FLOOR", "TRUNC",
    "PRODUCT", "SIGN", "GCD", "LCM", "RAND", "DEGREES", "STDEV", "STDEVP",
    "LARGE", "SMALL", "RANK", "COUNT", "COUNTA", "COUNTBLANK", "COUNTIF",
    "COUNTIFS", "SUMIF", "SUMIFS", "AVERAGEIF", "AVERAGEIFS", "IFERROR",
    "IFS", "MATCH", "OFFSET", "CHOOSE", "LEFT", "RIGHT", "MID", "LEN",
    "UPPER", "LOWER", "PROPER", "TRIM", "SEARCH", "FIND", "REPLACE",
    "SUBSTITUTE", "TEXT", "VALUE", "CONCATENATE", "YEAR", "MONTH", "DAY",
    "HOUR", "SECOND", "WEEKDAY", "WEEKNUM", "EOMONTH", "EDATE", "NETWORKDAYS",
    "WORKDAY", "PMT", "PV", "FV", "NPER", "RATE", "NPV", "IRR",
})

#: Noms français **à point** listés dans `_FR_TO_EN` mais inatteignables : le
#: motif de reconnaissance des fonctions (`ExcelParser.py:98`,
#: `([A-Z][A-Z0-9_]*)\(`) n'accepte pas le point.
#:
#: Pire qu'inatteignables : `re.finditer` n'étant pas ancré, `NB.SI(` accroche
#: le suffixe `SI(` et fabrique un nœud `IF` parasite ; le préfixe `NB.` reste
#: en texte et la garde finale (`ExcelParser.py:250`) refuse la formule avec le
#: message illisible « état partiel ». D'où le contrôle d'import qui les
#: détecte **sur le texte brut, avant parsing** (`import_checks`).
NOMS_FR_A_POINT = frozenset({
    "ARRONDI.SUP", "ARRONDI.INF", "GRANDE.VALEUR", "PETITE.VALEUR",
    "NB.VIDE", "NB.SI", "NB.SI.ENS", "SOMME.SI", "SOMME.SI.ENS",
    "MOYENNE.SI", "MOYENNE.SI.ENS", "SI.CONDITIONS", "NO.SEMAINE",
    "FIN.MOIS", "MOIS.DECALER", "NB.JOURS.OUVRE", "SERIE.JOUR.OUVRE",
})

#: Les opérateurs, qui dans cet AST **sont** des noms de fonction. Sert à
#: l'affichage (un opérateur se rend en infixe) et aux contrôles d'import.
OPERATEURS = frozenset({
    "+", "-", "*", "/", "&", "=", "==", "<", ">", "<=", ">=", "<>",
})


def moteur(nom: str) -> str:
    """Rend `"sql"`, `"python"` ou `"aucun"` pour un nom de fonction.

    `"sql"` ne signifie pas que ce kind-ci sera calculé en SQL — une seule
    autre cellule suffit à le faire basculer — mais que **cette fonction-ci**
    n'est pas la cause d'un basculement.
    """
    if not nom:
        return "aucun"
    n = str(nom)
    if n not in OPERATEURS:
        n = n.upper()
    if n in MOTEUR_SQL:
        return "sql"
    if n in MOTEUR_PYTHON:
        return "python"
    return "aucun"


def evaluable(nom: str) -> bool:
    """Un moteur au moins sait évaluer ce nom."""
    return moteur(nom) != "aucun"


def est_operateur(nom: str) -> bool:
    return str(nom) in OPERATEURS


def raison_non_evaluable(nom: str) -> str | None:
    """Phrase d'explication, ou `None` si la fonction est évaluable.

    Le texte est destiné à l'écran de restitution d'import et à l'infobulle du
    visualiseur : il dit la conséquence, pas seulement le fait.
    """
    n = str(nom)
    if evaluable(n):
        return None
    if n == "<>":
        return ("L'opérateur « différent de » n'est implémenté par aucun "
                "moteur. Écrire NOT(a=b) — ou, pour rester compilable en SQL, "
                "inverser les branches d'un SI.")
    if n.upper() == "XLOOKUP":
        return ("RECHERCHEX / XLOOKUP est traduite à l'import mais aucune "
                "branche du moteur ne l'appelle. Utiliser RECHERCHEV.")
    if n.upper() in CIBLES_FR_NON_EVALUABLES:
        return (f"{n} est acceptée à l'import mais implémentée par aucun "
                f"moteur de calcul : la cellule échouera.")
    return (f"{n} n'est connue d'aucun moteur de calcul.")


def avertissement_repli(nom: str) -> str | None:
    """Phrase d'avertissement pour une fonction qui déclasse le kind."""
    if str(nom).upper() not in REPLI_PYTHON:
        return None
    return (f"{nom} est absente du compilateur SQL. Sa présence fait basculer "
            f"le kind entier — tous bâtiments, toutes colonnes — sur le moteur "
            f"Python, qui est plus lent et dont la granularité d'erreur "
            f"s'arrête au bâtiment.")
