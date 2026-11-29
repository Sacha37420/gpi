import { Component, OnInit, OnDestroy } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { KindService } from '../../../../services/kind_service';
import { GroupService } from '../../../../services/group_service';
import { Kind } from '../../../../components/kindEntities';
import { Group } from '../../../../components/groupEntities';
import { BackendRequestManager } from '../../../../shared/backend-request-manager';
import { htmlToPlainText } from '../../../../shared/utils/html-to-text';
import { forkJoin, Observable } from 'rxjs';
import { map } from 'rxjs/operators';

/** Taille maximale d'une cellule Excel, en caractères. */
const EXCEL_CELL_MAX_LENGTH = 32767;

interface InputData {
  name: string;
  type: string;
  help: string | null;
  kindId: number;
  kindName: string;
}

interface SimplifiedInputGroup {
  simplifiedName: string;
  originalInputs: InputData[];
  kinds: {
    id: number;
    name: string;
    originalName: string;
    help: string | null;
    type: string;
  }[];
}

@Component({
  selector: 'app-inputs-editor',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './inputs-editor.component.html',
  styleUrls: ['./inputs-editor.component.scss']
})
export class InputsEditorComponent implements OnInit, OnDestroy {
  kinds: Kind[] = [];
  groups: Group[] = [];
  selectedGroupId: number = -1;

  // Données regroupées par nom simplifié
  simplifiedInputGroups: SimplifiedInputGroup[] = [];

  // État de chargement
  isLoading = false;
  errorMessage = '';

  // Variables pour les filtres et tri
  searchTerm = '';
  sortBy: 'name' | 'kindsCount' | 'inputsCount' = 'name';
  sortDirection: 'asc' | 'desc' = 'asc';
  filteredInputGroups: SimplifiedInputGroup[] = [];

  /**
   * Calcule le nombre total de kinds dans les groupes filtrés
   */
  get totalKindsCount(): number {
    return this.filteredInputGroups.length > 0
      ? this.filteredInputGroups.reduce((total, group) => total + group.kinds.length, 0)
      : 0;
  }

  constructor(
    private kindService: KindService,
    private groupService: GroupService,
    private backendRequestManager: BackendRequestManager
  ) {}

  /**
   * Exporte la table des inputs simplifiés en classeur Excel.
   *
   * Une ligne par couple (nom simplifié, kind). Les lignes sont triées par
   * nom simplifié puis par kind, donc celles d'un même nom simplifié sont
   * contiguës : la première colonne est fusionnée sur toute leur hauteur.
   * L'aide, saisie en HTML, est rendue en texte brut.
   */
  async exportSimplifiedInputsToExcel(): Promise<void> {
    const columns = ['Nom simplifié', 'Kind', 'Type', 'Aide'];

    // Tri propre à l'export, indépendant de celui du tableau affiché : la
    // fusion exige que les lignes d'un même nom simplifié se suivent.
    const groups = [...this.filteredInputGroups]
      .sort((a, b) => a.simplifiedName.localeCompare(b.simplifiedName));

    const rows: string[][] = [columns];
    const merges: { s: { r: number; c: number }; e: { r: number; c: number } }[] = [];

    for (const group of groups) {
      const kinds = [...group.kinds].sort((a, b) => a.name.localeCompare(b.name));
      if (kinds.length === 0) continue;

      const firstRow = rows.length;
      for (const kind of kinds) {
        rows.push([
          group.simplifiedName,
          kind.name,
          kind.type,
          this.cellValue(htmlToPlainText(kind.help))
        ]);
      }
      if (kinds.length > 1) {
        merges.push({ s: { r: firstRow, c: 0 }, e: { r: rows.length - 1, c: 0 } });
      }
    }

    const xlsxModule = await import('xlsx');
    const XLSX = (xlsxModule as any).default ?? xlsxModule;
    const ws = XLSX.utils.aoa_to_sheet(rows);
    ws['!merges'] = merges;
    ws['!cols'] = [{ wch: 30 }, { wch: 34 }, { wch: 16 }, { wch: 90 }];
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, 'Inputs simplifiés');
    // type: 'array' rend un ArrayBuffer, directement acceptable par Blob.
    const buffer: ArrayBuffer = XLSX.write(wb, { bookType: 'xlsx', type: 'array' });

