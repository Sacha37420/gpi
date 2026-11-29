from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import JSONParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
import json

group_name_param = openapi.Parameter(
    name='group_name',
    in_=openapi.IN_FORM,
    description='Nom du groupe',
    type=openapi.TYPE_STRING,
    required=True
)

emails_param = openapi.Parameter(
    name='emails',
    in_=openapi.IN_FORM,
    description='Liste des emails séparés par ";"',
    type=openapi.TYPE_STRING,
    required=False
)

calculation_param = openapi.Parameter(
    name='calculation',
    in_=openapi.IN_FORM,
    description='JSON stringifié représentant la liste des kind_id (ex: "[1,2]")',
    type=openapi.TYPE_STRING,
    required=False
)

@swagger_auto_schema(
    method='post',
    manual_parameters=[group_name_param, emails_param, calculation_param],
    responses={
        200: openapi.Response(
            description="Groupe ajouté ou remplacé avec succès",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'group_name': openapi.Schema(type=openapi.TYPE_STRING),
                    'users': openapi.Schema(type=openapi.TYPE_STRING),
                    'calculation': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        400: openapi.Response(
            description="Erreur dans la requête",
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={'error': openapi.Schema(type=openapi.TYPE_STRING)}
            )
        )
    },
    tags=['Groupes']
)
@api_view(['POST'])
@parser_classes([FormParser])
def add_or_replace_group(request):
    # Vérification des droits
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse(
            {'error': 'Utilisateur non autorisé'},
            status=status.HTTP_401_UNAUTHORIZED
        )
    group_name = request.data.get("group_name")
    emails_raw = request.data.get("emails")
    calculation_raw = request.data.get("calculation")
    if not(emails_raw) :
        emails_raw=""
    if not calculation_raw:
        calculation_raw = ""
    if not group_name :
        return JsonResponse(
            {'error': 'MISSING_PARAMETERS'},
            status=status.HTTP_400_BAD_REQUEST
        )
    try:
        # Accès DB groupes
        DB = database("usergroup")
        # Vérification existence du groupe
        group = DB.get_rows_from_attr("name", group_name)
        if len(group) > 0:
            create_table=False
            # Met à jour aussi calculation (si la colonne existe, sinon on ajoutera plus bas)
            try:
                DB.update_row(group[0]["id"],{"name":group_name,"emails":emails_raw,"calculation":calculation_raw,"tablename":"bat"+simplify(group_name)+str(group[0]["id"])})
            except Exception:
                # colonne 'calculation' peut ne pas exister
                DB.update_row(group[0]["id"],{"name":group_name,"emails":emails_raw,"tablename":"bat"+simplify(group_name)+str(group[0]["id"])} )
        else :
            create_table=True
            # Essaye d'ajouter la colonne calculation au moment de la création si possible
            try:
                DB.add_row({"name": group_name,"emails":emails_raw,"calculation":calculation_raw,"tablename":"bat"+simplify(group_name)+str(0)})
            except Exception:
                DB.add_row({"name": group_name,"emails":emails_raw,"tablename":"bat"+simplify(group_name)+str(0)})
            group = DB.get_rows_from_attr("name", group_name)
        DB.update_row(group[0]["id"],{"tablename":"bat"+simplify(group_name)+str(group[0]["id"])})
        group = DB.get_rows_from_attr("name", group_name)
        # Si la colonne 'calculation' n'existe pas encore, tente de l'ajouter et mettre la valeur
        try:
            # Vérifie si la colonne existe dans l'enregistrement retourné
            if "calculation" not in group[0]:
                try:
                    DB.set().add_column('calculation', 'TEXT')
                except Exception:
                    pass
                # si une valeur a été fournie, l'enregistrer
                if calculation_raw != "":
                    try:
                        DB.update_row(group[0]["id"], {"calculation": calculation_raw})
                    except Exception:
                        pass
        except Exception:
            pass
        if create_table :
            for suffix in ["inputs","indicators"] :
                DB = database(group[0]["tablename"]+suffix)
                DBI = database(suffix)
                if suffix=="inputs" :
                    cols = DBI.get_list(["name","type"])
                else :
                    cols = [{"name":x["name"],"type":"str"*("Conseil" in x["name"] or "conseil" in x["name"])+"float"*(1-("Conseil" in x["name"] or "conseil" in x["name"]))} for x in DBI.get_list(["name"])]
                data_inputs = {"batid":0,"groupids":"str"}
                for x in cols :
                    if x["type"] == "str" :
                        data_inputs[simplify(x["name"])] = ""
                    elif x["type"] == "int" :
                        data_inputs[simplify(x["name"])] = 0
                    elif x["type"] == "float" :
                        data_inputs[simplify(x["name"])] = 0.0
                    elif x["type"] == "bool" :
                        data_inputs[simplify(x["name"])] = False
                    else :
                        data_inputs[simplify(x["name"])] = ""
                DB.create_table(data_inputs)
        return JsonResponse(
            {
                "group_name": group_name,
                "users": emails_raw,
                "calculation": calculation_raw
            },
            status=status.HTTP_200_OK
        )
    except Exception as e:
        return JsonResponse(
            {'error': str(e)},
            status=status.HTTP_400_BAD_REQUEST
        )

