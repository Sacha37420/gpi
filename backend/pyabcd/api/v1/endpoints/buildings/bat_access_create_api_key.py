from django.http import HttpResponse, JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
import csv
import io
import secrets
from datetime import datetime, timedelta
from openpyxl import Workbook
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ...batiments.batiments import Bats

@swagger_auto_schema(
    method='post',
    manual_parameters=[
        openapi.Parameter(
            name='group_id',
            in_=openapi.IN_FORM,
            description='ID du groupe pour lequel générer les clés d\'accès',
            type=openapi.TYPE_INTEGER,
            required=True
        ),
        openapi.Parameter(
            name='validity_days',
            in_=openapi.IN_FORM,
            description='Durée de validité en jours (par défaut : 365 jours / 1 an)',
            type=openapi.TYPE_INTEGER,
            required=False
        ),
        openapi.Parameter(
            name='base_url',
            in_=openapi.IN_FORM,
            description="URL de base du frontend (ex: https://app.cerema.fr) — utilisée pour générer les liens dans le CSV",
            type=openapi.TYPE_STRING,
            required=False
        ),
        openapi.Parameter(
            name='format',
            in_=openapi.IN_FORM,
            description="Format du fichier rendu : 'csv' (défaut) ou 'xlsx'. Mêmes colonnes dans les deux cas.",
            type=openapi.TYPE_STRING,
            enum=['csv', 'xlsx'],
            required=False
        )
    ],
    responses={
        200: openapi.Response(
            description="Fichier CSV ou classeur Excel contenant les clés d'accès générées",
            content={
                'text/csv': {},
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': {}
            }
        ),
        400: openapi.Response(
            description="Paramètres manquants ou invalides",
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
@api_view(['POST'])
@parser_classes([FormParser, MultiPartParser])
def generate_access_keys(request):
    """
    Génère des clés d'accès pour tous les bâtiments d'un groupe.
    
    Pour chaque enregistrement (site/bâtiment/section), génère une clé d'accès unique
    avec une date d'expiration, l'enregistre dans la table 'acces_key', 
    et retourne un fichier CSV contenant tous les triplets d'identifiants avec leurs clés.
    
    Colonnes du fichier retourné (CSV par défaut, ou classeur Excel avec
    format=xlsx) :
    id_site,id_batiment,id_section,access_key,expiration_date,created_at
    """

    # Récupération des paramètres
    group_id = request.POST.get('group_id')
    validity_days = request.POST.get('validity_days')
    base_url = (request.POST.get('base_url') or '').rstrip('/')
    export_format = (request.POST.get('format') or 'csv').strip().lower()

    if export_format not in ('csv', 'xlsx'):
        return JsonResponse({'error': 'INVALID_FORMAT'}, status=status.HTTP_400_BAD_REQUEST)

    # Validation du group_id
    if not group_id:
        return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    
    try:
        group_id = int(group_id)
    except ValueError:
        return JsonResponse({'error': 'INVALID_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    
    # Validation de validity_days (défaut : 365 jours)
    try:
        validity_days = int(validity_days) if validity_days else 365
    except ValueError:
        validity_days = 365
    
    # Vérification des autorisations
    A = autorization(request.user.get("email"))
    if not A.group(group_id):
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)
    # Génération de clés d'accès publiques : réservée au rôle GESTIONNAIRE.
    if not A.gestionnaire():
        return JsonResponse(
            {'error': "Accès refusé : rôle GESTIONNAIRE requis"},
            status=status.HTTP_403_FORBIDDEN
        )

    try:
        # Récupération du groupe
        DB_group = database("usergroup")
        group = DB_group.get_rows_from_attr("id", group_id)
        
        if not group or "tablename" not in group[0]:
            return JsonResponse({'error': 'GROUPE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)
        
        group_basename = group[0]["tablename"]
        
        # Récupération de tous les bâtiments du groupe (sans filtre)
        bats = Bats(group_basename)
        batiment_ids = bats.getIdsWhere([])  # Liste vide = pas de filtre, tous les bâtiments
        
        if not batiment_ids:
            return JsonResponse({'error': 'AUCUN_BATIMENT_DANS_LE_GROUPE'}, status=status.HTTP_400_BAD_REQUEST)
        
        # Accès à la table inputs pour récupérer les triplets (id_site, id_batiment, id_section)
        DB_inputs = database(f"{group_basename}inputs")  # SANS underscore entre basename et inputs
        
        # Création ou accès à la table acces_key
        DB_access = database("acces_key")
        
        # Si la table n'existe pas, elle sera créée automatiquement par le premier insert
        # Structure : group_id, id_site, id_batiment, id_section, access_key, expiration_date, created_at
        
        # Préparation des données pour le CSV
        csv_data = []
        current_time = datetime.now()
        expiration_date = current_time + timedelta(days=validity_days)
        
        # Génération des clés pour chaque bâtiment
        for bat_id in batiment_ids:
            # Récupération du triplet depuis la table inputs
            try:
                row = DB_inputs.get_rows_from_attr("id", bat_id)
                if not row:
                    continue
                
                # Simplifier les clés du dictionnaire pour accéder aux colonnes
                row_simplified = {simplify(k): v for k, v in row[0].items()}
                
                id_site = row_simplified.get(simplify("ID Site"), "")
                id_batiment = row_simplified.get(simplify("ID Batiment"), "")
                id_section = row_simplified.get(simplify("ID Section"), "")
                
                if not id_site or not id_batiment or not id_section:
                    continue
                    
            except Exception as e:
                continue
            
            # Génération d'une clé d'accès unique et sécurisée (32 bytes = 64 caractères hex)
            access_key = secrets.token_hex(32)
            
            # Enregistrement dans la base de données
            try:
                DB_access.set().add_row({
                    "group_id": group_id,
                    "id_site": id_site,
                    "id_batiment": id_batiment,
                    "id_section": id_section,
                    "access_key": access_key,
                    "expiration_date": expiration_date.isoformat(),
                    "created_at": current_time.isoformat()
                })
            except Exception:
                # En cas d'erreur (par exemple, clé déjà existante), on continue
                continue
            
            # Ajout au CSV
            entry = {
                'id_site': id_site,
                'id_batiment': id_batiment,
                'id_section': id_section,
                'access_key': access_key,
                'expiration_date': expiration_date.strftime('%Y-%m-%d %H:%M:%S'),
                'created_at': current_time.strftime('%Y-%m-%d %H:%M:%S'),
            }
            if base_url:
                entry['url_formulaire'] = f"{base_url}/public-access/site-form/{access_key}"
                entry['url_analyse'] = f"{base_url}/public-access/analyse/{access_key}"
            csv_data.append(entry)
        
        if not csv_data:
            return JsonResponse({'error': 'AUCUNE_CLE_GENEREE'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        
        fieldnames = ['id_site', 'id_batiment', 'id_section', 'access_key', 'expiration_date', 'created_at']
        if base_url:
            fieldnames += ['url_formulaire', 'url_analyse']
        base_filename = f"access_keys_group_{group_id}_{current_time.strftime('%Y%m%d_%H%M%S')}"

        if export_format == 'xlsx':
            # Classeur Excel : mêmes colonnes que le CSV, une feuille, en-tête
            # figé. Les liens restent du texte : un lien cliquable se poserait
            # avec cell.hyperlink, mais la colonne doit rester copiable telle
            # quelle vers un mail ou un autre tableur.
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Clés d'accès"
            sheet.append(fieldnames)
            for entry in csv_data:
                sheet.append([entry.get(name, '') for name in fieldnames])
            sheet.freeze_panes = 'A2'
            for column_cells in sheet.columns:
                largeur = max(len(str(cell.value)) if cell.value is not None else 0 for cell in column_cells)
                sheet.column_dimensions[column_cells[0].column_letter].width = min(max(largeur + 2, 12), 80)

            output = io.BytesIO()
            workbook.save(output)
            response = HttpResponse(
                output.getvalue(),
                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            )
            output.close()
            response['Content-Disposition'] = f'attachment; filename="{base_filename}.xlsx"'
            return response

        # Création du fichier CSV
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=fieldnames)

        # Écriture du header et des données
        writer.writeheader()
        writer.writerows(csv_data)

        # Préparation de la réponse HTTP avec le CSV
        csv_content = output.getvalue()
        output.close()

        response = HttpResponse(csv_content, content_type='text/csv')
        response['Content-Disposition'] = f'attachment; filename="{base_filename}.csv"'

        return response
        
    except Exception as e:
        return JsonResponse(
            {'error': f'Erreur inattendue: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
