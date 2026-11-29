import json

from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi

from ...Database.BDD import database
from ...Utils.basic_extraction import Groups
from ...Utils.access_key_decorator import accept_access_key
from ...statistiques import seuils as sl
from ._colonnes import repartir


# ── Helpers ───────────────────────────────────────────────────────────────────

#: Le découpage historique des cinq catégories : 1,5 / 2,5 / 3,5, le plus petit
#: étant le meilleur. Il était écrit en dur dans le SQL ci-dessous ; il est
#: maintenant **nommé**, et c'est le même objet que lit `/v1/parcinstantane`
#: quand une méthode ne déclare pas ses seuils. Cet endpoint continue de
#: l'appliquer à tous les paramètres, sans régression : l'instantané est le
#: chemin qui honore les seuils réels de chaque indicateur.
BORNES_DE_NOTE = sl.bornes(None, sl.SENS_DIRECT)


def _empty_stats(count: int = 0, avec_categories: bool = True) -> dict:
    vide = {
        "min": 0, "max": 0, "mean": 0, "median": 0, "q1": 0, "q3": 0,
        "count": count, "valid_count": 0, "null_count": count,
    }
    vide["categories"] = {
        "incomplets": 0, "tres_bons": 0, "bons": 0,
        "mauvais": 0, "tres_mauvais": 0
    } if avec_categories else None
    return vide


def _clauses_categories(col: str, bornes) -> tuple:
    """`(fragments SQL, paramètres)` — un COUNT par catégorie, du meilleur au pire.

    Les bornes viennent de `statistiques.seuils.bornes()`, qui décide seul de
    l'ordre et du sens. `-1` est exclu de toutes : c'est « incomplet », compté à
    part, et il tomberait sinon dans la meilleure catégorie d'un indicateur
    direct — le plus petit y étant le meilleur.
    """
    fragments, params = [], []
    for bas, haut in bornes:
        morceaux = [f'"{col}" IS NOT NULL', f'"{col}" <> -1']
        if bas is not None:
            morceaux.append(f'"{col}" > %s')
            params.append(float(bas))
        if haut is not None:
            morceaux.append(f'"{col}" <= %s')
            params.append(float(haut))
        fragments.append("COUNT(CASE WHEN " + " AND ".join(morceaux) + " THEN 1 END)")
    return fragments, params


def _query_param_stats(db: database, col: str, bat_ids: list, bornes=BORNES_DE_NOTE) -> dict:
    """
    Calcule les statistiques d'un paramètre pour une liste de bâtiments
    via une seule requête SQL (agrégats PostgreSQL).

    Le nom de colonne est validé avant appel (présence dans get_columns()),
    puis entouré de guillemets doubles pour PostgreSQL.

    `bornes` : les quatre intervalles des catégories, du meilleur au pire, tels
    que `statistiques.seuils.bornes()` les rend. `None` → **aucune catégorie**
    n'est comptée et `categories` vaut `null` : c'est le cas d'une grandeur
    physique dont la méthode ne déclare pas de seuils, où quatre comptes dont un
    vaut tout le parc auraient tout l'air d'être justes.
    """
    if not bat_ids:
        return _empty_stats(0, bornes is not None)

    if bornes is None:
        fragments, params_categories = [], []
    else:
        fragments, params_categories = _clauses_categories(col, bornes)
    colonnes_categories = ("," + ",\n            ".join(fragments)) if fragments else ""

    sql = f"""
        SELECT
            COUNT(CASE WHEN "{col}" IS NOT NULL THEN 1 END),
            COUNT(CASE WHEN "{col}" IS NOT NULL AND "{col}" <> -1 THEN 1 END),
            COUNT(CASE WHEN "{col}" = -1 THEN 1 END),
            MIN(CASE WHEN "{col}" IS NOT NULL AND "{col}" <> -1 THEN "{col}" END),
            MAX(CASE WHEN "{col}" IS NOT NULL AND "{col}" <> -1 THEN "{col}" END),
            AVG(CASE WHEN "{col}" IS NOT NULL AND "{col}" <> -1 THEN "{col}" END),
            PERCENTILE_CONT(0.5)  WITHIN GROUP (ORDER BY "{col}") FILTER (WHERE "{col}" IS NOT NULL AND "{col}" <> -1),
            PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY "{col}") FILTER (WHERE "{col}" IS NOT NULL AND "{col}" <> -1),
            PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY "{col}") FILTER (WHERE "{col}" IS NOT NULL AND "{col}" <> -1)
            {colonnes_categories}
        FROM {db.table_scheme}.{db.table_name}
        WHERE id = ANY(%s)
    """
    row = db.executeone(sql, params_categories + [bat_ids])
    if row is None:
        return _empty_stats(0, bornes is not None)

    (total, valid, incomplets,
     min_v, max_v, mean_v,
     median_v, q1_v, q3_v) = row[:9]

    total = int(total or 0)
    valid = int(valid or 0)

    stats = {
        "min":         float(min_v)    if min_v    is not None else 0,
        "max":         float(max_v)    if max_v    is not None else 0,
        "mean":        float(mean_v)   if mean_v   is not None else 0,
        "median":      float(median_v) if median_v is not None else 0,
        "q1":          float(q1_v)     if q1_v     is not None else 0,
        "q3":          float(q3_v)     if q3_v     is not None else 0,
        "count":       total,
        "valid_count": valid,
        "null_count":  total - valid,
    }
    if bornes is None:
        stats["categories"] = None
        return stats

    comptes = [int(v or 0) for v in row[9:13]]
    stats["categories"] = dict(
        zip(sl.CLES_CATEGORIES, comptes), incomplets=int(incomplets or 0)
    )
    return stats


