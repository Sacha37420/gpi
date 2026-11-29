import { Component, OnInit, Input, Output, EventEmitter } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { FilterService, FiltrePrincipal, FiltreSecondaire } from '../filter_service';
import { GroupService } from '../../services/group_service';
import { KindService } from '../../services/kind_service';
import { BatService } from '../../services/bat_service';
import { BackendRequestManager } from '../backend-request-manager';
import { TableRecursiveCall } from '../recursive_call/table_recursive_call';
import { ExcelService } from '../../services/excel_service';
import { Group } from '../../components/groupEntities';
import { Kind } from '../../components/kindEntities';
import { ApplicationConfigService } from '@cadriciel/core';
import { RolesService } from '../../services/roles_service';

@Component({
    selector: 'app-group-kind-selector',
    standalone: true,
    imports: [CommonModule, FormsModule],
    templateUrl: './group-kind-selector.component.html',
    styleUrls: ['./group-kind-selector.component.scss']
})
export class GroupKindSelectorComponent implements OnInit {
    @Input() disableWithPot: boolean = false;

    // Désactive la sélection groupe/kind (ex. pendant un export en cours dans la page
    // consommatrice) : changer de groupe/kind y détruit les données affichées.
    @Input() controlsDisabled: boolean = false;

    // Options d'affichage : permettent aux pages qui n'exploitent que la
    // sélection kind/group (ex. formula-viewer) de masquer les blocs liés au
    // filtrage/export d'un parc de bâtiments, sans rien changer pour les
    // pages "consommatrices" existantes (défaut = comportement actuel).
    @Input() showBatCount: boolean = true;
    @Input() showPotMode: boolean = true;
    @Input() showFilters: boolean = true;
    @Input() showAdvancedFilters: boolean = true;
    @Input() showExport: boolean = true;

    groups: Group[] = [];
    /** Méthodes du parc sélectionné : ce que la liste déroulante propose. */
    kinds: Kind[] = [];
    /** Toutes les méthodes connues du serveur, avant filtrage par parc. */
    private allKinds: Kind[] = [];
    selectedGroupId: number = -1;
    selectedKindId: number = -1;

    // Flags pour tracking du chargement
    private groupsLoaded: boolean = false;
    private kindsLoaded: boolean = false;
    private readyEmitted: boolean = false;
    /** Une panne de chargement ne doit pas se lire comme « aucun parc ». */
    groupsLoadFailed: boolean = false;

    /** Chargement abouti et liste vide : l'utilisateur doit savoir pourquoi. */
    get noAccessibleGroup(): boolean {
        return this.groupsLoaded && !this.groupsLoadFailed && this.groups.length === 0;
    }

    // Données des colonnes pour les filtres
    datas: {inputs: {name: string, type: string, help: string|null}[], calculated_values: {name: string, type: string}[]} = {inputs: [], calculated_values: []};
    quickFilterOpen = false;
    advancedFilterOpen = false;
    checkboxStates: {[key: string]: boolean} = {};
    filterInputValues: {[filterName: string]: string} = {};
    numFilterInputs: {[name: string]: { min: string, max: string }} = {};
    readonly QUICK_FILTER_NAMES = ['Commune', 'Adresse', 'Nom \u00e9tablissement', 'Id_Site', 'Id_Batiment', 'Id_Section', "Etat d'utilisation", 'Usage'];

    get quickFields() {
        return this.datas.inputs.filter(inp =>
            this.QUICK_FILTER_NAMES.includes(inp.name) &&
            inp.type !== 'float' && inp.type !== 'int'
        ).sort((a, b) =>
            this.QUICK_FILTER_NAMES.indexOf(a.name) - this.QUICK_FILTER_NAMES.indexOf(b.name)
        );
    }

    get advancedFields() {
        return this.datas.inputs.filter(inp =>
            !this.QUICK_FILTER_NAMES.includes(inp.name) &&
            inp.type !== 'float' && inp.type !== 'int'
        );
    }

    numericFieldsList: {name: string, source: 'input' | 'calculated'}[] = [];

    get quickFilterCount(): number {
        const quickNames = this.quickFields.map(f => f.name);
        return this.filterService.filtrePrincipal.filter(f => quickNames.includes(f.filter_name)).length;
    }

