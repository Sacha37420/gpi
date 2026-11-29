/**
 * Ce que l'arbre partage, et ce qu'il sait dire d'une valeur.
 *
 * Trois responsabilités, et pas une de plus :
 *
 * 1. **Le contexte** passé de nœud en nœud : les définitions à résoudre
 *    (`defs`), les valeurs du bâtiment choisi indexées par colonne, et le
 *    mode d'affichage. Un seul objet, parce qu'un arbre récursif qui prend
 *    cinq entrées les recopie à chaque niveau.
 * 2. **La liste des colonnes** citées par un arbre : c'est exactement
 *    l'argument `refs` de `POST /v1/calculationformulavalues`. Jamais
 *    recalculée depuis un nom — `column` est produit par le `simplify()` du
 *    backend, et une seconde implémentation de la réduction de nom est la
 *    cause même des collisions silencieuses entre méthodes.
 * 3. **Le verdict d'une condition**, avec ses deux opérandes valorisés.
 *
 * Ce que ce fichier ne fait **pas**, et ne doit pas faire : évaluer une
 * formule. Il ne compare que ce que le serveur a déjà résolu. Une comparaison
 * dont un opérande est une expression, une valeur absente ou une valeur
 * masquée rend « indéterminé » **et dit pourquoi** — un verdict inventé
 * marquerait la mauvaise branche, ce qui est pire que pas de marque du tout.
 */

import { Absence, FormulaDef, FormulaNode, FormulaValue } from './formula-node.model';

/** Les valeurs d'un bâtiment, indexées par nom de colonne (`FormulaValue.ref`). */
export type ValeursParColonne = Record<string, FormulaValue>;

/** Ce que tous les nœuds de l'arbre partagent. */
export interface FormulaViewContext {
    /** Les cellules nommées, développées une seule fois par le serveur. */
    defs: Record<string, FormulaDef>;
    /** Vide en mode structure. */
    valeurs: ValeursParColonne;
    /**
     * `true` ⇒ mode « chemin pris » : des valeurs sont disponibles, la branche
     * prise peut être marquée. `false` ⇒ mode structure, et l'écran le dit.
     */
    chemin: boolean;
}

// ---------------------------------------------------------------------------
// Les colonnes citées par un arbre
// ---------------------------------------------------------------------------

/** La clé de jointure d'un nœud vers les valeurs, ou `null`. */
export function colonneDuNoeud(node: FormulaNode | null | undefined): string | null {
    if (!node) {
        return null;
    }
    switch (node.node_type) {
        case 'input':
        case 'ref':
        case 'repeat_ref':
        case 'cycle_ref':
        case 'consolidation':
            return node.column ?? null;
        default:
            return null;
    }
}

/**
 * Les `column` non nuls de tout l'arbre, dédoublonnés et triés.
 *
 * Les définitions sont parcourues **à plat** : `defs` les porte déjà toutes,
 * et suivre les renvois ferait boucler sur un graphe en losange.
 */
export function colonnesDeLArbre(root: FormulaNode | null | undefined,
                                 defs: Record<string, FormulaDef> | null | undefined): string[] {
    const vues = new Set<string>();

    const parcourir = (node: FormulaNode | null | undefined): void => {
        if (!node) {
            return;
        }
        const colonne = colonneDuNoeud(node);
        if (colonne) {
            vues.add(colonne);
        }
        switch (node.node_type) {
            case 'function':
                node.arguments.forEach(parcourir);
                return;
            case 'concat_list':
                node.items.forEach(parcourir);
                return;
            case 'consolidation':
                (node.cas ?? []).forEach(cas => {
                    parcourir(cas.condition);
                    parcourir(cas.donne);
                });
                parcourir(node.formula);
                return;
            default:
                return;
        }
    };

    parcourir(root);
    const table = defs ?? {};
    for (const nom of Object.keys(table)) {
        const def = table[nom];
        if (!def) {
            continue;
        }
        if (def.node_type === 'consolidation') {
            parcourir(def);
            continue;
        }
        if (def.column) {
            vues.add(def.column);
        }
        parcourir(def.formula);
    }
    return Array.from(vues).sort();
}

// ---------------------------------------------------------------------------
// Dire une valeur
// ---------------------------------------------------------------------------

