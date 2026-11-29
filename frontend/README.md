# Cadriciel Front

Ce projet est une application Angular utilisant une architecture spécifique pour simplifier le développement et le déploiement.

## Architecture & Fonctionnalités

### 1. Routing Basé sur les Fichiers (File-based Routing)

Le routing est généré automatiquement en fonction de la structure des fichiers dans `src/app/pages`.

- **Création d'une page** : Créez un fichier `mon-nom.page.ts` dans un dossier.
  - Exemple : `src/app/pages/home/demo.page.ts` générera la route `/home/demo`.
- **Paramètres** : Utilisez des crochets `[]` ou un underscore `_` pour les paramètres de route.
  - Exemple : `src/app/pages/users/[id].page.ts` générera la route `/users/:id`.
- **Layouts** : Placez vos pages dans un dossier `(layoutName)` pour appliquer un layout spécifique.
  - Exemple : `src/app/pages/(admin)/dashboard.page.ts` utilisera le layout `admin`.
- **Index** : Un fichier `index.page.ts` correspond à la route racine du dossier.

Le fichier de routes généré se trouve dans `src/app/app.routes.gen.ts`. Ne le modifiez pas manuellement.

### 2. Gestion de l'Environnement

La configuration de l'environnement est automatisée et unifiée pour le développement et la production.

- **Fichier `.env`** : Définissez vos variables d'environnement dans un fichier `.env` à la racine (ou `../.env`).
  - Les variables doivent être préfixées par `CLIENT_` (configurable).
  - Exemple : `CLIENT_API_URL=http://localhost:8080/api`
- **Génération** : Le script `scripts/processor.ts` génère automatiquement `src/environments/environment.ts`.
- **Runtime Configuration** : Pour le déploiement (Docker/Kubernetes), la configuration est injectée au démarrage via un fichier `config.json`.
  - En local, cela est géré par la propriété `dynamic: true` dans `front.config.ts`.
  - En production, la variable d'environnement `APP_CONFIG` est injectée dans le conteneur et convertie en `config.json`.

### 3. Auto-Scaffolding (Squelettes Automatiques)

Lorsque vous créez un fichier vide avec une extension spécifique dans les dossiers surveillés (ex: `src/app/services`), le squelette de code est généré automatiquement.

Extensions supportées :
- `.service.ts` : Service injectable (`root`).
- `.component.ts` : Composant standalone.
- `.pipe.ts` : Pipe standalone.
- `.directive.ts` : Directive standalone.
- `.guard.ts` : Guard fonctionnel (`CanActivateFn`).
- `.interceptor.ts` : Intercepteur fonctionnel (`HttpInterceptorFn`).
- `.interface.ts` : Interface TypeScript.
- `.model.ts` : Classe modèle.

Il suffit de faire `touch src/app/services/mon-service.service.ts` et le code de base sera rempli.

### 4. Configuration du Processeur

Le comportement de ces outils est configuré dans `front.config.ts` à la racine du projet. Vous pouvez y activer/désactiver le routing, l'environnement ou le scaffolding, et changer les dossiers surveillés.

---

## Développement

