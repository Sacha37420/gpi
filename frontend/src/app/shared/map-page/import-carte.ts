// ============================================================
// Import d'une carte GeoJSON par lots — fonctions pures
//
// Le lot, c'est le `spa_id` : une carte peut cumuler plusieurs fichiers (la
// carte d'inondation importée département par département, avec le code du
// département pour lot), et réimporter un lot le remplace sans toucher aux
// autres. Le serveur range le lot dans sa propre colonne ; les propriétés des
// features restent celles du fichier.
//
// Les règles de forme sont celles du serveur
// (backend/pyabcd/api/v1/endpoints/maps/map_lots.py) : un écart ici ferait
// refuser chaque paquet après coup.
// ============================================================

/** Même forme que `MOTIF_LOT` côté serveur (`\w` de Python ≈ lettres, chiffres, `_`). */
const MOTIF_LOT = /^[\p{L}\p{N}_][\p{L}\p{N}_.\- ]{0,79}$/u;

/** Même forme que le contrôle de `map_add` sur le nom d'une carte. */
const MOTIF_NOM_CARTE = /^[a-zA-Z0-9_\s-]+$/;

export function lotValide(lot: string | null | undefined): lot is string {
  return typeof lot === 'string' && MOTIF_LOT.test(lot);
}

/**
 * Un nom de carte que le serveur acceptera. Il doit aussi contenir une lettre
 * ou un chiffre : le nom de table ne garde qu'eux, et « - - » donnerait une
 * table sans nom.
 */
export function nomDeCarteValide(nom: string | null | undefined): nom is string {
  return typeof nom === 'string' && MOTIF_NOM_CARTE.test(nom) && /[a-zA-Z0-9]/.test(nom);
}

/**
 * Le `spa_id` que portent TOUTES les features du fichier, ou `null`.
 *
 * Un fichier préparé pour un lot porte le même `spa_id` partout : c'est alors
 * le lot proposé. Un `spa_id` différent d'une feature à l'autre n'est pas un
 * lot — c'est un identifiant de feature — et n'est pas proposé.
 */
export function lotDuFichier(features: any[]): string | null {
  let commun: string | null = null;
  for (const feature of features ?? []) {
    const brut = feature?.properties?.spa_id;
    if (brut === null || brut === undefined || String(brut).trim() === '') return null;
    const valeur = String(brut).trim();
    if (commun === null) commun = valeur;
    else if (commun !== valeur) return null;
  }
  return commun;
}

/** Un lot tiré du nom du fichier : sans extension, caractères refusés remplacés. */
export function lotParDefaut(nomFichier: string): string {
  const base = (nomFichier ?? '')
    .replace(/\.(geo)?json$/i, '')
    .replace(/[^\p{L}\p{N}_.\- ]/gu, '_')
    .replace(/^[^\p{L}\p{N}_]+/u, '')
    .slice(0, 80)
    .trim();
  return lotValide(base) ? base : 'lot';
}

/** Un nom de carte tiré du nom du fichier, dans la forme que le serveur accepte. */
export function nomDeCarteParDefaut(nomFichier: string): string {
  const base = (nomFichier ?? '')
    .replace(/\.(geo)?json$/i, '')
    .normalize('NFD').replace(/[̀-ͯ]/g, '')
    .replace(/[^a-zA-Z0-9_\s-]/g, '_')
    .trim();
  return nomDeCarteValide(base) ? base : '';
}

/** Identifiant d'un import, commun à tous ses paquets. */
export function nouvelIdentifiantImport(): string {
  const c: Crypto | undefined = (globalThis as any).crypto;
  if (c && typeof c.randomUUID === 'function') return c.randomUUID();
  // Contexte non sécurisé (http hors localhost) : `randomUUID` n'y existe pas.
  const octets = new Uint8Array(16);
  if (c && typeof c.getRandomValues === 'function') c.getRandomValues(octets);
  else for (let i = 0; i < octets.length; i++) octets[i] = Math.floor(Math.random() * 256);
  return Array.from(octets, o => o.toString(16).padStart(2, '0')).join('');
}

/** « 75 (1 200), 92 (900) » : les lots d'une carte, pour un message. */
export function lotsLisibles(lots: { [lot: string]: number } | null | undefined): string {
  const entrees = Object.entries(lots ?? {});
  if (!entrees.length) return 'aucun';
  return entrees
    .map(([lot, n]) => `${lot} (${n.toLocaleString('fr-FR')})`)
    .join(', ');
}
