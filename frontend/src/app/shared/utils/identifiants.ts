/**
 * Le triplet qui identifie un enregistrement (site, bâtiment, section).
 *
 * Le backend refuse toute écriture sur ces colonnes — 403
 * MODIFICATION_TRIPLET_INTERDITE, dans value_set.py comme dans
 * value_set_public.py, à partir du L_identifiants de Utils/identifiants.py.
 * Un formulaire qui en proposerait la saisie ne ferait donc qu'offrir un champ
 * dont chaque frappe se solde par une erreur : ils se masquent côté client.
 */
const IDENTIFIANTS_SIMPLIFIES = new Set(['idsite', 'idbatiment', 'idsection']);

/**
 * Normalise un nom de champ comme le simplify() du backend : minuscules,
 * accents retirés, puis tout ce qui n'est pas une lettre.
 *
 * Indispensable ici : les kinds n'écrivent pas ces noms de la même façon —
 * « Id Site » pour la plupart, « Id_Site » pour IDF Biodiversité (kind 9).
 * Une comparaison littérale laisserait passer la seconde graphie.
 */
function simplifyFieldName(name: string): string {
    return (name || '')
        .toLowerCase()
        .normalize('NFD')
        .replace(/[̀-ͯ]/g, '')
        .replace(/[^a-z]/g, '');
}

/** Vrai si ce champ est l'un des trois identifiants, quelle que soit sa graphie. */
export function isIdentifierField(name: string): boolean {
    return IDENTIFIANTS_SIMPLIFIES.has(simplifyFieldName(name));
}
