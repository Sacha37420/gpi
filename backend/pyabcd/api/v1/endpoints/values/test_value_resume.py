#!/usr/bin/env python3
"""
Tests de `endpoints/values/value_resume.py` — statistiques descriptives pures
sur des listes de valeurs de bâtiments, et construction de conditions de
filtrage SQL depuis les paramètres JSON envoyés par le frontend.

Remplace FONCTIONNELLEMENT l'ancien `test_excluded_values.py` (même dossier,
supprimé le 2026-11-26), qui ne faisait que des `print()` sans la moindre
assertion automatisée -- donc aucun `sys.exit(1)` possible en cas de
régression, un test qui ne pouvait jamais "échouer" quoi qu'il arrive. Ce
fichier reprend ses 4 scénarios de
`calculate_statistics` (mixte avec -1, tout à -1, sans -1, négatives
diverses) en les enrichissant de vraies assertions, ajoute une liste vide, une
valeur unique et un cas de détection d'outlier, et couvre en plus
`is_numeric`/`to_numeric`, `calculate_confidence_interval_95` et
`build_filter_conditions`, tous hors périmètre de l'ancien test.

Découverte en cours de lecture, documentée mais NON vérifiée par exécution
(aucune commande lancée dans cette session, conformément à la consigne) : le
`sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__),
'..')))` de l'ancien test ajoute en réalité le dossier `endpoints/` (parent de
`values/`), pas `endpoints/values/` -- ce qui ne sert à rien pour son propre
`from value_resume import calculate_statistics` juste après. Cet import ne
fonctionne QUE parce que Python insère automatiquement le dossier du script
(`endpoints/values/`) en tête de `sys.path` quand on lance
`python test_excluded_values.py` directement -- pas grâce à cette ligne.
`value_resume` est donc importé comme module TOP-LEVEL, sans paquet parent
(`__package__` vide). Or `value_resume.py` contient lui-même des imports
relatifs à trois points (`from ...Database.BDD import database`, etc.), qui
exigent un paquet parent pour se résoudre. Conséquence : à supposer que
quelqu'un ait un jour exécuté `python test_excluded_values.py`, l'import de
`value_resume` lui-même aurait dû échouer avec une erreur du type
"attempted relative import with no known parent package", AVANT même
d'atteindre le premier `print()` du test. Constat conservé pour mémoire :
l'ancien test a été supprimé, celui-ci passe par le paquet.

Bootstrap Django nécessaire : `value_resume.py` importe au niveau module
`rest_framework.decorators.api_view`/`parser_classes`,
`rest_framework.parsers.MultiPartParser`/`FormParser` et
`drf_yasg.utils.swagger_auto_schema`/`drf_yasg.openapi` (décorateurs sur
`get_all_values_resume_post`), exactement comme `rp_analysis_run.py`
(cf. `endpoints/real_performances/test_rp_analysis_run.py`) et les modules de
`endpoints/buildings/`/`endpoints/mistral/` (cf. `test_buildings_pure.py`,
`test_mistral_pure.py`, même justification). Le module importe aussi, au
niveau module, `Database.BDD.database`, `Utils.autorized.autorization` et
`batiments.batiments.Bats` -- utilisés uniquement par `get_filtered_count`,
`calculate_statistics_for_dataset` et la vue elle-même, HORS périmètre de ce
test, mais ces imports doivent réussir pour que le fichier se charge du tout.
Import fait via le chemin de paquet complet
(`pyabcd.api.v1.endpoints.values.value_resume`), pas en ajoutant juste
`values/` à `sys.path` comme le fait l'ancien test : voir le paragraphe
précédent sur les imports relatifs à trois points, qui exigent que le module
soit importé comme membre du paquet `pyabcd.api.v1.endpoints.values`.

Hors périmètre (nécessitent une vraie base Postgres et/ou la classe `Bats`
réelle), non testées ici : `get_filtered_count`, `calculate_statistics_for_
dataset` (bien qu'elle appelle `calculate_statistics`, déjà couverte ici, sa
propre logique de filtrage des "autres négatives" et ses accès `Bats(...)`
ne le sont pas) et la vue `get_all_values_resume_post`. La branche
`except Exception` de tête de `calculate_statistics` (type='error', lignes
195-205) n'est pas non plus déclenchée : elle suppose une exception interne
sur une liste déjà filtrée numériquement, un scénario qu'on ne peut pas
construire avec des données normales sans modifier le module.

Stratégie de vérification pour `calculate_statistics` : pour chaque scénario,
la liste réellement filtrée par le code (exclusion stricte de la valeur -1,
lecture directe des lignes 73-78 -- PAS des autres valeurs négatives) est
reconstruite à la main en commentaire, puis les statistiques attendues sont
calculées via le module `statistics` de la bibliothèque standard appliqué à
CETTE liste reconstruite -- exactement ce que fait le code lui-même
(`statistics.mean`/`.median`/`.mode`/`.stdev`/`.variance`/`.quantiles`) --
plutôt que des décimales tapées à la main pour les cas où l'arithmétique
n'est pas ronde (évite le risque d'erreur de calcul manuel sur des racines
carrées, tout en vérifiant la VRAIE logique testée ici : quelles valeurs
entrent dans la liste filtrée -- pas la correction de `statistics.mean`
elle-même, déjà garantie par la stdlib). Le champ `confidence_interval_95`
est vérifié de la même façon, via un appel direct à
`calculate_confidence_interval_95` (déjà testée indépendamment plus haut avec
des valeurs calculées entièrement à la main) sur la liste filtrée
reconstruite. `skewness`/`outliers_count` reprennent la formule exacte lue
dans le code (lignes 173-188) appliquée à cette même liste indépendante.

Note sur `statistics.mode` (Python 3.12, cf. `backend/Dockerfile:3`) :
depuis 3.8, un jeu de données multimodal ne lève plus `StatisticsError` --
la fonction renvoie la première valeur rencontrée à fréquence maximale,
déterministe (implémentée via un dict qui préserve l'ordre d'insertion, pas
un set). Comme la liste "attendue" et la liste réellement filtrée par le code
sont dans le même ordre et passées au même `statistics.mode` du même
interpréteur, les deux appels rendent nécessairement la même valeur -- y
compris sur des données sans répétition, sans qu'il soit besoin de connaître
l'algorithme exact de départage.

Exécution : `python test_value_resume.py` depuis ce dossier.
"""
import math
import os
import statistics
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from pyabcd.api.v1.endpoints.values.value_resume import (  # noqa: E402
    is_numeric,
    to_numeric,
    calculate_confidence_interval_95,
    calculate_statistics,
    build_filter_conditions,
)
from pyabcd.api.v1.Utils.Text import simplify  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def check_close(desc, expected, actual, tol=1e-9):
    if actual is None or abs(actual - expected) > tol:
        failures.append(f"{desc}: attendu {expected!r} (±{tol}), obtenu {actual!r}")


