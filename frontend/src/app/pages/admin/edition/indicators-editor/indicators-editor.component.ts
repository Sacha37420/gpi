import { Component, OnInit, OnDestroy } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { KindService } from '../../../../services/kind_service';
import { GroupService } from '../../../../services/group_service';
import { Kind } from '../../../../components/kindEntities';
import { Group } from '../../../../components/groupEntities';
import { BackendRequestManager } from '../../../../shared/backend-request-manager';
import { forkJoin, Observable } from 'rxjs';
import { map } from 'rxjs/operators';

interface IndicatorData {
  name: string;
  type: string;
  kindId: number;
  kindName: string;
}

interface SimplifiedIndicatorGroup {
  simplifiedName: string;
  originalIndicators: IndicatorData[];
  kinds: {
    id: number;
    name: string;
    originalName: string;
    type: string;
  }[];
}

@Component({
  selector: 'app-indicators-editor',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './indicators-editor.component.html',
  styleUrls: ['./indicators-editor.component.scss']
})
export class IndicatorsEditorComponent implements OnInit, OnDestroy {
  kinds: Kind[] = [];
  groups: Group[] = [];
  selectedGroupId: number = -1;

  // Données regroupées par nom simplifié
  simplifiedIndicatorGroups: SimplifiedIndicatorGroup[] = [];

  // État de chargement
  isLoading = false;
  errorMessage = '';

  // Variables pour les filtres et tri
  searchTerm = '';
  sortBy: 'name' | 'kindsCount' | 'indicatorsCount' = 'name';
  sortDirection: 'asc' | 'desc' = 'asc';
  filteredIndicatorGroups: SimplifiedIndicatorGroup[] = [];

  /**
   * Calcule le nombre total de kinds dans les groupes filtrés
   */
  get totalKindsCount(): number {
    return this.filteredIndicatorGroups.length > 0
      ? this.filteredIndicatorGroups.reduce((total, group) => total + group.kinds.length, 0)
      : 0;
  }

  constructor(
    private kindService: KindService,
    private groupService: GroupService,
    private backendRequestManager: BackendRequestManager
  ) {}

  ngOnInit() {
    this.loadInitialData();
  }

  ngOnDestroy() {
    this.backendRequestManager.clean();
  }

  /**
   * Charge la liste des groups et kinds
   */
  loadInitialData() {
    this.isLoading = true;
    this.errorMessage = '';

    forkJoin({
      kinds: this.kindService.getKindList(),
      groups: this.groupService.getGroupList()
    }).subscribe({
      next: (data) => {
        this.kinds = data.kinds;
        this.groups = data.groups;

        // Sélectionner le premier groupe par défaut
        if (this.groups.length > 0) {
          this.selectedGroupId = this.groups[0].id;
          this.loadIndicatorsData();
        }
        this.isLoading = false;
      },
      error: (error) => {
        console.error('Erreur lors du chargement des données initiales:', error);
        this.errorMessage = 'Erreur lors du chargement des données initiales';
        this.isLoading = false;
      }
    });
  }

  /**
   * Charge les données d'indicateurs pour tous les kinds
   */
  loadIndicatorsData() {
    if (this.selectedGroupId === -1) {
      return;
    }

    this.isLoading = true;
    this.errorMessage = '';

    // Créer un observable pour chaque kind
    const kindObservables = this.kinds.map(kind =>
      this.kindService.getColumns(kind.id, this.selectedGroupId).pipe(
        map((columns: any) => ({
          kindId: kind.id,
          kindName: kind.name,
          indicators: columns.calculated_values // Utiliser calculated_values pour les indicateurs
        }))
      )
    );

    forkJoin(kindObservables).subscribe({
      next: (kindResults) => {
        this.processIndicatorsData(kindResults);
        this.isLoading = false;
      },
      error: (error) => {
        console.error('Erreur lors du chargement des données d\'indicateurs:', error);
        this.errorMessage = 'Erreur lors du chargement des données d\'indicateurs';
        this.isLoading = false;
      }
    });
  }

  /**
   * Traite les données d'indicateurs et les regroupe par nom simplifié
   */
  processIndicatorsData(kindResults: any[]) {
    // Collecter tous les indicateurs avec leurs métadonnées
    const allIndicators: IndicatorData[] = [];

    kindResults.forEach(kindResult => {
      kindResult.indicators.forEach((indicator: any) => {
        allIndicators.push({
          name: indicator.name,
          type: indicator.type,
          kindId: kindResult.kindId,
          kindName: kindResult.kindName
        });
      });
    });

    // Regrouper par nom simplifié
    const groupedIndicators = new Map<string, IndicatorData[]>();

    allIndicators.forEach(indicator => {
      const simplified = this.simplifyName(indicator.name);
      if (!groupedIndicators.has(simplified)) {
        groupedIndicators.set(simplified, []);
      }
      groupedIndicators.get(simplified)!.push(indicator);
    });

    // Convertir en format final
    this.simplifiedIndicatorGroups = Array.from(groupedIndicators.entries()).map(([simplifiedName, indicators]) => {
      // Regrouper par kind
      const kindMap = new Map<number, any>();

      indicators.forEach(indicator => {
        if (!kindMap.has(indicator.kindId)) {
          kindMap.set(indicator.kindId, {
            id: indicator.kindId,
            name: indicator.kindName,
            originalName: indicator.name,
            type: indicator.type
          });
        }
      });

      return {
        simplifiedName,
        originalIndicators: indicators,
        kinds: Array.from(kindMap.values())
      };
    });

    // Trier par nom simplifié
    this.simplifiedIndicatorGroups.sort((a, b) => a.simplifiedName.localeCompare(b.simplifiedName));

    // Initialiser la liste filtrée
    this.applyFiltersAndSort();
  }

