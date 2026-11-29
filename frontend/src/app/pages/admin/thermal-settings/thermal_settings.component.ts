import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { TbSettings, ThermalBalanceService } from '../../../services/thermal_balance_service';

/**
 * Réglages d'administration du module « Bilan thermique » (lot 10).
 *
 * Un seul réglage aujourd'hui : le **plafond de triangles** d'un bâtiment,
 * appliqué à tous les groupes et tous les utilisateurs — la configuration
 * (raffinement de maille) et le calcul le lisent au moment d'agir, la page
 * Bâtiment l'affiche dans ses bornes. La borne haute (200 000) est le plafond
 * de l'architecture ; sans réglage enregistré, c'est le défaut (20 000) qui
 * s'applique. Le serveur exige ADMIN pour écrire ; la route double ce contrôle.
 *
 * Lot 12 (D31) : les deux seuils de classement en appendice, `e_min` (élément
 * mince) et `h_min` (partie basse), lus à la validation du bâtiment étudié.
 */
@Component({
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './thermal_settings.component.html',
})
export class ThermalSettingsComponent implements OnInit {
  settings: TbSettings | null = null;
  canWrite = false;
  value: number | null = null;
  eMin: number | null = null;
  hMin: number | null = null;
  gridStep: number | null = null;
  loading = false;
  busy = false;
  error = '';
  message = '';

  constructor(private api: ThermalBalanceService) {}

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.loading = true;
    this.error = '';
    this.api.getSettings().subscribe({
      next: res => {
        this.loading = false;
        this.settings = res.settings;
        this.canWrite = res.can_write;
        this.value = res.settings.max_triangles;
        this.eMin = res.settings.thin_e_min_m ?? null;
        this.hMin = res.settings.thin_h_min_m ?? null;
        this.gridStep = res.settings.shadow_grid_step_deg ?? null;
      },
      error: err => {
        this.loading = false;
        this.error = err?.error?.error ?? "Les réglages n'ont pas pu être lus.";
      },
    });
  }

  get dirty(): boolean {
    return this.settings !== null && this.value !== null && this.value !== this.settings.max_triangles;
  }

  save(): void {
    if (this.busy || this.value === null) return;
    this.busy = true;
    this.error = '';
    this.message = '';
    this.api.setSettings({ max_triangles: this.value }).subscribe({
      next: res => {
        this.busy = false;
        this.settings = res.settings;
        this.value = res.settings.max_triangles;
        this.message = `Plafond enregistré : ${res.settings.max_triangles} triangles, pour tous les utilisateurs.`;
      },
      error: err => {
        this.busy = false;
        this.error = err?.error?.error ?? "Le réglage n'a pas pu être enregistré.";
      },
    });
  }

  get defaultValue(): number | null {
    return this.settings ? (this.settings.max_triangles_default ?? 20000) : null;
  }

  restoreDefault(): void {
    if (!this.settings) return;
    this.value = this.defaultValue;
  }

  // ── Seuils de classement en appendice (lot 12, D31) ─────────────────

  get thinDirty(): boolean {
    const s = this.settings;
    return !!s && this.eMin !== null && this.hMin !== null
      && (this.eMin !== s.thin_e_min_m || this.hMin !== s.thin_h_min_m);
  }

  saveThin(): void {
    if (this.busy || this.eMin === null || this.hMin === null) return;
    this.busy = true;
    this.error = '';
    this.message = '';
    this.api.setSettings({ thin_e_min_m: this.eMin, thin_h_min_m: this.hMin }).subscribe({
      next: res => {
        this.busy = false;
        this.settings = res.settings;
        this.eMin = res.settings.thin_e_min_m ?? this.eMin;
        this.hMin = res.settings.thin_h_min_m ?? this.hMin;
        this.message = `Seuils enregistrés : e_min ${this.eMin} m, h_min ${this.hMin} m — appliqués à la prochaine `
          + 'validation de chaque bâtiment.';
      },
      error: err => {
        this.busy = false;
        this.error = err?.error?.error ?? "Les seuils n'ont pas pu être enregistrés.";
      },
    });
  }

  // ── Grille d'ombrage (lot 13, D26) ───────────────────────────────────

  get gridDirty(): boolean {
    return !!this.settings && this.gridStep !== null && this.gridStep !== this.settings.shadow_grid_step_deg;
  }

  saveGrid(): void {
    if (this.busy || this.gridStep === null) return;
    this.busy = true;
    this.error = '';
    this.message = '';
    this.api.setSettings({ shadow_grid_step_deg: Number(this.gridStep) }).subscribe({
      next: res => {
        this.busy = false;
        this.settings = res.settings;
        this.gridStep = res.settings.shadow_grid_step_deg ?? this.gridStep;
        this.message = `Grille d'ombrage enregistrée : ${this.gridStep}° — chaque étude la recalcule à son prochain calcul.`;
      },
      error: err => {
        this.busy = false;
        this.error = err?.error?.error ?? "La grille d'ombrage n'a pas pu être enregistrée.";
      },
    });
  }

  restoreThinDefaults(): void {
    const s = this.settings;
    if (!s) return;
    this.eMin = s.thin_e_min_default ?? 1.0;
    this.hMin = s.thin_h_min_default ?? 1.8;
  }
}
