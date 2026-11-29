const fs = require('fs');
const path = require('path');
const v = require(__dirname + '/../../version.json');
const HOST_SMTP = 'smtp.' + v.engines.domain;
const hb = require('handlebars');
const { Pool } = require("pg");

const dir = __dirname + '/../../../backend';
const config = require(dir + '/../.cadriciel/.store/.workspace.json');
// Intra-devbox = service interne `db` (config.url.postgres) ; jamais le pooler
// externe db.<domain> (qui exige un user tenant-qualifié postgres.<tenant>).
const HOST_DB = (config.url && config.url.postgres) || ('db.' + v.engines.domain);

const schema = config.git.project.name;
const pkg = require(path.join(dir, '..', 'package.json'));
const settings = require(path.join(dir, '..', 'settings.json'));

// Templates
const angular = hb.compile(
  fs.readFileSync(__dirname + '/../../templates/studio-env.tpl.ts', 'utf-8')
);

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
};

// Vérifier si PostGIS est activé
async function isPostgisEnabled(pool) {
  try {
    const res = await pool.query("SELECT postgis_version();");
    console.log(`✅ PostGIS détecté : ${res.rows[0].postgis_version}`);
    return true;
  } catch (e) {
    console.log("⚠️ PostGIS non détecté ou non activé dans la base");
    return false;
  }
}

