import json
import logging
import uuid

from rest_framework.decorators import api_view, parser_classes
from rest_framework.response import Response
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from django.conf import settings

from .....cle_albert import cle_de_la_requete
from ...Utils import temp_file_store
from ...tasks.async_file_request_task import execute_async_file_request
from .task_store import record_task
from .local_executor import trigger

logger = logging.getLogger(__name__)


@swagger_auto_schema(
    method='post',
    manual_parameters=[
        openapi.Parameter('file', openapi.IN_FORM, type=openapi.TYPE_FILE, required=True,
                          description='Fichier à transmettre'),
        openapi.Parameter('path', openapi.IN_FORM, type=openapi.TYPE_STRING, required=True,
                          description='Chemin de la requête cible (ex: /api/v1/calculationadd)'),
        openapi.Parameter('method', openapi.IN_FORM, type=openapi.TYPE_STRING, default='POST',
                          description='Méthode HTTP'),
        openapi.Parameter('field_name', openapi.IN_FORM, type=openapi.TYPE_STRING, default='file',
                          description='Nom du champ fichier attendu par l\'endpoint cible'),
        openapi.Parameter('params', openapi.IN_FORM, type=openapi.TYPE_STRING, default='{}',
                          description='Query params JSON sérialisé'),
    ],
    responses={
        202: openapi.Response(
            description="Tâche créée",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'task_id': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        ),
        400: openapi.Response(description="Paramètre manquant"),
    },
    tags=['Async']
)
@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser])
def async_dispatch_file(request):
    if not settings.DISPATCH_ENABLED:
        return Response({'error': 'DISPATCH_DISABLED'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    file = request.FILES.get('file')
    path = request.data.get('path')
    method = request.data.get('method', 'POST').upper()
    field_name = request.data.get('field_name', 'file')
    params_raw = request.data.get('params', '{}')

    if not file:
        return Response({'error': 'MISSING_FILE'}, status=status.HTTP_400_BAD_REQUEST)
    if not path:
        return Response({'error': 'MISSING_PATH'}, status=status.HTTP_400_BAD_REQUEST)
    # Voir `dispatch_view` : ce chemin est collé à l'adresse locale.
    if not str(path).startswith('/'):
        return Response({'error': 'INVALID_PATH'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        params = json.loads(params_raw) if isinstance(params_raw, str) else params_raw
    except json.JSONDecodeError:
        params = {}

    extra_fields = {
        k: v for k, v in request.data.items()
        if k not in ('file', 'path', 'method', 'field_name', 'params')
    }

    auth_header = request.headers.get('Authorization', '')
    token = auth_header[len('Bearer '):] if auth_header.startswith('Bearer ') else ''

    try:
        file_id = temp_file_store.save(
            file.name,
            file.read(),
            file.content_type or 'application/octet-stream'
        )
    except Exception as exc:
        logger.error(f"Erreur sauvegarde fichier temporaire: {exc}")
        return Response({'error': 'FILE_STORAGE_ERROR'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    task_id = str(uuid.uuid4())
    user_email = request.user.get('email', '') if isinstance(request.user, dict) else ''
    record_task(task_id, user_email, f"Upload fichier → {method} {path}")
    trigger(task_id, execute_async_file_request, method, path, params, file_id, file.name, field_name, extra_fields, token,
            cle_albert=cle_de_la_requete())
    return Response({'task_id': task_id}, status=status.HTTP_202_ACCEPTED)
