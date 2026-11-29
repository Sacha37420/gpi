import os
import logging
import requests
from pathlib import Path
from urllib.parse import urlparse
from dotenv import load_dotenv
from datetime import timedelta
from cryptography.hazmat.backends import default_backend
import base64
from cryptography.hazmat.primitives import serialization
from cryptography import x509

logger = logging.getLogger(__name__)

# ============================================================================
# Chargement des fichiers d'environnement (ordre de priorité croissante)
# ============================================================================
# 1. .cadriciel/.store/.env       - Variables Cadriciel générées à la création du projet
# 2. .cadriciel/.store/.env.system - Variables générées par backend.js au runtime (DB_*, JWT_*)
# 3. backend/.env.local           - Overrides locaux de l'utilisateur
# ============================================================================

_store_dir = os.path.join(os.path.dirname(__file__), '..', '..', '.cadriciel', '.store')
_backend_dir = os.path.join(os.path.dirname(__file__), '..')

_env_files = [
    (os.path.join(_store_dir, '.env'), 'Cadriciel (.env)'),
    (os.path.join(_store_dir, '.env.system'), 'Système (.env.system)'),
    (os.path.join(_backend_dir, '.env.local'), 'Local (.env.local)'),
]

for env_path, env_name in _env_files:
    if os.path.exists(env_path):
        load_dotenv(env_path, override=True)
        logger.info("Variables %s chargées depuis: %s", env_name, env_path)

# ============================================================================
# Parsing des variables Cadriciel
# ============================================================================

def parse_postgres_uri(uri):
    """Parse une URI PostgreSQL en composants individuels."""
    if not uri:
        return {}
    try:
        parsed = urlparse(uri)
        return {
            'HOST': parsed.hostname or 'localhost',
            'PORT': str(parsed.port) if parsed.port else '5432',
            'NAME': parsed.path.lstrip('/') if parsed.path else '',
            'USER': parsed.username or 'postgres',
            'PASSWORD': parsed.password or '',
        }
    except Exception as e:
        logger.warning("Erreur parsing URI PostgreSQL: %s", e)
        return {}

# Parser CADRICIEL_PG_DB si présent
_pg_uri = os.getenv('CADRICIEL_PG_DB', '')
_pg_parsed = parse_postgres_uri(_pg_uri)

# JWT_ISSUER_URI depuis CADRICIEL_CLIENT_ORION_URL (contient déjà l'URL complète du realm)
_client_orion_url = os.getenv('CADRICIEL_CLIENT_ORION_URL', '')
if not os.getenv('JWT_ISSUER_URI') and _client_orion_url:
    os.environ['JWT_ISSUER_URI'] = f"{_client_orion_url}/.well-known/openid-configuration"
    logger.info("JWT_ISSUER_URI: %s", os.environ['JWT_ISSUER_URI'])

# Mode d'authentification Cadriciel
CADRICIEL_AUTH_STRATEGY = os.getenv('CADRICIEL_AUTH_STRATEGY', 'keycloak').lower()

# URLs Cadriciel pour CORS et ALLOWED_HOSTS
_cadriciel_api_url = os.getenv('CADRICIEL_API_URL', '')
_cadriciel_app_url = os.getenv('CADRICIEL_APP_URL', '')

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

KEYCLOAK_DISCOVERY_URL = os.getenv('JWT_ISSUER_URI')
KEYCLOAK_CLIENT_ID = os.getenv('KEYCLOAK_CLIENT_ID')

KEYCLOAK_AUTH_URL = ""
KEYCLOAK_TOKEN_URL = ""
KEYCLOAK_USERINFO_URL = ""
KEYCLOAK_JWKS_URL = ""

