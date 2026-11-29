from django.http import JsonResponse
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from datetime import datetime
import json
from ...Database.BDD import database
from ...Utils.autorized import AccessKeyAuth
from ...transversalite.catalogue import LIBELLE_SOURCE, entree_de
from .indicateur_final import indicateurs_dans_l_ordre


access_key_param = openapi.Parameter(
    name='access_key',
    in_=openapi.IN_QUERY,
    description='Clé d\'accès API',
    type=openapi.TYPE_STRING,
    required=True
)

kind_id_param = openapi.Parameter(
    name='kind_id',
    in_=openapi.IN_QUERY,
    description="ID du type d'entité (optionnel)",
    type=openapi.TYPE_STRING,
    required=False
)

@swagger_auto_schema(
    method='get',
    manual_parameters=[access_key_param, kind_id_param],
    responses={
        200: openapi.Response(
            description="Noms, type et help des inputs et noms des calculated values",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'inputs': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                'name': openapi.Schema(type=openapi.TYPE_STRING),
                                'type': openapi.Schema(type=openapi.TYPE_STRING),
                                'help': openapi.Schema(type=openapi.TYPE_STRING),
                                'group': openapi.Schema(type=openapi.TYPE_STRING)
                            }
                        )
                    ),
                    'calculated_values': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                'name': openapi.Schema(type=openapi.TYPE_STRING)
                            }
                        )
                    ),
                    'kinds': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        description="Méthodes de calcul que le porteur de la clé peut demander "
                                    "en kind_id : celles du groupe s'il en déclare, sinon toutes.",
                        items=openapi.Items(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                'id': openapi.Schema(type=openapi.TYPE_INTEGER),
                                'name': openapi.Schema(type=openapi.TYPE_STRING)
                            }
                        )
                    )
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
            description="Clé d'accès invalide ou expirée",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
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
    tags=['Public API']
)
@api_view(['GET'])
@authentication_classes([])  # Pas d'authentification JWT
@permission_classes([])      # Pas de permissions requises
def get_value_datas_public(request):
    """
    Version publique de get_value_datas utilisant une clé d'accès API.
    """
    try:
        # Récupération de la clé d'accès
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
        
        # Extraction du group_id depuis la clé (data contient key_info)
        key_info = data
        group_id = key_info.get('group_id')
        
        # Récupération et validation du kind_id
        kind_id = request.GET.get('kind_id')
        if kind_id is not None:
            try:
                kind_id_value = float(kind_id)
                if kind_id_value < 0:
                    kind_id = None
                else:
                    kind_id = int(kind_id_value)
            except (ValueError, TypeError):
                return JsonResponse(
                    {'error': 'KIND_ID_INVALID'},
                    status=status.HTTP_400_BAD_REQUEST
                )
        
        # Récupération des kind_existants
        DB_kind = database("kind")
        kinds = DB_kind.get_all_rows()
        L_kinds = [{'id': kind['id'], 'name': kind['name']} for kind in kinds]
        L_kinds = sorted(L_kinds, key=lambda x: x['name'])
        
        # Récupération des métadonnées inputs
        DB_inputs = database("inputs")
        
        # Récupérer les kinds par défaut du groupe
        group_kinds = None
        if group_id is not None:
            DB_group = database("usergroup")
            group_rows = DB_group.get_rows_from_attr('id', group_id)
            if group_rows:
                calc_field = group_rows[0].get('calculation', '') or ''
                if calc_field:
                    try:
                        parsed = json.loads(calc_field)
                        if isinstance(parsed, list) and parsed:
                            group_kinds = [int(x) for x in parsed]
                    except Exception:
                        group_kinds = None

        if kind_id is not None:
            inputs_meta = DB_inputs.get_rows_from_attr('kind_id', kind_id)
        else:
            if group_kinds is not None:
                inputs_meta = []
                for k in L_kinds:
                    if k['id'] in group_kinds:
                        inputs_meta.extend(DB_inputs.get_rows_from_attr('kind_id', k['id']))
            else:
                inputs_meta = []
                for k in L_kinds:
                    inputs_meta.extend(DB_inputs.get_rows_from_attr('kind_id', k['id']))
        
        # Élimination des doublons basée sur le nom de l'input et tri par ID
        if kind_id is None:
            inputs_dict = {}
            for col in inputs_meta:
                input_name = col.get('name', '')
                input_id = col.get('id', 0)
                
                if input_name not in inputs_dict:
                    groupname = None
                    for kind in L_kinds:
                        if kind['id'] == col.get('kind_id'):
                            groupname = kind['name']
                            break
                    inputs_dict[input_name] = {
                        'id': input_id,
                        'name': input_name,
                        'type': col.get('type', ''),
                        'help': col.get('help', ''),
                        'group': groupname
                    }
            
            inputs = sorted(inputs_dict.values(), key=lambda x: x['id'])
            inputs = [{k: v for k, v in input_item.items() if k != 'id'} for input_item in inputs]
            inputs = sorted(inputs, key=lambda x: x.get('group', ''))
        else:
            inputs_meta_sorted = sorted(inputs_meta, key=lambda x: x.get('id', 0))
            inputs = []
            for col in inputs_meta_sorted:
                inputs.append({
                    'name': col.get('name', ''),
                    'type': col.get('type', ''),
                    'help': col.get('help', '')
                })

        # Colonnes réservées (transversalité) : même drapeau que valuedatasget.
        for item in inputs:
            entree = entree_de(item.get('name'))
            item['reserved'] = entree is not None
            if entree is not None:
                item['reserved_source'] = LIBELLE_SOURCE[entree.source]
        
        # Récupération des métadonnées indicators (calculated values)
        DB_indicators = database("indicators")
        
        if kind_id is not None:
            indicators_meta = DB_indicators.get_rows_from_attr('kind_id', kind_id)
        else:
            # Récupérer le dernier indicateur + tous les conseils pour chaque kind
            DB_kind = database("kind")
            kinds = DB_kind.get_all_rows()

            indicators_meta = []
            if group_kinds is not None:
                # Utiliser seulement les kinds du groupe
                for k in group_kinds:
                    kind_indicators = indicateurs_dans_l_ordre(DB_indicators.get_rows_from_attr('kind_id', k))
                    
                    # Ajouter le dernier indicateur (plus grande priorité)
                    if kind_indicators:
                        indicators_meta.append(kind_indicators[-1])
                    
                    # Ajouter TOUS les indicateurs de conseils
                    for indicator in kind_indicators:
                        name_lower = indicator.get('name', '').lower()
                        if 'conseil' in name_lower and indicator not in indicators_meta:
                            indicators_meta.append(indicator)
            else:
                # Tous les kinds disponibles
                for kind in kinds:
                    kind_indicators = indicateurs_dans_l_ordre(
                        DB_indicators.get_rows_from_attr('kind_id', kind.get("id")))
                    
                    # Ajouter le dernier indicateur (plus grande priorité)
                    if kind_indicators:
                        indicators_meta.append(kind_indicators[-1])
                    
                    # Ajouter TOUS les indicateurs de conseils
                    for indicator in kind_indicators:
                        name_lower = indicator.get('name', '').lower()
                        if 'conseil' in name_lower and indicator not in indicators_meta:
                            indicators_meta.append(indicator)
        
        # Formatage des calculated values
        calculated_values = []
        for col in indicators_meta:
            calculated_value = {
                'name': col.get('name', '')
            }
            
            # Détermination du type basé sur le nom
            name_lower = calculated_value['name'].lower()
            if "conseil" in name_lower:
                calculated_value["type"] = "str"
            else:
                calculated_value["type"] = "float"
            
            calculated_values.append(calculated_value)
        
        # Les méthodes que le porteur de la clé peut demander en kind_id. Calculée
        # indépendamment du kind_id reçu : le sélecteur du formulaire doit rester
        # complet même quand une méthode est déjà choisie.
        available_kinds = [
            k for k in L_kinds
            if group_kinds is None or k['id'] in group_kinds
        ]

        return JsonResponse(
            {
                'inputs': inputs,
                'calculated_values': calculated_values,
                'kinds': available_kinds
            },
            status=status.HTTP_200_OK
        )
        
    except Exception as e:
        return JsonResponse(
            {'error': f'INTERNAL_ERROR: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
