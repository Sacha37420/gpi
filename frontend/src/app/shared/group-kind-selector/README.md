# GroupKindSelectorComponent

Composant réutilisable pour la sélection du parc de travail (Group) et de la méthode d'évaluation (Kind).

## Fonctionnalités

- **Seuls les parcs accessibles** sont proposés : ceux dont l'utilisateur est membre,
  administrateur compris (`/v1/grouplist?scope=membre`)
- **Seules les méthodes du parc sélectionné** sont proposées (`usergroup.calculation` ;
  vide ou illisible = toutes). En changeant de parc, une méthode qui n'en fait pas
  partie revient à « Toutes les méthodes » et `kindChanged` est émis après `groupChanged`
- **`selectGroup(id)`** permet à une page hôte d'imposer un parc accessible
- **Chargement automatique** des listes de groupes et kinds depuis le backend
- **Persistance de l'état** via le FilterService (singleton)
- **Restauration automatique** des sélections précédentes lors du retour sur la page
- **Synchronisation bidirectionnelle** avec le FilterService
- **Événements** pour réagir aux changements de sélection

## Utilisation

### Import

```typescript
import { GroupKindSelectorComponent } from '../../shared/group-kind-selector/group-kind-selector.component';

@Component({
    imports: [GroupKindSelectorComponent, ...]
})
```

### Template

```html
<app-group-kind-selector 
    (selectionReady)="onSelectionReady($event)"
    (groupChanged)="onGroupChanged($event)"
    (kindChanged)="onKindChanged($event)">
</app-group-kind-selector>
```

### Événements

#### `selectionReady`
Émis une seule fois quand les listes de groupes et kinds sont chargées ET qu'une sélection initiale est faite.

```typescript
onSelectionReady(selection: {groupId: number, kindId: number}): void {
    console.log('Sélection prête:', selection);
    // Charger les données initiales
}
```

#### `groupChanged`
Émis quand l'utilisateur change le groupe sélectionné.

```typescript
onGroupChanged(groupId: number): void {
    console.log('Groupe changé:', groupId);
    // Recharger les données pour ce groupe
}
```

#### `kindChanged`
Émis quand l'utilisateur change la méthode d'évaluation.

```typescript
onKindChanged(kindId: number): void {
    console.log('Kind changé:', kindId);
    // Recharger les données avec ce filtre
}
```

## Intégration avec FilterService

Le composant synchronise automatiquement ses valeurs avec le `FilterService` :

```typescript
// Les valeurs sont accessibles via :
this.filterService.group_id
this.filterService.kind_id

// Le service est marqué comme initialisé automatiquement
this.filterService.isFiltersInitialized() // true
```

## Comportement de restauration

### Première visite
- Sélectionne le **premier groupe** de la liste
- Sélectionne **"Toutes les méthodes de calcul"** (kind_id = -1)
- Marque le service comme initialisé

### Retour après navigation
- Restaure le **groupe précédemment sélectionné**, s'il est toujours accessible
- Restaure la **méthode précédemment sélectionnée**, si elle appartient à ce groupe
- Conserve tous les filtres du FilterService

## Dépendances

- `FilterService` - Service singleton pour la persistance
- `GroupService` - Service pour récupérer la liste des groupes
- `KindService` - Service pour récupérer la liste des méthodes

## Exemple complet

```typescript
import { Component } from '@angular/core';
import { GroupKindSelectorComponent } from '../../shared/group-kind-selector/group-kind-selector.component';

@Component({
    selector: 'app-my-page',
    standalone: true,
    imports: [GroupKindSelectorComponent],
    template: `
        <app-group-kind-selector 
            (selectionReady)="onSelectionReady($event)"
            (groupChanged)="onGroupChanged($event)"
            (kindChanged)="onKindChanged($event)">
        </app-group-kind-selector>
        
        <div *ngIf="dataLoaded">
            <!-- Votre contenu ici -->
        </div>
    `
})
export class MyPageComponent {
    dataLoaded = false;

    onSelectionReady(selection: {groupId: number, kindId: number}): void {
        this.loadData();
    }

    onGroupChanged(groupId: number): void {
        this.loadData();
    }

    onKindChanged(kindId: number): void {
        this.loadData();
    }

    private loadData(): void {
        // Charger les données basées sur filterService.group_id et filterService.kind_id
        this.dataLoaded = true;
    }
}
```

## Personnalisation du style

Le composant utilise son propre fichier SCSS (`group-kind-selector.component.scss`). Pour personnaliser l'apparence :

1. Surchargez les styles dans votre composant parent
2. Ou modifiez directement `group-kind-selector.component.scss`

Classes CSS disponibles :
- `.group-kind-selector` - Conteneur principal
- `.group-kind-selector table` - Table de sélection
- `.group-kind-selector select` - Dropdowns

