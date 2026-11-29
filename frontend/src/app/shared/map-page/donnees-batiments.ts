// ============================================================
// Données affichées sur les points des bâtiments
//
// Ce que la liste « paramètre affiché » de la page carte propose, et comment
// chaque donnée colore les bâtiments. Le réglage vit dans le template du
// groupe (`donnees_batiments`), avec des valeurs par défaut communes à tous
// les groupes ; il est vérifié côté serveur par
// `api/v1/display/donnees_batiments.py`.
//
// La page carte ne montre que ce que la méthode du filtre porte :
//   • toutes méthodes (kind_id = -1) : les indicateurs finaux — ceux que
//     `/v1/valuedatas` rend dans cette vue, le dernier de chaque méthode ;
//   • une méthode : ses entrées (valeur consolidée, lue en indicators first)
//     et ses indicateurs.
// ============================================================

import type {
  DonneeAffichee, DonneesBatiments, RepresentationDonnee, RepresentationListe,
  RepresentationNumerique, RepresentationSeuils,
} from './map-page-template.model';
import { GRIS, colorvalueDe, couleurDeColorvalue, nombreDe } from './regles-carto';
import { valeursDuType } from '../correspondance-valeurs';
import type { EntreeCatalogue, IndicateurCatalogue, MethodeCatalogue } from '../../services/map_service';

/**
 * Les quatre couleurs des seuils, du meilleur au pire pour un indicateur
 * « direct », et leur miroir pour un « indirect ». Ce sont des couleurs de
 * DONNÉES, délibérément saturées : elles ne suivent pas le thème.
 */
export const COULEURS_SEUILS_DIRECT = ['#00c800', '#a0c800', '#ff9600', '#ff0000'];
export const COULEURS_SEUILS_INDIRECT = ['#ff0000', '#ff9600', '#a0c800', '#00c800'];

/** La catégorie des données qui n'en nomment aucune. Toujours en dernier. */
export const AUTRES = 'Autres';

/** Ce que `/v1/valuedatas` dit d'un indicateur affiché. */
export interface MetaIndicateur {
  name: string;
  seuils?: number[] | null;
  sens?: string | null;
  titres?: string[] | null;
}

export type ModeRepresentation = RepresentationDonnee['mode'];

/** Une donnée effective pour un groupe, et d'où elle lui vient. */
export interface DonneeEffective extends DonneeAffichee {
  origine: 'groupe' | 'defaut';
}

/** Les représentations qu'un type admet. Vide : la donnée ne se colore pas. */
export function modesPossibles(type: string): ModeRepresentation[] {
  if (type === 'float' || type === 'int') return ['seuils', 'numerique'];
  if (valeursDuType(type).length) return ['liste'];
  return [];
}

export function estColorable(type: string): boolean {
  return modesPossibles(type).length > 0;
}

export function libelleDonnee(donnee: Pick<DonneeAffichee, 'nom' | 'libelle'>): string {
  return donnee.libelle?.trim() || donnee.nom;
}

export function categorieDe(donnee: Pick<DonneeAffichee, 'categorie'>): string {
  return donnee.categorie?.trim() || AUTRES;
}

// ── Données effectives ─────────────────────────────────────────────────────

/**
 * Les données du groupe, puis les données par défaut qu'il n'a ni redéfinies
 * (même nom) ni retirées. Une donnée du groupe remplace la donnée par défaut
 * du même nom pour lui seul ; les valeurs par défaut ne bougent pas.
 */
export function donneesEffectives(
  bloc: DonneesBatiments | null | undefined, defauts: DonneeAffichee[]
): DonneeEffective[] {
  const propres = (bloc?.donnees ?? []).map(d => ({ ...d, origine: 'groupe' as const }));
  const noms = new Set(propres.map(d => d.nom));
  const retirees = new Set(bloc?.defaut_retirees ?? []);
  const heritees = (defauts ?? [])
    .filter(d => !noms.has(d.nom) && !retirees.has(d.nom))
    .map(d => ({ ...d, origine: 'defaut' as const }));
  return [...propres, ...heritees];
}

export function etatDeDonneeDefaut(
  defaut: DonneeAffichee, bloc: DonneesBatiments | null | undefined
): 'appliquee' | 'remplacee' | 'retiree' {
  if ((bloc?.donnees ?? []).some(d => d.nom === defaut.nom)) return 'remplacee';
  if ((bloc?.defaut_retirees ?? []).includes(defaut.nom)) return 'retiree';
  return 'appliquee';
}