try:
    if KEYCLOAK_DISCOVERY_URL:
        response = requests.get(KEYCLOAK_DISCOVERY_URL, timeout=5)
        
        # Fallback bidirectionnel selon la version de Keycloak du provider :
        # KC récent (orion-bouchon) = /realms/ ; KC legacy (.fr : recette/prod) = /auth/realms/.
        # On bascule de l'un vers l'autre si la 1re tentative renvoie 404.
        if response.status_code == 404:
            FALLBACK_URL = None
            if "/auth/realms/" in KEYCLOAK_DISCOVERY_URL:
                FALLBACK_URL = KEYCLOAK_DISCOVERY_URL.replace("/auth/realms/", "/realms/")
            elif "/realms/" in KEYCLOAK_DISCOVERY_URL:
                FALLBACK_URL = KEYCLOAK_DISCOVERY_URL.replace("/realms/", "/auth/realms/")
            if FALLBACK_URL:
                logger.warning("404 reçu pour %s, tentative avec : %s", KEYCLOAK_DISCOVERY_URL, FALLBACK_URL)
                response = requests.get(FALLBACK_URL, timeout=5)
            
        response.raise_for_status()  # Génère une erreur si la requête échoue après tentative
        keycloak_config = response.json()

        # Extraire les URLs importantes
        KEYCLOAK_AUTH_URL = keycloak_config.get("authorization_endpoint", "")
        KEYCLOAK_TOKEN_URL = keycloak_config.get("token_endpoint", "")
        KEYCLOAK_USERINFO_URL = keycloak_config.get("userinfo_endpoint", "")
        KEYCLOAK_JWKS_URL = keycloak_config.get("jwks_uri", "")

        logger.info("Keycloak configuré - Auth: %s, Token: %s", KEYCLOAK_AUTH_URL, KEYCLOAK_TOKEN_URL)
    else:
        logger.warning("JWT_ISSUER_URI non défini, Keycloak ne sera pas configuré.")

except requests.RequestException as e:
    logger.warning("Erreur lors de la récupération de la config Keycloak : %s", e)

logger.debug("JWKS URL: %s", KEYCLOAK_JWKS_URL)

# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/3.2/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.getenv('SECRET_KEY', 'django-insecure-dev-only-change-in-production')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.getenv('DEBUG', 'True').lower() in ('true', '1', 'yes')

# ALLOWED_HOSTS: comma-separated list in production (e.g., "api.example.com,localhost")
# Si non défini, utilise les hostnames des URLs Cadriciel ou '*' en dev
_allowed_hosts_env = os.getenv('ALLOWED_HOSTS', '')
if _allowed_hosts_env:
    ALLOWED_HOSTS = [h.strip() for h in _allowed_hosts_env.split(',') if h.strip()]
    # Le dispatch async (local_executor.py) s'auto-appelle en HTTP sur
    # 127.0.0.1 depuis le pod lui-même : sans ça, DisallowedHost (400) sur
    # chaque requête loopback, quelle que soit la variable ALLOWED_HOSTS fournie.
    for _loopback_host in ('127.0.0.1', 'localhost'):
        if _loopback_host not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(_loopback_host)
else:
    # Construire depuis les URLs Cadriciel si disponibles
    ALLOWED_HOSTS = ['localhost', '127.0.0.1']
    if _cadriciel_api_url:
        try:
            ALLOWED_HOSTS.append(urlparse(_cadriciel_api_url).hostname)
        except:
            pass
    if _cadriciel_app_url:
        try:
            ALLOWED_HOSTS.append(urlparse(_cadriciel_app_url).hostname)
        except:
            pass
    # Fallback: accepter tout en dev
    if len(ALLOWED_HOSTS) <= 2:
        ALLOWED_HOSTS = ['*']

def load_keycloak_keys():
    """ Récupère toutes les clés publiques de Keycloak et les stocke par `kid` """
    try:
        keycloak_certs = requests.get(KEYCLOAK_JWKS_URL, timeout=5).json()
        keys = {}

        for key in keycloak_certs["keys"]:
            if "x5c" in key:  # Vérifier que la clé contient un certificat
                cert_b64 = key["x5c"][0]
                cert_der = base64.b64decode(cert_b64)
                cert = x509.load_der_x509_certificate(cert_der, default_backend())

                # Extraire la clé publique RSA en format PEM
                public_key_pem = cert.public_key().public_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PublicFormat.SubjectPublicKeyInfo
                ).decode("utf-8")

                keys[key["kid"]] = public_key_pem.strip()

        logger.info("%d clés publiques chargées depuis Keycloak.", len(keys))
        return keys

    except Exception as e:
        logger.error("Erreur lors de la récupération des clés publiques Keycloak : %s", e)
        return {}

# Charger toutes les clés au démarrage de Django
KEYCLOAK_KEYS = load_keycloak_keys()

