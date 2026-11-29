import logging

from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi

from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ...Excel import kind_analysis_cache
from ...Excel.formula_tree_builder import build_formula_tree
from ...Excel.excel_writter.formula_generator import FormulaGenerator


def _texte_excel_origine(calculation, kind_id):
    """Le texte Excel canonique régénéré depuis l'AST, ou `None`.

    C'est une quatrième vue, et elle est gratuite : le générateur de formules
    sait déjà reconstituer ce texte pour le ré-export. Elle clôt la question
    « la vue ment-elle ? » — on lit la formule et on compare — et ne coûte
    qu'un appel à du code écrit par ailleurs.

    Le générateur journalise un avertissement par référence qu'il ne sait pas
    remettre en adresse de classeur. Hors contexte d'export, c'est le cas
    normal et non une anomalie : on tait ce journal le temps de l'appel plutôt
    que d'inonder les logs à chaque ouverture d'écran.
    """
    journal = logging.getLogger(FormulaGenerator.__module__)
    precedent = journal.level
    journal.setLevel(logging.ERROR)
    try:
        texte = FormulaGenerator().convert_calculation_to_formula(calculation, kind_id)
    except Exception:
        return None
    finally:
        journal.setLevel(precedent)
    if not texte:
        return None
    return texte if texte.startswith('=') else f'={texte}'

kind_id_param = openapi.Parameter(
    name='kind_id',
    in_=openapi.IN_QUERY,
    description='ID du type de calcul (kind)',
    type=openapi.TYPE_INTEGER,
    required=True
)
indicator_id_param = openapi.Parameter(
    name='indicator_id',
    in_=openapi.IN_QUERY,
    description="ID de l'indicateur dont on veut la formule",
    type=openapi.TYPE_INTEGER,
    required=True
)


@swagger_auto_schema(
    method='get',
    manual_parameters=[kind_id_param],
    responses={
        200: openapi.Response(
            description="Liste des indicateurs du kind",
            schema=openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        'id': openapi.Schema(type=openapi.TYPE_INTEGER),
                        'excel_simple_name': openapi.Schema(type=openapi.TYPE_STRING),
                        'name': openapi.Schema(type=openapi.TYPE_STRING),
                    }
                )
            )
        ),
        400: openapi.Response(
            description="Paramètre manquant ou invalide",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT,
                                  properties={'error': openapi.Schema(type=openapi.TYPE_STRING)})
        ),
        401: openapi.Response(
            description="Utilisateur non autorisé",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT,
                                  properties={'error': openapi.Schema(type=openapi.TYPE_STRING)})
        ),
    },
    tags=['Calculs']
)
@api_view(['GET'])
def calculation_formula_list(request):
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    try:
        kind_id = int(request.GET.get('kind_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'Paramètre kind_id requis (entier)'}, status=status.HTTP_400_BAD_REQUEST)

    indicators = database("indicators").get_rows_from_attr("kind_id", kind_id)
    indicators = sorted(indicators, key=lambda x: x.get("id", 0))
    result = [
        {
            'id': row['id'],
            'excel_simple_name': row.get('excel_simple_name'),
            'name': row.get('name'),
        }
        for row in indicators
    ]
    return JsonResponse(result, safe=False, status=status.HTTP_200_OK)


@swagger_auto_schema(
    method='get',
    manual_parameters=[indicator_id_param, kind_id_param],
    responses={
        200: openapi.Response(
            description="Arbre JSON résolu de la formule de l'indicateur",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT)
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
        404: openapi.Response(
            description="Indicateur introuvable pour ce kind",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT,
                                  properties={'error': openapi.Schema(type=openapi.TYPE_STRING)})
        ),
    },
    tags=['Calculs']
)
@api_view(['GET'])
def calculation_formula_get(request):
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    try:
        indicator_id = int(request.GET.get('indicator_id'))
        kind_id = int(request.GET.get('kind_id'))
    except (TypeError, ValueError):
        return JsonResponse(
            {'error': 'Paramètres indicator_id et kind_id requis (entiers)'},
            status=status.HTTP_400_BAD_REQUEST
        )

    rows = database("indicators").get_rows_from_attr("id", indicator_id)
    if not rows or rows[0].get("kind_id") != kind_id:
        return JsonResponse(
            {'error': "INDICATOR_NOT_FOUND: indicateur introuvable pour ce kind"},
            status=status.HTTP_404_NOT_FOUND
        )
    indicator = rows[0]

    try:
        # L'arbre est par kind, donc stable d'un bâtiment à l'autre : il se
        # mémorise. Les valeurs, elles, sont par bâtiment et se demandent
        # séparément — c'est tout l'intérêt de les avoir séparées.
        tree = kind_analysis_cache.obtenir(
            kind_id, f"arbre:{indicator_id}",
            lambda: build_formula_tree(kind_id, indicator["excel_simple_name"],
                                       indicator.get("calculation")))
    except Exception as e:
        return JsonResponse(
            {'error': f'FORMULA_BUILD_ERROR: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

    return JsonResponse({
        'excel_simple_name': indicator["excel_simple_name"],
        'name': indicator.get('name'),
        'column': simplify(indicator['name']) if indicator.get('name') else None,
        # `root` reste le nœud racine, comme avant ; `defs`, `catalogs`,
        # `depth_limited`, `node_count` et `cycles` sont les ajouts du contrat
        # enrichi (cf. formula_tree_builder.build_formula_tree).
        'root': tree['root'],
        'defs': tree['defs'],
        'catalogs': tree['catalogs'],
        'depth_limited': tree['depth_limited'],
        'node_count': tree['node_count'],
        'cycles': tree['cycles'],
        'excel_formula': _texte_excel_origine(indicator.get("calculation"), kind_id),
    }, status=status.HTTP_200_OK)
