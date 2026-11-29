# -*- coding: utf-8 -*-
"""Endpoint : indique en clair si l'utilisateur courant est administrateur.

Réutilise ``autorization.admin()`` (Utils/autorized.py), seule source de vérité
de la notion d'admin côté backend, pour que le frontend puisse conditionner
l'affichage (ex. bouton d'export Excel « avec formules ») exactement au même
critère — sans le réimplémenter ni risquer de diverger. L'export lui-même reste
sécurisé de son côté (cf. calculation_export.py) : cet endpoint ne fait que
renseigner l'UI, il n'accorde aucun droit.

« Administrateur » signifie désormais « porte le rôle ADMIN dans la table
profil » : voir ``autorization.admin()``. Pour connaître *tous* les rôles de
l'utilisateur — ils sont cumulables — utiliser ``authme`` (me.py).
"""
import logging
from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_spectacular.utils import extend_schema
from ...Utils.autorized import autorization, current_email

logger = logging.getLogger(__name__)


@extend_schema(
    responses={
        200: {
            'type': 'object',
            'properties': {
                'is_admin': {'type': 'boolean'},
                'email': {'type': 'string', 'nullable': True},
            },
        },
        500: {'type': 'object', 'properties': {'error': {'type': 'string'}}},
    },
    summary="Indique si l'utilisateur courant est administrateur",
    description="Renvoie {is_admin, email}. Basé sur autorization.admin() (backend).",
)
@api_view(['GET'])
def is_admin(request):
    email = current_email(request)
    if not email:
        # Authentifié sans email exploitable, ou anonyme en mode guest : pas admin.
        return JsonResponse({'is_admin': False, 'email': None}, status=status.HTTP_200_OK)
    try:
        admin = bool(autorization(email).admin())
    except Exception as e:
        logger.error("is_admin: échec de la vérification pour %r : %s", email, e)
        return JsonResponse(
            {'error': 'Erreur interne lors de la vérification des droits'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
    return JsonResponse({'is_admin': admin, 'email': email}, status=status.HTTP_200_OK)