def get_keycloak_public_key(kid):
    """ Récupère la clé publique correspondant au `kid` du JWT """
    return KEYCLOAK_KEYS.get(kid, None)


# Config JWT Django
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "ALGORITHM": "RS256",
    "AUTH_HEADER_TYPES": ("Bearer",),
    "SIGNING_KEY": "",  
    "VERIFYING_KEY": None, 
    "VERIFY_AUDIENCE": False, 
    "USER_ID_FIELD": "orion_id",  
    "USER_ID_CLAIM": "sub", 
}


# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.gis',
    'rest_framework',
    'django_extensions',
    'corsheaders',
    'pyabcd',
    'rest_framework_gis',
    'drf_spectacular',
    'drf_spectacular_sidecar',
]

# Tâches asynchrones (/v1/async/...) : pas de django.tasks, pas de worker séparé —
# endpoints/async_dispatch/local_executor.py lance un thread en arrière-plan dans
# le pod api lui-même (même logique que legitree/jobs/local.py). Le endpoint de
# dispatch rend la main immédiatement, la table async_user_tasks (task_store.py)
# sert de point de rendez-vous pour le polling de statut.

# Bascule le dispatch asynchrone (/v1/async/...) — désactivable sans redéploiement.
DISPATCH_ENABLED = os.getenv('DISPATCH_ENABLED', 'True').lower() in ('true', '1', 'yes')

# Bilan thermique : environnement reconstruit depuis le LiDAR HD (to_do_bilan_thermique.md,
# lot 2b). Désactivé par défaut : une génération à 250 m lit plusieurs millions de points,
# à n'activer qu'une fois la mémoire mesurée dans la limite réelle du pod. Désactivé, le
# module emploie le chemin de repli BD TOPO / OpenStreetMap et le dit dans son compte rendu.
THERMAL_LIDAR_ENABLED = os.getenv('THERMAL_LIDAR_ENABLED', 'False').lower() in ('true', '1', 'yes')

# =============================================================================
# API Albert (DINUM) — api/v1/albert/
# =============================================================================
# Plateforme d'inférence interministérielle. Désactivée par défaut : sans clé,
# la couche refuse d'émettre (AlbertDisabled / AlbertNotConfigured) plutôt que
# d'échouer au premier appel réseau.
ALBERT_ENABLED = os.getenv('ALBERT_ENABLED', 'False').lower() in ('true', '1', 'yes')
ALBERT_BASE_URL = os.getenv('ALBERT_BASE_URL', 'https://albert.api.etalab.gouv.fr')

# Clé institutionnelle. Jamais journalisée, jamais renvoyée à un client.
# Contrairement à la clé Mistral (que l'utilisateur saisit à chaque appel, cf.
# mistral_pdf_process.py), celle d'Albert est portée par la plateforme.
ALBERT_API_KEY = os.getenv('ALBERT_API_KEY', '')

# Autorise les clés qui ne sont pas celle de la plateforme : celle que chaque
# utilisateur garde dans son navigateur et joint à ses requêtes d'IA (en-tête
# X-Albert-Key, jamais conservée ici, cf. cle_albert.py), et celle passée dans une
# requête pour imputer la consommation à un service précis. À passer à False si la
# facturation doit rester entièrement centralisée : la première est alors ignorée,
# la seconde refusée.
ALBERT_ALLOW_USER_KEY = os.getenv('ALBERT_ALLOW_USER_KEY', 'True').lower() in ('true', '1', 'yes')

# Délai de lecture, en secondes. Une extraction sur un document OCRisé long
# dépasse régulièrement la minute ; l'OCR lui-même emploie son propre délai
# (albert/ocr.OCR_TIMEOUT).
ALBERT_TIMEOUT = int(os.getenv('ALBERT_TIMEOUT', '120'))

# Reprises, et seulement sur ce qu'Albert invite à retenter : 429 (plafond) et
# 503 (« model is too busy »). Tout autre refus est définitif.
ALBERT_MAX_RETRIES = int(os.getenv('ALBERT_MAX_RETRIES', '1'))

# Durée de mémorisation du catalogue /v1/models, en secondes.
ALBERT_CATALOG_TTL = int(os.getenv('ALBERT_CATALOG_TTL', '600'))

