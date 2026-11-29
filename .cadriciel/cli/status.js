module.exports = async (args, params) => {
  const fs = require('fs');
  const chalk = require('chalk-v2');
  const path = require('path');
  const hb = require('handlebars');
  const { checkServices } = require(params.dir.cadriciel + '/lib/utils');
  const v=require(params.dir.cadriciel + '/version.json');
  const HOST_DB = 'db.'+v.engines.domain;
  const HOST_SMTP = 'smtp.'+v.engines.domain;

  var TYPE = '';

  // templates
  const start_backend = hb.compile(
    fs.readFileSync(
      params.dir.cadriciel + '/templates/start/backend.sh',
      'utf-8'
    )
  );
  const tpl_frontend = hb.compile(
    fs.readFileSync(
      params.dir.cadriciel + '/templates/environment.tpl.ts',
      'utf-8'
    )
  );
  const start_frontend = hb.compile(
    fs.readFileSync(
      params.dir.cadriciel + '/templates/start/frontend.sh',
      'utf-8'
    )
  );

  const dir = params.dir.root + '/backend';
  const data_dir = fs.readdirSync(dir);
  let data = data_dir.find((item) => item.includes('-data'));
  const schema = data.split('-data')[0];

  let ENVJSON = {
    POSTGRES_USER: schema,
    POSTGRES_PASSWORD: schema,
    POSTGRES_DB: schema,
    POSTGRES_DEV_PORT: 5435,
    PGADMIN_DEFAULT_EMAIL: 'admin@cerema.fr',
    PGADMIN_DEFAULT_PASSWORD: 'Cer3ma!',
    PGADMIN_PORT: 5050,
    INBUCKET_WEB_PORT: 9000,
    INBUCKET_SMTP_PORT: 2500,
    INBUCKET_POP3_PORT: 1100,
    KEYCLOAK_USER: 'admin',
    KEYCLOAK_PASSWORD: 'admin',
    KEYCLOAK_PORT: 9090,
    API_PORT: 8080,
    WEB_PORT: 4200,
    POSTGRES_IMAGE: '',
  };
  

  const display = () => {
    console.log(
      '🏗️  Adresse du projet : ' + link(config.project.split('https://')[1])
    );
    console.log('              Studio : ' + link('studio.cerema.dev'));

    console.log(' ');
    console.log(chalk.bold('🗃️  Base de données :'));
    
    const v=require(params.dir.cadriciel + '/version.json');

    if (TYPE == 'WORKSPACE') var host = 'db.'+v.engines.domain;
    else var host = '127.0.0.1';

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
    
    const vv=require(params.dir.cadriciel + '/version.json');

    if (TYPE == 'WORKSPACE') var host = 'smtp.'+vv.engines.domain;
    else var host = '127.0.0.1';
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

  var database = {
    host: 'db.cerema.dev',
  };

  console.log(chalk.black.bgWhite('  Votre espace de travail'.padEnd(80, ' ')));
  console.log(' ');

  try {
    const Cadriciel = require(params.dir.cadriciel + '/lib/cadriciel');
    const cadriciel = new Cadriciel();

    var config = JSON.parse(
      fs.readFileSync(params.dir.cadriciel + '/.store/.workspace.json', 'utf-8')
    );
    TYPE = 'WORKSPACE';
    database.host = (config.url && config.url.postgres) || database.host;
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
    console.log(`  Mode: ${chalk.bold('workspace')}\n`);

    checkServices([
      {
        name: 'Serveur SMTP (InBucket)',
        type: 'port',
        value: HOST_SMTP + ':' + config.inbucket.port,
      },
      {
        name: 'Postgres',
        type: 'port',
        value: HOST_DB + ':' + config.postgres.port,
      },
      {
        name: 'PgAdmin',
        type: 'url',
        value: 'https://' + config.url.pgadmin,
      },
      {
        name: 'Orion (bouchon)',
        type: 'url',
        value: 'https://' + config.url.orion,
      },
    ])
      .then(() => {
        console.log(chalk.green('\n   Tous les services sont disponibles.\n'));
        display();
      })
      .catch((e) => {
        console.log(chalk.red('\n   Au moins un service est indisponible.\n'));
        display();
      });
  } catch (e) {
    try {
      var config = JSON.parse(
        fs.readFileSync(params.dir.cadriciel + '/.store/.docker.json', 'utf-8')
      );
      TYPE = 'DOCKER';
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
      console.log(`  Mode: ${chalk.bold('docker')}\n`);
      checkServices([
        {
          name: 'Serveur SMTP (InBucket)',
          type: 'port',
          value: HOST_SMTP + ':' + config.inbucket.port,
        },
        {
          name: 'Postgres',
          type: 'port',
          value: HOST_DB + ':' + config.postgres.port,
        },
        {
          name: 'Orion (bouchon)',
          type: 'url',
          value: 'http://' + config.url.orion,
        },
        {
          name: 'PgAdmin',
          type: 'url',
          value: 'http://' + config.url.pgadmin,
        },
      ]).then(display);
    } catch (e) {
      console.log(
        chalk.red(`\nVous n'avez pas encore démarré votre environnement.`)
      );
      process.exit(1);
    }
  }
};
