# -*- coding: utf-8 -*-
"""
Flux WFS — fonctions PURES : lecture des réponses, projections, allègement.

Bibliothèque standard seulement : exercé par `test_map_wfs_pur.py` sans base,
sans réseau, sans Django.

**Ce que Géorisques a appris, et que ce module encode** (MapServer,
`mapsref.brgm.fr/wxs/georisques/risques`, éprouvé le 2026-11-20) :

- `GetFeature` sait rendre du GeoJSON
  (`application/json; subtype=geojson; charset=utf-8`), en WFS 2.0 ;
- **`propertyName` est ignoré** par cette sortie : chaque objet arrive avec
  TOUTES ses propriétés, dont, pour la couche des argiles, trois géométries
  entières en WKB hexadécimal (`geom_l93_2m`, `_1m`, `_500k`…) — 118 Ko pour
  un seul objet. Les propriétés sont donc filtrées ici, côté serveur, avant
  d'aller au navigateur ;
- **`GetPropertyValue` fonctionne** et ne rend que la valeur demandée (moins de
  1 Ko) : c'est lui qui sert à lire une valeur sous un bâtiment, et à analyser
  les valeurs d'un attribut sur toute la couche ;
- la projection par défaut est `urn:ogc:def:crs:EPSG::4326`, qui en WFS 2.0
  met la **latitude avant la longitude**. On interroge donc en
  `urn:ogc:def:crs:EPSG::3857`, sans ambiguïté d'axe, et on reprojette ici —
  par les formules exactes du Mercator sphérique, sans pyproj.

**XML.** Les réponses sont lues par ElementTree, après refus de tout document
qui déclare un `DOCTYPE` ou une entité : c'est la porte des bombes d'entités,
et aucune réponse WFS légitime n'en a besoin.
"""
import math
import re
import xml.etree.ElementTree as ET

#: Le service de Géorisques, proposé par défaut dans le paramétrage.
URL_GEORISQUES = "https://mapsref.brgm.fr/wxs/georisques/risques"

VERSION = "2.0.0"
SRS_3857 = "urn:ogc:def:crs:EPSG::3857"

#: Rayon de la sphère d'EPSG:3857.
RAYON = 6378137.0
#: Latitude au-delà de laquelle le Mercator n'est plus défini.
LATITUDE_MAX = 85.05112878

#: Attributs qui portent une géométrie sous forme de texte (WKB, WKT) : jamais
#: proposés, jamais envoyés au navigateur.
MOTIF_ATTRIBUT_GEOMETRIQUE = re.compile(r"^(the_)?geom|wkb|wkt|^shape$", re.IGNORECASE)

