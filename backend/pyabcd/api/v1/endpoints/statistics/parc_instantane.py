# -*- coding: utf-8 -*-
"""`POST /v1/parcinstantane` — un appel, une réponse, une date.

**Pourquoi un instantané et non des appels.** Un rapport de parc se construit
aujourd'hui en vingt-six appels : `/v1/valuedatas`, puis `/v1/statsgetdata` et
`/v1/statsgetdistrib` par chapitre, puis `/v1/parcmodulesget` par bloc de
module. Chacun résout les populations de son côté (`Groups.get_bats_id`, trois
fois par appel), et l'export relance l'analyse : deux graphiques côte à côte
peuvent décrire deux états du parc. Ici, les populations sont résolues **une
fois**, tous les chiffres portent la même date, et c'est cette date que le pied
de page du rapport écrit.

**Ce que cet endpoint corrige, et ce qu'il ne touche pas.** Il honore les
`seuils` et le `sens` déclarés par chaque méthode de calcul, là où
`/v1/statsgetdata` découpe tout aux valeurs 1,5 / 2,5 / 3,5. Les deux endpoints
interactifs **restent** : ils servent la page d'analyse, qui n'a besoin ni de la
matrice ni du croisement. L'instantané est le chemin du rapport, et il réemploie
leur SQL — `_query_param_stats` et `_query_distribution` — au lieu d'en écrire
un second.

**Trois refus assumés :**

1. **Pas de catégorie sur une grandeur physique sans seuils.** Une colonne
   réservée (« BT … », « PR … ») dont aucune méthode ne déclare de seuils reçoit
   `categories: null` et la raison écrite à côté, au lieu de quatre comptes dont
   un vaudrait tout le parc. C'est le piège que le gardien d'affichage avertit
   déjà (`display/guard._verifier_categories_sur_grandeur`) ; ici il est évité.
2. **La complétude est une donnée de premier rang**, par indicateur :
   `renseignes`, `incomplets` (les `-1`, le calcul n'a pas conclu) et `absents`
   (rien en base). La page d'analyse, elle, affiche le `null_count` du **premier
   paramètre de la liste** comme un chiffre de parc — chaque indicateur a sa
   propre complétude, et le rapport doit l'écrire ainsi.
3. **Aucune valeur par bâtiment ne sort d'ici sans être demandée.** La matrice
   n'est lue que si un croisement est demandé, et ce qui en ressort est un
   classement plafonné et des profils de classe, jamais la matrice elle-même.
"""

import json
from datetime import datetime, timezone

from django.http import JsonResponse
from rest_framework.decorators import api_view
from rest_framework import status
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi

from ...Database.BDD import database
from ...Utils.access_key_decorator import accept_access_key
from ...Utils.basic_extraction import Groups
from ...Utils.Text import simplify
from ...statistiques import seuils as sl
from ...statistiques.croisement import croiser
from ...transversalite import catalogue as cat
from ..groups.group_catalogue import kind_ids_du_groupe
from ..values.indicateur_final import indicateur_final
from ._colonnes import repartir
from .stats_get_data import _empty_stats, _query_param_stats, _stats_for_population
from .stats_get_distrib import _query_distribution

#: Garde-fous. Un rapport n'est pas une sortie de données : au-delà de ces
#: plafonds, ce n'est plus un document, c'est un export qui a pris la place
#: d'un export.
SECTIONS_MAX = 20
PIRES_MAX = 50
CLASSEMENT_MAX = 500
BINS_DEFAUT = 20
BINS_MAX = 200
CLASSES_MIN, CLASSES_MAX = 2, 8

#: Les trois identifiants d'une ligne de parc, sous leur forme de colonne.
COLONNES_IDENTIFIANTS = {
    "id_site": simplify("Id Site"),
    "id_batiment": simplify("Id Batiment"),
    "id_section": simplify("Id Section"),
}

