// ============================================================
// Correspondance des valeurs avec le type d'une donnée d'entrée
//
// Extrait de l'import de bâtiments (bats_import_simplified.component.ts), qui
// s'en sert pour les colonnes Excel, et repris tel quel par les règles
// cartographiques pour les attributs d'une carte : c'est la même question —
// quelle possibilité de la donnée cette valeur désigne-t-elle ? — et deux
// réponses différentes à la même question seraient deux façons de se tromper.
// ============================================================

/** Types scalaires d'une donnée d'entrée. Tout autre type est une liste. */
export const TYPES_SCALAIRES = ['float', 'int', 'str'] as const;

/** Simplifie un nom pour la comparaison : minuscules, sans accents, sans caractères spéciaux. */
export function simplifierNom(nom: string): string {
  return nom
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .replace(/[^a-zA-Z0-9]/g, '')
    .toLowerCase();
}

/**
 * Cherche une correspondance exacte (verbatim, puis insensible casse/espaces) dans une
 * liste de candidats. Priorité absolue sur le score simplifié : simplifierNom() supprime
 * les symboles comme "<"/">", ce qui peut faire coïncider deux valeurs réellement
 * différentes (ex. "< 12cm" et "> 12cm" simplifiés valent tous deux "12cm").
 */
export function correspondanceExacte(valeur: string, candidats: string[]): string | null {
  const exacte = candidats.find(c => c === valeur);
  if (exacte !== undefined) return exacte;
  // Insensible à la casse et aux espaces, mais PAS à simplifierNom() : on garde les
  // symboles ("<", ">", ...) qui distinguent des valeurs réellement différentes.
  const souple = valeur.toLowerCase().replace(/\s+/g, '');
  const trouvee = candidats.find(c => c.toLowerCase().replace(/\s+/g, '') === souple);
  return trouvee ?? null;
}

/** Score de correspondance entre deux noms simplifiés (0 = aucune, 3 = exact). */
export function scoreDeCorrespondance(a: string, b: string): number {
  if (a === b) return 3;
  if (a.includes(b) || b.includes(a)) return 2;
  // Compter les caractères communs (ratio de Jaccard sur bigrammes)
  const bigrammes = (s: string) => Array.from({ length: s.length - 1 }, (_, i) => s.slice(i, i + 2));
  const ba = new Set(bigrammes(a));
  const bb = new Set(bigrammes(b));
  const inter = [...ba].filter(x => bb.has(x)).length;
  const union = new Set([...ba, ...bb]).size;
  return union > 0 ? inter / union : 0;
}

/** Les possibilités d'une donnée de type liste (`a\b\c` ou `a/b/c`), `[]` pour un type scalaire. */
export function valeursDuType(type: string): string[] {
  if (!type || (TYPES_SCALAIRES as readonly string[]).includes(type)) return [];
  if (type.includes('\\')) return type.split('\\');
  if (type.includes('/')) return type.split('/');
  return [];
}

/** Seuil sous lequel une valeur n'est pas rapprochée d'une possibilité (import de bâtiments). */
export const SEUIL_VALEUR = 0.2;

/**
 * La possibilité que désigne une valeur, ou `''` si aucune n'est assez proche :
 * correspondance exacte d'abord, puis meilleur score au-dessus de `SEUIL_VALEUR`.
 */
export function meilleurePossibilite(valeur: string, possibilites: string[]): string {
  const exacte = correspondanceExacte(valeur, possibilites);
  if (exacte) return exacte;
  const simple = simplifierNom(valeur);
  let meilleure = '';
  let meilleurScore = 0;
  for (const possibilite of possibilites) {
    const score = scoreDeCorrespondance(simple, simplifierNom(possibilite));
    if (score > meilleurScore) {
      meilleurScore = score;
      meilleure = possibilite;
    }
  }
  return meilleurScore >= SEUIL_VALEUR ? meilleure : '';
}
