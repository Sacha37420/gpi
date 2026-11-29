# Prompt à relancer — tests d'intégration bâtiments & groupes

## Pourquoi ce prompt existe

Trois éléments centraux nécessitent une vraie base pour être testés
sérieusement, et n'ont aucun test dédié aujourd'hui (seules leurs méthodes
statiques pures sont couvertes, Lot A6) :
- `groups/group_add.py` — création des tables dynamiques par groupe
  (`{tablename}inputs/indicators`).
- `batiments/batiments.py::Bats` — `add_line`, `add_lines_batch`,
  `getIdsWhere` en conditions réelles (pas seulement `_resolve_add_line_conditions`/
  `_row_matches_conditions`, déjà testées).
- Le pipeline d'import bâtiments complet : `bat_prepare_import` →
  `bat_process_all`/`bat_process_entity` → `bat_cleanup_import` — miroir exact
  du pipeline `real_performances` déjà testé bout-en-bout via l'écran web.

Comme pour le prompt 02, démarrer l'environnement cadriciel (id 3562) et y
écrire des données réelles n'a pas été tenté sans confirmation explicite.

## Ce qu'il faut faire

1. Démarrer l'environnement (voir prompt 02, même remarque : confirmer avec
   l'utilisateur avant tout démarrage de service cloud partagé).
2. Créer un groupe de test dédié (`v1/groupadd`), distinct de celui du prompt
   02 si les deux sont menés en parallèle, ou réutiliser le même si mené à la
   suite.
3. **Test `group_add`** : vérifier que les tables `{tablename}inputs` et
   `{tablename}indicators` sont bien créées vides à la création du groupe
   (`group_add.py:122-142`), avec les bonnes colonnes.
4. **Test du pipeline d'import** : construire un petit fichier Excel de
   bâtiments (`recette/batiments/bat_test_import.xlsx` existe déjà, construit sur
   le kind « 08 Administrative » — sa feuille Instructions dit quoi adapter si le
   kind choisi à l'étape précédente diffère),
   l'importer via `bat_prepare_import` → `bat_process_all` → `bat_cleanup_import`,
   et vérifier :
   - le nombre de bâtiments créés correspond au nombre de lignes du fichier ;
   - les valeurs importées correspondent exactement au fichier source ;
   - un réimport du même fichier (mise à jour) ne crée pas de doublons —
     comportement à vérifier plutôt qu'à supposer (lire `Bats.add_line`/
     `add_lines_batch` pour la règle de matching réellement appliquée).
5. **Test `getIdsWhere`** avec au moins un bâtiment "potentiel" (`_POT`, cf.
   rapport d'exploration) pour vérifier la logique de filtrage
   inputs∩indicators mentionnée dans `batiments.py:1335-1491` — attention,
   cette méthode a des blocs `try/except` désactivés (`if True:`/`else:` avec
   du code mort commenté juste en dessous) : ce n'est pas forcément un piège
   pour le test, mais vérifie qu'aucune exception silencieuse n'est masquée
   par erreur dans ton scénario.
6. Écrire les fichiers de test correspondants (même convention que le Lot A)
   dans `backend/pyabcd/api/v1/endpoints/groups/test_group_add_integration.py`
   et `backend/pyabcd/api/v1/endpoints/buildings/test_bat_import_integration.py`.

## À rapporter

Résultat de chaque vérification, tout écart avec le comportement attendu,
mise à jour de `recette/PLAN_TESTS.md` (Lot B).
