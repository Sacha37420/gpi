import { Component, ViewChild, effect } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { TbStudySelectorComponent } from '../tb_study_selector.component';
import { TbSelectionService } from '../tb_selection.service';
import {
  TbBuildingBounds, TbBuildingConfig, TbBuildingParams, TbBuildingResponse, TbBuildingTriangle,
  TbFacadeReport, TbFacadeStatus, TbGroupOverride, TbLayout, TbLayoutRow, TbProtectionFamily,
  TbProtectionField, TbProtectionParams, TbProtectionTemplate, TbThinPart,
  TbThinPartsReport, TbWallModel, ThermalBalanceService,
} from '../../../services/thermal_balance_service';
import { MeshViewerComponent } from '../../../components/thermal/mesh-viewer/mesh-viewer.component';
import { VENTILATION_PROFILES } from './tb_ventilation_profiles';

type Family = 'vitrage' | 'mur' | 'mitoyen' | 'toiture' | 'sol' | 'appendice' | 'protection' | 'autre';

/** Couleur de chaque famille, lue par `mesh-viewer` sur `.tb-theme`. */
const FAMILY_COLORS: Record<Family, string> = {
  vitrage: '--fam-vitrage',
  mur: '--fam-mur',
  mitoyen: '--fam-mitoyen',
  toiture: '--fam-toiture',
  sol: '--fam-sol',
  appendice: '--fam-appendice',
  protection: '--fam-protection',
  autre: '--border',
};

/** Rectangles (s, t) d'une protection vue de face, posée sur une fenêtre — la
 *  même géométrie que `protections.py`, projetée sur la façade (lot 16).
 *
 *  Lot 17 : prend la famille et les paramètres SAISIS, plus une ligne de
 *  catalogue — c'est ce qui fait suivre le dessin pendant la frappe. */
interface StRect { s0: number; t0: number; s1: number; t1: number }

function protectionFootprint(family: TbProtectionFamily, params: TbProtectionParams,
                             w: StRect): StRect[] {
  const n = (k: string) => Number(params[k] ?? 0);
  if (family === 'casquette') {
    const bottom = w.t1 + n('e_haut');
    return [{ s0: w.s0 - n('d_g'), t0: bottom, s1: w.s1 + n('d_d'), t1: bottom + n('epaisseur') }];
  }
  if (family === 'joue') {
    const out: StRect[] = [];
    const t0 = w.t0 - n('d_b');
    const t1 = w.t1 + n('d_h');
    if (params['cote'] !== 'droite') {
      const right = w.s0 - n('e_lat');
      out.push({ s0: right - n('epaisseur'), t0, s1: right, t1 });
    }
    if (params['cote'] !== 'gauche') {
      const left = w.s1 + n('e_lat');
      out.push({ s0: left, t0, s1: left + n('epaisseur'), t1 });
    }
    return out;
  }
  // Lames : une bande par lame, de l'épaisseur projetée l·sin β (au moins 2 cm à l'écran).
  const rise = Math.max(n('l') * Math.sin(n('beta') * Math.PI / 180), 0.02);
  const horizontal = params['orientation'] === 'horizontales';
  const lo = horizontal ? w.t0 - n('d_b') : w.s0 - n('d_g');
  const hi = horizontal ? w.t1 + n('d_h') : w.s1 + n('d_d');
  const pitch = n('pas');
  if (pitch <= 0) return [];
  const count = Math.min(Math.floor((hi - lo) / pitch + 1e-9) + 1, 60);
  const first = (lo + hi) / 2 - (count - 1) * pitch / 2;
  const out: StRect[] = [];
  for (let j = 0; j < count; j++) {
    const c = first + j * pitch;
    out.push(horizontal
      ? { s0: w.s0 - n('d_g'), t0: c - rise / 2, s1: w.s1 + n('d_d'), t1: c + rise / 2 }
      : { s0: c - rise / 2, t0: w.t0 - n('d_b'), s1: c + rise / 2, t1: w.t1 + n('d_h') });
  }
  return out;
}

/** Une protection posée sur la façade désignée : sa famille, son gabarit et
 *  les paramètres saisis — ce que l'élévation, la coupe et les champs lisent. */
interface PosedProtection {
  family: TbProtectionFamily;
  template: TbProtectionTemplate;
  params: TbProtectionParams;
}

const STATUS_LABELS: Record<TbFacadeStatus, string> = {
  ok: '',
  non_traitable: 'forme non traitable : laissée sans baie',
  sans_vitrage: 'aucun vitrage demandé',
  trop_petite: "aucune fenêtre n'y tient à ce pourcentage",
  disposition: 'fenêtres posées à la main : le pourcentage est un résultat',
};

/** Champs numériques d'une surcharge — `layout` (lot 14) et `protections`
 *  (lot 17) ont leurs propres méthodes. */
type NumericOverrideField = Exclude<keyof TbGroupOverride, 'layout' | 'protections'>;

/** Rectangle de l'élévation, en mètres, t compté vers le haut (y SVG = −t). */
interface ElevationRect { x: number; y: number; w: number; h: number; title: string }