# Modèles épinglés, un par rôle. **Laisser vide pour laisser la couche
# découvrir le catalogue** (albert/catalog.py) : les identifiants servis par
# Albert dépendent de la clé et changent sans préavis, les inscrire en dur
# produit des 404 au pire moment. Épingler une fois les noms relevés sur
# /api/v1/albertstatus, pour figer les résultats d'un déploiement à l'autre.
ALBERT_MODEL_TEXT = os.getenv('ALBERT_MODEL_TEXT', '')
ALBERT_MODEL_VISION = os.getenv('ALBERT_MODEL_VISION', '')
ALBERT_MODEL_OCR = os.getenv('ALBERT_MODEL_OCR', '')
ALBERT_MODEL_EMBEDDINGS = os.getenv('ALBERT_MODEL_EMBEDDINGS', '')
ALBERT_MODEL_RERANK = os.getenv('ALBERT_MODEL_RERANK', '')
ALBERT_MODEL_AUDIO = os.getenv('ALBERT_MODEL_AUDIO', '')

# Journalise le prompt entier. Développement uniquement : les prompts portent
# des adresses et des noms d'établissements.
ALBERT_LOG_PROMPTS = os.getenv('ALBERT_LOG_PROMPTS', 'False').lower() in ('true', '1', 'yes')

# Nom de la collection Albert qui porte la documentation de pyabcd (guides par
# profil, méthodes par aléa, aide des champs). Alimentée par la commande
# d'indexation, interrogée par l'assistant documentaire.
ALBERT_DOC_COLLECTION = os.getenv('ALBERT_DOC_COLLECTION', 'pyabcd-documentation')

# Nombre maximum d'enregistrements extraits d'un même document (api/v1/documents/
# splitting.py). Un rapport de parc découpé en 200 parts, c'est 200 appels
# d'extraction portant chacun le catalogue des champs : au-delà du plafond, les
# parts sont rendues « détectées mais non traitées » plutôt que facturées sans
# que personne l'ait décidé.
ALBERT_MAX_RECORDS = int(os.getenv('ALBERT_MAX_RECORDS', '25'))

# Modèles comparés à chaque import documentaire, séparés par des virgules. Vide :
# le modèle de production et les suivants du catalogue (documents/bench.py).
ALBERT_MODELS_BENCH = os.getenv('ALBERT_MODELS_BENCH', '')

# Extractions menées en même temps pour un document. À abaisser si Albert répond
# 429 : chaque enregistrement est extrait par plusieurs modèles.
ALBERT_EXTRACTION_PARALLEL = int(os.getenv('ALBERT_EXTRACTION_PARALLEL', '4'))

# ---------------------------------------------------------------------------
# Agents latéraux (api/v1/agents/)
# ---------------------------------------------------------------------------
# Bornes d'un tour : chaque étape est un appel payant au modèle, et un agent ne doit
# pas pouvoir boucler. Limite atteinte, il conclut sur ce qu'il a établi.
AGENT_MAX_ETAPES = int(os.getenv('AGENT_MAX_ETAPES', '8'))
AGENT_MAX_APPELS = int(os.getenv('AGENT_MAX_APPELS', '4'))
AGENT_MAX_RESULTAT = int(os.getenv('AGENT_MAX_RESULTAT', '8000'))
AGENT_DELAI_MAX_S = int(os.getenv('AGENT_DELAI_MAX_S', '240'))

# Coupe tout accès au web depuis les outils des agents, sans toucher au reste.
AGENT_WEB_ENABLED = os.getenv('AGENT_WEB_ENABLED', 'True').lower() in ('true', '1', 'yes')

# Instance SearXNG facultative pour la recherche web générale. Vide : l'agent de
# création de parc s'en passe, faute de moteur utilisable sans clé.
AGENT_SEARXNG_URL = os.getenv('AGENT_SEARXNG_URL', '')


# ---------------------------------------------------------------------------
# Enrichissement par les référentiels publics : cadencement des appels
# ---------------------------------------------------------------------------
# Un parcours sur 492 bâtiments a pris 237 refus en 429 de la BDNB parce que la
# boucle appelait aussi vite que le réseau le permettait. Ces réglages gouvernent
# la couche de cadencement (api/v1/enrichment/throttle.py).
#
# ENRICHMENT_CADENCES : requêtes par seconde et par hôte, en surcharge des
# valeurs par défaut du module. Ces valeurs sont PRUDENTES ET NON MESURÉES : la
# BDNB répond derrière une passerelle qui n'expose pas sa politique, et la
# documentation du géocodeur est rendue côté navigateur. Le régulateur les
# corrige vers le bas tout seul quand il se fait repousser ; on peut les relever
# ici si l'on constate de la marge. Format : {"api.bdnb.io": 1.0}
ENRICHMENT_CADENCES = {}

