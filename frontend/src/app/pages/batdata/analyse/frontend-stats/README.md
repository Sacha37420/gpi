# Frontend Stats - Analyse statistique côté client

## Description

Ce composant effectue une analyse statistique complète des indicateurs **côté frontend**, contrairement au composant `indicators` qui utilise l'API backend `getValueResume`.

## Différences avec le composant "Indicateurs" (indicators)

| Fonctionnalité | Indicateurs (Backend) | Statistiques Frontend |
|----------------|----------------------|----------------------|
| **Calcul des stats** | Backend (Python) | Frontend (TypeScript) |
| **Récupération données** | API `getValueResume` | `MultiServiceManager.applyToSubValues()` |
| **Performance** | Rapide (calcul serveur) | Plus lent (tous les enregistrements récupérés) |
| **Scalabilité** | Bonne (optimisé backend) | Limitée (charge réseau + mémoire client) |
| **Flexibilité** | API fixe | Total contrôle côté client |
| **Use case** | Production, gros volumes | Debug, analyses ad-hoc, petits datasets |

## Architecture

### TypeScript Component

**Fichier**: `frontend-analyse.component.ts`

**Fonctionnalités clés**:

1. **Récupération par niveau de filtre**:
   ```typescript
   - Sans filtre (tous les enregistrements)
   - Avec filtre principal (recherche textuelle)
   - Avec filtre secondaire (plages numériques)
   ```

2. **Calcul statistique local**:
   ```typescript
   - Min, Max
   - Moyenne (mean)
   - Médiane (percentile 50)
   - Quartiles (Q1 = percentile 25, Q3 = percentile 75)
   - Comptages (total, valides, nulls)
   ```

3. **Visualisations Plotly**:
   - **Radar chart global**: Vue d'ensemble normalisée de tous les paramètres
   - **Boxplots individuels**: Distribution par quartiles pour chaque paramètre
   - **Camemberts de distribution**: Répartition des bâtiments par catégorie de performance

### Méthodes importantes

#### `analyzeStatistics()`
Lance l'analyse complète en 5 étapes :
1. Récupération des données sans filtre
2. Récupération avec filtre principal
3. Récupération avec filtre secondaire
4. Calcul des statistiques pour chaque niveau
5. Génération des graphiques

#### `fetchDataWithFilters()`
Récupère les données avec `MultiServiceManager` en appliquant les filtres spécifiés.

#### `calculateStatistics()`
Calcule toutes les statistiques descriptives sur un tableau de nombres.

#### `getPercentile()`
Calcule un percentile avec interpolation linéaire.

#### `categorizeValue()`
Catégorise une valeur numérique selon des critères de performance :
- **Incomplets** : valeur = -1 (données non renseignées)
- **Très bons** : valeur ≤ 1.5
- **Bons** : 1.5 < valeur ≤ 2.5
- **Mauvais** : 2.5 < valeur ≤ 3.5
- **Très mauvais** : valeur > 3.5

#### `countByCategory()`
Compte le nombre de bâtiments dans chaque catégorie de performance.

#### `createPieCharts()`
Génère les camemberts de distribution pour un paramètre donné. Crée jusqu'à 3 camemberts (un par niveau de filtre).

