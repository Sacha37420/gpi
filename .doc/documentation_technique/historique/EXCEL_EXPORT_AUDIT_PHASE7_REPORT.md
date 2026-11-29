# Audit export Excel — Phase 7 : opérateur `^`, `AVERAGE`, `ABS`

**Statut : implémenté et validé.** Demande du 2026-08-04 : l'opérateur `^` (utilisé par
`PUISSANCE`) n'est pas reconnu au réimport, et `AVERAGE` semble manquante.

## 1. Constats (vérifiés par test direct, pas seulement lecture de code)

- **`PUISSANCE(A1,2)` se parse correctement** (déjà mappé vers `POWER`, géré partout). Le vrai
  trou : **l'opérateur `^`** (`=A1^2`, la façon dont la plupart des utilisateurs écrivent une
  puissance dans Excel) — aucun pattern ne le reconnaissait dans
  `ExcelParser.parse_functions()` ; `=A1^2` échouait à l'import avec "syntaxe non reconnue".
- **`AVERAGE`** : `ExcelParser` normalise `MOYENNE` → `"AVERAGE"`, mais `ExcelCalculator`
  (ancien moteur, utilisé pour le repli SQL et l'import/export) ne reconnaissait que
  `"MEAN"` dans son dispatch — jamais `"AVERAGE"`. Le compilateur SQL (moteur par défaut) ne
  reconnaissait ni l'un ni l'autre. Une formule MOYENNE réimportée échouait donc au calcul,
  sur les deux moteurs.
- **Découverte en cours de route** : un 10ᵉ kind existe déjà en base
  (`id=50`, "Evaluation Occupation v2", 8 datas + 8 indicators), en plus des 9 kinds de
  `to_do_calculate.md`. Ses formules utilisent `AVERAGE` (confirmant l'utilité directe de ce
  correctif) et aussi `ABS` — **non implémentée non plus, sur aucun des deux moteurs** — et
  `RSQ` (régression statistique), non traitée ici (voir §4).

## 2. Correctifs

- **`ExcelParser.py`** : nouveau pattern d'opérateur `^` (priorité supérieure à `*`/`/`, comme en
  Excel), inséré avant les opérateurs `*`/`/`/`&` dans `parse_functions`. Mappé vers la même
  fonction `POWER` que `PUISSANCE(...)` — aucun autre fichier à toucher (déjà géré partout en
  aval).
- **`ExcelCalculator.py`** :
  - `AVERAGE` ajouté comme alias de `MEAN` dans le dispatch (`excel_mean` réutilisée telle
    quelle).
  - `ABS` ajoutée (nouvelle méthode `excel_abs`, sur le modèle de `excel_sqrt`/`excel_power`).
- **`sql_compiler/expression_compiler.py`** :
  - `_compile_average` (nouveau) : reproduit fidèlement une particularité de `excel_mean`
    (cas plat, le seul atteignable depuis le dispatch réel) — une valeur convertie à
    exactement 0 (y compris une cellule vide) est **exclue** du calcul de moyenne, ce qui n'est
    **pas** le comportement réel d'Excel (qui n'exclut que les cellules vides/texte, pas les
    zéros numériques) mais reproduit pour ne pas diverger de l'ancien moteur. Le cas de plages
    imbriquées (profondeur > 1) de `excel_mean` n'est pas répliqué — jamais rencontré dans une
    formule réelle à ce jour. Propagation NULL correcte (même garde `bool_or(v IS NULL)` que
    `_compile_minmax`).
  - `_compile_abs` (nouveau) : `abs()` direct, propagation NULL.

## 3. Validation

`^` : testé directement avec `ExcelParser` — `A1^2` → `POWER(A1,2)` ; `2^A1^2` →
`POWER(POWER(2,A1),2)` (associativité gauche, comme Excel) ; `(A1+1)^2` → formule correcte avec
parenthèses.

`AVERAGE`/`ABS` : comparés directement contre `ExcelCalculator` (la référence, comme le fait déjà
`test_sql_compiler.py` pour les autres fonctions) :

| Cas | Python (ancien moteur) | SQL |
|---|---|---|
| `AVERAGE(3,4,5)` | 4.0 | 4 ✓ |
| `MEAN(3,4,5)` (inchangé) | 4.0 | 4 ✓ |
| `AVERAGE(3,4,0,5)` (zéro exclu, parité avec la bizarrerie de l'ancien moteur) | 4.0 | 4 ✓ |
| `AVERAGE(0)` (repli sur 0 quand tout est exclu) | 0 | 0 ✓ |
| `ABS(-5)`, `ABS(5)`, `ABS(0)`, `ABS(-3.5)` | 5.0 / 5.0 / 0.0 / 3.5 | identiques ✓ |
| Propagation NULL (opérande calculé en échec) | — | `NULL`, pas d'exclusion silencieuse ✓ |

**Non-régression** : `test_sql_compiler.py` repasse sans nouvelle erreur (seul le kind 50 échoue,
sur `RSQ` uniquement — `AVERAGE`/`ABS` de ce même kind compilent désormais). Cycle complet
export→réimport→recalcul revalidé sur les 9 kinds (méthode Phases 3-6) : toujours 0 divergence.

## 4. Non traité — à signaler

Le kind 50 ("Evaluation Occupation v2") utilise aussi `RSQ` (coefficient de détermination R²,
régression statistique) — **non implémentée sur aucun des deux moteurs**. Fonction sensiblement
plus complexe (opère sur deux séries de valeurs, pas un scalaire) que `^`/`AVERAGE`/`ABS` ; pas
traitée dans cette phase, à discuter avec l'utilisateur avant implémentation.

## 5. Fichiers modifiés

- `backend/pyabcd/api/v1/Excel/ExcelParser.py`
- `backend/pyabcd/api/v1/Excel/ExcelCalculator.py`
- `backend/pyabcd/api/v1/Excel/sql_compiler/expression_compiler.py`
