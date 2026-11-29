/**
 * Payload de GET /v1/calculationerrors — erreurs du dernier calcul, par
 * bâtiment et par kind, avec les inputs suspects.
 *
 * Côté backend : backend/pyabcd/api/v1/endpoints/calculations/calculation_errors_get.py
 * (les erreurs sont écrites dans {groupe}errors à chaque calcul, et la remontée
 * vers les inputs est recalculée à la lecture).
 *
 * Convention de couleurs attendue par l'IHM :
 * - `red_names`    : éléments réellement en erreur. Pour une entrée de cible
 *                    `default`, `name` est le libellé de l'INPUT homonyme — un
 *                    `default` n'a pas de champ propre dans le formulaire, il
 *                    ne fait que fournir la valeur par défaut de son input,
 *                    c'est donc ce champ de saisie qui vire au rouge.
 * - `yellow_names` : inputs dont dépendent les erreurs racines (causes
 *                    probables). Le rouge l'emporte : un nom présent dans
 *                    `red_names` n'apparaît jamais ici.
 */

export interface CalculationErrorInput {
  /** Nom de colonne SQL (simplifié). */
  column: string;
  /** Libellé lisible, identique à celui affiché par le formulaire. */
  name: string;
}

export interface CalculationErrorCause {
  target: 'indicator' | 'default';
  column: string;
  name: string;
}

export interface CalculationErrorElement {
  target: 'indicator' | 'default';
  column: string;
  name: string;
  excel_simple_name: string | null;
  /**
   * Autres éléments en erreur dont celui-ci dépend. Non vide => la cause racine
   * est ailleurs, et `inputs` est alors TOUJOURS vide (règle de coupure : on ne
   * redescend pas jusqu'aux inputs pour une erreur dérivée).
   */
  caused_by: CalculationErrorCause[];
  /** Inputs suspects. Vide si `caused_by` ne l'est pas. */
  inputs: CalculationErrorInput[];
  /** true si la cellule n'est plus résolvable (kind réimporté depuis le calcul). */
  unresolved?: boolean;
}

export interface CalculationErrorKind {
  kind_id: number;
  kind_name: string | null;
  /** false = kind jamais calculé pour ce bâtiment (à ne pas confondre avec « aucune erreur »). */
  calculated: boolean;
  errors: CalculationErrorElement[];
  red_names: string[];
  yellow_names: string[];
  /** Échecs sans granularité colonne (repli du moteur Python). */
  building_errors: string[];
}

export interface CalculationErrorBuilding {
  bat_id: number;
  kinds: CalculationErrorKind[];
}

export interface CalculationErrorsResponse {
  group_id: number;
  group_basename: string;
  kind_ids: number[];
  bat_ids: number[];
  missing_bats: number[];
  results: CalculationErrorBuilding[];
  warnings: string[];
}
