/**
 * Payloads des deux explications par Albert : erreurs de calcul, erreurs
 * d'import.
 *
 * Côté backend : backend/pyabcd/api/v1/diagnostic/ (modules purs) et
 * backend/pyabcd/api/v1/endpoints/albert/albert_calculation_errors_explain.py
 * / albert_import_errors_explain.py.
 *
 * Deux conventions valent pour les deux, et elles commandent l'affichage :
 *
 * 1. **`appel_effectue` à faux n'est pas un échec.** Il signifie que le modèle
 *    n'a pas été interrogé — rien à expliquer, ou aucun champ sur lequel agir —
 *    et `erreur` dit lequel des deux. Une panne, elle, arrive en 5xx. Les
 *    confondre à l'écran ferait croire à une absence de problème.
 * 2. **`rejets` porte ce qui a été ÉCARTÉ, avec son motif.** Une phrase qui
 *    contenait un nombre absent de la source n'est pas livrée ; elle n'est pas
 *    perdue non plus. L'afficher en retrait permet de comprendre pourquoi une
 *    explication est plus courte qu'attendu.
 */

/** Une phrase écartée par la vérification, et pourquoi. */
export interface DiagnosticRejet {
  quoi: string;
  motif: string;
}

// ── Erreurs de calcul ───────────────────────────────────────────────────────

export interface ActionCorrective {
  /** Nom du champ à renseigner, recopié de ceux qui ont été fournis. */
  champ: string;
  /** Ce qui manque et ce qu'on attend. Ne propose jamais de valeur. */
  pourquoi: string;
  /**
   * Éléments que ce champ débloque, D'APRÈS LES FORMULES du kind — pas d'après
   * le modèle, dont la version est écartée si elle en diffère.
   */
  bloque: string[];
  bloque_total: number;
}

export interface CalculationErrorsExplanation {
  bat_id: number;
  explication: {
    appel_effectue: boolean;
    erreur?: string;
    /** Résumé, ou null s'il a été écarté (nombre non recopié). */
    resume: string | null;
    /** Ordonnées du champ qui débloque le plus d'éléments au moins. */
    actions: ActionCorrective[];
    rejets: DiagnosticRejet[];
    avertissements: string[];
    decomptes: {
      elements_en_echec?: number;
      champs_en_cause?: number;
      actions_retenues?: number;
      champs_sans_action?: string[];
    };
  };
  /** Ce qui a été soumis, pour affichage à côté de l'explication. */
  elements: { nom: string; cible: string; kind: string | null;
              cause_racine: string[]; champs: string[] }[];
  champs: { nom: string; colonne: string; valeur: string | null;
            type: string | null; aide: string | null }[];
  warnings: string[];
  usage: Record<string, number>;
}

// ── Erreurs d'import ────────────────────────────────────────────────────────

/** Les cinq surfaces d'ingestion, telles que le backend les nomme. */
export type ImportErrorSurface =
  | 'METHODE_CALCUL'
  | 'BATIMENTS_XLSX'
  | 'FORMULAIRES_JSON'
  | 'RELEVES_CAPTEURS'
  | 'CARTES_GEOJSON';

/** Une erreur normalisée. `message` conserve le texte d'origine entier. */
export interface ErreurImportNormalisee {
  message: string;
  feuille: string | null;
  cellule: string | null;
  formule: string | null;
  /** Suggestion rédigée par l'équipe technique. À afficher COMME TELLE. */
  hint: string | null;
  localisation: string | null;
}

export interface GroupeDErreurs {
  cause: string;
  /** Geste proposé par le modèle. Distinct des hints humains. */
  geste: string;
  priorite: number | null;
  /** Indices dans le lot soumis — jamais du texte recopié. */
  erreurs: number[];
  /**
   * Suggestions de l'équipe technique des erreurs de ce groupe, verbatim.
   * À afficher séparément du `geste` : c'est la seule information dont la
   * source est sûre, et les mêler ferait perdre sa provenance.
   */
  hints_humains: string[];
}

export interface ImportErrorsAnalysis {
  surface: string;
  analyse: {
    appel_effectue: boolean;
    erreur?: string;
    resume: string | null;
    groupes: GroupeDErreurs[];
    erreurs: ErreurImportNormalisee[];
    rejets: DiagnosticRejet[];
    avertissements: string[];
    decomptes: {
      erreurs_recues?: number;
      erreurs_non_soumises?: number;
      erreurs_analysees?: number;
      groupes_retenus?: number;
      /** Indices qu'aucun groupe ne couvre : un décompte, pas un échec. */
      erreurs_non_couvertes?: number[];
    };
  };
  usage: Record<string, number>;
}
