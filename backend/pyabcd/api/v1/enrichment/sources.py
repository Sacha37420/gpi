"""
Les quatre sources externes — et la distinction que l'ancien code ne faisait pas.

**Un échec d'appel n'est pas « rien trouvé ».** Les quatre endpoints
d'origine enveloppaient leur requête dans un `try / except Exception` qui
avalait tout et répondait 200 avec un corps vide : un parc entier traité pendant
une panne de l'ADEME était indiscernable d'un parc dont aucun bâtiment n'a de
DPE. Ici, chaque fonction rend `(donnees, erreur)` : `erreur` est `None` quand
l'appel a abouti — **y compris s'il n'a rien trouvé**, et `donnees` vaut alors
une liste vide ou `None` — et porte un code sinon.

**Aucune de ces fonctions n'écrit en base.** Elles constatent. Les écritures de
valeurs passent par `writeguard`, celles de structure par l'orchestrateur.

**Un seul géocodage par adresse.** `CacheGeocodage` mémorise par
(adresse, commune) : les bâtiments d'un même site partagent leur adresse, et
l'ancien code refaisait l'appel pour chacun — et pour chaque champ.

**Aucun appel ne part d'ici directement.** Tout passe par un `Cadenceur`
([throttle.py](throttle.py)), qui espace les départs par hôte, reprend les
refus transitoires et coupe un hôte qui refuse sans discontinuer. Le cadenceur
appartient au parcours : ce sont ses compteurs qui disent, dans le rapport,
combien de temps on a passé à attendre.
"""

import logging
from urllib.parse import urlsplit

from django.conf import settings

from . import throttle
from .geo import as_float, bbox_str
from .matching import (
    METHODE_BBOX,
    METHODE_CLE_BAN,
    METHODE_GEOCODAGE,
    Appariement,
    BASSE,
    ECARTE,
    HAUTE,
    MAILLE_GROUPE,
    MOYENNE,
    fiabilite_adresse,
    fiabilite_par_cle_ban,
    meilleur_dpe,
)

logger = logging.getLogger("pyabcd.enrichment")

#: Géocodeur. L'ancien `api-adresse.data.gouv.fr` reste joignable, mais le
#: service officiellement maintenu est celui de la Géoplateforme : la page
#: « API » de adresse.data.gouv.fr pointe désormais sur
#: `https://data.geopf.fr/geocodage`. Sa réponse est identique à celle que
#: `geocoder()` sait lire — vérifié sur un appel réel : `features[].properties`
#: porte `label`, `score`, `type` et `id` au format `75102_6998_00001`, qui est
#: la clé BAN dont dépend toute la jointure avec le RNB, la BDNB et le DPE.
URL_ADRESSE_DEFAUT = "https://data.geopf.fr/geocodage/search"
URL_RNB = "https://rnb-api.beta.gouv.fr/api/alpha/buildings"
URL_BDNB_GEOCODAGE = "https://api.bdnb.io/v1/bdnb/geocodage"
URL_BDNB_DONNEES = "https://api.bdnb.io/v1/bdnb/donnees/batiment_groupe_complet/adresse"
URL_DPE = "https://data.ademe.fr/data-fair/api/v1/datasets/dpe-tertiaire/lines"


def url_adresse():
    """URL du géocodeur, résolue à l'appel pour rester surchargeable.

    `ENRICHMENT_URL_ADRESSE` permet de revenir à l'ancien hôte sans toucher au
    code, le temps d'une panne de l'un ou de l'autre.
    """
    return getattr(settings, "ENRICHMENT_URL_ADRESSE", None) or URL_ADRESSE_DEFAUT

#: Une seule boîte englobante, de 100 m. L'ancien code en essayait neuf, de
#: 100 à 900 m, ce qui multipliait le coût pour élargir une zone où un DPE
#: n'appartient de toute façon plus au bâtiment (cf. `DISTANCE_MAX_M`).
DPE_BBOX_M = 100

#: Codes d'erreur, repris de la couche de cadencement pour que les appelants
#: n'aient qu'un endroit à consulter.
ERREUR_RESEAU = throttle.ERREUR_RESEAU
ERREUR_DELAI = throttle.ERREUR_DELAI
ERREUR_SERVICE = throttle.ERREUR_SERVICE
ERREUR_ILLISIBLE = throttle.ERREUR_ILLISIBLE
ERREUR_INJOIGNABLE = throttle.ERREUR_INJOIGNABLE
ERREUR_TROP_DE_PAGES_RNB = "RNB_TROP_DE_RESULTATS"

#: Pages lues au plus pour une recherche RNB.
MAX_PAGES_RNB = 20

_CADENCEUR_DEFAUT = None


