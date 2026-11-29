// ============================================================
// Résolution d'une bulle de page carte : contenu + fields + valeurs → HTML
//
// Même mécanisme que `resolveHtml` de identity-card.component.ts — placeholders
// {{...}} remplacés littéralement — à trois différences près, toutes voulues :
//
//   1. La VALEUR est toujours échappée. Le `fallback`, lui, reste du HTML :
//      c'est le seul des deux qui est rédigé par un administrateur. La carte
//      d'identité n'échappait pas la valeur quand le repli du champ contenait
//      du HTML ; c'était un défaut, corrigé là-bas aussi.
//   2. Pas de `admin.*` : la page carte ne charge pas les données
//      administratives, elle lit des colonnes. Le gardien côté serveur refuse
//      ce champ plutôt que de laisser une bulle afficher toujours son repli.
//   3. Deux champs spéciaux, `$parametre` et `$valeur`, qui suivent la liste
//      déroulante des paramètres : un template ne peut pas nommer en dur
//      l'indicateur affiché, mais il doit pouvoir l'afficher.
//
// Fonction pure, sans dépendance Angular : elle produit une chaîne, que
// l'appelant passe à `bindPopup` / `bindTooltip` de Leaflet.
// ============================================================

import { escapeHtml } from '../utils/html-escape';
import { MapBubble } from './map-page-template.model';

/** Ce qu'une bulle peut lire pour un bâtiment. */
export interface BulleContext {
  /** Valeurs du bâtiment, par nom d'affichage de colonne. */
  valeurs: Record<string, string | number | null | undefined>;
  /** Nom du paramètre actuellement affiché sur la carte ($parametre). */
  parametre?: string | null;
  /** Sa valeur pour ce bâtiment ($valeur). */
  valeur?: string | number | null;
  /** Triplet, si connu. */
  idSite?: string | null;
  idBatiment?: string | null;
  idSection?: string | null;
}

export function resolveBulleField(field: string, contexte: BulleContext): string | null {
  switch (field) {
    case '$id_site':     return nonVide(contexte.idSite);
    case '$id_batiment': return nonVide(contexte.idBatiment);
    case '$id_section':  return nonVide(contexte.idSection);
    case '$parametre':   return nonVide(contexte.parametre);
    case '$valeur':      return nonVide(contexte.valeur);
    default:             return nonVide(contexte.valeurs?.[field]);
  }
}

/**
 * Rend le HTML d'une bulle. Le remplacement est littéral (`split().join()`),
 * exactement comme celui de la carte d'identité : c'est pourquoi le gardien
 * exige que chaque placeholder ait la forme `{{nom}}` — un placeholder sans
 * accolades remplacerait n'importe quelle occurrence de son texte.
 */
export function resolveBulle(bulle: MapBubble, contexte: BulleContext): string {
  let contenu = bulle.content ?? '';
  for (const ref of bulle.fields ?? []) {
    const brut = resolveBulleField(ref.field, contexte);
    const remplacement = brut !== null ? escapeHtml(brut) : (ref.fallback ?? '');
    contenu = contenu.split(ref.placeholder).join(remplacement);
  }
  return contenu;
}

/**
 * Noms de colonnes qu'une bulle consomme réellement, pour ne demander au
 * backend que ce qui est affiché. Les champs spéciaux en sont exclus : ils ne
 * sont pas des colonnes.
 */
export function colonnesDesBulles(...bulles: (MapBubble | undefined)[]): string[] {
  const noms = new Set<string>();
  for (const bulle of bulles) {
    for (const ref of bulle?.fields ?? []) {
      if (ref.field && !ref.field.startsWith('$')) {
        noms.add(ref.field);
      }
    }
  }
  return Array.from(noms);
}

function nonVide(valeur: string | number | null | undefined): string | null {
  if (valeur === null || valeur === undefined || valeur === '') {
    return null;
  }
  return String(valeur);
}
