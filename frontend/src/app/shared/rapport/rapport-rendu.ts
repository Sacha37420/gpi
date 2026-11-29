/**
 * Du plan à ce qui s'affiche : fonctions **pures**, sans Angular ni réseau.
 *
 * Elles portent les trois règles qui décident du contenu d'un rapport, et
 * aucune n'est évidente :
 *
 * 1. **la résolution des paramètres par méthode** (§ 7 du document 11) — sans
 *    elle, un élément à liste explicite rendrait un graphique vide sous une
 *    autre méthode ;
 * 2. **la dérivation du template** — la grille du tableau de bord et les seuls
 *    éléments cités, dans l'ordre cité ;
 * 3. **la résolution des placeholders** — le seul chemin par lequel un chiffre
 *    entre dans un texte de rapport.
 *
 * Elles sont séparées du composant pour pouvoir se lire et se raisonner sans
 * monter Angular. Il n'y a pas de banc de test TypeScript dans ce dépôt : ce
 * qui se vérifie côté serveur l'est par `display/test_rapport.py`, et
 * `MiroirTypeScriptTest` y garde l'accord des deux vocabulaires de
 * placeholders.
 */

import {
  DashboardData, DashboardElement, DashboardTemplate, DistChartElement, ParameterStats,
  StatisticalData, estElementDeModule,
} from '../dashboard/dashboard-template.model';
import {
  AvailableCardParams, CardTemplate, FicheAssemblee,
} from '../identity-card/identity-card-template.model';
import {
  BatimentCroisement, CroisementInstantane, InstantaneParc, SectionInstantane,
  StatistiquesInstantane,
} from './rapport-instantane.model';
import {
  FICHES_DEFAUT, FICHES_MAX, RapportParc, SectionChapitre, SectionFiches, SectionModules,
  SectionRapport,
} from './rapport-template.model';

/**
 * Premier identifiant de panneau d'un rapport.
 *
 * **C'est ce qui règle le piège des identifiants du DOM.**
 * `DashboardPanelComponent` dérive ses conteneurs de graphique de `panelId` et
 * de l'`id` de l'élément (`dash-radar-${panelId}-${el.id}`). Un plan cite
 * légitimement le même élément dans treize chapitres — c'est tout l'intérêt de
 * `kind_id: 'chaque'` — et sans un `panelId` distinct par chapitre, treize
 * radars viseraient le même nœud : `getElementById` n'en rendrait qu'un, et
 * douze resteraient vides **sans une erreur**. Le mécanisme existait déjà pour
 * l'aperçu de l'éditeur (`panelId = 9999`) ; le rapport s'en sert.
 *
 * On part de 100 pour ne croiser ni la page d'analyse (`0`) ni cet aperçu.
 */
export const PANEL_ID_DEPART = 100;

/**
 * Premier `cardIndex` des fiches d'un rapport.
 *
 * Même piège que `PANEL_ID_DEPART`, un étage plus bas : `IdentityCardComponent`
 * dérive ses conteneurs de `cardIndex` et de l'`id` de l'élément
 * (`radar-${cardIndex}-${el.id}`, `module-${cardIndex}-…`). Huit fiches
 * partagent le MÊME gabarit, donc les mêmes `el.id` : sans index distinct,
 * `getElementById` rendrait toujours le premier conteneur et le radar du premier
 * bâtiment se retrouverait dans les huit fiches — sans erreur, avec des chiffres
 * plausibles.
 *
 * On part de 1000 pour ne croiser aucun des trois espaces déjà employés : les
 * fiches de la page des fiches (`0..N`), sa carte d'export cachée (`-1`) et
 * l'aperçu de l'éditeur (`9999`). Aucun ne partage une page avec le rapport
 * aujourd'hui ; c'est la même précaution que pour les panneaux, au même prix.
 */
export const CARD_INDEX_DEPART = 1000;

/** Une méthode de calcul du groupe. */
export interface MethodeDuRapport {
  kind_id: number;
  nom: string;
}

/**
 * Plafond de chapitres d'un instantané — miroir de `SECTIONS_MAX` côté serveur
 * (`parc_instantane.py`). Un plan qui le dépasse voit ses derniers chapitres
 * tomber ; ils écrivent alors « l'instantané ne porte pas de chapitre pour
 * cette méthode », et c'est exact. L'alternative — un `TROP_DE_SECTIONS` sur
 * tout l'appel — rendrait le rapport entier indisponible pour un parc qui
 * porte vingt-et-une méthodes.
 */
export const SECTIONS_MAX = 20;

/** Nombre de classes d'un histogramme, quand aucun élément n'en règle. */
export const BINS_DEFAUT = 20;

/** Libellé lisible des méthodes de regroupement rendues par le serveur. */
export const LIBELLE_METHODE: Record<string, string> = {
  ward: 'classification ascendante hiérarchique (Ward)',
  kmeans2: 'k-moyennes à graine fixe',
};

const CATEGORIES_VIDES: StatisticalData['categories'] = {
  incomplets: 0, tres_bons: 0, bons: 0, mauvais: 0, tres_mauvais: 0,
};

const PLACEHOLDER = /\{\{([^{}]{0,120})\}\}/g;

/** Ce qu'affiche un placeholder qui ne se résout sur rien. */
export const VALEUR_ABSENTE = '—';

// ── Mise en forme ────────────────────────────────────────────────────────────

export function nombreLisible(valeur: number | null | undefined): string {
  if (valeur === null || valeur === undefined || !isFinite(valeur)) { return VALEUR_ABSENTE; }
  return valeur.toLocaleString('fr-FR');
}

export function decimalLisible(valeur: number | null | undefined, chiffres = 2): string {
  if (valeur === null || valeur === undefined || !isFinite(valeur)) { return VALEUR_ABSENTE; }
  return valeur.toLocaleString('fr-FR', {
    minimumFractionDigits: chiffres, maximumFractionDigits: chiffres,
  });
}

