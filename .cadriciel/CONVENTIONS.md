# Conventions Backend Cadriciel — Python / Django (DRF)

> Doc destiné à un agent IA (Claude/Codex/…) qui ajoute du code. **Lis-le avant de
> scaffolder.** Il décrit le PATTERN — applique-le au domaine métier demandé. Pour le
> frontend (Angular file-based), voir **`frontend/CONVENTIONS.md`**.

## Stack
- **Django 6.0.6**, **Python ≥ 3.12**, **DRF** + **drf-spectacular** (OpenAPI/Swagger self-hosted),
  **JWT Keycloak/Orion**, PostgreSQL (+ GDAL/GIS).
- App principale : `backend/<app>/` (`<app>` = nom de l'app Django). Auth : `CADRICIEL_AUTH_STRATEGY=keycloak|guest`.

## Carte : OÙ va quoi
| Artefact | Emplacement |
|---|---|
| **Model** | `backend/<app>/models/__init__.py` (1 classe Django + `Meta.db_table`) |
| **Migration** | `backend/<app>/migrations/000X_*.py` (générée par `makemigrations`) |
| **Serializer** | `backend/<app>/api/serializers.py` |
| **Vue / ViewSet** | `backend/<app>/api/v1/*.py` |
| **Router / URLs** | `backend/<app>/api/__init__.py` |
| **Auth JWT** | `backend/<app>/cadriciel/auth/custom_jwt_auth.py` |
| **Permissions** | `backend/<app>/permissions.py` |

Endpoints simples existants = vues fonctionnelles `@api_view` (cf. `api/v1/hello.py`). Pour un **CRUD complet**, un **ModelViewSet + DefaultRouter** est le plus direct. **Lis** un endpoint existant pour le style.

## ⛔ Règles d'or
1. **Model d'abord, migration ensuite** : ajouter la classe dans `models/__init__.py`, puis **`python manage.py makemigrations`** génère la migration (chaînée à la précédente), appliquée par **`python manage.py migrate`**. Le launcher (`.cadriciel/bin/run/backend.js`) lance `migrate` au démarrage — mais **génère la migration toi-même** (`makemigrations`), elle n'est pas auto-créée.
2. **Utilisateur courant** (claims JWT décodés par `CustomJWTAuthentication`) : `request.user.get('email')`, `request.user.get('sub')` (orion_id), `request.user.get('realm_access', {}).get('roles', [])`.
3. **Scoping propriétaire** : FK `owner -> User`, `get_queryset()` filtre `filter(owner__email=request.user.get('email'))`, `perform_create()` assigne l'owner courant.
4. **Permissions** : `permission_classes = [IsAuthenticated]` (mode keycloak) ; `SwaggerOrIsAuthenticated` pour laisser Swagger introspecter.
5. Rôles (`GUEST`, `CONTRIBUTEUR`, `GESTIONNAIRE`, `ANALYSTE`, `ADMIN`) et comptes administrateurs seedés par la migration `0001_initial.py` (idempotent, par nom). **C'est la seule donnée que `migrate` écrit** : les données métier arrivent par l'import, jamais par une migration.

## Ajouter une entité CRUD — ordre OBLIGATOIRE
Pour une entité `<Entity>` (remplace par le nom métier réel) :
1. **Model** dans `backend/<app>/models/__init__.py` : classe Django + `class Meta: db_table = '<table>'` ; FK `owner = models.ForeignKey(User, ...)` si propriété par utilisateur.
2. **Migration** : `python manage.py makemigrations` puis `python manage.py migrate`.
3. **Serializer** dans `api/serializers.py` (`ModelSerializer`, `read_only_fields` pour `owner`/dates).
4. **ViewSet** dans `api/v1/<ressource>.py` (`ModelViewSet`, `permission_classes=[IsAuthenticated]`, `get_queryset()` scopé sur l'owner courant, `perform_create()` qui assigne l'owner).
5. **Router** dans `api/__init__.py` : `DefaultRouter().register(r'<ressource>', <Entity>ViewSet)` + `path('v1/', include(router.urls))`.

*(Calque sur les vues/serializers existants — n'invente pas la structure.)*

## Build & run
- `bun run .cadriciel/bin/run/backend.js` (venv Python 3.12, installe `requirements.txt`, `migrate`, lance Django). CRUD auto-documenté dans `/swagger/`.

## Frontend
Le projet contient un **frontend Angular file-based** (répliqué) → conventions dans **`frontend/CONVENTIONS.md`**.
