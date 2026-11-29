"""
Banc d'essai : comparer trois modèles de la DINUM sur un même document.

**Rôle GESTIONNAIRE**, et non CONTRIBUTEUR : l'opération paie trois
extractions pour n'écrire aucune valeur. Ce n'est pas un geste de saisie, c'est
une mesure — et c'est à celui qui décide du modèle de la demander.

**Rien n'est écrit, ni proposé à l'écriture.** La réponse est un rapport : où
les modèles se contredisent, et combien de champs chacun remplit. Le choix du
modèle revient à la personne, qui épingle ensuite `ALBERT_MODEL_TEXT`. Voir
[documents/bench.py](../../documents/bench.py) pour ce que le rapport mesure —
et surtout pour ce qu'il ne mesure pas : l'unanimité de trois modèles n'est pas
la vérité.

**Une lecture, un découpage, trois extractions.** Le document est OCRisé ou
converti une fois, découpé une fois, et seule l'extraction est répétée. Sans
quoi la facture à la page serait triplée et les modèles ne liraient plus le
même texte.
"""

import logging

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, MultiPartParser

from ...albert import AlbertError
from ...albert.cles import client_pour
from ...albert.ocr import MAX_SOURCE_BYTES, ocr_text
from ...documents import bench, bureautique, splitting
from ...documents.fields import (
    admin_kind_id,
    collect_fields,
    colonnes_du_groupe,
    restrict_to_columns,
)
from ...Utils.autorized import autorization, current_email
from .albert_pdf_process import _cors_preflight_response

logger = logging.getLogger("pyabcd.albert")

#: Parts réellement comparées. Le coût est de `parts × modèles` extractions :
#: un document de vingt-cinq enregistrements et trois modèles, c'est
#: soixante-quinze appels. Trois parts suffisent à voir une dispersion ; au-delà,
#: c'est à l'utilisateur de le demander explicitement.
MAX_PARTS_BANC = 3


