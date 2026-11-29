# Infrastructure requise et installation sur un serveur Debian

<!-- option: debian | B · Serveur Debian | Serveur nu, Docker Compose, nginx + certbot, Keycloak auto-hébergé : tout est à installer. | Pour : administrateur système · Effort ★★★ -->

<!-- badge: Scénario B · Serveur Debian -->

> [!NOTE]
> Cible : administrateur système devant héberger pyabcd **hors plateforme Cadriciel**,
> sur un serveur Debian neuf (Debian 12 « bookworm » ou 13 « trixie »), par exemple
> chez une collectivité ou sur une VM interne.
>
> Pour le déploiement sur la plateforme CEREMA, voir
> [01-deploiement-cadriciel-cerema.md](01-deploiement-cadriciel-cerema.md).
> Pour les offres cloud, voir [03-deploiement-cloud.md](03-deploiement-cloud.md).
> Variables, flux sortants et prérequis de la base :
> [09-reference-configuration.md](09-reference-configuration.md). Procédure de release
> et purge des données temporaires :
> [10-release-et-donnees-temporaires.md](10-release-et-donnees-temporaires.md).

---

## 1. Architecture cible

```
                      Internet
                          │  443/tcp
                 ┌────────▼─────────┐
                 │  nginx (hôte)    │  TLS Let's Encrypt
                 │  reverse proxy   │  sert aussi /static/ de l'API
                 └───┬──────────┬───┘
        app.exemple.fr│          │api.exemple.fr
           ┌──────────▼──┐   ┌───▼───────────────┐
           │  frontend   │   │  api (Django)     │──► services publics
           │  nginx+SPA  │   │  gunicorn gthread │    (IGN, BDNB, Albert…)
           │  :8080      │   │  :8000   /tmp     │
           └─────────────┘   └───┬───────────┬───┘
                                 │           │
                    ┌────────────▼──┐   ┌────▼──────────────┐
                    │ PostgreSQL 15 │   │ Keycloak (OIDC)   │
                    │ + pg_trgm     │   │ auth.exemple.fr   │
                    │ :5432         │   │ :8081             │
                    └───────┬───────┘   └────┬──────────────┘
                            │                │
                     volume pgdata     base `keycloak`
```

