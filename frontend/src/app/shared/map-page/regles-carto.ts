// ============================================================
// Règles cartographiques — moteur pur
//
// Une règle dit ce qu'un attribut d'un fond écrit dans une donnée d'entrée,
// et comment ce fond se colore. Ces fonctions servent à TROIS endroits, et
// c'est pourquoi elles sont ici et pas dans un composant :
//
//   • la page carte, pour colorer les features et pour « Appliquer » ;
//   • le paramétrage, pour l'aperçu et l'analyse des correspondances ;
//   • les deux, pour dire pourquoi une règle ne peut pas s'appliquer.
//
// Le serveur vérifie la forme d'une règle (api/v1/display/regles_carto.py) ;
// il ne l'applique jamais. Les clés des valeurs sont celles que le profil
// calcule côté serveur (endpoints/maps/map_lots.py, `cle_de_valeur`).
// ============================================================

import {
  CorrespondanceValeur, RegleCarto, RepresentationListe, RepresentationNumerique,
  RepresentationRegle,
} from './map-page-template.model';
import { correspondanceExacte, meilleurePossibilite, valeursDuType } from '../correspondance-valeurs';
import type { ProfilAttribut } from '../../services/map_service';

/** Ce que le type d'une donnée d'entrée demande à une valeur écrite. */
export type NatureCible = 'liste' | 'entier' | 'reel' | 'texte';

export function natureDeCible(type: string): NatureCible {
  if (type === 'int') return 'entier';
  if (type === 'float') return 'reel';
  if (valeursDuType(type).length) return 'liste';
  return 'texte';
}

/** Un nombre se gradue ; tout le reste se range. Même règle que le gardien. */
export function modeAttendu(type: string): 'liste' | 'numerique' {
  return type === 'float' || type === 'int' ? 'numerique' : 'liste';
}

/** Couleur d'une valeur hors échelle, ou illisible. Celle des bâtiments sans valeur. */
export const GRIS = '#808080';

/**
 * La clé d'une valeur lue : `String(valeur)`, comme le profil côté serveur.
 * `null` pour une valeur absente. Un objet ou une liste n'est pas une
 * modalité : sa clé existe (JSON) mais ne correspondra à rien de sûr.
 */
export function cleDeValeur(valeur: unknown): string | null {
  if (valeur === null || valeur === undefined) return null;
  if (typeof valeur === 'number') return Number.isFinite(valeur) ? String(valeur) : null;
  if (typeof valeur === 'string' || typeof valeur === 'boolean') return String(valeur);
  try { return JSON.stringify(valeur); } catch { return null; }
}

const NOMBRE = /^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/;

/**
 * La valeur comme nombre, ou `null`. Virgule décimale acceptée (`"12,5"`).
 * Même lecture que `nombre_de` côté serveur — le profil y calcule les bornes.
 */
export function nombreDe(valeur: unknown): number | null {
  if (typeof valeur === 'boolean' || valeur === null || valeur === undefined) return null;
  if (typeof valeur === 'number') return Number.isFinite(valeur) ? valeur : null;
  if (typeof valeur === 'string') {
    const texte = valeur.trim().replace(/,/g, '.');
    if (!NOMBRE.test(texte)) return null;
    const nombre = Number(texte);
    return Number.isFinite(nombre) ? nombre : null;
  }
  return null;
}

function absente(valeur: unknown): boolean {
  return valeur === null || valeur === undefined || (typeof valeur === 'string' && !valeur.trim());
}

export type ValeurEcrite = { valeur: string } | { ignore: string };

/**
 * Ce que la règle écrit pour une valeur lue sur la carte.
 *
 * Une correspondance déclarée l'emporte toujours. À défaut :
 *   • liste : la possibilité de même nom (casse et espaces mis à part), sinon
 *     rien — **jamais** de rapprochement approché au moment d'écrire : les
 *     propositions approchées se font au paramétrage, sous les yeux de
 *     l'administrateur, pas en silence sur un parc ;
 *   • nombre : la valeur lue si c'en est un (entier pour une donnée entière) ;
 *   • texte : la valeur lue, telle quelle.
 */
