# Prompt à relancer — tests d'intégration du moteur de calcul

## Pourquoi ce prompt existe

`calculations/calculation_calculate.py::calculateForce` est le point d'entrée
central de tout calcul de groupe (bascule SQL/Python par kind, écriture batch
des indicateurs) et n'a AUCUN test dédié malgré sa criticité — seul le
compilateur SQL qu'il invoque est partiellement testé (`test_sql_compiler.py`,
et les compléments A3 de cette session). Le tester réellement suppose un
groupe avec de vraies tables (`inputs`/`indicators`/`errors` par groupe) — pas
mockable proprement en mémoire vu le volume de requêtes SQL générées.

Démarrer un environnement, y créer un groupe de test et y exécuter des calculs
sont des actions à effet réel sur une infrastructure partagée (le projet
`pyabcd` existe sur la plateforme cadriciel, id 3562, services
`postgres`/`orion`/`cloudrun`, apps actuellement arrêtées) — non tentées sans
confirmation explicite.

## Ce qu'il faut faire

1. **Démarrer l'environnement** — via le MCP `cadriciel` :
   `run_service`/`build_and_deploy` sur le projet `pyabcd` (id 3562), ou
   localement (`bun run .cadriciel/bin/run/backend.js`, cf.
   `.cadriciel/CONVENTIONS.md`). Confirme avec l'utilisateur AVANT de démarrer
   quoi que ce soit — c'est un service cloud partagé, pas une sandbox locale
   jetable.
2. **Créer un groupe de test isolé** (pas un groupe existant de l'utilisateur)
   via `v1/groupadd`, avec un `tablename` clairement identifiable
   (ex. `battestcalc`).
3. **Importer un kind réel** — `.doc/documentation_utilisateur/inputs_by_kind/version_excel/inputs_par_kind.xlsx`
   est un classeur référentiel réel (14 aléas climatiques) déjà présent dans le
   dépôt : un bon point de départ pour peupler `kind`/`inputs`/`datas`/`indicators`
   via `v1/calculationadd`, plutôt que d'inventer un kind synthétique minimal.
4. **Ajouter 2-3 bâtiments de test** au groupe (valeurs d'`inputs` choisies
   pour un résultat de calcul vérifiable à la main — mêmes principes que les
   fixtures `real_performances` : formules simples, valeurs rondes).
5. **Lancer `calculateForce`** (via `v1/calculationcalculate`) et vérifier :
   - les indicateurs calculés correspondent à un calcul fait à la main sur les
     mêmes formules (lire le kind importé pour connaître les formules
     exactes) ;
   - la bascule `engine_switch.py::is_switched` / `compute_kind_via_sql` donne
     le même résultat qu'un calcul forcé en repli Python (variable d'env
     `SQL_ENGINE_KINDS` vide) — c'est précisément ce que fait
     `dual_check.py::dual_check_kind` en continu (`SQL_ENGINE_DUAL_CHECK=true`) :
     envisager de l'activer pendant ce test plutôt que de le refaire à la main.
6. Écrire un vrai fichier de test (même convention que le Lot A : script
   autonome, `check`/`failures`/`sys.exit(1)`, bootstrap Django) dans
   `backend/pyabcd/api/v1/endpoints/calculations/test_calculation_calculate_integration.py`,
   qui automatise les points 4-5 sur le groupe de test créé — pour qu'il soit
   rejouable plus tard sans repasser par ce prompt.

## Points de vigilance déjà connus (à ne pas redécouvrir)

- `Utils/autorized.py::autorization.admin()` lit désormais le rôle ADMIN dans
  la table `profil` : si le test a besoin d'un utilisateur admin, attribue-lui
  ce rôle (cf. `_grant_admin()` dans
  `endpoints/groups/test_group_add_integration.py`).

## À rapporter

Résultat des calculs vs attendu à la main, tout écart entre moteur SQL et
repli Python (`dual_check`), mise à jour de `recette/PLAN_TESTS.md` (Lot B).
