


import { Component, SecurityContext } from '@angular/core';
import { KeyValue } from '@angular/common';
import { forkJoin, of } from 'rxjs';
import { catchError, map } from 'rxjs/operators';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
import { GroupKindSelectorComponent } from '../../../../../shared/group-kind-selector/group-kind-selector.component';
import { FilterService } from '../../../../../shared/filter_service';
import { KindService } from '../../../../../services/kind_service';
import { Kind } from '../../../../../components/kindEntities';
import {
  BatRemoveResponse, BatService, BatValuesResponse, ValueMasquage, ValueProvenance,
  thermalStudiesNotice,
} from '../../../../../services/bat_service';
import { BuildingApiService } from '../../../../../services/building_api_service';
import { BackendRequestManager } from '../../../../../shared/backend-request-manager';
import { MultiServiceManager } from '../../../../../shared/recursive_call_manager';
import { RolesService } from '../../../../../services/roles_service';
import { GroupService } from '../../../../../services/group_service';
import {
    OrganisationFormulaire, SECTION_RESTE, lireOrganisation, organiserChamps,
} from '../../../../../shared/form-layout/organisation-formulaire';
import { htmlTemplate, cssContent, jsContent } from './offline-templates';
import { CalculationErrorsResponse, CalculationErrorElement } from '../../../../../models/calculation-errors.model';
import { CalculationErrorsPanelComponent } from '../../../../../shared/diagnostic/calculation-errors-panel.component';
import { isIdentifierField as isTripletField } from '../../../../../shared/utils/identifiants';
import { PHOTO_MAX_BYTES, PHOTO_MAX_LABEL } from '../../../../../shared/utils/photo';
import { factorizeHelpPrefixes } from '../../../../../shared/utils/help-prefix';
import {
    ProvenanceNoteComponent
} from '../../../../../shared/provenance/provenance-note.component';
import {
    estSourcee, origineConnue
} from '../../../../../shared/provenance/provenance.util';
import {
    NatureValeur, aUneValeur, natureADire, natureIcone, natureMot, natureTon,
    texteValeur,
} from '../../../../../shared/provenance/nature-valeur.util';

@Component({
    standalone: true,
    imports: [
        CommonModule, FormsModule, GroupKindSelectorComponent,
        CalculationErrorsPanelComponent, ProvenanceNoteComponent,
    ],
    templateUrl: './site_form.component.html',
    styleUrls: ['./site_form.component.scss']
})
export class SiteFormComponent {
    default_group_name: string = 'Autres';
    /** Plafond des photos, pour l'afficher dans les zones de dépôt. */
    photoMaxLabel = PHOTO_MAX_LABEL;
    // Données du formulaire potentiel
    // Données du formulaire
    names: string[] = [];
    // null — et non un SafeHtml vide — quand le champ n'a pas d'aide : un
    // SafeHtml est toujours truthy, et *ngIf laisserait passer un encadré vide.
    helps: (SafeHtml | null)[] = [];
    types: string[] = [];
    progress : { value : number, text: string } = { value : 0, text: '' };
    // Nouvelle structure pour les groupes
    groupedFields: { [group: string]: Array<{ name: string, type: string, help: SafeHtml | null }> } = {};
    // Regroupement des champs cotation par nom
    cotationGroups: { [key: string]: Array<{ name: string, type: string, help: SafeHtml | null }> } = {};
    // Regroupement des cotations par section/groupe
    cotationGroupsBySection: { [group: string]: { [cotationNom: string]: Array<{ name: string, type: string, help: SafeHtml | null }> } } = {};
    // Gestion des sites
    availables : {sites : {id: string, establishment: string, city: string}[], bats : {id:string}[], sects: {id:string}[]}={sites:[],bats:[],sects:[]}
    showCotationFields: {[key: string]: boolean} = {};
    /**
     * Organisation des formulaires réglée pour le groupe (`usergroup.formtemplate`),
     * ou `null` : organisation automatique (une section par méthode, cotations
     * sous un bouton). Réglée, elle **remplace** l'automatique : `groupedFields`
     * est alors reconstruit bloc par bloc (`appliquerOrganisation`), et l'écran
     * comme l'export hors ligne la suivent sans gabarit à part.
     */
    organisationPerso: OrganisationFormulaire | null = null;
    /** Titres des blocs de l'organisation réglée, par clé de `groupedFields`. */
    enTetesSections: {[cle: string]: {section: string, sousSection: string | null, premiere: boolean}} = {};
    selected:{site:string,bat:string,sect:string}={site:'',bat:'',sect:''};

    // Pour l'autocomplétion site
    siteInputFocused = false;
    siteOptionsVisible = false;
    siteActiveIndex = -1;

    // Pour l'autocomplétion bâtiment
    batInputFocused = false;
    batOptionsVisible = false;
    batActiveIndex = -1;

    // Pour l'autocomplétion section
    sectInputFocused = false;
    sectOptionsVisible = false;
    sectActiveIndex = -1;
    
    // Filtres de recherche pour les selects
    siteFilter: string = '';
    batFilter: string = '';
    sectFilter: string = '';

    siteFormData: {[paramName: string]: any} = {};
    siteFormDataPot: {[paramName: string]: any} = {};
    siteFormDataPlaceholders: {[paramName: string]: any} = {}; // Données avec priorisation des indicateurs pour placeholders
    siteFormDataPotPlaceholders: {[paramName: string]: any} = {}; // Données potentielles avec priorisation des indicateurs
    // Champs dont la valeur diffère d'un enregistrement à l'autre dans la sélection
    siteFormDataMixed: {[paramName: string]: boolean} = {};
    siteFormDataPotMixed: {[paramName: string]: boolean} = {};
    readonly MIXED_VALUE_MESSAGE = 'Sélection insuffisante pour afficher cette valeur';
    
    paramUpdating: Set<string> = new Set();
    // Colonnes réservées (transversalité) : nom → module qui les remplit, et
    // date de la dernière projection. Fournies par le serveur
    // (valuedatasget, valuegetrow) : le catalogue n'est pas recopié ici.
    reservedFields: Record<string, string> = {};
    reservedDates: Record<string, string | null> = {};
    /**
     * Provenance des valeurs affichées, par nom de champ — source, libellé
     * d'origine, citation, fiabilité d'appariement. Renseignée **seulement
     * quand la sélection porte sur un enregistrement unique** : attribuer une
     * citation à une valeur fusionnée depuis cinq bâtiments serait faux.
     */
    valueProvenance: Record<string, ValueProvenance> = {};

    /**
     * Nature des valeurs affichées, par nom de champ : qui fournit le nombre
     * que le calcul a vu. Même règle que la provenance — **seulement sur un
     * enregistrement unique** : « réécrit » attribué à une valeur fusionnée
     * depuis cinq bâtiments ne voudrait rien dire.
     *
     * Décidée par le serveur, jamais déduite ici : la nature croise trois
     * tables et la formule de consolidation du kind, et une page qui la
     * reconstituerait finirait par en avoir une autre.
     */
    valueNature: Record<string, NatureValeur> = {};

    /**
     * Masquage réglé par le groupe, par nom de champ : ce que le formulaire
     * fait d'un champ **occupé**, selon l'origine de sa valeur. Décidé par le
     * serveur (`/v1/valuegetrow`), jamais recalculé ici — la règle croise la
     * valeur, sa provenance et le réglage du groupe, et une page qui la
     * reconstituerait finirait par en avoir une autre.
     *
     * Deux cartes, parce qu'un même champ porte une valeur réelle et une
     * valeur potentielle, dont les origines diffèrent.
     */
    valueMasquage: Record<string, ValueMasquage> = {};
    valueMasquagePot: Record<string, ValueMasquage> = {};
    /**
     * Laisse voir ce qui est masqué. Masquer n'est pas supprimer : sans ce
     * bouton, une valeur fausse écrite par l'IA deviendrait invisible, et
     * personne ne la corrigerait jamais.
     */
    revealMasked = false;
    isLoadingData: boolean = false;

    // ─── Erreurs de calcul (GET /v1/calculationerrors) ───────────────────────────
    // ROUGE : champs réellement en erreur. Un `default` en erreur n'a pas de champ
    // propre dans ce formulaire — il ne fait que fournir la valeur par défaut de
    // son input homonyme (affichée en placeholder), c'est donc CE champ de saisie
    // qui vire au rouge. Le backend renvoie déjà le libellé de l'input pour ces
    // entrées, aucune correspondance à faire ici.
    // JAUNE : inputs dont dépendent les erreurs racines (causes probables). Le
    // rouge l'emporte : un champ en erreur n'est jamais aussi affiché en jaune.
    errorNames: Set<string> = new Set();
    suspectNames: Set<string> = new Set();
    /** Détail par nom de champ, pour l'infobulle. */
    private errorDetailByName: Map<string, CalculationErrorElement[]> = new Map();
    /** Pour un input suspect : noms des éléments en erreur qui en dépendent. */
    private suspectCausesByName: Map<string, string[]> = new Map();
    /** Échecs sans granularité colonne (repli du moteur Python), à afficher en tête. */
    calculationBuildingErrors: string[] = [];

    // Nombre d'enregistrements concernés par les boutons de suppression :
    // la sélection peut ne porter que sur le site (ou site + bâtiment), auquel cas
    // plusieurs enregistrements correspondent.
    deletionCounts: {real: number, pot: number} = {real: 0, pot: 0};
    isCountingRecords: boolean = false;
    isDeletingRecords: boolean = false;

    multiServiceManager: MultiServiceManager;

    kinds: Kind[] = [];
    constructor(
        private batService: BatService, 
        private buildingApiService: BuildingApiService,
        // public : le gabarit lit group_id et kind_id pour le panneau
        // d'explication des erreurs de calcul (strictInputAccessModifiers).
        public filterService: FilterService,
        private backendRequestManager: BackendRequestManager,
        private sanitizer: DomSanitizer,
        private kindService: KindService,
        public rolesService: RolesService,
        private groupService: GroupService
    ) {
        this.multiServiceManager = new MultiServiceManager(
            this.batService,
            undefined as any, // BuildingApiService non utilisé
            undefined as any, // ConsumptionService non utilisé
            undefined as any, // MapService non utilisé
            this.filterService,
            this.backendRequestManager
        );
    }
    
