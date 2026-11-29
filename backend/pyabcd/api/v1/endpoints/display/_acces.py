"""Contrôle d'accès commun aux endpoints de lecture des blocs de module.

Deux conditions, et la seconde est la nouveauté :

1. **Être membre du groupe.** Comme partout ailleurs. Aucun rôle n'est exigé :
   c'est tout l'objet de la décision prise (voir `display/capacites.py`).
2. **Que le template du groupe déclare le bloc.** Le paramétrage du groupe
   *est* l'autorisation. Un bloc qu'aucun élément ne pose n'est pas construit,
   et la réponse dit pourquoi — pas « accès refusé », mais « personne ne l'a
   affiché », ce qui est la vérité et oriente vers le bon geste.

**Ce que ces endpoints ne reçoivent pas**, et c'est volontaire : ni nom de
bloc, ni identifiant d'étude. Les blocs viennent du template, l'étude est
retrouvée depuis le groupe et le bâtiment. Un client ne peut donc demander ni
un bloc que personne n'a posé, ni l'étude d'un autre groupe : il n'y a pas de
paramètre pour le dire. Comparer avec `thermal_balance/_access.py`, qui garde
le module lui-même et reste strictement ADMIN : rien n'y est assoupli.
"""
from django.http import JsonResponse
from rest_framework import status

from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...agents import templates as templates_stockes
from ...display import agent as agent_affichage
from ...display import capacites as cap

NON_MEMBRE = "Accès refusé : vous n'êtes pas membre de ce groupe"


def _email(request):
    utilisateur = getattr(request, "user", None)
    if isinstance(utilisateur, dict):
        return utilisateur.get("email")
    return getattr(utilisateur, "email", None)


def _groupe_valide(request, brut):
    """`(group_id, None)` ou `(None, réponse d'erreur)`."""
    if not brut:
        return None, JsonResponse({"error": "MISSING_GROUP_ID"},
                                  status=status.HTTP_400_BAD_REQUEST)
    try:
        group_id = int(brut)
    except (TypeError, ValueError):
        return None, JsonResponse({"error": "INVALID_GROUP_ID"},
                                  status=status.HTTP_400_BAD_REQUEST)
    email = _email(request)
    if not email or not autorization(email).group(group_id):
        return None, JsonResponse({"error": NON_MEMBRE},
                                  status=status.HTTP_403_FORBIDDEN)
    return group_id, None


def _template_du_groupe(group_id, type_template):
    """Le template enregistré du groupe, relu, ou `None`.

    Lecture tolérante par `templates_stockes.objet` : un template illisible rend
    `None`, donc **aucune** capacité. C'est le sens de marche voulu — un
    paramétrage cassé fait perdre des blocs, il n'en ouvre pas.
    """
    colonne = templates_stockes.COLONNES[type_template]
    DB = database("usergroup")
    if colonne not in set(DB.get_columns()):
        return None
    lignes = DB.get_rows_where([["id", "=", group_id]])
    if not lignes:
        return None
    return templates_stockes.objet(lignes[0].get(colonne))


def capacites_de_la_fiche(request, brut_group_id):
    """`(group_id, capacites, None)` ou `(None, None, réponse d'erreur)`.

    `capacites` peut être vide : ce n'est pas une erreur, c'est un groupe dont
    la carte d'identité n'affiche aucun bloc de module. La réponse sera alors
    un dictionnaire de blocs vide, et le frontend n'a rien à dessiner.
    """
    group_id, erreur = _groupe_valide(request, brut_group_id)
    if erreur is not None:
        return None, None, erreur
    template = _template_du_groupe(group_id, agent_affichage.CARTE)
    return group_id, cap.capacites_de_la_carte(template), None


def capacites_du_tableau(request, brut_group_id):
    """Même contrat, pour le tableau de bord du parc."""
    group_id, erreur = _groupe_valide(request, brut_group_id)
    if erreur is not None:
        return None, None, erreur
    template = _template_du_groupe(group_id, agent_affichage.TABLEAU)
    return group_id, cap.capacites_du_tableau(template), None


def blocs_refuses(capacites, blocs_possibles):
    """`{bloc: motif}` pour les blocs que le template ne déclare pas.

    Rendus dans la réponse à côté des blocs construits. Les énumérer plutôt que
    les taire a une raison précise : sans eux, un frontend qui reçoit une
    réponse vide ne sait pas distinguer « rien de déclaré » de « rien de
    calculé », et affiche « erreur » dans les deux cas. Avec eux, il affiche la
    phrase qui convient — et un administrateur qui lit la réponse comprend quel
    geste ouvrirait le bloc.
    """
    return {bloc: cap.refus(bloc) for bloc in blocs_possibles if bloc not in capacites}
