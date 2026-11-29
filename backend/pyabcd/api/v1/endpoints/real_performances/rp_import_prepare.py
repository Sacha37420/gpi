import logging
from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework import status
from django.http import JsonResponse
import datetime
import json
import uuid
import csv
import io
from openpyxl import load_workbook
from openpyxl.utils.datetime import from_excel as _xl_from_excel
from ...Database.BDD import database
from ...Utils.autorized import autorization
from .rp_import_session_store import session_create

import re as _re

logger = logging.getLogger(__name__)

KNOWN_METER_TYPES = {
    'gaz', 'electricite', 'fioul', 'bois', 'granules',
    'reseau_chaleur', 'reseau_froid', 'propane', 'charbon', 'autre',
    'temperature', 'luminosite', 'humidite', 'co2',
    'dju', 'djf',
}
# Types personnalisés autorisés : lettres minuscules, chiffres, tirets bas (max 50 cars)
_METER_TYPE_RE = _re.compile(r'^[a-z0-9_]{1,50}$')


def parse_datetime(value):
    if isinstance(value, datetime.datetime):
        return value
    if isinstance(value, datetime.date):
        return datetime.datetime.combine(value, datetime.time.min)
    # Serial Excel (int ou float) : openpyxl n'a pas converti car format non reconnu
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 1 <= value <= 2958465:
        return _xl_from_excel(value)
    if value is None:
        raise ValueError("Valeur vide")
    formats = [
        "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M",
        "%Y-%m-%d",
        "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y",
    ]
    for fmt in formats:
        try:
            return datetime.datetime.strptime(str(value).strip(), fmt)
        except ValueError:
            continue
    raise ValueError(f"Format de datetime non reconnu: {value!r}")


def parse_file(file, file_ext):
    if file_ext in ('.xlsx', '.xls'):
        wb = load_workbook(file, data_only=True)
        ws = wb.worksheets[0]  # toujours la 1ère feuille, comme SheetJS côté frontend
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return [], []
        headers = [str(c) if c is not None else '' for c in rows[0]]
        return headers, rows[1:]

    if file_ext == '.csv':
        raw = file.read()
        # Essayer les encodages courants dans l'ordre ; latin-1 est un fallback sans erreur possible
        for enc in ('utf-8-sig', 'utf-8', 'cp1252', 'latin-1'):
            try:
                content = raw.decode(enc)
                break
            except (UnicodeDecodeError, LookupError):
                continue
        # Auto-detect delimiter (handles , ; \t — common in French exports)
        sample = content[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=',;\t')
        except csv.Error:
            dialect = csv.excel  # fallback: comma
        reader = csv.reader(io.StringIO(content), dialect=dialect)
        rows = list(reader)
        if not rows:
            return [], []
        return rows[0], rows[1:]

    if file_ext == '.json':
        content = json.loads(file.read().decode('utf-8'))
        if isinstance(content, list) and content:
            headers = list(content[0].keys())
            data_rows = [[row.get(h) for h in headers] for row in content]
            return headers, data_rows
        return [], []

    raise ValueError(f"Format non supporté: {file_ext}")


