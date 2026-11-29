# Phase 0 — Rapport de baseline (mesures + golden dataset)

**Statut : Phase 0 close (2026-08-04).** Réf. `to_do_calculate.md` — Phase 0. Ce
rapport est le livrable de baseline cité par toutes les phases suivantes.

- Commit de référence du moteur mesuré : `a4b75bac1a2e4323f19b020d1ff9e976a6e8e3e8`
- Base : devbox Postgres du projet (schéma `pyabcd`), 2288 lignes `datas`, 57 lignes
  `indicators`, 9 `kind` — conforme à l'état des lieux du document.
- Scripts : `backend/pyabcd/scripts/bench_seed_synthetic.py` (seeding),
  `backend/pyabcd/scripts/bench_calculate.py` (mesure + golden dataset).

## 1. Pourquoi des groupes synthétiques

La base de dev ne contenait que 2 groupes `usergroup` exploitables au moment de la
mesure : `battestal3` (20 bâtiments, réel, utilisé par une collègue) et
`battestmistral4` (0 bâtiment). Un jeu de tables orphelines `batgennevilliers1*`
(88 bâtiments réels, colonnes/types réels, déjà calculées) existait mais n'était
rattaché à aucun `group_id`.

Décision validée avec l'utilisateur (2026-08-04) :
- ne jamais appeler `calculateForce` (écriture réelle, upsert) sur un groupe
  d'utilisateur réel (`battestal3`/`battestmistral4`) ;
- créer 3 groupes dédiés `bench_small` / `bench_medium` / `bench_large`, dont les
  `inputs` sont dupliqués par **cyclage déterministe** (pas de tirage aléatoire) sur
  les 88 bâtiments réels de `batgennevilliers1inputs` (mêmes colonnes, mêmes types,
  mêmes formules réelles — seules les tailles de population sont synthétiques).

| Groupe | group_id | tablename | Bâtiments |
|---|---|---|---|
| bench_small | 5 | batbenchsmall5 | 100 |
| bench_medium | 6 | batbenchmedium6 | 5000 |
| bench_large | 7 | batbenchlarge7 | 50000 (seedé, calcul complet non exécuté — cf. §4) |

## 2. Méthode de mesure

Point d'entrée mesuré : `calculateForce(kind_id, bat_ids, group_id)`
(`backend/pyabcd/api/v1/endpoints/calculations/calculation_calculate.py:44`), appelé
directement (sans passer par la vue HTTP/auth), exactement comme le fait
`calculation_calculate.calculate()` en production.

- **Temps** : `time.perf_counter()` autour de l'appel.
- **Requêtes SQL** : `len(django.db.connection.queries)` avant/après
  (`reset_queries()` avant chaque appel) — nécessite `settings.DEBUG=True`, vérifié
  actif dans cet environnement.
- **Mémoire Python** : pic `tracemalloc.get_traced_memory()` pendant l'appel (mémoire
  allouée par l'interpréteur Python, pas la RSS totale du process).
- **Temps par kind** (`bench_small` uniquement, cf. §5) : 9 appels séparés
  `calculateForce(kind_id=k, ...)`, chacun rechargeant les inputs depuis zéro
  (comportement réel de la fonction) — donc structurellement plus coûteux en cumulé
  que l'appel combiné `kind_id=-1` qui charge les inputs une fois puis boucle en
  interne sur les 9 kinds. Les deux chiffres sont gardés séparés et étiquetés.

## 3. Résultats mesurés

| Groupe | Bâtiments | Temps (combiné, 9 kinds) | s/bâtiment | Requêtes SQL | Pic mémoire Python |
|---|---:|---:|---:|---:|---:|
| bench_small | 100 | 101.84 s | 1.0184 | 800 | 32.3 MB |
| bench_medium | 5000 | 4912.25 s (**81.9 min**) | 0.9825 | 800 | 1520.0 MB |

Observations clés :

1. **Le nombre de requêtes SQL est strictement constant (800) entre 100 et 5000
   bâtiments.** Il dépend du nombre de kinds/colonnes traitées, pas du nombre de
   bâtiments — confirme le diagnostic du document : ce n'est *pas* un problème de
   requêtes lentes ou N+1, la couche SQL est déjà correctement batchée (une lecture
   groupée des inputs + un `upsert_multiple_rows` par kind). Le goulot est 100 %
   côté calcul Python.
2. **Scaling quasi parfaitement linéaire en nombre de bâtiments** : 1.0184 s/bâtiment
   à 100, 0.9825 s/bâtiment à 5000 (écart ~3.5 %, dans le bruit de mesure). Cohérent
   avec l'architecture : chaque bâtiment relance un `copy.deepcopy()` +
   point-fixe indépendant (`basic_extraction.py` `__calculate`,
   `ExcelCalculator.calculate()`), sans effet de bord entre bâtiments.
3. **Mémoire également linéaire** (~0.30–0.32 MB/bâtiment) : `calculateForce`
   accumule `calculated_values` (tous les indicateurs de tous les bâtiments de tous
   les kinds) en mémoire avant d'écrire — à 50 000 bâtiments, extrapolé à
   **~15 Go**, un risque réel d'OOM en production indépendant du problème de
   vitesse.
