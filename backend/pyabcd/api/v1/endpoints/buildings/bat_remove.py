from django.db import transaction
from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.calculation_errors_store import TABLE_SUFFIX as ERRORS_SUFFIX
from ...enrichment.provenance import TABLE_SUFFIX as PROVENANCE_SUFFIX
from .....thermal_balance.cleanup import on_bats_deleted
from ...transversalite import perimetres
from ...transversalite.projection import projeter_sans_echec

# Tables du groupe partageant l'id d'enregistrement de la table inputs.
# L'ordre est important : les tables dérivées sont vidées avant la table inputs
# pour ne jamais laisser de lignes orphelines si une suppression échoue.
# Erreurs de calcul et provenance en font partie (transversalité, lot 10) :
# laissées, elles restaient attachées à un id que l'import par lots peut
# redonner (`Bats.add_lines_batch` numérote depuis MAX(id) + 1, donc réemploie
# l'id d'une ligne supprimée en fin de table) — une provenance « projetée » ou
# des erreurs de calcul sur un enregistrement neuf.
GROUP_TABLE_SUFFIXES = ["indicators", "default", ERRORS_SUFFIX, PROVENANCE_SUFFIX, "inputs"]

group_id_param = openapi.Parameter(
    name='group_id',
    in_=openapi.IN_QUERY,
    description='ID du groupe propriétaire des enregistrements',
    type=openapi.TYPE_INTEGER,
    required=True
)
bat_id_param = openapi.Parameter(
    name='bat_id',
    in_=openapi.IN_QUERY,
    description="Id SQL de l'enregistrement dans la table <groupe>inputs",
    type=openapi.TYPE_INTEGER,
    required=False
)
bat_ids_param = openapi.Parameter(
    name='bat_ids',
    in_=openapi.IN_QUERY,
    description="Ids SQL séparés par des virgules (alternative à bat_id pour une suppression multiple)",
    type=openapi.TYPE_STRING,
    required=False
)


def parse_bat_ids(raw_single, raw_multiple):
    """Construit la liste dédoublonnée des ids SQL à supprimer.

    Retourne None si une des valeurs fournies n'est pas un entier.
    """
    raw_values = []
    if raw_multiple:
        raw_values.extend(str(raw_multiple).split(','))
    if raw_single:
        raw_values.append(raw_single)
    bat_ids = []
    for raw_value in raw_values:
        raw_value = str(raw_value).strip()
        if not raw_value:
            continue
        try:
            bat_id = int(raw_value)
        except ValueError:
            return None
        if bat_id not in bat_ids:
            bat_ids.append(bat_id)
    return bat_ids


@swagger_auto_schema(
    method='delete',
    operation_description=(
        "Supprime un ou plusieurs enregistrements d'un groupe à partir de leur id SQL "
        "(celui retourné par /v1/batlist). L'enregistrement est retiré des tables "
        "inputs, indicators et default du groupe."
    ),
    manual_parameters=[group_id_param, bat_id_param, bat_ids_param],
    responses={
        200: openapi.Response(
            description="Enregistrement(s) supprimé(s) avec succès",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'message': openapi.Schema(type=openapi.TYPE_STRING),
                    'deleted_count': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'deleted_ids': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_INTEGER)
                    ),
                    'unknown_ids': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_INTEGER)
                    ),
                    'thermal_studies_deleted': openapi.Schema(type=openapi.TYPE_INTEGER),
                    'thermal_studies_updated': openapi.Schema(type=openapi.TYPE_INTEGER)
                }
            )
        ),
        400: openapi.Response(
            description="Erreur dans la requête",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        401: openapi.Response(
            description="Utilisateur non autorisé",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        )
    },
    tags=['Bâtiments']
)

