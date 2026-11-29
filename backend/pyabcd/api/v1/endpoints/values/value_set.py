from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ...Utils.identifiants import L_identifiants
from ..calculations.calculation_calculate import calculateForce
from ...transversalite.catalogue import CODE_REFUS_ECRITURE, refus_d_ecriture
from ...enrichment import provenance as prov
from . import recalcul_resume as rr
from django.db import transaction
import logging

logger = logging.getLogger(__name__)

def _noms_de_kinds(kind_ids):
    """`{kind_id: nom}` pour les seuls kinds traités.

    Lecture de confort, pour que la réponse continue de nommer les méthodes :
    une requête sur quelques lignes, et son échec ne coûte qu'un nom.
    """
    if not kind_ids:
        return {}
    try:
        rows = database("kind").get_rows_from_attr("id", list(kind_ids))
    except Exception as e:
        logger.warning("Noms des méthodes de calcul illisibles : %s", e)
        return {}
    return {row.get('id'): row.get('name') for row in rows if row.get('id') is not None}


def _recalculate_all_indicators(bat_id, group_id, colonnes_modifiees=None):
    """
    Recalcule les indicateurs d'un bâtiment — les méthodes du groupe seulement,
    et parmi elles les seules qui lisent les colonnes modifiées.

    **Un seul appel à `calculateForce`**, avec `kind_id=-1` (to_do_recalcul.md
    §4.2). La boucle d'avant appelait `calculateForce` une fois par kind de la
    BASE ENTIÈRE — treize méthodes là où le groupe en emploie souvent deux ou
    trois —, et chaque appel rechargeait les inputs depuis zéro, ce que les
    mesures du dépôt donnent pour « structurellement plus coûteux »
    (`.doc/documentation_technique/historique/PHASE0_BASELINE_REPORT.md`). Recalculer un kind que le groupe
    n'emploie pas n'était d'ailleurs pas qu'une perte de temps : `update_row`
    crée les colonnes manquantes en devinant leur type d'après la première
    valeur rencontrée, donc élargissait `{groupe}indicators` et
    `{groupe}default` de colonnes typées au hasard.

    Args:
        bat_id (int): ID du bâtiment
        group_id (int): ID du groupe
        colonnes_modifiees (set[str] | None): les colonnes qui viennent de
            changer. `None` = « on ne sait pas » = toutes les méthodes du
            groupe. Un ensemble restreint le recalcul aux méthodes qui lisent
            ces colonnes : une saisie dans un champ qu'aucune formule ne lit ne
            déclenche alors plus aucun calcul.

    Returns:
        dict: Résultats du recalcul avec statistiques — mise en forme dans
        `recalcul_resume.py`, qui porte le contrat de l'API publique.
    """
    logger.info("🔄 Début recalcul automatique pour bâtiment %s (colonnes modifiées : %s)",
                bat_id, sorted(colonnes_modifiees) if colonnes_modifiees is not None else 'inconnues')

    # Note: Éviter les commits manuels dans les blocs atomiques
    try:
        success, result, _status_code = calculateForce(
            -1, [bat_id], group_id, colonnes_modifiees=colonnes_modifiees)
    except Exception as e:
        logger.error("💥 Exception lors du recalcul du bâtiment %s : %s", bat_id, e)
        return rr.resume_derreur(f'Erreur recalcul: {str(e)}')

    if not isinstance(result, dict):
        # `calculateForce` rend une chaîne pour les refus d'avant tout calcul
        # (groupe inconnu, tables absentes, aucun bâtiment trouvé).
        logger.error("❌ Recalcul refusé pour le bâtiment %s : %s", bat_id, result)
        return rr.resume_derreur(result)

    results = rr.resume(success, result, _noms_de_kinds(result.get('kind_ids')))
    logger.log(
        logging.INFO if results['status'] in ('all_success', 'not_needed') else logging.WARNING,
        "🔄 Fin recalcul automatique - %s (%s/%s méthode(s))", results['status'],
        results['calculations_successful'], results['calculations_attempted'])
    return results