def _expect_exception(desc, fn, exc_type):
    try:
        fn()
    except exc_type:
        check(desc, True, True)
    except Exception as e:
        check(desc, exc_type.__name__, f"{type(e).__name__}: {e}")
    else:
        check(desc, exc_type.__name__, "aucune exception levée")


# ===========================================================================
# is_numeric / to_numeric (value_resume.py:18-35) -- is_numeric délègue
# entièrement à `float(value)` : accepte tout ce que float() accepte
# (entiers, flottants, notation scientifique, espaces autour d'un nombre,
# 'inf'/'nan'), rejette tout le reste. AUCUNE gestion de la virgule
# française (contrairement à Utils/validation.py::ConsumptionValidator.
# validate_value, qui fait `str(value).replace(',', '.')` avant conversion) :
# "10,5" est ici rejeté, pas interprété comme 10.5.
# Piège réel : bool est une sous-classe d'int en Python, float(True)==1.0 et
# float(False)==0.0 réussissent sans exception -> is_numeric(True/False) est
# VRAI, to_numeric les convertit en 1.0/0.0.
# ===========================================================================

def test_is_numeric_to_numeric_entiers_et_flottants():
    print("--- is_numeric/to_numeric: int et float ---")
    check("is_numeric(5) True", True, is_numeric(5))
    check("to_numeric(5) -> 5.0", 5.0, to_numeric(5))
    check("is_numeric(5.5) True", True, is_numeric(5.5))
    check("to_numeric(5.5) -> 5.5", 5.5, to_numeric(5.5))
    check("is_numeric(-3.2) True", True, is_numeric(-3.2))
    check("to_numeric(-3.2) -> -3.2", -3.2, to_numeric(-3.2))


def test_is_numeric_to_numeric_chaines_numeriques():
    print("--- is_numeric/to_numeric: chaînes convertibles par float() ---")
    check("is_numeric('10') True", True, is_numeric("10"))
    check("to_numeric('10') -> 10.0", 10.0, to_numeric("10"))
    check("is_numeric('10.5') True", True, is_numeric("10.5"))
    check("to_numeric('10.5') -> 10.5", 10.5, to_numeric("10.5"))
    check("is_numeric('  10  ') True (float() ignore les espaces)", True, is_numeric("  10  "))
    check("to_numeric('  10  ') -> 10.0", 10.0, to_numeric("  10  "))
    check("is_numeric('1e3') True (notation scientifique)", True, is_numeric("1e3"))
    check("to_numeric('1e3') -> 1000.0", 1000.0, to_numeric("1e3"))
    check("is_numeric('-7') True", True, is_numeric("-7"))
    check("to_numeric('-7') -> -7.0", -7.0, to_numeric("-7"))


def test_is_numeric_to_numeric_virgule_francaise_non_geree():
    """Découverte : contrairement à ConsumptionValidator.validate_value
    (Utils/validation.py), qui remplace la virgule par un point avant
    conversion, is_numeric/to_numeric ici passent directement par float() --
    une virgule française fait donc échouer la conversion plutôt que d'être
    interprétée comme un séparateur décimal."""
    print("--- is_numeric/to_numeric: virgule française PAS gérée (diffère de Utils/validation.py) ---")
    check("is_numeric('10,5') False (virgule non gérée ici)", False, is_numeric("10,5"))
    check("to_numeric('10,5') -> None", None, to_numeric("10,5"))


