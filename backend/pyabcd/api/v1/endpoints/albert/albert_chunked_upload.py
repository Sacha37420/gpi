"""
Dépôt fragmenté d'un document, puis extraction par Albert.

Trois appels : `init` ouvre une session, `chunk` dépose les fragments,
`complete` réassemble et lance le traitement de `albert_pdf_process`. Même
découpage que la famille Mistral — le front y envoie des fragments de 500 Ko
pour rester sous la limite de taille de requête des passerelles en amont.

**Deux différences avec la version Mistral**, et elles vont dans le même sens :

- `complete` n'exige **aucune clé** dans son corps. C'est celle que le navigateur
  joint à la requête, sinon celle du serveur ; une clé d'appel reste acceptée en
  option.
- Le groupe et l'email de l'appelant sont relus **depuis la session**, pas
  depuis la requête finale. L'autorisation est vérifiée à l'ouverture, et
  `complete` n'a donc pas à refaire confiance au client sur l'identité du
  groupe — ce que la version Mistral fait en reprenant `session["group_id"]`,
  conduite qu'on garde ici en la rendant explicite.
"""

import json
import logging

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser

from ...albert.cles import normaliser_email
from ...albert.ocr import MAX_SOURCE_BYTES
from ...documents import bureautique, rapport_import
from ...documents.chunked_upload import ChunkedUpload
from ...Utils.autorized import autorization, current_email
from .albert_document_bench import bench_document_bytes
from .albert_pdf_process import _cors_preflight_response, process_document_bytes

logger = logging.getLogger("pyabcd.albert")

UPLOADS = ChunkedUpload("albert", MAX_SOURCE_BYTES)

#: Ce qu'on fait du document assemblé. L'extraction alimente une saisie ; le
#: banc d'essai compare des modèles et n'écrit rien. Les deux partagent le
#: dépôt fragmenté, parce que c'est lui qui tient les gros fichiers sous la
#: limite de taille des passerelles en amont.
MODE_EXTRACTION = "extraction"
MODE_BANC = "banc"


def _session_d_un_autre(request, session_id):
    """Vrai si cette session de dépôt a été ouverte par un autre utilisateur.

    L'extraction s'exécute au nom de celui qui a ouvert la session : connaître
    l'identifiant d'une session ne doit pas suffire à lire son document, à la clore
    ni à y déposer des fragments.
    """
    session = UPLOADS.get(session_id)
    if not session:
        return False
    return normaliser_email(session.get("email")) != normaliser_email(current_email(request))