#: Comment le regroupement est choisi. « auto » laisse le module pur décider
#: selon l'effectif ; les deux autres forcent, en déplaçant le seuil de bascule
#: — il n'y a donc qu'un seul endroit qui décide, et c'est `croisement.py`.
BASCULES = {"auto": None, "ward": 10 ** 9, "kmeans2": 0}


# ── Métadonnées des indicateurs ───────────────────────────────────────────────


def _ligne_groupe(group_id):
    lignes = database("usergroup").get_rows_from_attr("id", group_id)
    return lignes[0] if lignes else {}


def _description_indicateur(ligne, kind_id, kind_nom, finale):
    """Ce qu'on sait d'un indicateur déclaré par une méthode de calcul."""
    seuils = None
    if ligne.get("seuils"):
        try:
            seuils = sl.normaliser_seuils(json.loads(ligne["seuils"]))
        except (ValueError, TypeError):
            seuils = None
    titres = None
    if ligne.get("titres"):
        try:
            titres = json.loads(ligne["titres"])
        except (ValueError, TypeError):
            titres = None
    nom = ligne.get("name") or ""
    return {
        "nom": nom,
        "kind_id": kind_id,
        "kind": kind_nom,
        "kinds": [kind_nom] if kind_nom else [],
        "finale": bool(finale),
        "reservee": False,
        "unite": None,
        "seuils": list(seuils) if seuils else None,
        "seuils_declares": seuils is not None,
        "sens": sl.normaliser_sens(ligne.get("sens")),
        "titres": list(sl.normaliser_titres(titres)),
        # Une valeur « conseil » est un texte : aucune statistique ne s'y
        # calcule, et c'est déjà ainsi que `/v1/valuedatas` la type.
        "texte": "conseil" in nom.lower(),
    }


def _metadonnees(group_row):
    """`{colonne: description}` pour les indicateurs des méthodes du groupe, et
    pour les colonnes réservées que les modules projettent dans son parc.

    Deux méthodes peuvent déclarer un indicateur de même nom : c'est **une**
    colonne, et la première rencontrée décrit ses seuils. Les autres méthodes
    sont alors ajoutées à `kinds` plutôt que perdues — sans quoi un rapport
    pourrait attribuer à une méthode un seuil venu d'une autre sans qu'on puisse
    le voir.
    """
    kinds = {k.get("id"): k.get("name") for k in database("kind").get_all_rows() or []}
    DB_ind = database("indicators")
    meta = {}
    for kind_id in kind_ids_du_groupe(group_row):
        lignes = DB_ind.get_rows_from_attr("kind_id", kind_id) or []
        final = indicateur_final(lignes)
        id_final = (final or {}).get("id")
        for ligne in lignes:
            nom = ligne.get("name") or ""
            colonne = simplify(nom)
            if not colonne:
                continue
            if colonne in meta:
                nom_kind = kinds.get(kind_id)
                if nom_kind and nom_kind not in meta[colonne]["kinds"]:
                    meta[colonne]["kinds"].append(nom_kind)
                meta[colonne]["finale"] = meta[colonne]["finale"] or ligne.get("id") == id_final
                continue
            meta[colonne] = _description_indicateur(
                ligne, kind_id, kinds.get(kind_id), ligne.get("id") == id_final
            )

    for entree in cat.CATALOGUE:
        if entree.colonne in meta:
            continue
        meta[entree.colonne] = {
            "nom": entree.nom,
            "kind_id": None,
            "kind": cat.LIBELLE_SOURCE[entree.source],
            "kinds": [cat.LIBELLE_SOURCE[entree.source]],
            "finale": False,
            "reservee": True,
            "unite": entree.unite or None,
            "seuils": None,
            "seuils_declares": False,
            "sens": sl.SENS_DIRECT,
            "titres": list(sl.TITRES_NOTE),
            "texte": entree.type_input in ("str", "Oui/Non"),
        }
    return meta


