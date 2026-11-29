from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from openpyxl import load_workbook
from ...Utils.autorized import autorization
import io
import json
upload_param = openapi.Parameter(
    name='file',
    in_=openapi.IN_FORM,
    description='Fichier Excel à uploader',
    type=openapi.TYPE_FILE,
    required=True
)

@swagger_auto_schema(
    method='post',
    manual_parameters=[upload_param],
    responses={
        200: openapi.Response(
            description="Liste des feuilles que contient l'excel",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'sheetnames': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_STRING)
                    )
                }
            )
        ),
        400: openapi.Response(
            description="Erreur dans l’upload",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        )
    },
    tags=['Excel']
)

@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser])
def get_sheet_names(request):
    A = autorization(request.user.get("email"))
    # Première étape de l'import Excel de bâtiments : aligné sur bataddxlsx,
    # donc rôle GESTIONNAIRE. C'était ADMIN, ce qui rendait l'import
    # inaccessible au gestionnaire de parc censé le conduire.
    if not A.gestionnaire():
        return JsonResponse(
            {'error': "Accès refusé : rôle GESTIONNAIRE requis"},
            status=status.HTTP_403_FORBIDDEN
        )
    
    file = request.FILES.get('file')
    if not file:
        return JsonResponse(
            {'error': 'MISSING_FILE'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Validation du type de fichier
    if not file.name.endswith(('.xlsx', '.xls')):
        return JsonResponse(
            {'error': 'INVALID_FILE_TYPE'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    try:
        wb = load_workbook(filename=io.BytesIO(file.read()))
        sheetnames = wb.sheetnames
    except Exception as e:
        return JsonResponse(
            {'error': f'INVALID_EXCEL_FILE: {str(e)}'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    return JsonResponse(
        {'sheetnames': sheetnames},
        status=status.HTTP_200_OK
    )

