import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { GroupService } from '../../../services/group_service';
import { KindService } from '../../../services/kind_service';
import { FilterService } from '../../../shared/filter_service';
import { IdentityCardComponent } from '../../../shared/identity-card/identity-card.component';

import {
  CardTemplate, CardElement,
  HtmlCardElement, ImageCardElement, PlotlyRadarCardElement,
  AdviceCardElement, AlertCardElement,
  CardElementPosition, AvailableCardParams, CardBuildingData,
  RadarBackgroundZone, RadarLegendConfig, estElementDeModule
} from '../../../shared/identity-card/identity-card-template.model';
import { DEFAULT_CARD_TEMPLATE } from '../../../shared/identity-card/default-template.const';
import { AxisLabelTransform, applyLabelTransforms } from '../../../shared/utils/label-transforms';

/**
 * Éditeur du template de carte d'identité (`usergroup.template`).
 *
 * Premier des quatre blocs de `app-group-settings`, qui porte le sélecteur de
 * groupe et lui relaie la sélection : cet éditeur n'en a donc plus. Les
 * réglages de page carte et de masquage, qui vivaient aussi ici, sont devenus
 * les blocs 3 et 4 de cette même page.
 */
@Component({
  standalone: true,
  selector: 'app-group-card-editor',
  imports: [
    CommonModule, FormsModule, IdentityCardComponent,
  ],
  templateUrl: './group-template-editor.component.html',
  styleUrls: ['./group-template-editor.component.scss']
})
export class GroupTemplateEditorComponent implements OnInit {

  constructor(
    private groupService: GroupService,
    private kindService: KindService,
    public filterService: FilterService
  ) {}

  // Exposé pour usage dans le template Angular
  readonly JSON = JSON;
  readonly placeholderSyntax = '{{nom_du_champ}}';

  // Colonnes disponibles pour le picker (chargées depuis kindService)
  availableColumns: { name: string; type: string; source: 'input' | 'indicator' }[] = [];
  isLoadingColumns = false;
  columnSearchQuery = '';

  // ── État principal ────────────────────────────────────────────────────────

  template: CardTemplate = this.deepClone(DEFAULT_CARD_TEMPLATE);

  // Élément sélectionné pour édition
  selectedElementId: string | null = null;
  selectedElement: CardElement | null = null;

  // Onglet actif du panneau de propriétés
  activeTab: 'properties' | 'json' = 'properties';

  // JSON brut de l'élément sélectionné (pour onglet JSON)
  elementJsonRaw = '';
  elementJsonError = '';

  // JSON global du template
  globalJsonRaw = '';
  globalJsonError = '';
  showGlobalJson = false;

  // État de sauvegarde
  isSaving = false;
  saveSuccess = false;
  saveError = '';
  isLoading = false;
  /** Avertissements du gardien, rendus avec le 200. N'empêchent pas d'enregistrer. */
  saveWarnings: string[] = [];
  /** Chemins des fautifs quand le gardien refuse en 400. */
  saveDetails: string[] = [];

  /** Groupe dont `template` est le reflet. Avant son chargement, c'est le défaut qui s'affiche. */
  private groupeCharge: number | null = null;
  /** Proposition de l'assistant arrivée avant la fin du chargement. */
  private propositionEnAttente: CardTemplate | null = null;

  // Aperçu — copie indépendante + flag de visibilité pour forcer la recréation du composant
  previewTemplate: CardTemplate = this.deepClone(DEFAULT_CARD_TEMPLATE);
  previewVisible = true;
  previewData: CardBuildingData = this.buildSampleData();
  previewParams: AvailableCardParams = {
    noteParameters: ['NOTE_exemple_1', 'NOTE_exemple_2', 'NOTE_exemple_3'],
    adviceParameters: ['conseil_exemple'],
    alertParameters: ['alerte_exemple']
  };

  // Types d'éléments disponibles à créer
  readonly elementTypes = [
    { type: 'html',         label: '📝 Bloc HTML',      icon: '📝' },
    { type: 'image',        label: '🖼️ Image',           icon: '🖼️' },
    { type: 'plotly_radar', label: '📊 Radar chart',     icon: '📊' },
    { type: 'advice',       label: '💡 Conseils',        icon: '💡' },
    { type: 'alert',        label: '⚠️ Alertes',         icon: '⚠️' }
  ] as const;

