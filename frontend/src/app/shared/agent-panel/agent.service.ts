import { Injectable } from '@angular/core';
import { ApplicationConfigService } from '@cadriciel/core';
import { Observable, firstValueFrom } from 'rxjs';

import { codeErreurIa, messageErreurIa } from '../albert/albert-erreurs';
import { BackendRequestManager } from '../backend-request-manager';

/**
 * Le dialogue avec les agents latéraux : appels au serveur, conversations, préférences.
 *
 * Contrat : `.doc/documentation_technique/08-agents-lateraux.md`.
 *
 * **Le navigateur porte la conversation** : le serveur ne stocke rien. Elle vit donc
 * ici, dans un service racine, et non dans le panneau : elle doit survivre au
 * changement d'agent et à la navigation, et une réponse attendue doit retrouver sa
 * conversation même si le panneau a été détruit entre-temps.
 */

// ── Catalogue ────────────────────────────────────────────────────────────────

export type AgentPage = 'parametrage' | 'import' | 'analyse';

export interface AgentDefinition {
  id: string;
  titre: string;
  description: string;
  exemples: string[];
  page: AgentPage;
}

export interface AlbertModele {
  id: string;
  contexte: number | null;
}

export interface AlbertEtat {
  disponible: boolean;
  /** Code d'erreur quand `disponible` est faux. */
  raison: string | null;
  cle: 'personnelle' | 'application' | null;
  modeles: AlbertModele[];
  modele_defaut: string | null;
}

export interface AgentCatalogue {
  agents: AgentDefinition[];
  albert: AlbertEtat;
}

// ── Propositions ─────────────────────────────────────────────────────────────

export interface DiffTemplate {
  ajoutes: string[];
  retires: string[];
  modifies: string[];
  /** Absent pour une page carte, dont le diff porte sur les blocs. */
  grille_modifiee?: boolean;
}

export interface PropositionTemplate {
  id: string;
  type: 'template';
  titre: string;
  template_type: 'carte' | 'tableau' | 'page_carte' | 'formulaires';
  /** Le template complet accepté par le gardien, `null` s'il a été refusé. */
  template: unknown;
  /** La tentative refusée, rendue pour lecture. Jamais applicable. */
  refuse: unknown;
  commentaire: string;
  erreurs: string[];
  avertissements: string[];
  /**
   * Page carte seulement : le diff porte sur les blocs, et il compte depuis ce que
   * l'éditeur affichait à l'envoi — la page n'applique que les blocs qu'il nomme.
   */
  diff: DiffTemplate | null;
  /** Gestes de l'assistant sur les règles ou les données affichées, dits en clair. */
  changements?: string[];
  /** Gestes refusés, avec leur motif : le reste de la proposition est applicable. */
  refus?: string[];
}

/**
 * Ce qui change entre deux plans de rapport.
 *
 * `ordre_modifie` est **explicite et non déduit de `modifies`** : réorganiser
 * les sections est précisément ce qu'on demande à l'agent du rapport, et un
 * réordonnancement doit se lire d'un coup d'œil. Il ne compte que les sections
 * communes aux deux plans, sans quoi un ajout en tête le rendrait vrai à chaque
 * fois et le drapeau ne voudrait plus rien dire.
 */
export interface DiffRapport {
  ajoutes: string[];
  retires: string[];
  modifies: string[];
  ordre_modifie: boolean;
  /**
   * Ce qui change hors des sections : couverture, pied, sommaire, croisement,
   * fiches, méthodes du chapitre répété. Un plan dont le seul changement serait
   * `fiches.nombre` rendrait sinon un diff vide.
   */
  enveloppe: string[];
}

/**
 * Un plan de rapport de parc, proposé par l'agent « Rapport de parc ».
 *
 * La page l'applique **sans enregistrer** : elle reproduit le document sous ce
 * plan, et seul un administrateur l'enregistre pour tout le parc, depuis l'écran
 * de paramétrage du groupe.
 *
 * Reproduire le document relance un instantané, donc à une **autre date** que
 * celle du document remplacé. Rien ne s'y contredit pour autant : l'agent
 * n'écrit aucun chiffre, et toutes les valeurs du plan passent par des
 * placeholders que le rendu résout sur l'instantané du moment. C'est à cela que
 * sert cet invariant.
 */
