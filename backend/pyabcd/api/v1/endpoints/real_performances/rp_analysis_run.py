from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
import datetime
import json
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.references import get_table_name
from ...transversalite.projection import projeter_sans_echec
from .rp_meteo import compteurs_climat
from .rp_regression import (
    CLIMATE_CONSTANTE,
    CLIMATE_TYPES,
    MOIS_TOUS,
    bivariate_regression,
    coefficient_determination,
    indices_qualite,
    linear_regression,
    modele_brut,
    mois_actif,
    nb_parametres,
    normaliser_mois,
    pearson,
    theorique,
    utilise_djf,
    utilise_dju,
    variables_pour_electricite,
)

HEATING_TYPES = {'gaz', 'fioul', 'bois', 'granules', 'reseau_chaleur', 'propane', 'charbon', 'autre'}
COOLING_TYPES = {'reseau_froid'}
ENERGY_TYPES = HEATING_TYPES | COOLING_TYPES | {'electricite'}

# Noms privés conservés : test_rp_analysis_run.py les exerce, et
# rp_quality_check.py porte une copie littérale de _pearson que ce test compare
# à celle-ci pour qu'une correction de l'une ne laisse pas l'autre diverger.
_pearson = pearson
_linear_regression = linear_regression

MODELS_COLS = {
    'meter_id': 'INTEGER',       # one model per physical meter
    'meter_ref': 'TEXT',
    'fluid_type': 'VARCHAR(50)',
    'bat_id': 'INTEGER',
    'climate_type': 'VARCHAR(10)',
    'climate_meter_ids': 'TEXT',
    'ref_years': 'TEXT',
    # Sélection mensuelle de la période de référence : {"2022": [1,2,3]}, et
    # seulement pour les années PARTIELLES — une année prise en entier n'y
    # figure pas, si bien qu'un '{}' dit « les années de référence entières »,
    # ce qu'étaient toutes les analyses d'avant.
    'ref_months': 'TEXT',
    # Mois de chauffe du compteur : [10,11,12,1,2,3,4] par exemple, ou [] pour
    # « toute l'année ». Hors de ces mois, les relevés n'ajustent pas la droite
    # et le théorique vaut zéro.
    'heating_months': 'TEXT',
    'slope': 'FLOAT8',           # coefficient de la 1re variable (DJU, ou DJF si seule)
    'slope_djf': 'FLOAT8',       # coefficient de la 2de, pour 'dju_djf' seulement
    'intercept': 'FLOAT8',
    'r2': 'FLOAT8',
    # Qualité d'ajustement au sens de l'ASHRAE G14, à laquelle renvoie
    # l'IPMVP. En POURCENTAGE, mesurée sur les mois de référence retenus.
    'cv_rmse': 'FLOAT8',
    'nmbe': 'FLOAT8',
    'monthly_baseline': 'TEXT',
    'is_manual': 'BOOLEAN',
    'is_global': 'BOOLEAN',
    'created_at': 'TIMESTAMP',
}
RESULTS_COLS = {
    'model_id': 'INTEGER',
    'meter_id': 'INTEGER',
    'work_year': 'INTEGER',
    'work_month': 'INTEGER',
    'bat_id': 'INTEGER',
    'actual_kwh': 'FLOAT8',
    'theoretical_kwh': 'FLOAT8',
    'gain_kwh': 'FLOAT8',
    'computed_at': 'TIMESTAMP',
}


# ---------------------------------------------------------------------------
# Pure math helpers
# ---------------------------------------------------------------------------

