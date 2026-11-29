"""
Les sources de l'agent qui crée un parc.

Même contrat que `enrichment.sources` : chaque fonction rend `(donnees, erreur)`.
`erreur` vaut `None` quand l'appel a abouti, **y compris s'il n'a rien trouvé**, et
porte un code sinon. Une panne n'est pas une absence : c'est ce qui autorise le modèle
à dire « rien trouvé », et ce qui empêche de créer un site vide parce que le RNB était
tombé.

Deux portes, selon **qui choisit l'adresse** :

- les hôtes écrits ici (annuaire, BDNB, data.gouv.fr, RNB, géocodeur) passent par le
  `Cadenceur`, qui respecte leur quota et reprend les refus passagers ;
- les URL de géoportail viennent du modèle : elles passent toutes par `web`, qui
  applique la politique d'adresses.

L'instance SearXNG est un troisième cas : son adresse est réglée par l'exploitant, et
elle est souvent interne, donc refusée à juste titre par `web`.

Rien ici n'écrit, et aucune réponse n'est transmise telle quelle : seules des colonnes
choisies en sortent. Un annuaire d'entreprises rend par exemple les noms d'élus et de
dirigeants, sans utilité pour décrire un parc.
"""

import json
import logging
import re
import xml.etree.ElementTree as ElementTree
from urllib.parse import parse_qsl, quote, unquote, urlsplit, urlunsplit

from django.conf import settings

from ..enrichment import sources as referentiels
from ..enrichment import throttle
from ..enrichment.geo import as_float
from ..enrichment.matching import HAUTE, MOYENNE
from . import web

logger = logging.getLogger("pyabcd.agents")

URL_ANNUAIRE = "https://recherche-entreprises.api.gouv.fr/search"
URL_BDNB_DONNEES = "https://api.bdnb.io/v1/bdnb/donnees"
URL_BDNB_PROPRIETAIRES = f"{URL_BDNB_DONNEES}/rel_batiment_groupe_proprietaire_siren_open"
URL_BDNB_DETAIL = f"{URL_BDNB_DONNEES}/batiment_groupe_complet"
URL_DATA_GOUV = "https://www.data.gouv.fr/api/1/datasets/"

PARAMETRE_INVALIDE = "PARAMETRE_INVALIDE"
FORMAT_INCONNU = "FORMAT_INCONNU"
COUCHE_INCONNUE = "COUCHE_INCONNUE"
RECHERCHE_NON_CONFIGUREE = "RECHERCHE_WEB_NON_CONFIGUREE"
SERVICE_GEOPORTAIL = "SERVICE_GEOPORTAIL"
DETAIL_PARTIEL = "DETAIL_PARTIEL"

MAX_COLLECTIVITES = 5
MAX_ETABLISSEMENTS = 20
MAX_LISTE = 5
LIMITE_BATIMENTS = 50
MAX_BATIMENTS = 200
#: Identifiants par requête : au-delà, l'URL deviendrait déraisonnable.
TAILLE_PAQUET_BDNB = 40
#: Repli quand la requête groupée échoue : à deux appels par seconde, pas davantage.
MAX_DETAILS_UNITAIRES = 10
MAX_JEUX = 8
MAX_RESSOURCES = 5
MAX_RESULTATS_WEB = 10
LONGUEUR_DESCRIPTION = 300

LIMITE_OBJETS = 20
MAX_OBJETS = 100
MAX_COUCHES = 100
MAX_ATTRIBUTS = 40
LONGUEUR_ATTRIBUT = 200

AVERTISSEMENT_SIREN = (
    "La propriété est connue au SIREN, pas au SIRET : ces bâtiments appartiennent à la "
    "personne morale entière, sans lien établi avec un établissement. Une commune peut "
    "posséder des bâtiments hors de son département."
)

_CHAMPS_ETABLISSEMENT = (
    "siret", "adresse", "libelle_commune", "commune", "activite_principale", "etat_administratif",
)
_COLONNES_PROPRIETE = (
    "batiment_groupe_id", "bat_prop_denomination_proprietaire", "code_departement_insee",
    "nb_locaux_open", "dans_majic_pm", "is_bailleur",
)
#: Demandées par `select=` : `geom_groupe` et le reste de la table sont volumineux.
_COLONNES_DETAIL = (
    "batiment_groupe_id", "libelle_adr_principale_ban", "libelle_commune_insee",
    "code_commune_insee", "cle_interop_adr_principale_ban", "usage_principal_bdnb_open",
    "usage_niveau_1_txt", "annee_construction", "surface_emprise_sol", "nb_niveau",
    "l_denomination_proprietaire",
)

#: `re.ASCII` : `\d` admettrait sinon les chiffres de toutes les écritures.
_RE_SIRET = re.compile(r"\d{14}|\d{9}", re.ASCII)
_RE_INSEE = re.compile(r"\d{5}|2[AB]\d{3}", re.ASCII | re.IGNORECASE)
_RE_ID_BDNB = re.compile(r"[\w.:-]{1,80}", re.ASCII)


