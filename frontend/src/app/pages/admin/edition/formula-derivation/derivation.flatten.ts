/**
 * La linéarisation de l'arbre de formule en lignes de table (lot 2).
 *
 * Fonction pure, sans Angular, sans HTTP, sans état : `aplatirDerivation()`
 * prend la réponse du backend et rend des lignes ordonnées. C'est voulu — ce
 * fichier doit rester vérifiable à l'œil et testable sans harnais.
 *
 * Ce que fait le parcours, et pourquoi dans cet ordre
 * ---------------------------------------------------
 * Un parcours en profondeur **post-ordre** : une grandeur n'est émise qu'après
 * toutes celles qu'elle consomme. C'est exactement l'ordre topologique de
 * calcul demandé par le § 4.4, et il tombe gratuitement du post-ordre — les
 * champs de saisie, qui ne dépendent de rien, sortent donc en tête.
 *
 * Trois pièges tenus explicitement :
 *
 * 1. **La troncature frappe en amont, côté serveur.** Aplatir ne la lève pas :
 *    le parcours visite les mêmes nœuds. Ce qui disparaît est le coût DOM, pas
 *    le coût de l'arbre. Les nœuds `truncated` et `cycle_ref` rencontrés sont
 *    donc remontés ligne par ligne, et l'écran doit les dire.
 * 2. **`repeat_ref` n'est pas `cycle_ref`.** Le premier dit « déjà détaillée
 *    plus haut » et se résout dans `defs` comme un `ref` ; le second dit « la
 *    cellule s'appelle elle-même ». Les confondre ferait disparaître des
 *    lignes ou boucler le parcours.
 * 3. **Une `concat_list` de 66 éléments n'est pas rendue en entier**, mais ses
 *    66 éléments sont tout de même parcourus : les lignes qu'ils citent
 *    doivent exister même si leur texte n'est pas affiché. Le nombre
 *    d'éléments non rendus est écrit en clair — une absence silencieuse est un
 *    mensonge.
 */

import {
    ConcatListNode,
    ConsolidationCas,
    ConsolidationNode,
    FormulaDef,
    FormulaNode,
    FormulaTreeResponse,
    FunctionNode,
    InputRefNode,
} from '../formula-viewer/formula-node.model';
import {
    DerivationAplatie,
    DerivationConsolidation,
    DerivationGenre,
    DerivationRow,
    ExpressionSegment,
    FonctionMarque,
    TableMarque,
} from './derivation-row.model';

// ---------------------------------------------------------------------------
// Le pseudo-code français
// ---------------------------------------------------------------------------
// Volontairement une table locale, et non un emprunt au visualiseur d'arbre :
// ce dernier est repris par un autre chantier, et une dépendance croisée entre
// deux écrans ferait porter à celui-ci les conséquences d'une refonte de
// l'autre. Les deux tables disent la même chose ; si elles divergent un jour,
// c'est une seule table partagée qu'il faudra extraire, pas un patch ici.

const OPERATEURS_INFIXES: Record<string, string> = {
    '+': '+',
    '-': '−',
    '*': '×',
    '/': '÷',
    '&': '&',
    '=': '=',
    '==': '=',
    '<': '<',
    '>': '>',
    '<=': '≤',
    '>=': '≥',
    '<>': '≠',
};

const NOMS_FRANCAIS: Record<string, string> = {
    SUM: 'SOMME',
    AND: 'ET',
    OR: 'OU',
    MAX: 'MAX',
    MIN: 'MIN',
    MEAN: 'MOYENNE',
    AVERAGE: 'MOYENNE',
    INT: 'ENT',
    SQRT: 'RACINE',
    POWER: 'PUISSANCE',
    ROUND: 'ARRONDI',
    CEILING: 'PLAFOND',
    FLOOR: 'PLANCHER',
    VLOOKUP: 'RECHERCHEV',
    HLOOKUP: 'RECHERCHEH',
    XLOOKUP: 'RECHERCHEX',
    CONCAT: 'CONCAT',
    CONCATENATE: 'CONCAT',
    COUNTIF: 'NB.SI',
    SUMIF: 'SOMME.SI',
};