/**
 * L'ordre des catégories : celles que le groupe déclare, puis celles que
 * nomment ses données et les données par défaut sans être déclarées (dans
 * l'ordre où elles apparaissent), « Autres » en dernier.
 */
export function categoriesEffectives(
  bloc: DonneesBatiments | null | undefined, donnees: Pick<DonneeAffichee, 'categorie'>[]
): string[] {
  const ordre: string[] = [];
  const ajouter = (nom: string) => { if (nom !== AUTRES && !ordre.includes(nom)) ordre.push(nom); };
  for (const categorie of bloc?.categories ?? []) {
    const nom = categorie?.nom?.trim();
    if (nom) ajouter(nom);
  }
  for (const donnee of donnees) ajouter(categorieDe(donnee));
  return [...ordre, AUTRES];
}

/**
 * Les données que la page carte propose pour la méthode du filtre.
 *
 * `entrees` et `indicateurs` sont les noms que `/v1/valuedatas` rend pour
 * cette méthode. En vue toutes méthodes (`kindId < 0`), ses indicateurs sont
 * déjà les seuls finaux, et ses entrées sont écartées : leur valeur
 * consolidée dépend de la méthode.
 */
export function donneesDisponibles<T extends DonneeAffichee>(
  donnees: T[], kindId: number, entrees: string[], indicateurs: string[]
): T[] {
  const noms = new Set(kindId < 0 ? indicateurs : [...entrees, ...indicateurs]);
  return donnees.filter(d => noms.has(d.nom) && estColorable(d.type));
}

// ── Représentation et couleur ──────────────────────────────────────────────

function seuilsLisibles(seuils: unknown): number[] | null {
  if (!Array.isArray(seuils) || seuils.length !== 3) return null;
  const nombres = seuils.map(s => Number(s));
  return nombres.every(Number.isFinite) ? nombres : null;
}

/** Les seuils de la méthode, s'il y en a trois. */
export function seuilsDeLaMethode(meta: Pick<MetaIndicateur, 'seuils' | 'sens'> | null | undefined): RepresentationSeuils | null {
  const seuils = seuilsLisibles(meta?.seuils);
  if (!seuils) return null;
  return { mode: 'seuils', seuils, sens: meta?.sens === 'indirect' ? 'indirect' : 'direct' };
}

/**
 * Ce qu'on propose à une donnée qu'on vient de rendre affichable.
 *   • liste : ses possibilités dans l'ordre de son type ;
 *   • nombre : une échelle de 1 à 4 — celle que la page appliquait faute de
 *     seuils —, inversée pour un indicateur « indirect ».
 */
export function representationProposee(
  type: string, meta?: Pick<MetaIndicateur, 'sens'> | null
): RepresentationListe | RepresentationNumerique | null {
  const possibilites = valeursDuType(type);
  if (possibilites.length) return { mode: 'liste', ordre: possibilites.slice(), hors_echelle: [] };
  if (type === 'float' || type === 'int') {
    return { mode: 'numerique', min: 1, max: 4, inverse: meta?.sens === 'indirect' };
  }
  return null;
}

/**
 * La représentation qui vaut : celle du réglage ; à défaut, pour un
 * indicateur, les seuils de sa méthode ; à défaut encore, la proposition.
 */
export function representationEffective(
  donnee: DonneeAffichee, meta?: MetaIndicateur | null
): RepresentationDonnee | null {
  if (donnee.representation) return donnee.representation;
  return seuilsDeLaMethode(meta) ?? representationProposee(donnee.type, meta);
}

function absente(valeur: unknown): boolean {
  return valeur === null || valeur === undefined || (typeof valeur === 'string' && !valeur.trim());
}

/**
 * La couleur d'un bâtiment. Gris pour une valeur absente, illisible, hors
 * échelle — et pour -1 en représentation numérique, la valeur qu'un calcul
 * écrit quand il ne peut pas conclure.
 */
