#!/usr/bin/env python3
"""
Tests de `dates.Date` et `linear_regression_model.LinearRegressionModel` —
le moteur IPMVP (International Performance Measurement and Verification
Protocol) : régression climat/consommation pour évaluer des économies
d'énergie. Domaine proche de `endpoints/real_performances/` (déjà testé dans
`test_rp_analysis_run.py`), mais moteur distinct, non réutilisé, et — fait
notable découvert en explorant le dépôt (`.doc/documentation_technique/historique/PHASE1_REPORT.md`,
"Correctif 3") — **non branché à un endpoint à ce jour** : aucun autre
fichier du backend n'importe `IPMVP.linear_regression_model`.

Suit la convention du dépôt (script autonome, `check`/`check_close` empilant
dans `failures`, `sys.exit(1)` final) — cf. `test_rp_analysis_run.py`, dont ce
fichier reprend directement le style (mêmes principes de construction d'un
scénario à ajustement parfait vérifiable à la main).

`linear_regression_model.py` importe `..Database.BDD.database`, qui importe
`django.db.transaction`/`connection` au niveau module : d'où le bootstrap
Django ci-dessous (comme dans `test_rp_analysis_run.py`). `dates.py` est pur
(aucune dépendance) et n'a besoin d'aucun bootstrap, mais partage ce fichier.

Périmètre couvert / délibérément laissé de côté :

- `Date.as_datetime`, `Date.as_str`, `Date.get_month_between` : 100% pur,
  testé exhaustivement (formats, ordre inversé, chevauchement d'année, cas
  d'erreur).
- `LinearRegressionModel.score_model` (staticmethod pure) et `set_columns`
  (état pur) : testés directement.
- `LinearRegressionModel.load_data` n'est PAS testé : il exécute une requête
  SQL réelle via `self.db.get().get_rows_where(...)` — hors périmètre d'un
  test unitaire pur, comme documenté pour `rp_analysis_run.py`.
- `LinearRegressionModel.fit` EST testé, en profondeur, mais en contournant
  `load_data` : `fit()` ne lit pas des attributs `self.X`/`self.y` préremplis
  (il n'en existe pas) — il appelle directement `self.load_data(...)` et
  travaille sur les variables locales renvoyées. Le seul point d'entrée pour
  isoler `fit()` de la base est donc de **monkeypatcher la méthode
  `load_data` sur l'instance** (`model.load_data = lambda ...: (X, y)`), afin
  qu'elle renvoie des tableaux numpy construits à la main au lieu d'interroger
  Postgres. `fit()` lit aussi `self._debug_row_counts` via `getattr(...,
  (None, None))` (normalement posé par `load_data`) uniquement pour le message
  d'erreur du cas "aucune donnée" — le test qui exerce cette branche le
  préremplit aussi, pour ne jamais déclencher `_count_total_rows()` (requête
  SQL réelle).

Découverte notable (section "auto", plus bas) : la recherche combinatoire de
sélection de variables (`itertools.product([True, False], repeat=n_auto)`,
comparaison par `score_model = r2 - cv_rmse`) ne peut, par construction
mathématique, JAMAIS écarter une variable — y compris un pur bruit sans
aucune corrélation avec la cible. Voir le commentaire de
`test_fit_auto_selection_n_exclut_jamais_le_bruit` pour la démonstration.

Exécution : `python test_ipmvp.py` depuis ce dossier.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from datetime import datetime  # noqa: E402
import numpy as np  # noqa: E402

from pyabcd.api.v1.IPMVP.dates import Date  # noqa: E402
from pyabcd.api.v1.IPMVP.linear_regression_model import LinearRegressionModel  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def check_close(desc, expected, actual, tol=1e-9):
    if actual is None or abs(actual - expected) > tol:
        failures.append(f"{desc}: attendu {expected!r} (±{tol}), obtenu {actual!r}")


# ---------------------------------------------------------------------------
# Date.as_datetime / Date.as_str
# ---------------------------------------------------------------------------

def test_as_datetime_depuis_datetime_identite():
    """Construit depuis un datetime : as_datetime() le renvoie tel quel (dates.py:18-20)."""
    dt = datetime(2024, 6, 15, 10, 30)
    d = Date(dt)
    check("as_datetime depuis datetime: identité", dt, d.as_datetime())


def test_as_datetime_depuis_str_format_par_defaut():
    """Format par défaut '%Y-%m-%d' (dates.py:4)."""
    d = Date("2024-03-15")
    check("as_datetime depuis str, format par défaut", datetime(2024, 3, 15), d.as_datetime())


def test_as_datetime_depuis_str_format_personnalise():
    d = Date("15/03/2024", fmt="%d/%m/%Y")
    check("as_datetime depuis str, format personnalisé", datetime(2024, 3, 15), d.as_datetime())


def test_as_datetime_leve_valueerror_si_parsing_impossible():
    """dates.py:22-25 : strptime échoué -> ValueError explicite (pas de valeur None silencieuse)."""
    d = Date("not-a-date")
    raised = False
    try:
        d.as_datetime()
    except ValueError:
        raised = True
    check("as_datetime lève ValueError sur chaîne non parsable", True, raised)


def test_init_leve_valueerror_type_invalide():
    """dates.py:12-13 : ni str ni datetime -> ValueError."""
    raised = False
    try:
        Date(12345)
    except ValueError:
        raised = True
    check("Date(int) lève ValueError", True, raised)


def test_as_str_chaine_brute_preservee_meme_avec_format_incompatible():
    """dates.py:29-31 : quand la valeur d'origine est une str, as_str() renvoie
    `self.date_str` TEL QUEL — il n'est jamais reformaté via `self.format`,
    même si ce format est incompatible avec la chaîne. Le formatage
    (`strftime`) n'intervient QUE dans la branche `date_dt` (dates.py:32-33).
    Autrement dit `fmt` ne sert, pour une Date construite depuis une str,
    qu'à guider un futur `as_datetime()` — jamais à reformater `as_str()`.
    Cette même chaîne fait pourtant échouer as_datetime() avec ce format.
    """
    d = Date("15/03/2024", fmt="%Y-%m-%d")
    check("as_str renvoie la chaîne brute, format ignoré", "15/03/2024", d.as_str())
    raised = False
    try:
        d.as_datetime()
    except ValueError:
        raised = True
    check("as_datetime échoue avec ce même format incompatible", True, raised)


def test_as_str_depuis_datetime_formate_avec_format_personnalise():
    d = Date(datetime(2024, 3, 15), fmt="%d/%m/%Y")
    check("as_str depuis datetime, format personnalisé", "15/03/2024", d.as_str())


def test_as_str_depuis_datetime_format_par_defaut():
    d = Date(datetime(2024, 3, 15))
    check("as_str depuis datetime, format par défaut", "2024-03-15", d.as_str())


# ---------------------------------------------------------------------------
# Date.get_month_between — liste des mois calendaires entre deux dates
# ---------------------------------------------------------------------------

def test_get_month_between_meme_mois():
    a = Date("2024-03-05")
    b = Date("2024-03-20")
    check("get_month_between, même mois", [{"year": 2024, "month": 3}], a.get_month_between(b))


def test_get_month_between_plusieurs_mois_meme_annee():
    a = Date("2024-01-10")
    b = Date("2024-04-02")
    expected = [
        {"year": 2024, "month": 1},
        {"year": 2024, "month": 2},
        {"year": 2024, "month": 3},
        {"year": 2024, "month": 4},
    ]
    check("get_month_between, janvier->avril 2024", expected, a.get_month_between(b))


def test_get_month_between_chevauchement_fin_annee():
    """novembre 2023 -> février 2024 : la bascule d'année (dates.py:47-48) doit
    incrémenter à la fois le mois et l'année sans sauter décembre."""
    a = Date("2023-11-15")
    b = Date("2024-02-10")
    expected = [
        {"year": 2023, "month": 11},
        {"year": 2023, "month": 12},
        {"year": 2024, "month": 1},
        {"year": 2024, "month": 2},
    ]
    check("get_month_between, nov 2023 -> fév 2024", expected, a.get_month_between(b))


