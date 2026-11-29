"""Les règles d'échelle, pures : ni Django, ni base, ni réglage.

Module **pur** par décision, comme `rp_regression.py` et
`thermal_balance/protections.py` : ces règles sont le cœur du risque du
chantier (une moyenne de moyennes, un ratio de ratios, une somme sur des
sections au lieu de bâtiments se voient à l'œil nu sur des cas construits à la
main, et jamais sur une base de production).

Deux invariants, et tout le reste en découle :

1. **Une absence rend `None`, jamais `0`.** Une liste vide, une liste de `None`,
   un dénominateur nul : `None`. C'est le pendant, à l'intérieur de ce module,
   du piège de `pyabcd.excel_to_float('')` qui rend `0.0` : si l'agrégation
   rendait `0` pour « aucune donnée », la colonne porterait un zéro
   indiscernable d'un vrai zéro, et plus aucune couverture ne pourrait le
   rattraper.
2. **On n'agrège jamais un agrégat.** Il n'existe ici aucune fonction
   « moyenne de moyennes » ni « ratio de ratios », et ce n'est pas un oubli :
   la moyenne d'un site n'est pas la moyenne des moyennes de ses bâtiments
   (sauf s'ils portent le même nombre de sondes), et un kWh/m² de site n'est
   pas la moyenne des kWh/m² de ses bâtiments. `moyenne` reçoit les valeurs
   **élémentaires** (une par sonde, une par compteur) et `ratio_de_sommes`
   reçoit les deux listes à sommer, jamais les quotients déjà faits.

Les valeurs textuelles « Oui » / « Non » suivent la casse des listes fermées du
catalogue d'inputs (type déclaré `Oui/Non`), que `albert.grounding` canonise
ainsi : on n'écrit jamais « oui » là où la liste dit « Oui ».
"""

import math

# Les six règles. Le nom est celui que porte le catalogue.
SOMME = 'somme'
MAXIMUM = 'max'
MINIMUM = 'min'
MOYENNE = 'moyenne'
RATIO_DE_SOMMES = 'ratio_de_sommes'
PIRE_CAS_TEXTUEL = 'pire_cas_textuel'

#: Règle des colonnes qui ne s'agrègent pas : la valeur doit être identique sur
#: tout le périmètre, sinon l'agrégat est refusé (`None`). Sert aux paramètres
#: d'une projection — température de référence, année de travail, période.
IDENTIQUE = 'identique'

#: Extremum **lexicographique**, pour les dates. Une date ISO-8601 se compare
#: comme du texte, et c'est la seule raison pour laquelle ces deux règles
#: existent : `minimum` écarterait la valeur, puisque `nombres` ne retient que
#: le numérique — une date projetée avec `MINIMUM` rendrait `None` sans rien
#: signaler. À ne jamais employer sur du texte libre.
MIN_TEXTE = 'min_texte'
MAX_TEXTE = 'max_texte'

REGLES = frozenset({
    SOMME, MAXIMUM, MINIMUM, MOYENNE, RATIO_DE_SOMMES, PIRE_CAS_TEXTUEL, IDENTIQUE,
    MIN_TEXTE, MAX_TEXTE,
})

OUI = 'Oui'
NON = 'Non'


class RegleInconnue(ValueError):
    """Règle d'agrégation absente de `REGLES` — faute de catalogue, pas de donnée."""


def nombres(valeurs):
    """Les valeurs réellement numériques d'une liste, dans l'ordre.

    Écarte `None`, la chaîne vide, le texte non numérique, `NaN` et les
    infinis. La virgule décimale est acceptée : une valeur peut venir d'une
    colonne TEXT (c'est le cas de toute colonne du parc promue en TEXT par une
    saisie non numérique — cf. `widen_columns_to` dans la couche base).
    """
    out = []
    for valeur in valeurs or ():
        if valeur is None or isinstance(valeur, bool):
            continue
        if isinstance(valeur, (int, float)):
            nombre = float(valeur)
        else:
            texte = str(valeur).strip().replace(',', '.')
            if not texte:
                continue
            try:
                nombre = float(texte)
            except ValueError:
                continue
        if math.isfinite(nombre):
            out.append(nombre)
    return out


def somme(valeurs):
    """Σ des valeurs présentes, ou `None` s'il n'y en a aucune.

    `None` et non `0` : un site dont aucun bâtiment n'est calculé n'a pas une
    consommation nulle, il n'a pas de consommation connue.
    """
    retenues = nombres(valeurs)
    return math.fsum(retenues) if retenues else None


def maximum(valeurs):
    retenues = nombres(valeurs)
    return max(retenues) if retenues else None


def minimum(valeurs):
    retenues = nombres(valeurs)
    return min(retenues) if retenues else None


def moyenne(valeurs_elementaires):
    """Moyenne arithmétique des valeurs **élémentaires** présentes.

    L'argument est nommé ainsi pour qu'un appel fautif se voie à la lecture :
    passer ici des moyennes déjà calculées donne un chiffre faux dès que les
    périmètres n'ont pas le même effectif. L'appelant doit descendre jusqu'aux
    sondes (ou aux compteurs) et les passer toutes.
    """
    retenues = nombres(valeurs_elementaires)
    return math.fsum(retenues) / len(retenues) if retenues else None


