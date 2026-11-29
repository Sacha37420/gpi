# -*- coding: utf-8 -*-
"""Les seuils d'un indicateur, et tout ce qu'on en déduit. Module **pur**.

**Pourquoi ce module existe.** Les seuils, le sens et les titres d'un
indicateur sont déclarés par sa méthode de calcul, rendus par `/v1/valuedatas`,
honorés par la page carte — et **ignorés** par les statistiques de parc, dont le
SQL découpe les cinq catégories aux valeurs 1,5 / 2,5 / 3,5 écrites en dur
(`stats_get_data._query_param_stats`). Il y avait donc deux vérités sur ce
qu'est « un mauvais bâtiment ». Ce module en fait une seule, et c'est lui que
les deux chemins appellent.

**Ce qu'il ne change pas.** `bornes(None, "direct")` rend exactement le
découpage d'aujourd'hui : 1,5 / 2,5 / 3,5, le plus petit étant le meilleur.
`stats_get_data` passe ce découpage explicitement — les trois nombres ne sont
plus dans le SQL, ils sont ici, nommés.

**La convention de borne, et une divergence connue.** Un intervalle est
`bas < v <= haut` : c'est celle du SQL des statistiques, et la conserver est la
condition de non-régression de `/v1/parcinstantane`. La page carte, elle, range
avec des bornes **strictes** (`donnees-batiments.couleurDonnee` :
`nombre < s1 ? 0 : …`). Les deux ne s'accordent donc pas sur une valeur
exactement égale à un seuil — un 1,5 est « très bon » pour la statistique et
« bon » pour la carte. C'est rare sur des notes, pas impossible (la moyenne d'un
1 et d'un 2), et ce n'est pas corrigé ici : unifier les deux change des couleurs
déjà vues par des utilisateurs, et cela se décide, cela ne se glisse pas.

**`-1` n'est pas une note.** C'est la convention « le calcul n'a pas pu
conclure ». Avec les seuils par défaut, `-1 <= 1,5` : le ranger par `classe()`
en ferait le **meilleur** bâtiment du parc. C'est exactement la faute que le
radar de la carte d'identité a commise. D'où `est_renseigne()`, et le contrat de
`classe()` : elle refuse `-1` au lieu de le classer.
"""

#: Les trois seuils du découpage historique, écrits en dur dans le SQL des
#: statistiques depuis l'origine. Ils ne décrivent qu'une note de 1 à 4.
SEUILS_NOTE = (1.5, 2.5, 3.5)

#: Les quatre titres de repli, dans l'ordre du meilleur au pire. Ce sont les
#: clés historiques de `StatisticalData.categories`, moins `incomplets`.
TITRES_NOTE = ("Très bons", "Bons", "Mauvais", "Très mauvais")

#: Clés de `categories` dans la réponse des statistiques, du meilleur au pire.
#: L'ordre est celui de `bornes()` : il est porté ici pour qu'aucun appelant
#: n'ait à le supposer.
CLES_CATEGORIES = ("tres_bons", "bons", "mauvais", "tres_mauvais")

SENS_DIRECT = "direct"
SENS_INDIRECT = "indirect"

#: Ce qu'un calcul écrit quand il ne peut pas conclure. Exclu des quartiles par
#: le SQL, compté comme « incomplet », et jamais classé.
VALEUR_INCOMPLETE = -1


def nombre(valeur):
    """La valeur en flottant, ou `None` si ce n'en est pas un.

    Accepte les `Decimal` que rend parfois le pilote PostgreSQL et la virgule
    décimale d'une colonne texte. Un booléen est refusé : `True` vaudrait 1,0 et
    passerait pour une note.
    """
    if valeur is None or isinstance(valeur, bool):
        return None
    if isinstance(valeur, (int, float)):
        resultat = float(valeur)
    elif isinstance(valeur, str):
        try:
            resultat = float(valeur.strip().replace(",", "."))
        except (ValueError, AttributeError):
            return None
    else:
        try:
            resultat = float(valeur)
        except (TypeError, ValueError):
            return None
    if resultat != resultat or resultat in (float("inf"), float("-inf")):
        return None
    return resultat


def est_renseigne(valeur):
    """La valeur dit-elle quelque chose du bâtiment ?

    `None` (rien en base) et `-1` (le calcul n'a pas conclu) disent tous deux
    « on ne sait pas ». Les confondre avec une note est la faute que ce module
    existe pour empêcher.
    """
    valide = nombre(valeur)
    return valide is not None and valide != VALEUR_INCOMPLETE