export function pourcentLisible(part: number | null | undefined): string {
  if (part === null || part === undefined || !isFinite(part)) { return VALEUR_ABSENTE; }
  return `${Math.round(part * 100)} %`;
}

export function dateLisible(iso: string | null | undefined): string {
  if (!iso) { return VALEUR_ABSENTE; }
  const date = new Date(iso);
  if (isNaN(date.getTime())) { return iso; }
  return date.toLocaleString('fr-FR', { dateStyle: 'long', timeStyle: 'short' });
}

/**
 * Comment nommer un bâtiment dans un rapport.
 *
 * Son identifiant interne ne se lit pas : un rapport doit écrire « site S1,
 * bâtiment B3 ». On retombe sur l'identifiant interne seulement si le parc ne
 * porte aucun des trois.
 */
export function etiquetteBatiment(batiment: { id: number; identifiants?: BatimentCroisement['identifiants'] } | undefined | null): string {
  if (!batiment) { return VALEUR_ABSENTE; }
  const ids = batiment.identifiants ?? {};
  const morceaux = [ids.id_site, ids.id_batiment, ids.id_section]
    .filter(v => v !== null && v !== undefined && String(v).trim() !== '')
    .map(v => String(v));
  return morceaux.length ? morceaux.join(' / ') : `#${batiment.id}`;
}

// ── Ce que le parc offre comme paramètres ────────────────────────────────────

/** Une colonne telle que `/v1/valuedatas` la rend. */
export interface ColonneDuParc {
  name?: string;
  col_name?: string;
  type?: string;
}

/** La réponse de `/v1/valuedatas`, réduite à ce qui sert ici. */
export interface ColonnesDuParc {
  inputs?: ColonneDuParc[];
  calculated_values?: ColonneDuParc[];
}

/** Les types que les statistiques savent agréger — même liste que la page d'analyse. */
const TYPES_NUMERIQUES = [
  'number', 'float', 'double', 'integer', 'int', 'decimal', 'numeric',
];

export function estNumerique(type: string | null | undefined): boolean {
  return !!type && TYPES_NUMERIQUES.includes(type.toLowerCase());
}

/** Les colonnes qu'un élément du tableau de bord nomme **explicitement**. */
export function colonnesCitees(template: DashboardTemplate | null | undefined): string[] {
  const citees = new Set<string>();
  for (const element of template?.elements ?? []) {
    const selecteur = (element as { parameters?: 'auto' | string[] }).parameters;
    if (Array.isArray(selecteur)) { selecteur.forEach(p => citees.add(p)); }
  }
  return [...citees];
}

export interface ParametresDuParc {
  /** Noms de colonnes, dans l'ordre servi. */
  colonnes: string[];
  /** colonne → nom d'affichage. */
  libelles: Record<string, string>;
}

/**
 * Les paramètres qu'une méthode offre au rapport.
 *
 * **Les indicateurs calculés, et eux seuls par défaut** : c'est exactement ce
 * que la page d'analyse propose (`availableParameters`), et c'est voulu — un
 * rapport qui montrerait d'autres grandeurs que l'analyse ne serait plus « les
 * graphiques dans les formes choisies dans l'analyse de parc ».
 *
 * **Plus les colonnes de saisie qu'un élément nomme explicitement.** Les
 * colonnes réservées des modules (« BT … », « PR … ») sont des colonnes du parc
 * et peuvent légitimement figurer dans un chapitre ; `repartir()` côté serveur
 * les sait lire. Mais elles n'arrivent **jamais** par `parameters: 'auto'` :
 * le tableau de bord livré emploie `auto_pattern: '.*'`, qui déverserait dans
 * chaque chapitre toutes les surfaces et toutes les années de construction du
 * parc. Les citer est donc un geste explicite de l'administrateur.
 */
export function parametresDuParc(
  colonnes: ColonnesDuParc | null | undefined,
  template: DashboardTemplate | null | undefined,
): ParametresDuParc {
  const citees = new Set(colonnesCitees(template));
  const retenues: string[] = [];
  const libelles: Record<string, string> = {};

  const ajouter = (colonne: ColonneDuParc) => {
    const clef = colonne.col_name || colonne.name;
    if (!clef || libelles[clef] !== undefined) { return; }
    retenues.push(clef);
    libelles[clef] = colonne.name || clef;
  };

  for (const calculee of colonnes?.calculated_values ?? []) {
    if (estNumerique(calculee.type)) { ajouter(calculee); }
  }
  for (const entree of colonnes?.inputs ?? []) {
    const clef = entree.col_name || entree.name;
    if (estNumerique(entree.type) && clef && citees.has(clef)) { ajouter(entree); }
  }
  return { colonnes: retenues, libelles };
}

// ── Règle 1 : les paramètres d'un élément sous une méthode ───────────────────

/**
 * La liste blanche de la méthode, ou tous les paramètres disponibles.
 *
 * `kind_parameters` est indexé par `kind_id` **en chaîne**, et `"-1"` est une
 * clé légitime : c'est la liste blanche de la vue toutes méthodes. Absente ou
 * vide, tous les paramètres passent — même convention que la page d'analyse.
 */
export function parametresAutorises(
  template: DashboardTemplate | null | undefined,
  kindId: number,
  disponibles: string[],
): string[] {
  const blanche = template?.kind_parameters?.[String(kindId)];
  if (!blanche || !blanche.length) { return disponibles; }
  return disponibles.filter(p => blanche.includes(p));
}

