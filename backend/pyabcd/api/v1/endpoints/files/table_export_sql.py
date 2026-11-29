from django.http import HttpResponse
import io
import zipfile
import re
import logging
from rest_framework.decorators import api_view
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from ...Utils.autorized import autorization
from ...Database.BDD import database, get_table_list

logger = logging.getLogger(__name__)


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        properties={
            'table_name': openapi.Schema(
                type=openapi.TYPE_STRING,
                description=(
                    'Nom de la table à exporter. '
                    'Si absent, toutes les tables du schéma source sont exportées.'
                ),
            ),
            'migration_version': openapi.Schema(
                type=openapi.TYPE_STRING,
                description='Version Flyway (ex: "0042"). Ajoutée en commentaire d\'en-tête.',
            ),
            'migration_description': openapi.Schema(
                type=openapi.TYPE_STRING,
                description='Description lisible de la migration. Ajoutée en commentaire d\'en-tête.',
            ),
            'target_schema': openapi.Schema(
                type=openapi.TYPE_STRING,
                description=(
                    'Schéma à écrire dans le SQL généré. '
                    'Sans cette valeur, le schéma source (pyabcd) est conservé.'
                ),
            ),
            'target_table_name': openapi.Schema(
                type=openapi.TYPE_STRING,
                description=(
                    'Nom de table à écrire dans le SQL généré. '
                    'Ignoré si table_name est absent (export multi-tables). '
                    'Sans cette valeur, le nom de la table source est conservé.'
                ),
            ),
            'include_ddl': openapi.Schema(
                type=openapi.TYPE_BOOLEAN,
                description=(
                    'Si true, préfixe chaque table d\'un CREATE TABLE IF NOT EXISTS '
                    'généré par introspection. Utile pour produire un fichier '
                    'all_tables.sql complet (DDL + données).'
                ),
            ),
        }
    ),
    responses={
        200: openapi.Response(
            description='Fichier SQL Flyway généré',
            schema=openapi.Schema(type=openapi.TYPE_FILE),
        ),
        400: openapi.Response(description='Paramètres invalides ou table inexistante'),
        401: openapi.Response(description='Utilisateur non autorisé (admin requis)'),
        500: openapi.Response(description='Erreur lors de la génération du SQL'),
    },
    tags=['Fichiers'],
)
@api_view(['POST'])
def export_table_as_flyway_sql(request):
    """
    Exporte les données d'une ou plusieurs tables sous forme de migration Flyway SQL.

    - Sans table_name : exporte toutes les tables du schéma pyabcd dans un seul fichier.
    - Avec table_name : exporte uniquement la table demandée.
    - target_schema / target_table_name remplacent les noms écrits dans le SQL généré
      (sans modifier la source lue).
    Nécessite des droits administrateur.
    """
    if not getattr(request.user, 'is_authenticated', False):
        return HttpResponse("Accès refusé: utilisateur non authentifié", status=401)

    email = getattr(request.user, 'email', None)
    A = autorization(email)
    if not A.admin():
        return HttpResponse("Accès refusé: droits administrateur requis", status=401)

    table_name        = request.data.get('table_name')
    migration_version = request.data.get('migration_version')
    migration_desc    = request.data.get('migration_description')
    target_schema     = request.data.get('target_schema') or None
    target_table      = request.data.get('target_table_name') or None
    # Normalise include_ddl pour accepter bool ou string
    _include_ddl_raw = request.data.get('include_ddl', False)
    if isinstance(_include_ddl_raw, str):
        include_ddl = _include_ddl_raw.strip().lower() in ('1', 'true', 'yes', 'y')
    else:
        include_ddl = bool(_include_ddl_raw)

    try:
        if table_name:
            # ── Export d'une seule table ──────────────────────────────────────
            db = database(table_name)
            if not db.check().exist():
                return HttpResponse(
                    f"La table '{table_name}' n'existe pas dans le schéma pyabcd",
                    status=400,
                )

            sql_content = db.export().to_flyway(
                version=migration_version,
                description=migration_desc,
                schema_name=target_schema,
                table_name=target_table,
                include_ddl=include_ddl,
            )

            filename = _build_filename(
                migration_version,
                migration_desc or (target_table or table_name),
            )

        else:
            # ── Export de toutes les tables : créer un fichier SQL par table ──
            tables = get_table_list()
            if not tables:
                return HttpResponse(
                    "Aucune table trouvée dans le schéma pyabcd",
                    status=400,
                )

            # Préparer un zip en mémoire contenant un fichier SQL par table
            zip_buffer = io.BytesIO()
            with zipfile.ZipFile(zip_buffer, mode='w', compression=zipfile.ZIP_DEFLATED) as zf:
                for tname in sorted(tables):
                    db = database(tname)
                    block = db.export().to_flyway(
                        version=migration_version,
                        description=migration_desc,
                        schema_name=target_schema,
                        include_ddl=include_ddl,
                    )
                    file_name = _build_filename(
                        migration_version,
                        migration_desc or tname,
                    )
                    # Assurer un nom unique et sûr dans le zip
                    zf.writestr(file_name, block if isinstance(block, str) else str(block))

            zip_buffer.seek(0)
            response = HttpResponse(zip_buffer.getvalue(), content_type='application/zip')
            response['Content-Disposition'] = 'attachment; filename="flyway_migrations.zip"'
            return response

        response = HttpResponse(sql_content, content_type='application/sql; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    except Exception as e:
        logger.exception("Erreur lors de la génération du SQL")
        return HttpResponse(
            "Erreur lors de la génération du SQL",
            status=500,
        )


def _build_filename(version: str, description: str) -> str:
    """Construit le nom de fichier au format Flyway ou simple selon la présence de version.

    Sanitize le texte descriptif pour éviter les caractères dangereux et limiter la longueur.
    """
    desc = (description or "export").strip().lower()
    # Remplace les espaces et caractères non autorisés par des underscores
    safe_desc = re.sub(r'[^a-z0-9._-]', '_', desc.replace(' ', '_'))
    # Limiter la longueur raisonnablement
    if len(safe_desc) > 100:
        safe_desc = safe_desc[:100]
    if version:
        return f"V{version}__{safe_desc}.sql"
    return f"{safe_desc}.sql"