class Panne(str):
    """Un code d'erreur, chaîne comme ceux de `enrichment.sources`, avec son explication."""

    def __new__(cls, code, detail=None):
        panne = super().__new__(cls, code)
        panne.detail = detail
        return panne


def _acces_coupe():
    if web.acces_autorise():
        return None
    return Panne(web.AccesCoupe.code, "l'accès au web des agents est désactivé")


def _cadenceur(explicite):
    """Un cadenceur par appel : ses compteurs ne décrivent que lui, le quota reste partagé."""
    return explicite if explicite is not None else throttle.Cadenceur()


def _borne(valeur, defaut, maximum):
    try:
        nombre = int(valeur)
    except (TypeError, ValueError):
        return defaut
    return max(1, min(nombre, maximum))


def _texte(valeur, longueur):
    return valeur.strip()[:longueur] if isinstance(valeur, str) else None


def _coordonnees(lat, lon):
    """Coordonnées plausibles, ou `(None, None)`.

    Un service qui ignore la projection demandée rend des mètres : mieux vaut pas de
    position qu'un point au milieu de nulle part présenté comme exact.
    """
    lat, lon = as_float(lat), as_float(lon)
    if lat is None or lon is None or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        return None, None
    return lat, lon


# ── Annuaire des entreprises ─────────────────────────────────────────────────


def _etablissement(brut):
    if not isinstance(brut, dict):
        return None
    fiche = {cle: brut[cle] for cle in _CHAMPS_ETABLISSEMENT if brut.get(cle) not in (None, "")}
    lat, lon = _coordonnees(brut.get("latitude"), brut.get("longitude"))
    if lat is not None:
        fiche["latitude"], fiche["longitude"] = lat, lon
    for cle in ("liste_enseignes", "liste_uai"):
        valeurs = brut.get(cle)
        if isinstance(valeurs, list) and valeurs:
            fiche[cle] = valeurs[:MAX_LISTE]
    return fiche


def _collectivite(brut, code_insee):
    siege = _etablissement(brut.get("siege"))
    etablissements = brut.get("matching_etablissements")
    fiche = {
        "siren": brut.get("siren"),
        "nom": brut.get("nom_complet"),
        "nombre_etablissements": brut.get("nombre_etablissements"),
        "siege": siege,
        "etablissements": [
            e for e in map(_etablissement, (etablissements if isinstance(etablissements, list) else [])[:MAX_ETABLISSEMENTS])
            if e
        ],
    }
    if code_insee:
        fiche["commune_concordante"] = str((siege or {}).get("commune") or "").upper() == code_insee
    return fiche


def rechercher_siret(nom, code_insee=None, *, cadenceur=None):
    """Collectivités portant ce nom : SIREN, siège et établissements.

    `code_insee` ne filtre pas côté service : il range d'abord les collectivités dont le
    siège est dans cette commune et le signale. Le filtre du service n'a pas été vérifié,
    et un homonyme écarté en silence serait pire qu'un homonyme affiché.
    """
    coupe = _acces_coupe()
    if coupe:
        return None, coupe
    nom = (nom or "").strip() if isinstance(nom, str) else ""
    if len(nom) < 3:
        return None, Panne(PARAMETRE_INVALIDE, "nom trop court")
    code = (code_insee or "").strip().upper() if isinstance(code_insee, str) else ""
    if code and not _RE_INSEE.fullmatch(code):
        return None, Panne(PARAMETRE_INVALIDE, "code INSEE invalide")

    payload, erreur = _cadenceur(cadenceur).get_json(URL_ANNUAIRE, {
        "q": nom,
        "est_collectivite_territoriale": "true",
        "per_page": MAX_COLLECTIVITES,
        "limite_matching_etablissements": MAX_ETABLISSEMENTS,
    })
    if erreur:
        return None, erreur
    resultats = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(resultats, list):
        return None, Panne(throttle.ERREUR_ILLISIBLE, "réponse de l'annuaire inattendue")

    fiches = [_collectivite(r, code) for r in resultats[:MAX_COLLECTIVITES] if isinstance(r, dict)]
    if code:
        fiches.sort(key=lambda fiche: not fiche["commune_concordante"])
    return {"collectivites": fiches, "total": payload.get("total_results")}, None


# ── BDNB ─────────────────────────────────────────────────────────────────────


def _ranger_details(lignes, details):
    for ligne in lignes if isinstance(lignes, list) else []:
        if not isinstance(ligne, dict) or not isinstance(ligne.get("batiment_groupe_id"), str):
            continue
        fiche = {
            cle: ligne[cle] for cle in _COLONNES_DETAIL
            if cle != "batiment_groupe_id" and ligne.get(cle) not in (None, "")
        }
        proprietaires = fiche.get("l_denomination_proprietaire")
        if isinstance(proprietaires, list):
            fiche["l_denomination_proprietaire"] = proprietaires[:MAX_LISTE]
        details[ligne["batiment_groupe_id"]] = fiche


