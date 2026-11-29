import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { NgxEchartsDirective } from 'ngx-echarts';
import * as echarts from 'echarts/core';
import type { EChartsCoreOption } from 'echarts/core';
import { BarChart, GaugeChart, LineChart } from 'echarts/charts';
import { GridComponent, LegendComponent, TitleComponent, TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import {
  RealPerformancesService,
  AnalysisBuilding, AnalysisModel, AnalysisResult, AnalysisReferencePoint, AnalysisClimatePoint,
  YearQuality, METER_TYPES, AnalysisModelSaveRequest, AnalysisRunWarning, ClimateType,
} from '../../../services/real_performances_service';
import { FilterService } from '../../../shared/filter_service';
import { BatService } from '../../../services/bat_service';
import { RolesService } from '../../../services/roles_service';
import { GroupKindSelectorComponent } from '../../../shared/group-kind-selector/group-kind-selector.component';

// `provideEchartsCore` (app.config.ts) ne fournit que le cœur d'ECharts : on
// enregistre ici ce dont la page a besoin, dans son chunk différé.
echarts.use([BarChart, LineChart, GaugeChart, GridComponent, TooltipComponent, LegendComponent, TitleComponent,
  CanvasRenderer]);

const MONTH_LABELS = ['Jan', 'Fév', 'Mar', 'Avr', 'Mai', 'Jun',
                      'Jul', 'Aoû', 'Sep', 'Oct', 'Nov', 'Déc'];
const MONTHS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12];

// ---------------------------------------------------------------------------
// Critères de l'IPMVP (via l'ASHRAE Guideline 14, annexe B), pour des données
// MENSUELLES — mêmes valeurs qu'au serveur (rp_regression.py). Elles ne valent
// pas pour de l'horaire, où CV(RMSE) est admis jusqu'à 30 % et NMBE à ±10 %.
// ---------------------------------------------------------------------------
const IPMVP_R2_MIN = 0.75;
const IPMVP_CV_RMSE_MAX = 20;   // %
const IPMVP_NMBE_MAX = 5;       // %, en valeur absolue

/** Un indicateur de qualité et son verdict, tel que la vue l'affiche. */
export interface IndicateurIpmvp {
  cle: 'r2' | 'cv_rmse' | 'nmbe';
  label: string;
  valeur: string;
  critere: string;
  /** `inconnu` : non calculable, ou modèle antérieur à son introduction. */
  etat: 'ok' | 'ko' | 'inconnu';
  aide: string;
}

/** Fluides dont la consommation est saisonnière — même liste que HEATING_TYPES
 *  au serveur (rp_analysis_run.py). Ce sont eux qui appellent une saison de
 *  chauffe ; l'électricité la mérite aussi dès qu'on l'explique par les DJU. */
const FLUIDES_CHAUFFAGE = new Set([
  'gaz', 'fioul', 'bois', 'granules', 'reseau_chaleur', 'propane', 'charbon', 'autre',
]);

const FEW_BUILDINGS_THRESHOLD = 5;

// Couleurs du graphique. Réel et théorique sont une paire orange/bleu —
// lisible pour les daltoniens, et ce sont déjà les teintes des tableaux
// (rouge/bleu) rapprochées. La référence est neutre : c'est un contexte, pas
// une série à comparer. La jauge est la seule à porter vert/rouge, parce
// qu'un gain est un jugement, et son signe est écrit en toutes lettres.
const COULEUR_REFERENCE = '#94a3b8';
const COULEUR_REEL = '#ea580c';
const COULEUR_THEORIQUE = '#2563eb';
const COULEUR_GAIN_POSITIF = '#15803d';
const COULEUR_GAIN_NEGATIF = '#b91c1c';
const JAUGE_AMPLITUDE_PCT = 30;

export type ClimateByYear = Record<number, Record<number, { dju: number | null; djf: number | null }>>;

/**
 * Le sort d'une consigne manuelle vis-à-vis des chiffres affichés.
 *
 * `appliquee` — le modèle mesuré porte les mêmes variables et la même saison :
 * les chiffres en viennent. `attente` — la consigne a été enregistrée après le
 * dernier calcul. `ignoree` — un calcul a tourné depuis, et les chiffres ne la
 * suivent toujours pas : quelque chose l'a écartée, et il faut le dire.
 */
export type EtatConsigne = 'appliquee' | 'attente' | 'ignoree';

export interface MeterCard {
  meter_id: number;
  meter_ref: string;
  fluid_type: string;
  model: AnalysisModel;            // modèle automatique qui a produit les chiffres affichés
  override: AnalysisModel | null;  // consigne manuelle enregistrée, cf. etatConsigne()
  results: Record<number, Record<number, AnalysisResult>>; // year → month → result
}

export interface BuildingCard {
  building: AnalysisBuilding;
  meterCards: MeterCard[];
  /** DJU/DJF mensuels du bâtiment — les mêmes pour tous ses compteurs. */
  climate: ClimateByYear;
}

interface ClimateEdit {
  batId: number;
  year: number;
  meterId: number;  // le tableau dans lequel les champs de saisie s'ouvrent
  dju: Record<number, number | null>;
  djf: Record<number, number | null>;
  original: { dju: Record<number, number | null>; djf: Record<number, number | null> };
}

interface ChartTotals {
  reference: number;
  actual: number;
  theoretical: number;
  gain: number;
  gainPct: number | null;
  refMonths: number;
  workMonths: number;
}

@Component({
  standalone: true,
  imports: [CommonModule, FormsModule, GroupKindSelectorComponent, NgxEchartsDirective],
  templateUrl: './rp_analysis.component.html',
})
export class RpAnalysisComponent implements OnInit {
  groupId: number | null = null;
  filteredBatIds: number[] | null = null;

  // Config
  availableYears: number[] = [];
  yearQuality: Record<string, YearQuality> = {};
  buildings: AnalysisBuilding[] = [];
  buildingCount = 0;
  fluidsPresent: string[] = [];
  isLoadingConfig = false;
  configError = '';

  // Year selection
  selectedRefYears: Set<number> = new Set();
  selectedWorkYears: Set<number> = new Set();

  /**
   * Mois retenus dans chaque année de référence. Une année devient référence
   * avec ses douze mois cochés : la première approche reste « je choisis des
   * années », et décocher des mois n'est qu'un affinage. L'entrée disparaît
   * avec l'année.
   */
  refMonths: Record<number, Set<number>> = {};
  /** Années dont le détail mensuel est déplié — affichage seul. */
  expandedRefYears: Set<number> = new Set();

  // Run
  isRunning = false;
  runError = '';
  runSummary: {
    buildings_analyzed: number; models_created: number; models_reused: number;
    models_purged: number; results_stored: number;
    work_years: number[]; annees_en_base: number[] | null;
  } | null = null;
  /** Ce que le dernier calcul a dû faire autrement que demandé. Le serveur les
   *  renvoyait déjà ; la vue les jetait, et un compteur qui n'avait pas suivi
   *  sa consigne était indiscernable d'un compteur nominal. */
  runWarnings: AnalysisRunWarning[] = [];
  trackByWarning = (i: number, w: AnalysisRunWarning) => `${w.motif}#${w.meter_id ?? 'tous'}#${i}`;

  // Results
  isLoadingResults = false;
  resultsError = '';
  seriesError = '';
  models: AnalysisModel[] = [];
  results: AnalysisResult[] = [];
  reference: AnalysisReferencePoint[] = [];
  climate: AnalysisClimatePoint[] = [];