/**
 * Les quatre absences, en mots. Un vide typographique est interdit : le mot
 * **remplace** le nombre, et ces quatre-là ne disent pas la même chose.
 */
export const ABSENCE_MOT: Readonly<Record<Absence, string>> = Object.freeze({
    rien_saisi: 'rien saisi',
    rien: 'rien',
    rien_apres_repli: 'rien, après repli',
    jamais_calcule: 'jamais calculé',
});

/** La phrase qui accompagne chaque absence, pour l'écran. */
export const ABSENCE_PHRASE: Readonly<Record<Absence, string>> = Object.freeze({
    rien_saisi: 'Le parc n\'a rien déclaré ; un repli de la méthode a pris la main.',
    rien_apres_repli: 'Le parc n\'a rien déclaré, et le repli de la méthode est lui-même vide.',
    rien: 'Ni saisie, ni repli : le calcul n\'a vu aucune valeur.',
    jamais_calcule: 'Cette méthode n\'a jamais tourné pour ce bâtiment. '
        + 'Ce n\'est pas une erreur, et ce n\'est pas une absence de donnée.',
});

/** Le ton d'une pastille, exprimé par la classe du socle. */
export type TonBadge = '' | 'ui-badge--info' | 'ui-badge--success'
    | 'ui-badge--warn' | 'ui-badge--danger';

/**
 * L'axe 1 du § 4.3 : qui fournit le nombre.
 *
 * Chaque nature porte **un mot, une icône et un ton** — la couleur n'est que
 * le quatrième porteur, et l'écran doit rester lisible en niveaux de gris.
 */
export interface NatureValeur {
    mot: string;
    /** Une classe `pi pi-*`, jamais un emoji. */
    icone: string;
    ton: TonBadge;
    /** La phrase longue, affichée et non réservée à une infobulle. */
    phrase: string;
}

/** Ce que le calcul a vu, en toutes lettres. */
export function texteDeLaValeur(valeur: FormulaValue | null | undefined): string {
    if (!valeur) {
        return 'valeur non demandée';
    }
    if (valeur.masquage === 'cache') {
        return 'valeur masquée';
    }
    if (valeur.absence) {
        return ABSENCE_MOT[valeur.absence];
    }
    if (valeur.valeur_retenue === null) {
        return 'valeur inconnue';
    }
    if (valeur.valeur_retenue === '') {
        return 'vide';
    }
    return valeur.valeur_retenue;
}

/** La valeur est-elle établie — donc comparable, donc affirmable ? */
export function valeurEtablie(valeur: FormulaValue | null | undefined): boolean {
    return !!valeur
        && valeur.masquage !== 'cache'
        && !valeur.absence
        && valeur.valeur_retenue !== null;
}

export function natureDeLaValeur(valeur: FormulaValue | null | undefined): NatureValeur | null {
    if (!valeur) {
        return null;
    }
    if (valeur.masquage === 'cache') {
        return {
            mot: 'masquée', icone: 'pi pi-eye-slash', ton: '',
            phrase: 'Cette valeur est masquée par le réglage du groupe : '
                + 'elle n\'est pas rendue, et son absence ici n\'est pas une absence de donnée.',
        };
    }
    if (valeur.absence) {
        return {
            mot: ABSENCE_MOT[valeur.absence],
            icone: valeur.absence === 'jamais_calcule' ? 'pi pi-clock' : 'pi pi-ban',
            ton: valeur.absence === 'jamais_calcule' ? '' : 'ui-badge--warn',
            phrase: ABSENCE_PHRASE[valeur.absence],
        };
    }
    switch (valeur.retenue_de) {
        case 'saisie':
            return {
                mot: 'saisi', icone: 'pi pi-pencil', ton: 'ui-badge--info',
                phrase: 'Le parc a déclaré cette valeur, et c\'est elle que le calcul a vue.',
            };
        case 'repli':
            return {
                mot: 'repli', icone: 'pi pi-undo', ton: 'ui-badge--warn',
                phrase: 'La méthode a substitué cette valeur au silence du parc. '
                    + 'Saisir une valeur reprend la main.',
            };
        case 'reecriture':
            return {
                mot: 'réécrit', icone: 'pi pi-sync', ton: 'ui-badge--warn',
                phrase: 'La saisie a servi, traduite : le calcul n\'a pas vu le mot saisi.',
            };
        case 'indicateur':
            return {
                mot: 'calculé', icone: 'pi pi-calculator', ton: '',
                phrase: 'Valeur produite par le calcul de la méthode.',
            };
        case 'transversal':
            return {
                mot: 'projeté', icone: 'pi pi-share-alt', ton: 'ui-badge--info',
                phrase: 'Valeur projetée par un autre module que cette méthode.',
            };
        default:
            return {
                mot: 'rien', icone: 'pi pi-ban', ton: 'ui-badge--warn',
                phrase: 'Aucune valeur n\'a été retenue pour cette référence.',
            };
    }
}

