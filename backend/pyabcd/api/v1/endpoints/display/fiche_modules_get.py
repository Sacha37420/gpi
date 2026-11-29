"""Les blocs de module de la carte d'identité d'un bâtiment.

Un seul appel pour tous les blocs que le template déclare. Un appel par bloc
aurait multiplié les allers-retours et, surtout, obligé la requête à **nommer**
le bloc voulu — c'est-à-dire à offrir le paramètre que le modèle d'autorisation
se refuse à exposer (voir `display/capacites.py`, conséquence 1).

Chaque bloc est construit dans son propre `try` : un module en panne — table
absente, étude supprimée entre deux lectures, résultat illisible — fait perdre
son bloc et lui seul. Une fiche à six blocs ne tombe pas parce que le septième
a échoué, et le motif est rendu à sa place.
"""
from django.http import JsonResponse
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.decorators import api_view

from .....models import ThermalBuilding, ThermalEnvironment, ThermalStudy, ThermalWeather
from ...Database.BDD import database
from ...Utils.references import get_table_name
from ...display import capacites as cap
from ...display import lecture_modules as lm
from ...display import schemas
from ._acces import blocs_refuses, capacites_de_la_fiche

#: Bornes du volume transmis. Elles sont **ici** et non dans le template :
#: c'est le serveur qui décide du volume (conséquence 4 de `capacites`).
MAX_RELEVES_BRUTS = 50_000


def _bat(group_id, bat_id):
    """La ligne du parc, ou `None`. Donne `id_site`/`id_batiment`, qui sont la
    seule façon de retrouver l'étude de bilan thermique : un identifiant
    d'étude n'est jamais reçu."""
    table = get_table_name(group_id=group_id, table_type="inputs")
    if not table:
        return None
    DB = database(table)
    if not DB.check().exist():
        return None
    lignes = DB.get_rows_where([["id", "=", bat_id]])
    return lignes[0] if lignes else None


def _etude(group_id, ligne_bat):
    return ThermalStudy.objects.filter(
        group_id=group_id,
        id_site=ligne_bat.get("id_site") or "",
        id_batiment=ligne_bat.get("id_batiment") or "",
    ).first()


def _compteurs(group_id, bat_id):
    table = get_table_name(group_id=group_id, table_type="meters")
    if not table:
        return []
    DB = database(table)
    if not DB.check().exist():
        return []
    return DB.get_rows_where([["bat_id", "=", bat_id]])


def _resultat_bt(etude):
    """`describe_results` de l'étude, mémorisé pour les trois blocs qui le
    partagent (besoins, flux, sol) : le relire trois fois relirait trois fois
    un JSON de plusieurs mégaoctets."""
    if etude is None:
        return None
    from .....thermal_balance import calculation
    return calculation.describe_results(etude)


# ── Un constructeur par bloc ─────────────────────────────────────────────────


def _bloc_pr_releves(contexte, options):
    compteurs = contexte["compteurs"]
    if not compteurs:
        return {"compteurs": [], "mensuel": [], "brut": None}
    table = get_table_name(group_id=contexte["group_id"], table_type="readings")
    DB = database(table) if table else None
    if DB is None or not DB.check().exist():
        return {"compteurs": _resume_compteurs(compteurs), "mensuel": [], "brut": None}

    ids = [c["id"] for c in compteurs]
    lignes = []
    for meter_id in ids:
        lignes.extend(DB.get_rows_where([["meter_id", "=", meter_id]]))

    sortie = {
        "compteurs": _resume_compteurs(compteurs),
        "mensuel": lm.derniers_mois(lm.totaux_mensuels(lignes), schemas.MAX_MOIS_RELEVES),
        "brut": None,
    }
    if options.get("brut"):
        # Le brut n'est rendu que si un élément l'a demandé, et borné : au-delà,
        # la fiche reçoit le mensuel et le dit. Tronquer en silence ferait
        # dessiner une courbe qui s'arrête sans raison visible.
        if len(lignes) <= MAX_RELEVES_BRUTS:
            sortie["brut"] = [
                {"meter_id": l.get("meter_id"), "dt": str(l.get("dt") or ""),
                 "value": l.get("value")}
                for l in lignes
            ]
        else:
            sortie["brut_refuse"] = (
                f"{len(lignes)} relevés dépassent la borne de {MAX_RELEVES_BRUTS} : "
                "seuls les totaux mensuels sont transmis."
            )
    return sortie