  // ---------------------------------------------------------------------------
  // Vues calculées — et non recalculées à chaque passe de détection
  //
  // Ces deux-là étaient des accesseurs appelés par le gabarit. Un accesseur qui
  // FABRIQUE des objets en fait voir de nouveaux à chaque passe : *ngFor, qui
  // compare par identité faute de trackBy, détruit alors toutes ses vues et les
  // recrée. Formulaire fermé, cela ne se voyait pas. Formulaire ouvert, les
  // [(ngModel)] recréés avec les vues réécrivent leur valeur dans une microtâche
  // et appellent markForCheck() : la passe suivante recrée tout, et Angular ne
  // se stabilise jamais — « NG0103: Infinite change detection », par centaines
  // dans la console dès le clic sur « Modifier le modèle ».
  //
  // Les deux sont donc recalculées quand les DONNÉES changent, par rebuildVues().
  // Les options des graphiques suivent la même règle : un objet neuf à chaque
  // passe ferait redessiner les courbes en boucle.
  // ---------------------------------------------------------------------------
  buildingCards: BuildingCard[] = [];
  aggregate: Record<number, Record<number, { actual: number; theoretical: number }>> = {};
  chartOptions: EChartsCoreOption | null = null;
  gaugeOptions: EChartsCoreOption | null = null;
  chartTotals: ChartTotals | null = null;
  /** Fluide montré par le graphique : 'all' ou une clé de METER_TYPES. */
  chartFluid = 'all';

  /** Identités stables pour *ngFor : seconde ligne de défense si l'une de ces
   *  listes redevenait un jour calculée à la volée. */
  trackByBatId = (_: number, card: BuildingCard) => card.building.bat_id;
  trackByMeterId = (_: number, card: MeterCard) => card.meter_id;
  trackByIndex = (i: number) => i;

  private rebuildVues(): void {
    // Les indicateurs sont dérivés des modèles : ils périment avec eux.
    this.indicateursCache.clear();
    this.buildingCards = this.computeBuildingCards();
    this.aggregate = this.computeAggregate();
    this.rebuildCharts();
  }

  rebuildCharts(): void {
    this.computeCharts();
  }

  // Filters
  filterWorkYear: number | null = null;

  readonly meterTypeLabel = Object.fromEntries(METER_TYPES.map(t => [t.key, t.label]));
  readonly monthLabels = MONTH_LABELS;
  readonly months = MONTHS;

  // ---------------------------------------------------------------------------
  // Model editing
  // ---------------------------------------------------------------------------
  editKey: string | null = null; // meter_id as string
  editIsSaving = false;
  editIsDeleting = false;
  editError = '';
  modelsAwaitingRun = false; // un modèle manuel a été enregistré ou supprimé depuis le dernier calcul
  /** Le formulaire porte les VARIABLES et la SAISON : les coefficients ne se
   *  saisissent pas, le serveur les mesure sur les années de référence. */
  editForm: {
    scope: 'meter' | 'global';
    useDju: boolean;
    useDjf: boolean;
    /** Le modèle retenu quand aucune case climatique n'est cochée. `constante`
     *  par défaut — douze paramètres se demandent, ils ne se reçoivent pas.
     *  Sans effet dès qu'une case climatique l'est. */
    sansClimat: 'constante' | 'profil_mensuel';
    originalMeterId: number;
    fluidType: string;
    /** Faux : le modèle vaut toute l'année, comme avant cette saisie. */
    limiterChauffe: boolean;
    heatingMonths: Set<number>;
  } = {
    scope: 'meter', useDju: false, useDjf: false, sansClimat: 'constante',
    originalMeterId: 0, fluidType: '',
    limiterChauffe: false, heatingMonths: new Set(MONTHS),
  };

  /** Ce que le formulaire désigne, montré à côté des cases. */
  get editFormClimateType(): ClimateType {
    return this.climateTypeOf(
      this.editForm.useDju, this.editForm.useDjf, this.editForm.sansClimat);
  }

  private climateTypeOf(
    useDju: boolean, useDjf: boolean, sansClimat: 'constante' | 'profil_mensuel',
  ): ClimateType {
    if (useDju && useDjf) return 'dju_djf';
    if (useDju) return 'dju';
    if (useDjf) return 'djf';
    return sansClimat;
  }

  /** Le nom courant d'un modèle — `none` rendu comme profil mensuel.
   *
   * Même rôle que `normaliser_climat` au serveur : une consigne enregistrée
   * sous le nouveau nom et un modèle calculé avant le renommage désignent le
   * même modèle, et les comparer littéralement ferait passer une consigne
   * appliquée pour une consigne écartée. */
  private climatNormalise(ct: string): string {
    return ct === 'none' ? 'profil_mensuel' : ct;
  }

  /** Ouvre le formulaire sur le modèle MANUEL déjà enregistré s'il y en a un.
   *
   * Prérempli depuis le modèle automatique, le formulaire donnait à relire les
   * variables calculées et non celles que l'utilisateur avait choisies : son
   * propre réglage était invisible, et le réenregistrer l'écrasait. Le
   * compteur et le fluide sont passés à part, car un override global porte
   * `meter_id = 0` et ne dit pas sur quel compteur on travaille.
   */
  startEditModel(meterId: number, fluidType: string, courant: AnalysisModel): void {
    const source = this.manualOverride(meterId, fluidType) ?? courant;
    const mois = (source.heating_months ?? []).filter(m => m >= 1 && m <= 12);
    this.editKey = `${meterId}`;
    this.editError = '';
    this.editForm = {
      scope: source.is_global ? 'global' : 'meter',
      useDju: source.climate_type === 'dju' || source.climate_type === 'dju_djf',
      useDjf: source.climate_type === 'djf' || source.climate_type === 'dju_djf',
      sansClimat: this.climatNormalise(source.climate_type) === 'profil_mensuel'
        ? 'profil_mensuel' : 'constante',
      originalMeterId: meterId,
      fluidType,
      limiterChauffe: mois.length > 0 && mois.length < 12,
      heatingMonths: new Set(mois.length ? mois : MONTHS),
    };
  }

  // ---- Saison de chauffe ----------------------------------------------------

  /** La saison n'a de sens que pour un poste saisonnier : un fluide de
   *  chauffage, ou une électricité qu'on explique par les DJU. */
  showHeatingMonths(fluidType: string): boolean {
    return FLUIDES_CHAUFFAGE.has(fluidType) || this.editForm.useDju;
  }

  isHeatingMonthSelected(month: number): boolean {
    return this.editForm.heatingMonths.has(month);
  }

  toggleHeatingMonth(month: number): void {
    const mois = new Set(this.editForm.heatingMonths);
    if (mois.has(month)) mois.delete(month); else mois.add(month);
    this.editForm.heatingMonths = mois;
  }

  setAllHeatingMonths(tous: boolean): void {
    this.editForm.heatingMonths = new Set(tous ? MONTHS : []);
  }

  /** La saison d'un modèle, en clair — vide quand il vaut toute l'année. */
  heatingMonthsLabel(m: AnalysisModel): string {
    const mois = (m.heating_months ?? []).filter(x => x >= 1 && x <= 12).sort((a, b) => a - b);
    if (!mois.length || mois.length === 12) return '';
    return mois.map(x => MONTH_LABELS[x - 1]).join(', ');
  }

  cancelEditModel(): void {
    this.editKey = null;
    this.editError = '';
  }

  isEditing(meterId: number): boolean {
    return this.editKey === `${meterId}`;
  }

  get editBusy(): boolean { return this.editIsSaving || this.editIsDeleting; }