export function valeurEcrite(regle: RegleCarto, brut: unknown): ValeurEcrite {
  const lue = cleDeValeur(brut);
  if (lue === null || absente(brut)) {
    return { ignore: `aucune valeur de « ${regle.attribut} » à cet endroit` };
  }
  const nature = natureDeCible(regle.type_cible);
  const declaree = (regle.correspondances ?? []).find(c => c.lue === lue);
  if (declaree) {
    if (declaree.ecrite === null) return { ignore: `« ${lue} » ignorée par la règle` };
    return conforme(declaree.ecrite, nature, regle);
  }
  switch (nature) {
    case 'liste': {
      const possibilite = correspondanceExacte(lue, valeursDuType(regle.type_cible));
      return possibilite !== null
        ? { valeur: possibilite }
        : { ignore: `« ${lue} » ne correspond à aucune possibilité de « ${regle.cible} »` };
    }
    case 'entier':
    case 'reel':
      return conforme(lue, nature, regle);
    default:
      return { valeur: lue };
  }
}

/** Une valeur à écrire, vérifiée contre la nature de la cible. */
function conforme(valeur: string, nature: NatureCible, regle: RegleCarto): ValeurEcrite {
  if (nature === 'liste') {
    return valeursDuType(regle.type_cible).includes(valeur)
      ? { valeur }
      : { ignore: `« ${valeur} » n'est pas une possibilité de « ${regle.cible} »` };
  }
  if (nature === 'entier' || nature === 'reel') {
    const nombre = nombreDe(valeur);
    if (nombre === null) return { ignore: `« ${valeur} » n'est pas un nombre` };
    if (nature === 'entier' && !Number.isInteger(nombre)) {
      return { ignore: `« ${valeur} » n'est pas entier, et « ${regle.cible} » attend un entier` };
    }
    // Écrit sous sa forme canonique : « 0,5 » devient « 0.5 ».
    return { valeur: String(nombre) };
  }
  return { valeur };
}

/**
 * La colorvalue d'une valeur écrite : de 0 à 4, ou -1 hors échelle.
 *
 *   • liste : rang i parmi n → `i × 4 / (n − 1)` ; 0 si n = 1 ; -1 si la
 *     valeur n'est pas sur l'échelle ;
 *   • nombre : `(v − min) / (max − min) × 4`, bornée à [0, 4] ; 0 si
 *     min = max ; avec `inverse`, `4 − cv`. -1 pour une valeur illisible,
 *     qui le reste même inversée.
 */
export function colorvalueDe(representation: RepresentationRegle, valeur: string): number {
  if (representation.mode === 'liste') {
    const rang = representation.ordre.indexOf(valeur);
    if (rang < 0) return -1;
    const n = representation.ordre.length;
    return n <= 1 ? 0 : (rang * 4) / (n - 1);
  }
  const nombre = nombreDe(valeur);
  const { min, max } = representation;
  if (nombre === null || !Number.isFinite(min) || !Number.isFinite(max)) return -1;
  const cv = max === min ? 0 : ((Math.min(Math.max(nombre, min), max) - min) / (max - min)) * 4;
  return representation.inverse ? 4 - cv : cv;
}

/**
 * La couleur d'une colorvalue : du vert (0) au rouge (4), gris pour -1. Même
 * dégradé que l'affichage des fonds avant les règles, pour que la page ne
 * change pas de code couleur.
 */
export function couleurDeColorvalue(colorvalue: number): string {
  if (!Number.isFinite(colorvalue) || colorvalue < 0) return GRIS;
  const ratio = Math.min(colorvalue, 4) / 4;
  return `rgb(${Math.round(255 * ratio)}, ${Math.round(255 * (1 - ratio))}, 0)`;
}

