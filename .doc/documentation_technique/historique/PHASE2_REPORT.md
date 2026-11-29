# Phase 2 — Compilateur AST JSON → SQL

**Statut : Phase 2 complète, EN ATTENTE DE VALIDATION UTILISATEUR (2026-08-04).**
Réf. `to_do_calculate.md` — Phase 2. **Le nouveau moteur SQL n'est branché nulle
part** (ni `calculateForce`, ni `basic_extraction.py` ne l'utilisent) — conforme
à la consigne explicite de l'utilisateur d'arrêter avant Phase 3/bascule.

## Résultat clé

**Les 9 kinds réels (2288 `datas` + 57 `indicators`) compilent en SQL et
produisent des résultats identiques au moteur Python actuel, sur l'intégralité
de `bench_small` (100 bâtiments, calcul Python rejoué à neuf pour chaque kind,
pas de comparaison à un instantané figé) :**

| Kind | Cellules | Comparaisons (bât. × colonne) | Divergences |
|---|---:|---:|---:|
| 1. Canicule | 1152 | 5500 | **0** |
| 2. Carbone | 77 | 3400 | **0** |
| 3. Consommations | 53 | 2600 | **0** |
| 4. Fortes pluies | 170 | 1800 | **0** |
| 5. Inondation par débordement | 295 | 3200 | **0** |
| 6. Inondation par ruissellement | 178 | 2500 | **0** |
| 7. RGA | 291 | 1200 | **0** |
| 8. Administrative | 36 | 1300 | **0** |
| 9. Biodiversité | 93 | 3100 | **0** |

Validation complémentaire à l'échelle : kinds 1 et 8 revérifiés sur
`bench_medium` (5000 bâtiments), également 0 divergence.

**Ce n'est pas encore le rapport de parité formel de la Phase 3** (qui doit
comparer sur les jeux de la Phase 0, avec tolérance flottante documentée,
journal détaillé, etc. — cf. `to_do_calculate.md` Phase 3 §1). C'est la
validation de sortie de la Phase 2, qui sert de socle à ce rapport de parité.

## Architecture livrée

`backend/pyabcd/api/v1/Excel/sql_compiler/` :

- `excel_sql_functions.sql` — bibliothèque de fonctions PL/pgSQL "runtime"
  (`excel_equal`, `excel_less(_eq)`, `excel_more(_eq)`, `excel_to_float`,
  `excel_try_parse_float_strict`, `excel_int`, `excel_normalize_for_lookup`,
  `excel_vlookup`), chacune reproduisant fidèlement la méthode Python
  correspondante d'`ExcelCalculator.py`. À installer une fois par base
  (`psql -f excel_sql_functions.sql`), pas par requête.
- `dependency_graph.py` — extraction des dépendances entre cellules
  (réutilise le parsing de références de `formula_tree_builder.py`) + tri
  topologique de Kahn déterministe, remplace la boucle point-fixe de
  `ExcelCalculator.calculate()`. Détecte et rejette les cycles explicitement
  (`CycleError`) — le moteur actuel les tolère silencieusement jusqu'à
  `max_iter=1000`.
- `expression_compiler.py` — compilateur récursif AST → fragment SQL,
  structuré comme `excel_writter/formula_generator.py` (même traversée
  d'arbre, sortie SQL au lieu de texte Excel). Couvre les 19 fonctions
  réellement utilisées (voir ci-dessous).
- `kind_compiler.py` — orchestration par kind : résout les types de colonnes
  (`information_schema`, une fois par génération de kind, pas par bâtiment),
  génère une chaîne de CTEs `MATERIALIZED` dans l'ordre topologique, produit
  le SELECT final projeté vers les colonnes `indicators`/`default` (réplique
  exactement la logique de mapping de sortie de
  `basic_extraction.py::Calculation.__calculate`).
- `test_sql_compiler.py` — tests unitaires par fonction (comparés à
  `ExcelCalculator` réel, pas à des valeurs supposées), tri topologique,
  détection de cycle, régression anti-duplication combinatoire, fumée sur les
  9 kinds réels.

## Fonctions couvertes (inventaire réel, pas deviné)

Avant d'écrire une ligne de compilateur, extraction exhaustive (parcours
récursif JSON, pas juste le niveau racine) des fonctions utilisées dans les
2345 formules réelles :

