import { Component, OnInit, OnDestroy, ChangeDetectorRef, ViewChild } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { forkJoin, of } from 'rxjs';

import { UserService } from '@cadriciel/core';
import { KindService } from '../../../../services/kind_service';
import { GroupService } from '../../../../services/group_service';
import { FilterService } from '../../../../shared/filter_service';
import { BackendRequestManager } from '../../../../shared/backend-request-manager';
import { GroupKindSelectorComponent } from '../../../../shared/group-kind-selector/group-kind-selector.component';
import { DashboardPanelComponent } from '../../../../shared/dashboard/dashboard-panel.component';
import { AgentPanelComponent, PropositionPourLaPage } from '../../../../shared/agent-panel/agent-panel.component';
import { RapportPanelComponent } from '../../../../shared/rapport/rapport-panel.component';
import { RapportPret, RapportService, messageDeRapport } from '../../../../shared/rapport/rapport.service';
import { MethodeDuRapport } from '../../../../shared/rapport/rapport-rendu';
import { contexteDeLAgent } from '../../../../shared/rapport/rapport-agent';
import { RapportParc } from '../../../../shared/rapport/rapport-template.model';

import {
  DashboardTemplate, DashboardData, ParameterStats, StatisticalData,
  DistChartElement
} from '../../../../shared/dashboard/dashboard-template.model';
import { DEFAULT_DASHBOARD_TEMPLATE } from '../../../../shared/dashboard/default-dashboard-template.const';

@Component({
  standalone: true,
  imports: [
    CommonModule, FormsModule, GroupKindSelectorComponent, DashboardPanelComponent,
    RapportPanelComponent, AgentPanelComponent,
  ],
  templateUrl: './frontend_statsv2.component.html',
  styleUrls:   ['./frontend_statsv2.component.scss']
})
export class FrontendStatsV2Component implements OnInit, OnDestroy {

  constructor(
    private user:                   UserService,
    private kindService:            KindService,
    private groupService:           GroupService,
    public  filterService:          FilterService,
    private backendRequestManager:  BackendRequestManager,
    private rapportService:         RapportService,
    private cdr:                    ChangeDetectorRef,
  ) {}

  /**
   * Le panneau du tableau de bord de cette page, celui que l'export emporte.
   *
   * Une requête de vue ne traverse pas la frontière d'un composant enfant : les
   * panneaux que `<app-rapport-panel>` monte pour ses chapitres appartiennent à
   * sa vue, pas à celle-ci, et ne sont donc jamais candidats ici. C'est ce qui
   * permet d'afficher le rapport sous l'analyse sans que « Exporter en PDF »
   * emporte un chapitre du rapport à la place du tableau de bord.
   */
  @ViewChild(DashboardPanelComponent) dashboardPanel?: DashboardPanelComponent;

  /**
   * Le panneau du rapport, pour lui demander ses exports.
   *
   * Celui-là, à l'inverse des panneaux de tableau de bord qu'il monte, **est**
   * un enfant direct de cette vue : la requête l'atteint. C'est lui qui sait
   * quelles sections il porte et quels graphiques y sont dessinés ; la page ne
   * fait que déclencher.
   */
  @ViewChild(RapportPanelComponent) rapportPanel?: RapportPanelComponent;

  /** Le sélecteur, pour y lire les méthodes du parc sans les redemander. */
  @ViewChild(GroupKindSelectorComponent) selecteur?: GroupKindSelectorComponent;

  // Template de tableau de bord
  template: DashboardTemplate = DEFAULT_DASHBOARD_TEMPLATE;
  isLoadingTemplate = false;

  // Export
  isExportingHtml = false;
  isExportingPdf  = false;

  // Rapport de parc
  rapport: RapportPret | null = null;
  isProducingRapport = false;
  isExportingRapport = false;
  rapportEtape   = '';
  rapportError   = '';
  /**
   * Le plan proposé par l'assistant, appliqué mais **non enregistré**.
   *
   * Retenu entre deux productions : sans cela, un second clic sur « Produire le
   * rapport » reviendrait au plan du groupe sans un mot, et l'utilisateur
   * croirait avoir perdu la proposition. C'est aussi ce qui permet à la page de
   * dire que le document affiché ne suit pas le plan enregistré.
   */
  planPropose: RapportParc | null = null;
  /**
   * Le même plan en JSON, montré à la demande.
   *
   * C'est par là qu'une proposition **sort** de cette page : l'enregistrer
   * demande le droit d'administrer le parc, et ce droit s'exerce dans Admin →
   * Paramétrer le groupe → Rapport de parc, qui sait reprendre ce JSON. Sans ce
   * texte, l'écran dirait d'aller enregistrer un plan sans donner le moyen de
   * l'emporter.
   */
  planProposeJson = '';
  private rapportRequestId = 0;

