import { Component, OnInit, OnDestroy, ChangeDetectorRef, ViewChild } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { CadricielService } from '@cadriciel/core';
import { UserService } from '@cadriciel/core';
import { User } from '@cadriciel/core';

import { FilterService } from '../../../../shared/filter_service';
import { BackendRequestManager } from '../../../../shared/backend-request-manager';
import { BatService } from '../../../../services/bat_service';
import { BuildingApiService } from '../../../../services/building_api_service';
import { MapService } from '../../../../services/map_service';
import { MultiServiceManager } from '../../../../shared/recursive_call_manager';
import { GroupKindSelectorComponent } from '../../../../shared/group-kind-selector/group-kind-selector.component';

import { IdentityCardComponent } from '../../../../shared/identity-card/identity-card.component';
import {
  CardTemplate, CardBuildingData, AvailableCardParams
} from '../../../../shared/identity-card/identity-card-template.model';
import {
  ContexteDeFiche, FicheDataService, PARAMS_FICHE_VIDES
} from '../../../../shared/identity-card/fiche-data.service';
import { DEFAULT_CARD_TEMPLATE } from '../../../../shared/identity-card/default-template.const';

/** Enregistrement minimal d'un bâtiment (id + notes), avant assemblage en CardBuildingData. */
interface BuildingRecordLite {
  id: number;
  idSite: string;
  idBatiment: string;
  idSection: string;
  notes: Record<string, number | null>;
}

/**
 * Pourquoi les fiches de cette page ne suivent pas le gabarit du groupe.
 *
 * La *règle* vit dans `FicheDataService.gabaritDuGroupe` — un gabarit parsable
 * n'est pas un gabarit de carte —, sa formulation ici : c'est cette page qui
 * sait où l'utilisateur doit aller corriger. `absent` et `erreur` ne disent
 * rien : un groupe neuf n'a pas de gabarit, et c'est normal.
 */
const MESSAGES_GABARIT: Record<string, string> = {
  json: 'Le gabarit enregistré pour ce groupe n\'est pas un JSON valide : '
    + 'les fiches ci-dessous suivent le gabarit par défaut.',
  vide: 'Le gabarit enregistré pour ce groupe ne décrit aucun élément : '
    + 'les fiches ci-dessous suivent le gabarit par défaut. '
    + 'Corrigez-le dans Admin → Paramétrer le groupe → Carte d\'identité.',
};

@Component({
  standalone: true,
  imports: [CommonModule, FormsModule, GroupKindSelectorComponent, IdentityCardComponent],
  templateUrl: './singular_analysev2.component.html',
  styleUrls: ['./singular_analysev2.component.scss']
})
export class SingularAnalyseV2Component implements OnInit, OnDestroy {

  constructor(
    private cadriciel: CadricielService,
    private user: UserService,
    public filterService: FilterService,
    private backendRequestManager: BackendRequestManager,
    private batService: BatService,
    private buildingApiService: BuildingApiService,
    private mapService: MapService,
    private ficheData: FicheDataService,
    private cdr: ChangeDetectorRef
  ) {}

  // Carte cachée dédiée à l'export fiche par fiche : une seule fiche à la fois y est
  // rendue, exportée, puis oubliée avant de passer à la suivante — voir exportAllFiches().
  @ViewChild('exportCardRef') exportCardRef?: IdentityCardComponent;
  exportBuildingData: CardBuildingData | null = null;

  // Permet à exportAllFiches() de s'arrêter proprement si l'utilisateur quitte la page en
  // cours d'export, plutôt que de continuer à consommer du réseau pour une vue détruite.
  private destroyed = false;

  currentUser: User | undefined;

  // Template
  template: CardTemplate = DEFAULT_CARD_TEMPLATE;
  isLoadingTemplate = false;
  /** Pourquoi les fiches suivent le gabarit par défaut alors qu'un gabarit de
   *  groupe existe. Vide quand le gabarit du groupe est pris tel quel. */
  templateWarning = '';

  // Export
  isExportingFiches = false;
  fichesExportProgress = { value: 0, text: '' };

  // Paramètres dynamiques
  availableParams: AvailableCardParams = { ...PARAMS_FICHE_VIDES };
  isLoadingParameters = false;

  // Données des bâtiments
  buildingsData: CardBuildingData[] = [];
  isLoading = false;
  errorMessage = '';
  hasInheritedFilters = false;

  // Progression
  progress = { value: 0, text: '', header: 'Analyse en cours' };

  private multiServiceManager: MultiServiceManager | null = null;

