"""Les blocs de module du tableau de bord du parc.

Même modèle d'autorisation que la fiche : le template déclare, l'endpoint
construit. Deux différences qui tiennent à la nature du parc.

**La population est celle du filtre final, et elle seule.** Un parc porte des
relevés de capteurs sur une poignée de bâtiments — parfois trois sur six cents.
Une distribution de gains « sur le parc » décrirait donc surtout des bâtiments
sans compteur, et sa moyenne serait un artefact du filtre plutôt qu'une
lecture. D'où `schemas.POPULATION_FILTRE_FINAL` : les deux filtres, ceux que
l'utilisateur a posés pour réduire le parc à ce qu'il veut comparer. Tant que le
second filtre n'est pas posé, cette population **n'existe pas** — la réponse le
dit au lieu de servir le parc entier sous un nom qui ne lui convient pas.

**Ce bloc applique une règle plus stricte que les colonnes du parc, et il faut
le savoir.** La projection transversale écarte du *calcul* les sondes qui
échouent au contrôle qualité : un bâtiment à deux sondes dont une est mauvaise
garde la valeur de la bonne. Ici, un bâtiment dont une seule des sondes de son
analyse échoue sur une seule des années de cette analyse vaut `-1`
(« incomplet »), et il est compté à part. Les deux lectures sont légitimes et
elles ne donnent pas le même graphique : la première répond « que vaut ce que
je sais », la seconde « de combien de bâtiments sais-je vraiment quelque
chose ». Le texte de l'éditeur doit dire laquelle est à l'écran.
"""
import json

from django.http import JsonResponse
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.decorators import api_view

from .....models import ThermalStudy, ThermalWeather
from ...Database.BDD import database
from ...Utils.basic_extraction import Groups
from ...Utils.references import get_table_name
from ...display import capacites as cap
from ...display import lecture_modules as lm
from ._acces import blocs_refuses, capacites_du_tableau

MOTIF_SANS_FILTRE_FINAL = (
    "La population du filtre final n'existe pas : il faut les deux filtres. "
    "Sans le second, il n'y a pas de sous-ensemble à décrire, et servir le parc "
    "entier sous ce nom donnerait une distribution qui décrit surtout des "
    "bâtiments sans compteur."
)


def _json_ou(valeur, defaut):
    if valeur is None:
        return defaut
    if isinstance(valeur, (list, dict)):
        return valeur
    try:
        return json.loads(valeur)
    except Exception:
        return defaut


def _table(group_id, type_table):
    """La table du groupe, ou `None` si elle n'existe pas encore."""
    nom = get_table_name(group_id=group_id, table_type=type_table)
    if not nom:
        return None
    DB = database(nom)
    return DB if DB.check().exist() else None


def _contexte_pr(group_id, bat_ids):
    """Compteurs et lignes de qualité de la population, lus une seule fois.

    Les trois blocs de performance réelle s'appuient tous les trois dessus :
    les relire par bloc relirait trois fois la table de qualité d'un parc.
    """
    population = {int(b) for b in bat_ids}
    DB_m = _table(group_id, "meters")
    compteurs = [c for c in DB_m.get_all_rows() if int(c.get("bat_id") or -1) in population] \
        if DB_m is not None else []
    bat_par_compteur = {c["id"]: int(c["bat_id"]) for c in compteurs if c.get("bat_id") is not None}
    exterieures = {c["id"] for c in compteurs if c.get("is_exterior")}

    DB_q = _table(group_id, "quality_results")
    ids = set(bat_par_compteur)
    lignes_qualite = [l for l in DB_q.get_all_rows() if l.get("meter_id") in ids] \
        if DB_q is not None else []

    return {
        "group_id": group_id,
        "population": population,
        "bat_par_compteur": bat_par_compteur,
        "sondes_exterieures": exterieures,
        "lignes_qualite": lignes_qualite,
    }


