"""
Extraction d'un document par Albert — remplace `endpoints/mistral/`.

Même service que `mistral_pdf_process.py`, trois différences qui comptent :

1. **Aucune clé à saisir à chaque appel.** C'est celle que le navigateur de
   l'utilisateur joint à sa requête s'il en a une, sinon la clé institutionnelle
   (`ALBERT_API_KEY`). Une clé d'appel reste acceptée si `ALBERT_ALLOW_USER_KEY`,
   pour imputer la consommation à un service précis ; elle prime alors sur les
   deux autres.
2. **Les valeurs sont prouvées avant d'être proposées** (`documents.extraction`)
   : chacune porte une citation du document, vérifiée, et ce qui n'est pas
   prouvé remonte dans `rejected` avec son motif au lieu d'être livré comme
   une donnée.
3. **Un document qui parle de plusieurs bâtiments est découpé**
   (`documents.splitting`) et chaque part traverse la chaîne séparément.
4. **Les classeurs et les documents Word ne passent pas par l'OCR.** Un
   `.xlsx` ou un `.docx` porte son texte en clair : `documents.bureautique` le
   convertit sur la machine, gratuitement, dans la forme exacte que rend
   l'OCR — mêmes marqueurs de page, tableaux en HTML. Tout ce qui suit la
   lecture est donc commun aux deux chemins, et `source_format` dit lequel a
   servi.

**Forme de la réponse.** `records` est toujours là, une entrée par
enregistrement. Quand il n'y en a qu'un — le cas courant —, `triplets`,
`values` et `match` sont aussi remplis à l'identique de l'ancienne réponse
Mistral, ce qui fait de cet endpoint un remplacement direct pour le front
existant. Quand il y en a plusieurs, ces trois champs restent **vides** et
`multi_record` vaut vrai : mieux vaut un front qui n'affiche rien et le dit
qu'un front qui attribue à un bâtiment les valeurs de vingt.

**Durée.** Un document à plusieurs parts, c'est un appel d'extraction par
part. Le front a tout intérêt à passer par `/v1/async/dispatch_file` plutôt
que d'attendre sur une requête synchrone, comme il le fait déjà pour les
calculs par lot.
"""

import logging

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, MultiPartParser

from ...albert import AlbertError
from ...albert.cles import client_pour
from ...albert.ocr import MAX_SOURCE_BYTES, ocr_text
from ...documents import bench, bureautique, comparaison, splitting
from ...documents.fields import (
    admin_kind_id,
    collect_fields,
    colonnes_du_groupe,
    restrict_to_columns,
)
from ...documents.matching import fuzzy_resolve_building, resolve_building
from ...Utils.autorized import autorization, current_email
from ...Utils.basic_extraction import Groups

logger = logging.getLogger("pyabcd.albert")

#: Plafond du nombre de parts réellement extraites dans une requête. Au-delà,
#: les parts surnuméraires sont rendues **détectées mais non traitées** plutôt
#: que silencieusement ignorées : un document de 200 bâtiments, c'est 200
#: appels d'extraction portant chacun le catalogue des champs, et l'utilisateur
#: doit décider de cette dépense, pas la découvrir sur sa facture.
DEFAULT_MAX_RECORDS = 25


def _max_records():
    return int(getattr(settings, "ALBERT_MAX_RECORDS", DEFAULT_MAX_RECORDS))


def _cors_preflight_response():
    response = JsonResponse({"status": "OK"}, status=200)
    response["Access-Control-Allow-Origin"] = "*"
    response["Access-Control-Allow-Methods"] = "POST, OPTIONS"
    response["Access-Control-Allow-Headers"] = "accept, accept-encoding, authorization, content-type, dnt, origin, user-agent, x-albert-key, x-csrftoken, x-requested-with, x-request-timeout"
    response["Access-Control-Max-Age"] = "86400"
    return response


