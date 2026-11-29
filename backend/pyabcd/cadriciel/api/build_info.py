from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

# À actualiser manuellement à chaque modification du code backend (déploiement,
# hotfix...). Permet de vérifier depuis l'extérieur (sans accès aux logs/DB de
# l'environnement) quelle version du code tourne réellement sur un déploiement
# donné — utile pour confirmer qu'un correctif poussé est bien celui qui répond.
LAST_API_BUILD_TIME = "2026-09-08T17:40:35+02:00"


@api_view(['GET'])
@permission_classes([AllowAny])
def get_last_api_build_time(request):
    return Response({'last_api_build_time': LAST_API_BUILD_TIME})
