import { Component, OnInit, OnDestroy, ElementRef } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { Subject } from 'rxjs';
import { takeUntil } from 'rxjs/operators';
import { PublicApiService, AccessKeyInfo, ParameterMetadata, ParametersMetadataResponse } from '../../../services/public-api.service';

//@ts-ignore
import * as Plotly from 'plotly.js-dist-min';

/**
 * Interface pour les données administratives du bâtiment
 */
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

/**
 * Interface pour les données complètes d'analyse d'un bâtiment
 */
interface BuildingData {
    idSite: string;
    idBatiment: string;
    idSection: string;
    adminData: BuildingAdminData | null;
    actualValues: { [param: string]: number | null };
    potentialValues: { [param: string]: number | null } | null;
    hasPotential: boolean;
    actualAdvices: { [param: string]: string | null };
    potentialAdvices: { [param: string]: string | null };
    actualAlerts: { [param: string]: string | null };
    potentialAlerts: { [param: string]: string | null };
}

@Component({
    standalone: true,
    imports: [CommonModule, FormsModule],
    templateUrl: './singular_analyse_public.component.html',
    styleUrls: ['./singular_analyse_public.component.scss']
})
export class SingularAnalysePublicComponent implements OnInit, OnDestroy {
    private destroy$ = new Subject<void>();
    
    // Clé d'accès et informations
    accessKey: string = '';
    keyInfo: AccessKeyInfo | null = null;
    isValidatingKey: boolean = false;
    keyValidationError: string = '';
    
    // Données d'analyse
    buildingData: BuildingData | null = null;
    
    // Paramètres disponibles
    noteParameters: string[] = [];  // Paramètres numériques pour le radar chart
    adviceParameters: string[] = [];  // Paramètres de conseils
    alertParameters: string[] = [];  // Paramètres d'alertes
    
    isLoadingData: boolean = false;
    errorMessage: string = '';
    
    // Progress tracking
    progress: { value: number; text: string } = { value: 0, text: '' };