/** Au-delà, une `concat_list` n'est plus rendue élément par élément. */
const MAX_ELEMENTS_CONCAT = 4;

// ---------------------------------------------------------------------------
// Les structures de travail du parcours
// ---------------------------------------------------------------------------

/** Ce qu'une ligne accumule pendant que son expression s'écrit. */
interface Collecteur {
    segments: ExpressionSegment[];
    fonctions: FonctionMarque[];
    tables: TableMarque[];
    dependances: string[];
    tronquee: boolean;
    cycle: boolean;
    non_resolu: boolean;
    definition_absente: boolean;
}

interface Contexte {
    defs: Record<string, FormulaDef>;
    lignes: Map<string, DerivationRow>;
    /** L'ordre d'émission : c'est lui qui devient la numérotation `§`. */
    ordre: string[];
    /** Les grandeurs dont l'expression est en cours d'écriture : garde-boucle. */
    enCours: Set<string>;
    cycles: Set<string>;
}

function nouveauCollecteur(): Collecteur {
    return {
        segments: [],
        fonctions: [],
        tables: [],
        dependances: [],
        tronquee: false,
        cycle: false,
        non_resolu: false,
        definition_absente: false,
    };
}

function texte(col: Collecteur, valeur: string): void {
    col.segments.push({ kind: 'texte', texte: valeur });
}

function renvoi(col: Collecteur, nom: string, libelle: string): void {
    col.segments.push({ kind: 'renvoi', excel_simple_name: nom, libelle });
    if (!col.dependances.includes(nom)) {
        col.dependances.push(nom);
    }
}

/**
 * Parcourt un nœud pour ses **dépendances seulement**, sans écrire un
 * caractère d'expression.
 *
 * Sert aux morceaux qu'on résume en français — la condition « saisie vide »
 * d'un cas de repli, la queue d'une longue concaténation. Les tableaux étant
 * partagés par référence, les fonctions, les tables et les dépendances
 * rencontrées atterrissent bien dans le collecteur d'origine ; seuls les
 * segments sont jetés.
 */
function parcoursMuet(node: FormulaNode, col: Collecteur, ctx: Contexte): void {
    const muet: Collecteur = { ...col, segments: [] };
    ecrireNoeud(node, muet, ctx, 1);
    col.tronquee = col.tronquee || muet.tronquee;
    col.cycle = col.cycle || muet.cycle;
    col.non_resolu = col.non_resolu || muet.non_resolu;
    col.definition_absente = col.definition_absente || muet.definition_absente;
}

// ---------------------------------------------------------------------------
// Le formatage des littéraux
// ---------------------------------------------------------------------------

function formatNombre(n: number): string {
    if (!isFinite(n)) {
        return String(n);
    }
    return n.toLocaleString('fr-FR', { maximumFractionDigits: 6 });
}

/**
 * Un littéral, tel qu'il se lit.
 *
 * La chaîne vide est rendue par des guillemets vides et non par rien : c'est
 * elle qui porte le test « saisie vide » de toutes les consolidations, et la
 * faire disparaître rendrait ces règles incompréhensibles.
 */
export function formatConstante(valeur: string | number | boolean | null): string {
    if (valeur === null) {
        return 'rien';
    }
    if (typeof valeur === 'boolean') {
        return valeur ? 'VRAI' : 'FAUX';
    }
    if (typeof valeur === 'number') {
        return formatNombre(valeur);
    }
    if (valeur === '') {
        return '«  »';
    }
    return '« ' + valeur + ' »';
}

/** Le nom lisible d'une fonction, ou son nom brut si rien ne le traduit. */
export function nomFonction(nom: string): string {
    const fn = (nom || '').toUpperCase();
    return fn in NOMS_FRANCAIS ? NOMS_FRANCAIS[fn] : fn;
}

// ---------------------------------------------------------------------------
// L'écriture d'une expression
// ---------------------------------------------------------------------------

