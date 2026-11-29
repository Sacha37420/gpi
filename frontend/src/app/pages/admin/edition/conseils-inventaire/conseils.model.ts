/**
 * Miroir exact de `POST /v1/calculationconseils`.
 *
 * Source : `backend/pyabcd/api/v1/endpoints/calculations/calculation_conseils_get.py`
 * et `backend/pyabcd/api/v1/Excel/conseils.py`.
 *
 * Ce que cet inventaire remplace : la lecture d'une colonne de texte contenant
 * du HTML pré-assemblé, injecté tel quel dans la page. Trois choses changent,
 * et elles expliquent la forme de ces types.
 *
 * - **Les rubriques sont des champs.** Elles existaient en base mais aucune
 *   formule ne les citait ; « difficulté » était une phrase dans un `<li>`.
 *   Elles arrivent ici avec leur libellé d'en-tête, et peuvent donc se trier,
 *   se filtrer et se grouper.
 * - **Une condition toujours vraie se nomme.** `verdict` n'est pas un détail
 *   technique : une fiche qui sort pour tous les bâtiments du parc ne doit pas
 *   s'afficher comme une recommandation ordinaire.
 * - **`applicable_a_priori` peut valoir `null`.** C'est « on ne sait pas »,
 *   faute de jumeau potentiel — jamais « applicable ». Le code précédent,
 *   faute de jumeau, ne grisait rien et présentait une cinquantaine de
 *   recommandations comme actives.
 */

export type VerdictCondition =
    | 'variable'
    | 'toujours_vraie'
    | 'jamais_vraie'
    | 'indecidable';

export interface ConseilVote {
    cellule: string | null;
    champ_ref: string;
    champ_nom: string | null;
    operateur: string;
    valeur: string;
    poids_vrai: number;
    poids_faux: number;
    /** La valeur testée n'est pas dans le domaine déclaré du champ. */
    hors_domaine: boolean;
    /**
     * La consolidation traduit cette valeur avant le calcul : le vote ne peut
     * plus jamais être vrai. C'est la cause d'un défaut constaté.
     */
    reecrite: { de: string; vers: string } | null;
}

export interface ConseilChamp {
    input_ref: string;
    nom: string | null;
    /** `null` ⇒ domaine non déclaré : le verdict ne peut pas être démontré. */
    domaine: string[] | null;
    consolide: boolean;
    n_votes: number;
}

export interface ConseilCondition {
    verdict: VerdictCondition;
    /** La phrase à afficher — elle énonce la conséquence, pas la forme. */
    raison: string | null;
    seuil: number | null;
    operateur: string | null;
    /** `true` ⇒ le verdict est démontré sur le domaine déclaré des champs. */
    exact: boolean;
    borne_min: number | null;
    borne_max: number | null;
    votes: ConseilVote[];
    champs: ConseilChamp[];
}

export interface ConseilRubrique {
    col: number;
    col_letter: string;
    /** Le libellé lu en ligne 1 de la table. */
    libelle: string | null;
    valeur: string | null;
}

export interface ConseilFiche {
    numero: string;
    row: number | null;
    cellule: string | null;
    au_catalogue: boolean;
    a_une_regle: boolean;
    rubriques: ConseilRubrique[];
    rubriques_remplies: number;
    rubriques_total: number;
    /**
     * Le bloc HTML pré-assemblé. Pièce de **compatibilité** avec la
     * convention en place, pas source d'affichage : l'écran rend les
     * rubriques. Ne jamais l'injecter sans filtrage.
     */
    bloc: string | null;
    /** `null` ⇒ aucun bâtiment demandé : c'est la vue de la méthode. */
    retenue: boolean | null;
    retenue_potentiel: boolean | null;
    /** `null` ⇒ pas de jumeau potentiel, donc comparaison impossible. */
    applicable_a_priori: boolean | null;
    condition: ConseilCondition | null;
    votes_pour: number;
    votes_total: number;
}

export interface ConseilCatalogue {
    sheet: string;
    headers: (string | null)[];
    cols: number[];
    col_letters: string[];
    n_rows: number;
    n_cols: number;
}

export interface ConseilColonne {
    indicator_id: number;
    name: string;
    column: string;
    excel_simple_name: string;
    catalogue: ConseilCatalogue | null;
    plage: { col_numero: number; col_bloc: number; plage: string;
             row_min: number; row_max: number } | null;
    fiches: ConseilFiche[];
    n_fiches: number;
    n_regles: number;
    n_sans_regle: number;
    n_hors_catalogue: number;
    n_toujours_vraies: number;
    n_jamais_vraies: number;
    n_retenues: number;
    /**
     * `false` ⇒ les verdicts ont été calculés à la demande, faute d'analyse à
     * l'import. À dire : ils seront enregistrés au prochain import.
     */
    verdicts_enregistres: boolean;
}

export interface ConseilsResponse {
    kind_id: number;
    group_id?: number;
    bat_id: string | null;
    bat_id_pot: string | null;
    colonnes_de_conseil: ConseilColonne[];
    avertissements: string[];
}

