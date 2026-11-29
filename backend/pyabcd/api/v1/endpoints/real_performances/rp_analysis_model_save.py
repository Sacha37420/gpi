from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
import datetime
import json
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.references import get_table_name
from .rp_analysis_run import MODELS_COLS, _ensure_table, _mois_entier
from .rp_regression import CLIMATE_CONSTANTE, CLIMATE_TYPES, normaliser_mois


@swagger_auto_schema(
    method='post',
    operation_summary="Choisir les variables explicatives d'un compteur (par compteur ou global par fluide)",
    operation_description=(
        "Un modèle manuel porte le choix du modèle et la saison de chauffe du "
        "compteur. Cinq modèles : `dju`, `djf`, `dju_djf`, et, sans variable "
        "climatique, `constante` (la moyenne de tous les mois de référence, un "
        "paramètre — c'est le modèle natif) ou `profil_mensuel` (une moyenne "
        "par mois civil, douze paramètres : il capte une saisonnalité non "
        "thermique réelle, mais ajusté sur une seule année de référence il "
        "recopie cette année et son R² vaut 1 sans rien expliquer — d'où un "
        "choix explicite). `none` est l'ancien nom de `profil_mensuel`, encore "
        "accepté en lecture. Les coefficients sont mesurés sur les années de "
        "référence au prochain lancement de l'analyse, et un corps qui en "
        "porte est refusé."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'meter_id', 'fluid_type', 'climate_type'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'meter_id': openapi.Schema(type=openapi.TYPE_INTEGER,
                                       description='ID du compteur, ou 0 pour un modèle global (tous les compteurs du même fluide)'),
            'fluid_type': openapi.Schema(type=openapi.TYPE_STRING,
                                         description='Type de fluide (obligatoire pour retrouver le compteur si meter_id=0)'),
            'climate_type': openapi.Schema(
                type=openapi.TYPE_STRING,
                description='constante | profil_mensuel | dju | djf | dju_djf '
                            '(none = ancien nom de profil_mensuel, accepté)'),
            'heating_months': openapi.Schema(
                type=openapi.TYPE_ARRAY, items=openapi.Schema(type=openapi.TYPE_INTEGER),
                description=(
                    "Mois de chauffe, 1 à 12 — par exemple [10,11,12,1,2,3,4]. Hors "
                    "de ces mois, les relevés n'ajustent pas la régression et la "
                    "consommation théorique vaut zéro. Liste vide ou douze mois : "
                    "aucune restriction, le modèle vaut toute l'année."
                ),
            ),
        },
    ),
    responses={200: openapi.Response('ok')},
    tags=['Performances Réelles'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def rp_analysis_model_save(request):
    body = request.data
    group_id = body.get('group_id')
    meter_id = body.get('meter_id')
    fluid_type = body.get('fluid_type', '')
    climate_type = body.get('climate_type') or CLIMATE_CONSTANTE
    heating_months_brut = body.get('heating_months') or []

    if not group_id or meter_id is None or not fluid_type:
        return JsonResponse({'error': 'MISSING_PARAMS'}, status=status.HTTP_400_BAD_REQUEST)
    if climate_type not in CLIMATE_TYPES:
        return JsonResponse({'error': 'INVALID_CLIMATE_TYPE', 'attendu': list(CLIMATE_TYPES)},
                            status=status.HTTP_400_BAD_REQUEST)

    # La saison de chauffe : une liste de mois, ou rien. `normaliser_mois` rend
    # () aussi bien pour « les douze » que pour « illisible » — on recompte
    # donc les mois valides pour refuser le second sans refuser le premier.
    if not isinstance(heating_months_brut, (list, tuple)):
        return JsonResponse({'error': 'INVALID_HEATING_MONTHS',
                             'detail': 'heating_months doit être une liste de mois (1 à 12).'},
                            status=status.HTTP_400_BAD_REQUEST)
    heating_months = normaliser_mois(heating_months_brut)
    if heating_months_brut and not heating_months:
        valides = {n for n in (_mois_entier(v) for v in heating_months_brut) if n is not None}
        if len(valides) != 12:
            return JsonResponse({'error': 'INVALID_HEATING_MONTHS',
                                 'detail': 'heating_months doit être une liste de mois (1 à 12).'},
                                status=status.HTTP_400_BAD_REQUEST)

    # Un modèle manuel choisit les VARIABLES, jamais les coefficients : une
    # pente saisie à la main a l'apparence d'une mesure sans en être une, et
    # plus rien ensuite ne dit d'où elle vient. Refuser plutôt qu'ignorer en
    # silence — une valeur que l'utilisateur a tapée et qui disparaît sans un
    # mot est pire qu'un refus.
    coefficients = [c for c in ('slope', 'slope_djf', 'intercept', 'r2', 'cv_rmse', 'nmbe',
                                'monthly_baseline')
                    if body.get(c) is not None]
    if coefficients:
        return JsonResponse({
            'error': 'COEFFICIENTS_NON_ACCEPTES',
            'detail': "Un modèle manuel ne porte que climate_type. Les coefficients sont "
                      "mesurés sur les années de référence au prochain lancement de l'analyse.",
            'champs': coefficients,
        }, status=status.HTTP_400_BAD_REQUEST)

    try:
        group_id = int(group_id)
        meter_id = int(meter_id)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'INVALID_IDS'}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    if not A.group(group_id):
        return JsonResponse({'error': 'ACCESS_DENIED'}, status=status.HTTP_403_FORBIDDEN)
    # Enregistrement d'un modèle d'analyse : écriture, rôle CONTRIBUTEUR.
    if not A.contributeur():
        return JsonResponse({'error': "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)

    is_global = (meter_id == 0)

    # Resolve bat_id from meters table for specific meters
    bat_id = 0
    meter_ref = ''
    if not is_global:
        meters_table = get_table_name(group_id=group_id, table_type='meters')
        bdd_meters = database(meters_table)
        try:
            rows = bdd_meters.get_rows_where([['id', '=', meter_id]])
            if rows:
                bat_id = rows[0].get('bat_id', 0)
                meter_ref = rows[0].get('meter_ref', '') or ''
        except Exception:
            pass

    models_table = get_table_name(group_id=group_id, table_type='analysis_models')
    bdd_models = database(models_table)

    # Même garde que la vue d'analyse. Sur une table héritée dont toutes les
    # colonnes sont nées TEXT (backend/KNOWN_ISSUES.md), la recherche du modèle
    # existant plus bas échoue sur « operator does not exist: text = integer ».
    # Elle était avalée, et chaque enregistrement INSÉRAIT un modèle manuel de
    # plus au lieu de mettre à jour le sien : un clic de plus sur « Modifier le
    # modèle », un doublon de plus, et c'est l'ordre des lignes qui décidait
    # ensuite lequel s'applique.
    _, echecs = _ensure_table(bdd_models, MODELS_COLS)
    if echecs:
        return JsonResponse({
            'error': 'SCHEMA_TYPES_NON_REPARES',
            'detail': "Des colonnes créées en TEXT n'ont pas pu reprendre leur type déclaré : "
                      "une valeur non convertible y subsiste. Conversion à faire à la main.",
            'models': {'table': models_table, 'colonnes': echecs},
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    now_str = datetime.datetime.now().isoformat()
    model_data = {
        'meter_id': meter_id,
        'meter_ref': meter_ref,
        'fluid_type': fluid_type,
        'bat_id': bat_id,
        'climate_type': climate_type,
        'climate_meter_ids': '[]',
        'ref_years': '[]',
        'ref_months': '{}',
        # La seule donnée de calcul que porte une consigne manuelle : elle ne
        # se mesure pas, elle se décide — un chauffage au bois allumé d'octobre
        # à avril, cela se sait, cela ne se régresse pas.
        'heating_months': json.dumps(list(heating_months)),
        # Laissés vides, et c'est le propos : la ligne manuelle est une
        # consigne, pas un résultat. L'analyse mesure les coefficients sur les
        # années de référence et les écrit dans SA ligne, is_manual à faux.
        'slope': None,
        'slope_djf': None,
        'intercept': None,
        'r2': None,
        'cv_rmse': None,
        'nmbe': None,
        'monthly_baseline': None,
        'is_manual': True,
        'is_global': is_global,
        'created_at': now_str,
    }

    # Find existing manual model for this meter (or global)
    try:
        if is_global:
            existing = bdd_models.get_rows_where([
                ['meter_id', '=', 0],
                ['fluid_type', '=', fluid_type],
                ['is_manual', '=', True],
            ])
        else:
            existing = bdd_models.get_rows_where([
                ['meter_id', '=', meter_id],
                ['is_manual', '=', True],
            ])
    except Exception as e:
        # Une recherche en échec ne doit pas finir en INSERT : ce serait un
        # doublon de plus, et l'utilisateur croirait avoir modifié son modèle.
        return JsonResponse({'error': 'MODEL_LOOKUP_FAILED', 'detail': str(e)},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    if existing:
        # Le plus ancien fait foi : des doublons ont pu s'accumuler avant le
        # correctif ci-dessus, et c'est le même que lit rp_analysis_run.
        model_id = min(existing, key=lambda r: r['id'])['id']
        bdd_models.update_row(model_id, model_data)
    else:
        model_id = bdd_models.add_row(model_data)

    return JsonResponse({'ok': True, 'model_id': model_id, 'heating_months': list(heating_months)})
