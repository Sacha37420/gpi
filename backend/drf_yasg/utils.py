"""Shim de `drf_yasg.utils` — voir `drf_yasg/__init__.py`.

Traduit les appels `@swagger_auto_schema(method=..., manual_parameters=...,
request_body=..., responses=..., tags=..., operation_description=...)` du
code pyabcd vers l'équivalent réel `drf_spectacular.utils.extend_schema`, de
sorte que Swagger continue d'afficher les paramètres et réponses documentés
à l'origine avec drf-yasg (retiré des dépendances, incompatible Django 6).

Correspondance (cf. docs drf-spectacular "Migrating from drf-yasg") :
- `manual_parameters` (IN_QUERY/IN_PATH/IN_HEADER) -> `parameters=[OpenApiParameter(...)]`
- `manual_parameters` (IN_FORM) + `request_body`    -> `request=<inline_serializer>`
- `responses`                                       -> `responses={code: OpenApiResponse(...)}`
- `method='post'`                                   -> `methods=['POST']`
- `tags`, `operation_description`, `operation_summary` -> `tags`, `description`, `summary`

Toute traduction qui échoue (cas non prévu) retombe sur un no-op pour CETTE
vue uniquement — la génération du schéma pour le reste de l'API ne doit
jamais être bloquée par un cas particulier.
"""

import logging
import uuid

from . import openapi as _yasg_openapi

logger = logging.getLogger(__name__)

try:
    from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiResponse, inline_serializer
    from drf_spectacular.types import OpenApiTypes
    from rest_framework import serializers as _drf_serializers
    _SPECTACULAR_AVAILABLE = True
except ImportError:
    _SPECTACULAR_AVAILABLE = False

if _SPECTACULAR_AVAILABLE:
    _FIELD_MAP = {
        _yasg_openapi.TYPE_STRING: _drf_serializers.CharField,
        _yasg_openapi.TYPE_INTEGER: _drf_serializers.IntegerField,
        _yasg_openapi.TYPE_NUMBER: _drf_serializers.FloatField,
        _yasg_openapi.TYPE_BOOLEAN: _drf_serializers.BooleanField,
        _yasg_openapi.TYPE_FILE: _drf_serializers.FileField,
    }
    _PARAM_TYPE_MAP = {
        _yasg_openapi.TYPE_STRING: str,
        _yasg_openapi.TYPE_INTEGER: int,
        _yasg_openapi.TYPE_NUMBER: float,
        _yasg_openapi.TYPE_BOOLEAN: bool,
        _yasg_openapi.TYPE_ARRAY: str,
        _yasg_openapi.TYPE_FILE: OpenApiTypes.BINARY,
    }
    _LOCATION_MAP = {
        _yasg_openapi.IN_QUERY: 'query',
        _yasg_openapi.IN_PATH: 'path',
        _yasg_openapi.IN_HEADER: 'header',
    }


def _unique_name(prefix):
    """Nom de classe de secours pour les serializers générés à la volée
    (inline_serializer exige un nom, non fourni par l'API drf_yasg d'origine)."""
    safe_prefix = ''.join(c for c in str(prefix) if c.isalnum()) or 'Inline'
    return f"{safe_prefix.capitalize()}{uuid.uuid4().hex[:8]}"


def _field_from_schema(schema, required=True, name_hint='Inline'):
    """Convertit récursivement un `openapi.Schema`/`openapi.Items` capturé en
    champ DRF (utilisé pour construire les serializers de request/response à
    la volée via `inline_serializer`)."""
    if schema is None:
        return _drf_serializers.JSONField(required=required)
    t = getattr(schema, 'type', None)
    description = getattr(schema, 'description', None) or ''
    nullable = getattr(schema, 'nullable', False)

    if t == _yasg_openapi.TYPE_OBJECT:
        properties = getattr(schema, 'properties', None) or {}
        additional_properties = getattr(schema, 'additional_properties', None)
        if properties:
            req_list = getattr(schema, 'required', None) or []
            fields = {
                key: _field_from_schema(sub, required=(key in req_list), name_hint=key)
                for key, sub in properties.items()
            }
            return inline_serializer(_unique_name(name_hint), fields=fields, required=required)
        if additional_properties is not None:
            # Dictionnaire dynamique clé -> schéma (ex: {"paramName": "value", ...}).
            child = _field_from_schema(additional_properties, required=True, name_hint=name_hint + 'Value')
            return _drf_serializers.DictField(child=child, required=required, help_text=description, allow_null=nullable)
        return _drf_serializers.JSONField(required=required, help_text=description, allow_null=nullable)

    if t == _yasg_openapi.TYPE_ARRAY:
        items = getattr(schema, 'items', None)
        child = _field_from_schema(items, required=True, name_hint=name_hint + 'Item') if items else _drf_serializers.CharField()
        return _drf_serializers.ListField(child=child, required=required, help_text=description, allow_null=nullable)

    field_cls = _FIELD_MAP.get(t, _drf_serializers.CharField)
    kwargs = {'required': required, 'help_text': description}
    if nullable:
        kwargs['allow_null'] = True
    try:
        return field_cls(**kwargs)
    except TypeError:
        # Certains champs (ex: FileField) n'acceptent pas allow_null.
        kwargs.pop('allow_null', None)
        return field_cls(**kwargs)


