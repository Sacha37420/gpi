# pyabcd/cadriciel/api/middleware.py
from django.db import connection, transaction
from django.http import HttpResponseServerError
from ..auth.custom_jwt_auth import CustomJWTAuthentication
from ...api.v1.Database import BDD_schema_cache
import logging
import json

logger = logging.getLogger(__name__)


class SchemaCacheMiddleware:
    """
    Vide le cache de schéma (BDD_schema_cache) au début de chaque requête HTTP,
    pour borner la durée pendant laquelle un schéma modifié par un autre
    worker/process pourrait rester invisible de ce cache (cf. Phase 1
    to_do_calculate.md — cache information_schema). Les invalidations explicites
    (create_table/add_column/_alter_column/DROP TABLE) restent la protection
    principale au sein d'une même requête.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        BDD_schema_cache.clear_all()
        return self.get_response(request)


class CurrentUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Forcer l'authentification avec CustomJWTAuthentication
        auth = CustomJWTAuthentication()
        try:
            auth_result = auth.authenticate(request)
            if auth_result is not None:
                user, token = auth_result
            else:
                user, token = None, None
            request.user = user  # Injecte l'utilisateur dans request
        except Exception as e:
            logger.warning(f"Échec de l'authentification dans le middleware : {str(e)}")
            request.user = None



        if not request.user:
            return self.get_response(request)

        user_sub = request.user.get('sub')
        logger.debug(f"Sub extrait : {user_sub}")

        if not user_sub:
            logger.warning("Aucun 'sub' trouvé dans le JWT")
            return self.get_response(request)

        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SELECT set_config('app.current_user_id', %s, true)", [user_sub])
                    cursor.execute("SELECT current_setting('app.current_user_id', true) AS user_id")
                    check = cursor.fetchone()
                    
                response = self.get_response(request)
            return response
        except Exception as e:
            logger.error(f"Erreur dans le middleware : {str(e)}")
            return HttpResponseServerError("Erreur serveur")