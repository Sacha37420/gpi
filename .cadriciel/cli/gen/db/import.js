module.exports = (args, params) => {
  const axios = require('axios');
  const path = require('path');
  const ora = require('ora');
  const chalk = require('chalk-v2');
  const prompts = require('prompts');
  const Sequelize = require('sequelize');
  const fs = require('fs');
  const { map } = require('rxjs');

  var nameMapping = {};
  var typeMapping = {};
  var mapTypes = {};
  var sChoices = [];
  var sTypes = [];
  var AUTOMATIC = false;

  try {
    var SETUP = fs.readFileSync(
      `${__dirname}/../../../../.store/.uuid`,
      'utf-8'
    );
  } catch (e) {
    console.log(
      chalk.bold('  [ENV] ') +
        chalk.red(" Votre environnement n'est pas démarré.")
    );
    return process.exit(1);
  }

  var IMPORT_DIR = `${__dirname}/../../../../../db/imports`;
  var IMPORT_SESSION_FILENAME = '';
  var IMPORT_SESSION = {};

  try {
    fs.mkdirSync(IMPORT_DIR);
  } catch (e) {}

  require('dotenv').config({
    path: `${__dirname}/../../../../../docker/${SETUP}/.env`,
  });

  const dir = __dirname + '/../../../../../backend';
  const data_dir = fs.readdirSync(dir);
  let data = data_dir.find((item) => item.includes('-data'));
  const schema = data.split('-data')[0];

  const uri = `postgres://${process.env.POSTGRES_USER}:${process.env.POSTGRES_PASSWORD}@127.0.0.1:${process.env.POSTGRES_DEV_PORT}/${process.env.POSTGRES_DB}`;
  const sequelize = new Sequelize(uri, {
    logging: false,
  });

  const RESERVED_KEYWORDS = new Set([
    // Cette liste est un sous-ensemble des mots-clés réservés de PostgreSQL.
    // Vous pouvez ajouter d'autres mots-clés au besoin.
    'ALL',
    'AND',
    'ANY',
    'AS',
    'ASC',
    'BETWEEN',
    'CASE',
    'CAST',
    'CHECK',
    'COLLATE',
    'COLUMN',
    'CREATE',
    'DEFAULT',
    'DELETE',
    'DESC',
    'DISTINCT',
    'DO',
    'ELSE',
    'END',
    'EXCEPT',
    'EXISTS',
    'FOR',
    'FROM',
    'GROUP',
    'HAVING',
    'IN',
    'INSERT',
    'INTERSECT',
    'INTO',
    'IS',
    'JOIN',
    'LIKE',
    'LIMIT',
    'NOT',
    'NULL',
    'OFFSET',
    'ON',
    'OR',
    'ORDER',
    'PRIMARY',
    'REFERENCES',
    'RETURNING',
    'SELECT',
    'SET',
    'TABLE',
    'THEN',
    'TO',
    'UNION',
    'UNIQUE',
    'UPDATE',
    'USING',
    'VALUES',
    'WHERE',
    'WITH',
  ]);

  const sanitizeFieldName = (fieldName) => {
    // Convertir le nom du champ en une chaîne qui ne contient que des lettres, des chiffres et des tirets bas
    let sanitized = fieldName.replace(/[^a-zA-Z0-9_]/g, '_');

    // S'assurer qu'il commence par une lettre ou un tiret bas
    if (!sanitized.match(/^[a-zA-Z_]/)) {
      sanitized = '_' + sanitized;
    }

    // Vérifiez si le nom du champ est un mot-clé réservé
    if (RESERVED_KEYWORDS.has(sanitized.toUpperCase())) {
      sanitized = '_' + sanitized;
    }

    // Tronquer à 63 caractères
    sanitized = sanitized.substr(0, 63);

    return sanitized;
  };

  const postgresTypes = [
    // Types numériques
    'smallint', // Entier court signé (16 bits)
    'integer', // Entier signé (32 bits)
    'bigint', // Entier long signé (64 bits)
    'decimal', // Nombre à virgule flottante avec précision
    'numeric', // Alias pour decimal
    'real', // Nombre à virgule flottante (6 chiffres décimaux)
    'double precision', // Nombre à virgule flottante (15 chiffres décimaux)
    'serial', // Entier auto-incrémenté

    // Types caractères
    'char', // Caractère (taille fixe)
    'varchar', // Caractère (taille variable)
    'text', // Texte de taille variable

    // Types date et heure
    'timestamp', // Date et heure (sans fuseau horaire)
    'date', // Date (sans heure)
    'time', // Heure (sans date)
    'interval', // Durée

    // Types booléens
    'boolean', // Booléen (true, false)

    // Types binaires
    'bytea', // Tableau d'octets

    // Types géométriques
    'point', // Point
    'line', // Ligne
    'lseg', // Segment de ligne
    'box', // Boîte rectangulaire
    'path', // Chemin fermé ou ouvert
    'polygon', // Polygone
    'circle', // Cercle

    // Types de données JSON
    'json', // JSON (texte)
    'jsonb', // JSON (format binaire)

    // Types PostGIS pour la géomatique
    'geometry', // Géométrie (point, ligne, polygone...)
    'geography', // Géographie (pour des calculs sur la sphère terrestre)
  ];

  module.exports = async (args) => {
    const fs = require('fs');
    const Papa = require('papaparse');
    const chalk = require('chalk-v2');

    const detectPostgresType = (values) => {
      if (values.every((value) => /^-?\d+$/.test(value))) {
        const max = Math.max(...values.map(Number));
        if (max <= 2147483647 && max >= -2147483648) {
          return 'integer';
        } else {
          return 'bigint';
        }
      } else if (values.every((value) => /^-?\d+\.\d+$/.test(value))) {
        return 'double precision';
      } else if (values.every((value) => /^\d{4}-\d{2}-\d{2}$/.test(value))) {
        return 'date';
      } else if (
        values.every((value) =>
          /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(value)
        )
      ) {
        return 'timestamp';
      } else if (
        values.every((value) => {
          try {
            JSON.parse(value);
            return true;
          } catch (e) {
            return false;
          }
        })
      ) {
        return 'jsonb';
      } else if (
        values.every((value) => /^-?\d+\.\d+,-?\d+\.\d+$/.test(value))
      ) {
        return 'point';
      } else {
        return 'text';
      }
    };

    const detectFieldTypes = (data) => {
      let fieldTypes = [];
      for (let i = 0; i < data[0].length; i++) {
        let columnData = data.map((row) => row[i]);
        fieldTypes.push(detectPostgresType(columnData));
      }
      return fieldTypes;
    };

    function generateCreateTableQuery(tableName, fieldNames, fieldTypes) {
      if (fieldNames.length !== fieldTypes.length) {
        throw new Error("Field names array doesn't match field types length");
      }

      const fieldDefinitions = fieldNames.map((fieldName, index) => {
        if (fieldTypes[index] == 'PRIMARY KEY')
          fieldTypes[index] = 'BIGSERIAL PRIMARY KEY';
        let definition = `${fieldName} ${fieldTypes[index]}`;
        /*if (fieldTypes[index] === 'PRIMARY KEY') {
        if (fieldTypes[index] == '') definition += 'BIGSERIAL';
        if (definition.indexOf('PRIMARY KEY') == -1)
          definition += ' PRIMARY KEY';
      }*/
        return definition;
      });

      return `CREATE TABLE IF NOT EXISTS ${tableName} (\n    ${fieldDefinitions.join(
        ',\n    '
      )}\n);`;
    }

    const generateInsertStatement = (
      tableName,
      fieldNames,
      fieldTypes,
      data,
      primaryKey
    ) => {
      var INSERTS = [];
      for (let rowData of data) {
        var INSERT =
          'INSERT INTO ' +
          tableName +
          ' (' +
          fieldNames.join(',') +
          ') VALUES ';
        const values = fieldNames.map((fieldName, index) => {
          const fname = Object.keys(nameMapping).find(
            (key) => nameMapping[key] === fieldName
          );
          let value = rowData[fname];
          if (primaryKey === index) value = 'DEFAULT';
          if (value === 'DEFAULT') {
            return value;
          }

          if (value === null || value === undefined || value === '') {
            return 'NULL';
          }

          switch (fieldTypes[index]) {
            case 'text':
            case 'varchar':
              return `'${value.replace(/'/g, "''")}'`;
            case 'date':
              return `'${value}'`;
            case 'integer':
            case 'bigint':
            case 'double precision':
              return `${value}`;
            default:
              return `'${value.replace(/'/g, "''")}'`;
          }
        });
        INSERT += ' (' + values.join(',') + ');';
        INSERTS.push(INSERT);
      }
      return INSERTS;
    };

    const runSQL = (sql, ndx, cb, spinner) => {
      if (!sql[ndx]) return cb();
      sequelize
        .query(sql[ndx])
        .then((res) => {
          runSQL(sql, ndx + 1, cb, spinner);
        })
        .catch((err) => {
          spinner.fail('KO');
          console.log('----');
          console.log(err.message);
          console.log(sql[ndx]);
          console.log('----');
        });
    };

    const processRows = async (rows) => {
      console.log(rows);
      if (rows.length < 5) {
        console.error('Pas assez de données pour déduire les types de champs.');
        return;
      }

      var f = rows[0];

      var fieldNames = [];
      var sampleData = [];
      for (let el in rows[0]) fieldNames.push(el);

      for (let i = 0; i < 5; i++) {
        const d = [];
        for (let el in rows[0]) d.push(rows[i][el]);
        sampleData.push(d);
      }

      fieldNames = fieldNames.map(sanitizeFieldName);
      const fieldTypes = detectFieldTypes(sampleData);

      for (let k = 0; k < fieldNames.length; k++)
        mapTypes[fieldNames[k]] = fieldTypes[k];

      let choicePrimaryKey = [];
      choicePrimaryKey.push({ title: 'Aucune', value: null });
      for (let i = 0; i < fieldNames.length; i++) {
        choicePrimaryKey.push({
          title: fieldNames[i] + ' (' + rows[1][fieldNames[i]] + ')',
          value: fieldNames[i],
        });
      }

      if (AUTOMATIC === false) {
        const primaryKeyResponse = await prompts({
          type: 'select',
          name: 'primaryKey',
          message: 'Choisissez la clé primaire:',
          choices: choicePrimaryKey,
          hint: 'Sélectionnez "Aucune" pour avoir une clé primaire BIGSERIAL automatiquement ajoutée.',
        });

        if (
          primaryKeyResponse.primaryKey != null &&
          primaryKeyResponse.primaryKey !== ''
        ) {
          const primaryKeyIndex = fieldNames.indexOf(
            primaryKeyResponse.primaryKey
          );
          fieldTypes[primaryKeyIndex] = 'PRIMARY KEY';
          IMPORT_SESSION.primaryKey = primaryKeyResponse.primaryKey;
        } else {
          fieldNames.unshift('id');
          fieldTypes.unshift('BIGSERIAL');
          mapTypes['id'] = 'BIGSERIAL';
          IMPORT_SESSION.generated = true;
          IMPORT_SESSION.primaryKey = 0;
        }

        console.log(' ');

        console.log(
          chalk.bold(
            'Sélectionnez les champs que vous souhaitez importer dans votre table:'
          )
        );
        var pChoices = [];
        for (let i = 0; i < fieldNames.length; i++)
          pChoices.push({
            title: fieldNames[i],
            value: { name: fieldNames[i], type: fieldTypes[i] },
          });
        const myChoice = await prompts({
          type: 'multiselect',
          name: 'value',
          message: 'Sélectionnez les champs à importer:',
          choices: pChoices,
          hint: `- Barre d'espace pour sélectionner. Entrée pour valider.`,
        });

        for (let i = 0; i < myChoice.value.length; i++) {
          sChoices.push(myChoice.value[i].name);
          sTypes.push(myChoice.value[i].type);
        }

        console.log(' ');
        console.log(
          chalk.bold(
            'Entrez un nouveau nom ou appuyez sur Entrée pour conserver le nom actuel:'
          )
        );

        for (let i = 0; i < sChoices.length; i++) {
          const fieldNameResponse = await prompts({
            type: 'text',
            name: 'newFieldName',
            message: `Nom actuel du champ: "${sChoices[i]}"`,
            initial: sChoices[i],
          });

          nameMapping[sChoices[i]] = fieldNameResponse.newFieldName;
          typeMapping[sChoices[i]] = mapTypes[sChoices[i]];
          if (fieldNameResponse.newFieldName !== sChoices[i])
            sChoices[i] = fieldNameResponse.newFieldName;
        }

        IMPORT_SESSION.mapping = nameMapping;
        IMPORT_SESSION.type_mapping = typeMapping;

        var tableNameResponse = await prompts({
          type: 'text',
          name: 'tableName',
          message: 'Entrez le nom de la table',
          validate: (value) =>
            value.length < 1
              ? 'Le nom de la table ne peut pas être vide'
              : true,
        });

        IMPORT_SESSION.tableName = tableNameResponse.tableName;
        fs.writeFileSync(
          IMPORT_SESSION_FILENAME,
          JSON.stringify(IMPORT_SESSION, null, 4)
        );
      } else {
        var tableNameResponse = {};
        var primaryKeyResponse = {};

        if (IMPORT_SESSION.generated) {
          fieldNames.unshift('id');
          fieldTypes.unshift('BIGSERIAL');
        }

        sChoices = [];
        sTypes = [];

        primaryKeyResponse.primaryKey = IMPORT_SESSION.primaryKey;
        tableNameResponse.tableName = IMPORT_SESSION.tableName;
        nameMapping = IMPORT_SESSION.mapping;
        typeMapping = IMPORT_SESSION.type_mapping;

        for (let el in nameMapping) sChoices.push(nameMapping[el]);
        for (let el in typeMapping) sTypes.push(typeMapping[el]);
      }

      const spinner = ora('Génération de votre table...').start();
      if (!primaryKeyResponse) primaryKeyResponse = { primaryKey: 0 };
      const SQL = [
        generateCreateTableQuery(
          tableNameResponse.tableName,
          sChoices,
          sTypes,
          primaryKeyResponse.primaryKey
        ),
        ...generateInsertStatement(
          tableNameResponse.tableName,
          sChoices,
          sTypes,
          rows,
          primaryKeyResponse.primaryKey
        ),
      ];

      runSQL(
        SQL,
        0,
        () => {
          spinner.succeed(
            '👍 Votre requête SQL a bien été éxécutée sur votre instance postgres.'
          );
          sequelize.close();
        },
        spinner
      );
    };

    const importFile = async (filePath, cb, type = '') => {
      const FString = fs.readFileSync(filePath, 'utf-8');
      if (IMPORT_SESSION.type) type = IMPORT_SESSION.type;
      if (type == '') {
        if (filePath.indexOf('.csv') > -1) type = 'CSV';
        if (filePath.indexOf('.json') > -1) type = 'JSON';
        const choice = ['CSV', 'JSON'];
        if (type == '') {
          const response = await prompts({
            type: 'select',
            name: 'type',
            message: 'Choisissez le type de fichier:',
            choices: choice,
          });
          type = choice[response.type];
        }
      }
      IMPORT_SESSION.type = type;
      const spin = ora('Importation du fichier...').start();
      if (type == 'CSV') {
        Papa.parse(FString, {
          skipEmptyLines: true,
          complete: function (results) {
            spin.succeed('Fichier importé avec succès.');
            var data = [];
            var fields = results.data[0];
            for (let i = 1; i < results.data.length; i++) {
              var o = {};
              var d = results.data[i];
              for (let j = 0; j < fields.length; j++) {
                o[sanitizeFieldName(fields[j])] = d[j];
              }
              data.push(o);
            }
            cb(data);
          },
        });
      }

      if (type == 'JSON') {
        spin.succeed('Fichier importé avec succès.');
        var data = [];
        var results = JSON.parse(FString);
        for (let i = 1; i < results.length; i++) {
          var o = {};
          var d = results[i];
          for (let j = 0; j < fields.length; j++) {
            o[sanitizeFieldName(fields[j])] = d[j];
          }
          data.push(o);
        }
        cb(data);
      }
    };

    const downloadFile = async (url, cb) => {
      const spinner = ora('Téléchargement du fichier...').start();
      try {
        const response = await axios.get(url, { responseType: 'arraybuffer' });
        let fileName = path.basename(url);

        if (url.endsWith('.zip')) {
          fileName = '/tmp/temp.zip';
        } else if (url.endsWith('.csv')) {
          fileName = '/tmp/temp.csv';
        } else if (url.endsWith('.json')) {
          fileName = '/tmp/temp.json';
        }

        const writer = fs.createWriteStream(fileName);
        writer.write(response.data);

        if (url.endsWith('.zip')) {
          const unzipper = new AdmZip(fileName);
          const zipEntries = unzipper.getEntries();
          if (zipEntries.length === 1) {
            const entry = zipEntries[0];
            const extractedFileName = '/tmp/' + entry.entryName;
            entry.getDataAsync((data) => {
              fs.writeFileSync(extractedFileName, data);
              fs.unlinkSync(fileName); // Supprime le fichier zip après extraction
              spinner.succeed(chalk.green('Fichier téléchargé et extrait.'));
              importFile(extractedFileName, cb);
            });
          } else {
            spinner.fail(
              chalk.red("Erreur : Le fichier zip contient plus d'un fichier.")
            );
          }
        } else {
          writer.end();
          writer.on('finish', () => {
            spinner.succeed(chalk.green('Fichier téléchargé.'));
            importFile(fileName, cb);
          });
        }
      } catch (error) {
        spinner.fail(chalk.red('Erreur de téléchargement:', error.message));
      }
    };

    const list = ['Nouveau', 'Liste des importations'];
    const response2 = await prompts({
      type: 'select',
      name: 'action',
      message: 'Importation',
      choices: list,
    });
    if (response2.action == 0) {
      const response = await prompts([
        {
          type: 'text',
          name: 'import_session',
          message: "Donner un nom à l'importation",
          validate: (value) =>
            value.length < 1 ? 'le nom ne peut pas être vide' : true,
        },
        {
          type: 'text',
          name: 'import_addr',
          message: 'URL ou chemin du fichier à importer',
          validate: (value) =>
            value.length < 1 ? 'Le champ ne peut pas être vide' : true,
        },
      ]);
      IMPORT_SESSION_FILENAME =
        IMPORT_DIR + '/' + response.import_session + '.json';
      IMPORT_SESSION = {
        name: response.import_session,
        url: response.import_addr,
      };
      if (response.import_addr.indexOf('http') > -1)
        return downloadFile(response.import_addr, processRows);
      else importFile(response.import_addr, processRows);
    }
    if (response2.action == 1) {
      AUTOMATIC = true;
      const dir = fs.readdirSync(IMPORT_DIR);
      const choices = dir.map((item) => item.replace('.json', ''));
      const response = await prompts({
        type: 'select',
        name: 'import_session',
        message: 'Choisissez une importation',
        choices: choices,
      });
      IMPORT_SESSION_FILENAME =
        IMPORT_DIR + '/' + choices[response.import_session] + '.json';
      IMPORT_SESSION = JSON.parse(
        fs.readFileSync(IMPORT_SESSION_FILENAME, 'utf-8')
      );
      if (IMPORT_SESSION.url.indexOf('http') > -1)
        return downloadFile(IMPORT_SESSION.url, processRows);
      else importFile(IMPORT_SESSION.url, processRows);
    }
  };
};
