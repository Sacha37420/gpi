/**
 * Ce que la page transmet à l'assistant « Rapport de parc ».
 *
 * **L'agent ne lit pas le parc : il lit ce que la page affiche.** Les chiffres
 * qu'il cite viennent de l'instantané déjà calculé et déjà montré à
 * l'utilisateur, transmis dans le `contexte` de la requête. Un second appel de
 * `/v1/parcinstantane` côté serveur coûterait un calcul complet de parc par
 * tour, et surtout il porterait une **autre date** : l'agent décrirait un parc
 * que le document affiché ne montre pas.
 *
 * **Ce qui est retiré en route, et pourquoi.** Le contexte est borné côté
 * serveur (`MAX_CONTEXTE`), et surtout trois parties de l'instantané ne servent
 * à rien à un agent qui nomme et ordonne :
 *
 * - **les distributions** — vingt classes par colonne et par population. C'est
 *   la partie la plus lourde de l'instantané, et elle ne sert qu'à dessiner ;
 * - **les statistiques des populations filtrées**. Ce retrait n'est pas une
 *   économie, c'est une garantie : les placeholders d'indicateur
 *   (`{{indicateur:…moyenne}}`) résolvent tous sur la population **sans
 *   filtre**. Transmettre les autres laisserait l'agent commenter un chiffre
 *   que le document ne montrera jamais ;
 * - **la queue du classement**, au-delà de ce qu'un agent peut citer. Ce qui est
 *   plafonné ici est dit : l'outil `lire_croisement` rend le compte exact des
 *   bâtiments écartés depuis `ecartes`, qui n'est jamais tronqué.
 *
 * Voir `.doc/documentation_technique/11-rapport-de-parc.md`, § 9.
 */

import { DashboardTemplate } from '../dashboard/dashboard-template.model';
import {
  CroisementInstantane, InstantaneParc, SectionInstantane,
} from './rapport-instantane.model';
import { RapportParc } from './rapport-template.model';
import { MethodeDuRapport } from './rapport-rendu';

/**
 * Bâtiments du classement transmis. Le serveur en rend cinquante par défaut, et
 * l'outil n'en détaille jamais plus de trente : ce plafond-ci ne coupe donc que
 * les classements qu'un administrateur a explicitement demandés plus longs.
 */
export const CLASSEMENT_POUR_AGENT = 50;

/**
 * Bâtiments non analysables transmis. Leur **nombre** est ce qui compte, et il
 * se lit dans `ecartes` : la liste ne sert qu'à en nommer quelques-uns.
 */
export const NON_ANALYSABLES_POUR_AGENT = 20;

/** Un élément du tableau de bord qu'un chapitre du plan peut citer. */
export interface ElementCitable {
  id: string;
  type: string;
}

export interface MethodeCitable {
  kind_id: number;
  nom: string | null;
}

export interface ContexteAgentRapport {
  /** Le plan affiché, modifications non enregistrées comprises. */
  plan: RapportParc;
  /** L'instantané affiché, allégé de ce qui ne sert qu'à dessiner. */
  instantane: InstantaneParc;
  methodes: MethodeCitable[];
  /**
   * Les éléments du tableau de bord **affiché**. Transmis parce que le serveur
   * ne les connaît pas quand le groupe n'a pas enregistré de `globaltemplate` :
   * il affiche alors celui livré avec l'application. Sans cette liste, tout
   * chapitre citant ses éléments serait refusé.
   */
  elements: ElementCitable[];
}

/** Les statistiques d'un chapitre, réduites à la population sans filtre. */
function sectionAllegee(section: SectionInstantane): SectionInstantane {
  const statistiques: SectionInstantane['statistiques'] = {};
  for (const [colonne, parPopulation] of Object.entries(section.statistiques ?? {})) {
    statistiques[colonne] = {
      no_filter: parPopulation.no_filter,
      principal_filter: null,
      secondary_filter: null,
    };
  }
  return { ...section, statistiques, distributions: {} };
}

function croisementAllege(croisement: CroisementInstantane): CroisementInstantane {
  return {
    ...croisement,
    batiments: (croisement.batiments ?? []).slice(0, CLASSEMENT_POUR_AGENT),
    non_analysables: (croisement.non_analysables ?? []).slice(0, NON_ANALYSABLES_POUR_AGENT),
  };
}

/**
 * Le contexte d'un tour, construit depuis ce que la page affiche.
 *
 * Fonction pure, et volontairement : c'est elle qui décide ce qu'un modèle verra
 * du parc de l'utilisateur, et cette décision doit pouvoir se lire et se tester
 * sans monter une page.
 */
export function contexteDeLAgent(
  plan: RapportParc,
  instantane: InstantaneParc,
  methodes: MethodeDuRapport[],
  template: DashboardTemplate | null,
): ContexteAgentRapport {
  return {
    plan,
    instantane: {
      instantane: instantane.instantane,
      indicateurs: instantane.indicateurs,
      sections: (instantane.sections ?? []).map(sectionAllegee),
      croisement: instantane.croisement ? croisementAllege(instantane.croisement) : null,
    },
    methodes: methodes.map(m => ({ kind_id: m.kind_id, nom: m.nom })),
    elements: (template?.elements ?? []).map(e => ({ id: e.id, type: e.type })),
  };
}
