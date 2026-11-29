from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from django.views.decorators.csrf import csrf_exempt
from openpyxl import load_workbook
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ...Utils.identifiants import user_import_base_name
import io
import uuid
import time
import json
import datetime

upload_param = openapi.Parameter(
    name='file',
    in_=openapi.IN_FORM,
    description='Fichier Excel à uploader',
    type=openapi.TYPE_FILE,
    required=True
)
group_id_param = openapi.Parameter(
    name='group_id',
    in_=openapi.IN_FORM,
    description='ID du groupe auquel ajouter le bâtiment',
    type=openapi.TYPE_INTEGER,
    required=True
)
nhead_param = openapi.Parameter(
    name='nhead',
    in_=openapi.IN_FORM,
    description='Numéro de la ligne d\'en-tête dans le fichier Excel (optionnel, défaut=1)',
    type=openapi.TYPE_INTEGER,
    required=False
)

@swagger_auto_schema(
    method='post',
    manual_parameters=[upload_param, group_id_param, nhead_param],
    responses={
        200: openapi.Response(
            description="Préparation réussie - Fichier traité et stocké temporairement",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'ok': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'session_id': openapi.Schema(type=openapi.TYPE_STRING),
                    'filename': openapi.Schema(type=openapi.TYPE_STRING),
                    'total_rows': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'columns_found': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Schema(type=openapi.TYPE_STRING)
                    ),
                    'sample_rows': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Schema(type=openapi.TYPE_OBJECT)
                    )
                }
            )
        ),
        400: openapi.Response(
            description="Erreur dans l'upload ou dans les données",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        401: openapi.Response(
            description="Utilisateur non autorisé",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        )
    },
    tags=['Bâtiments'],
    operation_description="Étape 1: Parse et stocke temporairement un fichier Excel de bâtiments. Retourne la liste des lignes à traiter."
)
@api_view(['POST', 'OPTIONS'])
@parser_classes([MultiPartParser, FormParser])
@csrf_exempt
def bat_prepare_import(request):
    """
    Étape 1: Parse un fichier xlsx de bâtiments, le stocke temporairement et retourne les lignes à traiter.
    """
    
    # Gestion explicite des requêtes OPTIONS pour CORS preflight
    if request.method == 'OPTIONS':
        response = JsonResponse({'status': 'OK'}, status=200)
        response['Access-Control-Allow-Origin'] = '*'
        response['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
        response['Access-Control-Allow-Headers'] = 'accept, accept-encoding, authorization, content-type, dnt, origin, user-agent, x-csrftoken, x-requested-with, x-request-timeout'
        response['Access-Control-Max-Age'] = '86400'
        return response
    
    start_time = time.time()
    
    # Validation des paramètres d'entrée
    A = autorization(request.user.get("email"))
    group_id = request.POST.get('group_id')
    if not group_id:
        return JsonResponse(
            {'error': 'MISSING_GROUP_ID'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Validation et conversion sécurisée des paramètres
    try:
        group_id = int(group_id)
    except (ValueError, TypeError):
        return JsonResponse(
            {'error': 'INVALID_GROUP_ID_FORMAT'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    if not A.group(group_id):
        return JsonResponse(
            {'error': 'Utilisateur non autorisé'},
            status=status.HTTP_401_UNAUTHORIZED
        )
    # Import de masse : réservé au rôle GESTIONNAIRE, en plus de
    # l'appartenance au groupe vérifiée ci-dessus. Les deux se cumulent.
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
    
    # Validation du fichier
    if not file.name.lower().endswith(('.xlsx', '.xls')):
        return JsonResponse(
            {'error': 'INVALID_FILE_TYPE'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Limite de taille de fichier (10 MB)
    if file.size > 10 * 1024 * 1024:
        return JsonResponse(
            {'error': 'FILE_TOO_LARGE'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Validation et conversion sécurisée de nhead
    nhead = request.POST.get('nhead')
    if not nhead:
        nhead = 1
    else:
        try:
            nhead = int(nhead)
            if nhead < 1:
                return JsonResponse(
                    {'error': 'INVALID_NHEAD_VALUE'},
                    status=status.HTTP_400_BAD_REQUEST
                )
        except (ValueError, TypeError):
            return JsonResponse(
                {'error': 'INVALID_NHEAD_FORMAT'},
                status=status.HTTP_400_BAD_REQUEST
            )
    
    print(f"BAT Import - Début du traitement pour fichier de taille: {file.size} bytes")
    
    # Parsing du fichier Excel
    try:
        # Récupération de toutes les données de la feuille active
        wb = load_workbook(filename=io.BytesIO(file.read()), data_only=True)
        ws = wb.active
        
        if not ws:
            return JsonResponse(
                {'error': 'EMPTY_EXCEL_FILE'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Vérification que la ligne d'en-tête existe
        if nhead > ws.max_row:
            return JsonResponse(
                {'error': 'HEADER_LINE_NOT_FOUND'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Lecture des noms de colonnes (préserver nhead original)
        L_names = []
        header_row = nhead
        colint = 1
        max_cols = 1000  # Limite de sécurité
        
        while colint <= max_cols and ws.cell(row=header_row, column=colint).value:
            cell_value = ws.cell(row=header_row, column=colint).value
            if cell_value:
                L_names.append(simplify(str(cell_value).strip()))
            colint += 1
        
        if not L_names:
            return JsonResponse(
                {'error': 'NO_COLUMNS_FOUND'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        print(f"BAT Import - Colonnes trouvées: {len(L_names)}")
        
        # Lecture des données (limiter le nombre de lignes)
        L_values = []
        max_rows = 10000  # Limite de sécurité
        current_row = header_row + 1
        processed_rows = 0
        has_data = True
        
        while current_row <= ws.max_row and processed_rows < max_rows and has_data:
            curr_line = {}
            has_data = False
            for col in range(len(L_names)):
                cell = ws.cell(row=current_row, column=col + 1)
                if cell.value is not None:
                    # Conversion sécurisée des valeurs
                    cell_value = cell.value
                    if isinstance(cell_value, str):
                        cell_value = cell_value.strip()
                    curr_line[L_names[col]] = cell_value
                    has_data = True
            if has_data:
                L_values.append(curr_line)
                processed_rows += 1
                
                if processed_rows % 1000 == 0:
                    print(f"BAT Import - Traitement ligne {processed_rows}...")
            
            current_row += 1
            
        if not L_values:
            return JsonResponse(
                {'error': 'NO_DATA_FOUND'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        print(f"BAT Import - Fichier Excel parsé en {time.time() - start_time:.2f}s - {len(L_values)} lignes")
        
    except PermissionError:
        return JsonResponse(
            {'error': 'FILE_ACCESS_DENIED'},
            status=status.HTTP_400_BAD_REQUEST
        )
    except Exception as e:
        # Log l'erreur pour le débogage mais ne pas exposer les détails
        import logging
        logging.error(f"Erreur lors du parsing Excel: {str(e)}")
        return JsonResponse(
            {'error': 'EXCEL_PARSING_ERROR'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Validation du groupe et récupération des informations
    try:
        DB_group = database("usergroup")
        group = DB_group.get_rows_from_attr("id", group_id)
        if not group or "tablename" not in group[0]:
            return JsonResponse(
                {'error': 'GROUPE_INCONNU'},
                status=status.HTTP_400_BAD_REQUEST
            )
        group_basename = group[0]["tablename"]
    except Exception as e:
        return JsonResponse(
            {'error': 'DATABASE_ERROR'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
    
    # Générer un ID de session unique
    session_id = str(uuid.uuid4())
    
    # Stockage temporaire des données
    try:
        temp_table_name = f"temp_bat_import_{session_id.replace('-', '_')}"
        temp_db = database(temp_table_name)
        
        # Préparer toutes les données en mémoire d'abord pour insertion en lot
        rows_to_insert = []
        
        for row_index, row_data in enumerate(L_values):
            # Nettoyer les données : ne garder que les clés dont la valeur n'est ni None ni chaîne vide
            cleaned_row_data = {k: v for k, v in row_data.items() if v is not None and (not isinstance(v, str) or v.strip() != "")}
            
            rows_to_insert.append({
                'session_id': session_id,
                'group_id': int(group_id),
                'group_basename': group_basename,
                'row_index': row_index,
                # Le nom du classeur voyage avec la ligne : c'est la source que
                # `batprocessentity` inscrira dans la provenance. Sans lui, il
                # ne resterait qu'un identifiant de session, illisible pour qui
                # relit une valeur six mois plus tard.
                'filename': file.name,
                'row_data': json.dumps(cleaned_row_data, ensure_ascii=False)  # Stocker en JSON string
            })
        
        print(f"BAT Import - Préparation des données: {len(rows_to_insert)} lignes à insérer")
        
        if len(rows_to_insert) > 0:
            # Créer la table avec le premier enregistrement pour définir la structure
            temp_db.add_row(rows_to_insert[0])
            print("Table temporaire créée")
            
            # Insérer le reste avec des requêtes bulk pour optimiser
            if len(rows_to_insert) > 1:
                # Préparer une requête bulk insert
                placeholders = ", ".join(["%s"] * len(rows_to_insert[0]))
                columns = list(rows_to_insert[0].keys())
                columns_str = ", ".join(columns)
                
                # Construire la requête d'insertion multiple
                values_list = []
                params_list = []
                
                for row in rows_to_insert[1:]:  # Ignorer le premier déjà inséré
                    values_list.append(f"({placeholders})")
                    params_list.extend([row[col] for col in columns])
                
                # Exécuter par lots de 500 pour éviter les limites SQL
                batch_size = 500
                for i in range(0, len(values_list), batch_size):
                    batch_values = values_list[i:i + batch_size]
                    batch_params = params_list[i * len(columns):(i + batch_size) * len(columns)]
                    
                    bulk_query = f"""
                        INSERT INTO {temp_db.table_scheme}.{temp_db.table_name} 
                        ({columns_str}) VALUES {', '.join(batch_values)}
                    """
                    
                    temp_db.execute(bulk_query, batch_params)
                    print(f"Lot {i//batch_size + 1} inséré ({len(batch_values)} lignes)")
            # Ajout du nom de la base créée associé à l'utilisateur.
            # created_at permet d'afficher l'ancienneté d'une session restée en attente
            # (sans quoi la liste des imports à reprendre n'est pas datable).
            bdd = database(user_import_base_name)
            bdd.add_row({
                "basename": temp_table_name,
                "owner_email": request.user.get("email"),
                "type": 'bat_import',
                "created_at": datetime.datetime.now().isoformat(timespec='seconds'),
            })
        print(f"BAT Import - Insertion terminée: {len(rows_to_insert)} lignes insérées")
        
    except Exception as e:
        print(f"Erreur lors de l'insertion en base: {str(e)}")
        return JsonResponse({"error": f"Erreur database temporaire: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    total_time = time.time() - start_time
    print(f"BAT Import - Préparation terminée en {total_time:.2f}s")
    
    return JsonResponse(
        {
            'ok': True,
            'session_id': session_id,
            'filename': file.name,
            'total_rows': len(L_values),
            'columns_found': L_names,
            'sample_rows': L_values[:3] if L_values else []  # 3 premières lignes pour aperçu
        },
        status=status.HTTP_200_OK
    )