    get advancedFilterCount(): number {
        const advancedNames = this.advancedFields.map(f => f.name);
        const advPrincipal = this.filterService.filtrePrincipal.filter(f => advancedNames.includes(f.filter_name)).length;
        return advPrincipal + this.filterService.filtreSecondaire.length;
    }

    private buildNumericFieldsList(): void {
        const fields: {name: string, source: 'input' | 'calculated'}[] = [];
        this.datas.inputs.forEach(inp => {
            if (inp.type === 'float' || inp.type === 'int') {
                fields.push({ name: inp.name, source: 'input' });
            }
        });
        this.datas.calculated_values.forEach(cv => {
            if (cv.type === 'float' || cv.type === 'int') {
                fields.push({ name: cv.name, source: 'calculated' });
            }
        });
        this.numericFieldsList = fields;
    }

    batCount: number | null = null;
    isLoadingCount = false;
    private countRequestId = 0;

    // Export données (CSV / XLSX / GeoJSON)
    exportOpen = false;
    isExportingCSV = false;
    isExportingXLSX = false;
    isExportingGeoJSON = false;
    exportProgress = { value: 0, text: '' };
    private tableRecursiveCall: TableRecursiveCall;

    // Export Excel avancé (modèle de calcul)
    isExportingAdvancedExcel = false;
    advancedExcelError = '';
    advancedExcelSuccess = false;

    // Génération des clés d'API
    isGeneratingApiKeys = false;
    /** Format de la génération en cours, pour n'animer que le bouton cliqué. */
    apiKeysFormat: 'csv' | 'xlsx' = 'csv';
    apiKeysError = '';
    apiKeysSuccess = false;

    // Option : afficher le bouton "Exporter le formulaire offline" dans le panneau Exporter
    @Input() showOfflineExport: boolean = false;

    // Option : afficher le bouton "Exporter toutes les fiches" dans le panneau Exporter.
    // La page consommatrice (ex. singularv2) récupère et rend elle-même chaque fiche à
    // l'export ; ce composant ne fait que déclencher l'action et refléter sa progression.
    // fichesExportEnabled ne dépend d'aucune analyse préalable : l'export fait son propre
    // travail de récupération fiche par fiche, il suffit qu'un parc/une méthode valides
    // soient sélectionnés.
    @Input() showFichesExport: boolean = false;
    @Input() fichesExportEnabled: boolean = false;
    @Input() isExportingFiches: boolean = false;
    @Input() fichesExportProgress: { value: number; text: string } = { value: 0, text: '' };

    // Événements émis quand la sélection change
    @Output() groupChanged = new EventEmitter<number>();
    @Output() kindChanged = new EventEmitter<number>();
    @Output() selectionReady = new EventEmitter<{groupId: number, kindId: number}>();
    @Output() filtersChanged = new EventEmitter<void>();
    @Output() offlineExportClick     = new EventEmitter<void>();
    @Output() offlineExportFreeClick = new EventEmitter<void>();
    @Output() exportFichesHtmlClick  = new EventEmitter<void>();
    @Output() exportFichesPdfClick   = new EventEmitter<void>();

    constructor(
        private groupService: GroupService,
        private kindService: KindService,
        public filterService: FilterService,
        private route: ActivatedRoute,
        private batService: BatService,
        public rolesService: RolesService,
        private backendRequestManager: BackendRequestManager,
        private excelService: ExcelService,
        private applicationConfigService: ApplicationConfigService,
    ) {
        this.tableRecursiveCall = new TableRecursiveCall(
            this.batService,
            this.filterService,
            this.backendRequestManager
        );
    }

    ngOnInit() {
        // Vérifier si des filtres sont présents dans l'URL
        this.applyFiltersFromUrl();
        this.loadGroupsAndKinds();
    }

