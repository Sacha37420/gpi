import {
  Component, Input, OnInit, OnChanges, AfterViewChecked,
  ElementRef, SimpleChanges, SecurityContext
} from '@angular/core';
import { CommonModule, DecimalPipe } from '@angular/common';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
//@ts-ignore
import * as Plotly from 'plotly.js-dist-min';

import {
  DashboardTemplate, DashboardElement,
  RadarGlobalElement, BoxChartElement, PieChartElement,
  StatSummaryElement, DistChartElement, HtmlDashboardElement,
  DashboardData, StatisticalData, DatasetConfig, BinData,
  DashboardModuleElement, AffichageDistribution,
  PrGainsDistElement, PrDhDistElement, BtMeteoDistElement,
  estElementDeModule
} from './dashboard-template.model';
import { NgxEchartsDirective } from 'ngx-echarts';
import * as echarts from 'echarts/core';
import type { EChartsCoreOption } from 'echarts/core';
import { BarChart, BoxplotChart } from 'echarts/charts';
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import {
  BLOC_DE_L_ELEMENT_DE_PARC, BlocDeuxLectures, BlocDistribution,
  ModuleBlocksService, ReponseBlocsParc, blocDe
} from '../../services/module-blocks.service';

// `provideEchartsCore` (app.config.ts) ne fournit que le cœur : on enregistre
// ici l'histogramme et la boîte à moustaches des blocs de module.
echarts.use([BarChart, BoxplotChart, GridComponent, TooltipComponent, LegendComponent,
  CanvasRenderer]);

/**
 * Le libellé de chaque grandeur montrée par un bloc de module.
 *
 * Les gains reprennent le vocabulaire des Performances réelles, la météo celui
 * du Bilan thermique : une grandeur doit porter le même nom sur la page du
 * module, dans le tableau de bord et dans l'export.
 */
const LIBELLES_GRANDEURS: Record<string, string> = {
  gain_kwh: 'Gain (kWh)',
  gain_pct: 'Gain (%)',
  conso_mesuree_kwh: 'Consommation mesurée (kWh)',
  conso_theorique_kwh: 'Consommation théorique (kWh)',
  t_mean_c: 'Température moyenne (°C)',
  t_min_c: 'Température minimale (°C)',
  t_max_c: 'Température maximale (°C)',
  ghi_kwh_m2: 'Ensoleillement global (kWh/m²)',
  days: 'Jours couverts',
  min: 'Sonde la moins sollicitée',
  moy: 'Moyenne des sondes',
  max: 'Sonde la plus sollicitée',
};
import { applyLabelTransforms, truncateLabel } from '../utils/label-transforms';
import { ExportService } from '../export/export.service';

@Component({
  selector:     'app-dashboard-panel',
  standalone:   true,
  imports:      [CommonModule, DecimalPipe, NgxEchartsDirective],
  templateUrl:  './dashboard-panel.component.html',
  styleUrls:    ['./dashboard-panel.component.scss']
})
export class DashboardPanelComponent implements OnInit, OnChanges, AfterViewChecked {
  @Input() template!: DashboardTemplate;
  @Input() data!: DashboardData;
  @Input() panelId: number = 0;

  /**
   * Le groupe et les deux filtres, requis par les éléments de module.
   *
   * Ils sont des entrées et non une lecture de `data` : les blocs de module
   * portent sur la population du **filtre final**, et cette population doit
   * être exactement celle des autres graphiques de la page. La passer
   * explicitement est la seule façon de le garantir — la recalculer ici
   * donnerait deux histogrammes côte à côte décrivant deux parcs.
   *
   * `null` ou un second filtre vide ne sont pas des erreurs : la réponse du
   * serveur le dit, et le gabarit l'affiche.
   */
  @Input() groupId: number | null = null;
  @Input() filtrePrincipal: any[] = [];
  @Input() filtreSecondaire: any[] = [];

  /**
   * Aperçu de l'éditeur, sur données fictives.
   *
   * Sans ce drapeau, un élément de module affiché dans l'aperçu dirait « cette
   * page ne lui a pas transmis le groupe » — ce qui est vrai, et ce qui se lit
   * comme un défaut. Un aperçu n'a ni parc ni filtres : il montre la place que
   * l'élément prendra, et le dit.
   */
  @Input() apercu = false;

  sortedElements: DashboardElement[] = [];

  /**
   * Messages d'état vide, indexés par l'identifiant du conteneur de graphique.
   *
   * Ils étaient injectés par `div.innerHTML` : un nœud ainsi créé ne reçoit
   * jamais l'attribut `[_ngcontent-*]` de l'encapsulation émulée, si bien que
   * la feuille du composant ne l'atteignait pas et que le message s'affichait
   * entièrement nu. Le gabarit les rend maintenant lui-même, en `.ui-state
   * ui-state--empty`.
   */
  emptyMessages: Record<string, string> = {};

  private chartsNeedRender = true;
  /** Résolue une fois que tous les graphiques Plotly du tableau de bord ont fini de se dessiner. */
  private renderPromise: Promise<void> = Promise.resolve();

  constructor(
    private sanitizer: DomSanitizer,
    private elementRef: ElementRef<HTMLElement>,
    private exportService: ExportService,
    private moduleBlocksService: ModuleBlocksService
  ) {}

  ngOnInit()  { this.sortElements(); this.chargerLesBlocsDeModule(); }

  ngOnChanges(c: SimpleChanges) {
    if (c['template'] || c['data']) {
      this.sortElements();
      this.chartsNeedRender = true;
    }
    if (c['template'] || c['groupId'] || c['filtrePrincipal'] || c['filtreSecondaire']) {
      this.chargerLesBlocsDeModule();
    }
  }

  // ── Blocs de module ─────────────────────────────────────────────────────
  //
  // Les quatre éléments de module du tableau de bord lisent des grandeurs qui
  // ne sont PAS dans le parc : le récapitulatif du contrôle qualité, les
  // distributions qu'il recoupe, les indicateurs des séries météo. Les
  // distributions des besoins, degrés-heures et températures maximales de
  // bilan thermique, elles, se lisent sur des colonnes réservées du parc et
  // passent par `stat_summary`, `box_chart` et `dist_chart` — donc par
  // `statsgetdata` et `statsgetdistrib`, ouverts à ces colonnes. Il n'y a pas
  // d'élément dédié pour elles, et c'est voulu : une seconde machinerie
  // produirait deux chiffres pour une même grandeur.

  blocsModules: ReponseBlocsParc | null = null;
  chargementBlocs = false;
  erreurBlocs = '';
  private signatureBlocs = '';

  get aDesElementsDeModule(): boolean {
    return this.sortedElements.some(el => estElementDeModule(el));
  }

  private chargerLesBlocsDeModule(): void {
    // Même règle que la carte d'identité : un aperçu d'éditeur ne déclenche
    // aucune lecture de module.
    if (this.apercu || !this.aDesElementsDeModule || this.groupId === null) {
      this.blocsModules = null;
      this.signatureBlocs = '';
      return;
    }
    const signature = JSON.stringify([this.groupId, this.filtrePrincipal,
                                      this.filtreSecondaire]);
    if (signature === this.signatureBlocs) { return; }
    this.signatureBlocs = signature;

    this.chargementBlocs = true;
    this.erreurBlocs = '';
    this.moduleBlocksService
      .blocsDuParc(this.groupId, this.filtrePrincipal ?? [], this.filtreSecondaire ?? [])
      .subscribe({
        next: reponse => {
          this.blocsModules = reponse;
          this.chargementBlocs = false;
          this.chartsNeedRender = true;
        },
        error: err => {
          this.chargementBlocs = false;
          // Une erreur de réseau doit pouvoir être retentée ; une réponse
          // reçue, non.
          this.signatureBlocs = '';
          this.erreurBlocs = err?.error?.error
            ?? 'Les résultats des modules sont injoignables pour ce parc.';
        },
      });
  }