/**
 * Les paramètres qu'un élément dessine réellement sous une méthode donnée.
 *
 * La règle du § 7, et elle mordrait sans cela :
 *
 * 1. `parameters: 'auto'` résout son motif contre la liste blanche de la
 *    méthode du chapitre — c'est le cas normal, et le seul qui suit chaque
 *    méthode ;
 * 2. une **liste explicite** est *intersectée* avec cette liste blanche. Un
 *    élément nommant les indicateurs de la méthode A rendrait sinon un
 *    graphique vide sous la méthode B ;
 * 3. une intersection vide se traite ailleurs (`templateDerive`) : l'élément
 *    n'est pas dessiné et le rapport écrit une ligne à sa place. Un blanc
 *    silencieux se lit comme une panne.
 */
export function parametresEffectifs(
  element: DashboardElement,
  template: DashboardTemplate | null | undefined,
  kindId: number,
  disponibles: string[],
): string[] {
  const autorises = parametresAutorises(template, kindId, disponibles);
  const selecteur = (element as { parameters?: 'auto' | string[] }).parameters;

  if (selecteur === undefined) { return autorises; }   // élément sans paramètres
  if (selecteur === 'auto') {
    const motif = (element as { auto_pattern?: string }).auto_pattern ?? '.*';
    let expression: RegExp;
    try {
      expression = new RegExp(motif, 'i');
    } catch {
      // Le gardien refuse un motif incompilable à l'enregistrement ; un
      // template plus ancien pourrait en porter un, et une page ne doit pas
      // tomber pour autant.
      expression = /.*/;
    }
    return autorises.filter(p => expression.test(p));
  }
  return selecteur.filter(p => autorises.includes(p));
}

// ── Règle 2 : le template dérivé d'un chapitre ───────────────────────────────

export interface ChapitreDerive {
  template: DashboardTemplate;
  /** Les éléments cités qu'on ne dessine pas, et la raison tient en un mot. */
  elementsSansParametre: string[];
}

/**
 * La grille du tableau de bord, et **les seuls éléments cités**, dans l'ordre
 * où la section les cite.
 *
 * Deux partis à connaître :
 *
 * - **les paramètres résolus sont figés dans l'élément dérivé.** Si on laissait
 *   `'auto'`, `DashboardPanelComponent.resolveParams` le résoudrait à nouveau
 *   contre `data.availableParameters` — **sans** la liste blanche de la
 *   méthode, qu'il ne lit pas. Figer ici est ce qui fait que la règle 1
 *   s'applique vraiment ;
 * - **l'ordre de citation devient l'ordre d'affichage**, un élément par rang.
 *   `col` et `col_span` sont conservés : un élément réglé sur une demi-largeur
 *   le reste. Deux éléments ne partagent plus une ligne, ce qui est le bon
 *   défaut pour un document qu'on lit de haut en bas et qu'on rastérise
 *   section par section.
 */
export function templateDerive(
  template: DashboardTemplate,
  idsCites: string[],
  kindId: number,
  disponibles: string[],
): ChapitreDerive {
  const parId = new Map((template.elements ?? []).map(el => [el.id, el]));
  const retenus: DashboardElement[] = [];
  const elementsSansParametre: string[] = [];
  let rang = 1;

  for (const id of idsCites) {
    const element = parId.get(id);
    if (!element) {
      // Le gardien refuse un identifiant inconnu à l'enregistrement, quand il
      // connaît la liste. Ici, on ne dessine rien plutôt que de tomber.
      elementsSansParametre.push(id);
      continue;
    }

    const aDesParametres = (element as { parameters?: unknown }).parameters !== undefined;
    if (aDesParametres && !estElementDeModule(element)) {
      const parametres = parametresEffectifs(element, template, kindId, disponibles);
      if (!parametres.length) {
        elementsSansParametre.push(id);
        continue;
      }
      retenus.push({
        ...element,
        parameters: parametres,
        position: { ...element.position, order: rang++ },
      } as DashboardElement);
      continue;
    }

    retenus.push({ ...element, position: { ...element.position, order: rang++ } });
  }

  return {
    template: { ...template, elements: retenus },
    elementsSansParametre,
  };
}

// ── Les données d'un chapitre ────────────────────────────────────────────────

function avecCategories(stats: StatistiquesInstantane): StatisticalData {
  // `categories: null` est le refus assumé de catégoriser une grandeur
  // physique sans seuils. Le panneau, lui, lit `stats.categories.incomplets`
  // sans précaution : on substitue des comptes nuls pour qu'il tienne, et le
  // chapitre écrit la raison à côté (`indicateursSansCategorie`). Sans cette
  // conversion, un seul kWh dans un chapitre ferait tomber la page.
  if (stats.categories) { return stats as StatisticalData; }
  return { ...stats, categories: { ...CATEGORIES_VIDES } };
}

/** Les libellés des trois populations, bâtis une fois pour tout le rapport. */
export function libellesDePopulation(instantane: InstantaneParc): DashboardData['filterLabels'] {
  const populations = instantane.instantane.populations;
  const filtres = instantane.instantane.filtres_lisibles;
  // Aucun nombre d'« exclus » ici, à la différence de la page d'analyse : la
  // complétude est propre à chaque indicateur, et un seul chiffre présenté
  // comme celui du parc serait faux. Le rapport l'écrit par indicateur.
  return {
    no_filter: `Parc entier (${nombreLisible(populations.parc)} bâtiments)`,
    principal_filter: populations.filtre_principal === null ? ''
      : `${filtres.principal ?? 'Sélection'} (${nombreLisible(populations.filtre_principal)} bâtiments)`,
    secondary_filter: populations.filtre_secondaire === null ? ''
      : `${filtres.secondaire ?? 'Sélection affinée'} (${nombreLisible(populations.filtre_secondaire)} bâtiments)`,
  };
}

