# Endpoints Values - Documentation

## Vue d'ensemble

Ce dossier contient les endpoints pour la gestion des valeurs (inputs et indicators) des bâtiments.

## Endpoints sécurisés (Authentification JWT requise)

### Récupération de valeurs

| Endpoint | Méthode | Description |
|----------|---------|-------------|
| `value_get.py` | GET | Récupère une valeur unique pour un bâtiment |
| `value_all_get.py` | GET | Récupère toutes les valeurs d'un paramètre pour un groupe |
| `value_getrow.py` | POST | Récupère plusieurs paramètres pour un bâtiment |
| `value_all_getrow.py` | GET/POST | Récupère plusieurs paramètres pour tous les bâtiments |
| `value_datas_get.py` | GET | Récupère les métadonnées (liste des inputs/indicators) |
| `value_resume.py` | POST | Récupère des statistiques sur les distributions de valeurs |

### Modification de valeurs

| Endpoint | Méthode | Description |
|----------|---------|-------------|
| `value_set.py` | POST | Définit la valeur d'un paramètre pour un bâtiment |

## Endpoints publics (Clé d'accès requise) 🆕

| Endpoint | Méthode | Description |
|----------|---------|-------------|
| `value_get_public.py` | GET | Récupère une valeur unique via clé d'accès |
| `value_all_getrow_public.py` | GET/POST | Récupère plusieurs paramètres via clé d'accès |
| `value_datas_get_public.py` | GET | Récupère les métadonnées via clé d'accès |

### Caractéristiques des endpoints publics

- ✅ **Pas d'authentification JWT** - Utilise uniquement une clé d'accès
- ✅ **Expiration automatique** - Les clés ont une durée de validité configurée
- ✅ **Suppression automatique** - Les clés expirées sont supprimées lors de la validation
- ✅ **Sécurisé** - Clés cryptographiquement sécurisées (64 caractères hex)

### Génération des clés d'accès

Les clés d'accès doivent être générées via l'endpoint sécurisé :
```bash
POST /api/v1/batgenerateaccesskeys
```

