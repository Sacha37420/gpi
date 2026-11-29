import os
import io
import re
import json
import logging

from django.http import JsonResponse
from django.db import transaction
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from openpyxl import load_workbook

from ...Excel.ExcelReader import ExcelReader
from ...Excel.excel_import_errors import ExcelImportError, ExcelImportErrors
# Les deux listes de préfixes de feuilles viennent du moteur qui fait
# réellement le mappage de sortie (`resolve_output_mapping`) : le contrôle de
# transversalité doit refuser exactement ce que ce moteur écrirait, pas ce
# qu'une troisième copie de ces listes laisserait croire.
from ...Excel.sql_compiler.kind_compiler import Default_sheet_name, Input_sheet_name
from ...Excel.import_checks import controler as controler_import
from ...Excel.import_checks import controler_texte_brut
from ...Excel import kind_analysis_cache
from ...Database.BDD import database
from ...transversalite.controle_import import appliquer as appliquer_transversalite
from ...Utils.autorized import autorization
from ...Utils import conseil_regles_store
from ...Utils.Text import simplify

logger = logging.getLogger(__name__)


def _error_details(erreur: ExcelImportError) -> dict:
    """
    Les champs d'une `ExcelImportError`, rendus séparément du message aplati.

    `str(e)` concatène tout dans une phrase : lisible, mais ni exploitable par
    le frontend (qui ne peut pas mettre la cellule en évidence) ni par
    l'analyse `/v1/albertimporterrorsexplain`, qui groupe par cause et a besoin
    de la feuille, de la cellule et de la formule séparées. `error` reste
    inchangé pour les appelants existants : ce champ-ci est un ajout.

    `hint` est rendu tel quel et doit rester affiché comme venant de l'équipe
    technique, jamais fondu dans une explication produite par un modèle.
    """
    return {
        'message': erreur.message,
        'sheet': erreur.sheet,
        'cell': erreur.cell,
        'formula': erreur.formula,
        'hint': erreur.hint,
    }


def _error_list(erreur: ExcelImportError) -> list:
    """Toutes les erreurs de l'import, et pas seulement la première.

    Les contrôles par élément du lecteur collectent désormais (`ExcelImportErrors`,
    sous-classe) : un classeur où dix indicateurs manquent de formule les rend
    toutes en une fois. C'est aussi ce que `/v1/albertimporterrorsexplain`
    attend — grouper par cause n'a aucun sens sur un lot d'une seule erreur.

    Une erreur **structurelle** (feuille absente, références irrésolues) reste
    seule dans la liste : il n'y avait rien à collecter.
    """
    if isinstance(erreur, ExcelImportErrors):
        return [_error_details(e) for e in erreur.erreurs]
    return [_error_details(erreur)]


def _convert_excel_type_to_sql(excel_type):
    if not excel_type or not isinstance(excel_type, str):
        return "TEXT"

    excel_type_lower = excel_type.strip().lower()

    if excel_type_lower in ("str", "string"):
        return "TEXT"
    elif excel_type_lower in ("int", "integer"):
        return "BIGINT"
    elif excel_type_lower in ("float", "double", "number"):
        return "DOUBLE PRECISION"
    elif excel_type_lower in ("bool", "boolean"):
        return "BOOLEAN"
    elif excel_type_lower in ("date", "datetime", "timestamp"):
        return "TIMESTAMP"
    elif '/' in excel_type or '\\' in excel_type:
        return "TEXT"
    elif excel_type.upper() in {"TEXT", "VARCHAR", "CHAR", "INTEGER", "BIGINT", "SMALLINT",
                                 "FLOAT", "DOUBLE PRECISION", "REAL", "NUMERIC", "DECIMAL",
                                 "BOOLEAN", "TIMESTAMP", "DATE", "TIME", "INTERVAL", "JSON", "JSONB"}:
        return excel_type.upper()
    else:
        logger.warning(f"Type Excel non reconnu '{excel_type}', conversion en TEXT")
        return "TEXT"


