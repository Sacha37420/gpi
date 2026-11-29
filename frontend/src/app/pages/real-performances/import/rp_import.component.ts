import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import {
  RealPerformancesService, ColumnMapping, RpEntity,
  RpPrepareResponse, RpProcessResponse, RpCleanupResponse, RpImportSession, METER_TYPES,
} from '../../../services/real_performances_service';
import { FilterService } from '../../../shared/filter_service';
import { GroupKindSelectorComponent } from '../../../shared/group-kind-selector/group-kind-selector.component';
import { ImportErrorsPanelComponent } from '../../../shared/diagnostic/import-errors-panel.component';

interface FileColumn {
  name: string;
  selectType: string;
  mappedTo: string;
  customTypeKey: string;
  meterRefMode: 'fixed' | 'column';
  meterRef: string;
  meterRefColumn: string;
  isExterior: boolean;
}

interface PerFileItem {
  file: File;
  filename: string;
  prefix: string;
  idSite: string;
  isNew: boolean;
}

const ENV_METER_TYPE_KEYS = new Set(['temperature', 'luminosite', 'humidite', 'co2']);

type StepStatus = 'pending' | 'running' | 'success' | 'error';

@Component({
  standalone: true,
  imports: [
    CommonModule, FormsModule, GroupKindSelectorComponent,
    ImportErrorsPanelComponent,
  ],
  templateUrl: './rp_import.component.html',
})
export class RpImportComponent implements OnInit {
  readonly meterTypes = METER_TYPES;
  readonly energyTypes = METER_TYPES.filter(t => t.category === 'energy');
  readonly envTypes = METER_TYPES.filter(t => t.category === 'env');
  readonly energyParamTypes = METER_TYPES.filter(t => t.category === 'energy_param');
  readonly steps: { key: 'prepare' | 'process' | 'cleanup'; label: string }[] = [
    { key: 'prepare', label: 'Préparation' },
    { key: 'process', label: 'Traitement' },
    { key: 'cleanup', label: 'Nettoyage' },
  ];

  groupId: number | null = null;

  // Mode d'import
  importMode: 'classic' | 'per-file' = 'classic';

  // ---- Mode classique ----
  selectedFile: File | null = null;

  // ---- Mode par fichier ----
  perFileItems: PerFileItem[] = [];
  existingSites: string[] = [];
  isLoadingSites = false;
  currentFileIdx = 0;

  // Entêtes et mapping (commun aux deux modes)
  fileHeaders: string[] = [];
  isParsingHeaders = false;
  fileError = '';
  idSiteCol = '';
  idBatimentCol = '';
  idSectionCol = '';
  datetimeCol = '';
  dataColumns: FileColumn[] = [];

  // Process state
  isProcessing = false;
  sessionId: string | null = null;
  entities: RpEntity[] = [];
  currentEntityIdx = 0;
  processResults: RpProcessResponse[] = [];
  stepStatus: Record<'prepare' | 'process' | 'cleanup', { status: StepStatus; message: string; progress: number }> = {
    prepare: { status: 'pending', message: 'En attente...', progress: 0 },
    process: { status: 'pending', message: 'En attente...', progress: 0 },
    cleanup: { status: 'pending', message: 'En attente...', progress: 0 },
  };
  globalError = '';
  isDone = false;
  summary = { inserted: 0, updated: 0, skipped: 0, metersCreated: 0, warnings: [] as string[] };

  // Bilan cumulé sur TOUT l'import. `processResults` est réinitialisé à chaque fichier en
  // mode par-fichier : sans ces compteurs, le récapitulatif final ne décrivait que le
  // dernier fichier traité.
  failedEntities: { file: string; entity: RpEntity; message: string }[] = [];
  failedFiles: { file: string; message: string }[] = [];
  entitiesDone = 0;
  entitiesTotal = 0;
  alreadyProcessedTotal = 0;
  // Sessions dont le nettoyage a échoué : elles restent listées comme « non terminées ».
  cleanupFailures: string[] = [];

