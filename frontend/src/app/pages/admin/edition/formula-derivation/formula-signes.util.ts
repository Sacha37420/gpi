/**
 * La grammaire de signes du § 4.3 — trois axes orthogonaux.
 *
 * L'écran actuel mélange deux axes sur une seule pastille colorée : on ne peut
 * donc pas y lire « d'où vient le nombre » sans lire en même temps « est-il en
 * erreur ». Les trois axes sont ici séparés, et chaque signe est porté par
 * **un mot écrit, une icône, un ton** — la couleur n'est que le quatrième
 * porteur, et jamais le premier.
 *
 * - **Axe 1, nature** — qui fournit le nombre. Rendu en `.ui-badge`, dans la
 *   colonne « Nature ».
 * - **Axe 2, origine** — par quelle porte la valeur est entrée. Rendu en
 *   **suffixe de ligne**, jamais en badge, et composé par l'util partagé
 *   `shared/provenance` : il n'y a qu'une seule phrase d'origine dans
 *   l'application, et elle ne se réécrit pas ici.
 * - **Axe 3, état de calcul** — à droite de la valeur retenue.
 *
 * Garanties tenues par ce fichier, et à ne pas défaire
 * ----------------------------------------------------
 * 1. **Chaque signe porte un mot.** Une icône qui ne rendrait pas (nom de
 *    glyphe absent de la police) ne fait donc rien perdre.
 * 2. **Aucune paire de sens ne repose sur rouge/vert.** `repli` et `repli
 *    écarté` se distinguent par le mot et par la forme typographique (barré,
 *    en pointillés), pas par la teinte ; `réécrit` par la flèche.
 * 3. **Une absence ne laisse jamais une cellule vide** : le mot remplace le
 *    nombre, et les quatre absences ne disent pas la même chose.
 * 4. **Aucune infobulle ne porte d'information nécessaire** : ce fichier ne
 *    produit aucun texte destiné à un `title=`.
 * 5. **Aucune unité n'est fabriquée.** Le modèle n'en porte aucune (D12
 *    n'est pas tranchée) ; l'unité, quand elle existe, vit dans le texte
 *    d'aide ou dans le nom, et c'est ainsi qu'elle s'affiche.
 */

import {
    Absence,
    FormulaValue,
    ValueProvenanceBloc,
} from '../formula-viewer/formula-node.model';
import {
    DerivationGenre,
    FonctionMarque,
    TableMarque,
} from './derivation-row.model';
import {
    FiabiliteAffichage,
    fiabiliteAffichage,
    estSourcee,
    origineMot,
    provenanceAvertissements,
    provenanceCitation,
    provenanceNote,
} from '../../../../shared/provenance/provenance.util';

/** Le ton d'un signe. Quatrième porteur de sens, jamais le seul. */
export type Ton = 'neutre' | 'info' | 'success' | 'warn' | 'danger';

export interface Signe {
    /** Le mot écrit. C'est lui qui porte le sens. */
    mot: string;
    /** Classe PrimeIcons, toujours posée avec `aria-hidden="true"`. */
    icone: string;
    ton: Ton;
    /**
     * La classe de pastille complète, ou `''` quand le signe n'en porte pas —
     * une constante n'a pas de pastille (§ 4.3), et la légende de l'écran
     * actuel se trompe précisément là-dessus.
     */
    badge: string;
}

function signe(mot: string, icone: string, ton: Ton, avecBadge = true): Signe {
    return { mot, icone, ton, badge: avecBadge ? classeBadge(ton) : '' };
}

/** La classe de pastille du socle correspondant à un ton. */
export function classeBadge(ton: Ton): string {
    switch (ton) {
        case 'info':
            return 'ui-badge ui-badge--info';
        case 'success':
            return 'ui-badge ui-badge--success';
        case 'warn':
            return 'ui-badge ui-badge--warn';
        case 'danger':
            return 'ui-badge ui-badge--danger';
        case 'neutre':
            return 'ui-badge';
    }
}

/**
 * La classe de couleur de texte d'un ton.
 *
 * Les quatre classes sont définies dans la feuille de l'écran et n'utilisent
 * que des jetons `--app-*-text` : pour du texte, toujours la facette `-text`,
 * le ton plein ne contraste pas assez en petite taille.
 */
export function classeTon(ton: Ton): string {
    return 'sig-ton--' + ton;
}

// ---------------------------------------------------------------------------
// Axe 1 — la nature
// ---------------------------------------------------------------------------

