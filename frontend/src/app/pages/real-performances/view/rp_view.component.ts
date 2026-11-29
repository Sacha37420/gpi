import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RealPerformancesService, RpMeter, RpReading, METER_TYPES } from '../../../services/real_performances_service';
import { FilterService } from '../../../shared/filter_service';
import { BatService } from '../../../services/bat_service';
import { GroupKindSelectorComponent } from '../../../shared/group-kind-selector/group-kind-selector.component';

@Component({
  standalone: true,
  imports: [CommonModule, FormsModule, GroupKindSelectorComponent],
  templateUrl: './rp_view.component.html',
})
export class RpViewComponent implements OnInit {
  groupId: number | null = null;
  filteredBatIds: number[] | null = null;

  meters: RpMeter[] = [];
  isLoadingMeters = false;
  metersError = '';

  selectedMeter: RpMeter | null = null;
  readings: RpReading[] = [];
  isLoadingReadings = false;
  readingsError = '';

  dtFrom = '';
  dtTo = '';

  readonly meterTypeLabel = Object.fromEntries(METER_TYPES.map(t => [t.key, t.label]));

  constructor(
    private rpService: RealPerformancesService,
    private filterService: FilterService,
    private batService: BatService,
  ) {}

  ngOnInit(): void {}

  onSelectionReady(ev: { groupId: number; kindId: number }): void {
    if (ev.groupId > 0) {
      this.groupId = ev.groupId;
      this.resolveFilters();
    }
  }

  onGroupChanged(groupId: number): void {
    this.groupId = groupId;
    this.filteredBatIds = null;
    this.selectedMeter = null;
    this.readings = [];
    this.loadMeters();
  }

  onKindChanged(_kindId: number): void { this.resolveFilters(); }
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
      next: res => { this.meters = res.meters; this.isLoadingMeters = false; },
      error: err => { this.metersError = err?.error?.error || 'Erreur chargement compteurs'; this.isLoadingMeters = false; },
    });
  }

  selectMeter(meter: RpMeter): void {
    this.selectedMeter = meter;
    this.readings = [];
    this.loadReadings();
  }

  loadReadings(): void {
    if (!this.selectedMeter) return;
    this.isLoadingReadings = true;
    this.readingsError = '';
    this.rpService.getReadings(this.groupId!, this.selectedMeter.meter_id, this.dtFrom || undefined, this.dtTo || undefined).subscribe({
      next: res => { this.readings = res.readings; this.isLoadingReadings = false; },
      error: err => { this.readingsError = err?.error?.error || 'Erreur chargement relevés'; this.isLoadingReadings = false; },
    });
  }

  locationLabel(m: RpMeter): string {
    return [m.id_site, m.id_batiment, m.id_section].filter(Boolean).join(' / ');
  }

  get groupedMeters(): { location: string; meters: RpMeter[] }[] {
    const groups: Record<string, RpMeter[]> = {};
    for (const m of this.meters) {
      const loc = this.locationLabel(m);
      if (!groups[loc]) groups[loc] = [];
      groups[loc].push(m);
    }
    return Object.entries(groups).map(([location, meters]) => ({ location, meters }));
  }
}
