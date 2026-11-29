from django.http import JsonResponse
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.Text import simplify
from ...Utils.autorized import AccessKeyAuth
from ...Utils.access_key_decorator import get_bat_id_from_key
from ...batiments.batiments import Bats


access_key_param = openapi.Parameter(
    name='access_key',
    in_=openapi.IN_QUERY,
    description='Clé d\'accès API',
    type=openapi.TYPE_STRING,
    required=True
)

param_names_param = openapi.Parameter(
    name='param_names',
    in_=openapi.IN_QUERY,
    description='Noms des paramètres à récupérer (séparés par des virgules). Si omis, toutes les colonnes du bâtiment sont retournées, sous leur nom simplifié.',
    type=openapi.TYPE_STRING,
    required=False
)

prioritize_indicators_param = openapi.Parameter(
    name='prioritize_indicators',
    in_=openapi.IN_QUERY,
    description='Si true, priorise les indicators sur les inputs (mode indicatorfirst). Par défaut: false (mode basic)',
    type=openapi.TYPE_BOOLEAN,
    required=False,
    default=False
)

reponses = {
    200: openapi.Response(
        description="Valeurs du bâtiment récupérées avec succès (réelles et potentielles si disponibles)",
        schema=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                'real_values': openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    description='Dictionnaire paramètre -> valeur réelle',
                    additional_properties=openapi.Schema(type=openapi.TYPE_STRING)
                ),
                'potential_values': openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    description='Dictionnaire paramètre -> valeur potentielle (null si non disponible)',
                    additional_properties=openapi.Schema(type=openapi.TYPE_STRING)
                ),
                'has_potential': openapi.Schema(
                    type=openapi.TYPE_BOOLEAN,
                    description='Indique si le bâtiment possède des valeurs potentielles'
                )
            }
        )
    ),
    400: openapi.Response(
        description="Erreur dans la requête",
        schema=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
        )
    ),
    401: openapi.Response(
        description="Clé d'accès invalide ou expirée",
        schema=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
        )
    ),
    404: openapi.Response(
        description="Aucun enregistrement ne porte le triplet de la clé dans ce groupe",
        schema=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
        )
    ),
    429: openapi.Response(
        description="Trop de tentatives - Rate limit dépassé",
        schema=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
        )
    )
}


def _lire_parametres(request):
    """Lit (access_key, param_names, prioritize_indicators) en GET ou en POST.

    En POST, la liste des noms voyage dans le corps JSON : un formulaire qui
    demande toutes les colonnes d'un groupe multi-méthodes envoie plusieurs
    centaines de noms accentués, et leur encodage dans l'URL dépasse la taille
    de ligne de requête que gunicorn accepte (4094 octets par défaut). Le GET
    est conservé pour les intégrations qui ne demandent que quelques noms.
    """
    if request.method == 'POST':
        corps = request.data if hasattr(request, 'data') else {}
        if not hasattr(corps, 'get'):
            corps = {}
        access_key = request.GET.get('access_key') or corps.get('access_key')
        brut = corps.get('param_names')
        if isinstance(brut, str):
            brut = brut.split(',')
        param_names = [str(x).strip() for x in brut if str(x).strip()] if brut else None
        prio = corps.get('prioritize_indicators', False)
        prioritize = prio if isinstance(prio, bool) else str(prio).lower() == 'true'
    else:
        access_key = request.GET.get('access_key')
        brut = request.GET.get('param_names')
        param_names = [x.strip() for x in brut.split(',') if x.strip()] if brut else None
        prioritize = request.GET.get('prioritize_indicators', 'false').lower() == 'true'
    return access_key, param_names, prioritize


def _valeurs(bats, record_id, names_original, names_simplified):
    """Valeurs d'un enregistrement, rendues sous les noms demandés, '' pour un NULL."""
    valeurs = bats.getValueForId(record_id, names_simplified)
    if names_original:
        return {
            original: (valeurs.get(simplifie) if valeurs.get(simplifie) is not None else '')
            for original, simplifie in zip(names_original, names_simplified)
        }
    return {k: (v if v is not None else '') for k, v in valeurs.items()}