def _details_bdnb(identifiants, cadenceur):
    """Fiches des bâtiments. Rend `({id: fiche}, erreur)`.

    La forme `in.(a,b)` est du PostgREST standard, mais elle n'a pas pu être essayée sur
    ce service. Si elle échoue, on repasse à l'unité sur les premiers bâtiments plutôt
    que de perdre tout le détail.
    """
    colonnes = ",".join(_COLONNES_DETAIL)
    details = {}
    panne = None
    for debut in range(0, len(identifiants), TAILLE_PAQUET_BDNB):
        paquet = identifiants[debut:debut + TAILLE_PAQUET_BDNB]
        lignes, panne = cadenceur.get_json(URL_BDNB_DETAIL, {
            "batiment_groupe_id": f"in.({','.join(paquet)})",
            "select": colonnes,
            "limit": len(paquet),
        })
        if panne:
            break
        _ranger_details(lignes, details)
    if not panne:
        return details, None

    restants = [identifiant for identifiant in identifiants if identifiant not in details]
    for identifiant in restants[:MAX_DETAILS_UNITAIRES]:
        lignes, erreur = cadenceur.get_json(URL_BDNB_DETAIL, {
            "batiment_groupe_id": f"eq.{identifiant}",
            "select": colonnes,
            "limit": 1,
        })
        if erreur:
            return details, erreur
        _ranger_details(lignes, details)
    return details, DETAIL_PARTIEL if len(restants) > MAX_DETAILS_UNITAIRES else None


def batiments_du_siret(siret, limite=LIMITE_BATIMENTS, *, cadenceur=None):
    """Bâtiments possédés par le SIREN de ce SIRET (ou de ce SIREN), d'après la BDNB."""
    coupe = _acces_coupe()
    if coupe:
        return None, coupe
    identifiant = re.sub(r"[\s.-]", "", siret) if isinstance(siret, str) else ""
    if not _RE_SIRET.fullmatch(identifiant):
        return None, Panne(PARAMETRE_INVALIDE, "SIRET (14 chiffres) ou SIREN (9 chiffres) attendu")
    siren = identifiant[:9]
    limite = _borne(limite, LIMITE_BATIMENTS, MAX_BATIMENTS)

    cadenceur = _cadenceur(cadenceur)
    lignes, erreur = cadenceur.get_json(URL_BDNB_PROPRIETAIRES, {"siren": f"eq.{siren}", "limit": limite})
    if erreur:
        return None, erreur
    if not isinstance(lignes, list):
        return None, Panne(throttle.ERREUR_ILLISIBLE, "réponse de la BDNB inattendue")

    lignes = [
        ligne for ligne in lignes
        if isinstance(ligne, dict) and isinstance(ligne.get("batiment_groupe_id"), str)
    ]
    # Un identifiant passe dans la syntaxe `in.(…)` : on n'y envoie que sa forme attendue.
    identifiants = list(dict.fromkeys(
        ligne["batiment_groupe_id"] for ligne in lignes
        if _RE_ID_BDNB.fullmatch(ligne["batiment_groupe_id"])
    ))
    details, erreur_detail = _details_bdnb(identifiants, cadenceur) if identifiants else ({}, None)

    batiments = []
    for ligne in lignes:
        fiche = {cle: ligne[cle] for cle in _COLONNES_PROPRIETE if ligne.get(cle) not in (None, "")}
        fiche.update(details.get(ligne["batiment_groupe_id"], {}))
        batiments.append(fiche)

    return {
        "siren": siren,
        "siret_demande": identifiant if len(identifiant) == 14 else None,
        "maille_propriete": "siren",
        "avertissement": AVERTISSEMENT_SIREN,
        "nombre": len(batiments),
        # La BDNB ne dit pas le total : une page pleine peut en cacher d'autres.
        "tronque": len(lignes) >= limite,
        "details_manquants": sum(1 for ligne in lignes if ligne["batiment_groupe_id"] not in details),
        "erreur_detail": erreur_detail,
        "batiments": batiments,
    }, None


# ── data.gouv.fr et recherche web ────────────────────────────────────────────


def _jeu_de_donnees(brut):
    organisation = brut.get("organization")
    ressources = brut.get("resources")
    return {
        "id": brut.get("id"),
        "titre": _texte(brut.get("title"), LONGUEUR_ATTRIBUT),
        "organisation": _texte(organisation.get("name"), LONGUEUR_ATTRIBUT) if isinstance(organisation, dict) else None,
        "url": brut.get("page"),
        "description": _texte(brut.get("description"), LONGUEUR_DESCRIPTION),
        "ressources": [
            {
                "titre": _texte(ressource.get("title"), LONGUEUR_ATTRIBUT),
                "format": ressource.get("format"),
                "url": ressource.get("url"),
            }
            for ressource in (ressources if isinstance(ressources, list) else [])[:MAX_RESSOURCES]
            if isinstance(ressource, dict)
        ],
    }