### Pré-requis
- [Bun](https://bun.sh/) (recommandé) ou Node.js

### Commandes

- **Démarrer le serveur de développement** :
  ```bash
  bun run start
  # ou
  npm start
  ```
  Cela lance le processeur en mode "watch" (pour générer les routes/envs/fichiers) et le serveur Angular (`ng serve`).

- **Construire l'application** :
  ```bash
  bun run build
  # ou
  npm run build
  ```

- **Lancer les tests** :
  ```bash
  bun run test
  # ou
  npm run test
  ```

## Structure des Dossiers

- `src/app/pages` : Pages de l'application (routing automatique).
- `src/app/services`, `src/app/components`, etc. : Dossiers surveillés pour l'auto-scaffolding.
- `src/shared` : Code partagé (layouts, utilitaires).
- `scripts` : Scripts de build et de processeur (`processor.ts`, `bun-wrapper.sh`).
- `docker` : Fichiers liés à Docker.
- `kubernetes` : Helm charts pour le déploiement.

## Budget du bundle initial

`angular.json` fixe, en configuration **production uniquement**, un budget sur
le bundle initial : avertissement à 10 MB, erreur à 12 MB. L'erreur fait
**échouer le build** — et seul le build de production applique ces budgets, si
bien qu'un `ng build --configuration development` vert ne garantit rien de ce
côté.

Au 2026-11-24, l'initial pèse **9,62 MB** (2,10 MB transférés).

**Avant de relever ces seuils, regarde s'il n'y a pas une dépendance lourde
dans le bundle initial qui n'a rien à y faire.** C'est arrivé : en important
`MeshViewerComponent` dans `shared/identity-card/`, three.js est entré dans
l'initial pour toute l'application — alors qu'il ne servait qu'aux groupes
affichant un flux par paroi. Les vues 3D sont passées en `@defer`, three.js est
redevenu un chunk paresseux de 521 kB, et l'initial a perdu un demi-mégaoctet.
Relever le seuil aurait masqué le défaut et fait payer ce poids à tout le monde.

Les deux leviers connus, par ordre de rendement :

1. **three.js**, par `MeshViewerComponent`. Déjà différé partout : les pages du
   Bilan thermique sont elles-mêmes chargées à la demande, et la carte
   d'identité le charge par `@defer`. Si une nouvelle page partagée l'importe
   statiquement, le budget sautera de nouveau.
2. **Les types de graphiques ECharts** (`LineChart`, `BarChart`,
   `BoxplotChart` et leurs composants), enregistrés par `echarts.use([...])` au
   chargement de `shared/identity-card/` et `shared/dashboard/`. Un
   `echarts.use` au niveau module tire ces types dans l'initial. Les passer en
   `await import('echarts/charts')`, au premier élément de module rencontré,
   récupérerait l'essentiel du reste — au prix d'un garde sur le rendu, la
   directive `echarts` ne devant pas s'exécuter avant l'enregistrement.

**Le déclencheur d'un `@defer` n'est pas indifférent sur ces pages.** La page
des fiches monte une carte **cachée**, positionnée hors champ, pour exporter
fiche par fiche. Un `on viewport` ne s'armerait jamais sur elle et l'export
rendrait un vide, sans erreur. Utiliser `when <les données sont là>`.

Les avertissements CommonJS (`canvg`, `plotly.js-dist-min`, `leaflet`,
`html2canvas`, `file-saver`) sont indépendants de ce budget et connus de longue
date : ces paquets ne sont pas en modules ES, ce qui empêche certaines
optimisations sans rien casser.

## Bugs connus (résolus)

### Les appels API partaient vers l'origine du frontend (`app-...`) au lieu du backend (`api-...`)

**Symptôme** : en environnement de déploiement (ex. `https://app-neo-sma.app.cerema.dev`), les requêtes vers
le backend étaient émises vers `https://app-neo-sma.app.cerema.dev/api/v1/...` au lieu de
`https://api-neo-sma.app.cerema.dev/api/v1/...`.

**Cause racine confirmée** : la variable d'environnement plateforme `CADRICIEL_CLIENT_RUNTIME_CONFIG_URL`
valait `assets/config/environment.json` — un chemin qui n'a jamais existé (le fichier de config runtime
réellement généré et servi est `assets/config.json`, cf. `scripts/processor.ts`). `processor.ts` grave cette
variable telle quelle dans `src/environments/environment.ts` (`runtimeConfigUrl`) à chaque build/watch, donc
`src/main.ts` la lisait déjà positionnée sur le mauvais chemin *avant même son premier `fetch()`* — le
fallback `|| 'assets/config.json'` codé dans `main.ts` ne pouvait jamais s'appliquer, quel que soit le
correctif apporté à ce fichier. Le fetch échouait silencieusement (404), `ApplicationConfigService
.endpointPrefix` restait vide, et les requêtes se résolvaient comme des URLs relatives contre l'origine de
la page (le frontend) plutôt que contre le backend.

Diagnostiqué en confrontant le contenu réel de `environment.ts` sur le devbox (`CADRICIEL_CLIENT_*` dans
`frontend/.env`) à la stack trace de l'erreur réseau dans la console navigateur (`main.ts:17`, avant toute
exécution applicative).

**Correctif** : `CADRICIEL_CLIENT_RUNTIME_CONFIG_URL=assets/config.json` — corrigé dans `frontend/.env` du
devbox (repris automatiquement par `processor.ts --watch`) et sauvegardé comme variable GitLab CI
(`mcp__cadriciel__save_env_var`, effective au prochain build). La sauvegarde côté secret Kubernetes a échoué
(HTTP 500 côté plateforme) — à réessayer ou corriger manuellement via le studio Cadriciel si un redémarrage
complet du pod (hors devbox) réintroduit la valeur erronée.

`PyabcdApplicationConfigService` (`src/app/services/pyabcd-application-config.service.ts`) reste en place
comme filet de sécurité (remplace `app-` par `api-` dans le hostname si jamais `endpointPrefix` redevenait
vide) mais n'est plus le correctif principal.

### En déploiement (recette), navigation morte : clic sans effet sur la home, URL profonde renvoyée à la racine

**Symptôme** : sur `https://abcd.app.cerema.dev`, la home s'affiche mais cliquer sur les cartes `/app/...`
ne fait rien ; entrer l'URL à la main renvoie à la racine de l'hôte.

**Cause racine confirmée** : le `config.json` servi ne contenait que `{"runtime": true}` — aucune config
OAuth. Sans `orionUrl`, l'`AuthGuard` ne peut ni valider le token ni rediriger vers Keycloak : il annule
la navigation. Deux mécanismes distincts s'étaient ratés en même temps :

- au **build plateforme** (contexte = dépôt git), `processor.ts` ne trouve aucun `.env` (gitignorés) et
  bake un `assets/config.json` vide ;
- au **démarrage du pod**, l'entrypoint nginx de la plateforme génère bien la config depuis les variables
  `CADRICIEL_CLIENT_*` de l'environnement… mais dans `assets/config/environment.json` (l'« ancien chemin »),
  pas dans `assets/config.json` que `main.ts` fetchait.

Sur le devbox c'est l'inverse (le processor remplit `assets/config.json`, `environment.json` n'existe pas),
d'où le correctif précédent qui marchait en dev et pas en déploiement.

**Correctif** : `main.ts` fetche désormais les deux chemins et fusionne (le fichier plateforme prime),
et normalise `serverApiUrl` pour garantir le suffixe `/api` (la plateforme l'écrit sans). Les valeurs
d'auth de l'environnement recette ont été posées via `configure_deployment` (Orion bouchon, realm
`81b4b9c6-…`, client `app`).
