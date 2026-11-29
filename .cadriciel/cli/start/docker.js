/**
 * Démarrage de l'environnement Docker pour Django
 */
module.exports = async (args, params) => {
  console.log(' ');
  console.log("Bienvenue dans l'installation de votre environnement de développement\n");

  const fs = require('fs');
  const path = require('path');
  const chalk = require('chalk-v2');
  const { nanoid } = require('nanoid');
  const ora = require('ora');
  const { exec, spawn } = require('child_process');

  const dockerDir = path.join(params.dir.root, 'docker');
  const storeDir = path.join(params.dir.cadriciel, '.store');

  // Vérifier que le dossier docker existe
  if (!fs.existsSync(dockerDir)) {
    console.log(chalk.red('Le dossier docker/ n\'existe pas.'));
    process.exit(1);
  }

  // Générer ou récupérer l'UUID
  const uuidFile = path.join(storeDir, '.uuid');
  let SETUP;
  try {
    SETUP = fs.readFileSync(uuidFile, 'utf-8').trim();
  } catch (e) {
    SETUP = nanoid();
    fs.writeFileSync(uuidFile, SETUP);
  }

  // Charger ou créer la configuration
  const configFile = path.join(storeDir, '.docker.json');
  let config;

  try {
    config = JSON.parse(fs.readFileSync(configFile, 'utf-8'));
  } catch (e) {
    // Configuration par défaut
    config = {
      postgres: { host: '127.0.0.1', port: 5432, user: 'postgres', password: 'password', database: 'py1' },
      keycloak: { host: '127.0.0.1', port: 9195, user: 'admin', password: 'admin', realm: 'demo' },
      pgadmin: { port: 5050, user: 'admin@admin.com', password: 'admin' },
      django: { host: '127.0.0.1', port: 8000 },
      angular: { port: 4200 },
    };
    fs.writeFileSync(configFile, JSON.stringify(config, null, 2));
  }

  // Démarrer Docker Compose
  const startspin = ora('Démarrage des services Docker...').start();

  exec(`cd ${dockerDir} && docker-compose up -d`, (error, stdout, stderr) => {
    if (error) {
      startspin.fail('Impossible de démarrer les services Docker');
      console.error(chalk.red(stderr));
      process.exit(1);
    }

    startspin.succeed('Services Docker démarrés.');

    // Générer le fichier .env pour Django
    const envContent = `# Django Configuration (généré automatiquement)
DB_HOST=${config.postgres.host}
DB_NAME=${config.postgres.database}
DB_USER=${config.postgres.user}
DB_PASSWORD=${config.postgres.password}
DB_PGPORT=${config.postgres.port}

# Keycloak/OIDC
JWT_ISSUER_URI=http://localhost:${config.keycloak.port}/auth/realms/${config.keycloak.realm}/.well-known/openid-configuration
KEYCLOAK_CLIENT_ID=app

# Django
DJANGO_HOST=${config.django.host}
DJANGO_PORT=${config.django.port}
DJANGO_SETTINGS_MODULE=pyabcd.settings
DEBUG=True
`;

    const envFile = path.join(storeDir, '.env');
    fs.writeFileSync(envFile, envContent);

    // Générer environment.dev.ts pour Angular
    const angularEnvDir = path.join(params.dir.root, 'frontend', 'src', 'environments');
    if (fs.existsSync(angularEnvDir)) {
      const angularEnv = `export const environment = {
  production: false,
  apiUrl: 'http://localhost:${config.django.port}',
  keycloak: {
    url: 'http://localhost:${config.keycloak.port}/auth',
    realm: '${config.keycloak.realm}',
    clientId: 'py1'
  }
};
`;
      fs.writeFileSync(path.join(angularEnvDir, 'environment.dev.ts'), angularEnv);
    }

    // Afficher les informations
    const link = (url, name) => {
      if (!name) name = url;
      if (!url.startsWith('http')) url = 'http://' + url;
      return '\u001b[36m\u001b]8;;' + url + '\u0007' + name + '\u001b]8;;\u0007\u001b[0m';
    };

    console.log(' ');
    console.log(chalk.green('Votre environnement est opérationnel.'));
    console.log(' ');
    console.log(chalk.black.bgWhite('  Services disponibles'.padEnd(60, ' ')));
    console.log(' ');

    console.log(chalk.bold('Base de données PostgreSQL:'));
    console.log(`  Hôte ............ ${chalk.cyan(config.postgres.host)}`);
    console.log(`  Port ............ ${chalk.cyan(config.postgres.port)}`);
    console.log(`  Base ............ ${chalk.cyan(config.postgres.database)}`);
    console.log(`  Utilisateur ..... ${chalk.bold(config.postgres.user)}`);
    console.log(`  Mot de passe .... ${chalk.bold(config.postgres.password)}`);
    console.log(' ');

    console.log(chalk.bold('PgAdmin:'));
    console.log(`  URL ............. ${link(`localhost:${config.pgadmin.port}`)}`);
    console.log(`  Email ........... ${chalk.bold(config.pgadmin.user)}`);
    console.log(`  Mot de passe .... ${chalk.bold(config.pgadmin.password)}`);
    console.log(' ');

    console.log(chalk.bold('Keycloak (authentification):'));
    console.log(`  Admin ........... ${link(`localhost:${config.keycloak.port}/auth/admin`)}`);
    console.log(`  Utilisateur ..... ${chalk.bold(config.keycloak.user)}`);
    console.log(`  Mot de passe .... ${chalk.bold(config.keycloak.password)}`);
    console.log(' ');

    console.log(chalk.bold('Pour démarrer le backend Django:'));
    console.log(`  ${chalk.yellow('cad start backend')} ou ${chalk.yellow('cd backend && python manage.py runserver')}`);
    console.log(' ');

    console.log(chalk.bold('Pour démarrer le frontend Angular:'));
    console.log(`  ${chalk.yellow('cad start frontend')} ou ${chalk.yellow('npm run dev:frontend')}`);
    console.log(' ');

    console.log(chalk.bold('Commandes utiles:'));
    console.log(`  ${chalk.yellow('cad db migrate')}        - Appliquer les migrations`);
    console.log(`  ${chalk.yellow('cad db makemigrations')} - Créer des migrations`);
    console.log(`  ${chalk.yellow('cad db shell')}          - Shell Django`);
    console.log(`  ${chalk.yellow('cad stop')}              - Arrêter l'environnement`);
    console.log(`  ${chalk.yellow('cad destroy')}           - Supprimer les volumes Docker`);
    console.log(' ');
  });
};
