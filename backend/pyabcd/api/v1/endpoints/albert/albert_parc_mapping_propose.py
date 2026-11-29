"""
Endpoint : l'agent propose le mappage d'orchestration du parc. Il n'enregistre
rien.

**Ce qu'il fait** : lit les inputs du groupe (avec leur SENS), les
combinaisons réellement présentes dans le parc et le catalogue des parois,
demande à Albert quels inputs déterminent quels paramètres du bilan thermique,
puis la valeur de chaque combinaison — et rend un mappage **vérifié par la
validation de l'enregistrement**, prêt à remplir l'éditeur de la page Parc.
L'utilisateur regarde, corrige, et clique « Enregistrer la configuration »
(`/v1/thermalbalanceparcconfigset`), qui revalide.

**Pourquoi les défauts peuvent venir de la requête.** La page a un état non
enregistré : la vérification doit juger ce que l'utilisateur a sous les yeux,
pas ce qui est en base. Les défauts reçus ne sont pas une source de vérité et
n'ont pas besoin de l'être — rien n'est écrit, et tout repasse par
`parc.validate_config`. Sans `defaults` dans la requête, ceux de la
configuration enregistrée, et à défaut ceux du module.

**Ce que cet endpoint apporte à l'agent, et que l'agent ne sait pas chercher** :
les bornes que le serveur applique vraiment (`tb_building_get.bounds()` et
`weather.bounds()`), le catalogue des parois, les combinaisons du parc, les
classes de valeurs des inputs numériques (calculées, jamais devinées) et la
validation. L'agent reste ainsi testable sans base, sans réseau et sans la
pile géométrique.

**Rôle ADMIN**, comme l'enregistrement et tout le module Bilan thermique dont la
page Parc fait partie (`thermal_balance/_access.py`) : proposer l'orchestration
d'un parc, c'est préparer un lancement sur tous ses bâtiments. Et la lecture des
inputs d'un groupe exige d'en être membre.
"""

import copy
import logging

from django.db import DatabaseError, transaction
from django.http import JsonResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser

from .....models import ThermalParcConfig
from .....thermal_balance import building_config as bc
from .....thermal_balance import parc, services, sites, weather
from ...albert import AlbertError
from ...albert.cles import client_pour
from ...parc_mapping import agent
from ...parc_mapping import targets as parc_targets
from ...Utils.autorized import current_email
from ..thermal_balance._access import module_refusal
from ..thermal_balance.tb_building_get import bounds as building_bounds

logger = logging.getLogger("pyabcd.albert")


