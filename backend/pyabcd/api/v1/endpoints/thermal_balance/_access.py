"""Contrôle d'accès commun à tous les endpoints du module Bilan thermique.

Le module entier est réservé au rôle ADMIN — lecture comprise : pages, études,
tâches, orchestration du parc, catalogues et réglages. Un calcul de bilan
mobilise le pod de l'API pendant des minutes et le verrou « un seul travail
lourd à la fois » bloque toute la plateforme pendant ce temps ; seul un
administrateur décide d'en lancer, et les étapes qui y préparent (étude,
environnement, enveloppe, météo) n'ont de sens que pour lui.

Ce qui reste ouvert à tous les membres du groupe, ce sont les **résultats
projetés dans le parc** (colonnes réservées « BT … » des cartes d'identité,
statistiques, tableau) : ils passent par la transversalité
(`v1/transversaliteprojeter`, `lecture_thermique`) et par les endpoints
ordinaires des valeurs, pas par ce module.

L'appartenance au groupe reste exigée en plus du rôle : ADMIN ouvre le module,
il n'ouvre pas les données d'un groupe dont l'utilisateur n'est pas membre.
"""
from django.http import JsonResponse
from rest_framework import status

from ...Utils.autorized import autorization, current_email
from .....models import ThermalStudy

ADMIN_REQUIRED = "Accès refusé : le module Bilan thermique est réservé au rôle ADMIN"
NOT_A_MEMBER = "Accès refusé : vous n'êtes pas membre de ce groupe"


def module_refusal(request, group_id=None):
    """Rend la réponse 403 qui convient, ou `None` si l'accès est permis.

    Le groupe est contrôlé d'abord, quand il est connu : un utilisateur hors du
    groupe apprend qu'il n'en est pas membre, pas qu'il lui manque un rôle.
    Sans `group_id` (catalogues, réglages globaux), seul le rôle compte.
    """
    email = current_email(request)
    # `autorization(None)` prendrait None pour une requête et lèverait : sans
    # email (mode invité sans jeton), le refus est rendu avant de l'appeler.
    if not email:
        return JsonResponse({'error': "Accès refusé : connexion requise"}, status=status.HTTP_403_FORBIDDEN)
    A = autorization(email)
    if group_id is not None and not A.group(group_id):
        return JsonResponse({'error': NOT_A_MEMBER}, status=status.HTTP_403_FORBIDDEN)
    if not A.admin():
        return JsonResponse({'error': ADMIN_REQUIRED}, status=status.HTTP_403_FORBIDDEN)
    return None


def study_for_request(request, study_id):
    """Rend (study, None) si l'accès est permis, sinon (None, réponse d'erreur).

    Même règle en lecture et en écriture : membre du groupe de l'étude et ADMIN.
    """
    try:
        study_id = int(study_id)
    except (TypeError, ValueError):
        return None, JsonResponse({'error': 'study_id requis (entier)'}, status=status.HTTP_400_BAD_REQUEST)
    study = ThermalStudy.objects.filter(pk=study_id).first()
    if study is None:
        return None, JsonResponse({'error': "Étude introuvable (elle a pu être supprimée avec ses lignes)."},
                                  status=status.HTTP_404_NOT_FOUND)
    refusal = module_refusal(request, study.group_id)
    if refusal is not None:
        return None, refusal
    return study, None
