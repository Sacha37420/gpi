from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
import csv
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ...batiments.batiments import Bats
from ...transversalite.catalogue import LIBELLE_SOURCE, entree_de
from .indicateur_final import indicateur_final
import io
import json

kind_id_param = openapi.Parameter(
    name='kind_id',
    in_=openapi.IN_QUERY,
    description="ID du type d'entité (optionnel)",
    type=openapi.TYPE_STRING,
    required=False
)

group_id_param = openapi.Parameter(
    name='group_id',
    in_=openapi.IN_QUERY,
    description="ID du groupe (optionnel) — si fourni, ses kinds par défaut seront utilisés quand kind_id==-1",
    type=openapi.TYPE_INTEGER,
    required=False
)
@swagger_auto_schema(
    method='get',
    manual_parameters=[kind_id_param, group_id_param],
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
                                'group': openapi.Schema(type=openapi.TYPE_STRING),
                                'reserved': openapi.Schema(type=openapi.TYPE_BOOLEAN,
                                                           description="Colonne réservée : remplie par le Bilan thermique ou les Performances réelles, jamais saisie"),
                                'reserved_source': openapi.Schema(type=openapi.TYPE_STRING)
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
            description="Utilisateur non autorisé",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'error': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        )
    },
    tags=['Values']
)

@api_view(['GET'])
def get_value_datas(request):
    try:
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
        # Récupération et validation du group_id (optionnel)
        group_id = request.GET.get('group_id')
        if group_id is not None:
            try:
                group_id = int(group_id)
            except (ValueError, TypeError):
                return JsonResponse(
                    {'error': 'GROUP_ID_INVALID'},
                    status=status.HTTP_400_BAD_REQUEST
                )
        # récupération des kind_existants
        DB_kind = database("kind")
        kinds = DB_kind.get_all_rows()
        L_kinds = [{'id' : kind['id'], 'name': kind['name']} for kind in kinds]
        L_kinds = sorted(L_kinds, key=lambda x: x['name'])
        # Récupération des métadonnées inputs
        DB_inputs = database("inputs")
        # Si kind_id spécifié -> filtrer sur ce kind
        # Sinon, si group_id fourni et qu'il a une liste de kinds par défaut -> n'utiliser que ces kinds
        # Sinon -> récupérer tous les inputs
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
                            # garantir des entiers
                            group_kinds = [int(x) for x in parsed]
                    except Exception:
                        group_kinds = None

        if kind_id is not None:
            inputs_meta = DB_inputs.get_rows_from_attr('kind_id', kind_id)
        else:
            if group_kinds is not None:
                inputs_meta = []
                for k in L_kinds:
                    if k['id'] in group_kinds :
                        inputs_meta.extend(DB_inputs.get_rows_from_attr('kind_id', k['id']))
            else:
                inputs_meta = []
                for k in L_kinds:
                    inputs_meta.extend(DB_inputs.get_rows_from_attr('kind_id', k['id']))
        
        # Élimination des doublons basée sur le nom de l'input et tri par ID
        if kind_id is None:
            # Créer un dictionnaire pour éliminer les doublons par nom
            inputs_dict = {}
            for col in inputs_meta:
                input_name = col.get('name', '')
                input_id = col.get('id', 0)
                
                # Si ce nom n'existe pas encore
                if input_name not in inputs_dict :
                    groupname=None
                    for kind in L_kinds:
                        if kind['id']==col.get('kind_id'):
                            groupname=kind['name']
                            break
                    inputs_dict[input_name] = {
                        'id':       input_id,
                        'name':     input_name,
                        'col_name': simplify(input_name),
                        'type':     col.get('type', ''),
                        'help':     col.get('help', ''),
                        'group':    groupname
                    }
            
            # Trier par ID et formater pour la réponse
            inputs = sorted(inputs_dict.values(), key=lambda x: x['id'])
            # Supprimer l'ID de la réponse finale (garder seulement name, type, help, group)
            inputs = [{k: v for k, v in input_item.items() if k != 'id'} for input_item in inputs]
            # Trier alphabétiquement par kind (group)
            inputs = sorted(inputs, key=lambda x: x.get('group', ''))
        else:
            # Cas kind_id spécifié : pas de doublons à gérer, juste trier par ID
            inputs_meta_sorted = sorted(inputs_meta, key=lambda x: x.get('id', 0))
            inputs = []
            for col in inputs_meta_sorted:
                raw_name = col.get('name', '')
                inputs.append({
                    'name':     raw_name,
                    'col_name': simplify(raw_name),
                    'type':     col.get('type', ''),
                    'help':     col.get('help', '')
                })

        # Colonnes réservées (transversalité) : projetées, jamais saisies. Le
        # drapeau vient d'ici pour que le frontend n'ait pas à recopier le
        # catalogue — formulaire en lecture seule, remappage qui les écarte.
        for item in inputs:
            entree = entree_de(item.get('name'))
            item['reserved'] = entree is not None
            if entree is not None:
                item['reserved_source'] = LIBELLE_SOURCE[entree.source]
        
        # Récupération des métadonnées indicators (calculated values)
        DB_indicators = database("indicators")
        
        if kind_id is not None:
            # Cas simple : kind_id spécifié
            indicators_meta = DB_indicators.get_rows_from_attr('kind_id', kind_id)
        else:
            # Cas complexe : soit les kinds par défaut du groupe s'ils existent, soit tous les kinds
            DB_kind = database("kind")
            kinds = DB_kind.get_all_rows()

            # L'indicateur final de chaque méthode — définition partagée avec
            # la page carte (`indicateur_final`).
            indicators_meta = []
            kinds_lus = group_kinds if group_kinds is not None else [kind.get("id") for kind in kinds]
            for k in kinds_lus:
                final = indicateur_final(DB_indicators.get_rows_from_attr('kind_id', k))
                if final is not None:
                    indicators_meta.append(final)
        
        # Formatage des calculated values
        calculated_values = []
        for col in indicators_meta:
            raw_name = col.get('name', '')
            calculated_value = {
                'name':     raw_name,
                'col_name': simplify(raw_name),
                'seuils':   json.loads(col['seuils']) if col.get('seuils') else None,
                'sens':     col.get('sens'),
                'titres':   json.loads(col['titres']) if col.get('titres') else None,
            }

            # Détermination du type basé sur le nom
            name_lower = raw_name.lower()
            if "conseil" in name_lower:
                calculated_value["type"] = "str"
            else:
                calculated_value["type"] = "float"

            calculated_values.append(calculated_value)
        
        return JsonResponse(
            {
                'inputs': inputs,
                'calculated_values': calculated_values
            },
            status=status.HTTP_200_OK
        )
        
    except Exception as e:
        return JsonResponse(
            {'error': f'INTERNAL_ERROR: {str(e)}'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

