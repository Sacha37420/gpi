import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import {
  RealPerformancesService, RpQualityResult, METER_TYPES,
} from '../../../services/real_performances_service';
import { FilterService } from '../../../shared/filter_service';
import { BatService } from '../../../services/bat_service';
import { GroupKindSelectorComponent } from '../../../shared/group-kind-selector/group-kind-selector.component';

const CHECK_LABELS: Record<string, string> = {
  electricity_monthly_coverage: 'Couverture mensuelle élec.',
  heating_or_dju_check:         'Chauffage / corrélation DJU',
  consumption_per_m2:           'Consommation par m²',
  monthly_nonneg:               'Valeurs mensuelles ≥ 0',
  data_duration_days:           'Durée des données (j)',
  max_gap_hours:                'Trou max (h)',
  data_duration_days_cold:      'Durée — période froide (j)',
  max_gap_hours_cold:           'Trou max — période froide (h)',
  data_duration_days_hot:       'Durée — période chaude (j)',
  max_gap_hours_hot:            'Trou max — période chaude (h)',
};

interface MeterGroup {
  location: string;
  meter_type: string;
  meter_ref: string;
  meter_id: number;
  level: string;
  byYear: Record<number, RpQualityResult[]>;
}

@Component({
  standalone: true,
  imports: [CommonModule, FormsModule, GroupKindSelectorComponent],
  templateUrl: './rp_quality_check.component.html',
})
export class RpQualityCheckComponent implements OnInit {
  groupId: number | null = null;
  filteredMeterIds: Set<number> | null = null;

  dtFrom = '';
  dtTo = '';

  isRunning = false;
  runError = '';
  runSummary: { years_analyzed: number[]; meters_analyzed: number; checks_stored: number } | null = null;

  isLoadingResults = false;
  results: RpQualityResult[] = [];
  loadError = '';

  filterYear: number | null = null;
  availableYears: number[] = [];

  readonly meterTypeLabel = Object.fromEntries(METER_TYPES.map(t => [t.key, t.label]));
  readonly checkLabels = CHECK_LABELS;
  readonly checkKeys = Object.keys(CHECK_LABELS);

  constructor(
    private rpService: RealPerformancesService,
    private filterService: FilterService,
    private batService: BatService,
  ) {}

  ngOnInit(): void {
    const now = new Date();
    this.dtTo = `${now.getFullYear()}-12-31`;
    this.dtFrom = `${now.getFullYear() - 1}-01-01`;
  }

  onSelectionReady(ev: { groupId: number; kindId: number }): void {
    if (ev.groupId > 0) {
      this.groupId = ev.groupId;
      this.resolveFilters();
    }
  }

  onGroupChanged(groupId: number): void {
    this.groupId = groupId;
    this.filteredMeterIds = null;
    this.results = [];
    this.runSummary = null;
    this.loadResults();
  }

  onKindChanged(_kindId: number): void { this.resolveFilters(); }
  onFiltersChanged(): void { this.resolveFilters(); }

  private resolveFilters(): void {
    if (!this.groupId) return;
    const fp = this.filterService.filtrePrincipal;
    const fs = this.filterService.filtreSecondaire;
    if (!fp.length && !fs.length && !this.filterService.with_pot && !this.filterService.pot_only) {
      this.filteredMeterIds = null;
      this.loadResults();
      return;
    }
    this.batService.getBatList(
      this.filterService.group_id, fp, fs, 0, 1000000,
      this.filterService.with_pot, this.filterService.pot_only,
    ).subscribe({
      next: (res: { batiment_ids: number[] }) => {
        this.rpService.getMeters(this.groupId!, res.batiment_ids).subscribe({
          next: mRes => {
            this.filteredMeterIds = new Set(mRes.meters.map(m => m.meter_id));
            this.loadResults();
          },
          error: () => { this.filteredMeterIds = null; this.loadResults(); },
        });
      },
      error: () => { this.filteredMeterIds = null; this.loadResults(); },
    });
  }

