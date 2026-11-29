# Audit export Excel multi-kind (kind_id = -1) — Phase 2 : correctifs et validation

**Statut : correctifs de l'écriture appliqués et validés (2026-08-04).** Réf. `to_do_excel_export.md`
— tâche 2 (partielle, cf. §4) et tâche 3 (partielle, cf. §4). Fait suite à
`EXCEL_EXPORT_AUDIT_PHASE1_REPORT.md` (analyse détaillée, 7 constats classés par sévérité).

**Décisions validées avec l'utilisateur (2026-08-04)** qui cadrent cette phase :
1. Corriger l'écriture (§2.1-2.5 du rapport Phase 1) **avant** de statuer sur une stratégie de
   réimport.
2. Pas de stratégie de réimport pour l'instant — cette phase ne construit ni ne modifie
   `ExcelReader`/`ExcelParser`/`ExcelSimplifier`/`calculation_add.py`. `kind_id=-1` reste bloqué
   côté API (`calculation_export.py:72-76`, non modifié).
3. `README_EXPORT.md` sera réécrit pour refléter le code corrigé (fait, cf. §5).

## 1. Correctifs appliqués

Tous les correctifs ci-dessous portent uniquement sur `backend/pyabcd/api/v1/Excel/excel_writter/`
(écriture). Rien côté import, rien côté API. Chaque correctif cible un constat précis du rapport
Phase 1.

### 1.1 `types.py:38-46` — `ExcelElement.__hash__`/`__eq__` incluent désormais `kind_id`

Corrige le constat §2.7 (Phase 1) : l'égalité reposait uniquement sur `excel_simple_name`, ambigu
entre kinds différents. Deux éléments de kinds différents à la même adresse d'origine sont
maintenant des clés de dict/set distinctes. Aucune régression possible en mode kind unique
(vérifié en base : 0 doublon `excel_simple_name` au sein d'un même `kind_id`, cf. rapport Phase 1
§2.7) ; corrige au passage `DatasDefaultWritter.default_to_input`
(`datas/datas_default_writter.py:23,40-58`), seul point du code qui utilisait un `ExcelElement`
comme clé de dict à travers plusieurs kinds.

### 1.2 `formula_generator.py` — résolution de cellule qualifiée par `kind_id`

Corrige les constats §2.2 et §2.3 (Phase 1), le cœur de la casse observée. Trois fonctions
modifiées pour accepter et propager un paramètre `kind_id` explicite tout au long de la récursion
(`convert_calculation_to_formula`, `_build_formula_from_ast`, `_replace_cell_references`,
`_replace_single_cell_reference`) :