def _description_de(meta, colonne):
    """La description d'une colonne, ou une description minimale pour une
    colonne du parc qu'aucune méthode ne déclare plus (indicateur renommé).

    Minimale et non absente : la colonne existe, elle porte des valeurs, et la
    taire ferait disparaître un chapitre sans un mot.
    """
    if colonne in meta:
        return meta[colonne]
    return {
        "nom": colonne,
        "kind_id": None,
        "kind": None,
        "kinds": [],
        "finale": False,
        "reservee": False,
        "unite": None,
        "seuils": None,
        "seuils_declares": False,
        "sens": sl.SENS_DIRECT,
        "titres": list(sl.TITRES_NOTE),
        "texte": False,
        "inconnue": True,
    }


def _bornes_et_raison(description):
    """`(bornes, source, raison)` — comment cette colonne se catégorise.

    Trois cas, et un seul refuse de catégoriser :

    - seuils déclarés par la méthode → ce sont eux, avec son sens ;
    - aucun seuil, mais une note de méthode → l'échelle 1,5 / 2,5 / 3,5, ce que
      les statistiques font déjà. Aucune régression ;
    - aucun seuil **et** une grandeur physique (colonne réservée, porteuse d'une
      unité) → **aucune catégorie**. Découper des kWh à 1,5 rangerait tout le
      parc dans « très mauvais », et le tableau aurait l'air juste.
    """
    if description["seuils_declares"]:
        return (
            sl.bornes(description["seuils"], description["sens"]),
            "seuils de la méthode",
            None,
        )
    if description["reservee"]:
        unite = description["unite"]
        return None, None, (
            "aucune catégorie : cette colonne est une grandeur physique"
            + (f" (en {unite})" if unite else "")
            + " et sa méthode ne déclare pas de seuils. Les découper à 1,5 / 2,5 / 3,5 "
              "rangerait tout le parc dans une seule catégorie."
        )
    return sl.bornes(None, description["sens"]), "échelle de note par défaut", None


# ── Lecture du parc ───────────────────────────────────────────────────────────


def _lire_colonnes(db, colonnes, bat_ids):
    """`{id: {colonne: valeur}}` — une requête, toutes les colonnes demandées.

    Les noms ont déjà été validés par `repartir()` : ils existent dans la table
    et ne contiennent pas de guillemet. C'est la seule lecture par bâtiment de
    tout l'instantané.
    """
    if not colonnes or not bat_ids:
        return {}
    selection = ", ".join(f'"{c}"' for c in colonnes)
    sql = (
        f'SELECT id, {selection} FROM {db.table_scheme}.{db.table_name} '
        f'WHERE id = ANY(%s)'
    )
    lues = {}
    for ligne in db.executeall(sql, [bat_ids]) or []:
        lues[ligne[0]] = dict(zip(colonnes, ligne[1:]))
    return lues


def _lire_identifiants(db_inp, bat_ids):
    """`{id: {id_site, id_batiment, id_section}}`, pour nommer un bâtiment.

    Un classement d'identifiants internes ne se lit pas : un rapport doit écrire
    « site S1, bâtiment B3 ». Les colonnes absentes sont simplement omises.
    """
    if not bat_ids or not db_inp.check().exist():
        return {}
    presentes = set(db_inp.get_columns())
    demandees = {cle: col for cle, col in COLONNES_IDENTIFIANTS.items() if col in presentes}
    if not demandees:
        return {}
    lues = _lire_colonnes(db_inp, list(demandees.values()), bat_ids)
    return {
        identifiant: {
            cle: valeurs.get(col) for cle, col in demandees.items()
        }
        for identifiant, valeurs in lues.items()
    }


# ── Lecture de la demande ─────────────────────────────────────────────────────


def _entier(valeur, defaut, minimum, maximum):
    try:
        return max(minimum, min(int(valeur), maximum))
    except (TypeError, ValueError):
        return defaut


