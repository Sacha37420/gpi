import json

from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi

from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ...Utils.access_key_decorator import accept_access_key, get_bat_id_from_key
from . import value_resolution

post_group_id_param = openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe du bâtiment')
post_bat_id_param = openapi.Schema(type=openapi.TYPE_STRING, description='id du bâtiment')
post_param_names_param = openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING), description='Liste des noms de paramètres recherchés')
post_prioritize_indicators_param = openapi.Schema(type=openapi.TYPE_BOOLEAN, description='Si True, priorise les indicators sur les inputs (par défaut: False)', default=False)
post_kind_id_param = openapi.Schema(
    type=openapi.TYPE_INTEGER,
    description="Facultatif. Avec lui, la valeur de repli de la méthode est "
                "nommée (elle se lit dans la formule de consolidation, pas en "
                "base) ; sans lui, la nature reste déduite des seules tables."
)

def _tableau_aligne(description):
    """Un tableau de la réponse, aligné index par index sur `param_names`."""
    return openapi.Schema(
        type=openapi.TYPE_ARRAY,
        items=openapi.Items(type=openapi.TYPE_STRING),
        description=description,
    )


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        properties={
            'group_id': post_group_id_param,
            'bat_id': post_bat_id_param,
            'param_names': post_param_names_param,
            'prioritize_indicators': post_prioritize_indicators_param,
            'kind_id': post_kind_id_param,
        },
        required=['group_id', 'bat_id', 'param_names']
    ),
    responses={
        200: openapi.Response(
            description="Valeurs des paramètres, et d'où chacune vient. Tous "
                        "les tableaux sont alignés sur `param_names`.",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'values': _tableau_aligne(
                        "La valeur telle que la priorité demandée la désigne. "
                        "Chaîne vide, jamais null, pour un paramètre absent."),
                    'sources': _tableau_aligne(
                        "inputs, indicators, defaults, transversal ou "
                        "not_found : de quelle table la valeur a été lue."),
                    'valeur_retenue': _tableau_aligne(
                        "Ce que le calcul a vu — qui n'est pas toujours "
                        "`values` : une consolidation peut avoir substitué ou "
                        "traduit la saisie."),
                    'valeur_saisie': _tableau_aligne(
                        "Ce que le parc a déclaré, avant consolidation."),
                    'valeur_repli': _tableau_aligne(
                        "Ce que la méthode substitue au silence du parc, quand "
                        "cette valeur se nomme. null si le repli est lui-même "
                        "calculé, ou si kind_id n'a pas été fourni."),
                    'retenue_de': _tableau_aligne(
                        "saisie, repli, reecriture, indicateur, transversal ou "
                        "aucune."),
                    'repli_ecarte': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_BOOLEAN),
                        description="Un repli existait et n'a pas servi : la "
                                    "saisie a repris la main."),
                    'reecriture': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_OBJECT),
                        description="{de, vers, declaree} quand la méthode a "
                                    "traduit la saisie avant de calculer."),
                    'absence': _tableau_aligne(
                        "rien_saisi, rien, rien_apres_repli — ou null. Un vide "
                        "typographique est interdit : ces trois mots ne disent "
                        "pas la même chose."),
                    'provenance': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_OBJECT),
                        description="null = origine **inconnue**, et non "
                                    "« saisie à la main »."),
                    'masquage': _tableau_aligne(
                        "visible, lecture_seule ou cache, selon l'origine de "
                        "la valeur et le réglage du groupe. Un champ vide est "
                        "toujours visible."),
                    'transversal': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_OBJECT),
                        description="Présent seulement si au moins une colonne "
                                    "réservée est demandée."),
                    'warning': openapi.Schema(type=openapi.TYPE_STRING),
                }
            )
        ),
        400: openapi.Response(
            description="Erreur dans la requête",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT,
                                  properties={'error': openapi.Schema(type=openapi.TYPE_STRING)})
        ),
        401: openapi.Response(
            description="Utilisateur non autorisé",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT,
                                  properties={'error': openapi.Schema(type=openapi.TYPE_STRING)})
        ),
    },
    tags=['Values']
)
@api_view(['POST'])
@accept_access_key
def get_values_post(request):
    """Les valeurs d'un bâtiment, et d'où chacune vient.

    La résolution elle-même vit dans `value_resolution` : cette vue n'est plus
    qu'une porte d'entrée. L'écran de dérivation des formules passe par la
    même fonction, et c'est voulu — une référence interrogée depuis deux
    écrans doit rendre la même nature.
    """
    try:
        data = json.loads(request.body.decode('utf-8'))
    except Exception:
        return JsonResponse({'error': 'INVALID_JSON'}, status=status.HTTP_400_BAD_REQUEST)

    kind_id = data.get('kind_id')
    if hasattr(request, 'api_key_info'):
        key = request.api_key_info
        group_id = int(key['group_id'])
        bat_id = get_bat_id_from_key(key)
        if bat_id is None:
            return JsonResponse({'error': 'BATIMENT_NOT_FOUND'}, status=status.HTTP_404_NOT_FOUND)
        param_names = data.get('param_names')
        prioritize_indicators = data.get('prioritize_indicators', False)
        if not param_names:
            return JsonResponse({'error': 'MISSING_PARAMETERS'}, status=status.HTTP_400_BAD_REQUEST)
        param_names = [simplify(x.strip()) for x in param_names if x and isinstance(x, str)]
    else:
        A = autorization(request.user.get("email"))
        group_id = data.get('group_id')
        bat_id = data.get('bat_id')
        param_names = data.get('param_names')
        prioritize_indicators = data.get('prioritize_indicators', False)
        if not group_id or not bat_id or not param_names:
            return JsonResponse({'error': 'MISSING_PARAMETERS'}, status=status.HTTP_400_BAD_REQUEST)
        param_names = [simplify(x.strip()) for x in param_names if x and isinstance(x, str)]
        group_id = int(group_id)
        if not A.group(group_id):
            return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    group = database("usergroup").get_rows_from_attr("id", group_id)
    if not group or "tablename" not in group[0]:
        return JsonResponse({'error': 'GROUPE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)

    resultat = value_resolution.resoudre(
        group[0], bat_id, param_names,
        prioritize_indicators=prioritize_indicators,
        kind_id=kind_id,
    )
    reponse = value_resolution.en_reponse_valuegetrow(
        resultat, param_names, prioritize_indicators)
    return JsonResponse(reponse, status=status.HTTP_200_OK)