Voir la documentation complète :
- [Guide de l'API Publique](./PUBLIC_API_README.md)
- [Gestion des clés d'accès](../buildings/ACCESS_KEYS_README.md)

## Documentation complète

### Pour les développeurs

- **[PUBLIC_API_README.md](./PUBLIC_API_README.md)** - Guide complet de l'API publique
  - Exemples d'utilisation en Python, JavaScript, Curl
  - Codes d'erreur et gestion des exceptions
  - Bonnes pratiques et cas d'usage

- **[../buildings/ACCESS_KEYS_README.md](../buildings/ACCESS_KEYS_README.md)** - Gestion des clés d'accès
  - Génération de clés pour un groupe
  - Validation et révocation
  - Sécurité et maintenance

### Scripts de test

- **[test_public_api.py](../../../../../test_public_api.py)** - Tests automatisés pour l'API publique
  ```bash
  python test_public_api.py --host http://localhost:8000 --key YOUR_ACCESS_KEY
  ```

- **[test_access_keys.py](../../../../../test_access_keys.py)** - Tests de génération et validation de clés
  ```bash
  python test_access_keys.py --host http://localhost:8000 --token YOUR_JWT --group-id 1
  ```

## Comparaison Endpoints Sécurisés vs Publics

### Endpoint sécurisé (JWT)
```bash
curl "http://api.gpiv4.fr/api/v1/valueget?group_id=123&bat_id=SITE/BAT/SECT&param_name=surface" \
  -H "Authorization: Bearer YOUR_JWT_TOKEN"
```

### Endpoint public (Clé d'accès)
```bash
curl "http://api.gpiv4.fr/api/public-api/valueget?access_key=abc123...def456&param_name=surface"
```

### Différences clés

| Aspect | Endpoints sécurisés | Endpoints publics |
|--------|---------------------|-------------------|
| **Authentification** | JWT token (Keycloak) | Clé d'accès unique |
| **Autorisation** | Gestion fine par utilisateur | Liée au bâtiment |
| **Expiration** | Token JWT (30 min par défaut) | Configurable (1 an par défaut) |
| **Portée** | Multi-groupes selon permissions | Un seul groupe par clé |
| **Cas d'usage** | Applications web/mobile | IoT, intégrations tierces |
| **Révocation** | Automatique (logout) | Manuelle (suppression DB) |

## Workflow typique

### 1. Génération de clés (Admin)
```python
# Authentification JWT
headers = {"Authorization": f"Bearer {jwt_token}"}

# Génération des clés pour un groupe
response = requests.post(
    "http://api.gpiv4.fr/api/v1/batgenerateaccesskeys",
    headers=headers,
    data={"group_id": 123, "validity_days": 365}
)

# Téléchargement du CSV avec toutes les clés
with open('access_keys.csv', 'wb') as f:
    f.write(response.content)
```

### 2. Distribution des clés
```python
import csv

# Lecture du CSV
with open('access_keys.csv', 'r') as f:
    reader = csv.DictReader(f)
    for row in reader:
        building_id = f"{row['id_site']}/{row['id_batiment']}/{row['id_section']}"
        access_key = row['access_key']
        
        # Distribution aux utilisateurs/dispositifs concernés
        send_key_to_device(building_id, access_key)
```

### 3. Utilisation par le client (IoT / Tiers)
```python
# Pas besoin de JWT - juste la clé
access_key = "abc123...def456"

# Récupération des métadonnées
metadata = requests.get(
    "http://api.gpiv4.fr/api/public-api/valuedatas",
    params={"access_key": access_key}
).json()

# Récupération d'une valeur
value = requests.get(
    "http://api.gpiv4.fr/api/public-api/valueget",
    params={
        "access_key": access_key,
        "param_name": "temperature"
    }
).json()
```

### 4. Vérification de validité
```python
# Test de la clé
response = requests.get(
    "http://api.gpiv4.fr/api/public-api/valuedatas",
    params={"access_key": access_key}
)

if response.status_code == 401:
    print("Clé expirée ou invalide - renouvellement nécessaire")
    # Notifier l'administrateur
elif response.status_code == 200:
    print("Clé valide")
```

## Cas d'usage

### Capteurs IoT
- **Problème** : Dispositifs IoT ne peuvent pas gérer OAuth/JWT complexe
- **Solution** : Clé d'accès simple, longue durée de vie
- **Exemple** : Capteur de température envoyant des données toutes les heures

### Intégrations tierces
- **Problème** : Partenaires externes nécessitent un accès limité
- **Solution** : Clé d'accès par bâtiment, révocable à tout moment
- **Exemple** : Plateforme d'audit externe accédant aux données énergétiques

### Applications mobiles natives
- **Problème** : Gestion du refresh token complexe sur mobile
- **Solution** : Clé d'accès stockée localement
- **Exemple** : App consultatif pour propriétaires de bâtiments

### Export de données
- **Problème** : Partage temporaire de données avec auditeurs
- **Solution** : Génération de clés à durée limitée (30-90 jours)
- **Exemple** : Audit annuel avec accès temporaire

## Sécurité

### Recommandations

1. **Rotation régulière** : Régénérer les clés tous les 6-12 mois
2. **HTTPS obligatoire** : Ne jamais transmettre de clés en HTTP
3. **Logging** : Monitorer l'utilisation des clés pour détecter les abus
4. **Révocation rapide** : Supprimer immédiatement les clés compromises
5. **Stockage sécurisé** : Chiffrer les fichiers CSV de clés au repos

### Monitoring

```sql
-- Clés expirant bientôt
SELECT 
    group_id,
    id_site,
    id_batiment,
    expiration_date,
    EXTRACT(DAY FROM (expiration_date - NOW())) as days_remaining
FROM gpiv4.acces_key
WHERE expiration_date BETWEEN NOW() AND NOW() + INTERVAL '30 days'
ORDER BY expiration_date;

-- Statistiques d'utilisation (via logs applicatifs)
-- À implémenter selon vos besoins de monitoring
```

## Support

Pour toute question ou problème :
- Consultez la [documentation complète](./PUBLIC_API_README.md)
- Vérifiez les [exemples de code](./PUBLIC_API_README.md#exemples-dutilisation)
- Exécutez les scripts de test pour diagnostiquer les problèmes
