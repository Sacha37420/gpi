# Phase 3 — Validation de parité et bascule progressive

**Statut : rapport de parité formel livré et validé par l'utilisateur. Bascule
activée pour tous les kinds depuis le 2026-08-04** — voir `PHASE4_REPORT.md`
pour la suite (bascule effective + divergence trouvée et corrigée lors de la
validation du chemin multi-kind réel). Réf. `to_do_calculate.md` — Phase 3.
Ce rapport ci-dessous documente l'état **au moment de la validation initiale**
(comparaisons kind par kind, isolées) ; il n'a pas été retouché a posteriori.
Le mode double-calcul (§2 ci-dessous) est câblé mais désactivé par défaut, et
ne change jamais le résultat retourné même quand il est activé.

**Résultat global : 1 254 600 comparaisons (bench_small + bench_medium, 9
kinds, 100 puis 5000 bâtiments), 0 divergence, tolérance 1e-9.**

## 1. Rapport de parité (Phase 3 §1)

Script : `backend/pyabcd/scripts/phase3_parity_check.py`. Méthode : pour
chaque (groupe × kind), appelle `calculateForce(kind_id, bat_ids, group_id)`
(moteur Python réel, écrit normalement dans `{tablename}indicators`/
`{tablename}default`), puis compile et exécute le compilateur SQL sur les
mêmes bâtiments, relit les valeurs Python réellement persistées, compare
cellule par cellule avec une tolérance de **1e-9** (cf. to_do_calculate.md
Phase 0 §3). Format de log en cas de divergence : kind, bâtiment, cellule,
valeur Python, valeur SQL (exigé explicitement par l'utilisateur).

### bench_small (100 bâtiments, 9 kinds)

| Kind | Cellules | Comparaisons | Divergences | Temps Python | Temps SQL | Gain |
|---|---:|---:|---:|---:|---:|---:|
| 1. Canicule | 1152 | 5500 | **0** | 7.88 s | 2.11 s | 3.7x |
| 2. Carbone | 77 | 3400 | **0** | 1.00 s | 0.05 s | 18.5x |
| 3. Consommations | 53 | 2600 | **0** | 0.84 s | 0.05 s | 15.8x |
| 4. Fortes pluies | 170 | 1800 | **0** | 0.65 s | 0.06 s | 10.8x |
| 5. Inondation débordement | 295 | 3200 | **0** | 0.89 s | 0.13 s | 7.0x |
| 6. Inondation ruissellement | 178 | 2500 | **0** | 0.91 s | 0.08 s | 11.1x |
| 7. RGA | 291 | 1200 | **0** | 1.89 s | 0.25 s | 7.7x |
| 8. Administrative | 36 | 1300 | **0** | 0.38 s | 0.05 s | 7.4x |
| 9. Biodiversité | 93 | 3100 | **0** | 0.87 s | 0.08 s | 10.4x |
| **Total** | 2345 | **24 600** | **0** | 16.3 s | 2.86 s | **5.7x** |

Rapport JSON complet (24 600 comparaisons individuelles, une par cellule de
sortie de chaque bâtiment) :
`backend/pyabcd/scripts/bench_reports/phase3_parity_20260804T123627Z.json`
(non committé — volumineux, cf. `.gitignore`).

### bench_medium (5000 bâtiments, 9 kinds)

| Kind | Cellules | Comparaisons | Divergences | Temps Python | Temps SQL | Gain |
|---|---:|---:|---:|---:|---:|---:|
| 1. Canicule | 1152 | 275 000 | **0** | 394.1 s | 169.0 s | 2.3x |
| 2. Carbone | 77 | 170 000 | **0** | 46.4 s | 2.5 s | 18.9x |
| 3. Consommations | 53 | 130 000 | **0** | 38.9 s | 2.1 s | 18.8x |
| 4. Fortes pluies | 170 | 90 000 | **0** | 29.5 s | 2.0 s | 14.7x |
| 5. Inondation débordement | 295 | 160 000 | **0** | 40.8 s | 5.7 s | 7.1x |
| 6. Inondation ruissellement | 178 | 125 000 | **0** | 40.7 s | 3.3 s | 12.3x |
| 7. RGA | 291 | 60 000 | **0** | 86.6 s | 30.6 s | 2.8x |
| 8. Administrative | 36 | 65 000 | **0** | 16.1 s | 1.1 s | 14.7x |
| 9. Biodiversité | 93 | 155 000 | **0** | 40.4 s | 3.8 s | 10.7x |
| **Total** | 2345 | **1 230 000** | **0** | 733.6 s (12.2 min) | 220.0 s (3.7 min) | **3.3x** |

Rapport JSON complet :
`backend/pyabcd/scripts/bench_reports/phase3_parity_20260804T130226Z.json`
(non committé — volumineux, cf. `.gitignore`).

**Bilan cumulé bench_small + bench_medium : 1 254 600 comparaisons, 0
divergence.**

Note sur le gain à cette échelle : plus modeste que sur bench_small pour les
kinds les plus profonds (Canicule 2.3x, RGA 2.8x, contre 3.7x/7.7x sur
bench_small) — cohérent avec le nombre de CTEs `MATERIALIZED` empilées
(1152 pour Canicule) dont chacune scanne/matérialise 5000 lignes ; les kinds
plus "plats" (peu de cellules, dépendances courtes) gagnent bien plus
(14-19x). Un axe d'optimisation possible pour une itération future (hors
périmètre de cette validation de parité) : réduire le nombre de CTEs pour les
kinds profonds, par exemple en regroupant plusieurs cellules indépendantes
d'un même "niveau" topologique dans une seule CTE plutôt qu'une par cellule.

