from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from ...Utils.autorized import autorization
from ...transversalite import projection
from ...transversalite.extraction import LectureImpossible


@swagger_auto_schema(
    method='post',
    operation_summary="Projette le Bilan thermique et les Performances réelles dans le parc",
    operation_description=(
        "Écriture, rôle CONTRIBUTEUR. Remplit les colonnes réservées (« BT … », « PR … ») de "
        "`{groupe}inputs` depuis les résultats d'étude et les degrés-heures mesurés, puis "
        "recalcule les seules lignes écrites pour les seuls kinds qui lisent un nom réservé. "
        "Sans `site`, tout le groupe ; avec, ce site seulement (la plus petite portée : les "
        "colonnes de site d'un bâtiment dépendent de ses voisins). Rejouer sur un parc inchangé "
        "n'écrit rien. Synchrone. 409 si le parc ne se lit pas : rien n'est alors écrit."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'site': openapi.Schema(type=openapi.TYPE_STRING, description="Id Site, optionnel"),
        },
    ),
    responses={200: openapi.Response("Le rapport : colonnes créées, lignes écrites, écrasements, recalcul")},
    tags=['Transversalité'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def transversalite_projeter(request):
    try:
        group_id = int(request.data.get('group_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    A = autorization(request.user.get("email"))
    if not A.group(group_id):
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)
    # Écrit dans le parc et recalcule : même droit que v1/calculationcalculate.
    if not A.contributeur():
        return JsonResponse({'error': "Accès refusé : rôle CONTRIBUTEUR requis"},
                            status=status.HTTP_403_FORBIDDEN)
    site = (request.data.get('site') or '').strip()
    try:
        rapport = projection.projeter(group_id, sites=[site] if site else None)
    except LectureImpossible as exc:
        return JsonResponse({'error': 'PARC_ILLISIBLE', 'message': str(exc)}, status=status.HTTP_409_CONFLICT)
    return JsonResponse({'ok': True, 'rapport': rapport}, status=status.HTTP_200_OK)
