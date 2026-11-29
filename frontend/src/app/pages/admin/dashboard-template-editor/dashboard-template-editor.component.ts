import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { GroupService } from '../../../services/group_service';
import { KindService } from '../../../services/kind_service';
import { FilterService } from '../../../shared/filter_service';
import { DashboardPanelComponent } from '../../../shared/dashboard/dashboard-panel.component';

import {
  DashboardTemplate, DashboardElement,
  RadarGlobalElement, BoxChartElement, PieChartElement,
  StatSummaryElement, DistChartElement, HtmlDashboardElement,
  DashboardData, StatisticalData, ParameterStats, ParameterDistribution, BinData,
  StatField, DatasetConfig, BackgroundZone, LegendConfig, estElementDeModule
} from '../../../shared/dashboard/dashboard-template.model';
import { DEFAULT_DASHBOARD_TEMPLATE } from '../../../shared/dashboard/default-dashboard-template.const';
import { AxisLabelTransform, applyLabelTransforms } from '../../../shared/utils/label-transforms';

/**
 * Éditeur du template de tableau de bord statistique
 * (`usergroup.globaltemplate`).
 *
 * Deuxième des quatre blocs de `app-group-settings`, qui porte le sélecteur de
 * groupe et lui relaie la sélection : cet éditeur n'en a donc plus.
 */
@Component({
  standalone: true,
  selector: 'app-dashboard-editor',
  imports: [
    CommonModule, FormsModule, DashboardPanelComponent,
  ],
  templateUrl: './dashboard-template-editor.component.html',
  styleUrls:   ['./dashboard-template-editor.component.scss']
})
export class DashboardTemplateEditorComponent implements OnInit {

  constructor(
    private groupService: GroupService,
    private kindService:  KindService,
    public  filterService: FilterService
  ) {}

  readonly JSON = JSON;

  // ── Template live ────────────────────────────────────────────────────────
  template: DashboardTemplate = this.clone(DEFAULT_DASHBOARD_TEMPLATE);

  // ── Aperçu ────────────────────────────────────────────────────────────────
  previewTemplate: DashboardTemplate = this.clone(DEFAULT_DASHBOARD_TEMPLATE);
  previewVisible = true;
  previewData: DashboardData = this.buildSampleData();
  private previewSyncTimer: any = null;

  // ── Sélection d'élément ───────────────────────────────────────────────────
  selectedId:      string | null = null;
  selectedElement: DashboardElement | null = null;
  activeTab:       'props' | 'json' = 'props';
  elementJsonRaw   = '';
  elementJsonError = '';

  // ── JSON global ───────────────────────────────────────────────────────────
  showGlobalJson  = false;
  globalJsonRaw   = '';
  globalJsonError = '';

  // ── Colonnes disponibles (pour le picker de paramètres) ───────────────────
  availableColumns: { name: string; type: string; source: 'input' | 'indicator' }[] = [];
  isLoadingCols    = false;
  colSearch        = '';

  // ── Sauvegarde ────────────────────────────────────────────────────────────
  isSaving     = false;
  saveSuccess  = false;
  saveError    = '';
  isLoading    = false;
  /** Ce que le gardien absorbe sans refuser : à montrer, pas à jeter. */
  saveWarnings: string[] = [];
  /** Chemins des fautifs quand le gardien refuse en 400. */
  saveDetails: string[] = [];

  /** Groupe dont `template` est le reflet. Avant son chargement, c'est le défaut qui s'affiche. */
  private groupeCharge: number | null = null;
  /** Proposition de l'assistant arrivée avant la fin du chargement. */
  private propositionEnAttente: DashboardTemplate | null = null;

  // Types d'éléments créables
  readonly ELEMENT_TYPES = [
    { type: 'radar_global', label: '📊 Radar global',       icon: '📊' },
    { type: 'box_chart',    label: '📦 Box charts',         icon: '📦' },
    { type: 'pie_chart',    label: '🥧 Camemberts',         icon: '🥧' },
    { type: 'dist_chart',   label: '📈 Distribution',       icon: '📈' },
    { type: 'stat_summary', label: '📋 Tableau stats',      icon: '📋' },
    { type: 'html',         label: '📝 HTML libre',         icon: '📝' }
  ] as const;

