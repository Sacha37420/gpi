# Référence de configuration du serveur

<!-- badge: Tous les scénarios · référence -->

> [!NOTE]
> Cible : administrateur système ou intégrateur qui installe, met à jour ou dépanne
> l'API. Ce document est la **référence unique** des prérequis, des variables
> d'environnement et des flux réseau. Les documents de déploiement
> ([01](01-deploiement-cadriciel-cerema.md), [02](02-infrastructure-serveur-debian.md),
> [03](03-deploiement-cloud.md)) y renvoient au lieu d'en recopier une partie.
>
> La procédure de mise en production et le nettoyage des données temporaires sont
> au [document 10](10-release-et-donnees-temporaires.md).

---

## 1. Pile technique réelle

| Composant | Version | Source |
|---|---|---|
| Python | 3.12 (image `python:3.12-slim`, tag non figé) | [backend/Dockerfile](../../backend/Dockerfile) |
| Django | 6.0.x | [backend/requirements.txt](../../backend/requirements.txt) |
| Django REST Framework | 3.17.x | idem |
| drf-spectacular | 0.29.x (Swagger, `/swagger.json`) | idem |
| gunicorn | 26.x, `gthread`, 2 workers × 4 threads, `--timeout 600` | `Dockerfile`, ligne `CMD` |
| Pilote PostgreSQL | psycopg2-binary 2.9.x | `requirements.txt` |
| GDAL | bibliothèque système de l'image, binding Python aligné par `gdal-config --version` | `Dockerfile` |
| PostgreSQL | 15 ou plus | voir § 2 |
| Angular | 21.2 (TypeScript 5.9) | [frontend/package.json](../../frontend/package.json), `package-lock.json` |
| Node.js (build du frontend) | **22.12 ou plus** : `scripts/processor.ts` est lancé par `node --experimental-strip-types` | `frontend/package.json`, script `generate` |

Dépendances système de l'image API : `libgdal-dev`, `gcc`, `g++`. Le module Bilan
thermique ajoute des dépendances lourdes installées par roues binaires (`scipy`,
`trimesh`, `rtree`, `mapbox_earcut`, `embreex`, `laspy[lazrs]`) : un build complet
dure nettement plus que les « ~4 min » d'avant septembre 2026. `embreex` n'a pas de
roue pour toutes les plateformes ; le commentaire de `requirements.txt` dit quoi faire
s'il manque.

---

## 2. Prérequis de la base de données

### 2.1 Ce qui est requis

| Élément | Pourquoi | Comment |
|---|---|---|
| PostgreSQL 15+ | Toutes les données métier, schéma `pyabcd` | Base dédiée, utilisateur propriétaire |
| Extension **`pg_trgm`** | Repli flou de la fonction `RECHERCHEV`/`VLOOKUP` dans le moteur de calcul SQL | `CREATE EXTENSION IF NOT EXISTS pg_trgm;` (droit `CREATE` sur la base requis) |
| Bibliothèque **`pyabcd.excel_*`** | Fonctions PL/pgSQL du moteur de calcul SQL, moteur par défaut de tous les kinds | `psql -f backend/pyabcd/api/v1/Excel/sql_compiler/excel_sql_functions.sql` |

> [!WARNING]
> **La bibliothèque `excel_sql_functions.sql` n'est installée par aucune migration.** Elle
> se charge à la main, à l'installation **et à chaque release qui modifie ce fichier**.
> Si elle manque ou si elle est périmée, aucun calcul n'échoue visiblement : chaque kind
> lève une erreur SQL puis **retombe en silence sur l'ancien moteur Python**
> (`sql_compiler/engine_switch.py`), plus lent. Le seul signe est un message
> `Erreur d'exécution SQL pour kind_id=…` dans les journaux de l'API.

### 2.2 Ce qui n'est pas requis

**PostGIS n'est pas nécessaire.** Le moteur Django est `django.db.backends.postgresql`
et aucun modèle ne porte de champ géométrique : les cartes sont stockées en GeoJSON
dans des tables ordinaires. `django.contrib.gis`, présent dans `INSTALLED_APPS`,
n'exige que la bibliothèque GDAL **dans l'image API**, pas l'extension en base. Une
image `postgis/postgis` reste utilisable, elle n'apporte simplement rien.

L'extension `unaccent` est mentionnée dans le code mais n'a aucun appelant : elle
n'est pas requise aujourd'hui.

### 2.3 Ce que les migrations écrivent