  saveEditModel(): void {
    if (!this.groupId || this.editBusy) return;
    const f = this.editForm;
    // Une saison vide voudrait dire « ce compteur ne consomme jamais » : le
    // théorique serait nul toute l'année, et la régression n'aurait aucun mois
    // à se mettre sous la dent. C'est une demande contradictoire, pas un
    // réglage — on le dit plutôt que de laisser le serveur la refuser.
    const saisonLimitee = f.limiterChauffe && this.showHeatingMonths(f.fluidType);
    if (saisonLimitee && f.heatingMonths.size === 0) {
      this.editError = 'Cochez au moins un mois de chauffe, ou décochez la restriction saisonnière.';
      return;
    }
    const req: AnalysisModelSaveRequest = {
      group_id: this.groupId,
      meter_id: f.scope === 'global' ? 0 : f.originalMeterId,
      fluid_type: f.fluidType,
      climate_type: this.climateTypeOf(f.useDju, f.useDjf, f.sansClimat),
      // Vide = toute l'année. Douze mois cochés valent la même chose côté
      // serveur, on les envoie tels quels.
      heating_months: saisonLimitee ? [...f.heatingMonths].sort((a, b) => a - b) : [],
    };
    this.editIsSaving = true;
    this.editError = '';
    this.rpService.saveAnalysisModel(req).subscribe({
      next: () => {
        this.editIsSaving = false;
        this.editKey = null;
        // Enregistrer un modèle ne recalcule rien : le serveur ne lit les
        // modèles manuels qu'au lancement d'une analyse. Sans ce message, les
        // chiffres inchangés laissaient croire que la modification n'avait pas
        // pris.
        this.modelsAwaitingRun = true;
        this.loadResults();
      },
      error: err => {
        this.editIsSaving = false;
        this.editError = err?.error?.error || 'Erreur lors de la sauvegarde';
      },
    });
  }

  /** Supprime la consigne manuelle : le prochain calcul rechoisit les variables
   *  par corrélation. Le modèle automatique et ses chiffres restent affichés
   *  jusque-là, d'où la même bannière que pour un enregistrement. */
  deleteManualModel(override: AnalysisModel, fluidType: string): void {
    if (!this.groupId || this.editBusy) return;
    const portee = override.is_global
      ? `tous les compteurs ${this.meterTypeLabel[fluidType] || fluidType}`
      : 'ce compteur';
    if (!confirm(`Supprimer le modèle manuel (${portee}) et revenir au choix automatique des variables ?`)) return;
    this.editIsDeleting = true;
    this.editError = '';
    this.rpService.deleteAnalysisModel(this.groupId, override.is_global ? 0 : override.meter_id, fluidType).subscribe({
      next: () => {
        this.editIsDeleting = false;
        this.editKey = null;
        this.modelsAwaitingRun = true;
        this.loadResults();
      },
      error: err => {
        this.editIsDeleting = false;
        this.editError = err?.error?.error || 'Erreur lors de la suppression';
      },
    });
  }

  // ---------------------------------------------------------------------------
  // DJU/DJF editing — un bâtiment × une année, dans le tableau d'un compteur
  // ---------------------------------------------------------------------------
  climateEdit: ClimateEdit | null = null;
  climateEditSaving = false;
  climateEditError = '';
  climateAwaitingRun = false; // des DJU/DJF ont été modifiés depuis le dernier calcul
  climateRefused: { type: string; month: number; reason: string }[] = [];
  climateSharedWarning = false;

  startEditClimate(card: BuildingCard, year: number, meterId: number): void {
    const months = card.climate[year] || {};
    const dju: Record<number, number | null> = {};
    const djf: Record<number, number | null> = {};
    for (const mo of MONTHS) {
      dju[mo] = months[mo]?.dju ?? null;
      djf[mo] = months[mo]?.djf ?? null;
    }
    this.climateEdit = {
      batId: card.building.bat_id, year, meterId, dju, djf,
      original: { dju: { ...dju }, djf: { ...djf } },
    };
    this.climateEditError = '';
    this.climateRefused = [];
  }

  cancelEditClimate(): void {
    this.climateEdit = null;
    this.climateEditError = '';
  }

  isEditingClimate(batId: number, year: number, meterId: number): boolean {
    const e = this.climateEdit;
    return !!e && e.batId === batId && e.year === year && e.meterId === meterId;
  }

  /** Le bâtiment et l'année sont en cours de modification dans UN AUTRE tableau. */
  isClimateEditedElsewhere(batId: number, year: number, meterId: number): boolean {
    const e = this.climateEdit;
    return !!e && e.batId === batId && e.year === year && e.meterId !== meterId;
  }

  /** Un mois sans relevé ne se modifie pas : il n'y a rien à mettre à l'échelle. */
  climateCellEditable(type: 'dju' | 'djf', month: number): boolean {
    return this.climateEdit?.original[type][month] != null;
  }

  private climateChanges(): { dju: Record<number, number>; djf: Record<number, number> } {
    const out = { dju: {} as Record<number, number>, djf: {} as Record<number, number> };
    const e = this.climateEdit;
    if (!e) return out;
    for (const type of ['dju', 'djf'] as const) {
      for (const mo of MONTHS) {
        const avant = e.original[type][mo];
        const apres = e[type][mo];
        if (avant == null || apres == null) continue;
        if (Math.abs(Number(apres) - avant) > 1e-9) out[type][mo] = Number(apres);
      }
    }
    return out;
  }

  get climateHasChanges(): boolean {
    const c = this.climateChanges();
    return Object.keys(c.dju).length + Object.keys(c.djf).length > 0;
  }

  saveEditClimate(): void {
    const e = this.climateEdit;
    if (!this.groupId || !e || this.climateEditSaving) return;
    const changes = this.climateChanges();
    if (!this.climateHasChanges) { this.cancelEditClimate(); return; }
    this.climateEditSaving = true;
    this.climateEditError = '';
    this.rpService.setClimateMonthly(this.groupId, e.batId, e.year, changes.dju, changes.djf).subscribe({
      next: res => {
        this.climateEditSaving = false;
        this.climateRefused = res.refused;
        this.climateSharedWarning = res.updated.some(u => u.shared);
        if (res.updated.length) this.climateAwaitingRun = true;
        this.climateEdit = null;
        this.loadResults();
      },
      error: err => {
        this.climateEditSaving = false;
        this.climateEditError = err?.error?.error || 'Erreur lors de l\'enregistrement des DJU/DJF';
      },
    });
  }

  constructor(
    private rpService: RealPerformancesService,
    private filterService: FilterService,
    private batService: BatService,
    public rolesService: RolesService,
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
    this.models = [];
    this.results = [];
    this.reference = [];
    this.climate = [];
    this.runSummary = null;
    this.runWarnings = [];
    this.editKey = null;
    this.climateEdit = null;
    this.modelsAwaitingRun = false;
    this.climateAwaitingRun = false;
    this.climateRefused = [];
    this.chartFluid = 'all';
    this.rebuildVues(); // sinon les cartes du groupe précédent restent à l'écran
    this.loadConfig();
    this.loadResults();
  }

  onKindChanged(_kindId: number): void { this.resolveFilters(); }
  onFiltersChanged(): void { this.resolveFilters(); }

  private resolveFilters(): void {
    if (!this.groupId) return;
    const fp = this.filterService.filtrePrincipal;
    const fs = this.filterService.filtreSecondaire;
    if (!fp.length && !fs.length && !this.filterService.with_pot && !this.filterService.pot_only) {
      this.filteredBatIds = null;
      this.loadConfig();
      this.loadResults();
      return;
    }
    this.batService.getBatList(
      this.filterService.group_id, fp, fs, 0, 1000000,
      this.filterService.with_pot, this.filterService.pot_only,
    ).subscribe({
      next: (res: { batiment_ids: number[] }) => {
        this.filteredBatIds = res.batiment_ids;
        this.loadConfig();
        this.loadResults();
      },
      error: () => { this.filteredBatIds = null; this.loadConfig(); this.loadResults(); },
    });
  }

