"""
Explication par Albert des erreurs du dernier calcul, pour **un** bâtiment.

**À côté de `/v1/calculationerrors`, pas dedans.** La page de calcul doit
continuer de colorer ses champs en rouge et en jaune sans Albert, sans clé,
sans dépense : l'endpoint existant n'est pas touché, celui-ci ajoute une
lecture séparée que le frontend appelle seulement si l'utilisateur la demande.
Les deux partagent `build_errors_report`, pour que l'explication porte
exactement sur les échecs que la page affiche.

**Un bâtiment à la fois, et c'est volontaire.** Les valeurs des champs sont
propres à un bâtiment : « Surface absente » n'a de sens que pour celui-là.
Expliquer un lot de cent bâtiments, ce serait cent appels — une dépense que
l'utilisateur doit décider, pas découvrir. Tous les kinds du bâtiment entrent
en revanche dans **un seul** appel : un même champ manquant bloque souvent
plusieurs méthodes, et c'est précisément ce que l'ordre des actions doit faire
voir.

**Rôle ANALYSTE.** C'est une lecture : rien n'est écrit, et `WriteGuard`
n'intervient pas — c'est le seul usage d'Albert dans pyabcd dans ce cas.

**Ce que la réponse distingue.** `explication.appel_effectue` à faux signifie
que le modèle n'a pas été interrogé (aucune erreur, ou aucun champ en cause) :
ce n'est pas un échec, et `explication.erreur` le dit. Une panne d'Albert, elle,
répond un code HTTP de la famille 502/503 avec la charge de `AlbertError` :
une panne n'est pas une absence d'explication.
"""

import logging

from django.http import JsonResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view

from ...albert import AlbertError
from ...albert.cles import client_pour
from ...Database.BDD import database
from ...diagnostic import calcul
from ...Utils.autorized import autorization, current_email
from ...Utils.identifiants import L_identifiants
from ...Utils.Text import simplify
from ..calculations.calculation_errors_get import build_errors_report

logger = logging.getLogger("pyabcd.albert")


@extend_schema(
    methods=["GET"],
    tags=["Albert"],
    summary="Explique en français les erreurs du dernier calcul d'un bâtiment",
    description=(
        "Reprend le rapport de `/v1/calculationerrors` pour un bâtiment, y joint la "
        "valeur actuelle et l'aide de chaque champ en cause, et demande à Albert un "
        "résumé et des actions ordonnées du champ qui débloque le plus d'éléments à "
        "celui qui en débloque le moins. Aucune valeur n'est proposée pour un champ, "
        "aucun chiffre n'est calculé, rien n'est écrit. Rôle ANALYSTE requis."
    ),
    parameters=[
        {"name": "group_id", "in": "query", "required": True, "schema": {"type": "integer"}},
        {"name": "bat_id", "in": "query", "required": True, "schema": {"type": "integer"}},
        {"name": "kind_id", "in": "query", "required": False, "schema": {"type": "integer"},
         "description": "Un kind, ou -1 / absent pour tous les kinds du groupe"},
    ],
    responses={
        200: {
            "type": "object",
            "properties": {
                "bat_id": {"type": "integer"},
                "explication": {
                    "type": "object",
                    "properties": {
                        "appel_effectue": {"type": "boolean"},
                        "erreur": {"type": "string", "description": "Pourquoi le modèle n'a pas été interrogé"},
                        "resume": {"type": "string"},
                        "actions": {"type": "array", "description": "champ, pourquoi, bloque"},
                        "rejets": {"type": "array", "description": "Phrases écartées, avec leur motif"},
                        "avertissements": {"type": "array", "items": {"type": "string"}},
                        "decomptes": {"type": "object"},
                    },
                },
                "elements": {"type": "array", "description": "Éléments en échec soumis au modèle"},
                "champs": {"type": "array", "description": "Champs en cause, avec valeur et aide"},
                "warnings": {"type": "array", "items": {"type": "string"}},
                "usage": {"type": "object", "description": "Jetons, coût, kWh, kgCO2eq"},
            },
        },
        400: {"type": "object", "properties": {"error": {"type": "string"}}},
        401: {"type": "object", "properties": {"error": {"type": "string"}}},
        403: {"type": "object", "properties": {"error": {"type": "string"}}},
        502: {"type": "object", "properties": {"error": {"type": "string"}}},
    },
)
@api_view(["GET"])
def explain_calculation_errors(request):
    try:
        group_id = int(request.GET.get("group_id"))
    except (TypeError, ValueError):
        return JsonResponse({"error": "Paramètre group_id manquant ou invalide"},
                            status=status.HTTP_400_BAD_REQUEST)
    try:
        bat_id = int(request.GET.get("bat_id"))
    except (TypeError, ValueError):
        return JsonResponse({"error": "Paramètre bat_id manquant ou invalide"},
                            status=status.HTTP_400_BAD_REQUEST)
    try:
        kind_id = int(request.GET.get("kind_id"))
    except (TypeError, ValueError):
        kind_id = -1

    A = autorization(current_email(request))
    if not A.group(group_id):
        return JsonResponse({"error": "Utilisateur non autorisé"},
                            status=status.HTTP_401_UNAUTHORIZED)
    # Rien n'est écrit. Ouvert au CONTRIBUTEUR en plus de l'ANALYSTE : c'est lui qui
    # corrige les saisies, et le formulaire lui propose cette explication.
    if not (A.analyste() or A.contributeur()):
        return JsonResponse({"error": "Accès refusé : rôle ANALYSTE ou CONTRIBUTEUR requis"},
                            status=status.HTTP_403_FORBIDDEN)

    rapport, erreur = build_errors_report(group_id, [bat_id], kind_id)
    if erreur:
        return JsonResponse({"error": erreur["error"]}, status=erreur["status"])

    # Une seule lecture de la ligne du parc : elle sert aux valeurs des champs
    # et à l'en-tête d'identification.
    valeurs = _valeurs_du_batiment(rapport.get("group_basename"), bat_id)
    elements, champs, messages = _rassembler(rapport, bat_id, valeurs)

    try:
        with client_pour(A.email) as client:
            explication, _usage = calcul.expliquer(
                client,
                elements,
                champs,
                messages_batiment=messages,
                entete=_entete(valeurs),
            )
            consommation = client.usage.as_dict()
    except AlbertError as exc:
        logger.warning("explication des erreurs de calcul : %s", exc.code)
        return JsonResponse(exc.as_payload(), status=exc.http_status)

    return JsonResponse({
        "bat_id": bat_id,
        "explication": explication,
        "elements": elements,
        "champs": champs,
        "warnings": rapport.get("warnings") or [],
        "usage": consommation,
    }, status=status.HTTP_200_OK)