  /**
   * Applique les filtres et le tri sur les données
   */
  applyFiltersAndSort() {
    let filtered = [...this.simplifiedIndicatorGroups];

    // Appliquer la recherche
    if (this.searchTerm.trim()) {
      const searchLower = this.searchTerm.toLowerCase();
      filtered = filtered.filter(group =>
        group.simplifiedName.toLowerCase().includes(searchLower) ||
        group.kinds.some(kind =>
          kind.name.toLowerCase().includes(searchLower) ||
          kind.originalName.toLowerCase().includes(searchLower)
        )
      );
    }

    // Appliquer le tri
    filtered.sort((a, b) => {
      let comparison = 0;

      switch (this.sortBy) {
        case 'name':
          comparison = a.simplifiedName.localeCompare(b.simplifiedName);
          break;
        case 'kindsCount':
          comparison = a.kinds.length - b.kinds.length;
          break;
        case 'indicatorsCount':
          comparison = a.originalIndicators.length - b.originalIndicators.length;
          break;
      }

      return this.sortDirection === 'asc' ? comparison : -comparison;
    });

    this.filteredIndicatorGroups = filtered;
  }

  /**
   * Gestion de la recherche
   */
  onSearchChange() {
    this.applyFiltersAndSort();
  }

  /**
   * Gestion du tri
   */
  onSortChange(column: 'name' | 'kindsCount' | 'indicatorsCount') {
    if (this.sortBy === column) {
      this.sortDirection = this.sortDirection === 'asc' ? 'desc' : 'asc';
    } else {
      this.sortBy = column;
      this.sortDirection = 'asc';
    }
    this.applyFiltersAndSort();
  }

  /**
   * Simplifie un nom selon les règles spécifiées
   */
  simplifyName(name: string): string {
    const numberToWord: { [key: string]: string } = {
      '0': 'zero',
      '1': 'un',
      '2': 'deux',
      '3': 'trois',
      '4': 'quatre',
      '5': 'cinq',
      '6': 'six',
      '7': 'sept',
      '8': 'huit',
      '9': 'neuf'
    };

    let result = name
      .toLowerCase()
      .normalize('NFD')
      .replace(/[̀-ͯ]/g, '')
      .replace(/[0-9]/g, (digit) => numberToWord[digit] || digit)
      .replace(/[^a-z]/g, '');

    console.log(`Simplification indicateur: "${name}" -> "${result}"`);
    return result;
  }

  /**
   * Gestion du changement de groupe
   */
  onGroupChange(event: Event) {
    const select = event.target as HTMLSelectElement;
    this.selectedGroupId = parseInt(select.value);
    this.loadIndicatorsData();
  }

  /**
   * Retourne le nombre total d'indicateurs
   */
  getTotalIndicatorsCount(): number {
    return this.simplifiedIndicatorGroups.reduce((total, group) => total + group.originalIndicators.length, 0);
  }

  /**
   * Retourne le nombre d'indicateurs filtrés
   */
  getFilteredIndicatorsCount(): number {
    return this.filteredIndicatorGroups.reduce((total, group) => total + group.originalIndicators.length, 0);
  }

  /**
   * Retourne l'icône de tri pour une colonne
   */
  getSortIcon(column: 'name' | 'kindsCount' | 'indicatorsCount'): string {
    if (this.sortBy !== column) {
      return 'pi pi-sort';
    }
    return this.sortDirection === 'asc' ? 'pi pi-sort-up' : 'pi pi-sort-down';
  }

  /**
   * Valeur `aria-sort` de l'en-tête de colonne.
   *
   * Pendant du précédent pour les technologies d'assistance : l'icône de tri
   * ne dit rien à un lecteur d'écran, et le sens du tri n'était donc annoncé
   * nulle part.
   */
  getAriaSort(column: 'name' | 'kindsCount' | 'indicatorsCount'): 'ascending' | 'descending' | 'none' {
    if (this.sortBy !== column) {
      return 'none';
    }
    return this.sortDirection === 'asc' ? 'ascending' : 'descending';
  }

  /**
   * TrackBy functions pour optimiser le rendu
   */
  trackBySimplifiedName(index: number, item: SimplifiedIndicatorGroup): string {
    return item.simplifiedName;
  }

  trackByKindId(index: number, item: any): number {
    return item.id;
  }

  /**
   * Méthode publique pour le template - simplifie un nom pour affichage
   */
  public simplifyNameForDisplay(name: string): string {
    return this.simplifyName(name);
  }
}
