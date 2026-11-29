from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from openpyxl import load_workbook
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ...batiments.batiments import Bats
from ...Utils.identifiants import L_identifiants
from ...transversalite.catalogue import entree_de, reservees_parmi
from ...enrichment import provenance as prov
import io
import json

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
            description="Bâtiment(s) ajouté(s) ou modifié(s) dans le groupe",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'filename': openapi.Schema(type=openapi.TYPE_STRING),
                    'total_rows': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'success_count': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'error_count': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'operations': openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        properties={
                            'created': openapi.Schema(type=openapi.TYPE_INTEGER),
                            'updated': openapi.Schema(type=openapi.TYPE_INTEGER)
                        }
                    ),
                    'buildings_to_recalculate': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                'building_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                'operation': openapi.Schema(type=openapi.TYPE_STRING)
                            }
                        )
                    ),
                    'success_rate': openapi.Schema(type=openapi.TYPE_NUMBER)
                }
            )
        ),
        400: openapi.Response(
            description="Erreur dans l’upload ou dans les données",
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
    tags=['Bâtiments']
)
@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser])
def add_bat_from_excel(request):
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
        max_cols = 100  # Limite de sécurité
        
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

        # Colonnes réservées (transversalité, § 7.4) : projetées par le Bilan
        # thermique ou les Performances réelles, jamais importées. Ignorées, et
        # dites dans la réponse — refuser tout le classeur pour elles serait
        # disproportionné, les écrire serait les voir effacées au prochain calcul.
        colonnes_reservees = reservees_parmi(L_names)
        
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
            
            current_row += 1
        if not L_values:
            return JsonResponse(
                {'error': 'NO_DATA_FOUND'},
                status=status.HTTP_400_BAD_REQUEST
            )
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
        try:
            bats = Bats(group_basename)
        except Exception as e:
            return JsonResponse(
                {'error': f'ERREUR_INIT_BATS: {str(e)}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
        
        # Traitement des données avec Bats - désactiver les calculs automatiques
        success_count = 0
        error_count = 0
        errors = []
        created_count = 0
        updated_count = 0
        buildings_to_recalculate = []
        
        for i, row_data in enumerate(L_values):
                try:
                    row_number = i + 1
                    # Nettoyer les données : ne garder que les clés dont la valeur n'est ni None ni chaîne vide
                    cleaned_row_data = {k: v for k, v in row_data.items()
                                        if k not in colonnes_reservees
                                        and v is not None and (not isinstance(v, str) or v.strip() != "")}
                    # Utilisation de la classe Bats SANS calculs automatiques
                    result = bats.add_line(
                        cleaned_row_data,
                        auto_calculate=False,
                        # Le classeur et le rang de l'enregistrement : c'est ce
                        # qui permet, devant une valeur douteuse, de retourner
                        # au fichier qui l'a apportée.
                        provenance=prov.entree(
                            prov.ORIGINE_IMPORT,
                            source=file.name,
                            citation=f"enregistrement {row_number} du classeur",
                        ),
                    )
                    if result['status'] == 'success':
                        success_count += 1
                        # Compter les opérations spécifiques
                        if result['operation'].startswith('created'):
                            created_buildings = int(result['operation'].split(" ")[-1])
                            created_count += created_buildings
                            operation_type = 'created'
                        elif result['operation'].startswith('updated'):
                            updated_buildings = int(result['operation'].split(" ")[-1])
                            updated_count += updated_buildings
                            operation_type = 'updated'
                        else:
                            operation_type = 'unknown'
                        # Ajouter les bâtiments à la liste de recalcul
                        if 'building_id' in result and result['building_id']:
                            building_ids = result['building_id']
                            if isinstance(building_ids, list):
                                for building_id in building_ids:
                                    buildings_to_recalculate.append({
                                        'building_id': building_id,
                                        'group_id': group_id,
                                        'operation': operation_type,
                                        'row_number': row_number
                                    })
                            else:
                                buildings_to_recalculate.append({
                                    'building_id': building_ids,
                                    'group_id': group_id,
                                    'operation': operation_type,
                                    'row_number': row_number
                                })
                        else:
                            print(f"⚠️ Ligne {row_number}: Aucun building_id retourné par la classe Bats")
                    else:
                        error_msg = f"Ligne {row_number}: {result['message']}"
                        errors.append(error_msg)
                        try:
                            error_count += int(result['operation'].split(" ")[-1])
                        except:
                            error_count += 1
                except Exception as e:
                    error_msg = f'Ligne {row_number}: Erreur inattendue - {str(e)[:100]}'
                    errors.append(error_msg)
                    error_count += 1
        
        # Nettoyage de la liste de recalcul - supprimer les entrées sans building_id
        buildings_to_recalculate = [
            building for building in buildings_to_recalculate 
            if building.get('building_id') is not None
        ]
        
        # Statistiques de correspondance ligne/bâtiment
        lines_with_buildings = len(buildings_to_recalculate)
        lines_without_buildings = success_count - lines_with_buildings
        
        if lines_without_buildings > 0:
            print(f"⚠️ {lines_without_buildings} lignes traitées n'ont pas retourné d'ID de bâtiment pour le recalcul")
        
        # Si trop d'erreurs, retourner une erreur globale
        if error_count > 0 and error_count >= len(L_values) / 2:
            return JsonResponse(
                {
                    'error': 'TOO_MANY_ERRORS',
                    'details': errors[:10],  # Limiter les détails d'erreur
                    'success_count': success_count,
                    'error_count': error_count
                },
                status=status.HTTP_400_BAD_REQUEST
            )
            
    except Exception as e:
        import logging
        logging.error(f"Erreur lors de l'insertion en base: {str(e)}")
        return JsonResponse(
            {'error': 'DATABASE_ERROR'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
    # Réponse de succès avec statistiques détaillées et liste des bâtiments à recalculer
    response_data = {
        'filename': file.name,
        'total_rows': len(L_values),
        'success_count': success_count,
        'error_count': error_count,
        'operations': {
            'created': created_count,
            'updated': updated_count
        },
        'buildings_to_recalculate': buildings_to_recalculate,
        'columns_found': L_names,
        'processing_method': 'Bats_without_auto_calculations',
        'recalculation': {
            'mode': 'liste_bâtiments',
            'buildings_count': len(buildings_to_recalculate),
            'message': f'{len(buildings_to_recalculate)} bâtiments nécessitent un recalcul' if buildings_to_recalculate else 'Aucun bâtiment à recalculer'
        }
    }
    
    if colonnes_reservees:
        response_data['reserved_columns_ignored'] = [
            {'column': colonne, 'name': entree_de(colonne).nom, 'message': message}
            for colonne, message in colonnes_reservees.items()
        ]

    # Ajouter les erreurs si il y en a (mais pas trop)
    if errors:
        response_data['errors'] = errors[:5]  # Limiter à 5 erreurs max
        response_data['has_more_errors'] = len(errors) > 5
    
    # Ajouter un échantillon des valeurs pour validation (pas toutes)
    if L_values:
        response_data['sample_values'] = L_values[:3]  # 3 premières lignes max
    
    # Ajouter des informations sur la performance
    success_rate = (success_count / len(L_values)) * 100 if len(L_values) > 0 else 0
    response_data['success_rate'] = round(success_rate, 2)
    
    # Message de statut global
    if error_count == 0:
        if buildings_to_recalculate:
            response_data['status_message'] = f"✅ Traitement réussi: {success_count} bâtiments traités, {len(buildings_to_recalculate)} à recalculer"
        else:
            response_data['status_message'] = f"✅ Traitement réussi: {success_count} bâtiments traités, aucun recalcul nécessaire"
    elif success_count > error_count:
        response_data['status_message'] = f"⚠️ Traitement partiellement réussi: {success_count} succès, {error_count} erreurs"
    else:
        response_data['status_message'] = f"❌ Nombreuses erreurs: {error_count} erreurs sur {len(L_values)} lignes"
    if colonnes_reservees:
        response_data['status_message'] += (
            f" — {len(colonnes_reservees)} colonne(s) réservée(s) ignorée(s), remplie(s) "
            "automatiquement par le Bilan thermique ou les Performances réelles : "
            + ", ".join(entree_de(colonne).nom for colonne in colonnes_reservees)
        )
    
    return JsonResponse(response_data, status=status.HTTP_200_OK)

