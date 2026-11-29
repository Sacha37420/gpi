import { Component, OnDestroy, ViewChild, effect } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { NgxEchartsDirective } from 'ngx-echarts';
import * as echarts from 'echarts/core';
import type { EChartsCoreOption } from 'echarts/core';
import { LineChart } from 'echarts/charts';
import { DataZoomComponent, GridComponent, LegendComponent, MarkLineComponent, TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import { TbStudySelectorComponent } from '../tb_study_selector.component';
import { TbSelectionService } from '../tb_selection.service';
import {
  TbWeather, TbWeatherBounds, TbWeatherResponse, TbWeatherSource, ThermalBalanceService, ThermalJob,
} from '../../../services/thermal_balance_service';
import { TbSourceKey, TbSourcesComponent, weatherSourceKeys } from '../../../components/thermal/tb_sources.component';

// `provideEchartsCore` (app.config.ts) ne fournit que le cœur d'ECharts, sans
// aucun type de graphique : on enregistre ici ce dont la courbe a besoin. Ces
// modules entrent dans le chunk différé de cette page, pas dans le bundle initial.
echarts.use([LineChart, GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, MarkLineComponent,
  CanvasRenderer]);

const POLL_INTERVAL_MS = 2000;

/** Dernière année civile complète, période proposée pour une année réelle. */
function lastFullYear(): { start: string; end: string } {
  const y = new Date().getFullYear() - 1;
  return { start: `${y}-01-01`, end: `${y}-12-31` };
}

/**
 * Page Météo — troisième étape du parcours (lot 4).
 *
 * En tête, le sélecteur et son résumé, qui ne bougent pas. Dessous : la source
 * (année type PVGIS par défaut, ou année réelle Open-Meteo entre deux dates),
 * la récupération — une tâche, suivie comme la génération de l'environnement
 * —, son résumé, la courbe des températures journalières, et les consignes,
 * saisissables avant comme après la série.
 *
 * La série horaire reste sur le serveur : la page n'en reçoit que le résumé
 * et 365 jours (minimum, moyenne, maximum). Cette page écrit : sa route porte
 * `RoleGuard` et `ROLES_SAISIE`.
 */
@Component({
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, TbStudySelectorComponent, NgxEchartsDirective, TbSourcesComponent],
  templateUrl: './tb_weather.component.html',
})
export class TbWeatherComponent implements OnDestroy {
  @ViewChild(TbStudySelectorComponent) private selector?: TbStudySelectorComponent;

  studyId: number | null = null;
  weather: TbWeather | null = null;
  bounds: TbWeatherBounds | null = null;
  hasEnvironment = false;
  job: ThermalJob | null = null;

  loading = false;
  busy = false;
  error = '';
  message = '';

  // Récupération.
  source: TbWeatherSource = 'pvgis-tmy';
  startDate = lastFullYear().start;
  endDate = lastFullYear().end;

  // Consignes.
  heating: number | null = null;
  cooling: number | null = null;

  /** Recalculé seulement quand la météo change : un objet neuf à chaque
   *  détection de changements ferait redessiner la courbe en boucle. */
  chartOptions: EChartsCoreOption | null = null;

  private pollHandle?: ReturnType<typeof setInterval>;

  /** Mention de source d'une série (choisie ou enregistrée). */
  sourceKeys(source: string | null | undefined): TbSourceKey[] {
    return weatherSourceKeys(source);
  }