  // Données
  dashboardData: DashboardData | null = null;

  // État
  availableParameters: string[] = [];
  parameterLabels: Record<string, string> = {};
  isLoading            = false;
  isLoadingParameters  = false;
  errorMessage         = '';
  hasInheritedFilters  = false;
  progress = { value: 0, text: '', header: 'Analyse en cours' };

  // ── Cycle de vie ─────────────────────────────────────────────────────────

  ngOnInit() {
    this.backendRequestManager.clean();
    this.user.getCurrentUser().subscribe({
      next: () => this.syncWithFilterService(),
      error: () => {}
    });
  }

  ngOnDestroy() { this.backendRequestManager.clean(); }

  // ── Sélection groupe/kind ─────────────────────────────────────────────────

  onSelectionReady(_: any) { this.syncWithFilterService(); }

  onGroupChanged(_: number) {
    this.resetState();
    this.syncWithFilterService();
  }

  onKindChanged(_: number) {
    this.resetState();
    this.syncWithFilterService();
  }

  onFiltersChanged() {
    // Même raison que dans `resetState` : la population a changé, le rapport
    // affiché ne la décrit plus.
    this.fermerRapport();
    this.syncWithFilterService();
  }

  private resetState() {
    this.backendRequestManager.clean();
    this.dashboardData       = null;
    this.availableParameters = [];
    this.parameterLabels     = {};
    this.isLoading           = false;
    this.isLoadingParameters = false;
    this.errorMessage        = '';
    this.hasInheritedFilters = false;
    this.progress = { value: 0, text: '', header: 'Analyse en cours' };
    // Un rapport porte la date et la population de l'instantané qui l'a produit :
    // le garder après un changement de parc, de méthode ou de filtre en ferait un
    // document qui décrit un autre parc que celui affiché au-dessus.
    this.fermerRapport();
  }

  syncWithFilterService() {
    this.hasInheritedFilters = this.filterService.group_id !== -1;
    if (this.filterService.kind_id !== undefined && this.filterService.kind_id !== null) {
      this.loadParameters();
      if (this.hasInheritedFilters) this.loadTemplate();
    }
  }

  // ── Chargement template ───────────────────────────────────────────────────

  private loadTemplate() {
    if (this.filterService.group_id === -1) return;
    this.isLoadingTemplate = true;
    this.groupService.getGlobalTemplate(this.filterService.group_id).subscribe({
      next: (res) => {
        this.isLoadingTemplate = false;
        if (res.globaltemplate) {
          try { this.template = JSON.parse(res.globaltemplate); }
          catch { this.template = DEFAULT_DASHBOARD_TEMPLATE; }
        } else {
          this.template = DEFAULT_DASHBOARD_TEMPLATE;
        }
      },
      error: () => {
        this.isLoadingTemplate = false;
        this.template = DEFAULT_DASHBOARD_TEMPLATE;
      }
    });
  }

  // ── Paramètres ────────────────────────────────────────────────────────────

  private loadParameters() {
    this.isLoadingParameters = true;
    this.kindService.getColumns(this.filterService.kind_id, this.filterService.group_id).subscribe({
      next: (resp: any) => {
        const numericCols = (resp.calculated_values ?? [])
          .filter((c: any) => this.isNumeric(c.type));
        this.availableParameters = numericCols.map((c: any) => c.col_name || c.name);
        this.parameterLabels = {};
        numericCols.forEach((c: any) => {
          const key = c.col_name || c.name;
          this.parameterLabels[key] = c.name;
        });
        this.isLoadingParameters = false;
      },
      error: () => { this.isLoadingParameters = false; }
    });
  }