export interface PropositionRapport {
  id: string;
  type: 'rapport';
  titre: string;
  /** Le plan complet accepté par le gardien, `null` s'il a été refusé. */
  plan: unknown;
  /** La tentative refusée, rendue pour lecture. Jamais applicable. */
  refuse: unknown;
  commentaire: string;
  erreurs: string[];
  /**
   * **À AFFICHER.** C'est ici qu'arrive « cette phrase porte un chiffre que le
   * rapport ne saura pas recalculer » : le seul garde-fou contre un agent qui
   * calculerait au lieu de citer.
   */
  avertissements: string[];
  diff: DiffRapport | null;
}

export interface CoucheWfsProposee {
  /** Nom de la couche dans les capacités du service. */
  nom: string;
  /** Nom du fond dans la liste de la page carte. */
  libelle: string;
  titre: string | null;
}

/**
 * Ajout ou retrait de flux WFS. **Vaut pour toute l'instance** : la page l'applique
 * par les endpoints d'administration, qui revérifient chaque couche.
 */
export interface PropositionWfs {
  id: string;
  type: 'wfs';
  titre: string;
  /** Adresse du service ; `null` quand la proposition ne fait que retirer. */
  url: string | null;
  service: string | null;
  ajouts: CoucheWfsProposee[];
  retraits: string[];
  refus: string[];
  avertissements: string[];
}

export interface ChangementColonne {
  colonne: string;
  avant: string | null;
  /** Vide : ne pas importer la colonne. */
  apres: string;
  raison: string;
}

export interface ChangementValeur {
  colonne: string;
  valeur: string;
  avant: string | null;
  /** Vide : ignorer la valeur. */
  apres: string;
  raison: string;
}

export interface PropositionMapping {
  id: string;
  type: 'mapping';
  titre: string;
  colonnes: ChangementColonne[];
  valeurs: ChangementValeur[];
  refus: { cible: string; motif: string }[];
}

export interface SourceProposition {
  libelle: string;
  url: string;
}

export interface RefusChamp {
  champ: string;
  valeur: unknown;
  motif: string;
}

export interface ApercuRnb {
  nombre: number | null;
  methode: string | null;
  /** Une panne du RNB n'est pas « aucun bâtiment ». */
  erreur: string | null;
}

export interface PropositionBatiment {
  id: string;
  type: 'batiment';
  titre: string;
  id_site: string;
  id_batiment: string;
  id_section: string;
  valeurs: Record<string, unknown>;
  sources: SourceProposition[];
  existe: boolean;
  refus: RefusChamp[];
  avertissements: string[];
}

export interface PropositionSiteRnb {
  id: string;
  type: 'site_rnb';
  titre: string;
  id_site: string;
  adresse: string;
  commune: string;
  valeurs: Record<string, unknown>;
  sources: SourceProposition[];
  apercu_rnb: ApercuRnb | null;
  existe: boolean;
  refus: RefusChamp[];
  avertissements: string[];
}

export type Proposition =
  | PropositionTemplate
  | PropositionRapport
  | PropositionMapping
  | PropositionWfs
  | PropositionBatiment
  | PropositionSiteRnb;

// ── Échanges avec le serveur ─────────────────────────────────────────────────

export interface AgentRappelOutil {
  outil: string;
  arguments: Record<string, unknown>;
  resultat: string;
}

export interface AgentEtape {
  outil: string;
  libelle: string;
  ok: boolean;
  resume: string;
}

/** Un alias et non une interface : `resumerConsommation` attend un index de nombres. */
export type AgentUsage = {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cost: number;
  kWh: number;
  kgCO2eq: number;
};

export type AgentMessageEnvoye =
  | { role: 'user'; content: string }
  | { role: 'assistant'; content: string; outils: AgentRappelOutil[] };

export interface AgentRequete {
  agent: string;
  group_id: number;
  /** `null` : choix automatique par le serveur. */
  modele: string | null;
  messages: AgentMessageEnvoye[];
  contexte: object;
}

export interface AgentReponse {
  message: string;
  etapes: AgentEtape[];
  outils: AgentRappelOutil[];
  propositions: Proposition[];
  modele: string;
  usage: AgentUsage | null;
  interrompu: boolean;
  /** Code de la panne qui a interrompu le tour, s'il y en a une. */
  erreur?: string | null;
}

export type StatutApplication = 'cree' | 'mis_a_jour' | 'refuse' | 'erreur';