export function donneesDeSection(
  instantane: InstantaneParc,
  section: SectionInstantane,
): DashboardData {
  const statisticsData: Record<string, ParameterStats> = {};
  for (const [colonne, parPopulation] of Object.entries(section.statistiques ?? {})) {
    statisticsData[colonne] = {
      no_filter: avecCategories(parPopulation.no_filter),
      principal_filter: parPopulation.principal_filter
        ? avecCategories(parPopulation.principal_filter) : null,
      secondary_filter: parPopulation.secondary_filter
        ? avecCategories(parPopulation.secondary_filter) : null,
    };
  }

  const parameterLabels: Record<string, string> = {};
  for (const colonne of section.parameters ?? []) {
    parameterLabels[colonne] = instantane.indicateurs[colonne]?.nom ?? colonne;
  }

  return {
    statisticsData,
    distributionData: section.distributions,
    availableParameters: section.parameters ?? [],
    parameterLabels,
    filterLabels: libellesDePopulation(instantane),
  };
}

/** Les indicateurs d'un chapitre qui n'ont reçu aucune catégorie, et pourquoi. */
export function indicateursSansCategorie(
  instantane: InstantaneParc,
  colonnes: string[],
): Array<{ nom: string; raison: string }> {
  const sorties: Array<{ nom: string; raison: string }> = [];
  for (const colonne of colonnes) {
    const description = instantane.indicateurs[colonne];
    if (description && description.categories === null) {
      sorties.push({
        nom: description.nom,
        raison: description.categories_raison
          ?? 'aucun seuil déclaré pour cette grandeur',
      });
    }
  }
  return sorties;
}

// ── Règle 3 : les placeholders ───────────────────────────────────────────────

export interface ContexteRapport {
  instantane: InstantaneParc;
  /** La méthode du chapitre courant, pour `{{methode.nom}}`. */
  methode: MethodeDuRapport | null;
}

/** La valeur d'un placeholder, ou `null` s'il ne se résout sur rien. */
export function valeurDuPlaceholder(nom: string, contexte: ContexteRapport): string | null {
  const { instantane, methode } = contexte;
  const entete = instantane.instantane;
  const croisement = instantane.croisement;

  switch (nom) {
    case 'parc.effectif':          return nombreLisible(entete.populations.parc);
    case 'parc.filtre_principal':  return entete.filtres_lisibles.principal ?? 'tout le parc';
    case 'parc.filtre_secondaire': return entete.filtres_lisibles.secondaire ?? 'aucune restriction';
    case 'parc.date':              return dateLisible(entete.date);
    case 'methode.nom':            return methode?.nom ?? null;
  }

  if (nom.startsWith('croisement.')) {
    if (!croisement) { return null; }
    switch (nom) {
      case 'croisement.classes':
        return croisement.classes === null ? VALEUR_ABSENTE : nombreLisible(croisement.classes);
      case 'croisement.methode':
        return croisement.methode
          ? (LIBELLE_METHODE[croisement.methode] ?? croisement.methode)
          : 'aucun regroupement';
      case 'croisement.effectif':
        return nombreLisible(croisement.effectif_analyse);
      case 'croisement.ecartes':
        return nombreLisible(croisement.ecartes.completude + croisement.ecartes.aucune_valeur);
    }
    return null;
  }

  if (nom.startsWith('pires.')) {
    if (!croisement) { return null; }
    if (nom === 'pires.nombre') { return nombreLisible(croisement.pires.length); }
    if (nom === 'pires.liste') {
      const parId = new Map(croisement.batiments.map(b => [b.id, b]));
      const etiquettes = croisement.pires.map(id => etiquetteBatiment(parId.get(id) ?? { id }));
      return etiquettes.length ? etiquettes.join(', ') : VALEUR_ABSENTE;
    }
    return null;
  }

  if (nom.startsWith('classe:')) {
    return valeurDeClasse(nom.slice('classe:'.length), croisement);
  }
  if (nom.startsWith('indicateur:')) {
    return valeurDIndicateur(nom.slice('indicateur:'.length), instantane);
  }
  return null;
}

function valeurDeClasse(reste: string, croisement: CroisementInstantane | null): string | null {
  const coupure = reste.lastIndexOf('.');
  if (coupure <= 0 || !croisement) { return null; }
  const numero = Number(reste.slice(0, coupure));
  const champ = reste.slice(coupure + 1);
  const profil = croisement.profils.find(p => p.classe === numero);
  if (!profil) { return null; }

  switch (champ) {
    case 'effectif':   return nombreLisible(profil.effectif);
    case 'severite':   return decimalLisible(profil.severite_moyenne);
    case 'completude': return pourcentLisible(profil.completude_moyenne);
    case 'distinctifs': {
      const noms = profil.distinctifs.map(c => croisement.noms[c] ?? c);
      return noms.length ? noms.join(', ') : VALEUR_ABSENTE;
    }
  }
  return null;
}

function valeurDIndicateur(reste: string, instantane: InstantaneParc): string | null {
  // Le champ est lu après le DERNIER point : un indicateur peut porter un point
  // dans son nom (« COTATION Risque canicule +2.7 »).
  const coupure = reste.lastIndexOf('.');
  if (coupure <= 0) { return null; }
  const nomCherche = reste.slice(0, coupure);
  const champ = reste.slice(coupure + 1);

  const colonne = Object.keys(instantane.indicateurs)
    .find(c => instantane.indicateurs[c].nom === nomCherche || c === nomCherche);
  if (!colonne) { return null; }

  if (champ === 'incomplets') { return nombreLisible(instantane.indicateurs[colonne].incomplets); }
  if (champ === 'renseignes') { return nombreLisible(instantane.indicateurs[colonne].renseignes); }

  // Les quartiles sont ceux du PREMIER chapitre qui porte cet indicateur. Un
  // indicateur cité par deux chapitres y a les mêmes chiffres : les populations
  // de l'instantané sont résolues une seule fois.
  for (const section of instantane.sections) {
    const stats = section.statistiques?.[colonne]?.no_filter;
    if (!stats) { continue; }
    switch (champ) {
      case 'moyenne': return decimalLisible(stats.mean);
      case 'mediane': return decimalLisible(stats.median);
      case 'q1':      return decimalLisible(stats.q1);
      case 'q3':      return decimalLisible(stats.q3);
    }
    return null;
  }
  return null;
}