# ── Un constructeur par bloc ─────────────────────────────────────────────────


def _bloc_dqc_recap(contexte, _options):
    return lm.recap_dqc(contexte["lignes_qualite"], contexte["bat_par_compteur"],
                        contexte["population"])


def _bloc_gains_dist(contexte, options):
    """Distribution des gains, recoupée par le contrôle qualité.

    La valeur d'un bâtiment est la **somme de ses gains mensuels** sur la
    dernière année de travail qu'il porte. La dernière et non toutes : empiler
    plusieurs années dans une même distribution compterait deux fois le même
    bâtiment et ferait d'un parc de cent bâtiments un échantillon de trois
    cents, où les bâtiments les mieux suivis pèsent le plus lourd.

    Les années contrôlées sont celles du modèle **et** l'année de travail : un
    modèle ajusté sur 2021 et appliqué à 2023 est faux si l'un des deux est
    mauvais (même règle que `rp_degree_hours._filter_by_quality`).
    """
    group_id = contexte["group_id"]
    population = contexte["population"]
    DB_mod = _table(group_id, "analysis_models")
    DB_res = _table(group_id, "analysis_results")
    vide = {"grandeurs": {}, "annee": None}
    if DB_mod is None or DB_res is None:
        return dict(vide, motif="Aucune analyse de performance enregistrée sur ce parc.")

    modeles = {m["id"]: m for m in DB_mod.get_all_rows()
               if int(m.get("bat_id") or -1) in population}
    lignes = [r for r in DB_res.get_all_rows()
              if r.get("model_id") in modeles and int(r.get("bat_id") or -1) in population]
    if not lignes:
        return dict(vide, motif="Aucun résultat d'analyse sur la population du filtre final.")

    # Dernière année de travail par bâtiment.
    derniere = {}
    for ligne in lignes:
        bat_id = int(ligne["bat_id"])
        annee = ligne.get("work_year")
        if annee is None:
            continue
        derniere[bat_id] = max(derniere.get(bat_id, int(annee)), int(annee))

    sommes, couples = {}, {}
    for ligne in lignes:
        bat_id = int(ligne["bat_id"])
        annee = ligne.get("work_year")
        if annee is None or int(annee) != derniere.get(bat_id):
            continue
        cumul = sommes.setdefault(bat_id, {"gain_kwh": 0.0, "conso_mesuree_kwh": 0.0,
                                           "conso_theorique_kwh": 0.0})
        for cle, colonne in (("gain_kwh", "gain_kwh"),
                             ("conso_mesuree_kwh", "actual_kwh"),
                             ("conso_theorique_kwh", "theoretical_kwh")):
            valeur = ligne.get(colonne)
            if isinstance(valeur, (int, float)):
                cumul[cle] += float(valeur)
        modele = modeles.get(ligne.get("model_id")) or {}
        meter_id = modele.get("meter_id") or ligne.get("meter_id")
        if meter_id is None:
            continue
        annees = {int(annee)}
        annees.update(int(y) for y in _json_ou(modele.get("ref_years"), [])
                      if str(y).isdigit())
        couples.setdefault(bat_id, set()).update((meter_id, y) for y in annees)

    # Les quatre grandeurs que l'élément propose (`schemas.GRANDEURS_GAINS_PR`),
    # et non le seul gain : un réglage sans données donnerait un graphique vide
    # sans message pour dire pourquoi.
    valeurs_par_grandeur = {cle: {b: round(c[cle], 3) for b, c in sommes.items()}
                            for cle in lm.GRANDEURS_GAINS if cle != "gain_pct"}
    # `gain_pct` n'est pas stocké : il se calcule, et il n'a **pas de valeur**
    # quand le théorique est nul — cas réel d'un poste hors saison de chauffe,
    # où le gain en pourcent serait infini. Le bâtiment est alors « incomplet »,
    # ce que la distribution compte à part, plutôt que zéro, qui se lirait
    # comme « aucun gain ».
    valeurs_par_grandeur["gain_pct"] = {
        bat_id: (round(100.0 * (c["conso_theorique_kwh"] - c["conso_mesuree_kwh"])
                       / c["conso_theorique_kwh"], 3)
                 if c["conso_theorique_kwh"] else lm.INCOMPLET)
        for bat_id, c in sommes.items()
    }

    verifications = lm.CHECKS_PAR_USAGE[lm.USAGE_GAINS]
    return {
        "annee": max(derniere.values()) if derniere else None,
        "annees_par_batiment": {str(b): a for b, a in sorted(derniere.items())},
        "verifications": list(verifications),
        "grandeurs": {
            cle: _deux_lectures(contexte, valeurs, couples, verifications, options)
            for cle, valeurs in valeurs_par_grandeur.items()
        },
    }


