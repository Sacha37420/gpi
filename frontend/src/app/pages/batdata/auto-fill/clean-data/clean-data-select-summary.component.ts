import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { GroupKindSelectorComponent } from '../../../../shared/group-kind-selector/group-kind-selector.component';
import { BatService } from '../../../../services/bat_service';
import { FilterService } from '../../../../shared/filter_service';
import { BackendRequestManager } from '../../../../shared/backend-request-manager';
import { CleanDataRecursiveCall } from '../../../../shared/recursive_call/clean_data_recursive_call';
import { RolesService } from '../../../../services/roles_service';

@Component({
  selector: 'app-clean-data-select-summary',
  standalone: true,
  imports: [CommonModule, FormsModule, GroupKindSelectorComponent],
  templateUrl: './clean-data-select-summary.component.html',
  styleUrls: ['./clean-data-select-summary.component.scss']
})
export class CleanDataSelectSummaryComponent implements OnInit {
  columns: { name: string, type: string }[] = [];
  selectColumns: { name: string, type: string }[] = [];
  distinctValues: { [colName: string]: string[] } = {};
  loading: boolean = false;

  allowedValues: { [colName: string]: string[] } = {};
  mapping: { [colName: string]: { [distinctValue: string]: string } } = {};
  applying: boolean = false;
  applyProgress: { value: number; text: string } = { value: 0, text: '' };
  applyResult: { updated: number; skipped: number } | null = null;

  private cleanDataRecursiveCall: CleanDataRecursiveCall;

  constructor(
    private batService: BatService,
    public filterService: FilterService,
    private backendRequestManager: BackendRequestManager,
    public rolesService: RolesService
  ) {
    this.cleanDataRecursiveCall = new CleanDataRecursiveCall(
      this.batService,
      this.filterService,
      this.backendRequestManager
    );
  }

  ngOnInit(): void {}

  onSelectionReady(selection: { groupId: number, kindId: number }): void {
    this.loadColumns();
  }

  onGroupChanged(groupId: number): void {
    this.loadColumns();
  }

  onKindChanged(kindId: number): void {
    this.loadColumns();
  }

  // Les filtres ne changent pas les colonnes, seulement les valeurs en base
  onFiltersChanged(): void {
    this.loadDistinctValuesForSelectColumns();
  }

  loadColumns(): void {
    this.loading = true;
    this.batService.getValuesNames(this.filterService.kind_id, this.filterService.group_id).subscribe((data: any) => {
      if (data && data.inputs && Array.isArray(data.inputs)) {
        // Les colonnes réservées (transversalité) sont projetées, jamais
        // saisies : le serveur les refuse, inutile de les proposer au remappage.
        this.columns = data.inputs
          .filter((input: any) => !input.reserved)
          .map((input: any) => ({ name: input.name, type: input.type || '' }));
        this.selectColumns = this.columns.filter(col => !['float', 'int', 'str'].includes(col.type));
        this.loadDistinctValuesForSelectColumns();
      } else {
        this.columns = [];
        this.selectColumns = [];
        this.distinctValues = {};
        this.allowedValues = {};
        this.mapping = {};
        this.loading = false;
      }
    }, () => {
      this.loading = false;
    });
  }

  async loadDistinctValuesForSelectColumns(): Promise<void> {
    this.distinctValues = {};
    this.allowedValues = {};
    this.mapping = {};
    this.applyResult = null;
    if (this.selectColumns.length === 0) {
      this.loading = false;
      return;
    }
    this.loading = true;
    const paramNames = this.selectColumns.map(col => col.name);
    try {
      const result = await this.cleanDataRecursiveCall.loadAllDistinctValuesMulti(paramNames);
      this.distinctValues = result;
      this.buildMapping();
    } catch (e) {
      this.distinctValues = {};
    }
    this.loading = false;
  }

  parseAllowedValues(type: string): string[] {
    if (!type) return [];
    const parts = type.includes('\\') ? type.split('\\') : type.split('/');
    return parts.map(v => v.trim()).filter(v => v.length > 0);
  }

  buildMapping(): void {
    this.allowedValues = {};
    this.mapping = {};
    for (const col of this.selectColumns) {
      const allowed = this.parseAllowedValues(col.type);
      this.allowedValues[col.name] = allowed;
      if (allowed.length === 0) continue;
      this.mapping[col.name] = {};
      for (const val of (this.distinctValues[col.name] || [])) {
        // Valeur déjà conforme → on la mappe sur elle-même ; sinon → première valeur autorisée par défaut
        this.mapping[col.name][val] = allowed.includes(val) ? val : allowed[0];
      }
    }
  }

  isMatchingValue(colName: string, distinctVal: string): boolean {
    return this.mapping[colName]?.[distinctVal] === distinctVal;
  }

  hasMappingToApply(): boolean {
    for (const col of this.selectColumns) {
      const colMapping = this.mapping[col.name];
      if (!colMapping) continue;
      for (const [dist, target] of Object.entries(colMapping)) {
        if (dist !== target) return true;
      }
    }
    return false;
  }

  async applyMappingToBuildings(): Promise<void> {
    // Le remapping réécrit des valeurs sur tout le parc filtré : rôle ADMIN.
    // Le bouton est déjà masqué sans lui ; ce garde couvre le reste.
    if (!this.rolesService.estAdmin()) {
      return;
    }
    this.applying = true;
    this.applyResult = null;
    this.applyProgress = { value: 0, text: 'Démarrage...' };
    try {
      const result = await this.cleanDataRecursiveCall.applyMapping(
        this.mapping,
        this.selectColumns.map(c => c.name),
        this.applyProgress
      );
      this.applyResult = result;
    } catch (e) {
      console.error('Erreur lors de l\'application du mapping', e);
    }
    this.applying = false;
  }
}
