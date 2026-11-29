import { Component, OnDestroy, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { FilterService } from '../../../shared/filter_service';
import { messageErreurIa } from '../../../shared/albert/albert-erreurs';
import { AlbertIndisponibleComponent } from '../../../shared/albert/albert-indisponible.component';
import { RpGroupSelectorComponent } from '../../real-performances/rp_group_selector.component';
import {
  TbMappingProposal, TbParcCombo, TbParcConfig, TbParcInput, TbParcBuildingRow,
  TbParcReportEntry, TbParcResponse, TbParcRule, TbParcRuleInput, TbParcRun, TbWallModel,
  TbWeatherSource, ThermalBalanceService,
} from '../../../services/thermal_balance_service';

/** Libellé de chaque cible mappable — mêmes clés que `parc.MAPPABLE_TARGETS`. */
const TARGET_LABELS: Record<string, string> = {
  glazing_pct: 'Vitrage (%)',
  protected_pct: 'Vitrage protégé (%)',
  glazing_model_id: 'Type de vitrage',
  wall_model_id: 'Modèle de murs',
  roof_model_id: 'Modèle de toiture',
  floor_model_id: 'Modèle de plancher bas',
  'ventilation.mode': 'Ventilation — mode (rate / flow)',
  'ventilation.rate_vol_h': 'Ventilation — taux (vol/h)',
  'ventilation.flow_m3h': 'Ventilation — débit (m³/h)',
  'ventilation.heat_recovery': 'Ventilation — récupération (0 à 0,95)',
  c_vol_j_m3k: 'Capacité volumique (J/(m³·K))',
  internal_gains_w_m2: 'Apports internes (W/m²)',
  reference_area_m2: 'Surface de référence (m²)',
  max_edge_m: 'Maille maximale (m)',
  heating_setpoint_c: 'Consigne de chaud (°C)',
  cooling_setpoint_c: 'Consigne de froid (°C)',
  // Lot 11 : le sol. Sans ces libellés, ces cibles s'affichaient sous leur
  // nom technique — et l'agent de mappage les nomme à l'écran.
  soil_type: 'Type de sol',
  ground_coupling: 'Couplage du plancher bas',
  crawl_height_m: 'Vide sanitaire — hauteur (m)',
  crawl_vent_vol_h: 'Vide sanitaire — ventilation (vol/h)',
  crawl_wall_model_id: 'Vide sanitaire — modèle de mur',
  buried_depth_m: 'Profondeur enterrée (m)',
};

const STATUS_LABELS: Record<string, string> = {
  traite: 'traité',
  a_jour: 'à jour',
  erreur: 'erreur',
  sans_batiment: 'sans bâtiment proposé',
  non_traite: 'non traité (arrêt demandé)',
};

/** Un input d'une règle en cours d'édition (D14 étendue) : les seuils en
 * texte libre (« 500, 2000 »), le défaut d'input substitué à une valeur
 * manquante — tout en texte, le serveur convertit et contrôle. */
interface RuleInputEdit {
  col: string;
  thresholdsText: string;
  default: string;
}

/** Règle en cours d'édition pour une cible — valeurs en texte, converties par
 * le serveur (`validate_params`) bâtiment par bâtiment. `rows` : une ligne
 * par combinaison présente dans le parc ; `key === null` = combinaison
 * irrésoluble (valeur manquante sans défaut d'input, non numérique), qui
 * retombera sur le défaut de la règle. */
interface RuleEdit {
  mode: 'defaut' | 'constante' | 'mappe';
  value: string;
  inputs: RuleInputEdit[];
  rows: { key: string | null; values: (string | null)[]; count: number | null; value: string }[];
  default: string;
}

function emptyRule(): RuleEdit {
  return { mode: 'defaut', value: '', inputs: [], rows: [], default: '' };
}

/** « 500, 2000 » → [500, 2000] : séparateurs libres, virgule décimale admise
 * quand elle n'est pas séparateur (préférer le point), tri croissant, doublons
 * retirés. Le serveur revalide (croissance stricte, bornes). */
function parseThresholds(text: string): number[] {
  const parts = (text || '').split(/[;\s,]+/).filter(p => p !== '');
  const numbers = parts.map(p => Number(p.replace(',', '.'))).filter(n => Number.isFinite(n));
  return [...new Set(numbers)].sort((a, b) => a - b);
}

/**
 * Page « Parc (orchestration) » — lot 9. Une page de GROUPE, sans étude :
 * le mappage des inputs du parc vers les données du modèle (D14), la source
 * météo et les défauts (D13), puis le pipeline sur tous les bâtiments (D15),
 * dont le rapport se lit au fil de l'eau. Les cas particuliers s'affinent
 * ensuite à l'unité, pages Bâtiment et suivantes (lot 8) : en mode
 * « compléter », le passage suivant ne réécrit jamais une étape existante.
 */
@Component({
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, RpGroupSelectorComponent, AlbertIndisponibleComponent],
  templateUrl: './tb_parc.component.html',
})
export class TbParcComponent implements OnInit, OnDestroy {
  groupId: number | null = null;
  canWrite = false;
  loading = false;
  busy = false;
  error = '';
  message = '';

