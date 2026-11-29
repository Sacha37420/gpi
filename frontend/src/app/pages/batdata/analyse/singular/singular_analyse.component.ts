import { Component, ElementRef, ViewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { AppFormComponent } from '@shared/app-form/app-form.component';
import { CadricielService } from '@cadriciel/core';
import { User } from '@cadriciel/core';
import { UserService } from '@cadriciel/core';
import { KindService, FiltrePrincipal, FiltreSecondaire } from '../../../../services/kind_service';
import { FilterService } from '../../../../shared/filter_service';
import { GroupService } from '../../../../services/group_service';
import { Group } from '../../../../components/groupEntities';
import { BackendRequestManager } from '../../../../shared/backend-request-manager';
import { BatService } from '../../../../services/bat_service';
import { MultiServiceManager } from '../../../../shared/recursive_call_manager';
import { BuildingApiService } from '../../../../services/building_api_service';
import { MapService } from '../../../../services/map_service';
import { GroupKindSelectorComponent } from '../../../../shared/group-kind-selector/group-kind-selector.component';

//@ts-ignore
import * as Plotly from 'plotly.js-dist-min';
import { Document, Packer, Paragraph, TextRun, Table, TableCell, TableRow, HeadingLevel, AlignmentType, WidthType, ImageRun, BorderStyle } from 'docx';
//@ts-ignore
import { saveAs } from 'file-saver';

@Component({
    standalone: true,
    imports: [CommonModule, FormsModule, GroupKindSelectorComponent],
    templateUrl: './singular_analyse.component.html',
    styleUrls: ['./singular_analyse.component.scss']
})
export class AnalyseComponent {
    @ViewChild('plotlyContainer', { static: false }) plotlyContainer!: ElementRef;
    
    constructor(
        private cadriciel: CadricielService,
        private user: UserService,
        private kindService: KindService,
        public filterService: FilterService,
        private groupService: GroupService,
        private backendRequestManager: BackendRequestManager,
        private batService: BatService,
        private buildingApiService: BuildingApiService,
        private mapService: MapService
    ) {}
    
    currentUser: User | undefined;
    
    // Paramètres dynamiques récupérés depuis l'API
    availableParameters: string[] = [];
    inputParameters: {name: string, type: string, help: string|null}[] = [];
    calculatedParameters: {name: string, type: string}[] = [];
    
    // Données pour les graphiques individuels par bâtiment
    buildingsData: BuildingComparisonData[] = [];
    isLoading: boolean = false;
    isLoadingParameters: boolean = false;
    errorMessage: string = '';
    
    // État des filtres hérités (lecture seule)
    hasInheritedFilters: boolean = false;
    
    // Paramètres de notes à analyser
    private noteParameters: string[] = [];
    
    // Paramètres de conseils à afficher
    private adviceParameters: string[] = [];
    
    // Paramètres d'alertes à afficher (depuis les inputs)
    private alertParameters: string[] = [];
    
    // Structure pour les conseils groupés par kind (quand kind_id == -1)
    private adviceParametersByKind: Map<number, { kind_name: string, parameters: string[] }> = new Map();
    
    // Kind ID pour les données administratives
    private readonly ADMIN_KIND_ID = 8;
    
    // Progress tracking
    public progress: { value: number; text: string; header: string } = {
        value: 0,
        text: '',
        header: 'Analyse en cours'
    };
    
    private multiServiceManager: MultiServiceManager | null = null;
    
    // Compteur d'erreurs pour le feedback utilisateur
    private errorCount: number = 0;
    
    // Gestionnaire d'événements pour l'export des cartes
    private exportCardHandler: ((event: Event) => void) | null = null;

    ngOnInit() {
        // Réinitialiser with_pot : ce composant travaille sur des bâtiments individuels
        this.filterService.with_pot = false;
        // Nettoie toutes les requêtes en attente au démarrage
        this.backendRequestManager.clean();
        
        // Attacher le gestionnaire d'événements pour l'export des cartes
        this.exportCardHandler = ((event: CustomEvent) => {
            const { index, format } = event.detail;
            const building = this.buildingsData[index];
            
            if (!building) {
                console.error(`Bâtiment à l'index ${index} introuvable`);
                return;
            }
            
            if (format === 'html') {
                this.exportCardAsHTML(building, index).catch(err => {
                    console.error('Erreur export HTML:', err);
                });
            } else if (format === 'word') {
                this.exportCardAsWord(building, index).catch(err => {
                    console.error('Erreur export Word:', err);
                });
            }
        }) as (event: Event) => void;
        
        document.addEventListener('exportCard', this.exportCardHandler);
            
        // Récupération utilisateur actuel
        this.user.getCurrentUser().subscribe({
            next: (currentUser: any) => {
                this.currentUser = currentUser.body;
                console.log(currentUser.body);
                this.syncWithFilterService();
            },
            error: (err: any) => {
                console.log(err);
            }
        });
    }

    /**
     * Appelé quand la sélection groupe/kind est prête (chargement initial)
     */
    onSelectionReady(selection: {groupId: number, kindId: number}): void {
        console.log('✅ Sélection groupe/kind prête:', selection);
        this.syncWithFilterService();
    }

    /**
     * Appelé quand l'utilisateur change le groupe
     */
    onGroupChanged(groupId: number): void {
        console.log('🔄 Groupe changé:', groupId);
        this.resetState();
        this.syncWithFilterService();
    }

    /**
     * Appelé quand l'utilisateur change le kind
     */
    onKindChanged(kindId: number): void {
        console.log('🔄 Kind changé:', kindId);
        this.resetState();
        this.syncWithFilterService();
    }

    onFiltersChanged(): void {
        this.syncWithFilterService();
    }
    
    /**
     * Réinitialise complètement l'état du composant
     */
    private resetState(): void {
        // Annuler toutes les requêtes en attente
        this.backendRequestManager.clean();
        
        // Réinitialiser les données
        this.buildingsData = [];
        this.availableParameters = [];
        this.inputParameters = [];
        this.calculatedParameters = [];
        this.noteParameters = [];
        
        // Réinitialiser les états
        this.isLoading = false;
        this.isLoadingParameters = false;
        this.errorMessage = '';
        this.errorCount = 0;
        this.hasInheritedFilters = false;
        
        // Réinitialiser le progress
        this.progress = {
            value: 0,
            text: '',
            header: 'Analyse en cours'
        };
        
        // Nettoyer le multiServiceManager
        this.multiServiceManager = null;
        
        // Nettoyer les graphiques
        const container = document.getElementById('plotly-charts');
        if (container) {
            container.innerHTML = '';
        }
    }

    /**
     * Synchronise le composant avec les données du FilterService
     */
    syncWithFilterService() {
        // Vérifier si des filtres sont disponibles (kind_id peut être -1 pour croiser tous les types)
        this.hasInheritedFilters = this.filterService.group_id !== -1;
        
        console.log('🔄 Synchronisation avec FilterService (lecture seule):', {
            group_id: this.filterService.group_id,
            kind_id: this.filterService.kind_id,
            filtrePrincipal: this.filterService.filtrePrincipal,
            filtreSecondaire: this.filterService.filtreSecondaire,
            hasInheritedFilters: this.hasInheritedFilters
        });
        
        // Charger les paramètres disponibles si kind_id est défini (y compris -1)
        if (this.filterService.kind_id !== undefined && this.filterService.kind_id !== null) {
            this.loadAvailableParameters();
        } else if (this.hasInheritedFilters) {
            // Si pas de kind_id mais des filtres, utiliser les paramètres par défaut
            this.setDefaultCalculatedParameters();
        }
    }

    /**
     * Charge les paramètres disponibles depuis l'API basé sur le kind_id
     */
    loadAvailableParameters() {
        this.isLoadingParameters = true;
        this.errorMessage = '';
        
        console.log('📡 Chargement des paramètres pour kind_id:', this.filterService.kind_id);
        
        this.kindService.getColumns(this.filterService.kind_id, this.filterService.group_id).subscribe({
            next: (response: {"inputs":{"name":string,"type":string,"help":string|null}[],"calculated_values":{"name":string,"type":string}[]}) => {
                this.inputParameters = response.inputs;
                this.calculatedParameters = response.calculated_values;
                
                // Ne garder que les valeurs calculées numériques pour l'analyse des notes
                // (les conseils seront filtrés directement depuis calculatedParameters)
                this.availableParameters = response.calculated_values
                    .filter((calc: any) => this.isNumericType(calc.type))
                    .map((calc: any) => calc.name);
                
                this.isLoadingParameters = false;
                
                console.log('✅ Paramètres chargés:', {
                    inputs: this.inputParameters.length,
                    calculated: this.calculatedParameters.length,
                    numeric_calculated: this.availableParameters.length,
                    numeric_parameters: this.availableParameters
                });
                
                // Debug : afficher les conseils détectés
                const detectedAdvices = this.calculatedParameters
                    .filter((calc: any) => /^conseil/i.test(calc.name))
                    .map((calc: any) => `${calc.name} (${calc.type})`);
                if (detectedAdvices.length > 0) {
                    console.log('💡 Conseils détectés:', detectedAdvices);
                }
            },
            error: (err: any) => {
                console.error('❌ Erreur lors du chargement des paramètres:', err);
                this.errorMessage = 'Erreur lors du chargement des paramètres disponibles';
                this.isLoadingParameters = false;
            }
        });
    }

    /**
     * Détermine si un type de paramètre est numérique
     */
    private isNumericType(type: string): boolean {
        const numericTypes = ['number', 'float', 'double', 'integer', 'int', 'decimal', 'numeric'];
        return numericTypes.includes(type.toLowerCase());
    }

    /**
     * Définit des paramètres calculés par défaut pour le cas kind_id=-1
     */
    private setDefaultCalculatedParameters() {
        // Paramètres typiques des indicateurs finaux (à adapter selon votre contexte)
        this.availableParameters = [
            'surface_habitable', 
            'nb_pieces', 
            'annee_construction', 
            'conso_energie',
            'emission_co2',
            'cout_energie'
        ];
        
        // Simuler des paramètres calculés pour l'affichage
        this.calculatedParameters = this.availableParameters.map(param => ({
            name: param,
            type: 'number'
        }));
        
        this.inputParameters = [];
        
        console.log('🔧 Paramètres par défaut définis pour kind_id=-1:', this.availableParameters);
    }

    // Méthode utilitaire pour obtenir le nombre de paramètres non-numériques
    get nonNumericCalculatedCount(): number {
        return this.calculatedParameters.filter(param => !this.isNumericType(param.type)).length;
    }



    ngOnDestroy() {
        // Nettoyer les requêtes en attente
        this.backendRequestManager.clean();
        
        // Retirer le gestionnaire d'événements pour l'export
        if (this.exportCardHandler) {
            document.removeEventListener('exportCard', this.exportCardHandler);
            this.exportCardHandler = null;
        }
    }

    /**
     * Retourne les informations du groupe actuel depuis le FilterService
     */
    getCurrentGroup(): string {
        return this.filterService.group_id !== -1 ? `Groupe ID: ${this.filterService.group_id}` : 'Aucun groupe sélectionné';
    }

    /**
     * Retourne les informations du kind actuel depuis le FilterService
     */
    getCurrentKind(): string {
        return this.filterService.kind_id !== -1 ? `Kind ID: ${this.filterService.kind_id}` : 'Aucun kind sélectionné';
    }

    /**
     * Réinitialise tous les filtres
     */
    clearFilters() {
        this.filterService.reinit();
        console.log('🧹 Filtres réinitialisés');
    }

    /**
     * Retourne le nombre total de filtres actifs
     */
    getTotalFiltersCount(): number {
        return this.filterService.filtrePrincipal.length + this.filterService.filtreSecondaire.length;
    }

    /**
     * Vérifie si des filtres sont appliqués
     */
    hasActiveFilters(): boolean {
        return this.getTotalFiltersCount() > 0;
    }

    /**
     * Retourne la liste des paramètres qui ont été analysés
     */
    getAnalyzedParameters(): string[] {
        return this.noteParameters;
    }
    
    /**
     * Compte le nombre de bâtiments avec des données potentielles
     */
    getBuildingsWithPotential(): number {
        return this.buildingsData.filter(b => b.hasPotential).length;
    }
    
    /**
     * Compte le nombre de bâtiments sans données potentielles
     */
    getBuildingsWithoutPotential(): number {
        return this.buildingsData.filter(b => !b.hasPotential).length;
    }

    /**
     * Lance l'analyse individuelle des bâtiments (comparaison réel vs potentiel)
     */
    async analyzeStatistics() {
        if (!this.hasInheritedFilters) {
            this.errorMessage = 'Configuration manquante';
            return;
        }

        this.isLoading = true;
        this.errorMessage = '';
        this.buildingsData = [];
        
        try {
            // Étape 1: Filtrer les paramètres de type "note" et "conseil"
            // Notes : uniquement les paramètres numériques
            this.noteParameters = this.availableParameters.filter(param => 
                /^(NOTE|Note|note|QUOTE|Quote|quote|COTATION|Cotation|cotation)/i.test(param)
            );
            
            // Conseils : gérer le cas kind_id == -1 (tous les types)
            if (this.filterService.kind_id === -1) {
                // Récupérer les conseils de TOUS les kind_id
                await this.loadAdvicesFromAllKinds();
            } else {
                // Conseils : depuis TOUS les paramètres calculés (pas seulement numériques)
                this.adviceParameters = this.calculatedParameters
                    .filter((calc: any) => /^conseil/i.test(calc.name))
                    .map((calc: any) => calc.name);
            }
            
            // Alertes : depuis les inputs (préfixe 'alerte', case insensitive)
            this.alertParameters = this.inputParameters
                .filter((input: any) => /^alerte/i.test(input.name))
                .map((input: any) => input.name);
            
            if (this.noteParameters.length === 0) {
                this.errorMessage = 'Aucun paramètre de type "note" trouvé pour l\'analyse';
                this.isLoading = false;
                return;
            }
            
            // Initialiser le MultiServiceManager
            this.multiServiceManager = new MultiServiceManager(
                this.batService,
                this.buildingApiService,
                undefined as any,
                this.mapService,
                this.filterService,
                this.backendRequestManager
            );
            
            // Étape 2: Récupérer les IDs et les valeurs des bâtiments filtrés
            this.progress.header = 'Récupération des bâtiments';
            this.progress.text = 'Chargement des enregistrements filtrés...';
            this.progress.value = 0;
            
            const buildingRecords: BuildingRecord[] = [];
            const paramsToFetch = ['id', 'Id Site', 'Id Batiment', 'Id Section', ...this.noteParameters];
            
            await this.multiServiceManager.applyToSubValues(
                paramsToFetch,
                (values: (string | number | null)[]) => {
                    if (values && values.length > 0) {
                        const record: BuildingRecord = {
                            id: values[0] as number,
                            idSite: values[1] as string || '',
                            idBatiment: values[2] as string || '',
                            idSection: values[3] as string || '',
                            noteValues: {}
                        };
                        
                        // Mapper les valeurs des notes
                        this.noteParameters.forEach((param, idx) => {
                            record.noteValues[param] = values[4 + idx] as number | null;
                        });
                        
                        buildingRecords.push(record);
                    }
                },
                [],
                [],
                this.progress,
                true
            );
            
            console.log(`✅ ${buildingRecords.length} enregistrements récupérés`);
            
            if (buildingRecords.length === 0) {
                this.errorMessage = 'Aucun bâtiment trouvé avec les filtres appliqués';
                this.isLoading = false;
                return;
            }
            
            // Étape 3: Pour chaque bâtiment, rechercher son potentiel (en parallèle)
            this.progress.header = 'Recherche des potentiels';
            this.progress.value = 0;
            this.progress.text = `Lancement de ${buildingRecords.length} recherches en parallèle...`;
            this.errorCount = 0;
            
            // Créer un tableau de promesses pour toutes les recherches
            const searchPromises: Promise<{ id: number, data: { [param: string]: number | null } | null }>[] = [];
            
            for (let i = 0; i < buildingRecords.length; i++) {
                const record = buildingRecords[i];
                
                // Créer une promesse pour cette recherche
                const searchPromise = this.findPotentialBuilding(
                    record.idSite, 
                    record.idBatiment, 
                    record.idSection
                ).then(potentialData => {
                    return { id: record.id, data: potentialData as { [param: string]: number | null } | null };
                }).catch((error: any) => {
                    this.errorCount++;
                    console.error(`Erreur pour le bâtiment ${record.id}:`, error);
                    return { id: record.id, data: null as { [param: string]: number | null } | null };
                });
                
                searchPromises.push(searchPromise);
            }
            
            // Attendre que toutes les recherches soient terminées
            this.progress.header = 'Finalisation';
            this.progress.text = 'Attente de la fin des requêtes parallèles...';
            this.progress.value = 50;
            
            const searchResults = await Promise.all(searchPromises);
            
            // Attendre aussi que le BackendRequestManager ait terminé toutes les requêtes HTTP
            await this.backendRequestManager.waitForAllRequestsToComplete();
            
            // Construire une map des résultats
            const potentialResults = new Map<number, { [param: string]: number | null } | null>();
            searchResults.forEach(result => {
                potentialResults.set(result.id, result.data);
            });
            
            // Étape 4: Récupérer les données administratives et les conseils pour chaque bâtiment
            this.progress.header = 'Chargement des données administratives';
            this.progress.text = 'Récupération des informations complémentaires...';
            this.progress.value = 60;
            
            const adminResults = new Map<number, BuildingAdminData | null>();
            const adviceResults = new Map<number, { actual: { [param: string]: string | null }, potential: { [param: string]: string | null } }>();
            const alertResults = new Map<number, { actual: { [param: string]: string | null }, potential: { [param: string]: string | null } }>();
            
            // Récupérer données admin, conseils et alertes pour chaque bâtiment
            const dataPromises: Promise<void>[] = buildingRecords.map(async (record) => {
                // Données administratives (kind_id 8)
                const adminData = await this.getAdminData(record.idSite, record.idBatiment, record.idSection);
                adminResults.set(record.id, adminData);
                
                // Conseils
                if (this.filterService.kind_id === -1 && this.adviceParametersByKind.size > 0) {
                    // Cas kind_id == -1 : récupérer conseils de tous les kinds
                    const actualAdvice = await this.getAdvicesFromAllKinds(record.idSite, record.idBatiment, record.idSection, false);
                    const potentialAdvice = await this.getAdvicesFromAllKinds(record.idSite, record.idBatiment, record.idSection, true);
                    adviceResults.set(record.id, { actual: actualAdvice, potential: potentialAdvice });
                } else if (this.adviceParameters.length > 0) {
                    // Cas normal : récupérer conseils du kind_id actuel
                    const actualAdvice = await this.getAdviceData(record.idSite, record.idBatiment, record.idSection, false);
                    const potentialAdvice = await this.getAdviceData(record.idSite, record.idBatiment, record.idSection, true);
                    adviceResults.set(record.id, { actual: actualAdvice, potential: potentialAdvice });
                }
                
                // Alertes (depuis les inputs)
                if (this.alertParameters.length > 0) {
                    const actualAlert = await this.getAlertData(record.idSite, record.idBatiment, record.idSection, false);
                    const potentialAlert = await this.getAlertData(record.idSite, record.idBatiment, record.idSection, true);
                    alertResults.set(record.id, { actual: actualAlert, potential: potentialAlert });
                }
            });
            
            await Promise.all(dataPromises);
            await this.backendRequestManager.waitForAllRequestsToComplete();
            
            // Construire les données de comparaison maintenant que tout est terminé
            for (const record of buildingRecords) {
                const potentialData = potentialResults.get(record.id);
                const adminData = adminResults.get(record.id);
                const adviceData = adviceResults.get(record.id);
                const alertData = alertResults.get(record.id);
                
                const comparisonData: BuildingComparisonData = {
                    id: record.id,
                    idSite: record.idSite,
                    idBatiment: record.idBatiment,
                    idSection: record.idSection,
                    actualValues: record.noteValues,
                    potentialValues: potentialData || {},
                    hasPotential: !!potentialData,
                    adminData: adminData || null,
                    actualAdvices: adviceData?.actual || {},
                    potentialAdvices: adviceData?.potential || {},
                    actualAlerts: alertData?.actual || {},
                    potentialAlerts: alertData?.potential || {}
                };
                
                this.buildingsData.push(comparisonData);
            }
            
            console.log('✅ Données de comparaison préparées:', this.buildingsData);
            
            // Étape 5: Générer les cartes d'identité
            this.progress.header = 'Génération des graphiques';
            this.progress.text = 'Création des radar charts...';
            this.progress.value = 100;
            
            setTimeout(() => {
                this.generateIndividualRadarCharts();
                
                // Afficher un message si des erreurs ont été rencontrées
                if (this.errorCount > 0) {
                    this.errorMessage = `⚠️ Analyse terminée avec ${this.errorCount} erreur(s) lors de la recherche des potentiels. Les bâtiments concernés sont affichés sans données potentielles.`;
                }
                
                this.isLoading = false;
            }, 100);
            
        } catch (error) {
            console.error('❌ Erreur lors de l\'analyse:', error);
            this.errorMessage = 'Erreur lors de l\'analyse des bâtiments';
            this.isLoading = false;
        }
    }

    /**
     * Recherche le bâtiment potentiel correspondant
     * Utilise la convention "_POT" pour les identifiants (conforme à site_form.component.ts)
     */
    private async findPotentialBuilding(
        idSite: string,
        idBatiment: string,
        idSection: string
    ): Promise<{ [param: string]: number | null } | null> {
        try {
            // Ajouter le suffixe "_POT" aux identifiants pour trouver l'enregistrement potentiel
            // Convention utilisée dans site_form.component.ts
            const potentialFilters = [
                { filter_name: 'Id Site', filter_type: 'search', filter_value: [idSite + '_POT'] },
                { filter_name: 'Id Batiment', filter_type: 'search', filter_value: [idBatiment + '_POT'] },
                { filter_name: 'Id Section', filter_type: 'search', filter_value: [idSection + '_POT'] }
            ];
            
            // Créer un MultiServiceManager temporaire avec les filtres de recherche
            const tempFilterService = Object.create(this.filterService);
            tempFilterService.filtrePrincipal = potentialFilters;
            
            const tempManager = new MultiServiceManager(
                this.batService,
                this.buildingApiService,
                undefined as any,
                this.mapService,
                tempFilterService,
                this.backendRequestManager
            );
            
            const potentialValues: { [param: string]: number | null } = {};
            let found = false;
            
            const tempProgress = { value: 0, text: '', header: '' };
            
            await tempManager.applyToSubValues(
                this.noteParameters,
                (values: (string | number | null)[]) => {
                    if (values && values.length > 0 && !found) {
                        // Prendre le premier résultat trouvé
                        this.noteParameters.forEach((param, idx) => {
                            const value = values[idx] as number | null;
                            // `-1` signale « non évalué ». Le remplacer par `1`
                            // — ce que faisait ce code — en faisait LA MEILLEURE
                            // NOTE : à l'écran comme dans le PDF, « non évalué »
                            // et « excellent » étaient le même point. On rend
                            // `null` : l'axe laisse un trou, et les critères
                            // manquants sont comptés sous le graphique.
                            potentialValues[param] = (value === -1) ? null : value;
                        });
                        found = true;
                    }
                },
                [],
                [],
                tempProgress,
                true
            );
            
            // Ne pas attendre ici - le BackendRequestManager gère la parallélisation
            // L'attente se fait globalement après le lancement de toutes les recherches
            
            return found ? potentialValues : null;
            
        } catch (error) {
            console.error('Erreur lors de la recherche du potentiel:', error);
            return null;
        }
    }
    
    /**
     * Récupère les conseils de tous les kind_id disponibles (quand kind_id == -1)
     */
    private async loadAdvicesFromAllKinds(): Promise<void> {
        try {
            this.adviceParametersByKind.clear();
            
            // Récupérer la liste des kinds disponibles
            const kinds = await this.kindService.getKindList().toPromise();
            
            if (!kinds || kinds.length === 0) {
                console.warn('⚠️ Aucun kind disponible');
                return;
            }
            
            console.log('🔍 Récupération des conseils pour', kinds.length, 'kinds');
            
            // Pour chaque kind, récupérer les paramètres de conseils
            for (const kind of kinds) {
                try {
                    const response = await this.kindService.getColumns(kind.id, this.filterService.group_id).toPromise();
                    
                    if (response && response.calculated_values) {
                        const adviceParams = response.calculated_values
                            .filter((calc: any) => /^conseil/i.test(calc.name))
                            .map((calc: any) => calc.name);
                        
                        if (adviceParams.length > 0) {
                            this.adviceParametersByKind.set(kind.id, {
                                kind_name: kind.name || `Kind ${kind.id}`,
                                parameters: adviceParams
                            });
                            console.log(`  ✅ ${kind.name}: ${adviceParams.length} conseil(s)`);
                        }
                    }
                } catch (error) {
                    console.error(`❌ Erreur pour kind ${kind.id}:`, error);
                }
            }
            
            console.log(`💡 Total: ${this.adviceParametersByKind.size} kind(s) avec conseils`);
            
        } catch (error) {
            console.error('❌ Erreur lors de la récupération des kinds:', error);
        }
    }
    
    /**
     * Récupère les conseils de tous les kinds pour un bâtiment donné (quand kind_id == -1)
     */
    private async getAdvicesFromAllKinds(
        idSite: string,
        idBatiment: string,
        idSection: string,
        isPotential: boolean
    ): Promise<{ [param: string]: string | null }> {
        const allAdvices: { [param: string]: string | null } = {};
        
        try {
            // Pour chaque kind avec conseils
            for (const [kindId, kindInfo] of this.adviceParametersByKind.entries()) {
                // Récupérer les conseils pour ce kind
                const kindAdvices = await this.getAdviceDataForKind(
                    idSite, idBatiment, idSection, 
                    isPotential, 
                    kindId, 
                    kindInfo.parameters
                );
                
                // Préfixer les conseils avec le kind_name pour les identifier
                Object.entries(kindAdvices).forEach(([param, value]) => {
                    const prefixedParam = `[${kindInfo.kind_name}] ${param}`;
                    allAdvices[prefixedParam] = value;
                });
            }
        } catch (error) {
            console.error('Erreur lors de la récupération des conseils multi-kinds:', error);
        }
        
        return allAdvices;
    }
    
    /**
     * Récupère les conseils pour un kind spécifique
     */
    private async getAdviceDataForKind(
        idSite: string,
        idBatiment: string,
        idSection: string,
        isPotential: boolean,
        kindId: number,
        parameters: string[]
    ): Promise<{ [param: string]: string | null }> {
        try {
            const suffix = isPotential ? '_POT' : '';
            const adviceFilters = [
                { filter_name: 'Id Site', filter_type: 'search', filter_value: [idSite + suffix] },
                { filter_name: 'Id Batiment', filter_type: 'search', filter_value: [idBatiment + suffix] },
                { filter_name: 'Id Section', filter_type: 'search', filter_value: [idSection + suffix] }
            ];
            
            const tempFilterService = Object.create(this.filterService);
            tempFilterService.filtrePrincipal = adviceFilters;
            tempFilterService.kind_id = kindId;  // ✅ Utiliser le kind spécifique
            
            const tempManager = new MultiServiceManager(
                this.batService,
                this.buildingApiService,
                undefined as any,
                this.mapService,
                tempFilterService,
                this.backendRequestManager
            );
            
            const adviceData: { [param: string]: string | null } = {};
            const tempProgress = { value: 0, text: '', header: '' };
            
            await tempManager.applyToSubValues(
                parameters,
                (values: (string | number | null)[]) => {
                    if (values && values.length > 0) {
                        parameters.forEach((param, idx) => {
                            adviceData[param] = values[idx] as string || null;
                        });
                    }
                },
                [],
                [],
                tempProgress
            );
            
            return adviceData;
        } catch (error) {
            console.error(`Erreur lors de la récupération des conseils pour kind ${kindId}:`, error);
            return {};
        }
    }
    
    /**
     * Récupère les données administratives d'un bâtiment (kind_id 8)
     */
    private async getAdminData(
        idSite: string,
        idBatiment: string,
        idSection: string
    ): Promise<BuildingAdminData | null> {
        try {
            const adminFilters = [
                { filter_name: 'Id Site', filter_type: 'search', filter_value: [idSite] },
                { filter_name: 'Id Batiment', filter_type: 'search', filter_value: [idBatiment] },
                { filter_name: 'Id Section', filter_type: 'search', filter_value: [idSection] }
            ];
            
            const tempFilterService = Object.create(this.filterService);
            tempFilterService.filtrePrincipal = adminFilters;
            tempFilterService.kind_id = this.ADMIN_KIND_ID;
            
            const tempManager = new MultiServiceManager(
                this.batService,
                this.buildingApiService,
                undefined as any,
                this.mapService,
                tempFilterService,
                this.backendRequestManager
            );
            
            let adminData: BuildingAdminData | null = null;
            const tempProgress = { value: 0, text: '', header: '' };
            
            const adminParams = [
                'Nom établissement',
                'Usage',
                'Adresse',
                'Commune',
                'Gestionnaire',
                'Année de construction (ou dernière rénovation majeure)',
                'Nombre d\'occupants',
                'Surface (SDP en m²)',
                'photo'
            ];
            
            await tempManager.applyToSubValues(
                adminParams,
                (values: (string | number | null)[]) => {
                    if (values && values.length > 0 && !adminData) {
                        adminData = {
                            nomEtablissement: values[0] as string || null,
                            usage: values[1] as string || null,
                            adresse: values[2] as string || null,
                            commune: values[3] as string || null,
                            gestionnaire: values[4] as string || null,
                            anneeConstruction: values[5] as string || null,
                            nombreOccupants: values[6] as string || null,
                            surface: values[7] as string || null,
                            photo: values[8] as string || null
                        };
                    }
                },
                [],
                [],
                tempProgress
            );
            
            return adminData;
        } catch (error) {
            console.error('Erreur lors de la récupération des données admin:', error);
            return null;
        }
    }
    
    /**
     * Récupère les conseils d'un bâtiment (réel ou potentiel)
     */
    private async getAdviceData(
        idSite: string,
        idBatiment: string,
        idSection: string,
        isPotential: boolean
    ): Promise<{ [param: string]: string | null }> {
        try {
            const suffix = isPotential ? '_POT' : '';
            const adviceFilters = [
                { filter_name: 'Id Site', filter_type: 'search', filter_value: [idSite + suffix] },
                { filter_name: 'Id Batiment', filter_type: 'search', filter_value: [idBatiment + suffix] },
                { filter_name: 'Id Section', filter_type: 'search', filter_value: [idSection + suffix] }
            ];
            
            const tempFilterService = Object.create(this.filterService);
            tempFilterService.filtrePrincipal = adviceFilters;
            
            const tempManager = new MultiServiceManager(
                this.batService,
                this.buildingApiService,
                undefined as any,
                this.mapService,
                tempFilterService,
                this.backendRequestManager
            );
            
            const adviceData: { [param: string]: string | null } = {};
            const tempProgress = { value: 0, text: '', header: '' };
            
            await tempManager.applyToSubValues(
                this.adviceParameters,
                (values: (string | number | null)[]) => {
                    if (values && values.length > 0) {
                        this.adviceParameters.forEach((param, idx) => {
                            adviceData[param] = values[idx] as string || null;
                        });
                    }
                },
                [],
                [],
                tempProgress
            );
            
            return adviceData;
        } catch (error) {
            console.error('Erreur lors de la récupération des conseils:', error);
            return {};
        }
    }
    
    /**
     * Récupère les alertes d'un bâtiment (réel ou potentiel)
     */
    private async getAlertData(
        idSite: string,
        idBatiment: string,
        idSection: string,
        isPotential: boolean
    ): Promise<{ [param: string]: string | null }> {
        try {
            const suffix = isPotential ? '_POT' : '';
            const alertFilters = [
                { filter_name: 'Id Site', filter_type: 'search', filter_value: [idSite + suffix] },
                { filter_name: 'Id Batiment', filter_type: 'search', filter_value: [idBatiment + suffix] },
                { filter_name: 'Id Section', filter_type: 'search', filter_value: [idSection + suffix] }
            ];
            
            const tempFilterService = Object.create(this.filterService);
            tempFilterService.filtrePrincipal = alertFilters;
            
            const tempManager = new MultiServiceManager(
                this.batService,
                this.buildingApiService,
                undefined as any,
                this.mapService,
                tempFilterService,
                this.backendRequestManager
            );
            
            const alertData: { [param: string]: string | null } = {};
            const tempProgress = { value: 0, text: '', header: '' };
            
            await tempManager.applyToSubValues(
                this.alertParameters,
                (values: (string | number | null)[]) => {
                    if (values && values.length > 0) {
                        this.alertParameters.forEach((param, idx) => {
                            alertData[param] = values[idx] as string || null;
                        });
                    }
                },
                [],
                [],
                tempProgress
            );
            
            return alertData;
        } catch (error) {
            console.error('Erreur lors de la récupération des alertes:', error);
            return {};
        }
    }
    
    /**
     * Génère une carte d'identité complète pour chaque bâtiment
     */
    private generateIndividualRadarCharts() {
        const container = document.getElementById('plotly-charts');
        if (!container) {
            console.error('Container plotly-charts introuvable');
            return;
        }
        
        container.innerHTML = '';
        
        // Créer une carte d'identité pour chaque bâtiment
        this.buildingsData.forEach((building, index) => {
            this.createBuildingIdentityCard(building, index, container);
        });
    }
    
    /**
     * Crée une carte d'identité complète pour un bâtiment spécifique
     */
    private createBuildingIdentityCard(
        building: BuildingComparisonData,
        index: number,
        container: HTMLElement
    ) {
        // Créer un div pour cette carte d'identité
        const cardDiv = document.createElement('div');
        cardDiv.id = `identity-card-${index}`;
        cardDiv.style.marginBottom = '40px';
        cardDiv.style.border = '2px solid #dee2e6';
        cardDiv.style.borderRadius = '12px';
        cardDiv.style.backgroundColor = '#fff';
        cardDiv.style.boxShadow = '0 4px 6px rgba(0, 0, 0, 0.1)';
        container.appendChild(cardDiv);
        
        const buildingLabel = `${building.idSite} - ${building.idBatiment}${building.idSection ? ' - ' + building.idSection : ''}`;
        
        // Construction du HTML de la carte d'identité
        let html = `
            <div style="padding: 20px;">
                <!-- Boutons d'export. Classes du socle (src/styles/_buttons.scss,
                     global) plutôt que du style en ligne : les anciens
                     onmouseover/onmouseout ne servaient qu'à simuler un survol
                     que le CSS fait seul, et l'état désactivé n'existait pas. -->
                <div style="margin-bottom: 20px;" class="ui-actions" data-export-actions>
                    <button type="button" class="ui-btn ui-btn--primary"
                        onclick="document.dispatchEvent(new CustomEvent('exportCard', {detail: {index: ${index}, format: 'html'}}))"
                    >
                        <i class="pi pi-download" aria-hidden="true"></i>
                        Exporter HTML
                    </button>
                    <button type="button" class="ui-btn ui-btn--secondary"
                        onclick="document.dispatchEvent(new CustomEvent('exportCard', {detail: {index: ${index}, format: 'word'}}))"
                    >
                        <i class="pi pi-file-word" aria-hidden="true"></i>
                        Exporter Word
                    </button>
                </div>
                
                <!-- En-tête avec titre -->
                <h3 style="margin: 0 0 20px 0; color: #2c3e50; border-bottom: 3px solid #3498db; padding-bottom: 10px;">
                    🏢 ${buildingLabel}
                </h3>
                
                <!-- Section des données administratives -->
                <div style="display: grid; grid-template-columns: auto 1fr; gap: 20px; margin-bottom: 30px;">
                    <!-- Photo ou icône -->
                    <div style="display: flex; align-items: center; justify-content: center; width: 200px; height: 200px; border: 2px solid #dee2e6; border-radius: 8px; background-color: #f8f9fa;">
        `;
        
        if (building.adminData?.photo) {
            html += `<img src="${building.adminData.photo}" alt="Photo du bâtiment" style="max-width: 100%; max-height: 100%; object-fit: cover; border-radius: 6px;">`;
        } else {
            html += `
                <div style="text-align: center; color: #6c757d;">
                    <svg width="80" height="80" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                        <path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"></path>
                        <polyline points="9 22 9 12 15 12 15 22"></polyline>
                    </svg>
                    <p style="margin-top: 10px; font-size: 12px;">Pas de photo</p>
                </div>
            `;
        }
        
        html += `
                    </div>
                    
                    <!-- Informations administratives -->
                    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 15px;">
        `;
        
        const adminFields = [
            { label: '🏛️ Établissement', value: building.adminData?.nomEtablissement },
            { label: '🎯 Usage', value: building.adminData?.usage },
            { label: '📍 Adresse', value: building.adminData?.adresse },
            { label: '🏘️ Commune', value: building.adminData?.commune },
            { label: '👤 Gestionnaire', value: building.adminData?.gestionnaire },
            { label: '📅 Année construction', value: building.adminData?.anneeConstruction },
            { label: '👥 Occupants', value: building.adminData?.nombreOccupants },
            { label: '📏 Surface (m²)', value: building.adminData?.surface }
        ];
        
        adminFields.forEach(field => {
            const displayValue = field.value || '<em style="color: #999;">Non renseigné</em>';
            html += `
                <div style="padding: 10px; background-color: #f8f9fa; border-radius: 6px;">
                    <div style="font-weight: 600; color: #495057; font-size: 12px; margin-bottom: 5px;">${field.label}</div>
                    <div style="color: #212529; font-size: 14px;">${displayValue}</div>
                </div>
            `;
        });
        
        html += `
                    </div>
                </div>
        `;
        
        // Section des alertes (après admin, avant radar chart)
        const filteredAlerts = this.getFilteredAlerts(building);
        
        if (filteredAlerts.length > 0) {
            html += `
                <!-- Section des alertes -->
                <div style="margin-bottom: 30px; padding: 20px; background-color: #fff3cd; border-left: 4px solid #ffc107; border-radius: 8px;">
                    <h4 style="color: #856404; margin: 0 0 15px 0; font-size: 18px;">
                        ⚠️ Alertes détectées
                    </h4>
            `;
            
            filteredAlerts.forEach(alert => {
                html += `
                    <div style="margin-bottom: 15px; padding: 15px; background-color: #fff3cd; border-left: 4px solid #ff9800; border-radius: 4px;">
                        <div style="font-weight: 600; color: #856404; margin-bottom: 8px;">
                            🚨 État actuel:
                        </div>
                        <div style="color: #212529; margin-bottom: 10px;">
                            ${alert.content}
                        </div>
                `;
                
                // Afficher la version potentielle si elle existe et est différente
                if (alert.potentialContent) {
                    html += `
                        <div style="margin-top: 10px; padding-top: 10px; border-top: 2px dashed #ffc107;">
                            <div style="font-weight: 600; color: #28a745; margin-bottom: 8px;">
                                → Après améliorations:
                            </div>
                            <div style="color: #212529;">
                                ${alert.potentialContent}
                            </div>
                        </div>
                    `;
                }
                
                html += `</div>`;
            });
            
            html += `</div>`;
        }
        
        html += `
                <!-- Section du radar chart -->
                <div style="margin-bottom: 30px; padding: 20px; background-color: #f8f9fa; border-radius: 8px;">
                    <h4 style="margin: 0 0 15px 0; color: #2c3e50; text-align: center;">
                        📊 Analyse comparative - Réel vs Potentiel
                    </h4>
                    <div id="radar-chart-${index}" style="min-height: 450px;"></div>
                    <!-- Les critères non évalués, comptés et nommés. Rempli par
                         ecrireNonEvalues() : il vit dans le DOM, donc il suit
                         le clone de l'export HTML et le PDF. -->
                    <div id="radar-non-evalues-${index}"></div>
                </div>
        `;
        
        // Section des conseils
        const hasAdvices = this.adviceParameters.length > 0 || this.adviceParametersByKind.size > 0;
        if (hasAdvices) {
            const uniqueAdvices = this.getFilteredAdvices(building);
            const normalAdvices = uniqueAdvices.filter(a => a.type === 'normal');
            const greyedAdvices = uniqueAdvices.filter(a => a.type === 'greyed');
            // Troisième état : la comparaison n'a pas eu lieu, faute de jumeau.
            // Ces fiches sont montrées, mais la liste n'est PAS présentée comme triée.
            const unknownAdvices = uniqueAdvices.filter(a => a.type === 'inconnu');
            const activeAdvices = [...normalAdvices, ...unknownAdvices];

            if (activeAdvices.length > 0 || greyedAdvices.length > 0) {
                // Les classes `ui-*` viennent de la feuille GLOBALE, non
                // encapsulée : elles s'appliquent donc à ce balisage injecté,
                // à la différence des classes de ce composant. Les quatre
                // hexadécimaux qui vivaient ici (`#f39c12`, `#fff3cd`,
                // `#2c3e50`, `#856404`) ne suivaient ni le thème ni le mode
                // sombre.
                html += `
                    <div style="margin-bottom: 20px;">
                        <h4 class="ui-section__title" style="margin: 0 0 15px 0; padding-bottom: 8px; border-bottom: 2px solid var(--app-warn-border);">
                            💡 Conseils d'amélioration
                        </h4>
                `;

                if (unknownAdvices.length > 0) {
                    html += `
                        <p class="ui-notice ui-notice--warn" style="margin-bottom: 15px;">
                            Comparaison impossible : ce bâtiment n'a pas de jumeau potentiel.
                            Les ${unknownAdvices.length} recommandation(s) ci-dessous sont celles que
                            la méthode retient ; aucune n'a pu être écartée comme non applicable
                            à priori. La liste n'est donc pas triée.
                        </p>
                    `;
                }

                // Conseils retenus (et, à défaut de jumeau, non classés)
                if (activeAdvices.length > 0) {
                    // Grouper par kind si kind_id == -1
                    if (this.filterService.kind_id === -1) {
                        const advicesByKind = this.groupAdvicesByKind(activeAdvices);
                        for (const [kindName, advices] of advicesByKind.entries()) {
                            html += `
                                <div style="margin-bottom: 15px;">
                                    <h6 class="ui-section__title" style="margin-bottom: 8px;">📊 ${kindName}</h6>
                            `;
                            advices.forEach(advice => {
                                html += `
                                    <div class="ui-notice ui-notice--warn" style="margin-bottom: 10px; display: block;">
                                        ${advice.content}
                                    </div>
                                `;
                            });
                            html += `</div>`;
                        }
                    } else {
                        html += `<div style="margin-bottom: 15px;">`;
                        activeAdvices.forEach(advice => {
                            html += `
                                <div class="ui-notice ui-notice--warn" style="margin-bottom: 10px; display: block;">
                                    ${advice.content}
                                </div>
                            `;
                        });
                        html += `</div>`;
                    }
                }
                
                // Conseils grisés (présents pour les deux - non applicables) - SECTION DÉROULABLE
                if (greyedAdvices.length > 0) {
                    html += `
                        <div style="margin-top: 20px;">
                            <!-- Bouton pour afficher/masquer les conseils grisés.
                                 aria-expanded est tenu à jour par le même
                                 gestionnaire que l'affichage : le rendu visuel et
                                 l'état annoncé ne peuvent plus diverger. -->
                            <button type="button"
                                id="toggle-greyed-advices-${index}"
                                class="ui-btn ui-btn--secondary ui-btn--block"
                                aria-expanded="false"
                                aria-controls="greyed-advices-content-${index}"
                                onclick="
                                    const content = document.getElementById('greyed-advices-content-${index}');
                                    const icon = document.getElementById('greyed-advices-icon-${index}');
                                    if (content.style.display === 'none') {
                                        content.style.display = 'block';
                                        icon.textContent = '▼';
                                        this.setAttribute('aria-expanded', 'true');
                                    } else {
                                        content.style.display = 'none';
                                        icon.textContent = '▶';
                                        this.setAttribute('aria-expanded', 'false');
                                    }
                                "
                            >
                                <!-- "margin-left: auto" sur le second libellé
                                     reproduit le "space-between" d'origine sans
                                     combattre ".ui-btn" : un utilitaire Tailwind
                                     ne peut pas l'écraser (le socle est hors
                                     calque de cascade, cf. src/styles.scss), et
                                     une marge auto, elle, absorbe l'espace libre
                                     avant que "justify-content" n'opère.
                                     NB : aucun accent grave ici, ce balisage est
                                     dans un littéral de gabarit. -->
                                <span style="white-space: normal;">
                                    <span id="greyed-advices-icon-${index}" style="margin-right: 8px;">▶</span>
                                    Conseils non applicables à priori (${greyedAdvices.length})
                                </span>
                                <span style="margin-left: auto; font-size: 12px; font-weight: normal; white-space: normal;">
                                    Cliquez pour afficher/masquer
                                </span>
                            </button>
                            
                            <!-- Contenu déroulable (masqué par défaut) -->
                            <div id="greyed-advices-content-${index}" style="display: none; margin-top: 10px;">
                                <p class="ui-notice ui-notice--info" style="margin-bottom: 15px; font-style: italic;">
                                    Ces conseils sont présents dans les deux versions (réel et potentiel), ils sont donc probablement non applicables dans ce contexte.
                                </p>
                    `;

                    // Le gris d'un conseil inapplicable vient des jetons neutres
                    // (`--app-neutral-*`) : `#e9ecef` et `#6c757d` étaient deux
                    // gris en dur, aveugles au mode sombre.
                    const styleEcarte = 'margin-bottom: 10px; padding: 15px; display: block;'
                        + ' border-radius: var(--app-radius-md);'
                        + ' background: var(--app-neutral-subtle);'
                        + ' border-left: 4px solid var(--app-neutral-border);'
                        + ' color: var(--app-neutral-text);';

                    // Grouper par kind si kind_id == -1
                    if (this.filterService.kind_id === -1) {
                        const advicesByKind = this.groupAdvicesByKind(greyedAdvices);
                        for (const [kindName, advices] of advicesByKind.entries()) {
                            html += `<h6 class="ui-section__title" style="margin: 10px 0 8px 0;">📊 ${kindName}</h6>`;
                            advices.forEach(advice => {
                                html += `
                                    <div style="${styleEcarte}">
                                        ${advice.content}
                                    </div>
                                `;
                            });
                        }
                    } else {
                        greyedAdvices.forEach(advice => {
                            html += `
                                <div style="${styleEcarte}">
                                    ${advice.content}
                                </div>
                            `;
                        });
                    }
                    
                    html += `
                            </div>
                        </div>
                    `;
                }
                
                html += `</div>`;
            }
        }
        
        html += `
            </div>
        `;
        
        cardDiv.innerHTML = html;
        
        // Générer le radar chart dans son conteneur
        setTimeout(() => {
            this.createRadarChartOnly(building, index);
        }, 100);
    }
    
    /**
     * Exporte une carte d'identité au format HTML
     */
    private async exportCardAsHTML(building: BuildingComparisonData, index: number): Promise<void> {
        const buildingLabel = `${building.idSite}-${building.idBatiment}${building.idSection ? '-' + building.idSection : ''}`;
        const filename = `Carte_Identite_${buildingLabel}.html`;
        
        // Récupérer le contenu HTML de la carte (sans les boutons d'export)
        const cardElement = document.getElementById(`identity-card-${index}`);
        if (!cardElement) {
            console.error('Carte d\'identité introuvable');
            return;
        }
        
        // Cloner le contenu et retirer les boutons d'export
        const clone = cardElement.cloneNode(true) as HTMLElement;
        // Repéré par l'attribut `data-export-actions` posé à la construction de
        // la carte, et non plus par un fragment de style en ligne : la barre
        // d'actions tient désormais sa disposition de `.ui-actions`, si bien
        // qu'un sélecteur sur `justify-content: flex-end` ne trouvait plus rien
        // et laissait les boutons d'export DANS le fichier exporté.
        const exportButtons = clone.querySelector('[data-export-actions]');
        if (exportButtons) {
            exportButtons.remove();
        }
        
        // Convertir le graphique Plotly en image PNG
        await this.convertPlotlyChartToImage(clone, index);
        
        // Générer un document HTML complet autonome
        const fullHTML = `<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Carte d'identité - ${buildingLabel}</title>
    <style>
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            margin: 20px;
            background-color: #f5f5f5;
        }
        .container {
            max-width: 1200px;
            margin: 0 auto;
            background-color: white;
            padding: 20px;
            border-radius: 12px;
            box-shadow: 0 4px 6px rgba(0, 0, 0, 0.1);
        }
        /* Ce document est AUTONOME : il ne charge pas le socle de pyabcd
           (src/styles/_buttons.scss). Le bouton de replis des conseils non
           applicables en porte les classes ; voici le strict nécessaire pour
           qu'il reste lisible hors de l'application. Aucune couleur en dur :
           le liseré suit la couleur du texte. */
        .ui-btn {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            gap: 8px;
            min-height: 40px;
            padding: 0 16px;
            font: inherit;
            font-weight: 600;
            line-height: 1.25;
            text-align: center;
            background: transparent;
            border: 1px solid transparent;
            border-radius: 8px;
            cursor: pointer;
        }
        .ui-btn--secondary { border-color: currentColor; }
        .ui-btn--block { display: flex; width: 100%; }
    </style>
</head>
<body>
    <div class="container">
        ${clone.innerHTML}
    </div>
</body>
</html>`;
        
        // Créer et télécharger le fichier
        const blob = new Blob([fullHTML], { type: 'text/html;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        a.click();
        URL.revokeObjectURL(url);
    }
    
    /**
     * Exporte une carte d'identité au format Word (.docx)
     * Nécessite: yarn add docx file-saver
     */
    private async exportCardAsWord(building: BuildingComparisonData, index: number): Promise<void> {
        const buildingLabel = `${building.idSite}-${building.idBatiment}${building.idSection ? '-' + building.idSection : ''}`;
        const filename = `Carte_Identite_${buildingLabel}.docx`;
        
        try {
            // Récupérer les données administratives
            const adminData = building.adminData || {
                nomEtablissement: null,
                usage: null,
                adresse: null,
                commune: null,
                gestionnaire: null,
                anneeConstruction: null,
                nombreOccupants: null,
                surface: null,
                photo: null
            };
            
            // Récupérer l'image du graphique radar
            const radarImageBase64 = await this.getRadarChartImage(index);
            
            // Construire le document DOCX
            const sections = [];
            
            // Titre principal
            sections.push(
                new Paragraph({
                    text: `Carte d'identité du bâtiment`,
                    heading: HeadingLevel.HEADING_1,
                    alignment: AlignmentType.CENTER,
                    spacing: { after: 400 }
                }),
                new Paragraph({
                    text: buildingLabel,
                    heading: HeadingLevel.HEADING_2,
                    alignment: AlignmentType.CENTER,
                    spacing: { after: 600 }
                })
            );
            
            // Section Photo du bâtiment (si disponible)
            if (adminData.photo && typeof adminData.photo === 'string' && adminData.photo.startsWith('data:image')) {
                try {
                    // Déterminer le type d'image depuis le data URL
                    let imageType: 'png' | 'jpg' | 'gif' = 'png';
                    if (adminData.photo.includes('data:image/jpeg') || adminData.photo.includes('data:image/jpg')) {
                        imageType = 'jpg';
                    } else if (adminData.photo.includes('data:image/gif')) {
                        imageType = 'gif';
                    }
                    
                    // Extraire les données base64 de l'URL data
                    const base64Data = adminData.photo.split(',')[1];
                    const binaryString = atob(base64Data);
                    const bytes = new Uint8Array(binaryString.length);
                    for (let i = 0; i < binaryString.length; i++) {
                        bytes[i] = binaryString.charCodeAt(i);
                    }
                    
                    // Ajouter l'image au document
                    sections.push(
                        new Paragraph({
                            children: [
                                new ImageRun({
                                    type: imageType,
                                    data: bytes,
                                    transformation: {
                                        width: 300,
                                        height: 300
                                    }
                                })
                            ],
                            alignment: AlignmentType.CENTER,
                            spacing: { before: 200, after: 400 }
                        })
                    );
                } catch (error) {
                    console.warn('Erreur lors de l\'ajout de la photo au document Word:', error);
                }
            }
            
            // Section Informations générales
            sections.push(
                new Paragraph({
                    text: '📋 Informations générales',
                    heading: HeadingLevel.HEADING_2,
                    spacing: { before: 400, after: 200 }
                })
            );
            
            const generalInfoRows = [
                new TableRow({
                    children: [
                        new TableCell({ 
                            children: [new Paragraph({ children: [new TextRun({ text: 'Nom établissement', bold: true })] })], 
                            width: { size: 40, type: WidthType.PERCENTAGE } 
                        }),
                        new TableCell({ 
                            children: [new Paragraph(adminData.nomEtablissement || 'N/A')], 
                            width: { size: 60, type: WidthType.PERCENTAGE } 
                        })
                    ]
                }),
                new TableRow({
                    children: [
                        new TableCell({ children: [new Paragraph({ children: [new TextRun({ text: 'Usage', bold: true })] })] }),
                        new TableCell({ children: [new Paragraph(adminData.usage || 'N/A')] })
                    ]
                }),
                new TableRow({
                    children: [
                        new TableCell({ children: [new Paragraph({ children: [new TextRun({ text: 'Adresse', bold: true })] })] }),
                        new TableCell({ children: [new Paragraph(adminData.adresse || 'N/A')] })
                    ]
                }),
                new TableRow({
                    children: [
                        new TableCell({ children: [new Paragraph({ children: [new TextRun({ text: 'Commune', bold: true })] })] }),
                        new TableCell({ children: [new Paragraph(adminData.commune || 'N/A')] })
                    ]
                }),
                new TableRow({
                    children: [
                        new TableCell({ children: [new Paragraph({ children: [new TextRun({ text: 'Gestionnaire', bold: true })] })] }),
                        new TableCell({ children: [new Paragraph(adminData.gestionnaire || 'N/A')] })
                    ]
                }),
                new TableRow({
                    children: [
                        new TableCell({ children: [new Paragraph({ children: [new TextRun({ text: 'Année construction', bold: true })] })] }),
                        new TableCell({ children: [new Paragraph(adminData.anneeConstruction || 'N/A')] })
                    ]
                }),
                new TableRow({
                    children: [
                        new TableCell({ children: [new Paragraph({ children: [new TextRun({ text: 'Nombre occupants', bold: true })] })] }),
                        new TableCell({ children: [new Paragraph(adminData.nombreOccupants || 'N/A')] })
                    ]
                }),
                new TableRow({
                    children: [
                        new TableCell({ children: [new Paragraph({ children: [new TextRun({ text: 'Surface (m²)', bold: true })] })] }),
                        new TableCell({ children: [new Paragraph(adminData.surface || 'N/A')] })
                    ]
                })
            ];
            
            sections.push(
                new Table({
                    rows: generalInfoRows,
                    width: { size: 100, type: WidthType.PERCENTAGE }
                })
            );
            
            // Section Alertes
            // `!== '-1'` : la sentinelle « non évalué » sortait telle quelle
            // dans le document Word, où elle se lisait « • -1 ».
            const actualAlerts = building.actualAlerts || {};
            const alertsList = Object.entries(actualAlerts)
                .filter(([key, value]) => value && value.trim() !== '' && value.trim() !== '-1')
                .map(([key, value]) => value as string);

            if (alertsList.length > 0) {
                sections.push(
                    new Paragraph({
                        text: '⚠️ Alertes',
                        heading: HeadingLevel.HEADING_2,
                        spacing: { before: 600, after: 200 }
                    })
                );
                
                alertsList.forEach((alertText: string) => {
                    sections.push(
                        new Paragraph({
                            text: `• ${alertText}`,
                            spacing: { after: 100 }
                        })
                    );
                });
            }
            
            // Section Analyse radar
            if (radarImageBase64) {
                sections.push(
                    new Paragraph({
                        text: '📊 Analyse des notes',
                        heading: HeadingLevel.HEADING_2,
                        spacing: { before: 600, after: 200 }
                    }),
                    new Paragraph({
                        children: [
                            new ImageRun({
                                type: 'png',
                                data: radarImageBase64,
                                transformation: {
                                    width: 600,
                                    height: 450
                                }
                            })
                        ],
                        alignment: AlignmentType.CENTER,
                        spacing: { after: 400 }
                    })
                );

                // Les critères non évalués, dits DANS le document : le
                // graphique ne les trace pas, et une absence silencieuse
                // laisserait croire que le bâtiment a été vu en entier.
                const nonEvalues = this.noteParameters.filter(p => {
                    const v = building.actualValues[p];
                    return v === null || v === undefined
                        || Number.isNaN(Number(v)) || Number(v) === -1;
                });
                if (nonEvalues.length > 0) {
                    sections.push(
                        new Paragraph({
                            text: `${nonEvalues.length} critère(s) non évalué(s), absent(s) du `
                                + `graphique : ${nonEvalues.join(', ')}.`,
                            spacing: { after: 400 }
                        })
                    );
                }
            }

            // Section Conseils
            // `!== '-1'` : même sentinelle, même correction que pour les alertes.
            const actualAdvices = building.actualAdvices || {};
            const normalAdvices = Object.entries(actualAdvices)
                .filter(([key, value]) => value && value.trim() !== '' && value.trim() !== '-1')
                .map(([key, value]) => value as string);
            
            if (normalAdvices.length > 0) {
                sections.push(
                    new Paragraph({
                        text: '💡 Conseils',
                        heading: HeadingLevel.HEADING_2,
                        spacing: { before: 600, after: 200 }
                    })
                );
                
                normalAdvices.forEach((adviceHtml: string) => {
                    // Convertir le HTML en éléments docx avec formatage préservé
                    const docxElements = this.convertHtmlToDocxElements(adviceHtml);
                    sections.push(...docxElements);
                });
            }
            
            // Créer le document
            const doc = new Document({
                sections: [{
                    properties: {},
                    children: sections
                }]
            });
            
            // Générer et télécharger le fichier DOCX
            const blob = await Packer.toBlob(doc);
            saveAs(blob, filename);
            
        } catch (error) {
            console.error('Erreur lors de l\'export DOCX:', error);
            alert('Erreur lors de l\'export du document Word. Vérifiez que les bibliothèques docx et file-saver sont installées.');
        }
    }
    
    /**
     * Récupère l'image du graphique radar en base64
     */
    private async getRadarChartImage(index: number): Promise<Uint8Array | null> {
        try {
            const radarChartDiv = document.getElementById(`radar-chart-${index}`);
            
            if (radarChartDiv && radarChartDiv.querySelector('.plotly')) {
                // Convertir le graphique Plotly en image PNG
                const imageDataUrl = await Plotly.toImage(radarChartDiv, {
                    format: 'png',
                    width: 800,
                    height: 600
                });
                
                // Convertir data URL en Uint8Array
                const base64Data = imageDataUrl.split(',')[1];
                const binaryString = atob(base64Data);
                const bytes = new Uint8Array(binaryString.length);
                for (let i = 0; i < binaryString.length; i++) {
                    bytes[i] = binaryString.charCodeAt(i);
                }
                return bytes;
            }
            return null;
        } catch (error) {
            console.warn('Impossible de récupérer l\'image du graphique radar:', error);
            return null;
        }
    }
    
    /**
     * Convertit du HTML en éléments docx avec formatage préservé
     * Gère les balises : <b>, <strong>, <i>, <em>, <u>, <p>, <div>, <ul>, <li>, <h1-6>, <br>
     */
    private convertHtmlToDocxElements(html: string): Paragraph[] {
        const paragraphs: Paragraph[] = [];
        
        // Créer un élément DOM temporaire pour parser le HTML
        const tempDiv = document.createElement('div');
        tempDiv.innerHTML = html.trim();
        
        // Fonction récursive pour extraire les TextRun avec formatage
        const extractTextRuns = (node: Node, parentStyles: { bold?: boolean, italic?: boolean, underline?: boolean } = {}): TextRun[] => {
            const runs: TextRun[] = [];
            
            node.childNodes.forEach(child => {
                if (child.nodeType === Node.TEXT_NODE) {
                    // Noeud texte : créer un TextRun avec les styles hérités
                    const text = child.textContent?.trim();
                    if (text && text.length > 0) {
                        runs.push(new TextRun({
                            text: child.textContent || '',
                            bold: parentStyles.bold,
                            italics: parentStyles.italic,
                            underline: parentStyles.underline ? {} : undefined
                        }));
                    }
                } else if (child.nodeType === Node.ELEMENT_NODE) {
                    const element = child as HTMLElement;
                    const tagName = element.tagName.toLowerCase();
                    
                    // Déterminer les styles en fonction de la balise
                    const newStyles = { ...parentStyles };
                    
                    if (tagName === 'b' || tagName === 'strong') {
                        newStyles.bold = true;
                    }
                    if (tagName === 'i' || tagName === 'em') {
                        newStyles.italic = true;
                    }
                    if (tagName === 'u') {
                        newStyles.underline = true;
                    }
                    
                    if (tagName === 'br') {
                        // Saut de ligne : ajouter un espace
                        runs.push(new TextRun({ text: ' ', break: 1 }));
                    } else {
                        // Récursion pour les enfants
                        runs.push(...extractTextRuns(element, newStyles));
                    }
                }
            });
            
            return runs;
        };
        
        // Parcourir les éléments de premier niveau
        tempDiv.childNodes.forEach(node => {
            if (node.nodeType === Node.TEXT_NODE) {
                // Texte direct : créer un paragraphe simple
                const text = node.textContent?.trim();
                if (text && text.length > 0) {
                    paragraphs.push(new Paragraph({
                        children: [new TextRun(text)],
                        spacing: { after: 100 }
                    }));
                }
            } else if (node.nodeType === Node.ELEMENT_NODE) {
                const element = node as HTMLElement;
                const tagName = element.tagName.toLowerCase();
                
                if (tagName === 'p' || tagName === 'div') {
                    // Paragraphe ou div : extraire les TextRuns
                    const runs = extractTextRuns(element);
                    if (runs.length > 0) {
                        paragraphs.push(new Paragraph({
                            children: runs,
                            spacing: { after: 200 }
                        }));
                    }
                } else if (tagName === 'ul') {
                    // Liste non ordonnée : traiter chaque <li> DIRECT (pas les sous-listes)
                    Array.from(element.children).forEach(child => {
                        if (child.tagName.toLowerCase() === 'li') {
                            const li = child as HTMLElement;
                            
                            // Extraire le texte en excluant les sous-listes
                            const textContent: Node[] = [];
                            li.childNodes.forEach(node => {
                                if (node.nodeType === Node.TEXT_NODE || 
                                    (node.nodeType === Node.ELEMENT_NODE && 
                                     !['ul', 'ol'].includes((node as HTMLElement).tagName.toLowerCase()))) {
                                    textContent.push(node);
                                }
                            });
                            
                            // Créer un élément temporaire pour extraire les TextRuns du contenu direct
                            const tempLi = document.createElement('div');
                            textContent.forEach(n => tempLi.appendChild(n.cloneNode(true)));
                            const runs = extractTextRuns(tempLi);
                            
                            if (runs.length > 0) {
                                paragraphs.push(new Paragraph({
                                    children: runs,
                                    spacing: { after: 100 },
                                    bullet: { level: 0 }  // ✅ Utilise le système de bullets natif de Word
                                }));
                            }
                            
                            // Traiter récursivement les sous-listes
                            li.querySelectorAll(':scope > ul, :scope > ol').forEach(subList => {
                                if (subList.tagName.toLowerCase() === 'ul') {
                                    Array.from(subList.children).forEach(subChild => {
                                        if (subChild.tagName.toLowerCase() === 'li') {
                                            const subRuns = extractTextRuns(subChild as HTMLElement);
                                            if (subRuns.length > 0) {
                                                paragraphs.push(new Paragraph({
                                                    children: subRuns,
                                                    spacing: { after: 100 },
                                                    bullet: { level: 1 }  // ✅ Niveau 2 indenté
                                                }));
                                            }
                                        }
                                    });
                                }
                            });
                        }
                    });
                } else if (tagName === 'ol') {
                    // Liste ordonnée : traiter chaque <li> DIRECT avec numérotation native
                    Array.from(element.children).forEach(child => {
                        if (child.tagName.toLowerCase() === 'li') {
                            const li = child as HTMLElement;
                            
                            // Extraire le texte en excluant les sous-listes
                            const textContent: Node[] = [];
                            li.childNodes.forEach(node => {
                                if (node.nodeType === Node.TEXT_NODE || 
                                    (node.nodeType === Node.ELEMENT_NODE && 
                                     !['ul', 'ol'].includes((node as HTMLElement).tagName.toLowerCase()))) {
                                    textContent.push(node);
                                }
                            });
                            
                            const tempLi = document.createElement('div');
                            textContent.forEach(n => tempLi.appendChild(n.cloneNode(true)));
                            const runs = extractTextRuns(tempLi);
                            
                            if (runs.length > 0) {
                                paragraphs.push(new Paragraph({
                                    children: runs,
                                    spacing: { after: 100 },
                                    numbering: { reference: 'default-numbering', level: 0 }  // ✅ Numérotation native
                                }));
                            }
                        }
                    });
                } else if (tagName.match(/^h[1-6]$/)) {
                    // Titres : convertir en heading
                    const level = parseInt(tagName[1]) as 1 | 2 | 3 | 4 | 5 | 6;
                    const headingLevels = [
                        HeadingLevel.HEADING_1,
                        HeadingLevel.HEADING_2,
                        HeadingLevel.HEADING_3,
                        HeadingLevel.HEADING_4,
                        HeadingLevel.HEADING_5,
                        HeadingLevel.HEADING_6
                    ];
                    
                    const runs = extractTextRuns(element);
                    if (runs.length > 0) {
                        paragraphs.push(new Paragraph({
                            children: runs,
                            heading: headingLevels[level - 1],
                            spacing: { before: 400, after: 200 }
                        }));
                    }
                } else {
                    // Autre balise : extraire les TextRuns directement
                    const runs = extractTextRuns(element);
                    if (runs.length > 0) {
                        paragraphs.push(new Paragraph({
                            children: runs,
                            spacing: { after: 100 }
                        }));
                    }
                }
            }
        });
        
        // Si aucun paragraphe n'a été créé, créer un paragraphe simple avec le texte brut
        if (paragraphs.length === 0) {
            const cleanText = this.stripHtml(html);
            if (cleanText.trim()) {
                paragraphs.push(new Paragraph({
                    children: [new TextRun(cleanText)],
                    spacing: { after: 100 }
                }));
            }
        }
        
        return paragraphs;
    }
    
    /**
     * Supprime les balises HTML d'une chaîne (fallback)
     */
    private stripHtml(html: string): string {
        const tmp = document.createElement('div');
        tmp.innerHTML = html;
        return tmp.textContent || tmp.innerText || '';
    }
    
    /**
     * Convertit le graphique Plotly en image PNG pour l'export
     * @param clone Element HTML cloné contenant la carte
     * @param index Index du bâtiment
     */
    private async convertPlotlyChartToImage(clone: HTMLElement, index: number): Promise<void> {
        try {
            // Trouver le div du graphique radar dans le DOM original (pas le clone)
            const radarChartDiv = document.getElementById(`radar-chart-${index}`);
            
            // Vérifier si le graphique Plotly existe
            if (radarChartDiv && radarChartDiv.querySelector('.plotly')) {
                // Convertir le graphique Plotly en image PNG (data URL)
                const imageDataUrl = await Plotly.toImage(radarChartDiv, {
                    format: 'png',
                    width: 800,
                    height: 600
                });
                
                // Trouver le div correspondant dans le clone
                const cloneRadarDiv = clone.querySelector(`#radar-chart-${index}`);
                if (cloneRadarDiv) {
                    // Remplacer le contenu du div par une balise img avec la data URL
                    cloneRadarDiv.innerHTML = `
                        <img src="${imageDataUrl}" 
                             alt="Graphique radar des notes" 
                             style="max-width: 100%; height: auto; display: block; margin: 0 auto;" />
                    `;
                }
            }
        } catch (error) {
            console.warn('Impossible de convertir le graphique Plotly en image:', error);
            // En cas d'erreur, le graphique sera simplement absent de l'export
            // (meilleur que de bloquer tout l'export)
        }
    }
    
    /**
     * Groupe les conseils par kind_name (extrait du préfixe [Kind Name] dans le paramName)
     */
    private groupAdvicesByKind(advices: Array<{ type: 'normal' | 'greyed' | 'inconnu', content: string, paramName?: string }>): Map<string, Array<{ type: 'normal' | 'greyed' | 'inconnu', content: string }>> {
        const grouped = new Map<string, Array<{ type: 'normal' | 'greyed' | 'inconnu', content: string }>>();

        advices.forEach(advice => {
            // Extraire le kind_name du nom du paramètre (format: "[Kind Name] param")
            let kindName = 'Autres';
            
            if (advice.paramName) {
                const match = advice.paramName.match(/^\[([^\]]+)\]/);
                kindName = match ? match[1] : 'Autres';
            }
            
            if (!grouped.has(kindName)) {
                grouped.set(kindName, []);
            }
            
            grouped.get(kindName)!.push({ type: advice.type, content: advice.content });
        });
        
        return grouped;
    }
    
    /**
     * Extrait les divs d'un contenu HTML.
     *
     * `DOMParser` et non `div.innerHTML` : un `<div>` détaché reçoit bien le
     * balisage, mais le navigateur y **charge les images** — donc exécute un
     * `<img src=x onerror=…>`. Le document rendu par `DOMParser` est inerte.
     * Cela ne protège que l'étape de LECTURE : cet écran réinjecte ensuite ces
     * blocs par `innerHTML`, et c'est ce qui reste à retirer en le faisant
     * converger vers `app-identity-card`, qui rend les rubriques en texte.
     */
    private extractDivsFromHtml(html: string): string[] {
        if (!html || html.trim() === '' || html === '-1') {
            return [];
        }

        const divs: string[] = [];
        const doc = new DOMParser().parseFromString(html.trim(), 'text/html');

        // Extraire toutes les divs de premier niveau
        const divElements = doc.body.querySelectorAll(':scope > div');
        divElements.forEach(div => {
            divs.push(div.outerHTML.trim());
        });

        return divs;
    }
    
    /**
     * Classe les conseils d'un bâtiment en trois états — et le troisième compte.
     *
     * **Le défaut corrigé.** Ce tri se faisait par **égalité stricte de chaînes
     * HTML** entre le bâtiment et son jumeau `_POT` : une mise en forme servait
     * de donnée. Et, surtout, sans jumeau `_POT` rien n'était jamais grisé —
     * la cinquantaine de recommandations que la méthode retient se présentait
     * alors comme entièrement active, sans qu'un mot le dise.
     *
     * Le tri reste ici une comparaison de chaînes, faute d'inventaire serveur
     * accessible depuis cet écran (il est par kind, et cet écran croise
     * jusqu'à tous les kinds). Mais le troisième état existe désormais :
     * `inconnu` signifie « on ne sait pas », et la carte l'écrit en toutes
     * lettres au lieu de présenter la liste comme triée.
     *
     * L'écran `singularv2` (`/app/batdata/analyse/singularv2`), lui, consomme
     * l'inventaire serveur `POST /v1/calculationconseils` par le composant
     * partagé `app-identity-card` : c'est le chemin à préférer.
     */
    private getFilteredAdvices(building: BuildingComparisonData): Array<{ type: 'normal' | 'greyed' | 'inconnu', content: string, paramName?: string }> {
        const advices: Array<{ type: 'normal' | 'greyed' | 'inconnu', content: string, paramName?: string }> = [];

        // Déterminer la source des paramètres
        const paramsToCheck = this.filterService.kind_id === -1
            ? Object.keys(building.actualAdvices)  // Tous les paramètres avec préfixe [Kind]
            : this.adviceParameters;                // Paramètres du kind actuel

        paramsToCheck.forEach(param => {
            const actualAdvice = building.actualAdvices[param];
            const potentialAdvice = building.potentialAdvices[param];

            // Extraire les divs de chaque conseil
            const actualDivs = this.extractDivsFromHtml(actualAdvice || '');
            const potentialDivs = this.extractDivsFromHtml(potentialAdvice || '');

            // Comparer chaque div du conseil réel
            actualDivs.forEach(actualDiv => {
                if (!building.hasPotential) {
                    // Aucun jumeau : la comparaison n'a PAS eu lieu. Ce n'est
                    // ni « applicable » ni « non applicable ».
                    advices.push({ type: 'inconnu', content: actualDiv, paramName: param });
                    return;
                }

                // Comparaison stricte : la div existe-t-elle identiquement dans le potentiel ?
                const existsInPotential = potentialDivs.some(potDiv => potDiv === actualDiv);

                if (existsInPotential) {
                    // Div identique dans les deux → conseil grisé (non applicable)
                    advices.push({
                        type: 'greyed',
                        content: actualDiv,
                        paramName: param  // Pour extraction du kind_name si kind_id == -1
                    });
                } else {
                    // Div absente du potentiel → conseil normal (à appliquer)
                    advices.push({
                        type: 'normal',
                        content: actualDiv,
                        paramName: param
                    });
                }
            });
        });

        return advices;
    }
    
    /**
     * Filtre et prépare les alertes pour affichage
     * Note: Pas de gestion kind_id == -1 car le backend renvoie déjà toutes les inputs
     * 
     * LOGIQUE:
     * - Affiche TOUJOURS l'alerte réelle si elle existe
     * - Affiche l'alerte potentielle SEULEMENT si elle existe ET qu'elle est différente de la réelle
     */
    private getFilteredAlerts(building: BuildingComparisonData): Array<{ content: string, potentialContent?: string }> {
        const alerts: Array<{ content: string, potentialContent?: string }> = [];
        
        this.alertParameters.forEach(param => {
            const actualAlert = building.actualAlerts[param];
            const potentialAlert = building.potentialAlerts[param];
            
            // Vérifier si l'alerte réelle existe (pas null, pas vide, pas '-1')
            const hasActual = actualAlert && actualAlert.trim() !== '' && actualAlert !== '-1';
            const hasPotential = potentialAlert && potentialAlert.trim() !== '' && potentialAlert !== '-1';
            
            if (hasActual) {
                // Toujours afficher l'alerte réelle si elle existe
                const alert: { content: string, potentialContent?: string } = {
                    content: actualAlert.trim()
                };
                
                // Ajouter la version potentielle SEULEMENT si elle existe ET qu'elle est différente
                if (hasPotential && potentialAlert.trim() !== actualAlert.trim()) {
                    alert.potentialContent = potentialAlert.trim();
                }
                
                alerts.push(alert);
            }
        });
        
        return alerts;
    }
    
    /**
     * La valeur courante d'un jeton de couleur.
     *
     * Plotly n'accepte qu'une couleur littérale : lire le jeton au moment du
     * dessin est la seule façon de suivre le thème sans recopier un
     * hexadécimal ici. **N'appeler que sur `--app-quality-*` et
     * `--app-chart-1..8`** : ce sont les seuls jetons dont la valeur est une
     * couleur littérale dans les deux modes — les jetons de statut passent par
     * `color-mix()` en sombre, que Plotly ne sait pas lire.
     */
    private jetonCouleur(nom: string): string {
        return getComputedStyle(document.documentElement)
            .getPropertyValue(nom).trim() || 'transparent';
    }

    /** Le même jeton, avec une opacité — calculée, jamais écrite en dur. */
    private teinteJeton(nom: string, alpha: number): string {
        const brut = this.jetonCouleur(nom);
        const m = /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.exec(brut);
        if (!m) { return brut; }
        let h = m[1];
        if (h.length === 3) { h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2]; }
        const r = parseInt(h.slice(0, 2), 16);
        const g = parseInt(h.slice(2, 4), 16);
        const b = parseInt(h.slice(4, 6), 16);
        return `rgba(${r}, ${g}, ${b}, ${alpha})`;
    }

    /**
     * Écrit, sous un graphique, le décompte des critères non évalués.
     *
     * *Une absence silencieuse est un mensonge.* Un axe écarté du radar doit
     * se compter et se nommer, sinon le lecteur croit avoir vu le bâtiment en
     * entier. `textContent` et non `innerHTML` : les libellés viennent de
     * noms de colonnes d'un classeur.
     */
    private ecrireNonEvalues(index: number, reels: string[], potentiels: string[]): void {
        const hote = document.getElementById(`radar-non-evalues-${index}`);
        if (!hote) { return; }
        hote.textContent = '';
        const ligne = (texte: string) => {
            const p = document.createElement('p');
            // `ui-state--empty` vient de la feuille globale : elle s'applique à
            // du balisage injecté, là où une classe de composant n'irait pas.
            p.className = 'ui-state ui-state--empty';
            p.style.textAlign = 'left';
            p.textContent = texte;
            hote.appendChild(p);
        };
        if (reels.length > 0) {
            ligne(`${reels.length} critère(s) non évalué(s), absent(s) du graphique : `
                + `${reels.join(', ')}.`);
        }
        if (potentiels.length > 0) {
            ligne(`${potentiels.length} critère(s) non évalué(s) sur le potentiel, `
                + `laissé(s) en trou dans le polygone : ${potentiels.join(', ')}.`);
        }
    }

    /**
     * Crée uniquement le radar chart (appelé après génération de la carte d'identité)
     */
    private createRadarChartOnly(
        building: BuildingComparisonData,
        index: number
    ) {
        const chartContainer = document.getElementById(`radar-chart-${index}`);
        if (!chartContainer) {
            console.error(`Conteneur radar-chart-${index} introuvable`);
            return;
        }
        
        // Préparer les données pour le radar chart.
        //
        // La sentinelle `-1` dit « non évalué » : un tel axe n'est PAS tracé.
        // Une valeur absente non plus — l'ancien `|| 0`, avec un axe radial
        // borné à [1, 4], la rognait à `1`, c'est-à-dire la meilleure note.
        // Les deux cas sont écartés, puis comptés et nommés sous le graphique.
        const nonEvaluee = (v: number | null | undefined): boolean =>
            v === null || v === undefined || Number.isNaN(Number(v)) || Number(v) === -1;

        const filteredData = this.noteParameters
            .map((param) => ({
                param,
                actual: building.actualValues[param],
                potential: building.potentialValues[param]
            }))
            .filter(item => !nonEvaluee(item.actual));

        const ecartes = this.noteParameters.filter(p => nonEvaluee(building.actualValues[p]));
        const potentielEcartes = building.hasPotential
            ? filteredData.filter(item => nonEvaluee(item.potential)).map(item => item.param)
            : [];

        // Le décompte vit dans le DOM, à côté du graphique : il suit donc le
        // clone de l'export HTML et la rasterisation du PDF, là où une
        // annotation Plotly disparaîtrait avec l'image.
        this.ecrireNonEvalues(index, ecartes, potentielEcartes);

        // Si aucune donnée valide, afficher un message
        if (filteredData.length === 0) {
            // État vide du socle : `ui-state` vient de la feuille GLOBALE, non
            // encapsulée, et s'applique donc à du balisage injecté. Les deux
            // `color: #6c757d` en dur ont disparu avec.
            chartContainer.innerHTML = `
                <div class="ui-state ui-state--empty">
                    <strong>📊 Analyse indisponible</strong>
                    <span>${ecartes.length > 0
                        ? `Aucun critère évalué : les ${ecartes.length} critères de notation de ce bâtiment valent « non évalué ».`
                        : 'Aucune donnée de notation disponible pour ce bâtiment'}</span>
                </div>
            `;
            return;
        }

        const categories = filteredData.map(item => item.param);
        // `null` et non `0` : un trou reste un trou, et Plotly ne le relie pas.
        const actualValues = filteredData.map(item => nonEvaluee(item.actual) ? null : Number(item.actual));
        const potentialValues = filteredData.map(item => nonEvaluee(item.potential) ? null : Number(item.potential));

        // Fermer le polygone
        const closedCategories = [...categories, categories[0]];
        const closedActual = [...actualValues, actualValues[0]];
        const closedPotential = [...potentialValues, potentialValues[0]];

        // Créer les traces
        const traces: any[] = [];

        // Trace 1: Valeurs réelles
        traces.push({
            type: 'scatterpolar',
            r: closedActual,
            theta: closedCategories,
            fill: 'toself',
            connectgaps: false,
            name: 'Valeurs réelles',
            line: { color: this.jetonCouleur('--app-chart-1'), width: 2 },
            fillcolor: this.teinteJeton('--app-chart-1', 0.2)
        });

        // Trace 2: Valeurs potentielles (si disponibles)
        if (building.hasPotential) {
            traces.push({
                type: 'scatterpolar',
                r: closedPotential,
                theta: closedCategories,
                fill: 'toself',
                connectgaps: false,
                name: 'Valeurs potentielles',
                line: { color: this.jetonCouleur('--app-chart-3'), width: 2 },
                fillcolor: this.teinteJeton('--app-chart-3', 0.2)
            });
        }

        // Calculer la plage pour l'axe radial
        const minValue = 1;
        const maxValue = 4;

        // Ajouter des traces de fond (anneaux colorés)
        function makeBackgroundTracePoly(rMin: number, rMax: number, color: string) {
            return {
                type: 'scatterpolar',
                r: [...Array(closedCategories.length).fill(rMax), rMax, ...Array(closedCategories.length).fill(rMin), rMin],
                theta: [...closedCategories, closedCategories[0], ...closedCategories.slice().reverse(), closedCategories[0]],
                fill: 'toself',
                fillcolor: color,
                line: { width: 0 },
                hoverinfo: 'skip',
                showlegend: false
            };
        }

        // L'échelle de qualité du socle, de la meilleure note à la pire. Étaient
        // quatre `rgba()` en dur — les mêmes quatre couleurs que les jetons,
        // recopiées, donc aveugles au thème et au mode sombre.
        const backgroundTraces = [
            makeBackgroundTracePoly(3.5, 4, this.teinteJeton('--app-quality-worst', 0.5)),
            makeBackgroundTracePoly(2.5, 3.5, this.teinteJeton('--app-quality-poor', 0.5)),
            makeBackgroundTracePoly(1.5, 2.5, this.teinteJeton('--app-quality-good', 0.5)),
            makeBackgroundTracePoly(1, 1.5, this.teinteJeton('--app-quality-best', 0.5))
        ];

        backgroundTraces.forEach(trace => { trace.showlegend = false; });
        traces.forEach(trace => {
            if(trace.line) trace.line.width = 3;
        });
        const allTraces = [...backgroundTraces, ...traces];

        const layout = {
            title: {
                text: building.hasPotential ? '' : '⚠️ Pas de données potentielles',
                font: { size: 14 }
            },
            polar: {
                radialaxis: {
                    visible: true,
                    range: [minValue, maxValue],
                    title: { text: 'Notes' },
                    layer: 'below traces',
                }
            },
            height: 450,
            margin: { t: 50, b: 50, l: 50, r: 50 },
            showlegend: true,
            legend: {
                orientation: 'h',
                y: -0.15
            }
        };
        
        const config = {
            responsive: true,
            displayModeBar: true,
            modeBarButtonsToRemove: ['pan2d', 'lasso2d']
        };
        
        try {
            Plotly.newPlot(`radar-chart-${index}`, allTraces, layout, config);
        } catch (error) {
            console.error(`Erreur création radar chart ${index}:`, error);
        }
    }

    /**
     * Réinitialise les graphiques
     */
    clearCharts() {
        this.buildingsData = [];
        const container = document.getElementById('plotly-charts');
        if (container) {
            container.innerHTML = '';
        }
    }
}

// Interfaces pour les données de bâtiments
interface BuildingRecord {
    id: number;
    idSite: string;
    idBatiment: string;
    idSection: string;
    noteValues: { [param: string]: number | null };
}

interface BuildingAdminData {
    nomEtablissement: string | null;
    usage: string | null;
    adresse: string | null;
    commune: string | null;
    gestionnaire: string | null;
    anneeConstruction: string | null;
    nombreOccupants: string | null;
    surface: string | null;
    photo: string | null;
}

interface BuildingComparisonData {
    id: number;
    idSite: string;
    idBatiment: string;
    idSection: string;
    actualValues: { [param: string]: number | null };
    potentialValues: { [param: string]: number | null };
    hasPotential: boolean;
    adminData: BuildingAdminData | null;
    actualAdvices: { [param: string]: string | null };
    potentialAdvices: { [param: string]: string | null };
    actualAlerts: { [param: string]: string | null };
    potentialAlerts: { [param: string]: string | null };
}
