import { Component, ElementRef, ViewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { CadricielService } from '@cadriciel/core';
import { User } from '@cadriciel/core';
import { UserService } from '@cadriciel/core';
import { KindService } from '../../../../services/kind_service';
import { FilterService } from '../../../../shared/filter_service';
import { GroupService } from '../../../../services/group_service';
import { BackendRequestManager } from '../../../../shared/backend-request-manager';
import { BatService } from '../../../../services/bat_service';
import { MultiServiceManager } from '../../../../shared/recursive_call_manager';
import { BuildingApiService } from '../../../../services/building_api_service';
import { MapService } from '../../../../services/map_service';
import { GroupKindSelectorComponent } from '../../../../shared/group-kind-selector/group-kind-selector.component';

//@ts-ignore
import * as Plotly from 'plotly.js-dist-min';

interface StatisticalData {
    min: number;
    max: number;
    mean: number;
    median: number;
    q1: number;
    q3: number;
    count: number;
    valid_count: number;
    null_count: number;
    categories: {
        incomplets: number;
        tres_bons: number;
        bons: number;
        mauvais: number;
        tres_mauvais: number;
    };
}

interface ParameterStats {
    no_filter: StatisticalData;
    principal_filter: StatisticalData | null;
    secondaire_filter: StatisticalData | null;
}

@Component({
    standalone: true,
    imports: [CommonModule, FormsModule, GroupKindSelectorComponent],
    templateUrl: './frontend-analyse.component.html',
    styleUrls: ['./frontend-analyse.component.scss']
})
export class FrontendAnalyseComponent {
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
    
    // Données statistiques calculées côté frontend
    statisticsData: { [paramName: string]: ParameterStats } = {};
    
    // Données brutes pour générer les camemberts
    rawData: { 
        no_filter: { [paramName: string]: number[] },
        principal_filter: { [paramName: string]: number[] } | null,
        secondaire_filter: { [paramName: string]: number[] } | null
    } = { no_filter: {}, principal_filter: null, secondaire_filter: null };
    
    isLoading: boolean = false;
    isLoadingParameters: boolean = false;
    errorMessage: string = '';
    
    // État des filtres hérités (lecture seule)
    hasInheritedFilters: boolean = false;
    
    // Progress tracking
    public progress: { value: number; text: string; header: string } = {
        value: 0,
        text: '',
        header: 'Analyse en cours'
    };
    
    private multiServiceManager: MultiServiceManager | null = null;

    ngOnInit() {
        // Nettoie toutes les requêtes en attente au démarrage
        this.backendRequestManager.clean();
            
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
        this.statisticsData = {};
        this.availableParameters = [];
        this.inputParameters = [];
        this.calculatedParameters = [];
        
        // Réinitialiser les états
        this.isLoading = false;
        this.isLoadingParameters = false;
        this.errorMessage = '';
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
                
                // Ne garder que les valeurs calculées numériques pour l'analyse statistique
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
     * Retourne la liste des paramètres analysés
     */
    getAnalyzedParameters(): string[] {
        return Object.keys(this.statisticsData);
    }

    /**
     * Compte le nombre total d'enregistrements (sans filtre)
     */
    getTotalRecordsCount(): number {
        const params = this.getAnalyzedParameters();
        return params.length > 0 ? this.statisticsData[params[0]].no_filter.count : 0;
    }

    /**
     * Compte le nombre d'enregistrements après filtre principal
     */
    getPrincipalFilteredCount(): number {
        const params = this.getAnalyzedParameters();
        if (params.length > 0 && this.statisticsData[params[0]].principal_filter) {
            return this.statisticsData[params[0]].principal_filter!.count;
        }
        return 0;
    }

    /**
     * Compte le nombre d'enregistrements après filtre secondaire
     */
    getSecondaireFilteredCount(): number {
        const params = this.getAnalyzedParameters();
        if (params.length > 0 && this.statisticsData[params[0]].secondaire_filter) {
            return this.statisticsData[params[0]].secondaire_filter!.count;
        }
        return 0;
    }

    /**
     * Lance l'analyse statistique côté frontend
     */
    async analyzeStatistics() {
        if (!this.hasInheritedFilters) {
            this.errorMessage = 'Configuration manquante';
            return;
        }

        this.isLoading = true;
        this.errorMessage = '';
        this.statisticsData = {};
        
        try {
            // Utiliser les paramètres numériques disponibles
            const parametersToAnalyze = this.availableParameters.length > 0 
                ? this.availableParameters 
                : ['surface_habitable', 'nb_pieces']; // Fallback
            
            console.log('🔍 Analyse frontend des paramètres:', parametersToAnalyze);
            
            // Étape 1: Récupérer toutes les données sans filtre
            this.progress.header = 'Récupération des données';
            this.progress.text = 'Chargement de tous les enregistrements...';
            this.progress.value = 0;
            
            const allData = await this.fetchDataWithFilters(parametersToAnalyze, [], []);
            
            // Étape 2: Récupérer les données avec filtre principal si applicable
            this.progress.text = 'Application du filtre principal...';
            this.progress.value = 33;
            
            let principalData: { [param: string]: number[] } | null = null;
            if (this.filterService.filtrePrincipal.length > 0) {
                principalData = await this.fetchDataWithFilters(
                    parametersToAnalyze, 
                    this.filterService.filtrePrincipal, 
                    []
                );
            }
            
            // Étape 3: Récupérer les données avec filtre secondaire si applicable
            this.progress.text = 'Application du filtre secondaire...';
            this.progress.value = 66;
            
            let secondaireData: { [param: string]: number[] } | null = null;
            if (this.filterService.filtreSecondaire.length > 0) {
                secondaireData = await this.fetchDataWithFilters(
                    parametersToAnalyze, 
                    this.filterService.filtrePrincipal,
                    this.filterService.filtreSecondaire
                );
            }
            
            // Étape 4: Stocker les données brutes et calculer les statistiques pour chaque paramètre
            this.progress.header = 'Calcul des statistiques';
            this.progress.text = 'Calcul des moyennes, médianes, quartiles...';
            this.progress.value = 90;
            
            // Stocker les données brutes pour les camemberts
            this.rawData = {
                no_filter: allData,
                principal_filter: principalData,
                secondaire_filter: secondaireData
            };
            
            for (const param of parametersToAnalyze) {
                this.statisticsData[param] = {
                    no_filter: this.calculateStatistics(allData[param]),
                    principal_filter: principalData ? this.calculateStatistics(principalData[param]) : null,
                    secondaire_filter: secondaireData ? this.calculateStatistics(secondaireData[param]) : null
                };
            }
            
            console.log('✅ Statistiques calculées:', this.statisticsData);
            
            // Étape 5: Générer les graphiques
            this.progress.text = 'Génération des graphiques...';
            this.progress.value = 100;
            
            setTimeout(() => {
                this.generatePlotlyCharts();
                this.isLoading = false;
            }, 100);
            
        } catch (error) {
            console.error('❌ Erreur lors de l\'analyse:', error);
            this.errorMessage = 'Erreur lors de l\'analyse des données';
            this.isLoading = false;
        }
    }

    /**
     * Récupère les données avec les filtres spécifiés
     */
    private async fetchDataWithFilters(
        parameters: string[],
        filtrePrincipal: any[],
        filtreSecondaire: any[]
    ): Promise<{ [param: string]: number[] }> {
        // Créer un FilterService temporaire avec les filtres spécifiés
        const tempFilterService = Object.create(this.filterService);
        tempFilterService.filtrePrincipal = filtrePrincipal;
        tempFilterService.filtreSecondaire = filtreSecondaire;
        
        const tempManager = new MultiServiceManager(
            this.batService,
            this.buildingApiService,
            undefined as any,
            this.mapService,
            tempFilterService,
            this.backendRequestManager
        );
        
        const data: { [param: string]: number[] } = {};
        parameters.forEach(param => {
            data[param] = [];
        });
        
        const tempProgress = { value: 0, text: '', header: '' };
        
        await tempManager.applyToSubValues(
            parameters,
            (values: (string | number | null)[]) => {
                if (values && values.length > 0) {
                    parameters.forEach((param, idx) => {
                        const value = values[idx];
                        if (value !== null && value !== undefined && typeof value === 'number') {
                            data[param].push(value);
                        }
                    });
                }
            },
            [],
            [],
            tempProgress,
            true
        );
        
        await this.backendRequestManager.waitForAllRequestsToComplete();
        
        return data;
    }

    /**
     * Calcule les statistiques d'un tableau de nombres
     */
    private calculateStatistics(values: number[]): StatisticalData {
        // Exclure les valeurs NaN, Infinity ET -1 (valeurs non renseignées)
        const validValues = values.filter(v => !isNaN(v) && isFinite(v) && v !== -1);
        const sortedValues = [...validValues].sort((a, b) => a - b);
        
        const count = values.length;
        const valid_count = validValues.length;
        const null_count = count - valid_count;
        
        // Calculer les comptages par catégorie
        const categories = this.countByCategory(values);
        
        if (valid_count === 0) {
            return {
                min: 0,
                max: 0,
                mean: 0,
                median: 0,
                q1: 0,
                q3: 0,
                count,
                valid_count,
                null_count,
                categories: {
                    incomplets: categories['Incomplets'],
                    tres_bons: categories['Très bons'],
                    bons: categories['Bons'],
                    mauvais: categories['Mauvais'],
                    tres_mauvais: categories['Très mauvais']
                }
            };
        }
        
        // Min et Max
        const min = sortedValues[0];
        const max = sortedValues[valid_count - 1];
        
        // Moyenne
        const sum = validValues.reduce((acc, val) => acc + val, 0);
        const mean = sum / valid_count;
        
        // Médiane
        const median = this.getPercentile(sortedValues, 50);
        
        // Quartiles
        const q1 = this.getPercentile(sortedValues, 25);
        const q3 = this.getPercentile(sortedValues, 75);
        
        return {
            min,
            max,
            mean,
            median,
            q1,
            q3,
            count,
            valid_count,
            null_count,
            categories: {
                incomplets: categories['Incomplets'],
                tres_bons: categories['Très bons'],
                bons: categories['Bons'],
                mauvais: categories['Mauvais'],
                tres_mauvais: categories['Très mauvais']
            }
        };
    }

    /**
     * Génère le label pour une série avec comptages de bâtiments
     */
    private getFilterLabel(type: 'no_filter' | 'principal_filter' | 'secondaire_filter', paramName: string): string {
        const stats = this.statisticsData[paramName];
        
        if (type === 'no_filter') {
            const total = stats.no_filter.count;
            const excluded = stats.no_filter.null_count;
            return `Parc entier (${total} bâtiments, ${excluded} exclus)`;
        } else if (type === 'principal_filter' && stats.principal_filter) {
            const total = stats.principal_filter.count;
            const excluded = stats.principal_filter.null_count;
            return `Parc sélectionné par mots clés (${total} bâtiments, ${excluded} exclus)`;
        } else if (type === 'secondaire_filter' && stats.secondaire_filter) {
            const total = stats.secondaire_filter.count;
            const excluded = stats.secondaire_filter.null_count;
            return `Parc sélectionné sur les indicateurs numériques en plus des mots clés (${total} bâtiments, ${excluded} exclus)`;
        }
        
        return '';
    }

    /**
     * Formate un label pour la légende avec retour à la ligne automatique
     */
    private wrapLegendText(text: string, maxLineLength: number = 40): string {
        if (text.length <= maxLineLength) return text;
        
        const words = text.split(' ');
        const lines: string[] = [];
        let currentLine = '';
        
        words.forEach(word => {
            if ((currentLine + ' ' + word).trim().length <= maxLineLength) {
                currentLine = currentLine ? currentLine + ' ' + word : word;
            } else {
                if (currentLine) lines.push(currentLine);
                currentLine = word;
            }
        });
        
        if (currentLine) lines.push(currentLine);
        
        // Utiliser <br> pour les retours à la ligne dans Plotly
        return lines.join('<br>');
    }

    /**
     * Calcule un percentile d'un tableau trié
     */
    private getPercentile(sortedValues: number[], percentile: number): number {
        if (sortedValues.length === 0) return 0;
        
        const index = (percentile / 100) * (sortedValues.length - 1);
        const lower = Math.floor(index);
        const upper = Math.ceil(index);
        const weight = index - lower;
        
        if (lower === upper) {
            return sortedValues[lower];
        }
        
        return sortedValues[lower] * (1 - weight) + sortedValues[upper] * weight;
    }

    /**
     * Génère les graphiques Plotly pour tous les paramètres
     */
    generatePlotlyCharts() {
        // D'abord créer le radar chart global
        this.createRadarChart();
        
        // Puis créer les graphiques individuels
        setTimeout(() => {
            this.createIndividualCharts();
        }, 100);
    }

    /**
     * Crée les graphiques individuels pour chaque paramètre
     */
    createIndividualCharts() {
        const parameters = this.getAnalyzedParameters();
        
        parameters.forEach((param, index) => {
            setTimeout(() => {
                this.createComparisonChart(param, index);
            }, index * 100);
        });
    }

    /**
     * Crée un radar chart comparatif avec les moyennes de tous les indicateurs
     */
    createRadarChart() {
        const container = document.getElementById('plotly-charts');
        if (!container) {
            console.error('Container plotly-charts introuvable');
            return;
        }
        
        const parameters = this.getAnalyzedParameters();
        if (parameters.length === 0) return;
        
        // Créer un div pour ce graphique
        const radarDiv = document.createElement('div');
        radarDiv.id = 'radar-chart-global';
        radarDiv.style.marginBottom = '40px';
        radarDiv.style.border = '2px solid #dee2e6';
        radarDiv.style.borderRadius = '8px';
        radarDiv.style.backgroundColor = '#fff';
        radarDiv.style.padding = '20px';
        container.appendChild(radarDiv);
        
        // Filtrer les paramètres : exclure ceux où TOUTES les valeurs (sans filtre) sont -1
        const validParams = parameters.filter(param => {
            const stats = this.statisticsData[param];
            // Garder le paramètre si au moins une valeur valide existe (valid_count > 0)
            return stats.no_filter.valid_count > 0;
        });
        
        if (validParams.length === 0) {
            radarDiv.innerHTML = `
                <div style="text-align: center; padding: 40px;">
                    <h5 style="color: #6c757d;">📊 Analyse indisponible</h5>
                    <p style="color: #6c757d; margin-top: 10px;">Aucune donnée de notation disponible</p>
                </div>
            `;
            return;
        }
        
        // Préparer les données pour le radar chart (notes de 1 à 4)
        const categories = [...validParams, validParams[0]]; // Fermer le cercle
        
        // Collecter les moyennes pour chaque niveau de filtre (calculées sans les -1)
        const meanData: { [key: string]: number[] } = {
            no_filter: [],
            principal_filter: [],
            secondaire_filter: []
        };
        
        validParams.forEach(param => {
            const stats = this.statisticsData[param];
            
            // Moyenne sans filtre (déjà calculée en excluant les -1)
            meanData['no_filter'].push(stats.no_filter.mean);
            
            // Moyenne avec filtre principal (si disponible)
            if (stats.principal_filter && stats.principal_filter.valid_count > 0) {
                meanData['principal_filter'].push(stats.principal_filter.mean);
            }
            
            // Moyenne avec filtre secondaire (si disponible)
            if (stats.secondaire_filter && stats.secondaire_filter.valid_count > 0) {
                meanData['secondaire_filter'].push(stats.secondaire_filter.mean);
            }
        });
        
        // Fermer le cercle
        meanData['no_filter'].push(meanData['no_filter'][0]);
        if (meanData['principal_filter'].length > 0) {
            meanData['principal_filter'].push(meanData['principal_filter'][0]);
        }
        if (meanData['secondaire_filter'].length > 0) {
            meanData['secondaire_filter'].push(meanData['secondaire_filter'][0]);
        }
        
        // Créer les traces de fond (anneaux colorés) comme dans singular
        function makeBackgroundTracePoly(rMin: number, rMax: number, color: string) {
            return {
                type: 'scatterpolar',
                r: [...Array(categories.length).fill(rMax), rMax, ...Array(categories.length).fill(rMin), rMin],
                theta: [...categories, categories[0], ...categories.slice().reverse(), categories[0]],
                fill: 'toself',
                fillcolor: color,
                line: { width: 0 },
                hoverinfo: 'skip',
                showlegend: false
            };
        }
        
        const backgroundTraces = [
            makeBackgroundTracePoly(3.5, 4, 'rgba(231, 76, 60, 0.50)'),     // Rouge: Très mauvais
            makeBackgroundTracePoly(2.5, 3.5, 'rgba(243, 156, 18, 0.50)'),  // Orange: Mauvais
            makeBackgroundTracePoly(1.5, 2.5, 'rgba(241, 196, 15, 0.50)'),  // Jaune: Bons
            makeBackgroundTracePoly(1, 1.5, 'rgba(46, 204, 113, 0.50)')     // Vert: Très bons
        ];
        
        // Créer les traces de données avec labels personnalisés
        const firstParam = validParams[0];
        const dataTraces: any[] = [];
        
        if (meanData['no_filter'].length > 0) {
            dataTraces.push({
                type: 'scatterpolar',
                r: meanData['no_filter'],
                theta: categories,
                fill: 'toself',
                name: this.getFilterLabel('no_filter', firstParam),
                line: { color: '#3498db', width: 3 },
                fillcolor: 'rgba(52, 152, 219, 0.2)'
            });
        }
        
        if (meanData['principal_filter'].length > 0) {
            dataTraces.push({
                type: 'scatterpolar',
                r: meanData['principal_filter'],
                theta: categories,
                fill: 'toself',
                name: this.getFilterLabel('principal_filter', firstParam),
                line: { color: '#27ae60', width: 3 },
                fillcolor: 'rgba(39, 174, 96, 0.2)'
            });
        }
        
        if (meanData['secondaire_filter'].length > 0) {
            dataTraces.push({
                type: 'scatterpolar',
                r: meanData['secondaire_filter'],
                theta: categories,
                fill: 'toself',
                name: this.getFilterLabel('secondaire_filter', firstParam),
                line: { color: '#e74c3c', width: 3 },
                fillcolor: 'rgba(231, 76, 60, 0.2)'
            });
        }
        
        // Combiner les traces de fond et les traces de données
        const allTraces = [...backgroundTraces, ...dataTraces];
        
        const layout = {
            title: {
                text: '📊 Vue d\'ensemble - Moyennes de tous les indicateurs',
                font: { size: 18 }
            },
            polar: {
                radialaxis: {
                    visible: true,
                    range: [1, 4],
                    title: { text: 'Notes moyennes' },
                    layer: 'below traces'
                }
            },
            showlegend: true,
            legend: {
                orientation: 'h',
                y: -0.15
            },
            height: 600,
            margin: { t: 80, b: 100, l: 80, r: 80 }
        };
        
        Plotly.newPlot(radarDiv, allTraces, layout, { responsive: true });
    }

    /**
     * Crée un graphique de comparaison pour un paramètre
     */
    createComparisonChart(paramName: string, chartIndex: number) {
        this.createQuartilesChart(paramName, chartIndex);
        this.createPieCharts(paramName, chartIndex);
    }

    /**
     * Crée un boxplot pour un paramètre
     */
    createQuartilesChart(paramName: string, chartIndex: number) {
        const container = document.getElementById('plotly-charts');
        if (!container) return;
        
        const stats = this.statisticsData[paramName];
        if (!stats) return;
        
        // Créer un div pour ce graphique
        const chartDiv = document.createElement('div');
        chartDiv.id = `chart-${chartIndex}`;
        chartDiv.style.marginBottom = '30px';
        chartDiv.style.border = '1px solid #dee2e6';
        chartDiv.style.borderRadius = '8px';
        chartDiv.style.backgroundColor = '#fff';
        chartDiv.style.padding = '15px';
        container.appendChild(chartDiv);
        
        const traces: any[] = [];
        
        // Trace sans filtre avec label personnalisé formatté - utilise les données brutes SANS les -1
        if (this.rawData.no_filter[paramName]) {
            const validValues = this.rawData.no_filter[paramName].filter(v => v !== -1);
            if (validValues.length > 0) {
                traces.push({
                    type: 'box',
                    name: this.wrapLegendText(this.getFilterLabel('no_filter', paramName)),
                    y: validValues,  // Données brutes filtrées (sans -1)
                    boxmean: 'sd',
                    marker: { color: 'rgba(52, 152, 219, 0.7)' },
                    line: { color: 'rgba(52, 152, 219, 1)' }
                });
            }
        }
        
        // Trace avec filtre principal - utilise les données brutes SANS les -1
        if (this.rawData.principal_filter && this.rawData.principal_filter[paramName]) {
            const validValues = this.rawData.principal_filter[paramName].filter(v => v !== -1);
            if (validValues.length > 0) {
                traces.push({
                    type: 'box',
                    name: this.wrapLegendText(this.getFilterLabel('principal_filter', paramName)),
                    y: validValues,  // Données brutes filtrées (sans -1)
                    boxmean: 'sd',
                    marker: { color: 'rgba(46, 204, 113, 0.7)' },
                    line: { color: 'rgba(46, 204, 113, 1)' }
                });
            }
        }
        
        // Trace avec filtre secondaire - utilise les données brutes SANS les -1
        if (this.rawData.secondaire_filter && this.rawData.secondaire_filter[paramName]) {
            const validValues = this.rawData.secondaire_filter[paramName].filter(v => v !== -1);
            if (validValues.length > 0) {
                traces.push({
                    type: 'box',
                    name: this.wrapLegendText(this.getFilterLabel('secondaire_filter', paramName)),
                    y: validValues,  // Données brutes filtrées (sans -1)
                    boxmean: 'sd',
                    marker: { color: 'rgba(231, 76, 60, 0.7)' },
                    line: { color: 'rgba(231, 76, 60, 1)' }
                });
            }
        }
        
        const layout = {
            title: {
                text: `📦 ${paramName} - Distribution par quartiles`,
                font: { size: 16 }
            },
            xaxis: {
                showticklabels: false,  // Masquer les labels de l'axe X
                title: ''
            },
            yaxis: {
                title: 'Valeur',
                zeroline: false
            },
            showlegend: true,
            legend: {
                orientation: 'v',
                yanchor: 'middle',
                y: 0.5,
                xanchor: 'left',
                x: 1.02,
                font: { size: 11 }
            },
            height: 500,
            margin: { r: 250 }  // Marge droite augmentée pour la légende
        };
        
        Plotly.newPlot(chartDiv, traces, layout, { responsive: true });
    }

    /**
     * Catégorise une valeur selon les critères de performance
     */
    private categorizeValue(value: number): string {
        if (value === -1) return 'Incomplets';
        if (value <= 1.5) return 'Très bons';
        if (value <= 2.5) return 'Bons';
        if (value <= 3.5) return 'Mauvais';
        return 'Très mauvais';
    }

    /**
     * Compte les valeurs par catégorie
     */
    private countByCategory(values: number[]): { [category: string]: number } {
        const counts: { [category: string]: number } = {
            'Incomplets': 0,
            'Très bons': 0,
            'Bons': 0,
            'Mauvais': 0,
            'Très mauvais': 0
        };
        
        values.forEach(value => {
            const category = this.categorizeValue(value);
            counts[category]++;
        });
        
        return counts;
    }

    /**
     * Crée les camemberts de distribution pour un paramètre en utilisant les domaines Plotly
     */
    createPieCharts(paramName: string, chartIndex: number) {
        const container = document.getElementById('plotly-charts');
        if (!container) return;
        
        // Couleurs alignées avec le radar chart (anneaux de fond)
        const colors = {
            'Incomplets': '#95a5a6',      // Gris
            'Très bons': '#2ecc71',       // Vert (1-1.5)
            'Bons': '#f1c40f',            // Jaune (1.5-2.5)
            'Mauvais': '#f39c12',         // Orange (2.5-3.5)
            'Très mauvais': '#e74c3c'     // Rouge (3.5-4)
        };
        
        // Collecter les données de tous les filtres disponibles
        const pieData: Array<{
            counts: { [category: string]: number },
            label: string
        }> = [];
        
        if (this.rawData.no_filter[paramName]) {
            pieData.push({
                counts: this.countByCategory(this.rawData.no_filter[paramName]),
                label: this.getFilterLabel('no_filter', paramName)
            });
        }
        
        if (this.rawData.principal_filter && this.rawData.principal_filter[paramName]) {
            pieData.push({
                counts: this.countByCategory(this.rawData.principal_filter[paramName]),
                label: this.getFilterLabel('principal_filter', paramName)
            });
        }
        
        if (this.rawData.secondaire_filter && this.rawData.secondaire_filter[paramName]) {
            pieData.push({
                counts: this.countByCategory(this.rawData.secondaire_filter[paramName]),
                label: this.getFilterLabel('secondaire_filter', paramName)
            });
        }
        
        if (pieData.length === 0) return;
        
        // Créer un seul div pour tous les camemberts
        const pieDiv = document.createElement('div');
        pieDiv.id = `pie-container-${chartIndex}`;
        pieDiv.style.marginBottom = '30px';
        pieDiv.style.border = '1px solid #dee2e6';
        pieDiv.style.borderRadius = '8px';
        pieDiv.style.backgroundColor = '#fff';
        pieDiv.style.padding = '15px';
        container.appendChild(pieDiv);
        
        // Créer les traces avec domaines pour positionner les camemberts
        const traces: any[] = [];
        const numPies = pieData.length;
        
        // Calculer les domaines pour une disposition horizontale
        pieData.forEach((data, index) => {
            const labels = Object.keys(data.counts);
            const values = Object.values(data.counts);
            const pieColors = labels.map(label => (colors as any)[label]);
            
            // Calculer le domaine x pour ce camembert
            const pieWidth = 1 / numPies;
            const xStart = index * pieWidth;
            const xEnd = (index + 1) * pieWidth;
            
            // Ajouter un petit padding entre les camemberts
            const padding = 0.02;
            const xStartPadded = xStart + padding;
            const xEndPadded = xEnd - padding;
            
            traces.push({
                type: 'pie',
                labels: labels,
                values: values,
                name: data.label,
                marker: {
                    colors: pieColors
                },
                textinfo: 'label+percent',
                textposition: 'auto',
                hovertemplate: '<b>%{label}</b><br>%{value} bâtiments<br>%{percent}<extra></extra>',
                domain: {
                    x: [xStartPadded, xEndPadded],
                    y: [0, 1]
                }
            });
        });
        
        // Layout avec annotations pour les titres de chaque camembert
        const annotations: any[] = pieData.map((data, index) => {
            const pieWidth = 1 / numPies;
            const xCenter = (index * pieWidth) + (pieWidth / 2);
            
            // Diviser le label en plusieurs lignes si trop long pour éviter la superposition
            const maxLabelLength = 40;
            let displayLabel = data.label;
            if (displayLabel.length > maxLabelLength) {
                // Trouver un point de coupure logique (après une parenthèse ou un espace)
                const cutPoint = displayLabel.lastIndexOf('(', maxLabelLength);
                if (cutPoint > 0) {
                    displayLabel = displayLabel.substring(0, cutPoint) + '<br>' + displayLabel.substring(cutPoint);
                }
            }
            
            return {
                text: `<b>${displayLabel}</b>`,
                font: { size: 11 },
                showarrow: false,
                x: xCenter,
                y: 1.12,  // Plus éloigné pour éviter les chevauchements
                xref: 'paper',
                yref: 'paper',
                xanchor: 'center',
                yanchor: 'bottom'
            };
        });
        
        const layout = {
            title: {
                text: `🥧 ${paramName} - Répartition par catégories de performance`,
                font: { size: 14 }
            },
            showlegend: true,
            height: 500,  // Augmenté pour donner plus d'espace
            margin: { t: 140, b: 40, l: 20, r: 20 },  // Marge supérieure augmentée
            annotations: annotations,
            grid: {
                rows: 1,
                columns: numPies
            }
        };
        
        Plotly.newPlot(pieDiv, traces, layout, { responsive: true });
    }

    /**
     * Réinitialise les graphiques
     */
    clearCharts() {
        const container = document.getElementById('plotly-charts');
        if (container) {
            container.innerHTML = '';
        }
        this.statisticsData = {};
        this.rawData = { no_filter: {}, principal_filter: null, secondaire_filter: null };
    }
}