def test_get_month_between_ordre_inverse_donne_le_meme_resultat():
    """dates.py:41-42 : si start_date > end_date, la méthode les échange en
    interne. Donc `b.get_month_between(a)` (appelé sur la date la plus
    tardive, avec la plus précoce en argument) doit rendre EXACTEMENT la même
    liste que `a.get_month_between(b)` — la normalisation d'ordre a lieu à
    l'intérieur de la méthode, quel que soit l'objet qui porte l'appel."""
    a = Date("2024-01-10")
    b = Date("2024-04-02")
    forward = a.get_month_between(b)
    backward = b.get_month_between(a)
    check("get_month_between, ordre inversé == ordre direct", forward, backward)
    expected = [
        {"year": 2024, "month": 1},
        {"year": 2024, "month": 2},
        {"year": 2024, "month": 3},
        {"year": 2024, "month": 4},
    ]
    check("get_month_between, ordre inversé, contenu exact", expected, backward)


def test_get_month_between_meme_jour_un_seul_mois():
    d1 = Date("2024-06-15")
    d2 = Date("2024-06-15")
    check("get_month_between, même date des deux côtés", [{"year": 2024, "month": 6}], d1.get_month_between(d2))


def test_get_month_between_leve_valueerror_si_date_invalide():
    """as_datetime() est appelé sur les deux dates (dates.py:37-38) avant tout
    calcul : une chaîne non parsable côté `other_date` doit se propager."""
    a = Date("2024-01-01")
    b = Date("invalid")
    raised = False
    try:
        a.get_month_between(b)
    except ValueError:
        raised = True
    check("get_month_between lève ValueError si une date est invalide", True, raised)