/**
 * Remplace les placeholders d'un texte par leurs valeurs.
 *
 * Un placeholder hors vocabulaire a déjà été refusé par le gardien à
 * l'enregistrement. Ce qui reste résoluble à zéro ici est un placeholder
 * **légal mais sans valeur** — `{{classe:5.effectif}}` quand le regroupement
 * n'a trouvé que quatre familles, `{{croisement.classes}}` quand il n'a pas eu
 * lieu. On écrit alors un tiret cadratin, jamais les accolades : un
 * `{{…}}` affiché à l'écran est la faute que le gardien de la carte d'identité
 * refuse depuis l'origine.
 */
export function resoudreTexte(texte: string | undefined | null, contexte: ContexteRapport): string {
  if (!texte) { return ''; }
  return texte.replace(PLACEHOLDER, (_tout, nom: string) =>
    valeurDuPlaceholder(nom.trim(), contexte) ?? VALEUR_ABSENTE);
}

// ── Les sections, prêtes à afficher ──────────────────────────────────────────

export interface SectionRendue {
  /** Identifiant unique du rendu : ancre du sommaire et cible de l'export. */
  cle: string;
  section: SectionRapport;
  titre: string;
  /** La méthode du chapitre, si c'en est un et qu'elle est connue. */
  methode: MethodeDuRapport | null;
  panelId: number;
  /** Pour un chapitre ou une section de modules. */
  template: DashboardTemplate | null;
  donnees: DashboardData | null;
  /** Pour une section de texte, placeholders résolus. */
  contenu: string | null;
  elementsSansParametre: string[];
  sansCategories: Array<{ nom: string; raison: string }>;
  /** Pour une section de fiches : les bâtiments désignés, dans l'ordre du classement. */
  batiments: BatimentCroisement[];
  /**
   * Pour une section de fiches : le `cardIndex` de sa première carte. Les
   * suivantes prennent `cardIndexDepart + i` — voir `CARD_INDEX_DEPART`.
   */
  cardIndexDepart: number;
  /** Pourquoi cette section n'a rien à montrer. Un échec n'est pas une absence. */
  manque: string | null;
}

function sectionDeLInstantane(instantane: InstantaneParc, kindId: number): SectionInstantane | null {
  return instantane.sections.find(s => s.kind_id === kindId) ?? null;
}

function kindsDuChapitre(
  section: SectionChapitre,
  plan: RapportParc,
  methodes: MethodeDuRapport[],
): number[] {
  if (section.kind_id !== 'chaque') { return [section.kind_id]; }
  if (plan.chapitres_par_methode?.length) { return plan.chapitres_par_methode; }
  return methodes.map(m => m.kind_id);
}

/**
 * Le plan déplié : une entrée par section affichée.
 *
 * Un chapitre `kind_id: 'chaque'` donne autant d'entrées que de méthodes, avec
 * une clé et un `panelId` distincts — c'est ce qui produit « un chapitre par
 * kind » sans écrire treize chapitres à la main, et ce qui empêche treize
 * radars de viser le même nœud du DOM.
 */