  /**
   * L'identifiant du jumeau potentiel, par bâtiment réel.
   *
   * `findPotentialId()` le résout déjà une fois par bâtiment pour lire ses
   * notes et ses conseils ; on le garde pour le passer à la fiche, qui en a
   * besoin pour que le serveur puisse dire si une recommandation est
   * applicable à priori. Sans lui, la réponse est `null` — « on ne sait
   * pas » —, ce qui est juste, et que la fiche écrit en toutes lettres.
   */
  private potentialIds = new Map<number, number>();

  /** Le jumeau potentiel d'une fiche, pour le gabarit. */
  potentialIdOf(building: CardBuildingData | null): number | null {
    if (!building) { return null; }
    return this.potentialIds.get(building.id) ?? null;
  }

  // ── Cycle de vie ─────────────────────────────────────────────────────────

  ngOnInit() {
    this.filterService.with_pot = false;
    this.backendRequestManager.clean();

    this.user.getCurrentUser().subscribe({
      next: (u: any) => { this.currentUser = u.body; this.syncWithFilterService(); },
      error: () => {}
    });
  }

  ngOnDestroy() {
    this.destroyed = true;
    this.backendRequestManager.clean();
  }

  // ── Sélection groupe/kind ────────────────────────────────────────────────

  onSelectionReady(_selection: { groupId: number; kindId: number }) { this.syncWithFilterService(); }
  onGroupChanged(_id: number) { this.resetState(); this.syncWithFilterService(); }
  onKindChanged(_id: number) { this.resetState(); this.syncWithFilterService(); }
  onFiltersChanged() { this.syncWithFilterService(); }

  private resetState() {
    this.backendRequestManager.clean();
    this.buildingsData = [];
    this.availableParams = { ...PARAMS_FICHE_VIDES };
    this.templateWarning = '';
    this.potentialIds.clear();
    this.isLoading = false;
    this.isLoadingParameters = false;
    this.errorMessage = '';
    this.hasInheritedFilters = false;
    this.progress = { value: 0, text: '', header: 'Analyse en cours' };
    this.multiServiceManager = null;
  }

  syncWithFilterService() {
    this.hasInheritedFilters = this.filterService.group_id !== -1;
    if (this.filterService.kind_id !== undefined && this.filterService.kind_id !== null) {
      this.loadParameters();
      if (this.hasInheritedFilters) this.loadTemplate();
    }
  }

  // ── Chargement du template depuis l'API ──────────────────────────────────

  /**
   * Le gabarit du groupe, ou celui par défaut — et on dit pourquoi.
   *
   * La règle (« un gabarit parsable n'est pas un gabarit de carte ») vit
   * désormais dans `FicheDataService` : le rapport de parc monte les mêmes
   * fiches et doit retomber sur le même gabarit pour les mêmes raisons. Seule la
   * formulation du message reste ici, parce qu'elle renvoie à l'écran
   * d'administration de *cette* page.
   */
  private loadTemplate() {
    if (this.filterService.group_id === -1) return;
    this.isLoadingTemplate = true;
    this.templateWarning = '';

    this.ficheData.gabaritDuGroupe(this.filterService.group_id).then(lu => {
      this.template = lu.template;
      this.templateWarning = lu.raison ? (MESSAGES_GABARIT[lu.raison] ?? '') : '';
    // `finally` et non la seule branche heureuse : un indicateur de chargement
    // resté à vrai désarme « Lancer l'analyse » (`canAnalyze`) définitivement.
    }).finally(() => { this.isLoadingTemplate = false; });
  }

  // ── Paramètres dynamiques ────────────────────────────────────────────────

  private loadParameters() {
    this.isLoadingParameters = true;
    this.ficheData.parametres(this.filterService.group_id, this.filterService.kind_id)
      .then(params => { this.availableParams = params; })
      .finally(() => { this.isLoadingParameters = false; });
  }

  // ── Analyse principale ───────────────────────────────────────────────────

  async analyzeStatistics() {
    if (!this.hasInheritedFilters || this.isLoading || this.isExportingFiches) return;

    this.isLoading = true;
    this.errorMessage = '';
    this.buildingsData = [];

    const { noteParameters } = this.availableParams;
    const isAllKinds = this.filterService.kind_id === -1;

    if (noteParameters.length === 0) {
      this.errorMessage = 'Aucun paramètre de type "note" trouvé pour l\'analyse';
      this.isLoading = false;
      return;
    }

    try {
      // 0. Pour kind_id=-1 : scanner tous les kinds pour les conseils
      if (isAllKinds) {
        this.progress = { value: 0, text: 'Scan des types de données…', header: 'Chargement des conseils' };
      }
      const contexte = await this.contexteDeFiche();

      // 1. Récupérer les enregistrements bâtiments
      this.progress = { value: 0, text: 'Chargement des enregistrements...', header: 'Récupération des bâtiments' };
      const records = await this.fetchBuildingRecords(noteParameters, this.progress);

      if (records.length === 0) {
        this.errorMessage = 'Aucun bâtiment trouvé avec les filtres appliqués';
        this.isLoading = false;
        return;
      }

      // 2. Recherches en parallèle (potentiel + admin + conseils + alertes)
      this.progress = { value: 20, text: `Recherche de données pour ${records.length} bâtiments...`, header: 'Chargement des données' };

      this.buildingsData = await Promise.all(records.map(rec => this.ficheDe(rec, contexte)));
      await this.backendRequestManager.waitForAllRequestsToComplete();

      this.progress = { value: 100, text: 'Terminé', header: 'Analyse terminée' };
      setTimeout(() => { this.isLoading = false; }, 200);

    } catch (err) {
      console.error('Erreur analyse v2:', err);
      this.errorMessage = 'Erreur lors de l\'analyse';
      this.isLoading = false;
    }
  }