  inputs: TbParcInput[] = [];
  targets: string[] = [];
  buildings: TbParcBuildingRow[] = [];
  rowsWithoutKey = 0;
  models: TbWallModel[] = [];

  /** Édition : une règle par cible, les défauts, la météo. */
  rules: Record<string, RuleEdit> = {};
  selectedTarget: string | null = null;
  combosLoading = false;
  combosTruncated = false;
  defaults: Record<string, unknown> = {};
  weatherSource: TbWeatherSource = 'pvgis-tmy';
  weatherStart = '';
  weatherEnd = '';
  configSavedAt: string | null = null;

  /** Mappage automatique : proposition en attente de relecture (Albert). */
  proposing = false;
  proposal: TbMappingProposal | null = null;
  proposalError = '';
  proposalApplied = false;

  run: TbParcRun | null = null;
  runMode: 'completer' | 'tout_refaire' = 'completer';
  private pollTimer: ReturnType<typeof setInterval> | null = null;

  constructor(private api: ThermalBalanceService, private filterService: FilterService) {
    this.api.getWallModels().subscribe({
      next: res => { this.models = res.models; },
      error: () => { this.error = "Le catalogue des parois n'a pas pu être lu."; },
    });
  }

  ngOnInit(): void {
    const gid = this.filterService.group_id;
    if (gid > 0) {
      this.groupId = gid;
      this.load();
    }
  }

  ngOnDestroy(): void {
    this.stopPolling();
  }

  onGroupChanged(groupId: number): void {
    this.groupId = groupId;
    this.stopPolling();
    this.run = null;
    this.selectedTarget = null;
    this.load();
  }

  // ── Lecture ──────────────────────────────────────────────────────────

  load(): void {
    const groupId = this.groupId;
    if (!groupId) return;
    this.loading = true;
    this.error = '';
    this.api.getParc(groupId).subscribe({
      next: res => {
        this.loading = false;
        if (this.groupId !== groupId) return;
        this.applyResponse(res);
      },
      error: err => {
        this.loading = false;
        this.error = err?.error?.error ?? "L'orchestration du parc n'a pas pu être lue.";
      },
    });
  }

  private applyResponse(res: TbParcResponse): void {
    this.canWrite = res.can_write;
    this.inputs = res.inputs;
    this.targets = res.targets;
    this.buildings = res.buildings;
    this.rowsWithoutKey = res.rows_without_key;
    this.initEditors(res.config);
    this.run = res.run;
    if (this.runActive) this.startPolling();
  }

  private initEditors(config: TbParcConfig | null): void {
    this.rules = {};
    for (const target of this.targets) this.rules[target] = emptyRule();
    this.configSavedAt = config?.updated_at ?? null;
    if (!config) {
      this.defaults = {
        glazing_pct: 20, protected_pct: 0, glazing_model_id: null, wall_model_id: null,
        roof_model_id: null, floor_model_id: null,
        ventilation: { mode: 'rate', rate_vol_h: 0.6, flow_m3h: null, heat_recovery: 0 },
        c_vol_j_m3k: 1200, internal_gains_w_m2: 0, reference_area_m2: null,
        overrides: {}, max_edge_m: null,
        heating_setpoint_c: 19, cooling_setpoint_c: 26,
        radius_m: 100, include_vegetation: true, include_terrain: true,
      };
      this.weatherSource = 'pvgis-tmy';
      this.weatherStart = '';
      this.weatherEnd = '';
      return;
    }
    this.defaults = JSON.parse(JSON.stringify(config.defaults));
    this.weatherSource = config.weather?.source ?? 'pvgis-tmy';
    this.weatherStart = config.weather?.start_date ?? '';
    this.weatherEnd = config.weather?.end_date ?? '';
    for (const [target, rule] of Object.entries(config.mapping ?? {})) {
      this.rules[target] = this.ruleToEdit(target, rule);
    }
  }