export type ResultatRegle =
  | { valeur: string; colorvalue: number; couleur: string }
  | { ignore: string; couleur: string };

/** Une valeur lue, ce qu'elle écrit, et sa couleur. */
export function appliquerRegle(regle: RegleCarto, brut: unknown): ResultatRegle {
  const ecrite = valeurEcrite(regle, brut);
  if ('ignore' in ecrite) return { ignore: ecrite.ignore, couleur: GRIS };
  const colorvalue = colorvalueDe(regle.representation, ecrite.valeur);
  return { valeur: ecrite.valeur, colorvalue, couleur: couleurDeColorvalue(colorvalue) };
}

// ── Règles du groupe et règles par défaut ────────────────────────────────────

/** Une règle telle qu'elle vaut pour un groupe, avec d'où elle vient. */
export interface RegleEffective {
  regle: RegleCarto;
  origine: 'groupe' | 'defaut';
}

/** Ce qui désigne une règle, ou un retrait de règle par défaut. */
export interface CleRegle {
  source: string;
  cible: string;
  nom?: string;
  attribut?: string;
}

/**
 * La clé d'une règle : une seule règle par clé. C'est le couple (fond, donnée
 * écrite) ; une règle qui n'écrit rien n'a pas de donnée pour se distinguer
 * des autres règles du même fond, sa clé est (fond, @nom) — à défaut de nom,
 * son attribut. Même définition que `cle_de_regle` (regles_carto.py).
 */
export function cleDeRegle(regle: CleRegle): string {
  const cible = (regle.cible ?? '').trim();
  const partie = cible || `@${(regle.nom ?? '').trim() || (regle.attribut ?? '').trim()}`;
  return `${(regle.source ?? '').trim()}\u001f${partie}`;
}

/** Le retrait qui écarte cette règle par défaut, pour un groupe. */
export function retraitDe(regle: RegleCarto): { source: string; cible: string; nom?: string } {
  const cible = (regle.cible ?? '').trim();
  if (cible) return { source: regle.source, cible };
  return { source: regle.source, cible: '', nom: (regle.nom ?? '').trim() || regle.attribut };
}

/**
 * Les règles qui valent pour un groupe : les siennes, puis les règles par
 * défaut qu'il n'a ni **redéfinies** (une règle à lui de même clé la remplace,
 * pour lui seul) ni **retirées**.
 *
 * Les règles par défaut ne sont jamais modifiées ici : ce qu'un groupe en fait
 * ne regarde que lui.
 */
export function reglesEffectives(
  groupe: RegleCarto[] | undefined | null,
  defauts: RegleCarto[] | undefined | null,
  retirees: CleRegle[] | undefined | null,
): RegleEffective[] {
  const siennes = (groupe ?? []).map(regle => ({ regle, origine: 'groupe' as const }));
  const prises = new Set((groupe ?? []).filter(r => r.source).map(cleDeRegle));
  const ecartees = new Set((retirees ?? []).map(cleDeRegle));
  const communes = (defauts ?? [])
    .filter(r => !prises.has(cleDeRegle(r)) && !ecartees.has(cleDeRegle(r)))
    .map(regle => ({ regle, origine: 'defaut' as const }));
  return [...siennes, ...communes];
}

// ── Les cartes de la liste ───────────────────────────────────────────────────

/** Une carte de la page carte : une règle, sous le nom qu'affiche la liste. */
export interface EntreeCarte {
  nom: string;
  regle: RegleCarto;
  origine: 'groupe' | 'defaut';
}

/**
 * Le nom d'une règle qui n'en porte pas : son fond, suivi de la donnée écrite
 * (ou de l'attribut) quand le fond a plusieurs règles. C'est aussi ce qui garde
 * valides les sommaires écrits avant les noms : ils citent des noms de fonds,
 * et la règle unique d'un fond en reprend le nom.
 */
