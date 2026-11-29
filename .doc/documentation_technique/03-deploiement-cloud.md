# Déploiement sur les solutions cloud usuelles

<!-- option: cloud | C · Cloud public | Kubernetes managé, conteneurs managés ou PaaS : critères de choix et pièges par modèle. | Pour : architecte ou DevOps · Effort ★★☆ -->

<!-- badge: Scénario C · Cloud public -->

> [!NOTE]
> Cible : architecte ou DevOps devant héberger pyabcd sur une offre cloud (Kubernetes
> managé, conteneurs managés, PaaS), pour une collectivité ou un opérateur public.
>
> Ce document reprend l'architecture décrite dans
> [02-infrastructure-serveur-debian.md](02-infrastructure-serveur-debian.md) et la
> décline sur les modèles d'hébergement courants. Les contraintes applicatives
> (§ 1) sont **communes à toutes les options** : lisez-les avant de choisir.
> Pour la plateforme CEREMA, voir [01-deploiement-cadriciel-cerema.md](01-deploiement-cadriciel-cerema.md).
> Variables, flux sortants et prérequis de la base :
> [09-reference-configuration.md](09-reference-configuration.md). Procédure de release :
> [10-release-et-donnees-temporaires.md](10-release-et-donnees-temporaires.md).

---

## 1. Contraintes applicatives à connaître avant de choisir

Elles découlent du code, pas de préférences d'architecture. Elles disqualifient certaines
offres et en imposent le réglage sur d'autres.

### 1.1 L'API est *stateful* pour les tâches longues

`api/v1/endpoints/async_dispatch/local_executor.py` exécute les traitements longs dans un
**thread du process API lui-même** — pas de Celery, pas de broker, pas de worker. Le
endpoint `/v1/async/dispatch` rend la main immédiatement ; l'état des tâches est en base
(table `async_user_tasks`), et le verrou « un seul calcul thermique à la fois » est un
verrou PostgreSQL : le *suivi* d'une tâche ne dépend donc pas de l'instance.

Ce qui en dépend :

| Conséquence | Impact sur le choix cloud |
|---|---|
| Une tâche **s'exécute** dans l'instance qui l'a acceptée et ne survit pas à son redémarrage | **Scale-to-zero, autoscaling agressif et remplacement d'instance en cours de journée sont à proscrire** en production |
| Les fragments d'un envoi de document et les rapports d'import vivent dans le `/tmp` **local** de l'instance | Le **scale-out horizontal casse** ces envois : le fragment suivant peut tomber sur une autre instance |
| L'API s'auto-appelle en HTTP sur `127.0.0.1` | L'offre doit autoriser le **trafic loopback sur l'instance** |

En pratique : **une seule instance API**, ou une file de messages à introduire au préalable
si vous voulez vraiment répliquer.

### 1.2 Traitements longs = timeouts élevés

`gunicorn --timeout 600` dans [backend/Dockerfile](../../backend/Dockerfile) : les calculs par
lot durent plusieurs minutes. Toute couche devant l'API (load balancer, ingress, plateforme
serverless) doit tolérer **au moins 600 s** de requête ouverte.

C'est le critère qui écarte le plus d'offres : beaucoup de plateformes serverless plafonnent
à 60–300 s.

### 1.3 Images et pile technique

