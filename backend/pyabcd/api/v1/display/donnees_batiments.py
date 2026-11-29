# -*- coding: utf-8 -*-
"""
Données affichées sur les points des bâtiments (`$.donnees_batiments`) — vérification.

La page carte colore chaque bâtiment selon **une** donnée, choisie dans une
liste. Cette liste était écrite dans le code : les indicateurs dont le nom
commence par « cotation », « note » ou « quote », rangés par leur premier
titre. Ce bloc la remplace par un réglage :

- `categories` : l'ordre des catégories de la liste ;
- `donnees` : ce qui est affichable, avec sa catégorie, son libellé et sa
  représentation ;
- `defaut_retirees` : les données par défaut que ce groupe écarte pour lui.

**Ce que la page carte en montre dépend de la méthode du filtre.** En vue
toutes méthodes (`kind_id = -1`), les seuls indicateurs finaux — le dernier
indicateur de chaque méthode, la même définition que `/v1/valuedatas`. Pour
une méthode, ses entrées (valeur consolidée, lue en indicators first) et ses
indicateurs. Ce module ne fait pas ce tri : il dit seulement si le réglage est
enregistrable.

**La représentation est facultative pour un indicateur** : absente, la page
carte prend les seuils et le sens de la méthode, si bien qu'un réimport de la
méthode qui les change est suivi. La poser, c'est surcharger.

Module pur, comme tout `display/` : ni base, ni requête.
"""
from ..albert.json_guard import validate
from .regles_carto import REPRESENTATION_LISTE, REPRESENTATION_NUMERIQUE, valeurs_du_type

MAX_DONNEES = 500
MAX_CATEGORIES = 100
LONGUEUR_NOM = 200
LONGUEUR_CATEGORIE = 120

#: Trois seuils croissants découpent l'échelle en quatre couleurs, du meilleur
#: au pire pour un sens `direct`, l'inverse pour `indirect`. C'est la forme des
#: seuils d'un indicateur (`indicators.seuils`, `indicators.sens`).
REPRESENTATION_SEUILS = {
    "type": "object",
    "required": ["mode", "seuils", "sens"],
    "additionalProperties": False,
    "properties": {
        "mode": {"const": "seuils"},
        "seuils": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
        "sens": {"type": "string", "enum": ["direct", "indirect"]},
    },
}

REPRESENTATIONS = {
    "seuils": REPRESENTATION_SEUILS,
    "liste": REPRESENTATION_LISTE,
    "numerique": REPRESENTATION_NUMERIQUE,
}

NATURES = ("entree", "indicateur")

#: Une donnée affichable. `type` est celui de la donnée au moment du réglage
#: (`float`, `int`, une liste `a\b\c` ; `float` pour un indicateur) : il dit
#: quelles représentations conviennent, et le frontend s'en sert pour voir
#: une dérive.
DONNEE_AFFICHEE = {
    "type": "object",
    "required": ["nom", "nature", "type"],
    "additionalProperties": False,
    "properties": {
        "nom": {"type": "string", "minLength": 1, "maxLength": LONGUEUR_NOM},
        "nature": {"type": "string", "enum": list(NATURES)},
        "type": {"type": "string", "maxLength": 4000},
        # Une catégorie que `categories` ne déclare pas existe quand même : elle
        # vient après les catégories déclarées. Ce n'est pas une faute — une
        # donnée par défaut porte la catégorie de son auteur.
        "categorie": {"type": "string", "maxLength": LONGUEUR_CATEGORIE},
        "libelle": {"type": "string", "maxLength": LONGUEUR_NOM},
        "representation": {
            "type": "object",
            "required": ["mode"],
            "properties": {"mode": {"type": "string", "enum": sorted(REPRESENTATIONS)}},
        },
    },
}

CATEGORIE_DONNEES = {
    "type": "object",
    "required": ["nom"],
    "additionalProperties": False,
    "properties": {"nom": {"type": "string", "minLength": 1, "maxLength": LONGUEUR_CATEGORIE}},
}

DONNEES_BATIMENTS = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "categories": {"type": "array", "items": CATEGORIE_DONNEES, "maxItems": MAX_CATEGORIES},
        "donnees": {"type": "array", "items": DONNEE_AFFICHEE, "maxItems": MAX_DONNEES},
        "defaut_retirees": {
            "type": "array",
            "items": {"type": "string", "minLength": 1, "maxLength": LONGUEUR_NOM},
            "maxItems": MAX_DONNEES,
        },
    },
}