  /** Exposé au gabarit : une fonction importée n'est pas un membre du composant. */
  estElementDeModule = estElementDeModule;

  asModuleParc(el: DashboardElement): DashboardModuleElement {
    return el as DashboardModuleElement;
  }

  blocDeLElement(el: DashboardElement): { donnees: any | null; refus: string | null; erreur: string | null } {
    return blocDe(this.blocsModules, el.type as string, BLOC_DE_L_ELEMENT_DE_PARC);
  }

  donneesDe(el: DashboardElement): any | null {
    return this.blocDeLElement(el).donnees;
  }

  /** La population décrite, ou la phrase qui dit pourquoi il n'y en a pas. */
  get populationDesModules(): { disponible: boolean; batiments: number; motif: string | null } | null {
    return this.blocsModules?.population ?? null;
  }

  /** L'affichage demandé par l'élément : tableau, boîtes ou histogramme. */
  affichageDe(el: DashboardElement): AffichageDistribution {
    switch (el.type) {
      case 'pr_gains_dist': return (el as PrGainsDistElement).affichage;
      case 'pr_dh_dist':    return (el as PrDhDistElement).affichage;
      case 'bt_meteo_dist': return (el as BtMeteoDistElement).affichage;
      default:              return 'tableau';
    }
  }

  /**
   * Faut-il montrer la lecture recoupée par le contrôle qualité ?
   *
   * Par défaut **oui** : c'est le recoupement demandé, et la lecture brute
   * compte comme fiables des bâtiments dont on n'a pas vérifié les capteurs.
   * Le serveur rend toujours les deux, le template choisit.
   */
  recouperParLeDqc(el: DashboardElement): boolean {
    if (el.type === 'pr_gains_dist') {
      return (el as PrGainsDistElement).exclure_dqc_invalide !== false;
    }
    if (el.type === 'pr_dh_dist') {
      return (el as PrDhDistElement).exclure_dqc_invalide !== false;
    }
    return true;
  }

  /** La distribution à montrer, parmi les deux lectures du serveur. */
  distributionRetenue(deux: BlocDeuxLectures | null, el: DashboardElement): BlocDistribution | null {
    if (!deux) { return null; }
    return this.recouperParLeDqc(el)
      ? deux.distribution : deux.distribution_sans_recoupement;
  }

  /** Les grandeurs de gains que l'élément demande. */
  grandeursDeGains(el: DashboardElement): string[] {
    return (el as PrGainsDistElement).grandeurs ?? ['gain_kwh'];
  }

  /** Les grandeurs météo que l'élément demande. */
  grandeursMeteo(el: DashboardElement): string[] {
    return (el as BtMeteoDistElement).grandeurs ?? ['t_mean_c'];
  }

  /** Les modes de degrés-heures que l'élément demande, en clés du serveur. */
  modesDesDh(el: DashboardElement): string[] {
    const mode = (el as PrDhDistElement).mode;
    if (mode === 'chauffage') { return ['heating']; }
    if (mode === 'refroidissement') { return ['cooling']; }
    return ['heating', 'cooling'];
  }

  statistiquesDesDh(el: DashboardElement): string[] {
    return (el as PrDhDistElement).statistiques ?? ['max'];
  }

  libelleDeGrandeur(cle: string): string {
    return LIBELLES_GRANDEURS[cle] ?? cle;
  }

  libelleDeMode(mode: string): string {
    return mode === 'cooling' ? 'Refroidissement' : 'Chauffage';
  }

  /**
   * L'histogramme d'une distribution.
   *
   * Les bâtiments `-1` ne sont **pas** une classe de l'histogramme : ils n'ont
   * pas de valeur, et leur donner une barre à gauche de l'axe les ferait lire
   * comme les plus faibles. Leur compte est écrit sous le graphique.
   */
  optionHistogramme(dist: BlocDistribution | null): EChartsCoreOption | null {
    if (!dist?.bins?.length) { return null; }
    return {
      ...this.socleEcharts(),
      xAxis: {
        type: 'category',
        data: dist.bins.map(b => `${this.arrondi(b.bin_start)} – ${this.arrondi(b.bin_end)}`),
        axisLabel: { rotate: 45, hideOverlap: true },
      },
      yAxis: { type: 'value', name: 'Bâtiments' },
      series: [{ type: 'bar', data: dist.bins.map(b => b.count) }],
    };
  }

  /**
   * La boîte à moustaches d'une distribution.
   *
   * Bâtie sur min/q1/médiane/q3/max déjà calculés par le serveur, avec la
   * convention `PERCENTILE_CONT` de PostgreSQL — la même que `statsgetdata`.
   * Recalculer les quartiles ici donnerait deux boîtes différentes sur les
   * mêmes bâtiments, affichées côte à côte sur la même page.
   */
  optionBoites(dist: BlocDistribution | null, libelle: string): EChartsCoreOption | null {
    if (!dist || dist.valid_count === 0 || dist.median === null) { return null; }
    return {
      ...this.socleEcharts(),
      xAxis: { type: 'category', data: [libelle] },
      yAxis: { type: 'value' },
      series: [{
        type: 'boxplot',
        data: [[dist.min, dist.q1, dist.median, dist.q3, dist.max]],
      }],
    };
  }

  private arrondi(valeur: number): string {
    return Math.abs(valeur) >= 100 ? valeur.toFixed(0) : valeur.toFixed(2);
  }

  private socleEcharts(): Record<string, any> {
    return {
      backgroundColor: 'transparent',
      grid: { left: 56, right: 24, top: 36, bottom: 64, containLabel: true },
      tooltip: { trigger: 'axis' },
      legend: { top: 0 },
    };
  }

  ngAfterViewChecked() {
    if (this.chartsNeedRender && this.sortedElements.length > 0 && this.data) {
      this.chartsNeedRender = false;
      // Résolu seulement une fois les graphiques Plotly effectivement dessinés (pas
      // seulement planifiés) : c'est ce que l'export attend avant de capturer le tableau de bord.
      this.renderPromise = new Promise<void>(resolve => {
        setTimeout(() => {
          this.renderAllCharts()
            .then(() => this.attendreLesGraphiquesDeModule())
            .then(resolve);
        }, 150);
      });
    }
  }

  // ── Layout helpers ──────────────────────────────────────────────────────────

  private sortElements() {
    if (!this.template?.elements) return;
    this.sortedElements = [...this.template.elements].sort((a, b) =>
      a.position.order !== b.position.order
        ? a.position.order - b.position.order
        : a.position.col - b.position.col
    );
  }

  getDashboardStyle(): object {
    const d = this.template.dashboard;
    return {
      display: 'grid',
      'grid-template-columns': `repeat(${d.grid_cols}, 1fr)`,
      gap: `${d.gap_px}px`,
      'max-width': `${d.max_width_px}px`,
      background: d.background_color ?? 'transparent',
      padding: `${d.padding_px ?? 0}px`
    };
  }

  getElementStyle(el: DashboardElement): object {
    return { 'grid-column': `${el.position.col} / span ${el.position.col_span}` };
  }

