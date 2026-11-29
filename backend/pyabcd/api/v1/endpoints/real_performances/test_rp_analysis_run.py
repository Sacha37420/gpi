#!/usr/bin/env python3
"""
Tests de `_pearson` et `_linear_regression` (rp_analysis_run.py:63-88) — le
cœur du moteur "performance réelle" : corrélation climat/consommation et
régression conso_mensuelle = a * DJU_mensuel + b.

Suit la convention du dépôt pour ce type de vérification (script autonome
avec assertions accumulées, cf. Excel/test_formula_tree_builder.py,
Excel/sql_compiler/test_sql_compiler.py) plutôt qu'un framework de test non
mis en place dans ce projet.

`rp_analysis_run.py` importe des décorateurs DRF au niveau module, d'où le
bootstrap Django ci-dessous — comme dans sql_compiler/test_sql_compiler.py.
Aucun test ici n'accède à la base. `_pearson`, `_linear_regression`,
`_enrich_meters` et `_sample_value` sont des fonctions pures (listes de floats,
listes de dicts, chaînes) ; `_ensure_table`, `_modeles_automatiques` et les deux
purges sont exercées sur des objets `database` factices — celui des purges
retient les suppressions demandées au lieu de les exécuter, ce qui rend leur
portée et leur ordre observables. La réparation des colonnes que demande
`_ensure_table` est testée là où elle vit, dans `Database/test_bdd_set.py`. Tout
le reste du pipeline (sélection climat/DJU vs DJF, choix du modèle à réutiliser,
écriture des résultats) vit dans le corps de la vue Django et nécessite une base
Postgres réelle — hors de portée d'un test unitaire pur.

Note de duplication : `rp_quality_check.py:47-54` contient une copie
littéralement identique de `_pearson`. Les tests ci-dessous vérifient aussi
que les deux copies rendent le même résultat sur les mêmes entrées — un
garde-fou contre une divergence silencieuse si l'une est corrigée sans
l'autre (cf. rapport d'exploration, ambiguïté sur la duplication de code).

Exécution : `python test_rp_analysis_run.py` depuis ce dossier.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

import importlib  # noqa: E402

# Par importlib et non par `from … import rp_analysis_run` : le paquet
# `real_performances` réexporte chaque vue sous le nom de son module
# (`from .rp_analysis_run import rp_analysis_run`), si bien que l'import
# rendait la FONCTION, sans `_pearson` ni le reste.
ar = importlib.import_module('pyabcd.api.v1.endpoints.real_performances.rp_analysis_run')
qc = importlib.import_module('pyabcd.api.v1.endpoints.real_performances.rp_quality_check')

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def check_close(desc, expected, actual, tol=1e-9):
    if actual is None or abs(actual - expected) > tol:
        failures.append(f"{desc}: attendu {expected!r} (±{tol}), obtenu {actual!r}")


# ---------------------------------------------------------------------------
# _pearson — r = Σ(xi-x̄)(yi-ȳ) / √(Σ(xi-x̄)² · Σ(yi-ȳ)²)
# ---------------------------------------------------------------------------

def test_pearson_correlation_parfaite_positive():
    """y = 10*x exactement : corrélation parfaite, r = 1.0."""
    x = [10.0, 20.0, 30.0, 40.0, 50.0]
    y = [100.0, 200.0, 300.0, 400.0, 500.0]
    check_close("pearson +1 (analysis_run)", 1.0, ar._pearson(x, y))
    check_close("pearson +1 (quality_check, copie dupliquée)", 1.0, qc._pearson(x, y))


def test_pearson_correlation_parfaite_negative():
    """y décroît exactement quand x croît : r = -1.0."""
    x = [10.0, 20.0, 30.0, 40.0, 50.0]
    y = [500.0, 400.0, 300.0, 200.0, 100.0]
    check_close("pearson -1 (analysis_run)", -1.0, ar._pearson(x, y))
    check_close("pearson -1 (quality_check, copie dupliquée)", -1.0, qc._pearson(x, y))


def test_pearson_nul_par_construction_symetrique():
    """x=[1..5], y=[10,20,15,20,10] : construits pour un numérateur nul exact.

    x̄=3, ȳ=15. Écarts x: -2,-1,0,1,2. Écarts y: -5,5,0,5,-5.
    Produits: 10,-5,0,5,-10 -> somme = 0 -> r = 0.0 (dénominateur non nul :
    Σ(x-x̄)²=10>0, Σ(y-ȳ)²=100>0).
    """
    x = [1.0, 2.0, 3.0, 4.0, 5.0]
    y = [10.0, 20.0, 15.0, 20.0, 10.0]
    check_close("pearson nul (analysis_run)", 0.0, ar._pearson(x, y))
    check_close("pearson nul (quality_check, copie dupliquée)", 0.0, qc._pearson(x, y))


def test_pearson_sous_effectif_minimal():
    """n=2 < 3 : la fonction refuse de calculer, retourne None (rp_analysis_run.py:65-66)."""
    x = [1.0, 2.0]
    y = [3.0, 4.0]
    check("pearson n<3 (analysis_run) -> None", None, ar._pearson(x, y))
    check("pearson n<3 (quality_check, copie dupliquée) -> None", None, qc._pearson(x, y))


# ---------------------------------------------------------------------------
# _linear_regression — slope/intercept par moindres carrés, R² = 1 - SSres/SStot
# ---------------------------------------------------------------------------

def test_regression_ajustement_parfait():
    """DJU mensuels et conso = 0.8*DJU + 50 exactement : ajustement parfait."""
    x = [100.0, 150.0, 200.0, 250.0, 300.0]
    y = [130.0, 170.0, 210.0, 250.0, 290.0]  # 0.8*x + 50
    slope, intercept, r2 = ar._linear_regression(x, y)
    check_close("ajustement parfait: slope", 0.8, slope)
    check_close("ajustement parfait: intercept", 50.0, intercept)
    check_close("ajustement parfait: r2", 1.0, r2)


def test_regression_x_constant_cas_degenere():
    """DJU identique sur toute la période (den=0) : repli sur slope=0, intercept=moyenne(y), r2=0
    (rp_analysis_run.py:80-81).
    """
    x = [200.0, 200.0, 200.0, 200.0]
    y = [300.0, 320.0, 280.0, 310.0]  # moyenne = 302.5
    slope, intercept, r2 = ar._linear_regression(x, y)
    check_close("x constant: slope nul", 0.0, slope)
    check_close("x constant: intercept = moyenne(y)", 302.5, intercept)
    check_close("x constant: r2 nul", 0.0, r2)


def test_regression_un_seul_point():
    """n=1 < 2 : retourne (0.0, y[0], 0.0) (rp_analysis_run.py:76-77)."""
    slope, intercept, r2 = ar._linear_regression([100.0], [500.0])
    check_close("n=1: slope nul", 0.0, slope)
    check_close("n=1: intercept = y[0]", 500.0, intercept)
    check_close("n=1: r2 nul", 0.0, r2)


def test_regression_aucun_point():
    """n=0 : retourne (0.0, 0.0, 0.0) (rp_analysis_run.py:76-77)."""
    slope, intercept, r2 = ar._linear_regression([], [])
    check_close("n=0: slope nul", 0.0, slope)
    check_close("n=0: intercept nulle", 0.0, intercept)
    check_close("n=0: r2 nul", 0.0, r2)


def test_regression_bruit_orthogonal_r2_non_unitaire():
    """Ajustement parfait (0.8*x+50) perturbé par un résidu symétrique et
    orthogonal aux écarts de x, pour garder slope/intercept EXACTS et obtenir
    un R² < 1 dont la valeur se dérive indépendamment de l'algorithme testé.

    x̄=200 ; écarts x: -100,-50,0,50,100.
    Résidu ajouté à y_parfait: r=[1,-2,2,-2,1] (Σr=0, Σ(r·écart_x)=0 : le
    résidu ne modifie ni la pente ni l'ordonnée à l'origine).
    y = [131, 168, 212, 248, 291]

    SS_res = Σr² = 1+4+4+4+1 = 14
    SS_tot = Σ(y-ȳ)² = 79²+42²+2²+38²+81² = 16014  (ȳ=210)
    r2 attendu = 1 - 14/16014 = 8000/8007 ≈ 0.99912...
    """
    x = [100.0, 150.0, 200.0, 250.0, 300.0]
    y = [131.0, 168.0, 212.0, 248.0, 291.0]
    slope, intercept, r2 = ar._linear_regression(x, y)
    check_close("bruit orthogonal: slope inchangée", 0.8, slope)
    check_close("bruit orthogonal: intercept inchangée", 50.0, intercept)
    check_close("bruit orthogonal: r2 dérivé indépendamment", 1.0 - 14.0 / 16014.0, r2, tol=1e-12)


# ---------------------------------------------------------------------------
# Scénario composé, représentatif d'un cas réel : saison de chauffage (DJU
# base 18°C, ordres de grandeur plausibles d'octobre à mars) régressée contre
# une consommation de gaz synthétique EXACTEMENT proportionnelle, puis calcul
# du théorique/gain comme le fait rp_analysis_run.py:443-458.
# ---------------------------------------------------------------------------

def test_scenario_saison_de_chauffage_theorique_et_gain():
    """
    DJU mensuels (ordre de grandeur DJU base 18, climat tempéré) :
      oct=150, nov=280, dec=380, jan=420, fev=360, mar=250

    Coefficient de déperdition simulé a=0.6 kWh/DJU, base b=200 kWh/mois
    (ECS + usages non climato-sensibles) : conso = 0.6*DJU + 200, exactement.

    La régression doit retrouver a et b exactement (r2=1.0), et le
    "théorique" (rp_analysis_run.py:445, plafonné à 0) doit coïncider avec
    le réel -> gain nul partout (aucun écart de performance simulé).
    """
    dju_par_mois = {10: 150.0, 11: 280.0, 12: 380.0, 1: 420.0, 2: 360.0, 3: 250.0}
    a, b = 0.6, 200.0
    conso_par_mois = {mo: a * dju + b for mo, dju in dju_par_mois.items()}

    mois = sorted(dju_par_mois)  # ordre stable pour zipper x/y
    x = [dju_par_mois[mo] for mo in mois]
    y = [conso_par_mois[mo] for mo in mois]

    slope, intercept, r2 = ar._linear_regression(x, y)
    check_close("saison de chauffage: slope = coefficient réel", a, slope)
    check_close("saison de chauffage: intercept = base réelle", b, intercept)
    check_close("saison de chauffage: ajustement parfait", 1.0, r2)

    # theoretical = max(slope * dju + intercept, 0.0) ; gain = theoretical - actual
    for mo in mois:
        theoretical = max(slope * dju_par_mois[mo] + intercept, 0.0)
        actual = conso_par_mois[mo]
        gain = theoretical - actual
        check_close(f"mois {mo:02d}: théorique = réel (aucun écart simulé)", actual, theoretical)
        check_close(f"mois {mo:02d}: gain nul", 0.0, gain)


# ---------------------------------------------------------------------------
# _enrich_meters — lignes brutes de la table meters → forme de l'API.
#
# Les lignes ci-dessous ont la forme EXACTE de ce qu'écrit l'import
# (rp_import_process.py:88-91) : clé `id`, aucun `meter_id`, aucun `id_site`.
# ---------------------------------------------------------------------------

def _ligne_meters(mid, bat_id, meter_type, meter_ref='', level='batiment'):
    """Ligne telle que la table meters la rend : `id`, jamais `meter_id`."""
    return {'id': mid, 'bat_id': bat_id, 'level': level,
            'meter_type': meter_type, 'meter_ref': meter_ref, 'is_exterior': False}


def test_enrich_traduit_id_en_meter_id():
    """La clé primaire `id` de meters devient `meter_id` — l'absence de cette
    traduction levait KeyError: 'meter_id' dès qu'un compteur DJU existait."""
    enrichis = ar._enrich_meters([_ligne_meters(7, 3, 'dju')], {3: {'id': 3, 'id_site': 'S1'}})
    check("meter_id repris de id", 7, enrichis[0]['meter_id'])
    check("bat_id conservé", 3, enrichis[0]['bat_id'])
    check("meter_type conservé", 'dju', enrichis[0]['meter_type'])