def normaliser_sens(sens):
    """`"indirect"` si la méthode le déclare, `"direct"` sinon.

    `direct` veut dire **plus grand, plus mauvais** — c'est le sens des quatre
    couleurs de la carte, du vert au rouge. Tout ce qui n'est pas exactement
    `indirect` retombe sur `direct`, qui est le comportement actuel des
    statistiques.
    """
    if isinstance(sens, str) and sens.strip().lower() == SENS_INDIRECT:
        return SENS_INDIRECT
    return SENS_DIRECT


def normaliser_seuils(seuils):
    """Les trois seuils, croissants, ou `None` si la méthode n'en déclare pas.

    `None` et non les seuils par défaut : l'appelant doit pouvoir distinguer
    « cet indicateur a ses seuils » de « on lui applique l'échelle de note faute
    de mieux ». C'est de cette distinction que dépend le refus de catégoriser une
    grandeur physique.
    """
    if not isinstance(seuils, (list, tuple)) or len(seuils) != 3:
        return None
    valeurs = [nombre(s) for s in seuils]
    if any(v is None for v in valeurs):
        return None
    ordonnes = tuple(sorted(valeurs))
    if ordonnes[0] == ordonnes[1] or ordonnes[1] == ordonnes[2]:
        # Deux seuils confondus laisseraient une catégorie vide par
        # construction. Mieux vaut dire « pas de seuils » que découper en trois
        # en prétendant quatre.
        return None
    return ordonnes


def normaliser_titres(titres):
    """Les quatre titres, du meilleur au pire, avec repli sur `TITRES_NOTE`.

    Les titres déclarés suivent **le sens de l'indicateur** tel que la méthode
    les a écrits : ils sont rendus tels quels, dans l'ordre où `bornes()` rend
    les intervalles.
    """
    if isinstance(titres, (list, tuple)) and len(titres) == 4:
        propres = [str(t) for t in titres if isinstance(t, (str, int, float))]
        if len(propres) == 4:
            return tuple(propres)
    return TITRES_NOTE


def bornes(seuils, sens):
    """Les quatre intervalles, **du meilleur au pire**.

    Rend quatre couples `(bas, haut)` où `None` vaut l'infini, et où
    l'appartenance s'écrit `bas < v <= haut`. Pour un indicateur `direct`
    (plus grand, plus mauvais), le premier intervalle est `v <= s1` ; pour un
    `indirect`, c'est `v > s3`.

    C'est le seul endroit où l'ordre « meilleur d'abord » est décidé. Les
    quatre comptes du SQL, les quatre couleurs de la carte et la classe de
    sévérité en dépendent, et ils se contrediraient s'ils le posaient chacun.
    """
    s1, s2, s3 = normaliser_seuils(seuils) or SEUILS_NOTE
    croissant = ((None, s1), (s1, s2), (s2, s3), (s3, None))
    if normaliser_sens(sens) == SENS_INDIRECT:
        return tuple(reversed(croissant))
    return croissant


def classe(valeur, seuils, sens):
    """La classe de sévérité : **1 = très bon, 4 = très mauvais**. Ou `None`.

    Rend `None` pour une valeur absente, illisible ou égale à `-1` — jamais une
    classe : c'est ce refus qui empêche un bâtiment non calculé de se retrouver
    en tête des bons.

    Le sens est déjà pris en compte : 1 est toujours le meilleur, pour un
    indicateur direct comme pour un indirect. C'est ce qui permet de moyenner
    des classes venues de méthodes différentes, ce qu'aucune moyenne de valeurs
    brutes ne permettrait.
    """
    if not est_renseigne(valeur):
        return None
    valide = nombre(valeur)
    for rang, (bas, haut) in enumerate(bornes(seuils, sens), start=1):
        if (bas is None or valide > bas) and (haut is None or valide <= haut):
            return rang
    return None  # pragma: no cover - les quatre intervalles couvrent les réels


def orienter(valeur, seuils, sens):
    """La valeur retournée, s'il le faut, pour que **plus grand = plus mauvais**.

    Un indicateur `direct` est rendu tel quel. Un `indirect` est **miroité sur
    l'échelle de ses seuils** : `v' = (s1 + s3) - v`. Sur l'échelle de note
    (1,5 et 3,5), cela envoie 1 sur 4 et 4 sur 1 — exactement le miroir attendu.

    À quoi cela sert, et à quoi cela ne sert pas : la valeur orientée n'existe
    que pour **centrer-réduire** et comparer des indicateurs entre eux. Elle
    n'est jamais affichée, et la classe de sévérité ne s'en déduit pas : elle se
    calcule par `classe()` sur la valeur brute, parce qu'un miroir n'est exact
    que si les seuils sont symétriques autour de leur milieu, ce que rien
    n'impose.
    """
    valide = nombre(valeur)
    if valide is None:
        return None
    if normaliser_sens(sens) == SENS_DIRECT:
        return valide
    reels = normaliser_seuils(seuils) or SEUILS_NOTE
    return (reels[0] + reels[-1]) - valide
