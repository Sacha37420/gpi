from typing import TYPE_CHECKING
import csv
import json
import io
from datetime import date, datetime
from decimal import Decimal

if TYPE_CHECKING:
    from .BDD import database


class BDDExport:
    """
    Export d'une table vers CSV, JSON ou migration Flyway SQL.

    Utilisé via database(...).export().<methode>()

    Exemples :
        db = database("ma_table")
        csv_str  = db.export().to_csv()
        json_str = db.export().to_json()
        sql_str  = db.export().to_flyway(version="0042", description="seed_ma_table")

        # ou directement vers un fichier
        db.export().to_csv(filepath="/tmp/export.csv")
        db.export().to_flyway(filepath="/tmp/V0042__seed_ma_table.sql")
    """

    def __init__(self, table: 'database'):
        self.table = table

    # ── Helpers internes ──────────────────────────────────────────────────────

    def _get_column_info(self) -> list:
        """Retourne [(column_name, data_type), …] dans l'ordre ordinal."""
        return self.table.executeall(
            """
            SELECT column_name, data_type
            FROM information_schema.columns
            WHERE table_name = %s AND table_schema = %s
            ORDER BY ordinal_position
            """,
            [self.table.table_name, self.table.table_scheme],
        )

    def _get_full_column_info(self) -> list:
        """
        Retourne la définition complète de chaque colonne pour générer un CREATE TABLE.
        Résultat : [(column_name, data_type, character_max, numeric_precision,
                     numeric_scale, is_nullable, column_default), …]
        """
        return self.table.executeall(
            """
            SELECT
                column_name,
                data_type,
                character_maximum_length,
                numeric_precision,
                numeric_scale,
                is_nullable,
                column_default
            FROM information_schema.columns
            WHERE table_name = %s AND table_schema = %s
            ORDER BY ordinal_position
            """,
            [self.table.table_name, self.table.table_scheme],
        )

    def _get_primary_key_columns(self) -> list:
        """Retourne la liste des colonnes composant la clé primaire."""
        rows = self.table.executeall(
            """
            SELECT kcu.column_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
                ON tc.constraint_name = kcu.constraint_name
               AND tc.table_schema    = kcu.table_schema
            WHERE tc.constraint_type = 'PRIMARY KEY'
              AND tc.table_name   = %s
              AND tc.table_schema = %s
            ORDER BY kcu.ordinal_position
            """,
            [self.table.table_name, self.table.table_scheme],
        )
        return [r[0] for r in rows]

    def _get_unique_constraints(self) -> list:
        """
        Retourne les contraintes UNIQUE sous la forme
        [(constraint_name, [col1, col2, …]), …].
        """
        rows = self.table.executeall(
            """
            SELECT tc.constraint_name, kcu.column_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
                ON tc.constraint_name = kcu.constraint_name
               AND tc.table_schema    = kcu.table_schema
            WHERE tc.constraint_type = 'UNIQUE'
              AND tc.table_name   = %s
              AND tc.table_schema = %s
            ORDER BY tc.constraint_name, kcu.ordinal_position
            """,
            [self.table.table_name, self.table.table_scheme],
        )
        constraints: dict = {}
        for name, col in rows:
            constraints.setdefault(name, []).append(col)
        return list(constraints.items())

    @staticmethod
    def _pg_column_type(data_type: str, char_max, num_prec, num_scale) -> str:
        """
        Reconstruit le type PostgreSQL lisible depuis les colonnes
        information_schema (ex: 'character varying(255)', 'numeric(10,2)').
        """
        t = data_type.lower()
        if t in ("character varying", "varchar"):
            return f"character varying({char_max})" if char_max else "character varying"
        if t == "character":
            return f"character({char_max})" if char_max else "character"
        if t in ("numeric", "decimal"):
            if num_prec and num_scale is not None:
                return f"numeric({num_prec},{num_scale})"
            if num_prec:
                return f"numeric({num_prec})"
            return "numeric"
        # integer / bigint / smallint / text / boolean / uuid / jsonb / …
        return data_type

    def to_create_table(self, schema_name: str = None, table_name: str = None) -> str:
        """
        Génère un `CREATE TABLE IF NOT EXISTS` pour la table, à partir de
        l'introspection information_schema.

        Inclut :
          - colonnes avec leur type PostgreSQL, contrainte NOT NULL et DEFAULT
          - clé primaire (PRIMARY KEY)
          - contraintes UNIQUE

        schema_name : schéma à écrire dans le DDL (remplace le schéma source si fourni).
        table_name  : nom de table à écrire dans le DDL (remplace le nom source si fourni).

        Retourne la chaîne SQL DDL.
        """
        schema = schema_name if schema_name is not None else self.table.table_scheme
        table  = table_name  if table_name  is not None else self.table.table_name

        columns    = self._get_full_column_info()
        pk_cols    = self._get_primary_key_columns()
        uniq_const = self._get_unique_constraints()

        col_defs = []
        for col_name, data_type, char_max, num_prec, num_scale, is_nullable, col_default in columns:
            pg_type = self._pg_column_type(data_type, char_max, num_prec, num_scale)

            # Les colonnes SERIAL / BIGSERIAL ont un default nextval(…) : on
            # remplace le type + default pour un DDL propre.
            if col_default and "nextval(" in str(col_default):
                if "bigint" in data_type.lower():
                    pg_type = "bigserial"
                else:
                    pg_type = "serial"
                col_default = None  # déjà implicite dans serial

            parts = [f"    {col_name} {pg_type}"]
            if is_nullable == "NO" and col_default is None:
                parts.append("NOT NULL")
            elif is_nullable == "NO" and col_default is not None:
                parts.append(f"DEFAULT {col_default} NOT NULL")
            elif col_default is not None:
                parts.append(f"DEFAULT {col_default}")

            col_defs.append(" ".join(parts))

        if pk_cols:
            col_defs.append(f"    PRIMARY KEY ({', '.join(pk_cols)})")

        for const_name, cols in uniq_const:
            col_defs.append(
                f"    CONSTRAINT {const_name} UNIQUE ({', '.join(cols)})"
            )

        body = ",\n".join(col_defs)
        return f"CREATE TABLE IF NOT EXISTS {schema}.{table} (\n{body}\n);"

    def _get_all_data(self) -> tuple:
        """
        Retourne (col_info, rows).
        col_info = [(column_name, data_type), …]
        rows     = liste de tuples (une par ligne), triées par id si disponible.
        """
        col_info = self._get_column_info()
        if not col_info:
            return [], []
        columns = [c[0] for c in col_info]
        order = "id" if "id" in columns else columns[0]
        rows = self.table.executeall(
            f"SELECT {', '.join(columns)} "
            f"FROM {self.table.table_scheme}.{self.table.table_name} "
            f"ORDER BY {order}"
        )
        return col_info, rows

    @staticmethod
    def _serialize_json(value):
        """Convertit les types non nativement JSON-sérialisables."""
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if isinstance(value, Decimal):
            return float(value)
        return value

    @staticmethod
    def _sql_literal(value, pg_type: str) -> str:
        """
        Convertit une valeur Python en littéral SQL PostgreSQL sécurisé.

        Traite :
          - NULL
          - BOOLEAN          → TRUE / FALSE
          - Numériques       → valeur brute (entier ou flottant)
          - DATE / TIMESTAMP → chaîne ISO entre apostrophes
          - UUID             → chaîne entre apostrophes
          - JSON / JSONB     → chaîne JSON entre apostrophes
          - BYTEA            → notation \\x<hex>
          - TEXT / VARCHAR   → apostrophes doublées, octets nuls supprimés,
                               notation E'' si présence de backslash
        """
        if value is None:
            return "NULL"

        t = pg_type.lower()

        # ── BOOLEAN ──────────────────────────────────────────────────────────
        if "bool" in t:
            return "TRUE" if value else "FALSE"

        # ── NUMÉRIQUES ───────────────────────────────────────────────────────
        if any(
            k in t
            for k in (
                "integer", "bigint", "smallint",
                "numeric", "decimal",
                "real", "double", "float",
                "serial",
            )
        ):
            # bool est sous-classe de int en Python : le gérer en premier
            if isinstance(value, bool):
                return "1" if value else "0"
            if isinstance(value, int):
                return str(value)
            if isinstance(value, float):
                # NaN et infini ne sont pas représentables en SQL standard
                if value != value or abs(value) == float("inf"):
                    return "NULL"
                return repr(value)
            if isinstance(value, Decimal):
                return str(value)
            # Tentative de conversion depuis une chaîne
            cleaned = str(value).strip().replace(",", ".")
            try:
                int(cleaned)
                return cleaned
            except ValueError:
                pass
            try:
                float(cleaned)
                return cleaned
            except ValueError:
                pass
            return "NULL"

        # ── DATE / HEURE ─────────────────────────────────────────────────────
        if any(k in t for k in ("timestamp", "date", "time", "interval")):
            s = str(value).replace("'", "''")
            return f"'{s}'"

        # ── UUID ─────────────────────────────────────────────────────────────
        if "uuid" in t:
            s = str(value).replace("'", "''")
            return f"'{s}'"

        # ── JSON / JSONB ─────────────────────────────────────────────────────
        if "json" in t:
            if not isinstance(value, str):
                raw = json.dumps(value, ensure_ascii=False, default=str)
            else:
                raw = value
            raw = raw.replace("\x00", "").replace("'", "''")
            if "\\" in raw:
                raw = raw.replace("\\", "\\\\")
                return f"E'{raw}'"
            return f"'{raw}'"

        # ── BYTEA ─────────────────────────────────────────────────────────────
        if "bytea" in t:
            if isinstance(value, (bytes, memoryview)):
                return f"'\\x{bytes(value).hex()}'"
            return "NULL"

        # ── TEXTE (TEXT, CHARACTER VARYING, CHAR, …) ─────────────────────────
        s = str(value)
        # 1. Supprimer les octets nuls (PostgreSQL les rejette dans les string literals)
        s = s.replace("\x00", "")
        # 2. Doubler les apostrophes
        s = s.replace("'", "''")
        # 3. Si backslash présent → notation E'' pour compatibilité maximale
        #    (couvre les serveurs avec standard_conforming_strings=off)
        if "\\" in s:
            s = s.replace("\\", "\\\\")
            return f"E'{s}'"
        return f"'{s}'"

    # ── Exports publics ───────────────────────────────────────────────────────

    def to_csv(self, filepath: str = None) -> str:
        """
        Exporte la table en CSV encodé UTF-8 avec BOM (compatible Excel).

        Conformité RFC 4180 assurée par csv.writer (dialect 'excel') :
          - valeurs contenant virgules, guillemets ou sauts de ligne
            sont automatiquement entourées de guillemets doubles et échappées.
          - NULL → cellule vide.

        filepath : chemin de destination (optionnel).
                   Si None, retourne la chaîne CSV sans écrire de fichier.

        Retourne toujours la chaîne CSV produite.
        """
        if not self.table.check().exist():
            raise Exception(f"La table '{self.table.table_name}' n'existe pas")

        col_info, rows = self._get_all_data()
        if not col_info:
            raise Exception(
                f"La table '{self.table.table_name}' ne contient aucune colonne"
            )

        columns = [c[0] for c in col_info]
        output = io.StringIO()
        writer = csv.writer(output, dialect="excel", quoting=csv.QUOTE_MINIMAL)
        writer.writerow(columns)
        for row in rows:
            # None → '' pour que les cellules NULL restent vides dans Excel
            writer.writerow(["" if v is None else v for v in row])

        csv_content = output.getvalue()

        if filepath:
            # newline='' obligatoire avec csv.writer pour ne pas doubler les \r\n
            with open(filepath, "w", encoding="utf-8-sig", newline="") as f:
                f.write(csv_content)

        return csv_content

    def to_json(self, filepath: str = None, indent: int = 2) -> str:
        """
        Exporte la table en JSON (liste de dicts), encodé UTF-8.

        Sérialisations automatiques :
          - datetime / date → ISO 8601 (ex : "2024-03-15T10:30:00")
          - Decimal         → float
          - Tout autre type non-sérialisable → str() de secours

        filepath : chemin de destination (optionnel). Si None, retourne la chaîne JSON.
        indent   : indentation JSON (2 par défaut).

        Retourne toujours la chaîne JSON produite.
        """
        if not self.table.check().exist():
            raise Exception(f"La table '{self.table.table_name}' n'existe pas")

        col_info, rows = self._get_all_data()
        if not col_info:
            raise Exception(
                f"La table '{self.table.table_name}' ne contient aucune colonne"
            )

        columns = [c[0] for c in col_info]
        data = [
            {col: self._serialize_json(val) for col, val in zip(columns, row)}
            for row in rows
        ]

        json_content = json.dumps(
            data, ensure_ascii=False, indent=indent, default=str
        )

        if filepath:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(json_content)

        return json_content

    def to_flyway(
        self,
        filepath: str = None,
        version: str = None,
        description: str = None,
        batch_size: int = 500,
        schema_name: str = None,
        table_name: str = None,
        include_ddl: bool = False,
    ) -> str:
        """
        Génère une migration Flyway SQL pour toute la table.

        Caractéristiques :
          - Respecte les types PostgreSQL : BOOLEAN, entiers, flottants, TEXT,
            TIMESTAMP, UUID, JSON/JSONB, BYTEA.
          - Échappe : apostrophes (doublées), backslashes (notation E''),
            octets nuls (supprimés), NaN/Infinité (→ NULL).
          - INSERTs regroupés par batch_size lignes pour éviter les requêtes trop longues.
          - Réinitialise la séquence de la colonne `id` après les INSERT.

        filepath    : chemin de destination (optionnel). Si None, retourne la chaîne SQL.
        version     : version Flyway (ex: '0042'). Ajoutée en commentaire d'en-tête.
        description : description lisible. Ajoutée en commentaire d'en-tête.
        batch_size  : nombre de lignes par instruction INSERT (défaut 500).
        schema_name : nom de schéma à utiliser dans le SQL généré (remplace celui
                      de la table source si fourni).
        table_name  : nom de table à utiliser dans le SQL généré (remplace celui
                      de la table source si fourni).
        include_ddl : si True, préfixe le SQL d'un CREATE TABLE IF NOT EXISTS
                      généré par introspection.

        Retourne toujours la chaîne SQL produite.
        """
        if not self.table.check().exist():
            raise Exception(f"La table '{self.table.table_name}' n'existe pas")

        col_info, rows = self._get_all_data()
        if not col_info:
            raise Exception(
                f"La table '{self.table.table_name}' ne contient aucune colonne"
            )

        col_types = {c[0]: c[1] for c in col_info}
        columns = [c[0] for c in col_info]
        schema = schema_name if schema_name is not None else self.table.table_scheme
        table = table_name if table_name is not None else self.table.table_name
        col_list = ", ".join(columns)

        lines = []

        # ── DDL (CREATE TABLE) ────────────────────────────────────────────────
        if include_ddl:
            lines.append(self.to_create_table(schema_name=schema_name, table_name=table_name))
            lines.append("")

        # ── En-tête ───────────────────────────────────────────────────────────
        lines.append("-- Migration Flyway générée automatiquement")
        if version:
            lines.append(f"-- Version      : {version}")
        if description:
            lines.append(f"-- Description  : {description}")
        lines.append(f"-- Table        : {schema}.{table}")
        lines.append(
            f"-- Généré le    : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )
        lines.append(f"-- Lignes       : {len(rows)}")
        lines.append("")

        if not rows:
            lines.append(f"-- Aucune donnée à insérer dans {schema}.{table}")
        else:
            # ── INSERTs par batch ─────────────────────────────────────────────
            for batch_start in range(0, len(rows), batch_size):
                batch = rows[batch_start : batch_start + batch_size]
                value_rows = []
                for row in batch:
                    values = [
                        self._sql_literal(val, col_types.get(col, "text"))
                        for col, val in zip(columns, row)
                    ]
                    value_rows.append(f"    ({', '.join(values)})")
                lines.append(f"INSERT INTO {schema}.{table} ({col_list}) VALUES")
                lines.append(",\n".join(value_rows) + ";")
                lines.append("")

            # ── Réinitialisation de la séquence id ───────────────────────────
            if "id" in columns:
                lines.append(
                    "-- Réinitialisation de la séquence pour la colonne id"
                )
                lines.append(
                    f"SELECT setval("
                    f"pg_get_serial_sequence('{schema}.{table}', 'id'), "
                    f"(SELECT MAX(id) FROM {schema}.{table}));"
                )

        sql_content = "\n".join(lines)

        if filepath:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(sql_content)

        return sql_content
