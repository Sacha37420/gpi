import { Component, ElementRef, OnDestroy, ViewChild, effect } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterLink } from '@angular/router';
import { NgxEchartsDirective } from 'ngx-echarts';
import * as echarts from 'echarts/core';
import type { EChartsCoreOption } from 'echarts/core';
import { LineChart } from 'echarts/charts';
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import { TbStudySelectorComponent } from '../tb_study_selector.component';
import { TbSelectionService } from '../tb_selection.service';
import { MeshViewerComponent } from '../../../components/thermal/mesh-viewer/mesh-viewer.component';
import {
  TbFluxSeasonKey, TbLegendComponent, fluxColor, resolveFluxStops,
} from '../../../components/thermal/tb_legend.component';
import type { EnvironmentMesh } from '../../../components/thermal/building.types';
import {
  TbSourceKey, TbSourcesComponent, envSourceKeys, weatherSourceKeys,
} from '../../../components/thermal/tb_sources.component';
import {
  TbDegreeHours, TbResult, TbResultsResponse, TbRunPrerequisite, ThermalBalanceService, ThermalJob,
} from '../../../services/thermal_balance_service';

// Comme la page Météo : le cœur d'ECharts vient de `provideEchartsCore`, les
// modules de la courbe de sol s'enregistrent ici, dans le chunk différé.
echarts.use([LineChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer]);

const POLL_INTERVAL_MS = 2000;

const STEP_ROUTES: Record<TbRunPrerequisite['step'], { path: string; label: string }> = {
  environment: { path: '/app/thermal-balance/environment', label: 'Environnement' },
  building: { path: '/app/thermal-balance/building', label: 'Bâtiment' },
  weather: { path: '/app/thermal-balance/weather', label: 'Météo' },
};

const SEASON_LABELS: Record<string, string> = { winter: 'hiver', summer: 'été' };

type SceneTriangle = { v: [number, number, number] };

interface DegreeHoursRow {
  threshold: string;
  total: number;
  bySeason: { label: string; value: number }[];
}

/** Triangle désigné au clic dans la vue. */
interface PickedTriangle {
  index: number;
  group: string | null;
  area_m2: number;
  adiabatic: boolean;
  /** Lot 12 — appendice : hors du volume chauffé, aucun flux vers l'air. */
  appendage: boolean;
  winter: number;
  summer: number;
}

/**
 * Page Calcul et résultats — quatrième étape du parcours (lot 6).
 *
 * En tête, le sélecteur. Dessous : ce qui manque pour lancer, le lancement —
 * une tâche, suivie comme la génération et la météo, y compris après une
 * navigation —, puis le dernier résultat : besoins, intégrales de
 * température, bilan par poste et bouclage, avertissements, et la vue 3D du
 * bâtiment dans son environnement, colorée par le flux de chaque triangle.
 *
 * **Réservée à l'ADMIN**, comme tout le module (`RoleGuard`, cf routes.ts ;
 * le serveur refuse en 403 tout autre rôle, lecture comprise). Le chemin
 * « lecture seule » (`can_write` faux : étude consultée sans être ouverte,
 * pas de bouton de lancement) est conservé par prudence, mais le serveur rend
 * désormais `can_write` vrai à quiconque passe son contrôle.
 *
 * three.js n'entre que par `mesh-viewer`, dans le chunk différé de cette page.
 * Aucune courbe : la série horaire reste sur le serveur.
 */
@Component({
  standalone: true,
  imports: [CommonModule, RouterLink, NgxEchartsDirective, TbStudySelectorComponent, MeshViewerComponent,
    TbLegendComponent, TbSourcesComponent],
  templateUrl: './tb_run.component.html',
})
export class TbRunComponent implements OnDestroy {
  @ViewChild(TbStudySelectorComponent) private selector?: TbStudySelectorComponent;
  @ViewChild(MeshViewerComponent) private viewer?: MeshViewerComponent;
  /** L'élément hôte du viewer porte `.tb-theme` : c'est là que se résolvent
   *  les arrêts du dégradé des flux (lot 10). */
  @ViewChild(MeshViewerComponent, { read: ElementRef }) private viewerEl?: ElementRef<HTMLElement>;

  readonly stepRoutes = STEP_ROUTES;
  /** Nom français d'une étiquette de saison du calcul (`winter`, `summer`). */
  seasonLabel(key: string): string {
    return Object.prototype.hasOwnProperty.call(SEASON_LABELS, key) ? SEASON_LABELS[key] : key;
  }