@extend_schema(
    methods=["POST"],
    tags=["Albert"],
    summary="Compare plusieurs modèles sur un même document et rend un rapport",
    description=(
        "Lit le document une fois (OCR, ou conversion locale pour un classeur ou un "
        ".docx), le découpe une fois, puis répète la seule extraction avec chaque "
        "modèle. Rend un rapport en deux parties : les **incohérences** par donnée "
        "d'entrée et par enregistrement — avec les citations et les libellés source de "
        "chaque modèle —, puis le **taux de remplissage** par donnée d'entrée et par "
        "enregistrement, avec l'union et l'intersection des modèles.\n\n"
        "**Aucune valeur n'est écrite.** Le rapport ne désigne pas de gagnant : "
        "l'unanimité de trois modèles n'est pas une preuve de justesse. Rôle "
        "GESTIONNAIRE requis."
    ),
    request={
        "multipart/form-data": {
            "type": "object",
            "required": ["file", "group_id"],
            "properties": {
                "file": {"type": "string", "format": "binary",
                         "description": "PDF, image, .xlsx/.xlsm ou .docx"},
                "group_id": {"type": "integer"},
                "modeles": {
                    "type": "string",
                    "description": (
                        "Noms de modèles séparés par des virgules. Par défaut : les "
                        "trois premiers modèles de génération du catalogue, dans "
                        "l'ordre déterministe qui sert aussi au choix automatique — "
                        "donc le modèle de production et ses deux suivants."
                    ),
                },
                "max_parts": {
                    "type": "integer",
                    "description": f"Enregistrements comparés (défaut : {MAX_PARTS_BANC}).",
                },
                "allow_segmentation": {"type": "boolean"},
            },
        }
    },
    responses={
        200: {
            "type": "object",
            "properties": {
                "modeles": {"type": "array", "description": "Par modèle : a-t-il répondu, ses erreurs, son usage"},
                "denominateurs": {"type": "object", "description": "Champs soumis, champs du parc, enregistrements"},
                "incoherences": {"type": "object", "description": "`par_enregistrement` et `par_champ`, classé par dispersion"},
                "remplissage": {"type": "object", "description": "`par_champ`, `par_enregistrement`, `global` — avec union et intersection"},
                "avertissements": {"type": "array", "items": {"type": "string"}},
                "source_format": {"type": "string", "enum": ["ocr", "xlsx", "docx"]},
                "split_method": {"type": "string"},
            },
        },
        400: {"type": "object", "properties": {"error": {"type": "string"}}},
        401: {"type": "object", "properties": {"error": {"type": "string"}}},
        403: {"type": "object", "properties": {"error": {"type": "string"}}},
        502: {"type": "object", "properties": {"error": {"type": "string"}}},
    },
)
@api_view(["POST", "OPTIONS"])
@parser_classes([MultiPartParser, FormParser])
@csrf_exempt
def albert_document_bench(request):
    if request.method == "OPTIONS":
        return _cors_preflight_response()

    group_id = request.POST.get("group_id")
    fichier = request.FILES.get("file")
    if not group_id or not fichier:
        return JsonResponse({"error": "MISSING_PARAMETERS"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        group_id = int(group_id)
    except (ValueError, TypeError):
        return JsonResponse({"error": "INVALID_GROUP_ID_FORMAT"}, status=status.HTTP_400_BAD_REQUEST)

    email = current_email(request)
    A = autorization(email)
    if not A.group(group_id):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)
    # Trois extractions payées pour aucune écriture : c'est une décision
    # d'outillage, pas un geste de saisie.
    if not A.gestionnaire():
        return JsonResponse({"error": "Accès refusé : rôle GESTIONNAIRE requis"},
                            status=status.HTTP_403_FORBIDDEN)

    nom = fichier.name or "document.pdf"
    refus = bureautique.refus_de_format(nom)
    if refus:
        return JsonResponse({"error": refus[0], "detail": refus[1]},
                            status=status.HTTP_400_BAD_REQUEST)
    if fichier.size > MAX_SOURCE_BYTES:
        return JsonResponse({"error": "FILE_TOO_LARGE"}, status=status.HTTP_400_BAD_REQUEST)

    return bench_document_bytes(
        group_id,
        fichier.read(),
        filename=nom,
        modeles=request.POST.get("modeles"),
        max_parts=request.POST.get("max_parts"),
        allow_segmentation=(request.POST.get("allow_segmentation") or "true").lower()
        not in ("false", "0", "no"),
        user_email=email,
    )


def bench_document_bytes(group_id, contenu, *, filename="document.pdf", modeles=None,
                         max_parts=None, allow_segmentation=True, user_email=None):
    """Cœur du banc, réutilisable par l'upload fragmenté.

    Le front dépose par morceaux de 500 Ko — c'est ce qui le tient sous la
    limite de taille des passerelles en amont. Le banc partage donc ce chemin
    au lieu d'un POST direct qui échouerait sur un gros PDF.
    """
    refus = bureautique.refus_de_format(filename)
    if refus:
        return JsonResponse({"error": refus[0], "detail": refus[1]},
                            status=status.HTTP_400_BAD_REQUEST)

    demandes = [m.strip() for m in (modeles or "").split(",") if m.strip()]
    try:
        max_parts = int(max_parts or MAX_PARTS_BANC)
    except (ValueError, TypeError):
        max_parts = MAX_PARTS_BANC
    nom = filename

    kind_admin = admin_kind_id()
    if kind_admin is None:
        return JsonResponse({"error": "KIND_EVALUATION_ADMINISTRATIVE_INTROUVABLE"},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    champs = collect_fields(kind_admin)
    # Les champs soumis sont ceux de la production — toutes les méthodes — pour
    # que le rapport prédise ce que la production fera. Les **taux**, eux,
    # portent sur les colonnes que le parc possède vraiment : un taux de
    # remplissage calculé sur 372 champs dont le groupe n'en porte que soixante
    # ne voudrait rien dire.
    applicables = [c["name"] for c in restrict_to_columns(champs, colonnes_du_groupe(group_id))]

    try:
        texte, source_format, label = _lire(contenu, nom)
    except bureautique.ConversionImpossible as exc:
        return JsonResponse({"error": exc.code, "detail": exc.detail},
                            status=status.HTTP_400_BAD_REQUEST)

    try:
        with client_pour(user_email) as client:
            if texte is None:
                texte, _pages, _usage = ocr_text(client, contenu, filename=nom,
                                                 mime=_mime(nom))
            if not (texte or "").strip():
                return JsonResponse({"error": "EMPTY_OCR_RESULT"},
                                    status=status.HTTP_400_BAD_REQUEST)

            modeles = bench.modeles_a_comparer(client, demandes)
            parts, split_method = splitting.split_into_records(
                client, texte, allow_segmentation=allow_segmentation)
            if not parts:
                return JsonResponse({"error": "EMPTY_OCR_RESULT"},
                                    status=status.HTTP_400_BAD_REQUEST)

            retenues = parts[:max(1, max_parts)]
            rapport = bench.comparer(client, retenues, champs, modeles,
                                     noms_applicables=applicables,
                                     source_label=label)
    except AlbertError as exc:
        logger.warning("banc d'essai : %s — %s", exc.code, exc.detail)
        return JsonResponse(exc.as_payload(), status=exc.http_status)

    rapport["source_format"] = source_format
    rapport["split_method"] = split_method
    rapport["enregistrements_detectes"] = len(parts)
    if len(parts) > len(retenues):
        rapport["avertissements"].append(
            f"{len(parts)} enregistrements détectés, {len(retenues)} comparés "
            f"(max_parts). Le coût est de « parts × modèles » extractions : "
            "relever ce plafond délibérément, pas par défaut."
        )
    return JsonResponse(rapport, status=status.HTTP_200_OK)


def _lire(contenu, nom):
    """Rend `(texte_ou_None, source_format, libellé de source)`.

    `None` signifie « il faudra l'OCR » : la conversion locale, elle, a déjà
    tout le texte.
    """
    source_format = bureautique.format_de(nom)
    if bureautique.est_bureautique(nom):
        texte, _pages, _avertissements = bureautique.vers_texte(contenu, nom)
        label = ("Classeur converti en tableaux HTML" if source_format == "xlsx"
                 else "Document converti en HTML")
        return texte, source_format, label
    return None, source_format, "Document OCRisé"


def _mime(nom):
    bas = (nom or "").lower()
    if bas.endswith(".png"):
        return "image/png"
    if bas.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    return "application/pdf"