    ngOnInit() {
        // Réinitialiser with_pot : le formulaire ne doit pas afficher les potentiels
        this.filterService.with_pot = false;
        // Nettoie toutes les requêtes en attente au démarrage
        // Les données seront chargées via onSelectionReady()
        this.siteFilter = '';
        this.batFilter = '';
        this.sectFilter = '';
        this.siteInputFocused = false;
        this.siteOptionsVisible = false;
        this.siteActiveIndex = -1;
        this.batInputFocused = false;
        this.batOptionsVisible = false;
        this.batActiveIndex = -1;
        this.sectInputFocused = false;
        this.sectOptionsVisible = false;
        this.sectActiveIndex = -1;
    }
    
    private resetState(): void {
        this.backendRequestManager.clean();
        
        // Réinitialiser les sélections
        this.selected = {site: '', bat: '', sect: ''};
        
        // Réinitialiser les données du formulaire
        this.siteFormData = {};
        this.siteFormDataPot = {};
        this.siteFormDataPlaceholders = {};
        this.siteFormDataPotPlaceholders = {};
        this.siteFormDataMixed = {};
        this.siteFormDataPotMixed = {};
        
        // Réinitialiser les listes disponibles
        this.availables = {sites: [], bats: [], sects: []};
        
        // Réinitialiser les filtres d'autocomplétion
        this.siteFilter = '';
        this.batFilter = '';
        this.sectFilter = '';
        
        // Réinitialiser les états de chargement
        this.paramUpdating.clear();
        this.isLoadingData = false;
        this.deletionCounts = {real: 0, pot: 0};
        this.isCountingRecords = false;
        
        // Réinitialiser les métadonnées du formulaire
        this.names = [];
        this.helps = [];
        this.types = [];
        this.groupedFields = {};
        this.cotationGroups = {};
        this.cotationGroupsBySection = {};
        this.showCotationFields = {};
        this.organisationPerso = null;
        this.enTetesSections = {};
        this.clearCalculationErrors();
        
        console.log('🧹 État du formulaire réinitialisé');
    }
    
    private loadData(): void {
        this.resetState();
        this.loadValuesMetadata();
        this.loadSites();
    }
    
    onSelectionReady(selection: {groupId: number, kindId: number}): void {
        console.log('✅ Sélection groupe/kind prête:', selection);
        this.loadData();
    }
    
    onGroupChanged(groupId: number): void {
        console.log('🔄 Groupe changé:', groupId);
        this.loadData();
    }
    
    onKindChanged(kindId: number): void {
        console.log('🔄 Kind changé:', kindId);
        this.loadData();
    }

    onFiltersChanged(): void {
        this.loadData();
    }
                // Gestion autocomplétion section
                onSectInputFocus() {
                    this.sectInputFocused = true;
                    this.sectOptionsVisible = true;
                    this.sectActiveIndex = -1;
                }

                onSectInputBlur() {
                    setTimeout(() => {
                        this.sectOptionsVisible = false;
                        this.sectInputFocused = false;
                    }, 150);
                }

                onSectInputKeydown(event: KeyboardEvent) {
                    const options = this.filteredSects;
                    if (event.key === 'ArrowDown') {
                        this.sectActiveIndex = Math.min(this.sectActiveIndex + 1, options.length - 1);
                        event.preventDefault();
                    } else if (event.key === 'ArrowUp') {
                        this.sectActiveIndex = Math.max(this.sectActiveIndex - 1, 0);
                        event.preventDefault();
                    } else if (event.key === 'Enter') {
                        if (this.sectActiveIndex >= 0 && this.sectActiveIndex < options.length) {
                            this.selectSectOption(options[this.sectActiveIndex]);
                        }
                    }
                }

                selectSectOption(sect: {id: string}) {
                    this.selected.sect = sect.id;
                    this.sectFilter = sect.id;
                    this.sectOptionsVisible = false;
                    this.onSectSelect({ target: { value: sect.id } } as any);
                }

                onSectInputChange(event: any) {
                    this.sectFilter = event.target.value;
                    const match = this.filteredSects.find(sect => sect.id === this.sectFilter);
                    if (match) {
                        this.selected.sect = match.id;
                        this.onSectSelect({ target: { value: match.id } } as any);
                    } else {
                        this.selected.sect = '';
                    }
                    this.sectOptionsVisible = true;
                    this.sectActiveIndex = -1;
                }
            // Gestion autocomplétion bâtiment
            onBatInputFocus() {
                this.batInputFocused = true;
                this.batOptionsVisible = true;
                this.batActiveIndex = -1;
            }

            onBatInputBlur() {
                setTimeout(() => {
                    this.batOptionsVisible = false;
                    this.batInputFocused = false;
                }, 150);
            }

            onBatInputKeydown(event: KeyboardEvent) {
                const options = this.filteredBats;
                if (event.key === 'ArrowDown') {
                    this.batActiveIndex = Math.min(this.batActiveIndex + 1, options.length - 1);
                    event.preventDefault();
                } else if (event.key === 'ArrowUp') {
                    this.batActiveIndex = Math.max(this.batActiveIndex - 1, 0);
                    event.preventDefault();
                } else if (event.key === 'Enter') {
                    if (this.batActiveIndex >= 0 && this.batActiveIndex < options.length) {
                        this.selectBatOption(options[this.batActiveIndex]);
                    }
                }
            }

            selectBatOption(bat: {id: string}) {
                this.selected.bat = bat.id;
                this.batFilter = bat.id;
                this.batOptionsVisible = false;
                this.onBatSelect({ target: { value: bat.id } } as any);
            }

            onBatInputChange(event: any) {
                this.batFilter = event.target.value;
                const match = this.filteredBats.find(bat => bat.id === this.batFilter);
                if (match) {
                    this.selected.bat = match.id;
                    this.onBatSelect({ target: { value: match.id } } as any);
                } else {
                    this.selected.bat = '';
                }
                this.batOptionsVisible = true;
                this.batActiveIndex = -1;
            }
        // Gestion autocomplétion site
        onSiteInputFocus() {
            this.siteInputFocused = true;
            this.siteOptionsVisible = true;
            this.siteActiveIndex = -1;
        }

        onSiteInputBlur() {
            setTimeout(() => {
                this.siteOptionsVisible = false;
                this.siteInputFocused = false;
            }, 150); // Laisse le temps au clic sur une option
        }

        onSiteInputKeydown(event: KeyboardEvent) {
            const options = this.filteredSites;
            if (event.key === 'ArrowDown') {
                this.siteActiveIndex = Math.min(this.siteActiveIndex + 1, options.length - 1);
                event.preventDefault();
            } else if (event.key === 'ArrowUp') {
                this.siteActiveIndex = Math.max(this.siteActiveIndex - 1, 0);
                event.preventDefault();
            } else if (event.key === 'Enter') {
                if (this.siteActiveIndex >= 0 && this.siteActiveIndex < options.length) {
                    this.selectSiteOption(options[this.siteActiveIndex]);
                }
            }
        }

        selectSiteOption(site: {id: string, establishment: string, city: string}) {
            this.selected.site = site.id;
            this.siteFilter = site.id;
            this.siteOptionsVisible = false;
            this.onSiteSelect({ target: { value: site.id } } as any);
        }

        onSiteInputChange(event: any) {
            this.siteFilter = event.target.value;
            // Si la valeur tapée ne correspond à aucun id, on ne sélectionne rien
            const match = this.filteredSites.find(site => site.id === this.siteFilter);
            if (match) {
                this.selected.site = match.id;
                this.onSiteSelect({ target: { value: match.id } } as any);
            } else {
                this.selected.site = '';
            }
            this.siteOptionsVisible = true;
            this.siteActiveIndex = -1;
        }
    // Méthodes de filtrage pour les selects
    get filteredSites() {
        if (!this.siteFilter) return this.availables.sites;
        const filter = this.siteFilter.toLowerCase();
        return this.availables.sites.filter(site =>
            site.id.toLowerCase().includes(filter) ||
            (site.establishment && site.establishment.toLowerCase().includes(filter)) ||
            (site.city && site.city.toLowerCase().includes(filter))
        );
    }

    get filteredBats() {
        if (!this.batFilter) return this.availables.bats;
        const filter = this.batFilter.toLowerCase();
        return this.availables.bats.filter(bat =>
            bat.id.toLowerCase().includes(filter)
        );
    }

    get filteredSects() {
        if (!this.sectFilter) return this.availables.sects;
        const filter = this.sectFilter.toLowerCase();
        return this.availables.sects.filter(sect =>
            sect.id.toLowerCase().includes(filter)
        );
    }

