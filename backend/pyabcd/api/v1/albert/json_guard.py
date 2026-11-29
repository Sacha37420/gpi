"""
Validateur JSON Schema minimal, sans dépendance.

**Pourquoi ne pas faire confiance à `strict`.** Albert accepte
`response_format={"type": "json_schema", "json_schema": {...}}`, et son schéma
OpenAPI décrit le drapeau `strict` avec pour valeur par défaut `false`. La
contrainte est appliquée par le moteur d'inférence placé derrière le routeur,
pas par Albert lui-même : selon le modèle servi, elle peut être stricte,
approximative, ou ignorée. Valider ici est donc la seule garantie qui ne
dépende pas du modèle du jour.

**Pourquoi pas la bibliothèque `jsonschema`.** Elle n'est pas déclarée dans
`backend/requirements.txt` (elle n'arrive que par transitivité de
drf-spectacular, ce qui peut cesser à toute mise à jour). Le sous-ensemble
réellement utilisé par nos schémas tient en une centaine de lignes ; ajouter
une dépendance pour cela coûterait plus que de l'écrire.

Mots-clés reconnus : `type` (y compris une liste de types), `properties`,
`required`, `additionalProperties: false`, `items`, `enum`, `const`,
`minimum`, `maximum`, `minLength`, `maxLength`, `minItems`, `maxItems`,
`anyOf`, `oneOf`. Tout autre mot-clé est **ignoré** : ce validateur refuse ce
qu'il sait refuser, il ne prétend pas être complet. Un schéma qui aurait
besoin de plus doit être vérifié par du code métier, pas par un schéma plus
subtil que son validateur.
"""

#: Types JSON Schema -> types Python acceptés. `bool` est retiré de `integer`
#: et `number` : en Python `True` est un `int`, et laisser passer `True` pour
#: une surface ou une année produirait un 1 silencieux en base.
_TYPES = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "boolean": (bool,),
    "null": (type(None),),
}


def _type_matches(value, type_name):
    if type_name in ("integer", "number"):
        if isinstance(value, bool):
            return False
        if type_name == "integer":
            return isinstance(value, int)
        return isinstance(value, (int, float))
    expected = _TYPES.get(type_name)
    if expected is None:
        # Type inconnu : on ne refuse pas sur une méconnaissance du validateur.
        return True
    return isinstance(value, expected)


def validate(data, schema, path="$"):
    """Renvoie la liste des violations de `data` face à `schema`.

    Liste vide = conforme. Chaque violation est une chaîne lisible préfixée du
    chemin JSON du fautif (`$.valeurs.Commune`), pour qu'un message d'erreur
    dise *où* le modèle s'est écarté et pas seulement qu'il s'est écarté.
    """
    violations = []

    if not isinstance(schema, dict):
        return violations

    # --- anyOf / oneOf : conforme dès qu'une branche l'est.
    for keyword in ("anyOf", "oneOf"):
        branches = schema.get(keyword)
        if isinstance(branches, list) and branches:
            if any(not validate(data, branch, path) for branch in branches):
                # Une branche accepte : les autres mots-clés du même niveau
                # restent à vérifier, mais la combinaison est satisfaite.
                break
            violations.append(f"{path} : ne correspond à aucune branche {keyword}")
            return violations

    # --- type
    declared = schema.get("type")
    if declared is not None:
        names = declared if isinstance(declared, list) else [declared]
        if not any(_type_matches(data, name) for name in names):
            violations.append(
                f"{path} : type attendu {'|'.join(names)}, reçu {type(data).__name__}"
            )
            # Inutile d'inspecter le contenu d'une valeur du mauvais type.
            return violations

    # --- const / enum
    if "const" in schema and data != schema["const"]:
        violations.append(f"{path} : valeur attendue {schema['const']!r}, reçue {data!r}")
    if "enum" in schema and isinstance(schema["enum"], list):
        if data not in schema["enum"]:
            apercu = ", ".join(repr(v) for v in schema["enum"][:8])
            suite = ", ..." if len(schema["enum"]) > 8 else ""
            violations.append(f"{path} : {data!r} hors de la liste fermée [{apercu}{suite}]")

    # --- bornes numériques
    if isinstance(data, (int, float)) and not isinstance(data, bool):
        if "minimum" in schema and data < schema["minimum"]:
            violations.append(f"{path} : {data} < minimum {schema['minimum']}")
        if "maximum" in schema and data > schema["maximum"]:
            violations.append(f"{path} : {data} > maximum {schema['maximum']}")

    # --- bornes de chaîne
    if isinstance(data, str):
        if "minLength" in schema and len(data) < schema["minLength"]:
            violations.append(f"{path} : chaîne plus courte que {schema['minLength']}")
        if "maxLength" in schema and len(data) > schema["maxLength"]:
            violations.append(f"{path} : chaîne plus longue que {schema['maxLength']}")

    # --- objets
    if isinstance(data, dict):
        properties = schema.get("properties") or {}
        for name in schema.get("required") or []:
            if name not in data:
                violations.append(f"{path} : propriété requise « {name} » absente")
        if schema.get("additionalProperties") is False and properties:
            for name in data:
                if name not in properties:
                    violations.append(f"{path} : propriété « {name} » non prévue au schéma")
        for name, sous_schema in properties.items():
            if name in data:
                violations += validate(data[name], sous_schema, f"{path}.{name}")

    # --- tableaux
    if isinstance(data, list):
        if "minItems" in schema and len(data) < schema["minItems"]:
            violations.append(f"{path} : {len(data)} élément(s) < minItems {schema['minItems']}")
        if "maxItems" in schema and len(data) > schema["maxItems"]:
            violations.append(f"{path} : {len(data)} élément(s) > maxItems {schema['maxItems']}")
        items = schema.get("items")
        if isinstance(items, dict):
            for index, element in enumerate(data):
                violations += validate(element, items, f"{path}[{index}]")

    return violations