/** Lot 14 — ce que dessine l'élévation de la façade désignée. */
interface ElevationView {
  viewBox: string;
  outline: string;
  core: string;
  /** Bande enterrée (saisie en cours), ou null. */
  buried: ElevationRect | null;
  /** Baies posées par la configuration appliquée. */
  placed: ElevationRect[];
  /** Fenêtres explicites de la saisie en cours (non appliquées). */
  preview: ElevationRect[];
  /** Rangées réparties de la saisie : bande allège → linteau (la position se calcule au serveur). */
  bands: ElevationRect[];
  /** Lot 16 — protections de la saisie en cours, vues de face, sur chaque baie appliquée. */
  protections: ElevationRect[];
}

/** Lot 16 — coupe verticale à travers la première baie : mur, vitre, protections. */
interface SectionView {
  viewBox: string;
  wall: ElevationRect[];
  glass: ElevationRect;
  solids: ElevationRect[];
  /** Lames horizontales, en segments (inclinées). */
  lines: { x1: number; y1: number; x2: number; y2: number }[];
  note: string;
}

/** Anneaux (s, t) → chemin SVG, t vers le haut. */
function ringsPath(rings: number[][][]): string {
  return rings.map(r => 'M' + r.map(([s, t]) => `${s},${-t}`).join('L') + 'Z').join(' ');
}

/** « 1,2 3.5 ; 6 » → [1.2, 3.5, 6] ; virgule ou point décimal, séparateurs espace ou point-virgule. */
function parseList(text: string): number[] {
  return text.split(/[\s;]+/).filter(x => x !== '').map(x => Number(x.replace(',', '.')));
}

const ORIENTATION_LABELS: Record<string, string> = {
  N: 'nord', NE: 'nord-est', E: 'est', SE: 'sud-est', S: 'sud', SO: 'sud-ouest', O: 'ouest', NO: 'nord-ouest',
};

function familyOf(group: string | null): Family {
  const g = group ?? '';
  if (g.startsWith('appendice_')) return 'appendice';
  if (g.startsWith('protection_')) return 'protection';
  if (g.startsWith('vitrage_')) return 'vitrage';
  if (g.startsWith('mur_')) return g.endsWith('_mitoyen') ? 'mitoyen' : 'mur';
  if (g.startsWith('toiture')) return 'toiture';
  if (g === 'sol') return 'sol';
  return 'autre';
}

/** Mur qui porte un groupe : `vitrage_3` → `mur_3`, `vitrage_ressaut_2` → `mur_ressaut_2`. */
function wallOf(group: string | null): string | null {
  if (!group) return null;
  return group.startsWith('vitrage_') ? `mur_${group.slice('vitrage_'.length)}` : group;
}

/** Copie profonde d'une saisie (objets JSON simples). */
function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

/** Forme canonique pour comparer deux saisies, indépendante de l'ordre des clés. */
function canonical(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonical);
  if (value && typeof value === 'object') {
    return Object.keys(value as Record<string, unknown>).sort()
      .reduce((acc, k) => ({ ...acc, [k]: canonical((value as Record<string, unknown>)[k]) }), {});
  }
  return value;
}

/**
 * Page Bâtiment — deuxième étape du parcours (lot 3).
 *
 * En tête, le sélecteur et son résumé, qui ne bougent pas. Dessous : la saisie
 * (vitrages, parois prises au catalogue, ventilation, capacité, apports
 * internes), le compte rendu de la dernière configuration appliquée — dont le
 * pourcentage de vitrage **obtenu** par façade, qui diffère du demandé parce
 * que les fenêtres sont discrètes — et la vue 3D colorée par famille.
 *
 * Chaque application repart de l'enveloppe de base, côté serveur : changer un
 * pourcentage reconstruit toutes les baies. Lot 14 : une façade peut recevoir
 * ses fenêtres posées à la main (rangées, dimensions), dessinées sur son
 * élévation ; une disposition qui ne tient pas est refusée par le serveur,
 * fenêtre par fenêtre, jamais rognée (D29). Lot 17 : les protections solaires
 * d'une façade se **saisissent** ici — une case à cocher par famille, puis ses
 * paramètres préremplis et modifiables ; l'élévation et la coupe suivent la
 * frappe, avant toute application. Cette page écrit : sa route porte
 * `RoleGuard` et `ROLES_SAISIE`. three.js entre par `MeshViewerComponent`,
 * donc dans le chunk différé de cette page.
 */
@Component({
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, TbStudySelectorComponent, MeshViewerComponent],
  templateUrl: './tb_building.component.html',
})
export class TbBuildingComponent {
  @ViewChild(TbStudySelectorComponent) private selector?: TbStudySelectorComponent;
  @ViewChild(MeshViewerComponent) private viewer?: MeshViewerComponent;

  studyId: number | null = null;
  config: TbBuildingConfig | null = null;
  bounds: TbBuildingBounds | null = null;
  models: TbWallModel[] = [];
  /** Lot 17 — gabarit de saisie des protections solaires, une entrée par famille. */
  protectionTemplates: TbProtectionTemplate[] = [];

  /** Saisie en cours. */
  form: TbBuildingParams | null = null;
  /** D'où vient la saisie affichée tant qu'elle n'a pas été appliquée. */
  formOrigin: 'saved' | 'suggestion' | 'defaults' = 'defaults';

  loading = false;
  busy = false;
  error = '';
  message = '';

  ventilationProfiles = VENTILATION_PROFILES;
  profileId = '';

  /** Mur désigné dans la vue ou dans le tableau des façades. */
  selectedGroup: string | null = null;

