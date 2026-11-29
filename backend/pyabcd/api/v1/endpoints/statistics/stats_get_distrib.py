import json

from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi

from ...Database.BDD import database
from ...Utils.basic_extraction import Groups
from ...Utils.access_key_decorator import accept_access_key
from ._colonnes import repartir


# ── Helpers ───────────────────────────────────────────────────────────────────

def _query_distribution(
    db: database, col: str,
    bat_ids_all: list, bat_ids_p: list | None, bat_ids_s: list | None,
    n_bins: int
) -> dict:
    """
    Calcule les bins d'histogramme pour un paramètre sur 3 populations.
    La plage (min/max) est déterminée depuis la population sans filtre.

    Le nom de colonne est validé avant appel (présence dans get_columns()),
    entouré de guillemets doubles dans la requête SQL.
    """
    if not bat_ids_all:
        return {"bins": [], "range": {"min": 0, "max": 0}}

    # Étape 1 — plage depuis la population complète
    range_sql = f"""
        SELECT
            MIN(CASE WHEN "{col}" IS NOT NULL AND "{col}" <> -1 THEN "{col}" END),
            MAX(CASE WHEN "{col}" IS NOT NULL AND "{col}" <> -1 THEN "{col}" END)
        FROM {db.table_scheme}.{db.table_name}
        WHERE id = ANY(%s)
    """
    range_row = db.executeone(range_sql, [bat_ids_all])
    if not range_row or range_row[0] is None:
        return {"bins": [], "range": {"min": 0, "max": 0}}

    min_val = float(range_row[0])
    max_val = float(range_row[1])

    if min_val >= max_val:
        max_val = min_val + 1.0

    # max + epsilon pour que la valeur maximale tombe dans le dernier bucket
    high = max_val + (max_val - min_val) * 1e-9 + 1e-10

    # Étape 2 — comptage par bucket via WIDTH_BUCKET
    def count_buckets(bat_ids: list) -> dict:
        if not bat_ids:
            return {}
        sql = f"""
            SELECT
                WIDTH_BUCKET(CAST("{col}" AS double precision), %s, %s, %s) AS bucket,
                COUNT(*) AS cnt
            FROM {db.table_scheme}.{db.table_name}
            WHERE id = ANY(%s)
              AND "{col}" IS NOT NULL
              AND CAST("{col}" AS double precision) <> -1
            GROUP BY bucket
            ORDER BY bucket
        """
        rows = db.executeall(sql, [min_val, high, n_bins, bat_ids])
        return {int(r[0]): int(r[1]) for r in rows if 1 <= int(r[0]) <= n_bins}

    counts_all = count_buckets(bat_ids_all)
    counts_p   = count_buckets(bat_ids_p) if bat_ids_p is not None else None
    counts_s   = count_buckets(bat_ids_s) if bat_ids_s is not None else None

    width = (max_val - min_val) / n_bins
    bins = [
        {
            "bin_start":        round(min_val + (i - 1) * width, 6),
            "bin_end":          round(min_val + i * width, 6),
            "no_filter":        counts_all.get(i, 0),
            "principal_filter": counts_p.get(i, 0) if counts_p is not None else None,
            "secondary_filter": counts_s.get(i, 0) if counts_s is not None else None,
        }
        for i in range(1, n_bins + 1)
    ]

    return {"bins": bins, "range": {"min": min_val, "max": max_val}}


# ── Endpoint ──────────────────────────────────────────────────────────────────

