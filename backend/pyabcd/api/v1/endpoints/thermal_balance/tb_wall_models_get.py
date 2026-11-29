from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.http import JsonResponse
from .....models import ThermalWallModel
from ._access import module_refusal


@swagger_auto_schema(
    method='get',
    operation_summary="Catalogue des parois et vitrages du module Bilan thermique",
    operation_description=(
        "Lecture seule, rôle ADMIN (tout le module) : le catalogue n'appartient à aucun "
        "groupe, l'appartenance n'est donc pas contrôlée. `is_glazing` sépare les vitrages des parois opaques. Il ne s'édite pas depuis "
        "l'interface (to_do § 10)."
    ),
    responses={200: openapi.Response('Modèles du catalogue, triés par nom')},
    tags=['Bilan thermique'],
)
@api_view(['GET'])
def tb_wall_models_get(request):
    refusal = module_refusal(request)
    if refusal is not None:
        return refusal
    models = [
        {
            'id': m.pk,
            'name': m.name,
            'description': m.description,
            'is_glazing': m.is_glazing,
            'layers': len(m.layers or []),
            'frame_u': m.frame_u,
            'frame_fraction': m.frame_fraction,
        }
        for m in ThermalWallModel.objects.order_by('name')
    ]
    return JsonResponse({'ok': True, 'models': models}, status=status.HTTP_200_OK)
