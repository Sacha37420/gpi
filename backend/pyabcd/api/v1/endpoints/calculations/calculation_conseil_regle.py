"""Les trois gestes de l'écran de rédaction d'une règle de conseil.

- `GET  /v1/conseilchamps?kind_id=`   — les champs citables, avec leur domaine
- `POST /v1/conseilreglecompiler`     — compile, juge, et ne touche à rien
- `POST /v1/conseilreglepublier`      — écrit, avec motif obligatoire

**Pourquoi la compilation est côté serveur.** Deux traductions ne sont pas
négociables : *n'est pas* se compile en inversant les branches d'un `SI`, et
**surtout pas** en `NON(…)`, absent du compilateur SQL — une règle écrite avec
`NON` ferait basculer le kind entier, tous bâtiments et toutes colonnes, sur le
moteur Python. Laisser le navigateur produire la formule, c'était accepter
qu'une deuxième implémentation de cette règle existe et dérive.

**Ce que « publier » fait, et sa limite.** Il remplace la condition d'une fiche
qui en a déjà une. Il **n'ajoute pas** de règle à une fiche qui n'en a aucune :
cela demanderait d'ajouter un terme à la concaténation de l'indicateur, donc de
changer la *structure* de la méthode publiée — et la structure reste dans le
classeur. C'est la frontière qui rend l'édition en ligne tenable, et l'écran la
dit au rédacteur plutôt que de la lui faire découvrir.

**Et l'avertissement qu'il faut répéter** : un réimport du classeur efface sans
trace. Une règle publiée ici sera détruite par le geste normal de la chaîne.
Le journal de révisions permet de le constater et de réappliquer ; il ne
l'empêche pas.
"""

import json

from django.db import transaction
from django.http import JsonResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework import status
from rest_framework.parsers import JSONParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi

from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils import conseil_regles_store, revisions_store
from ...Excel import conseil_regles, conseils, excel_ref, kind_analysis_cache
from ...Excel.formula_tree_builder import load_tables


kind_id_param = openapi.Parameter(
    name='kind_id', in_=openapi.IN_QUERY, type=openapi.TYPE_INTEGER,
    required=True, description='ID de la méthode de calcul')


@swagger_auto_schema(
    method='get', manual_parameters=[kind_id_param],
    responses={200: openapi.Response(description="Champs citables dans une règle")},
    tags=['Calculs'])
