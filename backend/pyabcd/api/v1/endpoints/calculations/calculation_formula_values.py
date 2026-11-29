"""`POST /v1/calculationformulavalues` — les valeurs sous une formule.

**Une façade, pas un second chemin.** L'argument qui a failli faire naître un
endpoint autonome est juste : l'arbre d'une formule est par kind, donc
cacheable, les valeurs sont par bâtiment, donc volatiles ; les servir ensemble
détruirait le cache. Mais un endpoint qui relirait les mêmes tables à sa façon
créerait **deux notions concurrentes de « source » dans la même page** — la
cause exacte des ambiguïtés qu'on inventorie par ailleurs. Cette vue délègue
donc à `value_resolution`, la même fonction que `valuegetrow`.

Ce qu'elle ajoute, et qui lui appartient en propre : **le pré-jointage des
erreurs de calcul**. Sinon chaque page refait la jointure, et à sa façon.

Elle ajoute aussi la seule absence que les tables de valeurs ne peuvent pas
distinguer : `jamais_calcule`. Un kind qui n'a pas tourné laisse exactement la
même trace qu'un kind calculé sans résultat — et c'est précisément la
confusion que `dual_check` entretient entre un NULL d'échec SQL et un vide
légitime. Ici, les deux se disent.
"""

from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import JSONParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi

from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ..values import value_resolution
from .calculation_errors_get import build_errors_report

ERREUR_RACINE = "racine"
ERREUR_PROPAGEE = "propagee"
ERREUR_CAUSE_PROBABLE = "cause_probable"


