import json
import logging
from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ...Utils.basic_extraction import Calculation
from ...Utils.access_key_decorator import accept_access_key, get_bat_id_from_key
from ...Excel.sql_compiler.dual_check import dual_check_kind
from ...Excel.sql_compiler.engine_switch import is_switched, compute_kind_via_sql, SqlEngineError
from ...Excel.error_dependencies import describe_output_columns
from ...Utils.calculation_errors_store import (
    write_kind_errors, element_entry, building_entry,
)

logger = logging.getLogger(__name__)

# Définition des paramètres GET pour Swagger
kind_id_param = openapi.Parameter(
    name='kind_id',
    in_=openapi.IN_QUERY,
    description='ID du type de calcul',
    type=openapi.TYPE_STRING,
    required=True
)
bat_id_param = openapi.Parameter(
    name='bat_id',
    in_=openapi.IN_QUERY,
    description='ID du bâtiment (usage unique, ignoré si bat_ids est fourni)',
    type=openapi.TYPE_STRING,
    required=False
)
bat_ids_param = openapi.Parameter(
    name='bat_ids',
    in_=openapi.IN_QUERY,
    description='Liste des IDs de bâtiments séparés par des virgules (ex: 1,2,3)',
    type=openapi.TYPE_STRING,
    required=False
)
group_id_param = openapi.Parameter(
    name='group_id',
    in_=openapi.IN_QUERY,
    description='ID du groupe',
    type=openapi.TYPE_STRING,
    required=True
)

