# API Publique - Accès par Clé

## Vue d'ensemble

Cette API publique permet d'accéder aux données de bâtiments sans authentification JWT, en utilisant uniquement une **clé d'accès** (access key). Ces endpoints sont conçus pour :

- **Intégrations tierces** : Services externes nécessitant un accès programmatique
- **Dispositifs IoT** : Capteurs et équipements connectés
- **Applications mobiles** : Applications sans gestion complète des tokens JWT
- **Audits externes** : Accès temporaire et contrôlé pour auditeurs

## Sécurité

### Authentification
- ❌ **Pas d'authentification JWT requise**
- ✅ **Clé d'accès unique par bâtiment** (64 caractères hexadécimaux)
- ✅ **Expiration automatique** configurée lors de la génération
- ✅ **Suppression automatique** des clés expirées lors de la validation

### Génération des clés
Les clés d'accès doivent être générées via l'endpoint sécurisé :
```bash
POST /api/v1/batgenerateaccesskeys
```
Voir [ACCESS_KEYS_README.md](./ACCESS_KEYS_README.md) pour plus de détails.

## Endpoints disponibles

### 1. Récupérer une valeur unique

**URL :** `GET /api/public-api/valueget`

**Description :** Récupère la valeur d'un paramètre spécifique pour le bâtiment associé à la clé.

#### Paramètres

| Paramètre | Type | Requis | Description |
|-----------|------|--------|-------------|
| `access_key` | string | ✅ Oui | Clé d'accès API (64 caractères) |
| `param_name` | string | ✅ Oui | Nom du paramètre (simplifié) |

#### Exemple

**Requête :**
```bash
curl "http://localhost:8000/api/public-api/valueget?access_key=abc123...def456&param_name=surface"
```

**Réponse (200 OK) :**
```json
{
  "value": "150.5"
}
```

**Erreurs possibles :**
```json
// Clé invalide ou expirée
{
  "error": "INVALID_OR_EXPIRED_KEY"
}

// Paramètre non trouvé
{
  "error": "PARAMETRE_INCONNU"
}

// Paramètres manquants
{
  "error": "MISSING_PARAMETERS"
}
```

---

### 2. Récupérer toutes les valeurs d'un paramètre (GET)

**URL :** `GET /api/public-api/valuegetall`

**Description :** Récupère les valeurs d'un ou plusieurs paramètres pour tous les bâtiments du groupe associé à la clé.

#### Paramètres

| Paramètre | Type | Requis | Description |
|-----------|------|--------|-------------|
| `access_key` | string | ✅ Oui | Clé d'accès API |
| `param_name` | string | ✅ Oui | Noms des paramètres séparés par des virgules |

#### Exemple

**Requête :**
```bash
curl "http://localhost:8000/api/public-api/valuegetall?access_key=abc123...def456&param_name=surface,consommation"
```

**Réponse (200 OK) :**
```json
{
  "values": [
    ["150.5", "200.0", "120.3"],  // Valeurs de 'surface'
    ["1200", "1500", "900"]       // Valeurs de 'consommation'
  ]
}
```

**Note :** Chaque sous-tableau correspond à un paramètre, dans l'ordre demandé. L'ordre des valeurs correspond à l'ordre des bâtiments retourné par `Bats.getIdsWhere([])`.

---

### 3. Récupérer toutes les valeurs de plusieurs paramètres (POST)

**URL :** `POST /api/public-api/valuegetallrow`

**Description :** Version POST pour récupérer les valeurs de multiples paramètres. Utile pour de longues listes de paramètres.

#### Body (JSON)

```json
{
  "access_key": "abc123...def456",
  "param_names": ["surface", "consommation", "type_batiment"]
}
```

#### Exemple

**Requête :**
```bash
curl -X POST "http://localhost:8000/api/public-api/valuegetallrow" \
  -H "Content-Type: application/json" \
  -d '{
    "access_key": "abc123...def456",
    "param_names": ["surface", "consommation"]
  }'
```

**Réponse (200 OK) :**
```json
{
  "values": [
    ["150.5", "200.0", "120.3"],
    ["1200", "1500", "900"]
  ]
}
```

**Erreurs possibles :**
```json
// Format JSON invalide
{
  "error": "INVALID_JSON"
}

// param_names n'est pas un tableau
{
  "error": "PARAM_NAMES_MUST_BE_ARRAY"
}
```

---

### 4. Récupérer les métadonnées (inputs/indicators)

**URL :** `GET /api/public-api/valuedatas`

**Description :** Récupère la liste des inputs et calculated values disponibles pour le groupe associé à la clé.

#### Paramètres

| Paramètre | Type | Requis | Description |
|-----------|------|--------|-------------|
| `access_key` | string | ✅ Oui | Clé d'accès API |
| `kind_id` | integer | ❌ Non | ID du type de calcul (optionnel) |

#### Exemple

**Requête :**
```bash
curl "http://localhost:8000/api/public-api/valuedatas?access_key=abc123...def456"
```

