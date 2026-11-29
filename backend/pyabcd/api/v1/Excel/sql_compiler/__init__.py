"""
Compilateur AST JSON -> SQL pour le moteur de calcul ABCD (méthodologie
Cerema, 9 kinds). Réf. `to_do_calculate.md` à la racine du dépôt (Phases 2-4)
et `.doc/documentation_technique/historique/PHASE2_REPORT.md`/`PHASE3_REPORT.md`/
`PHASE4_REPORT.md` pour l'historique de conception, les bugs trouvés et les
mesures de performance.

Chemin de calcul par défaut depuis le 2026-08-04 (`engine_switch.py`,
`SQL_ENGINE_KINDS` absent) : remplace la boucle Python par-bâtiment
(`ExcelCalculator`/`basic_extraction.Calculation`, conservée pour le repli
automatique sur erreur et l'import/export Excel) par une seule requête SQL
qui calcule, pour un kind donné, les bâtiments demandés en un aller-retour
base.

**« Les bâtiments demandés », et non plus « tous » (2026-11-19, cf.
`to_do_recalcul.md` §3).** La migration de 2026-08 visait le calcul de groupe :
la CTE `base` lisait toute la table `inputs`, si bien qu'enregistrer une valeur
dans un formulaire recalculait le parc entier, pour chaque kind, et n'écrivait
qu'une ligne. Le filtre par bâtiment se demande explicitement
(`filtre_batiments=True`), et le calcul de parc entier garde sa forme sans
clause `WHERE` pour ne pas changer de plan.

Point d'entrée : `KindCompiler(kind_id, tablename, filtre_batiments).compile()`
(voir `kind_compiler.py`) -> `{"sql": str, "indicator_columns": [...],
"default_columns": [...], "cell_order": [...], "filtre_batiments": bool}`.
`sql` est un `SELECT` unique (chaîne de CTEs `MATERIALIZED`, une par cellule,
dans l'ordre topologique) ; chaque ligne du résultat correspond à un bâtiment,
avec des colonnes `ind__<nom>`/`def__<nom>`. S'il est filtré, il porte
`MARQUEUR_BATIMENTS` et passe par `injecter_batiments(sql, bat_ids)` avant
exécution — jamais par des paramètres de liaison, parce que le texte généré
contient des littéraux venus des classeurs où un seul « % » casserait le
formatage de psycopg2.

## Fichiers du module

- `dependency_graph.py` — construit le graphe de dépendances entre cellules
  `datas`/`indicators` d'un kind et le trie topologiquement (Kahn,
  déterministe). Lève `CycleError` en cas de dépendance circulaire —
  contrairement à `ExcelCalculator.calculate()`, qui tolère silencieusement
  les cycles jusqu'à `max_iter=1000` (choix assumé, cf. `to_do_calculate.md`
  Phase 2 §1).
- `expression_compiler.py` — `ExpressionCompiler` : compile un nœud d'AST en
  fragment SQL. Contient tout le dispatch par fonction Excel (voir
  ci-dessous) et la logique NULL vs `''`.
- `kind_compiler.py` — `KindCompiler` : assemble les fragments compilés en
  une chaîne de CTEs, gère la projection de sortie vers `indicators`/
  `default` (réplique `basic_extraction.Calculation.__calculate`), l'analyse
  de vivacité (ne porte que les colonnes calculées encore nécessaires en aval,
  cf. note dans `kind_compiler.py::_generate_sql`) et le filtre par bâtiment
  (`injecter_batiments`). Ne lit **aucun** type de colonne : tout est coulé en
  texte dans le SQL généré.
- `compiled_cache.py` — garde le SQL compilé par (kind, groupe, présence du
  filtre). Abonné à `kind_analysis_cache.invalider`, donc oublié au réimport
  d'un classeur ; borné par un budget en caractères, parce que le SQL de
  Canicule pèse à lui seul ~5,8 Mo.
- `excel_sql_functions.sql` — bibliothèque PL/pgSQL (`pyabcd.excel_*`)
  appelée par le SQL généré (`excel_to_float`, `excel_equal`, `excel_vlookup`,
  etc.), chacune reproduisant fidèlement la méthode Python correspondante de
  `ExcelCalculator.py`. **Pas synchronisée automatiquement** : toute
  modification de ce fichier doit être réinstallée manuellement
  (`psql ... -f excel_sql_functions.sql`) avant de relancer les tests ou un
  calcul — un oubli ici a déjà causé une divergence silencieuse (cf.
  `PHASE3_REPORT.md`).
- `engine_switch.py` — bascule par kind (`is_switched`), exécution
  (`compute_kind_via_sql`) et repli automatique sur erreur SQL
  (`SqlEngineError`), branchés dans `calculateForce`
  (`calculation_calculate.py`).
- `dual_check.py` — mode double-calcul + comparaison optionnel
  (`SQL_ENGINE_DUAL_CHECK=true`), pour observer les écarts en production sans
  changer le résultat renvoyé.
- `test_sql_compiler.py` — tests unitaires (script autonome avec assertions,
  pas pytest, convention du dépôt) : chaque fonction SQL runtime comparée à
  la méthode Python réelle, tri topologique + détection de cycle sur les 9
  kinds réels, compilation + exécution de bout en bout.

## Format d'entrée (AST JSON)

Les cellules `datas`/`indicators` stockent leur formule dans la colonne
`calculation`, un JSON (parfois doublement encodé — cf.
`recursive_json_decode` dans `expression_compiler.py`) de la forme :

    {"function": "IF", "arguments": [
        {"function": "=", "arguments": ["sheet_Inputs!AM2", "\"\""]},
        "sheet_Data!D9",
        "sheet_Inputs!AM2"
    ]}

- Nœud composé : `{"function": <nom>, "arguments": [...]}`, récursif.
- Référence de cellule : chaîne `"<feuille>!<colonne><ligne>"` (ex.
  `"sheet_Inputs!AM2"`), reconnue par `_CELL_RE`
  (`formula_tree_builder.py`).
- Plage : chaîne `"<feuille>!<col1><l1>:<col2><l2>"` (`_RANGE_RE`), utilisée
  en pratique uniquement en argument de `SUM` et de `VLOOKUP` (table_array) —
  vérifié empiriquement sur les 2288+57 formules réelles, ne pas supposer le
  contraire pour un nouveau kind sans revérifier.
- Littéral : nombre, texte ou `null` JSON brut (pas de `{"function":...}`).

## Fonctions Excel supportées

Les 19 fonctions réellement présentes dans les formules actuelles (vérifié
empiriquement, cf. `PHASE2_REPORT.md` — ne pas en supposer d'autres sans
vérifier) et leur méthode de compilation dans `ExpressionCompiler` :

| Fonction(s) AST | Méthode | Fonction(s) Excel |
|---|---|---|
| `SUM`, `+` | `_compile_sum` | somme, propage les plages |
| `DIFF`, `-` | `_compile_diff` | soustraction |
| `MULT`, `*` | `_compile_mult` | multiplication |
| `DIV`, `/` | `_compile_div` | division (div/0 ignorée, cf. `excel_div` Python) |
| `NEG` | `_compile_neg` | négation unaire |
| `MAX` / `MIN` | `_compile_minmax` | `GREATEST`/`LEAST` avec NULL explicite |
| `INT` | `_compile_int` | troncature entière (`pyabcd.excel_int`) |
| `POWER` | `_compile_power` | puissance |
| `CONCAT`, `&` | `_compile_concat` | concaténation texte (`\|\|`) |
| `=`, `==` | `_compile_equal` | égalité (`pyabcd.excel_equal`) |
| `<`, `<=`, `>`, `>=` | `_compile_cmp` | comparaisons (`pyabcd.excel_less*`/`excel_more*`), valeur absente = 0 |
| `AND` | `_compile_and` | ET logique |
| `IF` | `_compile_if` | branchement conditionnel (CASE simple) |
| `VLOOKUP` | `_compile_vlookup` | recherche verticale, table résolue à la compilation |

`OR`, `NOT`, `HLOOKUP`, `XLOOKUP`, `SQRT`, `MEAN` existent côté
`ExcelCalculator.py` mais ne sont utilisés par aucune formule réelle
actuelle : non implémentés côté SQL (`CompileError` explicite si rencontrés).

**Valeur absente dans une comparaison d'ordre** (2026-11-17) : `''` vaut `0`
pour `<`, `<=`, `>`, `>=`, dans les deux moteurs
(`pyabcd.excel_compare_operand` / `ExcelCalculator.__to_float_comparaison`).
C'est la règle que l'arithmétique appliquait déjà (`excel_to_float('') = 0`) ;
les comparateurs, eux, rendaient un échec, si bien qu'une donnée manquante
valait zéro dans une somme et faisait perdre toute la cellule dans la
condition d'un `IF`. `NULL` n'est PAS concerné — il ne désigne jamais une
valeur absente, seulement un échec propagé (point 3 ci-dessous). `=` non plus :
il ne tombait pas en échec sur du non-numérique (repli sur la comparaison
texte), et l'aligner changerait la valeur de vérité de formules existantes.
Un texte non numérique (`'abc'`) reste un échec dans tous les cas.

## Ajouter une nouvelle fonction Excel

1. Vérifier qu'elle apparaît réellement dans les formules (`datas`/
   `indicators`, colonne `calculation`) avant d'implémenter — ne pas deviner
   la forme des arguments, l'inspecter en base.
2. Ajouter le dispatch dans `ExpressionCompiler._compile_function` et une
   méthode `_compile_xxx`, sur le modèle des méthodes existantes.
3. Respecter la convention NULL vs `''` (tête de `expression_compiler.py`) :
   une feuille (input/default/littéral) est toujours résolue en texte
   non-NULL ; une expression calculée peut renvoyer NULL, qui signifie
   *exclusivement* "échec propagé" (équivalent d'une exception Python) — ne
   jamais l'absorber silencieusement (ex. ne pas transformer un NULL en 0
   dans une somme).
4. Référencer chaque opérande **une seule fois** dans le SQL généré. Une
   duplication (ex. un `CASE WHEN op IS NULL ... ELSE <op de nouveau>`)
   explose combinatoirement pour des formules imbriquées (observé : ~25 Mo de
   SQL et OOM Postgres pour une chaîne de 14 `+` imbriqués, cf.
   `PHASE2_REPORT.md`) — s'appuyer sur la propagation NULL native de SQL
   (`NULL + x`, `NULL * x`, `NULL || x` valent NULL) plutôt que sur un
   null-check explicite quand c'est possible.
5. Si la sémantique ne se traduit pas nativement en SQL, ajouter une fonction
   `pyabcd.excel_xxx` dans `excel_sql_functions.sql` en reproduisant
   fidèlement la méthode Python de `ExcelCalculator.py`, puis **la
   réinstaller manuellement** (`psql -f excel_sql_functions.sql`, cf.
   ci-dessus).
6. Ajouter un cas dans `test_sql_compiler.py` comparant la sortie SQL à la
   méthode Python réelle correspondante.
7. Relancer une validation de parité multi-kind (`phase4_dump_group_calc.py`
   + `phase4_compare_dumps.py`, ou `phase3_parity_check.py`) sur les 9 kinds
   avant de considérer le changement sûr — un test isolé par kind ne suffit
   pas à couvrir les interactions entre kinds (cf. `PHASE4_REPORT.md` §2).
"""
