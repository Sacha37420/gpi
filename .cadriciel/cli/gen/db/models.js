module.exports = async (args, params) => {
  const fs = require("fs").promises;
  const path = require("path");
  const { execSync } = require('child_process');
  const PRJ_NAME = params.dir.root.split('/home/workspace/')[1];

  require("dotenv").config({
    path: path.join(params.dir.root, ".cadriciel", ".store", ".env"),
  });
  const { Pool } = require("pg");

  let MODELS_CACHE = [];
  let TYPESCRIPT_DIR = `${params.dir.root}/frontend/app/interfaces`;

  let api_tables = {};
  try {
    api_tables = require(params.dir.root + '/.cadriciel/.store/apitables.json');
  } catch (e) { }

  function normalizeApiTables(tables) {
    const out = {};
    if (!tables || typeof tables !== 'object') return out;

    for (const [key, val] of Object.entries(tables)) {
      const k = String(key);
      out[k.toLowerCase()] = val; // clé brute en minuscules

      // Si la clé est de la forme "schema.table", stocke aussi la version normalisée
      const parts = k.split('.');
      if (parts.length === 2) {
        const s = parts[0].toLowerCase();
        const t = parts[1].toLowerCase();
        out[`${s}.${t}`] = val;

        // Et on garde une entrée "table" seule (utile si tu ne précises pas le schéma dans le json)
        if (!(t in out)) out[t] = val;
      }
    }
    return out;
  }

  api_tables = normalizeApiTables(api_tables);

  execSync(
    'cad rm db models'
  );

  // create shared directory if not present
  const MODELS_CACHE_DIR = path.join(
    params.dir.root,
    '.cadriciel',
    '.store',
    'shared'
  );
  try {
    await fs.mkdir(MODELS_CACHE_DIR, { recursive: true });
  } catch (e) { }

  // Configuration de la base de données depuis .env
  const dbConfig = {
    database: process.env.DB_NAME,
    user: process.env.DB_USER,
    password: process.env.DB_PASSWORD,
    host: process.env.DB_HOST || "localhost",
    port: process.env.DB_PGPORT || 5432,
  };

  const pool = new Pool(dbConfig);

  async function buildDependencyGraph(schemas) {
    console.log("🔍 Construction du graphe de dépendances entre schémas...");

    // Structure: { 'schema1': Set(['schema2', 'schema3']), ... }
    // Signification: schema1 dépend de schema2 et schema3
    const graph = {};

    // Initialiser le graphe avec des ensembles vides
    for (const schema of schemas) {
      graph[schema] = new Set();
    }

    // Pour chaque schéma, analyser ses dépendances
    for (const schema of schemas) {
      const tables = await getTables(schema);

      for (const table of tables) {
        const foreignKeys = await getForeignKeys(schema, table);

        for (const fk of foreignKeys) {
          const targetSchema = fk.target_schema || fk.referenced_schema || fk.schema || schema;

          // Si c'est une référence cross-schéma, l'ajouter au graphe
          if (targetSchema !== schema && schemas.includes(targetSchema)) {
            graph[schema].add(targetSchema);
            console.log(`✓ Dépendance détectée: ${schema} -> ${targetSchema}`);
          }
        }
      }
    }

    console.log("✅ Graphe de dépendances construit:", graph);
    return graph;
  }



  function getGenerationOrder(graph) {
    console.log("🔍 Calcul de l'ordre de génération optimal...");

    // Copie du graphe pour ne pas le modifier
    const tempGraph = {};
    for (const node in graph) {
      tempGraph[node] = new Set([...graph[node]]);
    }

    // Liste des noeuds sans dépendances entrantes
    let noIncoming = [];

    // Trouver les nœuds sans dépendances entrantes initiales
    for (const node in tempGraph) {
      let hasIncoming = false;

      for (const potential in tempGraph) {
        if (tempGraph[potential].has(node)) {
          hasIncoming = true;
          break;
        }
      }

      if (!hasIncoming) {
        noIncoming.push(node);
      }
    }

    // Ordre de résultat
    const result = [];

    // Tant qu'il y a des nœuds sans dépendances entrantes
    while (noIncoming.length > 0) {
      // Prendre un nœud sans dépendance
      const node = noIncoming.shift(); // Utiliser shift au lieu de pop pour un ordre plus prévisible
      result.push(node);

      // Pour chaque nœud dans le graphe, vérifier s'il dépend du nœud actuel
      for (const dependent in tempGraph) {
        if (tempGraph[dependent].has(node)) {
          // Supprimer l'arête
          tempGraph[dependent].delete(node);

          // Vérifier si ce nœud n'a plus de dépendances
          if (tempGraph[dependent].size === 0 && !result.includes(dependent) && !noIncoming.includes(dependent)) {
            noIncoming.push(dependent);
          }
        }
      }
    }

    // S'assurer que tous les nœuds sont inclus (au cas où il y aurait des cycles)
    const allNodes = Object.keys(graph);
    for (const node of allNodes) {
      if (!result.includes(node)) {
        console.warn(`⚠️ Schéma ${node} non inclus dans l'ordre de génération (possiblement à cause d'un cycle). Ajout à la fin.`);
        result.push(node);
      }
    }

    console.log("✅ Ordre de génération calculé:", result);
    return result;
  }

  function resolveCyclicDependencies(graph, order) {
    // Identifier les cycles et les noter
    const cyclicDependencies = new Map();

    for (const schema in graph) {
      for (const dependency of graph[schema]) {
        if (graph[dependency] && graph[dependency].has(schema)) {
          // Dépendance circulaire détectée
          if (!cyclicDependencies.has(schema)) {
            cyclicDependencies.set(schema, new Set());
          }
          cyclicDependencies.get(schema).add(dependency);
          console.warn(`⚠️ Dépendance circulaire: ${schema} <-> ${dependency}`);
        }
      }
    }

    // Pour chaque dépendance cyclique, ajouter une note
    for (const [schema, dependencies] of cyclicDependencies.entries()) {
      console.log(`📝 Pour ${schema}, utiliser des références différées pour: ${[...dependencies].join(', ')}`);
    }

    return cyclicDependencies;
  }

  async function getSchemas() {
    const res = await pool.query(`
      SELECT schema_name 
      FROM information_schema.schemata 
      WHERE schema_name NOT IN ('information_schema', 'pg_catalog', 'pg_toast', 'public')
      ORDER BY schema_name
    `);
    return res.rows.map((row) => row.schema_name);
  }

  async function getViews(schema) {
    const res = await pool.query(
      `SELECT table_name FROM information_schema.views WHERE table_schema = $1 ORDER BY table_name;`,
      [schema]
    );
    return res.rows.map((row) => row.table_name);
  }

  async function getColumns(schema, table) {
    const res = await pool.query(
      `SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = $1 AND table_name = $2 ORDER BY ordinal_position;`,
      [schema, table]
    );
    return res.rows.map((row) => ({ name: row.column_name, type: row.data_type }));
  }

  // Mappage des types PostgreSQL vers Django
  const tsTypeMapping = {
    integer: "number",
    bigint: "number",
    "character varying": "string",
    varchar: "string",
    text: "string",
    boolean: "boolean",
    "timestamp without time zone": "string",
    "timestamp with time zone": "string",
    date: "string",
    "time without time zone": "string",
    "double precision": "number",
    real: "number",
    numeric: "number",
    jsonb: "any",
    json: "any",
    uuid: "string",
    bytea: "string",
    interval: "string",
    smallint: "number",
    serial: "number",
    bigserial: "number",
    geometry: "any",
    point: "any",
    linestring: "any",
    polygon: "any",
    multipoint: "any",
    multilinestring: "any",
    multipolygon: "any",
    geography: "any",
  };
  const typeMapping = {
    integer: "models.IntegerField",
    bigint: "models.BigIntegerField",
    "character varying": "models.CharField",
    varchar: "models.CharField",
    text: "models.TextField", // Utiliser TextField pour 'text', pas CharField
    boolean: "models.BooleanField",
    "timestamp without time zone": "models.DateTimeField",
    "timestamp with time zone": "models.DateTimeField",
    date: "models.DateField",
    "time without time zone": "models.TimeField",
    "double precision": "models.FloatField",
    real: "models.FloatField",
    numeric: "models.DecimalField",
    jsonb: "models.JSONField",
    json: "models.JSONField",
    uuid: "models.UUIDField",
    bytea: "models.BinaryField",
    interval: "models.DurationField",
    smallint: "models.SmallIntegerField",
    serial: "models.AutoField",
    bigserial: "models.BigAutoField",
    geometry: "geo_models.GeometryField",
    point: "geo_models.PointField",
    linestring: "geo_models.LineStringField",
    polygon: "geo_models.PolygonField",
    multipoint: "geo_models.MultiPointField",
    multilinestring: "geo_models.MultiLineStringField",
    multipolygon: "geo_models.MultiPolygonField",
    geography: "geo_models.GeometryField",
  };

  // Récupérer les schémas
  async function getSchemas() {
    const res = await pool.query(`
      SELECT schema_name 
      FROM information_schema.schemata 
      WHERE schema_name NOT IN ('information_schema', 'pg_catalog', 'pg_toast','public')
      ORDER BY schema_name
    `);
    return res.rows.map((row) => row.schema_name);
  }

  // Récupérer les tables d'un schéma
  async function getTables(schema) {
    const res = await pool.query(
      `
      SELECT table_name 
      FROM information_schema.tables 
      WHERE table_schema = $1 
      AND table_type = 'BASE TABLE'
      AND table_name NOT LIKE '%flyway%'
      ORDER BY table_name
    `,
      [schema]
    );
    return res.rows.map((row) => row.table_name);
  }

  // Récupérer les colonnes d'une table
  async function getColumns(schema, table) {
    const res = await pool.query(
      `
      WITH pk_info AS (
        SELECT c.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.constraint_column_usage c 
          ON tc.constraint_name = c.constraint_name
        WHERE tc.table_schema = $1
        AND tc.table_name = $2
        AND tc.constraint_type = 'PRIMARY KEY'
      )
      SELECT 
        c.column_name,
        format_type(a.atttypid, a.atttypmod) AS data_type,
        c.character_maximum_length,
        c.is_nullable,
        c.column_default,
        CASE WHEN pk.column_name IS NOT NULL THEN true ELSE false END as is_primary
      FROM information_schema.columns c
      JOIN pg_attribute a 
        ON a.attrelid = (c.table_schema || '.' || c.table_name)::regclass 
        AND a.attname = c.column_name
      LEFT JOIN pk_info pk ON c.column_name = pk.column_name
      WHERE c.table_schema = $1
      AND c.table_name = $2
      ORDER BY c.ordinal_position
    `,
      [schema, table]
    );

    return res.rows.map((row) => ({
      name: row.column_name,
      data_type: row.data_type,
      max_length: row.character_maximum_length,
      nullable: row.is_nullable === "YES",
      default: row.column_default,
      is_primary: row.is_primary,
    }));
  }

  // Récupérer les clés étrangères
  async function getForeignKeys(schema, table) {
    const res = await pool.query(
      `
      SELECT
        kcu.column_name,
        ccu.table_schema AS target_schema,
        ccu.table_name AS target_table,
        ccu.column_name AS target_column
      FROM information_schema.table_constraints tc
      JOIN information_schema.key_column_usage kcu
        ON tc.constraint_name = kcu.constraint_name
      JOIN information_schema.constraint_column_usage ccu
        ON tc.constraint_name = ccu.constraint_name
      WHERE tc.constraint_type = 'FOREIGN KEY'
        AND tc.table_schema = $1
        AND tc.table_name = $2
    `,
      [schema, table]
    );
    const obj = res.rows.map((row) => ({
      column: row.column_name,
      target_schema: row.target_schema,
      target_table: row.target_table,
      target_column: row.target_column,
    }));
    console.log(obj);
    return obj;
  }

  // Générer une interface TypeScript
  async function generateTsInterface(schema, table) {
    const columns = await getColumns(schema, table);
    const interfaceName = `${schema.charAt(0).toUpperCase() + schema.slice(1)}${table.charAt(0).toUpperCase() + table.slice(1)}`;

    let interfaceCode = [`export interface ${interfaceName} {`];
    columns.forEach((column) => {
      const baseType = column.data_type.split("(")[0].trim().toLowerCase();
      const tsType = tsTypeMapping[baseType] || "string";
      const optional = column.nullable ? "?" : "";
      interfaceCode.push(`  ${column.name}${optional}: ${tsType};`);
    });
    interfaceCode.push("}");
    return interfaceCode.join("\n");
  }

  // Nouvelle fonction pour pré-analyser toutes les relations et construire un mapping des champs qui doivent être uniques
  // Retourne un objet JavaScript standard au lieu d'une Map
  async function analyzeAllForeignKeys(schemas) {
    console.log("🔍 Pré-analyse de toutes les foreign keys pour identifier les champs qui doivent être uniques...");

    // Objet pour stocker les champs qui doivent être uniques: { "schema.table.column": true }
    const uniqueFields = {};
    let uniqueFieldsCount = 0;

    for (const schema of schemas) {
      const tables = await getTables(schema);

      for (const table of tables) {
        const foreignKeys = await getForeignKeys(schema, table);

        for (const fk of foreignKeys) {
          // Récupérer les informations de la clé étrangère
          const targetSchema = fk.target_schema || fk.referenced_schema || fk.schema || schema;
          const targetTable = fk.target_table || fk.referenced_table;
          const targetColumn = fk.target_column || "id";

          // Si la FK ne pointe pas vers 'id', alors le champ cible doit être unique
          if (targetColumn !== "id") {
            const uniqueFieldKey = `${targetSchema}.${targetTable}.${targetColumn}`;
            uniqueFields[uniqueFieldKey] = true;
            uniqueFieldsCount++;
            console.log(`✓ Champ '${uniqueFieldKey}' marqué comme devant être unique`);
          }
        }
      }
    }

    console.log(`✅ Analyse terminée. ${uniqueFieldsCount} champs doivent être marqués comme uniques.`);
    return uniqueFields;
  }

  class CreateModel {
    constructor(outputDir, schema, api_tables = {}) {
      this.modelsDir = path.join(outputDir, "models");
      this.schema = schema;
      this.imports = new Set(["from django.db import models"]);
      this.modelContent = [];
      this.cache = [];
      this.crossSchemaImports = new Map();
      this.api_tables = api_tables;
    }

    formatClassName(tableName) {
      const schemaPrefix = this.schema.charAt(0).toUpperCase() + this.schema.slice(1);
      const tableCapitalized = tableName.charAt(0).toUpperCase() + tableName.slice(1);
      return `${schemaPrefix}${tableCapitalized}`;
    }

    // Vérifier si une table doit être exposée via API
    isApiTable(tableName) {
      const schemaLower = this.schema.toLowerCase();
      const tableLower = String(tableName).toLowerCase();

      return !!(
        this.api_tables[`${schemaLower}.${tableLower}`] ||
        this.api_tables[tableLower]
      );
    }

    // Vérifier si un champ spécifique nécessite une contrainte d'unicité explicite
    needsExplicitUniqueness(schema, table, column) {
      // Cas spécifique connu: orion_id dans auth.users
      if (schema === 'auth' && table === 'users' && column === 'orion_id') {
        console.log("✓ Field auth.users.orion_id will be marked as unique (needed for foreign keys)");
        return true;
      }
      return false;
    }

    async generateModel(tableOrView, isView = false) {
      const columns = await getColumns(this.schema, tableOrView);
      const foreignKeys = await getForeignKeys(this.schema, tableOrView);

      console.log(`Generating model for ${this.schema}.${tableOrView}`);

      const className = this.formatClassName(tableOrView);

      let modelLines = [
        `class ${className}(models.Model):`,
        '    """',
      ];

      if (this.isApiTable(tableOrView)) {
        modelLines.push(`    @swagger_auto_schema(tags=['${tableOrView}'])`);
      }
      modelLines.push('    """');

      const processedColumns = new Set();

      // Première passe : traiter les clés étrangères
      for (const fk of foreignKeys) {
        const column = columns.find(c => c.name === fk.column || c.name === fk.column_name);
        if (!column) {
          console.warn(`⚠️ Foreign key references column '${fk.column}' but column not found in table`);
          continue;
        }

        const targetSchema = fk.target_schema || fk.referenced_schema || fk.schema || this.schema;
        const targetTable = fk.target_table || fk.referenced_table;
        const targetColumn = fk.target_column || "id";
        const targetSchemaPrefix = targetSchema.charAt(0).toUpperCase() + targetSchema.slice(1);
        const targetTableCapitalized = targetTable.charAt(0).toUpperCase() + targetTable.slice(1);
        const targetModel = `${targetSchemaPrefix}${targetTableCapitalized}`;

        console.log(`Processing foreign key: ${column.name} -> ${targetSchema}.${targetTable}.${targetColumn}`);

        if (targetSchema !== this.schema) {
          if (!this.crossSchemaImports.has(targetSchema)) {
            this.crossSchemaImports.set(targetSchema, new Set());
          }
          this.crossSchemaImports.get(targetSchema).add(targetModel);
        }

        let fieldName = column.name;
        const isPrimaryKey = column.is_primary || false;

        if (isPrimaryKey) {
          let fkOptions = [
            `on_delete=models.CASCADE`,
            `db_column='${column.name}'`,
            `primary_key=True`
          ];
          if (targetColumn !== "id") {
            fkOptions.push(`to_field='${targetColumn}'`);
          }

          // Ajouter un related_name pour la relation inverse
          const relatedName = `${tableOrView.toLowerCase()}_set`;
          fkOptions.push(`related_name='${relatedName}'`);

          let targetReference = `'${targetSchema === this.schema ? '' : targetSchema + '.'}${targetModel}'`;
          modelLines.push(`    ${fieldName} = models.ForeignKey(${targetReference}, ${fkOptions.join(', ')})`);
        } else {
          // Simplifier le nom du champ pour les clés étrangères
          if (fieldName.endsWith('_id')) {
            // Retirer le suffixe _id pour avoir un nom de champ plus propre
            fieldName = fieldName.slice(0, -3);
          }

          let fkOptions = [
            `on_delete=models.CASCADE`,
            `db_column='${column.name}'`
          ];
          if (targetColumn !== "id") {
            fkOptions.push(`to_field='${targetColumn}'`);
          }
          if (column.nullable) {
            fkOptions.push("null=True", "blank=True");
          }

          // Ajouter un related_name pour la relation inverse
          const relatedName = `${tableOrView.toLowerCase()}s`;
          fkOptions.push(`related_name='${relatedName}'`);

          let targetReference = targetSchema !== this.schema ? targetModel : `'${targetModel}'`;
          modelLines.push(`    ${fieldName} = models.ForeignKey(${targetReference}, ${fkOptions.join(', ')})`);
        }
        processedColumns.add(column.name);
      }

      // Deuxième passe : traiter les colonnes restantes
      for (const column of columns) {
        if (processedColumns.has(column.name)) {
          continue;
        }

        const baseType = column.data_type.split("(")[0].trim().toLowerCase();
        let fieldType;
        const isAutoIncrement = column.default && column.default.includes("nextval");

        // Gestion des champs auto-incrémentés
        if (isAutoIncrement) {
          if (baseType === "integer" || baseType === "serial") {
            fieldType = "models.AutoField";
          } else if (baseType === "bigint" || baseType === "bigserial") {
            fieldType = "models.BigAutoField";
          } else {
            fieldType = typeMapping[baseType] || "models.CharField";
            console.warn(`⚠️ Type inattendu avec nextval pour ${column.name}: ${baseType}, utilisation de CharField`);
          }
        } else {
          fieldType = typeMapping[baseType] || "models.CharField";
          if (!typeMapping[baseType]) {
            console.warn(`⚠️ Type non géré pour ${column.name}: ${column.data_type}, utilisation de CharField`);
          }
        }

        if (fieldType.startsWith("geo_models")) {
          this.imports.add("from django.contrib.gis.db import models as geo_models");
        }

        let options = [];

        if (baseType === "character varying" || baseType === "varchar") {
          if (column.max_length) {
            options.push(`max_length=${column.max_length}`);
          } else {
            options.push("max_length=255");
            console.warn(`⚠️ Aucun max_length spécifié pour ${column.name}, utilisation de 255 par défaut`);
          }
        }

        if (baseType === "numeric") {
          options.push("max_digits=19", "decimal_places=4");
        }

        if (["geometry", "point", "linestring", "polygon", "multipoint", "multilinestring", "multipolygon", "geography"].includes(baseType)) {
          if (column.data_type.includes("(") && column.data_type.includes(",")) {
            const srid = column.data_type.split(",")[1].trim().slice(0, -1);
            options.push(`srid=${srid}`);
          }
          if (baseType === "geography") options.push("geography=True");
        }

        // Gestion des clés primaires et auto-incrémentation
        if (column.is_primary) {
          options.push("primary_key=True");
          // Pas besoin d'ajouter null/blank pour les champs auto-incrémentés
        } else if (!isAutoIncrement) { // Ne pas appliquer null/blank aux champs auto-incrémentés
          if (column.nullable) {
            options.push("null=True", "blank=True");
          } else {
            options.push("null=False", "blank=False"); // Optionnel, car défaut dans Django
          }
        }

        // Gestion des contraintes d'unicité explicites
        if (this.needsExplicitUniqueness(this.schema, tableOrView, column.name)) {
          options.push("unique=True");
        }

        // Gestion des valeurs par défaut (sauf si nextval, déjà géré comme auto-incrément)
        if (column.default && !isAutoIncrement) {
          if (["integer", "bigint", "smallint"].includes(baseType)) {
            options.push(`default=${column.default}`);
          } else if (baseType === "boolean") {
            // Convertir explicitement true/false en True/False pour Python
            const defaultValue = column.default.toLowerCase() === "true" ? "True" : "False";
            options.push(`default=${defaultValue}`);
          } else {
            options.push(`default='${column.default}'`);
          }
        }

        modelLines.push(`    ${column.name} = ${fieldType}(${options.join(", ")})`);
      }

      // Meta et __str__
      modelLines.push("");
      modelLines.push("    class Meta:");
      modelLines.push(`        db_table = '"${this.schema}"."${tableOrView}"'`);
      modelLines.push("        managed = False");
      modelLines.push("");

      const strField = columns.find(col =>
        !processedColumns.has(col.name) &&
        ["character varying", "text", "varchar"].includes(col.data_type.split("(")[0].trim().toLowerCase())
      ) || columns[0];

      modelLines.push(`    def __str__(self):`);
      modelLines.push(`        return str(self.${strField.name})`);

      this.modelContent.push(modelLines.join("\n"));
      this.cache.push({
        schema: this.schema,
        table: tableOrView,
        type: "model",
        path: this.getFilePath(),
        isApiTable: this.isApiTable(tableOrView)
      });
    }

    async generate(tableOrView, isView = false) {
      await this.generateModel(tableOrView, isView);
    }

    getFilePath() {
      return path.join(this.modelsDir, `${this.schema}_models.py`);
    }

    async save() {
      // Ajouter les imports pour les modèles d'autres schémas
      if (this.crossSchemaImports.size > 0) {
        console.log(`Cross schema imports:`, this.crossSchemaImports);
        for (const [schema, models] of this.crossSchemaImports.entries()) {
          const modelsList = Array.from(models).join(', ');
          const importStatement = `from ..models.${schema}_models import ${modelsList}`;
          this.imports.add(importStatement);
          console.log(`Added cross-schema import: ${importStatement}`);
        }
      }

      const finalContent = [...this.imports].join("\n") + "\n\n" + this.modelContent.join("\n\n");
      await fs.writeFile(this.getFilePath(), finalContent);
      console.log(`✨ Modèles générés : ${this.getFilePath()}`);
      return this.cache;
    }
  }

  // Classe pour générer les sérialiseurs
  // Classe pour générer les sérialiseurs
  class CreateSerializers {
    constructor(outputDir, schema, tables, views, api_tables = {}) {
      this.serializersDir = path.join(outputDir, "serializers");
      this.schema = schema;
      this.tables = tables;
      this.views = views;
      this.cache = [];
      this.api_tables = api_tables;
    }

    formatClassName(tableName) {
      const schemaPrefix = this.schema.charAt(0).toUpperCase() + this.schema.slice(1);
      const tableCapitalized = tableName.charAt(0).toUpperCase() + tableName.slice(1);
      return `${schemaPrefix}${tableCapitalized}`;
    }

    // Vérifier si une table doit être exposée via API
    isApiTable(tableName) {
      const schemaLower = this.schema.toLowerCase();
      const tableLower = String(tableName).toLowerCase();

      return !!(
        this.api_tables[`${schemaLower}.${tableLower}`] ||
        this.api_tables[tableLower]
      );
    }

    async generate() {
      const serializerFile = path.join(this.serializersDir, `${this.schema}_serializers.py`);

      // Filtrer les tables qui doivent être exposées via API
      const apiTables = this.tables.filter(table => this.isApiTable(table));
      const apiViews = this.views.filter(view => this.isApiTable(view));

      // Arrêter si aucune table n'est à exposer via API
      if (apiTables.length === 0 && apiViews.length === 0) {
        console.log(`ℹ️ Aucune table ou vue de ${this.schema} n'est marquée pour l'API, pas de serializers générés.`);
        return this.cache;
      }

      // Contenu du fichier
      let serializerContent = [
        "import json",
        "import logging",
        "import importlib",
        "from django.conf import settings",
        "from django.core.exceptions import ObjectDoesNotExist",
        "from rest_framework import serializers",
        "from django.contrib.gis.geos import GEOSGeometry",
        `from ..models.${this.schema}_models import ${[...apiTables, ...apiViews]
          .map(t => this.formatClassName(t))
          .join(", ")}`,
        "",
        "logger = logging.getLogger(__name__)",
        "",
        "# Classe de base pour les serializers",
        "class BaseModelSerializer(serializers.ModelSerializer):",
        "    def __init__(self, *args, **kwargs):",
        "        fields = kwargs.pop('fields', None)",
        "        super().__init__(*args, **kwargs)",
        "        if fields is not None:",
        "            allowed = set(fields)",
        "            existing = set(self.fields)",
        "            for field_name in existing - allowed:",
        "                self.fields.pop(field_name)",
        "",
        "    def to_representation(self, instance):",
        "        data = super().to_representation(instance)",
        "        include = self.context.get('include', {})",
        "        for field_name, include_it in include.items():",
        "            if not include_it:",
        "                continue",
        "            try:",
        "                related_field = getattr(instance, field_name)",
        "                if hasattr(related_field, 'all'):",
        "                    related_model = related_field.model",
        "                    related_serializer_class = self._get_serializer_for_model(related_model)",
        "                    if related_serializer_class:",
        "                        serializer = related_serializer_class(related_field.all(), many=True, context=self.context)",
        "                        data[field_name] = serializer.data",
        "                else:",
        "                    if related_field:",
        "                        related_model = related_field.__class__",
        "                        related_serializer_class = self._get_serializer_for_model(related_model)",
        "                        if related_serializer_class:",
        "                            serializer = related_serializer_class(related_field, context=self.context)",
        "                            data[field_name] = serializer.data",
        "            except (AttributeError, ObjectDoesNotExist):",
        "                pass",
        "        return data",
        "",
        "    def _get_serializer_for_model(self, model):",
        "        model_name = model.__name__",
        "        serializer_name = f\"{model_name}Serializer\"",
        "        module = importlib.import_module(self.__class__.__module__)",
        "        serializer_class = getattr(module, serializer_name, None)",
        "        if not serializer_class:",
        "            for app in getattr(settings, 'INSTALLED_APPS', []):",
        "                try:",
        "                    mod = importlib.import_module(f\"{app}.serializers\")",
        "                    serializer_class = getattr(mod, serializer_name, None)",
        "                    if serializer_class:",
        "                        break",
        "                except Exception:",
        "                    pass",
        "        return serializer_class",
        "",
        "# Remplacement drop-in : sérialise TOUT champ géo en GeoJSON inline",
        "# et accepte GeoJSON en entrée, sans GeoFeatureModelSerializer.",
        "class BaseGeoSerializer(BaseModelSerializer):",
        "    DEFAULT_SRID = 4326",
        "    GEO_FIELD_CLASSES = {",
        "        'PointField', 'LineStringField', 'PolygonField',",
        "        'MultiPointField', 'MultiLineStringField', 'MultiPolygonField',",
        "        'GeometryField', 'GeometryCollectionField'",
        "    }",
        "",
        "    def _geo_field_names(self):",
        "        return [",
        "            f.name for f in self.Meta.model._meta.fields",
        "            if f.__class__.__name__ in self.GEO_FIELD_CLASSES",
        "        ]",
        "",
        "    def _coerce_geojson_input(self, attrs: dict) -> dict:",
        "        for name in self._geo_field_names():",
        "            if name in attrs and attrs[name] not in (None, ''):",
        "                val = attrs[name]",
        "                if not hasattr(val, 'geojson'):",
        "                    try:",
        "                        geojson_str = val if isinstance(val, str) else json.dumps(val)",
        "                        attrs[name] = GEOSGeometry(geojson_str, srid=self.DEFAULT_SRID)",
        "                    except Exception as e:",
        "                        raise serializers.ValidationError({name: f'Invalid GeoJSON: {e}'})",
        "        return attrs",
        "",
        "    def to_representation(self, instance):",
        "        # Garde tout le comportement du parent (dont include, filtrage des fields, etc.)",
        "        data = super().to_representation(instance)",
        "",
        "        # Respect du select=... : ne convertir que les champs encore présents",
        "        allowed = set(self.fields.keys())",
        "",
        "        # Convertir les champs géo présents en GeoJSON inline (dict), sans en rajouter",
        "        for name in self._geo_field_names():",
        "            if name not in allowed:",
        "                continue",
        "            try:",
        "                val = getattr(instance, name, None)",
        "                if hasattr(val, 'geojson'):",
        "                    data[name] = json.loads(val.geojson)",
        "            except Exception:",
        "                pass",
        "",
        "        return data",
        "",
        "    def create(self, validated_data):",
        "        validated_data = self._coerce_geojson_input(validated_data)",
        "        return super().create(validated_data)",
        "",
        "    def update(self, instance, validated_data):",
        "        validated_data = self._coerce_geojson_input(validated_data)",
        "        return super().update(instance, validated_data)",
        "",
      ];

      const geoTypes = ["geometry", "point", "linestring", "polygon", "multipoint", "multilinestring", "multipolygon", "geography"];

      // Générer les serializers
      for (const item of [...apiTables, ...apiViews]) {
        const columns = await getColumns(this.schema, item);
        const className = this.formatClassName(item);
        const geoFields = columns.filter(col => geoTypes.includes(col.data_type.split("(")[0].trim().toLowerCase()));
        const useGeoSerializer = geoFields.length > 0;
        const baseSerializer = useGeoSerializer ? "BaseGeoSerializer" : "BaseModelSerializer";

        let serializerCode = [
          `class ${className}Serializer(${baseSerializer}):`,
          `    """`,
          `    Serializer pour le modèle ${className}`,
          `    """`,
        ];

        if (useGeoSerializer) {
          const primaryGeoField = geoFields[0].name;
          serializerCode.push(
            "",
            "    class Meta:",
            `        model = ${className}`,
            "        fields = '__all__'",
            `        geo_field = '${primaryGeoField}'`
          );
        } else {
          serializerCode.push(
            "",
            "    class Meta:",
            `        model = ${className}`,
            "        fields = '__all__'"
          );
        }

        serializerContent.push(serializerCode.join("\n"));

        // Ajouter au cache pour chaque serializer généré
        this.cache.push({
          schema: this.schema,
          table: item,
          type: "serializer",
          path: serializerFile,
          isApiTable: true
        });
      }

      await fs.writeFile(serializerFile, serializerContent.join("\n\n"));
      console.log(`✨ Serializers générés : ${serializerFile}`);
      return this.cache;
    }
  }

  // Classe pour générer les vues et URLs
  class CreateView {
    constructor(outputDir, schema, tables, views, api_tables = {}) {
      this.viewsDir = path.join(outputDir, "views");
      this.outputDir = outputDir;
      this.schema = schema;
      this.tables = tables;
      this.views = views;
      this.cache = [];
      this.api_tables = api_tables;
    }

    findRelationField(modelName, relName) {
      const code = `
      def find_relation_field(model_class, relation_name):
          """
          Recherche intelligente d'un champ de relation dans un modèle.
          Prend en compte les variations de nommage courantes.
          """
          field_candidates = []
          
          # Essayer le nom directement
          try:
              field = model_class._meta.get_field(relation_name)
              return relation_name
          except FieldDoesNotExist:
              pass
          
          # 1. Vérifier si c'est une relation inverse
          for rel in model_class._meta.related_objects:
              if rel.get_accessor_name() == relation_name:
                  return relation_name
                  
          # 2. Essayer avec le suffixe _id
          try:
              field = model_class._meta.get_field(relation_name + '_id')
              return relation_name + '_id'
          except FieldDoesNotExist:
              pass
              
          # 3. Vérifier les variations courantes de nommage
          variants = []
          # Singulier vers pluriel
          if not relation_name.endswith('s'):
              variants.append(relation_name + 's')
          # Pluriel vers singulier
          elif relation_name.endswith('s'):
              variants.append(relation_name[:-1])
          
          for variant in variants:
              try:
                  field = model_class._meta.get_field(variant)
                  return variant
              except FieldDoesNotExist:
                  pass
              
              # Avec suffixe _id
              try:
                  field = model_class._meta.get_field(variant + '_id')
                  return variant + '_id'
              except FieldDoesNotExist:
                  pass
                  
          # 4. Vérifier les ForeignKey avec des préfixes (schéma_table_id)
          for field in model_class._meta.fields:
              if field.get_internal_type() == 'ForeignKey':
                  # Si le nom de champ contient le nom de relation quelque part
                  if relation_name.lower() in field.name.lower():
                      return field.name
          
          # 5. Dernier recours: chercher des champs dont le nom contient le nom de relation
          for field in model_class._meta.fields:
              if relation_name.lower() in field.name.lower():
                  return field.name
                  
          return None  # Relation non trouvée
      `;

      return `find_relation_field(${modelName}, '${relName}')`;
    }

    formatClassName(tableName) {
      const schemaPrefix = this.schema.charAt(0).toUpperCase() + this.schema.slice(1);
      const tableCapitalized = tableName.charAt(0).toUpperCase() + tableName.slice(1);
      return `${schemaPrefix}${tableCapitalized}`;
    }

    // Vérifier si une table doit être exposée via API
    isApiTable(tableName) {
      const schemaLower = this.schema.toLowerCase();
      const tableLower = String(tableName).toLowerCase();

      return !!(
        this.api_tables[`${schemaLower}.${tableLower}`] ||
        this.api_tables[tableLower]
      );
    }

    async generate() {
      const apiTables = this.tables.filter(table => this.isApiTable(table));
      const apiViews = this.views.filter(view => this.isApiTable(view));

      if (apiTables.length === 0 && apiViews.length === 0) {
        console.log(`ℹ️ Aucune table ou vue de ${this.schema} n'est marquée pour l'API, pas de views générées.`);
        return this.cache;
      }

      const viewFile = path.join(this.viewsDir, `${this.schema}_views.py`);

      let viewHelpers = [
        "# Fonction pour trouver intelligemment un champ de relation",
        "def find_relation_field(model_class, relation_name):",
        "    \"\"\"",
        "    Recherche intelligente d'un champ de relation dans un modèle.",
        "    Prend en compte les variations de nommage courantes.",
        "    \"\"\"",
        "    # Essayer le nom directement",
        "    try:",
        "        field = model_class._meta.get_field(relation_name)",
        "        return relation_name",
        "    except FieldDoesNotExist:",
        "        pass",
        "    ",
        "    # 1. Vérifier si c'est une relation inverse",
        "    for rel in model_class._meta.related_objects:",
        "        if rel.get_accessor_name() == relation_name:",
        "            return relation_name",
        "            ",
        "    # 2. Essayer avec le suffixe _id",
        "    try:",
        "        field = model_class._meta.get_field(relation_name + '_id')",
        "        return relation_name + '_id'",
        "    except FieldDoesNotExist:",
        "        pass",
        "        ",
        "    # 3. Vérifier les variations courantes de nommage",
        "    variants = []",
        "    # Singulier vers pluriel",
        "    if not relation_name.endswith('s'):",
        "        variants.append(relation_name + 's')",
        "    # Pluriel vers singulier",
        "    elif relation_name.endswith('s'):",
        "        variants.append(relation_name[:-1])",
        "    ",
        "    for variant in variants:",
        "        try:",
        "            field = model_class._meta.get_field(variant)",
        "            return variant",
        "        except FieldDoesNotExist:",
        "            pass",
        "        ",
        "        # Avec suffixe _id",
        "        try:",
        "            field = model_class._meta.get_field(variant + '_id')",
        "            return variant + '_id'",
        "        except FieldDoesNotExist:",
        "            pass",
        "            ",
        "    # 4. Vérifier les ForeignKey avec des préfixes (schéma_table_id)",
        "    for field in model_class._meta.fields:",
        "        if hasattr(field, 'get_internal_type') and field.get_internal_type() == 'ForeignKey':",
        "            # Si le nom de champ contient le nom de relation quelque part",
        "            if relation_name.lower() in field.name.lower():",
        "                return field.name",
        "    ",
        "    # 5. Dernier recours: chercher des champs dont le nom contient le nom de relation",
        "    for field in model_class._meta.fields:",
        "        if relation_name.lower() in field.name.lower():",
        "            return field.name",
        "            ",
        "    return None  # Relation non trouvée",
        ""
      ];

      // Importations améliorées
      let viewContent = [
        "import json",
        "import logging",
        "import re",
        "import operator",
        "from django.db import models",
        "from django.db.models import F, Q, Value, CharField",
        "from django.core.exceptions import FieldDoesNotExist",
        "from django.db.models.functions import Cast",
        "from rest_framework import viewsets",
        "from rest_framework.response import Response",
        "from rest_framework import status",
        "from functools import reduce",
        "from drf_yasg.utils import swagger_auto_schema",
        "from drf_yasg import openapi",
        "from rest_framework.renderers import JSONRenderer",
        `from ..models.${this.schema}_models import ${[...apiTables, ...apiViews].map(t => this.formatClassName(t)).join(", ")}`,
        `from ..serializers.${this.schema}_serializers import ${[...apiTables, ...apiViews].map(t => this.formatClassName(t) + "Serializer").join(", ")}`,
        "",
        "logger = logging.getLogger(__name__)",
        "",
        // Ajouter les fonctions helpers
        ...viewHelpers,
        ""
      ];

      [...apiTables, ...apiViews].forEach(item => {
        const isView = this.views.includes(item);
        const className = this.formatClassName(item);
        const baseClass = isView ? "viewsets.ReadOnlyModelViewSet" : "viewsets.ModelViewSet";

        // Début de la classe ViewSet
        viewContent.push(`class ${className}ViewSet(${baseClass}):`);
        viewContent.push(`    queryset = ${className}.objects.all()`);
        viewContent.push(`    serializer_class = ${className}Serializer`);
        viewContent.push(`    renderer_classes = [JSONRenderer]`);
        viewContent.push(`    swagger_schema_tags = ['${this.schema}']`);
        //viewContent.push(`    swagger_schema_tags = ['${this.schema}']  # Tag pour regrouper tous les endpoints par schéma`);
        viewContent.push(``);

        // Méthode list améliorée
        viewContent.push(`    @swagger_auto_schema(`);
        viewContent.push(`        tags=['${this.schema}'],`);
        viewContent.push(`        manual_parameters=[`);
        viewContent.push(`            openapi.Parameter(`);
        viewContent.push(`                name='select',`);
        viewContent.push(`                in_=openapi.IN_QUERY,`);
        viewContent.push(`                description='Sélectionner des champs spécifiques (comma-separated)',`);
        viewContent.push(`                type=openapi.TYPE_STRING`);
        viewContent.push(`            ),`);
        viewContent.push(`            openapi.Parameter(`);
        viewContent.push(`                name='include',`);
        viewContent.push(`                in_=openapi.IN_QUERY,`);
        viewContent.push(`                description='Relations à charger en eager loading (séparées par des virgules, ex: relation1,relation2)',`);
        viewContent.push(`                type=openapi.TYPE_STRING`);
        viewContent.push(`            ),`);
        viewContent.push(`            openapi.Parameter(`);
        viewContent.push(`                name='limit',`);
        viewContent.push(`                in_=openapi.IN_QUERY,`);
        viewContent.push(`                description='Limite le nombre de résultats',`);
        viewContent.push(`                type=openapi.TYPE_INTEGER`);
        viewContent.push(`            ),`);
        viewContent.push(`            openapi.Parameter(`);
        viewContent.push(`                name='offset',`);
        viewContent.push(`                in_=openapi.IN_QUERY,`);
        viewContent.push(`                description='Offset à partir duquel commencer les résultats',`);
        viewContent.push(`                type=openapi.TYPE_INTEGER`);
        viewContent.push(`            ),`);
        viewContent.push(`            openapi.Parameter(`);
        viewContent.push(`                name='order',`);
        viewContent.push(`                in_=openapi.IN_QUERY,`);
        viewContent.push(`                description='Ordre de tri (format: champ|ASC,champ2|DESC)',`);
        viewContent.push(`                type=openapi.TYPE_STRING`);
        viewContent.push(`            ),`);
        viewContent.push(`            openapi.Parameter(`);
        viewContent.push(`                name='where',`);
        viewContent.push(`                in_=openapi.IN_QUERY,`);
        viewContent.push(`                description='Filtre les résultats (format: champ.op.valeur, JSON, ou champ.op.val1|val2)',`);
        viewContent.push(`                type=openapi.TYPE_STRING`);
        viewContent.push(`            ),`);
        viewContent.push(`            openapi.Parameter(`);
        viewContent.push(`                name='or',`);
        viewContent.push(`                in_=openapi.IN_QUERY,`);
        viewContent.push(`                description="Conditions OR (format JSON array ou séparées par des virgules)",`);
        viewContent.push(`                type=openapi.TYPE_STRING`);
        viewContent.push(`            ),`);
        viewContent.push(`            openapi.Parameter(`);
        viewContent.push(`                name='and',`);
        viewContent.push(`                in_=openapi.IN_QUERY,`);
        viewContent.push(`                description="Conditions AND (format JSON array ou séparées par des virgules)",`);
        viewContent.push(`                type=openapi.TYPE_STRING`);
        viewContent.push(`            ),`);
        viewContent.push(`            openapi.Parameter(`);
        viewContent.push(`                name='search',`);
        viewContent.push(`                in_=openapi.IN_QUERY,`);
        viewContent.push(`                description='Recherche textuelle sur tous les champs texte',`);
        viewContent.push(`                type=openapi.TYPE_STRING`);
        viewContent.push(`            ),`);
        viewContent.push(`        ]`);
        viewContent.push(`    )`);
        viewContent.push(`    def list(self, request, *args, **kwargs):`);
        viewContent.push(`        try:`);
        viewContent.push(`            queryset = self.get_queryset()`);
        viewContent.push(`            `);
        viewContent.push(`            # Function to parse Sequelize-style operators`);
        viewContent.push(`            def parse_operator(field_expr):`);
        viewContent.push(`                # Regex to extract field.operator.value`);
        viewContent.push(`                match = re.match(r'([^\.]+)\.([^\.]+)\.(.+)', field_expr)`);
        viewContent.push(`                if match:`);
        viewContent.push(`                    field, op, value = match.groups()`);
        viewContent.push(`                    `);
        viewContent.push(`                    # Try to parse value as JSON if it doesn't use pipe format`);
        viewContent.push(`                    if '|' not in value and op not in ('in', 'notIn'):`);
        viewContent.push(`                        try:`);
        viewContent.push(`                            value = json.loads(value)`);
        viewContent.push(`                        except:`);
        viewContent.push(`                            pass`);
        viewContent.push(`                    `);
        viewContent.push(`                    # Map Sequelize operators to Django`);
        viewContent.push(`                    op_mapping = {`);
        viewContent.push(`                        'eq': '__exact',`);
        viewContent.push(`                        'ne': '__exact',  # Invert later`);
        viewContent.push(`                        'gt': '__gt',`);
        viewContent.push(`                        'gte': '__gte',`);
        viewContent.push(`                        'lt': '__lt',`);
        viewContent.push(`                        'lte': '__lte',`);
        viewContent.push(`                        'like': '__icontains',`);
        viewContent.push(`                        'notLike': '__icontains',  # Invert later`);
        viewContent.push(`                        'between': '__range',`);
        viewContent.push(`                        'in': '__in',`);
        viewContent.push(`                        'notIn': '__in',  # Invert later`);
        viewContent.push(`                    }`);
        viewContent.push(`                    `);
        viewContent.push(`                    django_op = op_mapping.get(op, '__exact')`);
        viewContent.push(`                    `);
        viewContent.push(`                    # Special handling for some operators`);
        viewContent.push(`                    if op == 'between':`);
        viewContent.push(`                        # For between, check for pipe format first, then try JSON`);
        viewContent.push(`                        if '|' in value:`);
        viewContent.push(`                            values = value.split('|')`);
        viewContent.push(`                            if len(values) == 2:`);
        viewContent.push(`                                value = tuple(values)`);
        viewContent.push(`                        elif isinstance(value, list) and len(value) == 2:`);
        viewContent.push(`                            value = tuple(value)`);
        viewContent.push(`                            `);
        viewContent.push(`                    elif op in ('in', 'notIn'):`);
        viewContent.push(`                        # For in/notIn, check for pipe format first, then try JSON`);
        viewContent.push(`                        if '|' in value:`);
        viewContent.push(`                            value = value.split('|')`);
        viewContent.push(`                        elif isinstance(value, list):`);
        viewContent.push(`                            pass  # Already a list from JSON`);
        viewContent.push(`                    `);
        viewContent.push(`                    # Build Django filter`);
        viewContent.push(`                    filter_kwargs = {f"{field}{django_op}": value}`);
        viewContent.push(`                    q_obj = Q(**filter_kwargs)`);
        viewContent.push(`                    `);
        viewContent.push(`                    # Invert for negative operators`);
        viewContent.push(`                    if op in ('ne', 'notLike', 'notIn'):`);
        viewContent.push(`                        q_obj = ~q_obj`);
        viewContent.push(`                    `);
        viewContent.push(`                    return q_obj`);
        viewContent.push(`                `);
        viewContent.push(`                # If format not recognized, treat as simple equality`);
        viewContent.push(`                parts = field_expr.split('.')`);
        viewContent.push(`                if len(parts) == 2:`);
        viewContent.push(`                    return Q(**{parts[0]: parts[1]})`);
        viewContent.push(`                `);
        viewContent.push(`                return None`);
        viewContent.push(`            `);
        viewContent.push(`            # Process select parameter (fields)`);
        viewContent.push(`            select_fields = request.query_params.get('select', None)`);
        viewContent.push(`            fields = None`);
        viewContent.push(`            if select_fields:`);
        viewContent.push(`                fields = select_fields.split(',')`);
        viewContent.push(`            `);
        viewContent.push(`            # Process include parameter (eager loading)`);
        viewContent.push(`            include_param = request.query_params.get('include', None)`);
        viewContent.push(`            nested_serializers = {}`);
        viewContent.push(`            `);

        viewContent.push(`            if include_param:`);
        viewContent.push(`                # Split by comma to handle multiple includes`);
        viewContent.push(`                includes = [inc.strip() for inc in include_param.split(',')]`);
        viewContent.push(`                prefetch_related = []`);
        viewContent.push(`                select_related = []`);
        viewContent.push(`                `);
        viewContent.push(`                # Fonction pour trouver intelligemment un champ de relation`);
        viewContent.push(`                ${this.findRelationField(className, 'dummy')}`);
        viewContent.push(`                `);
        viewContent.push(`                for include in includes:`);
        viewContent.push(`                    parts = include.split('.')`);
        viewContent.push(`                    field_name = parts[0]`);
        viewContent.push(`                    `);
        viewContent.push(`                    # Trouver intelligemment le champ de relation`);
        viewContent.push(`                    actual_field_name = find_relation_field(${className}, field_name)`);
        viewContent.push(`                    `);
        viewContent.push(`                    if actual_field_name:`);
        viewContent.push(`                        # Utiliser le nom réel du champ trouvé`);
        viewContent.push(`                        field_name = actual_field_name`);
        viewContent.push(`                        nested_serializers[field_name] = True`);
        viewContent.push(`                        `);
        viewContent.push(`                        # Déterminer s'il s'agit d'une relation Many ou One`);
        viewContent.push(`                        try:`);
        viewContent.push(`                            field = ${className}._meta.get_field(field_name)`);
        viewContent.push(`                            if field.is_relation:`);
        viewContent.push(`                                if field.many_to_many or field.one_to_many or field.many_to_one:`);
        viewContent.push(`                                    prefetch_related.append(field_name)`);
        viewContent.push(`                                else:`);
        viewContent.push(`                                    select_related.append(field_name)`);
        viewContent.push(`                            else:`);
        viewContent.push(`                                # Si ce n'est pas une relation directe, utiliser prefetch_related par défaut`);
        viewContent.push(`                                prefetch_related.append(field_name)`);
        viewContent.push(`                        except FieldDoesNotExist:`);
        viewContent.push(`                            # C'est probablement une relation inverse ou un accesseur`);
        viewContent.push(`                            prefetch_related.append(field_name)`);
        viewContent.push(`                    else:`);
        viewContent.push(`                        # Le champ n'a pas été trouvé même avec la recherche intelligente`);
        viewContent.push(`                        logger.warning(f"Field '{field_name}' not found in model ${className} even with intelligent search")`);
        viewContent.push(`                        logger.debug(f"Available fields: {[f.name for f in ${className}._meta.fields]}")`);
        viewContent.push(`                        logger.debug(f"Available relations: {[r.get_accessor_name() for r in ${className}._meta.related_objects]}")`);

        viewContent.push(`            # Process search parameter`);
        viewContent.push(`            search = request.query_params.get('search', None)`);
        viewContent.push(`            if search:`);
        viewContent.push(`                text_fields = [f.name for f in ${className}._meta.fields if isinstance(f, (models.CharField, models.TextField))]`);
        viewContent.push(`                if text_fields:`);
        viewContent.push(`                    queries = [Q(**{f"{field}__icontains": search}) for field in text_fields]`);
        viewContent.push(`                    queryset = queryset.filter(reduce(operator.or_, queries))`);
        viewContent.push(`            `);
        viewContent.push(`            # Process where parameter`);
        viewContent.push(`            where_param = request.query_params.get('where', None)`);
        viewContent.push(`            if where_param:`);
        viewContent.push(`                try:`);
        viewContent.push(`                    # Try to parse as JSON`);
        viewContent.push(`                    where_conditions = json.loads(where_param)`);
        viewContent.push(`                    if isinstance(where_conditions, dict):`);
        viewContent.push(`                        # For each key-value pair, create a condition`);
        viewContent.push(`                        q_objects = []`);
        viewContent.push(`                        for key, value in where_conditions.items():`);
        viewContent.push(`                            if isinstance(value, dict):`);
        viewContent.push(`                                # If value is a dict of operators`);
        viewContent.push(`                                for op, val in value.items():`);
        viewContent.push(`                                    sequelize_expr = f"{key}.{op}.{json.dumps(val)}"`);
        viewContent.push(`                                    q_obj = parse_operator(sequelize_expr)`);
        viewContent.push(`                                    if q_obj:`);
        viewContent.push(`                                        q_objects.append(q_obj)`);
        viewContent.push(`                            else:`);
        viewContent.push(`                                # Simple equality`);
        viewContent.push(`                                q_objects.append(Q(**{key: value}))`);
        viewContent.push(`                        `);
        viewContent.push(`                        if q_objects:`);
        viewContent.push(`                            # Combine all conditions with AND`);
        viewContent.push(`                            queryset = queryset.filter(reduce(operator.and_, q_objects))`);
        viewContent.push(`                    else:`);
        viewContent.push(`                        # If where is a string with format field.op.value`);
        viewContent.push(`                        q_obj = parse_operator(where_param)`);
        viewContent.push(`                        if q_obj:`);
        viewContent.push(`                            queryset = queryset.filter(q_obj)`);
        viewContent.push(`                except json.JSONDecodeError:`);
        viewContent.push(`                    # If where is not valid JSON, try to treat as expression`);
        viewContent.push(`                    q_obj = parse_operator(where_param)`);
        viewContent.push(`                    if q_obj:`);
        viewContent.push(`                        queryset = queryset.filter(q_obj)`);
        viewContent.push(`            `);
        viewContent.push(`            # Process or parameter (list of OR conditions)`);
        viewContent.push(`            or_param = request.query_params.get('or', None)`);
        viewContent.push(`            if or_param:`);
        viewContent.push(`                if ',' in or_param:  # Format simple séparé par des virgules`);
        viewContent.push(`                    or_conditions = or_param.split(',')`);
        viewContent.push(`                    q_objects = []`);
        viewContent.push(`                    for condition in or_conditions:`);
        viewContent.push(`                        q_obj = parse_operator(condition)`);
        viewContent.push(`                        if q_obj:`);
        viewContent.push(`                            q_objects.append(q_obj)`);
        viewContent.push(`                    `);
        viewContent.push(`                    if q_objects:`);
        viewContent.push(`                        # Combine all conditions with OR`);
        viewContent.push(`                        queryset = queryset.filter(reduce(operator.or_, q_objects))`);
        viewContent.push(`                else:`);
        viewContent.push(`                    # Essayer de parser comme JSON, format existant`);
        viewContent.push(`                    try:`);
        viewContent.push(`                        or_conditions = json.loads(or_param)`);
        viewContent.push(`                        if isinstance(or_conditions, list):`);
        viewContent.push(`                            q_objects = []`);
        viewContent.push(`                            for condition in or_conditions:`);
        viewContent.push(`                                if isinstance(condition, str):`);
        viewContent.push(`                                    q_obj = parse_operator(condition)`);
        viewContent.push(`                                    if q_obj:`);
        viewContent.push(`                                        q_objects.append(q_obj)`);
        viewContent.push(`                            `);
        viewContent.push(`                            if q_objects:`);
        viewContent.push(`                                # Combine all conditions with OR`);
        viewContent.push(`                                queryset = queryset.filter(reduce(operator.or_, q_objects))`);
        viewContent.push(`                    except json.JSONDecodeError:`);
        viewContent.push(`                        # Si ce n'est pas un JSON et pas de virgule, essayer comme une seule condition`);
        viewContent.push(`                        q_obj = parse_operator(or_param)`);
        viewContent.push(`                        if q_obj:`);
        viewContent.push(`                            queryset = queryset.filter(q_obj)`);
        viewContent.push(`            `);
        viewContent.push(`            # Process and parameter (list of AND conditions)`);
        viewContent.push(`            and_param = request.query_params.get('and', None)`);
        viewContent.push(`            if and_param:`);
        viewContent.push(`                if ',' in and_param:  # Format simple séparé par des virgules`);
        viewContent.push(`                    and_conditions = and_param.split(',')`);
        viewContent.push(`                    q_objects = []`);
        viewContent.push(`                    for condition in and_conditions:`);
        viewContent.push(`                        q_obj = parse_operator(condition)`);
        viewContent.push(`                        if q_obj:`);
        viewContent.push(`                            q_objects.append(q_obj)`);
        viewContent.push(`                    `);
        viewContent.push(`                    if q_objects:`);
        viewContent.push(`                        # Combine all conditions with AND`);
        viewContent.push(`                        queryset = queryset.filter(reduce(operator.and_, q_objects))`);
        viewContent.push(`                else:`);
        viewContent.push(`                    # Essayer de parser comme JSON, format existant`);
        viewContent.push(`                    try:`);
        viewContent.push(`                        and_conditions = json.loads(and_param)`);
        viewContent.push(`                        if isinstance(and_conditions, list):`);
        viewContent.push(`                            q_objects = []`);
        viewContent.push(`                            for condition in and_conditions:`);
        viewContent.push(`                                if isinstance(condition, str):`);
        viewContent.push(`                                    q_obj = parse_operator(condition)`);
        viewContent.push(`                                    if q_obj:`);
        viewContent.push(`                                        q_objects.append(q_obj)`);
        viewContent.push(`                            `);
        viewContent.push(`                            if q_objects:`);
        viewContent.push(`                                # Combine all conditions with AND`);
        viewContent.push(`                                queryset = queryset.filter(reduce(operator.and_, q_objects))`);
        viewContent.push(`                    except json.JSONDecodeError:`);
        viewContent.push(`                        # Si ce n'est pas un JSON et pas de virgule, essayer comme une seule condition`);
        viewContent.push(`                        q_obj = parse_operator(and_param)`);
        viewContent.push(`                        if q_obj:`);
        viewContent.push(`                            queryset = queryset.filter(q_obj)`);
        viewContent.push(`            `);
        viewContent.push(`            # Process order parameter`);
        viewContent.push(`            order_param = request.query_params.get('order', None)`);
        viewContent.push(`            if order_param:`);
        viewContent.push(`                order_fields = []`);
        viewContent.push(`                for field_order in order_param.split(','):`);
        viewContent.push(`                    parts = field_order.split('|')`);
        viewContent.push(`                    if len(parts) == 2:`);
        viewContent.push(`                        field, direction = parts`);
        viewContent.push(`                        if direction.upper() == 'DESC':`);
        viewContent.push(`                            order_fields.append(F(field).desc())`);
        viewContent.push(`                        else:`);
        viewContent.push(`                            order_fields.append(F(field).asc())`);
        viewContent.push(`                    else:`);
        viewContent.push(`                        # If no direction specified, default to ascending`);
        viewContent.push(`                        order_fields.append(parts[0])`);
        viewContent.push(`                `);
        viewContent.push(`                if order_fields:`);
        viewContent.push(`                    queryset = queryset.order_by(*order_fields)`);
        viewContent.push(`            `);
        viewContent.push(`            # Process limit and offset parameters`);
        viewContent.push(`            limit = request.query_params.get('limit', None)`);
        viewContent.push(`            offset = request.query_params.get('offset', 0)`);
        viewContent.push(`            `);
        viewContent.push(`            if limit:`);
        viewContent.push(`                limit = int(limit)`);
        viewContent.push(`                offset = int(offset)`);
        viewContent.push(`                queryset = queryset[offset:offset + limit]`);
        viewContent.push(`            elif offset:`);
        viewContent.push(`                queryset = queryset[int(offset):]`);
        viewContent.push(`            `);
        viewContent.push(`            # Prepare serializer arguments`);
        viewContent.push(`            serializer_kwargs = {'context': {'request': request, 'include': nested_serializers}}`);
        viewContent.push(`            if fields:`);
        viewContent.push(`                serializer_kwargs['fields'] = fields`);
        viewContent.push(`            `);
        viewContent.push(`            # Serialize and respond`);
        viewContent.push(`            serializer = self.get_serializer(queryset, many=True, **serializer_kwargs)`);
        viewContent.push(`            return Response(serializer.data, status=status.HTTP_200_OK)`);
        viewContent.push(`        `);
        viewContent.push(`        except Exception as e:`);
        viewContent.push(`            logger.error(f"Error in list view: {str(e)}", exc_info=True)`);
        viewContent.push(`            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)`);
        viewContent.push(``);

        // Méthode retrieve avec décorateur swagger_auto_schema et support de include
        viewContent.push(`    @swagger_auto_schema(`);
        viewContent.push(`        tags=['${this.schema}'],`);
        viewContent.push(`        manual_parameters=[`);
        viewContent.push(`            openapi.Parameter(`);
        viewContent.push(`                name='select',`);
        viewContent.push(`                in_=openapi.IN_QUERY,`);
        viewContent.push(`                description='Sélectionner des champs spécifiques (comma-separated)',`);
        viewContent.push(`                type=openapi.TYPE_STRING`);
        viewContent.push(`            ),`);
        viewContent.push(`            openapi.Parameter(`);
        viewContent.push(`                name='include',`);
        viewContent.push(`                in_=openapi.IN_QUERY,`);
        viewContent.push(`                description='Relations à charger en eager loading (séparées par des virgules, ex: relation1,relation2)',`);
        viewContent.push(`                type=openapi.TYPE_STRING`);
        viewContent.push(`            ),`);
        viewContent.push(`        ]`);
        viewContent.push(`    )`);
        viewContent.push(`    def retrieve(self, request, *args, **kwargs):`);
        viewContent.push(`        try:`);
        viewContent.push(`            # Process include parameter (eager loading)`);
        viewContent.push(`            include_param = request.query_params.get('include', None)`);
        viewContent.push(`            nested_serializers = {}`);
        viewContent.push(`            `);
        viewContent.push(`            # Récupérer le queryset de base`);
        viewContent.push(`            queryset = self.get_queryset()`);
        viewContent.push(`            `);
        viewContent.push(`            if include_param:`);
        viewContent.push(`                # Split by comma to handle multiple includes`);
        viewContent.push(`                includes = [inc.strip() for inc in include_param.split(',')]`);
        viewContent.push(`                prefetch_related = []`);
        viewContent.push(`                select_related = []`);
        viewContent.push(`                `);
        viewContent.push(`                # Fonction pour trouver intelligemment un champ de relation`);
        viewContent.push(`                ${this.findRelationField(className, 'dummy')}`);
        viewContent.push(`                `);
        viewContent.push(`                for include in includes:`);
        viewContent.push(`                    parts = include.split('.')`);
        viewContent.push(`                    field_name = parts[0]`);
        viewContent.push(`                    `);
        viewContent.push(`                    # Trouver intelligemment le champ de relation`);
        viewContent.push(`                    actual_field_name = find_relation_field(${className}, field_name)`);
        viewContent.push(`                    `);
        viewContent.push(`                    if actual_field_name:`);
        viewContent.push(`                        # Utiliser le nom réel du champ trouvé`);
        viewContent.push(`                        field_name = actual_field_name`);
        viewContent.push(`                        nested_serializers[field_name] = True`);
        viewContent.push(`                        `);
        viewContent.push(`                        # Déterminer s'il s'agit d'une relation Many ou One`);
        viewContent.push(`                        try:`);
        viewContent.push(`                            field = ${className}._meta.get_field(field_name)`);
        viewContent.push(`                            if field.is_relation:`);
        viewContent.push(`                                if field.many_to_many or field.one_to_many or field.many_to_one:`);
        viewContent.push(`                                    prefetch_related.append(field_name)`);
        viewContent.push(`                                else:`);
        viewContent.push(`                                    select_related.append(field_name)`);
        viewContent.push(`                            else:`);
        viewContent.push(`                                # Si ce n'est pas une relation directe, utiliser prefetch_related par défaut`);
        viewContent.push(`                                prefetch_related.append(field_name)`);
        viewContent.push(`                        except FieldDoesNotExist:`);
        viewContent.push(`                            # C'est probablement une relation inverse ou un accesseur`);
        viewContent.push(`                            prefetch_related.append(field_name)`);
        viewContent.push(`                    else:`);
        viewContent.push(`                        # Le champ n'a pas été trouvé même avec la recherche intelligente`);
        viewContent.push(`                        logger.warning(f"Field '{field_name}' not found in model ${className} even with intelligent search")`);
        viewContent.push(`                        logger.debug(f"Available fields: {[f.name for f in ${className}._meta.fields]}")`);
        viewContent.push(`                        logger.debug(f"Available relations: {[r.get_accessor_name() for r in ${className}._meta.related_objects]}")`);
        viewContent.push(`                `);
        viewContent.push(`                # Appliquer les optimisations au queryset`);
        viewContent.push(`                if select_related:`);
        viewContent.push(`                    queryset = queryset.select_related(*select_related)`);
        viewContent.push(`                if prefetch_related:`);
        viewContent.push(`                    queryset = queryset.prefetch_related(*prefetch_related)`);
        viewContent.push(`            `);
        viewContent.push(`            # Mettre à jour self.queryset pour que get_object() utilise ce queryset optimisé`);
        viewContent.push(`            self.queryset = queryset`);
        viewContent.push(`            `);
        viewContent.push(`            # Maintenant récupérer l'objet avec le queryset optimisé`);
        viewContent.push(`            instance = self.get_object()`);
        viewContent.push(`            `);
        viewContent.push(`            # Process select parameter (fields)`);
        viewContent.push(`            select_fields = request.query_params.get('select', None)`);
        viewContent.push(`            fields = None`);
        viewContent.push(`            if select_fields:`);
        viewContent.push(`                fields = select_fields.split(',')`);
        viewContent.push(`            `);
        viewContent.push(`            # Prepare serializer arguments`);
        viewContent.push(`            serializer_kwargs = {'context': {'request': request, 'include': nested_serializers}}`);
        viewContent.push(`            if fields:`);
        viewContent.push(`                serializer_kwargs['fields'] = fields`);
        viewContent.push(`            `);
        viewContent.push(`            # Serialize and respond`);
        viewContent.push(`            serializer = self.get_serializer(instance, **serializer_kwargs)`);
        viewContent.push(`            return Response(serializer.data, status=status.HTTP_200_OK)`);
        viewContent.push(`        except ${className}.DoesNotExist:`);
        viewContent.push(`            return Response({"error": "${className} non trouvé"}, status=status.HTTP_404_NOT_FOUND)`);
        viewContent.push(`        except Exception as e:`);
        viewContent.push(`            logger.error(f"Error in retrieve view: {str(e)}", exc_info=True)`);
        viewContent.push(`            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)`);
        viewContent.push(``);

        // Si ce n'est pas une vue en lecture seule, ajouter les méthodes supplémentaires
        if (!isView) {
          // Méthode create avec décorateur swagger_auto_schema
          viewContent.push(`    @swagger_auto_schema(tags=['${this.schema}'])`);
          viewContent.push(`    def create(self, request, *args, **kwargs):`);
          viewContent.push(`        return super().create(request, *args, **kwargs)`);
          viewContent.push(``);

          // Méthode update avec décorateur swagger_auto_schema
          viewContent.push(`    @swagger_auto_schema(`);
          viewContent.push(`        tags=['${this.schema}'],`);
          viewContent.push(`        manual_parameters=[`);
          viewContent.push(`            openapi.Parameter(`);
          viewContent.push(`                name='include',`);
          viewContent.push(`                in_=openapi.IN_QUERY,`);
          viewContent.push(`                description='Relations à inclure dans la réponse',`);
          viewContent.push(`                type=openapi.TYPE_STRING`);
          viewContent.push(`            ),`);
          viewContent.push(`        ]`);
          viewContent.push(`    )`);
          viewContent.push(`    def update(self, request, *args, **kwargs):`);
          viewContent.push(`        response = super().update(request, *args, **kwargs)`);
          viewContent.push(`        `);
          viewContent.push(`        # Process include parameter if needed for response`);
          viewContent.push(`        include_param = request.query_params.get('include', None)`);
          viewContent.push(`        if include_param and status.is_success(response.status_code):`);
          viewContent.push(`            instance = self.get_object()`);
          viewContent.push(`            nested_serializers = {}`);
          viewContent.push(`            `);
          viewContent.push(`            for include in include_param.split(','):`);
          viewContent.push(`                field_name = include.strip().split('.')[0]`);
          viewContent.push(`                nested_serializers[field_name] = True`);
          viewContent.push(`                `);
          viewContent.push(`            serializer = self.get_serializer(instance, context={'include': nested_serializers})`);
          viewContent.push(`            return Response(serializer.data, status=response.status_code)`);
          viewContent.push(`        `);
          viewContent.push(`        return response`);
          viewContent.push(``);

          // Méthode destroy avec décorateur swagger_auto_schema
          viewContent.push(`    @swagger_auto_schema(tags=['${this.schema}'])`);
          viewContent.push(`    def destroy(self, request, *args, **kwargs):`);
          viewContent.push(`        return super().destroy(request, *args, **kwargs)`);
          viewContent.push(``);

          // Méthode partial_update (PATCH) avec décorateur swagger_auto_schema
          viewContent.push(`    @swagger_auto_schema(`);
          viewContent.push(`        tags=['${this.schema}'],`);
          viewContent.push(`        request_body=${className}Serializer,`);
          viewContent.push(`        responses={`);
          viewContent.push(`            200: ${className}Serializer,`);
          viewContent.push(`            201: ${className}Serializer`);
          viewContent.push(`        },`);
          viewContent.push(`        manual_parameters=[`);
          viewContent.push(`            openapi.Parameter(`);
          viewContent.push(`                name='include',`);
          viewContent.push(`                in_=openapi.IN_QUERY,`);
          viewContent.push(`                description='Relations à inclure dans la réponse',`);
          viewContent.push(`                type=openapi.TYPE_STRING`);
          viewContent.push(`            ),`);
          viewContent.push(`        ]`);
          viewContent.push(`    )`);
          viewContent.push(`    def partial_update(self, request, *args, **kwargs):`);
          viewContent.push(`        try:`);
          viewContent.push(`            data = request.data`);
          viewContent.push(`            `);
          viewContent.push(`            if 'id' not in data:`);
          viewContent.push(`                return Response(`);
          viewContent.push(`                    {"error": "L'ID est requis pour l'opération upsert"},`);
          viewContent.push(`                    status=status.HTTP_400_BAD_REQUEST`);
          viewContent.push(`                )`);
          viewContent.push(`            `);
          viewContent.push(`            # Process include parameter for the response`);
          viewContent.push(`            include_param = request.query_params.get('include', None)`);
          viewContent.push(`            nested_serializers = {}`);
          viewContent.push(`            `);
          viewContent.push(`            if include_param:`);
          viewContent.push(`                for include in include_param.split(','):`);
          viewContent.push(`                    field_name = include.strip().split('.')[0]`);
          viewContent.push(`                    nested_serializers[field_name] = True`);
          viewContent.push(`            `);
          viewContent.push(`            try:`);
          viewContent.push(`                instance = self.queryset.get(id=data['id'])`);
          viewContent.push(`                serializer = self.get_serializer(`);
          viewContent.push(`                    instance,`);
          viewContent.push(`                    data=data,`);
          viewContent.push(`                    partial=True,`);
          viewContent.push(`                    context={'include': nested_serializers}`);
          viewContent.push(`                )`);
          viewContent.push(`                serializer.is_valid(raise_exception=True)`);
          viewContent.push(`                serializer.save()`);
          viewContent.push(`                status_code = status.HTTP_200_OK`);
          viewContent.push(`            except ${className}.DoesNotExist:`);
          viewContent.push(`                serializer = self.get_serializer(`);
          viewContent.push(`                    data=data,`);
          viewContent.push(`                    context={'include': nested_serializers}`);
          viewContent.push(`                )`);
          viewContent.push(`                serializer.is_valid(raise_exception=True)`);
          viewContent.push(`                serializer.save()`);
          viewContent.push(`                status_code = status.HTTP_201_CREATED`);
          viewContent.push(`            `);
          viewContent.push(`            return Response(serializer.data, status=status_code)`);
          viewContent.push(`            `);
          viewContent.push(`        except Exception as e:`);
          viewContent.push(`            logger.error(f"Error in partial_update: {str(e)}", exc_info=True)`);
          viewContent.push(`            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)`);
          viewContent.push(``);
        }
      });

      // Écriture du fichier de vues
      await fs.writeFile(viewFile, viewContent.join("\n"));
      console.log(`✨ Views générées : ${viewFile}`);

      // Génération des URLs
      const initFile = path.join(this.outputDir, "__init__.py");
      let initContent = [
        "from django.urls import path",
        `from .views.${this.schema}_views import ${[...apiTables, ...apiViews]
          .map(t => this.formatClassName(t) + "ViewSet")
          .join(", ")}`,
        "",
        "urlpatterns = [",
      ];

      [...apiTables, ...apiViews].forEach(item => {
        const className = this.formatClassName(item);
        const endpoint = `db/models/${this.schema}/${item.toLowerCase()}`;

        if (this.views.includes(item)) {
          // Pour les vues (lecture seule)
          initContent.push(
            `    path('${endpoint}/', ${className}ViewSet.as_view({'get': 'list'}), name='${this.schema}-${item}-list'),`,
            `    path('${endpoint}/<int:pk>/', ${className}ViewSet.as_view({'get': 'retrieve'}), name='${this.schema}-${item}-detail'),`
          );
        } else {
          // Pour les tables (CRUD complet)
          initContent.push(
            `    path('${endpoint}/', ${className}ViewSet.as_view({`,
            `        'get': 'list',`,
            `        'post': 'create',`,
            `        'patch': 'partial_update'`,
            `    }), name='${this.schema}-${item}-list'),`,
            `    path('${endpoint}/<int:pk>/', ${className}ViewSet.as_view({`,
            `        'get': 'retrieve',`,
            `        'put': 'update',`,
            `        'patch': 'partial_update',`,
            `        'delete': 'destroy'`,
            `    }), name='${this.schema}-${item}-detail'),`
          );
        }
      });

      initContent.push("]");
      await fs.writeFile(initFile, initContent.join("\n"));
      this.cache.push({
        schema: this.schema,
        type: "urls",
        path: initFile,
        isApiTable: true
      });
      console.log(`✨ URLs générées : ${initFile}`);

      return this.cache;
    }
  }

  // Modifier le code dans generateFiles pour utiliser api_tables
  async function generateFiles(outputDir = params.dir.root + "/backend/" + PRJ_NAME + "/models") {
    await fs.mkdir(outputDir, { recursive: true });

    console.log("🔍 Analyse de la base de données...");
    const schemas = await getSchemas();
    console.log(`📁 Schémas trouvés : ${schemas.join(", ")}`);

    // Construire le graphe de dépendances
    const dependencyGraph = await buildDependencyGraph(schemas);

    // Obtenir l'ordre optimal de génération
    const generationOrder = getGenerationOrder(dependencyGraph);
    console.log('->', generationOrder);

    // Identifier les dépendances circulaires
    const cyclicDependencies = resolveCyclicDependencies(dependencyGraph, generationOrder);


    const modelsDir = path.join(outputDir, "models");
    const serializersDir = path.join(outputDir, "serializers");
    const viewsDir = path.join(outputDir, "views");
    await Promise.all([
      fs.mkdir(modelsDir, { recursive: true }),
      fs.mkdir(serializersDir, { recursive: true }),
      fs.mkdir(viewsDir, { recursive: true }),
    ]);

    let MODELS_CACHE = [];
    let urlPatterns = [];
    let imports = new Set();

    for (const schema of generationOrder) {
      const tables = await getTables(schema);
      const views = await getViews(schema);

      // Vérifier si ce schéma a des dépendances circulaires
      const hasCyclicDeps = cyclicDependencies.has(schema);

      if (hasCyclicDeps) {
        const circularWith = [...cyclicDependencies.get(schema)].join(', ');
        console.warn(`⚠️ Le schéma ${schema} a des dépendances circulaires avec: ${circularWith}`);
        console.warn(`⚠️ Utilisation des références par chaîne pour toutes les relations de ce schéma`);
      }

      // Fonction utilitaire pour formater les noms de classe avec préfixe du schéma
      const formatClassName = (tableName) => {
        const schemaPrefix = schema.charAt(0).toUpperCase() + schema.slice(1);
        const tableCapitalized = tableName.charAt(0).toUpperCase() + tableName.slice(1);
        return `${schemaPrefix}${tableCapitalized}`;
      };

      // Générer les modèles
      const modelCreator = new CreateModel(outputDir, schema, api_tables);
      for (const table of tables) await modelCreator.generate(table, false);
      for (const view of views) await modelCreator.generate(view, true);
      MODELS_CACHE = MODELS_CACHE.concat(await modelCreator.save());

      // Générer les sérialiseurs
      const serializerCreator = new CreateSerializers(outputDir, schema, tables, views, api_tables);
      MODELS_CACHE = MODELS_CACHE.concat(await serializerCreator.generate());

      // Générer les vues et accumuler les URLs
      const viewCreator = new CreateView(outputDir, schema, tables, views, api_tables);
      const cache = await viewCreator.generate();
      MODELS_CACHE = MODELS_CACHE.concat(cache);

      // Accumuler les imports et URLs
      const apiTables = tables.filter(table => viewCreator.isApiTable(table));
      const apiViews = views.filter(view => viewCreator.isApiTable(view));

      if (apiTables.length > 0 || apiViews.length > 0) {
        imports.add(`from .views.${schema}_views import ${[...apiTables, ...apiViews]
          .map(t => formatClassName(t) + "ViewSet")
          .join(", ")}`);
      }

      [...apiTables, ...apiViews].forEach(item => {
        const className = formatClassName(item);
        const endpoint = `models/${schema}/${item.toLowerCase()}`;

        if (views.includes(item)) {
          urlPatterns.push(`    path('${endpoint}', ${className}ViewSet.as_view({'get': 'list'}), name='${schema}-${item}-list'),`);
        } else {
          urlPatterns.push(
            `    path('${endpoint}', ${className}ViewSet.as_view({`,
            `        'get': 'list',`,
            `        'post': 'create',`,
            `        'patch': 'partial_update',`,
            `        'put': 'update',`,
            `        'delete': 'destroy'`,
            `    }), name='${schema}-${item}-list'),`
          );
        }
      });
    }

    // Écrire __init__.py une seule fois avec un format correct
    const initFile = path.join(outputDir, "__init__.py");

    // Construire le contenu correctement formaté
    let initFileContent = ["from django.urls import path"];

    // Ajouter les imports triés
    Array.from(imports).sort().forEach(importStatement => {
      initFileContent.push(importStatement);
    });

    // Ajouter la ligne vide et commencer urlpatterns
    initFileContent.push("");
    initFileContent.push("urlpatterns = [");

    // Ajouter toutes les entrées d'URL
    urlPatterns.forEach(pattern => {
      initFileContent.push(pattern);
    });

    // Fermer la liste
    initFileContent.push("]");

    // Écrire le fichier
    await fs.writeFile(initFile, initFileContent.join("\n"));
    console.log(`✨ URLs générées : ${initFile}`);

    await fs.writeFile(MODELS_CACHE_DIR + '/models.cache', JSON.stringify(MODELS_CACHE, null, 2));
  }

  async function main() {
    console.log("🚀 Démarrage du générateur d'API Django REST...");
    try {
      await generateFiles();
      console.log("\n✅ Génération terminée avec succès !");

    } catch (e) {
      console.error(`\n❌ Une erreur est survenue : ${e.message}`);
      throw e;
    } finally {
      await pool.end();
    }
  }
  main();
};