def _ensure_metadatas_table():
    """
    Crée la table metadatas si elle n'existe pas.
    Appelée en dehors de transaction.atomic() pour que le DDL soit auto-commité.
    """
    db = database("metadatas")
    if not db.exist():
        db.execute("""
            CREATE TABLE IF NOT EXISTS metadatas (
                id BIGSERIAL PRIMARY KEY,
                kind_id INTEGER NOT NULL,
                sheet TEXT NOT NULL,
                col INTEGER NOT NULL,
                row INTEGER NOT NULL,
                value TEXT
            )
        """)
        logger.info("Table metadatas créée")


def _parse_excel_ref(excel_simple_name: str):
    """Extrait (sheet, col_num, row_num) depuis un excel_simple_name de la forme 'sheet!A2'."""
    if '!' not in excel_simple_name:
        return None, 0, 0
    sheet, cell = excel_simple_name.split('!', 1)
    m = re.match(r'([A-Z]+)(\d+)', cell)
    if not m:
        return sheet, 0, 0
    col_letters, row_str = m.groups()
    col_num = 0
    for c in col_letters:
        col_num = col_num * 26 + (ord(c) - 64)
    return sheet, col_num, int(row_str)


def _cleanup_existing_data(kind_id):
    for table_name in ["inputs", "indicators", "datas", "metadatas"]:
        db = database(table_name)
        if not db.exist():
            continue
        for row in db.get_rows_from_attr("kind_id", kind_id):
            db.delete_row(row["id"])


def _save_calculation_data(kind_id, excel_reader):
    inputs_db = database("inputs")
    for input_data in excel_reader.inputs:
        try:
            inputs_db.add_row({
                "kind_id": kind_id,
                "excel_simple_name": input_data["excel_simple_name"],
                "name": input_data["name"],
                "type": input_data["type"],
                "help": input_data["help"],
                "possible_values": ""
            })
        except Exception as e:
            raise ExcelImportError(
                f"Impossible d'enregistrer l'input « {input_data.get('name')} ».",
                cell=input_data.get("excel_simple_name"),
                hint=f"Détail technique : {e}",
            )

    indicators_db = database("indicators")
    for indicator in excel_reader.indicators:
        try:
            indicators_db.add_row({
                "kind_id": kind_id,
                "excel_simple_name": indicator["excel_simple_name"],
                "name": indicator["name"],
                "calculation": json.dumps(indicator["calculation"], ensure_ascii=False),
                "seuils": json.dumps(indicator["seuils"]) if indicator.get("seuils") is not None else None,
                "sens": indicator.get("sens"),
                "titres": json.dumps(indicator["titres"]) if indicator.get("titres") is not None else None,
            })
        except Exception as e:
            raise ExcelImportError(
                f"Impossible d'enregistrer l'indicateur « {indicator.get('name')} ».",
                cell=indicator.get("excel_simple_name"),
                hint=f"Détail technique : {e}",
            )

    datas_db = database("datas")
    for data in excel_reader.datas:
        try:
            datas_db.add_row({
                "kind_id": kind_id,
                "excel_simple_name": data["excel_simple_name"],
                "calculation": json.dumps(data["calculation"], ensure_ascii=False)
            })
        except Exception as e:
            raise ExcelImportError(
                f"Impossible d'enregistrer la donnée « {data.get('name') or data.get('excel_simple_name')} ».",
                cell=data.get("excel_simple_name"),
                hint=f"Détail technique : {e}",
            )


