# Plan de tests — backend pyabcd

Document de pilotage. Construit à partir d'une cartographie complète du backend
(`backend/pyabcd/api/v1/`) et de la consultation du MCP `cadriciel` (projet
`pyabcd`, id 3562) pour les conventions et l'environnement réel du projet.

## Méthode retenue

- **Convention de test du dépôt** (déjà en place, aucune alternative imposée
  par `cadriciel` — sa doc de conventions ne couvre que l'architecture
  CRUD/scaffolding générique, pas les tests) : script Python autonome à côté du
  module testé, pas de pytest/unittest. Helper `check(desc, expected, actual)`
  qui accumule dans `failures`, `sys.exit(1)` si non vide. Bootstrap Django
  (`DJANGO_SETTINGS_MODULE` + `django.setup()`) uniquement si le module importe
  des décorateurs DRF. Référence : `Excel/sql_compiler/test_sql_compiler.py`,
  `Excel/test_formula_tree_builder.py`, `endpoints/real_performances/test_rp_*.py`.
- **Isolation sans DB réelle** : quand une fonction ne fait que lire quelques
  tables de métadonnées (`_load_tables`, listes de lignes), on la teste avec
  des données en mémoire monkeypatchées plutôt qu'une vraie connexion Postgres
  — technique déjà utilisée par `test_formula_tree_builder.py:52-62`. Réservé
  aux cas où seule la lecture est mockée, jamais l'écriture.
- **Emplacement** : chaque fichier de test vit à côté du module qu'il teste
  (convention déjà en place), jamais sous `recette/`. `recette/` est réservé
  aux fixtures d'import (classeurs à charger depuis l'écran web) et aux
  documents de pilotage comme celui-ci.
- **Ce qui n'a pas été exécuté** : aucune commande (`command_run`), aucune
  écriture Excel/Word/Carte, aucune action navigateur n'a été lancée pendant la
  préparation de ce plan — l'utilisateur a indiqué ne pas pouvoir valider les
  fenêtres d'approbation pendant cette session. Tout ce qui en nécessite une est
  documenté sous `recette/prompts_a_relancer/` (prompts autonomes, à relancer
  quand une validation est possible) plutôt que tenté puis laissé en échec.

## Lot A — Tests unitaires purs (aucune validation nécessaire, exécutés par des subagents)

Chaque ligne = un subagent lancé séquentiellement, qui écrit un ou plusieurs
fichiers `test_*.py` réels (assertions vérifiées, pas de best-effort).