`backend/entrypoint.sh` lance `python manage.py migrate --noinput` **à chaque démarrage
du conteneur**. Les migrations ne se contentent pas de créer des tables :

| Migration | Effet sur les données | Réversible ? |
|---|---|---|
| `0001_initial` | Crée le schéma, les cinq rôles (par nom) et le ou les comptes listés dans `ADMINS` avec le rôle `ADMIN` | — |
| `0002_thermal_wall_catalogue`, `0014_…` | Amorcent des catalogues du Bilan thermique | oui |
| `0015_thermal_protections_saisies` | Convertit les protections solaires puis **supprime** la table `tb_solar_protection` | **non** |
| `0016` à `0028` (`kind_idf_*`) | Amorcent 13 méthodes de calcul « IDF ». Idempotentes **par nom** : si un kind de même nom existe, ses lignes filles sont **remplacées** par celles de la source, retouches faites dans l'interface comprises | non |
| `0029` / `0030` | Créent puis retirent la table des clés Albert personnelles | — |
| `0031_cartes_geojson_par_lots` | **Supprime toutes les tables de cartes `map_*` et vide le registre `pyabcd.map`.** Les cartes sont à réimporter depuis leurs fichiers sources | **non** |

La chaîne saute de `0002` à `0011` : les anciennes `0002` à `0010` ont été fusionnées
dans `0001`. Une base restée **au milieu** de l'ancienne chaîne (0001 appliquée, 0005
non) n'est plus rattrapable par `migrate`.

> [!CAUTION]
> Conséquence pratique : **un instantané de la base précède toute release** qui apporte
> de nouvelles migrations. Voir le [document 10](10-release-et-donnees-temporaires.md#2-avant-la-release).

### 2.4 Le premier administrateur

Les droits ne viennent pas des rôles Keycloak mais de la table Django `profil`
(jointure `users` / `roles`, dans le schéma par défaut de la connexion — `public`
sauf si `CADRICIEL_PG_DB_SCHEMA` en impose un autre — et non dans le schéma
`pyabcd` des données métier). `0001_initial.py` attribue `ADMIN` aux adresses de la
liste `ADMINS`, qui **ne contient aujourd'hui qu'un seul compte nominatif, propre à
l'équipe de développement**. Sur une installation tierce, personne d'autre n'est
administrateur au premier démarrage.

Deux manières de désigner le premier administrateur :

1. **Avant le tout premier `migrate`** : remplacer le contenu de `ADMINS` dans
   `backend/pyabcd/migrations/0001_initial.py` par l'adresse voulue (celle que portera
   le claim `email` du jeton).
2. **Après coup** : la personne se connecte une première fois (ce qui crée sa ligne
   dans `users`), puis on insère la ligne `profil` à la main :

   ```sql
   INSERT INTO profil (utilisateur_id, role_id)
   SELECT u.id, r.id FROM users u, roles r
   WHERE u.email = 'admin@exemple.fr' AND r.name = 'ADMIN'
   ON CONFLICT DO NOTHING;
   ```

   Colonnes et contrainte d'unicité : modèle `Profil` de
   `backend/pyabcd/models/__init__.py`.

Les rôles suivants s'attribuent ensuite depuis **Admin → Gestion des rôles**.

---

## 3. Où l'API lit sa configuration

### 3.1 Ordre de chargement

`settings.py` charge, s'ils existent, trois fichiers **avec `override=True`** :

1. `.cadriciel/.store/.env` (à la racine du dépôt) ;
2. `.cadriciel/.store/.env.system` ;
3. `backend/.env.local`.