@extend_schema(
    methods=["POST"],
    tags=["Albert"],
    summary="Propose le mappage d'orchestration du parc d'un groupe",
    description=(
        "Rend un mappage {cible: règle} vérifié par la validation de l'enregistrement, "
        "avec le pourquoi de chaque règle, la couverture obtenue et les cibles écartées "
        "avec leur motif. N'enregistre rien : la page remplit son éditeur, l'utilisateur "
        "enregistre lui-même. Les espaces de sortie sont fermés sur les données réelles "
        "— cibles admises, colonnes d'inputs, combinaisons présentes dans le parc, "
        "identifiants du catalogue des parois, bornes des paramètres : l'agent ne peut "
        "pas inventer. Rôle ADMIN (tout le module Bilan thermique) et appartenance au "
        "groupe requis."
    ),
    request={
        "application/json": {
            "type": "object",
            "required": ["group_id"],
            "properties": {
                "group_id": {"type": "integer"},
                "defaults": {
                    "type": "object",
                    "description": (
                        "Défauts tels que l'éditeur les affiche (paramètres bâtiment, "
                        "consignes, génération). Absents : ceux de la configuration "
                        "enregistrée, puis ceux du module."
                    ),
                },
                "max_targets": {
                    "type": "integer",
                    "description": "Cibles remplies au plus (garde de dépense, défaut 8).",
                },
            },
        }
    },
    responses={
        200: {
            "type": "object",
            "properties": {
                "ok": {"type": "boolean"},
                "group_id": {"type": "integer"},
                "proposition": {
                    "type": "object",
                    "properties": {
                        "appel_effectue": {"type": "boolean"},
                        "propose": {"type": "object", "description": "Le mappage, ou null"},
                        "refuse": {"type": "object"},
                        "retenues": {"type": "array", "items": {"type": "object"}},
                        "ecartees": {"type": "array", "items": {"type": "object"}},
                        "couverture": {"type": "object"},
                        "commentaire": {"type": "string"},
                        "erreurs": {"type": "array", "items": {"type": "string"}},
                        "avertissements": {"type": "array", "items": {"type": "string"}},
                        "appels": {"type": "integer"},
                    },
                },
                "usage": {"type": "object"},
            },
        },
        400: {"type": "object", "properties": {"error": {"type": "string"}}},
        403: {"type": "object", "properties": {"error": {"type": "string"}}},
        404: {"type": "object", "properties": {"error": {"type": "string"}}},
        409: {"type": "object", "properties": {"error": {"type": "string"}}},
        502: {"type": "object", "properties": {"error": {"type": "string"}}},
    },
)
@api_view(["POST"])
@parser_classes([JSONParser])
def propose_parc_mapping(request):
    try:
        group_id = int(request.data.get("group_id"))
    except (TypeError, ValueError):
        return JsonResponse({"error": "group_id requis (entier)"},
                            status=status.HTTP_400_BAD_REQUEST)

    refusal = module_refusal(request, group_id)
    if refusal is not None:
        return refusal

    try:
        max_targets = int(request.data.get("max_targets") or agent.MAX_TARGETS)
    except (TypeError, ValueError):
        return JsonResponse({"error": "max_targets : entier attendu"},
                            status=status.HTTP_400_BAD_REQUEST)
    if not (1 <= max_targets <= len(parc.MAPPABLE_TARGETS)):
        return JsonResponse(
            {"error": f"max_targets : entre 1 et {len(parc.MAPPABLE_TARGETS)}"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        # Point de sauvegarde, comme `tb_parc_get` : une lecture en échec ne
        # doit pas laisser avortée la transaction de la requête.
        with transaction.atomic():
            catalogue = services.wall_catalogue()
            # Avec l'aide des champs : c'est elle qui donne son sens à un
            # input, et sans elle l'agent range une valeur dans la mauvaise
            # cible (doc 04, § 3.1).
            inputs = parc.input_columns(group_id, with_help=True)
            available = {c['col']: c for c in inputs}
            defaults, weather_conf = _defaults(request.data, group_id, available, catalogue)
            # Dans le même point de sauvegarde : `bounds()` lit le réglage
            # d'administration du plafond de triangles, donc la base.
            bornes = {**building_bounds(), **weather.bounds(),
                      # Absente de `bounds()` : la page ne la demande pas, l'agent si.
                      'reference_area_max_m2': bc.REFERENCE_AREA_MAX_M2}
    except sites.GroupNotFound as exc:
        return JsonResponse({"error": str(exc)}, status=status.HTTP_404_NOT_FOUND)
    except services.ServiceError as exc:
        # Le cas courant : les défauts du groupe sont incomplets (modèle de
        # vitrage non choisi, par exemple). La proposition étant vérifiée
        # CONTRE ces défauts, il faut les régler d'abord — et le dire, plutôt
        # que de rendre un message qui semble parler du mappage.
        return JsonResponse(
            {"error": f"{exc} — réglez d'abord les défauts du groupe : la proposition de "
                      "mappage est vérifiée contre eux, valeur par valeur."},
            status=status.HTTP_400_BAD_REQUEST)
    except (sites.InputsUnavailable, DatabaseError) as exc:
        return JsonResponse({"error": f"Lecture de la table d'inputs impossible : {exc}"},
                            status=status.HTTP_409_CONFLICT)

    cibles = parc_targets.resolve(bounds=bornes, walls=catalogue,
                                  only=parc.MAPPABLE_TARGETS)

    seuils = {}

    def thresholds_for(col):
        """Classes d'un input numérique, calculées sur la distribution du parc.

        Une valeur par bâtiment : c'est le bon poids, un parc n'étant pas une
        liste de sections. Mémoïsé — l'agent peut demander deux fois le même
        input pour deux cibles."""
        if col not in seuils:
            values = []
            with transaction.atomic():
                lues = parc.read_building_values(group_id, [col])
            for per_col in lues.values():
                values.extend(per_col.get(col) or [])
            seuils[col] = parc.quantile_thresholds(values)
        return seuils[col]

    def combos_for(specs):
        with transaction.atomic():
            return parc.distinct_combos(group_id, specs)

    def verify(mapping):
        """La validation de l'enregistrement, plus l'essai à blanc des valeurs.

        `validate_config` ne contrôle des valeurs de règle que la FORME (c'est
        écrit dans sa docstring) : la validation complète se fait bâtiment par
        bâtiment au passage du pipeline. Pour une PROPOSITION, attendre le
        pipeline serait trop tard — une valeur hors borne ne se découvrirait
        qu'après enregistrement, sur trois cents bâtiments. Chaque valeur est
        donc injectée dans les défauts et passée par `validate_params`."""
        try:
            normalise = parc.validate_config(
                {'mapping': mapping, 'weather': weather_conf, 'defaults': _raw(defaults)},
                available, catalogue)
        except services.ServiceError as exc:
            return [str(exc)], []
        erreurs = []
        for target, rule in sorted(normalise['mapping'].items()):
            for valeur in _rule_values(rule):
                probleme = _dry_run(target, valeur, defaults, catalogue)
                if probleme:
                    erreurs.append(f"« {target} » : {probleme}")
        return erreurs, []

    try:
        with client_pour(current_email(request)) as client:
            rapport, _usage = agent.propose(
                client,
                targets=cibles,
                inputs=inputs,
                combos_for=combos_for,
                thresholds_for=thresholds_for,
                verify=verify,
                max_targets=max_targets,
            )
            consommation = client.usage.as_dict()
    except AlbertError as exc:
        logger.warning("agent de mappage : %s", exc.code)
        return JsonResponse(exc.as_payload(), status=exc.http_status)
    except services.ServiceError as exc:
        # Une lecture du parc refusée pendant la boucle (colonne disparue,
        # table d'inputs absente) : 409, pas 500 — c'est l'état du groupe.
        return JsonResponse({"error": str(exc)}, status=status.HTTP_409_CONFLICT)
    except DatabaseError as exc:
        return JsonResponse({"error": f"Lecture du parc impossible : {exc}"},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    sans_sens = parc_targets.missing_senses(parc.MAPPABLE_TARGETS)
    if sans_sens:
        # Une cible ajoutée au pipeline sans son sens disparaîtrait de l'agent
        # sans que personne le voie : c'est dit, à l'écran et au journal.
        logger.warning("agent de mappage : cibles sans sens déclaré : %s", sans_sens)
        rapport = {**rapport, 'avertissements': [
            *rapport.get('avertissements', []),
            "Cibles non proposées faute de description dans l'agent : "
            + ", ".join(sans_sens),
        ]}

    return JsonResponse({
        "ok": True,
        "group_id": group_id,
        "proposition": rapport,
        "usage": consommation,
    }, status=status.HTTP_200_OK)


def _defaults(donnees, group_id, available, catalogue):
    """(défauts normalisés, météo) : ceux de la requête, sinon ceux enregistrés,
    sinon ceux du module. Lève ServiceError si la requête en porte d'invalides
    — un repli silencieux ferait vérifier la proposition contre d'autres
    défauts que ceux affichés."""
    row = ThermalParcConfig.objects.filter(group_id=group_id).first()
    brut = donnees.get("defaults")
    if not isinstance(brut, dict):
        brut = (row.defaults if row else None) or {}
    # Les consignes n'ont pas de valeur par défaut dans `validate_config` : sur
    # un groupe jamais configuré, leur absence ferait refuser la vérification
    # avant même le premier appel. Celles du module sont le bon repli — ce sont
    # celles que la page affiche.
    brut = {**weather.DEFAULT_SETPOINTS, **brut}
    meteo = (row.weather if row else None) or {}
    config = parc.validate_config({'mapping': {}, 'weather': meteo, 'defaults': brut},
                                  available, catalogue)
    return config['defaults'], config['weather']


def _raw(defaults):
    """Les défauts normalisés repassent par `validate_config` à chaque
    vérification : `validate_params` est idempotent sur sa propre sortie, et
    une copie évite qu'une mutation d'essai ne les abîme."""
    return copy.deepcopy(defaults)


def _rule_values(rule):
    """Valeurs qu'une règle peut poser sur sa cible : sa constante, ou sa table
    et son défaut."""
    if 'inputs' not in rule:
        return [rule.get('value')]
    valeurs = [v for v in (rule.get('table') or {}).values()]
    if rule.get('default') is not None:
        valeurs.append(rule['default'])
    return valeurs


def _dry_run(target, valeur, defaults, catalogue):
    """Essai à blanc d'UNE valeur sur sa cible : le message de refus du
    serveur, ou None.

    `parc._set_target` est délibérément réemployé plutôt que recopié : c'est
    lui qui sait qu'une cible « ventilation.* » va dans un sous-objet et
    qu'une consigne n'est pas un paramètre de bâtiment. Deux implémentations
    de cette correspondance divergeraient, et le pipeline suivrait la sienne."""
    if valeur is None:
        return None
    params = copy.deepcopy({k: v for k, v in defaults.items() if k in bc.DEFAULT_PARAMS})
    setpoints = {'heating_setpoint_c': defaults['heating_setpoint_c'],
                 'cooling_setpoint_c': defaults['cooling_setpoint_c']}
    parc._set_target(params, setpoints, target, valeur)
    try:
        if target in ('heating_setpoint_c', 'cooling_setpoint_c'):
            # L'autre consigne est celle du groupe : c'est exactement ce que
            # fera le pipeline si une seule des deux est mappée.
            weather.validate_setpoints(setpoints['heating_setpoint_c'],
                                       setpoints['cooling_setpoint_c'])
        else:
            bc.validate_params(params, catalogue)
    except bc.ConfigError as exc:
        return str(exc)
    except services.ServiceError as exc:
        return str(exc)
    return None
