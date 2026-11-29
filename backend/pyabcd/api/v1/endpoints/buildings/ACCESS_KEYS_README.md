# API de Gestion des Clés d'Accès aux Bâtiments

## Vue d'ensemble

Ce module fournit deux endpoints pour la gestion sécurisée des clés d'accès API pour les bâtiments d'un groupe :

1. **Génération de clés** : Crée des clés d'accès uniques pour tous les bâtiments d'un groupe
2. **Validation de clés** : Vérifie la validité d'une clé et retourne les informations associées

## Base de données

### Table `acces_key`

```sql
CREATE TABLE gpiv4.acces_key (
    id SERIAL PRIMARY KEY,
    group_id INTEGER NOT NULL,
    id_site VARCHAR(255) NOT NULL,
    id_batiment VARCHAR(255) NOT NULL,
    id_section VARCHAR(255) NOT NULL,
    access_key VARCHAR(255) NOT NULL UNIQUE,
    expiration_date TIMESTAMP NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT unique_building_access UNIQUE (group_id, id_site, id_batiment, id_section)
);
```

**Contraintes :**
- Une seule clé active par bâtiment (triplet id_site/id_batiment/id_section dans un groupe)
- Les clés sont uniques globalement
- Index optimisés pour les recherches par group_id, access_key, triplet et expiration_date

## Endpoints

### 1. Génération de clés d'accès

**URL :** `POST /api/v1/batgenerateaccesskeys`

**Description :** Génère des clés d'accès pour tous les bâtiments d'un groupe avec une durée de validité configurable.

#### Paramètres

| Paramètre | Type | Requis | Défaut | Description |
|-----------|------|--------|--------|-------------|
| `group_id` | integer | ✅ Oui | - | ID du groupe pour lequel générer les clés |
| `validity_days` | integer | ❌ Non | 365 | Durée de validité en jours (1 an par défaut) |

#### Réponse

**Type :** Fichier CSV téléchargeable

**Format du CSV :**
```csv
id_site,id_batiment,id_section,access_key,expiration_date,created_at
SITE001,BAT001,SECT001,abc123...def456,2027-03-07 14:30:00,2026-03-07 14:30:00
SITE001,BAT002,SECT001,789ghi...jkl012,2027-03-07 14:30:00,2026-03-07 14:30:00
...
```

**Nom du fichier :** `access_keys_group_{group_id}_{timestamp}.csv`

#### Exemple d'utilisation

**cURL :**
```bash
curl -X POST "http://localhost:8000/api/v1/batgenerateaccesskeys" \
  -H "Authorization: Bearer YOUR_JWT_TOKEN" \
  -F "group_id=123" \
  -F "validity_days=730" \
  -o access_keys.csv
```

**Python :**
```python
import requests

url = "http://localhost:8000/api/v1/batgenerateaccesskeys"
headers = {"Authorization": "Bearer YOUR_JWT_TOKEN"}
data = {
    "group_id": 123,
    "validity_days": 730  # 2 ans
}

response = requests.post(url, headers=headers, data=data)

if response.status_code == 200:
    with open('access_keys.csv', 'wb') as f:
        f.write(response.content)
    print("Clés générées avec succès !")
else:
    print(f"Erreur : {response.json()}")
```

**TypeScript/Angular :**
```typescript
generateAccessKeys(groupId: number, validityDays: number = 365): Observable<Blob> {
  const formData = new FormData();
  formData.append('group_id', groupId.toString());
  formData.append('validity_days', validityDays.toString());
  
  return this.http.post(
    `${this.apiUrl}/batgenerateaccesskeys`,
    formData,
    { responseType: 'blob' }
  );
}

// Utilisation dans un composant
downloadAccessKeys(): void {
  this.batService.generateAccessKeys(this.groupId, 365).subscribe(blob => {
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `access_keys_${new Date().getTime()}.csv`;
    a.click();
    window.URL.revokeObjectURL(url);
  });
}
```

#### Codes de statut

| Code | Description |
|------|-------------|
| 200 | Clés générées avec succès - fichier CSV retourné |
| 400 | `MISSING_GROUP_ID` - Paramètre group_id manquant |
| 400 | `INVALID_GROUP_ID` - group_id invalide |
| 400 | `GROUPE_INCONNU` - Groupe non trouvé |
| 400 | `AUCUN_BATIMENT_DANS_LE_GROUPE` - Pas de bâtiments dans le groupe |
| 401 | `Utilisateur non autorisé` - Pas de permissions sur le groupe |
| 500 | `AUCUNE_CLE_GENEREE` - Erreur lors de la génération |
| 500 | Erreur inattendue avec message détaillé |