def _resume_compteurs(compteurs):
    return [
        {"id": c.get("id"), "meter_type": c.get("meter_type"),
         "meter_ref": c.get("meter_ref") or "", "level": c.get("level"),
         # `is_exterior` est rendu parce qu'il change la LECTURE : une sonde de
         # façade accumule plusieurs fois plus de degrés-heures qu'une sonde
         # intérieure, et les degrés-heures réglementaires l'écartent
         # (`rp_degree_hours._MOTIF_EXTERIEURE`). Sans ce drapeau, le renderer
         # mélangerait les deux dans la même courbe.
         "is_exterior": bool(c.get("is_exterior", False))}
        for c in compteurs
    ]


def _bloc_pr_qualite(contexte, _options):
    lignes = _lignes_qualite(contexte)
    return {
        "compteurs": _resume_compteurs(contexte["compteurs"]),
        "resultats": [
            {"meter_id": l.get("meter_id"), "year": l.get("year"),
             "check_name": l.get("check_name"), "is_valid": l.get("is_valid"),
             "value": l.get("value"), "message": l.get("message")}
            for l in lignes
        ],
    }


def _lignes_qualite(contexte):
    if "lignes_qualite" in contexte:
        return contexte["lignes_qualite"]
    lignes = []
    table = get_table_name(group_id=contexte["group_id"], table_type="quality_results")
    DB = database(table) if table else None
    if DB is not None and DB.check().exist():
        for compteur in contexte["compteurs"]:
            lignes.extend(DB.get_rows_where([["meter_id", "=", compteur["id"]]]))
    contexte["lignes_qualite"] = lignes
    return lignes


def _bloc_pr_gains(contexte, _options):
    group_id, bat_id = contexte["group_id"], contexte["bat_id"]
    table_modeles = get_table_name(group_id=group_id, table_type="analysis_models")
    DB_m = database(table_modeles) if table_modeles else None
    if DB_m is None or not DB_m.check().exist():
        return {"modeles": [], "resultats": []}
    modeles = DB_m.get_rows_where([["bat_id", "=", bat_id]])
    ids = {m["id"] for m in modeles}

    resultats = []
    table_res = get_table_name(group_id=group_id, table_type="analysis_results")
    DB_r = database(table_res) if table_res else None
    if DB_r is not None and DB_r.check().exist():
        resultats = [r for r in DB_r.get_rows_where([["bat_id", "=", bat_id]])
                     if r.get("model_id") in ids]

    return {
        "climat": _climat_du_batiment(group_id, bat_id, contexte["ligne_bat"], resultats),
        "modeles": [
            {"id": m.get("id"), "meter_id": m.get("meter_id"),
             "meter_ref": m.get("meter_ref") or "", "fluid_type": m.get("fluid_type"),
             "climate_type": m.get("climate_type"), "r2": m.get("r2"),
             "cv_rmse": m.get("cv_rmse"), "nmbe": m.get("nmbe"),
             "is_manual": bool(m.get("is_manual")), "is_global": bool(m.get("is_global"))}
            for m in modeles
        ],
        "resultats": [
            {"model_id": r.get("model_id"), "meter_id": r.get("meter_id"),
             "work_year": r.get("work_year"), "work_month": r.get("work_month"),
             "actual_kwh": r.get("actual_kwh"), "theoretical_kwh": r.get("theoretical_kwh"),
             "gain_kwh": r.get("gain_kwh")}
            for r in resultats
        ],
    }


