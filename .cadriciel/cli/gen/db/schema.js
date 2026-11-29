module.exports = async (args, params) => {
  const path = require('path');
  const { execSync } = require('child_process');
  const { Sequelize } = require('sequelize');
  const fs = require('fs').promises;

  /**
   * Décode un fichier flyway.conf en JSON
   * @param {string} filePath - Chemin du fichier flyway.conf
   * @returns {object} - Représentation JSON du fichier
   */
  async function decodeFlywayConf(filePath) {
    const content = await fs.readFile(filePath, 'utf8');
    const lines = content.split('\n');

    const config = {
      comments: [],
      settings: {},
    };

    lines.forEach((line) => {
      const trimmed = line.trim();

      // Gérer les commentaires
      if (trimmed.startsWith('#')) {
        config.comments.push(trimmed);
      }
      // Gérer les paires clé=valeur
      else if (trimmed.includes('=') && !trimmed.startsWith('#')) {
        const [key, ...valueParts] = trimmed.split('=');
        const keyTrimmed = key.trim();
        const valueTrimmed = valueParts.join('=').trim();
        config.settings[keyTrimmed] = valueTrimmed;
      }
    });

    return config;
  }

  /**
   * Réencode un JSON en flyway.conf
   * @param {object} config - Représentation JSON à encoder
   * @param {string} filePath - Chemin où sauvegarder le fichier flyway.conf
   */
  async function encodeFlywayConf(config, filePath) {
    const lines = [];

    // Ajouter les commentaires
    if (config.comments) {
      config.comments.forEach((comment) => {
        lines.push(comment);
      });
    }

    // Ajouter les paires clé=valeur
    if (config.settings) {
      Object.entries(config.settings).forEach(([key, value]) => {
        lines.push(`${key}=${value}`);
      });
    }

    // Écrire dans le fichier
    await fs.writeFile(filePath, lines.join('\n'), 'utf8');
  }

  execSync(
    'node ' + path.join(__dirname, '..', '..', '..', 'cli', 'start', 'update'),
    { encoding: 'utf-8' }
  );

  require('dotenv').config({
    path: path.join(params.dir.root, '.cadriciel', '.store', '.env'),
  });
  const DbURI = `postgres://${process.env.DB_USER}:${process.env.DB_PASSWORD}@${process.env.DB_HOST}:${process.env.DB_PGPORT}/${process.env.DB_NAME}`;
  const schema = args[1];

  // init database
  const pg = new Sequelize(DbURI, {
    logging: false,
  });

  if (args[0] == 'switch') {
    const database = process.env.DB_NAME;

    // update
    let q = await pg.query(
      `select schema_name from information_schema.schemata;`
    );
    if (!q[0]) throw new Error('unknown database');
    q = q[0];
    q = q.find((item) => item.schema_name == args[1]);
    if (!q) throw new Error('unknown schema');
    const currentSearchPathResult = await pg.query(`SHOW search_path;`);
    const currentSearchPath = currentSearchPathResult[0].search_path;
    // Construire le nouveau `search_path`
    const updatedSearchPath = `${schema},public, ${currentSearchPath}`;
    await pg.query(
      `ALTER ROLE postgres IN DATABASE ${database} SET search_path TO ${args[1]},public;`
    );
    // update .workspace.json
    const workspace = require(path.join(
      params.dir.root,
      '.cadriciel',
      '.store',
      '.workspace.json'
    ));
    workspace.postgres.schema = args[1];
    await fs.writeFile(
      path.join(params.dir.root, '.cadriciel', '.store', '.workspace.json'),
      JSON.stringify(workspace)
    );
    // update .run
    let run = await fs.readFile(
      path.join(params.dir.root, '.cadriciel', '.store', '.run'),
      'utf8'
    );
    run = JSON.parse(run);
    run.postgres.schema = args[1];
    await fs.writeFile(
      path.join(params.dir.root, '.cadriciel', '.store', '.run'),
      JSON.stringify(run)
    );
    // Supprimer les doublons et structurer le `search_path`
    const uniqueSearchPath = Array.from(
      new Set(
        updatedSearchPath
          .split(',')
          .map((s) => s.trim())
          .filter((s) => s !== '')
      )
    ).join(', ');
    console.log(uniqueSearchPath);

    // update flyway
    const flyway = await decodeFlywayConf(
      path.join(params.dir.root, 'flyway.conf'),
      'utf-8'
    );
    flyway.settings['flyway.defaultSchema'] = `${args[1]}`;
    flyway.settings['flyway.schemas'] = `${args[1]},auth`;
    await encodeFlywayConf(flyway, path.join(params.dir.root, 'flyway.conf'));
    pg.close();
    execSync(
      'node ' +
        path.join(__dirname, '..', '..', '..', 'cli', 'start', 'update'),
      { encoding: 'utf-8' }
    );
  }
};