/** `saisi` — le parc a déclaré cette valeur. */
export const NATURE_SAISI: Signe = signe('saisi', 'pi pi-pencil', 'info');
/** `repli` — la méthode a substitué quelque chose au silence du parc. */
export const NATURE_REPLI: Signe = signe('repli', 'pi pi-undo', 'warn');
/** `repli écarté` — un repli existait et n'a pas servi (à rendre barré). */
export const NATURE_REPLI_ECARTE: Signe =
    signe('repli écarté', 'pi pi-circle-off', 'neutre');
/** `réécrit` — la saisie a servi, traduite (à rendre avec une flèche). */
export const NATURE_REECRIT: Signe = signe('réécrit', 'pi pi-refresh', 'warn');
/** `calculé` — un indicateur de la méthode. */
export const NATURE_CALCULE: Signe = signe('calculé', 'pi pi-calculator', 'success');
/** `étape` — une cellule intermédiaire de la méthode. */
export const NATURE_ETAPE: Signe = signe('étape', 'pi pi-sitemap', 'neutre');
/** `projeté` — une valeur posée par un autre module (transversalité). */
export const NATURE_PROJETE: Signe = signe('projeté', 'pi pi-chart-line', 'info');
/** `rien` — ni saisie, ni repli : l'absence est une nature. */
export const NATURE_RIEN: Signe = signe('rien', 'pi pi-ban', 'neutre');
/** Une constante : un mot, pas de pastille. */
export const NATURE_CONSTANTE: Signe = signe('constante', '', 'neutre', false);
/** Un champ de saisie, vu de la structure seule : aucun bâtiment choisi. */
export const NATURE_CHAMP: Signe =
    signe('champ de saisie', 'pi pi-pencil', 'neutre');
/** Une cellule de consolidation, vue de la structure seule. */
export const NATURE_CONSOLIDATION: Signe =
    signe('consolidation', 'pi pi-undo', 'neutre');

/** `table (85×2)` — une plage nommée, dont le contenu n'est jamais déplié. */
export function signeTable(table: TableMarque): Signe {
    return signe(
        'table (' + table.n_rows + '×' + table.n_cols + ')',
        'pi pi-table',
        'neutre',
    );
}

/**
 * La nature **structurelle** : ce que la méthode dit de la grandeur, sans
 * aucune valeur de bâtiment.
 *
 * C'est l'état de l'écran avant qu'un bâtiment soit choisi. Il ne faut surtout
 * pas y afficher `saisi` : personne n'a encore rien saisi, et l'affirmer
 * serait exactement la confusion que ce lot existe pour lever.
 *
 * Les arguments sont scalaires et non une ligne de table : ce fichier sert
 * aussi le tiroir du lot 4, qui doit s'ouvrir depuis la fiche bâtiment sans
 * qu'on y fabrique une ligne de dérivation.
 */
export function natureStructurelle(genre: DerivationGenre, constante: boolean): Signe {
    if (constante) {
        return NATURE_CONSTANTE;
    }
    switch (genre) {
        case 'input':
            return NATURE_CHAMP;
        case 'consolidation':
            return NATURE_CONSOLIDATION;
        case 'data':
            return NATURE_ETAPE;
        case 'indicator':
            return NATURE_CALCULE;
    }
}

/**
 * La nature d'une valeur — axe 1.
 *
 * L'ordre des tests porte du sens et n'est pas arbitraire : `réécrit` l'emporte
 * sur `repli écarté`, parce qu'une valeur traduite est plus lourde de
 * conséquences qu'un repli qui n'a pas servi ; et `repli écarté` l'emporte sur
 * `saisi`, parce que l'existence d'un repli inutilisé est ce qu'un lecteur
 * n'aurait aucun moyen de deviner.
 */
export function signeNature(genre: DerivationGenre, constante: boolean,
                            valeur: FormulaValue | null): Signe {
    if (!valeur) {
        return natureStructurelle(genre, constante);
    }
    if (valeur.retenue_de === 'reecriture') {
        return NATURE_REECRIT;
    }
    if (valeur.retenue_de === 'repli') {
        return NATURE_REPLI;
    }
    if (valeur.repli_ecarte) {
        return NATURE_REPLI_ECARTE;
    }
    if (valeur.retenue_de === 'saisie') {
        return NATURE_SAISI;
    }
    if (valeur.retenue_de === 'transversal') {
        return NATURE_PROJETE;
    }
    if (valeur.retenue_de === 'indicateur') {
        return genre === 'data' ? NATURE_ETAPE : NATURE_CALCULE;
    }
    return NATURE_RIEN;
}