  /**
   * Les éléments qui lisent un **module métier** au lieu des colonnes du parc.
   *
   * Ils sont présentés à part, et pas seulement pour ranger la liste : poser
   * l'un d'eux **ouvre un accès en lecture**. Le template du groupe *est*
   * l'autorisation (voir `display/capacites.py`) — un membre du groupe lit le
   * bilan thermique d'un bâtiment parce qu'un administrateur a mis l'élément à
   * l'écran, pas parce qu'il porte un rôle. L'ouverture vaut pour **tous** les
   * membres et **tous** les bâtiments du parc, et retirer l'élément la referme.
   *
   * C'est la seule conséquence de ce paramétrage qui ne soit pas visible à
   * l'écran, donc la seule qu'il faut écrire.
   */
  readonly moduleElementTypes = [
    { type: 'pr_releves',      label: '📈 PR — Tableau des relevés',       module: 'Performances réelles' },
    { type: 'pr_qualite',      label: '🔎 PR — Contrôle qualité',          module: 'Performances réelles' },
    { type: 'pr_gains',        label: '💹 PR — Gains',                     module: 'Performances réelles' },
    { type: 'pr_degres_heures', label: '🌡️ PR — Degrés-heures',            module: 'Performances réelles' },
    { type: 'bt_besoins',      label: '🔥 BT — Besoins, DH et T max',      module: 'Bilan thermique' },
    { type: 'bt_flux',         label: '🧱 BT — Flux par paroi',            module: 'Bilan thermique' },
    { type: 'bt_meteo',        label: '☀️ BT — Météo',                     module: 'Bilan thermique' },
    { type: 'bt_enveloppe',    label: '🏢 BT — Environnement, enveloppe',  module: 'Bilan thermique' },
    { type: 'bt_sol',          label: '⛰️ BT — Température du sol',         module: 'Bilan thermique' },
  ] as const;

  /** Les vérifications du contrôle qualité, pour la liste de l'éditeur.
   *  Miroir de `display/schemas.CHECKS_QUALITE`. */
  readonly verificationsQualite = [
    'electricity_monthly_coverage', 'heating_or_dju_check', 'consumption_per_m2',
    'monthly_nonneg', 'data_duration_days', 'max_gap_hours',
    'data_duration_days_cold', 'max_gap_hours_cold',
    'data_duration_days_hot', 'max_gap_hours_hot',
  ] as const;

  /** Les indicateurs de bilan thermique affichables. Miroir de
   *  `display/schemas.INDICATEURS_BT`, dans l'ordre du catalogue. */
  readonly indicateursBt = [
    { cle: 'heating_kwh',       label: 'Besoin de chauffage (kWh)' },
    { cle: 'cooling_kwh',       label: 'Besoin de refroidissement (kWh)' },
    { cle: 'heating_kwh_b',     label: 'Besoin de chauffage sans froid (kWh)' },
    { cle: 'heating_kwh_m2',    label: 'Besoin de chauffage surfacique (kWh/m²)' },
    { cle: 'cooling_kwh_m2',    label: 'Besoin de refroidissement surfacique (kWh/m²)' },
    { cle: 'reference_area_m2', label: 'Surface de référence (m²)' },
    { cle: 't_air_max_a_c',     label: 'Température intérieure maximale (°C)' },
    { cle: 't_air_max_b_c',     label: 'Température intérieure maximale sans froid (°C)' },
    { cle: 'dh_26',             label: 'Degrés-heures au-dessus de 26 °C (°C·h)' },
    { cle: 'dh_28',             label: 'Degrés-heures au-dessus de 28 °C (°C·h)' },
  ] as const;

  /** Les trois courbes journalières de la série météo. */
  readonly courbesMeteo = [
    { cle: 't_min',  label: 'Minimale' },
    { cle: 't_mean', label: 'Moyenne' },
    { cle: 't_max',  label: 'Maximale' },
  ] as const;

  // ── Cycle de vie ─────────────────────────────────────────────────────────

  ngOnInit() {}

  onGroupChanged(groupId: number) {
    this.propositionEnAttente = null;
    if (groupId === -1) { this.template = this.deepClone(DEFAULT_CARD_TEMPLATE); return; }
    this.loadTemplate(groupId);
  }

  onKindChanged(kindId: number) {
    if (kindId !== -1 && this.filterService.group_id !== -1) {
      this.loadColumns(kindId, this.filterService.group_id);
    } else {
      this.availableColumns = [];
    }
  }

  onSelectionReady(sel: { groupId: number; kindId: number }) {
    if (sel.groupId !== -1) this.loadTemplate(sel.groupId);
    if (sel.kindId !== -1 && sel.groupId !== -1) this.loadColumns(sel.kindId, sel.groupId);
  }

