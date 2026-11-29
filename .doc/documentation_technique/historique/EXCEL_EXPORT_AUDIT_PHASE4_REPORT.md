# Audit export Excel — Phase 4 : correctifs Bug A / Bug B et validation

**Statut : Bug A et Bug B corrigés et validés sur les 9 kinds. Un 3ᵉ bug (Bug C) découvert au
passage, non corrigé.** Fait suite à `EXCEL_EXPORT_AUDIT_PHASE3_REPORT.md`.

## 1. Correctifs appliqués

### Bug A — `ExcelSimplifier.py:27`

`sheet_name` (jamais défini) remplacé par `x.split("!")[0]` — même motif que la branche `dict`
juste en dessous. Une ligne.

### Bug B — plages larges corrompues à l'export (`formula_generator.py`)

Trois changements, tous dans `formula_generator.py` :

1. **Validation systématique de toute plage résolue** (`_replace_cell_references`) : au lieu de
   supposer que la reconstruction naïve (début/fin résolus indépendamment) est correcte, on la
   compare désormais à la résolution cellule par cellule de la plage d'origine
   (`_expand_range_cells`). Si elles coïncident (cas normal — `sheet_data`/`sheet_data_{kind_id}`,
   qui préserve les positions d'origine), la plage compacte est gardée telle quelle.
2. **Repli en liste de cellules** si la validation échoue et que le contexte l'admet (argument
   d'une fonction séparée par virgules — `SUM`, `AND`, etc.) : `SUM(A2:L2)` devenu incohérent après
   export devient `SUM(A2,B2,C2,...,L2)` — toujours correct, juste moins compact.
3. **Échec explicite** si la validation échoue pour l'argument tableau de `VLOOKUP`/`HLOOKUP` (2ᵉ
   argument) — une liste ne s'y substitue pas syntaxiquement, et laisser passer une plage fausse
   produirait une formule silencieusement incorrecte. `_is_geometry_preserving_sheet` restreint
   explicitement les tableaux valides à `sheet_data`/`sheet_data_{kind_id}`.

**Régression trouvée et corrigée pendant la validation** : le repli en liste de cellules
(sans `:`) rendait invisible la détection existante "cette branche `+`/`SUM` contient une plage,
donc utiliser `SUM()` plutôt que `+`" (qui inspectait le texte résolu à la recherche d'un `:`).
Corrigé en détectant la plage sur l'**AST d'origine** (avant résolution) plutôt que sur le texte
résolu — plus robuste, ne dépend plus de la forme du texte de sortie.

## 2. Validation — méthode identique à la Phase 3

Même protocole que `PHASE3_REPORT.md` §Méthode (export réel, réimport via le vrai endpoint HTTP
sous un kind temporaire, recalcul par `ExcelCalculator` original vs réimporté, comparaison par nom
d'indicateur, transaction annulée). Réexécuté sur les 9 kinds.

| Kind | Avant (Phase 3) | Après correctifs |
|---|---|---|
| 1 (Canicule) | Crash au parsing (Bug A) | Parse OK ; 9/10 indicateurs identiques, **1 divergence — Bug C, voir §3** |
| 2 | 4/4 OK | 4/4 OK (inchangé) |
| 3 | 4/4 OK | 4/4 OK (inchangé) |
| 4 (Fortes pluies) | 5/6 OK (Bug B) | **6/6 OK** |
| 5 | 8/8 OK | 8/8 OK (inchangé) |
| 6 | 6/6 OK | 6/6 OK (inchangé) |
| 7 | 12/12 OK | 12/12 OK (inchangé) |
| 8 (Administrative) | 0/1 OK (Bug B) | **1/1 OK** |
| 9 | 6/6 OK | 6/6 OK (inchangé) |

Bug A et Bug B confirmés corrigés : kind 1 réimporte sans crash, kind 4 et kind 8 réimportent
maintenant avec des valeurs identiques à l'original. Aucune régression sur les 6 kinds déjà
parfaits en Phase 3.

## 3. Bug C (nouveau, découvert par cette validation, **non corrigé**)

Sur kind 1, un seul indicateur diverge : `COTATION Sensibilité canicule`
(`sheet_local_visible!E2`) — original `-1.0`, réimporté `0`.

**Cause : `DataSplitter` (`data_splitter.py`) ne connaît pas les dépendances vers des
indicateurs.** La donnée intermédiaire dont dépend cet indicateur
(`sheet_local_hidden!X2`, un `IF` en chaîne) référence à la fois des cellules de données fixes
(`sheet_local_data!A42..E42`) et **d'autres indicateurs du même kind**
(`sheet_local_visible!A2..D2`). `DataSplitter._collect_dependencies`/`self.all_simple_names` ne
suit que `inputs ∪ datas` — les indicateurs référencés sont invisibles pour lui, donc cette donnée
est classée `FIXED` (constante) au lieu de `CALCULATED` (dépend de valeurs qui varient par
bâtiment).

Conséquence concrète, vérifiée sur le classeur exporté lui-même (**avant même le réimport**) :
`DatasFixedWritter._compute_all_values` tente de calculer cette "constante" avec
`ExcelCalculator(inputs={}, ...)` — sans les indicateurs dont elle dépend, donc sans jamais
pouvoir la résoudre — et `DatasFixedWritter._process_kind_id` retombe silencieusement sur
`computed_values.get(data.excel_simple_name, 0)` : **`sheet_data!X324` contient littéralement `0`
dans le fichier exporté**, au lieu de la vraie valeur (qui dépend du bâtiment). Vérifié :
`el.status == ElementStatus.FIXED` pour cet élément, `is_default=False`.

**Portée non déterminée précisément** : les 8 autres kinds sont passés à 100% sur ce test (donc ce
pattern précis — donnée dépendant d'un indicateur — n'affecte pas leurs indicateurs finaux sur ce
bâtiment), mais rien ne garantit qu'aucune autre donnée de kind 1 (ou d'un autre kind, sur un autre
bâtiment/une autre formule) ne soit affectée par le même mécanisme — non balayé exhaustivement.

**Non corrigé** : contrairement à Bug A/B, la correction nécessite une décision de conception
(faire connaître les indicateurs à `DataSplitter`, et/ou faire échouer bruyamment
`DatasFixedWritter` plutôt que retomber sur `0` silencieusement) qui n'a pas été validée avec
l'utilisateur.

## 4. Fichiers modifiés

- `backend/pyabcd/api/v1/Excel/ExcelSimplifier.py` (Bug A)
- `backend/pyabcd/api/v1/Excel/excel_writter/formula_generator.py` (Bug B)

Aucun autre fichier touché. Scripts de test jetables dans le scratchpad de session (non versionnés,
transactions annulées).
