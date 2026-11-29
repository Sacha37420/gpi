import { Component, OnDestroy, ViewChild, effect } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { TbStudySelectorComponent } from '../tb_study_selector.component';
import { TbSelectionService } from '../tb_selection.service';
import {
  TbStudiedBuilding, TbEnvironmentResponse, TbSceneUpdate, TbThinPartsReport, ThermalBalanceService, ThermalJob,
} from '../../../services/thermal_balance_service';
import { EnvSceneComponent } from '../../../components/thermal/env-scene/env-scene.component';
import { EnvironmentMesh, EnvironmentObject, SelectionProposal } from '../../../components/thermal/building.types';
import { TbSourceKey, TbSourcesComponent, envSourceKeys } from '../../../components/thermal/tb_sources.component';

const POLL_INTERVAL_MS = 2000;

/** Au-delà, le point moyen a bougé depuis la génération : même seuil que
 *  `studies.MOVE_THRESHOLD_M` côté serveur. */
const MOVED_WARNING_M = 5;

/** Libellés lisibles de la provenance d'un objet. */
const ORIGIN_LABELS: Record<string, string> = {
  'bdtopo+lidar': 'BD TOPO recalée sur le LiDAR HD, toit relevé',
  'lidar': 'LiDAR HD seul (absent de la BD TOPO)',
  'bdtopo': 'BD TOPO (toit non relevé : hauteur de l\'attribut, toit plat)',
  'osm': 'OpenStreetMap (hauteur de l\'attribut ou forfaitaire, toit plat)',
  'bdtopo-osm': 'BD TOPO / OpenStreetMap',
  'ign': 'IGN RGE ALTI',
  'open-meteo': 'Open-Meteo Elevation (Copernicus DEM)',
};

type ClickMode = 'compose' | 'inspect';

function distanceM(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const r = 6371008.8;
  const toRad = (d: number) => d * Math.PI / 180;
  const dphi = toRad(lat2 - lat1);
  const dlambda = toRad(lon2 - lon1);
  const a = Math.sin(dphi / 2) ** 2 + Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dlambda / 2) ** 2;
  return 2 * r * Math.asin(Math.min(1, Math.sqrt(a)));
}

function sameIds(a: number[], b: number[]): boolean {
  if (a.length !== b.length) return false;
  const sa = [...a].sort((x, y) => x - y);
  const sb = [...b].sort((x, y) => x - y);
  return sa.every((v, i) => v === sb[i]);
}

/**
 * Page Environnement — première étape du parcours.
 *
 * En tête, le sélecteur et son résumé (lot 1), qui ne bougent pas. Dessous
 * (lot 2a) : la génération de l'environnement autour du point moyen de
 * l'étude, son avancement, la scène 3D, et la composition du bâtiment
 * étudié — proposée automatiquement (D2), ajustée au clic, puis validée.
 *
 * Cette page écrit : sa route porte `RoleGuard` et `ROLES_SAISIE`. three.js
 * entre par `EnvSceneComponent`, donc dans le chunk différé de cette page et
 * jamais dans le bundle initial.
 */
@Component({
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, TbStudySelectorComponent, EnvSceneComponent, TbSourcesComponent],
  templateUrl: './tb_environment.component.html',
})
export class TbEnvironmentComponent implements OnDestroy {
  @ViewChild(TbStudySelectorComponent) private selector?: TbStudySelectorComponent;

  studyId: number | null = null;
  env: EnvironmentMesh | null = null;
  building: TbStudiedBuilding | null = null;
  job: ThermalJob | null = null;
  radiusBounds: [number, number] = [10, 250];

  loading = false;
  busy = false;
  error = '';
  message = '';

  // Paramètres de génération.
  radius = 150;
  includeVegetation = true;
  includeTerrain = true;

  // Scène.
  clickMode: ClickMode = 'compose';
  /** Sélection en cours de composition : bâtiments qui formeront le bâtiment étudié. */
  workingIds: number[] = [];
  /** Objet consulté en mode « obstacles ». */
  focusedId: number | null = null;
  showTexture = true;