export function sectionsRendues(
  plan: RapportParc,
  instantane: InstantaneParc,
  template: DashboardTemplate | null,
  methodes: MethodeDuRapport[],
): SectionRendue[] {
  const rendues: SectionRendue[] = [];
  const fiches = fichesDuPlan(plan, instantane.croisement);
  let panelId = PANEL_ID_DEPART;
  let cardIndex = CARD_INDEX_DEPART;

  for (const section of plan.sections ?? []) {
    if (section.type === 'chapitre') {
      for (const kindId of kindsDuChapitre(section, plan, methodes)) {
        const methode = methodes.find(m => m.kind_id === kindId) ?? null;
        const contexte: ContexteRapport = { instantane, methode };
        const base = {
          cle: section.kind_id === 'chaque' ? `${section.id}-k${kindId}` : section.id,
          section,
          titre: resoudreTexte(section.titre, contexte)
            || methode?.nom
            || (kindId < 0 ? 'Toutes les méthodes' : `Méthode ${kindId}`),
          methode,
          panelId: panelId++,
          contenu: null,
          sansCategories: [] as Array<{ nom: string; raison: string }>,
        };

        const donneesSection = sectionDeLInstantane(instantane, kindId);
        if (!donneesSection) {
          rendues.push({
            ...base, template: null, donnees: null, elementsSansParametre: [],
            batiments: [], cardIndexDepart: 0,
            manque: "L'instantané ne porte pas de chapitre pour cette méthode : "
              + "elle n'a pas été demandée, soit qu'elle ne déclare aucun indicateur "
              + 'numérique, soit que la liste blanche du tableau de bord n\'en retienne '
              + 'aucun pour les éléments que ce chapitre cite.',
          });
          continue;
        }

        const derive = template
          ? templateDerive(template, section.elements, kindId, donneesSection.parameters)
          : { template: null, elementsSansParametre: section.elements };

        rendues.push({
          ...base,
          template: derive.template,
          donnees: donneesSection ? donneesDeSection(instantane, donneesSection) : null,
          elementsSansParametre: derive.elementsSansParametre,
          sansCategories: indicateursSansCategorie(instantane, donneesSection.parameters),
          batiments: [],
          cardIndexDepart: 0,
          manque: derive.template && derive.template.elements.length ? null
            : 'Aucun indicateur retenu pour cette méthode.',
        });
      }
      continue;
    }

    const contexte: ContexteRapport = { instantane, methode: null };
    const commun = {
      cle: section.id,
      section,
      titre: resoudreTexte(section.titre, contexte),
      methode: null,
      panelId: panelId++,
      template: null as DashboardTemplate | null,
      donnees: null as DashboardData | null,
      contenu: null as string | null,
      elementsSansParametre: [] as string[],
      sansCategories: [] as Array<{ nom: string; raison: string }>,
      batiments: [] as BatimentCroisement[],
      cardIndexDepart: 0,
      manque: null as string | null,
    };

    if (section.type === 'texte') {
      rendues.push({ ...commun, contenu: resoudreTexte(section.contenu, contexte) });
      continue;
    }

    if (section.type === 'modules') {
      // Les blocs de module lisent les tables des modules métier, pas les
      // indicateurs d'une méthode : ils n'ont pas de version « par kind ». On
      // leur donne le chapitre transversal pour `data`, dont le panneau a
      // besoin, et les filtres font le reste.
      const transversale = sectionDeLInstantane(instantane, -1) ?? instantane.sections[0] ?? null;
      const derive = template && transversale
        ? templateDerive(template, (section as SectionModules).elements, -1, transversale.parameters)
        : null;
      rendues.push({
        ...commun,
        template: derive?.template ?? null,
        donnees: transversale ? donneesDeSection(instantane, transversale) : null,
        elementsSansParametre: derive?.elementsSansParametre ?? (section as SectionModules).elements,
        manque: derive && derive.template.elements.length ? null
          : 'Aucun bloc de module à montrer.',
      });
      continue;
    }

    if (section.type === 'synthese') {
      rendues.push({
        ...commun,
        manque: instantane.croisement ? null
          : "Ce rapport n'a pas demandé de croisement : il n'y a ni familles ni classement à montrer.",
      });
      continue;
    }

    // fiches
    const designes = fiches.get(section.id) ?? [];
    const cardIndexDepart = cardIndex;
    cardIndex += designes.length;
    rendues.push({
      ...commun,
      batiments: designes,
      cardIndexDepart,
      // Les trois raisons d'une section de fiches vide ne se confondent pas :
      // ce que l'utilisateur doit corriger n'est pas le même.
      manque: !instantane.croisement
        ? "Ce rapport n'a pas demandé de croisement : les bâtiments les plus critiques "
          + 'ne sont pas désignés.'
        : designes.length ? null
          : (section as SectionFiches).source === 'liste'
            ? 'Aucun des bâtiments nommés par le plan ne figure dans le classement du '
              + "croisement : ils n'en font pas partie, ou le plafond de fiches du "
              + 'rapport est déjà atteint par une section précédente.'
            : 'Le classement du croisement est vide : aucun bâtiment n\'était assez '
              + 'renseigné pour être analysé, ou le plafond de fiches du rapport est '
              + 'déjà atteint par une section précédente.',
    });
  }

  return rendues;
}

// ── Les tableaux de la synthèse et des fiches ────────────────────────────────

/**
 * Combien de fiches ce rapport reproduit, au plus.
 *
 * **Replafonné ici, et pas seulement côté serveur.** Le schéma refuse
 * `fiches.nombre` au-delà de `FICHES_MAX` à l'enregistrement, mais un plan
 * écrit avant ce plafond — ou posé par un autre chemin — en porterait un plus
 * grand, et chaque fiche coûte quatre lectures et un appariement de jumeau. Un
 * document de cinquante fiches n'est plus un rapport : c'est un export qui met
 * des minutes sans le dire.
 */
export function plafondDesFiches(plan: RapportParc | null | undefined): number {
  const demande = plan?.fiches?.nombre;
  if (demande === undefined || demande === null || !Number.isFinite(demande)) {
    return FICHES_DEFAUT;
  }
  return Math.min(Math.max(0, Math.trunc(demande)), FICHES_MAX);
}

export interface GabaritDeFiche {
  /** Le gabarit à monter, `elements_exclus` appliqué. `null` : aucune fiche. */
  template: CardTemplate | null;
  /** Les identifiants effectivement retirés. */
  retires: string[];
  /** Ce qu'il faut dire à l'écran. Vide quand tout s'est passé comme écrit. */
  avertissements: string[];
}

/**
 * Le gabarit de carte d'identité du rapport : celui qu'on lui donne, moins les
 * éléments que le plan écarte.
 *
 * `fiches.elements_exclus` existe pour retirer les vues 3D — `mesh-viewer`,
 * three.js, une scène par fiche — **sans toucher au gabarit du groupe** : ce que
 * la page des fiches montre de chaque bâtiment n'a pas à être ce qu'un rapport
 * de huit fiches en reproduit.
 *
 * Deux choses sont dites plutôt que tues :
 *
 * - **une exclusion qui ne retire rien.** Le gardien du serveur ne peut pas la
 *   refuser : il reçoit les éléments du *tableau de bord*, jamais ceux de la
 *   carte d'identité. Un identifiant mal recopié écarterait donc zéro élément
 *   en silence, et l'administrateur croirait avoir allégé son rapport ;
 * - **une liste qui écarte tout.** Le document porterait alors huit cartes
 *   vides, ce qui se lit comme un gabarit de groupe cassé. On emploie le
 *   gabarit tel quel et on écrit pourquoi.
 */