  // ── Type guards / casts ─────────────────────────────────────────────────────

  asRadar(el: DashboardElement):   RadarGlobalElement  { return el as RadarGlobalElement; }
  asBox(el: DashboardElement):     BoxChartElement     { return el as BoxChartElement; }
  asPie(el: DashboardElement):     PieChartElement     { return el as PieChartElement; }
  asStat(el: DashboardElement):    StatSummaryElement  { return el as StatSummaryElement; }
  asDist(el: DashboardElement):    DistChartElement    { return el as DistChartElement; }
  asHtml(el: DashboardElement):    HtmlDashboardElement{ return el as HtmlDashboardElement; }

  // ── Parameter resolution ────────────────────────────────────────────────────

  getParamLabel(p: string): string {
    return this.data.parameterLabels?.[p] || p;
  }

  resolveParams(el: { parameters: 'auto' | string[]; auto_pattern?: string }): string[] {
    if (el.parameters === 'auto') {
      const pattern = el.auto_pattern ?? '.*';
      const regex   = new RegExp(pattern, 'i');
      return (this.data?.availableParameters ?? []).filter(p => regex.test(p));
    }
    return el.parameters;
  }

  // ── Visibilité des éléments (masquer vides) ─────────────────────────────────

  isElementEmpty(el: DashboardElement): boolean {
    if (!this.data) return true;
    if (el.type === 'html') return false;

    // Un élément de module n'est JAMAIS vide au sens de cette fonction : il ne
    // lit aucun paramètre du parc, donc `resolveParams` lui rendrait `[]` et il
    // ne serait jamais dessiné. Et il a toujours quelque chose à dire — un
    // chargement, un refus, une erreur, ou « pas de résultat » —, ce qui vaut
    // mieux qu'une case absente de la grille sans explication.
    if (estElementDeModule(el)) return false;

    const params = this.resolveParams(el as any);
    if (!params.length) return true;

    switch (el.type) {
      case 'radar_global':
        return !params.some(p => (this.data.statisticsData[p]?.no_filter?.valid_count ?? 0) > 0);

      case 'box_chart':
        return params.every(p => this.isBoxParamEmpty(el as BoxChartElement, p));

      case 'pie_chart':
        return params.every(p => this.isPieParamEmpty(el as PieChartElement, p));

      case 'dist_chart':
        return params.every(p => !this.data.distributionData?.[p]?.bins?.length);

      case 'stat_summary': {
        const se = el as StatSummaryElement;
        return !params.some(p => {
          const s = this.data.statisticsData[p];
          if (!s) return false;
          return se.datasets.no_filter
            || (se.datasets.principal_filter && !!s.principal_filter)
            || (se.datasets.secondary_filter && !!s.secondary_filter);
        });
      }
      default: return false;
    }
  }

  isBoxParamEmpty(el: BoxChartElement, param: string): boolean {
    const keys: Array<'no_filter' | 'principal_filter' | 'secondary_filter'> =
      ['no_filter', 'principal_filter', 'secondary_filter'];
    return keys.every(key => {
      if (!el.datasets[key].show) return true;
      const sd = this.data.statisticsData[param]?.[key];
      return !sd || sd.valid_count === 0;
    });
  }

  isPieParamEmpty(el: PieChartElement, param: string): boolean {
    const keys: Array<'no_filter' | 'principal_filter' | 'secondary_filter'> =
      ['no_filter', 'principal_filter', 'secondary_filter'];
    return keys.every(key => {
      if (!el.datasets[key]) return true;
      const sd = this.data.statisticsData[param]?.[key];
      return !sd || sd.count === 0;
    });
  }

  isDistParamEmpty(param: string): boolean {
    return !this.data?.distributionData?.[param]?.bins?.length;
  }

  // ── Per-element chart IDs ───────────────────────────────────────────────────

  radarId(el: RadarGlobalElement): string {
    return `dash-radar-${this.panelId}-${el.id}`;
  }

  boxId(el: BoxChartElement, paramIdx: number): string {
    return `dash-box-${this.panelId}-${el.id}-${paramIdx}`;
  }

  pieId(el: PieChartElement, paramIdx: number): string {
    return `dash-pie-${this.panelId}-${el.id}-${paramIdx}`;
  }

  distId(el: DistChartElement, paramIdx: number): string {
    return `dash-dist-${this.panelId}-${el.id}-${paramIdx}`;
  }

  // ── HTML element ────────────────────────────────────────────────────────────

  getSafeHtml(html: string): SafeHtml {
    return this.sanitizer.bypassSecurityTrustHtml(html);
  }

  // ── Stat summary helpers ────────────────────────────────────────────────────

  getStatValue(stats: StatisticalData | null, field: string): string {
    if (!stats) return '—';
    switch (field) {
      case 'mean':        return stats.mean.toFixed(2);
      case 'median':      return stats.median.toFixed(2);
      case 'q1':          return stats.q1.toFixed(2);
      case 'q3':          return stats.q3.toFixed(2);
      case 'min':         return stats.min.toFixed(2);
      case 'max':         return stats.max.toFixed(2);
      case 'valid_count': return String(stats.valid_count);
      case 'null_count':  return String(stats.null_count);
      default:            return '—';
    }
  }

  getCategoryBar(stats: StatisticalData | null): { label: string; pct: number; color: string }[] {
    if (!stats || stats.count === 0) return [];
    const total = stats.count;
    return [
      { label: 'Incomplets',   pct: (stats.categories.incomplets  / total) * 100, color: '#95a5a6' },
      { label: 'Très bons',    pct: (stats.categories.tres_bons   / total) * 100, color: '#2ecc71' },
      { label: 'Bons',         pct: (stats.categories.bons        / total) * 100, color: '#f1c40f' },
      { label: 'Mauvais',      pct: (stats.categories.mauvais     / total) * 100, color: '#f39c12' },
      { label: 'Très mauvais', pct: (stats.categories.tres_mauvais/ total) * 100, color: '#e74c3c' }
    ].filter(b => b.pct > 0);
  }

  getFieldLabel(field: string): string {
    const labels: Record<string, string> = {
      mean: 'Moyenne', median: 'Médiane', q1: 'Q1 (25%)', q3: 'Q3 (75%)',
      min: 'Min', max: 'Max', valid_count: 'Valides', null_count: 'Exclus',
      categories: 'Répartition'
    };
    return labels[field] ?? field;
  }

  // ── Helpers de rendu partagés ───────────────────────────────────────────────

  /** Construit l'objet `legend` Plotly selon la position choisie. */
  private buildLegendLayout(position?: 'bottom' | 'right' | 'top') {
    switch (position ?? 'bottom') {
      case 'right':  return { orientation: 'v', x: 1.02, xanchor: 'left',   y: 0.5,   yanchor: 'middle' };
      case 'top':    return { orientation: 'h', x: 0.5,  xanchor: 'center', y: 1.1,   yanchor: 'bottom' };
      default:       return { orientation: 'h', x: 0.5,  xanchor: 'center', y: -0.15, yanchor: 'top' };
    }
  }

  /** Construit les options Plotly config (responsive, modebar, export). */
  private buildPlotlyConfig(showExport?: boolean) {
    const remove = ['pan2d', 'lasso2d'];
    if (showExport === false) remove.push('toImage');
    return { responsive: true, modeBarButtonsToRemove: remove };
  }

  // ── Chart rendering ─────────────────────────────────────────────────────────

