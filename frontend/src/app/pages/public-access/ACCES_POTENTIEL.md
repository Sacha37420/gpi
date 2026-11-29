# Accès aux Valeurs Réelles et Potentielles via Clé d'Accès

## 📌 Problématique

Les composants publics doivent répliquer le comportement des composants originaux qui affichent **deux versions** d'un bâtiment :
- **Valeurs réelles** : Les données actuelles du bâtiment (triplet normal : `site/bat/sect`)
- **Valeurs potentielles** : Les données après optimisation (triplet POT : `site_POT/bat_POT/sect_POT`)

**Contrainte** : Une seule clé d'accès doit permettre d'accéder aux deux versions.

## ✅ Solution Implémentée

### Architecture

Au lieu de créer **deux clés** (une pour le réel, une pour le POT), on a opté pour une **réponse enrichie** côté backend :

```
Clé d'accès → Backend détecte automatiquement le POT → Retourne {real + potential}
```

### Endpoint Backend Modifié

**`GET /api/public-api/valuebuildingvalues?access_key={key}&param_names={params}`**

#### Comportement

1. **Valide la clé** et extrait le triplet (id_site, id_batiment, id_section)
2. **Récupère les valeurs réelles** avec `Bats.getValueForId(bat_id)`
3. **Essaie de récupérer les valeurs potentielles** avec `Bats.getValueForId(bat_id_pot)` (suffixe `_POT` ajouté)
4. **Retourne les deux ensembles** si le POT existe

#### Format de Réponse

```json
{
  "real_values": {
    "param1": "valeur1",
    "param2": 42,
    ...
  },
  "potential_values": {
    "param1": "valeur1_optimisée",
    "param2": 50,
    ...
  },
  "has_potential": true
}
```

Si le bâtiment n'a pas de version potentielle :

```json
{
  "real_values": { ... },
  "potential_values": null,
  "has_potential": false
}
```

### Service Frontend