  /**
   * Les quatre éléments qui lisent un **module métier** au lieu du parc.
   *
   * Présentés à part parce que poser l'un d'eux **ouvre un accès en lecture** :
   * le template du groupe *est* l'autorisation (`display/capacites.py`), et
   * l'ouverture vaut pour tous les membres et tout le parc.
   *
   * **Ce qui n'est pas dans cette liste, et pourquoi.** La distribution des
   * besoins, des degrés-heures et des températures maximales du bilan
   * thermique n'a pas d'élément dédié : ces grandeurs sont des **colonnes
   * réservées du parc**, projetées par la transversalité. Elles se montrent
   * donc avec « Tableau stats », « Box charts » ou « Distribution », comme
   * n'importe quelle colonne — les endpoints de statistiques les acceptent. Un
   * cinquième élément les aurait recalculées autrement, et deux chiffres
   * auraient circulé pour une même grandeur.
   */
  readonly MODULE_ELEMENT_TYPES = [
    { type: 'pr_dqc_recap',  label: '🔎 PR — Récapitulatif du contrôle qualité',
      module: 'Performances réelles' },
    { type: 'pr_gains_dist', label: '💹 PR — Distribution des gains',
      module: 'Performances réelles' },
    { type: 'pr_dh_dist',    label: '🌡️ PR — Distribution des degrés-heures',
      module: 'Performances réelles' },
    { type: 'bt_meteo_dist', label: '☀️ BT — Distribution des indicateurs météo',
      module: 'Bilan thermique' },
  ] as const;

  /** Miroir de `display/schemas.CHECKS_QUALITE`. */
  readonly VERIFICATIONS_QUALITE = [
    'electricity_monthly_coverage', 'heating_or_dju_check', 'consumption_per_m2',
    'monthly_nonneg', 'data_duration_days', 'max_gap_hours',
    'data_duration_days_cold', 'max_gap_hours_cold',
    'data_duration_days_hot', 'max_gap_hours_hot',
  ] as const;

  /** Miroir de `display/schemas.GRANDEURS_GAINS_PR`. */
  readonly GRANDEURS_GAINS = [
    { cle: 'gain_kwh',             label: 'Gain (kWh)' },
    { cle: 'gain_pct',             label: 'Gain (%)' },
    { cle: 'conso_mesuree_kwh',    label: 'Consommation mesurée (kWh)' },
    { cle: 'conso_theorique_kwh',  label: 'Consommation théorique (kWh)' },
  ] as const;

  /** Miroir de `display/schemas.STATS_DH_PR`, avec la règle de chacune. */
  readonly STATS_DH = [
    { cle: 'min', label: 'Sonde la moins sollicitée' },
    { cle: 'moy', label: 'Moyenne des sondes' },
    { cle: 'max', label: 'Sonde la plus sollicitée' },
  ] as const;

  /** Miroir de `display/schemas.GRANDEURS_METEO_BT`. */
  readonly GRANDEURS_METEO = [
    { cle: 't_mean_c',   label: 'Température moyenne (°C)' },
    { cle: 't_min_c',    label: 'Température minimale (°C)' },
    { cle: 't_max_c',    label: 'Température maximale (°C)' },
    { cle: 'ghi_kwh_m2', label: 'Ensoleillement global (kWh/m²)' },
    { cle: 'days',       label: 'Jours couverts' },
  ] as const;

  readonly ALL_STAT_FIELDS: StatField[] =
    ['mean','median','q1','q3','min','max','valid_count','null_count','categories'];

  // ── Cycle de vie ─────────────────────────────────────────────────────────
  ngOnInit() {}

  onGroupChanged(groupId: number) {
    this.propositionEnAttente = null;
    if (groupId !== -1) this.loadTemplate(groupId);
    else { this.template = this.clone(DEFAULT_DASHBOARD_TEMPLATE); this.syncPreview(); }
  }

  onKindChanged(kindId: number) {
    if (kindId !== -1 && this.filterService.group_id !== -1)
      this.loadColumns(kindId, this.filterService.group_id);
    else this.availableColumns = [];
  }

  onSelectionReady(sel: { groupId: number; kindId: number }) {
    if (sel.groupId !== -1) this.loadTemplate(sel.groupId);
    if (sel.kindId  !== -1) this.loadColumns(sel.kindId, sel.groupId);
  }

  // ── Chargement / sauvegarde ───────────────────────────────────────────────

  private loadTemplate(groupId: number) {
    this.isLoading = true;
    this.selectedElement = null;
    this.groupService.getGlobalTemplate(groupId).subscribe({
      next: (res) => {
        this.isLoading = false;
        try { this.template = res.globaltemplate ? JSON.parse(res.globaltemplate) : this.clone(DEFAULT_DASHBOARD_TEMPLATE); }
        catch { this.template = this.clone(DEFAULT_DASHBOARD_TEMPLATE); }
        this.syncPreview();
        this.finChargement(groupId);
      },
      error: () => {
        this.isLoading = false;
        this.template = this.clone(DEFAULT_DASHBOARD_TEMPLATE);
        this.syncPreview();
        this.finChargement(groupId);
      }
    });
  }

