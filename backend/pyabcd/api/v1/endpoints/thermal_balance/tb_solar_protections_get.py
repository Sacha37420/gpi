from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.http import JsonResponse
from .....thermal_balance import protections
from ._access import module_refusal


@swagger_auto_schema(
    method='get',
    operation_summary="Gabarit de saisie des protections solaires du module Bilan thermique (lot 17)",
    operation_description=(
        "Lecture seule, rôle ADMIN (tout le module), et sans accès à la base hors contrôle du "
        "rôle : ce n'est "
        "plus un catalogue (`tb_solar_protection` a disparu au lot 17, D32) mais le gabarit de la "
        "saisie. Pour chacune des trois familles `casquette`, `joue`, `lames` : son libellé, la liste "
        "ORDONNÉE de ses champs (libellé, unité, nature, bornes, choix), ses valeurs par défaut, et le "
        "NOM de la paroi qu'elle propose par défaut — la page le résout contre le catalogue des parois "
        "qu'elle charge déjà. `bounds` reprend les bornes brutes de `protections.SPECS`."
    ),
    responses={200: openapi.Response('Gabarit de saisie, famille par famille')},
    tags=['Bilan thermique'],
)
@api_view(['GET'])
def tb_solar_protections_get(request):
    refusal = module_refusal(request)
    if refusal is not None:
        return refusal
    return JsonResponse({
        'ok': True,
        'families': [
            {
                'family': family,
                'label': protections.LABELS[family],
                'fields': protections.fields(family),
                'defaults': protections.DEFAULTS[family],
                'wall_default_name': protections.DEFAULT_WALL_NAME[family],
            }
            for family in protections.FAMILIES
        ],
        'bounds': {
            family: {name: [lo, hi] for name, lo, hi, _strict in specs}
            for family, specs in protections.SPECS.items()
        },
        'k_bounds': [protections.K_MIN, protections.K_MAX],
        'lames_max': protections.LAMES_MAX,
    }, status=status.HTTP_200_OK)
