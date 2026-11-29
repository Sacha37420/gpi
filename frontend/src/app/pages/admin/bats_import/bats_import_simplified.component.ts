import { Component, OnInit, ViewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { firstValueFrom } from 'rxjs';
import { FilterService } from '../../../shared/filter_service';
import { GroupKindSelectorComponent } from '../../../shared/group-kind-selector/group-kind-selector.component';
import { AgentPanelComponent, PropositionPourLaPage } from '../../../shared/agent-panel/agent-panel.component';
import { KindService } from '../../../services/kind_service';
import { 
    BatService, 
    BatExcelUploadResponse, 
    BuildingToRecalculate,
    BatPrepareImportResponse,
    BatProcessEntityResponse,
    BatImportSession,
    BatRemoveEntityResponse,
    BatListImportRowsResponse,
    BatListUserImportsResponse,
    BatUserImport
} from '../../../services/bat_service';
import { BackendRequestManager } from '../../../shared/backend-request-manager';
import { ExcelService } from '../../../services/excel_service';
import { ImportErrorsPanelComponent } from '../../../shared/diagnostic/import-errors-panel.component';
import {
    correspondanceExacte, meilleurePossibilite, scoreDeCorrespondance, valeursDuType,
} from '../../../shared/correspondance-valeurs';

/**
 * Session d'import en attente, enrichie du nombre de lignes réellement restantes côté
 * serveur. Le registre (`batlistuserimports`) ne dit que "cette session existe" : le nombre
 * de lignes restantes vient de `batlistimportrows` et c'est lui qui permet d'afficher un
 * indicateur honnête et de dimensionner la barre de progression en reprise d'import.
 */
interface PendingImportInfo {
    session: BatUserImport;
    rowCount: number;        // lignes restant à traiter (0 si session vide)
    groupId: number | null;  // groupe d'origine, lu dans les lignes temporaires
    unreadable: boolean;     // lignes illisibles (table supprimée / corrompue) → seule la suppression est possible
    deleting: boolean;
}

/**
 * Compteurs d'UNE session, alimentés uniquement par les réponses du backend.
 * Indispensable pour ne pas mélanger les sessions : les compteurs `immediate*` sont
 * cumulatifs sur tout l'import et ne peuvent donc pas servir à décrire une session.
 */
interface SessionStats {
    created: number;
    updated: number;
    unknown: number;   // ligne écrite mais type d'opération non renvoyé par le backend
    failed: number;
    recalcOk: number;
    recalcKo: number;
    errors: string[];
}

/**
 * Un fichier JSON de formulaire offline sélectionné pour l'import en masse, avant conversion.
 * `error` non nul signifie que le fichier n'a pas pu être lu (JSON invalide ou format non
 * reconnu) : il reste affiché pour information mais est exclu de la conversion.
 */
interface JsonImportFileInfo {
    file: File;
    name: string;
    main: Record<string, any>;
    potential?: Record<string, any>;
    format: 'main_form' | 'responses';
    site: string;
    bat: string;
    sect: string;
    error: string | null;
}

/** Valeurs d'une colonne montrées à l'assistant : le détail se lit colonne par colonne. */
const EXEMPLES_PAR_COLONNE = 30;

@Component({
    standalone: true,
    imports: [CommonModule, FormsModule, ImportErrorsPanelComponent, GroupKindSelectorComponent, AgentPanelComponent],
    templateUrl: './bats_import.component.html',
    styleUrls: ['./bats_import.component.scss']
})
export class BatsImportComponent implements OnInit {
    recalculating: string = "";

    /** Le sélecteur commun porte le parc de l'import et le couple parc/méthode de l'export. */
    @ViewChild(GroupKindSelectorComponent) private selecteurParc?: GroupKindSelectorComponent;

    // Propriétés pour l'upload
    selectedFile: File | null = null;
    nhead: number = 1;
    uploadResult: BatExcelUploadResponse | null = null;
    uploadError: string = '';

    // Propriétés pour la sélection de feuille Excel
    availableSheets: string[] = [];
    selectedSheetName: string = '';

    // Propriétés pour la pré-validation du fichier
    isValidatingFile: boolean = false;
    fileValidationError: string = '';
    fileInfo: {
        name: string;
        size: number;
        totalRows: number;
        dataRows: number;
        columns: string[];
        columnIndices: number[];  // indices réels dans la ligne brute
        isValid: boolean;
        loadTime: number;
        excelErrors?: {
            hasErrors: boolean;
            errorCount: number;
            errorTypes: string[];
            affectedRows: number[];
            sample: string[];
        };
    } | null = null;

    // Propriétés pour le chunking (nouveau workflow)
    optimizedChunkSize: number = 1000;
    totalChunks: number = 0;
    accumulatedResults: BatExcelUploadResponse[] = [];

    // Propriétés pour la barre de progression optimisée
    isOptimizedImporting: boolean = false;
    optimizedProgress: number = 0;
    optimizedCurrentRow: number = 0;
    optimizedTotalRows: number = 0;
    optimizedCurrentSession: number = 0;
    optimizedCurrentStep: string = ''; // 'prepare', 'process', 'cleanup'
    optimizedMessage: string = '';
    
    // Compteurs pour recalculs immédiats
    immediateRecalculations: {
        total: number;
        success: number;
        errors: number;
        current: number;
    } = { total: 0, success: 0, errors: 0, current: 0 };
    
    // Compteurs pour suppressions de lignes
    immediateRemovals: {
        total: number;
        success: number;
        errors: number;
        skipped: number;
    } = { total: 0, success: 0, errors: 0, skipped: 0 };
    
    // Propriétés pour le nouveau workflow en 3 phases
    preparationSessions: string[] = [];
    isPreparationPhase: boolean = false;
    isAnalysisPhase: boolean = false;
    isProcessingPhase: boolean = false;
    userConfirmationPending: boolean = false;
    availableImports: PendingImportInfo[] = [];
    currentProcessingSession: number = 0;
    totalProcessingSessions: number = 0;
    isDeletingSessions: boolean = false;

    // Sessions qui n'ont pas pu être nettoyées en fin de traitement (lignes en échec
    // restantes) : elles réapparaîtront au prochain chargement et sont supprimables.
    unfinishedSessions: string[] = [];
    
    // Propriétés pour la reprise d'imports existants
    hasExistingImports: boolean = false;
    isCheckingExistingImports: boolean = false;
    existingImportsMessage: string = '';
    
    // Suivi des enregistrements restants avant nettoyage
    remainingRecords: {
        beforeCleanup: number;
        afterProcessing: number;
        shouldHaveZero: boolean;
    } = { beforeCleanup: 0, afterProcessing: 0, shouldHaveZero: false };

    // Propriétés pour le suivi des performances en temps réel
    importStartTime: number = 0;

    // Détails des erreurs de recalcul pour affichage
    recalculationErrorDetails: Array<{sessionId?: string, rowIndex?: number, buildingId?: any, message: string, stage?: string}> = [];

    // Propriétés de compatibilité avec l'ancien template
    isUploading: boolean = false;
    buildingsToRecalculate: BuildingToRecalculate[] = [];
    isRecalculating: boolean = false;
    recalculationProgress: number = 0;
    recalculationCurrent: number = 0;
    recalculationTotal: number = 0;
    recalculationMessage: string = '';
    recalculationSuccess: number = 0;
    recalculationErrors: number = 0;
    processingMessage: string = '';
    showRecalculationResults: boolean = false;

    // Propriétés pour l'export Excel
    isExporting: boolean = false;
    exportError: string = '';
    exportSuccess: string = '';

    // Note: Recalculs immédiats uniquement - plus de recalcul manuel

    // ==================== PROPRIÉTÉS MAPPING COLONNES ====================
    availableInputs: {name: string, type: string, help: string | null}[] = [];
    isLoadingInputs: boolean = false;
    columnMapping: {[excelCol: string]: string} = {};         // excelCol → input.name ('' = non mappé)
    valueMapping: {[excelCol: string]: {[excelVal: string]: string}} = {}; // pour colonnes de type set
    excelDistinctValues: {[excelCol: string]: string[]} = {}; // valeurs distinctes par colonne Excel
    rawExcelRows: any[][] = [];  // données brutes (sans header)
    showMapping: boolean = false;

    // ==================== ASSISTANT IA ====================
    /** Pourquoi l'assistant a changé une ligne : affiché dans le tableau, tant qu'elle reste telle quelle. */
    raisonsAgentColonnes: {[excelCol: string]: string} = {};
    raisonsAgentValeurs: {[excelCol: string]: {[excelVal: string]: string}} = {};
    /** Bilan de la dernière proposition appliquée. */
    retourAgent: string = '';
    /** Calcul des bâtiments ajoutés par l'assistant. */
    recalculAgent: { total: number; reussis: number; echecs: number[]; enCours: boolean } | null = null;
    private fileRecalculAgent: { groupId: number; batId: number }[] = [];

    constructor(
        private filterService: FilterService,
        private batService: BatService,
        private backendRequestManager: BackendRequestManager,
        private excelService: ExcelService,
        private kindService: KindService
    ) {
        this.backendRequestManager.clean();
    }

    /** Groupe courant, pour le panneau d'analyse des erreurs d'import. */
    get groupId(): number {
        return this.filterService.group_id;
    }

    /** Parc de destination : celui du sélecteur commun, `null` tant qu'il n'y en a pas. */
    get selectedGroupId(): number | null {
        const groupId = this.filterService.group_id;
        return groupId !== -1 ? groupId : null;
    }

    /**
     * Changer de parc pendant une confirmation, un import ou devant ses résultats
     * ferait porter l'opération sur un autre parc que celui annoncé à l'écran.
     */
    get selectionVerrouillee(): boolean {
        return this.getWorkflowPhase() !== 'idle'
            || this.isOptimizedImporting
            || !!this.uploadResult
            || this.isExporting;
    }

    /** Fait du parc d'une session en attente le parc sélectionné. */
    private selectionnerParc(groupId: number): void {
        if (this.selecteurParc) {
            this.selecteurParc.selectGroup(groupId);
            return;
        }
        // Vue pas encore créée : le sélecteur reprendra ce choix à son chargement.
        this.filterService.group_id = groupId;
        this.filterService.markAsInitialized();
    }

    /** Un fichier validé avant l'arrivée de la liste des parcs attend encore ses champs. */
    onSelectionReady(): void {
        if (this.fileInfo?.isValid && !this.showMapping) {
            this.loadAvailableInputs();
        }
    }

    ngOnInit(): void {
        // Vérifier s'il y a des imports existants à reprendre
        this.checkForExistingImports();
    }

    async checkForExistingImports(): Promise<void> {
        this.isCheckingExistingImports = true;
        this.existingImportsMessage = 'Vérification des imports en cours...';

        try {
            const userImports = await this.getUserImportsPromise();

            if (userImports.ok && userImports.imports && userImports.imports.length > 0) {
                this.availableImports = await this.describePendingImports(userImports.imports);
                this.hasExistingImports = true;
                this.totalProcessingSessions = this.availableImports.length;

                // Pré-sélectionner le groupe de la première session dont on a pu lire les lignes
                const withGroup = this.availableImports.find(i => i.groupId !== null);
                if (withGroup?.groupId) {
                    this.selectionnerParc(withGroup.groupId);
                    console.log(`📍 Group ID pré-sélectionné depuis import existant: ${withGroup.groupId}`);
                }

                // Passer directement en mode confirmation pour les imports existants
                this.userConfirmationPending = true;
                this.existingImportsMessage = this.buildPendingImportsMessage();
            } else {
                this.hasExistingImports = false;
                this.availableImports = [];
                this.existingImportsMessage = '';
            }
        } catch (error) {
            console.error('❌ Erreur vérification imports existants:', error);
            this.hasExistingImports = false;
            this.availableImports = [];
            this.existingImportsMessage = 'Erreur lors de la vérification des imports existants';
        } finally {
            this.isCheckingExistingImports = false;
        }
    }

    /**
     * Interroge chaque session pour connaître le nombre réel de lignes restantes.
     * Une session dont les lignes sont illisibles n'est PAS masquée : elle est marquée
     * `unreadable` pour que l'utilisateur puisse au minimum la supprimer.
     */
    private async describePendingImports(imports: BatUserImport[]): Promise<PendingImportInfo[]> {
        const infos: PendingImportInfo[] = [];
        for (const session of imports) {
            try {
                const rows = await this.getSessionRowsPromise(session.session_id);
                infos.push({
                    session,
                    rowCount: rows.ok && rows.rows ? rows.rows.length : 0,
                    groupId: rows.ok && rows.group_id ? rows.group_id : null,
                    unreadable: !rows.ok,
                    deleting: false
                });
            } catch (error) {
                console.warn(`⚠️ Session ${session.session_id} illisible:`, error);
                infos.push({ session, rowCount: 0, groupId: null, unreadable: true, deleting: false });
            }
        }
        return infos;
    }

    private buildPendingImportsMessage(): string {
        const sessions = this.availableImports.length;
        const broken = this.availableImports.filter(i => i.unreadable).length;
        const empty = this.availableImports.filter(i => !i.unreadable && i.rowCount === 0).length;

        let message = `${sessions} import(s) en attente — ${this.pendingRowsTotal} ligne(s) à traiter`;
        if (broken > 0) message += `, dont ${broken} session(s) illisible(s)`;
        if (empty > 0) message += `, ${empty} session(s) vide(s)`;
        return message;
    }

    /** Nombre total de lignes restant réellement à traiter, toutes sessions confondues. */
    get pendingRowsTotal(): number {
        return this.availableImports.reduce((total, info) => total + info.rowCount, 0);
    }

    /** Vrai si au moins une session ne peut plus rien apporter (vide ou illisible). */
    get hasUselessSessions(): boolean {
        return this.availableImports.some(i => i.unreadable || i.rowCount === 0);
    }

    // ==================== SUPPRESSION DE SESSIONS D'IMPORT ====================

    /**
     * Supprime définitivement une session d'import (table temporaire + entrée de registre).
     * Sans cela, une session dont une ligne échoue systématiquement n'est jamais nettoyée
     * automatiquement (le nettoyage exige 0 ligne restante) et revient à chaque chargement.
     */
    async deleteImportSession(info: PendingImportInfo): Promise<void> {
        const label = info.session.session_id;
        const rowsWarning = info.rowCount > 0
            ? `\n\n${info.rowCount} ligne(s) non traitée(s) seront définitivement perdues.`
            : '';
        if (!window.confirm(`Supprimer définitivement la session d'import ${label} ?${rowsWarning}`)) return;

        info.deleting = true;
        this.uploadError = '';
        try {
            await this.cleanupBatImportPromise(label, this.resolveGroupIdFor(info));
            this.availableImports = this.availableImports.filter(i => i !== info);
            this.onPendingImportsChanged();
        } catch (error) {
            info.deleting = false;
            this.uploadError = `Échec de la suppression de la session ${label} : ${this.getErrorMessage(error)}`;
        }
    }

    /** Supprime toutes les sessions en attente en une fois. */
    async deleteAllImportSessions(): Promise<void> {
        const sessions = this.availableImports.length;
        if (sessions === 0) return;
        const rowsWarning = this.pendingRowsTotal > 0
            ? `\n\n${this.pendingRowsTotal} ligne(s) non traitée(s) seront définitivement perdues.`
            : '';
        if (!window.confirm(`Supprimer définitivement les ${sessions} session(s) d'import en attente ?${rowsWarning}`)) return;

        this.isDeletingSessions = true;
        this.uploadError = '';
        const failures: string[] = [];
        for (const info of [...this.availableImports]) {
            info.deleting = true;
            try {
                await this.cleanupBatImportPromise(info.session.session_id, this.resolveGroupIdFor(info));
                this.availableImports = this.availableImports.filter(i => i !== info);
            } catch (error) {
                info.deleting = false;
                failures.push(`${info.session.session_id} (${this.getErrorMessage(error)})`);
            }
        }
        this.isDeletingSessions = false;
        if (failures.length > 0) {
            this.uploadError = `${failures.length} session(s) n'ont pas pu être supprimées : ${failures.join(', ')}`;
        }
        this.onPendingImportsChanged();
    }

    /**
     * Le nettoyage n'est autorisé que sur un groupe auquel l'utilisateur appartient, mais la
     * suppression elle-même est indexée par (propriétaire, session) : n'importe quel groupe
     * autorisé convient si celui d'origine est inconnu (session illisible).
     */
    private resolveGroupIdFor(info: PendingImportInfo): number | null {
        return info.groupId ?? this.selectedGroupId ?? this.selecteurParc?.groups[0]?.id ?? null;
    }

    private onPendingImportsChanged(): void {
        this.totalProcessingSessions = this.availableImports.length;
        if (this.availableImports.length === 0) {
            this.hasExistingImports = false;
            this.userConfirmationPending = false;
            this.existingImportsMessage = '';
        } else {
            this.existingImportsMessage = this.buildPendingImportsMessage();
        }
    }

    onGroupChange(): void {
        if (this.fileInfo?.isValid) {
            this.loadAvailableInputs();
        }
    }

    loadAvailableInputs(): void {
        if (!this.selectedGroupId) return;
        this.isLoadingInputs = true;
        this.kindService.getColumns(-1, this.selectedGroupId).subscribe({
            next: (data) => {
                this.availableInputs = data.inputs || [];
                this.isLoadingInputs = false;
                this.initColumnMapping();
                this.showMapping = true;
            },
            error: (err) => {
                console.error('Erreur chargement inputs:', err);
                this.isLoadingInputs = false;
            }
        });
    }

    /** Simplifie un nom pour la comparaison : minuscules, sans accents, sans caractères spéciaux */
    private simplifyName(name: string): string {
        return name
            .normalize('NFD')
            .replace(/[\u0300-\u036f]/g, '')
            .replace(/[^a-zA-Z0-9]/g, '')
            .toLowerCase();
    }

    /**
     * Cherche une correspondance exacte (verbatim, puis insensible casse/espaces) dans une
     * liste de candidats. Priorité absolue sur le score simplifié : simplifyName() supprime
     * les symboles comme "<"/">", ce qui peut faire coïncider deux valeurs réellement
     * différentes (ex. "< 12cm" et "> 12cm" simplifiés valent tous deux "12cm").
     */
    private findExactMatch(value: string, candidates: string[]): string | null {
        // Logique partagée avec les règles cartographiques : shared/correspondance-valeurs.ts.
        return correspondanceExacte(value, candidates);
    }

    /** Score de correspondance entre deux noms simplifiés (0 = aucune, 3 = exact) */
    private matchScore(a: string, b: string): number {
        return scoreDeCorrespondance(a, b);
    }

    /** Initialise le mapping colonnes Excel → inputs avec les meilleures correspondances */
    initColumnMapping(): void {
        if (!this.fileInfo?.columns) return;

        this.columnMapping = {};
        this.oublierRaisonsAgent();
        // Repartir de zéro à chaque (ré)import : initValueMapping() ne recalcule jamais une
        // valeur déjà présente dans valueMapping (pour préserver les corrections manuelles de
        // l'utilisateur au sein d'un même import) -- sans ce reset, un mapping erroné calculé
        // lors d'un import précédent dans la même session resterait figé indéfiniment.
        this.valueMapping = {};
        const simplifiedInputs = this.availableInputs.map(inp => ({
            name: inp.name,
            simplified: this.simplifyName(inp.name)
        }));

        for (const col of this.fileInfo.columns) {
            const exactInput = this.findExactMatch(col, this.availableInputs.map(inp => inp.name));
            if (exactInput) {
                this.columnMapping[col] = exactInput;
                continue;
            }
            const simplCol = this.simplifyName(col);
            let bestInput = '';
            let bestScore = 0;
            for (const inp of simplifiedInputs) {
                const score = this.matchScore(simplCol, inp.simplified);
                if (score > bestScore) {
                    bestScore = score;
                    bestInput = inp.name;
                }
            }
            // N'auto-mapper que si score suffisant
            this.columnMapping[col] = bestScore >= 0.3 ? bestInput : '';
        }

        // Extraire les valeurs distinctes et initialiser le mapping de valeurs
        this.extractAllDistinctValues();
        for (const col of this.fileInfo.columns) {
            this.initValueMapping(col);
        }
    }

    /** Extrait les valeurs distinctes de chaque colonne depuis rawExcelRows */
    private extractAllDistinctValues(): void {
        if (!this.fileInfo?.columns || this.rawExcelRows.length === 0) return;
        this.excelDistinctValues = {};
        this.fileInfo.columns.forEach((col, filteredIdx) => {
            // Utiliser l'index réel dans la ligne brute (pas l'index filtré)
            const realIdx = this.fileInfo!.columnIndices[filteredIdx] ?? filteredIdx;
            const vals = new Set<string>();
            for (const row of this.rawExcelRows) {
                const cell = row[realIdx];
                if (cell !== null && cell !== undefined && cell.toString().trim() !== '') {
                    vals.add(cell.toString());
                }
            }
            this.excelDistinctValues[col] = Array.from(vals).sort();
        });
    }

    /** Retourne les valeurs possibles d'un input de type set */
    getSetTypeValues(inputType: string): string[] {
        return valeursDuType(inputType);
    }

    /** Vérifie si un input est de type set */
    isSetType(inputName: string): boolean {
        const input = this.availableInputs.find(i => i.name === inputName);
        if (!input) return false;
        return this.getSetTypeValues(input.type).length > 0;
    }

    /** Retourne les colonnes Excel mappées à un input de type set */
    getMappedSetTypeColumns(): string[] {
        return Object.keys(this.columnMapping).filter(col => {
            const mapped = this.columnMapping[col];
            return mapped && this.isSetType(mapped);
        });
    }

    /** Initialise le mapping de valeurs pour une colonne (si set-type) */
    initValueMapping(excelCol: string): void {
        const inputName = this.columnMapping[excelCol];
        if (!inputName || !this.isSetType(inputName)) return;

        const input = this.availableInputs.find(i => i.name === inputName);
        if (!input) return;

        const targetValues = this.getSetTypeValues(input.type);
        const distinctVals = this.excelDistinctValues[excelCol] || [];

        if (!this.valueMapping[excelCol]) {
            this.valueMapping[excelCol] = {};
        }

        for (const excelVal of distinctVals) {
            if (this.valueMapping[excelCol][excelVal] !== undefined) continue;
            // Exacte d'abord, puis meilleur score au-dessus de 0,2 ; '' sinon.
            this.valueMapping[excelCol][excelVal] = meilleurePossibilite(excelVal, targetValues);
        }
    }

    /** Appelé quand l'utilisateur change le mapping d'une colonne */
    /** Retourne le type de l'input associé à une colonne Excel */
    getInputTypeForColumn(excelCol: string): string {
        const inputName = this.columnMapping[excelCol];
        if (!inputName) return '';
        const input = this.availableInputs.find(i => i.name === inputName);
        return input?.type ?? '';
    }

    onColumnMappingChange(excelCol: string): void {
        // Réinitialiser le value mapping pour cette colonne
        delete this.valueMapping[excelCol];
        // Ce que l'assistant disait de cette ligne ne vaut plus pour la nouvelle cible.
        delete this.raisonsAgentColonnes[excelCol];
        delete this.raisonsAgentValeurs[excelCol];
        this.initValueMapping(excelCol);
    }

    // ==================== ASSISTANT IA ====================

    /**
     * Ce que l'assistant doit savoir de la page. `import_parc` travaille sans fichier ;
     * `import_mapping` reçoit la correspondance telle qu'elle est à l'écran, corrections
     * manuelles comprises.
     */
    readonly fournirContexte = (agentId: string): unknown => {
        if (agentId !== 'import_mapping' || !this.fileInfo?.isValid) return {};

        const colonnes = this.fileInfo.columns.map(nom => {
            const distinctes = this.excelDistinctValues[nom] ?? [];
            return { nom, exemples: distinctes.slice(0, EXEMPLES_PAR_COLONNE), nb_distinct: distinctes.length };
        });
        const mapping: {[excelCol: string]: string} = {};
        for (const col of this.fileInfo.columns) {
            mapping[col] = this.columnMapping[col] ?? '';
        }
        const valeurs: {[excelCol: string]: {[excelVal: string]: string}} = {};
        for (const col of this.getMappedSetTypeColumns()) {
            valeurs[col] = { ...(this.valueMapping[col] ?? {}) };
        }
        return { colonnes, mapping, valeurs };
    };

    /**
     * Pose une proposition validée dans le tableau de correspondance, sans rien importer.
     *
     * Elle a pu être préparée sur un autre fichier ou avant un changement de parc : ce
     * que la page ne connaît plus est ignoré et compté, jamais remplacé par du proche.
     */
    appliquerPropositionAgent({ proposition }: PropositionPourLaPage): void {
        if (proposition.type !== 'mapping') return;

        if (this.getWorkflowPhase() !== 'idle' || this.isOptimizedImporting || this.uploadResult) {
            this.annoncerRetourAgent(
                "L'import est déjà engagé : la correspondance n'a pas été modifiée."
            );
            return;
        }

        const colonnesDuFichier = new Set(this.fileInfo?.isValid ? this.fileInfo.columns : []);
        let appliques = 0;
        let ignores = 0;

        for (const { colonne, apres, raison } of proposition.colonnes) {
            const champConnu = !apres || this.availableInputs.some(input => input.name === apres);
            if (!colonnesDuFichier.has(colonne) || !champConnu) {
                ignores++;
                continue;
            }
            this.columnMapping[colonne] = apres;
            this.onColumnMappingChange(colonne);
            this.raisonsAgentColonnes[colonne] = raison;
            appliques++;
        }

        // Après les colonnes : réaffecter une colonne recalcule ses valeurs.
        for (const { colonne, valeur, apres, raison } of proposition.valeurs) {
            const options = this.getSetTypeValues(this.getInputTypeForColumn(colonne));
            // Le serveur nettoie les options, la page les garde telles que déclarées :
            // c'est la forme de la page qui doit être écrite, pour que la liste la montre.
            const cible = apres ? options.find(option => option.trim() === apres.trim()) : '';
            const valeurConnue = (this.excelDistinctValues[colonne] ?? []).includes(valeur);
            if (!colonnesDuFichier.has(colonne) || !valeurConnue || !options.length || cible === undefined) {
                ignores++;
                continue;
            }
            (this.valueMapping[colonne] ??= {})[valeur] = cible;
            (this.raisonsAgentValeurs[colonne] ??= {})[valeur] = raison;
            appliques++;
        }

        const bilan = `${appliques} changement(s) appliqué(s) à la correspondance`;
        this.annoncerRetourAgent(ignores
            ? `${bilan}, ${ignores} ignoré(s) : ils ne correspondent plus au fichier ou aux champs actuels.`
            : `${bilan}. Vérifiez le tableau avant d'importer.`);
    }

    /** Une valeur reprise à la main n'est plus celle que l'assistant a justifiée. */
    oublierRaisonValeurAgent(excelCol: string, excelVal: string): void {
        delete this.raisonsAgentValeurs[excelCol]?.[excelVal];
    }

    private oublierRaisonsAgent(): void {
        this.raisonsAgentColonnes = {};
        this.raisonsAgentValeurs = {};
    }

    private annoncerRetourAgent(message: string): void {
        this.retourAgent = message;
        // Après le rendu : le bandeau peut ne pas exister encore.
        setTimeout(() => document.getElementById('retour-agent')
            ?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }));
    }

    /**
     * L'assistant écrit sans calculer : comme après un import, la page relance le calcul
     * de chaque bâtiment, l'un après l'autre. Le parc est retenu à la réception, car
     * l'utilisateur peut en changer pendant que la file avance.
     */
    recalculerBatimentsAgent({ batiments }: { batiments: number[] }): void {
        const groupId = this.groupId;
        if (groupId < 0 || !batiments.length) return;

        this.fileRecalculAgent.push(...batiments.map(batId => ({ groupId, batId })));
        if (this.recalculAgent?.enCours) {
            this.recalculAgent.total += batiments.length;
            return;
        }
        this.recalculAgent = { total: batiments.length, reussis: 0, echecs: [], enCours: true };
        void this.traiterRecalculsAgent(this.recalculAgent);
    }

    private async traiterRecalculsAgent(
        suivi: { reussis: number; echecs: number[]; enCours: boolean }
    ): Promise<void> {
        for (let tache = this.fileRecalculAgent.shift(); tache; tache = this.fileRecalculAgent.shift()) {
            try {
                const resultat = await firstValueFrom(this.batService.calculateAllKinds(tache.groupId, tache.batId));
                if (resultat.status === 'success' || resultat.status === 'partial_success') {
                    suivi.reussis++;
                } else {
                    suivi.echecs.push(tache.batId);
                }
            } catch {
                suivi.echecs.push(tache.batId);
            }
        }
        suivi.enCours = false;
    }

    /** Applique le mapping (colonnes + valeurs) à un tableau 2D [header, ...rows] */
    private applyMappingToData(data: any[][]): any[][] {
        if (!this.showMapping || !this.fileInfo || data.length === 0) return data;

        const headerRow = (data[0] as any[]).map(c => c?.toString() ?? '');
        const dataRows = data.slice(1);

        // Nouveau header : renommer les colonnes mappées
        const newHeader = headerRow.map(col => {
            const mapped = this.columnMapping[col];
            return mapped ? mapped : col;
        });

        // Appliquer le mapping de valeurs pour les colonnes de type set
        const newDataRows = dataRows.map(row =>
            (row as any[]).map((cell, colIdx) => {
                const originalCol = headerRow[colIdx];
                const inputName = this.columnMapping[originalCol];
                if (!inputName || !this.isSetType(inputName)) return cell;
                const cellStr = cell?.toString() ?? '';
                const mapped = this.valueMapping[originalCol]?.[cellStr];
                return mapped !== undefined && mapped !== '' ? mapped : cell;
            })
        );

        return [newHeader, ...newDataRows];
    }

    onFileSelected(event: any): void {
        const file = event.target.files[0];
        if (file) {
            this.validateFileAsync(file);
        } else {
            this.clearFileSelection();
        }
    }

    async validateFileAsync(file: File): Promise<void> {
        const savedSheetName = this.selectedSheetName;
        this.clearFileSelection();
        this.selectedSheetName = savedSheetName;
        this.isValidatingFile = true;
        this.fileValidationError = '';
        this.uploadError = '';
        
        const startTime = performance.now();
        
        try {
            // Validation de base
            if (!file.name.toLowerCase().endsWith('.xlsx') && !file.name.toLowerCase().endsWith('.xls') && !file.name.toLowerCase().endsWith('.xlsm')) {
                throw new Error('Format de fichier non supporté. Utilisez .xlsx, .xls ou .xlsm');
            }
            
            if (file.size > 50 * 1024 * 1024) {
                throw new Error('Fichier trop volumineux (> 50 MB)');
            }
            
            if (file.size === 0) {
                throw new Error('Fichier vide');
            }
            
            console.log('📖 Chargement de XLSX pour validation...');
            // Charger XLSX dynamiquement comme l'ancien composant
            let XLSX: any;
            if (!(window as any).XLSX) {
                console.log('📦 Import dynamique de XLSX pour validation');
                XLSX = await import('xlsx');
                (window as any).XLSX = XLSX;
            } else {
                console.log('♻️ Utilisation de XLSX en cache pour validation');
                XLSX = (window as any).XLSX;
            }
            
            console.log('📄 Lecture du fichier Excel pour validation...');
            const fileBuffer = await file.arrayBuffer();
            
            // Lire le fichier Excel réellement
            const workbook = XLSX.read(fileBuffer, { type: 'array' });
            
            if (!workbook.SheetNames || workbook.SheetNames.length === 0) {
                throw new Error('Le fichier Excel ne contient aucune feuille');
            }

            // Mettre à jour la liste des feuilles disponibles
            this.availableSheets = workbook.SheetNames;
            if (!this.selectedSheetName || !this.availableSheets.includes(this.selectedSheetName)) {
                this.selectedSheetName = workbook.SheetNames[0];
            }

            const worksheet = workbook.Sheets[this.selectedSheetName];
            if (!worksheet) {
                throw new Error('Impossible de lire la feuille sélectionnée du fichier Excel');
            }
            
            const data = this.lignesDeLaFeuille(XLSX, worksheet, this.nhead);

            if (!data || data.length === 0) {
                throw new Error('Le fichier Excel semble être vide');
            }
            
            // Analyser le contenu réel
            const totalRows = data.length;
            const headerRowIndex = Math.max(0, Math.min(this.nhead - 1, totalRows - 1));
            const headerRow = data[headerRowIndex] as string[] || [];
            const dataRows = data.slice(this.nhead);
            
            if (dataRows.length === 0) {
                throw new Error(`Aucune ligne de données trouvée après la ligne d'en-tête ${this.nhead}`);
            }
            
            const loadTime = performance.now() - startTime;
            
            this.fileInfo = {
                name: file.name,
                size: file.size,
                totalRows: totalRows,
                dataRows: dataRows.length, // Vraies données réelles !
                columns: headerRow
                    .map((col, idx) => ({ col: col?.toString() ?? '', idx }))
                    .filter(({ col }) => col.trim() !== '')
                    .map(({ col }) => col),
                columnIndices: headerRow
                    .map((col, idx) => ({ col: col?.toString() ?? '', idx }))
                    .filter(({ col }) => col.trim() !== '')
                    .map(({ idx }) => idx),
                isValid: true,
                loadTime: Math.round(loadTime)
            };

            // Stocker les données brutes pour l'extraction des valeurs distinctes
            this.rawExcelRows = dataRows as any[][];
            
            this.selectedFile = file;
            
            console.log(`✅ Fichier validé avec succès: ${dataRows.length} lignes réelles`);

            // Charger les inputs et initialiser le mapping si un groupe est déjà sélectionné
            if (this.selectedGroupId) {
                this.loadAvailableInputs();
            }
            
        } catch (error) {
            const errorMessage = error instanceof Error ? error.message : 'Erreur de validation du fichier';
            this.fileValidationError = errorMessage;
            this.selectedFile = null;
            this.fileInfo = null;
            console.error('❌ Erreur validation fichier:', errorMessage);
        } finally {
            this.isValidatingFile = false;
        }
    }

    clearFileSelection(): void {
        this.selectedFile = null;
        this.fileInfo = null;
        this.fileValidationError = '';
        this.uploadError = '';
        this.uploadResult = null;
        this.showMapping = false;
        this.columnMapping = {};
        this.valueMapping = {};
        this.oublierRaisonsAgent();
        this.retourAgent = '';
        this.excelDistinctValues = {};
        this.rawExcelRows = [];
        this.availableSheets = [];
        this.selectedSheetName = '';
        this.jsonConversionDone = false;
    }

    onSheetChange(): void {
        if (this.selectedFile) {
            this.fileInfo = null;
            this.validateFileAsync(this.selectedFile);
        }
    }

    getFileInfoSummary(): string {
        if (!this.fileInfo) return '';
        
        const sizeText = this.fileInfo.size > 1024 * 1024 
            ? `${(this.fileInfo.size / 1024 / 1024).toFixed(1)} MB`
            : `${(this.fileInfo.size / 1024).toFixed(1)} KB`;
            
        return `📊 ${this.fileInfo.dataRows} lignes de données, ${this.fileInfo.columns.length} colonnes, ${sizeText}`;
    }

    getFilePerformanceStatus(): string {
        if (!this.fileInfo) return '';
        return 'Mode optimisé recommandé';
    }

    onUpload(): void {
        if (!this.selectedFile || !this.fileInfo?.isValid || !this.selectedGroupId || this.nhead < 1) {
            this.uploadError = 'Veuillez vérifier tous les champs requis';
            return;
        }

        // Validation supplémentaire pour éviter l'erreur null
        if (!this.fileInfo || !this.fileInfo.dataRows) {
            this.uploadError = 'Informations du fichier manquantes. Veuillez re-sélectionner le fichier.';
            return;
        }

        this.startNewWorkflow();
    }

    // ── Import formulaire offline (JSON) ────────────────────────────────────

    jsonImportFiles: JsonImportFileInfo[] = [];
    jsonImportError: string = '';
    jsonConversionDone: boolean = false;
    jsonConversionCount: number = 0;
    isConvertingJson: boolean = false;

    /** Fichiers dont le JSON a été lu et reconnu avec succès. */
    get validJsonImportFiles(): JsonImportFileInfo[] {
        return this.jsonImportFiles.filter(f => !f.error);
    }

    get invalidJsonImportFilesCount(): number {
        return this.jsonImportFiles.length - this.validJsonImportFiles.length;
    }

    /**
     * Lit et valide chaque fichier sélectionné indépendamment : un JSON illisible n'empêche
     * pas d'importer les autres, il est simplement signalé et exclu de `validJsonImportFiles`.
     */
    async onJsonFileSelected(event: Event): Promise<void> {
        const input = event.target as HTMLInputElement;
        const files = input.files ? Array.from(input.files) : [];
        input.value = '';
        this.jsonImportFiles = [];
        this.jsonImportError = '';
        this.jsonConversionDone = false;
        if (files.length === 0) return;

        this.jsonImportFiles = await Promise.all(files.map(file => this.readJsonImportFile(file)));
    }

    private async readJsonImportFile(file: File): Promise<JsonImportFileInfo> {
        try {
            const text = await file.text();
            const data = JSON.parse(text);
            const extracted = this.extractOfflineFormData(data);
            return {
                file,
                name: file.name,
                main: extracted.main,
                potential: extracted.potential,
                format: extracted.detectedFormat,
                site: extracted.main['Id Site'] ?? '—',
                bat: extracted.main['Id Batiment'] ?? '—',
                sect: extracted.main['Id Section'] ?? '—',
                error: null
            };
        } catch (err: any) {
            return {
                file,
                name: file.name,
                main: {},
                format: 'main_form',
                site: '—', bat: '—', sect: '—',
                error: err?.message || 'Fichier JSON invalide.'
            };
        }
    }

    /**
     * Extrait les données d'un JSON de formulaire offline, quel que soit son format.
     * Formats acceptés :
     *  - actuel : { main_form: {champ: valeur}, potential_form?: {champ: valeur} }
     *  - ancien : { responses: [{name, type, value}, ...] } (pas de bâtiment potentiel)
     */
    private extractOfflineFormData(data: any): { main: Record<string, any>; potential?: Record<string, any>; detectedFormat: 'main_form' | 'responses' } {
        if (data && typeof data.main_form === 'object' && data.main_form !== null) {
            if (data.potential_form !== undefined && (typeof data.potential_form !== 'object' || data.potential_form === null)) {
                throw new Error('Format invalide : "potential_form" doit être un objet.');
            }
            return { main: data.main_form, potential: data.potential_form, detectedFormat: 'main_form' };
        }
        if (data && Array.isArray(data.responses)) {
            const main: Record<string, any> = {};
            for (const entry of data.responses) {
                if (!entry || typeof entry.name !== 'string' || !entry.name.trim()) continue;
                main[entry.name] = entry.value;
            }
            if (Object.keys(main).length === 0) {
                throw new Error('Format invalide : "responses" ne contient aucune réponse exploitable.');
            }
            return { main, detectedFormat: 'responses' };
        }
        throw new Error(
            'Format JSON non reconnu. Formats acceptés : ' +
            '{"main_form": {...}, "potential_form"?: {...}} (export actuel du formulaire en ligne) ou ' +
            '{"responses": [{"name":.., "type":.., "value":..}, ...]} (ancien format du formulaire offline).'
        );
    }

    /** Dix cellules vides d'affilée disent où le fichier s'arrête. */
    private static readonly VIDES_POUR_FINIR = 10;

    /**
     * Étendue RÉELLE d'une feuille : les colonnes s'arrêtent après dix cellules
     * vides d'affilée sur la ligne d'en-tête, les lignes après dix cellules
     * vides d'affilée dans la première colonne.
     *
     * Sans cette borne, `sheet_to_json` matérialise toute la plage que le
     * tableur **déclare** — LibreOffice la laisse volontiers à `A1:AMJ1048576`
     * sur une feuille de trois cents lignes, pour un reste de mise en forme. Le
     * million de tableaux vides qui en sortait gelait l'onglet, et le navigateur
     * finissait par recharger la page : c'est le défaut constaté à l'affichage
     * du mapping. Le backend, lui, était déjà borné (1000 colonnes, 10 000
     * lignes) — d'où un import qui passait et une IHM qui mourait.
     *
     * Les cellules sont lues une à une par adresse, jamais en bloc : le coût
     * est celui du balayage réel, pas celui de la plage déclarée.
     *
     * Rend null si la ligne d'en-tête est entièrement vide — l'appelant retombe
     * alors sur la lecture complète, et ses contrôles existants diront le
     * fichier vide, comme avant.
     */
    private etendueReelle(XLSX: any, worksheet: any, nhead: number):
        { s: { r: number; c: number }; e: { r: number; c: number } } | null {
        const ref = worksheet?.['!ref'];
        if (!ref) return null;
        const declaree = XLSX.utils.decode_range(ref);
        const vide = (r: number, c: number): boolean => {
            const v = worksheet[XLSX.utils.encode_cell({ r, c })]?.v;
            return v === undefined || v === null || (typeof v === 'string' && v.trim() === '');
        };
        const N = BatsImportComponent.VIDES_POUR_FINIR;
        // `nhead` compte depuis la première ligne de la plage déclarée, comme
        // partout ailleurs dans ce composant.
        const entete = Math.min(declaree.s.r + Math.max(0, nhead - 1), declaree.e.r);

        let derniereCol = -1;
        let vides = 0;
        for (let c = declaree.s.c; c <= declaree.e.c && vides < N; c++) {
            if (vide(entete, c)) { vides++; } else { vides = 0; derniereCol = c; }
        }
        if (derniereCol < 0) return null;

        let derniereLigne = entete;
        vides = 0;
        for (let r = entete + 1; r <= declaree.e.r && vides < N; r++) {
            if (vide(r, declaree.s.c)) { vides++; } else { vides = 0; derniereLigne = r; }
        }
        return { s: { r: declaree.s.r, c: declaree.s.c }, e: { r: derniereLigne, c: derniereCol } };
    }

    /** `sheet_to_json` borné à l'étendue réelle (voir `etendueReelle`). */
    private lignesDeLaFeuille(XLSX: any, worksheet: any, nhead: number): any[][] {
        const etendue = this.etendueReelle(XLSX, worksheet, nhead);
        const options = etendue ? { header: 1, range: etendue } : { header: 1 };
        return XLSX.utils.sheet_to_json(worksheet, options) as any[][];
    }

    private async loadXLSX(): Promise<any> {
        if ((window as any).XLSX) return (window as any).XLSX;
        const mod = await import('xlsx');
        const XLSX = (mod as any).default || mod;
        (window as any).XLSX = XLSX;
        return XLSX;
    }

    /**
     * Convertit tous les fichiers JSON valides en une seule feuille Excel en mémoire, une ligne
     * par bâtiment (+ une ligne par bâtiment potentiel présent), puis réinjecte le résultat dans
     * le workflow d'import Excel existant -- chunking, mapping et traitement ligne à ligne sont
     * ainsi partagés sans duplication avec l'import Excel classique.
     *
     * Les colonnes et les valeurs distinctes proposées au mapping (section "Correspondance des
     * colonnes" ci-dessus) sont calculées sur l'ensemble des lignes une fois assemblées : un
     * champ présent dans un seul fichier sur cent apparaît quand même dans le mapping, et une
     * valeur ne figurant que dans un fichier isolé est quand même proposée à la correspondance.
     */
    async startJsonImport(): Promise<void> {
        const files = this.validJsonImportFiles;
        if (files.length === 0 || !this.selectedGroupId) {
            this.jsonImportError = 'Sélectionnez au moins un fichier JSON valide et un groupe de destination.';
            return;
        }
        this.isConvertingJson = true;
        this.jsonImportError = '';
        try {
            const XLSX = await this.loadXLSX();

            // Union de toutes les colonnes rencontrées, tous fichiers et tous bâtiments
            // (principaux et potentiels) confondus.
            const keys = Array.from(new Set(files.flatMap(f => [
                ...Object.keys(f.main),
                ...(f.potential ? Object.keys(f.potential) : [])
            ])));

            // Une ligne par bâtiment principal, plus une ligne par bâtiment potentiel présent.
            // "potential_form" est optionnelle (absente si la case "inclure le bâtiment
            // potentiel" n'était pas cochée à l'export, cf. offline-templates.ts, et absente par
            // construction dans l'ancien format "responses") : ne pas écrire de ligne dans ce cas
            // -- une ligne "potentiel" entièrement vide (Id Site/Bâtiment/Section vides comprises)
            // serait traitée par le backend comme une vraie entité à importer.
            const dataRows: any[][] = [];
            for (const f of files) {
                dataRows.push(keys.map(k => f.main[k] ?? ''));
                if (f.potential) {
                    dataRows.push(keys.map(k => f.potential![k] ?? ''));
                }
            }

            const wb = XLSX.utils.book_new();
            const ws = XLSX.utils.aoa_to_sheet([keys, ...dataRows]);
            XLSX.utils.book_append_sheet(wb, ws, 'Data');
            const wbout = XLSX.write(wb, { bookType: 'xlsx', type: 'array' });
            const blob = new Blob([wbout], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
            const excelFile = new File([blob], `offline_import_${files.length}_batiments.xlsx`, { type: blob.type });

            // Injecter le fichier Excel généré dans le workflow existant
            this.selectedFile = excelFile;
            this.nhead = 1;
            this.selectedSheetName = 'Data';
            this.availableSheets = ['Data'];
            this.fileInfo = {
                name: excelFile.name,
                size: excelFile.size,
                totalRows: 1 + dataRows.length,
                dataRows: dataRows.length,
                columns: keys,
                columnIndices: keys.map((_, i) => i),
                isValid: true,
                loadTime: 0
            };
            this.rawExcelRows = dataRows;

            this.isConvertingJson = false;
            this.jsonConversionCount = files.length;
            this.jsonImportFiles = [];
            this.jsonConversionDone = true;

            // Même règle de vérification que pour un import Excel classique : on charge les
            // inputs existants du groupe et on propose un mapping (fuzzy-match) que
            // l'utilisateur doit valider (section "Correspondance des colonnes" ci-dessus)
            // avant de lancer l'import -- les noms de champs du formulaire offline peuvent
            // diverger des inputs actuels si le formulaire a évolué depuis l'export.
            this.loadAvailableInputs();
        } catch (err: any) {
            this.isConvertingJson = false;
            this.jsonImportError = err?.message || 'Erreur lors de la conversion des fichiers JSON.';
        }
    }

    /** Réinitialise l'état de conversion JSON pour permettre de choisir de nouveaux fichiers. */
    resetJsonConversion(): void {
        this.clearFileSelection();
        this.jsonImportFiles = [];
        this.jsonImportError = '';
    }

    async startNewWorkflow(): Promise<void> {
        try {
            this.clearResults();
            this.optimizedMessage = 'Démarrage du nouveau workflow...';
            this.isOptimizedImporting = true;
            this.isUploading = true; // Compatibilité template
            this.processingMessage = 'Démarrage du nouveau workflow...';
            this.importStartTime = Date.now();

            // Phase 1: Préparation de toutes les sessions
            await this.phase1_PrepareAllSessions();
            
            // Phase 2: Analyse et demande de confirmation
            await this.phase2_AnalysisAndConfirmation();

        } catch (error) {
            // Libérer les sessions déjà préparées avant l'échec : sans cela elles restent
            // indéfiniment dans « imports en attente » alors qu'elles ne seront jamais traitées.
            await this.cleanupAllPrepareSessions();
            this.handleImportError(error);
        }
    }

    /**
     * Interrompt réellement l'import en cours : sans annulation des requêtes en vol, les
     * lignes déjà envoyées continuaient d'être traitées après le clic sur « Annuler ».
     */
    cancelImport(): void {
        this.backendRequestManager.clean();
        const processed = this.optimizedCurrentRow;
        this.handleImportError({ message: `Import interrompu par l'utilisateur après ${processed} ligne(s) traitée(s)` });
        // Les sessions non terminées restent en base : les réafficher pour que l'utilisateur
        // puisse les reprendre ou les supprimer.
        this.checkForExistingImports();
    }



    // Phase 1: Préparation de toutes les sessions
    private async phase1_PrepareAllSessions(): Promise<void> {
        this.isPreparationPhase = true;
        this.preparationSessions = [];
        
        // Validation supplémentaire pour éviter l'erreur null
        if (!this.fileInfo || !this.fileInfo.dataRows) {
            throw new Error('Informations du fichier manquantes');
        }
        
        const totalRows = this.fileInfo.dataRows;
        this.optimizedTotalRows = totalRows;
        this.totalChunks = Math.ceil(totalRows / this.optimizedChunkSize);
        
        console.log(`🚀 Phase 1: Préparation de ${this.totalChunks} sessions avec découpage de fichiers pour ${totalRows} lignes`);
        
        // Créer toutes les sessions de préparation avec découpage de fichier
        for (let chunk = 0; chunk < this.totalChunks; chunk++) {
            this.optimizedCurrentSession = chunk + 1;
            this.optimizedCurrentStep = 'prepare';
            this.optimizedMessage = `Phase 1: Préparation session ${chunk + 1}/${this.totalChunks} - Découpage du fichier...`;
            
            try {
                const startRow = chunk * this.optimizedChunkSize;
                const endRow = Math.min(startRow + this.optimizedChunkSize, totalRows);
                
                console.log(`📁 Session ${chunk + 1}: création fichier pour lignes ${startRow}-${endRow}`);
                
                // Créer un fichier Excel découpé pour cette session
                const sessionFile = await this.createOptimizedChunkFile(startRow, endRow, chunk + 1);
                
                console.log(`📄 Fichier créé: ${sessionFile.name} (${(sessionFile.size / 1024).toFixed(1)} KB)`);
                
                // Préparer cette session avec le fichier découpé
                const prepareResponse = await this.prepareBatImportPromise(sessionFile);
                
                if (prepareResponse.ok && prepareResponse.session_id) {
                    this.preparationSessions.push(prepareResponse.session_id);
                    console.log(`✅ Session ${chunk + 1} préparée: ${prepareResponse.session_id}`);
                } else {
                    console.error(`❌ Échec préparation session ${chunk + 1}`);
                    throw new Error(`Erreur préparation session ${chunk + 1}`);
                }
                
                // Petit délai entre les préparations
                await this.delay(100);
                
            } catch (error) {
                console.error(`❌ Erreur préparation session ${chunk + 1}:`, error);
                throw error;
            }
        }
        
        this.isPreparationPhase = false;
        console.log(`✅ Phase 1 terminée: ${this.preparationSessions.length} sessions préparées`);
    }
    
    // Phase 2: Analyse et demande de confirmation
    private async phase2_AnalysisAndConfirmation(): Promise<void> {
        this.isAnalysisPhase = true;
        this.optimizedCurrentStep = 'analyze';
        this.optimizedMessage = 'Phase 2: Analyse des imports disponibles...';
        
        console.log(`🔍 Phase 2: Analyse des imports disponibles`);
        
        try {
            // Récupérer la liste des imports de l'utilisateur
            const userImports = await this.getUserImportsPromise();

            if (userImports.ok && userImports.imports) {
                // Ne retenir QUE les sessions que l'on vient de préparer : le registre contient
                // aussi les sessions restées en attente d'imports antérieurs, qui n'ont rien à
                // voir avec le fichier courant et fausseraient tous les compteurs.
                const prepared = userImports.imports.filter(imp => this.preparationSessions.includes(imp.session_id));
                this.availableImports = await this.describePendingImports(prepared);
                this.totalProcessingSessions = this.availableImports.length;

                console.log(`📋 ${this.availableImports.length} sessions préparées:`,
                    this.availableImports.map(i => ({ session_id: i.session.session_id, rows: i.rowCount }))
                );

                // Demander confirmation à l'utilisateur
                this.userConfirmationPending = true;
                this.hasExistingImports = false;  // ce sont de NOUVEAUX imports
                this.isAnalysisPhase = false;
                this.isOptimizedImporting = false;  // pause pendant la confirmation
                this.existingImportsMessage = `${this.availableImports.length} session(s) prête(s) — ${this.pendingRowsTotal} ligne(s) à importer.`;
                this.optimizedMessage = this.existingImportsMessage;

            } else {
                throw new Error('Erreur lors de la récupération des imports utilisateur');
            }

        } catch (error) {
            console.error('❌ Erreur phase analyse:', error);
            throw error;
        }
    }
    
    // Méthodes de confirmation utilisateur
    confirmProcessing(): void {
        if (!this.userConfirmationPending || this.availableImports.length === 0) {
            this.uploadError = 'Aucune session à traiter ou confirmation déjà donnée';
            return;
        }
        
        // 🔧 VALIDATION DU GROUP_ID avant traitement
        if (!this.selectedGroupId) {
            this.uploadError = 'Erreur: group_id non défini. Impossible de traiter les imports.';
            console.error('❌ selectedGroupId manquant lors de la reprise d\'import');
            return;
        }
        
        this.userConfirmationPending = false;
        this.hasExistingImports = false;
        this.existingImportsMessage = '';
        this.isOptimizedImporting = true;  // reprend la progression
        
        console.log(`✅ Traitement confirmé avec group_id: ${this.selectedGroupId}`);
        
        // Démarrer le traitement (Phase 3)
        this.phase3_ProcessAllSessions();
    }
    
    cancelProcessing(): void {
        this.userConfirmationPending = false;
        this.hasExistingImports = false;
        this.existingImportsMessage = '';
        
        if (this.preparationSessions.length > 0) {
            // Cas d'un nouvel import en cours - nettoyer les sessions préparées
            this.isOptimizedImporting = false;
            this.optimizedMessage = 'Import annulé par l\'utilisateur';
            this.cleanupAllPrepareSessions();
        } else {
            // Cas d'imports existants - simplement reset l'état
            this.availableImports = [];
            this.totalProcessingSessions = 0;
        }
    }
    
    // Phase 3: Traitement de toutes les sessions
    private async phase3_ProcessAllSessions(): Promise<void> {
        this.isProcessingPhase = true;
        this.currentProcessingSession = 0;
        this.unfinishedSessions = [];
        this.totalProcessingSessions = this.availableImports.length;

        // Les compteurs de progression sont (re)calculés ici et non en phase 1 : lors d'une
        // reprise d'import, la phase 1 n'est pas jouée et ils resteraient à 0 — la barre
        // affichait alors "N / 0 lignes (∞%)".
        this.optimizedCurrentRow = 0;
        this.optimizedTotalRows = this.pendingRowsTotal;
        if (this.totalChunks === 0) this.totalChunks = this.availableImports.length;
        if (this.importStartTime === 0) this.importStartTime = Date.now();

        console.log(`⚙️ Phase 3: Traitement de ${this.availableImports.length} sessions (${this.optimizedTotalRows} lignes)`);

        for (const info of this.availableImports) {
            this.currentProcessingSession++;

            try {
                await this.processSessionComplete(info, this.currentProcessingSession);
                await this.delay(200);

            } catch (error) {
                console.error(`❌ Erreur traitement session ${info.session.session_id}:`, error);
                this.unfinishedSessions.push(info.session.session_id);
                this.accumulatedResults.push(this.createErrorResponseForSession(
                    info.session.session_id,
                    this.currentProcessingSession,
                    info.rowCount,
                    error
                ));
            }
        }

        this.isProcessingPhase = false;
        this.consolidateOptimizedResults();
    }

    private newSessionStats(): SessionStats {
        return { created: 0, updated: 0, unknown: 0, failed: 0, recalcOk: 0, recalcKo: 0, errors: [] };
    }

    // Traitement complet d'une session
    private async processSessionComplete(info: PendingImportInfo, sessionNumber: number): Promise<void> {
        const sessionId = info.session.session_id;
        this.optimizedCurrentStep = 'process';
        this.optimizedMessage = `Phase 3: Session ${sessionNumber}/${this.totalProcessingSessions} - ${sessionId}`;

        // 3.1 - Récupérer la liste des lignes à importer
        const rowsList = await this.getSessionRowsPromise(sessionId);
        const rows = rowsList.ok && rowsList.rows ? rowsList.rows : [];

        if (rows.length === 0) {
            // Session vide : elle n'a plus rien à apporter, on la nettoie au lieu de la laisser
            // traîner dans le registre où elle réapparaîtrait à chaque chargement de la page.
            console.log(`⏭️ Session ${sessionId}: aucune ligne à traiter, nettoyage`);
            try {
                await this.cleanupBatImportPromise(sessionId, this.resolveGroupIdFor(info));
            } catch (error) {
                console.error(`❌ Nettoyage impossible pour la session vide ${sessionId}:`, error);
                this.unfinishedSessions.push(sessionId);
            }
            this.accumulatedResults.push(this.createResponseFromSession(sessionId, 0, sessionNumber, this.newSessionStats()));
            return;
        }

        // 🔧 RÉCUPÉRER LE GROUP_ID depuis les données d'import si pas encore défini
        if (!this.selectedGroupId && rowsList.group_id) {
            this.selectionnerParc(rowsList.group_id);
            console.log(`📍 Group ID récupéré depuis import existant: ${rowsList.group_id}`);
        }

        const totalRows = rows.length;
        console.log(`📋 Session ${sessionId}: ${totalRows} lignes à traiter`);

        // Les lignes réellement présentes peuvent différer du décompte fait à l'affichage
        // (import repris entre-temps) : réajuster le total pour que la barre reste honnête.
        this.optimizedTotalRows += totalRows - info.rowCount;
        info.rowCount = totalRows;

        // 3.2 - Pour chaque ligne: traiter + recalculer + supprimer si succès (PARALLÉLISÉ avec BackendRequestManager)
        const stats = this.newSessionStats();
        for (const row of rows) {
            // Pas d'await - laisser BackendRequestManager gérer la parallélisation
            this.processRowComplete(sessionId, row.row_index, sessionNumber, stats)
                .catch(error => {
                    console.error(`❌ Erreur ligne ${row.row_index}:`, error);
                    stats.failed++;
                    this.immediateRemovals.skipped++;
                });
        }

        // Attendre que toutes les requêtes soient terminées via BackendRequestManager
        await this.backendRequestManager.waitForAllRequestsToComplete();
        console.log(`✅ Toutes les lignes de la session ${sessionNumber} ont été traitées avec BackendRequestManager`);
        // 3.3 - Vérifier s'il reste des lignes et faire le cleanup si vide
        await this.checkAndCleanupSession(sessionId, sessionNumber);

        // Créer la réponse pour cette session
        this.accumulatedResults.push(this.createResponseFromSession(sessionId, totalRows, sessionNumber, stats));
    }

    private async processRowComplete(sessionId: string, rowIndex: number, sessionNumber: number, stats: SessionStats): Promise<void> {
        // NE PAS incrémenter optimizedCurrentRow ici - le faire à la fin !
        let processSuccess = false;
        let recalcSuccess = false;

        try {
            // 3.2.1 - processBatEntity
            const processResult = await new Promise<any>((resolve, reject) => {
                this.batService.processBatEntity(sessionId, this.selectedGroupId!, rowIndex).subscribe({
                    next: resolve,
                    error: reject
                });
            });

            if (processResult.ok && processResult.status === 'success' && processResult.building_id?.length > 0) {
                processSuccess = true;

                // Type d'opération réellement effectué par le backend ('created' | 'updated').
                // Il ne doit JAMAIS être estimé : c'est un indicateur affiché à l'utilisateur.
                if (processResult.operation_type === 'created') stats.created++;
                else if (processResult.operation_type === 'updated') stats.updated++;
                else stats.unknown++;

                // 3.2.2 - calculateAllKinds pour tous les building_id
                let allRecalcSuccess = true;

                for (const buildingId of processResult.building_id) {
                    this.immediateRecalculations.total++;

                    try {
                        const calcResult = await new Promise<any>((resolve, reject) => {
                            this.batService.calculateAllKinds(this.selectedGroupId!, buildingId).subscribe({
                                next: resolve,
                                error: reject
                            });
                        });
                        
                        if (calcResult.status === 'success' || calcResult.status === 'partial_success') {
                            this.immediateRecalculations.success++;
                            stats.recalcOk++;
                        } else {
                            this.immediateRecalculations.errors++;
                            stats.recalcKo++;

                            // Tenter d'extraire les erreurs détaillées (structure attendue: failed_kinds[i].error)
                            const failedKinds = calcResult.failed_kinds || (calcResult as any).failedKinds || null;

                            if (Array.isArray(failedKinds) && failedKinds.length > 0) {
                                for (const fk of failedKinds) {
                                    const errMsg = fk && (fk.error || fk.message || fk.detail) ? (fk.error || fk.message || fk.detail) : JSON.stringify(fk);
                                    this.recalculationErrorDetails.push({
                                        sessionId: sessionId,
                                        rowIndex: rowIndex,
                                        buildingId: buildingId,
                                        message: `Échec recalcul: ${errMsg}`,
                                        stage: 'calculateAllKinds'
                                    });
                                }
                            } else if (Array.isArray(calcResult.errors) && calcResult.errors.length > 0) {
                                // Autre forme possible d'erreurs retournées
                                for (const e of calcResult.errors) {
                                    const msg = typeof e === 'string' ? e : (e?.message || JSON.stringify(e));
                                    this.recalculationErrorDetails.push({
                                        sessionId: sessionId,
                                        rowIndex: rowIndex,
                                        buildingId: buildingId,
                                        message: `Échec recalcul: ${msg}`,
                                        stage: 'calculateAllKinds'
                                    });
                                }
                            } else {
                                // Fallback générique si aucune info détaillée
                                this.recalculationErrorDetails.push({
                                    sessionId: sessionId,
                                    rowIndex: rowIndex,
                                    buildingId: buildingId,
                                    message: `Échec recalcul (status: ${calcResult.status})`,
                                    stage: 'calculateAllKinds'
                                });
                            }

                            allRecalcSuccess = false;
                        }
                        
                    } catch {
                        this.immediateRecalculations.errors++;
                        stats.recalcKo++;
                        this.recalculationErrorDetails.push({
                            sessionId: sessionId,
                            rowIndex: rowIndex,
                            buildingId: buildingId,
                            message: 'Exception pendant calculateAllKinds',
                            stage: 'calculateAllKinds'
                        });
                        allRecalcSuccess = false;
                    }
                }

                recalcSuccess = allRecalcSuccess;

                // 3.2.3 - Supprimer la ligne si tout a réussi
                if (processSuccess && recalcSuccess) {
                    await this.removeProcessedLine(sessionId, rowIndex, sessionNumber);
                } else {
                    this.immediateRemovals.skipped++;
                    console.log(`⏭️ Ligne ${rowIndex} non supprimée: process=${processSuccess}, recalc=${recalcSuccess}`);
                }
            } else {
                // La ligne n'a pas été écrite en base : c'est un échec d'import, pas un simple
                // "ignoré". Le message d'erreur métier du backend est remonté à l'utilisateur.
                stats.failed++;
                this.immediateRemovals.skipped++;
                const reason = processResult?.message || `statut ${processResult?.status ?? 'inconnu'}`;
                stats.errors.push(`Ligne ${rowIndex} : ${reason}`);
                this.recalculationErrorDetails.push({
                    sessionId: sessionId,
                    rowIndex: rowIndex,
                    message: reason,
                    stage: 'processBatEntity'
                });
            }

        } catch (error) {
            console.warn(`Erreur ligne ${rowIndex}:`, error);
            stats.failed++;
            this.immediateRemovals.skipped++;
            const message = this.getErrorMessage(error);
            stats.errors.push(`Ligne ${rowIndex} : ${message}`);
            // Enregistrer erreur générale de traitement pour affichage
            this.recalculationErrorDetails.push({
                sessionId: sessionId,
                rowIndex: rowIndex,
                message: message,
                stage: 'processBatEntity'
            });
        } finally {
            // ✅ Incrémenter seulement à la fin, quand la ligne est réellement traitée
            this.optimizedCurrentRow++;
            this.optimizedProgress = this.optimizedTotalRows > 0
                ? Math.min(100, (this.optimizedCurrentRow / this.optimizedTotalRows) * 100)
                : 0;
            this.optimizedMessage = `Session ${sessionNumber}: ${this.optimizedCurrentRow} ligne(s) traitée(s) sur ${this.optimizedTotalRows}`;
        }
    }
    
    private async checkAndCleanupSession(sessionId: string, sessionNumber: number): Promise<void> {
        this.optimizedCurrentStep = 'verify';
        this.optimizedMessage = `Session ${sessionNumber}: Vérification avant nettoyage...`;
        
        const remainingCount = await this.checkRemainingRecords(sessionId, sessionNumber);
        
        if (remainingCount === 0) {
            this.optimizedCurrentStep = 'cleanup';
            this.optimizedMessage = `Session ${sessionNumber}: Nettoyage...`;

            try {
                await this.cleanupBatImportPromise(sessionId);
                console.log(`🧹 Session ${sessionNumber} nettoyée avec succès`);
            } catch (error) {
                console.error(`❌ Erreur nettoyage session ${sessionNumber}:`, error);
                this.unfinishedSessions.push(sessionId);
            }
        } else {
            // La session reste en base avec ses lignes en échec : elle réapparaîtra dans
            // « imports en attente », où l'utilisateur pourra la reprendre ou la supprimer.
            console.warn(`⚠️ Session ${sessionNumber}: ${remainingCount} lignes restantes, nettoyage différé`);
            this.unfinishedSessions.push(sessionId);
        }
    }
    
    // Méthodes utilitaires pour les promises
    private getUserImportsPromise(): Promise<BatListUserImportsResponse> {
        return new Promise((resolve, reject) => {
            this.batService.listUserImports().subscribe({
                next: resolve,
                error: reject
            });
        });
    }
    
    private getSessionRowsPromise(sessionId: string): Promise<BatListImportRowsResponse> {
        return new Promise((resolve, reject) => {
            this.batService.listImportRows(sessionId).subscribe({
                next: resolve,
                error: reject
            });
        });
    }
    
    /**
     * Construit le bilan d'UNE session à partir de ses propres compteurs.
     * `created`/`updated` proviennent du champ `operation_type` renvoyé par le backend pour
     * chaque ligne — ils ne sont jamais estimés.
     */
    private createResponseFromSession(filename: string, totalRows: number, sessionNumber: number, stats: SessionStats): BatExcelUploadResponse {
        const successCount = stats.created + stats.updated + stats.unknown;
        const errorCount = Math.max(0, totalRows - successCount);
        return {
            filename: filename,
            total_rows: totalRows,
            success_count: successCount,
            error_count: errorCount,
            operations: {
                created: stats.created,
                updated: stats.updated
            },
            buildings_to_recalculate: [],
            uncalculated: [],
            columns_found: this.fileInfo?.columns ?? [],
            processing_method: 'new_workflow',
            recalculation: {
                mode: 'immediate',
                buildings_count: stats.recalcOk,
                message: `Session ${sessionNumber}: ${stats.recalcOk} recalcul(s) réussi(s)${stats.recalcKo > 0 ? `, ${stats.recalcKo} en échec` : ''}`
            },
            success_rate: totalRows > 0 ? (successCount / totalRows) * 100 : 0,
            status_message: `Session ${sessionNumber}: ${successCount}/${totalRows} ligne(s) importée(s)`,
            errors: stats.errors
        };
    }
    
    private async cleanupAllPrepareSessions(): Promise<void> {
        console.log(`🧹 Nettoyage de ${this.preparationSessions.length} sessions préparées...`);
        
        for (const sessionId of this.preparationSessions) {
            try {
                await this.cleanupBatImportPromise(sessionId);
            } catch (error) {
                console.error(`❌ Erreur nettoyage session ${sessionId}:`, error);
            }
        }
        
        this.preparationSessions = [];
    }









    private cleanupBatImportPromise(sessionId: string, groupId?: number | null): Promise<void> {
        const targetGroupId = groupId ?? this.selectedGroupId;
        if (!targetGroupId) {
            return Promise.reject(new Error('Aucun groupe autorisé disponible pour le nettoyage'));
        }
        return new Promise((resolve, reject) => {
            this.batService.cleanupBatImport(sessionId, targetGroupId).subscribe({
                next: () => resolve(),
                error: reject
            });
        });
    }



    private createErrorResponseForSession(sessionId: string, sessionNumber: number, rowsCount: number, error: any): BatExcelUploadResponse {
        return {
            filename: sessionId,
            total_rows: rowsCount,
            success_count: 0,
            error_count: rowsCount,
            operations: { created: 0, updated: 0 },
            buildings_to_recalculate: [],
            uncalculated: [],
            columns_found: [],
            processing_method: 'optimized_error',
            recalculation: { mode: 'none', buildings_count: 0, message: 'Erreur session' },
            success_rate: 0,
            status_message: `Session ${sessionNumber} en échec`,
            errors: [`Session ${sessionId} : ${this.getErrorMessage(error)}`]
        };
    }

    consolidateOptimizedResults(): void {
        if (this.accumulatedResults.length === 0) {
            this.uploadError = 'Aucun résultat à consolider';
            this.isOptimizedImporting = false;
            return;
        }
        
        let totalRows = 0;
        let successCount = 0;
        let errorCount = 0;
        let createdCount = 0;
        let updatedCount = 0;
        const errors: string[] = [];

        this.accumulatedResults.forEach(result => {
            totalRows += result.total_rows;
            successCount += result.success_count;
            errorCount += result.error_count;
            createdCount += result.operations.created;
            updatedCount += result.operations.updated;
            if (result.errors?.length) errors.push(...result.errors);
        });

        const recalcMessage = `${this.immediateRecalculations.success}/${this.immediateRecalculations.total} recalcul(s) réussi(s)` +
            ` — ${this.immediateRemovals.success}/${this.immediateRemovals.total} ligne(s) temporaire(s) supprimée(s)`;

        this.uploadResult = {
            filename: this.selectedFile?.name ?? 'Reprise d\'imports existants',
            total_rows: totalRows,
            success_count: successCount,
            error_count: errorCount,
            operations: { created: createdCount, updated: updatedCount },
            buildings_to_recalculate: [],
            uncalculated: [],
            columns_found: this.fileInfo?.columns ?? [],
            processing_method: 'new_workflow',
            recalculation: {
                mode: 'immediate',
                buildings_count: this.immediateRecalculations.success,
                message: recalcMessage
            },
            success_rate: totalRows > 0 ? (successCount / totalRows) * 100 : 0,
            status_message: errorCount > 0
                ? `${successCount}/${totalRows} ligne(s) importée(s), ${errorCount} en échec`
                : `${successCount}/${totalRows} ligne(s) importée(s)`,
            errors: errors
        };

        // Afficher les résultats de recalcul si des recalculs ont eu lieu ou s'il y a des erreurs
        this.showRecalculationResults = (this.immediateRecalculations.total > 0 || this.recalculationErrorDetails.length > 0);
        this.finishImportProcess(this.uploadResult);
    }

    /** Vrai si le bilan final comporte au moins un échec — pilote l'affichage du bandeau. */
    get importHasErrors(): boolean {
        return !!this.uploadResult && (this.uploadResult.error_count > 0 || this.unfinishedSessions.length > 0);
    }

    clearResults(): void {
        this.uploadResult = null;
        this.uploadError = '';
        this.isOptimizedImporting = false;
        this.isUploading = false; // Compatibilité template
        this.processingMessage = '';
        this.optimizedProgress = 0;
        this.optimizedCurrentRow = 0;
        this.optimizedTotalRows = 0;
        this.optimizedCurrentSession = 0;
        this.optimizedCurrentStep = '';
        this.optimizedMessage = '';
        this.totalChunks = 0;
        this.accumulatedResults = [];
        this.immediateRecalculations = { total: 0, success: 0, errors: 0, current: 0 };
        this.immediateRemovals = { total: 0, success: 0, errors: 0, skipped: 0 };
        this.remainingRecords = { beforeCleanup: 0, afterProcessing: 0, shouldHaveZero: false };
        this.preparationSessions = [];
        this.isPreparationPhase = false;
        this.isAnalysisPhase = false;
        this.isProcessingPhase = false;
        this.userConfirmationPending = false;
        this.availableImports = [];
        this.currentProcessingSession = 0;
        this.totalProcessingSessions = 0;
        this.hasExistingImports = false;
        this.isCheckingExistingImports = false;
        this.existingImportsMessage = '';
        this.importStartTime = 0;
        this.unfinishedSessions = [];
        this.isDeletingSessions = false;
        // Reset compatibilité template
        this.buildingsToRecalculate = [];
        this.isRecalculating = false;
        this.recalculationProgress = 0;
        this.recalculationCurrent = 0;
        this.recalculationTotal = 0;
        this.recalculationMessage = '';
        this.recalculationSuccess = 0;
        this.recalculationErrors = 0;
        this.showRecalculationResults = false;
        this.recalculationErrorDetails = [];
        // NE PAS effacer les infos du fichier lors du démarrage d'un import !
        // this.clearFileSelection();
    }

    finishImportProcess(response: BatExcelUploadResponse): void {
        this.isOptimizedImporting = false;
        this.isUploading = false; // Compatibilité template
        this.optimizedProgress = 100;
        this.processingMessage = response.error_count > 0
            ? `Import terminé avec ${response.error_count} ligne(s) en échec`
            : 'Import terminé avec succès';

        if (this.importStartTime > 0) {
            const totalTime = (Date.now() - this.importStartTime) / 1000;
            console.log(`⏱️ Import terminé en ${totalTime.toFixed(1)}s`);
        }
    }

    handleImportError(error: any): void {
        this.isOptimizedImporting = false;
        this.optimizedProgress = 0;
        this.optimizedMessage = '';
        this.uploadError = this.getErrorMessage(error);
        
        this.optimizedCurrentRow = 0;
        this.optimizedTotalRows = 0;
        this.optimizedCurrentSession = 0;
        this.totalChunks = 0;
        this.immediateRecalculations = { total: 0, success: 0, errors: 0, current: 0 };
        this.immediateRemovals = { total: 0, success: 0, errors: 0, skipped: 0 };
        this.remainingRecords = { beforeCleanup: 0, afterProcessing: 0, shouldHaveZero: false };
        this.preparationSessions = [];
        this.isPreparationPhase = false;
        this.isAnalysisPhase = false;
        this.isProcessingPhase = false;
        this.userConfirmationPending = false;
        this.availableImports = [];
        this.currentProcessingSession = 0;
        this.totalProcessingSessions = 0;
        this.hasExistingImports = false;
        this.isCheckingExistingImports = false;
        this.existingImportsMessage = '';
        this.importStartTime = 0;
        this.isDeletingSessions = false;
    }

    getSelectedGroupName(): string {
        const group = this.selecteurParc?.groups.find(g => g.id === this.selectedGroupId);
        return group ? group.name : 'Aucun groupe sélectionné';
    }



    getUploadSummary(): string {
        return this.uploadResult ? this.batService.getImportSummaryMessage(this.uploadResult) : '';
    }



    private getErrorMessage(error: any): string {
        if (error?.error?.error) {
            return error.error.error;
        } else if (error?.message) {
            return error.message;
        } else if (typeof error === 'string') {
            return error;
        } else {
            return 'Erreur inconnue';
        }
    }



    private async checkRemainingRecords(sessionId: string, sessionNumber: number): Promise<number> {
        try {
            const rowsResponse = await new Promise<BatListImportRowsResponse>((resolve, reject) => {
                this.batService.listImportRows(sessionId).subscribe({
                    next: resolve,
                    error: reject
                });
            });
            
            if (rowsResponse.ok) {
                const remainingCount = rowsResponse.rows ? rowsResponse.rows.length : 0;
                this.remainingRecords.beforeCleanup = remainingCount;
                this.remainingRecords.afterProcessing = remainingCount;
                
                if (remainingCount === 0) {
                    this.remainingRecords.shouldHaveZero = true;
                    console.log(`✅ Session ${sessionNumber}: Aucun enregistrement restant - nettoyage optimal`);
                } else {
                    this.remainingRecords.shouldHaveZero = false;
                    console.warn(`⚠️ Session ${sessionNumber}: ${remainingCount} enregistrements restants avant nettoyage`);
                    
                    // Log détaillé des enregistrements restants
                    if (rowsResponse.rows && rowsResponse.rows.length > 0) {
                        console.log('📋 Enregistrements restants:', {
                            session_id: sessionId,
                            count: remainingCount,
                            sample: rowsResponse.rows.slice(0, 3).map((row: any) => ({
                                row_index: row.row_index,
                                data_preview: JSON.stringify(row.data || row.row_data || {}).substring(0, 100)
                            }))
                        });
                    }
                }
                
                return remainingCount;
            } else {
                console.error(`❌ Erreur vérification session ${sessionNumber}: Réponse non-ok`);
                return -1; // Erreur de vérification
            }
        } catch (error) {
            console.error(`❌ Exception vérification session ${sessionNumber}:`, error);
            return -1; // Erreur de vérification
        }
    }

    /** Retourne vrai si la ligne temporaire a bien été supprimée. */
    private async removeProcessedLine(sessionId: string, rowIndex: number, sessionNumber: number): Promise<boolean> {
        this.immediateRemovals.total++;

        try {
            const removeResult = await new Promise<BatRemoveEntityResponse>((resolve, reject) => {
                this.batService.removeBatEntity(sessionId, this.selectedGroupId!, rowIndex).subscribe({
                    next: resolve,
                    error: reject
                });
            });

            if (removeResult.ok && removeResult.status === 'deleted') {
                this.immediateRemovals.success++;
                console.log(`✅ Ligne ${rowIndex} supprimée avec succès de la session ${sessionNumber}`);
                return true;
            }
            this.immediateRemovals.errors++;
            console.warn(`⚠️ Échec suppression ligne ${rowIndex}:`, removeResult.message || 'Statut non-deleted');
            return false;
        } catch (error) {
            this.immediateRemovals.errors++;
            console.error(`❌ Erreur suppression ligne ${rowIndex}:`, error);
            return false;
        }
    }

    getWorkflowPhase(): string {
        if (this.isCheckingExistingImports) return 'checking';
        if (this.hasExistingImports && this.userConfirmationPending) return 'existing-confirmation';
        if (this.isPreparationPhase) return 'preparation';
        if (this.isAnalysisPhase) return 'analysis';
        if (this.userConfirmationPending) return 'confirmation';
        if (this.isProcessingPhase) return 'processing';
        return 'idle';
    }

    getActiveStep(): 1 | 2 | 3 {
        if (this.isOptimizedImporting && this.isProcessingPhase) return 3;
        const phase = this.getWorkflowPhase();
        if (phase === 'idle') return 1;
        return 2; // checking, existing-confirmation, preparation, analysis, confirmation
    }
    
    startNewImport(): void {
        // Ignorer les imports existants et permettre un nouveau workflow
        this.hasExistingImports = false;
        this.userConfirmationPending = false;
        this.existingImportsMessage = '';
        this.availableImports = [];
        this.totalProcessingSessions = 0;
        
        // Reset l'état pour permettre la sélection d'un nouveau fichier
        this.clearResults();
    }
    
    getImportsSummary(): string {
        if (!this.availableImports || this.availableImports.length === 0) {
            return 'Aucune session disponible';
        }

        return `${this.availableImports.length} session(s) — ${this.pendingRowsTotal} ligne(s) à traiter`;
    }

    /** Recharge la liste des sessions en attente (après un import laissé incomplet). */
    reloadPendingSessions(): void {
        this.clearResults();
        this.checkForExistingImports();
    }
    
    getProcessingProgress(): string {
        if (!this.isProcessingPhase) return '';
        
        return `Session ${this.currentProcessingSession}/${this.totalProcessingSessions}`;
    }

    // Création de fichiers Excel découpés
    private async createOptimizedChunkFile(startRow: number, endRow: number, sessionNumber: number): Promise<File> {
        console.log(`📁 Création fichier pour session ${sessionNumber} (lignes ${startRow}-${endRow})`);
        
        // Charger XLSX dynamiquement si besoin  
        let XLSX: any;
        if (!(window as any).XLSX) {
            console.log('📦 Import dynamique de XLSX pour découpage');
            // @ts-ignore - Import dynamique de XLSX
            const XLSXModule = await import('xlsx');
            XLSX = XLSXModule.default || XLSXModule;
            (window as any).XLSX = XLSX;
        } else {
            console.log('♻️ Utilisation de XLSX en cache pour découpage');
            XLSX = (window as any).XLSX;
        }

        // Relire le fichier original
        const fileBuffer = await this.selectedFile!.arrayBuffer();
        const workbook = XLSX.read(fileBuffer, { type: 'array' });
        const worksheet = workbook.Sheets[this.selectedSheetName || workbook.SheetNames[0]];
        // Même borne qu'à la validation : le découpage relit le fichier, il est
        // exposé au même gonflement de plage déclarée.
        const data = this.lignesDeLaFeuille(XLSX, worksheet, this.nhead);

        // Extraire header + lignes spécifiques
        const headerRow = data.slice(this.nhead - 1, this.nhead)[0]; // Ligne d'en-tête
        const allDataRows = data.slice(this.nhead); // Toutes les données
        const sessionDataRows = allDataRows.slice(startRow, endRow); // Lignes pour cette session
        
        // Créer les données pour cette session et appliquer le mapping
        const rawSessionData = [headerRow, ...sessionDataRows];
        const sessionData = this.applyMappingToData(rawSessionData);
        
        console.log(`📋 Session ${sessionNumber}: ${sessionData.length} lignes (1 header + ${sessionDataRows.length} données)`);
        
        // Créer le workbook pour cette session
        const sessionWorkbook = XLSX.utils.book_new();
        const sessionWorksheet = XLSX.utils.aoa_to_sheet(sessionData);
        XLSX.utils.book_append_sheet(sessionWorkbook, sessionWorksheet, 'Data');
        
        // Générer le fichier
        const wbout = XLSX.write(sessionWorkbook, { bookType: 'xlsx', type: 'array' });
        const blob = new Blob([wbout], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
        
        // Nom de fichier pour cette session
        const originalName = this.selectedFile!.name.replace(/\.[^/.]+$/, '');
        const sessionFileName = `${originalName}_session_${sessionNumber}.xlsx`;
        
        return new File([blob], sessionFileName, { type: blob.type });
    }

    // Utilitaires Promise pour les appels backend
    private prepareBatImportPromise(file: File): Promise<any> {
        return new Promise((resolve, reject) => {
            this.batService.prepareBatImport(this.selectedGroupId!, file, this.nhead).subscribe({
                next: (response: any) => resolve(response),
                error: (error: any) => reject(error)
            });
        });
    }

    private delay(ms: number): Promise<void> {
        return new Promise(resolve => setTimeout(resolve, ms));
    }

    // Méthodes de compatibilité avec l'ancien template
    hasBuildingsToRecalculate(): boolean {
        return this.buildingsToRecalculate.length > 0;
    }

    startRecalculations(): void {
        // Dans le nouveau workflow, les recalculs sont automatiques
        console.log('Les recalculs sont automatiques dans le nouveau workflow');
    }

    cancelRecalculations(): void {
        this.isRecalculating = false;
        this.recalculationMessage = 'Recalculs annulés';
    }

    closeRecalculationResults(): void {
        this.showRecalculationResults = false;
    }

    retryRecalculations(): void {
        this.startRecalculations();
    }

    getProcessingSpeed(): number {
        if (this.importStartTime === 0 || this.optimizedCurrentRow === 0) return 0;
        const elapsed = (Date.now() - this.importStartTime) / 1000;
        return Math.round(this.optimizedCurrentRow / elapsed);
    }

    getEstimatedTimeRemaining(): string {
        const speed = this.getProcessingSpeed();
        if (speed === 0 || this.optimizedTotalRows === 0) return 'Calcul...';
        
        const remaining = this.optimizedTotalRows - this.optimizedCurrentRow;
        const seconds = Math.round(remaining / speed);
        
        if (seconds < 60) return `${seconds}s`;
        const minutes = Math.floor(seconds / 60);
        const remainingSeconds = seconds % 60;
        return `${minutes}m ${remainingSeconds}s`;
    }

    // ==================== MÉTHODES POUR L'EXPORT EXCEL ====================

    /**
     * Le modèle Excel décrit une seule méthode : le serveur refuse « toutes »
     * (`calculation_export`). L'ancienne option « Tous les types de calculs » ne
     * pouvait donc qu'échouer.
     */
    get exportPossible(): boolean {
        return this.selectedGroupId !== null && this.filterService.kind_id !== -1;
    }

    getExportSelectedKindName(): string {
        const kindId = this.filterService.kind_id;
        if (kindId === -1) {
            return 'Aucune méthode sélectionnée';
        }

        const kind = this.selecteurParc?.kinds.find(k => k.id === kindId);
        return kind ? kind.name : '';
    }

    downloadExcel(): void {
        const groupId = this.selectedGroupId;
        if (!groupId || !this.exportPossible) {
            this.exportError = 'Veuillez sélectionner un parc et une méthode';
            return;
        }

        this.isExporting = true;
        this.exportError = '';
        this.exportSuccess = '';

        // La méthode est figée à l'envoi : le message de succès doit décrire ce
        // fichier-ci, même si la sélection change pendant le téléchargement.
        const kindId = this.filterService.kind_id;
        const kindName = this.getExportSelectedKindName();
        const exportParams = {
            kind_id: kindId,
            group_id: groupId
        };

        console.log('🔽 Démarrage téléchargement Excel:', exportParams);

        this.excelService.downloadCalculationExport(exportParams).subscribe({
            next: (response) => {
                this.isExporting = false;

                this.exportSuccess = `✅ Export du type "${kindName}" téléchargé avec succès !`;

                // Effacer le message de succès après 5 secondes
                setTimeout(() => {
                    this.exportSuccess = '';
                }, 5000);
                
                console.log('✅ Téléchargement Excel terminé avec succès');
            },
            error: (error) => {
                this.isExporting = false;
                
                console.error('❌ Erreur téléchargement Excel:', error);
                
                if (error.error && typeof error.error === 'string') {
                    this.exportError = `Erreur: ${error.error}`;
                } else if (error.message) {
                    this.exportError = `Erreur: ${error.message}`;
                } else {
                    this.exportError = 'Erreur lors du téléchargement du fichier Excel';
                }
            }
        });
    }
}