/** L'axe 3 du § 4.3, pour la part que l'arbre connaît : l'état de calcul. */
export function etatDeCalcul(valeur: FormulaValue | null | undefined): NatureValeur | null {
    if (!valeur || !valeur.erreur) {
        return null;
    }
    switch (valeur.erreur) {
        case 'racine':
            return {
                mot: 'en erreur', icone: 'pi pi-times-circle', ton: 'ui-badge--danger',
                phrase: 'Le dernier calcul a échoué sur cette cellule.',
            };
        case 'propagee':
            return {
                mot: 'erreur en amont', icone: 'pi pi-exclamation-circle', ton: 'ui-badge--danger',
                phrase: 'Cette cellule échoue parce qu\'une cellule dont elle dépend échoue.',
            };
        default:
            return {
                mot: 'cause probable', icone: 'pi pi-exclamation-triangle', ton: 'ui-badge--warn',
                phrase: 'Cette valeur est l\'une des causes probables d\'un échec en aval.',
            };
    }
}

/** La valeur d'un nœud, par sa colonne. `null` hors mode « chemin pris ». */
export function valeurDuNoeud(node: FormulaNode | null | undefined,
                              ctx: FormulaViewContext | null | undefined): FormulaValue | null {
    if (!node || !ctx || !ctx.chemin) {
        return null;
    }
    const colonne = colonneDuNoeud(node);
    if (!colonne) {
        return null;
    }
    return ctx.valeurs[colonne] ?? null;
}

// ---------------------------------------------------------------------------
// Le verdict d'une condition
// ---------------------------------------------------------------------------

/** Un opérande, tel qu'il s'affiche et tel qu'il se compare. */
export interface OperandeValorise {
    /** Le nom métier de la grandeur, ou le littéral lui-même. */
    libelle: string;
    /** Ce que le calcul a vu, déjà mis en mots quand la valeur manque. */
    valeur: string;
    /** `false` ⇒ rien n'est affirmé à partir de cet opérande. */
    connue: boolean;
    /** Le texte comparable, `null` quand la valeur n'est pas établie. */
    brut: string | null;
}

export type EtatVerdict = 'vrai' | 'faux' | 'indetermine';

export interface VerdictCondition {
    etat: EtatVerdict;
    /** Le signe de la comparaison, quand c'en est une. */
    operateur: string | null;
    gauche: OperandeValorise | null;
    droite: OperandeValorise | null;
    /** Pourquoi le verdict n'est pas établi. Toujours affiché, jamais en infobulle. */
    raison: string | null;
}

/** Les comparaisons, et le signe sous lequel elles s'affichent. */
const COMPARAISONS: Readonly<Record<string, string>> = {
    '=': '=',
    '==': '=',
    '<>': '≠',
    '<': '<',
    '>': '>',
    '<=': '≤',
    '>=': '≥',
};

const VRAI_LITTERAL = new Set(['TRUE', 'VRAI']);
const FAUX_LITTERAL = new Set(['FALSE', 'FAUX', '']);

/** Un nombre, en acceptant la virgule décimale et les espaces de milliers. */
function nombreDe(texte: string): number | null {
    // `\s` couvre déjà l'espace insécable et l'espace fine insécable en
    // JavaScript : inutile de les écrire à la main, et dangereux de les coller
    // dans une classe de caractères où ils deviennent invisibles.
    const net = texte.replace(/\s/g, '').replace(',', '.');
    if (net === '') {
        return null;
    }
    const n = Number(net);
    return Number.isFinite(n) ? n : null;
}