def calculateForce(kind_id, bat_ids, group_id, colonnes_modifiees=None, tout_le_parc=False):
    """
    Effectue les calculs pour une liste de bâtiments en utilisant la classe Calculation de basic_extraction.
    Optimisé pour le traitement par lots : init_calculation est appelée une seule fois par kind,
    toutes les données sont chargées en une seule requête, et les écritures sont groupées.

    Args:
        kind_id (int): ID du type de calcul (kind), ou -1 pour tous les kinds du groupe
        bat_ids (list[int]): Liste des IDs de bâtiments
        group_id (int): ID du groupe
        colonnes_modifiees (set[str] | None): noms de colonnes de
            `{groupe}inputs` qui viennent de changer. **`None` (défaut) =
            « on ne sait pas » = tous les kinds du groupe**, le comportement
            d'avant le 2026-11-19. Un ensemble, même vide, veut dire « voici
            exactement ce qui a changé » : seuls les kinds qui lisent une de
            ces colonnes sont recalculés (to_do_recalcul.md §7). Ignoré si
            `kind_id >= 0`, l'appelant ayant alors nommé son kind.
        tout_le_parc (bool): True pour calculer toute la table `inputs` plutôt
            que les seuls `bat_ids` — forme réservée au calcul de groupe, qui
            garde ainsi son plan sans clause `WHERE` (to_do_recalcul.md §3).
            `bat_ids` reste alors la liste des bâtiments attendus en retour.

    Returns:
        tuple: (success: bool, result: dict ou str, status_code: int)
    """
    try:
        # Validation du groupe
        DB = database("usergroup")
        group = DB.get_rows_from_attr("id", group_id)
        if not group or "tablename" not in group[0]:
            return False, 'Groupe inconnu ou tablename manquant', status.HTTP_400_BAD_REQUEST

        group_basename = group[0]["tablename"]

        # Vérification de l'existence des tables
        DB_inputs = database(f"{group_basename}inputs")
        if not DB_inputs.check().exist():
            return False, 'Tables du groupe inexistantes', status.HTTP_400_BAD_REQUEST

        # Chargement de toutes les données en une seule requête DB
        all_input_rows = DB_inputs.get_rows_from_attr("id", bat_ids)
        bat_data_by_id = {row["id"]: row for row in all_input_rows}

        found_ids = list(bat_data_by_id.keys())
        missing_ids = [b for b in bat_ids if b not in bat_data_by_id]

        if not found_ids:
            return False, "Aucune donnée d'inputs pour les bâtiments demandés", status.HTTP_400_BAD_REQUEST

        warnings = []

        # Détermination des kinds à calculer
        if kind_id < 0:
            group_calc = group[0].get('calculation', '') or ''
            kind_ids = []
            if group_calc:
                try:
                    kind_ids = [int(x) for x in json.loads(group_calc)]
                except Exception as e:
                    warnings.append(f"Échec du parsing du champ 'calculation' du groupe (fallback sur tous les kinds): {str(e)}")
                    kind_ids = []
            if not kind_ids:
                # Convention conservée telle quelle (décision D2) : un champ
                # vide ou illisible veut dire « tous les kinds ». Mais elle se
                # JOURNALISE désormais, et remonte dans les avertissements : un
                # groupe mal configuré recalcule treize méthodes au lieu des
                # deux qu'il emploie, et rien ne le disait.
                kind_ids = [k.get('id') for k in database("kind").get_all_rows()]
                logger.warning(
                    "Groupe %s : champ `calculation` vide ou illisible, les %d kinds de la "
                    "base sont retenus (convention « vide = tous »)", group_id, len(kind_ids))
                warnings.append(
                    f"Le groupe ne déclare aucune méthode de calcul : les {len(kind_ids)} "
                    "kinds de la base sont recalculés (convention « vide = tous »)")
            # Ordre croissant, et non celui du JSON ni celui d'un `SELECT *`
            # sans `ORDER BY` : quand deux kinds écrivent la même colonne
            # physique, le dernier exécuté gagne, donc l'ordre fait partie du
            # résultat (cf. .doc/documentation_technique/historique/PHASE4_REPORT.md
            # §2). Il était jusqu'ici
            # non déterminé dans la branche « vide = tous ».
            kind_ids = sorted({int(k) for k in kind_ids if k is not None})
        else:
            kind_ids = [kind_id]

        if not kind_ids:
            return False, 'Aucun type de calcul disponible pour ce groupe', status.HTTP_400_BAD_REQUEST

        # Recalcul incrémental (to_do_recalcul.md §7) : l'appelant a dit ce qui
        # a changé, on ne garde que les kinds qui le lisent. Granularité kind
        # ENTIER, décision D5 : la table {groupe}errors est réécrite par kind,
        # un recalcul portant sur une partie des sorties effacerait les erreurs
        # des autres. Le gain des §3 et §4 est conservé en entier.
        if kind_id < 0 and colonnes_modifiees is not None:
            restreints, reserves = kind_ids, []
            try:
                from ...Excel import dependances_inverses as di
                restreints, reserves = di.kinds_touches(kind_ids, colonnes_modifiees)
            except Exception as e:
                # `kinds_touches` protège déjà chaque kind séparément ; ce
                # filet-ci couvre ce qui l'entoure (import, bug inattendu).
                # Dans le doute on recalcule TOUT le groupe : la restriction
                # est une optimisation, et une optimisation ne doit jamais
                # pouvoir empêcher un calcul.
                logger.exception(
                    "Restriction aux kinds concernés impossible pour le groupe %s, "
                    "tous les kinds du groupe sont recalculés", group_id)
                reserves = [f"Restriction aux méthodes concernées impossible ({e}) : "
                            "toutes les méthodes du groupe sont recalculées"]
            kind_ids = restreints
            warnings.extend(reserves)
            if not kind_ids:
                # Aucune méthode ne lit ces colonnes : il n'y a rien à faire,
                # et ce n'est PAS un échec — c'est précisément le but.
                return True, {
                    'status': 'success',
                    'successful_kinds': 0,
                    'total_kinds': 0,
                    'kind_ids': [],
                    'successful_bats': 0,
                    'total_bats': len(found_ids),
                    'missing_bats': missing_ids,
                    'bat_ids': found_ids,
                    'group_basename': group_basename,
                    'calculated_values': [],
                    'warnings': warnings,
                    'message': 'Aucune méthode de calcul ne dépend des colonnes modifiées',
                }, status.HTTP_200_OK

        # Ouverture des tables cibles une seule fois
        DB_indicators = database(f"{group_basename}indicators")
        DB_defaults = database(f"{group_basename}default")

        # Types des colonnes de la table inputs (utilisés pour typer les colonnes de default)
        inputs_col_types = DB_inputs.get().get_column_types()

        calculated_values = []
        not_calculated = []
        successful_kinds = 0
        total_kinds = len(kind_ids)

        for kid in kind_ids:
            try:
                ind_batch_ids = []
                ind_batch_updates = []
                def_batch_ids = []
                def_batch_updates = []
                kind_had_success = False
                used_sql_engine = False
                # {bat_id: {"indicators": [col...], "default": [col...]}} pour ce kind —
                # rempli par le chemin SQL, puis écrit dans {group}errors.
                sql_errors_by_bat = {}
                # {bat_id: message} pour le repli Python, qui ne sait pas dire QUELLE
                # colonne a échoué (granularité bâtiment entier).
                building_errors_by_bat = {}

                # Phase 3/4 (to_do_calculate.md §3-4) : bascule kind par kind.
                # Depuis le 2026-08-04, SQL_ENGINE_KINDS absent -> is_switched()
                # toujours True -> ce bloc s'exécute pour tous les kinds par
                # défaut (cf. engine_switch.py pour l'échappatoire Python).
                if is_switched(kid):
                    try:
                        ind_by_id, def_by_id, failed_by_id = compute_kind_via_sql(
                            kid, group_basename, found_ids, tout_le_parc=tout_le_parc)
                        used_sql_engine = True
                        for bat_id in found_ids:
                            failed = failed_by_id.get(bat_id)
                            indicators = ind_by_id.get(bat_id, {})
                            defaults = def_by_id.get(bat_id, {})

                            if failed:
                                # Granularité par colonne (2026-08-26) : on nomme
                                # désormais les indicators/default fautifs, au lieu du
                                # seul "ce bâtiment a échoué". Alimente sql_errors_by_bat,
                                # écrit ensuite dans {group}errors.
                                not_calculated.append({
                                    'bat_id': bat_id,
                                    'kind_id': kid,
                                    'failed_indicators': failed['indicators'],
                                    'failed_default': failed['default'],
                                    'error': "Échec du calcul SQL pour {} colonne(s) de ce bâtiment (moteur SQL basculé, cf. SQL_ENGINE_KINDS)".format(
                                        len(failed['indicators']) + len(failed['default'])
                                    ),
                                })
                                sql_errors_by_bat[bat_id] = failed

                            # Écriture partielle : les colonnes réussies sont écrites même
                            # si d'autres ont échoué ; les colonnes en échec valent None et
                            # sont donc persistées en NULL (jamais laissées à une valeur
                            # périmée d'un calcul précédent).
                            if indicators:
                                ind_batch_ids.append(bat_id)
                                ind_batch_updates.append(indicators)
                            if defaults:
                                def_batch_ids.append(bat_id)
                                def_batch_updates.append(defaults)

                            # `calculated_values` (et donc successful_bats) ne compte que
                            # les bâtiments SANS aucune colonne en échec : la sémantique de
                            # la réponse HTTP reste celle d'avant l'écriture partielle.
                            if not failed and (indicators or defaults):
                                calculated_values.append({'bat_id': bat_id, 'kind_id': kid, 'values': indicators})
                                kind_had_success = True
                    except SqlEngineError as e:
                        # Repli automatique sur le moteur Python (ci-dessous) —
                        # jamais en cas de divergence silencieuse, uniquement
                        # en cas d'erreur SQL (cf. to_do_calculate.md Phase 3 §3).
                        # Journalisé avec la portée et le nombre de bâtiments :
                        # c'est cette ligne qui permet de savoir, en
                        # production, si le repli est atteint et à quelle
                        # fréquence (to_do_recalcul.md §10.2, qui ne pouvait
                        # que le déduire).
                        logger.error(
                            "SQL_ENGINE_KINDS: erreur SQL pour kind_id=%s (groupe=%s, "
                            "%d bâtiment(s), portée=%s), repli automatique sur le moteur "
                            "Python : %s",
                            kid, group_basename, len(found_ids),
                            "parc entier" if tout_le_parc else "filtrée", e,
                        )
                        used_sql_engine = False

                if not used_sql_engine:
                    # ---- Moteur Python (ExcelCalculator), inchangé ----
                    # init_calculation appelée une seule fois par kind
                    calc = Calculation()
                    calc.init_calculation(kid)

                    for bat_id in found_ids:
                        try:
                            bat_data = bat_data_by_id[bat_id]

                            # Construction du dict d'inputs
                            inputs_dict = {}
                            unnamed_count = 0
                            for inp in calc.inputs:
                                param_name = inp.get("name")
                                if not param_name:
                                    unnamed_count += 1
                                    continue
                                simplified = simplify(param_name)
                                for col_name, col_val in bat_data.items():
                                    if simplify(col_name) == simplified:
                                        inputs_dict[simplified] = col_val
                                        break

                            if unnamed_count:
                                warnings.append(
                                    f"kind_id={kid}, bat_id={bat_id}: {unnamed_count} input(s) sans nom ignoré(s)"
                                )

                            if calc.inputs and not inputs_dict:
                                msg = 'Aucun input correspondant trouvé dans les données du bâtiment'
                                not_calculated.append({'bat_id': bat_id, 'kind_id': kid, 'error': msg})
                                building_errors_by_bat[bat_id] = msg
                                continue

                            defaults, indicators = calc.calculate(inputs_dict)

                            if not indicators and not defaults:
                                msg = 'Le calcul n\'a produit aucun résultat (indicators et defaults tous deux vides)'
                                not_calculated.append({'bat_id': bat_id, 'kind_id': kid, 'error': msg})
                                building_errors_by_bat[bat_id] = msg
                                continue

                            if indicators:
                                ind_batch_ids.append(bat_id)
                                ind_batch_updates.append(indicators)
                            if defaults:
                                def_batch_ids.append(bat_id)
                                def_batch_updates.append(defaults)

                            calculated_values.append({'bat_id': bat_id, 'kind_id': kid, 'values': indicators})
                            kind_had_success = True

                        except Exception as e:
                            not_calculated.append({'bat_id': bat_id, 'kind_id': kid, 'error': str(e)})
                            building_errors_by_bat[bat_id] = str(e)

                # Écriture groupée pour ce kind
                if ind_batch_ids:
                    try:
                        # conseil* → TEXT, sinon DOUBLE PRECISION
                        ind_col_types = {
                            k: 'TEXT' if k.startswith('conseil') else 'DOUBLE PRECISION'
                            for k in ind_batch_updates[0]
                        } if ind_batch_updates else {}
                        DB_indicators.set().upsert_multiple_rows(
                            rows_ids=ind_batch_ids, updates=ind_batch_updates, column_types=ind_col_types
                        )
                    except Exception as e:
                        not_calculated.extend([{
                            'bat_id': b,
                            'kind_id': kid,
                            'table': f"{group_basename}indicators",
                            'attempted_data': ind_batch_updates[ind_batch_ids.index(b)] if b in ind_batch_ids else None,
                            'error': str(e)
                        } for b in ind_batch_ids])
                        kind_had_success = False

                if def_batch_ids:
                    try:
                        # Types copiés depuis {groupe}inputs
                        def_col_types = {
                            k: inputs_col_types.get(k, 'TEXT')
                            for k in def_batch_updates[0]
                        } if def_batch_updates else {}
                        # upsert_multiple_rows n'applique def_col_types qu'aux colonnes
                        # qu'il CRÉE ; sur une colonne déjà existante il ne regarde que
                        # updates[0]. Or {groupe}inputs peut avoir été promue en TEXT
                        # (saisie non numérique) après la création de la colonne homonyme
                        # de {groupe}default, restée numérique. Sans cette réconciliation,
                        # une seule valeur non numérique, portée par n'importe quel
                        # bâtiment du lot, fait échouer l'écriture des defaults pour TOUT
                        # le groupe (constaté le 2026-08-26 : 88 bâtiments perdus à cause
                        # d'un seul 'NC').
                        DB_defaults.set().widen_columns_to(def_col_types)
                        DB_defaults.set().upsert_multiple_rows(
                            rows_ids=def_batch_ids, updates=def_batch_updates, column_types=def_col_types
                        )
                    except Exception as e:
                        not_calculated.extend([{
                            'bat_id': b,
                            'kind_id': kid,
                            'table': f"{group_basename}default",
                            'attempted_data': def_batch_updates[def_batch_ids.index(b)] if b in def_batch_ids else None,
                            'error': str(e)
                        } for b in def_batch_ids])
                        kind_had_success = False

                # Écriture de {groupe}errors pour ce kind. La colonne du kind est
                # INTÉGRALEMENT remplacée pour tous les bâtiments traités : un
                # bâtiment redevenu bon reçoit [], ce qui efface ses erreurs
                # précédentes. Ne peut pas faire échouer le calcul (cf.
                # write_kind_errors, qui absorbe ses propres exceptions).
                errors_by_bat = {}
                if sql_errors_by_bat:
                    # Les noms lisibles sont résolus une seule fois par kind, et
                    # seulement s'il y a effectivement des erreurs.
                    described = describe_output_columns(kid)
                    for bat_id, failed in sql_errors_by_bat.items():
                        entries = []
                        for target, columns in (("indicator", failed["indicators"]),
                                                ("default", failed["default"])):
                            for column in columns:
                                d = described.get((target, column), {})
                                entries.append(element_entry(
                                    target, column,
                                    name=d.get("name"),
                                    excel_simple_name=d.get("excel_simple_name"),
                                ))
                        errors_by_bat[bat_id] = entries
                for bat_id, message in building_errors_by_bat.items():
                    errors_by_bat[bat_id] = [building_entry(message)]

                write_kind_errors(group_basename, kid, found_ids, errors_by_bat)

                # Phase 3 (to_do_calculate.md §2) : double calcul + comparaison,
                # actif seulement si SQL_ENGINE_DUAL_CHECK=true. Ne modifie jamais
                # le résultat retourné ci-dessous (toujours celui du moteur
                # Python) — vérification en plus, jamais un remplacement. Non
                # pertinent (et donc ignoré) si ce kind est déjà basculé sur SQL
                # via SQL_ENGINE_KINDS : comparer SQL à SQL n'apporte rien.
                if not used_sql_engine:
                    dual_check_kind(
                        kid, group_basename, found_ids,
                        dict(zip(ind_batch_ids, ind_batch_updates)),
                        dict(zip(def_batch_ids, def_batch_updates)),
                    )

                if kind_had_success:
                    successful_kinds += 1

            except Exception as e:
                not_calculated.extend([{'bat_id': b, 'kind_id': kid, 'error': str(e)} for b in found_ids])

        # Construction de la réponse
        if successful_kinds == 0:
            return False, {
                'error': 'Tous les calculs ont échoué',
                'not_calculated': not_calculated,
                'missing_bats': missing_ids,
                'warnings': warnings,
                # Présents aussi dans la réponse d'échec depuis le 2026-11-19 :
                # l'appelant qui agrège (value_set.py) doit pouvoir dire
                # combien de méthodes ont été tentées, même quand toutes ont
                # échoué.
                'successful_kinds': 0,
                'total_kinds': total_kinds,
                'kind_ids': kind_ids,
                'failed_kinds': sorted({e['kind_id'] for e in not_calculated}),
            }, status.HTTP_400_BAD_REQUEST

        successful_bats = len(set(entry['bat_id'] for entry in calculated_values))
        is_partial = successful_kinds < total_kinds or len(not_calculated) > 0
        result = {
            'status': 'partial' if is_partial else 'success',
            'successful_kinds': successful_kinds,
            'total_kinds': total_kinds,
            # Les kinds réellement traités, dans l'ordre où ils l'ont été :
            # avec la restriction du §7, « tous ceux du groupe » n'est plus une
            # déduction possible depuis total_kinds seul.
            'kind_ids': kind_ids,
            'successful_bats': successful_bats,
            'total_bats': len(found_ids),
            'missing_bats': missing_ids,
            'bat_ids': found_ids,
            'group_basename': group_basename,
            'calculated_values': calculated_values,
            'warnings': warnings,
        }
        if is_partial:
            result['failed_kinds'] = sorted({e['kind_id'] for e in not_calculated})
            result['not_calculated'] = not_calculated
            result['message'] = 'Calculs partiellement réussis'
        else:
            result['message'] = 'Tous les calculs ont réussi'

        return True, result, status.HTTP_200_OK

    except Exception as e:
        return False, f'Erreur inattendue: {str(e)}', status.HTTP_500_INTERNAL_SERVER_ERROR