@api_view(['DELETE'])
def remove_batiment(request):
    A = autorization(request.user.get("email"))
    group_id = request.GET.get('group_id')
    bat_ids = parse_bat_ids(request.GET.get('bat_id'), request.GET.get('bat_ids'))
    if bat_ids is None:
        return JsonResponse(
            {'error': 'INVALID_BAT_ID'},
            status=status.HTTP_400_BAD_REQUEST
        )
    if not group_id or not bat_ids:
        return JsonResponse(
            {'error': 'MISSING_PARAMETERS'},
            status=status.HTTP_400_BAD_REQUEST
        )
    try:
        group_id = int(group_id)
    except ValueError:
        return JsonResponse(
            {'error': 'INVALID_GROUP_ID'},
            status=status.HTTP_400_BAD_REQUEST
        )
    if not A.group(group_id):
        return JsonResponse(
            {'error': 'Utilisateur non autorisé'},
            status=status.HTTP_401_UNAUTHORIZED
        )
    # Suppression de bâtiments : réservée au rôle GESTIONNAIRE.
    if not A.gestionnaire():
        return JsonResponse(
            {'error': "Accès refusé : rôle GESTIONNAIRE requis"},
            status=status.HTTP_403_FORBIDDEN
        )
    DB_group = database("usergroup")
    group = DB_group.get_rows_from_attr("id", group_id)
    if not group or "tablename" not in group[0]:
        return JsonResponse(
            {'error': 'GROUPE_INCONNU'},
            status=status.HTTP_400_BAD_REQUEST
        )
    group_basename = group[0]["tablename"]
    DB_inputs = database(f"{group_basename}inputs")
    if not DB_inputs.check().exist():
        return JsonResponse(
            {'error': 'GROUPE_INCONNU'},
            status=status.HTTP_400_BAD_REQUEST
        )
    # Seuls les ids réellement présents dans la table inputs du groupe sont supprimés :
    # c'est ce qui garantit qu'on ne touche jamais à un enregistrement d'un autre groupe.
    existing_rows = DB_inputs.get_rows_from_attr("id", bat_ids)
    existing_ids = [row['id'] for row in existing_rows]
    # Sites touchés, relevés avant la suppression : leurs colonnes réservées
    # (agrégats de site, bâtiments attendus, études supprimées) seront reprojetées.
    colonne_site = perimetres.colonnes_du_triplet()[2]
    sites_touches = sorted({site for site in (perimetres.identifiant(row.get(colonne_site))
                                              for row in existing_rows) if site})
    unknown_ids = [bat_id for bat_id in bat_ids if bat_id not in existing_ids]
    if not existing_ids:
        return JsonResponse(
            {'error': 'BATIMENT_INCONNU'},
            status=status.HTTP_400_BAD_REQUEST
        )
    # Une seule transaction pour le nettoyage et la suppression : si une table du
    # groupe refuse la suppression, les études thermiques ne doivent pas avoir
    # été modifiées pour des lignes finalement toujours là. CurrentUserMiddleware
    # ouvre déjà une transaction par requête authentifiée ; ce bloc rend la
    # garantie indépendante de lui.
    with transaction.atomic():
        # Avant la boucle : les études thermiques dérivent des lignes d'inputs,
        # elles se nettoient donc avant elles, comme les autres tables dérivées.
        thermal = on_bats_deleted(group_id, existing_ids)
        for suffix in GROUP_TABLE_SUFFIXES:
            DB_table = database(f"{group_basename}{suffix}")
            if not DB_table.check().exist():
                continue
            DB_table.remove().delete_rows_where([["id", "IN", tuple(existing_ids)]])
    # Après la suppression, et hors de son bloc : les agrégats de site doivent
    # se calculer sans les lignes retirées, et une projection qui échoue ne
    # doit pas annuler la suppression (transversalité, § 7.3).
    _rapport, avertissement = projeter_sans_echec(group_id, sites=sites_touches,
                                                  contexte="suppression de lignes")
    return JsonResponse(
        {
            'message': f"{len(existing_ids)} enregistrement(s) supprimé(s) avec succès",
            'deleted_count': len(existing_ids),
            'deleted_ids': existing_ids,
            'unknown_ids': unknown_ids,
            # Études du module « Bilan thermique » touchées par la suppression :
            # supprimées (plus aucune ligne) ou conservées et marquées à revoir.
            'thermal_studies_deleted': thermal['studies_deleted'],
            'thermal_studies_updated': thermal['studies_updated'],
            'warnings': [avertissement] if avertissement else [],
        },
        status=status.HTTP_200_OK
    )