  private isNumeric(t: string): boolean {
    return ['number', 'float', 'double', 'integer', 'int', 'decimal', 'numeric'].includes(t.toLowerCase());
  }

  // ── Filtre kind_parameters ───────────────────────────────────────────────

  /** Paramètres effectivement utilisés : sous-ensemble défini dans template.kind_parameters
   *  pour le kind courant, ou tous les paramètres numériques si aucun filtre défini. */
  get activeParameters(): string[] {
    const filter = this.template.kind_parameters?.[String(this.filterService.kind_id)];
    if (!filter || filter.length === 0) return this.availableParameters;
    return this.availableParameters.filter(p => filter.includes(p));
  }

  // ── Résolution des paramètres pour les dist_chart ────────────────────────

  private getDistParamsAndBins(): { params: string[]; bins: number } {
    const paramsSet = new Set<string>();
    let bins = 0;
    for (const el of this.template.elements) {
      if (el.type !== 'dist_chart') continue;
      const de = el as DistChartElement;
      if (de.bins) bins = Math.max(bins, de.bins);
      let resolved: string[];
      if (de.parameters === 'auto') {
        const pattern = new RegExp(de.auto_pattern ?? '.*', 'i');
        resolved = this.activeParameters.filter(p => pattern.test(p));
      } else {
        resolved = (de.parameters as string[]).filter(p => this.activeParameters.includes(p));
      }
      resolved.forEach(p => paramsSet.add(p));
    }
    return { params: Array.from(paramsSet), bins: bins || 20 };
  }

  // ── Analyse statistique ───────────────────────────────────────────────────

  /**
   * Calcule le tableau de bord. Retourne une promesse (résolue dans tous les cas, succès
   * comme échec) pour permettre à l'export de l'attendre et d'intégrer ainsi l'analyse —
   * voir exportDashboard() : on n'a plus besoin de lancer l'analyse séparément avant
   * d'exporter.
   */
  analyzeStatistics(): Promise<void> {
    const params = this.activeParameters;
    // isLoading seul suffit à empêcher tout chevauchement : il est posé de façon synchrone
    // ci-dessous, avant tout await, donc un second appel — y compris celui fait par
    // exportDashboard(), qui pose isExportingHtml/isExportingPdf juste avant d'appeler cette
    // méthode — le voit déjà à true s'il devait vraiment se chevaucher. Ne PAS tester
    // isExportingHtml/isExportingPdf ici : exportDashboard() les pose avant d'attendre cette
    // même méthode, ce qui la ferait sortir immédiatement sans rien faire.
    if (!this.hasInheritedFilters || !params.length || this.isLoading) return Promise.resolve();

    this.isLoading    = true;
    this.errorMessage = '';
    this.dashboardData = null;
    this.progress = { value: 0, text: 'Calcul des statistiques en cours…', header: 'Analyse en cours' };

    const stats$ = this.groupService.getStatsData(
      this.filterService.group_id,
      params,
      this.filterService.filtrePrincipal,
      this.filterService.filtreSecondaire,
      this.filterService.with_pot,
      this.filterService.pot_only
    );

    const { params: distParams, bins: distBins } = this.getDistParamsAndBins();
    const distrib$ = distParams.length > 0
      ? this.groupService.getDistribData(
          this.filterService.group_id,
          distParams,
          distBins,
          this.filterService.filtrePrincipal,
          this.filterService.filtreSecondaire,
          this.filterService.with_pot,
          this.filterService.pot_only
        )
      : of({ distributions: {} });

    return new Promise<void>(resolve => {
      forkJoin([stats$, distrib$]).subscribe({
        next: ([statsRes, distribRes]: [any, any]) => {
          try {
            const counts = statsRes.counts ?? {};
            const nfStats: StatisticalData | undefined =
              statsRes.statistics?.[params[0]]?.no_filter;

            this.dashboardData = {
              statisticsData:      statsRes.statistics as Record<string, ParameterStats>,
              distributionData:    distribRes.distributions,
              availableParameters: params,
              parameterLabels:     this.parameterLabels,
              filterLabels: {
                no_filter: `Parc entier (${counts.no_filter ?? 0} bâtiments, ${nfStats?.null_count ?? 0} exclus)`,
                principal_filter: counts.principal_filter != null
                  ? `Sélection mots-clés (${counts.principal_filter} bâtiments)` : '',
                secondary_filter: counts.secondary_filter != null
                  ? `Sélection indicateurs (${counts.secondary_filter} bâtiments)` : ''
              }
            };
            // Force la création/mise à jour synchrone de <app-dashboard-panel> : l'export,
            // qui attend cette promesse, doit pouvoir lire dashboardPanel immédiatement après.
            this.cdr.detectChanges();
            this.progress = { value: 100, text: 'Terminé', header: 'Analyse terminée' };
          } catch (err) {
            // Ne doit jamais laisser isLoading bloqué ni la promesse en attente indéfiniment
            // (l'export attend cette promesse pour continuer). dashboardData est remis à null
            // pour que exportDashboard() détecte fiablement l'échec via son garde-fou, même si
            // l'objet avait déjà été assigné avant l'exception.
            console.error('Erreur post-traitement analyse dashboard v2:', err);
            this.errorMessage = 'Erreur lors de l\'analyse';
            this.dashboardData = null;
          } finally {
            setTimeout(() => { this.isLoading = false; resolve(); }, 200);
          }
        },
        error: (err: any) => {
          console.error('Erreur analyse dashboard v2:', err);
          this.errorMessage = 'Erreur lors de l\'analyse';
          this.isLoading = false;
          resolve();
        }
      });
    });
  }