  private loadColumns(kindId: number, groupId: number) {
    this.isLoadingColumns = true;
    this.availableColumns = [];
    this.kindService.getColumns(kindId, groupId).subscribe({
      next: (resp: any) => {
        const inputs: { name: string; type: string }[] = resp.inputs ?? [];
        const calculated: { name: string; type: string }[] = resp.calculated_values ?? [];
        this.availableColumns = [
          ...inputs.map(c => ({ name: c.name, type: c.type, source: 'input' as const })),
          ...calculated.map(c => ({ name: c.name, type: c.type, source: 'indicator' as const }))
        ];
        this.isLoadingColumns = false;
      },
      error: () => { this.isLoadingColumns = false; }
    });
  }

  get filteredColumns() {
    const q = this.columnSearchQuery.toLowerCase();
    return q
      ? this.availableColumns.filter(c => c.name.toLowerCase().includes(q))
      : this.availableColumns;
  }

  // ── Synchronisation de l'aperçu ─────────────────────────────────────────

  private previewSyncTimer: any = null;

  // Détruit et recrée le composant d'aperçu avec la dernière version du template.
  // Le toggle *ngIf force Angular à créer une nouvelle instance propre (Plotly inclus).
  syncPreview() {
    if (this.previewSyncTimer) { clearTimeout(this.previewSyncTimer); this.previewSyncTimer = null; }
    this.previewTemplate = this.deepClone(this.template);
    this.previewVisible  = false;
    setTimeout(() => { this.previewVisible = true; }, 0);
  }

  // Version debounce 350 ms pour les saisies clavier
  schedulePreviewSync() {
    if (this.previewSyncTimer) clearTimeout(this.previewSyncTimer);
    this.previewSyncTimer = setTimeout(() => {
      this.previewTemplate = this.deepClone(this.template);
      this.previewVisible  = false;
      setTimeout(() => { this.previewVisible = true; }, 0);
    }, 350);
  }

  // ── Chargement / sauvegarde ──────────────────────────────────────────────

  private loadTemplate(groupId: number) {
    this.isLoading = true;
    this.selectedElement = null;
    this.selectedElementId = null;

    this.groupService.getIdTemplate(groupId).subscribe({
      next: (res) => {
        this.isLoading = false;
        if (res.template) {
          try {
            this.template = JSON.parse(res.template);
          } catch {
            this.template = this.deepClone(DEFAULT_CARD_TEMPLATE);
          }
        } else {
          this.template = this.deepClone(DEFAULT_CARD_TEMPLATE);
        }
        this.syncPreview();
        this.finChargement(groupId);
      },
      error: () => {
        this.isLoading = false;
        this.template = this.deepClone(DEFAULT_CARD_TEMPLATE);
        this.syncPreview();
        this.finChargement(groupId);
      }
    });
  }

  private finChargement(groupId: number) {
    this.groupeCharge = groupId;
    const enAttente = this.propositionEnAttente;
    this.propositionEnAttente = null;
    if (enAttente) this.appliquerProposition(enAttente);
  }

  /** Vrai quand ce qui est affiché est bien le template du groupe courant. */
  private get pret(): boolean {
    return !this.isLoading && this.groupeCharge === this.filterService.group_id;
  }

  /**
   * Le template tel qu'il est à l'écran, modifications non enregistrées comprises :
   * c'est lui que l'assistant lit et modifie.
   *
   * `null` tant que le groupe n'est pas chargé : l'écran montre alors le défaut ou le
   * groupe précédent, et l'assistant partirait d'un autre template que celui du groupe.
   * Le serveur se rabat dans ce cas sur le template enregistré.
   */
  templateAffiche(): CardTemplate | null {
    return this.pret ? this.deepClone(this.template) : null;
  }

  saveTemplate() {
    if (this.filterService.group_id === -1) return;
    this.isSaving = true;
    this.saveSuccess = false;
    this.saveError = '';
    this.saveWarnings = [];
    this.saveDetails = [];

    this.groupService.setIdTemplate(this.filterService.group_id, this.template).subscribe({
      next: (reponse: any) => {
        this.isSaving = false;
        this.saveSuccess = true;
        // Le gardien côté serveur rend ses avertissements avec le 200 : ce
        // qu'il absorbe (colonne inconnue, débordement de grille, placeholder
        // inemployé) n'empêche pas d'enregistrer, mais doit se voir.
        this.saveWarnings = reponse?.avertissements ?? [];
        setTimeout(() => { this.saveSuccess = false; }, 3000);
      },
      error: (err: any) => {
        this.isSaving = false;
        this.saveError = err?.error?.error ?? 'Erreur lors de la sauvegarde';
        // `details` nomme le chemin JSON de chaque fautif : c'est la seule
        // chose qui permette de corriger.
        this.saveDetails = err?.error?.details ?? [];
      }
    });
  }

