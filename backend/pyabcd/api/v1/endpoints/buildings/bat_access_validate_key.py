from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes, authentication_classes, permission_classes
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from datetime import datetime, timezone
from ...Database.BDD import database
from ...Utils.autorized import AccessKeyAuth

@swagger_auto_schema(
    method='get',
    manual_parameters=[
        openapi.Parameter(
            name='access_key',
            in_=openapi.IN_QUERY,
            description='Clé d\'accès à valider',
            type=openapi.TYPE_STRING,
            required=True
        )
    ],
    responses={
        200: openapi.Response(
            description="Clé valide - Retourne les informations associées",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'valid': openapi.Schema(type=openapi.TYPE_BOOLEAN, description='True si la clé est valide'),
                    'group_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe'),
                    'id_site': openapi.Schema(type=openapi.TYPE_STRING, description='Identifiant du site'),
                    'id_batiment': openapi.Schema(type=openapi.TYPE_STRING, description='Identifiant du bâtiment'),
                    'id_section': openapi.Schema(type=openapi.TYPE_STRING, description='Identifiant de la section'),
                    'expiration_date': openapi.Schema(type=openapi.TYPE_STRING, description='Date d\'expiration'),
                    'created_at': openapi.Schema(type=openapi.TYPE_STRING, description='Date de création')
                }
            )
        ),
        401: openapi.Response(
            description="Clé invalide ou expirée",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'valid': openapi.Schema(type=openapi.TYPE_BOOLEAN, description='False'),
                    'error': openapi.Schema(type=openapi.TYPE_STRING, description='Raison de l\'invalidité')
                }
            )
        ),
        400: openapi.Response(
            description="Paramètre manquant",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        429: openapi.Response(
            description="Trop de tentatives - Rate limit dépassé",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'valid': openapi.Schema(type=openapi.TYPE_BOOLEAN, description='False'),
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        500: openapi.Response(
            description="Erreur serveur",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        )
    },
    tags=['Bâtiments']
)
@api_view(['GET'])
@authentication_classes([])  # Pas d'authentification JWT - endpoint public
@permission_classes([])      # Pas de permission requise - endpoint public
def validate_access_key(request):
    """
    Valide une clé d'accès et retourne les informations associées si elle est valide.
    
    Vérifie :
    - L'existence de la clé dans la base de données
    - La date d'expiration de la clé
    
    Retourne les informations du bâtiment associé si la clé est valide.
    
    **Endpoint public** : Aucune authentification requise.
    """
    
    # Récupération du paramètre depuis query params (GET)
    access_key = request.GET.get('access_key')
    
    if not access_key:
        return JsonResponse({'error': 'MISSING_ACCESS_KEY'}, status=status.HTTP_400_BAD_REQUEST)
    
    # Authentification avec rate limiting
    ip_address = request.META.get('REMOTE_ADDR')
    success, data, http_status = AccessKeyAuth.authenticate(access_key, ip_address)
    
    if not success:
        return JsonResponse({
            'valid': False,
            'error': data
        }, status=http_status)
    
    # Authentification réussie - data contient key_info
    key_info = data
    
    # Formater les dates en ISO 8601 avec timezone pour éviter les problèmes de décalage
    expiration_date = key_info.get('expiration_date')
    created_at = key_info.get('created_at')
    
    # Convertir en string ISO 8601 si c'est un datetime
    if expiration_date:
        if isinstance(expiration_date, datetime):
            # Si pas de timezone info, assumer UTC
            if expiration_date.tzinfo is None:
                expiration_date = expiration_date.replace(tzinfo=timezone.utc)
            expiration_date_str = expiration_date.isoformat()
        else:
            expiration_date_str = str(expiration_date)
    else:
        expiration_date_str = None
    
    if created_at:
        if isinstance(created_at, datetime):
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            created_at_str = created_at.isoformat()
        else:
            created_at_str = str(created_at)
    else:
        created_at_str = None
    
    # La clé est valide, retourner les informations
    return JsonResponse({
        'valid': True,
        'group_id': key_info.get('group_id'),
        'id_site': key_info.get('id_site'),
        'id_batiment': key_info.get('id_batiment'),
        'id_section': key_info.get('id_section'),
        'expiration_date': expiration_date_str,
        'created_at': created_at_str
    }, status=status.HTTP_200_OK)
