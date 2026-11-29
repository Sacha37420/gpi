# Phase 1 — Gains rapides indépendants du moteur de formules

**Statut : Phase 1 close (2026-08-04).** Réf. `to_do_calculate.md` — Phase 1. Les 4
correctifs prévus ont été implémentés, vérifiés individuellement (résultats
identiques à l'ancien code) et mesurés séparément, comme demandé.

**Vérification finale (non-régression du moteur de calcul)** : après application des
4 correctifs, `calculateForce` rejoué sur `bench_small` (100 bâtiments, 9 kinds)
donne **0 divergence** avec le golden dataset de la Phase 0 — les correctifs Phase 1
ne touchent pas au comportement du moteur de calcul ABCD lui-même.

## Méthode de mesure (commune aux 4 correctifs)

Chaque correctif est mesuré isolément (pas de mesure groupée) : `time.perf_counter()`
autour de l'opération, requêtes SQL comptées via `len(django.db.connection.queries)`
(`reset_queries()` avant chaque mesure, nécessite `settings.DEBUG=True`). Sauf mention
contraire, "AVANT"/"APRès" sont mesurés sur le code réellement présent dans le dépôt
avant/après le correctif (via `git stash` pour rejouer l'ancien code à l'identique),
sur les mêmes données. Chaque correctif est aussi vérifié pour non-régression :
comparaison bit-à-bit (ou ensembliste quand l'ordre n'est pas garanti) de la sortie/
l'état DB avant vs après.

## Correctif 1 — `value_resume.py` (`calculate_statistics_for_dataset`)

**Problème** : boucle `for building_id in filtered_ids: bats.getValueForId(...)` —
une requête SQL par (bâtiment × paramètre).

**Fix** : `Bats.getValuesForIds(ids, name)` (nouvelle méthode, `batiments.py`) — une
seule requête `SELECT id, "col" FROM table WHERE id = ANY(%s)` par (paramètre ×
jeu de filtres), au lieu d'une par bâtiment. `getValueForId` (méthode existante,
utilisée ailleurs) n'est pas modifiée.

**Vérification** : sortie JSON complète (`calculate_statistics_for_dataset`, 4
paramètres, no_filter) comparée avant/après sur `bench_medium` (5000 bâtiments) —
**identique bit-à-bit**.

**Mesure** (bench_medium, 5000 bâtiments, 4 paramètres, sans filtre) :

| | Temps | Requêtes SQL |
|---|---:|---:|
| Avant | 52.26 s | 9 000 |
| Après | 0.22 s | 16 |
| **Gain** | **≈240x** | **≈563x** |

Validé également à 50 000 bâtiments (`bench_large`, colonnes inputs uniquement,
indicators non calculées à ce palier) : 3.15 s pour 2 paramètres, 16 requêtes —
confirme l'objectif du document ("rapide même sur 100 000+ lignes"). Le retrait
du mode `performance_mode`/sampling, initialement différé à la Phase 4, a été
fait (cf. `PHASE4_REPORT.md` §2) : cette mesure plus la confirmation directe de
l'utilisateur que l'échantillonnage était devenu superflu ont justifié la
suppression, sans repasser par une mesure formelle supplémentaire à ce moment-là.

## Correctif 2a — `rp_analysis_run.py` (résultats mensuels)

**Problème** : `bdd_results.add_row({...})` un par (année × mois) dans une boucle
imbriquée ; `_delete_results_for_model_years` supprimait aussi ligne par ligne
(`get_rows_where` + `delete_row` en boucle).

**Fix** : accumulation en liste puis un seul `upsert_multiple_rows` par compteur
(IDs générés depuis `MAX(id)+1`, cf. `next_result_id`) ; suppression remplacée par
un seul `delete_rows_where([['model_id','='...],['work_year','IN',tuple(...)]])`.

**Vérification** : contenu DB (hors colonne `id`, générée différemment mais sans
incidence) identique bit-à-bit pour l'insertion ; ensemble des lignes restantes
identique pour la suppression. Testé via tables temporaires dédiées (le module n'a
pas encore de jeu de données `meters`/`readings` réel dans cet environnement).

**Découverte annexe (hors périmètre, signalée, non corrigée)** : `_ensure_table()`
passe des dict `{'model_id': 'INTEGER', ...}` à `create_table()`, qui déduit le type
SQL du *type Python de la valeur* (ici toujours `str`, donc toutes les colonnes sont
créées en `TEXT`, jamais `INTEGER`/`BOOLEAN`/`TIMESTAMP`). Conséquence : toute
comparaison typée (`model_id = <int>`, `is_manual = True`) sur une table `models`/
`results` fraîchement créée lève `operator does not exist: text = integer`. Bug
préexistant, confirmé en isolant l'ancien code dans un test — **probablement déjà
cassant en usage réel** dès qu'un nouveau groupe utilise cet endpoint. Corriger
`create_table`/`_ensure_table` est hors périmètre Phase 1 (impact large sur tout le
code utilisant ce pattern) — à traiter comme décision séparée.