function ecrireFonction(node: FunctionNode, col: Collecteur, ctx: Contexte,
                        profondeur: number): void {
    col.fonctions.push({
        nom: node.function_name,
        evaluable: node.evaluable,
        moteur: node.moteur,
    });
    const fn = (node.function_name || '').toUpperCase();
    const args = node.arguments || [];

    if (fn === 'IF') {
        texte(col, 'SI ');
        if (args.length > 0) {
            ecrireNoeud(args[0], col, ctx, profondeur + 1);
        }
        texte(col, ' ALORS ');
        if (args.length > 1) {
            ecrireNoeud(args[1], col, ctx, profondeur + 1);
        }
        if (args.length > 2) {
            texte(col, ' SINON ');
            ecrireNoeud(args[2], col, ctx, profondeur + 1);
        }
        return;
    }
    if (fn === 'NOT') {
        texte(col, 'NON ');
        if (args.length > 0) {
            ecrireNoeud(args[0], col, ctx, profondeur + 1);
        }
        return;
    }
    if (fn === 'NEG') {
        texte(col, '−');
        if (args.length > 0) {
            ecrireNoeud(args[0], col, ctx, profondeur + 1);
        }
        return;
    }
    if (fn in OPERATEURS_INFIXES) {
        // Parenthèses seulement à l'intérieur d'une autre expression : au
        // premier niveau elles n'apprennent rien et alourdissent la colonne.
        const parentheses = profondeur > 0 && args.length > 1;
        if (parentheses) {
            texte(col, '(');
        }
        args.forEach((arg, i) => {
            if (i > 0) {
                texte(col, ' ' + OPERATEURS_INFIXES[fn] + ' ');
            }
            ecrireNoeud(arg, col, ctx, profondeur + 1);
        });
        if (parentheses) {
            texte(col, ')');
        }
        return;
    }
    texte(col, nomFonction(fn) + '(');
    args.forEach((arg, i) => {
        if (i > 0) {
            texte(col, ' ; ');
        }
        ecrireNoeud(arg, col, ctx, profondeur + 1);
    });
    texte(col, ')');
}

function ecrireConcat(node: ConcatListNode, col: Collecteur, ctx: Contexte,
                      profondeur: number): void {
    const items = node.items || [];
    const rendus = Math.min(items.length, MAX_ELEMENTS_CONCAT);
    for (let i = 0; i < rendus; i++) {
        if (i > 0) {
            texte(col, ' & ');
        }
        ecrireNoeud(items[i], col, ctx, profondeur + 1);
    }
    // Le reste est parcouru sans être rendu : les lignes qu'il cite doivent
    // exister, et le compte de ce qui n'est pas montré doit être écrit.
    if (items.length > rendus) {
        for (let i = rendus; i < items.length; i++) {
            parcoursMuet(items[i], col, ctx);
        }
        texte(col, ' & … (' + (items.length - rendus)
            + ' autres éléments concaténés, non montrés ici)');
    }
}

function ecrireNoeud(node: FormulaNode, col: Collecteur, ctx: Contexte,
                     profondeur: number): void {
    switch (node.node_type) {
        case 'constant':
            texte(col, formatConstante(node.value));
            return;
        case 'function':
            ecrireFonction(node, col, ctx, profondeur);
            return;
        case 'concat_list':
            ecrireConcat(node, col, ctx, profondeur);
            return;
        case 'range':
            // Une plage n'affiche jamais son contenu (D8) : elle se nomme.
            col.tables.push({
                catalog: node.catalog,
                n_rows: node.n_rows,
                n_cols: node.n_cols,
            });
            texte(col, 'table ' + node.catalog
                + ' (' + node.n_rows + '×' + node.n_cols + ')');
            return;
        case 'input': {
            assurerLigneInput(node, ctx, col);
            renvoi(col, node.excel_simple_name, node.name ?? node.excel_simple_name);
            return;
        }
        case 'consolidation': {
            assurerLigneConsolidation(node, ctx, col);
            renvoi(col, node.excel_simple_name,
                node.input_name ?? node.excel_simple_name);
            return;
        }
        case 'ref':
        case 'repeat_ref': {
            assurerLigneRenvoi(node.excel_simple_name, node.ref_type, node.name,
                node.column, ctx, col);
            renvoi(col, node.excel_simple_name, node.name ?? node.excel_simple_name);
            return;
        }
        case 'cycle_ref':
            col.cycle = true;
            ctx.cycles.add(node.excel_simple_name);
            texte(col, 'boucle sur ' + (node.name ?? node.excel_simple_name));
            return;
        case 'unresolved_ref':
            col.non_resolu = true;
            texte(col, 'cellule non résolue (' + node.excel_simple_name + ')');
            return;
        case 'truncated':
            col.tronquee = true;
            texte(col, '… tronqué par le serveur'
                + (node.excel_simple_name ? ' à ' + node.excel_simple_name : ''));
            return;
    }
}