def test_is_numeric_to_numeric_non_numerique():
    print("--- is_numeric/to_numeric: chaînes non numériques ---")
    check("is_numeric('abc') False", False, is_numeric("abc"))
    check("to_numeric('abc') -> None", None, to_numeric("abc"))
    check("is_numeric('') False (float('') lève ValueError)", False, is_numeric(""))
    check("to_numeric('') -> None", None, to_numeric(""))


def test_is_numeric_to_numeric_none():
    print("--- is_numeric/to_numeric: None (court-circuité explicitement) ---")
    check("is_numeric(None) False", False, is_numeric(None))
    check("to_numeric(None) -> None", None, to_numeric(None))


def test_is_numeric_to_numeric_booleens_piege():
    """Piège Python classique : bool hérite d'int, float(True)/float(False)
    réussissent sans exception -> is_numeric les traite comme NUMÉRIQUES."""
    print("--- is_numeric/to_numeric: booléens traités comme numériques (piège Python) ---")
    check("is_numeric(True) True (bool est un int)", True, is_numeric(True))
    check("to_numeric(True) -> 1.0", 1.0, to_numeric(True))
    check("is_numeric(False) True", True, is_numeric(False))
    check("to_numeric(False) -> 0.0", 0.0, to_numeric(False))


def test_is_numeric_to_numeric_type_non_convertible():
    print("--- is_numeric/to_numeric: type non convertible (TypeError intercepté) ---")
    check("is_numeric([1, 2]) False (float(list) lève TypeError)", False, is_numeric([1, 2]))
    check("to_numeric([1, 2]) -> None", None, to_numeric([1, 2]))


def test_is_numeric_to_numeric_inf_nan():
    """float('inf')/float('nan') réussissent tous les deux sans exception :
    is_numeric ne filtre ni les valeurs infinies ni NaN."""
    print("--- is_numeric/to_numeric: 'inf'/'nan' acceptés sans distinction (pas de filtre dédié) ---")
    check("is_numeric('inf') True", True, is_numeric("inf"))
    check("to_numeric('inf') -> +inf", math.inf, to_numeric("inf"))
    check("is_numeric('nan') True (aucune exception levée par float('nan'))", True, is_numeric("nan"))
    nan_result = to_numeric("nan")
    # NaN != NaN : on ne peut pas passer par check() ici (comparaison directe
    # toujours "fausse"), d'où math.isnan() explicite.
    check("to_numeric('nan') n'est pas None", True, nan_result is not None)
    check("to_numeric('nan') est bien NaN", True, math.isnan(nan_result))


# ===========================================================================
# calculate_confidence_interval_95 (value_resume.py:37-68)
#   n < 2        -> {'lower': None, 'upper': None}
#   std_dev == 0 -> {'lower': mean, 'upper': mean}
#   n < 30       -> t ≈ 2.0 + 2.0/n (approximation "conservative", PAS la
#                   vraie table de Student)
#   n >= 30      -> t = 1.96
#   marge = t * (stdev / sqrt(n)) ; bornes = moyenne ± marge
# ===========================================================================

def test_ci95_moins_de_deux_valeurs():
    print("--- calculate_confidence_interval_95: <2 valeurs -> (None, None) ---")
    r_vide = calculate_confidence_interval_95([])
    check("liste vide -> lower None", None, r_vide['lower'])
    check("liste vide -> upper None", None, r_vide['upper'])
    r_un = calculate_confidence_interval_95([42.0])
    check("une seule valeur -> lower None", None, r_un['lower'])
    check("une seule valeur -> upper None", None, r_un['upper'])


def test_ci95_ecart_type_nul():
    print("--- calculate_confidence_interval_95: écart-type nul (valeurs identiques) ---")
    r = calculate_confidence_interval_95([7.0, 7.0, 7.0, 7.0])
    check("stdev=0 -> lower == moyenne (7.0)", 7.0, r['lower'])
    check("stdev=0 -> upper == moyenne (7.0)", 7.0, r['upper'])


def test_ci95_n_petit_formule_conservative():
    """n=2 construit pour une arithmétique exacte : données [10,20],
    moyenne=15, écart-type échantillon = sqrt(50) (écarts ±5, variance =
    (25+25)/(2-1) = 50). t = 2.0+2.0/2 = 3.0. erreur-type =
    sqrt(50)/sqrt(2) = sqrt(25) = 5.0 (exact). marge = 3.0*5.0 = 15.0 ->
    bornes 0.0 et 30.0."""
    print("--- calculate_confidence_interval_95: n=2, arithmétique exacte ---")
    r = calculate_confidence_interval_95([10.0, 20.0])
    check_close("n=2: borne basse = 0.0", 0.0, r['lower'])
    check_close("n=2: borne haute = 30.0", 30.0, r['upper'])