  private finChargement(groupId: number) {
    this.groupeCharge = groupId;
    const enAttente = this.propositionEnAttente;
    this.propositionEnAttente = null;
    if (enAttente) this.appliquerProposition(enAttente);
  }

  /** Vrai quand ce qui est affiché est bien le template du groupe courant. */
  private get pret(): boolean {
    return !this.isLoading && this.groupeCharge === this.filterService.group_id;
  }

  /**
   * Le template tel qu'il est à l'écran, modifications non enregistrées comprises :
   * c'est lui que l'assistant lit et modifie.
   *
   * `null` tant que le groupe n'est pas chargé : l'écran montre alors le défaut ou le
   * groupe précédent, et l'assistant partirait d'un autre template que celui du groupe.
   * Le serveur se rabat dans ce cas sur le template enregistré.
   */
  templateAffiche(): DashboardTemplate | null {
    return this.pret ? this.clone(this.template) : null;
  }

  saveTemplate() {
    if (this.filterService.group_id === -1) return;
    this.isSaving = true; this.saveSuccess = false; this.saveError = '';
    this.saveWarnings = []; this.saveDetails = [];
    this.groupService.setGlobalTemplate(this.filterService.group_id, this.template).subscribe({
      next: (reponse: any) => {
        this.isSaving = false;
        this.saveSuccess = true;
        // Le gardien rend ses avertissements avec le 200 : ce qu'il absorbe
        // — paramètre inconnu du groupe, débordement de grille, catégorie de
        // couleur orpheline — n'empêche pas d'enregistrer, mais doit se voir.
        this.saveWarnings = reponse?.avertissements ?? [];
        setTimeout(() => { this.saveSuccess = false; }, 3000);
      },
      error: (e: any) => {
        this.isSaving = false;
        this.saveError = e?.error?.error ?? 'Erreur lors de la sauvegarde';
        // `details` nomme le chemin JSON de chaque fautif. Sans lui, un refus
        // du gardien n'afficherait que « TEMPLATE_INVALIDE », qui ne dit pas
        // quoi corriger.
        this.saveDetails = e?.error?.details ?? [];
      }
    });
  }

  /**
   * Proposition de l'agent posée dans l'éditeur — pas enregistrée.
   *
   * L'utilisateur voit le diff dans le panneau et l'aperçu à côté, puis
   * décide. C'est le seul contrôle qui compte, et il reste humain.
   *
   * Pendant un chargement, elle attend : la réponse l'écraserait sinon, alors que
   * le panneau l'a annoncée posée.
   */
  appliquerProposition(propose: DashboardTemplate) {
    if (!this.pret) { this.propositionEnAttente = propose; return; }
    this.template = this.clone(propose);
    this.selectedElement = null;
    this.selectedId = null;
    this.saveWarnings = [];
    this.saveDetails = [];
    this.syncPreview();
  }

  resetToDefault() {
    if (!confirm('Réinitialiser le template au modèle par défaut ?')) return;
    this.template = this.clone(DEFAULT_DASHBOARD_TEMPLATE);
    this.selectedElement = null;
    this.syncPreview();
  }

  private loadColumns(kindId: number, groupId: number) {
    this.isLoadingCols = true; this.availableColumns = [];
    this.kindService.getColumns(kindId, groupId).subscribe({
      next: (r: any) => {
        this.availableColumns = [
          ...(r.inputs ?? []).map((c: any) => ({ name: c.name, type: c.type, source: 'input' as const })),
          ...(r.calculated_values ?? []).map((c: any) => ({ name: c.name, type: c.type, source: 'indicator' as const }))
        ];
        this.isLoadingCols = false;
      },
      error: () => { this.isLoadingCols = false; }
    });
  }

  get filteredColumns() {
    const q = this.colSearch.toLowerCase();
    return q ? this.availableColumns.filter(c => c.name.toLowerCase().includes(q)) : this.availableColumns;
  }

  // ── kind_parameters — sélection des paramètres visibles par kind ──────────

  private get kindKey(): string { return String(this.filterService.kind_id); }

  get numericIndicators(): string[] {
    return this.availableColumns
      .filter(c => c.source === 'indicator' && this.isNumericColType(c.type))
      .map(c => c.name);
  }

  private isNumericColType(t: string): boolean {
    return ['number', 'float', 'double', 'integer', 'int', 'decimal', 'numeric'].includes(t.toLowerCase());
  }

  isKindFilterEnabled(): boolean {
    return !!this.template.kind_parameters?.[this.kindKey]?.length
        || (this.template.kind_parameters !== undefined
            && this.kindKey in this.template.kind_parameters);
  }