  // Tableaux stables pour la vue : un tableau neuf à chaque détection de
  // changements ferait reconstruire toute la géométrie en boucle.
  viewVertices: number[][] = [];
  viewTriangles: TbBuildingTriangle[] = [];

  constructor(public selection: TbSelectionService, private api: ThermalBalanceService) {
    this.api.getWallModels().subscribe({
      next: res => { this.models = res.models; },
      error: () => { this.error = "Le catalogue des parois n'a pas pu être lu."; },
    });
    this.api.getSolarProtections().subscribe({
      next: res => { this.protectionTemplates = res.families; },
      error: () => { this.error = "Le gabarit de saisie des protections solaires n'a pas pu être lu."; },
    });
    // Chaque ouverture d'étude (choix d'un bâtiment, retour sur la page,
    // réouverture après une configuration) recharge le bâtiment.
    effect(() => {
      const studyId = this.selection.opened()?.study.id ?? null;
      if (studyId === null) {
        this.clear();
      } else {
        this.load(studyId);
      }
    });
  }

  // ── Lecture ──────────────────────────────────────────────────────────

  private clear(): void {
    this.studyId = null;
    this.config = null;
    this.form = null;
    this.viewVertices = [];
    this.viewTriangles = [];
    this.selectedGroup = null;
    this.error = '';
    this.message = '';
  }

  private load(studyId: number): void {
    if (studyId !== this.studyId) {
      this.config = null;
      this.form = null;
      this.message = '';
      this.selectedGroup = null;
    }
    this.studyId = studyId;
    this.loading = true;
    this.api.getBuilding(studyId).subscribe({
      next: res => {
        this.loading = false;
        if (this.studyId !== studyId) return;
        this.applyResponse(res);
      },
      error: err => {
        this.loading = false;
        this.error = err?.error?.error ?? "Le bâtiment n'a pas pu être lu.";
      },
    });
  }

  private applyResponse(res: TbBuildingResponse): void {
    this.bounds = res.bounds;
    this.config = res.building;
    // Lot 8 : des paramètres enregistrés avant les surcharges ne portent ni
    // `overrides` ni `max_edge_m` — normalisés ici pour que la comparaison
    // de saisie (`dirty`) ne les voie pas comme un changement.
    if (this.config.params) {
      this.config.params.overrides ??= {};
      this.config.params.max_edge_m ??= null;
      // Lot 13 : maille des vitrages, absente des saisies antérieures.
      this.config.params.max_edge_glazing_m ??= null;
      // Lot 11 : paramètres du sol absents des saisies antérieures.
      this.config.params.soil_type ??= 'inconnu';
      this.config.params.ground_coupling ??= 'terre_plein';
      this.config.params.crawl_height_m ??= null;
      this.config.params.crawl_vent_vol_h ??= null;
      this.config.params.crawl_wall_model_id ??= null;
      this.config.params.buried_depth_m ??= 0;
    }
    this.viewVertices = res.building.envelope?.vertices ?? [];
    this.viewTriangles = res.building.envelope?.triangles ?? [];
    if (this.selectedGroup && !this.viewTriangles.some(t => t.group === this.selectedGroup)) {
      this.selectedGroup = null;
    }
    this.resetForm();
  }

  /** Saisie enregistrée ; à défaut, valeurs par défaut et parois proposées. */
  resetForm(): void {
    const c = this.config;
    if (!c) return;
    this.profileId = '';
    if (c.params) {
      this.form = clone(c.params);
      this.form.overrides ??= {};
      this.form.max_edge_m ??= null;
      this.form.max_edge_glazing_m ??= null;
      this.form.soil_type ??= 'inconnu';
      this.form.ground_coupling ??= 'terre_plein';
      this.form.crawl_height_m ??= null;
      this.form.crawl_vent_vol_h ??= null;
      this.form.crawl_wall_model_id ??= null;
      this.form.buried_depth_m ??= 0;
      this.formOrigin = 'saved';
      return;
    }
    const form = clone(c.defaults);
    form.overrides ??= {};
    form.max_edge_m ??= null;
    form.max_edge_glazing_m ??= null;
    const s = c.suggestion;
    if (s) {
      form.wall_model_id = s.wall_model_id ?? form.wall_model_id;
      form.roof_model_id = s.roof_model_id ?? form.roof_model_id;
      form.floor_model_id = s.floor_model_id ?? form.floor_model_id;
    }
    this.form = form;
    this.formOrigin = s ? 'suggestion' : 'defaults';
  }

  // ── Dérivés ──────────────────────────────────────────────────────────

  get glazingModels(): TbWallModel[] {
    return this.models.filter(m => m.is_glazing);
  }

  get opaqueModels(): TbWallModel[] {
    return this.models.filter(m => !m.is_glazing);
  }

  modelName(id: number | null | undefined): string {
    if (id === null || id === undefined) return '—';
    return this.models.find(m => m.id === id)?.name ?? `modèle ${id} (absent du catalogue)`;
  }

  modelDescription(id: number | null | undefined): string {
    return this.models.find(m => m.id === id)?.description ?? '';
  }

  /** La saisie diffère de ce qui est appliqué. */
  get dirty(): boolean {
    if (!this.form) return false;
    if (!this.config?.params || !this.config.configured) return true;
    return JSON.stringify(canonical(this.form)) !== JSON.stringify(canonical(this.config.params));
  }