  // ── UI helpers ────────────────────────────────────────────────────────────

  get canAnalyze(): boolean {
    return this.hasInheritedFilters
      && !this.isLoading
      && !this.isLoadingParameters
      && !this.isLoadingTemplate
      && !!this.activeParameters.length;
  }

  clearResults() { this.dashboardData = null; }

  getCurrentGroup() { return this.filterService.group_id !== -1 ? `Groupe ID : ${this.filterService.group_id}` : 'Aucun groupe'; }
  getCurrentKind()  { return this.filterService.kind_id  !== -1 ? `Kind ID : ${this.filterService.kind_id}`   : 'Aucun kind'; }

  // ── Export ───────────────────────────────────────────────────────────────

  private get exportFilenameBase(): string {
    const groupPart = this.filterService.group_id !== -1 ? `groupe-${this.filterService.group_id}` : 'parc';
    return `Statistiques_${groupPart}`;
  }

  async exportDashboardHtml(): Promise<void> {
    await this.exportDashboard('html');
  }

  async exportDashboardPdf(): Promise<void> {
    await this.exportDashboard('pdf');
  }

  /**
   * Exporte le tableau de bord — en intégrant l'analyse : pas besoin d'avoir cliqué
   * "Lancer l'analyse" au préalable, l'export (re)calcule toujours des statistiques
   * fraîches pour les filtres actuellement sélectionnés avant de produire le fichier.
   * Même logique que l'export des fiches bâtiment, pour rester cohérent entre les deux
   * pages.
   */
  private async exportDashboard(format: 'html' | 'pdf'): Promise<void> {
    if (this.isExportingHtml || this.isExportingPdf || this.isLoading) return;
    if (!this.hasInheritedFilters || !this.activeParameters.length) return;

    if (format === 'html') this.isExportingHtml = true; else this.isExportingPdf = true;
    try {
      await this.analyzeStatistics();
      if (!this.dashboardData || !this.dashboardPanel) return; // l'analyse a échoué : errorMessage déjà renseigné

      if (format === 'html') {
        await this.dashboardPanel.exportAsHtml(this.exportFilenameBase, 'Statistiques du parc');
      } else {
        await this.dashboardPanel.exportAsPdf(this.exportFilenameBase);
      }
    } catch (err) {
      console.error(`Erreur export ${format} du tableau de bord:`, err);
      this.errorMessage = `Erreur lors de l'export ${format === 'html' ? 'HTML' : 'PDF'}.`;
    } finally {
      if (format === 'html') this.isExportingHtml = false; else this.isExportingPdf = false;
    }
  }

  // ── Rapport de parc ───────────────────────────────────────────────────────