    addSiteId(values:string[]){
        const siteId = values[0]?.toString() || '';
        const establishment = values[1]?.toString() || '';
        const city = values[2]?.toString() || '';
        var flag = true;
        // Vérifie si le site est déjà dans la liste
        for (const site of this.availables.sites) {
            if (site.id === siteId) {
                flag = false;
                break;
            }
        }
        if (flag && siteId) {
            this.availables.sites.push({ "id": siteId, "establishment" : establishment, "city": city });
        }
    }
    onSiteSelect(event:Event){
        this.clearFormData();
        this.isLoadingData = true;
        const value = (event.target as HTMLSelectElement).value;
        this.selected.site = value;
        this.selected.bat = '';
        this.selected.sect = '';
        this.loadForms();
        this.loadBats();
    }
    loadSites(){
        this.availables.sites = [];
        this.multiServiceManager.displaySiteIdsAndCo(
            (id_site:string,oth_vals:string[]) => {this.addSiteId([id_site,oth_vals[0]?oth_vals[0]:'',oth_vals[1]?oth_vals[1]:'']);}
        )
    }
    addBatId(values:string[]){
        const batId = values[0]?.toString() || '';
        var flag = true;
        // Vérifie si le site est déjà dans la liste
        for (const bat of this.availables.bats) {
            if (bat.id === batId) {
                flag = false;
                break;
            }
        }
        if (flag && batId) {
            this.availables.bats.push({ "id": batId});
        }
    }
    loadBats(){
        this.availables.bats = [];
        this.multiServiceManager.displayBatIds(
            this.selected.site,
            (id_bat:string) => {this.addBatId([id_bat]);}
        )
    }
    onBatSelect(event:Event){
        this.clearFormData();
        this.isLoadingData = true;
        const value = (event.target as HTMLSelectElement).value;
        this.selected.bat = value;
        this.selected.sect = '';
        this.loadForms();
        this.loadSects();
    }
    addSectId(values:string[]){
        const sectId = values[0]?.toString() || '';
        var flag = true;
        // Vérifie si le site est déjà dans la liste
        for (const sect of this.availables.sects) {
            if (sect.id === sectId) {
                flag = false;
                break;
            }
        }
        if (flag && sectId) {
            this.availables.sects.push({ "id": sectId});
        }
    }
    loadSects(){
        this.availables.sects = [];
        this.multiServiceManager.displaySectionIds(
            this.selected.site,
            this.selected.bat,
            (id_sect:string) => {this.addSectId([id_sect]);}
        )
    }
    onSectSelect(event:Event){
        this.clearFormData();
        this.isLoadingData = true;
        const value = (event.target as HTMLSelectElement).value;
        this.selected.sect = value;
        this.loadForms();
    }
    // Charge les métadonnées des valeurs (noms, types, aide)
    loadValuesMetadata() {
        const groupId = this.filterService.group_id;
        forkJoin({
            data: this.batService.getValuesNames(this.filterService.kind_id, groupId),
            // Une organisation illisible ou indisponible n'empêche pas de
            // saisir : le formulaire retombe sur l'organisation automatique.
            reglage: groupId >= 0
                ? this.groupService.getFormTemplate(groupId).pipe(
                    map(r => ({ organisation: lireOrganisation(r?.effectif ?? null), reste: r?.section_reste || SECTION_RESTE })),
                    catchError(() => of({ organisation: null, reste: SECTION_RESTE })))
                : of({ organisation: null, reste: SECTION_RESTE }),
        }).subscribe(({ data, reglage }: { data: any, reglage: { organisation: OrganisationFormulaire | null, reste: string } }) => {
            this.names = [];
            this.helps = [];
            this.types = [];
            this.groupedFields = {};
            this.cotationGroups = {};
            this.cotationGroupsBySection = {};
            this.reservedFields = {};
            // Traiter d'abord les inputs (avec aide et type)
            if (data.inputs && Array.isArray(data.inputs)) {
                data.inputs.forEach((input: any) => {
                    const name = input.name || '';
                    if (input.reserved) {
                        this.reservedFields[name] = input.reserved_source || '';
                    }
                    const type = input.type || 'str';
                    const rawHelp = (input.help || '').trim();
                    // Factorisé avant sanitization : l'export hors ligne, qui
                    // relit ce SafeHtml, reçoit ainsi la même aide que l'écran.
                    const help = rawHelp
                        ? this.sanitizer.bypassSecurityTrustHtml(factorizeHelpPrefixes(rawHelp))
                        : null;
                    const group = input.group || this.default_group_name;
                    this.names.push(name);
                    this.helps.push(help);
                    this.types.push(type);
                    if (!this.groupedFields[group]) {
                        this.groupedFields[group] = [];
                    }
                    this.groupedFields[group].push({ name, type, help });

                    // Regroupement cotation
                    const cotationMatch = name.match(/^COTATION (.+)$/i);
                    const commentairesMatch = name.match(/^Commentaires COTATION (.+)$/i);
                    const alerteMatch = name.match(/^Alerte COTATION (.+)$/i);
                    let cotationNom = null;
                    if (cotationMatch) cotationNom = cotationMatch[1];
                    if (commentairesMatch) cotationNom = commentairesMatch[1];
                    if (alerteMatch) cotationNom = alerteMatch[1];
                    if (cotationNom) {
                        // Regroupement global (pour compatibilité)
                        if (!this.cotationGroups[cotationNom]) {
                            this.cotationGroups[cotationNom] = [];
                        }
                        this.cotationGroups[cotationNom].push({ name, type, help });
                        // Regroupement par section/groupe
                        if (!this.cotationGroupsBySection[group]) {
                            this.cotationGroupsBySection[group] = {};
                        }
                        if (!this.cotationGroupsBySection[group][cotationNom]) {
                            this.cotationGroupsBySection[group][cotationNom] = [];
                        }
                        this.cotationGroupsBySection[group][cotationNom].push({ name, type, help });
                    }
                });
            }
            this.appliquerOrganisation(reglage.organisation, reglage.reste);
        });
    }

    /**
     * Remplace l'organisation automatique par celle réglée pour le groupe.
     *
     * Les champs sont pris dans l'ordre du serveur, identifiants exclus (ils
     * s'affichent toujours en tête, jamais dans une section). Un champ que le
     * réglage ne range pas va dans la dernière section (`reste`) : une méthode
     * ajoutée au groupe après coup reste saisissable.
     */
    private appliquerOrganisation(organisation: OrganisationFormulaire | null, reste: string): void {
        this.organisationPerso = organisation;
        this.enTetesSections = {};
        if (!organisation) return;
        const champs = this.names
            .map((name, i) => ({ name, type: this.types[i], help: this.helps[i] }))
            .filter(c => !this.isIdentifierField(c.name));
        this.groupedFields = {};
        this.cotationGroupsBySection = {};
        for (const bloc of organiserChamps(organisation, champs, reste)) {
            this.groupedFields[bloc.cle] = bloc.champs;
            this.enTetesSections[bloc.cle] = {
                section: bloc.section, sousSection: bloc.sousSection, premiere: bloc.premiere,
            };
        }
    }

    /**
     * Ordre des sections à l'écran : celui du réglage quand il existe (ordre
     * d'insertion), sinon l'ordre alphabétique des méthodes, comme avant.
     */
    ordreSections = (a: KeyValue<string, unknown>, b: KeyValue<string, unknown>): number => {
        if (this.organisationPerso) return 0;
        return a.key < b.key ? -1 : a.key > b.key ? 1 : 0;
    };

    /** Titre d'un bloc pour l'export hors ligne. */
    private titreBloc(cle: string): string {
        const t = this.enTetesSections[cle];
        if (!t) return cle;
        return t.sousSection ? `${t.section} — ${t.sousSection}` : t.section;
    }
    async updateValue(paramName: string, value : string|null){
        await this.applyValueToSelection(paramName, value, false);
    }
    async updatePotValue(paramName: string, value : string|null){
        await this.applyValueToSelection(paramName, value, true);
    }
    /**
     * Écrit une valeur sur TOUS les enregistrements de la sélection (réels ou
     * potentiels). Si la sélection ne porte que sur le site, tous ses bâtiments
     * et sections sont mis à jour.
     */
    private async applyValueToSelection(paramName: string, value: string|null, potentials: boolean) {
        // Les champs sont déjà désactivés sans le rôle CONTRIBUTEUR ; ce garde
        // couvre les chemins qui ne passent pas par eux (collage, script, champ
        // resté actif après un changement de rôle). Sans lui, l'utilisateur
        // déclencherait un 403 par valeur saisie.
        if (!this.rolesService.peutSaisir()) {
            return;
        }
        // Une colonne réservée est projetée, jamais saisie : le serveur la
        // refuserait (COLONNE_RESERVEE) pour chaque enregistrement.
        if (this.isReserved(paramName)) {
            return;
        }
        this.paramUpdating.add(paramName);
        // L'utilisateur impose une valeur commune : le champ cesse d'être hétérogène.
        if (potentials) {
            this.siteFormDataPotMixed[paramName] = false;
        } else {
            this.siteFormDataMixed[paramName] = false;
        }
        try {
            const ids = await this.getSelectedRecordIds(potentials);
            await Promise.all(ids.map(id => new Promise<void>((resolve, reject) => {
                this.batService.setValue(this.filterService.group_id, id, paramName, value ?? '').subscribe({
                    next: () => resolve(),
                    error: (err: any) => reject(err)
                });
            })));
        } catch (err: any) {
            console.error(`Erreur lors de la mise à jour de ${paramName}:`, err);
            alert('Erreur lors de la mise à jour du paramètre : ' + (err?.error?.error || err?.message || err));
        } finally {
            this.paramUpdating.delete(paramName);
        }
        this.loadField(paramName);
        // Recharger les placeholders après modification car les indicateurs ont pu changer
        if (potentials) {
            this.reloadPotPlaceholders();
        } else {
            this.reloadPlaceholders();
        }
        // Le recalcul déclenché par l'écriture a pu résoudre ou créer des erreurs.
        this.loadCalculationErrors();
    }
    // ─── Erreurs de calcul ───────────────────────────────────────────────────────

    /**
     * Enregistrements de la sélection dont on vient de lire les erreurs.
     * Mémorisés parce que `getSelectedRecordIds` est asynchrone, et que le
     * gabarit a besoin d'un identifiant tout de suite pour le panneau
     * d'explication.
     */
    idsEnErreur: number[] = [];

    private clearCalculationErrors() {
        this.errorNames = new Set();
        this.suspectNames = new Set();
        this.errorDetailByName = new Map();
        this.suspectCausesByName = new Map();
        this.calculationBuildingErrors = [];
        this.idsEnErreur = [];
    }

    /**
     * Le bâtiment que l'explication portera. Un seul, et c'est voulu : les
     * valeurs sont propres à un bâtiment, et un lot de cent coûterait cent
     * appels d'inférence.
     */
    get diagnosticBatId(): number {
        return this.idsEnErreur.length ? this.idsEnErreur[0] : -1;
    }

    /** Vrai quand la sélection en porte plusieurs : il faut le dire. */
    get diagnosticSelectionMultiple(): boolean {
        return this.idsEnErreur.length > 1;
    }

    /**
     * Recharge les erreurs du dernier calcul pour la sélection courante.
     * Ne déclenche aucun calcul : à appeler APRÈS une écriture de valeur (qui
     * recalcule côté serveur), comme le rechargement des suggestions.
     */
    private async loadCalculationErrors() {
        let ids: number[] = [];
        try {
            ids = await this.getSelectedRecordIds(false);
        } catch (error) {
            console.error('Erreur lors de la récupération des enregistrements de la sélection:', error);
            return;
        }
        if (ids.length === 0) {
            this.clearCalculationErrors();
            return;
        }
        this.idsEnErreur = ids;
        this.batService.getCalculationErrors(this.filterService.group_id, ids, this.filterService.kind_id).subscribe({
            next: (data: CalculationErrorsResponse) => this.applyCalculationErrors(data),
            error: (error: any) => {
                // Un échec ici ne doit pas dégrader la saisie : on retombe sur un
                // formulaire sans coloration plutôt que d'afficher un état faux.
                console.error('Erreur lors du chargement des erreurs de calcul:', error);
                this.clearCalculationErrors();
            }
        });
    }