  private async renderAllCharts(): Promise<void> {
    if (!this.data) return;
    const tasks: Promise<void>[] = [];
    for (const el of this.sortedElements) {
      switch (el.type) {
        case 'radar_global': tasks.push(this.renderRadarGlobal(el as RadarGlobalElement)); break;
        case 'box_chart':    tasks.push(this.renderBoxCharts(el as BoxChartElement));      break;
        case 'pie_chart':    tasks.push(this.renderPieCharts(el as PieChartElement));      break;
        case 'dist_chart':   tasks.push(this.renderDistCharts(el as DistChartElement));    break;
      }
    }
    await Promise.all(tasks);
  }

  // 1. Radar global

  private async renderRadarGlobal(el: RadarGlobalElement): Promise<void> {
    let params = this.resolveParams(el).filter(p => {
      const s = this.data.statisticsData[p];
      return s && s.no_filter.valid_count > 0;
    });

    // Tri des axes
    const sort = el.axis_sort ?? 'none';
    if (sort === 'alpha') {
      params = [...params].sort((a, b) =>
        this.getParamLabel(a).localeCompare(this.getParamLabel(b)));
    } else if (sort === 'mean_asc') {
      params = [...params].sort((a, b) =>
        (this.data.statisticsData[a]?.no_filter.mean ?? 0) -
        (this.data.statisticsData[b]?.no_filter.mean ?? 0));
    } else if (sort === 'mean_desc') {
      params = [...params].sort((a, b) =>
        (this.data.statisticsData[b]?.no_filter.mean ?? 0) -
        (this.data.statisticsData[a]?.no_filter.mean ?? 0));
    }

    const cid = this.radarId(el);
    const div = document.getElementById(cid);
    if (!div) return;

    if (params.length === 0) {
      this.emptyMessages[cid] = 'Aucune donnée disponible';
      return;
    }
    delete this.emptyMessages[cid];

    const cats = [...params, params[0]].map(p =>
      truncateLabel(
        applyLabelTransforms(this.getParamLabel(p), el.auto_label_transforms),
        el.label_max_length
      )
    );
    const traces: any[] = [];

    // Zones de fond
    const zones = el.background_zones ?? [];
    for (const z of zones) {
      traces.push({
        type: 'scatterpolar',
        r:    [...Array(cats.length).fill(z.rMax), z.rMax, ...Array(cats.length).fill(z.rMin), z.rMin],
        theta:[...cats, cats[0], ...cats.slice().reverse(), cats[0]],
        fill: 'toself', fillcolor: z.color,
        line: { width: 0 }, hoverinfo: 'skip', showlegend: false
      });
    }

    // Traces de données
    const dsKeys: Array<'no_filter' | 'principal_filter' | 'secondary_filter'> =
      ['no_filter', 'principal_filter', 'secondary_filter'];

    for (const key of dsKeys) {
      const cfg = el.datasets[key];
      if (!cfg.show) continue;

      const hasData = params.some(p => {
        const s = this.data.statisticsData[p];
        if (key === 'no_filter') return s && s.no_filter.valid_count > 0;
        if (key === 'principal_filter') return s?.principal_filter && s.principal_filter.valid_count > 0;
        return s?.secondary_filter && s.secondary_filter.valid_count > 0;
      });
      if (!hasData) continue;

      const means = params.map(p => {
        const s = this.data.statisticsData[p];
        const sd = key === 'no_filter' ? s.no_filter
                 : key === 'principal_filter' ? s.principal_filter
                 : s.secondary_filter;
        return sd?.mean ?? 0;
      });
      means.push(means[0]);

      traces.push({
        type: 'scatterpolar', r: means, theta: cats,
        fill: 'toself',
        name: cfg.label ?? this.data.filterLabels[key],
        line: { color: cfg.color ?? '#3498db', width: 3 },
        fillcolor: cfg.fill_color ?? 'rgba(52,152,219,0.2)'
      });
    }

    const leg = el.legend;
    const showLegend = leg?.show !== false;
    const decimals   = el.radial_decimals ?? 1;
    const fontSize   = el.axis_font_size  ?? 12;
    const grid       = el.grid ?? {};

    // Marges latérales calculées depuis la longueur max des libellés d'axes
    const maxLabelLen = cats.reduce((m, c) => Math.max(m, c.length), 0);
    const sidePad     = Math.max(55, Math.min(150, Math.ceil(maxLabelLen * fontSize * 0.55)));
    const topMargin   = el.title ? 50 : 20;
    const botMargin   = showLegend ? 70 : 30;

    const layout = {
      title:        { text: el.title ?? '', font: { size: 16 } },
      paper_bgcolor: 'rgba(0,0,0,0)',
      polar: {
        bgcolor: 'rgba(0,0,0,0)',
        domain:  { x: [0, 1], y: [0, 1] },
        radialaxis: {
          visible: true, range: el.radial_range,
          layer: 'below traces',
          tickformat: `.${decimals}f`,
          tickfont: { size: fontSize },
          showgrid: grid.radial?.show !== false,
          gridcolor: grid.radial?.color ?? 'rgba(0,0,0,0.15)'
        },
        angularaxis: {
          tickfont: { size: fontSize },
          showgrid: grid.angular?.show !== false,
          gridcolor: grid.angular?.color ?? 'rgba(0,0,0,0.15)'
        }
      },
      showlegend: showLegend,
      legend: this.buildLegendLayout(leg?.position),
      height: el.height_px ?? 600,
      margin: { t: topMargin, b: botMargin, l: sidePad, r: sidePad }
    };
    try {
      await Plotly.newPlot(cid, traces, layout, this.buildPlotlyConfig(el.show_export));
    } catch (e) { console.error(e); }
  }

  // 2. Box charts (one per parameter)

  // 2. Box charts (one per parameter) — stats précalculées (pas de données brutes)

  private async renderBoxCharts(el: BoxChartElement): Promise<void> {
    const params   = this.resolveParams(el);
    const isHoriz  = el.orientation === 'h';
    const showMean = el.boxmean !== false; // défaut: true
    const leg      = el.legend;
    const showLeg  = leg?.show !== false;

    const tasks = params.map(async (param, idx) => {
      const cid = this.boxId(el, idx);
      const div = document.getElementById(cid);
      if (!div) return;

      const traces: any[] = [];
      const dsKeys: Array<'no_filter' | 'principal_filter' | 'secondary_filter'> =
        ['no_filter', 'principal_filter', 'secondary_filter'];

      for (const key of dsKeys) {
        const cfg  = el.datasets[key];
        if (!cfg.show) continue;
        const sd   = this.data.statisticsData[param]?.[key];
        if (!sd || sd.valid_count === 0) continue;

        const datasetLabel = el.dataset_labels?.[key] ?? cfg.label ?? this.data.filterLabels[key];
        const color        = cfg.color ?? 'rgba(52,152,219,0.7)';

        const boxTrace: any = {
          type: 'box',
          name: this.wrapText(datasetLabel),
          q1:         [sd.q1],
          median:     [sd.median],
          q3:         [sd.q3],
          lowerfence: [sd.min],
          upperfence: [sd.max],
          mean:       [sd.mean],
          boxmean:    showMean,
          marker: { color },
          line:   { color }
        };
        if (isHoriz) {
          // orientation horizontale : les valeurs passent en x
          boxTrace.x = [sd.q1, sd.median, sd.q3, sd.min, sd.max, sd.mean];
          boxTrace.orientation = 'h';
        }
        traces.push(boxTrace);
      }

      const paramLabel = this.getParamLabel(param);
      const title = el.title
        ? `${el.title} — ${paramLabel}`
        : `📦 ${paramLabel} — Distribution`;

      const layout: any = {
        title: { text: title, font: { size: 14 } },
        showlegend: showLeg,
        legend: this.buildLegendLayout(leg?.position ?? 'right'),
        height: el.height_px ?? 500,
        margin: { r: leg?.position === 'right' ? 260 : 40, t: 60 }
      };
      if (isHoriz) {
        layout.xaxis = { title: 'Valeur', zeroline: false };
        layout.yaxis = { showticklabels: false };
      } else {
        layout.xaxis = { showticklabels: false };
        layout.yaxis = { title: 'Valeur', zeroline: false };
      }
      try {
        await Plotly.newPlot(cid, traces, layout, this.buildPlotlyConfig(el.show_export));
      } catch (e) { console.error(e); }
    });
    await Promise.all(tasks);
  }

