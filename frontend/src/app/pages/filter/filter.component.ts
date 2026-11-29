
import { Component, OnDestroy } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { FilterService } from '../../shared/filter_service';
import { BatService } from '../../services/bat_service';
import { KindService } from '../../services/kind_service';
import { BackendRequestManager } from '../../shared/backend-request-manager';
import { MultiServiceManager } from '../../shared/recursive_call_manager';
import { GroupKindSelectorComponent } from '../../shared/group-kind-selector/group-kind-selector.component';
//@ts-ignore
import * as Plotly from 'plotly.js-dist-min';

@Component({
    selector: 'app-filter',
    standalone: true,
    imports: [CommonModule, FormsModule, GroupKindSelectorComponent],
    templateUrl: './filter.component.html',
    styleUrls: ['./filter.component.scss']
})
export class FilterComponent implements OnDestroy {
    strSamplingState: { [name: string]: boolean } = {};
    // Handler pour le bouton "échantillonner"
    datas : {"inputs":{"name":string,"type":string,"help":string|null}[],"calculated_values":{"name":string,"type":string}[]} = {"inputs":[],"calculated_values":[]};
    x :string = "";
    xlist:string[]=[];
    y : string = "";
    ylist:string[]=[];
    graph_curr_id: number=1;
    // État des filtres pour l'interface utilisateur
    filterInputValues: {[filterName: string]: string} = {};
    checkboxStates: {[key: string]: boolean} = {};
    multiServiceManager: MultiServiceManager;
    viewMode: 'graph' | 'numfilter' = 'numfilter';
    /**
     * Vrai pendant la récupération des colonnes du parc.
     *
     * La page n'avait aucun état de chargement : elle affichait un cadre vide
     * jusqu'à l'arrivée des données, sans distinguer « en cours » de « ce parc
     * n'a aucun champ filtrable ».
     *
     * Vrai dès la construction, et non à partir du premier appel : la requête
     * ne part qu'une fois la sélection groupe/méthode prête
     * (`onSelectionReady`), et d'ici là il n'y a rien à filtrer non plus.
     */
    isLoadingColumns: boolean = true;
    numFilterInputs: {[name: string]: { min: string, max: string }} = {};
    numericFields: {name: string, source: 'input' | 'calculated'}[] = [];

    constructor(
        private batService: BatService,
        private kindService: KindService,
        public filterService: FilterService,
        private backendRequestManager: BackendRequestManager
    ) {
        this.multiServiceManager = new MultiServiceManager(
            this.batService,
            null, // BuildingApiService si besoin
            null, // ConsumptionService si besoin
            null, // MapService si besoin
            this.filterService,
            this.backendRequestManager
        );
    }
    ngOnInit() {
        // Nettoie toutes les requêtes en attente au démarrage
        this.backendRequestManager.clean();
        // Ne réinitialise que si aucun filtre n'est déjà configuré
        if (!this.filterService.isFiltersInitialized()) {
            this.filterService.reinit();
        }
        // La sélection groupe/kind est gérée par le composant GroupKindSelectorComponent
        // qui émettra l'événement selectionReady quand les deux sont chargés
    }
    onEschStr(ind: number) {
        this.datas['inputs'][ind]['type']="";
            const forEachfunction = (value: string | number | null)=>{
                if (this.datas['inputs'][ind]['type']==""){
                    this.datas['inputs'][ind]['type']+="/"+value;
                }else{
                    this.datas['inputs'][ind]['type']+="/"+value;
                }
            };
            this.multiServiceManager.sampleField(
                this.datas['inputs'][ind]['name'],
                forEachfunction,
                { value: 0, text: 'Échantillonnage en cours...' }
            );
        }
    /**
     * Appelé quand la sélection groupe/kind est prête (après chargement initial)
     */
    onSelectionReady(selection: {groupId: number, kindId: number}): void {
        console.log('✅ Sélection groupe/kind prête:', selection);
        this.get_datas();
    }

    /**
     * Appelé quand l'utilisateur change le groupe
     */
    onGroupChanged(groupId: number): void {
        console.log('🔄 Groupe changé:', groupId);
        this.backendRequestManager.clean();
        this.get_datas();
    }

    /**
     * Appelé quand l'utilisateur change le kind
     */
    onKindChanged(kindId: number): void {
        console.log('🔄 Kind changé:', kindId);
        this.backendRequestManager.clean();
        // get_datas() sera appelé automatiquement
        this.get_datas();
    }

