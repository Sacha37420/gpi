import { Injectable } from '@angular/core';
import { Observable, forkJoin, from, of, throwError } from 'rxjs';
import { catchError, map, switchMap } from 'rxjs/operators';

import { GroupService } from '../../services/group_service';
import { KindService } from '../../services/kind_service';
import { DashboardTemplate } from '../dashboard/dashboard-template.model';
import { DEFAULT_CARD_TEMPLATE } from '../identity-card/default-template.const';
import { FicheDataService } from '../identity-card/fiche-data.service';
import { CardTemplate, FicheAssemblee } from '../identity-card/identity-card-template.model';
import { DEFAULT_RAPPORT_TEMPLATE } from './default-rapport-template.const';
import { BatimentCroisement, DemandeInstantane, InstantaneParc } from './rapport-instantane.model';
import { RapportParc } from './rapport-template.model';
import {
  FichesDuRapport, MethodeDuRapport, batimentsALire, fichesDuPlan, fichesVides, gabaritAvecConseils,
  gabaritDeFiche, kindsDuPlan, parametresAutorises, parametresDuParc, sectionsADemander,
} from './rapport-rendu';

/**
 * Les refus de `/v1/parcinstantane`, en français.
 *
 * Un code d'erreur affiché tel quel à l'écran ne dit pas quoi corriger ; et ces
 * refus-là sont tous corrigibles, par le plan ou par le tableau de bord.
 */
const MESSAGES_INSTANTANE: Record<string, string> = {
  MISSING_SECTIONS:
    "Aucun chapitre n'a été demandé : le plan de rapport ne cite aucun élément du "
    + 'tableau de bord.',
  TROP_DE_SECTIONS:
    'Ce plan demande plus de chapitres que le serveur en calcule en un appel. '
    + 'Restreignez les méthodes du chapitre répété (« chapitres_par_methode »).',
  SECTION_SANS_PARAMETRE:
    "Un chapitre a été demandé sans aucun indicateur : vérifiez les listes blanches "
    + "d'indicateurs du tableau de bord pour les méthodes citées.",
  KIND_ID_INVALIDE: "Une méthode citée par le plan n'est pas un identifiant valide.",
  CROISEMENT_INVALIDE: 'Les réglages de croisement du plan ne sont pas lisibles.',
  METHODE_INCONNUE:
    "La méthode de regroupement demandée par le plan n'existe pas (« auto », "
    + '« ward » ou « kmeans2 »).',
  GROUPE_INCONNU: "Ce parc n'a pas de tables de données : aucun import n'a abouti.",
  MISSING_GROUP_ID: 'Aucun parc sélectionné.',
  INVALID_GROUP_ID: 'Parc invalide.',
};

/**
 * Pourquoi les fiches d'un rapport ne suivent pas le gabarit du groupe.
 *
 * `absent` n'y figure pas : aucun gabarit enregistré est le cas **normal** d'un
 * groupe neuf, et avertir là-dessus apprendrait à ignorer les avertissements.
 */
const MESSAGES_GABARIT_FICHE: Record<string, string> = {
  json:
    "Le gabarit de carte d'identité de ce groupe n'est pas un JSON lisible : les "
    + "fiches du rapport suivent le gabarit livré avec l'application.",
  vide:
    "Le gabarit de carte d'identité de ce groupe ne décrit aucun élément : les "
    + "fiches du rapport suivent le gabarit livré avec l'application.",
  erreur:
    "Le gabarit de carte d'identité de ce groupe n'a pas pu être lu : les fiches du "
    + "rapport suivent le gabarit livré avec l'application.",
};

/** Le message à afficher pour un échec de préparation de rapport. */
export function messageDeRapport(erreur: any): string {
  const code = erreur?.error?.error ?? erreur?.error;
  if (typeof code === 'string') {
    if (MESSAGES_INSTANTANE[code]) { return MESSAGES_INSTANTANE[code]; }
    if (code.startsWith('ERREUR_INSTANTANE')) {
      return `Le serveur n'a pas pu calculer l'instantané du parc : ${code}`;
    }
  }
  if (erreur instanceof Error && erreur.message) { return erreur.message; }
  if (erreur?.status === 401) { return "Vous n'avez pas accès à ce parc."; }
  return 'Erreur lors de la production du rapport.';
}