def rechercher_donnees_ouvertes(requete, *, cadenceur=None):
    """Jeux de données de data.gouv.fr. Service non vérifié : lecture défensive."""
    coupe = _acces_coupe()
    if coupe:
        return None, coupe
    requete = requete.strip() if isinstance(requete, str) else ""
    if not requete:
        return None, Panne(PARAMETRE_INVALIDE, "requête vide")
    payload, erreur = _cadenceur(cadenceur).get_json(URL_DATA_GOUV, {"q": requete, "page_size": MAX_JEUX})
    if erreur:
        return None, erreur
    jeux = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(jeux, list):
        return None, Panne(throttle.ERREUR_ILLISIBLE, "réponse de data.gouv.fr inattendue")
    return {
        "total": payload.get("total"),
        "jeux": [_jeu_de_donnees(jeu) for jeu in jeux[:MAX_JEUX] if isinstance(jeu, dict)],
    }, None


def recherche_web_disponible():
    return bool(getattr(settings, "AGENT_SEARXNG_URL", "") or "")


def rechercher_web(requete, *, cadenceur=None):
    """Recherche par l'instance SearXNG de l'exploitant, si elle est réglée."""
    coupe = _acces_coupe()
    if coupe:
        return None, coupe
    if not recherche_web_disponible():
        return None, Panne(RECHERCHE_NON_CONFIGUREE, "aucun moteur de recherche n'est configuré")
    requete = requete.strip() if isinstance(requete, str) else ""
    if not requete:
        return None, Panne(PARAMETRE_INVALIDE, "requête vide")
    url = f"{settings.AGENT_SEARXNG_URL.rstrip('/')}/search"
    payload, erreur = _cadenceur(cadenceur).get_json(url, {"q": requete, "format": "json", "language": "fr"})
    if erreur:
        return None, erreur
    resultats = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(resultats, list):
        return None, Panne(throttle.ERREUR_ILLISIBLE, "réponse du moteur de recherche inattendue")
    return {
        "resultats": [
            {
                "titre": _texte(r.get("title"), LONGUEUR_ATTRIBUT),
                "url": r.get("url"),
                "extrait": _texte(r.get("content"), LONGUEUR_DESCRIPTION),
            }
            for r in resultats[:MAX_RESULTATS_WEB] if isinstance(r, dict)
        ],
    }, None


# ── Géoportails : forme commune ──────────────────────────────────────────────


class _ExceptionService(web.ErreurWeb):
    """Le service dit son erreur dans un corps servi en 200 : ArcGIS et WFS le font."""

    code = SERVICE_GEOPORTAIL


def _attributs(brut, exclus=()):
    sortie = {}
    for cle, valeur in (brut.items() if isinstance(brut, dict) else ()):
        if cle in exclus or valeur in (None, "") or isinstance(valeur, (dict, list)):
            continue
        sortie[str(cle)[:80]] = valeur[:LONGUEUR_ATTRIBUT] if isinstance(valeur, str) else valeur
        if len(sortie) >= MAX_ATTRIBUTS:
            break
    return sortie


def _objet(attributs, lat, lon, approche=False):
    objet = {"attributs": attributs, "lat": lat, "lon": lon}
    if approche and lat is not None:
        # Une position calculée sur une emprise ne vaut pas un point publié par la source.
        objet["position"] = "centre approximatif de la géométrie"
    return objet


def _sortie(format_, *, couches=None, total=None, objets=None):
    couches = couches or []
    objets = objets or []
    return {
        "format": format_,
        "couches": couches,
        "total": total,
        "objets": objets,
        # `total` compte ce qui a été listé : les objets, ou à défaut les couches.
        "tronque": isinstance(total, int) and total > len(objets or couches),
    }


def _centre(positions):
    """Moyenne des sommets : un repère pour situer un objet, pas une mesure."""
    points = []
    for position in positions:
        if isinstance(position, (list, tuple)) and len(position) >= 2:
            lon, lat = as_float(position[0]), as_float(position[1])
            if lat is not None and lon is not None:
                points.append((lat, lon))
    if len(points) > 1 and points[0] == points[-1]:
        points.pop()  # Un anneau se referme sur son premier sommet.
    if not points:
        return None, None
    return _coordonnees(sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))