def _save_metadata(kind_id: int, ER, wb):
    """
    Extrait et sauvegarde les cellules d'affichage (valeurs, non formules) des feuilles
    contenant des datas, en excluant toute cellule déjà chargée en inputs / datas / indicators.

    Ces cellules (titres, en-têtes, étiquettes de ligne, valeurs constantes orphelines)
    seront restituées lors de l'export au même emplacement relatif dans sheet_data.
    """
    # Positions déjà chargées : {(sheet, col_num, row_num)}
    loaded_positions = set()
    for inp in ER.inputs:
        sheet, col, row = _parse_excel_ref(inp["excel_simple_name"])
        if sheet:
            loaded_positions.add((sheet, col, row))
    for data in ER.datas:
        sheet, col, row = _parse_excel_ref(data["excel_simple_name"])
        if sheet:
            loaded_positions.add((sheet, col, row))
    for ind in ER.indicators:
        sheet, col, row = _parse_excel_ref(ind["excel_simple_name"])
        if sheet:
            loaded_positions.add((sheet, col, row))

    # Feuilles à scanner : uniquement celles contenant au moins une data
    data_sheets = {
        data["excel_simple_name"].split('!')[0]
        for data in ER.datas
        if '!' in data["excel_simple_name"]
    }

    meta_db = database("metadatas")
    count = 0

    for sheet_name in data_sheets:
        if sheet_name not in wb.sheetnames:
            continue
        sheet = wb[sheet_name]

        for row_cells in sheet.iter_rows():
            for cell in row_cells:
                if cell.value is None:
                    continue
                # Ignorer les formules : déjà capturées comme datas/indicators
                if isinstance(cell.value, str) and cell.value.startswith('='):
                    continue
                if (sheet_name, cell.column, cell.row) in loaded_positions:
                    continue

                meta_db.add_row({
                    "kind_id": kind_id,
                    "sheet": sheet_name,
                    "col": cell.column,
                    "row": cell.row,
                    "value": str(cell.value)
                })
                count += 1

    logger.info(f"Sauvegardé {count} cellules de métadonnées pour kind_id={kind_id}")


def _get_buildings_to_recalculate(kind_id, excel_reader):
    groups_db = database("usergroup")
    groups = groups_db.get_all_rows()

    buildings_to_recalculate = []
    total_buildings = 0
    total_groups_processed = 0
    failed_groups = []

    for group in groups:
        try:
            db = database(f"{group['tablename']}inputs")

            if not db.exist():
                logger.warning(f"Table {group['tablename']}inputs n'existe pas pour le groupe {group['name']}")
                continue

            existing_columns = db.get_columns()
            existing_columns_simplified = [simplify(col) for col in existing_columns]

            columns_added = 0
            simplified_added_columne = []
            for input_data in excel_reader.inputs:
                simplified_name = simplify(input_data["name"])
                if simplified_name not in existing_columns_simplified:
                    if simplified_name not in simplified_added_columne:
                        simplified_added_columne.append(simplified_name)
                        try:
                            sql_type = _convert_excel_type_to_sql(input_data["type"])
                            db.add_column(simplified_name, sql_type)
                            columns_added += 1
                            logger.debug(f"Colonne ajoutée: {simplified_name} (type Excel: {input_data['type']} -> SQL: {sql_type}) dans {group['tablename']}")
                        except Exception as e:
                            error_msg = f"Erreur ajout colonne '{simplified_name}' dans {group['tablename']}: {str(e)}"
                            logger.error(error_msg)
                            failed_groups.append(f"{group['name']}: {error_msg}")
                            raise Exception(f"COLUMN_ADD_ERROR: {error_msg}")

            buildings = db.get_all_rows()

            for building in buildings:
                buildings_to_recalculate.append({
                    'building_id': building["id"],
                    'group_id': group["id"],
                    'group_name': group["name"],
                    'group_tablename': group["tablename"]
                })

            total_buildings += len(buildings)
            total_groups_processed += 1

            logger.info(f"Groupe {group['tablename']}: {len(buildings)} bâtiments, {columns_added} nouvelles colonnes ajoutées")

        except Exception as e:
            error_msg = f"Erreur critique traitement groupe {group['tablename']}: {str(e)}"
            logger.error(error_msg)
            failed_groups.append(f"{group['name']}: {error_msg}")
            if "COLUMN_ADD_ERROR" in str(e):
                raise Exception(f"GROUP_PROCESSING_FAILED: {error_msg} | Failed groups: {failed_groups}")

    if failed_groups:
        logger.warning(f"Groupes avec erreurs non critiques: {failed_groups}")

    return buildings_to_recalculate, total_buildings, total_groups_processed