    /**
     * Agrège le payload sur toute la sélection : un champ est signalé dès qu'AU
     * MOINS UN des enregistrements sélectionnés est concerné (même logique que
     * l'affichage « valeur hétérogène », la sélection pouvant porter sur
     * plusieurs bâtiments).
     */
    private applyCalculationErrors(data: CalculationErrorsResponse) {
        this.clearCalculationErrors();
        if (!data || !Array.isArray(data.results)) { return; }

        for (const bat of data.results) {
            for (const kind of bat.kinds || []) {
                if (!kind.calculated) { continue; }

                for (const msg of kind.building_errors || []) {
                    if (msg && !this.calculationBuildingErrors.includes(msg)) {
                        this.calculationBuildingErrors.push(msg);
                    }
                }

                for (const name of kind.red_names || []) { this.errorNames.add(name); }
                for (const name of kind.yellow_names || []) { this.suspectNames.add(name); }

                for (const err of kind.errors || []) {
                    if (err.name) {
                        const list = this.errorDetailByName.get(err.name) || [];
                        list.push(err);
                        this.errorDetailByName.set(err.name, list);
                    }
                    for (const input of err.inputs || []) {
                        const causes = this.suspectCausesByName.get(input.name) || [];
                        if (err.name && !causes.includes(err.name)) { causes.push(err.name); }
                        this.suspectCausesByName.set(input.name, causes);
                    }
                }
            }
        }
        // Le rouge l'emporte sur le jaune.
        for (const name of this.errorNames) { this.suspectNames.delete(name); }
    }

    /** Le champ est-il en erreur (rouge) ? */
    isErrorField(paramName: string): boolean {
        return this.errorNames.has(paramName);
    }

    /** Le champ est-il une cause probable (jaune) ? */
    isSuspectField(paramName: string): boolean {
        return !this.errorNames.has(paramName) && this.suspectNames.has(paramName);
    }

    // `fieldBorderColor()` et `fieldBackgroundColor()` ont disparu avec les
    // quatre hex Bootstrap qu'elles rendaient (#dc3545, #ffc107, #f8d7da,
    // #fff3cd), liés en `[style.border-color]` / `[style.background-color]`.
    //
    // La couleur ne revient pas par une liaison `var(--app-*)` : elle passe
    // par les classes `.field-error` / `.field-suspect`, que le gabarit posait
    // DÉJÀ, et qui prennent leurs tons dans `--app-danger-border` /
    // `--app-danger-subtle` / `--app-warn-border` / `--app-warn-subtle` (cf.
    // la feuille du composant). Deux raisons : le style en ligne statique du
    // bloc, qui portait lui aussi des couleurs en dur, disparaît du même
    // coup ; et une règle de feuille se lit, s'imprime et suit le mode sombre,
    // ce qu'une chaîne fabriquée en TypeScript ne fait pas.

    /** Infobulle expliquant POURQUOI le champ est coloré. */
    getFieldErrorTitle(paramName: string): string {
        if (this.isErrorField(paramName)) {
            const details = this.errorDetailByName.get(paramName) || [];
            const derived = details.filter(d => d.caused_by && d.caused_by.length > 0);
            if (derived.length > 0) {
                const causes = derived[0].caused_by.map(c => c.name).join(', ');
                return `Calcul en échec — cause : ${causes}`;
            }
            return 'Calcul en échec pour ce champ';
        }
        if (this.isSuspectField(paramName)) {
            const causes = this.suspectCausesByName.get(paramName) || [];
            return causes.length > 0
                ? `Cause possible de l'échec de : ${causes.join(', ')}`
                : 'Cause possible d\'un échec de calcul';
        }
        return '';
    }

    /** Y a-t-il quoi que ce soit à signaler pour la sélection courante ? */
    get hasCalculationErrors(): boolean {
        return this.errorNames.size > 0 || this.calculationBuildingErrors.length > 0;
    }

    isReserved(paramName: string): boolean {
        return paramName in this.reservedFields;
    }

    reservedNote(paramName: string): string {
        const date = this.reservedDates[paramName];
        return `Rempli automatiquement par le module ${this.reservedFields[paramName]}`
            + (date ? `, le ${date}` : '') + ' — non modifiable.';
    }

    // ─── Provenance et nature d'une valeur déjà en base ──────────────────────
    //
    // Une valeur écrite par un enrichissement — BDNB, DPE, document OCRisé —
    // s'affichait jusqu'ici exactement comme une saisie humaine vérifiée. La
    // trace existait en base et personne ne la voyait. Or c'est elle qui
    // permet à l'agent de repérer un mauvais rattachement d'un coup d'œil :
    // une surface juste, rangée dans la mauvaise surface.
    //
    // Les cinq méthodes qui composaient ces phrases ICI — dont la table
    // `ORIGINE_PHRASE` — sont parties dans `shared/provenance/`, parce que le
    // tableau de saisie et l'écran public doivent dire la même chose, et que
    // deux copies divergeraient. Ce qui reste sous ce titre n'est plus que la
    // jointure entre un nom de champ et ce que le serveur en a dit.
    //
    // Au passage, un défaut de fond est corrigé : `hasProvenance()` rendait
    // `true` quand `origine` valait `null`, et la note composait alors
    // « Écrite avec l'origine «  » ». Or `null` signifie **origine inconnue**
    // — c'est le cas de toutes les valeurs écrites avant l'existence de la
    // table de provenance — et non « saisie à la main ». L'util distingue
    // désormais `origineConnue` de `estSourcee`, et rend pour l'origine
    // inconnue un avertissement explicite au lieu d'une affirmation vide.

    /**
     * La provenance d'un champ, ou `null`.
     *
     * Rendue au composant d'affichage tel quel : c'est lui qui décide ce qu'on
     * peut affirmer, et notamment qu'une origine inconnue n'est pas une
     * saisie attestée.
     */
    provenanceDe(paramName: string): ValueProvenance | null {
        return this.valueProvenance[paramName] ?? null;
    }

    /** La nature d'un champ — ce que le calcul a vu —, ou `null`. */
    natureDe(paramName: string): NatureValeur | null {
        return this.valueNature[paramName] ?? null;
    }

    /**
     * Y a-t-il quelque chose à dire sur ce champ ?
     *
     * Trois cas méritent le bloc, et trois seulement :
     *
     * 1. l'origine est connue et **n'est pas** une saisie à la main — c'est le
     *    cas qu'affichait déjà l'ancien `hasProvenance()` ;
     * 2. l'origine est **inconnue** — c'est le cas que l'ancien code affichait
     *    comme une saisie attestée, et c'est la correction qui compte ;
     * 3. la nature a quelque chose à signaler : repli, réécriture, absence.
     *
     * Une saisie à la main attestée, elle, ne mérite rien : c'est le cas
     * normal, et le signaler noierait les trois autres.
     */
    aProvenanceOuNature(paramName: string): boolean {
        const entree = this.valueProvenance[paramName];
        const origineADire = !!entree
            && (!origineConnue(entree) || estSourcee(entree));
        return origineADire || natureADire(this.valueNature[paramName]);
    }

    /** Vrai seulement quand on sait que la valeur ne vient pas d'une saisie. */
    estSourceeDe(paramName: string): boolean {
        return estSourcee(this.valueProvenance[paramName]);
    }

    /** Vrai quand l'origine est inconnue : il faut le dire, pas le taire. */
    origineInconnue(paramName: string): boolean {
        const entree = this.valueProvenance[paramName];
        return !!entree && !origineConnue(entree);
    }

    // ─── La nature, en pastille ──────────────────────────────────────────────

    /**
     * Le mot de la nature — « repli », « réécrit », « projeté », « rien »…
     *
     * Rend `null` pour une saisie ordinaire : marquer les trois cents champs
     * d'un formulaire d'une pastille « saisi » reviendrait à n'en signaler
     * aucun. Le silence est ici le cas normal, et c'est ce qui donne du poids
     * aux autres.
     */
    natureMotDe(paramName: string): string | null {
        const retenue = this.valueNature[paramName]?.retenue_de;
        if (!retenue || retenue === 'saisie') { return null; }
        return natureMot(retenue);
    }

    /** Son icône `pi pi-*`. Jamais un emoji. */
    natureIconeDe(paramName: string): string {
        return natureIcone(this.valueNature[paramName]?.retenue_de);
    }

    /** Son ton de pastille — quatrième porteur du sens, jamais le premier. */
    natureTonDe(paramName: string): string {
        return natureTon(this.valueNature[paramName]?.retenue_de);
    }

    // La réécriture elle-même — « Mixte → Artificialisée claire », reliées par
    // une flèche — est rendue par `app-provenance-note`, en ton
    // d'avertissement : c'est le seul cas où ce que le formulaire affiche n'est
    // pas ce que le calcul a vu, et aucun contrôle d'import ne peut détecter ce
    // décalage. Le libellé du champ en porte la pastille « réécrit », pour
    // qu'on le voie sans déplier.

    // ─── Masquage des champs par origine (réglage du groupe) ─────────────────────
    //
    // Un parc pré-rempli par l'IA puis confié à des agents doit leur montrer ce
    // qui reste à remplir, pas les faire relire des centaines de champs déjà
    // connus. Le serveur décide état par état ; ici on ne fait que deux choses
    // qu'il ne peut pas faire : combiner les enregistrements d'une sélection,
    // et laisser un bouton tout révéler.

    /**
     * Combine les états de plusieurs enregistrements : **le moins restrictif
     * gagne**. Un champ rempli sur un bâtiment et vide sur un autre reste donc
     * visible — le cacher empêcherait l'agent de combler le trou, ce qui est
     * précisément le travail qu'on cherche à lui faciliter.
     */
    private static moinsRestrictif(etats: ValueMasquage[]): ValueMasquage {
        if (etats.length === 0 || etats.some(e => e === 'visible')) return 'visible';
        if (etats.some(e => e === 'lecture_seule')) return 'lecture_seule';
        return 'cache';
    }

    /**
     * Le champ est-il masqué, indépendamment du bouton de révélation ?
     *
     * Réel **et** potentiel doivent l'être : les deux valeurs partagent un seul
     * bloc à l'écran. Un potentiel absent (aucun enregistrement potentiel pour
     * cette sélection) ne retient rien : il n'y a rien à y montrer.
     */
    private estMasque(paramName: string): boolean {
        return this.valueMasquage[paramName] === 'cache'
            && (this.valueMasquagePot[paramName] ?? 'cache') === 'cache';
    }

    isFieldMasque(paramName: string): boolean {
        return !this.revealMasked && this.estMasque(paramName);
    }

    /** Nombre de champs que le réglage du groupe retire de l'affichage. */
    get champsMasquesCount(): number {
        return this.names.filter(
            nom => !this.isIdentifierField(nom) && this.estMasque(nom)).length;
    }

    /**
     * Valeur affichée mais non modifiable : c'est l'état utile pour une valeur
     * lue par l'IA — un agent doit pouvoir la contester sur sa citation sans
     * pouvoir l'écraser par distraction.
     *
     * Un champ révélé par le bouton reste modifiable : le groupe a choisi de le
     * cacher, pas de le protéger. Protéger, c'est « lecture seule ».
     */
    isFieldVerrouille(paramName: string): boolean {
        return this.valueMasquage[paramName] === 'lecture_seule';
    }