const main = async () => {
  const writeEnvFile = (filename, obj) => {
    const toEnvString = (value) => {
      if (typeof value === 'string') {
        return `"${value.replace(/"/g, '\\"')}"`;
      } else if (typeof value === 'number' || typeof value === 'boolean') {
        return String(value);
      } else if (value instanceof Date) {
        return `"${value.toISOString()}"`;
      } else {
        return `"${JSON.stringify(value).replace(/"/g, '\\"')}"`;
      }
    };

    const objectToEnvFile = (obj) => {
      const lines = Object.entries(obj).map(([key, value]) => {
        return `${key}=${toEnvString(value)}`;
      });
      return lines.join('\n');
    };

    const content = objectToEnvFile(obj);
    fs.writeFileSync(filename, content);
  };

  var database = config.postgres;

  // Configuration de la base de données
  const dbConfig = {
    database: config.postgres.database,
    user: config.postgres.user,
    password: config.postgres.password,
    host: config.url.postgres || "localhost",
    port: config.postgres.port || 5432,
  };

  const pool = new Pool(dbConfig);

  // Vérifier PostGIS et définir DB_ENGINE
  const usePostgis = await isPostgisEnabled(pool);
  const DB_ENGINE = usePostgis
    ? 'django.contrib.gis.db.backends.postgis'
    : 'django.db.backends.postgresql';

  // Generate env file (backend & frontend)
  const DIR_ENV = __dirname + '/../../.store/.env';
  if (!config.api) config.api = {
    port: ENVJSON.API_PORT,
    debug: 43532
  };
  if (!config.app) config.app = {
    port: ENVJSON.WEB_PORT
  };
  const realm = config.keycloak.url.split('/admin/')[1].split('/console')[0];

  const setup = {
    DJANGO_HOST: '0.0.0.0',
    DJANGO_PORT: '8080',
    DB_ENGINE: DB_ENGINE,  // Ajout de la variable dynamique
    DB_HOST: `${config.url.postgres}`,
    DB_PGPORT: config.postgres.port,
    DB_NAME: `${config.postgres.database}`,
    DB_USER: `${config.postgres.user}`,
    DB_PASSWORD: `${config.postgres.password}`,
    JWT_ISSUER_URI: `${config.url.orion}/realms/${realm}/.well-known/openid-configuration`,
    JWT_JWK_SET_URI: `${config.url.orion}/realms/${realm}/protocol/openid-connect/certs`,
    ISSUER_URI: `${config.url.orion}/realms/${realm}`,
    INFO_APP_ISSUER: `${config.url.orion}/realms/${realm}`,
    KEYCLOAK_CLIENT_ID: 'app',
    CADRICIEL_AUTH_STRATEGY: 'GUEST',
    CADRICIEL_API_PORT: config.api.port,
    CADRICIEL_APP_PORT: config.app.port,
    SERVER_PORT: config.api.port,
    APP_URI: config.url.app,
    API_URI: config.url.api
  };
  writeEnvFile(DIR_ENV, setup);

  // --- Config frontend : NON bloquante. Le frontend partagé (cadriciel-frontend)
  // génère sa propre config via son processor (src/assets/config/environment.json).
  // On tolère donc les écarts de structure plutôt que de crasher le lancement. ---
  try {
  // Configure Angular environments (non-destructive)
  // NB: structure Angular = frontend/src/environments (et non frontend/environments).
  const envDir = path.join(__dirname, '..', '..', '..', 'frontend', 'src', 'environments');
  const updates = {
    realm: config.uuid,
    orionUrl: config.url.orion,
    appUrl: config.url.app,
    apiUrl: config.url.api
  };

  const updateEnvNonDestructive = (filePath, updates) => {
    if (!fs.existsSync(filePath)) {
      if (filePath.endsWith('environment.run.ts')) {
        // For environment.run.ts, if it doesn't exist, create it from template
        const env = angular({
          name: pkg.name,
          description: pkg.description,
          version: pkg.version,
          settings: JSON.stringify(settings, null, 4),
          realm: updates.realm,
          url: {
            orion: updates.orionUrl,
            app: 'https://' + updates.appUrl,
            api: 'https://' + updates.apiUrl,
          },
        });
        fs.writeFileSync(filePath, env);
      }
      return;
    }

    let content = fs.readFileSync(filePath, 'utf-8');

    // Update orionUrl and realm
    if (updates.orionUrl && updates.realm) {
      // Handle both formats: .../realms/realm and .../auth/realms/realm
      content = content.replace(/(orionUrl\s*:\s*['"])([^'"]+)(['"])/, (match, p1, p2, p3) => {
        // If it's a template placeholder, maybe we should keep it? 
        // But the user specifically asked to update based on .env
        return `${p1}${updates.orionUrl}/realms/${updates.realm}${p3}`;
      });
    }

    if (updates.appUrl) {
      content = content.replace(/(redirectUri\s*:\s*['"])([^'"]+)(['"])/, `$1https://${updates.appUrl}/login$3`);
      content = content.replace(/(deconnexionUri\s*:\s*['"])([^'"]+)(['"])/, `$1https://${updates.appUrl}/deconnexion$3`);
    }

    if (updates.apiUrl) {
      content = content.replace(/(serverApiUrl\s*:\s*['"])([^'"]+)(['"])/, `$1https://${updates.apiUrl}/api$3`);
      // Update allowedUrls array
      content = content.replace(/(allowedUrls\s*:\s*\[)([^\]]*)(\])/, `$1'https://${updates.apiUrl}/api/', 'https://${updates.apiUrl}/api-open/'$3`);
    }

    fs.writeFileSync(filePath, content);
  };

  ['environment.ts', 'environment.dev.ts', 'environment.run.ts'].forEach(file => {
    updateEnvNonDestructive(path.join(envDir, file), updates);
  });

  // Configure les tools
  ENVJSON.POSTGRES_USER = database.username;
  ENVJSON.POSTGRES_PASSWORD = database.password;
  ENVJSON.POSTGRES_DB = database.name;
  ENVJSON.POSTGRES_DEV_PORT = database.port;
  ENVJSON.PGADMIN_DEFAULT_EMAIL = config.pgadmin.user;
  ENVJSON.PGADMIN_DEFAULT_PASSWORD = config.pgadmin.password;
  ENVJSON.KEYCLOAK_PASSWORD = config.keycloak.password;
  ENVJSON.KEYCLOAK_USER = config.keycloak.user;
  ENVJSON.URL_ORION = 'https://' + config.url.orion + '/auth/admin/master/console/#/';
  ENVJSON.URL_PGADMIN = 'https://' + config.url.pgadmin;
  ENVJSON.URL_INBUCKET = 'https://' + config.url.inbucket;
  ENVJSON.URL_APP = 'https://' + config.url.app;
  ENVJSON.URL_API = 'https://' + config.url.api;
  let dirConfigJSON = __dirname + '/../../../frontend/layout/api/dev.json';
  fs.writeFileSync(dirConfigJSON, JSON.stringify(ENVJSON, null, 4));
  } catch (e) {
    console.warn('[update] config frontend ignorée (le frontend génère la sienne) : ' + e.message);
  }

  // Fermer la connexion au pool
  await pool.end();
};

main().catch(err => {
  console.error(`Erreur lors de l'exécution : ${err.message}`);
  process.exit(1);
});