# Nombre total de tentatives par appel, reprise comprise. Ne concerne que les
# états transitoires (429, 500, 502, 503, 504, erreurs réseau) : un 400 ou un
# 404 est déterministe et n'est jamais repris.
ENRICHMENT_TENTATIVES = int(os.getenv('ENRICHMENT_TENTATIVES', '3'))

# Refus consécutifs au-delà desquels un hôte est déclaré injoignable pour la
# suite du parcours. Poursuivre coûterait des heures pour rien ; mieux vaut
# finir en disant « la BDNB était injoignable ».
ENRICHMENT_REFUS_CONSECUTIFS_MAX = int(os.getenv('ENRICHMENT_REFUS_CONSECUTIFS_MAX', '20'))

# Délai avant qu'un hôte coupé par le disjoncteur soit sondé de nouveau.
ENRICHMENT_SONDAGE_S = int(os.getenv('ENRICHMENT_SONDAGE_S', '60'))

# Géocodeur employé. Vide = la Géoplateforme, service officiellement maintenu
# (la page « API » de adresse.data.gouv.fr y pointe désormais). Renseigner
# 'https://api-adresse.data.gouv.fr/search/' pour revenir à l'ancien hôte le
# temps d'une panne : les deux rendent la même structure.
ENRICHMENT_URL_ADRESSE = os.getenv('ENRICHMENT_URL_ADRESSE', '')

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    # Retire la clé Albert de la requête avant tout le reste (cf. cle_albert.py).
    'pyabcd.cle_albert.CleAlbertMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'pyabcd.cadriciel.api.middleware.SchemaCacheMiddleware',
    'pyabcd.cadriciel.api.middleware.CurrentUserMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'pyabcd.urls'

# CORS Configuration
# Priorité: CORS_ALLOWED_ORIGINS explicite > URLs Cadriciel > mode dev (all origins)
_cors_origins = os.getenv('CORS_ALLOWED_ORIGINS', '')

if _cors_origins:
    CORS_ALLOWED_ORIGINS = [origin.strip() for origin in _cors_origins.split(',') if origin.strip()]
    CORS_ALLOW_ALL_ORIGINS = False
elif _cadriciel_app_url or _cadriciel_api_url:
    # Mode Cadriciel: utiliser les URLs générées
    CORS_ALLOWED_ORIGINS = []
    if _cadriciel_app_url:
        CORS_ALLOWED_ORIGINS.append(_cadriciel_app_url)
    if _cadriciel_api_url:
        CORS_ALLOWED_ORIGINS.append(_cadriciel_api_url)
    CORS_ALLOW_ALL_ORIGINS = False
    logger.info("CORS configuré depuis variables Cadriciel: %s", CORS_ALLOWED_ORIGINS)
else:
    # Dev mode: allow all origins but WITHOUT credentials for security
    CORS_ALLOW_ALL_ORIGINS = True
    CORS_ALLOWED_ORIGINS = []

# En déploiement plateforme, l'origine du frontend n'arrive pas toujours via
# CORS_ALLOWED_ORIGINS / CADRICIEL_APP_URL (écriture du secret k8s en échec côté
# plateforme), mais le pod reçoit CADRICIEL_CLIENT_REDIRECT_URI (ex.
# https://abcd.app.cerema.dev/login) : on en dérive l'origine frontend.
_client_redirect_uri = os.getenv('CADRICIEL_CLIENT_REDIRECT_URI', '')
if _client_redirect_uri and not CORS_ALLOW_ALL_ORIGINS:
    try:
        _parsed_redirect = urlparse(_client_redirect_uri)
        if _parsed_redirect.scheme and _parsed_redirect.hostname:
            _front_origin = f"{_parsed_redirect.scheme}://{_parsed_redirect.hostname}"
            if _parsed_redirect.port:
                _front_origin += f":{_parsed_redirect.port}"
            if _front_origin not in CORS_ALLOWED_ORIGINS:
                CORS_ALLOWED_ORIGINS.append(_front_origin)
                logger.info("CORS: origine frontend ajoutée depuis CADRICIEL_CLIENT_REDIRECT_URI: %s", _front_origin)
    except Exception as e:
        logger.warning("CORS: impossible de dériver l'origine depuis CADRICIEL_CLIENT_REDIRECT_URI: %s", e)

