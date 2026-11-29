import { Component, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { firstValueFrom } from 'rxjs';
import { BatService } from '../../../../services/bat_service';
import { FilterService } from '../../../../shared/filter_service';
import { BuildingApiService } from '../../../../services/building_api_service';
import { MapService } from '../../../../services/map_service';
import { BackendRequestManager } from '../../../../shared/backend-request-manager';
import {
  EnrichmentService,
  EnrichmentScenario,
  EnrichmentReport,
} from '../../../../services/enrichment_service';
import { MultiServiceManager } from '../../../../shared/recursive_call_manager';
import { GroupKindSelectorComponent } from '../../../../shared/group-kind-selector/group-kind-selector.component';
import { messageErreurIa } from '../../../../shared/albert/albert-erreurs';
import { AlbertIndisponibleComponent } from '../../../../shared/albert/albert-indisponible.component';
import { RolesService } from '../../../../services/roles_service';
import {
  AlbertService,
  AlbertPdfTriplet,
  AlbertBenchReport,
  AlbertBenchTaux,
  AlbertBuildingMatch,
  AlbertChampCompare,
  AlbertDocumentResult,
  AlbertNiveau,
  AlbertProvenance,
  AlbertRapportImport,
  AlbertRejectedValue,
} from '../../../../services/albert_service';

interface ColumnInfo {
  name: string;
  type: string;
}

interface TripletSelectorState {
  site: string;
  bat: string;
  sect: string;
  availableBats: string[];
  availableSects: string[];
  siteOptionsVisible: boolean;
  batOptionsVisible: boolean;
  sectOptionsVisible: boolean;
  batsLoading: boolean;
  sectsLoading: boolean;
}

/**
 * Une entrée de résultat = UN enregistrement, pas un fichier.
 *
 * Un document qui parle de plusieurs bâtiments produit plusieurs entrées, qui
 * partagent le même `file`. C'est ce qui permet de réutiliser tel quel le
 * sélecteur de triplet et la boucle d'application : chaque bâtiment a son
 * triplet, ses valeurs et son bouton, comme s'il avait été déposé seul.
 */
interface AlbertSelectionChamp {
  actif: boolean;
  valeur: string;
}

/** Une valeur prête à être écrite, confrontée à celle qui occupe déjà le champ. */
interface AlbertEcriture {
  champ: AlbertChampCompare;
  valeur: string;
  actuelle: string;
  /** Une autre valeur est déjà en place : l'écrire la ferait disparaître. */
  remplace: boolean;
}

/** Ce qui sera écrit sur un bâtiment, établi avant toute écriture. */
interface AlbertPlanEcriture {
  result: AlbertFileResult;
  batId: number;
  libelle: string;
  ecritures: AlbertEcriture[];
}

/** Deux écritures d'un même nombre (« 12 », « 12,0 ») ne sont pas un changement. */
function memeValeur(a: string, b: string): boolean {
  if (a === b) return true;
  if (a === '' || b === '') return false;
  const nombreA = Number(a.replace(',', '.'));
  const nombreB = Number(b.replace(',', '.'));
  return Number.isFinite(nombreA) && Number.isFinite(nombreB) && nombreA === nombreB;
}

interface AlbertFileResult {
  file: File;
  status: 'pending' | 'processing' | 'done' | 'error';
  /** Rang de l'enregistrement dans le document (1-based), `null` s'il est seul. */
  recordIndex: number | null;
  /** Pages du document d'origine dont cet enregistrement provient. */
  pages: number[];
  /** Ce qui désigne le bâtiment dans le document, quand le découpage l'a vu. */
  intitule: string;
  triplets: AlbertPdfTriplet[];
  values: { [key: string]: string };
  /** Par champ retenu : citation, page et libellé du document. */
  provenance: { [key: string]: AlbertProvenance };
  /** Valeurs proposées mais non vérifiables, avec leur motif. */
  rejected: AlbertRejectedValue[];
  /** Comparaison des modèles, champ par champ. */
  comparaison: AlbertChampCompare[];
  /** Ce qui sera réellement appliqué, champ par champ. */
  selection: { [champ: string]: AlbertSelectionChamp };
  match: AlbertBuildingMatch | null;
  triplet: TripletSelectorState;
  error?: string;
  message?: string;
  /** D'où vient le texte : OCR facturé à la page, ou conversion locale. */
  sourceFormat?: 'ocr' | 'xlsx' | 'docx';
  /**
   * Ce que la conversion a sacrifié. **Affiché** : une feuille tronquée ou
   * ignorée qu'on ne montre pas se lit comme une absence de données, et
   * l'utilisateur chercherait pourquoi « le classeur ne dit rien ».
   */
  conversionAvertissements: string[];
}

function emptyTripletSelectorState(): TripletSelectorState {
  return {
    site: '', bat: '', sect: '',
    availableBats: [], availableSects: [],
    siteOptionsVisible: false, batOptionsVisible: false, sectOptionsVisible: false,
    batsLoading: false, sectsLoading: false,
  };
}

@Component({
  selector: 'app-api-column-mapper',
  standalone: true,
  imports: [CommonModule, FormsModule, GroupKindSelectorComponent, AlbertIndisponibleComponent],
  templateUrl: './api-column-mapper.component.html',
  styleUrls: ['./api-column-mapper.component.scss']
})
export class ApiColumnMapperComponent implements OnInit {

        // Progression du recalcul. L'enrichissement, lui, est orchestré côté
        // serveur depuis /v1/enrichmentrun : il n'y a plus de boucle d'appels
        // à suivre depuis le navigateur, donc plus de barre à alimenter.
        isProcessing: boolean = false;

        // Recalcul des calculs
        isRecalculating: boolean = false;
        recalculationProgress: { value: number; text: string; header: string } = { value: 0, text: '', header: '' };
        recalculationResult: {
          success: number;
          errors: number;
          total: number;
          errorDetails: string[];
        } | null = null;

  columns: ColumnInfo[] = [];
  groupId: number = 0;
  siteId: string = '';

  availableSites: {id: string, establishment: string, city: string}[] = [];
  selectedSiteId: string = '';

  // Enrichissement depuis les référentiels publics. Les quatre API ne sont
  // plus exposées une par une : deux parcours, aucune configuration.
  enrichmentAvecPrefill: boolean = false;
  enrichmentRunning: boolean = false;
  enrichmentReport: EnrichmentReport | null = null;
  enrichmentError: string | null = null;

  numBuildings: number = 0;

  multiServiceManager: MultiServiceManager;

  // Traitement automatisé de PDF (Albert OCR, API d'inférence de la DINUM).
  albertAllowSegmentation: boolean = true;
  albertFiles: File[] = [];
  /** Fichiers écartés au dépôt : ils ne doivent pas disparaître sans explication. */
  albertFichiersRefuses: string[] = [];
  albertResults: AlbertFileResult[] = [];
  albertProcessing: boolean = false;
  albertDragActive: boolean = false;
  albertApplying: boolean = false;
  albertApplyResult: { success: number; errors: number; details: string[] } | null = null;
  albertImportId: string = '';
  albertRapport: AlbertRapportImport | null = null;
  albertRapportErreur: string | null = null;
  albertRapportTelechargement: boolean = false;

  constructor(
    private batService: BatService,
    public filterService: FilterService,
    private buildingApiService: BuildingApiService,
    private mapService: MapService,
    private backendRequestManager: BackendRequestManager,
    private enrichmentService: EnrichmentService,
    private albertService: AlbertService,
    public rolesService: RolesService
  ) {
    this.multiServiceManager = new MultiServiceManager(
      this.batService,
      this.buildingApiService,
      null, // ConsumptionService supprimé (module performances réelles)
      this.mapService,
      this.filterService,
      this.backendRequestManager
    );
  }

  /**
   * Appelé quand la sélection groupe/kind est prête (chargement initial)
   */
  onSelectionReady(selection: {groupId: number, kindId: number}): void {
    console.log('✅ Sélection groupe/kind prête:', selection);
    this.loadData();
  }

  /**
   * Appelé quand l'utilisateur change le groupe
   */
  onGroupChanged(groupId: number): void {
    console.log('🔄 Groupe changé:', groupId);
    this.resetState();
    this.oublierResultatsAlbert();
    this.loadData();
  }

  /**
   * Les valeurs extraites visent des bâtiments du parc analysé : les garder après
   * un changement de parc permettrait de les écrire dans un autre.
   */
  private oublierResultatsAlbert(): void {
    this.albertResults = [];
    this.albertApplyResult = null;
    this.albertImportId = '';
    this.albertRapport = null;
    this.albertRapportErreur = null;
  }

  /**
   * Appelé quand l'utilisateur change le kind
   */
  onKindChanged(kindId: number): void {
    console.log('🔄 Kind changé:', kindId);
    this.resetState();
    this.loadData();
  }

  onFiltersChanged(): void {
    this.loadData();
  }

  /**
   * Réinitialise toutes les variables d'état du composant
   */
  private resetState(): void {
    this.backendRequestManager.clean();
    
    // Réinitialiser les sélections utilisateur
    this.enrichmentReport = null;
    this.enrichmentError = null;
    this.selectedSiteId = '';
    this.siteId = '';
    
    // Réinitialiser les états de progression
    this.isProcessing = false;
    this.enrichmentRunning = false;
    this.isRecalculating = false;
    this.recalculationProgress = { value: 0, text: '', header: '' };
    this.recalculationResult = null;
    
    // Réinitialiser les données
    this.columns = [];
    this.availableSites = [];
    this.numBuildings = 0;
    
    console.log('🧹 État du composant réinitialisé');
  }

  /**
   * Charge les données initiales
   */
  loadData(): void {
    // Fetch columns with type info
    this.batService.getValuesNames(this.filterService.kind_id, this.filterService.group_id).subscribe((data: any) => {
      if (data && data.inputs && Array.isArray(data.inputs)) {
        this.columns = data.inputs.map((input: any) => ({ name: input.name, type: input.type || '' }));
      }
    });
    // Set groupId from filterService or context
    this.groupId = this.filterService.group_id || 0;
    // Load available sites (same logic as SiteFormComponent)
    this.loadAvailableSites();
    // Charger le nombre total de bâtiments filtrés
    this.loadFilteredBuildingsCount();
  }

  ngOnInit(): void {
    // Nettoie toutes les requêtes en attente au démarrage
    this.backendRequestManager.clean();

    // Les données seront chargées via onSelectionReady()
  }

  /**
   * Charge le nombre total de bâtiments filtrés (méthode optimisée)
   */
  async loadFilteredBuildingsCount() {
    try {
      const counter = { value: 0 };
      await this.multiServiceManager.doOperation(
        async (id: number) => {
          counter.value++;
        },
        -1, // Tous les enregistrements
        { value: 0, text: '' }, // Progress (silencieux)
        false, // all
        [], // supprimfilters
        [], // suppsecfilters
        true, // waitforcurrentsrequestsbeforefetchnext
        true // waitforendofallrequests
      );
      this.numBuildings = counter.value;
    } catch (error) {
      console.error('Erreur lors du comptage des bâtiments:', error);
      this.numBuildings = 0;
    }
  }

  loadAvailableSites() {
    this.batService.getBatList(
      this.filterService.group_id,
      this.filterService.filtrePrincipal,
      this.filterService.filtreSecondaire
    ).subscribe((data: any) => {
      const buildingIds = data.batiment_ids;
      if (buildingIds && buildingIds.length > 0) {
        // Note: numBuildings est maintenant chargé par loadFilteredBuildingsCount()
        const sitePromises = buildingIds.map((buildingId: number) => {
          return new Promise<{id: string, establishment: string, city: string} | null>((resolve) => {
            this.batService.getBatValues(
              this.filterService.group_id,
              buildingId,
              ["Id Site", "Nom établissement", "Commune"]
            ).subscribe({
              next: (valuesData: any) => {
                const values = valuesData.values;
                if (values && values.length >= 3) {
                  const id = values[0]?.toString() || '';
                  const establishment = values[1]?.toString() || '';
                  const city = values[2]?.toString() || '';
                  if (id) {
                    resolve({ id, establishment, city });
                  } else {
                    resolve(null);
                  }
                } else {
                  resolve(null);
                }
              },
              error: () => resolve(null)
            });
          });
        });
        Promise.all(sitePromises).then((results) => {
          const siteMap = new Map<string, {establishment: string, city: string}>();
          results.forEach(result => {
            if (result && result.id && !siteMap.has(result.id)) {
              siteMap.set(result.id, {
                establishment: result.establishment,
                city: result.city
              });
            }
          });
          this.availableSites = Array.from(siteMap.entries()).map(([id, info]) => ({
            id,
            establishment: info.establishment,
            city: info.city
          }));

          // L'ancienne page interrogeait ici BDNB, DPE et Adresse sur le
          // premier site du groupe — trois appels externes à chaque chargement
          // de page — dans le seul but de peupler les listes déroulantes
          // « attribut de réponse ». Ces listes n'existent plus : les deux
          // parcours d'enrichissement ne demandent aucune configuration.
        });
      } else {
        this.availableSites = [];
      }
    });
  }

  // ═══════════════════════════════════════════════════════════
  // Enrichissement depuis les référentiels publics — deux portes
  // ═══════════════════════════════════════════════════════════

  /**
   * Lance un parcours d'enrichissement sur tout le groupe.
   *
   * Un seul appel, là où l'ancienne page en faisait un par bâtiment et par
   * champ : l'orchestration est côté serveur, et la réponse est un rapport.
   */
  runEnrichment(scenario: EnrichmentScenario) {
    if (this.enrichmentRunning || !this.groupId) return;
    this.enrichmentRunning = true;
    this.enrichmentError = null;
    this.enrichmentReport = null;

    this.enrichmentService.run(this.groupId, scenario, this.enrichmentAvecPrefill).subscribe({
      next: (rapport: EnrichmentReport) => {
        this.enrichmentReport = rapport;
        this.enrichmentRunning = false;
      },
      error: (err: any) => {
        this.enrichmentError = messageErreurIa(err, "Erreur lors de l'enrichissement");
        this.enrichmentRunning = false;
      }
    });
  }

  clearEnrichmentReport() {
    this.enrichmentReport = null;
    this.enrichmentError = null;
  }

  /** Rend les compteurs d'une phase lisibles : « batiments: 300, ecrits: 112 ». */
  formatCounters(compteurs: any): string {
    if (compteurs === null || compteurs === undefined) return '—';
    if (typeof compteurs !== 'object') return String(compteurs);
    const parties = Object.keys(compteurs).map(cle => {
      const valeur = compteurs[cle];
      if (Array.isArray(valeur)) return `${cle}: ${valeur.length}`;
      if (valeur !== null && typeof valeur === 'object') return `${cle}: ${this.formatCounters(valeur)}`;
      return `${cle}: ${valeur}`;
    });
    return parties.join(', ') || '—';
  }

  /**
   * Relance les calculs pour tous les bâtiments filtrés du kind_id sélectionné
   * Traite à la fois les bâtiments actuels ET leurs potentiels
   */
  async recalculateAllBuildings() {
    if (this.isRecalculating) return;

    const kindLabel = this.filterService.kind_id === -1 ? 'tous les kinds' : `kind_id ${this.filterService.kind_id}`;
    const confirmed = confirm(
      `Voulez-vous relancer tous les calculs pour ${kindLabel} ?\n` +
      `Cela va recalculer ${this.numBuildings} bâtiment(s) actuels + leurs potentiels.`
    );

    if (!confirmed) return;

    this.isRecalculating = true;
    this.recalculationResult = null;
    this.recalculationProgress = {
      value: 0,
      text: 'Initialisation du recalcul...',
      header: 'Recalcul des calculs'
    };

    let successCount = 0;
    let errorCount = 0;
    const errors: string[] = [];

    try {
      // Phase 1 : recalcul batch des bâtiments actuels (1 appel HTTP par tranche de 100)
      this.recalculationProgress.text = 'Recalcul des bâtiments actuels...';
      await this.multiServiceManager.doOperation(
        async (ids: number[]) => {
          return new Promise<void>((resolve) => {
            this.batService.recalculateBuilding(this.filterService.group_id, ids, this.filterService.kind_id).subscribe({
              next: (result) => {
                if (result.status === 'success') {
                  successCount += ids.length;
                } else {
                  errorCount += ids.length;
                  errors.push(`Batch [${ids.join(',')}]: ${result.message || 'Échec du recalcul'}`);
                }
                resolve();
              },
              error: (err: any) => {
                errorCount += ids.length;
                errors.push(`Batch [${ids.join(',')}]: ${err.message || 'Erreur lors du recalcul'}`);
                resolve();
              }
            });
          });
        },
        -1, this.recalculationProgress, false, [], [], false, false, true
      );

      // Phase 2 : collecte des potentiels en parallèle par batch, puis recalcul batch
      this.recalculationProgress.text = 'Recalcul des bâtiments potentiels...';
      this.recalculationProgress.value = 0;

      await this.multiServiceManager.doOperation(
        async (ids: number[]) => {
          // Résolution des IDs potentiels en parallèle pour tout le batch
          const potentialIds: number[] = [];
          await Promise.all(ids.map(buildingId => new Promise<void>((resolve) => {
            this.batService.getBatValues(this.filterService.group_id, buildingId, ['Id Site', 'Id Batiment', 'Id Section']).subscribe({
              next: (res: { values: (string|number|boolean|null)[] }) => {
                const [idSite, idBat, idSect] = res.values;
                const potFilters: { filter_name: string; filter_value: string[]; filter_type: string }[] = [];
                if (idSite) potFilters.push({ filter_name: 'Id Site', filter_value: [String(idSite) + '_POT'], filter_type: 'search' });
                if (idBat)  potFilters.push({ filter_name: 'Id Batiment', filter_value: [String(idBat) + '_POT'], filter_type: 'search' });
                if (idSect) potFilters.push({ filter_name: 'Id Section', filter_value: [String(idSect) + '_POT'], filter_type: 'search' });
                if (potFilters.length === 0) { resolve(); return; }
                this.batService.getBatList(this.filterService.group_id, potFilters, []).subscribe({
                  next: (listResult: any) => {
                    if (listResult.batiment_ids?.length) potentialIds.push(listResult.batiment_ids[0]);
                    resolve();
                  },
                  error: () => resolve()
                });
              },
              error: () => resolve()
            });
          })));

          if (potentialIds.length === 0) return;

          // Recalcul de tous les potentiels du batch en un seul appel
          return new Promise<void>((resolve) => {
            this.batService.recalculateBuilding(this.filterService.group_id, potentialIds, this.filterService.kind_id).subscribe({
              next: (result) => {
                if (result.status === 'success') {
                  successCount += potentialIds.length;
                } else {
                  errorCount += potentialIds.length;
                  errors.push(`Batch potentiels [${potentialIds.join(',')}]: ${result.message || 'Échec du recalcul'}`);
                }
                resolve();
              },
              error: (err: any) => {
                errorCount += potentialIds.length;
                errors.push(`Batch potentiels: ${err.message || 'Erreur lors du recalcul'}`);
                resolve();
              }
            });
          });
        },
        -1, this.recalculationProgress, false, [], [], false, false, true
      );

      this.recalculationResult = {
        success: successCount,
        errors: errorCount,
        total: successCount + errorCount,
        errorDetails: errors.slice(0, 10) // Limite à 10 erreurs pour l'affichage
      };

      // Afficher un message récapitulatif
      let message = `✅ Recalcul terminé !\n\n`;
      message += `📊 Résultats:\n`;
      message += `• ${successCount} succès\n`;
      message += `• ${errorCount} échec(s)\n`;
      message += `• Total: ${successCount + errorCount} bâtiment(s) traité(s)\n`;

      if (errorCount > 0 && errors.length > 0) {
        message += `\n❌ Premières erreurs:\n`;
        errors.slice(0, 5).forEach((error, index) => {
          message += `${index + 1}. ${error}\n`;
        });
        if (errors.length > 5) {
          message += `... et ${errors.length - 5} autre(s) erreur(s)\n`;
        }
      }

      alert(message);

      // Log complet dans la console si erreurs
      if (errorCount > 0) {
        console.warn('Détails complets des erreurs de recalcul:', errors);
      }

    } catch (error) {
      console.error('Erreur lors du recalcul global:', error);
      alert('❌ Erreur lors du recalcul des bâtiments.');
    } finally {
      this.isRecalculating = false;
      this.recalculationProgress.text = 'Recalcul terminé';
    }
  }

  /**
   * Réinitialise les résultats du recalcul
   */
  clearRecalculationResult() {
    this.recalculationResult = null;
  }

  // ═══════════════════════════════════════════════════════════
  // Traitement automatisé de documents (Albert)
  // ═══════════════════════════════════════════════════════════

  /**
   * Formats acceptés au dépôt. Doit rester aligné sur le portier du backend
   * (`documents/bureautique.refus_de_format`) : un fichier accepté ici et
   * refusé là-bas se présenterait comme une panne, alors que c'est un refus.
   *
   * Les `.doc` et `.xls` ne sont PAS dans la liste : ils sont refusés côté
   * serveur avec la conduite à tenir (« réenregistrer en .docx »), et ce
   * message vaut mieux qu'un fichier qui disparaît du dépôt sans explication.
   */
  readonly albertAcceptedExtensions = ['.pdf', '.png', '.jpg', '.jpeg', '.xlsx', '.xlsm', '.docx'];

  get albertAcceptAttribute(): string {
    return this.albertAcceptedExtensions.join(',');
  }

  private addAlbertFiles(fileList: FileList | File[] | null): void {
    if (!fileList) return;
    const fichiers = Array.from(fileList);
    const incoming = fichiers.filter(
      f => this.albertAcceptedExtensions.some(ext => f.name.toLowerCase().endsWith(ext)),
    );
    this.albertFichiersRefuses = fichiers.filter(f => !incoming.includes(f)).map(f => f.name);
    const existingKeys = new Set(this.albertFiles.map(f => `${f.name}_${f.size}`));
    for (const file of incoming) {
      const key = `${file.name}_${file.size}`;
      if (!existingKeys.has(key)) {
        this.albertFiles.push(file);
        existingKeys.add(key);
      }
    }
  }

  onAlbertFilesSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.addAlbertFiles(input.files);
    input.value = '';
  }

  onAlbertDragOver(event: DragEvent): void {
    event.preventDefault();
    this.albertDragActive = true;
  }

  onAlbertDragLeave(event: DragEvent): void {
    event.preventDefault();
    this.albertDragActive = false;
  }

  onAlbertDrop(event: DragEvent): void {
    event.preventDefault();
    this.albertDragActive = false;
    this.addAlbertFiles(event.dataTransfer?.files || null);
  }

  removeAlbertFile(index: number): void {
    this.albertFiles.splice(index, 1);
  }

  formatFileSize(bytes: number): string {
    if (bytes < 1024) return `${bytes} o`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} Ko`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} Mo`;
  }

  getMatchStrategyLabel(strategy: AlbertBuildingMatch['strategy'] | undefined): string {
    switch (strategy) {
      case 'triplet': return 'Id Site + Id Batiment + Id Section';
      case 'site_batiment': return 'Id Site + Id Batiment';
      case 'batiment_section': return 'Id Batiment + Id Section';
      case 'batiment': return 'Id Batiment';
      case 'section': return 'Id Section';
      case 'site_nom': return 'Id Site + nom';
      case 'site_adresse': return 'Id Site + adresse';
      case 'site': return 'Id Site';
      case 'nom_adresse_commune': return 'nom + adresse + commune';
      case 'nom_commune': return 'nom + commune';
      case 'adresse_commune': return 'adresse + commune';
      case 'nom_adresse': return 'nom + adresse';
      case 'nom': return 'nom';
      case 'adresse': return 'adresse';
      default: return '';
    }
  }

  get hasDoneAlbertResults(): boolean {
    return this.albertResults.some(r => r.status === 'done');
  }

  /** Libellé d'un enregistrement dans un document qui en contient plusieurs. */
  albertRecordLabel(result: AlbertFileResult): string {
    if (!result.recordIndex) return '';
    const pages = result.pages?.length
      ? ` (page${result.pages.length > 1 ? 's' : ''} ${result.pages[0]}${result.pages.length > 1 ? '–' + result.pages[result.pages.length - 1] : ''})`
      : '';
    const intitule = result.intitule ? ` — ${result.intitule}` : '';
    return ` · enregistrement ${result.recordIndex}${pages}${intitule}`;
  }

  private emptyAlbertResult(file: File): AlbertFileResult {
    return {
      file,
      status: 'pending',
      recordIndex: null,
      pages: [],
      intitule: '',
      triplets: [],
      values: {},
      provenance: {},
      rejected: [],
      comparaison: [],
      selection: {},
      match: null,
      triplet: emptyTripletSelectorState(),
      conversionAvertissements: [],
    };
  }

  /** Seuls les niveaux `fiable` et `concordant` sont cochés d'office. */
  private selectionInitiale(champs: AlbertChampCompare[]): { [champ: string]: AlbertSelectionChamp } {
    const selection: { [champ: string]: AlbertSelectionChamp } = {};
    for (const c of champs) {
      selection[c.champ] = {
        actif: c.niveau === 'fiable' || c.niveau === 'concordant',
        valeur: c.valeur ?? '',
      };
    }
    return selection;
  }

  selectionDe(result: AlbertFileResult, champ: string): AlbertSelectionChamp {
    let selection = result.selection[champ];
    if (!selection) {
      selection = { actif: false, valeur: '' };
      result.selection[champ] = selection;
    }
    return selection;
  }

  /** Choisir une valeur vaut décision de l'appliquer ; revenir à « Choisir » l'annule. */
  choisirValeur(result: AlbertFileResult, champ: string, valeur: string): void {
    const selection = this.selectionDe(result, champ);
    selection.valeur = valeur;
    selection.actif = valeur !== '';
  }

  classeChoisie(result: AlbertFileResult, champ: AlbertChampCompare) {
    const valeur = this.selectionDe(result, champ.champ).valeur;
    return champ.classes.find(c => c.valeur === valeur) ?? champ.classes[0];
  }

  albertNiveauLabel(niveau: AlbertNiveau): string {
    switch (niveau) {
      case 'fiable': return 'Fiable';
      case 'concordant': return 'Concordant';
      case 'a_relire': return 'À relire';
      case 'conflit': return 'En conflit';
    }
  }

  albertStatutRapportLabel(statut: 'ok' | 'partiel' | 'erreur'): string {
    switch (statut) {
      case 'ok': return 'Traité';
      case 'partiel': return 'Partiel';
      case 'erreur': return 'Erreur';
    }
  }

  albertErreursModele(erreurs: { [code: string]: number }): string {
    return Object.entries(erreurs).map(([code, nombre]) => `${code} × ${nombre}`).join(', ') || '—';
  }

  /** Fichiers en échec avant d'atteindre le serveur d'extraction, donc absents du rapport. */
  get albertFichiersHorsRapport(): string[] {
    const connus = new Set((this.albertRapport?.par_fichier || []).map(f => f.fichier));
    const noms = this.albertResults
      .filter(r => r.status === 'error' && !connus.has(r.file.name))
      .map(r => r.file.name);
    return [...new Set(noms)];
  }

  private nouvelIdImport(): string {
    const octets = crypto.getRandomValues(new Uint8Array(16));
    return Array.from(octets, o => o.toString(16).padStart(2, '0')).join('');
  }

  private async chargerRapportImport(): Promise<void> {
    try {
      this.albertRapport = await this.albertService.getImportReport(this.albertImportId, this.groupId);
    } catch (err: any) {
      this.albertRapportErreur = messageErreurIa(err, 'Rapport indisponible');
    }
  }

  async telechargerRapportImport(): Promise<void> {
    if (this.albertRapportTelechargement || !this.albertImportId) return;
    this.albertRapportTelechargement = true;
    this.albertRapportErreur = null;
    try {
      const blob = await this.albertService.downloadImportReport(this.albertImportId, this.groupId);
      const url = URL.createObjectURL(blob);
      const lien = document.createElement('a');
      lien.href = url;
      lien.download = 'rapport_import_albert.xlsx';
      lien.click();
      URL.revokeObjectURL(url);
    } catch (err: any) {
      this.albertRapportErreur = err?.message || 'Téléchargement du rapport impossible';
    } finally {
      this.albertRapportTelechargement = false;
    }
  }

  // ═══════════════════════════════════════════════════════════
  // Banc d'essai : plusieurs modèles sur le même document
  // ═══════════════════════════════════════════════════════════

  benchRunning: boolean = false;
  benchReport: AlbertBenchReport | null = null;
  benchError: string | null = null;
  /** Vide : les trois premiers modèles du catalogue, ordre déterministe. */
  benchModeles: string = '';
  benchMaxParts: number = 3;

  /**
   * Compare les modèles sur le **premier** fichier déposé.
   *
   * Un seul fichier, et c'est volontaire : le coût est de « enregistrements ×
   * modèles » extractions, et lancer le banc sur vingt fichiers d'un clic
   * serait une dépense qu'on ne mesure plus. Le banc sert à choisir un modèle,
   * pas à traiter un parc.
   */
  async runBench(): Promise<void> {
    if (this.benchRunning || this.albertFiles.length === 0 || !this.groupId) return;

    this.benchRunning = true;
    this.benchError = null;
    this.benchReport = null;
    try {
      const modeles = this.benchModeles
        .split(',')
        .map(m => m.trim())
        .filter(m => m.length > 0);
      this.benchReport = await this.albertService.benchDocument(this.groupId, this.albertFiles[0], {
        modeles,
        maxParts: this.benchMaxParts,
        allowSegmentation: this.albertAllowSegmentation,
      });
    } catch (err: any) {
      this.benchError = messageErreurIa(err, 'Erreur lors de la comparaison des modèles');
    } finally {
      this.benchRunning = false;
    }
  }

  clearBenchReport(): void {
    this.benchReport = null;
    this.benchError = null;
  }

  /** Taux en pourcentage. `null` reste `—` : « pas de mesure » n'est pas « 0 % ». */
  pourcent(taux: number | null | undefined): string {
    if (taux === null || taux === undefined) return '—';
    return `${Math.round(taux * 1000) / 10} %`;
  }

  benchAccordLabel(accord: string): string {
    switch (accord) {
      case 'unanime': return 'Unanime';
      case 'concordant': return "D'accord (abstention d'un modèle)";
      case 'majoritaire': return 'Majorité';
      case 'partage': return 'Partagé';
      case 'unique': return 'Un seul modèle';
      default: return accord;
    }
  }

  /** Les modèles qui ont répondu — l'ordre des colonnes des tableaux de taux. */
  get benchModelesActifs(): string[] {
    return (this.benchReport?.modeles || []).filter(m => m.repondu).map(m => m.modele);
  }

  /**
   * Taux de remplissage d'un enregistrement, toutes mesures confondues.
   *
   * Les tableaux d'incohérences et de taux sont rendus en parallèle, indexés
   * par le même rang : un enregistrement sans ligne de taux rend `undefined`,
   * que `pourcent` affiche « — ».
   */
  benchRemplissageEnregistrement(index: number): AlbertBenchTaux | undefined {
    return this.benchReport?.remplissage.par_enregistrement[index];
  }

  /**
   * Taux d'un enregistrement pour un modèle donné.
   *
   * Écrit ici et non dans le gabarit : une chaîne optionnelle suivie d'un
   * accès indexé — `par_enregistrement[i]?.par_modele[m]` — n'est pas tenue
   * pour protégée par le vérificateur de types des gabarits, qui la refuse.
   */
  benchTauxEnregistrement(index: number, modele: string): number | null | undefined {
    const taux = this.benchRemplissageEnregistrement(index);
    return taux ? taux.par_modele[modele] : undefined;
  }

  /** Comment le texte a été obtenu, en une phrase pour l'utilisateur. */
  albertSourceLabel(result: AlbertFileResult): string {
    switch (result.sourceFormat) {
      case 'xlsx':
        return 'Classeur lu sur le serveur, sans OCR';
      case 'docx':
        return 'Document Word lu sur le serveur, sans OCR';
      case 'ocr':
        return 'OCR Albert (facturé à la page)';
      default:
        return '';
    }
  }

  /**
   * Met un code d'avertissement de conversion en français.
   *
   * Le backend rend des codes, jamais des phrases — c'est la règle du dépôt :
   * la mise en mots appartient à la couche qui affiche.
   */
  albertAvertissementLabel(code: string): string {
    const [nom, valeur] = code.split(':');
    switch (nom) {
      case 'FEUILLE_TRONQUEE':
        return `La feuille « ${valeur} » est trop grande : seules ses premières lignes ont été lues.`;
      case 'FEUILLES_IGNOREES':
        return `${valeur} feuille(s) au-delà de la limite n'ont pas été lues.`;
      case 'CLASSEUR_SANS_VALEURS_CALCULEES':
        return "Ce classeur ne contient que des formules, sans valeur calculée : il n'a jamais été "
          + 'ouvert par un tableur. Ouvrez-le, enregistrez-le, puis redéposez-le.';
      default:
        return code;
    }
  }

  /**
   * Lance le traitement Albert fichier par fichier (séquentiel), en alimentant
   * progressivement la zone de résultats.
   *
   * Un document qui parle de plusieurs bâtiments produit plusieurs entrées : la
   * ligne « en cours » du fichier est remplacée par une entrée par
   * enregistrement, chacune avec son triplet et ses valeurs.
   */
  async runAlbertProcessing(): Promise<void> {
    if (this.albertProcessing || this.albertFiles.length === 0) return;

    this.albertApplyResult = null;
    this.albertResults = [];
    this.albertProcessing = true;
    this.albertImportId = this.nouvelIdImport();
    this.albertRapport = null;
    this.albertRapportErreur = null;

    for (const file of this.albertFiles) {
      const enCours = this.emptyAlbertResult(file);
      enCours.status = 'processing';
      this.albertResults = [...this.albertResults, enCours];

      try {
        const res = await this.albertService.processDocument(
          this.groupId, file, this.albertAllowSegmentation, this.albertImportId,
        );
        const produits = this.expandAlbertRecords(file, res);
        this.albertResults = [...this.albertResults.filter(r => r !== enCours), ...produits];
      } catch (err: any) {
        enCours.status = 'error';
        enCours.error = messageErreurIa(err, 'Erreur lors du traitement Albert');
      }
    }

    await this.chargerRapportImport();
    this.albertProcessing = false;
  }

  /**
   * Éclate la réponse du backend en une entrée par enregistrement.
   *
   * On lit toujours `records`, jamais les champs plats : ces derniers ne sont
   * remplis que lorsqu'il n'y a qu'un enregistrement, et s'en servir dans le
   * cas contraire attribuerait à un bâtiment les valeurs de tous les autres.
   */
  private expandAlbertRecords(file: File, res: AlbertDocumentResult): AlbertFileResult[] {
    const records = res.records || [];

    if (records.length === 0) {
      const vide = this.emptyAlbertResult(file);
      vide.status = 'done';
      vide.rejected = res.rejected || [];
      vide.message = res.message;
      vide.sourceFormat = res.source_format;
      vide.conversionAvertissements = res.conversion_avertissements || [];
      return [vide];
    }

    return records.map(rec => {
      const comparaison = rec.comparaison || [];
      const entree: AlbertFileResult = {
        file,
        status: rec.statut === 'erreur' ? 'error' : 'done',
        error: rec.erreur,
        comparaison,
        selection: this.selectionInitiale(comparaison),
        recordIndex: res.multi_record ? rec.index + 1 : null,
        pages: rec.pages || [],
        intitule: rec.intitule || '',
        triplets: rec.triplets || [],
        values: rec.values || {},
        provenance: rec.provenance || {},
        rejected: rec.rejected || [],
        match: rec.match || null,
        triplet: emptyTripletSelectorState(),
        // Le plafond ALBERT_MAX_RECORDS n'est signalé qu'une fois, sur la
        // première entrée : le répéter sur vingt cartes le rendrait invisible.
        message: rec.index === 0 ? res.message : undefined,
        sourceFormat: res.source_format,
        // Les avertissements de conversion portent sur le FICHIER, pas sur un
        // enregistrement : ils ne sont donc affichés qu'une fois, comme le
        // message de plafond.
        conversionAvertissements: rec.index === 0 ? (res.conversion_avertissements || []) : [],
      };
      this.initTripletSelector(entree);
      return entree;
    });
  }

  /**
   * Pré-remplit les 3 champs Id Site/Batiment/Section à partir du bâtiment auto-résolu
   * par le backend (`match`) ou, à défaut, du triplet brut extrait par Albert — mais
   * laisse toujours l'utilisateur les corriger avant application (voir applyAlbertResults).
   */
  private initTripletSelector(result: AlbertFileResult): void {
    const adminValues = result.match?.admin_values;
    const rawTriplet = result.triplets[0];
    const site = adminValues?.['Id_Site'] || rawTriplet?.id_site || '';
    const bat = adminValues?.['Id_Batiment'] || rawTriplet?.id_batiment || '';
    const sect = adminValues?.['Id_Section'] || rawTriplet?.id_section || '';

    result.triplet.site = site;
    result.triplet.bat = bat;
    result.triplet.sect = sect;

    if (site) {
      this.loadTripletBats(result);
    }
    if (site && bat) {
      this.loadTripletSects(result);
    }
  }

  private loadTripletBats(result: AlbertFileResult): void {
    const t = result.triplet;
    t.batsLoading = true;
    t.availableBats = [];
    const seen = new Set<string>();
    this.multiServiceManager.displayBatIds(t.site, (id) => {
      if (id && !seen.has(id)) { seen.add(id); t.availableBats.push(id); }
    }).finally(() => { t.batsLoading = false; });
  }

  private loadTripletSects(result: AlbertFileResult): void {
    const t = result.triplet;
    t.sectsLoading = true;
    t.availableSects = [];
    const seen = new Set<string>();
    this.multiServiceManager.displaySectionIds(t.site, t.bat, (id) => {
      if (id && !seen.has(id)) { seen.add(id); t.availableSects.push(id); }
    }).finally(() => { t.sectsLoading = false; });
  }

  getFilteredTripletSites(result: AlbertFileResult): { id: string; establishment: string; city: string }[] {
    const q = (result.triplet.site || '').toLowerCase();
    if (!q) return this.availableSites;
    return this.availableSites.filter(s =>
      s.id.toLowerCase().includes(q) || s.establishment.toLowerCase().includes(q) || s.city.toLowerCase().includes(q)
    );
  }

  getFilteredTripletBats(result: AlbertFileResult): string[] {
    const q = (result.triplet.bat || '').toLowerCase();
    if (!q) return result.triplet.availableBats;
    return result.triplet.availableBats.filter(b => b.toLowerCase().includes(q));
  }

  getFilteredTripletSects(result: AlbertFileResult): string[] {
    const q = (result.triplet.sect || '').toLowerCase();
    if (!q) return result.triplet.availableSects;
    return result.triplet.availableSects.filter(s => s.toLowerCase().includes(q));
  }

  onTripletSiteFocus(result: AlbertFileResult): void {
    result.triplet.siteOptionsVisible = true;
  }

  onTripletSiteBlur(result: AlbertFileResult): void {
    setTimeout(() => { result.triplet.siteOptionsVisible = false; }, 150);
    if (result.triplet.site) this.loadTripletBats(result);
  }

  selectTripletSite(result: AlbertFileResult, site: { id: string }): void {
    result.triplet.site = site.id;
    result.triplet.siteOptionsVisible = false;
    result.triplet.bat = '';
    result.triplet.sect = '';
    result.triplet.availableSects = [];
    this.loadTripletBats(result);
  }

  onTripletBatFocus(result: AlbertFileResult): void {
    result.triplet.batOptionsVisible = true;
  }

  onTripletBatBlur(result: AlbertFileResult): void {
    setTimeout(() => { result.triplet.batOptionsVisible = false; }, 150);
    if (result.triplet.site && result.triplet.bat) this.loadTripletSects(result);
  }

  selectTripletBat(result: AlbertFileResult, bat: string): void {
    result.triplet.bat = bat;
    result.triplet.batOptionsVisible = false;
    result.triplet.sect = '';
    this.loadTripletSects(result);
  }

  onTripletSectFocus(result: AlbertFileResult): void {
    result.triplet.sectOptionsVisible = true;
  }

  onTripletSectBlur(result: AlbertFileResult): void {
    setTimeout(() => { result.triplet.sectOptionsVisible = false; }, 150);
  }

  selectTripletSect(result: AlbertFileResult, sect: string): void {
    result.triplet.sect = sect;
    result.triplet.sectOptionsVisible = false;
  }

  isTripletComplete(result: AlbertFileResult): boolean {
    return !!(result.triplet.site && result.triplet.bat && result.triplet.sect);
  }

  /**
   * Résout le bâtiment dont le triplet est **exactement** celui demandé.
   *
   * La recherche du serveur procède par sous-chaîne : « A1 » y trouve aussi « A12 ».
   * Si seul « A12 » existe, elle rend un résultat unique, mais c'est le mauvais
   * bâtiment. Chaque candidat est donc relu et comparé.
   */
  private async resolveBatIdForTriplet(groupId: number, site: string, bat: string, sect: string): Promise<number[]> {
    const result = await firstValueFrom(this.batService.getBatList(groupId, [
      { filter_name: 'Id Site', filter_value: [site], filter_type: 'search' },
      { filter_name: 'Id Batiment', filter_value: [bat], filter_type: 'search' },
      { filter_name: 'Id Section', filter_value: [sect], filter_type: 'search' },
    ], []));

    const exacts: number[] = [];
    for (const batId of result.batiment_ids || []) {
      const lu = await firstValueFrom(this.batService.getBatValues(
        groupId, batId, ['Id Site', 'Id Batiment', 'Id Section'],
      ));
      const [siteLu, batLu, sectLu] = lu.values.map(valeur => String(valeur ?? ''));
      if (siteLu === site && batLu === bat && sectLu === sect) exacts.push(batId);
    }
    return exacts;
  }

  /**
   * Établit ce qui sera écrit sur un bâtiment, sans rien écrire.
   *
   * Un champ absent du parc est écarté ici et signalé : envoyé au serveur, il serait
   * refusé et priverait le bâtiment des champs suivants.
   */
  private async planEcriture(
    groupId: number,
    result: AlbertFileResult,
    batId: number,
    champs: AlbertChampCompare[],
    libelle: string,
    details: string[],
  ): Promise<AlbertPlanEcriture> {
    const lu = await firstValueFrom(this.batService.getBatValues(groupId, batId, champs.map(c => c.champ)));
    const ecritures: AlbertEcriture[] = [];
    const horsParc: string[] = [];

    champs.forEach((champ, index) => {
      const source = lu.sources?.[index];
      if (source !== undefined && source !== 'inputs' && source !== 'defaults') {
        horsParc.push(champ.champ);
        return;
      }
      const valeur = this.selectionDe(result, champ.champ).valeur;
      // Une valeur par défaut n'a été saisie par personne : la remplacer ne perd rien.
      const actuelle = source === 'defaults' ? '' : String(lu.values[index] ?? '').trim();
      if (!memeValeur(actuelle, valeur)) {
        ecritures.push({ champ, valeur, actuelle, remplace: actuelle !== '' });
      }
    });

    if (horsParc.length > 0) {
      details.push(`${libelle} : champ(s) absent(s) de ce parc, ignoré(s) : ${horsParc.join(', ')}`);
    }
    return { result, batId, libelle, ecritures };
  }

  /** Une valeur déjà en place peut être une saisie humaine : c'est à l'utilisateur d'en décider. */
  private confirmerRemplacements(plans: AlbertPlanEcriture[]): boolean {
    const remplacements = plans.flatMap(plan =>
      plan.ecritures.filter(e => e.remplace).map(e => ({ plan, ecriture: e })),
    );
    if (remplacements.length === 0) return true;

    const lignes = remplacements.slice(0, 8).map(({ plan, ecriture }) =>
      `• ${plan.result.triplet.bat} — ${ecriture.champ.champ} : « ${ecriture.actuelle} » → « ${ecriture.valeur} »`,
    );
    if (remplacements.length > 8) lignes.push(`… et ${remplacements.length - 8} autre(s)`);
    return window.confirm(
      `${remplacements.length} valeur(s) déjà renseignée(s) seraient remplacées :\n\n${lignes.join('\n')}\n\n`
      + 'OK : les remplacer.\nAnnuler : les conserver et ne remplir que les champs vides.',
    );
  }

  /**
   * Écrit dans le parc les valeurs retenues, sur le bâtiment désigné par les 3 champs
   * Id Site/Batiment/Section (pré-remplis par Albert mais toujours modifiables et
   * obligatoires — voir initTripletSelector/isTripletComplete), puis recalcule.
   *
   * Tout est préparé avant la première écriture, pour pouvoir annoncer ce qui serait
   * remplacé. Un champ refusé n'interrompt pas les suivants, et le calcul est relancé
   * dès qu'une valeur a été écrite : sinon le parc garderait des indicateurs périmés.
   */
  async applyAlbertResults(): Promise<void> {
    if (this.albertApplying) return;
    const doneResults = this.albertResults.filter(r => r.status === 'done');
    if (doneResults.length === 0) return;

    this.albertApplying = true;
    const groupId = this.groupId;
    let success = 0;
    let errors = 0;
    const details: string[] = [];
    const plans: AlbertPlanEcriture[] = [];

    for (const result of doneResults) {
      const fieldEntries = result.comparaison.filter(c => {
        const selection = this.selectionDe(result, c.champ);
        return selection.actif && selection.valeur !== '';
      });
      if (fieldEntries.length === 0) continue;

      const libelle = `${result.file.name}${this.albertRecordLabel(result)}`;
      if (!this.isTripletComplete(result)) {
        errors++;
        details.push(`${libelle} : triplet Id Site/Batiment/Section incomplet, valeurs ignorées`);
        continue;
      }

      const { site, bat, sect } = result.triplet;
      try {
        const batIds = await this.resolveBatIdForTriplet(groupId, site, bat, sect);
        if (batIds.length !== 1) {
          errors++;
          details.push(`${libelle} : ${batIds.length} bâtiment(s) trouvé(s) pour ${site}/${bat}/${sect}, valeurs ignorées`);
          continue;
        }
        plans.push(await this.planEcriture(groupId, result, batIds[0], fieldEntries, libelle, details));
      } catch {
        errors++;
        details.push(`${libelle} : erreur lors de la recherche du bâtiment (${site}/${bat}/${sect})`);
      }
    }

    const remplacer = this.confirmerRemplacements(plans);

    for (const plan of plans) {
      const ecritures = plan.ecritures.filter(e => remplacer || !e.remplace);
      if (ecritures.length === 0) continue;

      const echecs: string[] = [];
      for (const ecriture of ecritures) {
        // La citation, la page et le libellé du document accompagnent la
        // valeur jusqu'en base. Sans eux, une valeur lue par l'IA serait
        // indiscernable d'une saisie humaine : ni masquable, ni vérifiable,
        // et protégée à tort contre tout rafraîchissement.
        const provenance = this.classeChoisie(plan.result, ecriture.champ);
        try {
          await firstValueFrom(this.batService.setValue(groupId, plan.batId, ecriture.champ.champ, ecriture.valeur, false, {
            origine: 'document',
            source: plan.result.file.name,
            libelle_source: provenance?.libelle_source ?? null,
            citation: provenance?.citation ?? null,
            page: provenance?.page ?? null,
          }));
        } catch {
          echecs.push(ecriture.champ.champ);
        }
      }

      if (echecs.length > 0) {
        details.push(`${plan.libelle} : champ(s) non écrit(s) : ${echecs.join(', ')}`);
      }
      if (echecs.length === ecritures.length) {
        errors++;
        continue;
      }
      try {
        await firstValueFrom(this.batService.recalculateBuilding(groupId, [plan.batId], -1));
        success++;
      } catch {
        errors++;
        details.push(`${plan.libelle} : valeurs écrites, mais le recalcul du bâtiment ${plan.batId} a échoué`);
      }
    }

    this.albertApplyResult = { success, errors, details: details.slice(0, 20) };
    this.albertApplying = false;
  }

  clearAlbertApplyResult(): void {
    this.albertApplyResult = null;
  }
}
