# Release et données temporaires

<!-- badge: Tous les scénarios · à chaque release -->

> [!NOTE]
> Cible : la personne qui met une nouvelle version en ligne, quelle que soit la cible
> ([Cadriciel](01-deploiement-cadriciel-cerema.md), [Debian](02-infrastructure-serveur-debian.md),
> [cloud](03-deploiement-cloud.md)).
>
> Ce document répond à deux questions : **que faire autour d'une mise en production**, et
> **comment faire disparaître ce qui est temporaire** — dans le dépôt, dans l'image et sur
> le serveur — pour qu'il ne s'accumule pas d'une release à l'autre.

---

## 1. Trois endroits où le temporaire s'accumule

| Où | Quoi | Ce qui l'empêche de durer |
|---|---|---|
| **Le dépôt** | Notes de reprise, scripts ponctuels, sauvegardes `.bak`, sorties générées, rapports de chantier | Règles du `.gitignore`, dossier `scratch/` (§ 5) |
| **L'image** | Ce que `COPY . .` emporte : secrets locaux, caches, dumps, sorties de mesure | `backend/.dockerignore` et `.dockerignore` (§ 5) |
| **Le serveur** | Tâches terminées, fichiers en transit, brouillons d'import abandonnés, historique des calculs thermiques, cache d'orthophotos | La commande `purge_temporaires`, à chaque release (§ 4) |

Un redémarrage du conteneur vide `/tmp`, mais **pas la base** : tout ce qui y est écrit
« pour un moment » reste jusqu'à ce qu'on le retire.

---

## 2. Avant la release

À faire dans cet ordre, sur la branche ou le tag à déployer. `<avant>` désigne la version
en production, `<après>` celle qu'on déploie.

<!-- etapes -->

