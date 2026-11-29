# -*- coding: utf-8 -*-
"""
Ce qu'un template d'un groupe a le droit de nommer : colonnes et fonds de carte.

Le gardien des templates (`api/v1/display/`) prévoit depuis le début un
paramètre `colonnes=`, et personne ne le renseignait : faute de liste, un
`field` mal orthographié passait sans un mot. Ce module la fournit — et il vit
ici, dans la couche endpoint, parce que `display/` est un paquet **pur**,
exercé sans base par `run_pure_tests.py`. Y importer `database` le rendrait
intestable.

**Ce sont des noms d'affichage, pas des noms de colonnes SQL.** Un template
écrit `Nom établissement`, pas `nom_etablissement` : c'est ce que le renderer
cherche dans `actualValues`, et ce que la page carte demande à
`getBatValues`. On lit donc `inputs.name` et `indicators.name`, sans passer
par `simplify`.

**Les kinds du groupe, et non tous les kinds.** Même convention que
`calculation_errors_get._resolve_kind_ids` : le champ `calculation` du groupe
porte la liste des kinds, avec repli sur l'ensemble de la table `kind`. Un
groupe mêle plusieurs kinds, et c'est pourquoi une colonne inconnue reste un
avertissement et non une erreur : elle peut exister pour l'un et pas pour
l'autre.
"""

import json
import logging

from ...Database.BDD import database

logger = logging.getLogger(__name__)


def kind_ids_du_groupe(group_row):
    """Kinds d'un groupe, avec repli sur tous les kinds de la table."""
    brut = (group_row or {}).get("calculation") or ""
    if brut:
        try:
            ids = [int(x) for x in json.loads(brut)]
            if ids:
                return ids
        except Exception:
            logger.info("groupe %s : champ `calculation` illisible", (group_row or {}).get("id"))
    return [k.get("id") for k in database("kind").get_all_rows() if k.get("id") is not None]


def elements_du_tableau(group_row):
    """`{identifiant: élément}` du tableau de bord enregistré du groupe, ou `None`.

    `None` dès que la liste n'est pas connue avec certitude : pas de colonne, pas
    de template enregistré, JSON illisible, ou pas de liste `elements`. Le gardien
    du plan de rapport se tait alors sur les éléments cités, ce qui est le bon
    défaut — refuser sur une liste qu'on n'a pas lue serait refuser au hasard.

    **Un cas à ne pas confondre** : un groupe sans `globaltemplate` enregistré
    affiche quand même un tableau de bord, celui par défaut, défini côté frontend
    (`default-dashboard-template.const.ts`), dont le serveur ne connaît pas les
    identifiants. C'est exactement le cas qui rend `None` — et non un ensemble
    vide, qui ferait refuser un plan citant les éléments du tableau par défaut
    alors qu'il est juste.

    Le dictionnaire en dit plus que la liste de ses clés : il permet au gardien
    d'avertir qu'un élément à liste explicite de paramètres est reproduit par
    méthode, et à l'agent du rapport d'énumérer les types.
    """
    brut = (group_row or {}).get("globaltemplate")
    if not brut:
        return None
    try:
        template = json.loads(brut) if isinstance(brut, str) else brut
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(template, dict):
        return None
    elements = template.get("elements")
    if not isinstance(elements, list):
        return None
    return {
        element["id"]: element
        for element in elements
        if isinstance(element, dict) and isinstance(element.get("id"), str)
    }


def colonnes_reservees_du_parc(group_row):
    """Les colonnes réservées que la projection a **réellement créées** dans le
    parc de ce groupe. Rend un ensemble, vide si rien n'est lisible.

    **Pourquoi cette fonction existe.** Les déclarations d'inputs viennent des
    classeurs de méthode, mais la projection transversale, elle, crée la
    colonne dans `{g}inputs` dès qu'une valeur existe
    (`projection.plan_d_ecriture`) — sans passer par une déclaration. Un groupe
    dont un bâtiment a un bilan thermique calculé porte donc « BT Besoin de
    chauffage (kWh) », remplie, alors que ce nom peut n'être déclaré nulle
    part. Sans cette lecture, cette colonne était invisible à
    `noms_de_colonnes` : le gardien l'aurait avertie comme inconnue, le schéma
    de génération l'aurait interdite à l'assistant, et `lister_champs` aurait
    répondu que la donnée n'existe pas — sur un parc qui la porte.

    Seules les colonnes **présentes** sont rendues, pas tout le catalogue :
    offrir « BT Besoin de refroidissement » à un groupe qui n'a jamais lancé de
    calcul ferait poser des graphiques vides pour toujours.
    """
    try:
        from ...transversalite import catalogue as cat

        prefixe = (group_row or {}).get("tablename")
        if not prefixe:
            return set()
        DB = database(f"{prefixe}inputs")
        if not DB.check().exist():
            return set()
        presentes = set(DB.get_columns())
        # La comparaison porte sur la COLONNE (forme simplifiée), le résultat
        # sur le NOM d'affichage : c'est le nom qu'un template écrit.
        return {e.nom for e in cat.CATALOGUE if e.colonne in presentes}
    except Exception:
        logger.exception("Lecture des colonnes réservées du parc impossible")
        return set()


def noms_de_colonnes(group_row):
    """Noms d'affichage des champs et indicateurs des kinds du groupe, **et**
    les colonnes réservées que la projection a créées dans son parc.

    Rend `None` — et non un ensemble vide — si la lecture échoue : le gardien
    traite `colonnes=None` comme « liste inconnue » et se tait, là où un
    ensemble vide ferait avertir sur **tous** les champs du template.
    """
    try:
        noms = set()
        for table in ("inputs", "indicators"):
            DB = database(table)
            for kind_id in kind_ids_du_groupe(group_row):
                for ligne in DB.get_rows_from_attr("kind_id", kind_id) or []:
                    if ligne.get("name"):
                        noms.add(ligne["name"])
        noms |= colonnes_reservees_du_parc(group_row)
        return noms or None
    except Exception:
        logger.exception("Lecture des colonnes du groupe impossible")
        return None


def noms_de_cartes():
    """Noms des fonds enregistrés — les sources, importées ou WFS.

    La table `map` n'est **pas** rattachée à un groupe : les fonds sont
    communs à toute l'instance, comme `/v1/maplist` le rend. Ce ne sont pas
    les cartes de la page carte : celles-ci sont les règles du groupe
    (`noms_des_cartes_de`).

    Rend `None` si la lecture échoue, pour la même raison que ci-dessus.
    """
    try:
        noms = {m.get("name") for m in database("map").get_all_rows() or [] if m.get("name")}
        return noms or None
    except Exception:
        logger.exception("Lecture des fonds de carte impossible")
        return None


def noms_des_cartes_de(template):
    """Les cartes de la page carte d'un groupe : une par règle effective (les
    siennes, puis les règles par défaut qu'il garde), sous son nom.

    C'est ce que le sommaire range. Rend `None` si les règles par défaut n'ont
    pas pu être lues : le gardien se tait alors sur les noms inconnus plutôt
    que d'avertir sur tous.
    """
    # Importés ici : `map_regles_defaut` importe ce module.
    from ...display.regles_carto import noms_des_cartes
    from ..maps.map_regles_defaut import lire_regles_defaut

    try:
        return set(noms_des_cartes(template, lire_regles_defaut()))
    except Exception:
        logger.exception("Lecture des règles par défaut impossible")
        return None