  activeSessions: RpImportSession[] = [];
  isLoadingSessions = false;
  // Plusieurs annulations peuvent être en vol simultanément (« Tout annuler ») : un seul
  // identifiant ne suffit pas à décrire l'état des boutons.
  cancellingSessionIds = new Set<string>();
  resumingSessionId: string | null = null;
  // Erreur liée à la gestion des sessions : affichée dans le bloc des sessions, qui reste
  // visible hors import (contrairement à globalError, cantonné au bloc de progression).
  sessionError = '';

  constructor(
    private rpService: RealPerformancesService,
    private filterService: FilterService,
  ) {}

  ngOnInit(): void {}

  onSelectionReady(ev: { groupId: number; kindId: number }): void {
    if (ev.groupId > 0) {
      this.groupId = ev.groupId;
      this.loadActiveSessions();
      if (this.importMode === 'per-file') this.loadExistingSites();
    }
  }

  onGroupChanged(groupId: number): void {
    this.groupId = groupId;
    this.loadActiveSessions();
    if (this.importMode === 'per-file') this.loadExistingSites();
  }

  onFiltersChanged(): void {}
  onKindChanged(_kindId: number): void {}

  onImportModeChange(): void {
    this.selectedFile = null;
    this.perFileItems = [];
    this.fileHeaders = [];
    this.dataColumns = [];
    this.fileError = '';
    this.idSiteCol = '';
    this.idBatimentCol = '';
    this.idSectionCol = '';
    this.datetimeCol = '';
    this.resetSteps();
    if (this.importMode === 'per-file' && this.groupId) this.loadExistingSites();
  }

  private loadActiveSessions(): void {
    if (!this.groupId) return;
    this.isLoadingSessions = true;
    this.rpService.getActiveSessions(this.groupId).subscribe({
      next: (res: { ok: boolean; sessions: RpImportSession[] }) => { this.activeSessions = res.sessions ?? []; },
      error: () => { this.activeSessions = []; },
      complete: () => { this.isLoadingSessions = false; },
    });
  }

  private loadExistingSites(): void {
    if (!this.groupId) return;
    this.isLoadingSites = true;
    this.rpService.getSites(this.groupId).subscribe({
      next: (res) => {
        this.existingSites = res.sites ?? [];
        // Re-mapper les fichiers déjà sélectionnés qui n'ont pas encore été résolus
        for (const item of this.perFileItems) {
          if (!item.isNew && item.idSite === '') {
            const match = this.findClosestSite(item.prefix);
            if (match) { item.idSite = match; }
          }
        }
      },
      error: () => { this.existingSites = []; },
      complete: () => { this.isLoadingSites = false; },
    });
  }

  isCancelling(session: RpImportSession): boolean {
    return this.cancellingSessionIds.has(session.session_id);
  }

  get isBusyOnSessions(): boolean {
    return this.isProcessing || this.cancellingSessionIds.size > 0 || this.resumingSessionId !== null;
  }

  cancelSession(session: RpImportSession): void {
    if (!this.groupId) return;
    this.sessionError = '';
    this.cancellingSessionIds.add(session.session_id);
    this.rpService.cancelSession(session.session_id, this.groupId).subscribe({
      next: () => {
        this.activeSessions = this.activeSessions.filter(s => s.session_id !== session.session_id);
        this.cancellingSessionIds.delete(session.session_id);
      },
      error: (err: any) => {
        // Ne pas retirer la session de la liste : elle est toujours présente côté serveur.
        this.sessionError = `Annulation impossible pour ${session.filename || session.session_id} : ${this.extractError(err)}`;
        this.cancellingSessionIds.delete(session.session_id);
      },
    });
  }

  /** Annule toutes les sessions non terminées d'un coup. */
  cancelAllSessions(): void {
    if (!this.groupId || this.activeSessions.length === 0) return;
    const total = this.activeSessions.length;
    if (!window.confirm(`Annuler les ${total} session(s) d'import non terminée(s) ?\n\nLes données non traitées seront définitivement perdues.`)) return;
    for (const session of [...this.activeSessions]) {
      this.cancelSession(session);
    }
  }