**Réponse (200 OK) :**
```json
{
  "inputs": [
    {
      "name": "surface",
      "type": "float",
      "help": "Surface habitable en m²",
      "group": "DPE"
    },
    {
      "name": "type_batiment",
      "type": "str",
      "help": "Type de bâtiment",
      "group": "DPE"
    }
  ],
  "calculated_values": [
    {
      "name": "consommation_ep",
      "type": "float"
    },
    {
      "name": "conseil",
      "type": "str"
    }
  ]
}
```

**Avec kind_id spécifique :**
```bash
curl "http://localhost:8000/api/public-api/valuedatas?access_key=abc123...def456&kind_id=5"
```

---

## Codes de statut HTTP

| Code | Description |
|------|-------------|
| 200 | Succès - Données retournées |
| 400 | Paramètres manquants ou invalides |
| 401 | Clé d'accès invalide ou expirée |
| 500 | Erreur serveur interne |

## Workflow de validation

```
┌──────────────────┐
│  Requête API     │
│  + access_key    │
└────────┬─────────┘
         │
         ▼
┌──────────────────────────────┐
│ Recherche clé dans DB        │
│ SELECT * FROM acces_key      │
│ WHERE access_key = ?         │
└────────┬─────────────────────┘
         │
         ├──► Clé non trouvée ──► 401 INVALID_OR_EXPIRED_KEY
         │
         ▼
┌──────────────────────────────┐
│ Vérification expiration      │
│ NOW() > expiration_date ?    │
└────────┬─────────────────────┘
         │
         ├──► Expirée ──► DELETE FROM acces_key ──► 401 INVALID_OR_EXPIRED_KEY
         │
         ▼
┌──────────────────────────────┐
│ Extraction des informations  │
│ - group_id                   │
│ - id_site/id_batiment/...   │
└────────┬─────────────────────┘
         │
         ▼
┌──────────────────────────────┐
│ Exécution de la requête      │
│ (accès aux données)          │
└────────┬─────────────────────┘
         │
         ▼
┌──────────────────────────────┐
│ Retour des données           │
│ (200 OK)                     │
└──────────────────────────────┘
```

## Exemples d'utilisation

### Python - Dispositif IoT

```python
import requests
import time

class BuildingSensor:
    def __init__(self, api_url, access_key):
        self.api_url = api_url
        self.access_key = access_key
        self.is_valid = self.validate_key()
    
    def validate_key(self):
        """Vérifie que la clé est valide au démarrage."""
        url = f"{self.api_url}/public-api/valuedatas"
        params = {"access_key": self.access_key}
        
        try:
            response = requests.get(url, params=params)
            return response.status_code == 200
        except:
            return False
    
    def get_current_value(self, param_name):
        """Récupère une valeur actuelle."""
        url = f"{self.api_url}/public-api/valueget"
        params = {
            "access_key": self.access_key,
            "param_name": param_name
        }
        
        response = requests.get(url, params=params)
        
        if response.status_code == 401:
            print("⚠️ Clé expirée - contactez l'administrateur")
            self.is_valid = False
            return None
        
        if response.status_code == 200:
            return response.json().get('value')
        
        return None
    
    def send_measurement(self, param_name, value):
        """Envoie une mesure (via endpoint séparé non documenté ici)."""
        # Implementation dépendante de votre API
        pass

# Utilisation
sensor = BuildingSensor(
    api_url="http://api.gpiv4.fr",
    access_key="abc123...def456"
)

if sensor.is_valid:
    while True:
        # Lecture du capteur
        temperature = sensor.read_temperature()
        
        # Envoi de la mesure
        sensor.send_measurement("temperature", temperature)
        
        time.sleep(3600)  # Toutes les heures
else:
    print("❌ Clé d'accès invalide")
```

### JavaScript - Application Web

```javascript
class BuildingDataAPI {
  constructor(apiUrl, accessKey) {
    this.apiUrl = apiUrl;
    this.accessKey = accessKey;
  }

  async getValue(paramName) {
    const url = `${this.apiUrl}/public-api/valueget`;
    const params = new URLSearchParams({
      access_key: this.accessKey,
      param_name: paramName
    });

    try {
      const response = await fetch(`${url}?${params}`);
      
      if (response.status === 401) {
        throw new Error('Clé d\'accès expirée');
      }
      
      const data = await response.json();
      return data.value;
    } catch (error) {
      console.error('Erreur:', error);
      return null;
    }
  }

  async getAllValues(paramNames) {
    const url = `${this.apiUrl}/public-api/valuegetallrow`;
    
    try {
      const response = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({
          access_key: this.accessKey,
          param_names: paramNames
        })
      });
      
      const data = await response.json();
      return data.values;
    } catch (error) {
      console.error('Erreur:', error);
      return null;
    }
  }

  async getMetadata() {
    const url = `${this.apiUrl}/public-api/valuedatas`;
    const params = new URLSearchParams({
      access_key: this.accessKey
    });

    const response = await fetch(`${url}?${params}`);
    return await response.json();
  }
}

// Utilisation
const api = new BuildingDataAPI(
  'http://api.gpiv4.fr',
  'abc123...def456'
);

// Récupérer une valeur
const surface = await api.getValue('surface');
console.log(`Surface: ${surface} m²`);

// Récupérer plusieurs paramètres
const [surfaces, consommations] = await api.getAllValues([
  'surface',
  'consommation'
]);

// Afficher les métadonnées disponibles
const metadata = await api.getMetadata();
console.log('Inputs disponibles:', metadata.inputs);
console.log('Valeurs calculées:', metadata.calculated_values);
```

