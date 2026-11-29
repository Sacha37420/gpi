module.exports = (args, params) => {
  /**
   * generate reverse engineering
   */

  const fs = require('fs');

  const { Sequelize } = require('sequelize');
  const exec = require('child_process').exec;
  const ora = require('ora');
  const path = require('path');
  const chalk = require('chalk-v2');
  try {
    var SETUP = fs.readFileSync(
      `${params.dir.cadriciel}/.store/.uuid`,
      'utf-8'
    );
  } catch (e) {
    console.log(
      chalk.bold('  [ENV] ') +
        chalk.red(" Votre environnement n'est pas démarré.")
    );
    return process.exit(1);
  }
  const dir = params.dir.root + '/backend';
  const data_dir = fs.readdirSync(dir);

  const dockerPath = `${params.dir.root}/docker/${SETUP}`;
  require('dotenv').config({ path: dockerPath + '/.env' });

  const uri = `postgres://${process.env.POSTGRES_USER}:${process.env.POSTGRES_PASSWORD}@127.0.0.1:${process.env.POSTGRES_DEV_PORT}/${process.env.POSTGRES_DB}`;

  let data = data_dir.find((item) => item.includes('-data'));
  const schema = data.split('-data')[0];

  const sequelize = new Sequelize(uri, {
    logging: false,
  });

  const getTableComposition = async (schemaName) => {
    let query = `WITH primary_keys AS (
        SELECT 
            kcu.table_name,
            kcu.column_name
        FROM 
            information_schema.table_constraints tc
        JOIN 
            information_schema.key_column_usage kcu 
            ON tc.constraint_name = kcu.constraint_name
        WHERE 
            tc.constraint_type = 'PRIMARY KEY'
            AND tc.table_schema = :schemaName
    ),
    
    foreign_keys AS (
        SELECT
            kcu.table_name,
            kcu.column_name,
            ccu.table_name AS foreign_table_name,
            ccu.column_name AS foreign_column_name
        FROM
            information_schema.table_constraints tc
        JOIN 
            information_schema.key_column_usage kcu 
            ON tc.constraint_name = kcu.constraint_name
        JOIN 
            information_schema.constraint_column_usage ccu 
            ON tc.constraint_name = ccu.constraint_name
        WHERE 
            tc.constraint_type = 'FOREIGN KEY'
            AND tc.table_schema = :schemaName
    ),
    sequence_info AS (
      SELECT
          schemaname AS sequence_schema,
          sequencename AS sequence_name,
          increment_by AS allocation_size
      FROM
          pg_sequences
    )
    
    SELECT 
        tbl.table_schema,
        tbl.table_name,
        a.attname AS field_name,
        format_type(a.atttypid, a.atttypmod) AS data_type,
        CASE 
            WHEN pk.column_name IS NOT NULL THEN 'YES' 
            ELSE 'NO' 
        END AS is_primary_key,
        fk.foreign_table_name,
        fk.foreign_column_name,
        seq.sequence_name,
        seq.allocation_size,
        CASE 
            WHEN a.attnotnull THEN 'YES' 
            ELSE 'NO' 
        END AS is_required  -- This column indicates if the field is required or not
    FROM 
        information_schema.tables tbl
    JOIN 
        pg_attribute a 
        ON tbl.table_name::regclass = a.attrelid
    LEFT JOIN 
        primary_keys pk 
        ON tbl.table_name = pk.table_name AND a.attname = pk.column_name
    LEFT JOIN
        foreign_keys fk
        ON tbl.table_name = fk.table_name AND a.attname = fk.column_name
    LEFT JOIN 
        sequence_info seq 
        ON SPLIT_PART(pg_get_serial_sequence(tbl.table_name, a.attname), '.', 2) = seq.sequence_name 
        AND SPLIT_PART(pg_get_serial_sequence(tbl.table_name, a.attname), '.', 1) = seq.sequence_schema
    WHERE 
        a.attnum > 0 
        AND NOT a.attisdropped 
        AND tbl.table_schema = :schemaName
        AND tbl.table_type = 'BASE TABLE'
        AND tbl.table_name not in ('flyway_schema_history')
    ORDER BY 
        tbl.table_name, 
        a.attname;`;
    try {
      const result = await sequelize.query(query, {
        replacements: { schemaName },
        type: Sequelize.QueryTypes.SELECT,
      });
      return result;
    } catch (error) {
      console.error('Failed to fetch table composition:', error);
    }
  };

  async function describeDatabaseTables() {
    const results = await getTableComposition(schema);

    // Organize results by tables
    const tables = {};
    for (const row of results) {
      if (!tables[row.table_name]) {
        tables[row.table_name] = {
          fields: [],
          foreignKeys: [],
        };
      }

      tables[row.table_name].fields.push({
        name: row.field_name,
        type: row.data_type,
        isPrimaryKey: row.is_primary_key === 'YES',
        isRequired: row.is_required === 'YES',
      });

      if (row.foreign_table_name) {
        tables[row.table_name].foreignKeys.push({
          field: row.field_name,
          references: {
            table: row.foreign_table_name,
            field: row.foreign_column_name,
          },
        });
      }
    }

    // Generate description
    let description = '';
    for (const [tableName, tableInfo] of Object.entries(tables)) {
      description += `I have a table: ${tableName}. `;
      description += `The ${tableName} table has columns `;
      const fieldsDescriptions = tableInfo.fields.map((field) => {
        return `${field.name} (Type: ${field.type}${
          field.isPrimaryKey ? ', Primary Key' : ''
        }${field.isRequired ? ', Required' : ''})`;
      });
      description += fieldsDescriptions.join(', ') + '. ';

      if (tableInfo.foreignKeys.length > 0) {
        const fkDescriptions = tableInfo.foreignKeys.map((fk) => {
          return `The ${fk.field} in the ${tableName} table is a foreign key referencing the ${fk.references.field} column in the ${fk.references.table} table.`;
        });
        description += fkDescriptions.join(' ') + ' ';
      }
    }

    return description;
  }

  function buildCreateTableCommand(tableInfo) {
    const tables = {};

    tableInfo.forEach((column) => {
      const { table_name, field_name, data_type, is_primary_key } = column;

      if (!tables[table_name]) {
        tables[table_name] = {
          columns: [],
          primaryKeys: [],
          foreignKeys: [],
        };
      }

      tables[table_name].columns.push(`${field_name} ${data_type}`);
      if (is_primary_key === 'YES') {
        tables[table_name].primaryKeys.push(field_name);
      }
    });

    const createTableCommands = [];
    for (const [tableName, table] of Object.entries(tables)) {
      let command = `CREATE TABLE ${tableName} (\n`;
      command += `  ${table.columns.join(',\n  ')}`;
      if (table.primaryKeys.length > 0) {
        command += `,\n  PRIMARY KEY (${table.primaryKeys.join(', ')})`;
      }
      command += `\n);`;
      createTableCommands.push(command);
    }

    return createTableCommands;
  }

  // Function to build the ALTER TABLE command for foreign keys
  function buildAlterTableCommand(tableInfo) {
    const alterTableCommands = [];

    tableInfo.forEach((column) => {
      const {
        table_name,
        field_name,
        foreign_table_name,
        foreign_column_name,
      } = column;

      if (foreign_table_name && foreign_column_name) {
        const command = `ALTER TABLE ${table_name} ADD FOREIGN KEY (${field_name}) REFERENCES ${foreign_table_name}(${foreign_column_name});`;
        alterTableCommands.push(command);
      }
    });

    return alterTableCommands;
  }

  const getSchema = async (cb) => {
    const description = await describeDatabaseTables();
    const createtb = await buildCreateTableCommand(
      await getTableComposition(schema)
    );
    const altertb = await buildAlterTableCommand(
      await getTableComposition(schema)
    );
    describeDatabaseTables().then((description) => {
      cb(description, createtb, altertb);
    });
  };

  return { getSchema };
};