# ---------------------------------------------------------------------------
# LinearRegressionModel.score_model — staticmethod pure : score = r2 - cv_rmse
# (linear_regression_model.py:6-14, alpha=1.0)
# ---------------------------------------------------------------------------

def test_score_model_ajustement_parfait_sans_erreur():
    check_close("score_model(1.0, 0.0)", 1.0, LinearRegressionModel.score_model(1.0, 0.0))


def test_score_model_combinaison_generique():
    check_close("score_model(0.8, 0.3)", 0.5, LinearRegressionModel.score_model(0.8, 0.3))


def test_score_model_r2_egal_cv_rmse():
    check_close("score_model(0.5, 0.5)", 0.0, LinearRegressionModel.score_model(0.5, 0.5))


def test_score_model_cv_rmse_negatif():
    """cv_rmse négatif n'est pas censé se produire en pratique (c'est un ratio
    rmse/moyenne(y) qui peut être négatif seulement si moyenne(y) < 0), mais
    la formule elle-même (r2 - alpha*cv_rmse) est testée sans hypothèse
    implicite de signe : score = 0.9 - (-0.1) = 1.0."""
    check_close("score_model(0.9, -0.1)", 1.0, LinearRegressionModel.score_model(0.9, -0.1))


def test_score_model_tout_nul():
    check_close("score_model(0.0, 0.0)", 0.0, LinearRegressionModel.score_model(0.0, 0.0))


# ---------------------------------------------------------------------------
# LinearRegressionModel.set_columns — pure, juste de l'état
# (linear_regression_model.py:24-34)
# ---------------------------------------------------------------------------

def test_set_columns_x_integration_par_defaut_tout_auto():
    model = LinearRegressionModel("table_conso")
    model.set_columns(
        y_colname="conso",
        x_colnames=["dju", "surface"],
        datedebutname="date_debut",
        datefinname="date_fin",
    )
    check("set_columns: y_colname", "conso", model.y_colname)
    check("set_columns: x_colnames", ["dju", "surface"], model.x_colnames)
    check("set_columns: datedebutname", "date_debut", model.datedebutname)
    check("set_columns: datefinname", "date_fin", model.datefinname)
    check("set_columns: x_integration par défaut, tout 'auto'", {"dju": "auto", "surface": "auto"}, model.x_integration)