### Curl - Tests rapides

```bash
#!/bin/bash

# Configuration
API_URL="http://localhost:8000/api"
ACCESS_KEY="abc123...def456"

# Test 1: Récupérer une valeur
echo "Test 1: Récupération d'une valeur"
curl -s "${API_URL}/public-api/valueget?access_key=${ACCESS_KEY}&param_name=surface" | jq

# Test 2: Récupérer toutes les valeurs
echo -e "\nTest 2: Récupération de toutes les valeurs"
curl -s "${API_URL}/public-api/valuegetall?access_key=${ACCESS_KEY}&param_name=surface,consommation" | jq

# Test 3: POST avec plusieurs paramètres
echo -e "\nTest 3: POST avec plusieurs paramètres"
curl -s -X POST "${API_URL}/public-api/valuegetallrow" \
  -H "Content-Type: application/json" \
  -d "{
    \"access_key\": \"${ACCESS_KEY}\",
    \"param_names\": [\"surface\", \"consommation\", \"type_batiment\"]
  }" | jq

# Test 4: Métadonnées
echo -e "\nTest 4: Métadonnées"
curl -s "${API_URL}/public-api/valuedatas?access_key=${ACCESS_KEY}" | jq
```

## Bonnes pratiques

### 1. Gestion des erreurs

Toujours vérifier le code de statut HTTP et gérer les clés expirées :

```python
def safe_api_call(access_key, param_name):
    response = requests.get(url, params={...})
    
    if response.status_code == 401:
        # Clé expirée - notifier l'utilisateur
        send_alert("Clé d'accès expirée - renouvellement nécessaire")
        return None
    
    if response.status_code == 200:
        return response.json()
    
    # Autre erreur
    log_error(response.text)
    return None
```

### 2. Cache local

Mettre en cache les métadonnées pour éviter des appels répétés :

```python
class CachedAPI:
    def __init__(self, access_key):
        self.access_key = access_key
        self._metadata_cache = None
        self._cache_time = None
    
    def get_metadata(self, force_refresh=False):
        now = time.time()
        
        # Cache valide pendant 1 heure
        if (not force_refresh and 
            self._metadata_cache and 
            now - self._cache_time < 3600):
            return self._metadata_cache
        
        # Récupérer de l'API
        response = requests.get(...)
        self._metadata_cache = response.json()
        self._cache_time = now
        
        return self._metadata_cache
```

### 3. Retry avec backoff

Implémenter des tentatives de reconnexion en cas d'erreur réseau :

```python
import time

def api_call_with_retry(url, params, max_retries=3):
    for attempt in range(max_retries):
        try:
            response = requests.get(url, params=params, timeout=10)
            return response
        except requests.RequestException as e:
            if attempt == max_retries - 1:
                raise
            
            wait_time = 2 ** attempt  # Backoff exponentiel: 1s, 2s, 4s
            time.sleep(wait_time)
```

## Limitations

- ⚠️ **Rate limiting** : Considérez implémenter un rate limiting côté serveur pour éviter les abus
- ⚠️ **Données sensibles** : Ne pas générer de clés pour des groupes contenant des données sensibles
- ⚠️ **Audit** : Logger tous les accès via clés pour traçabilité
- ⚠️ **Révocation** : Pas de révocation automatique - supprimer manuellement de la DB si nécessaire

## Migration depuis l'API sécurisée

| Endpoint sécurisé | Endpoint public | Changements |
|-------------------|-----------------|-------------|
| `GET /api/v1/valueget?group_id=X&bat_id=Y&param_name=Z` | `GET /api/public-api/valueget?access_key=KEY&param_name=Z` | - Remplacer JWT par access_key<br>- group_id/bat_id automatiques |
| `POST /api/v1/valuegetallrow` (JWT + group_id) | `POST /api/public-api/valuegetallrow` (access_key) | - Remplacer JWT + group_id par access_key |
| `GET /api/v1/valuedatas?group_id=X` | `GET /api/public-api/valuedatas?access_key=KEY` | - Remplacer JWT + group_id par access_key |

## Support

Pour générer de nouvelles clés d'accès ou signaler un problème :
- [Documentation de génération de clés](./ACCESS_KEYS_README.md)
- [Guide général de l'API](../README.md)