### Ce que "0 divergence" couvre — et ne couvre pas

- Couvre : les 2345 formules réelles (2288 `datas` + 57 `indicators`), les 19
  fonctions Excel réellement utilisées, sur des données d'entrée dérivées de
  bâtiments réels (88 bâtiments Gennevilliers, dupliqués pour bench_small/
  medium — cf. Phase 0).
- Ne couvre pas : les cas où le moteur Python échoue pour un bâtiment donné
  sur un kind donné (`not_calculated`) — ces bâtiments sont explicitement
  exclus de la comparaison (granularité différente entre les deux moteurs,
  cf. rapport Phase 2 §"NULL vs exception Python"). Sur bench_small et
  bench_medium, 0 échec Python observé à ce jour — ce cas reste donc non
  exercé par les données actuelles.
- Ne couvre pas le repli flou VLOOKUP par similarité (`pg_trgm`, cf. rapport
  Phase 2) : aucun des 138 appels VLOOKUP réels ne l'atteint sur les données
  actuelles.

## 2. Mode double calcul + comparaison (Phase 3 §2)

Câblé dans `calculateForce` (`calculation_calculate.py`), implémenté dans
`backend/pyabcd/api/v1/Excel/sql_compiler/dual_check.py`. Activation :
variable d'environnement `SQL_ENGINE_DUAL_CHECK=true` (absente/`false` par
défaut → aucun changement de comportement, aucun import ni calcul
supplémentaire).

Quand activé, pour chaque kind traité par `calculateForce` :
1. Le moteur Python calcule et écrit normalement (comportement inchangé).
2. Le compilateur SQL est compilé et exécuté sur les mêmes bâtiments.
3. Les deux résultats sont comparés cellule par cellule (même tolérance
   1e-9), les écarts sont journalisés (`logging`, niveau `WARNING` par
   cellule divergente + résumé `WARNING`/`INFO` par kind selon présence de
   divergences).
4. **Le résultat retourné à l'appelant reste toujours celui du moteur
   Python** — le mode double-calcul n'a aucune influence observable sur
   l'API, seulement sur les logs serveur.
5. Toute erreur du chemin SQL (compilation, exécution, timeout) est absorbée
   et journalisée (`logger.exception`), jamais propagée — une vérification
   annexe ne doit jamais faire échouer un calcul qui a déjà réussi côté
   Python.

