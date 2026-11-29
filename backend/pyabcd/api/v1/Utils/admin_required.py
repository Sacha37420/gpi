from functools import wraps
from django.http import JsonResponse

from .autorized import autorization, current_email


def admin_required(view_func):
    """Refuse la vue à qui ne porte pas le rôle ADMIN.

    Le contrôle passe par ``autorization.admin()``, seule source de vérité de
    la notion d'admin côté backend : masquer un bouton côté frontend ne protège
    rien, c'est ici que l'accès se refuse.

    Les deux refus ne portent pas le même code, et l'écart est voulu : **401**
    quand aucun email n'est exploitable (personne n'est authentifié, se
    connecter peut changer la réponse), **403** quand l'utilisateur est bien
    identifié mais n'a pas le rôle (se reconnecter n'y changera rien). Plusieurs
    endpoints plus anciens répondent 401 dans les deux cas ; on ne reprend pas
    cette confusion ici, et le frontend traite les deux codes.
    """
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        email = current_email(request)
        if not email:
            return JsonResponse({'error': 'Authentification requise'}, status=401)
        if not autorization(email).admin():
            return JsonResponse(
                {'error': 'Accès refusé : droits administrateur requis'},
                status=403,
            )
        return view_func(request, *args, **kwargs)

    return wrapper