def _deux_lectures(contexte, valeurs, couples, verifications, options):
    """Les deux distributions : recoupée par le contrôle qualité, et brute.

    Les deux et non celle que l'élément demande. `exclure_dqc_invalide` est un
    réglage du **template**, pas de la requête : le laisser arriver du client
    permettrait à n'importe quel appel de défaire le recoupement qu'un
    administrateur a réglé, et ferait de l'autorisation un paramètre. Comme
    deux histogrammes de vingt classes pèsent quelques centaines d'octets, les
    rendre tous les deux coûte moins que de donner son mot à dire au client. Le
    renderer lit celui que son élément déclare.
    """
    echecs = lm.echecs_par_compteur(contexte["lignes_qualite"], verifications)
    testes = lm.compteurs_testes(contexte["lignes_qualite"], verifications)
    bins = options.get("bins", 20)
    recoupee = lm.valeurs_par_batiment(valeurs, couples, echecs, testes,
                                       exclure_dqc_invalide=True)
    brute = lm.valeurs_par_batiment(valeurs, couples, echecs, testes,
                                    exclure_dqc_invalide=False)
    return {
        "distribution": lm.distribution(list(recoupee.values()), bins),
        "distribution_sans_recoupement": lm.distribution(list(brute.values()), bins),
    }


def _bloc_dh_dist(contexte, options):
    """Distribution des degrés-heures, par mode et par statistique.

    **Les trois statistiques, pas le seul maximum.** L'élément de template en
    propose trois (`schemas.STATS_DH_PR`) et le catalogue en projette trois
    colonnes : n'en rendre qu'une laisserait deux réglages sans données, et un
    graphique vide sans message pour dire pourquoi. Chaque statistique porte sur
    les **sondes du bâtiment** : la moins sollicitée, leur moyenne, la plus
    sollicitée — jamais leur somme, qui n'aurait aucun sens physique
    (additionner les degrés-heures de deux pièces ne décrit rien).

    Les sondes extérieures sont écartées avant tout calcul : une sonde de
    façade accumule plusieurs fois plus qu'une sonde intérieure et écraserait
    chacune des trois statistiques.
    """
    group_id = contexte["group_id"]
    DB = _table(group_id, "degree_hours_results")
    if DB is None:
        return {"modes": {}, "motif": "Aucun degré-heure calculé sur ce parc."}

    bat_par_compteur = contexte["bat_par_compteur"]
    exterieures = contexte["sondes_exterieures"]
    lignes = [l for l in DB.get_all_rows()
              if l.get("meter_id") in bat_par_compteur
              and l.get("meter_id") not in exterieures]

    sorties = {}
    for mode, usage in (("heating", lm.USAGE_DH_CHAUFFAGE),
                        ("cooling", lm.USAGE_DH_REFROIDISSEMENT)):
        du_mode = [l for l in lignes if l.get("mode") == mode]
        if not du_mode:
            continue
        # Somme par sonde, puis maximum par bâtiment.
        par_sonde, annees_par_sonde = {}, {}
        for ligne in du_mode:
            meter_id = ligne["meter_id"]
            dh = ligne.get("dh")
            if isinstance(dh, (int, float)):
                par_sonde[meter_id] = par_sonde.get(meter_id, 0.0) + float(dh)
            annee = str(ligne.get("year_month") or "")[:4]
            if annee.isdigit():
                annees_par_sonde.setdefault(meter_id, set()).add(int(annee))

        # Les sommes de chaque sonde, regroupées par bâtiment : c'est de cette
        # liste que sortent les trois statistiques.
        sondes_du_bat, couples = {}, {}
        for meter_id, somme in par_sonde.items():
            bat_id = bat_par_compteur[meter_id]
            sondes_du_bat.setdefault(bat_id, []).append(somme)
            couples.setdefault(bat_id, set()).update(
                (meter_id, annee) for annee in annees_par_sonde.get(meter_id, set())
            )

        verifications = lm.CHECKS_PAR_USAGE[usage]
        statistiques = {}
        for nom in lm.STATS_DH:
            valeurs = {bat_id: lm.statistique_dh(nom, sommes)
                       for bat_id, sommes in sondes_du_bat.items() if sommes}
            statistiques[nom] = _deux_lectures(contexte, valeurs, couples,
                                               verifications, options)
        sorties[mode] = {
            "verifications": list(verifications),
            "sondes_par_batiment": {str(b): len(s) for b, s in sorted(sondes_du_bat.items())},
            "statistiques": statistiques,
        }
    return {"modes": sorties, "sondes_exterieures_ecartees": len(exterieures)}