def test_ci95_n_egal_30_formule_normale():
    """n=30 (>= 30 -> t=1.96) construit à la main : 15 valeurs à 90, 15 à
    110. moyenne=100. Écarts ±10 -> somme des carrés = 30*100=3000, variance
    échantillon = 3000/29, stdev = sqrt(3000/29). erreur-type =
    stdev/sqrt(30) = sqrt(3000/29/30) = sqrt(100/29) = 10/sqrt(29)
    (simplification exacte car 3000/30=100 tombe juste). marge =
    1.96*10/sqrt(29). Si le code utilisait par erreur la formule n<30
    (t=2.0+2.0/30≈2.0667) au lieu de 1.96, l'écart sur chaque borne
    dépasserait 0.15 -- tol=1e-9 suffit très largement à distinguer les deux
    branches, l'écart entre les deux formules étant of ordres de grandeur
    plus grand que l'imprécision flottante entre nos deux chemins de calcul
    (le nôtre via 10/sqrt(29), celui du code via stdev réel puis /sqrt(30))."""
    print("--- calculate_confidence_interval_95: n=30, bascule sur t=1.96 ---")
    data = [90.0] * 15 + [110.0] * 15
    r = calculate_confidence_interval_95(data)
    expected_margin = 1.96 * 10.0 / math.sqrt(29)
    check_close("n=30: borne basse", 100.0 - expected_margin, r['lower'])
    check_close("n=30: borne haute", 100.0 + expected_margin, r['upper'])


def test_ci95_exception_interceptee():
    """Des données non numériques font échouer statistics.mean() à
    l'intérieur du bloc try -- intercepté, renvoie (None, None) comme le cas
    <2 valeurs plutôt que de laisser remonter l'exception."""
    print("--- calculate_confidence_interval_95: données non numériques -> exception interceptée ---")
    r = calculate_confidence_interval_95(["a", "b", "c"])
    check("données non numériques -> lower None (exception interceptée)", None, r['lower'])
    check("données non numériques -> upper None", None, r['upper'])


# ===========================================================================
# calculate_statistics (value_resume.py:70-205)
#   Exclut UNIQUEMENT la valeur -1 exacte (lignes 73-78) -- pas les autres
#   négatives. Si la liste filtrée est vide -> branche 'non_numeric', champs
#   au niveau RACINE du dict. Sinon -> branche 'numeric', champs nichés sous
#   'statistics'. std_dev/variance/confidence_interval_95 exigent n>1 ;
#   q1/q3/iqr/outliers_count (recalculé) exigent n>=4 ; skewness exige n>2 et
#   std_dev>0.
# ===========================================================================

def test_calculate_statistics_mixte_avec_moins_un():
    """Reprend le scénario 1 de l'ancien test_excluded_values.py, enrichi
    d'un second 4 pour que `statistics.mode` porte un mode sans ambiguïté."""
    print("--- calculate_statistics: données mixtes avec trois -1 ---")
    values = [1, 2, -1, 3, -1, 4, 5, -1, 6, 4]
    expected_filtered = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 4.0]  # -1 exclu, ordre conservé
    result = calculate_statistics(values)
    check("type == 'numeric'", 'numeric', result['type'])
    stats = result['statistics']
    check("count == 7 (valeurs non-(-1))", 7, stats['count'])
    check("total_count == 10 (len(values))", 10, stats['total_count'])
    check("excluded_default_count == 3 (trois -1)", 3, stats['excluded_default_count'])
    check("missing_count == 0 (rien d'autre à exclure ici)", 0, stats['missing_count'])
    check_close("mean", statistics.mean(expected_filtered), stats['mean'])
    check_close("median", statistics.median(expected_filtered), stats['median'])
    check("mode == 4.0 (seule valeur répétée)", statistics.mode(expected_filtered), stats['mode'])
    check("min == 1.0", 1.0, stats['min'])
    check("max == 6.0", 6.0, stats['max'])
    check("range == 5.0", 5.0, stats['range'])
    check_close("std_dev", statistics.stdev(expected_filtered), stats['std_dev'])
    check_close("variance", statistics.variance(expected_filtered), stats['variance'])
    quantiles = statistics.quantiles(expected_filtered, n=4)
    check_close("q1", quantiles[0], stats['q1'])
    check_close("q3", quantiles[2], stats['q3'])
    check_close("iqr", quantiles[2] - quantiles[0], stats['iqr'])
    lower_bound = quantiles[0] - 1.5 * (quantiles[2] - quantiles[0])
    upper_bound = quantiles[2] + 1.5 * (quantiles[2] - quantiles[0])
    expected_outliers = len([v for v in expected_filtered if v < lower_bound or v > upper_bound])
    check("outliers_count == 0 (aucune valeur hors [q1-1.5*iqr, q3+1.5*iqr])",
          expected_outliers, stats['outliers_count'])
    expected_ci = calculate_confidence_interval_95(expected_filtered)
    check_close("confidence_interval_95.lower", expected_ci['lower'], stats['confidence_interval_95']['lower'])
    check_close("confidence_interval_95.upper", expected_ci['upper'], stats['confidence_interval_95']['upper'])
    expected_skew = (3 * (statistics.mean(expected_filtered) - statistics.median(expected_filtered))
                     / statistics.stdev(expected_filtered))
    check_close("skewness", expected_skew, stats['skewness'])


def test_calculate_statistics_toutes_valeurs_par_defaut():
    print("--- calculate_statistics: toutes les valeurs sont -1 ---")
    values = [-1, -1, -1, -1]
    result = calculate_statistics(values)
    # Branche 'non_numeric' (numeric_values vide après exclusion des -1) :
    # les champs sont au niveau RACINE du dict, pas nichés sous 'statistics'
    # -- contrairement à la branche 'numeric'. C'est précisément le piège
    # que l'ancien test évitait par accident (il lisait
    # `result_2.get('excluded_default_count')` sans passer par 'statistics'
    # pour CE scénario, mais `result_1.get('statistics', {}).get(...)` pour
    # le scénario mixte -- sans jamais vérifier que c'était le bon niveau).
    check("type == 'non_numeric'", 'non_numeric', result['type'])
    check("count == 4 (len(values))", 4, result['count'])
    check("excluded_default_count == 4 (les quatre -1)", 4, result['excluded_default_count'])
    check("non_null_count == 4", 4, result['non_null_count'])
    check("unique_values == ['-1']", ['-1'], result['unique_values'])
    check("statistics is None", None, result['statistics'])


def test_calculate_statistics_sans_valeur_par_defaut():
    print("--- calculate_statistics: aucune valeur -1 ---")
    values = [1, 2, 3, 4, 5]
    expected_filtered = [1.0, 2.0, 3.0, 4.0, 5.0]
    result = calculate_statistics(values)
    check("type == 'numeric'", 'numeric', result['type'])
    stats = result['statistics']
    check("count == 5", 5, stats['count'])
    check("total_count == 5", 5, stats['total_count'])
    check("excluded_default_count == 0 (aucun -1)", 0, stats['excluded_default_count'])
    check("missing_count == 0", 0, stats['missing_count'])
    check_close("mean == 3.0", 3.0, stats['mean'])
    check_close("median == 3.0", 3.0, stats['median'])
    # 5 valeurs distinctes : Python 3.8+ ne lève plus StatisticsError pour un
    # jeu multimodal (voir note de tête) -- comparé au même appel stdlib
    # plutôt que supposé à la main.
    check("mode == statistics.mode(...) (5 valeurs distinctes, pas d'exception)",
          statistics.mode(expected_filtered), stats['mode'])
    check("min == 1.0", 1.0, stats['min'])
    check("max == 5.0", 5.0, stats['max'])
    check("range == 4.0", 4.0, stats['range'])


def test_calculate_statistics_negatives_diverses():
    """Découverte importante : `calculate_statistics` n'exclut QUE la valeur
    -1 exacte (lignes 74 et 78) -- les autres valeurs négatives (-2 ici) sont
    CONSERVÉES dans les statistiques. Le filtrage des "autres négatives" que
    documente `calculate_statistics_for_dataset` (lignes ~325-330, hors
    périmètre de ce test) se fait dans l'APPELANT, avant l'appel à cette
    fonction -- pas dedans."""
    print("--- calculate_statistics: -1 exclu, -2 conservé (piège documenté) ---")
    values = [1, 2, -1, -2, 3, -1, 4]
    expected_filtered = [1.0, 2.0, -2.0, 3.0, 4.0]  # -1 exclu deux fois, -2 CONSERVÉ
    result = calculate_statistics(values)
    check("type == 'numeric'", 'numeric', result['type'])
    stats = result['statistics']
    check("count == 5 (et non 4 : -2 est conservé, pas exclu)", 5, stats['count'])
    check("total_count == 7", 7, stats['total_count'])
    check("excluded_default_count == 2 (les deux -1, pas le -2)", 2, stats['excluded_default_count'])
    check("missing_count == 0", 0, stats['missing_count'])
    check("min == -2.0 (la valeur -2 est bien dans les statistiques)", -2.0, stats['min'])
    check_close("mean == 1.6", 1.6, stats['mean'])
    check_close("median", statistics.median(expected_filtered), stats['median'])
    check_close("std_dev", statistics.stdev(expected_filtered), stats['std_dev'])
    check_close("variance", statistics.variance(expected_filtered), stats['variance'])
    expected_ci = calculate_confidence_interval_95(expected_filtered)
    check_close("confidence_interval_95.lower", expected_ci['lower'], stats['confidence_interval_95']['lower'])
    check_close("confidence_interval_95.upper", expected_ci['upper'], stats['confidence_interval_95']['upper'])