  /** Volume de l'enveloppe close (identique avant et après insertion des baies). */
  get volume(): number | null {
    return this.config?.interior?.volume_m3 ?? this.config?.base_summary?.volume_m3 ?? null;
  }

  /** Débit qu'appliquerait la saisie en cours. */
  get flowPreview(): number | null {
    const f = this.form;
    if (!f) return null;
    if (f.ventilation.mode === 'flow') return f.ventilation.flow_m3h;
    const v = this.volume;
    return v !== null && f.ventilation.rate_vol_h !== null ? f.ventilation.rate_vol_h * v : null;
  }

  /** Capacité de l'air intérieur qu'appliquerait la saisie, en MJ/K. */
  get capacityPreviewMj(): number | null {
    const v = this.volume;
    return this.form && v !== null && this.form.c_vol_j_m3k ? this.form.c_vol_j_m3k * v / 1e6 : null;
  }

  /** Niveaux et surface de référence estimés, comme le serveur les calcule. */
  get referenceEstimate(): { storeys: number; area: number } | null {
    const v = this.volume;
    const floor = this.config?.base_summary?.areas_m2?.sol ?? 0;
    const storey = this.bounds?.storey_m ?? 2.8;
    if (v === null || !floor) return null;
    const storeys = Math.max(1, Math.round(v / floor / storey));
    return { storeys, area: floor * storeys };
  }

  get selectedFacade(): TbFacadeReport | null {
    return this.config?.openings?.facades.find(f => f.group === this.selectedGroup) ?? null;
  }

  get selectedFamily(): Family | null {
    return this.selectedGroup ? familyOf(this.selectedGroup) : null;
  }

  statusLabel(status: TbFacadeStatus): string {
    return STATUS_LABELS[status] ?? status;
  }

  orientationLabel(code: string): string {
    return ORIENTATION_LABELS[code] ?? code;
  }

  /** Nom lisible d'un mur : `mur_3` → « mur 3 », `mur_ressaut_2` → « ressaut 2 ». */
  wallLabel(group: string | null): string {
    if (!group) return '';
    return group.replace(/^mur_/, '').replace(/_mitoyen$/, ' (mitoyen)').replace('ressaut_', 'ressaut ')
      .replace(/^(\d+)/, 'mur $1');
  }

  // ── Surcharges par façade (lot 8, D10/D11) ───────────────────────────

  /** Famille surchargée du groupe désigné : clés admises côté serveur. */
  get overrideFamily(): 'mur' | 'toiture' | 'sol' | null {
    const family = this.selectedGroup ? familyOf(this.selectedGroup) : null;
    if (family === 'mur' || family === 'mitoyen') return 'mur';
    if (family === 'toiture' || family === 'sol') return family;
    return null;
  }

  get selectedIsMitoyen(): boolean {
    return !!this.selectedGroup?.endsWith('_mitoyen');
  }

  isOverridden(group: string | null): boolean {
    if (!group || !this.form) return false;
    const ov = this.form.overrides[group];
    return !!ov && Object.keys(ov).length > 0;
  }

  ovGet(field: NumericOverrideField): number | null {
    const g = this.selectedGroup;
    if (!g || !this.form) return null;
    return this.form.overrides[g]?.[field] ?? null;
  }

  /** Pose ou retire un champ de la surcharge du groupe désigné ; une surcharge
   * vidée disparaît, pour que la comparaison avec la saisie appliquée reste juste. */
  ovSet(field: NumericOverrideField, value: number | string | null): void {
    const g = this.selectedGroup;
    if (!g || !this.form) return;
    const ov: TbGroupOverride = { ...(this.form.overrides[g] ?? {}) };
    if (value === null || value === undefined || value === '') {
      delete ov[field];
    } else {
      ov[field] = typeof value === 'string' ? Number(value) : value;
    }
    if (Object.keys(ov).length) this.form.overrides[g] = ov;
    else delete this.form.overrides[g];
  }

  removeOverride(group: string | null): void {
    if (!group || !this.form) return;
    delete this.form.overrides[group];
  }

  /** Façades dont la part protégée est surchargée dans la saisie en cours. */
  get protectedOverrideCount(): number {
    if (!this.form) return 0;
    return Object.values(this.form.overrides).filter(ov => ov?.protected_pct != null).length;
  }

  get orphanOverrides(): string[] {
    return this.config?.openings?.orphan_overrides ?? [];
  }

  /** Absorptance de toiture mesurée sur l'orthophoto (chemin LiDAR), proposée
   * en surcharge `alpha_ext` — jamais appliquée sans ce geste. */
  get measuredRoofAlpha(): number | null {
    return this.config?.measured_roof_alpha ?? null;
  }

  applyMeasuredRoofAlpha(): void {
    if (this.measuredRoofAlpha !== null && this.overrideFamily === 'toiture') {
      this.ovSet('alpha_ext', this.measuredRoofAlpha);
    }
  }

  // ── Disposition explicite des fenêtres (lot 14, D29) ─────────────────

  /** Disposition de la façade désignée dans la saisie en cours, ou null. */
  get selectedLayout(): TbLayout | null {
    const g = this.selectedGroup;
    if (!g || !this.form) return null;
    return this.form.overrides[g]?.layout ?? null;
  }