/** Ce qu'une page doit fournir pour obtenir un rapport. */
export interface DemandeDeRapport {
  groupId: number;
  /** Les méthodes du parc, dans l'ordre où le rapport les parcourra. */
  methodes: MethodeDuRapport[];
  /** Le tableau de bord du groupe : d'où viennent toutes les formes. */
  template: DashboardTemplate | null;
  filtrePrincipal: any[];
  filtreSecondaire: any[];
  withPot?: boolean;
  potOnly?: boolean;
  /**
   * Un plan imposé, au lieu de celui enregistré pour le groupe.
   *
   * C'est par là qu'arrive une proposition de l'assistant « Rapport de parc » :
   * la page reproduit le document sous ce plan **sans rien enregistrer**. Le
   * plan dicte les chapitres à calculer, donc un nouvel instantané et une
   * nouvelle date — et rien ne s'y contredit, parce que l'agent n'écrit aucun
   * chiffre : tout ce qu'il a rédigé passe par des placeholders que le rendu
   * résout sur l'instantané du moment. C'est à cela que sert cet invariant.
   */
  plan?: RapportParc;
  /** Pour écrire à l'écran l'étape en cours. Trois appels, pas un par requête. */
  etape?: (texte: string) => void;
}

export interface RapportPret {
  plan: RapportParc;
  instantane: InstantaneParc;
  methodes: MethodeDuRapport[];
  /** Les colonnes de chaque méthode : de quoi expliquer un chapitre vide. */
  parametres: Record<number, string[]>;
  /** colonne → nom d'affichage, toutes méthodes confondues. */
  libelles: Record<string, string>;
  /**
   * Les cartes d'identité des bâtiments critiques, et le gabarit qui les
   * dessine. Vide quand le plan n'en demande pas.
   */
  fiches: FichesDuRapport;
  /**
   * Ce qui s'est passé sans empêcher le rapport. **À AFFICHER** : le premier
   * de la liste est « le plan du groupe n'a pas pu être lu, celui livré a été
   * employé » — un rapport qui ignorerait silencieusement le plan d'un
   * administrateur serait pire qu'un rapport qui échoue.
   */
  avertissements: string[];
}

/**
 * Du plan à l'instantané : les trois appels d'un rapport, dans l'ordre.
 *
 * **Pourquoi un service et non la page.** L'enchaînement n'est pas linéaire :
 * le plan dit quelles méthodes interroger, les méthodes disent quelles colonnes
 * existent, et les colonnes disent ce que l'instantané doit calculer. Une page
 * qui le referait à la main finirait par demander les colonnes d'une méthode que
 * son plan ne cite pas, ou l'inverse — un chapitre vide dont personne ne saurait
 * dire si c'est le parc ou la requête qui manque.
 *
 * Voir `.doc/documentation_technique/11-rapport-de-parc.md`, § 4 et § 7.
 */
@Injectable({ providedIn: 'root' })
export class RapportService {

  constructor(
    private ficheData: FicheDataService,
    private groupService: GroupService,
    private kindService: KindService,
  ) {}

  /**
   * Prépare un rapport complet : plan du groupe, colonnes de chaque méthode
   * citée, puis l'instantané — **un seul** appel de données, dont tous les
   * chiffres portent la même date.
   */
  preparer(demande: DemandeDeRapport): Observable<RapportPret> {
    const avertissements: string[] = [];
    demande.etape?.(demande.plan
      ? 'Application du plan proposé…'
      : 'Lecture du plan de rapport du groupe…');

    // Un plan imposé ne relit pas celui du groupe : ce serait un appel pour
    // rien, et son avertissement « plan illisible » parlerait d'un plan que ce
    // rapport n'emploie pas.
    const source = demande.plan
      ? of(demande.plan)
      : this.lirePlan(demande.groupId, avertissements);

    return source.pipe(
      switchMap(plan => {
        // Un plan qui répète un chapitre « par méthode » sans liste de méthodes
        // ne rendrait que son chapitre transversal, sans un mot. Le dire.
        if (!demande.methodes.length
            && (plan.sections ?? []).some(s => s.type === 'chapitre' && s.kind_id === 'chaque')) {
          avertissements.push(
            "Les méthodes de calcul du parc n'ont pas pu être listées : les chapitres "
            + 'répétés par méthode sont absents de ce rapport.');
        }
        demande.etape?.('Lecture des indicateurs de chaque méthode…');
        return this.lireColonnes(plan, demande).pipe(map(colonnes => ({ plan, colonnes })));
      }),
      switchMap(({ plan, colonnes }) => {
        const sections = sectionsADemander(
          plan, demande.template, demande.methodes, colonnes.parametres);
        if (!sections.length) {
          return throwError(() => new Error(
            "Aucun chapitre à calculer : le plan ne cite aucun élément du tableau de bord "
            + "dont les indicateurs existent dans ce parc. Vérifiez le plan du groupe et "
            + "les listes blanches d'indicateurs du tableau de bord."));
        }
        demande.etape?.('Calcul de l\'instantané du parc…');
        return this.groupService.getParcInstantane(
          this.corps(plan, sections, colonnes.parametres, demande)
        ).pipe(map(instantane => ({
          plan,
          instantane,
          methodes: demande.methodes,
          parametres: colonnes.parametres,
          libelles: colonnes.libelles,
          fiches: fichesVides(),
          avertissements,
        })));
      }),
      // Quatrième étape, et la seule qui lise des bâtiments un par un. Elle est
      // ici et non dans la page pour la même raison que les trois autres : son
      // plafond, son gabarit et sa méthode se lisent tous dans le plan.
      switchMap(pret => this.ajouterLesFiches(pret, demande)),
    );
  }

