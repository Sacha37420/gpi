import logging
import jwt
import base64
import requests
from django.conf import settings
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.backends import default_backend
from cryptography import x509
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, AuthenticationFailed
from rest_framework.authentication import get_authorization_header

logger = logging.getLogger(__name__)

class CustomJWTAuthentication(JWTAuthentication):
    def get_keycloak_public_key(self, kid):
        """Récupère la clé publique de Keycloak"""
        if hasattr(settings, 'KEYCLOAK_KEYS') and kid in settings.KEYCLOAK_KEYS:
            return settings.KEYCLOAK_KEYS[kid]
        return None

    def authenticate(self, request):
        logger.info("🔍 CustomJWTAuthentication: authenticate() called")
        
        header = get_authorization_header(request).decode('utf-8')
        if not header:
            return None

        try:
            # Séparer 'Bearer' du token
            parts = header.split()
            if len(parts) != 2 or parts[0].lower() != 'bearer':
                return None
                
            token = parts[1]
            
            # Extraire le `kid` du header du JWT
            unverified_header = jwt.get_unverified_header(token)
            kid = unverified_header.get("kid")
            
            if not kid:
                logger.error("Token sans kid")
                return None

            # Récupérer la clé publique
            public_key = self.get_keycloak_public_key(kid)
            if not public_key:
                logger.error(f"Pas de clé publique pour kid: {kid}")
                return None

            # Décoder le token
            decoded_token = jwt.decode(
                token,
                public_key,
                algorithms=["RS256"],
                options={
                    "verify_aud": False,
                }
            )

            # Créer un utilisateur avec le token décodé
            user = type('User', (), {
                'is_authenticated': True,
                '_jwt_data': decoded_token,
                'get': lambda self, key, default=None: self._jwt_data.get(key, default),
                '__getattr__': lambda self, name: self._jwt_data.get(name),
            })()

            return (user, token)

        except jwt.ExpiredSignatureError as e:
            logger.error(f"Token expiré : {str(e)}")
            return None
        except Exception as e:
            logger.error(f"Erreur d'authentification : {str(e)}")
            return None

    def authenticate_header(self, request):
        return 'Bearer'