@extend_schema(
    methods=["POST"],
    tags=["Albert"],
    summary="Lit un document par Albert et en extrait les valeurs prouvées",
    description=(
        "PDF et images : OCR par `/v1/ocr`. Classeurs (`.xlsx`, `.xlsm`) et documents "
        "Word (`.docx`) : convertis sur le serveur en texte et tableaux HTML, sans "
        "appel sortant ni facturation à la page. Puis, dans les deux cas : découpage "
        "si le document parle de plusieurs bâtiments, et extraction structurée dont "
        "chaque valeur porte une citation vérifiée contre le document. Les valeurs non "
        "prouvées sont rendues dans `rejected` avec leur motif, jamais dans `values`. "
        "Les formats binaires d'avant 2007 (`.doc`, `.xls`) sont refusés avec la "
        "conduite à tenir. Rôle CONTRIBUTEUR requis."
    ),
    request={
        "multipart/form-data": {
            "type": "object",
            "required": ["file", "group_id"],
            "properties": {
                "file": {"type": "string", "format": "binary",
                         "description": "PDF, image, .xlsx/.xlsm ou .docx"},
                "group_id": {"type": "integer"},
                "albert_api_key": {
                    "type": "string",
                    "description": (
                        "Optionnel : clé d'appel, si ALBERT_ALLOW_USER_KEY. Sinon, celle de "
                        "l'en-tête X-Albert-Key, ou à défaut celle du serveur."
                    ),
                },
                "allow_segmentation": {
                    "type": "boolean",
                    "description": "Autorise le découpage assisté quand aucun identifiant n'est imprimé par section (défaut : vrai).",
                },
            },
        }
    },
    responses={
        200: {
            "type": "object",
            "properties": {
                "records": {"type": "array", "description": "Un élément par enregistrement détecté"},
                "split_method": {"type": "string", "enum": ["identifiants", "segmentation", "document_entier"]},
                "multi_record": {"type": "boolean"},
                "records_detected": {"type": "integer"},
                "records_processed": {"type": "integer"},
                "triplets": {"type": "array", "description": "Rempli seulement si un seul enregistrement"},
                "values": {"type": "object", "description": "Rempli seulement si un seul enregistrement"},
                "match": {"type": "object", "description": "Rempli seulement si un seul enregistrement"},
                "rejected": {"type": "array", "description": "Valeurs écartées, avec leur motif"},
                "ocr_truncated": {"type": "boolean"},
                "source_format": {"type": "string", "enum": ["ocr", "xlsx", "docx"],
                                  "description": "D'où vient le texte soumis au modèle"},
                "source_pages": {"type": "array",
                                 "description": "Feuilles ou sections lues, pour un fichier converti"},
                "conversion_avertissements": {
                    "type": "array",
                    "description": (
                        "Codes : `FEUILLE_TRONQUEE:<nom>`, `FEUILLES_IGNOREES:<n>`, "
                        "`CLASSEUR_SANS_VALEURS_CALCULEES`. Une feuille tronquée doit se "
                        "voir : sans cela, elle se lit comme une absence de données."
                    ),
                },
                "usage": {"type": "object", "description": "Jetons, coût, kWh, kgCO2eq de l'ensemble des appels"},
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
def process_albert_pdf(request):
    if request.method == "OPTIONS":
        return _cors_preflight_response()

    group_id = request.POST.get("group_id")
    file = request.FILES.get("file")

    if not group_id or not file:
        return JsonResponse({"error": "MISSING_PARAMETERS"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        group_id = int(group_id)
    except (ValueError, TypeError):
        return JsonResponse({"error": "INVALID_GROUP_ID_FORMAT"}, status=status.HTTP_400_BAD_REQUEST)

    email = current_email(request)
    A = autorization(email)
    if not A.group(group_id):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)
    # Extraction documentaire : alimente la saisie, rôle CONTRIBUTEUR.
    if not A.contributeur():
        return JsonResponse({"error": "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)

    nom = (file.name or "document.pdf")
    refus = bureautique.refus_de_format(nom)
    if refus:
        return JsonResponse({"error": refus[0], "detail": refus[1]},
                            status=status.HTTP_400_BAD_REQUEST)
    if file.size > MAX_SOURCE_BYTES:
        return JsonResponse({"error": "FILE_TOO_LARGE"}, status=status.HTTP_400_BAD_REQUEST)

    allow_segmentation = (request.POST.get("allow_segmentation") or "true").lower() not in ("false", "0", "no")

    return process_document_bytes(
        group_id,
        file.read(),
        filename=nom,
        api_key=request.POST.get("albert_api_key") or None,
        allow_segmentation=allow_segmentation,
        user_email=email,
    )


def process_document_bytes(group_id, content, *, filename="document.pdf", api_key=None,
                           allow_segmentation=True, user_email=None):
    """Cœur du traitement, réutilisable par l'upload par morceaux.

    Même rôle que `mistral_pdf_process.process_pdf_bytes`, avec le découpage
    en plus. Rend directement une `JsonResponse` pour que les deux points
    d'entrée — fichier direct et upload fragmenté — partagent la mise en forme
    des erreurs.
    """
    refus = bureautique.refus_de_format(filename)
    if refus:
        return JsonResponse({"error": refus[0], "detail": refus[1]},
                            status=status.HTTP_400_BAD_REQUEST)

    source_format = bureautique.format_de(filename)
    avertissements = []

    # Un classeur et un document Word se convertissent **ici**, sans appel
    # sortant : leur texte est en clair, et l'OCR le ferait payer à la page en
    # perdant la frontière des cellules. La conversion rend la même forme que
    # l'OCR — mêmes marqueurs de page, tableaux en HTML — donc tout ce qui
    # suit est commun aux deux chemins.
    if bureautique.est_bureautique(filename):
        try:
            texte, pages_lues, avertissements = bureautique.vers_texte(content, filename)
        except bureautique.ConversionImpossible as exc:
            logger.warning("conversion %s refusée : %s — %s", filename, exc.code, exc.detail)
            return JsonResponse({"error": exc.code, "detail": exc.detail},
                                status=status.HTTP_400_BAD_REQUEST)
        if not (texte or "").strip():
            # Un classeur jamais ouvert par un tableur ne porte que ses
            # formules : ce n'est pas un classeur vide, et le dire évite une
            # heure de recherche à l'utilisateur.
            code = (bureautique.SANS_VALEURS_CALCULEES
                    if bureautique.SANS_VALEURS_CALCULEES in avertissements
                    else "DOCUMENT_SANS_TEXTE")
            return JsonResponse({"error": code, "avertissements": avertissements},
                                status=status.HTTP_400_BAD_REQUEST)
        label_source = ("Classeur converti en tableaux HTML" if source_format == "xlsx"
                        else "Document converti en HTML")
    else:
        texte = None
        pages_lues = []
        label_source = "Document OCRisé"

    mime = "application/pdf"
    bas = filename.lower()
    if bas.endswith(".png"):
        mime = "image/png"
    elif bas.endswith((".jpg", ".jpeg")):
        mime = "image/jpeg"

    try:
        with client_pour(user_email, api_key=api_key) as client:
            # 1. OCR du document — seulement si le texte n'est pas déjà là.
            if texte is None:
                texte, pages_lues, _usage_ocr = ocr_text(
                    client, content, filename=filename, mime=mime)
            if not (texte or "").strip():
                return JsonResponse({"error": "EMPTY_OCR_RESULT"}, status=status.HTTP_400_BAD_REQUEST)

            # 2. Le document parle-t-il de plusieurs bâtiments ?
            parts, split_method = splitting.split_into_records(
                client, texte, allow_segmentation=allow_segmentation
            )
            if not parts:
                return JsonResponse({"error": "EMPTY_OCR_RESULT"}, status=status.HTTP_400_BAD_REQUEST)

            # 3. Champs proposés — identiques pour toutes les parts, collectés une fois.
            kind_id_admin = admin_kind_id()
            if kind_id_admin is None:
                return JsonResponse(
                    {"error": "KIND_EVALUATION_ADMINISTRATIVE_INTROUVABLE"},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )
            fields = collect_fields(kind_id_admin)
            noms_du_parc = [c["name"] for c in
                            restrict_to_columns(fields, colonnes_du_groupe(group_id))]

            plafond = _max_records()
            a_traiter = parts[:plafond]
            group = Groups(group_id)

            # 4. Extraction par chaque modèle, sur le même texte et le même
            # découpage. Une panne ne coûte que l'appel concerné ; le fichier
            # n'échoue que si aucun modèle n'a répondu sur aucun bâtiment.
            modeles = bench.modeles_a_comparer(client)
            extraction = bench.extraire_tout(
                client, a_traiter, fields, modeles,
                source_label=label_source,
                # Appelé depuis les fils de l'extraction : `jumeau` reprend la clé
                # déjà résolue, là où `client_pour` y rouvrirait une connexion.
                nouveau_client=client.jumeau,
                parallelisme=_parallelisme(),
            )
            if not extraction["extraits"] and extraction["premiere_erreur"]:
                raise extraction["premiere_erreur"]

            records = []
            rejets_globaux = []
            for part in a_traiter:
                record = comparaison.consolider_part(part, modeles, fields, extraction, noms_du_parc)
                rattachement = record.pop("rattachement")
                if record["statut"] == "ok":
                    record["match"] = _resolve(group, rattachement, kind_id_admin, record["triplets"])
                records.append(record)
                rejets_globaux.extend(record["rejected"])

            actifs = [m for m in modeles if any((p["index"], m) in extraction["extraits"]
                                                for p in a_traiter)]
            usage_total = client.usage
            for usage in extraction["usages"].values():
                usage_total = usage_total + usage

            non_traitees = [
                {"index": p["index"], "pages": p["pages"], "intitule": p["intitule"]}
                for p in parts[plafond:]
            ]

            reponse = {
                "records": records,
                "records_detected": len(parts),
                "records_processed": len(records),
                "records_skipped": non_traitees,
                "split_method": split_method,
                "multi_record": len(parts) > 1,
                "ocr_truncated": bool(extraction["tronquees"]),
                "rejected": rejets_globaux,
                "usage": usage_total.as_dict(),
                "comparaison": {
                    "modeles": bench._etat_des_modeles(
                        modeles, actifs, extraction["usages"],
                        extraction["erreurs"], extraction["tronquees"],
                    ),
                    "champs_du_parc": len(noms_du_parc),
                    "avertissements": bench._avertissements(
                        modeles, actifs, extraction["tronquees"], extraction["erreurs"],
                    ),
                },
                # D'où vient le texte, et ce que la conversion a dû sacrifier :
                # une feuille tronquée ou ignorée doit se voir, sinon elle se
                # lit comme une absence de données.
                "source_format": source_format,
                "source_pages": pages_lues if source_format != "ocr" else [],
                "conversion_avertissements": avertissements,
            }

            # Compatibilité avec le contrat Mistral : les champs plats ne sont
            # remplis que s'il n'y a qu'un enregistrement. Les remplir depuis
            # le premier d'un lot attribuerait ses valeurs à tout le document.
            if len(parts) == 1 and records:
                reponse["triplets"] = records[0]["triplets"]
                reponse["values"] = records[0]["values"]
                reponse["match"] = records[0]["match"]
            else:
                reponse["triplets"] = []
                reponse["values"] = {}
                reponse["match"] = None

            if non_traitees:
                reponse["message"] = (
                    f"{len(parts)} enregistrements détectés, {len(records)} traités "
                    f"(plafond ALBERT_MAX_RECORDS={plafond}). Les autres sont listés dans "
                    "« records_skipped » : relancer sur les pages concernées, ou relever le plafond."
                )

            return JsonResponse(reponse, status=status.HTTP_200_OK)

    except AlbertError as exc:
        logger.warning("albert extraction erreur=%s detail=%s", exc.code, exc.detail)
        return JsonResponse(exc.as_payload(), status=exc.http_status)


def _parallelisme():
    return max(1, int(getattr(settings, "ALBERT_EXTRACTION_PARALLEL", 4)))


def _resolve(group, values, kind_id_admin, triplets=()):
    """Résolution du bâtiment : identifiants lus, paliers exacts, puis repli flou."""
    try:
        match = resolve_building(group, values, kind_id_admin, triplets)
    except Exception as e:
        logger.exception("Erreur résolution du bâtiment")
        return {"status": "no_match", "strategy": "none", "candidates_count": 0, "debug": f"resolve: {e}"}

    if match.get("status") != "no_match":
        return match

    try:
        fuzzy_match, fuzzy_debug = fuzzy_resolve_building(group, values, kind_id_admin)
        if fuzzy_match:
            return fuzzy_match
        match["debug"] = f"fuzzy: {fuzzy_debug}"
    except Exception as e:
        logger.exception("Erreur résolution floue du bâtiment")
        match["debug"] = f"fuzzy exception: {e}"
    return match