    isFieldVerrouillePot(paramName: string): boolean {
        return this.valueMasquagePot[paramName] === 'lecture_seule';
    }

    /**
     * Pourquoi ce champ ne se modifie pas — en toutes lettres.
     *
     * Un champ grisé sans explication est une impasse : l'agent ne sait pas
     * s'il lui manque un rôle, si la colonne est réservée à un autre module,
     * ou si le groupe l'a protégée d'après l'origine de sa valeur. Les trois
     * causes durables sont déterminables ici et se nomment. L'écriture en
     * cours, elle, est passagère : elle a sa pastille dans le libellé, et la
     * redire ici n'ajouterait rien.
     */
    verrouNote(paramName: string, potentiel: boolean = false): string | null {
        if (this.isReserved(paramName)) {
            return this.reservedNote(paramName);
        }
        if (!this.rolesService.peutSaisir()) {
            return 'Modifiable avec le rôle CONTRIBUTEUR seulement.';
        }
        const verrouille = potentiel
            ? this.isFieldVerrouillePot(paramName)
            : this.isFieldVerrouille(paramName);
        if (verrouille) {
            return 'Protégé par le réglage du groupe, d\'après l\'origine de '
                + 'cette valeur : elle se lit et se conteste, elle ne '
                + 's\'écrase pas.';
        }
        return null;
    }

    /** Signale un champ qu'on ne voit que parce qu'on a demandé à tout voir. */
    estRevele(paramName: string): boolean {
        return this.revealMasked && this.estMasque(paramName);
    }

    toggleMaskedFields(): void {
        this.revealMasked = !this.revealMasked;
    }

    isParamUpdating(paramName: string): boolean {
        return this.paramUpdating.has(paramName);
    }
    /** Le champ a-t-il des valeurs différentes selon les enregistrements sélectionnés ? */
    isMixedValue(paramName: string): boolean {
        return !!this.siteFormDataMixed[paramName];
    }
    isMixedPotValue(paramName: string): boolean {
        return !!this.siteFormDataPotMixed[paramName];
    }
    /**
     * Texte affiché dans un champ vide : message d'hétérogénéité, sinon la
     * suggestion.
     *
     * `|| ''` remplacé par `texteValeur` : `0 || ''` vaut `''`, donc une
     * suggestion valant légitimement zéro ne s'affichait pas du tout.
     */
    getFieldPlaceholder(paramName: string): string {
        if (this.isMixedValue(paramName)) { return this.MIXED_VALUE_MESSAGE; }
        return texteValeur(this.siteFormDataPlaceholders[paramName]);
    }
    getPotFieldPlaceholder(paramName: string): string {
        if (this.isMixedPotValue(paramName)) { return this.MIXED_VALUE_MESSAGE; }
        return texteValeur(this.siteFormDataPotPlaceholders[paramName]);
    }
    /**
     * Équivalent pour les listes déroulantes, qui n'ont pas de placeholder.
     *
     * `|| 'Aucune'` remplacé par un test explicite : `0 || 'Aucune'` vaut
     * `'Aucune'` en JavaScript, donc une suggestion qui valait légitimement
     * zéro s'annonçait « Aucune » — l'inverse de ce qu'elle disait.
     */
    getFieldSelectHint(paramName: string): string {
        if (this.isMixedValue(paramName)) { return this.MIXED_VALUE_MESSAGE; }
        return this.selectHint(this.siteFormDataPlaceholders[paramName]);
    }
    getPotFieldSelectHint(paramName: string): string {
        if (this.isMixedPotValue(paramName)) { return this.MIXED_VALUE_MESSAGE; }
        return this.selectHint(this.siteFormDataPotPlaceholders[paramName]);
    }
    /** « Aucune suggestion » n'est dit que quand il n'y en a vraiment aucune. */
    private selectHint(suggestion: unknown): string {
        const valeur = suggestion as string | number | boolean | null | undefined;
        return aUneValeur(valeur)
            ? `-- Choisir une valeur -- (Suggestion : ${texteValeur(valeur)})`
            : '-- Choisir une valeur -- (aucune suggestion)';
    }
    loadForms(){
        this.isLoadingData = true;
        Promise.all([
            this.loadRealValues(),
            this.loadPotentialValues()
        ]).finally(() => this.checkLoadingComplete());
        this.refreshDeletionCounts();
    }

    /** Charge les valeurs réelles de TOUS les enregistrements de la sélection. */
    private async loadRealValues() {
        let ids: number[] = [];
        try {
            ids = await this.getSelectedRecordIds(false);
        } catch (error) {
            console.error('Erreur lors de la récupération des enregistrements de la sélection:', error);
        }
        if (ids.length === 0) {
            this.siteFormData = {};
            this.siteFormDataMixed = {};
            this.siteFormDataPlaceholders = {};
            this.valueMasquage = {};
            this.valueProvenance = {};
            this.valueNature = {};
            return;
        }
        const merged = this.mergeRecordValues(await this.loadRecordsValues(ids, false));
        this.siteFormData = merged.values;
        this.siteFormDataMixed = merged.mixed;
        // Suggestions (indicateurs prioritaires) : le premier enregistrement suffit,
        // elles ne servent que de placeholder.
        this.batService.getBatValues(this.filterService.group_id, ids[0], this.names, true).subscribe({
            next: (data: {values: (string|number|boolean|null)[], transversal?: ({date: string | null} | null)[]}) => {
                this.reservedDates = {};
                (data.transversal || []).forEach((info, i) => {
                    if (info) {
                        this.reservedDates[this.names[i]] = info.date;
                    }
                });
                this.populateFormDataPlaceholders(data.values);
            },
            error: (error: any) => console.error('Erreur lors du chargement des suggestions:', error)
        });
        this.loadCalculationErrors();
    }

    /** Charge les valeurs potentielles de TOUS les enregistrements de la sélection. */
    private async loadPotentialValues() {
        let ids: number[] = [];
        try {
            ids = await this.getSelectedRecordIds(true);
        } catch (error) {
            console.error('Erreur lors de la récupération des potentiels de la sélection:', error);
        }
        if (ids.length === 0) {
            // Laissé vide : le formulaire affiche alors "Aucun enregistrement
            // potentiel trouvé pour cette sélection" et désactive les champs.
            this.siteFormDataPot = {};
            this.siteFormDataPotMixed = {};
            this.siteFormDataPotPlaceholders = {};
            this.valueMasquagePot = {};
            return;
        }
        const merged = this.mergeRecordValues(await this.loadRecordsValues(ids, true));
        this.siteFormDataPot = merged.values;
        this.siteFormDataPotMixed = merged.mixed;
        this.batService.getBatValues(this.filterService.group_id, ids[0], this.names, true).subscribe({
            next: (data: {values: (string|number|boolean|null)[]}) => this.populateFormDataPotPlaceholders(data.values),
            error: (error: any) => console.error('Erreur lors du chargement des suggestions potentielles:', error)
        });
    }

    /** Récupère les valeurs de tous les champs, pour chacun des enregistrements donnés.
     *
     * Capte au passage la **provenance**, mais seulement quand la sélection
     * porte sur un enregistrement unique : afficher « lu dans un DPE, sous le
     * libellé *surface_utile* » devant une valeur fusionnée depuis cinq
     * bâtiments serait une attribution fausse.
     */
    private async loadRecordsValues(ids: number[], potentiels: boolean): Promise<(string|number|boolean|null)[][]> {
        // Provenance et nature ne sont captées que sur l'enregistrement RÉEL.
        // `loadRealValues` et `loadPotentialValues` tournent en parallèle et
        // écrivaient tous deux `valueProvenance` : le dernier arrivé gagnait,
        // si bien que la note affichée devant la valeur réelle pouvait décrire
        // l'origine du potentiel. Le formulaire ne porte qu'une note par
        // champ, et c'est celle de la valeur réelle.
        const seul = ids.length === 1 && !potentiels;
        if (!potentiels && !seul) {
            this.valueProvenance = {};
            this.valueNature = {};
        }
        // Le masquage, lui, est collecté pour TOUS les enregistrements : c'est
        // son objet même de cacher ce qui est rempli sur toute la sélection.
        const masquages: ValueMasquage[][] = [];
        const rows = await Promise.all(ids.map(id => new Promise<(string|number|boolean|null)[] | null>((resolve) => {
            // Le kind est passé pour que le serveur **nomme** la valeur de
            // repli de la méthode : sans lui, l'écran peut dire « repli
            // appliqué » sans pouvoir dire laquelle.
            this.batService.getBatValues(this.filterService.group_id, id, this.names,
                                         false, this.filterService.kind_id).subscribe({
                next: (data: BatValuesResponse) => {
                    if (seul) {
                        this.valueProvenance = {};
                        (data.provenance || []).forEach((entree, i) => {
                            if (entree) {
                                this.valueProvenance[this.names[i]] = entree;
                            }
                        });
                        // La nature est lue sur la même réponse : elle ne
                        // dépend pas de la priorité demandée (le serveur la
                        // déduit des trois tables, pas de `values`).
                        this.valueNature = this.natureParChamp(data);
                    }
                    if (data.masquage) {
                        masquages.push(data.masquage);
                    }
                    resolve(data.values || []);
                },
                error: (error: any) => {
                    console.error(`Erreur lors du chargement des valeurs de l'enregistrement ${id}:`, error);
                    resolve(null);
                }
            });
        })));
        const masquage = this.mergeMasquages(masquages);
        if (potentiels) {
            this.valueMasquagePot = masquage;
        } else {
            this.valueMasquage = masquage;
        }
        return rows.filter((row): row is (string|number|boolean|null)[] => row !== null);
    }

    /**
     * Les tableaux de nature, rangés par nom de champ.
     *
     * Tous les tableaux de la réponse sont alignés sur `param_names` index par
     * index : c'est ce contrat-là qui est consommé ici, et c'est la seule
     * raison pour laquelle `this.names` sert d'index. Un tableau absent de la
     * réponse donne une nature partiellement vide, jamais une nature inventée.
     */
    private natureParChamp(data: BatValuesResponse): Record<string, NatureValeur> {
        const natures: Record<string, NatureValeur> = {};
        for (let i = 0; i < this.names.length; i++) {
            natures[this.names[i]] = {
                source: data.sources?.[i] ?? null,
                valeur_retenue: data.valeur_retenue?.[i] ?? null,
                valeur_saisie: data.valeur_saisie?.[i] ?? null,
                valeur_repli: data.valeur_repli?.[i] ?? null,
                retenue_de: data.retenue_de?.[i] ?? null,
                repli_ecarte: data.repli_ecarte?.[i] ?? false,
                reecriture: data.reecriture?.[i] ?? null,
                absence: data.absence?.[i] ?? null,
            };
        }
        return natures;
    }

