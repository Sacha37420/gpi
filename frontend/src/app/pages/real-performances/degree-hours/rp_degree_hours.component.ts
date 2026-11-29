import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import {
  RealPerformancesService, RpMeter, DegreeHoursResponse, DegreeHoursPerMeter,
  DegreeHoursExcluded, METER_TYPES,
} from '../../../services/real_performances_service';
import { FilterService } from '../../../shared/filter_service';
import { BatService } from '../../../services/bat_service';
import { GroupKindSelectorComponent } from '../../../shared/group-kind-selector/group-kind-selector.component';

const TEMP_TYPES = new Set(['temperature']);

@Component({
  standalone: true,
  imports: [CommonModule, FormsModule, GroupKindSelectorComponent],
  templateUrl: './rp_degree_hours.component.html',
})
export class RpDegreeHoursComponent implements OnInit {
  groupId: number | null = null;
  filteredBatIds: number[] | null = null;

  // Meters disponibles (température uniquement)
  allMeters: RpMeter[] = [];
  isLoadingMeters = false;
  metersError = '';

  // Sélection
  selectedMeterIds: Set<number> = new Set();

  // Paramètres du calcul
  dtFrom = '';
  dtTo = '';
  tRef = 19.0;
  mode: 'heating' | 'cooling' = 'heating';

  // Résultats
  isRunning = false;
  runError = '';
  result: DegreeHoursResponse | null = null;

  // `| undefined` : un type de compteur absent de METER_TYPES n'a pas de
  // libellé, et le gabarit retombe alors sur la clé brute.
  readonly meterTypeLabel: Record<string, string | undefined> =
    Object.fromEntries(METER_TYPES.map(t => [t.key, t.label]));

  constructor(
    private rpService: RealPerformancesService,
    private filterService: FilterService,
    private batService: BatService,
  ) {}

  ngOnInit(): void {
    const now = new Date();
    this.dtTo   = `${now.getFullYear()}-12-31`;
    this.dtFrom = `${now.getFullYear() - 1}-01-01`;
  }

  onSelectionReady(ev: { groupId: number; kindId: number }): void {
    if (ev.groupId > 0) { this.groupId = ev.groupId; this.resolveFilters(); }
  }

  onGroupChanged(groupId: number): void {
    this.groupId = groupId;
    this.filteredBatIds = null;
    this.selectedMeterIds = new Set();
    this.result = null;
    this.loadMeters();
  }

  onKindChanged(_id: number): void { this.resolveFilters(); }
  onFiltersChanged(): void { this.resolveFilters(); }

  private resolveFilters(): void {
    if (!this.groupId) return;
    const fp = this.filterService.filtrePrincipal;
    const fs = this.filterService.filtreSecondaire;
    if (!fp.length && !fs.length && !this.filterService.with_pot && !this.filterService.pot_only) {
      this.filteredBatIds = null;
      this.loadMeters();
      return;
    }
    this.batService.getBatList(
      this.filterService.group_id, fp, fs, 0, 1000000,
      this.filterService.with_pot, this.filterService.pot_only,
    ).subscribe({
      next: (res: { batiment_ids: number[] }) => { this.filteredBatIds = res.batiment_ids; this.loadMeters(); },
      error: () => { this.filteredBatIds = null; this.loadMeters(); },
    });
  }

  loadMeters(): void {
    if (!this.groupId) return;
    this.isLoadingMeters = true;
    this.metersError = '';
    this.rpService.getMeters(this.groupId, this.filteredBatIds ?? undefined).subscribe({
      next: res => {
        this.allMeters = res.meters.filter(m => TEMP_TYPES.has(m.meter_type));
        // Réinitialiser la sélection si des compteurs ont disparu
        this.selectedMeterIds = new Set([...this.selectedMeterIds].filter(id => this.allMeters.some(m => m.meter_id === id)));
        this.isLoadingMeters = false;
      },
      error: err => { this.metersError = err?.error?.error || 'Erreur chargement compteurs'; this.isLoadingMeters = false; },
    });
  }

  toggleMeter(id: number): void {
    if (this.selectedMeterIds.has(id)) this.selectedMeterIds.delete(id);
    else this.selectedMeterIds.add(id);
    this.selectedMeterIds = new Set(this.selectedMeterIds);
  }

  selectAll(): void { this.selectedMeterIds = new Set(this.allMeters.map(m => m.meter_id)); }
  clearAll(): void  { this.selectedMeterIds = new Set(); }

  get canRun(): boolean {
    return !!(this.groupId && this.selectedMeterIds.size > 0 && this.dtFrom && this.dtTo && !this.isRunning);
  }

  run(): void {
    if (!this.canRun) return;
    this.isRunning = true;
    this.runError = '';
    this.result = null;
    this.rpService.runDegreeHours(
      this.groupId!, [...this.selectedMeterIds], this.dtFrom, this.dtTo, this.tRef, this.mode,
    ).subscribe({
      next: res => { this.result = res; this.isRunning = false; },
      error: err => { this.runError = err?.error?.error || 'Erreur lors du calcul'; this.isRunning = false; },
    });
  }

  locationLabel(m: RpMeter): string {
    return [m.id_site, m.id_batiment, m.id_section].filter(Boolean).join(' / ');
  }

  meterLocationById(meterId: number): string {
    const m = this.allMeters.find(x => x.meter_id === meterId);
    return m ? this.locationLabel(m) : `id ${meterId}`;
  }

  get sortedMonths(): string[] {
    return Object.keys(this.result?.monthly ?? {}).sort();
  }

  perMeterMonths(pm: DegreeHoursPerMeter): string[] {
    return Object.keys(pm.monthly ?? {}).sort();
  }

  get excludedMeters(): DegreeHoursExcluded[] {
    return this.result?.excluded_meters ?? [];
  }
}