def _climat_du_batiment(group_id, bat_id, ligne_bat, resultats):
    """Les DJU et DJF mensuels du bâtiment, sur les années de ses résultats.

    Mêmes compteurs et même règle de préférence que l'analyse elle-même
    (`rp_meteo.compteurs_climat` : les sondes du bâtiment, sinon celles du
    site, sinon celles de niveau site) — sans quoi la fiche montrerait des
    degrés-jours qui n'ont pas servi au calcul qu'elle affiche.

    Rend `[]` plutôt que de lever : un gain reste lisible sans son climat, et
    la fiche ne doit pas tomber pour une table de relevés absente.
    """
    annees = {int(r["work_year"]) for r in resultats if r.get("work_year") is not None}
    if not annees:
        return []
    try:
        from ..real_performances.rp_analysis_run import _somme_mensuelle
        from ..real_performances.rp_meteo import compteurs_climat

        DB_r = database(get_table_name(group_id=group_id, table_type="readings"))
        DB_m = database(get_table_name(group_id=group_id, table_type="meters"))
        if not DB_r.check().exist() or not DB_m.check().exist():
            return []
        site = ligne_bat.get("id_site") or ""
        # `compteurs_climat` attend le format de l'API (`meter_id`), pas celui
        # de la table (`id`) : la conversion est faite ici plutôt que dans la
        # fonction partagée, qui sert déjà trois appelants.
        toutes = [
            {"meter_id": m["id"], "bat_id": m.get("bat_id"),
             "id_site": (ligne_bat.get("id_site") if m.get("bat_id") == bat_id else None),
             "level": m.get("level"), "meter_type": m.get("meter_type")}
            for m in DB_m.get_all_rows()
        ]
        # L'`id_site` de chaque compteur se lit sur SON bâtiment : le remplir
        # depuis celui du bâtiment courant ne vaudrait que pour ses propres
        # compteurs. On le complète depuis le parc.
        DB_i = database(get_table_name(group_id=group_id, table_type="inputs"))
        sites = {l["id"]: (l.get("id_site") or "") for l in DB_i.get_all_rows()} \
            if DB_i.check().exist() else {}
        for m in toutes:
            m["id_site"] = sites.get(m["bat_id"], "")

        dt_from = f"{min(annees)}-01-01 00:00:00"
        dt_to = f"{max(annees)}-12-31 23:59:59"
        cache: dict = {}
        sortie = []
        for type_compteur, cle in (("dju", "dju"), ("djf", "djf")):
            ids = compteurs_climat(
                bat_id, site, [m for m in toutes if m.get("meter_type") == type_compteur])
            mensuel = _somme_mensuelle(DB_r, ids, annees, dt_from, dt_to, cache)
            for (annee, mois), valeur in sorted(mensuel.items()):
                sortie.append({"grandeur": cle, "year": annee, "month": mois,
                               "value": round(valeur, 2)})
        return sortie
    except Exception:
        return []


def _bloc_pr_degres_heures(contexte, _options):
    """Les degrés-heures mensuels, et **les sondes que le calcul écarte**.

    Les sondes écartées partent toujours, sans réglage de template : un total
    de degrés-heures sans ce compte se lit comme s'il portait sur toutes les
    sondes du bâtiment. C'est le renderer qui décide de les afficher, mais le
    serveur ne lui laisse pas le choix de les ignorer faute de données.
    """
    ecartees = lm.sondes_ecartees(contexte["compteurs"], _lignes_qualite(contexte))
    table = get_table_name(group_id=contexte["group_id"], table_type="degree_hours_results")
    DB = database(table) if table else None
    if DB is None or not DB.check().exist():
        return {"resultats": [], "sondes_ecartees": ecartees,
                "compteurs": _resume_compteurs(contexte["compteurs"])}
    lignes = []
    for compteur in contexte["compteurs"]:
        lignes.extend(DB.get_rows_where([["meter_id", "=", compteur["id"]]]))
    return {
        "compteurs": _resume_compteurs(contexte["compteurs"]),
        "sondes_ecartees": ecartees,
        "resultats": [
            {"meter_id": l.get("meter_id"), "mode": l.get("mode"), "t_ref": l.get("t_ref"),
             "year_month": l.get("year_month"), "dh": l.get("dh")}
            for l in lignes
        ],
    }