def test_set_columns_x_integration_partiel_complete_par_auto():
    """linear_regression_model.py:33-34 : `x_integration.get(x, 'auto')` pour
    chaque x_colname -> les colonnes absentes du dict fourni retombent sur
    'auto', celles présentes gardent leur valeur explicite."""
    model = LinearRegressionModel("table_conso")
    model.set_columns(
        y_colname="y",
        x_colnames=["a", "b", "c"],
        datedebutname="d1",
        datefinname="d2",
        x_integration={"a": "oui", "c": "non"},
    )
    expected = {"a": "oui", "b": "auto", "c": "non"}
    check("set_columns: x_integration partiel complété par 'auto'", expected, model.x_integration)


# ---------------------------------------------------------------------------
# LinearRegressionModel.fit — cœur du calcul (linear_regression_model.py:116-249)
#
# `load_data` est monkeypatché sur l'instance pour renvoyer des tableaux numpy
# construits à la main (X, y), au lieu d'interroger la base — c'est le seul
# moyen d'isoler `fit()`, qui appelle inconditionnellement `self.load_data(...)`
# (il n'y a pas d'attribut `self.X`/`self.y` préexistant que `fit()` lirait à la
# place). Tout ce qui suit `load_data` dans `fit()` (masquage des colonnes
# nulles, augmentation [1, X], `np.linalg.lstsq`, r2, cv_rmse, score, et pour
# les colonnes 'auto' la recherche combinatoire) est donc réellement exécuté et
# vérifié — rien n'est mocké au-delà de ce point d'entrée SQL.
# ---------------------------------------------------------------------------

def test_fit_deux_variables_explicites_ajustement_parfait():
    """y = 2*x1 + 3*x2 + 10 exactement, x1/x2 non colinéaires (5 points, 2
    variables) : ajustement parfait, r2=1.0, cv_rmse=0.0. x_integration force
    les deux colonnes à 'oui' -> n_auto=0, chemin direct (pas de recherche
    combinatoire), un seul calcul de lstsq à vérifier."""
    model = LinearRegressionModel("table_test")
    model.set_columns(
        y_colname="y", x_colnames=["x1", "x2"], datedebutname="d1", datefinname="d2",
        x_integration={"x1": "oui", "x2": "oui"},
    )
    x1 = [1.0, 2.0, 3.0, 4.0, 5.0]
    x2 = [5.0, 3.0, 6.0, 2.0, 8.0]
    y = [2.0 * a + 3.0 * b + 10.0 for a, b in zip(x1, x2)]  # [27,23,34,24,44]
    X = np.array([[a, b] for a, b in zip(x1, x2)])
    y_arr = np.array(y)
    model.load_data = lambda ref_start, ref_end, bat_id=None: (X, y_arr)

    result = model.fit("2024-01-01", "2024-12-31")
    check("fit deux vars: columns_used", ["x1", "x2"], result["columns_used"])
    check_close("fit deux vars: coeff x1", 2.0, result["coeffs"][0], tol=1e-6)
    check_close("fit deux vars: coeff x2", 3.0, result["coeffs"][1], tol=1e-6)
    check_close("fit deux vars: intercept", 10.0, result["intercept"], tol=1e-6)
    check_close("fit deux vars: r2", 1.0, result["r2"], tol=1e-6)
    check_close("fit deux vars: cv_rmse", 0.0, result["cv_rmse"], tol=1e-6)
    check_close("fit deux vars: score", 1.0, result["score"], tol=1e-6)


