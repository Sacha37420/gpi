#!/usr/bin/env python3
"""
Tests des fonctions PURES des flux WFS (`map_wfs_pur.py`) : aucun réseau,
aucune base, aucun Django — le module n'importe que la bibliothèque standard.

Les réponses ci-dessous sont des **extraits réels** du service de Géorisques
(`mapsref.brgm.fr/wxs/georisques/risques`, MapServer, lus le 2026-11-20),
réduits à ce que les fonctions lisent.

Suit la convention du dépôt (script autonome, `check` empilant dans
`failures`, `sys.exit(1)` final). Exécution : `python test_map_wfs_pur.py`
depuis ce dossier.
"""
import importlib.util
import math
import os
import sys

_CHEMIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "map_wfs_pur.py")
_spec = importlib.util.spec_from_file_location("map_wfs_pur", _CHEMIN)
pur = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pur)

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def check_close(desc, expected, actual, tol=1e-6):
    if actual is None or abs(actual - expected) > tol:
        failures.append(f"{desc}: attendu {expected!r} (±{tol}), obtenu {actual!r}")


def leve(desc, fonction, *args):
    try:
        fonction(*args)
    except pur.ReponseWfsIllisible:
        return
    failures.append(f"{desc}: ReponseWfsIllisible attendue, rien n'a été levé")


CAPACITES = """<?xml version="1.0" encoding="UTF-8"?>
<wfs:WFS_Capabilities xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns:ows="http://www.opengis.net/ows/1.1"
    xmlns="http://www.opengis.net/wfs/2.0" version="2.0.0">
  <ows:ServiceIdentification><ows:Title>Géorisques</ows:Title></ows:ServiceIdentification>
  <ows:OperationsMetadata>
    <ows:Operation name="GetCapabilities"/>
    <ows:Operation name="DescribeFeatureType"/>
    <ows:Operation name="GetFeature">
      <ows:Parameter name="outputFormat"><ows:AllowedValues>
        <ows:Value>application/gml+xml; version=3.2</ows:Value>
        <ows:Value>application/json; subtype=geojson; charset=utf-8</ows:Value>
        <ows:Value>text/csv</ows:Value>
      </ows:AllowedValues></ows:Parameter>
    </ows:Operation>
    <ows:Operation name="GetPropertyValue"/>
    <ows:Parameter name="version"><ows:AllowedValues>
      <ows:Value>2.0.0</ows:Value><ows:Value>1.1.0</ows:Value>
    </ows:AllowedValues></ows:Parameter>
  </ows:OperationsMetadata>
  <FeatureTypeList>
    <FeatureType>
      <Name>ms:ALEARG_REALISE</Name>
      <Title>Exposition au retrait-gonflement des argiles</Title>
      <Abstract>Exposition au retrait-gonflement des argiles</Abstract>
      <DefaultCRS>urn:ogc:def:crs:EPSG::4326</DefaultCRS>
      <OutputFormats>
        <Format>application/gml+xml; version=3.2</Format>
        <Format>application/json; subtype=geojson; charset=utf-8</Format>
      </OutputFormats>
    </FeatureType>
    <FeatureType>
      <Name>ms:SANS_GEOJSON</Name>
      <Title>Couche sans GeoJSON</Title>
      <OutputFormats><Format>application/gml+xml; version=3.2</Format></OutputFormats>
    </FeatureType>
  </FeatureTypeList>
</wfs:WFS_Capabilities>"""

DESCRIPTION = """<?xml version='1.0' encoding="UTF-8" ?>
<schema targetNamespace="http://mapserver.gis.umn.edu/mapserver" xmlns:ms="http://mapserver.gis.umn.edu/mapserver"
   xmlns="http://www.w3.org/2001/XMLSchema" xmlns:gml="http://www.opengis.net/gml/3.2">
  <element name="ALEARG_REALISE" type="ms:ALEARG_REALISEType" substitutionGroup="gml:AbstractFeature" />
  <complexType name="ALEARG_REALISEType"><complexContent><extension base="gml:AbstractFeatureType"><sequence>
    <element name="msGeometry" type="gml:GeometryPropertyType" minOccurs="0" maxOccurs="1"/>
    <element name="gid" minOccurs="0" type="string"/>
    <element name="id" minOccurs="0" type="string"/>
    <element name="insee_dep" minOccurs="0" type="string"/>
    <element name="geom_l93_2m" minOccurs="0" type="string"/>
    <element name="geom_l93_500k" minOccurs="0" type="string"/>
    <element name="surf_m2" minOccurs="0" type="string"/>
  </sequence></extension></complexContent></complexType>
</schema>"""

