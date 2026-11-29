# -*- coding: utf-8 -*-
"""
Flux WFS — les couches d'un service public, comme sources de la page carte.

Une couche WFS retenue devient une ligne du registre des cartes (`type =
'wfs'`), sans table : ses objets restent chez le service, et le serveur les y
lit à la demande. Elle apparaît donc comme n'importe quel fond — dans la liste,
dans les catégories, dans les règles — et :

- `/v1/mapget` y lit les objets d'une fenêtre (`GetFeature`, GeoJSON),
  **allégés** des propriétés lourdes, reprojetés et simplifiés à l'échelle ;
- `/v1/mapgetvalue` y lit la valeur sous un bâtiment (`GetPropertyValue`) ;
- `/v1/mapprofil` y analyse les valeurs d'un attribut, sur toute la couche.

Ce module-ci fait les appels ; ce qui se vérifie sans réseau vit dans
`map_wfs_pur.py`.

**Sécurité.** Seul un administrateur désigne une adresse, et seulement pour
lire des capacités ou enregistrer des couches. Ensuite, aucun appel ne prend
une URL du navigateur : l'adresse vient du registre. Chaque requête passe par
`agents.web.lire_service` — adresse publique exigée, revérifiée à chaque
redirection et relue après connexion — sous son propre interrupteur,
`CARTO_WFS_ENABLED`.
"""
import hashlib
import json
import logging

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser

from ...Database.BDD import database
from ...Utils.autorized import autorization
from . import map_wfs_pur as pur
from .map_lots import Profileur
from .map_registre import assurer_colonnes_registre, lire_json

logger = logging.getLogger(__name__)

#: Plafonds de lecture. Les capacités de Géorisques pèsent 276 Ko, une valeur
#: moins de 1 Ko ; une fenêtre d'objets peut peser plusieurs Mo, à cause des
#: géométries de niveau départemental et des WKB que le service y joint.
PLAFOND_CAPACITES = 8 * 1024 * 1024
PLAFOND_DESCRIPTION = 1024 * 1024
PLAFOND_OBJETS = 40 * 1024 * 1024
PLAFOND_VALEURS = 8 * 1024 * 1024

#: Objets demandés au plus par fenêtre. Au-delà, la réponse est dite tronquée.
#: 500, et non davantage : c'est le `CountDefault` que Géorisques annonce, et
#: rien ne dit qu'il n'en fait pas aussi un plafond. Demander 1000 à un service
#: qui en rend 500 ferait passer une fenêtre tronquée pour complète — la sortie
#: GeoJSON de MapServer ne dit pas combien d'objets correspondaient.
MAX_OBJETS = 500
#: Valeurs lues au plus pour profiler un attribut sur toute la couche.
MAX_VALEURS_PROFIL = 10000
#: Durées de cache : une valeur sous un point ne change pas d'un clic à
#: l'autre, une fenêtre d'objets se relit quand on revient sur ses pas.
CACHE_VALEUR_S = 3600
CACHE_OBJETS_S = 900
CACHE_PROFIL_S = 3600

LONGUEUR_LIBELLE = 120


class ErreurFlux(Exception):
    """Le flux n'a pas pu être lu. `statut` est le code HTTP à rendre."""

    def __init__(self, message, statut=status.HTTP_502_BAD_GATEWAY):
        super().__init__(message)
        self.statut = statut


def acces_wfs():
    """`CARTO_WFS_ENABLED`, lu à chaque appel. Vrai par défaut."""
    return bool(getattr(settings, "CARTO_WFS_ENABLED", True))


def _lire(url, parametres, plafond):
    """Le texte d'une réponse du service, ou `ErreurFlux` avec un motif lisible."""
    from ...agents import web

    try:
        return web.lire_service(url, parametres=parametres, plafond=plafond, acces=acces_wfs).texte
    except web.AccesCoupe as exc:
        raise ErreurFlux("la lecture des flux WFS est désactivée (CARTO_WFS_ENABLED)",
                         status.HTTP_503_SERVICE_UNAVAILABLE) from exc
    except web.UrlRefusee as exc:
        raise ErreurFlux(f"adresse refusée : {exc}", status.HTTP_400_BAD_REQUEST) from exc
    except web.TropVolumineux as exc:
        raise ErreurFlux(f"réponse trop volumineuse ({exc}) : zoomez davantage") from exc
    except web.ErreurWeb as exc:
        raise ErreurFlux(f"le service n'a pas répondu correctement ({exc.code} : {exc})") from exc


def _cle(*morceaux):
    return "wfs:" + hashlib.sha1(json.dumps(morceaux, ensure_ascii=False).encode("utf-8")).hexdigest()


