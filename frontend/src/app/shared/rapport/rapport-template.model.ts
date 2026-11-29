/**
 * Le plan d'un rapport de parc.
 *
 * **Un plan ne décrit aucun graphique.** Il cite les éléments du tableau de bord
 * (`globaltemplate`) par leur identifiant, et il ordonne. C'est la raison pour
 * laquelle « reproduire les graphiques sous les formes choisies dans l'analyse
 * de parc » ne demande aucun code de dessin nouveau : il n'y a qu'une
 * définition de chaque graphique, et le rapport n'en est qu'un ordre de
 * passage. Une forme se règle donc à un seul endroit, l'éditeur de tableau de
 * bord.
 *
 * **Et il ne porte aucun chiffre.** Les valeurs arrivent par des placeholders
 * d'un vocabulaire fermé, résolus au rendu depuis l'instantané
 * (`POST /v1/parcinstantane`) — le même mécanisme que les `{{champ}}` de la
 * carte d'identité. Le gardien côté serveur (`display/guard.verifier_rapport`)
 * refuse un placeholder hors vocabulaire et **avertit** sur un chiffre écrit
 * hors placeholder : c'est ce qui empêche l'agent du rapport d'inventer une
 * moyenne dans un document qui a l'air vérifié.
 *
 * Miroir de `backend/pyabcd/api/v1/display/schemas.py` (`RAPPORT_SCHEMA`,
 * `SECTIONS_RAPPORT`). Les deux sont tenus de rester d'accord : le serveur
 * refuse toute clé non prévue, donc une propriété ajoutée ici sans l'être
 * là-bas rendrait le plan inenregistrable.
 *
 * Voir `.doc/documentation_technique/11-rapport-de-parc.md`, § 6 et § 7.
 */

/** Le vocabulaire fermé des placeholders à nom fixe. */
export const PLACEHOLDERS_RAPPORT = [
  'parc.effectif',
  'parc.filtre_principal',
  'parc.filtre_secondaire',
  'parc.date',
  'croisement.classes',
  'croisement.methode',
  'croisement.effectif',
  'croisement.ecartes',
  'pires.nombre',
  'pires.liste',
  'methode.nom',
] as const;

/** Champs d'une classe du croisement : `{{classe:3.distinctifs}}`. */
export const CHAMPS_CLASSE = ['effectif', 'severite', 'distinctifs', 'completude'] as const;

/**
 * Champs d'un indicateur : `{{indicateur:NOTE globale Enveloppe.moyenne}}`.
 * Le nom est le nom **d'affichage**, celui que montre le tableau de bord.
 */
export const CHAMPS_INDICATEUR = [
  'moyenne', 'mediane', 'q1', 'q3', 'incomplets', 'renseignes',
] as const;

/**
 * Plafond des fiches reproduites dans un rapport, et valeur par défaut.
 * Chaque fiche coûte quatre lectures et un appariement de jumeau : au-delà du
 * plafond, le serveur refuse le plan plutôt que de laisser un export mettre
 * des minutes sans le dire.
 */
export const FICHES_MAX = 20;
export const FICHES_DEFAUT = 8;

/**
 * Ce qu'une section de synthèse peut montrer du croisement.
 *
 * Écrit en liste et non en union de littéraux : l'éditeur du bloc « Rapport »
 * doit pouvoir **énumérer** les trois cases à cocher, et une union de types ne
 * s'énumère pas à l'exécution. Le type en dérive, de sorte que la liste et le
 * type ne peuvent pas diverger.
 */
export const PARTIES_SYNTHESE = ['classes', 'classement', 'non_analysables'] as const;
export type PartieSynthese = typeof PARTIES_SYNTHESE[number];

/**
 * Les cinq types de section, pour la liste « ajouter une section ». Même raison
 * que ci-dessus.
 *
 * `satisfies` interdit d'y écrire un type que `SectionRapport` ne connaît pas —
 * mais **il ne dit rien d'un type qui manquerait** : une liste incomplète
 * satisfait toujours. C'est le miroir côté serveur
 * (`display/test_rapport.MiroirTypeScriptTest`) qui vérifie l'égalité avec
 * `SECTIONS_RAPPORT`, et donc la complétude. Les deux contrôles sont
 * nécessaires et aucun ne remplace l'autre.
 */
export const TYPES_SECTION = [
  'texte', 'synthese', 'chapitre', 'modules', 'fiches',
] as const satisfies readonly SectionRapport['type'][];
export type TypeDeSection = typeof TYPES_SECTION[number];

/** Les trois méthodes de regroupement admises par `croisement.methode`. */
export const METHODES_CROISEMENT = ['auto', 'ward', 'kmeans2'] as const;
export type MethodeCroisement = typeof METHODES_CROISEMENT[number];

