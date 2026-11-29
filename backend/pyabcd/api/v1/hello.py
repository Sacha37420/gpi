from django.http import JsonResponse
from rest_framework import status, serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from drf_spectacular.utils import extend_schema, OpenApiParameter, inline_serializer


@extend_schema(
    parameters=[
        OpenApiParameter(
            name='person',
            type=str,
            location=OpenApiParameter.QUERY,
            description='Nom de la personne à saluer',
            required=True,
        )
    ],
    responses={
        200: inline_serializer(name='HelloResponse', fields={'msg': serializers.CharField()}),
        405: inline_serializer(name='HelloError', fields={'error': serializers.CharField()}),
    },
)
@api_view(['GET'])
@permission_classes([AllowAny])
def hello(request):
    person = request.GET.get('person')

    if not person:
        return JsonResponse(
            {'error': 'MISSING_PERSON'},
            status=status.HTTP_405_METHOD_NOT_ALLOWED
        )

    return JsonResponse(
        {'msg': f'Hello {person}'},
        status=status.HTTP_200_OK
    )
