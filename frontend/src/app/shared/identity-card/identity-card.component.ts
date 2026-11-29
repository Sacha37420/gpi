import {
  Component, Input, OnInit, OnChanges, AfterViewChecked,
  ChangeDetectorRef, ElementRef, SimpleChanges
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
//@ts-ignore
import * as Plotly from 'plotly.js-dist-min';
import { NgxEchartsDirective } from 'ngx-echarts';
import * as echarts from 'echarts/core';
import type { EChartsCoreOption } from 'echarts/core';
import { BarChart, LineChart } from 'echarts/charts';
import {
  DataZoomComponent, GridComponent, LegendComponent, TooltipComponent
} from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';

import {
  CardTemplate, CardElement,
  HtmlCardElement, ImageCardElement, PlotlyRadarCardElement,
  AdviceCardElement, AlertCardElement,
  CardBuildingData, AvailableCardParams, BuildingAdminData,
  ModuleCardElement, BtIndicateur, estElementDeModule,
  PrRelevesCardElement, PrQualiteCardElement, PrGainsCardElement, PrDegresHeuresCardElement,
  BtBesoinsCardElement, BtFluxCardElement, BtMeteoCardElement,
  BtEnveloppeCardElement, BtSolCardElement
} from './identity-card-template.model';
import { MeshViewerComponent } from '../../components/thermal/mesh-viewer/mesh-viewer.component';
import { TbLegendComponent, fluxColor, resolveFluxStops } from '../../components/thermal/tb_legend.component';
import {
  BLOC_DE_L_ELEMENT_DE_FICHE, ModuleBlocksService, ReponseBlocsFiche, blocDe
} from '../../services/module-blocks.service';

// `provideEchartsCore` (app.config.ts) ne fournit que le cœur d'ECharts, sans
// aucun type de graphique : on enregistre ici ce dont les blocs de module ont
// besoin. Même geste que `tb_weather.component.ts` et `rp_analysis.component.ts`.
echarts.use([LineChart, BarChart, GridComponent, TooltipComponent, LegendComponent,
  DataZoomComponent, CanvasRenderer]);

/**
 * Le libellé de chaque indicateur de bilan thermique.
 *
 * Repris des **noms du catalogue** (`transversalite.catalogue._entrees_bt_globaux`),
 * sans le préfixe « BT » que la tuile n'a pas besoin de répéter : la même
 * grandeur doit porter le même nom sur la fiche, dans la colonne du parc et
 * dans l'export. Un libellé réécrit ici ferait croire à deux grandeurs.
 */
const LIBELLES_INDICATEURS_BT: Record<string, string> = {
  heating_kwh: 'Besoin de chauffage (kWh)',
  cooling_kwh: 'Besoin de refroidissement (kWh)',
  heating_kwh_b: 'Besoin de chauffage sans froid (kWh)',
  heating_kwh_m2: 'Besoin de chauffage surfacique (kWh/m²)',
  cooling_kwh_m2: 'Besoin de refroidissement surfacique (kWh/m²)',
  reference_area_m2: 'Surface de référence (m²)',
  t_air_max_a_c: 'Température intérieure maximale (°C)',
  t_air_max_b_c: 'Température intérieure maximale sans froid (°C)',
  dh_26: 'Degrés-heures au-dessus de 26 °C (°C·h)',
  dh_28: 'Degrés-heures au-dessus de 28 °C (°C·h)',
};

/**
 * La couleur de chaque famille de paroi, en **jetons** du socle.
 *
 * Des jetons et non des hexadécimaux : une fiche s'affiche aussi en mode
 * sombre et s'exporte en HTML autonome, où la feuille du composant est
 * réinjectée. `mesh-viewer` accepte un nom de variable CSS autant qu'un
 * `#rrggbb`, et résout la variable dans le thème en vigueur.
 *
 * Les familles sont les préfixes de `group` que pose la configuration du
 * bâtiment (`building_config.FAMILLES`) : `vitrage`, `mur`, `toiture`, `sol`,
 * `appendice`.
 */
const COULEURS_DES_PAROIS: Record<string, string> = {
  mur: '--p-primary-400',
  vitrage: '--p-sky-300',
  toiture: '--p-orange-400',
  sol: '--p-stone-500',
  appendice: '--p-violet-300',
};
import { applyLabelTransforms, truncateLabel } from '../utils/label-transforms';
import { escapeHtml } from '../utils/html-escape';
import { ExportService } from '../export/export.service';
import { FormulaService } from '../../services/formula_service';
import {
  ConseilFiche, ConseilsResponse
} from '../../pages/admin/edition/conseils-inventaire/conseils.model';

/**
 * Une fiche de conseil prête à l'affichage, rendue par un gabarit Angular.
 *
 * Les rubriques sont des **champs**, plus des phrases dans un `<li>` : elles
 * arrivent de l'inventaire serveur avec leur libellé d'en-tête. Le bloc HTML
 * pré-assemblé du classeur n'est plus injecté — `texteBrut` ne porte que du
 * texte, lu par un `DOMParser` inerte, et seulement quand une fiche n'a aucune
 * rubrique à montrer.
 */
export interface FicheAffichable {
  numero: string;
  titre: string;
  thematique: string | null;
  description: string | null;
  rubriques: { libelle: string; valeur: string }[];
  /** La condition sort pour tous les bâtiments du parc : il faut le dire. */
  toujoursVraie: boolean;
  raison: string | null;
  /** Repli pour une fiche sans rubrique : du **texte**, jamais du HTML. */
  texteBrut: string | null;
}

/**
 * L'état des conseils d'un élément de fiche.
 *
 * `comparaisonImpossible` est le troisième état qui manquait : sans jumeau
 * `_POT`, `applicable_a_priori` vaut `null` — « on ne sait pas » — et jamais
 * « applicable ». L'ancienne comparaison de chaînes HTML, elle, ne grisait rien
 * et présentait une cinquantaine de recommandations comme actives.
 */
export interface EtatConseils {
  statut: 'inactif' | 'chargement' | 'inventaire' | 'texte';
  applicables: FicheAffichable[];
  nonApplicables: FicheAffichable[];
  comparaisonImpossible: boolean;
  /** Pourquoi la liste n'est pas triée, en toutes lettres. Vide si elle l'est. */
  message: string;
  avertissements: string[];
}

const ETAT_CONSEILS_VIDE: EtatConseils = {
  statut: 'inactif', applicables: [], nonApplicables: [],
  comparaisonImpossible: false, message: '', avertissements: [],
};

/**
 * Comment reconnaître, parmi les vingt rubriques du catalogue, les trois que le
 * gabarit normatif place hors de la liste : le titre, la thématique et la
 * description (`.ai_wrapper/prompts/ami4bat/4-conseils.md`).
 *
 * C'est une **heuristique sur le libellé d'en-tête**, et elle est annoncée
 * comme telle : le catalogue ne déclare pas le rôle de ses colonnes. Toute
 * rubrique non reconnue reste dans la liste — rien ne se perd.
 */
const MOTIF_TITRE = /intitul|titre|libell|action|mesure|recommandation/i;
const MOTIF_THEMATIQUE = /th[ée]matique|famille|cat[ée]gorie/i;
const MOTIF_DESCRIPTION = /description|apport|objectif/i;

@Component({
  selector: 'app-identity-card',
  standalone: true,
  // `MeshViewerComponent` et `TbLegendComponent` sont ceux des pages du Bilan
  // thermique : three.js n'entre donc dans la fiche que par `mesh-viewer`, et
  // seulement sur un gabarit qui pose un flux ou une enveloppe.
  imports: [CommonModule, NgxEchartsDirective, MeshViewerComponent, TbLegendComponent],
  templateUrl: './identity-card.component.html',
  styleUrls: ['./identity-card.component.scss']
})
export class IdentityCardComponent implements OnInit, OnChanges, AfterViewChecked {
  @Input() template!: CardTemplate;
  @Input() building!: CardBuildingData;
  @Input() availableParams!: AvailableCardParams;
  @Input() cardIndex: number = 0;

  /** Le groupe et la méthode courants : l'inventaire des conseils en a besoin. */
  @Input() groupId: number | null = null;
  @Input() kindId: number | null = null;
  /**
   * L'identifiant du jumeau « potentiel » du bâtiment, ou `null`.
   *
   * Sans lui, le serveur rend `applicable_a_priori: null` et la fiche le dit :
   * c'est exactement ce qu'il faut, et c'est ce que la comparaison de chaînes
   * HTML ne savait pas faire.
   */
  @Input() batIdPot: number | string | null = null;

  /**
   * Aperçu de l'éditeur, sur données fictives.
   *
   * Un aperçu n'a ni groupe ni bâtiment réel : les éléments de module n'y
   * montreront aucune donnée. Sans ce drapeau, ils afficheraient « aucun
   * résultat de ce module pour … », ce qui se lit comme un bâtiment sans
   * résultat plutôt que comme un aperçu. Il sert aussi à porter, **à l'endroit
   * où l'administrateur pose l'élément**, la phrase qui compte : poser cet
   * élément ouvre la lecture du module à tous les membres du groupe.
   */
  @Input() apercu = false;

  sortedElements: CardElement[] = [];

  /** L'état des conseils, par identifiant d'élément de gabarit. */
  etatsConseils: Record<string, EtatConseils> = {};

  /**
   * Les axes de notation écartés du graphique faute d'évaluation, par
   * conteneur. *Une absence silencieuse est un mensonge* : la sentinelle `-1`
   * ne se dessine pas, elle se compte et se nomme sous le graphique — donc
   * aussi dans le HTML autonome et dans le PDF, qui clonent le DOM.
   */
  nonEvalues: Record<string, { reel: string[]; potentiel: string[] }> = {};

  /**
   * Messages d'état vide, indexés par l'identifiant du conteneur de graphique.
   * Rendu par le gabarit (`.ui-state ui-state--empty`) et non plus par
   * `innerHTML`, qui échappait à l'encapsulation de la feuille du composant.
   */
  emptyMessages: Record<string, string> = {};

  private chartsNeedRender = true;
  /** Résolue une fois que tous les graphiques Plotly de la fiche ont fini de se dessiner. */
  private renderPromise: Promise<void> = Promise.resolve();

  constructor(
    private sanitizer: DomSanitizer,
    private cdr: ChangeDetectorRef,
    private elementRef: ElementRef<HTMLElement>,
    private exportService: ExportService,
    private formulaService: FormulaService,
    private moduleBlocksService: ModuleBlocksService
  ) {}

  ngOnInit() {
    this.sortElements();
    // Pas de chargement ici : `ngOnChanges` précède `ngOnInit` dès qu'une
    // entrée est liée, et la signature empêche de redemander deux fois la
    // même chose.
    this.chargerTousLesConseils();
    this.chargerLesBlocsDeModule();
  }

  ngOnChanges(changes: SimpleChanges) {
    if (changes['template'] || changes['building']) {
      this.sortElements();
      this.chartsNeedRender = true;
      // Les fermetures de couleur de flux sont mémorisées par élément : un
      // changement de bâtiment change les valeurs, donc les couleurs.
      this.couleursFlux = {};
    }
    if (changes['template'] || changes['building'] || changes['groupId']
        || changes['kindId'] || changes['batIdPot'] || changes['availableParams']) {
      this.chargerTousLesConseils();
    }
    if (changes['template'] || changes['building'] || changes['groupId']) {
      this.chargerLesBlocsDeModule();
    }
  }

  ngAfterViewChecked() {
    if (this.chartsNeedRender && this.sortedElements.length > 0) {
      this.chartsNeedRender = false;
      // Résolu seulement une fois les graphiques Plotly effectivement dessinés (pas
      // seulement planifiés) : c'est ce que l'export attend avant de capturer la fiche.
      this.renderPromise = new Promise<void>(resolve => {
        setTimeout(() => {
          this.renderAllPlotlyCharts()
            .then(() => this.attendreLesGraphiquesDeModule())
            .then(resolve);
        }, 150);
      });
    }
  }

  // ── Tri et helpers DOM ──────────────────────────────────────────────────

  /**
   * Un gabarit sans élément ne donnait AUCUN message : `sortElements` sortait
   * en silence et la fiche se réduisait à une grille vide — une carte
   * d'identité qui « n'affiche plus rien », sans que rien ne dise pourquoi.
   * Le cas arrive dès que la colonne `usergroup.template` porte autre chose
   * qu'un gabarit de carte (un gabarit de tableau de bord, un `{}` laissé par
   * un essai, un JSON tronqué). Le parent retombe sur le gabarit par défaut
   * quand il le peut ; ici, on le DIT au lieu de rendre du blanc.
   */
  get templateIsEmpty(): boolean {
    return this.sortedElements.length === 0;
  }

  /**
   * Types d'éléments que le gabarit demande et que la fiche ne sait pas
   * dessiner. Chaque `*ngIf` du gabarit teste un type connu : un type inconnu
   * ne déclenche aucune branche et laisse une case VIDE, sans le moindre
   * signe. C'est ce qui arrive si la colonne `usergroup.template` reçoit un
   * gabarit d'une autre page — le tableau de bord, par exemple, dont les
   * éléments portent d'autres types. Les nommer coûte une ligne et épargne
   * une enquête.
   */
  get unknownElementTypes(): string[] {
    // Les neuf types d'éléments de module sont reconnus par `estElementDeModule`
    // et non recopiés ici : recopier la liste ferait d'un ajout de type un
    // avertissement « type inconnu » sur un élément que la fiche dessine
    // pourtant.
    const connus = ['html', 'image', 'plotly_radar', 'advice', 'alert'];
    return [...new Set(
      this.sortedElements
        .filter(el => !estElementDeModule(el))
        .map(el => el.type as string)
        .filter(t => !connus.includes(t))
    )];
  }

  private sortElements() {
    const elements = this.template?.elements;
    if (!Array.isArray(elements)) {
      this.sortedElements = [];
      return;
    }
    this.sortedElements = [...elements].sort((a, b) =>
      a.position.order !== b.position.order
        ? a.position.order - b.position.order
        : a.position.col - b.position.col
    );
  }

  getGridStyle(): object {
    const t = this.template.card;
    return {
      display: 'grid',
      'grid-template-columns': `repeat(${t.grid_cols}, 1fr)`,
      gap: `${t.gap_px}px`,
      'max-width': `${t.max_width_px}px`,
      // Jeton et non `#fff` : une fiche sans couleur déclarée suit le thème,
      // mode sombre compris.
      background: t.background_color ?? 'var(--p-content-background)',
      'border-radius': `${t.border_radius_px ?? 12}px`,
      padding: `${t.padding_px ?? 20}px`
    };
  }

  getElementStyle(el: CardElement): object {
    return { 'grid-column': `${el.position.col} / span ${el.position.col_span}` };
  }

  getRadarContainerId(el: PlotlyRadarCardElement): string {
    return `radar-${this.cardIndex}-${el.id}`;
  }

  // ── Casts pour le template ──────────────────────────────────────────────
  asHtml(el: CardElement):   HtmlCardElement        { return el as HtmlCardElement; }
  asImage(el: CardElement):  ImageCardElement       { return el as ImageCardElement; }
  asRadar(el: CardElement):  PlotlyRadarCardElement { return el as PlotlyRadarCardElement; }
  asAdvice(el: CardElement): AdviceCardElement      { return el as AdviceCardElement; }
  asAlert(el: CardElement):  AlertCardElement       { return el as AlertCardElement; }
  /**
   * Un élément de module, réduit à ce que les neuf types ont en commun.
   *
   * `title`, `height_px` et `show_export` sont portés par
   * `BaseModuleCardElement` : ils se lisent donc sur l'union, et le gabarit
   * n'a pas besoin d'en savoir plus pour poser un titre et une hauteur.
   *
   * **Les réglages propres à un type ne passent PAS par ici.** Lire
   * `montrer_legende` sur une union de neuf interfaces est une erreur sous
   * `strictTemplates`, et la contourner par un index permissif en serait une
   * autre : `noPropertyAccessFromIndexSignature` l'interdit, et un index
   * permissif aurait surtout laissé passer les fautes de frappe — un
   * `montrer_legend` sans `e` se serait lu `undefined`, donc « ne pas
   * montrer », silencieusement. Chaque réglage se lit par une méthode nommée
   * (`montrerLegende`, `affichageDe`…), qui fait le cast dans le TypeScript où
   * le type est vérifié.
   */
  asModule(el: CardElement): ModuleCardElement { return el as ModuleCardElement; }

  /** Exposé au gabarit : une fonction importée n'est pas un membre du composant. */
  estElementDeModule = estElementDeModule;

  // ── Les réglages d'un élément de module, lus une fois et typés ───────────

  /** « tuiles » / « tableau » / « graphique » selon le type ; `null` si le type
   *  n'a pas de réglage d'affichage. */
  affichageDe(el: CardElement): string | null {
    switch (el.type) {
      case 'pr_gains':         return (el as PrGainsCardElement).affichage;
      case 'pr_degres_heures': return (el as PrDegresHeuresCardElement).affichage ?? 'graphique';
      case 'bt_besoins':       return (el as BtBesoinsCardElement).affichage ?? 'tuiles';
      case 'bt_meteo':         return (el as BtMeteoCardElement).affichage;
      default:                 return null;
    }
  }

  /** Le bandeau « résultat périmé ». Montré par défaut : un besoin périmé ne
   *  décrit plus le bâtiment, et le taire est pire que de ne rien afficher. */
  montrerPeremption(el: CardElement): boolean {
    if (el.type !== 'bt_besoins') { return true; }
    return (el as BtBesoinsCardElement).montrer_peremption !== false;
  }

  montrerLegende(el: CardElement): boolean {
    if (el.type !== 'bt_flux') { return true; }
    return (el as BtFluxCardElement).montrer_legende !== false;
  }

  montrerBilan(el: CardElement): boolean {
    return el.type === 'bt_besoins' && (el as BtBesoinsCardElement).montrer_bilan === true;
  }

  montrerQualiteModele(el: CardElement): boolean {
    return el.type === 'pr_gains' && (el as PrGainsCardElement).montrer_qualite_modele === true;
  }

  montrerConvergence(el: CardElement): boolean {
    return el.type === 'bt_sol' && (el as BtSolCardElement).montrer_convergence === true;
  }

  // ── Blocs de module ─────────────────────────────────────────────────────
  //
  // Les neuf éléments de module ne lisent pas des colonnes du parc : ils lisent
  // les résultats des Performances réelles et du Bilan thermique, par
  // `/v1/fichemodulesget`. Un seul appel rend tous les blocs que le template du
  // groupe déclare, et la requête n'en nomme aucun — c'est le modèle
  // d'autorisation (`display/capacites.py`) : poser l'élément EST l'ouverture
  // de l'accès.
  //
  // Les composants de dessin sont ceux des pages des modules :
  // `app-mesh-viewer` pour le flux par paroi et l'enveloppe, `app-tb-legend`
  // pour l'échelle de couleur, ECharts pour les courbes. Rien n'est redessiné
  // à la main — un second dégradé de flux donnerait deux cartes qui ne
  // s'accordent pas sur ce que « rouge » veut dire.

  /** La réponse du serveur, ou `null` tant que rien n'a été demandé. */
  blocsModules: ReponseBlocsFiche | null = null;
  chargementBlocs = false;
  /** L'appel a échoué (réseau, 403) : à dire, pas à taire. */
  erreurBlocs = '';

  /** Signature de la dernière demande, pour ne pas redemander la même chose. */
  private signatureBlocs = '';

  /** Vrai si ce gabarit porte au moins un élément de module. */
  get aDesElementsDeModule(): boolean {
    return this.sortedElements.some(el => estElementDeModule(el));
  }

  private chargerLesBlocsDeModule(): void {
    // L'aperçu de l'éditeur ne demande rien : il travaille sur un bâtiment
    // fictif, et un aperçu n'a pas à déclencher une lecture de module — ni le
    // trafic, ni la trace d'accès qui va avec.
    if (this.apercu || !this.aDesElementsDeModule || this.groupId === null || !this.building) {
      this.blocsModules = null;
      this.signatureBlocs = '';
      return;
    }
    const batId = this.building.id;
    if (batId === null || batId === undefined) {
      // Sans identifiant de ligne, le serveur ne peut pas retrouver l'étude.
      // Le dire : une fiche muette passerait pour une panne.
      this.erreurBlocs = "Ce bâtiment n'a pas d'identifiant de ligne : les blocs "
        + 'de module ne peuvent pas être demandés.';
      this.blocsModules = null;
      return;
    }
    const signature = `${this.groupId}|${batId}|${this.sortedElements
      .filter(el => estElementDeModule(el)).map(el => el.type).sort().join(',')}`;
    if (signature === this.signatureBlocs) { return; }
    this.signatureBlocs = signature;

    this.chargementBlocs = true;
    this.erreurBlocs = '';
    this.moduleBlocksService.blocsDeLaFiche(this.groupId, batId).subscribe({
      next: reponse => {
        this.blocsModules = reponse;
        this.chargementBlocs = false;
        this.chartsNeedRender = true;
        this.cdr.markForCheck();
      },
      error: err => {
        this.chargementBlocs = false;
        // La signature est remise à zéro : une erreur de réseau doit pouvoir
        // être retentée, là où une réponse reçue n'a pas à l'être.
        this.signatureBlocs = '';
        this.erreurBlocs = err?.error?.error
          ?? 'Les résultats des modules sont injoignables pour ce bâtiment.';
        this.cdr.markForCheck();
      },
    });
  }

  /**
   * Ce qu'il y a à montrer pour cet élément : son bloc, un refus, ou une erreur.
   *
   * Les trois se rendent, et aucun ne se rend par un blanc. Un `refus` sur un
   * élément présent à l'écran signale que le miroir des noms de blocs
   * (`BLOC_DE_L_ELEMENT_DE_FICHE`) a divergé du serveur : l'afficher le fait
   * voir au lieu de le laisser passer pour un bâtiment sans données.
   */
  blocDeLElement(el: CardElement): { donnees: any | null; refus: string | null; erreur: string | null } {
    return blocDe(this.blocsModules, el.type as string, BLOC_DE_L_ELEMENT_DE_FICHE);
  }

  /** Les données du bloc de cet élément, ou `null`. Raccourci de gabarit. */
  donneesDe(el: CardElement): any | null {
    return this.blocDeLElement(el).donnees;
  }

  // ── Courbes ECharts des blocs de module ─────────────────────────────────

  /**
   * Options communes à toutes les courbes de module.
   *
   * Le fond est laissé **transparent** : c'est le thème de l'application qui
   * pose la couleur, et un fond en dur serait faux en mode sombre. L'export,
   * lui, impose un fond blanc au moment de la capture
   * (`ExportService.snapshot`), parce qu'un PNG transparent posé sur un PDF
   * blanc perdrait les étiquettes claires.
   */
  private socleEcharts(): Record<string, any> {
    return {
      backgroundColor: 'transparent',
      textStyle: { color: this.jeton('--p-text-color') || undefined },
      grid: { left: 56, right: 24, top: 36, bottom: 44, containLabel: true },
      tooltip: { trigger: 'axis' },
      legend: { top: 0 },
    };
  }

  /** Courbe des relevés mensuels d'un compteur par série. */
  optionReleves(el: CardElement): EChartsCoreOption | null {
    const bloc = this.donneesDe(el);
    const mensuel: any[] = bloc?.mensuel ?? [];
    if (!mensuel.length) { return null; }
    const reglage = el as PrRelevesCardElement;
    const compteurs: any[] = bloc?.compteurs ?? [];
    const libelle = (id: number) => {
      const c = compteurs.find(x => x.id === id);
      return c ? `${c.meter_type}${c.meter_ref ? ' ' + c.meter_ref : ''}` : `Compteur ${id}`;
    };

    // `meter_types` : les types de compteurs montrés. Absent = tous. Le filtre
    // est appliqué ICI et non côté serveur, parce qu'il ne change pas le
    // volume transmis — un même bloc nourrit plusieurs éléments réglés
    // différemment, et le serveur n'a pas à trancher pour eux.
    const typesVoulus = reglage.meter_types;
    const retenus = typesVoulus
      ? new Set(compteurs.filter(c => typesVoulus.includes(c.meter_type)).map(c => c.id))
      : null;
    const lignes = retenus ? mensuel.filter(l => retenus.has(l.meter_id)) : mensuel;
    if (!lignes.length) { return null; }

    // `mois` : nombre de mois montrés, les plus récents. Le serveur borne déjà
    // à 120 mois par compteur ; ce réglage resserre l'affichage sans second
    // appel.
    let mois = [...new Set(lignes.map(l => `${l.year}-${String(l.month).padStart(2, '0')}`))].sort();
    if (reglage.mois && reglage.mois < mois.length) {
      mois = mois.slice(-reglage.mois);
    }
    const gardes = new Set(mois);

    const parCompteur = new Map<number, Map<string, number>>();
    for (const l of lignes) {
      const cle = `${l.year}-${String(l.month).padStart(2, '0')}`;
      if (!gardes.has(cle)) { continue; }
      if (!parCompteur.has(l.meter_id)) { parCompteur.set(l.meter_id, new Map()); }
      parCompteur.get(l.meter_id)!.set(cle, l.value);
    }
    return {
      ...this.socleEcharts(),
      xAxis: { type: 'category', data: mois },
      yAxis: { type: 'value', name: 'kWh' },
      series: [...parCompteur.entries()].map(([id, valeurs]) => ({
        name: libelle(id),
        type: 'line',
        smooth: false,
        // `null` et non `0` pour un mois sans relevé : un trou doit se voir
        // comme un trou. Zéro se lirait comme une consommation nulle.
        data: mois.map(m => valeurs.get(m) ?? null),
        connectNulls: false,
      })),
    };
  }

  /**
   * Le **tableau** des relevés, borné par `max_lignes`.
   *
   * C'est la forme demandée à l'origine (« Tableau des relevés ») ; la courbe
   * l'accompagne. Le contenu suit l'agrégation : les totaux mensuels, ou les
   * relevés point par point quand l'élément demande le brut — auquel cas le
   * tableau est le seul endroit où ce brut se voit, une courbe de cinquante
   * mille points ne montrant rien de plus que celle de douze.
   *
   * La borne par défaut est volontairement basse : une fiche imprimée avec
   * sept cents lignes de relevés n'est pas une fiche. Le compte des lignes
   * masquées est rendu avec, parce qu'un tableau tronqué en silence se lit
   * comme un tableau complet.
   */
  lignesDesReleves(el: CardElement): {
    lignes: { compteur: string; date: string; valeur: number }[];
    total: number;
    masquees: number;
  } {
    const bloc = this.donneesDe(el);
    const reglage = el as PrRelevesCardElement;
    const compteurs: any[] = bloc?.compteurs ?? [];
    const nomDe = (id: number) => {
      const c = compteurs.find(x => x.id === id);
      return c ? `${c.meter_type}${c.meter_ref ? ' ' + c.meter_ref : ''}` : `Compteur ${id}`;
    };

    const typesVoulus = reglage.meter_types;
    const retenus = typesVoulus
      ? new Set(compteurs.filter(c => typesVoulus.includes(c.meter_type)).map(c => c.id))
      : null;
    const garde = (meterId: number) => !retenus || retenus.has(meterId);

    let brutes: { compteur: string; date: string; valeur: number }[];
    if (reglage.agregation === 'brut' && Array.isArray(bloc?.brut)) {
      brutes = (bloc.brut as any[])
        .filter(l => garde(l.meter_id))
        .map(l => ({ compteur: nomDe(l.meter_id), date: String(l.dt ?? ''), valeur: l.value }));
    } else {
      brutes = ((bloc?.mensuel ?? []) as any[])
        .filter(l => garde(l.meter_id))
        .map(l => ({
          compteur: nomDe(l.meter_id),
          date: `${l.year}-${String(l.month).padStart(2, '0')}`,
          valeur: l.value,
        }));
    }
    // Les plus récentes : un tableau tronqué doit garder la fin de la série,
    // pas son début — c'est l'état actuel du bâtiment qui est lu.
    brutes.sort((a, b) => (a.date === b.date ? a.compteur.localeCompare(b.compteur)
                                             : a.date.localeCompare(b.date)));
    const borne = reglage.max_lignes ?? 200;
    const lignes = brutes.slice(-borne);
    return { lignes, total: brutes.length, masquees: brutes.length - lignes.length };
  }

  /** Gains : mesuré contre théorique, mois par mois, sur l'année retenue. */
  optionGains(el: CardElement): EChartsCoreOption | null {
    const bloc = this.donneesDe(el);
    const resultats: any[] = bloc?.resultats ?? [];
    if (!resultats.length) { return null; }
    const demandee = (el as PrGainsCardElement).annee;
    const annees = [...new Set(resultats.map(r => r.work_year))].sort();
    // « derniere » suit le parc sans retoucher le template chaque année : c'est
    // le défaut, et il vaut mieux que de figer 2024 dans un gabarit.
    const annee = demandee === undefined || demandee === 'derniere'
      ? annees[annees.length - 1] : demandee;
    const retenus = resultats.filter(r => r.work_year === annee);
    if (!retenus.length) { return null; }
    const mois = [...new Set(retenus.map(r => r.work_month))].sort((a, b) => a - b);
    const somme = (lignes: any[], colonne: string) => mois.map(m => lignes
      .filter(r => r.work_month === m)
      .reduce((t, r) => t + (typeof r[colonne] === 'number' ? r[colonne] : 0), 0));

    // `par_compteur` : une série de gain par compteur au lieu de leur somme.
    // Sur un bâtiment qui porte un compteur de gaz et un d'électricité, la
    // somme cache qu'un seul des deux progresse — et c'est précisément ce
    // qu'une analyse de performance cherche à voir.
    const compteurs: any[] = this.donneesDe(el)?.modeles ?? [];
    const nomDe = (id: number) => {
      const m = compteurs.find(x => x.meter_id === id);
      return m ? (m.meter_ref || `${m.fluid_type} ${id}`) : `Compteur ${id}`;
    };
    const series: any[] = [
      { name: `Mesuré ${annee}`, type: 'bar', data: somme(retenus, 'actual_kwh') },
      { name: `Théorique ${annee}`, type: 'bar', data: somme(retenus, 'theoretical_kwh') },
    ];
    if ((el as PrGainsCardElement).par_compteur) {
      for (const meterId of [...new Set(retenus.map(r => r.meter_id))].sort()) {
        series.push({
          name: `Gain — ${nomDe(meterId)}`,
          type: 'line',
          data: somme(retenus.filter(r => r.meter_id === meterId), 'gain_kwh'),
        });
      }
    } else {
      series.push({ name: 'Gain', type: 'line', data: somme(retenus, 'gain_kwh') });
    }

    return {
      ...this.socleEcharts(),
      xAxis: { type: 'category', data: mois.map(m => String(m)), name: 'Mois' },
      yAxis: { type: 'value', name: 'kWh' },
      series,
    };
  }

  /**
   * Les modes de degrés-heures que l'élément demande, en clés du serveur.
   *
   * L'élément parle français (`chauffage`), la table stocke `heating` : la
   * correspondance est faite ici, une fois, plutôt que renommée côté serveur —
   * renommer y désaccorderait la réponse de la table qui la produit.
   */
  modesDesDegresHeures(el: CardElement): string[] {
    const mode = (el as PrDegresHeuresCardElement).mode;
    if (mode === 'chauffage') { return ['heating']; }
    if (mode === 'refroidissement') { return ['cooling']; }
    return ['heating', 'cooling'];
  }

  private libelleDuMode(mode: string): string {
    return mode === 'cooling' ? 'Refroidissement' : 'Chauffage';
  }

  /** Les lignes du tableau et des tuiles de degrés-heures.
   *
   *  Le total d'une sonde est la **somme de ses mois** ; le total d'un mode est
   *  le **maximum de ses sondes**, jamais leur somme : additionner les
   *  degrés-heures de deux pièces ne décrit rien. Même règle que la colonne du
   *  parc `PR Degrés-heures … maximal`. */
  totauxDesDegresHeures(el: CardElement): {
    mode: string; libelle: string; sondes: { id: number; total: number }[]; maximum: number;
  }[] {
    const resultats: any[] = this.donneesDe(el)?.resultats ?? [];
    return this.modesDesDegresHeures(el).map(mode => {
      const duMode = resultats.filter(r => r.mode === mode);
      const parSonde = new Map<number, number>();
      for (const r of duMode) {
        if (typeof r.dh !== 'number') { continue; }
        parSonde.set(r.meter_id, (parSonde.get(r.meter_id) ?? 0) + r.dh);
      }
      const sondes = [...parSonde.entries()]
        .map(([id, total]) => ({ id, total: Math.round(total * 10) / 10 }))
        .sort((a, b) => b.total - a.total);
      return {
        mode,
        libelle: this.libelleDuMode(mode),
        sondes,
        maximum: sondes.length ? sondes[0].total : 0,
      };
    }).filter(m => m.sondes.length);
  }

  /** Degrés-heures mensuels, une série par sonde, pour les modes demandés. */
  optionDegresHeures(el: CardElement): EChartsCoreOption | null {
    const tous: any[] = this.donneesDe(el)?.resultats ?? [];
    const modes = new Set(this.modesDesDegresHeures(el));
    const resultats = tous.filter(r => modes.has(r.mode));
    if (!resultats.length) { return null; }
    const mois = [...new Set(resultats.map(r => r.year_month))].sort();
    const series = new Map<string, Map<string, number>>();
    for (const r of resultats) {
      const cle = `${this.libelleDuMode(r.mode)} — sonde ${r.meter_id}`;
      if (!series.has(cle)) { series.set(cle, new Map()); }
      series.get(cle)!.set(r.year_month, r.dh);
    }
    return {
      ...this.socleEcharts(),
      xAxis: { type: 'category', data: mois },
      yAxis: { type: 'value', name: '°C·h' },
      series: [...series.entries()].map(([nom, valeurs]) => ({
        name: nom, type: 'line',
        data: mois.map(m => valeurs.get(m) ?? null),
        connectNulls: false,
      })),
    };
  }

  /** Les trois courbes journalières de la série météo. */
  optionMeteo(el: CardElement): EChartsCoreOption | null {
    const bloc = this.donneesDe(el);
    const daily = bloc?.daily;
    if (!daily?.dates?.length) { return null; }
    const demandees: string[] = (el as BtMeteoCardElement).courbes
      ?? ['t_min', 't_mean', 't_max'];
    const libelles: Record<string, string> = {
      t_min: 'Minimale', t_mean: 'Moyenne', t_max: 'Maximale',
    };
    return {
      ...this.socleEcharts(),
      xAxis: { type: 'category', data: daily.dates },
      yAxis: { type: 'value', name: '°C' },
      dataZoom: [{ type: 'inside' }, { type: 'slider' }],
      series: demandees
        .filter(cle => Array.isArray(daily[cle]))
        .map(cle => ({ name: libelles[cle] ?? cle, type: 'line', data: daily[cle], showSymbol: false })),
    };
  }

  /**
   * La colonne de sol : une courbe de température par profondeur, dans le temps.
   *
   * C'est la grille que le calcul produit (`ground.daily_grid`, décision D19) :
   * `{depths_m, days, t_c}`, où `t_c[i]` est la série journalière à la
   * profondeur `depths_m[i]`. Ce n'est **pas** un profil de température par
   * profondeur à un instant donné — la lecture utile est l'amortissement de
   * l'onde annuelle quand on descend, et elle ne se voit que dans le temps.
   */
  optionSol(el: CardElement): EChartsCoreOption | null {
    const ground = this.donneesDe(el)?.ground;
    const grille = ground?.daily;
    const profondeurs: number[] = grille?.depths_m ?? [];
    const series: number[][] = grille?.t_c ?? [];
    if (!profondeurs.length || !series.length) { return null; }
    const jours = Array.from({ length: grille.days ?? series[0].length },
                             (_, i) => String(i + 1));
    return {
      ...this.socleEcharts(),
      xAxis: { type: 'category', data: jours, name: 'Jour' },
      yAxis: { type: 'value', name: '°C' },
      dataZoom: [{ type: 'inside' }, { type: 'slider' }],
      series: profondeurs.map((profondeur, i) => ({
        name: `${profondeur} m`,
        type: 'line',
        showSymbol: false,
        data: series[i] ?? [],
      })),
    };
  }

  // ── Flux par paroi et enveloppe : réemploi de `app-mesh-viewer` ──────────

  /** La saison que l'élément demande, ramenée à une clé du serveur. */
  /**
   * La saison affichée pour cet élément.
   *
   * `hiver` et `ete` la figent — c'est ce qu'attend une fiche imprimée.
   * `bascule` rend le contrôle segmenté de la page du module : l'état vit ici,
   * par élément, et part de l'hiver. Sans cet état, « bascule » retombait sur
   * l'hiver sans que rien ne permette de voir l'été : un réglage déclaré,
   * éditable, et sans effet.
   */
  saisonDuFlux(el: CardElement): 'winter' | 'summer' {
    const reglage = (el as BtFluxCardElement).saison;
    if (reglage === 'ete') { return 'summer'; }
    if (reglage === 'bascule') {
      return this.saisonsBascule[el.id] ?? 'winter';
    }
    return 'winter';
  }

  /** Vrai si cet élément porte le contrôle segmenté hiver/été. */
  fluxEnBascule(el: CardElement): boolean {
    return (el as BtFluxCardElement).saison === 'bascule';
  }

  basculerLaSaison(el: CardElement, saison: 'winter' | 'summer') {
    this.saisonsBascule[el.id] = saison;
    // La mémoïsation des couleurs est indexée par saison : il n'y a donc rien
    // à purger. Le maillage, lui, est commun aux deux saisons et arrive dans
    // la même réponse — la bascule ne redemande rien au serveur.
  }

  private saisonsBascule: Record<string, 'winter' | 'summer'> = {};

  /** Le maillage du flux, tel que le CALCUL l'a produit — jamais l'enveloppe
   *  actuelle, qui a pu changer depuis. */
  maillageDuFlux(el: CardElement): { vertices: number[][]; triangles: any[] } {
    const mesh = this.donneesDe(el)?.mesh;
    return { vertices: mesh?.vertices ?? [], triangles: mesh?.triangles ?? [] };
  }

  /** L'échelle de la saison affichée, pour la légende partagée du module. */
  echelleDuFlux(el: CardElement): any | null {
    return this.donneesDe(el)?.[this.saisonDuFlux(el)]?.scale ?? null;
  }

  /**
   * La couleur d'un triangle, par la MÊME fonction que la page du module.
   *
   * Rendue en fermeture parce que `app-mesh-viewer` attend une fonction
   * `(index) => couleur` : la rebâtir à chaque appel du gabarit relirait les
   * variables CSS pour chaque triangle, soit des milliers de
   * `getComputedStyle`. La fermeture les résout une fois par élément.
   */
  couleurDuFlux(el: CardElement): (index: number) => string {
    const saison = this.saisonDuFlux(el);
    // La clé porte la SAISON : sans elle, une bascule hiver→été rendrait la
    // fermeture mémorisée de l'hiver, et la carte garderait ses couleurs
    // d'hiver sous une légende d'été.
    const cle = `${this.moduleContainerId(el)}-${saison}`;
    const memo = this.couleursFlux[cle];
    if (memo) { return memo; }
    const bloc = this.donneesDe(el);
    const valeurs: number[] = bloc?.[saison]?.values ?? [];
    const echelle = bloc?.[saison]?.scale;
    const racine = this.elementRef.nativeElement.querySelector('.tb-theme')
      ?? this.elementRef.nativeElement;
    const arrets = resolveFluxStops(racine, saison);
    const fonction = (index: number) =>
      echelle ? fluxColor(valeurs[index] ?? 0, echelle, arrets.stops, arrets.above) : '--border';
    this.couleursFlux[cle] = fonction;
    return fonction;
  }

  private couleursFlux: Record<string, (index: number) => string> = {};

  montrerSondesEcartees(el: CardElement): boolean {
    return el.type === 'pr_degres_heures'
      && (el as PrDegresHeuresCardElement).montrer_sondes_ecartees === true;
  }

  /**
   * Les sondes que le calcul écarte, pour les modes demandés, dédoublonnées.
   *
   * Une sonde extérieure est écartée des **deux** modes : la lister deux fois
   * ferait croire à deux sondes. Les motifs des deux modes sont fusionnés sur
   * la même sonde, ce qui donne la phrase complète.
   */
  sondesEcartees(el: CardElement): { meter_id: number; motifs: string[] }[] {
    const parMode = this.donneesDe(el)?.sondes_ecartees ?? {};
    const fusion = new Map<number, Set<string>>();
    for (const mode of this.modesDesDegresHeures(el)) {
      for (const sonde of (parMode[mode] ?? [])) {
        if (!fusion.has(sonde.meter_id)) { fusion.set(sonde.meter_id, new Set()); }
        for (const motif of sonde.motifs ?? []) { fusion.get(sonde.meter_id)!.add(motif); }
      }
    }
    return [...fusion.entries()]
      .map(([meter_id, motifs]) => ({ meter_id, motifs: [...motifs] }))
      .sort((a, b) => a.meter_id - b.meter_id);
  }

  montrerClimat(el: CardElement): boolean {
    return el.type === 'pr_gains' && (el as PrGainsCardElement).montrer_climat === true;
  }

  /** Les DJU et DJF mensuels, pour le tableau sous les gains. */
  climatDesGains(el: CardElement): { periode: string; dju: number | null; djf: number | null }[] {
    const lignes: any[] = this.donneesDe(el)?.climat ?? [];
    const parMois = new Map<string, { dju: number | null; djf: number | null }>();
    for (const l of lignes) {
      const cle = `${l.year}-${String(l.month).padStart(2, '0')}`;
      const entree = parMois.get(cle) ?? { dju: null, djf: null };
      if (l.grandeur === 'dju') { entree.dju = l.value; }
      if (l.grandeur === 'djf') { entree.djf = l.value; }
      parMois.set(cle, entree);
    }
    return [...parMois.entries()]
      .sort((a, b) => a[0].localeCompare(b[0]))
      .map(([periode, v]) => ({ periode, ...v }));
  }

  /**
   * La couleur d'un triangle d'enveloppe, par famille de paroi.
   *
   * La famille est le préfixe du `group` que porte le triangle de l'enveloppe
   * **configurée** (`mur_sud` → `mur`). Un bâtiment validé mais pas configuré
   * n'en a pas : la coloration est alors uniforme, et le gabarit le dit plutôt
   * que d'inventer des familles.
   */
  colorerLesParois(el: CardElement): boolean {
    return el.type === 'bt_enveloppe'
      && (el as BtEnveloppeCardElement).colorer_parois === true;
  }

  couleurDeLaParoi(el: CardElement): (index: number) => string {
    const cle = `${this.moduleContainerId(el)}-parois`;
    const memo = this.couleursFlux[cle];
    if (memo) { return memo; }
    const triangles: any[] = this.donneesDe(el)?.maillage?.triangles ?? [];
    const colorer = this.colorerLesParois(el);
    const fonction = (index: number) => {
      if (!colorer) { return '--border'; }
      const famille = String(triangles[index]?.group ?? '').split('_')[0];
      return COULEURS_DES_PAROIS[famille] ?? '--border';
    };
    this.couleursFlux[cle] = fonction;
    return fonction;
  }

  /** Les familles de parois réellement présentes, pour la légende. */
  famillesDeParois(el: CardElement): string[] {
    if (!this.colorerLesParois(el)) { return []; }
    const triangles: any[] = this.donneesDe(el)?.maillage?.triangles ?? [];
    const familles = new Set<string>();
    for (const t of triangles) {
      const famille = String(t?.group ?? '').split('_')[0];
      if (famille && COULEURS_DES_PAROIS[famille]) { familles.add(famille); }
    }
    return [...familles].sort();
  }

  couleurDeLaFamille(famille: string): string {
    return `var(${COULEURS_DES_PAROIS[famille] ?? '--border'})`;
  }

  /** Vrai si l'enveloppe reçue est celle qui a été configurée. */
  enveloppeConfiguree(el: CardElement): boolean {
    return this.donneesDe(el)?.configuree === true;
  }

  /**
   * Le maillage du bâtiment étudié.
   *
   * Lu sur `bloc.maillage`, **jamais** sur `bloc.scene.envelope` :
   * `describe_environment` rend cette dernière vide par construction (elle
   * pèserait autant que les objets une seconde fois), si bien qu'un renderer
   * qui la lirait n'afficherait jamais rien — sans erreur pour le dire.
   */
  maillageDeLEnveloppe(el: CardElement): { vertices: number[][]; triangles: any[] } {
    const maillage = this.donneesDe(el)?.maillage;
    return { vertices: maillage?.vertices ?? [], triangles: maillage?.triangles ?? [] };
  }

  /** Les objets de la scène d'environnement, si le template l'a demandée. */
  objetsDeLaScene(el: CardElement): any[] {
    return this.donneesDe(el)?.scene?.objects ?? [];
  }

  /** La vue demandée : enveloppe du bâtiment, scène complète, ou les deux. */
  vueDeLEnveloppe(el: CardElement): string {
    return (el as BtEnveloppeCardElement).vue ?? 'enveloppe';
  }

  /**
   * Le résumé météo en cinq nombres, pour l'affichage en tuiles.
   *
   * Cinq nombres et pas un tableau : le schéma ne propose d'ailleurs pas
   * « tableau » pour cet élément, parce qu'une colonne de cinq lignes se lit
   * moins bien que cinq tuiles.
   */
  resumeMeteo(el: CardElement): { libelle: string; valeur: number }[] {
    const resume = this.donneesDe(el)?.summary;
    if (!resume) { return []; }
    const libelles: [string, string][] = [
      ['t_mean_c', 'Température moyenne (°C)'],
      ['t_min_c', 'Minimale (°C)'],
      ['t_max_c', 'Maximale (°C)'],
      ['ghi_kwh_m2', 'Ensoleillement global (kWh/m²)'],
      ['days', 'Jours couverts'],
    ];
    return libelles
      .filter(([cle]) => typeof resume[cle] === 'number')
      .map(([cle, libelle]) => ({ libelle, valeur: resume[cle] }));
  }

  // ── Besoins et qualité : des tableaux, pas des graphiques ───────────────

  /**
   * Les indicateurs de besoins à montrer, dans l'ordre du template.
   *
   * `indicateurs: 'auto'` prend tous ceux que le résultat porte. Un indicateur
   * demandé et absent n'est **pas** rendu à zéro : il est omis, et le compte
   * d'omissions se dit sous la tuile. Zéro se lirait comme « besoin nul ».
   */
  indicateursDesBesoins(el: CardElement): { cle: string; libelle: string; valeur: number }[] {
    const bloc = this.donneesDe(el);
    const portes: Record<string, number> = bloc?.indicateurs ?? {};
    const demandes = (el as BtBesoinsCardElement).indicateurs;
    const cles: string[] = demandes === 'auto' || demandes === undefined
      ? Object.keys(portes) : (demandes as BtIndicateur[]);
    return cles
      .filter(cle => typeof portes[cle] === 'number')
      .map(cle => ({ cle, libelle: LIBELLES_INDICATEURS_BT[cle] ?? cle, valeur: portes[cle] }));
  }

  /** Les indicateurs demandés que le résultat ne porte pas. */
  indicateursAbsents(el: CardElement): string[] {
    const portes: Record<string, number> = this.donneesDe(el)?.indicateurs ?? {};
    const demandes = (el as BtBesoinsCardElement).indicateurs;
    if (demandes === 'auto' || demandes === undefined) { return []; }
    return (demandes as string[])
      .filter(cle => typeof portes[cle] !== 'number')
      .map(cle => LIBELLES_INDICATEURS_BT[cle] ?? cle);
  }

  /**
   * Les résultats de contrôle qualité, groupés par vérification.
   *
   * Un compteur sans ligne pour une vérification n'apparaît pas : « non
   * testé » et « valide » sont deux états différents, et les confondre
   * présenterait comme sain un capteur que personne n'a regardé.
   */
  qualiteParVerification(el: CardElement): { verification: string; valides: number; echecs: number; messages: string[] }[] {
    const tous: any[] = this.donneesDe(el)?.resultats ?? [];
    const reglage = el as PrQualiteCardElement;

    // `annees` : nombre d'années montrées, les plus récentes. Un parc porte
    // parfois dix ans de contrôles, et un échec de 2016 ne dit rien de l'état
    // actuel des capteurs.
    let resultats = tous;
    if (reglage.annees) {
      const annees = [...new Set(tous.map(r => Number(r.year)))]
        .filter(a => !Number.isNaN(a))
        .sort((a, b) => a - b)
        .slice(-reglage.annees);
      const gardes = new Set(annees);
      resultats = tous.filter(r => gardes.has(Number(r.year)));
    }

    const demandees = reglage.verifications;
    const noms: string[] = [...new Set(resultats.map(r => String(r.check_name)))]
      .filter(nom => !demandees || (demandees as string[]).includes(nom))
      .sort();
    return noms.map(nom => {
      const lignes = resultats.filter(r => r.check_name === nom);
      return {
        verification: nom,
        valides: lignes.filter(r => r.is_valid).length,
        echecs: lignes.filter(r => !r.is_valid).length,
        messages: reglage.montrer_messages
          ? [...new Set(lignes.filter(r => !r.is_valid).map(r => String(r.message || '')))]
            .filter(m => m !== '')
          : [],
      };
    });
  }

  // ── Résolution des champs ───────────────────────────────────────────────

  private resolveField(field: string): string | null {
    if (field === '$id_site')     return this.building.idSite;
    if (field === '$id_batiment') return this.building.idBatiment;
    if (field === '$id_section')  return this.building.idSection;

    if (field.startsWith('admin.')) {
      const key = field.substring(6) as keyof BuildingAdminData;
      return (this.building.adminData?.[key] as string | null) ?? null;
    }

    const val = this.building.actualValues[field];
    return val !== null && val !== undefined ? String(val) : null;
  }

  // ── HTML element ────────────────────────────────────────────────────────

  resolveHtml(el: HtmlCardElement): SafeHtml {
    let content = el.content;

    for (const fieldRef of el.fields) {
      let value = this.resolveField(fieldRef.field);

      // Le placeholder $id_section devient "[ - valeur]" si non vide
      if (fieldRef.field === '$id_section') {
        value = value ? ` - ${escapeHtml(value)}` : '';
      } else if (value !== null) {
        // TOUJOURS échapper la valeur. L'ancienne condition
        // `fieldRef.fallback?.includes('<') ? value : escapeHtml(value)`
        // n'échappait pas les valeurs des champs dont le REPLI contient du
        // HTML — or le template par défaut emploie `<em>Non renseigné</em>`
        // comme repli des huit données administratives, qui viennent d'un
        // import ou d'un formulaire (un CONTRIBUTEUR les écrit, un ADMIN les
        // regarde) et partaient donc dans bypassSecurityTrustHtml sans
        // échappement. Le fallback, lui, reste du HTML : il est rédigé par un
        // administrateur, et c'est le seul des deux qui l'est.
        value = escapeHtml(value);
      } else {
        // Sans couleur littérale : l'italique suffit à distinguer un repli, et
        // le texte suit alors la couleur du thème (donc le mode sombre).
        value = fieldRef.fallback ?? '<em>Non renseigné</em>';
      }

      content = content.split(fieldRef.placeholder).join(value);
    }

    return this.sanitizer.bypassSecurityTrustHtml(content);
  }

  // ── Image element ───────────────────────────────────────────────────────

  getImageSrc(el: ImageCardElement): string | null {
    return this.resolveField(el.field);
  }

  // ── Radar chart ─────────────────────────────────────────────────────────

  resolveRadarAxes(el: PlotlyRadarCardElement): { label: string; field: string }[] {
    if (el.config.axes === 'auto') {
      const pattern = el.config.auto_pattern
        ?? '^(NOTE|Note|note|QUOTE|Quote|quote|COTATION|Cotation|cotation)';
      const regex = new RegExp(pattern, 'i');
      return this.availableParams.noteParameters
        .filter(p => regex.test(p))
        .map(p => ({
          label: truncateLabel(
            applyLabelTransforms(p, el.config.auto_label_transforms),
            el.config.label_max_length
          ),
          field: p
        }));
    }
    // En mode explicite, appliquer quand même la troncature sur les labels
    return (el.config.axes as { label: string; field: string }[]).map(a => ({
      label: truncateLabel(a.label, el.config.label_max_length),
      field: a.field
    }));
  }

  // ── Advice element ──────────────────────────────────────────────────────

  resolveAdviceParams(el: AdviceCardElement): string[] {
    if (el.parameters === 'auto') {
      const params = this.availableParams.adviceParameters;
      // Fallback multi-kind (kind_id=-1) : les clés de actualAdvices ont un préfixe [Kind]
      if (params.length === 0 && Object.keys(this.building.actualAdvices).length > 0) {
        return Object.keys(this.building.actualAdvices);
      }
      const regex = new RegExp(el.auto_pattern ?? '^conseil', 'i');
      return params.filter(p => regex.test(p));
    }
    return el.parameters;
  }

  /**
   * L'état des conseils d'un élément, tel que le gabarit le lit.
   *
   * Rendu stable d'un cycle de détection à l'autre : la liste est calculée une
   * fois, à la réponse du serveur, et non à chaque appel du gabarit.
   */
  etatConseils(el: AdviceCardElement): EtatConseils {
    return this.etatsConseils[el.id] ?? ETAT_CONSEILS_VIDE;
  }

  /** Y a-t-il quelque chose à montrer — fiches, attente ou explication ? */
  hasAdvices(el: AdviceCardElement): boolean {
    const etat = this.etatConseils(el);
    return etat.statut === 'chargement'
      || etat.applicables.length > 0
      || etat.nonApplicables.length > 0
      || etat.message !== '';
  }

  /** La signature de ce dont dépend l'inventaire : rien d'autre ne le relance. */
  private signatureConseils = '';

  private chargerTousLesConseils(): void {
    // Le bâtiment n'est pas encore lié : on ne demande rien, et la signature
    // reste inchangée pour que le prochain cycle reprenne le travail.
    if (!this.building) { return; }

    const elements = (this.template?.elements ?? [])
      .filter(el => el.type === 'advice') as AdviceCardElement[];
    if (elements.length === 0) {
      this.etatsConseils = {};
      this.signatureConseils = '';
      return;
    }

    const signature = [
      this.groupId, this.kindId, this.batIdPot, this.building?.id,
      elements.map(el => `${el.id}:${el.kind_id ?? ''}`).join(','),
    ].join('|');
    if (signature === this.signatureConseils) { return; }
    this.signatureConseils = signature;

    for (const el of elements) {
      this.chargerConseils(el);
    }
  }

  /**
   * Charge l'inventaire serveur des fiches de conseil pour un élément.
   *
   * **Ce qui a disparu.** Le grisage « non applicable à priori » se calculait
   * en découpant le HTML du bâtiment en `<div>` et en comparant ces chaînes,
   * caractère par caractère, à celles du jumeau `_POT`. Une mise en forme
   * servait de donnée ; et sans jumeau, rien n'était grisé — la cinquantaine
   * de recommandations que la méthode retient se présentait alors comme
   * entièrement active. L'inventaire identifie les fiches **par leur numéro**
   * et rend trois états, dont « on ne sait pas ».
   */
  private chargerConseils(el: AdviceCardElement): void {
    const kindId = (el.kind_id === undefined || el.kind_id === null
                    || el.kind_id === 'current') ? this.kindId : el.kind_id;

    if (this.groupId === null || this.groupId === undefined || this.groupId === -1
        || kindId === null || kindId === undefined || kindId === -1) {
      // Pas de méthode unique : l'inventaire est par kind, et le croisement de
      // tous les types n'en désigne aucun. On le dit, au lieu de présenter une
      // liste comme triée.
      this.etatsConseils[el.id] = this.conseilsEnTexte(el,
        'L\'inventaire des fiches se demande pour une méthode de calcul précise. '
        + 'La sélection courante n\'en désigne pas une seule : les recommandations '
        + 'sont affichées en texte, sans tri entre applicables et non applicables.');
      return;
    }

    this.etatsConseils[el.id] = {
      statut: 'chargement', applicables: [], nonApplicables: [],
      comparaisonImpossible: false, message: '', avertissements: [],
    };

    this.formulaService
      .getConseils(this.groupId, kindId, this.building?.id ?? null, this.batIdPot ?? null)
      .subscribe({
        next: reponse => {
          this.etatsConseils[el.id] = this.depuisInventaire(reponse, el);
          // `markForCheck` et non `detectChanges` : la fiche peut avoir été
          // détruite entre-temps (l'export fiche par fiche en crée et en
          // détruit une par bâtiment), et `detectChanges` sur une vue détruite
          // lève. Le cycle qui suit la réponse HTTP suffit à redessiner.
          this.cdr.markForCheck();
        },
        error: err => {
          console.error('Inventaire des conseils indisponible :', err);
          this.etatsConseils[el.id] = this.conseilsEnTexte(el,
            'L\'inventaire des fiches n\'a pas pu être chargé : les recommandations '
            + 'sont affichées en texte, sans tri entre applicables et non applicables.');
          this.cdr.markForCheck();
        },
      });
  }

  /** Les trois états de `applicable_a_priori`, et le troisième compte. */
  private depuisInventaire(reponse: ConseilsResponse, el: AdviceCardElement): EtatConseils {
    const applicables: FicheAffichable[] = [];
    const nonApplicables: FicheAffichable[] = [];
    let comparaisonImpossible = false;
    let fiches = 0;
    let retenueIndeterminee = 0;

    for (const colonne of reponse.colonnes_de_conseil ?? []) {
      for (const fiche of colonne.fiches ?? []) {
        fiches++;
        // `retenue === null` : le serveur n'a pas pu dire si cette fiche sort
        // pour ce bâtiment — catalogue illisible, ou bâtiment non demandé. Ce
        // n'est pas « elle ne sort pas ».
        if (fiche.retenue === null || fiche.retenue === undefined) {
          retenueIndeterminee++;
          continue;
        }
        if (fiche.retenue !== true) { continue; }
        const affichable = this.ficheAffichable(fiche);
        if (fiche.applicable_a_priori === false) {
          nonApplicables.push(affichable);
        } else {
          // `null` = « on ne sait pas », faute de jumeau. Jamais « applicable » :
          // la fiche reste dans la liste, et la liste annonce qu'elle n'est pas triée.
          if (fiche.applicable_a_priori === null) { comparaisonImpossible = true; }
          applicables.push(affichable);
        }
      }
    }

    if (applicables.length === 0 && nonApplicables.length === 0) {
      if (fiches > 0 && retenueIndeterminee === fiches) {
        // L'inventaire connaît les fiches mais n'a pas pu dire lesquelles
        // sortent. On le dit, et on montre la colonne du bâtiment en texte.
        return this.conseilsEnTexte(el,
          `L'inventaire décrit ${fiches} fiche(s) mais n'a pas pu dire lesquelles `
          + 'sortent pour ce bâtiment. Le contenu de sa colonne de conseils est '
          + 'affiché en texte, sans tri entre applicables et non applicables.');
      }
      if (this.aDuTexteDeConseil(el)) {
        // L'inventaire ne retient rien alors que la colonne du bâtiment porte
        // quelque chose : on ne masque pas la différence, on l'écrit.
        return this.conseilsEnTexte(el,
          'L\'inventaire ne retient aucune fiche pour ce bâtiment, alors que sa '
          + 'colonne de conseils n\'est pas vide. Le contenu de la colonne est '
          + 'affiché en texte, tel quel.');
      }
    }

    return {
      statut: 'inventaire',
      applicables,
      nonApplicables,
      comparaisonImpossible,
      message: '',
      avertissements: reponse.avertissements ?? [],
    };
  }

  /**
   * Repli : la colonne de texte du bâtiment, rendue comme du **texte**.
   *
   * Il n'existe pas de contrôleur de liste blanche exposé côté serveur pour ce
   * contenu (`display/html_safe.py` vérifie, il ne nettoie pas). Entre injecter
   * du HTML venu d'un classeur et montrer son texte, le choix est fait : on
   * montre le texte, et on dit que la liste n'est pas triée.
   */
  private conseilsEnTexte(el: AdviceCardElement, message: string): EtatConseils {
    const fiches: FicheAffichable[] = [];
    for (const param of this.resolveAdviceParams(el)) {
      for (const texte of this.blocsTexte(this.building?.actualAdvices?.[param])) {
        fiches.push({
          numero: '', titre: '', thematique: null, description: null,
          rubriques: [], toujoursVraie: false, raison: null, texteBrut: texte,
        });
      }
    }
    return {
      statut: 'texte', applicables: fiches, nonApplicables: [],
      comparaisonImpossible: false, message, avertissements: [],
    };
  }

  private aDuTexteDeConseil(el: AdviceCardElement): boolean {
    return this.resolveAdviceParams(el)
      .some(p => this.blocsTexte(this.building?.actualAdvices?.[p]).length > 0);
  }

  /** Une fiche de l'inventaire, répartie selon le gabarit normatif. */
  private ficheAffichable(fiche: ConseilFiche): FicheAffichable {
    const remplies = (fiche.rubriques ?? [])
      .filter(r => r.valeur !== null && r.valeur !== undefined && String(r.valeur).trim() !== '')
      .map(r => ({
        col: r.col,
        libelle: (r.libelle ?? '').trim(),
        valeur: String(r.valeur).trim(),
      }))
      .sort((a, b) => a.col - b.col);

    const prendre = (motif: RegExp) => {
      const i = remplies.findIndex(r => r.libelle !== '' && motif.test(r.libelle));
      return i === -1 ? null : remplies.splice(i, 1)[0];
    };

    const titre = prendre(MOTIF_TITRE) ?? remplies.shift() ?? null;
    const thematique = prendre(MOTIF_THEMATIQUE);
    const description = prendre(MOTIF_DESCRIPTION);

    return {
      numero: fiche.numero ?? '',
      titre: titre ? titre.valeur : '',
      thematique: thematique ? thematique.valeur : null,
      description: description ? description.valeur : null,
      rubriques: remplies.map(r => ({ libelle: r.libelle, valeur: r.valeur })),
      toujoursVraie: fiche.condition?.verdict === 'toujours_vraie',
      raison: fiche.condition?.raison ?? null,
      // Une fiche hors catalogue n'a aucune rubrique : son texte vaut mieux que rien.
      texteBrut: titre === null ? this.texteDe(fiche.bloc) : null,
    };
  }

  // ── Alert element ───────────────────────────────────────────────────────

  resolveAlertParams(el: AlertCardElement): string[] {
    if (el.parameters === 'auto') {
      const regex = new RegExp(el.auto_pattern ?? '^alerte', 'i');
      return this.availableParams.alertParameters.filter(p => regex.test(p));
    }
    return el.parameters;
  }

  getFilteredAlerts(el: AlertCardElement): Array<{ content: string; potentialContent?: string }> {
    const params = this.resolveAlertParams(el);
    const result: Array<{ content: string; potentialContent?: string }> = [];

    for (const param of params) {
      const actual    = this.building.actualAlerts[param];
      const potential = this.building.potentialAlerts[param];

      const hasActual    = actual    && actual.trim()    !== '' && actual    !== '-1';
      const hasPotential = potential && potential.trim() !== '' && potential !== '-1';

      if (hasActual) {
        // Le texte, pas le balisage : une alerte vient elle aussi d'un
        // classeur, et le gabarit la rend par interpolation.
        const contenu = this.texteDe(actual) ?? actual!.trim();
        const entry: { content: string; potentialContent?: string } = { content: contenu };
        if (hasPotential && potential!.trim() !== actual!.trim()) {
          entry.potentialContent = this.texteDe(potential) ?? potential!.trim();
        }
        result.push(entry);
      }
    }
    return result;
  }

  hasAlerts(el: AlertCardElement): boolean {
    return this.getFilteredAlerts(el).length > 0;
  }

  // ── Plotly rendering ────────────────────────────────────────────────────

  private async renderAllPlotlyCharts(): Promise<void> {
    const tasks: Promise<void>[] = [];
    for (const el of this.sortedElements) {
      if (el.type === 'plotly_radar') {
        tasks.push(this.renderRadarChart(el as PlotlyRadarCardElement));
      }
    }
    await Promise.all(tasks);
  }

  private async renderRadarChart(el: PlotlyRadarCardElement): Promise<void> {
    const containerId = this.getRadarContainerId(el);
    const container   = document.getElementById(containerId);
    if (!container) return;

    // Un axe non évalué n'est pas tracé : il est **écarté**, puis compté et
    // nommé sous le graphique. Il ne devient jamais une note.
    const tous = this.resolveRadarAxes(el);
    const axes = tous.filter(a => !this.estNonEvaluee(this.building.actualValues[a.field]));
    this.nonEvalues[containerId] = {
      reel: tous.filter(a => this.estNonEvaluee(this.building.actualValues[a.field]))
                .map(a => a.label),
      potentiel: this.building.hasPotential
        ? axes.filter(a => this.estNonEvaluee(this.building.potentialValues[a.field]))
              .map(a => a.label)
        : [],
    };
    this.cdr.markForCheck();

    if (axes.length === 0) {
      // Était `container.innerHTML = '<div style="…color:#6c757d">…'`. Deux
      // défauts : une couleur en dur hors du thème, et un nœud créé par
      // `innerHTML` — donc dépourvu de l'attribut `[_ngcontent-*]`, qu'aucune
      // règle de la feuille du composant ne pouvait atteindre. L'état vide est
      // maintenant rendu par le gabarit, en `.ui-state ui-state--empty`.
      this.emptyMessages[containerId] = tous.length > 0
        ? `Aucun critère évalué : les ${tous.length} critères de notation de ce `
          + 'bâtiment valent « non évalué ».'
        : 'Aucune donnée de notation disponible';
      this.cdr.detectChanges();
      return;
    }
    delete this.emptyMessages[containerId];

    // ≤ 2 axes → gauges Plotly
    if (axes.length <= 2) {
      await this.renderGauges(el, axes, containerId);
      return;
    }

    // ≥ 3 axes → radar chart standard
    const categories       = axes.map(a => a.label);
    const closedCategories = [...categories, categories[0]];
    const traces: any[]    = [];

    // Zones de fond colorées. Une zone sans couleur déclarée prend l'échelle de
    // qualité du socle (`--app-quality-*`) plutôt qu'un hexadécimal recopié ici.
    // Le rang se déduit de `rMin` et non de l'ordre de déclaration : dans ce
    // projet, 1 est la MEILLEURE note, donc la zone la plus basse est la bonne.
    const echelleQualite = [
      '--app-quality-best', '--app-quality-good',
      '--app-quality-poor', '--app-quality-worst',
    ];
    const zones = el.config.background_zones ?? [];
    const bornesTriees = zones.map(z => z.rMin).sort((a, b) => a - b);
    for (const zone of zones) {
      const rang = Math.max(0, bornesTriees.indexOf(zone.rMin));
      traces.push({
        type: 'scatterpolar',
        r: [
          ...Array(closedCategories.length).fill(zone.rMax), zone.rMax,
          ...Array(closedCategories.length).fill(zone.rMin), zone.rMin
        ],
        theta: [
          ...closedCategories, closedCategories[0],
          ...closedCategories.slice().reverse(), closedCategories[0]
        ],
        fill: 'toself',
        fillcolor: zone.color
          || this.teinteJeton(echelleQualite[Math.min(rang, echelleQualite.length - 1)], 0.5),
        line: { width: 0 },
        hoverinfo: 'skip',
        showlegend: false
      });
    }

    // Traces de données
    for (const trace of el.config.traces) {
      if (trace.value_type === 'potential' && !this.building.hasPotential) continue;

      const values = axes.map(a => {
        const brut = trace.value_type === 'actual'
          ? this.building.actualValues[a.field]
          : this.building.potentialValues[a.field];
        // `null` laisse un TROU dans le polygone. La conversion précédente en
        // `1` dessinait « non évalué » exactement comme la meilleure note.
        return this.estNonEvaluee(brut) ? null : Number(brut);
      });

      traces.push({
        type: 'scatterpolar',
        r:     [...values, values[0]],
        theta: closedCategories,
        fill:  'toself',
        // Un trou reste un trou : Plotly ne relie pas les deux bords.
        connectgaps: false,
        name:  trace.label,
        line:  { color: trace.color, width: trace.line_width ?? 3 },
        fillcolor: trace.fill_color
      });
    }

    // Le titre configuré est affiché en <h4> au-dessus du graphique ; Plotly n'affiche que l'avertissement "pas de potentiel"
    const titleText = this.building.hasPotential ? '' : '⚠️ Pas de données potentielles';

    // Légende
    const leg = el.config.legend;
    const showLegend = leg?.show !== false;
    const legendLayout = this.buildLegendLayout(leg?.position ?? 'bottom');

    // Grille
    const grid = el.config.grid ?? {};
    const decimals = el.config.radial_decimals ?? 1;
    const fontSize = el.config.axis_font_size ?? 12;

    // Marges latérales calculées depuis la longueur max des libellés d'axes
    const maxLabelLen = categories.reduce((m, c) => Math.max(m, c.length), 0);
    const sidePad     = Math.max(55, Math.min(150, Math.ceil(maxLabelLen * fontSize * 0.55)));
    const topMargin   = titleText ? 40 : 15;
    const botMargin   = showLegend ? 70 : 20;

    const layout = {
      title:        { text: titleText, font: { size: 13 } },
      paper_bgcolor: 'rgba(0,0,0,0)',
      polar: {
        bgcolor: 'rgba(0,0,0,0)',
        domain:  { x: [0, 1], y: [0, 1] },
        radialaxis: {
          visible: true,
          range: el.config.radial_range,
          title: { text: 'Notes' },
          layer: 'below traces',
          tickformat: `.${decimals}f`,
          tickfont: { size: fontSize },
          showgrid: grid.radial?.show !== false,
          gridcolor: grid.radial?.color || this.teinteJeton('--app-chart-8', 0.35)
        },
        angularaxis: {
          tickfont: { size: fontSize },
          showgrid: grid.angular?.show !== false,
          gridcolor: grid.angular?.color || this.teinteJeton('--app-chart-8', 0.35)
        }
      },
      height: el.height_px ?? 450,
      margin: { t: topMargin, b: botMargin, l: sidePad, r: sidePad },
      showlegend: showLegend,
      legend: legendLayout
    };

    const modeBarRemove = ['pan2d', 'lasso2d'];
    if (el.config.show_export === false) modeBarRemove.push('toImage');

    try {
      await Plotly.newPlot(containerId, traces, layout, {
        responsive: true,
        displayModeBar: true,
        modeBarButtonsToRemove: modeBarRemove
      });
    } catch (e) {
      console.error(`Erreur Plotly [${containerId}]:`, e);
    }
  }

  /** Construit l'objet `legend` Plotly selon la position choisie. */
  private buildLegendLayout(position: 'bottom' | 'right' | 'top') {
    switch (position) {
      case 'right':  return { orientation: 'v', x: 1.02, xanchor: 'left',   y: 0.5,   yanchor: 'middle' };
      case 'top':    return { orientation: 'h', x: 0.5,  xanchor: 'center', y: 1.08,  yanchor: 'bottom' };
      default:       return { orientation: 'h', x: 0.5,  xanchor: 'center', y: -0.15, yanchor: 'top' };
    }
  }

  private async renderGauges(
    el: PlotlyRadarCardElement,
    axes: { label: string; field: string }[],
    containerId: string
  ): Promise<void> {
    const [rMin, rMax] = el.config.radial_range;
    const step = (rMax - rMin) / 4;

    // Steps proportionnels à [rMin, rMax] : 4 quartiles de l'échelle de qualité
    // du socle. Étaient quatre `rgba()` en dur — les mêmes quatre couleurs que
    // les jetons, recopiées, donc aveugles au thème.
    const gaugeSteps = [
      { range: [rMin,           rMin + step    ], color: this.teinteJeton('--app-quality-best',  0.55) },
      { range: [rMin + step,    rMin + step * 2], color: this.teinteJeton('--app-quality-good',  0.55) },
      { range: [rMin + step*2,  rMin + step * 3], color: this.teinteJeton('--app-quality-poor',  0.55) },
      { range: [rMin + step*3,  rMax           ], color: this.teinteJeton('--app-quality-worst', 0.55) }
    ];

    // Rend `null` pour un critère non évalué : aucune jauge n'est dessinée, et
    // le décompte sous le graphique le dit. Ramener `-1` à `rMin` — ce que
    // faisait la version précédente — affichait la MEILLEURE note.
    const getValue = (field: string, isPotential: boolean): number | null => {
      const brut = isPotential ? this.building.potentialValues[field] : this.building.actualValues[field];
      if (this.estNonEvaluee(brut)) { return null; }
      return Math.max(rMin, Math.min(rMax, Number(brut)));
    };

    const actualColor = (el.config.traces.find(t => t.value_type === 'actual'))?.color
      || this.jeton('--app-chart-1');
    const potColor    = (el.config.traces.find(t => t.value_type === 'potential'))?.color
      || this.jeton('--app-chart-3');

    const traces: any[]      = [];
    const annotations: any[] = [];

    // Domaine y de la jauge intérieure : centrée sur le centre de l'arc Plotly (≈ 65 % du domaine)
    // à une échelle de 60 %. Formule : y0 = arcCenter*(1-scale), y1 = y0+scale.
    const INNER_SCALE = 0.60;
    const ARC_CENTER  = 0.65;
    const innerYMin   = ARC_CENTER * (1 - INNER_SCALE); // ≈ 0.26
    const innerYMax   = innerYMin + INNER_SCALE;         // ≈ 0.86
    // La valeur numérique apparaît à ≈ 28 % depuis le bas du domaine en mode gauge+number
    const potAnnotY   = innerYMin + INNER_SCALE * 0.28;  // ≈ 0.43

    axes.forEach((axis, i) => {
      const actual    = getValue(axis.field, false);
      const potential = this.building.hasPotential ? getValue(axis.field, true) : null;

      const xEnd   = axes.length === 1 ? 1    : (i === 0 ? 0.45 : 1);
      const xStart = axes.length === 1 ? 0    : (i === 0 ? 0    : 0.55);
      const cx     = (xStart + xEnd) / 2;
      const hw     = (xEnd - xStart) * 0.30;

      // Critère non évalué : le MOT à la place du nombre, et aucune jauge.
      // Les axes sont déjà filtrés en amont, donc ce cas ne doit pas se
      // produire ; il est écrit quand même, parce que la conversion silencieuse
      // en `rMin` — la meilleure note — est exactement le défaut qu'on corrige.
      if (actual === null) {
        annotations.push({
          x: cx, y: 0.5, xref: 'paper', yref: 'paper',
          text: `${axis.label}<br>non évalué`,
          showarrow: false, font: { size: 13 }
        });
        return;
      }

      // Jauge extérieure : valeur réelle — pleine taille, zones colorées
      traces.push({
        type: 'indicator',
        mode: 'gauge+number',
        value: actual,
        title:  { text: axis.label, font: { size: 13 } },
        number: { valueformat: '.2f', font: { size: 20 } },
        domain: { x: [xStart, xEnd], y: [0, 1] },
        gauge: {
          axis:        { range: [rMin, rMax], tickmode: 'linear', tick0: rMin, dtick: 0.5 },
          bar:         { color: actualColor, thickness: 0.35 },
          // Transparent plutôt que `white` : le fond de la fiche fait foi, et
          // il suit le mode sombre.
          bgcolor:     'transparent',
          borderwidth: 1,
          bordercolor: this.teinteJeton('--app-chart-8', 0.45),
          steps:       gaugeSteps
        }
      });

      if (potential !== null) {
        // Jauge intérieure : même mode (gauge+number) que l'extérieure pour conserver
        // le même layout interne Plotly et garder les arcs concentriques.
        // Titre et nombre sont rendus transparents ; la valeur potentielle est affichée
        // via une annotation positionnée au même endroit que le nombre Plotly.
        traces.push({
          type: 'indicator',
          mode: 'gauge+number',
          value: potential,
          title:  { text: axis.label, font: { size: 13, color: 'rgba(0,0,0,0)' } },
          number: { valueformat: '.2f', font: { size: 20, color: 'rgba(0,0,0,0)' } },
          domain: { x: [cx - hw, cx + hw], y: [innerYMin, innerYMax] },
          gauge: {
            axis:        { range: [rMin, rMax], visible: false },
            bar:         { color: potColor, thickness: 0.25 },
            bgcolor:     'rgba(0,0,0,0)',
            borderwidth: 0,
            steps:       []
          }
        });

        annotations.push({
          x: cx, y: potAnnotY,
          xref: 'paper', yref: 'paper',
          text: potential.toFixed(2),
          showarrow: false,
          font: { size: 13, color: potColor }
        });
      }
    });

    const hasPot = this.building.hasPotential;

    if (hasPot) {
      annotations.push({
        x: 0.5, y: -0.03, xref: 'paper', yref: 'paper',
        text: `<span style="color:${actualColor}">■</span> Valeur réelle&nbsp;&nbsp;`
            + `<span style="color:${potColor}">■</span> Potentiel`,
        showarrow: false, font: { size: 11 }
      });
    }

    try {
      await Plotly.newPlot(containerId, traces, {
        height:        280,
        margin:        { t: 40, b: hasPot ? 35 : 20, l: 20, r: 20 },
        showlegend:    false,
        paper_bgcolor: 'rgba(0,0,0,0)',
        annotations:   annotations.length > 0 ? annotations : undefined
      }, { responsive: true, displayModeBar: false });
    } catch (e) {
      console.error(`Erreur Plotly gauge [${containerId}]:`, e);
    }
  }

  // ── Export ───────────────────────────────────────────────────────────────

  /**
   * L'identifiant du conteneur graphique d'un élément de module.
   *
   * **`cardIndex` en fait partie, et ce n'est pas décoratif.** La page des
   * fiches rend une carte par bâtiment, plus une carte cachée dédiée à
   * l'export (`cardIndex = -1`). Toutes partagent le MÊME gabarit, donc les
   * mêmes `el.id` : sans l'index, dix bâtiments produiraient dix conteneurs
   * portant le même identifiant DOM. `document.getElementById` rendrait
   * toujours le premier, et l'export figerait le graphique du premier bâtiment
   * dans les dix fiches — sans erreur, avec des chiffres plausibles. C'est la
   * raison pour laquelle `getRadarContainerId` porte déjà l'index, et la même
   * s'applique ici.
   *
   * `el.id` est conservé en plus du type : une fiche peut porter deux fois le
   * même type — les relevés d'électricité et ceux de gaz, par exemple.
   */
  moduleContainerId(el: CardElement): string {
    return `module-${this.cardIndex}-${el.type}-${el.id}`;
  }

  /**
   * Ids de tous les conteneurs de graphiques portés par cette fiche.
   *
   * **Tous les éléments de module y figurent, même ceux qui ne dessinent
   * rien** (un tableau de relevés, des besoins en tuiles). C'est volontaire et
   * c'est la propriété qui compte : `ExportService.snapshot` rend `null` quand
   * un conteneur ne porte ni Plotly, ni ECharts, ni canvas, et `freezeCharts`
   * laisse alors le clone intact. Énumérer par type aurait obligé à penser à
   * cette liste chaque fois qu'un renderer gagne un graphique — et l'oubli
   * n'aurait produit aucune erreur, seulement un rectangle blanc dans le PDF.
   */
  private get chartContainerIds(): string[] {
    const ids: string[] = [];
    for (const el of this.sortedElements) {
      if (el.type === 'plotly_radar') {
        ids.push(this.getRadarContainerId(el as PlotlyRadarCardElement));
      } else if (estElementDeModule(el)) {
        ids.push(this.moduleContainerId(el));
      }
    }
    return ids;
  }

  /**
   * Attend que les graphiques ECharts des blocs de module soient dessinés.
   *
   * **Pourquoi cette attente existe.** `renderPromise` ne couvrait que Plotly,
   * dont le dessin est une promesse qu'on peut attendre. ECharts, posé par la
   * directive `echarts`, se dessine quand Angular lui passe ses options — un
   * tour de boucle plus tard. Un export déclenché avant ce tour capturerait un
   * `<canvas>` vide : `getDataURL` rendrait un PNG blanc, **sans erreur**, et le
   * PDF porterait un rectangle vide à la place du graphique.
   *
   * L'attente est bornée : au pire on capture ce qui est là, ce qui est
   * toujours préférable à un export qui ne se termine pas.
   */
  private async attendreLesGraphiquesDeModule(): Promise<void> {
    const attendus = this.sortedElements
      .filter(el => estElementDeModule(el))
      .map(el => this.moduleContainerId(el));
    if (!attendus.length) { return; }

    const limite = Date.now() + 3000;
    while (Date.now() < limite) {
      const manquants = attendus.filter(id => {
        const hote = document.getElementById(id);
        if (!hote) { return false; }   // l'élément ne dessine rien : rien à attendre
        const cible = hote.hasAttribute('_echarts_instance_')
          ? hote : hote.querySelector<HTMLElement>('[_echarts_instance_]');
        // Un conteneur sans marqueur ECharts ne porte pas de courbe (tableau,
        // tuiles, vue 3D) : il n'est pas « en retard », il n'en aura jamais.
        return cible !== null && echarts.getInstanceByDom(cible) === undefined;
      });
      if (!manquants.length) { return; }
      await new Promise(resolve => setTimeout(resolve, 100));
    }
  }

  private get exportFilenameBase(): string {
    const b = this.building;
    const label = `${b.idSite}-${b.idBatiment}${b.idSection ? '-' + b.idSection : ''}`;
    return `Fiche_${label}`.replace(/[^\w\-]+/g, '_');
  }

  private get exportRootElement(): HTMLElement | null {
    return this.elementRef.nativeElement.querySelector('.identity-card');
  }

  /**
   * Attend que les graphiques de cette fiche soient dessinés.
   *
   * Exposé pour le rapport de parc, qui monte une fiche par bâtiment critique
   * **dans** son document et doit les attendre toutes avant de rastériser : une
   * capture déclenchée trop tôt rendrait des rectangles blancs, sans erreur pour
   * le signaler.
   *
   * L'attente de `chartsNeedRender` n'est pas décorative : `renderPromise` n'est
   * posée qu'au premier `ngAfterViewChecked`. Un appel antérieur — et c'est le
   * cas normal, le rapport demandant l'attente dès que ses fiches sont liées —
   * verrait la promesse *initiale*, déjà résolue, et rendrait la main sur des
   * conteneurs vides. Bornée, comme l'attente des graphiques de module : au pire
   * on capture ce qui est là, plutôt que de ne jamais terminer.
   *
   * `templateIsEmpty` coupe court, et il le faut : `ngAfterViewChecked` ne lève
   * `chartsNeedRender` que s'il y a au moins un élément à dessiner. Une fiche
   * sur gabarit vide attendrait donc la borne entière, huit fois de suite — une
   * demi-minute d'attente pour un document qui n'a rien à dessiner.
   */
  async attendreLeRendu(): Promise<void> {
    const limite = Date.now() + 3000;
    while (this.chartsNeedRender && !this.templateIsEmpty && Date.now() < limite) {
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    await this.renderPromise;
  }

  /**
   * Les identifiants des conteneurs de graphiques de cette fiche.
   *
   * Exposés pour la même raison : l'export d'un rapport gèle les graphiques de
   * toutes ses sections en un seul passage, et il doit pouvoir les énumérer.
   */
  get identifiantsDesGraphiques(): string[] {
    return this.chartContainerIds;
  }

  /** Exporte cette fiche vers un fichier HTML autonome (valeurs et graphiques figés). */
  async exportAsHtml(): Promise<void> {
    await this.renderPromise; // attend la fin du dessin des graphiques Plotly
    const root = this.exportRootElement;
    if (!root) return;
    const title = `Fiche bâtiment — ${this.building.idSite} ${this.building.idBatiment}`;
    await this.exportService.exportElementAsHtml(root, this.chartContainerIds, `${this.exportFilenameBase}.html`, title);
  }

  /** Exporte cette fiche vers un PDF (valeurs et graphiques figés). */
  async exportAsPdf(): Promise<void> {
    await this.renderPromise; // attend la fin du dessin des graphiques Plotly
    const root = this.exportRootElement;
    if (!root) return;
    await this.exportService.exportElementAsPdf(root, this.chartContainerIds, `${this.exportFilenameBase}.pdf`);
  }

  // ── Utilitaires ─────────────────────────────────────────────────────────

  /**
   * Le texte d'un fragment de balisage, sans une balise.
   *
   * `DOMParser` et non `div.innerHTML` : un `<div>` détaché reçoit bien le
   * balisage, mais le navigateur y **charge les images** — donc exécute un
   * `<img src=x onerror=…>`. Le document rendu par `DOMParser` est inerte :
   * ni script, ni requête réseau. C'est la différence entre lire un contenu
   * et l'exécuter.
   */
  private texteDe(html: string | null | undefined): string | null {
    if (html === null || html === undefined) { return null; }
    const brut = String(html).trim();
    if (brut === '' || brut === '-1') { return null; }
    const doc = new DOMParser().parseFromString(brut, 'text/html');
    const texte = (doc.body.textContent ?? '').replace(/\s+/g, ' ').trim();
    return texte === '' ? null : texte;
  }

  /** Les blocs d'une colonne de conseils, en texte — un par fiche assemblée. */
  private blocsTexte(html: string | null | undefined): string[] {
    if (html === null || html === undefined) { return []; }
    const brut = String(html).trim();
    if (brut === '' || brut === '-1') { return []; }

    const doc = new DOMParser().parseFromString(brut, 'text/html');
    const blocs: string[] = [];
    doc.body.querySelectorAll(':scope > div').forEach(d => {
      const texte = (d.textContent ?? '').replace(/\s+/g, ' ').trim();
      if (texte !== '') { blocs.push(texte); }
    });
    if (blocs.length === 0) {
      const texte = (doc.body.textContent ?? '').replace(/\s+/g, ' ').trim();
      if (texte !== '') { blocs.push(texte); }
    }
    return blocs;
  }

  /**
   * La valeur courante d'un jeton de couleur.
   *
   * Plotly n'accepte qu'une couleur littérale : lire le jeton au moment du
   * dessin est la seule façon de suivre le thème et le mode sombre sans
   * recopier un hexadécimal dans ce fichier. **N'appeler que sur les jetons
   * `--app-quality-*` et `--app-chart-1..8`** : ce sont les seuls dont la
   * valeur est une couleur littérale dans les deux modes. Les jetons de
   * statut passent par `color-mix()` en sombre, que Plotly ne sait pas lire.
   */
  private jeton(nom: string): string {
    const hote = this.elementRef?.nativeElement ?? document.documentElement;
    return getComputedStyle(hote).getPropertyValue(nom).trim() || 'transparent';
  }

  /** Le même jeton, avec une opacité — calculée, jamais écrite en dur. */
  private teinteJeton(nom: string, alpha: number): string {
    const brut = this.jeton(nom);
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
   * La sentinelle `-1` ne vaut pas une note : elle dit « non évalué ».
   *
   * Une valeur absente non plus. La version précédente convertissait `-1` en
   * `1` — **la meilleure note** — et une valeur absente en `0`, que l'axe
   * radial borné à [1, 4] rognait au même point : à l'écran comme dans le PDF,
   * « non évalué » et « excellent » étaient rigoureusement confondus.
   */
  private estNonEvaluee(brut: number | string | null | undefined): boolean {
    if (brut === null || brut === undefined || brut === '') { return true; }
    const n = Number(brut);
    return Number.isNaN(n) || n === -1;
  }

  /** Le décompte des axes non évalués d'un graphique, pour le gabarit. */
  nonEvaluesDe(containerId: string): { reel: string[]; potentiel: string[] } {
    return this.nonEvalues[containerId] ?? { reel: [], potentiel: [] };
  }
}