  /**
   * Récupère la liste légère des bâtiments correspondant aux filtres (id + notes), sans
   * charger leurs données administratives/conseils/alertes. Utilisé aussi bien par
   * l'analyse groupée que par l'export fiche par fiche.
   */
  private async fetchBuildingRecords(
    noteParameters: string[],
    progress: { value: number; text: string; header?: string } = { value: 0, text: '' }
  ): Promise<BuildingRecordLite[]> {
    const mgr = new MultiServiceManager(
      this.batService, this.buildingApiService,
      undefined as any, this.mapService,
      this.filterService, this.backendRequestManager
    );
    this.multiServiceManager = mgr;

    const paramsToFetch = ['id', 'Id Site', 'Id Batiment', 'Id Section', ...noteParameters];
    const records: BuildingRecordLite[] = [];

    await mgr.applyToSubValues(
      paramsToFetch,
      (values: any[]) => {
        if (!values?.length) return;
        const notes: Record<string, number | null> = {};
        noteParameters.forEach((p, i) => { notes[p] = values[4 + i] as number | null; });
        records.push({
          id: values[0] as number,
          idSite: String(values[1] ?? ''),
          idBatiment: String(values[2] ?? ''),
          idSection: String(values[3] ?? ''),
          notes
        });
      },
      [], [], progress, true
    );

    return records;
  }

  /**
   * Le contexte de lecture des fiches : les paramètres de la méthode, et les
   * colonnes de conseils déjà résolues.
   *
   * Découvert **une fois** par analyse ou par export, et non par bâtiment : sous
   * `kind_id = -1`, il coûte un appel de métadonnées par méthode du parc. Les
   * paramètres sont passés plutôt que relus, la page les affichant déjà.
   */
  private contexteDeFiche(): Promise<ContexteDeFiche> {
    return this.ficheData.contexte(
      this.filterService.group_id, this.filterService.kind_id,
      { params: this.availableParams });
  }

  /**
   * La fiche d'un bâtiment, et la mémorisation de son jumeau potentiel.
   *
   * L'assemblage lui-même vit dans `FicheDataService` : le rapport de parc monte
   * les mêmes fiches dans son document, et deux copies de cet assemblage
   * auraient fini par diverger sur l'une des quatre corrections que son
   * en-tête explique.
   */
  private async ficheDe(
    rec: BuildingRecordLite, contexte: ContexteDeFiche,
  ): Promise<CardBuildingData> {
    const assemblee = await this.ficheData.fiche(
      this.filterService.group_id, rec, contexte);
    if (assemblee.potentialId !== null) {
      this.potentialIds.set(rec.id, assemblee.potentialId);
    } else {
      this.potentialIds.delete(rec.id);
    }
    return assemblee.building;
  }

  // ── UI helpers ───────────────────────────────────────────────────────────

  get canAnalyze(): boolean {
    return this.hasInheritedFilters && !this.isLoading && !this.isLoadingParameters
      && !this.isLoadingTemplate && !this.isExportingFiches;
  }

  clearResults() {
    this.buildingsData = [];
    this.errorMessage = '';
  }

  getBuildingsWithPotential()    { return this.buildingsData.filter(b => b.hasPotential).length; }
  getBuildingsWithoutPotential() { return this.buildingsData.filter(b => !b.hasPotential).length; }
  getCurrentGroup()  { return this.filterService.group_id !== -1  ? `Groupe ID : ${this.filterService.group_id}`  : 'Aucun groupe sélectionné'; }
  getCurrentKind()   { return this.filterService.kind_id  !== -1  ? `Kind ID : ${this.filterService.kind_id}`     : 'Aucun kind sélectionné'; }
  getTotalFilters()  { return this.filterService.filtrePrincipal.length + this.filterService.filtreSecondaire.length; }

  // ── Export ───────────────────────────────────────────────────────────────

  get canExportFiches(): boolean {
    return this.canAnalyze && this.availableParams.noteParameters.length > 0;
  }

