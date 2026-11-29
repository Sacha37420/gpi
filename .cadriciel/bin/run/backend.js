/**
 * Démarrage du serveur Django
 */
const path = require('path');
const { spawn, execSync } = require('child_process');
const fs = require('fs');
const chalk = require('chalk-v2');

// Charger l'environnement
const storeDir = path.join(__dirname, '..', '..', '.store');
const envSystemFile = path.join(storeDir, '.env.system');
const backendDir = path.join(__dirname, '..', '..', '..', 'backend');
const envLocalFile = path.join(backendDir, '.env.local');

// Vérifier que l'environnement est démarré
if (!fs.existsSync(path.join(storeDir, '.uuid'))) {
  console.log(chalk.red("L'environnement n'est pas démarré."));
  console.log(chalk.yellow('Lancez d\'abord: cad start'));
  process.exit(1);
}

// Charger les variables d'environnement
const workspaceFile = path.join(storeDir, '.workspace.json');
const versionFile = path.join(__dirname, '..', '..', 'version.json');

if (fs.existsSync(workspaceFile) && fs.existsSync(versionFile)) {
  try {
    const config = JSON.parse(fs.readFileSync(workspaceFile, 'utf-8'));
    const v = JSON.parse(fs.readFileSync(versionFile, 'utf-8'));

    const domain = v.engines.domain || 'cerema.dev';
    // En devbox, la BDD est le service interne du namespace (config.url.postgres = "db").
    // L'ancien 'db.' + domain pointait vers le pooler EXTERNE (db.cerema.dev) qui n'accepte
    // que des connexions tenant-qualifiées -> "FATAL: Tenant or user not found".
    // On respecte config.url.postgres et on ne retombe sur db.<domain> que s'il est absent.
    const HOST_DB = (config.url && config.url.postgres) || ('db.' + domain);
    const HOST_SMTP = 'smtp.' + domain;

    // Heuristique pour l'URL Keycloak (simplifié par rapport à workspace.js)
    const uuid = config.uuid || path.basename(path.join(__dirname, '..', '..', '..'));
    // Convention plateforme = /realms/ (KC récent, ex: orion-bouchon). Les orion legacy
    // (.fr : recette/prod) en /auth/realms/ sont gérés par le fallback bidirectionnel
    // côté Django (settings.py). On ne code donc PAS /auth en dur ici.
    const issuerUrl = `${config.url.orion}/realms/${uuid}/.well-known/openid-configuration`;

    const djangoPort = (config.api && config.api.port) || 8080;
    const angularPort = (config.app && config.app.port) || 4200;
    const debugPort = (config.api && config.api.debug) || 5005;

    const setup = {
      DB_ENGINE: 'django.db.backends.postgresql_psycopg2',
      DB_HOST: HOST_DB,
      DB_NAME: config.postgres.database,
      DB_USER: config.postgres.user,
      DB_PASSWORD: config.postgres.password,
      DB_PGPORT: config.postgres.port,
      DB_SCHEMA: 'public',
      JWT_ISSUER_URI: issuerUrl,
      KEYCLOAK_CLIENT_ID: 'app',
      DJANGO_HOST: '0.0.0.0',
      DJANGO_PORT: djangoPort,
      CADRICIEL_API_PORT: djangoPort,
      CADRICIEL_APP_PORT: angularPort,
      CADRICIEL_DEBUG_PORT: debugPort,
      SMTP_HOST: HOST_SMTP,
      SMTP_PORT: config.inbucket.port,
    };

    const envContent = Object.entries(setup)
      .map(([key, value]) => `${key}="${String(value).replace(/"/g, '\\"')}"`)
      .join('\n');

    fs.writeFileSync(envSystemFile, envContent);
    console.log(chalk.green('✅ Variables système générées (.env.system)'));
  } catch (e) {
    console.log(chalk.red('❌ Échec de la génération automatique du .env : ' + e.message));
  }
} else {
  console.log(chalk.yellow('⚠️ Configuration non trouvée. Veuillez lancer "cad start".'));
}

// Charger d'abord les variables système, puis les variables locales (priorité)
require('dotenv').config({ path: envSystemFile });
if (fs.existsSync(envLocalFile)) {
  require('dotenv').config({ path: envLocalFile, override: true });
  console.log(chalk.green('✅ Variables locales chargées (.env.local)'));
}

const venvDir = path.join(backendDir, 'venv');
const djangoHost = process.env.DJANGO_HOST || '127.0.0.1';
const djangoPort = process.env.DJANGO_PORT || '8000';

// Déterminer les chemins des binaires selon l'OS
const isWindows = process.platform === 'win32';
const venvBin = isWindows ? path.join(venvDir, 'Scripts') : path.join(venvDir, 'bin');
const pythonCmd = path.join(venvBin, isWindows ? 'python.exe' : 'python');
const pipCmd = path.join(venvBin, isWindows ? 'pip.exe' : 'pip');