// ---------------------------------------------------------------------------
// La création des lignes
// ---------------------------------------------------------------------------

interface MetaLigne {
    genre: DerivationGenre;
    libelle: string;
    nom_backend: string | null;
    column: string | null;
    sheet: string | null;
    ligne_excel: number | null;
    colonne_excel: number | null;
    aide: string | null;
    type_champ: string | null;
    valeurs_possibles: string | null;
    consolidation: DerivationConsolidation | null;
    constante: boolean;
}

function metaVide(genre: DerivationGenre, libelle: string): MetaLigne {
    return {
        genre,
        libelle,
        nom_backend: null,
        column: null,
        sheet: null,
        ligne_excel: null,
        colonne_excel: null,
        aide: null,
        type_champ: null,
        valeurs_possibles: null,
        consolidation: null,
        constante: false,
    };
}

/**
 * Construit une ligne, après avoir construit tout ce dont elle dépend.
 *
 * L'inscription dans `ordre` a lieu **à la fin**, une fois l'expression
 * écrite : c'est ce décalage, et lui seul, qui produit l'ordre topologique.
 */
function construireLigne(nom: string, meta: MetaLigne, formule: FormulaNode | null,
                         ctx: Contexte): DerivationRow {
    ctx.enCours.add(nom);
    const col = nouveauCollecteur();
    if (formule) {
        ecrireNoeud(formule, col, ctx, 0);
    }
    ctx.enCours.delete(nom);

    const ligne: DerivationRow = {
        excel_simple_name: nom,
        ordinal: 0,
        genre: meta.genre,
        est_racine: false,
        libelle: meta.libelle,
        nom_backend: meta.nom_backend,
        column: meta.column,
        sheet: meta.sheet,
        ligne_excel: meta.ligne_excel,
        colonne_excel: meta.colonne_excel,
        expression: col.segments,
        dependances: col.dependances,
        consommateurs: [],
        fonctions: col.fonctions,
        tables: col.tables,
        aide: meta.aide,
        type_champ: meta.type_champ,
        valeurs_possibles: meta.valeurs_possibles,
        consolidation: meta.consolidation,
        constante: meta.constante,
        tronquee: col.tronquee,
        cycle: col.cycle,
        non_resolu: col.non_resolu,
        definition_absente: col.definition_absente,
    };
    ctx.lignes.set(nom, ligne);
    ctx.ordre.push(nom);
    return ligne;
}

/** `true` si le nom est déjà traité ou en cours (et marque alors la boucle). */
function dejaVu(nom: string, ctx: Contexte, appelant: Collecteur): boolean {
    if (ctx.lignes.has(nom)) {
        return true;
    }
    if (ctx.enCours.has(nom)) {
        // La grandeur s'appelle elle-même, directement ou par un détour : on
        // ne redescend pas, et on le dit.
        appelant.cycle = true;
        ctx.cycles.add(nom);
        return true;
    }
    return false;
}