  /** Une règle du serveur (ou d'une proposition) en règle éditable. Les deux
   * formes d'input sont lisibles : chaîne (historique) ou objet
   * {col, thresholds, default} (D14 étendue). */
  private ruleToEdit(target: string, rule: TbParcRule): RuleEdit {
    const edit = this.rules[target] ?? emptyRule();
    if (rule.inputs?.length) {
      edit.mode = 'mappe';
      edit.inputs = rule.inputs.map(entry => {
        const spec: TbParcRuleInput = typeof entry === 'string' ? { col: entry } : entry;
        return {
          col: spec.col,
          thresholdsText: (spec.thresholds ?? []).map(t => String(t)).join(', '),
          default: spec.default === null || spec.default === undefined ? '' : String(spec.default),
        };
      });
      edit.default = rule.default === null || rule.default === undefined ? '' : String(rule.default);
      edit.rows = Object.entries(rule.table ?? {}).map(([key, value]) => ({
        key,
        values: this.labelsForKey(key, edit.inputs),
        count: null,
        value: value === null || value === undefined ? '' : String(value),
      }));
    } else {
      edit.mode = 'constante';
      edit.value = rule.value === null || rule.value === undefined ? '' : String(rule.value);
    }
    return edit;
  }

  /** Libellés d'une clef enregistrée : une part d'input à seuils est un
   * indice de classe, rendu comme plage (« 500 – 2000 ») — même convention
   * que le serveur (`parc.bin_label`). */
  private labelsForKey(key: string, inputs: RuleInputEdit[]): (string | null)[] {
    let parts: (string | null)[];
    try {
      parts = JSON.parse(key) as (string | null)[];
    } catch {
      return [key];
    }
    return parts.map((part, i) => {
      if (part === null) return '∅';
      const thresholds = parseThresholds(inputs[i]?.thresholdsText ?? '');
      if (!thresholds.length) return part;
      const index = Number(part);
      if (!Number.isInteger(index)) return part;
      const fmt = (t: number) => String(t);
      if (index <= 0) return `< ${fmt(thresholds[0])}`;
      if (index >= thresholds.length) return `≥ ${fmt(thresholds[thresholds.length - 1])}`;
      return `${fmt(thresholds[index - 1])} – ${fmt(thresholds[index])}`;
    });
  }

  private toSpec(input: RuleInputEdit): TbParcRuleInput {
    const spec: TbParcRuleInput = { col: input.col };
    const thresholds = parseThresholds(input.thresholdsText);
    if (thresholds.length) spec.thresholds = thresholds;
    if (input.default !== '') spec.default = input.default;
    return spec;
  }

  // ── Mappage ──────────────────────────────────────────────────────────

  targetLabel(target: string): string {
    return TARGET_LABELS[target] ?? target;
  }

  statusLabel(status: string): string {
    return STATUS_LABELS[status] ?? status;
  }

  inputName(col: string): string {
    return this.inputs.find(i => i.col === col)?.name ?? col;
  }

  /** Inputs utilisables par une règle : discrets tels quels, numériques par
   * seuils (D14 étendue). Une photo n'est ni l'un ni l'autre. */
  get mappableInputs(): TbParcInput[] {
    return this.inputs.filter(i => i.discrete || i.numeric);
  }

  inputInfo(col: string): TbParcInput | undefined {
    return this.inputs.find(i => i.col === col);
  }

  isNumericCol(col: string): boolean {
    const info = this.inputInfo(col);
    return !!info && info.numeric && !info.discrete;
  }

  hasInput(target: string, col: string): boolean {
    return this.rules[target].inputs.some(i => i.col === col);
  }

  isModelTarget(target: string): boolean {
    return target.endsWith('_model_id');
  }

  modelsFor(target: string): TbWallModel[] {
    return this.models.filter(m => m.is_glazing === (target === 'glazing_model_id'));
  }

