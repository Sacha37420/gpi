# Audit export Excel — Phase 5 : correction de la cause racine du Bug C

**Statut : corrigé et validé.** Fait suite à `EXCEL_EXPORT_AUDIT_PHASE4_REPORT.md` §3 ("Bug C" —
signalé mais non corrigé à l'époque, en attente d'une décision de conception).

## 1. Rappel du problème

`DataSplitter` ne suivait les dépendances d'une `datas` que vers `inputs`/`datas` — jamais vers un
`indicator`. Une donnée dont la formule référence un indicateur du même kind (1 cas trouvé sur
~2288 données, kind 1 uniquement : `sheet_local_hidden!X2`) était donc classée `FIXED` (constante)
au lieu de `CALCULATED`. Conséquence : `DatasFixedWritter` tentait de la précalculer une seule fois
sans les indicateurs dont elle dépend réellement, échouait silencieusement, et figeait `0` — une
valeur unique, identique pour les 100 bâtiments du fichier exporté (vérifié : la formule de
l'indicateur qui en dépend, `=sheet_data!$X$324`, était strictement identique lignes 2 à 101).

## 2. Correctif

Deux volets, tous deux nécessaires (corriger seulement la classification sans résoudre l'ordre
d'écriture aurait juste déplacé le problème — une référence en avant irrésolvable) :

### a. `DataSplitter` reconnaît les dépendances vers les indicateurs

`data_splitter.py` : `DataSplitter.__init__` accepte désormais un paramètre `indicators` ;
`self.all_simple_names` inclut leurs `excel_simple_name` ; `resolve_statuses` ajoute
`has_indicator_dep`, traité comme `has_input_dep` (suffisant à lui seul pour classer `CALCULATED` —
un indicateur n'est jamais une constante de compilation, il dépend toujours in fine des inputs du
bâtiment).

### b. Résolution de l'ordre d'écriture — réservation anticipée des positions d'indicateurs

Contrainte : `Excel_writter.__init__` écrit les données par défaut/calculées **avant** les
indicateurs (`_write_default_datas_sheets`/`_write_calculated_datas_sheets` avant
`_write_indicators_sheets`) — sens naturel dans l'immense majorité des cas (indicateur dépendant de
données), mais qui rend une référence en avant (donnée dépendant d'un indicateur) irrésolvable au
moment d'écrire la donnée : le mapping des cellules d'indicateurs n'existe pas encore.

Plutôt que de restructurer l'ordre d'écriture (risque : casser le sens courant), ajout d'une
méthode `Excel_writter._precompute_indicators_mapping()`, appelée juste après l'écriture des
données fixes et avant les données par défaut/calculées : elle **réserve les adresses de cellule**
de tous les indicateurs (même regroupement par `kind_id`, même ordre, même numérotation de colonne
que `IndicatorsWritter`, mais aucune formule écrite — une pure question de bookkeeping, Excel ne se
soucie pas de l'ordre d'écriture des cellules dans le fichier). `DatasDefaultWritter` et
`DatasCalculatedWritter` reçoivent ce mapping anticipé (`indicators_mapping`, nouveau paramètre
optionnel) et l'enregistrent dans `FormulaGenerator` comme les autres catégories. `IndicatorsWritter`
recalcule ensuite exactement le même mapping (déterministe, même liste, même ordre) au moment
d'écrire les formules réelles — aucune duplication de logique métier, juste une réservation
d'adresses en double appliquée deux fois de façon strictement identique.

## 3. Validation

Même méthode que les Phases 3-4 (export réel → réimport via l'endpoint réel → recalcul
`ExcelCalculator` original vs réimporté → comparaison par nom d'indicateur, transaction annulée).

- **Kind 1** : `sheet_local_hidden!X2` reclassée `CALCULATED` (vérifié : `el.status ==
  ElementStatus.CALCULATED`). L'indicateur qui en dépend référence désormais
  `=sheet_hidden!A2`/`A3`/`A4`... (relatif, varie par ligne/bâtiment) au lieu de
  `=sheet_data!$X$324` (constant). Formule de la donnée elle-même vérifiée directement dans le
  classeur exporté : `=IF((sheet_indicators!A2=(-1)),(-1),IF((sheet_indicators!B2=(-1)),(-1),...))`
  — les 4 dépendances vers d'autres indicateurs sont correctement résolues.
- **Les 9 kinds réimportent maintenant avec 0 divergence, 0 indicateur perdu, 0 indicateur en
  trop** (kind 1 inclus, pour la première fois).
- **Testé sur 5 bâtiments** de `bench_small` pour kind 1 spécifiquement (au-delà du bâtiment unique
  des phases précédentes) : tous identiques entre original et réimporté. Limite connue : les 100
  bâtiments synthétiques de `bench_small` valent tous `-1` pour cet indicateur précis (branche
  court-circuit de l'`IF`) — la branche "somme pondérée" n'a pas pu être exercée numériquement sur
  ce jeu de données, mais sa formule générée a été inspectée directement et résout correctement
  toutes ses références (4 indicateurs en relatif + 5 poids `sheet_data` en absolu).
- **Non-régression** : mode `kind_id=-1` toujours à 0 référence cassée (53 601 formules) ; les 9
  exports kind par kind gardent les mêmes noms de feuilles qu'avant (`sheet_Ref`, `sheet_Inputs`,
  `sheet_data`, `sheet_Defaults`, `sheet_hidden`, `sheet_indicators`).

## 4. Fichiers modifiés

- `backend/pyabcd/api/v1/Excel/excel_writter/datas/data_splitter.py`
- `backend/pyabcd/api/v1/Excel/excel_writter/Excel_writter.py`
- `backend/pyabcd/api/v1/Excel/excel_writter/datas/datas_default_writter.py`
- `backend/pyabcd/api/v1/Excel/excel_writter/datas/datas_calculated_writter.py`

## 5. Bilan cumulé (Phases 1-5)

Sur le périmètre couvert par cet audit (export `kind_id>0` et `kind_id=-1`, hors réimport
multi-kind qui reste hors scope, décision utilisateur du 2026-08-04) : les 9 kinds réimportent
désormais chacun avec 0 divergence de valeur, et le mode `kind_id=-1` produit un classeur sans
référence cassée ni mélange de données entre kinds. `calculation_export.py` reste inchangé
(`kind_id=-1` toujours bloqué côté API).