@swagger_auto_schema(
    method='get',
    manual_parameters=[access_key_param, param_names_param, prioritize_indicators_param],
    responses=reponses,
    tags=['Public API']
)
@swagger_auto_schema(
    method='post',
    manual_parameters=[access_key_param],
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        properties={
            'access_key': openapi.Schema(type=openapi.TYPE_STRING, description="Clé d'accès, si elle n'est pas passée en query"),
            'param_names': openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(type=openapi.TYPE_STRING),
                description='Noms des paramètres à récupérer. Si omis, toutes les colonnes du bâtiment sont retournées, sous leur nom simplifié.'
            ),
            'prioritize_indicators': openapi.Schema(
                type=openapi.TYPE_BOOLEAN,
                default=False,
                description='Si true, priorise les indicators sur les inputs (mode indicatorfirst)'
            )
        }
    ),
    responses=reponses,
    tags=['Public API']
)
@api_view(['GET', 'POST'])
@authentication_classes([])  # Pas d'authentification JWT
@permission_classes([])      # Pas de permissions requises
def get_building_values_public(request):
    """
    Récupère les valeurs du bâtiment identifié par la clé d'accès, ainsi que
    celles de son enregistrement potentiel (triplet suffixé _POT) s'il existe.

    L'enregistrement est désigné par get_bat_id_from_key, le même chemin que
    l'écriture publique (valueset) : lecture et écriture portent ainsi sur la
    même ligne.
    """
    try:
        access_key, param_names_original, prioritize_indicators = _lire_parametres(request)

        if not access_key:
            return JsonResponse(
                {'error': 'MISSING_ACCESS_KEY'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Authentification avec rate limiting
        ip_address = request.META.get('REMOTE_ADDR')
        success, data, http_status = AccessKeyAuth.authenticate(access_key, ip_address)

        if not success:
            return JsonResponse(
                {'error': data},
                status=http_status
            )

        key_info = data
        group_id = key_info.get('group_id')

        DB_group = database("usergroup")
        group = DB_group.get_rows_from_attr("id", group_id)

        if not group or "tablename" not in group[0]:
            return JsonResponse(
                {'error': 'GROUPE_INCONNU'},
                status=status.HTTP_400_BAD_REQUEST
            )

        group_basename = group[0]["tablename"]

        real_id = get_bat_id_from_key(key_info)
        if real_id is None:
            return JsonResponse(
                {'error': 'BATIMENT_NON_TROUVE'},
                status=status.HTTP_404_NOT_FOUND
            )

        bats = Bats(group_basename, prioritize_indicators=prioritize_indicators)

        if param_names_original:
            param_names_simplified = [simplify(x) for x in param_names_original]
        else:
            # Sans liste : toutes les colonnes connues du bâtiment, sous leur
            # nom simplifié (getValueForId ne rend rien pour une liste vide).
            param_names_simplified = list(bats.inputsnames) + [
                n for n in bats.indicatorsnames if n not in bats.inputsnames
            ]

        real_values = _valeurs(bats, real_id, param_names_original, param_names_simplified)

        potential_values = None
        has_potential = False
        pot_id = get_bat_id_from_key(key_info, potential=True)
        if pot_id is not None:
            potential_values = _valeurs(bats, pot_id, param_names_original, param_names_simplified)
            has_potential = True

        return JsonResponse(
            {
                'real_values': real_values,
                'potential_values': potential_values,
                'has_potential': has_potential
            },
            status=status.HTTP_200_OK
        )

    except Exception as e:
        import traceback
        print(f"Erreur get_building_values_public: {traceback.format_exc()}")
        return JsonResponse(
            {'error': f'INTERNAL_ERROR: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