    onFiltersChanged(): void {
        this.backendRequestManager.clean();
        this.triggerGraphIfVisible();
    }

    private triggerGraphIfVisible(): void {
        if (this.viewMode === 'graph' && this.x && this.y) {
            this.get_graph();
        }
    }
    get_datas(){
        this.isLoadingColumns = true;
        this.kindService.getColumns(this.filterService.kind_id, this.filterService.group_id).subscribe({
          next: (data) => {
            this.isLoadingColumns = false;
            this.datas = data;
            // Correction des types invalides
            if (this.datas && Array.isArray(this.datas.inputs)) {
                this.datas.inputs.forEach(inp => {
                    if (inp.type === '' || inp.type === null || inp.type === undefined) {
                        inp.type = 'str';
                    }
                });
            }
            if (this.datas && Array.isArray(this.datas.calculated_values)) {
                this.datas.calculated_values.forEach(inp => {
                    if (inp.type === '' || inp.type === null || inp.type === undefined) {
                        inp.type = 'str';
                    }
                });
            }
            this.initxy();
            // Initialiser l'état des filtres pour l'interface
            this.initializeFilterStates();
            // Construire la liste des champs numériques
            this.buildNumericFields();
            // Restaurer l'état des axes si des filtres existent déjà
            if (this.filterService.hasFilters()) {
                this.restoreGraphState();
            }
          },
          // Sans cette branche, un échec laissait le rotateur tourner
          // indéfiniment : l'état de chargement doit se refermer aussi quand
          // la requête échoue.
          error: () => {
            this.isLoadingColumns = false;
          }
        });
    }

    setx(event : Event){
        this.x = (event.target as HTMLSelectElement).value;
        this.filterService.selectedX = this.x; // Sauvegarder dans le service
        this.filterService.markAsInitialized();
        this.backendRequestManager.clean();
        this.get_graph();
    }
    sety(event : Event){
        this.y = (event.target as HTMLSelectElement).value;
        this.filterService.selectedY = this.y; // Sauvegarder dans le service
        this.filterService.markAsInitialized();
        this.backendRequestManager.clean();
        this.get_graph();
    }
    
    restoreGraphState(){
        // Restaurer les axes depuis le service
        if (this.filterService.selectedX) {
            this.x = this.filterService.selectedX;
        }
        if (this.filterService.selectedY) {
            this.y = this.filterService.selectedY;
        }
        
        // Restaurer l'état des filtres dans l'interface
        setTimeout(() => {
            this.restoreFilterInputs();
        }, 100);
        
        // Régénérer le graphique avec les filtres existants (seulement si en mode graphique)
        this.backendRequestManager.clean();
        this.triggerGraphIfVisible();
    }
    
    restoreFilterInputs(){
        console.log('🔧 Restauration de l\'état des filtres dans l\'interface');
        console.log('  Filtres principaux à restaurer:', this.filterService.filtrePrincipal);
        
        // Réinitialiser les états
        this.filterInputValues = {};
        this.checkboxStates = {};
        
        // Restaurer les inputs texte (filtres de type 'search')
        this.filterService.filtrePrincipal.forEach(filter => {
            if (filter.filter_type === 'search') {
                this.filterInputValues[filter.filter_name] = filter.filter_value[0] || '';
                console.log(`✅ Restauré input text "${filter.filter_name}": "${this.filterInputValues[filter.filter_name]}"`);
            }
        });
        
        // Calculer l'état des checkboxes en parcourant toutes les données
        if (this.datas && this.datas.inputs) {
            this.datas.inputs.forEach(inp => {
                if (inp.type !== 'float' && inp.type !== 'str') {
                    // Obtenir toutes les valeurs possibles pour ce champ
                    const values = (inp.type && typeof inp.type === 'string')
                        ? (inp.type.includes('\\') ? inp.type.split('\\') : inp.type.split('/'))
                        : [];
                    // Vérifier si ce champ a un filtre actif
                    const activeFilter = this.filterService.filtrePrincipal.find(
                        f => f.filter_name === inp.name && f.filter_type === 'rem'
                    );
                    values.forEach(value => {
                        const checkboxKey = `${inp.name}_${value}`;
                        if (activeFilter) {
                            // Si la valeur est dans filter_value, elle est EXCLUE (donc checkbox décoché)
                            this.checkboxStates[checkboxKey] = !activeFilter.filter_value.includes(value);
                        } else {
                            // Pas de filtre actif = toutes les checkboxes cochées
                            this.checkboxStates[checkboxKey] = true;
                        }
                        console.log(`✅ État checkbox "${checkboxKey}": ${this.checkboxStates[checkboxKey]}`);
                    });
                }
            });
        }
        // Synchroniser numFilterInputs depuis filtreSecondaire
        this.filterService.filtreSecondaire.forEach(fs => {
            if (!this.numFilterInputs[fs.filter_name]) {
                this.numFilterInputs[fs.filter_name] = { min: '', max: '' };
            }
            this.numFilterInputs[fs.filter_name].min = String(fs.min);
            this.numFilterInputs[fs.filter_name].max = String(fs.max);
        });
    }
    