  // 3. Pie charts (one set per parameter) — catégories depuis statisticsData

  private async renderPieCharts(el: PieChartElement): Promise<void> {
    const params = this.resolveParams(el);
    const colorMap = el.category_colors;

    const tasks = params.map(async (param, idx) => {
      const cid = this.pieId(el, idx);
      const div = document.getElementById(cid);
      if (!div) return;

      const series: Array<{ counts: Record<string, number>; label: string }> = [];
      const dsKeys: Array<'no_filter' | 'principal_filter' | 'secondary_filter'> =
        ['no_filter', 'principal_filter', 'secondary_filter'];
      for (const key of dsKeys) {
        if (!el.datasets[key]) continue;
        const sd = this.data.statisticsData[param]?.[key];
        if (!sd || sd.count === 0) continue;
        series.push({
          counts: {
            'Incomplets':   sd.categories.incomplets,
            'Très bons':    sd.categories.tres_bons,
            'Bons':         sd.categories.bons,
            'Mauvais':      sd.categories.mauvais,
            'Très mauvais': sd.categories.tres_mauvais,
          },
          label: this.data.filterLabels[key]
        });
      }

      if (!series.length) return;

      const n        = series.length;
      const textinfo = el.textinfo  ?? 'label+percent';
      const hole     = el.hole      ?? 0;
      const leg      = el.legend;
      const showLeg  = leg?.show !== false;

      const traces: any[] = series.map((s, i) => {
        const labels = Object.keys(s.counts);
        const pad = 0.02;
        const w   = 1 / n;
        return {
          type: 'pie', labels, values: Object.values(s.counts),
          marker: { colors: labels.map(l => colorMap[l] ?? '#ccc') },
          textinfo,
          hole,
          hovertemplate: '<b>%{label}</b><br>%{value}<br>%{percent}<extra></extra>',
          domain: { x: [i * w + pad, (i + 1) * w - pad], y: [0, 1] }
        };
      });

      const annotations: any[] = series.map((s, i) => ({
        text: `<b>${this.shortenLabel(s.label)}</b>`,
        showarrow: false, font: { size: 10 },
        x: (i + 0.5) / n, y: 1.08, xref: 'paper', yref: 'paper',
        xanchor: 'center', yanchor: 'bottom'
      }));

      const paramLabel = this.getParamLabel(param);
      const title = el.title
        ? `${el.title} — ${paramLabel}`
        : `🥧 ${paramLabel} — Répartition`;

      const layout = {
        title: { text: title, font: { size: 14 } },
        showlegend: showLeg,
        legend: this.buildLegendLayout(leg?.position ?? 'bottom'),
        height: el.height_px ?? 480,
        margin: { t: 120, b: 40, l: 20, r: 20 }, annotations
      };
      try {
        await Plotly.newPlot(cid, traces, layout, this.buildPlotlyConfig(el.show_export));
      } catch (e) { console.error(e); }
    });
    await Promise.all(tasks);
  }

  // ── Utilitaires ─────────────────────────────────────────────────────────────

  private countCats(values: number[]): Record<string, number> {
    const r: Record<string, number> = {
      'Incomplets': 0, 'Très bons': 0, 'Bons': 0, 'Mauvais': 0, 'Très mauvais': 0
    };
    for (const v of values) {
      if (v === -1)      r['Incomplets']++;
      else if (v <= 1.5) r['Très bons']++;
      else if (v <= 2.5) r['Bons']++;
      else if (v <= 3.5) r['Mauvais']++;
      else               r['Très mauvais']++;
    }
    return r;
  }

  private wrapText(text: string, max = 40): string {
    if (text.length <= max) return text;
    const words = text.split(' ');
    const lines: string[] = [];
    let cur = '';
    for (const w of words) {
      if ((cur + ' ' + w).trim().length <= max) cur = cur ? cur + ' ' + w : w;
      else { if (cur) lines.push(cur); cur = w; }
    }
    if (cur) lines.push(cur);
    return lines.join('<br>');
  }