def _bloc_bt_besoins(contexte, _options):
    return lm.besoins(contexte["resultat_bt"])


def _bloc_bt_flux(contexte, _options):
    return lm.flux(contexte["resultat_bt"])


def _bloc_bt_sol(contexte, _options):
    return lm.sol(contexte["resultat_bt"])


def _bloc_bt_meteo(contexte, _options):
    etude = contexte["etude"]
    if etude is None:
        return None
    meteo = ThermalWeather.objects.defer("series").filter(study=etude).first()
    if meteo is None:
        return None
    return lm.meteo(meteo.fetch_info or {})


def _bloc_bt_enveloppe(contexte, options):
    """Le maillage du bâtiment étudié, et la scène d'environnement si demandée.

    **Le maillage ne vient PAS de `describe_environment`.** Cette fonction rend
    délibérément `envelope: {vertices: [], triangles: []}` — l'enveloppe
    d'occlusion y pèserait autant que les objets une seconde fois, et la page
    du module n'en a pas besoin, la scène se construisant depuis les objets. Un
    bloc de fiche qui la lirait là n'afficherait **jamais rien**. Le maillage du
    bâtiment vit dans `ThermalBuilding.base_envelope`, et c'est de là qu'il
    part.

    La scène complète ne part que si un élément déclare la vue
    `environnement` : végétation, terrain et bâtiments voisins font des
    centaines de kilo-octets, et c'est pour cela que ce réglage est une
    **capacité** et non une option de présentation (`capacites.py`).

    Deux retraits par rapport à la page du module : l'**orthophoto**, dont la
    route reste réservée à l'ADMIN et qui n'afficherait ici qu'une image
    cassée ; et la **proposition de sélection**, qui est un outil d'édition et
    n'a aucun sens en lecture.
    """
    etude = contexte["etude"]
    if etude is None:
        return None
    from .....thermal_balance import services

    batiment = ThermalBuilding.objects.filter(study=etude).first()
    # L'enveloppe **configurée** d'abord : elle seule porte le `group` de
    # chaque triangle (`mur_sud`, `vitrage_est`, `toiture`, `sol`…), donc la
    # coloration par famille de paroi. L'enveloppe de base est le repli pour un
    # bâtiment validé mais pas encore configuré : la géométrie est là, les
    # familles n'y sont pas, et le renderer colore alors uniformément.
    configuree = (batiment.envelope or {}) if batiment is not None else {}
    base = (batiment.base_envelope or {}) if batiment is not None else {}
    maillage = configuree if configuree.get("triangles") else base
    sortie = {
        "configuree": bool(configuree.get("triangles")),
        "maillage": {
            "vertices": maillage.get("vertices") or [],
            "triangles": maillage.get("triangles") or [],
        },
        "batiment": services.describe_building(batiment) if batiment is not None else None,
        "scene": None,
    }
    if options.get("environnement"):
        env = ThermalEnvironment.objects.filter(study=etude).first()
        if env is not None:
            scene = services.describe_environment(etude, env)
            scene.pop("ortho", None)
            scene.pop("proposal", None)
            sortie["scene"] = scene
    return sortie


