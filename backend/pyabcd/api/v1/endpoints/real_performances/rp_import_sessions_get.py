from rest_framework.decorators import api_view
from rest_framework import status
from django.http import JsonResponse
from ...Utils.autorized import autorization
from .rp_import_session_store import session_list


@api_view(["GET"])
def rp_import_sessions_get(request):
    group_id = request.query_params.get("group_id")
    if not group_id:
        return JsonResponse({"error": "group_id requis"}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    if not A.group(int(group_id)):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)

    sessions = session_list(request.user.get("email", ""), int(group_id))
    return JsonResponse({'ok': True, 'sessions': sessions})
