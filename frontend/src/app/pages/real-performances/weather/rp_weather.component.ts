import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import {
  RealPerformancesService, WeatherApplyResponse, WeatherBuilding, WeatherResponse,
} from '../../../services/real_performances_service';
import { FilterService } from '../../../shared/filter_service';
import { BatService } from '../../../services/bat_service';
import { RolesService } from '../../../services/roles_service';
import { GroupKindSelectorComponent } from '../../../shared/group-kind-selector/group-kind-selector.component';

/** Une ligne du tableau : le bâtiment tel que le serveur le rend, et les
 *  champs en cours de saisie — texte pour les coordonnées (une virgule
 *  décimale doit pouvoir se taper), nombre pour les bases. */
export interface WeatherRow {
  b: WeatherBuilding;
  lat: string;
  lon: string;
  baseDju: number;
  baseDjf: number;
  savingPosition: boolean;
  savingBases: boolean;
  applying: boolean;
  error: string;
  saved: string; // message bref après un enregistrement réussi
}

/**
 * Page Météo — DJU/DJF calculés depuis la position des bâtiments.
 *
 * En tête, la liste des bâtiments à compteur d'énergie avec leur latitude et
 * leur longitude (les colonnes `_latitude_` / `_longitude_` du parc,
 * modifiables ici comme dans le tableur des données bâtiment : la saisie part
 * à la perte du focus), puis les bases DJU/DJF de chaque bâtiment. Le bouton
 * « Appliquer » interroge Open-Meteo Archive pour chaque bâtiment positionné,
 * sur la période couverte par ses relevés d'énergie, et REMPLACE les relevés
 * de ses compteurs DJU/DJF calculés.
 */
@Component({
  standalone: true,
  imports: [CommonModule, FormsModule, GroupKindSelectorComponent],
  templateUrl: './rp_weather.component.html',
})
export class RpWeatherComponent implements OnInit {
  groupId: number | null = null;
  filteredBatIds: number[] | null = null;

  data: WeatherResponse | null = null;
  rows: WeatherRow[] = [];
  isLoading = false;
  error = '';

  isApplyingAll = false;
  applyError = '';
  report: WeatherApplyResponse | null = null;

  trackByBatId = (_: number, row: WeatherRow) => row.b.bat_id;

  constructor(
    private rpService: RealPerformancesService,
    private filterService: FilterService,
    private batService: BatService,
    public rolesService: RolesService,
  ) {}

  ngOnInit(): void {}

  onSelectionReady(ev: { groupId: number; kindId: number }): void {
    if (ev.groupId > 0) { this.groupId = ev.groupId; this.resolveFilters(); }
  }

  onGroupChanged(groupId: number): void {
    this.groupId = groupId;
    this.filteredBatIds = null;
    this.data = null;
    this.rows = [];
    this.report = null;
    this.applyError = '';
    this.load();
  }

  onKindChanged(_id: number): void { this.resolveFilters(); }
  onFiltersChanged(): void { this.resolveFilters(); }

  private resolveFilters(): void {
    if (!this.groupId) return;
    const fp = this.filterService.filtrePrincipal;
    const fs = this.filterService.filtreSecondaire;
    if (!fp.length && !fs.length && !this.filterService.with_pot && !this.filterService.pot_only) {
      this.filteredBatIds = null;
      this.load();
      return;
    }
    this.batService.getBatList(
      this.filterService.group_id, fp, fs, 0, 1000000,
      this.filterService.with_pot, this.filterService.pot_only,
    ).subscribe({
      next: (res: { batiment_ids: number[] }) => { this.filteredBatIds = res.batiment_ids; this.load(); },
      error: () => { this.filteredBatIds = null; this.load(); },
    });
  }

  load(): void {
    if (!this.groupId) return;
    this.isLoading = true;
    this.error = '';
    this.rpService.getWeather(this.groupId, this.filteredBatIds ?? undefined).subscribe({
      next: res => { this.apply(res); this.isLoading = false; },
      error: err => { this.error = err?.error?.error || 'Erreur de chargement'; this.isLoading = false; },
    });
  }