@swagger_auto_schema(
    method='post',
    manual_parameters=[
        openapi.Parameter('group_id', openapi.IN_FORM, type=openapi.TYPE_INTEGER, required=True),
        openapi.Parameter('file', openapi.IN_FORM, type=openapi.TYPE_FILE, required=True),
        openapi.Parameter('column_mapping', openapi.IN_FORM, type=openapi.TYPE_STRING, required=True,
                          description='JSON: {id_site, id_batiment?, id_section?, datetime, data_columns: {col: meter_type}}'),
    ],
    responses={200: openapi.Response('Préparation réussie'), 400: openapi.Response('Erreur')},
    tags=['Performances Réelles'],
)
@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
def rp_import_prepare(request):
    group_id = request.data.get("group_id")
    file = request.FILES.get("file")
    column_mapping_str = request.data.get("column_mapping")

    if not group_id or not file or not column_mapping_str:
        return JsonResponse({"error": "Paramètres requis (group_id, file, column_mapping)"}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    if not A.group(int(group_id)):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)
    # Import de relevés : saisie de donnée, réservée au rôle CONTRIBUTEUR.
    if not A.contributeur():
        return JsonResponse({"error": "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)

    try:
        column_mapping = json.loads(column_mapping_str)
    except json.JSONDecodeError:
        return JsonResponse({"error": "column_mapping: JSON invalide"}, status=status.HTTP_400_BAD_REQUEST)

    file_name = file.name.lower()
    if file_name.endswith('.xlsx') or file_name.endswith('.xls'):
        file_ext = '.xlsx'
    elif file_name.endswith('.csv'):
        file_ext = '.csv'
    elif file_name.endswith('.json'):
        file_ext = '.json'
    else:
        return JsonResponse({"error": "Format non supporté (.xlsx, .csv, .json)"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        headers, rows = parse_file(file, file_ext)
    except Exception as e:
        return JsonResponse({"error": f"Erreur lecture fichier: {str(e)}"}, status=status.HTTP_400_BAD_REQUEST)

    id_site_col = column_mapping.get('id_site')
    fixed_id_site = str(column_mapping.get('fixed_id_site', '') or '').strip()  # mode "un fichier par site"
    id_bat_col = column_mapping.get('id_batiment')
    id_sec_col = column_mapping.get('id_section')
    datetime_col = column_mapping.get('datetime')
    data_columns = column_mapping.get('data_columns', {})
    meter_refs = column_mapping.get('meter_refs') or {}           # colName → fixed ref string
    meter_refs_columns = column_mapping.get('meter_refs_columns') or {}  # colName → header col containing ref
    exterior_columns = set(column_mapping.get('exterior_columns') or [])

    if not fixed_id_site and not id_site_col:
        return JsonResponse({"error": "id_site (colonne) ou fixed_id_site sont obligatoires dans le mapping"}, status=status.HTTP_400_BAD_REQUEST)
    if not datetime_col:
        return JsonResponse({"error": "datetime est obligatoire dans le mapping"}, status=status.HTTP_400_BAD_REQUEST)
    if not data_columns:
        return JsonResponse({"error": "Au moins une colonne de données doit être mappée"}, status=status.HTTP_400_BAD_REQUEST)

    for col, mtype in data_columns.items():
        if not _METER_TYPE_RE.match(str(mtype)):
            return JsonResponse({"error": f"Type de capteur invalide: {mtype!r}. Utiliser uniquement lettres minuscules, chiffres et tirets bas (max 50 caractères)."}, status=status.HTTP_400_BAD_REQUEST)

    try:
        idx_site = headers.index(id_site_col) if id_site_col and not fixed_id_site else None
        idx_dt = headers.index(datetime_col)
        idx_bat = headers.index(id_bat_col) if id_bat_col and id_bat_col in headers else None
        idx_sec = headers.index(id_sec_col) if id_sec_col and id_sec_col in headers else None
        data_col_indices = {col: headers.index(col) for col in data_columns if col in headers}
        # Pre-resolve column-based meter_refs to their header index
        meter_ref_col_indices = {}
        for data_col, ref_col in meter_refs_columns.items():
            if ref_col in headers:
                meter_ref_col_indices[data_col] = headers.index(ref_col)
    except ValueError as e:
        return JsonResponse({"error": f"Colonne introuvable: {str(e)}"}, status=status.HTTP_400_BAD_REQUEST)

    if not data_col_indices:
        return JsonResponse({"error": "Aucune colonne de données trouvée dans le fichier"}, status=status.HTTP_400_BAD_REQUEST)

    session_id = str(uuid.uuid4())
    entity_counts = {}
    rows_to_insert = []

    _dbg_no_site = 0
    _dbg_no_dt   = 0
    _dbg_no_data = 0

    for row in rows:
        if fixed_id_site:
            id_site = fixed_id_site
        elif idx_site is not None:
            id_site = str(row[idx_site]).strip() if row[idx_site] is not None else ""
        else:
            id_site = ""
        if not id_site:
            if _dbg_no_site == 0:
                logger.warning(f"[RP_IMPORT DEBUG] 1ère ligne ignorée (id_site vide) : raw={row[idx_site]!r}, row={row}")
            _dbg_no_site += 1
            continue
        id_bat = str(row[idx_bat]).strip() if idx_bat is not None and row[idx_bat] is not None else ""
        id_sec = str(row[idx_sec]).strip() if idx_sec is not None and row[idx_sec] is not None else ""

        try:
            dt = parse_datetime(row[idx_dt])
            dt_str = dt.strftime("%Y-%m-%d %H:%M:%S")
        except Exception as _e:
            if _dbg_no_dt == 0:
                logger.warning(f"[RP_IMPORT DEBUG] 1ère ligne ignorée (datetime invalide) : raw={row[idx_dt]!r} type={type(row[idx_dt]).__name__} err={_e}")
            _dbg_no_dt += 1
            continue

        regular_entity_key = f"{id_site}|{id_bat}|{id_sec}"
        exterior_entity_key = f"{id_site}||"  # site only, no building

        _row_had_value = False
        for col_name, col_idx in data_col_indices.items():
            raw = row[col_idx]
            try:
                value = float(str(raw).replace('\xa0', '').replace(' ', '').replace(',', '.')) if raw is not None and str(raw).strip() not in ('', 'None') else None
            except (ValueError, TypeError):
                value = None
            if value is None:
                if _dbg_no_data == 0:
                    logger.warning(f"[RP_IMPORT DEBUG] valeur ignorée : col={col_name!r} raw={raw!r} type={type(raw).__name__}")
                continue
            _row_had_value = True

            is_exterior = col_name in exterior_columns
            entity_key = exterior_entity_key if is_exterior else regular_entity_key
            entity_counts[entity_key] = entity_counts.get(entity_key, 0) + 1

            # Resolve meter_ref: column-based takes priority over fixed string
            if col_name in meter_ref_col_indices:
                ref_raw = row[meter_ref_col_indices[col_name]]
                meter_ref = str(ref_raw).strip() if ref_raw is not None else ''
            else:
                meter_ref = meter_refs.get(col_name, '')

            rows_to_insert.append({
                'session_id': session_id,
                'entity_key': entity_key,
                'dt': dt_str,
                'col_name': col_name,
                'meter_type': data_columns[col_name],
                'meter_ref': meter_ref,
                'is_exterior': is_exterior,
                'value': value,
                'group_id': int(group_id),
            })

        if not _row_had_value:
            _dbg_no_data += 1

    logger.warning(f"[RP_IMPORT DEBUG] résumé : {len(rows)} lignes brutes, skip_site={_dbg_no_site}, skip_dt={_dbg_no_dt}, skip_data={_dbg_no_data}, insérées={len(rows_to_insert)}")

    if not rows_to_insert:
        total = len(rows)
        details = []
        if _dbg_no_site:
            details.append(f"{_dbg_no_site}/{total} ligne(s) ignorée(s) : colonne id_site vide ou None")
        if _dbg_no_dt:
            _sample = f" (ex: raw={rows[0][idx_dt]!r} type={type(rows[0][idx_dt]).__name__})" if total > 0 else ""
            details.append(f"{_dbg_no_dt}/{total} ligne(s) ignorée(s) : date/heure non reconnue{_sample}")
        if _dbg_no_data:
            details.append(f"{_dbg_no_data}/{total} ligne(s) ignorée(s) : aucune valeur numérique valide dans les colonnes mappées")
        if not details:
            details.append("cause inconnue — vérifier les colonnes mappées")
        return JsonResponse({
            "error": "Aucune donnée valide dans le fichier",
            "detail": " | ".join(details),
        }, status=status.HTTP_400_BAD_REQUEST)

    try:
        temp_table_name = f"temp_rp_import_{session_id.replace('-', '_')}"
        temp_db = database(temp_table_name)
        temp_db.add_row(rows_to_insert[0])

        if len(rows_to_insert) > 1:
            columns = list(rows_to_insert[0].keys())
            columns_str = ", ".join(columns)
            placeholders = ", ".join(["%s"] * len(columns))
            values_list = []
            params_list = []
            for r in rows_to_insert[1:]:
                values_list.append(f"({placeholders})")
                params_list.extend([r[col] for col in columns])
            batch_size = 500
            for i in range(0, len(values_list), batch_size):
                batch_vals = values_list[i:i + batch_size]
                batch_params = params_list[i * len(columns):(i + batch_size) * len(columns)]
                bulk_query = f"INSERT INTO {temp_db.table_scheme}.{temp_db.table_name} ({columns_str}) VALUES {', '.join(batch_vals)}"
                temp_db.execute(bulk_query, batch_params)
    except Exception as e:
        return JsonResponse({"error": f"Erreur stockage session: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    entities = []
    for entity_key, count in entity_counts.items():
        parts = entity_key.split('|')
        entities.append({
            'id_site': parts[0],
            'id_batiment': parts[1] if len(parts) > 1 else '',
            'id_section': parts[2] if len(parts) > 2 else '',
            'readings_count': count,
        })

    try:
        session_create(
            session_id=session_id,
            user_email=request.user.get("email", ""),
            group_id=int(group_id),
            temp_table=temp_table_name,
            entities=entities,
            data_columns=data_columns,
            total_readings=len(rows_to_insert),
            filename=file.name,
        )
    except Exception as e:
        logger.warning(f"[RP_IMPORT] Impossible d'enregistrer la session : {e}")

    return JsonResponse({
        'ok': True,
        'session_id': session_id,
        'entities': entities,
        'total_readings': len(rows_to_insert),
        'data_columns': data_columns,
    }, status=status.HTTP_200_OK)