- `_replace_single_cell_reference` tente désormais la clé qualifiée `kind_{kind_id}_{variante}`
  **avant** la clé nue, pour chaque variante testée. Cette clé existait déjà côté écriture
  (`add_mapping_category`/`add_element_mapping` l'écrivent sans condition depuis le début) mais
  n'était **jamais lue** — c'était du code mort côté résolution, cause racine du §2.3.
- La désambiguïsation reste un repli : si aucune clé qualifiée ne matche, la clé nue est
  retentée (comportement identique à avant pour le mode kind unique, où `kind_id=None` n'active
  jamais la branche qualifiée — aucune régression possible sur le chemin de production actuel).

### 1.3 `inputs_writter.py` — `excel_simple_to_simplified` devient `Dict[Tuple[int, str], str]`

Corrige le constat §2.2 (Phase 1) à la source : ce dict associait l'adresse brute d'un input à son
nom simplifié en itérant tous les kinds mélangés sans distinction, donc en écrasant silencieusement
les kinds partageant une même adresse (`sheet_Inputs!J2` = 9 champs différents selon le kind,
mesuré en Phase 1). Clé désormais `(kind_id, excel_simple_name)`. `Excel_writter.py:38` (annotation
de type) et les trois writers consommateurs (`datas_default_writter.py`,
`datas_calculated_writter.py`, `indicators_writter.py`) mis à jour pour enregistrer ce mapping via
`add_mapping_category(...)` (déjà kind-safe) au lieu de `update_mappings(...)` (fusion à plat,
incompatible avec des clés tuple).

### 1.4 `datas_fixes_writter.py` — métadonnées groupées par `(kind_id, feuille)`

Corrige le constat §2.4 (Phase 1) : les métadonnées étaient groupées par seul nom de feuille
source (`meta['sheet']`), partagé par plusieurs kinds (`sheet_Data` par les kinds {1,2,3,4,5,6},
etc., mesuré en Phase 1) — chaque kind récupérait donc les métadonnées de tous les kinds
partageant ce nom de feuille. `self.metadata_by_sheet` renommé `self.metadata_by_kind_sheet`, clé
`(kind_id, sheet)`, et les deux points d'usage (bornes `sheet_max_rows` et écriture effective)
filtrés sur le `kind_id` en cours de traitement.

### 1.5 `formula_generator.py` — parenthésage minimal dans `_build_formula_from_ast`

Corrige le constat §2.5 (Phase 1). Invariant appliqué : chaque valeur retournée par la fonction est
une unité syntaxiquement atomique (juxtaposable à n'importe quel opérateur sans ambiguïté) — une
feuille (référence/littéral) est atomique telle quelle (plus de parenthèses ajoutées), un appel de
fonction (`IF`/`AND`/`OR`/`NOT`/fonctions génériques) est atomique de par ses propres parenthèses
d'appel et ses virgules (plus de pack de parenthèses supplémentaire autour), seul un opérateur
infixe (`+ - * / & = <> < > <= >=` et `NEG`) ajoute exactement une paire de parenthèses autour de
son propre résultat. Cet invariant élimine les doubles/triples parenthésages observés en Phase 1
sans jamais sous-parenthéser (donc sans risque de changer le résultat calculé — chaque opérande
reste une unité complète et non ambiguë, juxtaposable en toute sécurité). Seule exception ajoutée :
un littéral négatif nu (ex. `-5`) reste parenthésé pour éviter un texte visuellement ambigu du
type `A--5`.

## 2. Méthode de validation

Même méthode qu'en Phase 1 : régénération d'un export réel (pas de relecture de code seule).
`Excel_writter(kind_id=None, group_id=5, create_new=True)` appelé directement en Python (le point
d'entrée HTTP reste bloqué, cf. décision §0) sur `bench_small` (100 bâtiments, 9 kinds), fichier
inspecté avec `openpyxl`. Comparaison systématique avant/après sur les quatre constats corrigés,
plus un test de non-régression sur le mode kind unique (`kind_id=1`, chemin de production actuel).

## 3. Résultats

| Constat (Phase 1) | Avant | Après |
|---|---|---|
| §2.3 formules référençant une feuille absente du classeur | 42 300 / 53 500 (79 %) | **0 / 53 501** |
| §2.2 `sheet_Defaults_5!J2` (kind 5, "COTATION Zone refuge") | `=IF(sheet_Inputs!CD2="",...)` — mauvais champ (colonne du kind 8) | `=IF(sheet_Inputs!J2="",...)` — bon champ, conforme à `input_mapping[5]` |
| §2.2 `sheet_Defaults_9!J2` (kind 9, "Contrôle espèces envahissantes") | `=IF(sheet_Inputs!CD2="",...)` — même mauvais champ que kind 5 | `=IF(sheet_Inputs!EW2="",...)` — bon champ, conforme à `input_mapping[9]` |
| §2.4 métadonnées kind 2 ("Electricité"/"Gaz") retrouvées dans `sheet_data_1` (kind 1) | présentes en `A172`/`B172` | absentes ; présentes uniquement dans `sheet_data_2` (leur propre feuille) |
| §2.5 longueur de formule max (`sheet_Defaults_1`, kind Canicule) | 8198 caractères (2 cellules au-dessus du seuil UI-éditable de 8192) | **7538 caractères (0 cellule au-dessus de 8192)** |
| §2.7 défauts "attendus" (calculés + motif *default*) manquants dans `default_mapping` | non quantifié en Phase 1 (paire testée non affectée par ce run) | **0 / 205 manquant**, sur l'ensemble des 9 kinds de `bench_small` (vérification exhaustive, pas juste la paire déjà testée) |

**Non-régression mode kind unique** (`kind_id=1`, chemin de production actuel, `bench_small`) :
14 401 formules, **0 référence cassée** (déjà le cas avant, confirmé inchangé), noms de feuilles
inchangés (`sheet_Defaults`, `sheet_data`, `sheet_hidden`, `sheet_indicators`, non suffixés), et
formule la plus longue de `sheet_Defaults!AJ101` réduite de longueur (parenthésage minimal
s'applique aussi en mode kind unique — même `FormulaGenerator`).

Suites de tests existantes sans rapport avec `excel_writter` (`test_formula_tree_builder.py`,
`sql_compiler/test_sql_compiler.py`, via `python manage.py test`) : toujours au vert, comme
attendu puisqu'aucun fichier du compilateur SQL n'a été touché par cette phase.

**Bruit résiduel sans rapport avec un bug** : ~534 messages `Référence non convertie` subsistent
dans les logs sur l'export multi-kind — tous des littéraux légitimes (`"Oui"`, `"Aucune"`, `FALSE`,
etc.) qui ne nécessitent aucune résolution ; le comportement de repli (renvoyer le littéral tel
quel) est déjà correct, seul le message de log est un faux positif préexistant (non introduit par
cette phase, non corrigé ici — hors périmètre des constats Phase 1).

## 4. Ce qui reste hors périmètre de cette phase

Conformément aux décisions validées : `kind_id=-1` reste bloqué côté API
(`calculation_export.py:72-76`, fichier non modifié), et aucune stratégie de réimport n'a été
construite. Le constat §3 de la Phase 1 (le réimport `/v1/calculationadd` ne supporte aucunement le
multi-kind — un seul `input_sheet`/`indicator_sheet`, un seul `kind_id` de sortie) reste donc entier
et non traité. La tâche 3 du to_do ("revalider le cycle complet export → réimport") n'est donc
validée que côté écriture (export produit désormais un classeur structurellement cohérent, sans
référence cassée ni mélange silencieux entre kinds) — le cycle complet réimport n'a pas de sens à
valider tant qu'aucun mécanisme de réimport multi-kind n'existe.

## 5. `README_EXPORT.md`

Réécrit pour refléter fidèlement le comportement réel du code après ces correctifs (noms de
feuilles `sheet_*_{kind_id}`, une feuille `sheet_Defaults_{kind_id}` distincte par kind avec
mention explicite du risque de valeurs par défaut divergentes entre kinds, statut "non réimportable
tel quel" du mode multi-kind) — voir le fichier lui-même pour le détail.
