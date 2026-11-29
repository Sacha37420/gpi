/**
 * L'instantané de parc, tel que `POST /v1/parcinstantane` le rend.
 *
 * **Un appel, une réponse, une date.** Tout le rapport se construit sur un seul
 * instantané : ses populations sont résolues une fois, et tous ses chiffres
 * décrivent donc le même parc au même moment. La page d'analyse, elle, continue
 * d'appeler `statsgetdata` et `statsgetdistrib` — elle n'a besoin ni de la
 * matrice ni du croisement.
 *
 * Miroir de `backend/pyabcd/api/v1/endpoints/statistics/parc_instantane.py`.
 *
 * **Toutes les clés sont des noms de colonne**, jamais des noms d'affichage :
 * c'est la convention de `statsgetdata`, et le nom lisible voyage à côté, dans
 * `indicateurs[colonne].nom`. Deux conventions de clés dans une même réponse
 * finiraient par se croiser.
 *
 * Voir `.doc/documentation_technique/11-rapport-de-parc.md`, § 4 et § 5.
 */

import { ParameterDistribution, StatisticalData } from '../dashboard/dashboard-template.model';

/** Les trois populations, et ce qui les a choisies. */
export interface EnTeteInstantane {
  /** ISO 8601 à la seconde. C'est la date que le pied de page du rapport écrit. */
  date: string;
  group_id: number;
  populations: {
    parc: number;
    filtre_principal: number | null;
    filtre_secondaire: number | null;
  };
  /**
   * Les filtres rendus en français (« Usage = Bureaux ; Commune contient Lyon »).
   * Une sélection de deux cents bâtiments sans un mot sur ce qui les a choisis
   * n'est pas une population, c'est un nombre.
   */
  filtres_lisibles: {
    principal: string | null;
    secondaire: string | null;
  };
}

/**
 * Les statistiques d'un indicateur sur une population.
 *
 * Identique à `StatisticalData`, **sauf `categories`, qui peut être `null`** :
 * c'est le cas d'une grandeur physique dont aucune méthode ne déclare de
 * seuils. Découper des kWh à 1,5 / 2,5 / 3,5 rangerait tout le parc dans une
 * seule catégorie, et le tableau aurait l'air juste ; l'instantané refuse donc
 * de les compter et dit pourquoi dans `indicateurs[colonne].categories_raison`.
 *
 * Le panneau de tableau de bord, lui, exige des catégories
 * (`getCategoryBar` lit `stats.categories.incomplets`) : c'est
 * `rapport-rendu.donneesDeSection` qui fait la conversion, et c'est le seul
 * endroit où elle a lieu.
 */
export interface StatistiquesInstantane extends Omit<StatisticalData, 'categories'> {
  categories: StatisticalData['categories'] | null;
}

export interface StatistiquesParPopulation {
  no_filter: StatistiquesInstantane;
  principal_filter: StatistiquesInstantane | null;
  secondary_filter: StatistiquesInstantane | null;
}

/** Ce que l'instantané sait d'un indicateur cité. */
export interface IndicateurInstantane {
  /** Nom d'affichage — celui qu'un administrateur lit dans son template. */
  nom: string;
  kind_id: number | null;
  kind: string | null;
  /** Les méthodes qui déclarent cette colonne. Plusieurs peuvent la partager. */
  kinds: string[];
  /** Est-ce l'indicateur final de sa méthode, celui de la vue toutes méthodes ? */
  finale: boolean;
  /** Colonne réservée, projetée par un module métier (« BT … », « PR … »). */
  reservee: boolean;
  unite: string | null;
  seuils: number[] | null;
  seuils_declares: boolean;
  sens: 'direct' | 'indirect';
  titres: string[];
  /** Une valeur « conseil » : aucune statistique ne s'y calcule. */
  texte: boolean;
  /** Colonne du parc qu'aucune méthode ne déclare plus (indicateur renommé). */
  inconnue?: boolean;
  /** D'où viennent les catégories, ou `null` si elles n'ont pas été comptées. */
  categories: string | null;
  categories_raison?: string;

  // ── La complétude, donnée de premier rang et non note de bas de page ──
  /** Valeurs exploitables. */
  renseignes: number;
  /** Valeurs à `-1` : le calcul n'a pas conclu. */
  incomplets: number;
  /** Rien en base. */
  absents: number;
  /** `renseignes / effectif du parc`. */
  completude: number;
}

