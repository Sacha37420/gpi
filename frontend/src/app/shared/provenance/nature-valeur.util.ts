/**
 * La **nature** d'une valeur, dite en français — en un seul exemplaire.
 *
 * Compagnon de `provenance.util.ts` : celui-là dit *par quelle porte* une
 * valeur est entrée, celui-ci dit *qui fournit le nombre que le calcul a vu*.
 * Les deux axes sont orthogonaux, et les confondre est la cause de la plupart
 * des ambiguïtés recensées : une valeur peut être saisie à la main **et**
 * réécrite par la méthode avant d'être calculée.
 *
 * Rien n'est déduit ici. Les cinq natures et les quatre absences sont
 * calculées par le serveur (`value_resolution.py`), parce que la nature croise
 * trois tables et le réglage du groupe : une page qui la reconstituerait
 * finirait par en avoir une autre. Ce fichier ne fait que **nommer** ce que le
 * serveur a décidé, et il le nomme une seule fois pour tous les écrans.
 *
 * Deux pièges que ce module existe pour éviter :
 *
 * 1. `0 || 'Aucune'` vaut `'Aucune'` en JavaScript. Un défaut qui vaut
 *    légitimement zéro s'affichait donc « Aucune ». `texteValeur` et
 *    `aUneValeur` testent `null` / `undefined` / chaîne vide, et rien d'autre.
 * 2. Un vide typographique est interdit : le mot **remplace** le nombre, et
 *    les quatre absences ne disent pas la même chose.
 */

import { RetenueDe, ValueAbsence, ValueSource } from '../../services/bat_service';

/** Une valeur brute, telle que le serveur la rend. */
export type ValeurBrute = string | number | boolean | null | undefined;

/**
 * Ce que le serveur dit de la nature d'**une** valeur, regroupé par champ.
 *
 * Les tableaux de `BatValuesResponse` sont alignés sur `param_names` index par
 * index ; cette forme-ci est la même information, rangée par nom de champ,
 * pour qu'un gabarit n'ait jamais à manipuler un indice.
 */
export interface NatureValeur {
    /** De quelle table la valeur affichée a été lue. */
    source: ValueSource | null;
    /** Ce que le calcul a vu — pas toujours ce qui est affiché. */
    valeur_retenue: ValeurBrute;
    /** Ce que le parc a déclaré, avant consolidation. */
    valeur_saisie: ValeurBrute;
    /** Le repli de la méthode, **nommé** — `null` sans `kind_id`. */
    valeur_repli: ValeurBrute;
    retenue_de: RetenueDe | null;
    /** Un repli existait et n'a pas servi : la saisie a repris la main. */
    repli_ecarte: boolean;
    /** La méthode a traduit la saisie avant de calculer. */
    reecriture: { de: string | null; vers: string | null; declaree: boolean } | null;
    absence: ValueAbsence | null;
}

// ---------------------------------------------------------------------------
// Axe 1 — la nature : qui fournit le nombre
// ---------------------------------------------------------------------------

/** Le mot affiché, par nature. Un mot, jamais une seule couleur. */
export const NATURE_MOT: Readonly<Record<string, string>> = Object.freeze({
    saisie: 'saisi',
    repli: 'repli',
    reecriture: 'réécrit',
    indicateur: 'calculé',
    transversal: 'projeté',
    aucune: 'rien',
});

/**
 * Une icône `pi pi-*` par nature. Jamais un emoji : le glyphe d'une police
 * couleur ne se recolore pas, donc il échappe à toute notion de gravité.
 */
export const NATURE_ICONE: Readonly<Record<string, string>> = Object.freeze({
    saisie: 'pi-pencil',
    repli: 'pi-undo',
    reecriture: 'pi-arrow-right',
    indicateur: 'pi-calculator',
    transversal: 'pi-share-alt',
    aucune: 'pi-ban',
});

/**
 * Le ton de la pastille, **quatrième** porteur du sens seulement : le mot et
 * l'icône portent déjà toute l'information, et la capture en niveaux de gris
 * doit rester lisible.
 */
export const NATURE_TON: Readonly<Record<string, string>> = Object.freeze({
    saisie: '',
    repli: 'ui-badge--info',
    reecriture: 'ui-badge--warn',
    indicateur: 'ui-badge--info',
    transversal: 'ui-badge--info',
    aucune: 'ui-badge--warn',
});

/** Une phrase complète, par nature. */
export const NATURE_PHRASE: Readonly<Record<string, string>> = Object.freeze({
    saisie: 'Cette valeur est celle que le parc a déclarée.',
    repli: 'Le parc ne l\'a pas déclarée : la méthode a substitué son repli.',
    reecriture: 'Le parc l\'a déclarée, la méthode l\'a traduite avant de calculer.',
    indicateur: 'Cette valeur est calculée par la méthode, elle ne se déclare pas.',
    transversal: 'Cette valeur est projetée par un autre module.',
    aucune: 'Ni saisie, ni repli : il n\'y a rien.',
});

/**
 * Une lecture **tolérante** d'une table de vocabulaire.
 *
 * Les tables ci-dessus sont déclarées avec toutes leurs clés, ce qui garantit
 * qu'aucune nature connue n'est oubliée. Mais le serveur peut rendre une
 * valeur qu'une version plus récente que celle-ci a introduite : la lecture
 * doit donc pouvoir ne rien trouver, là où le type promet toujours quelque
 * chose. D'où cette indirection, qui rend `undefined` possible.
 */
function mot(table: Readonly<Record<string, string>>, cle: string): string | undefined {
    return (table as Record<string, string | undefined>)[cle];
}

