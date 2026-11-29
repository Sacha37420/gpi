/**
 * Le message d'une erreur HTTP, tel que le backend l'écrit.
 *
 * Les endpoints de ce projet rendent `{error: "…"}` ; quand ils ne le font pas
 * — panne réseau, 502 d'un intermédiaire — il n'y a rien à lire, et c'est la
 * phrase de repli française qui s'affiche. Écrit une fois pour les deux écrans
 * de conseil : deux formules divergeraient.
 */
export function messageErreur(err: unknown, defaut: string): string {
    const enveloppe = err as { error?: { error?: string; detail?: string } | string } | null;
    if (enveloppe && typeof enveloppe.error === 'string') {
        return enveloppe.error || defaut;
    }
    if (enveloppe && enveloppe.error && typeof enveloppe.error === 'object') {
        return enveloppe.error.error || enveloppe.error.detail || defaut;
    }
    return defaut;
}
