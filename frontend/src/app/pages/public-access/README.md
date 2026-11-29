# Pages Publiques avec Accès par Clé

Ce module fournit des pages publiques accessibles via des clés d'accès cryptographiques, permettant la consultation de données de bâtiments **sans authentification JWT/Keycloak**.

## 📋 Vue d'ensemble

### Objectif
Permettre à des utilisateurs externes (partenaires, IoT, clients) d'accéder à des données spécifiques de bâtiments via un simple lien contenant une clé d'accès, sans nécessiter de compte utilisateur ou de connexion Keycloak.

### Architecture
```
frontend/app/pages/public-access/
├── routes.ts                                    # Routes publiques (sans AuthGuard)
├── site-form/
│   ├── site_form_public.component.ts           # Formulaire en lecture seule
│   ├── site_form_public.component.html
│   └── site_form_public.component.scss
└── singular-analyse/
    ├── singular_analyse_public.component.ts    # Analyse avec radar chart
    ├── singular_analyse_public.component.html
    └── singular_analyse_public.component.scss

frontend/app/services/
└── public-api.service.ts                        # Service pour appeler les endpoints publics
```

## 🔑 Système de Clés d'Accès

### Génération des Clés
Les clés d'accès sont générées côté backend via l'endpoint sécurisé (nécessite JWT admin):

```bash
POST /api/v1/batgenerateaccesskeys
Authorization: Bearer {JWT_TOKEN}
Content-Type: application/json

{
  "group_id": 1,
  "validity_days": 30
}
```

**Réponse**: Fichier CSV avec les triplets (id_site, id_batiment, id_section) et leurs clés d'accès.

### Format de Clé
- **Longueur**: 64 caractères hexadécimaux
- **Algorithme**: `secrets.token_hex(32)` (cryptographiquement sécurisé)
- **Unicité**: Garantie par contrainte UNIQUE en base de données
- **Expiration**: Configurable lors de la génération (par défaut 30 jours)

### Validation de Clé
```bash
GET /api/v1/batvalidateaccesskey?access_key={KEY}

# Réponse
{
  "group_id": 1,
  "id_site": "SITE001",
  "id_batiment": "BAT001",
  "id_section": "SECT001",
  "established_at": "2024-01-15T10:00:00Z",
  "expiration_date": "2024-02-14T10:00:00Z"
}
```

**Note**: Les clés expirées sont automatiquement supprimées lors de la validation.

## 🌐 Routes Publiques

### 1. Formulaire Site (Lecture Seule)
**URL**: `/public-access/site-form/{ACCESS_KEY}`

**Exemple**:
```
https://gpiv4.example.com/public-access/site-form/a3b5c7d9e1f2a4b6c8d0e2f4a6b8c0d2e4f6a8b0c2d4e6f8a0b2c4d6e8f0a2b4
```

**Fonctionnalités**:
- ✅ Affichage de tous les champs du bâtiment (organisés par groupes)
- ✅ Photos du bâtiment (si disponibles)
- ✅ Champs de cotation dépliables
- ✅ Export JSON des données
- ✅ Interface responsive
- ✅ Saisie des valeurs réelles et potentielles, enregistrée au blur et suivie
  du même recalcul des indicateurs que le formulaire authentifié
- ✅ Choix de la méthode de calcul parmi celles du groupe
- ❌ Pas de sélection du groupe ni du triplet (fixés par la clé)
- ❌ Identifiants du triplet non modifiables (masqués, 403 côté backend)

### 2. Analyse du Bâtiment
**URL**: `/public-access/analyse/{ACCESS_KEY}`

**Exemple**:
```
https://gpiv4.example.com/public-access/analyse/a3b5c7d9e1f2a4b6c8d0e2f4a6b8c0d2e4f6a8b0c2d4e6f8a0b2c4d6e8f0a2b4
```

**Fonctionnalités**:
- ✅ Données administratives du bâtiment
- ✅ Graphique radar (Plotly) comparant valeurs réelles vs potentielles
- ✅ Liste des paramètres analysés avec leurs valeurs
- ✅ Conseils d'amélioration personnalisés
- ✅ Alertes de performance
- ✅ Photo du bâtiment
- ❌ Pas de filtres (données du bâtiment uniquement)
- ❌ Pas de comparaison multi-bâtiments

## 🔧 Service PublicApiService

### Méthodes Disponibles

#### Validation de Clé
```typescript
validateAccessKey(accessKey: string): Observable<AccessKeyInfo>
```

#### Récupération de Valeurs
```typescript
// Une seule valeur
getValue(accessKey: string, parameterName: string): Observable<string | number | null>

// Plusieurs valeurs (GET)
getMultipleValuesGet(accessKey: string, parameterNames: string[]): Observable<{ [key: string]: string | number | null }>

// Plusieurs valeurs (POST) - recommandé pour >50 paramètres
getMultipleValuesPost(accessKey: string, parameterNames: string[]): Observable<{ [key: string]: string | number | null }>
```