@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'parameters'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe'),
            'parameters': openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(type=openapi.TYPE_STRING),
                description=("Noms des colonnes numériques : les indicateurs calculés, et les "
                             "colonnes RÉSERVÉES du parc projetées par les modules métier "
                             "(« BT … », « PR … »).")
            ),
            'bins': openapi.Schema(
                type=openapi.TYPE_INTEGER,
                description='Nombre de bins (défaut 20, max 200)',
                default=20
            ),
            'filtre_principal': openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(type=openapi.TYPE_OBJECT),
                description='Filtre principal — optionnel'
            ),
            'filtre_secondaire': openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(type=openapi.TYPE_OBJECT),
                description='Filtre secondaire (appliqué avec filtre_principal) — optionnel'
            ),
        }
    ),
    responses={
        200: openapi.Response(
            description='Distributions en bins pour les 3 populations',
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'distributions': openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        description=(
                            'Clés = noms de paramètres. Valeur = '
                            '{ bins: [{bin_start, bin_end, no_filter, principal_filter, secondary_filter}], '
                            'range: {min, max} }'
                        )
                    ),
                    'counts': openapi.Schema(type=openapi.TYPE_OBJECT),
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
def get_distrib_data(request):
    """
    Calcule la distribution (histogramme en bins) de paramètres numériques
    pour un groupe, en retournant simultanément les comptes pour les 3 populations.

    La plage globale est déterminée par la population sans filtre.
    Toutes les populations partagent les mêmes bornes de bins pour permettre
    la comparaison visuelle sous forme d'histogramme empilé.
    """
    try:
        body = json.loads(request.body.decode('utf-8'))
    except Exception:
        return JsonResponse({'error': 'INVALID_JSON'}, status=status.HTTP_400_BAD_REQUEST)

    group_id   = body.get('group_id')
    parameters = body.get('parameters', [])
    n_bins     = body.get('bins', 20)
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
            return JsonResponse({'error': 'INVALID_PARAMETERS'}, status=status.HTTP_400_BAD_REQUEST)
        grp = Groups(group_id)
        if not grp.autorize(request.user.get('email')):
            return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)

    if not parameters or not isinstance(parameters, list):
        return JsonResponse({'error': 'MISSING_PARAMETERS'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        n_bins = max(2, min(int(n_bins), 200))
    except (ValueError, TypeError):
        return JsonResponse({'error': 'INVALID_PARAMETERS'}, status=status.HTTP_400_BAD_REQUEST)

    grp = Groups(group_id)
    prefix = grp.tablePrefix
    if isinstance(prefix, dict):
        return JsonResponse({'error': 'GROUPE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)

    db_ind = database(f"{prefix}indicators")
    db_inp = database(f"{prefix}inputs")

    # Même répartition que `stats_get_data` : `indicators`, puis les colonnes
    # réservées d'`inputs` que les modules métier projettent. Les deux endpoints
    # doivent accepter exactement les mêmes noms — une colonne qui a une
    # statistique et pas de distribution laisserait un graphique vide à côté
    # d'un tableau rempli, sur la même grandeur.
    cols_ind = set(db_ind.get_columns()) if db_ind.check().exist() else set()
    cols_inp = set(db_inp.get_columns()) if db_inp.check().exist() else set()
    params_ind, params_inp, ignores = repartir(parameters, cols_ind, cols_inp)

    if not params_ind and not params_inp:
        return JsonResponse({'error': 'NO_VALID_PARAMETERS'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        ids_all       = grp.get_bats_id(offset=0, limit=-1, mainFilter=[], subFilter=[], with_pot=with_pot, pot_only=pot_only)
        ids_principal = grp.get_bats_id(offset=0, limit=-1, mainFilter=filtre_p, subFilter=[], with_pot=with_pot, pot_only=pot_only) \
                        if filtre_p else None
        ids_secondary = grp.get_bats_id(offset=0, limit=-1, mainFilter=filtre_p, subFilter=filtre_s, with_pot=with_pot, pot_only=pot_only) \
                        if filtre_p and filtre_s else None

        distributions: dict = {}
        for p in params_ind:
            distributions[p] = _query_distribution(db_ind, p, ids_all, ids_principal, ids_secondary, n_bins)
        for p in params_inp:
            distributions[p] = _query_distribution(db_inp, p, ids_all, ids_principal, ids_secondary, n_bins)

        return JsonResponse({
            "distributions": distributions,
            "counts": {
                "no_filter":        len(ids_all),
                "principal_filter": len(ids_principal) if ids_principal is not None else None,
                "secondary_filter": len(ids_secondary) if ids_secondary is not None else None,
            },
            "ignores": ignores,
        }, status=status.HTTP_200_OK)

    except Exception as e:
        return JsonResponse(
            {'error': f'ERREUR_DISTRIB: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