  async exportAllFichesHtml(): Promise<void> {
    await this.exportAllFiches('html');
  }

  async exportAllFichesPdf(): Promise<void> {
    await this.exportAllFiches('pdf');
  }

  /**
   * Exporte toutes les fiches correspondant aux filtres, une par une : chaque fiche est
   * récupérée puis rendue dans une carte cachée dédiée (#exportCardRef), exportée, puis
   * oubliée avant de passer à la suivante. Contrairement à "Lancer l'analyse", cette
   * méthode ne garde jamais plus d'une fiche en mémoire à la fois — elle fait son propre
   * travail de récupération/rendu et n'a donc besoin d'aucune analyse préalable à l'écran,
   * ce qui lui permet de passer à l'échelle sur un grand nombre de bâtiments sans
   * surcharger le navigateur.
   */
  private async exportAllFiches(format: 'html' | 'pdf'): Promise<void> {
    if (this.isExportingFiches || this.isLoading) return;
    if (!this.hasInheritedFilters) return;

    const { noteParameters } = this.availableParams;
    if (noteParameters.length === 0) {
      this.errorMessage = 'Aucun paramètre de type "note" trouvé pour l\'export';
      return;
    }
    const isAllKinds = this.filterService.kind_id === -1;

    this.isExportingFiches = true;
    this.errorMessage = '';
    this.fichesExportProgress = {
      value: 0,
      text: isAllKinds ? 'Scan des types de données…' : 'Récupération de la liste des bâtiments…'
    };
    let failedCount = 0;

    try {
      const contexte = await this.contexteDeFiche();

      this.fichesExportProgress = { value: 0, text: 'Récupération de la liste des bâtiments…' };
      const records = await this.fetchBuildingRecords(noteParameters, this.fichesExportProgress);
      if (records.length === 0) {
        this.errorMessage = 'Aucun bâtiment trouvé avec les filtres appliqués';
        return;
      }

      // Chaque fiche est récupérée, rendue puis exportée indépendamment : l'échec d'une
      // seule (ex. erreur interne html2canvas/jsPDF) ne doit pas priver l'utilisateur des
      // suivantes, et aucune fiche n'est conservée en mémoire après son export.
      for (let i = 0; i < records.length; i++) {
        // L'utilisateur a quitté la page en cours d'export : arrêter plutôt que de continuer
        // à consommer du réseau et à toucher une vue détruite.
        if (this.destroyed) break;

        const rec = records[i];
        const label = `${rec.idSite} ${rec.idBatiment}`;
        this.fichesExportProgress = {
          value: Math.round((i / records.length) * 100),
          text: `Export ${i + 1}/${records.length} (${label})…`
        };

        try {
          this.exportBuildingData = await this.ficheDe(rec, contexte);
          // Force la mise à jour synchrone de la carte cachée (création au premier tour,
          // simple changement d'@Input ensuite) avant d'aller la lire pour l'export.
          this.cdr.detectChanges();
          if (!this.exportCardRef) throw new Error('Carte d\'export introuvable');

          if (format === 'html') {
            await this.exportCardRef.exportAsHtml();
          } else {
            await this.exportCardRef.exportAsPdf();
          }
        } catch (err) {
          failedCount++;
          console.error(`Erreur lors de l'export de la fiche ${label}:`, err);
        }

        // Petite pause entre deux téléchargements : laisse le navigateur traiter chaque
        // fichier avant de déclencher le suivant (évite le blocage "téléchargements
        // multiples" de certains navigateurs).
        await new Promise(resolve => setTimeout(resolve, 400));
      }

      this.fichesExportProgress = {
        value: 100,
        text: failedCount === 0 ? 'Terminé' : `Terminé avec ${failedCount} échec(s)`
      };
      if (failedCount > 0) {
        this.errorMessage = `${failedCount} fiche(s) sur ${records.length} n'ont pas pu être exportées.`;
      }
    } catch (err) {
      console.error('Erreur lors de l\'export des fiches:', err);
      this.errorMessage = 'Erreur lors de l\'export des fiches.';
    } finally {
      // Composant détruit (page quittée en cours d'export) : plus rien à mettre à jour.
      if (!this.destroyed) {
        // Oublie la dernière fiche rendue : détruit la carte cachée et libère ses graphiques.
        // Ne doit jamais empêcher la réinitialisation des indicateurs ci-dessous.
        this.exportBuildingData = null;
        try {
          this.cdr.detectChanges();
        } catch (err) {
          console.error('Erreur lors de la fermeture de la carte d\'export:', err);
        }
        setTimeout(() => {
          this.isExportingFiches = false;
          this.fichesExportProgress = { value: 0, text: '' };
        }, 500);
      }
    }
  }
}