  studyId: number | null = null;
  canWrite = false;
  missing: TbRunPrerequisite[] = [];
  ready = false;
  shadingStale = false;
  result: TbResult | null = null;
  degreeHours: DegreeHoursRow[] = [];
  /** Lot 11 — la courbe T(profondeur, année) de la colonne de sol. Recalculée
   *  seulement à la réception d'un résultat : un objet neuf à chaque détection
   *  de changements ferait redessiner la courbe en boucle. */
  groundChart: EChartsCoreOption | null = null;
  job: ThermalJob | null = null;

  loading = false;
  busy = false;
  error = '';
  message = '';

  // Vue 3D.
  season: TbFluxSeasonKey = 'winter';
  env: EnvironmentMesh | null = null;
  envNote = '';
  vertices: number[][] = [];
  triangles: SceneTriangle[] = [];
  picked: PickedTriangle | null = null;
  private nContext = 0;
  private contextKind = new Uint8Array(0);
  private adiabatic = new Set<number>();
  private appendage = new Set<number>();

  private pollHandle?: ReturnType<typeof setInterval>;
  private themeObserver?: MutationObserver;

  constructor(public selection: TbSelectionService, private api: ThermalBalanceService) {
    // Étude ouverte (contributeur) ou seulement consultée (lecture seule).
    // `opened()` est lu tel quel, pas réduit à son id : chaque réouverture
    // (retour sur la page, fin d'un calcul) doit recharger les résultats.
    effect(() => {
      const opened = this.selection.opened();
      const studyId = opened?.study.id ?? this.selection.consulted();
      if (studyId === null) {
        this.clear();
      } else {
        this.load(studyId);
      }
    });
    // three.js lit les couleurs au moment de peindre : une bascule de thème
    // clair / sombre (`.app-dark` sur <html>) demande de repeindre.
    this.themeObserver = new MutationObserver(() => this.viewer?.repaint());
    this.themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
  }

  ngOnDestroy(): void {
    this.stopPoll();
    this.themeObserver?.disconnect();
  }

  // ── Lecture ──────────────────────────────────────────────────────────

  private clear(): void {
    this.stopPoll();
    this.studyId = null;
    this.result = null;
    this.degreeHours = [];
    this.groundChart = null;
    this.job = null;
    this.missing = [];
    this.ready = false;
    this.env = null;
    this.clearScene();
    this.error = '';
    this.message = '';
  }

  private load(studyId: number): void {
    if (studyId !== this.studyId) {
      this.stopPoll();
      this.result = null;
      this.degreeHours = [];
      this.groundChart = null;
      this.job = null;
      this.env = null;
      this.clearScene();
      this.message = '';
    }
    this.studyId = studyId;
    this.loading = true;
    this.error = '';
    this.api.getResults(studyId).subscribe({
      next: res => {
        this.loading = false;
        if (this.studyId !== studyId) return;
        this.apply(res);
      },
      error: err => {
        this.loading = false;
        this.error = err?.error?.error ?? "Les résultats n'ont pas pu être lus.";
      },
    });
  }

  private apply(res: TbResultsResponse): void {
    this.canWrite = res.can_write;
    this.missing = res.prerequisites.missing;
    this.ready = res.prerequisites.ready;
    this.shadingStale = res.prerequisites.shading_stale;
    this.job = res.job;
    this.result = res.result;
    this.degreeHours = TbRunComponent.degreeHoursOf(res.result);
    this.groundChart = TbRunComponent.groundChartOf(res.result);
    this.picked = null;
    if (this.jobActive) this.startPoll();
    if (!this.result) {
      this.clearScene();
      return;
    }
    if (this.env && this.env.id === res.study_id) {
      this.buildScene();
    } else {
      this.loadEnvironment(res.study_id);
    }
  }

  /** L'environnement ne sert que de décor : sans lui, la vue montre le
   *  bâtiment seul. */
  private loadEnvironment(studyId: number): void {
    this.buildScene();
    this.api.getEnvironment(studyId).subscribe({
      next: res => {
        if (this.studyId !== studyId) return;
        this.env = res.environment;
        this.buildScene();
      },
      error: () => { this.envNote = "L'environnement n'a pas pu être lu : le bâtiment est montré seul."; },
    });
  }

  // ── Dérivés ──────────────────────────────────────────────────────────

  get jobActive(): boolean {
    return !!this.job && (this.job.status === 'PENDING' || this.job.status === 'RUNNING');
  }