def modes_possibles(type_donnee):
    """Les représentations qu'un type admet. Vide : la donnée ne se colore pas."""
    if type_donnee in ("float", "int"):
        return ("seuils", "numerique")
    if valeurs_du_type(type_donnee):
        return ("liste",)
    return ()


def _texte(valeur):
    return valeur.strip() if isinstance(valeur, str) else ""


def verifier_donnees(template, *, colonnes=None):
    """Vérifie `$.donnees_batiments`. Rend `(erreurs, avertissements)`.

    `colonnes` : noms des entrées et indicateurs des méthodes du groupe. Une
    donnée inconnue n'est qu'un **avertissement** : une méthode peut être
    retirée du groupe puis remise, et un réglage qui refuse de s'enregistrer
    pour autant serait intenable.
    """
    bloc = template.get("donnees_batiments") if isinstance(template, dict) else None
    if not isinstance(bloc, dict):
        return [], []

    erreurs = []
    avertissements = []

    categories = bloc.get("categories")
    declarees = {}
    if isinstance(categories, list):
        for rang, categorie in enumerate(categories):
            nom = _texte(categorie.get("nom")) if isinstance(categorie, dict) else ""
            if not nom:
                continue
            if nom in declarees:
                erreurs.append(
                    f"$.donnees_batiments.categories[{rang}] : « {nom} » déjà déclarée en "
                    f"$.donnees_batiments.categories[{declarees[nom]}]"
                )
            else:
                declarees[nom] = rang

    donnees = bloc.get("donnees")
    noms = {}
    if isinstance(donnees, list):
        for rang, donnee in enumerate(donnees):
            chemin = f"$.donnees_batiments.donnees[{rang}]"
            if not isinstance(donnee, dict):
                continue
            nom = _texte(donnee.get("nom"))
            if nom:
                if nom in noms:
                    erreurs.append(
                        f"{chemin}.nom : « {nom} » déjà affichée en $.donnees_batiments.donnees[{noms[nom]}]"
                    )
                else:
                    noms[nom] = rang
                if colonnes is not None and nom not in colonnes:
                    avertissements.append(
                        f"{chemin}.nom : « {nom} » ne figure pas parmi les données des méthodes du "
                        "groupe ; la page carte ne la proposera pas"
                    )

            type_donnee = donnee.get("type") if isinstance(donnee.get("type"), str) else ""
            if nom and not modes_possibles(type_donnee):
                erreurs.append(
                    f"{chemin}.type : « {nom} » est de type « {type_donnee[:40] or '(vide)'} » ; seuls un "
                    "nombre ou une liste de possibilités se colorent — un texte reste lisible dans les bulles"
                )
            e, a = _verifier_representation(donnee.get("representation"), chemin, type_donnee, nom)
            erreurs += e
            avertissements += a

    # Une catégorie déclarée sans donnée du groupe n'est pas avertie : elle
    # ordonne souvent des données par défaut, que ce module ne voit pas, et la
    # page carte n'affiche pas une catégorie vide.

    retirees = bloc.get("defaut_retirees")
    if isinstance(retirees, list):
        vues = set()
        for rang, nom in enumerate(retirees):
            if not isinstance(nom, str):
                continue
            if nom in vues:
                avertissements.append(f"$.donnees_batiments.defaut_retirees[{rang}] : « {nom} » déjà retirée")
            vues.add(nom)
            if nom in noms:
                avertissements.append(
                    f"$.donnees_batiments.defaut_retirees[{rang}] : « {nom} » est aussi affichée par ce "
                    "groupe ; c'est son réglage qui vaut, le retrait est sans objet"
                )

    return erreurs, avertissements


