from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.references import get_table_name
from .rp_analysis_run import MODELS_COLS, _ensure_table


@swagger_auto_schema(
    method='post',
    operation_summary="Supprime un modèle manuel (compteur ou global par fluide) : retour au choix automatique",
    operation_description=(
        "Supprime la consigne manuelle d'un compteur (`meter_id` > 0) ou la consigne globale d'un fluide "
        "(`meter_id` = 0, `fluid_type` requis). Les modèles automatiques et leurs résultats ne sont pas "
        "touchés : le prochain lancement de l'analyse rechoisit les variables par corrélation. "
        "Écriture, rôle CONTRIBUTEUR."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'meter_id'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'meter_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du compteur, ou 0 pour le modèle global'),
            'fluid_type': openapi.Schema(type=openapi.TYPE_STRING, description='Requis quand meter_id = 0'),
        },
    ),
    responses={200: openapi.Response('ok')},
    tags=['Performances Réelles'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def rp_analysis_model_delete(request):
    body = request.data
    fluid_type = body.get('fluid_type', '') or ''
    try:
        group_id = int(body.get('group_id'))
        meter_id = int(body.get('meter_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'MISSING_OR_INVALID_IDS'}, status=status.HTTP_400_BAD_REQUEST)
    if meter_id == 0 and not fluid_type:
        return JsonResponse({'error': 'MISSING_FLUID_TYPE'}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    if not A.group(group_id):
        return JsonResponse({'error': 'ACCESS_DENIED'}, status=status.HTTP_403_FORBIDDEN)
    if not A.contributeur():
        return JsonResponse({'error': "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)

    bdd_models = database(get_table_name(group_id=group_id, table_type='analysis_models'))
    if not bdd_models.check().exist():
        return JsonResponse({'ok': True, 'deleted': 0})
    # Même garde que l'enregistrement : sur une table née en TEXT, `is_manual =
    # true` lèverait « operator does not exist » et rien ne serait supprimé.
    _, echecs = _ensure_table(bdd_models, MODELS_COLS)
    if echecs:
        return JsonResponse({'error': 'SCHEMA_TYPES_NON_REPARES', 'colonnes': echecs},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    conditions = [['is_manual', '=', True], ['meter_id', '=', meter_id]] if meter_id else \
                 [['is_manual', '=', True], ['is_global', '=', True], ['fluid_type', '=', fluid_type]]
    # Le modèle global se cherche par `is_global` et son fluide, comme le lit
    # rp_analysis_run : c'est la même ligne qui s'applique et qui part.
    try:
        cibles = bdd_models.get_rows_where(conditions)
    except Exception as e:
        return JsonResponse({'error': 'MODEL_LOOKUP_FAILED', 'detail': str(e)},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    # Tous les doublons partent : un seul survivant redeviendrait LA consigne.
    for row in cibles:
        bdd_models.delete_row(row['id'])
    return JsonResponse({'ok': True, 'deleted': len(cibles), 'model_ids': [r['id'] for r in cibles]})