    // Initialise l'état des filtres pour les nouveaux champs
    initializeFilterStates() {
        console.log('🔧 Initialisation de l\'état des filtres');
        
        if (this.datas && this.datas.inputs) {
            this.datas.inputs.forEach(inp => {
                // Initialiser les inputs texte
                if (inp.type === 'str') {
                    if (!this.filterInputValues[inp.name]) {
                        this.filterInputValues[inp.name] = '';
                    }
                }
                // Initialiser les checkboxes
                else if (inp.type !== 'float') {
                    const values = (inp.type && typeof inp.type === 'string')
                        ? (inp.type.includes('\\') ? inp.type.split('\\') : inp.type.split('/'))
                        : [];
                    values.forEach(value => {
                        const checkboxKey = `${inp.name}_${value}`;
                        if (this.checkboxStates[checkboxKey] === undefined) {
                            this.checkboxStates[checkboxKey] = true; // Par défaut coché
                        }
                    });
                }
            });
        }
        
        console.log('  États initialisés - inputs:', this.filterInputValues);
        console.log('  États initialisés - checkboxes:', this.checkboxStates);
    }

    private buildNumericFields() {
        this.numericFields = [];
        if (this.datas && this.datas.inputs) {
            this.datas.inputs.forEach(inp => {
                if (inp.type === 'float' || inp.type === 'int') {
                    this.numericFields.push({ name: inp.name, source: 'input' });
                }
            });
        }
        if (this.datas && this.datas.calculated_values) {
            this.datas.calculated_values.forEach(cv => {
                if (cv.type === 'float' || cv.type === 'int') {
                    this.numericFields.push({ name: cv.name, source: 'calculated' });
                }
            });
        }
        // Initialiser les entrées pour les nouveaux champs
        this.numericFields.forEach(f => {
            if (!this.numFilterInputs[f.name]) {
                this.numFilterInputs[f.name] = { min: '', max: '' };
            }
        });
        // Synchroniser depuis filtreSecondaire existant
        this.filterService.filtreSecondaire.forEach(fs => {
            if (!this.numFilterInputs[fs.filter_name]) {
                this.numFilterInputs[fs.filter_name] = { min: '', max: '' };
            }
            this.numFilterInputs[fs.filter_name].min = String(fs.min);
            this.numFilterInputs[fs.filter_name].max = String(fs.max);
        });
    }

    onNumFilterChange(name: string) {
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
        this.backendRequestManager.clean();
    }

    hasNumFilter(name: string): boolean {
        return this.filterService.filtreSecondaire.some(fs => fs.filter_name === name);
    }

    clearNumFilter(name: string) {
        this.filterService.removeNumFilter(name);
        this.filterService.markAsInitialized();
        if (this.numFilterInputs[name]) {
            this.numFilterInputs[name] = { min: '', max: '' };
        }
        this.backendRequestManager.clean();
    }

    switchToGraphMode() {
        this.viewMode = 'graph';
        // setTimeout pour laisser Angular rendre le div #densitychart avant d'appeler Plotly
        setTimeout(() => {
            if (this.x && this.y) {
                this.backendRequestManager.clean();
                this.get_graph();
            }
        });
    }

    switchToNumFilterMode() {
        this.viewMode = 'numfilter';
        this.buildNumericFields();
    }