export function nomProvisoire(regle: RegleCarto, effectives: RegleEffective[]): string {
  const source = (regle.source ?? '').trim();
  const memeFond = effectives.filter(e => (e.regle.source ?? '').trim() === source).length;
  if (memeFond <= 1) return source || '(sans fond)';
  return `${source} › ${(regle.cible ?? '').trim() || (regle.attribut ?? '').trim() || '?'}`;
}

/**
 * Les cartes de la liste, aux noms uniques — c'est par son nom qu'on en choisit
 * une. Une règle par défaut homonyme d'une autre carte est suffixée
 * « (par défaut) », puis toute homonymie restante d'un rang « (2) », « (3) »…
 * Même calcul que `entrees_de_la_liste` (regles_carto.py), qui vérifie le
 * sommaire : un écart ferait avertir sur des cartes que la page affiche.
 */
export function entreesDeLaListe(effectives: RegleEffective[]): EntreeCarte[] {
  const entrees = effectives.map(e => ({
    nom: (e.regle.nom ?? '').trim() || nomProvisoire(e.regle, effectives),
    regle: e.regle,
    origine: e.origine,
  }));
  const comptes = new Map<string, number>();
  for (const entree of entrees) comptes.set(entree.nom, (comptes.get(entree.nom) ?? 0) + 1);
  for (const entree of entrees) {
    if ((comptes.get(entree.nom) ?? 0) > 1 && entree.origine === 'defaut') entree.nom += ' (par défaut)';
  }
  const vus = new Map<string, number>();
  for (const entree of entrees) {
    const rang = (vus.get(entree.nom) ?? 0) + 1;
    vus.set(entree.nom, rang);
    if (rang > 1) entree.nom = `${entree.nom} (${rang})`;
  }
  return entrees;
}

/** Ce qu'une règle par défaut est pour un groupe. */
export function etatDeRegleDefaut(
  defaut: RegleCarto, groupe: RegleCarto[], retirees: CleRegle[]
): 'appliquee' | 'remplacee' | 'retiree' {
  const cle = cleDeRegle(defaut);
  if (groupe.some(r => cleDeRegle(r) === cle)) return 'remplacee';
  if (retirees.some(r => cleDeRegle(r) === cle)) return 'retiree';
  return 'appliquee';
}

// ── Ce qui empêche une règle de s'appliquer ──────────────────────────────────

/** Une donnée d'entrée du parc, telle que `/v1/valuedatas` la rend. */
export interface DonneeEntree {
  name: string;
  type: string;
  help?: string | null;
}

/**
 * Pourquoi « Appliquer » refuserait cette règle, dit en clair. Vide : elle
 * s'applique. `donnees` : celles du parc, quand on les connaît — sans elles,
 * seule la forme de la règle est jugée.
 */
export function manquesDeRegle(regle: RegleCarto, donnees?: DonneeEntree[] | null): string[] {
  const manques: string[] = [];
  if (!regle.source?.trim()) manques.push('aucun fond choisi');
  if (!regle.attribut?.trim()) manques.push('aucun attribut choisi');
  // Sans donnée écrite, la règle ne fait qu'afficher : rien de plus à vérifier.
  if (!regle.cible?.trim()) return manques;
  if (regle.representation?.mode !== modeAttendu(regle.type_cible)) {
    manques.push('la représentation ne correspond pas au type de la donnée');
  }
  if (donnees && donnees.length) {
    const donnee = donnees.find(d => d.name === regle.cible);
    if (!donnee) {
      manques.push(`« ${regle.cible} » n'existe pas dans ce parc`);
    } else if (donnee.type !== regle.type_cible) {
      manques.push(`le type de « ${regle.cible} » a changé depuis le réglage `
        + `(${court(regle.type_cible)} → ${court(donnee.type)}) : reprenez la correspondance`);
    }
  }
  return manques;
}

function court(type: string): string {
  return type.length > 30 ? type.slice(0, 29) + '…' : type || '(vide)';
}