def _point_geojson(geometrie):
    """Rend `(lat, lon, approche)` pour une géométrie GeoJSON."""
    if not isinstance(geometrie, dict):
        return None, None, False
    nature = geometrie.get("type")
    coordonnees = geometrie.get("coordinates")
    if nature == "GeometryCollection":
        membres = geometrie.get("geometries")
        return _point_geojson(membres[0]) if isinstance(membres, list) and membres else (None, None, False)
    if not isinstance(coordonnees, list) or not coordonnees:
        return None, None, False
    if nature == "Point":
        if len(coordonnees) < 2:
            return None, None, False
        lat, lon = _coordonnees(coordonnees[1], coordonnees[0])
        return lat, lon, False
    if nature in ("MultiPoint", "LineString"):
        positions = coordonnees
    elif nature in ("Polygon", "MultiLineString"):
        positions = coordonnees[0]
    elif nature == "MultiPolygon":
        premier = coordonnees[0]
        positions = premier[0] if isinstance(premier, list) and premier else []
    else:
        return None, None, False
    lat, lon = _centre(positions if isinstance(positions, list) else [])
    return lat, lon, True


def _objets_geojson(traits, limite):
    objets = []
    for trait in (traits if isinstance(traits, list) else [])[:limite]:
        if isinstance(trait, dict):
            lat, lon, approche = _point_geojson(trait.get("geometry"))
            objets.append(_objet(_attributs(trait.get("properties")), lat, lon, approche))
    return objets


# ── GeoJSON direct ───────────────────────────────────────────────────────────


def _geojson(url, _couche, _filtre, limite, acces):
    document = web.lire_json(url, **acces)
    nature = document.get("type") if isinstance(document, dict) else None
    if nature == "FeatureCollection":
        traits = document.get("features")
    elif nature == "Feature":
        traits = [document]
    else:
        raise web.ErreurWeb(
            "ce document n'est pas du GeoJSON : précisez le type de service",
            code=FORMAT_INCONNU,
        )
    total = len(traits) if isinstance(traits, list) else 0
    return _sortie("geojson", total=total, objets=_objets_geojson(traits, limite))


# ── ArcGIS REST ──────────────────────────────────────────────────────────────


_RE_ARCGIS = re.compile(
    r"^(?P<service>.*/(?:featureserver|mapserver))(?:/(?P<couche>\d+))?(?:/query)?/?$",
    re.IGNORECASE,
)


def _arcgis_json(url, parametres, acces):
    donnees = web.lire_json(url, parametres=parametres, **acces)
    if not isinstance(donnees, dict):
        raise web.ReponseIllisible("réponse ArcGIS inattendue")
    if isinstance(donnees.get("error"), dict):
        erreur = donnees["error"]
        raise _ExceptionService(
            str(erreur.get("message") or "erreur du service ArcGIS")[:web.LONGUEUR_DETAIL]
        )
    return donnees


def _couches_arcgis(info):
    couches = []
    for cle in ("layers", "tables"):
        for couche in info.get(cle) or []:
            if isinstance(couche, dict) and couche.get("id") is not None:
                couches.append({
                    "id": str(couche["id"]),
                    "nom": couche.get("name"),
                    "type": couche.get("type") or ("table" if cle == "tables" else None),
                })
    return couches[:MAX_COUCHES]


def _services_arcgis(info, racine):
    """Racine ou dossier d'un serveur : ce qu'on peut y interroger ensuite."""
    couches = []
    for service in info.get("services") or []:
        if isinstance(service, dict) and service.get("name") and service.get("type"):
            nom = str(service["name"])
            # Dans un dossier, le nom d'un service est préfixé par ce dossier.
            base = racine.rsplit("/services", 1)[0] + "/services"
            couches.append({
                "id": f"{base}/{quote(nom)}/{service['type']}",
                "nom": nom,
                "type": service["type"],
            })
    for dossier in info.get("folders") or []:
        if isinstance(dossier, str):
            couches.append({"id": f"{racine}/{quote(dossier)}", "nom": dossier, "type": "dossier"})
    return couches[:MAX_COUCHES]


def _point_arcgis(geometrie):
    if not isinstance(geometrie, dict):
        return None, None, False
    if "x" in geometrie and "y" in geometrie:
        lat, lon = _coordonnees(geometrie.get("y"), geometrie.get("x"))
        return lat, lon, False
    for cle in ("rings", "paths"):
        parties = geometrie.get(cle)
        if isinstance(parties, list) and parties and isinstance(parties[0], list):
            lat, lon = _centre(parties[0])
            return lat, lon, True
    if isinstance(geometrie.get("points"), list):
        lat, lon = _centre(geometrie["points"])
        return lat, lon, True
    return None, None, False