def test_enrich_site_lu_sur_inputs_deux_sites_ne_se_confondent_pas():
    """Le site vient de inputs via bat_id : deux sites distincts restent
    distincts. Sans cette lecture, `id_site` valait '' pour tout le monde et
    les DJU de Lille auraient servi à corriger un bâtiment de Marseille."""
    raw = [_ligne_meters(1, 10, 'dju'), _ligne_meters(2, 20, 'dju'),
           _ligne_meters(3, 10, 'gaz')]
    inputs = {10: {'id': 10, 'id_site': 'LILLE'}, 20: {'id': 20, 'id_site': 'MARSEILLE'}}
    enrichis = ar._enrich_meters(raw, inputs)
    check("site du compteur DJU de Lille", 'LILLE', enrichis[0]['id_site'])
    check("site du compteur DJU de Marseille", 'MARSEILLE', enrichis[1]['id_site'])
    check("site du compteur gaz, même bâtiment que le DJU de Lille", 'LILLE', enrichis[2]['id_site'])

    # Regroupement tel que le fait l'endpoint (rp_analysis_run.py:214-219)
    dju_by_site = {}
    for m in [m for m in enrichis if m['meter_type'] == 'dju']:
        dju_by_site.setdefault(m['id_site'], []).append(m['meter_id'])
    check("un seul DJU rattaché à Lille", [1], dju_by_site.get('LILLE'))
    check("un seul DJU rattaché à Marseille", [2], dju_by_site.get('MARSEILLE'))