  private setLayout(layout: TbLayout | null): void {
    const g = this.selectedGroup;
    if (!g || !this.form) return;
    const ov: TbGroupOverride = { ...(this.form.overrides[g] ?? {}) };
    if (layout) {
      ov.layout = layout;
      // Exclusif du pourcentage (refus serveur) : le pourcentage devient un résultat.
      delete ov.glazing_pct;
    } else {
      delete ov.layout;
    }
    if (Object.keys(ov).length) this.form.overrides[g] = ov;
    else delete this.form.overrides[g];
  }

  /** Passe la façade en disposition explicite (en partant des baies actuelles
   * quand il y en a), ou revient au pourcentage. */
  toggleLayout(on: boolean): void {
    if (!on) {
      this.setLayout(null);
      return;
    }
    const fromCurrent = this.currentWindowsLayout();
    const w = this.bounds?.window_w_m ?? 1.2;
    const h = this.bounds?.window_h_m ?? 1.35;
    this.setLayout(fromCurrent ?? { rows: [{ placement: 'reparti', sill_m: 0.9, height_m: h, width_m: w, count: 1 }] });
  }

  /** Recopie les baies posées par la configuration appliquée (synthétiques le plus
   * souvent) en rangées explicites : une rangée par couple allège / linteau. */
  private currentWindowsLayout(): TbLayout | null {
    const windows = (this.selectedFacade?.elevation?.windows ?? []).filter(w => w.label === 'window');
    if (!windows.length) return null;
    const rows = new Map<string, typeof windows>();
    for (const w of windows) {
      const key = `${w.t0}|${w.t1}`;
      rows.set(key, [...(rows.get(key) ?? []), w]);
    }
    const out: TbLayoutRow[] = [...rows.values()]
      .sort((a, b) => a[0].t0 - b[0].t0)
      .map((ws): TbLayoutRow => {
        const sorted = [...ws].sort((a, b) => a.s0 - b.s0);
        const widths = sorted.map(w => Math.round((w.s1 - w.s0) * 1000) / 1000);
        const same = widths.every(x => x === widths[0]);
        return {
          placement: 'explicite',
          sill_m: sorted[0].t0,
          height_m: Math.round((sorted[0].t1 - sorted[0].t0) * 1000) / 1000,
          width_m: same ? widths[0] : widths,
          s0_m: sorted.map(w => w.s0),
        };
      });
    return { rows: out };
  }

  startFromCurrentWindows(): void {
    const layout = this.currentWindowsLayout();
    if (layout) this.setLayout(layout);
  }

  get hasCurrentWindows(): boolean {
    return (this.selectedFacade?.elevation?.windows ?? []).some(w => w.label === 'window');
  }

  addRow(): void {
    const layout = this.selectedLayout;
    if (!layout) return;
    const last = layout.rows[layout.rows.length - 1];
    const storey = this.bounds?.storey_m ?? 2.8;
    layout.rows.push({
      placement: 'reparti',
      sill_m: last ? Math.round((last.sill_m + storey) * 100) / 100 : 0.9,
      height_m: last?.height_m ?? (this.bounds?.window_h_m ?? 1.35),
      width_m: typeof last?.width_m === 'number' ? last.width_m : (this.bounds?.window_w_m ?? 1.2),
      count: last?.placement === 'reparti' ? last.count : (last?.s0_m?.length ?? 1),
    });
  }

  removeRow(index: number): void {
    const layout = this.selectedLayout;
    if (!layout) return;
    layout.rows.splice(index, 1);
    if (!layout.rows.length) this.setLayout(null);
  }

  /** Change le mode d'une rangée en gardant ce qui se transpose (nombre, largeur). */
  setPlacement(row: TbLayoutRow, placement: 'reparti' | 'explicite'): void {
    if (row.placement === placement) return;
    const width = Array.isArray(row.width_m) ? row.width_m[0] : row.width_m;
    if (placement === 'reparti') {
      row.count = row.s0_m?.length || 1;
      delete row.s0_m;
    } else {
      // Bords gauches de départ : réguliers depuis la marge, à corriger à la main.
      const n = row.count ?? 1;
      const gap = Math.max(this.bounds?.window_gap_m ?? 0.2, 0.5);
      const margin = this.bounds?.edge_margin_m ?? 0.3;
      row.s0_m = Array.from({ length: n }, (_, k) => Math.round((margin + gap + k * (width + gap)) * 100) / 100);
      delete row.count;
    }
    row.width_m = width;
    row.placement = placement;
  }

  listText(values: number | number[] | undefined): string {
    if (values === undefined) return '';
    return (Array.isArray(values) ? values : [values]).join(' ');
  }

  setS0(row: TbLayoutRow, text: string): void {
    row.s0_m = parseList(text);
  }

  /** Une valeur : largeur commune ; plusieurs : une par fenêtre (le serveur contrôle le compte). */
  setWidths(row: TbLayoutRow, text: string): void {
    const values = parseList(text);
    row.width_m = values.length === 1 ? values[0] : values;
  }

