import { Component, OnInit, OnDestroy } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
import { Subject } from 'rxjs';
import { takeUntil } from 'rxjs/operators';
import { PublicApiService, AccessKeyInfo, ParameterMetadata, KindOption } from '../../../services/public-api.service';
import { isIdentifierField as isTripletField } from '../../../shared/utils/identifiants';
import { PHOTO_MAX_BYTES, PHOTO_MAX_LABEL } from '../../../shared/utils/photo';
import { factorizeHelpPrefixes } from '../../../shared/utils/help-prefix';
import { aUneValeur, texteValeur } from '../../../shared/provenance/nature-valeur.util';

@Component({
    standalone: true,
    imports: [CommonModule, FormsModule],
    templateUrl: './site_form_public.component.html',
    styleUrls: ['./site_form_public.component.scss']
})
export class SiteFormPublicComponent implements OnInit, OnDestroy {
    private destroy$ = new Subject<void>();
    
    // Exposer Object pour le template
    Object = Object;
    
    // Clé d'accès et informations
    accessKey: string = '';
    keyInfo: AccessKeyInfo | null = null;
    isValidatingKey: boolean = false;
    keyValidationError: string = '';
    
    // Structure EXACTE du composant original
    default_group_name: string = 'Autres';
    /** Plafond des photos, pour l'afficher dans les zones de dépôt. */
    photoMaxLabel = PHOTO_MAX_LABEL;
    names: string[] = [];
    // null — et non un SafeHtml vide — quand le champ n'a pas d'aide : un
    // SafeHtml est toujours truthy, et *ngIf laisserait passer un encadré vide.
    helps: (SafeHtml | null)[] = [];
    types: string[] = [];
    
    // Nouvelle structure pour les groupes (INPUTS uniquement)
    inputsGroupedFields: { [group: string]: Array<{ name: string, type: string, help: SafeHtml | null }> } = {};
    // Champs calculés (affichés en bas en lecture seule)
    calculatedFields: Array<{ name: string, type: string, help: SafeHtml | null, group: string }> = [];
    // Regroupement des champs cotation par nom
    cotationGroups: { [key: string]: Array<{ name: string, type: string, help: SafeHtml | null }> } = {};
    // Regroupement des cotations par section/groupe
    cotationGroupsBySection: { [group: string]: { [cotationNom: string]: Array<{ name: string, type: string, help: SafeHtml | null }> } } = {};
    showCotationFields: {[key: string]: boolean} = {};
    
    siteFormData: {[paramName: string]: any} = {};
    siteFormDataPot: {[paramName: string]: any} = {};
    siteFormDataPlaceholders: {[paramName: string]: any} = {};
    siteFormDataPotPlaceholders: {[paramName: string]: any} = {};
    // Colonnes réservées (transversalité) : nom → module qui les remplit,
    // fourni par valuedatasgetpublic. Le catalogue n'est pas recopié ici.
    reservedFields: Record<string, string> = {};
    hasPotential: boolean = false;
    
    isLoadingData: boolean = false;
    errorMessage: string = '';

    /**
     * Ce que cet écran ne peut PAS dire, et qu'il doit donc annoncer.
     *
     * Le formulaire authentifié affiche, devant chaque valeur, d'où elle vient
     * — saisie, import, document lu, cartographie, enrichissement — et ce que
     * le calcul en a réellement vu. Cet écran-ci ne le peut pas : l'endpoint
     * public `/public-api/valuebuildingvalues` ne rend que
     * `{real_values, potential_values, has_potential}`, et n'appelle pas la
     * fonction de résolution qui produit `sources`, `provenance`, `masquage`
     * et les cinq natures. `PublicApiService.getBuildingValues` n'a donc rien
     * à en transmettre.
     *
     * C'est l'écran confié à un tiers, et c'est pour cela que ce bandeau
     * existe : un agent de terrain muni d'une clé voyait les pré-remplissages
     * automatiques strictement comme ses propres saisies. Faute de pouvoir
     * nommer l'origine de chaque valeur, l'écran dit au moins qu'il ne la
     * connaît pas — plutôt que de laisser croire que tout a été vérifié.
     *
     * À remplacer par l'affichage réel dès que l'une des deux portes sera
     * ouverte côté serveur (cf. le rapport de ce lot).
     */
    readonly provenanceIndisponible =
        'Les valeurs déjà présentes peuvent avoir été pré-remplies '
        + 'automatiquement : import de classeur, lecture de document, '
        + 'cartographie, enrichissement. Cet écran ne reçoit pas leur origine '
        + 'et ne peut donc pas la distinguer d\'une saisie vérifiée. '
        + 'Contrôlez une valeur avant de la confirmer, et corrigez-la si elle '
        + 'est fausse.';