def _arcgis(url, couche, filtre, limite, acces):
    parties = urlsplit(url)
    trouve = _RE_ARCGIS.match(parties.path)
    if trouve is None:
        racine = urlunsplit((parties.scheme, parties.netloc, parties.path.rstrip("/"), "", ""))
        return _sortie("arcgis", couches=_services_arcgis(_arcgis_json(racine, {"f": "json"}, acces), racine))

    service = urlunsplit((parties.scheme, parties.netloc, trouve["service"], "", ""))
    choisie = str(couche).strip() if couche not in (None, "") else trouve["couche"]
    if choisie is None:
        return _sortie("arcgis", couches=_couches_arcgis(_arcgis_json(service, {"f": "json"}, acces)))

    if not choisie.isdigit():
        # Le modèle retient plus volontiers le nom d'une couche que son numéro.
        couches = _couches_arcgis(_arcgis_json(service, {"f": "json"}, acces))
        par_nom = {str(c["nom"]).casefold(): c["id"] for c in couches}
        if choisie.casefold() not in par_nom:
            raise web.ErreurWeb(f"couche inconnue : {choisie[:80]}", code=COUCHE_INCONNUE)
        choisie = par_nom[choisie.casefold()]

    requete = f"{service}/{choisie}/query"
    commun = {"where": filtre or "1=1", "f": "json"}
    reponse = _arcgis_json(requete, {
        **commun,
        "outFields": "*",
        "outSR": 4326,
        "returnGeometry": "true",
        "resultRecordCount": limite,
    }, acces)

    objets = []
    traits = reponse.get("features")
    for trait in (traits if isinstance(traits, list) else [])[:limite]:
        if isinstance(trait, dict):
            lat, lon, approche = _point_arcgis(trait.get("geometry"))
            objets.append(_objet(_attributs(trait.get("attributes")), lat, lon, approche))

    # Le total est un complément : le perdre ne doit pas faire perdre les objets lus.
    try:
        total = _arcgis_json(requete, {**commun, "returnCountOnly": "true"}, acces).get("count")
    except web.ErreurWeb:
        total = None
    return _sortie("arcgis", total=total if isinstance(total, int) else None, objets=objets)


# ── Opendatasoft ─────────────────────────────────────────────────────────────


_RE_JEU_ODS = re.compile(r"/(?:explore/dataset|catalog/datasets)/([^/?#]+)", re.IGNORECASE)


def _titre_ods(entree):
    metas = entree.get("metas")
    if not isinstance(metas, dict):
        return None
    defaut = metas.get("default")
    return (defaut if isinstance(defaut, dict) else metas).get("title")


def _jeu_ods(parties):
    trouve = _RE_JEU_ODS.search(parties.path)
    if trouve:
        return unquote(trouve.group(1))
    for nom, valeur in parse_qsl(parties.query):
        if nom.lower() == "dataset" and valeur:
            return valeur
    return None


def _objet_ods(enregistrement):
    lat, lon, approche = None, None, False
    exclus = set()
    # Le point publié prime sur le centre d'une emprise, quel que soit l'ordre des colonnes.
    for cle, valeur in enregistrement.items():
        if isinstance(valeur, dict) and "lat" in valeur and "lon" in valeur:
            exclus.add(cle)
            if lat is None:
                lat, lon = _coordonnees(valeur.get("lat"), valeur.get("lon"))
    for cle, valeur in enregistrement.items():
        if isinstance(valeur, dict) and ("geometry" in valeur or "coordinates" in valeur):
            exclus.add(cle)
            if lat is None:
                lat, lon, approche = _point_geojson(valeur.get("geometry", valeur))
    return _objet(_attributs(enregistrement, exclus), lat, lon, approche)


def _opendatasoft(url, couche, filtre, limite, acces):
    parties = urlsplit(url)
    racine = f"{parties.scheme}://{parties.netloc}/api/explore/v2.1/catalog/datasets"
    jeu = str(couche).strip() if couche not in (None, "") else _jeu_ods(parties)

    if not jeu:
        catalogue = web.lire_json(racine, parametres={"limit": limite, "where": filtre}, **acces)
        if not isinstance(catalogue, dict):
            raise web.ReponseIllisible("réponse Opendatasoft inattendue")
        entrees = catalogue.get("results")
        if entrees is None:  # Forme de la version 2.0 de l'API.
            entrees = [e.get("dataset") for e in catalogue.get("datasets") or [] if isinstance(e, dict)]
        if not isinstance(entrees, list):
            raise web.ReponseIllisible("catalogue Opendatasoft inattendu")
        couches = [
            {"id": entree.get("dataset_id"), "nom": _titre_ods(entree)}
            for entree in entrees if isinstance(entree, dict) and entree.get("dataset_id")
        ]
        return _sortie("opendatasoft", couches=couches[:MAX_COUCHES], total=catalogue.get("total_count"))

    reponse = web.lire_json(
        f"{racine}/{quote(jeu, safe='')}/records",
        parametres={"limit": limite, "where": filtre},
        **acces,
    )
    if not isinstance(reponse, dict):
        raise web.ReponseIllisible("réponse Opendatasoft inattendue")
    enregistrements = reponse.get("results")
    if enregistrements is None:  # Forme de la version 2.0 de l'API.
        enregistrements = [
            (e.get("record") or {}).get("fields") for e in reponse.get("records") or [] if isinstance(e, dict)
        ]
    if not isinstance(enregistrements, list):
        raise web.ReponseIllisible("enregistrements Opendatasoft inattendus")
    objets = [_objet_ods(e) for e in enregistrements[:limite] if isinstance(e, dict)]
    return _sortie("opendatasoft", total=reponse.get("total_count"), objets=objets)