  private pollHandle?: ReturnType<typeof setInterval>;

  constructor(public selection: TbSelectionService, private api: ThermalBalanceService) {
    // Chaque ouverture d'étude (choix d'un bâtiment, retour sur la page,
    // réouverture après une génération) recharge la scène ; une sélection
    // effacée la vide.
    effect(() => {
      const opened = this.selection.opened();
      const studyId = opened?.study.id ?? null;
      if (studyId === null) {
        this.clear();
      } else {
        this.load(studyId, studyId !== this.studyId);
      }
    });
  }

  ngOnDestroy(): void {
    this.stopPoll();
  }

  // ── Lecture ──────────────────────────────────────────────────────────

  private clear(): void {
    this.stopPoll();
    this.studyId = null;
    this.env = null;
    this.building = null;
    this.job = null;
    this.workingIds = [];
    this.setFocus(null);
    this.error = '';
    this.message = '';
  }

  private load(studyId: number, resetSelection: boolean): void {
    if (resetSelection) {
      this.stopPoll();
      this.env = null;
      this.building = null;
      this.job = null;
      this.message = '';
    }
    this.studyId = studyId;
    this.loading = true;
    this.error = '';
    this.api.getEnvironment(studyId).subscribe({
      next: res => {
        this.loading = false;
        if (this.studyId !== studyId) return;
        this.apply(res, true);
      },
      error: err => {
        this.loading = false;
        this.error = err?.error?.error ?? "L'environnement n'a pas pu être lu.";
      },
    });
  }

  private apply(res: TbEnvironmentResponse, resetSelection: boolean): void {
    this.radiusBounds = res.radius_bounds;
    this.job = res.job;
    if (res.environment?.generation?.radius_m) {
      this.radius = res.environment.generation.radius_m;
      this.includeVegetation = res.environment.generation.include_vegetation ?? this.includeVegetation;
      this.includeTerrain = res.environment.generation.include_terrain ?? this.includeTerrain;
    }
    this.applyScene({ ok: true, environment: res.environment as EnvironmentMesh, building: res.building },
      resetSelection);
    if (this.jobActive) this.startPoll();
  }

  /** La scène ne reconstruit sa géométrie que si l'environnement change de
   *  génération ; un changement de statut la repeint seulement. */
  private applyScene(update: TbSceneUpdate, resetSelection: boolean): void {
    this.env = update.environment ?? null;
    this.building = update.building;
    if (resetSelection) {
      const studied = this.studiedIds;
      this.workingIds = studied.length ? studied : [...(this.proposal?.object_ids ?? [])];
      this.setFocus(null);
    } else {
      // Un objet retiré ne peut plus faire partie de la sélection.
      const usable = new Set(this.objects.filter(o => o.kind === 'building' && o.status !== 'removed').map(o => o.id));
      this.workingIds = this.workingIds.filter(id => usable.has(id));
    }
  }

  // ── Dérivés ──────────────────────────────────────────────────────────

  get objects(): EnvironmentObject[] {
    return this.env?.objects ?? [];
  }

  get proposal(): SelectionProposal | null {
    return this.env?.proposal ?? null;
  }

  get studiedIds(): number[] {
    return this.objects.filter(o => o.status === 'studied').map(o => o.id);
  }

  /** Lot 12 (D31) — parties classées d'office en appendice à la validation. */
  get thinParts(): TbThinPartsReport | null {
    return (this.building?.info?.['thin_parts'] as TbThinPartsReport | undefined) ?? null;
  }

  get removedObjects(): EnvironmentObject[] {
    return this.objects.filter(o => o.status === 'removed');
  }

  /** Sources des données de la scène, d'après ce qu'elle porte réellement. */
  get sourceKeys(): TbSourceKey[] {
    return envSourceKeys(this.env);
  }

  get focused(): EnvironmentObject | null {
    return this.objects.find(o => o.id === this.focusedId) ?? null;
  }