// ---------------------------------------------------------------------------
// Les quatre absences nommées (D6)
// ---------------------------------------------------------------------------

/**
 * Le mot qui **remplace** le nombre. Un vide typographique est interdit.
 *
 * `jamais calculé` n'est pas `rien` : le premier dit que la méthode n'a pas
 * tourné, le second qu'elle a tourné et n'a rien trouvé. C'est cette
 * distinction qui rend visible à l'œil la confusion entre un échec SQL et un
 * vide légitime.
 */
export function motAbsence(absence: Absence): string {
    switch (absence) {
        case 'rien_saisi':
            return 'rien saisi';
        case 'rien':
            return 'rien';
        case 'rien_apres_repli':
            return 'rien, après repli';
        case 'jamais_calcule':
            return 'jamais calculé';
    }
}

/** La valeur retenue, telle qu'elle s'affiche. `estMot` ⇒ ce n'est pas un nombre. */
export interface ValeurAffichee {
    texte: string;
    estMot: boolean;
}

/**
 * Ce qui s'écrit dans la colonne « Retenue », et **rien d'autre**.
 *
 * Cette colonne ne contient jamais la saisie, jamais le repli, jamais une
 * explication : c'est la mise en page qui éteint la confusion, pas la
 * discipline du lecteur.
 */
export function valeurRetenue(valeur: FormulaValue | null,
                              calculeGlobal: boolean): ValeurAffichee {
    if (!valeur) {
        // La ligne ne porte pas de colonne : il n'y avait rien à demander au
        // serveur. Le dire, plutôt que laisser croire à une absence de valeur.
        return { texte: 'non interrogée', estMot: true };
    }
    if (valeur.masquage === 'cache') {
        return { texte: 'masquée', estMot: true };
    }
    // La valeur existante passe AVANT `calcule: false`, et l'ordre compte :
    // une saisie du parc existe indépendamment de tout calcul. Afficher
    // « jamais calculé » par-dessus une saisie réelle reviendrait à effacer à
    // l'écran la seule donnée dont on est sûr.
    if (valeur.valeur_retenue !== null && valeur.valeur_retenue !== '') {
        return { texte: valeur.valeur_retenue, estMot: false };
    }
    if (!calculeGlobal) {
        return { texte: motAbsence('jamais_calcule'), estMot: true };
    }
    return { texte: motAbsence(valeur.absence ?? 'rien'), estMot: true };
}

// ---------------------------------------------------------------------------
// La colonne « Saisie / repli » — séparée de la colonne « Retenue »
// ---------------------------------------------------------------------------

/**
 * Ce que la cinquième colonne montre.
 *
 * Les deux formes typographiques imposées par D5 sont portées par deux
 * drapeaux, et non par du balisage décidé au gabarit :
 * - `repliBarre` ⇒ le repli s'affiche **barré, en pointillés** : il n'a pas
 *   servi ;
 * - `flecheVersRetenue` ⇒ la saisie s'affiche **non barrée, reliée par une
 *   flèche** à la valeur retenue : elle a servi, traduite.
 */
export interface SaisieRepli {
    /** La saisie du parc, telle quelle. */
    saisie: string | null;
    /** Le mot qui remplace une saisie absente. */
    saisieMot: string | null;
    /** La valeur de repli de la méthode, quand elle se nomme. */
    repli: string | null;
    /** Le repli n'a pas servi : barré, en pointillés. */
    repliBarre: boolean;
    /** La saisie a servi, traduite : reliée par une flèche. */
    flecheVersRetenue: boolean;
    /** La valeur vers laquelle la flèche pointe. */
    versRetenue: string | null;
    /** Rien à ajouter : la colonne affiche un tiret, pas un blanc. */
    vide: boolean;
}

function saisieReplieVide(): SaisieRepli {
    return {
        saisie: null,
        saisieMot: null,
        repli: null,
        repliBarre: false,
        flecheVersRetenue: false,
        versRetenue: null,
        vide: true,
    };
}