export function couleurDonnee(representation: RepresentationDonnee | null, valeur: unknown): string {
  if (!representation || absente(valeur)) return GRIS;
  if (representation.mode === 'liste') {
    return couleurDeColorvalue(colorvalueDe(representation, String(valeur)));
  }
  const nombre = nombreDe(valeur);
  if (nombre === null || nombre === -1) return GRIS;
  if (representation.mode === 'seuils') {
    const [s1, s2, s3] = representation.seuils;
    const classe = nombre < s1 ? 0 : nombre < s2 ? 1 : nombre < s3 ? 2 : 3;
    return (representation.sens === 'indirect' ? COULEURS_SEUILS_INDIRECT : COULEURS_SEUILS_DIRECT)[classe];
  }
  return couleurDeColorvalue(colorvalueDe(representation, String(nombre)));
}

export interface ClasseDeLegende {
  libelle: string;
  couleur: string;
}

function nombreLisible(n: number): string {
  return (Math.round(n * 100) / 100).toLocaleString('fr-FR');
}

/** Une pastille par classe, et le gris des bâtiments sans valeur en dernier. */
export function legendeDonnee(representation: RepresentationDonnee | null): ClasseDeLegende[] {
  const sansValeur = { libelle: '–', couleur: GRIS };
  if (!representation) return [sansValeur];
  if (representation.mode === 'seuils') {
    const [s1, s2, s3] = representation.seuils.map(nombreLisible);
    const couleurs = representation.sens === 'indirect' ? COULEURS_SEUILS_INDIRECT : COULEURS_SEUILS_DIRECT;
    return [
      { libelle: `< ${s1}`, couleur: couleurs[0] },
      { libelle: `${s1}–${s2}`, couleur: couleurs[1] },
      { libelle: `${s2}–${s3}`, couleur: couleurs[2] },
      { libelle: `≥ ${s3}`, couleur: couleurs[3] },
      sansValeur,
    ];
  }
  if (representation.mode === 'liste') {
    const liste = representation;
    return [
      ...liste.ordre.map(valeur => ({
        libelle: valeur, couleur: couleurDeColorvalue(colorvalueDe(liste, valeur)),
      })),
      { libelle: 'hors échelle ou sans valeur', couleur: GRIS },
    ];
  }
  const { min, max, inverse } = representation;
  const classes = [0, 1, 2, 3, 4].map(k => ({
    libelle: nombreLisible(min + ((max - min) * k) / 4),
    couleur: couleurDeColorvalue(inverse ? 4 - k : k),
  }));
  return [...(min === max ? classes.slice(0, 1) : classes), sansValeur];
}

// ── Propositions ───────────────────────────────────────────────────────────

const PREFIXE_HERITE = /^(note|quote|cotation)/i;

/** Une donnée affichable proposée pour une ligne du catalogue. */
export function donneeProposee(
  element: EntreeCatalogue | IndicateurCatalogue, nature: DonneeAffichee['nature'], methode: MethodeCatalogue
): DonneeAffichee {
  if (nature === 'indicateur') {
    const indicateur = element as IndicateurCatalogue;
    // Pas de représentation : l'indicateur suit les seuils de sa méthode.
    return {
      nom: indicateur.name, nature, type: indicateur.type,
      categorie: indicateur.titres?.[0]?.trim() || methode.nom,
    };
  }
  const representation = representationProposee(element.type);
  return {
    nom: element.name, nature, type: element.type, categorie: methode.nom,
    ...(representation ? { representation } : {}),
  };
}

/**
 * « Proposer » : ce que la page carte montrait avant ce réglage — les données
 * numériques dont le nom commence par « cotation », « note » ou « quote »,
 * rangées par le premier titre de l'indicateur.
 */
export function propositionHeritee(methodes: MethodeCatalogue[]): DonneesBatiments {
  const donnees: DonneeAffichee[] = [];
  const vus = new Set<string>();
  const titres = new Map<string, string>();
  for (const methode of methodes) {
    for (const indicateur of methode.indicateurs) {
      if (vus.has(indicateur.name) || !PREFIXE_HERITE.test(indicateur.name) || indicateur.type !== 'float') continue;
      vus.add(indicateur.name);
      titres.set(indicateur.name, (indicateur.titres ?? []).join('\u001f'));
      const categorie = indicateur.titres?.[0]?.trim();
      donnees.push({ nom: indicateur.name, nature: 'indicateur', type: indicateur.type,
                     ...(categorie ? { categorie } : {}) });
    }
    for (const entree of methode.entrees) {
      if (vus.has(entree.name) || !PREFIXE_HERITE.test(entree.name)) continue;
      if (entree.type !== 'float' && entree.type !== 'int') continue;
      vus.add(entree.name);
      donnees.push({ nom: entree.name, nature: 'entree', type: entree.type,
                     representation: { mode: 'numerique', min: 1, max: 4, inverse: false } });
    }
  }
  // Même tri que l'ancienne liste : par titres, puis par nom.
  donnees.sort((a, b) => (titres.get(a.nom) ?? '').localeCompare(titres.get(b.nom) ?? '')
    || a.nom.localeCompare(b.nom));
  const categories = [...new Set(donnees.map(d => d.categorie).filter((c): c is string => !!c))]
    .sort((a, b) => a.localeCompare(b))
    .map(nom => ({ nom }));
  return { categories, donnees, defaut_retirees: [] };
}

