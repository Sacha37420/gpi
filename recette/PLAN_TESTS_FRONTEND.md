# Plan de tests — frontend pyabcd

Organisé selon l'arborescence réelle du menu applicatif
(`frontend/src/app/app.menu.ts`). Pour chaque page : ce qu'elle fait, s'il
existe déjà un fichier d'exemple à importer, et sinon quel prompt à relancer
permet de le construire (voir `recette/prompts_a_relancer/`).

Aucune de ces pages n'a été ouverte ni pilotée pendant cette session — piloter
un navigateur nécessite une validation par action (ou une délégation
`browser_take_control`), et l'utilisateur a indiqué ne pas pouvoir valider
pendant cette session. Ce document prépare le terrain ; l'exécution se fait
via `recette/prompts_a_relancer/05_qa_navigateur_complet.md`.

## Bâtiments

| Page | Route | Fichier d'exemple | Statut |
|---|---|---|---|
| Tableau de données | `/app/batdata/manual-fill/table` | — (édition directe, pas d'import) | Test manuel décrit dans le prompt navigateur |
| Carte | `/app/batdata/auto-fill/map` | `recette/maps/zone_test_import.geojson` | ✅ prêt à importer (3 features : 1 polygone + 2 points, l'un dans la zone, l'un hors zone — sert aussi à vérifier visuellement le point-in-polygon, cf. bug trouvé en A7 sur les trous de polygone) |
| Fiche bâtiment pour le groupe | `/app/batdata/analyse/singularv2` | — (lecture, dépend de données déjà présentes) | Test manuel |
| Statistiques du parc | `/app/batdata/analyse/frontend-stats-v2` | — (lecture agrégée) | Test manuel — vérifier au passage `endpoints/statistics/stats_get_data.py`/`stats_get_distrib.py` (non testés en Lot A, DB-dépendants) |
| Formulaire bâtiment | `/app/batdata/manual-fill/formulaires/siteform` | — (saisie manuelle) | Test manuel |
| Collecte via API | `/app/batdata/auto-fill/api` | — (appelle RNB/DPE tertiaire/BDNB en direct) | Test manuel, réseau réel — les fonctions pures de rapprochement (levenshtein, get_bbox, find_best_dpe_by_address) sont déjà testées en A6 |
| Résumé des colonnes select | `/app/batdata/auto-fill/select-summary` | — | Test manuel |
| **Importer des bâtiments** | `/app/admin/bats_import` | `recette/batiments/bat_test_import.xlsx` | ✅ construit sur le référentiel générique « 08 Administrative » (Id_Site, Id_Batiment, Nom établissement, Usage, Adresse, Commune, Gestionnaire, Année de construction, Nombre d'occupants, Surface, Etat d'utilisation) — illustratif, pas lié à un groupe réel précis ; adapter les colonnes si le groupe cible a d'autres champs (voir feuille Instructions) |
| Champs de données | `/app/admin/edition/inputs` | — (CRUD référentiel) | Test manuel |
| Indicateurs calculés | `/app/admin/edition/indicators` | — (CRUD référentiel) | Test manuel |
| **Méthodes de calcul** | `/app/admin/edition/calculations_import` | `.doc/documentation_utilisateur/inputs_by_kind/version_excel/inputs_par_kind.xlsx` | ✅ déjà présent dans le dépôt — classeur référentiel réel (14 aléas climatiques, feuille "Index" + "Toutes les données" + 1 feuille par aléa) : bon candidat direct pour tester `calculation_add.py`, à confirmer par une première tentative d'import (peut nécessiter un groupe/kind compatible) |
| Formules de calcul | `/app/admin/edition/formula-viewer` | — (lecture, `calculation_formula_get.py` déjà indirectement testé via `formula_tree_builder`) | Test manuel |

## Performances réelles

Déjà couvert dans une session précédente — 2 classeurs prêts dans
`recette/real_performances/` :
- `rp_test_regression_dju_gaz.xlsx` (régression climat/consommation + gain).
- `rp_test_degres_heures_temperature.xlsx` (degrés-heures, 4 scénarios isolés).

Reste à vérifier manuellement : « Consulter les relevés », « Contrôle
qualité » (déjà couvert en formule par `rp_quality_check.py` mais jamais
piloté depuis l'écran), « Aide » (contenu statique).

« Analyse » — bouton « Modifier le modèle », sur un groupe où l'analyse a
déjà tourné (la page n'offre ce bouton que dans la vue détaillée, à cinq
bâtiments ou moins) :

- **console ouverte** : l'ouverture du formulaire ne doit produire AUCUN
  « NG0103: Infinite change detection ». La page en émettait en continu dès le
  clic, les cartes étant reconstruites à chaque passe de détection ;
- le formulaire ne propose que **deux cases**, DJU et DJF, et aucun champ de
  coefficient : la pente et la constante se mesurent, elles ne se saisissent
  pas. Les deux cases cochées annoncent « DJU + DJF », aucune annonce
  « Baseline mensuelle » ;
- enregistrer affiche l'encadré orange « Modèle enregistré […] un modèle
  manuel n'est appliqué qu'au lancement d'une analyse » : les chiffres ne
  doivent PAS changer à cet instant, c'est le comportement du serveur ;
- le compteur porte alors le badge « Modèle manuel enregistré » ; rouvrir le
  formulaire doit montrer **les cases cochées par l'utilisateur**, et non les
  variables du modèle automatique — c'est le symptôme d'un réglage qui
  s'écrasait tout seul ;
- relancer l'analyse : les chiffres changent, l'encadré orange disparaît, le
  modèle affiché reste celui du calcul (« auto ») avec le badge manuel à côté,
  et la ligne du modèle montre la formule mesurée, par exemple
  « 0,6·DJU + 1,5·DJF + 200 » pour un modèle à deux variables ;
- sur un compteur d'électricité d'un site qui porte DJU **et** DJF, l'analyse
  automatique doit pouvoir produire « DJU + DJF » quand les deux corrélations
  dépassent 0,3 ; si les deux séries sont colinéaires, la réponse de
  `/v1/realperformanceanalysisrun` porte un avertissement `BIVARIE_DEGENERE`
  et le modèle est ramené à une variable — c'est un résultat, pas une panne ;
- changer les variables d'un modèle puis relancer crée un second modèle
  automatique côté base : vérifier que le total annuel ne DOUBLE pas, ni dans
  la carte du compteur, ni dans la vue agrégée à plus de cinq bâtiments ;
- enregistrer deux fois de suite le même modèle ne doit pas créer deux
  modèles manuels : au second passage, le formulaire rouvre sur les mêmes
  cases et l'analyse applique bien le dernier enregistrement ;
- la liste « Modèles d'analyse » de la vue agrégée porte le même bouton
  « Modifier » : il doit ouvrir le même formulaire (c'est un second gabarit,
  longtemps désynchronisé du premier).

« Import de données capteurs » — reprise d'une session non terminée, à
vérifier sur un import interrompu (laisser une entité en échec, ou couper la
page pendant l'étape 2) :

- « Reprendre » traite réellement les entités de la session : l'étape
  « Traitement » compte `n/n` et non `0/0`, et le récapitulatif annonce les
  entités déjà traitées comme ignorées et non comme perdues ;
- l'étape « Nettoyage » réussit et la session disparaît de « Import(s) non
  terminé(s) » ; elle ne doit plus jamais afficher « Paramètres requis
  (session_id, group_id) », qui signalait une reprise partie sans session ;
- « Annuler » puis « Tout annuler » vident la liste et libèrent les tables
  temporaires `temp_rp_import_*`.

## Bilan thermique — vitrage 0 à 100 % et mappage automatique

Deux chantiers écrits **sans aucune exécution** : ni `pytest`, ni `ruff`, ni
`ng build`, ni un appel d'endpoint. Tout ce qui suit est donc à constater, et
l'ordre compte — le premier point conditionne les autres.

**0. Compiler et lancer les tests, avant d'ouvrir un écran.**

```
cd backend && python run_pure_tests.py
python manage.py test pyabcd.thermal_balance.test_building pyabcd.thermal_balance.test_parc
ruff check pyabcd/api/v1/parc_mapping pyabcd/api/v1/endpoints/albert pyabcd/thermal_balance
cd ../frontend && npx ng build
```

**1. Vitrage en trame** — page *Bâtiment*, sur une étude déjà validée.

- à **30 %**, rien ne doit avoir changé : fenêtres de 1,2 × 1,35 m, une rangée
  par étage, et la colonne « Remarque » du compte rendu **sans** mention de
  trame. C'est le test de non-régression qui compte le plus : une étude
  enregistrée ne doit pas changer de géométrie ;
- à **75 %**, le taux obtenu par façade doit être **égal au taux demandé** (à
  0,5 point près), et la remarque doit afficher « trame N × M, baies L × h » ;
- à **100 %**, l'application doit **réussir** (et non refuser) : le taux
  obtenu plafonne vers 90–95 %, la remarque porte « plafonné à … % », et le
  compte rendu global ne doit pas prétendre 100 % ;
- **console ouverte** à chaque application : aucune erreur, et surtout
  l'enveloppe doit rester close — un « L'enveloppe ne se referme plus après
  insertion des baies » signale que la retriangulation d'un mur presque
  entièrement vitré échoue, c'est LE risque du mode ;
- sur un bâtiment à **pignon** (chemin LiDAR) à 80 % : pas de refus, et un
  taux obtenu inférieur au demandé — la pointe écarte des baies ;
- avec une **cote d'enterrement** de 2 m à 80 % : aucune baie sous la cote ;
- une façade surchargée d'une **disposition manuelle** doit continuer
  d'ignorer le pourcentage (aucune trame sur cette façade) ;
- vue 3D et carte des flux : vérifier le nombre de triangles. Une grande baie
  raffinée à 0,2 m explose le compte — si le calcul est refusé au plafond de
  triangles, c'est attendu, et le conseil de maille doit le dire.

**2. Mappage automatique** — page *Parc (orchestration)*, groupe ayant des
inputs renseignés, `ALBERT_ENABLED=True` et une clé en place.

- sans clé ou avec `ALBERT_ENABLED=False` : le bouton doit rendre un message
  lisible (502 traduit), **jamais** une déconnexion (le 401 d'Albert ne doit
  pas remonter tel quel) ;
- le bouton est **désactivé** sans input exploitable (la page entière n'est
  plus ouverte qu'au rôle ADMIN, voir ci-dessous) ;
- sur un groupe portant « Les façades sont des façades rideaux » : la
  proposition devrait viser `glazing_pct` — et c'est l'occasion de vérifier
  que la valeur proposée pour « Oui » dépasse 60 %, ce que l'ancienne borne
  interdisait ;
- **vérifier que rien n'est enregistré** : après « Mappage automatique » puis
  rechargement de la page sans cliquer « Appliquer », la configuration doit
  être inchangée. Même contrôle après « Appliquer à l'éditeur » sans
  « Enregistrer la configuration » ;
- après « Appliquer », chaque cible mappée doit afficher les **combinaisons
  réelles avec leurs effectifs**, et les valeurs proposées doivent avoir
  survécu au rechargement des combinaisons ;
- une cible écartée doit afficher **son motif** ; un input numérique dont les
  seuils n'ont pas pu être calculés doit être écarté, pas rempli au hasard ;
- les seuils affichés dans le formulaire doivent être des nombres **ronds**
  (quantiles arrondis à trois chiffres significatifs) ;
- lancer le pipeline sur deux bâtiments après enregistrement : le rapport doit
  dire, pour chaque cible, `mappage` ou `defaut` — c'est la trace qui permet
  de contester une valeur ;
- relever le coût : la réponse porte `usage` (jetons, coût, kWh, kgCO2eq), et
  le nombre d'appels affiché doit valoir 1 + le nombre de cibles retenues.

## Bilan thermique — module réservé à l'ADMIN (2026-11-05)

Écrit **sans aucune exécution** : ni tests, ni `ng build`. Commencer par :

```
cd backend && python manage.py test pyabcd.thermal_balance.test_access pyabcd.thermal_balance.test_site_map
venv/bin/python pyabcd/thermal_balance/test_study_open_integration.py
venv/bin/python pyabcd/thermal_balance/test_environment_integration.py
venv/bin/python pyabcd/thermal_balance/test_weather_integration.py
venv/bin/python pyabcd/thermal_balance/test_run_integration.py
ruff check pyabcd/api/v1/endpoints/thermal_balance pyabcd/api/v1/endpoints/albert pyabcd/thermal_balance
cd ../frontend && npx ng build
```

Puis à l'écran, avec **trois comptes** membres du même groupe :

- **ADMIN** : la section « Bilan thermique » est proposée sur l'accueil et
  présente au menu une fois cochée ; toutes ses pages s'ouvrent ; génération,
  météo, calcul et passage du pipeline de parc se lancent comme avant ;
- **CONTRIBUTEUR** (sans ADMIN) : la section n'est **pas proposée** sur
  l'accueil et n'apparaît pas au menu — même si elle avait été cochée avant,
  avec ce compte ou dans ce navigateur ; le nom de l'application ne contient
  pas « Bilan thermique » ; chaque URL `/app/thermal-balance/…` (aide
  comprise) ramène à l'accueil ; un appel direct d'un endpoint
  `v1/thermalbalance…` ou `v1/albertparcmappingpropose` rend **403** ;
- **sans rôle** : comme le CONTRIBUTEUR ;
- pour les deux derniers : la **fiche bâtiment** d'un bâtiment calculé affiche
  toujours les valeurs « BT … » de son gabarit, et le tableau de données les
  colonnes « BT … » ;
- **ADMIN non membre** du groupe : 403 sur les études de ce groupe ;
- attribuer ADMIN au compte CONTRIBUTEUR (*Admin › Gestion des rôles*) puis
  recharger : la section réapparaît, avec sa préférence d'avant.

## Admin

Section visible du seul ADMIN. Le sous-menu « Dev » rassemble trois pages
venues d'« Usage avancé » : leur route autorise encore le GESTIONNAIRE
(`data: { roles: ROLES_GESTION }`, cf. `pages/admin/routes.ts`), mais plus
aucune entrée de menu n'y mène pour lui — à tester par URL directe.

| Page | Route | Fichier d'exemple | Statut |
|---|---|---|---|
| Gestion des groupes | `/app/admin/groups_manage` | — (création de groupe = action structurante, cf. Lot B) | Test manuel, à faire AVANT tout le reste si un groupe de test dédié doit être créé (voir `03_tests_integration_batiments_et_groupes.md`) |
| Dev › Modifier la fiche d'identité du groupe | `/app/admin/template_editor` | — (JSON de template) | Test manuel |
| Dev › Modifier le tableau de bord du groupe | `/app/admin/dashboard_editor` | — (JSON de dashboard) | Test manuel |
| Dev › Tâches asynchrones | `/app/admin/async_tasks` | — | Test manuel — dispatcher déjà couvert côté unitaire en A10 |

## Accueil — choix des sections du menu

La page `/home` porte le réglage « Mes sections » : Bâtiments, Performances
réelles et Bilan thermique se cochent et se décochent, et le menu latéral
n'affiche que les sections cochées. À vérifier :

- premier accès, stockage vierge : seule « Bâtiments » est cochée ;
- une section décochée disparaît du menu au retour dans `/app`, et la route
  reste atteignable par URL (la préférence est un affichage, pas un droit) —
  sauf « Bilan thermique », dont les routes exigent en plus le rôle ADMIN ;
- tout décocher laisse le menu réduit à « Accueil » (plus « Admin » si ADMIN),
  et l'accueil affiche l'avertissement correspondant ;
- le bouton « Accéder à l'application » mène à la première section cochée ;
- le choix survit au rechargement de la page, et vaut par navigateur
  (`localStorage`, clé `pyabcd.menu.sections`) et non par compte.

### Le nom de l'application suit les préférences

Le nom n'est plus écrit nulle part : il se compose des sections cochées, dans
l'ordre du menu, séparées par « · » (`composerNomApplication`, app.sections.ts).
À vérifier aux **trois** endroits qui le portent, et sans recharger la page —
c'est un signal, il doit suivre au clic :

- le grand titre de l'accueil ;
- le bandeau de l'application (`/app`, en haut à gauche, à côté du logo
  Cerema) : il ne doit afficher « Cadriciel », repli du layout générique, à
  aucun moment, pas même le temps d'un cycle au chargement ;
- le **titre de l'onglet** du navigateur.

Les quatre combinaisons qui comptent : « Bâtiments » seul → `ABCD` ;
« Performances réelles » seul → `Performances réelles` ; les trois cochées →
`ABCD · Performances réelles · Bilan thermique` (vérifier que le grand titre
passe à la ligne proprement, sans débord horizontal, y compris en largeur
téléphone) ; **tout décoché** → `ABCD`, le nom de la section par défaut, et non
un titre vide.

### L'accueil présente les modules retenus, et eux seuls

Un bloc par module coché, dans l'ordre du menu : son nom, trois raccourcis,
puis ce qu'il fait.

- un module décoché n'a **plus aucune trace** sur la page : ni carte, ni texte
  de présentation. En particulier, « La méthode ABCD du Cerema », ses 7 aléas et
  ses chiffres 5/3/1 disparaissent si « Bâtiments » est décoché ;
- avec un seul module coché, le nom du bloc ne s'affiche pas (le grand titre le
  dit déjà) mais reste dans le document : un lecteur d'écran doit toujours
  trouver un `h2` entre le `h1` du bandeau et les `h3` des cartes ;
- sous le grand titre, une ligne par module coché (sa baseline), et **aucune
  phrase composée** ; tout décoché, cette zone affiche l'invitation à choisir ;
- les neuf raccourcis mènent bien où ils disent — dont trois qui demandent un
  rôle de saisie (Formulaire, Environnement, Parc) et renverront un
  utilisateur sans ce rôle à l'accueil, par le `RoleGuard` de la route : c'est
  le comportement attendu, l'accueil est public et ne filtre pas ;
- **console ouverte** : cocher et décocher plusieurs fois ne doit produire aucun
  « NG0103: Infinite change detection ». Les blocs viennent d'un `computed` et
  les deux `*ngFor` portent un `trackBy` — c'est exactement le piège corrigé sur
  la page d'analyse de performance ;
- le badge du bandeau affiche la version du `package.json` (`POC · v2.0.0`) :
  elle n'est plus recopiée dans le gabarit.

## Résumé des fichiers d'exemple

| Fichier | Fonctionnalité testée | Prêt ? |
|---|---|---|
| `recette/real_performances/rp_test_regression_dju_gaz.xlsx` | Performances réelles — analyse | ✅ |
| `recette/real_performances/rp_test_degres_heures_temperature.xlsx` | Performances réelles — degrés-heures | ✅ |
| `recette/maps/zone_test_import.geojson` | Bâtiments — Carte (upload GeoJSON) | ✅ |
| `.doc/documentation_utilisateur/inputs_by_kind/version_excel/inputs_par_kind.xlsx` | Bâtiments — Méthodes de calcul (référentiel) | ✅ (déjà existant, pas construit pendant cette session) |
| `recette/batiments/bat_test_import.xlsx` | Bâtiments — Importer des bâtiments | ✅ (illustratif, référentiel générique) |