| Brique | Rôle | Obligatoire ? |
|---|---|---|
| **Reverse proxy TLS** (nginx + certbot) | Terminaison HTTPS, routage `app.` / `api.` / `auth.`, statiques de l'API | Oui |
| **API Django** (gunicorn) | Backend REST, calculs, tâches asynchrones dans le processus | Oui |
| **Frontend** (nginx servant le build Angular) | SPA + configuration injectée au démarrage | Oui |
| **PostgreSQL 15+** avec `pg_trgm` et la bibliothèque `pyabcd.excel_*` | Toutes les données métier, moteur de calcul SQL | Oui |
| **Keycloak** (image `cerema/orion-cadriciel` ou Keycloak amont) | Fournisseur d'identité OIDC | Oui en mode `keycloak` ; contournable en mode `guest` |
| **Accès sortant** vers les services publics | Enrichissement, Bilan thermique, Albert | Selon les modules employés ([09 § 7](09-reference-configuration.md#7-flux-réseau-sortants)) |

**Ce dont l'application n'a PAS besoin** — vérifié dans le code :

- ni Redis, ni RabbitMQ, ni Celery : les tâches longues tournent dans des threads du
  processus API (`api/v1/endpoints/async_dispatch/local_executor.py`) ; leur état est en
  base, dans `async_user_tasks` ;
- ni stockage objet S3, ni **volume média** : aucun code n'écrit dans `MEDIA_ROOT`. Les
  seuls fichiers écrits à l'exécution sont des temporaires de `/tmp`
  ([09 § 6](09-reference-configuration.md#6-disque-et-fichiers-temporaires)) ;
- ni **PostGIS** : aucun champ géométrique en base
  ([09 § 2.2](09-reference-configuration.md#22-ce-qui-nest-pas-requis)) ;
- ni worker séparé à déployer ou à superviser.

### 1.1 Une seule instance d'API

L'état des tâches est en base et le verrou « un seul travail lourd à la fois » du Bilan
thermique est un verrou consultatif PostgreSQL : ce n'est donc pas le suivi des tâches
qui interdit plusieurs répliques. Ce sont deux autres faits :

1. **Les tâches meurent avec le processus.** Une tâche tourne dans un thread de
   l'instance qui l'a acceptée : redémarrer ou supprimer l'instance perd le calcul
   (les tâches du Bilan thermique sont déclarées abandonnées après 30 minutes).
2. **`/tmp` n'est pas partagé.** Les fragments d'un envoi de document et les rapports
   d'import y sont écrits : derrière deux répliques sans affinité, le fragment suivant
   ou la lecture du rapport tombe sur l'autre instance.

Restez à **une instance API**.

Le plafond de tâches simultanées vaut 4 **par processus** gunicorn, soit 8 par instance
avec `--workers 2`. Ces tâches rappellent l'API en boucle locale et occupent chacune un
thread : 8 tâches longues peuvent saturer les 2 × 4 threads, sonde de vie comprise. Ne
réduisez pas `--threads`.

### 1.2 Dimensionnement indicatif

| Usage | vCPU | RAM | Disque |
|---|---|---|---|
| Recette / démo (1 collectivité) | 2 | 4 Go | 40 Go SSD |
| Production (quelques collectivités, calculs par lots) | 4 | 8 Go | 100 Go SSD |
| Production avec Bilan thermique sur des parcs | 8 | 16 Go | 200 Go SSD + sauvegardes externalisées |

La consommation de l'API monte pendant les imports Excel, les analyses par lot
(`openpyxl`, `numpy`) et surtout le **Bilan thermique** :

| Calcul thermique | Durée | Mémoire en plus |
|---|---|---|
| 1 630 triangles (mesuré) | 24 s | +61 Mo |
| 20 000 triangles (plafond par défaut, extrapolé) | ~5 min | ~+750 Mo |
| 200 000 triangles (plafond maximal, extrapolé) | ~50 min | ~7,5 Go |

Le LiDAR (`THERMAL_LIDAR_ENABLED`) est coupé par défaut pour la même raison. Un seul
travail lourd tourne à la fois sur toute la plateforme. PostgreSQL veut au moins 2 Go
pour lui.

---

## 2. Ce qui manque dans le dépôt et qu'il faut écrire

À la différence du backend, **le frontend n'a pas de Dockerfile** : sur la plateforme,
l'image Angular → nginx est générée côté Cadriciel. Il n'en est pas ajouté au dépôt, pour
ne pas interférer avec ce build de plateforme. Pour héberger ailleurs, créez deux fichiers,
donnés en intégralité au § 4.4 :

- `frontend/Dockerfile` (build Angular, puis nginx) ;
- `frontend/docker-entrypoint.sh` (génère `assets/config/environment.json` à partir des
  variables `CADRICIEL_CLIENT_*` du conteneur — ce que fait l'entrypoint nginx de la
  plateforme, et ce que `src/main.ts` attend).

Le [nginx.conf](../../nginx.conf) à la racine du dépôt sert `/usr/share/nginx/html` avec
un repli SPA `try_files $uri $uri/ /index.html`.

**Les statiques de l'API (assets du Swagger, admin Django) ne sont servis par Django que
si `DEBUG=True`** ([urls.py](../../backend/pyabcd/urls.py), dernières lignes). En
production, c'est le reverse proxy qui les sert (§ 4.6).

---

## 3. Préparation du serveur Debian

### 3.1 Système de base

```bash
# En root
apt update && apt full-upgrade -y
apt install -y ca-certificates curl gnupg git ufw fail2ban unattended-upgrades \
               rsync openssl

timedatectl set-timezone Europe/Paris
hostnamectl set-hostname pyabcd-prod
```

Créer un compte de service non privilégié :

```bash
adduser --disabled-password --gecos "" pyabcd
```

### 3.2 Pare-feu

```bash
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw enable
```

**N'ouvrez pas 5432 sur Internet.** PostgreSQL reste sur le réseau Docker interne ; pour
un accès administrateur, passez par un tunnel SSH :
`ssh -L 5432:127.0.0.1:5432 pyabcd@serveur`.

Si votre politique filtre aussi le trafic **sortant**, ouvrez les hôtes listés en
[09 § 7](09-reference-configuration.md#7-flux-réseau-sortants) : sans eux,
l'enrichissement et le Bilan thermique échouent hôte par hôte.

### 3.3 Durcissement SSH

Dans `/etc/ssh/sshd_config` : `PermitRootLogin no`, `PasswordAuthentication no`,
puis `systemctl restart ssh`. Vérifiez d'abord que votre clé publique fonctionne.

### 3.4 Docker Engine

```bash
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg \
  | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
chmod a+r /etc/apt/keyrings/docker.gpg

echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
https://download.docker.com/linux/debian $(. /etc/os-release && echo $VERSION_CODENAME) stable" \
  > /etc/apt/sources.list.d/docker.list

apt update
apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
usermod -aG docker pyabcd
systemctl enable --now docker
docker compose version   # doit répondre v2.x
```

Limitez la taille des journaux Docker dans `/etc/docker/daemon.json`, puis
`systemctl restart docker` :

```json
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "50m", "max-file": "5" }
}
```

### 3.5 Reverse proxy et certificats

```bash
apt install -y nginx certbot python3-certbot-nginx
systemctl enable --now nginx
```

Les trois enregistrements DNS `A`/`AAAA` (`app.`, `api.`, `auth.`) doivent pointer sur
le serveur **avant** de demander les certificats.

---

## 4. Installation de l'application

### 4.1 Récupérer le code

```bash
sudo -iu pyabcd
git clone https://gitlab.cerema.fr/dev/perso/sma/pyabcd.git /home/pyabcd/pyabcd
cd /home/pyabcd/pyabcd
git checkout main       # ou le tag à déployer
```

### 4.2 Désigner le premier administrateur

> [!IMPORTANT]
> **Avant le premier démarrage**, remplacez le contenu de la liste `ADMINS` de
> `backend/pyabcd/migrations/0001_initial.py` par l'adresse de votre administrateur (celle
> du claim `email` de son jeton). Telle que livrée, elle ne contient qu'un compte de
> l'équipe de développement : sans cette étape, **personne** n'est administrateur sur votre
> installation. L'autre méthode, après coup, est en
> [09 § 2.4](09-reference-configuration.md#24-le-premier-administrateur).

### 4.3 Générer les secrets

Des secrets alphanumériques évitent tout problème d'échappement dans le fichier
d'environnement (Compose interprète `$` dans un `--env-file`) :

```bash
cd /home/pyabcd/pyabcd
umask 077
DJANGO_SECRET=$(openssl rand -base64 64 | tr -dc 'A-Za-z0-9' | head -c 60)
PG_PASSWORD=$(openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 32)
KC_PASSWORD=$(openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 24)
```

### 4.4 Fichier d'environnement de production

`/home/pyabcd/pyabcd/.env.prod` (mode `600`, **jamais commité**) :

```bash
# --- Domaines ---------------------------------------------------------------
APP_DOMAIN=app.exemple.fr
API_DOMAIN=api.exemple.fr
AUTH_DOMAIN=auth.exemple.fr

# --- PostgreSQL -------------------------------------------------------------
POSTGRES_DB=pyabcd
POSTGRES_USER=pyabcd
POSTGRES_PASSWORD=<PG_PASSWORD>

# --- Django -----------------------------------------------------------------
SECRET_KEY=<DJANGO_SECRET>
DEBUG=False
ALLOWED_HOSTS=api.exemple.fr
CORS_ALLOWED_ORIGINS=https://app.exemple.fr
API_URI=api.exemple.fr
DB_HOST=db
DB_PGPORT=5432
DB_NAME=pyabcd
DB_USER=pyabcd
DB_PASSWORD=<PG_PASSWORD>
DISPATCH_ENABLED=True

# --- Authentification OIDC --------------------------------------------------
CADRICIEL_AUTH_STRATEGY=keycloak
CADRICIEL_CLIENT_ORION_URL=https://auth.exemple.fr/realms/pyabcd
JWT_ISSUER_URI=https://auth.exemple.fr/realms/pyabcd/.well-known/openid-configuration
KEYCLOAK_CLIENT_ID=app

# --- Keycloak (administrateur initial) --------------------------------------
KEYCLOAK_ADMIN_USER=admin
KEYCLOAK_ADMIN_PASSWORD=<KC_PASSWORD>

# --- Frontend (injectées au démarrage du conteneur) -------------------------
CADRICIEL_CLIENT_CLIENT_ID=app
CADRICIEL_CLIENT_REDIRECT_URI=https://app.exemple.fr/login
CADRICIEL_CLIENT_DECONNEXION_URI=https://app.exemple.fr/logout
CADRICIEL_CLIENT_SERVER_API_URL=https://api.exemple.fr

# --- Modules facultatifs (cf. 09-reference-configuration.md § 4) ------------
# ALBERT_ENABLED=True
# ALBERT_API_KEY=<clé de la plateforme>
# THERMAL_LIDAR_ENABLED=False
```

```bash
chmod 600 .env.prod
```

- `ALLOWED_HOSTS` n'a pas besoin de `127.0.0.1` : `settings.py` l'ajoute toujours pour
  la boucle locale des tâches asynchrones.
- `CADRICIEL_CLIENT_SERVER_API_URL` s'écrit sans `/api` final : `main.ts` l'ajoute.
- `MEDIA_ROOT`, `MEDIA_URL` et `ASYNC_LOOPBACK_URL` sont inutiles ici (valeurs par
  défaut correctes).
- **Ne laissez aucun `backend/.env.local`** sur le serveur : `settings.py` le charge en
  priorité sur l'environnement du conteneur
  ([09 § 3.1](09-reference-configuration.md#31-ordre-de-chargement)).

### 4.5 Créer l'image du frontend

`frontend/Dockerfile`, construit **depuis la racine du dépôt**
(`docker build -f frontend/Dockerfile .`) :

```dockerfile
# ---- Étape 1 : build Angular ------------------------------------------------
# Node >= 22.12 : processor.ts est lancé par `node --experimental-strip-types`.
FROM node:22-bookworm-slim AS build
WORKDIR /src

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
# `npm run build` appelle `bunx ng build` : les deux étapes sont lancées sans Bun.
# 1. processor.ts génère les routes, src/environments/environment.ts et
#    src/assets/config.json (réduit à {"runtime": true} faute de fichier .env) ;
# 2. ng build produit dist/front2/browser.
RUN npm run generate && npx ng build

# ---- Étape 2 : service statique --------------------------------------------
FROM nginx:1.27-alpine
COPY --from=build /src/dist/front2/browser /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY frontend/docker-entrypoint.sh /docker-entrypoint.d/40-app-config.sh
RUN chmod +x /docker-entrypoint.d/40-app-config.sh
EXPOSE 80
```

- Le [.dockerignore](../../.dockerignore) de la racine doit exclure `**/node_modules`,
  sinon le `node_modules` d'un poste de développement écrase celui de `npm ci`.
- `dist/front2/browser` est la sortie par défaut du projet `front2` de
  [frontend/angular.json](../../frontend/angular.json) (aucun `outputPath` n'y est fixé).
  Vérifiez-la si vous changez de version d'Angular.

`frontend/docker-entrypoint.sh` — **la pièce qui remplace l'entrypoint de la
plateforme**. Il écrit les variables `CADRICIEL_CLIENT_*` du conteneur, en camelCase,
dans le fichier que `main.ts` lit en second et qui prime :

```sh
#!/bin/sh
# Génère la configuration runtime du SPA à partir des variables CADRICIEL_CLIENT_*.
set -e

TARGET_DIR=/usr/share/nginx/html/assets
mkdir -p "$TARGET_DIR/config"

cat > "$TARGET_DIR/config/environment.json" <<EOF
{
  "runtime": true,
  "orionUrl": "${CADRICIEL_CLIENT_ORION_URL}",
  "clientId": "${CADRICIEL_CLIENT_CLIENT_ID}",
  "redirectUri": "${CADRICIEL_CLIENT_REDIRECT_URI}",
  "deconnexionUri": "${CADRICIEL_CLIENT_DECONNEXION_URI}",
  "serverApiUrl": "${CADRICIEL_CLIENT_SERVER_API_URL}"
}
EOF

# main.ts lit d'abord assets/config.json : on garantit son existence.
[ -f "$TARGET_DIR/config.json" ] || echo '{"runtime": true}' > "$TARGET_DIR/config.json"

echo "[entrypoint] config runtime générée pour ${CADRICIEL_CLIENT_SERVER_API_URL}"
```

- Les clés doivent être en **camelCase** : `auth.service.ts` lit `orionUrl`, `clientId`,
  `redirectUri`, `deconnexionUri`, et `main.ts` lit `serverApiUrl`. Une clé mal nommée
  produit le symptôme « navigation morte » décrit au § 7.1 du document 01.
- Ce script ne fait pas tout ce que fait `processor.ts` : il ne type pas les valeurs et
  ne gère pas les clés imbriquées. Il suffit aux cinq clés ci-dessus.
- `CADRICIEL_CLIENT_RUNTIME_CONFIG_URL` est inutile au démarrage : `main.ts` ne la lit
  qu'au build.

### 4.6 Composition de production

`/home/pyabcd/pyabcd/docker-compose.prod.yml` :

```yaml
services:
  db:
    image: postgres:15-alpine          # PostGIS inutile ; postgis/postgis convient aussi
    restart: unless-stopped
    environment:
      POSTGRES_DB: ${POSTGRES_DB}
      POSTGRES_USER: ${POSTGRES_USER}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    volumes:
      - pgdata:/var/lib/postgresql/data
      - ./docker/init-db:/docker-entrypoint-initdb.d:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER} -d ${POSTGRES_DB}"]
      interval: 10s
      timeout: 5s
      retries: 5
    networks: [back]

  keycloak:
    image: cerema/orion-cadriciel      # ou quay.io/keycloak/keycloak:<version figée>
    restart: unless-stopped
    command: start
    environment:
      # Keycloak >= 26 : KC_BOOTSTRAP_ADMIN_* ; versions antérieures : KEYCLOAK_ADMIN*
      KC_BOOTSTRAP_ADMIN_USERNAME: ${KEYCLOAK_ADMIN_USER}
      KC_BOOTSTRAP_ADMIN_PASSWORD: ${KEYCLOAK_ADMIN_PASSWORD}
      KEYCLOAK_ADMIN: ${KEYCLOAK_ADMIN_USER}
      KEYCLOAK_ADMIN_PASSWORD: ${KEYCLOAK_ADMIN_PASSWORD}
      KC_DB: postgres
      KC_DB_URL: jdbc:postgresql://db:5432/keycloak
      KC_DB_USERNAME: ${POSTGRES_USER}
      KC_DB_PASSWORD: ${POSTGRES_PASSWORD}
      KC_HTTP_ENABLED: "true"
      KC_HOSTNAME: https://${AUTH_DOMAIN}
      KC_PROXY_HEADERS: xforwarded
    depends_on:
      db: {condition: service_healthy}
    ports:
      - "127.0.0.1:8081:8080"
    networks: [back]

  api:
    build:
      context: ./backend
    restart: unless-stopped
    env_file: .env.prod
    volumes:
      # Les statiques sont copiés ici par `collectstatic` à chaque release (§ 4.7)
      - /var/lib/pyabcd/static:/app/static
    depends_on:
      db: {condition: service_healthy}
    ports:
      - "127.0.0.1:8000:8000"
    networks: [back]

  frontend:
    build:
      context: .
      dockerfile: frontend/Dockerfile
    restart: unless-stopped
    env_file: .env.prod
    ports:
      - "127.0.0.1:8080:80"
    networks: [back]

volumes:
  pgdata:

networks:
  back:
```

- Les ports sont publiés **sur la boucle locale uniquement** : seul nginx de l'hôte est
  exposé.
- **Pas de volume sur `/tmp`** : ce qui y est écrit est temporaire, et le vider à chaque
  recréation du conteneur est le comportement voulu
  ([10 § 4](10-release-et-donnees-temporaires.md#4-purger-les-données-temporaires)).
- [docker/init-db/01-create-keycloak-db.sql](../../docker/init-db/01-create-keycloak-db.sql)
  crée la base `keycloak` au premier démarrage de PostgreSQL, sur volume vide seulement.
- Keycloak : `start` construit sa configuration au démarrage (`start --optimized`
  suppose une image préconstruite). Aucun realm n'est importé : il se crée au § 4.9.
  Vérifiez les noms des variables d'administrateur sur la version de l'image retenue.

Premier démarrage, **base seule d'abord** :

```bash
cd /home/pyabcd/pyabcd
sudo mkdir -p /var/lib/pyabcd/static
docker compose --env-file .env.prod -f docker-compose.prod.yml up -d db
```

### 4.7 Préparer la base, puis démarrer l'API

Deux éléments que `migrate` **n'installe pas**
([09 § 2.1](09-reference-configuration.md#21-ce-qui-est-requis)) :

```bash
C="docker compose --env-file .env.prod -f docker-compose.prod.yml"

# 1. Extension pg_trgm
$C exec -T db psql -U pyabcd -d pyabcd -v ON_ERROR_STOP=1 \
   -c "CREATE EXTENSION IF NOT EXISTS pg_trgm;"

# 2. Bibliothèque PL/pgSQL du moteur de calcul SQL
$C exec -T db psql -U pyabcd -d pyabcd -v ON_ERROR_STOP=1 \
   < backend/pyabcd/api/v1/Excel/sql_compiler/excel_sql_functions.sql
```

Si le fichier crée ses fonctions dans le schéma `pyabcd` et que ce schéma n'existe pas
encore, démarrez d'abord l'API (étape suivante, qui joue `migrate`), puis rejouez le 2.

```bash
$C build
$C up -d
$C exec api python manage.py collectstatic --noinput --clear
$C ps
```

L'entrypoint du backend ([backend/entrypoint.sh](../../backend/entrypoint.sh)) applique
`migrate` à chaque démarrage. **`migrate` écrit des données, et certaines migrations sont
irréversibles** (rôles, administrateurs, catalogues, méthodes de calcul, et `0031` qui
supprime toutes les cartes) : le détail est en
[09 § 2.3](09-reference-configuration.md#23-ce-que-les-migrations-écrivent). Sur une
base neuve, cela ne détruit rien ; sur une base existante, c'est la raison de
l'instantané qui précède chaque release.

### 4.8 Reverse proxy nginx

`/etc/nginx/sites-available/pyabcd` :

```nginx
# ---- Frontend ---------------------------------------------------------------
server {
    server_name app.exemple.fr;
    listen 80;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}

# ---- API --------------------------------------------------------------------
server {
    server_name api.exemple.fr;
    listen 80;

    # Imports Excel volumineux (le chart Helm est réglé à 25m)
    client_max_body_size 25m;

    # Les calculs par lot durent plusieurs minutes : sans ça, 504 avant la fin
    proxy_read_timeout    600s;
    proxy_send_timeout    600s;
    proxy_connect_timeout 60s;

    # DEBUG=False : Django ne sert plus /static/ (cf. urls.py)
    location /static/ { alias /var/lib/pyabcd/static/; expires 7d; }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}

# ---- Keycloak ---------------------------------------------------------------
server {
    server_name auth.exemple.fr;
    listen 80;

    location / {
        proxy_pass http://127.0.0.1:8081;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

- `X-Forwarded-Proto` est **indispensable** : `settings.py` déclare
  `SECURE_PROXY_SSL_HEADER` et `USE_X_FORWARDED_HOST`. Sans lui, Django croit servir
  en `http://` (URLs absolues, redirections, cookies `Secure`).
- nginx transmet par défaut l'en-tête `X-Albert-Key` (clé Albert personnelle d'un
  utilisateur). **Ne l'ajoutez pas à un `log_format`** : c'est un secret.
- Pas de `location /media/` : rien n'y est jamais écrit.

Activer et sécuriser :

```bash
ln -s /etc/nginx/sites-available/pyabcd /etc/nginx/sites-enabled/
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx

certbot --nginx -d app.exemple.fr -d api.exemple.fr -d auth.exemple.fr \
        --agree-tos -m contact@exemple.fr --redirect
systemctl status certbot.timer     # renouvellement automatique
```

### 4.9 Configurer le realm Keycloak

Sur `https://auth.exemple.fr`, se connecter avec le compte d'administration puis :

<!-- etapes -->

1. Créer le realm **`pyabcd`** (il doit correspondre au segment `/realms/<realm>` de
   `CADRICIEL_CLIENT_ORION_URL`).
2. Créer un client **`app`**, type *public*, flow *Standard* (authorization code) + PKCE.
3. **Valid redirect URIs** :
   - `https://app.exemple.fr/login`
   - `https://app.exemple.fr/logout`
   - `https://api.exemple.fr/swagger/oauth2-redirect.html` *(bouton « Authorize » du Swagger)*
4. **Valid post logout redirect URIs** : `https://app.exemple.fr/logout`
5. **Web origins** : `https://app.exemple.fr` et `https://api.exemple.fr`
6. Créer au moins un utilisateur, **avec une adresse électronique**.

Le backend décode le JWT avec `CustomJWTAuthentication` et lit `email`, `sub` (→
`orion_id`) et `realm_access.roles`. **L'`email` doit être présent dans le jeton** :
vérifiez que le mapper `email` est actif sur le client.

> [!IMPORTANT]
> **Les rôles de realm Keycloak n'autorisent rien.** L'application lit ses rôles
> (`GUEST`, `CONTRIBUTEUR`, `GESTIONNAIRE`, `ANALYSTE`, `ADMIN`) dans sa propre table
> `profil`, alimentée par la migration initiale (§ 4.2) puis par la page
> **Admin → Gestion des rôles**. Créer les mêmes rôles dans le realm est inutile.
> Un utilisateur n'apparaît dans **Gestion des rôles** qu'après sa première connexion.

> [!CAUTION]
> **Mode dégradé sans Keycloak** : `CADRICIEL_AUTH_STRATEGY=guest` rend
> l'authentification *facultative*. Utile pour une maquette, **pas** pour une mise en
> production : sans identité, le cloisonnement par groupe ne s'applique plus.

---

## 5. Vérifier que tout est correctement relié

À jouer dans l'ordre : chaque étape suppose la précédente verte. On note
`C="docker compose --env-file .env.prod -f docker-compose.prod.yml"`.

### 5.1 Conteneurs et démarrage

```bash
$C ps                              # tous Up, db healthy
$C logs --tail=80 api
```

Les journaux de démarrage ne doivent contenir **ni** `JWT_ISSUER_URI non défini`, **ni**
`Erreur lors de la récupération des clés publiques Keycloak`. Le message de succès
(`N clés publiques chargées`) est émis en `INFO` et **n'apparaît pas** avec la
configuration de journalisation livrée : son absence ne prouve rien, c'est le test du
§ 5.3 qui fait foi.

### 5.2 Liaison API → base de données

```bash
$C exec api python manage.py showmigrations pyabcd | tail -5    # toutes [X]
$C exec api python manage.py check --deploy                     # aucun avertissement DEBUG/SECRET_KEY/ALLOWED_HOSTS
$C exec -T db psql -U pyabcd -d pyabcd -c "\dx pg_trgm"         # extension présente
$C exec -T db psql -U pyabcd -d pyabcd -c "\df pyabcd.excel_*"  # bibliothèque présente
```

Si `\df pyabcd.excel_*` ne rend rien, les calculs fonctionneront… sur l'ancien moteur
Python, sans le dire : rejouez le § 4.7.

### 5.3 Liaison API → Keycloak

```bash
# Discovery joignable depuis le conteneur API (pas seulement depuis votre poste)
$C exec api python -c "import os,requests;print(requests.get(os.environ['JWT_ISSUER_URI'],timeout=5).status_code)"
# attendu : 200
```

Un `404` signale généralement la différence de chemin entre Keycloak récent
(`/realms/…`) et ancien (`/auth/realms/…`) : `settings.py` bascule de l'un à l'autre,
mais autant poser la bonne valeur.

Obtenir un jeton et appeler un endpoint protégé (le flow *password* doit être activé
temporairement sur le client — *Direct access grants* — puis désactivé) :

```bash
TOKEN=$(curl -s -X POST \
  "https://auth.exemple.fr/realms/pyabcd/protocol/openid-connect/token" \
  -d "client_id=app" -d "grant_type=password" \
  -d "username=<user>" -d "password=<pwd>" | python3 -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

curl -s -H "Authorization: Bearer $TOKEN" https://api.exemple.fr/api/user
```

Un `401` avec un jeton valide = clés publiques non chargées ou `kid` inconnu (redémarrez
l'API une fois Keycloak joignable : les clés sont lues au démarrage de chaque worker) ;
un `200` = la chaîne JWT est complète, base comprise.

### 5.4 Liaison API → services publics

```bash
$C exec -w /app api python pyabcd/thermal_balance/check_outbound.py
```

Chaque service doit répondre ; un hôte en échec est à ouvrir dans le filtrage sortant
([09 § 7](09-reference-configuration.md#7-flux-réseau-sortants)).

### 5.5 Exposition HTTP et TLS

```bash
curl -sI https://api.exemple.fr/api-open/alive          # 200 (le processus répond, rien de plus)
curl -s  https://api.exemple.fr/swagger.json | head -c 200
curl -sI https://api.exemple.fr/static/drf_spectacular_sidecar/swagger-ui-dist/swagger-ui.css   # 200
curl -sI https://app.exemple.fr/                        # 200, content-type text/html
curl -sI https://auth.exemple.fr/realms/pyabcd/.well-known/openid-configuration  # 200
```

### 5.6 Liaison frontend → API (le point le plus souvent cassé)

```bash
curl -s https://app.exemple.fr/assets/config/environment.json
```

La réponse doit contenir des valeurs **non vides** pour `orionUrl`, `clientId`,
`redirectUri` et `serverApiUrl`. Un `{"runtime": true}` seul, ou un 404, reproduit
le bug de « navigation morte » documenté dans
[frontend/README.md](../../frontend/README.md) : la home s'affiche, les clics ne font rien,
et une URL profonde retombe à la racine.

Puis, dans le navigateur, sur `https://app.exemple.fr` :

1. la redirection vers Keycloak part bien ;
2. après connexion, le retour se fait sur `/login` sans boucle ;
3. dans l'onglet *Réseau*, les appels partent vers `https://api.exemple.fr/api/v1/...` —
   **pas** vers `https://app.exemple.fr/api/...` (symptôme d'un `serverApiUrl` vide) ;
4. aucune erreur CORS en console.

### 5.7 Chaîne des tâches asynchrones

`/monitor/queues` est un bouchon qui répond toujours `ok` : il ne teste rien. Le vrai
test est fonctionnel. Connecté en ADMIN, lancez un calcul sur un groupe, puis ouvrez
**Admin → Dev → Tâches asynchrones** : la tâche doit passer de `PENDING` à `STARTED` puis
`SUCCESS`. En parallèle :

```bash
$C logs api | grep -iE "disallowedhost|async"
```

Un `DisallowedHost` signifie que `ASYNC_LOOPBACK_URL` vise un hôte absent de
`ALLOWED_HOSTS` : laissez la valeur par défaut sauf raison précise.

### 5.8 Checklist de liaison

| Lien | Test | Signe de succès |
|---|---|---|
| API → PostgreSQL | `showmigrations` | toutes `[X]` |
| Base → moteur SQL | `\df pyabcd.excel_*`, `\dx pg_trgm` | fonctions et extension présentes |
| API → Keycloak | `/api/user` avec jeton | `200` |
| API → services publics | `check_outbound.py` | aucun échec |
| API → elle-même (boucle locale) | une tâche asynchrone | `SUCCESS`, pas de `DisallowedHost` |
| nginx → API | `/api-open/alive` | `200` |
| nginx → statiques | asset du Swagger | `200`, pas `404` |
| nginx → frontend | `GET /` | `200 text/html` |
| Frontend → config runtime | `assets/config/environment.json` | clés non vides |
| Frontend → API | onglet réseau du navigateur | appels vers `api.` |
| Frontend → Keycloak | connexion complète | retour sans boucle |
| Swagger → Keycloak | bouton *Authorize* | jeton obtenu |
| Droits | **Admin → Gestion des rôles** visible pour le premier administrateur | page accessible |
| TLS | `certbot certificates` | 3 domaines, expiration > 30 j |

---

## 6. Exploitation

### 6.1 Démarrage automatique

Docker redémarre les conteneurs (`restart: unless-stopped`), mais la pile elle-même
gagne à être pilotée par systemd — `/etc/systemd/system/pyabcd.service` :

```ini
[Unit]
Description=pyabcd (docker compose)
Requires=docker.service
After=docker.service network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=/home/pyabcd/pyabcd
ExecStart=/usr/bin/docker compose --env-file .env.prod -f docker-compose.prod.yml up -d
ExecStop=/usr/bin/docker compose --env-file .env.prod -f docker-compose.prod.yml down
User=pyabcd

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload && systemctl enable --now pyabcd
```

### 6.2 Sauvegardes

La donnée critique tient dans **PostgreSQL** : base applicative et base `keycloak`
(realm, clients, comptes). Il n'y a pas de fichiers applicatifs à sauvegarder.

`/usr/local/bin/pyabcd-backup.sh` :

```bash
#!/bin/bash
set -euo pipefail
APP_DIR=/home/pyabcd/pyabcd
BACKUP_DIR=/var/backups/pyabcd
STAMP=$(date +%F-%H%M)
# cron ne connaît pas les variables de .env.prod : on lit la seule utile.
PGUSER=$(grep -E '^POSTGRES_USER=' "$APP_DIR/.env.prod" | cut -d= -f2-)
COMPOSE="docker compose --env-file $APP_DIR/.env.prod -f $APP_DIR/docker-compose.prod.yml"
mkdir -p "$BACKUP_DIR"

# Base applicative + base keycloak
$COMPOSE exec -T db pg_dumpall -U "$PGUSER" | gzip > "$BACKUP_DIR/pg-$STAMP.sql.gz"

# Rétention 30 jours
find "$BACKUP_DIR" -type f -name 'pg-*.sql.gz' -mtime +30 -delete
```

```bash
chmod 700 /usr/local/bin/pyabcd-backup.sh
# crontab -e  (root)
# 15 2 * * * /usr/local/bin/pyabcd-backup.sh >> /var/log/pyabcd-backup.log 2>&1
```

**Externalisez** ces archives (rsync vers un autre site, S3, bandes) : une sauvegarde sur
le même disque que la production ne protège de rien. Et **testez la restauration** au
moins une fois, sur un serveur de test avec un volume `pgdata` vide :

```bash
gunzip -c pg-2026-11-26-0215.sql.gz | $C exec -T db psql -U pyabcd -d postgres
```

### 6.3 Mise à jour applicative

La procédure complète — instantané, lecture des nouvelles migrations, bibliothèque SQL,
statiques, purge, contrôles — est au
[document 10](10-release-et-donnees-temporaires.md). En résumé :

```bash
cd /home/pyabcd/pyabcd
/usr/local/bin/pyabcd-backup.sh                 # instantané d'abord
git fetch --all && git checkout <tag>
$C build
$C up -d                                        # migrate joué par l'entrypoint
$C exec api python manage.py collectstatic --noinput --clear
$C logs --tail=100 api
```

**Ne redéployez pas pendant un calcul** : les tâches in-process ne survivent pas au
redémarrage du conteneur.

### 6.4 Supervision minimale

- Sonde HTTP externe sur `https://api.exemple.fr/api-open/alive` et `https://app.exemple.fr/`.
  `alive` ne teste ni la base ni Keycloak : ajoutez une sonde authentifiée sur
  `/api/user` si votre outil le permet.
- Alerte disque (`df`) : la base, les journaux Docker et le `/tmp` du conteneur API
  (cache d'orthophotos sans éviction) sont les postes qui grossissent.
- `docker compose ps` dans un contrôle périodique (état `unhealthy` de `db`).
- RAM pendant les campagnes de calcul et les calculs thermiques (§ 1.2).
- Journaux de l'API : un `Erreur d'exécution SQL pour kind_id=` signale un repli sur le
  moteur Python (bibliothèque SQL absente ou périmée).

---

## 7. Points de vigilance récapitulés

| Sujet | Ce qu'il faut retenir |
|---|---|
| Premier administrateur | Liste `ADMINS` de `0001_initial.py` à remplacer **avant** le premier démarrage (§ 4.2) |
| Base | `pg_trgm` et `excel_sql_functions.sql` à installer à la main, et la bibliothèque à recharger quand elle change (§ 4.7). PostGIS inutile |
| Migrations | Jouées à chaque démarrage, certaines irréversibles : instantané avant chaque release |
| Frontend | Aucun Dockerfile dans le dépôt — à écrire (§ 4.5), avec l'entrypoint de configuration |
| Statiques | Non servis par Django en `DEBUG=False` ; `collectstatic --clear` à chaque release |
| Médias | Aucun : pas de volume à prévoir ni à sauvegarder |
| gunicorn | Conserver `--worker-class gthread --workers 2 --threads 4 --timeout 600` |
| Réplication API | Une seule instance (§ 1.1) |
| Timeouts proxy | 600 s côté nginx, sinon 504 sur les calculs longs |
| Taille d'envoi | `client_max_body_size 25m` minimum |
| `X-Forwarded-Proto` | Obligatoire |
| `X-Albert-Key` | Transmis, jamais journalisé |
| Flux sortants | Liste en [09 § 7](09-reference-configuration.md#7-flux-réseau-sortants) |
| Secrets | `SECRET_KEY` unique, `.env.prod` en `600`, jamais commité, aucun `backend/.env.local` |
| `DEBUG` | `False`, toujours : la valeur par défaut est `True` |
| Sauvegardes | `pg_dumpall` quotidien, externalisé et testé |

---

*Révisé le 2026-11-26 par lecture du code de la branche `main` : `backend/Dockerfile`,
`backend/entrypoint.sh`, `backend/pyabcd/settings.py`, `backend/pyabcd/urls.py`,
`backend/pyabcd/migrations/`, `docker/`, `nginx.conf`, `frontend/`. Première rédaction le
2026-09-09. Les extraits de configuration sont des modèles à adapter à votre nommage de
domaines ; ils n'ont pas été exécutés sur un serveur cible.*