# ── WFS ──────────────────────────────────────────────────────────────────────


def _xml(texte):
    # Aucune DTD : un service n'en a pas besoin, et c'est par elle que passent
    # l'expansion d'entités et les inclusions de fichiers.
    if re.search(r"<!\s*(?:doctype|entity)", texte, re.IGNORECASE):
        raise web.ReponseIllisible("document XML avec DTD refusé")
    try:
        return ElementTree.fromstring(texte)
    except ElementTree.ParseError as exc:
        raise web.ReponseIllisible("document XML illisible") from exc


def _local(balise):
    return balise.rsplit("}", 1)[-1] if isinstance(balise, str) else ""


def _verifier_exception_wfs(racine):
    if _local(racine.tag) in ("ExceptionReport", "ServiceExceptionReport"):
        textes = [
            " ".join(element.text.split())
            for element in racine.iter()
            if _local(element.tag) in ("ExceptionText", "ServiceException") and element.text
        ]
        raise _ExceptionService(" ".join(textes)[:web.LONGUEUR_DETAIL] or "erreur du service WFS")


def _couches_wfs(texte):
    racine = _xml(texte)
    _verifier_exception_wfs(racine)
    couches = []
    for element in racine.iter():
        if _local(element.tag) != "FeatureType":
            continue
        champs = {_local(enfant.tag): (enfant.text or "").strip() for enfant in element}
        if champs.get("Name"):
            couches.append({"id": champs["Name"], "nom": champs.get("Title") or champs["Name"]})
    return couches


def _filtre_wfs(filtre):
    if not filtre:
        return {}
    # Un filtre OGC est du XML ; le reste suit la syntaxe CQL des serveurs GeoServer.
    return {"FILTER": filtre} if filtre.lstrip().startswith("<") else {"CQL_FILTER": filtre}


def _collection_wfs(texte):
    if texte.lstrip().startswith("<"):
        # Un serveur peut répondre par une exception XML sous un statut 200.
        _verifier_exception_wfs(_xml(texte))
        raise web.ReponseIllisible("réponse XML alors que du GeoJSON était demandé")
    try:
        collection = json.loads(texte)
    except ValueError as exc:
        raise web.ReponseIllisible("réponse GeoJSON illisible") from exc
    if not isinstance(collection, dict):
        raise web.ReponseIllisible("réponse GeoJSON inattendue")
    return collection


def _wfs(url, couche, filtre, limite, acces):
    if couche in (None, ""):
        texte = web.lire_texte(url, parametres={"service": "WFS", "request": "GetCapabilities"}, **acces)
        couches = _couches_wfs(texte)
        return _sortie("wfs", couches=couches[:MAX_COUCHES], total=len(couches))

    nom = str(couche).strip()
    commun = {
        "service": "WFS",
        "request": "GetFeature",
        "outputFormat": "application/json",
        "srsName": "EPSG:4326",
        **_filtre_wfs(filtre),
    }
    # Deux dialectes : 2.0.0, puis 1.1.0 pour les serveurs plus anciens. Le nom de l'autre
    # dialecte est retiré, car l'URL fournie peut déjà le porter.
    essais = (
        {"version": "2.0.0", "typeNames": nom, "count": limite, "typeName": None, "maxFeatures": None},
        {"version": "1.1.0", "typeName": nom, "maxFeatures": limite, "typeNames": None, "count": None},
    )
    echec = None
    for essai in essais:
        try:
            collection = _collection_wfs(web.lire_texte(url, parametres={**commun, **essai}, **acces))
        except (web.ErreurService, web.ReponseIllisible, _ExceptionService) as exc:
            echec = exc
            continue
        total = collection.get("numberMatched")
        if not isinstance(total, int):
            total = collection.get("totalFeatures")
        return _sortie(
            "wfs",
            total=total if isinstance(total, int) else None,
            objets=_objets_geojson(collection.get("features"), limite),
        )
    raise echec


# ── Géoportails : aiguillage ─────────────────────────────────────────────────


_LECTEURS = {
    "arcgis": _arcgis,
    "opendatasoft": _opendatasoft,
    "wfs": _wfs,
    "geojson": _geojson,
}
TYPES_GEOPORTAIL = ("auto", *_LECTEURS)


def detecter_format(url):
    """Format d'après l'URL, ou `None` si elle ne dit rien."""
    try:
        parties = urlsplit(url)
    except ValueError:
        return None
    chemin = parties.path.lower()
    requete = parties.query.lower()
    hote = (parties.hostname or "").lower()
    if "/rest/services" in chemin or re.search(r"/(?:featureserver|mapserver)(?:/|$)", chemin):
        return "arcgis"
    if (
        "/api/explore/" in chemin or "/explore/dataset/" in chemin or "/api/records/" in chemin
        or hote.endswith("opendatasoft.com")
    ):
        return "opendatasoft"
    if "service=wfs" in requete or re.search(r"/wfs(?:/|$)", chemin):
        return "wfs"
    if chemin.endswith((".geojson", ".geo.json")):
        return "geojson"
    return None


