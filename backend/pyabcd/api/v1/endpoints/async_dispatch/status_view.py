import json

from rest_framework.decorators import api_view
from rest_framework.response import Response
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from .task_store import get_task


@swagger_auto_schema(
    method='get',
    responses={
        200: openapi.Response(
            description="Statut de la tâche",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'status': openapi.Schema(type=openapi.TYPE_STRING, description='PENDING | PROGRESS | SUCCESS | FAILURE'),
                    'result': openapi.Schema(type=openapi.TYPE_OBJECT, description='Résultat (si SUCCESS)'),
                    'error': openapi.Schema(type=openapi.TYPE_STRING, description="Message d'erreur (si FAILURE)"),
                    'progress': openapi.Schema(type=openapi.TYPE_INTEGER, description='Pourcentage 0-100 (si PROGRESS)'),
                    'processed': openapi.Schema(type=openapi.TYPE_INTEGER, description='Enregistrements traités (si PROGRESS)'),
                    'total': openapi.Schema(type=openapi.TYPE_INTEGER, description='Total enregistrements (si PROGRESS)'),
                }
            )
        ),
    },
    tags=['Async']
)
@api_view(['GET'])
def async_status(request, task_id: str):
    """
    La tâche tourne dans un thread en arrière-plan (local_executor.py), qui
    écrit sa progression puis son état final dans async_user_tasks. Ce endpoint
    se contente de relire cette table (task_store.get_task applique le
    garde-fou d'ancienneté si le thread est mort sans conclure).
    """
    row = get_task(task_id)
    if not row:
        # id inconnu (jamais enqueue, ou déjà purgé) : PENDING plutôt que 404
        # pour rester compatible avec le polling front.
        return Response({'status': 'PENDING'})

    task_status = row.get('status') or 'PENDING'

    if task_status == 'SUCCESS':
        raw_result = row.get('result')
        try:
            result = json.loads(raw_result) if raw_result else None
        except (TypeError, ValueError):
            result = raw_result
        return Response({'status': 'SUCCESS', 'result': result})

    elif task_status == 'FAILURE':
        return Response({'status': 'FAILURE', 'error': row.get('error') or 'Erreur inconnue'})

    else:
        return Response({
            'status': task_status,
            'progress': row.get('progress', 0),
            'processed': row.get('processed', 0),
            'total': row.get('total', 0),
        })