def test_calculate_statistics_liste_vide():
    print("--- calculate_statistics: liste vide ---")
    result = calculate_statistics([])
    check("type == 'non_numeric'", 'non_numeric', result['type'])
    check("count == 0", 0, result['count'])
    check("excluded_default_count == 0", 0, result['excluded_default_count'])
    check("non_null_count == 0", 0, result['non_null_count'])
    check("unique_values == []", [], result['unique_values'])
    check("statistics is None", None, result['statistics'])


def test_calculate_statistics_une_seule_valeur():
    """n=1 : bascule côté 'numeric' (une seule valeur numérique suffit à
    éviter la branche 'non_numeric'), mais std_dev/variance/
    confidence_interval_95 (exigent n>1), q1/q3/iqr (exigent n>=4) et
    skewness (exige n>2) restent tous à None -- seul outliers_count garde sa
    valeur d'initialisation 0 (jamais recalculé faute d'atteindre le bloc
    n>=4)."""
    print("--- calculate_statistics: une seule valeur ---")
    result = calculate_statistics([42])
    check("type == 'numeric'", 'numeric', result['type'])
    stats = result['statistics']
    check("count == 1", 1, stats['count'])
    check("total_count == 1", 1, stats['total_count'])
    check("excluded_default_count == 0", 0, stats['excluded_default_count'])
    check("missing_count == 0", 0, stats['missing_count'])
    check("mean == 42.0", 42.0, stats['mean'])
    check("median == 42.0", 42.0, stats['median'])
    check("mode == 42.0", 42.0, stats['mode'])
    check("min == 42.0", 42.0, stats['min'])
    check("max == 42.0", 42.0, stats['max'])
    check("range == 0.0", 0.0, stats['range'])
    check("std_dev is None (n=1, besoin de n>1)", None, stats['std_dev'])
    check("variance is None", None, stats['variance'])
    check("confidence_interval_95 is None", None, stats['confidence_interval_95'])
    check("q1 is None (n=1 < 4)", None, stats['q1'])
    check("q3 is None", None, stats['q3'])
    check("iqr is None", None, stats['iqr'])
    check("outliers_count == 0 (valeur d'initialisation jamais recalculée)", 0, stats['outliers_count'])
    check("skewness is None (n=1, besoin de n>2)", None, stats['skewness'])


def test_calculate_statistics_melange_non_numerique_et_moins_un():
    """Mélange chaînes non numériques, None, chaîne vide et un -1 : vérifie
    que `missing_count` compte bien tout ce qui n'est ni numérique-valide ni
    -1 (ici 'abc', None, '') tandis que `excluded_default_count` ne compte
    que le -1 exact."""
    print("--- calculate_statistics: mélange non numérique + un -1 ---")
    values = ["abc", 10, None, "20", -1, ""]
    expected_filtered = [10.0, 20.0]
    result = calculate_statistics(values)
    check("type == 'numeric'", 'numeric', result['type'])
    stats = result['statistics']
    check("count == 2", 2, stats['count'])
    check("total_count == 6", 6, stats['total_count'])
    check("excluded_default_count == 1 (le seul -1)", 1, stats['excluded_default_count'])
    check("missing_count == 3 ('abc', None, '' -- ni numérique valide, ni -1)", 3, stats['missing_count'])
    check("mean == 15.0", 15.0, stats['mean'])
    check("median == 15.0", 15.0, stats['median'])
    check("min == 10.0", 10.0, stats['min'])
    check("max == 20.0", 20.0, stats['max'])
    check("range == 10.0", 10.0, stats['range'])
    check_close("std_dev", statistics.stdev(expected_filtered), stats['std_dev'])
    check("q1 is None (n=2 < 4)", None, stats['q1'])
    check("skewness is None (n=2, besoin de n>2)", None, stats['skewness'])
    check_close("confidence_interval_95.lower == 0.0", 0.0, stats['confidence_interval_95']['lower'])
    check_close("confidence_interval_95.upper == 30.0", 30.0, stats['confidence_interval_95']['upper'])


def test_calculate_statistics_detection_outlier():
    """Jeu construit pour produire un vrai outlier détecté par la règle
    1.5*IQR (lignes 173-180) : sept valeurs régulières + une valeur extrême.
    Aucun des scénarios précédents ne fait dépasser outliers_count de 0."""
    print("--- calculate_statistics: détection d'un outlier (règle 1.5*IQR) ---")
    values = [10, 20, 30, 40, 50, 60, 70, 1000]
    expected_filtered = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 1000.0]
    result = calculate_statistics(values)
    stats = result['statistics']
    quantiles = statistics.quantiles(expected_filtered, n=4)
    q1, q3 = quantiles[0], quantiles[2]
    iqr = q3 - q1
    lower_bound = q1 - 1.5 * iqr
    upper_bound = q3 + 1.5 * iqr
    expected_outliers = len([v for v in expected_filtered if v < lower_bound or v > upper_bound])
    # Confirme que le scénario construit produit bien l'outlier voulu (la
    # valeur 1000), indépendamment de ce que rend le code testé.
    check("le scénario construit produit bien exactement 1 outlier (1000)", 1, expected_outliers)
    check("outliers_count == 1", expected_outliers, stats['outliers_count'])
    check_close("q1", q1, stats['q1'])
    check_close("q3", q3, stats['q3'])
    check_close("iqr", iqr, stats['iqr'])
    check_close("mean == 160.0", 160.0, stats['mean'])
    check_close("median", statistics.median(expected_filtered), stats['median'])