  /** Élévation de la façade désignée : contour réel (pignon compris), cœur du
   * mur, bande enterrée, baies appliquées, et fenêtres de la saisie en cours. */
  get elevationView(): ElevationView | null {
    const fac = this.selectedFacade;
    const el = fac?.elevation;
    if (!fac || !el || !el.outline.length) return null;
    const pad = 0.5;
    const pts = el.outline.flat();
    const width = Math.max(...pts.map(p => p[0]));
    const height = Math.max(...pts.map(p => p[1]));
    const rect = (s0: number, t0: number, s1: number, t1: number, title: string): ElevationRect =>
      ({ x: s0, y: -t1, w: s1 - s0, h: t1 - t0, title });
    const buried = this.form?.buried_depth_m ?? 0;
    const preview: ElevationRect[] = [];
    const bands: ElevationRect[] = [];
    (this.selectedLayout?.rows ?? []).forEach((row, i) => {
      const t0 = Number(row.sill_m);
      const t1 = t0 + Number(row.height_m);
      if (row.placement === 'reparti') {
        bands.push(rect(0, t0, width, t1, `rangée ${i + 1} : ${row.count ?? '?'} fenêtre(s) réparties`));
        return;
      }
      (row.s0_m ?? []).forEach((s0, j) => {
        const w = Array.isArray(row.width_m) ? row.width_m[j] : row.width_m;
        if (Number.isFinite(s0) && Number.isFinite(w)) {
          preview.push(rect(s0, t0, s0 + w, t1, `rangée ${i + 1}, fenêtre ${j + 1}`));
        }
      });
    });
    const protections: ElevationRect[] = [];
    for (const p of this.selectedProtections) {
      for (const w of el.windows.filter(x => x.label === 'window')) {
        for (const r of protectionFootprint(p.family, p.params, w)) {
          protections.push(rect(r.s0, r.t0, r.s1, r.t1, p.template.label));
        }
      }
    }
    return {
      viewBox: `${-pad} ${-(height + pad)} ${width + 2 * pad} ${height + 2 * pad}`,
      outline: ringsPath(el.outline),
      core: ringsPath(el.core),
      buried: buried > 0 ? rect(-pad, 0, width + pad, Math.min(buried, height), "partie enterrée") : null,
      placed: el.windows.map(w => rect(w.s0, w.t0, w.s1, w.t1, w.label === 'window' ? 'baie appliquée' : 'porte')),
      preview,
      bands,
      protections,
    };
  }

  // ── Protections solaires (lot 16, D28 ; saisie du lot 17, D32) ───────

  /** `returnedParts` est filtré à chaque passage : suivi par position, sans
   *  quoi son bouton « Reclasser » serait recréé sous le clic (le défaut
   *  constaté au lot 16 : un élément recréé à chaque détection de changements
   *  perd le clic et la frappe). */
  trackByPoint = (_i: number, p: TbThinPart): string => p.point.join(',');
  trackByFamily = (_i: number, t: { family: string }): string => t.family;
  /** Même garde sur les champs de saisie d'une protection : suivis par nom,
   *  sinon l'`input` est remplacé sous le curseur à chaque frappe. */
  trackByName = (_i: number, f: { name: string }): string => f.name;

  /** Parois opaques proposées pour une protection : tout le catalogue opaque —
   *  les trois « Protection — … » y sont, et rien n'interdit une autre paroi. */
  get protectionWalls(): TbWallModel[] {
    return this.models.filter(m => !m.is_glazing);
  }

  private get selectedProtectionMap(): Partial<Record<TbProtectionFamily, TbProtectionParams>> {
    const g = this.selectedGroup;
    if (!g || !this.form) return {};
    return this.form.overrides[g]?.protections ?? {};
  }

  isProtectionPosed(family: TbProtectionFamily): boolean {
    return this.selectedProtectionMap[family] != null;
  }

  /** La façade désignée porte-t-elle au moins une protection saisie ? Le
   *  pourcentage protégé est alors grisé (D28 : l'un ou l'autre). */
  get hasProtections(): boolean {
    return Object.keys(this.selectedProtectionMap).length > 0;
  }

  /** Les protections posées sur la façade désignée, dans l'ordre du gabarit —
   *  ce que lisent l'élévation et la coupe. */
  get selectedProtections(): PosedProtection[] {
    const posed = this.selectedProtectionMap;
    return this.protectionTemplates
      .filter(t => posed[t.family] != null)
      .map(t => ({ family: t.family, template: t, params: posed[t.family] as TbProtectionParams }));
  }

  /** Valeurs par défaut d'une famille, paroi comprise : la paroi proposée est
   *  cherchée par NOM dans le catalogue (les identifiants dépendent de la
   *  base), et à défaut la première paroi opaque. */
  private defaultParams(t: TbProtectionTemplate): TbProtectionParams {
    const wall = this.models.find(m => m.name === t.wall_default_name && !m.is_glazing)
      ?? this.protectionWalls[0];
    return { ...t.defaults, paroi_model_id: wall?.id ?? null, k: null };
  }

  /** Pose ou retire une famille de protection sur la façade désignée. Cocher
   *  la remplit de ses valeurs par défaut, modifiables ensuite champ par
   *  champ, et retire le pourcentage protégé (D28 : l'un ou l'autre). */
  toggleProtection(t: TbProtectionTemplate, on: boolean): void {
    const g = this.selectedGroup;
    if (!g || !this.form) return;
    const ov: TbGroupOverride = { ...(this.form.overrides[g] ?? {}) };
    const posed: Partial<Record<TbProtectionFamily, TbProtectionParams>> = { ...(ov.protections ?? {}) };
    if (on) {
      posed[t.family] = this.defaultParams(t);
      delete ov.protected_pct;
    } else {
      delete posed[t.family];
    }
    if (Object.keys(posed).length) ov.protections = posed;
    else delete ov.protections;
    if (Object.keys(ov).length) this.form.overrides[g] = ov;
    else delete this.form.overrides[g];
  }