def _cadenceur(explicite):
    """Le cadenceur du parcours, ou celui du processus à défaut.

    Un parcours passe le sien pour que ses compteurs d'attente et de refus ne
    décrivent que lui. Les régulateurs, eux, sont partagés dans tous les cas :
    le quota porte sur l'adresse IP.
    """
    global _CADENCEUR_DEFAUT
    if explicite is not None:
        return explicite
    if _CADENCEUR_DEFAUT is None:
        _CADENCEUR_DEFAUT = throttle.Cadenceur()
    return _CADENCEUR_DEFAUT


# ----------------------------------------------------------------------
# API Adresse
# ----------------------------------------------------------------------

class CacheGeocodage:
    """Mémorise un géocodage par (adresse, commune), le temps d'un parcours.

    C'est la première économie de quota du parcours : les bâtiments d'un même
    site partagent leur adresse, et 492 bâtiments n'ont demandé que 192
    géocodages.
    """

    def __init__(self, cadenceur=None):
        self._par_cle = {}
        self.appels = 0
        self.cadenceur = cadenceur

    def geocoder(self, adresse, commune):
        cle = (str(adresse or "").strip().lower(), str(commune or "").strip().lower())
        if cle not in self._par_cle:
            self.appels += 1
            self._par_cle[cle] = geocoder(adresse, commune, cadenceur=self.cadenceur)
        return self._par_cle[cle]


def geocoder(adresse, commune, *, cadenceur=None):
    """Géocode une adresse. Rend `(candidat, appariement, erreur)`.

    `candidat` porte `lat`, `lon`, `cle_ban`, `score` et `result_type`. La clé
    BAN est le gain principal : c'est elle qui sert ensuite de **jointure
    exacte** au RNB (`cle_interop_ban`) et à la BDNB (`cle_interop_adr`), et de
    sélecteur pour le DPE (`geo_id`).

    L'appariement est rendu même quand le candidat est écarté : c'est lui qui
    porte le motif, et un `municipality` rejeté est une information utile.
    """
    if not (adresse or "").strip() or not (commune or "").strip():
        return None, Appariement("adresse", methode=METHODE_GEOCODAGE, fiabilite=ECARTE,
                                 motif="adresse ou commune manquante"), None

    payload, erreur = _cadenceur(cadenceur).get_json(
        url_adresse(), {"q": f"{adresse}, {commune}", "limit": 5}
    )
    if erreur:
        return None, Appariement("adresse", methode=METHODE_GEOCODAGE, fiabilite=ECARTE,
                                 cible=adresse, motif=f"appel impossible ({erreur})"), erreur

    traits = (payload or {}).get("features") or []
    if not traits:
        return None, Appariement("adresse", methode=METHODE_GEOCODAGE, fiabilite=ECARTE,
                                 cible=adresse, motif="aucun résultat"), None

    # On évalue tous les candidats et on garde le meilleur niveau, plutôt que
    # de prendre `features[0]` comme le faisait l'ancien code : le premier
    # résultat peut être un `municipality` de score élevé.
    evalues = []
    for trait in traits:
        proprietes = trait.get("properties") or {}
        coordonnees = (trait.get("geometry") or {}).get("coordinates") or []
        score = proprietes.get("score")
        fiabilite, motif = fiabilite_adresse(score, proprietes.get("type"))
        evalues.append({
            "lat": as_float(coordonnees[1]) if len(coordonnees) >= 2 else None,
            "lon": as_float(coordonnees[0]) if len(coordonnees) >= 2 else None,
            "cle_ban": proprietes.get("id"),
            "score": score,
            "result_type": proprietes.get("type"),
            "label": proprietes.get("label"),
            "fiabilite": fiabilite,
            "motif": motif,
        })

    ordre = {HAUTE: 0, MOYENNE: 1, BASSE: 2, ECARTE: 3}
    evalues.sort(key=lambda c: (ordre.get(c["fiabilite"], 9), -(c["score"] or 0.0)))
    meilleur = evalues[0]

    appariement = Appariement(
        "adresse", methode=METHODE_GEOCODAGE, score=meilleur["score"],
        fiabilite=meilleur["fiabilite"], cible=f"{adresse}, {commune}",
        candidat_retenu=meilleur["cle_ban"], candidats_ecartes=len(evalues) - 1,
        motif=meilleur["motif"],
    )
    if meilleur["lat"] is None or meilleur["lon"] is None:
        appariement.fiabilite = ECARTE
        appariement.motif = "candidat sans coordonnées"
        return None, appariement, None

    return meilleur, appariement, None


# ----------------------------------------------------------------------
# RNB
# ----------------------------------------------------------------------

