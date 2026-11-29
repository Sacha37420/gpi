# -*- coding: utf-8 -*-
"""Endpoints d'administration des rôles : catalogue, utilisateurs, attribution.

Réservés au rôle ADMIN (décorateur ``admin_required``). Les rôles sont
**cumulables** : un utilisateur en porte zéro, un ou plusieurs, et ses droits
sont l'union de ce qu'ils accordent.

Les tables sont désignées sans schéma, comme dans cadriciel/auth/users_view.py :
c'est le search_path (CADRICIEL_PG_DB_SCHEMA) qui les résout.
"""
import logging

from django.db import connection, transaction
from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_spectacular.utils import extend_schema

from ...Utils.admin_required import admin_required

logger = logging.getLogger(__name__)

ADMIN_ROLE = "ADMIN"


@extend_schema(
    responses={
        200: {
            'type': 'object',
            'properties': {
                'roles': {
                    'type': 'array',
                    'items': {
                        'type': 'object',
                        'properties': {
                            'id': {'type': 'integer'},
                            'name': {'type': 'string'},
                        },
                    },
                },
            },
        },
    },
    summary="Catalogue des rôles applicatifs",
    description="Liste les rôles attribuables. Réservé aux administrateurs.",
)
@api_view(['GET'])
@admin_required
def roles_list(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT id, name FROM roles ORDER BY name")
        roles = [{'id': row[0], 'name': row[1]} for row in cursor.fetchall()]
    return JsonResponse({'roles': roles}, status=status.HTTP_200_OK)


@extend_schema(
    responses={
        200: {
            'type': 'object',
            'properties': {
                'users': {
                    'type': 'array',
                    'items': {
                        'type': 'object',
                        'properties': {
                            'id': {'type': 'integer'},
                            'email': {'type': 'string'},
                            'roles': {'type': 'array', 'items': {'type': 'string'}},
                        },
                    },
                },
            },
        },
    },
    summary="Utilisateurs et leurs rôles",
    description=(
        "Liste tous les utilisateurs connus avec leurs rôles. Un utilisateur "
        "n'apparaît qu'après sa première connexion (création par /api/user). "
        "Réservé aux administrateurs."
    ),
)
@api_view(['GET'])
@admin_required
def users_roles_list(request):
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT
                u.id,
                u.email,
                COALESCE(
                    array_agg(r.name ORDER BY r.name) FILTER (WHERE r.name IS NOT NULL),
                    ARRAY[]::varchar[]
                ) AS roles
            FROM users u
            LEFT JOIN profil p ON p.utilisateur_id = u.id
            LEFT JOIN roles r ON r.id = p.role_id
            GROUP BY u.id, u.email
            ORDER BY u.email
        """)
        users = [
            {'id': row[0], 'email': row[1], 'roles': list(row[2] or [])}
            for row in cursor.fetchall()
        ]
    return JsonResponse({'users': users}, status=status.HTTP_200_OK)


@extend_schema(
    request={
        'application/json': {
            'type': 'object',
            'properties': {
                'user_id': {'type': 'integer'},
                'roles': {'type': 'array', 'items': {'type': 'string'}},
            },
            'required': ['user_id', 'roles'],
        },
    },
    responses={
        200: {
            'type': 'object',
            'properties': {
                'id': {'type': 'integer'},
                'email': {'type': 'string'},
                'roles': {'type': 'array', 'items': {'type': 'string'}},
            },
        },
        400: {'type': 'object', 'properties': {'error': {'type': 'string'}}},
        403: {'type': 'object', 'properties': {'error': {'type': 'string'}}},
        404: {'type': 'object', 'properties': {'error': {'type': 'string'}}},
    },
    summary="Remplace les rôles d'un utilisateur",
    description=(
        "Remplace l'ensemble des rôles de l'utilisateur par la liste fournie "
        "(liste vide = aucun rôle). Refuse de retirer le dernier ADMIN. "
        "Réservé aux administrateurs."
    ),
)
@api_view(['POST'])
@admin_required
def user_set_roles(request):
    data = request.data or {}

    user_id = data.get('user_id')
    try:
        user_id = int(user_id)
    except (TypeError, ValueError):
        return JsonResponse(
            {'error': "user_id est requis et doit être un entier."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    roles_demandes = data.get('roles')
    if not isinstance(roles_demandes, list):
        return JsonResponse(
            {'error': "roles est requis et doit être une liste (éventuellement vide)."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    # Normalisation : les rôles sont seedés en MAJUSCULES.
    roles_demandes = sorted({str(nom).strip().upper() for nom in roles_demandes if str(nom).strip()})

    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT id, email FROM users WHERE id = %s", [user_id])
                utilisateur = cursor.fetchone()
                if not utilisateur:
                    return JsonResponse(
                        {'error': f"Utilisateur {user_id} introuvable."},
                        status=status.HTTP_404_NOT_FOUND,
                    )
                email = utilisateur[1]

                # Un nom de rôle inconnu est refusé en listant les noms réels :
                # une faute de frappe retirerait silencieusement un droit.
                cursor.execute("SELECT name FROM roles")
                roles_connus = {row[0] for row in cursor.fetchall()}
                inconnus = [nom for nom in roles_demandes if nom not in roles_connus]
                if inconnus:
                    return JsonResponse(
                        {
                            'error': (
                                f"Rôle(s) inconnu(s) : {', '.join(inconnus)}. "
                                f"Rôles disponibles : {', '.join(sorted(roles_connus))}."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                # Garde-fou : ne pas retirer le dernier administrateur. Sans lui,
                # un décochage laisse une application que plus personne ne peut
                # administrer, et la page de gestion devient inaccessible.
                if ADMIN_ROLE not in roles_demandes:
                    cursor.execute("""
                        SELECT COUNT(*)
                        FROM profil p
                        JOIN roles r ON r.id = p.role_id
                        WHERE r.name = %s AND p.utilisateur_id <> %s
                    """, [ADMIN_ROLE, user_id])
                    autres_admins = cursor.fetchone()[0]
                    if autres_admins == 0:
                        return JsonResponse(
                            {
                                'error': (
                                    "Refusé : cet utilisateur est le dernier administrateur. "
                                    "Attribuez ADMIN à un autre compte avant de le lui retirer."
                                )
                            },
                            status=status.HTTP_403_FORBIDDEN,
                        )

                # Retire ce qui n'est plus demandé — y compris les attributions
                # sans rôle (role_id NULL), qui n'accordent rien.
                if roles_demandes:
                    cursor.execute("""
                        DELETE FROM profil
                        WHERE utilisateur_id = %s
                          AND (
                            role_id IS NULL
                            OR role_id NOT IN (SELECT id FROM roles WHERE name = ANY(%s))
                          )
                    """, [user_id, roles_demandes])
                    # ON CONFLICT s'appuie sur la contrainte d'unicité posée par
                    # la migration 0005 : rejouer l'appel ne duplique rien.
                    cursor.execute("""
                        INSERT INTO profil (utilisateur_id, role_id)
                        SELECT %s, id FROM roles WHERE name = ANY(%s)
                        ON CONFLICT DO NOTHING
                    """, [user_id, roles_demandes])
                else:
                    cursor.execute("DELETE FROM profil WHERE utilisateur_id = %s", [user_id])

                cursor.execute("""
                    SELECT COALESCE(
                        array_agg(r.name ORDER BY r.name) FILTER (WHERE r.name IS NOT NULL),
                        ARRAY[]::varchar[]
                    )
                    FROM profil p
                    LEFT JOIN roles r ON r.id = p.role_id
                    WHERE p.utilisateur_id = %s
                """, [user_id])
                roles_effectifs = list(cursor.fetchone()[0] or [])

        logger.info("Rôles de %s (id=%s) fixés à %s", email, user_id, roles_effectifs)
        return JsonResponse(
            {'id': user_id, 'email': email, 'roles': roles_effectifs},
            status=status.HTTP_200_OK,
        )

    except Exception as e:
        logger.error("user_set_roles : échec pour user_id=%s : %s", user_id, e)
        return JsonResponse(
            {'error': "Erreur interne lors de la mise à jour des rôles"},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
