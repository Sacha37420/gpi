"""
Endpoint : l'agent propose un template d'affichage. Il n'enregistre rien.

**Ce qu'il fait** : prend la demande en français d'un administrateur et le
template qu'il a sous les yeux, rend un template complet, vérifié par le même
gardien que l'écriture, avec son diff et ses avertissements. L'administrateur
regarde l'aperçu de l'éditeur, puis enregistre — ou non — par
`/v1/groupsetidtemplate`, `…setglobaltemplate` ou `…setmaptemplate`.

**Pourquoi le template courant peut venir de la requête.** L'éditeur a un état
non enregistré : l'agent doit modifier ce que l'utilisateur voit, pas ce qui
est en base. Le template reçu n'est donc pas une source de vérité, et il n'en
a pas besoin — rien n'est écrit, et la proposition repasse par le gardien avec
les colonnes réelles du groupe. Sans `template` dans la requête, c'est celui
de la base qui est pris.

**Rôle ADMIN**, comme les trois endpoints d'écriture de template : proposer une
interface à un groupe, c'est travailler sur son paramétrage.
"""

import json
import logging

from django.http import JsonResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser

from ...albert import AlbertError
from ...albert.cles import client_pour
from ...Database.BDD import database
from ...display import agent
from ...Utils.autorized import autorization, current_email
from ..groups.group_catalogue import noms_de_colonnes, noms_des_cartes_de

logger = logging.getLogger("pyabcd.albert")

#: Colonne de `usergroup` où lire le template courant, par type.
COLONNES = {
    agent.CARTE: "template",
    agent.TABLEAU: "globaltemplate",
    agent.PAGE_CARTE: "maptemplate",
}


@extend_schema(
    methods=["POST"],
    tags=["Albert"],
    summary="Propose un template d'affichage modifié selon une demande en français",
    description=(
        "Rend le template COMPLET, vérifié par le gardien des templates, avec le diff "
        "par rapport à l'existant et les avertissements. N'enregistre rien : "
        "l'administrateur enregistre lui-même après avoir vu l'aperçu. Les champs "
        "utilisables sont ceux du groupe, et l'énumération du schéma s'y limite — "
        "l'agent ne peut pas inventer une colonne. Rôle ADMIN requis."
    ),
    request={
        "application/json": {
            "type": "object",
            "required": ["group_id", "type", "demande"],
            "properties": {
                "group_id": {"type": "integer"},
                "type": {"type": "string", "enum": [agent.CARTE, agent.TABLEAU, agent.PAGE_CARTE]},
                "demande": {"type": "string", "description": "La demande, en français"},
                "template": {
                    "description": (
                        "Template courant tel que l'éditeur l'affiche (objet ou JSON "
                        "stringifié). Absent : celui enregistré en base."
                    ),
                },
            },
        }
    },
    responses={
        200: {
            "type": "object",
            "properties": {
                "type": {"type": "string"},
                "proposition": {
                    "type": "object",
                    "properties": {
                        "appel_effectue": {"type": "boolean"},
                        "propose": {"type": "object", "description": "Le template complet, ou null"},
                        "refuse": {"type": "object", "description": "Proposition refusée par le gardien, rendue pour lecture"},
                        "commentaire": {"type": "string"},
                        "erreurs": {"type": "array", "items": {"type": "string"}},
                        "avertissements": {"type": "array", "items": {"type": "string"}},
                        "diff": {"type": "object", "description": "ajoutes, retires, modifies"},
                        "tentatives": {"type": "integer"},
                    },
                },
                "usage": {"type": "object"},
            },
        },
        400: {"type": "object", "properties": {"error": {"type": "string"}}},
        401: {"type": "object", "properties": {"error": {"type": "string"}}},
        502: {"type": "object", "properties": {"error": {"type": "string"}}},
    },
)
@api_view(["POST"])
@parser_classes([JSONParser])
def propose_template(request):
    A = autorization(current_email(request))
    if not A.admin():
        return JsonResponse({"error": "Utilisateur non autorisé"},
                            status=status.HTTP_401_UNAUTHORIZED)

    try:
        group_id = int(request.data.get("group_id"))
    except (TypeError, ValueError):
        return JsonResponse({"error": "Paramètre group_id manquant ou invalide"},
                            status=status.HTTP_400_BAD_REQUEST)

    type_template = request.data.get("type")
    if type_template not in COLONNES:
        return JsonResponse(
            {"error": "Paramètre type manquant ou inconnu", "types": sorted(COLONNES)},
            status=status.HTTP_400_BAD_REQUEST,
        )

    demande = (request.data.get("demande") or "").strip()
    if not demande:
        return JsonResponse({"error": "Paramètre demande manquant"},
                            status=status.HTTP_400_BAD_REQUEST)

    groups = database("usergroup").get_rows_from_attr("id", group_id)
    if not groups:
        return JsonResponse({"error": "GROUP_NOT_FOUND"}, status=status.HTTP_400_BAD_REQUEST)

    courant, erreur = _template_courant(request.data, groups[0], type_template)
    if erreur:
        return JsonResponse({"error": erreur}, status=status.HTTP_400_BAD_REQUEST)

    try:
        with client_pour(A.email) as client:
            proposition, _usage = agent.proposer(
                client,
                type_template=type_template,
                demande=demande,
                template_courant=courant,
                colonnes=noms_de_colonnes(groups[0]),
                # Les cartes que le sommaire range : une par règle nommée.
                cartes=noms_des_cartes_de(courant) if type_template == agent.PAGE_CARTE else None,
            )
            consommation = client.usage.as_dict()
    except AlbertError as exc:
        logger.warning("agent de template : %s", exc.code)
        return JsonResponse(exc.as_payload(), status=exc.http_status)

    return JsonResponse(
        {"type": type_template, "proposition": proposition, "usage": consommation},
        status=status.HTTP_200_OK,
    )


def _template_courant(donnees, group_row, type_template):
    """Le template de départ : celui de la requête, sinon celui de la base.

    Rend `(template, erreur)`. Un template de requête illisible est une
    erreur et non un repli silencieux sur la base : l'agent modifierait alors
    autre chose que ce que l'utilisateur a sous les yeux.
    """
    if "template" in donnees and donnees.get("template") is not None:
        brut = donnees["template"]
        if isinstance(brut, dict):
            return brut, None
        if isinstance(brut, str):
            try:
                objet = json.loads(brut)
            except ValueError:
                return None, "INVALID_TEMPLATE_JSON"
            if not isinstance(objet, dict):
                return None, "INVALID_TEMPLATE_JSON"
            return objet, None
        return None, "INVALID_TEMPLATE_JSON"

    brut = group_row.get(COLONNES[type_template])
    if not brut:
        # Aucun template enregistré : l'agent part de rien, et son prompt le
        # dit. C'est le cas d'un groupe qui emploie encore le défaut livré
        # avec le frontend.
        return None, None
    if isinstance(brut, str):
        try:
            objet = json.loads(brut)
        except ValueError:
            logger.info("groupe %s : %s illisible en base", group_row.get("id"),
                        COLONNES[type_template])
            return None, None
        return objet if isinstance(objet, dict) else None, None
    return brut if isinstance(brut, dict) else None, None