export function natureMot(retenue: RetenueDe | null | undefined): string | null {
    if (!retenue) { return null; }
    return mot(NATURE_MOT, retenue) ?? retenue;
}

export function natureIcone(retenue: RetenueDe | null | undefined): string {
    if (!retenue) { return 'pi-question-circle'; }
    return mot(NATURE_ICONE, retenue) ?? 'pi-question-circle';
}

export function natureTon(retenue: RetenueDe | null | undefined): string {
    if (!retenue) { return ''; }
    return mot(NATURE_TON, retenue) ?? '';
}

export function naturePhrase(retenue: RetenueDe | null | undefined): string | null {
    if (!retenue) { return null; }
    return mot(NATURE_PHRASE, retenue) ?? null;
}

// ---------------------------------------------------------------------------
// Les quatre absences
// ---------------------------------------------------------------------------

/** Le mot qui **remplace** le nombre. Un vide typographique est interdit. */
export const ABSENCE_MOT: Readonly<Record<string, string>> = Object.freeze({
    rien_saisi: 'rien saisi',
    rien: 'rien',
    rien_apres_repli: 'rien, après repli',
    jamais_calcule: 'jamais calculé',
});

export const ABSENCE_PHRASE: Readonly<Record<string, string>> = Object.freeze({
    rien_saisi: 'Le parc n\'a rien déclaré ici ; c\'est le repli de la méthode '
        + 'qui a servi.',
    rien: 'Il n\'y a rien ici : ni saisie du parc, ni repli de la méthode.',
    rien_apres_repli: 'Il n\'y a rien ici, et le repli de la méthode est '
        + 'lui-même vide.',
    jamais_calcule: 'La méthode n\'a pas tourné pour cet enregistrement : ce '
        + 'n\'est pas une erreur, c\'est un calcul qui n\'a pas eu lieu.',
});

export function absenceMot(absence: ValueAbsence | null | undefined): string | null {
    if (!absence) { return null; }
    return mot(ABSENCE_MOT, absence) ?? absence;
}

export function absencePhrase(absence: ValueAbsence | null | undefined): string | null {
    if (!absence) { return null; }
    return mot(ABSENCE_PHRASE, absence) ?? null;
}

// ---------------------------------------------------------------------------
// De quelle table la valeur vient — et le cas du placeholder gris
// ---------------------------------------------------------------------------

/**
 * Le mot qui lève l'ambiguïté du placeholder gris.
 *
 * « 1250 » affiché en gris dans une case vide ne disait pas s'il s'agissait
 * d'un indicateur calculé, d'une valeur par défaut de la méthode, ou de rien
 * du tout — et la nuance de gris disparaît à l'impression. Le mot reste.
 */
export const SOURCE_MOT: Readonly<Record<ValueSource, string>> = Object.freeze({
    inputs: 'saisie',
    indicators: 'indicateur',
    defaults: 'défaut',
    transversal: 'projection',
    not_found: 'absente',
});

export const SOURCE_PHRASE: Readonly<Record<ValueSource, string>> = Object.freeze({
    inputs: 'Valeur déclarée par le parc.',
    indicators: 'Indicateur calculé par la méthode.',
    defaults: 'Valeur retenue par la méthode — la saisie si elle existe, son '
        + 'repli sinon.',
    transversal: 'Valeur projetée par un autre module, jamais saisie.',
    not_found: 'Cette colonne n\'existe pas dans ce parc.',
});

export function sourceMot(source: ValueSource | null | undefined): string | null {
    if (!source) { return null; }
    return mot(SOURCE_MOT, source) ?? source;
}

export function sourcePhrase(source: ValueSource | null | undefined): string | null {
    if (!source) { return null; }
    return mot(SOURCE_PHRASE, source) ?? null;
}

// ---------------------------------------------------------------------------
// Les deux fonctions qui tuent le bug du zéro
// ---------------------------------------------------------------------------

/**
 * Le champ porte-t-il une valeur ?
 *
 * `0`, `false` et `'0'` **sont** des valeurs. C'est tout l'objet de cette
 * fonction : `if (valeur)` les écarte, et un défaut qui vaut légitimement zéro
 * s'affichait donc « Aucune ».
 */
export function aUneValeur(valeur: ValeurBrute): boolean {
    return valeur !== null && valeur !== undefined && String(valeur) !== '';
}

/** La valeur en texte, ou la chaîne vide — jamais « null », jamais « Aucune ». */
export function texteValeur(valeur: ValeurBrute): string {
    return aUneValeur(valeur) ? String(valeur) : '';
}

// ---------------------------------------------------------------------------
// Y a-t-il quelque chose à dire ?
// ---------------------------------------------------------------------------

/**
 * La méthode a-t-elle traduit la saisie avant de calculer ?
 *
 * C'est le décalage le plus dangereux du lot, et celui qu'aucun contrôle
 * d'import ne peut détecter : un formulaire qui affiche « Mixte » pendant que
 * le calcul a vu « Artificialisée claire » ment.
 */
export function estReecrite(nature: NatureValeur | null | undefined): boolean {
    return !!nature && nature.retenue_de === 'reecriture' && !!nature.reecriture;
}

/**
 * La nature mérite-t-elle d'être affichée ?
 *
 * Une saisie ordinaire, non réécrite, sans repli écarté et sans absence, ne
 * mérite aucune mention : la signaler noierait les cas qui comptent.
 */
export function natureADire(nature: NatureValeur | null | undefined): boolean {
    if (!nature) { return false; }
    if (estReecrite(nature)) { return true; }
    if (nature.absence) { return true; }
    if (nature.repli_ecarte) { return true; }
    return nature.retenue_de === 'repli' || nature.retenue_de === 'transversal';
}