def ratio_de_sommes(numerateurs, denominateurs):
    """Σ(numérateurs) / Σ(dénominateurs), ou `None`.

    La seule façon correcte d'agréger une grandeur surfacique : le kWh/m² d'un
    site est son énergie totale divisée par sa surface totale. `None` si l'une
    des deux sommes est inconnue, ou si le dénominateur est nul — une division
    par zéro n'est pas un ratio infini, c'est une absence de surface.
    """
    haut = somme(numerateurs)
    bas = somme(denominateurs)
    if haut is None or bas is None or bas == 0.0:
        return None
    return haut / bas


def moyenne_ponderee(valeurs, poids):
    """Σ(v·p) / Σ(p) sur les couples où les deux sont présents, ou `None`.

    Sert aux flux surfaciques moyens, pondérés par l'aire : la moyenne simple
    des flux par triangle serait tirée par les triangles minuscules qu'insère
    le découpage des baies — même raison qui fait pondérer le quantile de la
    légende (`thermal_balance.calculation.flux_scale`).
    """
    couples = [
        (v, p) for v, p in zip(nombres_apparies(valeurs), nombres_apparies(poids))
        if v is not None and p is not None and p > 0.0
    ]
    if not couples:
        return None
    total_poids = math.fsum(p for _v, p in couples)
    if total_poids == 0.0:
        return None
    return math.fsum(v * p for v, p in couples) / total_poids


def nombres_apparies(valeurs):
    """Comme `nombres`, mais **sans compacter** : une valeur non numérique
    devient `None` et garde sa place. Indispensable dès que deux listes doivent
    rester en correspondance (valeurs et poids) : compacter l'une des deux
    décalerait les couples en silence.
    """
    out = []
    for valeur in valeurs or ():
        retenues = nombres([valeur])
        out.append(retenues[0] if retenues else None)
    return out


def pire_cas_textuel(valeurs, pire=OUI, autre=NON):
    """`pire` dès qu'une valeur le porte, `autre` si au moins une le porte,
    sinon `None`.

    Un site dont un seul bâtiment porte un résultat périmé est un site dont les
    chiffres sont périmés : le défaut d'une partie vaut pour le tout. La
    comparaison ignore la casse et les espaces de bord, parce que ces colonnes
    sont des listes fermées saisies par du code, mais relues depuis du TEXT.
    """
    vus = {str(v).strip().casefold() for v in (valeurs or ()) if v is not None and str(v).strip()}
    if not vus:
        return None
    if pire.casefold() in vus:
        return pire
    if autre.casefold() in vus:
        return autre
    return None


def _textes(valeurs):
    return sorted({str(v).strip() for v in (valeurs or ()) if v is not None and str(v).strip()})


def min_texte(valeurs):
    """La plus petite valeur textuelle présente, ou `None`. Voir `MIN_TEXTE`."""
    retenues = _textes(valeurs)
    return retenues[0] if retenues else None


def max_texte(valeurs):
    """La plus grande valeur textuelle présente, ou `None`. Voir `MAX_TEXTE`."""
    retenues = _textes(valeurs)
    return retenues[-1] if retenues else None


def identique(valeurs):
    """La valeur commune à tout le périmètre, ou `None` si elles divergent.

    Refuser plutôt qu'en choisir une : deux températures de référence
    différentes sur un même site veulent dire que les DH projetés ne sont pas
    comparables, et le dire par un vide est moins faux que d'en élire une.
    """
    vues = {str(v).strip() for v in (valeurs or ()) if v is not None and str(v).strip()}
    if len(vues) != 1:
        return None
    seule = vues.pop()
    retenues = nombres([seule])
    return retenues[0] if retenues else seule


def agreger(regle, valeurs, *, poids=None, denominateurs=None):
    """Applique une règle du catalogue. Lève `RegleInconnue` si elle n'existe pas.

    `poids` n'est lu que par une moyenne pondérée (passée comme `MOYENNE` avec
    des poids), `denominateurs` que par `RATIO_DE_SOMMES`.
    """
    if regle == SOMME:
        return somme(valeurs)
    if regle == MAXIMUM:
        return maximum(valeurs)
    if regle == MINIMUM:
        return minimum(valeurs)
    if regle == MOYENNE:
        return moyenne_ponderee(valeurs, poids) if poids is not None else moyenne(valeurs)
    if regle == RATIO_DE_SOMMES:
        return ratio_de_sommes(valeurs, denominateurs)
    if regle == PIRE_CAS_TEXTUEL:
        return pire_cas_textuel(valeurs)
    if regle == IDENTIQUE:
        return identique(valeurs)
    if regle == MIN_TEXTE:
        return min_texte(valeurs)
    if regle == MAX_TEXTE:
        return max_texte(valeurs)
    raise RegleInconnue(f"Règle d'agrégation inconnue : {regle!r} (admises : {', '.join(sorted(REGLES))}).")


def couverture(valeurs):
    """`{'couverts', 'total', 'complete'}` — combien de membres du périmètre ont
    réellement une valeur.

    Sans ce compte, une somme sur trois des sept bâtiments d'un site est un
    mensonge que rien ne signale. `total` compte les membres soumis, `couverts`
    ceux qui ont rendu un nombre.
    """
    membres = list(valeurs or ())
    couverts = len(nombres(membres))
    return {'couverts': couverts, 'total': len(membres), 'complete': couverts == len(membres) and couverts > 0}