#### Métadonnées
```typescript
// Toutes les métadonnées
getParametersMetadata(accessKey: string): Observable<ParameterMetadata[]>

// Métadonnées + Valeurs (optimisé)
getMetadataAndValues(accessKey: string): Observable<{ metadata: ParameterMetadata[], values: { [key: string]: string | number | null } }>

// Par groupe
getParametersByGroup(accessKey: string, groupName: string): Observable<ParameterMetadata[]>

// Regroupées
getParametersGrouped(accessKey: string): Observable<{ [group: string]: ParameterMetadata[] }>
```

### Exemple d'Utilisation

```typescript
import { PublicApiService } from '../services/public-api.service';

constructor(private publicApiService: PublicApiService) {}

async loadBuildingData(accessKey: string) {
  try {
    // Valider la clé
    const keyInfo = await this.publicApiService.validateAccessKey(accessKey).toPromise();
    console.log('Bâtiment:', keyInfo.id_batiment);
    
    // Charger métadonnées et valeurs
    const result = await this.publicApiService.getMetadataAndValues(accessKey).toPromise();
    
    console.log('Nombre de paramètres:', result.metadata.length);
    console.log('Valeurs:', result.values);
    
  } catch (error) {
    console.error('Clé invalide ou expirée:', error);
  }
}
```

## 🔒 Sécurité

### Restrictions Appliquées

1. **Pas d'AuthGuard**: Les routes publiques n'ont pas de `canActivate: [AuthGuard]`
2. **Pas de JWT requis**: Les endpoints publics utilisent `@authentication_classes([])`
3. **Accès limité au bâtiment**: Une clé donne accès à UN SEUL triplet (site/bat/sect)
4. **kind_id borné**: seules les méthodes du groupe sont proposées
5. **Écriture sans rôle**: quiconque détient la clé peut saisir des valeurs sur
   ce bâtiment et son potentiel ; le triplet d'identifiants reste interdit
6. **Expiration automatique**: Les clés expirées sont supprimées lors de la validation
7. **Pas de filtres personnalisés**: Impossible de modifier les filtres ou de faire des requêtes croisées

### Bonnes Pratiques

#### ✅ À Faire
- Générer des clés avec une durée de validité limitée (7-30 jours)
- Régénérer les clés périodiquement pour les accès permanents
- Monitorer les accès via les logs backend
- Partager les liens par canaux sécurisés (email, portail, etc.)
- Inclure une date d'expiration visible dans l'interface utilisateur

#### ❌ À Éviter
- Ne **JAMAIS** publier les clés dans des fichiers publics (HTML, JavaScript, GitHub)
- Ne pas partager une même clé à de multiples utilisateurs non-identifiés
- Ne pas générer de clés avec des durées supérieures à 90 jours
- Ne pas hardcoder les clés dans le code frontend

## 📊 Endpoints Backend Utilisés

### Validation
```
GET /api/v1/batvalidateaccesskey?access_key={KEY}
```

### Données
```
POST /api/public-api/valuebuildingvalues?access_key={KEY}
     Body: { param_names: [...], prioritize_indicators: bool }
     → { real_values, potential_values, has_potential }
GET  /api/public-api/valuebuildingvalues?access_key={KEY}&param_names=a,b
     (quelques noms seulement : la ligne de requête est bornée par gunicorn)
POST /api/public-api/valueset?access_key={KEY}
     Body: { param_name, value, target: 'real'|'potential', recalculate: bool }
```

### Métadonnées
```
GET /api/public-api/valuedatas?access_key={KEY}[&kind_id={ID}]
```

Les trois endpoints vivent dans `backend/pyabcd/api/v1/endpoints/values/`
(`value_building_values_public.py`, `value_set_public.py`,
`value_datas_get_public.py`). Lecture et écriture désignent l'enregistrement
par `get_bat_id_from_key` (`Utils/access_key_decorator.py`), pour le réel comme
pour le potentiel.

## 🎯 Cas d'Usage

### 1. Partage avec un Partenaire
**Scénario**: Un architecte externe a besoin de consulter les données d'un bâtiment pour une étude.

**Processus**:
1. Administrateur génère une clé avec validité de 30 jours
2. Administrateur envoie le lien par email: `/public-access/site-form/{KEY}`
3. L'architecte ouvre le lien et consulte les données
4. Il exporte les données en JSON pour son rapport
5. Après 30 jours, le lien expire automatiquement

### 2. Intégration IoT
**Scénario**: Un capteur IoT doit publier ses valeurs et visualiser l'analyse.