def test_enrich_bat_id_absent_de_inputs():
    """Un compteur dont le bâtiment n'est pas dans inputs ne fait pas échouer
    l'analyse entière : site vide, pas d'exception."""
    enrichis = ar._enrich_meters([_ligne_meters(5, 99, 'electricite')], {})
    check("site vide quand le bâtiment est introuvable", '', enrichis[0]['id_site'])
    check("meter_id tout de même traduit", 5, enrichis[0]['meter_id'])


def test_enrich_valeurs_nulles_normalisees():
    """`id_site` et `meter_ref` à NULL en base arrivent en None : normalisés en
    chaîne vide, pour que le regroupement par site ne crée pas une clé None
    distincte de la clé ''."""
    raw = [_ligne_meters(1, 10, 'dju', meter_ref=None)]
    enrichis = ar._enrich_meters(raw, {10: {'id': 10, 'id_site': None}})
    check("id_site None -> ''", '', enrichis[0]['id_site'])
    check("meter_ref None -> ''", '', enrichis[0]['meter_ref'])


# ---------------------------------------------------------------------------
# Typage des colonnes : _sample_value, _ensure_table, retype_text_columns_to.
#
# MODELS_COLS/RESULTS_COLS portent des NOMS DE TYPE SQL. create_table() attend
# l'inverse — des valeurs d'exemple dont il lit le type Python — et créait donc
# toutes ces colonnes en TEXT, 'INTEGER' étant une str (backend/KNOWN_ISSUES.md).
# ---------------------------------------------------------------------------

