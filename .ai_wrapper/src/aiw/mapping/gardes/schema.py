"""Garde n1 (to_do §2.2) : aucun schema MCP n'expose de structure libre.

« Aucun outil `map_*` n'expose de structure libre ; aucun nom de parametre ne
designe une geometrie, une coordonnee, une emprise litterale sans `origine`,
ni un code EPSG ; aucun type de parametre ne porte de geometrie brute ; et
aucun schema ne mentionne une sous-carte, une taille de decoupe, un seuil ni
un budget memoire. Le predicat descend dans `items` et dans `$defs`. »

Le lot diapositives (precedent cite par le to_do) a mesure que ce predicat,
mal ecrit, ne descendait pas d'un cran et laissait passer une structure
libre logee un niveau plus bas. `sous_schemas()` est donc la piece la plus
importante de ce module : c'est elle qui fait ou non « un cran plus bas ».

**Strategie de schema retenue** (synthese, question nouvelle du dossier G) :
union discriminee ciblee sur le catalogue d'operations ; dictionnaires
**contraints** (avec `properties` explicites) ailleurs. Ce module refuse donc
aussi bien la geometrie nommee que le dictionnaire non contraint
(`additionalProperties: true` sans `properties`) — le second est la porte par
laquelle passerait n'importe quelle des interdictions nommees plus haut,
d'un seul coup.
"""

from __future__ import annotations

from typing import Any

#: Noms de parametres qui laisseraient une geometrie, une coordonnee ou une
#: valeur de pixel entrer directement. La regle n1 du to_do §1.1 : « Aucun
#: outil n'accepte de geometrie, de coordonnee, de toponyme ni de valeur de
#: pixel [...] et ce n'est pas une consigne, la signature ne le permet pas. »
PARAMETRES_GEOMETRIE_INTERDITS = frozenset(
    {
        "geometrie",
        "geometry",
        "geom",
        "coordonnees",
        "coordinates",
        "coords",
        "wkt",
        "wkb",
        "geojson_brut",
        "polygon",
        "polygone",
        "linestring",
        "point_brut",
        "longitude",
        "latitude",
        "lon",
        "lat",
        "valeur_pixel",
        "pixel_value",
    }
)

#: Un code EPSG ne s'ecrit jamais de memoire (interdit n2/n4) : aucun
#: parametre ne peut le porter comme une simple chaine libre — il doit
#: transiter par une structure qui exige `origine` (voir
#: `PARAMETRES_SANS_ORIGINE_INTERDITS`, meme logique).
PARAMETRES_EPSG_NUS = frozenset({"epsg", "code_epsg", "crs_code"})

#: Le decoupage en sous-cartes est automatique et jamais expose (§4.1.1) : ni
#: outil, ni parametre, ni indication. Un schema qui nomme l'un de ces mots
#: rouvrirait la porte que l'interdit n3 ferme.
PARAMETRES_DECOUPAGE_INTERDITS = frozenset(
    {
        "sous_carte",
        "sous_cartes",
        "tuile",
        "tuiles",
        "tile",
        "tiles",
        "taille_tuile",
        "tile_size",
        "seuil_decoupage",
        "budget_memoire",
        "memory_budget",
        "chunk_size",
        "max_tuiles",
    }
)

PARAMETRES_INTERDITS = (
    PARAMETRES_GEOMETRIE_INTERDITS | PARAMETRES_EPSG_NUS | PARAMETRES_DECOUPAGE_INTERDITS
)

#: Un litteral d'emprise ne se saisit jamais sans dire d'ou il vient (interdit
#: n1, §1.2). Un parametre nomme ainsi doit etre un objet dont le schema
#: **exige** une propriete `origine` — jamais un tableau nu de nombres.
PARAMETRES_EMPRISE = frozenset({"extent", "emprise", "bbox", "bounding_box"})


