"""
Modifier les DJU/DJF mensuels d'un bâtiment depuis le tableau d'analyse.

Le tableau montre des sommes mensuelles ; les relevés sont journaliers (module
météo) ou à la maille du fichier importé. Porter un mois à la valeur saisie,
c'est appliquer le même facteur à chacun de ses relevés — répartition
uniforme s'ils valaient tous zéro (`rp_meteo.repartir_total`). Les relevés
sont MODIFIÉS, jamais créés : un mois sans relevé est refusé et nommé.

Les compteurs touchés sont ceux que l'analyse utilise pour ce bâtiment
(`rp_meteo.compteurs_climat`) : si la série vient d'une station de site
partagée, la modification vaut pour tous les bâtiments qui la partagent, et la
réponse le dit (`shared`).
"""
from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.references import get_table_name
from .rp_analysis_run import _enrich_meters, _inputs_by_id
from .rp_meteo import bornes_du_mois, compteurs_climat, repartir_total


@swagger_auto_schema(
    method='post',
    operation_summary="Modifie les DJU/DJF mensuels d'un bâtiment (relevés existants mis à l'échelle)",
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'bat_id', 'year'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'bat_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'year': openapi.Schema(type=openapi.TYPE_INTEGER),
            'dju': openapi.Schema(type=openapi.TYPE_OBJECT, description='{"1": 412.5, "2": …} — mois modifiés seulement'),
            'djf': openapi.Schema(type=openapi.TYPE_OBJECT, description='idem'),
        },
    ),
    responses={200: openapi.Response('ok')},
    tags=['Performances Réelles'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def rp_climate_monthly_set(request):
    body = request.data
    try:
        group_id = int(body.get('group_id'))
        bat_id = int(body.get('bat_id'))
        year = int(body.get('year'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'MISSING_OR_INVALID_PARAMS'}, status=status.HTTP_400_BAD_REQUEST)

    demandes = []
    for mt in ('dju', 'djf'):
        for mois, valeur in (body.get(mt) or {}).items():
            try:
                mois_i = int(mois)
                valeur_f = float(valeur)
            except (TypeError, ValueError):
                return JsonResponse({'error': 'VALEUR_INVALIDE', 'detail': f"{mt} mois {mois!r} : {valeur!r}"},
                                    status=status.HTTP_400_BAD_REQUEST)
            if not 1 <= mois_i <= 12:
                return JsonResponse({'error': 'MOIS_INVALIDE', 'detail': mois}, status=status.HTTP_400_BAD_REQUEST)
            demandes.append((mt, mois_i, valeur_f))
    if not demandes:
        return JsonResponse({'error': 'RIEN_A_MODIFIER'}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    if not A.group(group_id):
        return JsonResponse({'error': 'ACCESS_DENIED'}, status=status.HTTP_403_FORBIDDEN)
    if not A.contributeur():
        return JsonResponse({'error': "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)

    bdd_meters = database(get_table_name(group_id=group_id, table_type='meters'))
    bdd_inputs = database(get_table_name(group_id=group_id, table_type='inputs'))
    bdd_readings = database(get_table_name(group_id=group_id, table_type='readings'))
    if not bdd_meters.check().exist() or not bdd_readings.check().exist():
        return JsonResponse({'error': 'NO_DATA'}, status=status.HTTP_400_BAD_REQUEST)

    inputs = _inputs_by_id(bdd_inputs)
    site = (inputs.get(bat_id) or {}).get('id_site', '') or ''
    meters = _enrich_meters(bdd_meters.get_all_rows(), inputs)
    ids_par_type = {
        mt: compteurs_climat(bat_id, site, [m for m in meters if m['meter_type'] == mt])
        for mt in ('dju', 'djf')
    }

    tbl = f"{bdd_readings.table_scheme}.{bdd_readings.table_name}"
    updated, refused = [], []
    for mt, mois, cible in demandes:
        ids = ids_par_type[mt]
        if not ids:
            refused.append({'type': mt, 'month': mois, 'reason': f"aucun compteur {mt.upper()} pour ce bâtiment"})
            continue
        debut, fin = bornes_du_mois(year, mois)
        ph = ', '.join(['%s'] * len(ids))
        rows = bdd_readings.executeall(
            f"SELECT id, value FROM {tbl} WHERE meter_id IN ({ph}) AND dt >= %s AND dt <= %s ORDER BY id",
            list(ids) + [debut, fin],
        )
        try:
            nouvelles = repartir_total([r[1] or 0.0 for r in rows], cible)
        except ValueError as exc:
            refused.append({'type': mt, 'month': mois, 'reason': str(exc)})
            continue
        # Une seule instruction pour tout le mois : les relevés ne sont jamais
        # laissés à moitié mis à l'échelle.
        valeurs = ', '.join(['(%s, %s)'] * len(rows))
        params = [p for (rid, _), v in zip(rows, nouvelles) for p in (rid, float(v))]
        bdd_readings.execute(
            f"UPDATE {tbl} AS t SET value = v.val FROM (VALUES {valeurs}) AS v(id, val) WHERE t.id = v.id",
            params,
        )
        updated.append({'type': mt, 'month': mois, 'readings_updated': len(rows),
                        'previous_total': round(sum(float(r[1] or 0.0) for r in rows), 3),
                        'new_total': round(cible, 3), 'meter_ids': ids,
                        'shared': any(m['meter_id'] in ids and m['bat_id'] != bat_id for m in meters)})

    return JsonResponse({'ok': True, 'bat_id': bat_id, 'year': year, 'updated': updated, 'refused': refused})