    // Méthodes de calcul proposables et celle en cours. -1 = toutes, comme le
    // kind_id par défaut du FilterService de l'interface authentifiée : le
    // formulaire s'ouvre donc sur la même vue agrégée qu'avant.
    kinds: KindOption[] = [];
    selectedKindId: number = -1;

    constructor(
        private route: ActivatedRoute,
        private router: Router,
        private publicApiService: PublicApiService,
        private sanitizer: DomSanitizer
    ) {}
    
    ngOnInit() {
        // Récupérer l'access_key depuis les paramètres de route
        this.route.params.pipe(
            takeUntil(this.destroy$)
        ).subscribe(params => {
            this.accessKey = params['accessKey'];
            if (this.accessKey) {
                this.validateAndLoadData();
            } else {
                this.keyValidationError = 'Clé d\'accès manquante dans l\'URL';
            }
        });
    }
    
    ngOnDestroy() {
        this.destroy$.next();
        this.destroy$.complete();
    }
    
    /**
     * Valide la clé d'accès et charge les données
     */
    async validateAndLoadData() {
        this.isValidatingKey = true;
        this.keyValidationError = '';
        
        try {
            // Valider la clé
            this.keyInfo = await this.publicApiService.validateAccessKey(this.accessKey).toPromise() as AccessKeyInfo;
            
            if (!this.keyInfo) {
                throw new Error('Clé invalide ou expirée');
            }
            
            // Charger les métadonnées et valeurs
            await this.loadMetadataAndValues();
            
        } catch (error: any) {
            console.error('Erreur validation clé:', error);
            this.keyValidationError = error?.error?.error || 'Clé d\'accès invalide ou expirée';
        } finally {
            this.isValidatingKey = false;
        }
    }
    
    /**
     * Charge les métadonnées des paramètres et leurs valeurs
     */
    async loadMetadataAndValues() {
        this.isLoadingData = true;
        this.errorMessage = '';
        
        try {
            const metadataResponse = await this.publicApiService
                .getParametersMetadata(this.accessKey, this.selectedKindId)
                .toPromise();

            if (!metadataResponse) {
                throw new Error('Impossible de charger les métadonnées');
            }

            // La liste des méthodes ne dépend pas de celle qui est choisie : le
            // sélecteur reste complet d'un rechargement à l'autre.
            this.kinds = metadataResponse.kinds;

            // Organiser les INPUTS par groupe et CALCULATED séparément
            this.organizeMetadata(metadataResponse.inputs, metadataResponse.calculated_values);
            
            // Charger les valeurs actuelles en mode BASIC (inputs first)
            const valuesBasic = await this.publicApiService.getBuildingValues(this.accessKey, this.names, false).toPromise();
            if (valuesBasic) {
                // Peupler les données réelles
                this.siteFormData = {};
                for (const paramName of this.names) {
                    this.siteFormData[paramName] = valuesBasic.real_values[paramName];
                }
                
                // Peupler les valeurs potentielles si disponibles
                this.hasPotential = valuesBasic.has_potential;
                this.siteFormDataPot = {};
                if (valuesBasic.has_potential && valuesBasic.potential_values) {
                    for (const paramName of this.names) {
                        this.siteFormDataPot[paramName] = valuesBasic.potential_values[paramName];
                    }
                }
            }
            
            // Charger les placeholders en mode INDICATORFIRST (indicators first / keyholders)
            const valuesIndicators = await this.publicApiService.getBuildingValues(this.accessKey, this.names, true).toPromise();
            if (valuesIndicators) {
                // Peupler les placeholders avec les indicateurs
                this.siteFormDataPlaceholders = {};
                for (const paramName of this.names) {
                    this.siteFormDataPlaceholders[paramName] = valuesIndicators.real_values[paramName];
                }
                
                // Peupler les placeholders potentiels avec les indicateurs
                if (valuesIndicators.has_potential && valuesIndicators.potential_values) {
                    this.siteFormDataPotPlaceholders = {};
                    for (const paramName of this.names) {
                        this.siteFormDataPotPlaceholders[paramName] = valuesIndicators.potential_values[paramName];
                    }
                }
            }
            
        } catch (error: any) {
            console.error('Erreur chargement données:', error);
            // Le motif du backend est repris : un formulaire vide sans explication
            // ne se distingue pas d'un bâtiment sans données.
            const motif = error?.error?.error || error?.message || '';
            this.errorMessage = 'Erreur lors du chargement des données du bâtiment'
                + (motif ? ` : ${motif}` : '');
        } finally {
            this.isLoadingData = false;
        }
    }
    
