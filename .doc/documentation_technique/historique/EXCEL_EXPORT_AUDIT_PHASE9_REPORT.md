# Audit export Excel — Phase 9 : RSQ + vérification détaillée des bâtiments potentiels

**Statut : RSQ implémenté et validé ; mécanisme des potentiels vérifié en détail, aucun nouveau
bug trouvé.** Suite à la Phase 7 (kind 50 bloqué sur `RSQ`) et à la demande de vérification
détaillée du mécanisme "potentiel" (Phase 8).

## 1. Bâtiments potentiels (`_POT`) — vérification détaillée

Demande : vérifier en détail, au-delà du bug déjà corrigé en Phase 8 (JSON de réimport sans
`potential_form`). Parcours du code (pas seulement le formulaire offline) :

- **`Bats.add_line`** (`batiments.py:851`) — générique, aucune logique spécifique à `_POT` : cherche
  une ligne existante par les colonnes identifiantes (`L_identifiants`), crée si absente, met à
  jour sinon. Un triplet `..._POT` ne correspondant jamais à une ligne existante, il est donc
  toujours **créé** comme une entrée à part entière — confirmé par test direct (`add_line` appelé
  avec un triplet `_POT`, `operation: 'created'`).
- **Convention de suffixe cohérente**, vérifiée dans les 3 endroits qui la manipulent :
  `offline-templates.ts::syncPotIds` (génère `site + '_POT'` etc.), `batiments.py::getIdsWhere`
  (exclut un bâtiment `_POT` des résultats de recherche générique **si son jumeau réel est présent
  dans le même résultat** — comportement documenté et intentionnel, cf.
  `frontend/src/app/pages/public-access/ACCES_POTENTIEL.md`), et
  `value_building_values_public.py` (accès public : reconstruit `{id}_POT` pour retrouver le
  jumeau potentiel). Un indexage de `L_identifiants` dans ce dernier fichier
  (`L_identifiants[2]`/`[1]`/`[0]` associés à site/bâtiment/section) avait l'air suspect à première
  vue — **vérifié et confirmé correct** : `L_identifiants` est défini dans l'ordre inverse
  (`["Id Section", "Id Batiment", "Id Site"]`, `identifiants.py`), donc `[2]` désigne bien "Id
  Site". Pas un bug, juste un ordre d'indices contre-intuitif.
- **Limite inhérente notée, non corrigée** (pas un bug rapporté, une caractéristique à connaître) :
  `getIdsWhere` n'exclut un `_POT` que si son jumeau réel figure **dans le même résultat de
  recherche filtré** — une recherche dont les critères sont satisfaits par l'un des deux jumeaux
  mais pas l'autre ne l'exclura pas.

**Conclusion : aucun nouveau bug trouvé.** Le seul défaut de la chaîne "potentiels" identifié à ce
jour reste celui déjà corrigé en Phase 8 (rejet à tort du JSON sans `potential_form`).

## 2. RSQ

Formule réelle du kind 50 (seul appel RSQ connu à ce jour) :
`RSQ(Donnees!G2:N2, Feuil1!B2:I2)` — deux plages d'une seule ligne, 8 cellules chacune.

### Implémentation

- **`ExcelCalculator.py`** : `excel_rsq` (nouvelle méthode) — aplatit les deux arguments (chacun
  potentiellement une liste imbriquée, cf. `interprete_value` pour une plage), calcule le
  coefficient de corrélation de Pearson par la formule usuelle
  (covariance / racine du produit des variances), retourne son carré.
- **`sql_compiler/expression_compiler.py`** : `_compile_rsq` — utilise l'agrégat **natif**
  PostgreSQL `regr_r2(Y, X)` (norme SQL, même ordre d'arguments — dépendante puis indépendante —
  qu'Excel `RSQ`), plus robuste et numériquement plus stable qu'un recalcul manuel. Même garde de
  propagation NULL que `_compile_minmax`/`_compile_average`
  (`bool_or(y IS NULL OR x IS NULL) THEN NULL`) pour ne pas laisser PostgreSQL ignorer
  silencieusement une paire en échec (comportement par défaut des agrégats de régression SQL,
  contraire à la convention de ce fichier).

### Validation

Comparaison directe ancien moteur vs SQL (même méthode que `test_sql_compiler.py`), 4 cas dont la
forme exacte du kind 50 :

| Cas | Python | SQL | Écart |
|---|---|---|---|
| Forme du kind 50 (8 vs 8 valeurs) | 0.9047619047619048 | 0.904761904761905 | < 1e-9 |
| Corrélation parfaite | 1.0 | 1 | 0 |
| Anticorrélation parfaite | 1.0 | 1 | 0 |
| Données aléatoires (10 valeurs) | 0.027018719037122305 | 0.0270187190371223 | < 1e-9 |

`test_sql_compiler.py` (suite complète, y compris le test de fumée par kind) : **tous les tests
passent, kind 50 inclus** — c'était le seul échec restant en Phase 7, désormais résolu. Le kind 50
("Evaluation Occupation v2") compile et s'exécute intégralement sur le compilateur SQL, sans
aucune fonction non supportée restante.

## 3. Fichiers modifiés

- `backend/pyabcd/api/v1/Excel/ExcelCalculator.py`
- `backend/pyabcd/api/v1/Excel/sql_compiler/expression_compiler.py`

Aucun fichier touché pour la vérification des potentiels (§1) — vérification pure, rien à
corriger au-delà du correctif déjà appliqué en Phase 8.
