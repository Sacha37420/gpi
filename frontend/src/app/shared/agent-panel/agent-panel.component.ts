import {
  AfterViewChecked, Component, ElementRef, EventEmitter, Input, OnChanges, OnDestroy,
  Output, SimpleChanges, ViewChild,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { Subscription } from 'rxjs';

import { resumerConsommation } from '../albert/albert-consommation';
import { messageErreurIa } from '../albert/albert-erreurs';
import {
  AgentCatalogue, AgentDefinition, AgentPage, AgentService, AlbertEtat, ApercuRnb, Conversation,
  DiffRapport, DiffTemplate, MessageAssistant, MessageConversation, OptionsTour,
  PropositionMapping, PropositionParcSuivie, PropositionRapport, PropositionSuivie,
  PropositionTemplate, PropositionWfs, ResultatRnb, StatutApplication, codeLieALaCle,
  decrireErreurAgent, estPropositionParc, propositionApplicable,
} from './agent.service';

/**
 * Ce que la page hôte applique. `template`, `rapport` et `mapping` se posent dans son
 * état, sans rien enregistrer ; `wfs` s'écrit pour toute l'instance, par la page, qui
 * en redemande confirmation.
 */
export interface PropositionPourLaPage {
  agentId: string;
  proposition: PropositionTemplate | PropositionRapport | PropositionMapping | PropositionWfs;
}


const LIBELLES_STATUT: Record<StatutApplication, string> = {
  cree: 'Créé',
  mis_a_jour: 'Mis à jour',
  refuse: 'Refusé',
  erreur: 'Erreur',
};

/** Comment le RNB a été interrogé. `bbox` est le repli le moins sûr : il faut le lire. */
const METHODES_RNB: Record<string, string> = {
  adresse: "par l'adresse",
  cle_ban: 'par la clé BAN',
  bbox: 'autour du point géocodé',
};

/**
 * Le panneau d'agents, à droite des pages de paramétrage et d'import.
 *
 * **Il ne connaît pas la page.** Il reçoit de quoi décrire ce qu'elle affiche
 * (`fournirContexte`) et lui rend ce qu'elle doit appliquer (`proposition`).
 *
 * **Rien n'est appliqué sans un clic.** Un agent ne fait que déposer des propositions ;
 * ce composant les montre avec leurs motifs et attend. Les propositions `template`,
 * `rapport` et `mapping` partent vers la page, qui les pose sans enregistrer ; `wfs`
 * aussi, que la page écrit pour toute l'instance après confirmation ; `batiment` et
 * `site_rnb` partent vers le serveur, qui les revalide.
 *
 * L'état vit dans `AgentService` : le panneau peut être détruit pendant qu'un agent
 * travaille, la réponse rejoindra sa conversation.
 */
@Component({
  standalone: true,
  selector: 'app-agent-panel',
  imports: [CommonModule, FormsModule, RouterLink],
  templateUrl: './agent-panel.component.html',
  styleUrls: ['./agent-panel.component.scss'],
})
export class AgentPanelComponent implements OnChanges, AfterViewChecked, OnDestroy {
  @Input() page: AgentPage = 'parametrage';

  /** Parc courant. Négatif : aucun parc choisi. */
  @Input() groupId = -1;

  /** Décrit ce que la page affiche, au moment de l'envoi. */
  @Input() fournirContexte: (agentId: string) => unknown = () => ({});

  @Output() readonly proposition = new EventEmitter<PropositionPourLaPage>();

  /** Des bâtiments ont été écrits : à la page d'en relancer le calcul. */
  @Output() readonly parcModifie = new EventEmitter<{ batiments: number[] }>();

  @ViewChild('fil') private fil?: ElementRef<HTMLElement>;
  @ViewChild('saisie') private saisie?: ElementRef<HTMLTextAreaElement>;
  @ViewChild('choixModele') private choixModele?: ElementRef<HTMLSelectElement>;
  @ViewChild('languette') private languette?: ElementRef<HTMLButtonElement>;
  @ViewChild('boutonReplier') private boutonReplier?: ElementRef<HTMLButtonElement>;

  catalogue: AgentCatalogue | null = null;
  chargement = false;
  erreurCatalogue = '';

  agent: AgentDefinition | null = null;
  conversation: Conversation | null = null;

  /** Modèle choisi ; vide : choix automatique. */
  modele = '';
  /** Modèle retenu qui n'est plus au catalogue, pour le dire. */
  modeleRetire = '';

  replie: boolean;

  confirmerNouvelle = false;
  /** Message dont « Tout ajouter » attend confirmation. */
  confirmationLot: number | null = null;

  readonly conserverOrdre = (): number => 0;
  readonly parId = (_index: number, element: { id: string | number }): string | number => element.id;

  private chargementEnCours?: Subscription;
  private groupeAffiche: number | null = null;
  private pageAffichee: AgentPage | null = null;
  private repereFil = '';
  private detruit = false;

  constructor(private readonly agents: AgentService) {
    this.replie = agents.replie;
  }

  // ── Cycle de vie ───────────────────────────────────────────────────────────

  ngOnChanges(changements: SimpleChanges): void {
    if (changements['groupId'] || changements['page']) this.chargerCatalogue();
  }

  /** Tout ajout au fil le ramène en bas, y compris une réponse arrivée entre-temps. */
  ngAfterViewChecked(): void {
    const c = this.conversation;
    const repere = c
      ? `${c.agent}|${c.groupId}|${c.messages.length}|${c.enCours}|${!!c.erreur}|${this.replie}`
      : '';
    if (repere === this.repereFil) return;
    this.repereFil = repere;
    const fil = this.fil?.nativeElement;
    if (fil) fil.scrollTop = fil.scrollHeight;
  }

  ngOnDestroy(): void {
    this.detruit = true;
    this.chargementEnCours?.unsubscribe();
  }

  // ── Catalogue, agent, modèle ───────────────────────────────────────────────

  chargerCatalogue(): void {
    this.chargementEnCours?.unsubscribe();
    this.erreurCatalogue = '';

    if (this.groupeAffiche !== this.groupId || this.pageAffichee !== this.page) {
      // Rien de l'ancien parc ne doit rester cliquable pendant le chargement.
      this.catalogue = null;
      this.agent = null;
      this.conversation = null;
      this.confirmerNouvelle = false;
      this.confirmationLot = null;
      this.modeleRetire = '';
    }
    this.groupeAffiche = this.groupId;
    this.pageAffichee = this.page;

    if (this.groupId < 0) {
      this.chargement = false;
      return;
    }

    this.chargement = true;
    this.chargementEnCours = this.agents.catalogue(this.page, this.groupId).subscribe({
      next: catalogue => {
        this.chargement = false;
        this.catalogue = catalogue;
        this.selectionnerAgent(catalogue);
        this.transmettreRecalculs();
      },
      error: (erreur: unknown) => {
        this.chargement = false;
        this.erreurCatalogue = decrireErreurAgent(
          erreur, "La liste des assistants n'a pas pu être chargée.",
        ).message;
      },
    });
  }

  private selectionnerAgent(catalogue: AgentCatalogue): void {
    const voulu = this.agent?.id ?? this.agents.agentRetenu(this.page);
    const agent = catalogue.agents.find(a => a.id === voulu) ?? catalogue.agents[0] ?? null;
    if (agent) {
      this.choisirAgent(agent);
    } else {
      this.agent = null;
      this.conversation = null;
    }
  }

  choisirAgent(agent: AgentDefinition): void {
    this.agent = agent;
    this.conversation = this.agents.conversation(agent.id, this.groupId);
    this.agents.retenirAgent(this.page, agent.id);
    this.confirmerNouvelle = false;
    this.confirmationLot = null;
    this.restaurerModele(agent.id);
  }

  private restaurerModele(agentId: string): void {
    const albert = this.catalogue?.albert;
    const retenu = this.agents.modeleRetenu(agentId);
    this.modeleRetire = '';
    this.modele = '';
    if (!retenu || !albert) return;

    if (albert.modeles.some(modele => modele.id === retenu)) {
      this.modele = retenu;
    } else if (albert.disponible) {
      // Seul un catalogue qui répond prouve la disparition : pendant une panne, la
      // liste est vide et le choix de l'utilisateur doit survivre.
      this.agents.retenirModele(agentId, null);
      this.modeleRetire = retenu;
    }
  }

  choisirModele(modele: string): void {
    this.modele = modele;
    this.modeleRetire = '';
    if (this.agent) this.agents.retenirModele(this.agent.id, modele || null);
  }

  allerAuChoixDuModele(): void {
    this.choixModele?.nativeElement.focus();
  }

  libelleAutomatique(albert: AlbertEtat): string {
    return albert.modele_defaut ? `Automatique (${albert.modele_defaut})` : 'Automatique';
  }

  libelleCle(albert: AlbertEtat): string {
    return albert.cle === 'personnelle' ? 'votre clé personnelle' : "clé de l'application";
  }

  messageIndisponible(albert: AlbertEtat): string {
    return messageErreurIa(albert.raison, "Albert n'est pas disponible pour le moment.");
  }

  cleEnCause(albert: AlbertEtat): boolean {
    return codeLieALaCle(albert.raison);
  }

  // ── Panneau ────────────────────────────────────────────────────────────────

  basculerRepli(): void {
    this.replie = !this.replie;
    this.agents.replie = this.replie;
    // Le bouton qui avait le focus vient de disparaître : sans cela, le clavier
    // repartirait du haut de la page.
    setTimeout(() => (this.replie ? this.languette : this.boutonReplier)?.nativeElement.focus());
  }

  // ── Conversation ───────────────────────────────────────────────────────────

  get envoiPossible(): boolean {
    return !!this.catalogue?.albert.disponible && !!this.conversation && !this.conversation.enCours;
  }

  /** Un bouton d'envoi grisé dit pourquoi. */
  raisonEnvoiImpossible(conversation: Conversation): string {
    if (!this.catalogue?.albert.disponible) return "L'envoi est coupé tant qu'Albert est indisponible.";
    if (conversation.enCours) return "L'assistant traite le message précédent.";
    if (!conversation.brouillon.trim()) return 'Écrivez un message pour pouvoir l\'envoyer.';
    return '';
  }

  /**
   * L'événement reste typé `Event` : c'est ce qu'Angular déclare pour `keydown.enter`.
   * Il ne se déclenche pas avec Maj, qui garde donc son saut de ligne natif.
   */
  surEntree(evenement: Event): void {
    // Entrée qui valide une composition (accent, saisie asiatique) : rien à envoyer.
    if ((evenement as KeyboardEvent).isComposing) return;
    evenement.preventDefault();
    this.envoyer();
  }

  envoyer(): void {
    const conversation = this.conversation;
    const texte = conversation?.brouillon.trim();
    if (!conversation || !texte || !this.envoiPossible) return;
    const options = this.optionsDuTour(conversation);
    conversation.brouillon = '';
    void this.suivreTour(conversation, this.agents.poser(conversation, texte, options));
  }

  reessayer(conversation: Conversation): void {
    if (!this.envoiPossible) return;
    void this.suivreTour(
      conversation, this.agents.relancer(conversation, this.optionsDuTour(conversation)),
    );
  }

  continuer(conversation: Conversation): void {
    if (!this.envoiPossible) return;
    void this.suivreTour(conversation, this.agents.poser(
      conversation, "Continue là où tu t'es arrêté.", this.optionsDuTour(conversation),
    ));
  }

  /** Un modèle retiré : la liste affichée est périmée, on la relit pour le dire. */
  private async suivreTour(conversation: Conversation, tour: Promise<void>): Promise<void> {
    await tour;
    if (!this.detruit && conversation === this.conversation
        && conversation.erreur?.code === 'ALBERT_MODEL_NOT_FOUND') {
      this.chargerCatalogue();
    }
  }

  reprendreMessage(conversation: Conversation): void {
    this.agents.reprendreMessage(conversation);
    this.saisie?.nativeElement.focus();
  }

  /** Un exemple remplit la saisie sans partir : l'utilisateur l'adapte et décide. */
  choisirExemple(conversation: Conversation, exemple: string): void {
    conversation.brouillon = exemple;
    this.saisie?.nativeElement.focus();
  }

  demanderNouvelleConversation(conversation: Conversation): void {
    if (this.propositionsEnAttente(conversation)) {
      this.confirmerNouvelle = true;
    } else {
      this.nouvelleConversation(conversation);
    }
  }

  nouvelleConversation(conversation: Conversation): void {
    this.agents.nouvelleConversation(conversation);
    this.confirmerNouvelle = false;
    this.confirmationLot = null;
    this.saisie?.nativeElement.focus();
  }

  private propositionsEnAttente(conversation: Conversation): boolean {
    return conversation.messages.some(message =>
      message.role === 'assistant' && message.propositions.some(p =>
        p.suivi.etat === 'a_traiter' && propositionApplicable(p)));
  }

  private optionsDuTour(conversation: Conversation): OptionsTour {
    const contexte = this.fournirContexte(conversation.agent);
    return {
      modele: this.modele || null,
      contexte: contexte && typeof contexte === 'object' ? contexte : {},
    };
  }

  estDernierMessage(conversation: Conversation, message: MessageConversation): boolean {
    return conversation.messages[conversation.messages.length - 1] === message;
  }

  libelleActions(nombre: number): string {
    return nombre > 1 ? `${nombre} actions effectuées` : `${nombre} action effectuée`;
  }

  consommation(message: MessageAssistant): string {
    const morceaux = [message.modele, resumerConsommation(message.usage)];
    const carbone = message.usage?.kgCO2eq;
    if (carbone) {
      morceaux.push(`${carbone.toLocaleString('fr-FR', { maximumSignificantDigits: 2 })} kg CO₂e`);
    }
    return morceaux.filter(Boolean).join(' · ');
  }

  // ── Propositions appliquées dans la page ───────────────────────────────────

  appliquerDansLaPage(p: PropositionSuivie): void {
    const conversation = this.conversation;
    if (!conversation || p.suivi.etat !== 'a_traiter') return;
    // Énuméré plutôt que testé par un ensemble : c'est ce que le compilateur
    // sait restreindre, et c'est lui qui garantit qu'une proposition du parc ne
    // part pas à la page.
    if (p.type !== 'template' && p.type !== 'rapport'
        && p.type !== 'mapping' && p.type !== 'wfs') return;
    if (!propositionApplicable(p)) return;

    const { suivi: _suivi, ...proposition } = p;
    p.suivi.etat = 'appliquee';
    this.proposition.emit({ agentId: conversation.agent, proposition });
  }

  ignorer(p: PropositionSuivie): void {
    p.suivi.etat = 'ignoree';
    p.suivi.coche = false;
  }

  reconsiderer(p: PropositionSuivie): void {
    p.suivi.etat = 'a_traiter';
  }

  diffVide(diff: DiffTemplate): boolean {
    return !diff.ajoutes.length && !diff.retires.length && !diff.modifies.length && !diff.grille_modifiee;
  }

  /**
   * Un diff de plan qui ne dit rien.
   *
   * `enveloppe` y compte autant que les sections : un plan dont le seul
   * changement serait `fiches.nombre` serait sinon annoncé « aucun changement »
   * alors qu'il en porte un.
   */
  diffRapportVide(diff: DiffRapport): boolean {
    return !diff.ajoutes.length && !diff.retires.length && !diff.modifies.length
      && !diff.ordre_modifie && !(diff.enveloppe ?? []).length;
  }

  // ── Propositions écrites dans le parc ──────────────────────────────────────

  propositionsParc(message: MessageAssistant): PropositionParcSuivie[] {
    return message.propositions.filter(estPropositionParc);
  }

  /** Une proposition appliquée ou refusée n'est plus envoyable. */
  aTraiter(message: MessageAssistant): PropositionParcSuivie[] {
    return this.propositionsParc(message).filter(p => p.suivi.etat === 'a_traiter');
  }

  cochees(message: MessageAssistant): PropositionParcSuivie[] {
    return this.aTraiter(message).filter(p => p.suivi.coche);
  }

  envoiParcEnCours(message: MessageAssistant): boolean {
    return message.propositions.some(p => p.suivi.enCours);
  }

  ajouterCochees(conversation: Conversation, message: MessageAssistant): void {
    void this.ajouter(conversation, this.cochees(message));
  }

  confirmerToutAjouter(conversation: Conversation, message: MessageAssistant): void {
    void this.ajouter(conversation, this.aTraiter(message));
  }

  private async ajouter(conversation: Conversation, propositions: PropositionSuivie[]): Promise<void> {
    this.confirmationLot = null;
    await this.agents.ajouterAuParc(conversation, propositions);
    this.transmettreRecalculs();
  }

  /**
   * Passe à la page les bâtiments à recalculer. Détruit ou sur un autre parc, le
   * panneau les laisse au service : ils repartiront à son retour sur ce parc.
   */
  private transmettreRecalculs(): void {
    if (this.detruit || this.groupId < 0 || !this.parcModifie.observed) return;
    const batiments = this.agents.prendreRecalculs(this.groupId);
    if (batiments.length) this.parcModifie.emit({ batiments });
  }

  libelleStatut(statut: StatutApplication): string {
    return LIBELLES_STATUT[statut] ?? statut;
  }

  classeStatut(statut: StatutApplication): string {
    if (statut === 'cree' || statut === 'mis_a_jour') return 'ui-badge--success';
    return statut === 'refuse' ? 'ui-badge--warn' : 'ui-badge--danger';
  }

  private methodeRnb(methode: string | null): string {
    return methode ? ` (recherche ${METHODES_RNB[methode] ?? methode})` : '';
  }

  texteApercuRnb(apercu: ApercuRnb): string {
    // Une panne n'est pas une absence : surtout ne pas dire « aucun bâtiment ».
    if (apercu.erreur) return "RNB indisponible : le nombre de bâtiments n'est pas connu.";
    // Ni nombre ni panne : le RNB n'a pas été interrogé, le site étant déjà au parc.
    if (apercu.nombre === null) return '';

    const methode = this.methodeRnb(apercu.methode);
    if (apercu.nombre === 0) return `Aucun bâtiment trouvé au RNB${methode}.`;
    return apercu.nombre > 1
      ? `${apercu.nombre} bâtiments trouvés au RNB${methode}.`
      : `1 bâtiment trouvé au RNB${methode}.`;
  }

  texteResultatRnb(rnb: ResultatRnb): string {
    return `RNB : ${rnb.trouves} bâtiment(s) trouvé(s)${this.methodeRnb(rnb.methode)}.`;
  }

  /** Seuls `http` et `https` deviennent des liens : l'adresse vient du modèle ou du web. */
  urlSure(url: string): string | null {
    try {
      const adresse = new URL(url);
      return adresse.protocol === 'http:' || adresse.protocol === 'https:' ? adresse.href : null;
    } catch {
      return null;
    }
  }

  texteValeur(valeur: unknown): string {
    if (valeur === null || valeur === undefined) return '';
    return typeof valeur === 'object' ? JSON.stringify(valeur) : String(valeur);
  }
}