# Only allow credentials when origins are explicitly whitelisted
CORS_ALLOW_CREDENTIALS = not CORS_ALLOW_ALL_ORIGINS

# Permettre à Django de répondre correctement aux requêtes OPTIONS
CORS_PREFLIGHT_MAX_AGE = 86400

# Configuration pour les requêtes HTTPS derrière un proxy
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
USE_X_FORWARDED_HOST = True
SECURE_SSL_REDIRECT = False

# COOP : autoriser les popups (login OAuth2 du Swagger) à conserver window.opener.
# Django >= 4 met 'same-origin' par défaut, ce qui isole le popup Keycloak et casse
# le retour (window.opener = null). 'same-origin-allow-popups' garde la protection
# tout en autorisant les popups ouverts par la page à dialoguer avec elle.
SECURE_CROSS_ORIGIN_OPENER_POLICY = 'same-origin-allow-popups'

CORS_ALLOW_HEADERS = [
    'accept',
    'accept-encoding',
    'authorization',
    'content-type',
    'dnt',
    'origin',
    'user-agent',
    'x-albert-key',
    'x-csrftoken',
    'x-requested-with',
]

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
        },
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': 'WARNING',  # Ne log que les erreurs
        },
    },
}

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'pyabcd.wsgi.application'


# Database
# https://docs.djangoproject.com/en/3.2/ref/settings/#databases

# Schema PostgreSQL (search_path)
_pg_schema = os.getenv('CADRICIEL_PG_DB_SCHEMA', '')

DATABASES = {
    'default': {
        'ENGINE': os.getenv('DB_ENGINE', 'django.db.backends.postgresql'),
        # Priorité: variables DB_* explicites > CADRICIEL_PG_DB parsé > valeurs par défaut
        'NAME': os.getenv('DB_NAME', _pg_parsed.get('NAME', 'pyabcd')),
        'USER': os.getenv('DB_USER', _pg_parsed.get('USER', 'postgres')),
        'PASSWORD': os.getenv('DB_PASSWORD', _pg_parsed.get('PASSWORD', '')),
        'HOST': os.getenv('DB_HOST', _pg_parsed.get('HOST', 'localhost')),
        'PORT': os.getenv('DB_PGPORT', _pg_parsed.get('PORT', '5432')),
    }
}

# Configurer le search_path si un schema est défini
if _pg_schema:
    DATABASES['default']['OPTIONS'] = {
        'options': f'-c search_path={_pg_schema},public'
    }
    logger.info("PostgreSQL search_path configuré: %s,public", _pg_schema)

# Migrations Django activées pour toutes les apps

REST_FRAMEWORK = {
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
}

# drf-spectacular (OpenAPI 3) — remplace drf-yasg
SPECTACULAR_SETTINGS = {
    'TITLE': 'pyabcd API',
    'DESCRIPTION': 'Test description',
    'VERSION': 'v1',
    'SERVE_INCLUDE_SCHEMA': False,
    # UI + oauth2-redirect.html servis par drf-spectacular-sidecar (self-hosted).
    'SWAGGER_UI_DIST': 'SIDECAR',
    'SWAGGER_UI_FAVICON_HREF': 'SIDECAR',
    'REDOC_DIST': 'SIDECAR',
    'SWAGGER_UI_SETTINGS': {
        'persistAuthorization': True,
        'deepLinking': True,
    },
}
_api_uri = os.getenv('API_URI', '')
if _api_uri:
    # API_URI est un hostname nu (même convention que APP_URI), pas une URL complète.
    # Sans schéma, Swagger UI résout cette valeur comme un chemin RELATIF à la page
    # courante (RFC 3986) au lieu d'un hostname, dupliquant le domaine dans l'URL
    # des requêtes "Try it out" (ex: https://host/host/api/v1/...).
    if not _api_uri.startswith(('http://', 'https://')):
        _api_uri = f'https://{_api_uri}'
    SPECTACULAR_SETTINGS['SERVERS'] = [{'url': _api_uri}]