CONSTRUCTEURS = {
    cap.BLOC_PR_RELEVES: _bloc_pr_releves,
    cap.BLOC_PR_QUALITE: _bloc_pr_qualite,
    cap.BLOC_PR_GAINS: _bloc_pr_gains,
    cap.BLOC_PR_DEGRES_HEURES: _bloc_pr_degres_heures,
    cap.BLOC_BT_BESOINS: _bloc_bt_besoins,
    cap.BLOC_BT_FLUX: _bloc_bt_flux,
    cap.BLOC_BT_METEO: _bloc_bt_meteo,
    cap.BLOC_BT_ENVELOPPE: _bloc_bt_enveloppe,
    cap.BLOC_BT_SOL: _bloc_bt_sol,
}

#: Les blocs du bilan thermique, qui partagent la même lecture de résultat.
BLOCS_BT = (cap.BLOC_BT_BESOINS, cap.BLOC_BT_FLUX, cap.BLOC_BT_SOL)


@swagger_auto_schema(
    method="get",
    operation_summary="Blocs de module de la carte d'identité d'un bâtiment",
    operation_description=(
        "Lecture seule. Membre du groupe — **aucun rôle exigé**. Les blocs rendus sont "
        "exactement ceux que le template de carte d'identité du groupe déclare : la requête "
        "ne nomme aucun bloc et ne reçoit aucun identifiant d'étude. `blocs` porte les blocs "
        "construits, `refuses` ceux que le paramétrage n'affiche pas, avec le motif. Retirer "
        "l'élément du template retire l'accès au prochain appel."
    ),
    manual_parameters=[
        openapi.Parameter("group_id", openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True),
        openapi.Parameter("bat_id", openapi.IN_QUERY, type=openapi.TYPE_INTEGER, required=True,
                          description="Identifiant de la ligne du parc"),
    ],
    responses={200: openapi.Response("Les blocs déclarés, construits")},
    tags=["Affichage"],
)
@api_view(["GET"])
def fiche_modules_get(request):
    group_id, capacites, erreur = capacites_de_la_fiche(request, request.GET.get("group_id"))
    if erreur is not None:
        return erreur

    brut_bat = request.GET.get("bat_id")
    try:
        bat_id = int(brut_bat)
    except (TypeError, ValueError):
        return JsonResponse({"error": "bat_id requis (entier)"},
                            status=status.HTTP_400_BAD_REQUEST)

    refuses = blocs_refuses(capacites, cap.BLOCS_CARTE.values())
    if not capacites:
        return JsonResponse({"ok": True, "group_id": group_id, "bat_id": bat_id,
                             "blocs": {}, "refuses": refuses}, status=status.HTTP_200_OK)

    ligne_bat = _bat(group_id, bat_id)
    if ligne_bat is None:
        return JsonResponse({"error": "Bâtiment introuvable dans ce parc"},
                            status=status.HTTP_404_NOT_FOUND)

    contexte = {"group_id": group_id, "bat_id": bat_id, "ligne_bat": ligne_bat}
    contexte["compteurs"] = _compteurs(group_id, bat_id)
    contexte["etude"] = _etude(group_id, ligne_bat)
    contexte["resultat_bt"] = (
        _resultat_bt(contexte["etude"])
        if any(bloc in capacites for bloc in BLOCS_BT) else None
    )

    blocs, erreurs = {}, {}
    for bloc, options in capacites.items():
        constructeur = CONSTRUCTEURS.get(bloc)
        if constructeur is None:
            # Bloc déclaré sans constructeur : faute de programmation, pas faute
            # d'administrateur. Dite, et sans faire tomber les autres blocs.
            erreurs[bloc] = "Bloc déclaré sans constructeur côté serveur"
            continue
        try:
            blocs[bloc] = constructeur(contexte, options)
        except Exception as e:  # noqa: BLE001 - un bloc en panne n'emporte pas la fiche
            erreurs[bloc] = f"Bloc illisible : {e}"

    return JsonResponse({
        "ok": True,
        "group_id": group_id,
        "bat_id": bat_id,
        "etude_id": contexte["etude"].pk if contexte["etude"] is not None else None,
        "blocs": blocs,
        "refuses": refuses,
        "erreurs": erreurs,
    }, status=status.HTTP_200_OK)