def _stats_for_population(
    db_ind: database, db_inp: database,
    params_ind: list, params_inp: list,
    bat_ids: list,
    bornes_par_colonne: dict | None = None,
) -> dict:
    """Les statistiques de chaque paramètre pour une population.

    `bornes_par_colonne` : les bornes à appliquer colonne par colonne, pour
    l'instantané de parc. Absent, toutes les colonnes reçoivent l'échelle de
    note — le comportement de cet endpoint depuis l'origine.
    """
    def bornes_de(colonne):
        if bornes_par_colonne is None:
            return BORNES_DE_NOTE
        return bornes_par_colonne.get(colonne, BORNES_DE_NOTE)

    result = {}
    for p in params_ind:
        result[p] = _query_param_stats(db_ind, p, bat_ids, bornes_de(p))
    for p in params_inp:
        result[p] = _query_param_stats(db_inp, p, bat_ids, bornes_de(p))
    return result


# ── Endpoint ──────────────────────────────────────────────────────────────────

@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'parameters'],
        properties={
            'group_id': openapi.Schema(
                type=openapi.TYPE_INTEGER,
                description='ID du groupe'
            ),
            'parameters': openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(type=openapi.TYPE_STRING),
                description=("Noms des colonnes numériques : les indicateurs calculés, et les "
                             "colonnes RÉSERVÉES du parc que les modules métier y projettent "
                             "(« BT … », « PR … »). Une colonne libre d'inputs n'est pas admise.")
            ),
            'filtre_principal': openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(type=openapi.TYPE_OBJECT),
                description='Filtre principal (mots-clés) — optionnel'
            ),
            'filtre_secondaire': openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(type=openapi.TYPE_OBJECT),
                description='Filtre secondaire (plages numériques, appliqué avec filtre_principal) — optionnel'
            ),
        }
    ),
    responses={
        200: openapi.Response(
            description='Statistiques calculées pour les 3 populations',
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'statistics': openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        description=(
                            'Clés = noms de paramètres. Valeur = '
                            '{ no_filter, principal_filter, secondary_filter } '
                            'chacun contenant min/max/mean/median/q1/q3/count/'
                            'valid_count/null_count/categories'
                        )
                    ),
                    'counts': openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        properties={
                            'no_filter':        openapi.Schema(type=openapi.TYPE_INTEGER),
                            'principal_filter': openapi.Schema(type=openapi.TYPE_INTEGER, nullable=True),
                            'secondary_filter': openapi.Schema(type=openapi.TYPE_INTEGER, nullable=True),
                        }
                    ),
                }
            )
        ),
        400: openapi.Response(description='Paramètre invalide ou manquant'),
        401: openapi.Response(description='Utilisateur non autorisé'),
        500: openapi.Response(description='Erreur serveur'),
    },
    tags=['Statistics']
)
@api_view(['POST'])
@accept_access_key
def get_stats_data(request):
    """
    Calcule les statistiques descriptives de paramètres numériques pour un groupe,
    en retournant simultanément les 3 populations (parc entier, filtre principal,
    filtre principal + secondaire).

    Chaque paramètre donne : min, max, mean, median, q1, q3, count, valid_count,
    null_count, categories (incomplets / tres_bons / bons / mauvais / tres_mauvais).

    Les calculs sont délégués entièrement à PostgreSQL via des agrégats
    (PERCENTILE_CONT, COUNT CASE) sur les tables {groupe}indicators / {groupe}inputs.
    """
    try:
        body = json.loads(request.body.decode('utf-8'))
    except Exception:
        return JsonResponse({'error': 'INVALID_JSON'}, status=status.HTTP_400_BAD_REQUEST)

    group_id   = body.get('group_id')
    parameters = body.get('parameters', [])
    filtre_p   = body.get('filtre_principal', [])
    filtre_s   = body.get('filtre_secondaire', [])
    with_pot   = bool(body.get('with_pot', False))
    pot_only   = bool(body.get('pot_only', False))

    if hasattr(request, 'api_key_info'):
        group_id = int(request.api_key_info['group_id'])
    else:
        if not group_id:
            return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            group_id = int(group_id)
        except (ValueError, TypeError):
            return JsonResponse({'error': 'INVALID_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
        grp = Groups(group_id)
        if not grp.autorize(request.user.get('email')):
            return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    if not parameters or not isinstance(parameters, list):
        return JsonResponse({'error': 'MISSING_PARAMETERS'}, status=status.HTTP_400_BAD_REQUEST)

    grp = Groups(group_id)
    prefix = grp.tablePrefix
    if isinstance(prefix, dict):
        return JsonResponse({'error': 'GROUPE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)

    db_ind = database(f"{prefix}indicators")
    db_inp = database(f"{prefix}inputs")

    # Validation : `indicators` d'abord, puis les colonnes RÉSERVÉES d'`inputs`,
    # celles que les modules métier y projettent (besoins, degrés-heures,
    # température intérieure maximale…). Voir `_colonnes.py` pour la raison de
    # cette frontière et pour ce qu'elle n'ouvre pas.
    cols_ind = set(db_ind.get_columns()) if db_ind.check().exist() else set()
    cols_inp = set(db_inp.get_columns()) if db_inp.check().exist() else set()
    params_ind, params_inp, ignores = repartir(parameters, cols_ind, cols_inp)

    if not params_ind and not params_inp:
        return JsonResponse({'error': 'NO_VALID_PARAMETERS'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        # Population 1 — parc entier (sans filtre)
        ids_all = grp.get_bats_id(offset=0, limit=-1, mainFilter=[], subFilter=[], with_pot=with_pot, pot_only=pot_only)

        # Population 2 — filtre principal seul
        ids_principal = None
        if filtre_p:
            ids_principal = grp.get_bats_id(offset=0, limit=-1, mainFilter=filtre_p, subFilter=[], with_pot=with_pot, pot_only=pot_only)

        # Population 3 — filtre principal + secondaire
        ids_secondary = None
        if filtre_p and filtre_s:
            ids_secondary = grp.get_bats_id(offset=0, limit=-1, mainFilter=filtre_p, subFilter=filtre_s, with_pot=with_pot, pot_only=pot_only)

        stats_all = _stats_for_population(db_ind, db_inp, params_ind, params_inp, ids_all)
        stats_p   = _stats_for_population(db_ind, db_inp, params_ind, params_inp, ids_principal) \
                    if ids_principal is not None else None
        stats_s   = _stats_for_population(db_ind, db_inp, params_ind, params_inp, ids_secondary) \
                    if ids_secondary is not None else None

        statistics: dict = {}
        for p in params_ind + params_inp:
            statistics[p] = {
                "no_filter":        stats_all.get(p, _empty_stats()),
                "principal_filter": stats_p.get(p, _empty_stats()) if stats_p is not None else None,
                "secondary_filter": stats_s.get(p, _empty_stats()) if stats_s is not None else None,
            }

        return JsonResponse({
            "statistics": statistics,
            "counts": {
                "no_filter":        len(ids_all),
                "principal_filter": len(ids_principal) if ids_principal is not None else None,
                "secondary_filter": len(ids_secondary) if ids_secondary is not None else None,
            },
            # Les paramètres trouvés nulle part, nommés plutôt que tus : sans
            # cette liste, une colonne mal orthographiée disparaît de la réponse
            # sans message.
            "ignores": ignores,
        }, status=status.HTTP_200_OK)

    except Exception as e:
        return JsonResponse(
            {'error': f'ERREUR_CALCUL: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