  private apply(res: WeatherResponse): void {
    this.data = res;
    // Les lignes sont REFAITES à partir du serveur : ce qui s'affiche est ce
    // qui est enregistré, et une saisie en cours sur un bâtiment supprimé
    // du filtre ne survit pas.
    this.rows = res.buildings.map(b => ({
      b,
      lat: b.latitude !== null ? String(b.latitude) : (b.latitude_brute != null ? String(b.latitude_brute) : ''),
      lon: b.longitude !== null ? String(b.longitude) : (b.longitude_brute != null ? String(b.longitude_brute) : ''),
      baseDju: b.base_dju,
      baseDjf: b.base_djf,
      savingPosition: false, savingBases: false, applying: false, error: '', saved: '',
    }));
  }

  // ── Dérivés ──────────────────────────────────────────────────────────

  get hasPositionColumns(): boolean { return !!this.data?.has_position_columns; }

  /** Un bâtiment est applicable s'il a une position valide et des relevés d'énergie. */
  isApplicable(row: WeatherRow): boolean {
    return row.b.latitude !== null && row.b.longitude !== null && !!row.b.coverage;
  }

  get applicableCount(): number { return this.rows.filter(r => this.isApplicable(r)).length; }

  get busy(): boolean {
    return this.isApplyingAll || this.rows.some(r => r.applying || r.savingPosition || r.savingBases);
  }

  get canApplyAll(): boolean {
    return !!this.groupId && this.hasPositionColumns && this.applicableCount > 0 && !this.busy && this.rolesService.peutSaisir();
  }

  get applyAllBlockedReason(): string {
    if (!this.groupId) return 'Sélectionnez un groupe.';
    if (!this.data) return '';
    if (!this.hasPositionColumns) return 'Ce parc ne porte pas les colonnes _latitude_ et _longitude_.';
    if (!this.rows.length) return "Aucun bâtiment à compteur d'énergie dans la sélection.";
    if (!this.applicableCount) return 'Aucun bâtiment positionné avec des relevés : renseignez latitude et longitude.';
    return '';
  }

  /** Accepte un bâtiment comme une ligne de compte rendu : les deux portent le triplet. */
  locationLabel(b: { id_site: string; id_batiment: string; id_section: string }): string {
    return [b.id_site, b.id_batiment, b.id_section].filter(Boolean).join(' / ');
  }

  /** Lecture d'un nombre saisi : virgule acceptée, vide → null. */
  private parse(texte: string): number | null {
    const t = (texte ?? '').trim().replace(',', '.');
    if (!t) return null;
    const n = Number(t);
    return Number.isFinite(n) ? n : null;
  }

  // ── Position : même porte que le tableur des données bâtiment ────────

  savePosition(row: WeatherRow): void {
    if (!this.groupId || !this.data || row.savingPosition || !this.rolesService.peutSaisir()) return;
    const cols = this.data.position_columns;
    if (!cols.latitude || !cols.longitude) return;
    const lat = this.parse(row.lat);
    const lon = this.parse(row.lon);
    row.error = '';
    row.saved = '';
    if (lat === null || lon === null) {
      // Une coordonnée seule n'est pas une position : on attend la seconde.
      if (row.lat.trim() || row.lon.trim()) row.error = 'Latitude et longitude sont toutes deux requises.';
      return;
    }
    if (lat < -90 || lat > 90 || lon < -180 || lon > 180) {
      row.error = 'Latitude entre −90 et 90, longitude entre −180 et 180.';
      return;
    }
    if (lat === row.b.latitude && lon === row.b.longitude) return; // rien n'a changé

    row.savingPosition = true;
    const batId = row.b.bat_id;
    // Deux écritures par la porte générique, sans recalcul des indicateurs :
    // la position n'entre dans aucune méthode de calcul.
    this.batService.setValue(this.groupId, batId, cols.latitude, String(lat), false).subscribe({
      next: () => {
        this.batService.setValue(this.groupId!, batId, cols.longitude!, String(lon), false).subscribe({
          next: () => {
            row.savingPosition = false;
            row.b.latitude = lat;
            row.b.longitude = lon;
            row.saved = 'Position enregistrée.';
          },
          error: err => { row.savingPosition = false; row.error = this.messageErreur(err, 'Longitude non enregistrée'); },
        });
      },
      error: err => { row.savingPosition = false; row.error = this.messageErreur(err, 'Latitude non enregistrée'); },
    });
  }