    /**
     * Lit les paramètres d'URL et applique les filtres au FilterService
     * Format supporté:
     * - ?group_id=123&kind_id=456
     * - ?fp={"filter_name":"type","filter_value":["A","B"],"filter_type":"rem"}
     * - ?fs={"filter_name":"surface","min":100,"max":500}
     * - ?x=surface&y=consommation
     */
    private applyFiltersFromUrl(): void {
        this.route.queryParams.subscribe(params => {
            let urlHasFilters = false;

            // Appliquer group_id depuis l'URL
            if (params['group_id']) {
                const groupId = parseInt(params['group_id'], 10);
                if (!isNaN(groupId)) {
                    this.filterService.group_id = groupId;
                    urlHasFilters = true;
                }
            }

            // Appliquer kind_id depuis l'URL
            if (params['kind_id']) {
                const kindId = parseInt(params['kind_id'], 10);
                if (!isNaN(kindId)) {
                    this.filterService.kind_id = kindId;
                    urlHasFilters = true;
                }
            }

            // Appliquer filtres principaux depuis l'URL
            if (params['fp']) {
                try {
                    const fpData = JSON.parse(decodeURIComponent(params['fp']));
                    if (Array.isArray(fpData)) {
                        // Multiple filtres principaux
                        this.filterService.filtrePrincipal = fpData as FiltrePrincipal[];
                    } else {
                        // Un seul filtre principal
                        this.filterService.filtrePrincipal = [fpData as FiltrePrincipal];
                    }
                    urlHasFilters = true;
                    console.log('✅ Filtres principaux appliqués depuis URL:', this.filterService.filtrePrincipal);
                } catch (e) {
                    console.error('❌ Erreur lors du parsing des filtres principaux:', e);
                }
            }

            // Appliquer filtres secondaires depuis l'URL
            if (params['fs']) {
                try {
                    const fsData = JSON.parse(decodeURIComponent(params['fs']));
                    if (Array.isArray(fsData)) {
                        // Multiple filtres secondaires
                        this.filterService.filtreSecondaire = fsData as FiltreSecondaire[];
                    } else {
                        // Un seul filtre secondaire
                        this.filterService.filtreSecondaire = [fsData as FiltreSecondaire];
                    }
                    urlHasFilters = true;
                    console.log('✅ Filtres secondaires appliqués depuis URL:', this.filterService.filtreSecondaire);
                } catch (e) {
                    console.error('❌ Erreur lors du parsing des filtres secondaires:', e);
                }
            }

            // Appliquer les axes du graphique depuis l'URL
            if (params['x']) {
                this.filterService.selectedX = params['x'];
                urlHasFilters = true;
            }
            if (params['y']) {
                this.filterService.selectedY = params['y'];
                urlHasFilters = true;
            }

            // Marquer le service comme initialisé si des filtres ont été trouvés dans l'URL
            if (urlHasFilters) {
                this.filterService.markAsInitialized();
                console.log('✅ Filtres chargés depuis URL et appliqués au FilterService');
            }
        });
    }

    /**
     * Charge les listes de groupes et kinds depuis le backend
     * et restaure les valeurs sauvegardées si le service est déjà initialisé.
     *
     * Les deux réponses arrivent dans n'importe quel ordre : le filtrage des
     * méthodes attend d'avoir les deux (`syncKindsWithGroup`).
     */
    private loadGroupsAndKinds(): void {
        // Seuls les parcs dont l'utilisateur est membre, administrateur compris.
        this.groupService.getAccessibleGroups().subscribe({
            next: (data: Group[]) => {
                this.groups = data;
                this.groupsLoaded = true;
                this.setGroup(this.initialGroupId());
                this.syncKindsWithGroup();

                // Vérifier si les deux sont chargés pour émettre selectionReady
                this.checkIfReady();
            },
            error: (err: any) => {
                console.error('❌ Erreur lors du chargement des groupes:', err);
                this.groupsLoaded = true; // Marquer comme chargé même en cas d'erreur
                this.groupsLoadFailed = true;
                this.checkIfReady(); // Émettre quand même pour débloquer les composants
            }
        });

        // Charger les kinds
        this.kindService.getKindList().subscribe({
            next: (data: Kind[]) => {
                this.allKinds = data;
                this.kindsLoaded = true;
                this.syncKindsWithGroup();

                // Vérifier si les deux sont chargés pour émettre selectionReady
                this.checkIfReady();
            },
            error: (err: any) => {
                console.error('❌ Erreur lors du chargement des kinds:', err);
                this.kindsLoaded = true; // Marquer comme chargé même en cas d'erreur
                this.checkIfReady(); // Émettre quand même pour débloquer les composants
            }
        });
    }

