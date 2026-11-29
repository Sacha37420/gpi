module.exports = async (args, params) => {
  console.log(' ');
  console.log(
    "👋 Bienvenue dans l'installation de votre environnement de développement\n"
  );

  const fs = require('fs');
  const hb = require('handlebars');
  const chalk = require('chalk-v2');
  const path = require('path');
  const { nanoid } = require('nanoid');
  const { findFreePorts } = require(`${params.dir.cadriciel}/lib/docker`);
  const Cadriciel = require(params.dir.cadriciel + '/lib/cadriciel');
  const cadriciel = new Cadriciel();
  const ora = require('ora');
  const { testServices } = require(params.dir.cadriciel + '/lib/utils');
  const v = require(params.dir.cadriciel + '/version.json');
  const HOST_DB = 'db.' + v.engines.domain;
  const HOST_SMTP = 'smtp.' + v.engines.domain;

  const ports = await findFreePorts(3);
  // Force cloud ports as requested by the user
  ports[0] = 8080;
  ports[1] = 4200;

  var database = {};

  // templates
  const angular = hb.compile(
    fs.readFileSync(
      params.dir.cadriciel + '/templates/studio-env.tpl.ts',
      'utf-8'
    )
  );

  const link = (url, name) => {
    if (!name) name = url;
    if (url.includes('localhost')) url = 'http://' + url;
    else url = 'https://' + url;
    if (!url.includes('.html')) url += '/';
    return (
      '\u001b[36m\u001b]8;;' +
      url +
      '\u0007' +
      name +
      '\u001b]8;;\u0007\u001b[0m\n'
    );
  };

  const display = (config) => {
    console.log(' ');
    console.log(
      '🏗️  Adresse du projet : ' + link(config.project.split('https://')[1])
    );
    console.log('              Studio : ' + link('studio.cerema.dev'));

    console.log(' ');
    console.log(chalk.bold('🗃️  Base de données :'));
    const v = require(__dirname + '/../../version.json');
    var host = 'db.' + v.engines.domain;

    console.log('       Hôte : ' + chalk.cyan(host));
    console.log('       Port : ' + chalk.cyan(database.port));
    console.log('       Base : ' + chalk.cyan(database.name));
    console.log(' ');
    console.log(
      '   👱‍♂️  Utilisateur ..................... ' +
      chalk.bold(database.username)
    );
    console.log(
      '       Mot de passe .................... ' +
      chalk.bold(database.password)
    );
    console.log(' ');
    console.log(chalk.bold('🔗  PGAdmin :'));
    console.log('       URL : ' + link(config.url.pgadmin));
    console.log(
      '   👱‍♂️  Utilisateur ..................... ' +
      chalk.bold(config.pgadmin.user)
    );
    console.log(
      '       Mot de passe .................... ' +
      chalk.bold(config.pgadmin.password)
    );
    console.log(' ');
    console.log(chalk.bold('🔑  ORION (bouchon) :'));
    console.log('       URL : ' + link(config.url.orion + '/auth/admin'));
    console.log(
      '   👱‍♂️  Utilisateur ..................... ' +
      chalk.bold(config.keycloak.user)
    );
    console.log(
      '       Mot de passe .................... ' +
      chalk.bold(config.keycloak.password)
    );
    console.log(' ');
    console.log(chalk.bold(' Utilisateurs tests :\n'));
    console.log(
      '   👱‍♀️  GUEST ..................... ' +
      chalk.bold('marie  : ' + chalk.italic('password'))
    );
    console.log(
      '   🧔‍♂️  ADMIN ..................... ' +
      chalk.bold('pierre : ' + chalk.italic('password'))
    );
    console.log(' ');
    var host = 'smtp.' + v.engines.domain;

    console.log(chalk.bold('📥  SMTP :'));
    console.log('       Hôte : ' + chalk.cyan(host));
    console.log('       Port : ' + chalk.cyan(config.inbucket.port));
    console.log('  Dashboard : ' + link(config.url.inbucket));
    console.log(' ');

    console.log(chalk.bold('🌐  Application :'));
    console.log('       URL : ' + link('localhost:' + config.app.port));
    console.log(chalk.bold('🔗  API :'));
    console.log(
      '       URL : ' +
      link('localhost:' + config.api.port + '/api-docs/swagger-ui/index.html')
    );
    console.log(' ');
    process.exit(1);
  };

  const dir = params.dir.root + '/backend';
  const data_dir = fs.readdirSync(dir);
  let data = data_dir.find((item) => item.includes('-data'));
  const schema = data ? data.split('-data')[0] : path.basename(params.dir.root);

  let ENVJSON = {};

  const writeEnvFile = (filename, obj) => {
    const toEnvString = (value) => {
      if (typeof value === 'string') {
        // Escape double quotes and encapsulate in double quotes
        return `"${value.replace(/"/g, '\\"')}"`;
      } else if (typeof value === 'number' || typeof value === 'boolean') {
        // Convert direct to string
        return String(value);
      } else if (value instanceof Date) {
        // Convert date to ISO string
        return `"${value.toISOString()}"`;
      } else {
        // For other types like Object, Array, etc., we JSON stringify and escape
        return `"${JSON.stringify(value).replace(/"/g, '\\"')}"`;
      }
    };

    const objectToEnvFile = (obj) => {
      const lines = Object.entries(obj).map(([key, value]) => {
        return `${key}=${toEnvString(value)}`;
      });

      // Join all the lines into a single string with a newline separator
      return lines.join('\n');
    };

    const content = objectToEnvFile(obj);
    fs.writeFileSync(filename, content);
  };

  const getKeycloakIssuer = async (baseUrl, uuid) => {
    const urls = [
      `${baseUrl}/realms/${uuid}/.well-known/openid-configuration`,
      `${baseUrl}/auth/realms/${uuid}/.well-known/openid-configuration`
    ];
    const axios = require('axios');
    for (const url of urls) {
      try {
        await axios.get(url, { timeout: 2000 });
        return url;
      } catch (e) {
        // Silent catch, try next URL
      }
    }
    return urls[0]; // Default to user preferred one
  };

  // configuration de l'IDE, de flyway, de l'application et de .idea
  const SetUp = async (config) => {
    database.name = config.postgres.database;
    database.port = config.postgres.port;
    database.uri =
      'jdbc:postgresql://' +
      database.host +
      ':' +
      config.postgres.port +
      '/' +
      config.postgres.database;
    database.username = config.postgres.user;
    database.password = config.postgres.password;

    const issuerUrl = await getKeycloakIssuer(config.url.orion, config.uuid);

    // generate env file (backend & frontend)
    const DIR_ENV = params.dir.cadriciel + '/.store/.env';
    const setup = {
      // Database settings for Django
      DB_ENGINE: 'django.db.backends.postgresql_psycopg2',
      DB_HOST: HOST_DB,
      DB_NAME: database.name,
      DB_USER: database.username,
      DB_PASSWORD: database.password,
      DB_PGPORT: database.port,
      DB_SCHEMA: 'public',

      // Keycloak settings for Django
      JWT_ISSUER_URI: issuerUrl,
      KEYCLOAK_CLIENT_ID: 'app',

      // Django server settings
      DJANGO_HOST: '0.0.0.0',
      DJANGO_PORT: ports[0],

      // Cadriciel internal ports
      CADRICIEL_API_PORT: ports[0],
      CADRICIEL_APP_PORT: ports[1],
      CADRICIEL_DEBUG_PORT: ports[2],

      // Common infrastructure
      SMTP_HOST: HOST_SMTP,
      SMTP_PORT: config.inbucket.port,
    };
    writeEnvFile(DIR_ENV, setup);

    // configure angular dev
    const env = angular({
      name: database.name,
      version: v.version,
      settings: JSON.stringify(ENVJSON),
      url: {
        orion: config.url.orion,
        app: 'http://localhost:' + ports[1],
        api: 'http://localhost:' + ports[0],
      },
      realm: config.uuid,
      clientId: 'py1'
    });
    try {
      var RUN = fs.readFileSync(
        path.join(__dirname, '..', '..', '.store', '.run'),
        'utf-8'
      );
    } catch (e) {
      var RUN = '-';
    }
    if (RUN == '-')
      fs.writeFileSync(
        params.dir.root + '/frontend/src/environments/environment.dev.ts',
        env
      );

    // configure les tools
    ENVJSON.POSTGRES_USER = database.username;
    ENVJSON.POSTGRES_PASSWORD = database.password;
    ENVJSON.POSTGRES_DB = database.name;
    ENVJSON.POSTGRES_DEV_PORT = database.port;
    ENVJSON.PGADMIN_DEFAULT_EMAIL = config.pgadmin.user;
    ENVJSON.PGADMIN_DEFAULT_PASSWORD = config.pgadmin.password;
    ENVJSON.KEYCLOAK_PASSWORD = config.keycloak.password;
    ENVJSON.KEYCLOAK_USER = config.keycloak.user;
    ENVJSON.URL_ORION =
      'https://' + config.url.orion + '/auth/admin/master/console/#/';
    ENVJSON.URL_PGADMIN = 'https://' + config.url.pgadmin;
    ENVJSON.URL_INBUCKET = 'https://' + config.url.inbucket;

    let dirConfigJSON = params.dir.root + '/frontend/layout/api/dev.json';

    fs.writeFileSync(dirConfigJSON, JSON.stringify(ENVJSON, null, 4));

    // configuration de intelliJ
    const idea_workspace = hb.compile(
      fs.readFileSync(
        params.dir.cadriciel + '/templates/idea/workspace.xml',
        'utf-8'
      )
    );
    const idea_datasources_local = hb.compile(
      fs.readFileSync(
        params.dir.cadriciel + '/templates/idea/dataSources.local.xml',
        'utf-8'
      )
    );

    var Env = [];
    for (let el in setup) {
      Env.push(`  <env name="${el}" value="${setup[el]}" />`);
    }
    const values = {
      idea: {
        project: {
          name: database.name,
        },
        envs: Env.join('\n'),
        port: {
          app: ports[1],
          api: ports[0],
        },
        smtp: {
          uri: HOST_SMTP,
          port: config.inbucket.port,
        },
        orion: {
          realm: 'demo',
          uri: 'https://' + config.url.orion,
        },
        host: {
          db: HOST_DB,
          smtp: HOST_SMTP,
        },
        jdbc: {
          uri:
            'jdbc:postgresql://' +
            HOST_DB +
            ':' +
            database.port +
            '/' +
            database.name,
          database: database.name,
          username: database.username,
          password: database.password,
        },
      },
    };
    fs.writeFileSync(
      params.dir.root + '/.idea/workspace.xml',
      idea_workspace(values)
    );
    fs.writeFileSync(
      params.dir.root + '/.idea/dataSources.local.xml',
      idea_datasources_local(values)
    );
    // Removed Java/Spring specific config generation
    fs.copyFileSync(
      params.dir.cadriciel + '/templates/idea/misc.xml',
      params.dir.root + '/.idea/misc.xml'
    );
    fs.copyFileSync(
      params.dir.cadriciel + '/templates/idea/vcs.xml',
      params.dir.root + '/.idea/vcs.xml'
    );
    display(config);
  };

  try {
    var SETUP = fs.readFileSync(
      `${params.dir.cadriciel}/.store/.uuid`,
      'utf-8'
    );
  } catch (e) {
    var SETUP = nanoid();
    fs.writeFileSync(`${params.dir.cadriciel}/.store/.uuid`, SETUP);
  }

  const workspaceFile = params.dir.cadriciel + '/.store/.workspace.json';
  let existingConfig = null;
  if (fs.existsSync(workspaceFile)) {
    try {
      existingConfig = JSON.parse(fs.readFileSync(workspaceFile, 'utf-8'));
      console.log(chalk.blue('ℹ️  Utilisation de la configuration locale existante.'));
      await SetUp(existingConfig);
    } catch (e) {
      console.log(chalk.yellow('⚠️  Configuration locale corrompue.'));
    }
  }

  const startspin = ora('Connexion à votre espace de travail').start();

  try {
    // get project ID
    const prj = await cadriciel.get('project?project=' + schema);

    var response = await cadriciel.post('studio/cloudrun', {
      project: prj.id,
      action: 'play',
    });
    startspin.succeed('Connexion à votre espace de travail réussie.');
    if (response.config) response = response.config;
    if (response.url.orion) response.url.keycloak = response.url.orion;

    const answer = {
      project: prj.web_url,
      url: {
        pgadmin: response.url.pgadmin,
        orion: response.url.keycloak,
        inbucket: response.url.inbucket,
      },
      postgres: {
        user: response.postgres.user,
        password: response.postgres.password,
        port: response.postgres.port,
        database: response.postgres.database,
      },
      pgadmin: {
        user: response.pgadmin.user,
        password: response.pgadmin.password,
      },
      keycloak: {
        user: response.keycloak.user,
        password: response.keycloak.password,
      },
      inbucket: {
        webport: -1,
        port: response.inbucket.port,
      },
      app: {
        port: ports[1],
      },
      api: {
        port: ports[0],
        debug: ports[2],
      },
    };

    fs.writeFileSync(
      params.dir.cadriciel + '/.store/.workspace.json',
      JSON.stringify(answer)
    );
    console.log(' ');
    testServices([
      {
        name: 'Serveur SMTP (InBucket)',
        type: 'port',
        value: HOST_SMTP + ':' + response.inbucket.port,
      },
      {
        name: 'Postgres',
        type: 'port',
        value: HOST_DB + ':' + response.postgres.port,
      },
      {
        name: 'PgAdmin',
        type: 'url',
        value: 'https://' + response.url.pgadmin,
      },
      {
        name: 'Orion (bouchon)',
        type: 'url',
        value: 'https://' + response.url.keycloak,
      },
    ]).then(() => {
      SetUp(answer);
    });
  } catch (e) {
    try {
      if (e.response.data.err == 'WORKSPACE_NOT_FOUND') {
        startspin.fail(
          chalk.red.bold(
            "Votre espace de travail n'existe pas ou n'est pas accessible."
          )
        );
        return process.exit(1);
      }
      if (e.response.data.err == 'LIMIT_REACHED') {
        startspin.fail(chalk.red.bold('Votre quota est atteint.'));
        console.log(' ');
        console.log(
          chalk.red("Veuillez mettre en pause ou stopper d'autres projets.")
        );
        return process.exit(1);
      }
    } catch (e) {
      startspin.fail(
        chalk.red.bold('Impossible de se connecter à votre espace de travail.')
      );
      process.exit(1);
    }
  }
};