// ── Contrôles ──────────────────────────────────────────────────────────────

/**
 * Ce qui empêche une donnée d'être proposée, au vu du catalogue du groupe.
 * `types` : nom → type, pour toutes les données des méthodes du groupe.
 */
export function manquesDeDonnee(donnee: DonneeAffichee, types: Map<string, string> | null): string[] {
  const manques: string[] = [];
  if (!estColorable(donnee.type)) manques.push('un texte ne se colore pas');
  if (types) {
    const actuel = types.get(donnee.nom);
    if (actuel === undefined) {
      manques.push('n\'est dans aucune méthode du groupe');
    } else if (actuel !== donnee.type) {
      manques.push('son type a changé depuis le réglage : reprenez sa représentation');
    }
  }
  const representation = donnee.representation;
  if (representation && !modesPossibles(donnee.type).includes(representation.mode)) {
    manques.push('la représentation ne correspond pas au type de la donnée');
  }
  return manques;
}

// ── Relecture ──────────────────────────────────────────────────────────────

function texte(valeur: unknown): string | undefined {
  return typeof valeur === 'string' ? valeur : undefined;
}

function chaines(valeur: unknown): string[] {
  return Array.isArray(valeur) ? valeur.filter((v): v is string => typeof v === 'string') : [];
}

function normaliserRepresentation(brute: any): RepresentationDonnee | undefined {
  if (!brute || typeof brute !== 'object') return undefined;
  if (brute.mode === 'seuils') {
    const seuils = seuilsLisibles(brute.seuils);
    return seuils ? { mode: 'seuils', seuils, sens: brute.sens === 'indirect' ? 'indirect' : 'direct' } : undefined;
  }
  if (brute.mode === 'liste') {
    return { mode: 'liste', ordre: chaines(brute.ordre), hors_echelle: chaines(brute.hors_echelle) };
  }
  if (brute.mode === 'numerique') {
    const min = Number(brute.min), max = Number(brute.max);
    if (!Number.isFinite(min) || !Number.isFinite(max)) return undefined;
    return { mode: 'numerique', min, max, inverse: !!brute.inverse };
  }
  return undefined;
}

/** Une donnée relue : clés inconnues retirées (le gardien les refuserait), forme sûre. */
export function normaliserDonnee(brute: any): DonneeAffichee | null {
  if (!brute || typeof brute !== 'object' || typeof brute.nom !== 'string' || !brute.nom.trim()) return null;
  const donnee: DonneeAffichee = {
    nom: brute.nom,
    nature: brute.nature === 'entree' ? 'entree' : 'indicateur',
    type: texte(brute.type) ?? '',
  };
  const categorie = texte(brute.categorie);
  if (categorie) donnee.categorie = categorie;
  const libelle = texte(brute.libelle);
  if (libelle) donnee.libelle = libelle;
  const representation = normaliserRepresentation(brute.representation);
  if (representation) donnee.representation = representation;
  return donnee;
}

/** Le bloc relu, ou `undefined` s'il n'y en a pas. */
export function normaliserDonneesBatiments(brut: any): DonneesBatiments | undefined {
  if (!brut || typeof brut !== 'object') return undefined;
  return {
    categories: (Array.isArray(brut.categories) ? brut.categories : [])
      .filter((c: any) => c && typeof c.nom === 'string' && c.nom.trim())
      .map((c: any) => ({ nom: c.nom })),
    donnees: (Array.isArray(brut.donnees) ? brut.donnees : [])
      .map(normaliserDonnee)
      .filter((d: DonneeAffichee | null): d is DonneeAffichee => d !== null),
    defaut_retirees: chaines(brut.defaut_retirees),
  };
}