export interface ResultatRnb {
  trouves: number;
  methode: string | null;
}

export interface ResultatApplication {
  id: string | null;
  statut: StatutApplication;
  message: string;
  batiments: number[];
  refus: RefusChamp[];
  rnb: ResultatRnb | null;
}

export interface AgentApplication {
  resultats: ResultatApplication[];
  batiments_a_recalculer: number[];
}

// ── Conversation, côté navigateur ────────────────────────────────────────────

export interface SuiviProposition {
  etat: 'a_traiter' | 'appliquee' | 'ignoree' | 'refusee';
  /** Case cochée (propositions d'ajout au parc). */
  coche: boolean;
  /** Envoi au serveur en cours. */
  enCours: boolean;
  resultat: ResultatApplication | null;
  /** L'envoi n'a pas abouti : on ne sait pas ce que le serveur a fait. */
  erreurEnvoi: string | null;
}

/**
 * Une proposition et son suivi, à plat : l'intersection se distribue sur l'union, si
 * bien qu'un `*ngIf="p.type === 'template'"` restreint directement `p` dans le gabarit.
 */
export type PropositionSuivie = Proposition & { suivi: SuiviProposition };

export type PropositionParcSuivie = (PropositionBatiment | PropositionSiteRnb) & {
  suivi: SuiviProposition;
};

export interface MessageUtilisateur {
  id: number;
  role: 'user';
  content: string;
}

export interface MessageAssistant {
  id: number;
  role: 'assistant';
  content: string;
  etapes: AgentEtape[];
  outils: AgentRappelOutil[];
  propositions: PropositionSuivie[];
  modele: string;
  usage: AgentUsage | null;
  interrompu: boolean;
}

export type MessageConversation = MessageUtilisateur | MessageAssistant;

export interface ErreurAgent {
  /** Toujours lisible : jamais un code ni une trace. */
  message: string;
  code: string | null;
  /** Ce que l'utilisateur peut faire : changer de modèle, ou revoir sa clé. */
  suggestion: 'modele' | 'cle' | null;
}

export interface Conversation {
  agent: string;
  groupId: number;
  messages: MessageConversation[];
  /** Texte en cours de saisie : il suit la conversation quand on change d'agent. */
  brouillon: string;
  enCours: boolean;
  erreur: ErreurAgent | null;
}

export interface OptionsTour {
  modele: string | null;
  contexte: object;
}

// ── Règles ───────────────────────────────────────────────────────────────────

/** Borne de `/v1/agentappliquer`. */
const MAX_PROPOSITIONS_PAR_ENVOI = 200;

const PREFIXE_MODELE = 'pyabcd.agents.modele.';
const CLE_REPLI = 'pyabcd.agents.replie';

const MESSAGE_PAR_DEFAUT = "L'assistant n'a pas pu répondre.";

/** Texte de rejet de `BackendRequestManager.clean()`, appelé par de nombreuses pages. */
const PREFIXE_ANNULATION = 'Requête annulée';

/** Au-delà, ce n'est pas un message écrit pour un utilisateur. */
const LONGUEUR_MAX_MESSAGE = 300;

const CODES_MODELE = new Set([
  'ALBERT_MODEL_NOT_FOUND',
  'ALBERT_BUSY',
  'ALBERT_TIMEOUT',
  'ALBERT_RESPONSE_TRUNCATED',
  'ALBERT_INVALID_JSON',
  'ALBERT_SCHEMA_VIOLATION',
  'ALBERT_UNPROCESSABLE',
]);

const CODES_CLE = new Set([
  'ALBERT_NOT_CONFIGURED',
  'ALBERT_INVALID_KEY',
  'ALBERT_ACCOUNT_EXPIRED',
  'ALBERT_INSUFFICIENT_BUDGET',
]);

export function codeLieALaCle(code: string | null): boolean {
  return code !== null && CODES_CLE.has(code);
}

/**
 * Traduit un échec en ce que lit l'utilisateur.
 *
 * `messageErreurIa` reste la référence, mais il rend tel quel tout texte qui n'a pas
 * la forme d'un code. Or deux chemins lui en apportent qui ne sont pas des messages :
 * une tâche de fond en échec rejette avec le texte de l'exception, et une passerelle
 * en panne répond par une page HTML.
 */