  loadConfig(): void {
    this.isLoadingConfig = true;
    this.configError = '';
    this.rpService.getAnalysisConfig(this.groupId!).subscribe({
      next: res => {
        this.availableYears = res.available_years;
        this.yearQuality = res.year_quality;
        this.buildings = res.buildings;
        this.buildingCount = res.building_count;
        this.fluidsPresent = res.fluids_present;
        this.isLoadingConfig = false;
        this.rebuildVues();
      },
      error: err => {
        this.configError = err?.error?.error || 'Erreur chargement configuration';
        this.isLoadingConfig = false;
        this.rebuildVues();
      },
    });
  }

  loadResults(): void {
    if (!this.groupId) return;
    this.isLoadingResults = true;
    this.resultsError = '';
    this.rpService.getAnalysisResults(this.groupId, this.filterWorkYear ?? undefined).subscribe({
      next: res => {
        this.models = res.models;
        this.results = this.dernieresApplications(res.results);
        this.reference = res.reference ?? [];
        this.climate = res.climate ?? [];
        this.seriesError = res.series_error ?? '';
        this.isLoadingResults = false;
        this.rebuildVues();
      },
      error: err => {
        this.resultsError = err?.error?.error || 'Erreur chargement résultats';
        this.isLoadingResults = false;
        this.rebuildVues();
      },
    });
  }

  toggleRefYear(year: number): void {
    if (this.selectedRefYears.has(year)) {
      this.selectedRefYears.delete(year);
      this.oublierMoisDe(year);
    } else {
      this.selectedRefYears.add(year);
      this.selectedWorkYears.delete(year);
      // Année entière par défaut : la sélection mensuelle est un affinage,
      // pas un passage obligé.
      this.refMonths[year] = new Set(MONTHS);
    }
    this.selectedRefYears = new Set(this.selectedRefYears);
    this.selectedWorkYears = new Set(this.selectedWorkYears);
  }

  toggleWorkYear(year: number): void {
    if (this.selectedWorkYears.has(year)) {
      this.selectedWorkYears.delete(year);
    } else {
      this.selectedWorkYears.add(year);
      this.selectedRefYears.delete(year);
      this.oublierMoisDe(year);
    }
    this.selectedRefYears = new Set(this.selectedRefYears);
    this.selectedWorkYears = new Set(this.selectedWorkYears);
  }

  private oublierMoisDe(year: number): void {
    delete this.refMonths[year];
    this.expandedRefYears.delete(year);
    this.expandedRefYears = new Set(this.expandedRefYears);
  }

  // ---------------------------------------------------------------------------
  // Période de référence — au mois près
  //
  // L'année reste la première approche : un clic suffit, et les douze mois
  // sont pris. Le détail ne s'ouvre que si on le demande, année par année, et
  // ce qui part au serveur ne porte que les années réellement raccourcies —
  // une année entière n'y figure pas, si bien qu'une analyse menée sans
  // toucher aux mois envoie exactement ce qu'elle envoyait avant.
  // ---------------------------------------------------------------------------

  get refYearsSorted(): number[] {
    return [...this.selectedRefYears].sort((a, b) => a - b);
  }

  isRefYearExpanded(year: number): boolean { return this.expandedRefYears.has(year); }

  toggleRefYearDetail(year: number): void {
    if (this.expandedRefYears.has(year)) this.expandedRefYears.delete(year);
    else this.expandedRefYears.add(year);
    this.expandedRefYears = new Set(this.expandedRefYears);
  }

  isRefMonthSelected(year: number, month: number): boolean {
    const mois = this.refMonths[year];
    return !mois || mois.has(month);
  }

  toggleRefMonth(year: number, month: number): void {
    const mois = new Set(this.refMonths[year] ?? MONTHS);
    if (mois.has(month)) mois.delete(month); else mois.add(month);
    this.refMonths[year] = mois;
  }

  setAllRefMonths(year: number, tous: boolean): void {
    this.refMonths[year] = new Set(tous ? MONTHS : []);
  }

  refMonthCount(year: number): number {
    return (this.refMonths[year] ?? new Set(MONTHS)).size;
  }

  /** Cette année de référence est-elle raccourcie ? */
  refYearIsPartial(year: number): boolean {
    const n = this.refMonthCount(year);
    return n > 0 && n < 12;
  }

  /** Années de référence dont tous les mois ont été décochés : demande vide. */
  get refYearsWithoutMonths(): number[] {
    return this.refYearsSorted.filter(y => this.refMonthCount(y) === 0);
  }

  /** Ce qui part au serveur : les seules années raccourcies. */
  private refMonthsPayload(): Record<string, number[]> {
    const out: Record<string, number[]> = {};
    for (const y of this.refYearsSorted) {
      if (this.refYearIsPartial(y)) {
        out[String(y)] = [...this.refMonths[y]].sort((a, b) => a - b);
      }
    }
    return out;
  }

  /** Résumé lisible de la période de référence, sous les pastilles d'années. */
  get refPeriodSummary(): string {
    const partielles = this.refYearsSorted.filter(y => this.refYearIsPartial(y));
    if (!partielles.length) return '';
    return partielles
      .map(y => `${y} : ${[...this.refMonths[y]].sort((a, b) => a - b)
        .map(m => MONTH_LABELS[m - 1]).join(', ')}`)
      .join(' · ');
  }

  get canRun(): boolean {
    return !this.isRunning
      && this.selectedRefYears.size > 0
      && this.selectedWorkYears.size > 0
      && this.refYearsWithoutMonths.length === 0
      && !!this.groupId;
  }

  /** Pourquoi le bouton de lancement est éteint, en clair sous lui. */
  get runBlockedReason(): string {
    if (this.isRunning) return '';
    if (!this.groupId) return 'Sélectionnez un groupe.';
    if (!this.selectedRefYears.size && !this.selectedWorkYears.size) return 'Choisissez au moins une année de référence et une année de travail.';
    if (!this.selectedRefYears.size) return 'Il manque une année de référence.';
    if (!this.selectedWorkYears.size) return 'Il manque une année de travail.';
    const vides = this.refYearsWithoutMonths;
    if (vides.length) {
      return `Aucun mois retenu pour ${vides.join(', ')} : cochez au moins un mois, ou retirez l'année de la référence.`;
    }
    return '';
  }

  runAnalysis(): void {
    if (!this.canRun) return;
    this.isRunning = true;
    this.runError = '';
    this.runSummary = null;
    this.runWarnings = [];
    this.rpService.runAnalysis(
      this.groupId!,
      [...this.selectedRefYears].sort(),
      [...this.selectedWorkYears].sort(),
      this.refMonthsPayload(),
    ).subscribe({
      next: res => {
        this.isRunning = false;
        this.modelsAwaitingRun = false;  // les modèles manuels viennent d'être appliqués
        this.climateAwaitingRun = false; // et les DJU/DJF relus
        this.climateRefused = [];
        this.runSummary = {
          buildings_analyzed: res.buildings_analyzed,
          models_created: res.models_created,
          models_reused: res.models_reused,
          models_purged: res.models_purged ?? 0,
          results_stored: res.results_stored,
          work_years: res.work_years ?? [],
          annees_en_base: res.annees_en_base ?? null,
        };
        this.runWarnings = res.avertissements ?? [];
        this.loadResults();
      },
      error: err => {
        this.isRunning = false;
        this.runError = err?.error?.error || 'Erreur lors de l\'analyse';
      },
    });
  }

  // ---------------------------------------------------------------------------
  // Helpers — year quality badge
  // ---------------------------------------------------------------------------

  yearBadgeClass(year: number): string {
    const q = this.yearQuality[year.toString()];
    if (!q) return 'bg-gray-200 text-gray-500';
    if (q.all_valid) return 'bg-green-100 text-green-700 border border-green-300';
    return 'bg-yellow-100 text-yellow-700 border border-yellow-300';
  }