```
=(1239) IF(1068) +(520) AND(425) *(389) INT(164) VLOOKUP(138) MAX(136) MIN(130)
-(129) SUM(120) &(113) /(112) NEG(95) >=(87) >(59) <=(18) <(11) POWER(2)
```

19 fonctions, toutes couvertes. `OR`, `MEAN`, `NOT`, `HLOOKUP`, `SQRT` existent
dans `ExcelCalculator` mais ne sont utilisées par aucune formule réelle — non
implémentées dans le compilateur (`CompileError` explicite si rencontrées,
plutôt qu'un silence trompeur).

## Découvertes et bugs corrigés en cours de route

Chacun a été trouvé par **désaccord constaté avec le moteur Python**, pas par
relecture — conformément à la consigne de l'utilisateur ("en cas de
divergence, remonte-la en détail plutôt que de la corriger silencieusement").
Documentés ici en détail puisque chacun aurait constitué une divergence
silencieuse s'il n'avait pas été détecté.

1. **Décodage JSON récursif** (`recursive_json_decode`, cf. commentaire en
   tête de `expression_compiler.py`). Certaines cellules `datas` littérales
   sont doublement encodées en base (`calculation = '"\"Nom inconnu\""'`).
   `ExcelCalculator.__interprete_value` redécode en JSON en boucle jusqu'à
   échec (à CHAQUE référence, pas qu'au chargement) ; mon compilateur ne
   faisait qu'un seul niveau, produisant des valeurs avec guillemets
   superflus (`"Nom inconnu"` au lieu de `Nom inconnu`). Corrigé dans
   `_resolve_leaf` ET `_compile_scalar` (arguments littéraux de formule) ET
   `_resolve_static_table` (tables VLOOKUP — oublié dans un premier temps,
   trouvé par une divergence sur le kind Fortes pluies).
2. **Référence de cellule traitée à tort comme littéral constant.** Une
   cellule dont le calcul est une simple chaîne de référence
   (`"sheet_local_hidden!B9"`, alias direct sans transformation) était
   classée "littéral" (car ce n'est pas un dict `{"function":...}`) au lieu
   d'être résolue — la chaîne de référence brute finissait injectée telle
   quelle en sortie. Corrigé en distinguant littéral réel vs. alias de
   cellule dans `kind_compiler.py`.
3. **Explosion combinatoire de la taille du SQL généré** (le bug le plus
   sérieux, a fait planter la connexion Postgres — OOM du backend — à deux
   reprises). `IF` et les fonctions arithmétiques référençaient chaque
   sous-expression DEUX fois dans le texte SQL généré (une fois pour un
   contrôle NULL explicite, une fois dans le calcul lui-même). Pour une
   formule réelle avec une chaîne de `+` imbriqués sur 14 niveaux
   (`sheet_local_hidden!B9`, kind Biodiversité), cette duplication double à
   chaque niveau : 2^14 copies du terme le plus profond, soit **~25 Mo de SQL
   pour une seule cellule**. Corrigé en s'appuyant sur la propagation NULL
   native de SQL (`NULL+x`, `NULL*x`, `NULL||x` valent NULL nativement) au
   lieu d'un `CASE WHEN` explicite dupliquant chaque opérande, et en
   utilisant la forme "CASE simple" (`CASE expr WHEN val THEN...`, qui
   n'évalue `expr` qu'une fois) plutôt que "CASE recherché"
   (`CASE WHEN expr THEN...`, qui l'aurait évalué deux fois) pour `IF`.
   Résultat : le kind Biodiversité est passé de ~25 Mo à ~90 Ko de SQL généré.
4. **Portée des CTEs / colonnes accumulées sans borne.** Une première version
   portait toutes les colonnes précédentes à chaque étage
   (`SELECT prev.*, ...`). Pour le kind Canicule (1152 cellules), cette
   accumulation sans borne a aussi fait planter la connexion Postgres. Corrigé
   par (a) `MATERIALIZED` explicite sur chaque CTE (empêche Postgres de tout
   inliner en un plan imbriqué), (b) **analyse de vivacité** : chaque cellule
   calculée n'est portée que jusqu'à son dernier point d'utilisation réel
   (dépendance ultérieure, ou sortie finale), pas indéfiniment, (c) la table
   `{tablename}inputs` est rejointe fraîchement à chaque étage (coût borné,
   indexé sur `id`) plutôt que portée elle aussi.
5. **`excel_to_float(NULL)`** : incohérence entre le fichier source (corrigé
   pour propager NULL comme un échec, jamais silencieux vers 0) et la version
   installée en base (jamais réinstallée après l'édit). Détecté par le test
   unitaire dédié, pas par une divergence sur les 9 kinds (aucune formule
   réelle n'atteint ce chemin en pratique, mais laisser l'incohérence aurait
   été un risque latent). Réinstallé, 9 kinds revalidés à 0 divergence après
   coup.

## Décisions de conception validées avec l'utilisateur en cours de route

- **VLOOKUP** : le document suggérait `pg_trgm`/`levenshtein` pour un
  "repli flou". L'algorithme Python réel (`excel_vlookup`) n'est PAS un
  matching par similarité — c'est une chaîne précise de 4 tentatives (égalité
  stricte, normalisation typographique, retraitement des espaces, préfixe 20
  caractères). Première implémentation (2026-08-04, matin) : réplication
  exacte de l'algorithme Python plutôt que la suggestion du document (la
  fidélité prime), tentatives 1/2/2.5 identiques + repli préfixe 20
  caractères pour la tentative 3. **Révisé sur demande explicite de
  l'utilisateur (2026-08-04, après-midi)** : le repli préfixe jugé moins
  "propre" qu'un vrai calcul de similarité — tentatives 1/2/2.5 gardées
  identiques à Python (c'est le repli final qui posait question, pas le
  reste), tentative 3 remplacée par `pg_trgm.similarity()` (extension
  `CREATE EXTENSION pg_trgm` activée sur la base) sur les valeurs normalisées,
  seuil 0.3 (défaut pg_trgm). **Divergence assumée et documentée** vis-à-vis
  de Python sur ce seul dernier repli (cf. commentaire détaillé dans
  `excel_sql_functions.sql`) — mais vérifiée sans impact sur les 9 kinds
  réels : aucun des 138 appels VLOOKUP réels n'atteint ce repli en pratique
  (tentatives 1/2/2.5 suffisent toujours sur les données actuelles), 0
  divergence avant ET après ce changement. Traité en premier et isolément (10
  cas de test dédiés, dont 3 spécifiques au nouveau repli flou) avant
  intégration au compilateur général, comme demandé.
- **Tables VLOOKUP résolues statiquement.** Vérifié empiriquement : les 877
  cellules des 29 plages VLOOKUP réelles sont toutes des littéraux constants
  (0 formule) — tables de correspondance figées, identiques pour tous les
  bâtiments. Résolues une fois à la compilation (baked en JSONB littéral dans
  le SQL généré), pas par bâtiment.
- **Gestion des échecs de calcul (NULL vs exception Python)** : arbitrage
  explicite avec l'utilisateur (cf. échange du 2026-08-04). Le moteur Python
  isole les échecs par (bâtiment × cellule) via exception ; une requête SQL
  set-based ne peut pas reproduire cette isolation ligne par ligne sans
  perdre l'essentiel du gain de performance (option rejetée : boucle
  PL/pgSQL par bâtiment). Toutes les fonctions à risque (`<`,`>`,`<=`,`>=`,
  VLOOKUP sans correspondance, `INT` sur non-numérique) renvoient NULL plutôt
  que de lever — NULL est réservé exclusivement à ce signal "échec propagé"
  (jamais une valeur vide légitime, qui est toujours `''`). **À traiter
  explicitement lors de la comparaison de parité Phase 3** : un NULL SQL et
  un `not_calculated` Python doivent être reconnus comme équivalents, pas
  comme une divergence de valeur.
- **`excel_int`** : divergence assumée et documentée (pas trouvée par
  accident, anticipée puis vérifiée). Python fait `int(valeur)` — lève sur
  une string décimale ("5.9") mais tronque normalement un float déjà calculé
  (5.9). Mon SQL tronque TOUJOURS via parsing numérique, plus robuste que
  l'original mais potentiellement divergent si une vraie valeur de production
  est une string décimale directement passée à INT (140/164 appels réels
  référencent directement une cellule, dont le type dépend du contexte — non
  vérifiable exhaustivement sans rejouer tout le graphe). **Point de
  vigilance explicite pour la Phase 3.**
- **Division par zéro** : reproduit fidèlement le comportement Python
  (`excel_div` ignore silencieusement une division par 0, garde la valeur
  précédente inchangée) plutôt que NULL ou infini SQL.

## Performance observée (indicative — pas encore une mesure de gain formelle)

Mesuré sur `bench_small` (100 bâtiments, méthode identique à la Phase 0 :
`time.perf_counter()`, un run par kind) :

| Kind | Cellules | SQL généré | Temps de compilation | Temps d'exécution (100 bât.) |
|---|---:|---:|---:|---:|
| Canicule | 1152 | 5947 Ko | 166 ms | 2.189 s |
| Carbone | 77 | 95 Ko | 20 ms | 0.037 s |
| Consommations | 53 | 65 Ko | 14 ms | 0.037 s |
| Fortes pluies | 170 | 51 Ko | 19 ms | 0.035 s |
| Inondation débordement | 295 | 92 Ko | 24 ms | 0.104 s |
| Inondation ruissellement | 178 | 77 Ko | 20 ms | 0.057 s |
| RGA | 291 | 78 Ko | 25 ms | 0.236 s |
| Administrative | 36 | 19 Ko | 8 ms | 0.025 s |
| Biodiversité | 93 | 98 Ko | 12 ms | 0.062 s |
| **Total 9 kinds** | 2345 | ~6.5 Mo | ~330 ms | **~2.78 s** |

**Comparaison avec la baseline Phase 0** (même groupe `bench_small`, 100
bâtiments, 9 kinds, moteur Python actuel) : **101.84 s**. Soit un facteur
**~37x** sur ce point de mesure — chiffre indicatif (compilation incluse,
groupée par kind plutôt qu'un seul appel comme `calculateForce`, pas encore
le protocole de mesure formel de la Phase 0/3), pas une garantie de gain final.

Kind Canicule (le plus coûteux, 53.6% du temps Python en Phase 0) également
revérifié sur `bench_medium` (5000 bâtiments) : exécution SQL en 167.6 s,
contre ~2650 s (44 min) extrapolés pour Python sur le même volume — sans
plantage, cohérent avec les correctifs de mise à l'échelle ci-dessus.

Ces chiffres ne sont **pas** le rapport de gain final attendu par le document
("X fois plus rapide" avec méthode de mesure documentée) — ils sont indicatifs
et serviront de base à la mesure formelle une fois le protocole de la Phase 3
défini avec l'utilisateur.

## Ce qui n'est PAS fait (hors périmètre Phase 2, ou explicitement différé)

- **Rien n'est branché.** `calculateForce`/`basic_extraction.py` utilisent
  toujours exclusivement l'ancien moteur `ExcelCalculator`. Aucun mode double
  calcul, aucun repli automatique — ce sont des livrables de Phase 3.
- **Pas de mise en cache du SQL compilé** (item Phase 2 §6 du document,
  "régénérer seulement si les formules du kind ont changé") — pertinent
  seulement au moment du branchement (Phase 3), pas fait ici.
- **Rapport de parité formel Phase 3** (comparaison sur les golden datasets
  de la Phase 0, tolérance flottante 1e-9 documentée, journal détaillé
  kind/bâtiment/cellule) — la validation ci-dessus est un préalable solide
  mais n'est pas ce livrable exact.
- **bench_large (50 000 bâtiments)** non testé pour la parité SQL (seul kind
  1 et 8 vérifiés en exécution à l'échelle bench_medium) — cohérent avec la
  décision Phase 0 de ne pas faire tourner le moteur Python complet dessus.

## Fichiers livrés

- `backend/pyabcd/api/v1/Excel/sql_compiler/` (nouveau module, 5 fichiers +
  tests, ~1000 lignes)
- `backend/pyabcd/scripts/PHASE2_REPORT.md` (ce fichier, déplacé le 2026-11-26 dans
  `.doc/documentation_technique/historique/`)

Scripts de vérification ponctuels utilisés pendant le développement
(`compare_kind_fresh.py`, tests VLOOKUP/helpers isolés) conservés dans le
scratchpad de session, pas committés — leur contenu utile est absorbé dans
`test_sql_compiler.py`.