    /** Un état par champ, à partir des états de chaque enregistrement lu. */
    private mergeMasquages(rows: ValueMasquage[][]): Record<string, ValueMasquage> {
        const masquage: Record<string, ValueMasquage> = {};
        for (let i = 0; i < this.names.length; i++) {
            masquage[this.names[i]] = SiteFormComponent.moinsRestrictif(
                rows.map(row => row[i]).filter((etat): etat is ValueMasquage => !!etat));
        }
        return masquage;
    }

    /**
     * Fusionne les valeurs de plusieurs enregistrements : une valeur commune à tous
     * est conservée telle quelle, sinon le champ est marqué comme hétérogène et laissé
     * vide (le formulaire affiche alors le message de sélection insuffisante).
     */
    private mergeRecordValues(rows: (string|number|boolean|null)[][]): {values: {[paramName: string]: any}, mixed: {[paramName: string]: boolean}} {
        const values: {[paramName: string]: any} = {};
        const mixed: {[paramName: string]: boolean} = {};
        const normalize = (value: any) => (value === null || value === undefined) ? '' : String(value);
        for (let i = 0; i < this.names.length; i++) {
            const paramName = this.names[i];
            let reference: string|number|boolean|null = '';
            let isMixed = false;
            for (let r = 0; r < rows.length; r++) {
                const value = rows[r][i];
                if (r === 0) {
                    reference = value;
                } else if (normalize(reference) !== normalize(value)) {
                    isMixed = true;
                    break;
                }
            }
            mixed[paramName] = isMixed;
            values[paramName] = isMixed ? '' : (reference ?? '');
        }
        return {values, mixed};
    }
    loadField(fieldName:string){
        // La valeur vient d'être écrite sur toute la sélection : elle est donc
        // uniforme, relire le premier enregistrement suffit.
        this.reloadFieldFromFirstRecord(fieldName, false);
        this.reloadFieldFromFirstRecord(fieldName, true);
    }
    private async reloadFieldFromFirstRecord(fieldName: string, potentials: boolean) {
        let ids: number[] = [];
        try {
            ids = await this.getSelectedRecordIds(potentials);
        } catch (error) {
            console.error(`Erreur lors du rechargement du champ ${fieldName}:`, error);
            return;
        }
        if (ids.length === 0) {
            // Côté potentiel on retire la clé pour que le formulaire réaffiche
            // "Aucun enregistrement potentiel trouvé pour cette sélection".
            if (potentials) {
                delete this.siteFormDataPot[fieldName];
                this.siteFormDataPotMixed[fieldName] = false;
            } else {
                this.siteFormData[fieldName] = '';
                this.siteFormDataMixed[fieldName] = false;
            }
            return;
        }
        this.batService.getBatValues(this.filterService.group_id, ids[0], [fieldName]).subscribe({
            next: (data: {values: (string|number|boolean|null)[]}) => {
                const value = data.values[0] ?? '';
                if (potentials) {
                    this.siteFormDataPot[fieldName] = value;
                    this.siteFormDataPotMixed[fieldName] = false;
                } else {
                    this.siteFormData[fieldName] = value;
                    this.siteFormDataMixed[fieldName] = false;
                }
            },
            error: (error: any) => console.error(`Erreur lors du rechargement du champ ${fieldName}:`, error)
        });
    }

    // Remplit les données placeholders avec priorisation des indicateurs
    private populateFormDataPlaceholders(values: (string|number|boolean|null)[]) {
        this.siteFormDataPlaceholders = {};
        for (let i = 0; i < this.names.length && i < values.length; i++) {
            const paramName = this.names[i];
            this.siteFormDataPlaceholders[paramName] = values[i];
        }
    }

    // Remplit les données placeholders potentiels avec priorisation des indicateurs
    private populateFormDataPotPlaceholders(values: (string|number|boolean|null)[]) {
        this.siteFormDataPotPlaceholders = {};
        for (let i = 0; i < this.names.length && i < values.length; i++) {
            const paramName = this.names[i];
            this.siteFormDataPotPlaceholders[paramName] = values[i];
        }
    }

    // Recharge les suggestions après une modification (les indicateurs ont pu changer)
    private async reloadPlaceholders() {
        await this.reloadPlaceholdersFor(false);
    }

    // Recharge les suggestions potentielles après une modification
    private async reloadPotPlaceholders() {
        await this.reloadPlaceholdersFor(true);
    }

    private async reloadPlaceholdersFor(potentials: boolean) {
        let ids: number[] = [];
        try {
            ids = await this.getSelectedRecordIds(potentials);
        } catch (error) {
            console.error('Erreur lors du rechargement des suggestions:', error);
            return;
        }
        if (ids.length === 0) { return; }
        // Le premier enregistrement suffit : ces valeurs ne servent que de suggestion.
        this.batService.getBatValues(this.filterService.group_id, ids[0], this.names, true).subscribe({
            next: (data: {values: (string|number|boolean|null)[]}) => {
                if (potentials) {
                    this.populateFormDataPotPlaceholders(data.values);
                } else {
                    this.populateFormDataPlaceholders(data.values);
                }
            },
            error: (error: any) => console.error('Erreur lors du rechargement des suggestions:', error)
        });
    }
    // Vide les données du formulaire
    private clearFormData() {
        this.siteFormData = {};
        this.siteFormDataPot = {};
        this.siteFormDataPlaceholders = {};
        this.siteFormDataPotPlaceholders = {};
        this.siteFormDataMixed = {};
        this.siteFormDataPotMixed = {};
        this.valueMasquage = {};
        this.valueMasquagePot = {};
        // Provenance et nature partent avec le reste : conservées, elles
        // décriraient le bâtiment précédent devant les valeurs du suivant.
        this.valueProvenance = {};
        this.valueNature = {};
        this.isLoadingData = false;
        this.clearCalculationErrors();
    }

    // ─── Suppression des enregistrements sélectionnés ────────────────────────────

    /**
     * Filtres correspondant à la sélection courante.
     * Contrairement au reste du formulaire qui utilise "search" (ILIKE %valeur%), on
     * exige ici une égalité stricte : sur une opération destructrice, le site "S1" ne
     * doit surtout pas embarquer "S10".
     */
    private selectionFilters(): { filter_name: string, filter_value: string[], filter_type: string }[] {
        const filters: { filter_name: string, filter_value: string[], filter_type: string }[] = [];
        if (this.selected.site){filters.push({ filter_name: "Id Site", filter_value: [this.selected.site], filter_type: "exact" })};
        if (this.selected.bat){filters.push({ filter_name: "Id Batiment", filter_value: [this.selected.bat], filter_type: "exact" })};
        if (this.selected.sect){filters.push({ filter_name: "Id Section", filter_value: [this.selected.sect], filter_type: "exact" })};
        return filters;
    }

    /**
     * Ids des enregistrements correspondant à la sélection.
     * potOnly : uniquement les potentiels ; withPot : les réels + leurs potentiels.
     */
    private getSelectedRecordIds(potOnly: boolean, withPot: boolean = false): Promise<number[]> {
        return new Promise<number[]>((resolve, reject) => {
            this.batService.getBatList(this.filterService.group_id, this.selectionFilters(), [], 0, -1, withPot, potOnly).subscribe({
                next: (data: {batiment_ids: number[]}) => resolve(data.batiment_ids || []),
                error: (err: any) => reject(err)
            });
        });
    }

    /** Libellé lisible de la sélection courante, pour les messages de confirmation. */
    get selectionLabel(): string {
        return [this.selected.site, this.selected.bat, this.selected.sect].filter(x => !!x).join(' / ');
    }

    /** Met à jour les compteurs affichés à la fin du texte des boutons de suppression. */
    async refreshDeletionCounts() {
        if (!this.selected.site) {
            this.deletionCounts = {real: 0, pot: 0};
            return;
        }
        this.isCountingRecords = true;
        try {
            const [reals, pots] = await Promise.all([
                this.getSelectedRecordIds(false),
                this.getSelectedRecordIds(true)
            ]);
            this.deletionCounts = {real: reals.length, pot: pots.length};
        } catch (error) {
            console.error('Erreur lors du comptage des enregistrements sélectionnés:', error);
            this.deletionCounts = {real: 0, pot: 0};
        } finally {
            this.isCountingRecords = false;
        }
    }

    /** Supprime uniquement les enregistrements potentiels de la sélection. */
    async deleteSelectedPotentials() {
        await this.deleteSelectedRecords(true);
    }

    /** Supprime les enregistrements potentiels ET réels de la sélection. */
    async deleteSelectedRecordsWithPotentials() {
        await this.deleteSelectedRecords(false);
    }

    private async deleteSelectedRecords(potOnly: boolean) {
        if (!this.selected.site || this.isDeletingRecords) { return; }
        let ids: number[] = [];
        try {
            // Les ids sont relus au moment du clic : le compteur affiché peut dater.
            ids = await this.getSelectedRecordIds(potOnly, !potOnly);
        } catch (error) {
            console.error('Erreur lors de la récupération des enregistrements à supprimer:', error);
            alert('Impossible de récupérer les enregistrements à supprimer.');
            return;
        }
        if (ids.length === 0) {
            alert('Aucun enregistrement à supprimer pour cette sélection.');
            this.refreshDeletionCounts();
            return;
        }
        const nature = potOnly ? 'potentiel(s)' : 'potentiel(s) et réel(s)';
        if (!confirm(`Supprimer définitivement ${ids.length} enregistrement(s) ${nature} pour ${this.selectionLabel} ?\nCette action est irréversible.`)) {
            return;
        }
        this.isDeletingRecords = true;
        try {
            const response = await new Promise<BatRemoveResponse>((resolve, reject) => {
                this.batService.deleteBatiments(this.filterService.group_id, ids).subscribe({
                    next: (res) => resolve(res),
                    error: (err: any) => reject(err)
                });
            });
            const thermal = thermalStudiesNotice(response.thermal_studies_deleted, response.thermal_studies_updated);
            if (thermal) {
                alert(thermal);
            }
        } catch (error: any) {
            console.error('Erreur lors de la suppression des enregistrements:', error);
            alert('Erreur lors de la suppression : ' + (error?.error?.error || error?.message || error));
            this.isDeletingRecords = false;
            this.refreshDeletionCounts();
            return;
        }
        this.isDeletingRecords = false;
        if (potOnly) {
            // Les enregistrements réels existent toujours : on recharge le formulaire.
            this.loadForms();
        } else {
            // La sélection courante n'existe plus : on repart de la liste des sites.
            this.loadData();
        }
    }