def _resultats_rnb(cadenceur, url, params):
    """Tous les résultats d'une recherche RNB, paginée par curseur. Rend `(resultats, erreur)`.

    Une page manquante fait échouer l'ensemble : une liste partielle se lirait comme
    complète, et le site resterait amputé de bâtiments sans que rien ne le signale.
    """
    hote = urlsplit(url).netloc
    resultats = []
    adresse, parametres = url, params
    for _ in range(MAX_PAGES_RNB):
        payload, erreur = cadenceur.get_json(adresse, parametres)
        if erreur:
            return [], erreur
        payload = payload or {}
        resultats.extend(payload.get("results") or [])
        suivante = payload.get("next")
        if not suivante:
            return resultats, None
        if urlsplit(suivante).netloc != hote:
            return [], ERREUR_SERVICE
        # L'adresse suivante porte déjà tous ses paramètres.
        adresse, parametres = suivante, None
    return [], ERREUR_TROP_DE_PAGES_RNB


def rnb_batiments(adresse, commune, *, cle_ban=None, lat=None, lon=None, cadenceur=None):
    """Bâtiments du RNB pour un site. Rend `(batiments, methode, erreur)`.

    Trois chemins, dans l'ordre de leur exactitude — et c'est le repli demandé
    pour les sites non découpés :

    1. **par adresse**, le chemin d'origine ;
    2. **par clé BAN** (`cle_interop_ban`), quand le géocodage en a fourni une.
       Jointure exacte, pas une approximation ;
    3. **par boîte englobante** autour du point géocodé, en dernier recours.

    Le RNB n'accepte que ces filtres : interrogé sans l'un d'eux, il répond
    lui-même « Choisissez au moins un paramêtre de filtrage parmi `bbox`,
    `insee_code` ou `cle_interop_ban` ». Il n'y a donc pas de recherche par
    point, et le repli passe par la clé ou par la bbox.
    """
    cad = _cadenceur(cadenceur)
    resultats, erreur = _resultats_rnb(cad, f"{URL_RNB}/address", {"q": f"{adresse}, {commune}"})
    if not erreur and resultats:
        return resultats, "adresse", None

    if cle_ban:
        resultats, erreur_cle = _resultats_rnb(cad, URL_RNB, {"cle_interop_ban": cle_ban})
        if not erreur_cle:
            if resultats:
                return resultats, METHODE_CLE_BAN, None
        else:
            erreur = erreur or erreur_cle

    lat, lon = as_float(lat), as_float(lon)
    if lat is not None and lon is not None:
        resultats, erreur_bbox = _resultats_rnb(cad, URL_RNB, {"bbox": bbox_str(lat, lon, 50)})
        if not erreur_bbox:
            return resultats, METHODE_BBOX, None
        erreur = erreur or erreur_bbox

    return [], None, erreur


def rnb_appariement(batiments, methode, *, cible):
    """Appariement d'une découverte RNB — maille de groupe, toujours.

    Un identifiant RNB à la maille publique peut couvrir **un ensemble de
    bâtiments**. C'est pourquoi la maille est `groupe` quelle que soit la
    qualité du rapprochement : elle ne dit pas la fiabilité, elle dit ce que
    la source décrit.
    """
    if not batiments:
        return Appariement("rnb", methode=methode or METHODE_GEOCODAGE, fiabilite=ECARTE,
                           maille=MAILLE_GROUPE, cible=cible, motif="aucun bâtiment trouvé")
    fiabilite = HAUTE if methode in ("adresse", METHODE_CLE_BAN) else MOYENNE
    motif = None if fiabilite == HAUTE else "bâtiments trouvés par proximité géométrique"
    return Appariement("rnb", methode=methode, fiabilite=fiabilite, maille=MAILLE_GROUPE,
                       cible=cible, candidats_ecartes=max(0, len(batiments) - 1), motif=motif)


# ----------------------------------------------------------------------
# BDNB
# ----------------------------------------------------------------------