# ── Lecture du service ───────────────────────────────────────────────────────


def capacites(url):
    texte = _lire(url, {"service": "WFS", "version": pur.VERSION, "request": "GetCapabilities"},
                  PLAFOND_CAPACITES)
    try:
        return pur.lire_capacites(texte)
    except pur.ReponseWfsIllisible as exc:
        raise ErreurFlux(f"capacités illisibles : {exc}") from exc


def description(url, couche):
    texte = _lire(url, {"service": "WFS", "version": pur.VERSION, "request": "DescribeFeatureType",
                        "typeNames": couche}, PLAFOND_DESCRIPTION)
    try:
        return pur.lire_description(texte)
    except pur.ReponseWfsIllisible as exc:
        raise ErreurFlux(f"description de « {couche} » illisible : {exc}") from exc


def _source(ligne):
    """Ce qu'il faut savoir d'une ligne de registre WFS pour l'interroger."""
    url = (ligne or {}).get("url_wfs")
    couche = (ligne or {}).get("couche_wfs")
    if not url or not couche:
        raise ErreurFlux("source WFS incomplète dans le registre (adresse ou couche manquante)",
                         status.HTTP_500_INTERNAL_SERVER_ERROR)
    attributs = lire_json(ligne, "attributs_wfs", []) or []
    return {
        "nom": ligne.get("name"),
        "url": url,
        "couche": couche,
        "format": ligne.get("format_wfs") or "application/json",
        "attributs": [a["nom"] for a in attributs if isinstance(a, dict) and a.get("nom")],
        "proposes": [a["nom"] for a in attributs if isinstance(a, dict) and a.get("nom") and a.get("propose", True)],
    }


def objets_dans(ligne, lngmin, latmin, lngmax, latmax):
    """Les objets d'une fenêtre, en GeoJSON WGS84, allégés et simplifiés.

    Seuls les attributs **proposés** de la couche sont gardés : la sortie
    GeoJSON de MapServer ignore `propertyName`, et rendrait sinon au
    navigateur des géométries entières en WKB hexadécimal, rangées dans les
    propriétés.

    La simplification suit la fenêtre (environ 1/1500 de sa largeur) : une
    géométrie départementale vue à l'échelle d'une ville n'a pas besoin de
    tous ses sommets, et le navigateur ne pourrait pas tous les dessiner.
    """
    source = _source(ligne)
    cle = _cle("objets", source["url"], source["couche"],
               [round(v, 3) for v in (lngmin, latmin, lngmax, latmax)])
    deja = cache.get(cle)
    if deja is not None:
        return deja

    texte = _lire(source["url"], {
        "service": "WFS", "version": pur.VERSION, "request": "GetFeature",
        "typeNames": source["couche"], "count": MAX_OBJETS,
        "srsName": pur.SRS_3857, "bbox": pur.bbox_3857(lngmin, latmin, lngmax, latmax),
        "outputFormat": source["format"],
    }, PLAFOND_OBJETS)
    try:
        collection = json.loads(texte)
    except ValueError as exc:
        raise ErreurFlux("le service n'a pas rendu de GeoJSON lisible") from exc
    if not isinstance(collection, dict) or not isinstance(collection.get("features"), list):
        raise ErreurFlux("le service n'a pas rendu de FeatureCollection")

    tolerance = max(lngmax - lngmin, latmax - latmin) / 1500
    gardees = set(source["proposes"])
    features = []
    for rang, feature in enumerate(collection["features"]):
        if not isinstance(feature, dict):
            continue
        geometrie = _simplifier(pur.reprojeter_geometrie(feature.get("geometry")), tolerance)
        boite = pur.emprise(geometrie)
        if boite is None:
            continue
        features.append({
            "id": feature.get("id", rang),
            "type": "Feature",
            "geometry": geometrie,
            "properties": pur.alleger_proprietes(feature.get("properties"), gardees),
            "lot": None,
            "bbox": list(boite),
        })
    resultat = {"features": features, "tronque": len(collection["features"]) >= MAX_OBJETS}
    cache.set(cle, resultat, CACHE_OBJETS_S)
    return resultat


def _simplifier(geometrie, tolerance):
    if not isinstance(geometrie, dict) or tolerance <= 0:
        return geometrie
    try:
        from shapely.geometry import mapping, shape

        forme = shape(geometrie)
        if forme.geom_type in ("Point", "MultiPoint"):
            return geometrie
        simple = forme.simplify(tolerance, preserve_topology=True)
        return mapping(simple) if not simple.is_empty else geometrie
    except Exception:
        # Une géométrie que shapely ne sait pas lire est rendue telle quelle :
        # mieux vaut un dessin lourd qu'un objet manquant.
        return geometrie