| Composant | Contrainte |
|---|---|
| Image API | `python:3.12-slim` + **GDAL système** aligné sur le binding Python (`pip install GDAL==$(gdal-config --version)`). Image lourde, build de plusieurs minutes. |
| Image frontend | **N'existe pas dans le dépôt** — à écrire (voir § 4.5 du document 02) |
| Base | PostgreSQL 15+, extension **`pg_trgm`** et droit de créer des fonctions **PL/pgSQL** (bibliothèque `excel_sql_functions.sql`, chargée à la main). **PostGIS n'est pas requis** ([09 § 2](09-reference-configuration.md#2-prérequis-de-la-base-de-données)) |
| Identité | Fournisseur **OIDC** exposant `.well-known/openid-configuration`, JWT RS256 signé avec `x5c` dans le JWKS, claims `email`, `sub` et `realm_access.roles` |
| Stockage | **Aucun stockage durable** : rien n'est écrit dans `MEDIA_ROOT`. Il faut seulement un `/tmp` inscriptible de quelques Go (fragments d'envoi, rapports d'import, cache d'orthophotos) |
| Statiques | Non servis par Django en `DEBUG=False` : à confier au proxy ou au CDN |
| Réseau sortant | Une quinzaine de services publics (IGN, BDNB, RNB, ADEME, Open-Meteo, Albert…) : liste en [09 § 7](09-reference-configuration.md#7-flux-réseau-sortants) |

### 1.4 Le claim `realm_access.roles` n'est pas standard

`CustomJWTAuthentication` lit `realm_access.roles` — une **spécificité Keycloak**. Un
fournisseur d'identité managé non-Keycloak (Cognito, Entra ID, Auth0…) place les rôles
ailleurs. Deux options :

1. déployer **Keycloak vous-même** dans le cloud choisi (le plus direct : aucun code à
   toucher) ;
2. utiliser un IdP managé et **configurer un mapper de claims** produisant `realm_access.roles`,
   ou adapter `backend/pyabcd/cadriciel/auth/custom_jwt_auth.py`.

L'option 1 est recommandée pour une première mise en ligne.

### 1.5 Souveraineté et données

L'application traite des données de patrimoine bâti de collectivités : consommations,
adresses, diagnostics. Pour un porteur public français, cela oriente vers un hébergement
**dans l'UE** (RGPD), et souvent vers une offre qualifiée **SecNumCloud** ou une offre
d'un opérateur français (OVHcloud, Scaleway, Clever Cloud, Outscale, Cloud π Native).
À arbitrer avec le DPO avant de choisir un hyperscaler non européen.

---

## 2. Trois modèles d'hébergement

```
Modèle A — Kubernetes managé            Modèle B — Conteneurs managés         Modèle C — PaaS
┌──────────────────────────┐            ┌──────────────────────────┐          ┌────────────────────────┐
│ Ingress + cert-manager   │            │ Load balancer / CDN      │          │ Routeur PaaS (TLS auto)│
│  ├─ Deployment api (1)   │            │  ├─ Service conteneur api│          │  ├─ App api (conteneur)│
│  ├─ Deployment frontend  │            │  ├─ Bucket + CDN (SPA)   │          │  ├─ Static hosting SPA │
│  └─ Deployment keycloak  │            │  └─ Service keycloak     │          │  └─ Add-on Keycloak    │
│ PG managé (+ pg_trgm)    │            │ PG managé (+ pg_trgm)    │          │ Add-on PostgreSQL      │
└──────────────────────────┘            └──────────────────────────┘          └────────────────────────┘
   Le chart kubernetes/ existe déjà        Découplage front/back maximal        Zéro infra à opérer
   Effort ★★★  Contrôle ★★★                Effort ★★   Contrôle ★★              Effort ★    Contrôle ★
```

### Matrice de choix

| Critère | A — Kubernetes managé | B — Conteneurs managés | C — PaaS |
|---|---|---|---|
| Effort de mise en place | Élevé | Moyen | Faible |
| Compétence requise | K8s, Helm | Conteneurs, IaC | Git push |
| Réutilise le [chart Helm existant](../../kubernetes/) | **Oui** | Non | Non |
| Requête à 600 s | Oui | À vérifier offre par offre | Généralement oui |
| Une seule instance API imposable | Oui | Oui (désactiver l'autoscaling) | Oui |
| `pg_trgm` et fonctions PL/pgSQL sur la base | Oui | À vérifier sur la base managée | À vérifier sur l'add-on |
| Coût à faible charge | Élevé (control plane + nœuds) | Moyen | Faible |
| Pertinent si | Déjà un cluster, plusieurs applis | Une appli, exigence d'élasticité | Petite équipe, time-to-market |

**Recommandation pour ce projet** : si vous avez déjà un cluster Kubernetes, prenez le
**modèle A** — le chart du dépôt donne un point de départ, à compléter (§ 3.2). Sinon, le
**modèle C** (PaaS français avec add-on PostgreSQL) offre le meilleur rapport
effort/résultat pour une collectivité, à condition de vérifier le timeout de 600 s et la
disponibilité de `pg_trgm`.

---

## 3. Modèle A — Kubernetes managé

Offres : OVHcloud Managed Kubernetes, Scaleway Kapsule, GKE, EKS, AKS, Cloud π Native.

### 3.1 Point de départ : le chart existant

[kubernetes/](../../kubernetes/) contient un chart Helm hérité du déploiement GitLab CI
historique. **Ce n'est qu'un gabarit** : `Chart.yaml` porte encore le nom par défaut
`mon-application` (version 0.0.1), le Deployment API exige un secret `cadriciel-secrets`
(clé `JWT_ISSUER_URI`) que le chart ne crée pas, et il n'y a ni frontend ni Keycloak :

| Fichier | Contenu |
|---|---|
| [Chart.yaml](../../kubernetes/Chart.yaml) | Métadonnées du chart |
| [config/values.yaml](../../kubernetes/config/values.yaml) | Valeurs paramétrées par variables `${CI_*}`, substituées par `envsubst` |
| [templates/api.yaml](../../kubernetes/templates/api.yaml) | Secret Django, Deployment API (init-container d'attente PostgreSQL), Service, Ingress + TLS |
| [templates/postgres.yaml](../../kubernetes/templates/postgres.yaml) | Secret, Deployment PostgreSQL, PVC |
| [templates/pgadmin.yaml](../../kubernetes/templates/pgadmin.yaml) | pgAdmin (à retirer en production) |

Le pipeline supprimé faisait exactement ceci — reproduisez-le hors GitLab :

```bash
envsubst < ./kubernetes/config/values.yaml > ./kubernetes/values.yaml
helm upgrade --install pyabcd-prod ./kubernetes \
     --values ./kubernetes/values.yaml \
     --namespace pyabcd-prod --create-namespace \
     --wait --timeout 5m
```

### 3.2 Adaptations à faire avant la première mise en production

Le chart est un point de départ, pas un livrable de production. À reprendre :

1. **Sortir PostgreSQL du cluster.** `templates/postgres.yaml` contient un init-container
   `fs-owner-change` qui exécute `rm -Rvf /var/lib/postgresql/data/*` — **il efface les
   données à chaque démarrage du pod**. C'est acceptable pour un environnement jetable,
   destructeur en production. Remplacez-le par une **base managée** (OVH Cloud Databases,
   Scaleway Database, Cloud SQL, RDS, Azure Database) offrant `pg_trgm`, sauvegardes
   automatiques et PITR.
2. **Ajouter le Deployment frontend** — absent du chart (la plateforme le gère de son côté).
   Service + Ingress sur `app.<domaine>`, avec les variables `CADRICIEL_CLIENT_*` en `env`.
3. **Créer le secret `cadriciel-secrets`** attendu par `templates/api.yaml` (clé
   `JWT_ISSUER_URI`), ou retirer cette référence. Aucun PVC n'est nécessaire pour l'API
   (rien n'est écrit dans `MEDIA_ROOT`) ; posez plutôt une limite
   `ephemeral-storage` de quelques Go pour le `/tmp` du pod.
4. **Retirer pgAdmin** de la production, ou le placer derrière une authentification forte.
5. **Sortir les secrets du chart.** `values.yaml` porte aujourd'hui `secretKey`, mot de
   passe DB et identifiants pgAdmin en clair. Passez à *External Secrets Operator*,
   *Sealed Secrets* ou le gestionnaire de secrets du fournisseur.
6. **Régler les timeouts d'ingress** (§ 1.2) — l'annotation de taille de corps est déjà là,
   pas celles de timeout :

```yaml
metadata:
  annotations:
    nginx.ingress.kubernetes.io/proxy-body-size: "25m"          # déjà présent
    nginx.ingress.kubernetes.io/proxy-read-timeout: "600"       # à ajouter
    nginx.ingress.kubernetes.io/proxy-send-timeout: "600"       # à ajouter
```

7. **Ne pas ajouter de HorizontalPodAutoscaler sur l'API** (§ 1.1). `replicas: 1` avec
   `strategy: Recreate` évite deux instances simultanées pendant un rollout.
8. **Ajouter un Deployment Keycloak** (ou pointer vers un Keycloak existant), avec sa
   propre base.
9. **Préparer la base** : `pg_trgm` et `excel_sql_functions.sql`
   ([09 § 2.1](09-reference-configuration.md#21-ce-qui-est-requis)), et le premier
   administrateur ([09 § 2.4](09-reference-configuration.md#24-le-premier-administrateur)).
10. **Ajouter les variables** que le chart ignore : Albert, Bilan thermique, `DEBUG=False`
    ([09 § 4](09-reference-configuration.md#4-variables-denvironnement-du-backend)).

### 3.3 Sondes

Le chart utilise déjà `/api-open/alive` en readiness et liveness. Ne durcissez pas le
`livenessProbe` : pendant un calcul lourd, l'API peut répondre lentement, et un probe trop
strict tuerait le pod — donc le calcul en cours.

### 3.4 Registre et build

Sans le Kaniko de la plateforme, il faut une chaîne de build :

- **GitLab CI CEREMA** avec Kaniko ou Buildah (le `.gitlab-ci.yml` supprimé — commit
  `4735e48` — peut servir de modèle : `git show 4735e48^:.gitlab-ci.yml` ; il appelait
  probablement `npm run build:ci`, dont le script `.cadriciel/bin/build.js` vise
  aujourd'hui des fichiers et une configuration Angular `ci` qui n'existent plus : à
  remplacer par les étapes du Dockerfile frontend du document 02 § 4.5) ;
- ou GitHub Actions / Forgejo Actions vers le registre du fournisseur ;
- ou un build local `docker buildx` poussé manuellement, pour un rythme de release lent.

Conservez la **numérotation en tags neutres** (`2.0.7`) plutôt que `latest` : une image
identifiée est redéployable et permet un retour arrière immédiat.

---

## 4. Modèle B — Conteneurs managés

Offres : Scaleway Serverless Containers, OVH Managed Private Registry + instances, Google
Cloud Run, AWS ECS Fargate / App Runner, Azure Container Apps.

Découpage naturel :

| Composant | Cible |
|---|---|
| API | Service conteneur, **min 1 instance / max 1 instance**, timeout requête ≥ 600 s |
| Frontend | Bucket objet + CDN (le SPA est du statique), **ou** conteneur nginx |
| PostgreSQL | Base managée offrant `pg_trgm` et les fonctions PL/pgSQL |
| Keycloak | Second service conteneur, ou IdP managé + mapper de claims (§ 1.4) |
| Fichiers | Aucun volume : un `/tmp` inscriptible suffit |

### 4.1 Le point bloquant : les timeouts

| Plateforme | Timeout requête max | Verdict pour l'API |
|---|---|---|
| Google Cloud Run | 3600 s (configurable) | Convient |
| Azure Container Apps | Configurable, long | Convient |
| AWS ECS Fargate (derrière ALB) | Timeout ALB configurable (jusqu'à 4000 s) | Convient |
| AWS App Runner | 120 s | **Ne convient pas** pour les calculs synchrones |
| Scaleway Serverless Containers | Quelques minutes | À vérifier au moment du choix |

Si la plateforme retenue plafonne bas, il reste un chemin : **passer systématiquement par
`/v1/async/...`** (le dispatch rend la main immédiatement, le client poll le statut) et
n'exposer aucun endpoint de calcul synchrone. Cela suppose que le front n'appelle que les
variantes async — à vérifier route par route avant de s'y engager.

### 4.2 Les deux autres pièges

**Scale-to-zero.** Séduisant côté coût, incompatible avec le § 1.1 : l'instance qui
s'endort emporte les tâches en cours. Fixez `min-instances = 1`.

**Système de fichiers éphémère.** Sur la plupart de ces offres, le FS du conteneur est
volatile. Ce n'est **pas** un obstacle pour pyabcd : l'application n'écrit aucun fichier
durable, seulement des temporaires dans `/tmp`, qu'un redémarrage peut effacer sans
perte. Deux vérifications seulement : `/tmp` doit être inscriptible, et assez grand
(quelques Go : le cache d'orthophotos n'a pas d'éviction). Sur les offres qui montent
`/tmp` en mémoire, cette taille compte dans la RAM de l'instance.

### 4.3 Frontend sur bucket + CDN

Le SPA est du statique : `dist/front2/browser` déposé sur un bucket avec distribution CDN.
Deux réglages obligatoires :

- **fallback SPA** : toute 404 doit renvoyer `index.html` (équivalent du
  `try_files $uri $uri/ /index.html` de [nginx.conf](../../nginx.conf)), sinon les URLs
  profondes cassent au rechargement ;
- **config runtime** : plus d'entrypoint pour générer
  `assets/config/environment.json`. Il faut le **produire au moment du déploiement**
  (étape de CI qui écrit le JSON avant l'upload) et veiller à ce qu'il ne soit **pas mis en
  cache longuement** par le CDN — sinon un changement d'URL d'API met des heures à se
  propager. `Cache-Control: no-cache` sur ce fichier, cache long sur les bundles hashés.

---

## 5. Modèle C — PaaS

Offres pertinentes pour un porteur public français : **Clever Cloud** (SecNumCloud),
**Scalingo** (hébergement français, certifié HDS), Platform.sh, Heroku, Render.

Découpage :

| Composant | Cible PaaS |
|---|---|
| API | Application conteneur (Dockerfile du dépôt) ou buildpack Python |
| Frontend | Application statique, ou seconde app conteneur nginx |
| PostgreSQL | Add-on PostgreSQL — **vérifier `pg_trgm` et le droit de créer des fonctions** |
| Keycloak | Troisième app conteneur avec sa propre base, ou add-on IdP |
| Fichiers | Aucun stockage persistant requis |

### 5.1 Ce qu'il faut vérifier auprès de l'offre

Quatre questions à poser avant de s'engager :

1. **`pg_trgm` est-il activable, et peut-on créer des fonctions PL/pgSQL** sur l'add-on
   PostgreSQL ? Le moteur de calcul SQL en dépend (PostGIS, lui, n'est pas requis).
2. **Quel est le timeout maximal d'une requête HTTP ?** Il faut ≥ 600 s (§ 1.2).
3. **Le trafic sortant est-il libre**, ou filtré ? Liste des hôtes en
   [09 § 7](09-reference-configuration.md#7-flux-réseau-sortants).
4. **Peut-on figer le nombre d'instances à 1 ?** (§ 1.1)

### 5.2 Déploiement type

Le Dockerfile backend est directement utilisable ; il expose `8000` et lance gunicorn avec
les bons réglages. Points d'attention :

- certaines plateformes imposent le port via `$PORT` : adaptez le `CMD`
  (`--bind 0.0.0.0:$PORT`) ou déclarez le port dans la configuration de l'app ;
- l'entrypoint joue `migrate` **à chaque démarrage** ; sur une plateforme qui démarre
  plusieurs instances en parallèle lors d'un déploiement, cela peut produire des migrations
  concurrentes. Avec une seule instance (§ 1.1), le problème ne se pose pas ;
- l'image est lourde (GDAL) : prévoyez des builds longs et un cache de couches.

---

## 6. Choix communs à toutes les options

### 6.1 Base de données

Toujours une **base managée** plutôt qu'un conteneur PostgreSQL que vous exploitez :
sauvegardes automatiques, PITR, bascule, mises à jour mineures. Exigences :

- PostgreSQL **15 ou plus**, extension **`pg_trgm`** disponible et droit de créer des
  fonctions PL/pgSQL (bibliothèque `excel_sql_functions.sql`, à recharger quand elle
  change) ; PostGIS inutile ;
- chiffrement au repos et TLS en transit ;
- sauvegardes quotidiennes avec rétention ≥ 30 jours, **restauration testée** ;
- accès restreint au réseau privé de l'application, pas d'exposition publique.

La connexion se configure soit par `CADRICIEL_PG_DB` (URI complète, parsée par
`settings.py`), soit par les variables `DB_HOST` / `DB_NAME` / `DB_USER` / `DB_PASSWORD` /
`DB_PGPORT` — ces dernières l'emportent. Si le fournisseur impose un schéma dédié,
`CADRICIEL_PG_DB_SCHEMA` positionne le `search_path`.

### 6.2 Identité

Le plus simple reste **Keycloak auto-hébergé** dans l'infrastructure choisie (§ 1.4), avec
sa propre base. Configuration du realm et du client : voir § 4.7 du
[document 02](02-infrastructure-serveur-debian.md#49-configurer-le-realm-keycloak) — les
URIs de redirection, les Web origins et la présence du claim `email` sont identiques
quelle que soit l'infrastructure. Les droits applicatifs, eux, ne viennent pas de l'IdP
mais de la table `profil` de l'application : désignez le premier administrateur avant le
premier démarrage ([09 § 2.4](09-reference-configuration.md#24-le-premier-administrateur)).

### 6.3 Secrets

Ne mettez jamais `SECRET_KEY`, le mot de passe PostgreSQL ou les identifiants Keycloak dans
un fichier versionné. Selon la cible : *External Secrets Operator* / *Sealed Secrets* (K8s),
Secret Manager / Secrets Manager / Key Vault (hyperscalers), variables chiffrées de la
plateforme (PaaS). `SECRET_KEY` doit être **unique par environnement** et rotable.

### 6.4 CI/CD

Chaîne minimale, indépendante de la cible :

```
push git → build image API (+ frontend) → push registre avec tag versionné
        → déploiement sur recette → tests de fumée (§ 6.6)
        → validation manuelle → déploiement production (même tag)
```

Le `.gitlab-ci.yml` supprimé (`git show 4735e48^:.gitlab-ci.yml`) fournit une base
Kaniko + Helm réutilisable. Déployez **le tag déjà validé en recette**, jamais une
reconstruction : c'est ce qui rend le retour arrière fiable.

### 6.5 Observabilité

- **Logs** : sortie standard des conteneurs vers le collecteur du fournisseur.
  `settings.py` ne configure que le logger `django`, à `WARNING` : les messages `INFO`
  des modules `pyabcd.*` (chargement des clés Keycloak, CORS) ne sortent pas, et passer
  `django` à `INFO` n'y change rien. Les `WARNING` et `ERROR` de l'application, eux, sont
  visibles — dont `Erreur d'exécution SQL pour kind_id=`, signe d'un repli sur le moteur
  Python.
- **Métriques** : CPU/RAM du service API (pics pendant les calculs et le Bilan thermique),
  connexions PostgreSQL, latence de l'ingress, taille de la base (les données
  temporaires y grossissent sans `purge_temporaires`, cf. document 10).
- **Sondes externes** : `/api-open/alive` (le processus répond — ni la base ni Keycloak
  ne sont testées) et la home du frontend.
- **Ce qui ne trace rien** : `/monitor/queues` est un bouchon qui répond toujours `ok`, et
  `/api-open/last-api-build-time` rend une constante mise à jour à la main. La version
  déployée se lit sur le registre ou l'orchestrateur ; l'état des tâches, dans
  **Admin → Dev → Tâches asynchrones**.

### 6.6 Tests de fumée post-déploiement

Identiques quelle que soit l'infrastructure — la version détaillée est au
[§ 5 du document 02](02-infrastructure-serveur-debian.md#5-vérifier-que-tout-est-correctement-relié) :

```bash
curl -sI https://<api>/api-open/alive                        # 200
curl -s  https://<api>/api-open/last-api-build-time          # constante manuelle (build_info.py)
curl -s  https://<api>/swagger.json | head -c 200            # Django démarre
curl -s  https://<app>/assets/config/environment.json        # clés NON vides
curl -sI https://<auth>/realms/<realm>/.well-known/openid-configuration  # 200
```

Puis dans le navigateur : login complet, et vérification que les appels partent vers le
domaine de l'API et non vers celui du frontend.

### 6.7 Ordre de grandeur des coûts mensuels

Indicatif, pour un usage « une collectivité, production », hors remises :

| Modèle | Composants | Ordre de grandeur |
|---|---|---|
| A — Kubernetes managé | control plane + 2 nœuds + PG managé + LB | 150–350 €/mois |
| B — Conteneurs managés | 1 instance API always-on + PG managé + CDN | 80–200 €/mois |
| C — PaaS | 2 apps + add-on PG + stockage | 60–150 €/mois |

Le modèle A n'est économiquement pertinent que si le cluster héberge déjà d'autres
applications. Dans tous les cas, la contrainte « API always-on, une instance » (§ 1.1)
supprime l'essentiel des économies promises par le serverless.

---

## 7. Récapitulatif des décisions à prendre

| Décision | Options | Recommandation |
|---|---|---|
| Modèle d'hébergement | K8s / conteneurs / PaaS | K8s si cluster existant, sinon PaaS français |
| Localisation | UE / SecNumCloud / hors UE | UE au minimum ; SecNumCloud si données sensibles |
| PostgreSQL | Managé / auto-hébergé | **Managé**, avec `pg_trgm` et fonctions PL/pgSQL |
| Identité | Keycloak auto-hébergé / IdP managé | Keycloak (aucun code à modifier) |
| Fichiers | — | Aucun stockage persistant ; `/tmp` de quelques Go |
| Réplication API | 1 instance / file de messages | **1 instance** tant que le dispatch est in-process |
| Frontend | Conteneur nginx / bucket + CDN | Conteneur si vous voulez l'entrypoint de config runtime |
| Build | GitLab CI / Actions / manuel | GitLab CI CEREMA (le modèle supprimé est réutilisable) |

---

*Rédigé le 2026-09-09, révisé le 2026-11-26. Les contraintes applicatives (§ 1) sont
issues du code du dépôt (branche `main`) : `local_executor.py`, `task_store.py`,
`documents/chunked_upload.py`, `backend/Dockerfile`, `settings.py`, `urls.py`,
`kubernetes/`. Les caractéristiques des offres cloud citées (timeouts, disponibilité de
`pg_trgm`, stockage persistant, tarifs) évoluent : vérifiez-les auprès du fournisseur au
moment du choix — elles sont données ici comme grille de questions, pas comme état des
lieux garanti.*