function assurerLigneInput(node: InputRefNode, ctx: Contexte, appelant: Collecteur): void {
    const nom = node.excel_simple_name;
    if (dejaVu(nom, ctx, appelant)) {
        return;
    }
    const meta = metaVide('input', node.name ?? nom);
    meta.nom_backend = node.name;
    meta.column = node.column;
    meta.sheet = node.sheet;
    meta.ligne_excel = node.row ?? null;
    meta.colonne_excel = node.col ?? null;
    meta.aide = node.help;
    meta.type_champ = node.type;
    meta.valeurs_possibles = node.possible_values;
    // Un champ de saisie est une feuille : il n'a pas d'expression propre.
    construireLigne(nom, meta, null, ctx);
}

/**
 * L'expression d'une cellule de consolidation : ses cas, en français.
 *
 * `cas === null` signifie **non reconnue** (D4), et c'est ce qui s'affiche —
 * suivi de la formule brute. Un échec de reconnaissance est affichable ; une
 * reconnaissance fausse ne l'est pas.
 */
function expressionConsolidation(cas: ConsolidationCas[] | null, n_regles: number,
                                 formule: FormulaNode | undefined,
                                 col: Collecteur, ctx: Contexte): void {
    if (cas === null) {
        texte(col, 'règle de consolidation non reconnue ('
            + n_regles + ' règle' + (n_regles > 1 ? 's' : '') + ')');
        if (formule) {
            texte(col, ' : ');
            ecrireNoeud(formule, col, ctx, 1);
        }
        return;
    }
    cas.forEach((c, i) => {
        if (i > 0) {
            texte(col, ' · ');
        }
        if (c.condition === null) {
            texte(col, 'sinon → ');
        } else if (c.genre === 'repli') {
            // La condition est « saisie vide » : la dire en français vaut
            // mieux que la rendre en pseudo-code, mais ses dépendances
            // comptent quand même.
            parcoursMuet(c.condition, col, ctx);
            texte(col, 'non saisi → ');
        } else if (c.genre === 'reecriture') {
            parcoursMuet(c.condition, col, ctx);
            texte(col, 'saisi ' + formatConstante(c.valeur_comparee) + ' → ');
        } else {
            texte(col, 'si ');
            ecrireNoeud(c.condition, col, ctx, 1);
            texte(col, ' → ');
        }
        ecrireNoeud(c.donne, col, ctx, 1);
    });
}

function assurerLigneConsolidation(node: ConsolidationNode, ctx: Contexte,
                                   appelant: Collecteur): void {
    const nom = node.excel_simple_name;
    if (dejaVu(nom, ctx, appelant)) {
        return;
    }
    const meta = metaVide('consolidation', node.input_name ?? nom);
    meta.nom_backend = node.input_name;
    meta.column = node.column;
    meta.sheet = node.sheet;
    meta.ligne_excel = node.row ?? null;
    meta.colonne_excel = node.col ?? null;
    meta.consolidation = {
        input_ref: node.input_ref,
        input_name: node.input_name,
        cas: node.cas,
        n_regles: node.n_regles,
        repli: node.repli,
        reecritures: node.reecritures || [],
    };

    // L'expression se compose ici, et non dans `construireLigne`, parce qu'une
    // consolidation n'a pas une formule mais une liste de cas.
    ctx.enCours.add(nom);
    const col = nouveauCollecteur();
    expressionConsolidation(node.cas, node.n_regles, node.formula, col, ctx);
    ctx.enCours.delete(nom);

    const ligne: DerivationRow = {
        excel_simple_name: nom,
        ordinal: 0,
        genre: 'consolidation',
        est_racine: false,
        libelle: meta.libelle,
        nom_backend: meta.nom_backend,
        column: meta.column,
        sheet: meta.sheet,
        ligne_excel: meta.ligne_excel,
        colonne_excel: meta.colonne_excel,
        expression: col.segments,
        dependances: col.dependances,
        consommateurs: [],
        fonctions: col.fonctions,
        tables: col.tables,
        aide: null,
        type_champ: null,
        valeurs_possibles: null,
        consolidation: meta.consolidation,
        constante: false,
        tronquee: col.tronquee,
        cycle: col.cycle,
        non_resolu: col.non_resolu,
        definition_absente: col.definition_absente,
    };
    ctx.lignes.set(nom, ligne);
    ctx.ordre.push(nom);
}