  yearBadgeTip(year: number): string {
    const q = this.yearQuality[year.toString()];
    if (!q) return 'Aucune donnée de qualité';
    return `${q.meters_ok}/${q.meters_total} vérif. valides`;
  }

  yearIsRef(year: number): boolean { return this.selectedRefYears.has(year); }
  yearIsWork(year: number): boolean { return this.selectedWorkYears.has(year); }

  /** Les années de travail restées en base que le dernier calcul n'a pas demandées.
   *
   * Vide dans le cas nominal : le calcul efface les résultats du modèle de
   * chaque compteur qu'il retraverse. Non vide, ce sont les années d'un
   * compteur SAUTÉ — sans relevé sur la période, ou sans assez de mois de
   * référence —, dont les chiffres datent d'un passage antérieur. Les
   * avertissements nomment ces compteurs ; cette ligne-ci dit quelles années
   * continuent d'ouvrir une colonne, ce qu'il fallait jusqu'ici lire en SQL.
   */
  get anneesHorsCalcul(): number[] {
    const demandees = new Set(this.runSummary?.work_years ?? []);
    return (this.runSummary?.annees_en_base ?? []).filter(y => !demandees.has(y));
  }

  // ---------------------------------------------------------------------------
  // Results — helpers
  // ---------------------------------------------------------------------------

  /** Les résultats du DERNIER calcul de chaque compteur, et eux seuls.
   *
   * Même règle qu'au serveur, dans `transversalite/consommations.
   * dernieres_applications` : pour un compteur, seules comptent les lignes dont
   * le couple (`computed_at`, `model_id`) est le plus récent.
   *
   * Pourquoi ici, alors que le calcul purge désormais à la source : la purge ne
   * nettoie que les compteurs qu'un nouveau calcul retraverse. Un compteur sans
   * relevé sur la période, ou sauté faute de mois de référence, garde les
   * lignes de ses essais passés — c'est voulu, ses chiffres datent d'alors —, et
   * une base remplie avant le correctif en est pleine. Ce filtre est donc le
   * filet : sans lui, une année abandonnée ouvrait une colonne de plus
   * (`workYearsInResults` ne regardait pas le modèle retenu) tout en entrant
   * dans le gain global.
   *
   * `computed_at` vide — lignes antérieures à son exposition par l'API — n'écarte
   * rien : trancher sur des dates toutes vides reviendrait à laisser l'ordre des
   * lignes désigner le gagnant, ce dont ce fichier se garde partout ailleurs.
   * C'est alors `autoModelByMeter` qui tranche, sur la date du MODÈLE, et son
   * choix ne dépend pas de l'ordre. Mieux vaut un reliquat affiché qu'un calcul
   * effacé de l'écran au hasard.
   */
  private dernieresApplications(results: AnalysisResult[]): AnalysisResult[] {
    const derniere = new Map<number, { quand: string; modele: number }>();
    for (const r of results ?? []) {
      const quand = r.computed_at || '';
      const vue = derniere.get(r.meter_id);
      if (!vue || quand > vue.quand) derniere.set(r.meter_id, { quand, modele: r.model_id });
    }
    return (results ?? []).filter(r => {
      const vue = derniere.get(r.meter_id);
      if (!vue || !vue.quand) return true; // aucune ligne datable, cf. ci-dessus
      // Le modèle compte autant que la date : à `computed_at` égal — deux
      // modèles écrits dans le même passage, ce que les doublons hérités
      // permettaient — garder les deux compterait deux fois la même mesure.
      return (r.computed_at || '') === vue.quand && r.model_id === vue.modele;
    });
  }

  get filteredBuildings(): AnalysisBuilding[] {
    if (!this.filteredBatIds) return this.buildings;
    const ids = new Set(this.filteredBatIds);
    return this.buildings.filter(b => ids.has(b.bat_id));
  }

  get displayMode(): 'few' | 'many' | 'none' {
    if (!this.results.length) return 'none';
    return this.filteredBuildings.length <= FEW_BUILDINGS_THRESHOLD ? 'few' : 'many';
  }

  get workYearsInResults(): number[] {
    return [...new Set(this.results.map(r => r.work_year))].sort();
  }

  get displayedWorkYears(): number[] {
    return this.filterWorkYear
      ? [this.filterWorkYear]
      : this.workYearsInResults;
  }

  /** Fluides présents dans les modèles courants, pour le sélecteur du graphique. */
  get fluidsInResults(): string[] {
    return [...new Set([...this.autoModelByMeter().values()].map(m => m.fluid_type))].sort();
  }

  // ---- "Few buildings" view ----

  /** Le modèle automatique courant de chaque compteur : le plus récemment calculé.
   *
   * Le calcul n'en laisse plus qu'un par compteur : il efface les périmés avec
   * leurs résultats (`rp_analysis_run._purger_modeles_perimes`). Mais la table
   * en a longtemps porté plusieurs — un par jeu d'années de référence, et un de
   * plus chaque fois qu'un modèle manuel changeait le type climatique, puisque
   * la recherche du modèle à réutiliser inclut `climate_type` —, et un compteur
   * qu'aucun nouveau calcul ne retraverse garde les siens. Les additionner
   * compterait deux fois la même consommation, et les ranger dans une Map par
   * compteur laissait l'ordre des lignes décider du gagnant.
   */
  private autoModelByMeter(): Map<number, AnalysisModel> {
    const courant = new Map<number, AnalysisModel>();
    for (const m of this.models) {
      if (m.is_global || m.is_manual) continue; // les manuels sont des consignes, pas des calculs
      const garde = courant.get(m.meter_id);
      const plusRecent = !garde
        || (m.created_at || '') > (garde.created_at || '')
        || ((m.created_at || '') === (garde.created_at || '') && m.id > garde.id);
      if (plusRecent) courant.set(m.meter_id, m);
    }
    return courant;
  }

  /** Identifiants des modèles dont les résultats comptent. */
  private retainedModelIds(): Set<number> {
    return new Set([...this.autoModelByMeter().values()].map(m => m.id));
  }

  /** Le modèle manuel qui s'appliquera au prochain calcul, s'il existe.
   *
   * Même précédence que le serveur (rp_analysis_run) : le modèle du compteur
   * d'abord, le modèle global du fluide ensuite ; à doublons, le plus ancien,
   * qui est celui que l'enregistrement met à jour.
   */
  manualOverride(meterId: number, fluidType: string): AnalysisModel | null {
    const plusAncien = (l: AnalysisModel[]) =>
      l.length ? l.reduce((a, b) => (a.id <= b.id ? a : b)) : null;
    return plusAncien(this.models.filter(m => m.is_manual && !m.is_global && m.meter_id === meterId))
        ?? plusAncien(this.models.filter(m => m.is_manual && m.is_global && m.fluid_type === fluidType));
  }

  /** La consigne manuelle est-elle dans les chiffres affichés ? `null` s'il n'y
   *  en a pas.
   *
   * Lu dans les DONNÉES, pas dans un drapeau d'interface. Le modèle affiché est
   * celui qu'a écrit le dernier calcul : s'il porte les mêmes variables et la
   * même saison que la consigne, c'est qu'il en vient. L'ancienne version
   * annonçait « appliqué au prochain calcul » dès qu'une consigne existait —
   * c'est-à-dire pour toujours, y compris juste après le calcul qui venait de
   * l'appliquer. Rien ne distinguait alors une consigne prise en compte d'une
   * consigne écartée.
   *
   * Rend un texte et non un objet : une méthode appelée depuis le gabarit qui
   * FABRIQUE un objet en fait voir un neuf à chaque passe de détection de
   * changement (cf. l'avertissement en tête de ce fichier).
   */
  etatConsigne(mm: MeterCard): EtatConsigne | null {
    const ov = mm.override;
    if (!ov) return null;
    if (this.climatNormalise(ov.climate_type) === this.climatNormalise(mm.model.climate_type)
        && this.memeSaison(ov.heating_months, mm.model.heating_months)) {
      return 'appliquee';
    }
    // Enregistrée après le dernier calcul : normal qu'elle n'y soit pas encore.
    // La date tranche, et elle survit à un rechargement de page — ce que ne
    // ferait pas un booléen posé au moment de l'enregistrement.
    return (ov.created_at || '') > (mm.model.created_at || '') ? 'attente' : 'ignoree';
  }