export function decrireErreurAgent(erreur: unknown, parDefaut = MESSAGE_PAR_DEFAUT): ErreurAgent {
  if (typeof erreur === 'string' && erreur.startsWith(PREFIXE_ANNULATION)) {
    return {
      message: 'La demande a été interrompue par un changement de page. Vous pouvez la renvoyer.',
      code: null,
      suggestion: null,
    };
  }

  const code = codeErreurIa(erreur);
  const texte = typeof erreur === 'string' && !code ? parDefaut : messageErreurIa(erreur, parDefaut);
  const lisible = texte.length <= LONGUEUR_MAX_MESSAGE && !texte.trimStart().startsWith('<');

  let suggestion: ErreurAgent['suggestion'] = null;
  if (code && CODES_MODELE.has(code)) suggestion = 'modele';
  if (codeLieALaCle(code)) suggestion = 'cle';

  return { message: lisible ? texte : parDefaut, code, suggestion };
}

export function estPropositionParc(p: PropositionSuivie): p is PropositionParcSuivie {
  return p.type === 'batiment' || p.type === 'site_rnb';
}

/**
 * Une proposition qu'un clic peut encore appliquer.
 *
 * Les deux propositions que le serveur peut rendre **refusées** — un template et
 * un plan de rapport — sont rendues malgré tout, sous `refuse`, pour que
 * l'utilisateur lise ce qui a été tenté. Elles ne sont jamais applicables, et
 * c'est le seul endroit qui le décide : deux tests séparés, l'un pour le bouton
 * et l'autre pour « une proposition attend-elle encore ? », finiraient par ne
 * plus dire la même chose.
 */
export function propositionApplicable(p: Proposition): boolean {
  if (p.type === 'template') { return !!p.template; }
  if (p.type === 'rapport') { return !!p.plan; }
  return true;
}

@Injectable({ providedIn: 'root' })
export class AgentService {
  private readonly conversations = new Map<string, Conversation>();
  private readonly agentsRetenus = new Map<AgentPage, string>();
  private readonly recalculs = new Map<number, Set<number>>();

  /** Le choix vaut pour la session même quand le navigateur refuse de le stocker. */
  private readonly modelesRetenus = new Map<string, string | null>();
  private replieEnSession: boolean | null = null;

  private prochainId = 1;

  constructor(
    private readonly requetes: BackendRequestManager,
    private readonly configuration: ApplicationConfigService,
  ) {}

  // ── Appels au serveur ──────────────────────────────────────────────────────

  catalogue(page: AgentPage, groupId: number): Observable<AgentCatalogue> {
    return this.requetes.get<AgentCatalogue>(this.url('/v1/agentcatalogue'), {
      params: { page, group_id: String(groupId) },
    });
  }

  /**
   * Un tour peut durer plusieurs minutes : il part d'emblée en tâche de fond plutôt
   * que d'attendre un 504 pour y basculer. Il n'est jamais rejoué automatiquement :
   * un tour de plus se paie, et c'est à l'utilisateur de décider de réessayer.
   */
  envoyer(requete: AgentRequete): Observable<AgentReponse> {
    return this.requetes.post<AgentReponse>(
      this.url('/v1/agentmessage'), requete, this.optionsLongues(),
    );
  }

  appliquer(agent: string, groupId: number, propositions: Proposition[]): Observable<AgentApplication> {
    return this.requetes.post<AgentApplication>(
      this.url('/v1/agentappliquer'),
      { agent, group_id: groupId, propositions },
      this.optionsLongues(),
    );
  }

  // ── Conversations ──────────────────────────────────────────────────────────

  conversation(agent: string, groupId: number): Conversation {
    const cle = `${groupId}:${agent}`;
    let conversation = this.conversations.get(cle);
    if (!conversation) {
      conversation = { agent, groupId, messages: [], brouillon: '', enCours: false, erreur: null };
      this.conversations.set(cle, conversation);
    }
    return conversation;
  }

  /** Repart de zéro. L'objet reste le même : le panneau le tient par référence. */
  nouvelleConversation(conversation: Conversation): void {
    if (conversation.enCours) return;
    conversation.messages = [];
    conversation.brouillon = '';
    conversation.erreur = null;
  }

  async poser(conversation: Conversation, texte: string, options: OptionsTour): Promise<void> {
    if (conversation.enCours) return;
    conversation.messages.push({ id: this.prochainId++, role: 'user', content: texte });
    await this.jouerTour(conversation, options);
  }