def _rassembler(rapport, bat_id, valeurs):
    """Met le rapport d'erreurs à la forme qu'attend `diagnostic.calcul`.

    Deux kinds peuvent porter un élément ou un champ de même nom : on
    dédoublonne par nom, parce que les énumérations du schéma le sont aussi et
    qu'un nom présenté deux fois ferait croire à deux gestes distincts. Les
    méthodes concernées sont alors citées ensemble sur la même ligne.
    """
    resultats = [r for r in rapport.get("results") or [] if r.get("bat_id") == bat_id]
    kinds = resultats[0].get("kinds") if resultats else []

    elements = {}
    champs = {}
    messages = []

    for kind in kinds or []:
        if not kind.get("calculated"):
            continue
        messages.extend(m for m in (kind.get("building_errors") or []) if m)
        aides = _aides_du_kind(kind.get("kind_id"))

        for erreur in kind.get("errors") or []:
            nom = erreur.get("name")
            if not nom:
                continue
            noms_champs = [i["name"] for i in (erreur.get("inputs") or []) if i.get("name")]
            element = elements.setdefault(nom, {
                "nom": nom,
                "cible": erreur.get("target"),
                "kind": kind.get("kind_name"),
                "cause_racine": [],
                "champs": [],
            })
            for cause in erreur.get("caused_by") or []:
                if cause.get("name") and cause["name"] not in element["cause_racine"]:
                    element["cause_racine"].append(cause["name"])
            for nom_champ in noms_champs:
                if nom_champ not in element["champs"]:
                    element["champs"].append(nom_champ)

            for entree in erreur.get("inputs") or []:
                nom_champ = entree.get("name")
                if not nom_champ or nom_champ in champs:
                    continue
                aide = aides.get(entree.get("column")) or {}
                brute = valeurs.get(entree.get("column"))
                champs[nom_champ] = {
                    "nom": nom_champ,
                    "colonne": entree.get("column"),
                    "valeur": None if brute in (None, "") else str(brute),
                    "type": aide.get("type"),
                    "aide": aide.get("help"),
                }

    return list(elements.values()), list(champs.values()), messages


def _valeurs_du_batiment(group_basename, bat_id):
    """La ligne du parc pour ce bâtiment, par nom de colonne simplifié."""
    if not group_basename:
        return {}
    try:
        lignes = database(f"{group_basename}inputs").get_rows_from_attr("id", [bat_id])
    except Exception:
        logger.exception("Lecture des valeurs impossible (bat_id=%s)", bat_id)
        return {}
    return lignes[0] if lignes else {}


def _aides_du_kind(kind_id):
    """`{colonne simplifiée: {'type', 'help'}}` pour les inputs d'un kind.

    L'aide et le type ne sont pas dans le rapport d'erreurs — il ne porte que
    les noms —, et ce sont eux qui permettent de dire « ce qu'on attend »
    plutôt que « ce champ est vide ».
    """
    if kind_id is None:
        return {}
    try:
        lignes = database("inputs").get_rows_from_attr("kind_id", kind_id)
    except Exception:
        logger.exception("Lecture des aides impossible (kind_id=%s)", kind_id)
        return {}
    return {
        simplify(ligne["name"]): {"type": ligne.get("type"), "help": ligne.get("help")}
        for ligne in lignes or [] if ligne.get("name")
    }


def _entete(valeurs):
    """Une ligne d'identification du bâtiment, reprise du triplet s'il est lisible.

    Le triplet n'est pas une information que le modèle exploite ; il rend
    simplement le résumé citable tel quel dans un échange avec un
    administrateur.
    """
    morceaux = []
    for identifiant in reversed(L_identifiants):
        valeur = valeurs.get(simplify(identifiant))
        if valeur not in (None, ""):
            morceaux.append(f"{identifiant} : {valeur}")
    if not morceaux:
        return None
    return "Bâtiment — " + " / ".join(morceaux)