  /** Deux saisons de chauffe retiennent-elles les mêmes mois ?
   *
   * Vide et douze mois veulent dire la même chose — « toute l'année », ce que
   * `normaliser_mois` rend des deux côtés du serveur. Les comparer tels quels
   * ferait passer une consigne appliquée pour une consigne écartée. */
  private memeSaison(a: number[] | null, b: number[] | null): boolean {
    const cle = (l: number[] | null) => {
      const mois = [...new Set((l ?? []).filter(x => x >= 1 && x <= 12))].sort((x, y) => x - y);
      return mois.length === 12 ? '' : mois.join(',');
    };
    return cle(a) === cle(b);
  }

  private climateByBat(): Map<number, ClimateByYear> {
    const out = new Map<number, ClimateByYear>();
    for (const c of this.climate) {
      if (!out.has(c.bat_id)) out.set(c.bat_id, {});
      const parAnnee = out.get(c.bat_id)!;
      parAnnee[c.year] = parAnnee[c.year] || {};
      parAnnee[c.year][c.month] = { dju: c.dju, djf: c.djf };
    }
    return out;
  }

  private computeBuildingCards(): BuildingCard[] {
    const buildingMap = new Map(this.filteredBuildings.map(b => [b.bat_id, b]));
    const byBat = new Map<number, Map<number, MeterCard>>();
    const retenus = this.retainedModelIds();
    const climat = this.climateByBat();

    for (const m of this.autoModelByMeter().values()) {
      if (!byBat.has(m.bat_id)) byBat.set(m.bat_id, new Map());
      byBat.get(m.bat_id)!.set(m.meter_id, {
        meter_id: m.meter_id,
        meter_ref: m.meter_ref,
        fluid_type: m.fluid_type,
        model: m,
        override: this.manualOverride(m.meter_id, m.fluid_type),
        results: {},
      });
    }

    for (const r of this.results) {
      if (!retenus.has(r.model_id)) continue; // résultats d'un modèle périmé
      const mm = byBat.get(r.bat_id)?.get(r.meter_id);
      if (!mm) continue;
      mm.results[r.work_year] = mm.results[r.work_year] || {};
      mm.results[r.work_year][r.work_month] = r;
    }

    const cards: BuildingCard[] = [];
    for (const [batId, meterMap] of byBat) {
      const building = buildingMap.get(batId);
      if (!building) continue;
      const meterCards = [...meterMap.values()];
      if (meterCards.length > 0) cards.push({ building, meterCards, climate: climat.get(batId) || {} });
    }
    return cards;
  }

  yearGain(mm: MeterCard, year: number): { gain_kwh: number; gain_pct: number | null; theoretical: number; actual: number } {
    const byMonth = mm.results[year] || {};
    let actual = 0, theoretical = 0;
    for (let mo = 1; mo <= 12; mo++) {
      const r = byMonth[mo];
      if (r) {
        actual += r.actual_kwh ?? 0;
        theoretical += r.theoretical_kwh ?? 0;
      }
    }
    const gain_kwh = theoretical - actual;
    const gain_pct = theoretical > 0 ? (gain_kwh / theoretical) * 100 : null;
    return { gain_kwh, gain_pct, theoretical, actual };
  }

  /** Total annuel des DJU ou DJF d'un bâtiment, ou null sans aucun mois. */
  climateYearTotal(card: BuildingCard, year: number, type: 'dju' | 'djf'): number | null {
    const months = card.climate[year];
    if (!months) return null;
    let total = 0, n = 0;
    for (const mo of MONTHS) {
      const v = months[mo]?.[type];
      if (v != null) { total += v; n++; }
    }
    return n ? total : null;
  }

  // ---- "Many buildings" aggregate view ----

  private computeAggregate(): Record<number, Record<number, { actual: number; theoretical: number }>> {
    const agg: Record<number, Record<number, { actual: number; theoretical: number }>> = {};
    const allowedBatIds = this.filteredBatIds ? new Set(this.filteredBatIds) : null;
    const retenus = this.retainedModelIds();
    for (const r of this.results) {
      if (!retenus.has(r.model_id)) continue; // sinon la même consommation est comptée deux fois
      if (this.filterWorkYear && r.work_year !== this.filterWorkYear) continue;
      if (allowedBatIds && !allowedBatIds.has(r.bat_id)) continue;
      agg[r.work_year] = agg[r.work_year] || {};
      agg[r.work_year][r.work_month] = agg[r.work_year][r.work_month] || { actual: 0, theoretical: 0 };
      agg[r.work_year][r.work_month].actual += r.actual_kwh ?? 0;
      agg[r.work_year][r.work_month].theoretical += r.theoretical_kwh ?? 0;
    }
    return agg;
  }

  aggregateGainForYear(year: number): { gain_kwh: number; gain_pct: number | null; actual: number; theoretical: number } {
    const agg = this.aggregate[year] || {};
    let actual = 0, theoretical = 0;
    for (const mo of Object.values(agg)) { actual += mo.actual; theoretical += mo.theoretical; }
    const gain_kwh = theoretical - actual;
    const gain_pct = theoretical > 0 ? (gain_kwh / theoretical) * 100 : null;
    return { gain_kwh, gain_pct, actual, theoretical };
  }

  // ---------------------------------------------------------------------------
  // Graphique — référence à gauche, réel/théorique à droite, jauge du gain
  //
  // Un seul graphique à deux grilles, qui PARTAGENT la même échelle verticale :
  // la consommation « avant » et la consommation « après » se comparent à
  // l'œil, et l'axe de droite n'affiche pas ses graduations pour ne pas
  // laisser croire à une seconde échelle. Les sommes portent sur les
  // bâtiments affichés (filtres compris), le fluide choisi, et l'année de
  // travail filtrée s'il y en a une.
  // ---------------------------------------------------------------------------