    // Nettoie le graphique Plotly
        clearGraph() {
            const graphDiv = document.getElementById("densitychart");
            if (graphDiv) {
                Plotly.purge(graphDiv);
                // Initialise les deux traces vides
                Plotly.newPlot(graphDiv, [
                    {
                        x: [],
                        y: [],
                        type: 'scatter',
                        mode: 'markers',
                        marker: {
                            color: 'rgb(102,0,0)',
                            size: 10,
                            opacity: 1
                        },
                        name: 'Valeurs des Bâtiments selectionnés'
                    },
                    {
                        x: [],
                        y: [],
                        type: 'scatter',
                        mode: 'markers',
                        marker: {
                            color: 'rgba(102,0,0,0.5)',
                            size: 10,
                            opacity: 0.5
                        },
                        name: 'Valeurs des bâtiments non selectionnés'
                    }
                ], {}, {});
                // Ajoute le binding pour la sélection Plotly
                (graphDiv as any).on('plotly_selected', (eventData: any) => { this.onSelect(eventData); });
            }
        }

        // Ajoute un point de fond (blanc semi-transparent) à la série existante
        addBackPoint(xy: number[],graph_curr_id:number=0) {
            const graphDiv = document.getElementById("densitychart");
            if (graphDiv) {
                if (graph_curr_id==this.graph_curr_id){
                    Plotly.extendTraces(graphDiv, {
                        x: [[xy[0]]],
                        y: [[xy[1]]]
                    }, [1]); // index 1 = BackPoint
                }
            }
        }

        // Ajoute un point principal (rouge foncé) à la série existante
        addMainPoint(xy: number[],graph_curr_id=0) {
            if (graph_curr_id==this.graph_curr_id){
                const graphDiv = document.getElementById("densitychart");
                if (graphDiv) {
                    Plotly.extendTraces(graphDiv, {
                        x: [[xy[0]]],
                        y: [[xy[1]]]
                    }, [0]); // index 0 = MainPoint
                }
            }
        }

    // Méthodes pour obtenir les valeurs depuis les données binding
    getInputValue(filterName: string): string {
        return this.filterInputValues[filterName] || '';
    }
    
    getCheckboxState(filterName: string, value: string): boolean {
        const key = `${filterName}_${value}`;
        return this.checkboxStates[key] !== undefined ? this.checkboxStates[key] : true;
    }
    async get_graph() {
        this.clearGraph();
        // Prépare la liste des paramètres à récupérer : x, y, filtres principaux et secondaires
        const paramNames = [
            this.x,
            this.y,
            ...this.filterService.filtrePrincipal.map(f => f.filter_name),
            ...this.filterService.filtreSecondaire.map(f => f.filter_name)
        ];
        this.graph_curr_id += 1;
        const currentGraphId = this.graph_curr_id;
        await this.multiServiceManager.applyToValues(
            paramNames,
            (values: (string|number|null)[]) => {
                const xVal = Number(values[0]);
                const yVal = Number(values[1]);
                this.addMainPoint([xVal, yVal], currentGraphId);
            },
            { value: 0, text: 'Chargement des points...' }
        );
        await this.multiServiceManager.applyToAllValues(
            paramNames,
            (values: (string|number|null)[]) => {
                const xVal = Number(values[0]);
                const yVal = Number(values[1]);
                this.addBackPoint([xVal, yVal], currentGraphId);
            },
            { value: 0, text: 'Chargement des points de fond...' }
        );
    }
    initxy(){
        this.xlist=[];
        this.ylist=[];
        
        // Restaurer depuis le service si disponible, sinon initialiser
        this.x = this.filterService.selectedX || "";
        this.y = this.filterService.selectedY || "";
        
        // Construire les listes d'options
        for (let i=0;i<this.datas["inputs"].length;i++){
            if ((this.datas["inputs"][i]["type"]=="float") || (this.datas["inputs"][i]["type"]=="int")){
                // Sélectionner automatiquement seulement si aucune sauvegarde
                if ((this.x=="") || ((this.x.endsWith('_') && (this.x.startsWith('_'))))){
                    this.x=this.datas['inputs'][i]['name'];
                    this.filterService.selectedX = this.x;
                }
                this.xlist.push(this.datas['inputs'][i]['name'])
            }
        }
        const n : number = this.datas["calculated_values"].length-1
        for (let i=0;i<this.datas["calculated_values"].length;i++){
            if ((this.datas["calculated_values"][n-i]["type"]=="float") || (this.datas["calculated_values"][n-i]["type"]=="int")){
                // Sélectionner automatiquement seulement si aucune sauvegarde
                if (this.y==""){
                    this.y = this.datas["calculated_values"][n-i]["name"];
                    this.filterService.selectedY = this.y;
                }
                this.ylist.push(this.datas["calculated_values"][n-i]["name"])
            }
        }
        
        // Ne générer le graphique que si ce n'est pas déjà géré par restoreGraphState()
        // restoreGraphState() sera appelé par get_datas() si hasFilters() est vrai
        // Sinon, on génère le graphique initial seulement si X et Y sont définis
        if (!this.filterService.hasFilters()) {
            this.backendRequestManager.clean();
            this.triggerGraphIfVisible();
        }
    }
    /**
     * Reproduit la fonction simplify() du backend Python
     * Supprime accents, caractères spéciaux, espaces et convertit en minuscules
     */
    private simplify(name: string): string {
        return name
            .normalize('NFD') // Décomposer les caractères accentués
            .replace(/[\u0300-\u036f]/g, '') // Supprimer les diacritiques
            .replace(/[^a-zA-Z0-9]/g, '') // Supprimer tous les caractères spéciaux et espaces
            .toLowerCase();
    }