  modelName(id: unknown): string {
    const num = typeof id === 'string' ? Number(id) : id;
    return this.models.find(m => m.id === num)?.name ?? '—';
  }

  ruleSummary(target: string): string {
    const rule = this.rules[target];
    if (!rule || rule.mode === 'defaut') return 'défaut du groupe';
    if (rule.mode === 'constante') {
      return `constante : ${this.isModelTarget(target) ? this.modelName(rule.value) : rule.value || '—'}`;
    }
    const names = rule.inputs.map(i => {
      const thresholds = parseThresholds(i.thresholdsText);
      return this.inputName(i.col) + (thresholds.length ? ` (${thresholds.length} seuil(s))` : '');
    });
    return `mappé sur ${names.join(' × ')} (${rule.rows.length} combinaison(s))`;
  }

  selectTarget(target: string): void {
    this.selectedTarget = this.selectedTarget === target ? null : target;
  }

  toggleInput(target: string, col: string): void {
    const rule = this.rules[target];
    const index = rule.inputs.findIndex(i => i.col === col);
    if (index >= 0) rule.inputs.splice(index, 1);
    else if (rule.inputs.length < 3) rule.inputs.push({ col, thresholdsText: '', default: '' });
    rule.rows = [];
    if (rule.inputs.length) this.loadCombos(target);
  }

  /** Combinaisons réellement présentes dans le parc pour les inputs de la
   * cible — jamais le produit cartésien (D14) : discrets tels quels,
   * numériques classés par les seuils saisis, défauts d'input substitués aux
   * valeurs manquantes. Les valeurs déjà mappées sont conservées quand la
   * combinaison existe encore ; à rappeler après un changement de seuils. */
  loadCombos(target: string): void {
    const groupId = this.groupId;
    const rule = this.rules[target];
    if (!groupId || !rule.inputs.length) return;
    // Un numérique sans seuils n'est pas encore interrogeable : on attend la
    // saisie plutôt que d'essuyer le refus du serveur.
    if (rule.inputs.some(i => this.isNumericCol(i.col) && !parseThresholds(i.thresholdsText).length)) {
      rule.rows = [];
      return;
    }
    this.combosLoading = true;
    this.api.getParc(groupId, rule.inputs.map(i => this.toSpec(i))).subscribe({
      next: res => {
        this.combosLoading = false;
        if (this.groupId !== groupId) return;
        this.combosTruncated = res.combos_truncated;
        const previous = new Map(rule.rows.filter(r => r.key !== null).map(r => [r.key, r.value]));
        rule.rows = res.combos.map((combo: TbParcCombo) => ({
          key: combo.key,
          values: combo.values,
          count: combo.count,
          value: combo.key !== null ? previous.get(combo.key) ?? '' : '',
        }));
      },
      error: err => {
        this.combosLoading = false;
        this.error = err?.error?.error ?? 'Les combinaisons n’ont pas pu être lues.';
      },
    });
  }

  // ── Mappage automatique (Albert) ─────────────────────────────────────

  /** Demande une proposition de mappage. **Rien n'est enregistré**, et rien
   * n'entre dans l'éditeur sans un clic de plus : la proposition s'affiche
   * avec le pourquoi de chaque règle et la couverture obtenue, puis
   * « Appliquer à l'éditeur ». C'est la même séparation que l'agent de
   * templates — l'utilisateur doit pouvoir lire avant d'accepter. */
  proposeMapping(): void {
    const groupId = this.groupId;
    if (!groupId || this.proposing || this.busy) return;
    this.proposing = true;
    this.proposalApplied = false;
    this.proposal = null;
    this.proposalError = '';
    this.message = '';
    this.api.proposeParcMapping(groupId, this.defaults).subscribe({
      next: res => {
        this.proposing = false;
        if (this.groupId !== groupId) return;
        this.proposal = res.proposition;
        if (!res.proposition.appel_effectue) {
          this.proposalError = res.proposition.erreur
            ?? "Aucune proposition n'a pu être demandée.";
        }
      },
      error: err => {
        this.proposing = false;
        this.proposalError = messageErreurIa(err, "La proposition de mappage n'a pas pu être obtenue.");
      },
    });
  }

  get proposedTargets(): string[] {
    return Object.keys(this.proposal?.propose ?? {});
  }

  coverage(target: string) {
    return this.proposal?.couverture?.[target] ?? null;
  }