#### Comportement

1. **Génération de clés** : Utilise `secrets.token_hex(32)` pour créer des clés de 64 caractères hexadécimaux
2. **Unicité** : La contrainte `unique_building_access` garantit qu'un bâtiment ne peut avoir qu'une clé active
3. **Stockage** : Les clés sont enregistrées dans la table `acces_key` avec leur date d'expiration
4. **Export** : Toutes les clés générées sont exportées dans un fichier CSV téléchargeable

#### Sécurité

- ✅ **Authentification requise** : JWT token obligatoire
- ✅ **Autorisation** : Vérifie que l'utilisateur a accès au groupe via `autorization()`
- ✅ **Clés cryptographiquement sécurisées** : Module `secrets` pour génération aléatoire forte
- ✅ **Expiration configurable** : Limitation dans le temps de la validité des clés

---

### 2. Validation de clé d'accès

**URL :** `POST /api/v1/batvalidateaccesskey`

**Description :** Valide une clé d'accès et retourne les informations du bâtiment associé.

#### Paramètres

| Paramètre | Type | Requis | Description |
|-----------|------|--------|-------------|
| `access_key` | string | ✅ Oui | Clé d'accès à valider (64 caractères hex) |

#### Réponse

**Type :** JSON

**Clé valide (200 OK) :**
```json
{
  "valid": true,
  "group_id": 123,
  "id_site": "SITE001",
  "id_batiment": "BAT001",
  "id_section": "SECT001",
  "expiration_date": "2027-03-07T14:30:00",
  "created_at": "2026-03-07T14:30:00"
}
```

**Clé invalide (401 Unauthorized) :**
```json
{
  "valid": false,
  "error": "KEY_NOT_FOUND"
}
```

**Clé expirée (401 Unauthorized) :**
```json
{
  "valid": false,
  "error": "KEY_EXPIRED",
  "expiration_date": "2026-01-15T10:00:00"
}
```

#### Exemple d'utilisation

**cURL :**
```bash
curl -X POST "http://localhost:8000/api/v1/batvalidateaccesskey" \
  -F "access_key=abc123def456..."
```

**Python :**
```python
import requests

url = "http://localhost:8000/api/v1/batvalidateaccesskey"
data = {"access_key": "abc123def456..."}

response = requests.post(url, data=data)
result = response.json()

if result.get('valid'):
    print(f"Accès autorisé pour le bâtiment {result['id_batiment']}")
    print(f"Site: {result['id_site']}, Section: {result['id_section']}")
else:
    print(f"Accès refusé : {result.get('error')}")
```

**TypeScript/Angular :**
```typescript
validateAccessKey(accessKey: string): Observable<AccessKeyValidation> {
  const formData = new FormData();
  formData.append('access_key', accessKey);
  
  return this.http.post<AccessKeyValidation>(
    `${this.apiUrl}/batvalidateaccesskey`,
    formData
  );
}

// Interface
interface AccessKeyValidation {
  valid: boolean;
  group_id?: number;
  id_site?: string;
  id_batiment?: string;
  id_section?: string;
  expiration_date?: string;
  created_at?: string;
  error?: string;
}

// Utilisation avec guard
canActivate(route: ActivatedRouteSnapshot): Observable<boolean> {
  const accessKey = route.queryParams['key'];
  
  return this.batService.validateAccessKey(accessKey).pipe(
    map(result => result.valid),
    catchError(() => of(false))
  );
}
```

#### Codes de statut

| Code | Description |
|------|-------------|
| 200 | Clé valide - informations retournées |
| 400 | `MISSING_ACCESS_KEY` - Paramètre manquant |
| 401 | `KEY_NOT_FOUND` - Clé inexistante en base |
| 401 | `KEY_EXPIRED` - Clé expirée |
| 500 | `INVALID_EXPIRATION_FORMAT` - Format de date invalide |
| 500 | Erreur inattendue avec message détaillé |

#### Vérifications effectuées

1. **Existence** : La clé existe dans la table `acces_key`
2. **Expiration** : La date d'expiration n'est pas dépassée
3. **Intégrité** : Les données associées sont valides

---

## Cas d'usage

### 1. Accès API externe

