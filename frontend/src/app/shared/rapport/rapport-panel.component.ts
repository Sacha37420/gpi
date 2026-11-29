import {
  AfterViewInit, Component, ElementRef, Input, OnChanges, QueryList, SimpleChanges, ViewChildren,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';

import {
  CouvertureExport, ExportService, ResultatExport, SectionExport,
} from '../export/export.service';
import { DashboardPanelComponent } from '../dashboard/dashboard-panel.component';
import { DashboardTemplate } from '../dashboard/dashboard-template.model';
import { IdentityCardComponent } from '../identity-card/identity-card.component';
import { FicheAssemblee } from '../identity-card/identity-card-template.model';
import {
  BatimentCroisement, CroisementInstantane, InstantaneParc, ProfilCroisement,
} from './rapport-instantane.model';
import { PartieSynthese, RapportParc, SectionSynthese } from './rapport-template.model';
import {
  ContexteRapport, FichesDuRapport, MethodeDuRapport, SectionRendue, dateLisible,
  decimalLisible, distinctifsLisibles, etiquetteBatiment, fichesVides, nombreLisible,
  nomDuCroisement, pourcentLisible, resoudreTexte, sectionsRendues,
} from './rapport-rendu';

/** Une entrée de sommaire : une section (niveau 1) ou une fiche (niveau 2). */
export interface EntreeDeSommaire {
  cle: string;
  titre: string;
  niveau: 1 | 2;
}

/**
 * Le rapport de parc : un document, une date, un instantané.
 *
 * **Ce composant ne dessine aucun graphique.** Pour chaque section de type
 * `chapitre`, il monte un `DashboardPanelComponent` avec un template
 * *dérivé* — la grille du tableau de bord du groupe et les seuls éléments que
 * la section cite — et les données de la méthode correspondante dans
 * l'instantané. Il n'y a donc qu'une définition de chaque graphique, celle du
 * `globaltemplate`, et le rapport n'en est qu'un ordre de passage.
 *
 * **Un `panelId` par chapitre.** `DashboardPanelComponent` dérive ses
 * conteneurs de `panelId` et de l'`id` de l'élément. Un plan cite légitimement
 * le même élément dans treize chapitres : sans identifiant de panneau distinct,
 * treize radars viseraient le même nœud et douze resteraient vides **sans une
 * erreur**. `sectionsRendues` attribue les `panelId`, et c'est la seule chose
 * à ne pas défaire ici.
 *
 * **Aucun chiffre ne vient du plan.** Les textes sont écrits avec un
 * vocabulaire fermé de placeholders, résolus ici depuis l'instantané. Le
 * gardien du serveur refuse un placeholder hors vocabulaire et avertit sur un
 * chiffre écrit à la main — c'est ce qui permettra à l'agent du lot 6 de
 * rédiger sans pouvoir inventer une moyenne.
 *
 * Voir `.doc/documentation_technique/11-rapport-de-parc.md`, § 6 et § 7.
 */
@Component({
  selector: 'app-rapport-panel',
  standalone: true,
  imports: [CommonModule, DashboardPanelComponent, IdentityCardComponent],
  templateUrl: './rapport-panel.component.html',
  styleUrls: ['./rapport-panel.component.scss'],
})
export class RapportPanelComponent implements OnChanges, AfterViewInit {

  /** Le plan : des sections ordonnées qui citent des éléments. */
  @Input({ required: true }) plan!: RapportParc;

  /** L'instantané : un appel, une réponse, une date. */
  @Input({ required: true }) instantane!: InstantaneParc;

  /**
   * Le tableau de bord du groupe, d'où viennent **toutes** les formes de
   * graphiques. `null` : le plan ne peut citer aucun élément, et chaque
   * chapitre le dira.
   */
  @Input() template: DashboardTemplate | null = null;

  /** Les méthodes du groupe, pour déplier un chapitre « chaque ». */
  @Input() methodes: MethodeDuRapport[] = [];

  /**
   * Les cartes d'identité, déjà lues, et le gabarit qui les dessine.
   *
   * **Déjà lues** : le panneau ne lance aucune requête. Un document qui
   * compléterait ses fiches après son montage laisserait l'export du lot 7
   * capturer des cartes vides, sans erreur pour le signaler.
   */
  @Input() fiches: FichesDuRapport = fichesVides();

  /** Transmis tels quels aux panneaux, pour que les blocs de module portent
   *  sur la même population que le reste du document. */
  @Input() groupId: number | null = null;
  @Input() filtrePrincipal: any[] = [];
  @Input() filtreSecondaire: any[] = [];

  @ViewChildren(DashboardPanelComponent) panneaux!: QueryList<DashboardPanelComponent>;
  @ViewChildren(IdentityCardComponent) cartes!: QueryList<IdentityCardComponent>;

  sections: SectionRendue[] = [];
  couverture: { titre: string; sousTitre: string; image: string | null } | null = null;
  pied = '';

  private rendu: Promise<void> = Promise.resolve();

  constructor(
    private elementRef: ElementRef<HTMLElement>,
    private exportService: ExportService,
    private sanitizer: DomSanitizer,
  ) {}

  ngOnChanges(changements: SimpleChanges): void {
    if (changements['plan'] || changements['instantane']
        || changements['template'] || changements['methodes']) {
      this.recomposer();
    }
  }

  ngAfterViewInit(): void {
    this.rendu = this.attendreLesPanneaux();
  }

  private recomposer(): void {
    if (!this.plan || !this.instantane) {
      this.sections = [];
      this.couverture = null;
      this.pied = '';
      return;
    }
    const contexte: ContexteRapport = { instantane: this.instantane, methode: null };
    this.sections = sectionsRendues(this.plan, this.instantane, this.template, this.methodes);
    this.couverture = this.plan.couverture ? {
      titre: resoudreTexte(this.plan.couverture.titre, contexte),
      sousTitre: resoudreTexte(this.plan.couverture.sous_titre, contexte),
      image: this.plan.couverture.image ?? null,
    } : null;
    this.pied = resoudreTexte(this.plan.pied, contexte);
  }

  // ── Attente du rendu ──────────────────────────────────────────────────────

  /**
   * Attend que tous les panneaux du document aient fini de se dessiner.
   *
   * C'est ce que l'export devra attendre (lot 7) : une rastérisation
   * déclenchée avant capturerait des conteneurs vides, c'est-à-dire des
   * rectangles blancs dans le PDF, **sans erreur** pour le signaler.
   */
  async attendreLeRendu(): Promise<void> {
    await this.rendu;
    await this.attendreLesPanneaux();
  }

  private async attendreLesPanneaux(): Promise<void> {
    // Panneaux ET fiches : les cartes d'identité portent leurs propres
    // graphiques (radars Plotly, blocs de module ECharts, vues 3D), et rien ne
    // dirait qu'on les a capturées trop tôt.
    const attentes: Array<Promise<void>> = [
      ...(this.panneaux?.toArray() ?? []).map(p => p.attendreLeRendu()),
      ...(this.cartes?.toArray() ?? []).map(c => c.attendreLeRendu()),
    ];
    await Promise.all(attentes);
  }

  /** Les identifiants de tous les conteneurs de graphiques du document. */
  get identifiantsDesGraphiques(): string[] {
    return [
      ...(this.panneaux?.toArray() ?? []).flatMap(p => p.identifiantsDesGraphiques),
      ...(this.cartes?.toArray() ?? []).flatMap(c => c.identifiantsDesGraphiques),
    ];
  }

  // ── Export ────────────────────────────────────────────────────────────────

  /**
   * La racine du document dans le DOM.
   *
   * `.rapport` et non l'hôte du composant : l'hôte n'a ni fond ni largeur, et un
   * export qui partirait de lui capturerait un document sans ses propres styles.
   */
  private get racine(): HTMLElement | null {
    return this.elementRef.nativeElement.querySelector('.rapport');
  }

  /** Le nom de fichier, daté de l'instantané et non du jour de l'export. */
  get nomDeFichier(): string {
    const date = (this.instantane?.instantane?.date ?? '').slice(0, 10);
    return `Rapport_parc${date ? '_' + date : ''}`.replace(/[^\w\-]+/g, '_');
  }

  /**
   * La couverture du PDF : le titre du plan, et les faits.
   *
   * `null` quand le plan ne demande pas de couverture — le PDF commence alors
   * par sa première section, comme le document à l'écran. Les faits sont tirés
   * de l'instantané, jamais du plan : c'est la même règle que pour les
   * placeholders, et c'est ce qui empêche un titre d'annoncer un effectif que le
   * parc n'a pas.
   */
  private couvertureExport(): CouvertureExport | null {
    if (!this.couverture) { return null; }
    const entete = this.instantane.instantane;
    const populations = entete.populations;
    const filtres = entete.filtres_lisibles;

    const effectif = (nombre: number | null) =>
      nombre === null ? '' : ` (${nombreLisible(nombre)} bâtiments)`;

    const lignes = [`Parc de ${nombreLisible(populations.parc)} bâtiments`];
    if (filtres.principal) {
      lignes.push(`Sélection : ${filtres.principal}${effectif(populations.filtre_principal)}`);
    }
    if (filtres.secondaire) {
      lignes.push(`Restriction : ${filtres.secondaire}${effectif(populations.filtre_secondaire)}`);
    }
    lignes.push(`Instantané du ${dateLisible(entete.date)}`);

    return {
      titre: this.couverture.titre || "Rapport d'analyse du parc",
      sousTitre: this.couverture.sousTitre || undefined,
      lignes,
    };
  }

  /**
   * Exporte le document en PDF, section par section.
   *
   * **L'attente du rendu est la première chose faite**, et c'est elle qui
   * compte : une rastérisation déclenchée avant que Plotly, ECharts et les
   * fiches aient fini de se dessiner capturerait des conteneurs vides — des
   * rectangles blancs dans le PDF, sans erreur pour le signaler.
   */
  async exporterEnPdf(etape?: (texte: string) => void): Promise<ResultatExport | null> {
    const racine = this.racine;
    if (!racine) { return null; }
    etape?.('Attente du dessin des graphiques…');
    await this.attendreLeRendu();
    return this.exportService.exportDocumentAsPdf({
      racine,
      // Les nœuds du document, dans l'ordre, par leur clé de rendu : c'est elle
      // qui est l'`id` du nœud, et c'est elle qui distingue les treize chapitres
      // d'un `kind_id: 'chaque'`.
      sections: this.sectionsAExporter(),
      chartIds: this.identifiantsDesGraphiques,
      couverture: this.couvertureExport(),
      sommaire: this.plan?.sommaire !== false,
      // Le pied du plan, ou la date à défaut : un rapport sans date n'est pas
      // opposable, et c'est le seul endroit qui la porte sur chaque page.
      pied: this.pied || `Instantané du ${dateLisible(this.instantane.instantane.date)}`,
      filename: `${this.nomDeFichier}.pdf`,
      etape,
    });
  }

  /**
   * Exporte le document en HTML autonome.
   *
   * **La version dont le texte reste sélectionnable** et les tableaux copiables,
   * avec son sommaire et ses ancres. Le PDF, lui, porte des images de sections :
   * les deux exports ne se remplacent pas.
   */
  async exporterEnHtml(etape?: (texte: string) => void): Promise<void> {
    const racine = this.racine;
    if (!racine) { return; }
    etape?.('Attente du dessin des graphiques…');
    await this.attendreLeRendu();
    etape?.('Écriture du document HTML…');
    await this.exportService.exportElementAsHtml(
      racine, this.identifiantsDesGraphiques, `${this.nomDeFichier}.html`,
      this.couverture?.titre || 'Rapport de parc');
  }

  // ── Sommaire ──────────────────────────────────────────────────────────────

  get sommaireVisible(): boolean {
    return this.plan?.sommaire !== false && this.sections.length > 1;
  }

  /**
   * Les entrées du sommaire : les sections qui portent un titre, et les fiches.
   *
   * **Une seule liste, pour les deux sommaires.** Celui du document à l'écran
   * (ancres HTML) et celui du PDF (numéros de page) sont le même sommaire ; deux
   * constructions séparées auraient fini par ne pas dire la même chose, et rien
   * ne l'aurait signalé.
   *
   * Les fiches y figurent sous leur étiquette de bâtiment : un rapport de huit
   * fiches dont le sommaire n'en nomme aucune oblige à feuilleter.
   */
  get entreesDuSommaire(): EntreeDeSommaire[] {
    const entrees: EntreeDeSommaire[] = [];
    for (const rendue of this.sections) {
      if (rendue.titre) {
        entrees.push({ cle: rendue.cle, titre: rendue.titre, niveau: 1 });
      }
      if (!this.fiches?.gabarit) { continue; }
      rendue.batiments.forEach((batiment, rang) => {
        entrees.push({
          cle: this.cleDeFiche(rendue, rang),
          titre: etiquetteBatiment(batiment),
          niveau: 2,
        });
      });
    }
    return entrees;
  }

  /**
   * L'identifiant DOM de la fiche de rang `rang` d'une section.
   *
   * Dérivé de la clé de la section, qui est déjà unique par rendu : c'est ce qui
   * permet à deux sections de fiches de coexister sans que leurs ancres se
   * percutent.
   */
  cleDeFiche(section: SectionRendue, rang: number): string {
    return `${section.cle}-f${rang}`;
  }

  /**
   * Les nœuds à rastériser, dans l'ordre du document.
   *
   * Différent de `entreesDuSommaire` sur un point : une section **sans titre**
   * est rastérisée mais ne figure pas au sommaire. L'oublier ici la ferait
   * disparaître du PDF sans que rien ne le dise.
   */
  private sectionsAExporter(): SectionExport[] {
    const liste: SectionExport[] = [];
    for (const rendue of this.sections) {
      liste.push({ id: rendue.cle, titre: rendue.titre });
      if (!this.fiches?.gabarit) { continue; }
      rendue.batiments.forEach((batiment, rang) => {
        liste.push({
          id: this.cleDeFiche(rendue, rang),
          titre: etiquetteBatiment(batiment),
        });
      });
    }
    return liste;
  }

  // ── Textes ────────────────────────────────────────────────────────────────

  /**
   * Le contenu d'une section de texte.
   *
   * `bypassSecurityTrustHtml`, comme l'élément `html` du tableau de bord — et
   * comme lui, le contenu a passé la barrière HTML du gardien côté serveur
   * avant d'être enregistré (`verifier_rapport` appelle `verifier_html`). C'est
   * cette barrière, et non la confiance faite à l'administrateur, qui permettra
   * à un agent de proposer du texte.
   */
  htmlSur(contenu: string | null): SafeHtml {
    return this.sanitizer.bypassSecurityTrustHtml(contenu ?? '');
  }

  // ── Synthèse ──────────────────────────────────────────────────────────────

  get croisement(): CroisementInstantane | null {
    return this.instantane?.croisement ?? null;
  }

  montre(section: SectionRendue, partie: PartieSynthese): boolean {
    const synthese = section.section as SectionSynthese;
    return (synthese.montrer ?? []).includes(partie);
  }

  get profils(): ProfilCroisement[] {
    return this.croisement?.profils ?? [];
  }

  get classement(): BatimentCroisement[] {
    return this.croisement?.batiments ?? [];
  }

  get nonAnalysables(): CroisementInstantane['non_analysables'] {
    return this.croisement?.non_analysables ?? [];
  }

  /** Les indicateurs retirés du croisement, avec la raison de chaque retrait. */
  get indicateursEcartes(): CroisementInstantane['indicateurs_ecartes'] {
    return this.croisement?.indicateurs_ecartes ?? [];
  }

  // ── Fiches ────────────────────────────────────────────────────────────────

  /**
   * La fiche lue d'un bâtiment, ou `undefined` si sa lecture n'a pas eu lieu.
   *
   * `undefined` n'est pas anodin et le document l'écrit : il signifie que le
   * bâtiment est bien dans le classement mais que ses données n'ont pas été
   * demandées — le cas d'un plan modifié entre la préparation et le rendu.
   */
  ficheDe(batiment: BatimentCroisement): FicheAssemblee | undefined {
    return this.fiches?.parBatiment?.[batiment.id];
  }

  /** Le `cardIndex` de la i-ème fiche d'une section. Voir `CARD_INDEX_DEPART`. */
  cardIndex(section: SectionRendue, rang: number): number {
    return section.cardIndexDepart + rang;
  }

  // ── Mise en forme, exposée au gabarit ─────────────────────────────────────

  nombre = nombreLisible;
  decimal = decimalLisible;
  pourcent = pourcentLisible;
  date = dateLisible;
  etiquette = etiquetteBatiment;

  nomDe(colonne: string): string {
    return nomDuCroisement(this.croisement, colonne);
  }

  distinctifs(profil: ProfilCroisement): string {
    return distinctifsLisibles(this.croisement, profil.distinctifs);
  }

  /** Ce qui explique la place d'un bâtiment, en une phrase. */
  motifs(batiment: BatimentCroisement): string {
    if (!batiment.contributions.length) { return '—'; }
    return batiment.contributions
      .map(c => `${c.nom} (classe ${c.classe})`)
      .join(', ');
  }
}
