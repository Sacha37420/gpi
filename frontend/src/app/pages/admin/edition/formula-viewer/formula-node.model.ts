/**
 * Miroir exact du JSON rendu par le backend.
 *
 * Source : `backend/pyabcd/api/v1/Excel/formula_tree_builder.py`
 * (`build_formula_tree`) et `endpoints/calculations/calculation_formula_get.py`.
 *
 * Le contrat a changé : l'arbre ne se déplie plus entièrement. Trois mesures,
 * qui tiennent toutes au même principe — ne dire chaque chose qu'une fois.
 *
 * 1. `defs` — une cellule nommée est développée une seule fois. L'arbre ne
 *    porte que des renvois (`ref`, puis `repeat_ref`), qui se résolvent dans
 *    `defs`. C'est ce qui permet le dépliage paresseux par niveau.
 * 2. `concat_list` — une chaîne de `&` arrive aplatie. Sur l'indicateur de
 *    conseils, 65 niveaux imbriqués deviennent une liste de 66 éléments.
 * 3. `catalogs` — une plage ne porte plus son contenu. Elle nomme un
 *    catalogue servi une fois à la racine, **sur toutes ses colonnes** et pas
 *    seulement celles que la formule cite.
 *
 * Deux champs ne sont pas décoratifs et ne doivent pas être ignorés :
 * `depth_limited` et `truncated`. La troncature frappe côté serveur, et un
 * écran qui se présenterait comme complet sur un arbre tronqué mentirait.
 */

/** Qui sait évaluer cette fonction. `aucun` ⇒ la cellule échouera au calcul. */
export type Moteur = 'sql' | 'python' | 'aucun';

/**
 * **Les champs `row` et `col` sont indexés à partir de 1**, comme les colonnes
 * d'Excel et comme la table `metadatas` : `col: 1` est la colonne A, `col: 8`
 * est la colonne H. `0` signifie « adresse illisible », jamais « colonne A ».
 *
 * Dit ici parce qu'une lettre de colonne fausse d'un cran envoie chercher la
 * mauvaise cellule dans le classeur, et que rien dans le nom du champ ne
 * tranche. Pour afficher la lettre : `String.fromCharCode(64 + col)` ne vaut
 * que jusqu'à Z ; au-delà il faut la conversion en base 26 de
 * `excel_ref.num_to_col` côté serveur.
 */
export type IndexExcel = number;

export interface FunctionNode {
    node_type: 'function';
    function_name: string;
    /** Un opérateur se rend en infixe (`×`, `≤`), une fonction en préfixe. */
    operateur: boolean;
    evaluable: boolean;
    /**
     * `python` ⇒ la seule présence de cette fonction fait basculer le kind
     * entier — tous bâtiments, toutes colonnes — sur le moteur Python.
     * `aucun` ⇒ aucun moteur ne l'implémente : la cellule échoue.
     */
    moteur: Moteur;
    arguments: FormulaNode[];
}

/** Une chaîne de `&` aplatie avant tout test de profondeur. */
export interface ConcatListNode {
    node_type: 'concat_list';
    items: FormulaNode[];
}

export interface ConstantNode {
    node_type: 'constant';
    value: string | number | boolean | null;
}

export interface InputRefNode {
    node_type: 'input';
    excel_simple_name: string;
    name: string | null;
    /** Clé de jointure vers les valeurs, les erreurs, la provenance, le masquage. */
    column: string | null;
    sheet: string | null;
    row: number;
    col: number;
    /**
     * Le texte d'aide du champ. C'est là — ou dans le nom — que vit l'unité :
     * le modèle n'en porte aucune, et rien ne doit être affiché comme une
     * unité sans source amont.
     */
    help: string | null;
    type: string | null;
    possible_values: string | null;
}