/** Un `ref` ou un `repeat_ref` : la définition se résout dans `defs`. */
function assurerLigneRenvoi(nom: string, ref_type: string, nomMetier: string | null,
                            column: string | null, ctx: Contexte,
                            appelant: Collecteur): void {
    if (dejaVu(nom, ctx, appelant)) {
        return;
    }
    const def: FormulaDef | undefined = ctx.defs[nom];

    if (!def) {
        // `defs` ne porte pas cette cellule. On ne fabrique pas sa formule :
        // on crée la ligne et on dit que la définition manque.
        const genre: DerivationGenre = ref_type === 'indicator' ? 'indicator'
            : ref_type === 'consolidation' ? 'consolidation' : 'data';
        const meta = metaVide(genre, nomMetier ?? nom);
        meta.nom_backend = nomMetier;
        meta.column = column;
        const ligne = construireLigne(nom, meta, null, ctx);
        ligne.definition_absente = true;
        ligne.expression.push({
            kind: 'texte',
            texte: 'définition non fournie par le serveur',
        });
        return;
    }

    if (def.node_type === 'consolidation') {
        assurerLigneConsolidation(def, ctx, appelant);
        return;
    }

    const meta = metaVide(def.node_type, def.name ?? nom);
    meta.nom_backend = def.name;
    meta.column = def.column ?? column;
    meta.sheet = def.sheet ?? null;
    meta.ligne_excel = def.row ?? null;
    meta.colonne_excel = def.col ?? null;
    meta.constante = def.formula.node_type === 'constant';
    construireLigne(nom, meta, def.formula, ctx);
}

// ---------------------------------------------------------------------------
// L'entrée publique
// ---------------------------------------------------------------------------

/**
 * Linéarise `root` + `defs` en lignes ordonnées par ordre de calcul.
 *
 * La ligne de l'indicateur demandé ferme la liste : elle consomme tout ce qui
 * précède, donc le post-ordre l'y place naturellement.
 */
export function aplatirDerivation(reponse: FormulaTreeResponse): DerivationAplatie {
    const ctx: Contexte = {
        defs: reponse.defs ?? {},
        lignes: new Map<string, DerivationRow>(),
        ordre: [],
        enCours: new Set<string>(),
        cycles: new Set<string>(reponse.cycles ?? []),
    };

    const racine = reponse.excel_simple_name;
    const meta = metaVide('indicator', reponse.name ?? racine);
    meta.nom_backend = reponse.name;
    meta.column = reponse.column;
    meta.constante = reponse.root ? reponse.root.node_type === 'constant' : false;

    // Le nom de la racine est réservé pendant tout le parcours : un renvoi qui
    // y reviendrait est une boucle, et non une ligne de plus.
    const ligneRacine = construireLigne(racine, meta, reponse.root ?? null, ctx);
    ligneRacine.est_racine = true;

    const lignes = ctx.ordre.map(nom => ctx.lignes.get(nom)!);

    // La numérotation `§` : un ordinal de rendu, calculé ici, jamais persisté.
    const ordinalParNom: Record<string, number> = {};
    lignes.forEach((ligne, index) => {
        ligne.ordinal = index + 1;
        ordinalParNom[ligne.excel_simple_name] = ligne.ordinal;
    });

    // Les consommateurs en aval, pour le « Utilisée par § … » du tiroir.
    lignes.forEach(ligne => {
        ligne.dependances.forEach(nom => {
            const amont = ctx.lignes.get(nom);
            if (amont && !amont.consommateurs.includes(ligne.excel_simple_name)) {
                amont.consommateurs.push(ligne.excel_simple_name);
            }
        });
    });

    const colonnes: string[] = [];
    lignes.forEach(ligne => {
        if (ligne.column && !colonnes.includes(ligne.column)) {
            colonnes.push(ligne.column);
        }
    });

    return {
        lignes,
        ordinalParNom,
        colonnes,
        cycles: Array.from(ctx.cycles),
    };
}
