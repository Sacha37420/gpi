# Prompt à relancer — QA navigateur complet du frontend

## Pourquoi ce prompt existe

Piloter le navigateur (`browser_navigate`/`browser_click`/...) valide chaque
action une par une, ou nécessite une délégation `browser_take_control`
(elle-même validée, 1-20 min) — l'utilisateur ne pouvait valider ni l'une ni
l'autre pendant la session où ce plan a été préparé. Ce prompt liste tout ce
qui reste à parcourir manuellement, pour être relancé quand une validation est
possible.

## Pré-requis

- Le frontend et le backend doivent tourner (actuellement arrêtés sur la
  plateforme cadriciel, projet `pyabcd` id 3562 — `get_project_status` avant
  de commencer, démarrer si besoin **après confirmation de l'utilisateur**,
  cf. `.cadriciel/CONVENTIONS.md` pour le lancement local alternatif :
  `bun run .cadriciel/bin/run/backend.js` / démarrage frontend équivalent).
- Un groupe de test avec au moins quelques bâtiments (voir prompts 02/03) rend
  les pages de lecture (fiche bâtiment, statistiques, tableau) exploitables —
  sur un groupe vide, elles ne montreront qu'un état "aucune donnée".

## Recommandation d'usage : `browser_take_control`

Ce parcours est long et prévisible (une vingtaine de pages) : c'est
exactement le cas d'usage prévu pour `browser_take_control(minutes, purpose)`
plutôt qu'une validation action par action — proposer à l'utilisateur une
délégation de 15-20 minutes plutôt que ~20 fenêtres de validation
individuelles.

## Parcours page par page

Pour chaque page : naviguer, `browser_snapshot`, vérifier que le contenu
principal s'affiche sans erreur console/réseau visible, noter tout écart.

### Bâtiments
1. `/app/batdata/manual-fill/table` — tableau de données : vérifier tri,
   filtre, édition d'une cellule.
2. `/app/batdata/auto-fill/map` — importer `recette/maps/zone_test_import.geojson`
   (nom : « Zone test »), vérifier son affichage, puis vérifier que le point
   « Site test A » (dans la zone) et « Site test B » (hors zone) sont bien
   distingués si la page expose ce test (sinon, comparer au comportement
   attendu documenté dans le test unitaire A7 : les trous de polygone ne sont
   PAS respectés par `map_add.py`, contrairement à `map_getvalue.py` — un bon
   scénario à vérifier visuellement si l'écran le permet).
3. `/app/batdata/analyse/singularv2` — fiche bâtiment : choisir un bâtiment du
   groupe de test, vérifier l'affichage des indicateurs calculés.
4. `/app/batdata/analyse/frontend-stats-v2` — statistiques du parc : vérifier
   qu'un graphique s'affiche et que les agrégats (`stats_get_data.py`/
   `stats_get_distrib.py`, non testés unitairement — DB-dépendants) semblent
   cohérents avec les données du groupe de test.
5. `/app/batdata/manual-fill/formulaires/siteform` — formulaire bâtiment :
   remplir et soumettre un cas simple.
6. `/app/batdata/auto-fill/api` — collecte via API : tester un rapprochement
   RNB/DPE tertiaire/BDNB sur une adresse réelle (réseau réel, pas de fixture).
7. `/app/batdata/auto-fill/select-summary` — résumé des colonnes select.
8. `/app/admin/group_settings` — paramétrage du groupe (fiche d'identité,
   tableau de bord, page carte, masquage ; les anciennes routes
   `template_editor` et `dashboard_editor` y redirigent).
9. *(fusionné avec le 8)*
10. `/app/admin/bats_import` — importer des bâtiments : utiliser
    `recette/batiments/bat_test_import.xlsx`.
11. `/app/admin/async_tasks` — tâches asynchrones : déclencher une tâche
    (ex. un des rapprochements API ci-dessus en tâche de fond si l'écran le
    permet), vérifier son statut jusqu'à complétion.
12. `/app/admin/edition/inputs` — champs de données : CRUD simple.
13. `/app/admin/edition/indicators` — indicateurs calculés : CRUD simple.
14. `/app/admin/edition/calculations_import` — méthodes de calcul : importer
    `.doc/documentation_utilisateur/inputs_by_kind/version_excel/inputs_par_kind.xlsx`.
15. `/app/admin/edition/formula-viewer` — formules de calcul : ouvrir la
    formule d'un indicateur du kind importé à l'étape 14, vérifier l'arbre
    affiché.

### Performances réelles
16. `/app/real-performances/import` — importer les 2 classeurs de
    `recette/real_performances/` (déjà préparés, voir leurs feuilles
    Instructions).
17. `/app/real-performances/view` — consulter les relevés importés.
18. `/app/real-performances/quality-check` — lancer le contrôle qualité,
    comparer aux seuils documentés (`PEARSON_THRESHOLD=0.3`,
    `MIN_KWH_M2=5.0`/`MAX_KWH_M2=500.0`, `MAX_GAP_HOURS=5`,
    `MIN_YEAR_COVERAGE=0.95`).
19. `/app/real-performances/analysis` — lancer l'analyse, comparer aux
    feuilles « Attendu » des classeurs importés.
20. `/app/real-performances/degree-hours` — calculer les DH bloc par bloc,
    comparer à la feuille « Attendu_Degres_Heures ».
21. `/app/real-performances/help` — vérifier que le contenu correspond au
    comportement réel du backend (des écarts documentation/code ont déjà été
    trouvés : seuils `data_duration_days`/`max_gap_hours`, DJU/DJF sans
    contrôle qualité — voir le message précédent sur `real_performances` dans
    cette conversation pour le détail).

### Admin
22. `/app/admin/groups_manage` — gestion des groupes : vérifier la création
    d'un groupe (c'est ce qui alimente les prompts 02/03 s'ils n'ont pas
    encore été joués), la modification, la suppression.

## À rapporter

Pour chaque page : capture d'écran ou description de ce qui a été vérifié,
tout comportement inattendu (erreur affichée, incohérence avec les tests
backend), et mise à jour de `recette/PLAN_TESTS_FRONTEND.md`.