#### `createSinglePieChart()`
Crée un camembert individuel avec les couleurs adaptées à chaque catégorie :
- 🔘 **Incomplets** : Gris (#95a5a6)
- 🟢 **Très bons** : Vert (#27ae60)
- 🔵 **Bons** : Bleu (#3498db)
- 🟠 **Mauvais** : Orange (#f39c12)
- 🔴 **Très mauvais** : Rouge (#e74c3c)

## Template HTML

**Fichier**: `frontend-analyse.component.html`

Sections principales :
- Sélecteur groupe/kind (partagé)
- Configuration et lancement de l'analyse
- Résumé (nombre d'enregistrements par niveau de filtre)
- Graphiques Plotly (radar + boxplots)
- Tableau détaillé des statistiques

## Utilisation

### Navigation
Accès via le menu : **Bâtiments > Analyse > Statistiques Frontend**

Route : `/batdata/analyse/frontend-stats`

### Workflow typique

1. **Sélection du contexte** :
   - Choisir le groupe de travail
   - Choisir la méthode d'évaluation (kind)

2. **Paramètres disponibles** :
   - Le composant charge automatiquement les paramètres numériques
   - Affiche le nombre de paramètres analysables

3. **Application des filtres** (optionnel) :
   - Les filtres sont hérités des autres pages (Table, Map)
   - Filtre principal : recherche textuelle
   - Filtre secondaire : plages numériques

4. **Lancement de l'analyse** :
   - Cliquer sur "🔍 Lancer l'analyse frontend"
   - Progression affichée pendant le traitement
   - Attendre la fin de la récupération des données

5. **Visualisation des résultats** :
   - **Résumé** : Nombre d'enregistrements à chaque niveau
   - **Radar chart** : Comparaison visuelle globale (valeurs normalisées)
   - **Boxplots** : Distribution détaillée par paramètre (quartiles)
   - **Camemberts** : Répartition des bâtiments par catégorie de performance
   - **Tableau** : Valeurs exactes de toutes les statistiques

## Limitations

⚠️ **Performance** : Ce composant récupère **tous** les enregistrements côté client. Pour des datasets de plusieurs milliers d'enregistrements, préférer le composant "Indicateurs" (backend).

⚠️ **Mémoire** : Les données sont stockées en mémoire browser. Éviter sur des datasets très volumineux.

✅ **Avantages** : 
- Total contrôle sur les calculs
- Debugging facilité
- Indépendant de l'API backend
- Flexibilité pour ajouter de nouvelles métriques

## Cas d'usage recommandés

✅ **Bon pour** :
- Debug et validation des calculs backend
- Analyses ad-hoc sur petits datasets (< 1000 enregistrements)
- Prototypage de nouvelles métriques statistiques
- Environnements où l'API backend n'est pas disponible

❌ **À éviter pour** :
- Production avec gros volumes
- Analyses récurrentes (préférer la version backend optimisée)
- Utilisateurs avec connexion lente (trop de requêtes HTTP)

## Exemple de données

### Interface `StatisticalData`
```typescript
{
  min: 12.5,
  max: 487.3,
  mean: 156.8,
  median: 142.0,
  q1: 98.5,
  q3: 201.2,
  count: 150,        // Total d'enregistrements
  valid_count: 145,  // Avec valeur numérique valide
  null_count: 5      // Avec valeur null/undefined
}
```

### Structure `statisticsData`
```typescript
{
  "surface_habitable": {
    no_filter: { /* StatisticalData */ },
    principal_filter: { /* StatisticalData */ },
    secondaire_filter: { /* StatisticalData */ }
  },
  "conso_energie": {
    no_filter: { /* StatisticalData */ },
    principal_filter: null,  // Si pas de filtre principal
    secondaire_filter: null
  }
}
```

## Camemberts de distribution

Pour chaque paramètre analysé, des camemberts affichent la répartition des bâtiments selon leur catégorie de performance. Ces graphiques apparaissent sous chaque boxplot.

### Catégories de performance

| Catégorie | Critère | Couleur | Signification |
|-----------|---------|---------|---------------|
| **Incomplets** | valeur = -1 | 🔘 Gris | Données non renseignées ou manquantes |
| **Très bons** | valeur ≤ 1.5 | 🟢 Vert | Performance excellente |
| **Bons** | 1.5 < valeur ≤ 2.5 | 🔵 Bleu | Performance satisfaisante |
| **Mauvais** | 2.5 < valeur ≤ 3.5 | 🟠 Orange | Performance insuffisante |
| **Très mauvais** | valeur > 3.5 | 🔴 Rouge | Performance critique |

### Format des graphiques

- **Affichage** : Grid responsive (jusqu'à 3 camemberts côte à côte)
- **Informations** : Label + pourcentage sur le graphique
- **Hover** : Nombre exact de bâtiments au survol
- **Titre** : Même label que le boxplot correspondant (avec comptages)

### Exemple d'utilisation

Si un indicateur a les valeurs suivantes pour "Parc entier (150 bâtiments, 5 exclus)" :
- 10 bâtiments avec -1 (Incomplets)
- 45 bâtiments avec valeur ≤ 1.5 (Très bons)
- 60 bâtiments avec valeur entre 1.5 et 2.5 (Bons)
- 25 bâtiments avec valeur entre 2.5 et 3.5 (Mauvais)
- 10 bâtiments avec valeur > 3.5 (Très mauvais)

Le camembert affichera ces 5 catégories avec leurs proportions respectives.

## Maintenance

### Ajout d'une nouvelle métrique statistique

1. Ajouter la propriété dans l'interface `StatisticalData`
2. Calculer la métrique dans `calculateStatistics()`
3. Afficher dans le template (tableau HTML)
4. Optionnel : ajouter dans les graphiques Plotly

### Modification des graphiques

- **Radar chart** : Méthode `createRadarChart()`
- **Boxplots** : Méthode `createQuartilesChart()`
- **Camemberts** : Méthodes `createPieCharts()` et `createSinglePieChart()`

### Modification des catégories de performance

Pour changer les seuils de catégorisation, modifier la méthode `categorizeValue()` :
```typescript
private categorizeValue(value: number): string {
    if (value === -1) return 'Incomplets';
    if (value <= 1.5) return 'Très bons';     // Modifier ce seuil
    if (value <= 2.5) return 'Bons';          // Modifier ce seuil
    if (value <= 3.5) return 'Mauvais';       // Modifier ce seuil
    return 'Très mauvais';
}
```

Penser à également mettre à jour la méthode `countByCategory()` si vous ajoutez/supprimez des catégories.

---
**Version**: 1.1.0  
**Auteur**: GitHub Copilot  
**Date**: 2026-03-07
