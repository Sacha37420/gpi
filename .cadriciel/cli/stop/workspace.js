module.exports = (args, params) => {
  const Cadriciel = require(__dirname + '/../lib/cadriciel');
  const cadriciel = new Cadriciel();
  const chalk = require('chalk-v2');
  const fs = require('fs');
  const { releaseServices } = require(__dirname + '/../lib/utils');

  try {
    var SETUP = fs.readFileSync(`${__dirname}/../../.store/.uuid`, 'utf-8');
    var response = JSON.parse(
      fs.readFileSync(`${__dirname}/../../.workspace.json`, 'utf-8')
    );
  } catch (e) {
    console.log(
      chalk.bold('  [ENV] ') +
        chalk.red(" Votre environnement n'est pas démarré.")
    );
    return process.exit(1);
  }

  const stop = async () => {
    await cadriciel.post('/stop', { uuid: SETUP });
    const v=require(__dirname + '/../../version.json');
    releaseServices(
      [
        {
          name: 'Serveur SMTP (InBucket)',
          type: 'port',
          value: response.inbucket.port,
        },
        {
          name: 'Base de données Postgres',
          type: 'port',
          value: ((response.url && response.url.postgres) || ('db.'+v.engines.domain))+':' + response.postgres.port,
        },
        {
          name: 'PgAdmin',
          type: 'url',
          value: 'https://' + response.url.pgadmin,
        },
        {
          name: 'Orion (bouchon)',
          type: 'url',
          value: 'https://' + response.url.orion,
        },
      ],
      () => {
        console.log(' ');
        console.log(
          '👍 Votre environnement de développement est maintenant arrêté.\n'
        );
      }
    );
  };

  stop();
};