def bdnb_fiche(adresse, commune, *, cle_ban=None, fiabilite_cle=None, score_cle=None,
               cadenceur=None):
    """Fiche BDNB d'un bâtiment. Rend `(proprietes, appariement, erreur)`.

    La BDNB décrit un `batiment_groupe` : sa **maille est le groupe**, par
    construction. Une valeur qui en vient peut donc décrire plusieurs
    bâtiments à la fois — information que l'arbitrage exploite, et que
    l'ancien code perdait.

    `fiabilite_cle` est la fiabilité du géocodage qui a produit `cle_ban` : la
    jointure exacte n'est jamais plus sûre que la clé sur laquelle elle porte
    (cf. `matching.fiabilite_par_cle_ban`).

    Un seul appel de données, et toutes les propriétés sont rendues : l'ancien
    endpoint en refaisait deux par champ demandé.
    """
    cad = _cadenceur(cadenceur)
    cle = cle_ban
    methode = METHODE_CLE_BAN
    erreur = None

    if not cle:
        payload, erreur = cad.get_json(URL_BDNB_GEOCODAGE, {"q": f"{adresse}, {commune}"})
        if erreur:
            return None, Appariement("bdnb", methode=METHODE_GEOCODAGE, fiabilite=ECARTE,
                                     cible=adresse, motif=f"géocodage impossible ({erreur})"), erreur
        traits = (payload or {}).get("features") or []
        if not traits:
            return None, Appariement("bdnb", methode=METHODE_GEOCODAGE, fiabilite=ECARTE,
                                     cible=adresse, motif="aucun résultat de géocodage"), None
        cle = ((traits[0].get("properties") or {}).get("id"))
        methode = METHODE_GEOCODAGE
        if not cle:
            return None, Appariement("bdnb", methode=METHODE_GEOCODAGE, fiabilite=ECARTE,
                                     cible=adresse, motif="résultat sans identifiant d'adresse"), None

    payload, erreur = cad.get_json(URL_BDNB_DONNEES, {"limit": 1, "cle_interop_adr": f"eq.{cle}"})
    if erreur:
        return None, Appariement("bdnb", methode=methode, fiabilite=ECARTE, cible=adresse,
                                 candidat_retenu=str(cle), motif=f"appel impossible ({erreur})"), erreur

    lignes = payload if isinstance(payload, list) else (payload or {}).get("features") or []
    if not lignes:
        return None, Appariement("bdnb", methode=methode, fiabilite=ECARTE, cible=adresse,
                                 candidat_retenu=str(cle), motif="aucune fiche pour cette adresse"), None

    premiere = lignes[0]
    proprietes = premiere.get("properties") if isinstance(premiere, dict) and "properties" in premiere else premiere

    if methode == METHODE_CLE_BAN:
        fiabilite, score, motif = fiabilite_par_cle_ban(fiabilite_cle, score_cle)
    else:
        fiabilite, score = MOYENNE, None
        motif = "fiche trouvée par géocodage BDNB, sans jointure sur la clé BAN"
    return proprietes, Appariement(
        "bdnb", methode=methode, score=score,
        fiabilite=fiabilite, maille=MAILLE_GROUPE, cible=adresse,
        candidat_retenu=str(cle), motif=motif,
    ), None


# ----------------------------------------------------------------------
# DPE tertiaire
# ----------------------------------------------------------------------

def dpe_fiche(adresse, commune, *, lat, lon, cle_ban=None, fiabilite_cle=None,
              score_cle=None, cadenceur=None):
    """Fiche DPE d'un bâtiment. Rend `(enregistrement, appariement, erreur)`.

    **On ne lit jamais `total`.** C'est le défaut de l'ancien endpoint : pour
    la forme d'URL employée — mode curseur `after=1` — l'API ADEME ne renvoie
    pas ce champ, si bien que `if total in [0, "0"]` était toujours faux et
    que la branche d'écriture n'était jamais atteinte. Ici, c'est la longueur
    de `results` qui fait foi.

    Un seul appel, sur une boîte de 100 m, puis `meilleur_dpe` choisit sur un
    score composite — jointure BAN exacte si elle est possible, sinon
    ressemblance d'adresse, distance et `geo_score` de l'enregistrement.
    """
    lat, lon = as_float(lat), as_float(lon)
    if lat is None or lon is None:
        return None, Appariement("dpe_tertiaire", methode=METHODE_BBOX, fiabilite=ECARTE,
                                 cible=adresse, motif="bâtiment sans coordonnées"), None

    payload, erreur = _cadenceur(cadenceur).get_json(URL_DPE, {
        "page": 1, "after": 1, "size": 100, "bbox": bbox_str(lat, lon, DPE_BBOX_M),
    })
    if erreur:
        return None, Appariement("dpe_tertiaire", methode=METHODE_BBOX, fiabilite=ECARTE,
                                 cible=adresse, motif=f"appel impossible ({erreur})"), erreur

    resultats = (payload or {}).get("results")
    if resultats is None:
        resultats = (payload or {}).get("lines") or []

    enregistrement, appariement = meilleur_dpe(
        resultats,
        adresse_parc=adresse, commune_parc=commune,
        lat_parc=lat, lon_parc=lon, cle_ban=cle_ban,
        fiabilite_cle=fiabilite_cle, score_cle=score_cle,
    )
    return enregistrement, appariement, None