    /**
     * Parc à sélectionner au chargement : celui de l'URL ou de la navigation
     * précédente s'il est accessible, sinon le premier de la liste. Un parc
     * retenu hors de la liste laisserait la page travailler sur un parc que le
     * sélecteur n'affiche pas, et que le serveur refuserait.
     */
    private initialGroupId(): number {
        const savedGroupId = this.filterService.group_id;
        if (savedGroupId !== -1
            && this.filterService.isFiltersInitialized()
            && this.groups.some(group => group.id === savedGroupId)) {
            return savedGroupId;
        }
        return this.groups.length > 0 ? this.groups[0].id : -1;
    }

    /**
     * Identifiants des méthodes attachées à un parc.
     *
     * `calculation` est une liste JSON en texte. Vide ou illisible, elle signifie
     * « toutes les méthodes » : c'est la convention du serveur
     * (`group_catalogue.kind_ids_du_groupe`), et s'en écarter ici masquerait des
     * méthodes que les calculs emploient réellement.
     */
    private kindIdsOfGroup(group: Group | undefined): number[] {
        if (!group?.calculation) return [];
        try {
            const parsed: unknown = JSON.parse(group.calculation);
            if (!Array.isArray(parsed)) return [];
            return parsed.map(value => Number(value)).filter(value => Number.isFinite(value));
        } catch {
            return [];
        }
    }

    /**
     * Ne propose que les méthodes du parc sélectionné, et abandonne une méthode
     * retenue qui n'en fait pas partie.
     */
    private syncKindsWithGroup(): void {
        const group = this.groups.find(candidate => candidate.id === this.selectedGroupId);
        const kindIds = this.kindIdsOfGroup(group);
        this.kinds = kindIds.length > 0
            ? this.allKinds.filter(kind => kindIds.includes(kind.id))
            : this.allKinds;

        // Tant qu'une des deux listes manque, la méthode retenue ne peut pas être jugée.
        if (!this.groupsLoaded || !this.kindsLoaded) return;

        const wantedKindId = this.readyEmitted ? Number(this.selectedKindId) : this.initialKindId();
        const isAvailable = wantedKindId === -1 || this.kinds.some(kind => kind.id === wantedKindId);
        this.setKind(isAvailable ? wantedKindId : -1);
    }

    /** Méthode à restaurer au chargement : celle de l'URL ou de la navigation précédente. */
    private initialKindId(): number {
        const savedKindId = this.filterService.kind_id;
        return savedKindId !== -1 && this.filterService.isFiltersInitialized() ? savedKindId : -1;
    }

    /**
     * Définit le groupe sélectionné et synchronise avec le FilterService
     */
    private setGroup(id: number): void {
        this.filterService.group_id = id;
        this.selectedGroupId = id;
        
        if (id !== -1) {
            this.filterService.markAsInitialized();
        }
    }

    /**
     * Définit le kind sélectionné et synchronise avec le FilterService
     */
    private setKind(id: number): void {
        this.filterService.kind_id = id;
        this.selectedKindId = id;
        
        if (id !== -1) {
            this.filterService.markAsInitialized();
        }
    }

    /**
     * Vérifie si les deux sélections sont prêtes et émet l'événement selectionReady
     * Émet une seule fois quand les deux listes (groupes et kinds) sont chargées
     */
    private checkIfReady(): void {
        // Vérifier que les deux listes sont chargées et qu'on n'a pas déjà émis
        if (this.groupsLoaded && this.kindsLoaded && !this.readyEmitted) {
            this.readyEmitted = true;
            
            console.log('✅ GroupKindSelector prêt:', {
                groupId: this.selectedGroupId,
                kindId: this.selectedKindId
            });
            
            // Émettre même si kind_id = -1 (tous les types)
            this.selectionReady.emit({
                groupId: this.selectedGroupId,
                kindId: this.selectedKindId
            });
            this.loadColumns();
            this.refreshBatCount();
        }
    }

    /**
     * Appelé quand l'utilisateur change le groupe via le dropdown
     */
    onGroupChange(event: Event): void {
        this.applyGroupChange(parseFloat((event.target as HTMLSelectElement).value));
    }