  private computeCharts(): void {
    const retenus = this.retainedModelIds();
    const allowed = new Set(this.filteredBuildings.map(b => b.bat_id));
    const fluidOf = new Map(this.models.map(m => [m.id, m.fluid_type]));
    const fluidOk = (f: string | undefined) => this.chartFluid === 'all' || f === this.chartFluid;

    const refAgg = new Map<string, number>();
    for (const p of this.reference) {
      if (!retenus.has(p.model_id) || !allowed.has(p.bat_id) || !fluidOk(p.fluid_type)) continue;
      const k = this.monthKey(p.year, p.month);
      refAgg.set(k, (refAgg.get(k) ?? 0) + (p.actual_kwh ?? 0));
    }
    const workAgg = new Map<string, { actual: number; theoretical: number }>();
    for (const r of this.results) {
      if (!retenus.has(r.model_id) || !allowed.has(r.bat_id) || !fluidOk(fluidOf.get(r.model_id))) continue;
      if (this.filterWorkYear && r.work_year !== this.filterWorkYear) continue;
      const k = this.monthKey(r.work_year, r.work_month);
      const cur = workAgg.get(k) ?? { actual: 0, theoretical: 0 };
      cur.actual += r.actual_kwh ?? 0;
      cur.theoretical += r.theoretical_kwh ?? 0;
      workAgg.set(k, cur);
    }

    const refKeys = [...refAgg.keys()].sort();
    const workKeys = [...workAgg.keys()].sort();
    if (!refKeys.length && !workKeys.length) {
      this.chartOptions = null;
      this.gaugeOptions = null;
      this.chartTotals = null;
      return;
    }

    const refVals = refKeys.map(k => Math.round(refAgg.get(k)!));
    const actualVals = workKeys.map(k => Math.round(workAgg.get(k)!.actual));
    const theoVals = workKeys.map(k => Math.round(workAgg.get(k)!.theoretical));
    const yMax = Math.max(1, ...refVals, ...actualVals, ...theoVals) * 1.08;

    const totals: ChartTotals = {
      reference: refVals.reduce((a, b) => a + b, 0),
      actual: actualVals.reduce((a, b) => a + b, 0),
      theoretical: theoVals.reduce((a, b) => a + b, 0),
      gain: 0, gainPct: null, refMonths: refKeys.length, workMonths: workKeys.length,
    };
    totals.gain = totals.theoretical - totals.actual;
    totals.gainPct = totals.theoretical > 0 ? (totals.gain / totals.theoretical) * 100 : null;
    this.chartTotals = totals;

    const fmt = (v: number) => `${Math.round(v).toLocaleString('fr-FR')} kWh`;
    const sousTitre = { fontSize: 12, fontWeight: 'normal', color: '#6b7280' };
    const grille = { lineStyle: { color: '#eef0f3' } };
    this.chartOptions = {
      animation: false,
      tooltip: { trigger: 'axis', valueFormatter: fmt },
      legend: { top: 0, data: ['Référence mesurée', 'Réel', 'Théorique'] },
      title: [
        { text: 'Période de référence — consommation mesurée', left: '2%', top: 26, textStyle: sousTitre },
        { text: 'Période de travail — réel et théorique', left: '52%', top: 26, textStyle: sousTitre },
      ],
      grid: [
        { left: 64, right: '53%', top: 60, bottom: 52 },
        { left: '52%', right: 16, top: 60, bottom: 52 },
      ],
      xAxis: [
        { type: 'category', gridIndex: 0, data: refKeys.map(k => this.monthLabel(k)), axisLabel: { fontSize: 10 }, axisTick: { alignWithLabel: true } },
        { type: 'category', gridIndex: 1, data: workKeys.map(k => this.monthLabel(k)), axisLabel: { fontSize: 10 }, axisTick: { alignWithLabel: true } },
      ],
      yAxis: [
        { type: 'value', gridIndex: 0, name: 'kWh', nameGap: 14, max: yMax, splitLine: grille,
          axisLabel: { formatter: (v: number) => v.toLocaleString('fr-FR') } },
        // Même échelle que la grille de gauche, graduations masquées : un seul axe.
        { type: 'value', gridIndex: 1, max: yMax, splitLine: grille, axisLabel: { show: false }, axisTick: { show: false } },
      ],
      series: [
        { name: 'Référence mesurée', type: 'bar', xAxisIndex: 0, yAxisIndex: 0, data: refVals, barMaxWidth: 26,
          itemStyle: { color: COULEUR_REFERENCE, borderRadius: [3, 3, 0, 0] } },
        { name: 'Réel', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: actualVals, barMaxWidth: 26,
          itemStyle: { color: COULEUR_REEL, borderRadius: [3, 3, 0, 0] } },
        { name: 'Théorique', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: theoVals, symbol: 'circle', symbolSize: 7,
          lineStyle: { width: 2, color: COULEUR_THEORIQUE }, itemStyle: { color: COULEUR_THEORIQUE } },
      ],
    };

    this.gaugeOptions = totals.gainPct === null ? null : this.buildGauge(totals.gainPct);
  }

  private buildGauge(gainPct: number): EChartsCoreOption {
    const borne = Math.max(-JAUGE_AMPLITUDE_PCT, Math.min(JAUGE_AMPLITUDE_PCT, gainPct));
    const couleur = gainPct >= 0 ? COULEUR_GAIN_POSITIF : COULEUR_GAIN_NEGATIF;
    const signe = gainPct > 0 ? '+' : '';
    const texte = `${signe}${gainPct.toLocaleString('fr-FR', { maximumFractionDigits: 1 })} %`;
    return {
      animation: false,
      series: [{
        type: 'gauge',
        startAngle: 200, endAngle: -20,
        min: -JAUGE_AMPLITUDE_PCT, max: JAUGE_AMPLITUDE_PCT, splitNumber: 6,
        radius: '96%', center: ['50%', '58%'],
        axisLine: { lineStyle: { width: 14, color: [[0.5, '#fecaca'], [1, '#bbf7d0']] } },
        pointer: { length: '58%', width: 5, itemStyle: { color: '#374151' } },
        axisTick: { show: false },
        splitLine: { length: 12, lineStyle: { color: '#ffffff', width: 2 } },
        axisLabel: { distance: 20, fontSize: 10, color: '#6b7280', formatter: (v: number) => `${v > 0 ? '+' : ''}${v}` },
        title: { offsetCenter: [0, '82%'], fontSize: 12, color: '#6b7280' },
        detail: { offsetCenter: [0, '42%'], fontSize: 22, fontWeight: 'bold', color: couleur, formatter: () => texte },
        data: [{ value: borne, name: gainPct >= 0 ? 'Gain global' : 'Surconsommation' }],
      }],
    };
  }

  private monthKey(year: number, month: number): string {
    return `${year}-${String(month).padStart(2, '0')}`;
  }

  private monthLabel(key: string): string {
    const [y, m] = key.split('-');
    return `${MONTH_LABELS[Number(m) - 1]} ${y}`;
  }

  locationLabel(b: AnalysisBuilding): string {
    return [b.id_site, b.id_batiment, b.id_section].filter(Boolean).join(' / ');
  }

  /** La formule mesurée, en clair : c'est la seule façon de la lire, le
   *  formulaire ne permettant plus — à raison — de saisir des coefficients. */
  coefficientsLabel(m: AnalysisModel): string {
    // Une consigne manuelle ne porte pas de coefficients : ils sont mesurés au
    // prochain calcul, sur la ligne automatique. Le `?? 0` ci-dessous écrirait
    // sinon « 0·DJU + 0 », qui fait passer une absence de mesure pour une
    // mesure nulle — un modèle qui prédirait zéro toute l'année.
    if (m.slope === null && m.intercept === null) return '';
    const f = (v: number | null) => (v ?? 0).toLocaleString('fr-FR', { maximumFractionDigits: 2 });
    if (m.climate_type === 'dju_djf') {
      return `${f(m.slope)}·DJU + ${f(m.slope_djf)}·DJF + ${f(m.intercept)}`;
    }
    if (m.climate_type === 'dju') return `${f(m.slope)}·DJU + ${f(m.intercept)}`;
    if (m.climate_type === 'djf') return `${f(m.slope)}·DJF + ${f(m.intercept)}`;
    if (m.climate_type === 'constante') return `${f(m.intercept)} kWh/mois`;
    // Profil mensuel : douze paramètres, qu'aucune formule ne résume. Cette
    // branche rendait une chaîne vide — le contenu entier du modèle était
    // invisible à l'écran, et rien ne disait pourquoi le théorique variait
    // d'un mois sur l'autre. L'amplitude le dit en une ligne ; les douze
    // valeurs sont dans l'infobulle (`profilMensuelDetail`).
    const profil = (m.monthly_baseline ?? []).filter(v => v > 0);
    if (!profil.length) return '';
    return `12 moyennes mensuelles, de ${f(Math.min(...profil))} `
         + `à ${f(Math.max(...profil))} kWh`;
  }