  /** Bornes d'un champ, en infobulle — celles que le serveur refusera. */
  fieldBoundsTitle(f: TbProtectionField): string {
    if (f.kind !== 'number' || f.min === undefined || f.max === undefined) return '';
    const low = f.strict_low ? `plus de ${f.min}` : `${f.min}`;
    return `De ${low} à ${f.max} ${f.unit}`.trim();
  }

  /** Infobulle du compte rendu : les protections appliquées sur cette façade,
   *  chacune décrite par ses paramètres (`protections.summarize`). */
  protectionsTitle(fac: TbFacadeReport): string {
    return (fac.protections ?? []).map(p => `${p.label} : ${p.summary}`).join(' ; ');
  }

  protGet(family: TbProtectionFamily, param: string): number | string | null {
    const params = this.selectedProtectionMap[family];
    const value = params?.[param];
    return value === undefined ? null : value;
  }

  /** Écrit un paramètre saisi. Une valeur vide retombe sur le défaut du
   *  gabarit plutôt que de partir vide au serveur, qui la refuserait. */
  protSet(family: TbProtectionFamily, param: string, raw: unknown): void {
    const g = this.selectedGroup;
    if (!g || !this.form) return;
    const template = this.protectionTemplates.find(t => t.family === family);
    const ov: TbGroupOverride = { ...(this.form.overrides[g] ?? {}) };
    const current = (ov.protections ?? {})[family];
    if (!template || !current) return;
    const field = template.fields.find(f => f.name === param);
    let value: number | string | null;
    if (param === 'k') {
      value = raw === null || raw === '' ? null : Number(raw);
    } else if (field?.kind === 'choice') {
      value = String(raw);
    } else if (raw === null || raw === '' || Number.isNaN(Number(raw))) {
      value = (template.defaults[param] ?? null) as number | string | null;
    } else {
      value = Number(raw);
    }
    const posed: Partial<Record<TbProtectionFamily, TbProtectionParams>> = { ...(ov.protections ?? {}) };
    posed[family] = { ...current, [param]: value };
    ov.protections = posed;
    this.form.overrides[g] = ov;
  }

  /** Lot 17 (D33) — remarque de maille de la façade désignée, telle que la
   *  DERNIÈRE APPLICATION l'a calculée (null : rien à signaler). Elle ne suit
   *  pas la saisie en cours : c'est le serveur qui la calcule, sur les baies
   *  réellement posées. */
  get selectedProtectionMeshAdvice(): { edge_m: number | null; advised_m: number } | null {
    const mesh = this.selectedFacade?.protection_mesh;
    return mesh?.coarse ? mesh : null;
  }

  isPerforated(family: TbProtectionFamily): boolean {
    const k = this.selectedProtectionMap[family]?.k;
    return k !== null && k !== undefined;
  }

  /** Coche « ajourée » : `k` passe de null à une valeur de départ, et retour. */
  togglePerforated(family: TbProtectionFamily, on: boolean): void {
    this.protSet(family, 'k', on ? 0.3 : null);
  }

  /** Coupe verticale à travers la première baie appliquée de la façade : le
   *  mur, la vitre, la casquette et les lames horizontales (les joues et les
   *  lames verticales sont de côté : elles se lisent sur l'élévation). w vers
   *  la droite (dehors), t vers le haut. */
  get sectionView(): SectionView | null {
    const w = this.selectedFacade?.elevation?.windows.find(x => x.label === 'window');
    const chosen = this.selectedProtections;
    if (!w || !chosen.length) return null;
    const rect = (x0: number, t0: number, x1: number, t1: number, title: string): ElevationRect =>
      ({ x: x0, y: -t1, w: x1 - x0, h: t1 - t0, title });
    const solids: ElevationRect[] = [];
    const lines: { x1: number; y1: number; x2: number; y2: number }[] = [];
    let reach = 0.5;
    let top = w.t1 + 0.5;
    let bottom = Math.max(0, w.t0 - 0.5);
    let sideOnly = false;
    for (const p of chosen) {
      const n = (k: string) => Number(p.params[k] ?? 0);
      if (p.family === 'casquette') {
        const b = w.t1 + n('e_haut');
        solids.push(rect(0, b, n('p'), b + n('epaisseur'), p.template.label));
        reach = Math.max(reach, n('p'));
        top = Math.max(top, b + n('epaisseur') + 0.3);
      } else if (p.family === 'lames' && p.params['orientation'] === 'horizontales') {
        const beta = n('beta') * Math.PI / 180;
        const depth = n('l') * Math.cos(beta);
        const rise = n('l') * Math.sin(beta);
        for (const r of protectionFootprint(p.family, p.params, w)) {
          const c = (r.t0 + r.t1) / 2;
          lines.push({ x1: n('d'), y1: -(c + rise / 2), x2: n('d') + depth, y2: -(c - rise / 2) });
          top = Math.max(top, c + 0.3);
          bottom = Math.min(bottom, c - 0.3);
        }
        reach = Math.max(reach, n('d') + depth);
      } else {
        sideOnly = true;
      }
    }
    const pad = 0.3;
    return {
      viewBox: `${-0.6 - pad} ${-(top + pad)} ${reach + 0.6 + 2 * pad} ${top - bottom + 2 * pad}`,
      wall: [rect(-0.3, bottom, 0, w.t0, 'mur'), rect(-0.3, w.t1, 0, top, 'mur')],
      glass: rect(-0.18, w.t0, -0.12, w.t1, 'vitrage'),
      solids,
      lines,
      note: sideOnly ? 'Joues et lames verticales : de côté, voir l\'élévation.' : '',
    };
  }