    const blob = new Blob([buffer], {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'inputs_simplifies_' + new Date().toISOString().slice(0,19).replace(/:/g,'-') + '.xlsx';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  /**
   * Borne une valeur à la taille maximale d'une cellule Excel : au-delà, le
   * classeur serait refusé à l'ouverture.
   */
  private cellValue(text: string): string {
    return text.length > EXCEL_CELL_MAX_LENGTH ? text.slice(0, EXCEL_CELL_MAX_LENGTH) : text;
  }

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
          this.loadInputsData();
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
   * Charge les données d'entrée pour tous les kinds
   */
  loadInputsData() {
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
          inputs: columns.inputs
        }))
      )
    );

    forkJoin(kindObservables).subscribe({
      next: (kindResults) => {
        this.processInputsData(kindResults);
        this.isLoading = false;
      },
      error: (error) => {
        console.error('Erreur lors du chargement des données d\'entrée:', error);
        this.errorMessage = 'Erreur lors du chargement des données d\'entrée';
        this.isLoading = false;
      }
    });
  }

  /**
   * Traite les données d'entrée et les regroupe par nom simplifié
   */
  processInputsData(kindResults: any[]) {
    // Collecter tous les inputs avec leurs métadonnées
    const allInputs: InputData[] = [];

    kindResults.forEach(kindResult => {
      kindResult.inputs.forEach((input: any) => {
        allInputs.push({
          name: input.name,
          type: input.type,
          help: input.help,
          kindId: kindResult.kindId,
          kindName: kindResult.kindName
        });
      });
    });

    // Regrouper par nom simplifié
    const groupedInputs = new Map<string, InputData[]>();

    allInputs.forEach(input => {
      const simplified = this.simplifyName(input.name);
      if (!groupedInputs.has(simplified)) {
        groupedInputs.set(simplified, []);
      }
      groupedInputs.get(simplified)!.push(input);
    });

    // Convertir en format final
    this.simplifiedInputGroups = Array.from(groupedInputs.entries()).map(([simplifiedName, inputs]) => {
      // Regrouper par kind
      const kindMap = new Map<number, any>();

      inputs.forEach(input => {
        if (!kindMap.has(input.kindId)) {
          kindMap.set(input.kindId, {
            id: input.kindId,
            name: input.kindName,
            originalName: input.name,
            help: input.help,
            type: input.type
          });
        }
      });

      return {
        simplifiedName,
        originalInputs: inputs,
        kinds: Array.from(kindMap.values())
      };
    });

    // Trier par nom simplifié
    this.simplifiedInputGroups.sort((a, b) => a.simplifiedName.localeCompare(b.simplifiedName));

    // Initialiser la liste filtrée
    this.filteredInputGroups = [...this.simplifiedInputGroups];
    this.applyFiltersAndSort();
  }

  /**
   * Applique les filtres et le tri sur les données
   */
  applyFiltersAndSort() {
    let filtered = [...this.simplifiedInputGroups];

    // Appliquer la recherche
    if (this.searchTerm.trim()) {
      const searchLower = this.searchTerm.toLowerCase();
      filtered = filtered.filter(group =>
        group.simplifiedName.toLowerCase().includes(searchLower) ||
        group.kinds.some(kind =>
          kind.name.toLowerCase().includes(searchLower) ||
          kind.originalName.toLowerCase().includes(searchLower) ||
          (kind.help && kind.help.toLowerCase().includes(searchLower))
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
        case 'inputsCount':
          comparison = a.originalInputs.length - b.originalInputs.length;
          break;
      }

      return this.sortDirection === 'asc' ? comparison : -comparison;
    });

    this.filteredInputGroups = filtered;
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
  onSortChange(column: 'name' | 'kindsCount' | 'inputsCount') {
    if (this.sortBy === column) {
      this.sortDirection = this.sortDirection === 'asc' ? 'desc' : 'asc';
    } else {
      this.sortBy = column;
      this.sortDirection = 'asc';
    }
    this.applyFiltersAndSort();
  }

  /**
   * Simplifie un nom selon les règles spécifiées :
   * - Convertir en minuscules
   * - Supprimer caractères accentués
   * - Supprimer caractères non alphanumériques
   * - Remplacer chiffres par leur écriture (9->neuf, 92->neufdeux)
   */
  simplifyName(name: string): string {
    // Conversion des chiffres en mots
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
      // Supprimer les accents
      .normalize('NFD')
      .replace(/[̀-ͯ]/g, '')
      // Remplacer les chiffres par leurs mots
      .replace(/[0-9]/g, (digit) => numberToWord[digit] || digit)
      // Supprimer tous les caractères non alphanumériques
      .replace(/[^a-z]/g, '');

    console.log(`Simplification: "${name}" -> "${result}"`);
    return result;
  }

  /**
   * Gestion du changement de groupe
   */
  onGroupChange(event: Event) {
    const select = event.target as HTMLSelectElement;
    this.selectedGroupId = parseInt(select.value);
    this.loadInputsData();
  }

  /**
   * Retourne la liste des types uniques pour un groupe d'inputs
   */
  getTypes(group: SimplifiedInputGroup): string {
    const uniqueTypes = [...new Set(group.kinds.map(k => k.type))];
    return uniqueTypes.join(', ');
  }

  /**
   * Retourne le nombre total d'inputs
   */
  getTotalInputsCount(): number {
    return this.simplifiedInputGroups.reduce((total, group) => total + group.originalInputs.length, 0);
  }

  /**
   * Retourne le nombre d'inputs filtrés
   */
  getFilteredInputsCount(): number {
    return this.filteredInputGroups.reduce((total, group) => total + group.originalInputs.length, 0);
  }

  /**
   * Retourne l'icône de tri pour une colonne
   */
  getSortIcon(column: 'name' | 'kindsCount' | 'inputsCount'): string {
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
  getAriaSort(column: 'name' | 'kindsCount' | 'inputsCount'): 'ascending' | 'descending' | 'none' {
    if (this.sortBy !== column) {
      return 'none';
    }
    return this.sortDirection === 'asc' ? 'ascending' : 'descending';
  }

  /**
   * TrackBy functions pour optimiser le rendu
   */
  trackBySimplifiedName(index: number, item: SimplifiedInputGroup): string {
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