def valeur_sous(ligne, attribut, lat, lon):
    """La valeur de `attribut` sous un point (carré de 2 m), ou `None` s'il n'y a rien.

    `GetPropertyValue` et non `GetFeature` : la valeur seule, sans géométrie.
    Sur Géorisques, 845 octets au lieu de 118 Ko.
    """
    source = _source(ligne)
    if source["attributs"] and attribut not in source["attributs"]:
        raise ErreurFlux(f"la couche « {source['couche']} » n'a pas d'attribut « {attribut} »",
                         status.HTTP_400_BAD_REQUEST)
    cle = _cle("valeur", source["url"], source["couche"], attribut, round(lat, 7), round(lon, 7))
    deja = cache.get(cle)
    if deja is not None:
        return deja.get("valeur")

    texte = _lire(source["url"], {
        "service": "WFS", "version": pur.VERSION, "request": "GetPropertyValue",
        "typeNames": source["couche"], "valueReference": attribut, "count": 5,
        "bbox": pur.bbox_autour(lon, lat),
    }, PLAFOND_VALEURS)
    try:
        valeurs, _, _ = pur.lire_valeurs(texte)
    except pur.ReponseWfsIllisible as exc:
        raise ErreurFlux(f"valeur illisible : {exc}") from exc
    valeur = next((v for v in valeurs if v is not None), None)
    cache.set(cle, {"valeur": valeur}, CACHE_VALEUR_S)
    return valeur


def profil_attribut(ligne, attribut):
    """Le profil d'un attribut sur toute la couche, au format de `map_lots.Profileur`.

    Lu par `GetPropertyValue`, borné à `MAX_VALEURS_PROFIL` valeurs : au-delà,
    les valeurs distinctes sont dites incomplètes.
    """
    source = _source(ligne)
    cle = _cle("profil", source["url"], source["couche"], attribut)
    deja = cache.get(cle)
    if deja is not None:
        return deja

    texte = _lire(source["url"], {
        "service": "WFS", "version": pur.VERSION, "request": "GetPropertyValue",
        "typeNames": source["couche"], "valueReference": attribut, "count": MAX_VALEURS_PROFIL,
    }, PLAFOND_VALEURS)
    try:
        valeurs, trouvees, rendues = pur.lire_valeurs(texte)
    except pur.ReponseWfsIllisible as exc:
        raise ErreurFlux(f"valeurs illisibles : {exc}") from exc

    profileur = Profileur()
    for valeur in valeurs:
        profileur.ajouter({attribut: valeur})
    # Un attribut toujours vide n'entre pas dans le profil : on le décrit alors
    # comme tel, plutôt que de le faire disparaître.
    stats = profileur.rendre()["attributs"].get(attribut) or {
        "presents": 0, "absents": len(valeurs), "natures": {"nombre": 0, "texte": 0, "booleen": 0, "autre": 0},
        "numeriques": 0, "min": None, "max": None, "distinctes": [], "distinctes_completes": True,
    }
    complet = trouvees is not None and rendues is not None and trouvees <= rendues
    stats = dict(stats, distinctes_completes=bool(stats.get("distinctes_completes")) and complet)
    resultat = {"attribut": stats, "valeurs_lues": len(valeurs), "objets": trouvees}
    cache.set(cle, resultat, CACHE_PROFIL_S)
    return resultat


def profil_de_source(ligne):
    """Le profil d'une source WFS, sans valeurs : la liste de ses attributs.

    Les valeurs d'un attribut se lisent à la demande (`profil_attribut`) :
    toutes les lire d'un coup coûterait une requête par attribut.
    """
    source = _source(ligne)
    vide = {"presents": 0, "absents": 0,
            "natures": {"nombre": 0, "texte": 0, "booleen": 0, "autre": 0},
            "numeriques": 0, "min": None, "max": None, "distinctes": [],
            "distinctes_completes": False, "a_lire": True}
    return {
        "version": 1,
        "features": None,
        "lots": {},
        "attributs": {nom: dict(vide) for nom in source["proposes"]},
        "attributs_tronques": False,
    }


# ── Endpoints d'administration ───────────────────────────────────────────────


