"""Shim de `drf_yasg.openapi` — voir `drf_yasg/__init__.py`.

Contrairement à la première version de ce shim (qui rendait ces classes
purement décoratives), `Schema`/`Parameter`/`Response`/`Items` retiennent ici
les champs réellement utilisés par le code pyabcd (`type`, `properties`,
`items`, `description`, `required`, `nullable`, `additional_properties`,
`in_`, `content`...). `utils.swagger_auto_schema` s'appuie dessus pour
reconstruire un `@extend_schema` (drf-spectacular) équivalent — c'est ce qui
permet à Swagger d'afficher à nouveau les paramètres et réponses.
"""


class Items:
    def __init__(self, type=None, format=None, enum=None, properties=None, items=None, **kwargs):
        self.type = type
        self.format = format
        self.enum = enum
        self.properties = properties
        self.items = items


class Schema:
    def __init__(self, type=None, description=None, properties=None, items=None,
                 required=None, enum=None, format=None, default=None,
                 nullable=False, additional_properties=None, **kwargs):
        self.type = type
        self.description = description
        self.properties = properties or {}
        self.items = items
        self.required = required or []
        self.enum = enum
        self.format = format
        self.default = default
        self.nullable = nullable
        self.additional_properties = additional_properties


class Parameter:
    def __init__(self, name=None, in_=None, description=None, type=None, required=False, **kwargs):
        self.name = name
        self.in_ = in_
        self.description = description
        self.type = type
        self.required = required


class Response:
    def __init__(self, description='', schema=None, content=None, **kwargs):
        self.description = description
        self.schema = schema
        self.content = content


class AutoSchema:
    """Non traduit : aucun usage dans le code pyabcd (cf. audit AST)."""
    pass


# --- Types OpenAPI ---
TYPE_STRING = "string"
TYPE_OBJECT = "object"
TYPE_INTEGER = "integer"
TYPE_NUMBER = "number"
TYPE_BOOLEAN = "boolean"
TYPE_ARRAY = "array"
TYPE_FILE = "file"

# --- Emplacements de paramètres ---
IN_QUERY = "query"
IN_FORM = "formData"
IN_PATH = "path"
IN_HEADER = "header"
IN_BODY = "body"

# --- Formats courants (défensif) ---
FORMAT_DATE = "date"
FORMAT_DATETIME = "date-time"
FORMAT_UUID = "uuid"
FORMAT_EMAIL = "email"
FORMAT_BINARY = "binary"
FORMAT_INT64 = "int64"
FORMAT_FLOAT = "float"


def __getattr__(name):
    """Renvoie une valeur permissive pour tout symbole non défini explicitement
    (aucun usage actuel dans pyabcd au-delà de ce qui précède, cf. audit AST)."""
    if name.startswith("TYPE_") or name.startswith("IN_") or name.startswith("FORMAT_"):
        return name.lower().split("_", 1)[-1]

    class _Permissive:
        def __init__(self, *args, **kwargs):
            pass

        def __call__(self, *args, **kwargs):
            return self

    return _Permissive()