  /**
   * Les méthodes du parc, lues dans le sélecteur plutôt que redemandées.
   *
   * Il les a déjà filtrées sur le `calculation` du parc, avec la convention du
   * serveur (liste vide = toutes les méthodes). Les redemander ici ferait deux
   * sources pour une même liste, et c'est ainsi qu'un rapport finit par
   * contenir un chapitre pour une méthode que le parc n'emploie pas.
   */
  get methodesDuParc(): MethodeDuRapport[] {
    return (this.selecteur?.kinds ?? []).map(kind => ({ kind_id: kind.id, nom: kind.name }));
  }

  get peutProduireLeRapport(): boolean {
    return this.hasInheritedFilters
      && !this.isLoadingTemplate
      && !this.isProducingRapport
      && !this.isExportingRapport
      && !this.isLoading
      && !this.isExportingHtml
      && !this.isExportingPdf;
  }

  /** Un export de rapport occupe le document : on n'en lance pas deux. */
  get peutExporterLeRapport(): boolean {
    return !!this.rapport && !this.isProducingRapport && !this.isExportingRapport;
  }

  /**
   * Produit le rapport de parc : le plan, puis **un seul** appel de données
   * (`/v1/parcinstantane`).
   *
   * Le plan est celui du groupe, ou celui que l'assistant a proposé et qui est
   * resté appliqué — jamais enregistré pour autant.
   *
   * Il n'a pas besoin que l'analyse ait été lancée, et ne la relance pas : il ne
   * lit rien de `dashboardData`. C'est voulu — l'export du tableau de bord
   * relance l'analyse et peut mettre côte à côte deux figures décrivant deux
   * états du parc ; le rapport, lui, tient tout entier dans un instantané qui
   * porte sa date.
   */
  produireRapport(): void {
    this.lancerLeRapport(this.planPropose ?? undefined);
  }

  private lancerLeRapport(plan: RapportParc | undefined): void {
    if (!this.peutProduireLeRapport) return;

    this.isProducingRapport = true;
    this.rapportError = '';
    this.rapport      = null;
    this.rapportEtape = 'Préparation…';
    // Un changement de parc appelle `backendRequestManager.clean()`, qui rejette
    // les requêtes en vol : sans ce jeton, l'annulation s'afficherait comme une
    // erreur du rapport, après que l'utilisateur a changé d'écran de travail.
    const requete = ++this.rapportRequestId;

    this.rapportService.preparer({
      groupId:          this.filterService.group_id,
      methodes:         this.methodesDuParc,
      template:         this.template,
      filtrePrincipal:  this.filterService.filtrePrincipal,
      filtreSecondaire: this.filterService.filtreSecondaire,
      withPot:          this.filterService.with_pot,
      potOnly:          this.filterService.pot_only,
      plan,
      etape:            texte => { this.rapportEtape = texte; },
    }).subscribe({
      next: (pret) => {
        if (requete !== this.rapportRequestId) return;
        this.rapport = pret;
        this.isProducingRapport = false;
        this.rapportEtape = '';
        // Le panneau du rapport doit être monté avant que quoi que ce soit
        // attende son rendu (export du lot 7).
        this.cdr.detectChanges();
      },
      error: (err: any) => {
        if (requete !== this.rapportRequestId) return;
        console.error('Erreur production du rapport de parc:', err);
        this.rapportError = messageDeRapport(err);
        this.isProducingRapport = false;
        this.rapportEtape = '';
      },
    });
  }

  fermerRapport(): void {
    this.rapportRequestId++;
    this.rapport = null;
    this.rapportError = '';
    this.rapportEtape = '';
    this.isProducingRapport = false;
    // Le plan proposé part avec le document. Il cite des éléments du tableau de
    // bord du parc affiché : le garder après un changement de parc ferait
    // reproduire un document dont les chapitres ne désignent plus rien.
    this.planPropose = null;
    this.planProposeJson = '';
  }

  /**
   * Repose le plan proposé par l'assistant, et reproduit le document.
   *
   * **Rien n'est enregistré** : le plan du groupe reste celui qu'un
   * administrateur a posé, et c'est par l'écran de paramétrage qu'il change.
   *
   * Reproduire demande un nouvel instantané, donc une nouvelle date. Rien ne s'y
   * contredit pour autant, et c'est l'invariant du § 9 qui le garantit :
   * l'assistant n'écrit aucun chiffre, tout ce qu'il a rédigé passe par des
   * placeholders que le rendu résout sur l'instantané du moment.
   */
  appliquerPropositionAgent(evenement: PropositionPourLaPage): void {
    const proposition = evenement.proposition;
    if (proposition.type !== 'rapport' || !proposition.plan) return;
    this.planPropose = proposition.plan as RapportParc;
    // Sérialisé une fois, et non rendu par un getter : ce texte ne change qu'ici.
    this.planProposeJson = JSON.stringify(this.planPropose, null, 2);
    this.lancerLeRapport(this.planPropose);
  }

