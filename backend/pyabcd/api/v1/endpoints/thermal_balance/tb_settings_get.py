"""Réglages d'administration du Bilan thermique (lot 10) — lecture."""
from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.http import JsonResponse
from .....thermal_balance import settings_store
from ._access import module_refusal


@swagger_auto_schema(
    method='get',
    operation_summary="Réglages du Bilan thermique : plafond de triangles en vigueur et ses bornes",
    operation_description=(
        "Lecture, rôle ADMIN (tout le module) — la valeur est aussi celle que la page Bâtiment "
        "affiche dans ses bornes. `can_write` dit si l'utilisateur peut la modifier : toujours "
        "vrai pour qui passe le contrôle, conservé pour le frontend."
    ),
    responses={200: openapi.Response("Le réglage, ses bornes, qui l'a changé et quand")},
    tags=['Bilan thermique'],
)
@api_view(['GET'])
def tb_settings_get(request):
    refusal = module_refusal(request)
    if refusal is not None:
        return refusal
    return JsonResponse({
        'ok': True,
        'can_write': True,
        'settings': settings_store.describe(),
    }, status=status.HTTP_200_OK)