# ===========================================================================
# build_filter_conditions (value_resume.py:207-256)
#   filtre_principal : 'search' (LIKE sur values[0] SEULEMENT, ignoré si
#     filter_value est vide) et 'rem' (!= pour CHAQUE valeur de
#     filter_value) ; tout autre filter_type (ou absent) est silencieusement
#     ignoré.
#   filtre_secondaire : '>=' si 'min' n'est pas None, '<=' si 'max' n'est pas
#     None -- test explicite `is not None`, donc min=0/max=0 sont bien pris
#     en compte (contrairement au test `and values` du filtre principal, qui
#     lui écarterait une liste vide).
#   `simplify(filtre.get('filter_name'))` est appelé INCONDITIONNELLEMENT
#     pour chaque filtre, avant même de regarder filter_type -- un filtre
#     sans 'filter_name' fait donc planter tout l'appel en TypeError, y
#     compris pour un filter_type par ailleurs invalide/ignoré.
# ===========================================================================

def test_build_filter_conditions_aucun_filtre():
    print("--- build_filter_conditions: aucun argument / listes vides ---")
    check("aucun argument -> []", [], build_filter_conditions())
    check("(None, None) explicite -> []", [], build_filter_conditions(None, None))
    check("([], []) -> []", [], build_filter_conditions([], []))


def test_build_filter_conditions_search_premiere_valeur_seulement():
    print("--- build_filter_conditions: filtre 'search' (LIKE, 1ère valeur seulement) ---")
    result = build_filter_conditions(
        filtre_principal=[{'filter_name': 'Nom Site', 'filter_value': ['Lyon', 'Paris'], 'filter_type': 'search'}],
    )
    expected_name = simplify('Nom Site')
    check("une seule condition générée", 1, len(result))
    check("name simplifié", expected_name, result[0]['name'])
    check("comparison == 'LIKE'", 'LIKE', result[0]['comparison'])
    check("value == '%Lyon%' (2e valeur 'Paris' ignorée)", '%Lyon%', result[0]['value'])


def test_build_filter_conditions_search_apostrophe_echappee():
    print("--- build_filter_conditions: 'search' échappe les apostrophes (doublées pour SQL) ---")
    result = build_filter_conditions(
        filtre_principal=[{'filter_name': 'Nom', 'filter_value': ["L'Isle"], 'filter_type': 'search'}],
    )
    check("apostrophe doublée dans la valeur LIKE", "%L''Isle%", result[0]['value'])


def test_build_filter_conditions_search_valeur_vide_ignoree():
    print("--- build_filter_conditions: 'search' avec filter_value vide -> aucune condition ---")
    result = build_filter_conditions(
        filtre_principal=[{'filter_name': 'Nom', 'filter_value': [], 'filter_type': 'search'}],
    )
    check("filter_value vide -> aucune condition", [], result)


def test_build_filter_conditions_rem_toutes_les_valeurs():
    print("--- build_filter_conditions: filtre 'rem' (!=, une condition par valeur) ---")
    result = build_filter_conditions(
        filtre_principal=[{'filter_name': 'Type Chauffage', 'filter_value': ['gaz', 'fioul'], 'filter_type': 'rem'}],
    )
    expected_name = simplify('Type Chauffage')
    check("deux conditions générées (une par valeur)", 2, len(result))
    check("1ère condition: name", expected_name, result[0]['name'])
    check("1ère condition: comparison == '!='", '!=', result[0]['comparison'])
    check("1ère condition: value == 'gaz'", 'gaz', result[0]['value'])
    check("2e condition: value == 'fioul'", 'fioul', result[1]['value'])


def test_build_filter_conditions_type_invalide_ou_absent_ignore():
    """Ni 'search' ni 'rem' : le filtre est silencieusement ignoré, aucune
    exception, aucune condition -- vérifié avec un type inconnu ET un type
    absent (filter_type=None via .get())."""
    print("--- build_filter_conditions: filter_type inconnu ou absent -> ignoré silencieusement ---")
    result_inconnu = build_filter_conditions(
        filtre_principal=[{'filter_name': 'X', 'filter_value': ['y'], 'filter_type': 'inconnu'}],
    )
    check("filter_type inconnu -> aucune condition", [], result_inconnu)
    result_absent = build_filter_conditions(
        filtre_principal=[{'filter_name': 'X', 'filter_value': ['y']}],
    )
    check("filter_type absent -> aucune condition", [], result_absent)