def interroger_geoportail(url, type="auto", couche=None, filtre=None, limite=LIMITE_OBJETS,
                          *, session=None, resolveur=None):
    """Interroge un service cartographique public.

    Sans `couche`, rend la liste des couches. `filtre` est transmis **tel quel, dans la
    syntaxe du service**, en paramètre encodé. Sortie commune, bornée :
    `{format, couches, total, objets: [{attributs, lat, lon}], tronque}`.
    """
    if type not in TYPES_GEOPORTAIL:
        return None, Panne(PARAMETRE_INVALIDE, f"type inconnu : {str(type)[:40]}")
    if filtre is not None and not isinstance(filtre, str):
        return None, Panne(PARAMETRE_INVALIDE, "le filtre doit être un texte")
    if not isinstance(url, str):
        return None, Panne(PARAMETRE_INVALIDE, "URL manquante")

    acces = {"session": session, "resolveur": resolveur}
    limite = _borne(limite, LIMITE_OBJETS, MAX_OBJETS)
    format_ = detecter_format(url) if type == "auto" else type
    try:
        return _LECTEURS[format_ or "geojson"](url, couche, filtre, limite, acces), None
    except web.ErreurWeb as exc:
        if format_ is None and isinstance(exc, (web.TypeIllisible, web.ReponseIllisible)):
            # L'essai en GeoJSON n'était qu'une supposition : ce n'est pas au service de
            # porter l'échec, mais à l'URL de ne pas avoir dit ce qu'elle était.
            return None, Panne(FORMAT_INCONNU, "format non reconnu : précisez le type de service")
        return None, Panne(exc.code, str(exc) or None)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        # Ces réponses viennent d'un service quelconque : une forme imprévue est une
        # réponse illisible, à dire comme telle, et non une panne de l'outil.
        logger.warning("agent : réponse de géoportail inexploitable", exc_info=True)
        return None, Panne(throttle.ERREUR_ILLISIBLE, "réponse du service inexploitable")


# ── RNB ──────────────────────────────────────────────────────────────────────


def _batiment_rnb(brut):
    if not isinstance(brut, dict) or not isinstance(brut.get("rnb_id"), str) or not brut["rnb_id"].strip():
        return None
    point = brut.get("point")
    coordonnees = point.get("coordinates") if isinstance(point, dict) else None
    lat, lon = None, None
    if isinstance(coordonnees, (list, tuple)) and len(coordonnees) >= 2:
        lat, lon = _coordonnees(coordonnees[1], coordonnees[0])
    return {"rnb_id": brut["rnb_id"].strip(), "lat": lat, "lon": lon}


def rechercher_rnb(adresse, commune, *, cadenceur=None):
    """Bâtiments du RNB à une adresse, sans rien écrire.

    Le géocodage ne nourrit les replis (clé BAN, boîte englobante) que s'il est fiable :
    autour d'un centre de commune, ils rameneraient les voisins de la mairie.

    Si rien n'est trouvé alors qu'un appel a échoué, c'est une panne : tous les chemins
    n'ont pas été essayés, et conclure à l'absence ferait créer un site vide à tort.
    """
    coupe = _acces_coupe()
    if coupe:
        return None, coupe
    adresse = adresse.strip() if isinstance(adresse, str) else ""
    commune = commune.strip() if isinstance(commune, str) else ""
    if not adresse or not commune:
        return None, Panne(PARAMETRE_INVALIDE, "adresse et commune requises")

    cadenceur = _cadenceur(cadenceur)
    candidat, _appariement, erreur_geocodage = referentiels.geocoder(adresse, commune, cadenceur=cadenceur)
    fiable = candidat if candidat and candidat.get("fiabilite") in (HAUTE, MOYENNE) else None
    reperes = fiable or {}
    bruts, methode, erreur_rnb = referentiels.rnb_batiments(
        adresse, commune,
        cle_ban=reperes.get("cle_ban"), lat=reperes.get("lat"), lon=reperes.get("lon"),
        cadenceur=cadenceur,
    )
    if not bruts and (erreur_rnb or erreur_geocodage):
        return None, erreur_rnb or erreur_geocodage

    batiments = [b for b in map(_batiment_rnb, bruts) if b]
    if bruts and not batiments:
        return None, Panne(throttle.ERREUR_ILLISIBLE, "réponse du RNB sans identifiant")

    fiabilite = None
    if batiments:
        fiabilite = referentiels.rnb_appariement(bruts, methode, cible=f"{adresse}, {commune}").fiabilite
    return {
        "nombre": len(batiments),
        "methode": methode,
        "fiabilite": fiabilite,
        "adresse_localisee": fiable is not None,
        "adresse_retenue": reperes.get("label"),
        "batiments": batiments,
    }, None