/** Un cas d'une règle de consolidation. `condition: null` = le « sinon ». */
export interface ConsolidationCas {
    condition: FormulaNode | null;
    valeur_comparee: string | null;
    operateur: string | null;
    donne: FormulaNode;
    /**
     * `passage` : la valeur rendue **est** la saisie.
     * `repli` : la méthode substitue quelque chose au silence du parc.
     * `reecriture` : la méthode traduit la saisie avant de calculer.
     */
    genre: 'passage' | 'repli' | 'reecriture';
}

/**
 * La cellule qui s'interpose entre une saisie et le calcul.
 *
 * `cas === null` signifie **non reconnue**, et il faut l'afficher ainsi :
 * « règle de consolidation non reconnue (n règles) », dépliable sur
 * `formula`. Un échec de reconnaissance est affichable ; une reconnaissance
 * fausse ne l'est pas.
 */
export interface ConsolidationNode {
    node_type: 'consolidation';
    excel_simple_name: string;
    sheet: string | null;
    row: number;
    col: number;
    input_ref: string | null;
    input_name: string | null;
    column: string | null;
    cas: ConsolidationCas[] | null;
    n_regles: number;
    /** La valeur substituée, quand elle se nomme. `null` = repli calculé. */
    repli: string | null;
    reecritures: { de: string; vers: string }[];
    /** Présente seulement quand `cas === null`. */
    formula?: FormulaNode;
}

/** Première rencontre d'une cellule nommée : à déplier ici. */
export interface RefNode {
    node_type: 'ref';
    ref_type: 'data' | 'indicator' | 'consolidation';
    excel_simple_name: string;
    name: string | null;
    column: string | null;
}

/** Rencontre suivante de la même cellule : « déjà détaillée plus haut ». */
export interface RepeatRefNode {
    node_type: 'repeat_ref';
    ref_type: 'data' | 'indicator' | 'consolidation';
    excel_simple_name: string;
    name: string | null;
    column: string | null;
}

/** Une boucle : la cellule s'appelle elle-même. À ne pas confondre avec une répétition. */
export interface CycleRefNode {
    node_type: 'cycle_ref';
    ref_type: string;
    excel_simple_name: string;
    name: string | null;
    column: string | null;
}

/**
 * Une plage. Elle n'affiche **jamais** son contenu : elle nomme un catalogue.
 * Le contenu se consulte dans `catalogs[catalog]`.
 */
export interface RangeNode {
    node_type: 'range';
    excel_simple_name: string;
    catalog: string;
    n_rows: number;
    n_cols: number;
    col_min: number;
    col_max: number;
    row_min: number;
    row_max: number;
}

/** Cellule citée mais jamais résolue à l'import. Ne devrait pas arriver. */
export interface UnresolvedRefNode {
    node_type: 'unresolved_ref';
    excel_simple_name: string;
    sheet: string | null;
    row: number;
    col: number;
}

export interface TruncatedNode {
    node_type: 'truncated';
    excel_simple_name?: string;
}

export type FormulaNode =
    | FunctionNode
    | ConcatListNode
    | ConstantNode
    | InputRefNode
    | ConsolidationNode
    | RefNode
    | RepeatRefNode
    | CycleRefNode
    | RangeNode
    | UnresolvedRefNode
    | TruncatedNode;

/** Une cellule nommée, développée une seule fois. */
export type FormulaDef =
    | (ConsolidationNode & { formula?: FormulaNode })
    | {
          node_type: 'data' | 'indicator';
          excel_simple_name: string;
          name: string | null;
          column: string | null;
          sheet?: string | null;
          row?: number;
          col?: number;
          formula: FormulaNode;
      };

/**
 * Une table du classeur, servie une fois, **sur toutes ses colonnes**.
 *
 * `headers` est la ligne 1 : ce sont les noms de rubrique. Les servir est ce
 * qui ressuscite vingt colonnes que plus aucune formule ne citait, et donc ce
 * qui permet de grouper les fiches par rubrique.
 */