def test_fit_exclusion_manuelle_via_non():
    """y = 3*x_useful + 5 exactement, x_noise marquée 'non' explicitement :
    n_auto=0 (chemin direct), x_noise doit être totalement ignorée (ses
    valeurs sont volontairement absurdes/sans rapport, pour prouver qu'elles
    ne pèsent sur rien) et le résultat doit être identique à une régression
    simple sur x_useful seule."""
    model = LinearRegressionModel("table_test")
    model.set_columns(
        y_colname="y", x_colnames=["x_useful", "x_noise"], datedebutname="d1", datefinname="d2",
        x_integration={"x_useful": "oui", "x_noise": "non"},
    )
    x_useful = [1.0, 2.0, 3.0, 4.0]
    x_noise = [9.0, 2.0, 7.0, 3.0]  # sans rapport, doit être ignorée
    y = [3.0 * v + 5.0 for v in x_useful]  # [8, 11, 14, 17]
    X = np.array([[a, b] for a, b in zip(x_useful, x_noise)])
    y_arr = np.array(y)
    model.load_data = lambda ref_start, ref_end, bat_id=None: (X, y_arr)

    result = model.fit("2024-01-01", "2024-12-31")
    check("fit exclusion manuelle: columns_used", ["x_useful"], result["columns_used"])
    check("fit exclusion manuelle: un seul coefficient", 1, len(result["coeffs"]))
    check_close("fit exclusion manuelle: coeff x_useful", 3.0, result["coeffs"][0], tol=1e-6)
    check_close("fit exclusion manuelle: intercept", 5.0, result["intercept"], tol=1e-6)
    check_close("fit exclusion manuelle: r2", 1.0, result["r2"], tol=1e-6)
    check_close("fit exclusion manuelle: cv_rmse", 0.0, result["cv_rmse"], tol=1e-6)


def test_fit_auto_selection_n_exclut_jamais_le_bruit():
    """Scénario à 2 variables, toutes deux 'auto' (x_integration=None), l'une
    (x_noise) construite SANS AUCUN lien avec y : y ne dépend que de
    x_useful. La lecture naïve du docstring de `fit` ("sélection des
    variables utiles") suggérerait que x_noise soit écartée. Ce n'est PAS ce
    que fait le code, et ça se déduit sans l'exécuter :

    Données (3 points, 2 variables 'auto' + intercept = 3 paramètres) :
        x_useful = [1, 2, 4] ; x_noise = [5, 1, 9] ; y = [10, 13, 20]

    1) La matrice augmentée du combo "les deux variables incluses" est
           M = [[1,1,5],
                [1,2,1],
                [1,4,9]]
       det(M) = 1*(2*9-1*4) - 1*(1*9-1*1) + 5*(1*4-2*1)
              = 1*14 - 1*8 + 5*2 = 14-8+10 = 16 ≠ 0
       -> M est inversible : avec 3 paramètres pour 3 points, ce combo résout
       le système EXACTEMENT, quel que soit y. Donc ss_res=0, r2=1.0,
       cv_rmse=0.0, score = r2-cv_rmse = 1.0 — le maximum théorique absolu
       (r2 ≤ 1 toujours, cv_rmse ≥ 0 toujours, l'égalité simultanée est
       impossible à dépasser).
    2) Aucun autre combo (x_useful seule, x_noise seule) ne peut donc faire
       STRICTEMENT mieux que 1.0 : c'est le plafond. Le combo "les deux"
       gagne donc forcément — au pire à égalité.
    3) `itertools.product([True, False], repeat=2)` énumère (True,True) EN
       PREMIER (linear_regression_model.py:197) ; la comparaison est
       `score > best_score` (strict, ligne 226) : à égalité, le premier combo
       évalué (celui qui inclut tout) reste le meilleur.
       => Conclusion démontrée sans exécuter le code : `columns_used` contient
       les DEUX colonnes, x_noise comprise, bien qu'elle soit un bruit pur
       sans aucune corrélation construite avec y. La recherche combinatoire
       telle qu'implémentée (score en échantillon, sans pénalité de
       complexité ni validation croisée réelle malgré le nom "cv_rmse") ne
       peut structurellement JAMAIS exclure une variable : ajouter une
       colonne à une régression aux moindres carrés ne peut, en échantillon,
       que réduire ou laisser inchangée la somme des carrés résiduels —
       jamais l'augmenter — donc jamais réduire le score.

    Coefficients exacts (résolution du système 3x3 par élimination, vérifiée
    en réinjectant dans les 3 équations) : intercept=6.4375, coeff(x_useful)
    =3.25, coeff(x_noise)=0.0625.
    """
    model = LinearRegressionModel("table_test")
    model.set_columns(
        y_colname="y", x_colnames=["x_useful", "x_noise"], datedebutname="d1", datefinname="d2",
        x_integration=None,
    )
    X = np.array([[1.0, 5.0], [2.0, 1.0], [4.0, 9.0]])
    y_arr = np.array([10.0, 13.0, 20.0])
    model.load_data = lambda ref_start, ref_end, bat_id=None: (X, y_arr)

    result = model.fit("2024-01-01", "2024-12-31")
    check(
        "fit auto: le bruit N'EST PAS exclu, columns_used contient les deux colonnes",
        ["x_useful", "x_noise"], result["columns_used"],
    )
    check_close("fit auto: coeff x_useful", 3.25, result["coeffs"][0], tol=1e-6)
    check_close("fit auto: coeff x_noise (bruit, retenu quand même)", 0.0625, result["coeffs"][1], tol=1e-6)
    check_close("fit auto: intercept", 6.4375, result["intercept"], tol=1e-6)
    check_close("fit auto: r2 = maximum théorique atteint (3 points, 3 paramètres)", 1.0, result["r2"], tol=1e-6)
    check_close("fit auto: cv_rmse au plancher", 0.0, result["cv_rmse"], tol=1e-6)
    check_close("fit auto: score au plafond", 1.0, result["score"], tol=1e-6)


