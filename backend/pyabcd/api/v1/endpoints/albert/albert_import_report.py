"""Rapport de fin d'import documentaire : remplissage et fiabilité, en JSON ou Excel."""

from django.http import HttpResponse, JsonResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.decorators import api_view

from ...documents import rapport_import
from ...Utils.autorized import autorization, current_email

TYPE_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@extend_schema(
    methods=["GET"],
    tags=["Albert"],
    summary="Rapport de remplissage et de fiabilité d'un import documentaire",
    parameters=[
        OpenApiParameter("import_id", str, required=True, description="Identifiant de l'import"),
        OpenApiParameter("group_id", int, required=True),
        OpenApiParameter("sortie", str, enum=["json", "xlsx"], description="Défaut : json"),
    ],
    responses={200: {"type": "object"}},
)
@api_view(["GET"])
def albert_import_report(request):
    import_id = request.GET.get("import_id")
    try:
        group_id = int(request.GET.get("group_id"))
    except (TypeError, ValueError):
        return JsonResponse({"error": "INVALID_PARAMETERS_FORMAT"}, status=status.HTTP_400_BAD_REQUEST)
    if not rapport_import.identifiant_valide(import_id):
        return JsonResponse({"error": "INVALID_IMPORT_ID"}, status=status.HTTP_400_BAD_REQUEST)

    email = current_email(request)
    A = autorization(email)
    if not A.group(group_id):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)
    if not A.contributeur():
        return JsonResponse({"error": "Accès refusé : rôle CONTRIBUTEUR requis"},
                            status=status.HTTP_403_FORBIDDEN)

    resumes = rapport_import.charger(import_id, group_id, email)
    if not resumes:
        return JsonResponse({"error": "RAPPORT_INTROUVABLE"}, status=status.HTTP_404_NOT_FOUND)

    # `sortie` et non `format` : Django REST réserve ce paramètre à la négociation.
    if request.GET.get("sortie") == "xlsx":
        reponse = HttpResponse(rapport_import.vers_excel(resumes), content_type=TYPE_XLSX)
        reponse["Content-Disposition"] = 'attachment; filename="rapport_import_albert.xlsx"'
        return reponse
    return JsonResponse(rapport_import.construire(resumes), status=status.HTTP_200_OK)