  /** Abandonne le plan proposé et reproduit le document sous celui du groupe. */
  revenirAuPlanDuGroupe(): void {
    if (!this.planPropose) return;
    this.planPropose = null;
    this.planProposeJson = '';
    this.lancerLeRapport(undefined);
  }

  /**
   * Sélectionne tout le JSON au premier clic.
   *
   * Pas d'accès au presse-papiers : `navigator.clipboard` n'existe pas hors
   * contexte sécurisé, et cette application se sert aussi en HTTP sur un réseau
   * local. Un bouton « Copier » qui échoue sans rien dire serait pire que pas de
   * bouton ; une zone qui se sélectionne au clic laisse faire Ctrl+C.
   */
  toutSelectionner(evenement: Event): void {
    (evenement.target as HTMLTextAreaElement).select();
  }

  /**
   * Ce que l'assistant lit du rapport affiché.
   *
   * Vide tant qu'aucun rapport n'est produit : l'assistant le dit alors en
   * toutes lettres et demande de le produire, au lieu de décrire un parc qu'il
   * n'a pas lu. Le tableau de bord transmis est celui **affiché**, celui par
   * défaut compris — c'est la seule façon pour le serveur de savoir quels
   * éléments un chapitre peut citer quand le groupe n'en a enregistré aucun.
   */
  readonly fournirContexteAgent = (_agentId: string): unknown => {
    const pret = this.rapport;
    if (!pret) return {};
    return contexteDeLAgent(pret.plan, pret.instantane, pret.methodes, this.template);
  };

  exporterRapportHtml(): Promise<void> { return this.exporterLeRapport('html'); }
  exporterRapportPdf(): Promise<void>  { return this.exporterLeRapport('pdf'); }

  /**
   * Demande au panneau du rapport son export.
   *
   * **Rien n'est recalculé** : l'export part du document affiché, donc du même
   * instantané. C'est la différence avec « Exporter en PDF » du tableau de bord,
   * qui relance l'analyse et peut mettre côte à côte deux figures décrivant deux
   * états du parc.
   *
   * Le drapeau désarme aussi le sélecteur de parc le temps de l'export : le gel
   * des graphiques capture depuis les nœuds **vivants**, et un changement de
   * parc en cours de route les démonterait — l'export rendrait alors des
   * rectangles blancs, sans une erreur.
   */
  private async exporterLeRapport(format: 'html' | 'pdf'): Promise<void> {
    if (!this.peutExporterLeRapport) return;
    const panneau = this.rapportPanel;
    if (!panneau) {
      this.rapportError = "Le document n'est pas monté : rien à exporter.";
      return;
    }

    this.isExportingRapport = true;
    this.rapportError = '';
    this.rapportEtape = 'Préparation de l\'export…';
    const etape = (texte: string) => { this.rapportEtape = texte; };

    try {
      if (format === 'html') {
        await panneau.exporterEnHtml(etape);
      } else {
        const resultat = await panneau.exporterEnPdf(etape);
        // Une section absente d'un PDF ne se voit pas : le document a l'air
        // complet. On le dit, et on nomme les sections.
        if (resultat?.sectionsManquees.length) {
          this.rapportError =
            `Le PDF a été produit (${resultat.pages} pages) mais ${resultat.sectionsManquees.length} `
            + `section(s) n'ont pas pu y être posées : ${resultat.sectionsManquees.join(', ')}. `
            + 'Leur entrée au sommaire ne porte pas de numéro de page.';
        }
      }
    } catch (err: any) {
      console.error('Erreur export du rapport de parc:', err);
      this.rapportError = "L'export du rapport a échoué : " + (err?.message ?? 'erreur inconnue');
    } finally {
      this.isExportingRapport = false;
      this.rapportEtape = '';
    }
  }
}