    private checkLoadingComplete() {
        // Les données sont considérées comme chargées quand siteFormData a des clés
        // (même si c'est vide, cela signifie que le chargement est terminé)
        if (this.siteFormData !== undefined) {
            this.isLoadingData = false;
        }
    }
    onFormInputChangePot(name:string, event:Event){
        const value = (event.target as HTMLInputElement).value;
        this.siteFormDataPot[name] = value;
        this.updatePotValue(name, value)
    }
    onFormSelectChangePot(name:string, event:Event){
        const value = (event.target as HTMLSelectElement).value;
        this.siteFormDataPot[name] = value;
        this.updatePotValue(name, value)
    }
    onFormInputChange(name:string, event:Event){
        const value = (event.target as HTMLInputElement).value;
        this.siteFormData[name] = value;
        this.updateValue(name, value)
    }
    onFormSelectChange(name:string, event:Event){
        const value = (event.target as HTMLSelectElement).value;
        this.siteFormData[name] = value;
        this.updateValue(name, value)
    }
    getCotationName(fieldName: string): string | null {
        const match = fieldName.match(/^COTATION (.+)$/i) ||
            fieldName.match(/^Commentaires COTATION (.+)$/i) ||
            fieldName.match(/^Alerte COTATION (.+)$/i);
        return match ? match[1] : null;
    }
    exportJSON() {
        // Vérifier que les données sont chargées
        if (this.isLoadingData || !this.siteFormData || Object.keys(this.siteFormData).length === 0) {
            alert('Les données du formulaire ne sont pas encore chargées. Veuillez patienter que le chargement soit terminé avant d\'exporter.');
            return;
        }

        var exportData: {"Id Site" : string, "Id Batiment" : string, "Id Section" : string, "main_form": {[paramName: string]: any}, "potential_form": {[paramName: string]: any}} ={"Id Site": this.selected.site, "Id Batiment": this.selected.bat, "Id Section": this.selected.sect, "main_form": {}, "potential_form": {}};
        for (const paramName of this.names) {
            exportData.main_form[paramName] = this.siteFormData[paramName];
            exportData.potential_form[paramName] = this.siteFormDataPot[paramName];
        }
        // Télécharge le fichier JSON
        const blob = new Blob([JSON.stringify(exportData)], { type: 'application/json' });
        const url = window.URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = this.selected.site +'_' + this.selected.bat +'_' + this.selected.sect + "_export.json";
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        window.URL.revokeObjectURL(url);
    }
    /** Génère le HTML d'un champ de saisie selon son type.
     *
     * `verrouille` rend le champ non modifiable sans le retirer : le JS du
     * formulaire hors ligne lit les valeurs par `querySelectorAll`, qui voit
     * les champs désactivés — la valeur part donc avec le reste.
     */
    private buildFieldInput(field: {name: string, type: string}, inputName: string, value: any,
                            verrouille: boolean = false): string {
        const v = value ?? '';
        const d = verrouille ? ' disabled' : '';
        if (field.type === 'float') {
            return `<input type="number" step="any" name="${inputName}" value="${v}"${d} />`;
        } else if (field.type === 'int') {
            return `<input type="number" step="1" name="${inputName}" value="${v}"${d} />`;
        } else if (field.type === 'str') {
            return `<input type="text" name="${inputName}" value="${v}"${d} />`;
        } else if (field.type.includes('\\')) {
            const opts = field.type.split('\\').map(val => `<option${v===val?' selected':''}>${val}</option>`).join('');
            return `<select name="${inputName}"${d}><option value="">-- Choisir --</option>${opts}</select>`;
        } else {
            const opts = field.type.split('/').map(val => `<option${v===val?' selected':''}>${val}</option>`).join('');
            return `<select name="${inputName}"${d}><option value="">-- Choisir --</option>${opts}</select>`;
        }
    }

    /** Génère le bloc HTML de champs pour une section (bâtiment principal ou potentiel). */
    private buildSectionFields(
        groupedFields: { [group: string]: Array<{ name: string, type: string, help: string }> },
        cotationGroupsBySection: { [group: string]: { [cotationNom: string]: Array<{ name: string, type: string, help: string }> } },
        prefix: string,
        formData: {[paramName: string]: any}
    ): string {
        const isCotation = (n: string) =>
            /^COTATION (.+)$/i.test(n) || /^Commentaires COTATION (.+)$/i.test(n) || /^Alerte COTATION (.+)$/i.test(n);

        let html = '';
        for (const groupKey of Object.keys(groupedFields)) {
            html += `<div class="form-group-section"><h3>${this.titreBloc(groupKey)}</h3><div class="form-grid">`;

            // Champs standards (hors cotation et hors IDs)
            for (const field of groupedFields[groupKey]) {
                // Organisation réglée : les champs de cotation sont rangés comme les
                // autres, il n'y a plus de bloc de cotation à part.
                if ((!this.organisationPerso && isCotation(field.name)) || isTripletField(field.name)) continue;
                // Le formulaire hors ligne porte ce que l'écran porte : un champ
                // masqué n'y figure pas. C'est l'intérêt même du réglage pour
                // une campagne de terrain — une liasse de trois cents champs
                // déjà renseignés ne se remplit pas sur place. Un champ absent
                // de l'export n'est pas effacé au réimport : l'import ne touche
                // que les clés qu'il reçoit.
                if (this.isFieldMasque(field.name)) continue;
                const inputName = `${prefix}_${field.name}`;
                const verrouille = prefix === 'pot'
                    ? this.isFieldVerrouillePot(field.name)
                    : this.isFieldVerrouille(field.name);
                html += `<div class="form-field">
                    <div class="field-header">
                        <label>${field.name}</label>
                        ${field.help ? `<div class="field-help">${field.help}</div>` : ''}
                    </div>
                    <div class="field-input">
                        ${this.buildFieldInput(field, inputName, formData[field.name], verrouille)}
                    </div>
                </div>`;
            }

            // Groupes de cotation associés à la section
            const sectionCotations = cotationGroupsBySection[groupKey];
            if (sectionCotations) {
                for (const cotationKey of Object.keys(sectionCotations)) {
                    html += `<div class="form-field cotation-group">
                        <div class="cotation-label">Cotation ${cotationKey}</div>`;
                    for (const field of sectionCotations[cotationKey]) {
                        if (this.isFieldMasque(field.name)) continue;
                        const inputName = `${prefix}_${field.name}`;
                        const verrouille = prefix === 'pot'
                            ? this.isFieldVerrouillePot(field.name)
                            : this.isFieldVerrouille(field.name);
                        html += `<div class="field-header" style="margin-top:10px;">
                            <label>${field.name}</label>
                            ${field.help ? `<div class="field-help">${field.help}</div>` : ''}
                        </div>
                        <div class="field-input">
                            ${this.buildFieldInput(field, inputName, formData[field.name], verrouille)}
                        </div>`;
                    }
                    html += `</div>`;
                }
            }

            html += `</div></div>`;
        }
        return html;
    }

    /** Génère la section IDs verrouillée (bâtiment existant — IDs non modifiables). */
    private buildConstrainedIdSection(site: string, bat: string, sect: string): string {
        const siteObj  = this.availables.sites.find(s => s.id === site);
        const siteInfo = [siteObj?.establishment, siteObj?.city].filter(Boolean).join(' — ');

        // Les hidden inputs portent les id= que le JS utilise (getElementById)
        // et les name= que exportJsonOffline() collecte via querySelectorAll('[name^="main_"]')
        return `<div class="id-fields-row constrained">
            <input type="hidden" id="mainSite" name="main_Id Site"     value="${site}">
            <input type="hidden" id="mainBat"  name="main_Id Batiment" value="${bat}">
            <input type="hidden" id="mainSect" name="main_Id Section"  value="${sect}">
            <div class="id-field">
                <label>ID Site
                    <span class="mode-badge mode-badge--constrained">Bâtiment existant</span>
                </label>
                <div class="id-locked-display id-locked-display--main">${site || '—'}</div>
                ${siteInfo ? `<div class="site-info-static">${siteInfo}</div>` : ''}
            </div>
            <div class="id-field">
                <label>ID Bâtiment</label>
                <div class="id-locked-display id-locked-display--main">${bat || '—'}</div>
            </div>
            <div class="id-field">
                <label>ID Section</label>
                <div class="id-locked-display id-locked-display--main">${sect || '—'}</div>
            </div>
        </div>`;
    }

    /** Génère la section IDs avec champs texte libres (nouveau bâtiment). */
    private buildFreeIdSection(): string {
        return `<div class="id-fields-row free">
            <div class="id-field">
                <label for="mainSite">ID Site <span class="required" title="Champ obligatoire">*</span>
                    <span class="mode-badge mode-badge--free">Nouveau bâtiment</span>
                </label>
                <input id="mainSite" name="main_Id Site" type="text"
                       onchange="onMainIdChange()"
                       placeholder="Ex : SITE001" autocomplete="off">
            </div>
            <div class="id-field">
                <label for="mainBat">ID Bâtiment</label>
                <input id="mainBat" name="main_Id Batiment" type="text"
                       onchange="onMainIdChange()"
                       placeholder="Ex : BAT001" autocomplete="off">
            </div>
            <div class="id-field">
                <label for="mainSect">ID Section</label>
                <input id="mainSect" name="main_Id Section" type="text"
                       placeholder="Ex : SECT001 (optionnel)" autocomplete="off">
            </div>
        </div>`;
    }