class _FauxSet:
    """Remplace `bdd.set()` : retient l'appel de réparation et rend un verdict.

    La réparation elle-même (quelles colonnes, quel DDL, quel échec) est testée
    là où elle vit — `Database/test_bdd_set.py`. Ici on vérifie seulement que
    `_ensure_table` la demande et en rend le résultat.
    """

    def __init__(self, verdict=([], [])):
        self.verdict = verdict
        self.appele_avec = None

    def retype_text_columns_to(self, column_types):
        self.appele_avec = column_types
        return self.verdict


class _FauxBdd:
    """Objet `database` factice, juste ce dont `_ensure_table` se sert."""

    def __init__(self, existe, colonnes=(), verdict=([], [])):
        self._existe = existe
        self._colonnes = list(colonnes)
        self.cree_avec = None
        self.colonnes_ajoutees = []
        self.faux_set = _FauxSet(verdict)

    def check(self):
        return self

    def exist(self):
        return self._existe

    def create_table(self, columns):
        self.cree_avec = columns

    def get_columns(self):
        return list(self._colonnes)

    def add_column(self, name, sql_type):
        self.colonnes_ajoutees.append((name, sql_type))

    def set(self):
        return self.faux_set


def test_sample_value_types_python_attendus_par_create_table():
    """create_table lit le TYPE PYTHON de la valeur : il faut donc un int pour
    une colonne entière, un float pour un flottant, un bool pour un booléen.
    `type(...) is int` et non isinstance : isinstance(False, int) est vrai."""
    check("INTEGER -> 0", True, type(ar._sample_value('INTEGER')) is int)
    check("BIGINT -> 0", True, type(ar._sample_value('BIGINT')) is int)
    check("FLOAT8 -> 0.0", True, type(ar._sample_value('FLOAT8')) is float)
    check("BOOLEAN -> False", True, type(ar._sample_value('BOOLEAN')) is bool)
    check("TIMESTAMP -> datetime", True,
          isinstance(ar._sample_value('TIMESTAMP'), datetime.datetime))
    check("VARCHAR(50) -> '' (textuel)", '', ar._sample_value('VARCHAR(50)'))
    check("TEXT -> ''", '', ar._sample_value('TEXT'))