    onSelect(eventData: any) {
        if (eventData && eventData.range) {
            const xmin = eventData.range.x[0];
            const xmax = eventData.range.x[1];
            const ymin = eventData.range.y[0];
            const ymax = eventData.range.y[1];
            
            console.log('🎯 Sélection Plotly détectée:');
            console.log(`  X (${this.x}): [${xmin}, ${xmax}]`);
            console.log(`  Y (${this.y}): [${ymin}, ${ymax}]`);
            
            // IMPORTANT: Utiliser les noms complets (non simplifiés) pour les filtres
            // C'est au backend de faire la conversion avec simplify()
            this.filterService.addNumFilter(this.x, xmin, xmax)
            this.filterService.addNumFilter(this.y, ymin, ymax)
            this.filterService.markAsInitialized();
            
            console.log('📊 État des filtres après sélection:');
            console.log(`  X simplifié: "${this.x}" -> "${this.simplify(this.x)}"`);
            console.log(`  Y simplifié: "${this.y}" -> "${this.simplify(this.y)}"`);
            console.log('  Filtres principaux:', this.filterService.filtrePrincipal);
            console.log('  Filtres secondaires:', this.filterService.filtreSecondaire);
            
            this.backendRequestManager.clean();
            this.get_graph()
        }
    }
    change_check_input(event:Event,val:string,name:string){
        const isChecked : boolean = (event.target as HTMLInputElement).checked;
        const checkboxKey = `${name}_${val}`;
        
        // Mettre à jour l'état local
        this.checkboxStates[checkboxKey] = isChecked;
        
        // Mettre à jour les filtres dans le service
        if (isChecked){
            // Coché = ne pas filtrer cette valeur
            this.filterService.removeFiltrePrincipal(name,val);
        }else{
            // Décoché = filtrer cette valeur (l'exclure)
            this.filterService.addFiltrePrincipal(name,val);
        }
        this.filterService.markAsInitialized();
        this.backendRequestManager.clean();
        this.triggerGraphIfVisible();
    }
    
    /**
     * Inverse la sélection de toutes les checkboxes pour un champ donné
     */
    invertSelection(name: string, type: string): void {
        // Récupérer toutes les valeurs possibles
        const values = type.includes('\\') ? type.split('\\') : type.split('/');
        
        // Inverser chaque checkbox et mettre à jour le service
        values.forEach(val => {
            const checkboxKey = `${name}_${val}`;
            const currentState = this.checkboxStates[checkboxKey] !== undefined 
                ? this.checkboxStates[checkboxKey] 
                : true;
            
            // Inverser l'état
            const newState = !currentState;
            this.checkboxStates[checkboxKey] = newState;
            
            // Mettre à jour le FilterService
            if (newState) {
                // Devient coché = retirer du filtre (inclure)
                this.filterService.removeFiltrePrincipal(name, val);
            } else {
                // Devient décoché = ajouter au filtre (exclure)
                this.filterService.addFiltrePrincipal(name, val);
            }
        });
        
        this.filterService.markAsInitialized();
        this.backendRequestManager.clean();
        this.triggerGraphIfVisible();
    }
    change_str_input(event:Event,name:string){
        const val : string = (event.target as HTMLInputElement).value;
        
        // Mettre à jour l'état local
        this.filterInputValues[name] = val;
        
        // Mettre à jour les filtres dans le service
        this.filterService.searchFiltrePrincipal(name,val);
        this.filterService.markAsInitialized();
        this.backendRequestManager.clean();
        this.triggerGraphIfVisible();
    }    
    ngOnDestroy() {
        // Annule toutes les requêtes en cours pour éviter qu'elles continuent après navigation
        this.backendRequestManager.clean();
    }
}