## Filtres URL - Partage de liens avec filtres pré-configurés

### Vue d'ensemble

Le composant permet maintenant de charger et partager des filtres via l'URL. Les utilisateurs peuvent partager des liens avec des filtres pré-configurés.

### Formats d'URL supportés

#### Paramètres de base

```
?group_id=123&kind_id=456
```

- `group_id` : ID du groupe sélectionné
- `kind_id` : ID du type/kind sélectionné (-1 pour tous les types)

#### Filtres principaux (filtrePrincipal)

```
?fp=[{"filter_name":"type","filter_value":["A","B"],"filter_type":"rem"}]
```

Format JSON encodé (URL encoded). Peut être un tableau de filtres ou un seul objet.

**Structure d'un filtre principal :**
```typescript
{
  "filter_name": "nom_attribut",
  "filter_value": ["valeur1", "valeur2"],
  "filter_type": "rem" | "search"
}
```

#### Filtres secondaires (filtreSecondaire)

```
?fs=[{"filter_name":"surface","min":100,"max":500}]
```

Format JSON encodé (URL encoded). Peut être un tableau de filtres ou un seul objet.

**Structure d'un filtre secondaire :**
```typescript
{
  "filter_name": "nom_parametre",
  "min": 100,
  "max": 500
}
```

#### Axes du graphique

```
?x=surface&y=consommation
```

- `x` : Nom de l'attribut pour l'axe X
- `y` : Nom de l'attribut pour l'axe Y

#### Exemple complet

```
/app/filter?group_id=123&kind_id=456&fp=[{"filter_name":"type","filter_value":["A"],"filter_type":"rem"}]&fs=[{"filter_name":"surface","min":100,"max":500}]&x=surface&y=consommation
```

### Génération d'URLs partageables

#### Méthode simple

```typescript
import { FilterService } from '../shared/filter_service';

export class MonComponent {
  constructor(private filterService: FilterService) {}
  
  shareCurrentFilters(): void {
    // Générer l'URL avec les filtres actuels
    const urlWithFilters = this.filterService.generateUrlWithFilters('/app/filter');
    console.log('URL à partager:', urlWithFilters);
  }
}
```

#### Copie dans le presse-papier

```typescript
async shareFilters(): Promise<void> {
  try {
    await this.filterService.copyUrlWithFilters('/app/filter');
    alert('Lien copié dans le presse-papier !');
  } catch (err) {
    console.error('Erreur:', err);
  }
}
```

#### Exemple de bouton de partage

**HTML :**
```html
<button (click)="shareFilters()" class="share-button">
  <i class="pi pi-share-alt"></i> Partager les filtres
</button>
```

**TypeScript :**
```typescript
async shareFilters(): Promise<void> {
  try {
    const currentPath = this.router.url.split('?')[0];
    await this.filterService.copyUrlWithFilters(currentPath);
    this.messageService.add({
      severity: 'success',
      summary: 'Succès',
      detail: 'Lien copié dans le presse-papier !'
    });
  } catch (err) {
    this.messageService.add({
      severity: 'error',
      summary: 'Erreur',
      detail: 'Impossible de copier le lien'
    });
  }
}
```

### Comportement au chargement

1. **Le composant lit les query parameters** de l'URL au démarrage (`ngOnInit`)
2. **Applique les filtres au FilterService** avant de charger les listes
3. **Restaure les sélections** depuis le service (qui contient les valeurs de l'URL)
4. **Marque le service comme initialisé** si des filtres ont été trouvés

**Priorité de chargement :**
```
URL > FilterService sauvegardé > Valeurs par défaut
```

### Cas d'usage

#### 1. Partage de rapports
Un utilisateur crée un rapport avec des filtres spécifiques et partage l'URL avec son équipe.

#### 2. Favoris de navigateur
Enregistrer des combinaisons de filtres fréquemment utilisées comme favoris.

#### 3. Emails automatiques
Inclure des liens pré-filtrés dans des emails de notification ou rapports automatiques.

#### 4. Documentation
Référencer des vues spécifiques dans la documentation technique.

### Debugging

Pour voir les filtres chargés depuis l'URL, consultez la console du navigateur :

```
✅ Filtres principaux appliqués depuis URL: [...]
✅ Filtres secondaires appliqués depuis URL: [...]
✅ Filtres chargés depuis URL et appliqués au FilterService
```

### Migration

Les composants existants fonctionnent sans modification. Pour ajouter le support de partage :

1. Injecter `FilterService` dans le composant
2. Ajouter un bouton de partage appelant `filterService.copyUrlWithFilters()`
3. (Optionnel) Afficher un feedback utilisateur avec un toast/message