    private exportHTMLInternal(freeIds: boolean): void {
        if (!this.names || this.names.length === 0) {
            alert('Les métadonnées du formulaire ne sont pas encore chargées. Veuillez patienter.');
            return;
        }

        const groupedFields: { [group: string]: Array<{ name: string, type: string, help: string }> } =
            Object.fromEntries(Object.entries(this.groupedFields).map(([group, fields]) => [
                group,
                fields.map(f => ({name: f.name, type: f.type, help: this.sanitizer.sanitize(SecurityContext.HTML, f.help) || ''}))
            ]));
        const cotationGroupsBySection: { [group: string]: { [cotationNom: string]: Array<{ name: string, type: string, help: string }> } } =
            Object.fromEntries(Object.entries(this.cotationGroupsBySection).map(([group, cotations]) => [
                group,
                Object.fromEntries(Object.entries(cotations).map(([cotNom, fields]) => [
                    cotNom,
                    fields.map(f => ({name: f.name, type: f.type, help: this.sanitizer.sanitize(SecurityContext.HTML, f.help) || ''}))
                ]))
            ]));

        const mainFormFields = this.buildSectionFields(groupedFields, cotationGroupsBySection, 'main', this.siteFormData);
        const potFormFields  = this.buildSectionFields(groupedFields, cotationGroupsBySection, 'pot',  this.siteFormDataPot);

        const site = this.selected.site || '';
        const bat  = this.selected.bat  || '';
        const sect = this.selected.sect || '';

        const idFieldsSection = freeIds
            ? this.buildFreeIdSection()
            : this.buildConstrainedIdSection(site, bat, sect);

        const sitesJson = freeIds
            ? '[]'
            : JSON.stringify(this.availables.sites.map(s => ({id: s.id, establishment: s.establishment, city: s.city})));

        const groupName = `Groupe ${this.filterService.group_id}`;

        const resolvedJs = jsContent
            .replace('{{sitesJson}}', sitesJson)
            .replace(/\{\{selectedSite\}\}/g, freeIds ? '' : site)
            .replace(/\{\{selectedBat\}\}/g,  freeIds ? '' : bat)
            .replace(/\{\{selectedSect\}\}/g, freeIds ? '' : sect);

        const html = htmlTemplate
            .replace(/\{\{groupName\}\}/g,  groupName)
            .replace('{{idFieldsSection}}', idFieldsSection)
            .replace('{{mainFormFields}}',  mainFormFields)
            .replace('{{potFormFields}}',   potFormFields)
            .replace('/* CSS will be inserted here */', cssContent)
            .replace('// JS will be inserted here', resolvedJs);

        const blob = new Blob([html], { type: 'text/html' });
        const url = window.URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = freeIds
            ? `nouveau_batiment_offline.html`
            : [site || 'formulaire', bat, sect, 'offline'].filter(Boolean).join('_') + '.html';
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        window.URL.revokeObjectURL(url);
    }

    /** Export formulaire offline — IDs parmi les bâtiments existants du groupe. */
    exportHTML(): void { this.exportHTMLInternal(false); }

    /** Export formulaire offline — IDs libres (création d'un nouveau bâtiment). */
    exportHTMLFree(): void { this.exportHTMLInternal(true); }
    /**
     * Formate une valeur d'option de select en remplaçant <br> et \n par ' : '
    */
    formatSelectOption(val: string): string {
        if (!val) return '';
        return val.replace(/<br\s*\/?>/gi, ' : ').replace(/\n/g, ' : ');
    }
    
    /**
     * Détecte si un champ est un champ photo (nom contient "photo")
     */
    isPhotoField(name: string): boolean {
        return name.toLowerCase().includes('photo');
    }

    /**
     * Les identifiants du triplet ne se saisissent pas : ils se choisissent par
     * les sélecteurs en haut de page. Le backend refuse de les écrire.
     */
    isIdentifierField(name: string): boolean {
        return isTripletField(name);
    }
    
    /**
     * Gère le changement de fichier photo (formulaire actuel)
     */
    onPhotoChange(paramName: string, event: Event): void {
        const input = event.target as HTMLInputElement;
        const file = input.files?.[0];
        
        if (!file) return;
        
        // Vérifier que c'est bien une image
        if (!file.type.startsWith('image/')) {
            alert('Veuillez sélectionner un fichier image valide');
            input.value = '';
            return;
        }
        
        // Plafond dicté par la limite de corps de requête de Django (cf. photo.ts)
        if (file.size > PHOTO_MAX_BYTES) {
            alert(`La taille de l'image ne doit pas dépasser ${PHOTO_MAX_LABEL}`);
            input.value = '';
            return;
        }
        
        // Convertir en base64
        const reader = new FileReader();
        reader.onload = (e: ProgressEvent<FileReader>) => {
            const base64String = e.target?.result as string;
            this.siteFormData[paramName] = base64String;
            this.updateValue(paramName, base64String);
        };
        reader.onerror = () => {
            alert('Erreur lors de la lecture du fichier image');
            input.value = '';
        };
        reader.readAsDataURL(file);
    }
    
    /**
     * Gère le changement de fichier photo (formulaire potentiel)
     */
    onPhotoPotChange(paramName: string, event: Event): void {
        const input = event.target as HTMLInputElement;
        const file = input.files?.[0];
        
        if (!file) return;
        
        // Vérifier que c'est bien une image
        if (!file.type.startsWith('image/')) {
            alert('Veuillez sélectionner un fichier image valide');
            input.value = '';
            return;
        }
        
        // Plafond dicté par la limite de corps de requête de Django (cf. photo.ts)
        if (file.size > PHOTO_MAX_BYTES) {
            alert(`La taille de l'image ne doit pas dépasser ${PHOTO_MAX_LABEL}`);
            input.value = '';
            return;
        }
        
        // Convertir en base64
        const reader = new FileReader();
        reader.onload = (e: ProgressEvent<FileReader>) => {
            const base64String = e.target?.result as string;
            this.siteFormDataPot[paramName] = base64String;
            this.updatePotValue(paramName, base64String);
        };
        reader.onerror = () => {
            alert('Erreur lors de la lecture du fichier image');
            input.value = '';
        };
        reader.readAsDataURL(file);
    }
    
    /**
     * Déclenche le clic sur l'input file caché
     */
    triggerPhotoInput(paramName: string, isPotential: boolean): void {
        const inputId = isPotential ? `photo-input-pot-${paramName}` : `photo-input-${paramName}`;
        const input = document.getElementById(inputId) as HTMLInputElement;
        if (input) {
            input.click();
        }
    }
    
    /**
     * Supprime la photo actuelle
     */
    removePhoto(paramName: string, isPotential: boolean): void {
        if (isPotential) {
            this.siteFormDataPot[paramName] = '';
            this.updatePotValue(paramName, '');
        } else {
            this.siteFormData[paramName] = '';
            this.updateValue(paramName, '');
        }
        
        // Réinitialiser l'input file
        const inputId = isPotential ? `photo-input-pot-${paramName}` : `photo-input-${paramName}`;
        const input = document.getElementById(inputId) as HTMLInputElement;
        if (input) {
            input.value = '';
        }
    }
    
    /**
     * Retourne l'URL de la photo pour affichage (base64 ou placeholder)
     */
    getPhotoUrl(dataUrl: string | null | undefined): string {
        if (dataUrl && typeof dataUrl === 'string' && dataUrl.startsWith('data:image')) {
            return dataUrl;
        }
        // Placeholder par défaut (une image grise avec icône)
        return 'data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48cmVjdCB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCIgZmlsbD0iI2Y1ZjVmNSIvPjx0ZXh0IHg9IjUwJSIgeT0iNTAlIiBmb250LWZhbWlseT0iQXJpYWwiIGZvbnQtc2l6ZT0iNDgiIGZpbGw9IiNjY2MiIHRleHQtYW5jaG9yPSJtaWRkbGUiIGR5PSIuM2VtIj7wn5O3PC90ZXh0Pjwvc3ZnPg==';
    }
    
    /**
     * Vérifie si une photo est chargée
     */
    hasPhoto(dataUrl: string | null | undefined): boolean {
        return !!(dataUrl && typeof dataUrl === 'string' && dataUrl.startsWith('data:image'));
    }
    
    get selectedSiteObj() {
        return this.availables.sites.find(s => s.id === this.selected.site);
    }

    // Nouvelle méthode pour accéder au DPE Tertiaire
    accessDpeTertiaire() {
        if (!this.selected.site) {
            alert('Veuillez sélectionner un site d\'abord');
            return;
        }

        // Ouvrir la page DPE Tertiaire avec l'IdSite et le group_id
        const url = `/batdata/auto-fill/dpe-tertiaire?siteId=${this.selected.site}&groupId=${this.filterService.group_id}`;
        window.open(url, '_blank');
    }

    // Nouvelle méthode pour accéder à Google Maps 3D
    accessGoogleMaps3D() {
        if (!this.selected.site) {
            alert('Veuillez sélectionner un site d\'abord');
            return;
        }

        // Récupérer la latitude et longitude depuis les données du formulaire
        const latitude = this.siteFormData['_latitude_'] || this.siteFormData['latitude'] || this.siteFormData['Latitude'];
        const longitude = this.siteFormData['_longitude_'] || this.siteFormData['longitude'] || this.siteFormData['Longitude'];

        if (!latitude || !longitude) {
            alert('Coordonnées GPS non disponibles pour ce site');
            return;
        }

        // Construire l'URL Google Maps 3D
        const googleMapsUrl = `https://www.google.com/maps/@${latitude},${longitude},150m/data=!3m1!1e3`;
        window.open(googleMapsUrl, '_blank');
    }

    // Nouvelle méthode pour accéder au RNB
    accessRnb() {
        if (!this.selected.site) {
            alert('Veuillez sélectionner un site d\'abord');
            return;
        }

        // Récupérer la latitude et longitude depuis les données du formulaire
        const latitude = this.siteFormData['_latitude_'] || this.siteFormData['latitude'] || this.siteFormData['Latitude'];
        const longitude = this.siteFormData['_longitude_'] || this.siteFormData['longitude'] || this.siteFormData['Longitude'];

        if (!latitude || !longitude) {
            alert('Coordonnées GPS non disponibles pour ce site');
            return;
        }

        // Construire l'URL RNB avec les coordonnées
        const rnbUrl = `https://rnb.beta.gouv.fr/carte?coords=${latitude}%2C${longitude}%2C18.00`;
        window.open(rnbUrl, '_blank');
    }

    // Nouvelle méthode pour accéder à UrbanSimul
    accessUrbanSimul() {
        if (!this.selected.site) {
            alert('Veuillez sélectionner un site d\'abord');
            return;
        }

        // Récupérer la latitude et longitude depuis les données du formulaire
        const latitude = this.siteFormData['_latitude_'] || this.siteFormData['latitude'] || this.siteFormData['Latitude'];
        const longitude = this.siteFormData['_longitude_'] || this.siteFormData['longitude'] || this.siteFormData['Longitude'];

        if (!latitude || !longitude) {
            alert('Coordonnées GPS non disponibles pour ce site');
            return;
        }

        // Construire l'URL UrbanSimul avec les coordonnées
        const urbanSimulUrl = `https://urbansimul-app.cerema.fr/map/#/map/full?cercle=none&view=${longitude},${latitude},17.00,0.0,0.0`;
        window.open(urbanSimulUrl, '_blank');
    }

}