**Mesure** (~80 compteurs × 2 ans × 12 mois = 1920 lignes, table de test dédiée) :

| | Temps | Requêtes SQL |
|---|---:|---:|
| Avant | 20.62 s | ≥9 000 (plafond de logging Django atteint) |
| Après | 0.12 s | 14 |
| **Gain** | **≈169x** | **≥643x** |

## Correctif 2b — `bat_process_all.py` / `Bats.add_line`

**Problème** : `bats.add_line(row_data, auto_calculate=False)` appelé une fois par
ligne importée — chaque appel fait un `SELECT` (existence) + un `INSERT` ou
`UPDATE` séparé.

**Fix** : nouvelle méthode `Bats.add_lines_batch(rows_list)` — une seule lecture
complète de la table `inputs` (`get_all_rows()`), répartition create/update en
mémoire, puis un `upsert_multiple_rows` groupé (créations) et un
`update_multiple_rows` groupé (mises à jour) par sous-groupe de colonnes
identiques. `add_line()` n'est pas modifiée (toujours utilisée par `set_value`).

**Garde-fou de fidélité** : deux lignes du même lot partageant les mêmes
identifiants (doublon dans le fichier importé) sont explicitement exclues du chemin
batché et traitées via l'`add_line()` d'origine inchangée, pour ne jamais diverger
du comportement séquentiel (où la 2e ligne verrait la création faite par la 1re).
Bug détecté et corrigé en cours de route : les créations par lot utilisant des ID
explicites ne faisaient pas avancer la séquence `SERIAL` sous-jacente, provoquant
une collision de clé primaire si une ligne du chemin de repli s'insérait juste après
— corrigé par un `setval()` explicite après chaque lot de créations.

**Vérification** : testé avec créations, mises à jour, doublon intra-lot, et
colonnes hétérogènes entre lignes simultanément — statuts/opérations et état final
de la table `inputs` (valeurs métier par bâtiment) **identiques** à l'exécution
séquentielle d'origine.

**Mesure** (500 lignes importées, création, colonnes uniformes) :

| | Temps | Requêtes SQL |
|---|---:|---:|
| Avant | 11.87 s | 7 500 |
| Après | 0.09 s | 15 |
| **Gain** | **≈132x** | **≈500x** |

## Correctif 3 — `IPMVP/linear_regression_model.py`

**Contexte** : `grep` ne trouve aucun appelant de `LinearRegressionModel` ailleurs
dans le dépôt — module non branché à un endpoint à ce jour. Corrigé et vérifié
quand même (prêt pour son futur branchement), risque de régression nul sur du code
en production.

**Problème** : `load_data()` chargeait toute la table (`get_rows_where([])`) puis
filtrait en Python (dates + bat_id).