_DECLARATIONS_INTERDITES = re.compile(r"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)


class ReponseWfsIllisible(ValueError):
    """La réponse n'a pas la forme attendue d'un service WFS."""


def _racine(xml_texte):
    if not isinstance(xml_texte, str) or not xml_texte.strip():
        raise ReponseWfsIllisible("réponse vide")
    if _DECLARATIONS_INTERDITES.search(xml_texte[:4096]) or "<!ENTITY" in xml_texte:
        raise ReponseWfsIllisible("document XML avec DOCTYPE ou entité : refusé")
    try:
        return ET.fromstring(xml_texte)
    except ET.ParseError as exc:
        raise ReponseWfsIllisible(f"XML illisible ({exc})") from exc


def _local(balise):
    """Le nom d'une balise sans son espace de noms : `{ns}Name` → `Name`."""
    return balise.rsplit("}", 1)[-1] if isinstance(balise, str) else ""


def _enfants(element, nom):
    return [e for e in list(element) if _local(e.tag) == nom]


def _premier_texte(element, nom):
    for enfant in _enfants(element, nom):
        return (enfant.text or "").strip()
    return ""


def _exception_ows(racine):
    """Le message d'une `ows:ExceptionReport`, ou `None` si ce n'en est pas une."""
    if _local(racine.tag) not in ("ExceptionReport", "ServiceExceptionReport"):
        return None
    textes = [(e.text or "").strip() for e in racine.iter() if _local(e.tag) in ("ExceptionText", "ServiceException")]
    return " ; ".join(t for t in textes if t) or "erreur du service"


# ── Capacités ────────────────────────────────────────────────────────────────


def lire_capacites(xml_texte):
    """Ce qu'un `GetCapabilities` WFS déclare, réduit à ce dont on se sert.

    Rend `{"titre", "versions", "operations", "formats_getfeature", "couches"}`,
    chaque couche étant `{"nom", "titre", "resume", "formats", "geojson"}` :
    `geojson` est le format de sortie GeoJSON qu'elle déclare, ou `None`.
    """
    racine = _racine(xml_texte)
    erreur = _exception_ows(racine)
    if erreur:
        raise ReponseWfsIllisible(erreur)
    if _local(racine.tag) != "WFS_Capabilities":
        raise ReponseWfsIllisible(f"ce n'est pas une réponse GetCapabilities WFS ({_local(racine.tag)})")

    titre = ""
    for ident in racine.iter():
        if _local(ident.tag) == "ServiceIdentification":
            titre = _premier_texte(ident, "Title")
            break

    operations = []
    formats_getfeature = []
    for operation in racine.iter():
        if _local(operation.tag) != "Operation":
            continue
        nom = operation.get("name") or ""
        operations.append(nom)
        if nom == "GetFeature":
            for parametre in operation.iter():
                if _local(parametre.tag) == "Parameter" and (parametre.get("name") or "").lower() == "outputformat":
                    formats_getfeature += [(v.text or "").strip() for v in parametre.iter() if _local(v.tag) == "Value"]

    versions = sorted({(v.text or "").strip() for p in racine.iter()
                       if _local(p.tag) == "Parameter" and (p.get("name") or "").lower() in ("version", "acceptversions")
                       for v in p.iter() if _local(v.tag) == "Value" and (v.text or "").strip()})

    couches = []
    for type_ in racine.iter():
        if _local(type_.tag) != "FeatureType":
            continue
        nom = _premier_texte(type_, "Name")
        if not nom:
            continue
        formats = []
        for bloc in _enfants(type_, "OutputFormats"):
            formats += [(f.text or "").strip() for f in _enfants(bloc, "Format") if (f.text or "").strip()]
        couches.append({
            "nom": nom,
            "titre": _premier_texte(type_, "Title") or nom,
            "resume": _premier_texte(type_, "Abstract"),
            "formats": formats,
            "geojson": format_geojson(formats or formats_getfeature),
        })

    return {
        "titre": titre,
        "versions": versions,
        "operations": sorted(set(operations)),
        "formats_getfeature": formats_getfeature,
        "couches": couches,
    }


def format_geojson(formats):
    """Le format de sortie GeoJSON parmi ceux déclarés, ou `None`.

    `subtype=geojson` d'abord (MapServer), puis `application/json` (GeoServer).
    """
    candidats = [f for f in (formats or []) if isinstance(f, str)]
    for f in candidats:
        if "geojson" in f.lower():
            return f
    for f in candidats:
        if f.lower().startswith("application/json"):
            return f
    return None


# ── Description d'une couche ─────────────────────────────────────────────────


def lire_description(xml_texte):
    """Les attributs d'une couche, d'après son `DescribeFeatureType`.

    Rend `{"geometrie": nom_de_la_propriété_géométrique | None, "attributs":
    [{"nom", "type", "propose"}]}`. `propose` est faux pour un attribut qui
    porte une géométrie sous forme de texte (WKB, WKT) : il ne servira jamais
    de règle, et pèse souvent plus que tout le reste.
    """
    racine = _racine(xml_texte)
    erreur = _exception_ows(racine)
    if erreur:
        raise ReponseWfsIllisible(erreur)

    geometrie = None
    attributs = []
    vus = set()
    for element in racine.iter():
        if _local(element.tag) != "element" or element.get("name") is None:
            continue
        # Les éléments de premier niveau déclarent la couche elle-même
        # (`substitutionGroup`) : seuls ceux d'une séquence sont des attributs.
        if element.get("substitutionGroup"):
            continue
        nom = element.get("name")
        type_ = element.get("type") or ""
        if nom in vus:
            continue
        vus.add(nom)
        if "gml:" in type_ and "PropertyType" in type_:
            geometrie = geometrie or nom
            continue
        attributs.append({
            "nom": nom,
            "type": type_.split(":")[-1] or "string",
            "propose": not MOTIF_ATTRIBUT_GEOMETRIQUE.search(nom),
        })
    return {"geometrie": geometrie, "attributs": attributs}


# ── Valeurs ──────────────────────────────────────────────────────────────────


def lire_valeurs(xml_texte):
    """Les valeurs d'un `GetPropertyValue` : `(valeurs, numberMatched, numberReturned)`.

    `numberMatched` peut valoir `None` (« unknown ») : on ne sait pas alors si
    la liste est complète.
    """
    racine = _racine(xml_texte)
    erreur = _exception_ows(racine)
    if erreur:
        raise ReponseWfsIllisible(erreur)
    if _local(racine.tag) != "ValueCollection":
        raise ReponseWfsIllisible(f"ce n'est pas une réponse GetPropertyValue ({_local(racine.tag)})")
    valeurs = []
    for membre in _enfants(racine, "member"):
        enfants = list(membre)
        if enfants:
            texte = (enfants[0].text or "").strip()
        else:
            texte = (membre.text or "").strip()
        valeurs.append(texte if texte != "" else None)

    def entier(nom):
        try:
            return int(racine.get(nom))
        except (TypeError, ValueError):
            return None

    return valeurs, entier("numberMatched"), entier("numberReturned")


# ── Projections (EPSG:4326 ↔ EPSG:3857, Mercator sphérique) ──────────────────


def vers_3857(lon, lat):
    lat = max(-LATITUDE_MAX, min(LATITUDE_MAX, lat))
    x = RAYON * math.radians(lon)
    y = RAYON * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
    return x, y


def vers_4326(x, y):
    lon = math.degrees(x / RAYON)
    lat = math.degrees(2 * math.atan(math.exp(y / RAYON)) - math.pi / 2)
    return lon, lat


def bbox_3857(lngmin, latmin, lngmax, latmax):
    """Une emprise WGS84 en EPSG:3857, au format du paramètre `bbox` (x, y, x, y, srs)."""
    x1, y1 = vers_3857(lngmin, latmin)
    x2, y2 = vers_3857(lngmax, latmax)
    return f"{min(x1, x2):.2f},{min(y1, y2):.2f},{max(x1, x2):.2f},{max(y1, y2):.2f},{SRS_3857}"


def bbox_autour(lon, lat, demi_cote_m=1.0):
    """Un carré de 2 × `demi_cote_m` mètres (en EPSG:3857) autour d'un point.

    C'est l'interrogation « sous le bâtiment » : MapServer teste
    l'intersection réelle avec la géométrie, pas seulement son emprise.
    """
    x, y = vers_3857(lon, lat)
    return f"{x - demi_cote_m:.2f},{y - demi_cote_m:.2f},{x + demi_cote_m:.2f},{y + demi_cote_m:.2f},{SRS_3857}"


def _reprojeter_coordonnees(coordonnees):
    if (isinstance(coordonnees, (list, tuple)) and len(coordonnees) >= 2
            and all(isinstance(c, (int, float)) for c in coordonnees[:2])):
        lon, lat = vers_4326(coordonnees[0], coordonnees[1])
        return [lon, lat]
    if isinstance(coordonnees, (list, tuple)):
        return [_reprojeter_coordonnees(c) for c in coordonnees]
    return coordonnees


def reprojeter_geometrie(geometrie):
    """Une géométrie GeoJSON d'EPSG:3857 en WGS84 (lon, lat)."""
    if not isinstance(geometrie, dict):
        return geometrie
    if geometrie.get("type") == "GeometryCollection":
        return {**geometrie, "geometries": [reprojeter_geometrie(g) for g in geometrie.get("geometries") or []]}
    if "coordinates" not in geometrie:
        return geometrie
    return {**geometrie, "coordinates": _reprojeter_coordonnees(geometrie["coordinates"])}


def emprise(geometrie):
    """`(xmin, ymin, xmax, ymax)` d'une géométrie GeoJSON, ou `None`."""
    xs, ys = [], []

    def parcourir(c):
        if isinstance(c, (list, tuple)) and len(c) >= 2 and all(isinstance(v, (int, float)) for v in c[:2]):
            xs.append(c[0])
            ys.append(c[1])
        elif isinstance(c, (list, tuple)):
            for sous in c:
                parcourir(sous)

    if isinstance(geometrie, dict):
        if geometrie.get("type") == "GeometryCollection":
            for g in geometrie.get("geometries") or []:
                e = emprise(g)
                if e:
                    xs += [e[0], e[2]]
                    ys += [e[1], e[3]]
        else:
            parcourir(geometrie.get("coordinates"))
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def alleger_proprietes(proprietes, gardees):
    """Les seules propriétés `gardees` : le reste — WKB, WKT, textes énormes — reste au serveur."""
    if not isinstance(proprietes, dict):
        return {}
    return {nom: valeur for nom, valeur in proprietes.items() if nom in gardees}