def test_fit_leve_valueerror_si_toutes_colonnes_x_nulles():
    """linear_regression_model.py:128-148 : une colonne x entièrement à 0 est
    filtrée par `nonzero_mask` ; s'il n'en reste aucune, `fit` lève
    ValueError. `_debug_row_counts` est prérempli à la main (normalement posé
    par `load_data`) pour que `total_rows` ne soit pas None et que
    `_count_total_rows()` — une vraie requête SQL — ne soit jamais appelée."""
    model = LinearRegressionModel("table_test")
    model.set_columns(
        y_colname="y", x_colnames=["x_zero"], datedebutname="d1", datefinname="d2",
        x_integration={"x_zero": "oui"},
    )
    X = np.array([[0.0], [0.0], [0.0]])
    y_arr = np.array([1.0, 2.0, 3.0])
    model.load_data = lambda ref_start, ref_end, bat_id=None: (X, y_arr)
    model._debug_row_counts = (3, 3)

    raised = False
    message = ""
    try:
        model.fit("2024-01-01", "2024-12-31")
    except ValueError as e:
        raised = True
        message = str(e)
    check("fit lève ValueError si toutes les colonnes x sont nulles", True, raised)
    check(
        "message d'erreur mentionne l'absence de données",
        True, "Pas de données pour la période de référence" in message,
    )


if __name__ == "__main__":
    test_as_datetime_depuis_datetime_identite()
    test_as_datetime_depuis_str_format_par_defaut()
    test_as_datetime_depuis_str_format_personnalise()
    test_as_datetime_leve_valueerror_si_parsing_impossible()
    test_init_leve_valueerror_type_invalide()
    test_as_str_chaine_brute_preservee_meme_avec_format_incompatible()
    test_as_str_depuis_datetime_formate_avec_format_personnalise()
    test_as_str_depuis_datetime_format_par_defaut()

    test_get_month_between_meme_mois()
    test_get_month_between_plusieurs_mois_meme_annee()
    test_get_month_between_chevauchement_fin_annee()
    test_get_month_between_ordre_inverse_donne_le_meme_resultat()
    test_get_month_between_meme_jour_un_seul_mois()
    test_get_month_between_leve_valueerror_si_date_invalide()

    test_score_model_ajustement_parfait_sans_erreur()
    test_score_model_combinaison_generique()
    test_score_model_r2_egal_cv_rmse()
    test_score_model_cv_rmse_negatif()
    test_score_model_tout_nul()

    test_set_columns_x_integration_par_defaut_tout_auto()
    test_set_columns_x_integration_partiel_complete_par_auto()

    test_fit_deux_variables_explicites_ajustement_parfait()
    test_fit_exclusion_manuelle_via_non()
    test_fit_auto_selection_n_exclut_jamais_le_bruit()
    test_fit_leve_valueerror_si_toutes_colonnes_x_nulles()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