**Fix** : `WHERE datedebut BETWEEN ... AND datefin BETWEEN ...` poussé en SQL
(`get_rows_where(date_conditions)`). Le filtre `bat_id` reste en Python (sur
l'ensemble déjà réduit par la plage de dates) : l'original compare
`str(batid_val) == str(bat_id)`, tolérant aux types — un `WHERE batid = %s` SQL ne
reproduirait pas cette tolérance de façon fiable si colonne et paramètre n'ont pas
le même type (cf. bug de typage découvert au Correctif 2a). `total_rows` (utilisé
uniquement dans le message d'erreur "aucune donnée") est désormais calculé à la
demande (`COUNT(*)`) plutôt qu'à chaque appel, pour ne pas ajouter de requête sur
le chemin nominal.

**Vérification** : jeu de lignes sélectionnées identique avant/après (mêmes IDs) ;
chemin d'erreur (aucune donnée) testé — message avec `total_rows` correct.

**Mesure** (table de test, dates ISO en TEXT, filtre sur une période représentant
0.5-0.8% des lignes) :

| Taille table | Avant | Après | Gain |
|---:|---:|---:|---:|
| 50 000 lignes | 0.138 s | 0.044 s | 3.1x |
| 300 000 lignes | 0.639 s | 0.145 s | 4.4x |

Le gain croît avec la taille de la table (l'ancien code scale avec le nombre total
de lignes, le nouveau avec le nombre de lignes filtrées) — plus significatif que ces
chiffres ne le suggèrent sur une vraie table de relevés IPMVP, généralement bien
plus grande que 300k lignes sur plusieurs années/plusieurs bâtiments.

## Correctif 4 — Cache `information_schema` (N+1 de schéma)

**Problème** : `BDD_check.exist()` et `BDD_get.get_columns()`/`get_column_type()`/
`get_column_types()` requêtent `information_schema` à chaque appel — appelés à
quasiment chaque `add_row`/`update_row`/`get_rows_where`/`upsert_multiple_rows`.

**Fix** (stratégie validée avec l'utilisateur : cache par requête HTTP + invalidation
explicite) :
- Nouveau module `BDD_schema_cache.py` : cache thread-local `{(schema,table):
  {exists, columns, column_types}}`.
- `BDDCheck.exist()` et `BDDGet.get_columns()/get_column_type()/get_column_types()`
  consultent le cache avant de requêter.
- Invalidation explicite dans `BDDSet.create_table()`, `add_column()`,
  `_alter_column()` (couvre aussi `_promote_column_if_needed`, qui appelle
  `_alter_column`).
- Invalidation également ajoutée aux 4 endroits du code qui font un `DROP TABLE`
  brut hors de la couche `BDD_set.py` (`bat_cleanup_import.py`,
  `rp_import_cleanup.py`, `map_add.py`, `admin_delete_tables_by_prefix.py`) —
  sans quoi une table supprimée puis recréée avec un schéma différent aurait pu
  lire un schéma périmé.
- `SchemaCacheMiddleware` (nouveau, `cadriciel/api/middleware.py`, enregistré dans
  `settings.py` avant `CurrentUserMiddleware`) vide le cache au début de chaque
  requête HTTP — borne le risque de schéma périmé si un *autre* worker/process a
  modifié une table entre-temps (le cache en mémoire d'un process ne peut pas voir
  les écritures d'un autre process ; RAZ à chaque requête limite la fenêtre de
  désynchronisation possible à "au pire, aussi vieux que le début de la requête
  courante"). Pour les scripts autonomes (hors cycle requête HTTP, ex.
  `bench_calculate.py`), le cache vit pour la durée du process — correct tant que
  l'invalidation explicite est exhaustive, sans la protection additionnelle du
  middleware.

**Vérification** :
- `exist()`/`get_columns()` : 2e appel consécutif sans requête SQL supplémentaire.
- `add_column()` puis `get_columns()` : nouvelle colonne immédiatement visible (pas
  de cache périmé après une mutation).
- `clear_all()` (= comportement du middleware) : force bien une requête fraîche.
- **Non-régression du moteur de calcul** : `calculateForce` rejoué sur
  `bench_small` avec les 4 correctifs actifs → 0 divergence vs golden dataset
  Phase 0 (cf. en tête de ce rapport).

**Mesure** (50 `add_row` successifs sur une même table, scénario représentatif d'un
import ou d'écritures répétées) :

| | Temps | Requêtes SQL |
|---|---:|---:|
| Avant (cache froid à chaque appel) | 0.41 s | 250 |
| Après | 0.07 s | 103 |
| **Gain** | **≈5.7x** | **≈2.4x** |

Gain plus modeste que les correctifs 1-3 (attendu : ce correctif optimise la
résolution de schéma, pas le volume de lignes transférées) mais bénéficie à
*tout* le code passant par la couche `BDD_*`, y compris `calculateForce` et les
3 correctifs précédents.

## Synthèse

| Correctif | Gain temps | Gain requêtes | Vérifié identique |
|---|---:|---:|---|
| 1. value_resume.py | 240x | 563x | Oui (bit-à-bit) |
| 2a. rp_analysis_run.py | 169x | ≥643x | Oui (bit-à-bit) |
| 2b. bat_process_all.py | 132x | 500x | Oui (cas limites inclus) |
| 3. linear_regression_model.py | 3-4x (croît avec N) | 1x | Oui (module non branché) |
| 4. cache schéma | 5.7x | 2.4x | Oui + non-régression moteur de calcul |

**Découverte à arbitrer séparément** : bug de typage préexistant dans
`rp_analysis_run.py::_ensure_table` (cf. Correctif 2a) — probablement bloquant en
usage réel, non corrigé ici (hors périmètre).

## Fichiers modifiés

- `backend/pyabcd/api/v1/batiments/batiments.py` (+`getValuesForIds`,
  `add_lines_batch`, `_resolve_add_line_conditions`, `_row_matches_conditions`)
- `backend/pyabcd/api/v1/endpoints/values/value_resume.py`
- `backend/pyabcd/api/v1/endpoints/real_performances/rp_analysis_run.py`
- `backend/pyabcd/api/v1/endpoints/buildings/bat_process_all.py`
- `backend/pyabcd/api/v1/IPMVP/linear_regression_model.py`
- `backend/pyabcd/api/v1/Database/BDD_schema_cache.py` (nouveau)
- `backend/pyabcd/api/v1/Database/BDD_check.py`, `BDD_get.py`, `BDD_set.py`
- `backend/pyabcd/cadriciel/api/middleware.py` (+`SchemaCacheMiddleware`)
- `backend/pyabcd/settings.py` (enregistrement du middleware)
- `backend/pyabcd/api/v1/endpoints/buildings/bat_cleanup_import.py`,
  `real_performances/rp_import_cleanup.py`, `maps/map_add.py`,
  `files/admin_delete_tables_by_prefix.py` (invalidation cache sur DROP TABLE)