  getKindParams(): string[] {
    return this.template.kind_parameters?.[this.kindKey] ?? [];
  }

  isKindParamSelected(name: string): boolean {
    const kp = this.template.kind_parameters?.[this.kindKey];
    return !kp || kp.includes(name);
  }

  toggleKindFilter(enable: boolean) {
    if (!this.template.kind_parameters) this.template.kind_parameters = {};
    if (enable) {
      this.template.kind_parameters[this.kindKey] = [...this.numericIndicators];
    } else {
      delete this.template.kind_parameters[this.kindKey];
    }
  }

  toggleKindParam(name: string) {
    if (!this.template.kind_parameters) this.template.kind_parameters = {};
    if (!(this.kindKey in this.template.kind_parameters)) {
      this.template.kind_parameters[this.kindKey] = [...this.numericIndicators];
    }
    const list = this.template.kind_parameters[this.kindKey];
    const idx  = list.indexOf(name);
    if (idx === -1) list.push(name); else list.splice(idx, 1);
    this.schedulePreviewSync();
  }

  selectAllKindParams() {
    if (!this.template.kind_parameters) this.template.kind_parameters = {};
    this.template.kind_parameters[this.kindKey] = [...this.numericIndicators];
    this.schedulePreviewSync();
  }

  clearAllKindParams() {
    if (!this.template.kind_parameters) this.template.kind_parameters = {};
    this.template.kind_parameters[this.kindKey] = [];
    this.schedulePreviewSync();
  }

  // ── Preview sync ──────────────────────────────────────────────────────────

  syncPreview() {
    if (this.previewSyncTimer) { clearTimeout(this.previewSyncTimer); this.previewSyncTimer = null; }
    this.previewTemplate = this.clone(this.template);
    this.previewVisible  = false;
    setTimeout(() => { this.previewVisible = true; }, 0);
  }

  schedulePreviewSync() {
    if (this.previewSyncTimer) clearTimeout(this.previewSyncTimer);
    this.previewSyncTimer = setTimeout(() => {
      this.previewTemplate = this.clone(this.template);
      this.previewVisible  = false;
      setTimeout(() => { this.previewVisible = true; }, 0);
    }, 350);
  }

  // ── Gestion des éléments ─────────────────────────────────────────────────

  get sortedElements(): DashboardElement[] {
    return [...this.template.elements].sort((a, b) =>
      a.position.order !== b.position.order
        ? a.position.order - b.position.order
        : a.position.col - b.position.col
    );
  }

  selectElement(el: DashboardElement) {
    this.selectedId      = el.id;
    this.selectedElement = el;
    this.activeTab       = 'props';
    this.elementJsonRaw  = JSON.stringify(el, null, 2);
    this.elementJsonError = '';
  }

  addElement(type: DashboardElement['type']) {
    const maxOrder = this.template.elements.reduce((m, e) => Math.max(m, e.position.order), 0);
    const id  = `${type}_${Date.now()}`;
    const pos = { col: 1, col_span: 12, order: maxOrder + 1 };
    let el: DashboardElement;

    const defaultDatasets = {
      no_filter:        { show: true,  color: 'rgba(52,152,219,0.7)', fill_color: 'rgba(52,152,219,0.2)' },
      principal_filter: { show: false, color: 'rgba(39,174,96,0.7)',  fill_color: 'rgba(39,174,96,0.2)'  },
      secondary_filter: { show: false, color: 'rgba(231,76,60,0.7)',  fill_color: 'rgba(231,76,60,0.2)'  }
    };

    switch (type) {
      case 'radar_global':
        el = { id, type, position: pos, parameters: 'auto', auto_pattern: '.*', height_px: 600,
               radial_range: [1, 4], background_zones: DEFAULT_DASHBOARD_TEMPLATE.elements[0] && (DEFAULT_DASHBOARD_TEMPLATE.elements[0] as any).background_zones,
               datasets: { no_filter: { show: true, color: '#3498db', fill_color: 'rgba(52,152,219,0.2)' },
                           principal_filter: { show: false, color: '#27ae60', fill_color: 'rgba(39,174,96,0.2)' },
                           secondary_filter: { show: false, color: '#e74c3c', fill_color: 'rgba(231,76,60,0.2)' } } };
        break;
      case 'box_chart':
        el = { id, type, position: pos, parameters: 'auto', auto_pattern: '.*', height_px: 500, datasets: defaultDatasets };
        break;
      case 'pie_chart':
        el = { id, type, position: pos, parameters: 'auto', auto_pattern: '.*', height_px: 480,
               category_colors: { 'Incomplets':'#95a5a6','Très bons':'#2ecc71','Bons':'#f1c40f','Mauvais':'#f39c12','Très mauvais':'#e74c3c' },
               datasets: { no_filter: true, principal_filter: false, secondary_filter: false } };
        break;
      case 'stat_summary':
        el = { id, type, position: pos, parameters: 'auto', auto_pattern: '.*',
               show_fields: ['valid_count','null_count','mean','median','q1','q3'],
               datasets: { no_filter: true, principal_filter: false, secondary_filter: false } };
        break;
      case 'dist_chart':
        el = { id, type, position: pos, parameters: 'auto', auto_pattern: '.*', height_px: 500,
               bins: 20,
               show_excluded: true,
               colors: {
                 no_filter:        'rgba(174,214,241,0.85)',
                 principal_filter: 'rgba(52,152,219,0.85)',
                 secondary_filter: 'rgba(31,97,141,0.9)'
               }};
        break;
      case 'html':
        el = { id, type, position: pos, content: '<p>Contenu HTML libre</p>' };
        break;
      default:
        el = this.nouvelElementDeModule(type, id, pos);
        break;
    }

    this.template.elements.push(el!);
    this.selectElement(el!);
    this.syncPreview();
  }