  // ── Parties classées en appendice (lot 12, D31) ──────────────────────

  /** Classement d'office des parties minces et basses, tel que la validation l'a fait. */
  get thinReport(): TbThinPartsReport | null {
    return (this.config?.info?.['thin_parts'] as TbThinPartsReport | undefined) ?? null;
  }

  /** Parties rendues par l'utilisateur — les seules qu'il peut reclasser. */
  get returnedParts(): TbThinPart[] {
    return (this.thinReport?.given_back ?? []).filter(p => p.reason === 'utilisateur');
  }

  thinLabel(p: TbThinPart): string {
    if (p.kind === 'basse') return `partie basse, ${p.height_m ?? '?'} m de haut (sous h_min)`;
    if (p.level === 2) {
      return `élément mince mesuré par rayons, ≈ ${p.width_m ?? '?'} m d'épaisseur à ${p.z_m ?? '?'} m de haut, `
        + 'coupé au plan du nu (sous e_min)';
    }
    return `élément mince, ≈ ${p.width_m ?? '?'} m d'épaisseur sur ${p.length_m ?? '?'} m (sous e_min)`;
  }

  /** Rend la partie au volume chauffé (`heated`), ou l'y reclasse. Le serveur
   *  reconstruit l'enveloppe de base et réapplique la configuration. */
  setPartHeated(p: TbThinPart, heated: boolean): void {
    if (!this.studyId || this.busy) return;
    const studyId = this.studyId;
    this.busy = true;
    this.error = '';
    this.message = '';
    this.api.setThinPartHeated(studyId, p.point, heated).subscribe({
      next: res => {
        this.busy = false;
        if (this.studyId !== studyId) return;
        this.applyResponse(res);
        this.message = heated
          ? 'Partie rendue au volume chauffé : enveloppe reconstruite. Ombrage et résultats sont à recalculer.'
          : 'Partie reclassée en appendice : enveloppe reconstruite. Ombrage et résultats sont à recalculer.';
        this.selector?.open();
      },
      error: err => {
        this.busy = false;
        this.error = err?.error?.error ?? "Le classement n'a pas pu être modifié.";
      },
    });
  }

  /** L'élévation est recalculée à chaque détection : suivi par position. */
  trackByIndex = (i: number): number => i;

  // ── Vue 3D ───────────────────────────────────────────────────────────

  colorFor = (i: number): string => {
    const t = this.viewTriangles[i];
    if (!t) return '--border';
    if (this.selectedGroup && t.group === this.selectedGroup) return '--danger';
    return FAMILY_COLORS[familyOf(t.group)];
  };

  onTriangleClick(i: number): void {
    const wall = wallOf(this.viewTriangles[i]?.group ?? null);
    this.selectGroup(wall === this.selectedGroup ? null : wall);
  }

  selectGroup(group: string | null): void {
    this.selectedGroup = group;
    this.viewer?.repaint();
  }

  // ── Aides à la saisie ────────────────────────────────────────────────

  applyProfile(): void {
    const p = this.ventilationProfiles.find(x => x.id === this.profileId);
    if (!p || !this.form) return;
    this.form.ventilation = {
      ...this.form.ventilation,
      mode: 'rate',
      rate_vol_h: p.tauxRenouvellementVolH,
      heat_recovery: p.etaRecup,
    };
  }

  applySuggestion(): void {
    const s = this.config?.suggestion;
    if (!s || !this.form) return;
    this.form.wall_model_id = s.wall_model_id ?? this.form.wall_model_id;
    this.form.roof_model_id = s.roof_model_id ?? this.form.roof_model_id;
    this.form.floor_model_id = s.floor_model_id ?? this.form.floor_model_id;
  }

  // ── Écriture ─────────────────────────────────────────────────────────

  apply(): void {
    if (!this.studyId || !this.form || this.busy) return;
    const studyId = this.studyId;
    this.busy = true;
    this.error = '';
    this.message = '';
    this.api.configureBuilding(studyId, clone(this.form)).subscribe({
      next: res => {
        this.busy = false;
        if (this.studyId !== studyId) return;
        this.applyResponse(res);
        const o = res.building.openings;
        if (!res.changed) {
          this.message = "Configuration inchangée : rien n'a été réécrit.";
          return;
        }
        this.message = o
          ? `Configuration appliquée : ${o.windows} baie(s) insérée(s), ${o.obtained_pct} % de vitrage obtenu ` +
            `pour ${o.requested_pct} % demandé. Ombrage et résultats sont à recalculer.`
          : 'Configuration appliquée.';
        // L'état de l'étude (étape « Bâtiment ») a changé : le résumé se met à jour.
        this.selector?.open();
      },
      error: err => {
        this.busy = false;
        this.error = err?.error?.error ?? "La configuration n'a pas pu être appliquée.";
      },
    });
  }
}