export interface FormulaCatalog {
    sheet: string;
    cols: number[];
    col_letters: string[];
    headers: (string | null)[];
    rows: { row: number; cells: (string | null)[] }[];
    n_rows: number;
    n_cols: number;
    row_min: number;
    row_max: number;
    truncated: boolean;
    contient_formules: boolean;
    refs?: string[];
}

export interface FormulaListItem {
    id: number;
    excel_simple_name: string;
    name: string;
}

/** Réponse de `GET /v1/calculationformula?indicator_id=&kind_id=`. */
export interface FormulaTreeResponse {
    excel_simple_name: string;
    name: string | null;
    column: string | null;
    root: FormulaNode;
    defs: Record<string, FormulaDef>;
    catalogs: Record<string, FormulaCatalog>;
    /** `reached: true` ⇒ l'arbre est incomplet, et l'écran doit le dire. */
    depth_limited: { reached: boolean; at: string[] };
    node_count: number;
    cycles: string[];
    /**
     * Le texte Excel canonique, régénéré depuis l'AST. Quatrième vue, et
     * gratuite : elle clôt la question « la vue ment-elle ? ».
     */
    excel_formula: string | null;
}

// ---------------------------------------------------------------------------
// Les valeurs sous une formule — `POST /v1/calculationformulavalues`
// ---------------------------------------------------------------------------

/** D'où vient la valeur que le calcul a vue. */
export type RetenueDe =
    | 'saisie'
    | 'repli'
    | 'reecriture'
    | 'indicateur'
    | 'transversal'
    | 'aucune';

/**
 * Les quatre absences nommées. Un vide typographique est interdit : le mot
 * **remplace** le nombre, et ces quatre mots ne disent pas la même chose.
 *
 * `jamais_calcule` n'est pas une erreur : c'est un kind qui n'a pas tourné. La
 * distinction avec `rien` est ce qui rend visible à l'œil la confusion entre
 * un échec SQL et un vide légitime.
 */
export type Absence =
    | 'rien_saisi'
    | 'rien'
    | 'rien_apres_repli'
    | 'jamais_calcule';

export type EtatErreur = 'racine' | 'propagee' | 'cause_probable';

export type Masquage = 'visible' | 'lecture_seule' | 'cache';

export interface ValueProvenanceBloc {
    origine: string | null;
    source: string | null;
    voie: string | null;
    libelle_source: string | null;
    citation: string | null;
    page: number | null;
    date: string | null;
    fiabilite: string | null;
    maille: string | null;
    methode: string | null;
    score: number | null;
}

export interface FormulaValue {
    /** Le nom de colonne — la clé de jointure avec `FormulaNode.column`. */
    ref: string;
    /** Ce que le calcul a vu. `null` quand la valeur est masquée. */
    valeur_retenue: string | null;
    /** Ce que le parc a déclaré, avant consolidation. */
    valeur_saisie: string | null;
    /** Ce que la méthode substitue au silence, quand cette valeur se nomme. */
    valeur_repli: string | null;
    retenue_de: RetenueDe;
    /** Un repli existait et n'a pas servi : à rendre barré, en pointillés. */
    repli_ecarte: boolean;
    /** La saisie a servi, traduite : à rendre reliée par une flèche. */
    reecriture: { de: string | null; vers: string | null; declaree: boolean } | null;
    absence: Absence | null;
    source: string;
    provenance: ValueProvenanceBloc | null;
    masquage: Masquage;
    transversal: { module?: string; date: string | null } | null;
    calcule: boolean;
    erreur: EtatErreur | null;
    erreur_causes: { column: string | null; name: string | null }[];
}

export interface FormulaValuesResponse {
    /** `false` ⇒ le kind n'a pas tourné : toutes les absences valent « jamais calculé ». */
    calcule: boolean;
    valeurs: FormulaValue[];
    avertissements: string[];
    /** Nombre de valeurs masquées et non rendues. À dire en pied de table. */
    masquees: number;
}