  /**
   * Ajoute un élément de module, après confirmation explicite.
   *
   * Même raison que dans l'éditeur de carte d'identité : c'est le seul moment
   * où l'administrateur peut apprendre que ce geste ouvre la lecture du module
   * à tout le groupe, sur tout le parc.
   */
  addModuleElement(type: DashboardElement['type'], module: string) {
    const ok = confirm(
      `Ajouter cet élément ouvre la lecture du module « ${module} » à TOUS les membres `
      + `du groupe, sur TOUS les bâtiments du parc — même à ceux qui n'ont pas accès au `
      + `module lui-même.\n\n`
      + `Seuls les blocs que ce paramétrage affiche sont ouverts : les pages, les calculs `
      + `et les réglages du module restent fermés. Retirer l'élément referme l'accès.\n\n`
      + `Continuer ?`
    );
    if (!ok) { return; }
    this.addElement(type);
  }

  /**
   * Un élément de module neuf, avec ses réglages requis renseignés.
   *
   * `population: 'filtre_final'` est la **seule** valeur légale des trois
   * éléments de performance réelle, et elle est écrite malgré cela : un lecteur
   * du JSON ne devrait pas avoir à connaître la règle pour savoir sur quelle
   * population porte l'élément.
   *
   * `exclure_dqc_invalide: true` par défaut, parce que l'inverse compte comme
   * fiables des bâtiments dont les capteurs n'ont pas été vérifiés sur les
   * périodes de leur propre analyse.
   */
  private nouvelElementDeModule(
    type: DashboardElement['type'], id: string, position: any
  ): DashboardElement {
    const base = { id, position };
    switch (type) {
      case 'pr_dqc_recap':
        return { ...base, type, population: 'filtre_final', montrer_fiabilite: true,
                 title: 'Contrôle qualité du parc' } as DashboardElement;
      case 'pr_gains_dist':
        return { ...base, type, population: 'filtre_final', grandeurs: ['gain_kwh'],
                 affichage: 'tableau', exclure_dqc_invalide: true, bins: 20,
                 title: 'Distribution des gains' } as DashboardElement;
      case 'pr_dh_dist':
        return { ...base, type, population: 'filtre_final', mode: 'les_deux',
                 statistiques: ['max'], affichage: 'tableau',
                 exclure_dqc_invalide: true, bins: 20,
                 title: 'Distribution des degrés-heures' } as DashboardElement;
      case 'bt_meteo_dist':
        return { ...base, type, population: 'filtre_final', grandeurs: ['t_mean_c'],
                 affichage: 'tableau', bins: 20,
                 title: 'Distribution des indicateurs météo' } as DashboardElement;
      default:
        throw new Error(`Type d'élément inconnu : ${type}`);
    }
  }

  estElementDeModule(el: DashboardElement): boolean {
    return estElementDeModule(el);
  }

  libelleDeModule(type: string): string {
    return this.MODULE_ELEMENT_TYPES.find(t => t.type === type)?.label ?? type;
  }

  /**
   * L'élément de module en cours d'édition, en écriture libre.
   *
   * `any` est assumé ici et pas dans le renderer : l'élément est *écrit*, un
   * `[(ngModel)]` sur une union ne compilerait pas, et le gardien du serveur
   * refuse à l'enregistrement toute clé que le schéma ne prévoit pas — une
   * faute de frappe est donc nommée, pas avalée.
   */
  asModuleEl(el: DashboardElement): any { return el as any; }