@api_view(['GET'])
def conseil_champs(request):
    """Les champs qu'une règle peut citer, avec leur domaine déclaré.

    La valeur se choisit **dans une liste, jamais en champ libre** : un libellé
    approchant ne lèverait jamais la condition, et rien ne le dirait. Les champs
    sans domaine déclaré sont rendus avec `domaine: null`, et l'écran doit
    signaler que la valeur ne pourra pas être vérifiée.
    """
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'},
                            status=status.HTTP_401_UNAUTHORIZED)
    try:
        kind_id = int(request.GET.get('kind_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'Paramètre kind_id requis (entier)'},
                            status=status.HTTP_400_BAD_REQUEST)

    tables = load_tables(kind_id)
    champs = conseil_regles.champs_disponibles(kind_id, tables)
    return JsonResponse({
        'kind_id': kind_id,
        'champs': champs,
        'modes': [{'code': code, 'libelle': libelle}
                  for code, libelle in conseil_regles.LIBELLE_MODE.items()],
        'operateurs': [{'code': code, 'libelle': libelle}
                       for code, libelle in conseil_regles.LIBELLE_OPERATEUR.items()],
        # Trois règles que l'écran doit afficher au rédacteur **avec leur
        # conséquence**, pas seulement leur énoncé.
        'regles_a_afficher': [
            "La valeur se choisit dans une liste, jamais en champ libre : un "
            "libellé approchant ne lèvera jamais la condition.",
            "Le champ lu est la valeur **consolidée** — la saisie brute n'est "
            "pas lue. Si la méthode remplace une saisie vide ou traduit une "
            "valeur, c'est le résultat qui est comparé.",
            "Deux lignes qui couvrent ensemble tout le domaine d'un même champ "
            "sont refusées : cette règle serait vraie pour tous les bâtiments.",
        ],
    }, status=status.HTTP_200_OK)


def _contexte(request):
    """Les paramètres communs aux deux POST, ou une réponse d'erreur."""
    A = autorization(request.user.get("email"))
    if not A.admin():
        return None, JsonResponse({'error': 'Utilisateur non autorisé'},
                                  status=status.HTTP_401_UNAUTHORIZED)
    try:
        kind_id = int(request.data.get('kind_id'))
    except (TypeError, ValueError):
        return None, JsonResponse({'error': 'Paramètre kind_id requis (entier)'},
                                  status=status.HTTP_400_BAD_REQUEST)
    lignes = request.data.get('lignes')
    if not isinstance(lignes, list):
        return None, JsonResponse({'error': "Le champ « lignes » est requis."},
                                  status=status.HTTP_400_BAD_REQUEST)
    return {
        'kind_id': kind_id,
        'mode': request.data.get('mode') or conseil_regles.MODE_AU_MOINS_UNE,
        'lignes': lignes,
        'numero': request.data.get('numero'),
        'cellule': request.data.get('cellule'),
        'motif': request.data.get('motif'),
        'email': request.user.get("email"),
    }, None


def _plage_du_catalogue(kind_id, tables, numero):
    """La plage et l'index de colonne que les autres fiches citent déjà.

    On ne les demande pas au navigateur : les reprendre de la méthode garantit
    que la règle publiée cite le même catalogue que ses voisines.
    """
    for indicator_row in conseils.indicateurs_de_conseil(tables["indicators"]):
        index_conso = conseils.index_consolidations(kind_id, tables)
        analyse = conseils.analyser_indicateur(indicator_row, tables, index_conso)
        if analyse["catalogue_ref"]:
            colonne = analyse["par_numero"].get(str(numero)) if numero else None
            return (analyse["catalogue_ref"], analyse["index_colonne"],
                    colonne["cellule"] if colonne else None, analyse)
    return None, 2, None, None


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT, required=['kind_id', 'lignes'],
        properties={
            'kind_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'mode': openapi.Schema(type=openapi.TYPE_STRING,
                                   description="au_moins_une ou toutes"),
            'numero': openapi.Schema(type=openapi.TYPE_STRING),
            'lignes': openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(type=openapi.TYPE_OBJECT),
                description="[{champ_ref, operateur: est|nest_pas, valeur}]"),
        }),
    responses={200: openapi.Response(
        description="La formule produite, le verdict, les refus. Rien n'est écrit.")},
    tags=['Calculs'])
@api_view(['POST'])
@parser_classes([JSONParser])
def conseil_regle_compiler(request):
    """Compile une règle et la juge. **N'écrit rien.**

    La formule produite est rendue en lecture seule pour l'écran : c'est
    l'exemple qui enseigne la règle. Le principe de la chaîne de fabrication —
    « chaque règle qui a une chance d'être mal comprise est posée avec un
    exemple concret, pas seulement une explication » — s'applique ici, à son
    nouvel endroit.
    """
    ctx, erreur = _contexte(request)
    if erreur is not None:
        return erreur

    tables = load_tables(ctx['kind_id'])
    champs = conseil_regles.champs_disponibles(ctx['kind_id'], tables)
    catalogue_ref, index_colonne, cellule, _analyse = _plage_du_catalogue(
        ctx['kind_id'], tables, ctx['numero'])

    resultat = conseil_regles.compiler(
        ctx['mode'], ctx['lignes'], champs, tables, ctx['kind_id'],
        numero=ctx['numero'], catalogue_ref=catalogue_ref,
        index_colonne=index_colonne)

    resultat['cellule_existante'] = cellule
    # La frontière, dite d'avance : on remplace une règle, on n'en ajoute pas.
    resultat['publiable'] = bool(resultat['publiable'] and cellule)
    if resultat['refus'] == [] and not cellule:
        resultat['avertissements'].append({
            "code": "fiche_sans_cellule",
            "titre": "Cette fiche n'a pas encore de colonne de condition.",
            "consequence": ("Publier demanderait d'ajouter un terme à la "
                            "concaténation de l'indicateur, donc de changer la "
                            "structure de la méthode publiée."),
            "geste": ("Ajouter la colonne dans le classeur et réimporter. La "
                      "formule ci-dessus est prête à y être collée."),
        })
    return JsonResponse(resultat, status=status.HTTP_200_OK)


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['kind_id', 'lignes', 'numero', 'motif'],
        properties={
            'kind_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'mode': openapi.Schema(type=openapi.TYPE_STRING),
            'numero': openapi.Schema(type=openapi.TYPE_STRING),
            'lignes': openapi.Schema(type=openapi.TYPE_ARRAY,
                                     items=openapi.Items(type=openapi.TYPE_OBJECT)),
            'motif': openapi.Schema(
                type=openapi.TYPE_STRING,
                description="Obligatoire. Une modification sans motif ne se "
                            "relit pas et ne s'annule pas en connaissance de "
                            "cause."),
        }),
    responses={
        200: openapi.Response(description="Règle publiée, révision enregistrée"),
        400: openapi.Response(description="Refus de compilation, ou motif manquant"),
    },
    tags=['Calculs'])