export function saisieRepli(valeur: FormulaValue | null): SaisieRepli {
    const r = saisieReplieVide();
    if (!valeur) {
        return r;
    }
    switch (valeur.retenue_de) {
        case 'saisie':
            if (!valeur.repli_ecarte) {
                // La retenue EST la saisie : la répéter ici n'apprendrait rien.
                return r;
            }
            r.vide = false;
            r.saisie = valeur.valeur_saisie;
            r.repli = valeur.valeur_repli;
            r.repliBarre = true;
            return r;
        case 'repli':
            r.vide = false;
            r.saisieMot = 'rien saisi';
            r.repli = valeur.valeur_repli;
            return r;
        case 'reecriture':
            r.vide = false;
            r.saisie = valeur.reecriture?.de ?? valeur.valeur_saisie;
            r.flecheVersRetenue = true;
            r.versRetenue = valeur.reecriture?.vers ?? valeur.valeur_retenue;
            if (valeur.repli_ecarte) {
                r.repli = valeur.valeur_repli;
                r.repliBarre = true;
            }
            return r;
        case 'aucune':
            r.vide = false;
            r.saisieMot = valeur.absence === 'rien_apres_repli'
                ? 'repli lui-même vide'
                : valeur.absence === 'jamais_calcule'
                    ? 'jamais calculé'
                    : 'ni saisie ni repli';
            r.repli = valeur.valeur_repli;
            return r;
        case 'indicateur':
        case 'transversal':
            return r;
    }
}

// ---------------------------------------------------------------------------
// Axe 2 — l'origine, en suffixe de ligne
// ---------------------------------------------------------------------------

/**
 * Le suffixe d'origine d'une ligne.
 *
 * Tout vient de l'util partagé : une seconde formulation de « d'où vient cette
 * valeur » divergerait de la première, et c'est déjà arrivé une fois dans
 * cette application. `arbitrage` et `maille: groupe` sortent en **phrases**,
 * pas en glyphes : ce sont les deux signaux les moins intuitifs du lot, et les
 * réduire à une icône les perd.
 */
export interface SuffixeOrigine {
    /** Un mot court, ou `origine inconnue` — jamais « saisie à la main ». */
    mot: string;
    /** La valeur ne vient pas d'une saisie humaine, et on le sait. */
    sourcee: boolean;
    /** La fiabilité, **toujours accompagnée du rang en chiffres**. */
    fiabilite: FiabiliteAffichage | null;
    /** Les avertissements, en toutes lettres. */
    avertissements: string[];
    /** La note complète : origine, source, page, champ d'origine, date. */
    note: string;
    citation: string | null;
}

export function suffixeOrigine(
        provenance: ValueProvenanceBloc | null | undefined): SuffixeOrigine | null {
    if (!provenance) {
        return null;
    }
    const mot = origineMot(provenance);
    return {
        mot: mot ?? 'origine inconnue',
        sourcee: estSourcee(provenance),
        fiabilite: fiabiliteAffichage(provenance.fiabilite),
        avertissements: provenanceAvertissements(provenance),
        note: provenanceNote(provenance),
        citation: provenanceCitation(provenance),
    };
}

// ---------------------------------------------------------------------------
// Axe 3 — l'état de calcul
// ---------------------------------------------------------------------------

export const ETAT_EN_ERREUR: Signe =
    signe('en erreur', 'pi pi-times-circle', 'danger');
/** L'erreur vient d'ailleurs : celle-ci n'est que la propagation. */
export const ETAT_ERREUR_HERITEE: Signe =
    signe('erreur héritée', 'pi pi-exclamation-circle', 'danger');
export const ETAT_CAUSE_PROBABLE: Signe =
    signe('cause probable', 'pi pi-exclamation-triangle', 'warn');
export const ETAT_JAMAIS_CALCULE: Signe =
    signe('jamais calculé', 'pi pi-question-circle', 'neutre');
/** La seule présence d'une telle fonction fait basculer le kind entier. */
export const ETAT_REPLI_PYTHON: Signe =
    signe('repli Python', 'pi pi-cog', 'warn');
/** Aucun moteur ne l'implémente : la cellule échouera au calcul. */
export const ETAT_NON_EVALUABLE: Signe =
    signe('non évaluable', 'pi pi-ban', 'danger');

/**
 * L'état de calcul d'une ligne — axe 3, à droite de la valeur retenue.
 *
 * `repli Python` et `non évaluable` ne viennent pas de la valeur mais de
 * `moteur` et `evaluable` portés par les **fonctions de l'expression de la
 * ligne** : ce sont des propriétés de la méthode, lisibles sans aucun
 * bâtiment, et elles révèlent le stock de formules déjà en base qu'aucun
 * contrôle à l'import ne protégera rétroactivement.
 */