    constructor(
        private route: ActivatedRoute,
        private router: Router,
        private publicApiService: PublicApiService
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
            
            // Lancer l'analyse
            await this.analyzeBuilding();
            
        } catch (error: any) {
            console.error('Erreur validation clé:', error);
            this.keyValidationError = error?.error?.error || 'Clé d\'accès invalide ou expirée';
        } finally {
            this.isValidatingKey = false;
        }
    }
    
    /**
     * Analyse le bâtiment associé à la clé
     * Suit le même workflow que le composant singular original
     */
    async analyzeBuilding() {
        if (!this.keyInfo) return;
        
        this.isLoadingData = true;
        this.errorMessage = '';
        this.progress = { value: 0, text: 'Chargement des métadonnées...' };
        
        try {
            // Étape 1: Charger les métadonnées pour identifier les paramètres
            const metadataResponse = await this.publicApiService.getParametersMetadata(this.accessKey).toPromise();
            
            if (!metadataResponse || (metadataResponse.inputs.length === 0 && metadataResponse.calculated_values.length === 0)) {
                throw new Error('Aucune métadonnée disponible');
            }
            
            console.log('📋 Métadonnées reçues:', metadataResponse.inputs.length + metadataResponse.calculated_values.length, 'paramètres');
            console.log('  - Inputs:', metadataResponse.inputs.length);
            console.log('  - Calculated:', metadataResponse.calculated_values.length);
            
            // Utiliser directement les calculated_values et inputs du backend
            const calculatedMetadata = metadataResponse.calculated_values;
            const inputsMetadata = metadataResponse.inputs;
            const allMetadata = [...inputsMetadata, ...calculatedMetadata];
            
            // Créer availableParameters exactement comme dans le composant original
            // = liste des NOMS des calculated_values numériques uniquement
            const availableParameters = calculatedMetadata
                .filter((calc: any) => this.isNumericType(calc.type))
                .map((calc: any) => calc.name);
            
            // Filtrer les notes avec le regex (comme l'original ligne 389-391)
            this.noteParameters = availableParameters.filter(param => 
                /^(NOTE|Note|note|QUOTE|Quote|quote|COTATION|Cotation|cotation)/i.test(param)
            );
            
            // Conseils : depuis TOUS les paramètres calculés (comme l'original ligne 398-400)
            this.adviceParameters = calculatedMetadata
                .filter((calc: any) => /^conseil/i.test(calc.name))
                .map((calc: any) => calc.name);
            
            // Alertes : depuis TOUS les paramètres (inputs + calculated)
            this.alertParameters = allMetadata
                .filter((param: any) => /^alerte/i.test(param.name))
                .map((param: any) => param.name);
            
            console.log('📊 Paramètres identifiés:', {
                notes: this.noteParameters.length,
                advices: this.adviceParameters.length,
                alerts: this.alertParameters.length
            });
            
            if (this.noteParameters.length === 0) {
                console.error('❌ Aucun paramètre de notes trouvé');
                throw new Error('Aucun paramètre de type "note" disponible pour l\'analyse');
            }
            
            // Étape 2: Récupérer TOUTES les valeurs (notes, conseils, alertes, admin) EN UNE SEULE REQUÊTE
            this.progress = { value: 20, text: 'Récupération des données du bâtiment...' };
            
            // Tous les paramètres à récupérer (notes + conseils + alertes + admin)
            const allParams = [
                'Nom établissement', 'Usage', 'Adresse', 'Commune', 'Gestionnaire',
                'Année de construction (ou dernière rénovation majeure)',
                'Nombre d\'occupants', 'Surface (SDP en m²)', 'photo',
                ...this.noteParameters,
                ...this.adviceParameters,
                ...this.alertParameters
            ];
            
            const allValues = await this.publicApiService.getBuildingValues(
                this.accessKey, 
                allParams, 
                false  // Mode BASIC
            ).toPromise();
            
            if (!allValues) {
                throw new Error('Impossible de récupérer les valeurs du bâtiment');
            }
            
            this.progress = { value: 50, text: 'Traitement des données...' };
            
            // Extraire les valeurs des notes (réelles et potentielles)
            const actualValues: { [param: string]: number | null } = {};
            for (const param of this.noteParameters) {
                const value = allValues.real_values[param];
                actualValues[param] = value !== null && value !== '' ? Number(value) : null;
            }
            
            let potentialValues: { [param: string]: number | null } | null = null;
            const hasPotential = allValues.has_potential;
            
            if (hasPotential && allValues.potential_values) {
                potentialValues = {};
                for (const param of this.noteParameters) {
                    const value = allValues.potential_values[param];
                    potentialValues[param] = value !== null && value !== '' ? Number(value) : null;
                }
            }
            
            // Extraire les données administratives
            const adminData: BuildingAdminData = {
                nomEtablissement: allValues.real_values['Nom établissement'] as string || null,
                usage: allValues.real_values['Usage'] as string || null,
                adresse: allValues.real_values['Adresse'] as string || null,
                commune: allValues.real_values['Commune'] as string || null,
                gestionnaire: allValues.real_values['Gestionnaire'] as string || null,
                anneeConstruction: allValues.real_values['Année de construction (ou dernière rénovation majeure)'] as string || null,
                nombreOccupants: allValues.real_values['Nombre d\'occupants'] as string || null,
                surface: allValues.real_values['Surface (SDP en m²)'] as string || null,
                photo: allValues.real_values['photo'] as string || null
            };
            
            // Extraire les conseils (réels et potentiels)
            const actualAdvices: { [param: string]: string | null } = {};
            const potentialAdvices: { [param: string]: string | null } = {};
            
            for (const param of this.adviceParameters) {
                actualAdvices[param] = allValues.real_values[param] as string || null;
                // Toujours initialiser potentialAdvices[param], même si null
                potentialAdvices[param] = (hasPotential && allValues.potential_values) 
                    ? (allValues.potential_values[param] as string || null)
                    : null;
            }
            
            // Extraire les alertes (réelles et potentielles)
            const actualAlerts: { [param: string]: string | null } = {};
            const potentialAlerts: { [param: string]: string | null } = {};
            
            for (const param of this.alertParameters) {
                actualAlerts[param] = allValues.real_values[param] as string || null;
                // Toujours initialiser potentialAlerts[param], même si null
                potentialAlerts[param] = (hasPotential && allValues.potential_values)
                    ? (allValues.potential_values[param] as string || null)
                    : null;
            }
            
            // Construire l'objet BuildingData
            this.buildingData = {
                idSite: this.keyInfo.id_site,
                idBatiment: this.keyInfo.id_batiment,
                idSection: this.keyInfo.id_section,
                adminData,
                actualValues,
                potentialValues,
                hasPotential,
                actualAdvices,
                potentialAdvices,
                actualAlerts,
                potentialAlerts
            };
            
            this.progress = { value: 100, text: 'Analyse terminée' };
            console.log('✅ Analyse terminée:', this.buildingData);
            
            // Générer la carte d'identité avec graphique
            setTimeout(() => this.generateIdentityCard(), 100);
            
        } catch (error: any) {
            console.error('❌ Erreur analyse:', error);
            this.errorMessage = error?.message || 'Erreur lors de l\'analyse du bâtiment';
        } finally {
            this.isLoadingData = false;
        }
    }
    
    /**
     * Détermine si un type de paramètre est numérique
     */
    private isNumericType(type: string): boolean {
        const numericTypes = ['number', 'float', 'double', 'integer', 'int', 'decimal', 'numeric'];
        return numericTypes.includes(type.toLowerCase());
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
    
    /**
     * Retourne l'URL de la photo
     */
    getPhotoUrl(dataUrl: string | null | undefined): string {
        if (!dataUrl || dataUrl === 'null') {
            return 'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200"><rect fill="%23ddd" width="200" height="200"/><text x="50%" y="50%" text-anchor="middle" fill="%23999" font-size="16">Aucune photo</text></svg>';
        }
        return dataUrl;
    }
    
    /**
     * Vérifie si une photo est disponible
     */
    hasPhoto(dataUrl: string | null | undefined): boolean {
        return !!dataUrl && dataUrl !== 'null';
    }
    
    /**
     * Génère la carte d'identité avec le graphique radar
     */
    private generateIdentityCard(): void {
        const container = document.getElementById('plotly-charts');
        if (!container) {
            console.error('Container plotly-charts introuvable');
            return;
        }
        
        container.innerHTML = '';
        
        if (!this.buildingData) {
            return;
        }
        
        this.createIdentityCard(this.buildingData, container);
    }
    
    /**
     * Crée la carte d'identité complète pour le bâtiment
     */
    private createIdentityCard(building: BuildingData, container: HTMLElement): void {
        // Créer un div pour la carte d'identité
        const cardDiv = document.createElement('div');
        cardDiv.id = 'identity-card-0';
        cardDiv.style.marginBottom = '40px';
        cardDiv.style.border = '2px solid #dee2e6';
        cardDiv.style.borderRadius = '12px';
        cardDiv.style.backgroundColor = '#fff';
        cardDiv.style.boxShadow = '0 4px 6px rgba(0, 0, 0, 0.1)';
        container.appendChild(cardDiv);
        
        const buildingLabel = 'Analyse du bâtiment';
        
        // Construction du HTML de la carte d'identité
        //
        // L'accès public ne transmet PAS la provenance : l'endpoint
        // `public-api/valuebuildingvalues` lit par `Bats.getValueForId`, qui
        // ignore la table de provenance, le masquage et la table des valeurs
        // par défaut. On ne peut donc pas distinguer ici une saisie d'un
        // pré-remplissage automatique — et c'est précisément ce qu'il faut
        // DIRE, plutôt que de laisser croire que tout ce qui s'affiche a été
        // vérifié. L'avertissement rendu plus bas le dit à l'utilisateur.
        // Levée de la limite : modification à porter dans
        // value_building_values_public.py et public-api.service.ts, hors
        // périmètre de ce chantier.
        //
        // Cette note vit ici, et non dans un commentaire HTML du littéral
        // ci-dessous : les backticks qu'elle contient y fermeraient la chaîne
        // de gabarit en plein milieu, ce qui a déjà cassé la compilation une
        // fois. Rien de ce qui entre dans ce littéral ne doit porter de
        // backtick ni de `${`.
        let html = `
            <div style="padding: 20px;">
                <!-- En-tête avec titre -->
                <h3 style="margin: 0 0 20px 0; color: #2c3e50; border-bottom: 3px solid #3498db; padding-bottom: 10px;">
                    🏢 ${buildingLabel}
                </h3>

                <p class="ui-notice ui-notice--info" style="margin-bottom: 20px;">
                    L'origine des valeurs n'est pas transmise par l'accès public : sur cette
                    page, une valeur pré-remplie automatiquement — import, cartographie,
                    enrichissement — s'affiche exactement comme une saisie vérifiée. Ne la
                    tenez pas pour attestée sans la confronter à la source.
                </p>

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
        
        // Section des alertes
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
                    <div id="radar-chart-0" style="min-height: 450px;"></div>
                    <!-- Les critères non évalués, comptés et nommés. Rempli par
                         ecrireNonEvalues(). -->
                    <div id="radar-non-evalues-0"></div>
                </div>
        `;
        
        // Section des conseils
        if (this.adviceParameters.length > 0) {
            const uniqueAdvices = this.getFilteredAdvices(building);
            const normalAdvices = uniqueAdvices.filter(a => a.type === 'normal');
            const greyedAdvices = uniqueAdvices.filter(a => a.type === 'greyed');
            // Troisième état : la comparaison n'a pas eu lieu, faute de jumeau.
            const unknownAdvices = uniqueAdvices.filter(a => a.type === 'inconnu');
            const activeAdvices = [...normalAdvices, ...unknownAdvices];

            if (activeAdvices.length > 0 || greyedAdvices.length > 0) {
                // Les classes `ui-*` viennent de la feuille GLOBALE, non
                // encapsulée : elles s'appliquent donc à ce balisage injecté.
                // Les trois hexadécimaux qui vivaient ici (`#2c3e50`,
                // `#f39c12`, `#fff3cd`) ne suivaient ni le thème ni le mode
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
                
                // Conseils grisés (section déroulable)
                if (greyedAdvices.length > 0) {
                    // Commande du repli : niveau secondaire du socle.
                    //
                    // Le `style=` en ligne a disparu — il portait un gris en dur
                    // (`#e9ecef` / `#6c757d`) sans lien avec le thème — ainsi
                    // que les `onmouseover` / `onmouseout`, qui écrivaient le
                    // survol dans l'attribut `style` et auraient donc battu
                    // toute règle CSS. `.ui-btn--secondary:hover` s'en charge.
                    //
                    // Les classes `ui-*` fonctionnent ici même si ce balisage
                    // naît d'un `innerHTML` : elles viennent de la feuille
                    // GLOBALE, qui n'est pas encapsulée — à la différence des
                    // classes de ce composant, qui n'atteindraient jamais ces
                    // nœuds.
                    //
                    // `aria-expanded` est désormais tenu à jour par le même
                    // gestionnaire que l'affichage : l'état annoncé et l'état
                    // visible ne peuvent plus diverger.
                    html += `
                        <div style="margin-top: 20px;">
                            <button
                                type="button"
                                id="toggle-greyed-advices-0"
                                class="ui-btn ui-btn--secondary ui-btn--block sap-greyed-toggle"
                                aria-expanded="false"
                                aria-controls="greyed-advices-content-0"
                                onclick="
                                    const content = document.getElementById('greyed-advices-content-0');
                                    const icon = document.getElementById('greyed-advices-icon-0');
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
                                <span>
                                    <span id="greyed-advices-icon-0" aria-hidden="true" style="margin-right: 8px;">▶</span>
                                    Conseils non applicables à priori (${greyedAdvices.length})
                                </span>
                                <span class="sap-greyed-hint">
                                    Cliquez pour afficher/masquer
                                </span>
                            </button>

                            <div id="greyed-advices-content-0" style="display: none; margin-top: 10px;">
                                <p class="ui-notice ui-notice--info" style="margin-bottom: 15px; font-style: italic;">
                                    Ces conseils sont présents dans les deux versions (réel et potentiel), ils sont donc probablement non applicables dans ce contexte.
                                </p>
                    `;
                    
                    // Le gris d'un conseil inapplicable vient des jetons neutres :
                    // `#e9ecef` et `#6c757d` étaient deux gris en dur, aveugles
                    // au mode sombre.
                    greyedAdvices.forEach(advice => {
                        html += `
                            <div style="margin-bottom: 10px; padding: 15px; display: block;
                                        border-radius: var(--app-radius-md);
                                        background: var(--app-neutral-subtle);
                                        border-left: 4px solid var(--app-neutral-border);
                                        color: var(--app-neutral-text);">
                                ${advice.content}
                            </div>
                        `;
                    });
                    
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
        
        // Générer le radar chart
        setTimeout(() => {
            this.createRadarChart(building, 0);
        }, 100);
    }
    
    /**
     * La sentinelle `-1` ne vaut pas une note : elle dit « non évalué ».
     *
     * Une valeur absente non plus. La version précédente écartait bien `-1`
     * des axes réels, mais rendait ensuite `item.actual || 0` : avec un axe
     * radial borné à [1, 4], un `0` est rogné à `1` — la meilleure note. Et
     * sur le potentiel, `-1` n'était pas même écarté.
     */
    private nonEvaluee(v: number | null | undefined): boolean {
        return v === null || v === undefined || Number.isNaN(Number(v)) || Number(v) === -1;
    }

    /**
     * La valeur courante d'un jeton de couleur.
     *
     * Plotly n'accepte qu'une couleur littérale : lire le jeton au moment du
     * dessin est la seule façon de suivre le thème sans recopier un
     * hexadécimal ici. **N'appeler que sur `--app-quality-*` et
     * `--app-chart-1..8`** : les jetons de statut passent par `color-mix()` en
     * mode sombre, que Plotly ne sait pas lire.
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
     * Écrit, sous le graphique, le décompte des critères non évalués.
     *
     * *Une absence silencieuse est un mensonge* — et cet écran est celui qui
     * est confié à un tiers. `textContent` et non `innerHTML` : les libellés
     * sont des noms de colonnes venus d'un classeur.
     */
    private ecrireNonEvalues(index: number, reels: string[], potentiels: string[]): void {
        const hote = document.getElementById(`radar-non-evalues-${index}`);
        if (!hote) { return; }
        hote.textContent = '';
        const ligne = (texte: string) => {
            const p = document.createElement('p');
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
     * Crée le graphique radar avec Plotly
     */
    private createRadarChart(building: BuildingData, index: number): void {
        const chartContainer = document.getElementById(`radar-chart-${index}`);
        if (!chartContainer) {
            console.error(`Conteneur radar-chart-${index} introuvable`);
            return;
        }
        
        // La sentinelle `-1` dit « non évalué » : un tel axe n'est PAS tracé.
        // Une valeur absente non plus — l'ancien `|| 0`, avec un axe radial
        // borné à [1, 4], la rognait à `1`, c'est-à-dire la MEILLEURE note.
        // Les deux cas sont écartés, puis comptés et nommés sous le graphique.
        const filteredData = this.noteParameters
            .map(param => ({
                param,
                actual: building.actualValues[param],
                potential: building.potentialValues?.[param] ?? null
            }))
            .filter(item => !this.nonEvaluee(item.actual));

        const ecartes = this.noteParameters.filter(p => this.nonEvaluee(building.actualValues[p]));
        const potentielEcartes = building.hasPotential
            ? filteredData.filter(item => this.nonEvaluee(item.potential)).map(item => item.param)
            : [];
        this.ecrireNonEvalues(index, ecartes, potentielEcartes);

        // Si aucune donnée valide
        if (filteredData.length === 0) {
            // État vide du socle. `ui-state` vient de la feuille globale, non
            // encapsulée : elle s'applique donc même à du balisage injecté par
            // `innerHTML`. Les deux `color: #6c757d` en dur ont disparu avec.
            chartContainer.textContent = '';
            const etat = document.createElement('div');
            etat.className = 'ui-state ui-state--empty';
            const titre = document.createElement('strong');
            titre.textContent = '📊 Analyse indisponible';
            const detail = document.createElement('span');
            detail.textContent = ecartes.length > 0
                ? `Aucun critère évalué : les ${ecartes.length} critères de notation de `
                  + 'ce bâtiment valent « non évalué ».'
                : 'Aucune donnée de notation disponible pour ce bâtiment';
            etat.appendChild(titre);
            etat.appendChild(detail);
            chartContainer.appendChild(etat);
            return;
        }

        const categories = filteredData.map(item => item.param);
        // `null` et non `0` : un trou reste un trou, et Plotly ne le relie pas.
        const actualValues = filteredData.map(
            item => this.nonEvaluee(item.actual) ? null : Number(item.actual));
        const potentialValues = filteredData.map(
            item => this.nonEvaluee(item.potential) ? null : Number(item.potential));

        // Fermer le polygone
        const closedCategories = [...categories, categories[0]];
        const closedActual = [...actualValues, actualValues[0]];
        const closedPotential = [...potentialValues, potentialValues[0]];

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

        // Trace 2: Valeurs potentielles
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

        const minValue = 1;
        const maxValue = 4;

        // Anneaux colorés de fond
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

        // L'échelle de qualité du socle, de la pire note à la meilleure. Étaient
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
            if (trace.line) trace.line.width = 3;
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
     * Filtre et prépare les alertes pour affichage
     */
    private getFilteredAlerts(building: BuildingData): Array<{ content: string, potentialContent?: string }> {
        const alerts: Array<{ content: string, potentialContent?: string }> = [];
        
        this.alertParameters.forEach(param => {
            const actualAlert = building.actualAlerts[param];
            const potentialAlert = building.potentialAlerts[param];
            
            const hasActual = actualAlert && actualAlert.trim() !== '' && actualAlert !== '-1';
            const hasPotential = potentialAlert && potentialAlert.trim() !== '' && potentialAlert !== '-1';
            
            if (hasActual) {
                const alert: { content: string, potentialContent?: string } = {
                    content: actualAlert.trim()
                };
                
                if (hasPotential && potentialAlert.trim() !== actualAlert.trim()) {
                    alert.potentialContent = potentialAlert.trim();
                }
                
                alerts.push(alert);
            }
        });
        
        return alerts;
    }
    
    /**
     * Classe les conseils en trois états — et le troisième compte.
     *
     * **Le défaut corrigé.** Le tri se faisait par égalité stricte de chaînes
     * HTML avec le jumeau `_POT`, et sans jumeau rien n'était jamais écarté :
     * la cinquantaine de recommandations que la méthode retient se présentait
     * comme entièrement active, sans qu'un mot le dise. Sur un écran confié à
     * un tiers, c'est l'ambiguïté la plus lourde de conséquences.
     *
     * Le tri reste une comparaison de chaînes : l'inventaire serveur
     * (`POST /v1/calculationconseils`) demande un groupe et un `kind_id`, que
     * la clé d'accès publique ne porte pas. Mais `inconnu` existe désormais,
     * et la page l'écrit en toutes lettres.
     */
    private getFilteredAdvices(building: BuildingData): Array<{ type: 'normal' | 'greyed' | 'inconnu', content: string }> {
        const advices: Array<{ type: 'normal' | 'greyed' | 'inconnu', content: string }> = [];

        this.adviceParameters.forEach(param => {
            const actualAdvice = building.actualAdvices[param];
            const potentialAdvice = building.potentialAdvices[param];

            const actualDivs = this.extractDivsFromHtml(actualAdvice || '');
            const potentialDivs = this.extractDivsFromHtml(potentialAdvice || '');

            actualDivs.forEach(actualDiv => {
                if (!building.hasPotential) {
                    // Aucun jumeau : la comparaison n'a PAS eu lieu. Ce n'est
                    // ni « applicable » ni « non applicable ».
                    advices.push({ type: 'inconnu', content: actualDiv });
                    return;
                }

                const existsInPotential = potentialDivs.some(potDiv => potDiv === actualDiv);

                if (existsInPotential) {
                    advices.push({ type: 'greyed', content: actualDiv });
                } else {
                    advices.push({ type: 'normal', content: actualDiv });
                }
            });
        });

        return advices;
    }
    
    /**
     * Extrait les divs d'un contenu HTML.
     *
     * `DOMParser` et non `div.innerHTML` : un `<div>` détaché reçoit bien le
     * balisage, mais le navigateur y **charge les images** — donc exécute un
     * `<img src=x onerror=…>`. Le document rendu par `DOMParser` est inerte.
     * Cela ne protège que l'étape de LECTURE : cette page réinjecte ensuite
     * ces blocs par `innerHTML`, et c'est ce qui reste à retirer en la faisant
     * converger vers `app-identity-card`, qui rend les rubriques en texte.
     */
    private extractDivsFromHtml(html: string): string[] {
        if (!html || html.trim() === '' || html === '-1') {
            return [];
        }

        const divs: string[] = [];
        const doc = new DOMParser().parseFromString(html.trim(), 'text/html');

        const divElements = doc.body.querySelectorAll(':scope > div');
        divElements.forEach(div => {
            divs.push(div.outerHTML.trim());
        });

        return divs;
    }
}