def test_ensure_table_cree_avec_des_valeurs_et_jamais_des_noms_de_type():
    """Sur une table absente, create_table doit recevoir des valeurs d'exemple.
    Lui passer MODELS_COLS tel quel — ce que faisait l'ancienne version — créait
    toute la table en TEXT."""
    bdd = _FauxBdd(existe=False)
    converties, echecs = ar._ensure_table(bdd, ar.RESULTS_COLS)
    check("rien à réparer sur une table neuve", ([], []), (converties, echecs))
    check("mêmes colonnes que déclarées", set(ar.RESULTS_COLS), set(bdd.cree_avec))
    noms_de_type = [c for c, v in bdd.cree_avec.items()
                    if isinstance(v, str) and v.upper() in ar._SAMPLE_BY_SQL_TYPE]
    check("aucun nom de type passé comme valeur", [], noms_de_type)
    check("model_id reçoit un entier", True, type(bdd.cree_avec['model_id']) is int)
    check("actual_kwh reçoit un flottant", True, type(bdd.cree_avec['actual_kwh']) is float)


def test_ensure_table_ajoute_une_colonne_manquante_avec_le_nom_du_type():
    """add_column attend un NOM de type, à l'inverse de create_table. C'est
    l'erreur symétrique, celle que fait rp_degree_hours.py (`ADD COLUMN
    meter_id 0`, avalé par son try/except)."""
    bdd = _FauxBdd(existe=True, colonnes=['id', 'model_id'])
    ar._ensure_table(bdd, {'model_id': 'INTEGER', 'gain_kwh': 'FLOAT8'})
    check("seule la colonne absente est ajoutée", [('gain_kwh', 'FLOAT8')], bdd.colonnes_ajoutees)