  /**
   * Proposition de l'agent posée dans l'éditeur — pas enregistrée.
   *
   * L'utilisateur voit alors le diff (dans le panneau de l'agent) et l'aperçu
   * (à droite), puis décide. C'est le seul contrôle qui compte, et il reste
   * humain.
   *
   * Pendant un chargement, elle attend : la réponse l'écraserait sinon, alors que
   * le panneau l'a annoncée posée.
   */
  appliquerProposition(propose: CardTemplate) {
    if (!this.pret) { this.propositionEnAttente = propose; return; }
    this.template = this.deepClone(propose);
    this.selectedElement = null;
    this.selectedElementId = null;
    this.saveWarnings = [];
    this.saveDetails = [];
    this.syncPreview();
  }

  resetToDefault() {
    if (!confirm('Réinitialiser le template au modèle par défaut ?')) return;
    this.template = this.deepClone(DEFAULT_CARD_TEMPLATE);
    this.selectedElement = null;
    this.selectedElementId = null;
    this.syncPreview();
  }

  // ── Gestion des éléments ─────────────────────────────────────────────────

  get sortedElements(): CardElement[] {
    return [...this.template.elements].sort((a, b) =>
      a.position.order !== b.position.order
        ? a.position.order - b.position.order
        : a.position.col - b.position.col
    );
  }

  selectElement(el: CardElement) {
    this.selectedElementId = el.id;
    this.selectedElement = el;
    this.activeTab = 'properties';
    this.elementJsonRaw = JSON.stringify(el, null, 2);
    this.elementJsonError = '';
  }

  addElement(type: CardElement['type']) {
    const maxOrder = this.template.elements.reduce((m, e) => Math.max(m, e.position.order), 0);
    const newId = `${type}_${Date.now()}`;

    let newEl: CardElement;
    const pos: CardElementPosition = { col: 1, col_span: 12, order: maxOrder + 1 };

    switch (type) {
      case 'html':
        newEl = { id: newId, type: 'html', position: pos, content: '<p>Nouveau bloc HTML</p>', fields: [] };
        break;
      case 'image':
        newEl = { id: newId, type: 'image', position: pos, field: 'admin.photo', alt: 'Image', height_px: 200 };
        break;
      case 'plotly_radar':
        newEl = {
          id: newId, type: 'plotly_radar', position: pos, height_px: 450,
          config: {
            radial_range: [1, 4],
            background_zones: DEFAULT_CARD_TEMPLATE.elements.find(e => e.type === 'plotly_radar')
              ? (DEFAULT_CARD_TEMPLATE.elements.find(e => e.type === 'plotly_radar') as PlotlyRadarCardElement).config.background_zones
              : [],
            traces: [
              { label: 'Valeurs réelles',      value_type: 'actual',    color: '#3498db', fill_color: 'rgba(52,152,219,0.2)' },
              { label: 'Valeurs potentielles',  value_type: 'potential', color: '#27ae60', fill_color: 'rgba(39,174,96,0.2)' }
            ],
            axes: 'auto',
            auto_pattern: '^(NOTE|Note|note|QUOTE|Quote|quote|COTATION|Cotation|cotation)'
          }
        } as PlotlyRadarCardElement;
        break;
      case 'advice':
        newEl = { id: newId, type: 'advice', position: pos, parameters: 'auto', auto_pattern: '^conseil', title: '💡 Conseils' };
        break;
      case 'alert':
        newEl = { id: newId, type: 'alert', position: pos, parameters: 'auto', auto_pattern: '^alerte', title: '⚠️ Alertes' };
        break;
      default:
        // Les neuf éléments de module. `addModuleElement` les traite à part
        // parce qu'ils demandent une confirmation : les poser ouvre un accès.
        newEl = this.nouvelElementDeModule(type, newId, pos);
        break;
    }

    this.template.elements.push(newEl!);
    this.selectElement(newEl!);
    this.syncPreview();
  }