export function signesEtat(valeur: FormulaValue | null, calculeGlobal: boolean,
                           fonctions: FonctionMarque[]): Signe[] {
    const signes: Signe[] = [];
    if (valeur?.erreur === 'racine') {
        signes.push(ETAT_EN_ERREUR);
    } else if (valeur?.erreur === 'propagee') {
        signes.push(ETAT_ERREUR_HERITEE);
    } else if (valeur?.erreur === 'cause_probable') {
        signes.push(ETAT_CAUSE_PROBABLE);
    }
    // « jamais calculé » ne se pose que sur une ligne réellement vide : une
    // saisie du parc reste une saisie même quand la méthode n'a pas tourné.
    const absente = !!valeur
        && (valeur.valeur_retenue === null || valeur.valeur_retenue === '');
    if (valeur && (valeur.absence === 'jamais_calcule'
            || (!calculeGlobal && absente))) {
        signes.push(ETAT_JAMAIS_CALCULE);
    }
    if (fonctions.some(f => f.moteur === 'aucun' || !f.evaluable)) {
        signes.push(ETAT_NON_EVALUABLE);
    } else if (fonctions.some(f => f.moteur === 'python')) {
        signes.push(ETAT_REPLI_PYTHON);
    }
    return signes;
}

/** Les fonctions non évaluables d'une ligne, nommées — jamais juste comptées. */
export function fonctionsSansMoteur(fonctions: FonctionMarque[]): string[] {
    const noms: string[] = [];
    fonctions.forEach(f => {
        if ((f.moteur === 'aucun' || !f.evaluable) && !noms.includes(f.nom)) {
            noms.push(f.nom);
        }
    });
    return noms;
}

/** Les fonctions qui font basculer le kind sur le moteur Python, nommées. */
export function fonctionsRepliPython(fonctions: FonctionMarque[]): string[] {
    const noms: string[] = [];
    fonctions.forEach(f => {
        if (f.moteur === 'python' && f.evaluable && !noms.includes(f.nom)) {
            noms.push(f.nom);
        }
    });
    return noms;
}

// ---------------------------------------------------------------------------
// « Pourquoi ce repli ? » — la phrase française du tiroir
// ---------------------------------------------------------------------------

/**
 * Pourquoi la valeur retenue est celle-là, en une phrase.
 *
 * Elle se termine, quand c'est vrai, par ce que l'utilisateur peut faire :
 * un repli se reprend par une saisie, et le dire est la moitié de l'intérêt du
 * tiroir.
 */
