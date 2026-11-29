import uuid

from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from django.conf import settings
from .....cle_albert import cle_de_la_requete
from ...tasks.async_request_task import execute_async_request
from ...tasks.async_batch_request_task import execute_async_batch_request
from ...Utils.basic_extraction import Groups
from .task_store import record_task
from .local_executor import trigger


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['path'],
        properties={
            'method': openapi.Schema(type=openapi.TYPE_STRING, default='GET', description='Méthode HTTP'),
            'path': openapi.Schema(type=openapi.TYPE_STRING, description='Chemin de la requête (sans hôte)'),
            'params': openapi.Schema(type=openapi.TYPE_OBJECT, description='Query params'),
            'body': openapi.Schema(type=openapi.TYPE_OBJECT, description='Corps de la requête'),
            'description': openapi.Schema(type=openapi.TYPE_STRING, description='Description lisible de la tâche (optionnel)'),
            'do_to_all_ids': openapi.Schema(type=openapi.TYPE_BOOLEAN, default=False, description='Mode batch : exécuter la requête pour tous les IDs du groupe filtré'),
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe (requis si do_to_all_ids=true)'),
            'filtre_principal': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_OBJECT), description='Filtres principaux (format batlist)'),
            'filtre_secondaire': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_OBJECT), description='Filtres secondaires (format batlist)'),
            'with_pot': openapi.Schema(type=openapi.TYPE_BOOLEAN, default=False, description='Inclure les bâtiments potentiels'),
            'id_placeholder_key': openapi.Schema(type=openapi.TYPE_STRING, description='Nom du paramètre à substituer avec les IDs'),
            'id_placeholder_location': openapi.Schema(type=openapi.TYPE_STRING, default='params', description="Emplacement du placeholder : 'params' ou 'body'"),
            'placeholder_type': openapi.Schema(type=openapi.TYPE_STRING, default='list', description="'single' ou 'list'"),
        }
    ),
    responses={
        202: openapi.Response(
            description="Tâche créée",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'task_id': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        ),
        400: openapi.Response(description="Paramètre manquant"),
        401: openapi.Response(description="Accès non autorisé au groupe"),
    },
    tags=['Async']
)
@api_view(['POST'])
def async_dispatch(request):
    if not settings.DISPATCH_ENABLED:
        return Response({'error': 'DISPATCH_DISABLED'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    method = request.data.get('method', 'GET').upper()
    path = request.data.get('path')
    params = request.data.get('params') or {}
    body = request.data.get('body') or None
    description = request.data.get('description') or f"{method} {path}"

    if not path:
        return Response({'error': 'MISSING_PATH'}, status=status.HTTP_400_BAD_REQUEST)
    # Le chemin est collé à l'adresse locale : sans « / » de tête, « @hote/ » enverrait
    # le jeton et la clé Albert de l'utilisateur vers un autre serveur.
    if not str(path).startswith('/'):
        return Response({'error': 'INVALID_PATH'}, status=status.HTTP_400_BAD_REQUEST)

    auth_header = request.headers.get('Authorization', '')
    token = auth_header[len('Bearer '):] if auth_header.startswith('Bearer ') else ''
    user_email = request.user.get('email', '') if isinstance(request.user, dict) else ''

    do_to_all_ids = request.data.get('do_to_all_ids', False)

    if do_to_all_ids:
        group_id = request.data.get('group_id')
        if not group_id:
            return Response({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
        id_placeholder_key = request.data.get('id_placeholder_key')
        if not id_placeholder_key:
            return Response({'error': 'MISSING_ID_PLACEHOLDER_KEY'}, status=status.HTTP_400_BAD_REQUEST)

        group = Groups(int(group_id))
        if not group.autorize(user_email):
            return Response({'error': 'UNAUTHORIZED'}, status=status.HTTP_401_UNAUTHORIZED)

        filtre_principal = request.data.get('filtre_principal') or []
        filtre_secondaire = request.data.get('filtre_secondaire') or []
        with_pot = bool(request.data.get('with_pot', False))
        pot_only = bool(request.data.get('pot_only', False))
        id_placeholder_location = request.data.get('id_placeholder_location', 'params')
        placeholder_type = request.data.get('placeholder_type', 'list')

        task_id = str(uuid.uuid4())
        record_task(task_id, user_email, description)
        trigger(
            task_id, execute_async_batch_request,
            task_id, method, path, params, body, token,
            int(group_id), filtre_principal, filtre_secondaire, with_pot, pot_only,
            id_placeholder_key, id_placeholder_location, placeholder_type,
            cle_albert=cle_de_la_requete(),
        )
    else:
        task_id = str(uuid.uuid4())
        record_task(task_id, user_email, description)
        trigger(task_id, execute_async_request, method, path, params, body, token,
                cle_albert=cle_de_la_requete())

    return Response({'task_id': task_id}, status=status.HTTP_202_ACCEPTED)