def _bloc_meteo_dist(contexte, options):
    """Distribution des indicateurs météo des études de la population.

    Lue sur `ThermalWeather.fetch_info['summary']`, jamais sur la série horaire :
    8 760 points par bâtiment pour en tirer cinq nombres.
    """
    group_id = contexte["group_id"]
    DB = _table(group_id, "inputs")
    if DB is None:
        return None
    population = contexte["population"]
    triplets = {}
    for ligne in DB.get_all_rows():
        if int(ligne.get("id") or -1) in population:
            triplets[(ligne.get("id_site") or "", ligne.get("id_batiment") or "")] = int(ligne["id"])
    if not triplets:
        return {"population": {"batiments": 0, "batiments_avec_serie": 0},
                "distributions": {}}

    etudes = {}
    for etude in ThermalStudy.objects.filter(group_id=group_id).only(
            "id", "id_site", "id_batiment"):
        bat_id = triplets.get((etude.id_site, etude.id_batiment))
        if bat_id is not None:
            etudes[etude.pk] = bat_id

    resumes = [{"bat_id": bat_id, "summary": None} for bat_id in sorted(set(triplets.values()))]
    par_bat = {entree["bat_id"]: entree for entree in resumes}
    if etudes:
        for meteo in ThermalWeather.objects.defer("series").filter(study_id__in=list(etudes)):
            bat_id = etudes.get(meteo.study_id)
            if bat_id is None:
                continue
            par_bat[bat_id]["summary"] = (meteo.fetch_info or {}).get("summary")
    return lm.meteo_du_parc(resumes, options.get("bins", 20))


CONSTRUCTEURS = {
    cap.BLOC_PARC_PR_QUALITE: _bloc_dqc_recap,
    cap.BLOC_PARC_PR_GAINS: _bloc_gains_dist,
    cap.BLOC_PARC_PR_DEGRES_HEURES: _bloc_dh_dist,
    cap.BLOC_PARC_BT_METEO: _bloc_meteo_dist,
}


