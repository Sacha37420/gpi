from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.db import connection
from drf_spectacular.utils import extend_schema
import logging

logger = logging.getLogger(__name__)

# Rôles attribués à tout nouvel utilisateur : lecture, plus saisie et import
# de données (ni suppression, ni configuration).
DEFAULT_ROLES = ['GUEST', 'CONTRIBUTEUR']

class UsersViewSet(APIView):
    @extend_schema(
        operation_id='get_user', 
        responses={
            200: {
                'type': 'object',
                'properties': {
                    'email': {'type': 'string'},
                    'orion_id': {'type': 'string'},
                    'info': {'type': 'object'},
                    'roles': {'type': 'array', 'items': {'type': 'string'}},
                    'email_verified': {'type': 'boolean'},
                    'name': {'type': 'string'},
                    'preferred_username': {'type': 'string'},
                    'given_name': {'type': 'string'},
                    'family_name': {'type': 'string'},
                }
            },
            500: {'type': 'object', 'properties': {'error': {'type': 'string'}}}
        },
        summary="Récupérer ou créer un utilisateur",
        description="Retourne les informations de l'utilisateur connecté ou le crée s'il n'existe pas.",
        request=None,
    )
    def get(self, request):
        logger.info("🔍 UserView: Requête reçue")
        # /api/user exige un utilisateur authentifié (claims JWT). En mode guest sans
        # token, request.user est AnonymousUser (pas de .get) -> 401 propre, pas un 500.
        if not getattr(request.user, 'is_authenticated', False) or not hasattr(request.user, 'get'):
            return Response(
                {'error': 'Authentification requise'},
                status=status.HTTP_401_UNAUTHORIZED
            )
        user_email = request.user.get('email')
        orion_id = request.user.get('sub')
        email_verified = request.user.get('email_verified')
        name = request.user.get('name')
        preferred_username = request.user.get('preferred_username')
        given_name = request.user.get('given_name')
        family_name = request.user.get('family_name')
        email = request.user.get('email')

        try:
            # Chercher ou créer l'utilisateur avec SQL pur
            with connection.cursor() as cursor:
                # Recherche de l'utilisateur
                cursor.execute("""
                    SELECT 
                        u.id,
                        u.email,
                        u.orion_id,
                        u.info,
                        COALESCE(array_agg(r.name) FILTER (WHERE r.name IS NOT NULL), ARRAY[]::varchar[]) AS roles
                    FROM users u
                    LEFT JOIN profil p ON p.utilisateur_id = u.id
                    LEFT JOIN roles r ON r.id = p.role_id
                    WHERE u.email = %s
                    GROUP BY u.id, u.email, u.orion_id, u.info
                """, [user_email])
                
                user = cursor.fetchone()

                if not user:
                    # Créer l'utilisateur - laissons PostgreSQL gérer l'ID
                    cursor.execute("""
                        INSERT INTO users (email, orion_id, info)
                        VALUES (%s, %s, %s::jsonb)
                        RETURNING id, email, orion_id, info
                    """, [user_email, orion_id, '{}'])
                    
                    new_user = cursor.fetchone()
                    
                    # Tout nouvel utilisateur entre en GUEST + CONTRIBUTEUR ; un
                    # administrateur ajuste ensuite ses rôles depuis la page de
                    # gestion. Les rôles sont seedés en MAJUSCULES (cf. migrations
                    # 0002_seed_roles et 0005_roles_and_admins).
                    #
                    # Le rôle par défaut était auparavant déduit de
                    # CADRICIEL_AUTH_STRATEGY : en mode keycloak, cela cherchait un
                    # rôle « KEYCLOAK » inexistant — aucune ligne n'était insérée,
                    # et la réponse annonçait pourtant ce rôle au frontend.
                    cursor.execute("""
                        INSERT INTO profil (utilisateur_id, role_id)
                        SELECT %s, id FROM roles WHERE name = ANY(%s)
                    """, [new_user[0], DEFAULT_ROLES])

                    # On relit ce qui a réellement été attaché plutôt que de
                    # l'annoncer : si le rôle manque en base, le frontend doit le
                    # voir plutôt que de croire l'utilisateur pourvu.
                    cursor.execute("""
                        SELECT COALESCE(
                            array_agg(r.name ORDER BY r.name) FILTER (WHERE r.name IS NOT NULL),
                            ARRAY[]::varchar[]
                        )
                        FROM profil p
                        LEFT JOIN roles r ON r.id = p.role_id
                        WHERE p.utilisateur_id = %s
                    """, [new_user[0]])
                    roles = list(cursor.fetchone()[0] or [])

                    return Response({
                        'email': new_user[1],
                        'orion_id': new_user[2],
                        'info': new_user[3] or {},
                        # roleActifList est le champ que lisent les policies et le
                        # RoleGuard côté frontend : l'omettre laissait un nouvel
                        # utilisateur sans aucun rôle visible par l'interface.
                        'roleActifList': roles,
                        'roles': roles,
                        'email_verified': email_verified,
                        'name': name,
                        'preferred_username': preferred_username,
                        'given_name': given_name,
                        'family_name': family_name,
                        'email': email
                    })

                # Utilisateur existant.
                #
                # Sa ligne peut avoir été créée sans orion_id — c'est le cas du
                # compte administrateur semé par la migration 0005, qui ne peut
                # pas connaître l'identifiant Keycloak. On la complète au premier
                # login plutôt que de la laisser incomplète indéfiniment.
                #
                # La condition NOT EXISTS protège la contrainte d'unicité sur
                # orion_id : si un autre compte le porte déjà (deux lignes pour
                # le même email, users.email n'étant pas unique), on ne touche à
                # rien plutôt que de faire échouer la connexion.
                orion_id_effectif = user[2]
                if orion_id_effectif is None and orion_id:
                    cursor.execute("""
                        UPDATE users
                        SET orion_id = %s
                        WHERE id = %s
                          AND orion_id IS NULL
                          AND NOT EXISTS (SELECT 1 FROM users WHERE orion_id = %s)
                    """, [orion_id, user[0], orion_id])
                    if cursor.rowcount:
                        orion_id_effectif = orion_id
                        logger.info("orion_id renseigné au premier login pour %s", user[1])

                return Response({
                    'email': user[1],
                    'orion_id': orion_id_effectif,
                    'info': user[3] or {},
                    'roleActifList': user[4] if user[4] else [],
                    'roles': user[4] if user[4] else [],
                    'email_verified': email_verified,
                    'name': name,
                    'preferred_username': preferred_username,
                    'given_name': given_name,
                    'family_name': family_name,
                    'email': email
                })

        except Exception as e:
            logger.error(f"❌ Erreur dans UserView: {str(e)}")
            return Response(
                {'error': 'Une erreur est survenue'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )