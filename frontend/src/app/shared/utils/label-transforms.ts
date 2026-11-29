/** Règle de transformation de libellé d'axe (appliquée dans l'ordre de la liste). */
export interface AxisLabelTransform {
  /** Texte à rechercher, ou expression régulière si is_regex = true. */
  find: string;
  /** Texte de remplacement. Peut contenir $1, $2… pour les groupes de capture (mode regex). */
  replace: string;
  /** Si true, find est interprété comme une regex JavaScript. */
  is_regex?: boolean;
}

/**
 * Applique une liste de transformations sur un libellé d'axe.
 * Les règles sont appliquées dans l'ordre ; une règle avec find vide est ignorée.
 * Une regex invalide est silencieusement ignorée.
 */
export function applyLabelTransforms(
  label: string,
  transforms?: AxisLabelTransform[]
): string {
  if (!transforms?.length) return label;
  let result = label;
  for (const t of transforms) {
    if (!t.find) continue;
    try {
      if (t.is_regex) {
        result = result.replace(new RegExp(t.find, 'g'), t.replace ?? '');
      } else {
        result = result.split(t.find).join(t.replace ?? '');
      }
    } catch {
      // regex invalide → on ignore cette règle
    }
  }
  return result;
}

/**
 * Tronque un libellé à maxLength caractères en ajoutant '…' si nécessaire.
 * Sans maxLength (ou 0), retourne le libellé intact.
 */
export function truncateLabel(label: string, maxLength?: number): string {
  if (!maxLength || maxLength <= 0 || label.length <= maxLength) return label;
  return label.slice(0, maxLength - 1) + '…';
}