@swagger_auto_schema(
    method="post",
    operation_summary="Blocs de module du tableau de bord du parc (population du filtre final)",
    operation_description=(
        "Lecture seule. Membre du groupe — **aucun rôle exigé**. Les blocs rendus sont "
        "exactement ceux que le template de tableau de bord du groupe déclare ; la requête ne "
        "nomme aucun bloc. La population est celle des **deux** filtres : sans le second, "
        "`population.disponible` vaut `false` et aucun bloc n'est construit. Les distributions "
        "comptent `-1` les bâtiments qui échouent au contrôle qualité sur les périodes de leur "
        "propre analyse ; ce `-1` n'est jamais écrit dans le parc."
    ),
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=["group_id"],
        properties={
            "group_id": openapi.Schema(type=openapi.TYPE_INTEGER),
            "filtre_principal": openapi.Schema(type=openapi.TYPE_ARRAY,
                                               items=openapi.Items(type=openapi.TYPE_OBJECT)),
            "filtre_secondaire": openapi.Schema(type=openapi.TYPE_ARRAY,
                                                items=openapi.Items(type=openapi.TYPE_OBJECT)),
            "bins": openapi.Schema(type=openapi.TYPE_INTEGER, default=20),
        },
    ),
    responses={200: openapi.Response("Les blocs déclarés, construits")},
    tags=["Affichage"],
)
@api_view(["POST"])
def parc_modules_get(request):
    corps = request.data if isinstance(request.data, dict) else {}
    group_id, capacites, erreur = capacites_du_tableau(request, corps.get("group_id"))
    if erreur is not None:
        return erreur

    refuses = blocs_refuses(capacites, cap.BLOCS_TABLEAU.values())
    filtre_p = corps.get("filtre_principal") or []
    filtre_s = corps.get("filtre_secondaire") or []
    try:
        bins = max(2, min(int(corps.get("bins", 20)), 200))
    except (TypeError, ValueError):
        bins = 20

    if not capacites:
        return JsonResponse({"ok": True, "group_id": group_id, "blocs": {},
                             "refuses": refuses,
                             "population": {"disponible": False, "batiments": 0,
                                            "motif": "Aucun bloc déclaré."}},
                            status=status.HTTP_200_OK)

    if not (filtre_p and filtre_s):
        return JsonResponse({"ok": True, "group_id": group_id, "blocs": {},
                             "refuses": refuses,
                             "population": {"disponible": False, "batiments": 0,
                                            "motif": MOTIF_SANS_FILTRE_FINAL}},
                            status=status.HTTP_200_OK)

    grp = Groups(group_id)
    if isinstance(grp.tablePrefix, dict):
        return JsonResponse({"error": "GROUPE_INCONNU"}, status=status.HTTP_400_BAD_REQUEST)
    bat_ids = grp.get_bats_id(offset=0, limit=-1, mainFilter=filtre_p, subFilter=filtre_s)

    contexte = _contexte_pr(group_id, bat_ids)
    # `bins` est le seul réglage que la requête apporte, et il est borné ici
    # (2..200). Il change la RÉSOLUTION d'un histogramme, pas ce qui est lu :
    # aucun nombre de classes n'ouvre un bâtiment de plus. Tout le reste —
    # recoupement par le contrôle qualité, affichage, population — vient du
    # template ou est calculé des deux façons (voir `_deux_lectures`).
    options = {"bins": bins}

    blocs, erreurs = {}, {}
    for bloc in capacites:
        constructeur = CONSTRUCTEURS.get(bloc)
        if constructeur is None:
            erreurs[bloc] = "Bloc déclaré sans constructeur côté serveur"
            continue
        try:
            blocs[bloc] = constructeur(contexte, options)
        except Exception as e:  # noqa: BLE001 - un bloc en panne n'emporte pas la page
            erreurs[bloc] = f"Bloc illisible : {e}"

    return JsonResponse({
        "ok": True,
        "group_id": group_id,
        "population": {"disponible": True, "batiments": len(bat_ids), "motif": None},
        "blocs": blocs,
        "refuses": refuses,
        "erreurs": erreurs,
    }, status=status.HTTP_200_OK)