  /**
   * Ajoute un élément de module, après confirmation explicite.
   *
   * La confirmation n'est pas une politesse : c'est le seul moment où
   * l'administrateur peut apprendre que ce geste **ouvre la lecture du module
   * à tous les membres du groupe, sur tous les bâtiments du parc**, y compris à
   * ceux qui n'ont pas accès au module lui-même. Rien à l'écran ne le dira
   * ensuite, et l'aperçu ne montre pas de données qui le feraient deviner.
   */
  addModuleElement(type: CardElement['type'], module: string) {
    const ok = confirm(
      `Ajouter cet élément ouvre la lecture du module « ${module} » à TOUS les membres `
      + `du groupe, sur TOUS les bâtiments du parc — même à ceux qui n'ont pas accès au `
      + `module lui-même.\n\n`
      + `Seuls les blocs que ce paramétrage affiche sont ouverts : les pages, les calculs `
      + `et les réglages du module restent fermés. Retirer l'élément referme l'accès.\n\n`
      + `Continuer ?`
    );
    if (!ok) { return; }
    this.addElement(type);
  }

  /**
   * Un élément de module neuf, avec ses réglages **requis** renseignés.
   *
   * Les défauts ne sont pas arbitraires : le gardien refuse un élément dont un
   * réglage requis manque, et un élément refusé à l'enregistrement après dix
   * minutes de mise en page est une mauvaise façon d'apprendre le schéma. Les
   * réglages facultatifs sont laissés absents — c'est leur valeur par défaut
   * côté renderer, et les poser ici figerait un choix que personne n'a fait.
   */
  private nouvelElementDeModule(
    type: CardElement['type'], id: string, position: CardElementPosition
  ): CardElement {
    const base = { id, position };
    switch (type) {
      case 'pr_releves':
        return { ...base, type, agregation: 'mensuel', title: 'Relevés de capteurs' } as CardElement;
      case 'pr_qualite':
        return { ...base, type, title: 'Contrôle qualité des capteurs' } as CardElement;
      case 'pr_gains':
        // `annee: 'derniere'` suit le parc sans qu'on retouche le gabarit
        // chaque année ; figer 2026 ici le rendrait faux en 2027.
        return { ...base, type, affichage: 'les_deux', annee: 'derniere',
                 title: 'Gains de performance réelle' } as CardElement;
      case 'pr_degres_heures':
        return { ...base, type, mode: 'les_deux', affichage: 'graphique',
                 title: 'Degrés-heures mesurés' } as CardElement;
      case 'bt_besoins':
        // `indicateurs: 'auto'` montre ce que le résultat porte : une liste
        // figée laisserait des tuiles vides sur les bâtiments calculés avant
        // l'ajout d'un indicateur.
        return { ...base, type, indicateurs: 'auto', affichage: 'tuiles',
                 montrer_peremption: true, title: 'Besoins, degrés-heures et T max' } as CardElement;
      case 'bt_flux':
        return { ...base, type, saison: 'hiver', montrer_legende: true,
                 height_px: 360, title: 'Flux par paroi' } as CardElement;
      case 'bt_meteo':
        return { ...base, type, affichage: 'graphique', courbes: ['t_min', 't_mean', 't_max'],
                 title: 'Météo de l\'étude' } as CardElement;
      case 'bt_enveloppe':
        return { ...base, type, vue: 'enveloppe', height_px: 360,
                 title: 'Environnement et enveloppe' } as CardElement;
      case 'bt_sol':
        return { ...base, type, montrer_convergence: false,
                 title: 'Température du sol' } as CardElement;
      default:
        throw new Error(`Type d'élément inconnu : ${type}`);
    }
  }

  /** Vrai si cet élément lit un module métier. */
  estElementDeModule(el: CardElement): boolean {
    return estElementDeModule(el);
  }

  /**
   * L'élément de module en cours d'édition, en écriture libre.
   *
   * `any` est assumé **ici et pas dans le renderer**, et la différence n'est pas
   * de confort : dans l'éditeur, l'élément est *écrit*, chaque réglage est
   * facultatif, et un `[(ngModel)]` sur une union de neuf interfaces ne
   * compilerait pas. Surtout, il y a un filet réel — à l'enregistrement, le
   * gardien du serveur valide le gabarit contre un schéma en
   * `additionalProperties: false` : une clé mal orthographiée est **refusée
   * avec son nom**, elle ne passe pas. Dans le renderer, au contraire, une
   * faute de frappe se lirait `undefined` et ne dirait rien à personne : c'est
   * pour cela que la lecture y passe par des méthodes nommées.
   */
  asModuleEl(el: CardElement): any { return el as any; }