  resumeSession(session: RpImportSession): void {
    if (!this.groupId || this.isProcessing) return;
    // resetSteps() remet sessionId à null et vide entities : il doit passer AVANT que la
    // reprise ne les renseigne. Dans l'autre ordre, la reprise ne traitait aucune entité
    // (« 0/0 traitée(s) ») puis appelait le nettoyage avec session_id null, ce que le
    // backend rejette par 400 « Paramètres requis (session_id, group_id) » — la session
    // restait donc indéfiniment non terminée.
    this.resetSteps();
    this.resetSummary();
    this.resumingSessionId = session.session_id;
    this.sessionId = session.session_id;
    this.entities = session.entities;
    this.currentEntityIdx = 0;
    this.processResults = [];
    this.entitiesTotal = session.entities.length;
    this.isProcessing = true;
    this.isDone = false;
    this.globalError = '';
    this.setStep('prepare', 'success',
      `${session.entities.length} entité(s), ${session.total_readings} relevés — reprise de ${session.filename || session.session_id}`, 100);
    this.setStep('process', 'running', 'Reprise en cours…', 0);
    this.activeSessions = this.activeSessions.filter(s => s.session_id !== session.session_id);
    this.resumingSessionId = null;
    this.processNextEntity();
  }

  // -------------------------------------------------------------------------
  // Mode classique — sélection fichier unique
  // -------------------------------------------------------------------------

  onFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;
    const allowed = ['.xlsx', '.xls', '.csv', '.json'];
    const ext = file.name.toLowerCase().slice(file.name.lastIndexOf('.'));
    if (!allowed.includes(ext)) {
      this.fileError = `Format non supporté. Utilisez ${allowed.join(', ')}`;
      this.selectedFile = null;
      return;
    }
    this.selectedFile = file;
    this.fileError = '';
    this.fileHeaders = [];
    this.dataColumns = [];
    this.resetSteps();
    this.parseHeaders(file, ext);
  }

  // -------------------------------------------------------------------------
  // Mode par fichier — sélection multiple
  // -------------------------------------------------------------------------

  onMultiFilesSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const files = Array.from(input.files || []);
    const allowed = ['.xlsx', '.csv'];
    const valid = files.filter(f => allowed.some(ext => f.name.toLowerCase().endsWith(ext)));
    if (valid.length === 0) {
      this.fileError = 'Sélectionnez au moins un fichier .xlsx ou .csv';
      return;
    }
    const existing = new Map(this.perFileItems.map(i => [i.filename, i]));
    this.perFileItems = valid.map(f => {
      const prefix = f.name.replace(/\.(xlsx|csv)$/i, '');
      const prev = existing.get(f.name);
      if (prev) return { ...prev, file: f };
      const match = this.findClosestSite(prefix);
      return match
        ? { file: f, filename: f.name, prefix, idSite: match, isNew: false }
        : { file: f, filename: f.name, prefix, idSite: '', isNew: false };
    });
    this.fileError = '';
    this.fileHeaders = [];
    this.dataColumns = [];
    this.resetSteps();
    const ext = valid[0].name.toLowerCase().slice(valid[0].name.lastIndexOf('.'));
    this.parseHeaders(valid[0], ext);
  }

  // Normalise une chaîne pour la comparaison : minuscules, _ - et espace traités de façon identique
  private normSite(s: string): string {
    return s.toLowerCase().replace(/[-_ ]/g, '');
  }

  private levenshtein(a: string, b: string): number {
    const m = a.length, n = b.length;
    const row = Array.from({ length: n + 1 }, (_, j) => j);
    for (let i = 1; i <= m; i++) {
      let prev = row[0];
      row[0] = i;
      for (let j = 1; j <= n; j++) {
        const tmp = row[j];
        row[j] = a[i - 1] === b[j - 1] ? prev : 1 + Math.min(prev, row[j], row[j - 1]);
        prev = tmp;
      }
    }
    return row[n];
  }

  // Retourne le site existant le plus proche du préfixe si la distance est acceptable, sinon null
  private findClosestSite(prefix: string): string | null {
    if (!this.existingSites.length) return null;
    const normPrefix = this.normSite(prefix);
    let bestSite = '';
    let bestDist = Infinity;
    for (const site of this.existingSites) {
      const d = this.levenshtein(normPrefix, this.normSite(site));
      if (d < bestDist) { bestDist = d; bestSite = site; }
    }
    const threshold = Math.floor(Math.max(normPrefix.length, this.normSite(bestSite).length) / 2);
    return bestDist <= threshold ? bestSite : null;
  }

  getSiteSelection(item: PerFileItem): string {
    if (item.isNew) return '__new__';
    return item.idSite; // '' = "Ne pas importer", sinon l'id du site
  }

  onSiteSelectionChange(item: PerFileItem, selection: string): void {
    if (selection === '__new__') {
      item.isNew = true;
      item.idSite = item.prefix;
    } else {
      item.isNew = false;
      item.idSite = selection; // '' si "Ne pas importer"
    }
  }

  get activeFileCount(): number {
    return this.perFileItems.filter(i => i.isNew ? i.idSite.trim() !== '' : i.idSite !== '').length;
  }

  // -------------------------------------------------------------------------
  // Parsing entêtes (commun)
  // -------------------------------------------------------------------------

  private async parseHeaders(file: File, ext: string): Promise<void> {
    this.isParsingHeaders = true;
    try {
      if (ext === '.xlsx' || ext === '.xls') {
        const XLSX = await import('xlsx');
        const buf = await file.arrayBuffer();
        const wb = XLSX.read(buf, { type: 'array' });
        const ws = wb.Sheets[wb.SheetNames[0]];
        const rows: any[][] = XLSX.utils.sheet_to_json(ws, { header: 1 });
        this.fileHeaders = (rows[0] || []).map(String);
      } else if (ext === '.csv') {
        const text = await file.text();
        const firstLine = text.split('\n')[0];
        this.fileHeaders = firstLine.split(/[,;]/).map(h => h.trim().replace(/^"|"$/g, ''));
      } else if (ext === '.json') {
        const text = await file.text();
        const parsed = JSON.parse(text);
        this.fileHeaders = Array.isArray(parsed) && parsed.length ? Object.keys(parsed[0]) : [];
      }
      this.initDataColumns();
      this.autoDetect();
    } catch (e: any) {
      this.fileError = `Erreur lecture entêtes: ${e?.message || e}`;
    } finally {
      this.isParsingHeaders = false;
    }
  }

  isEnvType(mtype: string): boolean {
    return ENV_METER_TYPE_KEYS.has(mtype);
  }

  onSelectTypeChange(col: FileColumn): void {
    if (col.selectType !== '_custom') {
      col.mappedTo = col.selectType;
      col.customTypeKey = '';
    } else {
      col.mappedTo = col.customTypeKey;
    }
    if (!this.isEnvType(col.mappedTo)) col.isExterior = false;
  }

  onCustomTypeKeyChange(col: FileColumn): void {
    const key = col.customTypeKey.trim().toLowerCase().replace(/[^a-z0-9_]/g, '_').slice(0, 50);
    col.customTypeKey = key;
    col.mappedTo = key;
  }

  get hasExteriorColumns(): boolean {
    return this.mappedDataColumns.some(c => c.isExterior);
  }

  private initDataColumns(): void {
    this.dataColumns = this.fileHeaders.map(h => ({
      name: h, selectType: '', mappedTo: '', customTypeKey: '',
      meterRefMode: 'fixed', meterRef: '', meterRefColumn: '', isExterior: false,
    }));
  }

  private autoDetect(): void {
    const lower = (s: string) => s.toLowerCase();
    const find = (keywords: string[]) =>
      this.fileHeaders.find(h => keywords.some(k => lower(h).includes(k))) ?? '';

    if (this.importMode === 'classic') {
      if (!this.idSiteCol) this.idSiteCol = find(['id_site', 'site']);
    }
    if (!this.idBatimentCol) this.idBatimentCol = find(['id_bat', 'batiment', 'bâtiment', 'building']);
    if (!this.idSectionCol)  this.idSectionCol  = find(['id_sec', 'section']);
    if (!this.datetimeCol)   this.datetimeCol   = find(['date', 'datetime', 'timestamp', 'horodatage', 'time']);

    const autoRules: [string, string[]][] = [
      ['gaz',            ['gaz', 'gas']],
      ['electricite',    ['elec', 'électricité', 'electricite']],
      ['fioul',          ['fioul', 'fuel']],
      ['bois',           ['bois', 'wood', 'biomasse']],
      ['granules',       ['granule', 'pellet']],
      ['reseau_chaleur', ['chaleur', 'district heat']],
      ['reseau_froid',   ['froid', 'cooling']],
      ['propane',        ['propane', 'gpl']],
      ['charbon',        ['charbon', 'coal']],
      ['temperature',    ['temp', 'température']],
      ['luminosite',     ['lum', 'lux', 'light']],
      ['humidite',       ['humid', 'rh']],
      ['co2',            ['co2', 'co₂', 'carbone']],
    ];
    for (const col of this.dataColumns) {
      for (const [mtype, keywords] of autoRules) {
        if (keywords.some(k => lower(col.name).includes(k))) {
          col.selectType = mtype;
          col.mappedTo = mtype;
          break;
        }
      }
    }
  }

  get identifierCols(): string[] {
    const cols: string[] = [];
    if (this.importMode === 'classic' && this.idSiteCol) cols.push(this.idSiteCol);
    if (this.idBatimentCol) cols.push(this.idBatimentCol);
    if (this.idSectionCol) cols.push(this.idSectionCol);
    if (this.datetimeCol) cols.push(this.datetimeCol);
    return cols;
  }

  get availableForData(): string[] {
    return this.fileHeaders.filter(h => !this.identifierCols.includes(h));
  }

  get mappedDataColumns(): FileColumn[] {
    return this.dataColumns.filter(c => this.availableForData.includes(c.name));
  }

  get refSourceColumns(): string[] {
    return this.fileHeaders.filter(h => h !== this.datetimeCol);
  }

  get hasFailedEntities(): boolean {
    return this.failedEntities.length > 0;
  }

  get alreadyProcessedCount(): number {
    return this.alreadyProcessedTotal;
  }

  /** Vrai si l'import s'est terminé mais avec au moins un problème à signaler. */
  get hasIssues(): boolean {
    return this.failedEntities.length > 0
      || this.failedFiles.length > 0
      || this.cleanupFailures.length > 0
      || this.summary.warnings.length > 0;
  }

  /**
   * Tous les problèmes de l'import, à plat, pour l'analyse par cause.
   *
   * Ils vivent aujourd'hui dans quatre listes de formes différentes — c'est
   * le constat du § 6.2 du document 06 : sur cette surface, les échecs
   * arrivent en chaînes libres. On les aplatit en préfixant par le fichier et
   * l'entité quand on les connaît ; le backend lit ce préfixe pour en faire
   * une localisation **sans jamais retirer de texte au message d'origine**.
   */
  get problemesAAnalyser(): string[] {
    return [
      ...this.failedFiles.map(f => `${f.file}: ${f.message}`),
      ...this.failedEntities.map(e => {
        const triplet = [e.entity.id_site, e.entity.id_batiment, e.entity.id_section]
          .filter(Boolean).join(' / ');
        return `${e.file} — ${triplet}: ${e.message}`;
      }),
      ...this.cleanupFailures,
      ...this.summary.warnings,
    ];
  }

  /** Nom du fichier en cours, utilisé pour rattacher une erreur au bon fichier. */
  private get currentFileLabel(): string {
    if (this.importMode === 'per-file') {
      return this.perFileItems[this.currentFileIdx]?.filename ?? '';
    }
    return this.selectedFile?.name ?? '';
  }

  /** Remet à zéro le bilan cumulé de l'ensemble de l'import. */
  private resetSummary(): void {
    this.summary = { inserted: 0, updated: 0, skipped: 0, metersCreated: 0, warnings: [] };
    this.failedEntities = [];
    this.failedFiles = [];
    this.cleanupFailures = [];
    this.entitiesDone = 0;
    this.entitiesTotal = 0;
    this.alreadyProcessedTotal = 0;
  }

  get canImport(): boolean {
    const baseOk = !!(this.groupId && this.datetimeCol && this.mappedDataColumns.some(c => c.mappedTo !== ''));
    if (this.importMode === 'classic') {
      return baseOk && !!(this.selectedFile && this.idSiteCol);
    }
    return baseOk && this.activeFileCount > 0;
  }

  get overallProgress(): number {
    // Une fois l'import terminé la barre est pleine, quel que soit le résultat : c'est sa
    // couleur et le récapitulatif qui portent le succès ou l'échec, pas sa longueur.
    if (this.isDone) return 100;

    const s = this.stepStatus;
    const prog = (st: { status: StepStatus; progress: number }, w: number) => {
      // Une étape en erreur est terminée : elle ne doit pas figer la barre.
      if (st.status === 'success' || st.status === 'error') return w;
      if (st.status === 'running') return (st.progress / 100) * w;
      return 0;
    };
    const stepsPct = Math.round(prog(s.prepare, 33) + prog(s.process, 34) + prog(s.cleanup, 33));

    if (this.importMode === 'per-file' && this.perFileItems.length > 0) {
      const n = this.perFileItems.length;
      return Math.min(100, Math.round((this.currentFileIdx * 100 + stepsPct) / n));
    }
    return stepsPct;
  }

  // -------------------------------------------------------------------------
  // Import classique
  // -------------------------------------------------------------------------

  startImport(): void {
    if (!this.canImport) return;
    if (this.importMode === 'per-file') { this.startPerFileImport(); return; }

    this.isProcessing = true;
    this.isDone = false;
    this.globalError = '';
    this.resetSummary();
    this.resetSteps();

    const mapping = this.buildMapping({ id_site: this.idSiteCol });
    this.setStep('prepare', 'running', 'Envoi et analyse du fichier...', 10);
    this.rpService.prepare(this.groupId!, this.selectedFile!, mapping).subscribe({
      next: (res: RpPrepareResponse) => {
        this.setStep('prepare', 'success', `${res.entities.length} entité(s) détectée(s), ${res.total_readings} relevés`, 100);
        this.sessionId = res.session_id;
        this.entities = res.entities;
        this.entitiesTotal += res.entities.length;
        this.currentEntityIdx = 0;
        this.processResults = [];
        if (res.entities.length === 0) {
          this.setStep('process', 'success', 'Aucune entité à traiter', 100);
          this.doCleanup(() => this.finish(true));
          return;
        }
        this.setStep('process', 'running', 'Traitement en cours...', 0);
        this.processNextEntity();
      },
      error: (err: any) => {
        const msg = this.extractError(err);
        this.setStep('prepare', 'error', msg, 0);
        this.globalError = msg;
        this.finish(false);
      },
    });
  }

  // -------------------------------------------------------------------------
  // Import par fichier
  // -------------------------------------------------------------------------

  private startPerFileImport(): void {
    this.isProcessing = true;
    this.isDone = false;
    this.globalError = '';
    this.currentFileIdx = 0;
    this.resetSummary();
    this.processNextFile();
  }

  private processNextFile(): void {
    // Sauter les fichiers sans site assigné
    while (this.currentFileIdx < this.perFileItems.length) {
      const i = this.perFileItems[this.currentFileIdx];
      if (i.isNew ? i.idSite.trim() !== '' : i.idSite !== '') break;
      this.currentFileIdx++;
    }
    if (this.currentFileIdx >= this.perFileItems.length) {
      this.finish(true);
      return;
    }
    const item = this.perFileItems[this.currentFileIdx];
    this.resetSteps();
    const mapping = this.buildMapping({ fixed_id_site: item.idSite });
    this.setStep('prepare', 'running', `Fichier ${this.currentFileIdx + 1}/${this.perFileItems.length} : ${item.filename}`, 10);

    this.rpService.prepare(this.groupId!, item.file, mapping).subscribe({
      next: (res: RpPrepareResponse) => {
        this.setStep('prepare', 'success', `${res.entities.length} entité(s), ${res.total_readings} relevés`, 100);
        this.sessionId = res.session_id;
        this.entities = res.entities;
        this.entitiesTotal += res.entities.length;
        this.currentEntityIdx = 0;
        this.processResults = [];
        if (res.entities.length === 0) {
          this.setStep('process', 'success', 'Aucune entité', 100);
          this.doCleanup(() => { this.currentFileIdx++; this.processNextFile(); });
          return;
        }
        this.setStep('process', 'running', 'Traitement...', 0);
        this.processNextEntityThenFile();
      },
      error: (err: any) => {
        // L'échec est mémorisé : l'étape va être écrasée par le fichier suivant et
        // disparaîtrait sinon complètement du bilan final.
        const msg = this.extractError(err);
        this.setStep('prepare', 'error', msg, 0);
        this.failedFiles.push({ file: item.filename, message: msg });
        this.currentFileIdx++;
        this.processNextFile();
      },
    });
  }

  private processNextEntityThenFile(): void {
    if (this.currentEntityIdx >= this.entities.length) {
      this.closeProcessStep();
      this.finalizeSession(() => { this.currentFileIdx++; this.processNextFile(); });
      return;
    }
    const entity = this.entities[this.currentEntityIdx];
    this.setStep('process', 'running',
      `Entité ${this.currentEntityIdx + 1}/${this.entities.length}`,
      Math.round((this.currentEntityIdx / this.entities.length) * 100));
    this.rpService.process(this.sessionId!, this.groupId!, entity).subscribe({
      next: (res: RpProcessResponse) => {
        this.accumulateResult(res);
        this.currentEntityIdx++;
        this.processNextEntityThenFile();
      },
      error: (err: any) => {
        this.recordEntityFailure(entity, err);
        this.currentEntityIdx++;
        this.processNextEntityThenFile();
      },
    });
  }

  // -------------------------------------------------------------------------
  // Helpers partagés
  // -------------------------------------------------------------------------

  private buildMapping(siteArg: { id_site?: string; fixed_id_site?: string }): ColumnMapping {
    const mapped = this.mappedDataColumns.filter(c => c.mappedTo);
    const exteriorCols = mapped.filter(c => c.isExterior).map(c => c.name);
    const fixedRefsEntries = mapped
      .filter(c => c.meterRefMode === 'fixed' && c.meterRef.trim())
      .map(c => [c.name, c.meterRef.trim()]);
    const colRefsEntries = mapped
      .filter(c => c.meterRefMode === 'column' && c.meterRefColumn)
      .map(c => [c.name, c.meterRefColumn]);
    return {
      ...siteArg,
      id_batiment: this.idBatimentCol || undefined,
      id_section: this.idSectionCol || undefined,
      datetime: this.datetimeCol,
      data_columns: Object.fromEntries(mapped.map(c => [c.name, c.mappedTo])),
      meter_refs: fixedRefsEntries.length ? Object.fromEntries(fixedRefsEntries) : undefined,
      meter_refs_columns: colRefsEntries.length ? Object.fromEntries(colRefsEntries) : undefined,
      exterior_columns: exteriorCols.length ? exteriorCols : undefined,
    };
  }

  private processNextEntity(): void {
    if (this.currentEntityIdx >= this.entities.length) {
      this.closeProcessStep();
      this.finalizeSession(() => this.finish(true));
      return;
    }
    const entity = this.entities[this.currentEntityIdx];
    this.setStep('process', 'running', `Entité ${this.currentEntityIdx + 1}/${this.entities.length}`,
      Math.round((this.currentEntityIdx / this.entities.length) * 100));
    this.rpService.process(this.sessionId!, this.groupId!, entity).subscribe({
      next: (res: RpProcessResponse) => {
        this.accumulateResult(res);
        this.currentEntityIdx++;
        this.processNextEntity();
      },
      error: (err: any) => {
        this.recordEntityFailure(entity, err);
        this.currentEntityIdx++;
        this.processNextEntity();
      },
    });
  }

  /** Clôt l'étape « Traitement » avec un état qui reflète les échecs de la session courante. */
  private closeProcessStep(): void {
    const failed = this.processResults.filter(r => !r.ok && !r.already_processed).length;
    const ok = this.processResults.filter(r => r.ok).length;
    const total = this.entities.length;
    if (failed > 0) {
      this.setStep('process', 'error', `${ok}/${total} entité(s) traitée(s) — ${failed} en échec`, 100);
    } else {
      this.setStep('process', 'success', `${ok}/${total} entité(s) traitée(s)`, 100);
    }
  }

  private recordEntityFailure(entity: RpEntity, err: any): void {
    const msg = err?.error?.error || err?.error?.detail || err?.message || `HTTP ${err?.status ?? '?'}`;
    this.processResults.push({
      ok: false, entity, bat_created: false, meters_created: 0,
      readings_inserted: 0, readings_updated: 0, readings_skipped: 0, error_message: msg,
    });
    this.failedEntities.push({ file: this.currentFileLabel, entity, message: msg });
  }

  private accumulateResult(res: RpProcessResponse): void {
    this.processResults.push(res);
    if (res.already_processed) {
      this.alreadyProcessedTotal++;
      return;
    }
    this.summary.inserted      += res.readings_inserted;
    this.summary.updated       += res.readings_updated ?? 0;
    this.summary.skipped       += res.readings_skipped;
    this.summary.metersCreated += res.meters_created;
    if (res.warnings?.length) this.summary.warnings.push(...res.warnings);
    // `ok: false` sans exception HTTP = compteurs en erreur côté backend, qui conserve alors
    // les lignes temporaires de l'entité.
    if (!res.ok) {
      this.failedEntities.push({
        file: this.currentFileLabel,
        entity: res.entity,
        message: res.warnings?.join(' · ') || res.error_message || 'Entité partiellement traitée',
      });
    } else {
      this.entitiesDone++;
    }
  }

  /**
   * Nettoie la session UNIQUEMENT si tout est passé. En cas d'échec, la table temporaire est
   * conservée : l'entité fautive reste reprenable et la session réapparaît dans
   * « Import(s) non terminé(s) », d'où l'utilisateur peut la relancer ou l'annuler.
   */
  private finalizeSession(onDone: () => void): void {
    const failed = this.processResults.some(r => !r.ok && !r.already_processed);
    if (failed) {
      this.setStep('cleanup', 'error', 'Session conservée — entités en échec reprenables', 100);
      onDone();
      return;
    }
    this.doCleanup(onDone);
  }

  private doCleanup(onDone: () => void): void {
    const sessionId = this.sessionId;
    if (!sessionId) {
      // Sans session, il n'y a rien à nettoyer : partir quand même vers l'API ne ramenait
      // qu'un 400 « Paramètres requis », qui donnait à un état incohérent du front
      // l'apparence d'une panne du serveur.
      this.setStep('cleanup', 'error', 'Aucune session à nettoyer — rien n’a été envoyé', 100);
      onDone();
      return;
    }
    this.setStep('cleanup', 'running', 'Nettoyage de la session...', 50);
    this.rpService.cleanup(sessionId, this.groupId!).subscribe({
      next: () => { this.setStep('cleanup', 'success', 'Session nettoyée', 100); onDone(); },
      error: (err: any) => {
        // Un nettoyage échoué laisse la table temporaire en place : l'annoncer comme réussi
        // masquait une session qui restait bel et bien active.
        const msg = this.extractError(err);
        this.setStep('cleanup', 'error', `Nettoyage impossible : ${msg}`, 100);
        this.cleanupFailures.push(sessionId);
        onDone();
      },
    });
  }

  private finish(success: boolean): void {
    this.isProcessing = false;
    this.isDone = true;
    if (!success) this.globalError = this.globalError || 'Erreur lors du traitement';
    // Rafraîchir la liste : les sessions non nettoyées doivent réapparaître pour être
    // reprises ou supprimées par l'utilisateur.
    this.loadActiveSessions();
  }

  private setStep(step: 'prepare' | 'process' | 'cleanup', s: StepStatus, msg: string, pct: number): void {
    this.stepStatus[step] = { status: s, message: msg, progress: pct };
  }

  private resetSteps(): void {
    this.stepStatus = {
      prepare: { status: 'pending', message: 'En attente...', progress: 0 },
      process: { status: 'pending', message: 'En attente...', progress: 0 },
      cleanup: { status: 'pending', message: 'En attente...', progress: 0 },
    };
    this.sessionId = null;
    this.entities = [];
    this.currentEntityIdx = 0;
    this.processResults = [];
    this.isDone = false;
  }

  private extractError(err: any): string {
    const body = err?.error;
    if (body?.error) return body.detail ? `${body.error} — ${body.detail}` : body.error;
    return body || err?.message || 'Erreur inconnue';
  }

  resetAll(): void {
    this.selectedFile = null;
    this.perFileItems = [];
    this.fileHeaders = [];
    this.dataColumns = [];
    this.idSiteCol = '';
    this.idBatimentCol = '';
    this.idSectionCol = '';
    this.datetimeCol = '';
    this.globalError = '';
    this.resetSummary();
    this.resetSteps();
  }
}
