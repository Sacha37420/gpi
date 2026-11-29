# Known issues

## `create_table()` ignore le type SQL demandé quand on lui passe un dict de
## chaînes "type" plutôt qu'un dict de valeurs d'exemple — colonnes créées en
## `TEXT` au lieu du type voulu

**Découvert** : 2026-08-04, en marge de la Phase 1 de `to_do_calculate.md`
(migration du moteur de calcul ABCD), en écrivant un test de non-régression pour
le batching des écritures de `rp_analysis_run.py`.

**Sévérité** : probablement bloquant en usage réel dès qu'un nouveau groupe
utilise `POST /rp/analysis/run` (ou tout autre code suivant le même pattern) pour
la première fois — voir reproduction ci-dessous.

**Statut** : la prédiction s'est vérifiée le 2026-10-23 en production
(`operator does not exist: text = integer` sur
`DELETE ... WHERE model_id = 9`, table `batconso8analysis_results`). Corrigé le
2026-10-24 **côté appelant seulement** — voir « Correction » en fin de document.
`create_table()` garde son piège intact pour tout futur appelant.

### Root cause

`BDDSet.create_table(columns: dict)` (`backend/pyabcd/api/v1/Database/BDD_set.py`,
méthode `create_table`) déduit le type SQL de chaque colonne du **type Python de
la valeur** du dict, pas de son contenu :

```python
def create_table(self, columns: dict):
    for x in columns:
        val = columns[x]
        if isinstance(val, bool):   cols += f"{x} BOOLEAN,"
        elif isinstance(val, int):  cols += f"{x} BIGINT,"
        elif isinstance(val, float):cols += f"{x} DOUBLE PRECISION,"
        elif isinstance(val, str):  cols += f"{x} TEXT,"   # <-- toute chaîne devient TEXT
        ...
```

Cette méthode est conçue pour recevoir un dict de **valeurs d'exemple**
(`{'nom': 'abc', 'actif': True}` → `nom TEXT, actif BOOLEAN`), documenté ainsi dans
sa propre docstring. Mais `rp_analysis_run.py::_ensure_table()` lui passe un dict
de **chaînes décrivant le type SQL voulu** :

```python
MODELS_COLS = {'meter_id': 'INTEGER', 'slope': 'FLOAT8', 'is_manual': 'BOOLEAN', ...}
RESULTS_COLS = {'model_id': 'INTEGER', 'actual_kwh': 'FLOAT8', ...}
...
def _ensure_table(bdd, cols):
    if not bdd.check().exist():
        bdd.create_table(cols)   # <-- cols = MODELS_COLS/RESULTS_COLS, valeurs = chaînes 'INTEGER'/'FLOAT8'/...
```

Puisque `'INTEGER'` est une `str`, **toutes les colonnes de `models`/`results`
sont créées en `TEXT`** à la première utilisation d'un groupe, quel que soit le
type déclaré dans `MODELS_COLS`/`RESULTS_COLS`.

### Reproduction

```python
from pyabcd.api.v1.Database.BDD import database
db = database("some_new_table")
db.set().create_table({"meter_id": "INTEGER", "slope": "FLOAT8"})
print(db.get().get_column_types())
# {'meter_id': 'TEXT', 'slope': 'TEXT'}  <- attendu: INTEGER / FLOAT8 (ou BIGINT/DOUBLE PRECISION)
```

Conséquence concrète dans `rp_analysis_run.py` : toute comparaison typée sur ces
colonnes fraîchement créées échoue au niveau SQL, par exemple
`bdd_models.get_rows_where([['is_manual', '=', True]])` (colonne `is_manual` créée
en `TEXT`, comparée à un booléen Python) lève :

```
psycopg2.errors.UndefinedFunction: operator does not exist: text = boolean
```

Confirmé en isolant l'ancien code de `_delete_results_for_model_years()` dans un
test dédié (`operator does not exist: text = integer` sur `model_id = <int>`) —
voir `.doc/documentation_technique/historique/PHASE1_REPORT.md`, section "Correctif 2a".

> Cette fonction s'appelle `_purger_resultats_du_modele()` depuis qu'elle a perdu
> sa borne sur les années de travail : elle ne supprimait que les années du
> passage en cours, et les résultats des essais abandonnés restaient en base.

### Impact / autres appelants concernés

`_ensure_table()` n'existe que dans `rp_analysis_run.py` à ce jour (recherche
`grep -rn "_ensure_table" backend/pyabcd`), donc l'impact direct est limité à cet
endpoint (`POST /rp/analysis/run`). Mais **tout futur code qui réutiliserait
`create_table()` avec un dict de types plutôt que de valeurs d'exemple** tombera
dans le même piège — vaut la peine de vérifier au moment du fix si d'autres
endpoints suivent un pattern similaire.

### Correction (2026-10-24) — option 1, plus la réparation des tables existantes

L'option 1 ci-dessous a été retenue : `rp_analysis_run.py::_ensure_table()`
traduit désormais ses noms de types en valeurs d'exemple (`_SAMPLE_BY_SQL_TYPE`
et `_sample_value()`) avant d'appeler `create_table()`. `MODELS_COLS` et
`RESULTS_COLS` gardent les **noms de types** : c'est la forme qu'attendent
`add_column(col, 'INTEGER')` et `upsert_multiple_rows(column_types=...)`, soit
deux des trois usages de ces dicts. `create_table()` est le seul à vouloir
l'inverse, et c'est lui qu'on adapte.

Corriger la création ne suffisait pas : les tables déjà nées en TEXT ne se
seraient réparées par aucun chemin. D'où `BDDSet.retype_text_columns_to()`
(`BDD_set.py`), contrepartie de `widen_columns_to()` : elle ne touche QUE les
colonnes dont le type courant est TEXT et dont le type voulu ne l'est pas,
convertit par `NULLIF(btrim(col), '')::TYPE` (une chaîne vide ferait échouer
l'ALTER entier), n'accepte que des noms de types d'une liste fermée (le nom part
tel quel dans le DDL) et rend `(converties, echecs)` plutôt que d'avaler un
échec. `_ensure_table()` l'appelle sur une table existante, la vue répond
`500 SCHEMA_TYPES_NON_REPARES` en nommant les colonnes si une conversion a
échoué, et rend `schema_repare` dans la réponse sinon.

**Ce qui n'est pas corrigé** :
1. `create_table()` est inchangé : tout futur appelant qui lui passera un dict de
   noms de types retombera dans le piège. L'option 2 (accepter les deux formes)
   reste ouverte, à valider contre tous les appelants existants
   (`grep -rn "\.create_table(" backend/pyabcd`).
2. Le défaut symétrique de `rp_degree_hours.py::_ensure_table()` : ses
   `_DH_RESULTS_COLS` sont des valeurs d'exemple — donc `create_table()` est
   correct — mais la branche « colonne manquante » appelle
   `add_column(col, cols[col])`, soit `ADD COLUMN meter_id 0` : un `ALTER TABLE`
   syntaxiquement faux, avalé par le `try/except` qui l'entoure. Sans effet tant
   que `_DH_RESULTS_COLS` ne change pas, puisque la table naît complète ;
   silencieusement cassé le jour où une colonne s'y ajoute.