  constructor(public selection: TbSelectionService, private api: ThermalBalanceService) {
    // Chaque ouverture d'étude (choix d'un bâtiment, retour sur la page,
    // réouverture après une récupération) recharge la météo.
    effect(() => {
      const studyId = this.selection.opened()?.study.id ?? null;
      if (studyId === null) {
        this.clear();
      } else {
        this.load(studyId);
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
    this.weather = null;
    this.job = null;
    this.chartOptions = null;
    this.error = '';
    this.message = '';
  }

  private load(studyId: number): void {
    if (studyId !== this.studyId) {
      this.stopPoll();
      this.weather = null;
      this.job = null;
      this.chartOptions = null;
      this.message = '';
    }
    this.studyId = studyId;
    this.loading = true;
    this.error = '';
    this.api.getWeather(studyId).subscribe({
      next: res => {
        this.loading = false;
        if (this.studyId !== studyId) return;
        this.apply(res);
      },
      error: err => {
        this.loading = false;
        this.error = err?.error?.error ?? "La météo n'a pas pu être lue.";
      },
    });
  }

  private apply(res: TbWeatherResponse): void {
    this.bounds = res.bounds;
    this.hasEnvironment = res.has_environment;
    this.job = res.job;
    this.applyWeather(res.weather);
    const requested = res.weather.info?.requested;
    if (res.weather.source) this.source = res.weather.source;
    if (requested) {
      this.startDate = requested.start_date;
      this.endDate = requested.end_date;
    }
    if (this.jobActive) this.startPoll();
  }

  private applyWeather(w: TbWeather): void {
    this.weather = w;
    const defaults = this.bounds?.default_setpoints;
    this.heating = w.heating_setpoint_c ?? defaults?.heating_setpoint_c ?? 19;
    this.cooling = w.cooling_setpoint_c ?? defaults?.cooling_setpoint_c ?? 26;
    this.chartOptions = this.buildChart(w);
  }

  // ── Dérivés ──────────────────────────────────────────────────────────

  get jobActive(): boolean {
    return !!this.job && (this.job.status === 'PENDING' || this.job.status === 'RUNNING');
  }

  /** Les consignes saisies diffèrent de celles enregistrées. */
  get setpointsDirty(): boolean {
    const w = this.weather;
    return !w || w.heating_setpoint_c !== this.heating || w.cooling_setpoint_c !== this.cooling;
  }

  /** Refus que la page peut dire avant l'envoi ; le serveur reste juge. */
  get setpointsProblem(): string | null {
    const b = this.bounds;
    if (this.heating === null || this.cooling === null) return 'Les deux consignes sont requises.';
    if (b && (this.heating < b.heating_min_c || this.heating > b.heating_max_c)) {
      return `Consigne de chaud : entre ${b.heating_min_c} et ${b.heating_max_c} °C.`;
    }
    if (b && (this.cooling < b.cooling_min_c || this.cooling > b.cooling_max_c)) {
      return `Consigne de froid : entre ${b.cooling_min_c} et ${b.cooling_max_c} °C.`;
    }
    if (this.heating >= this.cooling) return 'La consigne de chaud doit être inférieure à la consigne de froid.';
    return null;
  }

  /** Date de fin la plus tardive acceptée pour une année réelle. */
  get latestArchiveDate(): string {
    const d = new Date();
    d.setDate(d.getDate() - (this.bounds?.archive_delay_days ?? 7));
    return d.toISOString().slice(0, 10);
  }

  monthName(month: number): string {
    return new Date(2001, month - 1, 1).toLocaleDateString('fr-FR', { month: 'long' });
  }

  // ── Courbe ───────────────────────────────────────────────────────────

  private buildChart(w: TbWeather): EChartsCoreOption | null {
    const daily = w.info?.daily;
    if (!w.has_series || !daily?.dates.length) return null;
    const nominal = w.info?.nominal_year ?? null;
    // Une année type n'a pas d'année réelle : l'axe ne montre que jour et mois.
    const labels = nominal
      ? daily.dates.map(d => `${d.slice(8, 10)}/${d.slice(5, 7)}`)
      : daily.dates.map(d => `${d.slice(8, 10)}/${d.slice(5, 7)}/${d.slice(0, 4)}`);
    const marks: { yAxis: number; name: string; lineStyle: { color: string } }[] = [];
    if (w.heating_setpoint_c !== null) {
      marks.push({ yAxis: w.heating_setpoint_c, name: 'Consigne de chaud', lineStyle: { color: '#c2410c' } });
    }
    if (w.cooling_setpoint_c !== null) {
      marks.push({ yAxis: w.cooling_setpoint_c, name: 'Consigne de froid', lineStyle: { color: '#0369a1' } });
    }
    const line = (name: string, data: number[], color: string, width = 1) => ({
      name, type: 'line', data, showSymbol: false, lineStyle: { width, color }, itemStyle: { color },
    });
    return {
      animation: false,
      tooltip: { trigger: 'axis', valueFormatter: (v: number) => `${v} °C` },
      legend: { top: 0 },
      grid: { left: 48, right: 24, top: 36, bottom: 64 },
      xAxis: { type: 'category', data: labels, boundaryGap: false },
      yAxis: { type: 'value', name: '°C', nameGap: 12 },
      dataZoom: [{ type: 'inside' }, { type: 'slider', height: 18, bottom: 12 }],
      series: [
        line('Maximum du jour', daily.t_max, '#dc2626'),
        { ...line('Moyenne du jour', daily.t_mean, '#374151', 2),
          markLine: { symbol: 'none', label: { formatter: '{b}' }, data: marks } },
        line('Minimum du jour', daily.t_min, '#2563eb'),
      ],
    };
  }

  // ── Écritures ────────────────────────────────────────────────────────

  fetch(): void {
    if (!this.studyId || this.busy || this.jobActive) return;
    if (this.weather?.has_series && !confirm(
      'Récupérer une nouvelle série remplace la série actuelle et périme les résultats. ' +
      'Les consignes sont gardées. Continuer ?')) {
      return;
    }
    this.busy = true;
    this.error = '';
    this.message = '';
    const body = this.source === 'open-meteo-archive'
      ? { study_id: this.studyId, source: this.source, start_date: this.startDate, end_date: this.endDate }
      : { study_id: this.studyId, source: this.source };
    this.api.fetchWeather(body).subscribe({
      next: res => {
        this.busy = false;
        this.job = res.job;
        this.startPoll();
      },
      error: err => {
        this.busy = false;
        this.error = err?.error?.error ?? "La récupération n'a pas pu être lancée.";
      },
    });
  }

  saveSetpoints(): void {
    if (!this.studyId || this.busy || this.setpointsProblem || this.heating === null || this.cooling === null) return;
    const studyId = this.studyId;
    this.busy = true;
    this.error = '';
    this.message = '';
    this.api.setSetpoints(studyId, this.heating, this.cooling).subscribe({
      next: res => {
        this.busy = false;
        if (this.studyId !== studyId) return;
        this.applyWeather(res.weather);
        if (!res.changed) {
          this.message = "Consignes inchangées : rien n'a été réécrit.";
          return;
        }
        this.message = 'Consignes enregistrées. Les résultats sont à recalculer.';
        // L'état de l'étude (étape « Météo ») a changé : le résumé se met à jour.
        this.selector?.open();
      },
      error: err => {
        this.busy = false;
        this.error = err?.error?.error ?? "Les consignes n'ont pas pu être enregistrées.";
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
            this.message = 'Météo récupérée.';
            // Réouvrir l'étude met à jour son résumé (étape « Météo ») et, par
            // l'effet du constructeur, recharge la météo.
            if (this.selector) this.selector.open();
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