export function gabaritDeFiche(
  carte: CardTemplate | null | undefined,
  plan: RapportParc | null | undefined,
): GabaritDeFiche {
  if (!carte) { return { template: null, retires: [], avertissements: [] }; }

  const exclus = plan?.fiches?.elements_exclus ?? [];
  if (!exclus.length) { return { template: carte, retires: [], avertissements: [] }; }

  const presents = new Set((carte.elements ?? []).map(el => el.id));
  const retires = exclus.filter(id => presents.has(id));
  const inconnus = exclus.filter(id => !presents.has(id));
  const avertissements: string[] = [];

  if (inconnus.length) {
    avertissements.push(
      'Le plan écarte des éléments de carte d\'identité qui n\'existent pas dans le '
      + `gabarit employé (${inconnus.join(', ')}) : ils ne retirent rien. Le serveur `
      + 'ne peut pas le vérifier à l\'enregistrement, il ne connaît que les éléments '
      + 'du tableau de bord.');
  }

  const elements = (carte.elements ?? []).filter(el => !retires.includes(el.id));
  if (!elements.length) {
    avertissements.push(
      'Le plan écarte tous les éléments du gabarit de carte d\'identité '
      + '(« fiches.elements_exclus ») : les fiches seraient vides. Le gabarit a été '
      + 'employé tel quel.');
    return { template: carte, retires: [], avertissements };
  }
  return { template: { ...carte, elements }, retires, avertissements };
}

/**
 * Tout ce qu'il faut pour monter les fiches d'un rapport.
 *
 * Les cartes d'identité ne se dessinent pas depuis l'instantané : elles lisent
 * chacune son bâtiment, par les mêmes appels que la page des fiches. Ce bloc est
 * donc la **seconde moitié** de ce qu'un rapport a reçu, et il voyage à part de
 * l'instantané pour que cela reste visible : ses chiffres ne portent pas la date
 * de l'instantané, ils portent celle de leur lecture.
 */
export interface FichesDuRapport {
  /** Le gabarit de carte employé, `elements_exclus` appliqué. `null` : aucune fiche. */
  gabarit: CardTemplate | null;
  /** Les trois familles de paramètres, telles que la carte les attend. */
  params: AvailableCardParams;
  /** La méthode sous laquelle les fiches ont été lues : celle du croisement. */
  kindId: number;
  /** Les fiches assemblées, par identifiant de bâtiment. Une lecture par bâtiment. */
  parBatiment: Record<number, FicheAssemblee>;
}

/** Aucune fiche : le plan n'en demande pas, ou le croisement n'en désigne aucune. */
export function fichesVides(): FichesDuRapport {
  return {
    gabarit: null,
    params: { noteParameters: [], adviceParameters: [], alertParameters: [] },
    kindId: -1,
    parBatiment: {},
  };
}

/**
 * Ce gabarit montre-t-il des conseils ?
 *
 * La question vaut un appel de métadonnées par méthode du parc : sous la vue
 * « toutes les méthodes », les colonnes `conseil…` ne se découvrent qu'en
 * interrogeant chaque méthode. Un gabarit qui n'en affiche aucun n'a rien à
 * aller chercher.
 */
export function gabaritAvecConseils(carte: CardTemplate | null | undefined): boolean {
  return (carte?.elements ?? []).some(el => el.type === 'advice');
}

/** Les bâtiments qu'une section de fiches désigne, dans l'ordre du classement. */
export function batimentsDesignes(
  section: SectionFiches,
  croisement: CroisementInstantane | null,
  plafond: number,
): BatimentCroisement[] {
  if (!croisement) { return []; }
  const parId = new Map(croisement.batiments.map(b => [b.id, b]));
  const ids = section.source === 'liste'
    ? (section.batiments ?? [])
    : croisement.pires;
  return ids
    .slice(0, Math.max(0, plafond))
    .map(id => parId.get(id))
    .filter((b): b is BatimentCroisement => b !== undefined);
}

/**
 * Les bâtiments de **chaque** section de fiches, sous le plafond du plan.
 *
 * Le plafond est un budget pour tout le document, et non par section : c'est la
 * lecture qu'impose sa raison d'être — ce qui coûte, c'est le nombre total de
 * fiches lues et rastérisées, pas leur répartition. Un plan qui porte deux
 * sections de fiches voit donc la seconde servie par ce qui reste, et une
 * section à qui il ne reste rien l'écrit.
 *
 * **Une seule fonction, deux appelants.** `sectionsRendues` s'en sert pour
 * savoir quelles cartes monter, le service pour savoir quels bâtiments lire.
 * Appliquer le budget à deux endroits aurait fini par en servir un de plus
 * qu'on n'en a lu — une carte sans données, sans que rien ne dise pourquoi.
 *
 * Clé : l'identifiant de la section. Le gardien refuse les doublons.
 */
export function fichesDuPlan(
  plan: RapportParc | null | undefined,
  croisement: CroisementInstantane | null,
): Map<string, BatimentCroisement[]> {
  const parSection = new Map<string, BatimentCroisement[]>();
  let budget = plafondDesFiches(plan);
  for (const section of plan?.sections ?? []) {
    if (section.type !== 'fiches') { continue; }
    const designes = batimentsDesignes(section, croisement, budget);
    parSection.set(section.id, designes);
    budget -= designes.length;
  }
  return parSection;
}

/**
 * Les bâtiments dont il faut lire la fiche, **une fois chacun**.
 *
 * Un bâtiment cité par deux sections — le haut du classement, puis une liste
 * nommée qui le reprend — est lu une seule fois : quatre lectures et un
 * appariement de jumeau épargnés. Il reçoit en revanche un `cardIndex` distinct
 * dans chaque section, parce que deux cartes qui partageraient cet index
 * viseraient les mêmes conteneurs du DOM.
 */
export function batimentsALire(
  parSection: Map<string, BatimentCroisement[]>,
): BatimentCroisement[] {
  const vus = new Set<number>();
  const batiments: BatimentCroisement[] = [];
  for (const designes of parSection.values()) {
    for (const batiment of designes) {
      if (vus.has(batiment.id)) { continue; }
      vus.add(batiment.id);
      batiments.push(batiment);
    }
  }
  return batiments;
}