    /**
     * Impose un parc depuis la page hôte (ex. reprise d'un import en attente).
     * Un parc hors de la liste accessible est ignoré.
     */
    selectGroup(groupId: number): void {
        if (!this.groupsLoaded) {
            // Liste pas encore arrivée : `initialGroupId` retiendra ce choix s'il est accessible.
            this.filterService.group_id = groupId;
            this.filterService.markAsInitialized();
            return;
        }
        if (groupId === this.selectedGroupId || !this.groups.some(group => group.id === groupId)) {
            return;
        }
        this.applyGroupChange(groupId);
    }

    /**
     * Change de parc. Le `FilterService` est à jour avant toute émission, car les
     * pages rechargent leurs données en le lisant ; `kindChanged` ne part que si
     * la méthode retenue n'existait pas dans le nouveau parc.
     */
    private applyGroupChange(groupId: number): void {
        const previousKindId = Number(this.selectedKindId);
        this.setGroup(groupId);
        this.syncKindsWithGroup();
        this.groupChanged.emit(groupId);
        if (this.selectedKindId !== previousKindId) {
            this.kindChanged.emit(this.selectedKindId);
        }
        this.loadColumns();
        this.refreshBatCount();
    }

    /**
     * Appelé quand l'utilisateur change le kind via le dropdown
     */
    onKindChange(event: Event): void {
        const value = parseFloat((event.target as HTMLSelectElement).value);
        this.setKind(value);
        this.kindChanged.emit(value);
        this.loadColumns();
        this.refreshBatCount();
    }

    /**
     * Retourne le groupe actuellement sélectionné
     */
    get currentGroupId(): number {
        return this.selectedGroupId;
    }

    /**
     * Retourne le kind actuellement sélectionné
     */
    get currentKindId(): number {
        return this.selectedKindId;
    }

    // ── Gestion des filtres dans les accordéons ──────────────────────────────

    private loadColumns(): void {
        if (this.filterService.group_id === -1) return;
        this.kindService.getColumns(this.filterService.kind_id, this.filterService.group_id).subscribe((data: any) => {
            this.datas = data;
            if (this.datas && Array.isArray(this.datas.inputs)) {
                this.datas.inputs.forEach((inp: any) => {
                    if (!inp.type) inp.type = 'str';
                });
            }
            // Initialiser numFilterInputs pour les nouveaux champs num\u00e9riques
            this.buildNumericFieldsList();
            this.numericFieldsList.forEach(f => {
                if (!this.numFilterInputs[f.name]) {
                    this.numFilterInputs[f.name] = { min: '', max: '' };
                }
            });
            if (this.filterService.hasFilters()) {
                this.restoreFilterStates();
            } else {
                this.initializeFilterStates();
            }
        });
    }

    private initializeFilterStates(): void {
        if (!this.datas || !this.datas.inputs) return;
        this.datas.inputs.forEach((inp: any) => {
            if (inp.type === 'str') {
                if (this.filterInputValues[inp.name] === undefined) {
                    this.filterInputValues[inp.name] = '';
                }
            } else if (inp.type !== 'float' && inp.type !== 'int') {
                const values: string[] = inp.type.includes('\\') ? inp.type.split('\\') : inp.type.split('/');
                values.forEach((value: string) => {
                    const key = `${inp.name}_${value}`;
                    if (this.checkboxStates[key] === undefined) {
                        this.checkboxStates[key] = true;
                    }
                });
            }
        });
    }