  runCheck(): void {
    if (!this.groupId || !this.dtFrom || !this.dtTo) return;
    this.isRunning = true;
    this.runError = '';
    this.runSummary = null;

    this.rpService.runQualityCheck(this.groupId, this.dtFrom, this.dtTo).subscribe({
      next: res => {
        this.isRunning = false;
        this.runSummary = { years_analyzed: res.years_analyzed, meters_analyzed: res.meters_analyzed, checks_stored: res.checks_stored };
        this.loadResults();
      },
      error: err => {
        this.isRunning = false;
        this.runError = err?.error?.error || 'Erreur lors du contrôle qualité';
      },
    });
  }

  loadResults(): void {
    if (!this.groupId) return;
    this.isLoadingResults = true;
    this.loadError = '';
    this.rpService.getQualityResults(this.groupId, this.filterYear ?? undefined).subscribe({
      next: res => {
        this.results = res.results;
        this.availableYears = [...new Set(res.results.map(r => r.year))].sort();
        this.isLoadingResults = false;
      },
      error: err => {
        this.loadError = err?.error?.error || 'Erreur chargement résultats';
        this.isLoadingResults = false;
      },
    });
  }

  get meterGroups(): MeterGroup[] {
    const grouped: Record<string, MeterGroup> = {};
    let displayed = this.filterYear
      ? this.results.filter(r => r.year === this.filterYear)
      : this.results;
    if (this.filteredMeterIds) {
      displayed = displayed.filter(r => this.filteredMeterIds!.has(r.meter_id));
    }

    for (const r of displayed) {
      const key = `${r.id_site}|${r.id_batiment}|${r.id_section}|${r.meter_type}|${r.meter_ref}`;
      if (!grouped[key]) {
        grouped[key] = {
          location: [r.id_site, r.id_batiment, r.id_section].filter(Boolean).join(' / '),
          meter_type: r.meter_type,
          meter_ref: r.meter_ref ?? '',
          meter_id: r.meter_id,
          level: r.level,
          byYear: {},
        };
      }
      grouped[key].byYear[r.year] = grouped[key].byYear[r.year] || [];
      (grouped[key].byYear[r.year] as RpQualityResult[]).push(r);
    }
    return Object.values(grouped);
  }

  get displayedYears(): number[] {
    return this.filterYear ? [this.filterYear] : this.availableYears;
  }

  getCheck(checks: RpQualityResult[], name: string): RpQualityResult | undefined {
    return checks?.find(c => c.check_name === name);
  }

  checkClass(result: RpQualityResult | undefined): string {
    if (!result) return 'text-gray-300';
    return result.is_valid ? 'text-green-600' : 'text-red-500';
  }

  checkIcon(result: RpQualityResult | undefined): string {
    if (!result) return '–';
    return result.is_valid ? '✓' : '✗';
  }

  checkTooltip(result: RpQualityResult | undefined): string {
    if (!result) return 'Non calculé';
    const val = result.value !== null && result.value !== undefined ? ` (${Number(result.value).toFixed(2)})` : '';
    return `${result.message}${val}`;
  }

  isCheckRelevant(meterType: string, checkName: string): boolean {
    const energy = ['gaz','electricite','fioul','bois','granules','reseau_chaleur','reseau_froid','propane','charbon','autre'];
    switch (checkName) {
      case 'electricity_monthly_coverage':
      case 'heating_or_dju_check':
      case 'consumption_per_m2':
        return meterType === 'electricite';
      case 'monthly_nonneg':
        return energy.includes(meterType) && meterType !== 'electricite';
      case 'data_duration_days':
      case 'max_gap_hours':
        return ['luminosite', 'humidite', 'co2'].includes(meterType);
      case 'data_duration_days_cold':
      case 'max_gap_hours_cold':
      case 'data_duration_days_hot':
      case 'max_gap_hours_hot':
        return meterType === 'temperature';
      default:
        return false;
    }
  }
}