  /** Le libellé d'un type d'élément de module, pour la liste et l'en-tête. */
  libelleDeModule(type: string): string {
    return this.moduleElementTypes.find(t => t.type === type)?.label ?? type;
  }

  // ── Réglages des éléments de module ─────────────────────────────────────
  //
  // Les listes à cocher travaillent sur des tableaux de chaînes portés par
  // l'élément. Deux méthodes suffisent pour toutes : `coche` lit, `basculer`
  // écrit. Les écrire une fois évite neuf variantes qui divergeraient.

  coche(el: any, champ: string, valeur: string): boolean {
    const liste = el?.[champ];
    return Array.isArray(liste) ? liste.includes(valeur) : false;
  }

  /**
   * Coche ou décoche une valeur d'une liste de réglage.
   *
   * Une liste **vidée** est retirée, pas laissée à `[]` : le schéma exige au
   * moins un élément (`minItems: 1`), et un tableau vide ferait refuser le
   * gabarit à l'enregistrement. Retirer la clé rend le réglage absent, ce qui
   * veut dire « tous » côté renderer — le comportement que l'administrateur
   * attend quand il décoche la dernière case.
   */
  basculer(el: any, champ: string, valeur: string, actif: boolean) {
    const liste: string[] = Array.isArray(el[champ]) ? [...el[champ]] : [];
    const index = liste.indexOf(valeur);
    if (actif && index === -1) { liste.push(valeur); }
    if (!actif && index !== -1) { liste.splice(index, 1); }
    if (liste.length === 0) { delete el[champ]; } else { el[champ] = liste; }
    this.syncPreview();
  }

  /**
   * Une liste de réglage en texte, pour une énumération **ouverte**.
   *
   * Les types de compteurs ne se cochent pas : l'import en accepte de
   * personnalisés (`^[a-z0-9_]{1,50}$`), et une liste à cocher figerait les
   * seize types connus en refusant les autres. La saisie libre est vérifiée
   * par le gardien, qui refuse une forme invalide **avec son nom** — le filet
   * est là, pas dans l'éditeur.
   */
  listeEnTexte(el: any, champ: string): string {
    const liste = el?.[champ];
    return Array.isArray(liste) ? liste.join(', ') : '';
  }

  texteEnListe(el: any, champ: string, texte: string) {
    const liste = String(texte || '')
      .split(',')
      .map(m => m.trim())
      .filter(m => m !== '');
    // Vide = réglage absent, pas `[]` : le schéma exige au moins un élément,
    // et un tableau vide ferait refuser le gabarit à l'enregistrement.
    if (liste.length === 0) { delete el[champ]; } else { el[champ] = liste; }
    this.syncPreview();
  }

  /** `indicateurs` bascule entre « auto » et une liste explicite. */
  indicateursEnAuto(el: any): boolean {
    return el?.indicateurs === 'auto' || el?.indicateurs === undefined;
  }

  basculerIndicateursAuto(el: any, auto: boolean) {
    if (auto) {
      el.indicateurs = 'auto';
    } else {
      // Une liste explicite part de ce que le catalogue propose en premier :
      // un tableau vide serait refusé par le schéma.
      el.indicateurs = [this.indicateursBt[0].cle];
    }
    this.syncPreview();
  }

  removeElement(id: string) {
    if (!confirm('Supprimer cet élément ?')) return;
    this.template.elements = this.template.elements.filter(e => e.id !== id);
    if (this.selectedElementId === id) {
      this.selectedElement = null;
      this.selectedElementId = null;
    }
    this.syncPreview();
  }

  moveUp(el: CardElement) {
    const orders = [...new Set(this.sortedElements.map(e => e.position.order))].sort((a, b) => a - b);
    const idx = orders.indexOf(el.position.order);
    if (idx > 0) {
      const prevOrder = orders[idx - 1];
      const elsAtCurrent = this.template.elements.filter(e => e.position.order === el.position.order);
      const elsAtPrev    = this.template.elements.filter(e => e.position.order === prevOrder);
      elsAtCurrent.forEach(e => e.position.order = prevOrder - 0.5);
      elsAtPrev.forEach(e => e.position.order = prevOrder);
      elsAtCurrent.forEach(e => e.position.order = prevOrder - 0.5);
      this.normalizeOrders();
      this.syncPreview();
    }
  }

