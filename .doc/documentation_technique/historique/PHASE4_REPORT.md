# Phase 4 — Nettoyage : bascule effective par défaut

**Statut : bascule activée par défaut pour les 9 kinds depuis le
2026-08-04**, décision explicite de l'utilisateur après validation du rapport
de parité Phase 3. Réf. `to_do_calculate.md` — Phase 4 §1 ("retirer l'ancien
chemin `ExcelCalculator` du chemin d'exécution du calcul... le garder pour
l'import/ré-export Excel").

## 1. Ce qui a changé

- `backend/pyabcd/api/v1/Excel/sql_compiler/engine_switch.py` : `SQL_ENGINE_KINDS`
  absent de l'environnement (nouveau défaut de production) → tous les kinds
  passent par le compilateur SQL dans `calculateForce`. Deux échappatoires
  conservées : `SQL_ENGINE_KINDS=` (vide) force l'ancien moteur pour tout ;
  `SQL_ENGINE_KINDS=8,3` (liste) revient au comportement Phase 3 (bascule
  progressive kind par kind).
- `ExcelCalculator.py` et `basic_extraction.py` (classe `Calculation`) :
  conservés dans le code, annotés "MOTEUR ARCHIVÉ" — ne sont plus le chemin
  principal de `calculateForce`, mais restent utilisés pour (a) le repli
  automatique en cas d'erreur SQL, (b) l'import/ré-export Excel.
- Portée strictement limitée à `calculateForce` (les 9 kinds). Le chemin
  parallèle `batiments.py`/`Bats` (utilisé par `add_line`/
  `recalculate_building`) n'est pas concerné — hors périmètre de
  `to_do_calculate.md`, non modifié.

## 2. Divergence trouvée pendant la validation du nouveau défaut — détail complet

La Phase 3 avait validé 0 divergence, mais uniquement en appelant
`calculateForce(kind_id, ...)` **kind par kind, isolément** (méthode de
`phase3_parity_check.py`). Avant d'activer le défaut, validation du **vrai
point d'entrée production** : `calculateForce(-1, bat_ids, group_id)`, qui
traite les 9 kinds dans une seule boucle séquentielle. Cette méthode a
immédiatement révélé une divergence que la Phase 3 n'avait pas pu voir.

**Constat (bench_small, 100 bâtiments, avant correctif) : 800 divergences**,
toutes sur 8 cellules de la même famille (`facteurdmissiondurseaudechaleur/
froidurbaindelanne[un/deux/trois/quatre]`), sur les 9 kinds testés.

Exemple représentatif :

| Kind | Bâtiment | Cellule | Valeur Python | Valeur SQL |
|---|---|---|---|---|
| 2 (Carbone) | 1 | facteurdmissiondurseaudechaleururbaindelannenquatr | `""` | `0.27` |
| 2 (Carbone) | 10 | facteurdmissiondurseaudechaleururbaindelannenquatr | `""` | `0.27` |
| 2 (Carbone) | 11 | facteurdmissiondurseaudechaleururbaindelannentrois | `""` | `0.27` |

(idem pour les 100 bâtiments × 8 cellules — l'input optionnel correspondant
est vide sur toutes les données de test.)

### Cause racine (confirmée par instrumentation directe, pas une hypothèse)

**Pas un bug du compilateur SQL** — un bug préexistant dans l'ancien moteur,
`basic_extraction.py::Calculation.__calculate` (avant correctif, ~ligne
126-135), qui ne se déclenche que sur le chemin multi-kind (jamais exercé par
les tests isolés de la Phase 3).

`ExcelCalculator.__init__` pré-remplit `calculations_values` avec **tous les
inputs bruts** (y compris `None` → `""`), en plus des valeurs calculées par
formule. La boucle de correspondance Default/Validation→Input de
`__calculate` itérait sur `calc_result['calculated_values']` (inputs bruts +
formules confondus) et appliquait `key.replace(def_sheet_name, inp_sheet_name)`
**sans vérifier que `key` commence réellement par un préfixe
`Default_sheet_name`**. Pour une clé d'input brut (ex. `sheet_Inputs!AM2`),
aucun `def_sheet_name` n'apparaît dans la chaîne : `.replace()` est un no-op,
et le test `key.replace(...) in self.input_mapping` réussit trivialement
(une clé d'input brut est par construction dans `input_mapping`). Résultat :
**chaque input brut vide était aussi écrit comme "valeur par défaut"** sous
son propre nom de colonne.

Le kind 2 a une vraie formule Validation sur cette colonne
(`IF(Inputs!AM2="", Data!D9="0.27", Inputs!AM2)`) qui écrit correctement
`0.27`. Le kind 3 réutilise la **même colonne physique d'input** (adresse
`AM2`, "Facteur d'émission... année N-4" — les 9 kinds partagent une seule
table `{groupe}inputs`) sans avoir de formule Validation dessus, mais son
input brut passait quand même le test ci-dessus et écrivait `""` sur la même
colonne partagée de la table `{groupe}default`. Comme kind 3 est traité
**après** kind 2 dans la boucle (`calculateForce(-1,...)`, ordre 1→9), son
écriture **écrasait** la valeur correcte de kind 2 — dernier kind exécuté
gagne sur une colonne `default` partagée entre plusieurs kinds.

Le compilateur SQL, lui, ne génère cette colonne que pour le kind qui a
réellement une formule dessus (vérifié : seul kind 2) — sa valeur `0.27`
était donc en réalité la valeur **correcte** au sens de la formule Excel.

### Correctif appliqué

`basic_extraction.py::Calculation.__calculate` — la boucle exige maintenant
que `key` commence réellement par un `def_sheet_name` avant toute
substitution ; le suffixe est ensuite recombiné avec chaque
`inp_sheet_name` candidat (résultat identique à l'ancien `.replace()` pour
les correspondances légitimes, mais plus de faux positif sur les clés
d'input brut). Portée : uniquement l'ancien moteur (conservé pour repli
automatique + import/export Excel) ; le compilateur SQL n'était pas
concerné.

### Revalidation après correctif — chemin multi-kind réel (`calculateForce(-1,...)`)

Méthode : `phase4_dump_group_calc.py` calcule tous les bâtiments d'un groupe
via le vrai point d'entrée `calculateForce(-1, bat_ids, group_id)`, une fois
moteur Python forcé (`SQL_ENGINE_KINDS=` vide) et une fois nouveau défaut
(`SQL_ENGINE_KINDS` absent → SQL), puis dumpe l'état complet des tables
`indicators`/`default`. `phase4_compare_dumps.py` compare cellule par
cellule (tolérance 1e-9).

| Groupe | Bâtiments | Comparaisons | Divergences |
|---|---:|---:|---:|
| bench_small | 100 | 29 800 | **0** |
| bench_medium | 5000 | 1 490 000 | **0** |
| **Total** | | **1 519 800** | **0** |

## 3. Enseignement méthodologique

Le rapport de parité Phase 3 (0 divergence, 1 254 600 comparaisons) reste
correct pour ce qu'il a réellement testé — mais sa méthode (kind par kind,
isolé) ne pouvait pas détecter une classe entière de bugs d'interaction
inter-kinds sur les tables partagées (`{groupe}default`/`{groupe}indicators`).
Le chemin multi-kind (`calculateForce(-1,...)`) est pourtant celui utilisé en
production dès que `kind_id` n'est pas précisé. Cette validation
supplémentaire (§2 ci-dessus) comble cet angle mort avant l'activation du
défaut.

## 4. Retrait du mode `performance_mode`/sampling (`to_do_calculate.md` Phase 4 §2)

`calculate_statistics_for_dataset`/`get_all_values_resume_post`
(`value_resume.py`) avaient un mode `fast`/`full`/`auto` qui échantillonnait
(`sample_size`, défaut 50 000, max 100 000) au-delà d'un certain volume. Le
document demandait de prouver son inutilité par la mesure avant retrait :
Phase 1 avait déjà mesuré 3.15 s / 16 requêtes SQL pour 2 paramètres sur
50 000 bâtiments (`bench_large`) après le passage à `getValuesForIds` (fetch
en une requête, cf. `PHASE1_REPORT.md`), largement sous un seuil
problématique. L'utilisateur a confirmé explicitement que l'échantillonnage
était devenu superflu (2026-08-04) ; retrait effectué sur cette base :

- Suppression de `sample_size`/`performance_mode` (requête, réponse,
  paramètres Swagger) et de `get_data_size_info` (n'était utilisée que pour
  la décision `auto`, devenue sans objet).
- `calculate_statistics_for_dataset`/`get_filtered_count` simplifiées : le
  paramètre `limit`, toujours `None` en pratique, est retiré de leur
  signature.
- Test fonctionnel : `bench_value_resume.py` sur `bench_medium` (5000
  bâtiments) après retrait — 0.20 s, 14 requêtes SQL, aucune erreur.

## 5. Fichiers livrés

- `backend/pyabcd/api/v1/Excel/sql_compiler/engine_switch.py` (nouveau défaut
  "SQL pour tous les kinds")
- `backend/pyabcd/api/v1/Utils/basic_extraction.py` (correctif du bug de
  mapping Default/Validation→Input + annotation "moteur archivé")
- `backend/pyabcd/api/v1/Excel/ExcelCalculator.py` (annotation "moteur
  archivé")
- `backend/pyabcd/api/v1/endpoints/calculations/calculation_calculate.py`
  (commentaire mis à jour, plus de changement fonctionnel)
- `backend/pyabcd/scripts/phase4_dump_group_calc.py`,
  `backend/pyabcd/scripts/phase4_compare_dumps.py` (outils de revalidation
  multi-kind, réutilisables)
- `backend/pyabcd/api/v1/endpoints/values/value_resume.py` (retrait du mode
  sampling), `backend/pyabcd/scripts/bench_value_resume.py` (appel mis à jour)
- Ce rapport