Vérifié : `calculateForce` testé avec et sans la variable d'environnement,
résultat retourné identique dans les deux cas ; avec la variable activée, le
log `SQL_ENGINE_DUAL_CHECK kind_id=8 group=batbenchsmall5: 42 comparaisons, 0
divergence(s)` apparaît bien.

**Ce mode n'est pas activé par défaut** (coût : double le travail de calcul,
le moteur Python continue de tourner intégralement) — à activer explicitement
en environnement de test/recette pour une période d'observation avant toute
décision de bascule, conformément à Phase 3 §3.

## 3. Mécanisme de bascule (Phase 3 §3-4) — CONSTRUIT ET TESTÉ

Le **mécanisme technique** de bascule kind par kind est construit, câblé dans
`calculateForce` et testé. **Depuis PHASE4_REPORT.md (2026-08-04), tous les
kinds sont basculés par défaut** — le paragraphe ci-dessous décrit l'état au
moment de la construction initiale du mécanisme (Phase 3), avant cette
décision ; `SQL_ENGINE_KINDS` reste le levier pour revenir à un déploiement
progressif ou tout désactiver (cf. `engine_switch.py`).

Implémenté dans `backend/pyabcd/api/v1/Excel/sql_compiler/engine_switch.py`.
Pour un kind présent dans `SQL_ENGINE_KINDS` :
1. `calculateForce` appelle le compilateur SQL pour tout le kind (tous les
   bâtiments demandés en un seul passage) au lieu de la boucle Python
   bâtiment par bâtiment.
2. **Repli automatique sur le moteur Python en cas d'erreur SQL** (exception
   de compilation, timeout, erreur d'exécution — ex. base indisponible) :
   jamais en cas de divergence silencieuse, seulement en cas d'échec franc,
   journalisé (`logger.error`), et le calcul repart intégralement sur le
   chemin Python existant pour ce kind, sans interrompre la requête.
3. Un bâtiment dont au moins une cellule de sortie SQL est `NULL` (échec de
   calcul, cf. rapport Phase 2) est exclu du résultat — même granularité
   "tout ou rien par bâtiment" que le moteur Python.

**Trois scénarios testés explicitement :**
- Défaut (`SQL_ENGINE_KINDS` absent) : résultat identique à avant (contrôle
  de non-régression).
- Kind basculé (`SQL_ENGINE_KINDS=8`), SQL fonctionnel : les 5 bâtiments
  testés donnent des valeurs identiques à celles déjà écrites par le moteur
  Python (`cotationcompltudedesdonnesadministratives = 1.75`, cohérent avant/
  après bascule).
- Kind basculé, panne SQL simulée : log `ERROR ... repli automatique sur le
  moteur Python`, la requête réussit quand même (`success=True`) via le
  chemin Python, comme si la bascule n'existait pas pour cet appel.

**La décision d'activer réellement `SQL_ENGINE_KINDS` en production reste
entièrement la vôtre** — quelle durée d'observation, quel kind en premier,
qui valide (cf. to_do_calculate.md Phase 3 §3, "période d'observation définie
avec l'équipe"). Ce mécanisme rend cette décision actionnable (une variable
d'environnement à positionner), il ne la prend pas à votre place.

## Fichiers livrés

- `backend/pyabcd/scripts/phase3_parity_check.py` (script de parité,
  réutilisable pour toute future revalidation)
- `backend/pyabcd/api/v1/Excel/sql_compiler/dual_check.py` (mode double
  calcul, désactivé par défaut)
- `backend/pyabcd/api/v1/Excel/sql_compiler/engine_switch.py` (mécanisme de
  bascule + repli automatique, aucun kind basculé par défaut)
- Modification de `calculation_calculate.py` (branchement des deux modules
  ci-dessus dans la boucle par kind ; le chemin Python existant est déplacé
  sans modification dans un bloc `if not used_sql_engine:`)
- `backend/pyabcd/scripts/PHASE3_REPORT.md` (ce fichier, déplacé le 2026-11-26 dans
  `.doc/documentation_technique/historique/`)