  /** Pose la proposition dans l'éditeur, et redemande les combinaisons de
   * chaque cible : l'utilisateur voit alors les effectifs réels à côté des
   * valeurs proposées (les valeurs déjà posées sont conservées par
   * `loadCombos`). Rien n'est envoyé au serveur. */
  applyProposal(): void {
    const mapping = this.proposal?.propose;
    if (!mapping) return;
    const targets = Object.keys(mapping);
    for (const target of targets) {
      this.rules[target] = this.ruleToEdit(target, mapping[target]);
      if (this.rules[target].mode === 'mappe') this.loadCombos(target);
    }
    this.selectedTarget = targets[0] ?? this.selectedTarget;
    this.proposalApplied = true;
    this.message = 'Proposition posée dans l’éditeur. Rien n’est enregistré : '
      + 'vérifiez les valeurs, puis « Enregistrer la configuration ».';
  }

  dismissProposal(): void {
    this.proposal = null;
    this.proposalError = '';
    this.proposalApplied = false;
  }

  // ── Enregistrement ───────────────────────────────────────────────────

  saveConfig(): void {
    const groupId = this.groupId;
    if (!groupId || this.busy) return;
    const mapping: Record<string, TbParcRule> = {};
    for (const [target, rule] of Object.entries(this.rules)) {
      if (rule.mode === 'constante' && rule.value !== '') {
        mapping[target] = { value: rule.value };
      } else if (rule.mode === 'mappe' && rule.inputs.length) {
        const table: Record<string, string> = {};
        for (const row of rule.rows) {
          if (row.key !== null && row.value !== '') table[row.key] = row.value;
        }
        mapping[target] = {
          inputs: rule.inputs.map(i => this.toSpec(i)),
          table,
          default: rule.default === '' ? null : rule.default,
        };
      }
    }
    this.busy = true;
    this.error = '';
    this.message = '';
    this.api.setParcConfig(groupId, {
      mapping,
      weather: {
        source: this.weatherSource,
        start_date: this.weatherStart || null,
        end_date: this.weatherEnd || null,
      },
      defaults: this.defaults,
    }).subscribe({
      next: res => {
        this.busy = false;
        if (this.groupId !== groupId) return;
        this.initEditors(res.config);
        this.message = 'Configuration enregistrée.';
      },
      error: err => {
        this.busy = false;
        this.error = err?.error?.error ?? "La configuration n'a pas pu être enregistrée.";
      },
    });
  }

  // ── Pipeline ─────────────────────────────────────────────────────────

  get runActive(): boolean {
    return this.run?.status === 'PENDING' || this.run?.status === 'RUNNING';
  }

  get reportEntries(): TbParcReportEntry[] {
    return this.run?.report?.buildings ?? [];
  }

  launch(): void {
    const groupId = this.groupId;
    if (!groupId || this.busy) return;
    this.busy = true;
    this.error = '';
    this.message = '';
    this.api.runParc(groupId, this.runMode).subscribe({
      next: res => {
        this.busy = false;
        if (this.groupId !== groupId) return;
        this.run = res.run;
        this.startPolling();
      },
      error: err => {
        this.busy = false;
        this.error = err?.error?.error ?? "Le pipeline n'a pas pu être lancé.";
        if (err?.error?.run) {
          this.run = err.error.run;
          this.startPolling();
        }
      },
    });
  }

  stop(): void {
    const groupId = this.groupId;
    if (!groupId) return;
    this.api.stopParc(groupId).subscribe({
      next: res => { this.run = res.run; },
      error: err => { this.error = err?.error?.error ?? "L'arrêt n'a pas pu être demandé."; },
    });
  }

  private startPolling(): void {
    this.stopPolling();
    this.pollTimer = setInterval(() => this.poll(), 3000);
  }

  private stopPolling(): void {
    if (this.pollTimer !== null) {
      clearInterval(this.pollTimer);
      this.pollTimer = null;
    }
  }

  private poll(): void {
    const groupId = this.groupId;
    if (!groupId) return;
    this.api.getParcRun(groupId).subscribe({
      next: res => {
        if (this.groupId !== groupId) return;
        this.run = res.run;
        if (!this.runActive) {
          this.stopPolling();
          // Le passage a fini : les indicateurs du tableau du parc ont changé.
          this.load();
        }
      },
      error: () => this.stopPolling(),
    });
  }
}