def _sections_demandees(body):
    """`(sections, erreur)` — les chapitres demandés, validés."""
    brutes = body.get("sections")
    if not isinstance(brutes, list) or not brutes:
        return None, "MISSING_SECTIONS"
    if len(brutes) > SECTIONS_MAX:
        return None, "TROP_DE_SECTIONS"
    sections = []
    for brute in brutes:
        if not isinstance(brute, dict):
            return None, "SECTION_INVALIDE"
        parametres = brute.get("parameters")
        if not isinstance(parametres, list):
            return None, "SECTION_SANS_PARAMETRE"
        parametres = [p for p in parametres if isinstance(p, str) and p]
        if not parametres:
            return None, "SECTION_SANS_PARAMETRE"
        kind_id = brute.get("kind_id", -1)
        try:
            kind_id = int(kind_id)
        except (TypeError, ValueError):
            return None, "KIND_ID_INVALIDE"
        sections.append({
            "kind_id": kind_id,
            "parameters": parametres,
            "bins": _entier(brute.get("bins"), BINS_DEFAUT, 2, BINS_MAX),
            "distributions": brute.get("distributions", True) is not False,
        })
    return sections, None


def _colonnes_du_croisement(demande, meta):
    """Les colonnes à croiser.

    Par défaut, **l'indicateur final de chaque méthode du groupe** : c'est
    exactement ce que `/v1/valuedatas?kind_id=-1` rend, soit une note de synthèse
    par méthode. `parameters` restreint cette liste — c'est par là que
    `kind_parameters["-1"]`, réglé dans l'éditeur de tableau de bord, arrive
    jusqu'ici, sans que le serveur ait à lire un template d'affichage.
    """
    kind_id = demande.get("kind_id", -1)
    try:
        kind_id = int(kind_id)
    except (TypeError, ValueError):
        kind_id = -1

    if kind_id < 0:
        candidates = [c for c, d in meta.items() if d["finale"] and not d["texte"]]
    else:
        candidates = [
            c for c, d in meta.items()
            if d["kind_id"] == kind_id and not d["texte"] and not d["reservee"]
        ]
    candidates.sort(key=lambda c: (meta[c]["kind"] or "", meta[c]["nom"]))

    demandees = demande.get("parameters")
    if isinstance(demandees, list) and demandees:
        voulues = [p for p in demandees if isinstance(p, str)]
        retenues = [c for c in candidates if c in voulues]
        # Une colonne demandée qui n'est pas un indicateur final reste admise :
        # un administrateur peut vouloir croiser autre chose, et `repartir()`
        # dira si elle existe.
        retenues += [c for c in voulues if c not in retenues]
        candidates = retenues
    return kind_id, candidates