def sous_schemas(noeud: Any) -> list[dict[str, Any]]:
    """Tous les sous-schemas d'un schema JSON, `$defs`, `items`, `oneOf` compris.

    Meme forme que le predicat equivalent de la famille PowerPoint
    (`test_powerpoint_gardes.py:_sous_schemas`) : un parcours qui ne
    descendrait pas dans ces trois cles laisserait une structure libre logee
    un cran plus bas passer inapercue — la mesure exacte que le lot
    diapositives a manquee.
    """
    trouves: list[dict[str, Any]] = []
    if isinstance(noeud, dict):
        trouves.append(noeud)
        for valeur in noeud.values():
            trouves.extend(sous_schemas(valeur))
    elif isinstance(noeud, list):
        for element in noeud:
            trouves.extend(sous_schemas(element))
    return trouves


def _proprietes(schema: dict[str, Any]) -> dict[str, Any]:
    return dict(schema.get("properties") or {})


def _exige(schema: dict[str, Any], nom_propriete: str) -> bool:
    """Vrai si `schema` rend `nom_propriete` obligatoire (`required`)."""
    return nom_propriete in (schema.get("required") or [])


def _branches_de_premier_niveau(schema: dict[str, Any]) -> list[dict[str, Any]]:
    """Le schema lui-meme, ou chacune de ses branches `oneOf`/`anyOf` -- sans
    descendre dans `properties`, `items` ni `$defs` : c'est le contraire de
    `sous_schemas()`, delibrement, pour ne juger que la forme du parametre
    entier plutot que celle de ses champs internes."""
    branches = schema.get("oneOf") or schema.get("anyOf")
    if branches:
        return [b for b in branches if isinstance(b, dict)]
    return [schema]


def verifier_schema_outil(nom_outil: str, schema: dict[str, Any]) -> list[str]:
    """Verifie un schema JSON d'outil MCP contre les quatre interdits du to_do.

    Rend la liste des manquements trouves, vide si le schema est propre.
    N'appelle rien, ne leve rien : c'est a l'appelant (le test) de decider
    quoi faire d'une liste non vide.
    """
    manquements: list[str] = []
    for sous in sous_schemas(schema):
        proprietes = _proprietes(sous)
        for nom_parametre in proprietes:
            bas = nom_parametre.strip().lower()
            if bas in PARAMETRES_INTERDITS:
                manquements.append(f"{nom_outil}.{nom_parametre} : nom de parametre interdit")
        for nom_parametre in proprietes:
            bas = nom_parametre.strip().lower()
            if bas not in PARAMETRES_EMPRISE:
                continue
            valeur_schema = proprietes[nom_parametre]
            # Doit etre un objet qui exige `origine` (droit chemin :
            # {"from_layer": ...} / {"from_feature": ...} / {"literal": [...],
            # "origine": "utilisateur"}) -- jamais un tableau nu de nombres.
            # Seules les branches de premier niveau comptent (le schema
            # lui-meme, ou chaque terme d'un oneOf/anyOf) : descendre dans
            # les sous-proprietes d'un objet deja conforme (ex. la propriete
            # `literal` d'un objet qui exige par ailleurs `origine`) ferait
            # confondre un champ interne avec la forme du parametre entier.
            for branche in _branches_de_premier_niveau(valeur_schema):
                if branche.get("type") == "array":
                    manquements.append(
                        f"{nom_outil}.{nom_parametre} : emprise en tableau nu, sans origine "
                        "declarable"
                    )
                elif branche.get("type") == "object" and not _exige(branche, "origine"):
                    manquements.append(
                        f"{nom_outil}.{nom_parametre} : objet d'emprise sans `origine` "
                        "obligatoire"
                    )
        if sous.get("additionalProperties") is True:
            manquements.append(f"{nom_outil} : additionalProperties=true (dictionnaire libre)")
        if sous.get("type") == "object":
            contraint = any(
                cle in sous for cle in ("properties", "oneOf", "anyOf", "allOf", "$ref")
            )
            if not contraint:
                manquements.append(f"{nom_outil} : objet sans schema (ni properties, ni union)")
    return manquements
