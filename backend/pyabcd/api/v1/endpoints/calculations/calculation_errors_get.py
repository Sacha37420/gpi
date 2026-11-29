"""
Lecture des erreurs de calcul d'un groupe : quels indicators/default ont échoué
pour quels bâtiments, et quels inputs en sont les causes probables.

Alimenté par la table `{tablename}errors` écrite à chaque calcul
(`calculation_calculate.calculateForce`, cf. `Utils/calculation_errors_store.py`
pour le schéma). La remontée vers les inputs suspects n'est PAS stockée : elle
est recalculée ici à partir des formules actuelles du kind
(`Excel/error_dependencies.py`), donc jamais périmée par un réimport Excel.
"""
import json
import logging

from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi

from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.calculation_errors_store import read_kind_errors
from ...Excel.error_dependencies import KindErrorResolver

logger = logging.getLogger(__name__)

group_id_param = openapi.Parameter(
    name='group_id',
    in_=openapi.IN_QUERY,
    description='ID du groupe',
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
kind_id_param = openapi.Parameter(
    name='kind_id',
    in_=openapi.IN_QUERY,
    description="ID du type de calcul, ou -1 pour tous les kinds du groupe (même convention que /v1/calculationcalculate)",
    type=openapi.TYPE_STRING,
    required=False
)


def _resolve_kind_ids(group_row, kind_id, warnings):
    """
    Réplique à l'identique la convention de calculateForce
    (calculation_calculate.py) : kind_id < 0 => les kinds du champ `calculation`
    du groupe, avec repli sur tous les kinds de la table `kind`. Toute
    divergence ici rendrait le rapport d'erreurs incohérent avec ce qui a
    réellement été calculé.
    """
    if kind_id is not None and kind_id >= 0:
        return [kind_id]

    group_calc = group_row.get('calculation', '') or ''
    kind_ids = []
    if group_calc:
        try:
            kind_ids = [int(x) for x in json.loads(group_calc)]
        except Exception as e:
            warnings.append(
                f"Échec du parsing du champ 'calculation' du groupe (fallback sur tous les kinds): {str(e)}"
            )
            kind_ids = []
    if not kind_ids:
        kind_ids = [k.get('id') for k in database("kind").get_all_rows()]
    return kind_ids


def _describe_kind_errors(get_resolver, stored_entries):
    """
    Transforme les entrées stockées d'un (bâtiment, kind) en rapport détaillé.
    Retourne (errors, red_names, yellow_names, building_messages).

    `get_resolver` est un callable sans argument : le résolveur (qui charge les
    tables et le graphe du kind) n'est construit que s'il y a réellement des
    colonnes à résoudre — pas pour un échec niveau bâtiment seul.
    """
    building_messages = [
        e.get("message") for e in stored_entries if e.get("target") == "building"
    ]
    element_entries = [e for e in stored_entries if e.get("target") in ("indicator", "default")]

    failed_ind = [e["column"] for e in element_entries if e["target"] == "indicator" and e.get("column")]
    failed_def = [e["column"] for e in element_entries if e["target"] == "default" and e.get("column")]

    errors = get_resolver().resolve(failed_ind, failed_def) if (failed_ind or failed_def) else []

    # Un nom stocké sert de repli si la cellule n'est plus résolvable (kind
    # réimporté depuis le calcul) : on préfère un libellé daté à aucun libellé.
    stored_names = {
        (e["target"], e.get("column")): e.get("name")
        for e in element_entries if e.get("name")
    }
    for err in errors:
        if err.get("unresolved"):
            fallback = stored_names.get((err["target"], err["column"]))
            if fallback:
                err["name"] = fallback

    # ROUGE : les éléments en échec eux-mêmes. Pour une cible "default", `name`
    # est déjà le libellé de l'INPUT homonyme — un default n'a pas de champ
    # propre dans l'IHM, il ne fait que fournir la valeur par défaut de son
    # input, c'est donc ce champ de saisie qui doit virer au rouge.
    red_names = []
    for err in errors:
        if err["name"] and err["name"] not in red_names:
            red_names.append(err["name"])

    # JAUNE : inputs suspects, hors ceux déjà en rouge (le rouge l'emporte).
    yellow_names = []
    for err in errors:
        for inp in err["inputs"]:
            if inp["name"] not in red_names and inp["name"] not in yellow_names:
                yellow_names.append(inp["name"])

    return errors, sorted(red_names), sorted(yellow_names), building_messages


def build_errors_report(group_id, bat_ids, kind_id=-1):
    """
    Cœur de la lecture : rend `(rapport, erreur)` dont l'un des deux vaut None.
    `erreur` est un `{'error': message, 'status': code}` prêt à répondre.

    Extrait de la vue pour qu'un second lecteur puisse s'en servir sans
    reconstruire la convention de `kind_id`, la distinction « jamais calculé »
    / « calculé sans erreur », ni le repli de libellé. Le seul autre lecteur
    aujourd'hui est l'explication par Albert
    (`endpoints/albert/albert_calculation_errors_explain.py`), qui doit
    rapporter exactement les mêmes échecs que la page de calcul : deux
    remontées parallèles divergeraient au premier changement.
    """
    group = database("usergroup").get_rows_from_attr("id", group_id)
    if not group or "tablename" not in group[0]:
        return None, {'error': 'Groupe inconnu ou tablename manquant',
                      'status': status.HTTP_400_BAD_REQUEST}
    group_basename = group[0]["tablename"]

    DB_inputs = database(f"{group_basename}inputs")
    if not DB_inputs.check().exist():
        return None, {'error': 'Tables du groupe inexistantes',
                      'status': status.HTTP_400_BAD_REQUEST}

    known_ids = {row["id"] for row in DB_inputs.get_rows_from_attr("id", bat_ids)}
    found_ids = [b for b in bat_ids if b in known_ids]
    missing_ids = [b for b in bat_ids if b not in known_ids]
    if not found_ids:
        return None, {'error': "Aucun des bâtiments demandés n'existe dans ce groupe",
                      'status': status.HTTP_400_BAD_REQUEST}

    warnings = []
    kind_ids = _resolve_kind_ids(group[0], kind_id, warnings)
    if not kind_ids:
        return None, {'error': 'Aucun type de calcul disponible pour ce groupe',
                      'status': status.HTTP_400_BAD_REQUEST}

    kind_names = {k.get('id'): k.get('name') for k in database("kind").get_all_rows()}
    stored = read_kind_errors(group_basename, found_ids, kind_ids)

    # Un résolveur par kind, partagé par tous les bâtiments : la remontée de
    # dépendances ne dépend que des formules. Construit paresseusement, donc
    # jamais pour un kind sans aucune erreur.
    resolvers = {}

    def resolver_for(kid):
        if kid not in resolvers:
            resolvers[kid] = KindErrorResolver(kid)
        return resolvers[kid]

    results = []
    for bat_id in found_ids:
        kinds_report = []
        for kid in kind_ids:
            entries = stored.get(bat_id, {}).get(kid)
            if entries is None:
                kinds_report.append({
                    'kind_id': kid,
                    'kind_name': kind_names.get(kid),
                    'calculated': False,
                    'errors': [],
                    'red_names': [],
                    'yellow_names': [],
                    'building_errors': [],
                })
                continue

            try:
                errors, red, yellow, building_msgs = _describe_kind_errors(
                    lambda k=kid: resolver_for(k), entries
                ) if entries else ([], [], [], [])
            except Exception as e:
                logger.exception(
                    "Résolution des dépendances impossible (kind_id=%s, bat_id=%s)", kid, bat_id
                )
                warnings.append(
                    f"kind_id={kid}: remontée vers les inputs impossible ({str(e)}) — "
                    f"les éléments en erreur restent listés sans leurs inputs suspects"
                )
                errors = [
                    {
                        'target': e_.get('target'),
                        'column': e_.get('column'),
                        'name': e_.get('name') or e_.get('column'),
                        'excel_simple_name': e_.get('excel_simple_name'),
                        'caused_by': [],
                        'inputs': [],
                        'unresolved': True,
                    }
                    for e_ in entries if e_.get('target') in ('indicator', 'default')
                ]
                red = sorted({x['name'] for x in errors if x['name']})
                yellow = []
                building_msgs = [x.get('message') for x in entries if x.get('target') == 'building']

            kinds_report.append({
                'kind_id': kid,
                'kind_name': kind_names.get(kid),
                'calculated': True,
                'errors': errors,
                'red_names': red,
                'yellow_names': yellow,
                'building_errors': building_msgs,
            })
        results.append({'bat_id': bat_id, 'kinds': kinds_report})

    return {
        'group_id': group_id,
        'group_basename': group_basename,
        'kind_ids': kind_ids,
        'bat_ids': found_ids,
        'missing_bats': missing_ids,
        'results': results,
        'warnings': warnings,
    }, None


@swagger_auto_schema(
    method='get',
    manual_parameters=[group_id_param, bat_id_param, bat_ids_param, kind_id_param],
    responses={
        200: openapi.Response(
            description="Erreurs de calcul par bâtiment et par kind",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'group_basename': openapi.Schema(type=openapi.TYPE_STRING),
                    'kind_ids': openapi.Schema(
                        type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_INTEGER),
                        description="Kinds effectivement rapportés"
                    ),
                    'bat_ids': openapi.Schema(
                        type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_INTEGER)
                    ),
                    'missing_bats': openapi.Schema(
                        type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_INTEGER),
                        description="Bâtiments demandés mais absents de la table d'inputs du groupe"
                    ),
                    'results': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                'bat_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                'kinds': openapi.Schema(
                                    type=openapi.TYPE_ARRAY,
                                    items=openapi.Items(
                                        type=openapi.TYPE_OBJECT,
                                        properties={
                                            'kind_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                            'kind_name': openapi.Schema(type=openapi.TYPE_STRING),
                                            'calculated': openapi.Schema(
                                                type=openapi.TYPE_BOOLEAN,
                                                description="false = kind jamais calculé pour ce bâtiment (≠ aucune erreur)"
                                            ),
                                            'errors': openapi.Schema(
                                                type=openapi.TYPE_ARRAY,
                                                items=openapi.Items(type=openapi.TYPE_OBJECT),
                                                description="Éléments en échec, avec caused_by et inputs suspects"
                                            ),
                                            'red_names': openapi.Schema(
                                                type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING),
                                                description="Noms à colorer en rouge (éléments en erreur)"
                                            ),
                                            'yellow_names': openapi.Schema(
                                                type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING),
                                                description="Noms d'inputs à colorer en jaune (causes probables)"
                                            ),
                                            'building_errors': openapi.Schema(
                                                type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING),
                                                description="Échecs sans granularité colonne (repli moteur Python)"
                                            ),
                                        }
                                    )
                                )
                            }
                        )
                    ),
                    'warnings': openapi.Schema(
                        type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING)
                    ),
                }
            )
        ),
        400: openapi.Response(
            description="Paramètres manquants ou invalides",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT,
                                  properties={'error': openapi.Schema(type=openapi.TYPE_STRING)})
        ),
        401: openapi.Response(
            description="Utilisateur non autorisé",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT,
                                  properties={'error': openapi.Schema(type=openapi.TYPE_STRING)})
        ),
        500: openapi.Response(
            description="Erreur serveur",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT,
                                  properties={'error': openapi.Schema(type=openapi.TYPE_STRING)})
        ),
    },
    tags=['Calculs']
)
@api_view(['get'])
def calculation_errors_get(request):
    """
    Erreurs du dernier calcul, par bâtiment et par kind, avec les inputs
    suspects. Accepte bat_ids (liste séparée par virgules) ou bat_id.
    kind_id = -1 (ou absent) : tous les kinds du groupe.
    """
    try:
        A = autorization(request.user.get("email"))

        try:
            group_id = int(request.GET.get('group_id'))
        except (TypeError, ValueError):
            return JsonResponse(
                {'error': 'Paramètre group_id manquant ou invalide'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not A.group(group_id):
            return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

        try:
            kind_id = int(request.GET.get('kind_id'))
        except (TypeError, ValueError):
            kind_id = -1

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

        rapport, erreur = build_errors_report(group_id, bat_ids, kind_id)
        if erreur:
            return JsonResponse({'error': erreur['error']}, status=erreur['status'])
        return JsonResponse(rapport, status=status.HTTP_200_OK)

    except Exception as e:
        logger.exception("Erreur inattendue dans calculation_errors_get")
        return JsonResponse({'error': f'Erreur inattendue: {str(e)}'},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)