@api_view(['POST'])
@parser_classes([JSONParser])
def conseil_regle_publier(request):
    """Remplace la condition d'une fiche, avec motif obligatoire.

    Écrit **une règle d'affichage**, jamais la structure d'une formule. La
    révision est enregistrée dans la même transaction : si l'écriture échoue,
    la trace disparaît avec elle ; si la trace échoue, l'écriture n'a pas lieu.
    """
    ctx, erreur = _contexte(request)
    if erreur is not None:
        return erreur

    if not ctx['motif'] or not str(ctx['motif']).strip():
        return JsonResponse(
            {'error': "Le motif est obligatoire.",
             'detail': ("Une modification sans motif ne se relit pas six mois "
                        "plus tard, et ne s'annule pas en connaissance de "
                        "cause.")},
            status=status.HTTP_400_BAD_REQUEST)

    tables = load_tables(ctx['kind_id'])
    champs = conseil_regles.champs_disponibles(ctx['kind_id'], tables)
    catalogue_ref, index_colonne, cellule, _analyse = _plage_du_catalogue(
        ctx['kind_id'], tables, ctx['numero'])

    resultat = conseil_regles.compiler(
        ctx['mode'], ctx['lignes'], champs, tables, ctx['kind_id'],
        numero=ctx['numero'], catalogue_ref=catalogue_ref,
        index_colonne=index_colonne)

    if resultat['refus']:
        return JsonResponse(
            {'error': "Cette règle n'est pas publiable en l'état.",
             'rapport': resultat},
            status=status.HTTP_400_BAD_REQUEST)

    if not cellule:
        return JsonResponse(
            {'error': ("Cette fiche n'a pas de colonne de condition : une "
                       "règle neuve s'ajoute dans le classeur."),
             'detail': ("Publier ici remplace une règle existante. Ajouter une "
                        "règle demanderait d'ajouter un terme à la "
                        "concaténation de l'indicateur, donc de changer la "
                        "structure de la méthode — et la structure reste dans "
                        "le classeur."),
             'rapport': resultat},
            status=status.HTTP_400_BAD_REQUEST)

    if not resultat['colonne_ast']:
        return JsonResponse(
            {'error': "La formule de colonne n'a pas pu être produite.",
             'rapport': resultat},
            status=status.HTTP_400_BAD_REQUEST)

    revisions_store.ensure_table()
    conseil_regles_store.ensure_table()

    DB_datas = database("datas")
    rows = DB_datas.get_rows_where([
        ["kind_id", "=", ctx['kind_id']],
        ["excel_simple_name", "=", cellule],
    ])
    if not rows:
        return JsonResponse(
            {'error': f"La cellule {cellule} n'existe pas dans cette méthode."},
            status=status.HTTP_400_BAD_REQUEST)

    avant = rows[0].get("calculation")
    apres = json.dumps(resultat['colonne_ast'], ensure_ascii=False)

    try:
        with transaction.atomic():
            revisions_store.ecrire(
                kind_id=ctx['kind_id'],
                cible=revisions_store.CIBLE_CONSEIL_REGLE,
                reference=cellule,
                auteur=ctx['email'],
                motif=ctx['motif'],
                avant=avant,
                apres=apres,
            )
            DB_datas.update_row(rows[0]["id"], {"calculation": apres})
    except revisions_store.MotifManquant as e:
        return JsonResponse({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    # Le verdict enregistré doit suivre la règle qui vient de changer, sinon
    # l'inventaire afficherait l'ancien — et l'analyse mémorisée décrit encore
    # la règle d'avant.
    kind_analysis_cache.invalider(ctx['kind_id'])
    try:
        tables = load_tables(ctx['kind_id'])
        index_conso = conseils.index_consolidations(ctx['kind_id'], tables)
        analyses = [conseils.analyser_indicateur(row, tables, index_conso)
                    for row in conseils.indicateurs_de_conseil(tables["indicators"])]
        conseil_regles_store.ecrire(ctx['kind_id'], analyses)
    except Exception:
        pass

    return JsonResponse({
        'publie': True,
        'cellule': cellule,
        'numero': ctx['numero'],
        'formule_excel': resultat['formule_excel'],
        'verdict': resultat['verdict'],
        'avertissements': resultat['avertissements'],
        # À répéter à chaque publication, parce que c'est contre-intuitif et
        # que personne ne le découvre autrement qu'en perdant son travail.
        'avertissement_reimport': (
            "Un réimport du classeur de cette méthode efface et réécrit tout : "
            "cette règle sera détruite par ce geste. La révision est "
            "enregistrée, ce qui permet de la constater et de la réappliquer — "
            "pas de l'empêcher. Reporter la modification dans le classeur reste "
            "le geste durable."),
        'effet_non_calcule': (
            "L'effet de cette règle sur le parc n'est pas calculé : il demande "
            "un recalcul du groupe entier, qui se lance explicitement."),
    }, status=status.HTTP_200_OK)


@swagger_auto_schema(
    method='get', manual_parameters=[
        kind_id_param,
        openapi.Parameter(name='cellule', in_=openapi.IN_QUERY,
                          type=openapi.TYPE_STRING, required=True),
    ],
    responses={200: openapi.Response(description="La règle, ramenée à un tableau de lignes")},
    tags=['Calculs'])
@api_view(['GET'])
def conseil_regle_lire(request):
    """Une règle existante, ramenée au vocabulaire de l'écran.

    `lignes: null` signifie que la forme n'entre pas dans ce vocabulaire : la
    règle s'affiche alors **en lecture seule**, avec la raison. *Une règle qu'on
    ne sait pas relire ne doit pas être proposée à la réécriture.*
    """
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'},
                            status=status.HTTP_401_UNAUTHORIZED)
    try:
        kind_id = int(request.GET.get('kind_id'))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'Paramètre kind_id requis (entier)'},
                            status=status.HTTP_400_BAD_REQUEST)
    cellule = request.GET.get('cellule')
    if not cellule or not excel_ref.est_cellule(cellule):
        return JsonResponse({'error': 'Paramètre cellule requis (adresse)'},
                            status=status.HTTP_400_BAD_REQUEST)

    tables = load_tables(kind_id)
    row = (tables["datas"] or {}).get(cellule)
    if row is None:
        return JsonResponse({'error': f"La cellule {cellule} est introuvable."},
                            status=status.HTTP_404_NOT_FOUND)

    ast = excel_ref.parse_ast(row.get("calculation"))
    condition = None
    if isinstance(ast, dict) and str(ast.get("function", "")).upper() == "IF":
        arguments = ast.get("arguments") or []
        if len(arguments) == 3:
            condition = arguments[0]
    if condition is None:
        return JsonResponse({
            'cellule': cellule, 'lignes': None, 'mode': None,
            'raison': ("Cette colonne n'a pas la forme « SI(condition; "
                       "RECHERCHEV(…); \"\") » : elle se lit, elle ne se "
                       "réécrit pas ici."),
            'revisions': revisions_store.lire(kind_id,
                                              revisions_store.CIBLE_CONSEIL_REGLE,
                                              cellule),
        }, status=status.HTTP_200_OK)

    lecture = conseil_regles.decompiler(condition, tables, kind_id)
    return JsonResponse({
        'cellule': cellule,
        'lignes': lecture['lignes'],
        'mode': lecture['mode'],
        'mode_libelle': (conseil_regles.LIBELLE_MODE.get(lecture['mode'])
                         if lecture['mode'] else None),
        'raison': lecture['raison'],
        'verdict': lecture['analyse']['verdict'],
        'verdict_raison': lecture['analyse']['raison'],
        'revisions': revisions_store.lire(kind_id,
                                          revisions_store.CIBLE_CONSEIL_REGLE,
                                          cellule),
    }, status=status.HTTP_200_OK)