function memeTexte(a: string, b: string): boolean {
    return a.trim().toLocaleUpperCase() === b.trim().toLocaleUpperCase();
}

function libelleDuNoeud(node: FormulaNode): string {
    switch (node.node_type) {
        case 'constant':
            return node.value === null ? 'rien' : `« ${String(node.value)} »`;
        case 'input':
            return node.name ?? node.excel_simple_name;
        case 'consolidation':
            return node.input_name ?? node.excel_simple_name;
        case 'ref':
        case 'repeat_ref':
        case 'cycle_ref':
            return node.name ?? node.excel_simple_name;
        case 'range':
            return `table ${node.catalog}`;
        case 'concat_list':
            return 'concaténation';
        case 'function':
            return 'expression';
        case 'unresolved_ref':
            return node.excel_simple_name;
        default:
            return 'expression';
    }
}

/** Un opérande valorisé, sans jamais évaluer quoi que ce soit. */
export function operandeDuNoeud(node: FormulaNode,
                                ctx: FormulaViewContext): OperandeValorise {
    const libelle = libelleDuNoeud(node);

    if (node.node_type === 'constant') {
        const brut = node.value === null ? null : String(node.value);
        return {
            libelle,
            valeur: brut === null ? 'rien' : (brut === '' ? 'vide' : brut),
            connue: brut !== null,
            brut,
        };
    }

    const colonne = colonneDuNoeud(node);
    if (colonne) {
        const valeur = ctx.valeurs[colonne] ?? null;
        return {
            libelle,
            valeur: texteDeLaValeur(valeur),
            connue: valeurEtablie(valeur),
            brut: valeurEtablie(valeur) ? (valeur as FormulaValue).valeur_retenue : null,
        };
    }

    return {
        libelle,
        valeur: 'non évaluée ici',
        connue: false,
        brut: null,
    };
}

function comparer(signe: string, gauche: OperandeValorise,
                  droite: OperandeValorise): EtatVerdict {
    if (!gauche.connue || !droite.connue || gauche.brut === null || droite.brut === null) {
        return 'indetermine';
    }
    const ng = nombreDe(gauche.brut);
    const nd = nombreDe(droite.brut);
    if (ng !== null && nd !== null) {
        switch (signe) {
            case '=': return ng === nd ? 'vrai' : 'faux';
            case '≠': return ng !== nd ? 'vrai' : 'faux';
            case '<': return ng < nd ? 'vrai' : 'faux';
            case '>': return ng > nd ? 'vrai' : 'faux';
            case '≤': return ng <= nd ? 'vrai' : 'faux';
            case '≥': return ng >= nd ? 'vrai' : 'faux';
            default: return 'indetermine';
        }
    }
    if (signe === '=') {
        return memeTexte(gauche.brut, droite.brut) ? 'vrai' : 'faux';
    }
    if (signe === '≠') {
        return memeTexte(gauche.brut, droite.brut) ? 'faux' : 'vrai';
    }
    return 'indetermine';
}

function etatBooleen(operande: OperandeValorise): EtatVerdict {
    if (!operande.connue || operande.brut === null) {
        return 'indetermine';
    }
    const net = operande.brut.trim().toLocaleUpperCase();
    if (VRAI_LITTERAL.has(net) || net === '1') {
        return 'vrai';
    }
    if (FAUX_LITTERAL.has(net) || net === '0') {
        return 'faux';
    }
    return 'indetermine';
}

const INDETERMINE_EXPRESSION =
    'Le verdict n\'est pas établi : cette condition n\'est pas une comparaison '
    + 'de deux valeurs déjà résolues. L\'arbre n\'évalue rien — aucune branche '
    + 'n\'est donc marquée.';

const INDETERMINE_VALEUR =
    'Le verdict n\'est pas établi : au moins un opérande est absent, masqué ou '
    + 'non demandé. Aucune branche n\'est marquée.';

const INDETERMINE_TYPES =
    'Le verdict n\'est pas établi : les deux opérandes ne sont pas des nombres, '
    + 'et cette comparaison n\'a pas de sens sur du texte.';

/**
 * Le verdict d'une condition, avec ses deux opérandes valorisés.
 *
 * Rend `null` hors du mode « chemin pris » : sans valeurs, il n'y a rien à
 * dire, et une condition sans verdict ne doit pas s'afficher comme
 * indéterminée — ce serait annoncer un échec là où rien n'a été demandé.
 */