// Django 6.0 exige Python >= 3.12.
const MIN_PY = [3, 12];
const pyVersionOf = (cmd) => {
  try {
    const v = execSync(`${cmd} -c "import sys;print('%d.%d'%sys.version_info[:2])"`,
      { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim();
    const parts = v.split('.').map(Number);
    return parts.length === 2 && !parts.some(isNaN) ? parts : null;
  } catch {
    return null;
  }
};
const pyOk = (v) => v && (v[0] > MIN_PY[0] || (v[0] === MIN_PY[0] && v[1] >= MIN_PY[1]));

// Trouve un interpréteur Python >= 3.12 (le python3.12 d'uv en priorité).
const findBasePython = () => {
  const home = process.env.HOME || '';
  const candidates = isWindows
    ? ['py -3.12', 'python3.12', 'python']
    : [
        home ? path.join(home, '.local/bin/python3.12') : null,
        'python3.12', 'python3.13', 'python3',
      ].filter(Boolean);
  for (const c of candidates) {
    const v = pyVersionOf(c);
    if (pyOk(v)) return { cmd: c, version: v.join('.') };
  }
  return null;
};

// Installe Python 3.12 via uv si absent (binaire unique, posé sous $HOME=PVC ->
// persistant). Aucun `curl | sh`. Rend tout NOUVEAU projet python auto-suffisant.
const bootstrapPython312 = () => {
  if (isWindows) return null;
  const home = process.env.HOME || '';
  try {
    try {
      execSync('uv --version', { stdio: 'ignore' });
    } catch {
      console.log(chalk.blue('🐍 Installation de uv (pip --user)...'));
      execSync('python3 -m pip install --user --quiet --upgrade uv', { stdio: 'inherit' });
    }
    const uvBin = home ? path.join(home, '.local', 'bin', 'uv') : 'uv';
    const uv = fs.existsSync(uvBin) ? `"${uvBin}"` : 'uv';
    console.log(chalk.blue('🐍 Installation de Python 3.12 via uv...'));
    execSync(`${uv} python install 3.12`, { stdio: 'inherit' });
    const py = execSync(`${uv} python find 3.12`, { stdio: ['ignore', 'pipe', 'ignore'] })
      .toString().trim();
    if (py && home) {
      const link = path.join(home, '.local', 'bin', 'python3.12');
      try {
        fs.mkdirSync(path.dirname(link), { recursive: true });
        if (fs.existsSync(link)) fs.unlinkSync(link);
        fs.symlinkSync(py, link);
      } catch { /* PATH suffira */ }
    }
    return findBasePython();
  } catch (e) {
    console.error(chalk.red('❌ Échec de l\'installation de Python 3.12 via uv: ' + e.message));
    return null;
  }
};

const ensureVenv = () => {
  const cur = fs.existsSync(venvDir) ? pyVersionOf(`"${pythonCmd}"`) : null;
  if (pyOk(cur)) {
    console.log(chalk.green(`✅ Environnement virtuel existant (Python ${cur.join('.')}).`));
    return;
  }
  let base = findBasePython();
  if (!base) base = bootstrapPython312();
  if (!base) {
    console.error(chalk.red(
      '❌ Python >= 3.12 introuvable et installation auto échouée (requis par Django 6).'));
    process.exit(1);
  }
  if (fs.existsSync(venvDir)) {
    console.log(chalk.yellow(
      `♻️  venv en Python ${cur ? cur.join('.') : '?'} < 3.12 — recréation avec ${base.cmd} (Python ${base.version})...`));
    fs.rmSync(venvDir, { recursive: true, force: true });
  } else {
    console.log(chalk.blue(
      `📦 Création de l'environnement virtuel Python (venv) avec ${base.cmd} (Python ${base.version})...`));
  }
  execSync(`${base.cmd} -m venv venv`, { cwd: backendDir, stdio: 'inherit' });
  console.log(chalk.green('✅ Environnement virtuel créé.'));
};

const runServer = async () => {
  console.log(chalk.blue('Configuration de l\'environnement Python...'));

  // Installer les dépendances système si nécessaire (python3-venv, libgdal-dev)
  try {
    execSync('dpkg -s python3-venv libgdal-dev', { stdio: 'ignore' });
    console.log(chalk.green('✅ Dépendances système déjà installées.'));
  } catch {
    console.log(chalk.blue('📦 Installation des dépendances système (python3-venv, libgdal-dev)...'));
    execSync('sudo apt-get update && sudo apt-get install -y python3-venv libgdal-dev', {
      cwd: backendDir,
      stdio: 'inherit',
    });
  }

  // Créer le venv si nécessaire
  ensureVenv();

  console.log(chalk.blue('📦 Installation des dépendances Python dans le venv...'));

  try {
    // Installer les dépendances dans le venv
    execSync(`"${pipCmd}" install -r requirements.txt`, {
      cwd: backendDir,
      stdio: 'inherit',
      shell: true,
    });
  } catch (error) {
    console.log(chalk.yellow('Avertissement: Certaines dépendances n\'ont pas pu être installées.'));
  }

  console.log(chalk.blue('Application des migrations...'));

  try {
    // Appliquer les migrations avec le python du venv
    execSync(`"${pythonCmd}" manage.py migrate --noinput`, {
      cwd: backendDir,
      stdio: 'inherit',
      shell: true,
      env: { ...process.env, DJANGO_SETTINGS_MODULE: 'pyabcd.settings' },
    });
  } catch (error) {
    console.log(chalk.yellow('Avertissement: Les migrations n\'ont pas pu être appliquées.'));
  }

  console.log(chalk.green(`Démarrage du serveur Django sur ${djangoHost}:${djangoPort}...`));
  console.log(chalk.cyan(`API disponible sur: http://${djangoHost}:${djangoPort}/swagger/`));
  console.log(' ');

  // Démarrer le serveur Django avec le python du venv
  const server = spawn(pythonCmd, ['manage.py', 'runserver', `${djangoHost}:${djangoPort}`], {
    cwd: backendDir,
    stdio: 'inherit',
    env: { ...process.env, DJANGO_SETTINGS_MODULE: 'pyabcd.settings' },
  });

  server.on('close', (code) => {
    if (code !== 0) {
      console.log(chalk.red(`Le serveur Django s'est arrêté avec le code ${code}`));
    }
    process.exit(code);
  });

  // Gérer l'arrêt propre
  process.on('SIGINT', () => {
    server.kill('SIGINT');
  });

  process.on('SIGTERM', () => {
    server.kill('SIGTERM');
  });
};

runServer();