# ── Endpoint ──────────────────────────────────────────────────────────────────


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['group_id', 'sections'],
        properties={
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID du groupe'),
            'sections': openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        'kind_id': openapi.Schema(type=openapi.TYPE_INTEGER,
                                                  description='Méthode du chapitre, -1 pour « toutes »'),
                        'parameters': openapi.Schema(type=openapi.TYPE_ARRAY,
                                                     items=openapi.Items(type=openapi.TYPE_STRING)),
                        'bins': openapi.Schema(type=openapi.TYPE_INTEGER, default=BINS_DEFAUT),
                        'distributions': openapi.Schema(type=openapi.TYPE_BOOLEAN, default=True),
                    },
                ),
                description="Un chapitre par méthode. Les paramètres sont des noms de colonnes.",
            ),
            'croisement': openapi.Schema(
                type=openapi.TYPE_OBJECT,
                description=("Croisement automatique. Absent, aucune matrice n'est lue. "
                             "`kind_id: -1` croise l'indicateur final de chaque méthode."),
                properties={
                    'kind_id': openapi.Schema(type=openapi.TYPE_INTEGER, default=-1),
                    'parameters': openapi.Schema(type=openapi.TYPE_ARRAY,
                                                 items=openapi.Items(type=openapi.TYPE_STRING)),
                    'methode': openapi.Schema(type=openapi.TYPE_STRING, enum=list(BASCULES),
                                              default='auto'),
                    'classes': openapi.Schema(type=openapi.TYPE_INTEGER, nullable=True),
                    'completude_min': openapi.Schema(type=openapi.TYPE_NUMBER, default=0.6),
                    'pires': openapi.Schema(type=openapi.TYPE_INTEGER, default=8),
                    'classement': openapi.Schema(type=openapi.TYPE_INTEGER, default=50),
                },
            ),
            'filtre_principal': openapi.Schema(type=openapi.TYPE_ARRAY,
                                               items=openapi.Items(type=openapi.TYPE_OBJECT)),
            'filtre_secondaire': openapi.Schema(type=openapi.TYPE_ARRAY,
                                                items=openapi.Items(type=openapi.TYPE_OBJECT)),
        }
    ),
    responses={
        200: openapi.Response(description="Instantané de parc : populations, indicateurs, chapitres, croisement"),
        400: openapi.Response(description='Demande invalide'),
        401: openapi.Response(description='Utilisateur non autorisé'),
        500: openapi.Response(description='Erreur serveur'),
    },
    tags=['Statistics']
)
@api_view(['POST'])
@accept_access_key
def parc_instantane(request):
    """Un instantané de parc : tout ce qu'un rapport doit citer, en un appel."""
    try:
        body = json.loads(request.body.decode('utf-8'))
    except Exception:
        return JsonResponse({'error': 'INVALID_JSON'}, status=status.HTTP_400_BAD_REQUEST)

    group_id = body.get('group_id')
    filtre_p = body.get('filtre_principal') or []
    filtre_s = body.get('filtre_secondaire') or []
    with_pot = bool(body.get('with_pot', False))
    pot_only = bool(body.get('pot_only', False))

    if hasattr(request, 'api_key_info'):
        group_id = int(request.api_key_info['group_id'])
    else:
        if not group_id:
            return JsonResponse({'error': 'MISSING_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            group_id = int(group_id)
        except (ValueError, TypeError):
            return JsonResponse({'error': 'INVALID_GROUP_ID'}, status=status.HTTP_400_BAD_REQUEST)
        if not Groups(group_id).autorize(request.user.get('email')):
            return JsonResponse({'error': 'Utilisateur non autorisé'},
                                status=status.HTTP_401_UNAUTHORIZED)

    sections, erreur = _sections_demandees(body)
    if erreur:
        return JsonResponse({'error': erreur}, status=status.HTTP_400_BAD_REQUEST)

    demande_croisement = body.get('croisement')
    if demande_croisement is not None and not isinstance(demande_croisement, dict):
        return JsonResponse({'error': 'CROISEMENT_INVALIDE'}, status=status.HTTP_400_BAD_REQUEST)
    if demande_croisement is not None:
        methode = demande_croisement.get('methode', 'auto') or 'auto'
        if methode not in BASCULES:
            return JsonResponse({'error': 'METHODE_INCONNUE'}, status=status.HTTP_400_BAD_REQUEST)

    grp = Groups(group_id)
    prefix = grp.tablePrefix
    if isinstance(prefix, dict):
        return JsonResponse({'error': 'GROUPE_INCONNU'}, status=status.HTTP_400_BAD_REQUEST)

    db_ind = database(f"{prefix}indicators")
    db_inp = database(f"{prefix}inputs")
    cols_ind = set(db_ind.get_columns()) if db_ind.check().exist() else set()
    cols_inp = set(db_inp.get_columns()) if db_inp.check().exist() else set()

    try:
        meta = _metadonnees(_ligne_groupe(group_id))

        # ── Les populations, résolues UNE fois pour tout l'instantané ────────
        ids_parc = grp.get_bats_id(offset=0, limit=-1, mainFilter=[], subFilter=[],
                                   with_pot=with_pot, pot_only=pot_only)
        ids_p = grp.get_bats_id(offset=0, limit=-1, mainFilter=filtre_p, subFilter=[],
                                with_pot=with_pot, pot_only=pot_only) if filtre_p else None
        ids_s = grp.get_bats_id(offset=0, limit=-1, mainFilter=filtre_p, subFilter=filtre_s,
                                with_pot=with_pot, pot_only=pot_only) \
            if filtre_p and filtre_s else None

        # ── Les chapitres ────────────────────────────────────────────────────
        colonnes_vues = []
        bornes_par_colonne, raisons = {}, {}
        rendu_sections = []

        for section in sections:
            params_ind, params_inp, ignores = repartir(section["parameters"], cols_ind, cols_inp)
            # Une colonne de texte — une valeur « conseil », une colonne réservée
            # « oui/non » — ferait échouer `AVG` et emporterait TOUT l'instantané
            # sur une seule requête. Elle est écartée et nommée : un chapitre qui
            # perd une colonne sans un mot se cherche longtemps.
            textes = [c for c in params_ind + params_inp if _description_de(meta, c)["texte"]]
            params_ind = [c for c in params_ind if c not in textes]
            params_inp = [c for c in params_inp if c not in textes]
            retenues = params_ind + params_inp
            for colonne in retenues:
                if colonne in bornes_par_colonne:
                    continue
                bornes, source, raison = _bornes_et_raison(_description_de(meta, colonne))
                bornes_par_colonne[colonne] = bornes
                raisons[colonne] = (source, raison)
                colonnes_vues.append(colonne)

            statistiques = {}
            if retenues:
                stats_parc = _stats_for_population(db_ind, db_inp, params_ind, params_inp,
                                                   ids_parc, bornes_par_colonne)
                stats_p = _stats_for_population(db_ind, db_inp, params_ind, params_inp,
                                                ids_p, bornes_par_colonne) \
                    if ids_p is not None else None
                stats_s = _stats_for_population(db_ind, db_inp, params_ind, params_inp,
                                                ids_s, bornes_par_colonne) \
                    if ids_s is not None else None
                for colonne in retenues:
                    statistiques[colonne] = {
                        "no_filter": stats_parc.get(colonne, _empty_stats()),
                        "principal_filter": stats_p.get(colonne) if stats_p is not None else None,
                        "secondary_filter": stats_s.get(colonne) if stats_s is not None else None,
                    }

            distributions = {}
            if section["distributions"]:
                for colonne in params_ind:
                    distributions[colonne] = _query_distribution(
                        db_ind, colonne, ids_parc, ids_p, ids_s, section["bins"])
                for colonne in params_inp:
                    distributions[colonne] = _query_distribution(
                        db_inp, colonne, ids_parc, ids_p, ids_s, section["bins"])

            rendu_sections.append({
                "kind_id": section["kind_id"],
                "parameters": retenues,
                "bins": section["bins"],
                "ignores": ignores,
                "textes": textes,
                "statistiques": statistiques,
                "distributions": distributions,
            })

        # ── Le croisement ────────────────────────────────────────────────────
        rendu_croisement = None
        if demande_croisement is not None:
            rendu_croisement = _croiser_le_parc(
                demande_croisement, meta, db_ind, db_inp, cols_ind, cols_inp,
                ids_parc, ids_p, ids_s,
            )
            for colonne in rendu_croisement["indicateurs"]:
                if colonne not in bornes_par_colonne:
                    bornes, source, raison = _bornes_et_raison(_description_de(meta, colonne))
                    bornes_par_colonne[colonne] = bornes
                    raisons[colonne] = (source, raison)
                    colonnes_vues.append(colonne)

        # ── Les indicateurs cités, et leur complétude sur le parc ────────────
        completudes = _completudes(db_ind, db_inp, cols_ind, cols_inp, colonnes_vues,
                                   rendu_sections, ids_parc)
        indicateurs = {}
        for colonne in colonnes_vues:
            description = dict(_description_de(meta, colonne))
            source, raison = raisons.get(colonne, (None, None))
            description["categories"] = source
            if raison:
                description["categories_raison"] = raison
            description.update(completudes.get(colonne, {}))
            indicateurs[colonne] = description

        return JsonResponse({
            "instantane": {
                "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "group_id": group_id,
                "populations": {
                    "parc": len(ids_parc),
                    "filtre_principal": len(ids_p) if ids_p is not None else None,
                    "filtre_secondaire": len(ids_s) if ids_s is not None else None,
                },
                "filtres_lisibles": {
                    "principal": _libelle_principal(filtre_p, meta),
                    "secondaire": _libelle_secondaire(filtre_s, meta),
                },
            },
            "indicateurs": indicateurs,
            "sections": rendu_sections,
            "croisement": rendu_croisement,
        }, status=status.HTTP_200_OK)

    except Exception as e:
        return JsonResponse({'error': f'ERREUR_INSTANTANE: {str(e)}'},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)


def _completudes(db_ind, db_inp, cols_ind, cols_inp, colonnes, rendu_sections, ids_parc):
    """`renseignes` / `incomplets` / `absents` par indicateur, sur le parc entier.

    Les chiffres sont repris des chapitres déjà calculés quand ils y figurent :
    une colonne citée par un chapitre ne donne pas une requête de plus. Celles
    que seul le croisement nomme en coûtent une chacune, sans catégorie.
    """
    deja = {}
    for section in rendu_sections:
        for colonne, stats in section["statistiques"].items():
            deja.setdefault(colonne, stats.get("no_filter"))

    total = len(ids_parc)
    sorties = {}
    for colonne in colonnes:
        stats = deja.get(colonne)
        if stats is None:
            params_ind, params_inp, _ = repartir([colonne], cols_ind, cols_inp)
            if params_ind:
                stats = _query_param_stats(db_ind, params_ind[0], ids_parc, None)
            elif params_inp:
                stats = _query_param_stats(db_inp, params_inp[0], ids_parc, None)
            else:
                continue
        presentes = int(stats.get("count") or 0)
        renseignes = int(stats.get("valid_count") or 0)
        sorties[colonne] = {
            "renseignes": renseignes,
            "incomplets": presentes - renseignes,
            "absents": max(0, total - presentes),
            "completude": round(renseignes / total, 4) if total else 0.0,
        }
    return sorties


def _croiser_le_parc(demande, meta, db_ind, db_inp, cols_ind, cols_inp, ids_parc, ids_p, ids_s):
    """Lit la matrice de la population la plus restreinte, et la croise.

    **La population la plus restreinte**, c'est-à-dire la même que celle des
    blocs de module du tableau de bord (`filtre_final`) : un rapport dont le
    classement porterait sur tout le parc alors que ses graphiques décrivent une
    sélection désignerait des bâtiments absents de ses propres figures.
    """
    if ids_s is not None:
        population, nom_population = ids_s, "filtre_secondaire"
    elif ids_p is not None:
        population, nom_population = ids_p, "filtre_principal"
    else:
        population, nom_population = ids_parc, "parc"

    kind_id, voulues = _colonnes_du_croisement(demande, meta)
    params_ind, params_inp, ignores = repartir(voulues, cols_ind, cols_inp)

    classes = demande.get("classes")
    if classes is not None:
        classes = _entier(classes, None, CLASSES_MIN, CLASSES_MAX)
    try:
        completude_min = float(demande.get("completude_min", 0.6))
    except (TypeError, ValueError):
        completude_min = 0.6
    completude_min = min(1.0, max(0.0, completude_min))
    bascule = BASCULES.get(demande.get("methode", "auto") or "auto")

    # Une colonne de texte ne se croise pas. `croiser()` la retirerait de toute
    # façon, mais avec la raison « moins de deux valeurs », qui serait fausse.
    params_ind = [c for c in params_ind if not _description_de(meta, c)["texte"]]
    params_inp = [c for c in params_inp if not _description_de(meta, c)["texte"]]
    colonnes = params_ind + params_inp
    valeurs_ind = _lire_colonnes(db_ind, params_ind, population)
    valeurs_inp = _lire_colonnes(db_inp, params_inp, population)
    identifiants = _lire_identifiants(db_inp, population)

    lignes = [
        {
            "id": identifiant,
            "identifiants": identifiants.get(identifiant, {}),
            "valeurs": {
                **(valeurs_ind.get(identifiant) or {}),
                **(valeurs_inp.get(identifiant) or {}),
            },
        }
        for identifiant in population
    ]

    options = {
        "classes": classes,
        "completude_min": completude_min,
        "pires": _entier(demande.get("pires"), 8, 0, PIRES_MAX),
        "classement": _entier(demande.get("classement"), 50, 0, CLASSEMENT_MAX),
    }
    if bascule is not None:
        options["seuil_bascule"] = bascule

    declarations = []
    for colonne in colonnes:
        description = _description_de(meta, colonne)
        declarations.append({
            "colonne": colonne,
            "nom": description["nom"],
            "seuils": description["seuils"],
            "sens": description["sens"],
        })

    resultat = croiser(lignes, declarations, **options)
    resultat["kind_id"] = kind_id
    resultat["population"] = nom_population
    resultat["methode_demandee"] = demande.get("methode", "auto") or "auto"
    resultat["ignores"] = ignores
    return resultat


# ── Libellés des filtres ──────────────────────────────────────────────────────


def _nom_lisible(colonne, meta):
    """Le nom d'affichage d'une colonne, ou la colonne elle-même."""
    description = meta.get(simplify(colonne or "")) or meta.get(colonne or "")
    return (description or {}).get("nom") or colonne


def _libelle_principal(filtre, meta):
    """« Usage = Bureaux ; Commune contient Lyon » — ou `null`.

    Le filtre est reconstruit en français parce que le rapport doit **dire sur
    quoi il porte**. Une sélection de deux cents bâtiments sans un mot sur ce
    qui les a choisis n'est pas une population, c'est un nombre.
    """
    morceaux = []
    for regle in filtre or []:
        if not isinstance(regle, dict):
            continue
        nom = _nom_lisible(regle.get("filter_name"), meta)
        valeurs = [str(v) for v in (regle.get("filter_value") or [])]
        if not valeurs:
            continue
        type_filtre = regle.get("filter_type")
        if type_filtre == "exact":
            morceaux.append(f"{nom} = {valeurs[0]}")
        elif type_filtre == "rem":
            morceaux.append(f"{nom} ≠ {', '.join(valeurs)}")
        else:
            morceaux.append(f"{nom} contient « {valeurs[0]} »")
    return " ; ".join(morceaux) or None


def _libelle_secondaire(filtre, meta):
    """« NOTE globale Enveloppe ≥ 3 » — ou `null`."""
    morceaux = []
    for regle in filtre or []:
        if not isinstance(regle, dict):
            continue
        nom = _nom_lisible(regle.get("filter_name"), meta)
        bas, haut = sl.nombre(regle.get("min")), sl.nombre(regle.get("max"))
        if bas is not None and haut is not None:
            morceaux.append(f"{nom} entre {bas:g} et {haut:g}")
        elif bas is not None:
            morceaux.append(f"{nom} ≥ {bas:g}")
        elif haut is not None:
            morceaux.append(f"{nom} ≤ {haut:g}")
    return " ; ".join(morceaux) or None
