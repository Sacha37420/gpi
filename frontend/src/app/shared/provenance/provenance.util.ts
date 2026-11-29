/**
 * D'où vient une valeur, dit en français — en un seul exemplaire.
 *
 * Ce bloc vivait en `private static readonly` dans le formulaire de site, et
 * c'était le **seul** écran de l'application à exploiter la provenance. Les
 * autres — le tableau de saisie, l'écran public, les exports, le radar —
 * jettent `sources`, `provenance` et `masquage`, et affichent une valeur
 * écrite par un enrichissement automatique exactement comme une saisie humaine
 * vérifiée. Tout le dispositif repose pourtant sur l'idée qu'une valeur sans
 * provenance est une rumeur.
 *
 * Extrait ici pour que ces écrans puissent dire la même chose, et pour qu'une
 * seconde copie ne divergent pas de la première.
 *
 * **La correction qui compte** : `origine: null` signifie *origine inconnue* —
 * c'est le cas de toutes les valeurs écrites avant l'existence de la table de
 * provenance — et **non** « saisie à la main ». L'implémentation précédente
 * rendait `true` pour `null` et composait alors la phrase « Écrite avec
 * l'origine « » », c'est-à-dire qu'elle affichait une origine inconnue comme
 * une saisie attestée.
 */

/** Ce que le backend rend par valeur. `null` = origine inconnue. */
export interface ProvenanceEntree {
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

/**
 * Première phrase d'une note de provenance, par origine.
 *
 * Chaque porte d'écriture déclare la sienne : une valeur prise dans une
 * cartographie ne vient pas d'un enrichissement automatique, et le dire ferait
 * chercher un parcours qui n'a jamais eu lieu.
 */
export const ORIGINE_PHRASE: Readonly<Record<string, string>> = Object.freeze({
    document: 'Lue dans un document déposé',
    cartographie: 'Lue dans une cartographie, à la position du bâtiment',
    import: 'Venue d\'un classeur importé',
    enrichissement: 'Renseignée par un enrichissement automatique',
    bilan_thermique: 'Projetée par le Bilan thermique',
    performance_reelle: 'Projetée par les Performances réelles',
    manuelle: 'Saisie à la main',
});

/** Un mot court pour la même origine, quand la place manque (suffixe de ligne). */
export const ORIGINE_MOT: Readonly<Record<string, string>> = Object.freeze({
    document: 'document',
    cartographie: 'cartographie',
    import: 'import',
    enrichissement: 'enrichissement',
    bilan_thermique: 'bilan thermique',
    performance_reelle: 'performance réelle',
    manuelle: 'manuelle',
});

/** Le séparateur des morceaux d'une note : espace, point médian, espace. */
const SEPARATEUR = ' · ';

/**
 * L'origine est-elle **connue** ?
 *
 * À ne pas confondre avec `estSourcee`. Une valeur dont l'origine est inconnue
 * n'est pas une saisie : c'est une valeur sur laquelle on ne sait rien, et
 * aucun écran ne doit rien affirmer à son sujet.
 */
export function origineConnue(entree: ProvenanceEntree | null | undefined): boolean {
    return !!entree && !!entree.origine;
}

/** La valeur ne vient pas d'une saisie humaine, et on le sait. */
export function estSourcee(entree: ProvenanceEntree | null | undefined): boolean {
    return origineConnue(entree) && entree!.origine !== 'manuelle';
}

/** La phrase courte de l'origine, ou `null` si on ne sait pas. */
export function originePhrase(entree: ProvenanceEntree | null | undefined): string | null {
    if (!entree) { return null; }
    if (!entree.origine) { return 'Origine inconnue'; }
    return ORIGINE_PHRASE[entree.origine] ?? `Écrite avec l'origine « ${entree.origine} »`;
}

/** Le mot court de l'origine, pour un suffixe de ligne. */
export function origineMot(entree: ProvenanceEntree | null | undefined): string | null {
    if (!entree) { return null; }
    if (!entree.origine) { return 'origine inconnue'; }
    return ORIGINE_MOT[entree.origine] ?? entree.origine;
}

/**
 * Le résumé d'une ligne : d'où vient la valeur, et avec quelle fiabilité.
 *
 * `libelle_source` est la ligne la plus utile de l'ensemble : c'est elle qui
 * révèle un mauvais rattachement — une valeur juste, prise dans le mauvais
 * champ de la source.
 */
export function provenanceNote(entree: ProvenanceEntree | null | undefined): string {
    if (!entree) { return ''; }
    const morceaux: string[] = [];
    const phrase = originePhrase(entree);
    if (phrase) { morceaux.push(phrase); }
    if (entree.source) { morceaux.push(`source ${entree.source}`); }
    if (entree.page) { morceaux.push(`page ${entree.page}`); }
    if (entree.libelle_source) { morceaux.push(`champ d'origine « ${entree.libelle_source} »`); }
    if (entree.fiabilite) {
        morceaux.push(`appariement ${entree.fiabilite}`
            + (entree.maille ? ` à la maille ${entree.maille}` : ''));
    }
    if (entree.date) { morceaux.push(`le ${entree.date}`); }
    return morceaux.join(SEPARATEUR);
}

/** La citation qui prouve la valeur, telle qu'elle a été vérifiée. */
export function provenanceCitation(entree: ProvenanceEntree | null | undefined): string | null {
    return entree?.citation || null;
}

/**
 * Les avertissements, **en toutes lettres**.
 *
 * `arbitrage` et `maille: groupe` sont les deux signaux les moins intuitifs du
 * lot : les réduire à un glyphe les perd. Ce sont des phrases, pas des icônes.
 */
export function provenanceAvertissements(
        entree: ProvenanceEntree | null | undefined): string[] {
    if (!entree) { return []; }
    const avertissements: string[] = [];
    if (entree.maille === 'groupe') {
        avertissements.push(
            'Cette valeur décrit un groupe de bâtiments, pas uniquement celui-ci.');
    }
    if (entree.voie === 'arbitrage') {
        avertissements.push(
            'Deux sources divergeaient : cette valeur a été choisie entre elles.');
    }
    if (!entree.origine) {
        avertissements.push(
            'L\'origine de cette valeur n\'est pas connue : elle a été écrite '
            + 'avant que la trace soit conservée. Ce n\'est pas une saisie attestée.');
    }
    return avertissements;
}

/** Rétro-compatible : le premier avertissement, ou `null`. */
export function provenanceAvertissement(
        entree: ProvenanceEntree | null | undefined): string | null {
    return provenanceAvertissements(entree)[0] ?? null;
}

// ---------------------------------------------------------------------------
// Fiabilité
// ---------------------------------------------------------------------------

/** Le rang ordinal d'une fiabilité, et le jeton de couleur qui l'accompagne. */
export interface FiabiliteAffichage {
    /** Le libellé brut rendu par le backend. */
    libelle: string;
    /** Le rang, **toujours affiché en chiffres** à côté de la couleur. */
    rang: number | null;
    sur: number;
    /** Un jeton `--app-quality-*`, jamais une couleur littérale. */
    jeton: string;
}

const RANGS_FIABILITE: Record<string, { rang: number; jeton: string }> = {
    exacte: { rang: 5, jeton: '--app-quality-best' },
    forte: { rang: 4, jeton: '--app-quality-best' },
    // Vocabulaire réellement écrit par l'enrichissement (`matching.py`). Sans
    // ces entrées, la meilleure fiabilité s'y affichait « rang inconnu ».
    haute: { rang: 4, jeton: '--app-quality-best' },
    bonne: { rang: 4, jeton: '--app-quality-good' },
    moyenne: { rang: 3, jeton: '--app-quality-good' },
    faible: { rang: 2, jeton: '--app-quality-poor' },
    basse: { rang: 2, jeton: '--app-quality-poor' },
    incertaine: { rang: 1, jeton: '--app-quality-worst' },
    ecarte: { rang: 1, jeton: '--app-quality-worst' },
};

/**
 * La fiabilité, en couleur **et** en chiffres.
 *
 * La couleur seule ne suffit jamais : elle disparaît en niveaux de gris, à
 * l'impression, et pour une partie des lecteurs. Le rang chiffré accompagne
 * donc toujours le jeton, et c'est une règle, pas une préférence.
 */
export function fiabiliteAffichage(
        fiabilite: string | null | undefined): FiabiliteAffichage | null {
    if (!fiabilite) { return null; }
    const connue = RANGS_FIABILITE[fiabilite.trim().toLowerCase()];
    return {
        libelle: fiabilite,
        rang: connue?.rang ?? null,
        sur: 5,
        jeton: connue?.jeton ?? '--app-quality-unknown',
    };
}