export function phraseRetenue(libelle: string, valeur: FormulaValue | null,
                              calculeGlobal: boolean): string {
    const quoi = libelle;
    if (!valeur) {
        return 'Cette ligne ne porte pas de nom de colonne : il n\'y avait donc '
            + 'rien à demander au serveur pour elle. Elle décrit une '
            + 'étape de la méthode, pas une valeur de bâtiment.';
    }
    if (valeur.masquage === 'cache') {
        return 'Cette valeur est masquée par le réglage du groupe : elle '
            + 'existe et le calcul l\'a vue, mais elle ne s\'affiche pas ici.';
    }
    // Même ordre que `valeurRetenue` : une saisie réelle l'emporte sur
    // l'absence de calcul, sinon la phrase contredirait la valeur affichée.
    if (!calculeGlobal
            && (valeur.valeur_retenue === null || valeur.valeur_retenue === '')) {
        return 'Cette méthode n\'a pas encore tourné pour ce bâtiment. '
            + 'Ce n\'est pas une absence de valeur, c\'est une absence de calcul : '
            + 'lancer le calcul du parc remplira cette ligne.';
    }
    switch (valeur.retenue_de) {
        case 'repli': {
            const substitut = valeur.valeur_repli ?? 'une valeur fixée par la méthode';
            return 'La méthode remplace « ' + quoi + ' » non '
                + 'saisi par ' + substitut + '. Saisir une valeur pour ce '
                + 'bâtiment reprend la main immédiatement.';
        }
        case 'reecriture': {
            const de = valeur.reecriture?.de ?? valeur.valeur_saisie ?? 'la saisie';
            const vers = valeur.reecriture?.vers ?? valeur.valeur_retenue ?? 'une autre valeur';
            const declaree = valeur.reecriture?.declaree === false
                ? ' Cette traduction est déduite de la forme de la formule : '
                  + 'elle n\'est pas déclarée comme telle.'
                : '';
            return 'La saisie « ' + de + ' » est traduite en '
                + '« ' + vers + ' » avant le calcul : le calcul '
                + 'n\'a jamais vu « ' + de + ' ». Une condition '
                + 'posée sur la saisie d\'origine ne peut donc plus être '
                + 'vraie.' + declaree;
        }
        case 'saisie': {
            if (valeur.repli_ecarte) {
                return 'La saisie du bâtiment a été retenue. Un repli '
                    + 'existe' + (valeur.valeur_repli ? ' (' + valeur.valeur_repli + ')' : '')
                    + ' et n\'a pas servi : il s\'affiche barré.';
            }
            return 'La valeur vient de la saisie du bâtiment, sans intervention '
                + 'de la méthode.';
        }
        case 'indicateur':
            return 'Cette grandeur est calculée par la méthode, à partir '
                + 'des lignes qui la précèdent dans la table.';
        case 'transversal': {
            const module = valeur.transversal?.module;
            return 'Cette valeur est projetée par un autre module'
                + (module ? ' (' + module + ')' : '')
                + ' : elle ne se saisit pas ici.';
        }
        case 'aucune': {
            if (valeur.absence === 'rien_apres_repli') {
                return 'La méthode prévoit un repli pour ce champ, mais ce '
                    + 'repli est lui-même vide : le calcul n\'a rien vu.';
            }
            if (valeur.absence === 'jamais_calcule') {
                return 'Cette méthode n\'a pas tourné pour ce bâtiment : '
                    + 'ce n\'est pas une absence de valeur, c\'est une absence de '
                    + 'calcul.';
            }
            return 'Ni le parc ni la méthode ne fournissent de valeur pour '
                + '« ' + quoi + ' » : le calcul n\'a rien vu. '
                + 'Saisir une valeur pour ce bâtiment comble le trou.';
        }
    }
}

// ---------------------------------------------------------------------------
// L'adresse d'une cellule, en clair
// ---------------------------------------------------------------------------

/**
 * « feuille sheet_Validation, ligne 2, colonne 8 » plutôt qu'un libellé opaque.
 *
 * Volontairement pas de lettre de colonne : le contrat ne dit pas si `col` est
 * compté à partir de 0 ou de 1, et une lettre fausse d'un cran enverrait
 * chercher la mauvaise cellule dans le classeur. Un numéro brut ne prétend
 * rien de plus que ce qu'on sait.
 */
export function libelleCellule(sheet: string | null, ligne: number | null,
                               colonne: number | null): string | null {
    const morceaux: string[] = [];
    if (sheet) {
        morceaux.push('feuille ' + sheet);
    }
    if (ligne !== null) {
        morceaux.push('ligne ' + ligne);
    }
    if (colonne !== null) {
        morceaux.push('colonne n° ' + colonne);
    }
    return morceaux.length > 0 ? morceaux.join(', ') : null;
}

// ---------------------------------------------------------------------------
// Les filtres de la table
// ---------------------------------------------------------------------------

export type FiltreDerivation = 'tout' | 'trous' | 'replis' | 'reecrits' | 'erreurs';

/** Une ligne entre-t-elle dans un filtre ? Un seul endroit où la règle vit. */
export function passeFiltre(filtre: FiltreDerivation,
                            valeur: FormulaValue | null): boolean {
    if (filtre === 'tout') {
        return true;
    }
    if (!valeur) {
        return false;
    }
    switch (filtre) {
        case 'trous':
            return valeur.retenue_de === 'aucune' || valeur.absence !== null;
        case 'replis':
            return valeur.retenue_de === 'repli' || valeur.repli_ecarte;
        case 'reecrits':
            return valeur.retenue_de === 'reecriture' || valeur.reecriture !== null;
        case 'erreurs':
            return valeur.erreur !== null;
    }
}

/** Le rang d'une nature, pour le tri « par nature ». */
export function rangNature(mot: string): number {
    const rangs: Record<string, number> = {
        'en erreur': 0,
        rien: 1,
        'repli écarté': 2,
        'réécrit': 3,
        repli: 4,
        saisi: 5,
        'champ de saisie': 6,
        'consolidation': 7,
        'projeté': 8,
        'étape': 9,
        'calculé': 10,
        'constante': 11,
    };
    return mot in rangs ? rangs[mot] : 99;
}