upload_param = openapi.Parameter(
    name='file',
    in_=openapi.IN_FORM,
    description='Fichier Excel à uploader',
    type=openapi.TYPE_FILE,
    required=True
)

input_sheet_param = openapi.Parameter(
    name='input_sheet',
    in_=openapi.IN_FORM,
    description='Nom de la feuille contenant les données d\'entrée',
    type=openapi.TYPE_STRING,
    required=True
)

indicator_sheet_param = openapi.Parameter(
    name='indicator_sheet',
    in_=openapi.IN_FORM,
    description='Nom de la feuille contenant les indicateurs',
    type=openapi.TYPE_STRING,
    required=True
)

header_rows_param = openapi.Parameter(
    name='header_rows',
    in_=openapi.IN_FORM,
    description='Nombre de lignes d\'en-tête à ignorer',
    type=openapi.TYPE_INTEGER,
    default=1
)

@swagger_auto_schema(
    method='post',
    manual_parameters=[upload_param, input_sheet_param, indicator_sheet_param, header_rows_param],
    responses={
        200: openapi.Response(
            description="Fichier traité avec succès",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'filename': openapi.Schema(type=openapi.TYPE_STRING),
                    'calculation_name': openapi.Schema(type=openapi.TYPE_STRING),
                    'inputs': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_STRING)
                    ),
                    'indicators': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_STRING)
                    ),
                    'datas': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_STRING)
                    ),
                    'summary': openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        properties={
                            'inputs_count': openapi.Schema(type=openapi.TYPE_INTEGER),
                            'indicators_count': openapi.Schema(type=openapi.TYPE_INTEGER),
                            'datas_count': openapi.Schema(type=openapi.TYPE_INTEGER),
                            'metadatas_count': openapi.Schema(type=openapi.TYPE_INTEGER)
                        }
                    ),
                    'recalculation': openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        properties={
                            'mode': openapi.Schema(type=openapi.TYPE_STRING),
                            'status': openapi.Schema(type=openapi.TYPE_STRING),
                            'buildings_to_recalculate': openapi.Schema(
                                type=openapi.TYPE_ARRAY,
                                items=openapi.Items(
                                    type=openapi.TYPE_OBJECT,
                                    properties={
                                        'building_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                        'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                        'group_name': openapi.Schema(type=openapi.TYPE_STRING),
                                        'group_tablename': openapi.Schema(type=openapi.TYPE_STRING)
                                    }
                                )
                            ),
                            'summary': openapi.Schema(
                                type=openapi.TYPE_OBJECT,
                                properties={
                                    'total_buildings': openapi.Schema(type=openapi.TYPE_INTEGER),
                                    'total_groups': openapi.Schema(type=openapi.TYPE_INTEGER),
                                    'buildings_count': openapi.Schema(type=openapi.TYPE_INTEGER)
                                }
                            )
                        }
                    )
                }
            )
        ),
        400: openapi.Response(
            description="Erreur dans l'upload",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        )
    },
    tags=['Calculs']
)
@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser])
def upload_excel(request):
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse(
            {'error': 'Utilisateur non autorisé'},
            status=status.HTTP_401_UNAUTHORIZED
        )

    file = request.FILES.get('file')
    input_sheet = request.data.get('input_sheet')
    indicator_sheet = request.data.get('indicator_sheet')
    header_rows = int(request.data.get('header_rows', 1))

    if not file:
        return JsonResponse({'error': "Aucun fichier n'a été fourni."}, status=status.HTTP_400_BAD_REQUEST)

    if not input_sheet or not indicator_sheet:
        return JsonResponse(
            {'error': "Le nom de la feuille d'inputs et/ou de la feuille d'indicateurs n'a pas été renseigné."},
            status=status.HTTP_400_BAD_REQUEST
        )

    if not file.name.endswith(('.xlsx', '.xls')):
        return JsonResponse(
            {'error': f"Le fichier « {file.name} » n'est pas un fichier Excel (.xlsx ou .xls)."},
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        wb = load_workbook(filename=io.BytesIO(file.read()))
    except Exception as e:
        return JsonResponse(
            {'error': f"Le fichier « {file.name} » n'a pas pu être ouvert comme fichier Excel : {e}"},
            status=status.HTTP_400_BAD_REQUEST
        )

    # Avant toute lecture : les noms de fonction que le parseur ne sait pas
    # lire. Contrôlés sur le texte brut parce qu'après parsing il est trop
    # tard — la formule est refusée, mais sous la forme illisible « état
    # partiel obtenu », qui ne désigne ni la fonction ni la cellule.
    constats_bruts = controler_texte_brut(wb)

    try:
        ER = ExcelReader(wb=wb)
        ER.add_indicators(indicator_sheet, header_rows, header_rows + 1)
        ER.add_inputs(input_sheet, header_rows, header_rows + 1, "sheet_Ref", 2, 3)
        ER.extand_all()
        # Transversalité : un nom réservé aux modules Bilan thermique et
        # Performances réelles n'est jamais une SORTIE (ni indicateur, ni valeur
        # par défaut) et toujours une ENTRÉE, dont le type et l'aide sont
        # imposés par le catalogue. Appelé ici, après `extand_all()`, parce que
        # le contrôle des valeurs par défaut a besoin des `datas` résolues ;
        # les refus arrivent dans le lot de `ExcelImportErrors`, que le bloc
        # ci-dessous rend déjà en entier au frontend.
        reprises_transversales = appliquer_transversalite(
            ER, Input_sheet_name, Default_sheet_name)
    except ExcelImportError as e:
        return JsonResponse(
            {
                'error': str(e),
                'error_details': _error_details(e),
                # Le lot complet. `error_details` reste la première erreur,
                # pour les appelants qui le lisaient déjà.
                'errors': _error_list(e),
            },
            status=status.HTTP_400_BAD_REQUEST
        )
    except Exception as e:
        logger.error(f"Erreur inattendue au traitement de '{file.name}': {e}", exc_info=True)
        return JsonResponse(
            {'error': (
                f"Erreur inattendue lors de la lecture du fichier Excel : {e}. "
                "Si le problème persiste, transmettez ce message et le fichier à l'équipe technique."
            )},
            status=status.HTTP_400_BAD_REQUEST
        )

    # DDL hors transaction pour auto-commit immédiat
    _ensure_metadatas_table()
    conseil_regles_store.ensure_table()

    calculation_name = os.path.splitext(file.name)[0].replace("_", " ")
    kind_db = database("kind")

    try:
        # Le kind est cherché mais **pas créé** avant la vérification : un
        # refus ne doit pas laisser derrière lui une méthode vide.
        kind_records = kind_db.get_rows_where([["name", "=", calculation_name]])
        kind_id = kind_records[0]["id"] if kind_records else None

        # La vérification a lieu ici, et nulle part ailleurs : après lecture,
        # pour disposer des formules résolues ; avant `_cleanup_existing_data`,
        # pour que le mot « refus » soit vrai. Un import ne rend jamais
        # « erreur » seul — il rend la liste, refus et avertissements séparés.
        rapport = controler_import(kind_id, calculation_name, ER, wb=wb,
                                   constats_bruts=constats_bruts)
        if rapport["refus"]:
            return JsonResponse(
                {
                    'error': rapport["message"],
                    'rapport': rapport,
                    # `errors` garde la forme attendue par le panneau de
                    # diagnostic déjà en place.
                    'errors': [
                        {'message': c['titre'], 'cell': c['cellule'],
                         'sheet': c['feuille'], 'hint': c['consequence'],
                         'geste': c['geste']}
                        for c in rapport["refus"]
                    ],
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if not kind_records:
            kind_db.add_row({"name": calculation_name})
            kind_records = kind_db.get_rows_where([["name", "=", calculation_name]])
        kind_id = kind_records[0]["id"]

        with transaction.atomic():
            _cleanup_existing_data(kind_id)
            _save_calculation_data(kind_id, ER)
            _save_metadata(kind_id, ER, wb)

        # L'analyse mémorisée décrit le classeur qui vient d'être remplacé :
        # elle doit disparaître avec lui. Sans cela, l'inventaire des conseils
        # servirait l'ancien catalogue et les anciens verdicts jusqu'à
        # expiration du cache.
        kind_analysis_cache.invalider(kind_id)

        # Le verdict des règles de conseil est **produit ici et enregistré**,
        # jamais recalculé à l'ouverture d'un écran : décider qu'une condition
        # est structurellement toujours vraie est une analyse de classeur, pas
        # une requête d'affichage.
        try:
            conseil_regles_store.ecrire(kind_id, rapport["analyses_conseils"])
        except Exception as e:
            logger.error("Enregistrement des règles de conseil impossible "
                         "pour '%s': %s", calculation_name, e, exc_info=True)

    except ExcelImportError as e:
        logger.error(f"Erreur d'enregistrement pour '{calculation_name}': {e}")
        return JsonResponse(
            {'error': str(e), 'error_details': _error_details(e), 'errors': _error_list(e)},
            status=status.HTTP_400_BAD_REQUEST
        )
    except Exception as e:
        logger.error(f"Erreur base de données pour '{calculation_name}': {str(e)}", exc_info=True)
        return JsonResponse(
            {'error': (
                f"Erreur lors de l'enregistrement en base de données : {e}. "
                "Le fichier Excel a été lu correctement, le problème n'est probablement pas "
                "dans son contenu — contactez l'équipe technique avec ce message."
            )},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

    meta_count = database("metadatas").get_rows_where([["kind_id", "=", kind_id]])

    response_data = {
        'filename': file.name,
        'calculation_name': calculation_name,
        'inputs': [input_data["name"] for input_data in ER.inputs],
        'indicators': [indicator["name"] for indicator in ER.indicators],
        'datas': [data["excel_simple_name"] for data in ER.datas],
        # Les données d'entrée que les modules Bilan thermique et Performances
        # réelles rempliront eux-mêmes : ni saisies, ni calculées par cette
        # méthode. Leur type et leur aide ont été repris du catalogue.
        'transversal_inputs': reprises_transversales,
        # Le rapport de vérification accompagne **aussi** un import réussi : ce
        # qui est passé en avertissement est ce qu'il faudra surveiller, et
        # c'est le seul moment où quelqu'un le lira.
        'rapport': rapport,
        'summary': {
            'inputs_count': len(ER.inputs),
            'indicators_count': len(ER.indicators),
            'datas_count': len(ER.datas),
            'metadatas_count': len(meta_count),
            'transversal_inputs_count': len(reprises_transversales),
            'refus_count': 0,
            'avertissements_count': len(rapport["avertissements"]),
        }
    }

    try:
        logger.info("Ajout des colonnes et récupération de la liste des bâtiments à recalculer")
        buildings_list, total_buildings, total_groups = _get_buildings_to_recalculate(kind_id, ER)

        response_data['recalculation'] = {
            'mode': 'liste_bâtiments',
            'status': 'terminé',
            'buildings_to_recalculate': buildings_list,
            'summary': {
                'total_buildings': total_buildings,
                'total_groups': total_groups,
                'buildings_count': len(buildings_list)
            },
            'message': f'{len(buildings_list)} bâtiments nécessitent un recalcul' if buildings_list else 'Aucun bâtiment à recalculer'
        }

        logger.info(f"Liste des bâtiments récupérée: {len(buildings_list)} bâtiments dans {total_groups} groupes")

    except Exception as e:
        error_msg = str(e)
        logger.error(f"Erreur lors de la récupération des bâtiments: {error_msg}")

        if "GROUP_PROCESSING_FAILED" in error_msg or "COLUMN_ADD_ERROR" in error_msg:
            return JsonResponse(
                {'error': f'CRITICAL_BUILDING_PROCESSING_ERROR: {error_msg}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        response_data['recalculation'] = {
            'mode': 'liste_bâtiments',
            'status': 'erreur_non_critique',
            'error': error_msg,
            'warning': 'Calcul ajouté mais problème lors de la gestion des bâtiments existants'
        }

    return JsonResponse(response_data, status=status.HTTP_200_OK)
