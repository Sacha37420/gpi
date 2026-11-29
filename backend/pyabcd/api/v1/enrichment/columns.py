"""
Retrouver les colonnes du parc sous un nom canonique — une seule fois.

Les quatre endpoints d'enrichissement cherchaient la colonne « Adresse » de
trois façons différentes : `api_adresse_unit.py` par
`simplify(c) == simplify("adresse")`, les trois autres par
`c.lower() == "adresse"`. Deux parcs nommés différemment se comportaient donc
différemment selon l'API appelée — et le second test échoue dès qu'une colonne
porte un accent, une majuscule interne ou un espace, là où `simplify()` les
absorbe.

Une seule résolution ici, par `simplify()`, la même normalisation que celle
qui nomme les colonnes à l'import et que `value_set.py` emploie pour écrire.
"""

from ..Utils.identifiants import L_identifiants
from ..Utils.Text import simplify

#: Colonnes dont l'enrichissement a besoin, sous leur nom métier. La valeur est
#: le nom tel qu'un utilisateur l'écrirait ; la clé, le nom par lequel le code
#: la désigne.
CANONIQUES = {
    "adresse": "Adresse",
    "commune": "Commune",
    "latitude": "_latitude_",
    "longitude": "_longitude_",
}


def resoudre(colonnes_reelles, attendues=None):
    """Associe chaque nom canonique à la colonne réelle du parc.

    Rend `{cle_canonique: nom_de_colonne}` pour celles qui existent. Une clé
    absente du résultat signale une colonne manquante : l'appelant décide si
    c'est bloquant — l'adresse l'est pour géocoder, la latitude ne l'est pas
    puisque c'est précisément ce qu'on va écrire.
    """
    cibles = attendues or CANONIQUES
    index = {simplify(c): c for c in colonnes_reelles}
    trouvees = {}
    for cle, nom_metier in cibles.items():
        reelle = index.get(simplify(nom_metier))
        if reelle is not None:
            trouvees[cle] = reelle
    return trouvees


def manquantes(resolues, requises):
    """Clés canoniques requises mais absentes, pour un message d'erreur utile."""
    return [cle for cle in requises if cle not in resolues]


def colonnes_triplet():
    """Noms simplifiés des trois identifiants, jamais écrivables.

    `L_identifiants` est l'ordre de la source : Id Section, Id Batiment, Id
    Site. On ne s'y fie pas pour l'ordre — seulement pour l'appartenance.
    """
    return {simplify(nom) for nom in L_identifiants}


def nom_colonne(nom_metier):
    """Nom de colonne correspondant à un nom de champ métier."""
    return simplify(nom_metier)