# Auth Keycloak dans le bouton « Authorize » du Swagger (équivalent OpenAPI 3 de
# l'ancien SWAGGER_SETTINGS drf-yasg) : flow OAuth2 authorizationCode du realm.
# Nécessite la route oauth2-redirect (cf urls.py) + l'URI de redirection
# https://<api>/swagger/oauth2-redirect.html whitelistée sur le client Keycloak.
_kc_auth = globals().get('KEYCLOAK_AUTH_URL', '')
_kc_token = globals().get('KEYCLOAK_TOKEN_URL', '')
_kc_client = globals().get('KEYCLOAK_CLIENT_ID', '') or os.getenv('KEYCLOAK_CLIENT_ID', '')
# jwtAuth (Bearer) toujours dispo pour coller un token à la main.
SPECTACULAR_SETTINGS['APPEND_COMPONENTS'] = {
    'securitySchemes': {
        'jwtAuth': {'type': 'http', 'scheme': 'bearer', 'bearerFormat': 'JWT'},
    }
}
SPECTACULAR_SETTINGS['SECURITY'] = [{'jwtAuth': []}]

# OAuth2 authorizationCode Keycloak quand le realm est configuré (discovery OK).
if _kc_auth and _kc_token:
    SPECTACULAR_SETTINGS['APPEND_COMPONENTS']['securitySchemes']['OAuth2'] = {
        'type': 'oauth2',
        'flows': {
            'authorizationCode': {
                'authorizationUrl': _kc_auth,
                'tokenUrl': _kc_token,
                'scopes': {
                    'openid': 'Connexion avec OpenID',
                    'profile': 'Accès aux infos du profil',
                    'email': "Accès à l'email",
                },
            }
        },
    }
    SPECTACULAR_SETTINGS['SECURITY'] = [
        {'OAuth2': ['openid', 'profile', 'email']},
        {'jwtAuth': []},
    ]
    SPECTACULAR_SETTINGS['SWAGGER_UI_OAUTH2_CONFIG'] = {
        'clientId': _kc_client,
        'scopes': 'openid profile email',
        'usePkceWithAuthorizationCodeGrant': True,
    }

# Configuration authentification selon CADRICIEL_AUTH_STRATEGY
if CADRICIEL_AUTH_STRATEGY == 'guest':
    # Mode guest = authentification OPTIONNELLE (cohérent avec le springboot : un
    # utilisateur authentifié via Keycloak reçoit le rôle GUEST par défaut).
    # On garde donc le décodage du JWT pour peupler request.user (claims) quand un
    # token est présent (ex: /api/user), mais on n'EXIGE pas l'authentification.
    REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"] = (
        "pyabcd.cadriciel.auth.custom_jwt_auth.CustomJWTAuthentication",
    )
    REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"] = (
        "rest_framework.permissions.AllowAny",
    )
    logger.info("Mode GUEST activé - authentification optionnelle (JWT décodé si présent)")
else:
    # Mode keycloak (défaut): authentification JWT requise
    REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"] = (
        "pyabcd.cadriciel.auth.custom_jwt_auth.CustomJWTAuthentication",
    )
    REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"] = (
        "rest_framework.permissions.IsAuthenticated",
    )

# NOTE : l'ancien SWAGGER_SETTINGS (drf-yasg) est remplacé par la config OAuth2
# de SPECTACULAR_SETTINGS ci-dessus (drf-spectacular ignore SWAGGER_SETTINGS).


# Password validation
# https://docs.djangoproject.com/en/3.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
# https://docs.djangoproject.com/en/3.2/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'UTC'

USE_I18N = True

USE_L10N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/3.2/howto/static-files/

STATIC_URL = '/static/'
STATIC_ROOT = os.path.join(BASE_DIR, 'static')

# Media files (uploads). Référencés par urls.py en mode DEBUG.
MEDIA_URL = os.getenv('MEDIA_URL', '/media/')
MEDIA_ROOT = os.getenv('MEDIA_ROOT', os.path.join(BASE_DIR, 'media'))

# Default primary key field type
# https://docs.djangoproject.com/en/3.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