/**
 * Bornes du croisement, miroirs de `RAPPORT_SCHEMA`
 * (backend `display/schemas.py`). Les poser ici permet à l'éditeur de borner à
 * la saisie ce que le gardien refuserait à l'enregistrement.
 */
export const CLASSES_MIN = 2;
export const CLASSES_MAX = 8;
export const PIRES_MAX = 50;

/** Un bloc de texte. Ses chiffres viennent des placeholders, jamais du texte. */
export interface SectionTexte {
  id: string;
  type: 'texte';
  titre?: string;
  contenu: string;
}

/** Les familles de profils, le classement, et ce qui en a été écarté. */
export interface SectionSynthese {
  id: string;
  type: 'synthese';
  titre?: string;
  montrer: PartieSynthese[];
}

/**
 * Un chapitre de graphiques.
 *
 * `kind_id` : une méthode de calcul ; `-1` pour la vue « toutes les méthodes »
 * (les indicateurs finaux) ; `'chaque'` répète la section pour chaque méthode
 * de `chapitres_par_methode`. C'est `'chaque'` qui produit « un chapitre par
 * kind » sans écrire treize chapitres à la main.
 *
 * `elements` : des identifiants d'éléments du `globaltemplate`, dans l'ordre
 * où le chapitre les montre.
 */
export interface SectionChapitre {
  id: string;
  type: 'chapitre';
  titre?: string;
  kind_id: number | 'chaque';
  elements: string[];
}

/**
 * Les blocs de module (`pr_*`, `bt_*`).
 *
 * Ils lisent les tables des modules métier, pas les indicateurs d'une méthode :
 * ils n'ont pas de version « par kind » et ne se répètent donc jamais. Les
 * colonnes réservées du Bilan thermique (« BT … »), elles, sont des colonnes du
 * parc et se donnent en `parameters` d'un élément ordinaire : elles peuvent
 * figurer dans un chapitre.
 */
export interface SectionModules {
  id: string;
  type: 'modules';
  titre?: string;
  elements: string[];
}

/**
 * Les cartes d'identité des bâtiments critiques, **dans** le document.
 *
 * `source: 'pires'` prend le haut du classement du croisement ; `'liste'` prend
 * `batiments`. Le nombre est plafonné par `RapportParc.fiches.nombre`.
 */
export interface SectionFiches {
  id: string;
  type: 'fiches';
  titre?: string;
  source: 'pires' | 'liste';
  batiments?: number[];
}

export type SectionRapport =
  | SectionTexte
  | SectionSynthese
  | SectionChapitre
  | SectionModules
  | SectionFiches;

/** Réglages du croisement automatique, passés tels quels à l'instantané. */
export interface CroisementRapport {
  /** `-1` : l'indicateur final de chaque méthode. C'est le défaut. */
  kind_id: number;
  /**
   * `'auto'` laisse le serveur choisir selon l'effectif — Ward en dessous de
   * 2 000 bâtiments parce qu'il est déterministe, k-moyennes à graine fixe
   * au-delà parce que la matrice des distances de Ward ne tiendrait plus en
   * mémoire. Les deux autres valeurs forcent.
   */
  methode: MethodeCroisement;
  /** `null` : le serveur essaie de 2 à 8 classes et garde la meilleure silhouette. */
  classes: number | null;
  /** En dessous, un bâtiment ne participe pas au croisement et est compté à part. */
  completude_min: number;
  /** Taille du classement des plus critiques. */
  pires: number;
}

export interface FichesRapport {
  nombre: number;
  /** `'groupe'` : le gabarit de carte d'identité du groupe ; `'defaut'` : celui livré. */
  gabarit: 'groupe' | 'defaut';
  /**
   * Identifiants d'éléments de la carte d'identité à ne pas reproduire dans le
   * rapport — les vues 3D, typiquement, qui pèsent lourd à l'export. Écarter
   * ici ne touche pas au gabarit du groupe.
   */
  elements_exclus?: string[];
}

export interface RapportParc {
  version: string;
  couverture?: { titre: string; sous_titre?: string; image?: string };
  /** Un sommaire bâti depuis les titres de sections. */
  sommaire?: boolean;
  /** Pied de page. Placeholders admis — c'est là que vit la date de l'instantané. */
  pied?: string;
  sections: SectionRapport[];
  croisement?: CroisementRapport;
  fiches?: FichesRapport;
  /**
   * Les méthodes que parcourt un chapitre `kind_id: 'chaque'`. Absent : les
   * méthodes du groupe, dans l'ordre que rend le serveur.
   */
  chapitres_par_methode?: number[];
}

/** Les sections qui montent un panneau de tableau de bord. */
export function estSectionDeGraphiques(
  section: SectionRapport,
): section is SectionChapitre | SectionModules {
  return section.type === 'chapitre' || section.type === 'modules';
}