// ── Ce que le paramétrage propose ────────────────────────────────────────────

/** Un identifiant de règle, stable d'un enregistrement à l'autre. */
export function nouvelIdentifiantRegle(existants: string[]): string {
  let n = existants.length + 1;
  while (existants.includes(`regle-${n}`)) n++;
  return `regle-${n}`;
}

/**
 * Les correspondances proposées pour les valeurs distinctes d'un attribut,
 * selon le type de la donnée. C'est la logique de l'import de bâtiments :
 *
 *   • liste : chaque valeur vers la possibilité la plus proche (exacte, puis
 *     approchée au-dessus du seuil), et ignorée si aucune ne l'est ;
 *   • nombre : les valeurs qui n'en sont pas — ou pas entières pour une
 *     donnée entière — ignorées, les autres écrites telles quelles ;
 *   • texte : rien à traduire.
 */
export function correspondancesProposees(distinctes: string[], type: string): CorrespondanceValeur[] {
  const nature = natureDeCible(type);
  if (nature === 'liste') {
    const possibilites = valeursDuType(type);
    return distinctes.map(lue => ({ lue, ecrite: meilleurePossibilite(lue, possibilites) || null }));
  }
  if (nature === 'entier' || nature === 'reel') {
    return distinctes
      .filter(lue => {
        const nombre = nombreDe(lue);
        return nombre === null || (nature === 'entier' && !Number.isInteger(nombre));
      })
      .map(lue => ({ lue, ecrite: null }));
  }
  return [];
}

/**
 * La représentation proposée. En liste : les possibilités de la donnée dans
 * l'ordre de son type — souvent un ordre de gravité —, ou les valeurs écrites
 * triées pour une donnée texte. En nombre : les bornes de toute la carte.
 */
export function representationProposee(
  type: string, profil: ProfilAttribut | null, correspondances: CorrespondanceValeur[]
): RepresentationRegle {
  // Sans donnée écrite, aucun type n'impose le mode : c'est l'attribut qui le
  // propose — gradué s'il est numérique, rangé sinon. Même seuil que
  // `representation_proposee_affichage` (operations_carto.py).
  const numeriqueSansCible = !type && !!profil?.presents && profil.numeriques >= 0.9 * profil.presents;
  if (modeAttendu(type) === 'numerique' || numeriqueSansCible) {
    return { mode: 'numerique', ...bornesProposees(profil, correspondances), inverse: false };
  }
  const possibilites = valeursDuType(type);
  if (possibilites.length) {
    return { mode: 'liste', ordre: possibilites.slice(), hors_echelle: [] };
  }
  const ecrites = new Set<string>();
  const declarees = new Map(correspondances.map(c => [c.lue, c.ecrite] as const));
  for (const [lue] of profil?.distinctes ?? []) {
    const ecrite = declarees.has(lue) ? declarees.get(lue) : lue;
    if (ecrite !== null && ecrite !== undefined) ecrites.add(ecrite);
  }
  return {
    mode: 'liste',
    ordre: [...ecrites].sort((a, b) => a.localeCompare(b, 'fr', { numeric: true })),
    hors_echelle: [],
  };
}

/** Min et max de la carte, élargis aux nombres que les correspondances écrivent. */
export function bornesProposees(
  profil: ProfilAttribut | null, correspondances: CorrespondanceValeur[]
): { min: number; max: number } {
  const ignorees = new Set(correspondances.filter(c => c.ecrite === null).map(c => c.lue));
  const nombres: number[] = [];
  // Les distinctes plutôt que min/max du profil quand on les a toutes : une
  // valeur ignorée (-999 pour « sans donnée ») ne doit pas écraser l'échelle.
  if (profil?.distinctes_completes) {
    for (const [lue] of profil.distinctes) {
      if (ignorees.has(lue)) continue;
      const nombre = nombreDe(lue);
      if (nombre !== null) nombres.push(nombre);
    }
  } else {
    if (profil?.min !== null && profil?.min !== undefined) nombres.push(profil.min);
    if (profil?.max !== null && profil?.max !== undefined) nombres.push(profil.max);
  }
  for (const c of correspondances) {
    const nombre = c.ecrite === null ? null : nombreDe(c.ecrite);
    if (nombre !== null) nombres.push(nombre);
  }
  if (!nombres.length) return { min: 0, max: 4 };
  return { min: Math.min(...nombres), max: Math.max(...nombres) };
}