  coche(el: any, champ: string, valeur: string): boolean {
    const liste = el?.[champ];
    return Array.isArray(liste) ? liste.includes(valeur) : false;
  }

  /**
   * Coche ou décoche une valeur d'une liste de réglage.
   *
   * Contrairement à l'éditeur de carte d'identité, la liste **ne peut pas être
   * vidée** : `grandeurs` et `statistiques` sont des réglages *requis*, et un
   * élément sans aucune grandeur n'aurait rien à montrer. La dernière case
   * cochée ne se décoche donc pas.
   */
  basculer(el: any, champ: string, valeur: string, actif: boolean) {
    const liste: string[] = Array.isArray(el[champ]) ? [...el[champ]] : [];
    const index = liste.indexOf(valeur);
    if (actif && index === -1) { liste.push(valeur); }
    if (!actif && index !== -1 && liste.length > 1) { liste.splice(index, 1); }
    el[champ] = liste;
    this.syncPreview();
  }

  removeElement(id: string) {
    if (!confirm('Supprimer cet élément ?')) return;
    this.template.elements = this.template.elements.filter(e => e.id !== id);
    if (this.selectedId === id) { this.selectedElement = null; this.selectedId = null; }
    this.syncPreview();
  }

  moveUp(el: DashboardElement) {
    const orders = [...new Set(this.sortedElements.map(e => e.position.order))].sort((a, b) => a - b);
    const idx = orders.indexOf(el.position.order);
    if (idx > 0) {
      const prev = orders[idx - 1];
      this.template.elements.filter(e => e.position.order === el.position.order).forEach(e => e.position.order = prev - 0.5);
      this.template.elements.filter(e => e.position.order === prev).forEach(e => e.position.order = prev);
      this.template.elements.filter(e => e.position.order === prev - 0.5).forEach(e => e.position.order = prev - 0.5);
      this.normalizeOrders();
      this.syncPreview();
    }
  }

  moveDown(el: DashboardElement) {
    const orders = [...new Set(this.sortedElements.map(e => e.position.order))].sort((a, b) => a - b);
    const idx = orders.indexOf(el.position.order);
    if (idx < orders.length - 1) {
      const next = orders[idx + 1];
      this.template.elements.filter(e => e.position.order === next).forEach(e => e.position.order = el.position.order);
      this.template.elements.filter(e => e.position.order === el.position.order).forEach(e => e.position.order = next);
      this.normalizeOrders();
      this.syncPreview();
    }
  }

  private normalizeOrders() {
    const orders = [...new Set(this.sortedElements.map(e => e.position.order))].sort((a, b) => a - b);
    orders.forEach((o, i) => {
      this.template.elements.filter(e => e.position.order === o).forEach(e => e.position.order = i + 1);
    });
  }

  // ── Casts ─────────────────────────────────────────────────────────────────
  asRadar(el: DashboardElement): RadarGlobalElement  { return el as RadarGlobalElement; }
  asBox(el: DashboardElement):   BoxChartElement     { return el as BoxChartElement; }
  asPie(el: DashboardElement):   PieChartElement     { return el as PieChartElement; }
  asStat(el: DashboardElement):  StatSummaryElement  { return el as StatSummaryElement; }
  asDist(el: DashboardElement):  DistChartElement    { return el as DistChartElement; }
  asHtml(el: DashboardElement):  HtmlDashboardElement{ return el as HtmlDashboardElement; }

  // ── Helpers paramètres ────────────────────────────────────────────────────

  getParamsStr(el: { parameters: 'auto' | string[] }): string {
    return el.parameters === 'auto' ? 'auto' : el.parameters.join(', ');
  }

  setParamsStr(el: { parameters: 'auto' | string[] }, val: string) {
    const t = val.trim();
    el.parameters = t === 'auto' ? 'auto' : t.split(',').map(s => s.trim()).filter(Boolean);
  }

  addParamFromCol(el: { parameters: 'auto' | string[] }, colName: string) {
    if (el.parameters === 'auto') return;
    if (!(el.parameters as string[]).includes(colName)) {
      (el.parameters as string[]).push(colName);
      this.syncPreview();
    }
  }

  removeParam(el: { parameters: 'auto' | string[] }, idx: number) {
    if (el.parameters !== 'auto') {
      (el.parameters as string[]).splice(idx, 1);
      this.syncPreview();
    }
  }

  isParamSelected(el: { parameters: 'auto' | string[] }, name: string): boolean {
    return el.parameters !== 'auto' && (el.parameters as string[]).includes(name);
  }

  setParamsAuto(el: { parameters: 'auto' | string[] }, auto: boolean) {
    el.parameters = auto ? 'auto' : [];
    this.syncPreview();
  }

