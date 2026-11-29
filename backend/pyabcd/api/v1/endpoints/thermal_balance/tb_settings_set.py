"""Réglages d'administration du Bilan thermique (lot 10) — écriture (ADMIN)."""
from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from ...Utils.autorized import current_email
from .....thermal_balance import settings_store
from ._access import module_refusal


@swagger_auto_schema(
    method='post',
    operation_summary="Modifie le plafond de triangles du Bilan thermique (tous les utilisateurs)",
    operation_description=(
        "Rôle ADMIN. Le plafond s'applique à tous les groupes : configuration (raffinement de maille) "
        "et calcul le lisent au moment d'agir. Bornes : de 500 au plafond de l'architecture (200 000) ; "
        "20 000 sans réglage enregistré. Au-delà de 20 000, mémoire et durée sont extrapolées, pas "
        "mesurées : le pod de l'API (1 CPU, 1 Gi) n'est pas dimensionné pour le haut de la plage. Les "
        "enveloppes déjà configurées au-delà d'un plafond abaissé ne sont pas touchées : leur prochain "
        "calcul est refusé avec le compte. Lot 12 (D31) : seuils de classement en appendice, "
        "`thin_e_min_m` (0,3 à 2,0 m) et `thin_h_min_m` (1,0 à 2,5 m), lus à la validation du bâtiment. "
        "Chaque champ est facultatif ; au moins un est requis."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        properties={
            'max_triangles': openapi.Schema(type=openapi.TYPE_INTEGER),
            'thin_e_min_m': openapi.Schema(type=openapi.TYPE_NUMBER),
            'thin_h_min_m': openapi.Schema(type=openapi.TYPE_NUMBER),
            'shadow_grid_step_deg': openapi.Schema(type=openapi.TYPE_NUMBER),
        },
    ),
    responses={200: openapi.Response("Les réglages enregistrés")},
    tags=['Bilan thermique'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def tb_settings_set(request):
    refusal = module_refusal(request)
    if refusal is not None:
        return refusal
    body = request.data
    fields = ('max_triangles', 'thin_e_min_m', 'thin_h_min_m', 'shadow_grid_step_deg')
    if not any(body.get(f) is not None for f in fields):
        return JsonResponse({'error': f"Au moins un réglage attendu ({', '.join(fields)})."},
                            status=status.HTTP_400_BAD_REQUEST)
    try:
        # Les seuils d'abord : ils se contrôlent ensemble, avant toute écriture.
        if body.get('thin_e_min_m') is not None or body.get('thin_h_min_m') is not None:
            settings_store.set_thin_thresholds(body.get('thin_e_min_m'), body.get('thin_h_min_m'),
                                               updated_by=current_email(request))
        if body.get('max_triangles') is not None:
            settings_store.set_max_triangles(body.get('max_triangles'), updated_by=current_email(request))
        if body.get('shadow_grid_step_deg') is not None:
            settings_store.set_grid_step(body.get('shadow_grid_step_deg'), updated_by=current_email(request))
    except ValueError as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return JsonResponse({'ok': True, 'settings': settings_store.describe()}, status=status.HTTP_200_OK)