def _parse_dt(value):
    if isinstance(value, datetime.datetime):
        return value
    s = str(value)[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(s, fmt)
        except ValueError:
            pass
    raise ValueError(f"datetime non reconnu: {value!r}")


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

# MODELS_COLS/RESULTS_COLS portent des NOMS DE TYPE SQL, ce qu'attendent
# add_column(col, 'INTEGER') et upsert_multiple_rows(column_types=...) — deux
# des trois usages. Le troisième, create_table(), attend l'inverse : il déduit
# le type SQL du type PYTHON de la valeur (BDD_set.py:43-57) et ne lit jamais la
# chaîne 'INTEGER', qui est une str et produit donc une colonne TEXT. D'où cette
# correspondance, plutôt qu'un second dict à tenir en phase avec le premier.
_SAMPLE_BY_SQL_TYPE = {
    'INTEGER': 0,
    'BIGINT': 0,
    'FLOAT8': 0.0,
    'DOUBLE PRECISION': 0.0,
    'BOOLEAN': False,
    'TIMESTAMP': datetime.datetime(1970, 1, 1),
}


def _sample_value(sql_type):
    """Valeur dont le type Python fera naître la colonne au type déclaré.

    Tout ce qui n'est pas listé — TEXT, VARCHAR(50)... — est textuel, et une
    colonne TEXT le satisfait.
    """
    return _SAMPLE_BY_SQL_TYPE.get(str(sql_type).upper().strip(), '')


def _ensure_table(bdd, cols):
    """Crée la table aux types déclarés, ajoute les colonnes manquantes, et
    rend leur type aux colonnes qu'une version antérieure a créées en TEXT.

    La réparation n'est pas une précaution de style. Jusqu'ici cette fonction
    passait MODELS_COLS/RESULTS_COLS tels quels à create_table() : toutes les
    colonnes de analysis_models et analysis_results naissaient TEXT
    (backend/KNOWN_ISSUES.md). Sur ces tables-là, _purger_resultats_du_modele
    lève « operator does not exist: text = integer » dès le premier modèle
    enregistré, et les trois get_rows_where de la vue, enveloppés dans un
    try/except, rendaient silencieusement vide : un modèle manuel n'était
    jamais trouvé, un modèle automatique jamais réutilisé. Les tables déjà
    créées ne se répareraient autrement qu'à la main, aucun autre chemin ne
    touchant leur schéma.

    Retourne (converties, echecs) : colonnes réparées, et colonnes dont la
    conversion a échoué.
    """
    if not bdd.check().exist():
        bdd.create_table({col: _sample_value(col_type) for col, col_type in cols.items()})
        return [], []

    existing = set(bdd.get_columns())
    for col, col_type in cols.items():
        if col != 'id' and col not in existing:
            try:
                bdd.add_column(col, col_type)
            except Exception:
                pass
    return bdd.set().retype_text_columns_to(cols)


def _purger_resultats_du_modele(bdd_results, model_id):
    """Efface TOUS les résultats de ce modèle, avant que le passage les réécrive.

    Les années du passage comprises — elles sont réinsérées juste après — mais
    aussi, et c'est le propos, celles des passages précédents. La version
    antérieure bornait la suppression à `work_year IN (années du passage)` : un
    essai mené sur 2023 laissait ses douze lignes en base sous ce même modèle,
    et comme aucun autre endroit de l'application ne supprime de résultat,
    elles étaient relues, affichées et sommées dans le gain global à chaque
    passage suivant — avec le théorique des coefficients d'alors, pendant que
    la fiche du modèle montrait les nouveaux.
    """
    bdd_results.delete_rows_where([['model_id', '=', model_id]])


def _modeles_automatiques(bdd_models, meter_id):
    """`(modèles automatiques de ce compteur, lecture réussie)`.

    Les consignes manuelles sont écartées ici : ce sont des consignes, pas des
    calculs, et rien dans l'analyse ne les supprime.

    La lecture est rendue telle quelle, échec compris. Taire l'échec reviendrait
    à écrire un modèle neuf sans purger les périmés, et le compteur accumulerait
    une ligne de modèle de plus à chaque passage.
    """
    if not meter_id:
        return [], False
    try:
        rows = bdd_models.get_rows_where([['meter_id', '=', meter_id]])
    except Exception:
        return [], False
    return [r for r in rows if not r.get('is_manual')], True


def _purger_modeles_perimes(bdd_models, bdd_results, model_id, autos):
    """Efface les autres modèles automatiques du compteur, et leurs résultats.

    `autos` porte tous les modèles automatiques du compteur ; celui du passage
    (`model_id`) reste, les autres partent avec leurs lignes de résultats.

    La table en portait jusqu'ici un par jeu (type climatique, années de
    référence) — un de plus à chaque essai, puisque la recherche du modèle à
    réutiliser inclut ces deux clés. La vue n'en retient qu'un, le plus
    récemment calculé, mais tirait la liste des années de TOUS : un essai
    abandonné sur 2023 continuait d'ouvrir une colonne 2023.

    Rend `(nb_modeles_supprimes, erreurs)`. Les résultats partent AVANT la ligne
    de modèle : si la seconde suppression échoue, il reste un modèle sans
    résultats, que le passage suivant purgera — l'inverse laisserait des
    résultats orphelins que plus aucun modèle ne désigne.
    """
    nb = 0
    erreurs = []
    for ligne in autos:
        if ligne['id'] == model_id:
            continue
        try:
            bdd_results.delete_rows_where([['model_id', '=', ligne['id']]])
            bdd_models.delete_row(ligne['id'])
            nb += 1
        except Exception as e:
            erreurs.append(f"modèle {ligne['id']} ({e})")
    return nb, erreurs


def _inputs_by_id(bdd_inputs):
    """{id → ligne} de la table inputs, ou {} si la table est absente."""
    try:
        if not bdd_inputs.check().exist():
            return {}
        return {row['id']: row for row in bdd_inputs.get_all_rows()}
    except Exception:
        return {}


def _enrich_meters(raw_meters, inputs_by_id):
    """Traduit les lignes brutes de la table meters dans la forme de l'API.

    La table meters porte `id`, `bat_id`, `level`, `meter_type`, `meter_ref`,
    `is_exterior` (rp_import_process.py:88-91) : ni `meter_id`, ni `id_site`.
    Le site vit sur la table inputs, atteinte par `bat_id`. Les trois autres
    endpoints qui lisent les compteurs font déjà cette traduction
    (rp_meters_get.py:86-107, rp_quality_check.py:367-381,
    rp_degree_hours.py:248-254) ; celui-ci lisait les lignes brutes en
    attendant la forme de l'API, d'où deux défauts d'un seul tenant :
    `m['meter_id']` levait une KeyError dès qu'un compteur DJU existait, et
    `m.get('id_site', '')` rendait TOUJOURS la chaîne vide, ce qui rangeait
    tous les compteurs climatiques du groupe sous une seule clé — un bâtiment
    aurait été corrigé par les DJU de tous les sites confondus.
    """
    meters = []
    for m in raw_meters:
        bat = inputs_by_id.get(m.get('bat_id')) or {}
        meters.append({
            'meter_id':   m.get('id'),
            'bat_id':     m.get('bat_id'),
            'level':      m.get('level'),
            'meter_type': m.get('meter_type'),
            'meter_ref':  m.get('meter_ref', '') or '',
            'id_site':    bat.get('id_site', '') or '',
        })
    return meters


def _monthly_totals(bdd_readings, meter_id, years_set, dt_from, dt_to, cache):
    """Lazy-load and cache monthly aggregates for a single meter.

    Returns {(year, month): total_kwh}. Hits the DB only once per meter_id;
    subsequent calls for the same meter_id return the cached dict.
    """
    if meter_id in cache:
        return cache[meter_id]
    totals: dict = {}
    try:
        rows = bdd_readings.get_rows_where([
            ['meter_id', '=', meter_id],
            ['dt', '>=', dt_from],
            ['dt', '<=', dt_to],
        ])
        for r in rows:
            try:
                dt = _parse_dt(r['dt'])
                if dt.year not in years_set:
                    continue
                key = (dt.year, dt.month)
                totals[key] = totals.get(key, 0.0) + float(r['value'])
            except Exception:
                pass
    except Exception:
        pass
    cache[meter_id] = totals
    return totals


def _somme_mensuelle(bdd_readings, meter_ids, years_set, dt_from, dt_to, cache):
    """Somme mensuelle de plusieurs compteurs — la série climatique d'un site.

    Un site peut porter plusieurs sondes DJU ; le cache fait que les relire
    pour chaque bâtiment ne coûte qu'une lecture.
    """
    total: dict = {}
    for mid in meter_ids:
        for cle, val in _monthly_totals(bdd_readings, mid, years_set, dt_from, dt_to, cache).items():
            total[cle] = total.get(cle, 0.0) + val
    return total


def _liste_json(valeur):
    """Liste portée par une colonne TEXT — [] si la colonne est vide ou illisible."""
    if not valeur:
        return []
    if isinstance(valeur, (list, tuple)):
        return list(valeur)
    try:
        lue = json.loads(valeur)
    except Exception:
        return []
    return lue if isinstance(lue, list) else []


def _mois_de_reference(brut, ref_years):
    """{année → mois retenus} pour les seules années à sélection PARTIELLE.

    Le corps de la requête porte `ref_months` sous la forme
    `{"2022": [1,2,3]}`. Une année absente, ou dont les douze mois sont
    cochés, ne figure pas dans le résultat : elle est prise en entier, comme
    avant l'arrivée de cette sélection. Les années hors de `ref_years` sont
    ignorées — elles ne désignent aucune période.

    Rend `(mapping, erreur)`. L'erreur n'est pas nulle quand une année de
    référence se retrouve sans aucun mois : la demande est alors
    contradictoire — une période de référence vide —, et la deviner serait
    pire que la refuser.
    """
    if not brut:
        return {}, None
    if not isinstance(brut, dict):
        return {}, 'INVALID_REF_MONTHS'

    mapping = {}
    annees = set(ref_years)
    for cle, valeurs in brut.items():
        try:
            annee = int(cle)
        except (TypeError, ValueError):
            return {}, 'INVALID_REF_MONTHS'
        if annee not in annees:
            continue
        if not isinstance(valeurs, (list, tuple)):
            return {}, 'INVALID_REF_MONTHS'
        mois = normaliser_mois(valeurs)
        if mois:
            mapping[annee] = mois
            continue
        # normaliser_mois rend () aussi bien pour les douze mois que pour une
        # liste vide ou illisible : « aucune restriction » dans son monde, trois
        # demandes différentes ici. On recompte donc les mois valides.
        valides = {n for n in (_mois_entier(v) for v in valeurs) if n is not None}
        if len(valides) == 12:
            continue  # l'année entière : rien à restreindre
        return {}, ('EMPTY_REF_MONTHS' if not valeurs else 'INVALID_REF_MONTHS')
    return mapping, None


def _mois_entier(valeur):
    """Numéro de mois 1..12, ou None si la valeur n'en est pas un."""
    try:
        n = int(valeur)
    except (TypeError, ValueError):
        return None
    return n if 1 <= n <= 12 else None


def _correlation_ref(energy_monthly, climate_monthly, cles_ref):
    """Pearson conso/climat sur les mois de référence communs aux deux séries.

    `cles_ref` porte déjà la période retenue — années de référence, mois
    cochés, mois de chauffe —, si bien que la corrélation se mesure exactement
    sur ce qui ajustera la droite.

    None quand la série climatique manque au site, ou que moins de trois mois
    sont comparables : c'est une absence de mesure, pas une corrélation nulle,
    et les deux ne se traitent pas pareil.
    """
    cles = [k for k in cles_ref if k in climate_monthly]
    if len(cles) < 3:
        return None
    return pearson([energy_monthly[k] for k in cles], [climate_monthly[k] for k in cles])


def _climat_automatique(fluid_type, energy_monthly, dju_monthly, djf_monthly, cles_ref):
    """Variables climatiques retenues faute de consigne manuelle.

    Chauffage et refroidissement sont physiques : DJU pour l'un, DJF pour
    l'autre, dès que le site porte la série. L'électricité est le cas qui
    impose tout l'éventail — le même compteur porte le chauffage d'appoint, la
    climatisation et des usages insensibles au climat —, et c'est la
    corrélation mesurée sur les années de référence qui tranche.

    Faute de variable climatique, le choix automatique est la **constante**,
    jamais le profil mensuel. Les deux ont le même total annuel dès que les
    douze mois sont également représentés dans la période de référence ; ce qui
    les sépare, c'est qu'un profil mensuel pose douze paramètres pour affirmer
    une saisonnalité que rien n'a mesurée, et qu'il la pose en silence. Le
    profil reste atteignable, mais par une consigne manuelle — c'est-à-dire par
    une décision dont il reste une trace.
    """
    if fluid_type in HEATING_TYPES:
        return 'dju' if dju_monthly else CLIMATE_CONSTANTE
    if fluid_type in COOLING_TYPES:
        return 'djf' if djf_monthly else CLIMATE_CONSTANTE
    if fluid_type != 'electricite':
        return CLIMATE_CONSTANTE
    return variables_pour_electricite(
        _correlation_ref(energy_monthly, dju_monthly, cles_ref),
        _correlation_ref(energy_monthly, djf_monthly, cles_ref),
    )


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------

@swagger_auto_schema(
    method='post',
    operation_summary="Lancer l'analyse performance — régressions DJU/DJF et calcul des gains",
    operation_description=(
        "Le calcul est AUTORITAIRE pour chaque compteur qu'il retraverse : après son "
        "passage, ce compteur ne porte plus en base qu'un seul modèle automatique — "
        "celui qui vient d'être mesuré — et les résultats des seules années de travail "
        "demandées. Les modèles automatiques périmés, qu'un essai mené sur d'autres "
        "années de référence ou un autre type climatique avait laissés, sont supprimés "
        "avec leurs résultats (`models_purged`). Les consignes manuelles, elles, ne sont "
        "jamais touchées : ce sont des consignes, pas des calculs.\n\n"
        "Un compteur SAUTÉ — sans relevé sur la période, ou sans assez de mois de "
        "référence après recoupement avec sa saison de chauffe — n'est pas purgé : ses "
        "chiffres datent du passage précédent, et un avertissement le nomme. "
        "`annees_en_base` rend les années de travail présentes en base à la fin du "
        "passage, de quoi vérifier d'un coup d'œil qu'aucune année abandonnée ne subsiste."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'ref_years', 'work_years'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'ref_years': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Schema(type=openapi.TYPE_INTEGER)),
            'work_years': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Schema(type=openapi.TYPE_INTEGER)),
            'ref_months': openapi.Schema(
                type=openapi.TYPE_OBJECT,
                description=(
                    "Facultatif — affine la période de référence au mois près : "
                    '{"2022": [10,11,12,1]}. Une année absente de cet objet, ou dont '
                    'les douze mois sont donnés, est prise en entier. Une année de '
                    'référence sans aucun mois est refusée (EMPTY_REF_MONTHS).'
                ),
            ),
        },
    ),
    responses={200: openapi.Response('ok')},
)
@api_view(['POST'])
@parser_classes([JSONParser])
def rp_analysis_run(request):
    body = request.data
    group_id = body.get('group_id')
    ref_years = body.get('ref_years', [])
    work_years = body.get('work_years', [])
    ref_months_brut = body.get('ref_months') or {}

    if not group_id:
        return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    if not ref_years or not work_years:
        return JsonResponse({'error': 'MISSING_YEARS'}, status=status.HTTP_400_BAD_REQUEST)
    if set(ref_years) & set(work_years):
        return JsonResponse({'error': 'YEARS_OVERLAP'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        group_id = int(group_id)
        ref_years = sorted(int(y) for y in ref_years)
        work_years = sorted(int(y) for y in work_years)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'INVALID_YEARS'}, status=status.HTTP_400_BAD_REQUEST)

    ref_months_by_year, erreur_mois = _mois_de_reference(ref_months_brut, ref_years)
    if erreur_mois:
        return JsonResponse({
            'error': erreur_mois,
            'detail': ("La sélection mensuelle de la période de référence doit être "
                       'de la forme {"2022": [1,2,3]}, avec au moins un mois par '
                       'année de référence citée.'),
        }, status=status.HTTP_400_BAD_REQUEST)
    # Les mois retenus, année par année — l'ordre est celui des années, puis
    # des mois, et c'est lui que suivront toutes les régressions.
    ref_keys = [(y, mo) for y in ref_years for mo in ref_months_by_year.get(y, MOIS_TOUS)]
    ref_months_str = json.dumps({str(y): list(mo) for y, mo in sorted(ref_months_by_year.items())})

    if not autorization(request.user.get("email")).group(group_id):
        return JsonResponse({'error': 'ACCESS_DENIED'}, status=status.HTTP_403_FORBIDDEN)

    all_years = sorted(set(ref_years + work_years))
    all_years_set = set(all_years)

    # -----------------------------------------------------------------------
    # Load meters
    # -----------------------------------------------------------------------
    meters_table = get_table_name(group_id=group_id, table_type='meters')
    inputs_table = get_table_name(group_id=group_id, table_type='inputs')
    bdd_meters = database(meters_table)
    bdd_inputs = database(inputs_table)
    if not bdd_meters.check().exist():
        return JsonResponse({'error': 'NO_METERS_TABLE'}, status=status.HTTP_400_BAD_REQUEST)
    raw_meters = bdd_meters.get_all_rows()
    if not raw_meters:
        return JsonResponse({'error': 'NO_METERS'}, status=status.HTTP_400_BAD_REQUEST)
    all_meters = _enrich_meters(raw_meters, _inputs_by_id(bdd_inputs))

    energy_meters = [m for m in all_meters if m.get('meter_type') in ENERGY_TYPES]
    dju_meters    = [m for m in all_meters if m.get('meter_type') == 'dju']
    djf_meters    = [m for m in all_meters if m.get('meter_type') == 'djf']

    # Les compteurs climatiques d'un bâtiment se choisissent par
    # rp_meteo.compteurs_climat : les siens d'abord (ceux que le module météo
    # écrit sur sa ligne), sinon la station de son site, sinon tous ceux du
    # site — l'ancien regroupement par id_site. Même règle dans
    # rp_analysis_results_get et rp_climate_monthly_set, pour que le DJU
    # affiché, modifié et régressé soit le même.

    # -----------------------------------------------------------------------
    # Per-meter lazy loading — avoids loading the entire readings table.
    # monthly_cache: meter_id → {(year, month): total_kwh}, filled on demand.
    # Climate meters (DJU/DJF shared by many buildings at same site) benefit
    # most: they are loaded once and reused for every building at that site.
    # -----------------------------------------------------------------------
    readings_table = get_table_name(group_id=group_id, table_type='readings')
    bdd_readings = database(readings_table)
    if not bdd_readings.check().exist():
        return JsonResponse({'error': 'NO_READINGS_TABLE'}, status=status.HTTP_400_BAD_REQUEST)

    dt_from_load = f"{min(all_years)}-01-01 00:00:00"
    dt_to_load = f"{max(all_years)}-12-31 23:59:59"
    monthly_cache: dict = {}

    # -----------------------------------------------------------------------
    # Prepare DB tables (create or migrate new columns)
    # -----------------------------------------------------------------------
    models_table = get_table_name(group_id=group_id, table_type='analysis_models')
    results_table = get_table_name(group_id=group_id, table_type='analysis_results')
    bdd_models = database(models_table)
    bdd_results = database(results_table)
    retypees_models, echecs_models = _ensure_table(bdd_models, MODELS_COLS)
    retypees_results, echecs_results = _ensure_table(bdd_results, RESULTS_COLS)
    # Une colonne dont la conversion a échoué reste TEXT, et la suite s'y
    # briserait sur « operator does not exist: text = integer », message qui ne
    # dit ni quelle table ni quelle colonne. Autant s'arrêter en les nommant.
    if echecs_models or echecs_results:
        return JsonResponse({
            'error': 'SCHEMA_TYPES_NON_REPARES',
            'detail': "Des colonnes créées en TEXT n'ont pas pu reprendre leur type déclaré : "
                      "une valeur non convertible y subsiste. Conversion à faire à la main.",
            'models': {'table': models_table, 'colonnes': echecs_models},
            'results': {'table': results_table, 'colonnes': echecs_results},
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    next_result_id = (bdd_results.executeone(
        f"SELECT COALESCE(MAX(id), 0) FROM {bdd_results.table_scheme}.{bdd_results.table_name}"
    ) or [0])[0] + 1

    # Tout ce que le calcul a dû faire autrement que prévu, et que la vue
    # affiche après coup : un modèle ramené à une variable (BIVARIE_DEGENERE),
    # une consigne manuelle non relue, un compteur sauté faute de mois de
    # référence. Déclaré ici, avant la relecture des consignes globales, qui
    # peut déjà en produire un.
    avertissements: list = []

    # -----------------------------------------------------------------------
    # Load global manual models (meter_id=0 = applies to all meters of given fluid_type)
    # -----------------------------------------------------------------------
    global_manual: dict = {}  # fluid_type → model row
    try:
        for row in bdd_models.get_rows_where([['is_global', '=', True], ['is_manual', '=', True]]):
            # Le plus ancien fait foi, comme dans rp_analysis_model_save qui met
            # celui-là à jour : sans cela, des doublons hérités feraient dépendre
            # le modèle appliqué de l'ordre des lignes rendues par le SELECT.
            ancien = global_manual.get(row['fluid_type'])
            if ancien is None or row['id'] < ancien['id']:
                global_manual[row['fluid_type']] = row
    except Exception as e:
        # Taire cet échec revenait à dire « aucun modèle global » : tous les
        # compteurs sans consigne propre repartaient en choix automatique, et
        # l'utilisateur ne voyait qu'un calcul qui ignore sa consigne, sans
        # rien pour le lui expliquer.
        avertissements.append({
            'meter_id': None,
            'motif': 'CONSIGNES_GLOBALES_ILLISIBLES',
            'detail': f"Modèles manuels globaux non relus ({e}) : les compteurs sans "
                      f"consigne propre ont reçu le choix automatique des variables.",
        })

    # -----------------------------------------------------------------------
    # One model per energy meter (Option B — meter-level granularity)
    # -----------------------------------------------------------------------
    models_created = 0
    models_reused = 0
    models_purged = 0
    results_stored = 0
    buildings_analyzed: set = set()
    now_str = datetime.datetime.now().isoformat()
    ref_years_str = json.dumps(ref_years)

    for em in energy_meters:
        meter_id  = em['meter_id']
        bat_id    = em['bat_id']
        fluid_type = em['meter_type']
        meter_ref  = em.get('meter_ref', '') or ''
        site       = em.get('id_site', '')

        # ---- Monthly totals for this single meter ----
        energy_monthly = _monthly_totals(
            bdd_readings, meter_id, all_years_set, dt_from_load, dt_to_load, monthly_cache
        )
        if not energy_monthly:
            continue

        # ---- Manual override: specific meter > global by fluid_type ----
        # Une recherche en échec ne vaut PAS « pas de consigne » : le compteur
        # repartirait en choix automatique sans un mot, et c'est exactement ce
        # que l'utilisateur a sous les yeux — un modèle manuel enregistré, et
        # des chiffres qui l'ignorent, sans rien pour l'expliquer.
        override = None
        try:
            rows = bdd_models.get_rows_where([
                ['meter_id', '=', meter_id],
                ['is_manual', '=', True],
            ])
            if rows:
                override = min(rows, key=lambda r: r['id'])  # cf. global_manual
        except Exception as e:
            avertissements.append({
                'meter_id': meter_id,
                'motif': 'CONSIGNE_ILLISIBLE',
                'detail': f"Consigne manuelle de ce compteur non relue ({e}) : variables "
                          f"choisies par corrélation pour ce passage.",
            })
        if override is None:
            override = global_manual.get(fluid_type)

        # ---- Séries climatiques du site, DJU et DJF séparées ----
        # Séparées parce qu'un modèle peut désormais porter les deux à la fois :
        # les additionner, comme le faisait la version à une variable, rendrait
        # la régression bivariée impossible.
        dju_ids = compteurs_climat(bat_id, site, dju_meters)
        djf_ids = compteurs_climat(bat_id, site, djf_meters)
        dju_monthly = _somme_mensuelle(bdd_readings, dju_ids,
                                       all_years_set, dt_from_load, dt_to_load, monthly_cache)
        djf_monthly = _somme_mensuelle(bdd_readings, djf_ids,
                                       all_years_set, dt_from_load, dt_to_load, monthly_cache)

        # ---- Saison de chauffe : les mois qui comptent ----
        # Portée par la consigne manuelle, comme le choix des variables. ()
        # vaut « toute l'année », ce qu'étaient toutes les analyses d'avant.
        heating_months = normaliser_mois(_liste_json(override.get('heating_months'))) if override else ()

        # ---- Mois de référence effectivement ajustables ----
        # Trois filtres d'affilée : la période de référence choisie (années,
        # et mois si l'utilisateur l'a précisée), la saison de chauffe du
        # compteur, et enfin la présence d'un relevé. Un mois d'été écarté ici
        # ne tire plus la droite vers le bas — c'était le défaut : une pente
        # ajustée sur douze mois dont cinq sans chauffage sous-estime la
        # sensibilité au froid des sept autres.
        cles_ref = [k for k in ref_keys if k in energy_monthly and mois_actif(heating_months, k[1])]
        if len(cles_ref) < 2:
            # Sauter en silence était le pire des deux : la ligne de modèle et
            # les résultats du calcul PRÉCÉDENT restent en base et continuent de
            # s'afficher. L'utilisateur voit alors des chiffres inchangés après
            # avoir enregistré sa consigne, et conclut qu'elle n'a pas pris —
            # alors que c'est son recoupement période de référence × saison de
            # chauffe qui ne laisse plus de quoi ajuster quoi que ce soit.
            avertissements.append({
                'meter_id': meter_id,
                'motif': 'REFERENCE_TROP_COURTE',
                'detail': "Moins de deux mois de référence après recoupement de la période "
                          "de référence, de la saison de chauffe et des relevés présents : "
                          "compteur non recalculé, ses chiffres datent du calcul précédent.",
            })
            continue

        # ---- Variables explicatives : consigne manuelle, sinon corrélation ----
        if override:
            # Une consigne illisible retombe sur la CONSTANTE, pas sur le
            # profil mensuel : à défaut de savoir ce qui explique cette
            # consommation, un modèle à un paramètre le dit, là où douze
            # affirmeraient une saisonnalité que personne n'a demandée.
            climate_type = override.get('climate_type') or CLIMATE_CONSTANTE
            if climate_type not in CLIMATE_TYPES:
                climate_type = CLIMATE_CONSTANTE
        else:
            climate_type = _climat_automatique(
                fluid_type, energy_monthly, dju_monthly, djf_monthly, cles_ref)

        # ---- Ajustement sur les années de référence ----
        # Les coefficients sont TOUJOURS calculés ici, y compris sous consigne
        # manuelle : une consigne porte sur ce qui explique la consommation, pas
        # sur la pente, qui se mesure. La version précédente recopiait la pente
        # saisie par l'utilisateur, ce qui faisait d'un réglage d'interface une
        # donnée physique dont personne ne pouvait dire d'où elle venait.
        y_vals = [energy_monthly[k] for k in cles_ref]
        x_dju = [dju_monthly.get(k, 0.0) for k in cles_ref]
        x_djf = [djf_monthly.get(k, 0.0) for k in cles_ref]

        slope = slope_djf = intercept = r2 = 0.0
        monthly_baseline_json = None

        if climate_type == 'dju_djf':
            slope, slope_djf, intercept, r2, degenere = bivariate_regression(x_dju, x_djf, y_vals)
            if degenere:
                # DJU et DJF sont fortement anti-corrélés sur une année : le
                # système normal peut être indéterminé, et deux coefficients
                # tirés d'un déterminant quasi nul ne veulent rien dire. On
                # retombe sur la variable la mieux corrélée, et on le DIT.
                r_dju = _correlation_ref(energy_monthly, dju_monthly, cles_ref) or 0.0
                r_djf = _correlation_ref(energy_monthly, djf_monthly, cles_ref) or 0.0
                climate_type = 'dju' if abs(r_dju) >= abs(r_djf) else 'djf'
                slope_djf = 0.0
                slope, intercept, r2 = linear_regression(
                    x_dju if climate_type == 'dju' else x_djf, y_vals)
                avertissements.append({
                    'meter_id': meter_id,
                    'motif': 'BIVARIE_DEGENERE',
                    'detail': 'DJU et DJF colinéaires sur les années de référence : '
                              f'modèle ramené à {climate_type.upper()}.',
                })
        elif climate_type in ('dju', 'djf'):
            slope, intercept, r2 = linear_regression(
                x_dju if climate_type == 'dju' else x_djf, y_vals)
        elif climate_type == CLIMATE_CONSTANTE:
            # UN paramètre : la moyenne de tous les mois de référence retenus,
            # rangée dans `intercept` — un modèle dont toutes les pentes sont
            # nulles. `cles_ref` en porte au moins deux, contrôlé plus haut.
            # `monthly_baseline` reste nul, et c'est ce qui distingue en base
            # une constante d'un profil mensuel.
            intercept = sum(y_vals) / len(y_vals)
        else:
            # Profil mensuel — douze paramètres, une moyenne par mois civil.
            monthly_avgs = []
            for mo in range(1, 13):
                # Hors saison, le profil est nul par décision, pas par manque
                # de données : on n'attend aucune consommation de ce poste ce
                # mois-là.
                vals = ([energy_monthly[k] for k in cles_ref if k[1] == mo]
                        if mois_actif(heating_months, mo) else [])
                monthly_avgs.append(sum(vals) / len(vals) if vals else 0.0)
            monthly_baseline_json = json.dumps(monthly_avgs)

        # ---- Qualité de l'ajustement : R², CV(RMSE), NMBE ----
        # Mesurés sur les mois qui ont servi à ajuster, et sur la valeur BRUTE
        # du modèle : le plancher à zéro est une règle d'application, pas une
        # propriété de la droite, et l'inclure fabriquerait des résidus que
        # l'ajustement n'a pas vus. R² est recalculé ici pour toutes les
        # formes de modèle — la baseline mensuelle en avait un, codé en dur à
        # zéro, qui la faisait passer pour sans valeur alors qu'expliquer la
        # consommation par le mois de l'année est précisément ce qu'elle fait.
        baseline_ajustee = json.loads(monthly_baseline_json) if monthly_baseline_json else None
        y_pred = [
            modele_brut(
                climate_type, slope, slope_djf, intercept,
                dju_monthly.get(k, 0.0), djf_monthly.get(k, 0.0),
                baseline_ajustee[k[1] - 1] if baseline_ajustee else 0.0,
            )
            for k in cles_ref
        ]
        r2 = coefficient_determination(y_vals, y_pred)
        cv_rmse, nmbe = indices_qualite(
            y_vals, y_pred,
            nb_parametres(climate_type, len({mo for _, mo in cles_ref})),
        )

        climate_meter_ids = ((dju_ids if utilise_dju(climate_type) else [])
                             + (djf_ids if utilise_djf(climate_type) else []))

        # ---- Find or create auto model row for this meter ----
        # Les modèles automatiques du compteur sont relus TOUS ENSEMBLE, et le
        # tri par (type climatique, années de référence) se fait ici : même
        # sélection qu'avant — la comparaison porte sur les mêmes valeurs, sans
        # plus dépendre de l'égalité SQL d'une colonne née TEXT — et elle donne
        # en prime la liste des modèles PÉRIMÉS, ceux que les essais précédents
        # ont laissés et qu'il faut effacer.
        climate_ids_str = json.dumps(sorted(climate_meter_ids))
        autos, autos_lus = _modeles_automatiques(bdd_models, meter_id)
        if not autos_lus:
            avertissements.append({
                'meter_id': meter_id,
                'motif': 'MODELES_NON_RELUS',
                'detail': "Modèles automatiques de ce compteur non relus : un modèle neuf a "
                          "été écrit, et les modèles périmés n'ont pas pu être purgés — "
                          "leurs années de travail peuvent encore s'afficher.",
            })
        existing_auto = [r for r in autos
                         if r.get('climate_type') == climate_type
                         and (r.get('ref_years') or '') == ref_years_str]

        model_data = {
            'slope': slope,
            'slope_djf': slope_djf,
            'intercept': intercept,
            'r2': r2,
            'cv_rmse': cv_rmse,
            'nmbe': nmbe,
            'climate_meter_ids': climate_ids_str,
            'monthly_baseline': monthly_baseline_json,
            # Recopiés sur la ligne du modèle à chaque passage, y compris
            # lorsqu'elle est réutilisée : la vue lit là ce que le calcul a
            # réellement pris, et non ce qu'une analyse antérieure avait pris.
            'ref_months': ref_months_str,
            'heating_months': json.dumps(list(heating_months)),
            'is_manual': False,
            'is_global': False,
            'created_at': now_str,
        }

        if existing_auto:
            # Le plus ancien fait foi, comme pour les consignes manuelles : des
            # doublons ont pu naître avant la purge ci-dessous, et l'ordre des
            # lignes rendues par le SELECT ne doit pas décider lequel survit.
            model_id = min(existing_auto, key=lambda r: r['id'])['id']
            bdd_models.update_row(model_id, model_data)
            models_reused += 1
        else:
            model_id = bdd_models.add_row({
                'meter_id': meter_id,
                'meter_ref': meter_ref,
                'fluid_type': fluid_type,
                'bat_id': bat_id,
                'climate_type': climate_type,
                **model_data,
                'ref_years': ref_years_str,
            })
            models_created += 1

        # ---- Un compteur, un modèle automatique, ses seules années ----
        # Après ces deux purges, ce compteur ne porte plus en base que le modèle
        # qu'on vient d'écrire et, dans un instant, les années de CE passage.
        # C'est ce que la vue et la projection parc ont toujours supposé sans que
        # rien ne le garantisse. Un compteur SAUTÉ plus haut n'arrive jamais ici :
        # ses chiffres datent du passage précédent, un avertissement le dit, et
        # les effacer les remplacerait par du vide.
        nb_perimes, erreurs_purge = _purger_modeles_perimes(
            bdd_models, bdd_results, model_id, autos)
        models_purged += nb_perimes
        if erreurs_purge:
            avertissements.append({
                'meter_id': meter_id,
                'motif': 'PURGE_INCOMPLETE',
                'detail': "Modèles périmés non supprimés : " + ', '.join(erreurs_purge)
                          + ". Leurs années de travail peuvent encore s'afficher.",
            })

        # ---- Compute gains for work_years ----
        _purger_resultats_du_modele(bdd_results, model_id)
        baseline = baseline_ajustee  # déjà relue pour les indices de qualité

        # Un seul INSERT groupé pour tous les mois de ce compteur (au lieu d'un
        # add_row() par (année, mois), cf. Phase 1 to_do_calculate.md).
        meter_result_ids = []
        meter_result_rows = []
        for y in work_years:
            for mo in range(1, 13):
                k = (y, mo)
                actual = energy_monthly.get(k)
                if actual is None:
                    continue
                # Hors saison de chauffe, le théorique est nul : rien n'est
                # attendu de ce poste ce mois-là, et le gain affiché est donc
                # l'opposé de ce qui a tout de même été consommé — ce qui est
                # exactement l'information cherchée.
                theoretical = theorique(
                    climate_type, slope, slope_djf, intercept,
                    dju_monthly.get(k, 0.0), djf_monthly.get(k, 0.0),
                    baseline[mo - 1] if baseline else 0.0,
                ) if mois_actif(heating_months, mo) else 0.0

                meter_result_ids.append(next_result_id)
                next_result_id += 1
                meter_result_rows.append({
                    'model_id': model_id,
                    'meter_id': meter_id,
                    'work_year': y,
                    'work_month': mo,
                    'bat_id': bat_id,
                    'actual_kwh': actual,
                    'theoretical_kwh': theoretical,
                    'gain_kwh': theoretical - actual,
                    'computed_at': now_str,
                })
                results_stored += 1

        if meter_result_rows:
            bdd_results.set().upsert_multiple_rows(meter_result_ids, meter_result_rows, column_types=RESULTS_COLS)

        buildings_analyzed.add(bat_id)

    # Transversalité (lot 8) : les consommations projetées dans le parc suivent
    # ce passage — chaque compteur y prend le modèle appliqué en dernier. Une
    # projection en échec s'ajoute aux avertissements, sans faire échouer l'analyse.
    if results_stored:
        _rapport, avertissement = projeter_sans_echec(group_id, contexte="analyse de performance")
        if avertissement:
            avertissements.append({'meter_id': None, 'motif': 'PROJECTION_EN_ECHEC',
                                   'detail': avertissement})

    # Contrôle de sortie, en une requête : les années de travail qui SUBSISTENT
    # en base. Elles doivent être celles du passage. Toute autre année appartient
    # à un compteur que ce passage n'a pas retraversé — sans relevé sur la
    # période, ou sauté faute de mois de référence —, et les avertissements
    # nomment ces compteurs. C'est la vérification que l'utilisateur pouvait
    # jusqu'ici seulement faire en SQL.
    try:
        annees_en_base = sorted({
            int(row[0]) for row in (bdd_results.executeall(
                f"SELECT DISTINCT work_year FROM "
                f"{bdd_results.table_scheme}.{bdd_results.table_name}"
            ) or ()) if row and row[0] is not None
        })
    except Exception:
        annees_en_base = None

    return JsonResponse({
        'ok': True,
        'ref_years': ref_years,
        # Vide quand toutes les années de référence sont prises en entier.
        'ref_months': {str(y): list(mo) for y, mo in sorted(ref_months_by_year.items())},
        'work_years': work_years,
        'buildings_analyzed': len(buildings_analyzed),
        'models_created': models_created,
        'models_reused': models_reused,
        # Modèles automatiques périmés effacés avec leurs résultats : un par jeu
        # (type climatique, années de référence) abandonné par un essai antérieur.
        'models_purged': models_purged,
        # Les années de travail présentes en base après le passage, tous
        # compteurs confondus. `null` si la relecture a échoué.
        'annees_en_base': annees_en_base,
        'results_stored': results_stored,
        'avertissements': avertissements,
        # Vide dès le second passage : ne se remplit qu'une fois, sur les
        # tables héritées de la création en TEXT.
        'schema_repare': {'models': retypees_models, 'results': retypees_results},
    })
