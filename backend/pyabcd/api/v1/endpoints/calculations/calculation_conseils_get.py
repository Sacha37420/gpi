"""`POST /v1/calculationconseils` — l'inventaire des fiches de conseil.

Cette vue remplace, pour l'écran, la lecture d'une colonne de texte contenant
du HTML pré-assemblé. Elle rend un **inventaire** : une ligne par fiche, avec
son numéro, ses rubriques métier, le verdict de sa condition, et si elle sort
pour ce bâtiment.

Trois défauts qu'elle corrige, et c'est à ce titre qu'elle existe.

**Les vingt rubriques cessent d'être mortes.** Elles sont en base mais aucune
formule ne les cite ; le catalogue est donc servi sur toutes ses colonnes.
« Difficulté » redevient un champ, au lieu d'être une phrase dans un `<li>`.

**Les conditions structurellement toujours vraies sont nommées.** Une fiche qui
sort pour tous les bâtiments du parc s'affiche avec sa raison, et non comme une
recommandation ordinaire.

**Le grisage cesse de reposer sur une comparaison de mise en forme.** Il se
calculait en comparant les chaînes HTML d'un bâtiment et de son jumeau `_POT` ;
sans jumeau, rien n'était grisé et toutes les recommandations se présentaient
comme actives. Ici, les fiches sont identifiées **par leur numéro** grâce au
catalogue, les deux ensembles sont comparés, et l'absence de jumeau rend
`applicable_a_priori: null` — « on ne sait pas » — jamais `true`.

**Deux formes d'appel, et la raison de la seconde.** Un écran d'analyse affiche
une carte par bâtiment ; interroger cette vue une fois par carte faisait
refaire l'analyse du classeur autant de fois. Deux mesures : l'analyse du kind
est **mémorisée** (`kind_analysis_cache`, invalidée à l'import), et la vue
accepte une **liste de bâtiments** en un appel. Ce qui dépend du bâtiment —
quelles fiches il retient — reste calculé à chaque fois : c'est volatil, et le
mêler au cache serait faux.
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
from ...Utils import conseil_regles_store
from ...Excel import conseils, excel_ref, kind_analysis_cache, sheet_catalog
from ...Excel.formula_tree_builder import load_tables


def _catalogue_des_fiches(lecteur, catalogue_ref, index_colonne_bloc):
    """Le catalogue de fiches désigné par la plage que les formules citent.

    Les colonnes du numéro et du bloc sont **déduites de la plage et de l'index
    passé au `RECHERCHEV`**, jamais devinées : `data_adapt!U2:V86` avec un index
    2 donne la colonne 21 pour le numéro et la 22 pour le bloc.
    """
    feuille, cmin, lmin, cmax, lmax = excel_ref.decomposer_plage(catalogue_ref)
    if not feuille:
        return None, None, None
    catalogue = sheet_catalog.lire(lecteur, feuille)
    col_numero = cmin
    col_bloc = cmin + max(1, index_colonne_bloc or 2) - 1
    fiches = sheet_catalog.fiches_par_numero(catalogue, col_numero, col_bloc)
    return catalogue, fiches, {"col_numero": col_numero, "col_bloc": col_bloc,
                               "plage": catalogue_ref,
                               "row_min": lmin, "row_max": lmax}


def _analyser_le_kind(kind_id: int) -> dict:
    """Tout ce qui ne dépend que du classeur. Mémorisé, invalidé à l'import.

    Rien de ce qui dépend d'un bâtiment n'entre ici.
    """
    tables = load_tables(kind_id)
    indicateurs = conseils.indicateurs_de_conseil(tables["indicators"])
    if not indicateurs:
        return {"colonnes": [], "stocke": conseil_regles_store.lire(kind_id)}

    index_conso = conseils.index_consolidations(kind_id, tables)
    lecteur = sheet_catalog.LecteurDeFeuille(kind_id, tables)

    colonnes = []
    for indicator_row in indicateurs:
        analyse = conseils.analyser_indicateur(indicator_row, tables, index_conso)
        catalogue, fiches, plage = _catalogue_des_fiches(
            lecteur, analyse["catalogue_ref"], analyse["index_colonne"])
        colonnes.append({
            "analyse": analyse,
            "catalogue": catalogue,
            "fiches": fiches or {},
            "plage": plage,
            "colonne_sql": simplify(indicator_row["name"]),
        })
    return {"colonnes": colonnes, "stocke": conseil_regles_store.lire(kind_id)}


def analyse_du_kind(kind_id: int) -> dict:
    return kind_analysis_cache.obtenir(kind_id, "conseils",
                                       lambda: _analyser_le_kind(kind_id))


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'kind_id'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'kind_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'bat_id': openapi.Schema(
                type=openapi.TYPE_STRING,
                description="Facultatif. Sans lui, l'inventaire est rendu sans "
                            "la colonne « retenue » : c'est la vue de la "
                            "méthode, pas celle d'un bâtiment."),
            'bat_id_pot': openapi.Schema(
                type=openapi.TYPE_STRING,
                description="Le jumeau « potentiel » du bâtiment. Sans lui, "
                            "`applicable_a_priori` vaut null — « on ne sait "
                            "pas » — et jamais true."),
            'batiments': openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(type=openapi.TYPE_OBJECT),
                description="[{bat_id, bat_id_pot}] — plusieurs bâtiments en un "
                            "appel. L'analyse du classeur n'est alors faite "
                            "qu'une fois. Le résultat est dans `par_batiment` ; "
                            "les champs `retenue` des fiches restent nuls, "
                            "puisqu'ils ne voudraient rien dire pour un lot."),
        },
    ),
    responses={
        200: openapi.Response(description="Inventaire des fiches"),
        400: openapi.Response(description="Paramètres manquants ou invalides"),
        401: openapi.Response(description="Utilisateur non autorisé"),
    },
    tags=['Calculs']
)
@api_view(['POST'])
@parser_classes([JSONParser])
def calculation_conseils_get(request):
    A = autorization(request.user.get("email"))

    try:
        group_id = int(request.data.get('group_id'))
        kind_id = int(request.data.get('kind_id'))
    except (TypeError, ValueError):
        return JsonResponse(
            {'error': 'Paramètres group_id et kind_id requis (entiers)'},
            status=status.HTTP_400_BAD_REQUEST)

    if not A.group(group_id):
        return JsonResponse({'error': 'Utilisateur non autorisé'},
                            status=status.HTTP_401_UNAUTHORIZED)

    group = database("usergroup").get_rows_from_attr("id", group_id)
    if not group or "tablename" not in group[0]:
        return JsonResponse({'error': 'GROUPE_INCONNU'},
                            status=status.HTTP_400_BAD_REQUEST)
    basename = group[0]["tablename"]

    bat_id = request.data.get('bat_id')
    bat_id_pot = request.data.get('bat_id_pot')
    lot = request.data.get('batiments')
    if lot is not None and not isinstance(lot, list):
        return JsonResponse({'error': "« batiments » doit être une liste."},
                            status=status.HTTP_400_BAD_REQUEST)

    kind = analyse_du_kind(kind_id)
    avertissements = []
    if not kind["colonnes"]:
        return JsonResponse({
            'kind_id': kind_id,
            'group_id': group_id,
            'colonnes_de_conseil': [],
            'avertissements': ["Cette méthode de calcul ne porte aucune colonne "
                               "de conseil (aucun indicateur dont le nom "
                               "commence par « Conseil »)."],
        }, status=status.HTTP_200_OK)

    if kind["stocke"] is None:
        avertissements.append(
            "Les règles de cette méthode n'ont jamais été analysées à l'import : "
            "les verdicts affichés sont calculés à la demande. Ils seront "
            "enregistrés au prochain import du classeur.")

    # Une seule lecture de la table d'indicateurs du groupe, pour tous les
    # bâtiments demandés et toutes les colonnes de conseil.
    demandes = []
    if lot is not None:
        for entree in lot:
            if isinstance(entree, dict) and entree.get('bat_id'):
                demandes.append((entree['bat_id'], entree.get('bat_id_pot')))
    elif bat_id:
        demandes.append((bat_id, bat_id_pot))

    ids_a_lire = {b for paire in demandes for b in paire if b}
    lignes_par_bat = _lignes_indicateurs(basename, ids_a_lire)

    sorties = []
    par_batiment = {}
    for colonne in kind["colonnes"]:
        retenus_par_bat = {}
        for identifiant in ids_a_lire:
            valeur = (lignes_par_bat.get(str(identifiant)) or {}).get(
                colonne["colonne_sql"])
            retenus_par_bat[str(identifiant)] = conseils.numeros_retenus(
                valeur, colonne["fiches"])

        unique = demandes[0] if (lot is None and len(demandes) == 1) else None
        retenus = retenus_par_bat.get(str(unique[0])) if unique else None
        retenus_pot = (retenus_par_bat.get(str(unique[1]))
                       if unique and unique[1] else None)

        sorties.append(_assembler(colonne, kind["stocke"], retenus, retenus_pot,
                                  avertissements))

        if lot is not None:
            for identifiant, jumeau in demandes:
                reels = retenus_par_bat.get(str(identifiant)) or []
                potentiels = (retenus_par_bat.get(str(jumeau))
                              if jumeau else None)
                bloc = par_batiment.setdefault(str(identifiant), {})
                bloc[colonne["colonne_sql"]] = {
                    'retenues': reels,
                    'retenues_potentiel': potentiels,
                    'applicable_a_priori': (
                        None if potentiels is None else
                        {n: not (n in reels and n in potentiels)
                         for n in colonne["fiches"]}),
                }

    reponse = {
        'kind_id': kind_id,
        'group_id': group_id,
        'bat_id': bat_id,
        'bat_id_pot': bat_id_pot,
        'colonnes_de_conseil': sorties,
        'avertissements': avertissements,
    }
    if lot is not None:
        reponse['par_batiment'] = par_batiment
    return JsonResponse(reponse, status=status.HTTP_200_OK)


def _lignes_indicateurs(basename, bat_ids):
    """`{bat_id: {colonne: valeur}}` pour tous les bâtiments demandés, en une fois.

    Lue dans `{groupe}indicators` : une colonne de conseil est un indicateur,
    quelle que soit la convention de son contenu.
    """
    if not bat_ids:
        return {}
    DB = database(f"{basename}indicators")
    if not DB.check().exist():
        return {}
    rows = DB.get_rows_from_attr("id", [b for b in bat_ids])
    sortie = {}
    for row in rows or []:
        sortie[str(row.get("id"))] = {simplify(k): v for k, v in row.items()}
    return sortie


def _assembler(colonne, stocke, retenus, retenus_pot, avertissements):
    """Une ligne d'inventaire par fiche du catalogue, règle comprise."""
    analyse = colonne["analyse"]
    catalogue = colonne["catalogue"]
    fiches = colonne["fiches"]
    par_numero = analyse["par_numero"]

    if catalogue and catalogue.get("contient_formules"):
        _ajouter(avertissements,
                 f"La table « {catalogue['sheet']} » contient des cellules "
                 f"calculées : leur valeur n'est pas lisible dans l'inventaire.")
    if catalogue and catalogue.get("truncated"):
        _ajouter(avertissements,
                 f"La table « {catalogue['sheet']} » a été tronquée pour tenir "
                 f"dans la réponse : l'inventaire est incomplet.")
    for doublon in analyse["doublons"]:
        _ajouter(avertissements,
                 f"Le numéro de fiche {doublon['numero']} apparaît deux fois : "
                 f"{doublon['garde']} est pris en compte, {doublon['mort']} est "
                 f"mort.")

    lignes = []
    numeros = sorted(set(fiches) | set(par_numero), key=_tri_numerique)
    for numero in numeros:
        fiche = fiches.get(numero)
        colonne_fiche = par_numero.get(numero)
        condition = colonne_fiche["condition"] if colonne_fiche else None

        if colonne_fiche is not None and stocke is not None:
            # Le verdict enregistré fait foi : c'est lui qui a été produit par
            # l'analyse du classeur, pas celui qu'on vient de recalculer.
            enregistre = stocke.get(colonne_fiche["cellule"])
            if enregistre:
                condition = {**condition, **{
                    "verdict": enregistre["verdict"],
                    "raison": enregistre["raison"],
                    "seuil": enregistre["seuil"],
                    "operateur": enregistre["operateur"],
                    "votes": enregistre["votes"] or condition["votes"],
                    "champs": enregistre["champs"] or condition["champs"],
                }}

        retenue = None if retenus is None else (numero in retenus)
        retenue_pot = None if retenus_pot is None else (numero in retenus_pot)
        # Une fiche présente dans les deux versions sort quoi qu'on améliore :
        # elle est probablement non applicable. L'absence de jumeau rend `null`,
        # pas `false` — sinon un parc sans jumeau présente tout comme actif.
        applicable = None
        if retenue is not None and retenue_pot is not None:
            applicable = not (retenue and retenue_pot)

        lignes.append({
            'numero': numero,
            'row': fiche['row'] if fiche else None,
            'cellule': colonne_fiche['cellule'] if colonne_fiche else None,
            'au_catalogue': fiche is not None,
            'a_une_regle': colonne_fiche is not None,
            'rubriques': fiche['rubriques'] if fiche else [],
            'rubriques_remplies': fiche['rubriques_remplies'] if fiche else 0,
            'rubriques_total': fiche['rubriques_total'] if fiche else 0,
            # Le bloc HTML reste servi pour la convention en place, mais
            # l'écran rend les rubriques : le bloc est une pièce de
            # compatibilité, pas la source d'affichage.
            'bloc': fiche['bloc'] if fiche else None,
            'retenue': retenue,
            'retenue_potentiel': retenue_pot,
            'applicable_a_priori': applicable,
            'condition': condition,
            'votes_pour': (sum(1 for v in condition['votes']
                               if v.get('poids_vrai', 0) > 0)
                           if condition else 0),
            'votes_total': len(condition['votes']) if condition else 0,
        })

    def _compte(verdict):
        return sum(1 for ligne in lignes
                   if ligne['condition']
                   and ligne['condition']['verdict'] == verdict)

    return {
        'indicator_id': analyse['indicator_id'],
        'name': analyse['name'],
        'column': colonne["colonne_sql"],
        'excel_simple_name': analyse['excel_simple_name'],
        'catalogue': ({'sheet': catalogue['sheet'],
                       'headers': catalogue['headers'],
                       'cols': catalogue['cols'],
                       'col_letters': catalogue['col_letters'],
                       'n_rows': catalogue['n_rows'],
                       'n_cols': catalogue['n_cols']} if catalogue else None),
        'plage': colonne["plage"],
        'fiches': lignes,
        'n_fiches': len(lignes),
        'n_regles': len(analyse['colonnes']),
        'n_sans_regle': sum(1 for ligne in lignes if not ligne['a_une_regle']),
        'n_hors_catalogue': sum(1 for ligne in lignes if not ligne['au_catalogue']),
        'n_toujours_vraies': _compte(conseils.VERDICT_TOUJOURS_VRAIE),
        'n_jamais_vraies': _compte(conseils.VERDICT_JAMAIS_VRAIE),
        'n_retenues': sum(1 for ligne in lignes if ligne['retenue']),
        'verdicts_enregistres': stocke is not None,
    }


def _ajouter(liste, message):
    """Un avertissement n'est dit qu'une fois, même sur plusieurs colonnes."""
    if message not in liste:
        liste.append(message)


def _tri_numerique(numero):
    try:
        return (0, int(str(numero).strip()))
    except (TypeError, ValueError):
        return (1, str(numero))