def _refus_admin(request):
    A = autorization(request.user.get("email"))
    if not A.admin():
        return JsonResponse({'error': 'Utilisateur non autorisé'}, status=status.HTTP_401_UNAUTHORIZED)
    return None


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(type=openapi.TYPE_OBJECT, required=['url'],
                                properties={'url': openapi.Schema(type=openapi.TYPE_STRING)}),
    responses={200: openapi.Response(description="Couches publiées par le service")},
    tags=['Cartes'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def wfs_capacites(request):
    """Les couches d'un service WFS (ADMIN), pour choisir celles à ajouter."""
    refus = _refus_admin(request)
    if refus:
        return refus
    url = (request.data.get('url') or pur.URL_GEORISQUES).strip()
    try:
        lues = capacites(url)
    except ErreurFlux as exc:
        return JsonResponse({'error': str(exc)}, status=exc.statut)

    deja = {(l.get("url_wfs"), l.get("couche_wfs")): l.get("name")
            for l in (database("map").get_all_rows() if database("map").check().exist() else []) or []
            if l.get("type") == "wfs"}
    couches = [dict(c, deja_ajoutee=deja.get((url, c["nom"]))) for c in lues["couches"]]
    return JsonResponse({
        'url': url,
        'titre': lues["titre"],
        'get_property_value': 'GetPropertyValue' in lues["operations"],
        'couches': couches,
    }, status=status.HTTP_200_OK)


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT, required=['url', 'couches'],
        properties={
            'url': openapi.Schema(type=openapi.TYPE_STRING),
            'couches': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_OBJECT),
                                      description="[{nom, libelle}] : la couche et son nom dans la liste des fonds"),
        },
    ),
    responses={200: openapi.Response(description="Couches ajoutées, et celles refusées avec leur motif")},
    tags=['Cartes'],
)
@api_view(['POST'])
@parser_classes([JSONParser])
def wfs_ajouter(request):
    """Ajoute des couches WFS au registre des cartes (ADMIN).

    Chaque couche est vérifiée avant d'être enregistrée : elle doit figurer
    dans les capacités, savoir rendre du GeoJSON, et sa description doit être
    lisible. Une couche refusée n'empêche pas les autres.
    """
    refus = _refus_admin(request)
    if refus:
        return refus
    url = (request.data.get('url') or '').strip()
    demandees = request.data.get('couches') or []
    if not url or not isinstance(demandees, list) or not demandees:
        return JsonResponse({'error': 'MISSING_PARAMETERS: url et couches sont requis'},
                            status=status.HTTP_400_BAD_REQUEST)
    try:
        lues = capacites(url)
    except ErreurFlux as exc:
        return JsonResponse({'error': str(exc)}, status=exc.statut)
    if 'GetPropertyValue' not in lues["operations"]:
        return JsonResponse({'error': "ce service ne propose pas GetPropertyValue : la valeur sous un "
                                      "bâtiment ne pourrait pas être lue"}, status=status.HTTP_400_BAD_REQUEST)
    publiees = {c["nom"]: c for c in lues["couches"]}

    DB_map = database("map")
    existants = {l.get("name") for l in (DB_map.get_all_rows() if DB_map.check().exist() else []) or []}
    ajoutees, refusees = [], []
    for demande in demandees:
        nom = (demande or {}).get('nom') if isinstance(demande, dict) else None
        libelle = " ".join(str((demande or {}).get('libelle') or '').split()) if isinstance(demande, dict) else ''
        couche = publiees.get(nom)
        if couche is None:
            refusees.append({'nom': nom, 'motif': "absente des capacités du service"})
            continue
        libelle = (libelle or couche["titre"] or nom)[:LONGUEUR_LIBELLE]
        if not couche["geojson"]:
            refusees.append({'nom': nom, 'motif': "ne sait pas rendre de GeoJSON"})
            continue
        if libelle in existants:
            refusees.append({'nom': nom, 'motif': f"le nom « {libelle} » est déjà celui d'un fond"})
            continue
        try:
            decrite = description(url, nom)
        except ErreurFlux as exc:
            refusees.append({'nom': nom, 'motif': str(exc)})
            continue
        if not any(a["propose"] for a in decrite["attributs"]):
            refusees.append({'nom': nom, 'motif': "aucun attribut exploitable"})
            continue

        ligne = {
            'name': libelle, 'type': 'wfs', 'crs': 'EPSG:4326',
            'url_wfs': url, 'couche_wfs': nom, 'format_wfs': couche["geojson"],
            'attributs_wfs': json.dumps(decrite["attributs"], ensure_ascii=False),
            'geometrie_wfs': decrite["geometrie"] or '',
            'lots': '{}',
        }
        if DB_map.check().exist():
            assurer_colonnes_registre(DB_map)
        DB_map.add_row(ligne)
        existants.add(libelle)
        ajoutees.append({'nom': nom, 'libelle': libelle,
                         'attributs': [a["nom"] for a in decrite["attributs"] if a["propose"]]})

    return JsonResponse({'ajoutees': ajoutees, 'refusees': refusees}, status=status.HTTP_200_OK)