/** Un chapitre de l'instantané : une méthode, ses paramètres, ses chiffres. */
export interface SectionInstantane {
  /** La méthode, ou `-1` pour la vue toutes méthodes. */
  kind_id: number;
  /** Les colonnes effectivement retenues, dans l'ordre servi. */
  parameters: string[];
  bins: number;
  /** Colonnes introuvables, nommées plutôt que tues. */
  ignores: string[];
  /** Colonnes de texte écartées : `AVG` aurait emporté tout l'instantané. */
  textes: string[];
  statistiques: Record<string, StatistiquesParPopulation>;
  distributions: Record<string, ParameterDistribution>;
}

export interface ContributionCroisement {
  /** Nom de colonne. */
  indicateur: string;
  nom: string;
  /** 1 = très bon, 4 = très mauvais, au sens des seuils de sa méthode. */
  classe: number;
  valeur: number | null;
  ecart_au_parc: number | null;
}

export interface BatimentCroisement {
  id: number;
  identifiants: { id_site?: string | null; id_batiment?: string | null; id_section?: string | null };
  /** Famille de profils, ou `null` si le regroupement n'a pas eu lieu. */
  classe: number | null;
  /** Moyenne des classes des indicateurs **renseignés**. */
  severite: number | null;
  completude: number | null;
  /**
   * Ce qui explique sa place, sur ses valeurs **réelles**. Une valeur
   * substituée n'y figure jamais : le rapport ne doit pas écrire « mauvais à
   * cause de X » quand X a été remplacé par la médiane du parc.
   */
  contributions: ContributionCroisement[];
  /** Indicateurs imputés pour le regroupement seulement. */
  substitues: string[];
  manquants: string[];
}

export interface ProfilCroisement {
  classe: number;
  effectif: number;
  severite_moyenne: number | null;
  completude_moyenne: number | null;
  moyennes: Record<string, number | null>;
  ecarts_au_parc: Record<string, number | null>;
  /**
   * Les indicateurs dont la moyenne de la classe s'écarte le plus de celle du
   * parc. C'est ce qui permet de **nommer** une famille sans l'inventer.
   */
  distinctifs: string[];
}

export interface IndicateurEcarte {
  colonne: string;
  nom: string;
  raison: string;
}

export interface CroisementInstantane {
  /** Colonnes retenues pour le croisement. */
  indicateurs: string[];
  /** colonne → nom d'affichage. */
  noms: Record<string, string>;
  /** Celles qui entrent dans le regroupement (les autres n'ont pas de dispersion). */
  indicateurs_disperses: string[];
  indicateurs_ecartes: IndicateurEcarte[];
  effectif_parc: number;
  effectif_analyse: number;
  ecartes: { completude: number; aucune_valeur: number; seuil: number };
  /** `'ward'`, `'kmeans2'`, ou `null` si le regroupement n'a pas eu lieu. */
  methode: string | null;
  /** Pourquoi cette méthode, ou pourquoi aucune. Un échec n'est pas une absence. */
  methode_raison: string | null;
  seuil_bascule: number;
  graine: number | null;
  classes: number | null;
  silhouettes: Record<string, number>;
  silhouette_sur: number;
  profils: ProfilCroisement[];
  /** Le classement, plafonné. */
  batiments: BatimentCroisement[];
  classement_tronque: boolean;
  /** Les identifiants internes des plus critiques, dans l'ordre. */
  pires: number[];
  non_analysables: Array<{
    id: number;
    identifiants: BatimentCroisement['identifiants'];
    completude: number | null;
    renseignes: number;
  }>;
  kind_id: number;
  population: 'parc' | 'filtre_principal' | 'filtre_secondaire';
  methode_demandee: string;
  ignores: string[];
}

export interface InstantaneParc {
  instantane: EnTeteInstantane;
  indicateurs: Record<string, IndicateurInstantane>;
  sections: SectionInstantane[];
  croisement: CroisementInstantane | null;
}

/** Ce que l'on demande à `POST /v1/parcinstantane`. */
export interface DemandeInstantane {
  group_id: number;
  sections: Array<{
    kind_id: number;
    parameters: string[];
    bins?: number;
    distributions?: boolean;
  }>;
  croisement?: {
    kind_id?: number;
    parameters?: string[];
    methode?: string;
    classes?: number | null;
    completude_min?: number;
    pires?: number;
    classement?: number;
  };
  filtre_principal?: any[];
  filtre_secondaire?: any[];
  with_pot?: boolean;
  pot_only?: boolean;
}
