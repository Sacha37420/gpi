import os
from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
    SpectacularRedocView,
    SpectacularSwaggerOauthRedirectView,
)
from django.conf import settings
from django.conf.urls.static import static
from .models import urlpatterns as api_models
from .api import urlpatterns as api_api
from .cadriciel.api.health import QueuesMonitorView
from .cadriciel.api.build_info import get_last_api_build_time
from .cadriciel.auth.users_view import UsersViewSet
from .cadriciel.auth.avatar import AvatarView
from .api.v1.endpoints.auth.is_admin import is_admin
from .api.v1.endpoints.auth.me import me
from .api.v1.endpoints.auth.roles_admin import roles_list, users_roles_list, user_set_roles
from .api.v1.endpoints.calculations.calculation_export_vba import export_excel_vba


# Le schéma OpenAPI est servi par drf-spectacular (cf SPECTACULAR_SETTINGS).
# L'URL de base (host/serveur) provient de API_URI via SPECTACULAR_SETTINGS['SERVERS'].

from django.http import HttpResponse

def scalar_view(request):
    html = """
    <!doctype html>
    <html>
      <head>
        <title>pyabcd API Reference</title>
        <meta charset="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <style>
          body { margin: 0; }
        </style>
      </head>
      <body>
        <script id="api-reference" data-url="/swagger.json"></script>
        <script src="https://cdn.jsdelivr.net/npm/@scalar/api-reference"></script>
      </body>
    </html>
    """
    return HttpResponse(html)


class KeycloakSwaggerView(SpectacularSwaggerView):
    """Swagger avec login Keycloak en REDIRECTION (PKCE, prompt=login) + déconnexion."""
    template_name = 'swagger_ui_keycloak.html'

    def get(self, request, *args, **kwargs):
        response = super().get(request, *args, **kwargs)
        try:
            spec = getattr(settings, 'SPECTACULAR_SETTINGS', {}) or {}
            response.data['kc_auth_url'] = getattr(settings, 'KEYCLOAK_AUTH_URL', '') or ''
            response.data['kc_token_url'] = getattr(settings, 'KEYCLOAK_TOKEN_URL', '') or ''
            response.data['kc_client_id'] = (
                (spec.get('SWAGGER_UI_OAUTH2_CONFIG') or {}).get('clientId', '')
                or getattr(settings, 'KEYCLOAK_CLIENT_ID', '') or ''
            )
        except Exception:
            pass
        return response


urlpatterns = [
    path('', RedirectView.as_view(url='/swagger/', permanent=False)),
    path('swagger.json', SpectacularAPIView.as_view(), name='schema'),
    path('swagger/', KeycloakSwaggerView.as_view(url_name='schema'), name='schema-swagger-ui'),
    # Redirection OAuth2 du Swagger UI (Keycloak « Authorize ») — relative à /swagger/
    path('swagger/oauth2-redirect.html', SpectacularSwaggerOauthRedirectView.as_view(), name='swagger-ui-oauth-redirect'),
    path('redoc/', SpectacularRedocView.as_view(url_name='schema'), name='schema-redoc'),
    path('docs/', scalar_view, name='scalar-docs'),
    path('admin/', admin.site.urls),
    path("db/", include(api_models)),
    path("api/", include(api_api)),
    path('monitor/queues', QueuesMonitorView.as_view(), name='monitor-queues'),
    path('api/user', UsersViewSet.as_view(), name='user'),
    path('api/avatar', AvatarView.as_view(), name='avatar'),
    # Indique si l'utilisateur courant est admin (pilote l'affichage de boutons côté UI).
    path('api/v1/authisadmin', is_admin, name='is-admin'),
    # Rôles applicatifs de l'utilisateur courant (cumulables) — pilote l'UI.
    path('api/v1/authme', me, name='auth-me'),
    # Administration des rôles (réservée au rôle ADMIN).
    path('api/v1/authroleslist', roles_list, name='auth-roles-list'),
    path('api/v1/adminuserslist', users_roles_list, name='admin-users-list'),
    path('api/v1/adminusersetroles', user_set_roles, name='admin-user-set-roles'),
    # Export « valeurs (VBA) » : grille de valeurs + recalcul hors ligne par macro.
    path('api/v1/calculationexportvba', export_excel_vba, name='calculation-export-vba'),
    path('api-open/alive', QueuesMonitorView.as_view(), name='alive'),
    path('api-open/last-api-build-time', get_last_api_build_time, name='last-api-build-time'),
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