  /** Toujours le même tableau tant que rien ne change : un tableau neuf à chaque
   *  détection de changements ferait repeindre toute la scène en boucle. */
  get sceneSelectedIds(): number[] {
    return this.clickMode === 'compose' ? this.workingIds : this.focusSelection;
  }

  private focusSelection: number[] = [];

  private setFocus(id: number | null): void {
    this.focusedId = id;
    this.focusSelection = id !== null ? [id] : [];
  }

  get jobActive(): boolean {
    return !!this.job && (this.job.status === 'PENDING' || this.job.status === 'RUNNING');
  }

  /** La sélection affichée diffère du bâtiment validé. */
  get selectionDirty(): boolean {
    return !sameIds(this.workingIds, this.building?.object_ids ?? []);
  }

  get selectionIsProposal(): boolean {
    return !!this.proposal && sameIds(this.workingIds, this.proposal.object_ids);
  }

  /** Distance (m) entre le centre de la génération et le point moyen actuel. */
  get movedSinceGeneration(): number | null {
    const center = this.env?.generation?.center;
    const study = this.selection.opened()?.study;
    if (!center || study?.latitude == null || study?.longitude == null) return null;
    const d = distanceM(center.latitude, center.longitude, study.latitude, study.longitude);
    return d > MOVED_WARNING_M ? d : null;
  }

  count(kind: string, status?: string): number {
    return this.objects.filter(o => o.kind === kind && (!status || o.status === status)).length;
  }

  originLabel(origin: string): string {
    return ORIGIN_LABELS[origin] ?? origin;
  }

  num(obj: EnvironmentObject, key: string): number | null {
    const v = obj.info?.[key];
    return typeof v === 'number' ? v : null;
  }

  text(obj: EnvironmentObject, key: string): string | null {
    const v = obj.info?.[key];
    return v === null || v === undefined || v === '' ? null : String(v);
  }

  /** Recalage d'une emprise BD TOPO sur le LiDAR, en clair. */
  shiftLabel(obj: EnvironmentObject): string | null {
    const s = obj.info?.['shift_m'] as number[] | undefined;
    if (!s || s.length !== 2) return null;
    return `${Math.hypot(s[0], s[1]).toFixed(1)} m (est ${s[0].toFixed(1)}, nord ${s[1].toFixed(1)})`;
  }

  /** Décalage global des emprises BD TOPO, en mètres, ou null. */
  get globalShift(): number | null {
    const s = this.env?.generation?.stats?.['global_shift_m'] as number[] | undefined;
    return s && s.length === 2 ? Math.hypot(s[0], s[1]) : null;
  }

  objectLabel(obj: EnvironmentObject): string {
    const kind = obj.kind === 'building' ? 'Bâtiment' : obj.kind === 'vegetation' ? 'Végétation' : 'Terrain';
    return `${kind} #${obj.id}`;
  }

  // ── Scène ────────────────────────────────────────────────────────────

  onObjectClick(obj: EnvironmentObject): void {
    this.message = '';
    if (this.clickMode === 'inspect') {
      this.setFocus(this.focusedId === obj.id ? null : obj.id);
      return;
    }
    // Composition : seuls les bâtiments présents comptent. Un clic tombé sur le
    // terrain ou un arbre entre deux bâtiments ne touche pas à la sélection.
    if (obj.kind !== 'building') return;
    if (obj.status === 'removed') {
      this.message = `Le bâtiment #${obj.id} a été retiré de la scène : restaurez-le d'abord (mode « Obstacles »).`;
      return;
    }
    this.workingIds = this.workingIds.includes(obj.id)
      ? this.workingIds.filter(id => id !== obj.id)
      : [...this.workingIds, obj.id];
  }

  setClickMode(mode: ClickMode): void {
    this.clickMode = mode;
    this.setFocus(null);
  }

  resetToProposal(): void {
    this.workingIds = [...(this.proposal?.object_ids ?? [])];
  }

  resetToValidated(): void {
    this.workingIds = [...(this.building?.object_ids ?? [])];
  }