/** Le nom d'affichage d'une colonne du croisement. */
export function nomDuCroisement(croisement: CroisementInstantane | null, colonne: string): string {
  return croisement?.noms[colonne] ?? colonne;
}

/** Les indicateurs distinctifs d'une classe, sous leurs noms d'affichage. */
export function distinctifsLisibles(
  croisement: CroisementInstantane | null,
  distinctifs: string[],
): string {
  const noms = distinctifs.map(c => nomDuCroisement(croisement, c));
  return noms.length ? noms.join(', ') : VALEUR_ABSENTE;
}

/**
 * Les méthodes dont le rapport a besoin des colonnes, avant toute requête.
 *
 * C'est l'amorce du cercle : on ne peut pas demander l'instantané sans savoir
 * quelles colonnes chaque méthode porte, et on ne sait quelles méthodes
 * interroger qu'en lisant le plan. Le croisement y figure parce que sa liste
 * blanche (`kind_parameters`) se lit sur les colonnes de sa méthode.
 */
export function kindsDuPlan(plan: RapportParc, methodes: MethodeDuRapport[]): number[] {
  const kinds: number[] = [];
  const ajouter = (kindId: number) => {
    if (Number.isFinite(kindId) && !kinds.includes(kindId)) { kinds.push(kindId); }
  };
  for (const section of plan.sections ?? []) {
    if (section.type === 'chapitre') {
      kindsDuChapitre(section, plan, methodes).forEach(ajouter);
    } else if (section.type === 'modules') {
      ajouter(-1);
    }
  }
  if (plan.croisement) { ajouter(plan.croisement.kind_id ?? -1); }
  return kinds;
}

/**
 * Les paramètres à demander à l'instantané pour qu'un plan soit rendable.
 *
 * **C'est le plan qui détermine la requête**, et non la page : un chapitre dont
 * la méthode n'aurait pas été demandée s'afficherait vide, et personne ne
 * saurait que c'est la requête qui était incomplète. Les paramètres d'une
 * méthode sont l'union de ceux des éléments que ses chapitres citent, et le
 * nombre de classes d'histogramme est le plus grand que ses éléments demandent
 * — le même calcul que la page d'analyse, pour que les deux découpent pareil.
 *
 * `distributions` n'est demandé que si un `dist_chart` est cité : c'est la
 * seule forme qui les lise, et elles coûtent une requête par colonne et par
 * population. Le tableau de bord livré n'en contient aucun.
 */
export function sectionsADemander(
  plan: RapportParc,
  template: DashboardTemplate | null,
  methodes: MethodeDuRapport[],
  parametresParMethode: Record<number, string[]>,
): Array<{ kind_id: number; parameters: string[]; bins: number; distributions: boolean }> {
  const parKind = new Map<number, {
    parameters: Set<string>; bins: number; distributions: boolean;
    /** Combien d'éléments de graphique ont été examinés pour cette méthode. */
    graphiques: number;
  }>();

  const ajouter = (kindId: number, elements: string[]) => {
    const disponibles = parametresParMethode[kindId] ?? [];
    if (!disponibles.length) { return; }
    const entree = parKind.get(kindId)
      ?? { parameters: new Set<string>(), bins: 0, distributions: false, graphiques: 0 };
    if (!template) {
      // Template inconnu : on ne sait pas ce qui sera dessiné, donc on ne
      // retire rien.
      disponibles.forEach(p => entree.parameters.add(p));
      entree.distributions = true;
    } else {
      const parId = new Map((template.elements ?? []).map(el => [el.id, el]));
      for (const id of elements) {
        const element = parId.get(id);
        if (!element || estElementDeModule(element)) { continue; }
        entree.graphiques += 1;
        parametresEffectifs(element, template, kindId, disponibles)
          .forEach(p => entree.parameters.add(p));
        if (element.type === 'dist_chart') {
          entree.distributions = true;
          entree.bins = Math.max(entree.bins, (element as DistChartElement).bins ?? 0);
        }
      }
    }
    parKind.set(kindId, entree);
  };

  for (const section of plan.sections ?? []) {
    if (section.type === 'chapitre') {
      for (const kindId of kindsDuChapitre(section, plan, methodes)) {
        ajouter(kindId, section.elements);
      }
    } else if (section.type === 'modules') {
      // Un bloc de module ne nomme aucun paramètre, mais le panneau a besoin
      // d'un `data` : on demande le chapitre transversal, qui sert de socle.
      ajouter(-1, []);
    }
  }

  // Une section de modules seule ne demanderait aucun paramètre : on retombe
  // alors sur tous ceux de la vue toutes méthodes, sans quoi l'instantané
  // refuserait une section sans paramètre.
  //
  // **Seulement si aucun graphique n'a été examiné.** Un chapitre qui cite des
  // graphiques dont l'intersection avec la liste blanche de sa méthode est vide
  // ne doit PAS retomber sur tous les indicateurs : ce serait la règle
  // d'intersection annulée au moment même où elle mord, et un chapitre
  // montrerait quinze indicateurs là où l'administrateur en a retenu zéro.
  for (const [kindId, entree] of parKind) {
    if (!entree.parameters.size && !entree.graphiques) {
      (parametresParMethode[kindId] ?? []).forEach(p => entree.parameters.add(p));
    }
  }

  return [...parKind.entries()]
    .filter(([, entree]) => entree.parameters.size > 0)
    .map(([kind_id, entree]) => ({
      kind_id,
      parameters: [...entree.parameters],
      bins: entree.bins || BINS_DEFAUT,
      distributions: entree.distributions,
    }))
    // Les chapitres sont dans l'ordre du plan : ce sont les derniers qui
    // tombent, et ils le disent.
    .slice(0, SECTIONS_MAX);
}
