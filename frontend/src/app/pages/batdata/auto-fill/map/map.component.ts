import { Component, AfterViewInit, OnDestroy, ViewEncapsulation, effect, ElementRef, ViewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { RolesService } from '../../../../services/roles_service';
import { ROLE, ROLES_SAISIE } from '../../../../app.policies';
import { GroupKindSelectorComponent } from '../../../../shared/group-kind-selector/group-kind-selector.component';
import { FilterService } from '../../../../shared/filter_service';
import { BatService } from '../../../../services/bat_service';
import { BuildingApiService } from '../../../../services/building_api_service';
import { GroupService } from '../../../../services/group_service';
import { MapService } from '../../../../services/map_service';
import { LczCeremaService } from '../../../../services/lcz_cerema_service';
import { BackendRequestManager } from '../../../../shared/backend-request-manager';
import { MultiServiceManager, ResultatApplication } from '../../../../shared/recursive_call_manager';
import { MapPageTemplate } from '../../../../shared/map-page/map-page-template.model';
import { DEFAULT_MAP_PAGE_TEMPLATE } from '../../../../shared/map-page/default-map-page-template.const';
import { BulleContext, colonnesDesBulles, resolveBulle } from '../../../../shared/map-page/resolve-bulle';
import { firstValueFrom } from 'rxjs';
import { DonneeAffichee, RegleCarto, RepresentationDonnee } from '../../../../shared/map-page/map-page-template.model';
import {
  AUTRES, COULEURS_SEUILS_DIRECT as COLORS_DIRECT, COULEURS_SEUILS_INDIRECT as COLORS_INDIRECT,
  DonneeEffective, categorieDe, categoriesEffectives, couleurDonnee, donneesDisponibles,
  donneesEffectives, legendeDonnee, libelleDonnee, normaliserDonnee, representationEffective,
} from '../../../../shared/map-page/donnees-batiments';
import {
  DonneeEntree, EntreeCarte, GRIS, appliquerRegle, cleDeValeur, colorvalueDe, couleurDeColorvalue,
  entreesDeLaListe, manquesDeRegle, normaliserRegle, reglesEffectives, valeurEcrite,
} from '../../../../shared/map-page/regles-carto';
import {
  CODES_LCZ, NIVEAU_TUILES_MIN, citationDuCalcul, couleurLcz,
  couvertureDuTampon, couvertureMinimale, etiquetteLcz, lczAffichable,
  libelleDuFondLcz, libelleLcz, manquesDuCalcul, surfacesDansTampon,
  valeurDuCalcul,
} from '../../../../shared/map-page/lcz-cerema';
import * as L from 'leaflet';

/** Couleur d'un fond qui n'a pas de règle : il s'affiche, sans rien dire de ses valeurs. */
const COULEUR_SANS_REGLE = '#3388ff';

/**
 * Zoom en deçà duquel un fond WFS n'est pas lu. Les géométries que publie
 * Géorisques sont départementales : à l'échelle d'une région, une seule
 * fenêtre en rapporterait plusieurs dizaines de mégaoctets.
 */
const ZOOM_MIN_WFS = 11;

/**
 * Échappe un texte venu d'un fichier importé avant de l'écrire dans une bulle
 * HTML. Les propriétés d'un GeoJSON classique viennent de n'importe où : les
 * injecter brutes, comme le faisait l'ancienne bulle, ouvrait la page à un
 * `<img onerror>` glissé dans un attribut.
 */
function echapper(texte: unknown): string {
  return String(texte ?? '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

/**
 * Champs spéciaux du triplet, et la colonne du parc qui les porte. Le template
 * écrit `$id_site` ; c'est « Id Site » qu'il faut demander au backend.
 */
const COLONNES_TRIPLET: Record<string, string> = {
    '$id_site': 'Id Site',
    '$id_batiment': 'Id Batiment',
    '$id_section': 'Id Section',
};

// L'échelle de couleurs des seuils (`COLORS_DIRECT`, `COLORS_INDIRECT`) vit
// dans `donnees-batiments.ts` : le paramétrage des données affichées en
// montre la légende, et deux déclarations finiraient par diverger.

/** Un paramètre de la liste « paramètre affiché ». */
interface ParametreAffiche {
    value: string;
    label: string;
    seuils?: number[] | null;
    sens?: string | null;
    titres?: string[] | null;
    /** Réglée au paramétrage : elle commande la couleur et la légende. Absente : l'ancienne lecture. */
    representation?: RepresentationDonnee | null;
}

/** Un groupe de la liste, rendu en `optgroup` quand il a un libellé. */
interface GroupeDeParametres {
    libelle: string;
    parametres: ParametreAffiche[];
}

interface BuildingData {
    id: number;
    datas: (string | number | boolean | null)[];
}

@Component({
    standalone: true,
    imports: [CommonModule, FormsModule, GroupKindSelectorComponent],
    templateUrl: './map.component.html',
    styleUrl: './map.component.scss',
    // Leaflet (et Cesium) injectent la quasi-totalité de leur DOM (tuiles,
    // panes, contrôles, popups) via document.createElement, en dehors du
    // template Angular. Avec l'encapsulation par défaut (Emulated), ces
    // noeuds ne portent jamais l'attribut _ngcontent-* qu'Angular ajoute
    // aux sélecteurs du composant : tout le CSS ciblant .leaflet-* serait
    // silencieusement mort. ::ng-deep est l'échappatoire historique, mais
    // l'équipe Angular en déconseille tout nouvel usage ; ViewEncapsulation.None
    // est la méthode documentée pour un composant dont le rôle est justement
    // de styler du DOM tiers non généré par Angular.
    encapsulation: ViewEncapsulation.None,
    // Ce composant n'a pas de `selector` (monté uniquement par le routeur),
    // et sous ViewEncapsulation.None un sélecteur CSS `:host` n'est jamais
    // réécrit par Angular : il reste littéral dans la feuille de style
    // globale et ne matche donc plus rien (`:host` n'a de sens que dans un
    // Shadow DOM). Le layout de l'élément hôte doit donc passer par la
    // propriété `host`, indépendante de l'encapsulation — sans cela l'hôte
    // n'a plus aucune contrainte de hauteur dans le layout flex du parent
    // (.layout-content-inner), et .map-container (min-height: 100vh) grossit
    // sans plafond au lieu de rester borné à la hauteur de page disponible.
    // `container-type: size` donne à .map-stage l'unité 100cqh (hauteur
    // visible de l'hôte) ; `overflow-anchor: none` laisse pinMapStage seul
    // maître du défilement quand le sélecteur change de hauteur.
    host: {
        style: 'display: flex; flex-direction: column; width: 100%; height: 100%; overflow-y: auto; container-type: size; overflow-anchor: none;'
    }
})
export class MapComponent implements AfterViewInit, OnDestroy {
    // Bloc bandeau + carte, sur lequel la page s'ouvre défilée
    @ViewChild('mapStage') private mapStageRef!: ElementRef<HTMLElement>;
    private stagePinned = true;
    private stageResizeObserver: ResizeObserver | null = null;
    private readonly onHostScroll = () => {
        // Un écart avec la position cible ne peut venir que de l'utilisateur
        // (un rognage par le navigateur retombe exactement sur la cible).
        if (Math.abs(this.hostElement.scrollTop - this.stageScrollTop()) > 1) {
            this.stagePinned = false;
            this.releaseStagePin();
        }
    };

    // Données
    private buildings: BuildingData[] = [];
    private names: string[] = [];
    private types: string[] = [];
    /**
     * Les sources enregistrées (fonds importés et WFS). Ce ne sont pas les
     * cartes de la liste : celles-ci sont les règles (`entrees`), et une source
     * n'apparaît qu'à travers elles.
     */
    private geoJsonList: string[] = [];
    /** Type de chaque fond : `geojson` (importé) ou `wfs` (lu chez le service). */
    private typesParCarte: Record<string, string> = {};
    /** Les cartes de la liste : une par règle effective du groupe, sous son nom. */
    private entrees: EntreeCarte[] = [];
    /** Le nom de la carte affichée (une règle, ou les LCZ). Vide : aucune. */
    private carteAffichee = '';
    /** Ce qui empêche un fond WFS de s'afficher, dit dans la légende. Vide : rien. */
    private diagnosticWfs = '';
    /** Numéro de la dernière lecture WFS lancée : une réponse plus ancienne est jetée. */
    private demandeWfs = 0;
    private minuteurWfs: any = null;
    private selectedGeoJson = '';

    // Les LCZ du Cerema : un fond de plus dans la liste, qui n'est pas un fond
    // enregistré. Il n'est pas lu par le backend mais par le navigateur, à
    // l'adresse que le template donne.
    private lczAffichees = false;
    private lczTuiles: L.TileLayer | null = null;
    /** Ce qui empêche les LCZ de s'afficher, dit dans la légende. Vide : rien. */
    private lczDiagnostic = '';
    private lczTuilesEnErreur = 0;

    // Carte et couches
    private map: L.Map | null = null;
    private mapResizeObserver: ResizeObserver | null = null;
    private geoJsonLayer: L.GeoJSON | null = null;
    // L.Layer et non L.CircleMarker : un point déplaçable est un L.Marker,
    // seul type que Leaflet accepte de rendre draggable. Les deux cohabitent
    // selon le réglage du groupe.
    private buildingMarkers: L.Layer[] = [];

    // Template de page carte du groupe (usergroup.maptemplate), gardé côté
    // serveur. Le défaut livré reproduit la bulle qui était écrite en dur ici.
    private mapTemplate: MapPageTemplate = DEFAULT_MAP_PAGE_TEMPLATE;
    
    // Éléments DOM
    private geoJsonSelectElement: HTMLSelectElement | null = null;
    // Contrôles dont la visibilité dépend du rôle. Gardés en référence parce
    // qu'ils sont créés avant que les rôles soient connus. L'import et la
    // suppression des sources se font dans le paramétrage, plus ici.
    private applyBtnElement: HTMLElement | null = null;
    private applyAllBtnElement: HTMLElement | null = null;
    private paramSelectElement: HTMLSelectElement | null = null;

    // Progression du chargement
    private isLoadingBuildings = false;
    private loadingProgress = 0;
    private progressBarElement: HTMLDivElement | null = null;
    
    // Règles des fonds (template du groupe) : chacune est une carte de la liste
    // — comment un fond se colore, et ce qu'il écrit s'il écrit quelque chose.
    // `regleAffichee` est la règle de la carte affichée.
    private regleAffichee: RegleCarto | null = null;
    /** Règles par défaut, communes à tous les groupes (`/v1/mapreglesdefaut`). */
    private reglesDefaut: RegleCarto[] = [];
    /** Les données d'entrée du kind affiché, avec leur type : ce qu'une règle peut écrire. */
    private donneesEntree: DonneeEntree[] = [];

    // Données affichées sur les bâtiments (template du groupe et valeurs par
    // défaut) : ce que la liste « paramètre affiché » propose.
    /** Valeurs par défaut, communes à tous les groupes (`/v1/mapdonneesdefaut`). */
    private donneesAfficheesDefaut: DonneeAffichee[] = [];
    /** Les noms que `/v1/valuedatas` rend pour la méthode du filtre. */
    private entreesDuKind: string[] = [];
    private indicateursDuKind: string[] = [];
    private nomsCharges = false;

    // Paramètres sélectionnés
    private selectedParameter: string = '';
    private parameters: ParametreAffiche[] = [];
    private calculatedValuesMeta: { name: string; type: string; seuils?: number[] | null; sens?: string | null; titres?: string[] | null }[] = [];

    // Territoire de travail (BDTOPO / geo.api.gouv.fr)
    private territoryLayer: L.GeoJSON | null = null;
    private territorySearchTimeout: any = null;
    public territoryScale: string = 'region';
    public territoryEntities: { code: string, nom: string }[] = [];
    public territoryEntityCode: string = '';
    public territorySearchQuery: string = '';
    public isTerritorySearchVisible: boolean = false;
    public isTerritoryLoading: boolean = false;

    private multiServiceManager: MultiServiceManager;
    public progress: { value: number; text: string; header: string };
    public currentDate: string = new Date().toLocaleDateString('fr-FR');
    public isLegendCollapsed = false;

    public toggleLegend(): void {
        this.isLegendCollapsed = !this.isLegendCollapsed;
    }

    constructor(
        private batService: BatService,
        private buildingApiService: BuildingApiService,
        private filterService: FilterService,
        private groupService: GroupService,
        private mapService: MapService,
        private lczService: LczCeremaService,
        private backendRequestManager: BackendRequestManager,
        private rolesService: RolesService,
        private hostRef: ElementRef<HTMLElement>
    ) {
        // Les contrôles de la carte sont construits une fois, en DOM impératif
        // (Leaflet), donc avant que /api/user ait répondu : décider de leur
        // visibilité au moment de leur création les laisserait cachés pour
        // toujours. On réapplique les rôles à chaque changement de profil.
        effect(() => {
            this.rolesService.currentRoles();
            this.appliquerRolesAuxControles();
        });
        this.backendRequestManager.clean();
        this.multiServiceManager = new MultiServiceManager(
            this.batService,
            this.buildingApiService,
            null, // ConsumptionService supprimé (module performances réelles)
            this.mapService,
            this.filterService,
            this.backendRequestManager
        );
        // Attribut progress partagé
        this.progress = new Proxy(
            { value: 0, text: '', header: 'Application des valeurs GeoJSON...' },
            {
                set: (target: any, prop: string, value: any) => {
                    target[prop] = value;
                    this.updateProgressFromMultiService(target.text, target.value, target.header);
                    return true;
                }
            }
        );
    }
    ngAfterViewInit(): void {
        this.initializeMap();
        this.addGeoJsonControl();
        this.pinMapStage();
        // Replier la légende par défaut sur petits écrans
        if (window.innerWidth <= 768) {
            this.isLegendCollapsed = true;
        }
        // Pré-charger la liste initiale (régions)
        this.loadTerritoryList('region');
        // Les données seront chargées via onSelectionReady()
    }

    private get hostElement(): HTMLElement {
        return this.hostRef.nativeElement;
    }

    // Défilement de l'hôte qui amène .map-stage en haut de la zone visible
    private stageScrollTop(): number {
        const host = this.hostElement;
        return this.mapStageRef.nativeElement.getBoundingClientRect().top
            - host.getBoundingClientRect().top + host.scrollTop;
    }

    // Ouvre la page défilée sur le bandeau + carte, le sélecteur Parc /
    // Méthode / filtres au-dessus. Ce sélecteur se remplit après coup
    // (requêtes) : on suit ses changements de hauteur jusqu'à ce que
    // l'utilisateur défile lui-même.
    private pinMapStage(): void {
        const host = this.hostElement;
        const apply = () => {
            if (this.stagePinned) host.scrollTop = this.stageScrollTop();
        };
        apply();
        host.addEventListener('scroll', this.onHostScroll, { passive: true });
        const container = host.querySelector('.map-container');
        if (container) {
            this.stageResizeObserver = new ResizeObserver(apply);
            this.stageResizeObserver.observe(container);
        }
    }

    private releaseStagePin(): void {
        this.hostElement.removeEventListener('scroll', this.onHostScroll);
        this.stageResizeObserver?.disconnect();
        this.stageResizeObserver = null;
    }

    private resetState(): void {
        this.backendRequestManager.clean();
        
        // Nettoyer la carte
        this.clearAllMarkers();
        if (this.geoJsonLayer) {
            this.map?.removeLayer(this.geoJsonLayer);
            this.geoJsonLayer = null;
        }
        
        // Réinitialiser les données
        this.buildings = [];
        this.names = [];
        this.types = [];
        this.geoJsonList = [];
        this.typesParCarte = {};
        this.entrees = [];
        this.carteAffichee = '';
        this.diagnosticWfs = '';
        this.demandeWfs++;
        if (this.minuteurWfs) clearTimeout(this.minuteurWfs);
        this.selectedGeoJson = '';
        this.lczAffichees = false;
        this.selectedParameter = '';
        this.parameters = [];
        this.calculatedValuesMeta = [];
        this.entreesDuKind = [];
        this.indicateursDuKind = [];
        this.nomsCharges = false;

        this.regleAffichee = null;
        this.donneesEntree = [];
        this.updateGeoJsonSelect();

        // Réinitialiser les états de chargement
        this.isLoadingBuildings = false;
        this.loadingProgress = 0;
        
        console.log('🧹 État de la carte réinitialisé');
    }
    
    private loadData(): void {
        this.resetState();
        this.loadGeoJsonList();
        this.loadParameterNames();
        this.loadReglesDefaut();
        this.loadDonneesAfficheesDefaut();
        // Le template commande le contenu des bulles, les colonnes à demander
        // et le groupement de la liste des fonds : il est chargé en dernier et
        // réapplique ce qui dépend de lui quand il arrive. On n'appelle pas
        // addBuildingMarkers() ici — un marqueur par bâtiment, c'est une
        // requête par bâtiment, et le tracé réel est déclenché par le choix
        // d'un paramètre.
        this.loadMapTemplate();
    }

    /**
     * Template de page carte du groupe. En cas d'absence ou d'échec, le défaut
     * livré avec le frontend s'applique : il reproduit exactement la bulle qui
     * était écrite en dur dans ce fichier, donc la page ne régresse pas.
     */
    private loadMapTemplate(): void {
        const groupId = this.filterService.group_id;
        if (!groupId) {
            this.mapTemplate = DEFAULT_MAP_PAGE_TEMPLATE;
            return;
        }
        this.groupService.getMapTemplate(groupId).subscribe({
            next: (reponse: { maptemplate: string | null }) => {
                this.mapTemplate = this.lireTemplate(reponse?.maptemplate);
                this.appliquerMapTemplate();
            },
            error: () => {
                this.mapTemplate = DEFAULT_MAP_PAGE_TEMPLATE;
                this.appliquerMapTemplate();
            }
        });
    }

    private lireTemplate(brut: string | null): MapPageTemplate {
        if (!brut) return DEFAULT_MAP_PAGE_TEMPLATE;
        try {
            const objet = typeof brut === 'string' ? JSON.parse(brut) : brut;
            // Un template sans bulle au clic ne passerait pas le gardien côté
            // serveur ; s'il arrive quand même, mieux vaut le défaut qu'une
            // bulle vide.
            return objet && objet.bulle_clic ? objet as MapPageTemplate : DEFAULT_MAP_PAGE_TEMPLATE;
        } catch {
            console.warn('Template de page carte illisible : le défaut est appliqué');
            return DEFAULT_MAP_PAGE_TEMPLATE;
        }
    }

    private appliquerMapTemplate(): void {
        // Le service LCZ est configuré ici et nulle part ailleurs : c'est le
        // template qui porte l'adresse, et changer de groupe change l'adresse.
        this.lczService.configurer(this.mapTemplate.lcz_cerema);
        // Les règles arrivent avec le template : ce sont les cartes de la liste.
        this.majCartes();
        // Le template porte aussi les données affichées : la liste se
        // reconstruit, et redessine les marqueurs (les bulles ont pu changer).
        if (this.nomsCharges) {
            this.updateParameterSelect();
        } else if (this.paramSelectElement?.value) {
            this.addBuildingMarkers();
        }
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

    ngOnDestroy(): void {
        this.clearAllMarkers();
        this.clearTerritoryLayer();
        this.releaseStagePin();
        this.mapResizeObserver?.disconnect();
        this.mapResizeObserver = null;
        this.map?.remove();
        this.map = null;
        this.backendRequestManager.clean();
        if (this.territorySearchTimeout) clearTimeout(this.territorySearchTimeout);
        if (this.minuteurWfs) clearTimeout(this.minuteurWfs);
    }

    private initializeMap(): void {
        this.map = L.map('map2d').setView([48.8566, 2.3522], 10);
        // Un fond WFS se lit fenêtre par fenêtre : il se relit quand on se déplace.
        this.map.on('moveend', () => this.surDeplacement());

        L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
            attribution: '© OpenStreetMap contributors'
        }).addTo(this.map);

        // #map2d est dimensionné par flexbox (flex: 1) : sa taille au moment de
        // ce ngAfterViewInit n'est pas forcément la taille finale calculée par le
        // navigateur (layout pas encore stabilisé, sidebar en cours d'animation,
        // etc.). Leaflet calcule sa grille de tuiles sur la taille du conteneur
        // mesurée à l'init : ResizeObserver notifie à chaque changement réel de
        // taille (y compris immédiatement à l'observation) et permet à Leaflet
        // de se recaler via invalidateSize(), sans deviner un délai arbitraire.
        const container = document.getElementById('map2d');
        if (container) {
            this.mapResizeObserver = new ResizeObserver(() => this.map?.invalidateSize());
            this.mapResizeObserver.observe(container);
        }
    }

    private async loadBuildings(): Promise<void> {
        this.buildings = [];
        this.initializeProgress();
        
        const progress = { value: 0, text: 'Chargement des bâtiments...' };
        try {
            await this.multiServiceManager.applyToAllValues(
                ['id'], // On récupère juste les IDs pour commencer
                (values: (string|number|null)[]) => {
                    const id = values[0];
                    if (id != null) {
                        this.buildings.push({ id: Number(id), datas: [] });
                    }
                    this.updateProgressFromMultiService(progress.text, progress.value)
                },
                progress,
                true  // prioritize_indicators
            );
            console.log(`${this.buildings.length} bâtiments chargés`);
            
        } catch (error) {
            console.error('Erreur lors du chargement des bâtiments:', error);
        } finally {
            this.finalizeProgress();
        }
    }

    private loadParameterNames(): void {
        this.batService.getValuesNames(this.filterService.kind_id, this.filterService.group_id).subscribe({
            next: (data: any) => {
                this.names = [];
                this.types = [];
                this.calculatedValuesMeta = data?.calculated_values || [];

                data?.inputs?.forEach((input: any) => {
                    this.names.push(input.name);
                    this.types.push(input.type);
                });
                this.donneesEntree = (data?.inputs ?? []).map((input: any) => ({
                    name: input.name, type: input.type,
                }));

                data?.calculated_values?.forEach((calc: any) => {
                    this.names.push(calc.name);
                    if ((calc.name.startsWith("CONSEIL")) || (calc.name.startsWith("Conseil")) || (calc.name.startsWith("conseil"))){
                        this.types.push('str');
                    } else {
                        this.types.push('float');
                    }
                });

                // Ce que la méthode du filtre porte : en vue toutes méthodes,
                // `calculated_values` ne rend que l'indicateur final de chacune.
                this.entreesDuKind = (data?.inputs ?? []).map((input: any) => input.name);
                this.indicateursDuKind = (data?.calculated_values ?? []).map((calc: any) => calc.name);
                this.nomsCharges = true;

                this.updateParameterSelect();
            },
            error: (error) => console.error('Erreur lors du chargement des paramètres:', error)
        });
    }

    /**
     * Les données affichées par défaut, communes à tous les groupes. Elles
     * arrivent indépendamment du template ; la liste se reconstruit à leur
     * arrivée, sans redessiner si elle n'a pas changé.
     */
    private loadDonneesAfficheesDefaut(): void {
        this.mapService.getDonneesDefaut().subscribe({
            next: (reponse) => {
                this.donneesAfficheesDefaut = (reponse?.donnees ?? [])
                    .map(brute => normaliserDonnee(brute))
                    .filter((d): d is DonneeAffichee => d !== null);
                if (this.nomsCharges) this.updateParameterSelect(true);
            },
            error: (erreur) => {
                console.warn('Données affichées par défaut illisibles :', erreur);
                this.donneesAfficheesDefaut = [];
            }
        });
    }

    /**
     * La liste « paramètre affiché ».
     *
     * Quand le groupe a réglé ses données affichées, ou qu'il y a des valeurs
     * par défaut : celles que la méthode du filtre porte, par catégorie. Sinon,
     * l'ancienne liste — les indicateurs « cotation », « note », « quote ».
     * Le paramètre choisi est gardé s'il est encore proposé.
     */
    private updateParameterSelect(seulementSiChange = false): void {
        if (!this.paramSelectElement) return;
        const precedent = this.paramSelectElement.value;
        const signaturePrecedente = JSON.stringify(this.parameters);

        const configurees = donneesEffectives(this.mapTemplate?.donnees_batiments, this.donneesAfficheesDefaut);
        const groupes = configurees.length ? this.parametresConfigures(configurees) : this.parametresHerites();

        this.paramSelectElement.innerHTML = '';
        this.parameters = [];
        for (const groupe of groupes) {
            let conteneur: HTMLElement = this.paramSelectElement;
            if (groupe.libelle) {
                const optgroup = document.createElement('optgroup');
                optgroup.label = groupe.libelle;
                this.paramSelectElement.appendChild(optgroup);
                conteneur = optgroup;
            }
            for (const parametre of groupe.parametres) {
                const option = document.createElement('option');
                option.value = parametre.value;
                option.text = parametre.label;
                conteneur.appendChild(option);
                this.parameters.push(parametre);
            }
        }

        if (!this.parameters.length) {
            if (configurees.length) {
                const option = document.createElement('option');
                option.value = '';
                option.text = 'Aucune donnée affichable pour cette méthode';
                option.disabled = true;
                this.paramSelectElement.appendChild(option);
            }
            this.selectedParameter = '';
            this.clearBuildingMarkers();
            this.updateLegend();
            return;
        }

        const garde = this.parameters.some(p => p.value === precedent) ? precedent : this.parameters[0].value;
        this.paramSelectElement.value = garde;
        this.selectedParameter = garde;
        if (seulementSiChange && garde === precedent && JSON.stringify(this.parameters) === signaturePrecedente) {
            return;
        }
        this.addBuildingMarkers();
    }

    /** Les données réglées que la méthode du filtre porte, rangées par catégorie. */
    private parametresConfigures(effectives: DonneeEffective[]): GroupeDeParametres[] {
        const kindId = Number(this.filterService.kind_id ?? -1);
        const disponibles = donneesDisponibles(effectives, kindId, this.entreesDuKind, this.indicateursDuKind);
        const groupes = categoriesEffectives(this.mapTemplate?.donnees_batiments, effectives)
            .map(categorie => ({
                libelle: categorie,
                parametres: disponibles
                    .filter(d => categorieDe(d) === categorie)
                    .map(d => this.parametreDe(d)),
            }))
            .filter(groupe => groupe.parametres.length);
        // Une seule catégorie, « Autres » : pas d'optgroup pour si peu.
        if (groupes.length === 1 && groupes[0].libelle === AUTRES) groupes[0].libelle = '';
        return groupes;
    }

    private parametreDe(donnee: DonneeEffective): ParametreAffiche {
        const meta = donnee.nature === 'indicateur'
            ? this.calculatedValuesMeta.find(m => m.name === donnee.nom) ?? null
            : null;
        return {
            value: donnee.nom,
            label: libelleDonnee(donnee),
            seuils: meta?.seuils ?? null,
            sens: meta?.sens ?? null,
            titres: meta?.titres ?? null,
            representation: representationEffective(donnee, meta),
        };
    }

    /** L'ancienne liste, pour un groupe qui n'a rien réglé. */
    private parametresHerites(): GroupeDeParametres[] {
        // Collecte des indicateurs valides avec leurs métadonnées
        const validParams: Array<{ name: string; meta: any }> = [];
        this.names.forEach((name, index) => {
            const isNoteType = /^(note|quote|cotation)/i.test(name);
            const isNumericType = index < this.types.length && ['float', 'int'].includes(this.types[index]);
            if (isNoteType && isNumericType) {
                const meta = this.calculatedValuesMeta.find(m => m.name === name) || null;
                validParams.push({ name, meta });
            }
        });

        // Tri par hiérarchie de titres puis par nom
        validParams.sort((a, b) => {
            const ta: string[] = a.meta?.titres || [];
            const tb: string[] = b.meta?.titres || [];
            for (let i = 0; i < Math.max(ta.length, tb.length); i++) {
                const va = ta[i] || '';
                const vb = tb[i] || '';
                if (va !== vb) return va.localeCompare(vb);
            }
            return a.name.localeCompare(b.name);
        });

        // Groupement par premier titre (optgroup), indicateurs sans titre en dernier
        const groups = new Map<string, Array<{ name: string; meta: any }>>();
        validParams.forEach(p => {
            const key = p.meta?.titres?.[0] || '';
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key)!.push(p);
        });

        // Rendre les groupes avec titre en premier, le groupe vide en dernier
        const sortedKeys = [...groups.keys()].sort((a, b) =>
            a === '' ? 1 : b === '' ? -1 : a.localeCompare(b)
        );

        return sortedKeys.map(groupKey => ({
            libelle: groupKey,
            parametres: groups.get(groupKey)!.map(p => {
                const subtitles: string[] = p.meta?.titres?.slice(1) || [];
                return {
                    value: p.name,
                    label: subtitles.length > 0 ? `${subtitles.join(' › ')} — ${p.name}` : p.name,
                    seuils: p.meta?.seuils ?? null,
                    sens: p.meta?.sens ?? null,
                    titres: p.meta?.titres ?? null,
                };
            }),
        }));
    }

    private async addBuildingMarkers(): Promise<void> {
        if (!this.paramSelectElement?.value || !this.map) return;
        // Assumes caller already cleaned pending requests when appropriate
        this.clearBuildingMarkers();
        this.initializeProgress();
        const selectedParam = this.paramSelectElement.value;
        this.selectedParameter = selectedParam; // Stocker le paramètre sélectionné
        this.progress.value = 0;
        this.progress.text = 'Chargement des marqueurs...';
        this.progress.header = 'Chargement des marqueurs';
        let markerCount = 0;

        // Les colonnes demandées sont celles que les DEUX bulles consomment,
        // plus la position et le paramètre affiché. Avant, la liste était
        // écrite en dur ici : un template qui nomme une autre colonne n'aurait
        // rien eu à afficher.
        const colonnes = this.colonnesDemandees(selectedParam);
        const demandes = ['latitude', 'longitude', selectedParam, ...colonnes];

        try {
            await this.multiServiceManager.applyToValues(
                demandes,
                (values: (string|number|null)[], batId?: number) => {
                    const [latitude, longitude, value] = values;
                    if (latitude != null && longitude != null && !isNaN(Number(latitude)) && !isNaN(Number(longitude))) {
                        const contexte = this.contexteDeBulle(
                            colonnes, values.slice(3), selectedParam, value
                        );
                        const marker = this.createBuildingMarker(
                            Number(latitude), Number(longitude), value, contexte, batId
                        );
                        marker.addTo(this.map!);
                        this.buildingMarkers.push(marker);
                        markerCount++;
                    }
                    // Mise à jour manuelle de la progression
                    this.updateProgressFromMultiService(this.progress.text, this.progress.value, this.progress.header);
                },
                this.progress,
                undefined,  // errors
                false,      // waitforcurrentsrequestsbeforefetchnext
                false,      // waitforendofallrequests
                true        // prioritize_indicators
            );
            console.log(`${markerCount} marqueurs ajoutés`);
            // Mettre à jour la légende après l'ajout des marqueurs
            this.updateLegend();
        } catch (error) {
            console.error('Erreur lors du chargement des marqueurs:', error);
        } finally {
            this.finalizeProgress();
        }
    }

    /** Colonnes à demander pour ce tracé : celles des bulles, sans doublon. */
    private colonnesDemandees(selectedParam: string): string[] {
        const voulues = colonnesDesBulles(
            this.mapTemplate.bulle_clic, this.mapTemplate.bulle_survol
        );
        for (const special of this.tripletUtilise()) {
            voulues.push(COLONNES_TRIPLET[special]);
        }
        const exclues = new Set(['latitude', 'longitude', selectedParam]);
        return Array.from(new Set(voulues)).filter(nom => !exclues.has(nom));
    }

    /** Champs `$id_*` réellement employés par l'une des deux bulles. */
    private tripletUtilise(): string[] {
        const refs = [
            ...(this.mapTemplate.bulle_clic?.fields ?? []),
            ...(this.mapTemplate.bulle_survol?.fields ?? []),
        ];
        return Object.keys(COLONNES_TRIPLET).filter(
            special => refs.some(ref => ref.field === special)
        );
    }

    private contexteDeBulle(
        colonnes: string[],
        valeurs: (string|number|null)[],
        selectedParam: string,
        value: any
    ): BulleContext {
        const parColonne: Record<string, string | number | null> = {};
        colonnes.forEach((nom, index) => { parColonne[nom] = valeurs[index] ?? null; });
        // Le paramètre affiché est aussi lisible sous son nom de colonne : un
        // template peut le nommer explicitement plutôt que par $valeur.
        parColonne[selectedParam] = value ?? null;

        return {
            valeurs: parColonne,
            parametre: selectedParam,
            valeur: value,
            idSite: parColonne[COLONNES_TRIPLET['$id_site']] as string | null,
            idBatiment: parColonne[COLONNES_TRIPLET['$id_batiment']] as string | null,
            idSection: parColonne[COLONNES_TRIPLET['$id_section']] as string | null,
        };
    }

    /**
     * Un marqueur de bâtiment, avec ses deux bulles.
     *
     * **Deux types de marqueur, et c'est le cœur du coût technique.** Un
     * `L.CircleMarker` n'est pas déplaçable dans Leaflet : seul `L.Marker`
     * accepte `draggable: true`. Quand le groupe autorise le déplacement, on
     * emploie donc un `L.Marker` portant un `divIcon` — un disque de même
     * couleur et de même taille — pour que la carte garde son codage par
     * valeur. Sinon on garde le `CircleMarker`, plus léger à dessiner sur un
     * parc de plusieurs centaines de points.
     */
    private createBuildingMarker(
        lat: number,
        lng: number,
        value: any,
        contexte: BulleContext,
        batId?: number
    ): L.Layer {
        const color = this.getColorForValue(value);
        const deplacable = this.deplacementAutorise() && batId != null;

        const marker: L.Layer = deplacable
            ? L.marker([lat, lng], { draggable: true, icon: this.iconeDePoint(color) })
            : L.circleMarker([lat, lng], {
                radius: 8,
                fillColor: color,
                color: '#000',
                weight: 1,
                opacity: 1,
                fillOpacity: 0.8
            });

        marker.bindPopup(resolveBulle(this.mapTemplate.bulle_clic, contexte));

        // Le survol porte un AUTRE contenu que le clic : un résumé court qui
        // suit la souris, là où la bulle au clic reste à l'écran. `sticky`
        // fait suivre le pointeur ; sans lui l'infobulle se fige au centre du
        // marqueur et masque ses voisins.
        if (this.mapTemplate.bulle_survol) {
            marker.bindTooltip(
                resolveBulle(this.mapTemplate.bulle_survol, contexte),
                { direction: 'top', sticky: true, opacity: 0.95 }
            );
        }

        if (deplacable) {
            this.rendreDeplacable(marker as L.Marker, batId!, L.latLng(lat, lng));
        }
        return marker;
    }

    /** Le groupe l'autorise-t-il, et l'utilisateur peut-il saisir une valeur ? */
    private deplacementAutorise(): boolean {
        return !!this.mapTemplate.deplacement?.actif
            && this.rolesService.hasAnyRole(...ROLES_SAISIE);
    }

    /** Disque coloré pour un L.Marker, à l'image du CircleMarker qu'il remplace. */
    private iconeDePoint(color: string): L.DivIcon {
        return L.divIcon({
            className: 'batiment-point-deplacable',
            html: `<div style="width:16px;height:16px;border-radius:50%;`
                + `background:${color};border:1px solid #000;opacity:0.9;`
                + `box-shadow:0 0 0 2px rgba(255,255,255,0.6);cursor:move;"></div>`,
            iconSize: [16, 16],
            iconAnchor: [8, 8],
        });
    }

    /**
     * Écriture de la nouvelle position, et retour en arrière si elle échoue.
     *
     * `derniere` est la seule position dont on sait qu'elle est en base : un
     * marqueur laissé à l'endroit où l'utilisateur l'a lâché alors que
     * l'écriture a échoué ferait croire que le déplacement est enregistré. Le
     * backend écrit le bâtiment ET son potentiel dans une seule transaction —
     * c'est pourquoi un seul appel suffit ici.
     */
    private rendreDeplacable(marker: L.Marker, batId: number, depart: L.LatLng): void {
        let derniere = depart;

        marker.on('dragend', () => {
            const cible = marker.getLatLng();

            if (this.mapTemplate.deplacement?.confirmer) {
                const accepte = confirm(
                    `Déplacer ce bâtiment vers ${cible.lat.toFixed(6)}, `
                    + `${cible.lng.toFixed(6)} ?\n\n`
                    + `La position sera enregistrée comme une saisie manuelle : `
                    + `l'enrichissement automatique ne l'écrasera plus.`
                );
                if (!accepte) {
                    marker.setLatLng(derniere);
                    return;
                }
            }

            this.batService.setBuildingPosition(
                this.filterService.group_id, batId, cible.lat, cible.lng
            ).subscribe({
                next: (reponse) => {
                    derniere = cible;
                    const potentiel = reponse?.potentiel_deplace
                        ? ' (bâtiment potentiel déplacé avec lui)' : '';
                    console.log(`Position enregistrée pour le bâtiment ${batId}${potentiel}`);
                },
                error: (erreur) => {
                    marker.setLatLng(derniere);
                    const detail = erreur?.error?.message || erreur?.error?.error || '';
                    alert(`La position n'a pas pu être enregistrée : le point revient `
                        + `où il était.\n\n${detail}`);
                }
            });
        });
    }

    private getColorForValue(value: any): string {
        const meta = this.parameters.find(p => p.value === this.selectedParameter);
        // Une donnée réglée au paramétrage se colore par sa représentation —
        // y compris une liste de possibilités, qui n'est pas un nombre.
        if (meta?.representation) return couleurDonnee(meta.representation, value);

        if (value == null || value === '' || Number(value) === -1 || isNaN(Number(value))) {
            return '#808080';
        }

        const numValue = Number(value);
        const seuils = meta?.seuils;
        const indirect = meta?.sens === 'indirect';

        const colors = indirect ? COLORS_INDIRECT : COLORS_DIRECT;

        if (seuils && seuils.length === 3) {
            const cat = numValue < seuils[0] ? 0
                      : numValue < seuils[1] ? 1
                      : numValue < seuils[2] ? 2
                      : 3;
            return colors[cat];
        }

        // Fallback : échelle linéaire 1–4
        const min = 1, max = 4;
        const ratio = indirect
            ? 1 - (Math.min(Math.max(numValue, min), max) - min) / (max - min)
            : (Math.min(Math.max(numValue, min), max) - min) / (max - min);
        return `rgb(${Math.round(255 * ratio)},${Math.round(255 * (1 - ratio))},0)`;
    }

    private async getBuildingData(buildingId: number, params: string[]): Promise<any[]> {
        try {
            const response = await this.batService.getBatValues(
                this.filterService.group_id, 
                buildingId, 
                params,
                true  // Prioriser les indicators
            ).toPromise();
            return response?.values || [];
        } catch (error) {
            console.error('Erreur getBuildingData:', error);
            return [];
        }
    }

    private addGeoJsonControl(): void {
        if (!this.map) return;

        const controlDiv = this.createControlDiv();

        // La liste des cartes : une par règle du groupe, sous son nom. Importer
        // un fichier, supprimer une source : c'est le paramétrage qui le fait —
        // une source n'est pas une carte, elle n'en devient une que par ses règles.
        const geoSelect = this.createGeoJsonSelect();
        controlDiv.appendChild(geoSelect);
        this.geoJsonSelectElement = geoSelect;

        // Select paramètres
        const paramSelect = this.createParameterSelect();
        controlDiv.appendChild(paramSelect);
        this.paramSelectElement = paramSelect;

        // Bouton appliquer GeoJSON — réservé au rôle GESTIONNAIRE
        const applyBtn = this.createApplyButton();
        controlDiv.appendChild(applyBtn);
        this.applyBtnElement = applyBtn;

        // Bouton appliquer toutes les cartes, une par une — même rôle
        const applyAllBtn = this.createApplyAllButton();
        controlDiv.appendChild(applyAllBtn);
        this.applyAllBtnElement = applyAllBtn;

        // Les rôles sont peut-être déjà connus : on applique tout de suite, et
        // l'effect du constructeur reprendra la main quand ils changeront.
        this.appliquerRolesAuxControles();

        // Bouton export
        const exportBtn = this.createExportButton();
        controlDiv.appendChild(exportBtn);
        
        // Barre de progression
        const progressContainer = this.createProgressBar();
        controlDiv.appendChild(progressContainer);
        
        // Ajouter le contrôle à la carte
        const GeoJsonControl = L.Control.extend({
            onAdd: () => controlDiv,
            onRemove: () => {}
        });
        
        new GeoJsonControl({ position: 'topright' }).addTo(this.map);
    }

    /**
     * Masque les contrôles d'écriture selon les rôles de l'utilisateur.
     *
     * Ce masquage ne protège rien : il évite d'offrir une action qui sera
     * refusée. L'endpoint correspondant tranche seul — `mapgetvalue` exige
     * GESTIONNAIRE.
     *
     * On masque au lieu de ne pas créer : Leaflet construit ce contrôle une
     * seule fois, alors que les rôles arrivent après, et un bouton jamais créé
     * ne réapparaîtrait pas une fois le profil chargé.
     */
    private appliquerRolesAuxControles(): void {
        const gestionnaire = this.rolesService.hasAnyRole(ROLE.GESTIONNAIRE, ROLE.ADMIN);

        if (this.applyBtnElement) {
            this.applyBtnElement.style.display = gestionnaire ? '' : 'none';
        }
        if (this.applyAllBtnElement) {
            this.applyAllBtnElement.style.display = gestionnaire ? '' : 'none';
        }
    }

    private createControlDiv(): HTMLDivElement {
        const div = document.createElement('div');
        div.className = 'leaflet-bar leaflet-control leaflet-control-custom';
        div.style.cssText = `
            background: white;
            padding: 8px;
            border-radius: 6px;
            box-shadow: 0 2px 6px rgba(0,0,0,0.2);
            margin: 10px;
            z-index: 1000;
        `;
        return div;
    }

    private createGeoJsonSelect(): HTMLSelectElement {
        const select = document.createElement('select');
        select.style.marginLeft = '5px';
        select.title = 'Les cartes de ce groupe : chacune est une règle du paramétrage de la page carte';
        select.onchange = () => this.handleGeoJsonSelectChanged(select.value);
        return select;
    }

    // ─── Règles des fonds ─────────────────────────────────────────────────────

    /**
     * Les règles qui valent pour ce groupe : celles de son template, puis les
     * règles par défaut qu'il n'a ni redéfinies (même fond, même donnée) ni
     * retirées.
     */
    private reglesDuGroupe(): RegleCarto[] {
        return reglesEffectives(
            this.mapTemplate.regles, this.reglesDefaut, this.mapTemplate.regles_defaut_retirees
        ).map(effective => effective.regle);
    }

    /**
     * Les règles par défaut, communes à tous les groupes. Elles arrivent
     * indépendamment du template ; le fond affiché prend les siennes à leur
     * arrivée. Un échec de lecture n'empêche rien : le groupe garde ses règles.
     */
    private loadReglesDefaut(): void {
        this.mapService.getDefaultRules().subscribe({
            next: (reponse) => {
                this.reglesDefaut = (reponse?.regles ?? [])
                    .map(brute => normaliserRegle(brute))
                    .filter((regle): regle is RegleCarto => regle !== null);
                this.majCartes();
            },
            error: (erreur) => {
                console.warn('Règles cartographiques par défaut illisibles :', erreur);
                this.reglesDefaut = [];
                this.majCartes();
            }
        });
    }

    /** Le nom d'une règle dans la liste des cartes. */
    private nomDeCarte(regle: RegleCarto): string {
        return this.entrees.find(e => e.regle === regle)?.nom ?? (regle.nom?.trim() || regle.source);
    }

    /** Une carte, dite pour un bilan : son nom, et ce que sa règle lit et écrit. */
    private libelleRegle(regle: RegleCarto): string {
        return `${this.nomDeCarte(regle)} (${regle.source} › ${regle.attribut || '?'}`
            + ` → ${regle.cible || 'aucune donnée'})`;
    }

    /**
     * Les cartes de la liste, recalculées quand les règles du groupe ou les
     * règles par défaut arrivent. La carte affichée garde sa place si elle
     * existe encore — sous le même nom — et se recolore selon sa règle, qui a pu
     * changer ; sinon elle est retirée de l'écran plutôt que montrée selon une
     * règle qui n'est plus.
     */
    private majCartes(): void {
        this.entrees = entreesDeLaListe(reglesEffectives(
            this.mapTemplate.regles, this.reglesDefaut, this.mapTemplate.regles_defaut_retirees
        ));
        this.updateGeoJsonSelect();
        if (!this.carteAffichee || this.lczAffichees) return;

        const entree = this.entrees.find(e => e.nom === this.carteAffichee);
        if (!entree) {
            this.carteAffichee = '';
            this.selectedGeoJson = '';
            this.regleAffichee = null;
            this.clearGeoJsonLayer();
            this.updateLegend();
            return;
        }
        if (entree.regle.source !== this.selectedGeoJson) {
            this.handleGeoJsonSelectChanged(entree.nom);
            return;
        }
        this.regleAffichee = entree.regle;
        this.restylerFond();
    }

    /** Recolore le fond affiché et refait ses bulles, sans le recharger. */
    private restylerFond(): void {
        if (this.geoJsonLayer) {
            this.geoJsonLayer.setStyle((feature) => this.getFeatureStyle(feature));
            this.geoJsonLayer.eachLayer((layer: any) => {
                if (layer.feature) {
                    layer.unbindPopup();
                    this.bindFeaturePopup(layer.feature, layer);
                }
            });
        }
        this.updateLegend();
    }

    private createParameterSelect(): HTMLSelectElement {
        const select = document.createElement('select');
        select.style.marginLeft = '5px';
        select.onchange = () => this.onParameterChanged();
        return select;
    }

    private onParameterChanged(): void {
        // When user changes the selected parameter, cancel pending requests
        // and clear existing markers before reloading.
        this.backendRequestManager.clean();
        this.clearBuildingMarkers();
        this.addBuildingMarkers();
    }

    private createApplyButton(): HTMLButtonElement {
        // Action principale de ce panneau de contrôle : une seule l'est.
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'ui-btn ui-btn--primary ui-btn--sm';
        button.innerText = '🎯 Appliquer';
        button.title = 'Applique les valeurs GeoJSON aux bâtiments';
        button.onclick = () => this.applyGeoJsonToBuildings();
        return button;
    }

    private createApplyAllButton(): HTMLButtonElement {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'ui-btn ui-btn--secondary ui-btn--sm';
        button.innerText = '🎯 Appliquer toutes les cartes';
        button.title = 'Applique, une par une, toutes les règles des fonds de ce groupe';
        button.onclick = () => this.applyAllGeoJsonToBuildings();
        return button;
    }

    private createExportButton(): HTMLButtonElement {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'ui-btn ui-btn--secondary ui-btn--sm';
        button.innerText = '📸 Exporter';
        button.title = 'Exporter la carte avec légende';
        button.onclick = () => this.exportMapWithLegend();
        return button;
    }

    private createProgressBar(): HTMLDivElement {
        const container = document.createElement('div');
        container.style.cssText = `
            margin-top: 10px;
            width: 100%;
            display: none;
        `;
        container.id = 'progress-container';
        
        const label = document.createElement('div');
        label.style.cssText = 'font-size: 12px; margin-bottom: 5px;';
        label.id = 'progress-label';
        container.appendChild(label);
        
        const barContainer = document.createElement('div');
        barContainer.style.cssText = `
            width: 100%;
            height: 20px;
            background-color: #e9ecef;
            border-radius: 10px;
            overflow: hidden;
        `;
        
        const bar = document.createElement('div');
        bar.style.cssText = `
            height: 100%;
            background-color: #007cba;
            width: 0%;
            transition: width 0.3s ease;
            border-radius: 10px;
        `;
        bar.id = 'progress-bar';
        this.progressBarElement = bar;
        
        barContainer.appendChild(bar);
        container.appendChild(barContainer);
        
        return container;
    }

    private loadGeoJsonList(): void {
        // Plus de liste de repli « paris.geojson, lyon.geojson » : c'étaient
        // deux cartes qui n'existaient pas, offertes quand il n'y en avait
        // aucune ou que la liste n'avait pas pu être lue. Une liste vide dit
        // la vérité ; une erreur de lecture se voit dans la console.
        // Les sources, et non les cartes : il faut savoir lesquelles sont WFS
        // (lues fenêtre par fenêtre) et lesquelles existent encore.
        this.mapService.getMapsList().subscribe({
            next: (response: any) => {
                const cartes: any[] = response?.maps ?? [];
                this.geoJsonList = cartes.map((map: any) => map.map_name || map.name).filter((nom: string) => !!nom);
                this.typesParCarte = {};
                for (const carte of cartes) {
                    const nom = carte.map_name || carte.name;
                    if (nom) this.typesParCarte[nom] = carte.type || 'geojson';
                }
            },
            error: (erreur) => {
                console.error('Liste des sources illisible :', erreur);
                this.geoJsonList = [];
            }
        });
    }

    /**
     * Les cartes offertes dans la liste : une par règle du groupe — les siennes
     * et les règles par défaut qu'il garde —, sous son nom, plus l'entrée LCZ
     * quand le template l'active et lui donne une adresse. Une source sans
     * règle n'y est pas : elle n'est pas une carte.
     *
     * L'entrée LCZ se range comme les autres — une catégorie peut la citer, et
     * sinon elle va dans le groupe de repli. Rien ne la distingue dans la
     * liste, et c'est voulu : pour l'utilisateur, c'est une carte de plus.
     */
    private fondsOfferts(): string[] {
        const fonds = this.entrees.map(entree => entree.nom);
        if (lczAffichable(this.mapTemplate.lcz_cerema)) {
            const libelle = this.libelleLczCerema();
            if (!fonds.includes(libelle)) fonds.push(libelle);
        }
        return fonds;
    }

    private libelleLczCerema(): string {
        return libelleDuFondLcz(this.mapTemplate.lcz_cerema);
    }

    /** Ce nom désigne-t-il l'entrée LCZ du Cerema ? */
    private estLczCerema(nom: string): boolean {
        return lczAffichable(this.mapTemplate.lcz_cerema) && nom === this.libelleLczCerema();
    }

    /**
     * La liste des fonds, rangée par le sommaire du template.
     *
     * **Aucune carte ne peut disparaître** : celles qu'aucune catégorie ne cite
     * vont dans un groupe de repli dont le template ne fixe que le libellé —
     * il n'y a pas de drapeau pour les masquer, parce qu'offrir cette option
     * serait offrir de les perdre. Et une catégorie qui ne range que des fonds
     * supprimés n'apparaît pas, plutôt que d'apparaître vide.
     *
     * Sans catégorie, la liste reste plate : c'est l'affichage d'avant.
     */
    private updateGeoJsonSelect(): void {
        if (!this.geoJsonSelectElement) return;

        const select = this.geoJsonSelectElement;
        select.innerHTML = '';
        const fonds = this.fondsOfferts();

        const emptyOption = document.createElement('option');
        emptyOption.value = '';
        // Sans règle, pas de carte : le dire, plutôt qu'une liste vide muette.
        emptyOption.text = fonds.length
            ? '-- Sélectionner une carte --'
            : '-- Aucune carte : à définir dans le paramétrage --';
        select.appendChild(emptyOption);
        // La carte affichée reste sélectionnée quand la liste se reconstruit.
        const garder = () => {
            if (this.carteAffichee && fonds.includes(this.carteAffichee)) select.value = this.carteAffichee;
        };

        const option = (name: string): HTMLOptionElement => {
            const element = document.createElement('option');
            element.value = name;
            element.text = name;
            return element;
        };

        const categories = (this.mapTemplate.categories ?? [])
            .slice()
            .sort((a, b) => (a.ordre ?? Number.MAX_SAFE_INTEGER) - (b.ordre ?? Number.MAX_SAFE_INTEGER));

        const rangees = new Set<string>();
        for (const categorie of categories) {
            const presentes = (categorie.cartes ?? []).filter(nom => fonds.includes(nom));
            if (!presentes.length) continue;
            const groupe = document.createElement('optgroup');
            groupe.label = categorie.nom;
            presentes.forEach(nom => {
                rangees.add(nom);
                groupe.appendChild(option(nom));
            });
            select.appendChild(groupe);
        }

        const restantes = fonds.filter(nom => !rangees.has(nom));
        if (!rangees.size) {
            restantes.forEach(nom => select.appendChild(option(nom)));
            garder();
            return;
        }
        if (restantes.length) {
            const groupe = document.createElement('optgroup');
            groupe.label = this.mapTemplate.sans_categorie?.libelle ?? 'Autres';
            restantes.forEach(nom => groupe.appendChild(option(nom)));
            select.appendChild(groupe);
        }
        garder();
    }

    /**
     * Affiche une carte de la liste : une règle — son fond, coloré par elle —,
     * ou les LCZ. `selected` est le NOM de la carte ; le fond lu est celui de sa
     * règle, et un même fond peut se montrer sous plusieurs cartes.
     */
    private async handleGeoJsonSelectChanged(selected: string): Promise<void> {
        if (!selected || !this.map) return;

        this.carteAffichee = selected;
        this.lczAffichees = false;
        this.diagnosticWfs = '';
        // Une lecture WFS encore en vol décrit l'ancien fond : sa réponse sera jetée.
        this.demandeWfs++;
        this.clearLczTuiles();
        this.clearGeoJsonLayer();

        if (this.estLczCerema(selected)) {
            this.selectedGeoJson = selected;
            this.regleAffichee = null;
            this.lczAffichees = true;
            // Choisir l'entrée est le geste « réessayer » : les tuiles dont la
            // lecture avait échoué sont redemandées.
            this.lczService.oublierLesEchecs();
            this.afficherLcz();
            return;
        }
        const entree = this.entrees.find(e => e.nom === selected);
        if (!entree) return;
        this.regleAffichee = entree.regle;
        this.selectedGeoJson = entree.regle.source;
        const source = this.selectedGeoJson;

        if (this.estWfs(source)) {
            await this.chargerFondWfs();
            return;
        }

        try {
            const bounds = this.map.getBounds();
            const response = await this.mapService.getMapFeaturesInArea(
                source,
                bounds.getSouth(),
                bounds.getNorth(),
                bounds.getWest(),
                bounds.getEast()
            ).toPromise();

            if (response?.features) {
                const geoJsonData = {
                    type: 'FeatureCollection',
                    features: response.features
                };

                this.displayGeoJson(geoJsonData);
                this.updateLegend();
            }
        } catch (error) {
            console.error('Erreur chargement GeoJSON:', error);
            alert('❌ Impossible de charger la carte');
        }
    }

    // ─── Les fonds WFS ────────────────────────────────────────────────────────

    /** Ce fond est-il une couche WFS (lue chez le service, pas importée) ? */
    private estWfs(nom: string): boolean {
        return this.typesParCarte[nom] === 'wfs';
    }

    /**
     * Les objets WFS de la fenêtre, relus à chaque déplacement.
     *
     * Une couche WFS est nationale : la charger entière n'a pas de sens, et
     * recadrer la carte sur ses objets la ferait dézoomer sur la France. On lit
     * donc la fenêtre, sans recadrer, et seulement au-delà d'un zoom minimal —
     * en deçà, les géométries départementales que publie Géorisques pèsent
     * plusieurs dizaines de mégaoctets. Une réponse arrivée après un autre
     * déplacement est jetée : elle ne décrit plus la fenêtre.
     */
    private async chargerFondWfs(): Promise<void> {
        if (!this.map || !this.estWfs(this.selectedGeoJson)) return;
        const demande = ++this.demandeWfs;
        if (this.map.getZoom() < ZOOM_MIN_WFS) {
            this.clearGeoJsonLayer();
            this.diagnosticWfs = `Zoomez davantage pour afficher ce fond (niveau ${ZOOM_MIN_WFS} au moins) : `
                + 'il est lu chez le service, fenêtre par fenêtre.';
            this.updateLegend();
            return;
        }
        const bounds = this.map.getBounds();
        try {
            const reponse: any = await firstValueFrom(this.mapService.getMapFeaturesInArea(
                this.selectedGeoJson, bounds.getSouth(), bounds.getNorth(), bounds.getWest(), bounds.getEast()
            ));
            if (demande !== this.demandeWfs) return;
            this.clearGeoJsonLayer();
            this.displayGeoJson({ type: 'FeatureCollection', features: reponse?.features ?? [] }, false);
            this.diagnosticWfs = reponse?.metadata?.tronque
                ? 'Le service a rendu le maximum d\'objets demandé : zoomez pour les voir tous.'
                : '';
        } catch (erreur: any) {
            if (demande !== this.demandeWfs) return;
            this.clearGeoJsonLayer();
            this.diagnosticWfs = 'Le service WFS n\'a pas pu être lu : '
                + (erreur?.error?.error ?? 'erreur inconnue') + '.';
        }
        this.updateLegend();
    }

    /** Relecture d'un fond WFS après un déplacement, une fois la carte immobile. */
    private surDeplacement(): void {
        if (!this.estWfs(this.selectedGeoJson)) return;
        if (this.minuteurWfs) clearTimeout(this.minuteurWfs);
        this.minuteurWfs = setTimeout(() => this.chargerFondWfs(), 400);
    }

    // ─── Les LCZ du Cerema ────────────────────────────────────────────────────

    /**
     * Affiche les LCZ : une couche de tuiles, et rien de plus.
     *
     * C'est Leaflet qui demande les images au fur et à mesure des
     * déplacements — donc pas de rechargement à écrire, pas de fenêtre à
     * surveiller, pas de panoramique qui vide la carte. Les niveaux sont bornés
     * à ceux que le service possède (1 à 14) : au-delà, Leaflet agrandit la
     * dernière tuile plutôt que d'en demander une qui n'existe pas.
     *
     * L'opacité laisse voir le fond : une carte de LCZ opaque cacherait les
     * bâtiments qu'on vient y regarder.
     *
     * **Chaque sortie de cette fonction parle.** Une adresse vide, un service
     * qui refuse ses tuiles : dans les deux cas l'écran montrait une carte
     * vide, sans un mot, et il n'y avait aucun moyen de distinguer « pas de
     * LCZ ici » de « mauvaise adresse ». C'est le défaut qui a coûté le plus
     * cher sur cet écran, et il ne venait pas du calcul mais du silence.
     */
    private afficherLcz(): void {
        const config = this.mapTemplate.lcz_cerema;
        if (!this.map || !lczAffichable(config)) return;

        const gabarit = this.lczService.gabaritLeaflet;
        if (!gabarit) {
            this.lczDiagnostic = 'Aucune adresse de service de tuiles n\'est réglée '
                + 'pour les LCZ (paramétrage de la page carte).';
            this.updateLegend();
            return;
        }

        this.clearGeoJsonLayer();
        this.lczDiagnostic = '';
        this.lczTuilesEnErreur = 0;
        const couche = L.tileLayer(gabarit, {
            minNativeZoom: NIVEAU_TUILES_MIN,
            maxNativeZoom: this.lczService.niveauMaximal,
            opacity: 0.6,
            attribution: '© Cerema — LCZ',
        });
        // Une tuile qui échoue laisse un trou, et Leaflet n'en dit rien. Au
        // premier échec on nomme la cause la plus fréquente — une adresse qui
        // désigne un service SANS cache de tuiles, auquel cas *toutes* les
        // tuiles échouent et la carte reste entièrement vide.
        //
        // **Le message DIT l'adresse essayée**, et ce n'est pas un détail : sans
        // elle, on cherche la faute dans le code alors qu'elle est dans le
        // template enregistré. Changer la valeur livrée par défaut ne corrige
        // pas un réglage déjà écrit en base, et rien à l'écran ne le disait.
        couche.on('tileerror', (evenement: any) => {
            this.lczTuilesEnErreur++;
            if (this.lczTuilesEnErreur > 1) return;
            const essayee = evenement?.tile?.src || gabarit;
            this.lczDiagnostic = 'Le service réglé ne rend pas ses tuiles. La cause la '
                + 'plus fréquente est une adresse qui désigne une couche dynamique '
                + '(« Map Image Layer ») au lieu d\'un service de tuiles (« Tile '
                + 'Layer »). Adresse essayée : ' + essayee
                + ' — elle se corrige dans le paramétrage de la page carte.';
            this.updateLegend();
        });
        this.lczTuiles = couche.addTo(this.map);
        this.updateLegend();
    }

    private clearLczTuiles(): void {
        if (this.lczTuiles && this.map) {
            this.map.removeLayer(this.lczTuiles);
        }
        this.lczTuiles = null;
        this.lczDiagnostic = '';
        this.lczTuilesEnErreur = 0;
    }

    private displayGeoJson(geoJsonData: any, recadrer = true): void {
        if (!this.map) return;

        this.geoJsonLayer = L.geoJSON(geoJsonData, {
            style: (feature) => this.getFeatureStyle(feature),
            onEachFeature: (feature, layer) => this.bindFeaturePopup(feature, layer)
        }).addTo(this.map);

        if (recadrer && this.geoJsonLayer.getBounds().isValid()) {
            this.map.fitBounds(this.geoJsonLayer.getBounds());
        }
    }

    /**
     * La couleur d'une feature : celle que la règle du fond donne à la valeur
     * de son attribut (colorvalue 0 à 4, gris pour -1 ou une valeur ignorée).
     *
     * Avant les règles, la couleur venait d'une propriété `colorvalue` que le
     * fichier devait porter, étalée entre le min et le max des seules features
     * visibles — si bien qu'un même fond changeait de couleurs en se déplaçant.
     * Les bornes d'une règle sont celles de toute la carte.
     */
    private getFeatureStyle(feature: any): any {
        const regle = this.regleAffichee;
        const fillColor = regle
            ? appliquerRegle(regle, feature?.properties?.[regle.attribut]).couleur
            : COULEUR_SANS_REGLE;

        return {
            fillColor,
            weight: 1,
            opacity: 0.15,    // plus bas que fillOpacity pour compenser l'effet visuel plus dense d'un trait fin
            color: fillColor,
            dashArray: '',
            fillOpacity: 0.35,
            smoothFactor: 0   // défaut Leaflet — le contour fin compense les interstices de reprojection
        };
    }

    /**
     * La bulle d'une feature : avec une règle, la valeur lue et ce qu'elle
     * écrit ; sans règle, les premières propriétés du fichier. Tout ce qui
     * vient du fichier est échappé.
     */
    private bindFeaturePopup(feature: any, layer: any): void {
        const props = feature?.properties || {};
        const regle = this.regleAffichee;
        let popup = '<div><h4>Informations</h4>';

        if (regle) {
            const brut = props[regle.attribut];
            const resultat = appliquerRegle(regle, brut);
            if (regle.cible) {
                popup += `<p><strong>${echapper(regle.attribut)} :</strong> ${echapper(cleDeValeur(brut) ?? '—')}</p>`;
                popup += 'valeur' in resultat
                    ? `<p><strong>${echapper(regle.cible)} :</strong> <span style="color: ${resultat.couleur}; `
                      + `font-weight: bold;">${echapper(resultat.valeur)}</span></p>`
                    : `<p><em>${echapper(resultat.ignore)}</em></p>`;
            } else {
                // Une carte qui n'écrit rien : la valeur lue, de sa couleur.
                popup += `<p><strong>${echapper(regle.attribut)} :</strong> <span style="color: `
                    + `${resultat.couleur}; font-weight: bold;">${echapper(cleDeValeur(brut) ?? '—')}</span></p>`;
                if ('ignore' in resultat) popup += `<p><em>${echapper(resultat.ignore)}</em></p>`;
            }
        } else {
            const entrees = Object.entries(props).slice(0, 8);
            for (const [nom, valeur] of entrees) {
                popup += `<p><strong>${echapper(nom)} :</strong> ${echapper(cleDeValeur(valeur) ?? '—')}</p>`;
            }
            if (!entrees.length) popup += '<p><em>Aucune propriété</em></p>';
        }
        if (feature?.lot) {
            popup += `<p class="popup-lot">Lot : ${echapper(feature.lot)}</p>`;
        }

        popup += '</div>';
        layer.bindPopup(popup);
    }

    /**
     * La légende du fond affiché, selon sa règle : en liste, une pastille par
     * valeur de l'échelle, dans son ordre ; en nombre, le dégradé du min au max
     * de la règle. Le gris dit « hors échelle, ignorée, ou sans valeur ».
     */
    private legendeDuFond(regle: RegleCarto | null): string {
        if (!regle) {
            return '<div class="legend-item legend-alerte"><span>⚠️ Aucune règle pour ce fond : '
                + 'il s\'affiche sans couleur, et « Appliquer » n\'écrit rien. Les règles se '
                + 'définissent dans le paramétrage de la page carte.</span></div>';
        }
        const gris = `<div class="legend-item"><div class="legend-symbol" style="background: ${GRIS};"></div>`
            + '<span>hors échelle, ignorée ou sans valeur</span></div>';
        const ecrit = regle.cible ? ` → ${echapper(regle.cible)}` : ' (affichage seul)';
        let html = `<div class="legend-item"><span><em>${echapper(regle.source)} › `
            + `${echapper(regle.attribut)}${ecrit}</em></span></div>`;

        const representation = regle.representation;
        if (representation.mode === 'liste') {
            for (const valeur of representation.ordre) {
                const couleur = couleurDeColorvalue(colorvalueDe(representation, valeur));
                html += `<div class="legend-item"><div class="legend-symbol" style="background: ${couleur};"></div>`
                    + `<span>${echapper(valeur)}</span></div>`;
            }
            return html + gris;
        }
        const { min, max } = representation;
        const milieu = (min + max) / 2;
        const couleur = (v: number) => couleurDeColorvalue(colorvalueDe(representation, String(v)));
        const lisible = (v: number) => (Math.round(v * 100) / 100).toLocaleString('fr-FR');
        html += '<div class="legend-gradient">'
            + `<div class="gradient-bar" style="background: linear-gradient(to right, ${couleur(min)}, `
            + `${couleur(milieu)}, ${couleur(max)});"></div>`
            + `<div class="gradient-labels"><span>${lisible(min)}</span><span>${lisible(milieu)}</span>`
            + `<span>${lisible(max)}</span></div></div>`;
        return html + gris;
    }

    private updateLegend(): void {
        const legendElement = document.getElementById('map-legend');
        if (!legendElement) return;

        // Afficher la légende
        legendElement.style.display = 'block';

        // Récupérer les éléments de la légende GeoJSON
        const geojsonSection = document.getElementById('geojson-legend-section');
        const geojsonNameSpan = document.getElementById('geojson-name');
        const geojsonItems = document.getElementById('geojson-legend-items');

        // Récupérer les éléments de la légende des bâtiments
        const buildingsSection = document.getElementById('buildings-legend-section');
        const buildingsParamNameSpan = document.getElementById('buildings-param-name');

        // Section LCZ : la nomenclature entière, qui remplace le dégradé — celui-ci
        // ne veut rien dire pour dix-sept classes sans ordre numérique.
        //
        // Pourquoi la nomenclature ENTIÈRE et non les seules classes visibles :
        // les LCZ sont désormais affichées par le service de tuiles du Cerema,
        // des IMAGES posées par Leaflet. Savoir quelles classes apparaissent
        // dans la fenêtre demanderait de télécharger et de dépouiller toutes ses
        // tuiles à chaque déplacement — un coût réseau pour une légende. La
        // liste complète est plus honnête : elle dit ce que les couleurs
        // signifient, sans prétendre dire ce qu'il y a là.
        const lczSection = document.getElementById('lcz-legend-section');
        const lczItems = document.getElementById('lcz-legend-items');
        const lczName = document.getElementById('lcz-legend-name');
        if (lczSection) lczSection.style.display = this.lczAffichees ? 'block' : 'none';
        if (this.lczAffichees && lczItems) {
            if (lczName) lczName.textContent = this.libelleLczCerema();
            const classes = CODES_LCZ.map(code =>
                `<div class="legend-item">`
                + `<div class="legend-symbol" style="background: ${couleurLcz(code)};"></div>`
                + `<span>${etiquetteLcz(code)} — ${libelleLcz(code)}</span></div>`
            ).join('');
            // « Aucune LCZ ici » se lit comme une propriété du lieu. Quand les
            // tuiles réglées n'ont rendu aucun pixel classable — ou n'ont rien
            // rendu du tout —, c'est une propriété du RÉGLAGE, et le dire fait
            // gagner une demi-heure. Le diagnostic d'affichage passe devant :
            // une carte vide parce que le service refuse ses tuiles n'a rien à
            // voir avec une carte vide parce que le territoire n'est pas
            // cartographié.
            const motif = this.lczDiagnostic
                || (this.lczService.aRienRendu
                    ? 'Les tuiles réglées ne couvrent pas ce territoire.'
                    : '');
            const alerte = motif
                ? `<div class="legend-item legend-alerte"><span>⚠️ ${motif}</span></div>`
                : '';
            lczItems.innerHTML = alerte + classes;
        }

        // Mettre à jour la section GeoJSON si disponible
        if (this.selectedGeoJson && !this.lczAffichees && geojsonSection && geojsonNameSpan) {
            geojsonSection.style.display = 'block';
            geojsonNameSpan.textContent = this.carteAffichee || this.nomLisibleDeCarte(this.selectedGeoJson);
            // La légende du fond est celle de sa règle : elle seule dit ce que
            // les couleurs veulent dire. Un fond WFS qui ne s'affiche pas le dit
            // en tête — une carte vide n'est pas une carte sans risque.
            const alerteWfs = this.diagnosticWfs && this.estWfs(this.selectedGeoJson)
                ? `<div class="legend-item legend-alerte"><span>⚠️ ${echapper(this.diagnosticWfs)}</span></div>`
                : '';
            if (geojsonItems) geojsonItems.innerHTML = alerteWfs + this.legendeDuFond(this.regleAffichee);
        } else if (geojsonSection) {
            // Masquer la section si pas de GeoJSON
            geojsonSection.style.display = 'none';
        }

        // Mettre à jour la section des bâtiments si un paramètre est sélectionné
        if (this.selectedParameter && buildingsSection && buildingsParamNameSpan) {
            buildingsSection.style.display = 'block';

            const meta = this.parameters.find(p => p.value === this.selectedParameter);
            buildingsParamNameSpan.textContent = meta?.label || this.selectedParameter;

            // Légende des seuils (créée dynamiquement si absente)
            let thresholdsDiv = document.getElementById('buildings-thresholds');
            if (!thresholdsDiv) {
                thresholdsDiv = document.createElement('div');
                thresholdsDiv.id = 'buildings-thresholds';
                thresholdsDiv.style.cssText = 'display:flex;flex-wrap:wrap;gap:4px;margin-top:6px;align-items:center;font-size:11px;';
                buildingsSection.appendChild(thresholdsDiv);
            }

            const indirect = meta?.sens === 'indirect';
            const colors = indirect ? COLORS_INDIRECT : COLORS_DIRECT;
            const seuils = meta?.seuils;

            const makeChip = (label: string, color: string) =>
                `<span style="background:${color};color:white;padding:2px 6px;border-radius:3px;">${label}</span>`;

            if (meta?.representation) {
                // Les libellés d'une liste viennent du type de la donnée : échappés.
                thresholdsDiv.innerHTML = legendeDonnee(meta.representation)
                    .map(classe => makeChip(echapper(classe.libelle), classe.couleur))
                    .join('');
            } else if (seuils && seuils.length === 3) {
                const [s1, s2, s3] = seuils;
                thresholdsDiv.innerHTML = [
                    makeChip(`< ${s1}`, colors[0]),
                    makeChip(`${s1}–${s2}`, colors[1]),
                    makeChip(`${s2}–${s3}`, colors[2]),
                    makeChip(`≥ ${s3}`, colors[3]),
                    makeChip('–', '#808080'),
                ].join('');
            } else {
                thresholdsDiv.innerHTML = [
                    makeChip('1', colors[0]),
                    makeChip('2', colors[1]),
                    makeChip('3', colors[2]),
                    makeChip('4', colors[3]),
                    makeChip('–', '#808080'),
                ].join('');
            }
        } else if (buildingsSection) {
            buildingsSection.style.display = 'none';
        }
    }

    /** Nom lisible d'une carte : sans extension, underscores remplacés par des espaces. */
    private nomLisibleDeCarte(mapName: string): string {
        return mapName.replace(/\.(geojson|json)$/i, '').replaceAll('_', ' ');
    }

    /**
     * Applique UNE règle aux bâtiments filtrés, enregistrements actuels ET
     * potentiels en une passe. Ne gère ni la confirmation, ni l'affichage de
     * la barre de progression : c'est l'appelant qui encadre.
     *
     * Pour chaque bâtiment : la valeur de l'attribut sous son point, traduite
     * par la règle. Un bâtiment hors du fond — courant pour une carte importée
     * département par département — ou dont la valeur est ignorée par la règle
     * est **laissé intact** et compté comme ignoré, pas comme une erreur.
     * L'ancienne lecture comptait chacun d'eux en erreur.
     */
    private async appliquerRegleAuxBatiments(regle: RegleCarto, header: string): Promise<ResultatApplication> {
        this.progress.value = 0;
        this.progress.text = 'Application des valeurs GeoJSON...';
        this.progress.header = header;
        return this.multiServiceManager.appliquerValeurParBatiment(regle.cible, async (lat, lon) => {
            const brut = await firstValueFrom(
                this.mapService.getAttributeValueSafe(regle.source, regle.attribut, lat, lon)
            );
            if (brut === null || brut === undefined) {
                return { ignore: `hors du fond « ${regle.source} », ou sans « ${regle.attribut} » à cet endroit` };
            }
            const ecrite = valeurEcrite(regle, brut);
            if ('ignore' in ecrite) return { ignore: ecrite.ignore };
            return {
                valeur: ecrite.valeur,
                // La provenance dit ce qui a été lu ET ce qui a été écrit : une
                // correspondance traduit, et l'agent devant le formulaire doit
                // voir les deux.
                provenance: {
                    origine: 'cartographie' as const,
                    source: regle.source,
                    libelle_source: regle.attribut,
                    citation: `${regle.attribut} = ${cleDeValeur(brut)} dans « ${regle.source} » `
                        + `à (${lat}, ${lon}) → ${regle.cible} = ${ecrite.valeur}`,
                },
            };
        }, this.progress);
    }

    /**
     * « Appliquer » sur le fond affiché : sa règle — celle du second select
     * quand il en a plusieurs. Sans règle, rien n'est écrit : le fond ne dit
     * pas dans quelle donnée il écrit, et le nom de la carte ne le dit plus.
     */
    private async applyGeoJsonToBuildings(): Promise<void> {
        if (!this.selectedGeoJson) {
            alert('❌ Aucune carte sélectionnée');
            return;
        }
        // Les LCZ affichées changent la nature du geste : ce n'est plus la
        // lecture d'une valeur sous le point du bâtiment, mais la mesure de son
        // voisinage. Le template dit la colonne, le rayon et les coefficients.
        if (this.estLczCerema(this.selectedGeoJson)) {
            await this.appliquerLcz();
            return;
        }
        const nom = this.carteAffichee;
        const regle = this.regleAffichee;
        if (!regle) {
            alert(`❌ « ${nom} » n'est plus une carte de ce groupe.\n\n`
                + 'Les cartes se définissent dans le paramétrage de la page carte (« Cartes et règles des fonds »).');
            return;
        }
        if (!regle.cible) {
            alert(`ℹ️ « ${nom} » n'écrit aucune donnée : elle affiche « ${regle.attribut} » de `
                + `« ${regle.source} », sans rien écrire sur les bâtiments.\n\n`
                + 'Pour qu\'elle écrive, donnez-lui une donnée d\'entrée dans le paramétrage de la page carte.');
            return;
        }
        const manques = manquesDeRegle(regle, this.donneesEntree);
        if (manques.length) {
            alert(`❌ La carte « ${nom} » ne peut pas s'appliquer :\n`
                + manques.map(m => `• ${m}`).join('\n')
                + '\n\nElle se corrige dans le paramétrage de la page carte.');
            return;
        }
        if (!confirm(`Appliquer « ${nom} » aux bâtiments filtrés ?\n\n`
            + `• attribut lu : ${regle.attribut}\n`
            + `• donnée écrite : ${regle.cible}\n`
            + '• les bâtiments hors du fond, et les valeurs que la règle ignore, sont laissés intacts\n\n'
            + 'Les valeurs actuelles de cette donnée seront écrasées, sur les enregistrements '
            + 'actuels comme potentiels.')) {
            return;
        }
        this.initializeProgress();
        try {
            const result = await this.appliquerRegleAuxBatiments(regle, 'Progression GeoJSON');

            this.rapporterApplication(result, '✅ Traitement terminé !', 'GeoJSON');

            // Recharger les marqueurs sur la carte pour voir les nouvelles valeurs
            await this.addBuildingMarkers();
        } catch (error) {
            console.error('Erreur lors de l\'application GeoJSON:', error);
            alert('❌ Erreur lors de l\'application des valeurs');
        } finally {
            this.finalizeProgress();
        }
    }

    /**
     * Enchaîne « Appliquer » sur chaque règle du groupe, une par une. Une seule
     * confirmation pour tout le lot ; les règles qui ne peuvent pas
     * s'appliquer (fond absent, donnée absente de ce parc, type changé) sont
     * annoncées et passées ; une règle en erreur n'interrompt pas les
     * suivantes. Un seul bilan à la fin.
     *
     * Les LCZ du Cerema **n'y sont pas** : elles ne sont pas une règle, et
     * écrivent dans la colonne que leur calcul nomme. Les y glisser ferait
     * écrire une colonne que personne n'a demandée dans ce lot.
     */
    private async applyAllGeoJsonToBuildings(): Promise<void> {
        // Seules les cartes qui écrivent une donnée ont quelque chose à appliquer.
        const regles = this.reglesDuGroupe().filter(regle => !!regle.cible?.trim());
        if (!regles.length) {
            alert('❌ Aucune carte de ce groupe n\'écrit dans une donnée d\'entrée.\n\n'
                + 'Une carte écrit quand sa règle nomme une donnée d\'entrée, dans le paramétrage de la '
                + 'page carte (« Cartes et règles des fonds »).');
            return;
        }
        const applicables: RegleCarto[] = [];
        const ecartees: string[] = [];
        for (const regle of regles) {
            const manques = this.geoJsonList.includes(regle.source)
                ? manquesDeRegle(regle, this.donneesEntree)
                : [`la source « ${regle.source} » n'existe plus`];
            if (manques.length) ecartees.push(`${this.libelleRegle(regle)} : ${manques.join(' ; ')}`);
            else applicables.push(regle);
        }

        if (!applicables.length) {
            alert('❌ Aucune règle ne peut s\'appliquer :\n' + ecartees.map(e => `• ${e}`).join('\n'));
            return;
        }

        let question = `Appliquer ${applicables.length} règle${applicables.length > 1 ? 's' : ''} `
            + 'aux bâtiments filtrés, une par une ?\n\n';
        question += applicables.map(r => `• ${this.libelleRegle(r)}`).join('\n');
        if (ecartees.length) {
            question += `\n\nPassée${ecartees.length > 1 ? 's' : ''} :\n` + ecartees.map(e => `• ${e}`).join('\n');
        }
        if (!confirm(question)) {
            return;
        }

        this.initializeProgress();
        const bilan: string[] = [];
        let reglesEnErreur = 0;
        try {
            for (let i = 0; i < applicables.length; i++) {
                const regle = applicables[i];
                const libelle = this.libelleRegle(regle);
                const header = `Règle ${i + 1}/${applicables.length} : ${libelle}`;
                try {
                    const result = await this.appliquerRegleAuxBatiments(regle, header);
                    const totalErrors = result.errors + result.potentialErrors;
                    let ligne = `${totalErrors > 0 ? '⚠️' : '✅'} ${libelle} : `;
                    ligne += `${result.success}/${result.processed} actuels, `;
                    ligne += `${result.potentialSuccess}/${result.potentialProcessed} potentiels`;
                    if (result.ignored > 0) ligne += `, ${result.ignored} laissé(s) intact(s)`;
                    if (totalErrors > 0) {
                        ligne += ` (${totalErrors} erreur${totalErrors > 1 ? 's' : ''})`;
                        console.warn(`Détails des erreurs pour la règle « ${libelle} » :`, {
                            actuels: result.errorDetails,
                            potentiels: result.potentialErrorDetails,
                        });
                    }
                    bilan.push(ligne);
                } catch (error) {
                    reglesEnErreur++;
                    console.error(`Erreur lors de l'application de la règle « ${libelle} » :`, error);
                    bilan.push(`❌ ${libelle} : échec, règle passée`);
                }
            }

            let message = reglesEnErreur === 0
                ? `✅ ${applicables.length} règle${applicables.length > 1 ? 's' : ''} appliquée${applicables.length > 1 ? 's' : ''} !\n\n`
                : `⚠️ ${applicables.length - reglesEnErreur}/${applicables.length} règles appliquées\n\n`;
            message += bilan.join('\n');
            if (ecartees.length) {
                message += `\n\nPassée${ecartees.length > 1 ? 's' : ''} : ${ecartees.length}`;
            }
            alert(message);

            // Recharger les marqueurs sur la carte pour voir les nouvelles valeurs
            await this.addBuildingMarkers();
        } finally {
            this.finalizeProgress();
        }
    }

    /**
     * Le bilan d'une application, à l'écran et dans la console.
     *
     * Une seule écriture de ce bilan pour les deux gestes — lire un fond, ou
     * mesurer les LCZ d'un voisinage : ce sont les mêmes compteurs, et deux
     * rédactions divergeraient à la première correction.
     */
    private rapporterApplication(
        resultat: ResultatApplication, entete: string, source: string
    ): void {
        let message = `${entete}\n\n`;
        message += `📊 Enregistrements actuels:\n`;
        message += `• ${resultat.success}/${resultat.processed} bâtiments mis à jour `
                 + `(${resultat.successRate.toFixed(1)}%)\n`;
        if (resultat.errors > 0) {
            message += `• ${resultat.errors} erreur${resultat.errors > 1 ? 's' : ''} `
                     + `rencontrée${resultat.errors > 1 ? 's' : ''}\n`;
        }

        // Les bâtiments laissés de côté sont dits AVANT les potentiels : ils
        // changent la lecture du compte de succès, qui ne porte que sur ceux
        // qui ont été traités.
        if (resultat.ignored > 0) {
            message += `• ${resultat.ignored} bâtiment${resultat.ignored > 1 ? 's' : ''} `
                     + `laissé${resultat.ignored > 1 ? 's' : ''} intact`
                     + `${resultat.ignored > 1 ? 's' : ''}\n`;
            if (resultat.ignoredDetails.length) {
                message += `  ex. : ${resultat.ignoredDetails[0]}\n`;
            }
        }

        message += `\n📊 Enregistrements potentiels:\n`;
        message += `• ${resultat.potentialSuccess}/${resultat.potentialProcessed} bâtiments `
                 + `mis à jour (${resultat.potentialSuccessRate.toFixed(1)}%)\n`;
        if (resultat.potentialErrors > 0) {
            message += `• ${resultat.potentialErrors} `
                     + `erreur${resultat.potentialErrors > 1 ? 's' : ''} `
                     + `rencontrée${resultat.potentialErrors > 1 ? 's' : ''}\n`;
        }

        const totalErrors = resultat.errors + resultat.potentialErrors;
        if (totalErrors > 0) {
            message += '\nPremières erreurs :\n';
            const toutes = [...resultat.errorDetails, ...resultat.potentialErrorDetails];
            toutes.slice(0, 5).forEach((erreur, index) => {
                message += `${index + 1}. ${erreur}\n`;
            });
            if (toutes.length > 5) {
                message += '... (voir la console pour plus de détails)';
            }
        }

        alert(message);

        if (resultat.ignored > 0) {
            console.info(`Bâtiments laissés intacts lors de l'application ${source}:`, {
                total: resultat.ignored,
                premiers: resultat.ignoredDetails,
                davantage: resultat.hasMoreIgnored,
            });
        }

        if (totalErrors > 0) {
            console.warn(`Détails des erreurs lors de l'application ${source}:`, {
                actuels: {
                    totalErrors: resultat.errors,
                    errorDetails: resultat.errorDetails,
                    successRate: resultat.successRate,
                },
                potentiels: {
                    totalErrors: resultat.potentialErrors,
                    errorDetails: resultat.potentialErrorDetails,
                    successRate: resultat.potentialSuccessRate,
                },
            });
        }
    }

    /**
     * « Appliquer » quand les LCZ du Cerema sont affichées.
     *
     * Pour chaque bâtiment filtré : surface de chaque type de LCZ dans le
     * tampon réglé, puis écriture de `Σ coefficient × quantité + constante`
     * dans la colonne nommée par le template. L'enregistrement potentiel
     * reçoit la même valeur, et chaque valeur part avec la formule qui l'a
     * produite dans sa citation de provenance.
     *
     * **Rien n'est appliqué sur une configuration incomplète.** Un calcul sans
     * colonne, sans rayon, ou dont tous les coefficients sont nuls écrirait des
     * zéros sur tout un parc — c'est la seule faute de cet écran qui serait
     * coûteuse à défaire, et elle est donc refusée avant la première écriture.
     */
    private async appliquerLcz(): Promise<void> {
        const config = this.mapTemplate.lcz_cerema;
        const calcul = config?.calcul;
        if (!lczAffichable(config)) {
            alert('❌ Les LCZ du Cerema ne sont pas configurées pour ce parc');
            return;
        }

        const manques = manquesDuCalcul(calcul);
        if (manques.length) {
            alert('❌ Le calcul des LCZ n\'est pas complet :\n'
                + manques.map(m => `• ${m}`).join('\n')
                + '\n\nIl se règle dans le paramétrage de la page carte.');
            return;
        }

        const colonne = calcul!.colonne.trim();
        const rayon = Number(calcul!.rayon_m);
        if (this.names.length && !this.names.includes(colonne)) {
            alert(`❌ La colonne « ${colonne} » n'existe pas dans ce parc.\n\n`
                + `Corrigez-la dans le paramétrage de la page carte.`);
            return;
        }

        const unite = calcul!.unite === 'pourcent' ? '% du tampon' : 'm² de LCZ';
        const retenus = (calcul!.coefficients ?? []).filter(c => Number(c.coefficient));
        const seuil = couvertureMinimale(calcul!);
        const question = `Appliquer le calcul des LCZ aux bâtiments filtrés ?\n\n`
            + `• colonne modifiée : ${colonne}\n`
            + `• tampon : ${rayon} m (${Math.round(Math.PI * rayon * rayon).toLocaleString('fr-FR')} m²)\n`
            + `• coefficients : ${retenus.length} type(s) de LCZ, par ${unite}\n`
            + `• constante : ${Number(calcul!.constante) || 0}\n`
            + `• bâtiments dont le tampon est couvert à moins de ${seuil} % : `
            + `laissés intacts\n\n`
            + `Les valeurs actuelles de cette colonne seront écrasées, sur les `
            + `enregistrements actuels comme potentiels.`;
        if (!confirm(question)) return;

        // Pas de `configurer` ici : l'adresse vient du template, et c'est
        // `appliquerMapTemplate` qui la pose — une seule fois, pour que le cache
        // des tuiles survive à deux applications de suite sur le même parc.
        // Oublier les échecs, en revanche, est bien le geste attendu : relancer
        // « Appliquer » doit redemander les tuiles qui avaient échoué.
        this.lczService.oublierLesEchecs();
        // Le compteur, lui, ne repart pas de zéro : on retient sa valeur d'avant
        // pour ne rapporter que les tuiles lues par CE calcul.
        const luesAvant = this.lczService.nombreDeTuilesLues;

        // **L'affichage et la mesure ne tournent pas en même temps.** Les deux
        // demandent les mêmes images par deux chemins différents : Leaflet par
        // des balises `<img>` anonymes, le calcul par `fetch`. Les laisser
        // ensemble, c'est leur faire disputer le budget de connexions que le
        // navigateur alloue par hôte — et faire redemander chaque tuile, parce
        // qu'une réponse opaque, celle de l'affichage, ne peut pas servir à une
        // requête qui demande à lire les pixels. La couche est donc retirée
        // pendant la mesure et remise après ; la légende, elle, reste.
        const lczEtaientAffichees = this.lczTuiles !== null;
        if (lczEtaientAffichees) this.clearLczTuiles();

        this.initializeProgress();
        this.progress.value = 0;
        this.progress.text = 'Mesure des LCZ autour des bâtiments...';
        this.progress.header = 'Application des LCZ du Cerema';

        try {
            // ── Une tuile d'épreuve, avant les 492 autres ────────────────────
            // Un service qui ne répond pas doit se dire UNE fois. Sans cette
            // épreuve, l'échec se répétait bâtiment par bâtiment : « 0/492 mis
            // à jour, 492 erreurs », la même phrase recopiée 492 fois, pendant
            // que le bilan annonçait par-dessus « 11 tuile(s) lue(s) » alors
            // qu'aucune n'avait été lue. Le centre de la carte est l'endroit
            // qu'on regarde, donc celui du parc.
            const centre = this.map?.getCenter();
            if (centre) {
                this.progress.text = 'Vérification du service de tuiles du Cerema...';
                const panne = await this.lczService.epreuve(centre.lat, centre.lng, rayon);
                if (panne) {
                    alert('❌ Les tuiles LCZ ne sont pas lisibles. Aucun bâtiment '
                        + 'n\'a été modifié.\n\n' + panne);
                    return;
                }
                this.progress.text = 'Mesure des LCZ autour des bâtiments...';
            }

            const resultat = await this.multiServiceManager.appliquerValeurParBatiment(
                colonne,
                async (lat, lon) => {
                    const oracle = await this.lczService.oracleAutour(lat, lon, rayon);
                    const surfaces = surfacesDansTampon(oracle, lat, lon, rayon);
                    // **Un tampon incomplet n'est pas un tampon.** Un bâtiment
                    // en bordure de la zone cartographiée a un voisinage à
                    // moitié vide : la somme des surfaces y est mécaniquement
                    // plus faible, et la valeur écrite serait sous-estimée sans
                    // que rien ne la distingue d'une mesure sur un voisinage
                    // complet. Sous le seuil, on ne touche pas au bâtiment —
                    // et ce n'est pas une erreur, c'est une exclusion.
                    const couverture = couvertureDuTampon(surfaces);
                    if (couverture < seuil) {
                        return {
                            ignore: `tampon de ${rayon} m couvert à `
                                + `${couverture.toFixed(0)} % seulement `
                                + `(seuil ${seuil} %)`,
                        };
                    }
                    const valeur = valeurDuCalcul(calcul!, surfaces);
                    return {
                        valeur: String(Number(valeur.toFixed(6))),
                        provenance: {
                            origine: 'cartographie' as const,
                            source: this.libelleLczCerema(),
                            libelle_source: `surfaces de LCZ dans un tampon de ${rayon} m`,
                            citation: citationDuCalcul(calcul!, surfaces, valeur),
                        },
                    };
                },
                this.progress
            );

            // Tout un parc ignoré sans qu'une seule LCZ ait été lue n'est pas
            // un résultat, c'est un réglage à corriger : on le dit en tête du
            // bilan, où il ne peut pas être manqué.
            const entete = this.lczService.aRienRendu
                ? `⚠️ Les tuiles LCZ réglées n'ont rendu aucun pixel de la `
                  + `nomenclature : elles ne couvrent pas ce territoire. `
                  + `Aucun bâtiment n'a été modifié.`
                : `✅ Calcul des LCZ terminé — `
                  + `${this.lczService.nombreDeTuilesLues - luesAvant} `
                  + `tuile(s) lue(s) au service du Cerema`;
            this.rapporterApplication(resultat, entete, 'des LCZ');
            await this.addBuildingMarkers();
        } catch (erreur: any) {
            console.error('Erreur lors de l\'application des LCZ :', erreur);
            alert(`❌ ${erreur?.message ?? 'Erreur lors de l\'application des LCZ'}`);
        } finally {
            this.finalizeProgress();
            // Remise de la couche retirée pour la mesure. Les tuiles reviennent
            // du cache du navigateur : rien n'est redemandé au Cerema.
            if (lczEtaientAffichees) this.afficherLcz();
        }
    }

    private getGeoJsonValueAtPosition(lat: number, lng: number): any {
        if (!this.geoJsonLayer) return null;
        
        let foundValue: any = null;
        const point = L.latLng(lat, lng);
        
        this.geoJsonLayer.eachLayer((layer: any) => {
            if (foundValue !== null) return;
            
            const feature = layer.feature;
            if (!feature?.properties) return;
            
            if (layer.getBounds && layer.getBounds().contains(point)) {
                if (feature.geometry.type.includes('Polygon')) {
                    if (this.isPointInPolygon(point, layer)) {
                        foundValue = feature.properties.value || feature.properties.color_value || feature.properties.colorvalue;
                    }
                } else {
                    foundValue = feature.properties.value || feature.properties.color_value || feature.properties.colorvalue;
                }
            }
        });
        
        return foundValue;
    }

    private isPointInPolygon(point: L.LatLng, polygonLayer: any): boolean {
        try {
            if (polygonLayer.contains) {
                return polygonLayer.contains(point);
            }
            
            const feature = polygonLayer.feature;
            if (!feature?.geometry) return false;
            
            const coords = feature.geometry.type === 'Polygon' 
                ? feature.geometry.coordinates[0] 
                : feature.geometry.coordinates[0][0];
            
            return this.pointInPolygonCoords(point.lat, point.lng, coords);
        } catch {
            return false;
        }
    }

    private pointInPolygonCoords(lat: number, lng: number, coords: number[][]): boolean {
        let inside = false;
        const n = coords.length;
        
        for (let i = 0, j = n - 1; i < n; j = i++) {
            const xi = coords[i][1], yi = coords[i][0];
            const xj = coords[j][1], yj = coords[j][0];
            
            if (((yi > lng) !== (yj > lng)) && 
                (lat < (xj - xi) * (lng - yi) / (yj - yi) + xi)) {
                inside = !inside;
            }
        }
        
        return inside;
    }

    private initializeProgress(): void {
        this.isLoadingBuildings = true;
        this.loadingProgress = 0;
        
        const container = document.getElementById('progress-container');
        if (container) container.style.display = 'block';
        
        this.clearBuildingMarkers();
    }

    private updateProgress(loaded: number, total: number): void {
        this.loadingProgress = (loaded / total) * 100;
        
        if (this.progressBarElement) {
            this.progressBarElement.style.width = `${this.loadingProgress}%`;
        }
        
        const label = document.getElementById('progress-label');
        if (label) {
            label.innerText = `Chargement... ${loaded}/${total} (${Math.round(this.loadingProgress)}%)`;
        }
    }

    private updateProgressFromMultiService(text: string, value: number, header?: string): void {
        if (this.progressBarElement) {
            this.progressBarElement.style.width = `${value}%`;
        }
        const label = document.getElementById('progress-label');
        if (label) {
            label.innerText = header ? `${header}\n${text}` : text;
        }
    }

    private finalizeProgress(): void {
        this.isLoadingBuildings = false;
        
        const label = document.getElementById('progress-label');
        if (label) label.innerText = `✅ ${this.buildingMarkers.length} marqueurs chargés`;
        
        setTimeout(() => {
            const container = document.getElementById('progress-container');
            if (container) container.style.display = 'none';
        }, 2000);
    }

    private clearBuildingMarkers(): void {
        this.buildingMarkers.forEach(marker => {
            this.map?.removeLayer(marker);
        });
        this.buildingMarkers = [];
    }

    private clearGeoJsonLayer(): void {
        if (this.geoJsonLayer && this.map) {
            this.map.removeLayer(this.geoJsonLayer);
            this.geoJsonLayer = null;
        }
    }

    private clearAllMarkers(): void {
        this.clearBuildingMarkers();
        this.clearGeoJsonLayer();
    }

    // ─── Territoire de travail ────────────────────────────────────────────────

    public onTerritoryScaleChange(): void {
        this.isTerritorySearchVisible = this.territoryScale === 'commune';
        this.territoryEntityCode = '';
        this.territoryEntities = [];
        if (this.territoryScale !== 'commune') {
            this.loadTerritoryList(this.territoryScale);
        }
    }

    public onTerritorySearchInput(): void {
        if (this.territorySearchTimeout) clearTimeout(this.territorySearchTimeout);
        this.territorySearchTimeout = setTimeout(() => {
            if (this.territorySearchQuery.length >= 2) {
                this.searchCommunes(this.territorySearchQuery);
            } else {
                this.territoryEntities = [];
            }
        }, 400);
    }

    public onHighlightTerritory(): void {
        if (this.territoryEntityCode) {
            this.highlightTerritory(this.territoryScale, this.territoryEntityCode);
        }
    }

    public onClearTerritory(): void {
        this.clearTerritoryLayer();
    }

    private async loadTerritoryList(scale: string): Promise<void> {
        this.isTerritoryLoading = true;
        this.territoryEntities = [];
        this.territoryEntityCode = '';
        try {
            const url = `https://geo.api.gouv.fr/${scale}s?fields=nom,code&format=json&limit=200`;
            const response = await fetch(url);
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data: { code: string, nom: string }[] = await response.json();
            this.territoryEntities = [...data].sort((a, b) => a.nom.localeCompare(b.nom, 'fr'));
        } catch (error) {
            console.error('Erreur chargement liste territoire:', error);
            this.territoryEntities = [];
        } finally {
            this.isTerritoryLoading = false;
        }
    }

    private async searchCommunes(query: string): Promise<void> {
        this.isTerritoryLoading = true;
        this.territoryEntities = [];
        this.territoryEntityCode = '';
        try {
            const url = `https://geo.api.gouv.fr/communes?nom=${encodeURIComponent(query)}&fields=nom,code&format=json&limit=50`;
            const response = await fetch(url);
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data: { code: string, nom: string }[] = await response.json();
            this.territoryEntities = [...data].sort((a, b) => a.nom.localeCompare(b.nom, 'fr'));
        } catch (error) {
            console.error('Erreur recherche communes:', error);
            this.territoryEntities = [];
        } finally {
            this.isTerritoryLoading = false;
        }
    }

    private async highlightTerritory(scale: string, code: string): Promise<void> {
        if (!this.map || !code) return;

        this.clearTerritoryLayer();

        const entityName = this.territoryEntities.find(e => e.code === code)?.nom ?? code;
        let geometry: any = null;
        let nom = entityName;

        // ── Stratégie 1 : geo.api.gouv.fr ?fields=contour (fonctionne pour les communes) ──
        try {
            const r = await fetch(
                `https://geo.api.gouv.fr/${scale}s/${encodeURIComponent(code)}?fields=nom,contour&format=json`
            );
            if (r.ok) {
                const data = await r.json();
                if (data?.contour) {
                    geometry = data.contour;
                    nom = data.nom ?? entityName;
                    console.log('✅ Géométrie via geo.api.gouv.fr ?fields=contour');
                }
            }
        } catch { /* essai suivant */ }

        // ── Stratégie 2 : geo.api.gouv.fr format geojson natif ──────────────
        if (!geometry) {
            try {
                const r = await fetch(
                    `https://geo.api.gouv.fr/${scale}s/${encodeURIComponent(code)}?format=geojson&geometry=contour`
                );
                if (r.ok) {
                    const data = await r.json();
                    const feat = data?.type === 'FeatureCollection' ? data.features?.[0] : data;
                    if (feat?.geometry?.type === 'Polygon' || feat?.geometry?.type === 'MultiPolygon') {
                        geometry = feat.geometry;
                        nom = feat.properties?.nom ?? entityName;
                        console.log('✅ Géométrie via geo.api.gouv.fr format=geojson');
                    }
                }
            } catch { /* essai suivant */ }
        }

        // ── Stratégie 3 : Nominatim OSM — fiable pour régions et départements ─
        if (!geometry) {
            try {
                const q = encodeURIComponent(`${entityName}, France`);
                const r = await fetch(
                    `https://nominatim.openstreetmap.org/search?q=${q}&format=geojson&polygon_geojson=1&limit=10&countrycodes=fr`,
                    { headers: { 'User-Agent': 'GPIV4/1.0', 'Accept-Language': 'fr' } }
                );
                if (r.ok) {
                    const fc = await r.json();
                    // Chercher une feature administrative polygonale
                    const feat = (fc.features ?? []).find((f: any) =>
                        (f.geometry?.type === 'Polygon' || f.geometry?.type === 'MultiPolygon') &&
                        f.properties?.class === 'boundary' &&
                        f.properties?.type  === 'administrative'
                    ) ?? (fc.features ?? []).find((f: any) =>
                        f.geometry?.type === 'Polygon' || f.geometry?.type === 'MultiPolygon'
                    );
                    if (feat?.geometry) {
                        geometry = feat.geometry;
                        nom = feat.properties?.display_name?.split(',')[0]?.trim() ?? entityName;
                        console.log('✅ Géométrie via Nominatim OSM');
                    }
                }
            } catch (e) {
                console.error('Erreur Nominatim:', e);
            }
        }

        if (!geometry) {
            alert(`❌ Aucun contour trouvé pour « ${entityName} ».\nEssayez une autre entité ou vérifiez votre connexion.`);
            return;
        }

        this.territoryLayer = L.geoJSON(
            { type: 'Feature', properties: { nom, code }, geometry } as any,
            {
                style: {
                    color: '#0055a4',
                    weight: 3,
                    opacity: 1,
                    fillColor: '#007cba',
                    fillOpacity: 0.12,
                    dashArray: '8 5'
                }
            }
        ).addTo(this.map);

        this.territoryLayer.eachLayer((layer: any) => {
            layer.bindTooltip(nom, { permanent: true, direction: 'center', className: 'territory-label' });
        });

        if (this.territoryLayer.getBounds().isValid()) {
            this.map.fitBounds(this.territoryLayer.getBounds(), { padding: [20, 20] });
        }

        console.log(`✅ Territoire mis en évidence : ${nom} (${code})`);
    }

    private clearTerritoryLayer(): void {
        if (this.territoryLayer && this.map) {
            this.map.removeLayer(this.territoryLayer);
            this.territoryLayer = null;
        }
    }

    // ─────────────────────────────────────────────────────────────────────────

    private async exportMapWithLegend(): Promise<void> {
        if (!this.map) {
            alert('❌ Aucune carte à exporter');
            return;
        }

        try {
            const scale = Math.max(2, window.devicePixelRatio || 2);
            const container = this.map.getContainer();
            const containerRect = container.getBoundingClientRect();

            // Utiliser la zone de contenu (sans bordure CSS) comme référence de positionnement.
            // getBoundingClientRect() renvoie le border-box ; les tuiles et couches SVG
            // Leaflet commencent à l'intérieur de la bordure (content-box).
            const cs = window.getComputedStyle(container);
            const borderL = parseFloat(cs.borderLeftWidth)   || 0;
            const borderT = parseFloat(cs.borderTopWidth)    || 0;
            const borderR = parseFloat(cs.borderRightWidth)  || 0;
            const borderB = parseFloat(cs.borderBottomWidth) || 0;
            const width  = Math.round(containerRect.width  - borderL - borderR);
            const height = Math.round(containerRect.height - borderT - borderB);
            // Coin supérieur-gauche du content-box dans le viewport
            const refLeft = containerRect.left + borderL;
            const refTop  = containerRect.top  + borderT;

            const finalCanvas = document.createElement('canvas');
            finalCanvas.width  = width  * scale;
            finalCanvas.height = height * scale;
            const ctx = finalCanvas.getContext('2d')!;
            ctx.scale(scale, scale);

            // Clip au périmètre du conteneur carte
            ctx.beginPath();
            ctx.rect(0, 0, width, height);
            ctx.clip();

            // Fond
            ctx.fillStyle = '#f8f9fa';
            ctx.fillRect(0, 0, width, height);

            // ── 1. Tuiles ────────────────────────────────────────────────────────
            // getBoundingClientRect() donne la position réelle rendue (bypass des
            // transforms CSS internes de Leaflet que html2canvas mal interprète).
            const tileImgs = Array.from(
                container.querySelectorAll<HTMLImageElement>('img.leaflet-tile')
            ).filter(img => img.complete && img.naturalWidth > 0 && img.src);

            await Promise.all(tileImgs.map(img => new Promise<void>(resolve => {
                const r = img.getBoundingClientRect();
                const x = r.left - refLeft;
                const y = r.top  - refTop;
                // Ignorer les tuiles hors viewport
                if (x + r.width < 0 || x > width || y + r.height < 0 || y > height) {
                    resolve(); return;
                }
                // Recharger avec CORS pour éviter la taint du canvas
                const tmp = new Image();
                tmp.crossOrigin = 'anonymous';
                tmp.onload  = () => { ctx.drawImage(tmp, x, y, r.width, r.height); resolve(); };
                tmp.onerror = () => {
                    // Fallback : dessin direct (peut échouer si CORS absent côté serveur)
                    try { ctx.drawImage(img, x, y, r.width, r.height); } catch (_) {}
                    resolve();
                };
                tmp.src = img.src;
            })));

            // ── 2. Couches SVG (GeoJSON, territoire, marqueurs) ──────────────────
            const svgElements = Array.from(
                container.querySelectorAll<SVGSVGElement>('.leaflet-pane svg')
            );
            for (const svg of svgElements) {
                const r = svg.getBoundingClientRect();
                if (r.width === 0 || r.height === 0) continue;

                // Cloner et fixer les dimensions pour que le SVG → Image soit correct.
                // Math.ceil évite le découpage sub-pixel des éléments en bord de zone.
                const svgW = Math.ceil(r.width);
                const svgH = Math.ceil(r.height);
                const clone = svg.cloneNode(true) as SVGSVGElement;
                clone.setAttribute('width',  String(svgW));
                clone.setAttribute('height', String(svgH));

                // Suppression des propriétés CSS de positionnement DOM.
                // Leaflet positionne le SVG via `transform: translate3d(x,y,0)` (ou
                // left/top sur anciens navigateurs). Si ce style est conservé dans le
                // clone, il est ré-appliqué lors du rendu en image standalone, ce qui
                // décale le contenu une seconde fois et désaligne les marqueurs par
                // rapport aux tuiles de fond.
                clone.style.transform       = '';
                (clone.style as any).webkitTransform = '';
                clone.style.left            = '';
                clone.style.top             = '';

                const blob = new Blob(
                    [new XMLSerializer().serializeToString(clone)],
                    { type: 'image/svg+xml' }
                );
                const url = URL.createObjectURL(blob);

                await new Promise<void>(res => {
                    const image = new Image();
                    image.onload = () => {
                        ctx.drawImage(
                            image,
                            r.left - refLeft,
                            r.top  - refTop,
                            svgW, svgH
                        );
                        URL.revokeObjectURL(url);
                        res();
                    };
                    image.onerror = () => { URL.revokeObjectURL(url); res(); };
                    image.src = url;
                });
            }

            // ── 3. Légende (html2canvas uniquement sur cet élément statique) ─────
            const legendElement = document.getElementById('map-legend');
            if (legendElement && !this.isLegendCollapsed) {
                const html2canvas = (await import('html2canvas')).default;
                const legendCanvas = await html2canvas(legendElement, {
                    useCORS: true, allowTaint: true, logging: false,
                    scale, backgroundColor: 'white'
                });
                const lw = legendCanvas.width  / scale;
                const lh = legendCanvas.height / scale;
                ctx.drawImage(legendCanvas, width - lw - 20, height - lh - 20, lw, lh);
            }

            // ── 4. Téléchargement ─────────────────────────────────────────────────
            const ts = new Date().toISOString().replace(/[:.]/g, '-').substring(0, 19);
            const parts = ['export_carte'];
            if (this.selectedParameter) parts.push(this.selectedParameter.replace(/[^a-z0-9]/gi, '_'));
            if (this.carteAffichee)     parts.push(this.carteAffichee.replace(/\.(geojson|json)$/i, '').replace(/[^a-z0-9]/gi, '_'));
            parts.push(ts);

            finalCanvas.toBlob(blob => {
                if (!blob) { alert('❌ Erreur lors de la création de l\'image'); return; }
                const url  = URL.createObjectURL(blob);
                const link = document.createElement('a');
                link.href = url;
                link.download = parts.join('_') + '.png';
                document.body.appendChild(link);
                link.click();
                document.body.removeChild(link);
                URL.revokeObjectURL(url);
            }, 'image/png');

        } catch (error) {
            console.error('❌ Erreur lors de l\'export:', error);
            alert('❌ Erreur lors de l\'export. Consultez la console.');
        }
    }
}