def _etat_des_erreurs(group_id, bat_id, kind_id):
    """`(calcule, {colonne: (etat, causes)}, avertissements)`.

    Lit le rapport d'erreurs déjà factorisé plutôt que la table : la règle de
    coupure — seuls les échecs *racine* portent des inputs suspects — y est
    écrite une fois, et la redériver ici l'aurait dédoublée.

    `calcule` vaut `False` quand le kind n'a jamais tourné pour ce bâtiment.
    Cet état n'est pas une erreur : c'est une absence, et elle a son mot.
    """
    rapport, erreur = build_errors_report(group_id, [bat_id], kind_id)
    if erreur is not None or not rapport:
        return True, {}, []

    resultats = rapport.get('results') or []
    if not resultats:
        return True, {}, rapport.get('warnings') or []

    kinds = resultats[0].get('kinds') or []
    bloc = next((k for k in kinds if k.get('kind_id') == kind_id), None)
    if bloc is None:
        return True, {}, rapport.get('warnings') or []

    par_colonne = {}
    for entree in bloc.get('errors') or []:
        colonne = entree.get('column')
        if not colonne:
            continue
        causes = entree.get('caused_by') or []
        etat = ERREUR_PROPAGEE if causes else ERREUR_RACINE
        par_colonne[colonne] = (etat, [
            {'column': c.get('column'), 'name': c.get('name')} for c in causes
        ])
    for colonne in bloc.get('yellow_names') or []:
        # Un input suspect n'est pas en échec : il est la cause probable d'un
        # échec en aval. Ne pas l'afficher comme une erreur de la ligne.
        par_colonne.setdefault(colonne, (ERREUR_CAUSE_PROBABLE, []))

    avertissements = list(rapport.get('warnings') or [])
    for message in bloc.get('building_errors') or []:
        # Échec sans granularité de colonne — c'est la signature du repli
        # Python, dont l'erreur s'arrête au bâtiment. À dire, sinon la ligne
        # paraît saine.
        avertissements.append(message)

    return bool(bloc.get('calculated', True)), par_colonne, avertissements


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'kind_id', 'bat_id', 'refs'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'kind_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'bat_id': openapi.Schema(type=openapi.TYPE_STRING),
            'refs': openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(type=openapi.TYPE_STRING),
                description="Les noms de **colonne** portés par les nœuds de "
                            "l'arbre (champ `column`). Ce sont eux, et non les "
                            "adresses de cellule, qui joignent l'arbre aux "
                            "valeurs, aux erreurs, à la provenance et au "
                            "masquage."),
        },
    ),
    responses={
        200: openapi.Response(
            description="Une entrée par référence demandée, dans l'ordre.",
            schema=openapi.Schema(type=openapi.TYPE_OBJECT, properties={
                'calcule': openapi.Schema(
                    type=openapi.TYPE_BOOLEAN,
                    description="Le kind a-t-il tourné pour ce bâtiment ? "
                                "False ⇒ toutes les absences valent "
                                "« jamais calculé », ce qui ne se confond pas "
                                "avec « rien »."),
                'valeurs': openapi.Schema(
                    type=openapi.TYPE_ARRAY,
                    items=openapi.Items(type=openapi.TYPE_OBJECT)),
                'avertissements': openapi.Schema(
                    type=openapi.TYPE_ARRAY,
                    items=openapi.Items(type=openapi.TYPE_STRING)),
                'masquees': openapi.Schema(
                    type=openapi.TYPE_INTEGER,
                    description="Nombre de valeurs masquées et non rendues. "
                                "À afficher en pied de table : une absence "
                                "silencieuse est un mensonge."),
            })
        ),
        400: openapi.Response(description="Paramètres manquants ou invalides"),
        401: openapi.Response(description="Utilisateur non autorisé"),
    },
    tags=['Calculs']
)
@api_view(['POST'])
@parser_classes([JSONParser])
def calculation_formula_values(request):
    A = autorization(request.user.get("email"))

    try:
        group_id = int(request.data.get('group_id'))
        kind_id = int(request.data.get('kind_id'))
    except (TypeError, ValueError):
        return JsonResponse(
            {'error': 'Paramètres group_id et kind_id requis (entiers)'},
            status=status.HTTP_400_BAD_REQUEST)

    bat_id = request.data.get('bat_id')
    refs = request.data.get('refs')
    if not bat_id or not isinstance(refs, list):
        return JsonResponse({'error': 'MISSING_PARAMETERS'},
                            status=status.HTTP_400_BAD_REQUEST)

    if not A.group(group_id):
        return JsonResponse({'error': 'Utilisateur non autorisé'},
                            status=status.HTTP_401_UNAUTHORIZED)

    group = database("usergroup").get_rows_from_attr("id", group_id)
    if not group or "tablename" not in group[0]:
        return JsonResponse({'error': 'GROUPE_INCONNU'},
                            status=status.HTTP_400_BAD_REQUEST)

    colonnes = [simplify(str(r).strip()) for r in refs if r]
    if not colonnes:
        return JsonResponse({'calcule': True, 'valeurs': [],
                             'avertissements': [], 'masquees': 0},
                            status=status.HTTP_200_OK)

    resultat = value_resolution.resoudre(
        group[0], bat_id, colonnes,
        prioritize_indicators=True,   # sous une formule, un indicateur primera
        kind_id=kind_id,
    )
    calcule, erreurs, avertissements = _etat_des_erreurs(group_id, bat_id, kind_id)

    valeurs = []
    masquees = 0
    for ligne in resultat['lignes']:
        etat, causes = erreurs.get(ligne['ref'], (None, []))
        absence = ligne['absence']
        if not calcule:
            absence = value_resolution.ABSENCE_JAMAIS_CALCULE
        cache = ligne['masquage'] == 'cache'
        if cache:
            masquees += 1
        valeurs.append({
            'ref': ligne['ref'],
            # Un champ masqué n'est pas rendu — mais il est **compté**, et le
            # pied de table le dit.
            'valeur_retenue': None if cache else ligne['valeur_retenue'],
            'valeur_saisie': None if cache else ligne['valeur_saisie'],
            'valeur_repli': None if cache else ligne['valeur_repli'],
            'retenue_de': ligne['retenue_de'],
            'repli_ecarte': ligne['repli_ecarte'],
            'reecriture': None if cache else ligne['reecriture'],
            'absence': absence,
            'source': ligne['source'],
            'provenance': None if cache else ligne['provenance'],
            'masquage': ligne['masquage'],
            'transversal': ligne['transversal'],
            'calcule': calcule,
            'erreur': etat,
            'erreur_causes': causes,
        })

    if resultat['warning']:
        avertissements.append(resultat['warning'])

    return JsonResponse({
        'calcule': calcule,
        'valeurs': valeurs,
        'avertissements': avertissements,
        'masquees': masquees,
    }, status=status.HTTP_200_OK)