**Interface `BuildingValuesResponse`** ([public-api.service.ts](d:\gitlab\gpiv4\frontend\app\services\public-api.service.ts#L11))

```typescript
export interface BuildingValuesResponse {
  real_values: { [key: string]: string | number | null };
  potential_values: { [key: string]: string | number | null } | null;
  has_potential: boolean;
}
```

**Méthode `getBuildingValues()`** retourne maintenant ce format enrichi.

**Méthode `getMetadataAndValues()`** retourne :

```typescript
{
  metadata: ParameterMetadata[],
  real_values: {...},
  potential_values: {...} | null,
  has_potential: boolean
}
```

### Composants Publics Adaptés

#### 1. Site Form Public ([site_form_public.component.ts](d:\gitlab\gpiv4\frontend\app\pages\public-access\site-form\site_form_public.component.ts))

**Nouvelles propriétés** :

```typescript
siteFormData: {[paramName: string]: any} = {};              // Valeurs réelles
siteFormDataPot: {[paramName: string]: any} = {};           // Valeurs potentielles
siteFormDataPlaceholders: {[paramName: string]: any} = {};  // Placeholders réels
siteFormDataPotPlaceholders: {[paramName: string]: any} = {};  // Placeholders POT
hasPotential: boolean = false;                               // Flag POT disponible
```

**Chargement des données** :

```typescript
const result = await this.publicApiService.getMetadataAndValues(this.accessKey).toPromise();
this.siteFormData = result.real_values;
this.hasPotential = result.has_potential;
if (result.has_potential && result.potential_values) {
    this.siteFormDataPot = result.potential_values;
}
```

#### 2. Singular Analyse Public ([singular_analyse_public.component.ts](d:\gitlab\gpiv4\frontend\app\pages\public-access\singular-analyse\singular_analyse_public.component.ts))

**Récupération des valeurs réelles** :

```typescript
private async getParameterValues(paramNames: string[]): Promise<{...}> {
    const result = await this.publicApiService.getBuildingValues(this.accessKey, paramNames).toPromise();
    // Utilise result.real_values
}
```

**Récupération des valeurs potentielles** :

```typescript
private async getPotentialData(): Promise<{...} | null> {
    const result = await this.publicApiService.getBuildingValues(this.accessKey, this.availableParameters).toPromise();
    if (!result.has_potential) return null;
    // Utilise result.potential_values
}
```

**Graphique radar** affiche maintenant les deux courbes si le potentiel existe :
- Courbe bleue : Valeurs réelles
- Courbe rose pointillée : Valeurs potentielles

## 🔍 Avantages de cette Approche

### ✅ Simplicité pour l'Utilisateur Final
- **Une seule clé** à gérer par bâtiment
- Pas de confusion entre clé réelle vs clé potentielle
- Fichier CSV généré avec une seule URL par bâtiment

### ✅ Performance
- **Un seul appel API** pour récupérer les deux ensembles de valeurs
- Réduction du nombre de requêtes HTTP
- Pas de logique complexe côté frontend

### ✅ Rétrocompatibilité
- Si un bâtiment n'a pas de POT, le système fonctionne normalement
- `has_potential: false` et `potential_values: null`
- Les anciens composants peuvent ignorer les champs POT

### ✅ Cohérence avec les Composants Authentifiés
- Comportement identique : affichage réel vs potentiel
- Même logique métier
- Expérience utilisateur cohérente

## 📋 Checklist d'Implémentation

- [x] Backend : Modifier `value_building_values_public.py`
  - [x] Ajouter construction du `bat_id_pot` avec suffixe `_POT`
  - [x] Essayer de récupérer les valeurs POT avec gestion d'exception
  - [x] Retourner structure `{real_values, potential_values, has_potential}`
  - [x] Mettre à jour Swagger schema

- [x] Frontend Service : Modifier `public-api.service.ts`
  - [x] Créer interface `BuildingValuesResponse`
  - [x] Adapter `getBuildingValues()` pour retourner le nouveau type
  - [x] Adapter `getMetadataAndValues()` pour retourner les 4 champs

- [x] Composant Site Form : Modifier `site_form_public.component.ts`
  - [x] Ajouter propriétés `siteFormDataPot`, `hasPotential`
  - [x] Charger les valeurs POT dans `loadMetadataAndValues()`
  - [x] Template : Afficher les valeurs POT si `hasPotential === true`

- [x] Composant Analyse : Modifier `singular_analyse_public.component.ts`
  - [x] Adapter `getParameterValues()` pour utiliser `real_values`
  - [x] Adapter `getPotentialData()` pour utiliser `potential_values`
  - [x] Adapter `getAdminData()`, `getAdviceData()`, `getAlertData()`
  - [x] Vérifier génération graphique avec les deux courbes

## 🧪 Tests à Effectuer

1. **Bâtiment avec POT** :
   ```
   1. Générer une clé pour un bâtiment ayant des données POT
   2. Ouvrir /public-access/site-form/{key}
   3. Vérifier que hasPotential = true
   4. Vérifier que les champs affichent les valeurs réelles et POT
   5. Ouvrir /public-access/analyse/{key}
   6. Vérifier que le graphique affiche deux courbes (réel + potentiel)
   ```

2. **Bâtiment sans POT** :
   ```
   1. Générer une clé pour un bâtiment SANS données POT
   2. Ouvrir /public-access/site-form/{key}
   3. Vérifier que hasPotential = false
   4. Vérifier que seules les valeurs réelles s'affichent
   5. Ouvrir /public-access/analyse/{key}
   6. Vérifier que le graphique affiche une seule courbe (réel)
   ```

3. **Performance** :
   ```
   1. Ouvrir DevTools Network
   2. Charger une page publique
   3. Vérifier qu'un seul appel à valuebuildingvalues est effectué
   4. Vérifier que la réponse contient real_values + potential_values
   ```

## 🔐 Sécurité

- ✅ Endpoint public **sans JWT** (`@authentication_classes([])`)
- ✅ Validation de la clé avec **vérification d'expiration**
- ✅ Accès limité au **triplet associé à la clé uniquement**
- ✅ Aucune possibilité d'accéder aux données d'autres bâtiments
- ✅ Pas d'injection SQL (utilisation de `Bats.getValueForId()` avec paramètres sécurisés)

## 📚 Fichiers Modifiés

Backend :
- `backend/gpiv4/api/v1/endpoints/values/value_building_values_public.py`
- `backend/gpiv4/api/__init__.py` (import + route)

Frontend :
- `frontend/app/services/public-api.service.ts`
- `frontend/app/pages/public-access/site-form/site_form_public.component.ts`
- `frontend/app/pages/public-access/singular-analyse/singular_analyse_public.component.ts`

## 🎯 Résultat Final

**Une seule clé d'accès permet désormais** :
- ✅ Consulter les données réelles du bâtiment
- ✅ Consulter les données potentielles (si disponibles)
- ✅ Comparer visuellement dans les graphiques
- ✅ Afficher les conseils et alertes des deux versions

**Sans nécessiter** :
- ❌ Deux clés différentes
- ❌ Deux URLs différentes
- ❌ Logique complexe de gestion de clés
