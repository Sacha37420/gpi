module.exports = (args, params) => {
  const fs = require('fs');
  const path = require('path');
  const { Sequelize } = require('sequelize');
  const ora = require('ora');

  const toPascalCase = (str) => {
    return str
      .replace(/\w+/g, function (word) {
        return word.charAt(0).toUpperCase() + word.slice(1).toLowerCase();
      })
      .replace(/_([a-z])/g, function (g) {
        return g[1].toUpperCase();
      });
  };

  const pgToJavaMapping = {
    'character varying': 'String',
    varchar: 'String',
    text: 'String',
    character: 'String',
    char: 'String',
    bigint: 'Long',
    smallint: 'Short',
    integer: 'Integer',
    int: 'Integer',
    'double precision': 'Double',
    real: 'Float',
    boolean: 'Boolean',
    bytea: 'byte[]',
    timestamp: 'Timestamp',
    'timestamp without time zone': 'Timestamp',
    'timestamp with time zone': 'OffsetDateTime',
    date: 'LocalDate',
    time: 'LocalTime',
    'time without time zone': 'LocalTime',
    'time with time zone': 'OffsetTime',
    numeric: 'BigDecimal',
    decimal: 'BigDecimal',
    json: 'String',
    jsonb: 'String',
    uuid: 'UUID',
    cidr: 'String',
    inet: 'String',
    macaddr: 'String',
    macaddr8: 'String',
    point: 'PGpoint',
    line: 'String',
    lseg: 'String',
    box: 'String',
    path: 'String',
    polygon: 'String',
    circle: 'String',
    interval: 'Duration',
    bit: 'BitSet',
    'bit varying': 'BitSet',
    varbit: 'BitSet',
    tsvector: 'String',
    tsquery: 'String',
    oid: 'Long',
    xid: 'Long',
    cid: 'Long',
    pg_lsn: 'Long',
    txid_snapshot: 'String',
    int2vector: 'String',
    pg_ddl_command: 'String',
    void: 'Void',
    event_trigger: 'String',
    pg_snapshot: 'String',
    regproc: 'String',
    regprocedure: 'String',
    regoper: 'String',
    regoperator: 'String',
    regclass: 'String',
    regtype: 'String',
    regrole: 'String',
    regnamespace: 'String',
    regconfig: 'String',
    regdictionary: 'String',
  };

  const getTableComposition = async (schemaName, tb) => {
    let query = `
    WITH primary_keys AS (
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
        fk.foreign_column_name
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
    WHERE 
        a.attnum > 0 
        AND NOT a.attisdropped 
        AND tbl.table_schema = :schemaName
        AND tbl.table_type = 'BASE TABLE'
        AND tbl.table_name= :tb
    ORDER BY 
        tbl.table_name, 
        a.attname;
      `;
    const sch = schemaName.toLowerCase();
    try {
      const result = await sequelize.query(query, {
        replacements: { schemaName: sch, tb },
        type: Sequelize.QueryTypes.SELECT,
      });

      return result;
    } catch (error) {
      console.error('Failed to fetch table composition:', error);
    }
  };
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
  require('dotenv').config({
    path: `${params.dir.cadriciel}/.store/.env`,
  });

  const uri = process.env.SPRING_DATASOURCE_URL.replace(
    'jdbc:postgresql://',
    'postgres://' +
      process.env.SPRING_DATASOURCE_USERNAME +
      ':' +
      process.env.SPRING_DATASOURCE_PASSWORD +
      '@'
  );
  const sequelize = new Sequelize(uri, {
    logging: false,
  });

  const dir = params.dir.root + '/backend';
  const data_dir = fs.readdirSync(dir);
  const commondir = 'main/java/fr/cerema/dsi';
  const commondot = commondir.replace(/\//g, '.').split('main.java.')[1];
  let data = data_dir.find((item) => item.includes('-data'));
  const schema = data.split('-data')[0];

  if (args.length == 0)
    return console.log("\nLe nom de l'objet est manquant\n");

  const ObjectName = toPascalCase(args[0]);

  const persistence_dir = path.resolve(
    `${params.dir.root}/backend/${schema}-persistance/src/${commondir}/${schema}/repositories`
  );
  const metier_dir = path.resolve(
    `${params.dir.root}/backend/${schema}-metier/src/${commondir}/${schema}/services`
  );
  const metier_impl_dir = path.resolve(
    `${params.dir.root}/backend/${schema}-metier/src/${commondir}/${schema}/services/impl`
  );
  const presentation_dir = path.resolve(
    `${params.dir.root}/backend/${schema}-presentation/src/${commondir}/${schema}/`
  );

  const metier_filename =
    metier_dir + '/' + toPascalCase(ObjectName) + 'Service.java';
  const metier_impl_filename =
    metier_impl_dir + '/' + toPascalCase(ObjectName) + 'ServiceImpl.java';

  const repository_filename =
    persistence_dir + '/' + toPascalCase(ObjectName) + 'Repository.java';

  const spinner = ora("Suppression de l'API pour " + args[0]).start();
  getTableComposition(schema, args[0]).then((result) => {
    if (result.length == 0) {
      spinner.fail('La table ' + args[0] + " n'existe pas");
      return sequelize.close();
    }

    const dto_filename =
      presentation_dir + '/dto/' + toPascalCase(ObjectName) + 'DTO.java';
    const mapper_filename =
      presentation_dir + '/mapper/' + toPascalCase(ObjectName) + 'Mapper.java';
    const controller_filename =
      presentation_dir +
      '/controllers/' +
      toPascalCase(ObjectName) +
      'Controller.java';

    try {
      fs.unlinkSync(repository_filename);
      fs.unlinkSync(metier_filename);
      fs.unlinkSync(metier_impl_filename);
      fs.unlinkSync(dto_filename);
      fs.unlinkSync(mapper_filename);
      fs.unlinkSync(controller_filename);
    } catch (e) {
      spinner.fail("Le mapping objet n'existe pas");
      sequelize.close();
      return console.log(e);
    }
    sequelize.close();
    return spinner.succeed('Suppression de ' + args[0] + ' effectuée.');
  });
};
