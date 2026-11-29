/**
 * Lire une fiche de conseil : ce qui lui sert de titre, de thématique, de
 * description, et le reste de ses rubriques.
 *
 * **Pourquoi cette lecture existe, et pourquoi elle ne devine rien.** Une fiche
 * n'a pas de champ « intitulé » : elle a vingt rubriques métier dont le libellé
 * est lu en ligne 1 de la table du classeur. Le gabarit normatif
 * (`.ai_wrapper/prompts/ami4bat/4-conseils.md`) place un titre, une thématique
 * et une description en tête du bloc ; pour les retrouver dans des rubriques
 * quelconques, on apparie **sur le libellé**, jamais sur la position.
 *
 * Deux règles tenues ici :
 *
 * - **Aucune valeur n'est inventée.** Une rubrique sans valeur est omise, comme
 *   le gabarit l'exige — mais le *compte* des manquantes est rendu, parce
 *   qu'une absence silencieuse est un mensonge.
 * - **Le libellé de la rubrique qui a fourni le titre reste affichable.** Les
 *   libellés et les valeurs du classeur en place sont connus pour être décalés
 *   d'une colonne : un titre affiché sans dire de quelle rubrique il sort
 *   rendrait ce décalage invisible une seconde fois.
 */

import {
    ConseilFiche,
    ConseilRubrique,
} from '../../pages/admin/edition/conseils-inventaire/conseils.model';

/** Libellés qui désignent l'intitulé de l'action. */
const MOTIF_TITRE = /intitul|titre|action|mesure|libell/i;

/** Libellés qui désignent la famille de l'action. */
const MOTIF_THEMATIQUE = /th[ée]matique|famille|cat[ée]gorie/i;

/** Libellés qui désignent ce que l'action apporte. */
const MOTIF_DESCRIPTION = /description|apport|objectif|r[ée]sum/i;

/** Une fiche, rangée pour l'affichage. Jamais complétée. */
export interface FicheLecture {
    /** La rubrique qui fait office d'intitulé, ou `null` si aucune n'a de valeur. */
    titre: ConseilRubrique | null;
    thematique: ConseilRubrique | null;
    description: ConseilRubrique | null;
    /** Les rubriques renseignées restantes, dans l'ordre des colonnes. */
    autres: ConseilRubrique[];
    renseignees: number;
    total: number;
    manquantes: number;
}

/**
 * Le libellé d'une rubrique. Une rubrique dont l'en-tête est vide garde sa
 * lettre de colonne : sans elle, la valeur s'afficherait sans qu'on sache
 * d'où elle vient.
 */
export function libelleRubrique(rubrique: ConseilRubrique): string {
    const brut = (rubrique.libelle || '').trim();
    return brut !== '' ? brut : `Colonne ${rubrique.col_letter}`;
}

/** La valeur d'une rubrique, nettoyée. Chaîne vide si la source ne donne rien. */
export function valeurRubrique(rubrique: ConseilRubrique): string {
    return (rubrique.valeur || '').trim();
}

export function aUneValeur(rubrique: ConseilRubrique): boolean {
    return valeurRubrique(rubrique) !== '';
}

/** Les rubriques que la source renseigne vraiment. */
export function rubriquesRenseignees(fiche: ConseilFiche | null): ConseilRubrique[] {
    if (!fiche || !fiche.rubriques) {
        return [];
    }
    return fiche.rubriques.filter(aUneValeur);
}

/**
 * Range une fiche pour l'affichage.
 *
 * L'appariement est ordonné — titre, puis thématique, puis description — et une
 * rubrique déjà retenue ne l'est pas deux fois. À défaut de libellé reconnu, le
 * titre est la **première rubrique renseignée** : c'est un repli d'affichage,
 * et c'est pourquoi l'appelant affiche aussi le libellé de cette rubrique.
 */
export function lireFiche(fiche: ConseilFiche | null): FicheLecture {
    const renseignees = rubriquesRenseignees(fiche);
    const retenues: ConseilRubrique[] = [];

    const premiere = (motif: RegExp): ConseilRubrique | null => {
        const trouvee = renseignees.find(
            (r) => retenues.indexOf(r) === -1 && motif.test(r.libelle || ''));
        if (!trouvee) {
            return null;
        }
        retenues.push(trouvee);
        return trouvee;
    };

    let titre = premiere(MOTIF_TITRE);
    if (titre === null && renseignees.length > 0) {
        titre = renseignees[0];
        retenues.push(titre);
    }
    const thematique = premiere(MOTIF_THEMATIQUE);
    const description = premiere(MOTIF_DESCRIPTION);

    const total = fiche ? fiche.rubriques_total : 0;
    const remplies = fiche ? fiche.rubriques_remplies : 0;
    return {
        titre,
        thematique,
        description,
        autres: renseignees.filter((r) => retenues.indexOf(r) === -1),
        renseignees: remplies,
        total,
        manquantes: Math.max(0, total - remplies),
    };
}

/** L'intitulé affichable d'une fiche, ou chaîne vide si la source n'en donne pas. */
export function titreFiche(fiche: ConseilFiche | null): string {
    const lecture = lireFiche(fiche);
    return lecture.titre ? valeurRubrique(lecture.titre) : '';
}
