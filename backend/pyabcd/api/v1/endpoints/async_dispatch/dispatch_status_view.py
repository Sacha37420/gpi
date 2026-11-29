from rest_framework.decorators import api_view
from rest_framework.response import Response
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from django.conf import settings


@swagger_auto_schema(
    method='get',
    responses={
        200: openapi.Response(
            description="Statut du dispatch asynchrone",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'dispatch_active': openapi.Schema(type=openapi.TYPE_BOOLEAN, description='Le dispatch asynchrone est-il activé (DISPATCH_ENABLED) ?'),
                }
            )
        ),
    },
    tags=['Async']
)
@api_view(['GET'])
def async_dispatch_status(request):
    return Response({'dispatch_active': settings.DISPATCH_ENABLED})