> [!WARNING]
> **Ces fichiers l'emportent sur les variables d'environnement du processus.** Un
> `backend/.env.local` resté sur un poste lors d'un `docker build` local serait copié
> dans l'image (le Dockerfile fait `COPY . .`) et y écraserait la configuration du
> déploiement. C'est l'une des raisons du `backend/.dockerignore` décrit au
> [document 10](10-release-et-donnees-temporaires.md#52-limage-de-lapi).

Ensuite seulement, pour la base : **variables `DB_*` explicites > URI
`CADRICIEL_PG_DB` décomposée > valeurs par défaut**.

### 3.2 Valeurs par défaut à ne jamais laisser en production

> [!CAUTION]
> L'API **démarre sans erreur** avec chacune de ces valeurs. Rien ne les refuse :
> c'est à l'installation de les poser.

| Variable absente | Valeur obtenue | Risque |
|---|---|---|
| `SECRET_KEY` | `django-insecure-dev-only-change-in-production` | Clé connue de tous |
| `DEBUG` | **`True`** | Pages d'erreur détaillées, statiques servis par Django |
| `ALLOWED_HOSTS` (et pas d'URL Cadriciel) | `['*']` | Aucun contrôle d'en-tête `Host` |
| `CORS_ALLOWED_ORIGINS` (et pas d'URL Cadriciel) | toutes origines admises (sans cookies) | API appelable depuis n'importe quelle page |
| `ALBERT_LOG_PROMPTS` | `False` | — (à laisser ainsi : les prompts contiennent des adresses et des noms) |

`python manage.py check --deploy` signale les trois premiers.

---

## 4. Variables d'environnement du backend

Sauf mention, la variable est lue dans
[backend/pyabcd/settings.py](../../backend/pyabcd/settings.py). Les booléens
acceptent `true`, `1` ou `yes`, quelle que soit la casse ; toute autre valeur vaut
faux. **Seuls les noms figurent ici** : les valeurs secrètes ne se versionnent pas.

### 4.1 Socle

| Variable | Défaut | Rôle |
|---|---|---|
| `SECRET_KEY` | valeur de développement | **Obligatoire.** Unique par environnement |
| `DEBUG` | `True` | **`False` en déployé** |
| `ALLOWED_HOSTS` | hôtes Cadriciel, sinon `*` | Liste séparée par virgules. `127.0.0.1` et `localhost` sont toujours ajoutés (boucle locale, § 4.4) |
| `CORS_ALLOWED_ORIGINS` | URLs Cadriciel, sinon toutes | Liste séparée par virgules |
| `CADRICIEL_API_URL`, `CADRICIEL_APP_URL` | vide | Alimentent `ALLOWED_HOSTS` et le CORS quand ces deux-là sont absents |
| `CADRICIEL_CLIENT_REDIRECT_URI` | vide | L'origine du frontend en est dérivée et ajoutée au CORS |
| `API_URI` | vide | Nom d'hôte nu de l'API ; le Swagger annonce `https://<API_URI>` |
| `MEDIA_URL`, `MEDIA_ROOT` | `/media/`, `backend/media` | Lus mais **inutilisés** : aucun code n'écrit dans `MEDIA_ROOT` (§ 6) |
| `DJANGO_SETTINGS_MODULE` | `pyabcd.settings` | Posé par le Dockerfile |

### 4.2 Base de données

| Variable | Défaut | Rôle |
|---|---|---|
| `CADRICIEL_PG_DB` | vide | URI PostgreSQL complète, décomposée en hôte, port, base, utilisateur, mot de passe |
| `DB_HOST`, `DB_PGPORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | valeurs de l'URI, sinon `localhost`, `5432`, `pyabcd`, `postgres`, vide | Surchargent l'URI |
| `DB_ENGINE` | `django.db.backends.postgresql` | Ne pas changer |
| `CADRICIEL_PG_DB_SCHEMA` | vide | `search_path` imposé, si l'hébergeur fournit un schéma dédié |

### 4.3 Authentification

| Variable | Défaut | Rôle |
|---|---|---|
| `JWT_ISSUER_URI` | dérivée de `CADRICIEL_CLIENT_ORION_URL` | URL de discovery OIDC (`…/.well-known/openid-configuration`). Interrogée **au démarrage de chaque worker**, délai 5 s ; bascule seule entre `/realms/` et `/auth/realms/` |
| `CADRICIEL_CLIENT_ORION_URL` | vide | URL du realm, dont `JWT_ISSUER_URI` est dérivée |
| `KEYCLOAK_CLIENT_ID` | vide | `clientId` proposé par le bouton *Authorize* du Swagger |
| `CADRICIEL_AUTH_STRATEGY` | `keycloak` | `guest` rend l'authentification facultative : maquette seulement |

Le jeton doit être signé RS256, avec `x5c` dans le JWKS, et porter `email`, `sub` et
`realm_access.roles`. **`email` est indispensable** : les droits et l'appartenance aux
groupes en dépendent.

### 4.4 Tâches asynchrones

| Variable | Défaut | Rôle |
|---|---|---|
| `DISPATCH_ENABLED` | `True` | Coupe `/v1/async/...` sans redéploiement |
| `DJANGO_PORT` | `8000` | Port de la boucle locale (`api/v1/tasks/async_*_task.py`) |
| `ASYNC_LOOPBACK_URL` | `http://127.0.0.1:$DJANGO_PORT` | URL par laquelle un thread de tâche rappelle l'API. **À modifier si gunicorn n'écoute plus sur 8000** (plateforme imposant `$PORT`) |

La boucle locale relaie le jeton de l'utilisateur et sa clé Albert personnelle.

### 4.5 Moteur de calcul SQL

| Variable | Défaut | Rôle |
|---|---|---|
| `SQL_ENGINE_KINDS` | **absente** : moteur SQL pour tous les kinds | **Vide** (`SQL_ENGINE_KINDS=`) : moteur Python pour tous. Liste (`8,3`) : SQL pour ces kinds seulement. *Absente* et *vide* ne sont pas équivalentes : une plateforme qui pose des variables vides change de moteur sans le dire |
| `SQL_ENGINE_TIMEOUT_MS` | `60000` | `statement_timeout` d'un calcul filtré |
| `SQL_ENGINE_TIMEOUT_MS_PARC` | même valeur | Idem pour un parc entier |
| `SQL_ENGINE_DUAL_CHECK` | `false` | Recalcule en Python pour comparer (diagnostic) |
| `SQL_ENGINE_DUAL_CHECK_MAX_BATS` | `5` | Bâtiments comparés par calcul en double contrôle |
| `SQL_ENGINE_CACHE_CARACTERES` | `24000000` | Taille du cache de SQL compilé, par processus |

Lues dans `api/v1/Excel/sql_compiler/` (`engine_switch.py`, `dual_check.py`,
`compiled_cache.py`).

### 4.6 Export Excel

| Variable | Défaut | Rôle |
|---|---|---|
| `EXCEL_VBA_OBF_KEY` | clé intégrée au code | Clé d'obfuscation des classeurs exportés. **Doit rester identique à celle écrite dans la macro** `vba/mod_Recompute.bas`, sinon le recalcul dans Excel échoue |

### 4.7 Albert (DINUM)

Tout le bloc est inactif tant que `ALBERT_ENABLED` est faux.

| Variable | Défaut | Rôle |
|---|---|---|
| `ALBERT_ENABLED` | `False` | Active la couche Albert |
| `ALBERT_BASE_URL` | `https://albert.api.etalab.gouv.fr` | |
| `ALBERT_API_KEY` | vide | **Secret.** Clé de la plateforme |
| `ALBERT_ALLOW_USER_KEY` | `True` | Accepte la clé personnelle qu'un utilisateur garde dans son navigateur (en-tête `X-Albert-Key`). `False` pour centraliser la facturation |
| `ALBERT_TIMEOUT` | `120` | Délai de lecture, en secondes |
| `ALBERT_MAX_RETRIES` | `1` | Reprises sur 429 et 503 uniquement |
| `ALBERT_CATALOG_TTL` | `600` | Mémorisation du catalogue des modèles, en secondes |
| `ALBERT_MODEL_TEXT`, `_VISION`, `_OCR`, `_EMBEDDINGS`, `_RERANK`, `_AUDIO` | vide | Modèles épinglés. Vide = découverte du catalogue. Épingler après relevé sur `/api/v1/albertstatus` pour figer les résultats d'un déploiement à l'autre |
| `ALBERT_LOG_PROMPTS` | `False` | **Toujours faux en production** |
| `ALBERT_MAX_RECORDS` | `25` | Enregistrements extraits au plus d'un même document |
| `ALBERT_MODELS_BENCH` | vide | Modèles comparés à l'import documentaire |
| `ALBERT_EXTRACTION_PARALLEL` | `4` | Extractions simultanées ; à baisser si Albert répond 429 |
| `ALBERT_DOC_COLLECTION` | `pyabcd-documentation` | Réservée : aucun code ne l'emploie aujourd'hui |

**Clé personnelle.** Le middleware `pyabcd/cle_albert.py` retire l'en-tête
`X-Albert-Key` de la requête dès l'entrée, en contrôle la forme, et ne garde la clé
que le temps de la requête ; elle n'est jamais stockée. Pour l'exploitation : le
reverse proxy doit **transmettre** cet en-tête et **ne pas le journaliser**.

### 4.8 Agents latéraux

| Variable | Défaut | Rôle |
|---|---|---|
| `AGENT_MAX_ETAPES` | `8` | Étapes (appels au modèle) par tour |
| `AGENT_MAX_APPELS` | `4` | Appels d'outils par étape |
| `AGENT_MAX_RESULTAT` | `8000` | Taille maximale d'un résultat d'outil, en caractères |
| `AGENT_DELAI_MAX_S` | `240` | Durée maximale d'un tour, en secondes |
| `AGENT_WEB_ENABLED` | `True` | Accès web des outils d'agents (tout hôte public, garde anti-SSRF) |
| `AGENT_SEARXNG_URL` | vide | Instance SearXNG facultative pour la recherche web |

### 4.9 Enrichissement par les référentiels publics

| Variable | Défaut | Rôle |
|---|---|---|
| `ENRICHMENT_TENTATIVES` | `3` | Tentatives par appel, sur erreurs transitoires seulement |
| `ENRICHMENT_REFUS_CONSECUTIFS_MAX` | `20` | Refus consécutifs avant de déclarer un hôte injoignable |
| `ENRICHMENT_SONDAGE_S` | `60` | Délai avant de sonder de nouveau un hôte coupé |
| `ENRICHMENT_URL_ADRESSE` | vide (Géoplateforme) | Géocodeur de remplacement, par exemple `https://api-adresse.data.gouv.fr/search/` |

Les cadences par hôte (`ENRICHMENT_CADENCES`) sont une constante de `settings.py`, pas
une variable d'environnement.

### 4.10 Bilan thermique

| Variable | Défaut | Rôle |
|---|---|---|
| `THERMAL_LIDAR_ENABLED` | `False` | Environnement reconstruit depuis le LiDAR HD. Désactivé pour raison de mémoire : le module emploie alors BD TOPO et OpenStreetMap, et le dit |
| `THERMAL_BALANCE_USER_AGENT` | `pyabcd-bilan-thermique/1.0` | En-tête `User-Agent` des appels du module et des Performances réelles (`thermal_balance/geodata.py`) |

---

## 5. Variables du frontend

Le frontend lit des clés camelCase dans deux fichiers JSON fusionnés par
[frontend/src/main.ts](../../frontend/src/main.ts) : `assets/config.json` (produit au
build par `scripts/processor.ts`) puis `assets/config/environment.json` (écrit au
démarrage du conteneur), le second primant. Une variable `CADRICIEL_CLIENT_XXX_YYY`
devient la clé `xxxYyy`.

| Variable | Clé | Rôle |
|---|---|---|
| `CADRICIEL_CLIENT_ORION_URL` | `orionUrl` | `issuer` OIDC |
| `CADRICIEL_CLIENT_CLIENT_ID` | `clientId` | Client Keycloak |
| `CADRICIEL_CLIENT_REDIRECT_URI` | `redirectUri` | Retour après connexion (`…/login`) |
| `CADRICIEL_CLIENT_DECONNEXION_URI` | `deconnexionUri` | Retour après déconnexion (`…/logout`) |
| `CADRICIEL_CLIENT_SERVER_API_URL` | `serverApiUrl` | Base des appels. Sans `/api` final : `main.ts` l'ajoute |
| `CADRICIEL_CLIENT_HOME_PATH` | `homePath` | Facultatif, défaut `/` |
| `CADRICIEL_CLIENT_REDIRECT_PAGE` | `redirectPage` | Facultatif, défaut `/app` |
| `CADRICIEL_CLIENT_RUNTIME_CONFIG_URL` | `runtimeConfigUrl` | **Lue au build seulement.** `main.ts` l'exclut de la fusion : la poser au démarrage du conteneur n'a aucun effet |

`processor.ts` lit les **fichiers** `.env` de `frontend/` et de la racine, pas
l'environnement du processus : dans un build sans `.env`, `assets/config.json` vaut
`{"runtime": true}` et toute la configuration doit venir de
`assets/config/environment.json`.

---

## 6. Disque et fichiers temporaires

Aucun code n'écrit dans `MEDIA_ROOT` : le volume média que décrivaient les versions
précédentes de ces documents ne reçoit rien. Les écritures réelles vont dans le
répertoire temporaire du conteneur (`/tmp`) :

| Chemin | Contenu | Durée de vie |
|---|---|---|
| `/tmp/pyabcd_albert_chunks/` | Fragments d'un envoi de document découpé | 1 h, purgés à l'ouverture d'un envoi suivant |
| `/tmp/pyabcd_albert_imports/` | Rapports d'import documentaire | 24 h, purgés au dépôt suivant |
| `/tmp/pyabcd-bilan-thermique-ortho/` | Cache des orthophotos (JPEG jusqu'à 2048 × 2048) | **Aucune éviction** |

`/tmp` doit donc être inscriptible et assez grand. Il est partagé par les deux workers
gunicorn d'un conteneur, **pas entre deux répliques** : c'est l'une des raisons de
s'en tenir à une seule instance d'API. Il est vidé à chaque recréation du conteneur.

Les données temporaires gardées **en base** (tâches, fichiers en transit, brouillons
d'import) et leur purge sont détaillées au
[document 10](10-release-et-donnees-temporaires.md#4-purger-les-données-temporaires).

---

## 7. Flux réseau sortants

À ouvrir dans le pare-feu ou le proxy sortant de l'API. Aucun de ces services ne
demande de clé, sauf Albert.

| Service | Hôte | Employé par | Condition |
|---|---|---|---|
| Fournisseur d'identité | hôte de `JWT_ISSUER_URI` et de son `jwks_uri` | Authentification | **Toujours** (au démarrage de chaque worker) |
| Albert (DINUM) | `albert.api.etalab.gouv.fr` (`ALBERT_BASE_URL`) | IA, OCR, agents | `ALBERT_ENABLED=True` |
| Géoplateforme IGN | `data.geopf.fr` | Géocodage, WFS BD TOPO, index LiDAR, orthophoto, altimétrie | Enrichissement, Bilan thermique |
| API Adresse (ancien hôte) | `api-adresse.data.gouv.fr` | Anciens points d'entrée encore routés | Facultatif |
| RNB | `rnb-api.beta.gouv.fr` | Enrichissement | |
| BDNB | `api.bdnb.io` | Enrichissement, agents | |
| ADEME (DPE tertiaire) | `data.ademe.fr` | Enrichissement | |
| Open-Meteo | `api.open-meteo.com`, `archive-api.open-meteo.com` | Altitude, météo du Bilan thermique ; DJU/DJF des Performances réelles | |
| PVGIS (JRC) | `re.jrc.ec.europa.eu` | Bilan thermique | |
| OpenStreetMap Overpass | `overpass-api.de` | Repli du Bilan thermique | |
| Dalles LiDAR HD | hôte lu dans l'index IGN, **non connu à l'avance** | Bilan thermique | `THERMAL_LIDAR_ENABLED=True` |
| Annuaire des entreprises, data.gouv | `recherche-entreprises.api.gouv.fr`, `www.data.gouv.fr` | Agents | |
| SearXNG | `AGENT_SEARXNG_URL` | Agents | Si renseignée |
| Web ouvert | tout hôte public | Outils web des agents | `AGENT_WEB_ENABLED=True` (défaut) |
| Flux WFS de la page carte | hôte saisi par un administrateur (Géorisques, par exemple) | Page carte | Toujours actif : pas de variable pour le couper |

Pour vérifier ces flux **depuis le conteneur**, sans rien écrire en base :

```bash
cd /app && python pyabcd/thermal_balance/check_outbound.py          # point par défaut
cd /app && python pyabcd/thermal_balance/check_outbound.py 48.85 2.35
```

La sonde interroge huit services à une requête par seconde, puis lit une partie d'une
dalle LiDAR, et affiche statut, durée et taille de chaque réponse.

---

## 8. Points d'entrée de contrôle

| Route | Ce qu'elle prouve | Ce qu'elle ne prouve pas |
|---|---|---|
| `/api-open/alive` | Le processus répond | Ni la base, ni Keycloak : la vue renvoie toujours `ok` |
| `/monitor/queues` | Rien : bouchon qui renvoie toujours `{"status":"ok","queues":[]}` | L'état des tâches |
| `/api-open/last-api-build-time` | La valeur d'une constante de `cadriciel/api/build_info.py`, **mise à jour à la main** | La date réelle du build |
| `/swagger.json` | Django a démarré et chargé toutes les routes | — |
| `/api/user` (avec jeton) | Chaîne JWT complète, base comprise | — |

Le message `N clés publiques chargées depuis Keycloak.` est émis au niveau `INFO` par
le logger `pyabcd.settings`, que la configuration `LOGGING` n'affiche pas : son absence
des journaux ne signifie rien. Les **échecs** (`Erreur lors de la récupération des
clés publiques Keycloak`), émis en `ERROR`, sont visibles.

---

*Établi le 2026-11-26 par lecture du code de la branche `main` (`settings.py`,
`Dockerfile`, `entrypoint.sh`, `requirements.txt`, `migrations/`, `sql_compiler/`,
`thermal_balance/`, `enrichment/`, `albert/`, `agents/`, `frontend/src/main.ts`,
`frontend/scripts/processor.ts`). Les hôtes de § 7 sont ceux écrits dans le code ; un
fournisseur peut en ajouter par redirection.*
