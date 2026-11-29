from django.http import JsonResponse
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.Text import simplify
from ...Utils.identifiants import L_identifiants
from ...Utils.autorized import AccessKeyAuth
from ...Utils.access_key_decorator import get_bat_id_from_key
from ...transversalite.catalogue import CODE_REFUS_ECRITURE, refus_d_ecriture
from ...enrichment import provenance as prov
from .value_set import _recalculate_all_indicators
from django.db import transaction
import logging

logger = logging.getLogger(__name__)


@swagger_auto_schema(
    method='post',
    manual_parameters=[
        openapi.Parameter(
            name='access_key',
            in_=openapi.IN_QUERY,
            description='Clé d\'accès pour identifier le bâtiment',
            type=openapi.TYPE_STRING,
            required=True
        )
    ],
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['param_name', 'value'],
        properties={
            'param_name': openapi.Schema(type=openapi.TYPE_STRING, description='Nom du paramètre à modifier'),
            'value': openapi.Schema(type=openapi.TYPE_STRING, description='Nouvelle valeur du paramètre'),
            'target': openapi.Schema(
                type=openapi.TYPE_STRING,
                enum=['real', 'potential'],
                default='real',
                description='Cible de la modification: "real" pour le bâtiment réel (défaut), "potential" pour le bâtiment potentiel (avec suffixe _POT)'
            ),
            'recalculate': openapi.Schema(
                type=openapi.TYPE_BOOLEAN,
                default=True,
                description='Recalculer les indicateurs après la mise à jour (défaut: true), comme /v1/valueset'
            )
        }
    ),
    responses={
        200: openapi.Response(
            description="Valeur du paramètre modifiée avec succès et indicateurs recalculés",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'success': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'recalculation': openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        properties={
                            'status': openapi.Schema(
                                type=openapi.TYPE_STRING,
                                description="all_success, partial_success, all_failed, "
                                            "error, skipped (recalculate=false), ou "
                                            "not_needed — aucune méthode de calcul du "
                                            "groupe ne lit la colonne modifiée"),
                            'calculations_attempted': openapi.Schema(
                                type=openapi.TYPE_INTEGER,
                                description="Nombre de méthodes recalculées : celles du "
                                            "groupe qui dépendent de la colonne modifiée"),
                            'calculations_successful': openapi.Schema(type=openapi.TYPE_INTEGER),
                            'calculations_failed': openapi.Schema(type=openapi.TYPE_INTEGER),
                            'success_rate': openapi.Schema(type=openapi.TYPE_NUMBER),
                            'kind_ids': openapi.Schema(
                                type=openapi.TYPE_ARRAY,
                                items=openapi.Items(type=openapi.TYPE_INTEGER),
                                description="Les méthodes effectivement recalculées")
                        }
                    )
                }
            )
        ),
        400: openapi.Response(
            description="Erreur dans la requête",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        ),
        401: openapi.Response(
            description="Clé d'accès invalide ou expirée",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        ),
        403: openapi.Response(
            description="Modification du triplet d'identification, ou d'une colonne réservée (COLONNE_RESERVEE), interdite",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING),
                    'message': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        404: openapi.Response(
            description="Aucun enregistrement (réel ou potentiel) ne porte le triplet de la clé",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        ),
        429: openapi.Response(
            description="Trop de tentatives - Rate limit dépassé",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        )
    },
    tags=['Values - Public']
)
@api_view(['POST'])
@authentication_classes([])  # Pas d'authentification JWT
@permission_classes([])      # Pas de permissions requises
def set_value_public(request):
    """
    Modifie la valeur d'un paramètre pour un bâtiment identifié par la clé
    d'accès, puis recalcule les indicateurs — exactement comme /v1/valueset
    pour un utilisateur connecté, à ceci près que le bâtiment n'est pas donné
    par son id mais par le triplet de la clé.

    Le triplet est résolu par get_bat_id_from_key, le même chemin que la
    lecture publique (valuebuildingvalues). Le recalcul est celui de
    value_set.py, importé plutôt que recopié : une copie locale appelait
    calculateForce avec un entier au lieu d'une liste, et chaque recalcul
    échouait silencieusement.
    """
    try:
        access_key = request.GET.get('access_key')

        if not access_key:
            return JsonResponse(
                {'error': 'MISSING_ACCESS_KEY'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Authentification avec rate limiting
        ip_address = request.META.get('REMOTE_ADDR')
        success, data, http_status = AccessKeyAuth.authenticate(access_key, ip_address)

        if not success:
            return JsonResponse(
                {'error': data},
                status=http_status
            )

        key_info = data
        group_id = key_info.get('group_id')
        id_site = key_info.get('id_site')
        id_batiment = key_info.get('id_batiment')
        id_section = key_info.get('id_section')

        # Récupération des paramètres
        data = request.data if hasattr(request, 'data') else request.POST
        param_name_original = data.get('param_name')
        param_name = simplify(param_name_original) if param_name_original else None
        value = data.get('value')
        target = data.get('target', 'real')  # 'real' par défaut
        recalculate = str(data.get('recalculate', 'true')).lower() not in ('false', '0', 'no')

        if not param_name or value is None:
            return JsonResponse(
                {'error': 'MISSING_PARAMETERS'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if target not in ['real', 'potential']:
            return JsonResponse(
                {'error': 'INVALID_TARGET', 'message': 'Le paramètre target doit être "real" ou "potential"'},
                status=status.HTTP_400_BAD_REQUEST
            )

        DB_group = database("usergroup")
        group = DB_group.get_rows_from_attr("id", group_id)

        if not group or "tablename" not in group[0]:
            return JsonResponse(
                {'error': 'GROUPE_INCONNU'},
                status=status.HTTP_400_BAD_REQUEST
            )

        group_basename = group[0]["tablename"]

        potential = (target == 'potential')
        suffixe = "_POT" if potential else ""
        triplet_cible = f"{id_site}{suffixe}/{id_batiment}{suffixe}/{id_section}{suffixe}"
        target_label = "POTENTIEL" if potential else "RÉEL"

        bat_id_serial = get_bat_id_from_key(key_info, potential=potential)
        if bat_id_serial is None:
            if potential:
                return JsonResponse(
                    {'error': 'BATIMENT_POTENTIEL_NON_TROUVE', 'message': f'Le bâtiment potentiel {triplet_cible} n\'existe pas dans ce groupe'},
                    status=status.HTTP_404_NOT_FOUND
                )
            return JsonResponse(
                {'error': 'BATIMENT_NON_TROUVE'},
                status=status.HTTP_404_NOT_FOUND
            )

        logger.info(f"🎯 Cible de modification: bâtiment {target_label} {triplet_cible} (id {bat_id_serial})")

        DB_inputs = database(f"{group_basename}inputs")

        # Vérifier que le paramètre existe
        available_columns = DB_inputs.get_columns()

        if param_name not in available_columns:
            return JsonResponse(
                {'error': 'PARAMETRE_INCONNU'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Interdire strictement la modification du triplet d'identification
        triplet_fields = [simplify(field) for field in L_identifiants]
        if param_name in triplet_fields:
            return JsonResponse(
                {'error': 'MODIFICATION_TRIPLET_INTERDITE', 'message': 'La modification des identifiants (id_site, id_batiment, id_section) est strictement interdite'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Une colonne réservée est projetée, jamais saisie (transversalité, § 7.4).
        refus = refus_d_ecriture(param_name)
        if refus:
            return JsonResponse(
                {'error': CODE_REFUS_ECRITURE, 'message': refus},
                status=status.HTTP_403_FORBIDDEN
            )

        current_data = DB_inputs.get_rows_from_attr("id", bat_id_serial)
        current_value = current_data[0].get(param_name, "PARAM_NOT_FOUND") if current_data else "NO_DATA"

        # Mise à jour, même séquence que value_set.py
        try:
            DB_inputs.update_row(bat_id_serial, {param_name: value})

            if not transaction.get_connection().in_atomic_block:
                DB_inputs.commit()

        except Exception as update_error:
            if not transaction.get_connection().in_atomic_block:
                try:
                    DB_inputs.rollback()
                except Exception:
                    pass
            raise update_error

        # Origine **imposée**, et non déclarée : cette porte n'est pas
        # authentifiée (une clé d'accès identifie un bâtiment, pas une
        # personne). Y accepter une origine du corps de requête laisserait
        # n'importe quel porteur de clé étiqueter ses saisies comme venant d'un
        # document. Une saisie par clé d'accès est une saisie humaine.
        try:
            prov.ecrire(group_basename, {
                bat_id_serial: {param_name: prov.entree(
                    prov.ORIGINE_MANUELLE, voie=prov.VOIE_CLE_ACCES)},
            })
        except Exception as prov_error:
            logger.warning(
                "provenance non écrite pour %s.%s du bâtiment %s : %s",
                group_basename, param_name, bat_id_serial, prov_error,
            )

        updated_data = DB_inputs.get_rows_from_attr("id", bat_id_serial)
        new_value = updated_data[0].get(param_name, "PARAM_NOT_FOUND") if updated_data else "NO_DATA"

        logger.info(f"✅ Valeur mise à jour (public): bâtiment {target_label} id {bat_id_serial} ({triplet_cible}), paramètre {param_name} = {value}")

        # Recalcul des indicateurs — celui de /v1/valueset, avec la même
        # restriction : les méthodes du groupe qui lisent la colonne modifiée.
        if recalculate:
            try:
                recalculation_results = _recalculate_all_indicators(
                    bat_id_serial, group_id, colonnes_modifiees={param_name})
            except Exception as recalc_error:
                # La valeur est écrite même si le recalcul échoue
                recalculation_results = {
                    'status': 'error',
                    'message': f'Erreur recalcul: {str(recalc_error)}',
                    'calculations_attempted': 0,
                    'calculations_successful': 0,
                    'calculations_failed': 0
                }
        else:
            recalculation_results = {'status': 'skipped'}

        response_data = {
            'success': True,
            'target': target,
            'target_label': target_label,
            'recalculation': recalculation_results,
            'debug': {
                'param_name_original': param_name_original,
                'param_name_simplified': param_name,
                'triplet_original': f"{id_site}/{id_batiment}/{id_section}",
                'triplet_target': triplet_cible,
                'bat_id_serial': bat_id_serial,
                'current_value': current_value,
                'new_value': new_value,
                'update_successful': str(new_value) == str(value)
            }
        }

        return JsonResponse(response_data, status=status.HTTP_200_OK)

    except ValueError as e:
        return JsonResponse(
            {'error': f'VALEUR_INVALIDE: {str(e)}'},
            status=status.HTTP_400_BAD_REQUEST
        )
    except Exception as e:
        import traceback
        print(f"Erreur set_value_public: {traceback.format_exc()}")
        return JsonResponse(
            {'error': f'INTERNAL_ERROR: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