/** La règle telle qu'elle s'écrirait pour cet attribut et cette donnée. */
export function regleProposee(
  base: Pick<RegleCarto, 'id' | 'source' | 'attribut' | 'cible' | 'type_cible'>,
  profil: ProfilAttribut | null
): RegleCarto {
  const distinctes = (profil?.distinctes ?? []).map(([lue]) => lue);
  const correspondances = base.cible ? correspondancesProposees(distinctes, base.type_cible) : [];
  return {
    ...base,
    correspondances,
    representation: representationProposee(base.type_cible, profil, correspondances),
  };
}

// ── Lecture d'un template enregistré ─────────────────────────────────────────

/** Les seules clés que le gardien admet. À tenir à jour avec `REGLE_CARTE` (regles_carto.py). */
const CLES_REGLE = ['id', 'nom', 'source', 'attribut', 'cible', 'type_cible', 'correspondances', 'representation'];

/**
 * Une règle relue d'un template, ramenée à la forme que le gardien admet.
 *
 * Même leçon que pour le bloc LCZ (`ecarterLesClesInconnues`) : le schéma est
 * une liste fermée, et une clé qu'une version antérieure écrivait rendrait le
 * template ENTIER inenregistrable. Les clés inconnues sont donc écartées ici,
 * et rendues pour être dites.
 */
export function normaliserRegle(brute: any, ecartees: string[] = []): RegleCarto | null {
  if (!brute || typeof brute !== 'object' || Array.isArray(brute)) return null;
  for (const cle of Object.keys(brute)) {
    if (!CLES_REGLE.includes(cle)) ecartees.push(`${brute.id ?? '?'}.${cle}`);
  }
  const representation = normaliserRepresentation(brute.representation, String(brute.type_cible ?? ''));
  const correspondances: CorrespondanceValeur[] = Array.isArray(brute.correspondances)
    ? brute.correspondances
        .filter((c: any) => c && typeof c.lue === 'string')
        .map((c: any) => ({ lue: c.lue, ecrite: typeof c.ecrite === 'string' ? c.ecrite : null }))
    : [];
  const regle: RegleCarto = {
    id: String(brute.id ?? ''),
    source: String(brute.source ?? ''),
    attribut: String(brute.attribut ?? ''),
    cible: String(brute.cible ?? ''),
    type_cible: String(brute.type_cible ?? ''),
    correspondances,
    representation,
  };
  if (typeof brute.nom === 'string' && brute.nom.trim()) regle.nom = brute.nom.trim();
  return regle;
}

function normaliserRepresentation(brute: any, type: string): RepresentationRegle {
  if (brute?.mode === 'numerique') {
    const min = Number(brute.min);
    const max = Number(brute.max);
    const numerique: RepresentationNumerique = {
      mode: 'numerique',
      min: Number.isFinite(min) ? min : 0,
      max: Number.isFinite(max) ? max : 4,
      inverse: !!brute.inverse,
    };
    return numerique;
  }
  if (brute?.mode === 'liste') {
    const liste: RepresentationListe = {
      mode: 'liste',
      ordre: Array.isArray(brute.ordre) ? brute.ordre.filter((v: any) => typeof v === 'string') : [],
      hors_echelle: Array.isArray(brute.hors_echelle)
        ? brute.hors_echelle.filter((v: any) => typeof v === 'string') : [],
    };
    return liste;
  }
  return representationProposee(type, null, []);
}