    /**
     * Organise les métadonnées : INPUTS par groupe + CALCULATED séparés
     */
    private organizeMetadata(inputs: ParameterMetadata[], calculatedValues: ParameterMetadata[]) {
        this.names = [];
        this.helps = [];
        this.types = [];
        this.inputsGroupedFields = {};
        this.calculatedFields = [];
        this.cotationGroups = {};
        this.cotationGroupsBySection = {};
        
        this.reservedFields = {};
        // Traiter les INPUTS (organisation par groupe)
        inputs.forEach(param => {
            const name = param.name || '';
            if (param.reserved) {
                this.reservedFields[name] = param.reserved_source || '';
            }
            const type = param.type || 'str';
            const rawHelp = (param.help || '').trim();
            const help = rawHelp
                ? this.sanitizer.bypassSecurityTrustHtml(factorizeHelpPrefixes(rawHelp))
                : null;
            const group = param.group || this.default_group_name;
            
            this.names.push(name);
            this.helps.push(help);
            this.types.push(type);
            
            if (!this.inputsGroupedFields[group]) {
                this.inputsGroupedFields[group] = [];
            }
            this.inputsGroupedFields[group].push({ name, type, help });

            // Regroupement cotation (LOGIQUE IDENTIQUE)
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
        
        // Traiter les CALCULATED (affichage en bas, lecture seule)
        calculatedValues.forEach(param => {
            const name = param.name || '';
            const type = param.type || 'str';
            const rawHelp = (param.help || '').trim();
            const help = rawHelp
                ? this.sanitizer.bypassSecurityTrustHtml(factorizeHelpPrefixes(rawHelp))
                : null;
            const group = param.group || this.default_group_name;
            
            this.names.push(name);
            this.helps.push(help);
            this.types.push(type);
            
            this.calculatedFields.push({ name, type, help, group });
        });
    }
    
    /**
     * Extrait le nom de cotation d'un nom de champ (IDENTIQUE à l'original)
     */
    getCotationName(fieldName: string): string | null {
        const match = fieldName.match(/^COTATION (.+)$/i) ||
            fieldName.match(/^Commentaires COTATION (.+)$/i) ||
            fieldName.match(/^Alerte COTATION (.+)$/i);
        return match ? match[1] : null;
    }
    
    /**
     * Toggle affichage des champs de cotation
     */
    toggleCotation(cotationNom: string) {
        this.showCotationFields[cotationNom] = !this.showCotationFields[cotationNom];
    }
    
    /**
     * Formate une valeur d'option de select
     */
    formatSelectOption(val: string): string {
        // /\n/ et non /\\n/ : les types portent de vrais retours à la ligne, pas
        // la séquence littérale « \n » — même traitement que le formulaire
        // authentifié, sans quoi l'option s'affiche sur plusieurs lignes.
        return val.replace(/<br\s*\/?>/gi, ' : ').replace(/\n/g, ' : ');
    }
    
    /**
     * Change la méthode de calcul affichée et recharge le formulaire.
     *
     * Les données saisies sont déjà enregistrées au fil de l'eau (chaque champ
     * écrit au blur) : il n'y a rien à préserver entre deux méthodes.
     */
    onKindChange(event: Event) {
        const value = (event.target as HTMLSelectElement).value;
        this.selectedKindId = parseInt(value, 10);
        this.showCotationFields = {};
        this.loadMetadataAndValues();
    }

    /**
     * Détecte si un champ est un champ photo
     */
    isPhotoField(name: string): boolean {
        return name.toLowerCase().includes('photo');
    }

    /**
     * Les identifiants du triplet ne se saisissent pas : ils sont fixés par la
     * clé d'accès et rappelés dans le bandeau d'en-tête. Le backend refuse de
     * les écrire (403 MODIFICATION_TRIPLET_INTERDITE).
     */
    isIdentifierField(name: string): boolean {
        return isTripletField(name);
    }
    
    /**
     * Retourne l'URL de la photo pour affichage
     */
    getPhotoUrl(dataUrl: string | null | undefined): string {
        // Seule une data URL d'image est rendue telle quelle : la colonne est du
        // texte libre et peut contenir autre chose (cf. hasPhoto).
        if (dataUrl && typeof dataUrl === 'string' && dataUrl.startsWith('data:image')) {
            return dataUrl;
        }
        return 'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200"><rect fill="%23ddd" width="200" height="200"/><text x="50%" y="50%" text-anchor="middle" fill="%23999" font-size="16">Aucune photo</text></svg>';
    }
    
    /**
     * Lit un fichier image, le convertit en data URL et l'enregistre comme
     * n'importe quelle autre valeur — une photo est une colonne texte.
     *
     * Mêmes garde-fous que le formulaire authentifié : image seulement, et au
     * plus PHOTO_MAX_BYTES — un plafond calé sur ce que Django accepte en corps
     * de requête (cf. photo.ts).
     */
    onPhotoChange(paramName: string, event: Event, isPotential: boolean = false): void {
        const input = event.target as HTMLInputElement;
        const file = input.files?.[0];

        if (!file) return;

        if (!file.type.startsWith('image/')) {
            alert('Veuillez sélectionner un fichier image valide');
            input.value = '';
            return;
        }

        if (file.size > PHOTO_MAX_BYTES) {
            alert(`La taille de l'image ne doit pas dépasser ${PHOTO_MAX_LABEL}`);
            input.value = '';
            return;
        }

        const reader = new FileReader();
        reader.onload = (e: ProgressEvent<FileReader>) => {
            const base64String = e.target?.result as string;
            if (isPotential) {
                this.siteFormDataPot[paramName] = base64String;
            } else {
                this.siteFormData[paramName] = base64String;
            }
            this.onValueChange(paramName, isPotential);
        };
        reader.onerror = () => {
            alert('Erreur lors de la lecture du fichier image');
            input.value = '';
        };
        reader.readAsDataURL(file);
    }

    /** Déclenche le clic sur l'input file caché. */
    triggerPhotoInput(paramName: string, isPotential: boolean): void {
        const inputId = this.photoInputId(paramName, isPotential);
        const input = document.getElementById(inputId) as HTMLInputElement;
        if (input) {
            input.click();
        }
    }

    /** Vide la photo et l'enregistre vide, comme une valeur effacée. */
    removePhoto(paramName: string, isPotential: boolean): void {
        if (isPotential) {
            this.siteFormDataPot[paramName] = '';
        } else {
            this.siteFormData[paramName] = '';
        }
        this.onValueChange(paramName, isPotential);

        const input = document.getElementById(this.photoInputId(paramName, isPotential)) as HTMLInputElement;
        if (input) {
            input.value = '';
        }
    }

    /** Même convention d'id que le formulaire authentifié. */
    private photoInputId(paramName: string, isPotential: boolean): string {
        return isPotential ? `photo-input-pot-${paramName}` : `photo-input-${paramName}`;
    }

    /**
     * Vérifie qu'une photo est chargée.
     *
     * Même critère que le formulaire authentifié : une data URL d'image, et non
     * n'importe quelle chaîne non vide. La colonne est du texte libre ; sans ce
     * test, une valeur qui n'est pas une image afficherait une vignette cassée
     * et proposerait de la « changer ».
     */
    hasPhoto(dataUrl: string | null | undefined): boolean {
        return !!(dataUrl && typeof dataUrl === 'string' && dataUrl.startsWith('data:image'));
    }
    
    isReserved(paramName: string): boolean {
        return paramName in this.reservedFields;
    }

    /**
     * Pourquoi ce champ est grisé — en toutes lettres.
     *
     * `[disabled]="isReserved(...)"` grisait la case sans un mot : l'agent de
     * terrain ne pouvait pas savoir s'il manquait un droit, si la valeur était
     * protégée, ou si quelque chose était cassé. Le nom du module producteur
     * est pourtant déjà dans les métadonnées (`reserved_source`).
     */
    reservedNote(paramName: string): string {
        const module = this.reservedFields[paramName];
        return 'Rempli automatiquement par le module '
            + (module ? module : 'de transversalité')
            + ' — non modifiable ici.';
    }

    // ─── Les suggestions, et le bug du zéro ──────────────────────────────────
    //
    // `{{ siteFormDataPlaceholders[nom] || 'Aucune' }}` et
    // `[placeholder]="siteFormDataPlaceholders[nom] || ''"` apparaissaient
    // huit fois dans le gabarit. `0 || 'Aucune'` vaut `'Aucune'` en
    // JavaScript, et `0 || ''` vaut `''` : une suggestion valant légitimement
    // zéro s'annonçait donc « Aucune », ou ne s'affichait pas du tout.

    /** La suggestion en texte, ou la chaîne vide. Zéro est une valeur. */
    placeholderDe(paramName: string, potentiel: boolean = false): string {
        return texteValeur(potentiel
            ? this.siteFormDataPotPlaceholders[paramName]
            : this.siteFormDataPlaceholders[paramName]);
    }

    /** Le libellé de l'option vide d'une liste déroulante. */
    selectHintDe(paramName: string, potentiel: boolean = false): string {
        const valeur = potentiel
            ? this.siteFormDataPotPlaceholders[paramName]
            : this.siteFormDataPlaceholders[paramName];
        return aUneValeur(valeur)
            ? `-- Choisir une valeur -- (suggestion : ${texteValeur(valeur)})`
            : '-- Choisir une valeur -- (aucune suggestion)';
    }

    /**
     * Une valeur calculée, ou le mot qui remplace le nombre.
     *
     * `|| '-'` affichait un tiret pour un indicateur valant zéro, ce qui est
     * exactement le contraire : zéro est un résultat, l'absence n'en est pas
     * un. Un vide typographique est interdit, donc l'absence est écrite.
     */
    calculeeDe(paramName: string, potentiel: boolean = false): string {
        const valeur = potentiel
            ? this.siteFormDataPotPlaceholders[paramName]
            : this.siteFormDataPlaceholders[paramName];
        return aUneValeur(valeur) ? texteValeur(valeur) : 'non calculé';
    }

    /**
     * Appelée quand l'utilisateur modifie une valeur dans le formulaire
     * Envoie la nouvelle valeur au backend via l'API publique
     * Recharge ensuite la valeur depuis le backend pour confirmer la sauvegarde
     */
    onValueChange(paramName: string, isPotential: boolean = false) {
        if (!this.accessKey) {
            console.error('Clé d\'accès manquante');
            return;
        }
        // Colonne réservée (transversalité) : projetée, jamais saisie — le
        // serveur la refuserait (COLONNE_RESERVEE).
        if (this.isReserved(paramName)) {
            return;
        }
        
        const value = isPotential ? this.siteFormDataPot[paramName] : this.siteFormData[paramName];
        const target = isPotential ? 'potential' : 'real';
        
        console.log(`🔄 Modification de ${paramName} (${target.toUpperCase()}):`, value);
        
        // Appeler l'API pour sauvegarder la valeur avec le bon target
        this.publicApiService.setValue(this.accessKey, paramName, value, target)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: (response) => {
                    console.log('✅ Valeur sauvegardée:', response);
                    console.log('   Target:', response.target);
                    console.log('   Target label:', response.target_label);
                    
                    // Recharger le champ modifié en mode BASIC (inputs first) pour voir la vraie valeur
                    this.reloadField(paramName, isPotential);
                    
                    // Recharger tous les placeholders en mode INDICATORFIRST (pour voir les indicateurs recalculés)
                    if (!isPotential) {
                        this.reloadPlaceholders();
                    } else {
                        this.reloadPotPlaceholders();
                    }
                },
                error: (error) => {
                    console.error('❌ Erreur sauvegarde valeur:', error);
                    alert(`Erreur lors de la sauvegarde de ${paramName}: ${error?.error?.error || error.message}`);
                }
            });
    }
    