  /** Rejoue le dernier message, resté sans réponse. C'est toujours un geste de l'utilisateur. */
  async relancer(conversation: Conversation, options: OptionsTour): Promise<void> {
    if (this.dernierMessage(conversation)?.role !== 'user') return;
    await this.jouerTour(conversation, options);
  }

  /** Rend à la saisie le message resté sans réponse, pour le reformuler. */
  reprendreMessage(conversation: Conversation): void {
    const dernier = this.dernierMessage(conversation);
    if (conversation.enCours || dernier?.role !== 'user') return;
    conversation.messages.pop();
    conversation.brouillon = conversation.brouillon.trim()
      ? `${dernier.content}\n\n${conversation.brouillon}`
      : dernier.content;
    conversation.erreur = null;
  }

  private async jouerTour(conversation: Conversation, options: OptionsTour): Promise<void> {
    if (conversation.enCours) return;
    conversation.enCours = true;
    conversation.erreur = null;
    try {
      const reponse = await firstValueFrom(this.envoyer({
        agent: conversation.agent,
        group_id: conversation.groupId,
        modele: options.modele,
        messages: this.historique(conversation),
        contexte: options.contexte,
      }));
      if (typeof reponse?.message !== 'string') throw new Error('Réponse inattendue');
      conversation.messages.push(this.messageAssistant(reponse));
    } catch (erreur) {
      // Le message de l'utilisateur reste dans le fil : il peut le renvoyer tel quel.
      conversation.erreur = decrireErreurAgent(erreur);
    } finally {
      conversation.enCours = false;
    }
  }

  private historique(conversation: Conversation): AgentMessageEnvoye[] {
    return conversation.messages.map((message): AgentMessageEnvoye =>
      message.role === 'assistant'
        ? { role: 'assistant', content: message.content, outils: message.outils }
        : { role: 'user', content: message.content },
    );
  }

  private messageAssistant(reponse: AgentReponse): MessageAssistant {
    return {
      id: this.prochainId++,
      role: 'assistant',
      content: reponse.erreur
        ? `${reponse.message} ${messageErreurIa(reponse.erreur)}`
        : reponse.message,
      etapes: reponse.etapes ?? [],
      outils: reponse.outils ?? [],
      propositions: (reponse.propositions ?? []).map((proposition): PropositionSuivie => ({
        ...proposition,
        suivi: { etat: 'a_traiter', coche: false, enCours: false, resultat: null, erreurEnvoi: null },
      })),
      modele: reponse.modele ?? '',
      usage: reponse.usage ?? null,
      interrompu: !!reponse.interrompu,
    };
  }

  private dernierMessage(conversation: Conversation): MessageConversation | undefined {
    return conversation.messages[conversation.messages.length - 1];
  }

  // ── Ajout au parc ──────────────────────────────────────────────────────────

  /**
   * Écrit les propositions validées, par lots de la taille admise par le serveur.
   *
   * Une proposition déjà appliquée n'est jamais renvoyée. Un lot dont l'envoi échoue
   * arrête la suite : on ne sait pas ce que le serveur en a fait, et l'utilisateur doit
   * pouvoir le vérifier avant de recommencer.
   */
  async ajouterAuParc(conversation: Conversation, propositions: PropositionSuivie[]): Promise<void> {
    const aEnvoyer = propositions.filter(
      p => estPropositionParc(p) && p.suivi.etat === 'a_traiter' && !p.suivi.enCours,
    );
    for (const p of aEnvoyer) {
      p.suivi.enCours = true;
      p.suivi.resultat = null;
      p.suivi.erreurEnvoi = null;
    }

    for (let debut = 0; debut < aEnvoyer.length; debut += MAX_PROPOSITIONS_PAR_ENVOI) {
      const lot = aEnvoyer.slice(debut, debut + MAX_PROPOSITIONS_PAR_ENVOI);
      try {
        const reponse = await firstValueFrom(this.appliquer(
          conversation.agent,
          conversation.groupId,
          lot.map(({ suivi: _suivi, ...proposition }): Proposition => proposition),
        ));
        this.rangerResultats(lot, reponse);
        this.retenirRecalculs(conversation.groupId, reponse.batiments_a_recalculer ?? []);
      } catch (erreur) {
        const { message } = decrireErreurAgent(erreur, "L'ajout n'a pas abouti.");
        for (const p of lot) {
          p.suivi.enCours = false;
          p.suivi.erreurEnvoi = `${message} Le résultat n'est pas connu : vérifiez le parc avant de renvoyer.`;
        }
        for (const p of aEnvoyer.slice(debut + lot.length)) {
          p.suivi.enCours = false;
          p.suivi.erreurEnvoi = "Non envoyée : l'envoi précédent a échoué.";
        }
        return;
      }
    }
  }

