"""Le bloc `recalculation` d'une réponse de saisie — mise en forme seule.

**Pourquoi un module à part.** Jusqu'au 2026-11-19, `_recalculate_all_indicators`
appelait `calculateForce` une fois par kind et comptait les succès au fil de la
boucle. Elle n'en fait plus qu'un appel, pour les seules méthodes du groupe qui
dépendent de la colonne modifiée (to_do_recalcul.md §4 et §7), et le compte se
dérive donc du résultat agrégé. Cette dérivation est le **contrat de l'API
publique** : `POST /public-api/valueset` rend ces clés-là, et des appelants
tiers peuvent les lire. Un contrat se tient par un test, et un test se tient
par du code qui ne touche ni la base ni Django — d'où ce fichier, qui n'importe
rien.

Les clés rendues sont celles d'avant (`status`, `calculations_attempted`,
`calculations_successful`, `calculations_failed`, `success_rate`, `details`),
plus `kind_ids`. `status` gagne une valeur : **`not_needed`**, quand aucune
méthode du groupe ne lit la colonne modifiée — il n'y a alors rien à
recalculer, et ce n'est pas un échec. `success_rate` vaut 100.0 dans ce cas,
pour qu'un appelant qui ne lit que ce taux n'y voie pas un problème.
"""

#: Les statuts possibles, pour que la liste existe quelque part en entier.
#: `skipped` est posé par l'appelant quand `recalculate=false`.
STATUTS = ('all_success', 'partial_success', 'all_failed', 'not_needed', 'error', 'skipped')


def resume_derreur(message):
    """Le recalcul n'a pas pu avoir lieu : rien n'a été tenté, rien n'a réussi.

    Sert aux deux refus d'avant tout calcul — l'exception inattendue, et le
    refus que `calculateForce` exprime par une chaîne (groupe inconnu, tables
    absentes, aucun bâtiment trouvé).
    """
    return {
        'status': 'error',
        'message': str(message),
        'calculations_attempted': 0,
        'calculations_successful': 0,
        'calculations_failed': 0,
    }


def details_par_kind(resultat, noms=None):
    """Une entrée par méthode traitée, à la forme d'avant.

    `calculateForce` ne rend plus un verdict par appel (il n'y a plus qu'un
    appel) mais le nécessaire pour le reconstituer : `kind_ids`, `failed_kinds`
    et `not_calculated`. `noms` est un `{kind_id: libellé}` facultatif — un nom
    manquant devient `Kind_<id>`, comme avant.
    """
    noms = noms or {}
    kind_ids = resultat.get('kind_ids') or []

    erreurs = {}
    for entree in resultat.get('not_calculated') or []:
        kid = entree.get('kind_id')
        if kid is not None and kid not in erreurs:
            erreurs[kid] = entree.get('error')
    en_echec = set(resultat.get('failed_kinds') or ()) | set(erreurs)

    details = []
    for kid in kind_ids:
        detail = {
            'kind_id': kid,
            'kind_name': noms.get(kid) or f'Kind_{kid}',
            'status': 'failed' if kid in en_echec else 'success',
        }
        if kid in en_echec:
            detail['error'] = erreurs.get(kid) or 'Calcul en échec'
        else:
            detail['message'] = 'Indicateurs recalculés avec succès'
        details.append(detail)
    return details


def resume(success, resultat, noms=None):
    """Le bloc `recalculation`, dérivé du retour de `calculateForce`.

    `success` et `resultat` sont les deux premiers éléments du triplet rendu
    par `calculateForce`, `resultat` étant un dict (un refus exprimé par une
    chaîne passe par `resume_derreur`).
    """
    tentees = resultat.get('total_kinds') or 0
    reussies = resultat.get('successful_kinds') or 0

    bloc = {
        'calculations_attempted': tentees,
        'calculations_successful': reussies,
        'calculations_failed': max(tentees - reussies, 0),
        'kind_ids': list(resultat.get('kind_ids') or []),
        'details': details_par_kind(resultat, noms),
    }
    for cle in ('warnings', 'message'):
        if resultat.get(cle):
            bloc[cle] = resultat[cle]

    if tentees == 0:
        # Aucune méthode ne lit ce qui a changé : rien n'a été calculé, et
        # c'est le résultat attendu. Vrai aussi quand `calculateForce` a échoué
        # avant d'avoir pu nommer un seul kind — d'où le `status` d'erreur dans
        # ce cas précis, pour ne pas annoncer « rien à faire » sur un refus.
        bloc['status'] = 'not_needed' if success else 'error'
        bloc['success_rate'] = 100.0 if success else 0.0
        return bloc

    bloc['success_rate'] = round((reussies / tentees) * 100, 2)
    if not success or reussies == 0:
        bloc['status'] = 'all_failed'
    elif reussies == tentees:
        bloc['status'] = 'all_success'
    else:
        bloc['status'] = 'partial_success'
    return bloc