    private restoreFilterStates(): void {
        this.filterInputValues = {};
        this.checkboxStates = {};
        this.filterService.filtrePrincipal.forEach((filter: any) => {
            if (filter.filter_type === 'search') {
                this.filterInputValues[filter.filter_name] = filter.filter_value[0] || '';
            }
        });
        if (!this.datas || !this.datas.inputs) return;
        this.datas.inputs.forEach((inp: any) => {
            if (inp.type !== 'float' && inp.type !== 'int' && inp.type !== 'str') {
                const values: string[] = inp.type.includes('\\') ? inp.type.split('\\') : inp.type.split('/');
                const activeFilter = this.filterService.filtrePrincipal.find(
                    (f: any) => f.filter_name === inp.name && f.filter_type === 'rem'
                );
                values.forEach((value: string) => {
                    const key = `${inp.name}_${value}`;
                    this.checkboxStates[key] = activeFilter ? !activeFilter.filter_value.includes(value) : true;
                });
            }
        });
        // Re-initialiser les cases non vues dans le service
        this.initializeFilterStates();
        // Synchroniser numFilterInputs depuis filtreSecondaire
        this.filterService.filtreSecondaire.forEach((fs: any) => {
            if (!this.numFilterInputs[fs.filter_name]) {
                this.numFilterInputs[fs.filter_name] = { min: '', max: '' };
            }
            this.numFilterInputs[fs.filter_name].min = String(fs.min);
            this.numFilterInputs[fs.filter_name].max = String(fs.max);
        });
    }

    getInputValue(filterName: string): string {
        return this.filterInputValues[filterName] || '';
    }

    getCheckboxState(filterName: string, value: string): boolean {
        const key = `${filterName}_${value}`;
        return this.checkboxStates[key] !== undefined ? this.checkboxStates[key] : true;
    }

    changeCheckInput(event: Event, val: string, name: string): void {
        const isChecked = (event.target as HTMLInputElement).checked;
        this.checkboxStates[`${name}_${val}`] = isChecked;
        if (isChecked) {
            this.filterService.removeFiltrePrincipal(name, val);
        } else {
            this.filterService.addFiltrePrincipal(name, val);
        }
        this.filterService.markAsInitialized();
        this.emitFiltersChanged();
    }

    changeStrInput(event: Event, name: string): void {
        const val = (event.target as HTMLInputElement).value;
        this.filterInputValues[name] = val;
        this.filterService.searchFiltrePrincipal(name, val);
        this.filterService.markAsInitialized();
        this.emitFiltersChanged();
    }

    invertSelection(name: string, type: string): void {
        const values: string[] = type.includes('\\') ? type.split('\\') : type.split('/');
        values.forEach((val: string) => {
            const key = `${name}_${val}`;
            const current = this.checkboxStates[key] !== undefined ? this.checkboxStates[key] : true;
            this.checkboxStates[key] = !current;
            if (this.checkboxStates[key]) {
                this.filterService.removeFiltrePrincipal(name, val);
            } else {
                this.filterService.addFiltrePrincipal(name, val);
            }
        });
        this.filterService.markAsInitialized();
        this.emitFiltersChanged();
    }

    onNumFilterChange(name: string): void {
        const minStr = this.numFilterInputs[name]?.min ?? '';
        const maxStr = this.numFilterInputs[name]?.max ?? '';
        const min = parseFloat(minStr);
        const max = parseFloat(maxStr);
        if (!isNaN(min) && !isNaN(max)) {
            this.filterService.addNumFilter(name, min, max);
        } else {
            this.filterService.removeNumFilter(name);
        }
        this.filterService.markAsInitialized();
        this.emitFiltersChanged();
    }

    hasNumFilter(name: string): boolean {
        return this.filterService.filtreSecondaire.some((fs: any) => fs.filter_name === name);
    }

    clearNumFilter(name: string): void {
        this.filterService.removeNumFilter(name);
        this.filterService.markAsInitialized();
        if (this.numFilterInputs[name]) {
            this.numFilterInputs[name] = { min: '', max: '' };
        }
        this.emitFiltersChanged();
    }

    onWithPotChange(): void {
        this.filterService.markAsInitialized();
        this.emitFiltersChanged();
    }

    onPotModeChange(mode: 'none' | 'with' | 'only'): void {
        this.filterService.with_pot = mode === 'with';
        this.filterService.pot_only = mode === 'only';
        this.filterService.markAsInitialized();
        this.emitFiltersChanged();
    }

    private emitFiltersChanged(): void {
        this.filtersChanged.emit();
        this.refreshBatCount();
    }