def test_ensure_table_demande_la_reparation_et_rend_son_verdict():
    """Sur une table existante, _ensure_table délègue la réparation des colonnes
    TEXT et remonte son résultat tel quel — c'est lui que la vue transforme en
    500 SCHEMA_TYPES_NON_REPARES."""
    bdd = _FauxBdd(existe=True, colonnes=list(ar.RESULTS_COLS),
                   verdict=(['model_id'], ['work_year']))
    converties, echecs = ar._ensure_table(bdd, ar.RESULTS_COLS)
    check("réparation demandée sur les types déclarés", ar.RESULTS_COLS, bdd.faux_set.appele_avec)
    check("colonnes réparées rendues", ['model_id'], converties)
    check("échecs rendus", ['work_year'], echecs)


# ---------------------------------------------------------------------------
# _mois_de_reference — la période de référence au mois près
#
# Ce que ces tests protègent : le silence. Une sélection mensuelle mal formée
# qui serait avalée donnerait une période de référence différente de celle
# qu'on croit avoir choisie, et une pente que personne ne pourrait expliquer.
# ---------------------------------------------------------------------------

def test_mois_ref_absent_vaut_annees_entieres():
    """Pas de sélection mensuelle : le mapping est vide, et toutes les analyses
    d'avant cette fonctionnalité tombent exactement dans ce cas."""
    check("rien envoyé", ({}, None), ar._mois_de_reference(None, [2021, 2022]))
    check("objet vide", ({}, None), ar._mois_de_reference({}, [2021, 2022]))


def test_mois_ref_annee_entiere_absente_du_mapping():
    """Douze mois cochés ne sont pas une restriction : l'année n'est pas citée,
    et le serveur la traitera comme avant."""
    mapping, erreur = ar._mois_de_reference({'2022': list(range(1, 13))}, [2022])
    check("aucune restriction retenue", ({}, None), (mapping, erreur))


def test_mois_ref_annee_partielle_triee():
    mapping, erreur = ar._mois_de_reference({'2022': [12, 1, 10, 1]}, [2021, 2022])
    check("mois triés et dédoublonnés", ({2022: (1, 10, 12)}, None), (mapping, erreur))


def test_mois_ref_annee_hors_reference_ignoree():
    """Une année qui n'est pas de référence ne désigne aucune période : elle est
    ignorée plutôt que refusée, l'écran pouvant garder un reste de sélection."""
    mapping, erreur = ar._mois_de_reference({'2019': [1, 2]}, [2022])
    check("année étrangère ignorée", ({}, None), (mapping, erreur))


def test_mois_ref_liste_vide_refusee():
    """Zéro mois pour une année de référence : la période serait vide. On refuse
    plutôt que de deviner."""
    _, erreur = ar._mois_de_reference({'2022': []}, [2022])
    check("liste vide refusée", 'EMPTY_REF_MONTHS', erreur)


def test_mois_ref_valeurs_illisibles_refusees():
    for brut in ({'2022': [0, 13]}, {'2022': ['mars']}, {'2022': 'janvier'}, {'bof': [1]}, [2022]):
        _, erreur = ar._mois_de_reference(brut, [2022])
        check(f"refus de {brut!r}", 'INVALID_REF_MONTHS', erreur)


# ---------------------------------------------------------------------------
# La purge — un compteur, un modèle automatique, ses seules années
#
# Ce que ces tests protègent : les suppressions, et leur PORTÉE. Les deux
# défauts corrigés étaient des suppressions trop étroites — une suppression
# bornée aux années du passage, et aucune suppression du tout pour les modèles
# qu'un essai abandonné laissait derrière lui. Dans les deux cas, des résultats
# périmés restaient en base, étaient relus, affichés, et sommés dans le gain
# global avec les coefficients d'un autre calcul.
#
# Les deux fonctions ne sont pas pures, mais tout ce qu'on veut vérifier est
# l'ensemble des suppressions demandées, leur ordre, et ce qui est épargné.
# ---------------------------------------------------------------------------