  /** Les douze valeurs d'un profil mensuel, pour l'infobulle de sa fiche.
   *
   * Vide pour tout autre modèle. Un mois à zéro est écrit « — » : c'est soit
   * un mois hors saison de chauffe, soit un mois sans relevé de référence, et
   * dans les deux cas le théorique y vaut zéro. */
  profilMensuelDetail(m: AnalysisModel): string {
    if (this.climatNormalise(m.climate_type) !== 'profil_mensuel') return '';
    const profil = m.monthly_baseline;
    if (!profil?.length) return '';
    return profil
      .map((v, i) => `${MONTH_LABELS[i]} ${v > 0 ? Math.round(v).toLocaleString('fr-FR') : '—'}`)
      .join(' · ');
  }

  // ---------------------------------------------------------------------------
  // Qualité du modèle — les trois indicateurs de l'IPMVP, en clair
  // ---------------------------------------------------------------------------

  /**
   * R², CV(RMSE) et NMBE d'un modèle, chacun avec son critère et son verdict.
   *
   * Les trois sont mesurés sur les mois de référence qui ont servi à
   * l'ajustement. Un mot sur le NMBE, pour qu'il ne trompe personne : sur la
   * période d'ajustement, celui d'un moindre carré avec ordonnée à l'origine
   * est nul par construction. Il passera donc toujours son test ici, et ce
   * sont R² et CV(RMSE) qui jugent réellement le modèle. Il figure dans le
   * triplet parce que l'IPMVP le demande, et parce qu'il cesse d'être nul dès
   * que le modèle est appliqué ailleurs.
   *
   * **Mémoïsé par modèle.** Le gabarit appelle cette méthode à chaque passe de
   * détection ; une méthode qui FABRIQUE des objets en ferait voir de
   * nouveaux à chaque fois, et le `*ngFor` qui les parcourt détruirait puis
   * recréerait ses vues sans fin (cf. l'avertissement sur NG0103 plus haut
   * dans ce fichier). Le cache est vidé par `rebuildVues()`, c'est-à-dire
   * quand les modèles changent.
   */
  private indicateursCache = new Map<number, IndicateurIpmvp[]>();

  indicateursIpmvp(m: AnalysisModel): IndicateurIpmvp[] {
    const connu = this.indicateursCache.get(m.id);
    if (connu) return connu;
    const calcul = this.computeIndicateursIpmvp(m);
    this.indicateursCache.set(m.id, calcul);
    return calcul;
  }

  trackByIndicateur = (_: number, i: IndicateurIpmvp) => i.cle;

  private computeIndicateursIpmvp(m: AnalysisModel): IndicateurIpmvp[] {
    const nb = (v: number, d: number) =>
      v.toLocaleString('fr-FR', { minimumFractionDigits: d, maximumFractionDigits: d });
    const verdict = (ok: boolean | null): 'ok' | 'ko' | 'inconnu' =>
      ok === null ? 'inconnu' : (ok ? 'ok' : 'ko');

    return [
      {
        cle: 'r2',
        label: 'R²',
        valeur: m.r2 === null || m.r2 === undefined ? '—' : nb(m.r2, 2),
        critere: `≥ ${nb(IPMVP_R2_MIN, 2)}`,
        etat: verdict(m.r2 === null || m.r2 === undefined ? null : m.r2 >= IPMVP_R2_MIN),
        aide: "Part de la variation de consommation que le modèle explique. En dessous de "
            + "0,75, le climat n'explique qu'une partie de ce que fait le bâtiment.",
      },
      {
        cle: 'cv_rmse',
        label: 'CV(RMSE)',
        valeur: m.cv_rmse === null || m.cv_rmse === undefined ? '—' : `${nb(m.cv_rmse, 1)} %`,
        critere: `≤ ${IPMVP_CV_RMSE_MAX} %`,
        etat: verdict(m.cv_rmse === null || m.cv_rmse === undefined
          ? null : m.cv_rmse <= IPMVP_CV_RMSE_MAX),
        aide: "Dispersion des écarts mensuels autour du modèle, rapportée à la consommation "
            + "moyenne. C'est lui qui dit si le modèle est assez précis pour mesurer une économie.",
      },
      {
        cle: 'nmbe',
        label: 'NMBE',
        valeur: m.nmbe === null || m.nmbe === undefined ? '—' : `${nb(m.nmbe, 1)} %`,
        critere: `|…| ≤ ${IPMVP_NMBE_MAX} %`,
        etat: verdict(m.nmbe === null || m.nmbe === undefined
          ? null : Math.abs(m.nmbe) <= IPMVP_NMBE_MAX),
        aide: "Biais moyen normalisé : le modèle sur-estime-t-il ou sous-estime-t-il en "
            + "moyenne ? Sur la période d'ajustement il est nul par construction ; il ne "
            + "devient parlant qu'appliqué ailleurs.",
      },
    ];
  }

  /** Vrai si les trois indicateurs sont calculés ET passent leur critère. */
  ipmvpConforme(m: AnalysisModel): boolean {
    return this.indicateursIpmvp(m).every(i => i.etat === 'ok');
  }

  /** Vrai dès qu'un indicateur manque : le verdict d'ensemble est alors suspendu. */
  ipmvpIncomplet(m: AnalysisModel): boolean {
    return this.indicateursIpmvp(m).some(i => i.etat === 'inconnu');
  }

  /** Classes du bandeau d'un indicateur — vert s'il passe, rouge sinon. */
  indicateurClass(etat: 'ok' | 'ko' | 'inconnu'): string {
    if (etat === 'ok') return 'bg-green-100 text-green-800 border-green-300';
    if (etat === 'ko') return 'bg-red-100 text-red-800 border-red-300';
    return 'bg-gray-100 text-gray-500 border-gray-300';
  }

  /**
   * Verdict d'ensemble. Un indicateur manquant ne vaut pas un échec : il
   * suspend le jugement — dire « hors critères » d'un modèle dont on n'a pas
   * mesuré la dispersion serait une affirmation sans mesure.
   */
  ipmvpVerdict(m: AnalysisModel): { texte: string; etat: 'ok' | 'ko' | 'inconnu' } {
    if (m.is_manual) {
      // Une consigne n'a pas d'indicateurs : elle dit quoi ajuster, elle
      // n'ajuste rien. Le dire vaut mieux qu'un « non vérifiables » qui
      // laisserait croire à un défaut de mesure.
      return { texte: "Consigne manuelle — les indicateurs sont portés par le modèle mesuré de ce compteur",
               etat: 'inconnu' };
    }
    if (this.ipmvpIncomplet(m)) {
      return { texte: 'Critères IPMVP non vérifiables', etat: 'inconnu' };
    }
    return this.ipmvpConforme(m)
      ? { texte: 'Conforme aux critères IPMVP', etat: 'ok' }
      : { texte: 'Hors critères IPMVP', etat: 'ko' };
  }

  /** Le modèle en toutes lettres, formule comprise — l'en-tête de la carte. */
  modelLabel(m: AnalysisModel): string {
    const origine = m.is_manual ? (m.is_global ? 'manuel global' : 'manuel') : 'auto';
    const formule = this.coefficientsLabel(m);
    return `${this.climateLabel(m.climate_type)} (${origine})${formule ? ' — ' + formule : ''}`;
  }

  climateLabel(ct: string): string {
    if (ct === 'dju') return 'DJU';
    if (ct === 'djf') return 'DJF';
    if (ct === 'dju_djf') return 'DJU + DJF';
    if (ct === 'constante') return 'Constante';
    // 'profil_mensuel', et 'none' qui en est l'ancien nom.
    return 'Profil mensuel';
  }

  gainClass(gain: number): string {
    if (gain > 0) return 'text-green-600 font-semibold';
    if (gain < 0) return 'text-red-500 font-semibold';
    return '';
  }
}