    refreshBatCount(): void {
        if (this.filterService.group_id === -1) {
            this.batCount = null;
            return;
        }
        this.isLoadingCount = true;
        const requestId = ++this.countRequestId;
        this.batService.getBatList(
            this.filterService.group_id,
            this.filterService.filtrePrincipal,
            this.filterService.filtreSecondaire,
            0, 100000,
            this.filterService.with_pot,
            this.filterService.pot_only
        ).subscribe({
            next: (res: { batiment_ids: number[] }) => {
                if (requestId !== this.countRequestId) return;
                this.batCount = res.batiment_ids.length;
                this.isLoadingCount = false;
            },
            error: () => {
                if (requestId !== this.countRequestId) return;
                this.batCount = null;
                this.isLoadingCount = false;
            }
        });
    }

    // ── Export ───────────────────────────────────────────────────────────────

    async exportCSV(): Promise<void> {
        this.isExportingCSV = true;
        this.exportProgress = { value: 0, text: 'Initialisation...' };
        try {
            await this.tableRecursiveCall.downloadCSV(this.exportProgress);
        } catch (err) {
            console.error('Erreur export CSV:', err);
            alert('Erreur lors de l\'export CSV.');
        } finally {
            this.isExportingCSV = false;
            this.exportProgress = { value: 0, text: '' };
        }
    }

    async exportXLSX(): Promise<void> {
        this.isExportingXLSX = true;
        this.exportProgress = { value: 0, text: 'Initialisation...' };
        try {
            await this.tableRecursiveCall.downloadXLSX(this.exportProgress);
        } catch (err) {
            console.error('Erreur export XLSX:', err);
            alert('Erreur lors de l\'export XLSX.');
        } finally {
            this.isExportingXLSX = false;
            this.exportProgress = { value: 0, text: '' };
        }
    }

    async exportGeoJSON(): Promise<void> {
        this.isExportingGeoJSON = true;
        this.exportProgress = { value: 0, text: 'Initialisation...' };
        try {
            await this.tableRecursiveCall.downloadGeoJSON(this.exportProgress);
        } catch (err) {
            console.error('Erreur export GeoJSON:', err);
            alert('Erreur lors de l\'export GeoJSON.');
        } finally {
            this.isExportingGeoJSON = false;
            this.exportProgress = { value: 0, text: '' };
        }
    }

    /**
     * Génère une clé par bâtiment du parc et télécharge le fichier des clés.
     * Le format est rendu par le backend (même colonnes en CSV et en Excel) :
     * une seule génération, donc un seul jeu de clés, quel que soit le bouton.
     */
    generateApiKeys(format: 'csv' | 'xlsx' = 'csv'): void {
        if (this.selectedGroupId === -1) return;
        this.isGeneratingApiKeys = true;
        this.apiKeysFormat = format;
        this.apiKeysError = '';
        this.apiKeysSuccess = false;

        const formData = new FormData();
        formData.append('group_id', String(this.selectedGroupId));
        formData.append('base_url', window.location.origin);
        formData.append('format', format);

        this.backendRequestManager.post<Blob>(
            this.applicationConfigService.getEndpointFor('/v1/batgenerateaccesskeys'),
            formData,
            { responseType: 'blob' as 'json' }
        ).subscribe({
            next: (blob: any) => {
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = `access_keys_group_${this.selectedGroupId}.${format}`;
                a.click();
                URL.revokeObjectURL(url);
                this.isGeneratingApiKeys = false;
                this.apiKeysSuccess = true;
                setTimeout(() => { this.apiKeysSuccess = false; }, 3000);
            },
            error: (err: any) => {
                this.isGeneratingApiKeys = false;
                this.apiKeysError = err?.error?.error || err?.message || 'Erreur lors de la génération des clés.';
            }
        });
    }

    exportAdvancedExcel(): void {
        if (this.selectedKindId === -1 || this.selectedGroupId === -1) return;
        this.isExportingAdvancedExcel = true;
        this.advancedExcelError = '';
        this.advancedExcelSuccess = false;
        this.excelService.downloadCalculationExport({
            group_id: this.selectedGroupId,
            kind_id: this.selectedKindId
        }).subscribe({
            next: () => {
                this.isExportingAdvancedExcel = false;
                this.advancedExcelSuccess = true;
                setTimeout(() => { this.advancedExcelSuccess = false; }, 3000);
            },
            error: (err: any) => {
                this.isExportingAdvancedExcel = false;
                this.advancedExcelError = err?.error?.error || err?.message || 'Erreur lors de l\'export.';
            }
        });
    }
}