  // ── Le plan ───────────────────────────────────────────────────────────────

  /**
   * Le plan du groupe, ou celui livré.
   *
   * Un plan illisible ou un appel en échec ne bloquent pas le rapport, mais ils
   * laissent une trace dans `avertissements` : retomber sur le plan par défaut
   * **sans le dire** ferait croire à l'administrateur que son plan est appliqué.
   */
  private lirePlan(groupId: number, avertissements: string[]): Observable<RapportParc> {
    return this.groupService.getRapportTemplate(groupId).pipe(
      map(reponse => {
        if (!reponse?.rapporttemplate) { return DEFAULT_RAPPORT_TEMPLATE; }
        try {
          return JSON.parse(reponse.rapporttemplate) as RapportParc;
        } catch {
          avertissements.push(
            "Le plan de rapport enregistré pour ce groupe n'est pas un JSON lisible : "
            + 'le plan livré avec l\'application a été employé à sa place.');
          return DEFAULT_RAPPORT_TEMPLATE;
        }
      }),
      catchError(() => {
        avertissements.push(
          "Le plan de rapport du groupe n'a pas pu être lu : le plan livré avec "
          + "l'application a été employé à sa place.");
        return of(DEFAULT_RAPPORT_TEMPLATE);
      }),
    );
  }

  // ── Les colonnes de chaque méthode ────────────────────────────────────────

  /**
   * Les colonnes que chaque méthode citée par le plan porte réellement.
   *
   * Un appel de métadonnées par méthode (`/v1/valuedatas`), en parallèle : ils
   * ne lisent aucune valeur de bâtiment. Une méthode dont la lecture échoue
   * rend une liste vide plutôt que d'emporter le rapport entier — son chapitre
   * dira qu'il n'a pas d'indicateur, et les autres seront là.
   */
  private lireColonnes(plan: RapportParc, demande: DemandeDeRapport): Observable<{
    parametres: Record<number, string[]>;
    libelles: Record<string, string>;
  }> {
    const kinds = kindsDuPlan(plan, demande.methodes);
    if (!kinds.length) {
      return of({ parametres: {}, libelles: {} });
    }
    const lectures = kinds.map(kindId =>
      this.kindService.getColumns(kindId, demande.groupId).pipe(
        catchError(() => of({ inputs: [], calculated_values: [] })),
        map(reponse => ({ kindId, reponse })),
      ));

    return forkJoin(lectures).pipe(map(reponses => {
      const parametres: Record<number, string[]> = {};
      const libelles: Record<string, string> = {};
      for (const { kindId, reponse } of reponses) {
        const retenus = parametresDuParc(reponse, demande.template);
        parametres[kindId] = retenus.colonnes;
        Object.assign(libelles, retenus.libelles);
      }
      return { parametres, libelles };
    }));
  }

  // ── Les fiches des bâtiments critiques ────────────────────────────────────

  /**
   * Les cartes d'identité, quand le plan en demande.
   *
   * **Lues ici, et non par le panneau d'affichage**, pour trois raisons :
   *
   * - elles ne viennent pas de l'instantané. Chaque fiche coûte quatre lectures
   *   et un appariement de jumeau, et la page des fiches sait déjà le faire ;
   * - un rapport doit être **complet quand il s'affiche**. Des fiches qui
   *   arriveraient après le montage du document mettraient l'export du lot 7 en
   *   concurrence avec elles : `attendreLeRendu` aurait rendu la main sur des
   *   cartes encore vides, et le PDF porterait des rectangles blancs ;
   * - rien n'est lu si rien n'est demandé : un plan sans section de fiches ne
   *   déclenche pas un seul appel.
   */
  private ajouterLesFiches(
    pret: RapportPret, demande: DemandeDeRapport,
  ): Observable<RapportPret> {
    if (!(pret.plan.sections ?? []).some(s => s.type === 'fiches')) { return of(pret); }

    const aLire = batimentsALire(fichesDuPlan(pret.plan, pret.instantane.croisement));
    // Aucun bâtiment désigné : chaque section écrit déjà laquelle des trois
    // causes la laisse vide. Rien à lire, et rien à ajouter à ce message.
    if (!aLire.length) { return of(pret); }

    return from(this.assemblerLesFiches(pret, demande, aLire));
  }