    /**
     * Recharge un champ spécifique depuis le backend en mode BASIC (inputs first)
     */
    private reloadField(paramName: string, isPotential: boolean = false) {
        // Mode BASIC: prioritize_indicators = false (cherche inputs d'abord)
        this.publicApiService.getBuildingValues(this.accessKey, [paramName], false)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: (response) => {
                    if (!isPotential) {
                        // Mettre à jour la valeur réelle
                        this.siteFormData[paramName] = response.real_values[paramName];
                        console.log(`🔄 Champ ${paramName} rechargé (BASIC):`, this.siteFormData[paramName]);
                    } else {
                        // Mettre à jour la valeur potentielle
                        if (response.has_potential && response.potential_values) {
                            this.siteFormDataPot[paramName] = response.potential_values[paramName];
                            console.log(`🔄 Champ POT ${paramName} rechargé (BASIC):`, this.siteFormDataPot[paramName]);
                        }
                    }
                },
                error: (error) => {
                    console.error(`Erreur rechargement champ ${paramName}:`, error);
                }
            });
    }
    
    /**
     * Recharge tous les placeholders en mode INDICATORFIRST (indicators first / keyholders)
     * Pour voir les valeurs calculées après modification
     */
    private reloadPlaceholders() {
        // Mode INDICATORFIRST: prioritize_indicators = true (cherche indicators/keyholders d'abord)
        this.publicApiService.getBuildingValues(this.accessKey, this.names, true)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: (response) => {
                    // Mettre à jour tous les placeholders avec les indicateurs recalculés
                    this.siteFormDataPlaceholders = {};
                    for (const paramName of this.names) {
                        this.siteFormDataPlaceholders[paramName] = response.real_values[paramName];
                    }
                    console.log('🔄 Placeholders rechargés (INDICATORFIRST)');
                },
                error: (error) => {
                    console.error('Erreur rechargement placeholders:', error);
                }
            });
    }
    
    /**
     * Recharge tous les placeholders potentiels en mode INDICATORFIRST
     */
    private reloadPotPlaceholders() {
        // Mode INDICATORFIRST: prioritize_indicators = true
        this.publicApiService.getBuildingValues(this.accessKey, this.names, true)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: (response) => {
                    // Mettre à jour tous les placeholders potentiels avec les indicateurs recalculés
                    if (response.has_potential && response.potential_values) {
                        this.siteFormDataPotPlaceholders = {};
                        for (const paramName of this.names) {
                            this.siteFormDataPotPlaceholders[paramName] = response.potential_values[paramName];
                        }
                        console.log('🔄 Placeholders POT rechargés (INDICATORFIRST)');
                    }
                },
                error: (error) => {
                    console.error('Erreur rechargement placeholders POT:', error);
                }
            });
    }
    
    /**
     * Export des données en JSON
     */
    exportJSON() {
        if (!this.keyInfo) return;
        
        const exportData = {
            access_info: {
                id_site: this.keyInfo.id_site,
                id_batiment: this.keyInfo.id_batiment,
                id_section: this.keyInfo.id_section,
                export_date: new Date().toISOString()
            },
            data: this.siteFormData
        };
        
        const blob = new Blob([JSON.stringify(exportData, null, 2)], { type: 'application/json' });
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `batiment_${this.keyInfo.id_batiment}_${new Date().toISOString().split('T')[0]}.json`;
        a.click();
        window.URL.revokeObjectURL(url);
    }
    
    /**
     * Affiche les informations de la clé
     */
    getKeyExpirationDate(): string {
        if (!this.keyInfo) return '';
        return new Date(this.keyInfo.expiration_date).toLocaleDateString('fr-FR');
    }
    
    /**
     * Vérifie si la clé expire bientôt (moins de 7 jours)
     */
    isKeyExpiringSoon(): boolean {
        if (!this.keyInfo) return false;
        const expirationDate = new Date(this.keyInfo.expiration_date);
        const now = new Date();
        const daysUntilExpiration = (expirationDate.getTime() - now.getTime()) / (1000 * 60 * 60 * 24);
        return daysUntilExpiration <= 7 && daysUntilExpiration > 0;
    }
    
    /**
     * Vérifie si la clé est expirée
     */
    isKeyExpired(): boolean {
        if (!this.keyInfo) return false;
        const expirationDate = new Date(this.keyInfo.expiration_date);
        return expirationDate < new Date();
    }
}