export function verdictDeCondition(condition: FormulaNode | null | undefined,
                                   ctx: FormulaViewContext | null | undefined
                                  ): VerdictCondition | null {
    if (!condition || !ctx || !ctx.chemin) {
        return null;
    }

    const indetermine = (raison: string): VerdictCondition =>
        ({ etat: 'indetermine', operateur: null, gauche: null, droite: null, raison });

    if (condition.node_type === 'function') {
        const brut = (condition.function_name || '').trim();
        const nom = brut.toLocaleUpperCase();
        const signe = COMPARAISONS[brut] ?? COMPARAISONS[nom];

        if (signe && condition.arguments.length === 2) {
            const gauche = operandeDuNoeud(condition.arguments[0], ctx);
            const droite = operandeDuNoeud(condition.arguments[1], ctx);
            const etat = comparer(signe, gauche, droite);
            let raison: string | null = null;
            if (etat === 'indetermine') {
                raison = (!gauche.connue || !droite.connue)
                    ? INDETERMINE_VALEUR
                    : INDETERMINE_TYPES;
            }
            return { etat, operateur: signe, gauche, droite, raison };
        }

        if (nom === 'NOT' && condition.arguments.length >= 1) {
            const interne = verdictDeCondition(condition.arguments[0], ctx);
            if (!interne || interne.etat === 'indetermine') {
                return indetermine(interne?.raison ?? INDETERMINE_EXPRESSION);
            }
            return {
                etat: interne.etat === 'vrai' ? 'faux' : 'vrai',
                operateur: 'NON', gauche: interne.gauche, droite: interne.droite,
                raison: null,
            };
        }

        if ((nom === 'AND' || nom === 'OR') && condition.arguments.length > 0) {
            const etats = condition.arguments.map(arg => verdictDeCondition(arg, ctx));
            const decisif: EtatVerdict = nom === 'AND' ? 'faux' : 'vrai';
            const neutre: EtatVerdict = nom === 'AND' ? 'vrai' : 'faux';
            if (etats.some(v => v?.etat === decisif)) {
                return { etat: decisif, operateur: nom === 'AND' ? 'ET' : 'OU',
                         gauche: null, droite: null, raison: null };
            }
            if (etats.every(v => v?.etat === neutre)) {
                return { etat: neutre, operateur: nom === 'AND' ? 'ET' : 'OU',
                         gauche: null, droite: null, raison: null };
            }
            return indetermine(INDETERMINE_VALEUR);
        }

        return indetermine(INDETERMINE_EXPRESSION);
    }

    // Une référence ou un littéral employé seul comme condition.
    const operande = operandeDuNoeud(condition, ctx);
    const etat = etatBooleen(operande);
    return {
        etat,
        operateur: null,
        gauche: operande,
        droite: null,
        raison: etat === 'indetermine'
            ? (operande.connue ? INDETERMINE_EXPRESSION : INDETERMINE_VALEUR)
            : null,
    };
}

/** Le mot, l'icône et le ton d'un verdict. Jamais la couleur seule. */
export function motDuVerdict(etat: EtatVerdict): string {
    return etat === 'vrai' ? 'vrai' : (etat === 'faux' ? 'faux' : 'indéterminé');
}

export function iconeDuVerdict(etat: EtatVerdict): string {
    return etat === 'vrai' ? 'pi pi-check'
        : (etat === 'faux' ? 'pi pi-times' : 'pi pi-question-circle');
}

/**
 * Le ton d'un verdict.
 *
 * Volontairement **pas** la paire rouge/vert : « faux » n'est pas une erreur,
 * c'est une branche que le calcul n'a pas prise. Neutre contre succès, et le
 * mot porte le sens.
 */
export function tonDuVerdict(etat: EtatVerdict): TonBadge {
    return etat === 'vrai' ? 'ui-badge--success' : (etat === 'faux' ? '' : 'ui-badge--warn');
}

/** Le texte d'un opérande : le littéral une fois, la grandeur avec sa valeur. */
export function texteOperande(operande: OperandeValorise): string {
    return operande.libelle === operande.valeur
        ? operande.valeur
        : `${operande.libelle} = ${operande.valeur}`;
}
