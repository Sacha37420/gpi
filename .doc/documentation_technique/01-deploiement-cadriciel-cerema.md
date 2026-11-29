# Déployer pyabcd sur le Cadriciel du CEREMA

<!-- option: cadriciel | A · Cadriciel du CEREMA | Plateforme interne studio.cerema.dev : build Kaniko, Kubernetes, Orion et PostgreSQL fournis. | Pour : développeur ou intégrateur CEREMA · Effort ★☆☆ -->

<!-- badge: Scénario A · Cadriciel -->

> [!NOTE]
> Cible : développeur ou intégrateur disposant d'un compte sur `studio.cerema.dev`.
> Ce document décrit le chemin **nominal** de mise en ligne de l'application sur la
> plateforme Cadriciel, et les points de vigilance identifiés sur ce projet précis.
>
> Pour héberger l'application ailleurs, voir
> [02-infrastructure-serveur-debian.md](02-infrastructure-serveur-debian.md) (serveur nu)
> et [03-deploiement-cloud.md](03-deploiement-cloud.md) (cloud public). Variables,
> flux sortants et prérequis de la base :
> [09-reference-configuration.md](09-reference-configuration.md). Ce qu'il faut faire
> avant et après chaque release, purge des données temporaires comprise :
> [10-release-et-donnees-temporaires.md](10-release-et-donnees-temporaires.md).

---

## 1. Ce que le Cadriciel prend en charge

Le Cadriciel est la plateforme low-code / PaaS interne du CEREMA. Pour un projet
`cadriciel-python` (le template de pyabcd), elle fournit et pilote :