  moveDown(el: CardElement) {
    const orders = [...new Set(this.sortedElements.map(e => e.position.order))].sort((a, b) => a - b);
    const idx = orders.indexOf(el.position.order);
    if (idx < orders.length - 1) {
      const nextOrder = orders[idx + 1];
      const elsAtCurrent = this.template.elements.filter(e => e.position.order === el.position.order);
      const elsAtNext    = this.template.elements.filter(e => e.position.order === nextOrder);
      elsAtNext.forEach(e => e.position.order = el.position.order);
      elsAtCurrent.forEach(e => e.position.order = nextOrder);
      this.normalizeOrders();
      this.syncPreview();
    }
  }

  private normalizeOrders() {
    const orders = [...new Set(this.sortedElements.map(e => e.position.order))].sort((a, b) => a - b);
    orders.forEach((o, i) => {
      this.template.elements.filter(e => e.position.order === o).forEach(e => e.position.order = i + 1);
    });
  }

  getElementLabel(el: CardElement): string {
    const typeLabel = this.elementTypes.find(t => t.type === el.type)?.label ?? el.type;
    return `${typeLabel} — ordre ${el.position.order}, col ${el.position.col}/${el.position.col_span}`;
  }

  getElementIcon(el: CardElement): string {
    return this.elementTypes.find(t => t.type === el.type)?.icon ?? '?';
  }

  // ── Onglet JSON élément ──────────────────────────────────────────────────

  onElementJsonChange(raw: string) {
    this.elementJsonRaw = raw;
    try {
      const parsed = JSON.parse(raw) as CardElement;
      const idx = this.template.elements.findIndex(e => e.id === this.selectedElementId);
      if (idx !== -1) {
        this.template.elements[idx] = parsed;
        this.selectedElement = parsed;
      }
      this.elementJsonError = '';
    } catch (e: any) {
      this.elementJsonError = e.message;
    }
  }

  // ── JSON global ──────────────────────────────────────────────────────────

  toggleGlobalJson() {
    this.showGlobalJson = !this.showGlobalJson;
    if (this.showGlobalJson) {
      this.globalJsonRaw = JSON.stringify(this.template, null, 2);
      this.globalJsonError = '';
    }
  }

  applyGlobalJson() {
    try {
      this.template = JSON.parse(this.globalJsonRaw) as CardTemplate;
      this.globalJsonError = '';
      this.showGlobalJson = false;
      this.selectedElement = null;
      this.selectedElementId = null;
      this.syncPreview();
    } catch (e: any) {
      this.globalJsonError = e.message;
    }
  }

  // ── Édition propriétés ───────────────────────────────────────────────────

  asHtml(el: CardElement):   HtmlCardElement        { return el as HtmlCardElement; }
  asImage(el: CardElement):  ImageCardElement       { return el as ImageCardElement; }
  asRadar(el: CardElement):  PlotlyRadarCardElement { return el as PlotlyRadarCardElement; }
  asAdvice(el: CardElement): AdviceCardElement      { return el as AdviceCardElement; }
  asAlert(el: CardElement):  AlertCardElement       { return el as AlertCardElement; }

  addHtmlField(el: HtmlCardElement) {
    (el as HtmlCardElement).fields.push({ placeholder: '{{nouveau}}', field: 'admin.nomEtablissement', fallback: '' });
  }

  removeHtmlField(el: HtmlCardElement, idx: number) {
    el.fields.splice(idx, 1);
  }

  getAdviceParamsStr(el: AdviceCardElement): string {
    return el.parameters === 'auto' ? 'auto' : el.parameters.join(', ');
  }

  setAdviceParamsStr(el: AdviceCardElement, val: string) {
    const trimmed = val.trim();
    if (trimmed === 'auto') { el.parameters = 'auto'; }
    else { el.parameters = trimmed.split(',').map(s => s.trim()).filter(Boolean); }
  }

  getAlertParamsStr(el: AlertCardElement): string {
    return el.parameters === 'auto' ? 'auto' : el.parameters.join(', ');
  }

  setAlertParamsStr(el: AlertCardElement, val: string) {
    const trimmed = val.trim();
    if (trimmed === 'auto') { el.parameters = 'auto'; }
    else { el.parameters = trimmed.split(',').map(s => s.trim()).filter(Boolean); }
  }

  isAxesAuto(el: PlotlyRadarCardElement): boolean {
    return el.config.axes === 'auto';
  }

  setAxesAuto(el: PlotlyRadarCardElement, auto: boolean) {
    el.config.axes = auto ? 'auto' : [];
    this.syncPreview();
  }

  getExplicitAxes(el: PlotlyRadarCardElement): { label: string; field: string }[] {
    return el.config.axes === 'auto' ? [] : el.config.axes;
  }

