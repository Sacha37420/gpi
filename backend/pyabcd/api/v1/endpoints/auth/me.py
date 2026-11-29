# -*- coding: utf-8 -*-
"""Endpoint : rôles applicatifs de l'utilisateur courant.

Complète ``authisadmin`` (is_admin.py), qui ne répond que par oui ou non. Le
frontend conditionne l'affichage sur plusieurs rôles cumulables : il lui faut
la liste, pas un booléen.

Cet endpoint ne renseigne que l'interface — **il n'accorde aucun droit**. Les
endpoints sensibles refusent eux-mêmes un appel non autorisé (cf
``admin_required`` et ``autorization.admin()``) : masquer un bouton n'est pas
une protection.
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
                'email': {'type': 'string', 'nullable': True},
                'roles': {'type': 'array', 'items': {'type': 'string'}},
                'is_admin': {'type': 'boolean'},
            },
        },
        500: {'type': 'object', 'properties': {'error': {'type': 'string'}}},
    },
    summary="Rôles applicatifs de l'utilisateur courant",
    description=(
        "Renvoie {email, roles, is_admin}. Les rôles viennent de la table "
        "profil (cumulables) et sont en MAJUSCULES."
    ),
)
@api_view(['GET'])
def me(request):
    email = current_email(request)
    if not email:
        # Authentifié sans email exploitable, ou anonyme en mode guest.
        return JsonResponse(
            {'email': None, 'roles': [], 'is_admin': False},
            status=status.HTTP_200_OK,
        )
    try:
        A = autorization(email)
        roles = A.roles()
        return JsonResponse(
            {'email': email, 'roles': roles, 'is_admin': A.admin()},
            status=status.HTTP_200_OK,
        )
    except Exception as e:
        logger.error("authme : échec de la lecture des rôles pour %r : %s", email, e)
        return JsonResponse(
            {'error': 'Erreur interne lors de la lecture des rôles'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