class _FauxJournal:
    """Table factice qui retient ses suppressions au lieu de les exécuter."""

    def __init__(self, rows=(), echec_lecture=False, ids_en_echec=(), journal=None):
        self.rows = [dict(r) for r in rows]
        self.echec_lecture = echec_lecture
        self.ids_en_echec = set(ids_en_echec)
        # Un journal partagé entre deux fausses tables rend leur ORDRE
        # observable, ce que deux journaux séparés perdraient.
        self.journal = journal if journal is not None else []

    def get_rows_where(self, conditions):
        if self.echec_lecture:
            raise Exception('operator does not exist: text = integer')
        return [r for r in self.rows
                if all(r.get(col) == val for col, op, val in conditions if op == '=')]

    def delete_rows_where(self, conditions):
        self.journal.append(('delete_rows_where', conditions))

    def delete_row(self, row_id):
        if row_id in self.ids_en_echec:
            raise Exception(f'ligne {row_id} verrouillée')
        self.journal.append(('delete_row', row_id))


def test_modeles_automatiques_ecarte_les_consignes_manuelles():
    """Une consigne manuelle n'est pas un calcul : l'analyse ne la purge jamais,
    et c'est ici qu'elle est mise de côté."""
    bdd = _FauxJournal(rows=[
        {'id': 1, 'meter_id': 7, 'is_manual': True},
        {'id': 2, 'meter_id': 7, 'is_manual': False},
        {'id': 3, 'meter_id': 7, 'is_manual': None},   # colonne jamais écrite
        {'id': 4, 'meter_id': 8, 'is_manual': False},  # autre compteur
    ])
    autos, lus = ar._modeles_automatiques(bdd, 7)
    check("lecture réussie", True, lus)
    check("seuls les automatiques de CE compteur", [2, 3], [r['id'] for r in autos])


def test_modeles_automatiques_lecture_en_echec_se_distingue_du_vide():
    """Rendre « aucun modèle » sur un échec de lecture ferait écrire un modèle de
    plus à chaque passage sans jamais en purger un seul. La vue doit pouvoir
    faire la différence et le dire (avertissement MODELES_NON_RELUS)."""
    check("échec signalé", ([], False),
          ar._modeles_automatiques(_FauxJournal(echec_lecture=True), 7))


def test_modeles_automatiques_sans_compteur_ne_cherche_rien():
    """Sans identifiant, la condition deviendrait `meter_id = NULL` : elle
    ramasserait des lignes étrangères, qu'on effacerait ensuite."""
    check("meter_id 0", ([], False), ar._modeles_automatiques(_FauxJournal(), 0))
    check("meter_id None", ([], False), ar._modeles_automatiques(_FauxJournal(), None))


def test_purge_resultats_du_modele_ne_borne_plus_les_annees():
    """LE test du premier défaut. La suppression portait sur
    `model_id = … AND work_year IN (années du passage)` : un essai mené sur 2023
    laissait ses douze lignes sous ce même modèle, et elles revenaient dans le
    gain global à chaque passage suivant. Elle ne porte plus que sur le modèle."""
    bdd = _FauxJournal()
    ar._purger_resultats_du_modele(bdd, 42)
    check("une seule suppression", 1, len(bdd.journal))
    geste, conditions = bdd.journal[0]
    check("suppression de lignes", 'delete_rows_where', geste)
    check("le modèle seul, sans borne d'année", [['model_id', '=', 42]], conditions)


def test_purge_modeles_perimes_garde_celui_du_passage():
    bdd_models = _FauxJournal()
    bdd_results = _FauxJournal()
    nb, erreurs = ar._purger_modeles_perimes(
        bdd_models, bdd_results, 9, [{'id': 5}, {'id': 9}, {'id': 12}])
    check("deux modèles périmés", 2, nb)
    check("aucune erreur", [], erreurs)
    check("le modèle du passage survit", [('delete_row', 5), ('delete_row', 12)],
          bdd_models.journal)
    check("et leurs résultats partent avec eux",
          [('delete_rows_where', [['model_id', '=', 5]]),
           ('delete_rows_where', [['model_id', '=', 12]])], bdd_results.journal)


