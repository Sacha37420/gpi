from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework import status
from django.http import JsonResponse
from .....models import ThermalBuilding
from .....thermal_balance import building_config, services, settings_store
from ._access import study_for_request


@swagger_auto_schema(
    method='get',
    operation_summary="Bâtiment étudié d'une étude : paramètres saisis, enveloppe configurée, compte rendu",
    operation_description=(
        "Lecture seule, rôle ADMIN (tout le module) et membre du groupe. `validated` est faux tant qu'aucun bâtiment "
        "n'a été validé à l'étape Environnement (ou depuis une régénération, qui garde les paramètres "
        "saisis). `envelope` est l'enveloppe configurée, ou l'enveloppe de base tant qu'aucune "
        "configuration n'est appliquée (`envelope_is_base`)."
    ),
    manual_parameters=[
        openapi.Parameter('study_id', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
    ],
    responses={200: openapi.Response('Le bâtiment et les bornes de saisie')},
    tags=['Bilan thermique'],
)
@api_view(['GET'])
def tb_building_get(request):
    study, error = study_for_request(request, request.GET.get('study_id'))
    if error:
        return error
    # Sans l'ombrage, que le calcul enregistre (lot 6, ~1,7 Mo) et que la page n'affiche pas.
    building = ThermalBuilding.objects.defer('sun_visibility').filter(study=study).first()
    return JsonResponse({
        'ok': True,
        'study_id': study.pk,
        'building': services.describe_building_config(building),
        'bounds': bounds(),
    }, status=status.HTTP_200_OK)


def bounds():
    """Bornes de saisie, pour que la page les affiche telles que le serveur les applique."""
    bc = building_config
    return {
        'glazing_pct_max': bc.GLAZING_PCT_MAX,
        # Taux au-delà duquel les baies sont posées en trame (façade rideau)
        # et non plus par fenêtres types : la page l'annonce, parce que le
        # dessin des façades change de nature à ce seuil.
        'glazing_pct_trame': bc.GLAZING_PCT_TRAME,
        'vent_rate_max_vol_h': bc.VENT_RATE_MAX_VOL_H,
        'vent_flow_max_m3h': bc.VENT_FLOW_MAX_M3H,
        'heat_recovery_max': bc.HEAT_RECOVERY_MAX,
        'c_vol_min': bc.C_VOL_MIN,
        'c_vol_max': bc.C_VOL_MAX,
        'gains_max_w_m2': bc.GAINS_MAX_W_M2,
        'window_w_m': bc.op.WINDOW_W_M,
        'window_h_m': bc.op.WINDOW_H_M,
        'storey_m': bc.op.STOREY_M,
        # Lot 8 : surcharges par façade et maille maximale.
        'alpha_ext_min': bc.ALPHA_EXT_MIN,
        'alpha_ext_max': bc.ALPHA_EXT_MAX,
        'max_edge_min_m': bc.MAX_EDGE_MIN_M,
        'max_edge_max_m': bc.MAX_EDGE_MAX_M,
        # Lot 13 (D26) : maille des vitrages et appendices.
        'max_edge_glazing_min_m': bc.MAX_EDGE_GLAZING_MIN_M,
        # Lot 10 : le plafond est un réglage d'administration, pour tous.
        'max_triangles': settings_store.max_triangles(),
        # Lot 11 : le sol — catalogue fermé (D19), couplages et bornes.
        'soil_types': [{'id': key, 'label': soil['label'], 'lam': soil['lam']}
                       for key, soil in bc.SOIL_TYPES.items()],
        'ground_couplings': list(bc.GROUND_COUPLINGS),
        'crawl_height_min_m': bc.CRAWL_HEIGHT_MIN_M,
        'crawl_height_max_m': bc.CRAWL_HEIGHT_MAX_M,
        'crawl_vent_max_vol_h': bc.CRAWL_VENT_MAX_VOL_H,
        'buried_max_m': bc.BURIED_MAX_M,
        # Lot 14 : disposition explicite des fenêtres (D29).
        'layout_max_rows': bc.op.LAYOUT_MAX_ROWS,
        'layout_max_windows': bc.op.LAYOUT_MAX_WINDOWS,
        'window_dim_min_m': bc.op.WINDOW_DIM_MIN_M,
        'window_w_max_m': bc.op.WINDOW_W_MAX_M,
        'window_h_max_m': bc.op.WINDOW_H_MAX_M,
        'edge_margin_m': bc.op.EDGE_MARGIN_M,
        'window_gap_m': bc.op.WINDOW_GAP_M,
    }