  addAxisFromColumn(el: PlotlyRadarCardElement, col: { name: string; type: string; source: string }) {
    if (el.config.axes === 'auto') return;
    const axes = el.config.axes as { label: string; field: string }[];
    if (!axes.find(a => a.field === col.name)) {
      axes.push({ label: col.name, field: col.name });
      this.syncPreview();
    }
  }

  removeAxis(el: PlotlyRadarCardElement, idx: number) {
    if (el.config.axes === 'auto') return;
    (el.config.axes as { label: string; field: string }[]).splice(idx, 1);
    this.syncPreview();
  }

  isAxisSelected(el: PlotlyRadarCardElement, colName: string): boolean {
    if (el.config.axes === 'auto') return false;
    return (el.config.axes as { label: string; field: string }[]).some(a => a.field === colName);
  }

  getSourceBadge(source: string): string {
    return source === 'indicator' ? 'Indicateur' : 'Saisie';
  }

  // ── Zones de fond (background_zones) ─────────────────────────────────────

  getZones(el: PlotlyRadarCardElement): RadarBackgroundZone[] {
    if (!el.config.background_zones) el.config.background_zones = [];
    return el.config.background_zones;
  }

  addZone(el: PlotlyRadarCardElement): void {
    const zones = this.getZones(el);
    const lastMax = zones.length ? zones[zones.length - 1].rMax : el.config.radial_range[1];
    zones.push({ rMin: el.config.radial_range[0], rMax: lastMax, color: 'rgba(46,204,113,0.3)' });
    this.schedulePreviewSync();
  }

  removeZone(el: PlotlyRadarCardElement, idx: number): void {
    this.getZones(el).splice(idx, 1);
    this.schedulePreviewSync();
  }

  // ── Légende ───────────────────────────────────────────────────────────────

  getLegend(el: PlotlyRadarCardElement): RadarLegendConfig {
    if (!el.config.legend) el.config.legend = {};
    return el.config.legend;
  }

  // ── Transformations de libellés d'axes (mode auto) ─────────────────────────

  getTransforms(el: PlotlyRadarCardElement): AxisLabelTransform[] {
    if (!el.config.auto_label_transforms) el.config.auto_label_transforms = [];
    return el.config.auto_label_transforms;
  }

  addTransform(el: PlotlyRadarCardElement): void {
    this.getTransforms(el).push({ find: '', replace: '', is_regex: false });
    this.schedulePreviewSync();
  }

  removeTransform(el: PlotlyRadarCardElement, idx: number): void {
    this.getTransforms(el).splice(idx, 1);
    this.schedulePreviewSync();
  }

  /** Aperçu de la transformation appliquée sur un exemple de nom de colonne. */
  previewTransform(el: PlotlyRadarCardElement, sample: string): string {
    return applyLabelTransforms(sample, el.config.auto_label_transforms);
  }

  getSourceClass(source: string): string {
    return source === 'indicator' ? 'badge-indicator' : 'badge-input';
  }

  // ── Aperçu ───────────────────────────────────────────────────────────────

  private buildSampleData(): CardBuildingData {
    return {
      id: 1,
      idSite: 'SITE-001',
      idBatiment: 'BAT-001',
      idSection: 'SEC-A',
      hasPotential: true,
      actualValues: {
        'NOTE_exemple_1': 2.5,
        'NOTE_exemple_2': 3.0,
        'NOTE_exemple_3': 1.8
      },
      potentialValues: {
        'NOTE_exemple_1': 1.5,
        'NOTE_exemple_2': 2.0,
        'NOTE_exemple_3': 1.2
      },
      adminData: {
        nomEtablissement: 'Mairie Exemple',
        usage: 'Bureaux administratifs',
        adresse: '1 Place de la République',
        commune: 'Exemple-sur-Loire',
        gestionnaire: 'Service Patrimoine',
        anneeConstruction: '1975',
        nombreOccupants: '42',
        surface: '2 400 m²',
        photo: null
      },
      actualAdvices: { 'conseil_exemple': '<div>Améliorer l\'isolation thermique des fenêtres</div>' },
      potentialAdvices: { 'conseil_exemple': '' },
      actualAlerts: { 'alerte_exemple': '' },
      potentialAlerts: { 'alerte_exemple': '' }
    };
  }

  // ── Utilitaire ───────────────────────────────────────────────────────────

  private deepClone<T>(obj: T): T {
    return JSON.parse(JSON.stringify(obj));
  }
}