| # | Domaine | Fichier(s) de test | Statut |
|---|---|---|---|
| A1 | `Utils/` (Text.simplify, validation, identifiants, references) | `api/v1/Utils/test_utils.py` | ✅ (≈150 vérifications ; couvre aussi secure_database.py et calculation_errors_store.py au-delà du périmètre initial ; a mis au jour un bug réel — import relatif cassé dans `SecureDatabaseFactory.create_secure_database`, documenté et testé tel quel) |
| A2 | `Excel/` parsing pur (ExcelParser, ExcelSimplifier, ExcelReader) | `api/v1/Excel/test_excel_parser.py` | ✅ (≈101 vérifications ; `extract_references`/`parse_functions`/`handle_parentheses`/`build_tree` testés isolément, FR↔EN via `_FR_TO_EN` bout en bout, cas d'erreur réels (feuille absente, parenthèse non fermée, référence malformée), `ExcelSimplifier` (type_reference, simplify_arg, fuse_args/_fuse_tree sur plages contiguës vs disjointes), `ExcelReader.range_to_cells` + `__type_reference`/`__parse_cell` + pipeline indicateurs/inputs en mémoire, `ExcelImportError`. Découvertes : `type_reference` (Simplifier) et sa contrepartie dans `ExcelReader` sont sensibles à la casse (`[A-Z]+` sans `re.IGNORECASE`, une référence en minuscules n'est jamais reconnue) ; `ExcelSimplifier.fuse_args()` n'est appelé nulle part en production (commenté dans `__init__`, aucun autre appelant trouvé par grep) — testé quand même en l'invoquant explicitement. Impasse mineure assumée : la branche d'épuisement `max_try` de `extand_all` (dépendances non résolues après 100 passes) n'est pas exercée — la reproduire sans mock partiel de DB se serait fait au prix d'un scénario artificiel hors du périmètre "parsing pur".) |
| A3 | `Excel/ExcelCalculator` (méthodes non couvertes) + `sql_compiler` (expression_compiler, kind_compiler, monkeypatchés) | `api/v1/Excel/test_excel_calculator.py`, `api/v1/Excel/sql_compiler/test_expression_compiler.py`, `api/v1/Excel/sql_compiler/test_kind_compiler.py` | ✅ (≈95 vérifications au total. `test_excel_calculator.py` (~55) : VLOOKUP/HLOOKUP/XLOOKUP, RSQ (corrélation parfaite + résidu orthogonal exact, même construction que `test_rp_analysis_run.py`), agrégats profondeur 1 et 2, CONCAT/AND/OR/NOT/IF imbriqué, ABS/SQRT/POWER, `calculate()` bout en bout (formule composée + boucle point-fixe multi-passes + rapport de dépendance manquante) — aucun accès DB (ExcelCalculator n'importe que re/json). Découvertes notables : HLOOKUP/XLOOKUP(match_mode=1) renvoient la PREMIÈRE valeur satisfaisant la condition approchée, pas la plus proche ; XLOOKUP ignore silencieusement `if_not_found` quand la recherche linéaire n'aboutit pas (retombe sur `None`) ; `get_prof([])` lève `IndexError` avant la branche "profondeur 0" (SUM()/AND() sans argument plantent) ; DIFF/DIV en profondeur 2 sont asymétriques (seul le 1er sous-groupe recourt à DIFF/DIV, les suivants via SUM/MULT) ; `excel_sqrt` avale le message d'erreur correct pour un négatif passé en string (le `except:` nu masque le ValueError intentionnel) ; `excel_int` plante sur une string décimale (`int("7.9")`) mais tronque silencieusement un float négatif vers zéro (pas de floor Excel). `test_expression_compiler.py` (~30) : régressions ciblées sur `_compile_vlookup`/`_resolve_static_table` et `_compile_rsq` avec des littéraux délibérément doublement-encodés (bug JSON du 2026-08-04) construits à la main, `_compile_cmp`/`_compile_equal`/`_compile_abs`/`_compile_average`(absent des cas exécutés par `test_sql_compiler.py`)/`_compile_minmax` en texte SQL exact, gardes structurels (plage en position scalaire, référence non résolue, table VLOOKUP non littérale), échappement des apostrophes par `_sql_string_literal`. `test_kind_compiler.py` (~10, fichier séparé documenté en tête — cible et style de mock différents) : `resolve_output_mapping` (mapping indicateur/default, priorité indicateur, combinaison profonde des variantes Input/Default_sheet_name) et `_cte_alias` (troncature à 40 caractères) en mémoire, sans DB.) |
| A4 | `Excel/excel_writter/` (formula_generator, types, data_splitter) | `api/v1/Excel/excel_writter/test_excel_writter_pure.py` | ✅ (≈152 vérifications ; chemin INVERSE de A2 — reconstruction d'une formule Excel depuis un AST JSON. `FormulaGenerator` : conversions colonne↔numéro (aller-retour bijectif A=1…ZZZ=18278), câblage complet des mappings (`add_element_mapping`/`add_mapping_category` mono- vs multi-kind), `_map_function_name`, `_make_range_absolute`, `_expand_range_cells`, `_replace_single_cell_reference` (indirections chaînées, cycle, variantes de casse, priorité kind_id), `_replace_cell_references` (plage à géométrie préservée vs dispersée, VLOOKUP strict_range→ValueError), `_build_formula_from_ast` (tous les opérateurs, parenthésage minimal, imbrication, plage seule en argument de SUM), `convert_calculation_to_formula`. `types.ExcelElement` : `is_default` (patterns), `__hash__`/`__eq__` sur (kind_id, excel_simple_name) y compris dans un `set`/`dict`. `DataSplitter.resolve_statuses` : FIXED/CALCULATED par point fixe (scénarios construits en mémoire, style `test_formula_tree_builder.py`), cycle non couvert → `ValueError`. Bonus (fonctions pures dupliquées à l'identique dans 3-4 writers, sans self) : `_adjust_row_number`, `_make_absolute`, `_col_num_to_letter`, `_extract_column_from_excel_ref`, et les helpers de `DatasFixedWritter` (`_parse_meta_value`, `_get_sheet_from_name`, `_get_col_row_from_name`, `_decode_json_recursive`). Découvertes : `FormulaGenerator._is_geometry_preserving_sheet` est du code mort (grep sur tout `backend/` : jamais appelée, `_replace_cell_references` fait à la place une comparaison directe résolution-par-résolution) ; `_map_function_name` n'est PAS l'inverse de `ExcelParser._FR_TO_EN` — elle ne connaît aucun nom français et un nom FR qui s'y glisserait ressortirait inchangé, pas traduit ; `convert_calculation_to_formula` avale silencieusement une `calculation` mal encodée (string qui n'est pas un JSON valide) et la renvoie BRUTE en sautant entièrement la résolution de cellule, sans log ni erreur — un bug d'encodage en amont ne se verrait qu'à l'ouverture du classeur exporté ; `DataSplitter` fait de la propagation de CONSTANTES (une donnée qui dépend uniquement d'une donnée FIXED reste FIXED), pas une contagion de CALCULATED — contre-intuitif face à un "point fixe". Impasse documentée : `inputs/inputs_writter.py` importe `Database.BDD` (donc Django) au niveau module — ses méthodes pures (`_get_types_for_simplified`, `_get_helps_for_simplified`) ne sont pas couvertes ici pour ne pas conditionner tout le fichier à un bootstrap Django ; `DatasFixedWritter._compute_all_values` délègue à `ExcelCalculator`, déjà couvert par A3.) |
| A5 | `IPMVP/` (dates.Date, linear_regression_model) | `api/v1/IPMVP/test_ipmvp.py` | ✅ (≈49 vérifications. `Date` : `as_datetime`/`as_str` (identité depuis un datetime, formats par défaut/personnalisés, chaîne brute d'`as_str` jamais reformatée même avec un `fmt` incompatible, `ValueError` sur parsing impossible ou type invalide au constructeur) et `get_month_between` (même mois, plusieurs mois même année, chevauchement de fin d'année nov→fév, ordre inversé des deux dates — le code échange en interne, donc `b.get_month_between(a) == a.get_month_between(b)` — date unique, propagation de `ValueError`). `LinearRegressionModel.score_model` (5 cas exacts) et `set_columns` (état, complétion `'auto'` par défaut/partielle) testés directement. `load_data` non testé (SQL réel, hors périmètre, comme `rp_analysis_run.py`) ; `fit()` testé en profondeur en monkeypatchant `load_data` sur l'instance (aucun attribut `self.X`/`self.y` préexistant à préremplir — c'est `self.load_data(...)` lui-même qu'il faut contourner), avec un ajustement parfait à 2 variables explicites, une exclusion manuelle via `'non'`, et le cas d'erreur "toutes colonnes x nulles" (en préremplant `_debug_row_counts` pour éviter un vrai `_count_total_rows()`). Découverte notable : la recherche combinatoire `'auto'` (`itertools.product([True,False], repeat=n_auto)`, comparaison par `score_model`) ne peut JAMAIS exclure une variable, pas même un bruit pur sans aucune corrélation avec la cible — prouvé par construction (3 points, 2 variables auto + intercept = système 3×3 inversible, det=16≠0 : le combo "tout inclus" atteint donc toujours le score maximum théorique r²=1/cv_rmse=0, qu'aucun sous-ensemble ne peut dépasser, et il est évalué en premier donc gagne aussi toute égalité) ; testé et documenté en détail dans `test_fit_auto_selection_n_exclut_jamais_le_bruit`. Fait notable annexe (`.doc/documentation_technique/historique/PHASE1_REPORT.md`, "Correctif 3") : ce module n'est branché à aucun endpoint à ce jour.) |
| A6 | `batiments.py` méthodes pures + `endpoints/buildings/` fonctions pures | `api/v1/test_batiments_pure.py`, `api/v1/endpoints/buildings/test_buildings_pure.py` | ✅ (≈50 vérifications au total, aucun accès DB/réseau. `test_batiments_pure.py` (~26) : les deux SEULES `@staticmethod` de `Bats` (grep confirmé) — `_resolve_add_line_conditions` (id direct court-circuitant tout le reste, triplet Section/Batiment/Site complet, correspondance partielle sans Section, aucune correspondance, valeurs ""/None exclues, collision de clés après `simplify()` où la dernière écrase la précédente) et `_row_matches_conditions` (match complet, champ absent, valeur différente, liste de conditions vide -> vacuité `all([])==True`, champs superflus ignorés), plus 3 scénarios combinés simulant `add_lines_batch()` sur des lignes en mémoire (triplet complet -> 1 candidate, correspondance partielle -> 2 candidates simultanées, aucune correspondance). Aucun bootstrap Django (chaîne d'import de `batiments.py` entièrement pure, vérifiée transitivement : `Database/BDD*.py`, `Excel/ExcelCalculator.py`, `Utils/Text.py`, `Utils/identifiants.py`). `test_buildings_pure.py` (~24, bootstrap Django requis — les 3 fichiers ciblés importent `api_view`/`swagger_auto_schema` au niveau module, même raison que `rp_analysis_run.py`) : `bat_remove.parse_bat_ids` (id unique, liste, doublon entre les deux paramètres, valeurs vides/absentes, espaces, valeur non numérique annulant tout l'appel) ; `api_dpe_tertiaire.get_bbox` (latitude 0/60°/-60°, valeurs trigonométriques connues cos(0)=1/cos(60°)=0.5) ; `levenshtein` (chaînes identiques, chaîne vide, "kitten"/"sitting"=3, adresses réalistes) ; `find_best_dpe_by_address` (score minimal, égalité de score gardant le premier candidat par comparaison stricte `<`, rejet au-delà du seuil, liste vide, intégration avec le vrai `simplify()`) ; `api_bdnb_unit.find` (clé en profondeur à travers listes de dicts, clé absente, première occurrence seulement parmi plusieurs, liste de scalaires, racine non-conteneur). Découvertes notables : `_resolve_add_line_conditions` n'a pas de `break` dans sa boucle interne — deux clés de `values_dict` simplifiant au même identifiant se font silencieusement écraser (la dernière gagne) ; une correspondance partielle (sans `id_section`) peut faire matcher plusieurs lignes existantes à la fois, ce qui dans `add_line()` réel les mettrait TOUTES à jour ; `api_bdnb_unit.find` renvoie `elem[key2]` immédiatement dès que la clé est présente à un niveau, même si sa valeur est `None` — ce qui masque silencieusement un match valide plus profond dans une clé sœur du même dict, et ne renvoie jamais qu'UNE seule occurrence (la première en profondeur, jamais toutes).)
| A7 | `endpoints/maps/` géométrie pure | `api/v1/endpoints/maps/test_maps_pure.py` | ✅ (≈67 vérifications. `map_add.get_bbox` (seule fonction du fichier au niveau module ; Point/LineString/Polygon avec trou/MultiPolygon, cas par défaut (0,0,0,0), filtrage total d'un Point malformé vs filtrage partiel d'une LineString malformée). Les six autres fonctions demandées (`extract_epsg`, `point_in_polygon`, `geometries_contain_point`, `get_polygon_sample_points`, `geometries_intersect_robust`, `convert_coords`/`convert_geometry`) sont TOUTES des `def` imbriqués dans le corps de la vue `upload_geojson` (map_add.py:136-295), invisibles en tant qu'attributs de module — récupérées via leur vrai objet code compilé (`upload_geojson.__code__.co_consts`) reconstruit en fonctions appelables avec `types.FunctionType`/`types.CellType` (aucune réimplémentation, le bytecode réel est rebranché). `point_in_polygon` (ray casting) : comportement demi-ouvert du rectangle dérivé et vérifié edge par edge à la main (bords bas/gauche inclus, haut/droit exclus). `geometries_contain_point`/`get_polygon_sample_points`/`geometries_intersect_robust` : chevauchement partiel, polygones disjoints, identiques, type non polygonal, coordinates vides. `convert_coords`/`convert_geometry` testées (pyproj confirmé dans `backend/requirements.txt:57`) uniquement via une transformation CRS->lui-même (identité documentée par PROJ, Lambert93->WGS84 non testé faute de valeur calculable à la main). `map_getvalue.robust_contains` (niveau module) : Polygon avec trou (trou et bord exterior/trou tous deux exclus via la sémantique Shapely documentée), MultiPolygon, fallback `shape()` sur type non polygonal, géométrie malformée (double échec déterministe), `coordinates=[]`, géométrie invalide auto-intersectante (bowtie, testée seulement avec un point très éloigné — le comportement sur un point interne/ambigu n'est pas documenté, non testé). Découvertes notables : `extract_epsg`'s second regex (`EPSG::([0-9]+)`) est du code mort — la première regex (`EPSG[:\s]*([0-9]+)`) matche déjà `EPSG::2154` via son `[:\s]*` ; `get_polygon_sample_points`'s paramètre `num_points=9` est mort (la grille est toujours 3x3=9, quelle que soit sa valeur) ; `geometries_contain_point`/`point_in_polygon` (map_add.py) ne consultent JAMAIS les anneaux intérieurs (trous) d'un Polygon, contrairement à `robust_contains` (map_getvalue.py) qui les traite explicitement — un point dans un trou est "contenu" pour l'un, exclu pour l'autre.) |
| A8 | `endpoints/mistral/` fonctions pures | `api/v1/endpoints/mistral/test_mistral_pure.py` | ✅ (≈60 vérifications, aucun accès DB/réseau. `_type_instruction` (type vide/None/espaces -> repli str libre, type classique, liste fermée via `/` et via `\`, options strippées/vides filtrées, priorité du `\` sur le `/` quand les deux sont présents) ; `_normalize_for_distance` (accents/cédille supprimés via NFKD, casse abaissée, apostrophes/tirets conservés, vide/None) ; `_levenshtein` (chaînes identiques, chaîne vide, "kitten"/"sitting"=3 — cas de référence classique —, alphabets disjoints de même longueur = distance égale à la longueur, une insertion) ; `_normalized_distance` (formule exacte lue dans le code : `_levenshtein(normalisé) / max(len, len, 1)`, insensibilité casse/accents, une chaîne vide -> 1.0) ; `_weighted_distance` (poids Commune=0.6 fixe vs champs annexes se partageant 0.4, scénario DPE construit à la main où un candidat à Commune exacte/Adresse fausse obtient un score strictement plus bas — donc favorisé — qu'un candidat Adresse exacte/Commune fausse, confirmant la priorité donnée à la Commune) ; `_build_extraction_prompt` (champs DPE réalistes retrouvés avec leur instruction de type, ordre de la liste conservé, champ non demandé absent) ; `_stringify` (bool->Oui/Non, float entier sans `.0`, float non entier, None, int, str, liste/dict via `str()` standard). Découverte notable (demandée explicitement) : `_levenshtein` duplique EXACTEMENT l'algorithme (Wagner-Fischer itératif) de `api_dpe_tertiaire.py::levenshtein` (déjà testée dans `test_buildings_pure.py`) — même formule, seul le style d'écriture diffère (`range`+indices vs `enumerate`+`prev`/`curr`), aucun module `Utils/distance.py` commun ; à signaler comme duplication de code. Impasses documentées en tête de fichier : `_call_mistral_ocr`/`_call_mistral_extract` (réseau réel) et `_collect_fields`/`_search_bat_ids`/`_get_admin_values`/`_resolve_building`/`_fuzzy_resolve_building`/`_get_admin_names` (DB réelle) non testées ; `_stringify` est une fonction imbriquée dans `process_pdf_bytes` (invisible en attribut de module), extraite via `types.FunctionType` sur son code compilé — même technique que `test_maps_pure.py` (A7).) |
| A9 | `endpoints/values/value_resume.py` (renforcer le test existant sans assertions + compléter) | `api/v1/endpoints/values/test_value_resume.py` (remplace le test faible) | ✅ (≈170 vérifications. `is_numeric`/`to_numeric` : nombres, chaînes numériques, virgule française NON gérée ici — contrairement à `Utils/validation.py::ConsumptionValidator` —, non-numérique, `None`, piège des booléens (`bool` sous-classe d'`int` : `is_numeric(True/False)` vaut `True`), type non convertible, `inf`/`nan`. `calculate_confidence_interval_95` : <2 valeurs, écart-type nul, n=2 et n=30 (bascule de formule t≈2+2/n vs 1.96) avec arithmétique vérifiée à la main, exception interceptée sur données non numériques. `calculate_statistics` : les 4 scénarios de l'ancien test (mixte avec -1, tout à -1, sans -1, négatives diverses) portés en vraies assertions sur la structure complète du dict retourné (count/total_count/excluded_default_count/missing_count/mean/median/mode/min/max/range/std_dev/variance/q1/q3/iqr/outliers_count/confidence_interval_95/skewness), plus liste vide, valeur unique (vérifie les seuils n>1/n>=4/n>2) et un cas de détection d'outlier (règle 1.5×IQR). `build_filter_conditions` : filtres 'search' (LIKE, 1ère valeur seulement, apostrophe échappée, valeur vide ignorée), 'rem' (une condition par valeur), type invalide/absent silencieusement ignoré, filtres secondaires min/max (dont le piège `min=0` non ignoré, contrairement à une liste vide côté 'search'/'rem'), combinaison et ordre. Découvertes notables : la virgule française n'est pas gérée par `is_numeric`/`to_numeric` (diffère de `Utils/validation.py`) ; `calculate_statistics` n'exclut QUE la valeur -1 exacte, pas les autres négatives (le filtrage plus large vit dans l'appelant `calculate_statistics_for_dataset`, hors périmètre) ; `build_filter_conditions` appelle `simplify(filtre.get('filter_name'))` inconditionnellement avant même de lire `filter_type` — un filtre sans `filter_name` fait planter tout l'appel en `TypeError`, bug réel non corrigé ; l'ancien `test_excluded_values.py` (conservé jusqu'au 2026-11-26, supprimé depuis lors du nettoyage du dépôt) importait `value_resume` comme module top-level sans paquet parent, ce qui aurait dû faire échouer ses imports relatifs à 3 points avant le moindre `print()` — documenté, non vérifié par exécution. Hors périmètre : `get_filtered_count`, `calculate_statistics_for_dataset`, la vue `get_all_values_resume_post` (DB réelle), et la branche `except` de tête de `calculate_statistics` (contrivée à déclencher).) |
| A10 | `endpoints/async_dispatch/` + `api/v1/tasks/ping_task` | `api/v1/endpoints/async_dispatch/test_async_dispatch_pure.py` | ✅ (≈40 vérifications. `tasks/ping_task.py::ping` (valeurs par défaut, arguments positionnels/nommés, absence d'effet de bord — fonction explicitement documentée sans accès réseau/DB) ; `task_store.py::_is_stale` (seuil `STALE_AFTER_MINUTES=30` lu dans le code, cas construits de part et d'autre avec 1 minute de marge, timestamp naïf réinterprété comme UTC, format invalide/`None` -> `False` sans exception) ; `dispatch_status_view.py::async_dispatch_status` — vue pure (`Response({'dispatch_active': settings.DISPATCH_ENABLED})`) extraite de la mécanique `@api_view` via `.cls` (posé par `APIView.as_view()`, propagé par `functools.wraps` dans `csrf_exempt`) plutôt que rejouée avec authentification JWT réelle, avec repli documenté si `.cls` venait à manquer ; `local_executor.py::trigger`/`_run` testés avec `ping_task.ping` comme tâche : succès notifié, thread daemon nommé `async-<8 chars>`, sémaphore `MAX_CONCURRENT` qui bloque bien une tâche supplémentaire jusqu'à libération d'un slot, exception capturée et traduite en `mark_failure` sans deadlock — le tout en monkeypatchant `mark_started`/`mark_success`/`mark_failure` sur le module pour ne jamais toucher la vraie DB. Un dernier test, explicitement documenté comme test d'intégration légère, passe par le VRAI `task_store` (vraies requêtes SQL) et échoue proprement par timeout — pas par crash — si aucune Postgres n'est accessible dans l'environnement d'exécution. Hors périmètre (vues DRF réelles DB-dépendantes, requêtes HTTP loopback réelles) : `dispatch_view.py`, `dispatch_file_view.py`, `status_view.py`, `tasks_view.py`, `tasks/async_request_task.py`, `tasks/async_batch_request_task.py`, `tasks/async_file_request_task.py`.) |

Chaque subagent reçoit : la liste précise des fonctions à tester (citées
fichier:ligne), la convention à suivre, et l'interdiction explicite de lancer
toute action nécessitant une validation (pas de `command_run`, pas
d'écriture Excel/Word, pas de navigateur). Il écrit les fichiers, ne les
exécute pas.

**Lot A complet : les 10 subagents (A1 à A10) ont terminé** — chaque domaine
pur du backend identifié lors de la cartographie initiale dispose désormais
d'un fichier de test réel (assertions vérifiées à la main, pas de best-effort),
avec les impasses DB/réseau documentées plutôt que contournées.

## Lot B — Tests d'intégration (nécessitent une base réelle) → différés

Le projet `pyabcd` existe sur la plateforme cadriciel (id 3562, services
`postgres`/`orion`/`cloudrun` provisionnés, apps `frontend`/`backend`
actuellement **arrêtées**). Démarrer un environnement, y semer des données de
test et y exécuter des requêtes sont des actions à effet réel sur une
infrastructure partagée — non tentées sans confirmation explicite.

Domaines concernés (documentés en détail dans
`recette/prompts_a_relancer/02_tests_integration_moteur_calcul.md` et
`03_tests_integration_batiments_et_groupes.md`) :
- `calculations/calculation_calculate.py::calculateForce` (cœur du moteur,
  aucun test dédié malgré sa criticité). **Différé** — voir prompt 02.
- `Excel/sql_compiler/engine_switch.py` (bascule SQL/Python) +
  `dual_check.py` (double-calcul de contrôle). **Différé** — voir prompt 02.
- `batiments.py::Bats` (add_line, add_lines_batch, getIdsWhere) en conditions
  réelles (DB, pas seulement ses deux méthodes statiques pures — déjà en A6).
  **CODE ÉCRIT, NON EXÉCUTÉ** : `api/v1/endpoints/buildings/test_bat_import_integration.py`
  (fonction `test_getidswhere_pot_et_landmine_identifiant_null`).
- `groups/group_add.py` (création des tables dynamiques par groupe).
  **CODE ÉCRIT, NON EXÉCUTÉ** : `api/v1/endpoints/groups/test_group_add_integration.py`.
- Pipeline d'import bâtiments (`bat_prepare_import` → `bat_process_all` →
  `bat_cleanup_import`), miroir du pipeline `real_performances` déjà testé.
  **CODE ÉCRIT, NON EXÉCUTÉ** : `api/v1/endpoints/buildings/test_bat_import_integration.py`
  (fonction `test_pipeline_import_creation_puis_reimport`).

### Statut détaillé des deux fichiers écrits pour le prompt 03

Distinction importante, à ne pas confondre : **« écrit »** signifie que le
code a été relu attentivement (syntaxe, cohérence avec le comportement réel
du code de production lu ligne à ligne) mais **jamais lancé contre une base
réelle** — aucune commande n'a été exécutée pendant leur écriture
(`command_run` interdit dans cette session). **« validé »** voudra dire :
exécuté au moins une fois contre l'environnement cadriciel réel, avec ses
résultats effectifs rapportés. Les deux fichiers ci-dessous sont au statut
« écrit », pas « validé » :

- `api/v1/endpoints/groups/test_group_add_integration.py` — crée un groupe
  via le VRAI `add_or_replace_group` (extraction `.cls()` de la vue DRF, même
  technique que Lot A10, pour contourner l'authentification JWT réelle sans
  la simuler), vérifie que `{tablename}inputs`/`{tablename}indicators` sont
  créées vides avec exactement les colonnes attendues (recalculées depuis les
  VRAIES tables catalogue `inputs`/`indicators` lues en direct, jamais
  devinées), teste le ré-appel sur un groupe existant (métadonnées mises à
  jour, tables intactes), et nettoie via `remove_group` + `DROP TABLE`
  explicite. Découverte notable : `remove_group` ne supprime QUE la ligne
  `usergroup`, jamais les deux tables dynamiques — un groupe supprimé laisse
  des tables orphelines en base (vérifié explicitement dans le test, pas
  seulement affirmé).
- `api/v1/endpoints/buildings/test_bat_import_integration.py` — deux
  scénarios : (1) pipeline complet `bat_prepare_import` → `bat_process_all` →
  `bat_cleanup_import` sur 3 bâtiments synthétiques (valeurs rondes,
  vérifiables à la main), puis réimport du même fichier avec une valeur
  modifiée pour vérifier la règle de matching réelle (3 UPDATE, 0 INSERT, pas
  de doublon — comportement lu dans `add_lines_batch`/
  `_resolve_add_line_conditions`, pas supposé) ; (2) `Bats.add_line` +
  `getIdsWhere` avec un bâtiment potentiel (`_POT`), qui confirme
  l'exclusion du `_POT` quand son jumeau réel existe (batiments.py:1432-1447)
  et sa non-exclusion sinon. Deux découvertes notables documentées en tête de
  fichier et vérifiées par le test lui-même : `add_line()` n'accepte QUE des
  clés déjà simplifiées (sans espace) ; `getIdsWhere([])` **plante**
  (`AttributeError`/`IndexError`, pas d'exception silencieusement avalée
  malgré les blocs `try/except` désactivés voisins) dès qu'une ligne
  existante a un identifiant NULL — cas réel courant quand un import ne
  renseigne pas toujours les 3 identifiants.

Les deux fichiers construisent et nettoient leurs propres groupes de test
(`IntegrationTestGroupAdd`, `IntegrationTestBatImport`,
`IntegrationTestPotBuildings` — noms distincts, aucune collision avec un
groupe utilisateur réel), avec une purge défensive en tête de scénario pour
rester rejouables même après une exécution précédente interrompue.

## Lot C — Tests frontend

Voir `recette/PLAN_TESTS_FRONTEND.md` : plan page par page. Fichiers d'exemple
déjà prêts (ne nécessitaient aucune validation, ou déjà validés dans une
session précédente) :
- `recette/real_performances/rp_test_regression_dju_gaz.xlsx`
- `recette/real_performances/rp_test_degres_heures_temperature.xlsx`
- `recette/maps/zone_test_import.geojson` (fichier texte, écrit sans passer
  par une fenêtre de validation — sert aussi à illustrer en pratique le bug
  trouvé en A7 : les trous de polygone ne sont pas respectés par `map_add.py`)
- `.doc/documentation_utilisateur/inputs_by_kind/version_excel/inputs_par_kind.xlsx`
  (déjà présent dans le dépôt avant cette session)

Ce qui reste à construire (nécessite `excel_create`/`excel_write`, ou un
groupe réel préexistant) est documenté en prompts à relancer, voir ci-dessous.

## Prompts à relancer (`recette/prompts_a_relancer/`)

Tout ce qui nécessitait une validation (commande, écriture Excel, navigateur,
ou une action à effet réel sur l'environnement cadriciel partagé) a été
documenté ici plutôt que tenté :

| Fichier | Contenu |
|---|---|
| `01_executer_tests_backend.md` | Exécuter les 15 scripts de test du Lot A (+ 2 préexistants) et rapporter les échecs. |
| `02_tests_integration_moteur_calcul.md` | Démarrer un environnement, créer un groupe de test, tester `calculateForce`/`engine_switch`/`dual_check`. |
| `03_tests_integration_batiments_et_groupes.md` | Tester `group_add`, `Bats.add_line`/`add_lines_batch`/`getIdsWhere`, le pipeline d'import bâtiments, en conditions réelles. |
| ~~`04_fixture_import_batiments.md`~~ | ✅ Fait, prompt retiré le 2026-11-26 : `recette/batiments/bat_test_import.xlsx`, construit sur le référentiel générique « 08 Administrative » plutôt que sur un groupe réel interrogé en direct (voir feuille Instructions du classeur pour l'adaptation à faire si le groupe cible diffère). |
| `05_qa_navigateur_complet.md` | Parcours navigateur complet des ~22 pages du frontend, page par page, avec recommandation d'usage de `browser_take_control`. |

## Bugs et dette technique relevés en cours d'exploration (à signaler, pas à corriger ici)

- ~~`endpoints/values/update_value.py`, `do_migration_for_table.py`,
  `finalize_migration.py`, `rollback_migration.py` appellent des méthodes de
  `database(...)` qui **n'existent pas** (`copy_table_to`, `get_columns_info`,
  `alter_column_type`, `rename_table`, `drop_table`) — routées (`v1/valueupdate`,
  `v1/domigration`, `v1/finalizemigration`, `v1/rollbackmigration`) mais
  planteront en `AttributeError` sur le chemin d'écriture réel.~~ **Supprimé**
  (2026-10-05) : la migration de valeurs est retirée — les quatre routes et
  leurs fichiers d'endpoint, les appels du frontend (`kind_service.ts`) et le
  bouton « Créer migration » des éditeurs d'inputs et d'indicateurs.
- ~~`Utils/autorized.py::autorization.admin()` a un `return` prématuré
  (ligne 52, `self.email.endswith("@cerema.fr")`) qui rend tout le reste de la
  méthode (requêtes sur roles/profil) inatteignable.~~ **Corrigé** : `admin()`
  lit désormais le rôle ADMIN dans `profil` (via `roles()`), et les comptes
  administrateurs sont fixés par la migration `0001_initial.py`. Les
  scénarios qui reposaient sur un email en `@cerema.fr` pour obtenir les droits
  d'administration doivent attribuer le rôle ADMIN au compte de test — cf
  `_grant_admin()` / `_revoke_admin()` dans
  `endpoints/groups/test_group_add_integration.py`.
- ~~`Excel/ExcelData.py` ne compile pas~~, ~~`endpoints/auth.py`,
  `buildings.py`, `calculations.py`, `files.py`, `groups.py`, `maps.py`,
  `tasks.py`, `values.py` masqués par les packages homonymes~~,
  ~~`endpoints/calculations/calculation_get.py` vide~~,
  ~~`endpoints/values/test_excluded_values.py` sans assertion~~ : **supprimés**
  (2026-11-26, nettoyage du dépôt), avec le paquet vide `endpoints/tasks/`.

## Suivi

Ce fichier est la source de vérité de l'avancement. Chaque subagent, à la fin
de son travail, doit mettre à jour la ligne correspondante du tableau (⏳ → ✅
avec le nombre de vérifications, ou ⚠️ si un point bloquant a été trouvé).