  /** Lot 11 : la courbe de la colonne de sol — une série par profondeur,
   *  moyennes journalières, datées depuis le premier point de la série. */
  private static groundChartOf(result: TbResult | null): EChartsCoreOption | null {
    const ground = result?.params.ground;
    if (!ground?.daily?.t_c?.length) return null;
    const first = result?.params.series?.first ? new Date(result.params.series.first) : null;
    const labels = Array.from({ length: ground.daily.days }, (_v, d) => {
      if (!first) return `j${d + 1}`;
      const date = new Date(first.getTime() + d * 86_400_000);
      return date.toLocaleDateString('fr-FR', { day: 'numeric', month: 'short' });
    });
    // Toutes les profondeurs stockées ne se tracent pas : cinq suffisent à
    // lire l'amortissement et le déphasage, la grille complète reste au
    // résultat.
    const shown = [0.5, 1.0, 2.0, 5.0, 10.0];
    const series = ground.daily.depths_m
      .map((depth, i) => ({ depth, values: ground.daily.t_c[i] }))
      .filter(s => shown.includes(s.depth))
      .map(s => ({
        name: `${s.depth} m`,
        type: 'line' as const,
        showSymbol: false,
        data: s.values,
      }));
    return {
      tooltip: { trigger: 'axis', valueFormatter: (v: unknown) => `${v} °C` },
      legend: { top: 0 },
      grid: { left: 48, right: 16, top: 28, bottom: 24 },
      xAxis: { type: 'category', data: labels },
      yAxis: { type: 'value', name: '°C', nameGap: 8 },
      series,
    };
  }

  /** Calculé à la réception du résultat, pas à chaque détection de changements. */
  private static degreeHoursOf(result: TbResult | null): DegreeHoursRow[] {
    const dh: Record<string, TbDegreeHours> = result?.indicators.degree_hours ?? {};
    return Object.keys(dh).sort((a, b) => Number(a) - Number(b)).map(key => ({
      threshold: key,
      total: dh[key].total_ch,
      bySeason: Object.entries(dh[key].by_season).map(([k, v]) => ({ label: SEASON_LABELS[k] ?? k, value: v })),
    }));
  }

  get seasonBounds(): [[number, number], [number, number]] | null {
    return this.result?.params.series?.seasons?.[this.season] ?? null;
  }

  get fluxSeason() {
    return this.result ? this.result.flux[this.season] : null;
  }

  /** Lot 16 — solaire transmis par façade (`mur_3` → « mur 3 »), dans l'ordre des murs. */
  get solarByFacade(): { label: string; kwh: number }[] {
    const byFacade = this.result?.indicators.solar_transmitted_by_facade_kwh ?? {};
    return Object.entries(byFacade)
      .map(([group, kwh]) => ({
        label: group.replace(/^mur_/, '').replace('ressaut_', 'ressaut ').replace(/^(\d+)/, 'mur $1'),
        kwh,
      }));
  }

  /** Sources de ce que montre le résultat : la météo du calcul, et le décor
   *  quand il est affiché. L'orthophoto n'y entre que sur le chemin LiDAR, où
   *  elle a donné l'albédo du sol (la vue ne la drape pas). */
  get sourceKeys(): TbSourceKey[] {
    const keys = weatherSourceKeys(this.result?.params.weather?.source);
    const env = this.env;
    if (env && !this.envNote && this.nContext > 0) {
      const lidar = env.generation?.source === 'lidar';
      keys.push(...envSourceKeys(env).filter(k => k !== 'ign-ortho' || lidar));
    }
    return keys;
  }

  // ── Vue 3D ───────────────────────────────────────────────────────────

  private clearScene(): void {
    this.vertices = [];
    this.triangles = [];
    this.nContext = 0;
    this.contextKind = new Uint8Array(0);
    this.adiabatic = new Set();
    this.appendage = new Set();
    this.picked = null;
    this.envNote = '';
  }

