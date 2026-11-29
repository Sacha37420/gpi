# pyabcd/permissions.py
from rest_framework.permissions import BasePermission, SAFE_METHODS

class SwaggerOrIsAuthenticated(BasePermission):
    def has_permission(self, request, view):
        # Si c'est une requête pour Swagger/OpenAPI, permettre l'accès
        if request.path.startswith('/swagger/') or request.path.startswith('/redoc/'):
            return True
        # Sinon vérifier l'authentification
        return bool(request.user and request.user != 'AnonymousUser')