Permettre à des services tiers d'accéder aux données d'un bâtiment spécifique via une clé temporaire.

```python
# Service externe
def get_building_data(access_key):
    # Validation de la clé
    validation = validate_key(access_key)
    
    if not validation['valid']:
        raise PermissionError("Invalid access key")
    
    # Récupération des données du bâtiment
    building_data = get_building(
        validation['id_site'],
        validation['id_batiment'],
        validation['id_section']
    )
    
    return building_data
```

### 2. Partage temporaire de données

Générer des clés à durée limitée pour partager des données avec des partenaires.

```python
# Génération de clés temporaires (30 jours)
access_keys = generate_keys(group_id=123, validity_days=30)

# Envoi par email aux partenaires
for partner in partners:
    send_email(
        to=partner.email,
        subject="Accès temporaire aux données",
        body=f"Votre clé d'accès : {access_keys[partner.building_id]}"
    )
```

### 3. Intégration IoT

Fournir des clés aux dispositifs IoT pour l'envoi de données de consommation.

```typescript
// Configuration du capteur IoT
const iotConfig = {
  apiUrl: "https://api.gpiv4.fr",
  accessKey: "abc123def456...",
  sendInterval: 3600000 // 1 heure
};

// Le capteur valide sa clé avant chaque envoi
async function sendData(data: SensorData): Promise<void> {
  const validation = await validateKey(iotConfig.accessKey);
  
  if (!validation.valid) {
    throw new Error("Access key expired - please renew");
  }
  
  await sendConsumptionData(data, iotConfig.accessKey);
}
```

### 4. Export de données pour audit

Générer des clés d'accès pour les auditeurs avec expiration automatique.

```python
# Génération de clés pour audit (90 jours)
audit_keys = generate_keys(group_id=456, validity_days=90)

# Export vers un fichier sécurisé
export_to_encrypted_file(audit_keys, password="audit2026")

# Les auditeurs utilisent ces clés pour accéder aux données
```

## Migration de la base de données

Pour appliquer la migration et créer la table `acces_key` :

```bash
# Avec Flyway
flyway migrate

# Ou avec Docker
docker-compose run flyway migrate
```

La migration `V0002__Create_Access_Key_Table.sql` crée :
- La table `acces_key` avec toutes les colonnes nécessaires
- Les index optimisés pour les recherches
- Les contraintes d'unicité pour éviter les doublons
- Les commentaires de documentation

## Maintenance

### Nettoyage des clés expirées

```sql
-- Supprimer les clés expirées de plus de 30 jours
DELETE FROM gpiv4.acces_key
WHERE expiration_date < NOW() - INTERVAL '30 days';
```

### Statistiques d'utilisation

```sql
-- Nombre de clés par groupe
SELECT group_id, COUNT(*) as nb_keys
FROM gpiv4.acces_key
GROUP BY group_id;

-- Clés expirant bientôt (7 jours)
SELECT *
FROM gpiv4.acces_key
WHERE expiration_date BETWEEN NOW() AND NOW() + INTERVAL '7 days'
ORDER BY expiration_date;
```

## Tests

### Test de génération

```bash
curl -X POST "http://localhost:8000/api/v1/batgenerateaccesskeys" \
  -H "Authorization: Bearer YOUR_JWT" \
  -F "group_id=1" \
  -F "validity_days=7" \
  -o test_keys.csv
```

### Test de validation

```bash
# Extraire une clé du CSV
KEY=$(head -2 test_keys.csv | tail -1 | cut -d',' -f4)

# Valider la clé
curl -X POST "http://localhost:8000/api/v1/batvalidateaccesskey" \
  -F "access_key=$KEY"
```

## Sécurité et bonnes pratiques

1. ✅ **Rotation régulière** : Régénérer les clés périodiquement
2. ✅ **Durée minimale** : Ne pas créer de clés avec validité > 1 an sans raison
3. ✅ **Logs d'accès** : Monitorer l'utilisation des clés via les logs applicatifs
4. ✅ **Révocation** : Supprimer manuellement les clés compromises de la table
5. ✅ **HTTPS obligatoire** : Ne jamais transmettre les clés en HTTP non sécurisé
6. ✅ **Stockage sécurisé** : Les fichiers CSV doivent être chiffrés au repos

## Support

Pour plus d'informations, consultez :
- [Documentation générale de l'API](../README.md)
- [Guide de gestion des bâtiments](./README.md)
- [Documentation de la base de données](../../../../db/README.md)
