"""Orchestration du parc (lot 9) — lecture : configuration, inputs, études, dernier passage."""
import json

from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.db import DatabaseError, transaction
from django.http import JsonResponse
from .....models import ThermalParcConfig, ThermalParcRun, ThermalResult, ThermalStudy
from .....thermal_balance import parc, sites
from .....thermal_balance.services import ServiceError
from ._access import module_refusal


@swagger_auto_schema(
    method='get',
    operation_summary="Orchestration du parc d'un groupe : configuration, inputs, études, dernier passage",
    operation_description=(
        "Lecture seule, rôle ADMIN (tout le module) et membre du groupe. Rend la configuration enregistrée (ou null), "
        "les inputs du groupe exploitables par le mappage (discrets ou non, avec leurs valeurs à choix), "
        "l'état des études du groupe avec leurs indicateurs clés, et le dernier passage du pipeline. "
        "Avec `combos` (tableau JSON d'inputs de règle : {col, thresholds?, default?}), rend aussi les "
        "combinaisons réellement présentes dans le parc pour ces inputs — valeurs discrètes telles "
        "quelles, numériques classés par les seuils, défauts d'input substitués aux valeurs manquantes "
        "(D14 étendue) — jamais le produit cartésien."
    ),
    manual_parameters=[
        openapi.Parameter('group_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
        openapi.Parameter('combos', openapi.IN_QUERY, type=openapi.TYPE_STRING, required=False,
                          description="Tableau JSON d'inputs de règle ({col, thresholds?, default?})"),
    ],
    responses={200: openapi.Response("Configuration, inputs, études et dernier passage")},
    tags=['Bilan thermique'],
)
@api_view(['GET'])
def tb_parc_get(request):
    try:
        group_id = int(request.GET.get('group_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'group_id requis (entier)'}, status=status.HTTP_400_BAD_REQUEST)

    refusal = module_refusal(request, group_id)
    if refusal is not None:
        return refusal

    combos_raw = request.GET.get('combos') or ''
    try:
        combos_specs = json.loads(combos_raw) if combos_raw else []
        if not isinstance(combos_specs, list):
            raise ValueError
    except ValueError:
        return JsonResponse({'error': "combos : tableau JSON d'inputs de règle attendu."},
                            status=status.HTTP_400_BAD_REQUEST)
    try:
        # Point de sauvegarde : une lecture en échec ne doit pas laisser avortée
        # la transaction que `CurrentUserMiddleware` ouvre autour de la requête.
        with transaction.atomic():
            inputs = parc.input_columns(group_id)
            listing = sites.list_buildings(group_id)
            available = {c['col']: c for c in inputs}
            specs = [parc._validate_input_spec("combos", entry, available) for entry in combos_specs]
            combos, combos_truncated = (parc.distinct_combos(group_id, specs)
                                        if specs else ([], False))
    except sites.GroupNotFound as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_404_NOT_FOUND)
    except (sites.InputsUnavailable, ServiceError) as exc:
        return JsonResponse({'error': str(exc)}, status=status.HTTP_409_CONFLICT)
    except DatabaseError as exc:
        return JsonResponse({'error': f"Lecture de la table d'inputs impossible : {exc}"},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    config = ThermalParcConfig.objects.filter(group_id=group_id).first()
    studies = {
        (s.id_site, s.id_batiment): s
        for s in ThermalStudy.objects.filter(group_id=group_id)
    }
    results = {
        r['study_id']: r
        for r in ThermalResult.objects.filter(study__group_id=group_id)
        .values('study_id', 'indicators', 'stale', 'computed_at')
    }
    buildings = []
    for site in listing['sites']:
        for b in site['buildings']:
            study = studies.get((site['id_site'], b['id_batiment']))
            result = results.get(study.pk) if study else None
            indicators = (result['indicators'] or {}) if result else {}
            buildings.append({
                'id_site': site['id_site'],
                'id_batiment': b['id_batiment'],
                'rows': b['rows'],
                'warnings': b['warnings'],
                'study_id': study.pk if study else None,
                'needs_review': study.needs_review if study else False,
                'result': ({
                    'stale': result['stale'],
                    'computed_at': result['computed_at'].isoformat() if result['computed_at'] else None,
                    'heating_kwh_m2': indicators.get('heating_kwh_m2'),
                    'cooling_kwh_m2': indicators.get('cooling_kwh_m2'),
                    'heating_kwh': indicators.get('heating_kwh'),
                    'cooling_kwh': indicators.get('cooling_kwh'),
                    't_air_max_b_c': indicators.get('t_air_max_b_c'),
                } if result else None),
            })

    last_run = ThermalParcRun.objects.filter(group_id=group_id).first()
    return JsonResponse({
        'ok': True,
        'group_id': group_id,
        # Toujours vrai pour qui passe le contrôle : conservé pour le frontend.
        'can_write': True,
        'config': ({'mapping': config.mapping, 'weather': config.weather, 'defaults': config.defaults,
                    'updated_at': config.updated_at.isoformat()} if config else None),
        'inputs': inputs,
        'targets': list(parc.MAPPABLE_TARGETS),
        'buildings': buildings,
        'rows_without_key': listing['rows_without_key'],
        'combos': combos,
        'combos_truncated': combos_truncated,
        'run': parc.describe_run(last_run),
    }, status=status.HTTP_200_OK)