  /** Décor (obstacles actifs, terrain, végétation — sans les objets du
   *  bâtiment étudié, que remplace son enveloppe configurée) puis le maillage
   *  **qui a produit les flux**, rendu avec eux : l'ordre de ses triangles est
   *  celui des tableaux de flux, même si le bâtiment a changé depuis. */
  private buildScene(): void {
    const result = this.result;
    const mesh = result?.flux.mesh;
    if (!result || !mesh) {
      this.clearScene();
      return;
    }
    const vertices: number[][] = [];
    const triangles: SceneTriangle[] = [];
    const kinds: number[] = [];
    this.envNote = '';
    const env = this.env;
    if (env) {
      const generated = env.generation?.generated_at ?? null;
      if (generated && result.computed_at && generated > result.computed_at) {
        // Régénéré après le calcul : le repère a pu changer, le décor tomberait à côté.
        this.envNote = "L'environnement a été régénéré après ce calcul : le bâtiment est montré seul.";
      } else {
        for (const obj of env.objects ?? []) {
          if (obj.status === 'studied' || obj.status === 'removed') continue;
          const offset = vertices.length;
          for (const v of obj.vertices) vertices.push(v);
          for (const t of obj.triangles) {
            triangles.push({ v: [t.v[0] + offset, t.v[1] + offset, t.v[2] + offset] });
            kinds.push(obj.kind === 'terrain' ? 1 : obj.kind === 'vegetation' ? 2 : 0);
          }
        }
      }
    }
    this.nContext = triangles.length;
    this.contextKind = Uint8Array.from(kinds);
    const offset = vertices.length;
    for (const v of mesh.vertices) vertices.push(v);
    for (const t of mesh.triangles) triangles.push({ v: [t[0] + offset, t[1] + offset, t[2] + offset] });
    this.adiabatic = new Set(result.flux.adiabatic);
    this.appendage = new Set(result.flux.appendage ?? []);
    this.vertices = vertices;
    this.triangles = triangles;
  }

  // Arrêts du dégradé, résolus sur l'hôte du viewer (qui porte `.tb-theme`)
  // au premier triangle peint, puis mis en cache jusqu'au prochain changement
  // de saison (lot 10) : résoudre les variables CSS à chaque triangle
  // multiplierait les getComputedStyle par le nombre de triangles.
  private fluxStops: { stops: string[]; above: string } | null = null;

  colorFor = (index: number): string => {
    if (index < this.nContext) {
      const kind = this.contextKind[index];
      return kind === 1 ? '--flux-context-ground' : kind === 2 ? '--flux-context-veg' : '--flux-context';
    }
    const j = index - this.nContext;
    if (this.adiabatic.has(j)) return '--flux-mitoyen';
    if (this.appendage.has(j)) return '--flux-appendice';
    const season = this.fluxSeason;
    if (!season) return '--flux-context';
    const host = this.viewerEl?.nativeElement;
    if (!host) return '--flux-context';
    this.fluxStops ??= resolveFluxStops(host, this.season);
    return fluxColor(season.values[j] ?? 0, season.scale, this.fluxStops.stops, this.fluxStops.above);
  };

  setSeason(season: TbFluxSeasonKey): void {
    if (season === this.season) return;
    this.season = season;
    this.fluxStops = null;
    this.viewer?.repaint();
  }

  onTriangleClick(index: number): void {
    const result = this.result;
    if (!result?.flux.mesh || index < this.nContext) {
      this.picked = null;
      return;
    }
    const j = index - this.nContext;
    this.picked = {
      index: j,
      group: result.flux.mesh.groups[j] ?? null,
      area_m2: result.flux.area_m2[j],
      adiabatic: this.adiabatic.has(j),
      appendage: this.appendage.has(j),
      winter: result.flux.winter.values[j],
      summer: result.flux.summer.values[j],
    };
  }

  // ── Lancement ────────────────────────────────────────────────────────

  run(): void {
    if (!this.studyId || this.busy || this.jobActive || !this.canWrite) return;
    this.busy = true;
    this.error = '';
    this.message = '';
    this.api.runCalculation(this.studyId).subscribe({
      next: res => {
        this.busy = false;
        this.job = res.job;
        this.startPoll();
      },
      error: err => {
        this.busy = false;
        this.error = err?.error?.error ?? "Le calcul n'a pas pu être lancé.";
        if (err?.error?.missing) {
          this.missing = err.error.missing;
          this.ready = false;
        }
        // Une tâche de cette étude occupe déjà la plateforme : on en reprend le suivi.
        if (err?.error?.job) {
          this.job = err.error.job;
          if (this.jobActive) this.startPoll();
        }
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
            this.message = 'Calcul terminé.';
            // Réouvrir l'étude met à jour son résumé (étape « Résultats ») et,
            // par l'effet du constructeur, recharge les résultats. Une étude
            // seulement consultée se recharge directement.
            if (this.selector && this.selection.opened()) this.selector.open();
            else if (this.studyId) this.load(this.studyId);
          } else if (res.job.status === 'ERROR') {
            this.stopPoll();
          }
        },
        error: err => {
          this.stopPoll();
          this.error = err?.status === 404
            ? "La tâche a disparu : l'étude a probablement été supprimée entre-temps."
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