**Processus**:
1. Dispositif IoT stocke la clé d'accès en mémoire sécurisée
2. À chaque cycle, il appelle `/api/public-api/valueget` pour récupérer les seuils
3. Il peut consulter l'analyse via `/public-access/analyse/{KEY}` (affichage sur écran)
4. Pas besoin de gérer OAuth/JWT (trop complexe pour IoT)

### 3. Portail Client
**Scénario**: Un client final souhaite voir ses données sans créer de compte.

**Processus**:
1. Administrateur génère une clé permanente (90 jours, renouvelée automatiquement)
2. Le lien est intégré dans le portail client (iframe ou redirect)
3. Le client accède à ses données en un clic
4. Aucune gestion de mot de passe ou 2FA nécessaire

## 🛠️ Développement

### Ajouter une Nouvelle Page Publique

1. **Créer le composant**:
```bash
mkdir -p frontend/app/pages/public-access/ma-page
touch frontend/app/pages/public-access/ma-page/ma_page_public.component.{ts,html,scss}
```

2. **Implémenter le composant**:
```typescript
import { Component, OnInit } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { PublicApiService } from '../../../services/public-api.service';

@Component({
    standalone: true,
    imports: [CommonModule, FormsModule],
    templateUrl: './ma_page_public.component.html',
    styleUrls: ['./ma_page_public.component.scss']
})
export class MaPagePublicComponent implements OnInit {
    accessKey: string = '';
    
    constructor(
        private route: ActivatedRoute,
        private publicApiService: PublicApiService
    ) {}
    
    ngOnInit() {
        this.accessKey = this.route.snapshot.params['accessKey'];
        // Valider et charger les données...
    }
}
```

3. **Ajouter la route** dans `frontend/app/pages/public-access/routes.ts`:
```typescript
{
  path: 'ma-page/:accessKey',
  loadComponent: () => import('./ma-page/ma_page_public.component').then(m => m.MaPagePublicComponent),
  data: { title: 'Ma Page - Accès Public' }
}
```

4. **Limites à respecter**:
- ✅ Utiliser `PublicApiService` uniquement
- ✅ Récupérer `accessKey` depuis les paramètres de route
- ✅ Valider la clé au chargement (`validateAccessKey()`)
- ❌ NE PAS utiliser `BatService` ou `BuildingApiService` (requièrent JWT)
- ❌ NE PAS permettre de modifier `group_id` ou `kind_id`
- ❌ NE PAS permettre de filtres personnalisés

## 🔍 Monitoring et Logs

### Vérifier les Clés Actives
```sql
-- Clés actives (non expirées)
SELECT id, group_id, id_site, id_batiment, id_section, expiration_date
FROM acces_key
WHERE expiration_date > NOW()
ORDER BY expiration_date DESC;

-- Clés utilisées récemment (si audit trail implémenté)
SELECT access_key, COUNT(*) as usage_count, MAX(last_access) as last_used
FROM access_key_logs
WHERE last_access > NOW() - INTERVAL '7 days'
GROUP BY access_key
ORDER BY usage_count DESC;
```

### Logs Backend
Les appels aux endpoints publics sont loggés par Django avec:
- Clé d'accès utilisée (hashée dans les logs de production)
- Endpoint appelé
- Timestamp
- IP source (si proxy configuré)

**Exemple de log**:
```
[2024-01-15 14:30:22] INFO: Public API access - endpoint=/api/public-api/valueget - key_hash=a3b5c7d9 - ip=192.168.1.100
```

## 📚 Références

- [Documentation Backend - Endpoints Publics](../../../backend/gpiv4/api/v1/endpoints/values/PUBLIC_API_README.md)
- [Documentation Backend - Clés d'Accès](../../../backend/gpiv4/api/v1/endpoints/buildings/ACCESS_KEYS_README.md)
- [Service PublicApiService](../../services/public-api.service.ts)
- [Tests Backend](../../../backend/gpiv4/tests/test_public_api.py)

## 🚀 Déploiement

### Vérifications Avant Mise en Production

1. ✅ Migration Flyway appliquée (`V0002__Create_Access_Key_Table.sql`)
2. ✅ CORS configuré pour autoriser les domaines externes si nécessaire
3. ✅ Rate limiting activé sur les endpoints publics (recommandé: 100 req/min/IP)
4. ✅ Logs d'accès activés avec rotation automatique
5. ✅ Planification de nettoyage automatique des clés expirées (tâche cron)

### Variables d'Environnement
Aucune variable spécifique requise pour les pages publiques (utilisent la config API standard).

### Performance
- **Cache**: Les métadonnées peuvent être mises en cache côté frontend (durée de vie de la clé)
- **Optimisation**: Utiliser `getMetadataAndValues()` au lieu de multiples appels séparés
- **CDN**: Les assets statiques (CSS, JS) peuvent être servis via CDN

---

**Dernière mise à jour**: 2024-03-07  
**Versions**: Angular 17+, Django 3.2+, DRF 3.14+