def test_build_filter_conditions_filter_name_absent_leve_typeerror():
    """Découverte : `simplify(filtre.get('filter_name'))` est appelé avant
    tout test sur filter_type -- un filtre sans 'filter_name' fait planter
    tout l'appel en TypeError ('NoneType' object is not iterable dans
    Text.simplify, qui fait `for x in text`), même si son filter_type aurait
    de toute façon été ignoré. Bug réel, non corrigé (fichier de
    production)."""
    print("--- build_filter_conditions: filter_name absent -> TypeError (bug réel, non corrigé) ---")
    _expect_exception(
        "filtre sans 'filter_name' fait planter simplify(None)",
        lambda: build_filter_conditions(filtre_principal=[{'filter_type': 'inconnu', 'filter_value': ['y']}]),
        TypeError,
    )


def test_build_filter_conditions_secondaire_min_et_max():
    print("--- build_filter_conditions: filtre secondaire min ET max ---")
    result = build_filter_conditions(
        filtre_secondaire=[{'filter_name': 'Surface', 'min': 100, 'max': 500}],
    )
    expected_name = simplify('Surface')
    check("deux conditions (min et max)", 2, len(result))
    check("1ère: comparison == '>='", '>=', result[0]['comparison'])
    check("1ère: name", expected_name, result[0]['name'])
    check("1ère: value == 100", 100, result[0]['value'])
    check("2e: comparison == '<='", '<=', result[1]['comparison'])
    check("2e: value == 500", 500, result[1]['value'])


def test_build_filter_conditions_secondaire_min_seul():
    print("--- build_filter_conditions: filtre secondaire min seul (max absent) ---")
    result = build_filter_conditions(
        filtre_secondaire=[{'filter_name': 'Surface', 'min': 100}],
    )
    check("une seule condition ('max' absent -> .get renvoie None)", 1, len(result))
    check("comparison == '>='", '>=', result[0]['comparison'])


def test_build_filter_conditions_secondaire_zero_est_pris_en_compte():
    """Piège inverse de 'search'/'rem' (`and values`) : ici le test est
    `is not None`, donc min=0 (falsy mais pas None) génère bien une
    condition -- 0 n'est pas traité comme une valeur absente."""
    print("--- build_filter_conditions: min=0 est pris en compte (0 is not None) ---")
    result = build_filter_conditions(
        filtre_secondaire=[{'filter_name': 'Score', 'min': 0, 'max': None}],
    )
    check("min=0 génère bien une condition", 1, len(result))
    check("value == 0 (pas ignoré malgré falsy)", 0, result[0]['value'])
    check("comparison == '>='", '>=', result[0]['comparison'])


def test_build_filter_conditions_combinaison_principal_et_secondaire():
    print("--- build_filter_conditions: filtres principal ET secondaire combinés, ordre ---")
    result = build_filter_conditions(
        filtre_principal=[{'filter_name': 'Type', 'filter_value': ['gaz'], 'filter_type': 'rem'}],
        filtre_secondaire=[{'filter_name': 'Surface', 'min': 100, 'max': 500}],
    )
    check("3 conditions au total (1 rem + min + max)", 3, len(result))
    check("ordre: principal d'abord (rem)", '!=', result[0]['comparison'])
    check("ordre: puis secondaire (min)", '>=', result[1]['comparison'])
    check("ordre: puis secondaire (max)", '<=', result[2]['comparison'])


if __name__ == "__main__":
    test_is_numeric_to_numeric_entiers_et_flottants()
    test_is_numeric_to_numeric_chaines_numeriques()
    test_is_numeric_to_numeric_virgule_francaise_non_geree()
    test_is_numeric_to_numeric_non_numerique()
    test_is_numeric_to_numeric_none()
    test_is_numeric_to_numeric_booleens_piege()
    test_is_numeric_to_numeric_type_non_convertible()
    test_is_numeric_to_numeric_inf_nan()

    test_ci95_moins_de_deux_valeurs()
    test_ci95_ecart_type_nul()
    test_ci95_n_petit_formule_conservative()
    test_ci95_n_egal_30_formule_normale()
    test_ci95_exception_interceptee()

    test_calculate_statistics_mixte_avec_moins_un()
    test_calculate_statistics_toutes_valeurs_par_defaut()
    test_calculate_statistics_sans_valeur_par_defaut()
    test_calculate_statistics_negatives_diverses()
    test_calculate_statistics_liste_vide()
    test_calculate_statistics_une_seule_valeur()
    test_calculate_statistics_melange_non_numerique_et_moins_un()
    test_calculate_statistics_detection_outlier()

    test_build_filter_conditions_aucun_filtre()
    test_build_filter_conditions_search_premiere_valeur_seulement()
    test_build_filter_conditions_search_apostrophe_echappee()
    test_build_filter_conditions_search_valeur_vide_ignoree()
    test_build_filter_conditions_rem_toutes_les_valeurs()
    test_build_filter_conditions_type_invalide_ou_absent_ignore()
    test_build_filter_conditions_filter_name_absent_leve_typeerror()
    test_build_filter_conditions_secondaire_min_et_max()
    test_build_filter_conditions_secondaire_min_seul()
    test_build_filter_conditions_secondaire_zero_est_pris_en_compte()
    test_build_filter_conditions_combinaison_principal_et_secondaire()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