VALEURS = """<?xml version='1.0' encoding="UTF-8" ?>
<wfs:ValueCollection xmlns:ms="http://mapserver.gis.umn.edu/mapserver" xmlns:wfs="http://www.opengis.net/wfs/2.0"
   timeStamp="2026-11-20T09:32:07" numberMatched="1" numberReturned="1">
    <wfs:member>
        <ms:id>2</ms:id>
    </wfs:member>
</wfs:ValueCollection>"""

EXCEPTION = """<?xml version="1.0" encoding="UTF-8"?>
<ows:ExceptionReport xmlns:ows="http://www.opengis.net/ows/1.1" version="2.0.0">
  <ows:Exception exceptionCode="InvalidParameterValue">
    <ows:ExceptionText>msWFSGetFeature(): Invalid typename (ms:INCONNUE).</ows:ExceptionText>
  </ows:Exception>
</ows:ExceptionReport>"""


def test_capacites():
    print("--- lire_capacites ---")
    lues = pur.lire_capacites(CAPACITES)
    check("titre", "Géorisques", lues["titre"])
    check("GetPropertyValue annoncé", True, "GetPropertyValue" in lues["operations"])
    check("versions", ["1.1.0", "2.0.0"], lues["versions"])
    check("deux couches", ["ms:ALEARG_REALISE", "ms:SANS_GEOJSON"], [c["nom"] for c in lues["couches"]])
    argiles = lues["couches"][0]
    check("titre de couche", "Exposition au retrait-gonflement des argiles", argiles["titre"])
    check("format GeoJSON de la couche", "application/json; subtype=geojson; charset=utf-8", argiles["geojson"])
    check("couche sans GeoJSON", None, lues["couches"][1]["geojson"])


def test_format_geojson():
    print("--- format_geojson ---")
    check("subtype=geojson d'abord", "application/json; subtype=geojson",
          pur.format_geojson(["application/json", "application/json; subtype=geojson"]))
    check("application/json à défaut", "application/json", pur.format_geojson(["text/xml", "application/json"]))
    check("aucun", None, pur.format_geojson(["text/xml; subtype=gml/3.2.1"]))
    check("vide", None, pur.format_geojson(None))


def test_description():
    print("--- lire_description ---")
    decrite = pur.lire_description(DESCRIPTION)
    check("propriété géométrique", "msGeometry", decrite["geometrie"])
    check("attributs, dans l'ordre", ["gid", "id", "insee_dep", "geom_l93_2m", "geom_l93_500k", "surf_m2"],
          [a["nom"] for a in decrite["attributs"]])
    proposes = [a["nom"] for a in decrite["attributs"] if a["propose"]]
    check("les WKB en texte ne sont pas proposés", ["gid", "id", "insee_dep", "surf_m2"], proposes)
    check("type sans préfixe", "string", decrite["attributs"][0]["type"])


def test_valeurs():
    print("--- lire_valeurs ---")
    valeurs, trouvees, rendues = pur.lire_valeurs(VALEURS)
    check("la valeur sous le point", ["2"], valeurs)
    check("numberMatched", 1, trouvees)
    check("numberReturned", 1, rendues)
    vide = VALEURS.replace('numberMatched="1" numberReturned="1"', 'numberMatched="unknown" numberReturned="0"')
    vide = vide.replace("<wfs:member>\n        <ms:id>2</ms:id>\n    </wfs:member>", "")
    valeurs, trouvees, rendues = pur.lire_valeurs(vide)
    check("aucune valeur hors de la couche", [], valeurs)
    check("numberMatched inconnu", None, trouvees)