  private shortenLabel(label: string): string {
    const m = label.match(/^(.+?)\s*\(/);
    return m ? m[1] : (label.length > 35 ? label.slice(0, 32) + '…' : label);
  }

  // 4. Dist charts — histogramme par paramètre

  private async renderDistCharts(el: DistChartElement): Promise<void> {
    const params = this.resolveParams(el);

    const tasks = params.map(async (param, idx) => {
      const cid = this.distId(el, idx);
      const div = document.getElementById(cid);
      if (!div) return;

      const distrib = this.data.distributionData?.[param];
      if (!distrib?.bins?.length) {
        this.emptyMessages[cid] = `Données de distribution non disponibles pour ${param}`;
        return;
      }
      delete this.emptyMessages[cid];

      if (el.use_category_colors !== false) {
        await this.renderDistWithCategoryColors(el, param, cid, distrib.bins);
      } else {
        await this.renderDistStacked(el, param, cid, distrib.bins);
      }
    });
    await Promise.all(tasks);
  }

  private async renderDistStacked(el: DistChartElement, param: string, cid: string, bins: BinData[]): Promise<void> {
    const colors = el.colors ?? {
      no_filter:        'rgba(174,214,241,0.85)',
      principal_filter: 'rgba(52,152,219,0.85)',
      secondary_filter: 'rgba(31,97,141,0.9)',
    };

    const stats         = this.data.statisticsData[param];
    const showExcluded  = el.show_excluded !== false;
    const noFilterNull  = showExcluded ? (stats?.no_filter?.null_count  ?? 0) : 0;
    const principalNull = showExcluded ? (stats?.principal_filter?.null_count ?? 0) : 0;
    const secondaryNull = showExcluded ? (stats?.secondary_filter?.null_count ?? 0) : 0;
    const hasExcluded   = noFilterNull > 0;

    const binLabels = bins.map(b => `${b.bin_start.toFixed(2)}–${b.bin_end.toFixed(2)}`);
    const xLabels   = hasExcluded ? ['Exclus (-1)', ...binLabels] : binLabels;
    const pre = (v: number): number[] => hasExcluded ? [v] : [];

    const hasPrincipal = bins.some(b => b.principal_filter !== null);
    const hasSecondary = bins.some(b => b.secondary_filter !== null);

    const traces: any[] = [];
    const dl  = el.dataset_labels ?? {};
    const leg = el.legend;
    const showLeg = leg?.show !== false;

    if (hasSecondary) {
      traces.push({
        type: 'bar', name: dl.secondary_filter ?? 'Sélection complète',
        x: xLabels,
        y: [...pre(secondaryNull), ...bins.map(b => b.secondary_filter ?? 0)],
        marker: { color: colors.secondary_filter }
      });
      traces.push({
        type: 'bar', name: dl.principal_filter ?? 'Filtre principal uniquement',
        x: xLabels,
        y: [...pre(Math.max(0, principalNull - secondaryNull)),
            ...bins.map(b => Math.max(0, (b.principal_filter ?? 0) - (b.secondary_filter ?? 0)))],
        marker: { color: colors.principal_filter }
      });
      traces.push({
        type: 'bar', name: dl.no_filter ?? 'Hors filtres',
        x: xLabels,
        y: [...pre(Math.max(0, noFilterNull - principalNull)),
            ...bins.map(b => Math.max(0, b.no_filter - (b.principal_filter ?? 0)))],
        marker: { color: colors.no_filter }
      });
    } else if (hasPrincipal) {
      traces.push({
        type: 'bar', name: dl.principal_filter ?? 'Sélection mots-clés',
        x: xLabels,
        y: [...pre(principalNull), ...bins.map(b => b.principal_filter ?? 0)],
        marker: { color: colors.principal_filter }
      });
      traces.push({
        type: 'bar', name: dl.no_filter ?? 'Hors sélection',
        x: xLabels,
        y: [...pre(Math.max(0, noFilterNull - principalNull)),
            ...bins.map(b => Math.max(0, b.no_filter - (b.principal_filter ?? 0)))],
        marker: { color: colors.no_filter }
      });
    } else {
      traces.push({
        type: 'bar', name: dl.no_filter ?? 'Parc entier',
        x: xLabels,
        y: [...pre(noFilterNull), ...bins.map(b => b.no_filter)],
        marker: { color: colors.no_filter }
      });
    }

    const paramLabel = this.getParamLabel(param);
    const title = el.title
      ? `${el.title} — ${paramLabel}`
      : `📊 ${paramLabel} — Distribution`;

    const layout = {
      title:      { text: title, font: { size: 14 } },
      xaxis:      { title: el.x_label ?? 'Intervalles', tickangle: -45, tickfont: { size: 9 } },
      yaxis:      { title: el.y_label ?? "Nombre d'éléments" },
      barmode:    'stack',
      showlegend: showLeg,
      legend:     this.buildLegendLayout(leg?.position ?? 'bottom'),
      height:     el.height_px ?? 500,
      margin:     { t: 60, b: 150, l: 60, r: 20 }
    };
    try {
      await Plotly.newPlot(cid, traces, layout, this.buildPlotlyConfig(el.show_export));
    } catch (e) { console.error(e); }
  }

  private async renderDistWithCategoryColors(el: DistChartElement, param: string, cid: string, bins: BinData[]): Promise<void> {
    const catColors: Record<string, string> = {
      'Incomplets':   '#95a5a6',
      'Très bons':    '#2ecc71',
      'Bons':         '#f1c40f',
      'Mauvais':      '#f39c12',
      'Très mauvais': '#e74c3c',
      ...(el.category_colors ?? {})
    };

    const thr = el.category_thresholds ?? { tres_bons: 1.5, bons: 2.5, mauvais: 3.5 };
    const CATS = [
      { maxVal: thr.tres_bons, color: catColors['Très bons']    },
      { maxVal: thr.bons,      color: catColors['Bons']         },
      { maxVal: thr.mauvais,   color: catColors['Mauvais']      },
      { maxVal: Infinity,      color: catColors['Très mauvais'] }
    ];

    const toRgba = (hex: string, alpha: number): string => {
      const m = hex.match(/^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i);
      if (!m) return hex;
      return `rgba(${parseInt(m[1],16)},${parseInt(m[2],16)},${parseInt(m[3],16)},${alpha})`;
    };

    // Registre des dégradés : "color1|color2|pct|alpha" → id SVG
    const gradRegistry = new Map<string, string>();
    const pendingGrads: Array<{ id: string; color1: string; color2: string; pct: number; alpha: number }> = [];

    const getGradId = (c1: string, c2: string, pct: number, alpha: number): string => {
      const key = `${c1}|${c2}|${pct}|${alpha}`;
      let id = gradRegistry.get(key);
      if (!id) {
        id = `dg-${cid}-${gradRegistry.size}`;
        gradRegistry.set(key, id);
        pendingGrads.push({ id, color1: c1, color2: c2, pct, alpha });
      }
      return id;
    };

    // - bin à couleur unique  → barre unie
    // - bin à 2 couleurs      → 1 seule barre avec dégradé SVG (url(#id))
    // - bin à 3+ couleurs     → découpage en sous-bins (cas rare, bin très large)
    interface SubBin {
      xLabel:           string;
      color1:           string;
      color2:           string;
      colorPct:         number;
      no_filter:        number;
      principal_filter: number | null;
      secondary_filter: number | null;
    }
    const subBins: SubBin[] = [];

    for (const bin of bins) {
      const w = bin.bin_end - bin.bin_start;
      let start = bin.bin_start;
      const segs: Array<{ start: number; end: number; color: string }> = [];
      for (const cat of CATS) {
        if (start >= bin.bin_end) break;
        const end = Math.min(bin.bin_end, cat.maxVal);
        if (end <= start) continue;
        segs.push({ start, end, color: cat.color });
        start = end;
      }
      if (segs.length === 0) continue;

      if (segs.length === 1) {
        subBins.push({
          xLabel: `${bin.bin_start.toFixed(2)}–${bin.bin_end.toFixed(2)}`,
          color1: segs[0].color, color2: segs[0].color, colorPct: 100,
          no_filter: bin.no_filter,
          principal_filter: bin.principal_filter,
          secondary_filter: bin.secondary_filter,
        });
      } else if (segs.length === 2) {
        // Une seule barre avec dégradé — les comptages du bin entier sont conservés
        const pct = Math.round(((segs[0].end - segs[0].start) / w) * 100);
        subBins.push({
          xLabel: `${bin.bin_start.toFixed(2)}–${bin.bin_end.toFixed(2)}`,
          color1: segs[0].color, color2: segs[1].color, colorPct: pct,
          no_filter: bin.no_filter,
          principal_filter: bin.principal_filter,
          secondary_filter: bin.secondary_filter,
        });
      } else {
        // 3+ segments : découpage classique (bin chevauche plusieurs seuils)
        for (const seg of segs) {
          const r = w > 0 ? (seg.end - seg.start) / w : 0;
          subBins.push({
            xLabel: `${seg.start.toFixed(2)}–${seg.end.toFixed(2)}`,
            color1: seg.color, color2: seg.color, colorPct: 100,
            no_filter:        bin.no_filter * r,
            principal_filter: bin.principal_filter !== null ? bin.principal_filter * r : null,
            secondary_filter: bin.secondary_filter !== null ? bin.secondary_filter * r : null,
          });
        }
      }
    }

    // Plotly rejette url(#id) dans marker.color — on passe color1 et on patche les <path> après rendu
    const barColor = (sb: SubBin, alpha: number): string => toRgba(sb.color1, alpha);

    const stats         = this.data.statisticsData[param];
    const showExcluded  = el.show_excluded !== false;
    const noFilterNull  = showExcluded ? (stats?.no_filter?.null_count  ?? 0) : 0;
    const principalNull = showExcluded ? (stats?.principal_filter?.null_count ?? 0) : 0;
    const secondaryNull = showExcluded ? (stats?.secondary_filter?.null_count ?? 0) : 0;
    const hasExcluded   = noFilterNull > 0;
    const excColor      = catColors['Incomplets'];

    const hasPrincipal = subBins.some(sb => sb.principal_filter !== null);
    const hasSecondary = subBins.some(sb => sb.secondary_filter !== null);

    const dl      = el.dataset_labels ?? {};
    const leg     = el.legend;
    const showLeg = leg?.show !== false;

    const allX    = subBins.map(sb => sb.xLabel);
    const xLabels = hasExcluded ? ['Exclus (-1)', ...allX] : allX;
    const pre  = (v: number): number[] => hasExcluded ? [v] : [];
    const preC = (alpha: number): string[] => hasExcluded ? [toRgba(excColor, alpha)] : [];

    const traces: any[] = [];
    const traceAlphas: number[] = [];  // alpha par trace, dans le même ordre que traces[]

    if (hasSecondary) {
      traces.push({
        type: 'bar', name: dl.secondary_filter ?? 'Sélection complète',
        x: xLabels,
        y: [...pre(secondaryNull), ...subBins.map(sb => sb.secondary_filter ?? 0)],
        marker: { color: [...preC(1.0), ...subBins.map(sb => barColor(sb, 1.0))] }
      }); traceAlphas.push(1.0);
      traces.push({
        type: 'bar', name: dl.principal_filter ?? 'Filtre principal uniquement',
        x: xLabels,
        y: [...pre(Math.max(0, principalNull - secondaryNull)),
            ...subBins.map(sb => Math.max(0, (sb.principal_filter ?? 0) - (sb.secondary_filter ?? 0)))],
        marker: { color: [...preC(0.65), ...subBins.map(sb => barColor(sb, 0.65))] }
      }); traceAlphas.push(0.65);
      traces.push({
        type: 'bar', name: dl.no_filter ?? 'Hors filtres',
        x: xLabels,
        y: [...pre(Math.max(0, noFilterNull - principalNull)),
            ...subBins.map(sb => Math.max(0, sb.no_filter - (sb.principal_filter ?? 0)))],
        marker: { color: [...preC(0.38), ...subBins.map(sb => barColor(sb, 0.38))] }
      }); traceAlphas.push(0.38);
    } else if (hasPrincipal) {
      traces.push({
        type: 'bar', name: dl.principal_filter ?? 'Sélection mots-clés',
        x: xLabels,
        y: [...pre(principalNull), ...subBins.map(sb => sb.principal_filter ?? 0)],
        marker: { color: [...preC(1.0), ...subBins.map(sb => barColor(sb, 1.0))] }
      }); traceAlphas.push(1.0);
      traces.push({
        type: 'bar', name: dl.no_filter ?? 'Hors sélection',
        x: xLabels,
        y: [...pre(Math.max(0, noFilterNull - principalNull)),
            ...subBins.map(sb => Math.max(0, sb.no_filter - (sb.principal_filter ?? 0)))],
        marker: { color: [...preC(0.45), ...subBins.map(sb => barColor(sb, 0.45))] }
      }); traceAlphas.push(0.45);
    } else {
      traces.push({
        type: 'bar', name: dl.no_filter ?? 'Parc entier',
        x: xLabels,
        y: [...pre(noFilterNull), ...subBins.map(sb => sb.no_filter)],
        marker: { color: [...preC(0.85), ...subBins.map(sb => barColor(sb, 0.85))] }
      }); traceAlphas.push(0.85);
    }

    // Pré-remplir le registre des dégradés maintenant que traceAlphas est complet.
    // (barColor ne peut plus appeler getGradId car il retourne une couleur unie.)
    for (const sb of subBins) {
      if (sb.color1 !== sb.color2) {
        for (const alpha of traceAlphas) {
          getGradId(sb.color1, sb.color2, sb.colorPct, alpha);
        }
      }
    }

    const paramLabel    = this.getParamLabel(param);
    const title         = el.title ? `${el.title} — ${paramLabel}` : `📊 ${paramLabel} — Distribution`;
    const categoryarray = [...(hasExcluded ? ['Exclus (-1)'] : []), ...allX];

    const layout = {
      title:      { text: title, font: { size: 14 } },
      xaxis:      {
        title: el.x_label ?? 'Valeur', tickangle: -45, tickfont: { size: 9 },
        categoryorder: 'array', categoryarray
      },
      yaxis:      { title: el.y_label ?? "Nombre d'éléments" },
      barmode:    'stack',
      showlegend: showLeg,
      legend:     this.buildLegendLayout(leg?.position ?? 'bottom'),
      height:     el.height_px ?? 500,
      margin:     { t: 60, b: 150, l: 60, r: 20 }
    };

    try {
      await Plotly.newPlot(cid, traces, layout, this.buildPlotlyConfig(el.show_export));
    } catch (e) { console.error(e); }

    // Patch post-rendu : injecter les <linearGradient> dans le SVG Plotly et
    // setter fill="url(#id)" directement sur les <path> des barres bicolores.
    // On ne peut pas passer url() dans marker.color car Plotly le rejette.
    // Attendu (pas fire-and-forget) : un export qui capture juste après doit voir le
    // dégradé déjà appliqué, pas la couleur pleine intermédiaire.
    if (pendingGrads.length > 0) {
      await new Promise<void>(resolve => setTimeout(() => {
        const container = document.getElementById(cid);
        const svg = container?.querySelector<SVGSVGElement>('svg');
        if (!svg) { resolve(); return; }

        const svgNS = 'http://www.w3.org/2000/svg';
        let defs = svg.querySelector('defs');
        if (!defs) { defs = document.createElementNS(svgNS, 'defs'); svg.prepend(defs); }

        const mkStop = (offset: string, hex: string, alpha: number) => {
          const s = document.createElementNS(svgNS, 'stop');
          s.setAttribute('offset', offset);
          s.setAttribute('stop-color', toRgba(hex, alpha));
          return s;
        };

        for (const gd of pendingGrads) {
          svg.querySelector(`#${gd.id}`)?.remove();
          const grad = document.createElementNS(svgNS, 'linearGradient');
          grad.setAttribute('id', gd.id);
          grad.setAttribute('x1', '0'); grad.setAttribute('x2', '1');
          grad.setAttribute('y1', '0'); grad.setAttribute('y2', '0');
          grad.setAttribute('gradientUnits', 'objectBoundingBox');
          const p = gd.pct;
          grad.appendChild(mkStop('0%',                        gd.color1, gd.alpha));
          grad.appendChild(mkStop(`${Math.max(0, p - 2)}%`,   gd.color1, gd.alpha));
          grad.appendChild(mkStop(`${Math.min(100, p + 2)}%`, gd.color2, gd.alpha));
          grad.appendChild(mkStop('100%',                      gd.color2, gd.alpha));
          defs.appendChild(grad);
        }

        // Patcher les fill des barres bicolores trace par trace.
        // Plotly 3.x : g.trace.bars > g.points > g.point > path
        // Plotly set fill + fill-opacity séparément via style inline.
        const dataOffset = hasExcluded ? 1 : 0;
        const traceEls = svg.querySelectorAll<SVGGElement>('.trace.bars');
        traceEls.forEach((traceEl, ti) => {
          const alpha = traceAlphas[ti];
          if (alpha === undefined) return;
          const gPoints = traceEl.querySelectorAll<SVGGElement>('g.point');
          subBins.forEach((sb, si) => {
            if (sb.color1 === sb.color2) return;
            const gPoint = gPoints[dataOffset + si];
            if (!gPoint) return;
            const path = gPoint.querySelector<SVGPathElement>('path');
            if (!path) return;
            const gradFill = `url(#${getGradId(sb.color1, sb.color2, sb.colorPct, alpha)})`;
            path.style.fill = gradFill;
            path.style.fillOpacity = '1'; // alpha déjà encodé dans les stops du gradient
          });
        });
        resolve();
      }, 50));
    }
  }

  // ── Export ───────────────────────────────────────────────────────────────

  /**
   * L'identifiant du conteneur graphique d'un élément de module.
   *
   * Même convention que la carte d'identité, `panelId` compris : l'aperçu de
   * l'éditeur monte un second panneau (`panelId = 9999`) sur le même gabarit,
   * et deux conteneurs de même identifiant DOM feraient que l'export du
   * tableau de bord gèlerait le graphique de l'aperçu.
   *
   * `cle` distingue les graphiques d'un même élément : les degrés-heures en
   * rendent un par mode et par statistique, la météo un par grandeur.
   */
  moduleContainerId(el: DashboardElement, cle = ''): string {
    return `module-${this.panelId}-${el.type}-${el.id}${cle ? '-' + cle : ''}`;
  }

  /**
   * Ids de tous les conteneurs de graphiques portés par ce tableau de bord.
   *
   * Les éléments de module y figurent **tous**, y compris ceux qui n'affichent
   * qu'un tableau : `ExportService.snapshot` rend `null` sur un conteneur sans
   * moteur de rendu et le clone reste intact. Énumérer par type ferait d'un
   * oubli un rectangle blanc dans le PDF, sans erreur pour le signaler.
   */
  private get chartContainerIds(): string[] {
    const ids: string[] = [];
    for (const el of this.sortedElements) {
      if (el.type === 'radar_global') {
        ids.push(this.radarId(el as RadarGlobalElement));
      } else if (el.type === 'box_chart') {
        this.resolveParams(el as BoxChartElement).forEach((_, i) => ids.push(this.boxId(el as BoxChartElement, i)));
      } else if (el.type === 'pie_chart') {
        this.resolveParams(el as PieChartElement).forEach((_, i) => ids.push(this.pieId(el as PieChartElement, i)));
      } else if (el.type === 'dist_chart') {
        this.resolveParams(el as DistChartElement).forEach((_, i) => ids.push(this.distId(el as DistChartElement, i)));
      } else if (estElementDeModule(el)) {
        ids.push(this.moduleContainerId(el));
        // Les deux modes des degrés-heures et les cinq grandeurs météo ont
        // chacun leur conteneur : les énumérer ici est la seule façon que
        // l'export les gèle tous et non le premier.
        for (const cle of this.clesGraphiquesDeModule(el)) {
          ids.push(this.moduleContainerId(el, cle));
        }
      }
    }
    return ids;
  }

  /**
   * Les sous-graphiques d'un élément de module, s'il en a plusieurs.
   *
   * Les clés sont celles de la réponse du serveur, pas celles du template : les
   * modes des degrés-heures s'appellent `heating`/`cooling` dans
   * `{g}degree_hours_results.mode`, et c'est ce vocabulaire que l'endpoint
   * reprend. L'élément, lui, parle français (`mode: 'chauffage'`). La
   * correspondance est faite une fois, ici, plutôt que renommée côté serveur —
   * renommer y désaccorderait la réponse de la table qui la produit.
   */
  clesGraphiquesDeModule(el: DashboardElement): string[] {
    if (el.type === 'pr_dh_dist') {
      const cles: string[] = [];
      for (const mode of ['heating', 'cooling']) {
        for (const stat of ['min', 'moy', 'max']) { cles.push(`${mode}-${stat}`); }
      }
      return cles;
    }
    if (el.type === 'pr_gains_dist') {
      return ['gain_kwh', 'gain_pct', 'conso_mesuree_kwh', 'conso_theorique_kwh'];
    }
    if (el.type === 'bt_meteo_dist') {
      return ['t_mean_c', 't_min_c', 't_max_c', 'ghi_kwh_m2', 'days'];
    }
    return [];
  }

  /**
   * Attend que les graphiques ECharts des blocs de module soient dessinés.
   *
   * Même raison que sur la carte d'identité : `renderPromise` ne couvrait que
   * Plotly, dont le dessin est une promesse. ECharts se dessine quand la
   * directive reçoit ses options, un tour de boucle plus tard, et un export
   * déclenché avant capturerait un `<canvas>` vide — un PNG blanc, **sans
   * erreur**, à la place du graphique. L'attente est bornée : au pire on
   * capture ce qui est là, ce qui vaut mieux qu'un export qui ne finit pas.
   */
  private async attendreLesGraphiquesDeModule(): Promise<void> {
    const attendus: string[] = [];
    for (const el of this.sortedElements) {
      if (!estElementDeModule(el)) { continue; }
      attendus.push(this.moduleContainerId(el));
      for (const cle of this.clesGraphiquesDeModule(el)) {
        attendus.push(this.moduleContainerId(el, cle));
      }
    }
    if (!attendus.length) { return; }

    const limite = Date.now() + 3000;
    while (Date.now() < limite) {
      const manquants = attendus.filter(id => {
        const hote = document.getElementById(id);
        if (!hote) { return false; }   // rien de dessiné à cet endroit
        const cible = hote.hasAttribute('_echarts_instance_')
          ? hote : hote.querySelector<HTMLElement>('[_echarts_instance_]');
        return cible !== null && echarts.getInstanceByDom(cible) === undefined;
      });
      if (!manquants.length) { return; }
      await new Promise(resolve => setTimeout(resolve, 100));
    }
  }

  private get exportRootElement(): HTMLElement | null {
    return this.elementRef.nativeElement.querySelector('.dashboard-grid');
  }

  /**
   * Attend que les graphiques de ce panneau soient dessinés.
   *
   * Exposé pour le rapport de parc, qui monte un panneau par chapitre et doit
   * les attendre **tous** avant de rastériser : `renderPromise` est privée, et
   * un export déclenché trop tôt capturerait des conteneurs vides — un PDF de
   * rectangles blancs, sans erreur pour le signaler.
   */
  async attendreLeRendu(): Promise<void> {
    await this.renderPromise;
  }

  /**
   * Les identifiants des conteneurs de graphiques de ce panneau.
   *
   * Exposés pour la même raison : l'export d'un rapport gèle les graphiques de
   * toutes ses sections en un seul passage, et il doit pouvoir les énumérer.
   */
  get identifiantsDesGraphiques(): string[] {
    return this.chartContainerIds;
  }

  /** Exporte ce tableau de bord vers un fichier HTML autonome (valeurs et graphiques figés). */
  async exportAsHtml(filenameBase: string, title: string): Promise<void> {
    await this.renderPromise; // attend la fin du dessin des graphiques Plotly
    const root = this.exportRootElement;
    if (!root) return;
    await this.exportService.exportElementAsHtml(root, this.chartContainerIds, `${filenameBase}.html`, title);
  }

  /** Exporte ce tableau de bord vers un PDF (valeurs et graphiques figés). */
  async exportAsPdf(filenameBase: string): Promise<void> {
    await this.renderPromise; // attend la fin du dessin des graphiques Plotly
    const root = this.exportRootElement;
    if (!root) return;
    await this.exportService.exportElementAsPdf(root, this.chartContainerIds, `${filenameBase}.pdf`);
  }
}