4. **Répartition du temps par kind très inégale** (mesuré sur bench_small, 9 appels
   séparés) :

   | kind_id | nom | temps | % du total (par-kind) |
   |---:|---|---:|---:|
   | 1 | Canicule | 52.32 s | 53.6 % |
   | 7 | RGA | 11.96 s | 12.2 % |
   | 2 | Carbone | 6.46 s | 6.6 % |
   | 9 | Biodiversité | 5.49 s | 5.6 % |
   | 6 | Inondation ruissellement | 5.12 s | 5.2 % |
   | 5 | Inondation débordement | 4.78 s | 4.9 % |
   | 3 | Consommations | 5.49 s | 5.6 % |
   | 4 | Fortes pluies | 3.82 s | 3.9 % |
   | 8 | Administrative | 2.24 s | 2.3 % |

   Le kind Canicule (id=1) représente à lui seul plus de la moitié du temps de
   calcul — probablement les chaînes de dépendances profondes / VLOOKUP mentionnées
   dans l'état des lieux du document. **À prioriser en premier pour la Phase 2**
   (le compilateur SQL, si migré kind par kind comme prévu Phase 3, apporterait le
   gain le plus visible en commençant par Canicule).

5. **0 échec, 0 divergence** sur les deux runs (100 % de succès bâtiment×kind).

## 4. Palier "grand" (~50 000) — mesure réelle vs extrapolation

Le groupe `bench_large` (50 000 bâtiments) est **seedé** (table `inputs` peuplée),
mais `calculateForce` n'a **pas** été exécuté dessus : à partir des deux points de
mesure réels ci-dessus, un run complet (9 kinds × 50 000 bâtiments) est estimé à
**~49 100 s ≈ 13.6 heures**, avec un risque concret d'OOM (~15 Go de pic mémoire
Python estimé) qui pourrait faire échouer le run avant la fin.

Extrapolation détaillée (linéaire, taux du point à 5000 bâtiments, le plus fiable
statistiquement) :
- Temps : 50 000 × 0.9825 s/bâtiment ≈ 49 123 s ≈ 818.7 min ≈ **13.6 h**
- Mémoire pic Python : 50 000 × 0.304 MB/bâtiment ≈ **15 200 MB (~14.8 Go)**

**Décision validée avec l'utilisateur (2026-08-04)** : extrapolation retenue, pas de
run complet sur `bench_large`. Le groupe reste seedé (utilisable plus tard si un
point de mesure réel à cette échelle devient nécessaire) mais son `indicators`/
`default` ne sont pas peuplés — pas de golden dataset à cette échelle pour la Phase 3
(les golden datasets bench_small/bench_medium suffisent pour la validation de parité).

**Chiffre de baseline retenu pour ~50 000 bâtiments (9 kinds, moteur Python actuel,
extrapolation linéaire à partir de 2 mesures réelles, facteur d'échelle ×50,
cohérence 96.5 % entre les deux points) : ~13.6 h, ~15 Go de pic mémoire Python.**

## 5. Golden dataset (jeu de référence pour la Phase 3)

Dump complet des tables `{tablename}indicators` et `{tablename}default` (= les
cellules `datas` calculées) après exécution, un fichier JSON par table, clé =
`bat_id` :

- `backend/pyabcd/scripts/golden_dataset/bench_small_20260804T082553Z/` (100
  bâtiments × 2 tables)
- `backend/pyabcd/scripts/golden_dataset/bench_medium_20260804T094855Z/` (5000
  bâtiments × 2 tables)

Non versionné dans git (volumineux, cf. `.gitignore`) — artefact local à ce
dépôt/session. **Supprimé du disque après la Phase 3** (nettoyage, ~311 Mo) :
une comparaison contre ce dump statique avait produit une fausse divergence
sur kind 2 (donnée devenue périmée entre la génération du dump et la
comparaison, du fait des runs de test répétés sur `bench_small` pendant les
Phases 1-2) — la méthode retenue pour toute validation de parité a donc été
un recalcul Python frais à chaque comparaison (cf. `phase3_parity_check.py`,
`phase4_dump_group_calc.py`) plutôt qu'un jeu de référence figé ; ce dossier
n'est donc plus utilisé par aucun script actuel malgré son nom "golden
dataset". Régénérable au besoin via `bench_calculate.py`. Tolérance de
comparaison retenue pour la Phase 3 : **1e-9**, à
l'exception de `INT` (troncature explicite dans `ExcelCalculator`, comparaison
stricte attendue) — aucune autre fonction d'arrondi métier identifiée dans les 9
kinds actuels (fonctions recensées : `+ - * / < <= = > >= AND IF INT MAX MIN NEG
POWER SUM VLOOKUP`).

## 6. Rapports bruts (JSON, un par run)

- `backend/pyabcd/scripts/bench_reports/phase0_baseline_20260804T082554Z.json`
  (bench_small, détail par kind inclus)
- `backend/pyabcd/scripts/bench_reports/phase0_baseline_20260804T094900Z.json`
  (bench_medium)

## 7. Comment rejouer

```bash
cd backend && source venv/bin/activate
python pyabcd/scripts/bench_seed_synthetic.py          # idempotent, ne re-seed que si nécessaire
python pyabcd/scripts/bench_calculate.py --groups bench_small,bench_medium
```