def test_erreurs_et_xml_refuse():
    print("--- exceptions OWS, XML refusé ---")
    try:
        pur.lire_valeurs(EXCEPTION)
        failures.append("ExceptionReport : ReponseWfsIllisible attendue")
    except pur.ReponseWfsIllisible as exc:
        check("le motif du service est rendu", True, "Invalid typename" in str(exc))
    bombe = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
    leve("DOCTYPE et entité refusés", pur.lire_capacites, bombe)
    leve("réponse vide", pur.lire_capacites, "")
    leve("XML cassé", pur.lire_capacites, "<wfs:WFS_Capabilities>")
    leve("GetPropertyValue attendu, capacités reçues", pur.lire_valeurs, CAPACITES)


def test_projections():
    print("--- EPSG:4326 ↔ EPSG:3857 ---")
    x, y = pur.vers_3857(0, 0)
    check_close("origine x", 0.0, x)
    check_close("origine y", 0.0, y)
    x, _ = pur.vers_3857(180, 0)
    check_close("antiméridien : x = R·π", pur.RAYON * math.pi, x, tol=1e-6)
    lon, lat = pur.vers_4326(*pur.vers_3857(2.2967, 48.9327))
    check_close("aller-retour longitude", 2.2967, lon, tol=1e-9)
    check_close("aller-retour latitude", 48.9327, lat, tol=1e-9)
    # Valeurs de référence du Mercator sphérique : 1° de longitude à l'équateur
    # vaut R·π/180 = 111 319,4908 m ; 45° de latitude, R·ln(tan 67,5°).
    x, _ = pur.vers_3857(1, 0)
    check_close("1° de longitude", 111319.49079327357, x, tol=1e-6)
    _, y = pur.vers_3857(0, 45)
    check_close("45° de latitude", pur.RAYON * math.log(math.tan(math.radians(67.5))), y, tol=1e-6)
    check_close("45° de latitude, valeur publiée", 5621521.486, y, tol=1e-3)


def test_bbox():
    print("--- bbox_autour, bbox_3857 ---")
    morceaux = pur.bbox_autour(0, 0, 1).split(",")
    check("carré de 2 m autour de l'origine", ["-1.00", "-1.00", "1.00", "1.00"], morceaux[:4])
    check("projection nommée en urn", pur.SRS_3857, ",".join(morceaux[4:]))
    x1, y1, x2, y2 = (float(v) for v in pur.bbox_3857(2.30, 48.93, 2.29, 48.92).split(",")[:4])
    check("bornes remises dans l'ordre", True, x1 < x2 and y1 < y2)


def test_reprojection_et_emprise():
    print("--- reprojeter_geometrie, emprise ---")
    x, y = pur.vers_3857(2.0, 48.0)
    carre = {"type": "Polygon", "coordinates": [[[x, y], [x + 100, y], [x + 100, y + 100], [x, y + 100], [x, y]]]}
    wgs = pur.reprojeter_geometrie(carre)
    check_close("premier sommet, longitude", 2.0, wgs["coordinates"][0][0][0], tol=1e-9)
    check_close("premier sommet, latitude", 48.0, wgs["coordinates"][0][0][1], tol=1e-9)
    check("type conservé", "Polygon", wgs["type"])
    xmin, ymin, xmax, ymax = pur.emprise(wgs)
    check("emprise ordonnée", True, xmin < xmax and ymin < ymax)
    check("emprise d'une géométrie vide", None, pur.emprise({"type": "Polygon", "coordinates": []}))
    check("géométrie absente", None, pur.reprojeter_geometrie(None))


def test_allegement():
    print("--- alleger_proprietes ---")
    proprietes = {"id": "2", "insee_dep": "93", "geom_l93_2m": "01030000206A08…"}
    check("seuls les attributs gardés", {"id": "2", "insee_dep": "93"},
          pur.alleger_proprietes(proprietes, {"id", "insee_dep", "surf_m2"}))
    check("propriétés absentes", {}, pur.alleger_proprietes(None, {"id"}))


if __name__ == "__main__":
    test_capacites()
    test_format_geojson()
    test_description()
    test_valeurs()
    test_erreurs_et_xml_refuse()
    test_projections()
    test_bbox()
    test_reprojection_et_emprise()
    test_allegement()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