  private rangerResultats(lot: PropositionSuivie[], reponse: AgentApplication): void {
    const parId = new Map<string | null, ResultatApplication>();
    for (const resultat of reponse.resultats ?? []) parId.set(resultat.id, resultat);

    for (const p of lot) {
      const resultat = parId.get(p.id);
      p.suivi.enCours = false;
      p.suivi.coche = false;
      if (!resultat) {
        p.suivi.erreurEnvoi = "Le serveur n'a rendu aucun résultat pour cette proposition.";
        continue;
      }
      p.suivi.resultat = {
        ...resultat,
        batiments: resultat.batiments ?? [],
        refus: resultat.refus ?? [],
        rnb: resultat.rnb ?? null,
      };
      if (resultat.statut === 'cree' || resultat.statut === 'mis_a_jour') {
        p.suivi.etat = 'appliquee';
      } else if (resultat.statut === 'refuse') {
        p.suivi.etat = 'refusee';
      }
      // `erreur` : rien n'a été écrit, la proposition reste à traiter.
    }
  }

  private retenirRecalculs(groupId: number, batiments: number[]): void {
    if (!batiments.length) return;
    const enAttente = this.recalculs.get(groupId) ?? new Set<number>();
    batiments.forEach(id => enAttente.add(id));
    this.recalculs.set(groupId, enAttente);
  }

  /**
   * Bâtiments écrits dont le calcul reste à lancer, et que la page prend en charge.
   * Ils attendent ici : l'utilisateur a pu quitter la page pendant l'écriture, et un
   * bâtiment créé sans calcul ne le signalerait nulle part.
   */
  prendreRecalculs(groupId: number): number[] {
    const enAttente = this.recalculs.get(groupId);
    if (!enAttente) return [];
    this.recalculs.delete(groupId);
    return [...enAttente];
  }

  // ── Préférences ────────────────────────────────────────────────────────────

  agentRetenu(page: AgentPage): string | null {
    return this.agentsRetenus.get(page) ?? null;
  }

  retenirAgent(page: AgentPage, agent: string): void {
    this.agentsRetenus.set(page, agent);
  }

  modeleRetenu(agent: string): string | null {
    if (this.modelesRetenus.has(agent)) return this.modelesRetenus.get(agent) ?? null;
    return this.lire(PREFIXE_MODELE + agent);
  }

  retenirModele(agent: string, modele: string | null): void {
    this.modelesRetenus.set(agent, modele);
    this.ecrire(PREFIXE_MODELE + agent, modele);
  }

  get replie(): boolean {
    return this.replieEnSession ?? this.lire(CLE_REPLI) === '1';
  }

  set replie(valeur: boolean) {
    this.replieEnSession = valeur;
    this.ecrire(CLE_REPLI, valeur ? '1' : null);
  }

  // ── Détail ─────────────────────────────────────────────────────────────────

  private url(chemin: string): string {
    return this.configuration.getEndpointFor(chemin);
  }

  /**
   * `noRetry` : rejouer un tour le ferait payer deux fois, et rejouer un ajout au parc
   * ferait refuser comme « déjà présent » un site qui vient d'être créé, dont les
   * bâtiments à recalculer seraient alors perdus.
   */
  private optionsLongues(): { async: boolean; noRetry: boolean } {
    return { async: this.requetes.getDispatchActive(), noRetry: true };
  }

  /** En navigation privée, ou données de site bloquées, `localStorage` lève. */
  private lire(cle: string): string | null {
    try {
      return localStorage.getItem(cle);
    } catch {
      return null;
    }
  }

  private ecrire(cle: string, valeur: string | null): void {
    try {
      if (valeur === null) localStorage.removeItem(cle);
      else localStorage.setItem(cle, valeur);
    } catch {
      // Stockage indisponible : le choix vaut pour la session en cours.
    }
  }
}
