/**
 * Le modèle de ligne aplatie de la table de dérivation (lot 2, § 4.4 mode A).
 *
 * Une ligne = **une grandeur nommée** : un champ de saisie (`input`), une
 * cellule de consolidation, une étape de calcul (`data`), un indicateur. Les
 * nœuds `function`, `constant`, `concat_list` et `range` ne sont pas des
 * lignes : ils composent l'**expression** affichée dans la colonne « Ce qui
 * est calculé ».
 *
 * Deux principes que ce modèle encode, et qu'il ne faut pas défaire :
 *
 * 1. **`ordinal` est un ordinal de rendu, jamais une identité** (D9). Il est
 *    calculé ici, à l'ouverture de l'écran, par ordre topologique de calcul.
 *    Il ne se stocke pas, ne survit pas à un import, n'apparaît dans aucune
 *    URL partageable. L'ancre durable est `excel_simple_name`.
 * 2. **Une expression ne contient pas de `§n` en dur.** Elle est une suite de
 *    segments, dont les renvois désignent une grandeur par son
 *    `excel_simple_name` ; le `§n` n'est résolu qu'au rendu. Écrire « §5 »
 *    dans une chaîne reviendrait à persister l'ordinal dans la donnée.
 */

import { ConsolidationCas, Moteur } from '../formula-viewer/formula-node.model';

/** Ce qu'est la grandeur dans la méthode, indépendamment de toute valeur. */
export type DerivationGenre = 'input' | 'consolidation' | 'data' | 'indicator';

/**
 * Un morceau d'expression. `renvoi` désigne une autre ligne par son ancre
 * durable ; c'est le rendu qui le remplace par « §n ».
 */
export type ExpressionSegment =
    | { kind: 'texte'; texte: string }
    | { kind: 'renvoi'; excel_simple_name: string; libelle: string };

/** Une fonction rencontrée dans l'expression d'une ligne (axe 3 du § 4.3). */
export interface FonctionMarque {
    /** Le nom tel que le backend le rend (anglais, cf. ExcelParser). */
    nom: string;
    evaluable: boolean;
    moteur: Moteur;
}

/** Une plage citée par l'expression. Son contenu n'est jamais déplié (D8). */
export interface TableMarque {
    catalog: string;
    n_rows: number;
    n_cols: number;
}

/** Ce que la cellule de consolidation interpose entre une saisie et le calcul. */
export interface DerivationConsolidation {
    input_ref: string | null;
    input_name: string | null;
    /** `null` ⇒ règle **non reconnue** : à afficher ainsi, jamais à deviner. */
    cas: ConsolidationCas[] | null;
    n_regles: number;
    repli: string | null;
    reecritures: { de: string; vers: string }[];
}

/** Un consommateur en aval, tel que le tiroir le liste (« Utilisée par § … »). */
export interface ConsommateurAval {
    ordinal: number;
    libelle: string;
    excel_simple_name: string;
}

export interface DerivationRow {
    /** L'ancre durable, et la clé de toutes les jointures internes. */
    excel_simple_name: string;
    /** Ordinal de rendu, 1..n, par ordre topologique de calcul. Non persisté. */
    ordinal: number;
    genre: DerivationGenre;
    /** La ligne de l'indicateur demandé : elle ferme la table. */
    est_racine: boolean;
    /** Ce qu'on lit à l'écran : le nom métier, à défaut le nom technique. */
    libelle: string;
    /** Le nom métier seul, `null` quand la cellule n'en porte pas. */
    nom_backend: string | null;
    /** Clé de jointure vers les valeurs, les erreurs, la provenance, le masquage. */
    column: string | null;
    sheet: string | null;
    ligne_excel: number | null;
    colonne_excel: number | null;
    /** L'expression, en pseudo-code français. Vide pour un champ de saisie. */
    expression: ExpressionSegment[];
    /** Les grandeurs nommées que cette ligne consomme, dédoublonnées. */
    dependances: string[];
    /** Les grandeurs nommées qui consomment cette ligne, dédoublonnées. */
    consommateurs: string[];
    fonctions: FonctionMarque[];
    tables: TableMarque[];
    /** Le texte d'aide du champ : c'est là, ou dans le nom, que vit l'unité. */
    aide: string | null;
    type_champ: string | null;
    valeurs_possibles: string | null;
    consolidation: DerivationConsolidation | null;
    /** La formule propre de la ligne est une constante : pas de pastille (§ 4.3). */
    constante: boolean;
    /** Un nœud `truncated` a été rencontré : l'arbre est incomplet ici. */
    tronquee: boolean;
    /** Une boucle a été rencontrée. À ne pas confondre avec une répétition. */
    cycle: boolean;
    /** Une cellule citée et jamais résolue à l'import. Ne devrait pas arriver. */
    non_resolu: boolean;
    /** Un renvoi dont `defs` ne porte pas la définition : à dire, pas à combler. */
    definition_absente: boolean;
}

/** Le résultat de la linéarisation. */
export interface DerivationAplatie {
    /** Les lignes, dans l'ordre de calcul. L'indicateur demandé ferme la liste. */
    lignes: DerivationRow[];
    /** `excel_simple_name` → ordinal de rendu, pour résoudre les renvois. */
    ordinalParNom: Record<string, number>;
    /** Les `column` non nuls, dédoublonnés : l'argument `refs` des valeurs. */
    colonnes: string[];
    /** Les noms où une boucle a été rencontrée. */
    cycles: string[];
}