@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'bat_id', 'param_name', 'value'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe du bâtiment'),
            'bat_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du bâtiment'),
            'param_name': openapi.Schema(type=openapi.TYPE_STRING, description='Nom du paramètre à modifier'),
            'value': openapi.Schema(type=openapi.TYPE_STRING, description='Nouvelle valeur du paramètre'),
            'recalculate': openapi.Schema(type=openapi.TYPE_BOOLEAN, description='Recalculer les indicateurs après la mise à jour (défaut: true)'),
            'origine': openapi.Schema(
                type=openapi.TYPE_STRING,
                description="D'où vient la valeur : manuelle (défaut), document, "
                            "cartographie, import. Toute autre valeur est ramenée à "
                            "« manuelle » — notamment « enrichissement », qui ne "
                            "s'obtient que par WriteGuard."),
            'source': openapi.Schema(type=openapi.TYPE_STRING, description="Ce qui a fourni la valeur : nom du document, nom de la carte"),
            'libelle_source': openapi.Schema(type=openapi.TYPE_STRING, description="Libellé sous lequel la source désignait la donnée"),
            'citation': openapi.Schema(type=openapi.TYPE_STRING, description="Fragment de la source qui prouve la valeur"),
            'page': openapi.Schema(type=openapi.TYPE_INTEGER, description="Page du document où la citation a été lue")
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
                                            "groupe ne lit la colonne modifiée, il n'y "
                                            "avait donc rien à recalculer"),
                            'calculations_attempted': openapi.Schema(
                                type=openapi.TYPE_INTEGER,
                                description="Nombre de méthodes recalculées : celles du "
                                            "groupe qui dépendent de la colonne modifiée, "
                                            "et non plus toutes celles de la base"),
                            'calculations_successful': openapi.Schema(type=openapi.TYPE_INTEGER),
                            'calculations_failed': openapi.Schema(type=openapi.TYPE_INTEGER),
                            'success_rate': openapi.Schema(type=openapi.TYPE_NUMBER),
                            'kind_ids': openapi.Schema(
                                type=openapi.TYPE_ARRAY,
                                items=openapi.Items(type=openapi.TYPE_INTEGER),
                                description="Les méthodes effectivement recalculées, par id croissant"),
                            'details': openapi.Schema(
                                type=openapi.TYPE_ARRAY,
                                items=openapi.Items(type=openapi.TYPE_OBJECT),
                                description="Une entrée par méthode recalculée "
                                            "(kind_id, kind_name, status, message/error)")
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
            description="Utilisateur non autorisé",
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
        )
    },
    tags=['Values']
)
@api_view(['POST'])
def set_value(request):
    
    A = autorization(request.user.get("email"))
    data = request.data if hasattr(request, 'data') else request.POST
    group_id = data.get('group_id')
    bat_id = data.get('bat_id')
    param_name_original = data.get('param_name')
    param_name = simplify(param_name_original) if param_name_original else None
    value = data.get('value')
    recalculate = str(data.get('recalculate', 'true')).lower() not in ('false', '0', 'no')
    # Provenance déclarée par l'appelant. Sans déclaration, la valeur est dite
    # manuelle : c'est ce que fait le formulaire, et c'est l'étiquette la plus
    # protectrice (cf. provenance.origine_de_saisie).
    provenance_entree = prov.entree_de_saisie(
        data.get('origine'),
        source=data.get('source'),
        libelle_source=data.get('libelle_source'),
        citation=data.get('citation'),
        page=data.get('page'),
    )

    if not group_id or not bat_id or not param_name or value is None:
        return JsonResponse(
            {'error': 'MISSING_PARAMETERS'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Validation et conversion sécurisée des IDs
    try:
        group_id = int(group_id)
        bat_id = int(bat_id)
    except (ValueError, TypeError) as e:
        return JsonResponse(
            {'error': 'INVALID_ID_FORMAT'},
            status=status.HTTP_400_BAD_REQUEST
        )
    if not A.group(group_id):
        return JsonResponse(
            {'error': 'Utilisateur non autorisé'},
            status=status.HTTP_401_UNAUTHORIZED
        )
    # Écriture d'une valeur : réservée au rôle CONTRIBUTEUR. C'est ici que passe
    # la saisie du formulaire, du tableau, et l'application d'une carte —
    # cette dernière étant en outre filtrée en amont par mapgetvalue.
    if not A.contributeur():
        return JsonResponse(
            {'error': "Accès refusé : rôle CONTRIBUTEUR requis"},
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
    
    # Vérifier que le bâtiment existe
    batiments = DB_inputs.get_rows_from_attr("id", bat_id)
    if not batiments:
        return JsonResponse(
            {'error': 'BATIMENT_INCONNU'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Vérifier que le paramètre existe
    available_columns = DB_inputs.get_columns()
    
    if param_name not in available_columns:
        return JsonResponse(
            {'error': 'PARAMETRE_INCONNU'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Interdire strictement la modification du triplet d'identification
    # IMPORTANT: Utiliser L_identifiants centralisé pour assurer la conformité
    triplet_fields = [simplify(field) for field in L_identifiants]
    if param_name in triplet_fields:
        return JsonResponse(
            {'error': 'MODIFICATION_TRIPLET_INTERDITE', 'message': 'La modification des identifiants (id_site, id_batiment, id_section) est strictement interdite'},
            status=status.HTTP_403_FORBIDDEN
        )

    # Une colonne réservée est projetée par le Bilan thermique ou les
    # Performances réelles, jamais saisie (transversalité, § 7.4).
    refus = refus_d_ecriture(param_name)
    if refus:
        return JsonResponse(
            {'error': CODE_REFUS_ECRITURE, 'message': refus},
            status=status.HTTP_403_FORBIDDEN
        )


    current_data = None
    updated_data = None
    
    try:

        
        # Vérifier l'état actuel avant mise à jour
        current_data = DB_inputs.get_rows_from_attr("id", bat_id)
        if current_data:
            current_value = current_data[0].get(param_name, "PARAM_NOT_FOUND")
        else:
            current_value = "BUILDING_NOT_FOUND"
        
        # Mettre à jour la valeur dans une transaction distincte
        try:
            # Effectuer la mise à jour
            DB_inputs.update_row(bat_id, {param_name: value})
            
            # Forcer le commit si nous ne sommes pas dans un bloc atomique
            if not transaction.get_connection().in_atomic_block:
                DB_inputs.commit()
            else:
                pass  # Transaction gérée par Django
                
        except Exception as update_error:
            # Rollback en cas d'erreur si possible
            if not transaction.get_connection().in_atomic_block:
                try:
                    DB_inputs.rollback()
                except:
                    pass
            raise update_error

        # La provenance est écrite **après** la valeur, et son échec n'annule
        # pas l'écriture : la valeur est le travail de l'utilisateur, la trace
        # n'en est que la mémoire. Une trace perdue se relit comme « origine
        # inconnue », ce que tout l'aval sait traiter (cf. provenance § 3) ;
        # une saisie perdue ne se rattrape pas.
        try:
            prov.ecrire(group_basename, {bat_id: {param_name: provenance_entree}})
        except Exception as prov_error:
            logger.warning(
                "provenance non écrite pour %s.%s du bâtiment %s : %s",
                group_basename, param_name, bat_id, prov_error,
            )

        # Vérifier que la mise à jour a bien eu lieu
        try:
            updated_data = DB_inputs.get_rows_from_attr("id", bat_id)
            if updated_data:
                new_value = updated_data[0].get(param_name, "PARAM_NOT_FOUND")
                if str(new_value) == str(value):
                    pass  # Mise à jour réussie
                else:
                    pass  # Erreur de mise à jour
            else:
                pass  # Bâtiment non trouvé
                
            # Double vérification avec une nouvelle connexion DB
            DB_inputs_verify = database(f"{group_basename}inputs")
            verify_data = DB_inputs_verify.get_rows_from_attr("id", bat_id)
            if verify_data:
                verify_value = verify_data[0].get(param_name, "PARAM_NOT_FOUND")
            else:
                pass  # Bâtiment non trouvé avec nouvelle connexion
                
        except Exception as verify_error:
            pass  # Erreur lors de la vérification
        
        logger.info(f"Valeur mise à jour: bâtiment {bat_id}, paramètre {param_name} = {value}")
        
        # Recalculer les indicateurs : les méthodes du groupe, et parmi elles
        # celles qui lisent la colonne qui vient de changer. `param_name` est
        # déjà le nom de colonne (simplify du libellé), donc exactement ce que
        # la carte des dépendances inverses sait lire.
        if recalculate:
            try:
                recalculation_results = _recalculate_all_indicators(
                    bat_id, group_id, colonnes_modifiees={param_name})
            except Exception as recalc_error:
                # Même si le recalcul échoue, on continue car la valeur a été mise à jour
                recalculation_results = {
                    'status': 'error',
                    'message': f'Erreur recalcul: {str(recalc_error)}',
                    'calculations_attempted': 0,
                    'calculations_successful': 0,
                    'calculations_failed': 0
                }
        else:
            recalculation_results = {'status': 'skipped'}
        

        debug_info = {
            'param_name_original': param_name_original,
            'param_name_simplified': param_name,
            'param_found_in_columns': param_name in available_columns,
            'current_value': current_data[0].get(param_name, "PARAM_NOT_FOUND") if current_data else "NO_DATA",
            'new_value_after_update': updated_data[0].get(param_name, "PARAM_NOT_FOUND") if updated_data else "NO_DATA",
            'update_successful': str(updated_data[0].get(param_name, "PARAM_NOT_FOUND") if updated_data else "NO_DATA") == str(value),
            'available_columns_count': len(available_columns),
            'bat_id': bat_id,
            'group_id': group_id,
            'group_basename': group_basename,
            # Origine retenue, et non celle déclarée : c'est le seul moyen pour
            # un appelant de s'apercevoir que son étiquette a été ramenée à
            # « manuelle » faute d'être déclarable.
            'origine': provenance_entree['origine'],
        }
        
        response_data = {
            'success': True,
            'recalculation': recalculation_results,
            'debug': debug_info
        }
        
        return JsonResponse(response_data, status=status.HTTP_200_OK)
        
    except ValueError as e:
        return JsonResponse(
            {'error': f'VALEUR_INVALIDE: {str(e)}'},
            status=status.HTTP_400_BAD_REQUEST
        )
    except Exception as e:
        import traceback
        traceback.print_exc()
        
        return JsonResponse(
            {'error': f'ERREUR_BASE_DONNEES: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
