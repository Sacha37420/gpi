from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from .task_store import get_user_tasks


@swagger_auto_schema(
    method='get',
    responses={
        200: openapi.Response(
            description="Liste des tâches asynchrones de l'utilisateur courant",
            schema=openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(type=openapi.TYPE_OBJECT, properties={
                    'task_id': openapi.Schema(type=openapi.TYPE_STRING),
                    'description': openapi.Schema(type=openapi.TYPE_STRING),
                    'status': openapi.Schema(type=openapi.TYPE_STRING, description='PENDING | PROGRESS | SUCCESS | FAILURE'),
                    'progress': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'created_at': openapi.Schema(type=openapi.TYPE_STRING),
                    'updated_at': openapi.Schema(type=openapi.TYPE_STRING),
                    'error': openapi.Schema(type=openapi.TYPE_STRING),
                })
            )
        ),
        401: openapi.Response(description="Non authentifié"),
    },
    tags=['Async']
)
@api_view(['GET'])
def async_tasks_list(request):
    user_email = request.user.get('email', '') if isinstance(request.user, dict) else ''
    if not user_email:
        return Response({'error': 'UNAUTHORIZED'}, status=status.HTTP_401_UNAUTHORIZED)
    tasks = get_user_tasks(user_email)
    return Response(tasks)
