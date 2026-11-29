"""Orchestration du parc (lot 9) — enregistrement de la configuration (D13/D14)."""
from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.db import DatabaseError, transaction
from django.http import JsonResponse
from ...Utils.autorized import current_email
from .....models import ThermalParcConfig
from .....thermal_balance import parc, services, sites
from ._access import module_refusal


@swagger_auto_schema(
    method='post',
    operation_summary="Enregistre la configuration d'orchestration du parc d'un groupe",
    operation_description=(
        "Écriture, rôle ADMIN (tout le module). `config` : `mapping` (par cible, une constante ou "
        "{inputs, table, default} — un input {col, thresholds?, default?} : discret tel quel, "
        "numérique par classes de seuils, défaut d'input pour les valeurs manquantes, D14 étendue), "
        "`weather` (source, période pour "
        "l'archive) et `defaults` (paramètres bâtiment par défaut, consignes, rayon et options de "
        "génération). La validation complète des valeurs mappées se fait bâtiment par bâtiment au "
        "passage du pipeline, et son rapport porte les refus."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'config'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'config': openapi.Schema(type=openapi.TYPE_OBJECT),
        },
    ),
    responses={200: openapi.Response("La configuration normalisée, enregistrée")},
    tags=['Bilan thermique'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def tb_parc_config_set(request):
    try:
        group_id = int(request.data.get('group_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'group_id requis (entier)'}, status=status.HTTP_400_BAD_REQUEST)

    refusal = module_refusal(request, group_id)
    if refusal is not None:
        return refusal

    try:
        with transaction.atomic():
            # {col: {'discrete', 'numeric', …}} — D14 étendue : un numérique
            # entre par des seuils, un discret tel quel.
            available = {c['col']: c for c in parc.input_columns(group_id)}
            config = parc.validate_config(request.data.get('config'), available, services.wall_catalogue())
            row, _created = ThermalParcConfig.objects.update_or_create(group_id=group_id, defaults={
                'mapping': config['mapping'],
                'weather': config['weather'],
                'defaults': config['defaults'],
                'created_by': current_email(request) or '',
            })
    except sites.GroupNotFound as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_404_NOT_FOUND)
    except services.ServiceError as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except DatabaseError as exc:
        return JsonResponse({'error': f"Lecture de la table d'inputs impossible : {exc}"},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    return JsonResponse({
        'ok': True,
        'group_id': group_id,
        'config': {'mapping': row.mapping, 'weather': row.weather, 'defaults': row.defaults,
                   'updated_at': row.updated_at.isoformat()},
    }, status=status.HTTP_200_OK)