@extend_schema(
    methods=["POST"],
    tags=["Albert"],
    summary="Ouvre une session de dépôt fragmenté",
    request={
        "multipart/form-data": {
            "type": "object",
            "required": ["group_id", "total_chunks"],
            "properties": {
                "group_id": {"type": "integer"},
                "total_chunks": {"type": "integer"},
                "filename": {"type": "string", "description": "Nom d'origine, pour déduire le type du document"},
            },
        }
    },
    responses={200: {"type": "object", "properties": {"session_id": {"type": "string"}}}},
)
@api_view(["POST", "OPTIONS"])
@parser_classes([MultiPartParser, FormParser])
@csrf_exempt
def init_upload(request):
    if request.method == "OPTIONS":
        return _cors_preflight_response()

    group_id = request.POST.get("group_id")
    total_chunks = request.POST.get("total_chunks")
    if not group_id or not total_chunks:
        return JsonResponse({"error": "MISSING_PARAMETERS"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        group_id = int(group_id)
        total_chunks = int(total_chunks)
    except (ValueError, TypeError):
        return JsonResponse({"error": "INVALID_PARAMETERS_FORMAT"}, status=status.HTTP_400_BAD_REQUEST)

    email = current_email(request)
    A = autorization(email)
    if not A.group(group_id):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)
    if not A.contributeur():
        return JsonResponse({"error": "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)

    # Le format se vérifie **à l'ouverture**, pas à l'assemblage : refuser un
    # `.doc` après en avoir reçu vingt mégaoctets par morceaux, c'est faire
    # payer à l'utilisateur et au réseau une réponse qu'on connaissait d'avance.
    # Le portier est celui de `documents.bureautique`, pour que les deux points
    # d'entrée refusent exactement les mêmes fichiers.
    nom = request.POST.get("filename") or "document.pdf"
    refus = bureautique.refus_de_format(nom)
    if refus:
        return JsonResponse({"error": refus[0], "detail": refus[1]},
                            status=status.HTTP_400_BAD_REQUEST)

    session_id, erreur = UPLOADS.open_session(
        total_chunks,
        {
            "group_id": group_id,
            "email": email,
            "filename": nom,
        },
    )
    if erreur:
        return JsonResponse({"error": erreur}, status=status.HTTP_400_BAD_REQUEST)

    return JsonResponse({"session_id": session_id}, status=status.HTTP_200_OK)


@extend_schema(
    methods=["POST"],
    tags=["Albert"],
    summary="Dépose un fragment du document",
    request={
        "multipart/form-data": {
            "type": "object",
            "required": ["session_id", "chunk_index", "chunk"],
            "properties": {
                "session_id": {"type": "string"},
                "chunk_index": {"type": "integer", "description": "Index du fragment, à partir de 0"},
                "chunk": {"type": "string", "format": "binary"},
            },
        }
    },
    responses={200: {"type": "object", "properties": {"received": {"type": "integer"}, "total_received": {"type": "integer"}}}},
)
@api_view(["POST", "OPTIONS"])
@parser_classes([MultiPartParser, FormParser])
@csrf_exempt
def upload_chunk(request):
    if request.method == "OPTIONS":
        return _cors_preflight_response()

    session_id = request.POST.get("session_id")
    chunk_index = request.POST.get("chunk_index")
    chunk = request.FILES.get("chunk")

    if not session_id or chunk_index is None or not chunk:
        return JsonResponse({"error": "MISSING_PARAMETERS"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        chunk_index = int(chunk_index)
    except (ValueError, TypeError):
        return JsonResponse({"error": "INVALID_CHUNK_INDEX"}, status=status.HTTP_400_BAD_REQUEST)

    if _session_d_un_autre(request, session_id):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)

    info, erreur = UPLOADS.store_chunk(session_id, chunk_index, chunk)
    if erreur:
        return JsonResponse({"error": erreur}, status=status.HTTP_400_BAD_REQUEST)
    return JsonResponse(info, status=status.HTTP_200_OK)


@extend_schema(
    methods=["POST"],
    tags=["Albert"],
    summary="Réassemble le document et lance l'extraction, ou le banc d'essai",
    description=(
        "`mode=extraction` (défaut) : voir `process_albert_pdf`, même réponse, "
        "`records` compris — rôle CONTRIBUTEUR. `mode=banc` : voir "
        "`albert_document_bench`, le rapport de comparaison des modèles — rôle "
        "GESTIONNAIRE, parce que l'opération paie plusieurs extractions sans "
        "écrire aucune valeur."
    ),
    request={
        "multipart/form-data": {
            "type": "object",
            "required": ["session_id"],
            "properties": {
                "session_id": {"type": "string"},
                "albert_api_key": {"type": "string", "description": "Optionnel, si ALBERT_ALLOW_USER_KEY"},
                "allow_segmentation": {"type": "boolean"},
                "import_id": {"type": "string", "description": "`mode=extraction` : rattache ce fichier au rapport d'import"},
                "mode": {"type": "string", "enum": [MODE_EXTRACTION, MODE_BANC],
                         "description": f"Défaut : {MODE_EXTRACTION}"},
                "modeles": {"type": "string", "description": "`mode=banc` : modèles à comparer, séparés par des virgules"},
                "max_parts": {"type": "integer", "description": "`mode=banc` : enregistrements comparés"},
            },
        }
    },
    responses={200: {"type": "object", "description": "Identique à process_albert_pdf, ou à albert_document_bench en `mode=banc`"}},
)
@api_view(["POST", "OPTIONS"])
# JSON : c'est la forme sous laquelle `/v1/async/dispatch` rejoue la requête.
# L'extraction dépasse le délai des passerelles, elle passe donc par là.
@parser_classes([MultiPartParser, FormParser, JSONParser])
@csrf_exempt
def complete_upload(request):
    if request.method == "OPTIONS":
        return _cors_preflight_response()

    donnees = request.data if isinstance(request.data, dict) else {}
    session_id = donnees.get("session_id")
    if not session_id:
        return JsonResponse({"error": "MISSING_PARAMETERS"}, status=status.HTTP_400_BAD_REQUEST)

    # Avant l'assemblage, qui détruit la session : un tiers ne doit pas pouvoir la clore.
    if _session_d_un_autre(request, session_id):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)

    contenu, session, erreur = UPLOADS.assemble(session_id)
    if erreur:
        charge = {"error": erreur}
        if erreur == "MISSING_CHUNKS" and session:
            manquants = [i for i in range(session["total_chunks"]) if i not in session["received"]]
            charge["missing"] = manquants[:20]
        return JsonResponse(charge, status=status.HTTP_400_BAD_REQUEST)

    # L'autorisation a été vérifiée à l'ouverture de la session ; on la
    # revérifie ici, parce qu'un rôle peut avoir été retiré entre-temps et que
    # la session vit une heure.
    A = autorization(session.get("email"))
    if not A.group(session["group_id"]):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)

    segmentation = donnees.get("allow_segmentation")
    allow_segmentation = segmentation in (None, "") or str(segmentation).lower() not in ("false", "0", "no")
    mode = str(donnees.get("mode") or MODE_EXTRACTION).strip().lower()
    if mode not in (MODE_EXTRACTION, MODE_BANC):
        return JsonResponse({"error": "MODE_INCONNU"}, status=status.HTTP_400_BAD_REQUEST)

    # **Le rôle dépend du mode, et le mode n'est connu qu'ici.** L'extraction
    # alimente une saisie : CONTRIBUTEUR. Le banc d'essai paie trois
    # extractions pour n'écrire aucune valeur : c'est une décision d'outillage,
    # donc GESTIONNAIRE. Le même fichier déjà déposé ne doit pas permettre de
    # franchir ce seuil — d'où la vérification au moment de l'exécution, et non
    # à l'ouverture de la session.
    if mode == MODE_BANC:
        if not A.gestionnaire():
            return JsonResponse({"error": "Accès refusé : rôle GESTIONNAIRE requis"},
                                status=status.HTTP_403_FORBIDDEN)
        return bench_document_bytes(
            session["group_id"],
            contenu,
            filename=session.get("filename") or "document.pdf",
            modeles=donnees.get("modeles"),
            max_parts=donnees.get("max_parts"),
            allow_segmentation=allow_segmentation,
            user_email=session.get("email"),
        )

    if not A.contributeur():
        return JsonResponse({"error": "Accès refusé : rôle CONTRIBUTEUR requis"},
                            status=status.HTTP_403_FORBIDDEN)

    reponse = process_document_bytes(
        session["group_id"],
        contenu,
        filename=session.get("filename") or "document.pdf",
        api_key=donnees.get("albert_api_key") or None,
        allow_segmentation=allow_segmentation,
        user_email=session.get("email"),
    )
    _memoriser_pour_le_rapport(donnees.get("import_id"), session, reponse)
    return reponse


def _memoriser_pour_le_rapport(import_id, session, reponse):
    """Dépose le résumé du fichier. Un échec ici ne doit pas coûter l'extraction."""
    if not import_id:
        return
    try:
        resume = rapport_import.resume_reponse(
            session.get("filename") or "document.pdf",
            session["group_id"],
            session.get("email"),
            reponse.status_code,
            json.loads(reponse.content),
        )
        rapport_import.enregistrer(import_id, resume)
    except (OSError, TypeError, ValueError):
        logger.exception("rapport d'import : résumé non enregistré")