  isParamsAuto(el: { parameters: 'auto' | string[] }): boolean {
    return el.parameters === 'auto';
  }

  paramsList(el: { parameters: 'auto' | string[] }): string[] {
    return el.parameters === 'auto' ? [] : el.parameters;
  }

  // ── Zones de fond radar ───────────────────────────────────────────────────

  getRadarZones(el: RadarGlobalElement): BackgroundZone[] {
    if (!el.background_zones) el.background_zones = [];
    return el.background_zones;
  }

  addRadarZone(el: RadarGlobalElement): void {
    const zones = this.getRadarZones(el);
    const lastMax = zones.length ? zones[zones.length - 1].rMax : el.radial_range[1];
    zones.push({ rMin: el.radial_range[0], rMax: lastMax, color: 'rgba(46,204,113,0.3)' });
    this.schedulePreviewSync();
  }

  removeRadarZone(el: RadarGlobalElement, idx: number): void {
    this.getRadarZones(el).splice(idx, 1);
    this.schedulePreviewSync();
  }

  // ── Légende générique ─────────────────────────────────────────────────────

  getLegend(el: { legend?: LegendConfig }): LegendConfig {
    if (!el.legend) el.legend = {};
    return el.legend;
  }

  // ── Dataset labels (box + dist) ───────────────────────────────────────────

  ensureBoxDatasetLabels(el: BoxChartElement): Record<string, string> {
    if (!el.dataset_labels) el.dataset_labels = {};
    return el.dataset_labels as Record<string, string>;
  }

  ensureDistDatasetLabels(el: DistChartElement): Record<string, string> {
    if (!el.dataset_labels) el.dataset_labels = {};
    return el.dataset_labels as Record<string, string>;
  }

  // ── Couleurs / seuils catégories distribution ─────────────────────────────

  readonly DIST_CATEGORIES = ['Incomplets', 'Très bons', 'Bons', 'Mauvais', 'Très mauvais'] as const;

  ensureDistCategoryColors(el: DistChartElement): Record<string, string> {
    if (!el.category_colors) {
      el.category_colors = {
        'Incomplets':   '#95a5a6',
        'Très bons':    '#2ecc71',
        'Bons':         '#f1c40f',
        'Mauvais':      '#f39c12',
        'Très mauvais': '#e74c3c'
      };
    }
    return el.category_colors;
  }

  ensureDistThresholds(el: DistChartElement): { tres_bons: number; bons: number; mauvais: number } {
    if (!el.category_thresholds) {
      el.category_thresholds = { tres_bons: 1.5, bons: 2.5, mauvais: 3.5 };
    }
    return el.category_thresholds;
  }

  // ── Couleurs catégories camembert ─────────────────────────────────────────

  readonly PIE_CATEGORIES = ['Incomplets', 'Très bons', 'Bons', 'Mauvais', 'Très mauvais'] as const;

  getPieCategoryColor(el: PieChartElement, cat: string): string {
    return el.category_colors[cat] ?? '#cccccc';
  }

  setPieCategoryColor(el: PieChartElement, cat: string, color: string): void {
    el.category_colors[cat] = color;
    this.schedulePreviewSync();
  }

  // ── Transformations de libellés d'axes radar (mode auto) ─────────────────

  getRadarTransforms(el: RadarGlobalElement): AxisLabelTransform[] {
    if (!el.auto_label_transforms) el.auto_label_transforms = [];
    return el.auto_label_transforms;
  }

  addRadarTransform(el: RadarGlobalElement): void {
    this.getRadarTransforms(el).push({ find: '', replace: '', is_regex: false });
    this.schedulePreviewSync();
  }

  removeRadarTransform(el: RadarGlobalElement, idx: number): void {
    this.getRadarTransforms(el).splice(idx, 1);
    this.schedulePreviewSync();
  }

  /** Aperçu de la transformation sur le premier paramètre disponible dans l'aperçu. */
  previewRadarTransform(el: RadarGlobalElement): { from: string; to: string } | null {
    const sample = this.previewData?.availableParameters?.[0];
    if (!sample) return null;
    return { from: sample, to: applyLabelTransforms(sample, el.auto_label_transforms) };
  }

  // ── Helpers stat fields ───────────────────────────────────────────────────

