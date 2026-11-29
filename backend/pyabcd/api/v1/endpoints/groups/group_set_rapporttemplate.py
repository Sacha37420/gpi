# -*- coding: utf-8 -*-
"""Le plan de rapport d'un groupe, en écriture. ADMIN requis.

Même moule que `group_set_globaltemplate.py` : colonne `TEXT` créée à la volée,
JSON stringifié, gardien avant l'enregistrement, avertissements rendus avec le
succès. Aucune migration n'est nécessaire.

**Pourquoi une colonne et non une clé de `globaltemplate`.** Le gardien du
tableau de bord valide une forme fermée (`additionalProperties: false`
partout) ; y glisser un objet d'une autre nature obligerait à desserrer cette
validation pour tout le monde. Un objet, un gardien.

**Les trois listes passées au gardien, et ce que leur absence veut dire.** Le
gardien distingue « liste inconnue » (`None`, il se tait) de « liste connue et
cet élément n'y est pas » (il refuse). Les trois lectures vivent dans
`group_catalogue` — `elements_du_tableau`, `kind_ids_du_groupe`,
`noms_de_colonnes` — et chacune documente son propre `None` ; celui du tableau
de bord est le plus facile à confondre avec une liste vide, et c'est là qu'il est
expliqué.
"""

import json
from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import JSONParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...display.guard import verifier_rapport
from .group_catalogue import elements_du_tableau, kind_ids_du_groupe, noms_de_colonnes


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'rapporttemplate'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'rapporttemplate': openapi.Schema(
                type=openapi.TYPE_STRING,
                description='JSON stringifié du plan de rapport (null pour réinitialiser)')
        }
    ),
    responses={
        200: openapi.Response(description="Plan de rapport mis à jour"),
        400: openapi.Response(description="Paramètre manquant, JSON invalide ou plan refusé"),
        401: openapi.Response(description="Admin requis")
    },
    tags=['Groupes']
)
@api_view(['POST'])
@parser_classes([JSONParser])
def set_group_rapport_template(request):
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'},
                            status=status.HTTP_401_UNAUTHORIZED)

    group_id = request.data.get('group_id')
    rapporttemplate = request.data.get('rapporttemplate')

    if not group_id:
        return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        group_id = int(group_id)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'INVALID_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)

    # Le groupe est lu avant le gardien : c'est lui qui donne les trois listes
    # — éléments du tableau de bord, méthodes, colonnes — sans lesquelles un
    # identifiant mal orthographié passerait sans un mot.
    try:
        DB = database("usergroup")
        groups = DB.get_rows_from_attr("id", group_id)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
    if not groups:
        return JsonResponse({'error': 'GROUP_NOT_FOUND'}, status=status.HTTP_400_BAD_REQUEST)

    avertissements = []
    if rapporttemplate is None:
        plan_str = None
    else:
        if isinstance(rapporttemplate, str):
            try:
                objet = json.loads(rapporttemplate)
            except json.JSONDecodeError:
                return JsonResponse({'error': 'INVALID_TEMPLATE_JSON'},
                                    status=status.HTTP_400_BAD_REQUEST)
            plan_str = rapporttemplate
        else:
            objet = rapporttemplate
            plan_str = json.dumps(rapporttemplate, ensure_ascii=False)

        erreurs, avertissements = verifier_rapport(
            objet,
            elements_tableau=elements_du_tableau(groups[0]),
            kinds=kind_ids_du_groupe(groups[0]),
            colonnes=noms_de_colonnes(groups[0]),
        )
        if erreurs:
            return JsonResponse(
                {'error': 'RAPPORT_INVALIDE', 'details': erreurs},
                status=status.HTTP_400_BAD_REQUEST,
            )

    try:
        available_cols = DB.get_columns()
        if 'rapporttemplate' not in available_cols:
            try:
                DB.set().add_column('rapporttemplate', 'TEXT')
            except Exception:
                pass
        DB.update_row(groups[0]['id'], {'rapporttemplate': plan_str})
        return JsonResponse(
            {'message': 'OK', 'avertissements': avertissements},
            status=status.HTTP_200_OK,
        )
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