@swagger_auto_schema(
    method='get',
    manual_parameters=[kind_id_param, bat_id_param, bat_ids_param, group_id_param],
    responses={
        200: openapi.Response(
            description="Résultat des calculs pour tous les types du bâtiment",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'status': openapi.Schema(
                        type=openapi.TYPE_STRING,
                        description="Statut: success, partial_success, ou unknown"
                    ),
                    'successful_kinds': openapi.Schema(
                        type=openapi.TYPE_INTEGER,
                        description="Nombre de types calculés avec succès"
                    ),
                    'total_kinds': openapi.Schema(
                        type=openapi.TYPE_INTEGER,
                        description="Nombre total de types traités"
                    ),
                    'failed_kinds': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_OBJECT),
                        description="Liste des types ayant échoué (si applicable)"
                    ),
                    'message': openapi.Schema(
                        type=openapi.TYPE_STRING,
                        description="Message descriptif du résultat"
                    ),
                    'bat_ids': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_INTEGER),
                        description="IDs des bâtiments traités"
                    ),
                    'successful_bats': openapi.Schema(
                        type=openapi.TYPE_INTEGER,
                        description="Nombre de bâtiments calculés avec succès"
                    ),
                    'total_bats': openapi.Schema(
                        type=openapi.TYPE_INTEGER,
                        description="Nombre total de bâtiments traités"
                    ),
                    'missing_bats': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_INTEGER),
                        description="IDs de bâtiments introuvables en base"
                    ),
                    'group_basename': openapi.Schema(
                        type=openapi.TYPE_STRING,
                        description="Nom de base du groupe"
                    ),
                    'calculated_values': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                'kind_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                'values': openapi.Schema(type=openapi.TYPE_OBJECT)
                            }
                        ),
                        description="Détails des calculs par bâtiment et par kind"
                    ),
                    'not_calculated': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                'kind_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                'elements': openapi.Schema(
                                    type=openapi.TYPE_ARRAY,
                                    items=openapi.Items(type=openapi.TYPE_STRING)
                                )
                            }
                        ),
                        description="Liste des éléments qui n'ont pas pu être calculés"
                    )
                }
            )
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
    tags=['Calculs']
)
@api_view(['get'])
@parser_classes([MultiPartParser, FormParser])
@accept_access_key
def calculate(request):
    """
    Endpoint pour effectuer des calculs sur un ou plusieurs bâtiments.
    Accepte bat_ids (liste séparée par virgules) ou bat_id (valeur unique).
    Vérifie les autorisations de l'utilisateur avant d'appeler calculateForce.
    """
    try:
        try:
            kind_id = int(request.GET.get('kind_id'))
        except (TypeError, ValueError):
            kind_id = -1
        if not kind_id:
            kind_id = -1

        if hasattr(request, 'api_key_info'):
            key = request.api_key_info
            group_id = int(key['group_id'])
            bat_id = get_bat_id_from_key(key)
            if bat_id is None:
                return JsonResponse({'error': 'BATIMENT_NOT_FOUND'}, status=status.HTTP_404_NOT_FOUND)
            bat_ids = [bat_id]
        else:
            A = autorization(request.user.get("email"))
            try:
                group_id = int(request.GET.get('group_id'))
            except (TypeError, ValueError):
                return JsonResponse(
                    {'error': 'Paramètre group_id manquant ou invalide'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            bat_ids_raw = request.GET.get('bat_ids') or request.GET.get('bat_id')
            if not bat_ids_raw:
                return JsonResponse(
                    {'error': 'Paramètre bat_ids ou bat_id requis'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            try:
                bat_ids = [int(x.strip()) for x in bat_ids_raw.split(',') if x.strip()]
            except ValueError:
                return JsonResponse(
                    {'error': 'bat_ids doit être une liste d\'entiers séparés par des virgules'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            if not bat_ids:
                return JsonResponse({'error': 'La liste de bâtiments est vide'}, status=status.HTTP_400_BAD_REQUEST)
            if not A.group(group_id):
                return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)
            # Le calcul découle de la saisie : celui qui renseigne les données
            # doit pouvoir vérifier ce qu'elles produisent. Rôle CONTRIBUTEUR.
            if not A.contributeur():
                return JsonResponse({'error': "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)

        success, result, status_code = calculateForce(kind_id, bat_ids, group_id)

        if success:
            return JsonResponse(result, status=status_code)
        else:
            if isinstance(result, dict):
                return JsonResponse(result, status=status_code)
            else:
                return JsonResponse({'error': result}, status=status_code)

    except Exception as e:
        return JsonResponse(
            {'error': f'Erreur inattendue: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