def _build_parameters_and_request(manual_parameters, request_body):
    """Sépare les `manual_parameters` drf_yasg en paramètres d'URL réels
    (query/path/header) d'un côté, et champs de formulaire de l'autre — ces
    derniers, ainsi qu'un éventuel `request_body` JSON, deviennent le corps
    de requête (`request=`) via un serializer construit à la volée."""
    parameters = []
    form_fields = {}
    for p in (manual_parameters or []):
        loc = _LOCATION_MAP.get(p.in_)
        if loc:
            parameters.append(OpenApiParameter(
                name=p.name,
                type=_PARAM_TYPE_MAP.get(p.type, str),
                location=loc,
                description=p.description or '',
                required=bool(p.required),
            ))
        else:
            # IN_FORM (ou emplacement non reconnu) : fait partie du corps de requête.
            form_fields[p.name] = _field_from_schema(
                _yasg_openapi.Schema(type=p.type, description=p.description),
                required=bool(p.required),
                name_hint=p.name,
            )

    request = None
    if form_fields:
        request = inline_serializer(_unique_name('Request'), fields=form_fields)
    elif request_body is not None:
        request = _field_from_schema(request_body, required=True, name_hint='Request')

    return parameters, request


def _build_responses(responses):
    if not responses:
        return None
    out = {}
    for status_code, resp in responses.items():
        if isinstance(resp, _yasg_openapi.Response):
            schema = resp.schema
            description = resp.description or ''
            if schema is not None:
                body = _field_from_schema(schema, required=True, name_hint=f'Response{status_code}')
                out[status_code] = OpenApiResponse(response=body, description=description)
            elif getattr(resp, 'content', None):
                # Réponse binaire (CSV/XLSX...) sans schéma JSON structuré.
                out[status_code] = OpenApiResponse(response=OpenApiTypes.BINARY, description=description)
            else:
                out[status_code] = OpenApiResponse(description=description)
        else:
            # Déjà une classe/instance de serializer ou un type brut : on transmet tel quel.
            out[status_code] = resp
    return out


def swagger_auto_schema(*dargs, **dkwargs):
    """Décorateur compatible `drf_yasg.utils.swagger_auto_schema`.

    Supporte les deux usages :
    - `@swagger_auto_schema(method='post', manual_parameters=[...], responses={...}, tags=[...])`
      (usage réel dans le code pyabcd) → traduit vers `extend_schema(...)` ;
    - `@swagger_auto_schema` sans parenthèses → renvoie la vue inchangée.
    """
    # Usage sans parenthèses : @swagger_auto_schema
    if len(dargs) == 1 and callable(dargs[0]) and not dkwargs:
        return dargs[0]

    if not _SPECTACULAR_AVAILABLE:
        def _identity(view):
            return view
        return _identity

    method = dkwargs.get('method')
    manual_parameters = dkwargs.get('manual_parameters')
    request_body = dkwargs.get('request_body')
    responses = dkwargs.get('responses')
    tags = dkwargs.get('tags')
    description = dkwargs.get('operation_description')
    summary = dkwargs.get('operation_summary')

    try:
        parameters, request = _build_parameters_and_request(manual_parameters, request_body)
        built_responses = _build_responses(responses)

        extend_kwargs = {}
        if method:
            extend_kwargs['methods'] = [method.upper()]
        if parameters:
            extend_kwargs['parameters'] = parameters
        if request is not None:
            extend_kwargs['request'] = request
        if built_responses:
            extend_kwargs['responses'] = built_responses
        if tags:
            extend_kwargs['tags'] = tags
        if description:
            extend_kwargs['description'] = description
        if summary:
            extend_kwargs['summary'] = summary

        return extend_schema(**extend_kwargs)
    except Exception:
        logger.warning(
            "drf_yasg shim: échec de traduction vers extend_schema() pour une vue "
            "(paramètres/réponses omis dans Swagger pour celle-ci uniquement).",
            exc_info=True,
        )

        def _identity(view):
            return view
        return _identity
