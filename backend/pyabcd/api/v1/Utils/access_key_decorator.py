from functools import wraps
from django.http import JsonResponse
from .autorized import AccessKeyAuth


def accept_access_key(view_func):
    """
    Permet à une vue d'être accessible via JWT ou via clé d'API.
    Si authentifié par JWT → passe directement.
    Si clé d'API valide → injecte request.api_key_info et passe.
    Sinon → 401.
    """
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        user = getattr(request, 'user', None)
        # L'utilisateur JWT Keycloak est un dict avec les claims (email, sub…)
        # mais sans 'is_authenticated' — on vérifie la présence de l'email
        email = None
        if user is not None:
            if hasattr(user, 'get'):
                email = user.get('email')
            else:
                email = getattr(user, 'email', None)
        if email:
            return view_func(request, *args, **kwargs)

        access_key = request.GET.get('access_key')
        if not access_key and hasattr(request, 'data'):
            access_key = request.data.get('access_key')

        if not access_key:
            return JsonResponse({'error': 'NOT_AUTHENTICATED'}, status=401)

        ip = request.META.get('REMOTE_ADDR', '')
        success, data, status_code = AccessKeyAuth.authenticate(access_key, ip)
        if not success:
            return JsonResponse({'error': data}, status=status_code)

        request.api_key_info = data
        return view_func(request, *args, **kwargs)

    return wrapper


def get_bat_id_from_key(key_info, potential=False):
    """
    Retourne l'identifiant interne (int) du bâtiment associé à la clé,
    en cherchant le triplet exact dans la table {groupe}inputs.

    potential=True cherche l'enregistrement potentiel du même bâtiment, dont
    les trois identifiants portent le suffixe « _POT ».

    La requête est faite directement sur la table, et non via
    Bats.getIdsWhere, pour deux raisons :
    - getIdsWhere compare les noms de colonnes tels quels : il faut lui donner
      les noms simplifiés (« idsite »), et une condition dont le nom n'est pas
      reconnu est ignorée sans erreur — l'appel rend alors TOUS les bâtiments
      du groupe, et son premier élément n'est pas celui de la clé ;
    - getIdsWhere retire un enregistrement _POT dès que son jumeau réel est
      dans le résultat, ce qui rendrait le potentiel introuvable.
    C'est le seul chemin que lecture (valuebuildingvalues) et écriture
    (valueset) publiques doivent emprunter pour désigner le même enregistrement.
    """
    from ..Database.BDD import database
    from .Text import simplify
    suffixe = "_POT" if potential else ""
    try:
        DB_group = database("usergroup")
        group = DB_group.get_rows_from_attr("id", int(key_info['group_id']))
        if not group or "tablename" not in group[0]:
            return None
        group_basename = group[0]["tablename"]
        DB_inputs = database(f"{group_basename}inputs")
        rows = DB_inputs.get_rows_where([
            [simplify("id_site"), "=", f"{key_info['id_site']}{suffixe}"],
            [simplify("id_batiment"), "=", f"{key_info['id_batiment']}{suffixe}"],
            [simplify("id_section"), "=", f"{key_info['id_section']}{suffixe}"],
        ])
        return rows[0]['id'] if rows else None
    except Exception:
        return None