1. **Lire les nouvelles migrations.** Le démarrage de l'API joue `migrate`, sans
   confirmation.

   ```bash
   git diff --stat <avant> <après> -- backend/pyabcd/migrations/
   ```

   Ouvrez chaque nouveau fichier : une migration qui supprime ou remplace des données le
   dit dans sa docstring (« Irréversible », « Supprime… »). Les précédents :
   `0015` (protections solaires), `0016`–`0028` (méthodes « IDF » remplacées par leur
   version de référence), `0031` (**toutes les cartes supprimées**). Détail en
   [09 § 2.3](09-reference-configuration.md#23-ce-que-les-migrations-écrivent).
   Si une migration détruit des données, **prévenez les utilisateurs** concernés (pour
   `0031` : garder les fichiers GeoJSON sources, à réimporter).

2. **Prendre un instantané de la base.**
   - Cadriciel : `mcp__cadriciel__create_db_snapshot` sur l'environnement visé.
   - Debian : `/usr/local/bin/pyabcd-backup.sh` ([02 § 6.2](02-infrastructure-serveur-debian.md#62-sauvegardes)).
   - Cloud : instantané de la base managée.

3. **Repérer si la bibliothèque SQL change.**

   ```bash
   git diff --stat <avant> <après> -- backend/pyabcd/api/v1/Excel/sql_compiler/excel_sql_functions.sql
   ```

   Si oui, il faudra la recharger après le déploiement (§ 3, étape 2).

4. **Mettre à jour la date de build**, si vous voulez que
   `/api-open/last-api-build-time` dise quelque chose : c'est une constante de
   `backend/pyabcd/cadriciel/api/build_info.py`, que rien ne met à jour seul.

5. **Vérifier qu'aucun calcul ne tourne.** Les tâches s'exécutent dans le processus de
   l'API et meurent avec lui : **Admin → Dev → Tâches asynchrones** ne doit montrer aucune
   tâche `STARTED`, et aucune étude du Bilan thermique ne doit être en cours.

---

## 3. Pendant et juste après

<!-- etapes -->

1. **Construire et déployer** selon la cible :
   [01 § 4](01-deploiement-cadriciel-cerema.md#4-chemin-de-déploiement),
   [02 § 6.3](02-infrastructure-serveur-debian.md#63-mise-à-jour-applicative),
   [03 § 6.4](03-deploiement-cloud.md#64-cicd). `migrate` est joué au démarrage du
   conteneur API.

2. **Recharger la bibliothèque SQL** si elle a changé (§ 2, étape 3) :

   ```bash
   psql "<connexion à la base>" -v ON_ERROR_STOP=1 \
        -f backend/pyabcd/api/v1/Excel/sql_compiler/excel_sql_functions.sql
   ```

3. **Rafraîchir les statiques** (hébergement Debian ou tout montage de `/app/static`) :

   ```bash
   docker compose --env-file .env.prod -f docker-compose.prod.yml \
     exec api python manage.py collectstatic --noinput --clear
   ```

   `--clear` retire les statiques de la version précédente au lieu de les laisser
   s'empiler. Sur la plateforme Cadriciel, ils sont dans l'image : rien à faire.

4. **Contrôler** : tests de fumée de
   [03 § 6.6](03-deploiement-cloud.md#66-tests-de-fumée-post-déploiement) et checklist
   de [02 § 5.8](02-infrastructure-serveur-debian.md#58-checklist-de-liaison).

5. **Purger les données temporaires** : § 4.

---

## 4. Purger les données temporaires

### 4.1 La commande

```bash
python manage.py purge_temporaires              # simulation : compte et liste, n'écrit rien
python manage.py purge_temporaires --appliquer  # supprime
```

Elle commence par afficher **la base visée** (hôte, port, base, utilisateur) et le mode.
Lancez toujours la simulation d'abord, lisez ce qu'elle annonce, puis appliquez.

| Option | Défaut | Ce qui est retiré |
|---|---|---|
| `--taches-jours N` | 30 | Lignes de `async_user_tasks` dans un état terminal depuis plus de N jours. Les tâches restées `PENDING` ou `STARTED` depuis plus de 2 jours sont mortes (elles ne survivent pas au processus) et sont retirées aussi |
| `--fichiers-heures N` | 24 | Lignes de `pyabcd.temp_files` (fichiers envoyés à une tâche asynchrone, stockés en base) plus vieilles que N heures |
| `--brouillons-jours N` | 14 | Brouillons d'import abandonnés : tables `temp_bat_import_…` et leur ligne `currentimports` (import de bâtiments), tables `temp_rp_import_…` et leur session `rp_import_sessions` (import de relevés) |
| `--historique-jours N` | 180 | Lignes terminées (`DONE`, `ERROR`) de `tb_job` et `tb_parc_run` (Bilan thermique) plus vieilles que N jours. Le plus récent de chaque série est toujours gardé : par étude **et par genre de tâche** pour `tb_job` (les pages relisent la dernière tâche de chaque genre), par groupe pour `tb_parc_run` |
| `--cache-jours N` | 7 | Fichiers du cache d'orthophotos et des répertoires de fragments et de rapports d'import dans `/tmp`, plus vieux que N jours, et fichiers `.tmp` orphelins |
| *(toujours)* | — | Accusés de `carte_import_paquet` dont la carte n'existe plus (ni ligne de registre, ni table de features). Rien n'est supprimé si le registre des cartes est absent ou vide |

Chaque `N` est un entier au moins égal à 1.

Garanties :

- une ligne **sans date** n'est jamais supprimée, seulement comptée ; un brouillon dont
  une seule ligne de registre n'a pas de date est protégé en entier ;
- les seules tables supprimées sont des tables de brouillon dont le nom suit le motif
  exact du code d'import (`temp_bat_import_` ou `temp_rp_import_` suivi d'un UUID), motif
  revérifié juste avant le `DROP`, sans `CASCADE` ;
- chaque catégorie a sa transaction, et chaque brouillon la sienne ; l'attente d'un
  verrou est bornée à 5 s : une table occupée fait échouer son seul élément ;
- sur disque, seuls les répertoires que le code définit sont examinés, sur un seul
  niveau, pour les seuls noms de fichiers que le code produit, sans jamais suivre de
  lien ; chaque fichier est revérifié (type, âge) juste avant sa suppression ;
- la simulation n'exécute que des lectures, dans une transaction annulée en sortie.

> [!WARNING]
> Code de sortie : `0`, sauf si une catégorie ou un élément a échoué ; la commande lève
> alors une erreur **après** avoir traité toutes les catégories et affiché le bilan.
> Conséquence : **ne la placez pas dans `entrypoint.sh`** (qui tourne en `set -e`) — un
> simple verrou occupé empêcherait l'API de démarrer. C'est une étape de release, lancée
> à part.

### 4.1 bis Ce qu'il faut savoir avant de l'appliquer

- **L'âge d'un brouillon est sa date de création**, pas sa dernière activité : un import
  commencé il y a plus de `--brouillons-jours` et que quelqu'un reprend encore sera
  supprimé. Prévenez les utilisateurs, ou relevez le seuil.
- **Le cache d'orthophotos ne rajeunit pas à la lecture** : une image très consultée est
  retéléchargée auprès de l'IGN tous les `--cache-jours`.
- **Les passages de `tb_parc_run` supprimés** ne sont plus consultables par leur
  identifiant.
- **Les tables `temp_*_import_*` sans ligne de registre** sont listées, jamais
  supprimées : rien ne date une table de façon fiable. Ne les retirez pas avec l'outil
  `v1/admin/delete-tables-by-prefix`, qui emporterait aussi les brouillons en cours :
  un `DROP TABLE` nommé, après vérification.
- **Sur Kubernetes, la partie disque ne trouve rien juste après un déploiement** : le
  `/tmp` du nouveau pod est vide. Elle sert sur Debian, sur le devbox, ou par
  `kubectl exec` dans un pod qui tourne depuis longtemps.
- **`search_path`** : si vous surchargez les `DB_*` sans `CADRICIEL_PG_DB_SCHEMA`, les
  tables Django (`tb_job`…) peuvent apparaître « absentes ». Le `search_path` est affiché
  en tête de sortie : vérifiez-le.

### 4.1 ter Valider la commande sur un environnement de recette

> [!IMPORTANT]
> Elle a été écrite le 2026-11-26 sans pouvoir être exécutée. Avant la première
> application en production, depuis `backend/` :

```bash
python run_pure_tests.py pyabcd.management.test_purge_temporaires
python manage.py test --settings=pyabcd.settings_test pyabcd.management.test_purge_temporaires
python manage.py purge_temporaires          # sur la recette, en simulation : lire la sortie
```

Le test de cohérence relit les fichiers sources qui produisent les noms de tables et de
fichiers : un changement de convention dans ces fichiers le fait échouer, et c'est voulu.

### 4.2 Où la lancer

| Cible | Comment |
|---|---|
| Debian | `docker compose --env-file .env.prod -f docker-compose.prod.yml exec api python manage.py purge_temporaires` |
| Kubernetes / cloud | `kubectl exec deploy/<api> -- python manage.py purge_temporaires`, ou l'équivalent « exécuter une commande » de l'offre |
| Cadriciel | Depuis un terminal du pod API de l'environnement si la plateforme en donne un. Sinon, depuis le devbox, en surchargeant `DB_HOST`, `DB_PGPORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` pour viser la base de l'environnement — **vérifiez la base affichée en tête** : `settings.py` charge les fichiers `.env` de `.cadriciel/.store/` en priorité sur la ligne de commande. Depuis le devbox, la partie disque porte sur le `/tmp` du devbox, pas sur celui du pod (qui est vidé à chaque déploiement de toute façon) |

Elle peut tourner application ouverte : les seuils ne visent que ce qui a cessé d'être
utilisé depuis des jours. Juste après une release, c'est le moment le plus sûr.

### 4.3 L'autre purge : le Bilan thermique orphelin

`purge_temporaires` ne touche pas aux études. Les études dont le groupe a disparu, et les
bâtiments d'étude dont la ligne de parc a été supprimée, relèvent de :

```bash
python manage.py tb_purge_orphans --dry-run
python manage.py tb_purge_orphans
```

Elle refuse de tourner si la table des groupes est vide, et reprojette ensuite les
colonnes « BT … » des groupes touchés.

### 4.4 Ce qui n'est purgé par rien

À connaître, pour ne pas le chercher dans la sortie de la commande :

| Élément | Pourquoi il reste | Que faire |
|---|---|---|
| Tables `bat<groupe>…` d'un groupe supprimé | La suppression d'un groupe ne retire que sa ligne et son Bilan thermique | Outil d'administration `v1/admin/delete-tables-by-prefix` (ADMIN), avec prudence |
| Accusés et features d'un import de carte jamais finalisé, sur une carte qui existe encore | La table des accusés n'a pas de date : on ne distingue pas un import abandonné d'un import en cours | Finaliser ou annuler l'import depuis la page carte |
| Clés d'accès expirées jamais réutilisées | Supprimées seulement quand on les présente | Sans gravité |
| Sessions Django (`/admin/`) | L'API passe par JWT ; volume faible | `python manage.py clearsessions` |
| Résultats de degrés-heures de chaque température de référence essayée | Ce sont des résultats métier | Rien |
| Journal des révisions | Durable par conception | Rien |

---

## 5. Ce qui ne doit pas entrer dans le dépôt ni dans une image

### 5.1 Le dépôt

Le `.gitignore` refuse déjà, en plus des caches habituels :

| Motif | Pour |
|---|---|
| `/scratch/` | **Brouillons personnels** : notes de reprise de session, essais, exports ponctuels. C'est l'endroit où les poser |
| `.aiw-scripts/` | Scripts ponctuels déposés par la passerelle `aiw` avant exécution |
| `.doc/**/*_completed.html` | Versions autoportantes des documentations, régénérables par `.doc/outils/integrer_ressources_html.py` |
| `*.bak`, `*.orig`, `*.rej`, `*.swp`, `*~` | Sauvegardes d'éditeurs et restes de patchs |
| `backend/pyabcd/scripts/golden_dataset/`, `bench_reports/` | Sorties des scripts de mesure |

Les règles de tri, pour un fichier qui n'est pas du code :

- une **note de travail** (reprise de session, plan, correctif à reporter) va dans
  `scratch/` et n'est pas commitée ;
- un **rapport de chantier** que le code cite va dans
  [historique/](historique/README.md) ;
- ce qui décrit **l'état actuel** pour un lecteur futur va dans `.doc/`, et se tient à
  jour.

### 5.2 L'image de l'API

Le Dockerfile copie tout `backend/` (`COPY . .`).
[backend/.dockerignore](../../backend/.dockerignore) en écarte :

- les fichiers `.env` et `.env.*` — **`settings.py` charge `backend/.env.local` avec
  priorité sur l'environnement du conteneur** : copié dans l'image, il écraserait la
  configuration du déploiement ;
- les caches Python, `static/` et `media/` locaux ;
- les sorties de mesure et les dumps de `migrations/data/`, que seuls des scripts lancés
  à la main lisent.

Le [.dockerignore](../../.dockerignore) de la racine fait de même pour le build du
frontend (`node_modules` à toutes profondeurs, `.env`, outillage, documentation).

### 5.3 Le nettoyage du 2026-11-26

Pour mémoire, ce qui a été retiré du dépôt ce jour-là, et pourquoi :

| Retiré | Raison |
|---|---|
| `SETUP.md`, `Scratchpad.md`, `Daily Notes/` | Restes d'un outil tiers d'assistance, sans rapport avec le projet |
| `REPRISE_SSH_TRANSVERSALITE.md`, `recette/prompts_a_relancer/04_…` | Passation et prompt terminés |
| `launch.json` (racine) | Ancienne copie de `.vscode/launch.json`, que VS Code est seul à lire |
| `.aiw-scripts/renommer_sap_id.py`, `map_add.py.bak` | Script ponctuel déjà appliqué et sa sauvegarde |
| `backend/test.py` | Brouillon contenant un jeton JWT en dur (expiré) — il reste dans l'historique git |
| `backend/setup.py` | Fichier setuptools obsolète ; l'image installe `requirements.txt` |
| `endpoints/{auth,buildings,…,values}.py`, `endpoints/tasks/`, `auth/hello.py`, `auth/secure.py`, `v1/secure.py`, `Excel/ExcelData.py`, deux fichiers vides, `test_excluded_values.py` | Code mort : masqué par des paquets homonymes, jamais importé, ou ne compilant pas |
| `html-editor`, `shared/template-agent`, `rp_ui.ts`, `shared/entities`, `api_recursive_call.ts`, `assets/logo.png`, `frontend/settings.json`, `ACCESS_KEYS_GENERATION.md` | Code et fichiers frontend importés nulle part, ou note obsolète |
| `*_completed.html` | Sorties générées |
| 14 rapports `backend/pyabcd/scripts/*_REPORT.md` | **Déplacés** dans [historique/](historique/README.md) : le code les cite, l'image n'en a pas besoin |

---

## 6. Récapitulatif

```
AVANT    lire les migrations nouvelles · instantané de la base · bibliothèque SQL modifiée ?
         · build_info.py · aucune tâche en cours
PENDANT  build · déploiement (migrate au démarrage)
APRÈS    recharger excel_sql_functions.sql si modifié · collectstatic --clear (Debian)
         · tests de fumée · purge_temporaires (simulation, puis --appliquer)
         · tb_purge_orphans --dry-run, puis sans
```

---

*Rédigé le 2026-11-26 à partir du code de la branche `main` (`entrypoint.sh`,
`migrations/`, `management/commands/`, `api/v1/Utils/temp_file_store.py`,
`endpoints/async_dispatch/task_store.py`, `documents/chunked_upload.py`,
`documents/rapport_import.py`, `thermal_balance/services.py`, `thermal_balance/cleanup.py`).
La commande `purge_temporaires` a été écrite le même jour sans pouvoir être exécutée sur
le poste de rédaction : validez-la d'abord en simulation sur un environnement de recette.*