  // ── Bases DJU/DJF ────────────────────────────────────────────────────

  saveBases(row: WeatherRow): void {
    if (!this.groupId || row.savingBases || !this.rolesService.peutSaisir()) return;
    row.error = '';
    row.saved = '';
    const dju = Number(row.baseDju), djf = Number(row.baseDjf);
    if (!Number.isFinite(dju) || !Number.isFinite(djf)) { row.error = 'Les deux bases sont requises (°C).'; return; }
    if (dju === row.b.base_dju && djf === row.b.base_djf && row.b.config_saved) return;
    row.savingBases = true;
    this.rpService.setWeatherConfig(this.groupId, row.b.bat_id, dju, djf).subscribe({
      next: res => {
        row.savingBases = false;
        row.b.base_dju = res.base_dju;
        row.b.base_djf = res.base_djf;
        row.b.config_saved = true;
        row.baseDju = res.base_dju;
        row.baseDjf = res.base_djf;
        row.saved = 'Bases enregistrées. Appliquez pour recalculer les DJU/DJF.';
      },
      error: err => { row.savingBases = false; row.error = this.messageErreur(err, 'Bases non enregistrées'); },
    });
  }

  // ── Application ──────────────────────────────────────────────────────

  applyOne(row: WeatherRow): void {
    if (!this.groupId || this.busy || !this.isApplicable(row)) return;
    row.applying = true;
    row.error = '';
    row.saved = '';
    this.applyError = '';
    this.rpService.applyWeather(this.groupId, [row.b.bat_id]).subscribe({
      next: res => {
        row.applying = false;
        this.report = res;
        this.merge(res);
      },
      error: err => { row.applying = false; row.error = this.messageErreur(err, 'Calcul impossible'); },
    });
  }

  applyAll(): void {
    if (!this.canApplyAll) return;
    const ids = this.rows.filter(r => this.isApplicable(r)).map(r => r.b.bat_id);
    this.isApplyingAll = true;
    this.applyError = '';
    this.report = null;
    this.rpService.applyWeather(this.groupId!, ids).subscribe({
      next: res => {
        this.isApplyingAll = false;
        this.report = res;
        this.merge(res);
      },
      error: err => { this.isApplyingAll = false; this.applyError = this.messageErreur(err, 'Calcul impossible'); },
    });
  }

  /** Reporte l'état rendu par le serveur sur les lignes affichées, sans
   *  toucher aux saisies en cours sur les autres bâtiments. */
  private merge(res: WeatherResponse): void {
    const parId = new Map(res.buildings.map(b => [b.bat_id, b]));
    for (const row of this.rows) {
      const b = parId.get(row.b.bat_id);
      if (!b) continue;
      row.b.meteo = b.meteo;
      row.b.last_applied_at = b.last_applied_at;
      row.b.last_message = b.last_message;
      row.b.base_dju = b.base_dju;
      row.b.base_djf = b.base_djf;
      row.b.config_saved = b.config_saved;
    }
  }

  reportFor(row: WeatherRow): { status: string; message: string } | null {
    const r = this.report;
    if (!r) return null;
    return [...r.applied, ...r.skipped, ...r.errors].find(x => x.bat_id === row.b.bat_id) ?? null;
  }

  private messageErreur(err: any, defaut: string): string {
    const e = err?.error;
    return e?.message || e?.error || defaut;
  }
}