def _verifier_representation(representation, chemin, type_donnee, nom):
    if not isinstance(representation, dict):
        return [], []
    ici = f"{chemin}.representation"
    mode = representation.get("mode")
    schema = REPRESENTATIONS.get(mode)
    if schema is None:
        # Le mode hors liste est déjà dit par le schéma de la donnée.
        return [], []

    erreurs = validate(representation, schema, ici)
    avertissements = []
    modes = modes_possibles(type_donnee)
    if modes and mode not in modes:
        erreurs.append(
            f"{ici}.mode : « {mode} » pour une donnée de type « {type_donnee[:40]} » ; "
            f"ce type se représente en {' ou '.join(f'« {m} »' for m in modes)}"
        )

    if mode == "seuils":
        seuils = representation.get("seuils")
        if (isinstance(seuils, list) and len(seuils) == 3
                and all(isinstance(s, (int, float)) and not isinstance(s, bool) for s in seuils)):
            if not seuils[0] <= seuils[1] <= seuils[2]:
                erreurs.append(f"{ici}.seuils : {seuils} ne sont pas croissants")
        return erreurs, avertissements

    if mode == "numerique":
        bas, haut = representation.get("min"), representation.get("max")
        if all(isinstance(b, (int, float)) and not isinstance(b, bool) for b in (bas, haut)):
            if bas > haut:
                erreurs.append(f"{ici} : min ({bas}) supérieur à max ({haut})")
            elif bas == haut:
                avertissements.append(f"{ici} : min et max égaux ({bas}) ; tous les bâtiments auront la même couleur")
        return erreurs, avertissements

    ordre = representation.get("ordre")
    hors = representation.get("hors_echelle")
    if not isinstance(ordre, list) or not isinstance(hors, list):
        return erreurs, avertissements
    ordre = [v for v in ordre if isinstance(v, str)]
    hors = [v for v in hors if isinstance(v, str)]
    if len(set(ordre)) != len(ordre):
        erreurs.append(f"{ici}.ordre : une valeur y figure deux fois ; elle aurait deux couleurs")
    communes = sorted(set(ordre) & set(hors))
    if communes:
        erreurs.append(f"{ici} : {', '.join(communes[:5])} à la fois sur l'échelle et hors échelle")
    possibilites = valeurs_du_type(type_donnee)
    if possibilites:
        etrangeres = sorted({v for v in ordre + hors if v not in possibilites})
        if etrangeres:
            erreurs.append(f"{ici} : {', '.join(etrangeres[:5])} ne sont pas des possibilités de « {nom} »")
        oubliees = [p for p in possibilites if p not in ordre and p not in hors]
        if oubliees:
            avertissements.append(
                f"{ici} : {', '.join(oubliees[:5])}{'…' if len(oubliees) > 5 else ''} ni sur l'échelle ni "
                "hors échelle ; les bâtiments qui portent ces valeurs seront gris"
            )
    if not ordre:
        avertissements.append(f"{ici}.ordre : aucune valeur sur l'échelle ; tous les bâtiments seront gris")
    return erreurs, avertissements


# ── Données par défaut ───────────────────────────────────────────────────────
#
# Communes à tous les groupes, rangées dans une table à elles
# (`carte_donnees_defaut`). Pour un groupe, sa propre donnée du même nom
# remplace la donnée par défaut — pour lui seul ; il peut aussi en retirer une
# sans la redéfinir (`defaut_retirees`). Une donnée ne devient donnée par
# défaut que par un geste explicite : rien ne remonte d'un groupe en silence.


def verifier_donnee_defaut(donnee):
    """Une donnée qu'on ajoute aux valeurs par défaut. Rend `(erreurs, avertissements)`.

    Pas de liste de colonnes ici : une donnée par défaut vaut pour des groupes
    qui n'ont pas les mêmes méthodes, et elle est proposée à chacun selon les
    siennes.
    """
    if not isinstance(donnee, dict):
        return ["$.donnee : une donnée doit être un objet JSON"], []
    erreurs = validate(donnee, DONNEE_AFFICHEE, "$.donnee")
    e, a = verifier_donnees({"donnees_batiments": {"donnees": [donnee]}})
    renommer = lambda messages: [m.replace("$.donnees_batiments.donnees[0]", "$.donnee", 1)  # noqa: E731
                                 for m in messages]
    return erreurs + renommer(e), renommer(a)


def ranger_donnee_defaut(existantes, donnee):
    """Les données par défaut, `donnee` ajoutée en dernier — ou remplaçant à sa
    place celle du même nom. Rend `(données, remplacée)`.

    L'ordre est celui des ajouts : c'est lui qui ordonne les catégories que
    seules les données par défaut nomment.
    """
    gardees = [d for d in (existantes or []) if isinstance(d, dict)]
    nom = donnee.get("nom")
    for rang, existante in enumerate(gardees):
        if existante.get("nom") == nom:
            return gardees[:rang] + [donnee] + gardees[rang + 1:], True
    return gardees + [donnee], False


def retirer_donnee_defaut(existantes, nom):
    """Les données par défaut sans celle qui s'appelle `nom`. Rend `(données, retirée)`."""
    gardees = [d for d in (existantes or []) if isinstance(d, dict)]
    restantes = [d for d in gardees if d.get("nom") != nom]
    return restantes, len(restantes) != len(gardees)