| Élément | Fourni par la plateforme |
|---|---|
| Dépôt de code | GitLab CEREMA (`gitlab.cerema.fr`) |
| Environnement de développement | Cloudrun (VS Code web + SSH, runtimes Python/Node/Bun préinstallés) |
| Fournisseur d'identité | Orion (Keycloak), realm dédié au projet |
| Base de données | PostgreSQL dédié (`db.cerema.dev`), une base par projet, pooler externe port `6543` |
| Administration BDD | pgAdmin (`pg.cerema.dev`) |
| Stockage objet | MinIO (S3) — provisionnable par environnement |
| Cache / files | Redis — provisionnable par environnement |
| SMTP de test | Inbucket (`mail.cerema.dev`) |
| Build d'images | Kaniko, **dans le cluster** (aucun Docker local requis) |
| Registre d'images | OVH Container Registry |
| Exécution | Kubernetes, un namespace par environnement |
| Entrée HTTP + TLS | Ingress nginx + cert-manager (Let's Encrypt), sous-domaines `*.app.cerema.dev` |

**Conséquence pratique :** vous n'écrivez ni Dockerfile frontend, ni manifeste
Kubernetes, ni pipeline CI. Le dépôt contient bien un chart Helm
([kubernetes/](../../kubernetes/)) et contenait un `.gitlab-ci.yml`, mais ce sont
les **vestiges de l'ancien mode de déploiement** (Kaniko + Helm pilotés par GitLab CI) ;
le `.gitlab-ci.yml` a été retiré en septembre 2026 (commits `e318fb5` / `4735e48`) au
profit du pilotage par le studio. Le chart Helm n'est plus qu'un gabarit incomplet
(nom `mon-application`, secret `cadriciel-secrets` attendu mais non créé, pas de
frontend) : le document 03 § 3 dit ce qu'il faut en reprendre pour un hébergement hors
plateforme.

---

## 2. État actuel du projet sur la plateforme

Constaté le 2026-11-26 via le MCP Cadriciel (`list_deployments`, `get_project_status`) :

| | Valeur |
|---|---|
| Projet | `pyabcd` (id `3562`), template `cadriciel-python` |
| Dépôt | `https://gitlab.cerema.fr/dev/perso/sma/pyabcd` — branche par défaut `main` |
| Environnements | `recette` (déployé, branche `recette`), `production` (créé, non exposé), `review/recette` |
| URL publique recette | `https://abcd.app.cerema.dev` (frontend), `https://api-abcd.app.cerema.dev` (API) |
| Namespace K8s recette | `cad-pyabcd-recette-3562` |
| Registre | `cmnjc4hq.c1.gra9.container-registry.ovh.net/library/pyabcd-{api,frontend}` |
| Version déployée en recette | `3.0.15` (API et frontend), commit `272da2a` |
| Durée d'un build | ~4 min 20 (API), ~5 min (frontend) |
| Services provisionnés (recette) | `postgres` |
| Devbox Cloudrun | `cloudrun-neo-sma.app.cerema.dev` → front `app-neo-sma.app.cerema.dev`, API `api-neo-sma.app.cerema.dev` |
| Orion (dev) | `https://orion-bouchon.cerema.dev` |

Ces valeurs bougent à chaque release : revérifiez-les par `list_deployments` plutôt que
de vous fier à ce tableau.

> [!TIP]
> Le pooler PostgreSQL externe est exposé sur `db.cerema.dev:6543` : utilisable depuis
> DBeaver / psql. Les chaînes internes (`…svc.cluster.local`) ne fonctionnent que depuis
> les pods.

---

## 3. Prérequis

1. **Compte studio** actif sur `https://studio.cerema.dev` et accès au dépôt GitLab du projet.
2. **Clé SSH publique** enregistrée dans *Configuration → Clés publiques SSH*, si vous voulez
   attaquer le Cloudrun depuis VS Code / Cursor en Remote-SSH.
3. **MCP Cadriciel** (optionnel mais recommandé) : *Configuration → Configuration MCP*
   fournit la commande de connexion prête à copier, avec une clé d'API personnelle.
   Le dépôt contient déjà un [.mcp.json](../../.mcp.json).
4. Le code à déployer **poussé sur la branche liée à l'environnement** : la plateforme
   builde depuis git, pas depuis votre poste ni depuis le devbox.

---

## 4. Chemin de déploiement

Quatre étapes, dans cet ordre. Chacune existe en version *studio* (écran Déploiement)
et en version *MCP* (utilisable depuis Claude Code).

### Étape 1 — Créer l'environnement

Un environnement = un namespace Kubernetes + une branche source.

```
mcp__cadriciel__create_deployment(project="pyabcd", env="recette", branch="recette")
```

Nom d'environnement en kebab-case (`recette`, `production`, `preprod`…).

### Étape 2 — Provisionner l'infrastructure

**Obligatoire avant tout déploiement de l'API** : sans PostgreSQL provisionné, le
déploiement échoue en `DB_NOT_PROVISIONED`.

```
mcp__cadriciel__provision_deployment(project="pyabcd", env="recette",
                                     services=["postgres"])
```

Par défaut la plateforme provisionne `postgres`, `redis` et `minio`. **pyabcd n'a besoin
que de PostgreSQL** :

- pas de Redis : les tâches longues (`/v1/async/...`) tournent dans un thread du pod API
  lui-même (`api/v1/endpoints/async_dispatch/local_executor.py`), il n'y a **pas de worker
  séparé ni de broker** ;
- pas de MinIO : rien dans le backend ne parle à S3, et aucun code n'écrit dans
  `MEDIA_ROOT` ; les seuls fichiers écrits à l'exécution sont des temporaires du `/tmp`
  du pod ([09 § 6](09-reference-configuration.md#6-disque-et-fichiers-temporaires)).

L'opération est idempotente : elle saute les services déjà présents. Des services
optionnels (RabbitMQ, MongoDB, SFTPGo) sont ajoutables ensuite depuis le catalogue de
l'écran *Environnements*.

### Étape 2 bis — Préparer la base (première fois, puis quand le fichier change)

Deux éléments du moteur de calcul SQL ne sont installés par **aucune migration**
([09 § 2.1](09-reference-configuration.md#21-ce-qui-est-requis)) : l'extension
`pg_trgm` et la bibliothèque `pyabcd.excel_*`. Sans eux, les calculs fonctionnent… sur
l'ancien moteur Python, plus lent, sans le dire.

Depuis le devbox (ou tout poste qui joint le pooler `db.cerema.dev:6543`), avec l'URI
de l'environnement visée (écran *Environnements*, ou `list_deployments`, champ
`connections.postgres`) :

```bash
psql "<URI postgres de l'environnement>" -v ON_ERROR_STOP=1 \
     -c "CREATE EXTENSION IF NOT EXISTS pg_trgm;"
psql "<URI postgres de l'environnement>" -v ON_ERROR_STOP=1 \
     -f backend/pyabcd/api/v1/Excel/sql_compiler/excel_sql_functions.sql
```

La création d'extension demande le droit `CREATE` sur la base : si l'utilisateur de
l'environnement ne l'a pas, demandez-la à l'équipe de la plateforme. La bibliothèque est
à **recharger à chaque release qui modifie `excel_sql_functions.sql`**.

Si la base est neuve, faites d'abord un premier déploiement (étapes 3 et 4) pour que
`migrate` crée le schéma `pyabcd`, puis jouez ces deux commandes.

### Étape 3 — Builder les images

Build Kaniko dans le cluster, tags neutres auto-incrémentés (`3.0.14`, `3.0.15`…),
poussés sur le registre OVH. Un même tag est redéployable sur plusieurs environnements.

```
mcp__cadriciel__build_deployment(project="pyabcd", env="recette", target="both")
```

- `target` : `api`, `frontend` ou `both` (défaut).
- L'appel **attend la fin du build** et rend le statut, l'image produite et la fin des logs.
- Le build API utilise [backend/Dockerfile](../../backend/Dockerfile) (python:3.12-slim,
  GDAL système + binding Python, `collectstatic`, gunicorn) et
  [backend/.dockerignore](../../backend/.dockerignore). Comptez ~4 min 30.
- Le build frontend est généré par la plateforme (Angular 21 → nginx) : **il n'y a pas de
  Dockerfile frontend dans le dépôt**, c'est un point structurant si vous sortez de la
  plateforme (cf. document 02). Comptez ~5 min. Il échoue si le bundle dépasse les
  budgets de `frontend/angular.json` (cas du build `3.0.14`).

### Étape 4 — Déployer

```
mcp__cadriciel__deploy_build(project="pyabcd", env="recette", target="both")
```

Attend le rollout complet (pods `Ready`, ingress basculé du placeholder vers le vrai
service). Sans paramètre `image`, la dernière image buildée avec succès est utilisée.

**Raccourci** — `build_and_deploy` enchaîne build puis déploiement pour chaque cible, et
**s'arrête au premier build en échec** en rendant ses logs :

```
mcp__cadriciel__build_and_deploy(project="pyabcd", env="recette", target="both")
```

C'est la commande à privilégier en usage courant — **après** l'instantané de la base et
la lecture des nouvelles migrations que demande le
[document 10](10-release-et-donnees-temporaires.md#2-avant-la-release) : le démarrage du
pod joue `migrate`, et certaines migrations sont irréversibles.

---

## 5. Configurer l'authentification et les URLs

### 5.1 Sous-domaine public

Il se règle depuis l'écran *Déploiement*. À chaque changement d'URL, la plateforme met à
jour **toutes** les variables liées et redémarre les services concernés :

- `CADRICIEL_CLIENT_REDIRECT_URI` (se termine par `/login`)
- `DECONNEXION_URI` (`/logout`)
- `SERVER_API_URL`
- `ALLOWED_HOSTS`

> [!WARNING]
> Le sous-domaine ne doit **pas** contenir de point. Après un changement, attendez le
> redémarrage complet avant de tester la connexion : les redirections d'authentification
> dépendent de la nouvelle URL.

### 5.2 Orion / Keycloak

```
mcp__cadriciel__configure_deployment(
    project="pyabcd", env="recette",
    orion={"url": "https://orion-bouchon.cerema.dev/realms/<realm>",
           "clientId": "app",
           "realm": "<realm-id>"})
```

Cette commande écrit la configuration puis **redémarre les pods**. C'est elle qui a été
utilisée pour câbler l'environnement `recette` (realm `81b4b9c6-…`, client `app`).

À vérifier côté client Keycloak, sous peine de boucles de redirection :

- URI de redirection `https://<app>.app.cerema.dev/login` et `/logout` ;
- URI de redirection du Swagger : `https://<api>.app.cerema.dev/swagger/oauth2-redirect.html`
  (le bouton *Authorize* du Swagger utilise le flow `authorizationCode` + PKCE, cf.
  `SPECTACULAR_SETTINGS` dans [settings.py](../../backend/pyabcd/settings.py)) ;
- Web origins couvrant l'origine du frontend.

### 5.3 Variables d'environnement

Une variable à la fois, côté secret Kubernetes (défaut), variable GitLab CI, ou les deux :

```
mcp__cadriciel__save_env_var(project="pyabcd", key="DISPATCH_ENABLED",
                             value="True", env="recette", target="both")
```

`target="k8s"` est appliqué à chaud sur le déploiement ; `target="gitlab"` n'est repris
qu'au **prochain build**. Pour une valeur consommée par le frontend
(préfixe `CADRICIEL_CLIENT_*`), poser les deux est le plus sûr.

#### Quelles variables poser

La liste complète des variables lues par l'API et par le frontend, avec leurs valeurs
par défaut, est en [09 § 4 et § 5](09-reference-configuration.md#4-variables-denvironnement-du-backend).
Sur la plateforme, il reste à savoir ceci :

- les variables `CADRICIEL_PG_DB`, `CADRICIEL_CLIENT_*`, `CADRICIEL_API_URL` et
  `CADRICIEL_APP_URL` sont **posées par la plateforme** ; ne les écrasez pas à la main ;
- à vérifier sur chaque environnement déployé (écran *Environnements*), et à poser si la
  plateforme ne l'a pas fait : `SECRET_KEY`, `DEBUG=False` ; puis, selon les modules
  employés, `ALBERT_ENABLED` / `ALBERT_API_KEY`, `THERMAL_LIDAR_ENABLED` ;
- **`DEBUG` vaut `True` si la variable est absente**, et `SECRET_KEY` a une valeur par
  défaut publique : un environnement où personne ne les a posées démarre sans erreur, en
  mode développement ([09 § 3.2](09-reference-configuration.md#32-valeurs-par-défaut-à-ne-jamais-laisser-en-production)) ;
- une variable posée **vide** n'est pas une variable absente : `SQL_ENGINE_KINDS=` bascule
  tous les calculs sur le moteur Python ;
- `CADRICIEL_CLIENT_RUNTIME_CONFIG_URL` n'est lue qu'au build du frontend.

---

## 6. Vérifications après déploiement

```bash
# 1. Le processus API répond (ne teste ni la base ni Keycloak)
curl -s https://<api>.app.cerema.dev/api-open/alive

# 2. Constante de backend/pyabcd/cadriciel/api/build_info.py — mise à jour À LA MAIN :
#    elle ne prouve la version déployée que si on l'a modifiée avant le build.
#    La version réelle est celle que rend list_deployments (champ builds.api.version).
curl -s https://<api>.app.cerema.dev/api-open/last-api-build-time

# 3. Le schéma OpenAPI est généré (donc Django démarre proprement)
curl -s https://<api>.app.cerema.dev/swagger.json | head -c 300

# 4. Le frontend sert bien sa config runtime (ne doit PAS être {"runtime":true} seul)
curl -s https://<app>.app.cerema.dev/assets/config/environment.json
curl -s https://<app>.app.cerema.dev/assets/config.json
```

Puis, dans le navigateur : ouvrir `https://<app>.app.cerema.dev`, se connecter via Orion,
et vérifier dans l'onglet *Réseau* que les requêtes partent bien vers
`https://api-….app.cerema.dev/api/v1/...` — **pas** vers l'origine du frontend.
Connecté en ADMIN, lancez un calcul sur un groupe et suivez-le dans
**Admin → Dev → Tâches asynchrones** : c'est le seul test de la chaîne asynchrone
(`/monitor/queues` est un bouchon qui répond toujours `ok`).

Côté base, la présence du moteur de calcul SQL (étape 2 bis) se vérifie ainsi :

```bash
psql "<URI postgres de l'environnement>" -c "\dx pg_trgm" -c "\df pyabcd.excel_*"
```

Côté plateforme :

```
mcp__cadriciel__list_deployments(project="pyabcd", env="recette")   # rollout, images, services
mcp__cadriciel__get_project_status(project="pyabcd")                # URLs, services, état
mcp__cadriciel__get_platform_health()                               # santé plateforme
```

---

## 7. Pièges connus sur ce projet

Ces points ont déjà coûté du temps ; ils sont documentés dans
[frontend/README.md](../../frontend/README.md) (§ Bugs connus) et en commentaires de code.

### 7.1 Config runtime du frontend en deux chemins

Deux mécanismes écrivent la configuration du frontend, à des endroits différents :

- au **build plateforme** (contexte = dépôt git, `.env` gitignorés), `processor.ts` produit
  un `assets/config.json` réduit à `{"runtime": true}` ;
- au **démarrage du pod**, l'entrypoint nginx de la plateforme génère la config depuis les
  variables `CADRICIEL_CLIENT_*` dans `assets/config/environment.json`.

`src/main.ts` fetche désormais **les deux** et fusionne, le fichier plateforme primant.
Si l'un des deux chemins retourne du vide, la conséquence visible est une **navigation
morte** : sans `orionUrl`, l'`AuthGuard` ne peut ni valider le token ni rediriger vers
Keycloak, donc il annule la navigation (la home s'affiche, les clics ne font rien).

### 7.2 `serverApiUrl` sans suffixe `/api`

La plateforme écrit `serverApiUrl` sans `/api`, alors que les services passent des chemins
`/v1/...`. `main.ts` normalise en ajoutant le suffixe. Si vous réimplémentez le bootstrap
ailleurs, reproduisez cette normalisation, sinon les appels partent sur l'origine de la page.

### 7.3 `ALLOWED_HOSTS` et l'auto-appel loopback

Le dispatch async s'auto-appelle en HTTP sur `127.0.0.1` **depuis le pod lui-même**.
`settings.py` réinjecte donc systématiquement `127.0.0.1` et `localhost` dans
`ALLOWED_HOSTS`, quelle que soit la valeur fournie. Ne pas « nettoyer » ce comportement :
sans lui, chaque requête loopback tombe en `DisallowedHost` (400).

### 7.4 Réglage gunicorn non négociable

La ligne `CMD` du Dockerfile n'est pas cosmétique :

```
gunicorn --worker-class gthread --workers 2 --threads 4 --timeout 600
```

Le thread de calcul occupe un worker pendant plusieurs minutes (traitement d'un lot de
bâtiments). Avec le défaut (1 worker sync, timeout 30 s), le pod ne répond plus à rien
pendant un calcul — healthcheck compris — et gunicorn tue son propre worker.

### 7.5 Les tâches async ne survivent pas au redémarrage du pod

`local_executor.py` plafonne à 4 traitements concurrents (`MAX_CONCURRENT`) **par
processus gunicorn**, soit 8 par pod, et perd les tâches en cours si le pod redémarre ;
c'est le garde-fou d'ancienneté de `task_store.get_task` qui les déclare périmées à la
lecture (30 minutes). À garder en tête avant de redéployer en pleine campagne de calcul.
Les lignes de ces tâches restent en base ensuite : la commande `purge_temporaires` les
retire ([document 10](10-release-et-donnees-temporaires.md#4-purger-les-données-temporaires)).

### 7.6 Des migrations irréversibles jouées au démarrage

> [!CAUTION]
> Chaque démarrage du pod API joue `migrate`. `0015` et `0031` sont irréversibles —
> `0031_cartes_geojson_par_lots` **supprime toutes les cartes chargées** — et `0016` à
> `0028` remplacent les méthodes de calcul « IDF » par leur version de référence
> ([09 § 2.3](09-reference-configuration.md#23-ce-que-les-migrations-écrivent)). Prenez un
> instantané (`mcp__cadriciel__create_db_snapshot`) avant tout déploiement qui apporte de
> nouvelles migrations.

### 7.7 Écriture de secret Kubernetes parfois en échec

Un `save_env_var` en `target="k8s"` a déjà échoué côté plateforme (HTTP 500) alors que la
variante GitLab passait. Vérifiez la valeur effective après coup
(`list_deployments`, ou l'écran *Environnements*) plutôt que de supposer le succès.

---

## 8. Dépannage rapide

| Symptôme | Piste |
|---|---|
| `DB_NOT_PROVISIONED` au déploiement | `provision_deployment` n'a pas été joué sur cet environnement |
| Build API en échec sur GDAL | Le Dockerfile aligne GDAL Python sur `gdal-config --version` ; un changement d'image de base casse l'alignement |
| Front OK, clics sans effet | Config runtime vide → § 7.1 |
| Appels API vers `app-…` au lieu de `api-…` | `serverApiUrl` / `runtimeConfigUrl` → § 7.1 et 7.2 |
| `DisallowedHost` dans les logs API | `ALLOWED_HOSTS` → § 7.3 |
| Boucle de login / retour Keycloak KO | Redirect URIs du client Keycloak, ou changement d'URL sans attendre le redémarrage |
| 504 sur un traitement long | `--timeout` gunicorn, ou passer par `/v1/async/...` plutôt que l'appel synchrone |
| Swagger « Authorize » ne revient pas | `SECURE_CROSS_ORIGIN_OPENER_POLICY` et l'URI `…/swagger/oauth2-redirect.html` côté Keycloak |
| Build frontend en échec sans erreur de code | Budget du bundle dépassé (`frontend/angular.json`, section `budgets`) |
| Calculs nettement plus lents qu'en recette, `Erreur d'exécution SQL pour kind_id=` dans les logs | Bibliothèque `excel_sql_functions.sql` absente ou périmée, ou `pg_trgm` manquant → étape 2 bis |
| Toutes les cartes ont disparu après un déploiement | Migration `0031` (§ 7.6) : restaurer l'instantané, ou réimporter les fichiers sources |
| Une méthode « IDF » retouchée dans l'interface est revenue à l'état d'origine | Migrations `0016`–`0028`, idempotentes par nom (§ 7.6) |
| Personne n'est administrateur sur une base neuve | Liste `ADMINS` de `0001_initial.py` ([09 § 2.4](09-reference-configuration.md#24-le-premier-administrateur)) |
| Enrichissement ou Bilan thermique en échec hôte par hôte | Flux sortants du pod ([09 § 7](09-reference-configuration.md#7-flux-réseau-sortants)) |

Logs applicatifs : écran *Logs* du projet dans le studio, ou
`mcp__cadriciel__run_command` sur le devbox.

---

*Rédigé le 2026-09-09 à partir du code du dépôt (branche `recette`), de la documentation
du studio Cadriciel et de l'état réel de l'environnement `recette` interrogé via le MCP.
Révisé le 2026-11-26 (branche `main`, environnement `recette` en version 3.0.15).*