  private async assemblerLesFiches(
    pret: RapportPret, demande: DemandeDeRapport, aLire: BatimentCroisement[],
  ): Promise<RapportPret> {
    // La méthode du croisement, et non celle du sélecteur de la page : les
    // bâtiments du classement ont été désignés sous celle-là. En lire les fiches
    // sous une autre montrerait d'autres notes que celles qui les ont classés.
    const kindId = pret.plan.croisement?.kind_id ?? -1;

    const carte = await this.gabaritDesFiches(pret, demande.groupId);
    const derive = gabaritDeFiche(carte, pret.plan);
    pret.avertissements.push(...derive.avertissements);

    demande.etape?.('Indicateurs des cartes d\'identité…');
    const contexte = await this.ficheData.contexte(demande.groupId, kindId, {
      // Les méthodes du parc plutôt que la liste complète du serveur : sous la
      // vue « toutes les méthodes », les colonnes de conseils se découvrent
      // méthode par méthode, et celles des autres parcs ne servent à rien.
      // Liste vide : on retombe sur la liste du serveur, faute de mieux.
      methodes: demande.methodes.length
        ? demande.methodes.map(m => ({ id: m.kind_id, name: m.nom }))
        : undefined,
      avecConseils: gabaritAvecConseils(derive.template),
    });

    const parBatiment: Record<number, FicheAssemblee> = {};
    let faites = 0;
    await Promise.all(aLire.map(batiment =>
      this.ficheData.fiche(demande.groupId, {
        id: batiment.id,
        // Le croisement rend les trois identifiants : c'est par eux que le
        // jumeau potentiel se cherche. Absents, la recherche ne trouve rien et
        // la fiche dit « pas de potentiel » — ce qui est exact.
        idSite: batiment.identifiants?.id_site ?? '',
        idBatiment: batiment.identifiants?.id_batiment ?? '',
        idSection: batiment.identifiants?.id_section ?? '',
      }, contexte).then(assemblee => {
        parBatiment[batiment.id] = assemblee;
        faites += 1;
        demande.etape?.(
          `Cartes d'identité des bâtiments critiques (${faites}/${aLire.length})…`);
      })));

    return {
      ...pret,
      fiches: { gabarit: derive.template, params: contexte.params, kindId, parBatiment },
    };
  }

  /**
   * Le gabarit de carte à employer : celui du groupe, ou celui livré si le plan
   * le demande (`fiches.gabarit: 'defaut'`) ou si celui du groupe est
   * inutilisable — et on le dit alors.
   */
  private async gabaritDesFiches(pret: RapportPret, groupId: number): Promise<CardTemplate> {
    if (pret.plan.fiches?.gabarit === 'defaut') { return DEFAULT_CARD_TEMPLATE; }
    const lu = await this.ficheData.gabaritDuGroupe(groupId);
    const message = lu.raison ? MESSAGES_GABARIT_FICHE[lu.raison] : null;
    if (message) { pret.avertissements.push(message); }
    return lu.template;
  }

  // ── Le corps de la requête d'instantané ───────────────────────────────────

  /**
   * La demande d'instantané, telle que le plan la dicte.
   *
   * Le croisement y porte sa **liste blanche** : `kind_parameters` de l'éditeur
   * de tableau de bord arrive jusqu'au serveur par ce chemin et par lui seul —
   * l'endpoint ne lit aucun template d'affichage. Sans cela, un administrateur
   * qui a restreint la vue « toutes méthodes » à cinq indicateurs verrait le
   * classement en employer treize.
   */
  private corps(
    plan: RapportParc,
    sections: Array<{ kind_id: number; parameters: string[]; bins: number; distributions: boolean }>,
    parametres: Record<number, string[]>,
    demande: DemandeDeRapport,
  ): DemandeInstantane {
    const corps: DemandeInstantane = {
      group_id: demande.groupId,
      sections,
      filtre_principal: demande.filtrePrincipal ?? [],
      filtre_secondaire: demande.filtreSecondaire ?? [],
      with_pot: !!demande.withPot,
      pot_only: !!demande.potOnly,
    };

    if (plan.croisement) {
      const kindId = plan.croisement.kind_id ?? -1;
      const blanche = parametresAutorises(
        demande.template, kindId, parametres[kindId] ?? []);
      corps.croisement = {
        kind_id: kindId,
        methode: plan.croisement.methode,
        classes: plan.croisement.classes,
        completude_min: plan.croisement.completude_min,
        pires: plan.croisement.pires,
      };
      if (blanche.length) {
        corps.croisement.parameters = blanche;
      }
    }
    return corps;
  }
}