// ---------------------------------------------------------------------------
// Rédaction d'une règle — `/v1/conseilchamps`, `…compiler`, `…lire`, `…publier`
//
// Source : `backend/pyabcd/api/v1/Excel/conseil_regles.py` et
// `endpoints/calculations/calculation_conseil_regle.py`.
//
// **Le vocabulaire est délibérément pauvre** : deux modes, deux opérateurs,
// pas de parenthèses, pas de OU dans un ET. Une règle qui ne tient pas dans
// cette forme n'est pas écrite ici, elle est écrite dans le classeur. C'est la
// limite qui rend l'outil tenable, et l'écran doit la dire au lieu de la
// laisser découvrir.
// ---------------------------------------------------------------------------

export type ConseilRegleMode = 'au_moins_une' | 'toutes';
export type ConseilRegleOperateur = 'est' | 'nest_pas';

/** Une ligne du tableau de règle. Jamais une expression. */
export interface ConseilRegleLigne {
    champ_ref: string;
    operateur: ConseilRegleOperateur;
    valeur: string;
    /** Rempli par le serveur en retour, pour l'affichage. */
    champ_nom?: string | null;
    operateur_libelle?: string;
    consolide?: boolean;
}

/**
 * Un champ citable dans une règle.
 *
 * **Volontairement distinct de `ConseilChamp`**, qui décrit un champ *vu depuis
 * une condition déjà écrite. Les deux ne portent pas le même contrat sur `nom` :
 * `inputs.name` peut être nul en base, donc `ConseilChamp.nom` est
 * `string | null` ; `champs_disponibles` écarte en revanche les lignes sans
 * nom, donc ici `nom` est toujours une chaîne. Les fusionner sous un seul nom
 * obligerait à mentir dans un sens ou dans l'autre — et TypeScript refuse la
 * fusion d'interfaces aux propriétés divergentes (TS2717).
 */
export interface ConseilChampRegle {
    input_ref: string;
    consolidation_ref: string | null;
    /** La référence que la formule citera. */
    ref: string;
    nom: string;
    column: string;
    type: string | null;
    /** `null` ⇒ domaine non déclaré : la valeur ne pourra pas être vérifiée. */
    domaine: string[] | null;
    /**
     * `true` ⇒ le champ lu est la valeur **consolidée**. L'écran doit le dire :
     * « la saisie brute n'est pas lue ».
     */
    consolide: boolean;
    aide: string | null;
    /** Une valeur réécrite ne peut pas servir de condition. */
    reecritures: { de: string; vers: string }[];
    repli: string | null;
}

export interface ConseilChampsResponse {
    kind_id: number;
    champs: ConseilChampRegle[];
    modes: { code: ConseilRegleMode; libelle: string }[];
    operateurs: { code: ConseilRegleOperateur; libelle: string }[];
    /** Trois phrases à afficher au rédacteur, avec leur conséquence. */
    regles_a_afficher: string[];
}

/** Un refus ou un avertissement de compilation, avec sa conséquence. */
export interface ConseilRegleConstat {
    code: string;
    titre: string;
    consequence: string;
    geste: string;
    /** L'index de la ligne fautive, quand le constat en désigne une. */
    ligne?: number;
}

export interface ConseilRegleCompilee {
    refus: ConseilRegleConstat[];
    avertissements: ConseilRegleConstat[];
    mode: ConseilRegleMode | null;
    mode_libelle: string | null;
    lignes: ConseilRegleLigne[];
    seuil: number | null;
    /** La formule produite, **en lecture seule** : c'est l'exemple qui enseigne. */
    formule_excel: string | null;
    formule_condition_excel: string | null;
    /** La même règle dans la convention « numéros » (sans HTML). */
    formule_numeros_excel: string | null;
    verdict: VerdictCondition | null;
    raison: string | null;
    /** `false` ⇒ le verdict n'est pas démontré (domaine non déclaré). */
    exact: boolean;
    borne_min: number | null;
    borne_max: number | null;
    /** La cellule de condition existante, ou `null` si la fiche n'en a pas. */
    cellule_existante: string | null;
    /** `false` ⇒ bouton « Publier » désactivé, avec la raison affichée. */
    publiable: boolean;
}

export interface ConseilRegleRevision {
    id: number;
    kind_id: number | null;
    cible: string;
    reference: string | null;
    auteur: string | null;
    motif: string;
    avant: string | null;
    apres: string | null;
    ecrit_le: string | null;
}

export interface ConseilRegleLue {
    cellule: string;
    /** `null` ⇒ forme hors vocabulaire : lecture seule, avec `raison`. */
    lignes: ConseilRegleLigne[] | null;
    mode: ConseilRegleMode | null;
    mode_libelle?: string | null;
    raison: string | null;
    verdict?: VerdictCondition;
    verdict_raison?: string | null;
    revisions: ConseilRegleRevision[];
}

export interface ConseilReglePubliee {
    publie: boolean;
    cellule: string;
    numero: string;
    formule_excel: string | null;
    verdict: VerdictCondition | null;
    avertissements: ConseilRegleConstat[];
    /** À afficher après chaque publication : un réimport efface cette règle. */
    avertissement_reimport: string;
    effet_non_calcule: string;
}