  clearSelection(): void {
    this.workingIds = [];
  }

  // ── Écritures ────────────────────────────────────────────────────────

  generate(): void {
    if (!this.studyId || this.busy || this.jobActive) return;
    if (this.env && !confirm(
      "Régénérer remplace l'environnement actuel : les obstacles retirés reviennent, le bâtiment " +
      "étudié est à choisir de nouveau (la saisie de l'étape Bâtiment est gardée, et lui sera " +
      "appliquée) et les résultats sont périmés. Continuer ?")) {
      return;
    }
    this.busy = true;
    this.error = '';
    this.message = '';
    this.api.generateEnvironment({
      study_id: this.studyId, radius_m: this.radius,
      include_vegetation: this.includeVegetation, include_terrain: this.includeTerrain,
    }).subscribe({
      next: res => {
        this.busy = false;
        this.job = res.job;
        this.startPoll();
      },
      error: err => {
        this.busy = false;
        this.error = err?.error?.error ?? 'La génération n\'a pas pu être lancée.';
      },
    });
  }

  validateSelection(): void {
    if (!this.studyId || this.busy || !this.workingIds.length) return;
    const studyId = this.studyId;
    const n = this.workingIds.length;
    this.busy = true;
    this.error = '';
    this.message = '';
    this.api.selectBuilding(studyId, this.workingIds).subscribe({
      next: res => {
        this.busy = false;
        if (this.studyId !== studyId) return;
        this.applyScene(res, true);
        this.message = n > 1
          ? `Bâtiment étudié validé : ${n} emprises réunies en une seule enveloppe.`
          : 'Bâtiment étudié validé.';
        // L'état de l'étude (étape « Bâtiment ») a changé : le résumé se met à jour.
        this.selector?.open();
      },
      error: err => {
        this.busy = false;
        this.error = err?.error?.error ?? 'La sélection n\'a pas pu être validée.';
      },
    });
  }

  setStatus(ids: number[], status: 'active' | 'removed'): void {
    if (!this.studyId || this.busy) return;
    const studyId = this.studyId;
    this.busy = true;
    this.error = '';
    this.message = '';
    this.api.setObjectsStatus(studyId, ids, status).subscribe({
      next: res => {
        this.busy = false;
        if (this.studyId !== studyId) return;
        this.applyScene(res, false);
        this.message = status === 'removed'
          ? `${ids.length} objet(s) retiré(s) des obstacles.`
          : `${ids.length} objet(s) restauré(s).`;
        if (this.building) this.message += ' Enveloppe du bâtiment étudié recalculée (murs mitoyens).';
      },
      error: err => {
        this.busy = false;
        this.error = err?.error?.error ?? 'La mise à jour a échoué.';
      },
    });
  }

  // ── Suivi de la tâche ────────────────────────────────────────────────

  private startPoll(): void {
    this.stopPoll();
    const job = this.job;
    if (!job) return;
    this.pollHandle = setInterval(() => {
      this.api.getJob(job.id).subscribe({
        next: res => {
          if (this.job?.id !== job.id) return;
          this.job = res.job;
          if (res.job.status === 'DONE') {
            this.stopPoll();
            this.message = 'Environnement généré.';
            // Réouvrir l'étude met à jour son résumé (repère, « à revoir »,
            // étapes) et, par l'effet du constructeur, recharge la scène.
            if (this.selector) this.selector.open();
            else if (this.studyId) this.load(this.studyId, true);
          } else if (res.job.status === 'ERROR') {
            this.stopPoll();
          }
        },
        error: err => {
          this.stopPoll();
          this.error = err?.status === 404
            ? 'La tâche a disparu : l\'étude a probablement été supprimée entre-temps.'
            : 'Le suivi de la tâche a échoué ; rechargez la page pour le reprendre.';
        },
      });
    }, POLL_INTERVAL_MS);
  }

  private stopPoll(): void {
    if (this.pollHandle) {
      clearInterval(this.pollHandle);
      this.pollHandle = undefined;
    }
  }
}
