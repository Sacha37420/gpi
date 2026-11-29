from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.http import JsonResponse
from ...transversalite.documentation import description


@swagger_auto_schema(
    method='get',
    operation_summary="Les noms réservés du Bilan thermique et des Performances réelles",
    operation_description=(
        "Lecture seule, tout utilisateur authentifié. Le catalogue des noms qu'une méthode de calcul "
        "peut lire mais jamais produire, rangé par module : nom exact, colonne, unité, type, échelle, "
        "agrégation au site, colonne de couverture à tester, aide. Source unique de la page d'import "
        "des méthodes et des pages d'aide : aucun nom n'est recopié côté navigateur."
    ),
    responses={200: openapi.Response("Le catalogue, par module, et les trois pièges à connaître")},
    tags=['Transversalité'],
)
@api_view(['GET'])
def transversalite_catalogue_get(request):
    return JsonResponse(description(), status=status.HTTP_200_OK)