  hasStatField(el: StatSummaryElement, f: StatField): boolean { return el.show_fields.includes(f); }
  toggleStatField(el: StatSummaryElement, f: StatField) {
    const idx = el.show_fields.indexOf(f);
    if (idx === -1) el.show_fields.push(f); else el.show_fields.splice(idx, 1);
    this.schedulePreviewSync();
  }
  getFieldLabel(f: string): string {
    const m: Record<string, string> = {
      mean:'Moyenne', median:'Médiane', q1:'Q1 (25%)', q3:'Q3 (75%)',
      min:'Min', max:'Max', valid_count:'Valides', null_count:'Exclus', categories:'Répartition'
    };
    return m[f] ?? f;
  }

  // ── JSON élément ──────────────────────────────────────────────────────────

  onElementJsonChange(raw: string) {
    this.elementJsonRaw = raw;
    try {
      const parsed = JSON.parse(raw) as DashboardElement;
      const idx = this.template.elements.findIndex(e => e.id === this.selectedId);
      if (idx !== -1) { this.template.elements[idx] = parsed; this.selectedElement = parsed; }
      this.elementJsonError = '';
    } catch (e: any) { this.elementJsonError = e.message; }
  }

  // ── JSON global ───────────────────────────────────────────────────────────

  toggleGlobalJson() {
    this.showGlobalJson = !this.showGlobalJson;
    if (this.showGlobalJson) { this.globalJsonRaw = JSON.stringify(this.template, null, 2); this.globalJsonError = ''; }
  }

  applyGlobalJson() {
    try {
      this.template = JSON.parse(this.globalJsonRaw) as DashboardTemplate;
      this.globalJsonError = ''; this.showGlobalJson = false;
      this.selectedElement = null; this.selectedId = null;
      this.syncPreview();
    } catch (e: any) { this.globalJsonError = e.message; }
  }

  getElementLabel(el: DashboardElement): string {
    const t = this.ELEMENT_TYPES.find(t => t.type === el.type);
    return `${t?.icon ?? ''} ${t?.label ?? el.type} — ordre ${el.position.order}`;
  }

  // ── Données fictives pour la preview ─────────────────────────────────────

  private buildSampleData(): DashboardData {
    const params = ['NOTE_A', 'NOTE_B', 'NOTE_C'];
    const raw: Record<string, number[]> = {};
    for (const p of params) {
      raw[p] = Array.from({ length: 30 }, () => {
        const r = Math.random();
        if (r < 0.1) return -1;
        return 1 + Math.random() * 3;
      });
    }
    const statsData: Record<string, ParameterStats> = {};
    for (const p of params) {
      const s = this.sampleStats(raw[p]);
      statsData[p] = { no_filter: s, principal_filter: null, secondary_filter: null };
    }

    // Distribution fictive pour la preview des dist_chart
    const distribData: Record<string, ParameterDistribution> = {};
    for (const p of params) {
      const nBins = 10;
      const range = { min: 1.0, max: 4.0 };
      const width = (range.max - range.min) / nBins;
      const bins: BinData[] = Array.from({ length: nBins }, (_, i) => {
        const nf = Math.floor(Math.random() * 6) + 1;
        return {
          bin_start: +(range.min + i * width).toFixed(3),
          bin_end:   +(range.min + (i + 1) * width).toFixed(3),
          no_filter: nf,
          principal_filter: null,
          secondary_filter: null
        };
      });
      distribData[p] = { bins, range };
    }

    return {
      rawData: { no_filter: raw, principal_filter: null, secondary_filter: null },
      statisticsData: statsData,
      distributionData: distribData,
      availableParameters: params,
      filterLabels: { no_filter: 'Parc entier (30 bâtiments, 3 exclus)', principal_filter: '', secondary_filter: '' }
    };
  }

  private sampleStats(values: number[]): StatisticalData {
    const valid = values.filter(v => v !== -1).sort((a, b) => a - b);
    const count = values.length;
    const valid_count = valid.length;
    const null_count  = count - valid_count;
    const sum = valid.reduce((a, b) => a + b, 0);
    const cats = { incomplets: null_count, tres_bons: 0, bons: 0, mauvais: 0, tres_mauvais: 0 };
    for (const v of valid) {
      if (v <= 1.5) cats.tres_bons++;
      else if (v <= 2.5) cats.bons++;
      else if (v <= 3.5) cats.mauvais++;
      else cats.tres_mauvais++;
    }
    return { min: valid[0] ?? 0, max: valid[valid_count - 1] ?? 0,
             mean: valid_count ? sum / valid_count : 0,
             median: valid_count ? valid[Math.floor(valid_count / 2)] : 0,
             q1: valid_count ? valid[Math.floor(valid_count * 0.25)] : 0,
             q3: valid_count ? valid[Math.floor(valid_count * 0.75)] : 0,
             count, valid_count, null_count, categories: cats };
  }

  private clone<T>(obj: T): T { return JSON.parse(JSON.stringify(obj)); }
}