def test_purge_modeles_perimes_resultats_avant_le_modele():
    """L'ordre n'est pas indifférent : un modèle effacé avant ses résultats
    laisserait des lignes que plus aucun modèle ne désigne — invisibles à la vue,
    qui filtre sur les modèles connus, et qu'aucun passage ne purgerait jamais."""
    partage = []
    nb, _ = ar._purger_modeles_perimes(
        _FauxJournal(journal=partage), _FauxJournal(journal=partage), 9,
        [{'id': 5}, {'id': 9}])
    check("un seul périmé", 1, nb)
    check("résultats puis modèle",
          [('delete_rows_where', [['model_id', '=', 5]]), ('delete_row', 5)], partage)


def test_purge_modeles_perimes_un_echec_n_arrete_pas_les_autres():
    """Une suppression refusée ne doit pas faire renoncer aux suivantes, ni
    passer sous silence : c'est ce modèle-là qui continuera d'ouvrir une colonne
    d'année, et l'avertissement PURGE_INCOMPLETE le nomme."""
    bdd_models = _FauxJournal(ids_en_echec=[5])
    bdd_results = _FauxJournal()
    nb, erreurs = ar._purger_modeles_perimes(
        bdd_models, bdd_results, 9, [{'id': 5}, {'id': 12}])
    check("seul le second est compté", 1, nb)
    check("un échec rapporté", 1, len(erreurs))
    check("et le modèle y est nommé", True, 'modèle 5' in erreurs[0])
    check("le second est bien parti", [('delete_row', 12)], bdd_models.journal)


if __name__ == "__main__":
    test_pearson_correlation_parfaite_positive()
    test_pearson_correlation_parfaite_negative()
    test_pearson_nul_par_construction_symetrique()
    test_pearson_sous_effectif_minimal()
    test_regression_ajustement_parfait()
    test_regression_x_constant_cas_degenere()
    test_regression_un_seul_point()
    test_regression_aucun_point()
    test_regression_bruit_orthogonal_r2_non_unitaire()
    test_scenario_saison_de_chauffage_theorique_et_gain()
    test_enrich_traduit_id_en_meter_id()
    test_enrich_site_lu_sur_inputs_deux_sites_ne_se_confondent_pas()
    test_enrich_bat_id_absent_de_inputs()
    test_enrich_valeurs_nulles_normalisees()
    test_sample_value_types_python_attendus_par_create_table()
    test_ensure_table_cree_avec_des_valeurs_et_jamais_des_noms_de_type()
    test_ensure_table_ajoute_une_colonne_manquante_avec_le_nom_du_type()
    test_ensure_table_demande_la_reparation_et_rend_son_verdict()
    test_mois_ref_absent_vaut_annees_entieres()
    test_mois_ref_annee_entiere_absente_du_mapping()
    test_mois_ref_annee_partielle_triee()
    test_mois_ref_annee_hors_reference_ignoree()
    test_mois_ref_liste_vide_refusee()
    test_mois_ref_valeurs_illisibles_refusees()
    test_modeles_automatiques_ecarte_les_consignes_manuelles()
    test_modeles_automatiques_lecture_en_echec_se_distingue_du_vide()
    test_modeles_automatiques_sans_compteur_ne_cherche_rien()
    test_purge_resultats_du_modele_ne_borne_plus_les_annees()
    test_purge_modeles_perimes_garde_celui_du_passage()
    test_purge_modeles_perimes_resultats_avant_le_modele()
    test_purge_modeles_perimes_un_echec_n_arrete_pas_les_autres()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
