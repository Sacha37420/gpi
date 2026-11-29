"""À quelle table appartient chaque paramètre demandé aux statistiques.

**Ce que ce module change.** Les deux endpoints de statistiques ne validaient
les noms de colonnes que contre `{g}indicators`. Or les résultats des modules
métier — besoins de chauffage, degrés-heures, température intérieure maximale,
indicateurs météo — sont projetés par la transversalité dans `{g}inputs`, pas
dans `{g}indicators`. Ils étaient donc invisibles aux statistiques, et
« distribution des besoins » n'avait aucun chemin. `_stats_for_population`
accepte pourtant une liste `params_inp` depuis toujours : elle recevait `[]`.

**Pourquoi seules les colonnes réservées s'ouvrent, et pas `inputs` en
entier.** `inputs` est la table de saisie du parc : adresses, noms de
gestionnaires, commentaires, tout ce qu'un groupe y a mis. Ouvrir « n'importe
quelle colonne d'inputs » à un endpoint de statistiques ouvrirait aussi des
colonnes libres qu'aucun module ne produit et dont rien ne garantit la nature
numérique. Le catalogue de la transversalité, lui, est une **liste close** de
noms que seuls les modules remplissent, dont le type est déclaré et dont
l'écriture est refusée à la saisie. C'est la bonne frontière, et elle se
déplace en ajoutant une entrée au catalogue, pas en touchant à ce fichier.

**Un piège assumé, qu'il faut connaître.** `_query_param_stats` traite `-1`
comme « incomplet » et l'exclut des quartiles. Sur une note de 1 à 4, la
convention est sans danger. Sur une grandeur physique, `-1` est une valeur
possible : aucune des colonnes réservées numériques ne peut valoir -1 (un
besoin, une surface, un degré-heure et un ensoleillement sont positifs ou
nuls), sauf une température intérieure maximale, qui vaudrait -1 °C dans un
bâtiment non chauffé par grand froid. Ce cas est théorique, il n'est pas
corrigé ici, et il est écrit pour qu'il soit trouvé si quelqu'un le rencontre.
Le second piège — les seuils de catégorie 1,5 / 2,5 / 3,5 appliqués à des kWh —
est traité ailleurs, par un avertissement du gardien d'affichage
(`display/guard.py`, `_verifier_categories_sur_grandeur`).
"""


def _colonnes_reservees():
    """Les noms de colonnes que seuls les modules remplissent, ou un ensemble
    vide si le catalogue est illisible.

    Import différé et échec silencieux : une statistique doit continuer de
    fonctionner sur `indicators` même si la transversalité est cassée. Elle
    perd alors les colonnes de module, ce qui est visible, plutôt que de rendre
    une erreur 500 sur tout le tableau de bord.
    """
    try:
        from ...transversalite import catalogue
        return catalogue.colonnes()
    except Exception:
        return frozenset()


def repartir(parametres, cols_ind, cols_inp):
    """`(params_ind, params_inp, ignores)` — à quelle table va chaque paramètre.

    `cols_ind` / `cols_inp` : les colonnes réellement présentes dans
    `{g}indicators` et `{g}inputs`.

    `indicators` est servi d'abord. Un nom présent dans les deux tables est donc
    lu sur `indicators`, qui est son emplacement historique : c'est le sens de
    marche qui ne change aucun tableau de bord existant. Les colonnes réservées
    ne collisionnent pas avec les indicateurs calculés — le catalogue les
    préfixe `BT ` et `PR `, et ces préfixes sont réservés en entier
    (`catalogue.PREFIXES_RESERVES`) — mais l'ordre est posé plutôt que supposé.

    `ignores` nomme ce qui n'a été trouvé nulle part, pour que la réponse puisse
    le dire. Sans cette liste, un paramètre mal orthographié disparaîtrait de la
    réponse sans message et l'utilisateur chercherait longtemps pourquoi une
    colonne qu'il voit dans son parc n'a pas de distribution.
    """
    reservees = _colonnes_reservees()
    params_ind, params_inp, ignores = [], [], []
    for nom in parametres:
        if not isinstance(nom, str) or '"' in nom:
            ignores.append(nom)
        elif nom in cols_ind:
            params_ind.append(nom)
        elif nom in cols_inp and nom in reservees:
            params_inp.append(nom)
        else:
            ignores.append(nom)
    return params_ind, params_inp, ignores
